"""Small reusable widgets: collapsible boxes, section groups, a row that wraps, and the section-order editor."""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFontMetrics, QPalette
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .sections import SECTION_KEYS, section_order, section_title


class WrapLabel(QLabel):
    """A word-wrapped label that keeps the height its text needs at its width. A plain wrapped
    QLabel in the side panel was squeezed to fewer lines than its text, so the end of a long
    file name was cut off."""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setWordWrap(True)

    def setText(self, text):  # noqa: N802 - Qt's name
        super().setText(text)
        self._fit()

    def resizeEvent(self, event):  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        if self.width() > 0:
            height = self.heightForWidth(self.width())
            if height > 0 and height != self.minimumHeight():
                self.setMinimumHeight(height)


class ChoiceBox(QComboBox):
    """A token's value picked from a list (Saving → Metadata → ☰ Choices), standing in for the
    text box: it has the same text(), setText() and textChanged. The first entry is blank (not
    chosen yet). A value that isn't in the list, typed before the list existed, is kept and shown."""

    textChanged = pyqtSignal(str)

    def __init__(self, choices, value="", parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.addItem("")
        for choice in choices:
            if choice and self.findText(choice) < 0:
                self.addItem(choice)
        self.currentTextChanged.connect(self.textChanged.emit)
        self.setText(value)

    def choices(self):
        return [self.itemText(i) for i in range(1, self.count())]

    def text(self):
        return self.currentText()

    def setText(self, value):  # noqa: N802 - the same name as QLineEdit's
        value = value or ""
        index = self.findText(value)
        if index < 0:
            self.addItem(value)
            index = self.count() - 1
        self.setCurrentIndex(index)

    def wheelEvent(self, event):  # noqa: N802 - Qt's name
        """Scrolling the panel over a list doesn't change it; only once it's clicked."""
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


def readout(layout, caption, widest):
    """A caption over a bold value, added to ``layout``, kept as wide as ``widest`` so the row
    doesn't shift as the value changes. Returns the value label."""
    box = QVBoxLayout()
    box.setSpacing(0)
    label = QLabel(caption)
    label.setForegroundRole(QPalette.ColorRole.PlaceholderText)
    value = QLabel("—")
    font = value.font()
    font.setBold(True)
    font.setPointSizeF(font.pointSizeF() * 1.35)
    value.setFont(font)
    value.setMinimumWidth(QFontMetrics(font).horizontalAdvance(widest))
    box.addWidget(label)
    box.addWidget(value)
    layout.addLayout(box)
    return value


class WrapRow(QFrame):
    """Two parts side by side when they fit, otherwise the second under the first.

    The second part fills the width either way (give its widgets an Expanding size policy).
    The row's minimum width is what the stacked arrangement needs, so a window can still be made
    narrow: below the side-by-side width the second part moves down instead.
    """

    def __init__(self, first, second, parent=None):
        super().__init__(parent)
        self.first, self.second = first, second
        self.grid = QGridLayout(self)
        self.grid.setHorizontalSpacing(20)
        self.grid.setVerticalSpacing(6)
        self.grid.addWidget(first, 0, 0)
        self.grid.setColumnStretch(1, 1)
        self.one_row = None
        self.rearrange()

    def side_by_side_width(self):
        m = self.grid.contentsMargins()
        return (
            m.left()
            + m.right()
            + self.first.sizeHint().width()
            + self.grid.horizontalSpacing()
            + self.second.minimumSizeHint().width()
        )

    def rearrange(self):
        """Put the second part beside the first or under it, for the row's current width."""
        m = self.grid.contentsMargins()
        stacked = max(self.first.minimumSizeHint().width(), self.second.minimumSizeHint().width())
        self.setMinimumWidth(m.left() + m.right() + stacked)
        one_row = self.width() >= self.side_by_side_width()
        if one_row == self.one_row:
            return
        self.one_row = one_row
        self.grid.removeWidget(self.second)
        if one_row:
            self.grid.addWidget(self.second, 0, 1)
        else:
            self.grid.addWidget(self.second, 1, 0, 1, 2)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.rearrange()


class CollapsibleBox(QWidget):
    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)

        self.btn_toggle = QPushButton(f"▼ {title}")
        self.btn_toggle.setStyleSheet(
            "text-align: left; font-weight: bold; padding: 5px; background-color: transparent; border: none;"
        )
        self.btn_toggle.setCheckable(True)
        self.btn_toggle.setChecked(False)  # False = expanded
        self.btn_toggle.toggled.connect(self.on_toggle)
        self.layout.addWidget(self.btn_toggle)

        self.content_widget = QWidget()
        self.layout.addWidget(self.content_widget)

        self.title_text = title

    def setLayout(self, layout):
        layout.setContentsMargins(5, 5, 5, 5)
        self.content_widget.setLayout(layout)

    def on_toggle(self, checked):
        self.btn_toggle.setText(f"▶ {self.title_text}" if checked else f"▼ {self.title_text}")
        self.content_widget.setVisible(not checked)

    def set_collapsed(self, collapsed=True):
        self.btn_toggle.setChecked(collapsed)


class SectionGroup(QWidget):
    """A group of settings inside a section's panel, with an optional bold title (not collapsible)."""

    def __init__(self, title=None, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(2)
        self.title_text = title or ""
        if title:
            label = QLabel(title)
            font = label.font()
            font.setBold(True)
            label.setFont(font)
            outer.addWidget(label)
        self.content_widget = QWidget()
        outer.addWidget(self.content_widget)

    def setLayout(self, layout):
        layout.setContentsMargins(0, 2, 0, 8)
        self.content_widget.setLayout(layout)


class SectionOrderWidget(QWidget):
    """Settings → Section Order: drag the sections of the balance tabs' rail into the order you want."""

    def __init__(self, app_ref, parent=None):
        super().__init__(parent)
        self.app_ref = app_ref

        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel("Drag the sections into the order you want down the left of each balance tab, then Apply.")
        )
        self.list_sections = QListWidget()
        self.list_sections.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        layout.addWidget(self.list_sections)
        self._fill(section_order(self.app_ref.config))

        btn_layout = QHBoxLayout()
        btn_default = QPushButton("Default Order")
        btn_default.clicked.connect(lambda: self._fill(SECTION_KEYS))
        btn_apply = QPushButton("Apply")
        btn_apply.clicked.connect(self.apply)
        btn_layout.addStretch()
        btn_layout.addWidget(btn_default)
        btn_layout.addWidget(btn_apply)
        layout.addLayout(btn_layout)

    def _fill(self, order):
        self.list_sections.clear()
        for key in order:
            item = QListWidgetItem(section_title(key))
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.list_sections.addItem(item)

    def order(self):
        items = (self.list_sections.item(i) for i in range(self.list_sections.count()))
        return [item.data(Qt.ItemDataRole.UserRole) for item in items]

    def apply(self):
        """Save the order and rearrange every open balance tab's rail now (no restart needed)."""
        self.app_ref.config["section_order"] = self.order()
        self.app_ref.save_config()
        for tab in self.app_ref.tab_objects:
            tab.apply_section_order()
