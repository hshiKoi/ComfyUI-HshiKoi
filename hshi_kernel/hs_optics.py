# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

import gc
import math
from typing import List, Optional

import torch
import torch.nn.functional as F

try:
    import comfy.model_management as model_management  # type: ignore
except ImportError:  # pragma: no cover - headless test fallback
    model_management = None  # type: ignore


_COLOR_CHUNK_PIXELS = 262144  # 512x512 pixels per chunk (~12MB peak instead of >400MB at 4MP)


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


def _get_compute_device(fallback: torch.device) -> torch.device:
    if model_management is not None:
        try:
            return model_management.get_torch_device()
        except Exception:
            pass
    if torch.cuda.is_available():
        return torch.device("cuda")
    return fallback


def _box_filter(x: torch.Tensor, radius: int) -> torch.Tensor:
    if radius <= 0:
        return x
    h, w = x.shape[-2], x.shape[-1]
    safe_r = min(int(radius), max(0, min(h, w) - 1))
    if safe_r <= 0:
        return x
    padded = F.pad(x, (safe_r, safe_r, safe_r, safe_r), mode="reflect")
    kernel = 2 * safe_r + 1
    out = F.avg_pool2d(padded, kernel_size=kernel, stride=1)
    del padded
    return out


def _rgb_to_luma(x: torch.Tensor) -> torch.Tensor:
    return (
        0.2126 * x[:, 0:1, :, :]
        + 0.7152 * x[:, 1:2, :, :]
        + 0.0722 * x[:, 2:3, :, :]
    )


def guided_denoise(x: torch.Tensor, strength: float) -> torch.Tensor:
    """Edge-preserving luminance-guided filter that cleans micro-noise without waxy skin."""
    if strength <= 1e-4:
        return x
    s = max(0.0, min(1.0, float(strength)))
    radius = max(2, int(round(2 + s * 4)))
    eps = 0.00035 + (s * s) * 0.0085

    guide = _rgb_to_luma(x)
    mean_i = _box_filter(guide, radius)
    mean_p = _box_filter(x, radius)

    corr_ip = _box_filter(guide * x, radius)
    cov_ip = corr_ip - mean_i * mean_p
    del corr_ip

    mean_ii = _box_filter(guide * guide, radius)
    var_i = torch.clamp(mean_ii - mean_i * mean_i, min=0.0)
    del mean_ii

    a = cov_ip / (var_i + eps)
    del cov_ip, var_i
    b = mean_p - a * mean_i
    del mean_p, mean_i

    mean_a = _box_filter(a, radius)
    del a
    mean_b = _box_filter(b, radius)
    del b

    filtered = mean_a * guide + mean_b
    del mean_a, mean_b, guide

    blend = min(1.0, s * 1.1)
    out = torch.lerp(x, filtered, blend)
    del filtered
    return out


def gaussian_blur_2d(x: torch.Tensor, sigma: float) -> torch.Tensor:
    if sigma <= 1e-4:
        return x
    h, w = x.shape[-2], x.shape[-1]
    radius = max(1, int(math.ceil(sigma * 3.0)))
    radius = min(radius, max(0, min(h, w) - 1))
    if radius <= 0:
        return x

    coords = torch.arange(-radius, radius + 1, device=x.device, dtype=x.dtype)
    kernel_1d = torch.exp(-0.5 * (coords / sigma) ** 2)
    kernel_1d = kernel_1d / kernel_1d.sum()

    channels = x.shape[1]
    k_h = kernel_1d.view(1, 1, 1, -1).expand(channels, 1, 1, -1)
    k_v = kernel_1d.view(1, 1, -1, 1).expand(channels, 1, -1, 1)

    pad_h = F.pad(x, (radius, radius, 0, 0), mode="reflect")
    out = F.conv2d(pad_h, k_h, groups=channels)
    del pad_h
    pad_v = F.pad(out, (0, 0, radius, radius), mode="reflect")
    del out
    out = F.conv2d(pad_v, k_v, groups=channels)
    del pad_v
    return out


def apply_clarity_and_sharpen(
    x: torch.Tensor,
    clarity: float,
    sharpen: float,
) -> torch.Tensor:
    """Chroma-neutral luminance refinement (pure Y-channel additive delta)."""
    if abs(clarity) <= 1e-4 and sharpen <= 1e-4:
        return x

    luma = _rgb_to_luma(x)
    delta = torch.zeros_like(luma)

    if abs(clarity) > 1e-4:
        h, w = x.shape[-2], x.shape[-1]
        mid_sigma = max(4.0, min(18.0, min(h, w) * 0.008))
        low_luma = gaussian_blur_2d(luma, mid_sigma)
        mid_freq = luma - low_luma
        del low_luma
        midtone_mask = 1.0 - (2.0 * luma - 1.0).pow(4)
        delta = delta + (float(clarity) * 0.40) * mid_freq * midtone_mask
        del mid_freq, midtone_mask

    if sharpen > 1e-4:
        fine_low = gaussian_blur_2d(luma, sigma=1.0)
        high_freq = luma - fine_low
        del fine_low
        clamped_hf = torch.tanh(high_freq * 8.0) / 8.0
        del high_freq
        delta = delta + (float(sharpen) * 0.85) * clamped_hf
        del clamped_hf
    del luma

    max_ch = x.max(dim=1, keepdim=True).values
    min_ch = x.min(dim=1, keepdim=True).values
    headroom_pos = torch.clamp((1.0 - max_ch) * 6.0, 0.0, 1.0)
    headroom_neg = torch.clamp(min_ch * 6.0, 0.0, 1.0)
    del max_ch, min_ch
    safe_delta = torch.where(delta >= 0.0, delta * headroom_pos, delta * headroom_neg)
    del delta, headroom_pos, headroom_neg

    out = torch.clamp(x + safe_delta, 0.0, 1.0)
    del safe_delta
    return out


def _proxy_for_color_stats(img_chw: torch.Tensor, max_edge: int = 64) -> torch.Tensor:
    """
    Area-pool [3, H, W] to <= 64px before estimating global color statistics.
    Eliminates high-frequency micro-noise mismatch between raw Base and denoised Hires passes.
    """
    _, h, w = img_chw.shape
    longest = max(h, w)
    if longest <= max_edge:
        return img_chw
    scale = float(max_edge) / float(longest)
    nh = max(16, int(round(h * scale)))
    nw = max(16, int(round(w * scale)))
    return F.interpolate(img_chw.unsqueeze(0), size=(nh, nw), mode="area").squeeze(0)


def _srgb_to_linear(c: torch.Tensor) -> torch.Tensor:
    c = torch.clamp(c, 0.0, 1.0)
    return torch.where(c <= 0.04045, c / 12.92, torch.pow((c + 0.055) / 1.055, 2.4))


def _linear_to_srgb(c: torch.Tensor) -> torch.Tensor:
    c = torch.clamp(c, 0.0, 1.0)
    return torch.where(
        c <= 0.0031308,
        c * 12.92,
        1.055 * torch.pow(torch.clamp(c, min=1e-8), 1.0 / 2.4) - 0.055,
    )


def _srgb_to_oklab(rgb: torch.Tensor) -> torch.Tensor:
    """Convert [N, 3] sRGB (0..1) to perceptually orthogonal OKLab."""
    lin = _srgb_to_linear(rgb)
    r, g, b = lin[:, 0], lin[:, 1], lin[:, 2]

    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b

    l_ = torch.clamp(l, min=0.0).pow(1.0 / 3.0)
    m_ = torch.clamp(m, min=0.0).pow(1.0 / 3.0)
    s_ = torch.clamp(s, min=0.0).pow(1.0 / 3.0)

    L = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    b_ch = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return torch.stack((L, a, b_ch), dim=-1)


def _oklab_to_srgb(lab: torch.Tensor) -> torch.Tensor:
    L, a, b_ch = lab[:, 0], lab[:, 1], lab[:, 2]

    l_ = L + 0.3963377774 * a + 0.2158037573 * b_ch
    m_ = L - 0.1055613458 * a - 0.0638541728 * b_ch
    s_ = L - 0.0894841775 * a - 1.2914855480 * b_ch

    l = l_ * l_ * l_
    m = m_ * m_ * m_
    s = s_ * s_ * s_

    r = 4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s
    g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s
    b = -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s
    return _linear_to_srgb(torch.stack((r, g, b), dim=-1))


def _oklab_transfer_single(target_chw: torch.Tensor, ref_chw: torch.Tensor) -> torch.Tensor:
    """
    Skin-safe OKLab color alignment with chunked execution to keep 4MP peak VRAM tiny.
    """
    _, h, w = target_chw.shape
    t_stat = _srgb_to_oklab(_proxy_for_color_stats(target_chw).permute(1, 2, 0).reshape(-1, 3))
    r_stat = _srgb_to_oklab(_proxy_for_color_stats(ref_chw).permute(1, 2, 0).reshape(-1, 3))

    t_mean = t_stat.mean(dim=0, keepdim=True)
    r_mean = r_stat.mean(dim=0, keepdim=True)
    t_std = torch.clamp(t_stat.std(dim=0, keepdim=True), min=1e-3)
    r_std = torch.clamp(r_stat.std(dim=0, keepdim=True), min=1e-3)

    ratio = r_std / t_std
    scale = torch.stack(
        (
            torch.clamp(ratio[:, 0], 0.80, 1.25),
            torch.clamp(ratio[:, 1], 0.85, 1.18),
            torch.clamp(ratio[:, 2], 0.85, 1.18),
        ),
        dim=-1,
    )

    flat = target_chw.permute(1, 2, 0).reshape(-1, 3)
    total = int(flat.shape[0])
    out_flat = torch.empty_like(flat)
    for start in range(0, total, _COLOR_CHUNK_PIXELS):
        end = min(total, start + _COLOR_CHUNK_PIXELS)
        t_lab = _srgb_to_oklab(flat[start:end])
        matched_lab = (t_lab - t_mean) * scale + r_mean
        out_flat[start:end] = _oklab_to_srgb(matched_lab)
        del t_lab, matched_lab
    return out_flat.reshape(h, w, 3).permute(2, 0, 1).contiguous()


def _oklab_chroma_transfer_single(target_chw: torch.Tensor, ref_chw: torch.Tensor) -> torch.Tensor:
    """
    Luma-locked OKLab chroma-only alignment for cross-background / relighting edits.
    Preserves target luminance L verbatim and shields pure-white highlights & deep shadows.
    """
    _, h, w = target_chw.shape
    t_stat = _srgb_to_oklab(_proxy_for_color_stats(target_chw).permute(1, 2, 0).reshape(-1, 3))
    r_stat = _srgb_to_oklab(_proxy_for_color_stats(ref_chw).permute(1, 2, 0).reshape(-1, 3))

    t_mid_mask = (t_stat[:, 0] > 0.08) & (t_stat[:, 0] < 0.92)
    r_mid_mask = (r_stat[:, 0] > 0.08) & (r_stat[:, 0] < 0.92)
    min_t = max(16, int(t_stat.shape[0] * 0.05))
    min_r = max(16, int(r_stat.shape[0] * 0.05))

    t_ab_stat = t_stat[t_mid_mask, 1:3] if int(t_mid_mask.sum().item()) >= min_t else t_stat[:, 1:3]
    r_ab_stat = r_stat[r_mid_mask, 1:3] if int(r_mid_mask.sum().item()) >= min_r else r_stat[:, 1:3]

    t_ab_mean = t_ab_stat.mean(dim=0, keepdim=True)
    r_ab_mean = r_ab_stat.mean(dim=0, keepdim=True)
    t_ab_std = torch.clamp(t_ab_stat.std(dim=0, keepdim=True, unbiased=False), min=5e-3)
    r_ab_std = torch.clamp(r_ab_stat.std(dim=0, keepdim=True, unbiased=False), min=5e-3)

    ab_scale = torch.clamp(r_ab_std / t_ab_std, 0.85, 1.15)
    # Soft-bounded chroma mean shift prevents extreme monochrome backgrounds from tinting subjects
    delta_ab = 0.06 * torch.tanh((r_ab_mean - t_ab_mean) / 0.06)
    target_ab_center = t_ab_mean + delta_ab

    flat = target_chw.permute(1, 2, 0).reshape(-1, 3)
    total = int(flat.shape[0])
    out_flat = torch.empty_like(flat)
    for start in range(0, total, _COLOR_CHUNK_PIXELS):
        end = min(total, start + _COLOR_CHUNK_PIXELS)
        t_lab = _srgb_to_oklab(flat[start:end])
        l_ch = t_lab[:, 0:1]
        ab_ch = t_lab[:, 1:3]

        # Smooth highlight (L: 0.84 -> 0.96) and shadow (L: 0.08 -> 0.20) neutral shields
        hi_t = torch.clamp((0.96 - l_ch) / 0.12, 0.0, 1.0)
        hi_w = hi_t * hi_t * (3.0 - 2.0 * hi_t)
        lo_t = torch.clamp((l_ch - 0.08) / 0.12, 0.0, 1.0)
        lo_w = lo_t * lo_t * (3.0 - 2.0 * lo_t)
        shield = hi_w * lo_w

        shifted_ab = (ab_ch - t_ab_mean) * ab_scale + target_ab_center
        matched_ab = torch.lerp(ab_ch, shifted_ab, shield)
        matched_lab = torch.cat((l_ch, matched_ab), dim=-1)
        out_flat[start:end] = _oklab_to_srgb(matched_lab)
        del t_lab, l_ch, ab_ch, hi_t, hi_w, lo_t, lo_w, shield, shifted_ab, matched_ab, matched_lab
    return out_flat.reshape(h, w, 3).permute(2, 0, 1).contiguous()


def _mkl_transfer_single(target_chw: torch.Tensor, ref_chw: torch.Tensor) -> torch.Tensor:
    """
    Damped, spectrally-bounded Monge-Kantorovich Linear (MKL) color transfer.
    Uses NaN-safe area proxies, Tikhonov damping, and chunked pixel transform.
    """
    t_stat = _proxy_for_color_stats(target_chw).permute(1, 2, 0).reshape(-1, 3)
    r_stat = _proxy_for_color_stats(ref_chw).permute(1, 2, 0).reshape(-1, 3)
    t_stat = torch.clamp(torch.nan_to_num(t_stat, nan=0.0, posinf=1.0, neginf=0.0), 0.0, 1.0)
    r_stat = torch.clamp(torch.nan_to_num(r_stat, nan=0.0, posinf=1.0, neginf=0.0), 0.0, 1.0)

    t_mean = t_stat.mean(dim=0, keepdim=True)
    r_mean = r_stat.mean(dim=0, keepdim=True)

    t_c = t_stat - t_mean
    r_c = r_stat - r_mean

    n_t = max(1.0, float(t_c.shape[0] - 1))
    n_r = max(1.0, float(r_c.shape[0] - 1))

    cov_t = ((t_c.T @ t_c) / n_t).detach().cpu().to(torch.float64)
    cov_r = ((r_c.T @ r_c) / n_r).detach().cpu().to(torch.float64)

    eye = torch.eye(3, dtype=torch.float64) * 2e-3
    cov_t = 0.5 * (cov_t + cov_t.T) + eye
    cov_r = 0.5 * (cov_r + cov_r.T) + eye

    evals_t, evecs_t = torch.linalg.eigh(cov_t)
    evals_t = torch.clamp(evals_t, min=1e-4)
    sqrt_t = evecs_t @ torch.diag(torch.sqrt(evals_t)) @ evecs_t.T
    inv_sqrt_t = evecs_t @ torch.diag(1.0 / torch.sqrt(evals_t)) @ evecs_t.T

    mid = sqrt_t @ cov_r @ sqrt_t
    mid = 0.5 * (mid + mid.T)
    evals_m, evecs_m = torch.linalg.eigh(mid)
    evals_m = torch.clamp(evals_m, min=1e-4)
    sqrt_mid = evecs_m @ torch.diag(torch.sqrt(evals_m)) @ evecs_m.T

    transform_f64 = inv_sqrt_t @ sqrt_mid @ inv_sqrt_t
    transform_f64 = 0.5 * (transform_f64 + transform_f64.T)

    # Bound spectral gain of MKL matrix so minor chroma axes can never explode
    t_vals, t_vecs = torch.linalg.eigh(transform_f64)
    t_vals = torch.clamp(t_vals, min=0.88, max=1.12)
    safe_transform = (t_vecs @ torch.diag(t_vals) @ t_vecs.T).to(
        device=target_chw.device,
        dtype=target_chw.dtype,
    )

    _, h, w = target_chw.shape
    flat = target_chw.permute(1, 2, 0).reshape(-1, 3)
    total = int(flat.shape[0])
    out_flat = torch.empty_like(flat)
    for start in range(0, total, _COLOR_CHUNK_PIXELS):
        end = min(total, start + _COLOR_CHUNK_PIXELS)
        out_flat[start:end] = torch.clamp(
            (flat[start:end] - t_mean) @ safe_transform.T + r_mean,
            0.0,
            1.0,
        )
    return out_flat.reshape(h, w, 3).permute(2, 0, 1).contiguous()


def apply_color_match(
    x: torch.Tensor,
    ref: Optional[torch.Tensor],
    strength: float,
    mode: str = "oklab",
) -> torch.Tensor:
    if ref is None or strength <= 1e-4:
        return x

    s = max(0.0, min(1.0, float(strength)))
    b_t = x.shape[0]
    b_r = ref.shape[0]
    out_list = []

    for idx in range(b_t):
        t_chw = x[idx]
        r_chw = ref[min(idx, b_r - 1)]
        if mode == "mkl":
            matched = _mkl_transfer_single(t_chw, r_chw)
        elif mode == "oklab_chroma":
            matched = _oklab_chroma_transfer_single(t_chw, r_chw)
        else:
            matched = _oklab_transfer_single(t_chw, r_chw)
        out_list.append(torch.lerp(t_chw, matched, s))
        del matched

    return torch.stack(out_list, dim=0)


def _finish_single_frame(
    frame_hwc: torch.Tensor,
    ref_hwc: Optional[torch.Tensor],
    compute_device: torch.device,
    denoise: float,
    clarity: float,
    sharpen: float,
    color_match_strength: float,
    color_match_mode: str,
    detail_blend: float,
) -> torch.Tensor:
    rgb_src = frame_hwc[..., :3].detach().to(device=compute_device, dtype=torch.float32)
    if not torch.isfinite(rgb_src).all():
        rgb_src = torch.nan_to_num(rgb_src, nan=0.0, posinf=1.0, neginf=0.0)
    rgb_src = torch.clamp(rgb_src, 0.0, 1.0)

    x = rgb_src.unsqueeze(0).permute(0, 3, 1, 2).contiguous()
    del rgb_src
    keep_original = detail_blend > 1e-4
    original_x = x if keep_original else None

    x = guided_denoise(x, denoise)
    x = apply_clarity_and_sharpen(x, clarity, sharpen)

    if keep_original and original_x is not None:
        db = max(0.0, min(1.0, float(detail_blend)))
        x = torch.lerp(x, original_x, db)
        del original_x

    if ref_hwc is not None and color_match_strength > 1e-4:
        ref_rgb = ref_hwc[..., :3].detach().to(device=compute_device, dtype=torch.float32)
        if not torch.isfinite(ref_rgb).all():
            ref_rgb = torch.nan_to_num(ref_rgb, nan=0.0, posinf=1.0, neginf=0.0)
        ref_rgb = torch.clamp(ref_rgb, 0.0, 1.0)
        ref_nchw = ref_rgb.unsqueeze(0).permute(0, 3, 1, 2).contiguous()
        del ref_rgb
        x = apply_color_match(x, ref_nchw, color_match_strength, mode=color_match_mode)
        del ref_nchw

    out_hwc = torch.clamp(x.squeeze(0).permute(1, 2, 0).contiguous(), 0.0, 1.0)
    del x
    return out_hwc


def finish_grade_pipeline(
    image: torch.Tensor,
    denoise: float = 0.10,
    clarity: float = 0.05,
    sharpen: float = 0.18,
    color_match_strength: float = 0.80,
    color_match_mode: str = "oklab",
    detail_blend: float = 0.25,
    reference_image: Optional[torch.Tensor] = None,
) -> torch.Tensor:
    """
    Color-true pure-PyTorch finishing pipeline for ComfyUI IMAGE [B, H, W, C].
    Streams per-frame with chunked color alignment and automatic CPU OOM fallback.
    Supports RGB and RGBA tensors (alpha preserved intact).
    """
    ref_batch = (
        int(reference_image.shape[0])
        if (reference_image is not None and torch.is_tensor(reference_image))
        else 0
    )
    if (
        denoise <= 1e-4
        and abs(clarity) <= 1e-4
        and sharpen <= 1e-4
        and (color_match_strength <= 1e-4 or ref_batch == 0)
    ):
        return image

    orig_device = image.device
    orig_dtype = image.dtype
    compute_device = _get_compute_device(orig_device)

    has_alpha = image.shape[-1] == 4
    alpha = image[..., 3:4] if has_alpha else None
    batch = int(image.shape[0])

    frames_out: List[torch.Tensor] = []
    used_cuda_temp = compute_device.type == "cuda" and orig_device.type != "cuda"

    for idx in range(batch):
        frame = image[idx]
        ref_frame = (
            reference_image[min(idx, ref_batch - 1)]
            if ref_batch > 0 and reference_image is not None
            else None
        )
        try:
            res = _finish_single_frame(
                frame_hwc=frame,
                ref_hwc=ref_frame,
                compute_device=compute_device,
                denoise=denoise,
                clarity=clarity,
                sharpen=sharpen,
                color_match_strength=color_match_strength,
                color_match_mode=color_match_mode,
                detail_blend=detail_blend,
            )
        except Exception as exc:
            if compute_device.type == "cuda" and _is_oom_error(exc):
                _release_cuda_cache()
                compute_device = torch.device("cpu")
                res = _finish_single_frame(
                    frame_hwc=frame,
                    ref_hwc=ref_frame,
                    compute_device=compute_device,
                    denoise=denoise,
                    clarity=clarity,
                    sharpen=sharpen,
                    color_match_strength=color_match_strength,
                    color_match_mode=color_match_mode,
                    detail_blend=detail_blend,
                )
            else:
                raise
        frames_out.append(res.to(device=orig_device, dtype=orig_dtype).contiguous())
        del res

    out_rgb = torch.stack(frames_out, dim=0).contiguous()
    del frames_out

    if used_cuda_temp:
        _release_cuda_cache()

    if has_alpha and alpha is not None:
        return torch.cat((out_rgb, alpha), dim=-1).contiguous()
    return out_rgb
