"""目标采集页：有界只读截图识别，校验后导入语料与训练集。"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CardWidget,
    ComboBox,
    PrimaryPushButton,
    ProgressBar,
    PushButton,
    StrongBodyLabel,
    SubtitleLabel,
)

from astralpilot.core.config import resolve
from astralpilot.gui.context import GuiContext
from astralpilot.gui.pages import PageBase
from astralpilot.gui.utils import format_vetoes, short
from astralpilot.gui.workers import (
    CandidateAuditQueueWorker,
    TargetCaptureWorker,
    TargetImportPreflightWorker,
    TargetImportWorker,
    TaskObserverWorker,
    UserScreenshotEvaluationWorker,
    UserScreenshotImportWorker,
    UserScreenshotTrainingWorker,
)


TARGETS = (
    ("login", "登录界面"),
    ("main_menu", "主菜单"),
    ("daily_training", "每日实训"),
    ("daily_reward", "实训奖励结算"),
    ("mail", "邮件"),
    ("sign_in", "每日签到"),
    ("guide_page", "星际和平指南"),
)

USER_IMAGE_LABELS = (
    ("login", "登录界面"),
    ("main_menu", "主菜单"),
    ("world", "大世界"),
    ("map", "大地图"),
    ("daily_training", "每日实训"),
    ("daily_reward", "实训奖励结算"),
    ("mail", "邮件"),
    ("sign_in", "每日签到"),
)

TASKS = (
    ("daily", "每日任务"),
    ("main_story", "主线推进"),
    ("chest", "宝箱开启"),
    ("farming", "锄大地"),
)


class TargetCapturePage(PageBase):
    """只读采集单个目标界面；导入是独立确认步骤。"""

    def __init__(self, ctx: GuiContext, parent: QWidget | None = None) -> None:
        super().__init__("目标采集", parent)
        self.ctx = ctx
        self.setObjectName("targetCapturePage")
        self.capture_worker: TargetCaptureWorker | None = None
        self.preflight_worker: TargetImportPreflightWorker | None = None
        self.import_worker: TargetImportWorker | None = None
        self.candidate_worker: CandidateAuditQueueWorker | None = None
        self.user_import_worker: UserScreenshotImportWorker | None = None
        self.user_evaluation_worker: UserScreenshotEvaluationWorker | None = None
        self.user_training_worker: UserScreenshotTrainingWorker | None = None
        self.user_image_paths: list[Path] = []
        self.candidate_result: dict[str, Any] | None = None
        self.observer_worker: TaskObserverWorker | None = None
        self.observer_report: dict[str, Any] | None = None
        self.capture_report: dict[str, Any] | None = None
        self.preflight_result: dict[str, Any] | None = None
        self.import_result: dict[str, Any] | None = None
        self.captured_label = ""
        self.imported = False
        self._build_ui()
        self._update_paths()
        self._update_controls()
        self.finish()

    def _build_ui(self) -> None:
        safety = CardWidget(self.body)
        sv = QVBoxLayout(safety)
        sv.setContentsMargins(14, 10, 14, 10)
        self.safety_title = StrongBodyLabel(
            "只读采集：只截图、模板/OCR/UINet 识别，不发送键鼠输入",
            safety,
        )
        sv.addWidget(self.safety_title)
        self.safety_label = CaptionLabel(
            "请自行切换到目标界面。连续相同帧达到宽限后才停止；只有 known=true、置信度达标且 OCR 语义命中时才发布采集报告；"
            "导入前会再次校验 manifest、SHA-256、严格 16:9 与语义证据。“星际和平指南”为中间页，只保存采集报告，不导入目标语料。",
            safety,
        )
        self.safety_label.setWordWrap(True)
        sv.addWidget(self.safety_label)
        self.add_widget(safety)

        controls = CardWidget(self.body)
        cv = QVBoxLayout(controls)
        cv.setContentsMargins(14, 10, 14, 10)
        row = QHBoxLayout()
        row.addWidget(BodyLabel("目标界面", controls))
        self.target_combo = ComboBox(controls)
        for label, name in TARGETS:
            self.target_combo.addItem(name)
            self.target_combo.setItemData(self.target_combo.count() - 1, label)
        self.target_combo.setCurrentIndex(self.target_combo.findData("mail"))
        self.target_combo.currentIndexChanged.connect(self._reset_capture)
        row.addWidget(self.target_combo)

        row.addWidget(BodyLabel("最多尝试", controls))
        self.attempts_spin = QSpinBox(controls)
        self.attempts_spin.setRange(1, 20)
        self.attempts_spin.setValue(6)
        row.addWidget(self.attempts_spin)

        row.addWidget(BodyLabel("间隔(秒)", controls))
        self.interval_spin = QDoubleSpinBox(controls)
        self.interval_spin.setRange(0.0, 10.0)
        self.interval_spin.setSingleStep(0.5)
        self.interval_spin.setDecimals(1)
        self.interval_spin.setValue(2.0)
        row.addWidget(self.interval_spin)

        row.addWidget(BodyLabel("静态帧宽限", controls))
        self.static_frame_spin = QSpinBox(controls)
        self.static_frame_spin.setRange(1, 10)
        self.static_frame_spin.setValue(3)
        row.addWidget(self.static_frame_spin)

        self.background_check = QCheckBox("后台截图", controls)
        self.background_check.setChecked(True)
        row.addWidget(self.background_check)
        row.addStretch(1)
        cv.addLayout(row)

        path_row = QHBoxLayout()
        path_row.addWidget(BodyLabel("采集目录", controls))
        self.out_dir_edit = QLineEdit("data/reports/gui_target_capture", controls)
        path_row.addWidget(self.out_dir_edit, stretch=1)
        self.btn_capture = PrimaryPushButton("开始只读采集", controls)
        self.btn_capture.clicked.connect(self._start_capture)
        path_row.addWidget(self.btn_capture)
        self.btn_stop = PushButton("停止采集", controls)
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._stop_capture)
        path_row.addWidget(self.btn_stop)
        cv.addLayout(path_row)

        self.progress = ProgressBar(controls)
        self.progress.setRange(0, 0)
        self.progress.hide()
        cv.addWidget(self.progress)
        self.status_label = StrongBodyLabel("请选择目标界面后开始采集", controls)
        self.status_label.setWordWrap(True)
        cv.addWidget(self.status_label)
        self.add_widget(controls)

        user_card = CardWidget(self.body)
        uv = QVBoxLayout(user_card)
        uv.setContentsMargins(14, 10, 14, 10)
        uv.addWidget(SubtitleLabel("用户截图批量导入（不连接游戏）", user_card))
        user_label_row = QHBoxLayout()
        user_label_row.addWidget(BodyLabel("真实标签", user_card))
        self.user_label_combo = ComboBox(user_card)
        for label, name in USER_IMAGE_LABELS:
            self.user_label_combo.addItem(name)
            self.user_label_combo.setItemData(self.user_label_combo.count() - 1, label)
        self.user_label_combo.setCurrentIndex(self.user_label_combo.findData("mail"))
        self.user_label_combo.currentIndexChanged.connect(self._update_user_import_paths)
        user_label_row.addWidget(self.user_label_combo)
        user_label_row.addWidget(BodyLabel("发布根目录", user_card))
        self.user_import_root_edit = QLineEdit("data/user_screenshot_imports", user_card)
        self.user_import_root_edit.textChanged.connect(self._update_user_import_paths)
        user_label_row.addWidget(self.user_import_root_edit, stretch=1)
        uv.addLayout(user_label_row)
        user_batch_row = QHBoxLayout()
        user_batch_row.addWidget(BodyLabel("批次名", user_card))
        self.user_batch_edit = QLineEdit("batch_001", user_card)
        self.user_batch_edit.setPlaceholderText("字母、数字、短横线和下划线")
        self.user_batch_edit.textChanged.connect(self._update_user_import_paths)
        user_batch_row.addWidget(self.user_batch_edit)
        user_batch_row.addWidget(CaptionLabel("每批使用新目录，避免覆盖同标签的上一批", user_card))
        user_batch_row.addStretch(1)
        uv.addLayout(user_batch_row)

        user_files_row = QHBoxLayout()
        self.user_images_edit = QLineEdit(user_card)
        self.user_images_edit.setReadOnly(True)
        self.user_images_edit.setPlaceholderText("尚未选择截图")
        user_files_row.addWidget(self.user_images_edit, stretch=1)
        self.btn_user_choose = PushButton("选择截图…", user_card)
        self.btn_user_choose.clicked.connect(self._choose_user_images)
        user_files_row.addWidget(self.btn_user_choose)
        uv.addLayout(user_files_row)

        user_provenance_row = QHBoxLayout()
        user_provenance_row.addWidget(BodyLabel("来源声明", user_card))
        self.user_provenance_edit = QLineEdit(user_card)
        self.user_provenance_edit.setPlaceholderText("例如：用户手动截取两张邮件界面")
        user_provenance_row.addWidget(self.user_provenance_edit, stretch=1)
        uv.addLayout(user_provenance_row)
        self.user_real_confirm_check = QCheckBox(
            "我确认这些是用户提供的真实游戏截图，不是测试或合成图片", user_card,
        )
        uv.addWidget(self.user_real_confirm_check)
        self.user_import_paths_label = CaptionLabel("发布路径：—", user_card)
        self.user_import_paths_label.setWordWrap(True)
        uv.addWidget(self.user_import_paths_label)
        user_actions = QHBoxLayout()
        self.btn_user_import = PrimaryPushButton("校验并导入用户截图", user_card)
        self.btn_user_import.clicked.connect(self._start_user_import)
        user_actions.addWidget(self.btn_user_import)
        self.user_import_status_label = CaptionLabel("尚未导入", user_card)
        self.user_import_status_label.setStyleSheet("color:#202020;")
        self.user_import_status_label.setWordWrap(True)
        user_actions.addWidget(self.user_import_status_label, stretch=1)
        uv.addLayout(user_actions)
        user_evaluation_row = QHBoxLayout()
        user_evaluation_row.addWidget(BodyLabel("known 匹配率阈值", user_card))
        self.user_evaluation_threshold_edit = QLineEdit("0.95", user_card)
        self.user_evaluation_threshold_edit.setMaximumWidth(120)
        user_evaluation_row.addWidget(self.user_evaluation_threshold_edit)
        user_evaluation_row.addWidget(BodyLabel("评测报告", user_card))
        self.user_evaluation_out_edit = QLineEdit(
            "data/reports/gui_user_screenshot_evaluation.json", user_card,
        )
        user_evaluation_row.addWidget(self.user_evaluation_out_edit, stretch=1)
        uv.addLayout(user_evaluation_row)
        user_evaluation_actions = QHBoxLayout()
        self.btn_user_evaluation = PrimaryPushButton("评测用户截图", user_card)
        self.btn_user_evaluation.clicked.connect(self._start_user_evaluation)
        user_evaluation_actions.addWidget(self.btn_user_evaluation)
        self.user_evaluation_status_label = CaptionLabel("尚未评测", user_card)
        self.user_evaluation_status_label.setStyleSheet("color:#202020;")
        self.user_evaluation_status_label.setWordWrap(True)
        user_evaluation_actions.addWidget(self.user_evaluation_status_label, stretch=1)
        uv.addLayout(user_evaluation_actions)
        self.add_widget(user_card)
        self._update_user_import_paths()

        training_card = CardWidget(self.body)
        tv = QVBoxLayout(training_card)
        tv.setContentsMargins(14, 10, 14, 10)
        tv.addWidget(SubtitleLabel("用户截图受控训练（不自动部署）", training_card))
        training_root_row = QHBoxLayout()
        training_root_row.addWidget(BodyLabel("项目根目录", training_card))
        self.user_training_root_edit = QLineEdit(".", training_card)
        training_root_row.addWidget(self.user_training_root_edit, stretch=1)
        tv.addLayout(training_root_row)
        training_reports_row = QHBoxLayout()
        training_reports_row.addWidget(BodyLabel("数据集构建报告", training_card))
        self.user_training_build_edit = QLineEdit(
            "data/reports/user_screenshot_dataset_build.json", training_card,
        )
        training_reports_row.addWidget(self.user_training_build_edit, stretch=1)
        training_reports_row.addWidget(BodyLabel("真实评测报告", training_card))
        self.user_training_evaluation_edit = QLineEdit(
            "data/reports/user_screenshot_evaluation.json", training_card,
        )
        training_reports_row.addWidget(self.user_training_evaluation_edit, stretch=1)
        tv.addLayout(training_reports_row)
        training_output_row = QHBoxLayout()
        training_output_row.addWidget(BodyLabel("模型目录", training_card))
        self.user_training_model_edit = QLineEdit(
            "data/models/user_screenshot_model", training_card,
        )
        training_output_row.addWidget(self.user_training_model_edit, stretch=1)
        training_output_row.addWidget(BodyLabel("训练报告", training_card))
        self.user_training_out_edit = QLineEdit(
            "data/reports/user_screenshot_controlled_training.json", training_card,
        )
        training_output_row.addWidget(self.user_training_out_edit, stretch=1)
        tv.addLayout(training_output_row)
        training_options_row = QHBoxLayout()
        training_options_row.addWidget(BodyLabel("训练轮数", training_card))
        self.user_training_epochs_spin = QSpinBox(training_card)
        self.user_training_epochs_spin.setRange(1, 100)
        self.user_training_epochs_spin.setValue(5)
        training_options_row.addWidget(self.user_training_epochs_spin)
        training_options_row.addWidget(BodyLabel("设备", training_card))
        self.user_training_device_combo = ComboBox(training_card)
        for device in ("auto", "cpu", "cuda"):
            self.user_training_device_combo.addItem(device)
            self.user_training_device_combo.setItemData(
                self.user_training_device_combo.count() - 1, device,
            )
        training_options_row.addWidget(self.user_training_device_combo)
        training_options_row.addStretch(1)
        tv.addLayout(training_options_row)
        training_actions = QHBoxLayout()
        self.btn_user_training = PrimaryPushButton("执行受控训练", training_card)
        self.btn_user_training.clicked.connect(self._start_user_training)
        training_actions.addWidget(self.btn_user_training)
        self.user_training_status_label = CaptionLabel("尚未训练", training_card)
        self.user_training_status_label.setStyleSheet("color:#202020;")
        self.user_training_status_label.setWordWrap(True)
        training_actions.addWidget(self.user_training_status_label, stretch=1)
        tv.addLayout(training_actions)
        self.add_widget(training_card)

        content = QHBoxLayout()
        preview_card = CardWidget(self.body)
        pv = QVBoxLayout(preview_card)
        pv.addWidget(SubtitleLabel("最近一次采集画面", preview_card))
        self.preview = QLabel(preview_card)
        self.preview.setMinimumSize(640, 360)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet(
            "background:#101014;border-radius:8px;color:#8a8a8e;"
        )
        self.preview.setText("尚未采集")
        pv.addWidget(self.preview)
        content.addWidget(preview_card, stretch=3)

        result_card = CardWidget(self.body)
        rv = QVBoxLayout(result_card)
        rv.addWidget(SubtitleLabel("采集结果", result_card))
        self.summary: dict[str, StrongBodyLabel] = {}
        for key, title in (
            ("captured", "是否采集"),
            ("screen_id", "识别界面"),
            ("known", "融合已知"),
            ("confidence", "置信度"),
            ("semantic", "语义命中"),
            ("nn_known", "NN已知"),
            ("ood", "OOD"),
            ("model", "模型"),
            ("elapsed", "耗时(ms)"),
        ):
            line = QHBoxLayout()
            line.addWidget(BodyLabel(title, result_card))
            value = StrongBodyLabel("—", result_card)
            line.addWidget(value, stretch=1)
            self.summary[key] = value
            rv.addLayout(line)
        self.reason_label = CaptionLabel("报告：—", result_card)
        self.reason_label.setWordWrap(True)
        rv.addWidget(self.reason_label)
        self.nn_detail_label = CaptionLabel("NN 证据：—", result_card)
        self.nn_detail_label.setWordWrap(True)
        rv.addWidget(self.nn_detail_label)
        self.veto_label = CaptionLabel("否决明细：—", result_card)
        self.veto_label.setWordWrap(True)
        rv.addWidget(self.veto_label)
        import_buttons = QVBoxLayout()
        self.btn_candidate_queue = PrimaryPushButton("审计并加入复核队列", result_card)
        self.btn_candidate_queue.setEnabled(False)
        self.btn_candidate_queue.clicked.connect(self._start_candidate_queue)
        import_buttons.addWidget(self.btn_candidate_queue)
        self.btn_preflight = PushButton("只读预检", result_card)
        self.btn_preflight.setEnabled(False)
        self.btn_preflight.clicked.connect(self._start_preflight)
        self.btn_import = PrimaryPushButton("校验并导入训练集", result_card)
        self.btn_import.setEnabled(False)
        self.btn_import.clicked.connect(self._start_import)
        secondary_buttons = QHBoxLayout()
        secondary_buttons.addWidget(self.btn_preflight)
        secondary_buttons.addWidget(self.btn_import)
        import_buttons.addLayout(secondary_buttons)
        rv.addLayout(import_buttons)
        self.preflight_label = CaptionLabel("预检：尚未执行", result_card)
        self.preflight_label.setWordWrap(True)
        rv.addWidget(self.preflight_label)
        self.paths_label = CaptionLabel("发布路径：—", result_card)
        self.paths_label.setWordWrap(True)
        rv.addWidget(self.paths_label)
        self.import_status_label = CaptionLabel("尚未导入", result_card)
        self.import_status_label.setWordWrap(True)
        rv.addWidget(self.import_status_label)
        self.candidate_status_label = CaptionLabel("候选审计：尚未执行", result_card)
        self.candidate_status_label.setWordWrap(True)
        rv.addWidget(self.candidate_status_label)
        content.addWidget(result_card, stretch=2)
        self.add_layout(content)

        observer_card = CardWidget(self.body)
        ov = QVBoxLayout(observer_card)
        ov.setContentsMargins(14, 10, 14, 10)
        ov.addWidget(SubtitleLabel("只读任务观察（不发送键鼠输入）", observer_card))
        observer_row = QHBoxLayout()
        observer_row.addWidget(BodyLabel("任务", observer_card))
        self.observer_task_combo = ComboBox(observer_card)
        for task_id, name in TASKS:
            self.observer_task_combo.addItem(name)
            self.observer_task_combo.setItemData(self.observer_task_combo.count() - 1, task_id)
        self.observer_task_combo.setCurrentIndex(self.observer_task_combo.findData("daily"))
        observer_row.addWidget(self.observer_task_combo)
        observer_row.addWidget(BodyLabel("最多观察", observer_card))
        self.observer_attempts_spin = QSpinBox(observer_card)
        self.observer_attempts_spin.setRange(1, 100)
        self.observer_attempts_spin.setValue(20)
        observer_row.addWidget(self.observer_attempts_spin)
        observer_row.addWidget(BodyLabel("间隔(秒)", observer_card))
        self.observer_interval_spin = QDoubleSpinBox(observer_card)
        self.observer_interval_spin.setRange(0.0, 10.0)
        self.observer_interval_spin.setSingleStep(0.5)
        self.observer_interval_spin.setDecimals(1)
        self.observer_interval_spin.setValue(1.0)
        observer_row.addWidget(self.observer_interval_spin)
        self.observer_background_check = QCheckBox("后台截图", observer_card)
        self.observer_background_check.setChecked(True)
        observer_row.addWidget(self.observer_background_check)
        observer_row.addStretch(1)
        ov.addLayout(observer_row)

        observer_path_row = QHBoxLayout()
        observer_path_row.addWidget(BodyLabel("报告目录", observer_card))
        self.observer_out_dir_edit = QLineEdit("data/reports/gui_task_observation", observer_card)
        observer_path_row.addWidget(self.observer_out_dir_edit, stretch=1)
        self.btn_observer_start = PrimaryPushButton("开始只读观察", observer_card)
        self.btn_observer_start.clicked.connect(self._start_observer)
        observer_path_row.addWidget(self.btn_observer_start)
        self.btn_observer_stop = PushButton("停止观察", observer_card)
        self.btn_observer_stop.setEnabled(False)
        self.btn_observer_stop.clicked.connect(self._stop_observer)
        observer_path_row.addWidget(self.btn_observer_stop)
        ov.addLayout(observer_path_row)

        self.observer_progress = ProgressBar(observer_card)
        self.observer_progress.setRange(0, 0)
        self.observer_progress.hide()
        ov.addWidget(self.observer_progress)
        self.observer_status_label = StrongBodyLabel("尚未开始任务观察", observer_card)
        self.observer_status_label.setWordWrap(True)
        ov.addWidget(self.observer_status_label)
        self.observer_suggestion_label = CaptionLabel("任务建议：—", observer_card)
        self.observer_suggestion_label.setWordWrap(True)
        ov.addWidget(self.observer_suggestion_label)
        self.observer_suggestion_events_label = CaptionLabel("建议明细：—", observer_card)
        self.observer_suggestion_events_label.setWordWrap(True)
        ov.addWidget(self.observer_suggestion_events_label)
        self.observer_summary: dict[str, StrongBodyLabel] = {}
        for key, title in (
            ("complete", "任务完成"),
            ("screen_id", "当前界面"),
            ("required", "必需子目标"),
            ("stop_reason", "停止原因"),
            ("suggestions", "建议事件"),
        ):
            line = QHBoxLayout()
            line.addWidget(BodyLabel(title, observer_card))
            value = StrongBodyLabel("—", observer_card)
            line.addWidget(value, stretch=1)
            self.observer_summary[key] = value
            ov.addLayout(line)
        self.observer_detail_label = CaptionLabel("进度：—", observer_card)
        self.observer_detail_label.setWordWrap(True)
        ov.addWidget(self.observer_detail_label)
        self.add_widget(observer_card)

    def _user_import_paths(self) -> dict[str, Path]:
        label = str(self.user_label_combo.currentData() or "")
        batch = self.user_batch_edit.text().strip()
        root = resolve(self.user_import_root_edit.text().strip() or "data/user_screenshot_imports") / label / batch
        return {
            "corpus_dir": root / "corpus",
            "jsonl_path": root / "labels.jsonl",
            "dataset_dir": root / "dataset",
            "out_report_path": root / "import_report.json",
        }

    def _update_user_import_paths(self) -> None:
        batch = self.user_batch_edit.text().strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]+", batch):
            self.user_import_paths_label.setText("发布路径无效：批次名只能包含字母、数字、短横线和下划线")
            return
        paths = self._user_import_paths()
        self.user_import_paths_label.setText(
            f"语料：{paths['corpus_dir']}\n"
            f"JSONL：{paths['jsonl_path']}\n"
            f"数据集：{paths['dataset_dir']}\n"
            f"报告：{paths['out_report_path']}"
        )

    def _choose_user_images(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "选择用户提供的真实游戏截图",
            "",
            "图片文件 (*.png *.jpg *.jpeg *.bmp *.webp)",
        )
        if not paths:
            return
        self.user_image_paths = [Path(path) for path in paths]
        self.user_images_edit.setText("；".join(str(path) for path in self.user_image_paths))
        self.user_import_status_label.setText(f"已选择 {len(self.user_image_paths)} 张截图")

    def _start_user_import(self) -> None:
        if self._busy():
            return
        if not self.user_image_paths:
            self.user_import_status_label.setText("请先选择截图")
            return
        missing = [str(path) for path in self.user_image_paths if not path.is_file()]
        if missing:
            self.user_import_status_label.setText(f"截图文件不存在：{short('；'.join(missing), 240)}")
            return
        provenance = self.user_provenance_edit.text().strip()
        if not provenance:
            self.user_import_status_label.setText("请填写用户来源声明")
            return
        if not self.user_real_confirm_check.isChecked():
            self.user_import_status_label.setText("请先确认真实截图声明")
            return
        batch = self.user_batch_edit.text().strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]+", batch):
            self.user_import_status_label.setText("批次名只能包含字母、数字、短横线和下划线")
            return
        label = str(self.user_label_combo.currentData() or "")
        paths = self._user_import_paths()
        self.user_import_status_label.setText(f"正在校验并导入 {len(self.user_image_paths)} 张 {label} 截图…")
        worker = UserScreenshotImportWorker(
            self.user_image_paths,
            label=label,
            provenance=provenance,
            corpus_dir=paths["corpus_dir"],
            jsonl_path=paths["jsonl_path"],
            dataset_dir=paths["dataset_dir"],
            out_report_path=paths["out_report_path"],
            parent=self,
        )
        self.user_import_worker = worker
        worker.done.connect(self._on_user_import_done)
        worker.failed.connect(self._on_user_import_failed)
        worker.finished.connect(self._update_controls)
        worker.start()
        self._update_controls()

    def _on_user_import_done(self, result: dict[str, Any]) -> None:
        if (
            result.get("mode") != "user_provided_screenshot_import"
            or result.get("fixture") is not False
            or result.get("dataset", {}).get("dataset_check", {}).get("loadable") is not True
            or any(result.get(key) is not False for key in (
                "game_window_connected",
                "input_controller_created",
                "keyboard_mouse_input_sent",
                "model_trained",
                "coverage_counted",
            ))
        ):
            self._on_user_import_failed("导入结果与真实截图安全契约不一致")
            return
        imported = int(result.get("imported", 0))
        self.user_import_status_label.setText(
            f"导入完成：{imported} 张训练图｜coverage_counted=false｜未训练模型"
        )
        self._update_controls()

    def _on_user_import_failed(self, message: str) -> None:
        self.user_import_status_label.setText(f"导入失败：{short(message, 320)}")
        self._update_controls()

    def _start_user_evaluation(self) -> None:
        if self._busy():
            return
        raw_root = self.user_import_root_edit.text().strip()
        raw_out = self.user_evaluation_out_edit.text().strip()
        raw_threshold = self.user_evaluation_threshold_edit.text().strip()
        if not raw_root:
            self.user_evaluation_status_label.setText("导入根目录不能为空")
            return
        if not raw_out:
            self.user_evaluation_status_label.setText("评测报告路径不能为空")
            return
        try:
            threshold = float(raw_threshold)
        except ValueError:
            self.user_evaluation_status_label.setText("known 匹配率阈值必须是 0 到 1 之间的有限数")
            return
        if not math.isfinite(threshold) or not 0 <= threshold <= 1:
            self.user_evaluation_status_label.setText("known 匹配率阈值必须是 0 到 1 之间的有限数")
            return
        self.user_evaluation_status_label.setText("正在评测用户真实截图批次…")
        worker = UserScreenshotEvaluationWorker(
            resolve(raw_root),
            out_path=resolve(raw_out),
            min_known_rate=threshold,
            parent=self,
        )
        self.user_evaluation_worker = worker
        worker.done.connect(self._on_user_evaluation_done)
        worker.failed.connect(self._on_user_evaluation_failed)
        worker.finished.connect(self._update_controls)
        worker.start()
        self._update_controls()

    def _on_user_evaluation_done(self, report: dict[str, Any]) -> None:
        if (
            report.get("mode") != "user_screenshot_import_evaluation"
            or any(report.get(key) is not False for key in (
                "game_window_connected",
                "input_controller_created",
                "keyboard_mouse_input_sent",
                "dataset_imported",
                "model_trained",
                "coverage_counted",
                "corpus_created",
            ))
        ):
            self._on_user_evaluation_failed("评测结果与只读/未训练安全契约不一致")
            return
        status = str(report.get("status") or "unknown")
        if report.get("real_evaluation_passed") is True:
            self.user_evaluation_status_label.setText(
                f"真实评测通过：{status}｜真实样本 {report.get('real_samples', 0)}"
            )
        else:
            self.user_evaluation_status_label.setText(
                f"真实评测未通过：{status}｜真实样本 {report.get('real_samples', 0)}"
            )
        self._update_controls()

    def _on_user_evaluation_failed(self, message: str) -> None:
        self.user_evaluation_status_label.setText(f"评测失败：{short(message, 320)}")
        self._update_controls()

    def _training_path(self, raw_path: str) -> Path:
        path = Path(raw_path)
        return path if path.is_absolute() else resolve(self.user_training_root_edit.text().strip() or ".") / path

    def _start_user_training(self) -> None:
        if self._busy():
            return
        raw_root = self.user_training_root_edit.text().strip()
        raw_build = self.user_training_build_edit.text().strip()
        raw_evaluation = self.user_training_evaluation_edit.text().strip()
        raw_model = self.user_training_model_edit.text().strip()
        raw_out = self.user_training_out_edit.text().strip()
        if not raw_root:
            self.user_training_status_label.setText("项目根目录不能为空")
            return
        if not all((raw_build, raw_evaluation, raw_model, raw_out)):
            self.user_training_status_label.setText("训练报告、评测报告、模型目录和训练报告路径不能为空")
            return
        epochs = self.user_training_epochs_spin.value()
        if epochs < 1:
            self.user_training_status_label.setText("训练轮数必须为正整数")
            return
        root = resolve(raw_root)
        worker = UserScreenshotTrainingWorker(
            root,
            dataset_build_report=self._training_path(raw_build),
            evaluation_report=self._training_path(raw_evaluation),
            model_dir=self._training_path(raw_model),
            out_report=self._training_path(raw_out),
            epochs=epochs,
            device=str(self.user_training_device_combo.currentData() or "auto"),
            parent=self,
        )
        self.user_training_worker = worker
        self.user_training_status_label.setText("正在重新执行前置审计；通过后才开始训练…")
        worker.done.connect(self._on_user_training_done)
        worker.failed.connect(self._on_user_training_failed)
        worker.finished.connect(self._update_controls)
        worker.start()
        self._update_controls()

    def _on_user_training_done(self, report: dict[str, Any]) -> None:
        if (
            report.get("mode") != "user_screenshot_controlled_training"
            or not isinstance(report.get("model_trained"), bool)
            or any(report.get(key) is not False for key in (
                "game_window_connected",
                "input_controller_created",
                "keyboard_mouse_input_sent",
                "dataset_imported",
                "coverage_counted",
            ))
        ):
            self._on_user_training_failed("训练结果与只读/未导入安全契约不一致")
            return
        status = str(report.get("status") or "unknown")
        if status == "trained" and report.get("model_trained") is True:
            self.user_training_status_label.setText(f"训练完成：{report.get('model_path')}")
        elif status == "preflight_blocked":
            blocking = (report.get("preflight") or {}).get("blocking_checks", [])
            self.user_training_status_label.setText(
                f"训练阻止：preflight_blocked｜{short('、'.join(blocking), 260)}"
            )
        else:
            self.user_training_status_label.setText(
                f"训练失败：{status}｜{short(str(report.get('error') or ''), 240)}"
            )
        self._update_controls()

    def _on_user_training_failed(self, message: str) -> None:
        self.user_training_status_label.setText(f"训练异常：{short(message, 320)}")
        self._update_controls()

    def select_target(self, label: str) -> bool:
        index = self.target_combo.findData(label)
        if index < 0:
            return False
        self.target_combo.setCurrentIndex(index)
        return True

    def _target_label(self) -> str:
        return str(self.target_combo.currentData() or "")

    def _report_path(self) -> Path:
        return resolve(self.out_dir_edit.text().strip()) / "target_capture_report.json"

    def _import_paths(self, label: str) -> dict[str, Path]:
        return {
            "corpus_dir": resolve("data/real_frames"),
            "jsonl_path": resolve(f"data/real_{label}.jsonl"),
            "dataset_dir": resolve(f"data/dataset_real_{label}"),
            "out_report_path": resolve(f"data/real_{label}_import.json"),
        }

    def _update_paths(self) -> None:
        label = self._target_label()
        if label == "guide_page":
            self.paths_label.setText(
                f"采集报告：{self._report_path()}\n"
                "语料导入：禁用（guide_page 不计入目标语料覆盖）"
            )
            return
        paths = self._import_paths(label)
        self.paths_label.setText(
            f"采集报告：{self._report_path()}\n"
            f"语料：{paths['corpus_dir']}\n"
            f"JSONL：{paths['jsonl_path']}\n"
            f"数据集：{paths['dataset_dir']}\n"
            f"导入报告：{paths['out_report_path']}"
        )

    def _busy(self) -> bool:
        capture_running = self.capture_worker is not None and self.capture_worker.isRunning()
        preflight_running = self.preflight_worker is not None and self.preflight_worker.isRunning()
        import_running = self.import_worker is not None and self.import_worker.isRunning()
        candidate_running = self.candidate_worker is not None and self.candidate_worker.isRunning()
        user_import_running = self.user_import_worker is not None and self.user_import_worker.isRunning()
        user_evaluation_running = self.user_evaluation_worker is not None and self.user_evaluation_worker.isRunning()
        user_training_running = self.user_training_worker is not None and self.user_training_worker.isRunning()
        observer_running = self.observer_worker is not None and self.observer_worker.isRunning()
        return capture_running or preflight_running or import_running or candidate_running or user_import_running or user_evaluation_running or user_training_running or observer_running

    def _update_controls(self) -> None:
        busy = self._busy()
        self.target_combo.setEnabled(not busy)
        self.attempts_spin.setEnabled(not busy)
        self.interval_spin.setEnabled(not busy)
        self.background_check.setEnabled(not busy)
        self.out_dir_edit.setEnabled(not busy)
        self.user_label_combo.setEnabled(not busy)
        self.user_import_root_edit.setEnabled(not busy)
        self.user_batch_edit.setEnabled(not busy)
        self.user_images_edit.setEnabled(not busy)
        self.btn_user_choose.setEnabled(not busy)
        self.user_provenance_edit.setEnabled(not busy)
        self.user_real_confirm_check.setEnabled(not busy)
        self.btn_user_import.setEnabled(not busy)
        self.user_evaluation_threshold_edit.setEnabled(not busy)
        self.user_evaluation_out_edit.setEnabled(not busy)
        self.btn_user_evaluation.setEnabled(not busy)
        self.user_training_root_edit.setEnabled(not busy)
        self.user_training_build_edit.setEnabled(not busy)
        self.user_training_evaluation_edit.setEnabled(not busy)
        self.user_training_model_edit.setEnabled(not busy)
        self.user_training_out_edit.setEnabled(not busy)
        self.user_training_epochs_spin.setEnabled(not busy)
        self.user_training_device_combo.setEnabled(not busy)
        self.btn_user_training.setEnabled(not busy)
        self.observer_task_combo.setEnabled(not busy)
        self.observer_attempts_spin.setEnabled(not busy)
        self.observer_interval_spin.setEnabled(not busy)
        self.observer_background_check.setEnabled(not busy)
        self.observer_out_dir_edit.setEnabled(not busy)
        self.btn_observer_start.setEnabled(not busy)
        self.btn_observer_stop.setEnabled(
            self.observer_worker is not None and self.observer_worker.isRunning()
        )
        self.observer_progress.setVisible(
            self.observer_worker is not None and self.observer_worker.isRunning()
        )
        self.btn_capture.setEnabled(not busy)
        self.btn_stop.setEnabled(
            self.capture_worker is not None and self.capture_worker.isRunning()
        )
        captured = (
            self.capture_report is not None
            and self.capture_report.get("captured") is True
            and bool(self.captured_label)
        )
        self.btn_candidate_queue.setEnabled(
            not busy and captured and self.captured_label != "guide_page"
        )
        self.btn_preflight.setEnabled(
            not busy and captured and self.captured_label != "guide_page" and not self.imported
        )
        self.btn_import.setEnabled(
            not busy
            and captured
            and self.captured_label != "guide_page"
            and self.preflight_result is not None
            and self.preflight_result.get("passed") is True
            and not self.imported
        )
        self.progress.setVisible(busy)

    def _reset_capture(self) -> None:
        if self._busy():
            return
        self.capture_report = None
        self.preflight_result = None
        self.import_result = None
        self.candidate_result = None
        self.captured_label = ""
        self.imported = False
        self.preview.clear()
        self.preview.setText("尚未采集")
        for value in self.summary.values():
            value.setText("—")
        self.reason_label.setText("报告：—")
        self.nn_detail_label.setText("NN 证据：—")
        self.veto_label.setText("否决明细：—")
        self.status_label.setText("请选择目标界面后开始采集")
        self.preflight_label.setText("预检：尚未执行")
        self.import_status_label.setText("尚未导入")
        self.candidate_status_label.setText("候选审计：尚未执行")
        self._update_paths()
        self._update_controls()

    def _start_observer(self) -> None:
        if self._busy():
            return
        task_id = str(self.observer_task_combo.currentData() or "")
        out_dir = self.observer_out_dir_edit.text().strip()
        if not out_dir:
            self.observer_status_label.setText("观察报告目录不能为空")
            return
        self.observer_report = None
        self.observer_status_label.setText(f"正在只读观察 {task_id}…")
        self.observer_suggestion_label.setText("任务建议：—")
        self.observer_suggestion_events_label.setText("建议明细：—")
        for value in self.observer_summary.values():
            value.setText("—")
        self.observer_detail_label.setText("进度：—")
        worker = TaskObserverWorker(
            self.ctx.cfg,
            resolve(out_dir),
            task_id=task_id,
            max_attempts=self.observer_attempts_spin.value(),
            interval_seconds=self.observer_interval_spin.value(),
            background=self.observer_background_check.isChecked(),
            parent=self,
        )
        self.observer_worker = worker
        worker.done.connect(self._on_observer_done)
        worker.failed.connect(self._on_observer_failed)
        worker.start()
        self._update_controls()

    def _stop_observer(self) -> None:
        if self.observer_worker is None or not self.observer_worker.isRunning():
            return
        self.observer_worker.request_stop()
        self.observer_status_label.setText("正在停止只读观察…")
        self.btn_observer_stop.setEnabled(False)

    def _on_observer_done(self, report: dict[str, Any]) -> None:
        self.observer_report = report
        aggregate = report.get("aggregate") if isinstance(report.get("aggregate"), dict) else {}
        subgoals = aggregate.get("subgoals") if isinstance(aggregate.get("subgoals"), list) else []
        done_names = [str(item.get("name")) for item in subgoals if item.get("done")]
        self.observer_summary["complete"].setText(str(report.get("complete")))
        self.observer_summary["screen_id"].setText(str(aggregate.get("screen_id") or "—"))
        self.observer_summary["required"].setText(
            f"{aggregate.get('required_completed', 0)}/{aggregate.get('required_total', 0)}"
        )
        self.observer_summary["stop_reason"].setText(str(report.get("stop_reason") or "—"))
        timeline = report.get("timeline") if isinstance(report.get("timeline"), list) else []
        suggestion_counts = {
            kind: sum(
                isinstance(item, dict) and item.get("kind") == kind
                for item in timeline
            )
            for kind in ("suggestion_raised", "suggestion_cleared", "suggestion_changed")
        }
        self.observer_summary["suggestions"].setText(
            f"出现{suggestion_counts['suggestion_raised']}｜"
            f"消失{suggestion_counts['suggestion_cleared']}｜"
            f"变化{suggestion_counts['suggestion_changed']}"
        )
        frames = report.get("frames") if isinstance(report.get("frames"), list) else []
        suggestion = (
            frames[-1].get("suggestion")
            if frames and isinstance(frames[-1], dict) else None
        )
        self.observer_suggestion_label.setText(
            f"任务建议：{suggestion.get('message') if isinstance(suggestion, dict) else '—'}"
        )
        suggestion_events = [
            item for item in timeline
            if isinstance(item, dict) and str(item.get("kind") or "").startswith("suggestion_")
        ]
        detail_lines = [
            f"#{item.get('attempt') or '—'} {item.get('kind') or '—'}："
            f"{short(str(item.get('message') or '—'), 120)}"
            for item in suggestion_events[:6]
        ]
        if len(suggestion_events) > 6:
            detail_lines.append(f"…共 {len(suggestion_events)} 条")
        self.observer_suggestion_events_label.setText(
            "建议明细：" + ("\n".join(detail_lines) if detail_lines else "—")
        )
        self.observer_detail_label.setText(
            f"进度：{aggregate.get('progress') or {}}\n"
            f"已完成：{'、'.join(done_names) or '无'}\n"
            f"报告：{report.get('report_path') or '—'}"
        )
        if report.get("complete") is True:
            self.observer_status_label.setText("任务观察完成：所有必需子目标已确认")
        else:
            self.observer_status_label.setText(
                f"观察结束：{report.get('stop_reason') or '未完成'}；未发送键鼠输入"
            )
        self._update_controls()

    def _on_observer_failed(self, message: str) -> None:
        self.observer_report = None
        self.observer_status_label.setText(f"观察异常：{short(message, 320)}")
        self._update_controls()

    def _start_capture(self) -> None:
        if self._busy():
            return
        label = self._target_label()
        out_dir = self.out_dir_edit.text().strip()
        if not out_dir:
            self.status_label.setText("采集目录不能为空")
            return
        self.capture_report = None
        self.preflight_result = None
        self.import_result = None
        self.candidate_result = None
        self.captured_label = ""
        self.imported = False
        self.preflight_label.setText("预检：尚未执行")
        self.import_status_label.setText("尚未导入")
        self.candidate_status_label.setText("候选审计：尚未执行")
        self.nn_detail_label.setText("NN 证据：—")
        self.veto_label.setText("否决明细：—")
        self.progress.setRange(0, self.attempts_spin.value())
        self.progress.setValue(0)
        self.status_label.setText(f"正在只读等待 {label}…")
        self._update_paths()
        worker = TargetCaptureWorker(
            self.ctx.cfg,
            resolve(out_dir),
            label,
            max_attempts=self.attempts_spin.value(),
            interval_seconds=self.interval_spin.value(),
            static_frame_limit=self.static_frame_spin.value(),
            background=self.background_check.isChecked(),
            parent=self,
        )
        self.capture_worker = worker
        worker.done.connect(self._on_capture_done)
        worker.progress.connect(self._on_capture_progress)
        worker.failed.connect(self._on_capture_failed)
        worker.start()
        self._update_controls()

    def _stop_capture(self) -> None:
        if self.capture_worker is None or not self.capture_worker.isRunning():
            return
        self.capture_worker.request_stop()
        self.status_label.setText("正在停止只读采集…")
        self.btn_stop.setEnabled(False)

    def _on_capture_progress(self, data: dict[str, Any]) -> None:
        attempt = int(data.get("attempt") or 0)
        maximum = int(data.get("max_attempts") or self.attempts_spin.value())
        duplicates = int(data.get("duplicate_frames") or 0)
        duplicate_limit = int(data.get("static_frame_limit") or self.static_frame_spin.value())
        self.progress.setRange(0, maximum)
        self.progress.setValue(attempt)
        self.status_label.setText(
            f"只读采集 {attempt}/{maximum}｜界面={data.get('screen_id') or '—'}｜"
            f"known={data.get('known')}｜置信度={float(data.get('confidence') or 0.0):.4f}｜"
            f"重复帧={duplicates}/{duplicate_limit}"
        )
        self._show_preview(str(data.get("path") or ""))

    def _on_capture_done(self, payload: dict[str, Any]) -> None:
        report = payload.get("report")
        if not isinstance(report, dict):
            self._on_capture_failed("采集 worker 返回格式错误")
            return
        self.capture_report = report
        self.preflight_result = None
        self.import_result = None
        self.candidate_result = None
        self.imported = False
        self.preflight_label.setText("预检：尚未执行")
        self.import_status_label.setText("尚未导入")
        self.candidate_status_label.setText("候选审计：尚未执行")
        attempts = report.get("attempts") if isinstance(report.get("attempts"), list) else []
        self.progress.setValue(len(attempts))
        last = attempts[-1] if attempts and isinstance(attempts[-1], dict) else {}
        captured = report.get("captured") is True and int(payload.get("exit_code", 1)) == 0
        self.captured_label = str(report.get("capture", {}).get("label") or "") if captured else ""
        self.summary["captured"].setText("是" if captured else "否")
        self.summary["screen_id"].setText(str(last.get("screen_id") or "—"))
        self.summary["known"].setText(str(last.get("known")))
        self.summary["confidence"].setText(f"{float(last.get('confidence') or 0.0):.4f}")
        self.summary["semantic"].setText(str(last.get("semantic_match")))
        nn = last.get("nn") if isinstance(last.get("nn"), dict) else {}
        labels = nn.get("labels") if isinstance(nn.get("labels"), dict) else {}
        top_labels = sorted(labels.items(), key=lambda item: -float(item[1]))[:3]
        sources = last.get("sources") if isinstance(last.get("sources"), dict) else {}
        self.summary["nn_known"].setText(str(nn.get("known")) if nn else "—")
        self.summary["ood"].setText(
            f"{float(nn.get('ood_score')):.4f}" if nn.get("ood_score") is not None else "—"
        )
        self.summary["model"].setText(str(nn.get("model_version") or "—"))
        self.nn_detail_label.setText(
            "NN Top: "
            + (", ".join(f"{name}={float(score):.3f}" for name, score in top_labels) or "—")
            + "\n融合来源: "
            + (
                ", ".join(
                    f"{name}={float(value):.3f}"
                    if isinstance(value, (int, float)) and not isinstance(value, bool)
                    else f"{name}={value}"
                    for name, value in sources.items()
                )
                or "—"
            )
        )
        vetoed = last.get("vetoed")
        if not isinstance(vetoed, list):
            state_candidates = last.get("state_candidates")
            vetoed = [
                item for item in state_candidates
                if isinstance(item, dict) and item.get("veto")
            ] if isinstance(state_candidates, list) else []
        self.veto_label.setText(f"否决明细：{format_vetoes(vetoed)}")
        self.summary["elapsed"].setText(str(last.get("elapsed_ms") or "—"))
        self.reason_label.setText(
            f"报告：{self._report_path()}\n停止原因：{report.get('stop_reason') or '—'}"
        )
        self._show_preview(str(last.get("path") or ""))
        if captured and self.captured_label == "guide_page":
            self.status_label.setText("采集成功：guide_page；仅只读保存，不导入目标语料")
        elif captured:
            self.status_label.setText(f"采集成功：{self.captured_label}，请先只读预检")
        elif report.get("cancelled") is True or report.get("stop_reason") == "cancelled":
            self.status_label.setText("采集已停止；未发布训练样本")
        else:
            self.status_label.setText(
                f"未采集到目标：{report.get('stop_reason') or '未命中'}；未发布训练样本"
            )
        self._update_controls()

    def _on_capture_failed(self, message: str) -> None:
        self.capture_report = None
        self.preflight_result = None
        self.candidate_result = None
        self.captured_label = ""
        self.imported = False
        self.preflight_label.setText("预检：尚未执行")
        self.status_label.setText(f"采集失败：{short(message, 240)}")
        self._update_controls()

    def _show_preview(self, raw_path: str) -> None:
        if not raw_path:
            return
        path = Path(raw_path)
        if not path.is_file():
            return
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            return
        self.preview.setPixmap(pixmap.scaled(
            self.preview.size(),
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        ))

    def _candidate_paths(self) -> tuple[Path, Path]:
        root = resolve(self.out_dir_edit.text().strip())
        return root / "candidate_audit" / "report.json", root / "candidate_review"

    def _start_candidate_queue(self) -> None:
        if self._busy() or self.capture_report is None or self.capture_report.get("captured") is not True:
            return
        if self.captured_label == "guide_page":
            self.status_label.setText("指南页仅只读采集，不生成候选队列")
            return
        audit_path, queue_dir = self._candidate_paths()
        self.candidate_result = None
        self.candidate_status_label.setText("候选审计：正在只读审计…")
        self.status_label.setText(f"正在审计 {self.captured_label} 并生成待复核候选…")
        worker = CandidateAuditQueueWorker(
            self.ctx.cfg,
            self._report_path(),
            label=self.captured_label,
            audit_report_path=audit_path,
            queue_dir=queue_dir,
            parent=self,
        )
        self.candidate_worker = worker
        worker.done.connect(self._on_candidate_done)
        worker.failed.connect(self._on_candidate_failed)
        worker.start()
        self._update_controls()

    def _on_candidate_done(self, result: dict[str, Any]) -> None:
        self.candidate_result = result
        audit = result.get("audit") if isinstance(result.get("audit"), dict) else {}
        counts = audit.get("counts") if isinstance(audit.get("counts"), dict) else {}
        strong = sum(int(item.get("strong", 0)) for item in counts.values() if isinstance(item, dict))
        semantic_only = sum(
            int(item.get("semantic_only", 0)) for item in counts.values() if isinstance(item, dict)
        )
        queue = result.get("queue") if isinstance(result.get("queue"), dict) else None
        if queue is not None:
            pending = int(queue.get("pending_review", 0))
            self.candidate_status_label.setText(
                f"候选审计：strong {strong}｜semantic_only {semantic_only}｜待复核 {pending}"
            )
            self.status_label.setText(f"候选审计完成：{self.captured_label}，待复核 {pending} 条")
        else:
            reason = short(str(result.get("queue_error") or "未生成队列"), 180)
            self.candidate_status_label.setText(
                f"候选审计：strong {strong}｜semantic_only {semantic_only}｜未入队"
            )
            self.status_label.setText(f"候选审计完成，但未入队：{reason}")
        self._update_controls()

    def _on_candidate_failed(self, message: str) -> None:
        self.candidate_result = None
        self.candidate_status_label.setText(f"候选审计：异常｜{short(message, 320)}")
        self.status_label.setText("候选审计异常；采集报告仍保留，可重试")
        self._update_controls()

    def _start_preflight(self) -> None:
        if self._busy() or self.capture_report is None or self.capture_report.get("captured") is not True:
            return
        if self.captured_label == "guide_page":
            self.status_label.setText("指南页仅只读采集，不导入目标语料")
            return
        label = self.captured_label
        paths = self._import_paths(label)
        self.preflight_result = None
        self.preflight_label.setText("预检：正在只读校验…")
        self.status_label.setText(f"正在只读预检 {label}…")
        worker = TargetImportPreflightWorker(
            self._report_path(),
            label=label,
            corpus_dir=paths["corpus_dir"],
            jsonl_path=paths["jsonl_path"],
            dataset_dir=paths["dataset_dir"],
            out_report_path=paths["out_report_path"],
            parent=self,
        )
        self.preflight_worker = worker
        worker.done.connect(self._on_preflight_done)
        worker.failed.connect(self._on_preflight_failed)
        worker.start()
        self._update_controls()

    def _on_preflight_done(self, result: dict[str, Any]) -> None:
        self.preflight_result = result
        errors = result.get("errors") if isinstance(result.get("errors"), list) else []
        corpus = result.get("corpus") if isinstance(result.get("corpus"), dict) else {}
        if result.get("passed") is True:
            duplicate = corpus.get("duplicate_capture") is True
            self.preflight_label.setText(
                "预检：通过｜"
                + ("复用已有 capture" if duplicate else "将写入新 capture")
                + "｜未写发布物"
            )
            self.status_label.setText(f"预检通过：{self.captured_label}，可导入训练集")
        else:
            self.preflight_label.setText(
                "预检：失败｜" + short("；".join(str(item) for item in errors), 320)
            )
            self.status_label.setText("预检失败，未写发布物；请修正后重试")
        self._update_controls()

    def _on_preflight_failed(self, message: str) -> None:
        self.preflight_result = None
        self.preflight_label.setText(f"预检：异常｜{short(message, 320)}")
        self.status_label.setText("预检异常，未写发布物；可重试")
        self._update_controls()

    def _start_import(self) -> None:
        if (
            self._busy()
            or self.capture_report is None
            or self.capture_report.get("captured") is not True
            or self.preflight_result is None
            or self.preflight_result.get("passed") is not True
        ):
            return
        if self.captured_label == "guide_page":
            self.status_label.setText("指南页仅只读采集，不导入目标语料")
            return
        label = self.captured_label
        paths = self._import_paths(label)
        dataset_dir = paths["dataset_dir"]
        if dataset_dir.exists() and any(dataset_dir.iterdir()):
            self.import_status_label.setText(
                f"导入失败：数据集目录非空，拒绝覆盖：{short(str(dataset_dir), 160)}"
            )
            return
        self.status_label.setText(f"正在校验并导入 {label}…")
        worker = TargetImportWorker(
            self._report_path(),
            label=label,
            corpus_dir=paths["corpus_dir"],
            jsonl_path=paths["jsonl_path"],
            dataset_dir=paths["dataset_dir"],
            out_report_path=paths["out_report_path"],
            note="GUI 目标采集页导入",
            parent=self,
        )
        self.import_worker = worker
        worker.done.connect(self._on_import_done)
        worker.failed.connect(self._on_import_failed)
        worker.start()
        self._update_controls()

    def _on_import_done(self, result: dict[str, Any]) -> None:
        self.import_result = result
        self.imported = True
        imported = int(result.get("dataset", {}).get("imported", 0))
        self.status_label.setText(f"导入完成：{self.captured_label}，新增 {imported} 张训练图")
        self.import_status_label.setText(
            f"数据集：{result.get('dataset', {}).get('out')}\n"
            f"导入报告：{short(str(result.get('capture', {}).get('manifest_path')), 180)}"
        )
        self._update_controls()

    def _on_import_failed(self, message: str) -> None:
        self.imported = False
        self.status_label.setText("导入失败，采集报告仍保留，可修正后重试")
        self.import_status_label.setText(short(message, 320))
        self._update_controls()
