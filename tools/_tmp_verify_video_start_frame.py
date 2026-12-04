"""Static + live smoke: video start image preferred for Writer + first-frame lock wiring."""
from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "benchmarks" / "video_start_frame_20261204"
OUT.mkdir(parents=True, exist_ok=True)

mjs = (ROOT / "custom_nodes/comfyui-phone-studio/studio.mjs").read_text(encoding="utf-8")
direct = (ROOT / "custom_nodes/comfyui-h3-direct-video/__init__.py").read_text(encoding="utf-8")

checks = {
    "writer_continuity_note": "[시작 프레임 고정]" in mjs,
    "opening_hold": "OPENING_HOLD_FRAMES" in direct,
    "writer_prefers_job_start": "Prefer the job's attached start/end frame" in mjs,
    "writer_video_start_branch": "k==='video'&&d.branch==='ref'" in mjs
    and "if(image&&mode==='T2VA')mode='I2VA'" in mjs,
    "writer_hint_video_start": "videoStart?'이 영상의 시작 이미지" in mjs,
    "graph_lock_node": "H3LockFirstFrame" in mjs and "첫 프레임 픽셀 고정" in mjs,
    "graph_lock_wires_create": "n(28).images=['91',0]" in mjs,
    "direct_opening_lock": "OPENING LOCK" in direct,
    "direct_soft_roles_only": 'soft_roles = [role for role in ("person", "background") if role in references]'
    in direct,
    "direct_lock_class": "class H3LockFirstFrame" in direct,
    "direct_stretch": "def stretch_to_canvas" in direct,
}

# Soft refs must not include first_frame key in Ref2VA mapping.
soft_block = re.search(
    r"Soft Ref2VA pictures.*?MiniMaxH3ReferenceToVideo\.execute\((.*?)\)",
    direct,
    re.S,
)
soft_call = soft_block.group(1) if soft_block else ""
checks["soft_refs_exclude_first"] = (
    "soft_roles" in soft_call and "references.values()" not in soft_call
)

live = {}
try:
    with urllib.request.urlopen("http://127.0.0.1:8188/system_stats", timeout=8) as r:
        live["system_stats"] = r.status
    with urllib.request.urlopen("http://127.0.0.1:8188/mobile/studio.mjs", timeout=8) as r:
        served = r.read().decode("utf-8", errors="replace")
        live["served_status"] = r.status
        live["served_writer_prefer"] = "Prefer the job's attached start/end frame" in served
        live["served_lock_node"] = "H3LockFirstFrame" in served
    with urllib.request.urlopen("http://127.0.0.1:8188/object_info/H3LockFirstFrame", timeout=8) as r:
        info = json.loads(r.read().decode())
        live["lock_node_registered"] = "H3LockFirstFrame" in info
    with urllib.request.urlopen("http://127.0.0.1:8188/object_info/H3DirectPOVConditioning", timeout=8) as r:
        live["pov_node"] = r.status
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
    and live.get("served_writer_prefer") is True
    and live.get("served_lock_node") is True
    and live.get("lock_node_registered") is True,
}
(OUT / "smoke.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
if not report["ok"]:
    raise SystemExit(1)

