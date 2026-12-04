"""Direct H3 prompting with explicit first-frame/person/background reference roles."""
import math
import logging
import re
from pathlib import Path

import folder_paths
import torch
import comfy.model_management as mm
import comfy.utils
from comfy_extras.nodes_custom_sampler import SamplerCustomAdvanced
from h3_action_pacing import action_pacing
from h3_camera import ALLOW_CAMERA, FOLLOW_CAMERA, LOCK_CAMERA, LOCKED_CAMERA_TEXT, camera_policy
from h3_camera import CAMERA_OPTIONS, CUT_OPTIONS, CONTINUOUS, CONTINUOUS_TEXT, NO_DIRECTION
from nodes import LoadImage
from comfy_api.latest import ComfyExtension, io
from comfy_extras.nodes_minimax_h3 import (
    MiniMaxH3AddGuide, MiniMaxH3ImageToVideo, MiniMaxH3ReferenceToVideo, align_frame_count,
)


WEB_DIRECTORY = "./web"
TEXT_MODE = "텍스트 → 영상"
REFERENCE_MODE = "Reference → 영상"
NO_IMAGE = "(이미지 선택 안 함)"
AUTO_SHOTS = "자동 · 요청 없으면 원테이크"
ONE_SHOT = "원테이크 고정"
ALLOW_CUTS = "컷 전환 허용"
SINGLE_SHOT_TEXT = "One continuous uninterrupted shot, with no cuts or scene transitions."
MPOV_TRIGGER = "mpov, first-person perspective pov video"
POV_CAMERA = (
    "The opening image is frame zero, seen through my own eyes. Keep that same eye-level first-person "
    "viewpoint in one continuous take, never an external view of me. Camera motion follows only my natural head or body movement "
    "as the action requires. Show my hands or body only when the action brings them into view. "
    "Keep the other person's actions distinct from mine. Continue naturally from the opening; "
    "the ending follows the action freely.\n\n"
)
QUOTED_TEXT = re.compile(r'"[^"\n]*"|“[^”\n]*”|‘[^’\n]*’|(?<!\w)\x27[^\n]*?\x27(?!\w)')
CUT_TERMS = r"(?:cuts?|montage|scene (?:transitions?|changes?)|shot (?:transitions?|changes?)|jump cuts?|hard cuts?|cross[- ]?fades?|dissolves?|(?:multiple|two|three|[2-9])\s+(?:shots?|scenes?|cuts?))"
NEGATED_CUTS = re.compile(
    rf"\b(?:no|without|avoid|never|do not|don't)\s+(?:(?:use|add|include|insert|any|a|the)\s+)*{CUT_TERMS}(?:(?:\s*[,/]\s*|\s+(?:or|and)\s+){CUT_TERMS})*"
    r"|(?:컷\s*전환|장면\s*전환|씬\s*전환|샷\s*전환|컷|몽타주|교차\s*편집|디졸브|페이드\s*(?:인|아웃))\s*(?:을|를|이|가|은|는|도)?\s*(?:(?:요청|추가|사용)\s*)?(?:없\w*|없이|금지|불가|하지\s*말\w*|하지\s*않\w*|넣지\s*말\w*|쓰지\s*말\w*|원하지\s*않\w*)",
    re.IGNORECASE,
)
CUT_REQUEST = re.compile(
    r"\b(?:cut\s+to|(?:jump|hard|match|smash)\s+cut|montage|cross[- ]?fade|dissolve|fade\s+(?:in|out|to)|(?:scene|shot)\s+(?:transitions?|changes?))\b"
    r"|\b(?:multiple|multi[- ]?shot|two|three|four|five|[2-9]|\d{2,})\s*(?:shots?|scenes?|cuts?)\b"
    r"|\b(?:shot|scene)\s*#?\s*(?:[2-9]|\d{2,})\b|\b(?:second|third|fourth)\s+(?:shot|scene)\b"
    r"|(?:컷|장면|씬|샷)\s*(?:전환|교체|변경|분할)|다른\s*(?:장면|씬|샷)(?:으로|로)"
    r"|(?:여러|다중|두|세|네|다섯|[2-9]|\d{2,})\s*(?:개(?:의)?\s*)?(?:컷|샷|씬|장면)"
    r"|(?:두\s*번째|세\s*번째|[2-9]\s*번(?:째)?)\s*(?:샷|씬|컷|장면)"
    r"|(?:컷|샷|씬|장면)\s*(?:[2-9]|\d{2,})\b|컷\s*투|몽타주|교차\s*편집|디졸브|페이드\s*(?:인|아웃)",
    re.IGNORECASE,
)
AUTO_RATIO = "자동 · 텍스트 16:9 / 참조 이미지 비율"
RATIOS = {
    "16:9 가로": (16, 9), "9:16 세로": (9, 16), "1:1 정사각": (1, 1),
    "4:3 가로": (4, 3), "3:4 세로": (3, 4), "3:2 사진 가로": (3, 2), "2:3 사진 세로": (2, 3),
}


def input_images():
    root = Path(folder_paths.get_input_directory())
    extensions = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
    return [NO_IMAGE] + sorted(path.relative_to(root).as_posix() for path in root.rglob("*")
                               if path.is_file() and path.suffix.lower() in extensions)


def reference_path(image):
    root = Path(folder_paths.get_input_directory()).resolve()
    path = (root / image).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("참조 이미지를 업로드하거나 ComfyUI/input 안의 이미지를 선택해 주세요.")
    return path


def shot_policy(prompt, shot_mode):
    if shot_mode == NO_DIRECTION:
        return "", NO_DIRECTION, False
    if shot_mode == CONTINUOUS:
        return CONTINUOUS_TEXT + "\n\n", CONTINUOUS, True
    instructions = NEGATED_CUTS.sub(" ", QUOTED_TEXT.sub(" ", prompt))
    if shot_mode == ALLOW_CUTS or (shot_mode == AUTO_SHOTS and CUT_REQUEST.search(instructions)):
        return "", "컷 전환 허용 · 입력 구성 유지", False
    prefix = "" if SINGLE_SHOT_TEXT.lower() in prompt.lower() else f"SHOT STRUCTURE: {SINGLE_SHOT_TEXT} Any camera movement remains within this same continuous take.\n\n"
    return prefix, "원테이크 · 컷 전환 없음", True


def ending_policy(duration, has_last_frame, direct_cuts=True):
    action_deadline = duration - 1.5
    ending = (
        f"ENDING AND PACING: Within this {duration:.2f}-second clip, complete the requested actions and spoken lines by approximately {action_deadline:.2f} seconds. "
        "Reserve the final 1.5 seconds for a natural settled ending after the action is complete. "
        "Maintain the completed pose and scene with only permitted natural micro-movements; do not start a new action or spoken line during this closing beat. "
        "Pace the existing action sequence to fit this time budget without dropping requested actions or dialogue, cutting off a movement or a sentence, or unnaturally speeding it up. "
        "This closing beat is included in the total duration, not extra footage. "
    )
    if direct_cuts:
        ending += "Do not add an unrequested cut, fade, freeze-frame or loop to create it. "
    if has_last_frame:
        ending += "Reach the last-frame reference composition before the closing beat, then maintain it naturally through the final frame. "
    return ending + "\n\n"


def role_prompt(prompt, soft_roles, continuous=True, first_locked=False, last_locked=False):
    # Start/end frames are endpoint guides (AddGuide / ImageToVideo), not soft <Picture> refs.
    # Soft pictures are identity/environment only so a character sheet cannot replace the opening.
    roles = []
    if first_locked:
        roles.append(
            "OPENING LOCK: The video's first frame is fixed to the supplied start image. "
            "Begin from that exact composition, pose, wardrobe placement and layout. "
            "Keep that same location, lighting, wardrobe and camera setup for the whole clip while the requested action plays. "
            "If the user prompt names a different room or background, ignore that conflict and stay in the opening place. "
            "Soft reference pictures are for identity or environment only — do not replace the opening with a sheet pose or a new scene."
        )
    if last_locked:
        progression = (
            "Connect the starting scene to this ending with continuous physically plausible motion."
            if continuous else
            "Follow the user's requested shot structure to reach this ending."
        )
        roles.append(
            "ENDING LOCK: End on the supplied last-frame guide composition, subject placement, pose and environment. "
            f"{progression} Do not treat the last-frame guide as the opening."
        )
    for index, role in enumerate(soft_roles, 1):
        tag = f"<Picture {index}>"
        if role in ("person", "person_right") and "person_right" in soft_roles:
            side = "left" if role == "person" else "right"
            home = "the opening first-frame guide" if first_locked else "<Picture 1>"
            roles.append(
                f"{tag} is the identity and clothing of the person whose face starts on the {side} in {home}. "
                "Track this same person as they move. Keep their appearance separate from the other subject. "
                "Do not add people or copy the sheet layout."
            )
        elif role == "person":
            roles.append(
                f"Use {tag} only as the person reference: preserve the subject's identity, appearance and clothing. "
                "Do not copy this image's background, pose or framing; this is not an extra person."
            )
        else:
            roles.append(
                f"Use {tag} only as the background/environment reference: preserve its scene and spatial layout. "
                "Do not copy incidental people from this image."
            )
    if any(role in soft_roles for role in ("person", "person_right")):
        roles.append(
            "For a multi-view character sheet, use the portrait close-up alone for facial identity "
            "and the body views for wardrobe and proportions."
        )
    if not first_locked:
        roles.append(
            "No first-frame anchor is selected. The reference does not require the same starting pose, "
            "exact framing or camera viewpoint."
        )
    return "REFERENCE BINDING (separate role images):\n" + "\n".join(roles) + "\n\nUSER PROMPT (unchanged):\n" + prompt


def stretch_to_canvas(image, width, height):
    samples = image[..., :3].movedim(-1, 1)
    samples = comfy.utils.common_upscale(samples, width, height, "lanczos", "disabled")
    return samples.movedim(1, -1)


# MiniMax guide clips snap to 17k+5 lengths (5, 22, 39…). A short hold keeps early frames on the start image.
OPENING_HOLD_FRAMES = 22


def opening_guide_image(image, width, height, hold_frames=OPENING_HOLD_FRAMES):
    frame = stretch_to_canvas(image[:1], width, height)
    if hold_frames <= 1:
        return frame
    return frame.repeat(hold_frames, 1, 1, 1)


class _DirectConditioning:
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="H3DirectVideoConditioning", display_name="H3 다이렉트 · 텍스트 / Reference",
            category="MiniMax/Direct Video",
            description="Uses native H3 conditioning. Defaults to one continuous take unless cuts are requested, and reserves 1.5 seconds within the clip for a completed, settled ending. User text is preserved; no LLM is used.",
            inputs=[
                io.Clip.Input("clip"), io.Vae.Input("vae"),
                io.String.Input("prompt", multiline=True, force_input=True),
                io.Combo.Input("mode", options=[TEXT_MODE, REFERENCE_MODE], default=TEXT_MODE, display_name="생성 모드"),
                io.Combo.Input("image", options=input_images(), default=NO_IMAGE, display_name="첫 프레임 이미지"),
                io.Boolean.Input("first_frame", default=True, display_name="첫 프레임 고정"),
                io.Boolean.Input("person", default=False, display_name="인물 참조"),
                io.Boolean.Input("background", default=False, display_name="배경 참조"),
                io.Combo.Input("aspect_ratio", options=[AUTO_RATIO] + list(RATIOS), default=AUTO_RATIO, display_name="화면 비율"),
                io.Float.Input("scale", default=0.75, min=0.25, max=1.5, step=0.05, display_name="기준 해상도 배율",
                               tooltip="1배는 1344×768 픽셀 면적 기준. 가로·세로 길이에 배율을 적용하고 32의 배수로 맞춥니다."),
                io.Float.Input("seconds", default=5.0, min=5.0, max=15.0, step=0.5, display_name="영상 길이 · 초",
                               tooltip="H3의 24fps / 17k+5 프레임 격자에 맞춰 실제 길이가 조금 늘어날 수 있습니다."),
                io.Combo.Input("ref_image_size", options=["match", "max"], default="match", display_name="참조 인코딩 크기",
                               tooltip="match는 생성 해상도 면적에 맞춰 참조를 줄입니다. max는 참조 토큰과 처리 시간이 늘어납니다."),
                io.Combo.Input("person_image", options=input_images(), default=NO_IMAGE, display_name="인물 참조 이미지", optional=True),
                io.Combo.Input("background_image", options=input_images(), default=NO_IMAGE, display_name="배경 참조 이미지", optional=True),
                io.Boolean.Input("last_frame", default=False, display_name="마지막 프레임 고정", optional=True),
                io.Combo.Input("last_frame_image", options=input_images(), default=NO_IMAGE, display_name="마지막 프레임 이미지", optional=True),
                io.Combo.Input("shot_mode", options=[*CUT_OPTIONS, AUTO_SHOTS, ONE_SHOT, ALLOW_CUTS], default=AUTO_SHOTS,
                               display_name="컷 구성", optional=True,
                               tooltip="자동: 한국어·영어의 컷/여러 샷 요청이 없으면 원테이크 지시를 추가합니다. 애매한 표현은 원테이크 고정 또는 컷 전환 허용으로 직접 지정하세요."),
                io.Combo.Input("camera_mode", options=[*CAMERA_OPTIONS, LOCK_CAMERA, ALLOW_CAMERA, FOLLOW_CAMERA], default=LOCK_CAMERA,
                               display_name="카메라 · 앵글·화각", optional=True,
                               tooltip="강한 고정은 본문의 줌/카메라 이동 지시보다 우선합니다. 인터뷰에서 고른 움직임을 쓰려면 허용 또는 프롬프트 따르기를 선택하세요. 추가 지시 없음은 카메라 문구를 넣지 않습니다."),
            ],
            outputs=[io.Conditioning.Output("positive"), io.Latent.Output("latent"),
                     io.Int.Output("model_index"), io.String.Output("effective_prompt"), io.String.Output("info")],
        )

    @classmethod
    def fingerprint_inputs(cls, mode, image, first_frame=True, person=False, background=False,
                           person_image=NO_IMAGE, background_image=NO_IMAGE, last_frame=False, last_frame_image=NO_IMAGE, **kwargs):
        if mode == REFERENCE_MODE:
            images = [name for enabled, name in [(first_frame, image), (last_frame, last_frame_image), (person, person_image), (background, background_image)] if enabled]
            for name in images:
                reference_path(name)
            return tuple(LoadImage.IS_CHANGED(name) for name in images)
        return None

    @classmethod
    def execute(cls, clip, vae, prompt, mode, image, first_frame, person, background,
                aspect_ratio, scale, seconds, ref_image_size, person_image=NO_IMAGE, background_image=NO_IMAGE,
                last_frame=False, last_frame_image=NO_IMAGE, shot_mode=AUTO_SHOTS, camera_mode=LOCK_CAMERA, pov=False):
        if not prompt.strip():
            raise ValueError("왼쪽 직접 영상 프롬프트에 원하는 영상 내용을 입력해 주세요.")
        if pov:
            if image == NO_IMAGE:
                raise ValueError("POV를 사용하려면 촬영자 시점의 첫 프레임 이미지를 선택해 주세요.")
            mode, first_frame, last_frame, person, background = REFERENCE_MODE, True, False, False, False
            if shot_mode not in CUT_OPTIONS:
                shot_mode = ONE_SHOT
        references = {}
        if mode == REFERENCE_MODE:
            if not any((first_frame, last_frame, person, background)):
                raise ValueError("Reference에서 첫 프레임·마지막 프레임·인물·배경 역할을 하나 이상 선택해 주세요.")
            for role, enabled, name in [("first_frame", first_frame, image), ("last_frame", last_frame, last_frame_image), ("person", person, person_image), ("background", background, background_image)]:
                if enabled:
                    if name == NO_IMAGE:
                        raise ValueError(f"{role} 역할의 이미지를 첨부하거나 해당 역할을 꺼 주세요.")
                    reference_path(name)
                    references[role] = LoadImage().load_image(name)[0][:1]
        if aspect_ratio == AUTO_RATIO:
            reference = next(iter(references.values()), None)
            ratio = reference.shape[2] / reference.shape[1] if reference is not None else 16 / 9
        else:
            width_ratio, height_ratio = RATIOS[aspect_ratio]
            ratio = width_ratio / height_ratio
        area = 1344 * 768 * scale * scale
        width = max(32, round(math.sqrt(area * ratio) / 32) * 32)
        height = max(32, round(math.sqrt(area / ratio) / 32) * 32)
        length = align_frame_count(round(seconds * 24))
        shot_prefix, shot_info, continuous = shot_policy(prompt, shot_mode)
        ending_prefix = "" if pov else ending_policy(length / 24, "last_frame" in references, shot_mode != NO_DIRECTION)
        camera_prefix = camera_policy(camera_mode)
        if pov:
            viewpoint = ("The opening image is frame zero, seen through my own eyes. Keep the first-person viewpoint. "
                         "Show my hands or body only when the action brings them into view. Keep the other person's actions distinct from mine.\n\n")
            if camera_mode not in CAMERA_OPTIONS and shot_mode not in CUT_OPTIONS:
                camera_prefix = MPOV_TRIGGER + ". " + POV_CAMERA
            else:
                camera_prefix = MPOV_TRIGGER + ". " + viewpoint + camera_prefix
        direction = camera_prefix + shot_prefix + ending_prefix + action_pacing(seconds) + "\n\n"
        effective_prompt = direction + prompt
        model_index = 0
        if not references:
            output = MiniMaxH3ImageToVideo.execute(clip, vae, effective_prompt, width, height, length)
            positive, latent = output.args
            role_names = "참조 이미지 사용 안 함"
        else:
            if pov:
                # The native first-frame encoder accepts an image directly, without reference tags.
                body = prompt.lstrip()
                if body.lower().startswith(MPOV_TRIGGER):
                    body = body[len(MPOV_TRIGGER):].lstrip(" .,;:\r\n")
                effective_prompt = direction + body
            else:
                soft_roles = [role for role in ("person", "background") if role in references]
                effective_prompt = direction + role_prompt(
                    prompt, soft_roles, continuous,
                    first_locked="first_frame" in references,
                    last_locked="last_frame" in references,
                )
            if person or background:
                model_index = 1
                # Soft Ref2VA pictures: identity/environment only. Start/end stay endpoint guides.
                soft_roles = [role for role in ("person", "background") if role in references]
                output = MiniMaxH3ReferenceToVideo.execute(
                    clip=clip, prompt=effective_prompt, width=width, height=height, length=length,
                    ref_image_size=ref_image_size, vae=vae,
                    ref_images={f"ref_image_{i}": references[role] for i, role in enumerate(soft_roles)},
                )
                positive, latent = output.args
                if first_frame:
                    first = references["first_frame"]
                    if isinstance(first, torch.Tensor):
                        first = opening_guide_image(first, width, height)
                    positive = MiniMaxH3AddGuide.execute(
                        positive=positive, latent=latent, frame_idx=0, vae=vae, image=first,
                    ).args[0]
                if last_frame:
                    last = references["last_frame"]
                    if isinstance(last, torch.Tensor):
                        last = stretch_to_canvas(last, width, height)
                    positive = MiniMaxH3AddGuide.execute(
                        positive=positive, latent=latent, frame_idx=-1, vae=vae, image=last,
                    ).args[0]
            else:
                output = MiniMaxH3ImageToVideo.execute(
                    clip, vae, effective_prompt, width, height, length,
                    first_frame=references.get("first_frame"), last_frame=references.get("last_frame"),
                )
                positive, latent = output.args
            role_names = " + ".join(label for enabled, label in [(first_frame, "첫 프레임"), (last_frame, "마지막 프레임"), (person, "인물"), (background, "배경")] if enabled)
        ending_info = "자유 엔딩 · MPOV 1.0" if pov else "동작 완료 후 마지막 1.5초 여유 (총 길이에 포함)"
        info = (f"{mode} | {role_names}\n카메라: {camera_mode}\n{shot_info} · {ending_info}\n{width}×{height} · {scale:g}배 · 24fps · {length}프레임 · 실제 {length / 24:.3f}초\n"
                f"자동 모델: {'Ref2VA' if model_index else 'FL2VA (T2V / 첫 프레임)'} · 사용자 프롬프트 본문 유지")
        return io.NodeOutput(positive, latent, model_index, effective_prompt, info)


class H3DirectVideoConditioning(_DirectConditioning, io.ComfyNode):
    pass


class H3DirectPOVConditioning(_DirectConditioning, io.ComfyNode):
    @classmethod
    def define_schema(cls):
        schema = super().define_schema()
        schema.node_id = "H3DirectPOVConditioning"
        schema.display_name = "H3 다이렉트 · 첫 프레임 / POV"
        schema.inputs.append(io.Boolean.Input("pov", optional=True, default=False, display_name="POV 전용 · 남성 1인칭",
            tooltip="켬: 첫 사진만 고정 · 촬영자 눈높이 원테이크 · 자유 엔딩 · 전용 MPOV LoRA 1.0. 끔: 기존 역할·카메라·LoRA 적용."))
        schema.outputs.append(io.Int.Output("pov_index"))
        return schema

    @classmethod
    def fingerprint_inputs(cls, mode, image, pov=False, **kwargs):
        if pov:
            if image == NO_IMAGE:
                return None
            reference_path(image)
            return LoadImage.IS_CHANGED(image)
        return super().fingerprint_inputs(mode, image, **kwargs)

    @classmethod
    def execute(cls, pov=False, **kwargs):
        result = super().execute(pov=pov, **kwargs)
        return io.NodeOutput(*result.args, int(pov))


class H3OffloadSampler(SamplerCustomAdvanced):
    @classmethod
    def define_schema(cls):
        schema = super().define_schema()
        schema.node_id = "H3OffloadSampler"
        schema.display_name = "H3 샘플링 · 인코더와 영상 VAE 해제"
        schema.inputs.extend([io.Clip.Input("clip"), io.Vae.Input("vae")])
        return schema

    @classmethod
    def execute(cls, noise, guider, sampler, sigmas, latent_image, clip, vae):
        # Conditioning and frame guides are complete. Decode will reload this same VAE.
        for patcher in (clip.patcher, vae.patcher):
            mm.unload_model_and_clones(patcher, unload_additional_models=False)
        logging.info("[H3 sampler] Released text encoder and video VAE before sampling")
        return super().execute(noise, guider, sampler, sigmas, latent_image)


class H3LockFirstFrame(io.ComfyNode):
    """Replace decoded frame 0 with the attached start image (I2V pixel lock)."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="H3LockFirstFrame",
            display_name="H3 · 첫 프레임 픽셀 고정",
            category="MiniMax/Direct Video",
            description="Replace the first decoded video frame with the attached start image so openings match the source photo.",
            inputs=[
                io.Image.Input("images"),
                io.Image.Input("first_frame"),
                io.Boolean.Input("lock", default=True, display_name="첫 프레임 고정"),
            ],
            outputs=[io.Image.Output("images")],
        )

    @classmethod
    def execute(cls, images, first_frame, lock=True):
        if not lock or first_frame is None or images.shape[0] < 1:
            return io.NodeOutput(images)
        height, width = int(images.shape[1]), int(images.shape[2])
        opening = stretch_to_canvas(first_frame[:1], width, height).to(device=images.device, dtype=images.dtype)
        return io.NodeOutput(torch.cat((opening, images[1:]), dim=0))


class DirectVideoExtension(ComfyExtension):
    async def get_node_list(self):
        return [H3DirectVideoConditioning, H3DirectPOVConditioning, H3OffloadSampler, H3LockFirstFrame]


async def comfy_entrypoint():
    return DirectVideoExtension()
