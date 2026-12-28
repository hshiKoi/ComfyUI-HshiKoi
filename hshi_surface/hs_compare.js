/* Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0) */
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const CSS_ID = "hshikoi-lumen-style";
const NODE_CLASS = "HshiImageCompare";
const BG_CACHE_MAX = 64;

const _bgCache = new Map(); // `${wfSig}::${nodeId}` -> { a, b, ver }
let _bgVerSeq = 0;
let _bgHookInstalled = false;

function ensureStylesheet() {
  if (document.getElementById(CSS_ID)) return;
  const link = document.createElement("link");
  link.id = CSS_ID;
  link.rel = "stylesheet";
  link.href = new URL("./surface.css", import.meta.url).href;
  document.head.appendChild(link);
}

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

function computeFitRect(boxW, boxH, imgW, imgH) {
  if (boxW <= 1 || boxH <= 1 || imgW <= 0 || imgH <= 0) return null;
  const scale = Math.min(boxW / imgW, boxH / imgH);
  const w = imgW * scale;
  const h = imgH * scale;
  return {
    x: (boxW - w) * 0.5,
    y: (boxH - h) * 0.5,
    w,
    h,
  };
}

function findNodeInGraph(graph, nodeId) {
  if (!graph || !nodeId) return null;
  const numId = Number(nodeId);
  if (!Number.isNaN(numId)) {
    const byNum = graph.getNodeById?.(numId);
    if (byNum) return byNum;
  }
  return graph.getNodeById?.(nodeId) || null;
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

  const activeGraph = app.graph;
  if (activeGraph) {
    const activeSig = computeGraphSig(activeGraph);
    if (!wfSig || activeSig === wfSig) {
      const target = findNodeInGraph(activeGraph, nodeId);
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
        const curNode = findNodeInGraph(app.graph, nodeId);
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

function createImageSlot(info, onReady) {
  const url = buildViewUrl(info);
  if (!url) return null;
  const probe = new Image();
  const slot = { info, url, probe, w: 0, h: 0, loaded: false, failed: false };
  probe.onload = () => {
    slot.w = probe.naturalWidth || 0;
    slot.h = probe.naturalHeight || 0;
    slot.loaded = slot.w > 0 && slot.h > 0;
    slot.failed = !slot.loaded;
    onReady();
  };
  probe.onerror = () => {
    slot.loaded = false;
    slot.failed = true;
    onReady();
  };
  probe.src = url;
  return slot;
}

function disposeSlot(slot) {
  if (!slot?.probe) return;
  slot.probe.onload = null;
  slot.probe.onerror = null;
  slot.probe = null;
}

function syncImgEl(el, slot) {
  if (!slot || !slot.loaded || !slot.url) {
    el.classList.remove("is-visible");
    return false;
  }
  if (el.dataset.hkUrl !== slot.url) {
    el.dataset.hkUrl = slot.url;
    el.src = slot.url;
  }
  el.classList.add("is-visible");
  return true;
}

function setupCompareNode(node) {
  ensureStylesheet();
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
    rafId: 0,
    appliedBgVer: 0,
  };

  // DOM structure (100% compatible with both Classic LiteGraph and Nodes 2.0 Vue nodes)
  const stage = document.createElement("div");
  stage.className = "hk-root hk-compare-stage";

  const frame = document.createElement("div");
  frame.className = "hk-compare-frame";

  const imgB = document.createElement("img");
  imgB.className = "hk-compare-img hk-compare-img-b";
  imgB.alt = "";
  imgB.draggable = false;

  const imgA = document.createElement("img");
  imgA.className = "hk-compare-img hk-compare-img-a";
  imgA.alt = "";
  imgA.draggable = false;

  const dividerLine = document.createElement("div");
  dividerLine.className = "hk-compare-line";

  frame.append(imgB, imgA, dividerLine);

  const splitWrap = document.createElement("div");
  splitWrap.className = "hk-compare-split";

  const paneLeft = document.createElement("div");
  paneLeft.className = "hk-compare-split-pane";
  const splitImgA = document.createElement("img");
  splitImgA.alt = "";
  splitImgA.draggable = false;
  paneLeft.appendChild(splitImgA);

  const splitSep = document.createElement("div");
  splitSep.className = "hk-compare-split-sep";

  const paneRight = document.createElement("div");
  paneRight.className = "hk-compare-split-pane";
  const splitImgB = document.createElement("img");
  splitImgB.alt = "";
  splitImgB.draggable = false;
  paneRight.appendChild(splitImgB);

  splitWrap.append(paneLeft, splitSep, paneRight);
  stage.append(frame, splitWrap);

  const getActiveSlots = () => {
    const a = state.swapped ? state.slotB : state.slotA;
    const b = state.swapped ? state.slotA : state.slotB;
    return [a, b];
  };

  const applySlideVisual = () => {
    const rightPct = Math.max(0, Math.min(100, (1 - state.ratio) * 100));
    const leftPct = Math.max(0, Math.min(100, state.ratio * 100));
    imgA.style.clipPath = `inset(0 ${rightPct.toFixed(3)}% 0 0)`;
    dividerLine.style.left = `${leftPct.toFixed(3)}%`;
    dividerLine.classList.toggle("is-locked", state.locked);
  };

  const render = () => {
    const [slotA, slotB] = getActiveSlots();
    const readyA = slotA?.loaded ? slotA : null;
    const readyB = slotB?.loaded ? slotB : null;
    const hasBoth = Boolean(readyA && readyB);

    if (!readyA && !readyB) {
      frame.style.display = "none";
      splitWrap.classList.remove("is-visible");
      imgA.classList.remove("is-visible");
      imgB.classList.remove("is-visible");
      dividerLine.classList.remove("is-visible");
      return;
    }

    if (state.mode === "split" && hasBoth) {
      frame.style.display = "none";
      splitWrap.classList.add("is-visible");
      syncImgEl(splitImgA, readyA);
      syncImgEl(splitImgB, readyB);
      return;
    }

    splitWrap.classList.remove("is-visible");

    const boxW = stage.clientWidth;
    const boxH = stage.clientHeight;
    const primary = readyA || readyB;
    const rect = computeFitRect(boxW, boxH, primary.w, primary.h);
    if (!rect) {
      frame.style.display = "none";
      return;
    }

    frame.style.display = "block";
    frame.style.left = `${rect.x}px`;
    frame.style.top = `${rect.y}px`;
    frame.style.width = `${rect.w}px`;
    frame.style.height = `${rect.h}px`;
    frame.classList.toggle("is-slide", hasBoth && state.mode === "slide");
    frame.classList.toggle("is-hold", hasBoth && state.mode === "hold");

    if (!hasBoth) {
      syncImgEl(imgB, primary);
      imgA.classList.remove("is-visible");
      imgA.style.clipPath = "";
      dividerLine.classList.remove("is-visible");
      return;
    }

    if (state.mode === "hold") {
      syncImgEl(imgB, state.holding ? readyB : readyA);
      imgA.classList.remove("is-visible");
      imgA.style.clipPath = "";
      dividerLine.classList.remove("is-visible");
      return;
    }

    // Slide mode: bottom = B (right), top = A (left, clipped)
    syncImgEl(imgB, readyB);
    syncImgEl(imgA, readyA);
    dividerLine.classList.add("is-visible");
    applySlideVisual();
  };

  const scheduleRender = () => {
    if (state.rafId) return;
    state.rafId = window.requestAnimationFrame(() => {
      state.rafId = 0;
      render();
    });
  };

  const updateRatioFromClientX = (clientX) => {
    const rect = frame.getBoundingClientRect();
    if (!rect || rect.width <= 1) return false;
    const next = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    if (Math.abs(next - state.ratio) > 0.0003) {
      state.ratio = next;
      if (!state.rafId) {
        state.rafId = window.requestAnimationFrame(() => {
          state.rafId = 0;
          applySlideVisual();
        });
      }
    }
    return true;
  };

  const loadFromStored = (aInfo, bInfo) => {
    const sameA = isSameImgInfo(aInfo, state.slotA?.info) && (!aInfo || Boolean(state.slotA));
    const sameB = isSameImgInfo(bInfo, state.slotB?.info) && (!bInfo || Boolean(state.slotB));
    if (sameA && sameB) {
      scheduleRender();
      return;
    }
    if (!sameA) {
      disposeSlot(state.slotA);
      state.slotA = aInfo ? createImageSlot(aInfo, scheduleRender) : null;
    }
    if (!sameB) {
      disposeSlot(state.slotB);
      state.slotB = bInfo ? createImageSlot(bInfo, scheduleRender) : null;
    }
    scheduleRender();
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

  // Pointer interactions on the fitted image frame (zoom-invariant via getBoundingClientRect)
  frame.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0) return;
    const [slotA, slotB] = getActiveSlots();
    if (!slotA?.loaded || !slotB?.loaded) return;

    if (state.mode === "hold") {
      ev.preventDefault();
      ev.stopPropagation();
      state.holding = true;
      frame.setPointerCapture?.(ev.pointerId);
      render();
      return;
    }
    if (state.mode === "slide") {
      ev.preventDefault();
      ev.stopPropagation();
      state.dragging = true;
      state.dragMoved = false;
      state.downX = ev.clientX;
      frame.setPointerCapture?.(ev.pointerId);
      updateRatioFromClientX(ev.clientX);
    }
  });

  frame.addEventListener("pointermove", (ev) => {
    if (state.mode !== "slide") return;
    const [slotA, slotB] = getActiveSlots();
    if (!slotA?.loaded || !slotB?.loaded) return;

    if (state.dragging) {
      ev.stopPropagation();
      if (Math.abs(ev.clientX - state.downX) > 4) {
        state.dragMoved = true;
      }
      updateRatioFromClientX(ev.clientX);
      return;
    }
    if (!state.locked) {
      updateRatioFromClientX(ev.clientX);
    }
  });

  const finishPointer = (ev) => {
    if (state.dragging) {
      ev.stopPropagation();
      state.dragging = false;
      try {
        frame.releasePointerCapture?.(ev.pointerId);
      } catch {
        // Ignore if not captured
      }
      if (!state.dragMoved && state.mode === "slide") {
        state.locked = !state.locked;
        applySlideVisual();
      }
    }
    if (state.holding) {
      ev.stopPropagation();
      state.holding = false;
      try {
        frame.releasePointerCapture?.(ev.pointerId);
      } catch {
        // Ignore if not captured
      }
      render();
    }
  };

  frame.addEventListener("pointerup", finishPointer);
  frame.addEventListener("pointercancel", finishPointer);
  stage.addEventListener("pointerenter", () => syncFromBgCache());

  const domWidget = node.addDOMWidget("hshikoi_compare_view", "custom", stage, {
    serialize: false,
    hideOnZoom: false,
    getMinHeight: () => 220,
    onDraw: () => {
      const availW = Math.max(180, (node.size?.[0] || 400) - 20);
      if (domWidget.width && domWidget.width > availW + 2) domWidget.width = availW;
      stage.style.maxWidth = `${availW}px`;
    },
  });
  domWidget.serialize = false;

  const ro = new ResizeObserver((entries) => {
    const cr = entries?.[0]?.contentRect;
    if (cr && cr.width > 2 && cr.height > 2) {
      syncFromBgCache();
      scheduleRender();
    }
  });
  ro.observe(stage);

  node._hkCompareState = state;
  node._hkCompareRedraw = scheduleRender;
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
    window.setTimeout(() => {
      if (node.graph) syncFromBgCache();
    }, 0);
  };

  const origRemoved = node.onRemoved;
  node.onRemoved = function () {
    ro.disconnect();
    if (state.rafId) {
      window.cancelAnimationFrame(state.rafId);
      state.rafId = 0;
    }
    disposeSlot(state.slotA);
    disposeSlot(state.slotB);
    state.slotA = null;
    state.slotB = null;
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
