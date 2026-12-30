
from __future__ import annotations

import os
import platform as system_platform
import shlex
import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PlatformInfo:
    """Detected Linux distribution and system environment."""

    system: str
    distribution: str
    distribution_id: str
    distribution_like: tuple[str, ...]
    version_id: str
    version_name: str
    pretty_name: str
    family: str
    package_manager: str | None
    package_manager_path: str | None
    kernel: str
    architecture: str
    desktop_environment: str
    display_server: str

    @property
    def is_arch(self) -> bool:
        return self.family == "arch"

    @property
    def is_fedora(self) -> bool:
        return self.family == "fedora"

    @property
    def is_debian(self) -> bool:
        return self.family == "debian"

    @property
    def is_supported(self) -> bool:
        return self.family != "unknown"

    @property
    def has_package_manager(self) -> bool:
        return self.package_manager_path is not None

    def to_dict(self) -> dict:
        return {
            "system": self.system,
            "distribution": self.distribution,
            "distribution_id": self.distribution_id,
            "distribution_like": list(self.distribution_like),
            "version_id": self.version_id,
            "version_name": self.version_name,
            "pretty_name": self.pretty_name,
            "family": self.family,
            "package_manager": self.package_manager,
            "package_manager_path": self.package_manager_path,
            "kernel": self.kernel,
            "architecture": self.architecture,
            "desktop_environment": self.desktop_environment,
            "display_server": self.display_server,
            "is_supported": self.is_supported,
            "has_package_manager": self.has_package_manager,
        }


def _parse_os_release_line(line: str) -> tuple[str, str] | None:
    """Parse one os-release assignment safely."""

    line = line.strip()

    if not line or line.startswith("#") or "=" not in line:
        return None

    key, raw_value = line.split("=", 1)
    key = key.strip()

    if not key:
        return None

    try:
        parts = shlex.split(
            raw_value,
            comments=False,
            posix=True,
        )
    except ValueError:
        return key, raw_value.strip().strip("\"'")

    if len(parts) == 1:
        value = parts[0]
    elif not parts:
        value = ""
    else:
        value = raw_value.strip().strip("\"'")

    return key, value


def _read_os_release() -> dict[str, str]:
    """Read os-release without executing shell commands."""

    paths = (
        Path("/etc/os-release"),
        Path("/usr/lib/os-release"),
    )

    for path in paths:
        try:
            if not path.is_file():
                continue

            values: dict[str, str] = {}

            for line in path.read_text(
                encoding="utf-8",
                errors="replace",
            ).splitlines():

                parsed = _parse_os_release_line(line)

                if parsed is None:
                    continue

                key, value = parsed
                values[key] = value

            if values:
                return values

        except OSError:
            continue

    return {}


def _detect_family(
    distribution_id: str,
    distribution_like: tuple[str, ...],
) -> str:
    """Map distribution identifiers to supported package families."""

    distribution_id = distribution_id.lower().strip()

    arch_ids = {
        "arch",
        "cachyos",
        "manjaro",
        "endeavouros",
        "garuda",
    }

    fedora_ids = {
        "fedora",
        "nobara",
        "rhel",
        "centos",
        "rocky",
        "almalinux",
    }

    debian_ids = {
        "debian",
        "ubuntu",
        "linuxmint",
        "pop",
        "raspbian",
        "kali",
    }

    # The concrete distribution ID has priority.
    if distribution_id in arch_ids:
        return "arch"

    if distribution_id in fedora_ids:
        return "fedora"

    if distribution_id in debian_ids:
        return "debian"

    # Fall back to ID_LIKE for derivatives.
    identifiers = {
        item.lower().strip()
        for item in distribution_like
        if item.strip()
    }

    if identifiers.intersection(arch_ids):
        return "arch"

    if identifiers.intersection(fedora_ids):
        return "fedora"

    if identifiers.intersection(debian_ids):
        return "debian"

    return "unknown"


def _detect_package_manager(
    family: str,
) -> tuple[str | None, str | None]:
    """Find the preferred package manager for the detected family."""

    candidates = {
        "arch": ("pacman",),
        "fedora": ("dnf5", "dnf", "yum"),
        "debian": ("apt-get", "apt"),
    }

    for executable in candidates.get(family, ()):
        path = shutil.which(executable)

        if path:
            return executable, path

    return None, None


def _detect_display_server() -> str:
    """Detect the current graphical display server."""

    session_type = os.environ.get(
        "XDG_SESSION_TYPE",
        "",
    ).lower().strip()

    if session_type in {"wayland", "x11"}:
        return session_type

    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"

    if os.environ.get("DISPLAY"):
        return "x11"

    return "unknown"


def _detect_desktop_environment() -> str:
    """Detect the current desktop environment."""

    desktop = (
        os.environ.get("XDG_CURRENT_DESKTOP")
        or os.environ.get("DESKTOP_SESSION")
        or "unknown"
    )

    return desktop.strip() or "unknown"


def detect_platform() -> PlatformInfo:
    """Detect the current Linux distribution and environment."""

    release = _read_os_release()

    distribution_id = release.get(
        "ID",
        "unknown",
    ).lower().strip()

    distribution_like = tuple(
        item.lower()
        for item in release.get("ID_LIKE", "").split()
    )

    family = _detect_family(
        distribution_id,
        distribution_like,
    )

    package_manager, package_manager_path = (
        _detect_package_manager(family)
    )

    system = system_platform.system()

    distribution = release.get(
        "NAME",
        system,
    )

    return PlatformInfo(
        system=system,
        distribution=distribution,
        distribution_id=distribution_id,
        distribution_like=distribution_like,
        version_id=release.get("VERSION_ID", ""),
        version_name=release.get("VERSION", ""),
        pretty_name=release.get(
            "PRETTY_NAME",
            distribution,
        ),
        family=family,
        package_manager=package_manager,
        package_manager_path=package_manager_path,
        kernel=system_platform.release(),
        architecture=system_platform.machine(),
        desktop_environment=_detect_desktop_environment(),
        display_server=_detect_display_server(),
    )
