/* Copyright (C) 2026 HshiKoi · ComfyUI-HshiKoi (GPL-3.0) */
import { app } from "../../scripts/app.js";

const VALID_SCALE_METHODS = new Set([
  "bislerp",
  "bicubic",
  "lanczos",
  "bilinear",
  "area",
  "nearest-exact",
]);

function migrateLegacyScaleWidgets(vals) {
  // Legacy v1/early-v2 schema had 8 widgets:
  // [mode_legacy, target_mp, scale_factor, method, align_to, device, detail_noise, seed]
  if (!Array.isArray(vals) || vals.length < 6 || typeof vals[3] !== "string") {
    return null;
  }
  const rawMode = String(vals[0] || "").trim().toLowerCase();
  const mode =
    rawMode === "target_megapixels" || rawMode === "megapixels"
      ? "megapixels"
      : "scale_by";
  const rawVal = mode === "megapixels" ? Number(vals[1]) : Number(vals[2]);
  const value = Number.isFinite(rawVal) ? Math.max(0.25, Math.min(16.0, rawVal)) : 1.5;
  const method = VALID_SCALE_METHODS.has(vals[3]) ? vals[3] : "bislerp";
  const rawAlign = Number(vals[4]);
  const alignTo = Number.isFinite(rawAlign)
    ? Math.max(8, Math.min(128, Math.round(rawAlign / 8) * 8))
    : 32;
  return [mode, value, method, alignTo];
}

function migrateLegacyFinishWidgets(vals) {
  // Legacy schema had 8 widgets:
  // [denoise, clarity, sharpen, color_match, color_mode, film_grain, detail_blend, seed]
  if (!Array.isArray(vals) || vals.length !== 8 || typeof vals[4] !== "string") {
    return null;
  }
  const mode = vals[4] === "mkl" || vals[4] === "oklab_chroma" ? vals[4] : "oklab";
  return [vals[0], vals[1], vals[2], vals[3], mode, vals[6]];
}

app.registerExtension({
  name: "HshiKoi.LegacyWorkflowCompat",
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== "HshiLatentUpscale" && nodeData.name !== "HshiFinishGrade") {
      return;
    }

    const origConfigure = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function (info) {
      if (info && Array.isArray(info.widgets_values)) {
        const migrated =
          nodeData.name === "HshiLatentUpscale"
            ? migrateLegacyScaleWidgets(info.widgets_values)
            : migrateLegacyFinishWidgets(info.widgets_values);
        if (migrated) {
          info.widgets_values = migrated;
        }
      }
      return origConfigure?.apply(this, arguments);
    };
  },
});
