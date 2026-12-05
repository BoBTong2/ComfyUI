"""Remove people from a still. Prefer generative fill; fall back to multi-scale inpaint."""
import cv2
import numpy as np
import torch
from rembg import new_session, remove


def _as_rgb_uint8(frame):
    rgb = (frame.detach().cpu().numpy() * 255.0).clip(0, 255).astype(np.uint8)
    if rgb.ndim != 3 or rgb.shape[2] < 3:
        raise ValueError("RGB 이미지만 인물 제거를 지원합니다.")
    return np.ascontiguousarray(rgb[:, :, :3])


def _person_mask(rgb, session, grow, blur):
    cut = remove(rgb, session=session)
    if hasattr(cut, "convert"):
        cut = np.asarray(cut.convert("RGBA"))
    else:
        cut = np.asarray(cut)
    if cut.ndim != 3 or cut.shape[2] < 4:
        raise RuntimeError("인물 마스크를 만들지 못했습니다.")
    person = (cut[:, :, 3] > 127).astype(np.uint8) * 255
    if int(person.max()) == 0:
        return person
    if grow:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (grow * 2 + 1, grow * 2 + 1))
        person = cv2.dilate(person, kernel)
    if blur:
        person = cv2.GaussianBlur(person, (blur, blur), 0)
        _, person = cv2.threshold(person, 8, 255, cv2.THRESH_BINARY)
    return person


def _multiscale_inpaint(rgb, person):
    h, w = person.shape
    if int(person.max()) == 0:
        return rgb
    scale = 4 if min(h, w) >= 512 else 2
    sw, sh = max(32, w // scale), max(32, h // scale)
    small = cv2.resize(rgb, (sw, sh), interpolation=cv2.INTER_AREA)
    msmall = cv2.resize(person, (sw, sh), interpolation=cv2.INTER_AREA)
    _, msmall = cv2.threshold(msmall, 127, 255, cv2.THRESH_BINARY)
    filled_s = cv2.inpaint(cv2.cvtColor(small, cv2.COLOR_RGB2BGR), msmall, 7, cv2.INPAINT_NS)
    filled = cv2.resize(cv2.cvtColor(filled_s, cv2.COLOR_BGR2RGB), (w, h), interpolation=cv2.INTER_LINEAR)
    out = rgb.copy()
    m = person > 127
    out[m] = filled[m]
    edge = cv2.dilate(person, np.ones((11, 11), np.uint8))
    edge = cv2.subtract(edge, cv2.erode(person, np.ones((11, 11), np.uint8)))
    if int(edge.max()) > 0:
        out = cv2.cvtColor(cv2.inpaint(cv2.cvtColor(out, cv2.COLOR_RGB2BGR), edge, 3, cv2.INPAINT_TELEA), cv2.COLOR_BGR2RGB)
    out = cv2.cvtColor(cv2.inpaint(cv2.cvtColor(out, cv2.COLOR_RGB2BGR), person, 5, cv2.INPAINT_NS), cv2.COLOR_BGR2RGB)
    return out


def _composite_fill(rgb, person, fill_rgb):
    h, w = person.shape
    fill = cv2.resize(fill_rgb, (w, h), interpolation=cv2.INTER_LINEAR)
    coverage = float((person > 127).mean())
    # Dominant subject: generative empty scene is cleaner than a mismatched patch.
    if coverage >= 0.22:
        cleaned = _person_mask(fill, PhoneStudioErasePerson._human_session(), grow=12, blur=9)
        if int(cleaned.max()) > 0:
            return _multiscale_inpaint(fill, cleaned)
        return fill
    out = rgb.copy()
    m = person > 127
    out[m] = fill[m]
    feather = cv2.GaussianBlur(person, (21, 21), 0).astype(np.float32) / 255.0
    edge = (feather > 0.05) & (feather < 0.95)
    if np.any(edge):
        blend = feather[..., None]
        out = np.where(edge[..., None], fill.astype(np.float32) * blend + rgb.astype(np.float32) * (1.0 - blend), out)
        out = out.clip(0, 255).astype(np.uint8)
    return out


class PhoneStudioErasePerson:
    _session = None

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "image": ("IMAGE",),
                "grow": ("INT", {"default": 20, "min": 0, "max": 128, "step": 1}),
                "blur": ("INT", {"default": 21, "min": 0, "max": 64, "step": 1}),
            },
            "optional": {
                "fill_image": ("IMAGE",),
            },
        }

    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("image",)
    FUNCTION = "erase"
    CATEGORY = "phone studio"

    @classmethod
    def _human_session(cls):
        if cls._session is None:
            cls._session = new_session("u2net_human_seg")
        return cls._session

    def erase(self, image, grow=20, blur=21, fill_image=None):
        if image is None or not hasattr(image, "shape") or image.shape[0] < 1:
            raise ValueError("편집할 이미지가 필요합니다.")
        session = self._human_session()
        grow = max(0, int(grow))
        blur = max(0, int(blur))
        if blur and blur % 2 == 0:
            blur += 1
        fill = None
        if fill_image is not None and hasattr(fill_image, "shape") and fill_image.shape[0] >= 1:
            fill = _as_rgb_uint8(fill_image[0])
        outs = []
        for idx in range(int(image.shape[0])):
            rgb = _as_rgb_uint8(image[idx])
            person = _person_mask(rgb, session, grow, blur)
            if int(person.max()) == 0:
                if fill is not None:
                    h, w = rgb.shape[:2]
                    outs.append(torch.from_numpy(cv2.resize(fill, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32) / 255.0))
                else:
                    outs.append(image[idx].detach().cpu().float())
                continue
            if fill is not None:
                filled = _composite_fill(rgb, person, fill)
            else:
                filled = _multiscale_inpaint(rgb, person)
            outs.append(torch.from_numpy(filled.astype(np.float32) / 255.0))
        return (torch.stack(outs, dim=0),)
