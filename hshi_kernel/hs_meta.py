# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

import collections
import hashlib
import json
import os
import re
import struct
import threading
import weakref
from pathlib import Path
from typing import Any, Deque, Dict, Iterable, List, Optional, Set, Tuple

from .hs_civitai import prewarm_autov2_hash_async, resolve_autov2_hash

try:
    import torch  # type: ignore
except ImportError:  # pragma: no cover
    torch = None  # type: ignore

try:
    import folder_paths  # type: ignore
except ImportError:  # pragma: no cover
    folder_paths = None  # type: ignore


_LOCK = threading.RLock()
_TLS = threading.local()
_HOOKS_INSTALLED = False

# Bounded non-strong-reference ring: (id(sd), len(sd), first_key, last_key) -> abs_path
_SD_PATH_RING: Deque[Tuple[Tuple[int, int, str, str], str]] = collections.deque(maxlen=64)

# Identity-keyed weakref store: id(tensor) -> (weakref.ref(tensor), expanded_text)
# Avoids WeakKeyDictionary because torch.Tensor.__eq__ raises RuntimeError on bool().
_COND_TEXT_BY_ID: Dict[int, Tuple[Any, str]] = {}
_COND_TEXT_FALLBACK: Deque[Tuple[int, str]] = collections.deque(maxlen=64)
_NOISE_SEED_BY_ID: Dict[int, Tuple[Any, int]] = {}

# Bounded LRU stores for prompt_id multi-pass events & cached subgraph lineage
_MAX_PROMPTS = 32
_PROMPT_EVENTS: "collections.OrderedDict[str, List[Dict[str, Any]]]" = collections.OrderedDict()
_SUBGRAPH_CACHE: "collections.OrderedDict[str, Dict[str, Any]]" = collections.OrderedDict()

_ALIAS_CLEAN_RE = re.compile(r"[:<>,\r\n]+")
_EXISTING_LORA_TAG_RE = re.compile(r"<lora:([^:>]+):[^>]+>", re.IGNORECASE)

_SAMPLER_A1111_MAP: Dict[str, str] = {
    "euler": "Euler",
    "euler_cfg_pp": "Euler CFG++",
    "euler_ancestral": "Euler a",
    "euler_ancestral_cfg_pp": "Euler a CFG++",
    "heun": "Heun",
    "heunpp2": "HeunPP2",
    "dpm_2": "DPM2",
    "dpm_2_ancestral": "DPM2 a",
    "lms": "LMS",
    "dpm_fast": "DPM fast",
    "dpm_adaptive": "DPM adaptive",
    "dpmpp_2s_ancestral": "DPM++ 2S a",
    "dpmpp_2s_ancestral_cfg_pp": "DPM++ 2S a CFG++",
    "dpmpp_sde": "DPM++ SDE",
    "dpmpp_sde_gpu": "DPM++ SDE",
    "dpmpp_2m": "DPM++ 2M",
    "dpmpp_2m_cfg_pp": "DPM++ 2M CFG++",
    "dpmpp_2m_sde": "DPM++ 2M SDE",
    "dpmpp_2m_sde_gpu": "DPM++ 2M SDE",
    "dpmpp_3m_sde": "DPM++ 3M SDE",
    "dpmpp_3m_sde_gpu": "DPM++ 3M SDE",
    "ddpm": "DDPM",
    "lcm": "LCM",
    "ipndm": "IPNDM",
    "ipndm_v": "IPNDM_V",
    "deis": "DEIS",
    "res_multistep": "RES Multistep",
    "res_multistep_cfg_pp": "RES Multistep CFG++",
    "gradient_estimation": "Gradient Estimation",
    "er_sde": "ER SDE",
    "ddim": "DDIM",
    "uni_pc": "UniPC",
    "uni_pc_bh2": "UniPC bh2",
}

_SCHEDULER_A1111_MAP: Dict[str, str] = {
    "normal": "Normal",
    "karras": "Karras",
    "exponential": "Exponential",
    "sgm_uniform": "SGM Uniform",
    "simple": "Simple",
    "ddim_uniform": "DDIM Uniform",
    "beta": "Beta",
    "linear_quadratic": "Linear Quadratic",
    "kl_optimal": "KL Optimal",
}

_JPEG_APP1_SAFE_LIMIT = 64000


# =============================================================================
# 1. Helper Utilities (Fingerprints, Path Resolution, Formatting)
# =============================================================================

def _sd_fingerprint(sd: Any) -> Optional[Tuple[int, int, str, str]]:
    if not isinstance(sd, dict) or not sd:
        return None
    try:
        first_k = str(next(iter(sd)))
        last_k = str(next(reversed(sd)))
        return (id(sd), len(sd), first_k, last_k)
    except Exception:
        return None


def _remember_sd_path(sd: Any, path_str: str) -> None:
    if not path_str:
        return
    fp = _sd_fingerprint(sd)
    if fp is None:
        return
    with _LOCK:
        _SD_PATH_RING.append((fp, str(path_str)))


def _lookup_sd_path(sd: Any) -> str:
    fp = _sd_fingerprint(sd)
    if fp is None:
        return ""
    with _LOCK:
        for stored_fp, path_str in reversed(_SD_PATH_RING):
            if stored_fp == fp:
                return path_str
    return ""


def sanitize_alias(name_or_path: str) -> str:
    raw = (name_or_path or "").replace("\\", "/").strip()
    if not raw:
        return ""
    base = os.path.basename(raw)
    stem, ext = os.path.splitext(base)
    if ext.lower() in (".safetensors", ".ckpt", ".pt", ".pth", ".bin", ".gguf", ".sft"):
        base = stem
    cleaned = _ALIAS_CLEAN_RE.sub("_", base)
    cleaned = " ".join(cleaned.split()).strip(" _")
    return cleaned


def _format_num(val: Any) -> str:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return str(val)
    if abs(f - round(f)) < 1e-6:
        return str(int(round(f)))
    return f"{f:.4f}".rstrip("0").rstrip(".")


def _resolve_in_category(full: Optional[str], cat: str) -> Optional[Path]:
    if not full or folder_paths is None:
        return None
    try:
        resolved = Path(full).resolve(strict=True)
        if not resolved.is_file():
            return None
        roots = folder_paths.get_folder_paths(cat) or []
    except Exception:
        return None
    for root_str in roots:
        try:
            root = Path(root_str).resolve()
            if resolved.is_relative_to(root):
                return resolved
        except Exception:
            continue
    return None


def _resolve_folder_file(name: str, categories: Tuple[str, ...]) -> Optional[Path]:
    if not name or not isinstance(name, str) or folder_paths is None:
        return None
    for cat in categories:
        try:
            full = folder_paths.get_full_path(cat, name)
            verified = _resolve_in_category(full, cat)
            if verified is not None:
                return verified
        except Exception:
            continue
    # Fallback normalized slash match restricted to registered folder_paths entries
    norm = name.replace("\\", "/").lower()
    base = os.path.basename(norm)
    for cat in categories:
        try:
            items = folder_paths.get_filename_list(cat)
        except Exception:
            continue
        for item in items:
            item_norm = str(item).replace("\\", "/").lower()
            if item_norm == norm or os.path.basename(item_norm) == base:
                try:
                    full = folder_paths.get_full_path(cat, item)
                    verified = _resolve_in_category(full, cat)
                    if verified is not None:
                        return verified
                except Exception:
                    continue
    return None


def _get_active_prompt_id() -> str:
    try:
        import server  # type: ignore
        inst = getattr(server, "PromptServer", None)
        inst = getattr(inst, "instance", None) if inst is not None else None
        if inst is not None:
            pid = getattr(inst, "last_prompt_id", None)
            if pid:
                return str(pid)
            pq = getattr(inst, "prompt_queue", None)
            running = getattr(pq, "currently_running", None) if pq is not None else None
            if isinstance(running, dict) and running:
                first_val = next(iter(running.values()))
                if isinstance(first_val, (tuple, list)) and len(first_val) >= 2 and first_val[1]:
                    return str(first_val[1])
    except Exception:
        pass
    return "_default"


# =============================================================================
# 2. First-Hand Lineage Tagging API (used by Hooks + hs_lora + hs_prompt)
# =============================================================================

def tag_conditioning(cond: Any, text: str) -> None:
    """Attach expanded prompt text to conditioning tensors via weak references."""
    clean = (text or "").strip()
    if not clean or not isinstance(cond, (list, tuple)):
        return
    with _LOCK:
        for item in cond:
            if not isinstance(item, (list, tuple)) or not item:
                continue
            tensor = item[0]
            if tensor is None:
                continue
            # Do not tag all-zero tensors (e.g. ConditioningZeroOut)
            if torch is not None and torch.is_tensor(tensor):
                try:
                    if tensor.numel() > 0 and float(tensor.abs().max().item()) < 1e-7:
                        continue
                except Exception:
                    pass
            tid = id(tensor)
            try:
                def _cleanup(dead_ref: Any, _tid: int = tid) -> None:
                    try:
                        with _LOCK:
                            cur = _COND_TEXT_BY_ID.get(_tid)
                            if cur is not None and cur[0] is dead_ref:
                                _COND_TEXT_BY_ID.pop(_tid, None)
                    except Exception:
                        pass

                _COND_TEXT_BY_ID[tid] = (weakref.ref(tensor, _cleanup), clean)
            except TypeError:
                _COND_TEXT_FALLBACK.append((tid, clean))


def read_conditioning_text(cond: Any) -> str:
    """Read expanded prompt text attached to conditioning tensors."""
    if not isinstance(cond, (list, tuple)):
        return ""
    texts: List[str] = []
    seen: Set[str] = set()
    with _LOCK:
        for item in cond:
            if not isinstance(item, (list, tuple)) or not item:
                continue
            tensor = item[0]
            if tensor is None:
                continue
            # All-zero conditioning means deliberately zeroed out (empty negative)
            if torch is not None and torch.is_tensor(tensor):
                try:
                    if tensor.numel() > 0 and float(tensor.abs().max().item()) < 1e-7:
                        continue
                except Exception:
                    pass
            txt = None
            tid = id(tensor)
            entry = _COND_TEXT_BY_ID.get(tid)
            if entry is not None:
                ref_obj, val = entry
                if ref_obj() is tensor:
                    txt = val
            if txt is None:
                for sid, val in reversed(_COND_TEXT_FALLBACK):
                    if sid == tid:
                        txt = val
                        break
            if txt and txt not in seen:
                seen.add(txt)
                texts.append(txt)
    return "\n".join(texts)


def _extract_guidance_from_cond(cond: Any) -> Optional[float]:
    if not isinstance(cond, (list, tuple)):
        return None
    for item in cond:
        if isinstance(item, (list, tuple)) and len(item) >= 2 and isinstance(item[1], dict):
            g = item[1].get("guidance")
            if g is not None:
                try:
                    return float(g)
                except (TypeError, ValueError):
                    pass
    return None


def _ensure_model_lineage(model: Any) -> Optional[Dict[str, Any]]:
    if model is None:
        return None
    lineage = getattr(model, "_hshi_lineage", None)
    if isinstance(lineage, dict):
        return lineage
    lineage = {"model_path": "", "model_name": "", "loras": []}
    try:
        setattr(model, "_hshi_lineage", lineage)
    except Exception:
        return None
    return lineage


def set_model_origin(model: Any, path_str: str) -> None:
    if model is None or not path_str:
        return
    lineage = _ensure_model_lineage(model)
    if lineage is None:
        return
    lineage["model_path"] = str(path_str)
    lineage["model_name"] = sanitize_alias(str(path_str))
    try:
        prewarm_autov2_hash_async(str(path_str))
    except Exception:
        pass


def record_lora_on_model(
    model: Any,
    path_str: str,
    strength_model: float,
    strength_clip: float = 0.0,
) -> None:
    if model is None or not path_str:
        return
    if abs(strength_model) < 1e-6 and abs(strength_clip) < 1e-6:
        return
    lineage = _ensure_model_lineage(model)
    if lineage is None:
        return
    entry = {
        "path": str(path_str),
        "name": sanitize_alias(str(path_str)),
        "strength_model": float(strength_model),
        "strength_clip": float(strength_clip),
    }
    loras: List[Dict[str, Any]] = lineage.setdefault("loras", [])
    # Avoid duplicate recording if both hook and hs_lora record the same application
    if loras:
        last = loras[-1]
        if (
            os.path.normcase(last.get("path", "")) == os.path.normcase(entry["path"])
            and abs(last.get("strength_model", 0.0) - entry["strength_model"]) < 1e-5
            and abs(last.get("strength_clip", 0.0) - entry["strength_clip"]) < 1e-5
        ):
            return
    loras.append(entry)
    try:
        prewarm_autov2_hash_async(entry["path"])
    except Exception:
        pass


def set_explicit_lora_hint(path_str: Optional[str]) -> None:
    _TLS.explicit_lora_path = path_str


def _clone_lineage_dict(src: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(src, dict):
        return None
    return {
        "model_path": str(src.get("model_path", "")),
        "model_name": str(src.get("model_name", "")),
        "loras": [dict(x) for x in src.get("loras", []) if isinstance(x, dict)],
    }


def _remember_noise_seed(noise: Any, seed_val: int) -> None:
    if noise is None:
        return
    with _LOCK:
        _TLS.last_noise_seed = int(seed_val)
        tid = id(noise)
        try:
            def _cleanup(dead_ref: Any, _tid: int = tid) -> None:
                try:
                    with _LOCK:
                        cur = _NOISE_SEED_BY_ID.get(_tid)
                        if cur is not None and cur[0] is dead_ref:
                            _NOISE_SEED_BY_ID.pop(_tid, None)
                except Exception:
                    pass

            _NOISE_SEED_BY_ID[tid] = (weakref.ref(noise, _cleanup), int(seed_val))
        except TypeError:
            pass


def _lookup_noise_seed(noise: Any) -> Optional[int]:
    with _LOCK:
        if noise is not None:
            entry = _NOISE_SEED_BY_ID.get(id(noise))
            if entry is not None and entry[0]() is noise:
                return entry[1]
        fallback = getattr(_TLS, "last_noise_seed", None)
        if isinstance(fallback, int) and fallback >= 0:
            return fallback
    return None


def _record_sampling_event(event: Dict[str, Any]) -> None:
    pid = _get_active_prompt_id()
    with _LOCK:
        if pid in _PROMPT_EVENTS:
            _PROMPT_EVENTS.move_to_end(pid)
            _PROMPT_EVENTS[pid].append(event)
        else:
            _PROMPT_EVENTS[pid] = [event]
            while len(_PROMPT_EVENTS) > _MAX_PROMPTS:
                _PROMPT_EVENTS.popitem(last=False)


# =============================================================================
# 3. Layer 1: Idempotent, Safe Runtime Lineage Hooks
# =============================================================================

def install_meta_hooks() -> bool:
    """Install idempotent, fail-safe ComfyUI lineage hooks."""
    global _HOOKS_INSTALLED
    with _LOCK:
        if _HOOKS_INSTALLED:
            return True
        _HOOKS_INSTALLED = True

    try:
        import comfy.utils  # type: ignore
        import comfy.sd  # type: ignore
        import comfy.model_patcher  # type: ignore
        import comfy.sample  # type: ignore
    except ImportError:
        return False

    # 3.1 comfy.utils.load_torch_file
    if not getattr(comfy.utils.load_torch_file, "_hshi_wrapped", False):
        orig_load_torch = comfy.utils.load_torch_file

        def wrapped_load_torch_file(ckpt: Any, *args: Any, **kwargs: Any) -> Any:
            sd = orig_load_torch(ckpt, *args, **kwargs)
            try:
                if isinstance(ckpt, (str, os.PathLike)):
                    _remember_sd_path(sd, os.fspath(ckpt))
            except Exception:
                pass
            return sd

        wrapped_load_torch_file._hshi_wrapped = True  # type: ignore[attr-defined]
        comfy.utils.load_torch_file = wrapped_load_torch_file

    # 3.2 comfy.model_patcher.ModelPatcher.clone
    mp_cls = getattr(comfy.model_patcher, "ModelPatcher", None)
    if mp_cls is not None and not getattr(mp_cls.clone, "_hshi_wrapped", False):
        orig_clone = mp_cls.clone

        def wrapped_clone(self: Any, *args: Any, **kwargs: Any) -> Any:
            cloned = orig_clone(self, *args, **kwargs)
            try:
                src_lin = getattr(self, "_hshi_lineage", None)
                copied = _clone_lineage_dict(src_lin)
                if copied is not None:
                    setattr(cloned, "_hshi_lineage", copied)
            except Exception:
                pass
            return cloned

        wrapped_clone._hshi_wrapped = True  # type: ignore[attr-defined]
        mp_cls.clone = wrapped_clone

    # 3.3 comfy.sd.load_checkpoint_guess_config
    if hasattr(comfy.sd, "load_checkpoint_guess_config") and not getattr(
        comfy.sd.load_checkpoint_guess_config, "_hshi_wrapped", False
    ):
        orig_load_ckpt = comfy.sd.load_checkpoint_guess_config

        def wrapped_load_ckpt(ckpt_path: Any, *args: Any, **kwargs: Any) -> Any:
            res = orig_load_ckpt(ckpt_path, *args, **kwargs)
            try:
                if isinstance(ckpt_path, (str, os.PathLike)) and isinstance(res, tuple) and res:
                    set_model_origin(res[0], os.fspath(ckpt_path))
            except Exception:
                pass
            return res

        wrapped_load_ckpt._hshi_wrapped = True  # type: ignore[attr-defined]
        comfy.sd.load_checkpoint_guess_config = wrapped_load_ckpt

    # 3.4 comfy.sd.load_diffusion_model
    if hasattr(comfy.sd, "load_diffusion_model") and not getattr(
        comfy.sd.load_diffusion_model, "_hshi_wrapped", False
    ):
        orig_load_diff = comfy.sd.load_diffusion_model

        def wrapped_load_diff(unet_path: Any, *args: Any, **kwargs: Any) -> Any:
            model = orig_load_diff(unet_path, *args, **kwargs)
            try:
                if isinstance(unet_path, (str, os.PathLike)):
                    set_model_origin(model, os.fspath(unet_path))
            except Exception:
                pass
            return model

        wrapped_load_diff._hshi_wrapped = True  # type: ignore[attr-defined]
        comfy.sd.load_diffusion_model = wrapped_load_diff

    # 3.5 comfy.sd.load_lora_for_models
    if hasattr(comfy.sd, "load_lora_for_models") and not getattr(
        comfy.sd.load_lora_for_models, "_hshi_wrapped", False
    ):
        orig_load_lora = comfy.sd.load_lora_for_models

        def wrapped_load_lora(
            model: Any,
            clip: Any,
            lora: Any,
            strength_model: float,
            strength_clip: float,
            *args: Any,
            **kwargs: Any,
        ) -> Any:
            out_model, out_clip = orig_load_lora(
                model, clip, lora, strength_model, strength_clip, *args, **kwargs
            )
            try:
                lpath = getattr(_TLS, "explicit_lora_path", None) or _lookup_sd_path(lora)
                if lpath:
                    record_lora_on_model(out_model, lpath, float(strength_model), float(strength_clip))
            except Exception:
                pass
            return out_model, out_clip

        wrapped_load_lora._hshi_wrapped = True  # type: ignore[attr-defined]
        comfy.sd.load_lora_for_models = wrapped_load_lora

    # 3.6 comfy.sd.CLIP.tokenize & encode_from_tokens*
    clip_cls = getattr(comfy.sd, "CLIP", None)
    if clip_cls is not None and not getattr(clip_cls.tokenize, "_hshi_wrapped", False):
        orig_tokenize = clip_cls.tokenize

        def wrapped_tokenize(self: Any, text: Any, *args: Any, **kwargs: Any) -> Any:
            try:
                if isinstance(text, str) and text.strip():
                    buf = getattr(_TLS, "recent_prompt_texts", None)
                    if not isinstance(buf, list):
                        buf = []
                        _TLS.recent_prompt_texts = buf
                    buf.append(text.strip())
                    if len(buf) > 4:
                        del buf[:-4]
            except Exception:
                pass
            return orig_tokenize(self, text, *args, **kwargs)

        wrapped_tokenize._hshi_wrapped = True  # type: ignore[attr-defined]
        clip_cls.tokenize = wrapped_tokenize

        def _consume_tls_prompt() -> str:
            buf = getattr(_TLS, "recent_prompt_texts", None)
            if not isinstance(buf, list) or not buf:
                return ""
            # Prefer longest recent non-empty prompt (handles FLUX clip_l + t5xxl pairs)
            chosen = max(buf, key=len)
            buf.clear()
            return chosen

        if hasattr(clip_cls, "encode_from_tokens_scheduled") and not getattr(
            clip_cls.encode_from_tokens_scheduled, "_hshi_wrapped", False
        ):
            orig_enc_sched = clip_cls.encode_from_tokens_scheduled

            def wrapped_enc_sched(self: Any, tokens: Any, *args: Any, **kwargs: Any) -> Any:
                txt = _consume_tls_prompt()
                res = orig_enc_sched(self, tokens, *args, **kwargs)
                try:
                    if txt:
                        tag_conditioning(res, txt)
                except Exception:
                    pass
                return res

            wrapped_enc_sched._hshi_wrapped = True  # type: ignore[attr-defined]
            clip_cls.encode_from_tokens_scheduled = wrapped_enc_sched

        if hasattr(clip_cls, "encode_from_tokens") and not getattr(
            clip_cls.encode_from_tokens, "_hshi_wrapped", False
        ):
            orig_enc = clip_cls.encode_from_tokens

            def wrapped_enc(self: Any, tokens: Any, *args: Any, **kwargs: Any) -> Any:
                txt = _consume_tls_prompt()
                res = orig_enc(self, tokens, *args, **kwargs)
                try:
                    if txt:
                        if isinstance(res, tuple) and res and torch is not None and torch.is_tensor(res[0]):
                            tag_conditioning([[res[0], {}]], txt)
                        elif torch is not None and torch.is_tensor(res):
                            tag_conditioning([[res, {}]], txt)
                except Exception:
                    pass
                return res

            wrapped_enc._hshi_wrapped = True  # type: ignore[attr-defined]
            clip_cls.encode_from_tokens = wrapped_enc

    # 3.65 comfy.sample.prepare_noise (captures runtime seed across all samplers)
    if hasattr(comfy.sample, "prepare_noise") and not getattr(
        comfy.sample.prepare_noise, "_hshi_wrapped", False
    ):
        orig_prepare_noise = comfy.sample.prepare_noise

        def wrapped_prepare_noise(latent_image: Any, seed: Any, *args: Any, **kwargs: Any) -> Any:
            noise = orig_prepare_noise(latent_image, seed, *args, **kwargs)
            try:
                if seed is not None:
                    _remember_noise_seed(noise, int(seed))
            except Exception:
                pass
            return noise

        wrapped_prepare_noise._hshi_wrapped = True  # type: ignore[attr-defined]
        comfy.sample.prepare_noise = wrapped_prepare_noise

    # 3.7 comfy.sample.sample & comfy.sample.sample_custom
    if hasattr(comfy.sample, "sample") and not getattr(comfy.sample.sample, "_hshi_wrapped", False):
        orig_sample = comfy.sample.sample

        def wrapped_sample(
            model: Any,
            noise: Any,
            steps: Any,
            cfg: Any,
            sampler_name: Any,
            scheduler: Any,
            positive: Any,
            negative: Any,
            latent_image: Any,
            denoise: float = 1.0,
            *args: Any,
            **kwargs: Any,
        ) -> Any:
            try:
                lin = _clone_lineage_dict(getattr(model, "_hshi_lineage", None)) or {
                    "model_path": "",
                    "model_name": "",
                    "loras": [],
                }
                seed_val = kwargs.get("seed", args[8] if len(args) > 8 else None)
                if seed_val is None:
                    seed_val = _lookup_noise_seed(noise)
                eff_denoise = float(denoise) if denoise is not None else 1.0
                s_step = kwargs.get("start_step")
                l_step = kwargs.get("last_step")
                if eff_denoise >= 0.999 and steps and isinstance(s_step, int) and s_step > 0:
                    end_s = int(l_step) if isinstance(l_step, int) and l_step > s_step else int(steps)
                    eff_denoise = max(0.01, min(1.0, (end_s - s_step) / float(steps)))
                event = {
                    "kind": "sample",
                    "model_path": lin["model_path"],
                    "model_name": lin["model_name"],
                    "loras": lin["loras"],
                    "positive": read_conditioning_text(positive),
                    "negative": read_conditioning_text(negative),
                    "steps": int(steps) if steps is not None else None,
                    "cfg": float(cfg) if cfg is not None else None,
                    "distilled_cfg": _extract_guidance_from_cond(positive),
                    "sampler": str(sampler_name) if sampler_name else "",
                    "scheduler": str(scheduler) if scheduler else "",
                    "denoise": eff_denoise,
                    "seed": int(seed_val) if seed_val is not None else None,
                }
                _record_sampling_event(event)
            except Exception:
                pass
            return orig_sample(
                model, noise, steps, cfg, sampler_name, scheduler, positive, negative, latent_image, denoise, *args, **kwargs
            )

        wrapped_sample._hshi_wrapped = True  # type: ignore[attr-defined]
        comfy.sample.sample = wrapped_sample

    if hasattr(comfy.sample, "sample_custom") and not getattr(
        comfy.sample.sample_custom, "_hshi_wrapped", False
    ):
        orig_sample_custom = comfy.sample.sample_custom

        def wrapped_sample_custom(
            model: Any,
            noise: Any,
            cfg: Any,
            sampler: Any,
            sigmas: Any,
            positive: Any,
            negative: Any,
            latent_image: Any,
            *args: Any,
            **kwargs: Any,
        ) -> Any:
            try:
                lin = _clone_lineage_dict(getattr(model, "_hshi_lineage", None)) or {
                    "model_path": "",
                    "model_name": "",
                    "loras": [],
                }
                steps_val = None
                if sigmas is not None and hasattr(sigmas, "__len__"):
                    steps_val = max(0, int(len(sigmas)) - 1)
                seed_val = kwargs.get("seed")
                if seed_val is None:
                    seed_val = getattr(noise, "seed", None)
                if seed_val is None:
                    seed_val = _lookup_noise_seed(noise)
                sampler_str = ""
                if sampler is not None:
                    for attr in ("sampler_name", "name"):
                        val = getattr(sampler, attr, None)
                        if isinstance(val, str) and val:
                            sampler_str = val
                            break
                event = {
                    "kind": "sample_custom",
                    "model_path": lin["model_path"],
                    "model_name": lin["model_name"],
                    "loras": lin["loras"],
                    "positive": read_conditioning_text(positive),
                    "negative": read_conditioning_text(negative),
                    "steps": steps_val,
                    "cfg": float(cfg) if cfg is not None else None,
                    "distilled_cfg": _extract_guidance_from_cond(positive),
                    "sampler": sampler_str,
                    "scheduler": "",
                    "denoise": 1.0,
                    "seed": int(seed_val) if seed_val is not None else None,
                }
                _record_sampling_event(event)
            except Exception:
                pass
            return orig_sample_custom(
                model, noise, cfg, sampler, sigmas, positive, negative, latent_image, *args, **kwargs
            )

        wrapped_sample_custom._hshi_wrapped = True  # type: ignore[attr-defined]
        comfy.sample.sample_custom = wrapped_sample_custom

    return True


# =============================================================================
# 4. Layer 2: Active Upstream Static BFS Fallback & Subgraph Fingerprinting
# =============================================================================

def _collect_active_upstream(
    prompt_graph: Any,
    save_unique_id: Optional[str],
) -> List[Tuple[int, str, Dict[str, Any]]]:
    """BFS backwards from save_unique_id; returns list of (depth, node_id, node_dict)."""
    if not isinstance(prompt_graph, dict) or not prompt_graph:
        return []

    start_id = str(save_unique_id) if save_unique_id is not None else ""
    if not start_id or start_id not in prompt_graph:
        return [(1, str(nid), node) for nid, node in prompt_graph.items() if isinstance(node, dict)]

    visited: Set[str] = {start_id}
    queue: Deque[Tuple[int, str]] = collections.deque([(0, start_id)])
    ordered: List[Tuple[int, str, Dict[str, Any]]] = []

    while queue:
        depth, nid = queue.popleft()
        node = prompt_graph.get(nid)
        if not isinstance(node, dict):
            continue
        if depth > 0:
            ordered.append((depth, nid, node))
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            continue
        for val in inputs.values():
            if isinstance(val, list) and len(val) >= 2 and isinstance(val[0], (str, int)):
                src_id = str(val[0])
                if src_id not in visited and src_id in prompt_graph:
                    visited.add(src_id)
                    queue.append((depth + 1, src_id))

    return ordered


def _upstream_signature(active_nodes: List[Tuple[int, str, Dict[str, Any]]]) -> str:
    if not active_nodes:
        return ""
    payload = [
        (nid, node.get("class_type", ""), node.get("inputs", {}))
        for _, nid, node in sorted(active_nodes, key=lambda x: x[1])
    ]
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()


def _is_link(val: Any) -> bool:
    return isinstance(val, list) and len(val) == 2 and isinstance(val[0], (str, int))


def _scan_active_upstream(active_nodes: List[Tuple[int, str, Dict[str, Any]]]) -> Dict[str, Any]:
    """Static BFS extractor for GGUF, rgthree Power Lora Loader, SamplerCustomAdvanced, etc."""
    info: Dict[str, Any] = {
        "model_path": "",
        "model_name": "",
        "loras": [],
        "positive": "",
        "negative": "",
        "steps": None,
        "cfg": None,
        "distilled_cfg": None,
        "sampler": "",
        "scheduler": "",
        "denoise": None,
        "seed": None,
    }
    if not active_nodes:
        return info

    # Process farthest-to-nearest (source -> sink) for LoRAs/models, and nearest/first for samplers
    samplers_found: List[Tuple[int, Dict[str, Any]]] = []
    loras_seen: Set[str] = set()

    for depth, _nid, node in sorted(active_nodes, key=lambda x: -x[0]):
        ctype = str(node.get("class_type", ""))
        ctype_l = ctype.lower()
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            continue

        # 1) Base model detection (checkpoints, UNET, GGUF, NF4)
        if not info["model_name"]:
            for k in ("ckpt_name", "unet_name", "model_name", "checkpoint", "diffusion_model"):
                val = inputs.get(k)
                if isinstance(val, str) and val.strip() and not _is_link(val):
                    if "lora" in k or "vae" in ctype_l or "clip" in ctype_l:
                        continue
                    resolved = _resolve_folder_file(val.strip(), ("checkpoints", "diffusion_models", "unet"))
                    info["model_name"] = sanitize_alias(val.strip())
                    if resolved is not None:
                        info["model_path"] = str(resolved)
                    break

        # 2) LoRA detection: HshiLoRALoader
        if ctype == "HshiLoRALoader":
            raw_cfg = inputs.get("lora_config")
            if isinstance(raw_cfg, str):
                try:
                    parsed_cfg = json.loads(raw_cfg)
                    arr = parsed_cfg.get("items") if isinstance(parsed_cfg, dict) else parsed_cfg
                    if isinstance(arr, list):
                        for item in arr:
                            if not isinstance(item, dict) or not item.get("on", True):
                                continue
                            lname = str(item.get("name", "")).strip()
                            if not lname:
                                continue
                            sm = float(item.get("strength_model", item.get("strength", 1.0)))
                            sc = float(item.get("strength_clip", sm))
                            if abs(sm) < 1e-6 and abs(sc) < 1e-6:
                                continue
                            lpath = _resolve_folder_file(lname, ("loras",))
                            dedup_key = f"{sanitize_alias(lname).lower()}:{sm:.4f}"
                            if dedup_key not in loras_seen:
                                loras_seen.add(dedup_key)
                                info["loras"].append({
                                    "path": str(lpath) if lpath else "",
                                    "name": sanitize_alias(lname),
                                    "strength_model": sm,
                                    "strength_clip": sc,
                                })
                except Exception:
                    pass

        # 3) LoRA detection: rgthree Power Lora Loader & dict-style multi-LoRA nodes
        for k, v in inputs.items():
            if isinstance(v, dict) and ("lora" in v or "lora_name" in v):
                if not v.get("on", True):
                    continue
                lname = str(v.get("lora") or v.get("lora_name") or "").strip()
                if not lname or lname.lower() == "none":
                    continue
                try:
                    sm = float(v.get("strength", v.get("strength_model", 1.0)))
                    sc = float(v.get("strengthTwo", v.get("strength_clip", sm)) or sm)
                except (TypeError, ValueError):
                    sm, sc = 1.0, 1.0
                if abs(sm) < 1e-6 and abs(sc) < 1e-6:
                    continue
                lpath = _resolve_folder_file(lname, ("loras",))
                dedup_key = f"{sanitize_alias(lname).lower()}:{sm:.4f}"
                if dedup_key not in loras_seen:
                    loras_seen.add(dedup_key)
                    info["loras"].append({
                        "path": str(lpath) if lpath else "",
                        "name": sanitize_alias(lname),
                        "strength_model": sm,
                        "strength_clip": sc,
                    })

        # 4) LoRA detection: Standard & stack LoRA loaders
        if "lora" in ctype_l and ctype != "HshiLoRALoader":
            lname = inputs.get("lora_name")
            if isinstance(lname, str) and lname.strip() and lname.strip().lower() != "none":
                try:
                    sm = float(inputs.get("strength_model", inputs.get("lora_wt", 1.0)))
                    sc = float(inputs.get("strength_clip", sm))
                except (TypeError, ValueError):
                    sm, sc = 1.0, 1.0
                if abs(sm) >= 1e-6 or abs(sc) >= 1e-6:
                    lpath = _resolve_folder_file(lname.strip(), ("loras",))
                    dedup_key = f"{sanitize_alias(lname).lower()}:{sm:.4f}"
                    if dedup_key not in loras_seen:
                        loras_seen.add(dedup_key)
                        info["loras"].append({
                            "path": str(lpath) if lpath else "",
                            "name": sanitize_alias(lname),
                            "strength_model": sm,
                            "strength_clip": sc,
                        })
            # Numbered stacks: lora_name_1 .. lora_name_10
            for idx in range(1, 16):
                ln = inputs.get(f"lora_name_{idx}")
                if not isinstance(ln, str) or not ln.strip() or ln.strip().lower() == "none":
                    continue
                sw = inputs.get(f"switch_{idx}", "On")
                if str(sw).lower() in ("off", "false", "0"):
                    continue
                try:
                    sm = float(inputs.get(f"model_weight_{idx}", inputs.get(f"lora_wt_{idx}", 1.0)))
                    sc = float(inputs.get(f"clip_weight_{idx}", sm))
                except (TypeError, ValueError):
                    sm, sc = 1.0, 1.0
                if abs(sm) < 1e-6 and abs(sc) < 1e-6:
                    continue
                lpath = _resolve_folder_file(ln.strip(), ("loras",))
                dedup_key = f"{sanitize_alias(ln).lower()}:{sm:.4f}"
                if dedup_key not in loras_seen:
                    loras_seen.add(dedup_key)
                    info["loras"].append({
                        "path": str(lpath) if lpath else "",
                        "name": sanitize_alias(ln),
                        "strength_model": sm,
                        "strength_clip": sc,
                    })

        # 5) Samplers / Schedulers / Guidance / Seeds
        if "ksampler" in ctype_l or "sampler" in ctype_l or "scheduler" in ctype_l:
            s_entry: Dict[str, Any] = {}
            for k in ("steps",):
                v = inputs.get(k)
                if isinstance(v, (int, float)) and not _is_link(v):
                    s_entry["steps"] = int(v)
            for k in ("cfg",):
                v = inputs.get(k)
                if isinstance(v, (int, float)) and not _is_link(v):
                    s_entry["cfg"] = float(v)
            for k in ("sampler_name",):
                v = inputs.get(k)
                if isinstance(v, str) and v.strip():
                    s_entry["sampler"] = v.strip()
            for k in ("scheduler",):
                v = inputs.get(k)
                if isinstance(v, str) and v.strip():
                    s_entry["scheduler"] = v.strip()
            for k in ("denoise",):
                v = inputs.get(k)
                if isinstance(v, (int, float)) and not _is_link(v):
                    s_entry["denoise"] = float(v)
            for k in ("seed", "noise_seed"):
                v = inputs.get(k)
                if isinstance(v, int) and not _is_link(v) and v >= 0:
                    s_entry["seed"] = v
            if s_entry:
                samplers_found.append((depth, s_entry))

        if "guidance" in ctype_l or "fluxguidance" in ctype_l:
            g = inputs.get("guidance")
            if isinstance(g, (int, float)) and not _is_link(g) and info["distilled_cfg"] is None:
                info["distilled_cfg"] = float(g)

        if "guider" in ctype_l:
            c = inputs.get("cfg")
            if isinstance(c, (int, float)) and not _is_link(c) and info["cfg"] is None:
                info["cfg"] = float(c)

        if "noise" in ctype_l or ctype == "HshiSeed":
            sv = inputs.get("noise_seed", inputs.get("seed"))
            if isinstance(sv, int) and not _is_link(sv) and sv >= 0 and info["seed"] is None:
                info["seed"] = sv

        # 6) Prompt fallback (only if static text is directly present)
        if ctype == "HshiPromptComposer":
            use_base = True
            show_neg = False
            raw_cc = inputs.get("composer_config")
            if isinstance(raw_cc, str) and raw_cc.strip():
                try:
                    cc = json.loads(raw_cc)
                    if isinstance(cc, dict):
                        use_base = bool(cc.get("use_base", True))
                        show_neg = bool(cc.get("show_negative", False))
                except Exception:
                    pass
            bp = (
                str(inputs.get("base_prompt", "") or "").strip()
                if use_base and not _is_link(inputs.get("base_prompt"))
                else ""
            )
            sp = str(inputs.get("scene_prompt", "") or "").strip() if not _is_link(inputs.get("scene_prompt")) else ""
            np_txt = (
                str(inputs.get("negative_prompt", "") or "").strip()
                if show_neg and not _is_link(inputs.get("negative_prompt"))
                else ""
            )
            joined = ", ".join(p for p in (bp, sp) if p)
            if joined and not info["positive"]:
                info["positive"] = joined
            if np_txt and not info["negative"]:
                info["negative"] = np_txt
        elif "cliptextencode" in ctype_l:
            for k in ("t5xxl", "text", "text_g", "clip_l"):
                tv = inputs.get(k)
                if isinstance(tv, str) and tv.strip() and not _is_link(tv):
                    if not info["positive"]:
                        info["positive"] = tv.strip()
                    break

    # Pick primary sampler pass: prefer full denoise (>=0.99) farthest upstream, fill missing fields from others
    if samplers_found:
        primary_cands = [s for _, s in samplers_found if s.get("denoise", 1.0) >= 0.99]
        ordered_s = primary_cands + [s for _, s in samplers_found if s not in primary_cands]
        for s in ordered_s:
            for key in ("steps", "cfg", "sampler", "scheduler", "seed", "denoise"):
                if (info[key] is None or info[key] == "") and key in s:
                    info[key] = s[key]

    return info


# =============================================================================
# 5. Dual-Engine Merge & Standard Civitai / A1111 Parameters Formatter
# =============================================================================

def _merge_loras(primary: List[Dict[str, Any]], extra: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    merged: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    for src in (primary, extra):
        for item in src:
            if not isinstance(item, dict):
                continue
            alias = sanitize_alias(item.get("name") or item.get("path") or "")
            if not alias:
                continue
            key = alias.lower()
            if key in seen:
                continue
            seen.add(key)
            merged.append({
                "path": str(item.get("path", "")),
                "name": alias,
                "strength_model": float(item.get("strength_model", 1.0)),
                "strength_clip": float(item.get("strength_clip", item.get("strength_model", 1.0))),
            })
    return merged


def _consolidate_runtime_events(
    events: List[Dict[str, Any]],
    bfs_hint: Dict[str, Any],
) -> Dict[str, Any]:
    if not events:
        return {}

    # Prefer events matching BFS model/seed when multiple unrelated branches exist in one prompt
    matched = events
    if len(events) > 1 and bfs_hint.get("model_name"):
        target_m = bfs_hint["model_name"].lower()
        sub = [e for e in events if e.get("model_name", "").lower() == target_m]
        if sub:
            matched = sub

    primary = next((e for e in matched if float(e.get("denoise", 1.0)) >= 0.99), matched[0])
    out = dict(primary)
    out["loras"] = [dict(x) for x in primary.get("loras", [])]

    # Merge hires/refiner passes without clobbering primary steps/seed
    for ev in matched:
        if ev is primary:
            continue
        out["loras"] = _merge_loras(out["loras"], ev.get("loras", []))
        if not out.get("model_path") and ev.get("model_path"):
            out["model_path"] = ev["model_path"]
            out["model_name"] = ev.get("model_name", "")
        if not out.get("positive") and ev.get("positive"):
            out["positive"] = ev["positive"]
        if not out.get("negative") and ev.get("negative"):
            out["negative"] = ev["negative"]
        ev_denoise = float(ev.get("denoise", 1.0))
        if ev_denoise < 0.999:
            out["hires_denoise"] = ev_denoise

    return out


def collect_generation_metadata(
    prompt_graph: Any,
    save_unique_id: Optional[str],
    width: int,
    height: int,
    override_prompt: str = "",
) -> Dict[str, Any]:
    """Combine Layer 1 runtime lineage (with cache-hit recall) and Layer 2 active upstream BFS."""
    active_nodes = _collect_active_upstream(prompt_graph, save_unique_id)
    sig = _upstream_signature(active_nodes)
    bfs_info = _scan_active_upstream(active_nodes)

    pid = _get_active_prompt_id()
    runtime_merged: Dict[str, Any] = {}
    with _LOCK:
        events = list(_PROMPT_EVENTS.get(pid, []))
        if events:
            runtime_merged = _consolidate_runtime_events(events, bfs_info)
            if sig and runtime_merged:
                _SUBGRAPH_CACHE[sig] = dict(runtime_merged)
                _SUBGRAPH_CACHE.move_to_end(sig)
                while len(_SUBGRAPH_CACHE) > _MAX_PROMPTS:
                    _SUBGRAPH_CACHE.popitem(last=False)
        elif sig and sig in _SUBGRAPH_CACHE:
            # KSampler was cached; recall last true runtime lineage for identical upstream subgraph
            _SUBGRAPH_CACHE.move_to_end(sig)
            runtime_merged = dict(_SUBGRAPH_CACHE[sig])

    # Merge Layer 1 (authoritative) + Layer 2 (gap filler for GGUF, scheduler, rgthree, etc.)
    result: Dict[str, Any] = {
        "width": int(width),
        "height": int(height),
        "positive": override_prompt.strip() or runtime_merged.get("positive") or bfs_info.get("positive") or "",
        "negative": runtime_merged.get("negative") or bfs_info.get("negative") or "",
        "steps": runtime_merged.get("steps") if runtime_merged.get("steps") is not None else bfs_info.get("steps"),
        "cfg": runtime_merged.get("cfg") if runtime_merged.get("cfg") is not None else bfs_info.get("cfg"),
        "distilled_cfg": (
            runtime_merged.get("distilled_cfg")
            if runtime_merged.get("distilled_cfg") is not None
            else bfs_info.get("distilled_cfg")
        ),
        "sampler": runtime_merged.get("sampler") or bfs_info.get("sampler") or "",
        "scheduler": runtime_merged.get("scheduler") or bfs_info.get("scheduler") or "",
        "seed": runtime_merged.get("seed") if runtime_merged.get("seed") is not None else bfs_info.get("seed"),
        "denoise": (
            runtime_merged.get("hires_denoise")
            if runtime_merged.get("hires_denoise") is not None
            else (
                runtime_merged.get("denoise")
                if runtime_merged.get("denoise") is not None
                else bfs_info.get("denoise")
            )
        ),
        "model_path": runtime_merged.get("model_path") or bfs_info.get("model_path") or "",
        "model_name": runtime_merged.get("model_name") or bfs_info.get("model_name") or "",
        "loras": _merge_loras(runtime_merged.get("loras", []), bfs_info.get("loras", [])),
    }

    # Resolve missing disk paths via folder_paths
    if not result["model_path"] and result["model_name"]:
        p = _resolve_folder_file(result["model_name"], ("checkpoints", "diffusion_models", "unet"))
        if p is not None:
            result["model_path"] = str(p)

    for item in result["loras"]:
        if not item.get("path") and item.get("name"):
            p = _resolve_folder_file(item["name"], ("loras",))
            if p is not None:
                item["path"] = str(p)

    return result


def format_civitai_parameters(
    meta: Dict[str, Any],
    inject_lora_tags: bool = True,
    compute_hashes: bool = True,
) -> str:
    """Format standard Civitai / A1111 parameters string with AutoV2 Hashes JSON."""
    pos = str(meta.get("positive") or "").strip()
    neg = str(meta.get("negative") or "").strip()
    loras: List[Dict[str, Any]] = meta.get("loras") or []

    # Resolve AutoV2 hashes (0ms cache / sidecar -> 8MB stream)
    hashes_json: Dict[str, str] = {}
    model_hash = ""
    model_path = str(meta.get("model_path") or "")
    model_alias = sanitize_alias(str(meta.get("model_name") or model_path))

    if model_path:
        model_hash = resolve_autov2_hash(Path(model_path), compute_if_missing=compute_hashes)
        if model_hash:
            hashes_json["model"] = model_hash

    lora_hash_pairs: List[str] = []
    tags_to_inject: List[str] = []
    existing_tags = {m.group(1).strip().lower() for m in _EXISTING_LORA_TAG_RE.finditer(pos)}

    for item in loras:
        alias = sanitize_alias(str(item.get("name") or item.get("path") or ""))
        if not alias:
            continue
        sm = float(item.get("strength_model", 1.0))
        if inject_lora_tags and alias.lower() not in existing_tags:
            tags_to_inject.append(f"<lora:{alias}:{_format_num(sm)}>")
            existing_tags.add(alias.lower())

        lpath = str(item.get("path") or "")
        lhash = resolve_autov2_hash(Path(lpath), compute_if_missing=compute_hashes) if lpath else ""
        if lhash:
            hashes_json[f"lora:{alias}"] = lhash
            lora_hash_pairs.append(f"{alias}: {lhash}")

    if tags_to_inject:
        tag_str = " ".join(tags_to_inject)
        pos = f"{pos}, {tag_str}" if pos else tag_str

    # Build A1111/Civitai tail KV line
    kv: List[str] = []
    if meta.get("steps") is not None:
        kv.append(f"Steps: {int(meta['steps'])}")

    raw_sampler = str(meta.get("sampler") or "").strip()
    if raw_sampler:
        mapped_sampler = _SAMPLER_A1111_MAP.get(raw_sampler.lower(), raw_sampler)
        kv.append(f"Sampler: {mapped_sampler}")

    raw_sched = str(meta.get("scheduler") or "").strip()
    if raw_sched:
        mapped_sched = _SCHEDULER_A1111_MAP.get(raw_sched.lower(), raw_sched)
        kv.append(f"Schedule type: {mapped_sched}")

    if meta.get("cfg") is not None:
        kv.append(f"CFG scale: {_format_num(meta['cfg'])}")

    if meta.get("distilled_cfg") is not None:
        kv.append(f"Distilled CFG Scale: {_format_num(meta['distilled_cfg'])}")

    if meta.get("seed") is not None:
        kv.append(f"Seed: {int(meta['seed'])}")

    w = int(meta.get("width") or 0)
    h = int(meta.get("height") or 0)
    if w > 0 and h > 0:
        kv.append(f"Size: {w}x{h}")

    if model_hash:
        kv.append(f"Model hash: {model_hash}")
    if model_alias:
        kv.append(f"Model: {model_alias}")

    denoise = meta.get("denoise")
    if denoise is not None:
        try:
            df = float(denoise)
            if 0.0 < df < 0.999:
                kv.append(f"Denoising strength: {_format_num(df)}")
        except (TypeError, ValueError):
            pass

    if lora_hash_pairs:
        joined_lh = ", ".join(lora_hash_pairs)
        kv.append(f'Lora hashes: "{joined_lh}"')

    if hashes_json:
        kv.append("Hashes: " + json.dumps(hashes_json, ensure_ascii=False))

    kv.append("Version: ComfyUI-HshiKoi")

    lines: List[str] = []
    if pos:
        lines.append(pos)
    if neg:
        lines.append(f"Negative prompt: {neg}")
    if kv:
        lines.append(", ".join(kv))

    return "\n".join(lines)


# =============================================================================
# 6. Zero-Dependency Pure-Struct Big-Endian EXIF Builder (PNG/JPEG/WebP)
# =============================================================================

def _encode_user_comment(text: str) -> bytes:
    """Encode EXIF 0x9286 UserComment (ASCII or Big-Endian UTF-16 matching TIFF 'MM')."""
    try:
        raw = text.encode("ascii")
        return b"ASCII\x00\x00\x00" + raw
    except UnicodeEncodeError:
        return b"UNICODE\x00" + text.encode("utf-16-be")


def _pack_tiff_exif(
    ifd0_ascii: Dict[int, str],
    user_comment: str = "",
) -> bytes:
    """Build compliant Big-Endian EXIF bytes ('Exif\\x00\\x00' + TIFF MM) without piexif."""
    has_uc = bool(user_comment)
    uc_bytes = _encode_user_comment(user_comment) if has_uc else b""

    # Prepare sorted IFD0 entries: (tag_id, tiff_type, count, payload_bytes)
    # Type 2 = ASCII (NUL-terminated), Type 4 = LONG (4 bytes)
    ifd0_items: List[Tuple[int, int, int, bytes]] = []
    for tag_id in sorted(ifd0_ascii.keys()):
        raw = ifd0_ascii[tag_id].encode("utf-8") + b"\x00"
        ifd0_items.append((tag_id, 2, len(raw), raw))

    if has_uc:
        # Placeholder for 0x8769 ExifIFDPointer (value filled once IFD0 data size is known)
        ifd0_items.append((0x8769, 4, 1, b"\x00\x00\x00\x00"))
        ifd0_items.sort(key=lambda x: x[0])

    if not ifd0_items:
        return b""

    # TIFF header = 8 bytes
    ifd0_offset = 8
    ifd0_table_size = 2 + len(ifd0_items) * 12 + 4
    data_cursor = ifd0_offset + ifd0_table_size

    # Lay out IFD0 out-of-line data
    ifd0_data_chunks: List[bytes] = []
    ifd0_value_offsets: Dict[int, bytes] = {}
    for tag_id, ttype, count, payload in ifd0_items:
        if tag_id == 0x8769:
            continue
        if len(payload) <= 4:
            ifd0_value_offsets[tag_id] = payload.ljust(4, b"\x00")
        else:
            ifd0_value_offsets[tag_id] = struct.pack(">I", data_cursor)
            ifd0_data_chunks.append(payload)
            data_cursor += len(payload)
            if data_cursor % 2 == 1:
                ifd0_data_chunks.append(b"\x00")
                data_cursor += 1

    # ExifIFD begins right after IFD0 data
    exif_ifd_offset = data_cursor
    if has_uc:
        ifd0_value_offsets[0x8769] = struct.pack(">I", exif_ifd_offset)

    # Assemble TIFF bytes
    out = bytearray()
    out.extend(b"Exif\x00\x00")
    out.extend(b"MM")
    out.extend(struct.pack(">HI", 42, ifd0_offset))

    # IFD0 table
    out.extend(struct.pack(">H", len(ifd0_items)))
    for tag_id, ttype, count, _ in ifd0_items:
        out.extend(struct.pack(">HHI", tag_id, ttype, count))
        out.extend(ifd0_value_offsets[tag_id])
    out.extend(struct.pack(">I", 0))  # Next IFD offset = 0

    # IFD0 data
    for chunk in ifd0_data_chunks:
        out.extend(chunk)

    # ExifIFD (only tag 0x9286 UserComment, Type 7 = UNDEFINED)
    if has_uc:
        exif_table_size = 2 + 12 + 4
        out.extend(struct.pack(">H", 1))
        if len(uc_bytes) <= 4:
            out.extend(struct.pack(">HHI", 0x9286, 7, len(uc_bytes)))
            out.extend(uc_bytes.ljust(4, b"\x00"))
            out.extend(struct.pack(">I", 0))
        else:
            uc_offset = exif_ifd_offset + exif_table_size
            out.extend(struct.pack(">HHII", 0x9286, 7, len(uc_bytes), uc_offset))
            out.extend(struct.pack(">I", 0))
            out.extend(uc_bytes)

    return bytes(out)


def _truncate_params_for_jpeg(parameters_text: str, max_bytes: int) -> str:
    """Keep final KV/Hashes line intact while trimming excessive prompt text for JPEG APP1 limit."""
    lines = parameters_text.splitlines()
    if len(lines) <= 1:
        return parameters_text[: max(256, max_bytes // 2)]
    tail = lines[-1]
    body = "\n".join(lines[:-1])
    # Conservative UTF-16-BE budget (2 bytes per char + overhead)
    budget_chars = max(128, (max_bytes - len(_encode_user_comment(tail)) - 256) // 2)
    if len(body) > budget_chars:
        body = body[:budget_chars].rstrip() + "..."
    return f"{body}\n{tail}"


def build_compliant_exif(
    parameters_text: str = "",
    prompt_graph: Any = None,
    extra_pnginfo: Any = None,
    include_workflow: bool = True,
    for_jpeg: bool = False,
) -> Optional[bytes]:
    """Build Big-Endian EXIF with Civitai UserComment + optional ComfyUI workflow, with JPEG 64KB guard."""
    ifd0: Dict[int, str] = {}
    if include_workflow:
        if prompt_graph is not None:
            ifd0[0x010F] = "Prompt:" + json.dumps(prompt_graph, ensure_ascii=False)
        if isinstance(extra_pnginfo, dict) and "workflow" in extra_pnginfo:
            ifd0[0x010E] = "Workflow:" + json.dumps(extra_pnginfo["workflow"], ensure_ascii=False)

    if not ifd0 and not parameters_text:
        return None

    exif_bytes = _pack_tiff_exif(ifd0, user_comment=parameters_text)
    if not for_jpeg or len(exif_bytes) <= _JPEG_APP1_SAFE_LIMIT:
        return exif_bytes

    # JPEG exceeded 64KB APP1 ceiling: drop heavy workflow JSON first, preserve Civitai parameters
    if parameters_text:
        exif_only_params = _pack_tiff_exif({}, user_comment=parameters_text)
        if len(exif_only_params) <= _JPEG_APP1_SAFE_LIMIT:
            print("[HshiKoi] JPEG EXIF exceeded 64KB; dropped workflow JSON to preserve Civitai parameters.")
            return exif_only_params
        trimmed = _truncate_params_for_jpeg(parameters_text, _JPEG_APP1_SAFE_LIMIT)
        print("[HshiKoi] JPEG EXIF exceeded 64KB; trimmed prompt body to preserve Civitai hashes.")
        return _pack_tiff_exif({}, user_comment=trimmed)

    print("[HshiKoi] JPEG EXIF exceeded 64KB; skipping oversized workflow metadata.")
    return None
