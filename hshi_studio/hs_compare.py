# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

import os
import random
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
from PIL import Image

try:
    import folder_paths  # type: ignore
except ImportError:  # pragma: no cover - headless test fallback
    folder_paths = None  # type: ignore


def _save_temp_preview(
    tensor: Optional[torch.Tensor],
    tag: str,
    prefix: str,
) -> Tuple[List[Dict[str, str]], Optional[List[int]]]:
    if tensor is None or not torch.is_tensor(tensor) or tensor.ndim < 3:
        return [], None

    img_t = tensor[0] if tensor.ndim == 4 else tensor
    h, w = int(img_t.shape[0]), int(img_t.shape[1])
    size_info = [w, h]

    if folder_paths is None:
        return [], size_info

    arr = np.clip(img_t.detach().cpu().float().numpy() * 255.0, 0.0, 255.0).astype(np.uint8)
    if arr.shape[-1] == 1:
        arr = arr[:, :, 0]
    pil_img = Image.fromarray(arr)

    temp_dir = folder_paths.get_temp_directory()
    full_folder, filename, counter, subfolder, _ = folder_paths.get_save_image_path(
        f"{prefix}_{tag}",
        temp_dir,
        w,
        h,
    )
    os.makedirs(full_folder, exist_ok=True)

    file_name = f"{filename}_{counter:05}_.png"
    full_path = os.path.join(full_folder, file_name)
    pil_img.save(full_path, compress_level=1)

    return [{"filename": file_name, "subfolder": subfolder, "type": "temp"}], size_info


class HshiImageCompare:
    """Interactive A/B image comparison node with Slide (hover/drag), Hold, Split, and passthrough."""

    CATEGORY = "HshiKoi"
    FUNCTION = "compare"
    OUTPUT_NODE = True
    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("images",)

    def __init__(self) -> None:
        self._prefix = "hshikoi_cmp_" + "".join(
            random.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(6)
        )

    @classmethod
    def INPUT_TYPES(cls) -> Dict[str, Any]:
        return {
            "required": {},
            "optional": {
                "image_a": ("IMAGE",),
                "image_b": ("IMAGE",),
            },
        }

    def compare(
        self,
        image_a: Optional[torch.Tensor] = None,
        image_b: Optional[torch.Tensor] = None,
    ) -> Dict[str, Any]:
        a_items, a_size = _save_temp_preview(image_a, "a", self._prefix)
        b_items, b_size = _save_temp_preview(image_b, "b", self._prefix)
        passthrough = image_a if image_a is not None else image_b

        return {
            "ui": {
                "a_images": a_items,
                "b_images": b_items,
                "meta": [{"a_size": a_size, "b_size": b_size}],
            },
            "result": (passthrough,),
        }
