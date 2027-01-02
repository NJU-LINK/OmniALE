<div align="center">

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/omniale-wordmark-dark.png">
    <img src="assets/omniale-wordmark.png" width="350" alt="OmniALE">
  </picture>
</p>

<h3>Omni Agents' Last Exam</h3>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/collab-lockup-dark.png">
    <img src="assets/collab-lockup.png" width="220" alt="NJU-LINK × Qwen">
  </picture>
</p>

<p align="center">
  <a href="https://nju-link.github.io/OmniALE/"><img src="https://img.shields.io/badge/Website-Project%20Page-2563eb?style=flat-square&logo=googlechrome&logoColor=white" alt="Project Page"></a>
  <a href="https://nju-link.github.io/OmniALE/#results"><img src="https://img.shields.io/badge/Leaderboard-17%20Configs-1d4ed8?style=flat-square" alt="Leaderboard"></a>
  <a href="https://arxiv.org/abs/2612.48994"><img src="https://img.shields.io/badge/arXiv-2612.48994-b31b1b?style=flat-square&logo=arxiv&logoColor=white" alt="arXiv 2612.48994"></a>
  <a href="https://huggingface.co/datasets/NJU-LINK/OmniALE"><img src="https://img.shields.io/badge/Hugging%20Face-OmniALE-ffd21e?style=flat-square&logo=huggingface&logoColor=black" alt="Hugging Face Dataset"></a>
  <a href="docs/TASKS.md"><img src="https://img.shields.io/badge/Tasks-88%20·%208%20Domains-7c3aed?style=flat-square" alt="88 Tasks across 8 Domains"></a>
</p>

<p align="center">
  <strong>English</strong> | <a href="README_zh.md">简体中文</a> &nbsp;·&nbsp;
  <a href="#main-results">Leaderboard</a> &nbsp;·&nbsp;
  <a href="#benchmark-overview">Overview</a> &nbsp;·&nbsp;
  <a href="#quick-start">Quick Start</a> &nbsp;·&nbsp;
  <a href="#task-suite">Task Suite (88)</a> &nbsp;·&nbsp;
  <a href="#released-trajectories">Trajectories</a> &nbsp;·&nbsp;
  <a href="#data-provenance-and-license-notice">License</a> &nbsp;·&nbsp;
  <a href="#citation">Citation</a>
</p>

<br/>

<a href="https://nju-link.github.io/OmniALE/"><img src="assets/fig1_teaser.png" width="100%" alt="OmniALE tasks across eight professional domains"></a>

<p><em><strong>Figure 1: OmniALE spans 88 long-horizon professional audio-visual workflows across 8 domains.</strong> For example, to recreate a 44.5 s emergency evacuation drill in Blender, the agent must locate the matching audio segment (red) inside a 210 s field recording, align both 16 s frames to 103.482 s, and deliver a reproducible build script, editable <code>.blend</code> scene, synchronized video, and timing report.</em></p>

</div>

---

**Omni Agents' Last Exam (OmniALE v1.0)** benchmarks whether autonomous multimodal agents can independently complete real-world professional audio-visual workflows — from raw sight and sound to **verifiable, production-ready deliverables**. Unlike audio-visual QA benchmarks that stop at text answers or software benchmarks without joint audio-visual necessity, every OmniALE task enforces workflow-level reliance on **both sound and vision**, interdependent long-horizon decisions, and isolated three-layer host-side grading.

All agents execute inside a unified **5-hour Ubuntu GPU container** (`omniale:v1.0`) equipped with professional media software (`FFmpeg`, `Blender`, `REAPER`, `Shotcut`, `MuseScore`, `FluidSynth`, `Chromium/Playwright`, plus an on-demand virtual desktop on 23 tasks) and **24 locally deployed specialist models**. Across **3 rounds × 88 tasks** covering **17 frontier model–harness configurations**, top-ranked **Claude Opus 5.6** averages only **62.34 / 100** — leaving more than **37 points of headroom** below saturation.

| Tasks | Domains / Workflows | Staged Media | Interfaces | Editable Projects | Local Specialists | Evaluation Scale |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **88** | **8** / **33** | **379** videos · **995** audio<br/>*(2,140 files · 61.1 h)* | **65** CLI<br/>**23** GUI | **22** native projects<br/>*(**13** multi-app)* | **24** models<br/>*(5h GPU limit)* | **17** configs × **3** rounds |

---

## Main Results

We evaluate **16 frontier models** across **17 model–harness configurations** over **3 independent rounds** on all **88 tasks** (`GPT-6.2 Sol` is evaluated under both `Codex` and `OpenCode` as a controlled harness reference). Model-judged criteria use **Gemini Helium** (`gemini-helium`, `HIGH`); **33 tasks (37.5%)** are graded 100% programmatically without any judge, and **50 tasks** award ≥80% of points deterministically.

| Rank | Model | Harness | Mod. | Effort | Mean Score | R1 / R2 / R3 | Tokens / Run | Tools / Run |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| 🥇 **1** | **Claude Opus 5.6** | Claude Code | `Vis` | `max` | **62.34** | 62.21 / 62.50 / 62.32 | 37.12M | 588.7 |
| 🥈 **2** | **GPT-6.3 Astra** | Codex | `Omni` | `max` | **59.30** | 57.23 / 60.31 / 60.36 | 23.98M | 253.8 |
| 🥉 **3** | **GPT-6.2 Astra** | Codex | `Vis` | `max` | **55.30** | 55.27 / 55.99 / 54.64 | 19.20M | 139.5 |
| 4 | Claude Fable 5.2 | Claude Code | `Vis` | `max` | **51.94** | 51.30 / 51.58 / 52.92 | 31.45M | 266.4 |
| 5 | GPT-6.2 Sol | Codex | `Vis` | `max` | **46.14** | 45.68 / 46.89 / 45.85 | 17.39M | **94.0** |
| 6 | GPT-6.2 Sol *(control)* | OpenCode | `Vis` | `max` | **45.55** | 45.33 / 44.79 / 46.53 | 20.86M | 739.1 |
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

> **Notes:** **Mod.** indicates native input modality (`Omni`: omni-modal, `Vid`: video-language, `Vis`: vision-language). **Effort** uses each model's highest official reasoning setting (`*` binary thinking toggle for MiMo-V2.6-Pro). **Tokens / Run** and **Tools / Run** report per-run mean total tokens (including delegated subagents) and deduplicated tool calls across 264 trajectories per configuration.

<p align="center">
  <img src="assets/fig_domains_tokens.png" width="100%" alt="OmniALE domain performance and token efficiency">
</p>
<p align="center"><em><strong>Figure 2:</strong> (a) Three-round mean scores across all 8 professional domains for six representative configurations; (b) Mean tokens per run versus mean score across all 17 configurations, tracing the token–accuracy Pareto frontier.</em></p>

<details>
<summary><strong>Expand Full 17 × 8 Domain Breakdown Matrix</strong> (Three-Round Mean Scores per Domain)</summary>

| # | Model | Harness | Overall | Audio | Local. | Music | 3D/VFX | Film | Educ. | Forens. | Web/Ops |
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
| — | **All-17 Mean** | — | **37.68** | **31.81** | **40.87** | **40.68** | **42.06** | **43.78** | **34.05** | **31.60** | **43.06** |
| — | **Top-9 − Rest Gap** | — | **+25.01** | +23.38 | +26.60 | +25.48 | +31.95 | +21.64 | +29.25 | +29.11 | +12.84 |

</details>

---

## Benchmark Overview

### Composition, Media Span & Deliverables

<p align="center">
  <img src="assets/fig_benchmark_stats.png" width="100%" alt="OmniALE benchmark composition, media span, and deliverables">
</p>
<p align="center"><em><strong>Figure 3:</strong> Benchmark composition across 8 professional domains and 33 workflows, output types, input file distributions, media durations (16 s to 17+ h, 61.1 h total), task characteristics, and required deliverable types.</em></p>

| Professional Domain | Tasks | Desktop Enabled | All-17 Mean | Representative Workflows & Deliverables |
| :--- | :---: | :---: | :---: | :--- |
| **Audio Post & Sound Eng.** | **22** | 10 | 31.81 | Layered Foley (`.rpp`/`.mlt`), drum repair, spatial soundscape workbench, multi-track ADR dialogue, stem separation |
| **Localization & Accessibility** | **16** | 0 | 40.87 | Dialect & SDH subtitling, bilingual Mandarin dubbing, sign-language dubbing, audio description, privacy redaction |
| **Music Production & Perf.** | **11** | 2 | 40.68 | Measure-level piano critique, vocal-to-MV arrangement, chamber concert QC, score study sites, locked-picture scoring |
| **3D Animation & VFX** | **8** | 6 | 42.06 | Multi-shot 3D previs synced to location audio (`.blend`), 3D dialogue & rigging animation, Rubik's Cube AV sync |
| **Film & Visual Post-Prod.** | **8** | 0 | 43.78 | Script-to-footage commentary editing, green-screen chroma keying, low-light/animated restoration, brand ident animation |
| **Education & Training** | **8** | 2 | 34.05 | Piano transcription & 3D fingering, wild bird field guide, cooking error review, badminton & esports dashboards |
| **Archive & Forensics** | **8** | 0 | 31.60 | Async 3-camera acoustic forensics, wildlife camera-trap audits, video-wall tracing, long-film captioning, bughouse chess |
| **Enterprise & Web Ops** | **7** | 3 | 43.06 | Dual-camera assembly ledgers, illustrated craft & assembly manuals, meeting decision briefs, screencast web editing |
| **Total** | **88** | **23** | **37.68** | **2,140 staged inputs · 76.1% multi-deliverable · 5h GPU budget** |

<details>
<summary><strong>Comparison with Existing Multimodal & Agent Benchmarks</strong></summary>

| Benchmark | Category | Size | Video Files | Audio Files | AV Domains | Multi-App Projects | Deliverables |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| OmniVideoBench | Omni-Modal QA | 1,000 | 628 | 0 | 0 | 0 | Text |
| OmniGAIA | Agentic QA | 360 | 246 | 216 | 0 | 0 | Text |
| LongShOTBench | Long-Video QA | 3,401 | 274 | 0 | 0 | 0 | Text |
| Terminal-Bench 4.1 | Native Agent | 66 | 0 | 1 | 0 | 0 | Projects, Code, Web, JSON, Text |
| OSWorld 2.1 | Native Agent | 108 | 27 | 15 | 2 | 3 | Video, Audio, Projects, Subtitles, Code, Web, Text |
| Agents' Last Exam (v1.1) | Native Agent | 122 | 5 | 2 | 1 | 1 | Video, Audio, Projects, Code, JSON, Text |
| AgenticVBench | Media Production | 100 | 649 | 5 | 2 | 0 | Video, Audio, JSON |
| FrontierCutBench | Media Production | 225 | 625 | 45 | 2 | 0 | Video, Projects, Code |
| MMTB | Media Production | 105 | 207 | 198 | 7 | 0 | Video, Audio, Subtitles, Code, JSON, Text |
| **OmniALE (Ours)** | **Audio-Visual Agent** | **88** | **379** | **995** | **8** | **13** | **Video, Audio, Projects, Subtitles, Code, Web, JSON, Text** |

</details>

### Unified GPU Runtime & Three-Layer Host Verification

<p align="center">
  <img src="assets/fig_architecture.png" width="100%" alt="OmniALE isolated GPU container and three-layer host-side verification">
</p>
<p align="center"><em><strong>Figure 4:</strong> (a) Isolated 5-hour GPU execution container with read-only task inputs, 24 local specialist models, professional media software, and optional virtual desktop (23 tasks); (b) Three-layer host-side verification combining hard integrity/project-replay gates (Layer 0), deterministic domain metrics (Layer 1), and Gemini Helium HIGH multimodal judging (Layer 2).</em></p>

- **Layer 0 — Submission Integrity & Project Replay Gates:** Validates required deliverables, paths, schemas, codecs, and cross-artifact consistency. Editable projects (`.rpp`, `.mlt`, `.blend`, `.mscz`) are relocated to a clean host workspace and independently re-rendered to verify exact reproduction; gate failures score `0`.
- **Layer 1 — Deterministic Domain Metrics:** Evaluates signal-level audio-visual sync, note onset/pitch accuracy, acoustic loudness, 3D kinematic alignment, DOM/Playwright UI assertions, and held-out program execution.
- **Layer 2 — Perceptual & Editorial Assessment:** For subjective audiovisual, visual readability, and editorial criteria, invokes **Gemini Helium (`gemini-helium`, `HIGH`)** against frozen task checklists.

---

## Quick Start

> **Requirements:** Linux x86-64, Python 3.12, Docker with NVIDIA GPU runtime (for container execution), GNU `tar`, and the [Hugging Face CLI](https://huggingface.co/docs/huggingface_hub/guides/cli). Full details live in [`docs/PUBLIC_ASSETS.md`](docs/PUBLIC_ASSETS.md), [`environment/README.md`](environment/README.md), and [`evaluation/README.md`](evaluation/README.md).

### 1. Clone & Verify Release Integrity (Offline, Zero Downloads)

```bash
git clone https://github.com/NJU-LINK/OmniALE.git
cd OmniALE
python host/verify_gt_release.py
```

This checks the checkout manifest and input bindings without requiring API keys or large archives.

### 2. Download Compliant Bundles from Hugging Face (Gated Access)

1. Request automatic academic access on **[`NJU-LINK/OmniALE`](https://huggingface.co/datasets/NJU-LINK/OmniALE)** and sign in (`hf auth login`).
2. **Fast deterministic smoke test (~433 MiB only):** install host-only references and run `host/smoke.py` (submits a deliberately empty prediction to the real guitar scorer; `score_complete` with score `0` confirms the scoring pipeline works):

```bash
export ARCHIVES="$HOME/omniale/archives" ASSETS="$HOME/omniale/cache" HOST="$HOME/omniale/host"
hf download NJU-LINK/OmniALE --repo-type dataset --revision main \
  --local-dir "$ARCHIVES" --include omniale-ground-truth.tar
python host/install_assets.py --archives "$ARCHIVES" --cache "$ASSETS" \
  --task guitar_masked_note_recovery --references-only
python host/smoke.py
```

3. **Full compliant archive download (~39 GiB total across 5 tarballs)** and SHA-256 verification (exact byte sizes and digests are recorded in [`assets.json`](assets.json) and `SHA256SUMS.txt`):

```bash
hf download NJU-LINK/OmniALE --repo-type dataset --revision main --local-dir "$ARCHIVES"
cmp assets.json "$ARCHIVES/assets.json"
cmp tasks.json "$ARCHIVES/tasks.json"
(cd "$ARCHIVES" && sha256sum -c SHA256SUMS.txt)
```

### 3. Install Models, Build the GPU Container & Acquire External Media

OmniALE does **not** redistribute proprietary binaries, restricted models, or non-redistributable commercial/academic media inside Hugging Face archives. Instead, all separately licensed components are fetched directly from their official upstream publishers with pinned SHA-256 checks:

```bash
# (a) Unpack the 20 bundled permissive agent specialist models (~13.73 GiB)
#     and 4 bundled permissive evaluation model families (~2.34 GiB)
mkdir -p "$HOST" "$HOST/eval" "$HOST/vendor"
tar --no-same-owner --no-same-permissions -xf "$ARCHIVES/omniale-models.tar" -C "$HOST"
tar --no-same-owner --no-same-permissions -xf "$ARCHIVES/omniale-eval-models.tar" -C "$HOST/eval"

# (b) Fetch the 6 separately licensed models/browser binaries directly from official upstreams
#     (Meta DINOv3, Google Chrome 140, YOLOv8n, SyncNet/S3FD, SenseVoiceSmall, Kokoro INT8)
python host/fetch_restricted_models.py --accept-licenses \
  --eval-dir "$HOST/eval" --models-dir "$HOST/models" --vendor-dir "$HOST/vendor"
python host/verify_models.py --models "$HOST/models" --eval-root "$HOST/eval"

# (c) Fetch official build-time vendors (Blender 5.2.2, Shotcut 24.08.29, REAPER 7.86,
#     Surge XT 1.3.4, CosyVoice, FFmpeg 7.1.1) and build omniale:v1.0 locally (no prebuilt .tar.zst on HF)
bash environment/fetch_docker_vendors.sh --vendor-dir environment/vendor
bash environment/build.sh unified
docker image inspect omniale:v1.0 --format '{{.Id}}'
```

- **Reproducibility Scope & External Media:** Complete task inputs for **57 tasks** (**6** bundled directly in Git + **51** via GitHub and Hugging Face) are available out of the box. The remaining **31 tasks** draw on non-redistributable commercial media or restricted academic datasets excluded from `omniale-public-inputs.tar` (with restricted evaluation references also excluded for 5 of those external-media tasks); consult **[`docs/EXTERNAL_MEDIA_GUIDE.md`](docs/EXTERNAL_MEDIA_GUIDE.md)** and **[`docs/external_sources_registry.json`](docs/external_sources_registry.json)** for official upstream URLs, preparation notes, and SHA-256 digests.

### 4. Stage, Run & Score a Task (Host-Isolated)

Using [`evacuation_previs_sync`](tasks/evacuation_previs_sync/instruction.md) (Figure 1 centerpiece — open-licensed inputs bundled in `omniale-public-inputs.tar`):

```bash
export id=evacuation_previs_sync
export RUN="$(mktemp -d)"

# Install task inputs & host references (keep the host checkout isolated from the agent!)
python host/install_assets.py --archives "$ARCHIVES" --cache "$ASSETS" --task "$id" --evaluator
python host/stage_task_materials.py "tasks/$id" --cache "$ASSETS/materials/$id" --out "$RUN/materials"

# Launch the agent inside omniale:v1.0 (see environment/README.md for Codex / Claude Code / Antigravity / OpenCode flags)
mkdir -p "$RUN/work" "$RUN/output" "$RUN/home"
# Ensure writable bind mounts for the non-root container user omniale (UID 10001); or use chown/setfacl 10001:10001
chmod 0777 "$RUN/work" "$RUN/output" "$RUN/home"
python environment/run_task.py \
  --task "$id" --instruction "tasks/$id/instruction.md" --materials "$RUN/materials" \
  --environment environment/ENVIRONMENT.md --models "$HOST/models" \
  --work "$RUN/work" --output "$RUN/output" --run-log "$RUN/meta.json" \
  --harness codex --harness-bin "$HARNESS_BIN" --model "$MODEL" --effort "$EFFORT" \
  --env-file "$AGENT_ENV" --agent-home "$RUN/home" \
  --chrome-dir "$HOST/vendor/chrome-linux64" --execute

# Provision host-side evaluation environments once on the scoring host
# (requires Blender and FFmpeg on the host; supply Gemini Helium judge credentials via a separate host config)
export EVAL_VENV_ROOT="$HOME/omniale/eval-envs"
bash evaluation/setup_eval_envs.sh
source "$EVAL_VENV_ROOT/venv-core/bin/activate"

# Score on a separate host (run --help on any task evaluator to inspect its CLI; see evaluation/README.md)
python "tasks/$id/tests/evaluator.py" \
  --task-dir "$RUN/materials" \
  --solution "$RUN/output/solution.py" \
  --sync-report "$RUN/output/sync_report.json" \
  --out "$RUN/eval"
python host/collect_result.py "$RUN/eval" --out "$RUN/archive"
```

---

## Task Suite

Browse all **88 tasks** by professional domain below (with direct links to each `instruction.md`, interface mode, toolchain, required deliverables, and three-round Mean / Max scores across all 17 configurations). See also [`docs/TASKS.md`](docs/TASKS.md) ([中文](docs/TASKS_zh.md)) and [`tasks.json`](tasks.json).

<details>
<summary><strong>Audio Post & Sound Eng.</strong> (22 tasks · 10 GUI / 12 CLI · 3-Rd Mean: 31.81)</summary>

| Task ID | Title | Interface | Key Software | Deliverables | Mean / Max |
| :--- | :--- | :---: | :--- | :--- | :---: |
| [`action_scene_foley`](tasks/action_scene_foley/instruction.md) | Action Short Film Layered Mechanical Foley Sound Design | `GUI` | REAPER, Shotcut | `.rpp, .mlt, .mp4, 5 stems, JSON` | 34.7 / 66.0 |
| [`adr_take_selection`](tasks/adr_take_selection/instruction.md) | Multi-Take Dialogue Line Selection and Performance Matching | `GUI` | REAPER, Shotcut | `.rpp, .mlt, .mp4, role WAVs, JSON` | 51.3 / 75.3 |
| [`concert_four_stem_separation`](tasks/concert_four_stem_separation/instruction.md) | Live Concert Four-Stem Audiovisual Source Separation | `CLI` | FFmpeg/Py | `4 stem .mp4 (V/AG/EG/Cym)` | 9.1 / 18.9 |
| [`concert_lead_vocal_extraction`](tasks/concert_lead_vocal_extraction/instruction.md) | Live Concert Lead Vocal Audiovisual Source Extraction | `CLI` | FFmpeg/Py | `lead_vocal.mp4` | 22.1 / 26.1 |
| [`drum_performance_audio_repair`](tasks/drum_performance_audio_repair/instruction.md) | Drum Performance Mismatch Localization and Multitrack Audio Repair | `GUI` | REAPER | `.rpp, repaired .mp4/.wav, JSON` | 35.2 / 95.0 |
| [`film_dialogue_reconstruction`](tasks/film_dialogue_reconstruction/instruction.md) | Cross-Cut Film Dialogue Reconstruction and Role Track Assembly | `GUI` | REAPER, Shotcut | `.rpp, .mlt, .mp4, mix.wav, JSON` | 51.3 / 79.1 |
| [`forgive_reaper_mix_reconstruction`](tasks/forgive_reaper_mix_reconstruction/instruction.md) | Sixteen-Track REAPER Mix Reconstruction and Stem Parameter Recovery | `CLI` | REAPER | `.rpp, mix.wav, 16 stems, JSON` | 35.0 / 87.0 |
| [`guitar_masked_note_recovery`](tasks/guitar_masked_note_recovery/instruction.md) | Classical Guitar Masked Interval Audiovisual Note Recovery | `CLI` | FFmpeg/Py | `reconstructed_notes.json` | 28.8 / 93.8 |
| [`kitchen_utensil_sound_detection`](tasks/kitchen_utensil_sound_detection/instruction.md) | Marked Kitchen Utensil Impact and Friction Sound Detection | `CLI` | FFmpeg/Py | `detect.py, JSON/JSONL, clips` | 6.1 / 14.3 |
| [`multichannel_acoustic_evidence`](tasks/multichannel_acoustic_evidence/instruction.md) | Four-Channel Spatial Incident Evidence Localization and Review | `CLI` | Web | `report.html, findings/evidence JSON` | 28.8 / 51.7 |
| [`multichannel_speaker_isolation`](tasks/multichannel_speaker_isolation/instruction.md) | Six-Channel Array On-Screen Target Speaker Voice Isolation | `GUI` | REAPER | `.rpp, target/residual WAVs, .mp4, MD` | 21.3 / 39.1 |
| [`nature_scene_foley`](tasks/nature_scene_foley/instruction.md) | Animated Short Film Layered Natural Environment Foley Design | `GUI` | REAPER, Shotcut | `.rpp, .mlt, .mp4, 5 stems, JSON` | 31.3 / 65.5 |
| [`object_sound_event_detection`](tasks/object_sound_event_detection/instruction.md) | Designated Visual Object Transient Sound Event Trigger Detection | `CLI` | FFmpeg/Py | `detect.py, JSON/JSONL, MD` | 2.1 / 8.3 |
| [`panoramic_soundscape_workbench`](tasks/panoramic_soundscape_workbench/instruction.md) | Panoramic Spatial Soundscape Browser Workbench and Event Tracking | `GUI` | Web | `index.html, events/rev. JSON, MD` | 54.3 / 80.3 |
| [`quintet_score_reconstruction`](tasks/quintet_score_reconstruction/instruction.md) | Visually Grounded Five-Part Ensemble Rehearsal Score Reconstruction | `CLI` | MuseScore, PDF/Docs | `notes.csv, 5 MusicXML, 5 PDFs` | 49.8 / 91.2 |
| [`shines_mix_and_score_matching`](tasks/shines_mix_and_score_matching/instruction.md) | Forty-Two-Track DAW Mix Reconstruction and Score Matching Audit | `CLI` | REAPER | `.rpp, mix.wav, 42 stems, JSON` | 34.1 / 69.0 |
| [`spatial_audio_annotation_player`](tasks/spatial_audio_annotation_player/instruction.md) | First-Order Ambisonic 360 Video Interactive Spatial Audio Player | `GUI` | Web | `index.html, events/rev. JSON, MD` | 40.2 / 79.2 |
| [`spatial_audio_forensics`](tasks/spatial_audio_forensics/instruction.md) | Four-Channel Spatial Audio Anomaly Investigation and Forensic Report | `CLI` | Web | `report.html, findings/evidence JSON` | 42.8 / 88.9 |
| [`string_trio_part_remixing`](tasks/string_trio_part_remixing/instruction.md) | String Trio Audiovisual Part Separation and Track Remixing | `CLI` | FFmpeg/Py | `3 remixed .mp4 videos` | 22.1 / 78.2 |
| [`target_speaker_extraction`](tasks/target_speaker_extraction/instruction.md) | Visually Designated Target Speaker Extraction Under Heavy Overlap | `GUI` | REAPER | `.rpp, target/residual WAVs, .mp4, MD` | 21.5 / 40.8 |
| [`valkaama_dialogue_assembly`](tasks/valkaama_dialogue_assembly/instruction.md) | Five-Character Dialogue Assembly for Locked Film Sequence | `GUI` | REAPER, Shotcut | `.rpp, .mlt, .mp4, role WAVs, JSON` | 69.0 / 97.2 |
| [`woodwind_trio_part_remixing`](tasks/woodwind_trio_part_remixing/instruction.md) | Woodwind Trio Audiovisual Part Separation and Mix Rebalancing | `CLI` | FFmpeg/Py | `3 remixed .mp4 videos` | 14.2 / 58.0 |

</details>

<details>
<summary><strong>Localization & Accessibility</strong> (16 tasks · 0 GUI / 16 CLI · 3-Rd Mean: 40.87)</summary>

| Task ID | Title | Interface | Key Software | Deliverables | Mean / Max |
| :--- | :--- | :---: | :--- | :--- | :---: |
| [`animation_audio_description`](tasks/animation_audio_description/instruction.md) | Animated Short Film Accessible Chinese Audio Description Production | `CLI` | Web | `.mp4, 4 WAVs, .vtt, HTML, JSON` | 64.0 / 100.0 |
| [`bilingual_sdh_film_subtitling`](tasks/bilingual_sdh_film_subtitling/instruction.md) | Bilingual SDH Accessibility Subtitling for Two Short-Film Reels | `CLI` | FFmpeg/Py | `2 SDH .srt, manifest.json` | 35.0 / 62.2 |
| [`card_trick_audio_description`](tasks/card_trick_audio_description/instruction.md) | Magic Card Trick Accessible Chinese Audio Description Production | `CLI` | Web | `.mp4, 4 WAVs, .vtt, HTML, JSON` | 62.3 / 98.3 |
| [`community_sign_language_dubbing`](tasks/community_sign_language_dubbing/instruction.md) | Community and Cultural Chinese Sign Language Mandarin Dubbing | `CLI` | FFmpeg/Py | `dubbed.mkv, reply.wav, JSON` | 19.0 / 42.5 |
| [`dialect_story_subtitling`](tasks/dialect_story_subtitling/instruction.md) | Multi-Dialect Spoken Story Mandarin Subtitling and Sync Repair | `CLI` | FFmpeg/Py | `repaired .mkv, .ass, 2 JSONs` | 31.5 / 72.7 |
| [`dual_mix_mandarin_dubbing`](tasks/dual_mix_mandarin_dubbing/instruction.md) | English Film Mandarin Voice-Preserving Dubbing and Dual Mixes | `CLI` | FFmpeg/Py | `dub .mp4, 3 WAVs, .srt/.ass` | 59.8 / 80.9 |
| [`egocentric_meeting_subtitles`](tasks/egocentric_meeting_subtitles/instruction.md) | Egocentric Meeting Off-Screen Speaker Attribution and Subtitle Alignment | `CLI` | FFmpeg/Py | `preview.mp4, .ass/.srt, 2 JSONs` | 54.8 / 82.5 |
| [`mandarin_dub_lip_sync_review`](tasks/mandarin_dub_lip_sync_review/instruction.md) | Mandarin Lip-Motion Comparison and Dubbing Mismatch Quality Audit | `CLI` | FFmpeg/Py | `answers.json, report.md` | 40.8 / 75.8 |
| [`narrative_sdh_sound_captioning`](tasks/narrative_sdh_sound_captioning/instruction.md) | Narrative Short-Film SDH Dialogue and Sound Event Captioning | `CLI` | FFmpeg/Py | `2 SDH .srt, manifest.json` | 11.2 / 34.9 |
| [`newsroom_footage_privacy_redaction`](tasks/newsroom_footage_privacy_redaction/instruction.md) | Live-Action Newsroom Footage Privacy Redaction and Audit | `CLI` | FFmpeg/Py | `redact.py, redacted .mp4, JSON` | 16.2 / 63.2 |
| [`overlapping_meeting_subtitles`](tasks/overlapping_meeting_subtitles/instruction.md) | Multi-Speaker Overlapping Meeting Attribution and Timed Subtitling | `CLI` | FFmpeg/Py | `preview.mp4, .ass/.srt, 2 JSONs` | 52.5 / 86.2 |
| [`regional_folktale_localization`](tasks/regional_folktale_localization/instruction.md) | Regional Dialect Folktale Subtitling and Audiovisual Timing Repair | `CLI` | FFmpeg/Py | `repaired .mkv, .ass, 2 JSONs` | 21.5 / 53.5 |
| [`school_and_service_sign_dubbing`](tasks/school_and_service_sign_dubbing/instruction.md) | Campus and Daily Service Sign Language Mandarin Dubbing | `CLI` | FFmpeg/Py | `dubbed.mkv, reply.wav, JSON` | 20.8 / 68.3 |
| [`selective_av_privacy_redaction`](tasks/selective_av_privacy_redaction/instruction.md) | Consent-Driven Selective Audio-Visual Field Privacy Redaction Pipeline | `CLI` | FFmpeg/Py | `redact.py, redacted .mp4, JSON` | 45.5 / 87.3 |
| [`swedish_film_localization`](tasks/swedish_film_localization/instruction.md) | Swedish Film Mandarin Dubbing and Source Subtitle Production | `CLI` | FFmpeg/Py | `dub .mp4, 3 WAVs, .srt/.ass` | 51.5 / 66.7 |
| [`visual_speech_dub_verification`](tasks/visual_speech_dub_verification/instruction.md) | Visual Speech Verification Against Synthesized Mandarin Candidate Dubbing | `CLI` | FFmpeg/Py | `answers.json, report.md` | 65.4 / 100.0 |

</details>

<details>
<summary><strong>Music Production & Perf.</strong> (11 tasks · 2 GUI / 9 CLI · 3-Rd Mean: 40.68)</summary>

| Task ID | Title | Interface | Key Software | Deliverables | Mean / Max |
| :--- | :--- | :---: | :--- | :--- | :---: |
| [`code_driven_vocal_music_video`](tasks/code_driven_vocal_music_video/instruction.md) | Code-Driven Multi-Instrument Accompaniment and Narrative Music Video | `CLI` | FluidSynth | `mv.mp4, accomp./mix WAV, JSON` | 50.0 / 65.5 |
| [`lazy_song_music_video_qc`](tasks/lazy_song_music_video_qc/instruction.md) | Lazy Song Music Video Continuity and Sync Audit | `CLI` | FFmpeg/Py | `review.json, report.md` | 33.8 / 78.5 |
| [`listening_and_score_study_guide`](tasks/listening_and_score_study_guide/instruction.md) | Multi-Movement Classical Score and Listening Study Website | `CLI` | Web | `site/index.html, 2 JSONs, MD` | 51.2 / 80.0 |
| [`locked_picture_music_editing`](tasks/locked_picture_music_editing/instruction.md) | Locked-Picture Action Comedy Multitrack Music Re-Editing and Sync | `GUI` | REAPER | `.rpp, film.mp4, mix.wav, JSON` | 33.0 / 59.5 |
| [`mixed_ensemble_concert_qc`](tasks/mixed_ensemble_concert_qc/instruction.md) | Quartet and Quintet Chamber Concert Audiovisual Quality Review | `CLI` | FFmpeg/Py | `players.json, forensics.json` | 18.1 / 94.1 |
| [`piano_performance_feedback`](tasks/piano_performance_feedback/instruction.md) | Measure-by-Measure Piano Practice Recording Critique Against Sheet Music | `CLI` | FFmpeg/Py | `feedback/followup JSON, WAVs, MD` | 59.5 / 94.8 |
| [`piano_score_study_site`](tasks/piano_score_study_site/instruction.md) | Interactive Piano Sheet Music and Performance Study Site | `CLI` | Web | `index.html, 2 JSONs, MD` | 58.4 / 84.5 |
| [`singing_voice_reconstruction`](tasks/singing_voice_reconstruction/instruction.md) | Singing Voice Timbre Reconstruction Accompaniment Mixing and Alignment | `GUI` | REAPER, Shotcut | `.rpp, .mlt, Final.mp4, WAVs, JSON` | 38.2 / 54.0 |
| [`string_quartet_performance_qc`](tasks/string_quartet_performance_qc/instruction.md) | String Quartet Concert Score and Audiovisual Quality Control | `CLI` | FFmpeg/Py | `players.json, forensics.json` | 28.3 / 96.4 |
| [`uptown_funk_music_video_qc`](tasks/uptown_funk_music_video_qc/instruction.md) | Uptown Funk Music Video Fault and Alignment Audit | `CLI` | FFmpeg/Py | `review.json, report.md` | 21.3 / 54.5 |
| [`vocal_arrangement_and_music_video`](tasks/vocal_arrangement_and_music_video/instruction.md) | Programmatic Instrumental Arrangement and Narrative Music Video Synthesis | `CLI` | FluidSynth | `mv.mp4, accomp./mix WAV, JSON` | 55.6 / 71.4 |

</details>

<details>
<summary><strong>3D Animation & VFX</strong> (8 tasks · 6 GUI / 2 CLI · 3-Rd Mean: 42.06)</summary>

| Task ID | Title | Interface | Key Software | Deliverables | Mean / Max |
| :--- | :--- | :---: | :--- | :--- | :---: |
| [`character_rigging_and_animation`](tasks/character_rigging_and_animation/instruction.md) | Dual-Character 3D Rigging Animation and Original Audio Sync | `GUI` | Blender | `scene.blend, film.mp4, notes.md` | 50.5 / 90.5 |
| [`ensemble_dialogue_animation`](tasks/ensemble_dialogue_animation/instruction.md) | Five-Character 3D Dialogue Performance Reconstruction and Audio Sync | `GUI` | Blender, Shotcut | `scene.blend, .mlt, .mp4, .srt, MD` | 23.2 / 88.0 |
| [`evacuation_previs_sync`](tasks/evacuation_previs_sync/instruction.md) | Emergency Evacuation 3D Previsualization and Location Audio Synchronization | `CLI` | Blender | `solution.py, .blend, .mp4, JSON` | 54.8 / 76.6 |
| [`group_banter_reconstruction`](tasks/group_banter_reconstruction/instruction.md) | Four-Character 3D Banter Scene Reconstruction and Dialogue Alignment | `GUI` | Blender, Shotcut | `scene.blend, .mlt, .mp4, .srt, MD` | 23.7 / 96.0 |
| [`heavy_mech_animation_and_foley`](tasks/heavy_mech_animation_and_foley/instruction.md) | Heavy Mech Multiview 3D Reconstruction and Spatial Foley | `GUI` | Blender, REAPER | `scene.blend, .rpp, .mp4, delivery.json` | 43.2 / 82.9 |
| [`multiview_animation_and_foley`](tasks/multiview_animation_and_foley/instruction.md) | Multiview 3D Phoenix Animation Reconstruction and Original Foley | `GUI` | Blender, REAPER | `scene.blend, .rpp, .mp4, delivery.json` | 49.2 / 69.4 |
| [`rubiks_cube_finger_animation`](tasks/rubiks_cube_finger_animation/instruction.md) | Three-by-Three Rubik's Cube 3D Fingertrick Animation and Beat Sync | `GUI` | Blender, Shotcut | `.blend, .mlt, .mp4, .wav, .srt, JSON` | 31.4 / 94.4 |
| [`show_jumping_previs_sync`](tasks/show_jumping_previs_sync/instruction.md) | Equestrian Multi-Shot 3D Previsualization and Location Audio Sync | `CLI` | Blender | `solution.py, .blend, .mp4, JSON` | 57.9 / 75.3 |

</details>

<details>
<summary><strong>Film & Visual Post-Prod.</strong> (8 tasks · 0 GUI / 8 CLI · 3-Rd Mean: 43.78)</summary>

| Task ID | Title | Interface | Key Software | Deliverables | Mean / Max |
| :--- | :--- | :---: | :--- | :--- | :---: |
| [`animated_film_av_restoration`](tasks/animated_film_av_restoration/instruction.md) | Animated Short Film Visual and Soundtrack Joint Restoration | `CLI` | FFmpeg/Py | `2 .mkv, preview.mp4, .wav, JSONs` | 46.3 / 73.0 |
| [`brand_ident_animation`](tasks/brand_ident_animation/instruction.md) | Code-Reconstructed Brand Motion Graphics and Audio Sync | `CLI` | FFmpeg/Py | `2 .mp4, render.py, 3 JSONs` | 33.5 / 59.3 |
| [`chroma_key_and_dialogue_separation`](tasks/chroma_key_and_dialogue_separation/instruction.md) | Dual-Camera Green-Screen Keying and Three-Speaker Dialogue Separation | `CLI` | FFmpeg/Py | `3 .mp4, 3 WAVs, 200 PNGs, JSON` | 53.2 / 74.0 |
| [`low_light_performance_restoration`](tasks/low_light_performance_restoration/instruction.md) | Extreme Low-Light Stage Performance Visual and Music Restoration | `CLI` | FFmpeg/Py | `2 .mkv, preview.mp4, .wav, JSONs` | 50.9 / 87.5 |
| [`mechanical_animation_and_foley`](tasks/mechanical_animation_and_foley/instruction.md) | Programmatic 3D Mechanical Linkage Animation and Synchronized Foley | `CLI` | Remotion | `Remotion TSX, render.py, WAVs, JSON` | 20.0 / 66.7 |
| [`race_scene_av_editing`](tasks/race_scene_av_editing/instruction.md) | Race Scene Dialogue Picture and Sound Effects Editing | `CLI` | FFmpeg/Py | `final.mp4, render.sh, code/MD` | 59.6 / 99.6 |
| [`scarlet_street_paired_shot_editing`](tasks/scarlet_street_paired_shot_editing/instruction.md) | Nonlinear Paired-Shot Film Retrieval and Chinese Commentary Editing | `CLI` | FFmpeg/Py | `commentary.mp4, .srt, JSON, MD` | 39.6 / 59.8 |
| [`trapped_commentary_editing`](tasks/trapped_commentary_editing/instruction.md) | Script-Guided Shot Retrieval and Chinese Commentary Film Editing | `CLI` | FFmpeg/Py | `commentary.mp4, .srt, JSON, MD` | 47.1 / 61.2 |

</details>

<details>
<summary><strong>Education & Training</strong> (8 tasks · 2 GUI / 6 CLI · 3-Rd Mean: 34.05)</summary>

| Task ID | Title | Interface | Key Software | Deliverables | Mean / Max |
| :--- | :--- | :---: | :--- | :--- | :---: |
| [`badminton_rally_analysis`](tasks/badminton_rally_analysis/instruction.md) | Badminton Doubles Multi-Angle Rally Analysis and Evidence Index | `CLI` | PDF/Docs | `match_report.pdf, audio_events.json` | 38.4 / 82.8 |
| [`bird_identification_field_guide`](tasks/bird_identification_field_guide/instruction.md) | Wild Bird Audiovisual Identification and Field Guide Video | `CLI` | FFmpeg/Py | `guide .mp4, .wav, .srt, JSON` | 57.8 / 100.0 |
| [`chordal_piano_animation`](tasks/chordal_piano_animation/instruction.md) | Polyphonic Chordal Piano Transcription and Two-Hand Keystroke Animation | `GUI` | Blender, MuseScore, FluidSynth, PDF | `.blend, .mscz/.xml/.pdf, .mid, .mp4` | 14.3 / 32.1 |
| [`cooking_error_review_video`](tasks/cooking_error_review_video/instruction.md) | Egocentric Cooking Error Detection and Training Review Video | `CLI` | FFmpeg/Py | `training.mp4, .wav, 2 JSONs` | 42.1 / 71.5 |
| [`doubles_badminton_match_audit`](tasks/doubles_badminton_match_audit/instruction.md) | Badminton Doubles Final Rally Reconstruction and Sound Audit | `CLI` | PDF/Docs | `match_report.pdf, audio_events.json` | 38.4 / 84.4 |
| [`esports_team_replay_dashboard`](tasks/esports_team_replay_dashboard/instruction.md) | Five-Player Synchronized Esports Tactical Replay Analysis Dashboard | `CLI` | Web | `dashboard-base.mp4, 2 JSONs` | 29.7 / 70.0 |
| [`mid_lane_duel_analysis`](tasks/mid_lane_duel_analysis/instruction.md) | Dual-Perspective Mid-Lane Esports Matchup Synchronized Replay Analysis | `CLI` | Web | `dashboard-base.mp4, 2 JSONs` | 40.9 / 68.5 |
| [`piano_transcription_and_fingering`](tasks/piano_transcription_and_fingering/instruction.md) | Piano Performance Audio Transcription and 3D Fingering Animation | `GUI` | Blender, MuseScore, FluidSynth, PDF | `.blend, .mscz/.xml/.pdf, .mid, .mp4` | 16.9 / 56.3 |

</details>

<details>
<summary><strong>Archive & Forensics</strong> (8 tasks · 0 GUI / 8 CLI · 3-Rd Mean: 31.60)</summary>

| Task ID | Title | Interface | Key Software | Deliverables | Mean / Max |
| :--- | :--- | :---: | :--- | :--- | :---: |
| [`bughouse_game_reconstruction`](tasks/bughouse_game_reconstruction/instruction.md) | Four-Player Bughouse Chess Rules Listening and Game Reconstruction | `CLI` | FFmpeg/Py | `game.bpgn` | 37.0 / 94.1 |
| [`camera_trap_event_audit`](tasks/camera_trap_event_audit/instruction.md) | Wildlife Camera-Trap Event Ledger and Multimodal Evidence Retrieval | `CLI` | FFmpeg/Py | `event_audit/manifest/query JSONs` | 38.5 / 74.7 |
| [`film_scene_retrieval_and_captioning`](tasks/film_scene_retrieval_and_captioning/instruction.md) | Long-Film Reference Scene Retrieval and Event-Level Audiovisual Captioning | `CLI` | FFmpeg/Py | `captions.json, report.md` | 52.1 / 71.6 |
| [`joneses_video_wall_tracing`](tasks/joneses_video_wall_tracing/instruction.md) | Four-by-Four Multi-Screen Video Wall Audiovisual Source Tracing | `CLI` | FFmpeg/Py | `submission_video/audio.csv` | 26.3 / 84.3 |
| [`offscreen_multicam_forensics`](tasks/offscreen_multicam_forensics/instruction.md) | Three-Wing Asynchronous Camera Off-Screen Kitchen Acoustic Forensics | `CLI` | FFmpeg/Py | `forensic_reconstruction.json` | 45.1 / 65.0 |
| [`overlord_video_wall_tracing`](tasks/overlord_video_wall_tracing/instruction.md) | Five-by-Five Multi-Screen Video Wall Audiovisual Source Tracing | `CLI` | FFmpeg/Py | `submission_video/audio.csv` | 19.6 / 92.7 |
| [`training_kitchen_acoustic_timeline`](tasks/training_kitchen_acoustic_timeline/instruction.md) | Multi-Station Training Kitchen Off-Screen Activity Timeline Reconstruction | `CLI` | FFmpeg/Py | `forensic_reconstruction.json` | 21.3 / 64.4 |
| [`waterhole_camera_trap_audit`](tasks/waterhole_camera_trap_audit/instruction.md) | Waterhole Wildlife Camera-Trap Audit and Acoustic Retrieval | `CLI` | FFmpeg/Py | `event_audit/manifest/query JSONs` | 12.8 / 39.8 |

</details>

<details>
<summary><strong>Enterprise & Web Ops</strong> (7 tasks · 3 GUI / 4 CLI · 3-Rd Mean: 43.06)</summary>

| Task ID | Title | Interface | Key Software | Deliverables | Mean / Max |
| :--- | :--- | :---: | :--- | :--- | :---: |
| [`assembly_action_log`](tasks/assembly_action_log/instruction.md) | Spoken Handover and Dual-Camera Assembly Action Ledger | `GUI` | Web | `report.html, actions.json` | 34.0 / 54.3 |
| [`cart_assembly_manual`](tasks/cart_assembly_manual/instruction.md) | Industrial Cart Assembly Review and Illustrated Troubleshooting Manual | `GUI` | PDF/Docs | `manual.pdf, manual.docx, JSON` | 39.1 / 67.6 |
| [`crochet_pattern_guide`](tasks/crochet_pattern_guide/instruction.md) | Crochet Stitch Pattern Video Parsing and Continuation Guide | `CLI` | PDF/Docs | `tutorial.pdf, 2 JSONs` | 25.5 / 43.8 |
| [`design_review_brief_editing`](tasks/design_review_brief_editing/instruction.md) | Remote-Control Design Review Multi-Camera Decision Brief Editing | `CLI` | FFmpeg/Py | `final.mp4, .wav, .srt, 4 JSONs` | 32.4 / 57.8 |
| [`meeting_brief_editing`](tasks/meeting_brief_editing/instruction.md) | Multi-Camera Design Meeting Chinese Decision Brief Video Editing | `CLI` | FFmpeg/Py | `final.mp4, .wav, .srt, 4 JSONs` | 58.7 / 71.0 |
| [`paracord_tutorial_illustration`](tasks/paracord_tutorial_illustration/instruction.md) | Paracord Weaving Video Step Extraction and Illustrated Manual | `CLI` | PDF/Docs | `tutorial.pdf, 2 JSONs` | 45.6 / 57.4 |
| [`screencast_guided_web_editing`](tasks/screencast_guided_web_editing/instruction.md) | Narrated Screencast-Guided Interactive Media Web Application Editing | `GUI` | Web | `edited.html (+ local assets)` | 66.2 / 93.1 |

</details>

---

## Released Trajectories

Complete public trajectory archives covering **792 runs** (**791 trajectory excerpts + 1 partial log**, 3 rounds × 88 tasks per configuration) for three flagship frontier systems are hosted on Hugging Face (**[`NJU-LINK/OmniALE/trajectories`](https://huggingface.co/datasets/NJU-LINK/OmniALE/tree/main/trajectories)**) and browsable interactively on the **[Project Page](https://nju-link.github.io/OmniALE/trajectories.html)**:

| Flagship Configuration | Harness | 3-Rd Mean | Round 1 | Round 2 | Round 3 |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **Claude Opus 5.6** | Claude Code (`max`) | **62.34** | [87 excerpts + 1 partial](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/claude-opus-5-6-round-1.zip) | [88 runs](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/claude-opus-5-6-round-2.zip) | [88 runs](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/claude-opus-5-6-round-3.zip) |
| **GPT-6.3 Astra** | Codex (`max`) | **59.30** | [88 runs](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/gpt-6.3-astra-round-1.zip) | [88 runs](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/gpt-6.3-astra-round-2.zip) | [88 runs](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/gpt-6.3-astra-round-3.zip) |
| **Gemini 4 Neon** | Antigravity CLI (`xhigh`) | **40.84** | [88 runs](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/gemini-4-neon-round-1.zip) | [88 runs](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/gemini-4-neon-round-2.zip) | [88 runs](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/gemini-4-neon-round-3.zip) |

Download the unified index at [`trajectories/runs.csv`](https://huggingface.co/datasets/NJU-LINK/OmniALE/resolve/main/trajectories/runs.csv). Public logs are redacted research excerpts (containing no API keys, private reasoning, or intermediate artifacts) and are **not** executable reference submissions.

---

## Repository Structure

```text
OmniALE/
├── LICENSE                         MIT License (code, specifications & docs)
├── THIRD_PARTY_LICENSES.md         Unified upstream source credits & license obligations
├── licenses/                       Verbatim upstream open-source license & credit texts
├── README.md / README_zh.md        Bilingual benchmark overview, results & quick start
├── CONTRIBUTING.md                 Reproducible reporting & contribution guidelines
├── tasks.json                      Machine-readable catalog for all 88 tasks (EN / ZH)
├── assets.json & RELEASE.sha256    Archive inventory and SHA-256 release manifest
├── assets/                         High-resolution logos & paper figures for documentation
├── docs/
│   ├── index.html & assets/        Interactive project website (nju-link.github.io/OmniALE)
│   ├── TASKS.md / TASKS_zh.md      Bilingual task index by professional domain
│   ├── PUBLIC_ASSETS.md            Compliant HF archive installation & verification guide
│   ├── EXTERNAL_MEDIA_GUIDE.md     Upstream links & prep guide for non-bundled external media
│   └── external_sources_registry.json  Machine-readable upstream source & SHA-256 registry
├── environment/
│   ├── Dockerfile & build.sh       Unified Ubuntu GPU container (omniale:v1.0)
│   ├── fetch_docker_vendors.sh     Official SHA-256 fetcher for build-time media vendors
│   ├── run_task.py & harnesses.py  Isolated container launcher & CLI harness adapters
│   ├── ENVIRONMENT.md              Agent runtime specification & tool inventory
│   └── MODEL_CATALOG.md            Specification of the 24 local specialist models
├── host/
│   ├── verify_gt_release.py        Offline checkout & installed-asset integrity verifier
│   ├── install_assets.py           Verified archive member extractor (inputs & references)
│   ├── fetch_restricted_models.py  Official SHA-256 fetcher for separately licensed models
│   ├── verify_models.py            Model inventory SHA-256 verifier
│   ├── stage_task_materials.py     Read-only per-task input staging utility
│   ├── smoke.py                    Deterministic host scoring smoke check
│   └── collect_result.py           Single-run evaluation evidence archiver
├── evaluation/                     Host-side scoring environments, shared metrics & Gemini Helium client
└── tasks/                          88 self-contained task directories (<task_id>/)
    └── <task_id>/
        ├── task.toml               Task manifest (domain, interface, source_license)
        ├── instruction.md          Professional task brief & deliverable contract
        ├── materials.json          Per-file SHA-256 input manifest
        └── tests/evaluator.py      Host-side three-layer verifier entry point
```

---

## Data Provenance and License Notice

- **Code & Benchmark Harness:** Evaluation scripts, task specifications, Dockerfiles, and documentation authored by the OmniALE team are released under the **[MIT License](LICENSE)**.
- **Non-Commercial Academic Research Only:** OmniALE benchmark materials, host references, and evaluation artifacts are provided strictly for **non-commercial academic research and agent evaluation**. Commercial redistribution and model training or fine-tuning on OmniALE tasks or ground truth are prohibited.
- **Media Provenance & Third-Party Licenses:** Every task's `task.toml` records its `source_license`, and **[`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md)** documents complete upstream source attributions and license obligations (with verbatim upstream texts in **[`licenses/`](licenses/)**). Open datasets and Creative Commons works remain governed by their original licenses; publicly available web clips (e.g., YouTube, Bilibili) remain the copyright of their respective creators, with bundled open-access subsets distributed via the gated Hugging Face repository and non-redistributable clips acquired directly from their official upstream publishers (`docs/EXTERNAL_MEDIA_GUIDE.md`). Restricted academic datasets, commercial media, proprietary software binaries, and separately licensed model weights are **never** redistributed directly and are retrieved from official upstream publishers with SHA-256 verification (`docs/EXTERNAL_MEDIA_GUIDE.md`, `host/fetch_restricted_models.py`, `environment/fetch_docker_vendors.sh`).
- **Notice & Takedown:** Rights holders with questions, attribution updates, or removal requests may **[open a GitHub issue](https://github.com/NJU-LINK/OmniALE/issues/new)** or contact `jiahaowang@smail.nju.edu.cn` / `liujiaheng@nju.edu.cn` for prompt review and takedown.

---

## Citation

If you find **OmniALE** useful for your research, please cite our paper ([`arXiv:2612.48994`](https://arxiv.org/abs/2612.48994)):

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

## Community

Welcome to join our WeChat discussion group for benchmark setup questions, evaluation discussions, and updates. *(If the QR code has expired, please open a [GitHub Issue](https://github.com/NJU-LINK/OmniALE/issues) or email `jiahaowang@smail.nju.edu.cn`.)*

<p align="center">
  <img src="assets/wechat-group.jpg" width="240" alt="OmniALE WeChat Discussion Group QR Code">
</p>

---

<div align="center">
  <p><strong>OmniALE</strong> · Jointly developed by <a href="https://github.com/NJU-LINK"><strong>NJU-LINK Lab, Nanjing University</strong></a> &amp; <a href="https://qwenlm.github.io/"><strong>Qwen Team, Alibaba Group</strong></a></p>
</div>
