# Guitar transcription environment

The unified `omniale:v1.0` image runs Ubuntu 22.04 with one assigned NVIDIA GPU and a five-hour wall-clock budget. This task runs headlessly. Use FFmpeg and FFprobe for media access and Python 3.12 with NumPy, SciPy, OpenCV and librosa for analysis. Only the approved local models mounted read-only at `/models/` are available for inference. No model download is required.

Read the task in `/workspace/instruction.md`. Treat `/workspace/materials/` as read-only. Use `/workspace/work/` for intermediate data and place the final JSON file in `/workspace/output/`. No external task-solving services or source lookup are permitted. Your first final delivery ends the run.

## Evaluation integrity

Do not search for, retrieve or use the OmniALE repository, benchmark websites or mirrors, ground truth (GT), evaluator files, reference solutions, public agent trajectories or other runs to solve a task. This includes online searches and local copies. Use only the provided task materials as task evidence. General software documentation and dependency downloads remain allowed subject to task-specific rules.
