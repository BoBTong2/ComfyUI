"""Composition and QwenVL writing instructions for the Civitai dual-mode graph."""

SHEET = "캐릭터 시트 · 얼굴 / 전신 앞 / 전신 뒤"
SHEET_SCENE = "시트 참조 · 다른 장면/행동"
POV = "1인칭 POV · 촬영자 눈높이"
IPHONE = "아이폰 핸드헬드 · 일상 사진"
NONE = "없음 · 원작 방식"
SINGLE = "한 장으로 생성"
SEPARATE = "세 시점 따로 생성"
SHEET_ENGINE_KREA = "Krea 2"
SHEET_ENGINE_QWEN = "Qwen 2.1"
SHEET_ENGINES = (SHEET_ENGINE_KREA, SHEET_ENGINE_QWEN)
SINGLE_LAYOUT = (
    "Landscape photographic model sheet on a pure white seamless studio backdrop. A large beauty headshot of the subject at the LEFT, a small "
    "standing full-length FRONT view in the MIDDLE with the entire head and face visible, and a full-length BACK view at the RIGHT. "
    "Photograph both standing views from the same camera distance and height, crown to soles. "
    "Align both shoulder lines and both pairs of shoes. Leave white wall above both heads and white floor below the shoes. Both pairs of shoes and their shadows "
    "are surrounded by floor on all sides. Matching scale and outfit. Middle: natural standing portrait facing the camera with visible contrapposto "
    "weight shift and relaxed arms, both eyes open looking straight at the camera — not feet-together attention, not a mannequin. Right: head aligned with shoulders, nose pointing straight away "
    "from the lens, only the back of the hair and nape visible, back of the same outfit, heels facing viewer. "
    "Left: head and collarbones at much larger scale, both eyes open looking straight into the lens. Soft even light, pure white sweep, no writing or boxes."
)
LAYOUTS = {
    SHEET: ("A studio character reference sheet of the same person and outfit in exactly three adjacent "
            "equal-width photographs on a pure white seamless backdrop. Left: a close frontal portrait from crown to collarbones, "
            "both eyes open looking straight at the camera. Middle: "
            "front clothing view from the base of the neck to both shoes, with the head entirely outside the frame. Only the left view shows a face. Right: full-length rear view including the back "
            "of the head and both shoes. Center each subject horizontally within their own panel with "
            "balanced margins on both sides. Even soft lighting, pure white backdrop, no lettering."),
    SHEET_SCENE: ("A single finished photograph of one person in a real location — not a character sheet, "
                  "montage, three-panel layout, or plain grey studio backdrop. One camera view, natural light "
                  "and environment matching the requested action and setting."),
    POV: ("A single photograph from the viewer's literal first-person perspective, through their own eyes. "
          "Frame the scene from where the viewer stands or sits. The viewer is behind the viewpoint. "
          "Include the viewer's own limbs only when the requested action calls for them."),
    IPHONE: ("A single candid handheld iPhone photograph. Natural available light, a smartphone main-camera "
             "perspective, casual off-center framing, realistic detail and a small natural handheld tilt."),
}
# Always appended to photo-mode instructions so an uploaded character sheet is read for identity
# even when the composition preset is 「없음」(phone studio has no separate sheet-loader slot).
SHEET_REFERENCE_CLAUSE = (
    "\nIf the reference is a character sheet, all views show ONE person. "
    "Take facial identity only from the face close-up. Use the body views for build, clothing and accessories. Discard the sheet's layout, "
    "studio backdrop and demonstration poses. Describe that person performing the requested "
    "action in the new setting. If it is a single photograph, retain details compatible with the request."
)
# Sheet *generation* from a normal photo: extract identity; do not restage into a new scene.
SHEET_BUILD_CLAUSE = (
    "\nThe attached image is a photograph of ONE person used as the identity source for a studio character sheet. "
    "Preserve their exact face (age, face shape, eyes, nose, lips, skin tone), hair (color, length, style, parting) "
    "and every visible clothing item (type, color, material, fit, footwear, accessories, jewelry). "
    "Do not invent a different person, hair color, or wardrobe. Restage onto a pure white studio backdrop as natural "
    "standing portrait views with both eyes open looking straight at the camera in face and front panels; "
    "appearance and outfit must stay the same."
)


class KreaCompositionPreset:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "preset": ([*LAYOUTS, NONE], {"display_name":"사진 프리셋",
                "tooltip":"없음을 선택하면 자세·배경 요청을 건너뛰고 선택된 instruction만 사용합니다."}),
            "scene_request": ("STRING", {"default":"", "multiline":True, "display_name":"자세·배경 요청",
                "placeholder":"예: 인물이 도서관 창가에 앉아 내 쪽으로 노란 종이컵을 건넨다."}),
            "text_instruction": ("STRING", {"forceInput":True}),
            "photo_instruction": ("STRING", {"forceInput":True}),
        }, "optional": {"sheet_method": ([SINGLE, SEPARATE], {"default": SINGLE, "display_name": "시트 생성 방식"})}}

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("구도", "모드 A 작성 지시", "모드 B 사진 지시")
    FUNCTION = "compose"
    CATEGORY = "Krea2"

    def compose(self, preset, scene_request, text_instruction, photo_instruction, sheet_method=SINGLE):
        if preset == NONE:
            return "", text_instruction, photo_instruction + SHEET_REFERENCE_CLAUSE
        layout = LAYOUTS[preset]
        shared = ("\nTarget photographic composition: " + layout +
                  "\nWrite one concise English image prompt. Preserve the specified actor, target, "
                  "pose, setting and wardrobe. Follow the requested scene over source-image staging or "
                  "style examples. Do not add unrequested people, visible limbs, props or text.")
        if preset == SHEET:
            if sheet_method == SINGLE:
                layout = SINGLE_LAYOUT
            shared = ("\nDescribe the single subject for a studio character reference in English. "
                      "Faithfully preserve facial identity and every visible clothing color and accessory from the reference photograph. "
                      "Do not change hair color, face, age or outfit. The renderer supplies natural standing studio portraits, "
                      "open eyes looking at the camera for face/front panels, and a pure white backdrop. "
                      "Write only the character description.")
        elif preset == SHEET_SCENE:
            shared = ("\nRestage the person from the character-sheet reference into the user's requested action and setting. "
                      "Preserve facial identity from the face close-up and body, clothing and accessories from the full-body views. "
                      "Discard the sheet's panel layout, white studio backdrop and demonstration poses. "
                      "Write one natural English photograph prompt of that same person doing the requested action in the new location. "
                      "Do not describe a reference sheet.")
        if scene_request.strip():
            shared += "\nUser's scene direction (translate faithfully to English): " + scene_request.strip()
        photo = photo_instruction + (SHEET_BUILD_CLAUSE if preset == SHEET else SHEET_REFERENCE_CLAUSE)
        return layout + " ", text_instruction + shared, photo + shared


class KreaSheetPrompt:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"text": ("STRING", {"forceInput": True}), "layout": ("STRING", {"forceInput": True})}}

    RETURN_TYPES = ("STRING",)
    FUNCTION = "format"
    CATEGORY = "Krea2"

    def format(self, text, layout):
        from character_sheet_framing import FRONT_FACING, SHEET_BACKDROP, STANDING_POSE
        if layout.strip() == SINGLE_LAYOUT:
            text = (SINGLE_LAYOUT + " " + STANDING_POSE + FRONT_FACING + SHEET_BACKDROP +
                    "Subject description: " + text)
        elif layout.strip() == LAYOUTS[SHEET]:
            text = ("One single full-length studio photograph, one standing person seen directly from the front. "
                    "Leave a clear margin above the head and below both shoes. "
                    + SHEET_BACKDROP + STANDING_POSE + FRONT_FACING +
                    "Character and clothing description: " + text +
                    " For this exposure render only the straight-on full body, head to toe, centered. "
                    "One camera view, one figure, no montage, no portrait inset.")
        return (text,)


class KreaSheetDecode:
    @classmethod
    def INPUT_TYPES(cls):
        import nodes
        inputs=nodes.VAEDecode.INPUT_TYPES()
        inputs["required"]["layout"]=("STRING",{"forceInput":True})
        return inputs

    RETURN_TYPES=("IMAGE",)
    FUNCTION="decode"
    CATEGORY="Krea2"

    def decode(self,vae,samples,layout):
        import nodes
        from character_sheet_framing import frame_sheet
        image,=nodes.VAEDecode().decode(vae,samples)
        if layout.strip() in (SINGLE_LAYOUT,LAYOUTS[SHEET]):
            image=frame_sheet(image,hide_front_face=layout.strip()==LAYOUTS[SHEET])
        return (image,)


class KreaSheetTextEncode:
    @classmethod
    def INPUT_TYPES(cls):
        import nodes
        inputs = nodes.CLIPTextEncode.INPUT_TYPES()
        inputs["required"]["layout"] = ("STRING", {"forceInput": True})
        return inputs

    RETURN_TYPES = ("CONDITIONING",)
    FUNCTION = "encode"
    CATEGORY = "Krea2"

    def encode(self, clip, text, layout):
        import nodes
        text, = KreaSheetPrompt().format(text, layout)
        return nodes.CLIPTextEncode().encode(clip, text)


class KreaSheetKSampler:
    RETURN_TYPES = ("LATENT",)
    FUNCTION = "sample"
    CATEGORY = "Krea2"

    @classmethod
    def INPUT_TYPES(cls):
        import nodes
        inputs = nodes.KSampler.INPUT_TYPES()
        inputs["required"].update({
            "layout": ("STRING", {"forceInput": True}),
            "vae": ("VAE",),
            "sheet_quality": (["20스텝", "20+12스텝"], {"display_name": "캐릭터 시트 생성 품질",
                "tooltip": "사진 프리셋이 캐릭터 시트일 때 적용합니다. 20+12는 1.5배 확대 후 디노이즈 0.15로 보정합니다."}),
        })
        inputs["optional"] = {
            "clip": ("CLIP",),
            "reference": ("IMAGE",),
            "scene": ("IMAGE", {"tooltip": "배경·장소 플레이트. 시트와 따로 넣어 ImageBatch 중앙크롭으로 얼굴 패널이 잘리지 않게 합니다."}),
            "prompt": ("STRING", {"forceInput": True,
                "tooltip": "장면 재배치 시 identity edit에 넣을 영문 프롬프트(보통 KreaSheetPrompt)."}),
            "sheet_engine": (list(SHEET_ENGINES), {
                "default": SHEET_ENGINE_KREA,
                "display_name": "시트 생성 엔진",
                "tooltip": "전신 앞/뒤 패널에 Krea 2 identity edit 또는 Qwen 2.1을 씁니다. 얼굴 초상은 항상 Qwen입니다.",
            }),
        }
        return inputs

    def sample(self, model, seed, steps, cfg, sampler_name, scheduler, positive, negative,
               latent_image, layout, vae, sheet_quality, denoise=1.0, clip=None, reference=None,
               scene=None, prompt=None, sheet_engine=SHEET_ENGINE_KREA):
        import nodes
        sampler = nodes.KSampler()
        engine = sheet_engine if sheet_engine in SHEET_ENGINES else SHEET_ENGINE_KREA
        sheet_layout = layout.strip() in (SINGLE_LAYOUT, LAYOUTS[SHEET])
        # With a photo reference, always build the three-panel sheet via identity edit — text-only
        # SINGLE_LAYOUT was inventing a different face/outfit from the QwenVL paraphrase.
        if sheet_layout and reference is not None:
            if clip is None:
                raise ValueError("캐릭터 시트의 세 시점을 그리려면 새로 저장된 Krea 2 워크플로우를 다시 열어 주세요.")
            return self.sheet(model, clip, vae, positive, negative, latent_image, seed, sheet_quality,
                              reference, engine)
        if layout.strip() == SINGLE_LAYOUT:
            def draw(source, count, strength):
                return sampler.sample(model, seed, count, 1.0, "euler", "simple", positive, negative, source, strength)
            base = draw(latent_image, 20, 1.0)
            if sheet_quality == "20스텝":
                return base
            image, = nodes.VAEDecode().decode(vae, base[0])
            image, = nodes.ImageScaleBy().upscale(image, "lanczos", 1.5)
            latent, = nodes.VAEEncode().encode(vae, image)
            return draw(latent, 12, 0.15)
        # Scene / POV / iPhone / none: attached photos must drive identity edit.
        # Plain KSampler ignored `reference` and only followed the QwenVL paraphrase — outfit could
        # match while the face drifted. ImageBatch also center-crops a wide sheet onto a portrait
        # plate and can drop the face close-up panel, so `scene` stays on a separate socket.
        if layout.strip() != LAYOUTS[SHEET]:
            if (reference is not None or scene is not None) and clip is not None and (prompt or "").strip():
                return self.restage(model, clip, vae, latent_image, seed, steps, cfg,
                                    sampler_name, scheduler, denoise, reference, prompt.strip(),
                                    layout, scene)
            return sampler.sample(model, seed, steps, cfg, sampler_name, scheduler,
                                  positive, negative, latent_image, denoise)
        if clip is None:
            raise ValueError("캐릭터 시트의 세 시점을 그리려면 새로 저장된 Krea 2 워크플로우를 다시 열어 주세요.")
        return self.sheet(model, clip, vae, positive, negative, latent_image, seed, sheet_quality,
                          reference, engine)

    @staticmethod
    def _is_character_sheet(image):
        h, w = image.shape[1:3]
        return w >= int(h * 1.55)

    @staticmethod
    def restage(model, clip, vae, latent_image, seed, steps, cfg, sampler_name, scheduler,
                denoise, reference, prompt, layout="", scene=None):
        """Krea 2 identity-edit restage: sheet face/clothes + optional background scene."""
        import nodes
        import torch.nn.functional as F

        def identity_face(sheet):
            """Left face panel of a three-view sheet, else the whole image."""
            height, width = sheet.shape[1:3]
            if width >= int(height * 1.55):
                return sheet[:, :, : width // 3, :3].contiguous()
            return sheet[:, :, :, :3]

        def split(tensor):
            if tensor is None:
                return []
            return [tensor[i:i + 1, :, :, :3] for i in range(tensor.shape[0])]

        imgs = split(reference) + split(scene)
        if not imgs:
            raise ValueError("장면 재배치에 참조 이미지가 필요합니다.")
        sheets = [im for im in imgs if KreaSheetKSampler._is_character_sheet(im)]
        scenes = [im for im in imgs if not KreaSheetKSampler._is_character_sheet(im)]
        # Prefer the dedicated scene socket when the caller already split roles.
        # Subject ref = face close-up only so headless middle panels cannot dilute identity.
        if scene is not None and reference is not None and KreaSheetKSampler._is_character_sheet(reference[:1]):
            a = split(scene)[0]
            b = identity_face(reference[:1])
            layout_reference = True
            restage_person = False
        elif sheets and scenes:
            a = scenes[0]
            b = identity_face(sheets[0])
            layout_reference = True
            restage_person = False
        elif sheets:
            a = identity_face(sheets[0])
            b = identity_face(sheets[1]) if len(sheets) > 1 else None
            layout_reference = False
            restage_person = True
        else:
            a = imgs[0]
            b = imgs[1] if len(imgs) > 1 else None
            layout_reference = False
            restage_person = False

        instruction = (
            "Produce a single finished photograph, one camera view. "
            "The person reference is the face close-up: keep that exact face shape, eyes, brows, nose, "
            "lips, skin tone, age, hair parting/length, and earrings. "
            "Match clothing from the character sheet's full-body views (colors, fit, footwear). "
            "Discard sheet layout, white studio backdrop and demonstration poses. "
        )
        if scenes and sheets:
            instruction += (
                "The first reference is the scene/background plate; the second is the person's face. "
                "Place that same person into the scene. "
            )
        instruction += prompt
        if layout.strip():
            instruction += "\nTarget photographic composition: " + layout.strip()

        samples = latent_image["samples"]
        h, w = [side * 8 for side in samples.shape[-2:]]
        latent = nodes.EmptyLatentImage().generate(w, h, 1)[0]

        def bound(im):
            hh, ww = im.shape[1:3]
            scale = min(1.0, 1024 / max(hh, ww))
            return F.interpolate(
                im.movedim(-1, 1),
                size=(max(16, round(hh * scale / 16) * 16), max(16, round(ww * scale / 16) * 16)),
                mode="bilinear", align_corners=False).movedim(1, -1)

        a = bound(a)
        b = bound(b) if b is not None else None
        face_ref = (b if layout_reference else a) if sheets else None
        model = nodes.LoraLoaderModelOnly().load_lora_model_only(
            model, "krea2_identity_edit_v2.safetensors", 1.0)[0]
        patch = nodes.NODE_CLASS_MAPPINGS["Krea2EditModelPatch"]()
        positions = {}
        if layout_reference:
            positions = {"ref_position_a": "aligned (trained)", "ref_position": "beside (right of target)"}
        elif restage_person:
            positions = {"ref_position": "beside (right of target)", "ref_position_a": "beside (right of target)"}
        # Face lock: subject dial above the phone-studio identity guide default (4).
        patched = patch.patch(
            model, {"samples": vae.encode(a)},
            source_latent_b={"samples": vae.encode(b)} if b is not None else None,
            vae=vae, source_image=a, source_image_b=b, fit_mode="fit", target_latent=latent,
            ref_boost=6.0, ref_boost_a=1.0, **positions)[0]
        enc = nodes.NODE_CLASS_MAPPINGS["Krea2EditGroundedEncode"]()
        positive = enc.encode(clip, instruction, image=a, image_b=b)[0]
        negative = enc.encode(clip, "", image=a, image_b=b)[0]
        out = nodes.KSampler().sample(
            patched, seed, steps, cfg, sampler_name, scheduler, positive, negative, latent, denoise)
        if face_ref is None:
            return out
        # Second pass: lock the sheet face onto the woman while keeping pose/scene/clothes.
        pixels = nodes.VAEDecode().decode(vae, out[0])[0][..., :3]
        face = bound(face_ref)
        start = nodes.VAEEncode().encode(vae, pixels)[0]
        face_prompt = (
            "Edit the main woman only: replace her face with the exact face from the face reference. "
            "Keep the same pose, body, hair length, clothing, other people, camera, and background. "
            "Match face shape, eyes, brows, nose, lips, skin tone, and earrings from the face reference."
        )
        face_model = patch.patch(
            model, {"samples": vae.encode(pixels)},
            source_latent_b={"samples": vae.encode(face)},
            vae=vae, source_image=pixels, source_image_b=face, fit_mode="fit", target_latent=start,
            ref_boost=8.0, ref_boost_a=1.0,
            ref_position="beside (right of target)", ref_position_a="aligned (trained)")[0]
        pos = enc.encode(clip, face_prompt, image=pixels, image_b=face)[0]
        neg = enc.encode(clip, "", image=pixels, image_b=face)[0]
        return nodes.KSampler().sample(
            face_model, seed, max(8, min(steps, 12)), 1.0, "euler", "simple",
            pos, neg, start, 0.55)

    @staticmethod
    def whiten_studio(pixels):
        """Paint non-person pixels pure white so the sheet backdrop is always white."""
        from pathlib import Path
        import numpy as np
        import torch
        import folder_paths
        from PIL import Image
        from ultralytics import YOLO

        rgb = pixels[0].detach().cpu().clamp(0, 1).mul(255).round().byte().numpy()
        seg = Path(folder_paths.models_dir) / "ultralytics/segm/person_yolov8m-seg.pt"
        mask = np.zeros(rgb.shape[:2], dtype=bool)
        if seg.is_file():
            result = YOLO(str(seg)).predict(
                Image.fromarray(rgb), device="cpu", verbose=False, retina_masks=True, classes=[0])[0]
            if result.masks is not None:
                for m in result.masks.data.cpu().numpy():
                    mask |= m > 0.5
        if not mask.any():
            # Fallback: corner flood-fill of near-grey studio only.
            import cv2
            work = rgb.copy()
            fill = np.zeros((work.shape[0] + 2, work.shape[1] + 2), np.uint8)
            h, w = work.shape[:2]
            for x, y in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1), (w // 2, 0)):
                seed = work[y, x]
                if int(seed.max()) - int(seed.min()) > 14 or int(seed.mean()) < 165:
                    continue
                cv2.floodFill(work, fill, (x, y), (255, 255, 255),
                              loDiff=(14, 14, 14), upDiff=(14, 14, 14),
                              flags=4 | cv2.FLOODFILL_FIXED_RANGE)
            return torch.from_numpy(work.astype(np.float32) / 255.0).unsqueeze(0).to(
                device=pixels.device, dtype=pixels.dtype)
        out = np.full_like(rgb, 255)
        out[mask] = rgb[mask]
        return torch.from_numpy(out.astype(np.float32) / 255.0).unsqueeze(0).to(
            device=pixels.device, dtype=pixels.dtype)

    @staticmethod
    def open_eye_portrait(face_bhwc, size, seed):
        """Qwen face pass at denoise 1.0 — proven to open closed source eyes while keeping identity."""
        import nodes
        import numpy as np
        import torch
        from comfy_extras.nodes_custom_sampler import SamplerCustom
        from comfy_extras.nodes_qwen import TextEncodeQwenImage21
        import comfy.samplers
        from character_sheet_framing import FRONT_FACING, SHEET_BACKDROP
        from PIL import Image, ImageOps

        side = max(512, min(1024, int(size) // 16 * 16))
        face = Image.fromarray(
            face_bhwc[0].detach().cpu().clamp(0, 1).mul(255).round().byte().numpy())
        face = ImageOps.fit(face, (side, side), method=Image.Resampling.LANCZOS)
        face_t = torch.from_numpy(np.array(face, dtype=np.float32) / 255.0).unsqueeze(0)
        prompt = (
            "Create a new photorealistic studio identity portrait of the exact person in the reference. "
            "Straight-on eye-level headshot. PORTRAIT REQUIREMENT: head straight toward the camera, "
            "BOTH EYES naturally OPEN, both irises and pupils clearly visible, looking directly at the camera. "
            "Relaxed mouth, natural skin texture. "
            + FRONT_FACING + SHEET_BACKDROP +
            "Preserve facial proportions, eye shape and spacing, nose, lips, complexion, hairstyle length and "
            "parting, age, collar, and every visible earring or facial accessory. Do not copy closed eyes, a "
            "tilted head or invent a ponytail. One person, no text."
        )
        model = nodes.NODE_CLASS_MAPPINGS["DirectImageDiffusionLoader"]().load_model(
            "qwen-image-2.1-UC-BF16.gguf", "default")[0]
        clip = nodes.CLIPLoader().load_clip("qwen3vl_8b_int8_convrot.safetensors", "qwen_image")[0]
        vae = nodes.VAELoader().load_vae("qwen_image_2.1_vae_bf16.safetensors")[0]
        pos, neg, latent = TextEncodeQwenImage21.execute(
            clip, prompt, "", vae, resolution=0, images={"image_1": face_t}).args
        # Full denoising schedule (same pattern as sheet face-detail open-eye passes).
        sigmas = torch.tensor([1., .978453, .95418, .926626, .89508, .845148, .704534, .414568, 0.])
        samples = SamplerCustom.execute(
            model, True, seed, 1.0, pos, neg, comfy.samplers.sampler_object("euler"), sigmas, latent).args[0]
        return nodes.VAEDecode().decode(vae, samples)[0][..., :3]

    @staticmethod
    def _panel_to_pil(pixels):
        from PIL import Image
        import numpy as np
        rgb = pixels[0].detach().cpu().clamp(0, 1).mul(255).round().byte().numpy()
        return Image.fromarray(rgb)

    @staticmethod
    def _yunet_face(rgb, score=0.55):
        """Return (x, y, w, h, landmarks5x2) in image pixels, or None."""
        from pathlib import Path
        import cv2
        import numpy as np
        import folder_paths
        h, w = rgb.shape[:2]
        scale = min(2.0, 1024 / max(h, w))
        bgr = cv2.resize(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), None, fx=scale, fy=scale)
        model = Path(folder_paths.models_dir) / "detection/face_detection_yunet_2023mar.onnx"
        if not model.is_file():
            return None
        detector = cv2.FaceDetectorYN.create(str(model), "", bgr.shape[:2][::-1], score)
        rows = detector.detect(bgr)[1]
        if rows is None or len(rows) == 0:
            return None
        row = min(rows, key=lambda r: abs((r[0] + r[2] / 2) - bgr.shape[1] / 2))
        box = [float(v) / scale for v in row[:4]]
        lm = np.asarray(row[4:14], dtype=np.float32).reshape(5, 2) / scale
        return int(round(box[0])), int(round(box[1])), int(round(box[2])), int(round(box[3])), lm

    @staticmethod
    def lift_open_face(body_pil, open_portrait_pil):
        """Soft-blend the open-eye portrait onto the front body panel (inter-eye aligned)."""
        import cv2
        import numpy as np
        from PIL import Image

        panel = np.array(body_pil.convert("RGB"))
        portrait = np.array(open_portrait_pil.convert("RGB"))
        h, w = panel.shape[:2]
        dest = KreaSheetKSampler._yunet_face(panel)
        src = KreaSheetKSampler._yunet_face(portrait)
        if dest is None or src is None:
            return body_pil
        dx, dy, dw, dh, dlm = dest
        sx, sy, sw, sh, slm = src
        src_eye = float(np.linalg.norm(slm[0] - slm[1]))
        dst_eye = float(np.linalg.norm(dlm[0] - dlm[1]))
        if src_eye < 1 or dst_eye < 1:
            return body_pil
        scale = dst_eye / src_eye
        pad = int(round(0.35 * max(sw, sh)))
        y0s, y1s = max(0, sy - pad), min(portrait.shape[0], sy + sh + int(round(0.45 * pad)))
        x0s, x1s = max(0, sx - pad), min(portrait.shape[1], sx + sw + pad)
        crop = portrait[y0s:y1s, x0s:x1s]
        if crop.size == 0:
            return body_pil
        new_w = max(8, int(round(crop.shape[1] * scale)))
        new_h = max(8, int(round(crop.shape[0] * scale)))
        fitted = cv2.resize(crop, (new_w, new_h), interpolation=cv2.INTER_LANCZOS4)
        nose = slm[2]
        local_nose = ((nose[0] - x0s) * scale, (nose[1] - y0s) * scale)
        paste_x = int(round(dlm[2, 0] - local_nose[0]))
        paste_y = int(round(dlm[2, 1] - local_nose[1]))
        canvas = panel.copy()
        x0p, y0p = max(0, paste_x), max(0, paste_y)
        x1p, y1p = min(w, paste_x + new_w), min(h, paste_y + new_h)
        if x1p - x0p < 8 or y1p - y0p < 8:
            return body_pil
        src_x0, src_y0 = x0p - paste_x, y0p - paste_y
        patch = fitted[src_y0:src_y0 + (y1p - y0p), src_x0:src_x0 + (x1p - x0p)]
        face_pad = int(round(0.22 * max(dw, dh)))
        mask_full = np.zeros((h, w), np.float32)
        cv2.ellipse(
            mask_full,
            (int(round(dx + dw / 2)), int(round(dy + dh / 2))),
            (max(1, dw // 2 + face_pad // 2), max(1, dh // 2 + face_pad // 2)),
            0, 0, 360, 1.0, -1)
        mask_full = cv2.GaussianBlur(mask_full, (0, 0), sigmaX=max(1.2, dw * 0.06))
        region = mask_full[y0p:y1p, x0p:x1p][..., None]
        canvas[y0p:y1p, x0p:x1p] = np.clip(
            patch.astype(np.float32) * region + canvas[y0p:y1p, x0p:x1p].astype(np.float32) * (1.0 - region),
            0, 255).astype(np.uint8)
        return Image.fromarray(canvas)

    @staticmethod
    def _load_qwen_stack():
        import nodes
        model = nodes.NODE_CLASS_MAPPINGS["DirectImageDiffusionLoader"]().load_model(
            "qwen-image-2.1-UC-BF16.gguf", "default")[0]
        clip = nodes.CLIPLoader().load_clip("qwen3vl_8b_int8_convrot.safetensors", "qwen_image")[0]
        vae = nodes.VAELoader().load_vae("qwen_image_2.1_vae_bf16.safetensors")[0]
        return model, clip, vae

    @staticmethod
    def _render_qwen(view_model, pos, neg, latent, view_vae, view_seed, denoise=1.0, detail=False):
        """UC-BF16 turbo schedule used by open-eye portrait / continuation sheets."""
        import nodes
        import torch
        from comfy_extras.nodes_custom_sampler import SamplerCustom
        import comfy.samplers

        sigmas = torch.tensor([1., .978453, .95418, .926626, .89508, .845148, .704534, .414568, 0.])
        if denoise < 1.0:
            keep = max(2, int(round(len(sigmas) * float(denoise))))
            sigmas = sigmas[-keep:]
        samples = SamplerCustom.execute(
            view_model, True, view_seed, 1.0, pos, neg,
            comfy.samplers.sampler_object("euler"), sigmas, latent).args[0]
        pixels = nodes.VAEDecode().decode(view_vae, samples)[0][..., :3]
        if not detail:
            return pixels
        enlarged, = nodes.ImageScaleBy().upscale(pixels, "lanczos", 1.5)
        refine_latent, = nodes.VAEEncode().encode(view_vae, enlarged)
        refine = SamplerCustom.execute(
            view_model, True, view_seed, 1.0, pos, neg,
            comfy.samplers.sampler_object("euler"),
            torch.tensor([.414568, 0.]), refine_latent).args[0]
        return nodes.VAEDecode().decode(view_vae, refine)[0][..., :3]

    @staticmethod
    def sheet(model, clip, vae, positive, negative, latent_image, seed, quality, reference=None,
              sheet_engine=SHEET_ENGINE_KREA):
        from character_sheet_framing import NEUTRAL_EXPRESSION, match_body_views
        import nodes
        import torch
        from PIL import Image, ImageOps

        engine = sheet_engine if sheet_engine in SHEET_ENGINES else SHEET_ENGINE_KREA
        samples = latent_image["samples"]
        if samples.shape[0] > 1:
            results = [KreaSheetKSampler.sheet(model, clip, vae, positive, negative,
                       {"samples": sample.unsqueeze(0)}, (seed + 3*i) % (2**64), quality, reference,
                       engine)[0]["samples"]
                       for i, sample in enumerate(samples)]
            return ({"samples": torch.cat(results)},)
        h, w = [side * 8 for side in samples.shape[-2:]]
        detail = quality == "20+12스텝"
        sheet_dims = (max(64, (w // 16) * 16), max(64, (h // 16) * 16))
        head_side = max(64, min(sheet_dims) // 16 * 16)
        panel_w = max(64, (sheet_dims[0] // 3) // 16 * 16)
        panel_h = max(64, sheet_dims[1] // 16 * 16)
        body_dims = (max(512, panel_w), max(768, panel_h))
        qwen_stack = None

        def render(view_model, pos, neg, latent, view_seed, denoise=1.0, view_vae=None):
            if view_vae is not None:
                return KreaSheetKSampler._render_qwen(
                    view_model, pos, neg, latent, view_vae, view_seed, denoise, detail)
            sampler = nodes.KSampler()
            def draw(source, steps, strength):
                result, = sampler.sample(view_model, view_seed, steps, 1.0, "euler", "simple",
                                         pos, neg, source, strength)
                return nodes.VAEDecode().decode(vae, result)[0][..., :3]
            pixels = draw(latent, 20, denoise)
            if detail:
                enlarged, = nodes.ImageScaleBy().upscale(pixels, "lanczos", 1.5)
                latent, = nodes.VAEEncode().encode(vae, enlarged)
                return draw(latent, 12, 0.15)
            return pixels

        def edit(plan, offset, denoise=None):
            nonlocal qwen_stack
            encoder = nodes.NODE_CLASS_MAPPINGS["StoryImageConditioning"]()
            if engine == SHEET_ENGINE_QWEN:
                if qwen_stack is None:
                    qwen_stack = KreaSheetKSampler._load_qwen_stack()
                q_model, q_clip, q_vae = qwen_stack
                patched, pos, neg, latent, plan_denoise = encoder.encode(
                    plan, "Qwen Image 2.1 Base", q_model, q_clip, q_vae)
                return render(patched, pos, neg, latent, (seed + offset) % (2**64),
                              denoise if denoise is not None else plan_denoise, view_vae=q_vae)
            patched, pos, neg, latent, plan_denoise = encoder.encode(
                plan, "Krea 2 Turbo", model, clip, vae)
            return render(patched, pos, neg, latent, (seed + offset) % (2**64),
                          denoise if denoise is not None else plan_denoise)

        identity = reference[..., :3] if reference is not None else None
        if identity is not None:
            import numpy as np
            # Separate panels: open-eye portrait + front body + back body, then one SaveImage sheet.
            # One-shot three-panel edit kept inventing mask-like faces and stiff mannequin poses.
            portrait_plan = nodes.NODE_CLASS_MAPPINGS["H3SheetPortraitPlan"]()
            head, subject = portrait_plan.prepare(
                identity, 0,
                portrait_plan.PROMPT + " " + NEUTRAL_EXPRESSION +
                " Keep the exact face shape, age, skin, nose, lips, hair length/parting, and every visible "
                "earring or facial accessory. Do not put the hair in a ponytail unless the reference already "
                "shows one. Both eyes must be open and looking into the lens.")
            face_crop = head["refs"][0]
            open_portrait = KreaSheetKSampler.whiten_studio(
                KreaSheetKSampler.open_eye_portrait(face_crop, head_side, seed))
            face_pil = KreaSheetKSampler._panel_to_pil(open_portrait)
            _closed_face, body = subject
            body_pil = body if isinstance(body, Image.Image) else KreaSheetKSampler._panel_to_pil(identity)
            front_plan, back_plan = nodes.NODE_CLASS_MAPPINGS["H3SheetBodyPlans"]().prepare(
                (face_pil, body_pil.convert("RGB")), "세 시점 따로 생성")
            # Empty latent restage: pop any edit_strength so sleeping-ref pixels are not the start.
            for plan in (front_plan, back_plan):
                plan["dims"] = body_dims
                plan.pop("edit_strength", None)
                plan.pop("start_image", None)
            front = edit(front_plan, 1, denoise=1.0)
            back = edit(back_plan, 2, denoise=1.0)
            front_pil = KreaSheetKSampler._panel_to_pil(front)
            back_pil = KreaSheetKSampler._panel_to_pil(back)
            front_pil, back_pil = match_body_views(front_pil, back_pil, hide_front_face=False)
            # Soft open-eye lift on the front panel — sleeping refs keep locking a downcast chin.
            front_pil = KreaSheetKSampler.lift_open_face(front_pil, face_pil)
            w_px = panel_w * 3
            h_px = panel_h
            canvas = Image.new("RGB", (w_px, h_px), (255, 255, 255))
            face_slot = ImageOps.contain(face_pil, (panel_w, h_px), method=Image.Resampling.LANCZOS)
            canvas.paste(face_slot, ((panel_w - face_slot.width) // 2, (h_px - face_slot.height) // 2))
            # Backdrop already whitened — contain without YOLO mask to avoid white fringe halos.
            for index, panel in ((1, front_pil), (2, back_pil)):
                slot = Image.new("RGB", (panel_w, h_px), (255, 255, 255))
                fitted = ImageOps.contain(panel, slot.size, method=Image.Resampling.LANCZOS)
                slot.paste(fitted, ((slot.width - fitted.width) // 2, (slot.height - fitted.height) // 2))
                canvas.paste(slot, (index * panel_w, 0))
            pixels = torch.from_numpy(np.array(canvas, dtype=np.float32) / 255.0).unsqueeze(0)
            if front.device.type != "cpu":
                pixels = pixels.to(device=front.device, dtype=front.dtype)
            return nodes.VAEEncode().encode(vae, pixels)

        # Text-only sheet: one latent draw of the full layout, then optional quality refine.
        empty = nodes.EmptyLatentImage().generate(w, h, 1)[0]
        sheet = KreaSheetKSampler.whiten_studio(render(model, positive, negative, empty, seed, 1.0))
        return nodes.VAEEncode().encode(vae, sheet)


NODE_CLASS_MAPPINGS = {"KreaSheetDecode":KreaSheetDecode, "KreaSheetPrompt": KreaSheetPrompt, "KreaSheetTextEncode": KreaSheetTextEncode, "KreaCompositionPreset": KreaCompositionPreset, "KreaSheetKSampler": KreaSheetKSampler}
NODE_DISPLAY_NAME_MAPPINGS = {"KreaCompositionPreset": "사진 프리셋 · 자세와 배경",
                              "KreaSheetKSampler": "Krea 2 샘플러 · 캐릭터 시트 생성 품질"}
