from dataclasses import dataclass
import time

from .hid import HS80HID, HIDInterface


BUFFER_SIZE = 64
WRITE_SIZE = 65
READ_TIMEOUT_MS = 1000
LISTENER_TIMEOUT_MS = 100

# HS80 MAX initialization commands
CMD_SOFTWARE_MODE = bytes([0x01, 0x03, 0x00, 0x02])
CMD_OPEN_WRITE_ENDPOINT = bytes([0x0D, 0x01, 0x02])

# Vendor endpoint used by the HS80 MAX receiver/headset
HEADSET_ENDPOINT = bytes([0x09])

# Bragi protocol framing for the HS80 MAX HID interface.
# The device's HID report descriptor advertises:
#   input report  0x01: 63 bytes
#   output report 0x02: 63 bytes
#   input report  0x03: 63 bytes
# HIDAPI includes the report ID as byte 0 of write()/read().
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
    """Communication layer for the HS80 MAX wireless receiver."""

    def __init__(self, hid: HS80HID | None = None):
        self.hid = hid or HS80HID()
        self.interface: HIDInterface | None = None
        self.status = ReceiverStatus()

        # Normal command/response handle.
        self.device = None

        # Separate asynchronous event handle.
        self.listener = None

    def connect(self) -> bool:
        """Discover and open the HS80 MAX vendor HID interface."""
        self.hid.discover()
        self.interface = self.hid.vendor_interface()

        if self.interface is None:
            self.status = ReceiverStatus()
            return False

        try:
            import hid

            self.device = hid.device()
            self.device.open_path(self.interface.path.encode())
            self.device.set_nonblocking(False)

            # Open a second handle for asynchronous reports.  It must point
            # to the same physical HID interface, but it is a separate handle
            # so normal command responses are not consumed by the listener.
            self.listener = hid.device()
            self.listener.open_path(self.interface.path.encode())
            self.listener.set_nonblocking(False)

        except Exception as exc:
            print(f"[HS80] HID open failed: {exc}")

            if self.listener is not None:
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
            self.status = ReceiverStatus()
            return False

        self.status = ReceiverStatus(
            connected=True,
            path=self.interface.path,
            interface=self.interface.interface,
        )

        print(
            f"[HS80] Connected: {self.status.path} "
            f"(interface {self.status.interface})"
        )

        return True

    def initialize(self) -> bool:
        """Initialize HS80 MAX software/write communication mode."""
        if self.device is None or not self.connected:
            print("[HS80] Initialize failed: receiver not connected.")
            return False

        print("[HS80] Initializing HS80 MAX...")

        response = self.transfer(
            HEADSET_ENDPOINT,
            CMD_SOFTWARE_MODE,
        )

        if response is None:
            print("[HS80] Software mode: no response.")
            return False

        print(
            "[HS80] Software mode response:",
            response[:8].hex(" "),
        )

        response = self.transfer(
            HEADSET_ENDPOINT,
            CMD_OPEN_WRITE_ENDPOINT,
        )

        if response is None:
            print("[HS80] Open write endpoint: no response.")
            return False

        print(
            "[HS80] Open write endpoint response:",
            response[:8].hex(" "),
        )

        print("[HS80] Initialization complete.")
        return True

    def disconnect(self) -> None:
        """Close all HID handles."""
        if self.listener is not None:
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

    def read_listener(self) -> bytes | None:
        """Read one asynchronous report without blocking the worker loop."""
        if self.listener is None or not self.connected:
            return None

        try:
            response = self.listener.read(
                BUFFER_SIZE,
                LISTENER_TIMEOUT_MS,
            )

            if not response:
                return None

            return bytes(response)

        except Exception as exc:
            print(f"[HS80] Listener read failed: {exc}")
            return None

    def read_firmware(self) -> bytes | None:
        """Read the HS80 MAX firmware response."""
        return self.transfer(
            HEADSET_ENDPOINT,
            bytes([0x02, 0x13]),
        )

    @staticmethod
    def build_bragi_payload(
        command: int,
        property_id: int | None = None,
        payload: bytes = b"",
        device_address: int = BRAGI_DEVICE_ADDRESS,
    ) -> bytes:
        """
        Build a Bragi protocol v1.0 command payload.

        Corsair's updater uses a two-byte base header for protocol v1.0.
        GET/SET-style commands append the property ID as little-endian
        bytes. Other commands use only the two-byte base header.
        This method only builds the packet; it does not send it.
        """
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
            header += bytes(
                [
                    property_id & 0xFF,
                    (property_id >> 8) & 0xFF,
                ]
            )

        packet = header + bytes(payload)

        if len(packet) > BRAGI_REPORT_DATA_LENGTH:
            raise ValueError(
                "Bragi command exceeds one HID report; "
                "buffer-transfer framing is required."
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
        """
        Send one Bragi v1.0 HID command and return its raw response.

        This is a low-level transport primitive only. It deliberately does
        not implement firmware buffer writes or APPLY_FIRMWARE_EXTENDED.
        No firmware is flashed by this method unless a caller explicitly
        sends a separate, verified update command (not implemented here).
        """
        if self.device is None or not self.connected:
            print("[HS80 BRAGI] Transfer failed: receiver not connected.")
            return None

        try:
            packet = self.build_bragi_payload(
                command=command,
                property_id=property_id,
                payload=payload,
                device_address=device_address,
            )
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

            response = self.device.read(
                BRAGI_HIDAPI_REPORT_LENGTH,
                timeout_ms,
            )

            if not response:
                return None

            data = bytes(response)
            report_id = data[0]

            if report_id not in BRAGI_INPUT_REPORT_IDS:
                print(
                    "[HS80 BRAGI] Unexpected input report ID:",
                    f"0x{report_id:02X}",
                    "data:",
                    data.hex(" "),
                )
                return None

            return data

        except Exception as exc:
            print(f"[HS80 BRAGI] HID transfer failed: {exc}")
            return None

    def transfer(
        self,
        endpoint: bytes,
        command: bytes,
    ) -> bytes | None:
        """Send one raw HS80 MAX vendor command and return its response."""
        if self.device is None or not self.connected:
            return None

        if not endpoint:
            print("[HS80] HID transfer failed: empty endpoint.")
            return None

        if len(command) > WRITE_SIZE - 3:
            print(
                "[HS80] HID transfer failed: command too large "
                f"({len(command)} bytes)."
            )
            return None

        report = bytearray(WRITE_SIZE)
        report[0] = 0x00
        report[1] = 0x02
        report[2] = endpoint[0]
        report[3:3 + len(command)] = command

        # Routine status polling is intentionally kept out of the terminal.
        # Power-management commands remain visible so we can debug the
        # auto-power-off feature without flooding the console.
        power_command = (
            endpoint == HEADSET_ENDPOINT
            and command.startswith((
                bytes([0x01, 0x0D, 0x00]),
                bytes([0x01, 0x0E, 0x00]),
            ))
        )

        try:
            if power_command:
                print(
                    "[HS80 POWER] HID OUT:",
                    command.hex(" "),
                )

            written = self.device.write(report)
            if written <= 0:
                print("[HS80] HID write failed.")
                return None

            # A HID input report is not necessarily the response to the
            # command we just sent. The device also emits asynchronous status
            # reports (for example report 0x12). Ignore those and wait for a
            # response whose command identifier matches command[0].
            expected_response_id = command[0]
            deadline = time.monotonic() + (READ_TIMEOUT_MS / 1000.0)

            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    if power_command:
                        print("[HS80 POWER] HID IN: <matching response timeout>")
                    return None

                response = self.device.read(
                    BUFFER_SIZE,
                    max(1, int(remaining * 1000)),
                )

                if not response:
                    if power_command:
                        print("[HS80 POWER] HID IN: <no matching response>")
                    return None

                data = bytes(response)

                if len(data) < 3:
                    continue

                response_id = data[2]

                if response_id != expected_response_id:
                    # Unrelated/asynchronous report; do not pass it to the
                    # caller as if it were the command response.
                    continue

                if power_command:
                    print(
                        "[HS80 POWER] HID IN:",
                        data.hex(" "),
                    )

                return data

        except Exception as exc:
            print(f"[HS80] HID transfer failed: {exc}")
            return None
