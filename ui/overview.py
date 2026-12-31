import subprocess
import math

from PySide6.QtCore import Qt, QTimer, QRectF, QPointF
from PySide6.QtGui import QPainter, QPen, QBrush, QPixmap, QPainterPath
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from .theme import CYAN, GREEN, MAGENTA, TEXT_SECONDARY
from .cyberdaemon_logo import asset


# ============================================================
# SYSTEM VOLUME
# ============================================================

def get_system_volume():
    """Read the real system volume from the default PipeWire/PulseAudio sink."""
    try:
        result = subprocess.run(
            [
                "wpctl",
                "get-volume",
                "@DEFAULT_AUDIO_SINK@",
            ],
            capture_output=True,
            text=True,
            timeout=1.0,
            check=False,
        )

        if result.returncode != 0:
            return None

        parts = result.stdout.strip().split()

        if not parts:
            return None

        value = float(parts[-1])
        percent = round(value * 100)

        return max(0, min(100, percent))

    except (
        FileNotFoundError,
        ValueError,
        subprocess.SubprocessError,
    ):
        return None


# ============================================================
# CYBER WAVEFORM
# ============================================================

class WaveformWidget(QWidget):
    """Layered neon cyberpunk audio waveform."""

    def __init__(self, parent=None):
        super().__init__(parent)

        self.setMinimumHeight(48)
        self.setMaximumHeight(56)

        self._phase = 0.0

        self._timer = QTimer(self)
        self._timer.setInterval(45)
        self._timer.timeout.connect(self._animate)
        self._timer.start()

    def _animate(self):
        self._phase += 0.075
        if self._phase > math.tau:
            self._phase -= math.tau

        self.update()

    def paintEvent(self, event):
        del event

        painter = QPainter(self)
        try:
            painter.setRenderHint(
                QPainter.Antialiasing,
                True,
            )

            width = float(self.width())
            height = float(self.height())

            if width <= 10 or height <= 10:
                return

            center = height / 2.0
            left = 5.0
            right = width - 5.0

            # ----------------------------------------------------
            # Faint horizontal energy line
            # ----------------------------------------------------
            beam = QPen("#5C246D")
            beam.setWidth(1)
            painter.setPen(beam)
            painter.drawLine(
                QPointF(left, center),
                QPointF(right, center),
            )

            # ----------------------------------------------------
            # Reference-inspired envelope.
            # Several broad, organic peaks instead of triangles.
            # ----------------------------------------------------
            def envelope(x):
                return (
                    0.12
                    * math.exp(
                        -((x - 0.20) / 0.12) ** 2
                    )
                    + 0.46
                    * math.exp(
                        -((x - 0.34) / 0.075) ** 2
                    )
                    + 0.74
                    * math.exp(
                        -((x - 0.49) / 0.095) ** 2
                    )
                    + 0.53
                    * math.exp(
                        -((x - 0.63) / 0.085) ** 2
                    )
                    + 0.68
                    * math.exp(
                        -((x - 0.78) / 0.11) ** 2
                    )
                )

            # ----------------------------------------------------
            # 21 fine layered traces.
            # The traces are deliberately very close together,
            # producing the dense neon-wire look of the reference.
            # ----------------------------------------------------
            trace_count = 21
            samples = max(
                110,
                int(width / 2),
            )

            for trace_index in range(trace_count):
                layer = (
                    trace_index
                    - (trace_count - 1) / 2.0
                )

                path = QPainterPath()

                for sample in range(samples):
                    x_norm = sample / (samples - 1)
                    x = (
                        left
                        + x_norm * (right - left)
                    )

                    env = envelope(x_norm)

                    # Moving phase makes the signal feel alive
                    # without changing the surrounding UI.
                    phase = (
                        x_norm * 8.0
                        - self._phase
                        + layer * 0.16
                    )

                    wave = (
                        math.sin(phase)
                        * 0.34
                        + math.sin(
                            phase * 1.73 + 0.8
                        )
                        * 0.11
                    )

                    # Narrow central core plus broad outer movement.
                    amplitude = (
                        env
                        * height
                        * 0.47
                        * (1.0 + layer * 0.018)
                    )

                    # Tiny layered separation.
                    y = (
                        center
                        + wave * amplitude
                        + layer * 0.62
                    )

                    point = QPointF(x, y)

                    if sample == 0:
                        path.moveTo(point)
                    else:
                        path.lineTo(point)

                pen = QPen()

                if trace_index < 7:
                    pen.setColor("#4A35FF")
                elif trace_index < 14:
                    pen.setColor("#267CFF")
                else:
                    pen.setColor("#C52DFF")

                pen.setWidth(1)
                painter.setPen(pen)
                painter.drawPath(path)

            # ----------------------------------------------------
            # Bright central filament.
            # ----------------------------------------------------
            core = QPainterPath()

            for sample in range(samples):
                x_norm = sample / (samples - 1)
                x = (
                    left
                    + x_norm * (right - left)
                )

                env = envelope(x_norm)

                wave = (
                    math.sin(
                        x_norm * 11.0
                        - self._phase * 1.35
                    )
                    * 0.22
                    + math.sin(
                        x_norm * 23.0
                        + self._phase
                    )
                    * 0.06
                )

                y = (
                    center
                    + wave * env * height * 0.34
                )

                point = QPointF(x, y)

                if sample == 0:
                    core.moveTo(point)
                else:
                    core.lineTo(point)

            core_pen = QPen("#DFFFFF")
            core_pen.setWidth(1)
            painter.setPen(core_pen)
            painter.drawPath(core)

        finally:
            painter.end()


# ============================================================
# CYBER CARD
# ============================================================

class CyberCard(QFrame):
    """
    CyberDaemon card.

    The target design deliberately uses TWO frames:
      1. rounded magenta outer frame
      2. cyan/angular inner frame

    The inner frame is painted instead of using a normal stylesheet
    so the corners and cut-outs stay visually consistent.
    """

    def __init__(
        self,
        title,
        accent=CYAN,
        icon="",
        parent=None,
    ):
        super().__init__(parent)

        self.accent = accent
        self.setObjectName("cyberCard")
        self.setAttribute(Qt.WA_StyledBackground, True)

        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(
            16,
            12,
            16,
            12,
        )
        self.layout.setSpacing(5)

        header = QHBoxLayout()
        header.setContentsMargins(7, 0, 7, 0)
        header.setSpacing(9)

        if icon:
            icon_label = QLabel(icon)
            icon_label.setAlignment(Qt.AlignCenter)
            icon_label.setStyleSheet(
                f"""
                QLabel {{
                    color: {CYAN};
                    background: transparent;
                    border: none;
                    font-size: 22px;
                    font-weight: 400;
                }}
                """
            )
            header.addWidget(icon_label)

        label = QLabel(title)
        label.setStyleSheet(
            f"""
            QLabel {{
                color: {CYAN};
                background: transparent;
                border: none;
                font-size: 12px;
                font-weight: 900;
                letter-spacing: 2px;
            }}
            """
        )

        header.addWidget(label)

        line = QFrame()
        line.setFixedHeight(2)
        line.setStyleSheet(
            f"""
            QFrame {{
                background: {accent};
                border: none;
            }}
            """
        )

        header.addSpacing(4)
        header.addWidget(line, 1)

        self.layout.addLayout(header)

    def add_widget(self, widget):
        self.layout.addWidget(widget)

    def paintEvent(self, event):
        del event

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        rect = QRectF(self.rect()).adjusted(
            1.0,
            1.0,
            -1.0,
            -1.0,
        )

        # ----------------------------------------------------
        # OUTER MAGENTA FRAME
        # ----------------------------------------------------

        outer_pen = QPen(MAGENTA)
        outer_pen.setWidth(2)
        painter.setPen(outer_pen)
        painter.setBrush(QBrush("#050b10"))
        painter.drawRoundedRect(
            rect,
            15,
            15,
        )

        # ----------------------------------------------------
        # INNER ANGULAR FRAME
        # ----------------------------------------------------

        inner = rect.adjusted(
            9.0,
            9.0,
            -9.0,
            -9.0,
        )

        inner_pen = QPen("#087f9c")
        inner_pen.setWidth(1)

        painter.setPen(inner_pen)
        painter.setBrush(Qt.NoBrush)

        cut = 13.0

        path = [
            QPointF(inner.left() + cut, inner.top()),
            QPointF(inner.right() - 42, inner.top()),
            QPointF(inner.right(), inner.top() + 18),
            QPointF(inner.right(), inner.bottom() - cut),
            QPointF(inner.right() - cut, inner.bottom()),
            QPointF(inner.left() + 42, inner.bottom()),
            QPointF(inner.left(), inner.bottom() - 18),
            QPointF(inner.left(), inner.top() + cut),
            QPointF(inner.left() + cut, inner.top()),
        ]

        for index in range(len(path) - 1):
            painter.drawLine(
                path[index],
                path[index + 1],
            )

        # Small cyan technical accent on upper-right edge.
        accent_pen = QPen(CYAN)
        accent_pen.setWidth(2)
        painter.setPen(accent_pen)

        painter.drawLine(
            QPointF(
                inner.right() - 65,
                inner.top(),
            ),
            QPointF(
                inner.right() - 20,
                inner.top(),
            ),
        )

        # Small magenta glow-like lower edge.
        glow_pen = QPen(MAGENTA)
        glow_pen.setWidth(1)
        painter.setPen(glow_pen)

        painter.drawLine(
            QPointF(
                inner.left() + 22,
                inner.bottom(),
            ),
            QPointF(
                inner.left() + 75,
                inner.bottom(),
            ),
        )

        painter.end()


# ============================================================
# OVERVIEW
# ============================================================

class OverviewPage(QWidget):

    def __init__(self, parent=None):
        super().__init__(parent)

        self.setObjectName("overviewPage")

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)

        # ====================================================
        # PAGE HEADER
        # ====================================================

        header = QHBoxLayout()
        header.setContentsMargins(2, 0, 2, 2)
        header.setSpacing(12)

        header_titles = QVBoxLayout()
        header_titles.setSpacing(3)

        title = QLabel("DEVICE OVERVIEW")
        title.setObjectName("pageTitle")
        title.setStyleSheet(
            """
            QLabel {
                color: #eafaff;
                font-size: 29px;
                font-weight: 900;
                letter-spacing: 1.2px;
                background: transparent;
            }
            """
        )

        subtitle = QLabel("CONNECTED DEVICE  //  LIVE SYSTEM STATUS")
        subtitle.setStyleSheet(
            f"""
            QLabel {{
                color: {CYAN};
                font-size: 9px;
                font-weight: 900;
                letter-spacing: 2.4px;
                background: transparent;
            }}
            """
        )

        header_titles.addWidget(title)
        header_titles.addWidget(subtitle)
        header.addLayout(header_titles)
        header.addStretch(1)

        header_tagline = QLabel("PLAY  /  CONTROL  /  ENJOY")
        header_tagline.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        header_tagline.setStyleSheet(
            f"""
            QLabel {{
                color: {MAGENTA};
                font-size: 10px;
                font-weight: 900;
                letter-spacing: 2.1px;
                background: transparent;
            }}
            """
        )
        header.addWidget(header_tagline)
        root.addLayout(header)

        # ====================================================
        # MAIN WIDE DASHBOARD
        # ====================================================

        dashboard = QGridLayout()
        dashboard.setContentsMargins(0, 0, 0, 0)
        dashboard.setHorizontalSpacing(12)
        dashboard.setVerticalSpacing(12)
        dashboard.setColumnStretch(0, 108)
        dashboard.setColumnStretch(1, 100)
        dashboard.setRowStretch(0, 115)
        dashboard.setRowStretch(1, 78)

        # ====================================================
        # HERO / CONNECTED HEADSET
        # ====================================================

        hero = CyberCard(
            "CONNECTED DEVICE  //  HS80 MAX",
            CYAN,
            "◇",
        )
        hero_body = QWidget()
        hero_layout = QHBoxLayout(hero_body)
        hero_layout.setContentsMargins(5, 5, 5, 5)
        hero_layout.setSpacing(12)

        visual_column = QVBoxLayout()
        visual_column.setContentsMargins(0, 0, 0, 0)
        visual_column.setSpacing(5)

        visual = QLabel()
        visual.setAlignment(Qt.AlignCenter)
        visual.setMinimumWidth(150)
        visual.setMinimumHeight(190)
        headset_pixmap = QPixmap(str(asset("hs80_max.png")))
        if not headset_pixmap.isNull():
            visual.setPixmap(
                headset_pixmap.scaled(
                    250,
                    245,
                    Qt.KeepAspectRatio,
                    Qt.SmoothTransformation,
                )
            )
        visual_column.addWidget(visual, 1)

        brand = QLabel("CORSAIR")
        brand.setAlignment(Qt.AlignCenter)
        brand.setStyleSheet(
            """
            QLabel {
                color: #eafaff;
                font-size: 10px;
                font-weight: 900;
                letter-spacing: 3px;
                background: transparent;
            }
            """
        )
        visual_column.addWidget(brand)
        hero_layout.addLayout(visual_column, 5)

        details = QVBoxLayout()
        details.setContentsMargins(2, 5, 2, 5)
        details.setSpacing(8)

        model = QLabel(
            '<span style="color:#00eaff;">HS80</span> '
            '<span style="color:#ff00b8;">MAX</span>'
        )
        model.setStyleSheet(
            """
            QLabel {
                color: #eafaff;
                font-size: 29px;
                font-weight: 900;
                letter-spacing: 1.3px;
                background: transparent;
            }
            """
        )
        details.addWidget(model)

        model_description = QLabel("PREMIUM WIRELESS GAMING HEADSET")
        model_description.setWordWrap(True)
        model_description.setStyleSheet(
            f"""
            QLabel {{
                color: {TEXT_SECONDARY};
                font-size: 9px;
                font-weight: 800;
                letter-spacing: 1.5px;
                background: transparent;
            }}
            """
        )
        details.addWidget(model_description)

        status_heading = QLabel("DEVICE STATUS")
        status_heading.setStyleSheet(
            f"""
            QLabel {{
                color: {CYAN};
                font-size: 9px;
                font-weight: 900;
                letter-spacing: 1.8px;
                background: transparent;
            }}
            """
        )
        details.addSpacing(7)
        details.addWidget(status_heading)

        self.device_status_value = self._make_value_box(
            "●  CONNECTED",
            green=True,
            compact=True,
        )
        self.device_status_value.setMinimumWidth(130)
        self.device_status_value.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        details.addWidget(self.device_status_value, 0, Qt.AlignLeft)

        device_note = QLabel("USB WIRELESS RECEIVER")
        device_note.setStyleSheet(
            f"""
            QLabel {{
                color: {TEXT_SECONDARY};
                font-size: 9px;
                font-weight: 800;
                letter-spacing: 1.2px;
                background: transparent;
            }}
            """
        )
        details.addSpacing(5)
        details.addWidget(device_note)
        details.addStretch(1)

        hero_layout.addLayout(details, 5)
        hero.add_widget(hero_body)
        dashboard.addWidget(hero, 0, 0)

        # ====================================================
        # LIVE STATUS GRID
        # ====================================================

        status_panel = QWidget()
        status_grid = QGridLayout(status_panel)
        status_grid.setContentsMargins(0, 0, 0, 0)
        status_grid.setHorizontalSpacing(12)
        status_grid.setVerticalSpacing(12)
        status_grid.setRowStretch(0, 1)
        status_grid.setRowStretch(1, 1)
        status_grid.setColumnStretch(0, 1)
        status_grid.setColumnStretch(1, 1)

        # ----------------------------------------------------
        # BATTERY
        # ----------------------------------------------------

        battery = CyberCard("POWER  //  BATTERY", CYAN, "▣")
        battery.layout.setContentsMargins(14, 10, 14, 12)

        self.battery_value = QLabel("--%")
        self.battery_value.setStyleSheet(
            f"""
            QLabel {{
                color: {CYAN};
                font-size: 34px;
                font-weight: 900;
                background: transparent;
            }}
            """
        )

        self.battery_bar = self._make_progress_bar()
        self.battery_bar.setFixedHeight(15)

        self.battery_status = QLabel("WAITING FOR DEVICE")
        self.battery_status.setStyleSheet(
            f"""
            QLabel {{
                color: {TEXT_SECONDARY};
                font-size: 9px;
                font-weight: 900;
                letter-spacing: 1px;
                background: transparent;
            }}
            """
        )

        battery.add_widget(self.battery_value)
        battery.add_widget(self.battery_bar)
        battery.add_widget(self.battery_status)
        status_grid.addWidget(battery, 0, 0)

        # ----------------------------------------------------
        # SYSTEM AUDIO
        # ----------------------------------------------------

        volume = CyberCard("AUDIO  //  SYSTEM VOLUME", MAGENTA, "◖")
        volume.layout.setContentsMargins(14, 10, 14, 12)

        self.volume_value = QLabel("--%")
        self.volume_value.setStyleSheet(
            f"""
            QLabel {{
                color: {CYAN};
                font-size: 34px;
                font-weight: 900;
                background: transparent;
            }}
            """
        )

        self.volume_bar = self._make_progress_bar()
        self.volume_bar.setFixedHeight(15)

        self.volume_status = QLabel("CHECKING AUDIO")
        self.volume_status.setStyleSheet(
            f"""
            QLabel {{
                color: {TEXT_SECONDARY};
                font-size: 9px;
                font-weight: 900;
                letter-spacing: 1px;
                background: transparent;
            }}
            """
        )

        volume.add_widget(self.volume_value)
        volume.add_widget(self.volume_bar)
        volume.add_widget(self.volume_status)
        status_grid.addWidget(volume, 0, 1)

        # ----------------------------------------------------
        # MICROPHONE / EXISTING CYBER WAVEFORM
        # ----------------------------------------------------

        microphone = CyberCard("MICROPHONE  //  FLIP TO MUTE", CYAN, "♧")
        microphone.layout.setContentsMargins(14, 10, 14, 12)

        self.mic_status = QLabel("●  WAITING")
        self.mic_status.setStyleSheet(
            f"""
            QLabel {{
                color: {TEXT_SECONDARY};
                font-size: 20px;
                font-weight: 900;
                background: transparent;
            }}
            """
        )

        waveform_frame = QFrame()
        waveform_frame.setMinimumHeight(48)
        waveform_frame.setMaximumHeight(58)
        waveform_frame.setStyleSheet(
            """
            QFrame {
                background: #02070b;
                border: 1px solid #087f9c;
                border-radius: 8px;
            }
            """
        )

        waveform_layout = QVBoxLayout(waveform_frame)
        waveform_layout.setContentsMargins(6, 2, 6, 2)
        waveform = WaveformWidget()
        waveform_layout.addWidget(waveform)

        mic_detail_title = QLabel("MICROPHONE BOOM STATUS")
        mic_detail_title.setStyleSheet(
            f"""
            QLabel {{
                color: {TEXT_SECONDARY};
                font-size: 8px;
                font-weight: 900;
                letter-spacing: 1.2px;
                background: transparent;
            }}
            """
        )

        mic_detail = QLabel("FLIP-TO-MUTE  //  DETECTED")
        mic_detail.setStyleSheet(
            f"""
            QLabel {{
                color: {TEXT_SECONDARY};
                font-size: 9px;
                font-weight: 700;
                background: transparent;
            }}
            """
        )

        microphone.add_widget(self.mic_status)
        microphone.add_widget(waveform_frame)
        microphone.add_widget(mic_detail_title)
        microphone.add_widget(mic_detail)
        status_grid.addWidget(microphone, 1, 0)

        # ----------------------------------------------------
        # DEVICE / RECEIVER DETAILS
        # ----------------------------------------------------

        device = CyberCard("SYSTEM  //  DEVICE", CYAN, "▣")
        device.layout.setContentsMargins(14, 10, 14, 12)

        self.firmware_value = self._make_value_box("--", compact=True)
        self.connection_value = self._make_value_box(
            "USB RECEIVER",
            compact=True,
        )
        self.auto_shutdown_value = self._make_value_box(
            "NOT VERIFIED",
            compact=True,
        )

        self._add_device_row(device, "FIRMWARE", self.firmware_value)
        self._add_device_row(device, "CONNECTION", self.connection_value)
        self._add_device_row(device, "AUTO POWER-OFF", self.auto_shutdown_value)

        receiver_row = QHBoxLayout()
        receiver_row.setSpacing(6)

        receiver_label = QLabel("RECEIVER")
        receiver_label.setStyleSheet(
            f"""
            QLabel {{
                color: {TEXT_SECONDARY};
                font-size: 8px;
                font-weight: 900;
                letter-spacing: 1px;
                background: transparent;
            }}
            """
        )

        self.receiver_overview = self._make_value_box(
            "●  CONNECTED",
            green=True,
            compact=True,
        )
        self.receiver_link = self._make_value_box(
            "2.4 GHz",
            compact=True,
        )
        receiver_row.addWidget(receiver_label)
        receiver_row.addStretch(1)
        receiver_row.addWidget(self.receiver_overview)
        receiver_row.addWidget(self.receiver_link)
        device.layout.addLayout(receiver_row)

        status_grid.addWidget(device, 1, 1)

        dashboard.addWidget(status_panel, 0, 1)

        # ====================================================
        # AUDIO CHAIN
        # ====================================================

        audio_chain = CyberCard("ACTIVE AUDIO CHAIN", CYAN, "⌁")
        audio_chain.layout.setContentsMargins(14, 10, 14, 12)

        self.audio_chain_values = {}
        for name in ("EQUALIZER", "7.1 SURROUND", "HRIR", "PIPEWIRE DSP"):
            value = self._make_value_box("NOT VERIFIED", compact=True)
            value.setMinimumWidth(112)
            self.audio_chain_values[name] = value
            self._add_device_row(audio_chain, name, value)

        dashboard.addWidget(audio_chain, 1, 0)

        # ====================================================
        # ACTIVE PROFILE / AUDIO CONFIGURATION
        # ====================================================

        audio_config = CyberCard("PROFILE  //  AUDIO CONFIGURATION", MAGENTA, "≋")
        audio_config.layout.setContentsMargins(14, 10, 14, 12)

        self.audio_config_values = {}
        for name in ("ACTIVE PROFILE", "LFE / BASS", "SIDETONE"):
            value = self._make_value_box("NOT VERIFIED", compact=True)
            value.setMinimumWidth(112)
            self.audio_config_values[name] = value
            self._add_device_row(audio_config, name, value)

        dashboard.addWidget(audio_config, 1, 1)

        root.addLayout(dashboard, 1)

        # ====================================================
        # LIVE SYSTEM VOLUME
        # ====================================================

        self.volume_timer = QTimer(self)
        self.volume_timer.setInterval(250)
        self.volume_timer.timeout.connect(self.update_system_volume)
        self.volume_timer.start()
        self.update_system_volume()

    # ========================================================
    # HELPERS
    # ========================================================

    def _make_progress_bar(self):
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(0)
        bar.setTextVisible(False)
        bar.setFixedHeight(22)

        bar.setStyleSheet(
            f"""
            QProgressBar {{
                background: #02070b;
                border: 1px solid #087f9c;
                border-radius: 7px;
            }}

            QProgressBar::chunk {{
                background: {CYAN};
                border-radius: 5px;
                margin: 2px;
            }}
            """
        )

        return bar

    def _make_value_box(
        self,
        text,
        green=False,
        compact=False,
    ):
        color = GREEN if green else "#e9f7ff"
        font_size = 12 if compact else 13
        padding = "3px 7px" if compact else "5px 9px"

        label = QLabel(text)
        label.setAlignment(Qt.AlignCenter)
        label.setStyleSheet(
            f"""
            QLabel {{
                color: {color};
                font-size: {font_size}px;
                font-weight: 900;
                background: #061118;
                border: 1px solid #087f9c;
                border-radius: 7px;
                padding: {padding};
            }}
            """
        )

        return label

    def _add_device_row(
        self,
        card,
        name,
        value_widget,
    ):
        row = QHBoxLayout()
        row.setSpacing(8)

        label = QLabel(name)
        label.setStyleSheet(
            f"""
            QLabel {{
                color: {TEXT_SECONDARY};
                font-size: 10px;
                font-weight: 800;
                background: transparent;
            }}
            """
        )

        row.addWidget(label)
        row.addStretch()
        row.addWidget(value_widget)

        card.layout.addLayout(row)

    def set_auto_shutdown_status(self, enabled, minutes=None):
        """Display the configured automatic shutdown state."""
        if not enabled:
            display = "OFF"
            color = TEXT_SECONDARY
        elif minutes is None:
            display = "ON"
            color = GREEN
        else:
            try:
                minutes = int(minutes)
            except (TypeError, ValueError):
                display = "ON"
                color = GREEN
            else:
                if minutes <= 0:
                    display = "ON"
                elif minutes < 60:
                    display = f"{minutes} MIN"
                else:
                    hours = minutes / 60
                    if hours.is_integer():
                        display = f"{int(hours)} H"
                    else:
                        display = f"{hours:g} H"
                color = GREEN

        self.auto_shutdown_value.setText(display)
        self.auto_shutdown_value.setStyleSheet(
            f"""
            QLabel {{
                color: {color};
                font-size: 12px;
                font-weight: 900;
                background: #061118;
                border: 1px solid #087f9c;
                border-radius: 7px;
                padding: 3px 7px;
            }}
            """
        )

    # ========================================================
    # LIVE SYSTEM VOLUME
    # ========================================================

    def update_system_volume(self):
        """Update the volume display from the real system volume."""

        volume = get_system_volume()

        if volume is None:
            self.volume_value.setText("--%")
            self.volume_bar.setValue(0)
            self.volume_status.setText(
                "UNAVAILABLE"
            )
            self.volume_status.setStyleSheet(
                f"""
                QLabel {{
                    color: {MAGENTA};
                    font-size: 12px;
                    font-weight: 900;
                    background: transparent;
                }}
                """
            )
            return

        self.volume_value.setText(
            f"{volume}%"
        )

        self.volume_bar.setValue(volume)

        self.volume_status.setText(
            "ACTIVE"
        )
        self.volume_status.setStyleSheet(
            f"""
            QLabel {{
                color: {GREEN};
                font-size: 12px;
                font-weight: 900;
                background: transparent;
            }}
            """
        )

    # ========================================================
    # AUDIO STATUS CARDS
    # ========================================================

    def _set_audio_value(self, values, key, value):
        """Update one audio overview value without inventing a fallback."""
        label = values.get(key)
        if label is None:
            return

        display = (
            "NOT VERIFIED"
            if value is None or str(value).strip() == ""
            else str(value)
        )
        label.setText(display)

        normalized = display.strip().upper()
        if normalized in {
            "ACTIVE",
            "ON",
            "READY",
            "LOADED",
            "CONNECTED",
        }:
            color = GREEN
        elif normalized in {
            "OFF",
            "DISABLED",
            "INACTIVE",
            "NOT LOADED",
            "UNAVAILABLE",
        }:
            color = TEXT_SECONDARY
        else:
            color = "#e9f7ff"

        label.setStyleSheet(
            f"""
            QLabel {{
                color: {color};
                font-size: 13px;
                font-weight: 900;
                background: #061118;
                border: 1px solid #087f9c;
                border-radius: 7px;
                padding: 5px 9px;
            }}
            """
        )

    def set_audio_chain_status(
        self,
        *,
        equalizer=None,
        surround=None,
        hrir=None,
        pipewire_dsp=None,
    ):
        """Receive verified runtime state for the Audio Chain card."""
        self._set_audio_value(
            self.audio_chain_values,
            "EQUALIZER",
            equalizer,
        )
        self._set_audio_value(
            self.audio_chain_values,
            "7.1 SURROUND",
            surround,
        )
        self._set_audio_value(
            self.audio_chain_values,
            "HRIR",
            hrir,
        )
        self._set_audio_value(
            self.audio_chain_values,
            "PIPEWIRE DSP",
            pipewire_dsp,
        )

    def set_audio_configuration(
        self,
        *,
        active_profile=None,
        lfe_bass=None,
        sidetone=None,
    ):
        """Receive active profile configuration for the Overview card."""
        self._set_audio_value(
            self.audio_config_values,
            "ACTIVE PROFILE",
            active_profile,
        )
        self._set_audio_value(
            self.audio_config_values,
            "LFE / BASS",
            lfe_bass,
        )
        self._set_audio_value(
            self.audio_config_values,
            "SIDETONE",
            sidetone,
        )

    # ========================================================
    # LIVE HARDWARE STATUS
    # ========================================================

    def update_status(self, status):
        """Update the overview with live HS80 MAX data."""

        if status.battery is not None:
            self.battery_value.setText(
                f"{status.battery}%"
            )

            self.battery_bar.setValue(
                status.battery
            )

            self.battery_status.setText(
                "ONLINE"
            )

        if status.microphone_muted is not None:
            if status.microphone_muted:
                self.mic_status.setText(
                    "●  MUTED"
                )
                self.mic_status.setStyleSheet(
                    f"""
                    QLabel {{
                        color: {MAGENTA};
                        font-size: 27px;
                        font-weight: 900;
                        background: transparent;
                    }}
                    """
                )
            else:
                self.mic_status.setText(
                    "●  ACTIVE"
                )
                self.mic_status.setStyleSheet(
                    f"""
                    QLabel {{
                        color: {GREEN};
                        font-size: 27px;
                        font-weight: 900;
                        background: transparent;
                    }}
                    """
                )

        if status.firmware:
            self.firmware_value.setText(
                status.firmware
            )

        self.receiver_overview.setText(
            "●  CONNECTED"
        )

        self.receiver_overview.setStyleSheet(
            f"""
            QLabel {{
                color: {GREEN};
                font-size: 9px;
                font-weight: 900;
                background: #061118;
                border: 1px solid #087f9c;
                border-radius: 4px;
                padding: 7px;
            }}
            """
        )

        self.device_status_value.setText(
            "●  CONNECTED"
        )

        self.device_status_value.setStyleSheet(
            f"""
            QLabel {{
                color: {GREEN};
                font-size: 13px;
                font-weight: 900;
                background: #061118;
                border: 1px solid #087f9c;
                border-radius: 7px;
                padding: 5px 9px;
            }}
            """
        )

    # ========================================================
    # CONNECTION
    # ========================================================

    def set_connection_status(self, connected):
        """Update connection indicators."""

        if connected:
            self.receiver_overview.setText(
                "●  CONNECTED"
            )

            self.receiver_overview.setStyleSheet(
                f"""
                QLabel {{
                    color: {GREEN};
                    font-size: 9px;
                    font-weight: 900;
                    background: #061118;
                    border: 1px solid #087f9c;
                    border-radius: 4px;
                    padding: 7px;
                }}
                """
            )

            self.receiver_link.setText(
                "2.4 GHz"
            )

            self.device_status_value.setText(
                "●  CONNECTED"
            )

            self.device_status_value.setStyleSheet(
                f"""
                QLabel {{
                    color: {GREEN};
                    font-size: 13px;
                    font-weight: 900;
                    background: #061118;
                    border: 1px solid #087f9c;
                    border-radius: 7px;
                    padding: 5px 9px;
                }}
                """
            )

        else:
            # The USB receiver can stay connected while the headset itself
            # is powered off. Clear all headset-specific live data so the
            # overview never shows stale hardware values.
            self.battery_value.setText(
                "--%"
            )
            self.battery_bar.setValue(
                0
            )
            self.battery_status.setText(
                "OFFLINE"
            )

            self.mic_status.setText(
                "●  WAITING"
            )
            self.mic_status.setStyleSheet(
                f"""
                QLabel {{
                    color: {TEXT_SECONDARY};
                    font-size: 27px;
                    font-weight: 900;
                    background: transparent;
                }}
                """
            )

            self.firmware_value.setText(
                "--"
            )

            self.receiver_overview.setText(
                "●  OFFLINE"
            )

            self.receiver_overview.setStyleSheet(
                f"""
                QLabel {{
                    color: {MAGENTA};
                    font-size: 9px;
                    font-weight: 900;
                    background: #061118;
                    border: 1px solid #087f9c;
                    border-radius: 4px;
                    padding: 7px;
                }}
                """
            )

            self.receiver_link.setText(
                "OFFLINE"
            )

            self.device_status_value.setText(
                "●  OFFLINE"
            )

            self.device_status_value.setStyleSheet(
                f"""
                QLabel {{
                    color: {MAGENTA};
                    font-size: 13px;
                    font-weight: 900;
                    background: #061118;
                    border: 1px solid #087f9c;
                    border-radius: 7px;
                    padding: 5px 9px;
                }}
                """
            )
