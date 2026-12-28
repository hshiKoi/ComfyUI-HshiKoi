/* Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0) */
import { app } from "../../scripts/app.js";

const CSS_ID = "hshikoi-lumen-style";
const NODE_CLASS = "HshiGroupSwitch";

const MODE_ALWAYS = 0;
const MODE_NEVER = 2;
const MODE_BYPASS = 4;

const ICONS = {
  filter: `<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 3.5h11l-4.2 5v4l-2.6-1.3V8.5z"/></svg>`,
  arrow: `<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 8h9M9 4.5L12.5 8 9 11.5"/></svg>`,
  refresh: `<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M13.5 8a5.5 5.5 0 1 1-1.4-3.7"/><path d="M13.5 2.5v2.8h-2.8"/></svg>`,
};

function ensureStylesheet() {
  if (document.getElementById(CSS_ID)) return;
  const link = document.createElement("link");
  link.id = CSS_ID;
  link.rel = "stylesheet";
  link.href = new URL("./surface.css", import.meta.url).href;
  document.head.appendChild(link);
}

function hideConfigWidget(widget) {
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

function parseSwitchConfig(raw) {
  const defaults = { action: "mute", exclusive: false, filter: "" };
  try {
    const parsed = JSON.parse(raw || "{}");
    if (!parsed || typeof parsed !== "object") return defaults;
    return {
      action: parsed.action === "bypass" ? "bypass" : "mute",
      exclusive: Boolean(parsed.exclusive),
      filter: typeof parsed.filter === "string" ? parsed.filter : "",
    };
  } catch {
    return defaults;
  }
}

function getGroupNodes(group, excludeNode) {
  if (!group) return [];
  if (typeof group.recomputeInsideNodes === "function") {
    try {
      group.recomputeInsideNodes();
    } catch {
      // Fallback to geometric check below
    }
  }
  let nodes = Array.isArray(group._nodes) && group._nodes.length > 0 ? group._nodes : null;
  if (!nodes) {
    const allNodes = app.graph?._nodes || [];
    const gx = group.pos?.[0] ?? 0;
    const gy = group.pos?.[1] ?? 0;
    const gw = group.size?.[0] ?? 0;
    const gh = group.size?.[1] ?? 0;
    nodes = allNodes.filter((n) => {
      if (!n?.pos) return false;
      const nw = n.size?.[0] ?? 0;
      const nh = n.size?.[1] ?? 0;
      const cx = n.pos[0] + nw * 0.5;
      const cy = n.pos[1] + nh * 0.5;
      return cx >= gx && cx <= gx + gw && cy >= gy && cy <= gy + gh;
    });
  }
  return nodes.filter((n) => n && n !== excludeNode);
}

function matchesFilter(title, filterStr) {
  const raw = (filterStr || "").trim();
  if (!raw) return true;
  const lowerTitle = String(title || "").toLowerCase();
  const tokens = raw
    .split(/[,;\n]+/)
    .map((s) => s.trim())
    .filter(Boolean);

  const includes = [];
  const excludes = [];
  for (const tok of tokens) {
    if (tok.startsWith("!") && tok.length > 1) {
      excludes.push(tok.slice(1).toLowerCase());
    } else {
      includes.push(tok.toLowerCase());
    }
  }

  for (const ex of excludes) {
    if (lowerTitle.includes(ex)) return false;
  }
  if (includes.length > 0) {
    return includes.some((inc) => lowerTitle.includes(inc));
  }
  return true;
}

function isGroupEnabled(group, excludeNode) {
  const nodes = getGroupNodes(group, excludeNode);
  if (nodes.length === 0) return false;
  return nodes.some((n) => (n.mode ?? MODE_ALWAYS) === MODE_ALWAYS);
}

function setGroupEnabled(group, enabled, action, excludeNode) {
  const nodes = getGroupNodes(group, excludeNode);
  const offMode = action === "bypass" ? MODE_BYPASS : MODE_NEVER;
  const nextMode = enabled ? MODE_ALWAYS : offMode;
  for (const n of nodes) {
    n.mode = nextMode;
  }
}

function focusGroup(group) {
  const canvas = app.canvas;
  if (!canvas || !group) return;
  const gx = group.pos?.[0] ?? 0;
  const gy = group.pos?.[1] ?? 0;
  const gw = group.size?.[0] ?? 400;
  const gh = group.size?.[1] ?? 300;
  const cx = gx + gw * 0.5;
  const cy = gy + gh * 0.5;
  if (canvas.ds) {
    const w = canvas.canvas?.clientWidth || window.innerWidth;
    const h = canvas.canvas?.clientHeight || window.innerHeight;
    const scale = canvas.ds.scale || 1;
    canvas.ds.offset[0] = (w * 0.5) / scale - cx;
    canvas.ds.offset[1] = (h * 0.5) / scale - cy;
    canvas.setDirty(true, true);
  }
}

function mountGroupSwitch(node) {
  ensureStylesheet();

  const configWidget = node.widgets?.find((w) => w.name === "switch_config");
  hideConfigWidget(configWidget);

  let cfg = parseSwitchConfig(configWidget?.value);
  let showFilterBar = false;
  let lastSignature = "";

  const root = document.createElement("div");
  root.className = "hk-root hk-deck hk-grp-deck";

  const toolbar = document.createElement("div");
  toolbar.className = "hk-toolbar";

  const left = document.createElement("div");
  left.className = "hk-toolbar-left";

  const masterSwitch = document.createElement("button");
  masterSwitch.type = "button";
  masterSwitch.className = "hk-switch";
  masterSwitch.title = "Toggle all visible groups";

  const actionBtn = document.createElement("button");
  actionBtn.type = "button";
  actionBtn.className = "hk-btn";
  actionBtn.title = "Switch off-mode between Mute and Bypass";

  const exclusiveBtn = document.createElement("button");
  exclusiveBtn.type = "button";
  exclusiveBtn.className = "hk-btn";
  exclusiveBtn.title = "Single-select mode: enabling one group disables others";

  left.append(masterSwitch, actionBtn, exclusiveBtn);

  const right = document.createElement("div");
  right.className = "hk-toolbar-right";

  const filterBtn = document.createElement("button");
  filterBtn.type = "button";
  filterBtn.className = "hk-icon-btn";
  filterBtn.title = "Filter groups (e.g. Upscale or !Controls)";
  filterBtn.innerHTML = ICONS.filter;

  const refreshBtn = document.createElement("button");
  refreshBtn.type = "button";
  refreshBtn.className = "hk-icon-btn";
  refreshBtn.title = "Sync groups";
  refreshBtn.innerHTML = ICONS.refresh;

  right.append(filterBtn, refreshBtn);
  toolbar.append(left, right);

  const filterWrap = document.createElement("div");
  filterWrap.className = "hk-grp-filter";
  filterWrap.style.display = "none";

  const filterInput = document.createElement("input");
  filterInput.type = "text";
  filterInput.className = "hk-search";
  filterInput.placeholder = "Filter: Upscale, Refine  or  !Controls";
  filterInput.value = cfg.filter;
  filterWrap.appendChild(filterInput);

  const listEl = document.createElement("div");
  listEl.className = "hk-list hk-grp-list";
  listEl.addEventListener(
    "wheel",
    (ev) => {
      if (listEl.scrollHeight > listEl.clientHeight + 2) {
        ev.stopPropagation();
      }
    },
    { passive: true }
  );

  root.append(toolbar, filterWrap, listEl);

  const commit = () => {
    if (configWidget) {
      configWidget.value = JSON.stringify(cfg);
    }
    node.setDirtyCanvas(true, true);
  };

  const getVisibleGroups = () => {
    const groups = Array.isArray(app.graph?._groups) ? [...app.graph._groups] : [];
    groups.sort((a, b) => {
      const ay = a.pos?.[1] ?? 0;
      const by = b.pos?.[1] ?? 0;
      if (Math.abs(ay - by) > 60) return ay - by;
      return (a.pos?.[0] ?? 0) - (b.pos?.[0] ?? 0);
    });
    return groups.filter((g) => matchesFilter(g.title, cfg.filter));
  };

  const computeSignature = (groups) => {
    const parts = groups.map((g) => {
      const on = isGroupEnabled(g, node) ? "1" : "0";
      return `${g.title || ""}|${g.color || ""}|${on}`;
    });
    return `${cfg.action}|${cfg.exclusive}|${cfg.filter}|${showFilterBar}||${parts.join(";;")}`;
  };

  const render = (force = false) => {
    const groups = getVisibleGroups();
    const sig = computeSignature(groups);
    if (!force && sig === lastSignature) return;
    lastSignature = sig;

    const anyOn = groups.some((g) => isGroupEnabled(g, node));
    masterSwitch.className = `hk-switch ${groups.length > 0 && anyOn ? "is-on" : ""}`;
    actionBtn.textContent = cfg.action === "bypass" ? "Bypass" : "Mute";
    exclusiveBtn.textContent = cfg.exclusive ? "Single" : "Multi";
    exclusiveBtn.classList.toggle("hk-btn-primary", cfg.exclusive);
    filterBtn.classList.toggle("is-active", showFilterBar || Boolean(cfg.filter.trim()));
    filterWrap.style.display = showFilterBar ? "" : "none";

    listEl.innerHTML = "";
    if (groups.length === 0) {
      const empty = document.createElement("div");
      empty.className = "hk-empty";
      empty.textContent = cfg.filter.trim()
        ? "No matching groups"
        : "No groups on canvas";
      listEl.appendChild(empty);
      return;
    }

    const frag = document.createDocumentFragment();
    for (const group of groups) {
      const enabled = isGroupEnabled(group, node);
      const pill = document.createElement("div");
      pill.className = `hk-grp-pill${enabled ? " is-on" : ""}`;

      const toggleGroup = () => {
        const nextOn = !isGroupEnabled(group, node);
        if (nextOn && cfg.exclusive) {
          for (const other of groups) {
            setGroupEnabled(other, other === group, cfg.action, node);
          }
        } else {
          setGroupEnabled(group, nextOn, cfg.action, node);
        }
        app.graph?.setDirtyCanvas?.(true, true);
        render(true);
      };

      const mainArea = document.createElement("button");
      mainArea.type = "button";
      mainArea.className = "hk-grp-main";
      mainArea.addEventListener("click", toggleGroup);

      const dot = document.createElement("span");
      dot.className = "hk-grp-dot";
      dot.style.backgroundColor = group.color || "var(--hk-accent)";

      const label = document.createElement("span");
      label.className = "hk-name";
      label.textContent = group.title || "Untitled Group";
      label.title = label.textContent;

      const sw = document.createElement("span");
      sw.className = `hk-switch ${enabled ? "is-on" : ""}`;

      mainArea.append(dot, label, sw);

      const jumpBtn = document.createElement("button");
      jumpBtn.type = "button";
      jumpBtn.className = "hk-grp-jump";
      jumpBtn.title = "Focus group";
      jumpBtn.innerHTML = ICONS.arrow;
      jumpBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        focusGroup(group);
      });

      pill.append(mainArea, jumpBtn);
      frag.appendChild(pill);
    }

    listEl.appendChild(frag);
  };

  masterSwitch.addEventListener("click", () => {
    const groups = getVisibleGroups();
    if (groups.length === 0) return;
    const anyOn = groups.some((g) => isGroupEnabled(g, node));
    for (const g of groups) {
      setGroupEnabled(g, !anyOn, cfg.action, node);
    }
    app.graph?.setDirtyCanvas?.(true, true);
    render(true);
  });

  actionBtn.addEventListener("click", () => {
    cfg.action = cfg.action === "mute" ? "bypass" : "mute";
    commit();
    render(true);
  });

  exclusiveBtn.addEventListener("click", () => {
    cfg.exclusive = !cfg.exclusive;
    commit();
    render(true);
  });

  filterBtn.addEventListener("click", () => {
    showFilterBar = !showFilterBar;
    render(true);
    if (showFilterBar) requestAnimationFrame(() => filterInput.focus());
  });

  filterInput.addEventListener("input", () => {
    cfg.filter = filterInput.value;
    commit();
    render(true);
  });

  refreshBtn.addEventListener("click", () => render(true));

  const domWidget = node.addDOMWidget("hshikoi_group_switch", "custom", root, {
    serialize: false,
    hideOnZoom: false,
    onDraw: () => {
      const availW = Math.max(180, (node.size?.[0] || 340) - 20);
      if (domWidget.width && domWidget.width > availW + 2) domWidget.width = availW;
      root.style.maxWidth = `${availW}px`;
    },
  });
  domWidget.serialize = false;

  if (!node.size || node.size[0] < 280 || node.size[1] < 180) {
    node.setSize([Math.max(360, node.size?.[0] || 0), Math.max(220, node.size?.[1] || 0)]);
  }

  const syncTimer = window.setInterval(() => {
    if (!document.body.contains(root)) return;
    render(false);
  }, 800);

  const origRemoved = node.onRemoved;
  node.onRemoved = function () {
    window.clearInterval(syncTimer);
    return origRemoved?.apply(this, arguments);
  };

  node._hkReloadGroups = () => {
    cfg = parseSwitchConfig(configWidget?.value);
    filterInput.value = cfg.filter;
    render(true);
  };

  render(true);
}

app.registerExtension({
  name: "HshiKoi.GroupSwitch",
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== NODE_CLASS) return;

    const origCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const res = origCreated?.apply(this, arguments);
      mountGroupSwitch(this);
      return res;
    };

    const origConfigure = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function () {
      const res = origConfigure?.apply(this, arguments);
      this._hkReloadGroups?.();
      return res;
    };
  },
});
