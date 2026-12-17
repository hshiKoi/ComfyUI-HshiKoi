# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

import gc
import math
from typing import Any, Dict, Optional, Tuple

import torch
import torch.nn.functional as F

try:
    import comfy.utils  # type: ignore
except ImportError:  # pragma: no cover - headless test fallback
    comfy = None  # type: ignore

try:
    import comfy.model_management as model_management  # type: ignore
except ImportError:  # pragma: no cover - headless test fallback
    model_management = None  # type: ignore


def _is_oom_error(exc: BaseException) -> bool:
    oom_cls = getattr(torch.cuda, "OutOfMemoryError", None)
    if oom_cls is not None and isinstance(exc, oom_cls):
        return True
    msg = str(exc).lower()
    return "out of memory" in msg or "cudaerrormemoryallocation" in msg


def _release_cuda_cache() -> None:
    gc.collect()
    if model_management is not None and hasattr(model_management, "soft_empty_cache"):
        try:
            model_management.soft_empty_cache()
            return
        except Exception:
            pass
    if torch.cuda.is_available():
        try:
            torch.cuda.synchronize()
            torch.cuda.empty_cache()
        except Exception:
            pass


def _slerp(val: float, low: torch.Tensor, high: torch.Tensor) -> torch.Tensor:
    # Always compute spherical interpolation in float32 to prevent FP16/BF16 norm underflow NaNs.
    orig_dtype = low.dtype
    low_f = low.float()
    high_f = high.float()
    dims = low_f.shape
    low_flat = low_f.reshape(dims[0], -1)
    high_flat = high_f.reshape(dims[0], -1)

    low_norm = low_flat / torch.clamp(torch.norm(low_flat, dim=1, keepdim=True), min=1e-6)
    high_norm = high_flat / torch.clamp(torch.norm(high_flat, dim=1, keepdim=True), min=1e-6)
    dot = torch.clamp((low_norm * high_norm).sum(dim=1), -0.999999, 0.999999)
    omega = torch.acos(dot)
    so = torch.sin(omega)

    w_low = (torch.sin((1.0 - val) * omega) / torch.clamp(so, min=1e-6)).unsqueeze(1)
    w_high = (torch.sin(val * omega) / torch.clamp(so, min=1e-6)).unsqueeze(1)
    res = w_low * low_flat + w_high * high_flat

    linear = (1.0 - val) * low_flat + val * high_flat
    small = (so < 1e-4).unsqueeze(1)
    res = torch.where(small, linear, res).reshape(dims)
    return res.to(dtype=orig_dtype)


def _upscale_tensor_4d_impl(
    work_f32: torch.Tensor,
    target_w: int,
    target_h: int,
    method: str,
) -> torch.Tensor:
    # comfy.utils.lanczos internally converts to PIL RGB; restrict to 3-channel tensors.
    use_method = method
    if use_method == "lanczos" and int(work_f32.shape[1]) != 3:
        use_method = "bicubic"

    if comfy is not None and hasattr(comfy.utils, "common_upscale"):
        try:
            return comfy.utils.common_upscale(work_f32, target_w, target_h, use_method, "disabled")
        except Exception as exc:
            if _is_oom_error(exc):
                raise
            # Safe fallback to native PyTorch interpolation if common_upscale rejects unusual shapes/methods.

    if use_method == "bislerp":
        lin = F.interpolate(work_f32, size=(target_h, target_w), mode="bilinear", align_corners=False)
        cub = F.interpolate(work_f32, size=(target_h, target_w), mode="bicubic", align_corners=False)
        out = _slerp(0.5, lin, cub)
        del lin, cub
        return out
    if use_method == "lanczos":
        return F.interpolate(
            work_f32,
            size=(target_h, target_w),
            mode="bicubic",
            align_corners=False,
            antialias=True,
        )
    if use_method == "nearest-exact":
        return F.interpolate(work_f32, size=(target_h, target_w), mode="nearest-exact")
    if use_method == "area":
        return F.interpolate(work_f32, size=(target_h, target_w), mode="area")
    return F.interpolate(work_f32, size=(target_h, target_w), mode=use_method, align_corners=False)


def _upscale_tensor_4d(
    tensor: torch.Tensor,
    target_w: int,
    target_h: int,
    method: str,
) -> torch.Tensor:
    orig_device = tensor.device
    orig_dtype = tensor.dtype
    work_f32 = tensor.detach().contiguous().float()
    if not torch.isfinite(work_f32).all():
        work_f32 = torch.nan_to_num(work_f32, nan=0.0, posinf=1e4, neginf=-1e4)

    try:
        scaled = _upscale_tensor_4d_impl(work_f32, target_w, target_h, method)
    except Exception as exc:
        if work_f32.device.type == "cuda" and _is_oom_error(exc):
            cpu_in = work_f32.cpu()
            del work_f32
            _release_cuda_cache()
            scaled = _upscale_tensor_4d_impl(cpu_in, target_w, target_h, method)
            del cpu_in
            try:
                scaled = scaled.to(device=orig_device)
            except Exception:
                pass
        else:
            raise

    if not torch.isfinite(scaled).all():
        scaled = torch.nan_to_num(scaled, nan=0.0, posinf=1e4, neginf=-1e4)
    return scaled.to(device=orig_device, dtype=orig_dtype).contiguous()


def _upscale_noise_mask(
    noise_mask: torch.Tensor,
    target_lat_h: int,
    target_lat_w: int,
) -> torch.Tensor:
    orig_device = noise_mask.device
    orig_dtype = noise_mask.dtype
    m = noise_mask.detach()

    if m.ndim == 5:
        mb, mc, mt, mh, mw = m.shape
        if mh == target_lat_h and mw == target_lat_w:
            return m.contiguous()
        m4 = m.permute(0, 2, 1, 3, 4).contiguous().reshape(mb * mt, mc, mh, mw).float()
        s4 = F.interpolate(m4, size=(target_lat_h, target_lat_w), mode="bilinear", align_corners=False)
        out = s4.reshape(mb, mt, mc, target_lat_h, target_lat_w).permute(0, 2, 1, 3, 4).contiguous()
        del m4, s4
        return out.to(device=orig_device, dtype=orig_dtype).contiguous()

    if m.ndim == 4:
        if m.shape[-2] == target_lat_h and m.shape[-1] == target_lat_w:
            return m.contiguous()
        s4 = F.interpolate(m.float(), size=(target_lat_h, target_lat_w), mode="bilinear", align_corners=False)
        return s4.to(device=orig_device, dtype=orig_dtype).contiguous()

    if m.ndim == 3:
        if m.shape[-2] == target_lat_h and m.shape[-1] == target_lat_w:
            return m.contiguous()
        s4 = F.interpolate(
            m.unsqueeze(1).float(),
            size=(target_lat_h, target_lat_w),
            mode="bilinear",
            align_corners=False,
        ).squeeze(1)
        return s4.to(device=orig_device, dtype=orig_dtype).contiguous()

    return m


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


def _infer_latent_stride(samples: Dict[str, Any], channels: int) -> int:
    raw_ratio = samples.get("downscale_ratio_spacial")
    if isinstance(raw_ratio, (int, float)) and int(raw_ratio) in (8, 16, 32):
        return int(raw_ratio)
    if channels >= 64:
        return 16
    return 8


def _encode_image_safe(vae: Any, image_bhwc: torch.Tensor) -> torch.Tensor:
    rgb = image_bhwc[:, :, :, :3].detach().contiguous().float()
    if not torch.isfinite(rgb).all():
        rgb = torch.nan_to_num(rgb, nan=0.0, posinf=1.0, neginf=0.0)
    rgb = torch.clamp(rgb, 0.0, 1.0)
    try:
        encoded = vae.encode(rgb)
    except Exception as exc:
        if _is_oom_error(exc) and hasattr(vae, "encode_tiled"):
            _release_cuda_cache()
            encoded = vae.encode_tiled(rgb)
        else:
            raise
    del rgb
    return encoded.contiguous() if torch.is_tensor(encoded) else encoded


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

        with torch.no_grad():
            # 1. Pixel-space upscale (with optional automatic VAE encode)
            if image is not None and torch.is_tensor(image) and image.ndim == 4:
                src_h, src_w = int(image.shape[1]), int(image.shape[2])
                out_w, out_h = _compute_target_size(src_w, src_h, mode, value, step)

                # bislerp is latent-oriented; use crisp bicubic for pixel space if bislerp is left selected
                pix_method = "bicubic" if method == "bislerp" else method
                if out_w != src_w or out_h != src_h:
                    nchw = image.detach().permute(0, 3, 1, 2).contiguous()
                    scaled = _upscale_tensor_4d(nchw, out_w, out_h, pix_method)
                    del nchw
                    out_image = torch.clamp(scaled.permute(0, 2, 3, 1).contiguous(), 0.0, 1.0)
                    del scaled
                else:
                    out_image = image.detach().contiguous()

                if vae is not None:
                    encoded = _encode_image_safe(vae, out_image)
                    out_latent = {"samples": encoded}

            # 2. Pure latent-space upscale (4D & 5D compatible, multi-channel & DiT patch-2 safe)
            if samples is not None and out_latent is None:
                tensor = samples["samples"].detach()
                orig_device = tensor.device
                orig_dtype = tensor.dtype
                is_5d = tensor.ndim == 5
                if is_5d:
                    b, c, t, lat_h, lat_w = tensor.shape
                    work_4d = tensor.permute(0, 2, 1, 3, 4).contiguous().reshape(b * t, c, lat_h, lat_w)
                else:
                    b, c, lat_h, lat_w = tensor.shape
                    t = 1
                    work_4d = tensor.contiguous()

                stride = _infer_latent_stride(samples, int(c))
                # 8x-stride 16ch+ DiT architectures (Krea2, FLUX.1, Anima, Qwen, SD3) require patch-2 even latent dims.
                min_step = 16 if (stride == 8 and int(c) >= 16) else stride
                lat_step = max(min_step, step)
                if lat_step % min_step != 0:
                    lat_step = ((lat_step + min_step - 1) // min_step) * min_step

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
                del work_4d

                if is_5d:
                    out_tensor = (
                        scaled_4d.reshape(b, t, c, target_lat_h, target_lat_w)
                        .permute(0, 2, 1, 3, 4)
                        .contiguous()
                    )
                else:
                    out_tensor = scaled_4d.contiguous()
                del scaled_4d

                out_tensor = out_tensor.to(device=orig_device, dtype=orig_dtype).contiguous()

                out_latent = samples.copy()
                out_latent["samples"] = out_tensor

                noise_mask = out_latent.get("noise_mask")
                if noise_mask is not None and torch.is_tensor(noise_mask):
                    out_latent["noise_mask"] = _upscale_noise_mask(noise_mask, target_lat_h, target_lat_w)

            if out_latent is None:
                out_latent = {
                    "samples": torch.zeros((1, 4, max(1, out_h // 8), max(1, out_w // 8)), dtype=torch.float32)
                }
            if out_image is None:
                out_image = torch.zeros((1, 64, 64, 3), dtype=torch.float32)

        return (out_latent, out_image, int(out_w), int(out_h))
