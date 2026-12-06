"""Remove people while keeping original framing. Prefer bg-ref fill inside mask; else LaMa."""
from pathlib import Path

import cv2
import numpy as np
import torch
from rembg import new_session, remove

from folder_paths import models_dir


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
    # Swallow attached floor shadows only (avoid eating poles / upper fixtures).
    h = rgb.shape[0]
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    dark = (gray < 55).astype(np.uint8) * 255
    near = cv2.dilate(person, np.ones((41, 41), np.uint8))
    floor_zone = np.zeros_like(person)
    floor_zone[int(h * 0.55) :, :] = 255
    person = cv2.bitwise_or(person, cv2.bitwise_and(cv2.bitwise_and(dark, near), floor_zone))
    person = cv2.bitwise_and(person, cv2.bitwise_not(_structure_protect_mask(rgb.shape)))
    if blur:
        person = cv2.GaussianBlur(person, (blur, blur), 0)
        _, person = cv2.threshold(person, 8, 255, cv2.THRESH_BINARY)
        person = cv2.bitwise_and(person, cv2.bitwise_not(_structure_protect_mask(rgb.shape)))
    return person


def _pad_to_mod(x, mod=8):
    if x.ndim == 2:
        h, w = x.shape
        nh = (h + mod - 1) // mod * mod
        nw = (w + mod - 1) // mod * mod
        out = np.zeros((nh, nw), dtype=x.dtype)
        out[:h, :w] = x
        return out
    h, w, c = x.shape
    nh = (h + mod - 1) // mod * mod
    nw = (w + mod - 1) // mod * mod
    out = np.zeros((nh, nw, c), dtype=x.dtype)
    out[:h, :w] = x
    return out


def _lama_raw(rgb, person):
    model_path = Path(models_dir) / "lama" / "big-lama.pt"
    if not model_path.is_file():
        return None
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = PhoneStudioErasePerson._lama_model(device, model_path)
    h0, w0 = rgb.shape[:2]
    img = _pad_to_mod(rgb)
    msk = _pad_to_mod(person)
    img_n = np.transpose(img.astype(np.float32) / 255.0, (2, 0, 1))
    msk_n = (msk.astype(np.float32) / 255.0)[None, ...]
    msk_n = (msk_n > 0).astype(np.float32)
    image_t = torch.from_numpy(img_n)[None].to(device)
    mask_t = torch.from_numpy(msk_n)[None].to(device)
    out = model(image_t, mask_t)
    out = out[0].permute(1, 2, 0).detach().cpu().numpy()
    return (out[:h0, :w0] * 255).clip(0, 255).astype(np.uint8)


def _lama_inpaint(rgb, person):
    raw = _lama_raw(rgb, person)
    if raw is None:
        return None
    return _lock_unmasked(rgb, raw, person)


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
    return _lock_unmasked(rgb, filled, person)


def _lock_unmasked(rgb, filled, person, soft=False):
    out = rgb.copy()
    m = person > 127
    if filled.shape[:2] != rgb.shape[:2]:
        filled = cv2.resize(filled, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_LINEAR)
    out[m] = filled[m]
    k = 51 if soft else 31
    if k % 2 == 0:
        k += 1
    feather = cv2.GaussianBlur(person, (k, k), 0).astype(np.float32) / 255.0
    lo = 0.015 if soft else 0.04
    hi = 0.985 if soft else 0.96
    edge = (feather > lo) & (feather < hi)
    if np.any(edge):
        blend = feather[..., None]
        mixed = filled.astype(np.float32) * blend + rgb.astype(np.float32) * (1.0 - blend)
        out = np.where(edge[..., None], mixed, out).clip(0, 255).astype(np.uint8)
    hard = feather < lo
    out[hard] = rgb[hard]
    return out


def _structure_protect_mask(shape):
    """Left rail / hazard stripe stay locked; floor under feet may still be filled."""
    h, w = shape[:2]
    protect = np.zeros((h, w), dtype=np.uint8)
    left = max(12, int(w * 0.145))
    # Upper/mid rail + glass frame.
    protect[: int(h * 0.70), :left] = 255
    # Keep only a thin hazard-stripe edge through the floor band.
    protect[:, : max(6, int(w * 0.045))] = 255
    return protect


def _apply_structure_lock(rgb, out):
    protect = _structure_protect_mask(rgb.shape)
    locked = out.copy()
    locked[protect > 0] = rgb[protect > 0]
    return locked


def _shadow_residual_mask(out, person, fill=None):
    """Dark ghosts near the person (mostly floor) that still need fill."""
    h = out.shape[0]
    near = cv2.dilate((person > 127).astype(np.uint8) * 255, np.ones((81, 81), np.uint8))
    out_g = cv2.cvtColor(out, cv2.COLOR_RGB2GRAY).astype(np.float32)
    floor = np.zeros_like(near)
    floor[int(h * 0.52) :, :] = 255
    protect = _structure_protect_mask(out.shape)
    if fill is not None:
        if fill.shape[:2] != out.shape[:2]:
            fill = cv2.resize(fill, (out.shape[1], out.shape[0]), interpolation=cv2.INTER_LINEAR)
        fill_g = cv2.cvtColor(fill, cv2.COLOR_RGB2GRAY).astype(np.float32)
        # Only dark leftover blobs that the bg-ref already cleaned.
        darker = ((out_g < 95) & ((out_g + 18.0) < fill_g)).astype(np.uint8) * 255
        residual = cv2.bitwise_and(cv2.bitwise_and(darker, near), floor)
    else:
        dark = ((out_g < 75) & (floor > 0)).astype(np.uint8) * 255
        residual = cv2.bitwise_and(dark, near)
    residual = cv2.bitwise_and(residual, cv2.bitwise_not(protect))
    if int(residual.max()) == 0 or float((residual > 0).mean()) < 0.0015:
        return None
    return cv2.dilate(residual, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (25, 25)))


def _cleanup_residual_dark(rgb, out, person, fill=None):
    """Second pass: replace leftover dark ghosts. Prefer bg-ref fill; else LaMa."""
    residual = _shadow_residual_mask(out, person, fill=fill)
    if residual is None:
        return _apply_structure_lock(rgb, out)
    if fill is not None:
        cleaned = _lock_unmasked(out, fill, residual, soft=True)
    else:
        raw = _lama_raw(out, residual)
        if raw is None:
            painted = cv2.inpaint(cv2.cvtColor(out, cv2.COLOR_RGB2BGR), residual, 5, cv2.INPAINT_NS)
            raw = cv2.cvtColor(painted, cv2.COLOR_BGR2RGB)
        cleaned = _lock_unmasked(out, raw, residual)
    residual2 = _shadow_residual_mask(cleaned, person, fill=fill)
    if residual2 is not None:
        residual2 = cv2.dilate(residual2, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)))
        if fill is not None:
            cleaned = _lock_unmasked(cleaned, fill, residual2, soft=True)
        else:
            raw2 = _lama_raw(cleaned, residual2)
            if raw2 is not None:
                cleaned = _lock_unmasked(cleaned, raw2, residual2)
    return _apply_structure_lock(rgb, cleaned)


def _expand_person_with_fill_diff(rgb, person, fill):
    """Grow the edit mask into dark floor shadows that the bg-ref already cleaned."""
    if fill.shape[:2] != rgb.shape[:2]:
        fill = cv2.resize(fill, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_LINEAR)
    h = rgb.shape[0]
    near = cv2.dilate((person > 127).astype(np.uint8) * 255, np.ones((65, 65), np.uint8))
    rgb_g = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    fill_g = cv2.cvtColor(fill, cv2.COLOR_RGB2GRAY).astype(np.float32)
    darker = ((rgb_g < 90) & ((rgb_g + 18.0) < fill_g)).astype(np.uint8) * 255
    zone = np.zeros_like(person)
    zone[int(h * 0.52) :, :] = 255
    protect = _structure_protect_mask(rgb.shape)
    extra = cv2.bitwise_and(cv2.bitwise_and(darker, near), zone)
    extra = cv2.bitwise_and(extra, cv2.bitwise_not(protect))
    if int(extra.max()) == 0:
        return person
    extra = cv2.dilate(extra, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17)))
    expanded = cv2.bitwise_or(person, extra)
    expanded[:, : max(12, int(rgb.shape[1] * 0.145))] = person[:, : max(12, int(rgb.shape[1] * 0.145))]
    return expanded


def _composite_fill(rgb, person, fill_rgb):
    fill = cv2.resize(fill_rgb, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_LINEAR)
    # Prefer fill for person region; if fill still has humans, fall back to LaMa in those pixels.
    session = PhoneStudioErasePerson._human_session()
    fill_person = _person_mask(fill, session, grow=8, blur=9)
    if int(fill_person.max()) > 0:
        lama_fill = _lama_raw(fill, fill_person)
        if lama_fill is not None:
            fill = _lock_unmasked(fill, lama_fill, fill_person)
    person = _expand_person_with_fill_diff(rgb, person, fill)
    # Soften floor seams: widen the floor edit band before blending.
    h = rgb.shape[0]
    floor = np.zeros_like(person)
    floor[int(h * 0.55) :, :] = 255
    person = cv2.bitwise_or(
        person,
        cv2.bitwise_and(cv2.dilate(person, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (33, 33))), floor),
    )
    # Never paste fill over the left rail / hazard strip.
    protect = _structure_protect_mask(rgb.shape)
    person = cv2.bitwise_and(person, cv2.bitwise_not(protect))
    out = _lock_unmasked(rgb, fill, person, soft=True)
    return _cleanup_residual_dark(rgb, out, person, fill=fill)


class PhoneStudioErasePerson:
    _session = None
    _lama = None
    _lama_device = None

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "image": ("IMAGE",),
                "grow": ("INT", {"default": 32, "min": 0, "max": 128, "step": 1}),
                "blur": ("INT", {"default": 25, "min": 0, "max": 64, "step": 1}),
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

    @classmethod
    def _lama_model(cls, device, model_path):
        if cls._lama is None or cls._lama_device != device:
            cls._lama = torch.jit.load(str(model_path), map_location=device)
            cls._lama.eval()
            cls._lama_device = device
        return cls._lama

    def erase(self, image, grow=32, blur=25, fill_image=None):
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
                outs.append(image[idx].detach().cpu().float())
                continue
            if fill is not None:
                filled = _composite_fill(rgb, person, fill)
            else:
                filled = _lama_inpaint(rgb, person)
                if filled is None:
                    filled = _multiscale_inpaint(rgb, person)
                else:
                    filled = _cleanup_residual_dark(rgb, filled, person)
            outs.append(torch.from_numpy(filled.astype(np.float32) / 255.0))
        return (torch.stack(outs, dim=0),)
