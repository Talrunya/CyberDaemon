from collections import deque
from dataclasses import dataclass
import time

from .hid import HS80HID, HIDInterface


BUFFER_SIZE = 64
WRITE_SIZE = 65
READ_TIMEOUT_MS = 1000
LISTENER_TIMEOUT_MS = 100

CMD_SOFTWARE_MODE = bytes([0x01, 0x03, 0x00, 0x02])
CMD_OPEN_WRITE_ENDPOINT = bytes([0x0D, 0x01, 0x02])
HEADSET_ENDPOINT = bytes([0x09])

BRAGI_OUTPUT_REPORT_ID = 0x02
BRAGI_INPUT_REPORT_IDS = (0x01, 0x03)
BRAGI_REPORT_DATA_LENGTH = 63
BRAGI_HIDAPI_REPORT_LENGTH = BRAGI_REPORT_DATA_LENGTH + 1
BRAGI_DEVICE_ADDRESS = 0x00
BRAGI_HEADER_LENGTH = 4


@dataclass
class ReceiverStatus:
    connected: bool = False
    path: str | None = None
    interface: int | None = None


class HS80Receiver:
    """HS80 MAX transport with automatic legacy/modern and single/dual handle support."""

    def __init__(self, hid: HS80HID | None = None):
        self.hid = hid or HS80HID()
        self.interface: HIDInterface | None = None
        self.status = ReceiverStatus()
        self.device = None
        self.listener = None
        self._shared_handle = False
        self._listener_queue: deque[bytes] = deque(maxlen=128)

    def connect(self) -> bool:
        self.disconnect()
        self.hid.discover()
        self.interface = self.hid.vendor_interface()
        if self.interface is None:
            self.status = ReceiverStatus()
            print("[HS80] No accessible vendor HID interface found.")
            for error in self.hid.discovery_errors:
                print("[HS80 HID]", error)
            return False

        try:
            self.device = self.hid.open_device(self.interface.path, nonblocking=False)
        except Exception as exc:
            print(f"[HS80] HID primary handle open failed: {exc}")
            self.device = None
            self.interface = None
            self.status = ReceiverStatus()
            return False

        try:
            self.listener = self.hid.open_device(self.interface.path, nonblocking=False)
            self._shared_handle = False
            print("[HS80] Dual-handle mode enabled.")
        except Exception as exc:
            # Some HIDAPI backends (notably the tested Debian/libusb binding)
            # allow one open handle only. Reuse the primary handle and queue
            # asynchronous reports observed while waiting for command replies.
            self.listener = self.device
            self._shared_handle = True
            print(f"[HS80] Dual handle unavailable; using shared handle: {exc}")

        self.status = ReceiverStatus(
            connected=True,
            path=self.interface.path,
            interface=self.interface.interface,
        )
        print(
            f"[HS80] Connected: {self.status.path} "
            f"(interface {self.status.interface}, "
            f"backend {self.interface.backend}, "
            f"mode {'shared' if self._shared_handle else 'dual'})"
        )
        return True

    def initialize(self) -> bool:
        if self.device is None or not self.connected:
            print("[HS80] Initialize failed: receiver not connected.")
            return False
        print("[HS80] Initializing HS80 MAX...")
        response = self.transfer(HEADSET_ENDPOINT, CMD_SOFTWARE_MODE)
        if response is None:
            print("[HS80] Software mode: no response.")
            return False
        print("[HS80] Software mode response:", response[:8].hex(" "))

        response = self.transfer(HEADSET_ENDPOINT, CMD_OPEN_WRITE_ENDPOINT)
        if response is None:
            print("[HS80] Open write endpoint: no response.")
            return False
        print("[HS80] Open write endpoint response:", response[:8].hex(" "))
        print("[HS80] Initialization complete.")
        return True

    def disconnect(self) -> None:
        if self.listener is not None and not self._shared_handle:
            try:
                self.listener.close()
            except Exception:
                pass
        if self.device is not None:
            try:
                self.device.close()
            except Exception:
                pass
        self.listener = None
        self.device = None
        self.interface = None
        self._shared_handle = False
        self._listener_queue.clear()
        self.status = ReceiverStatus()

    @property
    def connected(self) -> bool:
        return self.status.connected

    @property
    def path(self) -> str | None:
        return self.status.path

    @property
    def interface_number(self) -> int | None:
        return self.status.interface

    @property
    def handle_mode(self) -> str:
        return "shared" if self._shared_handle else "dual"

    def read_listener(self) -> bytes | None:
        if self.listener is None or not self.connected:
            return None
        if self._shared_handle and self._listener_queue:
            return self._listener_queue.popleft()
        try:
            response = self.listener.read(BUFFER_SIZE, LISTENER_TIMEOUT_MS)
            return bytes(response) if response else None
        except Exception as exc:
            print(f"[HS80] Listener read failed: {exc}")
            return None

    def read_firmware(self) -> bytes | None:
        return self.transfer(HEADSET_ENDPOINT, bytes([0x02, 0x13]))

    @staticmethod
    def build_bragi_payload(
        command: int,
        property_id: int | None = None,
        payload: bytes = b"",
        device_address: int = BRAGI_DEVICE_ADDRESS,
    ) -> bytes:
        if not 0 <= command <= 0xFF:
            raise ValueError("Bragi command must fit in one byte.")
        if property_id is not None and not 0 <= property_id <= 0xFFFF:
            raise ValueError("Bragi property ID must fit in two bytes.")
        if not 0 <= device_address <= 0xF7:
            raise ValueError("Bragi device address is out of range.")
        if not isinstance(payload, (bytes, bytearray, memoryview)):
            raise TypeError("Bragi payload must be bytes-like.")

        header = bytes([device_address + 0x08, command])
        if property_id is not None:
            header += bytes([property_id & 0xFF, (property_id >> 8) & 0xFF])
        packet = header + bytes(payload)
        if len(packet) > BRAGI_REPORT_DATA_LENGTH:
            raise ValueError(
                "Bragi command exceeds one HID report; buffer-transfer framing is required."
            )
        return packet

    def bragi_transfer(
        self,
        command: int,
        property_id: int | None = None,
        payload: bytes = b"",
        timeout_ms: int = READ_TIMEOUT_MS,
        device_address: int = BRAGI_DEVICE_ADDRESS,
    ) -> bytes | None:
        if self.device is None or not self.connected:
            print("[HS80 BRAGI] Transfer failed: receiver not connected.")
            return None
        try:
            packet = self.build_bragi_payload(command, property_id, payload, device_address)
        except (TypeError, ValueError) as exc:
            print(f"[HS80 BRAGI] Invalid command: {exc}")
            return None

        report = bytearray(BRAGI_HIDAPI_REPORT_LENGTH)
        report[0] = BRAGI_OUTPUT_REPORT_ID
        report[1:1 + len(packet)] = packet
        try:
            written = self.device.write(report)
            if written <= 0:
                print("[HS80 BRAGI] HID write failed.")
                return None
            response = self.device.read(BRAGI_HIDAPI_REPORT_LENGTH, timeout_ms)
            if not response:
                return None
            data = bytes(response)
            if data[0] not in BRAGI_INPUT_REPORT_IDS:
                print("[HS80 BRAGI] Unexpected input report ID:", f"0x{data[0]:02X}")
                if self._shared_handle:
                    self._listener_queue.append(data)
                return None
            return data
        except Exception as exc:
            print(f"[HS80 BRAGI] HID transfer failed: {exc}")
            return None

    def transfer(self, endpoint: bytes, command: bytes) -> bytes | None:
        if self.device is None or not self.connected:
            return None
        if not endpoint:
            print("[HS80] HID transfer failed: empty endpoint.")
            return None
        if len(command) > WRITE_SIZE - 3:
            print(f"[HS80] HID transfer failed: command too large ({len(command)} bytes).")
            return None

        report = bytearray(WRITE_SIZE)
        report[0] = 0x00
        report[1] = 0x02
        report[2] = endpoint[0]
        report[3:3 + len(command)] = command
        power_command = endpoint == HEADSET_ENDPOINT and command.startswith((
            bytes([0x01, 0x0D, 0x00]),
            bytes([0x01, 0x0E, 0x00]),
        ))

        try:
            if power_command:
                print("[HS80 POWER] HID OUT:", command.hex(" "))
            written = self.device.write(report)
            if written <= 0:
                print("[HS80] HID write failed.")
                return None

            expected_response_id = command[0]
            timeout_ms = READ_TIMEOUT_MS
            deadline = time.monotonic() + timeout_ms / 1000.0
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    if power_command:
                        print("[HS80 POWER] HID IN: <matching response timeout>")
                    return None
                response = self.device.read(BUFFER_SIZE, max(1, int(remaining * 1000)))
                if not response:
                    continue
                data = bytes(response)
                if len(data) < 3:
                    if self._shared_handle:
                        self._listener_queue.append(data)
                    continue
                if data[2] != expected_response_id:
                    if self._shared_handle:
                        self._listener_queue.append(data)
                    continue
                if power_command:
                    print("[HS80 POWER] HID IN:", data.hex(" "))
                return data
        except Exception as exc:
            print(f"[HS80] HID transfer failed: {exc}")
            return None
