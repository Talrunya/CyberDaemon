from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .hid_backend import inspect_native_backend


VENDOR_ID = 0x1B1C
RECEIVER_PRODUCT_ID = 0x0A97
INPUT_INTERFACE = 3
VENDOR_INTERFACE = 4


@dataclass(frozen=True)
class HIDInterface:
    path: str
    interface: int | None
    vendor_id: int
    product_id: int
    backend: str = "unknown"
    source: str = "hidapi"


class HIDDeviceHandle:
    """Small compatibility wrapper around legacy and modern Python HID APIs."""

    def __init__(self, raw_device: Any, path: str, api_style: str):
        self.raw = raw_device
        self.path = path
        self.api_style = api_style
        self._closed = False

    def set_nonblocking(self, enabled: bool) -> None:
        enabled = bool(enabled)
        setter = getattr(self.raw, "set_nonblocking", None)
        if callable(setter):
            setter(enabled)
            return
        if hasattr(self.raw, "nonblocking"):
            self.raw.nonblocking = enabled
            return
        # Modern Device.read() accepts an explicit timeout; absence of a
        # legacy nonblocking setter/property is not an open failure.
        return

    def read(self, size: int, timeout_ms: int = 0):
        return self.raw.read(size, timeout_ms)

    def write(self, data):
        # The modern Python HID binding uses ctypes.c_char_p and
        # therefore requires immutable bytes instead of bytearray.
        # Keep the legacy Cython behavior unchanged.
        payload = bytes(data) if self.api_style == "modern" else data
        return self.raw.write(payload)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        close = getattr(self.raw, "close", None)
        if callable(close):
            close()

    def __getattr__(self, name: str):
        return getattr(self.raw, name)


def _path_argument(path: str | bytes | os.PathLike[str]) -> bytes:
    if isinstance(path, bytes):
        return path
    return os.fsencode(os.fspath(path))


def open_hid_device(
    path: str | bytes | os.PathLike[str],
    nonblocking: bool = False,
    hid_module: Any | None = None,
) -> HIDDeviceHandle:
    """Open a HID path using whichever API the installed binding exposes."""
    if hid_module is None:
        try:
            import hid as hid_module  # type: ignore[no-redef]
        except ImportError as exc:
            raise RuntimeError("Python-HID-Binding ist nicht installiert.") from exc

    raw_path = _path_argument(path)
    display_path = os.fsdecode(raw_path)
    failures: list[str] = []

    legacy_factory = getattr(hid_module, "device", None)
    if callable(legacy_factory):
        raw = None
        try:
            raw = legacy_factory()
            raw.open_path(raw_path)
            handle = HIDDeviceHandle(raw, display_path, "legacy")
            handle.set_nonblocking(nonblocking)
            return handle
        except Exception as exc:
            if raw is not None:
                try:
                    raw.close()
                except Exception:
                    pass
            failures.append(f"Legacy-API: {type(exc).__name__}: {exc}")

    modern_factory = getattr(hid_module, "Device", None)
    if callable(modern_factory):
        raw = None
        try:
            raw = modern_factory(path=raw_path)
            handle = HIDDeviceHandle(raw, display_path, "modern")
            handle.set_nonblocking(nonblocking)
            return handle
        except Exception as exc:
            if raw is not None:
                try:
                    raw.close()
                except Exception:
                    pass
            failures.append(f"Modern-API: {type(exc).__name__}: {exc}")

    if not failures:
        failures.append("Das HID-Modul stellt weder device() noch Device() bereit.")
    raise OSError("HID-Gerät konnte nicht geöffnet werden: " + " | ".join(failures))


class HS80HID:
    """Discover and validate HS80 interfaces without distribution-specific branches."""

    def __init__(self):
        self.interfaces: list[HIDInterface] = []
        self.discovery_errors: list[str] = []
        self._hid_module: Any | None = None

    @staticmethod
    def open_device(path: str | bytes, nonblocking: bool = False) -> HIDDeviceHandle:
        return open_hid_device(path, nonblocking=nonblocking)

    def discover(self) -> list[HIDInterface]:
        self.interfaces.clear()
        self.discovery_errors.clear()

        try:
            import hid
            self._hid_module = hid
        except ImportError as exc:
            self._hid_module = None
            self.discovery_errors.append(f"Python-HID-Binding fehlt: {exc}")
            self._discover_sysfs()
            return list(self.interfaces)

        enumerate_devices = getattr(self._hid_module, "enumerate", None)
        if callable(enumerate_devices):
            try:
                records = enumerate_devices(VENDOR_ID, RECEIVER_PRODUCT_ID) or []
                for item in records:
                    self._add_hidapi_record(item)
            except Exception as exc:
                self.discovery_errors.append(f"HIDAPI-Enumeration fehlgeschlagen: {exc}")

        # Sysfs is a fallback source only. Mixing /dev/hidraw paths into a
        # libusb enumeration would create paths that the active backend cannot open.
        if not self.interfaces:
            self._discover_sysfs()

        self.interfaces.sort(
            key=lambda item: (
                item.interface if item.interface is not None else 999,
                item.path,
            )
        )

        for item in self.interfaces:
            print(
                "[HS80 HID] Candidate:",
                f"interface={item.interface}",
                f"path={item.path}",
                f"backend={item.backend}",
                f"source={item.source}",
            )
        return list(self.interfaces)

    def _add_hidapi_record(self, info: dict[str, Any]) -> None:
        raw_path = info.get("path")
        if not raw_path:
            return

        try:
            vendor = int(info.get("vendor_id", VENDOR_ID))
            product = int(info.get("product_id", RECEIVER_PRODUCT_ID))
        except (TypeError, ValueError):
            return
        if vendor != VENDOR_ID or product != RECEIVER_PRODUCT_ID:
            return

        path = os.fsdecode(raw_path)
        # Linux libusb HIDAPI paths include the USB topology and interface
        # (for example 1-3:1.4). Discard stale enumeration entries when the
        # corresponding sysfs interface does not exist. This avoids treating
        # a USB device node with no active interfaces as a usable HID path.
        topology = re.fullmatch(r"(\d+-[^:]+):(\d+)", path)
        if topology and Path("/sys/bus/usb/devices").is_dir():
            sysfs_interface = Path("/sys/bus/usb/devices") / path
            if not sysfs_interface.exists():
                self.discovery_errors.append(
                    f"Discarding stale HIDAPI path {path}: matching sysfs interface is absent."
                )
                return
        interface = info.get("interface_number", info.get("interface"))
        try:
            interface = int(interface) if interface is not None else None
        except (TypeError, ValueError):
            interface = None
        if interface is None:
            match = re.search(r":(\d+)$", path)
            if match:
                interface = int(match.group(1))

        runtime = inspect_native_backend((path,), self._hid_module)
        record = HIDInterface(
            path=path,
            interface=interface,
            vendor_id=vendor,
            product_id=product,
            backend=runtime["backend"],
            source="hidapi",
        )
        key = (record.path, record.interface, record.vendor_id, record.product_id)
        if not any(
            (item.path, item.interface, item.vendor_id, item.product_id) == key
            for item in self.interfaces
        ):
            self.interfaces.append(record)

    def _discover_sysfs(self) -> None:
        for entry in sorted(Path("/sys/class/hidraw").glob("hidraw*")):
            device_path = Path("/dev") / entry.name
            uevent = self._read_uevent(entry / "device" / "uevent")
            vendor, product = self._parse_hid_id(uevent.get("HID_ID"))
            if vendor != VENDOR_ID or product != RECEIVER_PRODUCT_ID:
                continue
            interface = self._sysfs_interface_number(entry / "device")
            if interface is None:
                interface = self._parse_interface(uevent.get("HID_PHYS"))
            record = HIDInterface(
                path=str(device_path),
                interface=interface,
                vendor_id=vendor,
                product_id=product,
                backend="hidraw",
                source="sysfs",
            )
            if not any(item.path == record.path for item in self.interfaces):
                self.interfaces.append(record)

    def _select_interface(self, interface_number: int) -> HIDInterface | None:
        candidates = [
            item for item in self.interfaces
            if item.interface == interface_number
        ]
        errors: list[str] = []
        for item in candidates:
            try:
                probe = open_hid_device(item.path, nonblocking=True, hid_module=self._hid_module)
                probe.close()
                return item
            except Exception as exc:
                errors.append(f"{item.path}: {exc}")

        if candidates:
            message = " | ".join(errors) if errors else "kein öffnbarer Pfad"
            self.discovery_errors.append(
                f"Interface {interface_number} nicht zugänglich: {message}"
            )
            print(f"[HS80 HID] Interface {interface_number} unavailable: {message}")
        return None

    def input_interface(self) -> HIDInterface | None:
        return self._select_interface(INPUT_INTERFACE)

    def vendor_interface(self) -> HIDInterface | None:
        return self._select_interface(VENDOR_INTERFACE)

    @staticmethod
    def _read_uevent(path: Path) -> dict[str, str]:
        result: dict[str, str] = {}
        try:
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                if "=" in line:
                    key, value = line.split("=", 1)
                    result[key] = value
        except OSError:
            pass
        return result

    @staticmethod
    def _parse_hid_id(value: str | None) -> tuple[int | None, int | None]:
        if not value:
            return None, None
        match = re.match(r"^[0-9A-Fa-f]+:([0-9A-Fa-f]{8}):([0-9A-Fa-f]{8})$", value)
        if not match:
            return None, None
        try:
            return int(match.group(1), 16), int(match.group(2), 16)
        except ValueError:
            return None, None

    @staticmethod
    def _sysfs_interface_number(device_path: Path) -> int | None:
        try:
            current = device_path.resolve()
        except OSError:
            return None
        for candidate in (current, *current.parents):
            value_path = candidate / "bInterfaceNumber"
            try:
                value = value_path.read_text(encoding="utf-8").strip()
            except OSError:
                continue
            try:
                return int(value, 16)
            except ValueError:
                continue
        return None

    @staticmethod
    def _parse_interface(value: str | None) -> int | None:
        if not value:
            return None
        match = re.search(r"/input(\d+)$", value)
        if not match:
            return None
        try:
            return int(match.group(1))
        except ValueError:
            return None
