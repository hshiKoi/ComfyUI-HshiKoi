# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

import math
from typing import Any, Dict, Optional, Tuple

import torch
import torch.nn.functional as F

try:
    import comfy.utils  # type: ignore
except ImportError:  # pragma: no cover - headless test fallback
    comfy = None  # type: ignore


_ASPECT_RATIOS: Dict[str, Tuple[int, int]] = {
    "2:3": (2, 3),
    "3:4": (3, 4),
    "9:16": (9, 16),
    "1:1": (1, 1),
    "3:2": (3, 2),
    "4:3": (4, 3),
    "16:9": (16, 9),
    "21:9": (21, 9),
}


def _align_dim(value: float, step: int) -> int:
    return max(step, int(round(value / float(step))) * step)


def _resize_image_lanczos(image: torch.Tensor, target_w: int, target_h: int) -> torch.Tensor:
    src_h, src_w = int(image.shape[1]), int(image.shape[2])
    if src_w == target_w and src_h == target_h:
        return image.detach().contiguous()

    orig_device = image.device
    orig_dtype = image.dtype
    nchw = image.detach().permute(0, 3, 1, 2).contiguous().float()
    channels = int(nchw.shape[1])

    scaled: Optional[torch.Tensor] = None
    if comfy is not None and hasattr(comfy.utils, "common_upscale"):
        method = "lanczos" if channels == 3 else "bicubic"
        try:
            scaled = comfy.utils.common_upscale(nchw, target_w, target_h, method, "disabled")
        except Exception:
            scaled = None

    if scaled is None:
        scaled = F.interpolate(
            nchw,
            size=(target_h, target_w),
            mode="bicubic",
            align_corners=False,
            antialias=True,
        )
    del nchw
    out = torch.clamp(scaled.permute(0, 2, 3, 1).contiguous(), 0.0, 1.0)
    del scaled
    return out.to(device=orig_device, dtype=orig_dtype).contiguous()


class HshiCanvasSize:
    """All-in-one canvas resolution, image scaling, and multi-architecture empty latent generator."""

    CATEGORY = "HshiKoi"
    FUNCTION = "build"
    RETURN_TYPES = ("LATENT", "IMAGE", "INT", "INT")
    RETURN_NAMES = ("latent", "image", "width", "height")

    @classmethod
    def INPUT_TYPES(cls) -> Dict[str, Any]:
        return {
            "required": {
                "aspect_ratio": (
                    ["2:3", "3:4", "9:16", "1:1", "3:2", "4:3", "16:9", "21:9", "from_image"],
                    {"default": "2:3"},
                ),
                "megapixels": (
                    "FLOAT",
                    {"default": 1.0, "min": 0.0, "max": 16.0, "step": 0.25},
                ),
                "batch_size": (
                    "INT",
                    {"default": 1, "min": 1, "max": 64, "step": 1},
                ),
                "latent_type": (
                    ["standard (8x)", "flux2 (16x)", "16ch (8x)"],
                    {"default": "standard (8x)"},
                ),
                "align_to": (
                    "INT",
                    {"default": 32, "min": 8, "max": 128, "step": 8},
                ),
            },
            "optional": {
                "image": ("IMAGE",),
            },
        }

    def build(
        self,
        aspect_ratio: str = "2:3",
        megapixels: float = 1.0,
        batch_size: int = 1,
        latent_type: str = "standard (8x)",
        align_to: int = 32,
        image: Optional[torch.Tensor] = None,
    ) -> Tuple[Dict[str, Any], torch.Tensor, int, int]:
        with torch.no_grad():
            stride = 16 if latent_type == "flux2 (16x)" else 8
            channels = 128 if latent_type == "flux2 (16x)" else (16 if latent_type == "16ch (8x)" else 4)

            step = max(stride, int(align_to))
            if step % stride != 0:
                step = ((step + stride - 1) // stride) * stride

            has_image = image is not None and torch.is_tensor(image) and image.ndim == 4

            if aspect_ratio == "from_image" and has_image:
                src_h, src_w = int(image.shape[1]), int(image.shape[2])
                if megapixels <= 1e-4:
                    out_w = _align_dim(float(src_w), step)
                    out_h = _align_dim(float(src_h), step)
                else:
                    ratio = float(src_w) / max(1.0, float(src_h))
                    target_pixels = max(65536.0, float(megapixels) * 1_000_000.0)
                    raw_h = math.sqrt(target_pixels / max(1e-6, ratio))
                    out_w = _align_dim(raw_h * ratio, step)
                    out_h = _align_dim(raw_h, step)
            else:
                rw, rh = _ASPECT_RATIOS.get(aspect_ratio, (1, 1))
                ratio = float(rw) / float(rh)
                mp = float(megapixels) if megapixels > 1e-4 else 1.0
                target_pixels = max(65536.0, mp * 1_000_000.0)
                raw_h = math.sqrt(target_pixels / max(1e-6, ratio))
                out_w = _align_dim(raw_h * ratio, step)
                out_h = _align_dim(raw_h, step)

            lat_h = max(1, out_h // stride)
            lat_w = max(1, out_w // stride)
            bs = max(1, int(batch_size))

            latent = {"samples": torch.zeros((bs, channels, lat_h, lat_w), dtype=torch.float32)}
            if has_image and image is not None:
                out_image = _resize_image_lanczos(image, out_w, out_h)
            else:
                out_image = torch.zeros((1, 64, 64, 3), dtype=torch.float32)

        return (latent, out_image, int(out_w), int(out_h))
