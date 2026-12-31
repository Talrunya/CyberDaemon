from __future__ import annotations

import colorsys
import json
import math
import os
import subprocess
import struct
import time
import wave
from pathlib import Path
from queue import Empty, Queue


from PySide6.QtCore import QThread, Signal

from .hid import HS80HID, open_hid_device
from .receiver import HS80Receiver
from .headset import HEADSET_ENDPOINT, HS80Headset
from .microphone_boost import (
    MicrophoneBoostError,
    PipeWireMicrophoneBoost,
)


class HardwareWorker(QThread):
    """Background worker for HS80 MAX hardware, RGB and volume."""

    status_updated = Signal(object)
    listener_data = Signal(object)
    connection_changed = Signal(bool)
    error = Signal(str)
    volume_changed = Signal(int)

    EFFECT_FRAME_MS = 40
    PRESENCE_CHECK_MS = 1000
    PRESENCE_FAIL_LIMIT = 2
    RECEIVER_INIT_RETRY_MS = 3000

    def __init__(self, parent=None):
        super().__init__(parent)

        self.receiver = HS80Receiver()
        self.headset: HS80Headset | None = None
        self._receiver_initialized = False
        self._last_receiver_init_attempt = 0.0

        self._input_device = None
        self._input_path = None

        self._running = True
        self._commands = Queue()
        # A queued timer command is valid only while its generation is current.
        # This prevents an older selection from being applied after a newer one.
        self._sleep_timer_generation = 0

        self._state_path = self._get_hardware_state_path()
        self._hardware_state = self._load_hardware_state()

        self.microphone_boost = PipeWireMicrophoneBoost(
            base_volume=self._hardware_state.get("microphone_base_volume"),
            base_device_serial=self._hardware_state.get(
                "microphone_device_serial"
            ),
        )
        self._microphone_boost_generation = 0
        self._microphone_boost_retry_pending = False
        self._microphone_boost_last_retry = 0.0

        saved_microphone_boost = int(
            self._hardware_state.get("microphone_boost_percent", 0)
        )
        if saved_microphone_boost > 0:
            self._commands.put((
                "microphone_boost",
                saved_microphone_boost,
                self._microphone_boost_generation,
            ))

        self._headset_online = bool(
            self._hardware_state.get("headset_online", False)
        )
        # The persisted online state describes the last known state only.
        # A fresh worker must probe the real hardware before reporting it.
        self._headset_online = False
        self._presence_failures = 0
        self._last_presence_check = 0.0

        self._rgb_state = {
            "red": 0,
            "green": 255,
            "blue": 255,
            "brightness": 100,
            "effect": "Static",
            "mic_muted_color": "#FF0000",
            "mic_active_color": "#FFFFFF",
        }
        self._microphone_muted = False
        # Do not play a feedback tone until the current physical mic state
        # has been established. This prevents a false beep during startup.
        self._microphone_state_known = False

        self._effect_started = time.monotonic()

    # =========================================================
    # PERSISTENT HARDWARE STATE
    # =========================================================

    @staticmethod
    def _get_hardware_state_path() -> Path:
        """Return the persistent CyberDaemon hardware-state file path."""

        config_home = os.environ.get("XDG_CONFIG_HOME")
        if config_home:
            base = Path(config_home)
        else:
            base = Path.home() / ".config"

        return base / "CyberDaemon" / "hardware_state.json"

    def _load_hardware_state(self) -> dict:
        """Load persisted desired hardware state."""

        default_state = {
            "headset_online": False,
            "auto_power_off": True,
            "sleep_timer": 1,
            "saved_sleep_timer": 1,
            "microphone_boost_percent": 0,
            "microphone_base_volume": None,
            "microphone_device_serial": None,
        }

        try:
            if not self._state_path.exists():
                return default_state.copy()

            with self._state_path.open(
                "r",
                encoding="utf-8",
            ) as handle:
                data = json.load(handle)

            if not isinstance(data, dict):
                return default_state.copy()

            state = default_state.copy()
            state.update(data)

            state["headset_online"] = bool(
                state.get("headset_online", False)
            )
            state["auto_power_off"] = bool(
                state.get("auto_power_off", True)
            )

            allowed_timers = (1, 5, 10, 15, 30, 60)

            try:
                active_timer = state.get("sleep_timer")
                if active_timer is not None:
                    active_timer = int(active_timer)
            except (TypeError, ValueError):
                active_timer = None

            try:
                saved_timer = int(
                    state.get(
                        "saved_sleep_timer",
                        active_timer if active_timer is not None else 1,
                    )
                )
            except (TypeError, ValueError):
                saved_timer = 1

            if saved_timer not in allowed_timers:
                saved_timer = 1

            if active_timer not in allowed_timers:
                active_timer = None

            state["saved_sleep_timer"] = saved_timer
            state["sleep_timer"] = (
                active_timer
                if state["auto_power_off"]
                else None
            )

            try:
                microphone_boost = int(
                    state.get("microphone_boost_percent", 0)
                )
            except (TypeError, ValueError):
                microphone_boost = 0

            microphone_boost = max(0, min(100, microphone_boost))
            microphone_boost = int(
                round(microphone_boost / 5) * 5
            )
            state["microphone_boost_percent"] = microphone_boost

            try:
                base_volume = float(state.get("microphone_base_volume"))
                if not math.isfinite(base_volume) or base_volume <= 0.0:
                    base_volume = None
            except (TypeError, ValueError):
                base_volume = None
            state["microphone_base_volume"] = base_volume

            device_serial = state.get("microphone_device_serial")
            state["microphone_device_serial"] = (
                str(device_serial).strip()
                if device_serial is not None and str(device_serial).strip()
                else None
            )
            return state

        except (
            OSError,
            ValueError,
            TypeError,
            json.JSONDecodeError,
        ) as exc:
            print(
                f"[HS80 STATE] Could not load hardware state: {exc}"
            )
            return default_state.copy()

    def _save_hardware_state(self) -> None:
        """Persist hardware state atomically."""

        try:
            self._state_path.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            temp_path = self._state_path.with_suffix(".json.tmp")

            with temp_path.open(
                "w",
                encoding="utf-8",
            ) as handle:
                json.dump(
                    self._hardware_state,
                    handle,
                    indent=2,
                )
                handle.write("\n")

            temp_path.replace(self._state_path)

        except OSError as exc:
            print(
                f"[HS80 STATE] Could not save hardware state: {exc}"
            )

    def _set_persisted_headset_online(self, online: bool) -> None:
        online = bool(online)

        if self._hardware_state.get("headset_online") == online:
            return

        self._hardware_state["headset_online"] = online
        self._save_hardware_state()

    # =========================================================
    # COMMAND API
    # =========================================================

    def apply_rgb(
        self,
        red,
        green,
        blue,
        brightness=100,
        effect="Static",
    ):
        """Queue a complete RGB state for execution in the worker thread."""
        self._commands.put(
            (
                "rgb",
                int(red),
                int(green),
                int(blue),
                int(brightness),
                str(effect),
            )
        )

    def apply_mic_indicator_colors(self, muted_color, active_color):
        """Queue per-state colors for the HS80 MAX microphone LED zone."""
        self._commands.put((
            "mic_colors",
            str(muted_color),
            str(active_color),
        ))

    def set_volume(self, value):
        """Set the Linux default output volume to 0..100."""
        self._commands.put(("volume", int(value)))
    def set_sidetone(self, value):
        """Queue HS80 MAX hardware sidetone level."""
        self._commands.put(("sidetone", int(value)))

    def set_microphone_boost(self, percent):
        """Queue the HS80 MAX PipeWire microphone boost (0..100%)."""
        try:
            value = int(percent)
        except (TypeError, ValueError):
            return

        value = max(0, min(100, value))
        value = int(round(value / 5) * 5)

        self._hardware_state["microphone_boost_percent"] = value
        self._save_hardware_state()

        self._microphone_boost_generation += 1
        self._commands.put((
            "microphone_boost",
            value,
            self._microphone_boost_generation,
        ))

    def get_microphone_boost(self):
        """Return the currently saved microphone boost percentage."""
        return int(self._hardware_state.get("microphone_boost_percent", 0))

    def set_auto_power_off(self, enabled):
        """Queue HS80 MAX automatic power-off enable/disable."""

        enabled = bool(enabled)
        self._hardware_state["auto_power_off"] = enabled

        if enabled:
            saved_timer = self._hardware_state.get(
                "saved_sleep_timer",
                1,
            )
            if saved_timer not in (1, 5, 10, 15, 30, 60):
                saved_timer = 1

            self._hardware_state["saved_sleep_timer"] = saved_timer
            self._hardware_state["sleep_timer"] = saved_timer
        else:
            current_timer = self._hardware_state.get(
                "sleep_timer"
            )
            if current_timer in (1, 5, 10, 15, 30, 60):
                self._hardware_state["saved_sleep_timer"] = (
                    current_timer
                )

            self._hardware_state["sleep_timer"] = None

        self._save_hardware_state()

        # Invalidate any timer command that has not yet been processed.
        # When power-off is disabled, an older queued timer must not restart it.
        if not enabled:
            self._sleep_timer_generation += 1

        # When switching OFF, stop the currently running hardware timer
        # first. Then send DISABLED, matching the required OFF transition:
        # clear the active timeout before changing the power-off mode.
        if not enabled:
            self._commands.put(("sleep_timer_clear",))

        self._commands.put(("auto_power_off", enabled))

    def set_sleep_timer(self, minutes):
        """Queue HS80 MAX automatic power-off timer."""

        minutes = int(minutes)

        if minutes not in (1, 5, 10, 15, 30, 60):
            return

        # Always remember the user's selected timer. It becomes
        # the active timer only while Auto Power-Off is enabled.
        self._hardware_state["saved_sleep_timer"] = minutes
        self._sleep_timer_generation += 1
        generation = self._sleep_timer_generation

        if self._hardware_state.get("auto_power_off", True):
            self._hardware_state["sleep_timer"] = minutes
            self._save_hardware_state()
            self._commands.put(("sleep_timer", minutes, generation))
        else:
            self._hardware_state["sleep_timer"] = None
            self._save_hardware_state()
    # =========================================================
    # COMMAND PROCESSING
    # =========================================================

    def _process_commands(self):
        while True:
            try:
                command = self._commands.get_nowait()
            except Empty:
                return

            if not command:
                continue

            if command[0] == "rgb":
                (
                    _,
                    red,
                    green,
                    blue,
                    brightness,
                    effect,
                ) = command

                # Update only the earcup/effect values. Keep the two
                # microphone-state colors intact when the main RGB setting
                # is changed later from the Lighting page.
                self._rgb_state.update({
                    "red": max(0, min(255, red)),
                    "green": max(0, min(255, green)),
                    "blue": max(0, min(255, blue)),
                    "brightness": max(0, min(100, brightness)),
                    "effect": effect,
                })

                self._effect_started = time.monotonic()

                print(
                    "[HS80 RGB] STATE:",
                    f"R={self._rgb_state['red']}",
                    f"G={self._rgb_state['green']}",
                    f"B={self._rgb_state['blue']}",
                    f"Brightness={self._rgb_state['brightness']}",
                    f"Effect={self._rgb_state['effect']}",
                )

                if self._headset_online:
                    self._render_rgb_frame(force=True)

            elif command[0] == "mic_colors":
                muted_color = command[1].strip().upper()
                active_color = command[2].strip().upper()
                if self._is_valid_hex_color(muted_color):
                    self._rgb_state["mic_muted_color"] = muted_color
                if self._is_valid_hex_color(active_color):
                    self._rgb_state["mic_active_color"] = active_color
                print(
                    "[HS80 RGB] Microphone indicators:",
                    f"UP/MUTED={self._rgb_state['mic_muted_color']}",
                    f"DOWN/ACTIVE={self._rgb_state['mic_active_color']}",
                )
                if self._headset_online:
                    self._render_rgb_frame(force=True)

            elif command[0] == "volume":
                self._set_system_volume(command[1])

            elif command[0] == "microphone_boost":
                percent = int(command[1])
                generation = (
                    int(command[2])
                    if len(command) > 2
                    else self._microphone_boost_generation
                )

                if generation != self._microphone_boost_generation:
                    print(
                        "[HS80 MIC] Skipping outdated boost command:",
                        f"{percent}%",
                    )
                    continue

                self._apply_microphone_boost(percent)

            elif command[0] == "sidetone":
                value = max(0, min(100, int(command[1])))

                if self.headset is None or not self._headset_online:
                    print(
                        "[HS80 SIDETONE] Cannot apply: "
                        "headset not connected."
                    )
                    continue

                success = self.headset.set_sidetone(value)

                if success:
                    print(
                        f"[HS80 SIDETONE] Hardware level: {value}%"
                    )
                else:
                    print(
                        f"[HS80 SIDETONE] Hardware apply failed: {value}%"
                    )
            elif command[0] == "sleep_timer_clear":
                if self.headset is None or not self._headset_online:
                    print(
                        "[HS80 SLEEP] Cannot clear timer: "
                        "headset not connected."
                    )
                    continue

                success = self.headset.clear_sleep_timer()

                if not success:
                    print(
                        "[HS80 SLEEP] Hardware timer clear was not "
                        "confirmed by the firmware."
                    )

            elif command[0] == "auto_power_off":
                enabled = bool(command[1])

                if self.headset is None or not self._headset_online:
                    print(
                        "[HS80 SLEEP] Cannot change auto power-off: "
                        "headset not connected."
                    )
                    continue

                success = self.headset.set_auto_power_off(enabled)

                if success:
                    print(
                        "[HS80 SLEEP] Auto power-off "
                        + ("enabled." if enabled else "disabled.")
                    )
                else:
                    print(
                        "[HS80 SLEEP] Auto power-off change failed."
                    )

            elif command[0] == "sleep_timer":
                minutes = int(command[1])
                generation = (
                    int(command[2])
                    if len(command) > 2
                    else self._sleep_timer_generation
                )

                # The user may have selected another timeout while this
                # command was waiting in the queue. Never apply stale values.
                if generation != self._sleep_timer_generation:
                    print(
                        "[HS80 SLEEP] Skipping outdated timer command:",
                        f"{minutes} min",
                    )
                    continue

                if self.headset is None or not self._headset_online:
                    print(
                        "[HS80 SLEEP] Cannot apply timer: "
                        "headset not connected."
                    )
                    continue

                # Re-check the current application setting for every timer
                # change and re-apply the power-off mode before sending the
                # new timeout. This mirrors the startup sequence.
                auto_power_off_enabled = bool(
                    self._hardware_state.get("auto_power_off", True)
                )

                print(
                    "[HS80 SLEEP] Auto power-off status before timer:",
                    "Enabled" if auto_power_off_enabled else "Disabled",
                )

                mode_success = self.headset.set_auto_power_off(
                    auto_power_off_enabled
                )

                if not mode_success:
                    print(
                        "[HS80 SLEEP] Could not confirm auto power-off "
                        "mode; timer was not changed."
                    )
                    continue

                if not auto_power_off_enabled:
                    print(
                        "[HS80 SLEEP] Timer not applied because "
                        "auto power-off is disabled."
                    )
                    continue

                success = self.headset.set_sleep_timer(minutes)

                if success:
                    print(
                        f"[HS80 SLEEP] Timer set to: "
                        f"{minutes} min"
                    )
                else:
                    print(
                        f"[HS80 SLEEP] Timer apply failed: "
                        f"{minutes} min"
                    )
    # =========================================================
    # MICROPHONE BOOST
    # =========================================================

    def _apply_microphone_boost(self, percent):
        """Apply the saved boost to the dynamically detected HS80 MAX source."""
        percent = max(0, min(100, int(percent)))
        percent = int(round(percent / 5) * 5)

        try:
            state = self.microphone_boost.set_boost_percent(percent)
            base_state = self.microphone_boost.current_base_state()

            self._hardware_state["microphone_base_volume"] = (
                base_state.get("microphone_base_volume")
            )
            self._hardware_state["microphone_device_serial"] = (
                base_state.get("microphone_device_serial")
            )
            self._save_hardware_state()

            self._microphone_boost_retry_pending = False
            print(
                "[HS80 MIC] Boost applied:",
                f"+{state.db:.1f} dB",
                f"({state.percent}%)",
                f"source={state.node_id}",
            )
            return True

        except MicrophoneBoostError as exc:
            self._microphone_boost_retry_pending = percent > 0
            self._microphone_boost_last_retry = time.monotonic()
            print("[HS80 MIC] Boost could not be applied:", exc)
            return False

    def _retry_microphone_boost(self):
        """Retry a saved non-zero boost after PipeWire device initialization."""
        if not self._microphone_boost_retry_pending:
            return

        percent = int(
            self._hardware_state.get("microphone_boost_percent", 0)
        )
        if percent <= 0:
            self._microphone_boost_retry_pending = False
            return

        now = time.monotonic()
        if now - self._microphone_boost_last_retry < 3.0:
            return

        self._microphone_boost_last_retry = now
        self._apply_microphone_boost(percent)

    def _queue_microphone_boost_restore(self):
        """Queue the saved boost after the headset reconnects."""
        percent = int(
            self._hardware_state.get("microphone_boost_percent", 0)
        )
        if percent <= 0:
            return

        self._commands.put((
            "microphone_boost",
            percent,
            self._microphone_boost_generation,
        ))

    # =========================================================
    # SYSTEM VOLUME
    # =========================================================

    @staticmethod
    def _set_system_volume(value):
        value = max(0, min(100, int(value)))

        # PipeWire / WirePlumber
        try:
            result = subprocess.run(
                [
                    "wpctl",
                    "set-volume",
                    "@DEFAULT_AUDIO_SINK@",
                    f"{value}%",
                ],
                capture_output=True,
                text=True,
                timeout=1.0,
                check=False,
            )

            if result.returncode == 0:
                print(f"[HS80 AUDIO] System volume: {value}%")
                return value

        except (
            FileNotFoundError,
            subprocess.SubprocessError,
        ):
            pass

        # PulseAudio compatibility
        try:
            result = subprocess.run(
                [
                    "pactl",
                    "set-sink-volume",
                    "@DEFAULT_SINK@",
                    f"{value}%",
                ],
                capture_output=True,
                text=True,
                timeout=1.0,
                check=False,
            )

            if result.returncode == 0:
                print(f"[HS80 AUDIO] System volume: {value}%")
                return value

        except (
            FileNotFoundError,
            subprocess.SubprocessError,
        ):
            pass

        print("[HS80 AUDIO] Failed to set system volume.")
        return None

    @staticmethod
    def _change_system_volume(delta):
        """Change the default Linux output volume by a relative amount."""

        delta = int(delta)

        try:
            result = subprocess.run(
                [
                    "wpctl",
                    "set-volume",
                    "@DEFAULT_AUDIO_SINK@",
                    f"{abs(delta)}%{"+" if delta >= 0 else "-"}",
                ],
                capture_output=True,
                text=True,
                timeout=1.0,
                check=False,
            )

            if result.returncode == 0:
                print(
                    "[HS80 AUDIO] Volume wheel:",
                    f"{abs(delta)}%{"+" if delta >= 0 else "-"}",
                )
                return True

        except (
            FileNotFoundError,
            subprocess.SubprocessError,
        ):
            pass

        try:
            result = subprocess.run(
                [
                    "pactl",
                    "set-sink-volume",
                    "@DEFAULT_SINK@",
                    f"{abs(delta)}%{"+" if delta >= 0 else "-"}",
                ],
                capture_output=True,
                text=True,
                timeout=1.0,
                check=False,
            )

            if result.returncode == 0:
                print(
                    "[HS80 AUDIO] Volume wheel:",
                    f"{abs(delta)}%{"+" if delta >= 0 else "-"}",
                )
                return True

        except (
            FileNotFoundError,
            subprocess.SubprocessError,
        ):
            pass

        return False

    # =========================================================
    # INPUT INTERFACE
    # =========================================================

    def _open_input_interface(self):
        """Open the consumer-control interface through the shared HID adapter."""

        try:
            hid_api = HS80HID()
            hid_api.discover()
            interface = hid_api.input_interface()

            if interface is None:
                print("[HS80 AUDIO] Input HID interface not found or not accessible.")
                for error in hid_api.discovery_errors:
                    print("[HS80 AUDIO]", error)
                return False

            device = open_hid_device(interface.path, nonblocking=True)
            self._input_device = device
            self._input_path = interface.path

            print(
                "[HS80 AUDIO] Input interface:",
                interface.path,
                f"(interface {interface.interface}, backend {interface.backend})",
            )
            return True

        except Exception as exc:
            print(f"[HS80 AUDIO] Input HID open failed: {exc}")
            self._input_device = None
            self._input_path = None
            return False

    def _close_input_interface(self):
        if self._input_device is not None:
            try:
                self._input_device.close()
            except Exception:
                pass

        self._input_device = None
        self._input_path = None

    def _read_input_events(self):
        """Read consumer-control events without blocking the worker."""

        if self._input_device is None:
            return

        try:
            while True:
                data = self._input_device.read(64)

                if not data:
                    return

                packet = bytes(data)

                # HS80 MAX volume wheel reports observed on
                # the Consumer Control interface:
                #
                #   0c 01 ... = volume increment
                #   0c 02 ... = volume decrement
                #
                if len(packet) >= 2 and packet[0] == 0x0C:
                    if packet[1] == 0x01:
                        if self._change_system_volume(+5):
                            self._emit_current_volume()

                    elif packet[1] == 0x02:
                        if self._change_system_volume(-5):
                            self._emit_current_volume()

        except Exception as exc:
            print(
                f"[HS80 AUDIO] Input read failed: {exc}"
            )

    @staticmethod
    def _get_current_volume():
        """Read current Linux default output volume as 0..100."""

        try:
            result = subprocess.run(
                [
                    "wpctl",
                    "get-volume",
                    "@DEFAULT_AUDIO_SINK@",
                ],
                capture_output=True,
                text=True,
                timeout=1.0,
                check=False,
            )

            if result.returncode == 0:
                parts = result.stdout.strip().split()

                if parts:
                    value = float(parts[1])
                    return max(
                        0,
                        min(100, round(value * 100)),
                    )

        except (
            FileNotFoundError,
            ValueError,
            IndexError,
            subprocess.SubprocessError,
        ):
            pass

        return None

    def _emit_current_volume(self):
        value = self._get_current_volume()

        if value is not None:
            self.volume_changed.emit(value)

    # =========================================================
    # MICROPHONE BOOM SYNTH FEEDBACK
    # =========================================================

    @staticmethod
    def _microphone_feedback_cache_dir() -> Path:
        """Return a per-user cache directory for the short feedback tones."""

        cache_home = os.environ.get("XDG_CACHE_HOME")
        if cache_home:
            base = Path(cache_home).expanduser()
        else:
            base = Path.home() / ".cache"

        return base / "CyberDaemon" / "sounds"

    @staticmethod
    def _create_microphone_feedback_chime(path: Path, muted: bool) -> None:
        """Create the approved CyberDaemon synth cue in the user's cache."""

        sample_rate = 44100
        duration = 0.72
        sample_count = int(sample_rate * duration)
        mixed = [0.0] * sample_count

        if muted:
            # Mic boom up: the same signature resolving downwards.
            notes = (
                (0.035, 0.220, 369.99, 329.63, 0.52),
                (0.205, 0.310, 293.66, 220.00, 0.88),
            )
            bass_frequency = 110.00
        else:
            # Mic boom down: a warm, ascending power-up signature.
            notes = (
                (0.035, 0.220, 246.94, 293.66, 0.52),
                (0.205, 0.310, 369.99, 493.88, 0.88),
            )
            bass_frequency = 123.47

        # Short, rounded low-frequency pulse under the synth notes.
        for index in range(sample_count):
            time_seconds = index / sample_rate
            bass_envelope = (
                math.exp(-time_seconds * 13.0)
                * min(1.0, time_seconds / 0.018)
            )
            mixed[index] += (
                math.sin(math.tau * bass_frequency * time_seconds)
                * bass_envelope
                * 0.16
            )
            mixed[index] += (
                math.sin(math.tau * bass_frequency * 2.0 * time_seconds)
                * bass_envelope
                * 0.045
            )

        for note_start, note_duration, start_frequency, end_frequency, gain in notes:
            first_sample = int(note_start * sample_rate)
            note_samples = int(note_duration * sample_rate)
            glide_rate = math.log(end_frequency / start_frequency) / note_duration

            for note_index in range(note_samples):
                local_time = note_index / sample_rate
                if abs(glide_rate) > 1e-8:
                    phase = (
                        math.tau
                        * start_frequency
                        * (math.exp(glide_rate * local_time) - 1.0)
                        / glide_rate
                    )
                else:
                    phase = math.tau * start_frequency * local_time

                fundamental = math.sin(phase)
                soft_harmonic = math.sin(2.0 * phase + 0.18) * 0.18
                shimmer = math.sin(3.0 * phase + 0.50) * 0.035

                attack = min(1.0, local_time / 0.025)
                release = min(1.0, (note_duration - local_time) / 0.055)
                envelope = attack * max(0.0, release) * math.exp(-local_time * 2.9)
                tone = (fundamental + soft_harmonic + shimmer) * envelope * gain

                destination = first_sample + note_index
                if destination < sample_count:
                    mixed[destination] += tone

        # Match the approved preview's restrained level and soft saturation.
        mixed = [math.tanh(sample * 0.85) for sample in mixed]
        peak = max((abs(sample) for sample in mixed), default=0.0)
        if peak > 0.0:
            scale = 0.055 / peak
            mixed = [sample * scale for sample in mixed]

        # Subtle stereo width, matching the preview without audible flanging.
        delay_samples = int(0.003 * sample_rate)
        path.parent.mkdir(parents=True, exist_ok=True)

        with wave.open(str(path), "wb") as audio_file:
            audio_file.setnchannels(2)
            audio_file.setsampwidth(2)
            audio_file.setframerate(sample_rate)

            frames = bytearray()
            for index, left_sample in enumerate(mixed):
                right_index = index - delay_samples
                right_sample = (
                    mixed[right_index] * 0.94
                    if right_index >= 0
                    else 0.0
                )
                left_pcm = max(-32768, min(32767, int(left_sample * 32767)))
                right_pcm = max(-32768, min(32767, int(right_sample * 32767)))
                frames.extend(struct.pack("<hh", left_pcm, right_pcm))

            audio_file.writeframes(frames)

    def _play_microphone_feedback(self, muted: bool) -> bool:
        """Play the approved, quiet CyberDaemon synth on a real boom transition."""

        tone_name = (
            "mic-muted-cyberdaemon-synth-v3.wav"
            if muted
            else "mic-active-cyberdaemon-synth-v3.wav"
        )
        tone_path = self._microphone_feedback_cache_dir() / tone_name

        try:
            if not tone_path.is_file():
                self._create_microphone_feedback_chime(tone_path, muted)
        except (OSError, ValueError, wave.Error) as exc:
            print(
                "[HS80 MIC] Could not prepare CyberDaemon synth sound:",
                exc,
            )
            return False

        # PipeWire is preferred; paplay remains the PulseAudio-compatible fallback.
        for player in ("pw-play", "paplay"):
            try:
                subprocess.Popen(
                    [player, str(tone_path)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                print(
                    "[HS80 MIC] CyberDaemon synth:",
                    "MIC MUTED / POWER DOWN" if muted else "MIC ACTIVE / POWER UP",
                )
                return True
            except FileNotFoundError:
                continue
            except OSError as exc:
                print(f"[HS80 MIC] Could not start {player}: {exc}")
                continue

        print(
            "[HS80 MIC] No audio player found (pw-play/paplay); "
            "CyberDaemon synth sound was not played."
        )
        return False

    # =========================================================
    # HEADSET PRESENCE
    # =========================================================

    def _probe_headset(self):
        """Check whether the powered headset answers through the receiver."""

        if self.headset is None or not self._receiver_initialized:
            return False

        try:
            return self.headset.check_presence()
        except Exception as exc:
            print(
                f"[HS80] Headset presence check failed: {exc}"
            )
            return False

    def _set_headset_online(self):
        if self._headset_online:
            return

        self._headset_online = True
        self._presence_failures = 0

        print("[HS80] Headset ONLINE.")
        self._set_persisted_headset_online(True)
        self.connection_changed.emit(True)
        self._queue_microphone_boost_restore()

        if self.headset is not None:
            try:
                self.headset.initialize_rgb()

            except Exception as exc:
                print(
                    f"[HS80 RGB] Reinitialize failed: {exc}"
                )

            try:
                status = self.headset.read_status(
                    include_firmware=True
                )

                if status.microphone_muted is not None:
                    self._microphone_muted = bool(
                        status.microphone_muted
                    )
                    self._microphone_state_known = True
                else:
                    self._microphone_state_known = False

                self.status_updated.emit(status)
                self._render_rgb_frame(force=True)
            except Exception as exc:
                print(
                    f"[HS80] Online status read failed: {exc}"
                )

    def _initialize_receiver(self) -> bool:
        """Run the same receiver initialization used at worker startup."""
        self._last_receiver_init_attempt = time.monotonic()
        self._receiver_initialized = bool(
            self.receiver.initialize()
        )
        return self._receiver_initialized

    def _set_headset_offline(self):
        if not self._headset_online:
            return

        self._headset_online = False
        self._receiver_initialized = False
        self._presence_failures = 0
        self._microphone_state_known = False

        print("[HS80] Headset OFFLINE.")
        self._set_persisted_headset_online(False)
        self.connection_changed.emit(False)

    def _check_headset_presence(self):
        now = time.monotonic()

        if (
            now - self._last_presence_check
            < self.PRESENCE_CHECK_MS / 1000.0
        ):
            return

        self._last_presence_check = now

        # A connected USB receiver is not sufficient: when the headset is
        # switched off, the receiver may fail its software/write-mode setup.
        # Do not probe or announce the headset as online until that setup has
        # succeeded. Retry it periodically so powering on the headset later
        # brings the normal connection flow back without restarting the app.
        if not self._receiver_initialized:
            if (
                now - self._last_receiver_init_attempt
                >= self.RECEIVER_INIT_RETRY_MS / 1000.0
            ):
                print(
                    "[HS80] Initializing receiver; "
                    "headset is not ready yet."
                )
                self._initialize_receiver()

            if not self._receiver_initialized:
                return

        online = self._probe_headset()

        if online:
            self._presence_failures = 0

            if not self._headset_online:
                self._set_headset_online()

        else:
            self._presence_failures += 1

            if (
                self._headset_online
                and self._presence_failures
                >= self.PRESENCE_FAIL_LIMIT
            ):
                self._set_headset_offline()
            elif not self._headset_online:
                # The receiver can acknowledge its setup while the headset
                # is still powered off. Do not keep that state latched: run
                # the same initialization again when the headset returns.
                self._receiver_initialized = False

    # =========================================================
    # RGB EFFECT ENGINE
    # =========================================================

    @staticmethod
    def _is_valid_hex_color(value):
        if not isinstance(value, str) or len(value) != 7 or not value.startswith("#"):
            return False
        try:
            int(value[1:], 16)
            return True
        except ValueError:
            return False

    @classmethod
    def _hex_to_rgb(cls, value, fallback=(255, 255, 255)):
        if not cls._is_valid_hex_color(value):
            return fallback
        return (
            int(value[1:3], 16),
            int(value[3:5], 16),
            int(value[5:7], 16),
        )

    def _render_rgb_frame(self, force=False):
        if self.headset is None or not self._headset_online:
            return

        state = self._rgb_state
        effect = state["effect"]

        elapsed = time.monotonic() - self._effect_started

        red = state["red"]
        green = state["green"]
        blue = state["blue"]

        if effect == "Static":
            pass

        elif effect == "Breathing":
            phase = (elapsed % 3.0) / 3.0
            wave = (
                math.sin(
                    phase * math.tau - math.pi / 2
                ) + 1.0
            ) / 2.0

            level = 0.08 + (0.92 * wave)

            red = int(red * level)
            green = int(green * level)
            blue = int(blue * level)

        elif effect == "Color Pulse":
            phase = (elapsed % 2.0) / 2.0
            level = (
                math.sin(
                    phase * math.tau
                ) + 1.0
            ) / 2.0

            level = 0.15 + (0.85 * level)

            red = int(red * level)
            green = int(green * level)
            blue = int(blue * level)

        elif effect == "Color Shift":
            hue = (elapsed / 6.0) % 1.0
            red, green, blue = self._hsv_rgb(
                hue,
                1.0,
                1.0,
            )

        elif effect == "Rainbow":
            hue = (elapsed / 5.0) % 1.0
            red, green, blue = self._hsv_rgb(
                hue,
                1.0,
                1.0,
            )

        elif effect == "Watercolor":
            hue = (
                0.5
                + 0.15
                * math.sin(
                    elapsed / 4.0
                    * math.tau
                )
            ) % 1.0

            red, green, blue = self._hsv_rgb(
                hue,
                0.45,
                1.0,
            )

        elif effect == "Spiral":
            hue = (elapsed / 5.0) % 1.0

            red, green, blue = self._hsv_rgb(
                hue,
                1.0,
                1.0,
            )

        else:
            print(
                "[HS80 RGB] Unsupported effect:",
                effect,
            )
            return

        microphone_color_hex = (
            state["mic_muted_color"]
            if self._microphone_muted
            else state["mic_active_color"]
        )
        microphone_color = self._hex_to_rgb(
            microphone_color_hex,
            fallback=(red, green, blue),
        )

        success = self.headset.set_rgb_static(
            red,
            green,
            blue,
            state["brightness"],
            microphone_color=microphone_color,
        )

        if force or not success:
            if success:
                print(
                    "[HS80 RGB] Frame applied:",
                    effect,
                )
            else:
                print(
                    "[HS80 RGB] Frame apply failed:",
                    effect,
                )

    @staticmethod
    def _hsv_rgb(hue, saturation, value):
        red, green, blue = colorsys.hsv_to_rgb(
            hue % 1.0,
            max(0.0, min(1.0, saturation)),
            max(0.0, min(1.0, value)),
        )

        return (
            int(red * 255),
            int(green * 255),
            int(blue * 255),
        )

    # =========================================================
    # WORKER
    # =========================================================

    def run(self):
        """Connect and run hardware, RGB and audio processing."""

        try:
            if not self.receiver.connect():
                self._set_persisted_headset_online(False)
                self.connection_changed.emit(False)
                return

            initialized = self._initialize_receiver()

            if not self._receiver_initialized:
                print(
                    "[HS80] Receiver initialization "
                    "did not complete; waiting for the headset "
                    "to become ready."
                )

            self.headset = HS80Headset(
                self.receiver
            )

            self._open_input_interface()

            # The USB receiver can exist while the headset is switched off.
            # Only report CONNECTED when the headset itself answers.
            if self._probe_headset():
                self._set_headset_online()
            else:
                self._headset_online = False
                self._set_persisted_headset_online(False)
                self.connection_changed.emit(False)
                print("[HS80] Receiver present, headset OFF.")

            poll_counter = 0
            last_rgb_frame = 0.0

            while self._running:

                # -------------------------------------------------
                # GUI commands
                # -------------------------------------------------

                self._process_commands()

                # -------------------------------------------------
                # Consumer Control / volume wheel
                # -------------------------------------------------

                self._read_input_events()

                # -------------------------------------------------
                # Headset power/presence
                # -------------------------------------------------

                self._check_headset_presence()
                self._retry_microphone_boost()

                # -------------------------------------------------
                # RGB animation
                # -------------------------------------------------

                now = time.monotonic()

                if (
                    self._headset_online
                    and self._rgb_state["effect"] != "Static"
                    and (
                        now - last_rgb_frame
                        >= self.EFFECT_FRAME_MS / 1000.0
                    )
                ):
                    self._render_rgb_frame()
                    last_rgb_frame = now

                # -------------------------------------------------
                # Vendor listener
                # -------------------------------------------------

                data = self.receiver.read_listener()

                if data:
                    self.listener_data.emit(data)

                    # Mic boom status
                    if (
                        len(data) >= 6
                        and data[0] == 0x03
                        and data[1] == 0x01
                        and data[2] == 0x01
                        and data[3] == 0xA6
                    ):
                        muted = data[5] != 0
                        previous_muted = self._microphone_muted
                        state_was_known = self._microphone_state_known

                        self.headset.status.microphone_muted = muted
                        self._microphone_muted = bool(muted)
                        self._microphone_state_known = True

                        print(
                            "[HS80] Microphone:",
                            "MUTED"
                            if muted
                            else "ACTIVE",
                        )

                        # Play a tone only when a known state actually changes.
                        # The first notification after startup/reconnect merely
                        # establishes the state and must not trigger a false beep.
                        if (
                            self._headset_online
                            and state_was_known
                            and bool(muted) != bool(previous_muted)
                        ):
                            self._play_microphone_feedback(bool(muted))

                        if self._headset_online:
                            self._render_rgb_frame(force=True)

                        self.status_updated.emit(
                            self.headset.status
                        )

                # -------------------------------------------------
                # Status polling every ~3 seconds
                # -------------------------------------------------

                if (
                    self._headset_online
                    and poll_counter <= 0
                ):
                    try:
                        status = self.headset.read_status(
                            include_firmware=False,
                            include_microphone=False,
                        )

                        self.status_updated.emit(status)

                    except Exception as exc:
                        print(
                            f"[HS80] Status read failed: {exc}"
                        )

                    poll_counter = 30

                poll_counter -= 1

                self.msleep(20)

        except Exception as exc:
            print(
                f"[HS80] Worker error: {exc}"
            )

            self.error.emit(str(exc))
            self._set_persisted_headset_online(False)
            self.connection_changed.emit(False)

        finally:
            self._close_input_interface()
            self.receiver.disconnect()

    # =========================================================
    # STOP
    # =========================================================

    def stop(self):
        """Stop the worker cleanly."""

        self._running = False

        if self.isRunning():
            self.wait(1500)
