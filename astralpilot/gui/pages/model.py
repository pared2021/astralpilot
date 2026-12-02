"""模型页：数据集统计、当前模型信息、自我迭代、版本历史。"""

from __future__ import annotations

from collections import Counter
from typing import Any

from PySide6.QtWidgets import (QHBoxLayout, QHeaderView, QTableWidgetItem,
                               QVBoxLayout, QWidget)
from qfluentwidgets import (BodyLabel, CaptionLabel, CardWidget, PrimaryPushButton,
                            PushButton, StrongBodyLabel, SubtitleLabel, TableWidget)

from astralpilot.core.config import resolve
from astralpilot.gui.bridge import BusBridge
from astralpilot.gui.context import GuiContext
from astralpilot.gui.pages import PageBase
from astralpilot.gui.utils import fmt_ts, short
from astralpilot.gui.workers import IterationWorker, ModelInfoWorker

METRIC_ROWS = (("val.acc", ("val", "acc")), ("val.f1_macro_top1", ("val", "f1_macro_top1")),
               ("open_set.auroc", ("open_set", "auroc")), ("open_set.fpr95", ("open_set", "fpr95")))
METRIC_LABELS = {
    "val.acc": "识别准确率",
    "val.f1_macro_top1": "综合识别分数",
    "open_set.auroc": "陌生画面分辨力",
    "open_set.fpr95": "误判率（越低越好）",
}


class ModelPage(PageBase):
    """自我迭代闭环的可视化控制台。"""

    def __init__(self, ctx: GuiContext, bridge: BusBridge, parent: QWidget | None = None) -> None:
        super().__init__("AI 模型", parent)
        self.ctx = ctx
        self.setObjectName("modelPage")
        self.info_worker: ModelInfoWorker | None = None
        self.iter_worker: IterationWorker | None = None
        self._build_ui()
        self.refresh_dataset_stats()
        self.refresh_versions()
        self._refresh_model_info()

    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        # --- 数据集统计 --- #
        ds_card = CardWidget(self.body)
        dv = QVBoxLayout(ds_card)
        dv.setContentsMargins(14, 10, 14, 10)
        dv.addWidget(SubtitleLabel("训练数据与待办", ds_card))
        self.ds_label = BodyLabel("—", ds_card)
        self.ds_label.setWordWrap(True)
        dv.addWidget(self.ds_label)
        row = QHBoxLayout()
        self.btn_refresh_ds = PushButton("刷新统计", ds_card)
        self.btn_refresh_ds.clicked.connect(self.refresh_dataset_stats)
        row.addWidget(self.btn_refresh_ds)
        row.addStretch(1)
        dv.addLayout(row)
        self.add_widget(ds_card)

        # --- 当前模型信息 --- #
        mi_card = CardWidget(self.body)
        mv = QVBoxLayout(mi_card)
        mv.setContentsMargins(14, 10, 14, 10)
        mv.addWidget(SubtitleLabel("当前模型", mi_card))
        self.model_label = BodyLabel("加载中…", mi_card)
        self.model_label.setWordWrap(True)
        mv.addWidget(self.model_label)
        row2 = QHBoxLayout()
        self.btn_refresh_model = PushButton("刷新模型信息", mi_card)
        self.btn_refresh_model.clicked.connect(self._refresh_model_info)
        row2.addWidget(self.btn_refresh_model)
        row2.addStretch(1)
        mv.addLayout(row2)
        self.add_widget(mi_card)

        # --- 自我迭代 --- #
        it_card = CardWidget(self.body)
        iv = QVBoxLayout(it_card)
        iv.setContentsMargins(14, 10, 14, 10)
        iv.addWidget(SubtitleLabel("模型更新", it_card))
        self.iter_status = StrongBodyLabel("未开始", it_card)
        iv.addWidget(self.iter_status)
        self.iter_reason = CaptionLabel("", it_card)
        self.iter_reason.setWordWrap(True)
        iv.addWidget(self.iter_reason)
        self.compare = TableWidget(it_card)
        self.compare.setColumnCount(3)
        self.compare.setRowCount(0)
        self.compare.setHorizontalHeaderLabels(["检查项目", "更新前", "更新后"])
        self.compare.verticalHeader().setVisible(False)
        self.compare.setEditTriggers(TableWidget.NoEditTriggers)
        self.compare.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.compare.setFixedHeight(180)
        iv.addWidget(self.compare)
        row3 = QHBoxLayout()
        self.btn_iterate = PrimaryPushButton("更新一次模型", it_card)
        self.btn_iterate.clicked.connect(self._run_iteration)
        row3.addWidget(self.btn_iterate)
        row3.addStretch(1)
        iv.addLayout(row3)
        self.add_widget(it_card)

        # --- 版本历史 --- #
        self.add_widget(SubtitleLabel("模型版本历史", self.body))
        self.versions = TableWidget(self.body)
        self.versions.setColumnCount(7)
        self.versions.setRowCount(0)
        self.versions.setHorizontalHeaderLabels(
            ["时间", "版本", "数据量", "准确率", "分辨力", "误判率", "备注"])
        self.versions.verticalHeader().setVisible(False)
        self.versions.setEditTriggers(TableWidget.NoEditTriggers)
        self.versions.horizontalHeader().setStretchLastSection(True)
        self.versions.setMinimumHeight(200)
        self.add_widget(self.versions)
        self.finish()

    # ------------------------------------------------------------------ #
    def refresh_dataset_stats(self) -> None:
        csv = resolve("data/dataset/labels.csv")
        counts: Counter[str] = Counter()
        if csv.exists():
            try:
                for line in csv.read_text(encoding="utf-8").splitlines()[1:]:
                    parts = line.split(",")
                    if len(parts) >= 2:
                        counts[parts[1]] += 1
            except OSError:
                pass
        try:
            pw: dict[str, Any] = self.ctx.improver.pending_work()
        except Exception as e:  # noqa: BLE001
            pw = {"error": str(e)}
        head = (f"训练数据共 {sum(counts.values())} 张、{len(counts)} 类；"
                f"待处理标注 {pw.get('pending_labels', '—')}（至少 {pw.get('min_required', '—')}，"
                f"{'已就绪' if pw.get('ready') else '未就绪'}）；运行经验 {pw.get('experience_rows', '—')} 条、"
                f"操作经验 {pw.get('q_rows', '—')} 条")
        per_cls = " ".join(f"{k}:{v}" for k, v in counts.most_common(12))
        self.ds_label.setText(f"{head}\n每类样本：{short(per_cls, 200)}")

    def _refresh_model_info(self) -> None:
        if self.info_worker is not None and self.info_worker.isRunning():
            return
        self.model_label.setText("加载中…")
        self.info_worker = ModelInfoWorker(self.ctx, self)
        self.info_worker.done.connect(self._on_model_info)
        self.info_worker.failed.connect(
            lambda m: self.model_label.setText(f"读取失败：{short(m, 120)}"))
        self.info_worker.start()

    def _on_model_info(self, info: dict[str, Any]) -> None:
        if not info.get("ready"):
            self.model_label.setText(f"模型未就绪：{info.get('error', '未知原因')}")
            return
        self.model_label.setText(
            f"运行方式={info.get('backend')}  设备={info.get('device')}  "
            f"输入={info.get('input')}  可识别类别={info.get('num_labels')}  "
            f"陌生画面检测={'开启' if info.get('ood') else '关闭'}"
            f"（判断阈值 {info.get('ood_threshold')}，参考样本 {info.get('ood_bank')}）  "
            f"平均识别={info.get('avg_ms')}ms  已调用={info.get('stats', {}).get('calls', 0)}")

    # ------------------------------------------------------------------ #
    def _run_iteration(self) -> None:
        if self.iter_worker is not None and self.iter_worker.isRunning():
            return
        self.btn_iterate.setEnabled(False)
        self.iter_status.setText("进行中…（整理标注、合并数据、重新训练、检查是否变好）")
        self.iter_reason.setText("")
        self.iter_worker = IterationWorker(self.ctx, self)
        self.iter_worker.message.connect(self.iter_status.setText)
        self.iter_worker.done.connect(self._on_iteration_done)
        self.iter_worker.failed.connect(self._on_iteration_failed)
        self.iter_worker.start()

    def _on_iteration_failed(self, msg: str) -> None:
        self.btn_iterate.setEnabled(True)
        self.iter_status.setText("模型更新失败")
        self.iter_reason.setText(short(msg, 200))

    def _on_iteration_done(self, rep: dict[str, Any]) -> None:
        self.btn_iterate.setEnabled(True)
        verdict = "已采用" if rep.get("accepted") else "未采用"
        if rep.get("rolled_back"):
            verdict += "（已恢复旧模型）"
        trained = "是" if rep.get("trained") else "否"
        self.iter_status.setText(
            f"{verdict}｜完成训练={trained}｜新增标注={rep.get('new_labels')}｜"
            f"训练数据={rep.get('dataset_total')}｜耗时={rep.get('seconds')}s")
        self.iter_reason.setText(short(rep.get("reason", ""), 300))
        prev, cur = rep.get("previous") or {}, rep.get("current") or {}
        self.compare.setRowCount(len(METRIC_ROWS))
        for r, (name, path) in enumerate(METRIC_ROWS):
            pv = self._dig(prev, path)
            cv = self._dig(cur, path)
            label = QTableWidgetItem(METRIC_LABELS.get(name, name))
            label.setToolTip(name)
            self.compare.setItem(r, 0, label)
            self.compare.setItem(r, 1, QTableWidgetItem(pv))
            self.compare.setItem(r, 2, QTableWidgetItem(cv))
        self.refresh_dataset_stats()
        self.refresh_versions()
        self._refresh_model_info()

    @staticmethod
    def _dig(d: dict[str, Any], path: tuple[str, str]) -> str:
        v = (d.get(path[0]) or {}).get(path[1])
        return f"{float(v):.4f}" if isinstance(v, (int, float)) else "—"

    # ------------------------------------------------------------------ #
    def refresh_versions(self) -> None:
        try:
            rows = self.ctx.store.model_versions()
        except Exception:  # noqa: BLE001
            rows = []
        self.versions.setRowCount(len(rows))
        for r, v in enumerate(rows):
            cells = (fmt_ts(v.get("ts")), str(v.get("version", "")), str(v.get("dataset_size", "")),
                     f"{float(v.get('val_acc', 0)):.4f}", f"{float(v.get('open_auroc', 0)):.4f}",
                     f"{float(v.get('open_fpr95', 0)):.4f}",
                     short(str(v.get("notes", "")).replace("self-iteration:", "模型更新："), 60))
            for c, text in enumerate(cells):
                self.versions.setItem(r, c, QTableWidgetItem(text))
