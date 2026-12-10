import json
from pathlib import Path

p = Path('data/reports/round13/freeze_proposal_v2.json')
d = json.loads(p.read_text(encoding='utf-8'))
audit = json.loads(Path('data/reports/round31/label_audit.json').read_text(encoding='utf-8'))

d['generated_at'] = '2026-12-13T21:20:00+08:00'
d['note'] = ('目标提示词 §1：统计阈值是第一轮基线实测后由用户确认冻结。round13 补了真实标题屏锚点后基线变了，'
              '这里出 v2 供确认；round04 的 v1 产物不修改。**round30/round31 又更新了两次基线**：'
              'round30 引入位置受限 OCR 语义组（travel_stories 20/30 -> 30/30），'
              'round31 给委托页补真实锚点（真模型错 6 帧 -> 2 帧），并把**标签噪声**查清了。'
              '冻结口径必须连同这两项和标签噪声限定一起确认。')

st = d['proposed_thresholds']['screen_top1']
st['baseline'] = 0.966
st['transition'] = 0.966
st['gate'] = ('206 帧弱监督集：OCR 路径 0.966（199/206，按弱标签）、**0.990（204/206，按人工复核标签）**；'
               '无 OCR 快路径 0.791（163/206）/ 0.816（168/206，人工复核标签）。'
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
w['ocr_path_top1'] = 0.966019
w['ocr_path_correct'] = 199
w['per_screen_ocr_path'] = {
    'daily_training': '35/35', 'dialog': '26/26', 'map': '22/22', 'esc_menu': '15/15',
    'travel_stories': '30/30', 'phone_menu': '47/51', 'mail': '13/14',
    'task_menu': '11/12', 'login': '0/1',
}
w['fast_path_top1'] = 0.791262
w['fast_path_correct'] = 163
w['why_this_is_the_honest_baseline'] = ('29 帧上 top-1=1.0 是小样本 + 同会话的乐观值；206 帧上 OCR 路径 0.966、'
    '纯模板快路径 0.791，才接近真实水平。**并且标签口径已按 round30/round31 复核过**：'
    '按弱标签 OCR 0.966 / 快路径 0.791；按人工复核标签 OCR 0.990 / 快路径 0.816。')
w['remaining_errors'] = {
    'as_labelled_7_frames': 'phone_menu 4（其实是委托页）、task_menu 1（桌面截图）、mail 1（删除弹窗）、login 1（活动登录页）',
    'true_model_errors_2_frames': 'frame_34_after_elevated_f.png（活动登录页判 world）、m2_01_confirm.png（删除确认弹窗判 world）',
    'after_manual_relabel_top1_ocr': 0.990291,
    'after_manual_relabel_top1_fast': 0.815534,
    'evidence': 'data/reports/round31/label_audit.json',
}
w['caveat'] = ('标签为 OCR 弱监督 derived（不是人工标注），且与模板同属一个采集会话 -> 不是跨会话泛化证据。'
                 'round30 逐帧目视复核 7 个错例（6 帧标签噪声、1 帧纯模型错）；round31 修好 4 帧委托页后，'
                 '真模型错只剩 2 帧。')

d['revised_by'] = ('round31（委托页补真实锚点 + 位置受限 OCR 组；真模型错 6 -> 2；'
                    'OCR 路径按弱标签 0.966、按人工复核标签 0.990）')

caveat = ('**评测集存在标签噪声（round30 实测）**：206 帧里 7 个错例逐帧目视复核后，6 帧是弱标签错而非模型错'
          '（4 帧是委托页、1 帧是桌面截图、1 帧是删除确认弹窗）。round31 已修好其中 4 帧委托页；'
          '人工复核标签口径下 OCR 路径 top-1 为 0.990（不是 1.0：活动登录页与删除弹窗 2 帧仍错）。'
          '冻结时必须写明用的是哪个口径。')
if caveat not in d['mandatory_caveats']:
    d['mandatory_caveats'].append(caveat)

d['blocking_inputs_needing_user'] = [
    '真实素材与按钮级标注：需要开着《崩坏：星穹铁道》采集；优先 mail / daily_training / daily_reward 真实锚点与按钮级真值',
    '阈值冻结口径：采纳 206 帧新基线（弱标签 OCR 0.966 / 快路径 0.791，或人工复核口径 OCR 0.990 / 快路径 0.816）还是等跨会话素材补齐再定',
    'GitHub 推送确认：本地提交待推送',
]

p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print('updated. screen_top1 baseline:', st['baseline'])
print('mandatory_caveats:', len(d['mandatory_caveats']))
print('weak baseline:', w['ocr_path_top1'], '| fast:', w['fast_path_top1'])