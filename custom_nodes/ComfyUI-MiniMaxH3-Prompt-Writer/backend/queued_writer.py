"""Run the existing Writer as a dependency of a queued video workflow."""
import asyncio
import json
import time
from uuid import uuid4

from PIL import Image
import comfy.model_management as memory
from server import PromptServer

from . import routes


def _save_writer_image(session, image):
    path = routes.CACHE_ROOT / session / str(uuid4()) / "original.png"
    path.parent.mkdir(parents=True)
    pixels = image[0].detach().cpu().clamp(0, 1).mul(255).round().byte().numpy()
    Image.fromarray(pixels).save(path)
    return path


class H3QueuedPromptWriter:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "brief": ("STRING", {"multiline": True}), "model_id": ("STRING",),
            "mode": (["T2VA", "I2VA", "Reference"],), "thinking": ("BOOLEAN",),
            "auto_vram": ("BOOLEAN",), "aspect_ratio": ("STRING",),
            "duration_seconds": ("FLOAT", {"min": 0.01, "max": 20.0}),
        }, "optional": {
            "image": ("IMAGE",),
            # Optional second still (character sheet). With `image`, forces Reference mode:
            # Picture 1 = start / place, Picture 2 = identity.
            "image_2": ("IMAGE",),
            "source_video": ("VIDEO",),
            "shot_mode": ("STRING", {"default": ""}), "camera_mode": ("STRING", {"default": ""}),
        }}

    RETURN_TYPES = ("STRING", "VIDEO")
    RETURN_NAMES = ("작성한 프롬프트", "이어갈 원본 영상")
    FUNCTION = "write"
    CATEGORY = "H3 Prompt Writer"

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return float("nan")

    def write(self, brief, model_id, mode, thinking, auto_vram, aspect_ratio, duration_seconds,
              image=None, image_2=None, source_video=None, shot_mode="", camera_mode=""):
        if mode != "T2VA" and image is None:
            raise ValueError("Writer 입력 방식에 사용할 이미지를 선택하세요.")
        # Start + sheet: Reference so both stills become <Picture 1>/<Picture 2>.
        if image is not None and image_2 is not None:
            mode = "Reference"
        session = str(uuid4())
        while True:
            memory.throw_exception_if_processing_interrupted()
            request_id = routes._claim_generation_request()
            if request_id:
                break
            time.sleep(0.25)
        try:
            if auto_vram:
                memory.unload_all_models()
                memory.soft_empty_cache()
            if mode != "T2VA":
                path = _save_writer_image(session, image)
                routes.STORE.add(session, mode, path.name, "image/png", path)
                if image_2 is not None:
                    path2 = _save_writer_image(session, image_2)
                    routes.STORE.add(session, mode, path2.name, "image/png", path2)
            memory.throw_exception_if_processing_interrupted()
            body = {"session_id": session, "mode": mode, "creative_brief": brief, "model_id": model_id,
                    "format_source": "workflow", "aspect_ratio": aspect_ratio, "duration_seconds": duration_seconds,
                    "thinking": thinking, "unload_after": True, "shot_mode": shot_mode, "camera_mode": camera_mode}
            if mode == "Reference" and image is not None:
                # Picture 1 is the opening still; continue from that view.
                body["first_picture_role"] = "first"
            loop = PromptServer.instance.loop
            future = asyncio.run_coroutine_threadsafe(routes._generate_body(body, request_id=request_id), loop)
            cancelled = False
            while not future.done():
                if not cancelled and memory.processing_interrupted():
                    cancelled = True
                    asyncio.run_coroutine_threadsafe(self._cancel_owned(request_id), loop)
                time.sleep(0.2)
            memory.throw_exception_if_processing_interrupted()
            response = future.result()
            payload = json.loads(response.body)
            if response.status != 200 or not payload.get("prompt", "").strip():
                raise RuntimeError(payload.get("error", {}).get("message") or "Writer에서 프롬프트를 받지 못했습니다.")
            text = payload["prompt"]
            return {"ui": {"text": [text]}, "result": (text, source_video)}
        finally:
            routes.STORE.clear(session)
            routes._release_generation_request(request_id)

    @staticmethod
    async def _cancel_owned(request_id):
        if routes.STATE["active_request_id"] == request_id:
            await routes.cancel(None)
