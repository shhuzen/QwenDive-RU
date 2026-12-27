"""Qt review of local, category-only feedback. Sharing is entirely manual."""
from __future__ import annotations

import ctypes
import sqlite3
import sys
import time

from PyQt5 import QtWidgets as Qt

if __package__:
    from .feedback import FeedbackStore, KEEP_DAYS, MAX_EVENTS, REASONS
    from .i18n import tr
else:
    from feedback import FeedbackStore, KEEP_DAYS, MAX_EVENTS, REASONS
    from i18n import tr


class FeedbackDialog(Qt.QDialog):
    def __init__(self, store: FeedbackStore, parent=None):
        super().__init__(parent)
        self.store = store
        self.setWindowTitle(tr("QwenDive · 本机反馈记录"))
        self.resize(770, 620)
        layout = Qt.QVBoxLayout(self)
        self.toggle = Qt.QCheckBox(tr("在本机记录不满、纠正和连续失败的信号"))
        self.toggle.setChecked(store.enabled)
        self.toggle.toggled.connect(self._toggle)
        layout.addWidget(self.toggle)
        note = Qt.QLabel(
            tr("反馈库只保存时间和分类，保留 ") + f"{KEEP_DAYS}" + tr(" 天内最近 ") + f"{MAX_EVENTS}"
            + tr(" 条。关闭后停止新增，已有记录可单独清空。此设置不改变原有会话记忆或屏幕共享。")
        )
        note.setWordWrap(True)
        layout.addWidget(note)

        controls = Qt.QHBoxLayout()
        layout.addLayout(controls)
        self.reason = Qt.QComboBox()
        for key, label in REASONS.items():
            if key not in ("pure", "mixed", "repeat"):
                self.reason.addItem(tr(label), key)
        controls.addWidget(self.reason)
        self.flag = Qt.QPushButton(tr("标记刚才的问题"))
        self.flag.clicked.connect(self._mark)
        controls.addWidget(self.flag)
        controls.addStretch()
        controls.addWidget(Qt.QPushButton(tr("刷新"), clicked=self._refresh))
        self.clear_button = Qt.QPushButton(tr("清空反馈…"), clicked=self._clear)
        controls.addWidget(self.clear_button)

        self.table = Qt.QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.setHeaderLabels([tr(x) for x in ("本机时间", "反馈", "近期请求（推测）", "最近操作", "执行器状态")])
        self.table.header().setSectionResizeMode(Qt.QHeaderView.ResizeToContents)
        self.table.currentItemChanged.connect(self._preview)
        layout.addWidget(self.table, 1)

        layout.addWidget(Qt.QLabel(tr("GitHub 反馈草稿 · 仅复制下方文字。请在提交前补充复现步骤，避免填写私人信息。")))
        self.preview = Qt.QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText(tr("尚无可预览的记录"))
        layout.addWidget(self.preview, 1)
        bottom = Qt.QHBoxLayout()
        layout.addLayout(bottom)
        self.status = Qt.QLabel()
        bottom.addWidget(self.status, 1)
        self.copy = Qt.QPushButton(tr("复制草稿"), clicked=self._copy)
        bottom.addWidget(self.copy)
        bottom.addWidget(Qt.QPushButton(tr("关闭"), clicked=self.accept))
        for button in self.findChildren(Qt.QPushButton):
            button.setAutoDefault(False)
        self._refresh()

    def showEvent(self, event):
        super().showEvent(event)
        if sys.platform == "win32":
            # Match the overlay's capture exclusion where the OS supports it.
            ctypes.windll.user32.SetWindowDisplayAffinity(ctypes.c_void_p(int(self.winId())), 0x11)

    def _toggle(self, enabled):
        try:
            self.store.set_enabled(enabled)
        except sqlite3.Error:
            self.toggle.blockSignals(True)
            self.toggle.setChecked(self.store.enabled)
            self.toggle.blockSignals(False)
            self.status.setText(tr("无法保存设置，请检查本机反馈库。"))
            return
        self._refresh()

    def _mark(self):
        saved = self.store.record(self.reason.currentData())
        self._refresh()
        if not saved and not self.store.unavailable:
            self.status.setText(tr("暂未新增，可能短时间内重复标记。"))

    def _refresh(self):
        self.table.clear()
        self.rows = self.store.recent()
        for row in self.rows:
            when = time.strftime("%m-%d %H:%M:%S", time.localtime(row.ts))
            self.table.addTopLevelItem(Qt.QTreeWidgetItem([when, *row.labels()]))
        self.flag.setEnabled(self.store.enabled and not self.store.unavailable)
        self.clear_button.setEnabled(bool(self.rows))
        self.table.setCurrentItem(self.table.topLevelItem(0))
        self._preview()
        self.status.setText(tr("无法打开本机反馈库。") if self.store.unavailable else f"{tr('共 ')}{len(self.rows)}{tr(' 条 · 不会自动上传')}")

    def _preview(self):
        index = self.table.indexOfTopLevelItem(self.table.currentItem())
        self.preview.setPlainText(self.rows[index].markdown() if index >= 0 else "")
        self.copy.setEnabled(index >= 0)

    def _copy(self):
        text = self.preview.toPlainText()
        if text:
            Qt.QApplication.clipboard().setText(text)
            self.status.setText(tr("草稿已复制，可手动粘贴到 GitHub Issue。"))

    def _clear(self):
        if Qt.QMessageBox.question(self, tr("清空反馈"), tr("清空本机全部反馈记录？此操作无法撤销。"),
                                  Qt.QMessageBox.Yes | Qt.QMessageBox.No, Qt.QMessageBox.No) != Qt.QMessageBox.Yes:
            return
        try:
            self.store.clear()
        except sqlite3.Error:
            self.status.setText(tr("未能清空反馈记录，请稍后再试。"))
            return
        self._refresh()
