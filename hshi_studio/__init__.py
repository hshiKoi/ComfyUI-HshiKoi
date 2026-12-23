# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

from .hs_batch import HshiBatchLoader
from .hs_canvas import HshiCanvasSize
from .hs_compare import HshiImageCompare
from .hs_finish import HshiFinishGrade
from .hs_groups import HshiGroupSwitch
from .hs_lora import HshiLoRALoader
from .hs_prompt import HshiPromptComposer
from .hs_qwen import HshiQwenEdit
from .hs_save import HshiSaveMedia
from .hs_scale import HshiLatentUpscale
from .hs_seed import HshiSeed
from .hs_vram import HshiVRAMGuard

NODE_CLASS_MAPPINGS = {
    "HshiLoRALoader": HshiLoRALoader,
    "HshiPromptComposer": HshiPromptComposer,
    "HshiCanvasSize": HshiCanvasSize,
    "HshiLatentUpscale": HshiLatentUpscale,
    "HshiFinishGrade": HshiFinishGrade,
    "HshiImageCompare": HshiImageCompare,
    "HshiSaveMedia": HshiSaveMedia,
    "HshiGroupSwitch": HshiGroupSwitch,
    "HshiSeed": HshiSeed,
    "HshiBatchLoader": HshiBatchLoader,
    "HshiVRAMGuard": HshiVRAMGuard,
    "HshiQwenEdit": HshiQwenEdit,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "HshiLoRALoader": "Hshi LoRA",
    "HshiPromptComposer": "Hshi Prompt",
    "HshiCanvasSize": "Hshi Canvas",
    "HshiLatentUpscale": "Hshi Scale",
    "HshiFinishGrade": "Hshi Finish",
    "HshiImageCompare": "Hshi Compare",
    "HshiSaveMedia": "Hshi Save",
    "HshiGroupSwitch": "Hshi Groups",
    "HshiSeed": "Hshi Seed",
    "HshiBatchLoader": "Hshi Batch",
    "HshiVRAMGuard": "Hshi VRAM",
    "HshiQwenEdit": "Hshi Qwen Edit",
}

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]
