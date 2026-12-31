from __future__ import annotations

import argparse
import grp
import os
import pwd
import re
import stat
import subprocess
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .hid import HS80HID, HIDInterface, open_hid_device
from .hid_backend import detect_hid_backend


VENDOR_ID = "1b1c"
PRODUCT_ID = "0a97"
RULE_PATH = Path("/etc/udev/rules.d/99-cyberdaemon-hs80.rules")
RULE_MARKER = "# Managed by CyberDaemon: HS80 MAX access rule"
HIDRAW_ROOT = Path("/sys/class/hidraw")


@dataclass
class UdevRuleMatch:
    file: str
    line_number: int
    line: str


@dataclass
class USBDevicePermission:
    device: str
    vendor_id: str | None
    product_id: str | None
    interface_number: str | None
    recognized_hs80: bool
    exists: bool
    mode: str | None
    owner: str | None
    group: str | None
    readable: bool
    writable: bool
    backend: str = "unknown"
    hid_path: str | None = None
    openable: bool | None = None
    uevent: dict[str, str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    @property
    def accessible(self) -> bool:
        if not (
            self.recognized_hs80
            and self.exists
            and self.readable
            and self.writable
        ):
            return False

        # libusb permissions are evaluated from the USB device node.
        # Do not open a second handle while CyberDaemon may own the device.
        if self.backend == "libusb":
            return True

        return self.openable is True

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["accessible"] = self.accessible
        return result


@dataclass
class USBPermissionReport:
    vendor_id: str
    product_id: str
    username: str
    user_groups: list[str]
    devices: list[USBDevicePermission]
    matching_udev_rules: list[UdevRuleMatch]
    scanned_rule_directories: list[str]
    warnings: list[str]
    backend: str = "unknown"
    api_style: str = "unknown"

    @property
    def hs80_devices(self) -> list[USBDevicePermission]:
        return [device for device in self.devices if device.recognized_hs80]

    @property
    def hs80_any_accessible(self) -> bool:
        return any(device.accessible for device in self.hs80_devices)

    @property
    def hs80_all_accessible(self) -> bool:
        devices = self.hs80_devices
        return bool(devices) and all(device.accessible for device in devices)

    @property
    def hs80_accessible(self) -> bool:
        """True when at least one actual HS80 vendor interface is fully usable."""
        return self.hs80_any_accessible

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["devices"] = [device.to_dict() for device in self.devices]
        result["hs80_any_accessible"] = self.hs80_any_accessible
        result["hs80_all_accessible"] = self.hs80_all_accessible
        result["hs80_accessible"] = self.hs80_accessible
        return result


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def _current_username() -> str:
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except (KeyError, OSError):
        return str(os.getuid())


def _current_user_groups() -> list[str]:
    gids = set(os.getgroups())
    gids.add(os.getgid())
    names: list[str] = []
    for gid in sorted(gids):
        try:
            names.append(grp.getgrgid(gid).gr_name)
        except KeyError:
            names.append(str(gid))
    return names


def _usb_node_from_hidapi_path(path: str) -> Path | None:
    """Map libusb HIDAPI path like 1-3:1.4 to its /dev/bus/usb node."""
    match = re.fullmatch(r"(\d+-[^:]+):\d+\.\d+", path)
    if not match:
        return None
    sysfs_device = Path("/sys/bus/usb/devices") / match.group(1)
    busnum = _read_text(sysfs_device / "busnum")
    devnum = _read_text(sysfs_device / "devnum")
    if busnum is None or devnum is None:
        return None
    try:
        return Path("/dev/bus/usb") / f"{int(busnum):03d}" / f"{int(devnum):03d}"
    except ValueError:
        return None


def _interface_for_hidraw(path: str) -> str | None:
    sysfs = Path("/sys/class/hidraw") / Path(path).name / "device"
    try:
        current = sysfs.resolve()
    except OSError:
        return None
    for candidate in (current, *current.parents):
        value = _read_text(candidate / "bInterfaceNumber")
        if value and re.fullmatch(r"[0-9a-fA-F]{1,2}", value):
            return value.lower().zfill(2)
    return None


def _node_for_interface(interface: HIDInterface, backend: str) -> Path | None:
    if interface.path.startswith("/dev/"):
        return Path(interface.path)
    if backend == "libusb" or re.fullmatch(r"\d+-[^:]+:\d+\.\d+", interface.path):
        return _usb_node_from_hidapi_path(interface.path)
    return None


def _inspect_interface(interface: HIDInterface, backend: str) -> USBDevicePermission:
    node = _node_for_interface(interface, backend)
    errors: list[str] = []
    exists = False
    mode = owner = group = None
    readable = writable = False
    if node is None:
        errors.append("Für den erkannten HID-Pfad konnte kein Zugriffs-Geräteknoten zugeordnet werden.")
    else:
        try:
            info = node.stat()
            exists = stat.S_ISCHR(info.st_mode)
            if exists:
                mode = stat.filemode(info.st_mode)
                try:
                    owner = pwd.getpwuid(info.st_uid).pw_name
                except KeyError:
                    owner = str(info.st_uid)
                try:
                    group = grp.getgrgid(info.st_gid).gr_name
                except KeyError:
                    group = str(info.st_gid)
                readable = os.access(node, os.R_OK, effective_ids=True)
                writable = os.access(node, os.W_OK, effective_ids=True)
            else:
                errors.append("Zugriffspfad ist kein Character-Device.")
        except OSError as exc:
            errors.append(f"Geräteknoten nicht zugänglich: {exc}")

    openable: bool | None = None
    if exists and backend != "libusb":
        openable = False
        try:
            probe = open_hid_device(interface.path, nonblocking=True)
            probe.close()
            openable = True
        except Exception as exc:
            errors.append(f"HID-Open-Test fehlgeschlagen: {type(exc).__name__}: {exc}")

    return USBDevicePermission(
        device=str(node) if node else "unbekannt",
        vendor_id=f"{interface.vendor_id:04x}",
        product_id=f"{interface.product_id:04x}",
        interface_number=(f"{interface.interface:02x}" if interface.interface is not None else None),
        recognized_hs80=(interface.vendor_id == int(VENDOR_ID, 16) and interface.product_id == int(PRODUCT_ID, 16)),
        exists=exists,
        mode=mode,
        owner=owner,
        group=group,
        readable=readable,
        writable=writable,
        backend=backend,
        hid_path=interface.path,
        openable=openable,
        errors=errors,
    )


def _scan_udev_rules() -> tuple[list[UdevRuleMatch], list[str]]:
    matches: list[UdevRuleMatch] = []
    scanned: list[str] = []
    for directory in (
        Path("/etc/udev/rules.d"),
        Path("/run/udev/rules.d"),
        Path("/usr/lib/udev/rules.d"),
        Path("/lib/udev/rules.d"),
    ):
        try:
            if not directory.is_dir():
                continue
            scanned.append(str(directory))
            rule_files = sorted(directory.glob("*.rules"))
        except OSError:
            continue
        for rule_file in rule_files:
            try:
                lines = rule_file.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for number, line in enumerate(lines, 1):
                normalized = line.lower().strip()
                if normalized and not normalized.startswith("#") and any(
                    term in normalized for term in (VENDOR_ID, PRODUCT_ID, "cyberdaemon")
                ):
                    matches.append(UdevRuleMatch(str(rule_file), number, line.strip()))
    return matches, scanned


def inspect_usb_permissions() -> USBPermissionReport:
    warnings: list[str] = []
    runtime = detect_hid_backend()
    backend = runtime.active_backend
    hid = HS80HID()
    interfaces = hid.discover()
    devices = [_inspect_interface(item, item.backend if item.backend != "unknown" else backend) for item in interfaces]

    if not interfaces:
        warnings.append("HIDAPI hat keine HS80-Interfaces geliefert; sysfs-Fallback lieferte ebenfalls keine Geräte.")
    if backend == "unknown":
        warnings.append("Aktives HID-Backend ist nicht eindeutig. Es wird keine automatische udev-Regel ausgewählt.")
    matching, scanned = _scan_udev_rules()
    if not matching:
        warnings.append("Keine passende HS80-/CyberDaemon-udev-Regel gefunden.")
    if devices and not any(item.accessible for item in devices):
        warnings.append("Kein HS80-Interface ist für den aktuellen Benutzer vollständig les- und schreibbar.")

    return USBPermissionReport(
        vendor_id=VENDOR_ID,
        product_id=PRODUCT_ID,
        username=_current_username(),
        user_groups=_current_user_groups(),
        devices=devices,
        matching_udev_rules=matching,
        scanned_rule_directories=scanned,
        warnings=warnings,
        backend=backend,
        api_style=runtime.api_style,
    )


def build_udev_rule(backend: str, group_name: str | None = None) -> str:
    """Build a narrowly scoped desktop ACL rule for the detected backend."""
    backend = backend.lower().strip()
    if backend not in {"hidraw", "libusb"}:
        raise ValueError("Für udev muss das aktive Backend hidraw oder libusb sein.")
    if group_name is not None and not re.fullmatch(r"[a-z_][a-z0-9_-]*", group_name):
        raise ValueError("Ungültiger Gruppenname für die udev-Regel.")

    access = 'TAG+="uaccess"'
    if group_name:
        access = f'GROUP="{group_name}", MODE="0660", {access}'
    if backend == "hidraw":
        rule = (
            'SUBSYSTEM=="hidraw", KERNEL=="hidraw*", '
            f'ATTRS{{idVendor}}=="{VENDOR_ID}", ATTRS{{idProduct}}=="{PRODUCT_ID}", {access}'
        )
    else:
        rule = (
            'SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", '
            f'ATTR{{idVendor}}=="{VENDOR_ID}", ATTR{{idProduct}}=="{PRODUCT_ID}", {access}'
        )
    return RULE_MARKER + "\n" + rule + "\n"


def _reload_udev(backend: str) -> None:
    udevadm = Path("/usr/bin/udevadm")
    if not udevadm.exists():
        found = __import__("shutil").which("udevadm")
        if found is None:
            raise RuntimeError("udevadm wurde nicht gefunden.")
        executable = found
    else:
        executable = str(udevadm)

    subprocess.run([executable, "control", "--reload-rules"], check=True, timeout=15)

    if backend in ("hidraw", "both", "unknown"):
        subprocess.run(
            [executable, "trigger", "--action=change", "--subsystem-match=hidraw"],
            check=False, timeout=15,
        )
    if backend in ("libusb", "both", "unknown"):
        subprocess.run(
            [
                executable, "trigger", "--action=change", "--subsystem-match=usb",
                "--attr-match=idVendor=" + VENDOR_ID,
                "--attr-match=idProduct=" + PRODUCT_ID,
            ],
            check=False, timeout=15,
        )
    subprocess.run([executable, "settle", "--timeout=10"], check=False, timeout=15)


def ensure_udev_rule(
    backend: str | None = None,
    rule_path: Path = RULE_PATH,
    group_name: str | None = None,
    reload: bool = True,
) -> Path:
    """Install the generated rule. Must be called by the privileged installer helper."""
    if os.geteuid() != 0:
        raise PermissionError("udev-Regeln dürfen nur durch den privilegierten Installer geschrieben werden.")
    if backend is None:
        backend = detect_hid_backend().active_backend
    content = build_udev_rule(backend, group_name)
    rule_path = Path(rule_path)
    rule_path.parent.mkdir(parents=True, exist_ok=True)

    if rule_path.exists():
        existing = rule_path.read_text(encoding="utf-8", errors="replace")
        if RULE_MARKER not in existing:
            raise FileExistsError(
                f"{rule_path} existiert bereits und gehört nicht eindeutig CyberDaemon; Datei bleibt unverändert."
            )

    fd, temporary_name = tempfile.mkstemp(prefix=".cyberdaemon-hs80-", dir=str(rule_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary_name, 0o644)
        os.replace(temporary_name, rule_path)
    finally:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass

    if reload:
        _reload_udev(backend)
    return rule_path


def remove_udev_rule(rule_path: Path = RULE_PATH, reload: bool = True) -> bool:
    """Remove only a rule file carrying CyberDaemon's ownership marker."""
    if os.geteuid() != 0:
        raise PermissionError("udev-Regeln dürfen nur durch den privilegierten Installer entfernt werden.")
    rule_path = Path(rule_path)
    if not rule_path.exists():
        return False
    content = rule_path.read_text(encoding="utf-8", errors="replace")
    if RULE_MARKER not in content:
        raise PermissionError(f"{rule_path} trägt keinen CyberDaemon-Eigentumsmarker und wird nicht entfernt.")
    rule_path.unlink()
    if reload:
        _reload_udev("unknown")
    return True


def print_usb_permission_report(report: USBPermissionReport) -> None:
    print("=== CyberDaemon USB/HID Permission Diagnostics ===")
    print(f"User:       {report.username}")
    print(f"USB ID:     {report.vendor_id}:{report.product_id}")
    print(f"Groups:     {', '.join(report.user_groups)}")
    print(f"Backend:    {report.backend}")
    print(f"HID API:    {report.api_style}")
    print("\n=== Enumerated HS80 Interfaces ===")
    if not report.devices:
        print("No HS80 HID interfaces found.")
    for device in report.devices:
        print(f"\n[HS80] HID path={device.hid_path} -> {device.device}")
        print(f"  Interface:  {device.interface_number}")
        print(f"  Backend:    {device.backend}")
        print(f"  Exists:     {device.exists}")
        print(f"  Mode:       {device.mode}")
        print(f"  Owner:      {device.owner}")
        print(f"  Group:      {device.group}")
        print(f"  Read:       {device.readable}")
        print(f"  Write:      {device.writable}")
        print(f"  Openable:   {device.openable}")
        print(f"  Accessible: {device.accessible}")
        for error in device.errors:
            print(f"  ERROR:      {error}")
    print("\n=== Matching udev Rules ===")
    for rule in report.matching_udev_rules:
        print(f"{rule.file}:{rule.line_number}: {rule.line}")
    if not report.matching_udev_rules:
        print("No matching rules found.")
    print("\n=== Warnings ===")
    for warning in report.warnings or ["None"]:
        print("- " + warning)
    print("\n=== Summary ===")
    print(f"At least one usable interface: {report.hs80_any_accessible}")
    print(f"All interfaces have required access permissions: {report.hs80_all_accessible}")


def _main() -> int:
    parser = argparse.ArgumentParser(description="CyberDaemon HS80 udev/permission helper")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--install-udev", action="store_true")
    group.add_argument("--remove-udev", action="store_true")
    group.add_argument("--inspect", action="store_true")
    parser.add_argument("--backend", choices=("hidraw", "libusb"))
    parser.add_argument("--group", dest="group_name")
    args = parser.parse_args()

    if args.install_udev:
        print(ensure_udev_rule(args.backend, group_name=args.group_name))
    elif args.remove_udev:
        print("Removed" if remove_udev_rule() else "No CyberDaemon rule installed")
    else:
        print_usb_permission_report(inspect_usb_permissions())
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
