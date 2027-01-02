# Installing the assets

[Home](../README.md) · [Dataset](https://huggingface.co/datasets/NJU-LINK/OmniALE) · [Inventory](../assets.json) · [External Media Guide](EXTERNAL_MEDIA_GUIDE.md) · [Third-Party Licenses](../THIRD_PARTY_LICENSES.md)

## Select a bundle

| File | GiB | Use |
|---|---:|---|
| `omniale-public-inputs.tar` | 20.95 | Bundled task inputs (complete inputs for 51 HF tasks plus open-licensed companion files where applicable), indexed by task and relative path |
| `omniale-ground-truth.tar` | 0.42 | Scoring labels, original mixes and other host-only references (restricted third-party media excluded) |
| `omniale-evaluator-assets.tar` | 1.72 | Reference data and evaluation-only media; never mount for the agent |
| `omniale-eval-models.tar` | 2.34 | Bundled permissive host scoring models (4 families / 5 checkpoints; fetch DINOv3 via `host/fetch_restricted_models.py`) |
| `omniale-models.tar` | 13.73 | Bundled permissive local specialist agent models (20 models; fetch Chrome 140 + 4 restricted models via `host/fetch_restricted_models.py`) |

An agent run does not need the evaluator archives. Archive checks require complete files. Six tasks have no external inputs; inspect `external_files` in [tasks.json](../tasks.json). Thirty-one tasks rely on non-redistributable upstream media excluded from `omniale-public-inputs.tar`; see [EXTERNAL_MEDIA_GUIDE.md](EXTERNAL_MEDIA_GUIDE.md) and [external_sources_registry.json](external_sources_registry.json) for official source URLs, access requirements, and SHA-256 checksums. The host installer takes an archive directory. If the files are already available locally, skip the download and set `ARCHIVES` to that directory.

## Host-only references

The two reference archives are complementary. The ground-truth archive supplies labels and references for compliant tasks, including the event list for `quintet_score_reconstruction`. The evaluation archive adds supporting media and covers `heavy_mech_animation_and_foley` with a scene, motion anchors and a video. `screencast_guided_web_editing` uses executable browser assertions rather than an answer page. These resources are scoring references, not example solutions.

To run the deterministic smoke test and the verifier regression suite without downloading the agent videos or model weights, run the following in a **separate evaluator checkout**. Use Python 3.12, sign in to Hugging Face and accept the dataset terms first.

```bash
export ARCHIVES="$HOME/omniale/archives" ASSETS="$HOME/omniale/cache"
hf download NJU-LINK/OmniALE --repo-type dataset --revision main --local-dir "$ARCHIVES" \
  --include omniale-ground-truth.tar omniale-evaluator-assets.tar
python host/install_assets.py --archives "$ARCHIVES" --cache "$ASSETS" --references-only
python host/smoke.py
```

For just the guitar smoke test, download `omniale-ground-truth.tar` alone and append `--task guitar_masked_note_recovery` to the installer. Never commit restored files. For full evaluation the `--evaluator` option installs the same references plus the bundled task inputs. A plain install only stages bundled inputs into the cache.

## Download and verify

Run from the repository root on Linux x86-64 with Python 3.12, Docker and GNU tar. Keep the repository, input cache and working directories separate. The following environment variables are shared with the [launcher](../environment/README.md) and [evaluation guide](../evaluation/README.md).

```bash
export ARCHIVES="$HOME/omniale/archives" ASSETS="$HOME/omniale/cache" HOST="$HOME/omniale/host"
hf download NJU-LINK/OmniALE --repo-type dataset --revision main --local-dir "$ARCHIVES"
cmp assets.json "$ARCHIVES/assets.json"
cmp tasks.json "$ARCHIVES/tasks.json"
(cd "$ARCHIVES" && sha256sum -c SHA256SUMS.txt)
```

Only install verified archives from a trusted source. If a digest differs or a file is absent, stop before running a task. To pin a run, record the Git commit and the dataset revision together with the digests.

## Install

Build the Docker image locally from official upstream sources rather than importing a prebuilt container archive. Run `bash environment/fetch_docker_vendors.sh` to download and SHA-256 verify the build-time vendor archives (`Blender 5.2.2`, `Shotcut 24.08.29`, `Cockos REAPER 7.86`, `Surge XT 1.3.4`, `CosyVoice + Matcha-TTS`, and official `FFmpeg 7.1.1` source) into `environment/vendor/` before `bash environment/build.sh unified`. Run `python host/fetch_restricted_models.py --accept-licenses` to download and SHA-256 verify the 6 restricted third-party components excluded from the HF model packs (`Meta DINOv3`, `Google Chrome for Testing 140.0.7339.16`, `YOLOv8n`, `SyncNet v2 + S3FD`, `SenseVoiceSmall INT8`, and `Kokoro INT8 Multi-Lang v1.1`). Do not mount the host evaluation directory into the agent.

```bash
mkdir -p "$HOST" "$HOST/eval"
tar --no-same-owner --no-same-permissions -xf "$ARCHIVES/omniale-models.tar" -C "$HOST"
tar --no-same-owner --no-same-permissions -xf "$ARCHIVES/omniale-eval-models.tar" -C "$HOST/eval"
python host/fetch_restricted_models.py --accept-licenses \
  --eval-dir "$HOST/eval" --models-dir "$HOST/models" --vendor-dir "$HOST/vendor"
python host/verify_models.py --models "$HOST/models" --eval-root "$HOST/eval"
bash environment/fetch_docker_vendors.sh --vendor-dir environment/vendor
bash environment/build.sh unified
docker image inspect omniale:v1.0 --format '{{.Id}}'
python host/install_assets.py --archives "$ARCHIVES" --cache "$ASSETS" --evaluator
python host/verify_gt_release.py --installed
```

The full install populates a **host-only** checkout. For one task append `--task TASK_ID` to the installer and omit `--installed` from the verifier. For inputs alone omit `--evaluator`. The installer checks archive and member hashes and refuses to replace conflicting files. A complete installation needs room for archives, caches, installed copies and Docker storage; allow about 300 GiB plus run outputs.

## Stage one task

```bash
export id=evacuation_previs_sync
export RUN="$(mktemp -d)"
python host/stage_task_materials.py "tasks/$id" --cache "$ASSETS/materials/$id" --out "$RUN/materials"
```

For a minimal test without downloading `omniale-public-inputs.tar`, substitute any of the 6 repository-only tasks (e.g., `export id=piano_transcription_and_fingering`).

Only the staged tree and task prompt are candidate data. Build a fresh tree for every task. Never mount `host-only/`, `evaluation/`, `tests/`, or the host checkout into an agent. See [THIRD_PARTY_LICENSES.md](../THIRD_PARTY_LICENSES.md) for full upstream credits and license terms.

The package is provided for non-commercial academic research and evaluation. Third-party media, annotations, fonts, software and model weights remain subject to their respective terms. Access to a file is not a license to redistribute it. Consult [THIRD_PARTY_LICENSES.md](../THIRD_PARTY_LICENSES.md) and the upstream model licenses before use. For a rights concern or removal request, [contact the maintainers](https://github.com/NJU-LINK/OmniALE/issues) with the task ID, file path and source. Please do not attach sensitive material.
