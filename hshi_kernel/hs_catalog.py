# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

import html
import json
import os
import re
import struct
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import folder_paths  # type: ignore
except ImportError:  # pragma: no cover - headless test fallback
    folder_paths = None  # type: ignore


PLUGIN_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PLUGIN_ROOT / "data"
META_FILE = DATA_DIR / "lora_meta.json"
META_SCHEMA_VERSION = 1

PREVIEW_SUFFIXES = (
    ".preview.webp",
    ".preview.png",
    ".preview.jpg",
    ".preview.jpeg",
    ".webp",
    ".png",
    ".jpg",
    ".jpeg",
)

MAX_SAFETENSORS_HEADER_BYTES = 32 * 1024 * 1024
MAX_SIDECAR_JSON_BYTES = 2 * 1024 * 1024

_STORE_LOCK = threading.Lock()
_AUTO_CACHE_LOCK = threading.Lock()
_AUTO_TRIGGER_CACHE: Dict[str, Tuple[int, str, str, str, str]] = {}
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def normalize_rel_path(name: str) -> str:
    """Normalize LoRA relative path for cross-platform dictionary matching."""
    return name.replace("\\", "/").strip()


def _clean_notes(raw: Any, max_len: int = 360) -> str:
    if not isinstance(raw, str) or not raw.strip():
        return ""
    text = re.sub(r"<br\s*/?>|</p>|</li>", "\n", raw, flags=re.IGNORECASE)
    text = _HTML_TAG_RE.sub(" ", text)
    text = html.unescape(text)
    lines = [" ".join(line.split()) for line in text.splitlines()]
    cleaned = "\n".join(line for line in lines if line)
    if len(cleaned) > max_len:
        return cleaned[: max_len - 3].rstrip() + "..."
    return cleaned


def _load_meta_store() -> Dict[str, Any]:
    if not META_FILE.is_file():
        return {"schema_version": META_SCHEMA_VERSION, "loras": {}}
    try:
        with META_FILE.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return {"schema_version": META_SCHEMA_VERSION, "loras": {}}
        loras = data.get("loras")
        if not isinstance(loras, dict):
            loras = {}
        return {
            "schema_version": int(data.get("schema_version", META_SCHEMA_VERSION)),
            "loras": loras,
        }
    except Exception:
        return {"schema_version": META_SCHEMA_VERSION, "loras": {}}


def _save_meta_store(data: Dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = META_FILE.with_suffix(".json.tmp")
    bak_path = META_FILE.with_suffix(".json.bak")

    payload = {
        "schema_version": META_SCHEMA_VERSION,
        "loras": data.get("loras", {}),
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)

    with tmp_path.open("w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())

    if META_FILE.is_file():
        try:
            os.replace(META_FILE, bak_path)
        except OSError:
            pass
    os.replace(tmp_path, META_FILE)


def get_custom_triggers_map() -> Dict[str, Dict[str, Any]]:
    with _STORE_LOCK:
        store = _load_meta_store()
        return dict(store.get("loras", {}))


def set_custom_triggers(lora_name: str, triggers: str, reset: bool = False) -> Dict[str, Any]:
    key = normalize_rel_path(lora_name)
    cleaned = triggers.strip()
    with _STORE_LOCK:
        store = _load_meta_store()
        loras = store.setdefault("loras", {})
        if reset:
            loras.pop(key, None)
        else:
            loras[key] = {
                "triggers": cleaned,
                "override": True,
            }
        _save_meta_store(store)
    return store


def list_registered_loras() -> List[str]:
    if folder_paths is None:
        return []
    try:
        items = folder_paths.get_filename_list("loras")
        return list(items) if items else []
    except Exception:
        return []


def is_within_lora_dirs(path: Optional[Path]) -> bool:
    """Return True only if path resolves strictly inside a registered ComfyUI loras directory."""
    if path is None or folder_paths is None:
        return False
    try:
        resolved = path.resolve(strict=True)
        roots = folder_paths.get_folder_paths("loras") or []
    except Exception:
        return False
    for root_str in roots:
        try:
            root = Path(root_str).resolve()
            if resolved.is_relative_to(root):
                return True
        except Exception:
            continue
    return False


def resolve_lora_name_and_path(requested_name: str) -> Tuple[Optional[str], Optional[Path]]:
    """Safely resolve a LoRA relative name against ComfyUI's registered loras folder."""
    if not requested_name or folder_paths is None:
        return None, None

    registered = list_registered_loras()
    if requested_name in registered:
        full = folder_paths.get_full_path("loras", requested_name)
        return requested_name, Path(full) if full else None

    target_norm = normalize_rel_path(requested_name)
    target_lower = target_norm.lower()
    for item in registered:
        item_norm = normalize_rel_path(item)
        if item_norm == target_norm or item_norm.lower() == target_lower:
            full = folder_paths.get_full_path("loras", item)
            return item, Path(full) if full else None

    req_base = os.path.basename(target_norm).lower()
    matches = [
        item for item in registered
        if os.path.basename(normalize_rel_path(item)).lower() == req_base
    ]
    if len(matches) == 1:
        full = folder_paths.get_full_path("loras", matches[0])
        return matches[0], Path(full) if full else None

    return None, None


def find_lora_preview(lora_path: Optional[Path]) -> Optional[Path]:
    """Locate sidecar preview image next to a LoRA file."""
    if lora_path is None or not lora_path.is_file():
        return None
    parent = lora_path.parent
    stem = lora_path.stem
    for suffix in PREVIEW_SUFFIXES:
        candidate = parent / f"{stem}{suffix}"
        if candidate.is_file():
            return candidate
    return None


def _coerce_trigger_value(raw: Any) -> str:
    if isinstance(raw, str):
        return raw.strip()
    if isinstance(raw, list):
        parts: List[str] = []
        seen = set()
        for item in raw:
            if not isinstance(item, str):
                continue
            cleaned = item.strip().strip(",")
            if cleaned and cleaned.lower() not in seen:
                seen.add(cleaned.lower())
                parts.append(cleaned)
        return ", ".join(parts)
    return ""


def _read_sidecar_info(lora_path: Path) -> Tuple[str, str, str]:
    """Return (triggers, base_model, notes) from sidecar JSON files."""
    parent = lora_path.parent
    stem = lora_path.stem
    candidates = (
        parent / f"{stem}.metadata.json",
        parent / f"{stem}.civitai.info",
        parent / f"{stem}.json",
    )
    triggers = ""
    base_model = ""
    notes = ""

    try:
        lora_parent = lora_path.resolve(strict=True).parent
    except OSError:
        return triggers, base_model, notes

    for path in candidates:
        if not path.is_file():
            continue
        try:
            resolved_path = path.resolve(strict=True)
            if resolved_path.parent != lora_parent:
                continue
            if resolved_path.stat().st_size > MAX_SIDECAR_JSON_BYTES:
                continue
            with resolved_path.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                continue

            civitai = data.get("civitai") if isinstance(data.get("civitai"), dict) else None
            if not base_model:
                base_model = str(
                    data.get("baseModel")
                    or data.get("base_model")
                    or (civitai.get("baseModel") if civitai else "")
                    or ""
                ).strip()

            if not notes:
                raw_desc = (
                    data.get("description")
                    or data.get("notes")
                    or (civitai.get("description") if civitai else "")
                    or (data.get("model", {}).get("description") if isinstance(data.get("model"), dict) else "")
                )
                notes = _clean_notes(raw_desc)

            if not triggers:
                if civitai is not None:
                    triggers = _coerce_trigger_value(civitai.get("trainedWords"))
                if not triggers:
                    for key in ("trainedWords", "trigger_words", "activation text", "triggers"):
                        val = _coerce_trigger_value(data.get(key))
                        if val:
                            triggers = val
                            break
        except Exception:
            continue

    return triggers, base_model, notes


def read_safetensors_metadata(lora_path: Path) -> Dict[str, Any]:
    """Read ONLY the JSON header of a .safetensors file without loading tensor weights."""
    if lora_path.suffix.lower() != ".safetensors" or not lora_path.is_file():
        return {}
    try:
        with lora_path.open("rb") as fh:
            len_bytes = fh.read(8)
            if len(len_bytes) != 8:
                return {}
            header_len = struct.unpack("<Q", len_bytes)[0]
            if header_len == 0 or header_len > MAX_SAFETENSORS_HEADER_BYTES:
                return {}
            header_raw = fh.read(header_len)
            if len(header_raw) != header_len:
                return {}
        header = json.loads(header_raw.decode("utf-8"))
        meta = header.get("__metadata__")
        return meta if isinstance(meta, dict) else {}
    except Exception:
        return {}


def _extract_triggers_from_safetensors(lora_path: Path) -> str:
    meta = read_safetensors_metadata(lora_path)
    if not meta:
        return ""

    for key in (
        "modelspec.trigger_phrase",
        "ss_trigger_word",
        "trigger_words",
        "activation_text",
        "trigger_word",
    ):
        val = meta.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()

    raw_freq = meta.get("ss_tag_frequency")
    if isinstance(raw_freq, str) and raw_freq.strip():
        try:
            freq_obj = json.loads(raw_freq)
        except Exception:
            return ""
    elif isinstance(raw_freq, dict):
        freq_obj = raw_freq
    else:
        return ""

    if not isinstance(freq_obj, dict):
        return ""

    counts: Dict[str, int] = {}
    for _, tag_map in freq_obj.items():
        if not isinstance(tag_map, dict):
            continue
        for tag, count in tag_map.items():
            if not isinstance(tag, str):
                continue
            cleaned = tag.strip()
            if len(cleaned) < 2:
                continue
            try:
                c = int(count)
            except (TypeError, ValueError):
                continue
            if c > 0:
                counts[cleaned] = counts.get(cleaned, 0) + c

    if not counts:
        return ""

    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], len(kv[0])))
    top_count = ranked[0][1]
    threshold = max(1, int(top_count * 0.65))
    selected = [tag for tag, cnt in ranked[:5] if cnt >= threshold]
    return ", ".join(selected)


def _get_auto_info_cached(lora_path: Optional[Path]) -> Tuple[str, str, str, str]:
    """Return (triggers, source, base_model, notes)."""
    if lora_path is None or not lora_path.is_file():
        return "", "none", "", ""

    cache_key = str(lora_path)
    try:
        mtime_ns = lora_path.stat().st_mtime_ns
    except OSError:
        mtime_ns = 0

    with _AUTO_CACHE_LOCK:
        cached = _AUTO_TRIGGER_CACHE.get(cache_key)
        if cached is not None and cached[0] == mtime_ns:
            return cached[1], cached[2], cached[3], cached[4]

    sidecar_trig, base_model, notes = _read_sidecar_info(lora_path)
    if sidecar_trig:
        result = (sidecar_trig, "sidecar", base_model, notes)
    else:
        st_triggers = _extract_triggers_from_safetensors(lora_path)
        result = (
            (st_triggers, "safetensors", base_model, notes)
            if st_triggers
            else ("", "none", base_model, notes)
        )

    with _AUTO_CACHE_LOCK:
        _AUTO_TRIGGER_CACHE[cache_key] = (mtime_ns, result[0], result[1], result[2], result[3])
    return result


def resolve_lora_triggers(
    lora_name: str,
    lora_path: Optional[Path] = None,
    custom_map: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Tuple[str, str]:
    """
    Three-tier trigger word resolution:
    1. User custom override saved in data/lora_meta.json
    2. Sidecar .metadata.json / .civitai.info / .json
    3. Fast header-only .safetensors metadata scan
    """
    norm_key = normalize_rel_path(lora_name)
    store_map = custom_map if custom_map is not None else get_custom_triggers_map()

    entry = store_map.get(norm_key)
    if isinstance(entry, dict) and entry.get("override"):
        return str(entry.get("triggers", "")).strip(), "custom"

    if lora_path is None:
        _, lora_path = resolve_lora_name_and_path(lora_name)

    triggers, source, _, _ = _get_auto_info_cached(lora_path)
    return triggers, source


def list_loras_with_meta() -> List[Dict[str, Any]]:
    """Build catalog of installed LoRAs with preview flags, triggers, base model, and notes."""
    registered = list_registered_loras()
    custom_map = get_custom_triggers_map()
    items: List[Dict[str, Any]] = []

    for raw_name in registered:
        norm = normalize_rel_path(raw_name)
        folder = os.path.dirname(norm)
        display_name = os.path.splitext(os.path.basename(norm))[0]

        full_str = folder_paths.get_full_path("loras", raw_name) if folder_paths is not None else None
        full_path = Path(full_str) if full_str else None
        preview_path = find_lora_preview(full_path)

        auto_trig, auto_src, base_model, notes = _get_auto_info_cached(full_path)
        entry = custom_map.get(norm)
        if isinstance(entry, dict) and entry.get("override"):
            triggers = str(entry.get("triggers", "")).strip()
            source = "custom"
        else:
            triggers = auto_trig
            source = auto_src

        items.append({
            "name": raw_name,
            "norm_name": norm,
            "display_name": display_name,
            "folder": folder,
            "has_preview": preview_path is not None,
            "triggers": triggers,
            "trigger_source": source,
            "base_model": base_model,
            "notes": notes,
        })

    items.sort(key=lambda item: (item["folder"].lower(), item["display_name"].lower()))
    return items
