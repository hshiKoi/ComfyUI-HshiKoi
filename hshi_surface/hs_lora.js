/* Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0) */
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const CSS_ID = "hshikoi-lumen-style";
const NODE_CLASS = "HshiLoRALoader";
const PREFS_KEY = "hshikoi_lora_prefs_v1";
const MODAL_SIZE_KEY = "hshikoi_modal_size_v1";
const PAGE_SIZE = 48;

const ASPECT_MAP = {
  "3:4": "3 / 4",
  "2:3": "2 / 3",
  "1:1": "1 / 1",
  "4:3": "4 / 3",
  "16:9": "16 / 9",
};

const QUICK_ASPECTS = ["3:4", "2:3", "1:1", "4:3"];

const uiPrefs = loadPrefs();

function loadPrefs() {
  const defaults = { aspect: "3:4", cardWidth: 156, fit: "cover" };
  try {
    const raw = window.localStorage.getItem(PREFS_KEY);
    if (!raw) return defaults;
    const parsed = JSON.parse(raw);
    return {
      aspect: ASPECT_MAP[parsed?.aspect] ? parsed.aspect : defaults.aspect,
      cardWidth: Number.isFinite(Number(parsed?.cardWidth))
        ? Math.max(105, Math.min(320, Number(parsed.cardWidth)))
        : defaults.cardWidth,
      fit: parsed?.fit === "contain" ? "contain" : "cover",
    };
  } catch {
    return defaults;
  }
}

function savePrefs() {
  try {
    window.localStorage.setItem(PREFS_KEY, JSON.stringify(uiPrefs));
  } catch {
    // Ignore storage quota errors
  }
}

function loadModalSize() {
  try {
    const raw = window.localStorage.getItem(MODAL_SIZE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    const w = Number(parsed?.w);
    const h = Number(parsed?.h);
    if (Number.isFinite(w) && Number.isFinite(h)) {
      return {
        w: Math.max(520, Math.min(Math.round(window.innerWidth * 0.94), w)),
        h: Math.max(380, Math.min(Math.round(window.innerHeight * 0.9), h)),
      };
    }
  } catch {
    // Ignore
  }
  return null;
}

function saveModalSize(w, h) {
  try {
    window.localStorage.setItem(
      MODAL_SIZE_KEY,
      JSON.stringify({ w: Math.round(w), h: Math.round(h) })
    );
  } catch {
    // Ignore
  }
}

function applyPrefsToOverlay(el) {
  if (!el) return;
  el.style.setProperty("--hk-card-aspect", ASPECT_MAP[uiPrefs.aspect] || "3 / 4");
  el.style.setProperty("--hk-card-min-w", `${uiPrefs.cardWidth}px`);
  el.style.setProperty("--hk-card-fit", uiPrefs.fit);
  if (typeof el._hkSyncGridCols === "function") {
    el._hkSyncGridCols();
  }
}

function syncAllOpenOverlays() {
  document.querySelectorAll(".hk-overlay").forEach((el) => applyPrefsToOverlay(el));
}

function syncComfySetting(id, value) {
  try {
    app.extensionManager?.setting?.set?.(id, value);
  } catch {
    try {
      app.ui?.settings?.setSettingValue?.(id, value);
    } catch {
      // Ignore
    }
  }
}

function ensureStylesheet() {
  if (document.getElementById(CSS_ID)) return;
  const link = document.createElement("link");
  link.id = CSS_ID;
  link.rel = "stylesheet";
  link.href = new URL("./surface.css", import.meta.url).href;
  document.head.appendChild(link);
}

let toastEl = null;
let toastTimer = null;

function showToast(message) {
  ensureStylesheet();
  if (!toastEl) {
    toastEl = document.createElement("div");
    toastEl.className = "hk-toast";
    document.body.appendChild(toastEl);
  }
  toastEl.textContent = message;
  toastEl.classList.add("is-visible");
  if (toastTimer) window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    toastEl?.classList.remove("is-visible");
  }, 2000);
}

async function copyText(text, label = "Copied") {
  const clean = String(text || "").trim();
  if (!clean) return false;
  try {
    await navigator.clipboard.writeText(clean);
    showToast(label);
    return true;
  } catch {
    const ta = document.createElement("textarea");
    ta.value = clean;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try {
      document.execCommand("copy");
      showToast(label);
      return true;
    } catch {
      return false;
    } finally {
      ta.remove();
    }
  }
}

const ICONS = {
  grip: `<svg width="10" height="14" viewBox="0 0 10 14" fill="currentColor"><circle cx="3" cy="3" r="1.1"/><circle cx="7" cy="3" r="1.1"/><circle cx="3" cy="7" r="1.1"/><circle cx="7" cy="7" r="1.1"/><circle cx="3" cy="11" r="1.1"/><circle cx="7" cy="11" r="1.1"/></svg>`,
  tag: `<svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 8.2V3.5a1 1 0 0 1 1-1h4.7a1 1 0 0 1 .7.3l4.6 4.6a1 1 0 0 1 0 1.4l-4.7 4.7a1 1 0 0 1-1.4 0L2.8 8.9a1 1 0 0 1-.3-.7z"/><circle cx="5.5" cy="5.5" r="0.9" fill="currentColor" stroke="none"/></svg>`,
  close: `<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M4 4l8 8M12 4l-8 8"/></svg>`,
  refresh: `<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M13.5 8a5.5 5.5 0 1 1-1.4-3.7"/><path d="M13.5 2.5v2.8h-2.8"/></svg>`,
  plus: `<svg width="11" height="11" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M8 3v10M3 8h10"/></svg>`,
  cloud: `<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 12h7a2.8 2.8 0 0 0 .4-5.57A4.2 4.2 0 0 0 3.7 5.6 2.6 2.6 0 0 0 4.5 12z"/><path d="M8 6.5v4m0 0-1.6-1.6M8 10.5l1.6-1.6"/></svg>`,
  spinner: `<svg class="hk-spin" width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M13.5 8a5.5 5.5 0 1 1-1.6-3.9"/></svg>`,
};

const catalogState = {
  items: [],
  byNorm: new Map(),
  byBase: new Map(),
  previewStamp: new Map(),
  globalStamp: 0,
  loaded: false,
  loadingPromise: null,
};

function normalizePath(name) {
  return String(name || "").replace(/\\/g, "/").trim();
}

function baseName(name) {
  const norm = normalizePath(name);
  const idx = norm.lastIndexOf("/");
  return idx >= 0 ? norm.slice(idx + 1) : norm;
}

function stripExt(name) {
  const base = baseName(name);
  const dot = base.lastIndexOf(".");
  return dot > 0 ? base.slice(0, dot) : base;
}

function makeMonogram(name) {
  const stem = stripExt(name).replace(/[^A-Za-z0-9\u4e00-\u9fa5]+/g, " ").trim();
  if (!stem) return "LR";
  const words = stem.split(/\s+/);
  if (words.length >= 2) {
    return (words[0][0] + words[1][0]).toUpperCase();
  }
  return stem.slice(0, 2).toUpperCase();
}

function previewUrl(name) {
  const normKey = normalizePath(name).toLowerCase();
  const stamp = catalogState.previewStamp.get(normKey) || catalogState.globalStamp;
  const q = `name=${encodeURIComponent(name)}${stamp ? `&v=${stamp}` : ""}`;
  return api.apiURL(`/hshikoi/lora_preview?${q}`);
}

function bumpPreviewStamp(name) {
  catalogState.previewStamp.set(normalizePath(name).toLowerCase(), Date.now());
}

function bumpAllPreviewStamps() {
  catalogState.globalStamp = Date.now();
}

function findCatalogMeta(name) {
  const norm = normalizePath(name).toLowerCase();
  if (catalogState.byNorm.has(norm)) return catalogState.byNorm.get(norm);
  const base = baseName(name).toLowerCase();
  return catalogState.byBase.get(base) || null;
}

async function fetchCatalog(force = false) {
  if (catalogState.loaded && !force) return catalogState.items;
  if (catalogState.loadingPromise && !force) return catalogState.loadingPromise;

  catalogState.loadingPromise = (async () => {
    try {
      const resp = await api.fetchApi("/hshikoi/loras");
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      const items = Array.isArray(data.loras) ? data.loras : [];

      catalogState.items = items;
      catalogState.byNorm.clear();
      catalogState.byBase.clear();
      for (const item of items) {
        catalogState.byNorm.set(normalizePath(item.name).toLowerCase(), item);
        const bKey = baseName(item.name).toLowerCase();
        if (!catalogState.byBase.has(bKey)) {
          catalogState.byBase.set(bKey, item);
        }
      }
      catalogState.loaded = true;
      return items;
    } catch (err) {
      console.warn("[HshiKoi] Failed to load LoRA catalog:", err);
      return catalogState.items;
    } finally {
      catalogState.loadingPromise = null;
    }
  })();

  return catalogState.loadingPromise;
}

async function requestCivitaiFetch(loraName, overwritePreview = true) {
  const resp = await api.fetchApi("/hshikoi/civitai_fetch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name: loraName,
      overwrite_preview: overwritePreview,
    }),
  });
  const data = await resp.json().catch(() => ({ ok: false, error: `HTTP ${resp.status}` }));
  if (data.ok) {
    bumpPreviewStamp(loraName);
    await fetchCatalog(true);
  }
  return data;
}

// ---------- Shared Floating Context Menu (Right-click on Gallery Card) ----------

let activeCtxMenu = null;

function closeContextMenu() {
  if (!activeCtxMenu) return;
  activeCtxMenu.cleanup();
  activeCtxMenu = null;
}

function openContextMenu(clientX, clientY, actions) {
  closeContextMenu();
  ensureStylesheet();

  const menu = document.createElement("div");
  menu.className = "hk-ctx-menu";

  for (const act of actions) {
    if (act === null) {
      const sep = document.createElement("div");
      sep.className = "hk-ctx-sep";
      menu.appendChild(sep);
      continue;
    }
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "hk-ctx-item";
    btn.textContent = act.label;
    btn.disabled = Boolean(act.disabled);
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      closeContextMenu();
      act.onClick?.();
    });
    menu.appendChild(btn);
  }

  document.body.appendChild(menu);

  const rect = menu.getBoundingClientRect();
  const margin = 8;
  const left = Math.min(window.innerWidth - rect.width - margin, Math.max(margin, clientX));
  const top = Math.min(window.innerHeight - rect.height - margin, Math.max(margin, clientY));
  menu.style.left = `${left}px`;
  menu.style.top = `${top}px`;

  const onDown = (ev) => {
    if (!menu.contains(ev.target)) closeContextMenu();
  };
  const onKey = (ev) => {
    if (ev.key === "Escape") closeContextMenu();
  };
  const onScroll = () => closeContextMenu();

  window.addEventListener("mousedown", onDown, true);
  window.addEventListener("keydown", onKey, true);
  window.addEventListener("wheel", onScroll, { passive: true, capture: true });

  activeCtxMenu = {
    el: menu,
    cleanup: () => {
      window.removeEventListener("mousedown", onDown, true);
      window.removeEventListener("keydown", onKey, true);
      window.removeEventListener("wheel", onScroll, true);
      menu.remove();
    },
  };
}

// ---------- Shared Floating Preview Popover ----------

let previewPopEl = null;

function getPreviewPop() {
  if (previewPopEl) return previewPopEl;
  const el = document.createElement("div");
  el.className = "hk-preview-pop";
  el.innerHTML = `<img alt="" /><div class="hk-preview-caption"></div><div class="hk-preview-triggers"></div>`;
  document.body.appendChild(el);
  previewPopEl = el;
  return el;
}

function showFloatingPreview(anchorEl, title, triggers, imgSrc) {
  if (!imgSrc) return;
  const pop = getPreviewPop();
  const img = pop.querySelector("img");
  const cap = pop.querySelector(".hk-preview-caption");
  const trig = pop.querySelector(".hk-preview-triggers");

  img.src = imgSrc;
  cap.textContent = title;
  trig.textContent = triggers || "";
  trig.style.display = triggers ? "" : "none";

  const rect = anchorEl.getBoundingClientRect();
  const popWidth = 248;
  const margin = 10;
  let left = rect.right + margin;
  if (left + popWidth > window.innerWidth - margin) {
    left = Math.max(margin, rect.left - popWidth - margin);
  }
  const top = Math.max(margin, Math.min(window.innerHeight - 380, rect.top - 12));

  pop.style.left = `${left}px`;
  pop.style.top = `${top}px`;
  pop.classList.add("is-visible");
}

function hideFloatingPreview() {
  if (previewPopEl) {
    previewPopEl.classList.remove("is-visible");
  }
}

// ---------- Draggable & Resizable Modal Shell ----------

function openModal(contentEl, options = {}) {
  const { small = false, draggable = false, resizable = false, onClose = null } = options;
  hideFloatingPreview();
  closeContextMenu();

  const overlay = document.createElement("div");
  overlay.className = "hk-overlay";
  applyPrefsToOverlay(overlay);

  const modal = document.createElement("div");
  modal.className = small ? "hk-modal hk-modal-sm" : "hk-modal";
  modal.appendChild(contentEl);

  if (resizable && !small) {
    const saved = loadModalSize();
    if (saved) {
      modal.style.width = `${saved.w}px`;
      modal.style.height = `${saved.h}px`;
    }
    const resizeHandle = document.createElement("div");
    resizeHandle.className = "hk-modal-resize";
    resizeHandle.title = "Drag corner to resize";
    modal.appendChild(resizeHandle);

    let resizing = false;
    let startX = 0;
    let startY = 0;
    let startW = 0;
    let startH = 0;

    resizeHandle.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0) return;
      ev.stopPropagation();
      ev.preventDefault();
      const rect = modal.getBoundingClientRect();
      modal.style.position = "fixed";
      modal.style.left = `${rect.left}px`;
      modal.style.top = `${rect.top}px`;
      modal.style.margin = "0";
      startX = ev.clientX;
      startY = ev.clientY;
      startW = rect.width;
      startH = rect.height;
      resizing = true;
      resizeHandle.setPointerCapture(ev.pointerId);
    });

    resizeHandle.addEventListener("pointermove", (ev) => {
      if (!resizing) return;
      ev.stopPropagation();
      const maxW = window.innerWidth - parseFloat(modal.style.left || "0") - 12;
      const maxH = window.innerHeight - parseFloat(modal.style.top || "0") - 12;
      modal.style.width = `${Math.max(520, Math.min(maxW, startW + (ev.clientX - startX)))}px`;
      modal.style.height = `${Math.max(380, Math.min(maxH, startH + (ev.clientY - startY)))}px`;
    });

    const endResize = (ev) => {
      if (!resizing) return;
      resizing = false;
      ev.stopPropagation();
      saveModalSize(modal.offsetWidth, modal.offsetHeight);
    };
    resizeHandle.addEventListener("pointerup", endResize);
    resizeHandle.addEventListener("pointercancel", endResize);
  }

  if (draggable) {
    const header = contentEl.querySelector(".hk-modal-header");
    if (header) {
      header.classList.add("is-draggable");
      let dragging = false;
      let startX = 0;
      let startY = 0;
      let origLeft = 0;
      let origTop = 0;

      header.addEventListener("pointerdown", (ev) => {
        if (ev.button !== 0) return;
        if (ev.target.closest("button, input, select, textarea, a")) return;
        ev.stopPropagation();
        const rect = modal.getBoundingClientRect();
        modal.style.position = "fixed";
        modal.style.left = `${rect.left}px`;
        modal.style.top = `${rect.top}px`;
        modal.style.margin = "0";
        startX = ev.clientX;
        startY = ev.clientY;
        origLeft = rect.left;
        origTop = rect.top;
        dragging = true;
        header.setPointerCapture(ev.pointerId);
      });

      header.addEventListener("pointermove", (ev) => {
        if (!dragging) return;
        ev.stopPropagation();
        const w = modal.offsetWidth;
        const h = modal.offsetHeight;
        const nextL = Math.max(8, Math.min(window.innerWidth - Math.min(w, 120) - 8, origLeft + (ev.clientX - startX)));
        const nextT = Math.max(8, Math.min(window.innerHeight - Math.min(h, 60) - 8, origTop + (ev.clientY - startY)));
        modal.style.left = `${nextL}px`;
        modal.style.top = `${nextT}px`;
      });

      const endDrag = (ev) => {
        if (!dragging) return;
        dragging = false;
        ev.stopPropagation();
      };
      header.addEventListener("pointerup", endDrag);
      header.addEventListener("pointercancel", endDrag);
    }
  }

  overlay.appendChild(modal);

  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    closeContextMenu();
    window.removeEventListener("keydown", onKeyDown, true);
    overlay.remove();
    onClose?.();
  };

  const onKeyDown = (ev) => {
    if (ev.key === "Escape") {
      if (activeCtxMenu) {
        closeContextMenu();
        return;
      }
      ev.stopPropagation();
      close();
    }
  };

  overlay.addEventListener("mousedown", (ev) => {
    if (ev.target === overlay) close();
  });
  window.addEventListener("keydown", onKeyDown, true);
  document.body.appendChild(overlay);
  return { overlay, modal, close };
}

// ---------- Picker Modal (Pure Minimalist Cards + Right-Click Sync) ----------

function openPickerModal(existingNamesSet, onPick, onCatalogChanged) {
  const wrap = document.createElement("div");
  wrap.style.display = "flex";
  wrap.style.flexDirection = "column";
  wrap.style.minHeight = "0";
  wrap.style.height = "100%";

  const header = document.createElement("div");
  header.className = "hk-modal-header";

  const titleEl = document.createElement("div");
  titleEl.className = "hk-modal-title";
  titleEl.textContent = "LoRA";

  const headerRight = document.createElement("div");
  headerRight.className = "hk-modal-header-right";

  const batchBtn = document.createElement("button");
  batchBtn.type = "button";
  batchBtn.className = "hk-btn";
  batchBtn.innerHTML = `${ICONS.cloud}<span>Sync Missing</span>`;
  batchBtn.title = "Batch download previews & trigger words for LoRAs without them (right-click any card to sync individually)";

  const aspectSeg = document.createElement("div");
  aspectSeg.className = "hk-seg";
  aspectSeg.title = "Cover aspect ratio";

  const aspectBtns = {};
  for (const ratioKey of QUICK_ASPECTS) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = `hk-seg-btn${uiPrefs.aspect === ratioKey ? " is-active" : ""}`;
    b.textContent = ratioKey;
    b.addEventListener("click", () => {
      uiPrefs.aspect = ratioKey;
      savePrefs();
      syncComfySetting("HshiKoi.LoRA.CoverAspect", ratioKey);
      syncAllOpenOverlays();
      for (const [k, btnEl] of Object.entries(aspectBtns)) {
        btnEl.classList.toggle("is-active", k === ratioKey);
      }
    });
    aspectBtns[ratioKey] = b;
    aspectSeg.appendChild(b);
  }

  const closeBtn = document.createElement("button");
  closeBtn.type = "button";
  closeBtn.className = "hk-icon-btn";
  closeBtn.innerHTML = ICONS.close;

  const sizeCtrl = document.createElement("div");
  sizeCtrl.className = "hk-size-ctrl";
  sizeCtrl.title = "Cover grid density (click value to reset)";

  const sizeDown = document.createElement("button");
  sizeDown.type = "button";
  sizeDown.className = "hk-size-btn";
  sizeDown.textContent = "-";
  sizeDown.title = "Smaller covers (more columns)";

  const sizeVal = document.createElement("button");
  sizeVal.type = "button";
  sizeVal.className = "hk-size-val";
  sizeVal.textContent = "5 col";
  sizeVal.title = "Click to reset cover grid to default";

  const sizeUp = document.createElement("button");
  sizeUp.type = "button";
  sizeUp.className = "hk-size-btn";
  sizeUp.textContent = "+";
  sizeUp.title = "Larger covers (fewer columns)";

  let stepGridCols = () => {};
  let resetGridCols = () => {};

  sizeDown.addEventListener("click", () => stepGridCols(1));
  sizeUp.addEventListener("click", () => stepGridCols(-1));
  sizeVal.addEventListener("click", () => resetGridCols());

  sizeCtrl.append(sizeDown, sizeVal, sizeUp);
  headerRight.append(batchBtn, sizeCtrl, aspectSeg, closeBtn);
  header.append(titleEl, headerRight);

  const batchBar = document.createElement("div");
  batchBar.className = "hk-batch-bar";
  batchBar.style.display = "none";

  const batchTop = document.createElement("div");
  batchTop.className = "hk-batch-top";
  const batchMsg = document.createElement("span");
  batchMsg.className = "hk-batch-msg";
  const batchCancelBtn = document.createElement("button");
  batchCancelBtn.type = "button";
  batchCancelBtn.className = "hk-btn";
  batchCancelBtn.textContent = "Cancel";
  batchTop.append(batchMsg, batchCancelBtn);

  const progressTrack = document.createElement("div");
  progressTrack.className = "hk-progress-track";
  const progressFill = document.createElement("div");
  progressFill.className = "hk-progress-fill";
  progressTrack.appendChild(progressFill);

  batchBar.append(batchTop, progressTrack);

  const controls = document.createElement("div");
  controls.className = "hk-modal-controls";

  const searchInput = document.createElement("input");
  searchInput.type = "text";
  searchInput.className = "hk-search";
  searchInput.placeholder = "Search by name, folder, or trigger word · Right-click card to sync cover";
  controls.appendChild(searchInput);

  const foldersWrap = document.createElement("div");
  foldersWrap.className = "hk-folders-wrap";

  const foldersBar = document.createElement("div");
  foldersBar.className = "hk-folders";

  const foldersToggleBtn = document.createElement("button");
  foldersToggleBtn.type = "button";
  foldersToggleBtn.className = "hk-btn hk-folders-toggle";
  foldersToggleBtn.style.display = "none";
  foldersToggleBtn.textContent = "More";

  foldersWrap.append(foldersBar, foldersToggleBtn);
  controls.appendChild(foldersWrap);

  const gridScroll = document.createElement("div");
  gridScroll.className = "hk-grid-scroll";

  const grid = document.createElement("div");
  grid.className = "hk-grid";

  const GRID_GAP = 4;
  const MIN_CARD_W = 105;
  const MAX_CARD_W = 320;
  let currentCols = 5;
  let lastContainerW = 0;

  const measureGridWidth = () => {
    if (grid.clientWidth > 0) return grid.clientWidth;
    if (gridScroll.clientWidth > 20) return gridScroll.clientWidth - 20;
    return 860;
  };

  const getColBounds = (w) => {
    const minCols = Math.max(2, Math.ceil((w + GRID_GAP) / (MAX_CARD_W + GRID_GAP)));
    const maxCols = Math.max(minCols, Math.floor((w + GRID_GAP) / (MIN_CARD_W + GRID_GAP)));
    return { minCols, maxCols };
  };

  const colsFromTargetWidth = (w, targetW) => {
    const { minCols, maxCols } = getColBounds(w);
    const raw = Math.floor((w + GRID_GAP) / (Math.max(MIN_CARD_W, targetW) + GRID_GAP));
    return Math.max(minCols, Math.min(maxCols, raw));
  };

  const applyCols = (cols, persist) => {
    const w = measureGridWidth();
    const { minCols, maxCols } = getColBounds(w);
    const clamped = Math.max(minCols, Math.min(maxCols, cols));
    currentCols = clamped;
    grid.dataset.cols = String(clamped);
    grid.style.setProperty("--hk-grid-cols", String(clamped));
    const actualW = Math.floor((w - (clamped - 1) * GRID_GAP) / clamped);
    sizeVal.textContent = `${clamped} col`;
    sizeVal.title = `${clamped} columns (${actualW}px) · Click to reset to default`;
    sizeDown.disabled = clamped >= maxCols;
    sizeUp.disabled = clamped <= minCols;
    if (persist) {
      const savedW = Math.max(MIN_CARD_W, Math.min(MAX_CARD_W, actualW));
      uiPrefs.cardWidth = savedW;
      savePrefs();
      syncComfySetting("HshiKoi.LoRA.CardWidth", savedW);
      const selfOverlay = grid.closest(".hk-overlay");
      document.querySelectorAll(".hk-overlay").forEach((el) => {
        if (el !== selfOverlay) applyPrefsToOverlay(el);
      });
    }
  };

  const syncGridCols = () => {
    applyCols(colsFromTargetWidth(measureGridWidth(), uiPrefs.cardWidth), false);
  };

  stepGridCols = (delta) => {
    applyCols(currentCols + delta, true);
  };

  resetGridCols = () => {
    uiPrefs.cardWidth = 156;
    savePrefs();
    syncComfySetting("HshiKoi.LoRA.CardWidth", 156);
    syncGridCols();
    showToast(`Cover grid reset to default (${currentCols} col)`);
  };

  if (typeof ResizeObserver !== "undefined") {
    const ro = new ResizeObserver(() => {
      if (!gridScroll.isConnected) {
        ro.disconnect();
        return;
      }
      const nextW = gridScroll.offsetWidth;
      if (nextW > 0 && Math.abs(nextW - lastContainerW) > 6) {
        lastContainerW = nextW;
        const ov = grid.closest(".hk-overlay");
        if (ov) ov._hkSyncGridCols = syncGridCols;
        syncGridCols();
      }
    });
    ro.observe(gridScroll);
  }

  requestAnimationFrame(() => {
    lastContainerW = gridScroll.offsetWidth;
    const ov = grid.closest(".hk-overlay");
    if (ov) ov._hkSyncGridCols = syncGridCols;
    syncGridCols();
  });

  const loadMoreWrap = document.createElement("div");
  loadMoreWrap.className = "hk-load-more";
  loadMoreWrap.style.display = "none";

  const loadMoreBtn = document.createElement("button");
  loadMoreBtn.type = "button";
  loadMoreBtn.className = "hk-btn";
  loadMoreWrap.appendChild(loadMoreBtn);

  gridScroll.append(grid, loadMoreWrap);
  wrap.append(header, batchBar, controls, gridScroll);

  let pollTimer = null;
  let lastSucceeded = 0;

  const stopPolling = () => {
    if (pollTimer !== null) {
      window.clearInterval(pollTimer);
      pollTimer = null;
    }
  };

  const modalApi = openModal(wrap, {
    small: false,
    draggable: true,
    resizable: true,
    onClose: stopPolling,
  });
  closeBtn.addEventListener("click", modalApi.close);

  let activeFolder = "__ALL__";
  let foldersExpanded = false;
  let query = "";
  let filteredItems = [];
  let renderedCount = 0;

  const syncFolderOverflowToggle = () => {
    requestAnimationFrame(() => {
      const overflowing = foldersBar.scrollHeight > 56;
      foldersToggleBtn.style.display = overflowing || foldersExpanded ? "" : "none";
      foldersToggleBtn.textContent = foldersExpanded ? "Less" : "More";
      foldersBar.classList.toggle("is-expanded", foldersExpanded);
    });
  };

  foldersToggleBtn.addEventListener("click", () => {
    foldersExpanded = !foldersExpanded;
    syncFolderOverflowToggle();
  });

  const getFolders = () =>
    Array.from(new Set(catalogState.items.map((it) => it.folder || "Root"))).sort((a, b) =>
      a.localeCompare(b)
    );

  const renderFolders = () => {
    const folders = getFolders();
    foldersBar.innerHTML = "";

    const allChip = document.createElement("button");
    allChip.type = "button";
    allChip.className = `hk-chip ${activeFolder === "__ALL__" ? "is-active" : ""}`;
    allChip.textContent = `All (${catalogState.items.length})`;
    allChip.addEventListener("click", () => {
      activeFolder = "__ALL__";
      renderFolders();
      resetAndRenderGrid();
    });
    foldersBar.appendChild(allChip);

    if (folders.length > 1) {
      for (const folder of folders) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = `hk-chip ${activeFolder === folder ? "is-active" : ""}`;
        chip.textContent = folder;
        chip.addEventListener("click", () => {
          activeFolder = folder;
          renderFolders();
          resetAndRenderGrid();
        });
        foldersBar.appendChild(chip);
      }
    }
    syncFolderOverflowToggle();
  };

  const buildCardEl = (item) => {
    const card = document.createElement("div");
    card.setAttribute("role", "button");
    card.tabIndex = 0;
    const normKey = normalizePath(item.name).toLowerCase();
    const isAdded = existingNamesSet.has(normKey);
    card.className = `hk-card${isAdded ? " is-selected" : ""}`;

    const cover = document.createElement("div");
    cover.className = "hk-card-cover";

    const renderCoverContent = (curItem) => {
      cover.querySelector("img")?.remove();
      cover.querySelector(".hk-card-monogram")?.remove();
      if (curItem.has_preview) {
        const img = document.createElement("img");
        img.loading = "lazy";
        img.decoding = "async";
        img.src = previewUrl(curItem.name);
        img.alt = curItem.display_name;
        cover.prepend(img);
      } else {
        const mono = document.createElement("div");
        mono.className = "hk-card-monogram";
        mono.textContent = makeMonogram(curItem.name);
        cover.prepend(mono);
      }
    };
    renderCoverContent(item);

    if (isAdded) {
      const badge = document.createElement("span");
      badge.className = "hk-card-badge";
      badge.textContent = "Added";
      cover.appendChild(badge);
    }

    const body = document.createElement("div");
    body.className = "hk-card-body";

    const title = document.createElement("div");
    title.className = "hk-card-title";
    title.textContent = item.display_name;
    title.title = item.norm_name;

    const sub = document.createElement("div");
    sub.className = "hk-card-folder";
    sub.textContent = item.triggers || item.folder || "Root";

    body.append(title, sub);
    card.append(cover, body);

    let syncing = false;
    const syncThisCard = async () => {
      if (syncing) return;
      syncing = true;
      const pill = document.createElement("div");
      pill.className = "hk-card-syncing";
      pill.innerHTML = `${ICONS.spinner}<span>Syncing</span>`;
      cover.appendChild(pill);
      try {
        const res = await requestCivitaiFetch(item.name, true);
        if (res.ok) {
          const fresh = findCatalogMeta(item.name) || item;
          renderCoverContent(fresh);
          sub.textContent = fresh.triggers || fresh.folder || "Root";
          onCatalogChanged?.();
          showToast(`Synced: ${item.display_name}`);
        } else {
          showToast(res.error || "Not found on Civitai");
        }
      } catch {
        showToast("Civitai sync failed");
      } finally {
        pill.remove();
        syncing = false;
      }
    };

    card.addEventListener("contextmenu", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      const latest = findCatalogMeta(item.name) || item;
      const trigText = (latest.triggers || "").trim();
      openContextMenu(ev.clientX, ev.clientY, [
        {
          label: syncing ? "Syncing..." : "Sync Cover & Triggers (Civitai)",
          disabled: syncing,
          onClick: syncThisCard,
        },
        null,
        {
          label: "Copy Trigger Words",
          disabled: !trigText,
          onClick: () => copyText(trigText, "Trigger words copied"),
        },
        {
          label: "Copy LoRA Name",
          onClick: () => copyText(latest.display_name, "LoRA name copied"),
        },
      ]);
    });

    const pickItem = () => {
      const added = onPick(item);
      if (added) {
        existingNamesSet.add(normKey);
        card.classList.add("is-selected");
        if (!cover.querySelector(".hk-card-badge")) {
          const badge = document.createElement("span");
          badge.className = "hk-card-badge";
          badge.textContent = "Added";
          cover.appendChild(badge);
        }
      } else {
        existingNamesSet.delete(normKey);
        card.classList.remove("is-selected");
        cover.querySelector(".hk-card-badge")?.remove();
      }
    };

    card.addEventListener("click", pickItem);
    card.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        pickItem();
      }
    });

    return card;
  };

  const appendNextBatch = () => {
    if (renderedCount >= filteredItems.length) {
      loadMoreWrap.style.display = "none";
      return;
    }
    const nextEnd = Math.min(filteredItems.length, renderedCount + PAGE_SIZE);
    const frag = document.createDocumentFragment();
    for (let i = renderedCount; i < nextEnd; i += 1) {
      frag.appendChild(buildCardEl(filteredItems[i]));
    }
    grid.appendChild(frag);
    renderedCount = nextEnd;

    const remaining = filteredItems.length - renderedCount;
    if (remaining > 0) {
      loadMoreWrap.style.display = "flex";
      loadMoreBtn.textContent = `Load more (${remaining} remaining)`;
    } else {
      loadMoreWrap.style.display = "none";
    }
  };

  const resetAndRenderGrid = () => {
    const q = query.trim().toLowerCase();
    filteredItems = catalogState.items.filter((item) => {
      const folderName = item.folder || "Root";
      if (activeFolder !== "__ALL__" && folderName !== activeFolder) return false;
      if (!q) return true;
      return (
        item.display_name.toLowerCase().includes(q) ||
        item.norm_name.toLowerCase().includes(q) ||
        (item.triggers || "").toLowerCase().includes(q)
      );
    });

    grid.innerHTML = "";
    renderedCount = 0;
    gridScroll.scrollTop = 0;

    if (filteredItems.length === 0) {
      loadMoreWrap.style.display = "none";
      const empty = document.createElement("div");
      empty.className = "hk-empty";
      empty.style.gridColumn = "1 / -1";
      empty.textContent =
        catalogState.items.length === 0
          ? "No LoRA files found in ComfyUI models/loras."
          : "No matching LoRAs.";
      grid.appendChild(empty);
      return;
    }

    appendNextBatch();
  };

  const updateBatchUI = async (st) => {
    if (!st) return;
    if (st.running) {
      batchBar.style.display = "flex";
      batchBtn.disabled = true;
      batchBtn.innerHTML = `${ICONS.spinner}<span>Syncing...</span>`;
      batchCancelBtn.style.display = "";
      const pct = st.total > 0 ? Math.min(100, Math.round((st.done / st.total) * 100)) : 0;
      progressFill.style.width = `${pct}%`;
      const cur = st.current ? ` · ${st.current}` : "";
      batchMsg.textContent = `Syncing ${st.done}/${st.total} (${st.succeeded} ok, ${st.failed} skipped)${cur}`;

      if (st.succeeded > lastSucceeded) {
        lastSucceeded = st.succeeded;
        bumpAllPreviewStamps();
        await fetchCatalog(true);
        resetAndRenderGrid();
        onCatalogChanged?.();
      }
      return;
    }

    stopPolling();
    batchBtn.disabled = false;
    batchBtn.innerHTML = `${ICONS.cloud}<span>Sync Missing</span>`;
    if (st.message && st.message !== "Idle") {
      batchBar.style.display = "flex";
      batchCancelBtn.style.display = "none";
      progressFill.style.width = "100%";
      batchMsg.textContent = st.message;
      if (st.succeeded > 0) {
        bumpAllPreviewStamps();
        await fetchCatalog(true);
        renderFolders();
        resetAndRenderGrid();
        onCatalogChanged?.();
      }
    }
  };

  const startPolling = () => {
    stopPolling();
    pollTimer = window.setInterval(async () => {
      try {
        const resp = await api.fetchApi("/hshikoi/civitai_batch_status");
        if (!resp.ok) return;
        const data = await resp.json();
        await updateBatchUI(data.status);
      } catch {
        stopPolling();
      }
    }, 800);
  };

  batchBtn.addEventListener("click", async () => {
    batchBtn.disabled = true;
    lastSucceeded = 0;
    try {
      const resp = await api.fetchApi("/hshikoi/civitai_batch_start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ force_all: false }),
      });
      const data = await resp.json();
      await updateBatchUI(data.status);
      if (data.status?.running) startPolling();
    } catch {
      batchBtn.disabled = false;
    }
  });

  batchCancelBtn.addEventListener("click", async () => {
    batchCancelBtn.disabled = true;
    try {
      await api.fetchApi("/hshikoi/civitai_batch_cancel", { method: "POST" });
    } finally {
      batchCancelBtn.disabled = false;
    }
  });

  api
    .fetchApi("/hshikoi/civitai_batch_status")
    .then((r) => (r.ok ? r.json() : null))
    .then((data) => {
      if (data?.status?.running) {
        lastSucceeded = data.status.succeeded || 0;
        updateBatchUI(data.status);
        startPolling();
      }
    })
    .catch(() => {});

  gridScroll.addEventListener(
    "scroll",
    () => {
      if (renderedCount >= filteredItems.length) return;
      const dist = gridScroll.scrollHeight - gridScroll.scrollTop - gridScroll.clientHeight;
      if (dist < 220) appendNextBatch();
    },
    { passive: true }
  );

  loadMoreBtn.addEventListener("click", appendNextBatch);
  searchInput.addEventListener("input", () => {
    query = searchInput.value;
    resetAndRenderGrid();
  });

  renderFolders();
  resetAndRenderGrid();
  requestAnimationFrame(() => searchInput.focus());
}

// ---------- Entry Editor Modal ----------

function openEntryEditorModal(entry, meta, onUpdateEntry, onMetaSaved) {
  const wrap = document.createElement("div");
  wrap.style.display = "flex";
  wrap.style.flexDirection = "column";

  const header = document.createElement("div");
  header.className = "hk-modal-header";

  const titleEl = document.createElement("div");
  titleEl.className = "hk-modal-title";
  const nameSpan = document.createElement("span");
  nameSpan.textContent = stripExt(entry.name);
  titleEl.appendChild(nameSpan);

  const baseBadge = document.createElement("span");
  baseBadge.className = "hk-badge-subtle";
  baseBadge.textContent = meta?.base_model || "";
  baseBadge.style.display = meta?.base_model ? "" : "none";
  titleEl.appendChild(baseBadge);

  const closeBtn = document.createElement("button");
  closeBtn.type = "button";
  closeBtn.className = "hk-icon-btn";
  closeBtn.innerHTML = ICONS.close;
  header.append(titleEl, closeBtn);

  const form = document.createElement("div");
  form.className = "hk-form";

  const row = document.createElement("div");
  row.className = "hk-field-row";

  const modelField = document.createElement("div");
  modelField.className = "hk-field";
  modelField.innerHTML = `<label class="hk-label">Model Strength</label>`;
  const modelInput = document.createElement("input");
  modelInput.type = "number";
  modelInput.step = "0.05";
  modelInput.min = "-5";
  modelInput.max = "5";
  modelInput.className = "hk-search";
  modelInput.value = Number(entry.strength_model).toFixed(2);
  modelField.appendChild(modelInput);

  const clipField = document.createElement("div");
  clipField.className = "hk-field";
  clipField.innerHTML = `<label class="hk-label">CLIP Strength</label>`;
  const clipInput = document.createElement("input");
  clipInput.type = "number";
  clipInput.step = "0.05";
  clipInput.min = "-5";
  clipInput.max = "5";
  clipInput.className = "hk-search";
  clipInput.value = Number(entry.strength_clip).toFixed(2);
  clipField.appendChild(clipInput);

  row.append(modelField, clipField);

  const trigToggleRow = document.createElement("div");
  trigToggleRow.className = "hk-checkbox-row";
  const trigLabel = document.createElement("span");
  trigLabel.textContent = "Emit trigger words to output";
  const trigSwitch = document.createElement("button");
  trigSwitch.type = "button";
  let useTrigger = entry.use_trigger !== false;
  const syncSwitch = () => {
    trigSwitch.className = `hk-switch ${useTrigger ? "is-on" : ""}`;
  };
  syncSwitch();
  trigSwitch.addEventListener("click", () => {
    useTrigger = !useTrigger;
    syncSwitch();
  });
  trigToggleRow.append(trigLabel, trigSwitch);

  const trigField = document.createElement("div");
  trigField.className = "hk-field";
  const sourceSpan = document.createElement("span");
  sourceSpan.textContent =
    meta?.trigger_source && meta.trigger_source !== "none"
      ? `Source: ${meta.trigger_source}`
      : "No detected triggers";
  const labelRow = document.createElement("div");
  labelRow.className = "hk-label";
  const leftLabel = document.createElement("span");
  leftLabel.textContent = "Trigger Words";
  labelRow.append(leftLabel, sourceSpan);

  const textarea = document.createElement("textarea");
  textarea.className = "hk-textarea";
  textarea.placeholder = "Trigger words (saved locally)";
  textarea.value = meta?.triggers || "";

  const notesField = document.createElement("div");
  notesField.className = "hk-field";
  notesField.style.display = meta?.notes ? "" : "none";
  notesField.innerHTML = `<div class="hk-label"><span>Notes</span></div>`;
  const notesBox = document.createElement("div");
  notesBox.className = "hk-notes-box";
  notesBox.textContent = meta?.notes || "";
  notesField.appendChild(notesBox);

  const statusNote = document.createElement("div");
  statusNote.className = "hk-status-note";

  trigField.append(labelRow, textarea, statusNote);
  form.append(row, trigToggleRow, trigField, notesField);

  const footer = document.createElement("div");
  footer.className = "hk-modal-footer";

  const leftGroup = document.createElement("div");
  leftGroup.className = "hk-footer-group";

  const civitaiBtn = document.createElement("button");
  civitaiBtn.type = "button";
  civitaiBtn.className = "hk-btn";
  civitaiBtn.innerHTML = `${ICONS.cloud}<span>Sync Civitai</span>`;

  const resetBtn = document.createElement("button");
  resetBtn.type = "button";
  resetBtn.className = "hk-btn";
  resetBtn.textContent = "Reset Auto";

  leftGroup.append(civitaiBtn, resetBtn);

  const rightGroup = document.createElement("div");
  rightGroup.className = "hk-footer-group";

  const cancelBtn = document.createElement("button");
  cancelBtn.type = "button";
  cancelBtn.className = "hk-btn";
  cancelBtn.textContent = "Cancel";

  const saveBtn = document.createElement("button");
  saveBtn.type = "button";
  saveBtn.className = "hk-btn hk-btn-primary";
  saveBtn.textContent = "Save";

  rightGroup.append(cancelBtn, saveBtn);
  footer.append(leftGroup, rightGroup);

  wrap.append(header, form, footer);
  const modalApi = openModal(wrap, { small: true, draggable: true, resizable: false });

  closeBtn.addEventListener("click", modalApi.close);
  cancelBtn.addEventListener("click", modalApi.close);

  let initialTriggers = (meta?.triggers || "").trim();

  civitaiBtn.addEventListener("click", async () => {
    civitaiBtn.disabled = true;
    civitaiBtn.innerHTML = `${ICONS.spinner}<span>Syncing...</span>`;
    statusNote.className = "hk-status-note";
    statusNote.textContent = "Querying Civitai by SHA256...";
    try {
      const data = await requestCivitaiFetch(entry.name, true);
      if (data.ok) {
        if (data.fetched_triggers) textarea.value = data.fetched_triggers;
        if (data.base_model) {
          baseBadge.textContent = data.base_model;
          baseBadge.style.display = "";
        }
        if (data.notes) {
          notesBox.textContent = data.notes;
          notesField.style.display = "";
        }
        sourceSpan.textContent = `Source: ${data.trigger_source || "sidecar"}`;
        const parts = [];
        if (data.preview_saved) parts.push("cover updated");
        if (data.fetched_triggers) parts.push("triggers updated");
        if (parts.length === 0) parts.push("metadata synced");
        statusNote.className = "hk-status-note is-ok";
        statusNote.textContent = `Synced from ${data.source || "Civitai"} (${parts.join(", ")}).`;
        onMetaSaved();
      } else {
        statusNote.className = "hk-status-note is-error";
        statusNote.textContent = data.error || "Model not found on Civitai.";
      }
    } catch (err) {
      statusNote.className = "hk-status-note is-error";
      statusNote.textContent = `Request failed: ${err?.message || err}`;
    } finally {
      civitaiBtn.disabled = false;
      civitaiBtn.innerHTML = `${ICONS.cloud}<span>Sync Civitai</span>`;
    }
  });

  resetBtn.addEventListener("click", async () => {
    resetBtn.disabled = true;
    try {
      const resp = await api.fetchApi("/hshikoi/lora_meta", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: entry.name, triggers: "", reset: true }),
      });
      if (resp.ok) {
        const data = await resp.json();
        textarea.value = data.triggers || "";
        initialTriggers = (data.triggers || "").trim();
        sourceSpan.textContent =
          data.trigger_source && data.trigger_source !== "none"
            ? `Source: ${data.trigger_source}`
            : "No detected triggers";
        statusNote.className = "hk-status-note";
        statusNote.textContent = "Reverted to auto-detected triggers.";
        await fetchCatalog(true);
        onMetaSaved();
      }
    } finally {
      resetBtn.disabled = false;
    }
  });

  saveBtn.addEventListener("click", async () => {
    saveBtn.disabled = true;
    const sm = parseFloat(modelInput.value);
    const sc = parseFloat(clipInput.value);
    const updatedModel = Number.isFinite(sm) ? sm : entry.strength_model;
    const updatedClip = Number.isFinite(sc) ? sc : updatedModel;

    onUpdateEntry({
      strength_model: Math.round(updatedModel * 100) / 100,
      strength_clip: Math.round(updatedClip * 100) / 100,
      use_trigger: useTrigger,
    });

    const newTriggers = textarea.value.trim();
    if (newTriggers !== initialTriggers) {
      try {
        await api.fetchApi("/hshikoi/lora_meta", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: entry.name,
            triggers: newTriggers,
            reset: false,
          }),
        });
        await fetchCatalog(true);
        onMetaSaved();
      } catch (err) {
        console.warn("[HshiKoi] Failed to save trigger metadata:", err);
      }
    }

    modalApi.close();
  });
}

// ---------- Node Binding ----------

function hideConfigWidget(widget) {
  if (!widget) return;
  widget.serialize = true;
  widget.computeSize = () => [0, -4];
  widget.draw = () => {};
  if (widget.inputEl) {
    widget.inputEl.style.display = "none";
  }
}

function parseEntries(raw) {
  try {
    const parsed = JSON.parse(raw || "[]");
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((it) => it && typeof it === "object" && it.name)
      .map((it) => {
        const sm = Number(it.strength_model ?? it.strength ?? 1.0);
        const sc = Number(it.strength_clip ?? sm);
        return {
          on: it.on !== false,
          name: String(it.name),
          strength_model: Number.isFinite(sm) ? sm : 1.0,
          strength_clip: Number.isFinite(sc) ? sc : Number.isFinite(sm) ? sm : 1.0,
          use_trigger: it.use_trigger !== false,
        };
      });
  } catch {
    return [];
  }
}

function mountLoRADeck(node) {
  ensureStylesheet();

  const configWidget = node.widgets?.find((w) => w.name === "lora_config");
  if (!configWidget) return;
  hideConfigWidget(configWidget);

  let entries = parseEntries(configWidget.value);
  let missingSet = new Set();
  let dragIndex = -1;

  const root = document.createElement("div");
  root.className = "hk-root hk-deck";

  const toolbar = document.createElement("div");
  toolbar.className = "hk-toolbar";

  const tbLeft = document.createElement("div");
  tbLeft.className = "hk-toolbar-left";

  const masterSwitch = document.createElement("button");
  masterSwitch.type = "button";
  masterSwitch.className = "hk-switch";
  masterSwitch.title = "Toggle all LoRAs";

  const countLabel = document.createElement("span");
  countLabel.className = "hk-count";

  tbLeft.append(masterSwitch, countLabel);

  const tbRight = document.createElement("div");
  tbRight.className = "hk-toolbar-right";

  const refreshBtn = document.createElement("button");
  refreshBtn.type = "button";
  refreshBtn.className = "hk-icon-btn";
  refreshBtn.title = "Refresh LoRA catalog";
  refreshBtn.innerHTML = ICONS.refresh;

  const addBtn = document.createElement("button");
  addBtn.type = "button";
  addBtn.className = "hk-btn hk-btn-primary";
  addBtn.innerHTML = `${ICONS.plus}<span>Add</span>`;

  tbRight.append(refreshBtn, addBtn);
  toolbar.append(tbLeft, tbRight);

  const listEl = document.createElement("div");
  listEl.className = "hk-list";

  listEl.addEventListener(
    "wheel",
    (ev) => {
      if (listEl.scrollHeight > listEl.clientHeight + 2) {
        ev.stopPropagation();
      }
    },
    { passive: true }
  );

  root.append(toolbar, listEl);

  const commit = () => {
    configWidget.value = JSON.stringify(entries);
    node.setDirtyCanvas(true, true);
  };

  const render = () => {
    const activeCount = entries.filter((e) => e.on).length;
    countLabel.textContent = `${activeCount} / ${entries.length}`;
    masterSwitch.className = `hk-switch ${entries.length > 0 && activeCount > 0 ? "is-on" : ""}`;

    listEl.innerHTML = "";
    if (entries.length === 0) {
      const empty = document.createElement("div");
      empty.className = "hk-empty";
      const quickAdd = document.createElement("button");
      quickAdd.type = "button";
      quickAdd.className = "hk-btn hk-btn-primary";
      quickAdd.innerHTML = `${ICONS.plus}<span>Add LoRA</span>`;
      quickAdd.addEventListener("click", openPicker);
      empty.appendChild(quickAdd);
      listEl.appendChild(empty);
      return;
    }

    const frag = document.createDocumentFragment();
    entries.forEach((entry, idx) => {
      const meta = findCatalogMeta(entry.name);
      const isMissing =
        (catalogState.loaded && !meta) ||
        missingSet.has(normalizePath(entry.name).toLowerCase());

      const row = document.createElement("div");
      row.className = `hk-row${entry.on ? "" : " is-disabled"}${isMissing ? " is-missing" : ""}`;
      row.draggable = true;

      row.addEventListener("dragstart", (ev) => {
        dragIndex = idx;
        row.classList.add("is-dragging");
        ev.dataTransfer.effectAllowed = "move";
      });
      row.addEventListener("dragend", () => {
        dragIndex = -1;
        row.classList.remove("is-dragging");
        listEl.querySelectorAll(".is-dragover").forEach((el) => el.classList.remove("is-dragover"));
      });
      row.addEventListener("dragover", (ev) => {
        ev.preventDefault();
        if (dragIndex >= 0 && dragIndex !== idx) {
          row.classList.add("is-dragover");
        }
      });
      row.addEventListener("dragleave", () => {
        row.classList.remove("is-dragover");
      });
      row.addEventListener("drop", (ev) => {
        ev.preventDefault();
        row.classList.remove("is-dragover");
        if (dragIndex >= 0 && dragIndex !== idx) {
          const [moved] = entries.splice(dragIndex, 1);
          entries.splice(idx, 0, moved);
          commit();
          render();
        }
      });

      const handle = document.createElement("span");
      handle.className = "hk-drag-handle";
      handle.innerHTML = ICONS.grip;
      handle.title = "Drag to reorder";

      const sw = document.createElement("button");
      sw.type = "button";
      sw.className = `hk-switch ${entry.on ? "is-on" : ""}`;
      sw.addEventListener("click", () => {
        entry.on = !entry.on;
        commit();
        render();
      });

      const thumb = document.createElement("div");
      thumb.className = "hk-thumb";
      const hasPreview = Boolean(meta?.has_preview);
      const srcUrl = hasPreview ? previewUrl(meta.name) : "";
      if (hasPreview) {
        const img = document.createElement("img");
        img.loading = "lazy";
        img.src = srcUrl;
        img.alt = "";
        thumb.appendChild(img);
        thumb.addEventListener("mouseenter", () => {
          showFloatingPreview(thumb, stripExt(entry.name), meta?.triggers || "", srcUrl);
        });
        thumb.addEventListener("mouseleave", hideFloatingPreview);
      } else {
        const fb = document.createElement("span");
        fb.className = "hk-thumb-fallback";
        fb.textContent = makeMonogram(entry.name);
        thumb.appendChild(fb);
      }

      const metaBox = document.createElement("div");
      metaBox.className = "hk-meta";

      const nameLine = document.createElement("div");
      nameLine.className = "hk-name-line";
      const nameSpan = document.createElement("span");
      nameSpan.className = "hk-name";
      nameSpan.textContent = stripExt(entry.name);
      nameSpan.title = entry.name;
      nameLine.appendChild(nameSpan);

      if (isMissing) {
        const miss = document.createElement("span");
        miss.className = "hk-badge-missing";
        miss.textContent = "Missing";
        nameLine.appendChild(miss);
      }

      const subSpan = document.createElement("div");
      subSpan.className = "hk-sub";
      const splitClip = Math.abs(entry.strength_model - entry.strength_clip) > 1e-4;
      if (meta?.triggers && entry.use_trigger !== false) {
        subSpan.textContent = meta.triggers;
        subSpan.title = meta.triggers;
      } else if (splitClip) {
        subSpan.textContent = `CLIP ${entry.strength_clip.toFixed(2)}`;
      } else {
        subSpan.textContent = meta?.folder || "Root";
      }

      metaBox.append(nameLine, subSpan);

      const stepper = document.createElement("div");
      stepper.className = "hk-stepper";

      const applyStrength = (nextVal) => {
        const clamped = Math.max(-5, Math.min(5, Math.round(nextVal * 100) / 100));
        const coupled = Math.abs(entry.strength_model - entry.strength_clip) < 1e-4;
        entry.strength_model = clamped;
        if (coupled) entry.strength_clip = clamped;
        valInput.value = clamped.toFixed(2);
        commit();
      };

      const minusBtn = document.createElement("button");
      minusBtn.type = "button";
      minusBtn.className = "hk-step-btn";
      minusBtn.textContent = "-";
      minusBtn.addEventListener("click", () => applyStrength(entry.strength_model - 0.05));

      const valInput = document.createElement("input");
      valInput.type = "text";
      valInput.className = "hk-step-input";
      valInput.value = entry.strength_model.toFixed(2);
      valInput.addEventListener("change", () => {
        const n = parseFloat(valInput.value);
        applyStrength(Number.isFinite(n) ? n : entry.strength_model);
      });
      valInput.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") valInput.blur();
      });

      const plusBtn = document.createElement("button");
      plusBtn.type = "button";
      plusBtn.className = "hk-step-btn";
      plusBtn.textContent = "+";
      plusBtn.addEventListener("click", () => applyStrength(entry.strength_model + 0.05));

      stepper.append(minusBtn, valInput, plusBtn);

      const actions = document.createElement("div");
      actions.className = "hk-row-actions";

      const trigBtn = document.createElement("button");
      trigBtn.type = "button";
      const hasActiveTrigger = Boolean(meta?.triggers) && entry.use_trigger !== false;
      trigBtn.className = `hk-icon-btn ${hasActiveTrigger ? "is-active" : ""}`;
      trigBtn.title = "Triggers, CLIP strength & Civitai sync";
      trigBtn.innerHTML = ICONS.tag;
      trigBtn.addEventListener("click", () => {
        openEntryEditorModal(
          entry,
          findCatalogMeta(entry.name),
          (patch) => {
            Object.assign(entry, patch);
            commit();
            render();
          },
          () => render()
        );
      });

      const removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "hk-icon-btn is-danger";
      removeBtn.title = "Remove";
      removeBtn.innerHTML = ICONS.close;
      removeBtn.addEventListener("click", () => {
        hideFloatingPreview();
        entries.splice(idx, 1);
        commit();
        render();
      });

      actions.append(trigBtn, removeBtn);
      row.append(handle, sw, thumb, metaBox, stepper, actions);
      frag.appendChild(row);
    });

    listEl.appendChild(frag);
  };

  const openPicker = async () => {
    await fetchCatalog(false);
    const existing = new Set(entries.map((e) => normalizePath(e.name).toLowerCase()));
    openPickerModal(
      existing,
      (item) => {
        const key = normalizePath(item.name).toLowerCase();
        const existingIdx = entries.findIndex((e) => normalizePath(e.name).toLowerCase() === key);
        if (existingIdx >= 0) {
          entries.splice(existingIdx, 1);
          commit();
          render();
          return false;
        }
        entries.push({
          on: true,
          name: item.name,
          strength_model: 1.0,
          strength_clip: 1.0,
          use_trigger: true,
        });
        commit();
        render();
        return true;
      },
      () => render()
    );
  };

  masterSwitch.addEventListener("click", () => {
    if (entries.length === 0) return;
    const anyOn = entries.some((e) => e.on);
    for (const e of entries) e.on = !anyOn;
    commit();
    render();
  });

  refreshBtn.addEventListener("click", async () => {
    bumpAllPreviewStamps();
    await fetchCatalog(true);
    render();
  });

  addBtn.addEventListener("click", openPicker);

  const domWidget = node.addDOMWidget("hshikoi_lora_panel", "custom", root, {
    serialize: false,
    hideOnZoom: false,
    onDraw: () => {
      const availW = Math.max(180, (node.size?.[0] || 400) - 20);
      if (domWidget.width && domWidget.width > availW + 2) domWidget.width = availW;
      root.style.maxWidth = `${availW}px`;
    },
  });
  domWidget.serialize = false;

  if (!node.size || node.size[0] < 380 || node.size[1] < 240) {
    node.setSize([Math.max(420, node.size?.[0] || 0), Math.max(300, node.size?.[1] || 0)]);
  }

  const origRemoved = node.onRemoved;
  node.onRemoved = function () {
    hideFloatingPreview();
    closeContextMenu();
    return origRemoved?.apply(this, arguments);
  };

  node._hkReloadFromWidget = () => {
    entries = parseEntries(configWidget.value);
    render();
  };

  node._hkSetMissing = (names) => {
    missingSet = new Set((names || []).map((n) => normalizePath(n).toLowerCase()));
    render();
  };

  render();
  fetchCatalog(false).then(() => render());
}

app.registerExtension({
  name: "HshiKoi.LoRADeck",
  settings: [
    {
      id: "HshiKoi.LoRA.CoverAspect",
      category: ["HshiKoi", "LoRA Gallery", "Cover Aspect Ratio"],
      name: "Cover Aspect Ratio",
      tooltip: "Aspect ratio for LoRA preview cards.",
      type: "combo",
      options: ["3:4", "2:3", "1:1", "4:3", "16:9"],
      defaultValue: uiPrefs.aspect,
      onChange: (val) => {
        if (ASPECT_MAP[val]) {
          uiPrefs.aspect = val;
          savePrefs();
          syncAllOpenOverlays();
        }
      },
    },
    {
      id: "HshiKoi.LoRA.CardWidth",
      category: ["HshiKoi", "LoRA Gallery", "Card Width"],
      name: "Card Width (px)",
      tooltip: "Minimum card width in pixels for the LoRA gallery grid.",
      type: "slider",
      attrs: { min: 105, max: 320, step: 5 },
      defaultValue: uiPrefs.cardWidth,
      onChange: (val) => {
        const num = Number(val);
        if (Number.isFinite(num)) {
          uiPrefs.cardWidth = Math.max(105, Math.min(320, num));
          savePrefs();
          syncAllOpenOverlays();
        }
      },
    },
    {
      id: "HshiKoi.LoRA.CoverFit",
      category: ["HshiKoi", "LoRA Gallery", "Cover Fit"],
      name: "Cover Fit",
      tooltip: "cover fills cards cleanly (face-biased); contain shows the full image uncropped.",
      type: "combo",
      options: ["cover", "contain"],
      defaultValue: uiPrefs.fit,
      onChange: (val) => {
        uiPrefs.fit = val === "contain" ? "contain" : "cover";
        savePrefs();
        syncAllOpenOverlays();
      },
    },
  ],
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== NODE_CLASS) return;

    const origCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const res = origCreated?.apply(this, arguments);
      mountLoRADeck(this);
      return res;
    };

    const origConfigure = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function () {
      const res = origConfigure?.apply(this, arguments);
      this._hkReloadFromWidget?.();
      return res;
    };

    const origExecuted = nodeType.prototype.onExecuted;
    nodeType.prototype.onExecuted = function (message) {
      const res = origExecuted?.apply(this, arguments);
      if (message && Array.isArray(message.missing)) {
        this._hkSetMissing?.(message.missing);
      }
      return res;
    };
  },
});
