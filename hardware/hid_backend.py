from __future__ import annotations

import ctypes.util
import importlib.util
import os
import platform
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class HIDBackendInfo:
    """Runtime diagnostics for the Python HID binding and native backend."""

    system: str
    python_hid_available: bool
    python_hid_path: str | None
    hidraw_library_available: bool
    hidraw_library_path: str | None
    hidapi_library: str | None
    hidraw_devices_available: bool
    hidraw_device_count: int
    ld_preload_active: bool
    ld_preload_entries: tuple[str, ...]
    hidapi_backend_verified: bool = False
    api_style: str = "unknown"
    active_backend: str = "unknown"
    native_libraries: tuple[str, ...] = ()
    enumerated_device_count: int = 0
    enumerated_hs80_paths: tuple[str, ...] = ()
    dual_handle_supported: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["ld_preload_entries"] = list(self.ld_preload_entries)
        result["native_libraries"] = list(self.native_libraries)
        result["enumerated_hs80_paths"] = list(self.enumerated_hs80_paths)
        return result


def _find_hidraw_library() -> str | None:
    for name in (
        "hidapi-hidraw",
        "libhidapi-hidraw.so.0",
        "libhidapi-hidraw.so",
    ):
        try:
            found = ctypes.util.find_library(name)
        except (OSError, ValueError):
            found = None
        if found:
            return found

    for path in (
        Path("/usr/lib/libhidapi-hidraw.so.0"),
        Path("/usr/lib64/libhidapi-hidraw.so.0"),
        Path("/usr/lib/x86_64-linux-gnu/libhidapi-hidraw.so.0"),
        Path("/lib/libhidapi-hidraw.so.0"),
        Path("/lib64/libhidapi-hidraw.so.0"),
    ):
        try:
            if path.is_file():
                return str(path.resolve())
        except OSError:
            continue
    return None


def _native_libraries() -> tuple[str, ...]:
    """Return libraries mapped into this process; never infer from installed packages."""
    maps = Path("/proc/self/maps")
    try:
        lines = maps.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ()

    found: set[str] = set()
    for line in lines:
        fields = line.split()
        if not fields:
            continue
        candidate = fields[-1]
        lower = candidate.lower()
        if candidate.startswith("/") and any(
            token in lower for token in ("hidapi", "libusb", "libudev")
        ):
            found.add(candidate)
    return tuple(sorted(found))


def inspect_native_backend(
    path_hints: tuple[str, ...] | list[str] = (),
    hid_module: Any | None = None,
) -> dict[str, Any]:
    """Identify the active backend from mapped libraries and native path shape."""
    libraries = _native_libraries()
    normalized = [str(path) for path in path_hints]
    lower_libraries = " ".join(libraries).lower()

    # Concrete device paths take precedence over process-wide mappings.
    if any(path.startswith("/dev/hidraw") for path in normalized):
        backend = "hidraw"
        native_name = next((p for p in libraries if "hidapi-hidraw" in p.lower()), None)
        verified = native_name is not None
    elif any(re.search(r"(?:^|/)\d+-[^:]+:\d+\.\d+$", path) for path in normalized):
        backend = "libusb"
        native_name = next((p for p in libraries if "hidapi-libusb" in p.lower()), None)
        verified = (
            native_name is not None
            or any("libusb-1.0" in item.lower() for item in libraries)
        )
    elif "libhidapi-hidraw" in lower_libraries:
        backend = "hidraw"
        native_name = next((p for p in libraries if "hidapi-hidraw" in p.lower()), None)
        verified = True
    elif "libhidapi-libusb" in lower_libraries:
        backend = "libusb"
        native_name = next((p for p in libraries if "hidapi-libusb" in p.lower()), None)
        verified = True
    elif "libusb-1.0" in lower_libraries:
        backend = "libusb"
        native_name = next((p for p in libraries if "libusb-1.0" in p.lower()), None)
        verified = True
    else:
        backend = "unknown"
        native_name = None
        verified = False

    api_style = "unknown"
    if hid_module is not None:
        has_legacy = callable(getattr(hid_module, "device", None))
        has_modern = callable(getattr(hid_module, "Device", None))
        if has_legacy and has_modern:
            api_style = "legacy+modern"
        elif has_legacy:
            api_style = "legacy"
        elif has_modern:
            api_style = "modern"
        else:
            api_style = "unsupported"

    return {
        "backend": backend,
        "verified": verified,
        "native_library": native_name,
        "native_libraries": libraries,
        "api_style": api_style,
    }


def _find_python_hid() -> str | None:
    try:
        spec = importlib.util.find_spec("hid")
    except (ImportError, ValueError, OSError):
        return None
    return spec.origin if spec is not None else None


def _find_hidraw_devices() -> list[Path]:
    if platform.system() != "Linux":
        return []
    try:
        return sorted(path for path in Path("/dev").glob("hidraw*") if path.exists())
    except OSError:
        return []


def _read_preload() -> tuple[str, ...]:
    value = os.environ.get("LD_PRELOAD", "").strip()
    return tuple(value.split()) if value else ()


def detect_hid_backend() -> HIDBackendInfo:
    """Inspect the loaded binding/backend and enumerate devices without opening them."""
    python_hid_path = _find_python_hid()
    hidraw_library_path = _find_hidraw_library()
    hidraw_devices = _find_hidraw_devices()
    preload_entries = _read_preload()

    module = None
    devices: list[dict[str, Any]] = []
    try:
        import hid as module  # type: ignore[no-redef]
        enumerate_devices = getattr(module, "enumerate", None)
        if callable(enumerate_devices):
            devices = list(enumerate_devices() or [])
    except Exception:
        module = None
        devices = []

    hs80_paths: set[str] = set()
    if module is not None:
        try:
            hs80_devices = module.enumerate(0x1B1C, 0x0A97)
            for item in hs80_devices:
                path = item.get("path")
                if path:
                    hs80_paths.add(os.fsdecode(path))
        except Exception:
            pass

    runtime = inspect_native_backend(tuple(hs80_paths), module)
    return HIDBackendInfo(
        system=platform.system(),
        python_hid_available=python_hid_path is not None,
        python_hid_path=python_hid_path,
        hidraw_library_available=hidraw_library_path is not None,
        hidraw_library_path=hidraw_library_path,
        hidapi_library=runtime["native_library"],
        hidraw_devices_available=bool(hidraw_devices),
        hidraw_device_count=len(hidraw_devices),
        ld_preload_active=bool(preload_entries),
        ld_preload_entries=preload_entries,
        hidapi_backend_verified=bool(runtime["verified"]),
        api_style=runtime["api_style"],
        active_backend=runtime["backend"],
        native_libraries=runtime["native_libraries"],
        enumerated_device_count=len(devices),
        enumerated_hs80_paths=tuple(sorted(hs80_paths)),
        dual_handle_supported=None,
    )


def print_hid_backend_report(info: HIDBackendInfo) -> None:
    print("=== CyberDaemon HID Runtime ===")
    print(f"System:                    {info.system}")
    print(f"Python HID available:      {info.python_hid_available}")
    print(f"Python HID path:           {info.python_hid_path}")
    print(f"Binding API:               {info.api_style}")
    print(f"Active backend:            {info.active_backend}")
    print(f"Backend library verified:  {info.hidapi_backend_verified}")
    print(f"Active native library:     {info.hidapi_library}")
    print(f"Mapped native libraries:   {', '.join(info.native_libraries) or '-'}")
    print(f"HIDRAW nodes:              {info.hidraw_device_count}")
    print(f"Enumerated HID devices:    {info.enumerated_device_count}")
    print(f"HS80 paths:                {', '.join(info.enumerated_hs80_paths) or '-'}")
    print(f"LD_PRELOAD:                {', '.join(info.ld_preload_entries) or '-'}")
    print("Dual handle:               Not tested by diagnostics; negotiated on connect.")
