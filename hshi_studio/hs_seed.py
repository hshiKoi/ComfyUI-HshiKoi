# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

import random
from typing import Any, Dict

MAX_SEED = 1125899906842624  # 2^50, safe integer in JS and Python


class HshiSeed:
    """Clean seed controller with randomize-each-time (-1), new fixed random, and last-seed recall."""

    CATEGORY = "HshiKoi"
    FUNCTION = "emit"
    RETURN_TYPES = ("INT",)
    RETURN_NAMES = ("seed",)

    @classmethod
    def INPUT_TYPES(cls) -> Dict[str, Any]:
        return {
            "required": {
                "seed": (
                    "INT",
                    {
                        "default": -1,
                        "min": -1,
                        "max": MAX_SEED,
                        "step": 1,
                        "control_after_generate": False,
                    },
                ),
            },
        }

    @classmethod
    def IS_CHANGED(cls, seed: int = -1) -> Any:
        if int(seed) < 0:
            return float("nan")
        return int(seed)

    def emit(self, seed: int = -1) -> Dict[str, Any]:
        val = int(seed)
        if val < 0:
            val = random.randint(0, MAX_SEED)
        return {
            "ui": {"seed": [val]},
            "result": (val,),
        }
