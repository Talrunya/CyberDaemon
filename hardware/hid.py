from dataclasses import dataclass
from pathlib import Path
import re


VENDOR_ID = 0x1B1C
RECEIVER_PRODUCT_ID = 0x0A97

INPUT_INTERFACE = 3
VENDOR_INTERFACE = 4


@dataclass
class HIDInterface:
    path: str
    interface: int | None
    vendor_id: int
    product_id: int


class HS80HID:
    """Portable HS80 MAX HID discovery."""

    def __init__(self):
        self.interfaces: list[HIDInterface] = []

    def discover(self) -> list[HIDInterface]:
        """Use native HIDAPI paths on Debian and sysfs paths on Arch."""
        self.interfaces.clear()

        identifiers = set()
        try:
            for line in Path("/etc/os-release").read_text(
                encoding="utf-8"
            ).splitlines():
                if "=" not in line:
                    continue
                key, value = line.split("=", 1)
                if key in ("ID", "ID_LIKE"):
                    identifiers.update(
                        value.strip().strip(chr(34)).strip(chr(39)).lower().split()
                    )
        except OSError:
            pass

        debian_family = bool(identifiers.intersection({
            "debian", "ubuntu", "linuxmint", "pop",
            "neon", "elementary", "zorin"
        }))

        if debian_family:
            self._discover_hidapi()
        else:
            self._discover_sysfs()

        for device in self.interfaces:
            print(
                "[HS80 HID] Interface:",
                device.interface,
                "Path:",
                device.path,
            )

        return self.interfaces

    def _discover_hidapi(self) -> None:
        """Discover devices using the native path returned by HIDAPI."""
        try:
            import hid

            devices = hid.enumerate(VENDOR_ID, RECEIVER_PRODUCT_ID)

            for info in devices:
                raw_path = info.get("path")
                if not raw_path:
                    continue

                device_path = (
                    raw_path.decode("utf-8", errors="surrogateescape")
                    if isinstance(raw_path, bytes)
                    else str(raw_path)
                )

                interface = info.get("interface_number")
                if interface is None:
                    interface = info.get("interface")

                try:
                    interface = int(interface)
                    vendor = int(info.get("vendor_id", VENDOR_ID))
                    product = int(info.get("product_id", RECEIVER_PRODUCT_ID))
                except (TypeError, ValueError):
                    continue

                if vendor != VENDOR_ID or product != RECEIVER_PRODUCT_ID:
                    continue

                self.interfaces.append(
                    HIDInterface(
                        path=device_path,
                        interface=interface,
                        vendor_id=vendor,
                        product_id=product,
                    )
                )

        except Exception as exc:
            print("[HS80 HID] HIDAPI discovery failed:", exc)

    def _discover_sysfs(self) -> None:
        """Keep the established Arch/CachyOS discovery unchanged."""
        for hidraw in sorted(Path("/sys/class/hidraw").glob("hidraw*")):
            uevent = hidraw / "device" / "uevent"
            if not uevent.exists():
                continue

            data = self._read_uevent(uevent)
            vendor, product = self._parse_hid_id(data.get("HID_ID"))

            if vendor != VENDOR_ID or product != RECEIVER_PRODUCT_ID:
                continue

            interface = self._parse_interface(data.get("HID_PHYS"))

            self.interfaces.append(
                HIDInterface(
                    path=f"/dev/{hidraw.name}",
                    interface=interface,
                    vendor_id=vendor,
                    product_id=product,
                )
            )

    def input_interface(self) -> HIDInterface | None:
        return self._find_interface(INPUT_INTERFACE)

    def vendor_interface(self) -> HIDInterface | None:
        return self._find_interface(VENDOR_INTERFACE)

    def _find_interface(
        self,
        interface_number: int,
    ) -> HIDInterface | None:

        for device in self.interfaces:
            if device.interface == interface_number:
                return device

        return None

    @staticmethod
    def _read_uevent(path: Path) -> dict[str, str]:
        result = {}

        try:
            for line in path.read_text(
                errors="ignore"
            ).splitlines():

                if "=" not in line:
                    continue

                key, value = line.split("=", 1)
                result[key] = value

        except OSError:
            pass

        return result

    @staticmethod
    def _parse_hid_id(
        value: str | None,
    ) -> tuple[int | None, int | None]:

        if not value:
            return None, None

        match = re.match(
            r"^[0-9A-Fa-f]+:([0-9A-Fa-f]{8}):([0-9A-Fa-f]{8})$",
            value,
        )

        if not match:
            return None, None

        try:
            vendor = int(match.group(1), 16)
            product = int(match.group(2), 16)

            return vendor, product

        except ValueError:
            return None, None

    @staticmethod
    def _parse_interface(
        value: str | None,
    ) -> int | None:

        if not value:
            return None

        match = re.search(r"/input(\d+)$", value)

        if not match:
            return None

        try:
            return int(match.group(1))

        except ValueError:
            return None