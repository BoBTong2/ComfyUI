"""Smoke: Writer start+sheet multi-image wiring + served studio cache-bust."""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "benchmarks" / "video_writer_multi_ref_20261204"
OUT.mkdir(parents=True, exist_ok=True)

mjs = (ROOT / "custom_nodes/comfyui-phone-studio/studio.mjs").read_text(encoding="utf-8")
html = (ROOT / "custom_nodes/comfyui-phone-studio/index.html").read_text(encoding="utf-8")
queued = (ROOT / "custom_nodes/ComfyUI-MiniMaxH3-Prompt-Writer/backend/queued_writer.py").read_text(
    encoding="utf-8"
)
init = (ROOT / "custom_nodes/comfyui-phone-studio/__init__.py").read_text(encoding="utf-8")

checks = {
    "mjs_reference_mode": "mode='Reference'" in mjs or 'mode="Reference"' in mjs,
    "mjs_image_2": "inputs.image_2=" in mjs or "image_2:[" in mjs or "inputs.image_2" in mjs,
    "mjs_picture_roles": "<Picture 1>=시작 프레임" in mjs and "<Picture 2>=캐릭터 시트" in mjs,
    "mjs_sheet_from_node4": "person_image" in mjs and "Writer · 캐릭터 시트" in mjs,
    "html_cache_bust": "studio.mjs?v=20261204-writer-multiref" in html,
    "asset_no_store": "no-store" in init,
    "queued_image_2": '"image_2"' in queued or "'image_2'" in queued,
    "queued_force_reference": 'mode = "Reference"' in queued,
    "queued_first_role": 'first_picture_role' in queued,
}

live = {}
try:
    with urllib.request.urlopen("http://127.0.0.1:8188/system_stats", timeout=8) as r:
        live["system_stats"] = r.status
    with urllib.request.urlopen("http://127.0.0.1:8188/mobile/studio.mjs?v=20261204-writer-multiref", timeout=8) as r:
        served = r.read().decode("utf-8", errors="replace")
        live["served_mjs"] = r.status
        live["served_image_2"] = "inputs.image_2" in served or "image_2=[" in served
        live["served_roles"] = "<Picture 1>=시작 프레임" in served
    with urllib.request.urlopen("http://127.0.0.1:8188/mobile", timeout=8) as r:
        page = r.read().decode("utf-8", errors="replace")
        live["mobile_html"] = r.status
        live["html_bust_live"] = "writer-multiref" in page
    with urllib.request.urlopen("http://127.0.0.1:8188/object_info/H3QueuedPromptWriter", timeout=8) as r:
        info = json.loads(r.read().decode())
        node = info.get("H3QueuedPromptWriter") or {}
        optional = ((node.get("input") or {}).get("optional")) or {}
        live["writer_has_image_2"] = "image_2" in optional
except Exception as exc:  # noqa: BLE001
    live["error"] = str(exc)

try:
    with urllib.request.urlopen("http://127.0.0.1:8188/system_stats", timeout=8) as r:
        live["system_stats_after"] = r.status
except Exception as exc:  # noqa: BLE001
    live["system_stats_after_error"] = str(exc)

report = {
    "checks": checks,
    "live": live,
    "ok": all(checks.values())
    and live.get("system_stats") == 200
    and live.get("system_stats_after") == 200
    and live.get("served_image_2") is True
    and live.get("writer_has_image_2") is True
    and live.get("html_bust_live") is True,
}
(OUT / "smoke.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
raise SystemExit(0 if report["ok"] else 1)
