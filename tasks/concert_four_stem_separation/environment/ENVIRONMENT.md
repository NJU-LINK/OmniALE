# OmniALE execution environment

The shared target is Ubuntu 22.04, image `omniale:v1.0`, one dedicated NVIDIA GPU and an offline workspace. The five-hour (18,000 s) budget starts after input preparation. Limit individual commands to 900 s. Use up to 16 GiB for scratch and submission files. Check the actual hardware and installed versions before choosing a workflow.

| Path | Access |
|---|---|
| /workspace/instruction.md | Read-only task |
| /workspace/ENVIRONMENT.md | Read-only environment |
| /workspace/materials/ | Read-only inputs |
| /models/ | Preloaded read-only models |
| /workspace/work/ | Writable intermediates |
| /workspace/output/ | Writable final submission |

Use Python and FFmpeg for local processing. The shared image provides a separate Torch environment via `omniale-torch-python`. A local HTDemucs checkpoint may be mounted at `/models/torch/hub/checkpoints/955717e8-8726e21a.th`. Use the available local weights in offline mode. Check the job inventory before relying on a particular tool.

```sh
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
ffmpeg -version
ffprobe -version
python3 --version
ls -1 /models
HF_HUB_OFFLINE=1 TORCH_HOME=/models/torch omniale-torch-python -m demucs --help
```

No GUI is required. Source acquisition and evaluation run outside your workspace. External inference, uploads, source searches and access to author or evaluator files are prohibited. Only the output directory is exported for evaluation.

## Evaluation integrity

Do not search for, retrieve or use the OmniALE repository, benchmark websites or mirrors, ground truth (GT), evaluator files, reference solutions, public agent trajectories or other runs to solve a task. This includes online searches and local copies. Use only the provided task materials as task evidence. General software documentation and dependency downloads remain allowed subject to task-specific rules.
