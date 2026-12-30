from __future__ import annotations

from datetime import datetime
from typing import Any

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from hardware.diagnostics import run_system_diagnostics
from .theme import CYAN, GREEN, MAGENTA, TEXT_SECONDARY


class DiagnosticsWorker(QThread):
    """Run system diagnostics without blocking the GUI thread."""

    report_ready = Signal(object)
    failed = Signal(str)

    def run(self) -> None:
        try:
            report = run_system_diagnostics()
            self.report_ready.emit(report)
        except Exception as exc:
            self.failed.emit(str(exc))


class DiagnosticCheckCard(QFrame):
    """Compact visual representation of one diagnostic check."""

    STATUS_COLORS = {
        "ok": GREEN,
        "warning": "#FFB347",
        "error": MAGENTA,
        "unknown": TEXT_SECONDARY,
    }

    STATUS_LABELS = {
        "ok": "PASS",
        "warning": "WARNING",
        "error": "ERROR",
        "unknown": "UNKNOWN",
    }

    def __init__(
        self,
        name: str,
        status: str,
        summary: str,
        details: dict[str, Any] | None = None,
        parent=None,
    ):
        super().__init__(parent)

        self.setObjectName("card")
        self.setSizePolicy(
            QSizePolicy.Expanding,
            QSizePolicy.Minimum,
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(9)

        header = QHBoxLayout()
        header.setSpacing(10)

        title = QLabel(name.upper().replace("_", " "))
        title.setStyleSheet(
            f"color: {CYAN};"
            "font-size: 12px;"
            "font-weight: 800;"
            "letter-spacing: 1px;"
        )

        status_label = QLabel(
            self.STATUS_LABELS.get(status, status.upper())
        )
        status_label.setAlignment(
            Qt.AlignRight | Qt.AlignVCenter
        )
        status_label.setStyleSheet(
            f"color: {self.STATUS_COLORS.get(status, TEXT_SECONDARY)};"
            "font-size: 10px;"
            "font-weight: 900;"
            "letter-spacing: 1px;"
        )

        header.addWidget(title)
        header.addStretch()
        header.addWidget(status_label)

        layout.addLayout(header)

        summary_label = QLabel(summary)
        summary_label.setWordWrap(True)
        summary_label.setStyleSheet(
            "font-size: 13px;"
            "font-weight: 600;"
        )
        layout.addWidget(summary_label)

        detail_text = self._format_details(
            name,
            details or {},
        )

        if detail_text:
            detail_label = QLabel(detail_text)
            detail_label.setWordWrap(True)
            detail_label.setStyleSheet(
                f"color: {TEXT_SECONDARY};"
                "font-size: 10px;"
                "font-weight: 500;"
            )
            tooltip = self._format_tooltip(name, details or {})
            if tooltip:
                detail_label.setToolTip(tooltip)
            layout.addWidget(detail_label)

    @staticmethod
    def _short_device_name(value: str, max_length: int = 48) -> str:
        """Return a readable device label while retaining the full value in a tooltip."""
        raw = str(value).strip()
        lowered = raw.lower()

        if "corsair_hs80_max" in lowered or "corsair hs80 max" in lowered:
            return "Corsair HS80 MAX Wireless"

        for prefix in ("alsa_input.", "alsa_output."):
            if lowered.startswith(prefix):
                raw = raw[len(prefix):]
                break

        raw = raw.replace("cyberdaemon-", "CyberDaemon ")
        raw = raw.replace("_", " ")
        raw = raw.replace("-", " ")
        raw = " ".join(raw.split())

        if len(raw) > max_length:
            return raw[:max_length - 1].rstrip() + "…"
        return raw

    @staticmethod
    def _format_tooltip(name: str, details: dict[str, Any]) -> str:
        """Expose complete device identifiers on hover without cluttering cards."""
        entries: list[str] = []
        keys = (
            ("default_sink", "Full default output"),
            ("default_source", "Full default input"),
            ("hs80_target", "Full HS80 target"),
            ("target_sink", "Full target sink"),
        )
        for key, label in keys:
            value = details.get(key)
            if value:
                entries.append(f"{label}: {value}")
        return "\n".join(entries)

    @staticmethod
    def _format_details(
        name: str,
        details: dict[str, Any],
    ) -> str:
        """Show concise, actionable details for each diagnostic check."""

        lines: list[str] = []

        if name == "platform":
            for key, label in (
                ("kernel", "Kernel"),
                ("architecture", "Architecture"),
                ("desktop_environment", "Desktop"),
                ("display_server", "Display"),
                ("package_manager", "Package manager"),
            ):
                value = details.get(key)
                if value:
                    lines.append(f"{label}: {value}")

        elif name == "hid":
            lines.extend(
                (
                    f"Python HID: "
                    f"{'Available' if details.get('python_hid_available') else 'Missing'}",
                    f"HIDAPI library: "
                    f"{'Available' if details.get('hidraw_library_available') else 'Missing'}",
                    f"hidraw devices: {details.get('hidraw_device_count', 0)}",
                    f"Backend verified: "
                    f"{'Yes' if details.get('hidapi_backend_verified') else 'No'}",
                )
            )

        elif name == "usb_permissions":
            devices = details.get("devices", [])
            recognized = [
                device
                for device in devices
                if device.get("recognized_hs80")
            ]

            for device in recognized:
                device_name = device.get("device", "Unknown")
                interface = device.get("interface_number", "?")
                accessible = device.get("accessible", False)
                lines.append(
                    f"{device_name} · Interface {interface} · "
                    f"{'READ/WRITE' if accessible else 'NO ACCESS'}"
                )

        elif name == "audio":
            for key, label in (
                ("backend", "Backend"),
                ("pipewire_version", "PipeWire"),
                ("wireplumber_version", "WirePlumber"),
                ("default_sink", "Default output"),
                ("default_source", "Default input"),
            ):
                value = details.get(key)
                if value:
                    if key in {"default_sink", "default_source"}:
                        value = DiagnosticCheckCard._short_device_name(str(value))
                    lines.append(f"{label}: {value}")

        elif name == "hrir":
            lines.extend(
                (
                    f"Discovered files: {details.get('discovered_count', 0)}",
                    f"Valid files: {details.get('valid_count', 0)}",
                )
            )

        elif name == "routing":
            # Keep the card useful even if the backend's detail schema grows.
            # Count boolean link checks by their source/destination names.
            link_checks = [
                (key, value)
                for key, value in details.items()
                if isinstance(value, bool)
                and ("link" in key.lower() or "connected" in key.lower())
            ]

            groups = (
                ("EQ → Surround", ("eq", "equalizer")),
                ("Surround → HS80", ("surround", "hs80", "output")),
            )
            used_keys: set[str] = set()

            for label, tokens in groups:
                matching = [
                    (key, value)
                    for key, value in link_checks
                    if any(token in key.lower() for token in tokens)
                    and key not in used_keys
                ]
                if matching:
                    used_keys.update(key for key, _ in matching)
                    passed = sum(1 for _, value in matching if value)
                    lines.append(f"{label}: {passed}/{len(matching)} links")

            target = details.get("hs80_target") or details.get("target_sink")
            if target:
                short_target = DiagnosticCheckCard._short_device_name(str(target))
                lines.append(f"HS80 target: {short_target}")

            failed_links = [key for key, value in link_checks if not value]
            if failed_links:
                lines.append("Failed connections:")
                lines.extend(f"  • {key}" for key in failed_links)

            parallel_ports = details.get("parallel_output_ports", [])
            if parallel_ports:
                lines.append("Additional output connections:")
                lines.extend(f"  • {port}" for port in parallel_ports)

            if not lines:
                lines.append("No detailed routing information available.")

        elif name == "active_hrir":
            filename = details.get("filename")
            if filename:
                lines.append(f"HRIR file: {filename}")

            channels = details.get("channels")
            if channels is not None:
                lines.append(f"Channels: {channels}")

            sample_rate = details.get("sample_rate")
            if sample_rate is not None:
                lines.append(f"Sample rate: {sample_rate:,} Hz")

            convolver_count = details.get("convolver_count")
            if convolver_count is None:
                convolver_count = details.get("convolver_nodes")
            if convolver_count is not None:
                lines.append(f"Convolver nodes: {convolver_count}")

            path = details.get("path") or details.get("config_path")
            if path:
                lines.append(f"Path: {path}")

        return "\n".join(lines)


class DiagnosticsPage(QWidget):
    """System diagnostics dashboard."""

    def __init__(self, parent=None):
        super().__init__(parent)

        self._worker: DiagnosticsWorker | None = None
        self._last_report = None

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(30, 28, 30, 24)
        root.setSpacing(16)

        title = QLabel("SYSTEM DIAGNOSTICS")
        title.setObjectName("pageTitle")
        root.addWidget(title)

        subtitle = QLabel(
            "HARDWARE // AUDIO // USB // PLATFORM // HRIR // ROUTING"
        )
        subtitle.setObjectName("eyebrow")
        root.addWidget(subtitle)

        root.addSpacing(4)

        # ----------------------------------------------------
        # Summary card
        # ----------------------------------------------------

        summary_card = QFrame()
        summary_card.setObjectName("card")

        summary_layout = QVBoxLayout(summary_card)
        summary_layout.setContentsMargins(22, 18, 22, 18)
        summary_layout.setSpacing(12)

        summary_header = QHBoxLayout()

        self.overall_status = QLabel("NOT RUN YET")
        self.overall_status.setStyleSheet(
            f"color: {TEXT_SECONDARY};"
            "font-size: 16px;"
            "font-weight: 900;"
            "letter-spacing: 1px;"
        )

        self.run_button = QPushButton("RUN DIAGNOSTICS")
        self.run_button.setCursor(Qt.PointingHandCursor)
        self.run_button.setMinimumHeight(38)
        self.run_button.clicked.connect(self.run_diagnostics)

        summary_header.addWidget(self.overall_status)
        summary_header.addStretch()
        summary_header.addWidget(self.run_button)

        summary_layout.addLayout(summary_header)

        self.summary_label = QLabel(
            "No diagnostic report available."
        )
        self.summary_label.setStyleSheet(
            f"color: {TEXT_SECONDARY};"
            "font-size: 11px;"
            "font-weight: 600;"
        )
        summary_layout.addWidget(self.summary_label)

        self.timestamp_label = QLabel("")
        self.timestamp_label.setStyleSheet(
            f"color: {TEXT_SECONDARY};"
            "font-size: 10px;"
        )
        summary_layout.addWidget(self.timestamp_label)

        root.addWidget(summary_card)

        # ----------------------------------------------------
        # Individual checks
        # ----------------------------------------------------

        checks_header = QLabel("DIAGNOSTIC CHECKS")
        checks_header.setStyleSheet(
            f"color: {CYAN};"
            "font-size: 11px;"
            "font-weight: 900;"
            "letter-spacing: 1px;"
        )
        root.addWidget(checks_header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff
        )

        self.checks_container = QWidget()
        self.checks_layout = QGridLayout(
            self.checks_container
        )
        self.checks_layout.setContentsMargins(0, 0, 8, 8)
        self.checks_layout.setSpacing(12)
        self.checks_layout.setAlignment(Qt.AlignTop)

        scroll.setWidget(self.checks_container)
        root.addWidget(scroll, 1)

        self._show_empty_state()

    def _show_empty_state(self) -> None:
        self._clear_checks()

        empty = QLabel(
            "SYSTEM CHECKS HAVE NOT BEEN EXECUTED.\n\n"
            "Start a diagnostic scan to inspect the current "
            "CyberDaemon environment."
        )
        empty.setAlignment(Qt.AlignCenter)
        empty.setWordWrap(True)
        empty.setStyleSheet(
            f"color: {TEXT_SECONDARY};"
            "font-size: 12px;"
            "font-weight: 600;"
            "padding: 35px;"
        )

        self.checks_layout.addWidget(empty, 0, 0)

    def _clear_checks(self) -> None:
        while self.checks_layout.count():
            item = self.checks_layout.takeAt(0)
            widget = item.widget()

            if widget is not None:
                widget.deleteLater()

    def run_diagnostics(self) -> None:
        if self._worker is not None:
            if self._worker.isRunning():
                return

        self.run_button.setEnabled(False)
        self.run_button.setText("SCANNING...")

        self.overall_status.setText("CHECKING SYSTEM")
        self.overall_status.setStyleSheet(
            f"color: {CYAN};"
            "font-size: 16px;"
            "font-weight: 900;"
            "letter-spacing: 1px;"
        )

        self.summary_label.setText(
            "Running platform, HID, USB, audio, HRIR and routing checks..."
        )
        self.timestamp_label.setText("")

        self._clear_checks()

        scanning = QLabel("DIAGNOSTIC SCAN IN PROGRESS...")
        scanning.setAlignment(Qt.AlignCenter)
        scanning.setStyleSheet(
            f"color: {CYAN};"
            "font-size: 12px;"
            "font-weight: 800;"
            "padding: 35px;"
        )
        self.checks_layout.addWidget(scanning, 0, 0)

        worker = DiagnosticsWorker(self)
        self._worker = worker

        worker.report_ready.connect(self._display_report)
        worker.failed.connect(self._display_error)
        worker.finished.connect(self._worker_finished)

        worker.start()

    def _worker_finished(self) -> None:
        worker = self._worker
        self._worker = None

        self.run_button.setEnabled(True)
        self.run_button.setText("RUN DIAGNOSTICS")

        if worker is not None:
            worker.deleteLater()

    def _display_report(self, report) -> None:
        self._last_report = report

        status = str(report.status).lower()

        status_colors = {
            "ok": GREEN,
            "warning": "#FFB347",
            "error": MAGENTA,
            "unknown": TEXT_SECONDARY,
        }

        status_color = status_colors.get(
            status,
            TEXT_SECONDARY,
        )

        self.overall_status.setText(status.upper())
        self.overall_status.setStyleSheet(
            f"color: {status_color};"
            "font-size: 16px;"
            "font-weight: 900;"
            "letter-spacing: 1px;"
        )

        counts = (
            f"OK: {report.ok_count}   "
            f"WARNINGS: {report.warning_count}   "
            f"ERRORS: {report.error_count}   "
            f"UNKNOWN: {report.unknown_count}"
        )

        self.summary_label.setText(
            f"{len(report.checks)} checks completed  //  {counts}"
        )

        self.timestamp_label.setText(
            f"LAST SCAN // {report.timestamp}"
        )

        self._clear_checks()

        for index, check in enumerate(report.checks):
            card = DiagnosticCheckCard(
                name=check.name,
                status=check.status,
                summary=check.summary,
                details=check.details,
                parent=self.checks_container,
            )

            row = index // 2
            column = index % 2

            self.checks_layout.addWidget(
                card,
                row,
                column,
            )

        self.checks_layout.setColumnStretch(0, 1)
        self.checks_layout.setColumnStretch(1, 1)

    def _display_error(self, message: str) -> None:
        self.overall_status.setText("DIAGNOSTICS FAILED")
        self.overall_status.setStyleSheet(
            f"color: {MAGENTA};"
            "font-size: 16px;"
            "font-weight: 900;"
        )

        self.summary_label.setText(message)
        self.timestamp_label.setText(
            "The diagnostic worker could not complete the scan."
        )

        self._clear_checks()

        error = QLabel(message)
        error.setWordWrap(True)
        error.setStyleSheet(
            f"color: {MAGENTA};"
            "font-size: 12px;"
            "padding: 20px;"
        )

        self.checks_layout.addWidget(error, 0, 0)