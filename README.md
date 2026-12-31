<div align="center">

<img src="./hshi_surface/banner.png" alt="ComfyUI-HshiKoi Banner" width="760" />

# ComfyUI-HshiKoi

**Minimalist, zero-dependency studio node suite for ComfyUI.**  
Clean native UI · Zero `pip` bloat · 12 focused nodes that replace heavy multi-pack stacks.

<p>
  <a href="https://github.com/hshiKoi/ComfyUI-HshiKoi/releases"><img src="https://img.shields.io/badge/Version-v2.2.1-3B82F6?style=flat-square" alt="Version v2.2.1" /></a>
  <a href="https://registry.comfy.org/publishers/hshikoi/nodes/comfyui-hshikoi"><img src="https://img.shields.io/badge/ComfyUI_Registry-Published-10B981?style=flat-square" alt="ComfyUI Registry" /></a>
  <img src="https://img.shields.io/badge/Dependencies-Zero_pip-181717?style=flat-square" alt="Zero Dependencies" />
  <a href="./LICENSE"><img src="https://img.shields.io/badge/License-GPL--3.0-6366F1?style=flat-square" alt="GPL-3.0" /></a>
</p>

<p>
  <a href="https://github.com/hshiKoi"><img src="https://img.shields.io/badge/GitHub-hshiKoi-181717?style=for-the-badge&logo=github&logoColor=white" alt="GitHub" /></a>
  <a href="https://huggingface.co/hshiKoi"><img src="https://img.shields.io/badge/Hugging_Face-hshiKoi-181717?style=for-the-badge&logo=huggingface&logoColor=FFD21E" alt="Hugging Face" /></a>
  <a href="https://civitai.red/user/HshiKoi"><img src="https://img.shields.io/badge/Civitai-HshiKoi-181717?style=for-the-badge&logo=c&logoColor=38BDF8" alt="Civitai" /></a>
  <a href="https://www.modelscope.cn/profile/hshiKoi"><img src="https://img.shields.io/badge/ModelScope-hshiKoi-181717?style=for-the-badge&logo=alibabacloud&logoColor=818CF8" alt="ModelScope" /></a>
</p>
<p>
  <a href="https://www.patreon.com/cw/hshiKoi"><img src="https://img.shields.io/badge/Patreon-Support_HshiKoi-FF424D?style=for-the-badge&logo=patreon&logoColor=white" alt="Patreon" /></a>
  <a href="https://ko-fi.com/hshikoi"><img src="https://img.shields.io/badge/Ko--fi-Buy_a_Coffee-29ABE0?style=for-the-badge&logo=kofi&logoColor=white" alt="Ko-fi" /></a>
</p>

</div>

---

<p align="center">
  <img src="images/01_workflow_overview.png" alt="ComfyUI-HshiKoi Starter Showcase Workflow Overview" width="100%" />
</p>

<table>
  <tr>
    <td width="50%" align="center">
      <img src="images/03_lora_gallery.png" alt="Hshi LoRA Visual Cover Gallery" width="100%" />
      <br /><sub><b>Hshi LoRA</b> — Visual Cover Gallery &amp; Trigger Chips</sub>
    </td>
    <td width="50%" align="center">
      <img src="images/04_img2img_batch.png" alt="Hshi Batch and Img2Img Suite" width="100%" />
      <br /><sub><b>Img2Img &amp; Hshi Batch</b> — Folder / Prompt Loader &amp; Finish</sub>
    </td>
  </tr>
  <tr>
    <td colspan="2" align="center">
      <img src="images/02_txt2img_suite.png" alt="HshiKoi Txt2Img Node Suite" width="100%" />
      <br /><sub><b>Txt2Img Suite</b> — Hshi LoRA, Prompt, Canvas, Scale, VRAM, Finish, Compare &amp; Save (Classic &amp; Nodes 2.0)</sub>
    </td>
  </tr>
</table>

---

## What's New in v2.2.1

- **Full Nodes 2.0 & Classic Canvas Compatibility**:
  - Migrated **`Hshi Compare`** to a native GPU-composited DOM viewport (`addDOMWidget`) with zoom-invariant pointer interactions, delivering crisp A/B sliding (`Slide` / `Hold` / `Split` / `Swap`) across both Classic LiteGraph and ComfyUI Nodes 2.0.
  - Hardened hidden native widgets across **`Hshi Prompt`**, **`Hshi LoRA`**, and **`Hshi Groups`** (legacy hidden type + in-place `canvasOnly` / `hideInPanel` flags) to eliminate leaked raw inputs on both ComfyUI Desktop v0.26.2+ and the latest Nodes 2.0 frontend.
- **Hshi Prompt — Native Typography, Symmetrical Folding & Collapsed Negative Muting**:
  - Aligned prompt textarea font family (`--font-mono`), size (`--comfy-textarea-font-size`), weight, and line height with ComfyUI's native text inputs for razor-sharp rendering and live font-size sync.
  - Upgraded the **Base** pane to collapse symmetrically (`0px` while preserving text) alongside **Negative**, and ensured folding **Negative** (`+ Neg`) automatically mutes local negative text during execution and metadata export (zeroing conditioning cleanly while keeping external `negative_input` wires functional).
- **Hshi Batch — Built-in Source Picker & Full Fail-Fast Protection**:
  - Added an in-node **`Pick`** source browser for ComfyUI `input/` and `output/` folders and `.txt` files, plus `input/` / `output/` prefixes and wildcard filtering (`*.png`, `*.txt`).
  - Replaced silent wrap-around looping with **auto-stop on completion** (`index >= total` stops immediately with a reset hint), blocked silent black-image output when `batch_images` is OFF with a bypassed `LoadImage`, and added live amber pre-run warnings.
- **Hshi Finish & Hshi Save — Cross-Background Color Lock & Zero-Overhead Passthrough**:
  - Added luma-locked `oklab_chroma` mode in `Hshi Finish` to maintain skin/chroma fidelity across drastic background changes without shifting brightness, plus 0ms no-op tensor passthrough when neutral.
- **Bundled Workflow Polish**:
  - Rebuilt all bundled workflows with dual-mode collision-free spacing (Classic & Nodes 2.0), compact rectangular layouts, built-in Node Quick Tips, and clean English example prompts.

### Previous Highlights (v2.2.0)

- **New Node — Hshi Qwen Edit (`HshiQwenEdit`)**: Native, zero-dependency multi-reference Qwen Image Edit encoder (up to 3 reference images with strict `Picture 1/2/3` indexing), 16px-aligned VAE resize with tiled OOM fallback, configurable VL vision sizing (`0` = passthrough), built-in auto zero-out negative conditioning, and direct `latent` + `ref_image` outputs.
- **Refined Workflow Ergonomics**: Rebuilt canvas layouts with consistent breathing room across all bundled workflows and aligned `Hshi Compare` (`A` = Reference/Base, `B` = Final) for right-to-left reveal.
- **Security Hardening & UI Fixes**: Confined `Hshi Batch` file reads strictly inside ComfyUI's `input/` and `output/` directories with enforced image/`.txt` extension allowlists, tightened symlink and directory-containment checks across LoRA preview/sidecar/metadata helpers, and fixed `Hshi Prompt` so collapsed negative panes stay closed across workflow tab switches.

### Previous Highlights (v2.1.2)

- **Hshi LoRA — Inline Search & `<lora:...>` Quick Syntax**: Type directly inside the node to fuzzy-search local LoRAs (multi-keyword, `-exclude`, live `Added`/`Off` badges, hover/keyboard cover preview) or paste `<lora:name:0.8>` tags to batch-apply weights.
- **Hshi LoRA — Granular Trigger Control**: Switch cleanly between **`Auto`** and **`Manual`** trigger modes at the node level, mute/unmute per LoRA, or click individual trigger word chips (parenthesis-safe for weighted tags) with live output summary & one-click copy.
- **Hshi LoRA — Faster Gallery Flow**: Added `Recent` filter history (up to 20 LoRAs), live active-count pill, and seamless multi-select toggling.
- **Hires & Multi-Run Stability Hardening**: Added `torch.no_grad()` isolation, contiguous 5D latent & 5D `noise_mask` scaling, FP32-safe `bislerp`, DiT patch-2 even-dimension protection, chunked 4MP `OKLab`/`MKL` finishing with automatic CPU OOM fallback, GC-first VRAM cleanup, and automatic migration for legacy workflows.

---

## Philosophy

- **Zero External Dependencies** — Runs strictly on ComfyUI's built-in PyTorch, NumPy, Pillow, and aiohttp stack. Install, restart, and create with zero `pip` conflicts.
- **Native Theme Sync** — Every custom panel inherits ComfyUI's active CSS variables across dark, light, and custom themes.
- **Universal Compatibility** — Uses 100% standard ComfyUI sockets (`MODEL`, `CLIP`, `VAE`, `CONDITIONING`, `LATENT`, `IMAGE`, `STRING`, `INT`, `*`). Works seamlessly with SD, SDXL, FLUX, Anima, Krea 2, and modern diffusion pipelines.

---

## Nodes Overview (12 Nodes · `HshiKoi` Category)

| Display Name | Internal Class | Highlights |
| :--- | :--- | :--- |
| **Hshi LoRA** | `HshiLoRALoader` | Inline fuzzy search & `<lora:...>` batch syntax, borderless cover gallery with `Recent` filter & column zoom (`- / N col / +`), Civitai cover/trigger sync, drag reorder, `-5..+5` split Model/CLIP weights, `Auto`/`Manual` + per-word trigger chips, and Soft Skip for missing files. |
| **Hshi Prompt** | `HshiPromptComposer` | Clean resizable 2-or-3-pane editor (`Base` + `Prompt` + toggleable `Negative`), LoRA trigger injection, batch text input, and built-in CLIP encoding with automatic zero-out fallback. |
| **Hshi Canvas** | `HshiCanvasSize` | All-in-one aspect ratio / megapixel / `from_image` scaler and multi-architecture empty latent builder (`standard 8x`, `16ch 8x`, `flux2 16x`). |
| **Hshi Scale** | `HshiLatentUpscale` | Alignment-safe 4D/5D latent (`8x/16x`, DiT patch-2 safe, FP32 `bislerp`, 4D/5D `noise_mask`) and pixel upscaler with optional one-step VAE encoding & tiled OOM fallback. |
| **Hshi Finish** | `HshiFinishGrade` | Pure-PyTorch chunked GPU/CPU post-processing with OOM fallback: edge-preserving guided denoise, chroma-neutral Y-channel clarity & sharpen, original detail re-blend, and skin-safe bounded `OKLab` / `OKLab Chroma` / `MKL` color lock. |
| **Hshi Compare** | `HshiImageCompare` | Native DOM viewport A/B comparer (`addDOMWidget`, full Classic & Nodes 2.0 support, persistent across workflow tab switches). Zoom-invariant 1px hairline slide, click to lock, right-click for Hold / Split / Swap. |
| **Hshi Save** | `HshiSaveMedia` | Native-clean image saver with `%date:yyyy-MM-dd%` formula paths, `PNG` / `WEBP` / `WEBP_LOSSLESS` / `JPEG` output, Civitai AutoV2 metadata, and 3-tier privacy (`workflow` / `prompt_only` / `none`). |
| **Hshi Groups** | `HshiGroupSwitch` | Capsule group controller supporting Mute / Bypass, exclusive Single-Select mode, include/exclude filters (`!Controls`), master toggle, and one-click canvas focus. |
| **Hshi Seed** | `HshiSeed` | Compact seed bar with one-click Random (`-1`), New Fixed, and Last-Seed lock plus drag-image seed recall without breaking native caching. |
| **Hshi Batch** | `HshiBatchLoader` | Dual-channel batch engine (confined to ComfyUI `input/` & `output/`) for natural-sorted image folders and massive `.txt` prompt lists (10,000+ lines, `one_line` / `one_file` / `match_image_txt`) with seamless single-image passthrough. |
| **Hshi VRAM** | `HshiVRAMGuard` | Threshold-aware VRAM guard (`auto_threshold`, `cache_only`, `unload_models`, `deep_clean`) with GC-first cache trimming that avoids unnecessary model reloads. |
| **Hshi Qwen Edit** | `HshiQwenEdit` | Zero-dependency multi-reference Qwen Image Edit encoder (up to 3 refs with strict `Picture 1/2/3` indexing), 16px-aligned VAE resize with tiled OOM fallback, configurable VL vision sizing, and auto zero-out negative conditioning. |

> For detailed parameter documentation (EN / 中文), see **[NODE_GUIDE.md](./NODE_GUIDE.md)**.

---

## Included Example Workflows (`Hshi_Workflows/`)

All bundled workflows require **only ComfyUI Core + ComfyUI-HshiKoi**:

- **`Hshi_Workflows/Hshi_Starter_Showcase.json`** — Universal **Txt2Img + Img2Img** starter workflow demonstrating 11 core HshiKoi nodes with `Hshi Groups` exclusive switching.
- **`Hshi_Workflows/Hshi_Krea2.json`** — Dual-pass Base + Latent Hires workflow with `OKLab` color-locked finishing.
- **`Hshi_Workflows/Hshi_Anima.json`** — Base + Pixel-Latent Hires workflow with optional batch `.txt` prompt testing.

---

## Installation

### Option 1: ComfyUI Manager / Registry (Recommended)
Open **ComfyUI Manager → Custom Nodes Manager**, search for **`ComfyUI-HshiKoi`**, click **Install**, and restart ComfyUI.

### Option 2: Git Clone
```bash
cd ComfyUI/custom_nodes
git clone https://github.com/hshiKoi/ComfyUI-HshiKoi.git
```
Restart ComfyUI. No extra `pip` packages required.

---

## Support & Community

If **ComfyUI-HshiKoi** streamlines your workflow, consider starring the repository or supporting future open-source releases via the **Sponsor** button above:

- **Models & Releases**: [GitHub](https://github.com/hshiKoi) · [Hugging Face](https://huggingface.co/hshiKoi) · [Civitai](https://civitai.red/user/HshiKoi) · [ModelScope](https://www.modelscope.cn/profile/hshiKoi)
- **Support the Creator**: [Patreon](https://www.patreon.com/cw/hshiKoi) · [Ko-fi](https://ko-fi.com/hshikoi)

---

## 简体中文简介

**ComfyUI-HshiKoi** 是一套极简、零外部依赖的 ComfyUI 全能通用节点套件，仅需 ComfyUI 原生环境安装重启即用。共包含 12 个高实用节点（右键 `HshiKoi` 菜单），v2.2.1 全面升级 **Hshi Batch**（内置 `Pick` 选源弹窗、跑完自动刹停、防黑图止损与外部路径前置预警）、优化 **Hshi Prompt**（字体锐度 100% 对齐官方输入框、支持 `Base` 框无损对称折叠），并为 **Hshi Finish** 新增跨背景锁亮度色彩模式与零开销直通。完整双语参数说明请参阅 [NODE_GUIDE.md](./NODE_GUIDE.md)，开箱即用的示例工作流位于 `Hshi_Workflows/` 目录。

---

## License

GNU General Public License v3.0 (GPL-3.0) © 2026 [HshiKoi](https://github.com/hshiKoi)
