# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

import gc
from typing import Any, Dict, Optional, Tuple

import torch

try:
    import comfy.model_management as model_management  # type: ignore
except ImportError:  # pragma: no cover - headless test fallback
    model_management = None  # type: ignore


class _AnyType(str):
    """ComfyUI wildcard type compatible with all input/output sockets."""

    def __ne__(self, other: object) -> bool:
        return False


ANY_TYPE = _AnyType("*")
_GB = 1024.0 ** 3


def _query_vram_gb() -> Optional[Tuple[float, float, float]]:
    """Return (used_gb, free_gb, total_gb) on CUDA, or None when running on CPU/MPS."""
    if not torch.cuda.is_available():
        return None
    try:
        device = (
            model_management.get_torch_device()
            if model_management is not None
            else torch.device("cuda")
        )
        if device.type != "cuda":
            return None
        free_b, total_b = torch.cuda.mem_get_info(device)
        used_b = max(0, total_b - free_b)
        return (used_b / _GB, free_b / _GB, total_b / _GB)
    except Exception:
        return None


def _sync_cuda() -> None:
    if torch.cuda.is_available():
        try:
            torch.cuda.synchronize()
        except Exception:
            pass


def _soft_empty_cache() -> None:
    # Always collect Python cyclic references BEFORE flushing CUDA allocator blocks.
    gc.collect()
    _sync_cuda()
    if model_management is not None and hasattr(model_management, "soft_empty_cache"):
        model_management.soft_empty_cache()
    elif torch.cuda.is_available():
        torch.cuda.empty_cache()


def _unload_models() -> None:
    if model_management is not None and hasattr(model_management, "unload_all_models"):
        model_management.unload_all_models()


class HshiVRAMGuard:
    """Threshold-aware VRAM guard that avoids unnecessary model reloads while preventing OOM."""

    CATEGORY = "HshiKoi"
    FUNCTION = "guard"
    RETURN_TYPES = (ANY_TYPE, "STRING")
    RETURN_NAMES = ("signal", "report")

    @classmethod
    def INPUT_TYPES(cls) -> Dict[str, Any]:
        return {
            "required": {
                "signal": (ANY_TYPE,),
                "policy": (
                    ["auto_threshold", "cache_only", "unload_models", "deep_clean"],
                    {"default": "auto_threshold"},
                ),
                "min_free_gb": (
                    "FLOAT",
                    {"default": 4.0, "min": 0.5, "max": 48.0, "step": 0.5},
                ),
            }
        }

    def guard(
        self,
        signal: Any,
        policy: str = "auto_threshold",
        min_free_gb: float = 4.0,
    ) -> Dict[str, Any]:
        before = _query_vram_gb()
        action_label = "Cache trimmed"

        if policy == "auto_threshold":
            # First reclaim fragmented allocator blocks so we never trigger needless model reloads.
            _soft_empty_cache()
            mid = _query_vram_gb()
            check = mid if mid is not None else before
            if check is not None and check[1] < float(min_free_gb):
                _unload_models()
                _soft_empty_cache()
                action_label = f"Unloaded (< {min_free_gb:.1f} GB free)"
            else:
                action_label = "Models kept (healthy)"
        elif policy == "cache_only":
            _soft_empty_cache()
            action_label = "Cache cleared"
        elif policy == "unload_models":
            _unload_models()
            _soft_empty_cache()
            action_label = "Models unloaded"
        elif policy == "deep_clean":
            _unload_models()
            _soft_empty_cache()
            if torch.cuda.is_available() and hasattr(torch.cuda, "ipc_collect"):
                try:
                    torch.cuda.ipc_collect()
                except Exception:
                    pass
            _soft_empty_cache()
            action_label = "Deep cleaned"

        after = _query_vram_gb()

        if before is not None and after is not None:
            freed = max(0.0, before[0] - after[0])
            if freed >= 0.05:
                report = (
                    f"{before[0]:.1f} -> {after[0]:.1f} GB (-{freed:.1f} GB) "
                    f"| Free {after[1]:.1f} GB | {action_label}"
                )
            else:
                report = f"Used {after[0]:.1f}/{after[2]:.1f} GB | Free {after[1]:.1f} GB | {action_label}"
        else:
            report = f"Non-CUDA device | {action_label}"

        return {
            "ui": {"vram_report": [report]},
            "result": (signal, report),
        }
