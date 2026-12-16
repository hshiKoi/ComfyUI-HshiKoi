# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Tuple

from ..hshi_kernel.hs_catalog import (
    get_custom_triggers_map,
    normalize_rel_path,
    resolve_lora_name_and_path,
    resolve_lora_triggers,
)
from ..hshi_kernel.hs_meta import record_lora_on_model, set_explicit_lora_hint

try:
    import comfy.sd  # type: ignore
    import comfy.utils  # type: ignore
except ImportError:  # pragma: no cover - headless test fallback
    comfy = None  # type: ignore


def _parse_lora_config(raw: str) -> List[Dict[str, Any]]:
    if not raw or not isinstance(raw, str):
        return []
    try:
        parsed = json.loads(raw)
    except Exception:
        return []
    if not isinstance(parsed, list):
        return []

    entries: List[Dict[str, Any]] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        if not name:
            continue
        on = bool(item.get("on", True))
        use_trigger = bool(item.get("use_trigger", True))

        raw_sm = item.get("strength_model", item.get("strength", 1.0))
        raw_sc = item.get("strength_clip", raw_sm)
        try:
            strength_model = float(raw_sm)
        except (TypeError, ValueError):
            strength_model = 1.0
        try:
            strength_clip = float(raw_sc)
        except (TypeError, ValueError):
            strength_clip = strength_model

        entries.append({
            "on": on,
            "name": name,
            "strength_model": strength_model,
            "strength_clip": strength_clip,
            "use_trigger": use_trigger,
        })
    return entries


def _merge_trigger_phrases(phrases: List[str]) -> str:
    """Deduplicate comma-separated trigger words while preserving order."""
    out: List[str] = []
    seen = set()
    for phrase in phrases:
        for chunk in phrase.split(","):
            token = " ".join(chunk.strip().split())
            if not token:
                continue
            key = token.lower()
            if key not in seen:
                seen.add(key)
                out.append(token)
    return ", ".join(out)


class HshiLoRALoader:
    """Visual multi-LoRA loader with preview cards, positive/negative weights, and trigger output."""

    CATEGORY = "HshiKoi"
    FUNCTION = "apply_loras"
    RETURN_TYPES = ("MODEL", "CLIP", "STRING", "STRING")
    RETURN_NAMES = ("model", "clip", "trigger_words", "summary")

    def __init__(self) -> None:
        self._lora_cache: Dict[str, Any] = {}

    @classmethod
    def INPUT_TYPES(cls) -> Dict[str, Any]:
        return {
            "required": {
                "model": ("MODEL",),
                "lora_config": (
                    "STRING",
                    {
                        "default": "[]",
                        "multiline": False,
                    },
                ),
            },
            "optional": {
                "clip": ("CLIP",),
            },
        }

    def _load_weights(self, path_str: str) -> Any:
        if path_str in self._lora_cache:
            return self._lora_cache[path_str]
        if comfy is None:
            return None
        weights = comfy.utils.load_torch_file(path_str, safe_load=True)
        self._lora_cache[path_str] = weights
        return weights

    def apply_loras(
        self,
        model: Any,
        lora_config: str = "[]",
        clip: Optional[Any] = None,
    ) -> Dict[str, Any]:
        entries = _parse_lora_config(lora_config)
        custom_map = get_custom_triggers_map()

        out_model = model
        out_clip = clip
        trigger_phrases: List[str] = []
        summary_lines: List[str] = []
        missing_names: List[str] = []
        used_paths = set()

        for entry in entries:
            if not entry["on"]:
                continue

            sm = entry["strength_model"]
            sc = entry["strength_clip"] if out_clip is not None else 0.0
            if abs(sm) < 1e-6 and abs(sc) < 1e-6:
                continue

            matched_name, lora_path = resolve_lora_name_and_path(entry["name"])
            if matched_name is None or lora_path is None or not lora_path.is_file():
                missing_names.append(entry["name"])
                print(f"[HshiKoi] Skipping missing LoRA: {entry['name']}")
                continue

            path_str = str(lora_path)
            used_paths.add(path_str)

            if comfy is not None and out_model is not None:
                lora_weights = self._load_weights(path_str)
                set_explicit_lora_hint(path_str)
                try:
                    out_model, out_clip = comfy.sd.load_lora_for_models(
                        out_model,
                        out_clip,
                        lora_weights,
                        sm,
                        sc,
                    )
                finally:
                    set_explicit_lora_hint(None)
                record_lora_on_model(out_model, path_str, sm, sc)

            if entry["use_trigger"]:
                triggers, _ = resolve_lora_triggers(matched_name, lora_path, custom_map)
                if triggers:
                    trigger_phrases.append(triggers)

            short_name = os.path.splitext(os.path.basename(normalize_rel_path(matched_name)))[0]
            if out_clip is not None and abs(sm - sc) > 1e-4:
                summary_lines.append(f"{short_name} (M:{sm:+.2f} C:{sc:+.2f})")
            else:
                summary_lines.append(f"{short_name} ({sm:.2f})")

        # Drop cached weights that are no longer active to prevent RAM bloat
        stale_keys = [k for k in self._lora_cache if k not in used_paths]
        for key in stale_keys:
            self._lora_cache.pop(key, None)

        merged_triggers = _merge_trigger_phrases(trigger_phrases)
        summary_text = ", ".join(summary_lines) if summary_lines else "No active LoRAs"

        return {
            "ui": {
                "missing": missing_names,
                "active_count": [len(summary_lines)],
            },
            "result": (out_model, out_clip, merged_triggers, summary_text),
        }
