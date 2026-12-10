# round10 方案（Plan 闸门记录）

## 方向来源

round09 收尾后的候选里，**F 真实素材采集**需要用户配合；而"到底缺多少素材、缺的是截图
还是标签"这个问题**可以自己查清**。本轮做两件事：
① 把仓库里的真实素材彻底盘点一遍（含"是不是合成渲染"的甄别）；
② 顺着盘点发现的问题，修掉一个**当前代码里仍然存在**的口径 bug。

## 一句话登记

- 假设：真实素材可能早就躺在仓库里，只是没被识别/没被用上；盘点能把"用户要采多少"
  变成具体数字；同时，盘点过程会暴露语料与流程的缺陷。
- 最小功能：真实素材盘点（来源 + 训练污染 + 16:9 + 可用性）＋"抓错窗口"失败模式取证
  ＋融合层置信度封顶修复与回归。
- 原始材料：`data/{real_frames,real_captures,user_provided_real,user_screenshot_imports,
  template_validation,frames,dataset}`、`mockgame/{env,world}.py`、
  `astralpilot/cognition/state.py`、`scripts/capture_real_target.py`。
- 成功判据：
  1. 说清仓库里**真实游戏画面**有多少、哪些进过训练、哪些还没用上；
  2. 甄别"合成渲染"与"真实画面"，不把 mock 当真实；
  3. 取到"抓错窗口"失败模式的**证据**（报告里的窗口标题 vs 实际像素）；
  4. 修掉盘点中暴露的当前缺陷，并有回归测试；
  5. 全程 0 次真实键鼠输入。
- 失败判据：把合成渲染算进真实语料；把历史缺陷当当前缺陷报；
  只报告不修（或修了不复测）。
- 独立验证机制：盘点脚本（可复跑）；抓错窗口帧在**当前**管线上的实测判定；
  置信度边界回归测试；全量回归。

## 模块清单

| 模块 | 职责 | 新增/改动 |
|---|---|---|
| `data/reports/round10/_real_material_inventory.py` | 真实素材盘点（来源/污染/可用性） | 新增（报告脚本） |
| `data/reports/round10/_unused_clean_real_frames.py` | 找出"干净但没进冻结集"的帧 | 新增（报告脚本） |
| `data/reports/round10/_wrong_window_probe.py` | 抓错窗口帧在当前管线的判定取证 | 新增（报告脚本） |
| `astralpilot/cognition/state.py` | 置信度统一封顶到 [0,1] | 改动 |
| `tests/test_confidence_bounds.py` | 置信度边界回归（2 条） | 新增 |

## 依赖清单

**不新增任何运行时依赖**。

## 本轮验收清单

1. `python data/reports/round10/_real_material_inventory.py` → 真实素材盘点；
2. `python data/reports/round10/_wrong_window_probe.py` → 抓错窗口帧的当前判定；
3. `python -m pytest tests/test_confidence_bounds.py -q` → 2 passed；
4. `python -m pytest -q` → 退出码 0。

## 本轮明确不做

- 不采集真实素材（需用户配合）；不改阈值；不推 GitHub；
- 不把合成渲染帧纳入评测语料（会污染指标）。

## 十倍目标（只写不执行）

让语料**自带可信度元数据**：每一帧都记录"来源窗口标题 + 是否真实渲染 + 是否进过训练 +
sha256 + 标注人与标注依据"，于是任何评测都能自动区分"真语料/合成/污染/错窗"，
不必每次靠人肉目视复核——错窗帧这类失败模式也就再也不会悄悄进库。
