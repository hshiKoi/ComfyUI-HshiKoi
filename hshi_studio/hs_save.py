# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

import datetime
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from ..hshi_kernel.hs_meta import (
    build_compliant_exif,
    collect_generation_metadata,
    format_civitai_parameters,
)

try:
    import folder_paths  # type: ignore
except ImportError:  # pragma: no cover - headless test fallback
    folder_paths = None  # type: ignore


_INVALID_FILENAME_RE = re.compile(r'[<>:"|?*\x00-\x1f]')
_DATETIME_TOKEN_RE = re.compile(r"%(?:date|time):([^%]+)%")

_FMT_EXT = {
    "PNG": ".png",
    "WEBP": ".webp",
    "WEBP_LOSSLESS": ".webp",
    "JPEG": ".jpg",
}


def _format_dt_pattern(now: datetime.datetime, pattern: str) -> str:
    out = pattern
    for token, repl in (
        ("yyyy", "%Y"),
        ("YYYY", "%Y"),
        ("yy", "%y"),
        ("YY", "%y"),
        ("MM", "%m"),
        ("dd", "%d"),
        ("DD", "%d"),
        ("HH", "%H"),
        ("hh", "%H"),
        ("mm", "%M"),
        ("ss", "%S"),
        ("SS", "%S"),
    ):
        out = out.replace(token, repl)
    return now.strftime(out)


def _expand_template(
    template: str,
    now: datetime.datetime,
    width: int,
    height: int,
    fmt: str,
) -> str:
    if not template:
        return "hshi"
    s = _DATETIME_TOKEN_RE.sub(lambda m: _format_dt_pattern(now, m.group(1)), template)
    s = s.replace("%date%", now.strftime("%Y-%m-%d"))
    s = s.replace("%time%", now.strftime("%H%M%S"))
    s = s.replace("%width%", str(width))
    s = s.replace("%height%", str(height))
    s = s.replace("%format%", fmt.lower())
    return s


def _sanitize_rel_subpath(raw_sub: str) -> Path:
    norm = (raw_sub or "").replace("\\", "/")
    parts: List[str] = []
    for seg in norm.split("/"):
        cleaned = _INVALID_FILENAME_RE.sub("_", seg).strip(" .")
        if not cleaned or cleaned in (".", ".."):
            continue
        parts.append(cleaned)
    return Path(*parts) if parts else Path()


def _sanitize_prefix(raw_prefix: str) -> str:
    norm = (raw_prefix or "").replace("\\", "/").split("/")[-1]
    cleaned = _INVALID_FILENAME_RE.sub("_", norm).strip(" .")
    return cleaned or "hshi"


def _resolve_output_dir(subfolder_rel: Path) -> Tuple[Path, str]:
    base_str = (
        folder_paths.get_output_directory()
        if folder_paths is not None
        else os.path.join(os.getcwd(), "output")
    )
    base_root = Path(base_str).resolve()
    target = (base_root / subfolder_rel).resolve()
    try:
        target.relative_to(base_root)
    except ValueError:
        target = base_root
        subfolder_rel = Path()
    target.mkdir(parents=True, exist_ok=True)
    sub_posix = subfolder_rel.as_posix() if str(subfolder_rel) != "." else ""
    return target, sub_posix


def _next_counter(folder: Path, prefix: str, ext: str) -> int:
    pattern = re.compile(rf"^{re.escape(prefix)}_(\d+){re.escape(ext)}$", re.IGNORECASE)
    highest = 0
    try:
        for entry in folder.iterdir():
            if not entry.is_file():
                continue
            m = pattern.match(entry.name)
            if m:
                val = int(m.group(1))
                if val > highest:
                    highest = val
    except OSError:
        pass
    return highest + 1


def _tensor_to_pil(img_t: torch.Tensor) -> Image.Image:
    arr = np.clip(img_t.detach().cpu().float().numpy() * 255.0, 0.0, 255.0).astype(np.uint8)
    if arr.ndim == 3 and arr.shape[-1] == 1:
        arr = arr[:, :, 0]
    return Image.fromarray(arr)


def _build_pnginfo(
    metadata: str,
    civitai_meta: bool,
    parameters_text: str,
    prompt_text: str,
    prompt_graph: Any,
    extra_pnginfo: Any,
) -> Optional[PngInfo]:
    if metadata == "none":
        return None
    info = PngInfo()
    if metadata == "prompt_only":
        text_out = parameters_text if civitai_meta else prompt_text
        if text_out:
            info.add_text("parameters", text_out)
        return info

    if civitai_meta and parameters_text:
        info.add_text("parameters", parameters_text)
    if prompt_graph is not None:
        info.add_text("prompt", json.dumps(prompt_graph, ensure_ascii=False))
    if isinstance(extra_pnginfo, dict):
        for k, v in extra_pnginfo.items():
            info.add_text(str(k), json.dumps(v, ensure_ascii=False))
    if prompt_text:
        info.add_text("HshiPrompt", prompt_text)
    return info


def _save_single_image(
    pil_img: Image.Image,
    target_path: Path,
    fmt: str,
    quality: int,
    metadata: str,
    civitai_meta: bool,
    parameters_text: str,
    prompt_text: str,
    prompt_graph: Any,
    extra_pnginfo: Any,
) -> None:
    if fmt == "PNG":
        pnginfo = _build_pnginfo(
            metadata=metadata,
            civitai_meta=civitai_meta,
            parameters_text=parameters_text,
            prompt_text=prompt_text,
            prompt_graph=prompt_graph,
            extra_pnginfo=extra_pnginfo,
        )
        pil_img.save(target_path, format="PNG", pnginfo=pnginfo, compress_level=4)
        return

    exif_bytes: Optional[bytes] = None
    if metadata != "none":
        include_workflow = metadata == "workflow"
        uc_text = (
            parameters_text
            if civitai_meta
            else (prompt_text if metadata == "prompt_only" else "")
        )
        exif_bytes = build_compliant_exif(
            parameters_text=uc_text,
            prompt_graph=prompt_graph,
            extra_pnginfo=extra_pnginfo,
            include_workflow=include_workflow,
            for_jpeg=(fmt == "JPEG"),
        )

    if fmt == "JPEG":
        rgb = pil_img.convert("RGB")
        kwargs: Dict[str, Any] = {
            "format": "JPEG",
            "quality": quality,
            "subsampling": 0,
            "optimize": True,
        }
        if exif_bytes:
            kwargs["exif"] = exif_bytes
        rgb.save(target_path, **kwargs)
        return

    if fmt == "WEBP_LOSSLESS":
        kwargs = {"format": "WEBP", "lossless": True, "quality": 100, "method": 4}
        if exif_bytes:
            kwargs["exif"] = exif_bytes
        pil_img.save(target_path, **kwargs)
        return

    kwargs = {"format": "WEBP", "quality": quality, "method": 4}
    if exif_bytes:
        kwargs["exif"] = exif_bytes
    pil_img.save(target_path, **kwargs)


class HshiSaveMedia:
    """Minimalist saver with formula paths, multi-format, privacy modes, and Civitai AutoV2 metadata."""

    CATEGORY = "HshiKoi"
    FUNCTION = "save"
    OUTPUT_NODE = True
    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("images", "file_paths")

    @classmethod
    def INPUT_TYPES(cls) -> Dict[str, Any]:
        return {
            "required": {
                "images": ("IMAGE",),
                "filename_prefix": ("STRING", {"default": "HshiKoi/%date:yyyy-MM-dd%/hshi"}),
                "format": (["PNG", "WEBP", "WEBP_LOSSLESS", "JPEG"], {"default": "PNG"}),
                "quality": ("INT", {"default": 95, "min": 1, "max": 100, "step": 1}),
                "metadata": (["workflow", "prompt_only", "none"], {"default": "workflow"}),
            },
            "optional": {
                "prompt_text": ("STRING", {"forceInput": True}),
                "civitai_meta": ("BOOLEAN", {"default": True}),
                "inject_lora_tags": ("BOOLEAN", {"default": True}),
            },
            "hidden": {
                "prompt": "PROMPT",
                "extra_pnginfo": "EXTRA_PNGINFO",
                "unique_id": "UNIQUE_ID",
            },
        }

    def save(
        self,
        images: torch.Tensor,
        filename_prefix: str = "HshiKoi/%date:yyyy-MM-dd%/hshi",
        format: str = "PNG",
        quality: int = 95,
        metadata: str = "workflow",
        prompt_text: Optional[str] = None,
        civitai_meta: bool = True,
        inject_lora_tags: bool = True,
        prompt: Any = None,
        extra_pnginfo: Any = None,
        unique_id: Any = None,
    ) -> Dict[str, Any]:
        batch = images.shape[0] if images.ndim == 4 else 1
        first = images[0] if images.ndim == 4 else images
        h, w = int(first.shape[0]), int(first.shape[1])

        now = datetime.datetime.now()
        clean_prompt = (prompt_text or "").strip()
        expanded = _expand_template(filename_prefix, now, w, h, format).replace("\\", "/")

        if "/" in expanded:
            sub_raw, prefix_raw = expanded.rsplit("/", 1)
        else:
            sub_raw, prefix_raw = "", expanded

        sub_rel = _sanitize_rel_subpath(sub_raw)
        prefix = _sanitize_prefix(prefix_raw)
        out_dir, sub_posix = _resolve_output_dir(sub_rel)

        ext = _FMT_EXT.get(format, ".png")
        counter = _next_counter(out_dir, prefix, ext)

        parameters_text = ""
        if metadata != "none" and civitai_meta:
            try:
                meta_dict = collect_generation_metadata(
                    prompt_graph=prompt,
                    save_unique_id=str(unique_id) if unique_id is not None else None,
                    width=w,
                    height=h,
                    override_prompt=clean_prompt,
                )
                parameters_text = format_civitai_parameters(
                    meta_dict,
                    inject_lora_tags=bool(inject_lora_tags),
                    compute_hashes=True,
                )
            except Exception as exc:
                print(f"[HshiKoi] Civitai metadata capture skipped: {exc}")
                parameters_text = clean_prompt

        saved_paths: List[str] = []
        ui_images: List[Dict[str, str]] = []

        for idx in range(batch):
            pil_img = _tensor_to_pil(images[idx] if images.ndim == 4 else images)
            fname = f"{prefix}_{counter + idx:04d}{ext}"
            target = out_dir / fname
            _save_single_image(
                pil_img=pil_img,
                target_path=target,
                fmt=format,
                quality=quality,
                metadata=metadata,
                civitai_meta=bool(civitai_meta),
                parameters_text=parameters_text,
                prompt_text=clean_prompt,
                prompt_graph=prompt,
                extra_pnginfo=extra_pnginfo,
            )
            saved_paths.append(str(target))
            ui_images.append({"filename": fname, "subfolder": sub_posix, "type": "output"})

        return {
            "ui": {"images": ui_images},
            "result": (images, "\n".join(saved_paths)),
        }
