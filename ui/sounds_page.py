"""CyberDaemon sound library management page."""

from pathlib import Path
import shutil
import subprocess

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from hardware.profiles import ProfileManager
from hardware.sound_library import SoundLibrary, SoundLibraryError


class SoundCard(QFrame):
    """CyberDaemon double-frame card used by the sound library page."""

    def __init__(self, title, accent="#00E5FF", parent=None):
        super().__init__(parent)
        self.setObjectName("cyberCard")
        self.setStyleSheet(
            "QFrame#cyberCard { background: #090C14;"
            " border: 1px solid #FF00C8; border-radius: 14px; }"
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(0)

        inner = QFrame()
        inner.setObjectName("soundCardInner")
        inner.setStyleSheet(
            "QFrame#soundCardInner { background: #0B0F18;"
            " border: 1px solid #00E5FF; border-radius: 10px; }"
        )
        self.content = QVBoxLayout(inner)
        self.content.setContentsMargins(16, 14, 16, 14)
        self.content.setSpacing(10)
        outer.addWidget(inner)

        header = QHBoxLayout()
        title_label = QLabel(title)
        title_label.setObjectName("cyberCardTitle")
        font = QFont("Orbitron")
        font.setBold(True)
        font.setPointSize(9)
        title_label.setFont(font)
        title_label.setStyleSheet(
            f"color: {accent}; letter-spacing: 1px; border: none;"
        )
        header.addWidget(title_label)
        header.addStretch()
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background: {accent}; border: none;")
        header.addWidget(line, 1)
        self.content.addLayout(header)

    def add_widget(self, widget, stretch=0):
        self.content.addWidget(widget, stretch)

    def add_layout(self, layout):
        self.content.addLayout(layout)

    def add_stretch(self, stretch=1):
        self.content.addStretch(stretch)


class SoundsPage(QWidget):
    """Manage sound packs and preview the active/muted microphone cues."""

    library_changed = Signal()

    def __init__(self, profile_manager=None, sound_library=None, parent=None):
        super().__init__(parent)
        self.profile_manager = profile_manager or ProfileManager()
        self.sound_library = sound_library or SoundLibrary()
        self._selected_sound_id = None
        self._preview_process = None
        self._build_ui()
        self.refresh_sounds()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(30, 26, 30, 30)
        root.setSpacing(7)

        title = QLabel("SOUNDS")
        title.setObjectName("pageTitle")
        title_font = QFont("Orbitron")
        title_font.setBold(True)
        title_font.setPointSize(28)
        title_font.setLetterSpacing(QFont.AbsoluteSpacing, 1.2)
        title.setFont(title_font)

        subtitle = QLabel("AUDIO // MICROPHONE FEEDBACK LIBRARY")
        subtitle.setObjectName("eyebrow")
        root.addWidget(title)
        root.addWidget(subtitle)
        root.addSpacing(14)

        body = QHBoxLayout()
        body.setSpacing(14)

        library_card = SoundCard("SOUND LIBRARY // AVAILABLE PACKS", "#FF00C8")
        library_card.setMinimumWidth(300)
        self.sound_list = QListWidget()
        self.sound_list.setObjectName("soundLibraryList")
        self.sound_list.setStyleSheet(
            "QListWidget { background: #070A11; border: 1px solid #243242;"
            " border-radius: 8px; padding: 5px; outline: none; }"
            "QListWidget::item { padding: 12px 10px; margin: 2px 0;"
            " border-radius: 6px; color: #C8D5E2; }"
            "QListWidget::item:hover { background: #111A26; }"
            "QListWidget::item:selected { background: #171326;"
            " color: #00E5FF; border-left: 2px solid #FF00C8; }"
        )
        self.sound_list.currentRowChanged.connect(self._selection_changed)
        library_card.add_widget(self.sound_list, 1)

        buttons = QHBoxLayout()
        self.add_button = QPushButton("ADD SOUND")
        self.add_button.setObjectName("nav")
        self.add_button.clicked.connect(self._add_sound)
        self.delete_button = QPushButton("DELETE CUSTOM")
        self.delete_button.setObjectName("nav")
        self.delete_button.clicked.connect(self._delete_sound)
        buttons.addWidget(self.add_button)
        buttons.addWidget(self.delete_button)
        library_card.add_layout(buttons)

        detail_card = SoundCard("SOUND STATUS // PROFILE ASSIGNMENT", "#00E5FF")
        self.sound_name = QLabel("SELECT A SOUND")
        self.sound_name.setStyleSheet(
            "color: #00E5FF; font-size: 19px; font-weight: 900;"
        )
        self.sound_origin = QLabel("SOUND TYPE // —")
        self.sound_origin.setObjectName("eyebrow")
        self.active_status = QLabel("NO SOUND SELECTED")
        self.active_status.setStyleSheet(
            "color: #6E8194; font-size: 11px; font-weight: 900;"
        )
        self.current_profile_label = QLabel("ACTIVE PROFILE // —")
        self.current_profile_label.setObjectName("eyebrow")
        self.usage_label = QLabel("USED BY PROFILES // —")
        self.usage_label.setWordWrap(True)
        self.usage_label.setStyleSheet("color: #8092A5; font-size: 11px;")

        detail_card.add_widget(self.sound_name)
        detail_card.add_widget(self.sound_origin)
        detail_card.add_widget(self.active_status)
        detail_card.add_widget(self.current_profile_label)
        detail_card.add_widget(self.usage_label)
        detail_card.add_widget(self._separator())

        description = QLabel(
            "MICROPHONE ACTIVE  //  BOOM DOWN\n"
            "MICROPHONE MUTED   //  BOOM UP\n\n"
            "Each sound pack contains both feedback cues."
        )
        description.setStyleSheet(
            "color: #A5B5C5; font-size: 11px; font-weight: 700;"
        )
        detail_card.add_widget(description)

        preview_row = QHBoxLayout()
        self.preview_active_button = QPushButton("TEST ACTIVE")
        self.preview_muted_button = QPushButton("TEST MUTED")
        for button in (self.preview_active_button, self.preview_muted_button):
            button.setObjectName("nav")
            button.setMinimumHeight(36)
        self.preview_active_button.clicked.connect(
            lambda: self._preview_selected(False)
        )
        self.preview_muted_button.clicked.connect(
            lambda: self._preview_selected(True)
        )
        preview_row.addWidget(self.preview_active_button)
        preview_row.addWidget(self.preview_muted_button)
        detail_card.add_layout(preview_row)
        detail_card.add_stretch()

        body.addWidget(library_card, 1)
        body.addWidget(detail_card, 1)
        root.addLayout(body, 1)

    @staticmethod
    def _separator():
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("color: #243242; background: #243242; max-height: 1px;")
        return line

    def refresh_sounds(self, select_sound_id=None):
        """Refresh entries and the active-profile marker."""
        if select_sound_id is None:
            select_sound_id = self._selected_sound_id

        try:
            packs = self.sound_library.list_sounds()
        except SoundLibraryError as exc:
            QMessageBox.warning(self, "CyberDaemon // Sounds", str(exc))
            packs = []

        active_profile = self.profile_manager.current_profile
        active_id = str(getattr(active_profile, "sound_id", "") or "")
        self.current_profile_label.setText(
            f"ACTIVE PROFILE // {active_profile.name}"
        )

        self.sound_list.blockSignals(True)
        self.sound_list.clear()
        selected_row = -1

        for pack in packs:
            origin = "BUILT-IN" if pack.built_in else "CUSTOM"
            state = "  •  ACTIVE" if pack.sound_id == active_id else ""
            missing = "  •  FILES MISSING" if not pack.available else ""
            item = QListWidgetItem(f"{pack.name}  [{origin}]{state}{missing}")
            item.setData(Qt.UserRole, pack.sound_id)
            item.setToolTip(pack.sound_id)
            if not pack.available:
                item.setForeground(Qt.gray)
            self.sound_list.addItem(item)
            if pack.sound_id == select_sound_id:
                selected_row = self.sound_list.count() - 1

        if selected_row < 0 and packs:
            selected_row = next(
                (i for i, pack in enumerate(packs) if pack.sound_id == active_id),
                0,
            )

        if selected_row >= 0:
            self.sound_list.setCurrentRow(selected_row)
            self._selected_sound_id = self.sound_list.item(selected_row).data(Qt.UserRole)
        else:
            self._selected_sound_id = None
        self.sound_list.blockSignals(False)

        self._update_details()

    def update_active_profile(self, profile=None):
        """Refresh and focus the sound assigned to the active profile."""
        active_profile = profile or self.profile_manager.current_profile
        active_sound_id = str(
            getattr(active_profile, "sound_id", "") or ""
        )
        self.refresh_sounds(select_sound_id=active_sound_id)

    def _selection_changed(self, row):
        if row < 0:
            self._selected_sound_id = None
        else:
            item = self.sound_list.item(row)
            self._selected_sound_id = item.data(Qt.UserRole)
        self._update_details()

    def _selected_pack(self):
        if not self._selected_sound_id:
            return None
        return self.sound_library.get_sound(self._selected_sound_id)

    def _update_details(self):
        pack = self._selected_pack()
        self._stop_preview()

        if pack is None:
            self.sound_name.setText("SELECT A SOUND")
            self.sound_origin.setText("SOUND TYPE // —")
            self.active_status.setText("NO SOUND SELECTED")
            self.usage_label.setText("USED BY PROFILES // —")
            self.preview_active_button.setEnabled(False)
            self.preview_muted_button.setEnabled(False)
            self.delete_button.setEnabled(False)
            return

        self.sound_name.setText(pack.name)
        self.sound_origin.setText(
            "SOUND TYPE // " + ("BUILT-IN" if pack.built_in else "CUSTOM")
        )

        active_profile = self.profile_manager.current_profile
        active_id = str(getattr(active_profile, "sound_id", "") or "")
        if pack.sound_id == active_id and pack.available:
            self.active_status.setText("● CURRENTLY ACTIVE")
            self.active_status.setStyleSheet(
                "color: #39FF88; font-size: 11px; font-weight: 900;"
            )
        elif not pack.available:
            self.active_status.setText("⚠ SOUND FILES MISSING")
            self.active_status.setStyleSheet(
                "color: #FF9B42; font-size: 11px; font-weight: 900;"
            )
        else:
            self.active_status.setText("○ NOT ACTIVE IN CURRENT PROFILE")
            self.active_status.setStyleSheet(
                "color: #6E8194; font-size: 11px; font-weight: 900;"
            )

        used_by = [
            profile.name
            for profile in self.profile_manager.profiles
            if getattr(profile, "sound_id", None) == pack.sound_id
        ]
        self.usage_label.setText(
            "USED BY PROFILES // " + (", ".join(used_by) if used_by else "NONE")
        )
        self.preview_active_button.setEnabled(pack.available)
        self.preview_muted_button.setEnabled(pack.available)
        self.delete_button.setEnabled(not pack.built_in)

    def _add_sound(self):
        active_file, _ = QFileDialog.getOpenFileName(
            self,
            "Select microphone-active sound (boom down)",
            str(Path.home()),
            "WAV Audio (*.wav)",
        )
        if not active_file:
            return

        muted_file, _ = QFileDialog.getOpenFileName(
            self,
            "Select microphone-muted sound (boom up) — Cancel uses the same sound",
            str(Path(active_file).parent),
            "WAV Audio (*.wav)",
        )

        name, accepted = QInputDialog.getText(
            self,
            "CyberDaemon // Add Sound",
            "Name for this sound pack:",
        )
        if not accepted:
            return

        try:
            pack = self.sound_library.import_sound_pack(
                name,
                active_file,
                muted_file or active_file,
            )
        except SoundLibraryError as exc:
            QMessageBox.warning(self, "Sound import failed", str(exc))
            return

        self.refresh_sounds(select_sound_id=pack.sound_id)
        self.library_changed.emit()

    def _delete_sound(self):
        pack = self._selected_pack()
        if pack is None or pack.built_in:
            return

        result = QMessageBox.question(
            self,
            "CyberDaemon // Delete Sound",
            f"Delete '{pack.name}' from the sound library?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if result != QMessageBox.Yes:
            return

        try:
            self.sound_library.delete_sound(
                pack.sound_id,
                profiles=self.profile_manager.profiles,
            )
        except SoundLibraryError as exc:
            QMessageBox.warning(self, "Cannot delete sound", str(exc))
            return

        self._selected_sound_id = None
        self.refresh_sounds()
        self.library_changed.emit()

    def _preview_selected(self, microphone_muted):
        pack = self._selected_pack()
        if pack is None or not pack.available:
            return

        path = pack.muted_path if microphone_muted else pack.active_path
        player = shutil.which("pw-play") or shutil.which("paplay")
        if player is None:
            QMessageBox.warning(
                self,
                "Audio preview unavailable",
                "Neither pw-play nor paplay was found. Install PipeWire audio tools.",
            )
            return

        self._stop_preview()
        try:
            self._preview_process = subprocess.Popen(
                [player, str(path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            QMessageBox.warning(self, "Audio preview failed", str(exc))

    def _stop_preview(self):
        process = self._preview_process
        self._preview_process = None
        if process is not None and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass

    def closeEvent(self, event):
        self._stop_preview()
        super().closeEvent(event)
