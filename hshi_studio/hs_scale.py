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


def _slerp(val: float, low: torch.Tensor, high: torch.Tensor) -> torch.Tensor:
    dims = low.shape
    low_flat = low.reshape(dims[0], -1)
    high_flat = high.reshape(dims[0], -1)

    low_norm = low_flat / torch.clamp(torch.norm(low_flat, dim=1, keepdim=True), min=1e-8)
    high_norm = high_flat / torch.clamp(torch.norm(high_flat, dim=1, keepdim=True), min=1e-8)
    dot = torch.clamp((low_norm * high_norm).sum(dim=1), -0.999999, 0.999999)
    omega = torch.acos(dot)
    so = torch.sin(omega)

    w_low = (torch.sin((1.0 - val) * omega) / torch.clamp(so, min=1e-8)).unsqueeze(1)
    w_high = (torch.sin(val * omega) / torch.clamp(so, min=1e-8)).unsqueeze(1)
    res = w_low * low_flat + w_high * high_flat

    linear = (1.0 - val) * low_flat + val * high_flat
    small = (so < 1e-5).unsqueeze(1)
    res = torch.where(small, linear, res)
    return res.reshape(dims)


def _upscale_tensor_4d(
    tensor: torch.Tensor,
    target_w: int,
    target_h: int,
    method: str,
) -> torch.Tensor:
    if comfy is not None and hasattr(comfy.utils, "common_upscale"):
        return comfy.utils.common_upscale(tensor, target_w, target_h, method, "disabled")

    if method == "bislerp":
        lin = F.interpolate(tensor, size=(target_h, target_w), mode="bilinear", align_corners=False)
        cub = F.interpolate(tensor, size=(target_h, target_w), mode="bicubic", align_corners=False)
        return _slerp(0.5, lin, cub)
    if method == "lanczos":
        return F.interpolate(tensor, size=(target_h, target_w), mode="bicubic", align_corners=False, antialias=True)
    if method == "nearest-exact":
        return F.interpolate(tensor, size=(target_h, target_w), mode="nearest-exact")
    if method == "area":
        return F.interpolate(tensor, size=(target_h, target_w), mode="area")
    return F.interpolate(tensor, size=(target_h, target_w), mode=method, align_corners=False)


def _align_dim(value: float, step: int) -> int:
    return max(step, int(round(value / float(step))) * step)


def _compute_target_size(
    src_w: int,
    src_h: int,
    mode: str,
    value: float,
    step: int,
) -> Tuple[int, int]:
    if mode == "megapixels":
        target_pixels = max(65536.0, float(value) * 1_000_000.0)
        ratio = float(src_w) / max(1.0, float(src_h))
        raw_h = math.sqrt(target_pixels / max(1e-6, ratio))
        raw_w = raw_h * ratio
    else:
        factor = max(0.25, float(value))
        raw_w = src_w * factor
        raw_h = src_h * factor
    return _align_dim(raw_w, step), _align_dim(raw_h, step)


class HshiLatentUpscale:
    """Unified, alignment-safe latent & pixel upscaler supporting 4D/5D latents and optional VAE encode."""

    CATEGORY = "HshiKoi"
    FUNCTION = "upscale"
    RETURN_TYPES = ("LATENT", "IMAGE", "INT", "INT")
    RETURN_NAMES = ("latent", "image", "width", "height")

    @classmethod
    def INPUT_TYPES(cls) -> Dict[str, Any]:
        return {
            "required": {
                "mode": (["scale_by", "megapixels"], {"default": "scale_by"}),
                "value": (
                    "FLOAT",
                    {"default": 1.5, "min": 0.25, "max": 16.0, "step": 0.05},
                ),
                "method": (
                    ["bislerp", "bicubic", "lanczos", "bilinear", "area", "nearest-exact"],
                    {"default": "bislerp"},
                ),
                "align_to": (
                    "INT",
                    {"default": 32, "min": 8, "max": 128, "step": 8},
                ),
            },
            "optional": {
                "samples": ("LATENT",),
                "image": ("IMAGE",),
                "vae": ("VAE",),
            },
        }

    def upscale(
        self,
        mode: str = "scale_by",
        value: float = 1.5,
        method: str = "bislerp",
        align_to: int = 32,
        samples: Optional[Dict[str, Any]] = None,
        image: Optional[torch.Tensor] = None,
        vae: Optional[Any] = None,
    ) -> Tuple[Dict[str, Any], torch.Tensor, int, int]:
        step = max(8, int(align_to))
        out_latent: Optional[Dict[str, Any]] = None
        out_image: Optional[torch.Tensor] = None
        out_w, out_h = 1024, 1024

        # 1. Pixel-space upscale (with optional automatic VAE encode)
        if image is not None and torch.is_tensor(image):
            src_h, src_w = int(image.shape[1]), int(image.shape[2])
            out_w, out_h = _compute_target_size(src_w, src_h, mode, value, step)

            # bislerp is latent-oriented; use crisp bicubic for pixel space if bislerp is left selected
            pix_method = "bicubic" if method == "bislerp" else method
            if out_w != src_w or out_h != src_h:
                nchw = image.permute(0, 3, 1, 2).contiguous()
                scaled = _upscale_tensor_4d(nchw, out_w, out_h, pix_method)
                out_image = torch.clamp(scaled.permute(0, 2, 3, 1).contiguous(), 0.0, 1.0)
            else:
                out_image = image

            if vae is not None:
                encoded = vae.encode(out_image[:, :, :, :3])
                out_latent = {"samples": encoded}

        # 2. Pure latent-space upscale (4D & 5D compatible, auto 8x / 16x stride)
        if samples is not None and out_latent is None:
            tensor = samples["samples"]
            is_5d = tensor.ndim == 5
            if is_5d:
                b, c, t, lat_h, lat_w = tensor.shape
                work_4d = tensor.permute(0, 2, 1, 3, 4).reshape(b * t, c, lat_h, lat_w)
            else:
                b, c, lat_h, lat_w = tensor.shape
                t = 1
                work_4d = tensor

            stride = 16 if c >= 64 else 8
            lat_step = max(stride, step)
            if lat_step % stride != 0:
                lat_step = ((lat_step + stride - 1) // stride) * stride

            src_w = lat_w * stride
            src_h = lat_h * stride
            out_w, out_h = _compute_target_size(src_w, src_h, mode, value, lat_step)
            target_lat_w = max(1, out_w // stride)
            target_lat_h = max(1, out_h // stride)

            # lanczos is pixel-only; fall back safely to bicubic in latent space
            lat_method = "bicubic" if method == "lanczos" else method
            if target_lat_w != lat_w or target_lat_h != lat_h:
                scaled_4d = _upscale_tensor_4d(work_4d, target_lat_w, target_lat_h, lat_method)
            else:
                scaled_4d = work_4d.clone()

            if is_5d:
                out_tensor = scaled_4d.reshape(b, t, c, target_lat_h, target_lat_w).permute(0, 2, 1, 3, 4)
            else:
                out_tensor = scaled_4d

            out_latent = samples.copy()
            out_latent["samples"] = out_tensor

            noise_mask = out_latent.get("noise_mask")
            if noise_mask is not None and torch.is_tensor(noise_mask) and noise_mask.ndim == 4:
                out_latent["noise_mask"] = F.interpolate(
                    noise_mask,
                    size=(target_lat_h, target_lat_w),
                    mode="bilinear",
                    align_corners=False,
                )

        if out_latent is None:
            out_latent = {"samples": torch.zeros((1, 4, max(1, out_h // 8), max(1, out_w // 8)), dtype=torch.float32)}
        if out_image is None:
            out_image = torch.zeros((1, 64, 64, 3), dtype=torch.float32)

        return (out_latent, out_image, int(out_w), int(out_h))
