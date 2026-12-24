# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

import asyncio
from pathlib import Path

from .hs_civitai import BATCH_MANAGER, fetch_lora_from_civitai
from .hs_catalog import (
    find_lora_preview,
    is_within_lora_dirs,
    list_loras_with_meta,
    resolve_lora_name_and_path,
    resolve_lora_triggers,
    set_custom_triggers,
)

_ALLOWED_PREVIEW_EXTS = {".webp", ".png", ".jpg", ".jpeg"}

_ROUTES_REGISTERED = False


def register_routes() -> bool:
    """Register lightweight REST routes on ComfyUI PromptServer (idempotent)."""
    global _ROUTES_REGISTERED
    if _ROUTES_REGISTERED:
        return True

    try:
        from aiohttp import web  # type: ignore
        from server import PromptServer  # type: ignore
    except ImportError:
        return False

    server_instance = getattr(PromptServer, "instance", None)
    if server_instance is None or not hasattr(server_instance, "routes"):
        return False

    routes = server_instance.routes

    @routes.get("/hshikoi/loras")
    async def hshikoi_list_loras(request: web.Request) -> web.Response:
        loop = asyncio.get_running_loop()
        items = await loop.run_in_executor(None, list_loras_with_meta)
        return web.json_response({"loras": items})

    @routes.get("/hshikoi/lora_preview")
    async def hshikoi_lora_preview(request: web.Request) -> web.StreamResponse:
        raw_name = request.query.get("name", "").strip()
        if not raw_name:
            return web.Response(status=400, text="Missing 'name' parameter")

        matched_name, lora_path = resolve_lora_name_and_path(raw_name)
        if matched_name is None or lora_path is None:
            return web.Response(status=404, text="LoRA not found")

        preview_path = find_lora_preview(lora_path)
        if preview_path is None:
            return web.Response(status=404, text="Preview not found")

        try:
            resolved_preview = preview_path.resolve(strict=True)
            resolved_lora = lora_path.resolve(strict=True)
            if (
                resolved_preview.parent != resolved_lora.parent
                or resolved_preview.suffix.lower() not in _ALLOWED_PREVIEW_EXTS
                or not is_within_lora_dirs(resolved_lora)
                or not is_within_lora_dirs(resolved_preview)
            ):
                return web.Response(status=403, text="Forbidden path")
        except OSError:
            return web.Response(status=404, text="Preview unavailable")

        return web.FileResponse(
            path=Path(resolved_preview),
            headers={"Cache-Control": "public, max-age=300"},
        )

    @routes.post("/hshikoi/lora_meta")
    async def hshikoi_save_lora_meta(request: web.Request) -> web.Response:
        try:
            payload = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "Invalid JSON body"}, status=400)

        if not isinstance(payload, dict):
            return web.json_response({"ok": False, "error": "Expected JSON object"}, status=400)

        raw_name = str(payload.get("name", "")).strip()
        if not raw_name:
            return web.json_response({"ok": False, "error": "Missing 'name'"}, status=400)

        triggers = str(payload.get("triggers", ""))
        reset = bool(payload.get("reset", False))

        matched_name, lora_path = resolve_lora_name_and_path(raw_name)
        canonical_name = matched_name if matched_name is not None else raw_name

        set_custom_triggers(canonical_name, triggers, reset=reset)
        resolved_triggers, source = resolve_lora_triggers(canonical_name, lora_path)

        return web.json_response({
            "ok": True,
            "name": canonical_name,
            "triggers": resolved_triggers,
            "trigger_source": source,
        })

    @routes.post("/hshikoi/civitai_fetch")
    async def hshikoi_civitai_fetch(request: web.Request) -> web.Response:
        try:
            payload = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "Invalid JSON body"}, status=400)

        if not isinstance(payload, dict):
            return web.json_response({"ok": False, "error": "Expected JSON object"}, status=400)

        raw_name = str(payload.get("name", "")).strip()
        if not raw_name:
            return web.json_response({"ok": False, "error": "Missing 'name'"}, status=400)

        overwrite = bool(payload.get("overwrite_preview", True))
        matched_name, lora_path = resolve_lora_name_and_path(raw_name)
        if matched_name is None or lora_path is None or not lora_path.is_file():
            return web.json_response({"ok": False, "error": "LoRA file not found"}, status=404)
        if not is_within_lora_dirs(lora_path):
            return web.json_response({"ok": False, "error": "Forbidden path"}, status=403)

        result = await fetch_lora_from_civitai(
            matched_name,
            lora_path,
            overwrite_preview=overwrite,
        )
        status = 200 if result.get("ok") else 404
        return web.json_response(result, status=status)

    @routes.post("/hshikoi/civitai_batch_start")
    async def hshikoi_civitai_batch_start(request: web.Request) -> web.Response:
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        force_all = bool(payload.get("force_all", False)) if isinstance(payload, dict) else False
        return web.json_response({"ok": True, "status": BATCH_MANAGER.start(force_all=force_all)})

    @routes.get("/hshikoi/civitai_batch_status")
    async def hshikoi_civitai_batch_status(request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "status": BATCH_MANAGER.status()})

    @routes.post("/hshikoi/civitai_batch_cancel")
    async def hshikoi_civitai_batch_cancel(request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "status": BATCH_MANAGER.cancel()})

    @routes.get("/hshikoi/batch_sources")
    async def hshikoi_batch_sources(request: web.Request) -> web.Response:
        from ..hshi_studio.hs_batch import list_batch_sources

        loop = asyncio.get_running_loop()
        payload = await loop.run_in_executor(None, list_batch_sources)
        return web.json_response({"ok": True, **payload})

    _ROUTES_REGISTERED = True
    return True
