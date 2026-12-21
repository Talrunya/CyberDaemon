from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import webbrowser
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any


CORSAIR_FIRMWARE_URL = "https://www.corsair.com/firmware-updater"

CORSAIR_API_URL = (
    "https://www.corsair.com/"
    "firmware-storage/firmware/public/"
)

HS80_MAX_RECEIVER_ID = (
    "hs80-max-wireless-receiver_1b1c_0a97"
)
HS80_MAX_HEADSET_ID = (
    "hs80-max-wireless_1b1c_0a96"
)

# Version/package metadata confirmed from the Corsair Web Updater.
HS80_MAX_RECEIVER_FW_URL = (
    CORSAIR_API_URL
    + "fw/"
    + HS80_MAX_RECEIVER_ID
    + ".json"
)

# Device/Bragi capability profile.
HS80_MAX_RECEIVER_DEVICE_URL = (
    CORSAIR_API_URL
    + "manifests/"
    + HS80_MAX_RECEIVER_ID
    + "_manifest.json"
)

HS80_MAX_HEADSET_FW_URL = (
    CORSAIR_API_URL
    + "fw/"
    + HS80_MAX_HEADSET_ID
    + ".json"
)

HS80_MAX_HEADSET_DEVICE_URL = (
    CORSAIR_API_URL
    + "manifests/"
    + HS80_MAX_HEADSET_ID
    + "_manifest.json"
)

# Automatic update checks are intentionally infrequent.
AUTO_CHECK_INTERVAL_HOURS = 12
AUTO_CHECK_STATE_FILE = (
    Path.home()
    / ".config"
    / "CyberDaemon"
    / "firmware_check.json"
)


@dataclass
class FirmwareInfo:
    """Firmware information for one HS80 MAX component."""

    current: str | None = None
    latest: str | None = None
    update_available: bool = False
    status: str = "NOT CHECKED"
    error: str | None = None


class FirmwareManager:
    """
    Firmware/update coordinator for CyberDaemon.

    The manager deliberately does NOT flash firmware yet.
    It provides:
      - headset current firmware
      - receiver current firmware
      - version comparison helpers
      - safe access to Corsair's official web updater

    The official headset package can be downloaded and integrity-checked
    in memory. Firmware flashing remains deliberately unimplemented.
    """

    def __init__(
        self,
        receiver=None,
        headset=None,
    ):
        self.receiver = receiver
        self.headset = headset

        self.headset_info = FirmwareInfo()
        self.receiver_info = FirmwareInfo()

        self._last_auto_check = self._load_last_auto_check()
        self._last_notified_headset_latest = None
        self._last_notified_receiver_latest = None

    def known_latest_versions(self):
        """Return the latest firmware versions advertised by Corsair."""

        return {
            "headset": self.get_latest_headset_firmware(),
            "receiver": self.get_latest_receiver_firmware(),
        }

    # =========================================================
    # CORSAIR METADATA
    # =========================================================

    @staticmethod
    def _fetch_json(
        url: str,
        timeout: float = 8.0,
    ):
        """Fetch a public Corsair firmware JSON document."""

        from urllib.request import Request, urlopen

        request = Request(
            url,
            headers={
                "User-Agent": (
                    "CyberDaemon/1.0 "
                    "(HS80 MAX Firmware Check)"
                ),
                "Referer": (
                    "https://www.corsair.com/"
                    "firmware-updater/index.html"
                ),
                "Accept": "application/json",
            },
        )

        with urlopen(
            request,
            timeout=timeout,
        ) as response:
            return json.loads(
                response.read().decode("utf-8")
            )

    def get_latest_receiver_firmware(
        self,
    ) -> str | None:
        """Read the receiver latest version from Corsair's package JSON."""

        try:
            data = self._fetch_json(
                HS80_MAX_RECEIVER_FW_URL
            )

            package = (
                data
                .get("packages", {})
                .get("hs80_max_wireless_dongle")
            )

            if not isinstance(package, dict):
                raise ValueError(
                    "HS80 MAX receiver package missing "
                    "in Corsair firmware JSON."
                )

            version = (
                package
                .get("provides", {})
                .get("application")
            )

            if not isinstance(version, str):
                raise ValueError(
                    "Receiver application version missing "
                    "from Corsair firmware JSON."
                )

            version = version.strip()

            if self._parse_version(version) is None:
                raise ValueError(
                    f"Invalid receiver firmware version: {version}"
                )

            self.receiver_info.latest = version
            self.receiver_info.error = None
            self.receiver_info.status = "LATEST READ"

            return version

        except Exception as exc:
            self.receiver_info.error = str(exc)
            self.receiver_info.status = "LATEST READ FAILED"

            print(
                "[CyberDaemon Firmware] "
                "Receiver metadata read failed:",
                exc,
            )

            return None

    def get_receiver_package_metadata(
        self,
    ):
        """Return the receiver package metadata from Corsair."""

        try:
            data = self._fetch_json(
                HS80_MAX_RECEIVER_FW_URL
            )

            package = (
                data
                .get("packages", {})
                .get("hs80_max_wireless_dongle")
            )

            if not isinstance(package, dict):
                return None

            provides = package.get(
                "provides",
                {}
            )

            return {
                "version": provides.get(
                    "application"
                ),
                "release_date": package.get(
                    "release-date"
                ),
                "source": package.get(
                    "source"
                ),
                "integrity": package.get(
                    "integrity"
                ),
                "fw_config_url": (
                    HS80_MAX_RECEIVER_DEVICE_URL
                ),
            }

        except Exception as exc:
            print(
                "[CyberDaemon Firmware] "
                "Receiver package metadata failed:",
                exc,
            )
            return None

    def get_latest_headset_firmware(
        self,
    ) -> str | None:
        """Read the headset latest version from Corsair's package JSON."""

        try:
            data = self._fetch_json(
                HS80_MAX_HEADSET_FW_URL
            )

            package = (
                data
                .get("packages", {})
                .get("hs80_max_wireless")
            )

            if not isinstance(package, dict):
                raise ValueError(
                    "HS80 MAX headset package missing "
                    "in Corsair firmware JSON."
                )

            version = (
                package
                .get("provides", {})
                .get("application")
            )

            if not isinstance(version, str):
                raise ValueError(
                    "Headset application version missing "
                    "from Corsair firmware JSON."
                )

            version = version.strip()

            if self._parse_version(version) is None:
                raise ValueError(
                    f"Invalid headset firmware version: {version}"
                )

            self.headset_info.latest = version
            self.headset_info.error = None
            self.headset_info.status = "LATEST READ"
            return version

        except Exception as exc:
            self.headset_info.error = str(exc)
            self.headset_info.status = "LATEST READ FAILED"
            print(
                "[CyberDaemon Firmware] "
                "Headset metadata read failed:",
                exc,
            )
            return None

    def get_headset_package_metadata(
        self,
    ) -> dict[str, Any] | None:
        """Return the headset package metadata advertised by Corsair."""

        try:
            data = self._fetch_json(
                HS80_MAX_HEADSET_FW_URL
            )
            package = (
                data
                .get("packages", {})
                .get("hs80_max_wireless")
            )

            if not isinstance(package, dict):
                raise ValueError(
                    "HS80 MAX headset package missing "
                    "in Corsair firmware JSON."
                )

            provides = package.get("provides", {})
            if not isinstance(provides, dict):
                raise ValueError("Invalid headset package version metadata.")

            return {
                "version": provides.get("application"),
                "release_date": package.get("release-date"),
                "source": package.get("source"),
                "integrity": package.get("integrity"),
                "fw_config_url": HS80_MAX_HEADSET_DEVICE_URL,
            }

        except Exception as exc:
            self.headset_info.error = str(exc)
            print(
                "[CyberDaemon Firmware] "
                "Headset package metadata failed:",
                exc,
            )
            return None

    @staticmethod
    def _verify_sha512_sri(
        content: bytes,
        integrity: str,
    ) -> bool:
        """Verify bytes against a SHA-512 Subresource Integrity value."""

        if not isinstance(integrity, str):
            return False

        algorithm, separator, expected = integrity.partition("-")
        if not separator or algorithm.lower() != "sha512" or not expected:
            return False

        try:
            expected_bytes = base64.b64decode(
                expected,
                validate=True,
            )
        except (ValueError, base64.binascii.Error):
            return False

        actual_bytes = hashlib.sha512(content).digest()
        return actual_bytes == expected_bytes

    @staticmethod
    def _download_bytes(
        url: str,
        timeout: float = 30.0,
    ) -> bytes:
        """Download a firmware package without writing it to disk."""

        from urllib.request import Request, urlopen

        request = Request(
            url,
            headers={
                "User-Agent": "CyberDaemon/1.0 (HS80 MAX Firmware Check)",
                "Referer": "https://www.corsair.com/firmware-updater/index.html",
                "Accept": "application/zip, application/octet-stream",
            },
        )
        with urlopen(request, timeout=timeout) as response:
            return response.read()

    def download_and_validate_headset_package(
        self,
    ) -> dict[str, Any] | None:
        """Download and validate Corsair's headset ZIP and its firmware BIN.

        This method only downloads data into memory. It does not send any
        command to the headset or receiver and cannot start a flash operation.
        """

        metadata = self.get_headset_package_metadata()
        if not metadata:
            return None

        source = metadata.get("source")
        if not isinstance(source, str) or not source or "/" in source or "\\" in source:
            self.headset_info.error = "Invalid headset firmware package filename."
            return None

        zip_integrity = metadata.get("integrity")
        if not isinstance(zip_integrity, str):
            self.headset_info.error = "Headset ZIP integrity value is missing."
            return None

        try:
            package_url = CORSAIR_API_URL + "fw/" + source
            archive_bytes = self._download_bytes(package_url)

            if not self._verify_sha512_sri(archive_bytes, zip_integrity):
                raise ValueError("Headset firmware ZIP SHA-512 validation failed.")

            with zipfile.ZipFile(io.BytesIO(archive_bytes), "r") as archive:
                names = archive.namelist()
                json_names = [
                    name for name in names
                    if name.lower().endswith(".json")
                    and "/" not in name
                    and "\\" not in name
                ]

                matched = None
                for json_name in json_names:
                    try:
                        entry = json.loads(archive.read(json_name).decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        continue

                    firmware = entry.get("firmware", {})
                    device_id = firmware.get("device-id", {})
                    vid = str(device_id.get("vid", "")).lower().removeprefix("0x")
                    pid = str(device_id.get("pid", "")).lower().removeprefix("0x")
                    if vid.zfill(4) == "1b1c" and pid.zfill(4) == "0a96":
                        matched = (json_name, firmware)
                        break

                if matched is None:
                    raise ValueError(
                        "Firmware ZIP does not contain the HS80 MAX headset device ID."
                    )

                manifest_name, firmware = matched
                if firmware.get("protocol") != "bragi":
                    raise ValueError("Unsupported headset firmware protocol in package.")

                binary_name = firmware.get("source")
                binary_integrity = firmware.get("integrity")
                package_version = (
                    firmware.get("provides", {}).get("application")
                )

                if (
                    not isinstance(binary_name, str)
                    or not binary_name
                    or "/" in binary_name
                    or "\\" in binary_name
                ):
                    raise ValueError("Invalid firmware binary filename in package.")

                if not isinstance(binary_integrity, str):
                    raise ValueError("Firmware binary SHA-512 value is missing.")

                if package_version != metadata.get("version"):
                    raise ValueError(
                        "Headset firmware version does not match Corsair metadata."
                    )

                if binary_name not in names:
                    raise ValueError("Firmware binary is missing from the ZIP archive.")

                firmware_bytes = archive.read(binary_name)
                if not self._verify_sha512_sri(
                    firmware_bytes,
                    binary_integrity,
                ):
                    raise ValueError("Headset firmware BIN SHA-512 validation failed.")

            self.headset_info.error = None
            return {
                **metadata,
                "package_url": package_url,
                "manifest_name": manifest_name,
                "firmware_filename": binary_name,
                "firmware_bytes": firmware_bytes,
                "validated": True,
            }

        except Exception as exc:
            self.headset_info.error = str(exc)
            print(
                "[CyberDaemon Firmware] "
                "Headset firmware package validation failed:",
                exc,
            )
            return None

    # =========================================================
    # AUTOMATIC CHECK STATE
    # =========================================================

    @staticmethod
    def _load_last_auto_check():
        try:
            data = AUTO_CHECK_STATE_FILE.read_text(
                encoding="utf-8"
            )
            import json
            value = json.loads(data)
            return float(value.get("last_check", 0))
        except Exception:
            return 0.0

    def _save_last_auto_check(self, timestamp):
        try:
            AUTO_CHECK_STATE_FILE.parent.mkdir(
                parents=True,
                exist_ok=True,
            )
            import json
            AUTO_CHECK_STATE_FILE.write_text(
                json.dumps(
                    {"last_check": float(timestamp)}
                ),
                encoding="utf-8",
            )
        except Exception:
            # A failed local timestamp write must never affect headset control.
            pass

    def automatic_check_due(self, now=None) -> bool:
        """Return whether the 12-hour automatic firmware check is due."""

        import time

        if now is None:
            now = time.time()

        return (
            float(now) - self._last_auto_check
            >= AUTO_CHECK_INTERVAL_HOURS * 60 * 60
        )

    def mark_automatic_check(self, now=None):
        """Remember a successful automatic check attempt timestamp."""

        import time

        if now is None:
            now = time.time()

        self._last_auto_check = float(now)
        self._save_last_auto_check(now)

    def get_new_update_notifications(self):
        """Return one-time notifications for newly discovered versions."""

        notifications = []

        headset_latest = self.headset_info.latest
        if (
            headset_latest
            and headset_latest != self._last_notified_headset_latest
            and self.headset_info.update_available
        ):
            notifications.append(
                (
                    "HEADSET",
                    headset_latest,
                )
            )
            self._last_notified_headset_latest = headset_latest

        receiver_latest = self.receiver_info.latest
        if (
            receiver_latest
            and receiver_latest != self._last_notified_receiver_latest
            and self.receiver_info.update_available
        ):
            notifications.append(
                (
                    "WIRELESS RECEIVER",
                    receiver_latest,
                )
            )
            self._last_notified_receiver_latest = receiver_latest

        return notifications

    # =========================================================
    # VERSION HELPERS
    # =========================================================

    @staticmethod
    def _parse_version(
        value: str | None,
    ) -> tuple[int, int, int] | None:
        if not value:
            return None

        match = re.fullmatch(
            r"\s*(\d+)\.(\d+)\.(\d+)\s*",
            str(value),
        )

        if not match:
            return None

        return tuple(
            int(part)
            for part in match.groups()
        )

    @classmethod
    def compare_versions(
        cls,
        current: str | None,
        latest: str | None,
    ) -> int | None:
        """
        Compare two semantic firmware versions.

        Returns:
            -1 current < latest
             0 current == latest
             1 current > latest
            None when either version is invalid/missing.
        """

        current_version = cls._parse_version(
            current
        )
        latest_version = cls._parse_version(
            latest
        )

        if (
            current_version is None
            or latest_version is None
        ):
            return None

        if current_version < latest_version:
            return -1

        if current_version > latest_version:
            return 1

        return 0

    # =========================================================
    # CURRENT VERSIONS
    # =========================================================

    @staticmethod
    def _parse_bragi_firmware_response(
        response: bytes | bytearray | None,
        expected_child_id: int,
    ) -> str | None:
        """Parse a confirmed HS80 MAX Bragi GET firmware-version response.

        Response layout:
            [0] report ID (0x01)
            [1] child ID
            [2] command (GET = 0x02)
            [3] status (0x00 = success)
            [4] major
            [5] minor
            [6:8] patch, little-endian 16-bit
        """
        if not isinstance(response, (bytes, bytearray)) or len(response) < 8:
            return None

        if response[0] != 0x01:
            return None
        if response[1] != expected_child_id:
            return None
        if response[2] != 0x02 or response[3] != 0x00:
            return None

        major = response[4]
        minor = response[5]
        patch = response[6] | (response[7] << 8)
        return f"{major}.{minor}.{patch}"

    def read_headset_version(self) -> str | None:
        """Read headset firmware through the receiver's Bragi subdevice."""
        if self.receiver is None:
            self.headset_info.error = "Wireless receiver is not connected."
            self.headset_info.status = "READ FAILED"
            return None

        try:
            response = self.receiver.bragi_transfer(
                0x02,
                0x0013,
                device_address=1,
            )
            version = self._parse_bragi_firmware_response(
                response,
                expected_child_id=1,
            )
            if version is None:
                raise ValueError(
                    "No valid headset firmware response received from Bragi subdevice 1."
                )

        except Exception as exc:
            self.headset_info.error = str(exc)
            self.headset_info.status = "READ FAILED"
            return None

        self.headset_info.current = version
        self.headset_info.error = None
        self.headset_info.status = "CURRENT READ"
        return version

    def read_receiver_version(self) -> str | None:
        """Read receiver firmware through Bragi device address 0."""
        if self.receiver is None:
            self.receiver_info.error = "Wireless receiver is not connected."
            self.receiver_info.status = "READ FAILED"
            return None

        try:
            response = self.receiver.bragi_transfer(
                0x02,
                0x0013,
                device_address=0,
            )
            version = self._parse_bragi_firmware_response(
                response,
                expected_child_id=0,
            )
            if version is None:
                raise ValueError(
                    "No valid receiver firmware response received from Bragi device 0."
                )

        except Exception as exc:
            self.receiver_info.error = str(exc)
            self.receiver_info.status = "READ FAILED"
            return None

        self.receiver_info.current = version
        self.receiver_info.error = None
        self.receiver_info.status = "CURRENT READ"
        return version

    def read_current_versions(self):
        """Read both components without performing any update."""

        return {
            "headset": self.read_headset_version(),
            "receiver": self.read_receiver_version(),
        }

    # =========================================================
    # UPDATE CHECK
    # =========================================================

    def check_for_updates(
        self,
        headset_latest: str | None = None,
        receiver_latest: str | None = None,
    ):
        """
        Compare known latest-version metadata with current versions.

        Missing version arguments are filled from Corsair's public metadata
        endpoints for the HS80 MAX headset and wireless receiver.
        """

        if headset_latest:
            self.headset_info.latest = str(
                headset_latest
            )
        else:
            headset_latest = self.get_latest_headset_firmware()
            if headset_latest:
                self.headset_info.latest = headset_latest

        if receiver_latest:
            self.receiver_info.latest = str(
                receiver_latest
            )
        else:
            receiver_latest = (
                self.get_latest_receiver_firmware()
            )
            if receiver_latest:
                self.receiver_info.latest = (
                    receiver_latest
                )

        self._update_state(
            self.headset_info
        )
        self._update_state(
            self.receiver_info
        )

        self.mark_automatic_check()

        return (
            self.headset_info,
            self.receiver_info,
        )

    def _update_state(
        self,
        info: FirmwareInfo,
    ):
        if not info.current:
            return

        if not info.latest:
            info.status = "CHECK REQUIRED"
            info.update_available = False
            return

        comparison = self.compare_versions(
            info.current,
            info.latest,
        )

        if comparison is None:
            info.status = "VERSION UNKNOWN"
            info.update_available = False
            return

        if comparison < 0:
            info.status = "UPDATE AVAILABLE"
            info.update_available = True

        elif comparison == 0:
            info.status = "UP TO DATE"
            info.update_available = False

        else:
            info.status = "CURRENT VERSION IS NEWER"
            info.update_available = False

    # =========================================================
    # OFFICIAL UPDATER
    # =========================================================

    @staticmethod
    def open_official_updater() -> bool:
        """Open Corsair's official firmware updater in the browser."""

        try:
            return bool(
                webbrowser.open(
                    CORSAIR_FIRMWARE_URL
                )
            )
        except Exception:
            return False

    # =========================================================
    # FLASH PLACEHOLDERS
    # =========================================================

    def update_headset(
        self,
        latest_version: str,
    ) -> tuple[bool, str]:
        """
        Firmware flashing is deliberately not implemented yet.

        Returns a controlled result so the Settings UI can report the
        state without sending unsafe/guessed firmware commands.
        """

        del latest_version

        return (
            False,
            "Firmware flashing is not implemented yet.",
        )

    def update_receiver(
        self,
        latest_version: str,
    ) -> tuple[bool, str]:
        """Controlled placeholder for the future receiver flasher."""

        del latest_version

        return (
            False,
            "Receiver firmware flashing is not implemented yet.",
        )
