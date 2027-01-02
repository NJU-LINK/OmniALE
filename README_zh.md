<div align="center">

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/omniale-wordmark-dark.png">
    <img src="assets/omniale-wordmark.png" width="350" alt="OmniALE">
  </picture>
</p>

<h3>Omni Agents' Last Exam（全模态智能体终极评测）</h3>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/collab-lockup-dark.png">
    <img src="assets/collab-lockup.png" width="220" alt="NJU-LINK × Qwen">
  </picture>
</p>

<p align="center">
  <a href="https://nju-link.github.io/OmniALE/"><img src="https://img.shields.io/badge/项目主页-Project%20Page-2563eb?style=flat-square&logo=googlechrome&logoColor=white" alt="项目主页"></a>
  <a href="https://nju-link.github.io/OmniALE/#results"><img src="https://img.shields.io/badge/评测榜单-17%20种配置-1d4ed8?style=flat-square" alt="评测榜单"></a>
  <a href="https://arxiv.org/abs/2612.48994"><img src="https://img.shields.io/badge/arXiv-2612.48994-b31b1b?style=flat-square&logo=arxiv&logoColor=white" alt="arXiv 2612.48994"></a>
  <a href="https://huggingface.co/datasets/NJU-LINK/OmniALE"><img src="https://img.shields.io/badge/Hugging%20Face-OmniALE-ffd21e?style=flat-square&logo=huggingface&logoColor=black" alt="Hugging Face 数据仓"></a>
  <a href="docs/TASKS_zh.md"><img src="https://img.shields.io/badge/任务规模-88%20题%20·%208%20领域-7c3aed?style=flat-square" alt="88 题 8 领域"></a>
</p>

<p align="center">
  <a href="README.md">English</a> | <strong>简体中文</strong> &nbsp;·&nbsp;
  <a href="#核心评测结果">主榜结果</a> &nbsp;·&nbsp;
  <a href="#基准概览">基准概览</a> &nbsp;·&nbsp;
  <a href="#快速上手">快速上手</a> &nbsp;·&nbsp;
  <a href="#完整任务列表">全部任务（88）</a> &nbsp;·&nbsp;
  <a href="#开源智能体轨迹">智能体轨迹</a> &nbsp;·&nbsp;
  <a href="#数据来源与许可声明">许可声明</a> &nbsp;·&nbsp;
  <a href="#引用">引用</a>
</p>

<br/>

<a href="https://nju-link.github.io/OmniALE/"><img src="assets/fig1_teaser.png" width="100%" alt="OmniALE 八大专业领域任务概览"></a>

<p><em><strong>图 1：OmniALE 涵盖 8 大专业领域的 88 项长程专业音视频工作流。</strong>以应急撤离三维预演为例，智能体需在 210 秒现场录音中精确定位 44.5 秒对应片段（红色高亮），将实拍与 Blender 预演的第 16 秒画面对齐至 103.482 秒，并交付可复现构建脚本、可编辑 <code>.blend</code> 工程、音画同步成片与校时报告。</em></p>

</div>

---

**Omni Agents' Last Exam（OmniALE v1.0）** 是一个面向端到端专业音视频生产工作流的自主智能体评测基准。不同于止步于文本回答的音视频问答基准，或缺乏音画联合必要性的软件操作基准，OmniALE 中的每一道任务均要求智能体**同时依赖视觉与听觉证据**做出相互牵制的长程专业决策，并交付**可直接投入生产使用的可核验成果**。

全部智能体运行在统一的 **5 小时 Ubuntu GPU 容器**（`omniale:v1.0`）内，内置专业媒体软件（`FFmpeg`、`Blender`、`REAPER`、`Shotcut`、`MuseScore`、`FluidSynth`、`Chromium/Playwright`，其中 23 题配备按需虚拟桌面）与 **24 个本地部署专家模型**。在 **17 种前沿模型与框架配置**上的 **88 题 × 3 轮**系统评测中，榜首 **Claude Opus 5.6** 三轮均分也仅为 **62.34 / 100**，距满分仍留有超过 **37 分**的广阔提升空间。

| 任务总数 | 专业领域 / 工作流 | 媒体素材规模 | 交互方式 | 可编辑工程 | 本地专家模型 | 评测规模 |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **88 题** | **8 领域** / **33 子类** | **379** 视频 · **995** 音频<br/>*（2,140 文件 · 61.1 小时）* | **65** 命令行<br/>**23** 虚拟桌面 | **22 题**原生工程<br/>*（**13 题**跨双软件）* | **24 个**模型<br/>*（每题限时 5 小时）* | **17** 配置 × **3** 轮 |

---

## 核心评测结果

我们在全部 **88 题**上对 **16 个前沿模型**组成的 **17 种模型与框架配置**开展了三轮独立评测（其中 `GPT-6.2 Sol` 分别在 `Codex` 与 `OpenCode` 下受测作为受控框架对照）。涉及模型判分的标准统一采用 **Gemini Helium**（`gemini-helium`，`HIGH`）；**33 题（37.5%）** 为纯程序化评分、无需模型裁判，**50 题**的程序化得分占比达 80% 及以上。

| 排名 | 模型 | 框架 | 模态 | 思考强度 | 三轮均分 | 第一轮 / 第二轮 / 第三轮 | 场均 Token | 场均工具调用 |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| 🥇 **1** | **Claude Opus 5.6** | Claude Code | `Vis` | `max` | **62.34** | 62.21 / 62.50 / 62.32 | 37.12M | 588.7 |
| 🥈 **2** | **GPT-6.3 Astra** | Codex | `Omni` | `max` | **59.30** | 57.23 / 60.31 / 60.36 | 23.98M | 253.8 |
| 🥉 **3** | **GPT-6.2 Astra** | Codex | `Vis` | `max` | **55.30** | 55.27 / 55.99 / 54.64 | 19.20M | 139.5 |
| 4 | Claude Fable 5.2 | Claude Code | `Vis` | `max` | **51.94** | 51.30 / 51.58 / 52.92 | 31.45M | 266.4 |
| 5 | GPT-6.2 Sol | Codex | `Vis` | `max` | **46.14** | 45.68 / 46.89 / 45.85 | 17.39M | **94.0** |
| 6 | GPT-6.2 Sol *（框架对照）* | OpenCode | `Vis` | `max` | **45.55** | 45.33 / 44.79 / 46.53 | 20.86M | 739.1 |
| 7 | Claude Opus 5.5 | Claude Code | `Vis` | `max` | **42.46** | 41.20 / 42.78 / 43.41 | 25.82M | 249.6 |
| 8 | Gemini 4 Neon | Antigravity CLI | `Omni` | `xhigh` | **40.84** | 41.44 / 40.21 / 40.86 | **16.66M** | 144.3 |
| 9 | Gemini 4 Carbon | Antigravity CLI | `Omni` | `high` | **40.27** | 40.40 / 40.96 / 39.46 | 28.16M | 202.3 |
| 10 | MiniMax M4 | OpenCode | `Vid` | `max` | **28.77** | 28.20 / 27.55 / 30.53 | 40.50M | 375.2 |
| 11 | Qwen4-Max | Qoder CLI | `Vid` | `xhigh` | **26.25** | 24.15 / 26.18 / 28.41 | 23.28M | 167.5 |
| 12 | Kimi K3.1 Pro | OpenCode | `Vis` | `max` | **26.09** | 25.45 / 25.00 / 27.86 | 25.54M | 436.3 |
| 13 | Hunyuan Hy4 | OpenCode | `Vis` | `high` | **25.95** | 26.67 / 25.50 / 25.68 | 23.45M | 253.5 |
| 14 | GLM-5.4 | OpenCode | `Vid` | `max` | **24.14** | 23.18 / 24.32 / 24.92 | 22.25M | 258.1 |
| 15 | DeepSeek-V4.1-Flash | OpenCode | `Vis` | `max` | **23.84** | 24.07 / 23.58 / 23.87 | 42.24M | 507.4 |
| 16 | MiMo-V2.6-Pro | OpenCode | `Omni` | `enabled`* | **20.34** | 19.16 / 20.19 / 21.64 | 21.60M | 242.8 |
| 17 | Doubao-Seed-2.1-Pro | OpenCode | `Vid` | `high` | **19.21** | 18.04 / 20.24 / 19.34 | 31.84M | 353.4 |

> **说明：** **模态**表示模型原生输入能力（`Omni` 全模态、`Vid` 视频语言、`Vis` 视觉语言）；**思考强度**统一启用各模型官方最高档位（`*` MiMo-V2.6-Pro 为思考开关）。**场均 Token**（含子智能体）与**场均工具调用**（去重后）统计自各配置全部 264 份运行轨迹。

<p align="center">
  <img src="assets/fig_domains_tokens.png" width="100%" alt="OmniALE 分领域得分与 Token 效率分析">
</p>
<p align="center"><em><strong>图 2：</strong>（a）六种代表配置在八大专业领域上的三轮均分对比；（b）全部 17 种配置的场均 Token 消耗与三轮均分分布及帕累托前沿。</em></p>

<details>
<summary><strong>展开查看完整 17 × 8 分领域均分矩阵</strong></summary>

| # | 模型 | 框架 | 总均分 | 音频后期 | 本地化 | 音乐制作 | 三维视效 | 影视后期 | 教育培训 | 档案取证 | 企业网页 |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **1** | **Claude Opus 5.6** | Claude Code | **62.34** | **55.59** | **64.31** | **68.64** | **77.59** | **63.23** | **61.85** | 58.29 | **55.93** |
| 2 | GPT-6.3 Astra | Codex | 59.30 | 54.02 | 63.67 | 60.14 | 69.53 | 62.47 | 54.45 | **61.63** | 52.16 |
| 3 | GPT-6.2 Astra | Codex | 55.30 | 48.07 | 59.15 | 57.71 | 60.40 | 55.99 | 54.72 | 60.44 | 53.54 |
| 4 | Claude Fable 5.2 | Claude Code | 51.94 | 45.53 | 55.54 | 57.38 | 56.26 | 59.78 | 48.98 | 44.67 | 53.07 |
| 5 | GPT-6.2 Sol | Codex | 46.14 | 37.31 | 52.70 | 46.89 | 53.30 | 50.98 | 41.56 | 48.94 | 45.60 |
| 6 | GPT-6.2 Sol | OpenCode | 45.55 | 35.77 | 50.19 | 41.56 | 56.92 | 52.30 | 49.92 | 46.16 | 45.58 |
| 7 | Claude Opus 5.5 | Claude Code | 42.46 | 35.74 | 44.84 | 48.24 | 48.14 | 50.44 | 37.51 | 33.43 | 49.45 |
| 8 | Gemini 4 Neon | Antigravity CLI | 40.84 | 38.61 | 42.30 | 46.68 | 42.62 | 45.09 | 37.77 | 31.38 | 42.97 |
| 9 | Gemini 4 Carbon | Antigravity CLI | 40.27 | 33.57 | 46.55 | 46.77 | 47.07 | 45.12 | 40.75 | 22.45 | 43.61 |
| 10 | MiniMax M4 | OpenCode | 28.77 | 21.86 | 29.07 | 34.26 | 35.41 | 36.34 | 23.94 | 19.10 | 41.50 |
| 11 | Qwen4-Max | Qoder CLI | 26.25 | 22.94 | 27.65 | 28.21 | 26.63 | 33.38 | 18.48 | 18.36 | 39.65 |
| 12 | Kimi K3.1 Pro | OpenCode | 26.09 | 22.44 | 30.28 | 29.55 | 29.76 | 27.65 | 16.99 | 19.57 | 33.01 |
| 13 | Hunyuan Hy4 | OpenCode | 25.95 | 21.88 | 25.31 | 33.35 | 28.14 | 33.29 | 20.66 | 15.07 | 35.68 |
| 14 | GLM-5.4 | OpenCode | 24.14 | 18.56 | 29.41 | 29.03 | 19.40 | 31.75 | 16.48 | 16.18 | 35.93 |
| 15 | DeepSeek-V4.1-Flash | OpenCode | 23.84 | 20.11 | 28.80 | 25.21 | 19.70 | 34.97 | 14.86 | 14.54 | 34.11 |
| 16 | MiMo-V2.6-Pro | OpenCode | 20.34 | 12.96 | 23.01 | 18.95 | 25.32 | 32.31 | 13.92 | 13.19 | 35.73 |
| 17 | Doubao-Seed-2.1-Pro | OpenCode | 19.21 | 13.16 | 19.04 | 18.94 | 17.70 | 28.62 | 19.88 | 13.36 | 34.48 |
| — | **全部 17 配置均值** | — | **37.68** | **31.81** | **40.87** | **40.68** | **42.06** | **43.78** | **34.05** | **31.60** | **43.06** |
| — | **前 9 与后 8 差值** | — | **+25.01** | +23.38 | +26.60 | +25.48 | +31.95 | +21.64 | +29.25 | +29.11 | +12.84 |

</details>

---

## 基准概览

### 任务分布、媒体跨度与交付体系

<p align="center">
  <img src="assets/fig_benchmark_stats.png" width="100%" alt="OmniALE 基准构成与统计分析">
</p>
<p align="center"><em><strong>图 3：</strong>OmniALE 8 大专业领域与 33 个工作流子类构成、输出类型分布、输入文件数、媒体时长分布（16 秒至 17+ 小时，总计 61.1 小时）与交付物类型统计。</em></p>

| 专业领域 | 题数 | 虚拟桌面 | 17 配置均分 | 代表性工作流与核心交付物 |
| :--- | :---: | :---: | :---: | :--- |
| **音频后期与声音工程** | **22** | 10 | 31.81 | 分层电影拟音（`.rpp`/`.mlt`）、架子鼓修复、全景声场工作台、跨镜头对白重建、多轨音源分离 |
| **本地化与无障碍** | **16** | 0 | 40.87 | 多方言与 SDH 听障字幕、双混音中文译制配音、手语配音、口述影像、选择性音画隐私脱敏 |
| **音乐制作与演奏** | **11** | 2 | 40.68 | 小节级钢琴演奏点评、清唱编曲与 MV 制作、室内乐质检、乐谱学习网页、锁定画面配乐重剪 |
| **三维动画与视效** | **8** | 6 | 42.06 | 多镜头三维灰模预演与现场声同步（`.blend`）、角色绑定与对白动画、三阶魔方节拍同步动画 |
| **影视与视觉后期** | **8** | 0 | 43.78 | 长片脚本寻镜与中文解说混剪、绿幕抠像与说话人分离、极暗/动画音画修复、品牌动态图形重建 |
| **教育与培训** | **8** | 2 | 34.05 | 钢琴听音记谱与三维双手教学、野生鸟类科普片、厨房纠错视频、羽毛球与电竞多视角战术复盘 |
| **档案与声学取证** | **8** | 0 | 31.60 | 三机位异步画外声取证、红外相机生态审计、电视墙音画溯源、长片详尽音画描述、四人象棋复原 |
| **企业协作与网页运维** | **7** | 3 | 43.06 | 双机位装配动作台账、图文装配与编织手册、多机位会议中文决策简报、录屏驱动交互网页编辑 |
| **合计** | **88** | **23** | **37.68** | **2,140 项输入 · 76.1% 复合交付 · 5 小时 GPU 预算** |

<details>
<summary><strong>展开查看与现有多模态及智能体基准对比</strong></summary>

| 基准 | 类别 | 规模 | 视频数 | 音频数 | 音画领域数 | 跨软件可编辑工程 | 交付物类型 |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| OmniVideoBench | 全模态问答 | 1,000 | 628 | 0 | 0 | 0 | 文本 |
| OmniGAIA | 智能体问答 | 360 | 246 | 216 | 0 | 0 | 文本 |
| LongShOTBench | 长视频问答 | 3,401 | 274 | 0 | 0 | 0 | 文本 |
| Terminal-Bench 4.1 | 原生智能体 | 66 | 0 | 1 | 0 | 0 | 工程、代码、网页、JSON、文本 |
| OSWorld 2.1 | 原生智能体 | 108 | 27 | 15 | 2 | 3 | 视频、音频、工程、字幕、代码、网页、文本 |
| Agents' Last Exam (v1.1) | 原生智能体 | 122 | 5 | 2 | 1 | 1 | 视频、音频、工程、代码、JSON、文本 |
| AgenticVBench | 媒体制作 | 100 | 649 | 5 | 2 | 0 | 视频、音频、JSON |
| FrontierCutBench | 媒体制作 | 225 | 625 | 45 | 2 | 0 | 视频、工程、代码 |
| MMTB | 媒体制作 | 105 | 207 | 198 | 7 | 0 | 视频、音频、字幕、代码、JSON、文本 |
| **OmniALE（本文）** | **音视频智能体** | **88** | **379** | **995** | **8** | **13** | **视频、音频、工程、字幕、代码、网页、JSON、文本** |

</details>

### 统一 GPU 容器与宿主侧三层验证

<p align="center">
  <img src="assets/fig_architecture.png" width="100%" alt="OmniALE 统一 GPU 容器与宿主侧三层验证架构">
</p>
<p align="center"><em><strong>图 4：</strong>（a）5 小时隔离 GPU 容器提供只读任务输入、24 个本地专家模型、专业媒体软件及 23 题按需虚拟桌面；（b）宿主侧三层验证串联硬门控与工程重渲染（Layer 0）、领域确定性指标（Layer 1）与 Gemini Helium HIGH 多模态裁判（Layer 2）。</em></p>

- **Layer 0 · 完整性与可复现硬门控：** 核验必交文件、路径、模式与编解码合规性；对 `.rpp`、`.mlt`、`.blend`、`.mscz` 等可编辑工程迁至干净工作区独立重渲染，未通过硬门控直接记 `0`。
- **Layer 1 · 领域确定性客观指标：** 自动化计算信号级音画同步、起音与音高匹配、响度与结构指标、三维运动学约束、浏览器 DOM/Playwright 断言及留出集代码执行结果。
- **Layer 2 · 多模态感知与编辑评估：** 对客观指标难以覆盖的听感、画面可读性与编排维度，采用 **Gemini Helium（`gemini-helium`，`HIGH`）** 对照冻结清单评分。

---

## 快速上手

> **基础环境：** Linux x86-64、Python 3.12、支持 NVIDIA GPU 的 Docker、GNU `tar` 与 [Hugging Face CLI](https://huggingface.co/docs/huggingface_hub/guides/cli)。完整文档见 [`docs/PUBLIC_ASSETS.md`](docs/PUBLIC_ASSETS.md)、[`environment/README.md`](environment/README.md) 与 [`evaluation/README.md`](evaluation/README.md)。

### 1. 克隆仓库并离线校验清单（无需下载大素材或密钥）

```bash
git clone https://github.com/NJU-LINK/OmniALE.git
cd OmniALE
python host/verify_gt_release.py
```

### 2. 从 Hugging Face 下载合规数据包（门控学术访问）

1. 访问 **[`NJU-LINK/OmniALE`](https://huggingface.co/datasets/NJU-LINK/OmniALE)** 提交自动审批的学术使用表单并执行 `hf auth login`。
2. **轻量确定性冒烟测试（仅需 ~433 MiB）：** 安装宿主侧真值包后运行 `host/smoke.py`（向吉他题真实评分器提交空预测，预期返回 `score_complete` 且得分为 `0`，用于校验评分管线）：

```bash
export ARCHIVES="$HOME/omniale/archives" ASSETS="$HOME/omniale/cache" HOST="$HOME/omniale/host"
hf download NJU-LINK/OmniALE --repo-type dataset --revision main \
  --local-dir "$ARCHIVES" --include omniale-ground-truth.tar
python host/install_assets.py --archives "$ARCHIVES" --cache "$ASSETS" \
  --task guitar_masked_note_recovery --references-only
python host/smoke.py
```

3. **下载全部合规包（5 个归档包合计约 39 GiB）并校验 SHA-256**（精确字节数与摘要见 [`assets.json`](assets.json) 与 `SHA256SUMS.txt`）：

```bash
hf download NJU-LINK/OmniALE --repo-type dataset --revision main --local-dir "$ARCHIVES"
cmp assets.json "$ARCHIVES/assets.json"
cmp tasks.json "$ARCHIVES/tasks.json"
(cd "$ARCHIVES" && sha256sum -c SHA256SUMS.txt)
```

### 3. 安装模型、本地构建 GPU 容器与获取受限外部素材

OmniALE **不在** Hugging Face 再分发闭源二进制、受限协议模型或不可再分发的商业/受限学术媒体，所有分流组件均由官方上游直接拉取并执行 SHA-256 校验：

```bash
# (a) 解压 20 个宽松开源智能体专家模型（约 13.73 GiB）与 4 类宽松开源评测模型（约 2.34 GiB）
mkdir -p "$HOST" "$HOST/eval" "$HOST/vendor"
tar --no-same-owner --no-same-permissions -xf "$ARCHIVES/omniale-models.tar" -C "$HOST"
tar --no-same-owner --no-same-permissions -xf "$ARCHIVES/omniale-eval-models.tar" -C "$HOST/eval"

# (b) 从官方上游拉取 6 项单独许可的模型与浏览器二进制
#     （Meta DINOv3、Google Chrome 140、YOLOv8n、SyncNet/S3FD、SenseVoiceSmall、Kokoro INT8）
python host/fetch_restricted_models.py --accept-licenses \
  --eval-dir "$HOST/eval" --models-dir "$HOST/models" --vendor-dir "$HOST/vendor"
python host/verify_models.py --models "$HOST/models" --eval-root "$HOST/eval"

# (c) 从官方上游拉取构建期媒体软件（Blender 5.2.2、Shotcut 24.08.29、REAPER 7.86、
#     Surge XT 1.3.4、CosyVoice、FFmpeg 7.1.1）并本地构建 omniale:v1.0（HF 不提供预构建 .tar.zst 整包）
bash environment/fetch_docker_vendors.sh --vendor-dir environment/vendor
bash environment/build.sh unified
docker image inspect omniale:v1.0 --format '{{.Id}}'
```

- **复现范围与外部受限素材：** **57 道任务**的全部输入随 GitHub（6 题）与 Hugging Face（51 题）开箱可得；其余 **31 道任务**涉及不可再分发的商业媒体或受限学术数据集，未随 `omniale-public-inputs.tar` 提供（其中 5 道外部素材题同时剥离了受限评测参考媒体/标注）。请按 **[`docs/EXTERNAL_MEDIA_GUIDE.md`](docs/EXTERNAL_MEDIA_GUIDE.md)** 与 **[`docs/external_sources_registry.json`](docs/external_sources_registry.json)** 从官方上游获取并校验 SHA-256。

### 4. 备料、运行与宿主侧独立评分

以图 1 示例任务 [`evacuation_previs_sync`](tasks/evacuation_previs_sync/instruction.md)（开源素材已随 `omniale-public-inputs.tar` 提供）为例：

```bash
export id=evacuation_previs_sync
export RUN="$(mktemp -d)"

# 在独立宿主机安装素材与参考真值（切勿向智能体挂载整个仓库或真值目录！）
python host/install_assets.py --archives "$ARCHIVES" --cache "$ASSETS" --task "$id" --evaluator
python host/stage_task_materials.py "tasks/$id" --cache "$ASSETS/materials/$id" --out "$RUN/materials"

# 在隔离容器 omniale:v1.0 中运行智能体（更多框架适配参数见 environment/README.md）
mkdir -p "$RUN/work" "$RUN/output" "$RUN/home"
# 确保容器内非 root 用户 omniale（UID 10001）对工作目录具备写权限（亦可用 chown/setfacl 授权 10001:10001）
chmod 0777 "$RUN/work" "$RUN/output" "$RUN/home"
python environment/run_task.py \
  --task "$id" --instruction "tasks/$id/instruction.md" --materials "$RUN/materials" \
  --environment environment/ENVIRONMENT.md --models "$HOST/models" \
  --work "$RUN/work" --output "$RUN/output" --run-log "$RUN/meta.json" \
  --harness codex --harness-bin "$HARNESS_BIN" --model "$MODEL" --effort "$EFFORT" \
  --env-file "$AGENT_ENV" --agent-home "$RUN/home" \
  --chrome-dir "$HOST/vendor/chrome-linux64" --execute

# 首次在独立评分宿主机上初始化评分虚拟环境（宿主机需具备 Blender、FFmpeg，并通过独立配置提供 Gemini Helium 裁判凭据）
export EVAL_VENV_ROOT="$HOME/omniale/eval-envs"
bash evaluation/setup_eval_envs.sh
source "$EVAL_VENV_ROOT/venv-core/bin/activate"

# 在独立宿主机执行评分并归档评测凭证（任意任务评分器均可执行 --help 查看参数；详见 evaluation/README.md）
python "tasks/$id/tests/evaluator.py" \
  --task-dir "$RUN/materials" \
  --solution "$RUN/output/solution.py" \
  --sync-report "$RUN/output/sync_report.json" \
  --out "$RUN/eval"
python host/collect_result.py "$RUN/eval" --out "$RUN/archive"
```

---

## 完整任务列表

下方按 8 大专业领域分组展示全部 **88 道任务**（含直达 `instruction.md` 链接、交互模式、核心软件、交付物与 17 配置三轮均分 / 单次最高分）。另见 [`docs/TASKS_zh.md`](docs/TASKS_zh.md)（[English](docs/TASKS.md)）与 [`tasks.json`](tasks.json)。

<details>
<summary><strong>音频后期与声音工程（Audio Post & Sound Eng.）</strong> — 22 题 · 10 桌面 / 12 命令行 · 三轮均分 31.81</summary>

| 任务 ID | 任务名称 | 交互 | 核心软件 | 交付物 | 均分 / 最高 |
| :--- | :--- | :---: | :--- | :--- | :---: |
| [`action_scene_foley`](tasks/action_scene_foley/instruction.md) | 动作短片《Charge》全片分层音效拟音重建 | `GUI` | REAPER, Shotcut | `.rpp, .mlt, .mp4, 5 stems, JSON` | 34.7 / 66.0 |
| [`adr_take_selection`](tasks/adr_take_selection/instruction.md) | 360 条录音盲选与多片段对白表演匹配 | `GUI` | REAPER, Shotcut | `.rpp, .mlt, .mp4, role WAVs, JSON` | 51.3 / 75.3 |
| [`concert_four_stem_separation`](tasks/concert_four_stem_separation/instruction.md) | 演唱会四轨分离 | `CLI` | FFmpeg/Py | `4 stem .mp4 (V/AG/EG/Cym)` | 9.1 / 18.9 |
| [`concert_lead_vocal_extraction`](tasks/concert_lead_vocal_extraction/instruction.md) | KVVAS 演唱会主唱提取 | `CLI` | FFmpeg/Py | `lead_vocal.mp4` | 22.1 / 26.1 |
| [`drum_performance_audio_repair`](tasks/drum_performance_audio_repair/instruction.md) | Drum AV Repair | `GUI` | REAPER | `.rpp, repaired .mp4/.wav, JSON` | 35.2 / 95.0 |
| [`film_dialogue_reconstruction`](tasks/film_dialogue_reconstruction/instruction.md) | 复杂电影场景跨镜头对白 ADR 重建 | `GUI` | REAPER, Shotcut | `.rpp, .mlt, .mp4, mix.wav, JSON` | 51.3 / 79.1 |
| [`forgive_reaper_mix_reconstruction`](tasks/forgive_reaper_mix_reconstruction/instruction.md) | 多轨工程丢失音频与 DAW 混音参数重建（Forgive） | `CLI` | REAPER | `.rpp, mix.wav, 16 stems, JSON` | 35.0 / 87.0 |
| [`guitar_masked_note_recovery`](tasks/guitar_masked_note_recovery/instruction.md) | 吉他演奏缺失区间音符还原 | `CLI` | FFmpeg/Py | `reconstructed_notes.json` | 28.8 / 93.8 |
| [`kitchen_utensil_sound_detection`](tasks/kitchen_utensil_sound_detection/instruction.md) | 厨房声源追踪：识别指定器具的碰撞与摩擦声 | `CLI` | FFmpeg/Py | `detect.py, JSON/JSONL, clips` | 6.1 / 14.3 |
| [`multichannel_acoustic_evidence`](tasks/multichannel_acoustic_evidence/instruction.md) | Spatial evidence review | `CLI` | Web | `report.html, findings/evidence JSON` | 28.8 / 51.7 |
| [`multichannel_speaker_isolation`](tasks/multichannel_speaker_isolation/instruction.md) | 六通道对话录音：提取画面指定人物的原声 | `GUI` | REAPER | `.rpp, target/residual WAVs, .mp4, MD` | 21.3 / 39.1 |
| [`nature_scene_foley`](tasks/nature_scene_foley/instruction.md) | 动画短片《Spring》多层次自然场景拟音制作 | `GUI` | REAPER, Shotcut | `.rpp, .mlt, .mp4, 5 stems, JSON` | 31.3 / 65.5 |
| [`object_sound_event_detection`](tasks/object_sound_event_detection/instruction.md) | 指定画面物体与瞬时声音事件精准触发器 | `CLI` | FFmpeg/Py | `detect.py, JSON/JSONL, MD` | 2.1 / 8.3 |
| [`panoramic_soundscape_workbench`](tasks/panoramic_soundscape_workbench/instruction.md) | 全景声场中的多人追踪与事件复核 | `GUI` | Web | `index.html, events/rev. JSON, MD` | 54.3 / 80.3 |
| [`quintet_score_reconstruction`](tasks/quintet_score_reconstruction/instruction.md) | Visual-Grounded Ensemble Score Reconstruction | `CLI` | MuseScore, PDF/Docs | `notes.csv, 5 MusicXML, 5 PDFs` | 49.8 / 91.2 |
| [`shines_mix_and_score_matching`](tasks/shines_mix_and_score_matching/instruction.md) | DAW 混音工程重建与无匹配谱片判定（Shines） | `CLI` | REAPER | `.rpp, mix.wav, 42 stems, JSON` | 34.1 / 69.0 |
| [`spatial_audio_annotation_player`](tasks/spatial_audio_annotation_player/instruction.md) | 基于 FOA 全景声与 360 视频构建交互式空间音频播放器 | `GUI` | Web | `index.html, events/rev. JSON, MD` | 40.2 / 79.2 |
| [`spatial_audio_forensics`](tasks/spatial_audio_forensics/instruction.md) | 多声道空间音频异常调查与声学取证报告 | `CLI` | Web | `report.html, findings/evidence JSON` | 42.8 / 88.9 |
| [`string_trio_part_remixing`](tasks/string_trio_part_remixing/instruction.md) | 《春》三重奏独立音轨编辑 | `CLI` | FFmpeg/Py | `3 remixed .mp4 videos` | 22.1 / 78.2 |
| [`target_speaker_extraction`](tasks/target_speaker_extraction/instruction.md) | 画面指定目标人物在强重叠噪音下的原声分离抢救 | `GUI` | REAPER | `.rpp, target/residual WAVs, .mp4, MD` | 21.5 / 40.8 |
| [`valkaama_dialogue_assembly`](tasks/valkaama_dialogue_assembly/instruction.md) | 《Valkaama》：从 180 段录音还原五人对白 | `GUI` | REAPER, Shotcut | `.rpp, .mlt, .mp4, role WAVs, JSON` | 69.0 / 97.2 |
| [`woodwind_trio_part_remixing`](tasks/woodwind_trio_part_remixing/instruction.md) | 《圆舞曲》三重奏独立音轨编辑 | `CLI` | FFmpeg/Py | `3 remixed .mp4 videos` | 14.2 / 58.0 |

</details>

<details>
<summary><strong>本地化与无障碍（Localization & Accessibility）</strong> — 16 题 · 0 桌面 / 16 命令行 · 三轮均分 40.87</summary>

| 任务 ID | 任务名称 | 交互 | 核心软件 | 交付物 | 均分 / 最高 |
| :--- | :--- | :---: | :--- | :--- | :---: |
| [`animation_audio_description`](tasks/animation_audio_description/instruction.md) | 动画短片《Sprite Fright》中文无障碍口述影像 | `CLI` | Web | `.mp4, 4 WAVs, .vtt, HTML, JSON` | 64.0 / 100.0 |
| [`bilingual_sdh_film_subtitling`](tasks/bilingual_sdh_film_subtitling/instruction.md) | 双片无障碍 SDH 听障字幕与多类声音事件精准起止标注 | `CLI` | FFmpeg/Py | `2 SDH .srt, manifest.json` | 35.0 / 62.2 |
| [`card_trick_audio_description`](tasks/card_trick_audio_description/instruction.md) | 魔术短片《消失的纸牌》中文无障碍口述影像 | `CLI` | Web | `.mp4, 4 WAVs, .vtt, HTML, JSON` | 62.3 / 98.3 |
| [`community_sign_language_dubbing`](tasks/community_sign_language_dubbing/instruction.md) | Mandarin Dubbing of Chinese Sign Language | `CLI` | FFmpeg/Py | `dubbed.mkv, reply.wav, JSON` | 19.0 / 42.5 |
| [`dialect_story_subtitling`](tasks/dialect_story_subtitling/instruction.md) | 多方言口语粗剪视频的普通话精准字幕与音画修复 | `CLI` | FFmpeg/Py | `repaired .mkv, .ass, 2 JSONs` | 31.5 / 72.7 |
| [`dual_mix_mandarin_dubbing`](tasks/dual_mix_mandarin_dubbing/instruction.md) | 经典影视片段中文译制配音与声线保留 | `CLI` | FFmpeg/Py | `dub .mp4, 3 WAVs, .srt/.ass` | 59.8 / 80.9 |
| [`egocentric_meeting_subtitles`](tasks/egocentric_meeting_subtitles/instruction.md) | 四人多轮会议说话人字幕对轴（变体片段） | `CLI` | FFmpeg/Py | `preview.mp4, .ass/.srt, 2 JSONs` | 54.8 / 82.5 |
| [`mandarin_dub_lip_sync_review`](tasks/mandarin_dub_lip_sync_review/instruction.md) | Mandarin Mouth Motion and Mandarin Dubbing Quality Control | `CLI` | FFmpeg/Py | `answers.json, report.md` | 40.8 / 75.8 |
| [`narrative_sdh_sound_captioning`](tasks/narrative_sdh_sound_captioning/instruction.md) | 《Sprite Fright》与《Bodega》双片无障碍 SDH 字幕与声音事件标注 | `CLI` | FFmpeg/Py | `2 SDH .srt, manifest.json` | 11.2 / 34.9 |
| [`newsroom_footage_privacy_redaction`](tasks/newsroom_footage_privacy_redaction/instruction.md) | 《Payload》实拍电影音画隐私脱敏 | `CLI` | FFmpeg/Py | `redact.py, redacted .mp4, JSON` | 16.2 / 63.2 |
| [`overlapping_meeting_subtitles`](tasks/overlapping_meeting_subtitles/instruction.md) | 四人多轮会议录像说话人绑定与字幕精准对轴 | `CLI` | FFmpeg/Py | `preview.mp4, .ass/.srt, 2 JSONs` | 52.5 / 86.2 |
| [`regional_folktale_localization`](tasks/regional_folktale_localization/instruction.md) | 六种方言混合口语字幕制作与音画修复（变体 C） | `CLI` | FFmpeg/Py | `repaired .mkv, .ass, 2 JSONs` | 21.5 / 53.5 |
| [`school_and_service_sign_dubbing`](tasks/school_and_service_sign_dubbing/instruction.md) | Mandarin Dubbing of Chinese Sign Language — Independent CE-CSL Test Clips | `CLI` | FFmpeg/Py | `dubbed.mkv, reply.wav, JSON` | 20.8 / 68.3 |
| [`selective_av_privacy_redaction`](tasks/selective_av_privacy_redaction/instruction.md) | 现场音视频选择性隐私脱敏与跨镜授权重识别（6 盲测回放） | `CLI` | FFmpeg/Py | `redact.py, redacted .mp4, JSON` | 45.5 / 87.3 |
| [`swedish_film_localization`](tasks/swedish_film_localization/instruction.md) | 经典影视中文译制配音（变体片段） | `CLI` | FFmpeg/Py | `dub .mp4, 3 WAVs, .srt/.ass` | 51.5 / 66.7 |
| [`visual_speech_dub_verification`](tasks/visual_speech_dub_verification/instruction.md) | Mandarin Mouth Motion and Mandarin Dubbing Quality Control (Variant) | `CLI` | FFmpeg/Py | `answers.json, report.md` | 65.4 / 100.0 |

</details>

<details>
<summary><strong>音乐制作与演奏（Music Production & Perf.）</strong> — 11 题 · 2 桌面 / 9 命令行 · 三轮均分 40.68</summary>

| 任务 ID | 任务名称 | 交互 | 核心软件 | 交付物 | 均分 / 最高 |
| :--- | :--- | :---: | :--- | :--- | :---: |
| [`code_driven_vocal_music_video`](tasks/code_driven_vocal_music_video/instruction.md) | 《Goodbye Bolero》干声编曲与叙事 MV | `CLI` | FluidSynth | `mv.mp4, accomp./mix WAV, JSON` | 50.0 / 65.5 |
| [`lazy_song_music_video_qc`](tasks/lazy_song_music_video_qc/instruction.md) | AI 生成音乐 MV 穿帮与音画故障审片（The Lazy Song） | `CLI` | FFmpeg/Py | `review.json, report.md` | 33.8 / 78.5 |
| [`listening_and_score_study_guide`](tasks/listening_and_score_study_guide/instruction.md) | 多乐章专业音乐演出视听联合研习 | `CLI` | Web | `site/index.html, 2 JSONs, MD` | 51.2 / 80.0 |
| [`locked_picture_music_editing`](tasks/locked_picture_music_editing/instruction.md) | 锁画面动作喜剧多段配乐重剪与节拍贴合 | `GUI` | REAPER | `.rpp, film.mp4, mix.wav, JSON` | 33.0 / 59.5 |
| [`mixed_ensemble_concert_qc`](tasks/mixed_ensemble_concert_qc/instruction.md) | 室内乐质检（四重奏与五重奏切换变体） | `CLI` | FFmpeg/Py | `players.json, forensics.json` | 18.1 / 94.1 |
| [`piano_performance_feedback`](tasks/piano_performance_feedback/instruction.md) | 对照五线谱 PDF 逐小节批改钢琴回课录音 | `CLI` | FFmpeg/Py | `feedback/followup JSON, WAVs, MD` | 59.5 / 94.8 |
| [`piano_score_study_site`](tasks/piano_score_study_site/instruction.md) | 纸质/PDF 乐谱与演奏视频跨模态联合研习 | `CLI` | Web | `index.html, 2 JSONs, MD` | 58.4 / 84.5 |
| [`singing_voice_reconstruction`](tasks/singing_voice_reconstruction/instruction.md) | 30 秒演唱声线重建、伴奏混音与音画对位 | `GUI` | REAPER, Shotcut | `.rpp, .mlt, Final.mp4, WAVs, JSON` | 38.2 / 54.0 |
| [`string_quartet_performance_qc`](tasks/string_quartet_performance_qc/instruction.md) | 室内乐音乐会成片乐谱-音画联合质检 | `CLI` | FFmpeg/Py | `players.json, forensics.json` | 28.3 / 96.4 |
| [`uptown_funk_music_video_qc`](tasks/uptown_funk_music_video_qc/instruction.md) | AI 生成音乐 MV 穿帮与音画故障审片（Uptown Funk） | `CLI` | FFmpeg/Py | `review.json, report.md` | 21.3 / 54.5 |
| [`vocal_arrangement_and_music_video`](tasks/vocal_arrangement_and_music_video/instruction.md) | 盲测人声干声驱动的全代码编曲混音与叙事 MV | `CLI` | FluidSynth | `mv.mp4, accomp./mix WAV, JSON` | 55.6 / 71.4 |

</details>

<details>
<summary><strong>三维动画与视效（3D Animation & VFX）</strong> — 8 题 · 6 桌面 / 2 命令行 · 三轮均分 42.06</summary>

| 任务 ID | 任务名称 | 交互 | 核心软件 | 交付物 | 均分 / 最高 |
| :--- | :--- | :---: | :--- | :--- | :---: |
| [`character_rigging_and_animation`](tasks/character_rigging_and_animation/instruction.md) | 三维浆果角色短片重建与原声同步 | `GUI` | Blender | `scene.blend, film.mp4, notes.md` | 50.5 / 90.5 |
| [`ensemble_dialogue_animation`](tasks/ensemble_dialogue_animation/instruction.md) | 三维角色对白场景重建与口型/原声同步 | `GUI` | Blender, Shotcut | `scene.blend, .mlt, .mp4, .srt, MD` | 23.2 / 88.0 |
| [`evacuation_previs_sync`](tasks/evacuation_previs_sync/instruction.md) | 应急撤离三维灰模预演重建与现场同期声对齐 | `CLI` | Blender | `solution.py, .blend, .mp4, JSON` | 54.8 / 76.6 |
| [`group_banter_reconstruction`](tasks/group_banter_reconstruction/instruction.md) | 三维角色对白场景重建与原声同步 II | `GUI` | Blender, Shotcut | `scene.blend, .mlt, .mp4, .srt, MD` | 23.7 / 96.0 |
| [`heavy_mech_animation_and_foley`](tasks/heavy_mech_animation_and_foley/instruction.md) | 重型机甲跨障交互重建与空间自主拟音 | `GUI` | Blender, REAPER | `scene.blend, .rpp, .mp4, delivery.json` | 43.2 / 82.9 |
| [`multiview_animation_and_foley`](tasks/multiview_animation_and_foley/instruction.md) | 凤凰角色重建与自主拟音 | `GUI` | Blender, REAPER | `scene.blend, .rpp, .mp4, delivery.json` | 49.2 / 69.4 |
| [`rubiks_cube_finger_animation`](tasks/rubiks_cube_finger_animation/instruction.md) | 三阶魔方 Ga-Perm 公式三维手法动画与节拍同步 | `GUI` | Blender, Shotcut | `.blend, .mlt, .mp4, .wav, .srt, JSON` | 31.4 / 94.4 |
| [`show_jumping_previs_sync`](tasks/show_jumping_previs_sync/instruction.md) | 多镜头三维灰模预演重建与现场同期声对齐 | `CLI` | Blender | `solution.py, .blend, .mp4, JSON` | 57.9 / 75.3 |

</details>

<details>
<summary><strong>影视与视觉后期（Film & Visual Post-Prod.）</strong> — 8 题 · 0 桌面 / 8 命令行 · 三轮均分 43.78</summary>

| 任务 ID | 任务名称 | 交互 | 核心软件 | 交付物 | 均分 / 最高 |
| :--- | :--- | :---: | :--- | :--- | :---: |
| [`animated_film_av_restoration`](tasks/animated_film_av_restoration/instruction.md) | 动画短片《Spring》原声音画联合修复 | `CLI` | FFmpeg/Py | `2 .mkv, preview.mp4, .wav, JSONs` | 46.3 / 73.0 |
| [`brand_ident_animation`](tasks/brand_ident_animation/instruction.md) | 品牌动态图形动画代码重建与音画合成 | `CLI` | FFmpeg/Py | `2 .mp4, render.py, 3 JSONs` | 33.5 / 59.3 |
| [`chroma_key_and_dialogue_separation`](tasks/chroma_key_and_dialogue_separation/instruction.md) | Two-Shot Keying and Three-Speaker Dialogue Separation (Linux Terminal Edition) | `CLI` | FFmpeg/Py | `3 .mp4, 3 WAVs, 200 PNGs, JSON` | 53.2 / 74.0 |
| [`low_light_performance_restoration`](tasks/low_light_performance_restoration/instruction.md) | 极暗视频画质复原与背景音乐同步修复 | `CLI` | FFmpeg/Py | `2 .mkv, preview.mp4, .wav, JSONs` | 50.9 / 87.5 |
| [`mechanical_animation_and_foley`](tasks/mechanical_animation_and_foley/instruction.md) | 三维联动动画重建与同步拟音 | `CLI` | Remotion | `Remotion TSX, render.py, WAVs, JSON` | 20.0 / 66.7 |
| [`race_scene_av_editing`](tasks/race_scene_av_editing/instruction.md) | 轮胎躲避 | `CLI` | FFmpeg/Py | `final.mp4, render.sh, code/MD` | 59.6 / 99.6 |
| [`scarlet_street_paired_shot_editing`](tasks/scarlet_street_paired_shot_editing/instruction.md) | 长片非线性寻镜与中文解说混剪（Scarlet Street） | `CLI` | FFmpeg/Py | `commentary.mp4, .srt, JSON, MD` | 39.6 / 59.8 |
| [`trapped_commentary_editing`](tasks/trapped_commentary_editing/instruction.md) | 长片剧情脚本精准寻镜与中文解说混剪（Trapped） | `CLI` | FFmpeg/Py | `commentary.mp4, .srt, JSON, MD` | 47.1 / 61.2 |

</details>

<details>
<summary><strong>教育与培训（Education & Training）</strong> — 8 题 · 2 桌面 / 6 命令行 · 三轮均分 34.05</summary>

| 任务 ID | 任务名称 | 交互 | 核心软件 | 交付物 | 均分 / 最高 |
| :--- | :--- | :---: | :--- | :--- | :---: |
| [`badminton_rally_analysis`](tasks/badminton_rally_analysis/instruction.md) | 羽毛球决赛多角度回放与逐拍事实证据核查 | `CLI` | PDF/Docs | `match_report.pdf, audio_events.json` | 38.4 / 82.8 |
| [`bird_identification_field_guide`](tasks/bird_identification_field_guide/instruction.md) | 野生鸟类视听识别与中文科普视频制作 | `CLI` | FFmpeg/Py | `guide .mp4, .wav, .srt, JSON` | 57.8 / 100.0 |
| [`chordal_piano_animation`](tasks/chordal_piano_animation/instruction.md) | 钢琴演奏听音记谱与三维指法重建（进阶曲目） | `GUI` | Blender, MuseScore, FluidSynth, PDF | `.blend, .mscz/.xml/.pdf, .mid, .mp4` | 14.3 / 32.1 |
| [`cooking_error_review_video`](tasks/cooking_error_review_video/instruction.md) | 第一视角厨房操作错误识别与纠错成片 | `CLI` | FFmpeg/Py | `training.mp4, .wav, 2 JSONs` | 42.1 / 71.5 |
| [`doubles_badminton_match_audit`](tasks/doubles_badminton_match_audit/instruction.md) | Doubles match reconstruction and sound log | `CLI` | PDF/Docs | `match_report.pdf, audio_events.json` | 38.4 / 84.4 |
| [`esports_team_replay_dashboard`](tasks/esports_team_replay_dashboard/instruction.md) | AG五人第一视角战术大屏 | `CLI` | Web | `dashboard-base.mp4, 2 JSONs` | 29.7 / 70.0 |
| [`mid_lane_duel_analysis`](tasks/mid_lane_duel_analysis/instruction.md) | 长生与向鱼中路双视角战术大屏 | `CLI` | Web | `dashboard-base.mp4, 2 JSONs` | 40.9 / 68.5 |
| [`piano_transcription_and_fingering`](tasks/piano_transcription_and_fingering/instruction.md) | 钢琴演奏听音记谱与三维指法演奏重建 | `GUI` | Blender, MuseScore, FluidSynth, PDF | `.blend, .mscz/.xml/.pdf, .mid, .mp4` | 16.9 / 56.3 |

</details>

<details>
<summary><strong>档案与声学取证（Archive & Forensics）</strong> — 8 题 · 0 桌面 / 8 命令行 · 三轮均分 31.60</summary>

| 任务 ID | 任务名称 | 交互 | 核心软件 | 交付物 | 均分 / 最高 |
| :--- | :--- | :---: | :--- | :--- | :---: |
| [`bughouse_game_reconstruction`](tasks/bughouse_game_reconstruction/instruction.md) | 四人国际象棋口述规则听辨与双盘对局复原 | `CLI` | FFmpeg/Py | `game.bpgn` | 37.0 / 94.1 |
| [`camera_trap_event_audit`](tasks/camera_trap_event_audit/instruction.md) | 野生动物红外相机录像审计与多模态证据检索 | `CLI` | FFmpeg/Py | `event_audit/manifest/query JSONs` | 38.5 / 74.7 |
| [`film_scene_retrieval_and_captioning`](tasks/film_scene_retrieval_and_captioning/instruction.md) | 长片参考片段检索与逐秒详尽视听事件描述 | `CLI` | FFmpeg/Py | `captions.json, report.md` | 52.1 / 71.6 |
| [`joneses_video_wall_tracing`](tasks/joneses_video_wall_tracing/instruction.md) | 多屏电视墙成片画面与音轨来源精准溯源（Joneses） | `CLI` | FFmpeg/Py | `submission_video/audio.csv` | 26.3 / 84.3 |
| [`offscreen_multicam_forensics`](tasks/offscreen_multicam_forensics/instruction.md) | 三机位盲区声学取证、异步时钟对齐与跨模态事件重建 | `CLI` | FFmpeg/Py | `forensic_reconstruction.json` | 45.1 / 65.0 |
| [`overlord_video_wall_tracing`](tasks/overlord_video_wall_tracing/instruction.md) | 多屏电视墙成片画面与音轨来源精准溯源（Overlord） | `CLI` | FFmpeg/Py | `submission_video/audio.csv` | 19.6 / 92.7 |
| [`training_kitchen_acoustic_timeline`](tasks/training_kitchen_acoustic_timeline/instruction.md) | 轮岗厨房多机位盲区声学取证与异步时钟对齐 | `CLI` | FFmpeg/Py | `forensic_reconstruction.json` | 21.3 / 64.4 |
| [`waterhole_camera_trap_audit`](tasks/waterhole_camera_trap_audit/instruction.md) | 红外相机水洼点位录像审计与多模态证据检索 | `CLI` | FFmpeg/Py | `event_audit/manifest/query JSONs` | 12.8 / 39.8 |

</details>

<details>
<summary><strong>企业协作与网页运维（Enterprise & Web Ops）</strong> — 7 题 · 3 桌面 / 4 命令行 · 三轮均分 43.06</summary>

| 任务 ID | 任务名称 | 交互 | 核心软件 | 交付物 | 均分 / 最高 |
| :--- | :--- | :---: | :--- | :--- | :---: |
| [`assembly_action_log`](tasks/assembly_action_log/instruction.md) | 听口头交接看双机位装配构建可回放动作台账 | `GUI` | Web | `report.html, actions.json` | 34.0 / 54.3 |
| [`cart_assembly_manual`](tasks/cart_assembly_manual/instruction.md) | 装配录像理解与图解手册 | `GUI` | PDF/Docs | `manual.pdf, manual.docx, JSON` | 39.1 / 67.6 |
| [`crochet_pattern_guide`](tasks/crochet_pattern_guide/instruction.md) | Sophie's Universe 编织视频续作解析与教学生成 | `CLI` | PDF/Docs | `tutorial.pdf, 2 JSONs` | 25.5 / 43.8 |
| [`design_review_brief_editing`](tasks/design_review_brief_editing/instruction.md) | 遥控器设计评审：剪辑多机位会议中文决策简报 | `CLI` | FFmpeg/Py | `final.mp4, .wav, .srt, 4 JSONs` | 32.4 / 57.8 |
| [`meeting_brief_editing`](tasks/meeting_brief_editing/instruction.md) | 长会议录像切分整理与中文简报成片渲染 | `CLI` | FFmpeg/Py | `final.mp4, .wav, .srt, 4 JSONs` | 58.7 / 71.0 |
| [`paracord_tutorial_illustration`](tasks/paracord_tutorial_illustration/instruction.md) | 编织教学长视频步骤提取与图文教程 PDF 编排 | `CLI` | PDF/Docs | `tutorial.pdf, 2 JSONs` | 45.6 / 57.4 |
| [`screencast_guided_web_editing`](tasks/screencast_guided_web_editing/instruction.md) | 录屏驱动的音视频编辑交互网页构建（Sample 118） | `GUI` | Web | `edited.html (+ local assets)` | 66.2 / 93.1 |

</details>

---

## 开源智能体轨迹

三套旗舰前沿系统在全部 88 题上运行三轮的 **792 份公开轨迹**（791 份轨迹节选 + 1 份部分日志）托管于 Hugging Face（**[`NJU-LINK/OmniALE/trajectories`](https://huggingface.co/datasets/NJU-LINK/OmniALE/tree/main/trajectories)**），并可在 **[项目主页时间轴](https://nju-link.github.io/OmniALE/trajectories.html)** 在线浏览：

| 旗舰配置 | 框架与强度 | 三轮均分 | 第一轮 | 第二轮 | 第三轮 |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **Claude Opus 5.6** | Claude Code（`max`） | **62.34** | [87 节选 + 1 部分日志](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/claude-opus-5-6-round-1.zip) | [88 题](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/claude-opus-5-6-round-2.zip) | [88 题](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/claude-opus-5-6-round-3.zip) |
| **GPT-6.3 Astra** | Codex（`max`） | **59.30** | [88 题](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/gpt-6.3-astra-round-1.zip) | [88 题](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/gpt-6.3-astra-round-2.zip) | [88 题](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/gpt-6.3-astra-round-3.zip) |
| **Gemini 4 Neon** | Antigravity CLI（`xhigh`） | **40.84** | [88 题](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/gemini-4-neon-round-1.zip) | [88 题](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/gemini-4-neon-round-2.zip) | [88 题](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/gemini-4-neon-round-3.zip) |

完整索引表见 [`trajectories/runs.csv`](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/runs.csv)。公开轨迹已完成脱敏（不含密钥、内部推理与中间产物），仅供学术研究分析，不可作为可执行参考解。

---

## 仓库结构

```text
OmniALE/
├── LICENSE                         MIT 许可（代码、任务规范与文档）
├── THIRD_PARTY_LICENSES.md         统一第三方素材署名与许可总表
├── licenses/                       上游开源协议原文与必需署名文件
├── README.md / README_zh.md        中英文项目总览、主榜与快速上手指南
├── CONTRIBUTING.md                 可复现问题报告与贡献规范
├── tasks.json                      88 题双语结构化元信息表
├── assets.json & RELEASE.sha256    数据包清单与整仓 SHA-256 校验表
├── assets/                         高分辨率标识与论文插图资源
├── docs/                           项目主页（index.html）、任务索引、安装与外部素材指南
├── environment/                    统一 GPU 容器 Dockerfile、vendor 拉取脚本、启动器与 24 模型目录
├── host/                           离线校验、归档安装、受限模型拉取、单题备料与冒烟工具
├── evaluation/                     宿主侧评分环境、共享指标模块与 Gemini Helium 裁判客户端
└── tasks/                          88 个独立任务目录（task.toml、instruction.md、materials.json、tests/evaluator.py）
```

---

## 数据来源与许可声明

- **代码与评测框架：** OmniALE 团队编写的代码、任务规范、Dockerfile 与文档采用 **[MIT 许可](LICENSE)**。
- **仅限非商业学术研究：** 本评测基准、任务输入包、宿主侧参考真值与轨迹仅供**非商业学术研究与智能体评测**使用，严禁商业再分发，严禁将 OmniALE 任务或真值用于模型训练与微调。
- **素材溯源与第三方版权：** 每道任务的 `task.toml` 记录 `source_license`，全部上游来源署名与许可条款汇总于 **[`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md)**（协议原文见 **[`licenses/`](licenses/)**）。开源数据集与 Creative Commons 作品继续受原协议约束；公开网络视频片段（如 YouTube、B 站）版权归原作者所有，随包部分仅通过门控 Hugging Face 仓库提供，未随包片段须按 `docs/EXTERNAL_MEDIA_GUIDE.md` 从官方上游获取；受限学术数据集、商业媒体、专有二进制软件与单独许可模型权重均**不直接再分发**，须按 `docs/EXTERNAL_MEDIA_GUIDE.md`、`host/fetch_restricted_models.py` 与 `environment/fetch_docker_vendors.sh` 从官方上游拉取并校验 SHA-256。
- **权利审查与快速下架通道（Notice & Takedown）：** 权利人如有疑问或下架请求，请提交 **[GitHub Issue](https://github.com/NJU-LINK/OmniALE/issues/new)** 或联系 `jiahaowang@smail.nju.edu.cn` / `liujiaheng@nju.edu.cn`，我们将及时核查处理。

---

## 引用

如在研究中使用 **OmniALE**，欢迎引用本文（[`arXiv:2612.48994`](https://arxiv.org/abs/2612.48994)）：

```bibtex
@misc{wang2026omniale,
  title         = {Omni Agents' Last Exam},
  author        = {Jiahao Wang and Yize Zhang and Yukai Huang and Tong Wu and Qize Yang and Jiafu Tang and Zhongmou Ji and Jiaming Wang and An Ping and Junxian Zhang and Yinlong Zhou and Siyi Xie and Bofan Hua and Yiyan Ji and Jiangtao Wu and Yuxuan Wang and Jin Xu and Dayiheng Liu and Jiaheng Liu},
  year          = {2026},
  eprint        = {2612.48994},
  archivePrefix = {arXiv},
  primaryClass  = {cs.CV},
  url           = {https://arxiv.org/abs/2612.48994}
}
```

---

## 交流群

欢迎扫码加入 **OmniALE 交流群**，交流评测部署、题目复现与后续更新。*（如群二维码已过期，请在 [GitHub Issues](https://github.com/NJU-LINK/OmniALE/issues) 留言或联系 `jiahaowang@smail.nju.edu.cn`。）*

<p align="center">
  <img src="assets/wechat-group.jpg" width="240" alt="OmniALE 微信交流群二维码">
</p>

---

<div align="center">
  <p><strong>OmniALE</strong> · 由 <a href="https://github.com/NJU-LINK"><strong>南京大学 NJU-LINK 实验室</strong></a> 与 <a href="https://qwenlm.github.io/"><strong>阿里巴巴 Qwen 团队</strong></a> 联合开源</p>
</div>
