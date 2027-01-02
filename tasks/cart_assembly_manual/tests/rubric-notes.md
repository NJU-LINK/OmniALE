# 装配录像问答与图解手册

正式评审使用 gemini-helium、HIGH，每项盲评一轮。请求使用服务端温度默认值。评测器读取带 judge_run 的评审回执。准备证据、发送请求及留存方式见 Helium 评审流程。

代码评分为事实50＋时间定位30，共80分。Helium评手册20分，共20个原子项，每项通过得1分。满分100分。

参测者交 `answers.json`。代码核对每题四条结构化事实，全对得5分，有误或缺失得0分。输出保留逐条判定和各题得分。时间事件按题号、角色、模态和出现序号对应，再按 `tIoU≥0.5` 判命中。每题时间分为3分乘以本题事件命中比例，十题相加。评分器保留有理数及对应事件明细。原始区间和等价区间留在评测目录。

完整规则见 `tests/rubric.yaml`。

```bash
python tasks/cart_assembly_manual/tests/evaluator.py --submission /path/to/output --gate-review /path/to/gate-review.json --judge-dir /path/to/new-review --output /path/to/eval_result.json
```

`review.json` 包含 `task_id`、`requested_model`、`reviewer_identity`、`submission_files_sha256` 与 `payload`。`requested_model` 为 `gemini-helium`，使用 HIGH。文件哈希对应当前提交的完整相对路径及 SHA-256。`payload.manual` 包含20项，每项有 `id`、`value`（0或1）、`manualPages`、`manualEvidence` 和 `reason`。记录实际检查的页码及图内证据。


缺少手册评审时，当前结构化问答的代码分仍出现在 `components`，合计总分待补齐。

Layer 0硬门控

先检查交付边界、必需文件、结构与媒体规格；声音任务用FFmpeg完整解码，确认样本有限且至少有非零样本，不设置响度阈值。手册任务不要求音频门控。

确定的提交底线失败返回status=hard_gate_failed、compliance_multiplier=0、score=0。工具缺失/超时和评测器错误不记候选0分；未核验门控或未完成感知评审时score=null。components、observed_subtotal与raw_score保留质量指标，只有所有必需门控已确认通过、质量项齐全时才能score_complete。passed始终为null，不设整题Pass门槛。

需要原生重开/重渲、工程可编辑性、分轨重构或运行完整性证据的具体项目列于hard-gates.json。由独立检查者实际验收后通过--gate-review传入gate-review.schema.json规定的报告。报告须绑定当前交付全部文件哈希，并给出检查者、含时区时间、每项pass/fail/not_checked及实际证据工件；确认pass/fail的证据文件相对报告目录保存，SHA256须可核对。模板是未检查状态，不能直接作为通过报告。未提供的项目保持pending。

工具超时用--tool-timeout设置（默认120秒）；基础设施故障最多重试3次，可用--infrastructure-attempts设为1–3。Linux 环境下以--evaluator-timeout设置整次评测上限（默认1800秒），超时属于infrastructure_error。非 Linux 主机仅保留逐工具超时，不作为规范计时环境。

已有独立原生验收结果可用以下工具绑定实际日志与交付哈希；该工具仅整理证据，不执行或替代验收：

```bash
python tasks/cart_assembly_manual/tests/prepare_gate_review.py --submission /path/to/output --observations /path/to/evidence/observations.json --inspector "independent inspector" --output /path/to/evidence/gate-review.json
```

observations.json包含gates数组，每项沿用模板的id/status/reason/evidence。evidence填实际artifact_path与description，工具计算SHA256；随后评测入口加--gate-review /path/to/evidence/gate-review.json。完整视频解码需提供完整FFmpeg解码日志，不以元信息或抽帧替代。
