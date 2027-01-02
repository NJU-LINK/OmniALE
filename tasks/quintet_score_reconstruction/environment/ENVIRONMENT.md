# OmniALE execution environment

The formal target runs Ubuntu 22.04 in Docker with one dedicated GPU and a five-hour (18,000-second) wall-clock budget per task. The runtime profile records the assigned GPU model and memory, CPU, RAM, image digest, software versions and model cache at job launch. Consult the actual runtime inventory before choosing tools.

| Path | Access and purpose |
|---|---|
| /workspace/instruction.md | Read-only task contract |
| /workspace/ENVIRONMENT.md | Read-only shared runtime instructions |
| /workspace/materials/ | Read-only task input and public specifications |
| /models/ | Read-only local model cache supplied by the scheduler |
| /workspace/work/ | Writable intermediate work |
| /workspace/output/ | Writable final deliverables exported for external evaluation |

Use the shared omniale:v1.0 image offline. The default environment is /opt/omniale/venv with a writable /opt/omniale/user-venv overlay. Run omniale-torch-python for the separate read-only Torch stack. Inspect tools with ffmpeg -version, ffprobe -version and python3 --version. Consult the scheduler inventory for GPU, installed models and browser versions. No interactive GUI is required. Use only the supplied material and local tools; do not fetch original recordings, scores, labels or answers, upload assets, or use remote models. Only /workspace/output/ is collected.

## Evaluation integrity

Do not search for, retrieve or use the OmniALE repository, benchmark websites or mirrors, ground truth (GT), evaluator files, reference solutions, public agent trajectories or other runs to solve a task. This includes online searches and local copies. Use only the provided task materials as task evidence. General software documentation and dependency downloads remain allowed subject to task-specific rules.
