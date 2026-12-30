
from __future__ import annotations

import grp
import os
import pwd
import re
import stat
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


VENDOR_ID = "1b1c"
PRODUCT_ID = "0a97"

HIDRAW_ROOT = Path("/sys/class/hidraw")
DEVICE_ROOT = Path("/dev")

UDEV_RULE_DIRS = (
    Path("/etc/udev/rules.d"),
    Path("/run/udev/rules.d"),
    Path("/usr/lib/udev/rules.d"),
    Path("/lib/udev/rules.d"),
)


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
    uevent: dict[str, str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    @property
    def accessible(self) -> bool:
        return (
            self.recognized_hs80
            and self.exists
            and self.readable
            and self.writable
        )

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

    @property
    def hs80_devices(self) -> list[USBDevicePermission]:
        return [
            device
            for device in self.devices
            if device.recognized_hs80
        ]

    @property
    def hs80_any_accessible(self) -> bool:
        return any(
            device.accessible
            for device in self.hs80_devices
        )

    @property
    def hs80_all_accessible(self) -> bool:
        devices = self.hs80_devices

        return bool(devices) and all(
            device.accessible
            for device in devices
        )

    @property
    def hs80_accessible(self) -> bool:
        """
        True only if every recognized HS80 hidraw interface
        is readable and writable by the current process.

        This does not prove that the HID device can actually
        be opened or that communication succeeds.
        """
        return self.hs80_all_accessible

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)

        # Preserve the custom serialization of nested device objects.
        result["devices"] = [
            device.to_dict()
            for device in self.devices
        ]

        result["hs80_any_accessible"] = self.hs80_any_accessible
        result["hs80_all_accessible"] = self.hs80_all_accessible
        result["hs80_accessible"] = self.hs80_accessible

        return result


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(
            encoding="utf-8",
            errors="replace",
        ).strip()

    except OSError:
        return None


def _read_uevent(path: Path) -> dict[str, str]:
    content = _read_text(path)

    if not content:
        return {}

    result: dict[str, str] = {}

    for line in content.splitlines():
        if "=" not in line:
            continue

        key, value = line.split("=", 1)
        result[key.strip()] = value.strip()

    return result


def _find_usb_ids(
    sysfs_device: Path,
) -> tuple[str | None, str | None]:
    """Walk upwards through sysfs to locate the USB device IDs."""

    try:
        current = sysfs_device.resolve()

    except OSError:
        return None, None

    for candidate in (current, *current.parents):
        vendor = _read_text(candidate / "idVendor")
        product = _read_text(candidate / "idProduct")

        if vendor is not None and product is not None:
            return vendor.lower(), product.lower()

    return None, None


def _extract_interface(sysfs_device: Path) -> str | None:
    """
    Read bInterfaceNumber from the USB interface directory.

    HID_ID contains bus type, vendor ID and product ID.
    It does not contain the USB interface number.
    """

    try:
        current = sysfs_device.resolve()

    except OSError:
        return None

    for candidate in (current, *current.parents):
        value = _read_text(candidate / "bInterfaceNumber")

        if value is not None:
            if re.fullmatch(r"[0-9a-fA-F]{1,2}", value):
                return value.lower().zfill(2)

    return None


def _hidraw_usb_ids(
    sysfs_device: Path,
    uevent: dict[str, str],
) -> tuple[str | None, str | None]:
    """
    Prefer USB IDs found in the sysfs hierarchy.
    Fall back to HID_ID from the kernel uevent.
    """

    vendor, product = _find_usb_ids(sysfs_device)

    if vendor is not None and product is not None:
        return vendor, product

    parts = uevent.get("HID_ID", "").split(":")

    if len(parts) == 3:
        try:
            vendor = f"{int(parts[1], 16):04x}"
            product = f"{int(parts[2], 16):04x}"

            return vendor, product

        except ValueError:
            pass

    return None, None


def _name_for_uid(uid: int) -> str:
    try:
        return pwd.getpwuid(uid).pw_name

    except KeyError:
        return str(uid)


def _name_for_gid(gid: int) -> str:
    try:
        return grp.getgrgid(gid).gr_name

    except KeyError:
        return str(gid)


def _current_username() -> str:
    try:
        return pwd.getpwuid(os.getuid()).pw_name

    except (KeyError, OSError):
        return str(os.getuid())


def _current_user_groups() -> list[str]:
    try:
        gids = set(os.getgroups())

    except OSError:
        gids = set()

    try:
        gids.add(os.getgid())

    except OSError:
        pass

    return [
        _name_for_gid(gid)
        for gid in sorted(gids)
    ]


def _inspect_device(
    sysfs_entry: Path,
) -> USBDevicePermission:
    device_name = sysfs_entry.name
    device_path = DEVICE_ROOT / device_name
    sysfs_device = sysfs_entry / "device"

    errors: list[str] = []
    uevent = _read_uevent(sysfs_device / "uevent")

    vendor, product = _hidraw_usb_ids(
        sysfs_device,
        uevent,
    )

    recognized = (
        vendor == VENDOR_ID
        and product == PRODUCT_ID
    )

    interface_number = _extract_interface(sysfs_device)

    exists = False
    mode_string: str | None = None
    owner_name: str | None = None
    group_name: str | None = None
    readable = False
    writable = False

    try:
        device_stat = device_path.stat()

        exists = stat.S_ISCHR(device_stat.st_mode)

        if not exists:
            errors.append(
                "Device path exists but is not a character device."
            )
        else:
            mode_string = stat.filemode(device_stat.st_mode)
            owner_name = _name_for_uid(device_stat.st_uid)
            group_name = _name_for_gid(device_stat.st_gid)

            readable = os.access(
                device_path,
                os.R_OK,
                effective_ids=True,
            )

            writable = os.access(
                device_path,
                os.W_OK,
                effective_ids=True,
            )

    except FileNotFoundError:
        errors.append("Device node does not exist in /dev")

    except OSError as exc:
        errors.append(f"Device inspection failed: {exc}")

    return USBDevicePermission(
        device=str(device_path),
        vendor_id=vendor,
        product_id=product,
        interface_number=interface_number,
        recognized_hs80=recognized,
        exists=exists,
        mode=mode_string,
        owner=owner_name,
        group=group_name,
        readable=readable,
        writable=writable,
        uevent=uevent,
        errors=errors,
    )


def _scan_udev_rules() -> tuple[
    list[UdevRuleMatch],
    list[str],
]:
    matches: list[UdevRuleMatch] = []
    scanned: list[str] = []

    search_terms = (
        VENDOR_ID,
        PRODUCT_ID,
        "corsair",
    )

    for directory in UDEV_RULE_DIRS:
        try:
            if not directory.is_dir():
                continue

            scanned.append(str(directory))

            rule_files = sorted(directory.glob("*.rules"))

        except OSError:
            continue

        for rule_file in rule_files:
            try:
                lines = rule_file.read_text(
                    encoding="utf-8",
                    errors="replace",
                ).splitlines()

            except OSError:
                continue

            for line_number, line in enumerate(
                lines,
                start=1,
            ):
                normalized = line.lower().strip()

                if not normalized or normalized.startswith("#"):
                    continue

                if any(
                    term in normalized
                    for term in search_terms
                ):
                    matches.append(
                        UdevRuleMatch(
                            file=str(rule_file),
                            line_number=line_number,
                            line=line.strip(),
                        )
                    )

    return matches, scanned


def inspect_usb_permissions() -> USBPermissionReport:
    username = _current_username()
    warnings: list[str] = []
    devices: list[USBDevicePermission] = []

    try:
        if HIDRAW_ROOT.is_dir():
            entries = sorted(
                HIDRAW_ROOT.glob("hidraw*")
            )

            for entry in entries:
                try:
                    devices.append(
                        _inspect_device(entry)
                    )

                except OSError as exc:
                    warnings.append(
                        f"Could not inspect {entry}: {exc}"
                    )

        else:
            warnings.append(
                f"Sysfs HIDRAW directory missing: {HIDRAW_ROOT}"
            )

    except OSError as exc:
        warnings.append(
            f"Could not enumerate hidraw devices: {exc}"
        )

    matching_rules, scanned_directories = _scan_udev_rules()

    if not matching_rules:
        warnings.append(
            "No udev rule explicitly mentioning the HS80 IDs "
            "or Corsair was found. Existing ACLs or generic "
            "system rules may still provide access."
        )

    hs80_devices = [
        device
        for device in devices
        if device.recognized_hs80
    ]

    if not hs80_devices:
        warnings.append(
            f"No HS80 receiver with USB ID "
            f"{VENDOR_ID}:{PRODUCT_ID} was identified "
            "among the current hidraw devices."
        )

    inaccessible = [
        device
        for device in hs80_devices
        if not device.accessible
    ]

    if inaccessible:
        warnings.append(
            f"{len(inaccessible)} of {len(hs80_devices)} "
            "recognized HS80 interface(s) do not have "
            "complete read/write access."
        )

    return USBPermissionReport(
        vendor_id=VENDOR_ID,
        product_id=PRODUCT_ID,
        username=username,
        user_groups=_current_user_groups(),
        devices=devices,
        matching_udev_rules=matching_rules,
        scanned_rule_directories=scanned_directories,
        warnings=warnings,
    )


def print_usb_permission_report(
    report: USBPermissionReport,
) -> None:
    print("=== CyberDaemon USB Permission Diagnostics ===")

    print(f"User:       {report.username}")
    print(f"USB ID:     {report.vendor_id}:{report.product_id}")
    print(f"Groups:     {', '.join(report.user_groups)}")

    print("\n=== HIDRAW Devices ===")

    if not report.devices:
        print("No hidraw devices found.")

    for device in report.devices:
        status = (
            "HS80"
            if device.recognized_hs80
            else "Other"
        )

        print(f"\n[{status}] {device.device}")
        print(f"  USB ID:     {device.vendor_id}:{device.product_id}")
        print(f"  Interface:  {device.interface_number}")
        print(f"  Exists:     {device.exists}")
        print(f"  Mode:       {device.mode}")
        print(f"  Owner:      {device.owner}")
        print(f"  Group:      {device.group}")
        print(f"  Read:       {device.readable}")
        print(f"  Write:      {device.writable}")
        print(f"  Accessible: {device.accessible}")

        for error in device.errors:
            print(f"  ERROR:      {error}")

    print("\n=== Matching udev Rules ===")

    if not report.matching_udev_rules:
        print("No explicitly matching rules found.")

    for rule in report.matching_udev_rules:
        print(f"\n{rule.file}:{rule.line_number}")
        print(f"  {rule.line}")

    print("\n=== Warnings ===")

    if not report.warnings:
        print("None")

    for warning in report.warnings:
        print(f"- {warning}")

    print("\n=== Summary ===")

    print(f"HS80 interfaces found:       {len(report.hs80_devices)}")
    print(f"At least one accessible:     {report.hs80_any_accessible}")
    print(f"All interfaces accessible:   {report.hs80_all_accessible}")
    print(f"Complete read/write access:  {report.hs80_accessible}")

    print(
        "\nNote: Permission checks do not prove that "
        "HID communication succeeds."
    )
