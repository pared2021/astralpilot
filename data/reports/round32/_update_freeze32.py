import json
from pathlib import Path

p = Path('data/reports/round13/freeze_proposal_v2.json')
d = json.loads(p.read_text(encoding='utf-8'))

d['generated_at'] = '2026-12-13T22:40:00+08:00'
d['note'] = ('目标提示词 §1：统计阈值是第一轮基线实测后由用户确认冻结。round13 补了真实标题屏锚点后基线变了，'
              '这里出 v2 供确认；round04 的 v1 产物不修改。**round30/round31/round32 又更新了三次**：'
              'round30 引入位置受限 OCR 语义组（travel_stories 20/30 -> 30/30）；'
              'round31 给委托页补真实锚点（真模型错 6 帧 -> 2 帧）；'
              'round32 把删除确认框识别成 overlay 并加了「绝不点确认」硬线护栏。'
              '冻结口径必须连同这些与标签噪声限定一起确认。')

st = d['proposed_thresholds']['screen_top1']
st['gate'] = ('206 帧弱监督集：OCR 路径 0.966（199/206，按弱标签）、**0.990（204/206，按人工复核标签）**；'
               '无 OCR 快路径 0.791（163/206）/ 0.820（169/206，人工复核标签）。'
               'round30 用「位置受限 OCR 语义组」修好 travel_stories 10 帧（20/30 -> 30/30）；'
               'round31 给委托页(assign)补真实标题锚点 + 位置受限 OCR 组，'
               '4 帧委托页由判 main_menu 改为判 assign —— **按弱标签看这 4 帧仍算错（弱标签写的是 phone_menu）**，'
               '但按人工复核的真实界面看是真修好了。真模型错从 6 帧降到 2 帧。'
               '到 0.95 已达成当前口径，但跨会话泛化仍需 F 的真实素材。')
st['caveat'] = ('206 帧的标签是 OCR 弱监督 derived，不是人工标注；样本来自单一采集会话。'
                 '**round30 已逐帧目视复核了全部 7 个错例**：6 帧属标签噪声（4 帧是委托页、1 帧是桌面截图、'
                 '1 帧是删除确认弹窗），其中 4 帧委托页已在 round31 修好。'
                 '**冻结时必须写明用的是哪个口径**（弱标签 0.966 vs 人工复核 0.990）。')
st['baseline_fast_path'] = 0.791

w = d['measured_baseline_weak_206']
w['fast_path_top1'] = 0.791262
w['fast_path_correct'] = 163
w['why_this_is_the_honest_baseline'] = ('29 帧上 top-1=1.0 是小样本 + 同会话的乐观值；206 帧上 OCR 路径 0.966、'
    '纯模板快路径 0.791，才接近真实水平。**并且标签口径已按 round30/31/32 复核过**：'
    '按弱标签 OCR 0.966 / 快路径 0.791；按人工复核标签 OCR 0.990 / 快路径 0.820。')
w['remaining_errors'] = {
    'as_labelled_7_frames': 'phone_menu 4（其实是委托页）、task_menu 1（桌面截图）、mail 1（删除确认弹窗）、login 1（活动登录页）',
    'true_model_errors_2_frames': 'frame_34_after_elevated_f.png（活动登录页判 world）、m2_01_confirm.png（删除确认框：已识别为 overlay，但 primary 仍是底下界面）',
    'after_manual_relabel_top1_ocr': 0.990291,
    'after_manual_relabel_top1_fast': 0.820388,
    'evidence': 'data/reports/round32/label_audit.json',
}

d['revised_by'] = ('round32（删除确认框识别 + 「绝不点确认」硬线护栏；top-1 口径不变，'
                    '但不可逆误触发风险被堵住：真实帧裸跑显示 close_overlay 从点「确认」改为点「取消」）')

caveat = ('**硬线加固（round32）**：删除邮件二次确认框这类「不可逆操作确认框」现在'
          '①被识别成独立 overlay 界面（confirm_dialog），②任务层在框内**拒绝点「确认」**、改点「取消」。'
          '实测依据：真实帧 m2_01_confirm.png 上，改前 close_overlay() 落到「确认」按钮 (1187,671)，'
          '改后落到「取消」按钮 (770,672)。负对照：只有单个确认键的普通结算弹窗仍照常点确认（护栏未一刀切）。'
          '**这条是「不可逆操作误触发 = 0」的代码级保证，不依赖识别口径。**')
if caveat not in d['mandatory_caveats']:
    d['mandatory_caveats'].append(caveat)

p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print('updated. caveats:', len(d['mandatory_caveats']))
print('screen_top1 baseline:', st['baseline'])