
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from hardware.platform import detect_platform
from hardware.hid_backend import detect_hid_backend
from hardware.usb_permissions import inspect_usb_permissions
from hardware.audio_backend import detect_audio_backend
from hardware.hrir_manager import (
    discover_hrir_files,
    inspect_hrir_file,
)


@dataclass(frozen=True)
class DiagnosticCheck:
    name: str
    status: str
    summary: str
    details: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DiagnosticReport:
    timestamp: str
    checks: list[DiagnosticCheck]

    @property
    def status(self) -> str:
        statuses = {check.status for check in self.checks}

        if "error" in statuses:
            return "error"
        if "warning" in statuses:
            return "warning"
        if "unknown" in statuses:
            return "unknown"

        return "ok"

    @property
    def ok_count(self) -> int:
        return sum(check.status == "ok" for check in self.checks)

    @property
    def warning_count(self) -> int:
        return sum(check.status == "warning" for check in self.checks)

    @property
    def error_count(self) -> int:
        return sum(check.status == "error" for check in self.checks)

    @property
    def unknown_count(self) -> int:
        return sum(check.status == "unknown" for check in self.checks)

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "status": self.status,
            "summary": {
                "total": len(self.checks),
                "ok": self.ok_count,
                "warning": self.warning_count,
                "error": self.error_count,
                "unknown": self.unknown_count,
            },
            "checks": [check.to_dict() for check in self.checks],
        }


def _run_check(
    name: str,
    function: Callable[[], DiagnosticCheck],
) -> DiagnosticCheck:
    try:
        result = function()

        if not isinstance(result, DiagnosticCheck):
            raise TypeError(
                f"Diagnostic function returned "
                f"{type(result).__name__}, expected DiagnosticCheck."
            )

        return result

    except Exception as exc:
        return DiagnosticCheck(
            name=name,
            status="error",
            summary="Diagnostic check failed.",
            error=f"{type(exc).__name__}: {exc}",
        )


def _check_platform() -> DiagnosticCheck:
    info = detect_platform()

    if not info.is_supported:
        status = "warning"
        summary = f"Distribution not explicitly recognized: {info.distribution}"
    else:
        status = "ok"
        summary = f"{info.distribution} ({info.family}) detected."

    if not info.has_package_manager:
        status = "warning"
        summary += " No supported package manager detected."

    return DiagnosticCheck(
        name="platform",
        status=status,
        summary=summary,
        details=info.to_dict(),
    )


def _check_hid() -> DiagnosticCheck:
    info = detect_hid_backend()

    if not info.python_hid_available:
        status = "error"
        summary = "Python HID module is not available."

    elif info.active_backend == "libusb":
        if not info.enumerated_hs80_paths:
            status = "warning"
            summary = "libusb detected, but no HS80 HID interfaces were enumerated."
        elif not info.hidapi_backend_verified:
            status = "warning"
            summary = "HS80 libusb paths found, but native libusb runtime is unverified."
        else:
            status = "ok"
            summary = (
                f"HIDAPI libusb backend active; "
                f"{len(info.enumerated_hs80_paths)} HS80 interface(s) enumerated."
            )

    elif info.active_backend == "hidraw":
        if not info.hidraw_library_available:
            status = "warning"
            summary = "HIDRAW backend active, but its library was not detected."
        elif not info.enumerated_hs80_paths:
            status = "warning"
            summary = "HIDRAW active, but no HS80 HID interfaces were enumerated."
        else:
            status = "ok"
            summary = (
                f"HIDAPI hidraw backend active; "
                f"{len(info.enumerated_hs80_paths)} HS80 interface(s) enumerated."
            )

    else:
        status = "warning"
        summary = f"HID backend could not be identified reliably: {info.active_backend}."

    if info.ld_preload_active:
        if status == "ok":
            status = "warning"
        summary += " LD_PRELOAD is active."

    return DiagnosticCheck(
        name="hid",
        status=status,
        summary=summary,
        details=info.to_dict(),
    )


def _check_usb_permissions() -> DiagnosticCheck:
    report = inspect_usb_permissions()
    devices = report.hs80_devices

    if not devices:
        status = "unknown"
        summary = "No HS80 receiver currently detected."
    elif report.hs80_all_accessible:
        status = "ok"
        summary = (
            f"All {len(devices)} recognized HS80 "
            "interface(s) have read/write access."
        )
    elif report.hs80_any_accessible:
        status = "warning"
        summary = (
            "Some HS80 interfaces have read/write access, "
            "but not all."
        )
    else:
        status = "error"
        summary = (
            "HS80 interfaces were detected, "
            "but read/write access is incomplete."
        )

    return DiagnosticCheck(
        name="usb_permissions",
        status=status,
        summary=summary,
        details=report.to_dict(),
    )


def _check_audio() -> DiagnosticCheck:
    info = detect_audio_backend()

    if not info.pipewire_available and not info.pulseaudio_available:
        status = "error"
        summary = "No supported audio backend was detected."
    elif info.backend == "pipewire":
        if info.pipewire_running and info.wireplumber_running:
            status = "ok"
            summary = "PipeWire and WirePlumber are running."
        elif info.pipewire_running:
            status = "warning"
            summary = "PipeWire is running, but WirePlumber is not confirmed."
        else:
            status = "error"
            summary = "PipeWire is installed but not running."
    elif info.backend == "pulseaudio":
        if info.pulseaudio_running:
            status = "warning"
            summary = "Native PulseAudio backend detected."
        else:
            status = "error"
            summary = "PulseAudio is installed but not running."
    else:
        status = "warning"
        summary = "Audio backend could not be identified."

    if info.warnings and status == "ok":
        status = "warning"
        summary += " Backend reported additional warnings."

    return DiagnosticCheck(
        name="audio",
        status=status,
        summary=summary,
        details=info.to_dict(),
    )


def _check_hrir() -> DiagnosticCheck:
    report = discover_hrir_files()
    valid_files = report.valid_files
    fourteen_channel_files = report.fourteen_channel_files

    if not valid_files:
        status = "error"
        summary = "No valid HRIR WAV file was found."
    elif not fourteen_channel_files:
        status = "warning"
        summary = (
            f"{len(valid_files)} valid HRIR file(s) found, "
            "but none has 14 channels."
        )
    else:
        status = "ok"
        summary = (
            f"{len(valid_files)} valid HRIR file(s) found; "
            f"{len(fourteen_channel_files)} has 14 channels."
        )

    return DiagnosticCheck(
        name="hrir",
        status=status,
        summary=summary,
        details=report.to_dict(),
    )


def _read_pipewire_links() -> str | None:
    try:
        result = subprocess.run(
            ["pw-link", "-l"],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    if result.returncode != 0:
        return None

    return result.stdout


def _link_exists(
    link_text: str,
    source_port: str,
    target_port: str,
) -> bool:
    lines = link_text.splitlines()

    for index, line in enumerate(lines):
        if line.strip() != target_port:
            continue

        for linked_line in lines[index + 1:]:
            stripped = linked_line.strip()

            if not stripped.startswith("|<-"):
                break

            if stripped == f"|<- {source_port}":
                return True

    return False


def _check_routing() -> DiagnosticCheck:
    link_text = _read_pipewire_links()

    if link_text is None:
        return DiagnosticCheck(
            name="routing",
            status="unknown",
            summary="PipeWire connections could not be inspected.",
        )

    channels = (
        "FL", "FR", "FC", "LFE",
        "RL", "RR", "SL", "SR",
    )

    eq_links = [
        (
            f"cyberdaemon-eq-output:output_{channel}",
            f"cyberdaemon-surround:playback_{channel}",
        )
        for channel in channels
    ]

    surround_links = [
        (
            f"cyberdaemon-surround-output:output_{channel}",
            channel,
        )
        for channel in ("FL", "FR")
    ]

    corsair_targets = sorted({
        line.strip()
        for line in link_text.splitlines()
        if line.strip().startswith("alsa_output.")
        and "CORSAIR_HS80_MAX" in line.upper()
        and ":playback_FL" in line
    })

    if len(corsair_targets) != 1:
        return DiagnosticCheck(
            name="routing",
            status="warning",
            summary="HS80 playback target could not be identified uniquely.",
            details={
                "corsair_targets": corsair_targets,
            },
        )

    hs80_base = corsair_targets[0].rsplit(":playback_FL", 1)[0]

    eq_results = {
        source: _link_exists(link_text, source, target)
        for source, target in eq_links
    }

    surround_results = {
        source: _link_exists(
            link_text,
            source,
            f"{hs80_base}:playback_{channel}",
        )
        for source, channel in surround_links
    }

    eq_ok = sum(eq_results.values())
    surround_ok = sum(surround_results.values())

    parallel_outputs = sorted({
        line.strip()
        for line in link_text.splitlines()
        if line.strip().startswith("cyberdaemon-")
        and ":output_" in line
        and any(
            "|-> " + line.strip() in candidate
            for candidate in link_text.splitlines()
        )
    })

    total_ok = eq_ok + surround_ok

    details = {
        "eq_links": eq_results,
        "eq_connected": eq_ok,
        "eq_required": len(eq_results),
        "surround_links": surround_results,
        "surround_connected": surround_ok,
        "surround_required": len(surround_results),
        "hs80_target": hs80_base,
        "parallel_output_ports": parallel_outputs,
    }

    if total_ok == 10:
        status = "ok"
        summary = (
            "EQ → Surround: 8/8 channels; "
            "Surround → HS80: 2/2 channels connected."
        )
    elif total_ok > 0:
        status = "warning"
        summary = (
            f"Audio routing incomplete: EQ {eq_ok}/8; "
            f"Surround {surround_ok}/2 connections."
        )
    else:
        status = "warning"
        summary = "CyberDaemon audio routing is currently inactive."

    return DiagnosticCheck(
        name="routing",
        status=status,
        summary=summary,
        details=details,
    )


def _active_pipewire_configs() -> list[Path]:
    proc_root = Path("/proc")
    configs: list[Path] = []

    if not proc_root.is_dir():
        return configs

    for process in proc_root.iterdir():
        if not process.name.isdigit():
            continue

        cmdline = process / "cmdline"

        try:
            arguments = cmdline.read_bytes().split(b"\0")
        except OSError:
            continue

        if not arguments:
            continue

        executable = Path(
            arguments[0].decode(errors="replace")
        ).name

        if executable != "pipewire":
            continue

        for index, argument in enumerate(arguments[:-1]):
            if argument != b"-c":
                continue

            config_text = arguments[index + 1].decode(
                errors="replace"
            )
            config_path = Path(config_text)

            if config_path.is_file():
                configs.append(config_path)

    return configs


def _check_active_hrir() -> DiagnosticCheck:
    configs = _active_pipewire_configs()

    surround_configs = []

    for config_path in configs:
        try:
            content = config_path.read_text(
                encoding="utf-8",
                errors="replace",
            )
        except OSError:
            continue

        if "cyberdaemon-surround-output" not in content:
            continue

        if "CyberDaemon // HS80 MAX Surround 7.1" not in content:
            continue

        surround_configs.append((config_path, content))

    if not surround_configs:
        return DiagnosticCheck(
            name="active_hrir",
            status="warning",
            summary="No active CyberDaemon Surround configuration found.",
        )

    if len(surround_configs) > 1:
        return DiagnosticCheck(
            name="active_hrir",
            status="warning",
            summary="Multiple active Surround configurations detected.",
            details={
                "configurations": [
                    str(path)
                    for path, _ in surround_configs
                ],
            },
        )

    config_path, content = surround_configs[0]

    filenames = re.findall(
        r'filename\s*=\s*"([^"]+)"',
        content,
    )

    unique_files = sorted(set(filenames))

    if not unique_files:
        return DiagnosticCheck(
            name="active_hrir",
            status="error",
            summary="No HRIR filename found in active Surround configuration.",
            details={
                "config_path": str(config_path),
            },
        )

    if len(unique_files) != 1:
        return DiagnosticCheck(
            name="active_hrir",
            status="error",
            summary="Multiple different HRIR files are configured.",
            details={
                "config_path": str(config_path),
                "files": unique_files,
            },
        )

    hrir_path = Path(unique_files[0]).expanduser()

    try:
        info = inspect_hrir_file(hrir_path)
    except Exception as exc:
        return DiagnosticCheck(
            name="active_hrir",
            status="error",
            summary="Active HRIR file could not be inspected.",
            details={
                "config_path": str(config_path),
                "hrir_path": str(hrir_path),
            },
            error=f"{type(exc).__name__}: {exc}",
        )

    convolver_count = len(
        re.findall(
            r"label\s*=\s*convolver",
            content,
        )
    )

    if not info.valid_wav:
        status = "error"
        summary = "The active HRIR file is invalid."
    elif info.channels != 14:
        status = "warning"
        summary = (
            f"Active HRIR has {info.channels} channels; "
            "14 channels are expected."
        )
    elif convolver_count < 14:
        status = "warning"
        summary = (
            f"Active HRIR is valid, but only "
            f"{convolver_count} convolver nodes were found."
        )
    else:
        status = "ok"
        summary = (
            f"Active HRIR: {hrir_path.name}; "
            f"{info.channels} channels; "
            f"{convolver_count} convolver nodes."
        )

    return DiagnosticCheck(
        name="active_hrir",
        status=status,
        summary=summary,
        details={
            "config_path": str(config_path),
            "hrir_path": str(hrir_path),
            "hrir_filename": hrir_path.name,
            "valid_wav": info.valid_wav,
            "channels": info.channels,
            "sample_rate": info.sample_rate,
            "convolver_count": convolver_count,
        },
    )


def run_system_diagnostics() -> DiagnosticReport:
    checks = [
        _run_check("platform", _check_platform),
        _run_check("hid", _check_hid),
        _run_check("usb_permissions", _check_usb_permissions),
        _run_check("audio", _check_audio),
        _run_check("hrir", _check_hrir),
        _run_check("routing", _check_routing),
        _run_check("active_hrir", _check_active_hrir),
    ]

    return DiagnosticReport(
        timestamp=datetime.now(timezone.utc).isoformat(),
        checks=checks,
    )


def print_diagnostic_report(report: DiagnosticReport) -> None:
    print()
    print("=" * 64)
    print("CYBERDAEMON SYSTEM DIAGNOSTICS")
    print("=" * 64)

    for check in report.checks:
        print(
            f"[{check.status.upper():7}] "
            f"{check.name}: {check.summary}"
        )

        if check.error:
            print(f"          Error: {check.error}")

    print("-" * 64)
    print(
        f"Result: {report.status.upper()} | "
        f"OK: {report.ok_count} | "
        f"Warnings: {report.warning_count} | "
        f"Errors: {report.error_count} | "
        f"Unknown: {report.unknown_count}"
    )
    print("=" * 64)
