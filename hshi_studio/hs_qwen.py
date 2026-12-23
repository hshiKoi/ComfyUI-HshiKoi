# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

import collections
import gc
import hashlib
import math
import threading
import weakref
from typing import Any, Dict, List, Optional, Tuple

import torch
import torch.nn.functional as F

from ..hshi_kernel.hs_meta import tag_conditioning

try:
    import node_helpers  # type: ignore
except ImportError:  # pragma: no cover - headless test fallback
    node_helpers = None  # type: ignore

try:
    import comfy.utils as comfy_utils  # type: ignore
except ImportError:  # pragma: no cover - headless test fallback
    comfy_utils = None  # type: ignore

try:
    import comfy.model_management as model_management  # type: ignore
except ImportError:  # pragma: no cover - headless test fallback
    model_management = None  # type: ignore


DEFAULT_QWEN_SYSTEM_PROMPT = (
    "Describe the key features of the input image (color, shape, size, texture, objects, background), "
    "then explain how the user's text instruction should alter or modify the image. "
    "Generate a new image that meets the user's requirements while maintaining consistency "
    "with the original input where appropriate."
)

_TEMPLATE_PREFIX = "<|im_start|>system\n"
_TEMPLATE_SUFFIX = "<|im_end|>\n<|im_start|>user\n{}<|im_end|>\n<|im_start|>assistant\n"


def _is_oom_error(exc: BaseException) -> bool:
    oom_cls = getattr(torch.cuda, "OutOfMemoryError", None)
    if oom_cls is not None and isinstance(exc, oom_cls):
        return True
    msg = str(exc).lower()
    return "out of memory" in msg or "cuda error: out of memory" in msg


def _release_cuda_cache() -> None:
    gc.collect()
    if model_management is not None and hasattr(model_management, "soft_empty_cache"):
        try:
            model_management.soft_empty_cache()
        except Exception:
            pass
    if torch.cuda.is_available():
        try:
            torch.cuda.empty_cache()
        except Exception:
            pass


def _intermediate_device() -> torch.device:
    if model_management is not None and hasattr(model_management, "intermediate_device"):
        try:
            return model_management.intermediate_device()
        except Exception:
            pass
    return torch.device("cpu")


def build_qwen_llama_template(system_prompt: str = "") -> str:
    """Wrap clean system instruction into Qwen-VL chat template, tolerating pasted wrappers."""
    raw = (system_prompt or "").strip()
    if not raw:
        content = DEFAULT_QWEN_SYSTEM_PROMPT
    else:
        if _TEMPLATE_PREFIX in raw:
            raw = raw.split(_TEMPLATE_PREFIX, 1)[1]
        if _TEMPLATE_SUFFIX in raw:
            raw = raw.split(_TEMPLATE_SUFFIX, 1)[0]
        raw = raw.replace("{}", "").strip()
        content = raw or DEFAULT_QWEN_SYSTEM_PROMPT
    return _TEMPLATE_PREFIX + content + _TEMPLATE_SUFFIX


def _to_rgb_bhwc(image: torch.Tensor) -> torch.Tensor:
    """Normalize [H,W,C] / [B,H,W,C] to [B,H,W,3], compositing RGBA alpha over white."""
    if image.ndim == 3:
        image = image.unsqueeze(0)
    channels = int(image.shape[-1])
    if channels == 1:
        return image.repeat(1, 1, 1, 3).contiguous()
    if channels > 3:
        rgb = image[:, :, :, :3]
        alpha = image[:, :, :, 3:4].clamp(0.0, 1.0)
        return (rgb * alpha + (1.0 - alpha)).contiguous()
    return image[:, :, :, :3].contiguous()


def _align_dim(value: float, step: int, minimum: int = 16) -> int:
    aligned = int(round(value / float(step))) * step
    return max(minimum, aligned)


def _upscale_bchw(
    samples: torch.Tensor,
    width: int,
    height: int,
    upscale_method: str,
    crop_method: str,
) -> torch.Tensor:
    orig_h, orig_w = int(samples.shape[2]), int(samples.shape[3])
    if orig_w == width and orig_h == height:
        return samples
    if comfy_utils is not None and hasattr(comfy_utils, "common_upscale"):
        return comfy_utils.common_upscale(samples, width, height, upscale_method, crop_method)

    # Headless PyTorch fallback
    work = samples
    if crop_method == "center":
        old_aspect = orig_w / float(orig_h)
        new_aspect = width / float(height)
        if old_aspect > new_aspect:
            crop_w = max(1, int(round(orig_h * new_aspect)))
            x0 = (orig_w - crop_w) // 2
            work = work[:, :, :, x0 : x0 + crop_w]
        elif old_aspect < new_aspect:
            crop_h = max(1, int(round(orig_w / new_aspect)))
            y0 = (orig_h - crop_h) // 2
            work = work[:, :, y0 : y0 + crop_h, :]

    mode = "area" if upscale_method == "area" else "bicubic"
    if mode == "area":
        return F.interpolate(work.float(), size=(height, width), mode="area").to(samples.dtype)
    return F.interpolate(
        work.float(),
        size=(height, width),
        mode="bicubic",
        align_corners=False,
        antialias=True,
    ).clamp(0.0, 1.0).to(samples.dtype)


_VAE_CACHE_LOCK = threading.Lock()
_VAE_CACHE_MAX = 6
_VAE_REF_CACHE: "collections.OrderedDict[Tuple[int, Tuple[int, ...], str, str], Tuple[Any, torch.Tensor, str]]" = (
    collections.OrderedDict()
)


def _tensor_content_digest(rgb: torch.Tensor) -> str:
    arr = rgb.detach().to(device="cpu", dtype=torch.float32).contiguous().numpy()
    return hashlib.blake2b(memoryview(arr).cast("B"), digest_size=16).hexdigest()


def _encode_image_safe(vae: Any, image_bhwc: torch.Tensor) -> torch.Tensor:
    rgb = image_bhwc[:, :, :, :3].contiguous()
    try:
        encoded = vae.encode(rgb)
    except Exception as exc:
        if _is_oom_error(exc) and hasattr(vae, "encode_tiled"):
            _release_cuda_cache()
            encoded = vae.encode_tiled(rgb)
        else:
            raise
    return encoded.contiguous() if torch.is_tensor(encoded) else encoded


def _encode_image_cached(vae: Any, image_bhwc: torch.Tensor) -> torch.Tensor:
    """Bit-exact reference VAE encode cache (CPU-offloaded bounded LRU, weakref-validated)."""
    rgb = image_bhwc[:, :, :, :3].contiguous()
    try:
        vae_ref = weakref.ref(vae)
    except TypeError:
        return _encode_image_safe(vae, rgb)

    cache_key = (
        id(vae),
        tuple(int(d) for d in rgb.shape),
        str(rgb.dtype),
        _tensor_content_digest(rgb),
    )
    with _VAE_CACHE_LOCK:
        entry = _VAE_REF_CACHE.get(cache_key)
        if entry is not None:
            ref_obj, cached_cpu, orig_dev = entry
            if ref_obj() is vae:
                _VAE_REF_CACHE.move_to_end(cache_key)
                if orig_dev != "cpu":
                    return cached_cpu.to(device=orig_dev).clone()
                return cached_cpu.clone()
            _VAE_REF_CACHE.pop(cache_key, None)

    encoded = _encode_image_safe(vae, rgb)
    if torch.is_tensor(encoded):
        with _VAE_CACHE_LOCK:
            _VAE_REF_CACHE[cache_key] = (
                vae_ref,
                encoded.detach().to(device="cpu").clone(),
                str(encoded.device),
            )
            _VAE_REF_CACHE.move_to_end(cache_key)
            while len(_VAE_REF_CACHE) > _VAE_CACHE_MAX:
                _VAE_REF_CACHE.popitem(last=False)
    return encoded


def _tokenize_qwen(
    clip: Any,
    text: str,
    images: Optional[List[torch.Tensor]] = None,
    llama_template: Optional[str] = None,
) -> Any:
    kwargs: Dict[str, Any] = {}
    if images is not None:
        kwargs["images"] = images
    if llama_template is not None:
        kwargs["llama_template"] = llama_template
    try:
        return clip.tokenize(text, **kwargs)
    except TypeError:
        kwargs.pop("llama_template", None)
        try:
            return clip.tokenize(text, **kwargs)
        except TypeError:
            return clip.tokenize(text)


def _encode_tokens(clip: Any, tokens: Any) -> Any:
    if hasattr(clip, "encode_from_tokens_scheduled"):
        return clip.encode_from_tokens_scheduled(tokens)
    cond, pooled = clip.encode_from_tokens(tokens, return_pooled=True)
    return [[cond, {"pooled_output": pooled}]]


def _conditioning_set_values(
    conditioning: Any,
    values: Dict[str, Any],
    append: bool = True,
) -> Any:
    if node_helpers is not None and hasattr(node_helpers, "conditioning_set_values"):
        return node_helpers.conditioning_set_values(conditioning, values, append=append)
    out = []
    for cond_tensor, meta in conditioning:
        meta_copy = meta.copy() if isinstance(meta, dict) else {}
        for key, val in values.items():
            if append and key in meta_copy and isinstance(meta_copy[key], list) and isinstance(val, list):
                meta_copy[key] = meta_copy[key] + val
            else:
                meta_copy[key] = val
        out.append([cond_tensor, meta_copy])
    return out


def _zero_conditioning(base_cond: Any) -> Any:
    zeroed = []
    for cond_tensor, meta in base_cond:
        meta_copy = meta.copy() if isinstance(meta, dict) else {}
        pooled_out = meta_copy.get("pooled_output")
        if pooled_out is not None and torch.is_tensor(pooled_out):
            meta_copy["pooled_output"] = torch.zeros_like(pooled_out)
        zeroed.append([torch.zeros_like(cond_tensor), meta_copy])
    return zeroed


class HshiQwenEdit:
    """Native multi-reference Qwen Image Edit encoder with clean resize, OOM-safe VAE encode, and auto zero-out negative."""

    CATEGORY = "HshiKoi"
    FUNCTION = "encode"
    RETURN_TYPES = ("CONDITIONING", "CONDITIONING", "LATENT", "IMAGE")
    RETURN_NAMES = ("positive", "negative", "latent", "ref_image")

    UPSCALE_METHODS = ["lanczos", "bicubic", "area"]
    CROP_METHODS = ["center", "disabled"]

    @classmethod
    def INPUT_TYPES(cls) -> Dict[str, Any]:
        return {
            "required": {
                "clip": ("CLIP",),
                "prompt": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": True,
                        "dynamicPrompts": True,
                        "placeholder": "Edit instruction referencing Picture 1 / 2 / 3",
                    },
                ),
            },
            "optional": {
                "vae": ("VAE",),
                "image1": ("IMAGE",),
                "image2": ("IMAGE",),
                "image3": ("IMAGE",),
                "negative": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": True,
                        "dynamicPrompts": True,
                        "placeholder": "Negative prompt (empty = auto zero-out)",
                    },
                ),
                "target_size": (
                    "INT",
                    {
                        "default": 1024,
                        "min": 0,
                        "max": 4096,
                        "step": 32,
                        "tooltip": "Target VAE reference side length (16px aligned). 0 keeps original size.",
                    },
                ),
                "vl_size": (
                    "INT",
                    {
                        "default": 384,
                        "min": 0,
                        "max": 2048,
                        "step": 8,
                        "tooltip": "Target Qwen-VL vision side length. 0 skips VL resize (passes VAE-sized image).",
                    },
                ),
                "upscale_method": (cls.UPSCALE_METHODS, {"default": "lanczos"}),
                "crop_method": (cls.CROP_METHODS, {"default": "center"}),
                "system_prompt": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": True,
                        "placeholder": "System instruction (empty = built-in Qwen Image Edit template)",
                    },
                ),
            },
        }

    def encode(
        self,
        clip: Any,
        prompt: str = "",
        vae: Optional[Any] = None,
        image1: Optional[torch.Tensor] = None,
        image2: Optional[torch.Tensor] = None,
        image3: Optional[torch.Tensor] = None,
        negative: str = "",
        target_size: int = 1024,
        vl_size: int = 384,
        upscale_method: str = "lanczos",
        crop_method: str = "center",
        system_prompt: str = "",
    ) -> Tuple[Any, Any, Dict[str, torch.Tensor], torch.Tensor]:
        with torch.no_grad():
            ref_latents: List[torch.Tensor] = []
            images_vl: List[torch.Tensor] = []
            first_ref_image: Optional[torch.Tensor] = None
            image_prompt_parts: List[str] = []

            llama_template = build_qwen_llama_template(system_prompt)
            valid_images = [img for img in (image1, image2, image3) if img is not None]

            for idx, raw_img in enumerate(valid_images, start=1):
                rgb_bhwc = _to_rgb_bhwc(raw_img)
                samples = rgb_bhwc.movedim(-1, 1)
                orig_h, orig_w = int(samples.shape[2]), int(samples.shape[3])
                current_total = max(1, orig_h * orig_w)

                if target_size > 0:
                    scale_vae = math.sqrt((float(target_size) * float(target_size)) / float(current_total))
                    vae_w = _align_dim(orig_w * scale_vae, 16, 16)
                    vae_h = _align_dim(orig_h * scale_vae, 16, 16)
                else:
                    vae_w = _align_dim(float(orig_w), 16, 16)
                    vae_h = _align_dim(float(orig_h), 16, 16)

                vae_bchw = _upscale_bchw(samples, vae_w, vae_h, upscale_method, crop_method)
                vae_bhwc = vae_bchw.movedim(1, -1).contiguous()
                if first_ref_image is None:
                    first_ref_image = vae_bhwc

                if vae is not None:
                    ref_latents.append(_encode_image_cached(vae, vae_bhwc))

                if vl_size > 0:
                    scale_vl = math.sqrt((float(vl_size) * float(vl_size)) / float(current_total))
                    vl_w = max(16, int(round(orig_w * scale_vl)))
                    vl_h = max(16, int(round(orig_h * scale_vl)))
                    vl_bhwc = _upscale_bchw(samples, vl_w, vl_h, upscale_method, crop_method).movedim(1, -1).contiguous()
                else:
                    vl_bhwc = vae_bhwc

                images_vl.append(vl_bhwc)
                image_prompt_parts.append(
                    "Picture {}: <|vision_start|><|image_pad|><|vision_end|>".format(idx)
                )

            pos_text = "".join(image_prompt_parts) + (prompt or "")
            pos_tokens = _tokenize_qwen(
                clip,
                pos_text,
                images=images_vl,
                llama_template=llama_template,
            )
            base_cond = _encode_tokens(clip, pos_tokens)

            if ref_latents:
                positive = _conditioning_set_values(base_cond, {"reference_latents": ref_latents}, append=True)
            else:
                positive = base_cond

            neg_text = (negative or "").strip()
            if neg_text:
                neg_tokens = _tokenize_qwen(clip, neg_text, images=[], llama_template=None)
                neg_cond = _encode_tokens(clip, neg_tokens)
            else:
                neg_cond = _zero_conditioning(base_cond)

            if prompt and prompt.strip():
                tag_conditioning(positive, prompt.strip())
            if neg_text:
                tag_conditioning(neg_cond, neg_text)

            if ref_latents:
                latent_samples = ref_latents[0]
            else:
                fb_side = _align_dim(float(target_size if target_size > 0 else 1024), 16, 16)
                latent_samples = torch.zeros(
                    (1, 16, fb_side // 8, fb_side // 8),
                    dtype=torch.float32,
                    device=_intermediate_device(),
                )

            out_ref = (
                first_ref_image
                if first_ref_image is not None
                else torch.zeros((1, 64, 64, 3), dtype=torch.float32)
            )

            return (positive, neg_cond, {"samples": latent_samples}, out_ref)
