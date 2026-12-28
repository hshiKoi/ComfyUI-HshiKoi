# ComfyUI-HshiKoi · Complete Node Reference Manual (EN / 中文)

All 12 nodes live under the **`HshiKoi`** category in the right-click menu, with **zero external pip dependencies** and 100% compatibility with standard ComfyUI Core sockets.

---

## 1. Hshi LoRA (`HshiLoRALoader`)
Visual multi-LoRA loader with inline fuzzy search, `<lora:...>` quick syntax, cover gallery, drag reorder, Model/CLIP split strengths, and granular per-word trigger control.

| Control / Socket | Meaning (EN) | 中文说明与实用技巧 |
| :--- | :--- | :--- |
| `model` / `clip` (in) | Base diffusion model and optional CLIP text encoder. | 输入底模与可选 CLIP（仅需改 UNET 如部分一致性 LoRA 时可不接 CLIP）。 |
| **Inline Quick Search** | Type keywords (supports multi-word & `-exclude`) to fuzzy-match local LoRAs with `Added`/`Off` badges and cover hover preview, or paste `<lora:name:0.8>` tags and press `Enter` to batch-apply. | 节点内直接输入关键词模糊联想（支持空格多词、`-排除词`、键盘 `↑/↓/Enter` 与封面悬浮预览）；也可直接粘贴一串 `<lora:名称:权重>` 回车批量添加。 |
| **Gallery (`Gallery`)** | Click a card to add/toggle without closing the modal. Includes `Recent` history chip, column zoom (`- / N col / +`), and right-click Civitai cover & trigger sync. | 点一次选中添加、支持连续多选不弹窗跳出；内置 `Recent` 最近使用筛选与顶栏列数缩放；右键任意卡片可单独拉取 C 站封面与触发词。 |
| **`Auto` / `Manual` & `T` Pill** | Node-level trigger mode (`Auto` emits all triggers unless muted; `Manual` emits only explicitly checked tags). Click the `T n/m` pill on any row to toggle individual trigger words (parenthesis-safe). | 顶栏总开关：`Auto` 默认输出全部触发词（点灭不需要的词），`Manual` 仅输出手动点亮的单个词；点行内 `T n/m` 胶囊即可原地展开单个触发词芯片逐一勾选，不切碎括号权重。 |
| **Row Stepper (`- / +`)** | Adjusts strength from `-5.0` to `+5.0` (supports negative slider LoRAs). | 支持负权重滑块 LoRA；点击行内标签图标可单独拆开 Model / CLIP 强度或编辑本地触发词。 |
| `trigger_words` (out) | Deduplicated comma-separated active triggers matching your `Auto`/`Manual` and per-word selections. | 按当前总开关与单词勾选状态实时过滤并去重输出，直连 `Hshi Prompt` 的 `lora_triggers` 口；节点底部提供生效汇总与一键复制。 |
| `summary` (out) | Compact text list of active LoRAs and weights. | 当前启用的 LoRA 权重摘要文本。 |

---

## 2. Hshi Prompt (`HshiPromptComposer`)
Minimalist 1-to-3-pane prompt editor with collapsible Base/Negative panes, resizable dividers, LoRA trigger merging, batch prompt input, and built-in CLIP encoding.

| Control / Socket | Meaning (EN) | 中文说明与实用技巧 |
| :--- | :--- | :--- |
| **Base** (top pane) | Shared master style, quality tags, or fixed prefix. Toggle the switch (or **`+ Base`** in the Prompt bar) to collapse/mute while preserving text. | 上框写固定画风/质量词/通用前缀；关闭开关后整框自动隐藏（文本无损保留），点 `Prompt` 栏 `+ Base` 一键展开。 |
| **Prompt** (middle pane) | Main scene, subject, or editing instruction. | 主提示词框，上下分隔条可任意拖动调整高度（双击复位）。 |
| **`+ Neg` button** | Expands or collapses the **Negative** pane (also resizable via its own divider). Collapsing mutes the local negative prompt while preserving text; when collapsed or empty, automatically emits zeroed negative conditioning for flow-matching models (Krea 2 / FLUX). | 点击 `Prompt` 栏右上角 `+ Neg` 一键展开/收起负向词框（同样支持拖动调高）；收起时自动静音负向词（文本无损保留），收起或留空时均自动输出零化负面条件。 |
| **Right-Click Menu** | Controls `Show Base Prompt`, `Show Negative Prompt`, `Include LoRA Triggers`, `Clean Punctuation`, `Separator` (Comma / New Line / Space), and `Trigger Position` (After Base / Start / End). | 右键节点控制 `Base`/`Negative` 显隐、分隔符、触发词位置与标点清理，保持节点表面绝对干净。 |
| `lora_triggers` / `scene_input` / `negative_input` | Optional external string inputs (e.g., from `Hshi LoRA` or `Hshi Batch`). | 可选接入 LoRA 触发词、批量文本或外部负向提示词。 |
| `prompt` / `negative_text` / `positive` / `negative` (out) | Final merged strings and optional CLIP-encoded `CONDITIONING`. | 接 `clip` 时一步输出正负 `CONDITIONING`；不接 `clip` 时作为纯文本拼接器（如接给 `Hshi Qwen Edit` 或 `TextEncodeQwenImageEdit`）。 |

---

## 3. Hshi Canvas (`HshiCanvasSize`)
All-in-one resolution calculator, reference image scaler, and multi-architecture empty latent generator.

| Control / Socket | Meaning (EN) | 中文说明与实用技巧 |
| :--- | :--- | :--- |
| `aspect_ratio` | Preset ratios (`2:3`, `3:4`, `9:16`, `1:1`, etc.) or `from_image` to inherit the connected image's exact ratio. | 文生图选比例预设；修图选 `from_image` 自动继承原图比例。 |
| `megapixels` | Target pixel budget in millions (`1.0` ≈ 1024×1024). Set `0.0` with `from_image` to keep original dimensions. | 百万像素控制；修图选 `from_image` 且设为 `0.0` 即保持原图原尺寸（自动按倍数对齐）。 |
| `batch_size` | Number of latent frames per generation. | 单次生成张数。 |
| `latent_type` | `standard (8x)` (SD / Anima / Krea 2), `16ch (8x)` (FLUX.1 / Qwen 16ch), `flux2 (16x)` (FLUX.2 / Klein 128ch). | 自动生成对应模型架构的空 Latent，替代官方多个空潜空间节点。 |
| `align_to` | Rounds width & height to a clean multiple (default `32`). | 宽高对齐步长，默认 `32` 防各类模型尺寸报错。 |
| `image` (in, optional) | Reference image for `from_image` sizing and high-quality Lanczos resizing. | 修图时接入原图，同步输出缩放后 `image` 与匹配的空 `latent`。 |

---

## 4. Hshi Scale (`HshiLatentUpscale`)
Unified latent & pixel upscaler supporting 4D/5D latents, 4D/5D `noise_mask`, DiT patch-2 alignment, and one-step VAE encoding with tiled OOM fallback.

| Control / Socket | Meaning (EN) | 中文说明与实用技巧 |
| :--- | :--- | :--- |
| `mode` / `value` | `scale_by` (e.g. `1.5`, `2.0` multiplier) or `megapixels` (target MP). | 按倍率放大或直接指定目标百万像素。 |
| `method` | `bislerp` (FP32-safe, best for pure latent upscale), `bicubic` / `lanczos` (best for pixel upscale). | 潜空间二采首选 `bislerp`（内部 FP32 运算防半精度 NaN）；像素空间放大首选 `bicubic` 或 `lanczos`。 |
| `align_to` | Ensures output width/height is cleanly aligned (default `32`) and enforces even latent dims for 16ch+ DiT models. | 自动按 32px 对齐，并适配 8×/16× VAE 步长与 16ch+ DiT 偶数潜空间保护。 |
| `samples` / `image` / `vae` (in) | Connect `samples` for pure 4D/5D latent upscale; connect `image` + `vae` for pixel upscale + automatic VAE encode (falls back to `encode_tiled` on CUDA OOM). | 只接 `samples` 走纯潜空间放大（兼容 5D 与 `noise_mask`）；接 `image` + `vae` 一步完成像素放大与编码，显存吃紧时自动降级分块编码。 |

---

## 5. Hshi Finish (`HshiFinishGrade`)
Skin-safe, pure-PyTorch chunked GPU/CPU post-processing with noise-free 64px color-lock statistics and automatic CPU OOM fallback.

| Control / Socket | Meaning (EN) | 中文说明与实用技巧 |
| :--- | :--- | :--- |
| `denoise` | Edge-preserving luminance-guided denoise (`0.0` = off; `0.08–0.16` removes hires micro-noise without waxy skin). | 保边降噪，消除二采颗粒感且不磨皮。 |
| `clarity` | Mid-frequency local micro-contrast in pure Y-luminance (`0.0` = off; `0.04–0.12` subtle pop). | 纯亮度通道微反差，绝不拉偏肤色饱和度。 |
| `sharpen` | Halo-safe fine detail crisping in pure Y-luminance (`0.12–0.25` recommended). | 无白边纯亮度锐化，增强发丝与布料纹理。 |
| `color_match` | Blend strength for color locking against `reference_image` (`0.0` = off; `0.4–0.85` for same-scene hires; keep `0.0` or use `oklab_chroma` for background-swap edits). | 向参考图锁色的强度，防止二采偏色（跨背景换底修图建议 `0.0` 或切换 `oklab_chroma`；4MP+ 大图分块计算，显存不足自动无缝切 CPU）。 |
| `color_mode` | `oklab` (default, full-channel same-scene lock), `oklab_chroma` (luma-locked chroma alignment with highlight/shadow shield for background-swap edits), or `mkl` (spectrally bounded linear transfer). | 默认 `oklab` 适合同景二采锁色；`oklab_chroma` 锁定亮度并带纯白高光护盾，专治跨背景换底发灰偏暗；`mkl` 为特征值钳位线性迁移。 |
| `detail_blend` | Re-blends a fraction of the pre-finish input image (`0.20–0.30` preserves ultra-fine raw texture). | 原图细节回混比例，替代额外 `ImageBlend` 节点。 |
| `reference_image` (in) | Anchor image for color locking (usually Base Pass or original input image). | 色彩锚点参考图（一般连一采基础图或修图原图）。 |

---

## 6. Hshi Compare (`HshiImageCompare`)
Zero-frame native LiteGraph canvas A/B comparer with 60/120Hz cached blitting and persistent images across tab switches.

| Action / Mode | Meaning (EN) | 中文说明与实用技巧 |
| :--- | :--- | :--- |
| **Hover / Drag** | Move pointer over image to slide the 1px hairline; click once to lock/unlock position, or drag smoothly anytime. | 鼠标滑过即看 1px 极细线对比，单击锁定/解锁，按住拖动丝滑微调；切换工作流标签页永不丢图。 |
| **Right-Click Menu** | Switch between `Slide`, `Hold` (press and hold to peek B), `Split` (side-by-side), and `Swap A / B`. | 右键切换滑动 / 按住瞬切 / 左右并排 / 互换 A-B。 |

---

## 7. Hshi Save (`HshiSaveMedia`)
Native-clean image saver with formula paths, multi-format output, Civitai AutoV2 metadata, and 3-tier metadata privacy.

| Control / Socket | Meaning (EN) | 中文说明与实用技巧 |
| :--- | :--- | :--- |
| `filename_prefix` | Supports subfolder `/` and dynamic tokens: `%date:yyyy-MM-dd%`, `%time:HHmmss%`, `%width%`, `%height%`, `%format%`. | 支持 `/` 自动建日期子文件夹和变量命名。 |
| `format` | `PNG`, `WEBP`, `WEBP_LOSSLESS`, `JPEG`. | 存档选 `PNG` / `WEBP_LOSSLESS`，发布选 `WEBP` / `JPEG`。 |
| `quality` | Compression quality for `WEBP` / `JPEG` (`1–100`). | 有损格式画质（推荐 `92–95`）。 |
| `metadata` | `workflow` (full ComfyUI graph + Civitai metadata), `prompt_only` (text prompt only), `none` (100% clean, zero metadata). | 三档隐私模式：完整工作流 / 仅提示词 / 纯净无元数据（发图防泄密）。 |

---

## 8. Hshi Groups (`HshiGroupSwitch`)
Capsule canvas group controller for enabling/muting/bypassing groups and navigating large workflows.

| Control | Meaning (EN) | 中文说明与实用技巧 |
| :--- | :--- | :--- |
| **Master Switch** | Toggles all visible groups ON/OFF at once. | 顶栏总开关，一键全开或全关。 |
| **`Mute` / `Bypass`** | Sets whether OFF groups are Muted (mode 2) or Bypassed (mode 4). | 切换关闭模式为静音（完全阻断）或忽略（透传）。 |
| **`Multi` / `Single`** | `Single` enforces exclusive selection — ideal when choosing 1 of 3 upscaler groups. | 开启 `Single` 即单选互斥，点开一个放大组自动关掉其他放大组，防止浪费显存。 |
| **Filter Funnel** | Filter groups by keywords (`Upscale, Refine`) or exclusions (`!Controls`). | 标题过滤，`!Controls` 可隐藏控制组本身。 |
| **Right Arrow** | Smoothly pans the canvas to center on that group. | 点击胶囊右侧箭头瞬间定位画布到该分组。 |

---

## 9. Hshi Seed (`HshiSeed`)
Compact seed controller that preserves ComfyUI native caching when fixed and recalls seeds from dragged images.

| Control | Meaning (EN) | 中文说明与实用技巧 |
| :--- | :--- | :--- |
| `seed` | `-1` randomizes every run; any `>= 0` integer stays fixed and fully cached. | `-1` 每次随机；非负整数固定且完整保留原生缓存。 |
| **`Random` / `Fixed` / `Last`** | One-click randomize (`-1`), roll a new fixed seed, or lock the last generated seed. | 一键切换每次随机、抽取新固定种、或锁定刚才出图那张的种子。 |

---

## 10. Hshi Batch (`HshiBatchLoader`)
Dual-channel batch engine for image folders and massive `.txt` prompt lists (10,000+ lines) with seamless single-image passthrough.

| Control / Socket | Meaning (EN) | 中文说明与实用技巧 |
| :--- | :--- | :--- |
| `batch_images` | `false`: passes `fallback_image` (`LoadImage`) through (fails fast if `image_path` is set while `fallback_image` is empty/bypassed). `true`: iterates `image_path`; typing or picking a path auto-enables it and resets `index` to `0`. | 关 = 直通单图（若已填路径且上游单图被绕过则毫秒报错防出黑图）；开 = 批量读取文件夹图片（填路径或点 `Pick` 自动开启并归零）。 |
| `image_path` | Path inside ComfyUI `input/` or `output/` (`input/set`, `output/run`, optional wildcard like `input/set/*.png`, or click **`Pick`** on the node). Invalid paths fail fast with allowed root hints. | 位于 ComfyUI `input/` 或 `output/` 内的图片目录/路径（支持 `input/` 前缀、末尾通配符如 `input/set/*.png`，也可直接点节点底部 **`Pick`** 弹窗速选；越界或空目录会立即报错提示合法路径，不白跑显卡）。 |
| `batch_text` | `false`: passes `fallback_text` through. `true`: loads prompts according to `text_mode`. | 文本批量总开关。 |
| `text_mode` | `one_line` (1 line per run from a `.txt` file — supports 10,000+ lines), `one_file` (1 whole `.txt` document per run from a folder), `match_image_txt` (sidecar `.txt` matching current batch image). | `one_line` 一行一条提示词（彻底取代 AutoHotkey）；`one_file` 每次读整篇文档；`match_image_txt` 读当前图片同名标签。 |
| `text_path` | Path to a `.txt` file (`one_line`) or `.txt` folder (`one_file`, supports `*.txt` wildcard) strictly inside ComfyUI `input/` or `output/` — or click **`Pick`** to select directly. | 位于 ComfyUI `input/` 或 `output/` 内的 `.txt` 文件或文本目录路径（支持点底部 **`Pick`** 速选，强制校验 `.txt` 后缀）。 |
| `index` | Current 0-based cursor; set `control_after_generate` to `increment`. Auto-stops (fail-fast) once all files/lines are processed instead of looping silently; click **`Reset`** to restart from `0`. | 起始序号，生成后控制选 `increment`；跑完目录全部文件/行后自动报错刹停（不再循环重跑），改路径自动归零，底部 `Reset` 可一键归零。 |
| `sort` | `name_asc` (natural numeric sort: `2.png` before `10.png`), `name_desc`, `mtime_desc`. | 默认自然数字排序，不乱序。 |

---

## 11. Hshi VRAM (`HshiVRAMGuard`)
Smart threshold-aware VRAM guard with GC-first cache trimming that prevents OOM without causing slow reload loops.

| Control / Socket | Meaning (EN) | 中文说明与实用技巧 |
| :--- | :--- | :--- |
| `policy` | `auto_threshold` (trims fragmented cache first, only unloads models if free VRAM stays below threshold), `cache_only`, `unload_models`, `deep_clean`. | 默认 `auto_threshold`：先 GC + 清理碎片缓存再判阈值，显存健康时不乱卸载模型，连续采样更快；显存告急时自动释放防爆显存。 |
| `min_free_gb` | Free VRAM threshold in GB for `auto_threshold` (default `4.0`). | 触发自动清理的剩余显存警戒线（GB）。 |

---

## 12. Hshi Qwen Edit (`HshiQwenEdit`)
Native, zero-dependency multi-reference Qwen Image Edit encoder with strict `Picture 1/2/3` ordering, 16px-aligned VAE scaling, OOM-safe tiled encoding, and built-in auto zero-out negative conditioning.

| Control / Socket | Meaning (EN) | 中文说明与实用技巧 |
| :--- | :--- | :--- |
| `clip` / `vae` (in) | Qwen text/vision encoder and optional VAE for reference latent encoding (falls back to `encode_tiled` on CUDA OOM). | 接入 Qwen 的 CLIP 与 VAE；高分辨率参考图显存吃紧时自动降级 `encode_tiled`。 |
| `image1` – `image3` (in) | Up to 3 optional reference images (RGBA alpha auto-composited over white). Always indexed cleanly as `Picture 1 / 2 / 3` regardless of empty slots. | 最多支持 3 张参考图（透明通道自动白底合成），跳过空槽并始终严格按 `Picture 1/2/3` 连续编号。 |
| `prompt` / `negative` | Edit instruction and optional negative prompt (leaving `negative` empty emits zeroed conditioning with zero extra compute). | 正向编辑指令与可选负向词；负向留空自动零化（CFG=1 零额外耗时），填词即走真实文本负向编码。 |
| `target_size` | Target side length for VAE reference scaling (`16px` aligned, default `1024`; `0` keeps original resolution). | 参考图 VAE 目标边长（按 16px 对齐，常用 `1024`/`1344`/`1536`；设 `0` 保持原图尺寸）。 |
| `vl_size` | Target side length fed to Qwen-VL vision tower (default `384`; `0` skips VL resize and passes VAE-sized image). | 喂给视觉塔的目标边长（默认 `384`，支持 `392` 等任意步进；设 `0` 跳过视觉缩放直通）。 |
| `upscale_method` / `crop_method` | Resampler (`lanczos` / `bicubic` / `area`) and crop mode (`center` / `disabled`). | 缩放算法与裁切方式（默认 `lanczos` + `center`）。 |
| `system_prompt` | Optional custom system instruction (empty automatically applies the official Qwen Image Edit chat template). | 可选系统提示词，留空即自动套用官方 Qwen Edit 模板，节点界面保持紧凑。 |
| `positive` / `negative` / `latent` / `ref_image` (out) | Full-ref positive conditioning, negative conditioning, main image 1 VAE `latent` (16ch safe fallback if empty), and aligned `ref_image` for `Hshi Finish` / `Hshi Compare`. | 一步输出全参考正向条件、负向条件、主图 1 潜空间（直连 `KSampler`）及对齐后的主参考图（直连 `Hshi Finish`/`Hshi Compare`）。 |
