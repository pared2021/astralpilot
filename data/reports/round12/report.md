# round12 六节报告（2026-12-10）：帧级来源元数据（G5）

【本轮任务】

- 轮次：`round12`；方向：round11 收尾候选 **G5 帧级来源元数据**（不需要用户材料）。
- 本轮唯一功能：让语料的每一帧**自证来源**——除了已有的窗口标题、抓帧后端、sha256，
  再记录"这帧是否做过 mss ↔ PrintWindow 交叉校验""是否因不一致而被重抓过"。
- 假设：错窗/抓错帧这类失败模式，只有在**入库时**就被标记并可统计，才谈得上防；
  事后靠人眼看 13,461 张帧是不可持续的。
- 原始材料：`astralpilot/capture/window.py`、`scripts/capture_real_frame.py`。
- 成功判据：逐帧记录来源字段；既有字段不丢；回归测试锁住；全量回归退出码 0。
- 失败判据：只加字段不加测试；破坏既有 manifest 字段。
- 独立验证机制：单元测试 + 全量回归。
- 本轮明确不做：不采集真实素材；不改阈值；不推 GitHub；不改识别算法。

【步骤1：编码实现】

```text
astralpilot/capture/window.py
  WindowCapture 暴露 last_cross_checked / last_regrabbed：
  本帧是否做过交叉校验、是否因不一致而用 PrintWindow 重抓
scripts/capture_real_frame.py
  save_capture() 新增 cross_checked / regrabbed 两个字段并写进 manifest 记录
  capture_window() 把当帧的交叉校验状态透传给 save_capture
tests/test_capture_contamination_guard.py
  新增 test_manifest_records_cross_check_provenance
```

- 依赖：**新增运行时依赖 0 个**。
- 完成后语料每帧的来源字段：`source_kind` / `window_title` / `backend` / `sha256` /
  `cross_checked` / `regrabbed` / `input_controller_created` / `keyboard_mouse_input_sent`。

【步骤2：运行验证】

- `python -m pytest tests/test_capture_contamination_guard.py -q` → **5 passed**
  （闸门三条件、真实错窗帧被拒、交叉校验本帧重抓、来源字段入 manifest、manifest 必带来源与 sha256）。
- `python -m pytest -q` → 见状态文件里的实测数字。

【步骤3：结果自评】

- 达成的：语料现在能自证来源；"被抓错窗口的帧"在库里有标记、可统计、可复核。
- 没达成的：**还没有"这是不是游戏画面"的像素级判定**（需要真实素材 → F）；
  也还没有"标注人与标注依据"字段（标注环节还没开始）。
- 自评：本轮是把"十倍目标"往前推了一格，属于基础设施收口，不产生新的识别能力。

【步骤4：修正迭代】

1. 第一次插入帧级标记时，补丁把属性写到了类体注释之后、`def open` 之前且缺换行 → 语法错误。
   改用"读取原文片段再原位插入"的方式重做，并立刻跑 ruff + 采集测试确认。
2. 既有 manifest 字段（`window_title` / `backend` / `sha256`）一个没丢，新增字段是追加而非替换。

【本轮最终结果】

- 状态：**corpus_provenance_recorded**（语料逐帧自带来源证据）。
- 安全口径不变：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 已知限制：
  1. 仍无像素级"这是不是游戏"判定（需真实素材，F）；
  2. 还没有标注人/标注依据字段（等 F 的标注环节）；
  3. 轮次审计的失败轮次仍是 2（见 round11 记录，合法漂移，未掩盖）；
  4. 阈值冻结口径仍待用户确认。
- 下一轮候选：
  - **F 真实素材采集**（**需要用户开着游戏配合**：采集链路已具备交叉校验 + 三重入库闸门 + 逐帧来源元数据，
    可以放心采；按 `scripts/plan_real_capture.py` 生成的清单走）；
  - **D 四类任务接线**（第一屏「开始」升级为 dry-run 跑完整任务链并判定后置条件）；
  - **G6 标注环节的元数据**（标注人/依据写进 manifest，为 F 的标注流预留）。
- 恢复方式：`/goal resume`；恢复后第一动作 = 读 `data/reports/round12/round12_state.json`。
