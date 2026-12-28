/* Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0) */
import { app } from "../../scripts/app.js";

const CSS_ID = "hshikoi-lumen-style";
const NODE_CLASS = "HshiPromptComposer";
const RATIO_BASE_KEY = "hshikoi_prompt_base_ratio_v2";
const RATIO_NEG_KEY = "hshikoi_prompt_neg_ratio_v2";

function ensureStylesheet() {
  if (document.getElementById(CSS_ID)) return;
  const link = document.createElement("link");
  link.id = CSS_ID;
  link.rel = "stylesheet";
  link.href = new URL("./surface.css", import.meta.url).href;
  document.head.appendChild(link);
}

function loadRatio(key, fallback) {
  try {
    const val = parseFloat(window.localStorage.getItem(key) || "");
    if (Number.isFinite(val)) return Math.max(0.14, Math.min(0.75, val));
  } catch {
    // Ignore storage errors
  }
  return fallback;
}

function saveRatio(key, ratio) {
  try {
    window.localStorage.setItem(key, String(Math.round(ratio * 1000) / 1000));
  } catch {
    // Ignore storage errors
  }
}

function hideNativeWidget(widget) {
  if (!widget) return;
  if (!widget._hkOrigType) widget._hkOrigType = widget.type;
  widget.type = "hidden";
  widget.hidden = true;
  widget.serialize = true;
  if (!widget.options) widget.options = {};
  widget.options.hidden = true;
  widget.options.canvasOnly = true;
  widget.options.hideInPanel = true;
  widget.options.serialize = true;
  widget.computeSize = () => [0, -4];
  widget.computeLayoutSize = () => ({ minHeight: 0, maxHeight: 0, minWidth: 0 });
  widget.draw = () => {};
  if (widget.inputEl) {
    widget.inputEl.style.display = "none";
    widget.inputEl.hidden = true;
  }
  if (widget.element) {
    widget.element.style.display = "none";
    widget.element.hidden = true;
  }
}

function parseConfig(raw) {
  const defaults = {
    use_base: true,
    use_triggers: true,
    trigger_position: "after_base",
    separator: "comma_space",
    clean_punctuation: true,
    show_negative: false,
  };
  try {
    const data = JSON.parse(raw || "{}");
    if (!data || typeof data !== "object") return defaults;
    return {
      use_base: data.use_base !== false,
      use_triggers: data.use_triggers !== false,
      trigger_position: ["after_base", "prefix", "suffix"].includes(data.trigger_position)
        ? data.trigger_position
        : "after_base",
      separator: ["comma_space", "space", "newline"].includes(data.separator)
        ? data.separator
        : "comma_space",
      clean_punctuation: data.clean_punctuation !== false,
      show_negative: Boolean(data.show_negative),
    };
  } catch {
    return defaults;
  }
}

function mountDualPromptUI(node) {
  ensureStylesheet();

  const baseWidget = node.widgets?.find((w) => w.name === "base_prompt");
  const sceneWidget = node.widgets?.find((w) => w.name === "scene_prompt");
  const negWidget = node.widgets?.find((w) => w.name === "negative_prompt");
  const cfgWidget = node.widgets?.find((w) => w.name === "composer_config");
  if (!baseWidget || !sceneWidget) return;

  hideNativeWidget(baseWidget);
  hideNativeWidget(sceneWidget);
  hideNativeWidget(negWidget);
  hideNativeWidget(cfgWidget);

  let cfg = parseConfig(cfgWidget?.value);
  let baseRatio = loadRatio(RATIO_BASE_KEY, 0.28);
  let negRatio = loadRatio(RATIO_NEG_KEY, 0.24);

  const root = document.createElement("div");
  root.className = "hk-root hk-prompt-split";

  // 1. Base / Style Pane
  const topPane = document.createElement("div");
  topPane.className = "hk-prompt-pane";

  const topHead = document.createElement("div");
  topHead.className = "hk-prompt-pane-head";

  const topLeft = document.createElement("div");
  topLeft.className = "hk-prompt-head-left";
  const baseToggle = document.createElement("button");
  baseToggle.type = "button";
  baseToggle.className = "hk-switch is-on";
  baseToggle.title = "Enable or mute Base style prompt";
  const topTitle = document.createElement("span");
  topTitle.textContent = "Base";
  topLeft.append(baseToggle, topTitle);

  const topCount = document.createElement("span");
  topCount.className = "hk-count";
  topHead.append(topLeft, topCount);

  const baseArea = document.createElement("textarea");
  baseArea.className = "hk-prompt-area";
  baseArea.placeholder = "Fixed style / quality / trigger words";
  baseArea.spellcheck = false;
  topPane.append(topHead, baseArea);

  const divider1 = document.createElement("div");
  divider1.className = "hk-prompt-divider";
  divider1.title = "Drag to resize Base height (double-click to reset)";

  // 2. Main Prompt Pane
  const mainPane = document.createElement("div");
  mainPane.className = "hk-prompt-pane";

  const mainHead = document.createElement("div");
  mainHead.className = "hk-prompt-pane-head";
  const mainTitle = document.createElement("span");
  mainTitle.textContent = "Prompt";

  const mainRight = document.createElement("div");
  mainRight.className = "hk-prompt-head-left";
  const mainCount = document.createElement("span");
  mainCount.className = "hk-count";

  const baseToggleBtn = document.createElement("button");
  baseToggleBtn.type = "button";
  baseToggleBtn.className = "hk-mini-pill";
  baseToggleBtn.title = "Toggle Base Prompt pane";

  const negToggleBtn = document.createElement("button");
  negToggleBtn.type = "button";
  negToggleBtn.className = "hk-mini-pill";
  negToggleBtn.title = "Toggle Negative Prompt pane";
  mainRight.append(mainCount, baseToggleBtn, negToggleBtn);
  mainHead.append(mainTitle, mainRight);

  const sceneArea = document.createElement("textarea");
  sceneArea.className = "hk-prompt-area";
  sceneArea.placeholder = "Scene / subject / editing prompt";
  sceneArea.spellcheck = false;
  mainPane.append(mainHead, sceneArea);

  // 3. Second Resizable Divider + Negative Prompt Pane
  const divider2 = document.createElement("div");
  divider2.className = "hk-prompt-divider";
  divider2.title = "Drag to resize Negative height (double-click to reset)";

  const negPane = document.createElement("div");
  negPane.className = "hk-prompt-pane";

  const negHead = document.createElement("div");
  negHead.className = "hk-prompt-pane-head";
  const negTitle = document.createElement("span");
  negTitle.textContent = "Negative";
  const negCount = document.createElement("span");
  negCount.className = "hk-count";
  negHead.append(negTitle, negCount);

  const negArea = document.createElement("textarea");
  negArea.className = "hk-prompt-area";
  negArea.placeholder = "Negative prompt (leave empty for auto zero-out)";
  negArea.spellcheck = false;
  negPane.append(negHead, negArea);

  root.append(topPane, divider1, mainPane, divider2, negPane);

  const commitConfig = () => {
    if (cfgWidget) {
      cfgWidget.value = JSON.stringify(cfg);
      cfgWidget.callback?.(cfgWidget.value);
    }
    node.setDirtyCanvas(true, true);
  };

  const applyLayout = () => {
    const showBase = Boolean(cfg.use_base);
    const hasBaseText = (baseArea.value || "").trim().length > 0;
    topPane.style.display = showBase ? "flex" : "none";
    divider1.style.display = showBase ? "flex" : "none";
    baseToggleBtn.textContent = showBase ? "Base ✓" : "+ Base";
    baseToggleBtn.title = !showBase && hasBaseText
      ? "Show & enable Base prompt (contains muted text)"
      : "Toggle & mute Base prompt";
    baseToggleBtn.classList.toggle("is-active", showBase);

    const showNeg = Boolean(cfg.show_negative);
    const hasNegText = (negArea.value || "").trim().length > 0;
    divider2.style.display = showNeg ? "flex" : "none";
    negPane.style.display = showNeg ? "flex" : "none";
    negToggleBtn.textContent = showNeg ? "Neg ✓" : "+ Neg";
    negToggleBtn.title = !showNeg && hasNegText
      ? "Show & enable Negative prompt (contains muted text)"
      : "Toggle & mute Negative prompt";
    negToggleBtn.classList.toggle("is-active", showNeg);

    const minMain = 0.22;
    if (showBase && showNeg) {
      const clampedBase = Math.max(0.14, Math.min(1 - minMain - 0.14, baseRatio));
      const clampedNeg = Math.max(0.14, Math.min(1 - minMain - clampedBase, negRatio));
      const basePct = Math.round(clampedBase * 1000) / 10;
      const negPct = Math.round(clampedNeg * 1000) / 10;
      topPane.style.flex = `0 0 calc(${basePct}% - 3.5px)`;
      mainPane.style.flex = "1 1 0";
      negPane.style.flex = `0 0 calc(${negPct}% - 3.5px)`;
    } else if (showBase) {
      const clampedBase = Math.max(0.14, Math.min(0.84, baseRatio));
      const basePct = Math.round(clampedBase * 1000) / 10;
      topPane.style.flex = `0 0 calc(${basePct}% - 3.5px)`;
      mainPane.style.flex = "1 1 0";
    } else if (showNeg) {
      const clampedNeg = Math.max(0.14, Math.min(1 - minMain, negRatio));
      const negPct = Math.round(clampedNeg * 1000) / 10;
      mainPane.style.flex = "1 1 0";
      negPane.style.flex = `0 0 calc(${negPct}% - 3.5px)`;
    } else {
      mainPane.style.flex = "1 1 0";
    }

    baseToggle.className = `hk-switch ${showBase ? "is-on" : ""}`;
    topPane.classList.toggle("is-muted", !showBase);
  };

  const updateCounts = () => {
    const bLen = (baseArea.value || "").trim().length;
    const sLen = (sceneArea.value || "").trim().length;
    const nLen = (negArea.value || "").trim().length;
    topCount.textContent = bLen > 0 ? `${bLen}` : "";
    mainCount.textContent = sLen > 0 ? `${sLen}` : "";
    negCount.textContent = nLen > 0 ? `${nLen}` : "";
  };

  const syncFromWidgets = () => {
    let hasExplicitShowNeg = false;
    try {
      const parsedRaw = JSON.parse(cfgWidget?.value || "{}");
      hasExplicitShowNeg = Boolean(
        parsedRaw &&
          typeof parsedRaw === "object" &&
          Object.prototype.hasOwnProperty.call(parsedRaw, "show_negative")
      );
    } catch {
      hasExplicitShowNeg = false;
    }
    cfg = parseConfig(cfgWidget?.value);
    baseArea.value = String(baseWidget.value ?? "");
    sceneArea.value = String(sceneWidget.value ?? "");
    negArea.value = String(negWidget?.value ?? "");
    if (!hasExplicitShowNeg && negArea.value.trim().length > 0 && !cfg.show_negative) {
      cfg.show_negative = true;
    }
    applyLayout();
    updateCounts();
  };

  const toggleBase = (ev) => {
    ev.stopPropagation();
    cfg.use_base = !cfg.use_base;
    commitConfig();
    applyLayout();
  };
  baseToggle.addEventListener("click", toggleBase);
  baseToggleBtn.addEventListener("click", toggleBase);

  negToggleBtn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    cfg.show_negative = !cfg.show_negative;
    commitConfig();
    applyLayout();
  });

  baseArea.addEventListener("input", () => {
    baseWidget.value = baseArea.value;
    baseWidget.callback?.(baseWidget.value);
    updateCounts();
    node.setDirtyCanvas(true, false);
  });

  sceneArea.addEventListener("input", () => {
    sceneWidget.value = sceneArea.value;
    sceneWidget.callback?.(sceneWidget.value);
    updateCounts();
    node.setDirtyCanvas(true, false);
  });

  negArea.addEventListener("input", () => {
    if (negWidget) {
      negWidget.value = negArea.value;
      negWidget.callback?.(negWidget.value);
    }
    updateCounts();
    node.setDirtyCanvas(true, false);
  });

  for (const area of [baseArea, sceneArea, negArea]) {
    area.addEventListener(
      "wheel",
      (ev) => {
        if (area.scrollHeight > area.clientHeight + 2) {
          ev.stopPropagation();
        }
      },
      { passive: true }
    );
  }

  // Divider 1: Base / Prompt
  let drag1 = false;
  divider1.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0) return;
    ev.stopPropagation();
    ev.preventDefault();
    drag1 = true;
    divider1.classList.add("is-dragging");
    divider1.setPointerCapture(ev.pointerId);
  });
  divider1.addEventListener("pointermove", (ev) => {
    if (!drag1) return;
    ev.stopPropagation();
    const rect = root.getBoundingClientRect();
    if (rect.height <= 60) return;
    const maxR = cfg.show_negative ? Math.max(0.2, 1 - 0.22 - negRatio) : 0.84;
    baseRatio = Math.max(0.14, Math.min(maxR, (ev.clientY - rect.top) / rect.height));
    applyLayout();
  });
  const stop1 = (ev) => {
    if (!drag1) return;
    drag1 = false;
    ev.stopPropagation();
    divider1.classList.remove("is-dragging");
    saveRatio(RATIO_BASE_KEY, baseRatio);
  };
  divider1.addEventListener("pointerup", stop1);
  divider1.addEventListener("pointercancel", stop1);
  divider1.addEventListener("dblclick", (ev) => {
    ev.stopPropagation();
    baseRatio = 0.28;
    applyLayout();
    saveRatio(RATIO_BASE_KEY, baseRatio);
  });

  // Divider 2: Prompt / Negative
  let drag2 = false;
  divider2.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0) return;
    ev.stopPropagation();
    ev.preventDefault();
    drag2 = true;
    divider2.classList.add("is-dragging");
    divider2.setPointerCapture(ev.pointerId);
  });
  divider2.addEventListener("pointermove", (ev) => {
    if (!drag2) return;
    ev.stopPropagation();
    const rect = root.getBoundingClientRect();
    if (rect.height <= 60) return;
    const maxNeg = cfg.use_base ? Math.max(0.2, 1 - 0.22 - baseRatio) : 0.78;
    negRatio = Math.max(0.14, Math.min(maxNeg, (rect.bottom - ev.clientY) / rect.height));
    applyLayout();
  });
  const stop2 = (ev) => {
    if (!drag2) return;
    drag2 = false;
    ev.stopPropagation();
    divider2.classList.remove("is-dragging");
    saveRatio(RATIO_NEG_KEY, negRatio);
  };
  divider2.addEventListener("pointerup", stop2);
  divider2.addEventListener("pointercancel", stop2);
  divider2.addEventListener("dblclick", (ev) => {
    ev.stopPropagation();
    negRatio = 0.24;
    applyLayout();
    saveRatio(RATIO_NEG_KEY, negRatio);
  });

  const domWidget = node.addDOMWidget("hshikoi_prompt_split", "custom", root, {
    serialize: false,
    hideOnZoom: false,
    getMinHeight: () => 260,
    onDraw: () => {
      const availW = Math.max(180, (node.size?.[0] || 420) - 20);
      if (domWidget.width && domWidget.width > availW + 2) domWidget.width = availW;
      root.style.maxWidth = `${availW}px`;
    },
  });
  domWidget.serialize = false;

  if (!node.size || node.size[0] < 360 || node.size[1] < 360) {
    node.setSize([Math.max(440, node.size?.[0] || 0), Math.max(480, node.size?.[1] || 0)]);
  }

  node._hkPromptCfg = () => cfg;
  node._hkPromptMutate = (fn) => {
    fn(cfg);
    commitConfig();
    applyLayout();
  };
  node._hkSyncPromptUI = syncFromWidgets;

  syncFromWidgets();
}

app.registerExtension({
  name: "HshiKoi.PromptComposer",
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== NODE_CLASS) return;

    const origCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const res = origCreated?.apply(this, arguments);
      mountDualPromptUI(this);
      return res;
    };

    const origConfigure = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function () {
      const res = origConfigure?.apply(this, arguments);
      this._hkSyncPromptUI?.();
      return res;
    };

    const origMenu = nodeType.prototype.getExtraMenuOptions;
    nodeType.prototype.getExtraMenuOptions = function (_, options) {
      origMenu?.apply(this, arguments);
      const cfg = this._hkPromptCfg?.();
      if (!cfg) return;

      options.push(
        null,
        {
          content: `${cfg.use_base ? "✓ " : ""}Show Base Prompt`,
          callback: () => this._hkPromptMutate?.((c) => { c.use_base = !c.use_base; }),
        },
        {
          content: `${cfg.show_negative ? "✓ " : ""}Show Negative Prompt`,
          callback: () => this._hkPromptMutate?.((c) => { c.show_negative = !c.show_negative; }),
        },
        {
          content: `${cfg.use_triggers ? "✓ " : ""}Include LoRA Triggers`,
          callback: () => this._hkPromptMutate?.((c) => { c.use_triggers = !c.use_triggers; }),
        },
        {
          content: `${cfg.clean_punctuation ? "✓ " : ""}Clean Punctuation`,
          callback: () => this._hkPromptMutate?.((c) => { c.clean_punctuation = !c.clean_punctuation; }),
        },
        {
          content: "Separator",
          submenu: {
            options: [
              {
                content: `${cfg.separator === "comma_space" ? "✓ " : ""}Comma (, )`,
                callback: () => this._hkPromptMutate?.((c) => { c.separator = "comma_space"; }),
              },
              {
                content: `${cfg.separator === "newline" ? "✓ " : ""}New Line`,
                callback: () => this._hkPromptMutate?.((c) => { c.separator = "newline"; }),
              },
              {
                content: `${cfg.separator === "space" ? "✓ " : ""}Space`,
                callback: () => this._hkPromptMutate?.((c) => { c.separator = "space"; }),
              },
            ],
          },
        },
        {
          content: "Trigger Position",
          submenu: {
            options: [
              {
                content: `${cfg.trigger_position === "after_base" ? "✓ " : ""}After Base`,
                callback: () => this._hkPromptMutate?.((c) => { c.trigger_position = "after_base"; }),
              },
              {
                content: `${cfg.trigger_position === "prefix" ? "✓ " : ""}Start (Prefix)`,
                callback: () => this._hkPromptMutate?.((c) => { c.trigger_position = "prefix"; }),
              },
              {
                content: `${cfg.trigger_position === "suffix" ? "✓ " : ""}End (Suffix)`,
                callback: () => this._hkPromptMutate?.((c) => { c.trigger_position = "suffix"; }),
              },
            ],
          },
        }
      );
    };
  },
});
