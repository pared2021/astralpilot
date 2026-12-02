"""GUI 页面包。"""

from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget
from qfluentwidgets import ScrollArea, TitleLabel


class PageBase(ScrollArea):
    """带垂直滚动的页面基类：子类通过 add_widget 往 self.body 里放内容。"""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setStyleSheet("QScrollArea{border:none;background:transparent;}")
        self.body = QWidget(self)
        self.body.setStyleSheet("QWidget{background:transparent;}")
        self._root = QVBoxLayout(self.body)
        self._root.setContentsMargins(24, 20, 24, 20)
        self._root.setSpacing(12)
        self._root.addWidget(TitleLabel(title, self.body))
        self.setWidget(self.body)
        self._finished = False

    def add_widget(self, w: QWidget) -> None:
        idx = self._root.count() - (1 if self._finished else 0)
        self._root.insertWidget(idx, w)

    def add_layout(self, lay) -> None:  # noqa: ANN001 - QLayout
        idx = self._root.count() - (1 if self._finished else 0)
        self._root.insertLayout(idx, lay)

    def finish(self) -> None:
        """所有内容加完后调用，把弹性空间垫底。"""
        if not self._finished:
            self._root.addStretch(1)
            self._finished = True
