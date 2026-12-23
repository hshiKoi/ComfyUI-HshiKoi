/* Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0) */
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const NODE_CLASS = "HshiImageCompare";
const MAX_CACHE_EDGE = 1440;
const BG_CACHE_MAX = 64;

const _bgCache = new Map(); // `${wfSig}::${nodeId}` -> { a, b, ver }
let _bgVerSeq = 0;
let _bgHookInstalled = false;

function computeGraphSig(graph) {
  const nodes = graph?._nodes;
  if (!Array.isArray(nodes) || !nodes.length) return "";
  const parts = [];
  for (const n of nodes) {
    if (n && n.id != null && n.type) {
      parts.push(`${n.id}:${n.type}`);
    }
  }
  if (!parts.length) return "";
  parts.sort();
  const raw = parts.join("|");
  let h = 2166136261;
  for (let i = 0; i < raw.length; i++) {
    h ^= raw.charCodeAt(i);
    h = Math.imul(h, 16777619) >>> 0;
  }
  return h.toString(16).padStart(8, "0");
}

function isSameImgInfo(x, y) {
  if (!x && !y) return true;
  if (!x || !y) return false;
  return (
    x.filename === y.filename &&
    (x.subfolder || "") === (y.subfolder || "") &&
    (x.type || "temp") === (y.type || "temp")
  );
}

function storeBgResult(wfSig, nodeId, aInfo, bInfo) {
  if (!nodeId || (!aInfo && !bInfo)) return 0;
  const key = `${wfSig || ""}::${nodeId}`;
  _bgVerSeq += 1;
  const ver = _bgVerSeq;

  if (_bgCache.has(key)) _bgCache.delete(key);
  _bgCache.set(key, { a: aInfo, b: bInfo, ver });
  if (_bgCache.size > BG_CACHE_MAX) {
    const oldest = _bgCache.keys().next().value;
    if (oldest !== undefined) _bgCache.delete(oldest);
  }

  // If the matching workflow tab is currently active, apply immediately
  const activeGraph = app.graph;
  if (activeGraph) {
    const activeSig = computeGraphSig(activeGraph);
    if (!wfSig || activeSig === wfSig) {
      const target = activeGraph.getNodeById?.(Number(nodeId));
      if (target && target.type === NODE_CLASS) {
        target._hkCompareApplyStored?.(aInfo, bInfo, ver);
      }
    }
  }
  return ver;
}

function installBgExecutionHook() {
  if (_bgHookInstalled) return;
  _bgHookInstalled = true;

  api.addEventListener("executed", (ev) => {
    try {
      const detail = ev?.detail;
      const out = detail?.output;
      if (!out || (!Array.isArray(out.a_images) && !Array.isArray(out.b_images))) {
        return;
      }
      const aInfo = Array.isArray(out.a_images) ? out.a_images[0] || null : null;
      const bInfo = Array.isArray(out.b_images) ? out.b_images[0] || null : null;
      if (!aInfo && !bInfo) return;

      const meta = Array.isArray(out.meta) ? out.meta[0] || null : null;
      const rawNode = meta?.node_id || detail.display_node || detail.node;
      const nodeId = rawNode != null ? String(rawNode) : "";
      if (!nodeId) return;

      let wfSig = typeof meta?.wf_sig === "string" ? meta.wf_sig : "";
      if (!wfSig) {
        const curNode = app.graph?.getNodeById?.(Number(nodeId));
        if (curNode && curNode.type === NODE_CLASS) {
          wfSig = computeGraphSig(curNode.graph);
        }
      }
      storeBgResult(wfSig, nodeId, aInfo, bInfo);
    } catch {
      // Fail-safe
    }
  });
}

function buildViewUrl(info) {
  if (!info || !info.filename) return "";
  const params = new URLSearchParams({
    filename: info.filename,
    type: info.type || "temp",
    subfolder: info.subfolder || "",
  });
  return api.apiURL(`/view?${params.toString()}`);
}

function buildFastBitmapCanvas(img) {
  const nw = img.naturalWidth || 0;
  const nh = img.naturalHeight || 0;
  if (nw <= 0 || nh <= 0) return img;
  const longest = Math.max(nw, nh);
  if (longest <= MAX_CACHE_EDGE) return img;
  const scale = MAX_CACHE_EDGE / longest;
  const cw = Math.max(1, Math.round(nw * scale));
  const ch = Math.max(1, Math.round(nh * scale));
  const off = document.createElement("canvas");
  off.width = cw;
  off.height = ch;
  const ctx = off.getContext("2d");
  if (!ctx) return img;
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(img, 0, 0, cw, ch);
  return off;
}

function createImageSlot(info, onReady) {
  const url = buildViewUrl(info);
  if (!url) return null;
  const img = new Image();
  const slot = { info, url, img, surface: null, w: 0, h: 0, loaded: false };
  img.onload = () => {
    slot.w = img.naturalWidth || 0;
    slot.h = img.naturalHeight || 0;
    slot.surface = buildFastBitmapCanvas(img);
    slot.loaded = true;
    onReady();
  };
  img.src = url;
  return slot;
}

function setupCompareNode(node) {
  node.properties = node.properties || {};

  const state = {
    mode: node.properties.compare_mode || "slide", // "slide" | "hold" | "split"
    swapped: Boolean(node.properties.compare_swapped),
    ratio: 0.5,
    locked: false,
    holding: false,
    dragging: false,
    dragMoved: false,
    downX: 0,
    slotA: null,
    slotB: null,
    lastRect: null,
    rafId: 0,
    appliedBgVer: 0,
  };

  const scheduleRedraw = () => {
    if (state.rafId) return;
    state.rafId = window.requestAnimationFrame(() => {
      state.rafId = 0;
      node.setDirtyCanvas(true, false);
    });
  };

  const getActiveSlots = () => {
    const a = state.swapped ? state.slotB : state.slotA;
    const b = state.swapped ? state.slotA : state.slotB;
    return [a, b];
  };

  const loadFromStored = (aInfo, bInfo) => {
    const sameA = isSameImgInfo(aInfo, state.slotA?.info) && (!aInfo || Boolean(state.slotA));
    const sameB = isSameImgInfo(bInfo, state.slotB?.info) && (!bInfo || Boolean(state.slotB));
    if (sameA && sameB) {
      scheduleRedraw();
      return;
    }
    state.slotA = aInfo ? createImageSlot(aInfo, scheduleRedraw) : null;
    state.slotB = bInfo ? createImageSlot(bInfo, scheduleRedraw) : null;
    scheduleRedraw();
  };

  const applyStoredPair = (aInfo, bInfo, bgVer = 0) => {
    node.properties = node.properties || {};
    node.properties.hk_compare = { a: aInfo, b: bInfo };
    if (bgVer > state.appliedBgVer) {
      state.appliedBgVer = bgVer;
    }
    loadFromStored(aInfo, bInfo);
  };

  const syncFromBgCache = () => {
    const nId = node.id != null ? String(node.id) : "";
    if (!nId) return false;
    const wfSig = computeGraphSig(node.graph);
    if (wfSig) {
      const exact = _bgCache.get(`${wfSig}::${nId}`);
      if (exact && exact.ver > state.appliedBgVer) {
        applyStoredPair(exact.a || null, exact.b || null, exact.ver);
        return true;
      }
    }

    // Secondary fallback: ComfyUI's own nodeOutputs store (verified by wf_sig when available)
    const out = app.nodeOutputs?.[node.id] ?? app.nodeOutputs?.[nId];
    if (out && (Array.isArray(out.a_images) || Array.isArray(out.b_images))) {
      const outSig = out.meta?.[0]?.wf_sig || "";
      if (!outSig || !wfSig || outSig === wfSig) {
        const aInfo = Array.isArray(out.a_images) ? out.a_images[0] || null : null;
        const bInfo = Array.isArray(out.b_images) ? out.b_images[0] || null : null;
        if (aInfo || bInfo) {
          const sameA = isSameImgInfo(aInfo, state.slotA?.info) && (!aInfo || Boolean(state.slotA));
          const sameB = isSameImgInfo(bInfo, state.slotB?.info) && (!bInfo || Boolean(state.slotB));
          if (!sameA || !sameB) {
            applyStoredPair(aInfo, bInfo, state.appliedBgVer);
            return true;
          }
        }
      }
    }
    return false;
  };

  const getContentBounds = () => {
    const pad = 6;
    const slotCount = Math.max(node.inputs?.length || 0, node.outputs?.length || 0);
    const topY = Math.max(46, slotCount * 20 + 10);
    const availW = Math.max(10, (node.size?.[0] || 360) - pad * 2);
    const availH = Math.max(10, (node.size?.[1] || 360) - topY - pad);
    return { x: pad, y: topY, w: availW, h: availH };
  };

  const computeFitRect = (box, slot) => {
    if (!slot || slot.w <= 0 || slot.h <= 0) return null;
    const scale = Math.min(box.w / slot.w, box.h / slot.h);
    const dw = slot.w * scale;
    const dh = slot.h * scale;
    const dx = box.x + (box.w - dw) * 0.5;
    const dy = box.y + (box.h - dh) * 0.5;
    return { x: dx, y: dy, w: dw, h: dh };
  };

  const pointInRect = (pos, rect) => {
    if (!pos || !rect) return false;
    return (
      pos[0] >= rect.x &&
      pos[0] <= rect.x + rect.w &&
      pos[1] >= rect.y &&
      pos[1] <= rect.y + rect.h
    );
  };

  const updateRatioFromPos = (pos) => {
    const rect = state.lastRect;
    if (!pos || !rect || rect.w <= 1) return false;
    const next = Math.max(0, Math.min(1, (pos[0] - rect.x) / rect.w));
    if (Math.abs(next - state.ratio) > 0.0003) {
      state.ratio = next;
      scheduleRedraw();
    }
    return true;
  };

  node._hkCompareState = state;
  node._hkCompareRedraw = scheduleRedraw;
  node._hkCompareApplyStored = applyStoredPair;
  node._hkCompareSyncBg = syncFromBgCache;

  node._hkCompareApplyMessage = (message) => {
    const aInfo = Array.isArray(message?.a_images) ? message.a_images[0] || null : null;
    const bInfo = Array.isArray(message?.b_images) ? message.b_images[0] || null : null;
    const wfSig = message?.meta?.[0]?.wf_sig || computeGraphSig(node.graph);
    const nId = node.id != null ? String(node.id) : "";
    let ver = state.appliedBgVer;
    if (wfSig && nId && (aInfo || bInfo)) {
      _bgVerSeq += 1;
      ver = _bgVerSeq;
      const key = `${wfSig}::${nId}`;
      if (_bgCache.has(key)) _bgCache.delete(key);
      _bgCache.set(key, { a: aInfo, b: bInfo, ver });
      if (_bgCache.size > BG_CACHE_MAX) {
        const oldest = _bgCache.keys().next().value;
        if (oldest !== undefined) _bgCache.delete(oldest);
      }
    }
    applyStoredPair(aInfo, bInfo, ver);
  };

  node._hkCompareRestore = () => {
    node.properties = node.properties || {};
    state.mode = node.properties.compare_mode || "slide";
    state.swapped = Boolean(node.properties.compare_swapped);
    const saved = node.properties.hk_compare;
    if (saved && (saved.a || saved.b)) {
      loadFromStored(saved.a || null, saved.b || null);
    }
    // Defer sync to next tick so graph.configure() has finished populating all nodes for wf_sig
    window.setTimeout(() => {
      if (node.graph) syncFromBgCache();
    }, 0);
  };

  const origDrawFg = node.onDrawForeground;
  node.onDrawForeground = function (ctx) {
    origDrawFg?.apply(this, arguments);
    if (this.flags?.collapsed) return;

    syncFromBgCache();

    const [slotA, slotB] = getActiveSlots();
    const readyA = slotA?.loaded && slotA.surface ? slotA : null;
    const readyB = slotB?.loaded && slotB.surface ? slotB : null;

    if (!readyA && !readyB) {
      state.lastRect = null;
      return;
    }

    const box = getContentBounds();
    const hasBoth = Boolean(readyA && readyB);

    if (state.mode === "split" && hasBoth) {
      const gap = 3;
      const halfW = Math.max(4, (box.w - gap) * 0.5);
      const rectLeft = computeFitRect({ x: box.x, y: box.y, w: halfW, h: box.h }, readyA);
      const rectRight = computeFitRect({ x: box.x + halfW + gap, y: box.y, w: halfW, h: box.h }, readyB);
      state.lastRect = box;

      ctx.save();
      if (rectLeft) ctx.drawImage(readyA.surface, rectLeft.x, rectLeft.y, rectLeft.w, rectLeft.h);
      if (rectRight) ctx.drawImage(readyB.surface, rectRight.x, rectRight.y, rectRight.w, rectRight.h);

      const midX = Math.round(box.x + halfW + gap * 0.5) + 0.5;
      ctx.strokeStyle = "rgba(255, 255, 255, 0.22)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(midX, box.y);
      ctx.lineTo(midX, box.y + box.h);
      ctx.stroke();
      ctx.restore();
      return;
    }

    const primary = readyA || readyB;
    const rect = computeFitRect(box, primary);
    state.lastRect = rect;
    if (!rect) return;

    ctx.save();
    if (!hasBoth) {
      ctx.drawImage(primary.surface, rect.x, rect.y, rect.w, rect.h);
      ctx.restore();
      return;
    }

    if (state.mode === "hold") {
      const active = state.holding ? readyB : readyA;
      ctx.drawImage(active.surface, rect.x, rect.y, rect.w, rect.h);
      ctx.restore();
      return;
    }

    // Butter-smooth slide: sub-pixel clip + cached offscreen surfaces
    ctx.drawImage(readyB.surface, rect.x, rect.y, rect.w, rect.h);

    const splitX = rect.x + rect.w * state.ratio;
    ctx.save();
    ctx.beginPath();
    ctx.rect(rect.x, rect.y, Math.max(0, splitX - rect.x), rect.h);
    ctx.clip();
    ctx.drawImage(readyA.surface, rect.x, rect.y, rect.w, rect.h);
    ctx.restore();

    ctx.beginPath();
    ctx.strokeStyle = "rgba(0, 0, 0, 0.36)";
    ctx.lineWidth = 2;
    ctx.moveTo(splitX, rect.y);
    ctx.lineTo(splitX, rect.y + rect.h);
    ctx.stroke();

    ctx.beginPath();
    ctx.strokeStyle = state.locked ? "rgba(96, 165, 250, 0.96)" : "rgba(255, 255, 255, 0.92)";
    ctx.lineWidth = 1;
    ctx.moveTo(splitX, rect.y);
    ctx.lineTo(splitX, rect.y + rect.h);
    ctx.stroke();
    ctx.restore();
  };

  const origMouseMove = node.onMouseMove;
  node.onMouseMove = function (e, pos) {
    origMouseMove?.apply(this, arguments);
    if (state.mode !== "slide") return;
    const [slotA, slotB] = getActiveSlots();
    if (!slotA?.loaded || !slotB?.loaded) return;

    if (state.dragging) {
      if (Math.abs((pos?.[0] ?? 0) - state.downX) > 4) {
        state.dragMoved = true;
      }
      updateRatioFromPos(pos);
      return;
    }
    if (!state.locked && pointInRect(pos, state.lastRect)) {
      updateRatioFromPos(pos);
    }
  };

  const origMouseDown = node.onMouseDown;
  node.onMouseDown = function (e, pos) {
    if (e?.button === 0 && pointInRect(pos, state.lastRect)) {
      const [slotA, slotB] = getActiveSlots();
      if (slotA?.loaded && slotB?.loaded) {
        if (state.mode === "hold") {
          state.holding = true;
          scheduleRedraw();
          return true;
        }
        if (state.mode === "slide") {
          state.dragging = true;
          state.dragMoved = false;
          state.downX = pos?.[0] ?? 0;
          updateRatioFromPos(pos);
          return true;
        }
      }
    }
    return origMouseDown?.apply(this, arguments);
  };

  const origMouseUp = node.onMouseUp;
  node.onMouseUp = function () {
    if (state.dragging) {
      state.dragging = false;
      if (!state.dragMoved && state.mode === "slide") {
        state.locked = !state.locked;
        scheduleRedraw();
      }
    }
    if (state.holding) {
      state.holding = false;
      scheduleRedraw();
    }
    return origMouseUp?.apply(this, arguments);
  };

  const origMouseLeave = node.onMouseLeave;
  node.onMouseLeave = function () {
    state.dragging = false;
    if (state.holding) {
      state.holding = false;
      scheduleRedraw();
    }
    return origMouseLeave?.apply(this, arguments);
  };

  const origRemoved = node.onRemoved;
  node.onRemoved = function () {
    if (state.rafId) {
      window.cancelAnimationFrame(state.rafId);
      state.rafId = 0;
    }
    return origRemoved?.apply(this, arguments);
  };

  if (!node.size || node.size[0] < 280 || node.size[1] < 280) {
    node.setSize([Math.max(400, node.size?.[0] || 0), Math.max(440, node.size?.[1] || 0)]);
  }
}

app.registerExtension({
  name: "HshiKoi.ImageCompare",
  async setup() {
    installBgExecutionHook();
  },
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== NODE_CLASS) return;
    installBgExecutionHook();

    const origCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const res = origCreated?.apply(this, arguments);
      setupCompareNode(this);
      return res;
    };

    const origConfigure = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function () {
      const res = origConfigure?.apply(this, arguments);
      this._hkCompareRestore?.();
      return res;
    };

    const origExecuted = nodeType.prototype.onExecuted;
    nodeType.prototype.onExecuted = function (message) {
      const res = origExecuted?.apply(this, arguments);
      this._hkCompareApplyMessage?.(message);
      return res;
    };

    const origMenu = nodeType.prototype.getExtraMenuOptions;
    nodeType.prototype.getExtraMenuOptions = function (_, options) {
      origMenu?.apply(this, arguments);
      const st = this._hkCompareState;
      if (!st) return;

      const setMode = (mode) => {
        st.mode = mode;
        st.locked = false;
        st.holding = false;
        st.dragging = false;
        this.properties = this.properties || {};
        this.properties.compare_mode = mode;
        this._hkCompareRedraw?.();
      };

      options.push(
        null,
        { content: `${st.mode === "slide" ? "✓ " : ""}Slide`, callback: () => setMode("slide") },
        { content: `${st.mode === "hold" ? "✓ " : ""}Hold`, callback: () => setMode("hold") },
        { content: `${st.mode === "split" ? "✓ " : ""}Split`, callback: () => setMode("split") },
        {
          content: `Swap A / B${st.swapped ? " (Swapped)" : ""}`,
          callback: () => {
            st.swapped = !st.swapped;
            this.properties = this.properties || {};
            this.properties.compare_swapped = st.swapped;
            this._hkCompareRedraw?.();
          },
        }
      );
    };
  },
});
