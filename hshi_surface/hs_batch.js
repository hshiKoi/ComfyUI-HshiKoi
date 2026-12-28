/* Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0) */
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const CSS_ID = "hshikoi-lumen-style";
const NODE_CLASS = "HshiBatchLoader";

function ensureStylesheet() {
  if (document.getElementById(CSS_ID)) return;
  const link = document.createElement("link");
  link.id = CSS_ID;
  link.rel = "stylesheet";
  link.href = new URL("./surface.css", import.meta.url).href;
  document.head.appendChild(link);
}

function setNodeWidget(node, name, value) {
  const w = node.widgets?.find((item) => item.name === name);
  if (!w) return false;
  w.value = value;
  w.callback?.(value);
  return true;
}

function getNodeWidget(node, name) {
  return node.widgets?.find((item) => item.name === name) || null;
}

let _cachedRoots = null;
let _rootsPromise = null;

function normalizePathForCheck(p) {
  let s = String(p ?? "").trim();
  if ((s.startsWith('"') && s.endsWith('"')) || (s.startsWith("'") && s.endsWith("'"))) {
    s = s.slice(1, -1).trim();
  }
  s = s.replace(/\\/g, "/");
  while (s.length > 1 && s.endsWith("/") && !/^[a-zA-Z]:\/$/.test(s)) {
    s = s.slice(0, -1);
  }
  return s;
}

function isPathOutsideRoots(rawPath) {
  const norm = normalizePathForCheck(rawPath);
  if (!norm) return false;
  if (norm.split("/").includes("..")) return true;
  const isAbs = /^[a-zA-Z]:/.test(norm) || norm.startsWith("/");
  if (!isAbs) return false;
  if (!Array.isArray(_cachedRoots) || !_cachedRoots.length) return false;
  const isWin = /^[a-zA-Z]:/.test(norm);
  const target = isWin ? norm.toLowerCase() : norm;
  for (const rootRaw of _cachedRoots) {
    const rNorm = normalizePathForCheck(rootRaw);
    if (!rNorm) continue;
    const rootCmp = isWin ? rNorm.toLowerCase() : rNorm;
    const prefix = rootCmp.endsWith("/") ? rootCmp : `${rootCmp}/`;
    if (target === rootCmp || target.startsWith(prefix)) {
      return false;
    }
  }
  return true;
}

function hasActiveOutsidePath(node) {
  const bImg = Boolean(getNodeWidget(node, "batch_images")?.value);
  const pImg = String(getNodeWidget(node, "image_path")?.value ?? "").trim();
  const bTxt = Boolean(getNodeWidget(node, "batch_text")?.value);
  const mTxt = String(getNodeWidget(node, "text_mode")?.value ?? "one_line");
  const pTxt = String(getNodeWidget(node, "text_path")?.value ?? "").trim();
  if (bImg && isPathOutsideRoots(pImg)) return true;
  if (bTxt && mTxt !== "match_image_txt" && isPathOutsideRoots(pTxt)) return true;
  return false;
}

function ensureAllowedRoots(onLoaded) {
  if (_cachedRoots !== null) return;
  if (!_rootsPromise) {
    _rootsPromise = fetchBatchSources()
      .catch(() => null)
      .finally(() => {
        _rootsPromise = null;
      });
  }
  if (typeof onLoaded === "function") {
    _rootsPromise.then(() => {
      if (_cachedRoots !== null) onLoaded();
    });
  }
}

function syncBatchBar(node, customText = null, isWarn = false) {
  const bar = node._hkBatchBar;
  if (!bar) return;
  if (typeof customText === "string" && customText.trim()) {
    bar.textContent = customText;
    bar.title = customText;
    bar.classList.toggle("is-warn", Boolean(isWarn));
    bar.classList.toggle("has-data", !isWarn);
    return;
  }
  const bImg = Boolean(getNodeWidget(node, "batch_images")?.value);
  const pImg = String(getNodeWidget(node, "image_path")?.value ?? "").trim();
  const bTxt = Boolean(getNodeWidget(node, "batch_text")?.value);
  const mTxt = String(getNodeWidget(node, "text_mode")?.value ?? "one_line");
  const pTxt = String(getNodeWidget(node, "text_path")?.value ?? "").trim();
  const idx = Number(getNodeWidget(node, "index")?.value ?? 0) || 0;

  let msg = "Passthrough · Click Pick or enter path";
  let warn = false;
  let active = false;
  if (bImg && !pImg) {
    msg = "⚠ Empty image_path · will stop on run";
    warn = true;
  } else if (bImg && isPathOutsideRoots(pImg)) {
    msg = "⚠ image_path outside input/output · move into input/ or click Pick";
    warn = true;
  } else if (bTxt && mTxt !== "match_image_txt" && !pTxt) {
    msg = "⚠ Empty text_path · will stop on run";
    warn = true;
  } else if (bTxt && mTxt !== "match_image_txt" && isPathOutsideRoots(pTxt)) {
    msg = "⚠ text_path outside input/output · move into input/ or click Pick";
    warn = true;
  } else if (!bImg && pImg) {
    msg = "⚠ Img batch OFF · using fallback";
    warn = true;
  } else if (!bTxt && pTxt && mTxt !== "match_image_txt") {
    msg = "⚠ Txt batch OFF · using fallback";
    warn = true;
  } else if (bImg || bTxt) {
    const tags = [];
    if (bImg) tags.push("Img ON");
    if (bTxt) tags.push("Txt ON");
    msg = `Ready · ${tags.join(" + ")} (idx ${idx})`;
    active = true;
  }
  bar.textContent = msg;
  bar.title = msg;
  bar.classList.toggle("is-warn", warn);
  bar.classList.toggle("has-data", active);
}

async function fetchBatchSources() {
  const fetcher = api?.fetchApi ? api.fetchApi.bind(api) : window.fetch.bind(window);
  const resp = await fetcher("/hshikoi/batch_sources", { cache: "no-store" });
  if (!resp.ok) {
    throw new Error(`HTTP ${resp.status}`);
  }
  const data = await resp.json();
  if (Array.isArray(data?.roots)) {
    _cachedRoots = data.roots
      .map((r) => String(r?.path ?? "").trim())
      .filter(Boolean);
  }
  return data;
}

function openSourcePickerModal(node, statusBar) {
  const existing = document.querySelector(".hk-batch-picker-overlay");
  if (existing) existing.remove();

  const overlay = document.createElement("div");
  overlay.className = "hk-overlay hk-batch-picker-overlay";

  const dialog = document.createElement("div");
  dialog.className = "hk-batch-modal";

  const header = document.createElement("div");
  header.className = "hk-batch-modal-head";

  const title = document.createElement("div");
  title.className = "hk-batch-modal-title";
  title.textContent = "Hshi Batch · Source Picker";

  const headActions = document.createElement("div");
  headActions.className = "hk-batch-modal-actions";

  const refreshBtn = document.createElement("button");
  refreshBtn.type = "button";
  refreshBtn.className = "hk-btn";
  refreshBtn.textContent = "Refresh";

  const closeBtn = document.createElement("button");
  closeBtn.type = "button";
  closeBtn.className = "hk-btn";
  closeBtn.textContent = "×";
  closeBtn.title = "Close (Esc)";

  headActions.append(refreshBtn, closeBtn);
  header.append(title, headActions);

  const rootsBox = document.createElement("div");
  rootsBox.className = "hk-batch-roots";
  rootsBox.textContent = "Scanning ComfyUI input/ & output/ directories...";

  const toolbar = document.createElement("div");
  toolbar.className = "hk-batch-toolbar";

  const tabBar = document.createElement("div");
  tabBar.className = "hk-batch-tabs";

  const searchInput = document.createElement("input");
  searchInput.type = "text";
  searchInput.className = "hk-batch-search";
  searchInput.placeholder = "Filter folder or .txt...";

  toolbar.append(tabBar, searchInput);

  const listWrap = document.createElement("div");
  listWrap.className = "hk-batch-list";

  const hint = document.createElement("div");
  hint.className = "hk-batch-hint";
  hint.textContent =
    "Confined to ComfyUI input/ & output/ (tip: add *.png at end of path to filter, or launch ComfyUI with --input-directory / --output-directory).";

  dialog.append(header, rootsBox, toolbar, listWrap, hint);
  overlay.append(dialog);
  document.body.appendChild(overlay);

  let activeTab = "images";
  let payload = { roots: [], image_dirs: [], text_files: [], text_dirs: [] };

  const close = () => {
    window.removeEventListener("keydown", onKey);
    overlay.remove();
  };

  const onKey = (ev) => {
    if (ev.key === "Escape") {
      ev.preventDefault();
      close();
    }
  };
  window.addEventListener("keydown", onKey);
  closeBtn.addEventListener("click", close);
  overlay.addEventListener("click", (ev) => {
    if (ev.target === overlay) close();
  });

  const renderTabs = () => {
    tabBar.innerHTML = "";
    const defs = [
      { key: "images", label: `Images (${payload.image_dirs.length})` },
      { key: "text_files", label: `.txt Files (${payload.text_files.length})` },
      { key: "text_dirs", label: `.txt Folders (${payload.text_dirs.length})` },
    ];
    for (const def of defs) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `hk-mini-pill${activeTab === def.key ? " is-active" : ""}`;
      btn.textContent = def.label;
      btn.addEventListener("click", () => {
        activeTab = def.key;
        renderTabs();
        renderList();
      });
      tabBar.appendChild(btn);
    }
  };

  const renderList = () => {
    listWrap.innerHTML = "";
    const q = searchInput.value.trim().toLowerCase();
    const items =
      activeTab === "images"
        ? payload.image_dirs
        : activeTab === "text_files"
          ? payload.text_files
          : payload.text_dirs;

    const filtered = q ? items.filter((it) => String(it.path || "").toLowerCase().includes(q)) : items;

    if (!filtered.length) {
      const empty = document.createElement("div");
      empty.className = "hk-batch-empty";
      empty.textContent = q
        ? "No matching entries."
        : "No files found inside ComfyUI input/ or output/. Place a folder or .txt inside input/ and click Refresh.";
      listWrap.appendChild(empty);
      return;
    }

    for (const item of filtered) {
      const row = document.createElement("button");
      row.type = "button";
      row.className = "hk-batch-item";

      const badgeRoot = document.createElement("span");
      badgeRoot.className = `hk-batch-root-tag is-${item.root || "input"}`;
      badgeRoot.textContent = item.root || "dir";

      const pathSpan = document.createElement("span");
      pathSpan.className = "hk-batch-item-path";
      pathSpan.textContent = item.path;
      pathSpan.title = item.path;

      const metaSpan = document.createElement("span");
      metaSpan.className = "hk-batch-item-meta";
      if (activeTab === "images") {
        metaSpan.textContent = `${item.count} imgs`;
      } else if (activeTab === "text_files") {
        metaSpan.textContent = `${item.size_kb} KB`;
      } else {
        metaSpan.textContent = `${item.count} .txt`;
      }

      row.append(badgeRoot, pathSpan, metaSpan);
      row.addEventListener("click", () => {
        let statusMsg = "";
        node._hkBatchInternal = true;
        try {
          if (activeTab === "images") {
            setNodeWidget(node, "image_path", item.path);
            setNodeWidget(node, "batch_images", true);
            setNodeWidget(node, "index", 0);
            statusMsg = `Img source: ${item.path} (${item.count})`;
          } else if (activeTab === "text_files") {
            setNodeWidget(node, "text_path", item.path);
            setNodeWidget(node, "text_mode", "one_line");
            setNodeWidget(node, "batch_text", true);
            setNodeWidget(node, "index", 0);
            statusMsg = `Line source: ${item.path}`;
          } else {
            setNodeWidget(node, "text_path", item.path);
            setNodeWidget(node, "text_mode", "one_file");
            setNodeWidget(node, "batch_text", true);
            setNodeWidget(node, "index", 0);
            statusMsg = `Doc source: ${item.path} (${item.count})`;
          }
        } finally {
          node._hkBatchInternal = false;
        }
        node._hkBatchSyncBaseline?.();
        syncBatchBar(node, statusMsg, false);
        node.setDirtyCanvas(true, true);
        close();
      });
      listWrap.appendChild(row);
    }
  };

  const loadSources = async () => {
    refreshBtn.disabled = true;
    listWrap.innerHTML = '<div class="hk-batch-empty">Scanning...</div>';
    try {
      const data = await fetchBatchSources();
      payload = {
        roots: Array.isArray(data.roots) ? data.roots : [],
        image_dirs: Array.isArray(data.image_dirs) ? data.image_dirs : [],
        text_files: Array.isArray(data.text_files) ? data.text_files : [],
        text_dirs: Array.isArray(data.text_dirs) ? data.text_dirs : [],
      };
      rootsBox.innerHTML = "";
      if (payload.roots.length) {
        for (const r of payload.roots) {
          const line = document.createElement("div");
          line.className = "hk-batch-root-line";
          line.innerHTML = `<strong>${r.key}:</strong> <code></code>`;
          line.querySelector("code").textContent = r.path;
          rootsBox.appendChild(line);
        }
      } else {
        rootsBox.textContent = "No ComfyUI input/output directories detected.";
      }
      renderTabs();
      renderList();
    } catch (err) {
      rootsBox.textContent = `Failed to load sources (${err?.message || err}). Restart ComfyUI if newly updated.`;
      listWrap.innerHTML = "";
    } finally {
      refreshBtn.disabled = false;
    }
  };

  refreshBtn.addEventListener("click", loadSources);
  searchInput.addEventListener("input", renderList);
  loadSources();
}

app.registerExtension({
  name: "HshiKoi.BatchLoader",
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== NODE_CLASS) return;

    const origCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const res = origCreated?.apply(this, arguments);
      ensureStylesheet();

      const wrap = document.createElement("div");
      wrap.className = "hk-root hk-batch-footer";

      const bar = document.createElement("div");
      bar.className = "hk-vram-bar";
      bar.textContent = "Passthrough · Click Pick or toggle batch";

      const pickBtn = document.createElement("button");
      pickBtn.type = "button";
      pickBtn.className = "hk-btn";
      pickBtn.textContent = "Pick";
      pickBtn.title = "Pick folder or .txt inside ComfyUI input/ or output/";
      pickBtn.addEventListener("click", () => openSourcePickerModal(this, bar));

      const resetBtn = document.createElement("button");
      resetBtn.type = "button";
      resetBtn.className = "hk-btn";
      resetBtn.textContent = "Reset";
      resetBtn.title = "Reset index to 0";
      resetBtn.addEventListener("click", () => {
        if (setNodeWidget(this, "index", 0)) {
          if (hasActiveOutsidePath(this)) {
            syncBatchBar(this);
          } else {
            syncBatchBar(this, "Index reset to 0", false);
          }
          this.setDirtyCanvas(true, true);
        }
      });

      wrap.append(bar, pickBtn, resetBtn);

      const domWidget = this.addDOMWidget("hshikoi_batch_bar", "custom", wrap, {
        serialize: false,
        hideOnZoom: false,
        getMinHeight: () => 36,
        onDraw: () => {
          const availW = Math.max(180, (this.size?.[0] || 320) - 20);
          if (domWidget.width && domWidget.width > availW + 2) domWidget.width = availW;
          wrap.style.maxWidth = `${availW}px`;
        },
      });
      domWidget.serialize = false;

      this._hkBatchBar = bar;
      let lastImgPath = String(getNodeWidget(this, "image_path")?.value ?? "").trim();
      let lastTxtPath = String(getNodeWidget(this, "text_path")?.value ?? "").trim();

      this._hkBatchSyncBaseline = () => {
        lastImgPath = String(getNodeWidget(this, "image_path")?.value ?? "").trim();
        lastTxtPath = String(getNodeWidget(this, "text_path")?.value ?? "").trim();
      };
      this._hkBatchSyncStatus = () => syncBatchBar(this);

      const hookWidget = (wName, handler) => {
        const w = getNodeWidget(this, wName);
        if (!w || w._hkHooked) return;
        w._hkHooked = true;
        const origCb = w.callback;
        w.callback = (...args) => {
          const rv = origCb?.apply(w, args);
          handler();
          return rv;
        };
        if (w.inputEl) {
          w.inputEl.addEventListener("change", () => handler());
        }
      };

      hookWidget("image_path", () => {
        const cur = String(getNodeWidget(this, "image_path")?.value ?? "").trim();
        if (cur === lastImgPath) {
          syncBatchBar(this);
          return;
        }
        lastImgPath = cur;
        if (cur && !this._hkBatchInternal) {
          this._hkBatchInternal = true;
          try {
            setNodeWidget(this, "batch_images", true);
            setNodeWidget(this, "index", 0);
          } finally {
            this._hkBatchInternal = false;
          }
          if (isPathOutsideRoots(cur)) {
            syncBatchBar(this);
          } else {
            syncBatchBar(this, "Img batch ON · index reset to 0", false);
            ensureAllowedRoots(() => {
              if (isPathOutsideRoots(cur)) syncBatchBar(this);
            });
          }
          this.setDirtyCanvas(true, true);
        } else {
          syncBatchBar(this);
        }
      });

      hookWidget("text_path", () => {
        const cur = String(getNodeWidget(this, "text_path")?.value ?? "").trim();
        if (cur === lastTxtPath) {
          syncBatchBar(this);
          return;
        }
        lastTxtPath = cur;
        if (cur && !this._hkBatchInternal) {
          this._hkBatchInternal = true;
          try {
            setNodeWidget(this, "batch_text", true);
            setNodeWidget(this, "index", 0);
          } finally {
            this._hkBatchInternal = false;
          }
          if (isPathOutsideRoots(cur)) {
            syncBatchBar(this);
          } else {
            syncBatchBar(this, "Txt batch ON · index reset to 0", false);
            ensureAllowedRoots(() => {
              if (isPathOutsideRoots(cur)) syncBatchBar(this);
            });
          }
          this.setDirtyCanvas(true, true);
        } else {
          syncBatchBar(this);
        }
      });

      for (const wn of ["batch_images", "batch_text", "text_mode", "index"]) {
        hookWidget(wn, () => {
          if (!this._hkBatchInternal) syncBatchBar(this);
        });
      }

      syncBatchBar(this);
      ensureAllowedRoots(() => syncBatchBar(this));
      return res;
    };

    const origConfigure = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function () {
      this._hkBatchInternal = true;
      try {
        return origConfigure?.apply(this, arguments);
      } finally {
        this._hkBatchInternal = false;
        this._hkBatchSyncBaseline?.();
        this._hkBatchSyncStatus?.();
        ensureAllowedRoots(() => this._hkBatchSyncStatus?.());
      }
    };

    const origExecuted = nodeType.prototype.onExecuted;
    nodeType.prototype.onExecuted = function (message) {
      const res = origExecuted?.apply(this, arguments);
      const text = message?.batch_status?.[0];
      if (this._hkBatchBar && typeof text === "string" && text.trim()) {
        syncBatchBar(this, text, text.startsWith("Batch OFF"));
      }
      return res;
    };
  },
});
