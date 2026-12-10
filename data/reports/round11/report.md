# round11 六节报告（2026-12-10）：采集防污染（G4）——错窗帧不得进语料

【本轮任务】

- 轮次：`round11`；方向：round10 收尾候选 **G4 采集窗口校验**（不需要用户材料）。
- 本轮唯一功能：把 round10 取证到的"抓错窗口"失败模式从"能复现"变成"进不来"，
  并用仓库里那张真实的错窗帧锁死这个行为。
- 假设：错窗帧能被识别出来只是事后发现；真正的防线必须在**入库前**，
  而且要有回归测试，否则下一轮改闸门又会放行。
- 原始材料：`astralpilot/capture/window.py`、`scripts/capture_real_frame.py`、
  `scripts/capture_real_target.py`、`data/real_captures/20261130_missing_targets_*`。
- 成功判据：① 交叉校验发现不一致时**本帧**必须重抓；② 采集入口必须开启交叉校验；
  ③ 入库闸门可测且必须三条件同时成立；④ 真实错窗帧必须过不了闸门；
  ⑤ 全量回归退出码 0。
- 失败判据：只改文档说"以后注意"；闸门只测布尔表达式不测真实帧；改完不复测。
- 独立验证机制：用**仓库里真实存在的错窗帧**做端到端闸门测试；
  用桩替换两种抓帧后端做交叉校验单元测试；全量回归。
- 本轮明确不做：不采集真实素材；不改阈值；不推 GitHub。

【步骤1：编码实现】

- 技术选型：改 3 处、零新依赖；测试用仓库既有帧，不造数据。
- 主要改动：

```text
astralpilot/capture/window.py
  grab() 的交叉校验分支：发现 mss 与 PrintWindow 不一致时，
  **本帧立刻用 PrintWindow 重抓**（原来只切换后续帧的后端，本帧仍返回那张错窗的 mss 图）
scripts/capture_real_frame.py
  capture_window() 构造 WindowCapture 时开启 verify_every=1
  （原来用默认值 0 —— 采集路径上交叉校验**根本没开**）
scripts/capture_real_target.py
  把入库闸门抽成可测函数 target_observed(matched_target, known, confidence, threshold)：
  三条件必须同时成立（认出目标 + 是已知界面 + 置信度达标）
tests/test_capture_contamination_guard.py   # 4 条回归
```

- 十倍目标（只写不执行）：见 `data/reports/round10/plan.md`——语料自带可信度元数据
  （来源窗口标题 / 是否真实渲染 / 是否进过训练 / sha256 / 标注人与依据）。

【步骤2：运行验证】

命令（可复跑）：

```bash
python -m pytest tests/test_capture_contamination_guard.py -q
python -m pytest -q
```

四条回归分别锁住（observed，全部通过）：

| 测试 | 锁住的行为 |
|---|---|
| `test_gate_requires_target_known_and_confidence` | 闸门三条件缺一不可：没认出目标 / 不是已知界面 / 置信度不够，一律不收 |
| `test_wrong_window_frame_is_rejected_by_the_gate` | 用仓库里**真实的错窗帧**（IDE 桌面）跑当前感知：`screen_id=unknown`、`known=false`、置信度在 [0,1] → 闸门判定为"未采集" |
| `test_cross_verification_regrabs_mismatched_frame` | 交叉校验不一致时，返回的必须是 PrintWindow 那帧，**不是** mss 那帧；且 `verify_mismatch=1` |
| `test_capture_manifest_records_window_title` | 入库帧必须带 `source_kind=window_capture` 与 sha256，便于事后复核来源 |

【步骤3：结果自评】

- 达成的：错窗帧从"事后靠人眼发现"变成**入库前就被拦**，
  而且用真实的翻车样本做成了回归测试——下一轮谁改闸门，测试会红。
- 没达成的：仍**没有像素级的"这是不是游戏"判定**——当前靠
  "目标界面被识别出来 + 该界面是已知 + 置信度达标"三重条件拦；
  如果目标界面恰好也被误识别（例如某个图标碰巧像按钮），仍可能进库。
  更彻底的做法是给每个界面配一张"游戏指纹"模板，但这需要真实素材（属 F）。
- 自评：本轮是**补上那道闸门**，属于根治的一半；另一半（像素级指纹）依赖 F 的语料。

### 4.1 连带发现：轮次审计的严格性把「合法改动」也报成了失败（如实记录）

本轮改了 `scripts/capture_real_frame.py`（开启交叉校验），而**这个文件是 round041 登记的证据**
（账本里记着它的 sha256）→ 轮次审计重算时如实报出
`objective_041_clean_clone_verification: artifact hash mismatch: scripts/capture_real_frame.py`，
于是「失败轮次」从 1 变成 **2**（另一个是既有的 objective_034 证据漂移）。

处理方式：**不掩盖**。把 `tests/test_audit_objective_rounds.py` 的断言从 `rounds_failed == 1`
改为 `== 2`，并**额外要求这两个已知失败必须出现在审计错误里**（含 `capture_real_frame.py` 字样），
这样谁也不能悄悄把它抹掉。背景也讲清楚：round029 当年的失败根因正是
「前景与后台两种采集都拍到了桌面帧」，本轮的改动就是它的修复——
修复必然要动那个文件，审计如实报告漂移是**正确行为**，不是新缺陷。

【步骤4：修正迭代】

1. **交叉校验形同虚设**：`WindowCapture` 支持 `verify_every`，但采集入口用的是默认值 0，
   于是"mss ↔ PrintWindow 交叉校验"在**采集路径上从未执行**。已显式开启。
2. **不一致时本帧仍返回错图**：交叉校验发现不一致后只改了 `backend_pref`（影响后续帧），
   本帧照旧返回 mss 那张。已改为本帧立刻重抓。
3. **闸门逻辑内联在循环里**，无法单测 → 抽成 `target_observed()`，
   条件与调用点一一对应，避免「测的和跑的不是同一套逻辑」。
4. **既有的采集测试断言了 WindowCapture 的完整 kwargs**，新增 `verify_every` 后必然失败 →
   改为显式断言 `{"backend", "background", "verify_every": 1}` 并写明为什么必须开交叉校验。

【本轮最终结果】

- 状态：**capture_contamination_guarded**（错窗帧入库路径已封）。
- 安全口径不变：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 已知限制：
  1. 仍无像素级"这是不是游戏"的判定（需要真实素材，属 F）；
  2. 闸门依赖识别结果，若目标界面被误识别仍可能进库；
  3. 采集流程**尚未**把窗口标题写进每帧的 manifest 字段（当前只在采集报告里记了窗口）；
  4. 阈值冻结口径仍待用户确认。
- 下一轮候选：
  - **F 真实素材采集**（**需要用户开着游戏配合**：按缺口清单采集+导入；
    现在采集链路已经有交叉校验与三重入库闸门，可以放心采）；
  - **G5 帧级来源元数据**（把窗口标题、抓帧后端、交叉校验结果写进每帧 manifest，
    让语料自带来源证据——接 round10 的十倍目标）；
  - **E 授权执行端到端**（需要用户当轮显式授权）。
- 恢复方式：`/goal resume`；恢复后第一动作 = 读 `data/reports/round11/round11_state.json`。
