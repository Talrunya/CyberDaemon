from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any


class MicrophoneBoostError(RuntimeError):
    """Raised when the HS80 MAX microphone cannot be found or adjusted."""


@dataclass(frozen=True, slots=True)
class PipeWireCaptureSource:
    """A PipeWire capture node belonging to the HS80 MAX USB receiver."""

    node_id: int
    device_id: int
    node_name: str
    description: str
    device_serial: str


@dataclass(frozen=True, slots=True)
class MicrophoneBoostState:
    """Result of applying a microphone boost setting."""

    percent: int
    db: float
    linear_gain: float
    applied_volume: float
    node_id: int
    device_serial: str


class PipeWireMicrophoneBoost:
    """Dynamically locate and amplify the Corsair HS80 MAX capture source.

    The USB receiver is identified by its stable USB vendor/product IDs.
    PipeWire object IDs and node names are discovered at runtime and are
    never stored as permanent identifiers.

    The UI value is 0..100 percent in 5-percent steps. This maps to 0..+10 dB
    in 0.5 dB steps. PipeWire's volume is linear, so the dB value is converted
    to an amplitude multiplier before applying it with wpctl.

    ``base_volume`` and ``base_device_serial`` may be restored from the
    application's persistent state. They prevent an already-applied boost
    from being mistaken for the user's unamplified microphone level after an
    application restart. The saved base is reused only for the same receiver.
    """

    VENDOR_ID = 0x1B1C
    PRODUCT_ID = 0x0A97

    MIN_PERCENT = 0
    MAX_PERCENT = 100
    STEP_PERCENT = 5
    MAX_DB = 10.0
    WPCTL_LIMIT = 3.162

    _VOLUME_PATTERN = re.compile(r"\bVolume:\s*([0-9]+(?:\.[0-9]+)?)")

    def __init__(
        self,
        base_volume: float | None = None,
        base_device_serial: str | None = None,
        wpctl: str = "wpctl",
        pw_dump: str = "pw-dump",
    ) -> None:
        self.wpctl = wpctl
        self.pw_dump = pw_dump

        self._persisted_base_volume = self._valid_volume(base_volume)
        self._persisted_device_serial = str(base_device_serial or "")

        self._base_volume: float | None = None
        self._device_serial = ""
        self._node_id: int | None = None
        self._last_percent = 0
        self._last_applied_volume: float | None = None

    @staticmethod
    def _valid_volume(value: Any) -> float | None:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(number) or number <= 0.0:
            return None
        return number

    @staticmethod
    def _properties(obj: dict[str, Any]) -> dict[str, Any]:
        info = obj.get("info")
        if not isinstance(info, dict):
            return {}
        props = info.get("props")
        return props if isinstance(props, dict) else {}

    @staticmethod
    def _as_int(value: Any) -> int | None:
        if value is None:
            return None
        try:
            if isinstance(value, int):
                return value
            return int(str(value).strip(), 0)
        except (TypeError, ValueError):
            return None

    @classmethod
    def _matches_receiver(cls, props: dict[str, Any]) -> bool:
        vendor = cls._as_int(props.get("device.vendor.id"))
        product = cls._as_int(props.get("device.product.id"))

        if vendor == cls.VENDOR_ID and product == cls.PRODUCT_ID:
            return True

        # Some PipeWire/ALSA versions expose the USB IDs on the capture node
        # as alsa.components instead of copying device.vendor/product.id.
        components = str(props.get("alsa.components", "")).lower()
        return "usb1b1c:0a97" in components.replace(" ", "")

    @staticmethod
    def _run(
        command: list[str],
        timeout: float = 4.0,
    ) -> subprocess.CompletedProcess[str]:
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            raise MicrophoneBoostError(
                f"Required command was not found: {command[0]}"
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise MicrophoneBoostError(
                f"Command timed out: {' '.join(command)}"
            ) from exc
        except OSError as exc:
            raise MicrophoneBoostError(
                f"Could not execute {' '.join(command)}: {exc}"
            ) from exc

        if result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip()
            raise MicrophoneBoostError(
                detail or f"Command failed: {' '.join(command)}"
            )
        return result

    def _pipewire_objects(self) -> list[dict[str, Any]]:
        if shutil.which(self.pw_dump) is None:
            raise MicrophoneBoostError(
                f"{self.pw_dump} is not installed or is not in PATH"
            )

        result = self._run([self.pw_dump], timeout=5.0)
        try:
            objects = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise MicrophoneBoostError(
                "PipeWire returned invalid JSON while reading device information"
            ) from exc

        if not isinstance(objects, list):
            raise MicrophoneBoostError("Unexpected PipeWire object list")
        return [obj for obj in objects if isinstance(obj, dict)]

    def find_capture_source(self) -> PipeWireCaptureSource:
        """Find the single HS80 MAX Audio/Source node without fixed runtime IDs."""
        objects = self._pipewire_objects()

        matching_devices: dict[int, dict[str, Any]] = {}
        for obj in objects:
            if obj.get("type") != "PipeWire:Interface:Device":
                continue

            props = self._properties(obj)
            if not self._matches_receiver(props):
                continue

            object_id = self._as_int(obj.get("id"))
            if object_id is not None:
                matching_devices[object_id] = props

        candidates: list[PipeWireCaptureSource] = []
        for obj in objects:
            if obj.get("type") != "PipeWire:Interface:Node":
                continue

            props = self._properties(obj)
            if props.get("media.class") != "Audio/Source":
                continue

            device_id = self._as_int(props.get("device.id"))
            is_matching_device = (
                device_id is not None and device_id in matching_devices
            )
            if not is_matching_device and not self._matches_receiver(props):
                continue

            node_id = self._as_int(obj.get("id"))
            if node_id is None:
                continue

            device_props = matching_devices.get(device_id, {})
            serial = str(
                device_props.get("device.serial")
                or props.get("device.serial")
                or ""
            )
            candidates.append(
                PipeWireCaptureSource(
                    node_id=node_id,
                    device_id=device_id if device_id is not None else -1,
                    node_name=str(props.get("node.name", "")),
                    description=str(
                        props.get("node.description")
                        or device_props.get("device.description")
                        or "Corsair HS80 MAX microphone"
                    ),
                    device_serial=serial,
                )
            )

        if not candidates:
            raise MicrophoneBoostError(
                "HS80 MAX microphone input was not found in PipeWire"
            )

        # Do not silently change a random input if PipeWire exposes multiple
        # capture nodes for the same receiver. That case needs an explicit rule.
        if len(candidates) > 1:
            names = ", ".join(
                candidate.node_name or str(candidate.node_id)
                for candidate in candidates
            )
            raise MicrophoneBoostError(
                f"Multiple HS80 MAX capture sources found: {names}"
            )

        return candidates[0]

    def get_volume(self, node_id: int) -> float:
        result = self._run(
            [self.wpctl, "get-volume", str(int(node_id))],
            timeout=3.0,
        )
        match = self._VOLUME_PATTERN.search(result.stdout)
        if match is None:
            raise MicrophoneBoostError(
                f"Could not read PipeWire volume for source {node_id}"
            )

        volume = self._valid_volume(match.group(1))
        if volume is None:
            raise MicrophoneBoostError(
                f"PipeWire returned an invalid volume for source {node_id}"
            )
        return volume

    def _bind_source(self, source: PipeWireCaptureSource) -> None:
        if source.device_serial != self._device_serial:
            self._device_serial = source.device_serial
            self._node_id = source.node_id
            self._last_applied_volume = None

            if (
                source.device_serial
                and source.device_serial == self._persisted_device_serial
            ):
                self._base_volume = self._persisted_base_volume
            else:
                self._base_volume = None

        else:
            # Runtime PipeWire IDs can change after reconnect. The physical
            # receiver is still the same, so keep its original base volume.
            self._node_id = source.node_id

    def set_boost_percent(self, percent: int) -> MicrophoneBoostState:
        """Apply 0..100 percent boost (5-percent steps = 0.5 dB)."""
        try:
            requested = int(percent)
        except (TypeError, ValueError) as exc:
            raise MicrophoneBoostError(
                "Microphone boost must be an integer percentage"
            ) from exc

        requested = max(self.MIN_PERCENT, min(self.MAX_PERCENT, requested))
        requested = int(
            round(requested / self.STEP_PERCENT) * self.STEP_PERCENT
        )

        source = self.find_capture_source()
        self._bind_source(source)

        if self._base_volume is None:
            self._base_volume = self.get_volume(source.node_id)
            self._persisted_base_volume = self._base_volume
            self._persisted_device_serial = source.device_serial

        db = requested / 10.0
        linear_gain = 10.0 ** (db / 20.0)
        target_volume = min(
            self.WPCTL_LIMIT,
            self._base_volume * linear_gain,
        )

        self._run(
            [
                self.wpctl,
                "set-volume",
                str(source.node_id),
                f"{target_volume:.6f}",
                "--limit",
                str(self.WPCTL_LIMIT),
            ],
            timeout=3.0,
        )

        # Read back the applied value so the UI/log can report the actual
        # result and so the controller can detect later external changes.
        applied_volume = self.get_volume(source.node_id)
        self._last_percent = requested
        self._last_applied_volume = applied_volume

        return MicrophoneBoostState(
            percent=requested,
            db=db,
            linear_gain=linear_gain,
            applied_volume=applied_volume,
            node_id=source.node_id,
            device_serial=source.device_serial,
        )

    def current_base_state(self) -> dict[str, float | str | None]:
        """Return values that the worker can store in hardware_state.json."""
        return {
            "microphone_base_volume": self._base_volume,
            "microphone_device_serial": self._device_serial or None,
        }

    @property
    def last_percent(self) -> int:
        return self._last_percent

    @property
    def current_node_id(self) -> int | None:
        """Current runtime ID, provided for diagnostics only."""
        return self._node_id
