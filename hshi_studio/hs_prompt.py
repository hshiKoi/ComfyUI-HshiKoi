# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple

import torch

from ..hshi_kernel.hs_meta import tag_conditioning

_SEP_MAP = {
    "comma_space": ", ",
    "space": " ",
    "newline": "\n",
}

DEFAULT_COMPOSER_CONFIG = json.dumps(
    {
        "use_base": True,
        "use_triggers": True,
        "trigger_position": "after_base",
        "separator": "comma_space",
        "clean_punctuation": True,
        "show_negative": False,
    },
    ensure_ascii=False,
)


def parse_composer_config(raw: Optional[str]) -> Dict[str, Any]:
    defaults = {
        "use_base": True,
        "use_triggers": True,
        "trigger_position": "after_base",
        "separator": "comma_space",
        "clean_punctuation": True,
        "show_negative": False,
    }
    if not raw or not isinstance(raw, str):
        return defaults
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            return defaults
        return {
            "use_base": bool(data.get("use_base", True)),
            "use_triggers": bool(data.get("use_triggers", True)),
            "trigger_position": (
                data.get("trigger_position")
                if data.get("trigger_position") in ("after_base", "prefix", "suffix")
                else "after_base"
            ),
            "separator": (
                data.get("separator")
                if data.get("separator") in _SEP_MAP
                else "comma_space"
            ),
            "clean_punctuation": bool(data.get("clean_punctuation", True)),
            "show_negative": bool(data.get("show_negative", False)),
        }
    except Exception:
        return defaults


def clean_prompt_text(text: str, preserve_newlines: bool = True) -> str:
    """Clean duplicate commas, stray whitespace, and malformed delimiters safely."""
    if not text:
        return ""

    s = text.replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"(?:,\s*){2,}", ", ", s)
    s = re.sub(r"[ \t]+,", ",", s)
    s = re.sub(r",(?=[^\s\n])", ", ", s)
    s = re.sub(r"[ \t]{2,}", " ", s)

    if preserve_newlines:
        lines = [line.strip() for line in s.split("\n")]
        s = "\n".join(lines)
        s = re.sub(r"\n{3,}", "\n\n", s)
    else:
        s = re.sub(r"\s+", " ", s)

    return s.strip(" \t\n,")


def _join_prompt_parts(parts: List[str], sep_mode: str, clean: bool) -> str:
    non_empty = [p.strip() for p in parts if isinstance(p, str) and p.strip()]
    if not non_empty:
        return ""

    sep = _SEP_MAP.get(sep_mode, ", ")
    if sep_mode == "comma_space":
        normalized: List[str] = []
        for idx, part in enumerate(non_empty):
            trimmed = part.strip()
            if idx < len(non_empty) - 1:
                trimmed = trimmed.rstrip(" ,")
            if trimmed:
                normalized.append(trimmed)
        merged = sep.join(normalized)
    else:
        merged = sep.join(non_empty)

    if clean:
        merged = clean_prompt_text(merged, preserve_newlines=(sep_mode == "newline"))
    return merged


def _encode_single(clip: Any, text: str) -> Any:
    tokens = clip.tokenize(text)
    if hasattr(clip, "encode_from_tokens_scheduled"):
        return clip.encode_from_tokens_scheduled(tokens)
    cond, pooled = clip.encode_from_tokens(tokens, return_pooled=True)
    return [[cond, {"pooled_output": pooled}]]


def _zero_conditioning(positive: Any) -> Any:
    negative = []
    for cond_tensor, meta in positive:
        meta_copy = meta.copy() if isinstance(meta, dict) else {}
        pooled_out = meta_copy.get("pooled_output")
        if pooled_out is not None and torch.is_tensor(pooled_out):
            meta_copy["pooled_output"] = torch.zeros_like(pooled_out)
        negative.append([torch.zeros_like(cond_tensor), meta_copy])
    return negative


def _encode_clip_pair(clip: Any, pos_text: str, neg_text: str) -> Tuple[Any, Any]:
    """Encode positive prompt; encode negative if provided, otherwise zero-out conditioning."""
    positive = _encode_single(clip, pos_text)
    if neg_text and neg_text.strip():
        negative = _encode_single(clip, neg_text)
    else:
        negative = _zero_conditioning(positive)
    return positive, negative


class HshiPromptComposer:
    """Clean dual-pane prompt composer with optional negative pane, LoRA triggers, and CLIP encode."""

    CATEGORY = "HshiKoi"
    FUNCTION = "compose"
    RETURN_TYPES = ("STRING", "STRING", "CONDITIONING", "CONDITIONING")
    RETURN_NAMES = ("prompt", "negative_text", "positive", "negative")

    @classmethod
    def INPUT_TYPES(cls) -> Dict[str, Any]:
        return {
            "required": {
                "base_prompt": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": True,
                        "placeholder": "Fixed style / quality / trigger words",
                    },
                ),
                "scene_prompt": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": True,
                        "placeholder": "Scene / subject / composition prompt",
                    },
                ),
            },
            "optional": {
                "negative_prompt": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": True,
                        "placeholder": "Negative prompt (empty = auto zero-out)",
                    },
                ),
                "composer_config": (
                    "STRING",
                    {
                        "default": DEFAULT_COMPOSER_CONFIG,
                        "multiline": False,
                    },
                ),
                "lora_triggers": ("STRING", {"forceInput": True}),
                "scene_input": ("STRING", {"forceInput": True}),
                "negative_input": ("STRING", {"forceInput": True}),
                "clip": ("CLIP",),
            },
        }

    def compose(
        self,
        base_prompt: str = "",
        scene_prompt: str = "",
        negative_prompt: str = "",
        composer_config: str = DEFAULT_COMPOSER_CONFIG,
        lora_triggers: Optional[str] = None,
        scene_input: Optional[str] = None,
        negative_input: Optional[str] = None,
        clip: Optional[Any] = None,
    ) -> Tuple[str, str, Any, Any]:
        cfg = parse_composer_config(composer_config)
        sep_mode = cfg["separator"]
        clean = cfg["clean_punctuation"]

        base = base_prompt.strip() if cfg["use_base"] and base_prompt else ""
        triggers = lora_triggers.strip() if cfg["use_triggers"] and lora_triggers else ""

        scene_parts = [p for p in (scene_prompt, scene_input) if isinstance(p, str) and p.strip()]
        scene = _join_prompt_parts(scene_parts, sep_mode, clean)

        if cfg["trigger_position"] == "prefix":
            ordered = [triggers, base, scene]
        elif cfg["trigger_position"] == "suffix":
            ordered = [base, scene, triggers]
        else:
            ordered = [base, triggers, scene]

        final_prompt = _join_prompt_parts(ordered, sep_mode, clean)

        neg_local = negative_prompt.strip() if cfg["show_negative"] and negative_prompt else ""
        neg_parts = [p for p in (neg_local, negative_input) if isinstance(p, str) and p.strip()]
        final_negative = _join_prompt_parts(neg_parts, "comma_space", clean)

        if clip is not None:
            positive, negative = _encode_clip_pair(clip, final_prompt, final_negative)
            tag_conditioning(positive, final_prompt)
            if final_negative:
                tag_conditioning(negative, final_negative)
            return (final_prompt, final_negative, positive, negative)

        return (final_prompt, final_negative, None, None)
