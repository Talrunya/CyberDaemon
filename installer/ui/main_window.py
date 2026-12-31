from __future__ import annotations

import importlib
import os
import shutil
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from PySide6.QtCore import QByteArray, QPoint, QSize, Qt, QStandardPaths, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from installer.system import detect_system
from installer.backend.arch import ArchBackend
from installer.backend.debian import DebianBackend


APP_VERSION = "0.1.0-beta.7"

# Icons are fetched on demand and cached in the user's cache directory.
# Unsupported IDs or offline systems simply use the generic Linux fallback.
DISTRO_LOGOS: dict[str, str] = {
    "arch": "https://cdn.simpleicons.org/archlinux",
    "archlinux": "https://cdn.simpleicons.org/archlinux",
    "cachyos": "https://cdn.simpleicons.org/cachyos",
    "debian": "https://cdn.simpleicons.org/debian",
    "ubuntu": "https://cdn.simpleicons.org/ubuntu",
    "linuxmint": "https://cdn.simpleicons.org/linuxmint",
    "pop": "https://cdn.simpleicons.org/popos",
    "fedora": "https://cdn.simpleicons.org/fedora",
    "nobara": "https://cdn.simpleicons.org/nobaralinux",
    "manjaro": "https://cdn.simpleicons.org/manjaro",
    "endeavouros": "https://cdn.simpleicons.org/endeavouros",
    "opensuse": "https://cdn.simpleicons.org/opensuse",
    "nixos": "https://cdn.simpleicons.org/nixos",
}


STYLESHEET = """
QMainWindow, QWidget#Root {
    background: #080d17;
    color: #e8edf7;
    font-family: "Inter", "Noto Sans", "Segoe UI", sans-serif;
    font-size: 10pt;
}
QFrame#Sidebar {
    background: transparent;
    border-right: 1px solid #243b67;
}
QFrame#TopBar {
    background: #0a1020;
    border-bottom: 1px solid #202c43;
}
QLabel#BrandTitle {
    color: #f3f6ff;
    font-size: 19pt;
    font-weight: 750;
}
QLabel#BrandAccent { color: #3b9cff; }
QLabel#Muted { color: #8e9bb2; }
QLabel#Eyebrow {
    color: #75a9f7;
    font-size: 9pt;
    font-weight: 700;
    letter-spacing: 1px;
}
QLabel#HeroTitle {
    color: #f5f7ff;
    font-size: 28pt;
    font-weight: 800;
}
QLabel#HeroSubtitle {
    color: #c1cce3;
    font-size: 11pt;
}
QLabel#HeroArt {
    background: transparent;
    border: 0;
}
QFrame#Hero {
    background: transparent;
    border: 1px solid #344d85;
    border-radius: 20px;
}
QFrame#SystemCard {
    background: #101827;
    border: 1px solid #26334a;
    border-radius: 16px;
}
QFrame#ActivityCard {
    background-color: #0d1728;
    border: 1px solid #2b4163;
    border-radius: 14px;
}
QFrame#LogCard {
    background-color: #0b1424;
    border: 1px solid #293d5d;
    border-radius: 14px;
}
QFrame#SystemCard:hover { border-color: #3a5b88; }
QFrame#ActionCardPrimary {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #1769c8, stop:0.48 #104b91, stop:1 #10264e);
    border: 1px solid #398bdd;
    border-radius: 16px;
}
QFrame#ActionCardSecondary {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #7025b8, stop:0.48 #4b1c82, stop:1 #281747);
    border: 1px solid #9c5fd0;
    border-radius: 16px;
}
QFrame#ActionCardDanger {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #9c2948, stop:0.48 #76213e, stop:1 #3d1a31);
    border: 1px solid #c05776;
    border-radius: 16px;
}
QFrame#ActionCardPrimary:hover { border: 1px solid #75bdff; }
QFrame#ActionCardSecondary:hover { border: 1px solid #c0a5ff; }
QFrame#ActionCardDanger:hover { border: 1px solid #df8298; }
QLabel#CardHeading {
    color: #e9effb;
    font-size: 12pt;
    font-weight: 700;
}
QLabel#SystemName {
    color: #f4f7ff;
    font-size: 16pt;
    font-weight: 750;
}
QLabel#SystemDetail { color: #aab8cf; }
QLabel#StatusReady {
    color: #49d69a;
    font-size: 11pt;
    font-weight: 700;
}
QLabel#StatusInstalled {
    color: #67dba5;
    font-size: 11pt;
    font-weight: 700;
}
QLabel#StatusMissing {
    color: #f0bc65;
    font-size: 11pt;
    font-weight: 700;
}
QLabel#StatusMark {
    color: #ffffff;
    background: qradialgradient(cx:0.5, cy:0.45, radius:0.72,
        fx:0.5, fy:0.4, stop:0 #5fffc0, stop:0.62 #159c70, stop:1 #07533f);
    border: 1px solid #49e8ac;
    border-radius: 28px;
    min-width: 56px;
    max-width: 56px;
    min-height: 56px;
    max-height: 56px;
    qproperty-alignment: AlignCenter;
    font-size: 25pt;
    font-weight: 900;
}
QLabel#ActionIcon {
    color: #ffffff;
    font-size: 23pt;
    font-weight: 800;
}
QFrame#ActionCardPrimary QLabel#ActionIcon { color: #8fd0ff; }
QFrame#ActionCardSecondary QLabel#ActionIcon { color: #d0baff; }
QFrame#ActionCardDanger QLabel#ActionIcon { color: #ff9aaf; }
QLabel#ActionTitle {
    color: #f1f5ff;
    font-size: 12pt;
    font-weight: 750;
}
QLabel#ActionDescription { color: #e0eaff; }
QFrame#ActionCardPrimary QLabel#ActionDescription { color: #e2efff; }
QFrame#ActionCardSecondary QLabel#ActionDescription { color: #f0e5ff; }
QFrame#ActionCardDanger QLabel#ActionDescription { color: #ffe4eb; }
QPushButton {
    background: #1a263b;
    color: #eaf1ff;
    border: 1px solid #344765;
    border-radius: 10px;
    padding: 11px 15px;
    font-weight: 700;
}
QPushButton:hover { background: #233653; border-color: #4a6b99; }
QPushButton:pressed { background: #17243a; }
QPushButton:disabled {
    color: #8995aa;
    background: #263248;
    border-color: #43516a;
}
QPushButton#Primary {
    color: white;
    border: 1px solid #43a9ff;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #087cf5, stop:1 #1451ca);
}
QPushButton#Primary:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #279bff, stop:1 #3476ef);
}
QPushButton#Repair {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #8400ea, stop:1 #4c18b7);
    color: #ffffff;
    border: 1px solid #c47aff;
}
QPushButton#Repair:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #a42cff, stop:1 #682ee0);
    border-color: #e2c4ff;
}
QPushButton#Danger {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #c51d4d, stop:1 #811333);
    color: #ffffff;
    border: 1px solid #ff6887;
}
QPushButton#Danger:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #ed285d, stop:1 #a51d43);
    border-color: #ffc0cf;
}
QToolButton#LogToggle {
    color: #cbd6e9;
    background: transparent;
    border: 0;
    padding: 4px 0;
    text-align: left;
    font-weight: 700;
}
QPlainTextEdit#LogView {
    background: #090f19;
    color: #aabbd3;
    border: 1px solid #26344b;
    border-radius: 9px;
    padding: 9px;
    font-family: "JetBrains Mono", "Cascadia Code", monospace;
    font-size: 9pt;
}
QProgressBar {
    background: #090f19;
    border: 1px solid #293852;
    border-radius: 6px;
    min-height: 10px;
    max-height: 10px;
    text-align: center;
}
QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #1e8fff, stop:1 #7b5cff);
    border-radius: 5px;
}
QFrame#StepActive { background: #142745; border: 1px solid #2767ad; border-radius: 10px; }
QFrame#StepIdle { background: transparent; border: 1px solid transparent; border-radius: 10px; }
QLabel#StepNumber {
    background: #1c2a42;
    color: #a8bbdc;
    border: 1px solid #344866;
    border-radius: 15px;
    min-width: 29px;
    max-width: 29px;
    min-height: 29px;
    max-height: 29px;
    qproperty-alignment: AlignCenter;
    font-weight: 800;
}
QLabel#StepNumberActive {
    background: #1379db;
    color: white;
    border: 1px solid #52a9ff;
    border-radius: 15px;
    min-width: 29px;
    max-width: 29px;
    min-height: 29px;
    max-height: 29px;
    qproperty-alignment: AlignCenter;
    font-weight: 800;
}
QLabel#StepTitle { color: #dce5f6; font-weight: 700; }
QLabel#StepSub { color: #7f91ad; font-size: 9pt; }
QLabel#Footer { color: #71819b; font-size: 9pt; }
QMessageBox { background: #101827; color: #e8edf7; }
QMessageBox QLabel { color: #e8edf7; }
"""


class ActionCardFrame(QFrame):
    """Opaque, saturated action surface above the shared energy background."""

    PALETTES = {
        "Primary": {
            "start": "#176ac8",
            "middle": "#104b91",
            "end": "#10284f",
            "border": "#398bdd",
            "glow": "#2479cf",
        },
        "Repair": {
            "start": "#7025b8",
            "middle": "#4b1c82",
            "end": "#281747",
            "border": "#9c5fd0",
            "glow": "#814db6",
        },
        "Danger": {
            "start": "#9c2948",
            "middle": "#76213e",
            "end": "#3d1a31",
            "border": "#c05776",
            "glow": "#9c405c",
        },
    }

    def __init__(self, variant: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.variant = variant if variant in self.PALETTES else "Repair"
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().paintEvent(event)
        painter = QPainter(self)
        if not painter.isActive():
            return
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

            bounds = self.rect().adjusted(1, 1, -1, -1)
            path = QPainterPath()
            path.addRoundedRect(bounds, 16, 16)
            palette = self.PALETTES[self.variant]

            fill = QLinearGradient(0, 0, self.width(), self.height())
            fill.setColorAt(0.0, QColor(palette["start"]))
            fill.setColorAt(0.52, QColor(palette["middle"]))
            fill.setColorAt(1.0, QColor(palette["end"]))
            painter.fillPath(path, fill)

            # A restrained top sheen gives the colored cards depth without
            # allowing the energy texture behind them to wash out the fill.
            sheen = QLinearGradient(0, 0, self.width() * 0.75, self.height() * 0.8)
            sheen.setColorAt(0.0, QColor(255, 255, 255, 42))
            sheen.setColorAt(0.42, QColor(255, 255, 255, 13))
            sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.fillPath(path, sheen)

            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(palette["border"]), 1.25))
            painter.drawPath(path)
        finally:
            painter.end()


class CyberRoot(QWidget):
    """Window canvas with a single energy texture sampled from the hero artwork."""

    def __init__(self, energy_art: Path, parent: QWidget | None = None):
        super().__init__(parent)
        self.energy_art = QPixmap(str(energy_art)) if energy_art.is_file() else QPixmap()
        self.setObjectName("Root")

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        if not painter.isActive():
            return
        try:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.fillRect(self.rect(), QColor("#080d17"))
            if not self.energy_art.isNull():
                # A continuous plasma field from the same source artwork as the
                # wolf banner. It is intentionally only an energy crop, not a
                # second oversized wolf in the background.
                target_height = min(self.height(), max(300, int(self.height() * 0.56)))
                scaled = self.energy_art.scaled(
                    QSize(self.width(), target_height),
                    Qt.AspectRatioMode.IgnoreAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                painter.setOpacity(0.88)
                painter.drawPixmap(0, self.height() - target_height, scaled)
                painter.setOpacity(1.0)
        finally:
            painter.end()


class HeroBanner(QFrame):
    """Clean navy hero surface; the artwork is overlaid separately to break the frame."""

    def __init__(self, artwork: Path, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Hero")
        self.setMinimumHeight(184)
        self.setMaximumHeight(206)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().paintEvent(event)
        painter = QPainter(self)
        if not painter.isActive():
            return
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            bounds = self.rect().adjusted(1, 1, -1, -1)
            path = QPainterPath()
            path.addRoundedRect(bounds, 18, 18)

            background = QLinearGradient(0, 0, self.width(), self.height())
            background.setColorAt(0.0, QColor("#101c3b"))
            background.setColorAt(0.48, QColor("#0b1530"))
            background.setColorAt(0.78, QColor("#10102e"))
            background.setColorAt(1.0, QColor("#170f35"))
            painter.fillPath(path, background)

            # A subtle cool highlight along the art side leaves room for the
            # large wolf overlay without turning the whole banner into a tile.
            glow = QLinearGradient(self.width() * 0.48, 0, self.width(), self.height())
            glow.setColorAt(0.0, QColor(20, 72, 150, 0))
            glow.setColorAt(0.58, QColor(24, 81, 175, 45))
            glow.setColorAt(1.0, QColor(58, 33, 115, 64))
            painter.fillPath(path, glow)

            painter.setPen(QPen(QColor("#3a5790"), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
        finally:
            painter.end()


class HeroSpillOverlay(QWidget):
    """Large feathered hero artwork that slightly breaks out of the banner frame."""

    def __init__(self, artwork: Path, parent: QWidget | None = None):
        super().__init__(parent)
        self.artwork = QPixmap(str(artwork)) if artwork.is_file() else QPixmap()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self.artwork.isNull() or self.width() <= 0 or self.height() <= 0:
            return

        layer = QPixmap(self.size())
        layer.fill(Qt.GlobalColor.transparent)
        layer_painter = QPainter(layer)
        if not layer_painter.isActive():
            return
        try:
            layer_painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            scaled = self.artwork.scaled(
                QSize(self.width(), self.height() + 26),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            source_x = max(0, (scaled.width() - self.width()) // 2)
            source_y = max(0, (scaled.height() - self.height()) // 2)
            source_rect = scaled.rect().adjusted(
                source_x,
                source_y,
                -max(0, scaled.width() - self.width() - source_x),
                -max(0, scaled.height() - self.height() - source_y),
            )
            layer_painter.drawPixmap(self.rect(), scaled, source_rect)

            # Feather the left edge into the banner; the wolf remains crisp on
            # the right and extends a little above and beyond the frame.
            layer_painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            mask = QLinearGradient(0, 0, self.width(), 0)
            mask.setColorAt(0.0, QColor(255, 255, 255, 0))
            mask.setColorAt(0.18, QColor(255, 255, 255, 28))
            mask.setColorAt(0.42, QColor(255, 255, 255, 205))
            mask.setColorAt(0.62, QColor(255, 255, 255, 255))
            mask.setColorAt(1.0, QColor(255, 255, 255, 255))
            layer_painter.fillRect(layer.rect(), mask)
        finally:
            layer_painter.end()

        painter = QPainter(self)
        if not painter.isActive():
            return
        try:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.setOpacity(0.97)
            painter.drawPixmap(0, 0, layer)
        finally:
            painter.end()


class CyberSidebar(QFrame):
    """Glass-like sidebar that lets the shared plasma background show through."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(250)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().paintEvent(event)
        painter = QPainter(self)
        if not painter.isActive():
            return
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            glass = QLinearGradient(0, 0, 0, self.height())
            glass.setColorAt(0.0, QColor(8, 13, 27, 252))
            glass.setColorAt(0.55, QColor(8, 13, 27, 244))
            glass.setColorAt(0.78, QColor(9, 15, 32, 205))
            glass.setColorAt(1.0, QColor(11, 12, 35, 132))
            painter.fillRect(self.rect(), glass)
            painter.setPen(QPen(QColor(48, 73, 125, 150), 1))
            painter.drawLine(self.width() - 1, 0, self.width() - 1, self.height())
        finally:
            painter.end()


class LogoDownloadWorker(QThread):
    downloaded = Signal(bytes)
    failed = Signal(str)

    def __init__(self, url: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.url = url

    def run(self) -> None:
        request = urllib.request.Request(
            self.url,
            headers={"User-Agent": "CyberDaemon-Installer/0.1"},
        )
        try:
            with urllib.request.urlopen(request, timeout=8) as response:
                data = response.read(512 * 1024 + 1)
            if len(data) > 512 * 1024:
                raise ValueError("Logo-Datei ist unerwartet groß.")
            if b"<svg" not in data[:4096].lower():
                raise ValueError("Die Logoquelle hat keine SVG-Datei geliefert.")
            self.downloaded.emit(data)
        except (OSError, ValueError, urllib.error.URLError) as exc:
            self.failed.emit(str(exc))


class DistroLogo(QLabel):
    def __init__(self, os_id: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(78, 78)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setToolTip("Distributionslogo – wird bei Verfügbarkeit online geladen")
        self.setText("🐧")
        self.setStyleSheet(
            "background:#0b1220;border:1px solid #263956;border-radius:16px;"
            "font-size:34pt;color:#d9e7ff;"
        )
        self.os_id = os_id.lower()
        self.logo_worker: LogoDownloadWorker | None = None
        self.cache_file = self._cache_path()
        if self.cache_file.is_file():
            try:
                self._set_svg(self.cache_file.read_bytes())
                return
            except (OSError, ValueError):
                self.cache_file.unlink(missing_ok=True)
        url = DISTRO_LOGOS.get(self.os_id)
        if url:
            self.logo_worker = LogoDownloadWorker(url, self)
            self.logo_worker.downloaded.connect(self._download_finished)
            self.logo_worker.failed.connect(lambda _reason: self.setText("🐧"))
            self.logo_worker.start()

    def _cache_path(self) -> Path:
        base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)
        if not base:
            base = str(Path.home() / ".cache" / "CyberDaemon")
        path = Path(base) / "installer" / "distro-logos" / f"{self.os_id}.svg"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def _set_svg(self, data: bytes) -> None:
        renderer = QSvgRenderer(QByteArray(data))
        if not renderer.isValid():
            raise ValueError("Ungültige SVG-Logo-Datei")
        pixmap = QPixmap(64, 64)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        self.setPixmap(pixmap)
        self.setText("")

    def _download_finished(self, data: bytes) -> None:
        try:
            self._set_svg(data)
            self.cache_file.write_bytes(data)
        except (OSError, ValueError):
            self.setText("🐧")


class OperationWorker(QThread):
    log = Signal(str)
    progress = Signal(int)
    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(self, backend: Any, operation: str):
        super().__init__()
        self.backend = backend
        self.operation = operation

    def run(self) -> None:
        self.backend.log_callback = self.log.emit
        self.backend.progress_callback = self.progress.emit
        try:
            if self.operation == "install":
                self.log.emit("Lade und installiere CyberDaemon ...")
                version = self.backend.install()
                self.succeeded.emit("CyberDaemon wurde erfolgreich installiert bzw. aktualisiert.\n\n" + version)
            elif self.operation == "repair":
                self.log.emit("Repariere die vorhandene Installation ...")
                repair = getattr(self.backend, "repair", None)
                version = repair() if callable(repair) else self.backend.install()
                self.succeeded.emit("CyberDaemon wurde erfolgreich repariert.\n\n" + version)
            elif self.operation == "uninstall":
                self.log.emit("Deinstalliere CyberDaemon ...")
                self.backend.uninstall()
                self.succeeded.emit("CyberDaemon wurde erfolgreich deinstalliert.")
            else:
                raise RuntimeError("Unbekannte Installer-Aktion.")
        except Exception as exc:  # surfaced in the GUI and in the log
            self.failed.emit(str(exc))


def _create_backend(system: Any) -> Any | None:
    family = system.family
    if family == "arch":
        return ArchBackend()
    if family == "debian":
        return DebianBackend()
    if family == "fedora":
        module = importlib.import_module("installer.backend.fedora")
        for class_name in ("FedoraBackend", "NobaraBackend", "RpmBackend"):
            backend_class = getattr(module, class_name, None)
            if backend_class is not None:
                return backend_class()
        for name in dir(module):
            candidate = getattr(module, name)
            if isinstance(candidate, type) and name.lower().endswith("backend"):
                return candidate()
        raise RuntimeError("Das Fedora-Backend wurde gefunden, aber keine Backend-Klasse exportiert.")
    return None


class InstallerWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.project_dir = Path(__file__).resolve().parents[2]
        self.system = detect_system()
        self.backend_error: str | None = None
        try:
            self.backend = _create_backend(self.system)
        except Exception as exc:
            self.backend = None
            self.backend_error = str(exc)
        self.worker: OperationWorker | None = None
        self.current_step = 0
        self.setWindowTitle(f"CyberDaemon Installer · {APP_VERSION}")
        self.setWindowIcon(QIcon(str(self.project_dir / "ui" / "assets" / "cyberdaemon_emblem.png")))
        self.setStyleSheet(STYLESHEET)
        self._build_ui()
        self.refresh_status()

        # Start at a screen-aware size, never maximized. Fix the final size
        # after constructing the UI so the carefully balanced cards cannot
        # be stretched out of proportion by the user.
        screen = QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            target_width = min(1140, max(930, int(available.width() * 0.84)), available.width() - 24)
            target_height = min(820, max(700, int(available.height() * 0.86)), available.height() - 32)
            self.setFixedSize(target_width, target_height)
            self.move(available.center() - self.rect().center())
        else:
            self.setFixedSize(1120, 790)

    def _build_ui(self) -> None:
        energy_path = self.project_dir / "ui" / "assets" / "cyberdaemon_energy_backdrop.png"
        root = CyberRoot(energy_path)
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self.sidebar = self._build_sidebar()
        root_layout.addWidget(self.sidebar)

        content = QWidget()
        content.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        content.setStyleSheet("background: transparent;")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(22, 16, 22, 14)
        content_layout.setSpacing(13)

        top_bar = QHBoxLayout()
        top_bar.setSpacing(12)
        brand_icon = QLabel()
        logo_path = self.project_dir / "ui" / "assets" / "cyberdaemon_emblem.png"
        if logo_path.is_file():
            pixmap = QPixmap(str(logo_path))
            brand_icon.setPixmap(pixmap.scaled(44, 44, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        top_bar.addWidget(brand_icon)
        brand_text = QVBoxLayout()
        title = QLabel('Cyber<span style="color:#3b9cff">Daemon</span>')
        title.setObjectName("BrandTitle")
        title.setTextFormat(Qt.TextFormat.RichText)
        subtitle = QLabel("LINUX INSTALLATION MANAGER")
        subtitle.setObjectName("Eyebrow")
        brand_text.addWidget(title)
        brand_text.addWidget(subtitle)
        top_bar.addLayout(brand_text)
        top_bar.addStretch(1)
        self.header_version = QLabel(f"BETA 7  ·  {APP_VERSION}")
        self.header_version.setObjectName("Muted")
        top_bar.addWidget(self.header_version, 0, Qt.AlignmentFlag.AlignVCenter)
        content_layout.addLayout(top_bar)

        hero_art_path = self.project_dir / "ui" / "assets" / "cyberdaemon_hero_art.png"
        hero = HeroBanner(hero_art_path)
        self.hero_banner = hero
        self.hero_art_path = hero_art_path
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(24, 16, 20, 16)
        hero_layout.setSpacing(14)
        hero.setMinimumHeight(184)
        hero_text = QVBoxLayout()
        eyebrow = QLabel("CYBERDAEMON // LINUX EDITION")
        eyebrow.setObjectName("Eyebrow")
        hero_title = QLabel("Dein Headset.")
        hero_title.setObjectName("HeroTitle")
        hero_title.setStyleSheet("font-size:27pt;")
        hero_subtitle = QLabel(
            "Installieren, aktualisieren oder reparieren –\n"
            "sicher und direkt für deine Linux-Distribution."
        )
        hero_subtitle.setWordWrap(True)
        hero_subtitle.setObjectName("HeroSubtitle")
        hero_text.addWidget(eyebrow)
        hero_text.addSpacing(6)
        hero_text.addWidget(hero_title)
        hero_text.addWidget(hero_subtitle)
        hero_text.addStretch(1)
        hero_layout.addLayout(hero_text, 5)
        hero_layout.addStretch(4)
        content_layout.addWidget(hero)

        system_card = QFrame()
        system_card.setObjectName("SystemCard")
        system_layout = QHBoxLayout(system_card)
        system_layout.setContentsMargins(16, 13, 16, 13)
        system_layout.setSpacing(18)
        system_card.setMinimumHeight(112)
        self.distro_logo = DistroLogo(self.system.os_id)
        system_layout.addWidget(self.distro_logo)
        system_info = QVBoxLayout()
        system_info.setSpacing(4)
        system_heading = QLabel("SYSTEM ERKANNT")
        system_heading.setObjectName("Eyebrow")
        self.distro_name = QLabel(self.system.pretty_name)
        self.distro_name.setObjectName("SystemName")
        self.distro_detail = QLabel()
        self.distro_detail.setObjectName("SystemDetail")
        system_info.addWidget(system_heading)
        system_info.addWidget(self.distro_name)
        system_info.addWidget(self.distro_detail)
        system_layout.addLayout(system_info, 1)
        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.VLine)
        divider.setStyleSheet("color:#2c3b55;max-width:1px;")
        system_layout.addWidget(divider)
        status_mark = QLabel("✓")
        status_mark.setObjectName("StatusMark")
        system_layout.addWidget(status_mark)
        status_info = QVBoxLayout()
        status_info.setSpacing(5)
        status_title = QLabel("CYBERDAEMON STATUS")
        status_title.setObjectName("Eyebrow")
        self.status_label = QLabel("Prüfe System ...")
        self.status_label.setObjectName("StatusReady")
        self.version_label = QLabel("Installierte Version wird ermittelt")
        self.version_label.setObjectName("SystemDetail")
        status_info.addWidget(status_title)
        status_info.addWidget(self.status_label)
        status_info.addWidget(self.version_label)
        system_layout.addLayout(status_info, 1)
        content_layout.addWidget(system_card)

        actions = QHBoxLayout()
        actions.setSpacing(12)
        self.install_button = self._action_card(
            "↓", "Installieren / Aktualisieren",
            "Neuste Version von GitHub beziehen und installieren.", "Primary",
            lambda: self.start_operation("install"),
        )
        self.repair_button = self._action_card(
            "✧", "Reparieren",
            "Eine beschädigte Installation wiederherstellen.", "Repair",
            lambda: self.start_operation("repair"),
        )
        self.remove_button = self._action_card(
            "×", "Deinstallieren",
            "CyberDaemon vom System entfernen. Profile bleiben erhalten.", "Danger",
            self.confirm_uninstall,
        )
        self.install_button.action_button.setText("Jetzt installieren  ›")
        self.repair_button.action_button.setText("Reparatur starten  ›")
        self.remove_button.action_button.setText("Jetzt entfernen  ›")
        self._add_card_glow(self.install_button, "#2479cf", 20)
        self._add_card_glow(self.repair_button, "#814db6", 22)
        self._add_card_glow(self.remove_button, "#9c405c", 20)
        actions.addWidget(self.install_button, 1)
        actions.addWidget(self.repair_button, 1)
        actions.addWidget(self.remove_button, 1)
        content_layout.addLayout(actions)

        activity_card = QFrame()
        activity_card.setObjectName("ActivityCard")
        activity_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        activity_card.setStyleSheet(
            "QFrame#ActivityCard { background-color:#0d1728; "
            "border:1px solid #2b4163; border-radius:14px; }"
        )
        activity_layout = QVBoxLayout(activity_card)
        activity_layout.setContentsMargins(16, 10, 16, 10)
        activity_layout.setSpacing(9)
        activity_header = QHBoxLayout()
        activity_title = QLabel("INSTALLATIONSSTATUS")
        activity_title.setObjectName("Eyebrow")
        self.activity_label = QLabel("Bereit")
        self.activity_label.setObjectName("SystemDetail")
        activity_header.addWidget(activity_title)
        activity_header.addStretch(1)
        activity_header.addWidget(self.activity_label)
        activity_layout.addLayout(activity_header)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        activity_layout.addWidget(self.progress)
        content_layout.addWidget(activity_card)

        log_card = QFrame()
        log_card.setObjectName("LogCard")
        log_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        log_card.setStyleSheet(
            "QFrame#LogCard { background-color:#0b1424; "
            "border:1px solid #293d5d; border-radius:14px; }"
        )
        log_layout = QVBoxLayout(log_card)
        log_layout.setContentsMargins(16, 7, 16, 9)
        log_layout.setSpacing(6)
        self.log_toggle = QToolButton()
        self.log_toggle.setObjectName("LogToggle")
        self.log_toggle.setText("›   Installationsprotokoll anzeigen")
        self.log_toggle.setCheckable(True)
        self.log_toggle.setChecked(False)
        self.log_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.log_toggle.toggled.connect(self._toggle_log)
        log_layout.addWidget(self.log_toggle)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("LogView")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(1500)
        self.log_view.setMinimumHeight(120)
        self.log_view.setMaximumHeight(150)
        self.log_view.setVisible(False)
        log_layout.addWidget(self.log_view)
        content_layout.addWidget(log_card)
        content_layout.addStretch(1)

        footer = QHBoxLayout()
        footer_label = QLabel("CYBERDAEMON  ·  OPEN SOURCE  ·  COMMUNITY DRIVEN")
        footer_label.setObjectName("Footer")
        footer.addWidget(footer_label)
        footer.addStretch(1)
        self.close_button = QPushButton("Schließen")
        self.close_button.clicked.connect(self.close)
        footer.addWidget(self.close_button)
        content_layout.addLayout(footer)

        scroll_area = QScrollArea()
        scroll_area.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        scroll_area.setStyleSheet("QScrollArea { background: transparent; border: 0; } QScrollArea > QWidget > QWidget { background: transparent; }")
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll_area.setWidget(content)
        scroll_area.viewport().setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        scroll_area.viewport().setStyleSheet("background: transparent;")
        root_layout.addWidget(scroll_area, 1)
        self.setCentralWidget(root)

        self.hero_overlay = HeroSpillOverlay(hero_art_path, content)
        self.hero_overlay.raise_()
        QTimer.singleShot(0, self._position_hero_overlay)
        self.write_log("CyberDaemon Installer gestartet.")

    def _position_hero_overlay(self) -> None:
        if not hasattr(self, "hero_overlay") or not hasattr(self, "hero_banner"):
            return
        content = self.hero_overlay.parentWidget()
        if content is None:
            return
        hero_origin = self.hero_banner.mapTo(content, QPoint(0, 0))
        hero_width = self.hero_banner.width()
        hero_height = self.hero_banner.height()
        left = hero_origin.x() + int(hero_width * 0.45)
        top = max(0, hero_origin.y() - 13)
        width = max(1, content.width() - left)
        height = hero_height + 25
        self.hero_overlay.setGeometry(left, top, width, height)
        self.hero_overlay.raise_()

    def _build_sidebar(self) -> QFrame:
        sidebar = CyberSidebar()
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(12, 12, 12, 14)
        layout.setSpacing(6)
        sidebar_mascot = QLabel()
        sidebar_mascot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sidebar_mascot.setFixedHeight(174)
        sidebar_art_path = self.project_dir / "ui" / "assets" / "cyberdaemon_daemon.png"
        if not sidebar_art_path.is_file():
            sidebar_art_path = self.project_dir / "ui" / "assets" / "cyberdaemon_hero_art.png"
        if sidebar_art_path.is_file():
            sidebar_pixmap = QPixmap(str(sidebar_art_path))
            sidebar_mascot.setPixmap(
                sidebar_pixmap.scaled(
                    220, 166,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        layout.addWidget(sidebar_mascot)
        brand = QLabel('<span style="color:#f4f7ff">Cyber</span><span style="color:#26a6ff">Daemon</span>')
        brand.setTextFormat(Qt.TextFormat.RichText)
        brand.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand.setStyleSheet("font-size:18pt;font-weight:850;padding:0 2px 3px 2px;")
        layout.addWidget(brand)
        tagline = QLabel("LINUX INSTALLATION MANAGER")
        tagline.setObjectName("Eyebrow")
        tagline.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tagline.setStyleSheet("font-size:8pt;letter-spacing:0.6px;padding-bottom:8px;")
        layout.addWidget(tagline)
        layout.addSpacing(14)
        self.step_rows: list[tuple[QFrame, QLabel, QLabel, QLabel]] = []
        steps = [
            ("01", "Willkommen", "Übersicht"),
            ("02", "Systemprüfung", "Kompatibilität"),
            ("03", "Download", "Paket beziehen"),
            ("04", "Installation", "Änderungen anwenden"),
            ("05", "Abschluss", "Fertigstellung"),
        ]
        for index, (number, title, sub) in enumerate(steps):
            row = QFrame()
            row.setObjectName("StepIdle")
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(8, 8, 8, 8)
            row_layout.setSpacing(10)
            number_label = QLabel(number)
            number_label.setObjectName("StepNumber")
            text_layout = QVBoxLayout()
            text_layout.setSpacing(2)
            title_label = QLabel(title)
            title_label.setObjectName("StepTitle")
            sub_label = QLabel(sub)
            sub_label.setObjectName("StepSub")
            text_layout.addWidget(title_label)
            text_layout.addWidget(sub_label)
            row_layout.addWidget(number_label)
            row_layout.addLayout(text_layout, 1)
            layout.addWidget(row)
            self.step_rows.append((row, number_label, title_label, sub_label))
        layout.addStretch(1)
        side_footer = QLabel("CyberDaemon\nNative Linux Control")
        side_footer.setStyleSheet("color:#657793;font-size:9pt;padding:8px 10px;")
        layout.addWidget(side_footer)
        self._set_step(0)
        return sidebar

    @staticmethod
    def _add_card_glow(card: QFrame, color: str, blur: int = 24) -> None:
        glow = QGraphicsDropShadowEffect(card)
        glow.setBlurRadius(max(16, blur - 4))
        glow_color = QColor(color)
        glow_color.setAlpha(118)
        glow.setColor(glow_color)
        glow.setOffset(0, 0)
        card.setGraphicsEffect(glow)

    def _action_card(
        self,
        icon_text: str,
        title_text: str,
        description: str,
        button_id: str,
        callback,
    ) -> QFrame:
        card = ActionCardFrame(button_id)
        card.setObjectName({
            "Primary": "ActionCardPrimary",
            "Repair": "ActionCardSecondary",
            "Danger": "ActionCardDanger",
        }.get(button_id, "ActionCardSecondary"))
        card.setMinimumHeight(176)
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 13, 16, 13)
        layout.setSpacing(8)
        icon = QLabel(icon_text)
        icon.setObjectName("ActionIcon")
        icon.setMinimumHeight(32)
        title = QLabel(title_text)
        title.setObjectName("ActionTitle")
        title.setWordWrap(True)
        text = QLabel(description)
        text.setObjectName("ActionDescription")
        text.setWordWrap(True)
        button = QPushButton("Auswählen  ›")
        button.setObjectName(button_id)
        button.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        button_styles = {
            "Primary": """
                QPushButton { color:#ffffff; background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #176fcb,stop:1 #174f9f); border:1px solid #5b9fdc; border-radius:10px; padding:11px 15px; font-weight:800; }
                QPushButton:hover { background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #2384df,stop:1 #2364b8); border-color:#a8d7ff; }
                QPushButton:pressed { background:#064da9; }
                QPushButton:disabled { color:#aab8cf; background:#294b78; border-color:#526f9b; }
            """,
            "Repair": """
                QPushButton { color:#ffffff; background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #7528b9,stop:1 #51218d); border:1px solid #aa78d6; border-radius:10px; padding:11px 15px; font-weight:800; }
                QPushButton:hover { background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #8e35cf,stop:1 #6731a7); border-color:#e0c3f6; }
                QPushButton:pressed { background:#4a0b94; }
                QPushButton:disabled { color:#b5a7c9; background:#45305e; border-color:#725b92; }
            """,
            "Danger": """
                QPushButton { color:#ffffff; background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #a52e50,stop:1 #79223f); border:1px solid #d4778f; border-radius:10px; padding:11px 15px; font-weight:800; }
                QPushButton:hover { background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #bd3b60,stop:1 #8c2b4a); border-color:#efb8c6; }
                QPushButton:pressed { background:#851039; }
                QPushButton:disabled { color:#c0a3ae; background:#633044; border-color:#8a5368; }
            """,
        }
        button.setStyleSheet(button_styles.get(button_id, button_styles["Repair"]))
        button.clicked.connect(callback)
        layout.addWidget(icon)
        layout.addWidget(title)
        layout.addWidget(text, 1)
        layout.addWidget(button)
        card.action_button = button  # retained for status-based enable/disable
        return card

    def _set_step(self, active: int) -> None:
        self.current_step = max(0, min(4, active))
        for index, (row, number, title, sub) in enumerate(self.step_rows):
            is_active = index == self.current_step
            row.setObjectName("StepActive" if is_active else "StepIdle")
            number.setObjectName("StepNumberActive" if is_active else "StepNumber")
            if index < self.current_step:
                number.setText("✓")
            else:
                number.setText(f"{index + 1:02d}")
            row.style().unpolish(row)
            row.style().polish(row)
            number.style().unpolish(number)
            number.style().polish(number)

    def _toggle_log(self, expanded: bool) -> None:
        self.log_view.setVisible(expanded)
        self.log_toggle.setText(
            "⌄   Installationsprotokoll ausblenden"
            if expanded else "›   Installationsprotokoll anzeigen"
        )

    def write_log(self, message: str) -> None:
        self.log_view.appendPlainText(message)
        scrollbar = self.log_view.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def refresh_status(self) -> None:
        desktop = os.environ.get("XDG_CURRENT_DESKTOP") or os.environ.get("XDG_SESSION_DESKTOP") or "Linux Desktop"
        desktop = desktop.replace(":", " / ")
        version = f" · {self.system.version_id}" if self.system.version_id else ""
        self.distro_detail.setText(
            f"{self.system.architecture.upper()}  ·  {desktop}{version}"
        )
        if self.backend is None:
            reason = self.backend_error or self.system.reason
            self.status_label.setText("Nicht unterstützt / Backend fehlt")
            self.status_label.setObjectName("StatusMissing")
            self.status_label.setStyleSheet("color:#f0bc65;")
            self.version_label.setText(reason)
            self._set_actions_enabled(False)
            self.write_log(reason)
            return

        ready, reason = self.backend.check()
        version = self.backend.installed_version()
        if not ready:
            self.status_label.setText("System nicht bereit")
            self.status_label.setStyleSheet("color:#f0bc65;")
        elif version:
            self.status_label.setText("Installiert")
            self.status_label.setStyleSheet("color:#49d69a;")
        else:
            self.status_label.setText("Nicht installiert")
            self.status_label.setStyleSheet("color:#72b4ff;")
        self.version_label.setText("Installierte Version: " + (version or "–"))
        self._set_actions_enabled(ready, bool(version))
        self.write_log(reason)
        self.write_log("Installierte Version: " + (version or "keine"))

    def _set_actions_enabled(self, ready: bool, installed: bool = False) -> None:
        self.install_button.action_button.setEnabled(ready)
        self.repair_button.action_button.setEnabled(ready and installed)
        self.remove_button.action_button.setEnabled(ready and installed)

    def show_message(
        self,
        icon: QMessageBox.Icon,
        title: str,
        message: str,
        buttons: QMessageBox.StandardButton = QMessageBox.StandardButton.Ok,
        default_button: QMessageBox.StandardButton = QMessageBox.StandardButton.Ok,
    ) -> int:
        dialog = QMessageBox(icon, title, message, buttons, self)
        dialog.setWindowIcon(self.windowIcon())
        dialog.setStyleSheet(STYLESHEET)
        for button in dialog.buttons():
            button.setIcon(QIcon())
        dialog.setDefaultButton(default_button)
        return dialog.exec()

    def confirm_uninstall(self) -> None:
        answer = self.show_message(
            QMessageBox.Icon.Warning,
            "CyberDaemon deinstallieren",
            "CyberDaemon wird vom System entfernt.\nBenutzerprofile und eigene Sounds bleiben erhalten.\n\nFortfahren?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.start_operation("uninstall")

    def start_operation(self, operation: str) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        if self.backend is None:
            self.show_message(QMessageBox.Icon.Warning, "Nicht verfügbar", self.backend_error or self.system.reason)
            return
        self._set_actions_enabled(False)
        self.close_button.setEnabled(False)
        self.progress.setValue(0)
        self.activity_label.setText("Aktion wird vorbereitet ...")
        self.log_toggle.setChecked(True)
        self._set_step(1 if operation == "install" else 3)
        self.write_log("Starte Aktion: " + operation)

        self.worker = OperationWorker(self.backend, operation)
        self.worker.log.connect(self.write_log)
        self.worker.progress.connect(self._progress_changed)
        self.worker.succeeded.connect(self.operation_succeeded)
        self.worker.failed.connect(self.operation_failed)
        self.worker.finished.connect(self.operation_finished)
        self.worker.start()

    def _progress_changed(self, value: int) -> None:
        value = max(0, min(100, value))
        self.progress.setValue(value)
        if value < 20:
            self._set_step(1)
            self.activity_label.setText("System und Paket werden geprüft")
        elif value < 50:
            self._set_step(2)
            self.activity_label.setText("Paket wird heruntergeladen und geprüft")
        elif value < 95:
            self._set_step(3)
            self.activity_label.setText("CyberDaemon wird installiert")
        else:
            self._set_step(4)
            self.activity_label.setText("Vorgang wird abgeschlossen")

    def operation_succeeded(self, message: str) -> None:
        self.progress.setValue(100)
        self._set_step(4)
        self.activity_label.setText("Vorgang erfolgreich abgeschlossen")
        self.write_log(message.replace("\n", " · "))
        self.show_message(QMessageBox.Icon.Information, "CyberDaemon Installer", message)

    def operation_failed(self, message: str) -> None:
        self.activity_label.setText("Vorgang fehlgeschlagen")
        self._set_step(1)
        self.write_log("FEHLER: " + message)
        self.show_message(QMessageBox.Icon.Critical, "Installationsfehler", message)

    def operation_finished(self) -> None:
        self.close_button.setEnabled(True)
        self.refresh_status()
        if self.progress.value() < 100 and self.activity_label.text() != "Vorgang fehlgeschlagen":
            self.progress.setValue(0)
            self.activity_label.setText("Bereit")
            self._set_step(0)
        self.worker = None

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self.worker is not None and self.worker.isRunning():
            self.show_message(
                QMessageBox.Icon.Warning,
                "Installation läuft",
                "CyberDaemon führt gerade eine Systemaktion aus.\nBitte warte, bis der Vorgang abgeschlossen ist.",
            )
            event.ignore()
            return
        event.accept()
