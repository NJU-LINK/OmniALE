#!/usr/bin/env bash
set -euo pipefail

# One-click host evaluation virtual environments installer for OmniALE (Linux x86_64, Python 3.12).
# Creates 3 isolated Python venvs under ${EVAL_VENV_ROOT:-/opt/omniale-eval} matching
# evaluation/README.md + evaluation/CAMPPLUS_RUNTIME.md, plus roomsound Node Playwright.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
EVAL_ROOT="${EVAL_VENV_ROOT:-/opt/omniale-eval}"
PYTHON_BIN="${PYTHON_BIN:-}"

if [[ -z "${PYTHON_BIN}" ]]; then
  for cand in python3.12 python3; do
    if command -v "${cand}" >/dev/null 2>&1; then
      if "${cand}" -c 'import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 12) else 1)' 2>/dev/null; then
        PYTHON_BIN="$(command -v "${cand}")"
        break
      fi
    fi
  done
fi

if [[ -z "${PYTHON_BIN}" ]]; then
  echo "ERROR: Python 3.12 is required on the evaluation host (set PYTHON_BIN=/path/to/python3.12)." >&2
  exit 1
fi

echo "[eval-setup] REPO_ROOT=${REPO_ROOT}"
echo "[eval-setup] EVAL_ROOT=${EVAL_ROOT}"
echo "[eval-setup] PYTHON_BIN=${PYTHON_BIN} ($("${PYTHON_BIN}" --version))"

mkdir -p "${EVAL_ROOT}"

install_reqs() {
  local venv_dir="$1"
  local req_file="$2"
  shift 2
  if command -v uv >/dev/null 2>&1; then
    uv pip install --python "${venv_dir}/bin/python" "$@" -r "${req_file}"
  else
    "${venv_dir}/bin/python" -m pip install --upgrade pip >/dev/null
    "${venv_dir}/bin/pip" install "$@" -r "${req_file}"
  fi
}

# 1. Shared light evaluation venv (core tasks excl. vocal_arrangement_and_music_video)
CORE_VENV="${EVAL_ROOT}/venv-core"
if [[ ! -x "${CORE_VENV}/bin/python" ]]; then
  "${PYTHON_BIN}" -m venv "${CORE_VENV}"
fi
echo "[eval-setup] Installing venv-core from evaluation/requirements-eval.linux-py312.lock ..."
install_reqs "${CORE_VENV}" "${REPO_ROOT}/evaluation/requirements-eval.linux-py312.lock"
# Keep the illustrated-manual parser isolated from other PDF evaluators and agents.
# Sparse evaluator checkouts may contain just one of these task packages.
for manual in paracord_tutorial_illustration crochet_pattern_guide; do
  manual_req="${REPO_ROOT}/tasks/${manual}/tests/requirements.txt"
  if [[ -f "${manual_req}" ]]; then
    install_reqs "${CORE_VENV}" "${manual_req}" --only-binary=:all: --target "${CORE_VENV}/manual-pdf" --upgrade
    PYTHONPATH="${CORE_VENV}/manual-pdf" "${CORE_VENV}/bin/python" -c 'import fitz; assert fitz.VersionBind == "1.27.2.3"'
    break
  fi
done
if [[ "${SKIP_PLAYWRIGHT_BROWSER:-0}" != "1" ]]; then
  echo "[eval-setup] Installing Playwright Chromium in venv-core (use OMNIALE_CHROME_PATH for H.264/AAC Chrome 140) ..."
  "${CORE_VENV}/bin/playwright" install chromium
fi

# 2. Isolated PyTorch / CLAP / Audiobox / DINOv3 venv (vocal_arrangement_and_music_video)
CODE2AV_VENV="${EVAL_ROOT}/venv-code2av"
if [[ ! -x "${CODE2AV_VENV}/bin/python" ]]; then
  "${PYTHON_BIN}" -m venv "${CODE2AV_VENV}"
fi
echo "[eval-setup] Installing venv-code2av from evaluation/vocal_arrangement_and_music_video/requirements-code2av.linux-py312.lock ..."
install_reqs "${CODE2AV_VENV}" "${REPO_ROOT}/evaluation/vocal_arrangement_and_music_video/requirements-code2av.linux-py312.lock"

# 3. CAMPPlus overlay venv (links venv-code2av torch base + --no-deps campplus overlay per CAMPPLUS_RUNTIME.md)
CAMP_VENV="${EVAL_ROOT}/venv-campplus"
if [[ ! -x "${CAMP_VENV}/bin/python" ]]; then
  "${PYTHON_BIN}" -m venv "${CAMP_VENV}"
fi
BASE_SITE="$("${CODE2AV_VENV}/bin/python" -c 'import site; print(site.getsitepackages()[0])')"
CAMP_SITE="$("${CAMP_VENV}/bin/python" -c 'import site; print(site.getsitepackages()[0])')"
printf '%s\n' "${BASE_SITE}" > "${CAMP_SITE}/agent_torch_base.pth"
echo "[eval-setup] Installing venv-campplus overlay from evaluation/requirements-eval-campplus.txt (--no-deps) ..."
install_reqs "${CAMP_VENV}" "${REPO_ROOT}/evaluation/requirements-eval-campplus.txt" --no-deps

# 4. Node Playwright for roomsound evaluator
if command -v npm >/dev/null 2>&1; then
  echo "[eval-setup] Installing roomsound Node Playwright (no-save) ..."
  npm --prefix "${REPO_ROOT}/evaluation/spatial_audio_annotation_player/tools" install --no-save playwright
  npm --prefix "${REPO_ROOT}/evaluation/panoramic_soundscape_workbench/tools" install --no-save playwright
else
  echo "[warn] npm not found on host; also install playwright for panoramic_soundscape_workbench; install Node.js >=18 and run: npm --prefix ${REPO_ROOT}/evaluation/spatial_audio_annotation_player/tools install --no-save playwright" >&2
fi

# 5. Quick import & host binary smoke
"${CORE_VENV}/bin/python" -c "import av, faster_whisper, mir_eval, music21, mido, skimage, chess, jsonschema, zstandard; print('[ok] venv-core:', music21.__version__, chess.__version__)"
"${CODE2AV_VENV}/bin/python" -c "import torch, transformers, timm, audiobox_aesthetics; print('[ok] venv-code2av:', torch.__version__, transformers.__version__)"
"${CAMP_VENV}/bin/python" -c "import funasr, kaldiio, omegaconf, hydra, antlr4, torch, librosa; print('[ok] venv-campplus OK')"

for bin_name in ffmpeg ffprobe; do
  if ! command -v "${bin_name}" >/dev/null 2>&1; then
    echo "[warn] Host '${bin_name}' not found; install host ffmpeg (e.g. apt-get install -y ffmpeg) for media inspection and scoring." >&2
  fi
done

echo "[eval-setup] Done. Export before running evaluators:"
echo "  export HF_HOME=/srv/omniale-eval-cache/huggingface"
echo "  export OMNIALE_CHROME_PATH=/srv/omniale-host/vendor/chrome-linux64/chrome"
