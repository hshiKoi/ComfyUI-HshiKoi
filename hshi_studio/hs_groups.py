# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

from typing import Any, Dict, Tuple


class HshiGroupSwitch:
    """Canvas group controller supporting Mute/Bypass, title filters, and exclusive single-select."""

    CATEGORY = "HshiKoi"
    FUNCTION = "noop"
    OUTPUT_NODE = False
    RETURN_TYPES = ()
    RETURN_NAMES = ()

    @classmethod
    def INPUT_TYPES(cls) -> Dict[str, Any]:
        return {
            "required": {},
            "optional": {
                "switch_config": (
                    "STRING",
                    {
                        "default": '{"action":"mute","exclusive":false,"filter":""}',
                        "multiline": False,
                    },
                ),
            },
        }

    def noop(self, switch_config: str = "{}") -> Tuple[()]:
        return ()
