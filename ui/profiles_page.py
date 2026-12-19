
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


EFFECTS = [
    "Static",
    "Breathing",
    "Color Shift",
    "Color Pulse",
    "Rainbow",
    "Watercolor",
    "Spiral",
]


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

    def __init__(
        self,
        profile_manager=None,
        parent=None,
    ):
        super().__init__(parent)

        self.profile_manager = (
            profile_manager
            if profile_manager is not None
            else ProfileManager()
        )

        self._loading = False
        self._selected_profile = None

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
        self.brightness_slider.setRange(0, 100)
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
        self.sidetone_slider.setRange(0, 100)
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
        self.lfe_gain_slider.setRange(0, 12)
        self.lfe_gain_slider.setSingleStep(1)
        self.lfe_gain_slider.setPageStep(1)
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

            self.brightness_slider.setValue(
                max(
                    0,
                    min(
                        100,
                        int(profile.rgb.brightness),
                    ),
                )
            )

            self._update_eq_summary(profile)

            self.sidetone_slider.setValue(
                max(
                    0,
                    min(
                        100,
                        int(profile.sidetone),
                    ),
                )
            )

            self.surround_button.setChecked(
                bool(profile.surround.enabled)
            )

            self.lfe_gain_slider.setValue(
                max(
                    0,
                    min(
                        12,
                        int(round(float(profile.surround.lfe_gain))),
                    ),
                )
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

    def _surround_changed(self, checked):
        if self._loading:
            return

        profile = self._selected_profile

        if profile is None:
            return

        self.profile_manager.update_surround(
            checked,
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

        # Only the active profile may change the live audio chain.
        if profile is self.profile_manager.current_profile:
            self.lfe_gain_changed.emit(
                profile,
                gain,
            )

    def _update_surround_button(self):
        enabled = self.surround_button.isChecked()

        self.surround_button.setText(
            "7.1 SURROUND: ON"
            if enabled
            else "7.1 SURROUND: OFF"
        )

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
