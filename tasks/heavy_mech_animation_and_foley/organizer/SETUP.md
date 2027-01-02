# 本地备料

只使用已获授权、本地已有的缓存。此任务不提供在线下载器。缓存根目录应含 materials/reference/I1.mp4、I2.mp4、I3.mp4（三者均位于 reference 下）及 ground_truth/reference_scene.blend、gt_anchors.json、T1.mp4（三者均位于 ground_truth 下）。用以下命令在独立的题目副本中装配。

```sh
python3 organizer/prepare.py --cache /path/to/local/cache --stage
```

省略 --stage 只做检查。脚本核验 materials.json 和 tests/GT_FREEZE.json，已有不同内容时拒绝覆盖。将 environment/materials 交给参测容器，只在评测端使用 tests/ground_truth。参考工程与无声目标片用于几何、物理、画面自检，不包含标准拟音。不得将缓存、真值或参测交付提交到 Git。
