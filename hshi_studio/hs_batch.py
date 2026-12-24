# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

import fnmatch
import re
import threading
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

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
_GLOB_CHARS = ("*", "?", "[")

_LINES_LOCK = threading.Lock()
_LINES_CACHE: Dict[str, Tuple[int, int, List[str]]] = {}


def _clean_user_path(raw: str) -> str:
    """Strip surrounding quotes and stray whitespace (handles Windows 'Copy as path')."""
    s = (raw or "").strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        s = s[1:-1].strip()
    return s


def _get_named_roots() -> List[Tuple[str, Path]]:
    """Return resolved (label, Path) pairs for ComfyUI input and output directories."""
    named: List[Tuple[str, Path]] = []
    seen: Set[Path] = set()
    if folder_paths is None:
        return named
    for label, getter_name in (("input", "get_input_directory"), ("output", "get_output_directory")):
        getter = getattr(folder_paths, getter_name, None)
        if not callable(getter):
            continue
        try:
            raw_dir = getter()
            if raw_dir:
                resolved = Path(raw_dir).resolve()
                if resolved.is_dir() and resolved not in seen:
                    seen.add(resolved)
                    named.append((label, resolved))
        except Exception:
            continue
    return named


def _get_allowed_roots() -> List[Path]:
    """Return resolved ComfyUI input and output directories allowed for batch reads."""
    return [root for _, root in _get_named_roots()]


def _format_allowed_roots(named_roots: List[Tuple[str, Path]]) -> str:
    if not named_roots:
        return "(none registered)"
    return " | ".join(f"{label}: {root}" for label, root in named_roots)


def _is_within_roots(resolved: Path, roots: List[Path]) -> bool:
    for root in roots:
        try:
            if resolved.is_relative_to(root):
                return True
        except Exception:
            continue
    return False


def _split_path_and_pattern(cleaned: str) -> Tuple[str, Optional[str]]:
    """
    Support optional filename glob pattern in the final segment (e.g. 'input/ceshi/*.png').
    Wildcards are matched strictly against single-directory filenames via fnmatch.
    """
    if not cleaned:
        return "", None
    sep_idx = max(cleaned.rfind("/"), cleaned.rfind("\\"))
    if sep_idx == -1:
        if any(ch in cleaned for ch in _GLOB_CHARS):
            return "input", cleaned
        return cleaned, None

    tail = cleaned[sep_idx + 1 :]
    if tail and any(ch in tail for ch in _GLOB_CHARS):
        head = cleaned[:sep_idx]
        if not head:
            head = cleaned[: sep_idx + 1]
        elif len(head) == 2 and head[1] == ":":
            head = head + "\\"
        return head, tail
    return cleaned, None


def _resolve_under_root(root: Path, sub: Path) -> Tuple[Optional[Path], str]:
    joined = root / sub
    try:
        probe = joined.resolve(strict=False)
    except OSError:
        return None, "outside_allowed"
    if not probe.is_relative_to(root):
        return None, "outside_allowed"
    if not joined.exists():
        return None, "not_found"
    try:
        resolved = joined.resolve(strict=True)
    except OSError:
        return None, "not_found"
    if not resolved.is_relative_to(root):
        return None, "outside_allowed"
    return resolved, "ok"


def _resolve_confined_path(
    raw_path: str,
    named_roots: List[Tuple[str, Path]],
) -> Tuple[Optional[Path], str]:
    """
    Resolve a user path strictly inside ComfyUI input/output roots.
    Supports:
    - Explicit root prefixes: 'input/ceshi', 'output/2026-12-24', 'input', 'output'
    - Bare relative paths: 'ceshi' (checked under input/ then output/)
    - Full absolute paths inside ComfyUI input/ or output/
    """
    cleaned = _clean_user_path(raw_path)
    if not cleaned:
        return None, "empty"
    if chr(0) in cleaned:
        return None, "outside_allowed"
    if not named_roots:
        return None, "no_roots"

    roots = [r for _, r in named_roots]
    cand = Path(cleaned)

    # Treat both absolute paths and drive/root-anchored paths (e.g. '\Windows') strictly
    if cand.is_absolute() or bool(cand.anchor):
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
    parts = cand.parts
    if parts:
        first_lower = parts[0].lower()
        root_map = {label: root for label, root in named_roots}
        if first_lower in root_map:
            sub = Path(*parts[1:]) if len(parts) > 1 else Path(".")
            resolved, state = _resolve_under_root(root_map[first_lower], sub)
            if state == "ok":
                return resolved, "ok"
            if state == "outside_allowed":
                escaped_any = True

    for _, root in named_roots:
        resolved, state = _resolve_under_root(root, cand)
        if state == "ok":
            return resolved, "ok"
        if state == "outside_allowed":
            escaped_any = True

    return None, ("outside_allowed" if escaped_any else "not_found")


def _natural_key(path_obj: Path) -> List[Any]:
    parts = _NAT_SPLIT_RE.split(path_obj.name.lower())
    return [int(p) if p.isdigit() else p for p in parts]


def _natural_str_key(text: str) -> List[Any]:
    parts = _NAT_SPLIT_RE.split(text.lower())
    return [int(p) if p.isdigit() else p for p in parts]


def _list_by_exts(
    folder: Path,
    exts: Set[str],
    sort_mode: str,
    roots: List[Path],
    pattern: Optional[str] = None,
) -> List[Path]:
    if not folder.is_dir():
        return []
    pat_low = pattern.lower() if pattern else None
    files: List[Path] = []
    try:
        entries = list(folder.iterdir())
    except OSError:
        return []
    for entry in entries:
        if pat_low is not None and not fnmatch.fnmatch(entry.name.lower(), pat_low):
            continue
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
    """Read non-empty lines from a .txt file with (mtime, size)-keyed RAM cache."""
    if not txt_path.is_file() or txt_path.suffix.lower() not in _TEXT_EXTS:
        return []
    try:
        st = txt_path.stat()
        mtime_ns = st.st_mtime_ns
        size_b = st.st_size
    except OSError:
        return []

    key = str(txt_path.resolve())
    with _LINES_LOCK:
        cached = _LINES_CACHE.get(key)
        if cached is not None and cached[0] == mtime_ns and cached[1] == size_b:
            return cached[2]

    raw = txt_path.read_text(encoding="utf-8-sig", errors="replace")
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    with _LINES_LOCK:
        _LINES_CACHE[key] = (mtime_ns, size_b, lines)
    return lines


def _load_pil_tensor(img_path: Path) -> torch.Tensor:
    with Image.open(img_path) as img:
        img = ImageOps.exif_transpose(img)
        rgb = img.convert("RGB")
        arr = np.asarray(rgb, dtype=np.float32) / 255.0
        return torch.from_numpy(arr).unsqueeze(0)


def _file_sig(p: Optional[Path]) -> str:
    if p is None:
        return "none"
    try:
        st = p.stat()
        return f"{p.name}:{st.st_size}:{st.st_mtime_ns}"
    except OSError:
        return "err"


def _resolve_sidecar_txt(img_path: Path, roots: List[Path]) -> Optional[Path]:
    sidecar = img_path.with_suffix(".txt")
    try:
        if sidecar.exists():
            cand_sc = sidecar.resolve(strict=True)
            if (
                cand_sc.is_file()
                and cand_sc.suffix.lower() in _TEXT_EXTS
                and cand_sc.parent == img_path.parent
                and _is_within_roots(cand_sc, roots)
            ):
                return cand_sc
    except OSError:
        return None
    return None


def list_batch_sources(max_depth: int = 3, max_dirs_per_root: int = 400) -> Dict[str, Any]:
    """
    Zero-parameter confined directory scanner for the Hshi Batch UI picker.
    Scans strictly inside ComfyUI input/ and output/ roots (never takes user paths).
    """
    named_roots = _get_named_roots()
    roots_only = [r for _, r in named_roots]
    roots_info = [{"key": label, "path": str(root)} for label, root in named_roots]

    image_dirs: List[Dict[str, Any]] = []
    text_dirs: List[Dict[str, Any]] = []
    text_files: List[Dict[str, Any]] = []

    for label, root in named_roots:
        visited: Set[Path] = set()
        queue: deque = deque([(root, 0)])
        scanned = 0

        while queue and scanned < max_dirs_per_root:
            cur_dir, depth = queue.popleft()
            try:
                resolved_dir = cur_dir.resolve(strict=True)
            except OSError:
                continue
            if resolved_dir in visited or not resolved_dir.is_relative_to(root):
                continue
            visited.add(resolved_dir)
            scanned += 1

            img_count = 0
            txt_count = 0
            sub_dirs: List[Path] = []

            try:
                entries = list(resolved_dir.iterdir())
            except OSError:
                continue

            for entry in entries:
                if entry.name.startswith("."):
                    continue
                try:
                    res_e = entry.resolve(strict=True)
                except OSError:
                    continue
                if not res_e.is_relative_to(root):
                    continue
                if res_e.is_dir():
                    if depth < max_depth:
                        sub_dirs.append(res_e)
                elif res_e.is_file():
                    suf = res_e.suffix.lower()
                    if suf in _IMAGE_EXTS:
                        img_count += 1
                    elif suf in _TEXT_EXTS:
                        txt_count += 1
                        if len(text_files) < 200:
                            try:
                                rel_f = res_e.relative_to(root).as_posix()
                                size_kb = round(res_e.stat().st_size / 1024.0, 1)
                            except OSError:
                                continue
                            text_files.append({
                                "path": f"{label}/{rel_f}",
                                "root": label,
                                "size_kb": size_kb,
                            })

            rel_d = resolved_dir.relative_to(root).as_posix()
            display_dir = label if rel_d in ("", ".") else f"{label}/{rel_d}"
            if img_count > 0 and len(image_dirs) < 200:
                image_dirs.append({"path": display_dir, "root": label, "count": img_count})
            if txt_count > 0 and len(text_dirs) < 120:
                text_dirs.append({"path": display_dir, "root": label, "count": txt_count})

            sub_dirs.sort(key=_natural_key)
            for sd in sub_dirs:
                if sd not in visited and _is_within_roots(sd, roots_only):
                    queue.append((sd, depth + 1))

    root_rank = {"input": 0, "output": 1}
    image_dirs.sort(key=lambda item: (root_rank.get(item["root"], 9), _natural_str_key(item["path"])))
    text_dirs.sort(key=lambda item: (root_rank.get(item["root"], 9), _natural_str_key(item["path"])))
    text_files.sort(key=lambda item: (root_rank.get(item["root"], 9), _natural_str_key(item["path"])))

    return {
        "roots": roots_info,
        "image_dirs": image_dirs,
        "text_files": text_files,
        "text_dirs": text_dirs,
    }


def _raise_path_error(
    channel: str,
    raw_path: str,
    state: str,
    named_roots: List[Tuple[str, Path]],
    detail: str = "",
) -> None:
    roots_str = _format_allowed_roots(named_roots)
    if state == "empty":
        raise ValueError(
            f"[Hshi Batch] {channel} is empty while batch mode is enabled. "
            f"Click 'Pick' on the node or enter a path inside ComfyUI input/ or output/ ({roots_str})."
        )
    if state == "outside_allowed":
        raise ValueError(
            f"[Hshi Batch] {channel} '{raw_path}' is outside ComfyUI input/output directories. "
            f"Allowed roots -> {roots_str}. "
            f"Move files into ComfyUI input/, click 'Pick', or launch ComfyUI with --input-directory / --output-directory."
        )
    if state == "no_roots":
        raise ValueError(
            f"[Hshi Batch] ComfyUI input/output directories are unavailable for {channel}."
        )
    suffix = f" ({detail})" if detail else ""
    raise ValueError(
        f"[Hshi Batch] {channel} '{raw_path}' was not found or contains no matching files{suffix}. "
        f"Allowed roots -> {roots_str}."
    )


class HshiBatchLoader:
    """
    Dual-channel zero-dependency batch loader confined to ComfyUI input/output directories:
    - Image channel: toggle ON to iterate folder images (supports input/ & output/ prefixes and optional wildcards like input/set/*.png),
      OFF to seamlessly pass through LoadImage (fallback_image).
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
                        "placeholder": "input/folder or input/folder/*.png (click Pick)",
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
                        "placeholder": "input/prompts.txt or input/txt_dir (click Pick)",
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
        idx_val = int(index)
        cleaned_img = _clean_user_path(image_path)
        if not batch_images and not batch_text:
            if cleaned_img:
                return f"passthrough_img_off:{cleaned_img}"
            return "passthrough"

        named_roots = _get_named_roots()
        roots = [r for _, r in named_roots]
        sig_parts: List[str] = [f"{int(batch_images)}", f"{int(batch_text)}", text_mode, str(idx_val), sort]
        selected_img: Optional[Path] = None

        if batch_images:
            base_img, pat_img = _split_path_and_pattern(cleaned_img)
            target, state = _resolve_confined_path(base_img, named_roots)
            if state == "ok" and target is not None:
                if target.is_file() and pat_img is None and target.suffix.lower() in _IMAGE_EXTS:
                    files = [target]
                elif target.is_dir():
                    files = _list_by_exts(target, _IMAGE_EXTS, sort, roots, pattern=pat_img)
                else:
                    files = []
                if files:
                    if idx_val >= 0:
                        selected_img = files[idx_val % len(files)]
                    tag = "done" if idx_val >= len(files) else _file_sig(selected_img)
                    sig_parts.append(f"img:{len(files)}:{tag}")
                else:
                    sig_parts.append(f"img:empty:{_file_sig(target)}:{pat_img or ''}")
            else:
                sig_parts.append(f"img:{state}:{cleaned_img}")

        if batch_text:
            if text_mode == "match_image_txt":
                sc = _resolve_sidecar_txt(selected_img, roots) if selected_img is not None else None
                sig_parts.append(f"sc:{_file_sig(sc)}")
            else:
                cleaned_txt = _clean_user_path(text_path)
                base_txt, pat_txt = _split_path_and_pattern(cleaned_txt)
                target, state = _resolve_confined_path(base_txt, named_roots)
                if state == "ok" and target is not None:
                    if text_mode == "one_file":
                        if target.is_file() and pat_txt is None and target.suffix.lower() in _TEXT_EXTS:
                            tfiles = [target]
                        elif target.is_dir():
                            tfiles = _list_by_exts(target, _TEXT_EXTS, sort, roots, pattern=pat_txt)
                        else:
                            tfiles = []
                        if tfiles:
                            doc = tfiles[idx_val % len(tfiles)] if idx_val >= 0 else None
                            tag = "done" if idx_val >= len(tfiles) else _file_sig(doc)
                            sig_parts.append(f"doc:{len(tfiles)}:{tag}")
                        else:
                            sig_parts.append(f"doc:empty:{_file_sig(target)}:{pat_txt or ''}")
                    elif target.is_file() and target.suffix.lower() in _TEXT_EXTS:
                        lcnt = len(_read_lines_cached(target))
                        tag = "done" if idx_val >= lcnt else _file_sig(target)
                        sig_parts.append(f"line:{lcnt}:{tag}")
                    else:
                        sig_parts.append(f"line:{_file_sig(target)}")
                else:
                    sig_parts.append(f"txt:{state}:{cleaned_txt}")

        return "|".join(sig_parts)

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
        has_fallback_img = fallback_image is not None and torch.is_tensor(fallback_image)
        cleaned_img = _clean_user_path(image_path)
        cleaned_txt = _clean_user_path(text_path)

        if not batch_images and cleaned_img and not has_fallback_img:
            raise ValueError(
                f"[Hshi Batch] batch_images is OFF while image_path={cleaned_img!r} is set "
                "and fallback_image is empty/bypassed. Enable batch_images=True or reconnect LoadImage."
            )

        idx_val = int(index)
        if (batch_images or batch_text) and idx_val < 0:
            raise ValueError(f"[Hshi Batch] index must be >= 0 (got {idx_val}).")

        out_img = (
            fallback_image
            if has_fallback_img
            else torch.zeros((1, 64, 64, 3), dtype=torch.float32)
        )
        out_text = (fallback_text or "").strip() if isinstance(fallback_text, str) else ""
        out_name = ""
        out_idx = 0
        out_total = 0

        named_roots = _get_named_roots()
        roots = [r for _, r in named_roots]
        loaded_img_path: Optional[Path] = None
        status_parts: List[str] = []

        # 1. Validate & collect Image Batch Channel
        img_files: List[Path] = []
        if batch_images:
            base_img, pat_img = _split_path_and_pattern(cleaned_img)
            target, img_state = _resolve_confined_path(base_img, named_roots)
            if img_state != "ok" or target is None:
                _raise_path_error("image_path", cleaned_img, img_state, named_roots)

            if target.is_file() and pat_img is None and target.suffix.lower() in _IMAGE_EXTS:
                img_files = [target]
            elif target.is_dir():
                img_files = _list_by_exts(target, _IMAGE_EXTS, sort, roots, pattern=pat_img)

            if not img_files:
                detail = f"pattern='{pat_img}'" if pat_img else f"extensions={sorted(_IMAGE_EXTS)}"
                _raise_path_error("image_path", cleaned_img, "not_found", named_roots, detail=detail)

        # 2. Validate & collect Text / Prompt Batch Channel
        txt_files: List[Path] = []
        txt_lines: List[str] = []
        txt_line_stem = ""
        if batch_text:
            if text_mode == "match_image_txt":
                if not batch_images:
                    raise ValueError(
                        "[Hshi Batch] text_mode='match_image_txt' requires batch_images=True "
                        "so sidecar .txt files can be matched to the active batch image."
                    )
            elif text_mode == "one_file":
                base_txt, pat_txt = _split_path_and_pattern(cleaned_txt)
                target, txt_state = _resolve_confined_path(base_txt, named_roots)
                if txt_state != "ok" or target is None:
                    _raise_path_error("text_path", cleaned_txt, txt_state, named_roots)

                if target.is_file() and pat_txt is None and target.suffix.lower() not in _TEXT_EXTS:
                    raise ValueError(
                        f"[Hshi Batch] text_path '{target.name}' blocked: only .txt files are allowed."
                    )

                if target.is_file() and pat_txt is None:
                    txt_files = [target]
                elif target.is_dir():
                    txt_files = _list_by_exts(target, _TEXT_EXTS, sort, roots, pattern=pat_txt)

                if not txt_files:
                    detail = f"pattern='{pat_txt}'" if pat_txt else "only .txt files"
                    _raise_path_error("text_path", cleaned_txt, "not_found", named_roots, detail=detail)
            else:
                target, txt_state = _resolve_confined_path(cleaned_txt, named_roots)
                if txt_state != "ok" or target is None:
                    _raise_path_error("text_path", cleaned_txt, txt_state, named_roots)
                if not target.is_file():
                    raise ValueError(
                        f"[Hshi Batch] text_mode='one_line' expects a .txt file, got folder '{cleaned_txt}'. "
                        "Switch text_mode to 'one_file' or pick a .txt file."
                    )
                if target.suffix.lower() not in _TEXT_EXTS:
                    raise ValueError(
                        f"[Hshi Batch] text_path '{target.name}' blocked: only .txt files are allowed."
                    )

                txt_lines = _read_lines_cached(target)
                if not txt_lines:
                    raise ValueError(
                        f"[Hshi Batch] text_path '{target.name}' has no non-empty lines."
                    )
                txt_line_stem = target.stem

        # 3. Auto-stop when batch completes (no silent infinite wrap-around)
        img_total = len(img_files)
        txt_total = (
            len(txt_files)
            if text_mode == "one_file"
            else (len(txt_lines) if text_mode == "one_line" else 0)
        )
        active_totals = [t for t in (img_total, txt_total) if t > 0]
        if active_totals:
            stop_total = max(active_totals)
            if idx_val >= stop_total:
                if img_total > 0 and txt_total > 0:
                    scope = f"{img_total} images / {txt_total} text entries"
                elif img_total > 0:
                    scope = f"{img_total} images"
                else:
                    scope = f"{txt_total} text entries"
                raise ValueError(
                    f"[Hshi Batch] Batch completed: all {scope} processed (index={idx_val}). "
                    "Click Reset on Hshi Batch (or set index=0) to run again."
                )

        # 4. Materialize current image & text
        if img_files:
            img_idx = idx_val % img_total
            loaded_img_path = img_files[img_idx]
            out_img = _load_pil_tensor(loaded_img_path)
            out_name = loaded_img_path.stem
            out_idx = img_idx
            out_total = img_total
            status_parts.append(f"Img {img_idx + 1}/{img_total} · {loaded_img_path.name}")
            print(f"[HshiKoi] Hshi Batch [Image {img_idx + 1}/{img_total}]: {loaded_img_path.name}")

        if batch_text:
            if text_mode == "match_image_txt":
                resolved_sidecar = _resolve_sidecar_txt(loaded_img_path, roots) if loaded_img_path is not None else None
                if resolved_sidecar is not None:
                    out_text = resolved_sidecar.read_text(encoding="utf-8-sig", errors="replace").strip()
                    status_parts.append("Txt: matched")
                else:
                    status_parts.append("Txt: no sidecar")
            elif text_mode == "one_file":
                txt_idx = idx_val % txt_total
                doc_path = txt_files[txt_idx]
                out_text = doc_path.read_text(encoding="utf-8-sig", errors="replace").strip()
                if not out_name:
                    out_name = doc_path.stem
                    out_idx = txt_idx
                    out_total = txt_total
                status_parts.append(f"Doc {txt_idx + 1}/{txt_total} · {doc_path.name}")
                print(f"[HshiKoi] Hshi Batch [Doc {txt_idx + 1}/{txt_total}]: {doc_path.name}")
            else:
                line_idx = idx_val % txt_total
                out_text = txt_lines[line_idx]
                if not out_name:
                    out_name = f"{txt_line_stem}_{line_idx + 1:04d}"
                    out_idx = line_idx
                    out_total = txt_total
                preview = out_text[:34] + ("..." if len(out_text) > 34 else "")
                status_parts.append(f"Line {line_idx + 1}/{txt_total} · {preview}")
                print(f"[HshiKoi] Hshi Batch [Line {line_idx + 1}/{txt_total}]: {out_text[:60]}")

        if not status_parts:
            if cleaned_img or cleaned_txt:
                status_parts.append("Batch OFF (using fallback)")
            else:
                status_parts.append("Passthrough (Single Image / Manual Prompt)")

        return {
            "ui": {"batch_status": [" | ".join(status_parts)]},
            "result": (out_img, out_text, out_name, int(out_idx), int(out_total)),
        }
