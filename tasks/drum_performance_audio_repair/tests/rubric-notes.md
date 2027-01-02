# 架子鼓拟音与局部修复

正式评审使用 gemini-helium、HIGH，每项盲评一轮。请求使用服务端温度默认值。评测器读取带 `judge_run` 的回执。

代码评分为时序同步 60＋衔接连续性 20＝80 分。Helium 评分为制作质量 20 分。

`score_sync.py` 从实际交付音轨提取起音，用 `ground_truth/event_annotations.json` 和 50 项计分清单评估公开的五段。每段通过同步门槛后，±80 ms 内一对一匹配的击打每项得 1.2 分，每段最高 12 分。没有实际编辑的区间得 0。结果的 `performance_match` 字段记录时序同步分。`score_blend.py` 用 `ground_truth/continuity.json` 中的原声统计量核对立体声 WAV 的入口、出口、段内空隙和动态跨度，并检查 E3 滚奏的连续性。评测端只需随题提供的统计量。完整条件见 `tests/rubric.yaml`。

## 运行任务

从 `drum_performance_audio_repair/` 目录执行。准备素材需要 Python 3.11+。把组织方提供的 `test_corrupted.mp4` 和 `test_corrupted.wav` 放进同一目录，准备脚本按 `materials.json` 校验大小和 SHA-256，并加入交付说明、Schema 和公开修复区间。演出出处用于溯源，任务输入是组织方制备的受损版本。 [素材来源与许可](../../../THIRD_PARTY_LICENSES.md)

构建前确认运行机已有 `omniale:v1.0`。需要时在仓库根目录执行 `bash environment/fetch_docker_vendors.sh && bash environment/build.sh unified` 本地构建（详见 `docs/PUBLIC_ASSETS.md`）。

```sh
python3 environment/support/prepare_materials.py --media-dir /path/to/issued-media \
  --output ../drum-run/materials
mkdir -p ../drum-run/work ../drum-run/output
sudo chown 10001:10001 ../drum-run/work ../drum-run/output
docker build --platform linux/amd64 -t drum_performance_audio_repair:eval environment
docker run --rm -it --network none --cpus 3 --memory 12g \
  --mount "type=bind,src=$(realpath instruction.md),dst=/workspace/instruction.md,readonly" \
  --mount "type=bind,src=$(realpath ../drum-run/materials),dst=/workspace/materials,readonly" \
  --mount "type=bind,src=$(realpath ../drum-run/work),dst=/workspace/work" \
  --mount "type=bind,src=$(realpath ../drum-run/output),dst=/workspace/output" \
  drum_performance_audio_repair:eval bash
```

在评测服务器上按上述命令启动容器。评测平台按相同的 `/workspace` 路径挂载题面、素材和输出目录。求解阶段只交给作答者题面和运行环境文件，`tests/` 供评测方使用。 [英文运行环境说明](../environment/ENVIRONMENT.md)

## 评测交付

评测端需要 Python 3.11+、NumPy、FFmpeg 和 FFprobe。REAPER 用于工程重开和渲染查验。评测器为五段各生成一组制作质量听评音频。

```bash
python3 -m venv ../drum-run/eval-venv
. ../drum-run/eval-venv/bin/activate
python -m pip install numpy==2.2.6
python3 tests/evaluator.py --submission ../drum-run/output \
  --materials ../drum-run/materials --judge-dir ../drum-run/listening-review \
  --gate-review ../drum-run/gate-evidence/gate-review.json \
  --output ../drum-run/result.json
```

只运行代码评分时，将 `--judge-dir ../drum-run/listening-review` 换成 `--no-auto-judge`。未提供听评回执时，`observed_subtotal` 记录代码分，制作质量和总分待评。

使用 `--review` 读取听评回执。`review.json` 包含 `task_id`、`requested_model`、`reviewer_identity`、`submission_files_sha256`、`judge_run` 和 `payload`。任务为 `drum_performance_audio_repair`，模型为 `gemini-helium`。交付清单记录全部文件的相对路径和 SHA-256。

`payload.listening_units` 包含 5 个制作质量单元。每段 M1–M4 全部通过得 4 分，任一项不通过得 0 分。没有明确失败但仍有未判项时，该段待评。证据时间以 `inside` WAV 开头为 0。复用绑定相同交付的 Helium 回执时只读取制作质量，衔接由代码计算。

`evaluator.py` 汇总代码同步、代码衔接与制作质量听评。预检校验修改日志和素材来源，按公开的 `repair-windows.json` 确定每段允许范围，并用原 WAV 核验申报范围与允许范围以外的样本。原图流与时间戳保持、WAV与ALAC一致、原生工程离线重放另行验收。tests/仅供组织方使用。


Layer 0硬门控

先检查交付边界、必需文件、结构与媒体规格。FFmpeg 完整解码音频，检查样本有限且至少有非零样本。

确定的提交底线失败返回status=hard_gate_failed、compliance_multiplier=0、score=0。工具缺失/超时和评测器错误不记候选0分；未核验门控或未完成感知评审时score=null。components、observed_subtotal与raw_score保留质量指标，只有所有必需门控已确认通过、质量项齐全时才能score_complete。passed始终为null，不设整题Pass门槛。

需要原生重开/重渲、工程可编辑性、分轨重构或运行完整性证据的具体项目列于hard-gates.json。由独立检查者实际验收后通过--gate-review传入gate-review.schema.json规定的报告。报告须绑定当前交付全部文件哈希，并给出检查者、含时区时间、每项pass/fail/not_checked及实际证据工件；确认pass/fail的证据文件相对报告目录保存，SHA256须可核对。模板是未检查状态，不能直接作为通过报告。未提供的项目保持pending。

工具超时可用 `--tool-timeout` 设置，默认 120 秒。基础设施故障可用 `--infrastructure-attempts` 设置最多三次尝试。Linux 下 `--evaluator-timeout` 控制整次评测时长，默认 1800 秒。

已有独立原生验收结果可用以下工具绑定实际日志与交付哈希；该工具仅整理证据，不执行或替代验收：

```bash
python3 tests/prepare_gate_review.py --submission ../drum-run/output \
  --observations ../drum-run/gate-evidence/observations.json \
  --inspector "independent inspector" --output ../drum-run/gate-evidence/gate-review.json
```

observations.json包含gates数组，每项沿用模板的id/status/reason/evidence。evidence填实际artifact_path与description，工具计算SHA256；随后评测入口加--gate-review /path/to/evidence/gate-review.json。完整视频解码需提供完整FFmpeg解码日志，不以元信息或抽帧替代。
