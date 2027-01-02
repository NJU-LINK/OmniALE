# CAMPPlus evaluator runtime

The `dual_mix_mandarin_dubbing` and `swedish_film_localization` evaluators load CAMPPlus from `models/campplus_*` inside `omniale-eval-models.tar`. See [installation and checksums](../docs/PUBLIC_ASSETS.md). Do not expose these weights to the agent.

The physical CPU check reused the separately managed `agent-torch` environment corresponding to `environment/requirements-agent-torch.linux-py312.lock`: Python 3.12.14, torch 2.15.0+cpu, torchaudio 2.11.1+cpu, NumPy 1.26.4, SciPy 1.13.1 and librosa 0.10.2.post1. Both model weights loaded with `strict=True`, and actual Kaldi fbank plus CAMPPlus inference returned finite, nonzero 192-dimensional embeddings. This verifies this CPU inference path; it does not imply that every torch/torchaudio feature or an arbitrary version combination is compatible.

`requirements-eval-campplus.txt` is a minimal overlay, **not a complete lock for a new environment**. It intentionally uses `--no-deps` over a working agent-torch base, whose existing NumPy, SciPy, librosa, soundfile, requests, tqdm and PyYAML satisfy the exercised imports. Other FunASR ASR/training features and their declared optional packages are outside this check. Do not use this overlay as an all-feature FunASR installation.

Set the following paths for your machine; create a new overlay directory. This does not modify the shared base:

```bash
export BASE_PY=/path/to/agent-torch/bin/python
export CAMP_ENV=/path/to/new/campplus-venv
export REPO=/path/to/OmniALE
export CAMP_ASSETS=/path/to/extracted/campplus-bundle
export CAMP_REPORT=/path/to/acceptance/campplus-smoke.json
"$BASE_PY" -m venv "$CAMP_ENV"
export CAMP_BASE_SITE=$("$BASE_PY" -c 'import site; print(site.getsitepackages()[0])')
"$CAMP_ENV/bin/python" - <<'PYENV'
import os, site
from pathlib import Path
(Path(site.getsitepackages()[0]) / 'agent_torch_base.pth').write_text(os.environ['CAMP_BASE_SITE'] + '\n')
PYENV
"$CAMP_ENV/bin/python" -m pip install --no-deps -r "$REPO/evaluation/requirements-eval-campplus.txt"
"$CAMP_ENV/bin/python" "$REPO/host/smoke_campplus.py" --assets "$CAMP_ASSETS" --output "$CAMP_REPORT"
```

The overlay fixes the observed missing imports: `omegaconf`/Hydra, `torch-complex`, `kaldiio`, and Python 3.12's removed `distutils` through setuptools. No shared packages are uninstalled. For a machine without the agent-torch base, first provision that independently and confirm `import torch, torchaudio` and `torchaudio.compliance.kaldi.fbank` work; the commands above are not a substitute for that base provisioning.

The smoke creates only deterministic synthetic audio in memory. Its report contains model hashes, package versions, finite-output checks and timing. It is neither a real-speaker comparison nor a machine content judgment. It cannot replace the required machine service for the two Mandarin dubbing tasks (`dual_mix_mandarin_dubbing` and `swedish_film_localization`), so a missing service produces `infrastructure_error` with `score=null`.
