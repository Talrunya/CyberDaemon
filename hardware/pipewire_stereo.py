from __future__ import annotations

import json
import os
import signal
import shutil
import subprocess
import tempfile
import time
from pathlib import Path


class PipeWireStereoDownmix:
    """Persistent 8-channel to stereo bypass stage for CyberDaemon."""

    INPUT_NAME = "cyberdaemon-stereo-downmix"
    OUTPUT_NAME = "cyberdaemon-stereo-downmix-output"
    DESCRIPTION = "CyberDaemon // HS80 MAX Stereo Downmix"
    CHANNELS = ("FL", "FR", "FC", "LFE", "RL", "RR", "SL", "SR")

    def __init__(self) -> None:
        self._process: subprocess.Popen[str] | None = None
        self._config_path: Path | None = None
        self._target_sink: str | None = None

    @staticmethod
    def available() -> bool:
        return all(
            shutil.which(command) is not None
            for command in ("pipewire", "pw-dump", "pw-link")
        )

    @property
    def active(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def _build_config(self) -> str:
        copies = "\n".join(
            f'                    {{ type = builtin label = copy name = copy{ch} }}'
            for ch in self.CHANNELS
        )
        # ITU-style stereo fold-down. Front L/R stay at unity; center and
        # surrounds are attenuated by -3 dB; LFE is attenuated by -10 dB.
        left_gains = (1.0, 0.0, 0.70710678, 0.31622777, 0.70710678, 0.0, 0.70710678, 0.0)
        right_gains = (0.0, 1.0, 0.70710678, 0.31622777, 0.0, 0.70710678, 0.0, 0.70710678)
        left_controls = " ".join(
            f'"Gain {i}" = {gain:.8f}' for i, gain in enumerate(left_gains, 1)
        )
        right_controls = " ".join(
            f'"Gain {i}" = {gain:.8f}' for i, gain in enumerate(right_gains, 1)
        )
        links: list[str] = []
        for index, ch in enumerate(self.CHANNELS, 1):
            links.append(
                f'                    {{ output = "copy{ch}:Out" input = "mixL:In {index}" }}'
            )
            links.append(
                f'                    {{ output = "copy{ch}:Out" input = "mixR:In {index}" }}'
            )
        links_text = "\n".join(links)
        inputs_text = " ".join(f'"copy{ch}:In"' for ch in self.CHANNELS)
        return f'''context.properties = {{ log.level = 0 }}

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
            node.description = "{self.DESCRIPTION}"
            media.name = "{self.DESCRIPTION}"
            filter.graph = {{
                nodes = [
{copies}
                    {{ type = builtin label = mixer name = mixL control = {{ {left_controls} }} }}
                    {{ type = builtin label = mixer name = mixR control = {{ {right_controls} }} }}
                ]
                links = [
{links_text}
                ]
                inputs = [ {inputs_text} ]
                outputs = [ "mixL:Out" "mixR:Out" ]
            }}
            capture.props = {{
                node.name = "{self.INPUT_NAME}"
                node.description = "{self.DESCRIPTION} Input"
                media.class = Audio/Sink
                node.passive = true
                audio.channels = 8
                audio.position = [ FL FR FC LFE RL RR SL SR ]
            }}
            playback.props = {{
                node.name = "{self.OUTPUT_NAME}"
                node.description = "{self.DESCRIPTION} Output"
                node.passive = true
                node.autoconnect = false
                audio.channels = 2
                audio.position = [ FL FR ]
            }}
        }}
    }}
]
'''

    @staticmethod
    def _pipewire_objects() -> list[dict]:
        try:
            result = subprocess.run(
                ["pw-dump"], capture_output=True, text=True, timeout=5.0, check=False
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
    def _node_names(cls) -> set[str]:
        names: set[str] = set()
        for obj in cls._pipewire_objects():
            if obj.get("type") != "PipeWire:Interface:Node":
                continue
            info = obj.get("info")
            props = info.get("props") if isinstance(info, dict) else None
            name = props.get("node.name") if isinstance(props, dict) else None
            if isinstance(name, str):
                names.add(name)
        return names

    @staticmethod
    def _link_exists(source: str, target: str) -> bool | None:
        try:
            result = subprocess.run(
                ["pw-link", "-l"], capture_output=True, text=True, timeout=5.0, check=False
            )
        except (OSError, subprocess.SubprocessError) as exc:
            print("[CyberDaemon Stereo] Could not inspect links:", exc)
            return None
        if result.returncode != 0:
            return None
        lines = result.stdout.splitlines()
        for index, line in enumerate(lines):
            if line.strip() != target:
                continue
            for linked in lines[index + 1:]:
                entry = linked.strip()
                if not entry.startswith("|<-"):
                    break
                if entry == f"|<- {source}":
                    return True
        return False

    @classmethod
    def _link_ports(cls, required: tuple[tuple[str, str], ...], label: str) -> bool:
        deadline = time.monotonic() + 5.0
        missing: list[str] = []
        while time.monotonic() < deadline:
            try:
                out_result = subprocess.run(
                    ["pw-link", "-o"], capture_output=True, text=True, timeout=3.0, check=False
                )
                in_result = subprocess.run(
                    ["pw-link", "-i"], capture_output=True, text=True, timeout=3.0, check=False
                )
            except (OSError, subprocess.SubprocessError) as exc:
                print(f"[CyberDaemon Stereo] {label} port discovery failed:", exc)
                return False
            if out_result.returncode == 0 and in_result.returncode == 0:
                output_ports = set(out_result.stdout.splitlines())
                input_ports = set(in_result.stdout.splitlines())
                missing = [
                    port
                    for source, target in required
                    for port, available in ((source, output_ports), (target, input_ports))
                    if port not in available
                ]
                if not missing:
                    break
            time.sleep(0.1)
        else:
            print(f"[CyberDaemon Stereo] Missing {label} ports:", ", ".join(missing))
            return False

        for source, target in required:
            exists = cls._link_exists(source, target)
            if exists is None:
                return False
            if exists:
                continue
            try:
                result = subprocess.run(
                    ["pw-link", source, target],
                    capture_output=True,
                    text=True,
                    timeout=5.0,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                print(f"[CyberDaemon Stereo] Could not link {source} -> {target}:", exc)
                return False
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                exists = cls._link_exists(source, target)
                if exists:
                    break
                if exists is None:
                    return False
                time.sleep(0.05)
            else:
                print(
                    f"[CyberDaemon Stereo] Link verification failed {source} -> {target}:",
                    result.stderr.strip() or result.stdout.strip() or result.returncode,
                )
                return False
        return True

    def _connect_output(self, target_sink: str) -> bool:
        required = (
            (f"{self.OUTPUT_NAME}:output_FL", f"{target_sink}:playback_FL"),
            (f"{self.OUTPUT_NAME}:output_FR", f"{target_sink}:playback_FR"),
        )
        if not self._link_ports(required, "stereo output"):
            return False
        print(
            "[CyberDaemon Stereo] Verified links:",
            "; ".join(f"{source} -> {target}" for source, target in required),
        )
        return True

    def ensure_target(self, target_sink: str) -> bool:
        if not self.active:
            return False
        if self._target_sink == target_sink:
            return self._connect_output(target_sink)
        if not self._connect_output(target_sink):
            return False
        if self._target_sink:
            for channel in ("FL", "FR"):
                source = f"{self.OUTPUT_NAME}:output_{channel}"
                old_target = f"{self._target_sink}:playback_{channel}"
                try:
                    subprocess.run(
                        ["pw-link", "-d", source, old_target],
                        capture_output=True,
                        text=True,
                        timeout=3.0,
                        check=False,
                    )
                except (OSError, subprocess.SubprocessError):
                    pass
        self._target_sink = target_sink
        return True

    def start(self, target_sink: str) -> bool:
        if self.active:
            return self.ensure_target(target_sink)
        if not self.available():
            print("[CyberDaemon Stereo] Required PipeWire tools are missing.")
            return False

        runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
        try:
            fd, filename = tempfile.mkstemp(
                prefix="cyberdaemon-stereo-", suffix=".conf", dir=runtime_dir or None, text=True
            )
        except OSError as exc:
            print("[CyberDaemon Stereo] Could not create config:", exc)
            return False
        os.close(fd)
        self._config_path = Path(filename)

        try:
            self._config_path.write_text(self._build_config(), encoding="utf-8")
            self._process = subprocess.Popen(
                ["pipewire", "-c", str(self._config_path)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                env=os.environ.copy(),
                start_new_session=True,
            )
        except (OSError, UnicodeError) as exc:
            print("[CyberDaemon Stereo] Could not start downmix:", exc)
            self.stop()
            return False

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if self._process is None or self._process.poll() is not None:
                error = ""
                if self._process is not None and self._process.stderr is not None:
                    try:
                        error = self._process.stderr.read().strip()
                    except OSError:
                        pass
                print(
                    "[CyberDaemon Stereo] Downmix filter-chain exited during startup.",
                    error,
                )
                self.stop()
                return False
            names = self._node_names()
            if self.INPUT_NAME in names and self.OUTPUT_NAME in names:
                break
            time.sleep(0.1)
        else:
            print("[CyberDaemon Stereo] Downmix nodes did not appear.")
            self.stop()
            return False

        if not self._connect_output(target_sink):
            self.stop()
            return False

        self._target_sink = target_sink
        print("[CyberDaemon Stereo] 8ch -> stereo downmix active ->", target_sink)
        return True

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
        time.sleep(0.1)
        if self._config_path is not None:
            try:
                self._config_path.unlink(missing_ok=True)
            except OSError:
                pass
        self._config_path = None
        self._target_sink = None


__all__ = ["PipeWireStereoDownmix"]
