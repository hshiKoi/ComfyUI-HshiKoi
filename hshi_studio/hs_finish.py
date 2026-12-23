# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

import torch

from ..hshi_kernel.hs_optics import finish_grade_pipeline


class HshiFinishGrade:
    """Skin-safe pure-PyTorch finishing: guided denoise, chroma-neutral sharpen, detail blend, and bounded color lock."""

    CATEGORY = "HshiKoi"
    FUNCTION = "process"
    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("image",)

    @classmethod
    def INPUT_TYPES(cls) -> Dict[str, Any]:
        return {
            "required": {
                "image": ("IMAGE",),
                "denoise": (
                    "FLOAT",
                    {"default": 0.10, "min": 0.0, "max": 1.0, "step": 0.02},
                ),
                "clarity": (
                    "FLOAT",
                    {"default": 0.05, "min": -1.0, "max": 1.0, "step": 0.02},
                ),
                "sharpen": (
                    "FLOAT",
                    {"default": 0.18, "min": 0.0, "max": 1.0, "step": 0.02},
                ),
                "color_match": (
                    "FLOAT",
                    {"default": 0.80, "min": 0.0, "max": 1.0, "step": 0.05},
                ),
                "color_mode": (["oklab", "oklab_chroma", "mkl"], {"default": "oklab"}),
                "detail_blend": (
                    "FLOAT",
                    {"default": 0.25, "min": 0.0, "max": 1.0, "step": 0.05},
                ),
            },
            "optional": {
                "reference_image": ("IMAGE",),
            },
        }

    def process(
        self,
        image: torch.Tensor,
        denoise: float = 0.10,
        clarity: float = 0.05,
        sharpen: float = 0.18,
        color_match: float = 0.80,
        color_mode: str = "oklab",
        detail_blend: float = 0.25,
        reference_image: Optional[torch.Tensor] = None,
    ) -> Tuple[torch.Tensor]:
        with torch.no_grad():
            result = finish_grade_pipeline(
                image=image,
                denoise=denoise,
                clarity=clarity,
                sharpen=sharpen,
                color_match_strength=color_match,
                color_match_mode=color_mode,
                detail_blend=detail_blend,
                reference_image=reference_image,
            )
        return (result,)
