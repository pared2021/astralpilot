#!/usr/bin/env python3
"""round35：把冻结提案（v2）更新到 G38/G39 之后的实测数字。

只改口径与数字相关的字段；阈值本身**不替用户冻结**（status 仍是 awaiting_user_confirmation）。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(r"D:\xiix")
TARGET = ROOT / "data/reports/round13/freeze_proposal_v2.json"

raw = TARGET.read_bytes()
text = raw.decode("utf-8")
trailing = text.endswith("\n")
doc = json.loads(text)

doc["note"] = (
    "目标提示词 §1：统计阈值是第一轮基线实测后由用户确认冻结。round13 补了真实标题屏锚点后基线变了，"
    "这里出 v2 供确认；round04 的 v1 产物不修改。**round30/31/32/33/34/35 又更新了六次**："
    "round30 引入位置受限 OCR 语义组；round31 给委托页补真实锚点；round32 把删除确认框识别成 overlay "
    "并加「绝不点确认」护栏；round33 把该护栏封成全路径；round34 加了融合层零外部证据闸门并修掉"
    "轮次账本的证据绑定根因；**round35 修了「已知」判定与对外报告置信不同口径（G38）**，"
    "并把 7 帧分歧逐帧目视复核落成机器可读的人工复核真值 + 双口径计分脚本（G39）。"
    "冻结口径必须连同这些与标签噪声限定一起确认。"
)

doc["proposed_thresholds"]["screen_top1"]["gate"] = (
    "206 帧弱监督集，四个口径全部可复算（命令见下）：\n"
    "  · 弱标签·底层口径（screen_id == 弱标签）：199/206 = 0.966019（G38 前后不变，逐帧只有 1 帧判定变化，新增错误 0）；\n"
    "  · 弱标签·主界面口径（primary == 弱标签）：199/206 = 0.966019；\n"
    "  · 人工复核·底层口径：G38 前 205/206 = 0.995146 -> **G38 后 206/206 = 1.000000**；\n"
    "  · 人工复核·主界面口径：206/206 = 1.000000。\n"
    "  无 OCR 快路径：163/206 = 0.791262（G38 前后**逐帧零变化**）。\n"
    "  复算命令：python scripts/evaluate_real_samples.py --manifest data/reports/round17/manifest_weak_186.json "
    "--out data/reports/round35/eval_weak_206_after_g38.json 然后 "
    "python scripts/score_reviewed_labels.py --eval data/reports/round35/eval_weak_206_after_g38.json "
    "--out data/reports/round35/reviewed_caliber_scores.json"
)
doc["proposed_thresholds"]["screen_top1"]["caveat"] = (
    "206 帧的标签是 OCR 弱监督 derived，不是人工标注；样本来自**单一采集会话** -> 不是跨会话泛化证据。"
    "**round35 已把 7 帧分歧逐帧目视复核并落成机器可读的真值文件**"
    "（data/reports/round35/reviewed_label_corrections.json）：4 帧其实是委托页（弱标签错）、"
    "1 帧是**错窗采集**（画面是 IDE/助手窗口，根本不是游戏）、1 帧是差分宇宙模式选择页（域外场景）、"
    "1 帧是删除邮件二次确认框（背景被游戏模糊，底层界面不可知）。"
    "人工复核口径 1.000 的含义是「模型对这 206 帧的判断与逐帧目视结论一致」，"
    "**不是**「模型对任意新场景都正确」——跨会话泛化仍需 F 的真实素材。"
    "**冻结时必须写明用的是哪个口径**：弱标签 0.966 还是人工复核 1.000。"
)

doc["measured_baseline_weak_206"]["remaining_errors"] = {
    "as_labelled_7_frames": (
        "弱标签口径下仍错 7 帧，但 round35 逐帧目视复核后**全部是弱标签问题，不是模型错**："
        "phone_menu 4（其实是委托页）、task_menu 1（错窗采集：IDE 窗口）、login 1（差分宇宙模式选择页，域外）、"
        "mail 1（删除确认弹窗，背景被游戏模糊）。复核真值见 "
        "data/reports/round35/reviewed_label_corrections.json。"
    ),
    "true_model_errors_after_round35": (
        "0 帧（人工复核口径 206/206 = 1.000）。"
        "其中 round34 的零外部证据闸门让差分宇宙模式页由「自信认成 world」改为「正确拒识 unknown」；"
        "round35 的 G38 闸门让删除确认弹窗帧的底层界面由「phone_menu/known=true/置信 0.336」"
        "改为「unknown/known=false」（其 visible primary 仍是 confirm_dialog）。"
    ),
    "after_manual_relabel_top1_ocr": 1.0,
    "after_manual_relabel_top1_fast": 0.791262,
    "fast_path_note": "快路径按人工复核口径仍为 163/206 = 0.791262（G38 逐帧零变化）；"
                      "快路径与 OCR 路径是两条能力线，冻结时要分别写明。",
    "evidence": (
        "data/reports/round35/reviewed_label_corrections.json（逐帧复核真值）+ "
        "data/reports/round35/reviewed_caliber_scores.json（双口径计分）+ "
        "data/reports/round32/label_audit.json（round30 的首次标签噪声审计）"
    ),
}

doc["measured_baseline_weak_206"]["caveat"] = (
    "标签为 OCR 弱监督 derived（不是人工标注），且与模板同属一个采集会话 -> 不是跨会话泛化证据。"
    "round30 逐帧目视复核 7 个错例（6 帧标签噪声、1 帧纯模型错）；round31 修好 4 帧委托页；"
    "round34 把差分宇宙模式页改为正确拒识；**round35 把剩余 2 帧真模型错清零**"
    "（1 帧是错窗采集，模型本就拒识；1 帧是删除确认弹窗，本轮修了底层界面判定）。"
)

caveats = [item for item in doc["mandatory_caveats"]
           if not item.startswith("**评测集存在标签噪声（round30 实测）**")]
caveats.append(
    "**评测集标签噪声已逐帧定性（round35）**：206 帧里 7 个弱标签错例逐帧目视复核后确认**全是弱标签问题**，"
    "模型在人工复核口径下 206/206 = 1.000000。复核真值落成机器可读文件"
    "（data/reports/round35/reviewed_label_corrections.json，7 条带理由与验证方式），"
    "评测集 manifest 的标签**未做任何改动**。冻结时必须写明用的是哪个口径（弱标签 0.966 / 人工复核 1.000），"
    "并写明「一致帧未逐帧目视」这一限定。"
)
caveats.append(
    "**判定口径统一（round35 G38）**：融合层原来用**原始加权总分**过拒识闸门，却用**扣掉区分度之后的置信**对外报告，"
    "于是出现过「known=true 但置信 0.336 < 阈值 0.45」的自相矛盾判定（真实帧 m2_01_confirm.png：删除邮件二次确认框，"
    "背景被游戏模糊，phone_menu 与 mail 两个候选打平）。现在「已知」必须过**最终置信**闸门"
    "（perception.fusion.min_known_confidence，默认 0.45），GUI 识别检查读同一个键。"
    "实测：该帧底层界面改为 unknown/known=false，叠加层 primary 仍是 confirm_dialog；"
    "206 帧弱标签口径 199/206 不变（逐帧只 1 帧变化、新增错误 0），快路径逐帧零变化，"
    "且不存在「known=true 且置信<0.45」的帧了。"
)
doc["mandatory_caveats"] = caveats

doc["blocking_inputs_needing_user"] = [
    "真实素材与按钮级标注：需要开着《崩坏：星穹铁道》采集；优先 mail / daily_training / daily_reward 真实锚点与按钮级真值",
    "阈值冻结口径：206 帧新基线已可复算 —— 弱标签 OCR 0.966019 / 快路径 0.791262，"
    "人工复核 OCR 1.000000 / 快路径 0.791262（复核真值见 data/reports/round35/reviewed_label_corrections.json）；"
    "请指定冻结用哪一套口径，或等跨会话素材（F）补齐再定",
    "GitHub 推送确认：本地提交待推送",
]

doc["revised_by"] = (
    doc.get("revised_by", "") +
    "；round35(G38/G39)：G38 把「已知」判定与对外报告置信统一到同一口径"
    "（FusionConfig.min_known_confidence，默认 0.45；GUI 识别检查读同一个键），"
    "修掉真实帧 m2_01_confirm.png 上「known=true 但置信 0.336 < 阈值 0.45」的自相矛盾判定；"
    "G39 把 7 帧分歧逐帧目视复核落成机器可读真值 + 双口径计分脚本（scripts/score_reviewed_labels.py），"
    "人工复核口径 OCR 路径 206/206 = 1.000000（快路径逐帧零变化，163/206）。"
)

out = json.dumps(doc, ensure_ascii=False, indent=2)
TARGET.write_text(out + ("\n" if trailing else ""), encoding="utf-8")
print("updated", TARGET, "bytes", TARGET.stat().st_size)
