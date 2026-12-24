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

async function fetchBatchSources() {
  const fetcher = api?.fetchApi ? api.fetchApi.bind(api) : window.fetch.bind(window);
  const resp = await fetcher("/hshikoi/batch_sources", { cache: "no-store" });
  if (!resp.ok) {
    throw new Error(`HTTP ${resp.status}`);
  }
  return await resp.json();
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
        if (activeTab === "images") {
          setNodeWidget(node, "image_path", item.path);
          setNodeWidget(node, "batch_images", true);
          setNodeWidget(node, "index", 0);
          if (statusBar) {
            statusBar.textContent = `Img source: ${item.path} (${item.count})`;
            statusBar.title = statusBar.textContent;
          }
        } else if (activeTab === "text_files") {
          setNodeWidget(node, "text_path", item.path);
          setNodeWidget(node, "text_mode", "one_line");
          setNodeWidget(node, "batch_text", true);
          setNodeWidget(node, "index", 0);
          if (statusBar) {
            statusBar.textContent = `Line source: ${item.path}`;
            statusBar.title = statusBar.textContent;
          }
        } else {
          setNodeWidget(node, "text_path", item.path);
          setNodeWidget(node, "text_mode", "one_file");
          setNodeWidget(node, "batch_text", true);
          setNodeWidget(node, "index", 0);
          if (statusBar) {
            statusBar.textContent = `Doc source: ${item.path} (${item.count})`;
            statusBar.title = statusBar.textContent;
          }
        }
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
          bar.textContent = "Index reset to 0";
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
      return res;
    };

    const origExecuted = nodeType.prototype.onExecuted;
    nodeType.prototype.onExecuted = function (message) {
      const res = origExecuted?.apply(this, arguments);
      const text = message?.batch_status?.[0];
      if (this._hkBatchBar && typeof text === "string" && text.trim()) {
        this._hkBatchBar.textContent = text;
        this._hkBatchBar.title = text;
        this._hkBatchBar.classList.add("has-data");
      }
      return res;
    };
  },
});
