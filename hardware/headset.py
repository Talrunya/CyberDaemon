
from dataclasses import dataclass

from .receiver import HS80Receiver


HEADSET_ENDPOINT = bytes([0x09])

CMD_GET_FIRMWARE = bytes([0x02, 0x13])
CMD_GET_BATTERY = bytes([0x02, 0x0F])
CMD_GET_MICROPHONE = bytes([0x02, 0xA6])

CMD_OPEN_RGB_ENDPOINT = bytes([0x0D, 0x00, 0x22])
CMD_WRITE_RGB = bytes([0x06, 0x00])

CMD_SIDETONE_MODE = bytes([0x01, 0x46, 0x00])
CMD_SIDETONE = bytes([0x01, 0x47, 0x00])

CMD_SLEEP_MODE = bytes([0x01, 0x0D, 0x00])
CMD_SLEEP = bytes([0x01, 0x0E, 0x00])

RGB_DATA_TYPE = bytes([0x12, 0x00])


@dataclass
class HeadsetStatus:
    battery: int | None = None
    microphone_muted: bool | None = None
    firmware: str | None = None


class HS80Headset:
    def __init__(self, receiver):
        self.receiver = receiver
        self.status = HeadsetStatus()

        # Battery values from the HS80 MAX can occasionally be corrupted by
        # stale/asynchronous HID reports. Only accept a new value after
        # three identical valid readings.
        self._battery_valid_count = 0
        self._battery_pending = None

    def check_presence(self) -> bool:
        """Check headset presence without using the cached battery value.

        This method deliberately performs a fresh battery request. A missing
        or invalid response must not be interpreted as a successful presence
        check just because a previous battery value is still cached.
        """
        response = self.receiver.transfer(
            HEADSET_ENDPOINT,
            CMD_GET_BATTERY,
        )

        if response is None or len(response) < 6:
            return False

        if response[2] != 0x02 or response[3] != 0x00:
            return False

        raw = response[4] | (response[5] << 8)

        # A zero or out-of-range value is not accepted as proof of presence.
        if raw == 0 or raw > 1000:
            return False

        return True

    def get_firmware(self):
        response = self.receiver.transfer(
            HEADSET_ENDPOINT,
            CMD_GET_FIRMWARE,
        )

        if response is None or len(response) < 8:
            return self.status.firmware

        # The HS80 MAX firmware response uses the following layout:
        #
        #   01 01 02 00 <major> <minor> <patch-low> <patch-high> ...
        #
        # The patch number is a 16-bit little-endian value. For example,
        # 0F 01 represents 271, not 15 followed by a signature byte.
        if response[2] != 0x02 or response[3] != 0x00:
            print(
                "[HS80] Invalid firmware response "
                "(not a firmware packet; keeping previous value)."
            )
            return self.status.firmware

        major = response[4]
        minor = response[5]
        patch = int.from_bytes(response[6:8], "little")

        # Reject implausible values so unrelated asynchronous HID reports
        # cannot replace a previously verified firmware version.
        if major > 9 or minor > 99 or patch > 999:
            print(
                "[HS80] Invalid firmware values: "
                f"{major}.{minor}.{patch} "
                "(keeping previous value)."
            )
            return self.status.firmware

        firmware = f"{major}.{minor}.{patch}"

        # Do not allow the all-zero value to replace a known good version.
        if firmware == "0.0.0":
            print(
                "[HS80] Invalid firmware response: 0.0.0 "
                "(keeping previous value)."
            )
            return self.status.firmware

        self.status.firmware = firmware
        return firmware

    def get_battery(self):
        response = self.receiver.transfer(
            HEADSET_ENDPOINT,
            CMD_GET_BATTERY,
        )

        if response is None or len(response) < 6:
            return self.status.battery

        # A valid battery packet uses response identifier 0x02.
        # The receiver can otherwise hand us a stale response from another
        # command (for example an RGB response with identifier 0x06).
        if response[2] != 0x02 or response[3] != 0x00:
            print(
                "[HS80] Invalid battery packet "
                f"(response id 0x{response[2]:02x}; keeping previous value)."
            )
            return self.status.battery

        raw = response[4] | (response[5] << 8)

        # HS80 MAX occasionally returns zero/stale data.
        # Never overwrite the last valid value with 0.
        if raw == 0:
            print(
                "[HS80] Battery response is 0 "
                "(keeping previous value)."
            )

            self._battery_valid_count = 0
            self._battery_pending = None

            return self.status.battery

        # Battery is represented as value * 10.
        # Anything above 1000 would be outside the valid 0..100% range
        # and is therefore a corrupted/non-battery response.
        if raw > 1000:
            print(
                "[HS80] Invalid battery raw value:",
                raw,
                "(keeping previous value).",
            )

            self._battery_valid_count = 0
            self._battery_pending = None

            return self.status.battery

        battery = min(
            100,
            max(0, raw // 10),
        )

        # Require THREE IDENTICAL valid readings.
        # The previous implementation counted three readings even when they
        # were different (e.g. 63 -> 100 -> 63), which still allowed glitches.
        if battery != self._battery_pending:
            self._battery_pending = battery
            self._battery_valid_count = 1
            return self.status.battery

        self._battery_valid_count += 1

        if self._battery_valid_count < 3:
            return self.status.battery

        self.status.battery = battery

        self._battery_valid_count = 0
        self._battery_pending = None

        return self.status.battery

    def get_microphone_status(self):
        response = self.receiver.transfer(
            HEADSET_ENDPOINT,
            CMD_GET_MICROPHONE,
        )

        if response is None or len(response) < 5:
            return None

        muted = response[4] != 0

        self.status.microphone_muted = muted

        return muted

    def initialize_rgb(self):
        response = self.receiver.transfer(
            HEADSET_ENDPOINT,
            CMD_OPEN_RGB_ENDPOINT,
        )

        if response is None:
            print("[HS80 RGB] Failed to open RGB endpoint.")
            return False

        print(
            "[HS80 RGB] RGB endpoint opened: "
            + response[:8].hex(" ")
        )

        return True

    def set_rgb_static(
        self,
        red: int,
        green: int,
        blue: int,
        brightness: int = 100,
        microphone_color=None,
    ):
        """Set HS80 MAX earcup and microphone RGB zones independently.

        The HS80 MAX color packet contains two three-byte zones:
            zone 1: earcup/logo RGB
            zone 2: microphone RGB
            bytes 6..7: reserved

        ``microphone_color`` is an optional (R, G, B) tuple. When omitted,
        the previous behavior is preserved and both zones use the same color.
        The common brightness setting is applied to both zones.
        """

        red = max(0, min(255, int(red)))
        green = max(0, min(255, int(green)))
        blue = max(0, min(255, int(blue)))

        if microphone_color is None:
            mic_red, mic_green, mic_blue = red, green, blue
        else:
            try:
                mic_red, mic_green, mic_blue = microphone_color
            except (TypeError, ValueError):
                print("[HS80 RGB] Invalid microphone color; using earcup color.")
                mic_red, mic_green, mic_blue = red, green, blue

            mic_red = max(0, min(255, int(mic_red)))
            mic_green = max(0, min(255, int(mic_green)))
            mic_blue = max(0, min(255, int(mic_blue)))

        brightness = max(0, min(100, int(brightness)))
        scale = brightness / 100.0

        red = int(red * scale)
        green = int(green * scale)
        blue = int(blue * scale)
        mic_red = int(mic_red * scale)
        mic_green = int(mic_green * scale)
        mic_blue = int(mic_blue * scale)

        color_data = bytes([
            red, green, blue,
            mic_red, mic_green, mic_blue,
            0x00, 0x00,
        ])

        # OpenLinkHub:
        #   uint16 length
        #   2 bytes padding/header
        #   12 00 data type
        #   8 bytes color data
        payload = bytearray()

        payload += bytes([0x08, 0x00])
        payload += bytes([0x00, 0x00])
        payload += RGB_DATA_TYPE
        payload += color_data

        command = CMD_WRITE_RGB + bytes(payload)

        response = self.receiver.transfer(
            HEADSET_ENDPOINT,
            command,
        )

        if response is None:
            print("[HS80 RGB] RGB write failed.")
            return False

        return True

    def set_sidetone(self, percent: int) -> bool:
        """Set HS80 MAX hardware sidetone level."""

        percent = max(0, min(100, int(percent)))

        if percent == 0:
            # Sidetone OFF
            response = self.receiver.transfer(
                HEADSET_ENDPOINT,
                CMD_SIDETONE_MODE + bytes([0x01]),
            )

            return response is not None

        # Sidetone ON
        response = self.receiver.transfer(
            HEADSET_ENDPOINT,
            CMD_SIDETONE_MODE + bytes([0x00]),
        )

        if response is None:
            return False

        # HS80 MAX: value = percent * 10, uint16 little-endian
        value = percent * 10

        response = self.receiver.transfer(
            HEADSET_ENDPOINT,
            CMD_SIDETONE + value.to_bytes(2, "little"),
        )

        return response is not None

    def set_auto_power_off(self, enabled: bool) -> bool:
        """Enable or disable HS80 MAX automatic power-off.

        The HS80 MAX can reject the first mode command with status 0x03.
        Repeat the same command once for both ENABLED and DISABLED; accept
        the change only after the firmware returns status 0x00.
        """

        enabled = bool(enabled)
        value = 0x01 if enabled else 0x00
        command = bytes([0x01, 0x0D, 0x00, value])

        # Both mode transitions get one retry. In particular, ENABLED must
        # not fail permanently on the first status 0x03 response.
        attempts = 2

        for attempt in range(1, attempts + 1):
            response = self.receiver.transfer(
                HEADSET_ENDPOINT,
                command,
            )

            if response is None or len(response) < 4:
                action = "enable" if enabled else "disable"
                print(
                    "[HS80 SLEEP] Failed to "
                    f"{action} automatic power-off: no valid response."
                )
                if attempt < attempts:
                    print(
                        "[HS80 SLEEP] Retrying auto power-off "
                        f"{action} command."
                    )
                    continue
                return False

            status = response[3]
            if status == 0x00:
                state = "enabled" if enabled else "disabled"
                print(
                    "[HS80 SLEEP] Auto power-off "
                    f"{state}."
                )
                return True

            action = "enable" if enabled else "disable"
            print(
                "[HS80 SLEEP] Firmware rejected auto power-off "
                f"{action} "
                f"(status 0x{status:02x}, attempt {attempt}/{attempts})."
            )

            if attempt < attempts:
                print(
                    "[HS80 SLEEP] Retrying auto power-off "
                    f"{action} command."
                )

        return False

    def clear_sleep_timer(self) -> bool:
        """Clear the HS80 MAX hardware sleep timer and verify its status."""

        response = self.receiver.transfer(
            HEADSET_ENDPOINT,
            CMD_SLEEP + (0).to_bytes(4, "little"),
        )

        if response is None or len(response) < 4:
            print("[HS80 SLEEP] Failed to clear timer: no valid response.")
            return False

        status = response[3]
        if status != 0x00:
            print(
                "[HS80 SLEEP] Firmware rejected timer clear "
                f"(status 0x{status:02x})."
            )
            return False

        print("[HS80 SLEEP] Hardware timer cleared.")
        return True

    def set_sleep_timer(self, minutes: int) -> bool:
        """Set HS80 MAX automatic power-off timeout."""

        allowed = (1, 5, 10, 15, 30, 60, 300)
        minutes = int(minutes)

        if minutes not in allowed:
            print(
                f"[HS80 SLEEP] Unsupported timeout: {minutes} min"
            )
            return False

        milliseconds = minutes * 60 * 1000

        response = self.receiver.transfer(
            HEADSET_ENDPOINT,
            bytes([
                0x01,
                0x0E,
                0x00,
            ]) + milliseconds.to_bytes(
                4,
                "little",
            ),
        )

        if response is None:
            print(
                "[HS80 SLEEP] Failed to set timeout: "
                f"{minutes} min"
            )
            return False

        if len(response) < 4:
            print(
                "[HS80 SLEEP] Invalid timer response: "
                + response.hex(" ")
            )
            return False

        status = response[3]

        if status != 0x00:
            print(
                "[HS80 SLEEP] Firmware rejected timer "
                f"({minutes} min, status 0x{status:02x})."
            )
            return False

        print(
            "[HS80 SLEEP] Auto power-off timeout: "
            f"{minutes} min"
        )
        return True

    def read_status(
        self,
        include_firmware: bool = False,
        include_microphone: bool = True,
    ):
        # IMPORTANT:
        # The previous code read firmware on every status poll even when
        # include_firmware=False. That created unnecessary HID traffic and
        # allowed unrelated/stale reports to be interpreted as firmware.
        if include_firmware:
            self.get_firmware()

        self.get_battery()

        if include_microphone:
            self.get_microphone_status()

        return self.status
