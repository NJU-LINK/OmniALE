# 组织方备料

本题使用 `direct` 和授权缓存。按[来源记录](../../../THIRD_PARTY_LICENSES.md)取得已核准的两份遮蔽媒体。缓存根目录 `CACHE` 下的相对路径应为 `media/guitar_masked.mp4` 与 `media/guitar_masked.wav`。既有本地项目可直接用 `public` 作为缓存。完整视频请使用清单锁定的裁切版，原始 4K 摄影文件不可代替。

## 本地只读校验

在团队仓库根目录执行，`TASK` 指向题包。`task.toml` 中的预检从题包根目录运行，先将环境变量 `CACHE` 指向上述授权缓存的绝对路径。仅校验时无需导出第二份媒体。

```sh
TASK=tasks/guitar_masked_note_recovery
python3 -B "$TASK/organizer/verify_materials.py" --cache "$CACHE" --probe
```

如需从原始录音复核遮蔽过程，可执行 `python3 -B "$TASK/organizer/rebuild_media.py" --audio "$WAV" --cache "$CACHE"`。此项使用 NumPy 和 SoundFile，在内存中重建 WAV，核验已裁切视频的哈希。原始 4K 视频的二次构图未纳入重建流程。

## 正式运行

在受控主机上将 `RUN` 指向新的运行目录。团队备料器仅选取清单声明的四份文本和两份媒体，逐一校验文件长度及 SHA-256。不要将整个缓存挂载给选手。

```sh
python3 -B host/stage_task_materials.py "$TASK" --cache "$CACHE" --out "$RUN/materials"
python3 -B "$TASK/organizer/verify_materials.py" --materials "$RUN/materials" --probe
```

按 [挂载清单](../environment/candidate-mounts.json) 通过团队启动器交付。只读挂载选手素材、题面、全局环境说明和授权模型。正式时长在 `task.toml` 中为 18,000 秒，准备时间另计。

## 评测端真值

用 `host/install_assets.py --references-only` 在宿主机安装 `tests/ground_truth/events.json`。摘要见 [GT_FREEZE.json](../tests/GT_FREEZE.json)。禁止挂载给被测智能体。
