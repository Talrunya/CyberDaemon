
from __future__ import annotations

import os
import re
import shutil
import socket
import stat
import subprocess
from dataclasses import asdict, dataclass, field
from typing import Any


VERSION_PATTERN = re.compile(
    r"(?<![\w.])(\d+\.\d+(?:\.\d+)*(?:[-+~][\w.-]+)?)"
)


@dataclass
class AudioBackendInfo:
    system: str
    pipewire_available: bool
    pipewire_version: str | None
    wireplumber_available: bool
    wireplumber_version: str | None
    pulseaudio_available: bool
    pulseaudio_version: str | None
    pactl_available: bool
    wpctl_available: bool
    pw_dump_available: bool
    pw_cli_available: bool
    default_sink: str | None
    default_source: str | None
    sinks: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    pipewire_running: bool = False
    warnings: list[str] = field(default_factory=list)
    wireplumber_running: bool = False
    pulseaudio_running: bool = False
    pulse_server_name: str | None = None

    @property
    def backend(self) -> str:
        server_name = (self.pulse_server_name or "").lower()

        if "on pipewire" in server_name:
            return "pipewire"

        if "pulseaudio" in server_name:
            return "pulseaudio"

        if self.pipewire_running:
            return "pipewire"

        if self.pulseaudio_running:
            return "pulseaudio"

        return "unknown"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _command_path(command: str) -> str | None:
    return shutil.which(command)


def _run_command(
    command: list[str],
    timeout: float = 3.0,
) -> tuple[int, str, str]:
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env=os.environ.copy(),
        )

        return (
            result.returncode,
            result.stdout.strip(),
            result.stderr.strip(),
        )

    except FileNotFoundError:
        return 127, "", f"Command not found: {command[0]}"

    except subprocess.TimeoutExpired:
        return 124, "", f"Command timed out: {command[0]}"

    except OSError as exc:
        return 1, "", str(exc)


def _extract_version(output: str) -> str | None:
    if not output:
        return None

    match = VERSION_PATTERN.search(output)

    if match is None:
        return None

    return match.group(1)


def _get_version(commands: tuple[str, ...]) -> str | None:
    """
    Return a real version number from the first working version command.

    Some PipeWire binaries print their executable path instead of a
    version number. Such output is deliberately rejected.
    """
    for command in commands:
        executable = _command_path(command)

        if executable is None:
            continue

        returncode, stdout, stderr = _run_command(
            [executable, "--version"]
        )

        if returncode != 0:
            continue

        version = _extract_version(stdout or stderr)

        if version is not None:
            return version

    return None


def _service_active(service: str) -> bool:
    systemctl = _command_path("systemctl")

    if systemctl is None:
        return False

    returncode, stdout, _ = _run_command(
        [
            systemctl,
            "--user",
            "is-active",
            service,
        ]
    )

    return returncode == 0 and stdout.strip() == "active"


def _socket_accepting(path: str) -> bool:
    """
    Check whether a Unix socket accepts connections.

    Merely finding a socket file is not sufficient because stale
    socket files can remain after a service has stopped.
    """
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    client.settimeout(0.25)

    try:
        client.connect(path)
        return True

    except OSError:
        return False

    finally:
        client.close()


def _pipewire_running() -> bool:
    """
    Detect an active PipeWire server in the current user session.
    """
    pw_cli = _command_path("pw-cli")

    if pw_cli is not None:
        returncode, _, _ = _run_command(
            [pw_cli, "info", "0"]
        )

        if returncode == 0:
            return True

    if _service_active("pipewire.service"):
        return True

    runtime_dir = os.environ.get("XDG_RUNTIME_DIR")

    if runtime_dir:
        socket_path = os.path.join(runtime_dir, "pipewire-0")

        try:
            if stat.S_ISSOCK(os.stat(socket_path).st_mode):
                return _socket_accepting(socket_path)

        except OSError:
            pass

    return False


def _wireplumber_running() -> bool:
    """
    Detect the WirePlumber user service.

    wpctl is not used as sole proof because it can communicate with
    PipeWire even when another session manager is installed.
    """
    return _service_active("wireplumber.service")


def _parse_pulse_server_name(output: str) -> str | None:
    # pactl localizes its output labels according to the user locale.
    # Accept both English and German labels.
    server_name_keys = {
        "server name",
        "name des servers",
    }

    for line in output.splitlines():
        key, separator, value = line.partition(":")

        if separator and key.strip().casefold() in server_name_keys:
            return value.strip() or None

    return None


def _get_pulse_server_info(
    pactl_path: str | None,
) -> tuple[str | None, str | None]:
    if pactl_path is None:
        return None, None

    returncode, stdout, _ = _run_command(
        [pactl_path, "info"]
    )

    if returncode != 0:
        return None, None

    return _parse_pulse_server_name(stdout), stdout


def _pulseaudio_running(
    pactl_server_name: str | None,
) -> bool:
    """
    Detect a native PulseAudio server.

    A PulseAudio-compatible server provided by PipeWire is not
    classified as a native PulseAudio daemon.
    """
    server_name = (pactl_server_name or "").lower()

    if "on pipewire" in server_name:
        return False

    if "pulseaudio" in server_name:
        return True

    pulseaudio = _command_path("pulseaudio")

    if pulseaudio is not None:
        returncode, _, _ = _run_command(
            [pulseaudio, "--check"]
        )

        if returncode == 0:
            return True

    return (
        _service_active("pulseaudio.service")
        or _service_active("pulseaudio.socket")
    )


def _get_default_device(
    pactl_path: str | None,
    device_type: str,
) -> str | None:
    if pactl_path is None:
        return None

    returncode, stdout, _ = _run_command(
        [pactl_path, "get-default-" + device_type]
    )

    if returncode != 0 or not stdout:
        return None

    return stdout.strip()


def _get_device_names(
    pactl_path: str | None,
    device_type: str,
) -> list[str]:
    if pactl_path is None:
        return []

    returncode, stdout, _ = _run_command(
        [pactl_path, "list", "short", device_type]
    )

    if returncode != 0 or not stdout:
        return []

    devices: list[str] = []

    for line in stdout.splitlines():
        columns = line.split("\t")

        if len(columns) >= 2:
            name = columns[1].strip()

            if name:
                devices.append(name)

    return devices


def detect_audio_backend() -> AudioBackendInfo:
    pipewire_path = _command_path("pipewire")
    pw_cli_path = _command_path("pw-cli")
    pw_dump_path = _command_path("pw-dump")

    wireplumber_path = _command_path("wireplumber")
    pulseaudio_path = _command_path("pulseaudio")
    pactl_path = _command_path("pactl")
    wpctl_path = _command_path("wpctl")

    pipewire_available = any(
        path is not None
        for path in (
            pipewire_path,
            pw_cli_path,
            pw_dump_path,
        )
    )

    wireplumber_available = wireplumber_path is not None
    pulseaudio_available = pulseaudio_path is not None

    pipewire_version = _get_version(
        ("pw-cli", "pipewire")
    )

    wireplumber_version = _get_version(
        ("wireplumber",)
    )

    pulseaudio_version = _get_version(
        ("pulseaudio",)
    )

    pipewire_running = _pipewire_running()
    wireplumber_running = _wireplumber_running()

    pulse_server_name, _ = _get_pulse_server_info(
        pactl_path
    )

    pulseaudio_running = _pulseaudio_running(
        pulse_server_name
    )

    default_sink = _get_default_device(
        pactl_path,
        "sink",
    )

    default_source = _get_default_device(
        pactl_path,
        "source",
    )

    sinks = _get_device_names(
        pactl_path,
        "sinks",
    )

    sources = _get_device_names(
        pactl_path,
        "sources",
    )

    warnings: list[str] = []

    if not pipewire_available:
        warnings.append(
            "PipeWire command-line components are not installed."
        )
    elif pipewire_version is None:
        warnings.append(
            "PipeWire is installed, but no valid version number "
            "could be extracted."
        )

    if not pipewire_running:
        warnings.append(
            "PipeWire does not appear to be running in the "
            "current user session."
        )

    if wireplumber_available and wireplumber_version is None:
        warnings.append(
            "WirePlumber is installed, but its version could "
            "not be determined."
        )

    if wireplumber_available and not wireplumber_running:
        warnings.append(
            "WirePlumber is installed, but its user service "
            "does not appear to be running."
        )

    if pulseaudio_available and pulseaudio_version is None:
        warnings.append(
            "PulseAudio is installed, but its version could "
            "not be determined."
        )

    if (
        pulseaudio_available
        and not pulseaudio_running
        and not (
            pipewire_running
            and pulse_server_name
            and "on pipewire" in pulse_server_name.lower()
        )
    ):
        warnings.append(
            "PulseAudio is installed, but no native PulseAudio "
            "server appears to be running."
        )

    if pactl_path is None:
        warnings.append(
            "pactl is unavailable. PulseAudio-compatible device "
            "information cannot be queried."
        )
    elif pulse_server_name is None:
        warnings.append(
            "pactl is installed, but no active PulseAudio-compatible "
            "server could be queried."
        )

    if pactl_path is not None and not sinks:
        warnings.append(
            "No audio sinks were detected through pactl."
        )

    if pactl_path is not None and not sources:
        warnings.append(
            "No audio sources were detected through pactl."
        )

    info = AudioBackendInfo(
        system="Linux",
        pipewire_available=pipewire_available,
        pipewire_version=pipewire_version,
        wireplumber_available=wireplumber_available,
        wireplumber_version=wireplumber_version,
        pulseaudio_available=pulseaudio_available,
        pulseaudio_version=pulseaudio_version,
        pactl_available=pactl_path is not None,
        wpctl_available=wpctl_path is not None,
        pw_dump_available=pw_dump_path is not None,
        pw_cli_available=pw_cli_path is not None,
        default_sink=default_sink,
        default_source=default_source,
        sinks=sinks,
        sources=sources,
        pipewire_running=pipewire_running,
        warnings=warnings,
        wireplumber_running=wireplumber_running,
        pulseaudio_running=pulseaudio_running,
        pulse_server_name=pulse_server_name,
    )

    return info


def print_audio_backend_report(
    info: AudioBackendInfo,
) -> None:
    print("=== CyberDaemon Audio Backend ===")

    print(f"Backend:               {info.backend}")

    print("\n=== Installed Components ===")
    print(f"PipeWire installed:    {info.pipewire_available}")
    print(f"PipeWire version:      {info.pipewire_version}")
    print(f"WirePlumber installed: {info.wireplumber_available}")
    print(f"WirePlumber version:   {info.wireplumber_version}")
    print(f"PulseAudio installed:  {info.pulseaudio_available}")
    print(f"PulseAudio version:    {info.pulseaudio_version}")

    print("\n=== Runtime Status ===")
    print(f"PipeWire running:      {info.pipewire_running}")
    print(f"WirePlumber running:   {info.wireplumber_running}")
    print(f"PulseAudio running:    {info.pulseaudio_running}")
    print(f"Pulse server name:     {info.pulse_server_name}")

    print("\n=== Available Tools ===")
    print(f"pactl:                 {info.pactl_available}")
    print(f"wpctl:                 {info.wpctl_available}")
    print(f"pw-dump:               {info.pw_dump_available}")
    print(f"pw-cli:                {info.pw_cli_available}")

    print("\n=== Default Devices ===")
    print(f"Sink:                  {info.default_sink}")
    print(f"Source:                {info.default_source}")

    print("\n=== Audio Sinks ===")

    if not info.sinks:
        print("No sinks detected.")

    for sink in info.sinks:
        print(f"- {sink}")

    print("\n=== Audio Sources ===")

    if not info.sources:
        print("No sources detected.")

    for source in info.sources:
        print(f"- {source}")

    print("\n=== Warnings ===")

    if not info.warnings:
        print("None")
    else:
        for warning in info.warnings:
            print(f"- {warning}")
