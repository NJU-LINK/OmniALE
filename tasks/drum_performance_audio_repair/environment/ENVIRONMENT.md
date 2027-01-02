# Drum AV Repair environment

The Linux x86-64 image uses the unified `omniale:v1.0` image, which includes REAPER 7.86. If it is absent, build it locally from the repository root (`bash environment/fetch_docker_vendors.sh && bash environment/build.sh unified`; see `docs/PUBLIC_ASSETS.md`). The standard run allocation is three CPU cores, 12 GiB of RAM, and five hours of wall time. The operator may attach a GPU or mount approved model weights in the evaluation container when the run configuration calls for them.

## Files and tools

- Read the task at `/workspace/instruction.md` and the inputs at `/workspace/materials/`. Use `/workspace/work/` for scratch files and place your final delivery in `/workspace/output/`.
- The image supplies Python 3.12, NumPy, FFmpeg, FFprobe, and REAPER 7.86. FFmpeg can inspect, decode, synthesize, and mux audio and video. REAPER can open and render the editable project.
- Use the host's graphical session when one is provided. To run REAPER under a virtual display, use `xvfb-run -a reaper`. For a saved project render, use `xvfb-run -a reaper -renderproject /workspace/output/repair.rpp`. Set your render destination in the project before rendering.
- The run operator records the resources assigned to the container and any approved model weights provided. Keep task work within the tools and input boundaries declared in the instruction.

## Evaluation integrity

Do not search for, retrieve or use the OmniALE repository, benchmark websites or mirrors, ground truth (GT), evaluator files, reference solutions, public agent trajectories or other runs to solve a task. This includes online searches and local copies. Use only the provided task materials as task evidence. General software documentation and dependency downloads remain allowed subject to task-specific rules.
