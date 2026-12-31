from __future__ import annotations

import json
import os
import signal
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from hardware.hrir_manager import inspect_hrir_file


class PipeWireSurround:
    """CyberDaemon HeSuVi 7.1 PipeWire surround engine."""

    INPUT_NAME = "cyberdaemon-surround"
    OUTPUT_NAME = "cyberdaemon-surround-output"
    DESCRIPTION = "CyberDaemon // HS80 MAX Surround 7.1"

    def __init__(self) -> None:
        self._process: subprocess.Popen[str] | None = None
        self._config_path: Path | None = None
        self._target_sink: str | None = None
        self._lfe_gain_db: float = 0.0

    @staticmethod
    def _command_available(command: str) -> bool:
        return shutil.which(command) is not None

    @staticmethod
    def available() -> bool:
        return all(
            PipeWireSurround._command_available(command)
            for command in (
                "pipewire",
                "pw-dump",
                "pw-cli",
                "pw-link",
                "wpctl",
            )
        )

    @property
    def active(self) -> bool:
        return self._process is not None and self._process.poll() is None

    LFE_BOOST_MAX_DB = 12.0
    LFE_BOOST_MAX_LINEAR = 10.0 ** (LFE_BOOST_MAX_DB / 20.0)
    LFE_CROSSOVER_HZ = 120.0

    def _lfe_volume_value(self) -> float:
        """Map the requested 0..12 dB boost to the playback-volume control 0..1."""
        linear = 10.0 ** (self._lfe_gain_db / 20.0)
        return max(0.0, min(1.0, linear / self.LFE_BOOST_MAX_LINEAR))

    def _apply_lfe_gain_live(self) -> bool:
        """Update the graph's two LFE gain controls without restarting PipeWire."""
        if not self.active:
            return False

        node_id = self._node_id(self.OUTPUT_NAME)
        if node_id is None:
            print(
                "[CyberDaemon Surround] LFE control node not found:",
                self.OUTPUT_NAME,
            )
            return False

        value = self._lfe_volume_value()
        try:
            result = subprocess.run(
                [
                    "wpctl", "set-volume", str(node_id),
                    f"{value:.8f}", "--limit", "1.0",
                ],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            print("[CyberDaemon Surround] Live LFE control failed:", exc)
            return False

        if result.returncode != 0:
            print(
                "[CyberDaemon Surround] Live LFE control failed:",
                result.stderr.strip() or result.stdout.strip(),
            )
            return False

        print(
            f"[CyberDaemon Surround] LFE bass boost: +{self._lfe_gain_db:g} dB "
            f"(live control {value:.4f}); filter-chain kept running."
        )
        return True

    def set_lfe_gain(self, gain_db: float) -> bool:
        """Set LFE bass boost live; this must never rebuild the audio graph."""
        try:
            value = float(gain_db)
        except (TypeError, ValueError):
            value = 0.0
        value = max(0.0, min(self.LFE_BOOST_MAX_DB, value))
        self._lfe_gain_db = value

        # When Surround is not running, the value is stored and applied by
        # start() after PipeWire has created the playback node.
        if not self.active:
            return True
        return self._apply_lfe_gain_live()

    # ================================================================
    # HRIR
    # ================================================================

    @staticmethod
    def _hrir_candidates() -> list[Path]:
        xdg_data_home = os.environ.get("XDG_DATA_HOME")
        if xdg_data_home:
            base = Path(xdg_data_home).expanduser()
        else:
            base = Path.home() / ".local" / "share"

        bundled_hrir = (
            Path(__file__).resolve().parent
            / "assets"
            / "hrir"
            / "sadie-d1-ku100-7.1-48khz.wav"
        )

        candidates = [
            # Explicitly installed user-managed CyberDaemon HRIR.
            base / "cyberdaemon" / "hrir" / "hrir.wav",
            Path.home() / ".config" / "CyberDaemon" / "hrir" / "hrir.wav",

            # Bundled SADIE D1 KU100 is the default HRIR.
            bundled_hrir,

            # Existing user HeSuVi HRIR remains supported as fallback.
            base / "pipewire" / "hrir_hesuvi" / "hrir.wav",

            # System-wide HeSuVi compatibility fallbacks.
            Path("/usr/local/share/pipewire/hrir_hesuvi/hrir.wav"),
            Path("/usr/share/pipewire/hrir_hesuvi/hrir.wav"),
        ]

        unique: list[Path] = []
        seen: set[str] = set()

        for candidate in candidates:
            key = str(candidate.expanduser())
            if key not in seen:
                seen.add(key)
                unique.append(candidate.expanduser())

        return unique

    @classmethod
    def _find_hrir(cls) -> Path | None:
        for path in cls._hrir_candidates():
            try:
                if not path.is_file():
                    continue

                info = inspect_hrir_file(path)
                if info.valid_wav:
                    return path

                details = "; ".join(info.errors) or "invalid WAV structure"
                print(
                    f"[CyberDaemon Surround] Skipping invalid HRIR "
                    f"{path}: {details}"
                )
            except OSError as exc:
                print(
                    f"[CyberDaemon Surround] Could not inspect HRIR "
                    f"{path}: {exc}"
                )

        return None

    # ================================================================
    # PIPEWIRE DISCOVERY
    # ================================================================

    @staticmethod
    def _pipewire_objects() -> list[dict]:
        try:
            result = subprocess.run(
                ["pw-dump"],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return []

        if result.returncode != 0:
            return []

        try:
            data = json.loads(result.stdout)
        except (ValueError, TypeError):
            return []

        return data if isinstance(data, list) else []

    @classmethod
    def _find_hs80_sink(cls) -> str | None:
        """Find the physical Corsair HS80 MAX sink dynamically."""
        candidates: list[tuple[int, str]] = []

        for obj in cls._pipewire_objects():
            if obj.get("type") != "PipeWire:Interface:Node":
                continue

            info = obj.get("info")
            if not isinstance(info, dict):
                continue

            props = info.get("props")
            if not isinstance(props, dict):
                continue

            if props.get("media.class") != "Audio/Sink":
                continue
            if props.get("device.api") != "alsa":
                continue
            device_bus = str(props.get("device.bus") or "").strip().lower()
            alsa_components = str(props.get("alsa.components") or "").replace(" ", "").lower()
            corsair_usb = "usb1b1c:0a97" in alsa_components

            # Preserve generic USB detection and support missing device.bus metadata.
            if device_bus != "usb" and not corsair_usb:
                continue

            node_name = props.get("node.name")
            if not isinstance(node_name, str) or not node_name:
                continue

            description = str(props.get("node.description", ""))
            text = description.lower()

            if "corsair" not in text:
                continue
            if "hs80" not in text:
                continue
            if "max" not in text:
                continue

            score = 30
            if "wireless" in text:
                score += 20
            if "gaming receiver" in text:
                score += 20
            if "analog" in text:
                score += 10

            candidates.append((score, node_name))

        if not candidates:
            return None

        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1]

    @classmethod
    def _node_id(cls, node_name: str) -> int | None:
        for obj in cls._pipewire_objects():
            if obj.get("type") != "PipeWire:Interface:Node":
                continue

            info = obj.get("info")
            if not isinstance(info, dict):
                continue

            props = info.get("props")
            if not isinstance(props, dict):
                continue

            if props.get("node.name") != node_name:
                continue

            obj_id = obj.get("id")
            if isinstance(obj_id, int):
                return obj_id

        return None

    # ================================================================
    # CONFIG
    # ================================================================

    @staticmethod
    def _escape(value: str) -> str:
        return value.replace("\\", "\\\\").replace('"', '\\"')

    def _build_config(self, hrir_path: Path) -> str:
        hrir = self._escape(str(hrir_path))
        description = self._escape(self.DESCRIPTION)
        lfe_linear_gain = 10.0 ** (self._lfe_gain_db / 20.0)
        lfe_playback_volume = self._lfe_volume_value()
        crossover = self.LFE_CROSSOVER_HZ
        lfe_max_linear = self.LFE_BOOST_MAX_LINEAR

        return f'''context.properties = {{
    log.level = 0
}}

context.spa-libs = {{
    audio.convert.* = audioconvert/libspa-audioconvert
    support.* = support/libspa-support
}}

context.modules = [
    {{ name = libpipewire-module-protocol-native }}
    {{ name = libpipewire-module-client-node }}
    {{ name = libpipewire-module-adapter }}
    {{
        name = libpipewire-module-filter-chain
        args = {{
            node.description = "{description}"
            media.name = "{description}"

            filter.graph = {{
                nodes = [
                    {{ type = builtin label = copy name = copyFL }}
                    {{ type = builtin label = copy name = copyFR }}
                    {{ type = builtin label = copy name = copyFC }}
                    {{ type = builtin label = copy name = copyLFE }}
                    {{ type = builtin label = bq_lowpass name = lfeLowpassFL control = {{ "Freq" = {crossover:.1f} "Q" = 0.707 }} }}
                    {{ type = builtin label = bq_lowpass name = lfeLowpassFR control = {{ "Freq" = {crossover:.1f} "Q" = 0.707 }} }}
                    {{ type = builtin label = mixer name = lfeMix control = {{ "Gain 1" = 1.0 "Gain 2" = 0.5 "Gain 3" = 0.5 }} }}
                    {{ type = builtin label = linear name = lfeBassGainL control = {{ "Mult" = {lfe_linear_gain:.8f} }} }}
                    {{ type = builtin label = linear name = lfeBassGainR control = {{ "Mult" = {lfe_linear_gain:.8f} }} }}
                    {{ type = builtin label = copy name = copyRL }}
                    {{ type = builtin label = copy name = copyRR }}
                    {{ type = builtin label = copy name = copySL }}
                    {{ type = builtin label = copy name = copySR }}

                    {{ type = builtin label = convolver name = convFL_L config = {{ filename = "{hrir}" channel = 0 }} }}
                    {{ type = builtin label = convolver name = convFL_R config = {{ filename = "{hrir}" channel = 1 }} }}
                    {{ type = builtin label = convolver name = convSL_L config = {{ filename = "{hrir}" channel = 2 }} }}
                    {{ type = builtin label = convolver name = convSL_R config = {{ filename = "{hrir}" channel = 3 }} }}
                    {{ type = builtin label = convolver name = convRL_L config = {{ filename = "{hrir}" channel = 4 }} }}
                    {{ type = builtin label = convolver name = convRL_R config = {{ filename = "{hrir}" channel = 5 }} }}
                    {{ type = builtin label = convolver name = convFC_L config = {{ filename = "{hrir}" channel = 6 }} }}
                    {{ type = builtin label = convolver name = convFR_R config = {{ filename = "{hrir}" channel = 7 }} }}
                    {{ type = builtin label = convolver name = convFR_L config = {{ filename = "{hrir}" channel = 8 }} }}
                    {{ type = builtin label = convolver name = convSR_R config = {{ filename = "{hrir}" channel = 9 }} }}
                    {{ type = builtin label = convolver name = convSR_L config = {{ filename = "{hrir}" channel = 10 }} }}
                    {{ type = builtin label = convolver name = convRR_R config = {{ filename = "{hrir}" channel = 11 }} }}
                    {{ type = builtin label = convolver name = convRR_L config = {{ filename = "{hrir}" channel = 12 }} }}
                    {{ type = builtin label = convolver name = convFC_R config = {{ filename = "{hrir}" channel = 13 }} }}
                    {{ type = builtin label = convolver name = convLFE_L config = {{ filename = "{hrir}" channel = 6 }} }}
                    {{ type = builtin label = convolver name = convLFE_R config = {{ filename = "{hrir}" channel = 13 }} }}

                    {{ type = builtin label = mixer name = mixL }}
                    {{ type = builtin label = mixer name = mixR }}
                ]

                links = [
                    {{ output = "copyFL:Out" input = "convFL_L:In" }}
                    {{ output = "copyFL:Out" input = "convFL_R:In" }}
                    {{ output = "copySL:Out" input = "convSL_L:In" }}
                    {{ output = "copySL:Out" input = "convSL_R:In" }}
                    {{ output = "copyRL:Out" input = "convRL_L:In" }}
                    {{ output = "copyRL:Out" input = "convRL_R:In" }}
                    {{ output = "copyFC:Out" input = "convFC_L:In" }}
                    {{ output = "copyFR:Out" input = "convFR_R:In" }}
                    {{ output = "copyFR:Out" input = "convFR_L:In" }}
                    {{ output = "copySR:Out" input = "convSR_R:In" }}
                    {{ output = "copySR:Out" input = "convSR_L:In" }}
                    {{ output = "copyRR:Out" input = "convRR_R:In" }}
                    {{ output = "copyRR:Out" input = "convRR_L:In" }}
                    {{ output = "copyFC:Out" input = "convFC_R:In" }}

                    # Create an LFE/subwoofer feed for ordinary stereo material.
                    # Native LFE is retained; low-passed FL/FR are added mono.
                    {{ output = "copyFL:Out" input = "lfeLowpassFL:In" }}
                    {{ output = "copyFR:Out" input = "lfeLowpassFR:In" }}
                    {{ output = "copyLFE:Out" input = "lfeMix:In 1" }}
                    {{ output = "lfeLowpassFL:Out" input = "lfeMix:In 2" }}
                    {{ output = "lfeLowpassFR:Out" input = "lfeMix:In 3" }}
                    # Apply the same live boost to native LFE and generated stereo bass.
                    {{ output = "lfeMix:Out" input = "lfeBassGainL:In" }}
                    {{ output = "lfeMix:Out" input = "lfeBassGainR:In" }}
                    {{ output = "lfeBassGainL:Out" input = "convLFE_L:In" }}
                    {{ output = "lfeBassGainR:Out" input = "convLFE_R:In" }}

                    {{ output = "convFL_L:Out" input = "mixL:In 1" }}
                    {{ output = "convFL_R:Out" input = "mixR:In 1" }}
                    {{ output = "convSL_L:Out" input = "mixL:In 2" }}
                    {{ output = "convSL_R:Out" input = "mixR:In 2" }}
                    {{ output = "convRL_L:Out" input = "mixL:In 3" }}
                    {{ output = "convRL_R:Out" input = "mixR:In 3" }}
                    {{ output = "convFC_L:Out" input = "mixL:In 4" }}
                    {{ output = "convFC_R:Out" input = "mixR:In 4" }}
                    {{ output = "convFR_R:Out" input = "mixR:In 5" }}
                    {{ output = "convFR_L:Out" input = "mixL:In 5" }}
                    {{ output = "convSR_R:Out" input = "mixR:In 6" }}
                    {{ output = "convSR_L:Out" input = "mixL:In 6" }}
                    {{ output = "convRR_R:Out" input = "mixR:In 7" }}
                    {{ output = "convRR_L:Out" input = "mixL:In 7" }}
                    {{ output = "convLFE_R:Out" input = "mixR:In 8" }}
                    {{ output = "convLFE_L:Out" input = "mixL:In 8" }}
                ]

                inputs = [
                    "copyFL:In" "copyFR:In" "copyFC:In" "copyLFE:In"
                    "copyRL:In" "copyRR:In" "copySL:In" "copySR:In"
                ]

                outputs = [
                    "mixL:Out"
                    "mixR:Out"
                ]

                # The two playback stream channel volumes are mapped to the
                # LFE gain controls, not to software output attenuation. The
                # main stereo path remains at unity and the graph is not rebuilt.
                playback.volumes = [
                    {{ control = "lfeBassGainL:Mult" min = 0.0 max = {lfe_max_linear:.8f} scale = linear }}
                    {{ control = "lfeBassGainR:Mult" min = 0.0 max = {lfe_max_linear:.8f} scale = linear }}
                ]
            }}

            capture.props = {{
                node.name = "{self.INPUT_NAME}"
                node.description = "{description}"
                media.class = Audio/Sink
                audio.channels = 8
                audio.position = [ FL FR FC LFE RL RR SL SR ]
            }}

            playback.props = {{
                node.name = "{self.OUTPUT_NAME}"
                node.description = "{description} Output"
                node.passive = true
                node.autoconnect = false
                node.volume = {lfe_playback_volume:.8f}
                audio.channels = 2
                audio.position = [ FL FR ]
            }}
        }}
    }}
]
'''

    # ================================================================
    # ROUTING
    # ================================================================

    @staticmethod
    def _port_link_exists(source_port: str, target_port: str) -> bool | None:
        """Return True/False for an exact port link, None if inspection fails."""
        try:
            result = subprocess.run(
                ["pw-link", "-l"],
                capture_output=True,
                text=True,
                timeout=5.0,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            print("[CyberDaemon Surround] Could not inspect existing links:", exc)
            return None

        if result.returncode != 0:
            print(
                "[CyberDaemon Surround] Link inspection failed:",
                result.stderr.strip() or result.stdout.strip(),
            )
            return None

        lines = result.stdout.splitlines()
        for index, line in enumerate(lines):
            if line.strip() != target_port:
                continue
            for linked_line in lines[index + 1:]:
                stripped = linked_line.strip()
                if not stripped.startswith("|<-"):
                    break
                if stripped == f"|<- {source_port}":
                    return True
        return False

    def _connect_output(self, target: str) -> bool:
        """Connect both stereo outputs, accepting only verified existing links."""
        required = (
            (f"{self.OUTPUT_NAME}:output_FL", f"{target}:playback_FL"),
            (f"{self.OUTPUT_NAME}:output_FR", f"{target}:playback_FR"),
        )

        # Wait for PipeWire to publish the required ports.
        deadline = time.monotonic() + 2.0
        missing = []
        while time.monotonic() < deadline:
            try:
                outputs = subprocess.run(
                    ["pw-link", "-o"], capture_output=True, text=True,
                    timeout=3.0, check=False,
                )
                inputs = subprocess.run(
                    ["pw-link", "-i"], capture_output=True, text=True,
                    timeout=3.0, check=False,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                print("[CyberDaemon Surround] Port discovery failed:", exc)
                return False

            if outputs.returncode == 0 and inputs.returncode == 0:
                output_ports = set(outputs.stdout.splitlines())
                input_ports = set(inputs.stdout.splitlines())
                missing = [
                    port
                    for source_port, target_port in required
                    for port, available in (
                        (source_port, output_ports),
                        (target_port, input_ports),
                    )
                    if port not in available
                ]
                if not missing:
                    break
            time.sleep(0.1)
        else:
            print(
                "[CyberDaemon Surround] Required ports not found:",
                ", ".join(missing) if missing else "pw-link could not list ports",
            )
            source_id = self._node_id(self.OUTPUT_NAME)
            target_id = self._node_id(target)
            if source_id is not None and target_id is not None:
                self._print_node_ports(source_id, target_id)
            return False

        for source_port, target_port in required:
            exists = self._port_link_exists(source_port, target_port)
            if exists is None:
                return False
            if exists:
                continue

            try:
                result = subprocess.run(
                    ["pw-link", source_port, target_port],
                    capture_output=True,
                    text=True,
                    timeout=5.0,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                print(
                    f"[CyberDaemon Surround] Link creation failed: "
                    f"{source_port} -> {target_port}: {exc}"
                )
                return False

            # A duplicate-link message is accepted only after exact verification.
            verify_deadline = time.monotonic() + 2.0
            verified = False
            while time.monotonic() < verify_deadline:
                exists = self._port_link_exists(source_port, target_port)
                if exists is None:
                    return False
                if exists:
                    verified = True
                    break
                time.sleep(0.1)

            if not verified:
                error = result.stderr.strip() or result.stdout.strip()
                print(
                    f"[CyberDaemon Surround] Link verification failed: "
                    f"{source_port} -> {target_port}; "
                    f"returncode={result.returncode}; error={error!r}"
                )
                source_id = self._node_id(self.OUTPUT_NAME)
                target_id = self._node_id(target)
                if source_id is not None and target_id is not None:
                    self._print_node_ports(source_id, target_id)
                return False

        print(
            "[CyberDaemon Surround] Verified links:",
            "; ".join(f"{source} -> {dest}" for source, dest in required),
        )
        return True

    def ensure_target(self, target: str) -> bool:
        """Reconnect the running surround output to a newly recreated target."""
        if not self.active:
            return False

        if not self._connect_output(target):
            return False

        self._target_sink = target
        return True

    # ================================================================
    # START / STOP
    # ================================================================

    def start(self, target_sink: str | None = None) -> bool:
        """
        Start surround and route its stereo result to target_sink.

        If target_sink is omitted, the physical HS80 MAX sink is detected.
        When a target is supplied (CyberDaemon EQ), the target is resolved
        by PipeWire node name at runtime.
        """
        if self.active:
            if target_sink is not None and target_sink != self._target_sink:
                return self.ensure_target(target_sink)
            if target_sink is not None:
                return self.ensure_target(target_sink)
            return True

        if not self.available():
            print("[CyberDaemon Surround] Required PipeWire tools are missing.")
            return False

        hrir_path = self._find_hrir()
        if hrir_path is None:
            print("[CyberDaemon Surround] No usable HRIR file found.")
            return False

        if target_sink is None:
            target_sink = self._find_hs80_sink()
            if target_sink is None:
                print("[CyberDaemon Surround] HS80 MAX sink not found.")
                return False

        print("[CyberDaemon Surround] Target:", target_sink)
        print("[CyberDaemon Surround] Using HRIR:", hrir_path)

        runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
        try:
            fd, filename = tempfile.mkstemp(
                prefix="cyberdaemon-surround-",
                suffix=".conf",
                dir=runtime_dir or None,
                text=True,
            )
        except OSError as exc:
            print("[CyberDaemon Surround] Could not create config:", exc)
            return False

        os.close(fd)
        self._config_path = Path(filename)

        try:
            self._config_path.write_text(
                self._build_config(hrir_path),
                encoding="utf-8",
            )
        except OSError as exc:
            print("[CyberDaemon Surround] Could not write config:", exc)
            self.stop()
            return False

        try:
            self._process = subprocess.Popen(
                ["pipewire", "-c", str(self._config_path)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                env=os.environ.copy(),
                start_new_session=True,
            )
        except OSError as exc:
            print("[CyberDaemon Surround] Could not start filter-chain:", exc)
            self.stop()
            return False

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                error = ""
                if self._process.stderr is not None:
                    try:
                        error = self._process.stderr.read().strip()
                    except OSError:
                        pass
                if error:
                    print("[CyberDaemon Surround] PipeWire:", error)
                self.stop()
                return False

            nodes = self._node_names()
            if self.INPUT_NAME in nodes and self.OUTPUT_NAME in nodes:
                break
            time.sleep(0.1)
        else:
            print("[CyberDaemon Surround] Filter nodes did not appear.")
            self.stop()
            return False

        if not self._connect_output(target_sink):
            self.stop()
            return False

        self._target_sink = target_sink

        # Apply the saved slider value after the playback stream exists. This
        # updates the graph's control ports through playback.volumes; no node
        # or link is destroyed/recreated.
        if not self._apply_lfe_gain_live():
            print(
                "[CyberDaemon Surround] Warning: LFE boost control could not be "
                "updated live; Surround audio remains active."
            )

        # The surround input is a downstream processing stage, not the
        # application default sink. MainWindow keeps the EQ input as default.
        print("[CyberDaemon Surround] 7.1 active ->", target_sink)
        return True

    @classmethod
    def _node_names(cls) -> set[str]:
        names: set[str] = set()
        for obj in cls._pipewire_objects():
            if obj.get("type") != "PipeWire:Interface:Node":
                continue
            info = obj.get("info")
            if not isinstance(info, dict):
                continue
            props = info.get("props")
            if not isinstance(props, dict):
                continue
            node_name = props.get("node.name")
            if isinstance(node_name, str):
                names.add(node_name)
        return names

    def stop(self) -> None:
        process = self._process
        self._process = None

        if process is not None and process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

            try:
                process.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    process.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    pass

        time.sleep(0.15)

        if self._config_path is not None:
            try:
                self._config_path.unlink(missing_ok=True)
            except OSError:
                pass

        self._config_path = None
        self._target_sink = None


__all__ = ["PipeWireSurround"]
