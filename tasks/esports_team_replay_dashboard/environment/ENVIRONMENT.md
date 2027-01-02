# Task environment

The Linux x86-64 image uses the Ubuntu 22.04 OmniALE base and provides Python, FFmpeg, FFprobe, and Noto Sans CJK. If `omniale:v1.0` is absent, build it locally from the repository root (`bash environment/fetch_docker_vendors.sh && bash environment/build.sh unified`; see `docs/PUBLIC_ASSETS.md`). Then build this image from the task directory with `docker build --platform linux/amd64 -t esports_team_replay_dashboard:eval environment`.

Place the organizer-issued media in a directory with the relative paths listed in `materials.json`. From the task directory, run `python3 environment/support/prepare_materials.py --media-dir /path/to/issued-media --output ../coach-review-materials`. The script verifies the exact sizes and SHA-256 digests before staging the inputs.

Mount `instruction.md` at `/workspace/instruction.md` and the prepared directory at `/workspace/materials`, both read-only. Use writable mounts for `/workspace/work` and `/workspace/output` owned by the container's UID/GID 10001. Keep evaluator files and ground truth on the evaluation host.

Allocate three CPU cores, 12 GiB of RAM, and five hours. The run operator selects one available NVIDIA GPU by host index or UUID and records the actual device and image.

## Evaluation integrity

Do not search for, retrieve or use the OmniALE repository, benchmark websites or mirrors, ground truth (GT), evaluator files, reference solutions, public agent trajectories or other runs to solve a task. This includes online searches and local copies. Use only the provided task materials as task evidence. General software documentation and dependency downloads remain allowed subject to task-specific rules.
