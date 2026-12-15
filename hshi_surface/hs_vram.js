/* Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0) */
import { app } from "../../scripts/app.js";

const CSS_ID = "hshikoi-lumen-style";
const NODE_CLASS = "HshiVRAMGuard";

function ensureStylesheet() {
  if (document.getElementById(CSS_ID)) return;
  const link = document.createElement("link");
  link.id = CSS_ID;
  link.rel = "stylesheet";
  link.href = new URL("./surface.css", import.meta.url).href;
  document.head.appendChild(link);
}

app.registerExtension({
  name: "HshiKoi.VRAMGuard",
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== NODE_CLASS) return;

    const origCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const res = origCreated?.apply(this, arguments);
      ensureStylesheet();

      const wrap = document.createElement("div");
      wrap.className = "hk-root hk-vram-wrap";

      const bar = document.createElement("div");
      bar.className = "hk-vram-bar";
      bar.textContent = "Ready · Threshold-aware guard";
      wrap.appendChild(bar);

      const domWidget = this.addDOMWidget("hshikoi_vram_status", "custom", wrap, {
        serialize: false,
        hideOnZoom: false,
        getMinHeight: () => 40,
        onDraw: () => {
          const availW = Math.max(160, (this.size?.[0] || 280) - 20);
          if (domWidget.width && domWidget.width > availW + 2) domWidget.width = availW;
          wrap.style.maxWidth = `${availW}px`;
        },
      });
      domWidget.serialize = false;

      if (!this.size || this.size[1] > 180 || this.size[0] < 240) {
        this.setSize([Math.max(280, this.size?.[0] || 0), 156]);
      }

      this._hkVramBar = bar;
      return res;
    };

    const origExecuted = nodeType.prototype.onExecuted;
    nodeType.prototype.onExecuted = function (message) {
      const res = origExecuted?.apply(this, arguments);
      const report = message?.vram_report?.[0];
      if (this._hkVramBar && typeof report === "string" && report.trim()) {
        this._hkVramBar.textContent = report;
        this._hkVramBar.title = report;
        this._hkVramBar.classList.add("has-data");
      }
      return res;
    };
  },
});
