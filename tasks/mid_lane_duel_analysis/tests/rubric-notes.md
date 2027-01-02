# 战术大屏评测

分数计算见 `tests/rubric.yaml`。准备两路已核验的发放素材，评测端读取私有真值。

```sh
python tests/evaluator.py --submission /path/to/submission \
  --materials /path/to/trusted-materials --output /path/to/eval_result.json \
  --gate-review /path/to/gate-review.json
```

评分报告记录两人的承伤误差及档位、10 个同步点和 4 个声画节点的得分。可添加 `--render-output /path/to/dashboard.mp4` 保存评测器叠加字幕和亮框后的成片。

技术验收检查交付文件、编码与分辨率、完整解码、有限且非零的音轨以及可渲染的结构化字幕和亮框。用 `--gate-review` 提供可信运行记录绑定的诚信检查。缺少该检查时，报告仍记录代码分和原始总分，正式分数为待定。
