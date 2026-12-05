"""Remove people while keeping the original framing. Prefer LaMa; optional fill only inside the mask."""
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
    if blur:
        person = cv2.GaussianBlur(person, (blur, blur), 0)
        _, person = cv2.threshold(person, 8, 255, cv2.THRESH_BINARY)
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


def _lama_inpaint(rgb, person):
    """Same-frame generative fill via local big-lama.pt; unmasked pixels stay from rgb."""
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
    out = (out[:h0, :w0] * 255).clip(0, 255).astype(np.uint8)
    return _lock_unmasked(rgb, out, person)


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


def _lock_unmasked(rgb, filled, person):
    """Keep original framing: only person-mask pixels may change."""
    out = rgb.copy()
    m = person > 127
    if filled.shape[:2] != rgb.shape[:2]:
        filled = cv2.resize(filled, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_LINEAR)
    out[m] = filled[m]
    feather = cv2.GaussianBlur(person, (15, 15), 0).astype(np.float32) / 255.0
    edge = (feather > 0.05) & (feather < 0.95)
    if np.any(edge):
        blend = feather[..., None]
        mixed = filled.astype(np.float32) * blend + rgb.astype(np.float32) * (1.0 - blend)
        out = np.where(edge[..., None], mixed, out).clip(0, 255).astype(np.uint8)
    hard = feather < 0.05
    out[hard] = rgb[hard]
    return out


def _composite_fill(rgb, person, fill_rgb):
    """Paste fill only inside the person mask; never replace the whole frame."""
    fill = cv2.resize(fill_rgb, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_LINEAR)
    return _lock_unmasked(rgb, fill, person)


class PhoneStudioErasePerson:
    _session = None
    _lama = None
    _lama_device = None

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

    @classmethod
    def _lama_model(cls, device, model_path):
        if cls._lama is None or cls._lama_device != device:
            cls._lama = torch.jit.load(str(model_path), map_location=device)
            cls._lama.eval()
            cls._lama_device = device
        return cls._lama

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
                outs.append(image[idx].detach().cpu().float())
                continue
            if fill is not None:
                filled = _composite_fill(rgb, person, fill)
            else:
                filled = _lama_inpaint(rgb, person)
                if filled is None:
                    filled = _multiscale_inpaint(rgb, person)
            outs.append(torch.from_numpy(filled.astype(np.float32) / 255.0))
        return (torch.stack(outs, dim=0),)
