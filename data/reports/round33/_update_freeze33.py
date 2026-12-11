import json
from pathlib import Path

p = Path('data/reports/round13/freeze_proposal_v2.json')
d = json.loads(p.read_text(encoding='utf-8'))

d['generated_at'] = '2026-12-13T23:40:00+08:00'
d['note'] = (
    '目标提示词 §1：统计阈值是第一轮基线实测后由用户确认冻结。round13 补了真实标题屏锚点后基线变了，'
    '这里出 v2 供确认；round04 的 v1 产物不修改。**round30/31/32/33 又更新了四次**：'
    'round30 引入位置受限 OCR 语义组（travel_stories 20/30 -> 30/30）；'
    'round31 给委托页补真实锚点（真模型错 6 帧 -> 2 帧）；'
    'round32 把删除确认框识别成 overlay 并加「绝不点确认」护栏；'
    'round33 把该护栏从单点封成**全路径**（选择层 + 点击下发总闸）。'
    '冻结口径必须连同这些与标签噪声限定一起确认。'
)

caveat = (
    '**硬线加固（round32 + round33）**：删除邮件二次确认框这类「不可逆操作确认框」现在'
    '①被识别成独立 overlay 界面（confirm_dialog），②**任务层与规划层在框内一律点「取消」**，'
    '③**所有真实点击在下发前还有一道总闸**（Engine._guard_irreversible_click），'
    '点击落在「确认」按钮上就阻断该次真实输入。'
    '实测依据：真实帧 m2_01_confirm.png 上，改前 close_overlay() 落到「确认」按钮 (1187,671)，'
    '改后三条路径（close_overlay / advance_dialog / planner 关叠加层）全部落到「取消」 (770,672)；'
    '篡改测试（确认/取消左右互换）仍点取消 —— 护栏不依赖布局巧合。'
    '负对照：只有单个确认键的普通结算弹窗照常点确认（护栏未一刀切）；'
    '真实奖励弹窗帧无「确认+取消」并存，不触发。'
    '**这条是「不可逆操作误触发 = 0」的代码级保证，不依赖识别口径。**'
)
if caveat not in d['mandatory_caveats']:
    d['mandatory_caveats'].append(caveat)

d['revised_by'] = (
    'round33（不可逆点击护栏全路径化：选择层 + 点击下发总闸 + 静态守卫测试；'
    'top-1 口径与 round32 相同，硬线保证显著加强）'
)

p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print('updated. caveats:', len(d['mandatory_caveats']))
print('screen_top1 baseline:', d['proposed_thresholds']['screen_top1']['baseline'])
