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

Use the local image's FFmpeg and FFprobe to inspect media, Python for scripts and the tools enabled for the selected task. For the video, DAW and GUI profiles, inspect the executable and GUI capabilities actually provisioned. The environment owner verifies and records exact versions against the released image. Check installed tools using the following commands.

~~~sh
cat /etc/os-release
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
ffmpeg -version
ffprobe -version
python3 --version
ls -1 /models/
~~~

Use local checkpoints only when installed and licensed for this task. For a Hugging Face-format checkpoint, pass its mounted directory to the local loader with local_files_only=True. The package does not provision commercial API keys. GUI tasks use the image's virtual display and configured CUA or Playwright interface. A local Playwright session can select Chromium and open a file URL served from your work directory. Native Resolve tasks additionally require a verified Resolve installation, import/export and a working native rendering interface. Confirm the job profile provides these before starting a timed attempt.

Use the network facilities explicitly enabled by the assigned profile and task. Do not search for source assets or ground truth, upload the input, access author/evaluator material or outsource the task to external models. Offline tasks and reconstruction commands run without external services. Submit final files inside /workspace/output/. Only submitted outputs are copied to the evaluator.

All complete task inputs are preloaded and verified by the organizer before the timed session. Source acquisition is not a model task. Source links and installer documentation are not provided to the evaluated model.

## Video and DAW profiles

- omniale:v1.0 provides Shotcut, REAPER, SoX and MediaInfo where recorded in the job image manifest. Check their executable versions before a timed run.
- omniale:v1.0 includes MuseScore 3 for offline score conversion. Use xvfb-run -a musescore3 -o /workspace/output/score.pdf /workspace/work/score.musicxml if the Qt backend needs a virtual display.
- The organizer can mount /models/tts/CosyVoice2-0.5B read-only. Confirm that the pinned model and its matching local inference runner are both provisioned when using it.

The scheduler resolves run:models to its configured read-only model cache and mounts it at /models. No host cache pathname is encoded in the task package.

## Evaluation integrity

Do not search for, retrieve or use the OmniALE repository, benchmark websites or mirrors, ground truth (GT), evaluator files, reference solutions, public agent trajectories or other runs to solve a task. This includes online searches and local copies. Use only the provided task materials as task evidence. General software documentation and dependency downloads remain allowed subject to task-specific rules.
