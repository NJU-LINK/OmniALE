# 26B organizer setup

Use Linux, Python 3.12 with the standard library, curl and FFmpeg with libx264/AAC. The verified preparation build is FFmpeg 4.4.2-0ubuntu0.22.04.1. Encoding builds may differ. Each stage verifies the exact file digests and stops on a mismatch. If necessary, use a verified prepared cache. Start from the unpacked task root and use a new work directory.

```sh
run=$(mktemp -d)
python3 -B organizer/fetch_materials.py --output "$run/cache/input.mp4"
python3 -B organizer/materials_tool.py prepare --from-directory "$run/cache"
python3 -B organizer/verify_materials.py --probe
python3 -B organizer/materials_tool.py export-runtime "$run/runtime"
```

For offline reconstruction pass `--source /path/to/authorized-720p.mp4` to the fetch command. An organizer with the registered excerpt can skip reconstruction and supply its containing directory directly to prepare. See ../../../THIRD_PARTY_LICENSES.md for attribution and the distribution boundary. The runtime contains only the material pair, English task, environment instructions and writable work/output directories. Do not give the entire archive to a candidate.

## Host evaluation

Follow the [organizer archive instructions](../../../docs/PUBLIC_ASSETS.md) to restore the four reviewed references and provenance file. Install [the pinned dependencies](../tests/requirements.txt) on the evaluation host with FFmpeg and FFprobe. After the candidate run, seal the output directory and run the [host evaluator](../../../evaluation/README.md) outside the candidate container. Keep the project tree, reference files and reports out of the candidate workspace.
