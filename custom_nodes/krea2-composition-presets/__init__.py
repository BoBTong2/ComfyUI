"""Composition and QwenVL writing instructions for the Civitai dual-mode graph."""

SHEET = "캐릭터 시트 · 얼굴 / 전신 앞 / 전신 뒤"
SHEET_SCENE = "시트 참조 · 다른 장면/행동"
POV = "1인칭 POV · 촬영자 눈높이"
IPHONE = "아이폰 핸드헬드 · 일상 사진"
NONE = "없음 · 원작 방식"
SINGLE = "한 장으로 생성"
SEPARATE = "세 시점 따로 생성"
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
        inputs["optional"] = {"clip": ("CLIP",), "reference": ("IMAGE",)}
        return inputs

    def sample(self, model, seed, steps, cfg, sampler_name, scheduler, positive, negative,
               latent_image, layout, vae, sheet_quality, denoise=1.0, clip=None, reference=None):
        import nodes
        sampler = nodes.KSampler()
        sheet_layout = layout.strip() in (SINGLE_LAYOUT, LAYOUTS[SHEET])
        # With a photo reference, always build the three-panel sheet via identity edit — text-only
        # SINGLE_LAYOUT was inventing a different face/outfit from the QwenVL paraphrase.
        if sheet_layout and reference is not None:
            if clip is None:
                raise ValueError("캐릭터 시트의 세 시점을 그리려면 새로 저장된 Krea 2 워크플로우를 다시 열어 주세요.")
            return self.sheet(model, clip, vae, positive, negative, latent_image, seed, sheet_quality, reference)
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
        if layout.strip() != LAYOUTS[SHEET]:
            return sampler.sample(model, seed, steps, cfg, sampler_name, scheduler,
                                  positive, negative, latent_image, denoise)
        if clip is None:
            raise ValueError("캐릭터 시트의 세 시점을 그리려면 새로 저장된 Krea 2 워크플로우를 다시 열어 주세요.")
        return self.sheet(model, clip, vae, positive, negative, latent_image, seed, sheet_quality, reference)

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
    def _match_lab_stats(src_rgb, dst_rgb, src_mask, dst_mask):
        """Match source skin mean/std in Lab to destination so the blend keeps body lighting."""
        import cv2
        import numpy as np

        src_lab = cv2.cvtColor(src_rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
        dst_lab = cv2.cvtColor(dst_rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
        sm = src_mask > 0.5
        dm = dst_mask > 0.5
        if sm.sum() < 32 or dm.sum() < 32:
            return src_rgb
        out = src_lab.copy()
        for c in range(3):
            s = src_lab[..., c][sm]
            d = dst_lab[..., c][dm]
            s_std = float(s.std()) + 1e-5
            d_std = float(d.std()) + 1e-5
            out[..., c] = (src_lab[..., c] - float(s.mean())) * (d_std / s_std) + float(d.mean())
        return cv2.cvtColor(np.clip(out, 0, 255).astype(np.uint8), cv2.COLOR_LAB2RGB)

    @staticmethod
    def harmonize_face_to_neck(panel_rgb, face):
        """Pull face Lab stats toward this panel's neck so the head is not a pasted mask."""
        import cv2
        import numpy as np

        dx, dy, dw, dh, dlm = face
        h, w = panel_rgb.shape[:2]
        face_m = np.zeros((h, w), np.float32)
        neck_m = np.zeros((h, w), np.float32)
        cx = int(round(dx + dw / 2))
        cy = int(round(dy + dh * 0.45))
        cv2.ellipse(face_m, (cx, cy), (max(2, dw // 2), max(2, int(dh * 0.52))), 0, 0, 360, 1.0, -1)
        # Exclude eyes/mouth so only skin shifts toward the neck.
        for pt, rad in ((dlm[0], dw // 9), (dlm[1], dw // 9), (dlm[2], dw // 12),
                        (dlm[3], dw // 11), (dlm[4], dw // 11)):
            cv2.circle(face_m, (int(round(pt[0])), int(round(pt[1]))), max(2, rad), 0.0, -1)
        chin_y = int(round(dy + dh * 0.92))
        cv2.ellipse(
            neck_m, (cx, min(h - 1, chin_y + max(4, dh // 5))),
            (max(3, int(dw * 0.28)), max(3, int(dh * 0.22))), 0, 0, 360, 1.0, -1)
        matched = KreaSheetKSampler._match_lab_stats(panel_rgb, panel_rgb, face_m, neck_m)
        soft = cv2.GaussianBlur(face_m, (0, 0), sigmaX=max(1.2, dw * 0.05))
        soft = np.clip(soft * 0.55, 0, 0.55)[..., None]
        return np.clip(
            matched.astype(np.float32) * soft + panel_rgb.astype(np.float32) * (1.0 - soft), 0, 255
        ).astype(np.uint8)

    @staticmethod
    def refine_body_face(sheet, open_portrait, x0, x1, seed):
        """Qwen-edit only the body head+neck crop (single image) so eyes open without a pasted-mask look."""
        import cv2
        import numpy as np
        import torch
        import nodes
        from comfy_extras.nodes_custom_sampler import SamplerCustom
        from comfy_extras.nodes_qwen import TextEncodeQwenImage21
        import comfy.samplers
        from PIL import Image, ImageOps

        panel = sheet[0, :, x0:x1, :3].detach().cpu().clamp(0, 1).mul(255).round().byte().numpy()
        h, w = panel.shape[:2]
        dest = KreaSheetKSampler._yunet_face(panel, score=0.45)
        if dest is None:
            return sheet
        dx, dy, dw, dh, _dlm = dest
        # Hair + neck/upper chest stay in-frame so the edit cannot invent a floating head.
        y0 = max(0, dy - int(dh * 0.45))
        y1 = min(h, dy + dh + int(dh * 1.05))
        x0c = max(0, dx - int(dw * 0.55))
        x1c = min(w, dx + dw + int(dw * 0.55))
        crop = panel[y0:y1, x0c:x1c]
        ch, cw = crop.shape[:2]
        if crop.size == 0 or min(ch, cw) < 24:
            return sheet
        side = max(512, min(768, ((max(ch, cw) + 15) // 16) * 16))
        # Pad (do not fit/crop) so we can unpad back to the exact body rectangle.
        padded = ImageOps.pad(Image.fromarray(crop), (side, side), method=Image.Resampling.LANCZOS, color=(255, 255, 255))
        crop_t = torch.from_numpy(np.array(padded, dtype=np.float32) / 255.0).unsqueeze(0)
        prompt = (
            "Edit this one studio photograph in place. Keep the exact framing, shoulders, neck, collar, hair "
            "silhouette, soft white-studio lighting and skin tone continuous from forehead through the jaw into "
            "the neck — one living photograph, never a pasted headshot, mask, collage or second face. "
            "Open BOTH eyes naturally with visible irises and pupils looking straight at the camera. "
            "Do not change the outfit, background, head scale or pose. No text."
        )
        model = nodes.NODE_CLASS_MAPPINGS["DirectImageDiffusionLoader"]().load_model(
            "qwen-image-2.1-UC-BF16.gguf", "default")[0]
        clip = nodes.CLIPLoader().load_clip("qwen3vl_8b_int8_convrot.safetensors", "qwen_image")[0]
        vae = nodes.VAELoader().load_vae("qwen_image_2.1_vae_bf16.safetensors")[0]
        # Single image only — a second identity photo was collaging extra faces onto the neck.
        pos, neg, latent = TextEncodeQwenImage21.execute(
            clip, prompt, "", vae, resolution=0, images={"image_1": crop_t}).args
        sigmas = torch.tensor([.89508, .845148, .704534, .414568, 0.])
        samples = SamplerCustom.execute(
            model, True, seed, 1.0, pos, neg, comfy.samplers.sampler_object("euler"), sigmas, latent).args[0]
        refined = nodes.VAEDecode().decode(vae, samples)[0][..., :3]
        refined_rgb = refined[0].detach().cpu().clamp(0, 1).mul(255).round().byte().numpy()
        # Unpad: ImageOps.pad centers the original aspect inside the square.
        scale = min(side / cw, side / ch)
        rw, rh = int(round(cw * scale)), int(round(ch * scale))
        left = (side - rw) // 2
        top = (side - rh) // 2
        unpadded = refined_rgb[top:top + rh, left:left + rw]
        if unpadded.size == 0:
            return sheet
        fitted = cv2.resize(unpadded, (cw, ch), interpolation=cv2.INTER_LANCZOS4)
        # Full-rectangle soft feather — not an oval face stamp.
        mask = np.ones((ch, cw), np.float32)
        feather = max(4, min(ch, cw) // 12)
        for i in range(feather):
            a = (i + 1) / (feather + 1)
            mask[i, :] *= a
            mask[-i - 1, :] *= a
            mask[:, i] *= a
            mask[:, -i - 1] *= a
        mask = cv2.GaussianBlur(mask, (0, 0), sigmaX=max(1.0, feather * 0.35))[..., None]
        canvas = panel.copy()
        canvas[y0:y1, x0c:x1c] = np.clip(
            fitted.astype(np.float32) * mask + canvas[y0:y1, x0c:x1c].astype(np.float32) * (1.0 - mask),
            0, 255).astype(np.uint8)
        again = KreaSheetKSampler._yunet_face(canvas, score=0.45)
        if again is not None:
            canvas = KreaSheetKSampler.harmonize_face_to_neck(canvas, again)
        out = sheet.clone()
        out[0, :, x0:x1, :3] = torch.from_numpy(canvas.astype(np.float32) / 255.0).to(
            device=sheet.device, dtype=sheet.dtype)
        return out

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
            "parting, age, earrings and collar. Do not copy closed eyes, a tilted head or invent a ponytail. "
            "One person, no text."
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
    def sheet(model, clip, vae, positive, negative, latent_image, seed, quality, reference=None):
        from character_sheet_framing import FRONT_FACING, SHEET_BACKDROP, STANDING_POSE
        import nodes
        from PIL import Image

        samples = latent_image["samples"]
        if samples.shape[0] > 1:
            results = [KreaSheetKSampler.sheet(model, clip, vae, positive, negative,
                       {"samples": sample.unsqueeze(0)}, (seed + 3*i) % (2**64), quality, reference)[0]["samples"]
                       for i, sample in enumerate(samples)]
            return ({"samples": torch.cat(results)},)
        h, w = [side * 8 for side in samples.shape[-2:]]
        detail = quality == "20+12스텝"
        sheet_dims = (max(64, (w // 16) * 16), max(64, (h // 16) * 16))
        head_side = max(64, min(sheet_dims) // 16 * 16)

        def render(view_model, pos, neg, latent, view_seed, denoise=1.0):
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
            encoder = nodes.NODE_CLASS_MAPPINGS["StoryImageConditioning"]()
            patched, pos, neg, latent, plan_denoise = encoder.encode(plan, "Krea 2 Turbo", model, clip, vae)
            return render(patched, pos, neg, latent, (seed + offset) % (2**64),
                          denoise if denoise is not None else plan_denoise)

        identity = reference[..., :3] if reference is not None else None
        if identity is not None:
            # 1) Open-eye identity portrait from empty latent so closed source eyes are not locked.
            # 2) One full-sheet edit using that portrait + clothing board (single SaveImage canvas).
            portrait_plan = nodes.NODE_CLASS_MAPPINGS["H3SheetPortraitPlan"]()
            head, subject = portrait_plan.prepare(
                identity, 0,
                portrait_plan.PROMPT +
                " Keep the exact face shape, age, skin, nose, lips, earrings and hair length/parting. "
                "Do not put the hair in a ponytail unless the reference already shows one. "
                "Both eyes must be open and looking into the lens.")
            face_crop = head["refs"][0]
            open_portrait = KreaSheetKSampler.whiten_studio(
                KreaSheetKSampler.open_eye_portrait(face_crop, head_side, seed))
            face_pil = Image.fromarray(
                open_portrait[0].detach().cpu().clamp(0, 1).mul(255).round().byte().numpy())
            _closed_face, body = subject
            body_pil = body if isinstance(body, Image.Image) else Image.fromarray(
                identity[0].detach().cpu().clamp(0, 1).mul(255).round().byte().numpy())
            body_plan, _ = nodes.NODE_CLASS_MAPPINGS["H3SheetBodyPlans"]().prepare(
                (face_pil, body_pil.convert("RGB")), SINGLE)
            body_plan["dims"] = sheet_dims
            body_plan["prompt"] = (
                "Turn the three placeholders in the first reference into three studio photographs of the one person "
                "in the second reference, as one finished character sheet. "
                "Left: large front-facing head-and-shoulders portrait with both eyes open looking at the camera. "
                "Middle: natural full-length frontal standing portrait, crown to soles, clear contrapposto weight "
                "shift (one hip slightly higher), soft free knee, relaxed arms with space from the torso — not "
                "military attention and not feet glued together. Photograph the middle face as part of this same "
                "full-body exposure: continuous skin tone and soft light from forehead through jaw into the neck "
                "and collarbones. Both eyes open looking into the lens. Do NOT composite, cut out, or paste the "
                "left headshot onto the body. "
                "Right: full-length view from directly behind — nape, back of outfit and heels, face hidden, head "
                "facing straight away (not a profile turn), same loose hair as the front (no new ponytail). "
                + STANDING_POSE + FRONT_FACING + SHEET_BACKDROP +
                "Left headshot on the second reference is identity only for the LEFT panel. Middle and right must "
                "be drawn as real full-body studio photos of that same person wearing the exact wardrobe from the "
                "clothing photo (shirt openness, skirt or trousers, shoes) — do not drop or invent garments. "
                "Keep the same hair length and parting. "
                "Align both standing views at the same scale. No other subjects, lettering, borders or props."
            )
            # Restage pose/backdrop while keeping wardrobe; face stays body-native (eyes opened lightly after).
            body_plan["edit_strength"] = 0.90
            sheet = KreaSheetKSampler.whiten_studio(edit(body_plan, 1))
            # Rebuild a clean three-panel canvas: Qwen open-eye portrait | front | back.
            import numpy as np
            import torch
            from pathlib import Path
            import folder_paths
            from PIL import ImageOps
            from ultralytics import YOLO
            left_w = sheet.shape[2] // 3
            mid_w = 2 * left_w
            # Qwen head+neck refine (partial) — keeps body lighting; no full-face paste/mask.
            sheet = KreaSheetKSampler.refine_body_face(sheet, open_portrait, left_w, mid_w, (seed + 7) % (2**64))
            h_px, w_px = int(sheet.shape[1]), int(sheet.shape[2])
            panel_w = w_px // 3
            canvas = Image.new("RGB", (w_px, h_px), (255, 255, 255))
            face_pil = ImageOps.contain(face_pil, (panel_w, h_px), method=Image.Resampling.LANCZOS)
            canvas.paste(face_pil, ((panel_w - face_pil.width) // 2, (h_px - face_pil.height) // 2))
            full = Image.fromarray(sheet[0].detach().cpu().clamp(0, 1).mul(255).round().byte().numpy())
            seg = Path(folder_paths.models_dir) / "ultralytics/segm/person_yolov8m-seg.pt"
            detector = YOLO(str(seg)) if seg.is_file() else None
            for index in (1, 2):
                x0 = index * panel_w
                x1 = (index + 1) * panel_w if index < 2 else w_px
                panel = full.crop((x0, 0, x1, h_px))
                slot = Image.new("RGB", (panel_w, h_px), (255, 255, 255))
                if detector is not None:
                    result = detector.predict(panel, device="cpu", verbose=False, retina_masks=True, classes=[0])[0]
                    if result.masks is not None and len(result.boxes):
                        # Keep the largest person; drop leftover strips from neighboring panels.
                        areas = [(m > 0.5).sum() for m in result.masks.data.cpu().numpy()]
                        best = int(max(range(len(areas)), key=lambda i: areas[i]))
                        mask = Image.fromarray((result.masks.data[best].cpu().numpy() > 0.5).astype(np.uint8) * 255)
                        if mask.size != panel.size:
                            mask = mask.resize(panel.size, Image.Resampling.NEAREST)
                        slot.paste(panel, (0, 0), mask)
                    else:
                        slot.paste(ImageOps.contain(panel, (panel_w, h_px)), (0, 0))
                else:
                    slot.paste(panel, (0, 0))
                canvas.paste(slot, (index * panel_w, 0))
            pixels = torch.from_numpy(np.array(canvas, dtype=np.float32) / 255.0).unsqueeze(0).to(
                device=sheet.device, dtype=sheet.dtype)
            return nodes.VAEEncode().encode(vae, pixels)

        # Text-only sheet: one latent draw of the full layout, then optional quality refine.
        empty = nodes.EmptyLatentImage().generate(w, h, 1)[0]
        sheet = KreaSheetKSampler.whiten_studio(render(model, positive, negative, empty, seed, 1.0))
        return nodes.VAEEncode().encode(vae, sheet)


NODE_CLASS_MAPPINGS = {"KreaSheetDecode":KreaSheetDecode, "KreaSheetPrompt": KreaSheetPrompt, "KreaSheetTextEncode": KreaSheetTextEncode, "KreaCompositionPreset": KreaCompositionPreset, "KreaSheetKSampler": KreaSheetKSampler}
NODE_DISPLAY_NAME_MAPPINGS = {"KreaCompositionPreset": "사진 프리셋 · 자세와 배경",
                              "KreaSheetKSampler": "Krea 2 샘플러 · 캐릭터 시트 생성 품질"}
