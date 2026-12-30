
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from hardware.profiles import ProfileManager
from hardware.sound_library import SoundLibrary


EFFECTS = [
    "Static",
    "Breathing",
    "Color Shift",
    "Color Pulse",
    "Rainbow",
    "Watercolor",
    "Spiral",
]


PROFILE_SLIDER_COLORS = (
    (0.00, "#43c66b"),
    (0.35, "#29a9d8"),
    (0.70, "#9362d8"),
    (1.00, "#ef4141"),
)


class CyberCard(QFrame):
    """CyberDaemon double-frame container."""

    def __init__(self, title=None, accent="#00E5FF", parent=None):
        super().__init__(parent)

        self.setObjectName("cyberCard")
        self.setStyleSheet(
            "QFrame#cyberCard {"
            " background: #090C14;"
            " border: 1px solid #FF00C8;"
            " border-radius: 14px;"
            "}"
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(0)

        self.inner = QFrame()
        self.inner.setObjectName("cyberCardInner")
        self.inner.setStyleSheet(
            "QFrame#cyberCardInner {"
            " background: #0B0F18;"
            " border: 1px solid #00E5FF;"
            " border-radius: 10px;"
            "}"
        )

        self.inner_layout = QVBoxLayout(self.inner)
        self.inner_layout.setContentsMargins(16, 14, 16, 14)
        self.inner_layout.setSpacing(9)

        outer.addWidget(self.inner)

        if title:
            header = QHBoxLayout()
            header.setSpacing(8)

            label = QLabel(title)
            label.setObjectName("cyberCardTitle")

            font = QFont("Orbitron")
            font.setBold(True)
            font.setPointSize(9)

            label.setFont(font)
            label.setStyleSheet(
                f"color: {accent}; letter-spacing: 1px;"
            )

            header.addWidget(label)
            header.addStretch()

            line = QFrame()
            line.setFixedHeight(1)
            line.setStyleSheet(
                f"background: {accent}; border: none;"
            )

            header.addWidget(line, 1)
            self.inner_layout.addLayout(header)

    def add_widget(self, widget, stretch=0):
        self.inner_layout.addWidget(widget, stretch)

    def add_layout(self, layout):
        self.inner_layout.addLayout(layout)

    def add_spacing(self, value):
        self.inner_layout.addSpacing(value)

    def add_stretch(self, stretch=1):
        self.inner_layout.addStretch(stretch)


class ProfilesPage(QWidget):
    """Central management page for CyberDaemon software profiles."""

    profile_activated = Signal(object)
    lighting_apply_requested = Signal(int, int, int, int, str)
    surround_changed = Signal(object, bool)
    lfe_gain_changed = Signal(object, float)
    sidetone_changed = Signal(object, int)
    microphone_boost_changed = Signal(object, int)
    sound_changed = Signal(object, str)

    def __init__(
        self,
        profile_manager=None,
        sound_library=None,
        parent=None,
    ):
        super().__init__(parent)

        self.profile_manager = (
            profile_manager
            if profile_manager is not None
            else ProfileManager()
        )

        self.sound_library = (
            sound_library
            if sound_library is not None
            else SoundLibrary()
        )

        self._loading = False
        self._selected_profile = None
        self._surround_available = True

        self._build_ui()
        self.refresh_profiles()

    # ============================================================
    # UI
    # ============================================================

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(30, 26, 30, 30)
        root.setSpacing(7)

        title = QLabel("PROFILES")
        title.setObjectName("pageTitle")

        title_font = QFont("Orbitron")
        title_font.setBold(True)
        title_font.setPointSize(28)
        title_font.setLetterSpacing(
            QFont.AbsoluteSpacing,
            1.2,
        )
        title.setFont(title_font)

        subtitle = QLabel(
            "SYSTEM // COMPLETE SOFTWARE PROFILE"
        )
        subtitle.setObjectName("eyebrow")

        root.addWidget(title)
        root.addWidget(subtitle)
        root.addSpacing(14)

        body = QHBoxLayout()
        body.setSpacing(14)

        # --------------------------------------------------------
        # LEFT: PROFILE DATABASE
        # --------------------------------------------------------

        left_card = CyberCard(
            "PROFILE DATABASE // SAVED CONFIGURATIONS",
            "#FF00C8",
        )
        left_card.setMinimumWidth(255)
        left_card.setMaximumWidth(330)

        self.profile_list = QListWidget()
        self.profile_list.setObjectName("profileList")
        self.profile_list.setMinimumWidth(230)

        self.profile_list.setStyleSheet(
            "QListWidget {"
            " background: #070A11;"
            " border: 1px solid #243242;"
            " border-radius: 8px;"
            " padding: 5px;"
            " outline: none;"
            "}"
            "QListWidget::item {"
            " padding: 11px 10px;"
            " margin: 2px 0;"
            " border-radius: 6px;"
            " color: #C8D5E2;"
            "}"
            "QListWidget::item:hover {"
            " background: #111A26;"
            "}"
            "QListWidget::item:selected {"
            " background: #171326;"
            " color: #00E5FF;"
            " border-left: 2px solid #FF00C8;"
            "}"
        )

        self.profile_list.currentRowChanged.connect(
            self._profile_selected
        )

        self.profile_list.itemChanged.connect(
            self._profile_name_changed
        )

        left_card.add_widget(
            self.profile_list,
            1,
        )

        buttons = QHBoxLayout()
        buttons.setSpacing(6)

        self.new_button = QPushButton("+ NEW")
        self.new_button.clicked.connect(
            self._new_profile
        )

        self.rename_button = QPushButton("RENAME")
        self.rename_button.clicked.connect(
            self._rename_profile
        )

        self.delete_button = QPushButton("DELETE")
        self.delete_button.clicked.connect(
            self._delete_profile
        )

        for button in (
            self.new_button,
            self.rename_button,
            self.delete_button,
        ):
            button.setMinimumHeight(34)
            buttons.addWidget(button)

        left_card.add_layout(buttons)
        body.addWidget(left_card, 0)

        # --------------------------------------------------------
        # CENTER: PROFILE CONFIGURATION
        # --------------------------------------------------------

        center = CyberCard(
            "PROFILE CONFIGURATION MATRIX",
            "#00E5FF",
        )

        center_layout = center.inner_layout

        header = QHBoxLayout()

        self.profile_name = QLabel("PROFILE")
        self.profile_name.setObjectName("pageTitle")

        self.active_label = QLabel("● ACTIVE")
        self.active_label.setStyleSheet(
            "color: #39FF88;"
            " font-size: 10px;"
            " font-weight: 800;"
        )

        self.set_active_button = QPushButton("SET ACTIVE")
        self.set_active_button.setObjectName("nav")
        self.set_active_button.clicked.connect(
            self._set_active
        )

        header.addWidget(self.profile_name)
        header.addStretch()
        header.addWidget(self.active_label)
        header.addWidget(self.set_active_button)

        center_layout.addLayout(header)

        # --------------------------------------------------------
        # RGB LIGHTING
        # --------------------------------------------------------

        rgb_card = CyberCard(
            "LIGHTING // RGB MATRIX",
            "#FF00C8",
        )

        rgb_row = QHBoxLayout()
        rgb_row.setSpacing(10)

        self.color_button = QPushButton()
        self.color_button.setFixedSize(58, 38)
        self.color_button.clicked.connect(
            self._choose_color
        )

        self.color_hex = QLabel("#000000")
        self.color_hex.setMinimumWidth(90)
        self.color_hex.setStyleSheet(
            "color: #00E5FF; font-weight: 800;"
        )

        rgb_row.addWidget(self.color_button)
        rgb_row.addWidget(self.color_hex)

        effect_label = QLabel("EFFECT")
        effect_label.setObjectName("eyebrow")

        self.effect_combo = QComboBox()
        self.effect_combo.addItems(EFFECTS)
        self.effect_combo.currentTextChanged.connect(
            self._effect_changed
        )

        rgb_row.addSpacing(12)
        rgb_row.addWidget(effect_label)
        rgb_row.addWidget(self.effect_combo, 1)

        rgb_card.add_layout(rgb_row)

        brightness_row = QHBoxLayout()

        brightness_label = QLabel("BRIGHTNESS")
        brightness_label.setObjectName("eyebrow")

        self.brightness_slider = QSlider(Qt.Horizontal)
        self.brightness_slider.setObjectName("profileAudioSlider")
        self.brightness_slider.setRange(0, 100)
        self.brightness_slider.setMinimumHeight(32)
        self.brightness_slider.setCursor(Qt.PointingHandCursor)
        self._style_profile_audio_slider(self.brightness_slider, 100)
        self.brightness_slider.valueChanged.connect(
            self._brightness_changed
        )

        self.brightness_value = QLabel("100 %")
        self.brightness_value.setMinimumWidth(55)
        self.brightness_value.setStyleSheet(
            "color: #00E5FF; font-weight: 800;"
        )

        brightness_row.addWidget(brightness_label)
        brightness_row.addWidget(
            self.brightness_slider,
            1,
        )
        brightness_row.addWidget(self.brightness_value)

        rgb_card.add_layout(brightness_row)
        center_layout.addWidget(rgb_card)

        # --------------------------------------------------------
        # EQ INFORMATION - READ ONLY
        # --------------------------------------------------------

        eq_card = CyberCard(
            "AUDIO // EQUALIZER PROFILE",
            "#00E5FF",
        )

        self.eq_preset_label = QLabel(
            "PRESET // PURE DIRECT"
        )
        self.eq_preset_label.setStyleSheet(
            "color: #00E5FF;"
            " font-size: 12px;"
            " font-weight: 800;"
        )

        self.eq_summary = QLabel(
            "10-BAND EQ // EDIT ON EQUALIZER PAGE"
        )
        self.eq_summary.setWordWrap(True)
        self.eq_summary.setStyleSheet(
            "color: #8092A5;"
            " font-size: 10px;"
            " font-weight: 700;"
        )

        eq_card.add_widget(self.eq_preset_label)
        eq_card.add_widget(self.eq_summary)

        center_layout.addWidget(eq_card)

        # --------------------------------------------------------
        # SIDETONE / SURROUND
        # --------------------------------------------------------

        audio_card = CyberCard(
            "AUDIO // MONITORING & SURROUND",
            "#FF00C8",
        )

        sidetone_row = QHBoxLayout()

        sidetone_label = QLabel("SIDETONE")
        sidetone_label.setObjectName("eyebrow")

        self.sidetone_slider = QSlider(Qt.Horizontal)
        self.sidetone_slider.setObjectName("profileAudioSlider")
        self.sidetone_slider.setRange(0, 100)
        self.sidetone_slider.setMinimumHeight(32)
        self.sidetone_slider.setCursor(Qt.PointingHandCursor)
        self._style_profile_audio_slider(self.sidetone_slider, 0)
        self.sidetone_slider.valueChanged.connect(
            self._sidetone_changed
        )

        self.sidetone_value = QLabel("0 %")
        self.sidetone_value.setMinimumWidth(55)
        self.sidetone_value.setStyleSheet(
            "color: #00E5FF; font-weight: 800;"
        )

        sidetone_row.addWidget(sidetone_label)
        sidetone_row.addWidget(
            self.sidetone_slider,
            1,
        )
        sidetone_row.addWidget(self.sidetone_value)

        audio_card.add_layout(sidetone_row)

        microphone_boost_row = QHBoxLayout()
        microphone_boost_label = QLabel("MICROPHONE BOOST")
        microphone_boost_label.setObjectName("eyebrow")
        microphone_boost_label.setToolTip(
            "Software gain for the HS80 MAX microphone input only: 0 to +10 dB."
        )

        self.microphone_boost_slider = QSlider(Qt.Horizontal)
        self.microphone_boost_slider.setObjectName("profileAudioSlider")
        self.microphone_boost_slider.setRange(0, 100)
        self.microphone_boost_slider.setSingleStep(5)
        self.microphone_boost_slider.setPageStep(5)
        self.microphone_boost_slider.setMinimumHeight(32)
        self.microphone_boost_slider.setCursor(Qt.PointingHandCursor)
        self._style_profile_audio_slider(self.microphone_boost_slider, 0)
        self.microphone_boost_slider.valueChanged.connect(
            self._microphone_boost_changed
        )

        self.microphone_boost_value = QLabel("+0.0 dB")
        self.microphone_boost_value.setMinimumWidth(72)
        self.microphone_boost_value.setStyleSheet(
            "color: #00E5FF; font-weight: 800;"
        )

        microphone_boost_row.addWidget(microphone_boost_label)
        microphone_boost_row.addWidget(self.microphone_boost_slider, 1)
        microphone_boost_row.addWidget(self.microphone_boost_value)
        audio_card.add_layout(microphone_boost_row)

        sound_row = QHBoxLayout()
        sound_label = QLabel("MIC FEEDBACK SOUND")
        sound_label.setObjectName("eyebrow")
        sound_label.setToolTip(
            "Wählt das Soundpaket für Mikrofon aktiv und Mikrofon stumm "
            "in diesem Profil."
        )

        self.sound_combo = QComboBox()
        self.sound_combo.setMinimumHeight(32)
        self.sound_combo.setCursor(Qt.PointingHandCursor)
        self.sound_combo.setStyleSheet(
            "QComboBox {"
            " color: #D7E8F4; background: #071016;"
            " border: 1px solid #087F9C; border-radius: 5px;"
            " padding: 5px 9px; font-weight: 700;"
            "}"
            "QComboBox:hover { border: 1px solid #00E5FF; }"
            "QComboBox QAbstractItemView {"
            " color: #D7E8F4; background: #090C14;"
            " selection-background-color: #171326;"
            " selection-color: #00E5FF;"
            " border: 1px solid #087F9C;"
            "}"
        )
        self.sound_combo.currentIndexChanged.connect(
            self._sound_selection_changed
        )

        self.sound_profile_state = QLabel("PROFILE")
        self.sound_profile_state.setMinimumWidth(85)
        self.sound_profile_state.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.sound_profile_state.setStyleSheet(
            "color: #6E8194; font-size: 9px; font-weight: 900;"
        )

        sound_row.addWidget(sound_label)
        sound_row.addWidget(self.sound_combo, 1)
        sound_row.addWidget(self.sound_profile_state)
        audio_card.add_layout(sound_row)

        surround_row = QHBoxLayout()

        self.surround_button = QPushButton(
            "7.1 SURROUND: OFF"
        )
        self.surround_button.setCheckable(True)
        self.surround_button.clicked.connect(
            self._surround_changed
        )

        surround_info = QLabel("PROFILE AUDIO STATE")
        surround_info.setStyleSheet(
            "color: #6E8194;"
            " font-size: 10px;"
            " font-weight: 700;"
        )

        surround_row.addWidget(self.surround_button)
        surround_row.addWidget(surround_info)
        surround_row.addStretch()

        audio_card.add_layout(surround_row)

        lfe_row = QHBoxLayout()

        lfe_label = QLabel("7.1 BASS / LFE")
        lfe_label.setObjectName("eyebrow")
        lfe_label.setToolTip(
            "Tiefe Anteile aus FL/FR werden unter 120 Hz zum LFE addiert; der Regler verstärkt diesen Bassanteil von 0 bis +12 dB. Native LFE-Signale bleiben erhalten."
        )

        self.lfe_gain_slider = QSlider(Qt.Horizontal)
        self.lfe_gain_slider.setObjectName("profileAudioSlider")
        self.lfe_gain_slider.setRange(0, 12)
        self.lfe_gain_slider.setSingleStep(1)
        self.lfe_gain_slider.setPageStep(1)
        self.lfe_gain_slider.setMinimumHeight(32)
        self.lfe_gain_slider.setCursor(Qt.PointingHandCursor)
        self._style_profile_audio_slider(self.lfe_gain_slider, 0)
        self.lfe_gain_slider.setToolTip(
            "0 bis +12 dB – steuert den zusätzlichen Bassanteil im 7.1-LFE-Zweig live, ohne die Audiokette neu zu starten."
        )
        self.lfe_gain_slider.valueChanged.connect(
            self._lfe_gain_changed
        )

        self.lfe_gain_value = QLabel("+0 dB")
        self.lfe_gain_value.setMinimumWidth(55)
        self.lfe_gain_value.setStyleSheet(
            "color: #00E5FF; font-weight: 800;"
        )

        lfe_row.addWidget(lfe_label)
        lfe_row.addWidget(self.lfe_gain_slider, 1)
        lfe_row.addWidget(self.lfe_gain_value)

        audio_card.add_layout(lfe_row)
        center_layout.addWidget(audio_card)

        # --------------------------------------------------------
        # FOOTER
        # --------------------------------------------------------

        footer = QLabel(
            "PROFILE STORAGE // EVERY CHANGE IS WRITTEN TO profiles.json"
        )
        footer.setObjectName("eyebrow")

        center_layout.addWidget(footer)

        body.addWidget(center, 1)
        root.addLayout(body, 1)

    # ============================================================
    # PROFILE LIST
    # ============================================================

    def refresh_profiles(
        self,
        select_current=True,
    ):
        """
        Refresh the list.

        select_current is retained for compatibility with existing
        callers. The actual selection is taken from selected_index.
        """

        del select_current

        self._loading = True

        try:
            self.profile_list.clear()

            for index, profile in enumerate(
                self.profile_manager.profiles
            ):
                is_active = (
                    index == self.profile_manager.current_index
                )

                marker = "  [ACTIVE]" if is_active else ""

                item = QListWidgetItem(
                    f"{profile.name}{marker}"
                )

                item.setData(
                    Qt.UserRole,
                    profile.name,
                )

                item.setToolTip(
                    f"EQ: {profile.eq.preset}\n"
                    f"RGB: {profile.rgb.effect} "
                    f"{profile.rgb.color}\n"
                    f"7.1: "
                    f"{'ON' if profile.surround.enabled else 'OFF'}"
                )

                item.setFlags(
                    item.flags()
                    | Qt.ItemIsEditable
                )

                self.profile_list.addItem(item)

            if self.profile_manager.profiles:
                row = self.profile_manager.selected_index

                row = max(
                    0,
                    min(
                        row,
                        len(self.profile_manager.profiles) - 1,
                    ),
                )

                self.profile_list.setCurrentRow(row)

        finally:
            self._loading = False

        if self.profile_manager.profiles:
            self._profile_selected(
                self.profile_manager.selected_index
            )

    def _profile_selected(self, row):
        if self._loading:
            return

        if row < 0 or row >= len(
            self.profile_manager.profiles
        ):
            return

        profile = self.profile_manager.select_profile(row)

        self._selected_profile = profile

        self._load_profile_into_editor(profile)

    def _load_current_profile(self):
        if not self.profile_manager.profiles:
            return

        profile = self.profile_manager.current_profile

        self._selected_profile = profile

        self._load_profile_into_editor(profile)

    # ============================================================
    # PROFILE EDITOR
    # ============================================================

    def _load_profile_into_editor(self, profile):
        self._selected_profile = profile
        self._loading = True

        try:
            self.profile_name.setText(profile.name)

            color = QColor(profile.rgb.color)

            if not color.isValid():
                color = QColor("#00E5FF")

            self.color_hex.setText(
                color.name().upper()
            )

            self._set_color_button(color)

            effect = (
                profile.rgb.effect
                if profile.rgb.effect in EFFECTS
                else "Static"
            )

            self.effect_combo.setCurrentText(effect)

            brightness_value = max(
                0,
                min(100, int(profile.rgb.brightness)),
            )
            self.brightness_slider.setValue(brightness_value)
            self._style_profile_audio_slider(
                self.brightness_slider,
                brightness_value,
            )

            self._update_eq_summary(profile)

            sidetone_value = max(
                0,
                min(100, int(profile.sidetone)),
            )
            self.sidetone_slider.setValue(sidetone_value)
            self._style_profile_audio_slider(
                self.sidetone_slider,
                sidetone_value,
            )

            microphone_boost_value = max(
                0,
                min(100, int(getattr(profile, "microphone_boost_percent", 0))),
            )
            microphone_boost_value = int(
                round(microphone_boost_value / 5) * 5
            )
            self.microphone_boost_slider.setValue(microphone_boost_value)
            self._style_profile_audio_slider(
                self.microphone_boost_slider,
                microphone_boost_value,
            )

            self._load_sound_selection(profile)

            self.surround_button.setChecked(
                bool(profile.surround.enabled)
            )

            lfe_value = max(
                0,
                min(12, int(round(float(profile.surround.lfe_gain)))),
            )
            self.lfe_gain_slider.setValue(lfe_value)
            self._style_profile_audio_slider(
                self.lfe_gain_slider,
                round((lfe_value / 12.0) * 100),
            )

            self._update_surround_button()

            self._update_active_indicator(profile)

        finally:
            self._loading = False

        self._update_value_labels(profile)

    def _update_active_indicator(self, profile):
        try:
            index = self.profile_manager.profiles.index(profile)
        except ValueError:
            return

        is_active = (
            index == self.profile_manager.current_index
        )

        if is_active:
            self.active_label.setText("● ACTIVE")
            self.active_label.setStyleSheet(
                "color: #39FF88;"
                " font-size: 10px;"
                " font-weight: 900;"
            )
        else:
            self.active_label.setText("○ NOT ACTIVE")
            self.active_label.setStyleSheet(
                "color: #6E8194;"
                " font-size: 10px;"
                " font-weight: 900;"
            )

        self.set_active_button.setEnabled(not is_active)

        self.set_active_button.setStyleSheet(
            "QPushButton {"
            " color: #00E5FF;"
            " border: 1px solid #087F9C;"
            " background: #071016;"
            " padding: 6px 12px;"
            "}"
            "QPushButton:hover {"
            " border-color: #00E5FF;"
            " background: #0B1820;"
            "}"
            "QPushButton:disabled {"
            " color: #4E5964;"
            " border-color: #26313A;"
            " background: #080C11;"
            "}"
        )

    def update_active_profile(self):
        """Refresh active profile markers."""

        if not self.profile_manager.profiles:
            return

        self._loading = True

        try:
            for index in range(
                self.profile_list.count()
            ):
                item = self.profile_list.item(index)
                profile = self.profile_manager.profiles[index]

                is_active = (
                    index == self.profile_manager.current_index
                )

                marker = "  [ACTIVE]" if is_active else ""

                item.setText(
                    f"{profile.name}{marker}"
                )

            if self._selected_profile is not None:
                self._update_active_indicator(
                    self._selected_profile
                )

        finally:
            self._loading = False

    def _update_value_labels(self, profile):
        self.brightness_value.setText(
            f"{profile.rgb.brightness} %"
        )

        self.sidetone_value.setText(
            f"{profile.sidetone} %"
        )

        microphone_boost_percent = max(
            0,
            min(100, int(getattr(profile, "microphone_boost_percent", 0))),
        )
        microphone_boost_db = microphone_boost_percent / 10.0
        self.microphone_boost_value.setText(
            f"+{microphone_boost_db:.1f} dB"
        )

        self.lfe_gain_value.setText(
            f"+{float(profile.surround.lfe_gain):g} dB"
        )

    def _update_eq_summary(self, profile):
        bands = list(profile.eq.bands[:10])

        bands += [0.0] * (10 - len(bands))

        nonzero = sum(
            1
            for value in bands
            if abs(float(value)) > 0.001
        )

        preset = str(
            profile.eq.preset
        ).upper()

        self.eq_preset_label.setText(
            f"PRESET // {preset}"
        )

        self.eq_summary.setText(
            f"10-BAND EQ // {nonzero}/10 CUSTOM BANDS\n"
            "EDIT EQ SETTINGS ON AUDIO → EQUALIZER"
        )

    # ============================================================
    # PROFILE AUDIO SLIDER STYLE
    # ============================================================

    @classmethod
    def _profile_slider_color(cls, percent):
        """Return the same green-to-red accent used by the Sidetone page."""
        position = max(0.0, min(1.0, int(percent) / 100.0))
        for index in range(len(PROFILE_SLIDER_COLORS) - 1):
            start_pos, start_hex = PROFILE_SLIDER_COLORS[index]
            end_pos, end_hex = PROFILE_SLIDER_COLORS[index + 1]
            if position <= end_pos:
                span = end_pos - start_pos
                ratio = 0.0 if span <= 0 else (position - start_pos) / span
                start = QColor(start_hex)
                end = QColor(end_hex)
                red = round(start.red() + (end.red() - start.red()) * ratio)
                green = round(start.green() + (end.green() - start.green()) * ratio)
                blue = round(start.blue() + (end.blue() - start.blue()) * ratio)
                return QColor(red, green, blue).name()
        return PROFILE_SLIDER_COLORS[-1][1]

    @classmethod
    def _profile_slider_gradient(cls):
        stops = " ".join(
            f"stop:{position:.2f} {color}"
            for position, color in PROFILE_SLIDER_COLORS
        )
        return f"qlineargradient(x1:0, y1:0, x2:1, y2:0, {stops})"

    def _style_profile_audio_slider(self, slider, percent):
        """Use one consistent filled-track design for Brightness and audio controls."""
        handle_color = self._profile_slider_color(percent)
        gradient = self._profile_slider_gradient()
        slider.setStyleSheet(
            f"""
            QSlider::groove:horizontal {{
                height: 8px;
                background: #071017;
                border: 1px solid #0b5164;
                border-radius: 4px;
            }}
            QSlider::sub-page:horizontal {{
                background: {gradient};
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
        )

    # ============================================================
    # RGB
    # ============================================================

    def _choose_color(self):
        if self._loading or self._selected_profile is None:
            return

        current = QColor(
            self._selected_profile.rgb.color
        )

        color = QColorDialog.getColor(
            current,
            self,
            "CyberDaemon // RGB COLOR",
        )

        if not color.isValid():
            return

        self._set_color(color)

    def _set_color_button(self, color):
        self.color_button.setStyleSheet(
            "QPushButton {"
            f"background: {color.name()};"
            "border: 1px solid #4A5568;"
            "border-radius: 5px;"
            "}"
        )

    def _set_color(self, color):
        profile = self._selected_profile

        if profile is None:
            return

        hex_color = color.name().upper()

        self.profile_manager.update_rgb(
            color=hex_color,
            profile=profile,
        )

        self.color_hex.setText(hex_color)
        self._set_color_button(color)

        self._apply_lighting_if_active(profile)

    def _effect_changed(self, effect):
        if self._loading:
            return

        profile = self._selected_profile

        if profile is None:
            return

        self.profile_manager.update_rgb(
            effect=effect,
            profile=profile,
        )

        self._apply_lighting_if_active(profile)

    def _brightness_changed(self, value):
        if self._loading:
            return

        profile = self._selected_profile

        if profile is None:
            return

        self.profile_manager.update_rgb(
            brightness=value,
            profile=profile,
        )

        self.brightness_value.setText(
            f"{value} %"
        )
        self._style_profile_audio_slider(self.brightness_slider, value)

        self._apply_lighting_if_active(profile)

    def _apply_lighting_if_active(self, profile):
        if profile is not self.profile_manager.current_profile:
            return

        self._apply_lighting(profile)

    def _apply_lighting(self, profile):
        color = QColor(profile.rgb.color)

        if not color.isValid():
            return

        self.lighting_apply_requested.emit(
            color.red(),
            color.green(),
            color.blue(),
            profile.rgb.brightness,
            profile.rgb.effect,
        )

    # ============================================================
    # PROFILE ACTIVATION
    # ============================================================

    def _set_active(self):
        if self._loading:
            return

        profile = self._selected_profile

        if profile is None:
            return

        try:
            index = self.profile_manager.profiles.index(profile)
        except ValueError:
            return

        activated_profile = (
            self.profile_manager.activate_profile(index)
        )

        self.refresh_profiles()

        self._select_profile_by_object(
            activated_profile
        )

        self.profile_activated.emit(
            activated_profile
        )

    # ============================================================
    # SIDETONE / SURROUND
    # ============================================================

    def _sidetone_changed(self, value):
        if self._loading:
            return

        profile = self._selected_profile

        if profile is None:
            return

        self.profile_manager.update_sidetone(
            value,
            profile=profile,
        )

        self.sidetone_value.setText(
            f"{value} %"
        )
        self._style_profile_audio_slider(self.sidetone_slider, value)

        # Editing an inactive profile must not alter the connected headset.
        if profile is self.profile_manager.current_profile:
            self.sidetone_changed.emit(profile, int(value))

    def _microphone_boost_changed(self, value):
        if self._loading:
            return

        profile = self._selected_profile
        if profile is None:
            return

        try:
            percent = int(value)
        except (TypeError, ValueError):
            return

        percent = max(0, min(100, int(round(percent / 5) * 5)))
        if percent != self.microphone_boost_slider.value():
            self.microphone_boost_slider.blockSignals(True)
            self.microphone_boost_slider.setValue(percent)
            self.microphone_boost_slider.blockSignals(False)

        self.profile_manager.update_microphone_boost(
            percent,
            profile=profile,
        )

        self.microphone_boost_value.setText(
            f"+{percent / 10.0:.1f} dB"
        )
        self._style_profile_audio_slider(
            self.microphone_boost_slider,
            percent,
        )

        # Editing an inactive profile only saves its value. The active
        # headset receives the new gain only when that profile is activated.
        if profile is self.profile_manager.current_profile:
            self.microphone_boost_changed.emit(profile, percent)

    def _load_sound_selection(self, profile):
        """Show this profile's saved sound pack without changing it."""
        self.sound_combo.blockSignals(True)
        try:
            self.sound_combo.clear()
            packs = self.sound_library.list_sounds()

            for pack in packs:
                origin = "BUILT-IN" if pack.built_in else "CUSTOM"
                suffix = "" if pack.available else "  [FILES MISSING]"
                self.sound_combo.addItem(
                    f"{pack.name}  ·  {origin}{suffix}",
                    pack.sound_id,
                )

            selected_id = str(getattr(profile, "sound_id", "") or "")
            selected_index = self.sound_combo.findData(selected_id)

            if selected_index < 0 and selected_id:
                self.sound_combo.addItem(
                    f"Unknown sound  ·  {selected_id}",
                    selected_id,
                )
                selected_index = self.sound_combo.count() - 1

            if selected_index >= 0:
                self.sound_combo.setCurrentIndex(selected_index)
            elif self.sound_combo.count() > 0:
                self.sound_combo.setCurrentIndex(0)

            is_active = profile is self.profile_manager.current_profile
            self.sound_profile_state.setText(
                "● ACTIVE" if is_active else "PROFILE ONLY"
            )
            self.sound_profile_state.setStyleSheet(
                "color: #39FF88; font-size: 9px; font-weight: 900;"
                if is_active
                else "color: #6E8194; font-size: 9px; font-weight: 900;"
            )

            selected_pack = self.sound_library.get_sound(selected_id)
            if selected_pack is None or not selected_pack.available:
                self.sound_combo.setToolTip(
                    "Die gespeicherte Soundauswahl ist nicht verfügbar. "
                    "Bitte Sounddateien installieren oder ein anderes Paket wählen."
                )
            else:
                self.sound_combo.setToolTip(
                    f"{selected_pack.name} — wird für dieses Profil verwendet."
                )
        except Exception as exc:
            self.sound_combo.clear()
            self.sound_combo.addItem("SOUND LIBRARY ERROR")
            self.sound_combo.setToolTip(str(exc))
        finally:
            self.sound_combo.blockSignals(False)

    def refresh_sound_library(self):
        """Refresh sound choices after a pack was imported or deleted."""
        profile = self._selected_profile
        if profile is not None:
            self._load_sound_selection(profile)

    def _sound_selection_changed(self, index):
        if self._loading or index < 0:
            return

        profile = self._selected_profile
        if profile is None:
            return

        sound_id = self.sound_combo.itemData(index)
        if not isinstance(sound_id, str) or not sound_id.strip():
            return

        pack = self.sound_library.get_sound(sound_id)
        if pack is None or not pack.available:
            return

        try:
            self.profile_manager.update_sound(
                sound_id,
                profile=profile,
            )
        except (AttributeError, TypeError, ValueError, RuntimeError) as exc:
            print("[CyberDaemon] Could not save profile sound:", exc)
            return

        is_active = profile is self.profile_manager.current_profile
        self.sound_profile_state.setText(
            "● ACTIVE" if is_active else "PROFILE ONLY"
        )
        self.sound_profile_state.setStyleSheet(
            "color: #39FF88; font-size: 9px; font-weight: 900;"
            if is_active
            else "color: #6E8194; font-size: 9px; font-weight: 900;"
        )

        if is_active:
            self.sound_changed.emit(profile, sound_id)

    def _surround_changed(self, checked):
        if self._loading:
            return

        profile = self._selected_profile

        if profile is None:
            return

        # Do not allow enabling Surround without an available HRIR file.
        # A previously saved ON state remains visible and can still be
        # switched OFF; the saved preference is otherwise preserved.
        if checked and not self._surround_available:
            self.surround_button.blockSignals(True)
            try:
                self.surround_button.setChecked(False)
            finally:
                self.surround_button.blockSignals(False)
            self._update_surround_button()
            return

        self.profile_manager.update_surround(
            bool(checked),
            profile=profile,
        )

        self._update_surround_button()

        # Only apply the change immediately if this is the
        # currently active profile.
        if profile is self.profile_manager.current_profile:
            self.surround_changed.emit(
                profile,
                bool(checked),
            )

    def _lfe_gain_changed(self, value):
        if self._loading:
            return

        profile = self._selected_profile

        if profile is None:
            return

        gain = float(value)
        self.profile_manager.update_lfe_gain(
            gain,
            profile=profile,
        )

        self.lfe_gain_value.setText(
            f"+{gain:g} dB"
        )
        self._style_profile_audio_slider(
            self.lfe_gain_slider,
            round((value / 12.0) * 100),
        )

        # Only the active profile may change the live audio chain.
        if profile is self.profile_manager.current_profile:
            self.lfe_gain_changed.emit(
                profile,
                gain,
            )

    def _update_surround_button(self):
        enabled = self.surround_button.isChecked()

        if self._surround_available:
            self.surround_button.setText(
                "7.1 SURROUND: ON"
                if enabled
                else "7.1 SURROUND: OFF"
            )
            self.surround_button.setEnabled(True)
            self.surround_button.setToolTip(
                "Aktiviert oder deaktiviert 7.1-Surround für dieses Profil."
            )
            return

        self.surround_button.setText(
            "7.1 SURROUND: ON // HRIR MISSING"
            if enabled
            else "7.1 SURROUND: UNAVAILABLE"
        )
        # Keep an existing ON preference switchable OFF, but prevent a new
        # activation while the required HRIR file is missing.
        self.surround_button.setEnabled(bool(enabled))
        self.surround_button.setToolTip(
            "7.1-Surround ist nicht verfügbar: Es wurde keine gültige "
            "HRIR-Datei gefunden. Die gespeicherte ON-Einstellung bleibt "
            "erhalten; du kannst sie ausschalten, aber erst nach "
            "Wiederherstellung einer gültigen HRIR-Datei wieder einschalten."
        )

    def set_surround_available(self, available: bool) -> None:
        """Update Surround availability from the active PipeWire controller."""
        available = bool(available)
        if self._surround_available == available:
            return
        self._surround_available = available
        self._update_surround_button()

    def set_surround_enabled(
        self,
        enabled: bool,
        save: bool = True,
        profile=None,
    ) -> None:
        """Programmatically synchronize the switch after an audio failure."""
        target = profile or self._selected_profile
        if target is None:
            return

        if save:
            self.profile_manager.update_surround(
                bool(enabled),
                profile=target,
            )

        was_loading = self._loading
        self._loading = True
        try:
            self.surround_button.setChecked(bool(enabled))
            self._update_surround_button()
        finally:
            self._loading = was_loading

    # ============================================================
    # PROFILE MANAGEMENT
    # ============================================================

    def _new_profile(self):
        base = self._selected_profile

        if base is None:
            base = self.profile_manager.current_profile

        profile = self.profile_manager.create_profile(
            "New Profile",
            source_profile=base,
        )

        self.refresh_profiles()

        self._select_profile_by_object(profile)

        # Deliberately do not emit profile_activated here.
        # Creating a profile must not activate it.

    def _rename_profile(self):
        row = self.profile_list.currentRow()

        if row < 0:
            return

        item = self.profile_list.item(row)

        if item is None:
            return

        item.setFlags(
            item.flags() | Qt.ItemIsEditable
        )

        self.profile_list.editItem(item)

    def _profile_name_changed(self, item):
        if self._loading or item is None:
            return

        row = self.profile_list.row(item)

        if row < 0 or row >= len(
            self.profile_manager.profiles
        ):
            return

        clean_name = item.text().replace(
            "  [ACTIVE]",
            "",
        ).strip()

        if not clean_name:
            self._loading = True

            try:
                profile = self.profile_manager.profiles[row]
                marker = (
                    "  [ACTIVE]"
                    if row == self.profile_manager.current_index
                    else ""
                )

                item.setText(
                    f"{profile.name}{marker}"
                )

            finally:
                self._loading = False

            return

        profile = self.profile_manager.rename_profile(
            row,
            clean_name,
        )

        self._loading = True

        try:
            marker = (
                "  [ACTIVE]"
                if row == self.profile_manager.current_index
                else ""
            )

            item.setText(
                f"{profile.name}{marker}"
            )

        finally:
            self._loading = False

        if self._selected_profile is profile:
            self.profile_name.setText(profile.name)

    def _delete_profile(self):
        row = self.profile_list.currentRow()

        if row < 0:
            return

        was_active = (
            row == self.profile_manager.current_index
        )

        self.profile_manager.delete_profile(row)

        self.refresh_profiles()

        # If the active profile was deleted, apply the replacement.
        if was_active:
            profile = self.profile_manager.current_profile

            self._select_profile_by_object(profile)

            self.profile_activated.emit(profile)

    def _select_profile_by_object(self, profile):
        try:
            index = self.profile_manager.profiles.index(profile)
        except ValueError:
            return

        self._loading = True

        try:
            self.profile_list.setCurrentRow(index)
        finally:
            self._loading = False

        self.profile_manager.select_profile(index)

        self._load_profile_into_editor(profile)

    # ============================================================
    # KEYBOARD
    # ============================================================

    def keyPressEvent(self, event):
        if (
            event.key() == Qt.Key_F2
            and self.profile_list.hasFocus()
        ):
            self._rename_profile()
            event.accept()
            return

        super().keyPressEvent(event)
