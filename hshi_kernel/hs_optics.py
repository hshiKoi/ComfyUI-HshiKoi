# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

import math
from typing import Optional

import torch
import torch.nn.functional as F

try:
    import comfy.model_management as model_management  # type: ignore
except ImportError:  # pragma: no cover - headless test fallback
    model_management = None  # type: ignore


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
    return F.avg_pool2d(padded, kernel_size=kernel, stride=1)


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

    mean_ii = _box_filter(guide * guide, radius)
    var_i = torch.clamp(mean_ii - mean_i * mean_i, min=0.0)

    a = cov_ip / (var_i + eps)
    b = mean_p - a * mean_i

    mean_a = _box_filter(a, radius)
    mean_b = _box_filter(b, radius)
    filtered = mean_a * guide + mean_b

    blend = min(1.0, s * 1.1)
    return torch.lerp(x, filtered, blend)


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

    out = F.pad(x, (radius, radius, 0, 0), mode="reflect")
    out = F.conv2d(out, k_h, groups=channels)
    out = F.pad(out, (0, 0, radius, radius), mode="reflect")
    out = F.conv2d(out, k_v, groups=channels)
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
        midtone_mask = 1.0 - (2.0 * luma - 1.0).pow(4)
        delta = delta + (float(clarity) * 0.40) * mid_freq * midtone_mask

    if sharpen > 1e-4:
        fine_low = gaussian_blur_2d(luma, sigma=1.0)
        high_freq = luma - fine_low
        clamped_hf = torch.tanh(high_freq * 8.0) / 8.0
        delta = delta + (float(sharpen) * 0.85) * clamped_hf

    max_ch = x.max(dim=1, keepdim=True).values
    min_ch = x.min(dim=1, keepdim=True).values
    headroom_pos = torch.clamp((1.0 - max_ch) * 6.0, 0.0, 1.0)
    headroom_neg = torch.clamp(min_ch * 6.0, 0.0, 1.0)
    safe_delta = torch.where(delta >= 0.0, delta * headroom_pos, delta * headroom_neg)

    return torch.clamp(x + safe_delta, 0.0, 1.0)


def _proxy_for_color_stats(img_chw: torch.Tensor, max_edge: int = 64) -> torch.Tensor:
    """
    Area-pool [3, H, W] to <= 128px before estimating global color statistics.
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
    Skin-safe OKLab color alignment:
    - Estimates global statistics on noise-free 128px area proxies.
    - Strictly clamps chroma gain to [0.85, 1.18] so dark-background portraits never
      suffer green/magenta amplification or red skin shifts.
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

    t_lab = _srgb_to_oklab(target_chw.permute(1, 2, 0).reshape(-1, 3))
    matched_lab = (t_lab - t_mean) * scale + r_mean
    matched_rgb = _oklab_to_srgb(matched_lab)
    return matched_rgb.reshape(h, w, 3).permute(2, 0, 1)


def _mkl_transfer_single(target_chw: torch.Tensor, ref_chw: torch.Tensor) -> torch.Tensor:
    """
    Damped, spectrally-bounded Monge-Kantorovich Linear (MKL) color transfer.
    Uses 128px area proxies, Tikhonov damping (1e-3), and clamps symmetric transform
    eigenvalues to [0.80, 1.25] to guarantee zero green/magenta channel explosion.
    """
    t_stat = _proxy_for_color_stats(target_chw).permute(1, 2, 0).reshape(-1, 3)
    r_stat = _proxy_for_color_stats(ref_chw).permute(1, 2, 0).reshape(-1, 3)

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
    t_full = target_chw.permute(1, 2, 0).reshape(-1, 3)
    matched = (t_full - t_mean) @ safe_transform.T + r_mean
    return torch.clamp(matched.reshape(h, w, 3).permute(2, 0, 1), 0.0, 1.0)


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
        else:
            matched = _oklab_transfer_single(t_chw, r_chw)
        out_list.append(torch.lerp(t_chw, matched, s))

    return torch.stack(out_list, dim=0)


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
    Supports RGB and RGBA tensors (alpha preserved intact).
    """
    orig_device = image.device
    orig_dtype = image.dtype
    compute_device = _get_compute_device(orig_device)

    has_alpha = image.shape[-1] == 4
    alpha = image[..., 3:4] if has_alpha else None
    rgb_src = image[..., :3].to(device=compute_device, dtype=torch.float32)

    x = rgb_src.permute(0, 3, 1, 2).contiguous()
    original_x = x

    x = guided_denoise(x, denoise)
    x = apply_clarity_and_sharpen(x, clarity, sharpen)

    if detail_blend > 1e-4:
        db = max(0.0, min(1.0, float(detail_blend)))
        x = torch.lerp(x, original_x, db)

    if reference_image is not None and color_match_strength > 1e-4:
        ref_rgb = reference_image[..., :3].to(device=compute_device, dtype=torch.float32)
        ref_nchw = ref_rgb.permute(0, 3, 1, 2).contiguous()
        x = apply_color_match(x, ref_nchw, color_match_strength, mode=color_match_mode)

    out_rgb = torch.clamp(x.permute(0, 2, 3, 1).contiguous(), 0.0, 1.0)
    out_rgb = out_rgb.to(device=orig_device, dtype=orig_dtype)

    if has_alpha and alpha is not None:
        return torch.cat((out_rgb, alpha), dim=-1)
    return out_rgb
