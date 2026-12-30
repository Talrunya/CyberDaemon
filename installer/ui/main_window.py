from __future__ import annotations

import subprocess
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from installer.system import detect_system
from installer.backend.arch import ArchBackend
from installer.backend.debian import DebianBackend


class OperationWorker(QThread):
    log = Signal(str)
    progress = Signal(int)
    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(self, backend: ArchBackend | DebianBackend, operation: str):
        super().__init__()
        self.backend = backend
        self.operation = operation

    def run(self) -> None:
        self.backend.log_callback = self.log.emit
        self.backend.progress_callback = self.progress.emit
        try:
            if self.operation == "install":
                self.log.emit("Installiere bzw. aktualisiere CyberDaemon ...")
                version = self.backend.install()
                self.succeeded.emit("Installation erfolgreich: " + version)
            elif self.operation == "repair":
                self.log.emit("Installiere das Paket erneut ...")
                if hasattr(self.backend, "repair"):
                    version = self.backend.repair()
                else:
                    version = self.backend.install()
                self.succeeded.emit("Reparatur erfolgreich: " + version)
            elif self.operation == "uninstall":
                self.log.emit("Entferne CyberDaemon ...")
                self.backend.uninstall()
                self.succeeded.emit("CyberDaemon wurde deinstalliert.")
            else:
                raise RuntimeError("Unbekannte Installer-Aktion.")
        except Exception as exc:
            self.failed.emit(str(exc))


class InstallerWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.project_dir = Path(__file__).resolve().parents[2]
        self.system = detect_system()
        if self.system.family == "arch":
            self.backend = ArchBackend()
        elif self.system.family == "debian":
            self.backend = DebianBackend()
        else:
            self.backend = None
        self.worker: OperationWorker | None = None

        self.setWindowTitle("CyberDaemon Installer")
        self.setWindowIcon(QIcon(str(self.project_dir / "ui" / "assets" / "cyberdaemon_emblem.png")))
        self.setMinimumSize(780, 680)
        self.resize(860, 740)
        self.setStyleSheet(self.stylesheet())

        self.build_ui()
        self.refresh_status()

    @staticmethod
    def stylesheet() -> str:
        return """
            QMainWindow, QWidget { background: #10151c; color: #e6edf3; font-family: sans-serif; font-size: 10pt; }
            QLabel { background: transparent; }
            QFrame#Panel { background: #19222d; border: 1px solid #2b3948; border-radius: 12px; }
            QLabel#Title { font-size: 23pt; font-weight: 700; color: #f0f6fc; }
            QLabel#Subtitle { color: #9eacba; font-size: 10pt; }
            QLabel#Section { font-size: 12pt; font-weight: 650; color: #dce7f1; }
            QLabel#Status { font-size: 11pt; font-weight: 600; color: #79d4a3; }
            QLabel#Detail { color: #b7c4d1; }
            QPushButton { background: #263648; color: #edf4fb; border: 1px solid #3c5269; border-radius: 8px; padding: 11px 16px; font-weight: 600; }
            QPushButton:hover { background: #314a63; }
            QPushButton:disabled { background: #202832; color: #697887; border-color: #303b46; }
            QPushButton#Primary { background: #176b9b; border-color: #2489bd; }
            QPushButton#Primary:hover { background: #1d7fb5; }
            QPushButton#Danger { background: #602f38; border-color: #8d4652; }
            QPushButton#Danger:hover { background: #793b47; }
            QTextEdit { background: #0b1016; color: #b9c9d8; border: 1px solid #2b3948; border-radius: 8px; padding: 8px; font-family: monospace; font-size: 9pt; }
            QProgressBar { background: #0b1016; border: 1px solid #2b3948; border-radius: 5px; height: 9px; text-align: center; }
            QProgressBar::chunk { background: #2794c7; border-radius: 4px; }
        """

    def build_ui(self) -> None:
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(16)

        header = QHBoxLayout()
        self.logo = QLabel()
        emblem = self.project_dir / "ui" / "assets" / "cyberdaemon_emblem.png"
        if emblem.is_file():
            pixmap = QPixmap(str(emblem))
            self.logo.setPixmap(pixmap.scaled(92, 92, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        else:
            self.logo.setText("CD")
        header.addWidget(self.logo)

        title_layout = QVBoxLayout()
        title = QLabel("CyberDaemon")
        title.setObjectName("Title")
        subtitle = QLabel("Installer für Linux")
        subtitle.setObjectName("Subtitle")
        title_layout.addWidget(title)
        title_layout.addWidget(subtitle)
        header.addLayout(title_layout)
        header.addStretch(1)
        layout.addLayout(header)

        system_panel = QFrame()
        system_panel.setObjectName("Panel")
        system_layout = QVBoxLayout(system_panel)
        system_layout.setContentsMargins(18, 16, 18, 16)
        section = QLabel("Systemerkennung")
        section.setObjectName("Section")
        system_layout.addWidget(section)
        self.system_label = QLabel()
        self.system_label.setObjectName("Detail")
        system_layout.addWidget(self.system_label)
        self.status_label = QLabel()
        self.status_label.setObjectName("Status")
        system_layout.addWidget(self.status_label)
        self.version_label = QLabel()
        self.version_label.setObjectName("Detail")
        system_layout.addWidget(self.version_label)
        layout.addWidget(system_panel)

        action_panel = QFrame()
        action_panel.setObjectName("Panel")
        action_layout = QVBoxLayout(action_panel)
        action_layout.setContentsMargins(18, 16, 18, 16)
        action_layout.addWidget(QLabel("Installation verwalten"))
        buttons = QHBoxLayout()
        self.install_button = QPushButton("Installieren / Aktualisieren")
        self.install_button.setObjectName("Primary")
        self.install_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.repair_button = QPushButton("Reparieren")
        self.remove_button = QPushButton("Deinstallieren")
        self.remove_button.setObjectName("Danger")
        self.install_button.clicked.connect(lambda: self.start_operation("install"))
        self.repair_button.clicked.connect(lambda: self.start_operation("repair"))
        self.remove_button.clicked.connect(self.confirm_uninstall)
        buttons.addWidget(self.install_button, 2)
        buttons.addWidget(self.repair_button, 1)
        buttons.addWidget(self.remove_button, 1)
        action_layout.addLayout(buttons)
        layout.addWidget(action_panel)

        log_panel = QFrame()
        log_panel.setObjectName("Panel")
        log_layout = QVBoxLayout(log_panel)
        log_layout.setContentsMargins(18, 16, 18, 16)
        log_title = QLabel("Installationsprotokoll")
        log_title.setObjectName("Section")
        log_layout.addWidget(log_title)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        log_layout.addWidget(self.progress)
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(190)
        log_layout.addWidget(self.log_view)
        layout.addWidget(log_panel, 1)

        footer = QHBoxLayout()
        footer.addWidget(QLabel("CyberDaemon · Linux Edition"))
        footer.addStretch(1)
        self.close_button = QPushButton("Schließen")
        self.close_button.clicked.connect(self.close)
        footer.addWidget(self.close_button)
        layout.addLayout(footer)

        self.setCentralWidget(root)
        self.write_log("Installer gestartet.")

    def write_log(self, message: str) -> None:
        self.log_view.append(message)
        self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())

    def refresh_status(self) -> None:
        self.system_label.setText(
            "{} · {} · {}".format(
                self.system.pretty_name,
                self.system.architecture,
                self.system.family.upper(),
            )
        )

        if self.backend is None:
            self.status_label.setText("Erkannt – Installer-Backend noch nicht freigeschaltet.")
            self.status_label.setStyleSheet("color: #e4b85c;")
            self.version_label.setText(self.system.reason)
            self.set_actions_enabled(False)
            self.write_log(self.system.reason)
            return

        ready, reason = self.backend.check()
        self.status_label.setText(reason)
        self.status_label.setStyleSheet("color: #79d4a3;" if ready else "color: #e47d7d;")
        version = self.backend.installed_version()
        self.version_label.setText("Installierte Version: " + (version or "Nicht installiert"))
        self.set_actions_enabled(ready)
        self.repair_button.setEnabled(ready and version is not None)
        self.remove_button.setEnabled(ready and version is not None)
        self.write_log(reason)
        self.write_log("Installierte Version: " + (version or "keine"))

    def set_actions_enabled(self, enabled: bool) -> None:
        self.install_button.setEnabled(enabled)
        self.repair_button.setEnabled(enabled)
        self.remove_button.setEnabled(enabled)

    def show_message(self, icon, title, message, buttons=QMessageBox.StandardButton.Ok, default_button=QMessageBox.StandardButton.Ok):
        dialog = QMessageBox(icon, title, message, buttons, self)
        dialog.setWindowIcon(self.windowIcon())
        dialog.setStyleSheet(self.stylesheet())
        for button in dialog.buttons():
            button.setIcon(QIcon())
        dialog.setDefaultButton(default_button)
        return dialog.exec()

    def confirm_uninstall(self) -> None:
        answer = self.show_message(
            QMessageBox.Icon.Question,
            "CyberDaemon deinstallieren",
            "CyberDaemon wird entfernt. Benutzerprofile und eigene Sounds bleiben erhalten. Fortfahren?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.start_operation("uninstall")

    def start_operation(self, operation: str) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        if self.backend is None:
            self.show_message(QMessageBox.Icon.Warning, "Nicht verfügbar", "Für dieses Betriebssystem ist noch kein Backend freigeschaltet.")
            return

        self.set_actions_enabled(False)
        self.close_button.setEnabled(False)
        self.progress.setRange(0, 0)
        self.write_log("Starte Aktion: " + operation)

        self.worker = OperationWorker(self.backend, operation)
        self.worker.log.connect(self.write_log)
        self.worker.progress.connect(self.progress.setValue)
        self.worker.succeeded.connect(self.operation_succeeded)
        self.worker.failed.connect(self.operation_failed)
        self.worker.finished.connect(self.operation_finished)
        self.worker.start()

    def operation_succeeded(self, message: str) -> None:
        self.write_log(message)
        self.show_message(QMessageBox.Icon.Information, "CyberDaemon Installer", message)

    def operation_failed(self, message: str) -> None:
        self.write_log("FEHLER: " + message)
        self.show_message(QMessageBox.Icon.Critical, "Installationsfehler", message)

    def operation_finished(self) -> None:
        self.progress.setRange(0, 100)
        self.progress.setValue(100)
        self.close_button.setEnabled(True)
        self.refresh_status()
        self.worker = None
