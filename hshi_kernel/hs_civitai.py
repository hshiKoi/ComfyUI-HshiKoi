# Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0)
from __future__ import annotations

import asyncio
import hashlib
import html
import json
import os
import queue
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from . import hs_catalog as meta_mod

CIVITAI_ENDPOINTS = (
    "https://civitai.com/api/v1/model-versions/by-hash/{sha256}",
    "https://civitai.red/api/v1/model-versions/by-hash/{sha256}",
)

HASH_CACHE_FILE = meta_mod.DATA_DIR / "hash_cache.json"
USER_AGENT = "ComfyUI-HshiKoi/1.0"
VIDEO_EXTS = (".mp4", ".webm", ".mov", ".m4v")
THUMB_WIDTH = 450

_HASH_LOCK = threading.Lock()
_HASH_CACHE: Dict[str, Dict[str, Any]] = {}
_HASH_CACHE_LOADED = False
_INFLIGHT_HASHES: Dict[str, threading.Event] = {}
_PREWARM_QUEUE: "queue.Queue[Path]" = queue.Queue(maxsize=32)
_PREWARM_QUEUED: set = set()
_PREWARM_WORKER_STARTED = False

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_CDN_PARAM_RE = re.compile(r"(?:^|/)(?:original=true|width=\d+|anim=[^/]+|transcode=[^/]+|optimized=[^/]+)(?=/|$)")


def _load_hash_cache_unlocked() -> None:
    global _HASH_CACHE_LOADED
    if _HASH_CACHE_LOADED:
        return
    _HASH_CACHE_LOADED = True
    if not HASH_CACHE_FILE.is_file():
        return
    try:
        with HASH_CACHE_FILE.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            _HASH_CACHE.update({k: v for k, v in data.items() if isinstance(v, dict)})
    except Exception:
        pass


def _save_hash_cache_unlocked() -> None:
    try:
        meta_mod.DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = HASH_CACHE_FILE.with_suffix(".json.tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(_HASH_CACHE, fh, ensure_ascii=False)
        os.replace(tmp, HASH_CACHE_FILE)
    except Exception:
        pass


_HEX_HASH_RE = re.compile(r"^[0-9a-fA-F]{10,64}$")


def _extract_sidecar_hash(path: Path) -> Tuple[str, str]:
    """Fast-read AutoV2 (10-char) or full SHA256 (64-char) from common sidecar files."""
    try:
        expected_parent = path.resolve(strict=True).parent
    except OSError:
        return "", ""
    base = path.with_suffix("")
    json_candidates = (
        Path(f"{base}.civitai.info"),
        Path(f"{base}.metadata.json"),
        Path(f"{base}.cm-info.json"),
    )
    for sp in json_candidates:
        if not sp.is_file():
            continue
        try:
            resolved_sp = sp.resolve(strict=True)
            if resolved_sp.parent != expected_parent:
                continue
            data = json.loads(resolved_sp.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue

        # Direct keys (LoRA Manager / custom sidecars)
        for k in ("sha256", "SHA256"):
            v = data.get(k)
            if isinstance(v, str) and len(v.strip()) == 64 and _HEX_HASH_RE.match(v.strip()):
                full = v.strip().upper()
                return full[:10].lower(), full

        # Civitai version JSON (top-level or nested under civitai/files)
        containers: List[Dict[str, Any]] = [data]
        if isinstance(data.get("civitai"), dict):
            containers.append(data["civitai"])

        for obj in containers:
            files = obj.get("files")
            if isinstance(files, list):
                for fobj in files:
                    if not isinstance(fobj, dict):
                        continue
                    hashes = fobj.get("hashes")
                    if not isinstance(hashes, dict):
                        continue
                    sha = hashes.get("SHA256") or hashes.get("sha256")
                    if isinstance(sha, str) and len(sha.strip()) == 64 and _HEX_HASH_RE.match(sha.strip()):
                        full = sha.strip().upper()
                        return full[:10].lower(), full
                    av2 = hashes.get("AutoV2") or hashes.get("autov2")
                    if isinstance(av2, str) and len(av2.strip()) >= 10 and _HEX_HASH_RE.match(av2.strip()):
                        return av2.strip()[:10].lower(), ""

            hashes = obj.get("hashes")
            if isinstance(hashes, dict):
                sha = hashes.get("SHA256") or hashes.get("sha256")
                if isinstance(sha, str) and len(sha.strip()) == 64 and _HEX_HASH_RE.match(sha.strip()):
                    full = sha.strip().upper()
                    return full[:10].lower(), full
                av2 = hashes.get("AutoV2") or hashes.get("autov2")
                if isinstance(av2, str) and len(av2.strip()) >= 10 and _HEX_HASH_RE.match(av2.strip()):
                    return av2.strip()[:10].lower(), ""

    for sp in (Path(f"{base}.sha256"), Path(f"{path}.sha256")):
        if not sp.is_file():
            continue
        try:
            resolved_sp = sp.resolve(strict=True)
            if resolved_sp.parent != expected_parent:
                continue
            raw = resolved_sp.read_text(encoding="utf-8", errors="ignore").strip()
            token = raw.split()[0] if raw else ""
            if _HEX_HASH_RE.match(token):
                if len(token) == 64:
                    return token[:10].lower(), token.upper()
                return token[:10].lower(), ""
        except Exception:
            continue

    return "", ""


def compute_file_sha256(path: Path) -> str:
    """Stream-compute uppercase SHA256 hash with persistent cache and in-flight deduplication."""
    st = path.stat()
    key = str(path.resolve())
    wait_event: Optional[threading.Event] = None

    while True:
        with _HASH_LOCK:
            _load_hash_cache_unlocked()
            cached = _HASH_CACHE.get(key)
            if (
                cached
                and cached.get("size") == st.st_size
                and cached.get("mtime_ns") == st.st_mtime_ns
                and isinstance(cached.get("sha256"), str)
                and len(cached["sha256"]) == 64
            ):
                return cached["sha256"]
            wait_event = _INFLIGHT_HASHES.get(key)
            if wait_event is None:
                wait_event = threading.Event()
                _INFLIGHT_HASHES[key] = wait_event
                is_owner = True
                break
            is_owner = False
        wait_event.wait()

    try:
        if st.st_size >= 512 * 1024 * 1024:
            print(f"[HshiKoi] Computing SHA256 (one-time cache): {path.name} ...")

        hasher = hashlib.sha256()
        buf = bytearray(16 * 1024 * 1024)
        mv = memoryview(buf)
        with path.open("rb") as fh:
            while True:
                n = fh.readinto(mv)
                if not n:
                    break
                hasher.update(mv[:n])

        digest = hasher.hexdigest().upper()
        with _HASH_LOCK:
            _HASH_CACHE[key] = {
                "size": st.st_size,
                "mtime_ns": st.st_mtime_ns,
                "sha256": digest,
                "autov2": digest[:10].lower(),
            }
            _save_hash_cache_unlocked()
        return digest
    finally:
        if is_owner:
            with _HASH_LOCK:
                ev = _INFLIGHT_HASHES.pop(key, None)
            if ev is not None:
                ev.set()


def _prewarm_worker_loop() -> None:
    while True:
        target = _PREWARM_QUEUE.get()
        key = ""
        try:
            key = str(target.resolve())
            if target.is_file():
                compute_file_sha256(target)
        except Exception:
            pass
        finally:
            if key:
                with _HASH_LOCK:
                    _PREWARM_QUEUED.discard(key)
            _PREWARM_QUEUE.task_done()


def prewarm_autov2_hash_async(path_str: str) -> None:
    """Warm AutoV2 hash in a single background daemon thread while GPU is busy sampling."""
    global _PREWARM_WORKER_STARTED
    if not path_str or not isinstance(path_str, str):
        return
    try:
        p = Path(path_str)
        if not p.is_file():
            return
        st = p.stat()
        key = str(p.resolve())
    except OSError:
        return

    with _HASH_LOCK:
        _load_hash_cache_unlocked()
        cached = _HASH_CACHE.get(key)
        if cached and cached.get("size") == st.st_size and cached.get("mtime_ns") == st.st_mtime_ns:
            if cached.get("autov2") or cached.get("sha256"):
                return
        if key in _INFLIGHT_HASHES or key in _PREWARM_QUEUED:
            return

    av2_side, sha_side = _extract_sidecar_hash(p)
    if av2_side:
        with _HASH_LOCK:
            entry: Dict[str, Any] = {
                "size": st.st_size,
                "mtime_ns": st.st_mtime_ns,
                "autov2": av2_side,
            }
            if sha_side:
                entry["sha256"] = sha_side
            _HASH_CACHE[key] = entry
            _save_hash_cache_unlocked()
        return

    with _HASH_LOCK:
        if key in _INFLIGHT_HASHES or key in _PREWARM_QUEUED:
            return
        if not _PREWARM_WORKER_STARTED:
            worker = threading.Thread(
                target=_prewarm_worker_loop,
                name="HshiKoi-HashPrewarm",
                daemon=True,
            )
            worker.start()
            _PREWARM_WORKER_STARTED = True
        try:
            _PREWARM_QUEUE.put_nowait(p)
            _PREWARM_QUEUED.add(key)
        except queue.Full:
            pass


def resolve_autov2_hash(path: Path, compute_if_missing: bool = True) -> str:
    """Resolve 10-char lowercase Civitai AutoV2 hash (cache -> sidecar -> 8MB stream)."""
    try:
        if not path or not path.is_file():
            return ""
        st = path.stat()
        key = str(path.resolve())
    except OSError:
        return ""

    with _HASH_LOCK:
        _load_hash_cache_unlocked()
        cached = _HASH_CACHE.get(key)
        if cached and cached.get("size") == st.st_size and cached.get("mtime_ns") == st.st_mtime_ns:
            av2 = cached.get("autov2")
            if isinstance(av2, str) and len(av2) == 10:
                return av2.lower()
            sha = cached.get("sha256")
            if isinstance(sha, str) and len(sha) >= 10:
                return sha[:10].lower()

    av2_side, sha_side = _extract_sidecar_hash(path)
    if av2_side:
        with _HASH_LOCK:
            entry: Dict[str, Any] = {
                "size": st.st_size,
                "mtime_ns": st.st_mtime_ns,
                "autov2": av2_side,
            }
            if sha_side:
                entry["sha256"] = sha_side
            _HASH_CACHE[key] = entry
            _save_hash_cache_unlocked()
        return av2_side

    if not compute_if_missing:
        return ""

    try:
        return compute_file_sha256(path)[:10].lower()
    except OSError:
        return ""


def strip_html_summary(raw_html: Any, max_len: int = 500) -> str:
    if not isinstance(raw_html, str) or not raw_html.strip():
        return ""
    text = re.sub(r"<br\s*/?>|</p>|</li>", "\n", raw_html, flags=re.IGNORECASE)
    text = _HTML_TAG_RE.sub(" ", text)
    text = html.unescape(text)
    lines = [" ".join(line.split()) for line in text.splitlines()]
    cleaned = "\n".join(line for line in lines if line)
    if len(cleaned) > max_len:
        return cleaned[: max_len - 3].rstrip() + "..."
    return cleaned


def to_civitai_thumbnail_url(url: str, is_video: bool = False, width: int = THUMB_WIDTH) -> str:
    """Rewrite Civitai CDN image/video URLs to fast ~40KB optimized thumbnails."""
    if not url:
        return url
    try:
        parsed = urlparse(url)
        host = (parsed.netloc or "").lower()
        if "civitai." not in host:
            return url

        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) < 3:
            return url

        # Civitai CDN layout: /<token>/<uuid>/<optional_transform>/<filename>
        token, media_uuid = parts[0], parts[1]
        filename = parts[-1]
        if is_video:
            stem = os.path.splitext(filename)[0] or "preview"
            filename = f"{stem}.jpeg"
            transform = f"anim=false,transcode=true,width={width},optimized=true"
        else:
            transform = f"width={width},optimized=true"

        new_path = f"/{token}/{media_uuid}/{transform}/{filename}"
        return f"{parsed.scheme}://{parsed.netloc}{new_path}"
    except Exception:
        return url


def _pick_preview_candidates(images: Any) -> List[Tuple[str, bool]]:
    """Return ordered list of (url, is_video) preferring still images first, videos as still-frame fallback."""
    if not isinstance(images, list):
        return []

    stills: List[Tuple[str, bool]] = []
    videos: List[Tuple[str, bool]] = []
    for item in images:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url", "")).strip()
        if not url:
            continue
        media_type = str(item.get("type", "image")).lower()
        clean_url = url.split("?", 1)[0].lower()
        is_vid = media_type == "video" or clean_url.endswith(VIDEO_EXTS)
        if is_vid:
            videos.append((url, True))
        else:
            stills.append((url, False))
    return stills + videos


def _ext_from_content_type(content_type: str, url: str) -> str:
    ct = (content_type or "").lower()
    if "webp" in ct:
        return ".webp"
    if "png" in ct:
        return ".png"
    if "jpeg" in ct or "jpg" in ct:
        return ".jpg"
    clean_url = url.split("?", 1)[0].lower()
    for ext in (".webp", ".png", ".jpeg", ".jpg"):
        if clean_url.endswith(ext):
            return ".jpg" if ext == ".jpeg" else ext
    return ".jpg"


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _save_sidecar_civitai_info(lora_path: Path, payload: Dict[str, Any], trained_words: List[str]) -> None:
    info_path = lora_path.parent / f"{lora_path.stem}.civitai.info"
    existing: Dict[str, Any] = {}
    if info_path.is_file():
        try:
            with info_path.open("r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                existing = loaded
        except Exception:
            existing = {}

    merged = dict(existing)
    if payload.get("id") is not None:
        merged["id"] = payload.get("id")
    if payload.get("modelId") is not None:
        merged["modelId"] = payload.get("modelId")
    if payload.get("name"):
        merged["name"] = payload.get("name")
    if isinstance(payload.get("model"), dict):
        merged["model"] = payload["model"]
    if payload.get("baseModel"):
        merged["baseModel"] = payload.get("baseModel")
    if payload.get("description"):
        merged["description"] = payload.get("description")
    if trained_words:
        merged["trainedWords"] = trained_words

    raw = json.dumps(merged, ensure_ascii=False, indent=2).encode("utf-8")
    _atomic_write_bytes(info_path, raw)


def _clean_old_previews(lora_path: Path, keep_path: Path) -> None:
    for suffix in (".preview.webp", ".preview.png", ".preview.jpg", ".preview.jpeg"):
        candidate = lora_path.parent / f"{lora_path.stem}{suffix}"
        if candidate != keep_path and candidate.is_file():
            try:
                candidate.unlink()
            except OSError:
                pass


def _dedupe_words(raw_words: Any) -> List[str]:
    if not isinstance(raw_words, list):
        return []
    out: List[str] = []
    seen = set()
    for item in raw_words:
        if not isinstance(item, str):
            continue
        cleaned = item.strip().strip(",")
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            out.append(cleaned)
    return out


async def _download_fast_preview(
    session: Any,
    candidates: List[Tuple[str, bool]],
) -> Optional[Tuple[bytes, str, str]]:
    """Try fast 450px CDN thumbnail first, then fall back to original image URL if needed."""
    for raw_url, is_vid in candidates[:3]:
        thumb_url = to_civitai_thumbnail_url(raw_url, is_video=is_vid, width=THUMB_WIDTH)
        urls_to_try = [thumb_url]
        if not is_vid and thumb_url != raw_url:
            urls_to_try.append(raw_url)

        for target_url in urls_to_try:
            try:
                async with session.get(target_url, headers={"User-Agent": USER_AGENT}) as resp:
                    if resp.status != 200:
                        continue
                    ct = resp.headers.get("Content-Type", "")
                    if "video" in ct.lower() or "html" in ct.lower():
                        continue
                    data = await resp.read()
                    if data and len(data) > 256:
                        return data, ct, target_url
            except Exception:
                continue
    return None


async def fetch_lora_from_civitai(
    lora_name: str,
    lora_path: Path,
    overwrite_preview: bool = True,
    session: Optional[Any] = None,
) -> Dict[str, Any]:
    """Fetch fast thumbnail preview, trainedWords, and version notes from Civitai by SHA256."""
    import aiohttp  # type: ignore

    loop = asyncio.get_running_loop()
    sha256 = await loop.run_in_executor(None, compute_file_sha256, lora_path)

    owns_session = session is None
    if owns_session:
        timeout = aiohttp.ClientTimeout(total=25, connect=10)
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        session = aiohttp.ClientSession(timeout=timeout, trust_env=True, headers=headers)

    version_data: Optional[Dict[str, Any]] = None
    last_error = "Model version not found on Civitai"
    used_source = ""
    preview_saved = False

    try:
        for template in CIVITAI_ENDPOINTS:
            url = template.format(sha256=sha256)
            try:
                async with session.get(url) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        if isinstance(data, dict) and data.get("id") is not None:
                            version_data = data
                            used_source = "civitai.red" if "civitai.red" in url else "civitai.com"
                            break
                    elif resp.status == 404:
                        last_error = "Hash not indexed on Civitai (private or locally trained LoRA)"
                    elif resp.status == 429:
                        last_error = "Civitai rate limit reached (HTTP 429)"
                    else:
                        last_error = f"Civitai returned HTTP {resp.status}"
            except Exception as exc:
                last_error = f"Network error: {exc}"

        if version_data is None:
            return {"ok": False, "sha256": sha256, "error": last_error}

        trained_words = _dedupe_words(version_data.get("trainedWords"))
        triggers_text = ", ".join(trained_words)

        existing_preview = meta_mod.find_lora_preview(lora_path)
        candidates = _pick_preview_candidates(version_data.get("images"))

        if candidates and (overwrite_preview or existing_preview is None):
            downloaded = await _download_fast_preview(session, candidates)
            if downloaded is not None:
                img_bytes, ct, used_url = downloaded
                ext = _ext_from_content_type(ct, used_url)
                target_preview = lora_path.parent / f"{lora_path.stem}.preview{ext}"
                await loop.run_in_executor(None, _atomic_write_bytes, target_preview, img_bytes)
                await loop.run_in_executor(None, _clean_old_previews, lora_path, target_preview)
                preview_saved = True
    finally:
        if owns_session:
            await session.close()

    await loop.run_in_executor(None, _save_sidecar_civitai_info, lora_path, version_data, trained_words)
    with meta_mod._AUTO_CACHE_LOCK:
        meta_mod._AUTO_TRIGGER_CACHE.pop(str(lora_path), None)

    resolved_triggers, source = meta_mod.resolve_lora_triggers(lora_name, lora_path)
    notes = strip_html_summary(version_data.get("description")) or strip_html_summary(
        (version_data.get("model") or {}).get("description")
    )

    return {
        "ok": True,
        "sha256": sha256,
        "source": used_source,
        "model_name": (version_data.get("model") or {}).get("name", ""),
        "base_model": version_data.get("baseModel", ""),
        "notes": notes,
        "fetched_triggers": triggers_text,
        "triggers": resolved_triggers or triggers_text,
        "trigger_source": source,
        "preview_saved": preview_saved,
        "has_preview": meta_mod.find_lora_preview(lora_path) is not None,
    }


class BatchFetchManager:
    """Async background batch fetcher for missing LoRA previews and triggers."""

    def __init__(self) -> None:
        self._task: Optional[asyncio.Task] = None
        self._cancel_requested = False
        self._state: Dict[str, Any] = {
            "running": False,
            "total": 0,
            "done": 0,
            "succeeded": 0,
            "failed": 0,
            "current": "",
            "message": "Idle",
        }

    def status(self) -> Dict[str, Any]:
        return dict(self._state)

    def cancel(self) -> Dict[str, Any]:
        if self._state.get("running"):
            self._cancel_requested = True
            self._state["message"] = "Cancelling..."
        return self.status()

    def start(self, force_all: bool = False) -> Dict[str, Any]:
        if self._task is not None and not self._task.done():
            return self.status()

        catalog = meta_mod.list_loras_with_meta()
        targets: List[Tuple[str, Path, bool]] = []
        for item in catalog:
            needs_preview = not bool(item.get("has_preview"))
            needs_triggers = not bool(item.get("triggers")) and item.get("trigger_source") == "none"
            if not force_all and not needs_preview and not needs_triggers:
                continue
            _, lora_path = meta_mod.resolve_lora_name_and_path(item["name"])
            if lora_path is not None and lora_path.is_file():
                targets.append((item["name"], lora_path, force_all or needs_preview))

        if not targets:
            self._state = {
                "running": False,
                "total": 0,
                "done": 0,
                "succeeded": 0,
                "failed": 0,
                "current": "",
                "message": "All LoRAs already have previews and metadata.",
            }
            return self.status()

        self._cancel_requested = False
        self._state = {
            "running": True,
            "total": len(targets),
            "done": 0,
            "succeeded": 0,
            "failed": 0,
            "current": "",
            "message": f"Syncing {len(targets)} LoRA(s)...",
        }
        loop = asyncio.get_running_loop()
        self._task = loop.create_task(self._run(targets))
        return self.status()

    async def _run(self, targets: List[Tuple[str, Path, bool]]) -> None:
        import aiohttp  # type: ignore

        timeout = aiohttp.ClientTimeout(total=25, connect=10)
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        sem = asyncio.Semaphore(3)

        async with aiohttp.ClientSession(timeout=timeout, trust_env=True, headers=headers) as session:
            async def worker(name: str, path: Path, overwrite_prev: bool) -> None:
                if self._cancel_requested:
                    return
                async with sem:
                    if self._cancel_requested:
                        return
                    self._state["current"] = path.stem
                    try:
                        res = await fetch_lora_from_civitai(
                            name,
                            path,
                            overwrite_preview=overwrite_prev,
                            session=session,
                        )
                        if res.get("ok"):
                            self._state["succeeded"] += 1
                        else:
                            self._state["failed"] += 1
                    except Exception:
                        self._state["failed"] += 1
                    finally:
                        self._state["done"] += 1

            await asyncio.gather(*(worker(n, p, ov) for n, p, ov in targets))

        self._state["running"] = False
        self._state["current"] = ""
        if self._cancel_requested:
            self._state["message"] = (
                f"Cancelled ({self._state['succeeded']} synced, {self._state['failed']} skipped)"
            )
        else:
            self._state["message"] = (
                f"Done: {self._state['succeeded']} synced, {self._state['failed']} not on Civitai"
            )


BATCH_MANAGER = BatchFetchManager()
