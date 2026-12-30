
from __future__ import annotations

import ctypes.util
import importlib.util
import os
import platform
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class HIDBackendInfo:
    """Diagnostic information about installed HID components."""

    system: str

    python_hid_available: bool
    python_hid_path: str | None

    hidraw_library_available: bool
    hidraw_library_path: str | None

    # Legacy field. None means that the actual library used by
    # the Python extension has not been established.
    hidapi_library: str | None

    hidraw_devices_available: bool
    hidraw_device_count: int

    ld_preload_active: bool
    ld_preload_entries: tuple[str, ...]

    # Explicitly distinguish component detection from backend proof.
    hidapi_backend_verified: bool = False

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["ld_preload_entries"] = list(self.ld_preload_entries)
        return result


def _find_hidraw_library() -> str | None:
    """
    Find an installed HIDAPI library with the hidraw backend.

    This only detects the library. It does not prove that the
    Python hid extension uses this particular library.
    """

    library_names = (
        "hidapi-hidraw",
        "libhidapi-hidraw.so.0",
        "libhidapi-hidraw.so",
    )

    for name in library_names:
        try:
            resolved = ctypes.util.find_library(name)

        except (OSError, ValueError):
            continue

        if resolved:
            return resolved

    paths = (
        Path("/usr/lib/libhidapi-hidraw.so.0"),
        Path("/usr/lib64/libhidapi-hidraw.so.0"),
        Path("/usr/lib/x86_64-linux-gnu/libhidapi-hidraw.so.0"),
        Path("/lib/libhidapi-hidraw.so.0"),
        Path("/lib64/libhidapi-hidraw.so.0"),
    )

    for path in paths:
        try:
            if path.is_file():
                return str(path.resolve())

        except OSError:
            continue

    return None


def _find_python_hid() -> str | None:
    """
    Locate the Python hid module without importing it.

    Importing the module could load native libraries and therefore
    change the environment being inspected.
    """

    try:
        spec = importlib.util.find_spec("hid")

    except (ImportError, ValueError, OSError):
        return None

    if spec is None:
        return None

    return spec.origin


def _find_hidraw_devices() -> list[Path]:
    """Return existing Linux hidraw device nodes."""

    if platform.system() != "Linux":
        return []

    device_root = Path("/dev")

    try:
        return sorted(
            path
            for path in device_root.glob("hidraw*")
            if path.exists()
        )

    except OSError:
        return []


def _read_preload() -> tuple[str, ...]:
    """Read the current LD_PRELOAD entries."""

    value = os.environ.get("LD_PRELOAD", "").strip()

    if not value:
        return ()

    return tuple(value.split())


def detect_hid_backend() -> HIDBackendInfo:
    """
    Detect installed HID components.

    Diagnostic only:
      - Does not open HID devices.
      - Does not import the Python hid module.
      - Does not load shared libraries.
      - Does not modify environment variables.
      - Does not claim that a detected library is the active backend.

    Actual device communication must be tested separately.
    """

    python_hid_path = _find_python_hid()
    hidraw_library_path = _find_hidraw_library()
    hidraw_devices = _find_hidraw_devices()
    preload_entries = _read_preload()

    return HIDBackendInfo(
        system=platform.system(),

        python_hid_available=python_hid_path is not None,
        python_hid_path=python_hid_path,

        hidraw_library_available=hidraw_library_path is not None,
        hidraw_library_path=hidraw_library_path,

        # The installed Python extension's actual linked backend
        # cannot be established by find_spec().
        hidapi_library=None,
        hidapi_backend_verified=False,

        hidraw_devices_available=bool(hidraw_devices),
        hidraw_device_count=len(hidraw_devices),

        ld_preload_active=bool(preload_entries),
        ld_preload_entries=preload_entries,
    )


def print_hid_backend_report(
    info: HIDBackendInfo,
) -> None:
    """Print a human-readable HID diagnostic report."""

    print("=== CyberDaemon HID Backend ===")

    print(f"System:                    {info.system}")

    print("\n=== Python HID ===")
    print(f"Python hid available:      {info.python_hid_available}")
    print(f"Python hid path:           {info.python_hid_path}")

    print("\n=== HIDAPI Libraries ===")
    print(f"HIDAPI hidraw available:   {info.hidraw_library_available}")
    print(f"HIDAPI hidraw path:        {info.hidraw_library_path}")
    print(f"Active HIDAPI library:     {info.hidapi_library}")
    print(f"Backend verified:          {info.hidapi_backend_verified}")

    print("\n=== HIDRAW Devices ===")
    print(f"Devices available:         {info.hidraw_devices_available}")
    print(f"Device count:              {info.hidraw_device_count}")

    print("\n=== LD_PRELOAD ===")
    print(f"Active:                    {info.ld_preload_active}")

    if info.ld_preload_entries:
        for entry in info.ld_preload_entries:
            print(f"- {entry}")
    else:
        print("No LD_PRELOAD entries.")

    print("\n=== Diagnostic Notes ===")

    if info.python_hid_available:
        print(
            "Python HID extension is installed. "
            "Its actual native backend has not been verified."
        )
    else:
        print("Python HID extension was not found.")

    if info.hidraw_library_available:
        print(
            "A system HIDAPI hidraw library was found. "
            "This does not prove that Python hid uses it."
        )
    else:
        print("No system HIDAPI hidraw library was found.")

    print(
        "Device access and actual HID communication "
        "must be tested separately."
    )
