from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, QRectF, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPainterPath
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from hardware.profiles import ProfileManager
from ui.theme import CYAN, MAGENTA


class CyberCard(QFrame):
    """CyberDaemon double-frame control panel."""

    def __init__(self, title, accent=CYAN, parent=None):
        super().__init__(parent)
        self.accent = accent
        self.setObjectName("cyberCard")
        self.setAttribute(Qt.WA_StyledBackground, True)

        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(19, 17, 19, 17)
        self.layout.setSpacing(8)

        header = QHBoxLayout()
        header.setContentsMargins(7, 0, 7, 0)
        header.setSpacing(9)

        label = QLabel(title)
        label.setStyleSheet(
            f"color: {CYAN}; background: transparent; border: none; "
            "font-size: 12px; font-weight: 900; letter-spacing: 2px;"
        )
        header.addWidget(label)

        line = QFrame()
        line.setFixedHeight(2)
        line.setStyleSheet(f"background: {accent}; border: none;")
        header.addSpacing(4)
        header.addWidget(line, 1)
        self.layout.addLayout(header)

    def paintEvent(self, event):
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)

        outer_pen = QPen(MAGENTA)
        outer_pen.setWidth(2)
        painter.setPen(outer_pen)
        painter.setBrush(QBrush("#050b10"))
        painter.drawRoundedRect(rect, 15, 15)

        inner = rect.adjusted(9.0, 9.0, -9.0, -9.0)
        inner_pen = QPen("#087f9c")
        inner_pen.setWidth(1)
        painter.setPen(inner_pen)
        painter.setBrush(Qt.NoBrush)

        cut = 13.0
        path = QPainterPath()
        path.moveTo(inner.left() + cut, inner.top())
        path.lineTo(inner.right() - cut, inner.top())
        path.lineTo(inner.right(), inner.top() + cut)
        path.lineTo(inner.right(), inner.bottom() - cut)
        path.lineTo(inner.right() - cut, inner.bottom())
        path.lineTo(inner.left() + cut, inner.bottom())
        path.lineTo(inner.left(), inner.bottom() - cut)
        path.lineTo(inner.left(), inner.top() + cut)
        path.closeSubpath()
        painter.drawPath(path)
        painter.end()


class SidetonePage(QWidget):
    """Hardware sidetone and PipeWire microphone boost controls."""

    sidetone_apply_requested = Signal(int)
    microphone_boost_apply_requested = Signal(int)

    BOOST_MIN_PERCENT = 0
    BOOST_MAX_PERCENT = 100
    BOOST_STEP_PERCENT = 5
    BOOST_MAX_DB = 10.0

    _BOOST_COLORS = (
        (0.00, "#43c66b"),
        (0.35, "#29a9d8"),
        (0.70, "#9362d8"),
        (1.00, "#ef4141"),
    )

    def __init__(self, profile_manager=None, parent=None):
        super().__init__(parent)

        self.profile_manager = (
            profile_manager
            if profile_manager is not None
            else ProfileManager()
        )
        self._loading = False
        self._loading_boost = False

        self._build_ui()
        self.load_profile(self.profile_manager.current_profile)
        self.set_microphone_boost_value(0)

        self._status_timer = QTimer(self)
        self._status_timer.setInterval(1000)
        self._status_timer.timeout.connect(self._update_hardware_status)
        self._status_timer.start()
        self._update_hardware_status()

    # ============================================================
    # UI HELPERS
    # ============================================================

    @staticmethod
    def _slider_base_style(handle_color: str, gradient: str | None = None) -> str:
        sub_page = (
            f"background: {gradient};"
            if gradient
            else f"background: {CYAN};"
        )
        return f"""
            QSlider::groove:horizontal {{
                height: 8px;
                background: #071017;
                border: 1px solid #0b5164;
                border-radius: 4px;
            }}
            QSlider::sub-page:horizontal {{
                {sub_page}
                border-radius: 4px;
            }}
            QSlider::add-page:horizontal {{
                background: #071017;
                border-radius: 4px;
            }}
            QSlider::handle:horizontal {{
                width: 18px;
                height: 18px;
                margin: -6px 0;
                background: {handle_color};
                border: 2px solid #e8faff;
                border-radius: 10px;
            }}
            QSlider::handle:horizontal:hover {{
                border: 2px solid #ffffff;
            }}
        """

    @classmethod
    def _boost_color(cls, percent: int) -> str:
        position = max(0.0, min(1.0, int(percent) / 100.0))
        for index in range(len(cls._BOOST_COLORS) - 1):
            start_pos, start_hex = cls._BOOST_COLORS[index]
            end_pos, end_hex = cls._BOOST_COLORS[index + 1]
            if position <= end_pos:
                span = end_pos - start_pos
                ratio = 0.0 if span <= 0 else (position - start_pos) / span
                start = QColor(start_hex)
                end = QColor(end_hex)
                red = round(start.red() + (end.red() - start.red()) * ratio)
                green = round(start.green() + (end.green() - start.green()) * ratio)
                blue = round(start.blue() + (end.blue() - start.blue()) * ratio)
                return QColor(red, green, blue).name()
        return cls._BOOST_COLORS[-1][1]

    @classmethod
    def _boost_gradient(cls) -> str:
        stops = " ".join(
            f"stop:{position:.2f} {color}"
            for position, color in cls._BOOST_COLORS
        )
        return f"qlineargradient(x1:0, y1:0, x2:1, y2:0, {stops})"

    @classmethod
    def _boost_db(cls, percent: int) -> float:
        return (max(0, min(100, int(percent))) / 100.0) * cls.BOOST_MAX_DB

    def _style_sidetone_slider(self, percent: int):
        """Use the shared green-blue-purple-red slider design for sidetone."""
        color = self._boost_color(percent)
        self.slider.setStyleSheet(
            self._slider_base_style(color, self._boost_gradient())
        )

    def _update_sidetone_label(self, percent: int):
        """Keep the sidetone value label in sync with the slider accent."""
        color = self._boost_color(percent)
        self.value_label.setText(f"{percent} %")
        self.value_label.setStyleSheet(
            f"color: {color}; font-size: 30px; font-weight: 900; letter-spacing: 1px;"
        )
        self._style_sidetone_slider(percent)

    def _style_boost_slider(self, percent: int):
        self.boost_slider.setStyleSheet(
            self._slider_base_style(
                self._boost_color(percent),
                self._boost_gradient(),
            )
        )

    # ============================================================
    # UI
    # ============================================================

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(30, 28, 30, 28)
        root.setSpacing(14)

        title = QLabel("MIC & SIDETONE")
        title.setObjectName("pageTitle")

        subtitle = QLabel("AUDIO // HARDWARE SIDETONE & MICROPHONE BOOST")
        subtitle.setObjectName("eyebrow")

        root.addWidget(title)
        root.addWidget(subtitle)
        root.addSpacing(8)

        # ------------------------------------------------------------
        # HARDWARE SIDETONE
        # ------------------------------------------------------------
        sidetone_card = CyberCard("SIDETONE // HARDWARE LEVEL", CYAN)
        sidetone_layout = sidetone_card.layout
        sidetone_layout.addSpacing(14)

        level_row = QHBoxLayout()
        level_row.setContentsMargins(7, 0, 7, 0)

        level_title = QLabel("SIDETONE LEVEL")
        level_title.setStyleSheet(
            f"color: {CYAN}; font-size: 11px; font-weight: 900; letter-spacing: 2px;"
        )

        self.value_label = QLabel("0 %")
        self.value_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.value_label.setStyleSheet(
            f"color: {CYAN}; font-size: 30px; font-weight: 900; letter-spacing: 1px;"
        )

        level_row.addWidget(level_title)
        level_row.addStretch()
        level_row.addWidget(self.value_label)
        sidetone_layout.addLayout(level_row)
        sidetone_layout.addSpacing(14)

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setSingleStep(1)
        self.slider.setPageStep(10)
        self.slider.setMinimumHeight(32)
        self.slider.setCursor(Qt.PointingHandCursor)
        self._style_sidetone_slider(0)
        self.slider.valueChanged.connect(self._sidetone_changed)
        sidetone_layout.addWidget(self.slider)

        range_row = QHBoxLayout()
        range_row.setContentsMargins(7, 0, 7, 0)
        minimum = QLabel("0 %  //  OFF")
        maximum = QLabel("100 %  //  MAX")
        for label in (minimum, maximum):
            label.setStyleSheet(
                "font-size: 10px; font-weight: 800; letter-spacing: 1px;"
            )
        range_row.addWidget(minimum)
        range_row.addStretch()
        range_row.addWidget(maximum)
        sidetone_layout.addLayout(range_row)

        self.status_label = QLabel("CHECKING HARDWARE ...")
        self.status_label.setStyleSheet(
            f"color: {CYAN}; font-size: 11px; font-weight: 900; letter-spacing: 2px;"
        )
        sidetone_layout.addWidget(self.status_label)

        self.sidetone_info_label = QLabel(
            "Sidetone gibt das Mikrofonsignal direkt über das Headset wieder.\n"
            "Die Hardware-Steuerung erfolgt direkt über HID."
        )
        self.sidetone_info_label.setStyleSheet(
            "font-size: 12px; font-weight: 600; background: transparent; border: none;"
        )
        self.sidetone_info_label.setWordWrap(True)
        sidetone_layout.addWidget(self.sidetone_info_label)
        root.addWidget(sidetone_card)

        # ------------------------------------------------------------
        # SOFTWARE MICROPHONE BOOST
        # ------------------------------------------------------------
        boost_card = CyberCard("MICROPHONE BOOST // PIPEWIRE", MAGENTA)
        boost_layout = boost_card.layout
        boost_layout.addSpacing(14)

        boost_header = QHBoxLayout()
        boost_header.setContentsMargins(7, 0, 7, 0)

        boost_title = QLabel("MICROPHONE GAIN")
        boost_title.setStyleSheet(
            f"color: {CYAN}; font-size: 11px; font-weight: 900; letter-spacing: 2px;"
        )

        self.boost_value_label = QLabel("+0.0 dB")
        self.boost_value_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.boost_value_label.setStyleSheet(
            "color: #43c66b; font-size: 30px; font-weight: 900; letter-spacing: 1px;"
        )

        boost_header.addWidget(boost_title)
        boost_header.addStretch()
        boost_header.addWidget(self.boost_value_label)
        boost_layout.addLayout(boost_header)
        boost_layout.addSpacing(14)

        self.boost_slider = QSlider(Qt.Horizontal)
        self.boost_slider.setRange(
            self.BOOST_MIN_PERCENT,
            self.BOOST_MAX_PERCENT,
        )
        self.boost_slider.setSingleStep(self.BOOST_STEP_PERCENT)
        self.boost_slider.setPageStep(10)
        self.boost_slider.setTickInterval(self.BOOST_STEP_PERCENT)
        self.boost_slider.setMinimumHeight(34)
        self.boost_slider.setCursor(Qt.PointingHandCursor)
        self._style_boost_slider(0)
        self.boost_slider.valueChanged.connect(self._microphone_boost_changed)
        boost_layout.addWidget(self.boost_slider)

        boost_range_row = QHBoxLayout()
        boost_range_row.setContentsMargins(7, 0, 7, 0)
        boost_minimum = QLabel("0 dB  //  OFF")
        boost_maximum = QLabel("+10 dB  //  MAX")
        for label in (boost_minimum, boost_maximum):
            label.setStyleSheet(
                "font-size: 10px; font-weight: 800; letter-spacing: 1px;"
            )
        boost_range_row.addWidget(boost_minimum)
        boost_range_row.addStretch()
        boost_range_row.addWidget(boost_maximum)
        boost_layout.addLayout(boost_range_row)

        self.boost_percent_label = QLabel("0 % BOOST")
        self.boost_percent_label.setStyleSheet(
            "color: #8b9ba8; font-size: 10px; font-weight: 800; letter-spacing: 1px;"
        )
        self.boost_percent_label.setContentsMargins(7, 2, 7, 0)
        boost_layout.addWidget(self.boost_percent_label)

        self.boost_info_label = QLabel(
            "Hebt ausschließlich den HS80-MAX-Mikrofoneingang softwareseitig an. "
            "Die Hardware-Sidetone-Steuerung bleibt davon unabhängig."
        )
        self.boost_info_label.setStyleSheet(
            "font-size: 12px; font-weight: 600; background: transparent; border: none;"
        )
        self.boost_info_label.setWordWrap(True)
        boost_layout.addWidget(self.boost_info_label)
        root.addWidget(boost_card, 1)

    # ============================================================
    # PROFILE / RESTORED SETTINGS
    # ============================================================

    def load_profile(self, profile):
        if profile is None:
            return

        self._loading = True
        try:
            value = max(
                0,
                min(
                    100,
                    int(getattr(profile, "sidetone", 0)),
                ),
            )
            self.slider.setValue(value)
            self._update_sidetone_label(value)
        finally:
            self._loading = False

        if profile is self.profile_manager.current_profile:
            self.sidetone_apply_requested.emit(value)

    def set_microphone_boost_value(self, percent: int):
        """Update the boost slider from the persisted worker setting."""
        value = max(
            self.BOOST_MIN_PERCENT,
            min(self.BOOST_MAX_PERCENT, int(percent)),
        )
        value = int(round(value / self.BOOST_STEP_PERCENT) * self.BOOST_STEP_PERCENT)

        self._loading_boost = True
        try:
            self.boost_slider.setValue(value)
            self._update_boost_labels(value)
        finally:
            self._loading_boost = False

    # ============================================================
    # HARDWARE SIDETONE
    # ============================================================

    def _sidetone_changed(self, value):
        value = max(0, min(100, int(value)))
        self._update_sidetone_label(value)

        if self._loading:
            return

        profile = self.profile_manager.current_profile
        if profile is not None:
            profile.sidetone = value
            self.profile_manager.save()

        self.sidetone_apply_requested.emit(value)

    # ============================================================
    # MICROPHONE BOOST
    # ============================================================

    def _update_boost_labels(self, percent: int):
        db = self._boost_db(percent)
        color = self._boost_color(percent)
        self.boost_value_label.setText(f"+{db:.1f} dB")
        self.boost_value_label.setStyleSheet(
            f"color: {color}; font-size: 30px; font-weight: 900; letter-spacing: 1px;"
        )
        self.boost_percent_label.setText(f"{percent} % BOOST")
        self._style_boost_slider(percent)

    def _microphone_boost_changed(self, value):
        value = max(
            self.BOOST_MIN_PERCENT,
            min(self.BOOST_MAX_PERCENT, int(value)),
        )
        snapped = int(
            round(value / self.BOOST_STEP_PERCENT) * self.BOOST_STEP_PERCENT
        )
        snapped = max(
            self.BOOST_MIN_PERCENT,
            min(self.BOOST_MAX_PERCENT, snapped),
        )

        if snapped != value:
            self.boost_slider.blockSignals(True)
            self.boost_slider.setValue(snapped)
            self.boost_slider.blockSignals(False)
            value = snapped

        self._update_boost_labels(value)

        if self._loading_boost:
            return

        self.microphone_boost_apply_requested.emit(value)

    # ============================================================
    # STATUS
    # ============================================================

    def _update_hardware_status(self):
        self.status_label.setText("HARDWARE SIDETONE // HID READY")
        self.sidetone_info_label.setText(
            "Sidetone gibt das Mikrofonsignal direkt über das Headset wieder.\n"
            "Die Hardware-Steuerung erfolgt direkt über HID."
        )
