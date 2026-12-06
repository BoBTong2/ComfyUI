"""Live queue snapshot plus durable recent completed/failed results for phone studio."""
import asyncio
import json
import logging
import sqlite3
import time
from contextlib import closing
from functools import wraps
from pathlib import Path

import folder_paths
from aiohttp import web
from comfy_execution.jobs import normalize_history_item
from comfy_execution.progress import NodeState, get_progress_state

DAY_MS = 24 * 60 * 60 * 1000
ALLOWED_DAYS = {3, 7, 30}
RETENTION_DAYS = 31
# Dedicated PC history store — not purged with the short recent-results window,
# and not tied to Comfy's ephemeral /api/jobs memory.
PC_HISTORY_CAP = 2000


def _sheet_qwen(graph):
    # Dedicated sheet tab still rides the shared image graph (Rebalance nodes remain),
    # so title must follow KreaSheetKSampler.sheet_engine — not ConditioningKrea2Rebalance.
    for node in graph.values():
        if node.get("class_type") != "KreaSheetKSampler":
            continue
        if str((node.get("inputs") or {}).get("sheet_engine") or "") == "Qwen 2.1":
            return True
    return False


def _graph_types(graph):
    if not isinstance(graph, dict):
        return set()
    return {node.get("class_type") for node in graph.values() if isinstance(node, dict)}


def is_enrich_graph(graph):
    """Qwen enrich-only graphs output PreviewAny text — never a SaveImage edit result."""
    types = _graph_types(graph)
    if not types.intersection({
        "AILab_QwenVL_PromptEnhancer", "AILab_QwenVL", "AILab_QwenVL_Advanced",
    }):
        return False
    return not types.intersection({
        "SaveImage", "SaveImageWebsocket", "Krea2EditModelPatch",
        "TextEncodeQwenImage21", "MiniMaxH3ImageConditioning", "PH3ImageConditioning",
        "KreaSheetKSampler", "KSampler",
    })


def is_helper_item(item):
    """Internal prep prompts (enrich / bg-ref) are not user-visible studio jobs."""
    extra = item[3] if isinstance(item, (list, tuple)) and len(item) > 3 else {}
    graph = item[2] if isinstance(item, (list, tuple)) and len(item) > 2 else {}
    if isinstance(extra, dict):
        if extra.get("phone_studio_helper"):
            return True
        brief = str(extra.get("phone_studio_brief") or "")
        if brief in {"bg-ref-lama", "bg-ref-from-attach"}:
            return True
    return is_enrich_graph(graph)


def describe(item):
    _, job_id, graph, extra, outputs = item[:5]
    types = {node.get("class_type") for node in graph.values()}
    if str(extra.get("phone_studio_notice_mode") or "") == "sheet" or _sheet_qwen(graph):
        title = "캐릭터 시트 생성"
    elif "H3FaceTrackCrop" in types or "PixelAIH3FaceSizeFade" in types:
        title = "H3 Face Fix"
    elif "ConcatenateVideo" in types and ("MiniMaxH3ImageToVideo" in types or "H3ContinuationConditioning" in types):
        title = "H3 영상 이어가기"
    elif "H3DirectPOVConditioning" in types:
        title = "H3 영상 생성"
    elif "PhoneStudioErasePerson" in types:
        title = "인물 제거 · 배경만"
    elif "Krea2EditModelPatch" in types:
        title = "Krea 2 이미지 편집"
    elif "TextEncodeQwenImage21" in types:
        title = "Qwen 이미지 편집"
    elif "MiniMaxH3ImageConditioning" in types or "PH3ImageConditioning" in types:
        title = "H3 이미지 편집" if str(extra.get("phone_studio_edit_engine") or "") == "h3" else "H3 이미지 생성"
    elif "ConditioningKrea2Rebalance" in types:
        title = "Krea 2 이미지 생성"
    else:
        names = [graph.get(key, {}).get("class_type") for key in outputs]
        title = next((name for name in names if name), "ComfyUI 작업")
    return {"id": job_id, "title": title, "submitted": extra.get("create_time"),
            "brief": str(extra.get("phone_studio_brief") or "")[:100]}


def stages(job_id, registry):
    if registry.prompt_id != job_id:
        return []
    result = []
    for key, state in registry.nodes.copy().items():
        state = state.copy()
        if state["state"] != NodeState.Running:
            continue
        node = registry.dynprompt.get_node(key) if registry.dynprompt.has_node(key) else {}
        name = (node.get("_meta") or {}).get("title") or node.get("class_type") or f"노드 {key}"
        result.append({"name": name, "value": state["value"], "max": state["max"]})
    return result


def results_db_path():
    return Path(folder_paths.get_user_directory()) / "phone_studio_recent.sqlite3"


def pc_history_db_path():
    return Path(folder_paths.get_user_directory()) / "phone_studio_pc_history.sqlite3"


def _ensure_results_schema(db):
    db.execute(
        """CREATE TABLE IF NOT EXISTS results
           (id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            title TEXT,
            brief TEXT,
            create_time INTEGER,
            ended INTEGER NOT NULL,
            outputs_count INTEGER,
            preview_json TEXT,
            outputs_json TEXT,
            error_json TEXT,
            workflow_prompt_json TEXT,
            output_text_json TEXT)"""
    )
    columns = {row[1] for row in db.execute("PRAGMA table_info(results)")}
    if "workflow_prompt_json" not in columns:
        db.execute("ALTER TABLE results ADD COLUMN workflow_prompt_json TEXT")
    if "output_text_json" not in columns:
        db.execute("ALTER TABLE results ADD COLUMN output_text_json TEXT")
    db.execute("CREATE INDEX IF NOT EXISTS results_ended ON results(ended DESC, id DESC)")


def results_db():
    db = sqlite3.connect(results_db_path())
    _ensure_results_schema(db)
    return db


def pc_history_db():
    db = sqlite3.connect(pc_history_db_path())
    _ensure_results_schema(db)
    return db


def failure_db():
    # Kept for older /mobile/failures callers; new rows also land in results.
    db = sqlite3.connect(Path(folder_paths.get_user_directory()) / "phone_studio_failures.sqlite3")
    db.execute("""CREATE TABLE IF NOT EXISTS failures
               (id TEXT PRIMARY KEY, title TEXT, ended INTEGER, node TEXT, reason TEXT)""")
    return db


def _compact_outputs(outputs):
    items = []
    if not isinstance(outputs, dict):
        return items
    for node_id, node_outputs in outputs.items():
        if not isinstance(node_outputs, dict):
            continue
        for media_type, files in node_outputs.items():
            if media_type == "animated" or not isinstance(files, list):
                continue
            for file in files:
                if not isinstance(file, dict) or not isinstance(file.get("filename"), str):
                    continue
                if file.get("type") not in ("output", "temp"):
                    continue
                name = str(file.get("filename") or "")
                if not name:
                    continue
                items.append({
                    "filename": name,
                    "subfolder": file.get("subfolder") or "",
                    "type": file.get("type") or "output",
                    "nodeId": str(node_id),
                    "mediaType": file.get("mediaType") or media_type,
                })
    return items


def _compact_text_outputs(outputs):
    payload = {}
    if not isinstance(outputs, dict):
        return payload
    for node_id, node_outputs in outputs.items():
        if not isinstance(node_outputs, dict):
            continue
        lines = node_outputs.get("text")
        if not isinstance(lines, list):
            continue
        text_lines = [line for line in lines if isinstance(line, str) and line.strip()]
        if text_lines:
            payload[str(node_id)] = {"text": text_lines}
    return payload


def _job_row_from_history(prompt_id, history_item):
    job = normalize_history_item(prompt_id, history_item, include_outputs=False)
    status = job.get("status")
    if status not in ("completed", "failed"):
        return None
    prompt_tuple = history_item.get("prompt") or ()
    extra = prompt_tuple[3] if len(prompt_tuple) > 3 and isinstance(prompt_tuple[3], dict) else {}
    graph = prompt_tuple[2] if len(prompt_tuple) > 2 and isinstance(prompt_tuple[2], dict) else {}
    outputs_ids = prompt_tuple[4] if len(prompt_tuple) > 4 else []
    # History sync used to re-insert enrich PreviewAny rows that save_completed skipped.
    if is_helper_item((0, prompt_id, graph, extra or {}, outputs_ids or [])):
        return None
    title = describe((0, prompt_id, graph, extra, outputs_ids or [])).get("title") or "ComfyUI 작업"
    ended = job.get("execution_end_time") or job.get("create_time") or int(time.time() * 1000)
    create_time = job.get("create_time") or ended
    outputs = history_item.get("outputs") or {}
    preview = job.get("preview_output")
    error = job.get("execution_error")
    return {
        "id": prompt_id,
        "status": status,
        "title": title,
        "brief": str(extra.get("phone_studio_brief") or "")[:100],
        "create_time": create_time,
        "ended": ended,
        "outputs_count": int(job.get("outputs_count") or 0),
        "preview_json": json.dumps(preview, ensure_ascii=False) if preview else None,
        "outputs_json": json.dumps(_compact_outputs(outputs), ensure_ascii=False),
        "error_json": json.dumps(error, ensure_ascii=False) if error else None,
        "workflow_prompt_json": json.dumps(graph, ensure_ascii=False) if graph else None,
        "output_text_json": json.dumps(_compact_text_outputs(outputs), ensure_ascii=False),
    }


def _upsert_into(db, row):
    db.execute(
        """INSERT INTO results
           (id, status, title, brief, create_time, ended, outputs_count, preview_json, outputs_json, error_json, workflow_prompt_json, output_text_json)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(id) DO UPDATE SET
             status=excluded.status,
             title=excluded.title,
             brief=excluded.brief,
             create_time=excluded.create_time,
             ended=excluded.ended,
             outputs_count=excluded.outputs_count,
             preview_json=excluded.preview_json,
             outputs_json=excluded.outputs_json,
             error_json=excluded.error_json,
             workflow_prompt_json=COALESCE(excluded.workflow_prompt_json, results.workflow_prompt_json),
             output_text_json=COALESCE(excluded.output_text_json, results.output_text_json)""",
        (
            row["id"], row["status"], row.get("title"), row.get("brief"),
            row.get("create_time"), row["ended"], row.get("outputs_count") or 0,
            row.get("preview_json"), row.get("outputs_json"), row.get("error_json"),
            row.get("workflow_prompt_json"), row.get("output_text_json"),
        ),
    )


def upsert_result(row):
    if not row or not row.get("id"):
        return
    with closing(results_db()) as db, db:
        _upsert_into(db, row)
        cutoff = int(time.time() * 1000) - RETENTION_DAYS * DAY_MS
        db.execute("DELETE FROM results WHERE ended < ?", (cutoff,))
    # Separate durable PC history — survives Comfy restart and recent-list rewrites.
    with closing(pc_history_db()) as db, db:
        _upsert_into(db, row)
        # Soft cap only; never wipe the whole store when /api/jobs resets.
        ids = [r[0] for r in db.execute(
            "SELECT id FROM results ORDER BY ended DESC, id DESC"
        ).fetchall()]
        for old_id in ids[PC_HISTORY_CAP:]:
            db.execute("DELETE FROM results WHERE id=?", (old_id,))


def save_failure(item, messages):
    if any(event == "execution_interrupted" for event, _ in messages):
        return
    if is_helper_item(item):
        return
    error = next((data for event, data in reversed(messages) if event == "execution_error"), {})
    job = describe(item)
    node = str(error.get("node_type") or "")
    if error.get("node_id") is not None:
        node = f"#{error['node_id']} {node}".strip()
    reason = str(error.get("exception_message") or error.get("exception_type") or "서버에 상세 오류가 기록되지 않았습니다.").strip()
    ended = error.get("timestamp") or int(time.time() * 1000)
    with closing(failure_db()) as db, db:
        db.execute("INSERT OR IGNORE INTO failures VALUES (?, ?, ?, ?, ?)",
                   (job["id"], job["title"], ended, node, reason))
    upsert_result({
        "id": job["id"],
        "status": "failed",
        "title": job["title"],
        "brief": job.get("brief") or "",
        "create_time": job.get("submitted") or ended,
        "ended": ended,
        "outputs_count": 0,
        "preview_json": None,
        "outputs_json": "[]",
        "error_json": json.dumps(error, ensure_ascii=False) if error else None,
        "workflow_prompt_json": None,
        "output_text_json": "{}",
    })


def save_completed_result(item, history_result, status):
    if status is None or getattr(status, "status_str", None) != "success" or not item:
        return
    if is_helper_item(item):
        return
    prompt_id = item[1]
    history_item = {
        "prompt": item,
        "outputs": (history_result or {}).get("outputs") or {},
        "meta": (history_result or {}).get("meta") or {},
        "status": {
            "status_str": "success",
            "completed": True,
            "messages": list(getattr(status, "messages", []) or []),
        },
    }
    row = _job_row_from_history(prompt_id, history_item)
    if row:
        upsert_result(row)


def archive_queue_results(queue):
    finish = queue.task_done

    @wraps(finish)
    def record(item_id, history_result, status, process_item=None):
        item = None
        try:
            with queue.mutex:
                item = queue.currently_running.get(item_id)
        except Exception:
            item = None
        if status and status.status_str == "error":
            try:
                if item is not None:
                    save_failure(item, status.messages)
            except Exception:
                logging.exception("Could not save the mobile studio failure record")
        else:
            try:
                save_completed_result(item, history_result, status)
            except Exception:
                logging.exception("Could not archive the mobile studio result")
        return finish(item_id, history_result, status, process_item)

    queue.task_done = record


def sync_history_into_results(queue):
    history = queue.get_history()
    if not history:
        return
    with closing(results_db()) as db:
        known = {
            row[0]: bool(row[1])
            for row in db.execute("SELECT id, workflow_prompt_json FROM results")
        }
    for prompt_id, history_item in history.items():
        # Backfill legacy rows that predate workflow/settings persistence.
        if prompt_id in known and known[prompt_id]:
            continue
        try:
            row = _job_row_from_history(prompt_id, history_item)
            if row:
                upsert_result(row)
        except Exception:
            logging.exception("Could not sync history item %s", prompt_id)


def _decode_json(raw, fallback):
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:
        return fallback


def row_to_job(row):
    preview = _decode_json(row["preview_json"], None)
    outputs = _decode_json(row["outputs_json"], [])
    error = _decode_json(row["error_json"], None)
    return {
        "id": row["id"],
        "status": row["status"],
        "title": row["title"] or "ComfyUI 작업",
        "brief": row["brief"] or "",
        "create_time": row["create_time"],
        "execution_end_time": row["ended"],
        "outputs_count": row["outputs_count"] or 0,
        "preview_output": preview,
        "archived_outputs": outputs,
        "execution_error": error,
        "workflow_prompt": _decode_json(row["workflow_prompt_json"], None),
        "output_text": _decode_json(row["output_text_json"], {}),
        "persisted": True,
    }


def purge_enrich_results():
    """Drop stale PreviewAny enrich rows that history sync re-inserted before the helper filter."""
    with closing(results_db()) as db, db:
        rows = db.execute(
            """SELECT id, title, outputs_count, workflow_prompt_json, preview_json
               FROM results WHERE status='completed'"""
        ).fetchall()
        for row in rows:
            prompt_id, title, outputs_count, workflow_raw, preview_raw = row
            graph = _decode_json(workflow_raw, {})
            if is_enrich_graph(graph) or (
                title == "PreviewAny" and not outputs_count
                and isinstance(_decode_json(preview_raw, None), dict)
                and (_decode_json(preview_raw, {}) or {}).get("mediaType") == "text"
            ):
                db.execute("DELETE FROM results WHERE id=?", (prompt_id,))


def _filter_visible_jobs(rows):
    jobs = []
    for row in rows:
        job = row_to_job(row)
        if is_enrich_graph(job.get("workflow_prompt")):
            continue
        if job.get("title") == "PreviewAny" and not job.get("outputs_count"):
            preview = job.get("preview_output") or {}
            if preview.get("mediaType") == "text":
                continue
        jobs.append(job)
    return jobs


def query_recent_results(days, limit, offset=0):
    days = days if days in ALLOWED_DAYS else 3
    limit = max(1, min(int(limit), 200))
    offset = max(0, int(offset))
    since = int(time.time() * 1000) - days * DAY_MS
    with closing(results_db()) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute(
            """SELECT * FROM results
               WHERE ended >= ? AND status IN ('completed','failed')
               ORDER BY ended DESC, id DESC""",
            (since,),
        ).fetchall()
    jobs = _filter_visible_jobs(rows)
    total = len(jobs)
    page = jobs[offset:offset + limit]
    return {
        "days": days,
        "jobs": page,
        "pagination": {
            "offset": offset,
            "limit": limit,
            "total": total,
            "has_more": offset + len(page) < total,
        },
    }


def seed_pc_history_from_recent():
    """Copy durable rows from the short recent DB into the separate PC history store."""
    with closing(results_db()) as src:
        src.row_factory = sqlite3.Row
        rows = src.execute("SELECT * FROM results").fetchall()
    if not rows:
        return 0
    copied = 0
    with closing(pc_history_db()) as dst, dst:
        for row in rows:
            _upsert_into(dst, dict(row))
            copied += 1
        ids = [r[0] for r in dst.execute(
            "SELECT id FROM results ORDER BY ended DESC, id DESC"
        ).fetchall()]
        for old_id in ids[PC_HISTORY_CAP:]:
            dst.execute("DELETE FROM results WHERE id=?", (old_id,))
    return copied


def query_pc_history(limit, offset=0):
    limit = max(1, min(int(limit), 200))
    offset = max(0, int(offset))
    with closing(pc_history_db()) as db:
        db.row_factory = sqlite3.Row
        count = db.execute("SELECT COUNT(*) FROM results").fetchone()[0]
        if count == 0:
            seed_pc_history_from_recent()
        rows = db.execute(
            """SELECT * FROM results
               WHERE status IN ('completed','failed')
               ORDER BY ended DESC, id DESC"""
        ).fetchall()
    jobs = _filter_visible_jobs(rows)
    total = len(jobs)
    page = jobs[offset:offset + limit]
    return {
        "store": "phone_studio_pc_history",
        "path": str(pc_history_db_path()),
        "jobs": page,
        "pagination": {
            "offset": offset,
            "limit": limit,
            "total": total,
            "has_more": offset + len(page) < total,
        },
    }


def get_pc_history_job(job_id):
    if not isinstance(job_id, str) or not job_id:
        return None
    row = None
    with closing(pc_history_db()) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM results WHERE id=?", (job_id,)).fetchone()
    if row is None:
        with closing(results_db()) as recent:
            recent.row_factory = sqlite3.Row
            row = recent.execute("SELECT * FROM results WHERE id=?", (job_id,)).fetchone()
        if row is not None:
            with closing(pc_history_db()) as dst, dst:
                _upsert_into(dst, dict(row))
    return row_to_job(row) if row is not None else None


def recent_failures(limit):
    with closing(failure_db()) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("SELECT * FROM failures ORDER BY ended DESC, id DESC LIMIT ?", (limit + 1,)).fetchall()
    return {"jobs": [dict(r) for r in rows[:limit]], "more": len(rows) > limit}


def register_queue(routes, server):
    archive_queue_results(server.prompt_queue)

    @routes.get("/mobile/failures")
    async def failures(request):
        try:
            limit = max(1, int(request.query.get("limit", 3)))
        except (ValueError, OverflowError):
            raise web.HTTPBadRequest()
        result = await asyncio.to_thread(recent_failures, min(limit, 2**31 - 1))
        return web.json_response(result, headers={"Cache-Control": "no-store"})

    @routes.get("/mobile/recent-results")
    async def recent_results(request):
        try:
            days = int(request.query.get("days", 3))
            limit = int(request.query.get("limit", 24))
            offset = int(request.query.get("offset", 0))
        except (ValueError, OverflowError):
            raise web.HTTPBadRequest()
        if days not in ALLOWED_DAYS:
            raise web.HTTPBadRequest(text="days must be 3, 7, or 30")

        def load():
            purge_enrich_results()
            sync_history_into_results(server.prompt_queue)
            return query_recent_results(days, limit, offset)

        result = await asyncio.to_thread(load)
        return web.json_response(result, headers={"Cache-Control": "no-store"})

    @routes.get("/mobile/pc-history")
    async def pc_history(request):
        try:
            limit = int(request.query.get("limit", 24))
            offset = int(request.query.get("offset", 0))
        except (ValueError, OverflowError):
            raise web.HTTPBadRequest()

        def load():
            purge_enrich_results()
            sync_history_into_results(server.prompt_queue)
            return query_pc_history(limit, offset)

        result = await asyncio.to_thread(load)
        return web.json_response(result, headers={"Cache-Control": "no-store"})

    @routes.get("/mobile/pc-history/{job_id}")
    async def pc_history_job(request):
        job_id = request.match_info.get("job_id")
        job = await asyncio.to_thread(get_pc_history_job, job_id)
        if job is None:
            raise web.HTTPNotFound(text="pc history job not found")
        return web.json_response(job, headers={"Cache-Control": "no-store"})

    @routes.get("/mobile/queue")
    async def snapshot(request):
        running, pending = server.prompt_queue.get_current_queue_volatile()
        registry = get_progress_state()
        running = [item for item in running if not is_helper_item(item)]
        pending = [item for item in pending if not is_helper_item(item)]
        return web.json_response({
            "running": [dict(describe(item), stages=stages(item[1], registry)) for item in running],
            "pending": [describe(item) for item in sorted(pending, key=lambda row: (row[0], row[1]))]
        }, headers={"Cache-Control": "no-store"})

    @routes.post("/mobile/queue/cancel")
    async def cancel(request):
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        body = await request.json()
        job_id = body.get("id") if isinstance(body, dict) else None
        if not isinstance(job_id, str) or not job_id:
            raise web.HTTPBadRequest()
        # Match inside the queue lock. A promoted job can never be interrupted here.
        removed = server.prompt_queue.delete_queue_item(lambda item: item[1] == job_id)
        return web.json_response({"removed": removed})
