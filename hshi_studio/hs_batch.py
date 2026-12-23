# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
from PIL import Image, ImageOps

try:
    import folder_paths  # type: ignore
except ImportError:  # pragma: no cover - headless test fallback
    folder_paths = None  # type: ignore

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
_TEXT_EXTS = {".txt"}
_NAT_SPLIT_RE = re.compile(r"(\d+)")

_LINES_LOCK = threading.Lock()
_LINES_CACHE: Dict[str, Tuple[int, List[str]]] = {}


def _clean_user_path(raw: str) -> str:
    """Strip surrounding quotes and stray whitespace (handles Windows 'Copy as path')."""
    s = (raw or "").strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        s = s[1:-1].strip()
    return s


def _get_allowed_roots() -> List[Path]:
    """Return resolved ComfyUI input and output directories allowed for batch reads."""
    roots: List[Path] = []
    if folder_paths is None:
        return roots
    for getter_name in ("get_input_directory", "get_output_directory"):
        getter = getattr(folder_paths, getter_name, None)
        if not callable(getter):
            continue
        try:
            raw_dir = getter()
            if raw_dir:
                resolved = Path(raw_dir).resolve()
                if resolved.is_dir() and resolved not in roots:
                    roots.append(resolved)
        except Exception:
            continue
    return roots


def _is_within_roots(resolved: Path, roots: List[Path]) -> bool:
    for root in roots:
        try:
            if resolved.is_relative_to(root):
                return True
        except Exception:
            continue
    return False


def _resolve_confined_path(raw_path: str, roots: List[Path]) -> Tuple[Optional[Path], str]:
    """Resolve a relative or absolute user path strictly inside ComfyUI input/output roots."""
    cleaned = _clean_user_path(raw_path)
    if not cleaned:
        return None, "empty"
    if chr(0) in cleaned:
        return None, "outside_allowed"
    if not roots:
        return None, "no_roots"

    cand = Path(cleaned)
    if cand.is_absolute():
        try:
            probe = cand.resolve(strict=False)
        except OSError:
            return None, "outside_allowed"
        if not _is_within_roots(probe, roots):
            return None, "outside_allowed"
        if not cand.exists():
            return None, "not_found"
        try:
            resolved = cand.resolve(strict=True)
        except OSError:
            return None, "not_found"
        if not _is_within_roots(resolved, roots):
            return None, "outside_allowed"
        return resolved, "ok"

    escaped_any = False
    for root in roots:
        joined = root / cand
        try:
            probe = joined.resolve(strict=False)
        except OSError:
            escaped_any = True
            continue
        if not probe.is_relative_to(root):
            escaped_any = True
            continue
        if not joined.exists():
            continue
        try:
            resolved = joined.resolve(strict=True)
        except OSError:
            continue
        if not resolved.is_relative_to(root):
            escaped_any = True
            continue
        return resolved, "ok"

    return None, ("outside_allowed" if escaped_any else "not_found")


def _natural_key(path_obj: Path) -> List[Any]:
    parts = _NAT_SPLIT_RE.split(path_obj.name.lower())
    return [int(p) if p.isdigit() else p for p in parts]


def _list_by_exts(folder: Path, exts: set, sort_mode: str, roots: List[Path]) -> List[Path]:
    if not folder.is_dir():
        return []
    files: List[Path] = []
    for entry in folder.iterdir():
        try:
            resolved = entry.resolve(strict=True)
        except OSError:
            continue
        if resolved.is_file() and resolved.suffix.lower() in exts and _is_within_roots(resolved, roots):
            files.append(resolved)
    if sort_mode == "mtime_desc":
        files.sort(key=lambda p: p.stat().st_mtime_ns, reverse=True)
    elif sort_mode == "name_desc":
        files.sort(key=_natural_key, reverse=True)
    else:
        files.sort(key=_natural_key)
    return files


def _read_lines_cached(txt_path: Path) -> List[str]:
    """Read non-empty lines from a .txt file with mtime-keyed RAM cache (handles 10,000+ lines effortlessly)."""
    if not txt_path.is_file() or txt_path.suffix.lower() not in _TEXT_EXTS:
        return []
    try:
        mtime_ns = txt_path.stat().st_mtime_ns
    except OSError:
        return []

    key = str(txt_path.resolve())
    with _LINES_LOCK:
        cached = _LINES_CACHE.get(key)
        if cached is not None and cached[0] == mtime_ns:
            return cached[1]

    raw = txt_path.read_text(encoding="utf-8-sig", errors="replace")
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    with _LINES_LOCK:
        _LINES_CACHE[key] = (mtime_ns, lines)
    return lines


def _load_pil_tensor(img_path: Path) -> torch.Tensor:
    with Image.open(img_path) as img:
        img = ImageOps.exif_transpose(img)
        rgb = img.convert("RGB")
        arr = np.asarray(rgb, dtype=np.float32) / 255.0
        return torch.from_numpy(arr).unsqueeze(0)


def _safe_mtime(path_str: str) -> int:
    roots = _get_allowed_roots()
    resolved, status = _resolve_confined_path(path_str, roots)
    if status != "ok" or resolved is None:
        return 0
    try:
        return resolved.stat().st_mtime_ns
    except OSError:
        return 0


class HshiBatchLoader:
    """
    Dual-channel zero-dependency batch loader confined to ComfyUI input/output directories:
    - Image channel: toggle ON to iterate folder images, OFF to seamlessly pass through LoadImage (fallback_image).
    - Text channel: toggle ON to read 1 line per run from a huge .txt (10,000+ lines), 1 whole .txt file per run
      from a folder, or sidecar .txt matching the current batch image.
    """

    CATEGORY = "HshiKoi"
    FUNCTION = "load"
    RETURN_TYPES = ("IMAGE", "STRING", "STRING", "INT", "INT")
    RETURN_NAMES = ("image", "text", "filename", "index", "total")

    @classmethod
    def INPUT_TYPES(cls) -> Dict[str, Any]:
        return {
            "required": {
                "batch_images": ("BOOLEAN", {"default": False}),
                "image_path": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": False,
                        "placeholder": "Folder inside ComfyUI input/ or output/ (relative or full path)",
                    },
                ),
                "batch_text": ("BOOLEAN", {"default": False}),
                "text_mode": (
                    ["one_line", "one_file", "match_image_txt"],
                    {"default": "one_line"},
                ),
                "text_path": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": False,
                        "placeholder": ".txt file or folder inside ComfyUI input/ or output/",
                    },
                ),
                "index": (
                    "INT",
                    {
                        "default": 0,
                        "min": 0,
                        "max": 1000000,
                        "step": 1,
                        "control_after_generate": True,
                    },
                ),
                "sort": (["name_asc", "name_desc", "mtime_desc"], {"default": "name_asc"}),
            },
            "optional": {
                "fallback_image": ("IMAGE",),
                "fallback_text": ("STRING", {"forceInput": True}),
            },
        }

    @classmethod
    def IS_CHANGED(
        cls,
        batch_images: bool = False,
        image_path: str = "",
        batch_text: bool = False,
        text_mode: str = "one_line",
        text_path: str = "",
        index: int = 0,
        sort: str = "name_asc",
        fallback_image: Optional[torch.Tensor] = None,
        fallback_text: Optional[str] = None,
    ) -> str:
        if not batch_images and not batch_text:
            return "passthrough"
        img_mt = _safe_mtime(image_path) if batch_images else 0
        txt_mt = _safe_mtime(text_path) if batch_text else 0
        return f"{int(batch_images)}|{_clean_user_path(image_path)}|{img_mt}|{int(batch_text)}|{text_mode}|{_clean_user_path(text_path)}|{txt_mt}|{index}|{sort}"

    def load(
        self,
        batch_images: bool = False,
        image_path: str = "",
        batch_text: bool = False,
        text_mode: str = "one_line",
        text_path: str = "",
        index: int = 0,
        sort: str = "name_asc",
        fallback_image: Optional[torch.Tensor] = None,
        fallback_text: Optional[str] = None,
    ) -> Dict[str, Any]:
        out_img = fallback_image if (fallback_image is not None and torch.is_tensor(fallback_image)) else torch.zeros((1, 64, 64, 3), dtype=torch.float32)
        out_text = (fallback_text or "").strip() if isinstance(fallback_text, str) else ""
        out_name = ""
        out_idx = 0
        out_total = 0

        roots = _get_allowed_roots()
        loaded_img_path: Optional[Path] = None
        status_parts: List[str] = []

        # 1. Image Batch Channel
        if batch_images:
            cleaned_img = _clean_user_path(image_path)
            target, img_state = _resolve_confined_path(cleaned_img, roots)
            if img_state == "outside_allowed":
                status_parts.append("Img: path outside ComfyUI input/output")
                print(f"[HshiKoi] Hshi Batch blocked image_path outside ComfyUI input/output: '{cleaned_img}'")
            else:
                if target is not None and target.is_file() and target.suffix.lower() in _IMAGE_EXTS:
                    files = [target]
                elif target is not None and target.is_dir():
                    files = _list_by_exts(target, _IMAGE_EXTS, sort, roots)
                else:
                    files = []

                if files:
                    img_total = len(files)
                    img_idx = int(index) % img_total
                    loaded_img_path = files[img_idx]
                    out_img = _load_pil_tensor(loaded_img_path)
                    out_name = loaded_img_path.stem
                    out_idx = img_idx
                    out_total = img_total
                    status_parts.append(f"Img {img_idx + 1}/{img_total} · {loaded_img_path.name}")
                    print(f"[HshiKoi] Hshi Batch [Image {img_idx + 1}/{img_total}]: {loaded_img_path.name}")
                else:
                    status_parts.append("Img: folder empty / not found")
                    print(f"[HshiKoi] Hshi Batch: no images found in '{cleaned_img}'")

        # 2. Text / Prompt Batch Channel
        if batch_text:
            if text_mode == "match_image_txt":
                if loaded_img_path is not None:
                    sidecar = loaded_img_path.with_suffix(".txt")
                    resolved_sidecar: Optional[Path] = None
                    try:
                        if sidecar.exists():
                            cand_sc = sidecar.resolve(strict=True)
                            if (
                                cand_sc.is_file()
                                and cand_sc.suffix.lower() in _TEXT_EXTS
                                and cand_sc.parent == loaded_img_path.parent
                                and _is_within_roots(cand_sc, roots)
                            ):
                                resolved_sidecar = cand_sc
                    except OSError:
                        resolved_sidecar = None

                    if resolved_sidecar is not None:
                        out_text = resolved_sidecar.read_text(encoding="utf-8-sig", errors="replace").strip()
                        status_parts.append("Txt: matched")
                    else:
                        status_parts.append("Txt: no sidecar")
                else:
                    status_parts.append("Txt: enable batch_images")
            elif text_mode == "one_file":
                cleaned_txt = _clean_user_path(text_path)
                target, txt_state = _resolve_confined_path(cleaned_txt, roots)
                if txt_state == "outside_allowed":
                    status_parts.append("Doc: path outside ComfyUI input/output")
                    print(f"[HshiKoi] Hshi Batch blocked text_path outside ComfyUI input/output: '{cleaned_txt}'")
                else:
                    if target is not None and target.is_file() and target.suffix.lower() in _TEXT_EXTS:
                        txt_files = [target]
                    elif target is not None and target.is_dir():
                        txt_files = _list_by_exts(target, _TEXT_EXTS, sort, roots)
                    else:
                        txt_files = []

                    if txt_files:
                        txt_total = len(txt_files)
                        txt_idx = int(index) % txt_total
                        doc_path = txt_files[txt_idx]
                        out_text = doc_path.read_text(encoding="utf-8-sig", errors="replace").strip()
                        if not out_name:
                            out_name = doc_path.stem
                            out_idx = txt_idx
                            out_total = txt_total
                        status_parts.append(f"Doc {txt_idx + 1}/{txt_total} · {doc_path.name}")
                        print(f"[HshiKoi] Hshi Batch [Doc {txt_idx + 1}/{txt_total}]: {doc_path.name}")
                    else:
                        status_parts.append("Doc: folder empty / not found")
                        print(f"[HshiKoi] Hshi Batch: no .txt files found in '{cleaned_txt}'")
            else:
                # one_line mode (supports 10,000+ lines smoothly, strictly .txt inside input/output)
                cleaned_txt = _clean_user_path(text_path)
                target, txt_state = _resolve_confined_path(cleaned_txt, roots)
                if txt_state == "outside_allowed":
                    status_parts.append("Line: path outside ComfyUI input/output")
                    print(f"[HshiKoi] Hshi Batch blocked text_path outside ComfyUI input/output: '{cleaned_txt}'")
                elif target is not None and target.is_file() and target.suffix.lower() not in _TEXT_EXTS:
                    status_parts.append("Line: only .txt files allowed")
                    print(f"[HshiKoi] Hshi Batch blocked non-.txt file: '{target.name}'")
                else:
                    lines = _read_lines_cached(target) if (target is not None and target.is_file()) else []
                    if lines:
                        line_total = len(lines)
                        line_idx = int(index) % line_total
                        out_text = lines[line_idx]
                        if not out_name:
                            out_name = f"{target.stem}_{line_idx + 1:04d}" if target is not None else f"line_{line_idx + 1:04d}"
                            out_idx = line_idx
                            out_total = line_total
                        preview = out_text[:34] + ("..." if len(out_text) > 34 else "")
                        status_parts.append(f"Line {line_idx + 1}/{line_total} · {preview}")
                        print(f"[HshiKoi] Hshi Batch [Line {line_idx + 1}/{line_total}]: {out_text[:60]}")
                    else:
                        status_parts.append("Line: .txt empty / not found")
                        print(f"[HshiKoi] Hshi Batch: text file empty or not found '{cleaned_txt}'")

        if not status_parts:
            status_parts.append("Passthrough (Single Image / Manual Prompt)")

        return {
            "ui": {"batch_status": [" | ".join(status_parts)]},
            "result": (out_img, out_text, out_name, int(out_idx), int(out_total)),
        }
