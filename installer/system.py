from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
import platform
import shlex
import shutil


OS_RELEASE = Path("/etc/os-release")

ARCH_IDS = {"arch", "cachyos", "manjaro", "endeavouros", "garuda"}
DEBIAN_IDS = {"debian", "ubuntu", "linuxmint", "pop", "neon", "elementary", "zorin"}
FEDORA_IDS = {"fedora", "nobara", "rhel", "centos", "rocky", "almalinux", "ol"}
SUPPORTED_ARCHITECTURES = {"x86_64", "aarch64"}


@dataclass(frozen=True)
class SystemInfo:
    os_id: str
    os_like: tuple[str, ...]
    pretty_name: str
    version_id: str
    architecture: str
    family: str
    package_manager: str | None
    recognized: bool
    supported_architecture: bool
    backend_available: bool
    reason: str

    @property
    def is_supported(self) -> bool:
        return self.recognized and self.supported_architecture

    def to_dict(self) -> dict:
        return asdict(self)


def read_os_release(path: Path = OS_RELEASE) -> dict[str, str]:
    result: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return result

    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        try:
            parsed = shlex.split(value, comments=False, posix=True)
            result[key.strip()] = parsed[0] if parsed else ""
        except ValueError:
            result[key.strip()] = value.strip().strip(chr(34))
    return result


def detect_family(os_id: str, os_like: tuple[str, ...]) -> str:
    identifiers = {os_id.lower(), *(item.lower() for item in os_like)}
    if identifiers.intersection(ARCH_IDS) or "arch" in identifiers:
        return "arch"
    if identifiers.intersection(DEBIAN_IDS) or "debian" in identifiers:
        return "debian"
    if identifiers.intersection(FEDORA_IDS) or "rhel" in identifiers:
        return "fedora"
    return "unknown"


def detect_system() -> SystemInfo:
    release = read_os_release()
    os_id = release.get("ID", "unknown").lower()
    os_like = tuple(release.get("ID_LIKE", "").lower().split())
    pretty_name = release.get("PRETTY_NAME", os_id)
    version_id = release.get("VERSION_ID", "")
    architecture = platform.machine().lower()
    family = detect_family(os_id, os_like)

    managers = {
        "arch": ("pacman",),
        "debian": ("apt",),
        "fedora": ("dnf5", "dnf"),
    }
    package_manager = next(
        (candidate for candidate in managers.get(family, ()) if shutil.which(candidate)),
        None,
    )

    recognized = family != "unknown"
    supported_architecture = architecture in SUPPORTED_ARCHITECTURES
    backend_available = family in {"arch", "debian", "fedora"} and package_manager is not None

    if not recognized:
        reason = "Linux-Distribution wird nicht erkannt."
    elif not supported_architecture:
        reason = f"Nicht unterstützte Architektur: {architecture}"
    elif package_manager is None:
        reason = f"Paketmanager für {family} wurde nicht gefunden."
    elif backend_available:
        reason = f"{family.upper()}-Backend ist verfügbar."
    else:
        reason = f"{family}-Distribution erkannt. Backend ist noch nicht verfügbar."

    return SystemInfo(
        os_id=os_id,
        os_like=os_like,
        pretty_name=pretty_name,
        version_id=version_id,
        architecture=architecture,
        family=family,
        package_manager=package_manager,
        recognized=recognized,
        supported_architecture=supported_architecture,
        backend_available=backend_available,
        reason=reason,
    )


if __name__ == "__main__":
    system = detect_system()
    print("CYBERDAEMON SYSTEM DETECTION")
    print("===========================")
    print(f"Distribution:       {system.pretty_name}")
    print(f"OS ID:              {system.os_id}")
    print(f"OS LIKE:            {", ".join(system.os_like) or "-"}")
    print(f"Version:            {system.version_id or "-"}")
    print(f"Architecture:       {system.architecture}")
    print(f"Family:             {system.family}")
    print(f"Package manager:    {system.package_manager or "-"}")
    print(f"Recognized:         {system.recognized}")
    print(f"Architecture valid: {system.supported_architecture}")
    print(f"Backend available:  {system.backend_available}")
    print(f"Status:             {system.reason}")
