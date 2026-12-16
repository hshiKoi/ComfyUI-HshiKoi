/* Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0) */
import { app } from "../../scripts/app.js";

const CSS_ID = "hshikoi-lumen-style";
const NODE_CLASS = "HshiSeed";
const MAX_SEED = 1125899906842624;

const ICONS = {
  shuffle: `<svg width="11" height="11" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2 4.5h2.5l6.5 7H14"/><path d="M11.8 9.3L14 11.5l-2.2 2.2"/><path d="M2 11.5h2.5l1.6-1.7M9.6 6.2l1.4-1.7H14"/><path d="M11.8 2.3L14 4.5l-2.2 2.2"/></svg>`,
  lock: `<svg width="11" height="11" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="3.5" y="7.5" width="9" height="6" rx="1.4"/><path d="M5.5 7.5V5.4a2.5 2.5 0 0 1 5 0v2.1"/></svg>`,
  rewind: `<svg width="11" height="11" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M3 8a5 5 0 1 0 1.5-3.5L3 6"/><path d="M3 3v3h3"/></svg>`,
};

function ensureStylesheet() {
  if (document.getElementById(CSS_ID)) return;
  const link = document.createElement("link");
  link.id = CSS_ID;
  link.rel = "stylesheet";
  link.href = new URL("./surface.css", import.meta.url).href;
  document.head.appendChild(link);
}

function randomFixedSeed(avoid = -1) {
  let next = Math.floor(Math.random() * MAX_SEED);
  if (next === avoid) {
    next = (next + 1 + Math.floor(Math.random() * 997)) % MAX_SEED;
  }
  return next;
}

function collectSeedNodes(graph, out = [], seen = new Set()) {
  if (!graph || seen.has(graph)) return out;
  seen.add(graph);
  const nodes = graph._nodes || graph.nodes || [];
  for (const node of nodes) {
    if (!node) continue;
    if (node.type === NODE_CLASS) {
      out.push(node);
    }
    if (node.subgraph) {
      collectSeedNodes(node.subgraph, out, seen);
    }
  }
  return out;
}

function mountSeedBar(node) {
  ensureStylesheet();

  const seedWidget = node.widgets?.find((w) => w.name === "seed");
  if (!seedWidget) return;

  node.properties = node.properties || {};
  let internalUpdate = false;
  let lastQueued = null;

  const wrap = document.createElement("div");
  wrap.className = "hk-root hk-seed-bar";

  const randomBtn = document.createElement("button");
  randomBtn.type = "button";
  randomBtn.className = "hk-btn";
  randomBtn.innerHTML = `${ICONS.shuffle}<span>Random</span>`;
  randomBtn.title = "Randomize to a new real seed on every run";

  const fixedBtn = document.createElement("button");
  fixedBtn.type = "button";
  fixedBtn.className = "hk-btn";
  fixedBtn.innerHTML = `${ICONS.lock}<span>Fixed</span>`;
  fixedBtn.title = "Lock current seed so it stays fixed";

  const lastBtn = document.createElement("button");
  lastBtn.type = "button";
  lastBtn.className = "hk-btn";
  lastBtn.innerHTML = `${ICONS.rewind}<span>Last</span>`;
  lastBtn.title = "Restore previous queued seed";

  wrap.append(randomBtn, fixedBtn, lastBtn);

  const getRecallSeed = () => {
    const cur = Number(seedWidget.value);
    const lastS = Number(node.properties?.last_seed);
    const prevS = Number(node.properties?.prev_seed);
    if (Number.isFinite(lastS) && lastS >= 0 && lastS !== cur) return lastS;
    if (Number.isFinite(prevS) && prevS >= 0 && prevS !== cur) return prevS;
    return null;
  };

  const syncUI = () => {
    const isRand = Boolean(node.properties?.randomize) || Number(seedWidget.value) < 0;
    randomBtn.classList.toggle("hk-btn-primary", isRand);
    fixedBtn.classList.toggle("hk-btn-primary", !isRand);

    const recall = getRecallSeed();
    lastBtn.disabled = recall === null;
    lastBtn.title = recall !== null ? `Restore seed: ${recall}` : "Run to record seed history";
  };

  const setSeedValue = (val, isRandMode) => {
    node.properties = node.properties || {};
    node.properties.randomize = Boolean(isRandMode);
    internalUpdate = true;
    try {
      seedWidget.value = val;
      seedWidget.callback?.(val);
    } finally {
      internalUpdate = false;
    }
    syncUI();
    node.setDirtyCanvas(true, true);
    app.graph?.setDirtyCanvas?.(true, true);
  };

  randomBtn.addEventListener("click", () => {
    const cur = Number(seedWidget.value);
    const alreadyRand = Boolean(node.properties?.randomize);
    if (alreadyRand || !Number.isFinite(cur) || cur < 0) {
      setSeedValue(randomFixedSeed(cur), true);
    } else {
      node.properties.randomize = true;
      syncUI();
      node.setDirtyCanvas(true, true);
    }
  });

  fixedBtn.addEventListener("click", () => {
    const cur = Number(seedWidget.value);
    const nextVal = Number.isFinite(cur) && cur >= 0 ? cur : randomFixedSeed();
    setSeedValue(nextVal, false);
  });

  lastBtn.addEventListener("click", () => {
    const recall = getRecallSeed();
    if (recall !== null) {
      setSeedValue(recall, false);
    }
  });

  const origCallback = seedWidget.callback;
  seedWidget.callback = function () {
    const res = origCallback?.apply(this, arguments);
    if (!internalUpdate) {
      const cur = Number(seedWidget.value);
      node.properties = node.properties || {};
      if (Number.isFinite(cur) && cur < 0) {
        setSeedValue(randomFixedSeed(), true);
        return res;
      }
      if (Number.isFinite(cur) && cur >= 0) {
        node.properties.randomize = false;
      }
      syncUI();
    }
    return res;
  };

  const domWidget = node.addDOMWidget("hshikoi_seed_controls", "custom", wrap, {
    serialize: false,
    hideOnZoom: false,
    getMinHeight: () => 34,
    onDraw: () => {
      const availW = Math.max(180, (node.size?.[0] || 240) - 20);
      if (domWidget.width && domWidget.width > availW + 2) domWidget.width = availW;
      wrap.style.maxWidth = `${availW}px`;
    },
  });
  domWidget.serialize = false;

  if (!node.size || node.size[0] < 240 || node.size[1] < 110) {
    node.setSize([Math.max(260, node.size?.[0] || 0), 114]);
  }

  node._hkSyncSeed = syncUI;

  node._hkInitState = () => {
    node.properties = node.properties || {};
    const cur = Number(seedWidget.value);
    if (!Number.isFinite(cur) || cur < 0) {
      setSeedValue(randomFixedSeed(), true);
      return;
    }
    if (typeof node.properties.randomize !== "boolean") {
      node.properties.randomize = false;
    }
    syncUI();
  };

  node._hkBeforeQueue = () => {
    node.properties = node.properties || {};
    const cur = Number(seedWidget.value);
    const isRand = Boolean(node.properties.randomize) || !Number.isFinite(cur) || cur < 0;

    if (isRand) {
      if (lastQueued !== null && Number.isFinite(lastQueued) && lastQueued >= 0) {
        node.properties.prev_seed = lastQueued;
      }
      const next = randomFixedSeed(cur);
      lastQueued = next;
      node.properties.last_seed = next;
      setSeedValue(next, true);
      return true;
    }

    if (Number.isFinite(cur) && cur >= 0) {
      if (lastQueued !== null && lastQueued !== cur) {
        node.properties.prev_seed = lastQueued;
      }
      lastQueued = cur;
      node.properties.last_seed = cur;
      syncUI();
    }
    return false;
  };

  node._hkRecordSeed = (val) => {
    const n = Number(val);
    if (!Number.isFinite(n) || n < 0) return;
    node.properties = node.properties || {};
    if (lastQueued !== null && lastQueued !== n) {
      node.properties.prev_seed = lastQueued;
    }
    lastQueued = n;
    node.properties.last_seed = n;
    if (Number(seedWidget.value) < 0) {
      setSeedValue(n, Boolean(node.properties.randomize));
    } else {
      syncUI();
    }
  };

  node._hkInitState();
}

app.registerExtension({
  name: "HshiKoi.Seed",
  setup() {
    if (app._hshiSeedHooked || typeof app.graphToPrompt !== "function") return;
    app._hshiSeedHooked = true;

    const origGraphToPrompt = app.graphToPrompt;
    app.graphToPrompt = async function (...args) {
      const rolledIds = new Set();
      try {
        const seedNodes = collectSeedNodes(app.graph);
        for (const node of seedNodes) {
          if (node.mode === 2 || node.mode === 4) continue;
          if (typeof node._hkBeforeQueue === "function" && node._hkBeforeQueue()) {
            rolledIds.add(node.id);
          }
        }
      } catch (err) {
        console.warn("[HshiKoi] Seed pre-queue hook skipped:", err);
      }

      const result = await origGraphToPrompt.apply(this, args);

      if (rolledIds.size > 0 && Array.isArray(result?.workflow?.nodes)) {
        for (const wfNode of result.workflow.nodes) {
          if (wfNode && rolledIds.has(wfNode.id)) {
            wfNode.properties = { ...(wfNode.properties || {}), randomize: false };
          }
        }
      }
      return result;
    };
  },
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== NODE_CLASS) return;

    const origCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const res = origCreated?.apply(this, arguments);
      mountSeedBar(this);
      return res;
    };

    const origConfigure = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function () {
      const res = origConfigure?.apply(this, arguments);
      this._hkInitState?.();
      return res;
    };

    const origExecuted = nodeType.prototype.onExecuted;
    nodeType.prototype.onExecuted = function (message) {
      const res = origExecuted?.apply(this, arguments);
      const val = message?.seed?.[0];
      if (val !== undefined) {
        this._hkRecordSeed?.(val);
      }
      return res;
    };
  },
});
