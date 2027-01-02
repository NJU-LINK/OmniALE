# Run an agent

[Environment](ENVIRONMENT.md) · [Preinstalled models](MODEL_CATALOG.md) · [Harnesses](agent-harnesses.json) · [Installation](../docs/PUBLIC_ASSETS.md)

Use the variables and staged task from the installation guide. The official runtime uses Linux x86-64, Docker with NVIDIA device support, a locally built `omniale:v1.0` image and one assigned GPU. A dry run renders the command only. It does not contact a model or establish that GPU execution is available.

```bash
mkdir -p "$RUN/work" "$RUN/output" "$RUN/home"
# Ensure writable bind mounts for the non-root container user omniale (UID 10001);
# alternatively grant UID 10001 access via chown 10001:10001 or setfacl -m u:10001:rwx.
chmod 0777 "$RUN/work" "$RUN/output" "$RUN/home"
args=(--task "$id" --instruction "tasks/$id/instruction.md" --materials "$RUN/materials"
      --environment environment/ENVIRONMENT.md --models "$HOST/models"
      --work "$RUN/work" --output "$RUN/output" --run-log "$RUN/meta.json")
python environment/run_task.py "${args[@]}" -- true
```

For a real run set `HARNESS_BIN` to a compatible standalone Linux executable for the selected harness, `MODEL` and `EFFORT` to supported values and `AGENT_ENV` to a local, access-controlled Docker environment file. Use only credentials intended for the agent. The example selects the `codex` adapter. Review `python environment/run_task.py --help` and the harness manifest for other adapters.

```bash
python environment/run_task.py "${args[@]}" --harness codex --harness-bin "$HARNESS_BIN" \
  --model "$MODEL" --effort "$EFFORT" --env-file "$AGENT_ENV" --agent-home "$RUN/home" \
  --chrome-dir "$HOST/vendor/chrome-linux64" --execute
```

For GUI tasks add `--desktop`. Specify an assigned device with `--gpu-device` on multi-GPU hosts. Record the exact harness binary, runtime image ID, CPU and memory allocation, GPU, network policy and effective reasoning settings. Inspect the exit status and the collected delivery before [scoring](../evaluation/README.md). Discard temporary agent credentials after the run.
