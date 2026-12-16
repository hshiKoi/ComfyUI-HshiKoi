# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

from .hshi_kernel.hs_gateway import register_routes
from .hshi_kernel.hs_meta import install_meta_hooks
from .hshi_studio import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS

WEB_DIRECTORY = "./hshi_surface"

try:
    register_routes()
except Exception as exc:
    print(f"[HshiKoi] Route registration skipped: {exc}")

try:
    install_meta_hooks()
except Exception as exc:
    print(f"[HshiKoi] Metadata hook setup skipped: {exc}")

__all__ = [
    "NODE_CLASS_MAPPINGS",
    "NODE_DISPLAY_NAME_MAPPINGS",
    "WEB_DIRECTORY",
]
