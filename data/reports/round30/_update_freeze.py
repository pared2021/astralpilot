import json
from pathlib import Path

p = Path('data/reports/round13/freeze_proposal_v2.json')
d = json.loads(p.read_text(encoding='utf-8'))

d['generated_at'] = '2026-12-13T18:50:00+08:00'
d['status'] = 'awaiting_user_confirmation'
d['note'] = ('目标提示词 §1：统计阈值是第一轮基线实测后由用户确认冻结。round13 补了真实标题屏锚点后基线变了，'
             '这里出 v2 供确认；round04 的 v1 产物不修改。**round30 又更新了一次基线**（位置受限 OCR 语义组修好 '
             'travel_stories 10 帧）并**查清了评测集的标签噪声**，冻结口径必须连同这两项一起确认。')

# 提议阈值里的 screen_top1 段落整体重写
d['proposed_thresholds']['screen_top1'] = {
    'baseline': 0.966,
    'transition': 0.966,
    'target': 0.95,
    'gate': ('206 帧弱监督集：OCR 路径 0.966（199/206）、无 OCR 快路径 0.791（163/206）。'
             'round30 用『位置受限 OCR 语义组』修好 travel_stories 10 帧（20/30 -> 30/30），其余 8 个界面逐项不退化。'
             '剩余 7 个错例里 **6 帧是弱标签错**（4 帧其实是委托页、1 帧是桌面截图、1 帧是删除确认弹窗），'
             '人工复核标签后 top-1 为 0.971（不是 1.0：委托页 4 帧模型确实认不出）。'
             '到 0.95 已达成当前口径，但要跨会话泛化仍需 F 的真实素材。'),
    'caveat': ('206 帧的标签是 OCR 弱监督 derived，不是人工标注；样本来自单一采集会话。'
               '**round30 已逐帧目视复核了全部 7 个错例**，其中 6 帧属标签噪声（见 label_audit.json）。'
               '委托页(assign) 4 帧是**真模型错**，下一轮 G29 处理。'),
    'baseline_fast_path': 0.791,
}

w = d['measured_baseline_weak_206']
w['ocr_path_top1'] = 0.966019
w['ocr_path_correct'] = 199
w['per_screen_ocr_path'] = {
    'daily_training': '35/35',
    'dialog': '26/26',
    'map': '22/22',
    'esc_menu': '15/15',
    'travel_stories': '30/30',
    'phone_menu': '47/51',
    'mail': '13/14',
    'task_menu': '11/12',
    'login': '0/1',
}
w['why_this_is_the_honest_baseline'] = ('29 帧上 top-1=1.0 是小样本 + 同会话的乐观值；'
    '206 帧上 OCR 路径 0.966、纯模板快路径 0.791，才接近真实水平。'
    '**并且 206 帧的口径已按 round30 的标签审计复核过**：按弱标签 0.966，人工复核标签后 0.971。')
w['remaining_errors'] = {
    'label_noise_6_frames': ('4 帧其实是委托页(assign)、1 帧是桌面截图（非游戏画面，模型判 unknown 正确）、'
                              '1 帧是删除确认弹窗(popup) —— 弱标签把它们标成了 phone_menu / task_menu / mail'),
    'true_model_errors_6_frames': 'assign 4 帧判 main_menu；login 活动页 1 帧判 world；popup 1 帧判 world',
    'after_manual_relabel_top1': 0.970874,
    'evidence': 'data/reports/round30/label_audit.json',
}
w['caveat'] = ('标签为 OCR 弱监督 derived（不是人工标注），且与模板同属一个采集会话 -> 不是跨会话泛化证据。'
               'round30 已把 7 个错例逐帧目视复核：6 帧是弱标签错、只有 1 帧是纯模型错（委托页 4 帧另计）。')

d['revised_by'] = 'round30（位置受限 OCR 语义组修好 travel_stories 10 帧 + 标签噪声审计；OCR 路径 0.9175 -> 0.9660）'

d['mandatory_caveats'].append(
    '**评测集存在标签噪声（round30 实测）**：206 帧里 7 个错例逐帧目视复核后，6 帧是弱标签错而非模型错'
    '（4 帧其实是委托页、1 帧是桌面截图、1 帧是删除确认弹窗）。人工复核标签后 top-1 为 0.971，'
    '不是 1.0 —— 委托页 4 帧模型确实认不出。冻结时必须写明用的是哪个口径。')

d['blocking_inputs_needing_user'] = [
    '真实素材与按钮级标注：需要开着《崩坏：星穹铁道》采集；优先 mail / daily_training / daily_reward 真实锚点与按钮级真值',
    '阈值冻结口径：采纳 206 帧新基线（OCR 路径 0.966 / 快路径 0.791）与标签噪声限定，还是等跨会话素材补齐再定',
    'GitHub 推送确认：本地提交待推送',
]

p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print('updated freeze_proposal_v2.json')
print('screen_top1 baseline:', d['proposed_thresholds']['screen_top1']['baseline'])
print('ocr_path_top1:', d['measured_baseline_weak_206']['ocr_path_top1'])
print('caveats:', len(d['mandatory_caveats']))