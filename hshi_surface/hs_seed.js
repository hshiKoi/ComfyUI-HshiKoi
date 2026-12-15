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

function randomFixedSeed() {
  return Math.floor(Math.random() * MAX_SEED);
}

function mountSeedBar(node) {
  ensureStylesheet();

  const seedWidget = node.widgets?.find((w) => w.name === "seed");
  if (!seedWidget) return;

  const wrap = document.createElement("div");
  wrap.className = "hk-root hk-seed-bar";

  const randomBtn = document.createElement("button");
  randomBtn.type = "button";
  randomBtn.className = "hk-btn";
  randomBtn.innerHTML = `${ICONS.shuffle}<span>Random</span>`;
  randomBtn.title = "Randomize every run (-1)";

  const fixedBtn = document.createElement("button");
  fixedBtn.type = "button";
  fixedBtn.className = "hk-btn";
  fixedBtn.innerHTML = `${ICONS.lock}<span>Fixed</span>`;
  fixedBtn.title = "Generate a new fixed seed";

  const lastBtn = document.createElement("button");
  lastBtn.type = "button";
  lastBtn.className = "hk-btn";
  lastBtn.innerHTML = `${ICONS.rewind}<span>Last</span>`;
  lastBtn.title = "Lock last generated seed";

  wrap.append(randomBtn, fixedBtn, lastBtn);

  const syncUI = () => {
    const cur = Number(seedWidget.value);
    const isRand = Number.isFinite(cur) && cur < 0;
    randomBtn.classList.toggle("hk-btn-primary", isRand);

    const lastSeed = node.properties?.last_seed;
    const hasLast = Number.isFinite(Number(lastSeed)) && Number(lastSeed) >= 0;
    lastBtn.disabled = !hasLast;
    lastBtn.title = hasLast ? `Lock last seed: ${lastSeed}` : "Run once to capture seed";
  };

  const setSeed = (val) => {
    seedWidget.value = val;
    seedWidget.callback?.(val);
    syncUI();
    node.setDirtyCanvas(true, true);
  };

  randomBtn.addEventListener("click", () => setSeed(-1));
  fixedBtn.addEventListener("click", () => setSeed(randomFixedSeed()));
  lastBtn.addEventListener("click", () => {
    const lastSeed = Number(node.properties?.last_seed);
    if (Number.isFinite(lastSeed) && lastSeed >= 0) {
      setSeed(lastSeed);
    }
  });

  const origCallback = seedWidget.callback;
  seedWidget.callback = function () {
    const res = origCallback?.apply(this, arguments);
    syncUI();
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
  node._hkRecordSeed = (val) => {
    const n = Number(val);
    if (!Number.isFinite(n) || n < 0) return;
    node.properties = node.properties || {};
    node.properties.last_seed = n;
    syncUI();
  };

  syncUI();
}

app.registerExtension({
  name: "HshiKoi.Seed",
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
      this._hkSyncSeed?.();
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
