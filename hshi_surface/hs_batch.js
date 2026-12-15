/* Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0) */
import { app } from "../../scripts/app.js";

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
      bar.textContent = "Passthrough · Toggle batch_images or batch_text";

      const resetBtn = document.createElement("button");
      resetBtn.type = "button";
      resetBtn.className = "hk-btn";
      resetBtn.textContent = "Reset";
      resetBtn.title = "Reset index to 0";
      resetBtn.addEventListener("click", () => {
        const idxW = this.widgets?.find((w) => w.name === "index");
        if (idxW) {
          idxW.value = 0;
          idxW.callback?.(0);
          bar.textContent = "Index reset to 0";
          this.setDirtyCanvas(true, true);
        }
      });

      wrap.append(bar, resetBtn);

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
