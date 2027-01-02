# 凤凰重建与自主拟音

正式评审使用 gemini-helium、HIGH，每项盲评一轮。请求使用服务端温度默认值。评测器读取带 judge_run 的评审回执。准备证据、发送请求及留存方式见 Helium 评审流程。

确定性：几何40＋前景RGB SSIM 28＋四机位轮廓IoU 12＝80分。主观：音效20分。总分100。

采用 `phoenix_engine.py` 评测套件。固定十帧的参考表面与四机位RGBA真值在ground_truth/；不含原始模型、参考Blender工程或求解器参考解。

音效Judge使用gemini-helium、HIGH。[AUDIO_JUDGE.md](judge_prompts/AUDIO_JUDGE.md)使用原提示词的英文译版，评审时逐字使用该版本。原输出A1–A10各0/1，外部汇总乘2。直接看完整T1成片、听无损总混、全部分轨和外源录音；不能用波形或文字说明代替真实听音。

统一入口：

```bash
python tasks/multiview_animation_and_foley/tests/evaluator.py --submission /path/to/output --measurement-dir /path/to/new-measurements --blender /path/to/blender --ffmpeg-dir /path/to/ffmpeg-bin --gpu --gate-review /path/to/gate-review.json --judge-dir /path/to/new-review --output /path/to/eval_result.json
```

--measurement-dir不存在时按当前协议计算新提交的80分。存在时只接受与当前提交全部文件哈希、当前协议和评测包一致的客观测量。评测使用统一容器镜像中的 Blender 5.2.2、FFmpeg/FFprobe 及 requirements.txt 中的 Python 包。统一评分入口默认使用 Cycles CPU，传入 `--gpu` 后只使用 CUDA；T1 重渲和四机位轮廓都关闭 Cycles 降噪。参考帧由 Blender 4.5.3 渲染。实际测量入口为 phoenix_engine.py。

自动听评直接读取参测者在 `delivery.json` 中填写的 `sources`。亦可通过 `--audio-layout /path/to/audio-layout.json` 显式提供外源录音清单。

原音效评审材料的路径别名可用以下命令准备，提示词本身不改：

```bash
python tasks/multiview_animation_and_foley/tests/phoenix_engine.py prepare-audio --submission /path/to/output --layout /path/to/audio-layout.json --output /path/to/new-audio-review --ffmpeg /path/to/ffmpeg
```

layout填写实际mix、全部stems、全部sources。WAV按原字节复制，FLAC混音与分轨无损解码为PCM WAV，并保留采样率和声道。结构模板在schemas/audio-layout.template.json。音效原始评审结构见schemas/audio-review.schema.json与audio-review.template.json。

统一review.json外层为task_id=multiview_animation_and_foley、requested_model=gemini-helium、reviewer_identity、submission_files_sha256、payload。submission_files_sha256为全部交付文件的相对路径及SHA256；payload.audio_review放原生音效评审对象，其requested_model同样为gemini-helium。

本目录包含评测所需的参考数据与音效提示词配置。MANIFEST.json记录当前评测文件哈希及原ZIP哈希。评测固定参考前景区域计算 SSIM，F1 仅作诊断。

音效未完成时总分为null，客观分数单列。工程搬迁重开、重渲染、素材许可与混音/分轨重构单独检查。tests/不得挂载给求解器。


Layer 0硬门控

先检查交付边界、必需文件、结构与媒体规格；声音任务用FFmpeg完整解码，确认样本有限且至少有非零样本，不设置响度阈值。手册任务不要求音频门控。

确定的提交底线失败返回status=hard_gate_failed、compliance_multiplier=0、score=0。工具缺失/超时和评测器错误不记候选0分；未核验门控或未完成感知评审时score=null。components、observed_subtotal与raw_score保留质量指标，只有所有必需门控已确认通过、质量项齐全时才能score_complete。passed始终为null，不设整题Pass门槛。

需要原生重开/重渲、工程可编辑性、分轨重构或运行完整性证据的具体项目列于hard-gates.json。由独立检查者实际验收后通过--gate-review传入gate-review.schema.json规定的报告。报告须绑定当前交付全部文件哈希，并给出检查者、含时区时间、每项pass/fail/not_checked及实际证据工件；确认pass/fail的证据文件相对报告目录保存，SHA256须可核对。模板是未检查状态，不能直接作为通过报告。未提供的项目保持pending。

工具超时用--tool-timeout设置（默认120秒）；基础设施故障最多重试3次，可用--infrastructure-attempts设为1–3。Linux 环境下以--evaluator-timeout设置整次评测上限（默认1800秒），超时属于infrastructure_error。非 Linux 主机仅保留逐工具超时，不作为规范计时环境。

独立验收者可用以下命令绑定实际日志与交付哈希。确认无损总混音和全部分轨同起点、同采样网格时，在命令末尾添加 `--measure-stems`，并将 `stems_reconstruct_mix` 保持为未检查、证据为空。工具通过 FFprobe、FFmpeg 和 NumPy 测量误差，在验收报告旁生成 `.stems.json` 并绑定哈希。需按说明错位对齐的工程应独立对齐后按同一规则记录证据。其余项目仍须另行验收。

```bash
python tasks/multiview_animation_and_foley/tests/prepare_gate_review.py --submission /path/to/output --observations /path/to/evidence/observations.json --inspector "independent inspector" --output /path/to/evidence/gate-review.json
```

observations.json包含gates数组，每项沿用模板的id/status/reason/evidence。evidence填实际artifact_path与description，由工具计算SHA256。随后评测入口加--gate-review /path/to/evidence/gate-review.json。完整视频解码需提供完整FFmpeg解码日志。Blender 工程验收通过时须引用当前测量产生的 `scene-export-consistency.json`，并查看对应的 `replay-comparisons/` 并排图。
