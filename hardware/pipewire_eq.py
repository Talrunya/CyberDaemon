from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


EQ_FREQUENCIES = (
    32,
    64,
    125,
    250,
    500,
    1000,
    2000,
    4000,
    8000,
    16000,
)


@dataclass(frozen=True)
class EQState:
    bands: tuple[float, ...]


class PipeWireEQ:
    """
    CyberDaemon 10-band PipeWire EQ.

    The EQ runs as a normal PipeWire filter-chain client.

    Audio path:

        Applications
             ↓
        cyberdaemon-eq
             ↓
        cyberdaemon-eq-output
             ↓
        detected HS80 MAX sink

    PipeWire numeric node IDs are NEVER stored. They are only discovered
    temporarily when the current graph has to be inspected.

    The HS80 sink is discovered dynamically by its PipeWire node name.
    """

    NODE_NAME = "cyberdaemon-eq"
    OUTPUT_NAME = "cyberdaemon-eq-output"
    DESCRIPTION = "CyberDaemon // HS80 MAX EQ"

    def __init__(self) -> None:
        self._process: subprocess.Popen[str] | None = None
        self._config_path: Path | None = None
        self._target_sink: str | None = None
        self._channels: int | None = None

        self._state = EQState(
            (0.0,) * len(EQ_FREQUENCIES)
        )

    # ================================================================
    # BASIC STATE
    # ================================================================

    @staticmethod
    def available() -> bool:
        """
        Check whether the PipeWire tools required by CyberDaemon exist.

        wpctl and pw-link are optional. The standalone filter-chain and
        graph discovery work with pipewire + pw-cli, avoiding a mandatory
        WirePlumber configuration/runtime dependency.
        """
        return all(
            shutil.which(command) is not None
            for command in (
                "pipewire",
                "pw-cli",
            )
        )

    @property
    def state(self) -> EQState:
        return self._state

    @property
    def target_sink(self) -> str | None:
        """
        Current dynamically detected HS80 PipeWire sink.
        """
        return self._target_sink

    # ================================================================
    # EQ VALUES
    # ================================================================

    @staticmethod
    def _normalise_bands(
        bands: Iterable[float],
    ) -> tuple[float, ...]:
        values = list(bands)

        if len(values) != len(EQ_FREQUENCIES):
            raise ValueError(
                f"Expected {len(EQ_FREQUENCIES)} EQ bands, "
                f"got {len(values)}."
            )

        return tuple(
            max(
                -12.0,
                min(
                    12.0,
                    float(value),
                ),
            )
            for value in values
        )

    # ================================================================
    # HS80 DISCOVERY
    # ================================================================

    def _find_hs80_sink(self) -> str | None:
        """
        Find the current HS80 MAX analog playback node.

        No PipeWire numeric node ID is stored.
        """

        # ------------------------------------------------------------
        # First try wpctl status -n
        # ------------------------------------------------------------

        try:
            result = subprocess.run(
                [
                    "wpctl",
                    "status",
                    "-n",
                ],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
        except (
            OSError,
            subprocess.SubprocessError,
        ) as exc:
            print(
                "[CyberDaemon EQ] HS80 discovery failed:",
                exc,
            )
            return None

        pattern = re.compile(
            r"(alsa_output\.usb-Corsair_"
            r"CORSAIR_HS80_MAX_WIRELESS_Gaming_Receiver_"
            r"[^\s]+-00\.analog-stereo)"
        )

        for line in result.stdout.splitlines():
            if (
                "CORSAIR HS80 MAX WIRELESS Gaming Receiver"
                not in line
            ):
                continue

            if (
                "Analoges Stereo" not in line
                and "analog-stereo" not in line
            ):
                continue

            match = pattern.search(line)

            if match:
                return match.group(1)

        # ------------------------------------------------------------
        # Fallback: inspect raw PipeWire Node objects
        # ------------------------------------------------------------

        try:
            result = subprocess.run(
                [
                    "pw-cli",
                    "ls",
                    "Node",
                ],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
        except (
            OSError,
            subprocess.SubprocessError,
        ):
            return None

        for match in re.finditer(
            r'node\.name = "([^"]+)"',
            result.stdout,
        ):
            node_name = match.group(1)

            if (
                node_name.startswith(
                    "alsa_output.usb-Corsair_"
                    "CORSAIR_HS80_MAX_WIRELESS_Gaming_Receiver_"
                )
                and node_name.endswith(
                    "-00.analog-stereo"
                )
            ):
                return node_name

        return None

    # ================================================================
    # PIPEWIRE CONFIG
    # ================================================================

    def _build_config(
        self,
        bands: tuple[float, ...],
        channels: int = 2,
    ) -> str:
        nodes: list[str] = []
        links: list[str] = []

        for index, (
            frequency,
            gain,
        ) in enumerate(
            zip(
                EQ_FREQUENCIES,
                bands,
            ),
            start=1,
        ):
            nodes.append(
                "                    {\n"
                "                        type = builtin\n"
                f"                        name = eq_{index}\n"
                "                        label = bq_peaking\n"
                f'                        control = {{ '
                f'"Freq" = {float(frequency):.1f} '
                f'"Q" = 1.0 '
                f'"Gain" = {float(gain):.2f} '
                "}\n"
                "                    }"
            )

            if index > 1:
                links.append(
                    "                    { "
                    f'output = "eq_{index - 1}:Out" '
                    f'input = "eq_{index}:In" '
                    "}"
                )

        node_text = ",\n".join(nodes)
        link_text = ",\n".join(links)

        if channels == 8:
            audio_channels = 8
            audio_position = "[ FL FR FC LFE RL RR SL SR ]"
        else:
            audio_channels = 2
            audio_position = "[ FL FR ]"

        return f"""# ============================================================
# CyberDaemon generated PipeWire EQ
# ============================================================
#
# Standalone PipeWire filter-chain configuration.
# No manual WirePlumber filter-chain configuration is required.
# Generated automatically by CyberDaemon.
#

context.properties = {{
    log.level = 0
}}

# PipeWire SPA libraries required by the standalone filter-chain.
context.spa-libs = {{
    audio.convert.* = audioconvert/libspa-audioconvert
    support.* = support/libspa-support
}}

context.modules = [

    # Native PipeWire communication.
    {{
        name = libpipewire-module-protocol-native
    }}

    # Allows filter-chain to create client-side nodes.
    {{
        name = libpipewire-module-client-node
    }}

    # Provides the adapter factory required by filter-chain.
    {{
        name = libpipewire-module-adapter
    }}

    # CyberDaemon EQ filter-chain.
    {{
        name = libpipewire-module-filter-chain

        args = {{
            node.description = "{self.DESCRIPTION}"
            media.name = "{self.DESCRIPTION}"

            filter.graph = {{
                nodes = [
{node_text}
                ]

                links = [
{link_text}
                ]
            }}

            audio.channels = {audio_channels}
            audio.position = {audio_position}

            capture.props = {{
                node.name = "{self.NODE_NAME}"
                node.description = "{self.DESCRIPTION}"
                media.class = Audio/Sink
                node.passive = true
                audio.channels = {audio_channels}
                audio.position = {audio_position}
            }}

            playback.props = {{
                node.name = "{self.OUTPUT_NAME}"
                node.description = "{self.DESCRIPTION} Output"
                node.passive = true
                node.autoconnect = false
                audio.channels = {audio_channels}
                audio.position = {audio_position}
            }}
        }}
    }}
]
"""

    # ================================================================
    # NODE DISCOVERY
    # ================================================================

    def _node_ids(self) -> dict[str, int]:
        """
        Find the current IDs of our two filter nodes.

        These IDs are temporary and are never persisted.
        """

        try:
            result = subprocess.run(
                [
                    "pw-cli",
                    "ls",
                    "Node",
                ],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
        except (
            OSError,
            subprocess.SubprocessError,
        ):
            return {}

        ids: dict[str, int] = {}
        current_id: int | None = None

        for line in result.stdout.splitlines():
            id_match = re.match(
                r"\s*id\s+(\d+),",
                line,
            )

            if id_match:
                current_id = int(
                    id_match.group(1)
                )
                continue

            name_match = re.search(
                r'node\.name = "([^"]+)"',
                line,
            )

            if (
                current_id is None
                or name_match is None
            ):
                continue

            node_name = name_match.group(1)

            if node_name in (
                self.NODE_NAME,
                self.OUTPUT_NAME,
            ):
                ids[node_name] = current_id

            current_id = None

        return ids

    def _wait_for_nodes(
        self,
        timeout: float = 4.0,
    ) -> bool:
        """
        Wait until both filter-chain nodes are visible.
        """

        deadline = (
            time.monotonic()
            + timeout
        )

        while time.monotonic() < deadline:
            process = self._process

            if (
                process is not None
                and process.poll() is not None
            ):
                self._print_process_error()
                return False

            ids = self._node_ids()

            if (
                self.NODE_NAME in ids
                and self.OUTPUT_NAME in ids
            ):
                return True

            time.sleep(0.10)

        return False

    # ================================================================
    # PROCESS CONTROL
    # ================================================================

    def _start_process(
        self,
        config_path: Path,
    ) -> bool:
        try:
            self._process = subprocess.Popen(
                [
                    "pipewire",
                    "-c",
                    str(config_path),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                env=os.environ.copy(),
                start_new_session=True,
            )

        except OSError as exc:
            print(
                "[CyberDaemon EQ] "
                "Could not start filter-chain:",
                exc,
            )

            self._process = None

            return False

        return True

    def _print_process_error(self) -> None:
        process = self._process

        if (
            process is None
            or process.stderr is None
        ):
            return

        try:
            error = process.stderr.read().strip()

        except OSError:
            return

        if error:
            print(
                "[CyberDaemon EQ] PipeWire:",
                error,
            )

    def _stop_process(self) -> None:
        process = self._process
        self._process = None

        if (
            process is not None
            and process.poll() is None
        ):
            try:
                os.killpg(
                    process.pid,
                    signal.SIGTERM,
                )
            except ProcessLookupError:
                pass

            try:
                process.wait(
                    timeout=1.5
                )

            except subprocess.TimeoutExpired:
                try:
                    os.killpg(
                        process.pid,
                        signal.SIGKILL,
                    )
                except ProcessLookupError:
                    pass

                try:
                    process.wait(
                        timeout=1.0
                    )
                except subprocess.TimeoutExpired:
                    pass

        # Give PipeWire a moment to remove the nodes.
        time.sleep(0.15)

        if self._config_path is not None:
            try:
                self._config_path.unlink(
                    missing_ok=True
                )
            except OSError:
                pass

            self._config_path = None

        self._target_sink = None
        self._channels = None

    # ================================================================
    # ROUTING
    # ================================================================

    def _connect_output(
        self,
        target_sink: str,
        channels: int,
    ) -> bool:
        """Connect every EQ output channel to the matching target input.

        PipeWire can publish the filter-chain nodes before it publishes their
        ports. Therefore port discovery is retried for a short period instead
        of failing immediately after the nodes appear.
        """

        if channels == 8:
            channel_names = ("FL", "FR", "FC", "LFE", "RL", "RR", "SL", "SR")
        else:
            channel_names = ("FL", "FR")

        required_links = [
            (
                f"{self.OUTPUT_NAME}:output_{channel}",
                f"{target_sink}:playback_{channel}",
            )
            for channel in channel_names
        ]

        def read_ports(option: str) -> set[str] | None:
            try:
                result = subprocess.run(
                    ["pw-link", option],
                    capture_output=True,
                    text=True,
                    timeout=5.0,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                print("[CyberDaemon EQ] Could not inspect PipeWire ports:", exc)
                return None

            if result.returncode != 0:
                print(
                    "[CyberDaemon EQ] Port discovery failed:",
                    result.stderr.strip() or result.stdout.strip(),
                )
                return None

            return {line.strip() for line in result.stdout.splitlines() if line.strip()}

        deadline = time.monotonic() + 6.0
        missing_ports: list[str] = []

        while time.monotonic() < deadline:
            output_ports = read_ports("-o")
            input_ports = read_ports("-i")

            if output_ports is None or input_ports is None:
                return False

            missing_ports = [
                port
                for source_port, target_port in required_links
                for port, available in (
                    (source_port, output_ports),
                    (target_port, input_ports),
                )
                if port not in available
            ]

            if not missing_ports:
                break

            time.sleep(0.15)

        if missing_ports:
            print(
                "[CyberDaemon EQ] Required PipeWire ports did not appear:",
                ", ".join(missing_ports),
            )
            return False

        def current_links() -> str | None:
            try:
                result = subprocess.run(
                    ["pw-link", "-l"],
                    capture_output=True,
                    text=True,
                    timeout=5.0,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                print("[CyberDaemon EQ] Could not inspect existing links:", exc)
                return None

            if result.returncode != 0:
                print(
                    "[CyberDaemon EQ] Link inspection failed:",
                    result.stderr.strip() or result.stdout.strip(),
                )
                return None

            return result.stdout

        def link_exists(link_text: str, source_port: str, target_port: str) -> bool:
            lines = link_text.splitlines()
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

        for source_port, target_port in required_links:
            links = current_links()
            if links is None:
                return False

            if link_exists(links, source_port, target_port):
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
                print("[CyberDaemon EQ] Link creation failed:", exc)
                return False

            # Verify the exact connection; a zero exit code alone is not enough.
            links = current_links()
            if links is None or not link_exists(links, source_port, target_port):
                error = result.stderr.strip() or result.stdout.strip()
                print(
                    "[CyberDaemon EQ] Link verification failed:",
                    source_port,
                    "->",
                    target_port,
                    error or f"pw-link exit code {result.returncode}",
                )
                return False

        print(
            "[CyberDaemon EQ] Verified links:",
            "; ".join(
                f"{source_port} -> {target_port}"
                for source_port, target_port in required_links
            ),
        )
        return True



    def _disconnect_output(
        self,
        target_sink: str,
        channels: int,
    ) -> bool:
        """Remove only the exact EQ-output links to one downstream branch."""
        channel_names = (
            ("FL", "FR", "FC", "LFE", "RL", "RR", "SL", "SR")
            if channels == 8 else ("FL", "FR")
        )
        for channel in channel_names:
            source = f"{self.OUTPUT_NAME}:output_{channel}"
            target = f"{target_sink}:playback_{channel}"
            try:
                result = subprocess.run(
                    ["pw-link", "-d", source, target],
                    capture_output=True,
                    text=True,
                    timeout=4.0,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                print("[CyberDaemon EQ] Could not disconnect old route:", exc)
                return False

            # pw-link can report an absent link as an error; verify the graph
            # instead of trusting the exit status.
            try:
                listing = subprocess.run(
                    ["pw-link", "-l"],
                    capture_output=True,
                    text=True,
                    timeout=4.0,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                print("[CyberDaemon EQ] Could not verify old route removal:", exc)
                return False
            if listing.returncode != 0:
                print(
                    "[CyberDaemon EQ] Could not verify old route removal:",
                    listing.stderr.strip(),
                )
                return False
            lines = listing.stdout.splitlines()
            still_linked = False
            for index, line in enumerate(lines):
                if line.strip() != target:
                    continue
                for linked_line in lines[index + 1:]:
                    entry = linked_line.strip()
                    if not entry.startswith("|<-"):
                        break
                    if entry == f"|<- {source}":
                        still_linked = True
                        break
                if still_linked:
                    break
            if still_linked:
                print(
                    f"[CyberDaemon EQ] Old route is still linked: {source} -> {target};",
                    result.stderr.strip() or result.stdout.strip(),
                )
                return False
        return True

    def _switch_output_target(
        self,
        target_sink: str,
        channels: int,
    ) -> bool:
        """Switch downstream route without stopping or recreating the EQ node.

        The new branch is connected and verified first. Only then are links to
        the old branch removed. The application-facing EQ sink therefore
        remains present throughout a Surround toggle.
        """
        old_target = self._target_sink
        if old_target == target_sink:
            return self._connect_output(target_sink, channels)

        if not self._connect_output(target_sink, channels):
            # A partially created new branch must not remain connected.
            self._disconnect_output(target_sink, channels)
            return False

        if old_target and not self._disconnect_output(old_target, channels):
            # Best-effort rollback: restore the previous route and remove the
            # newly added one, while keeping the EQ process itself alive.
            self._connect_output(old_target, channels)
            self._disconnect_output(target_sink, channels)
            return False

        self._target_sink = target_sink
        print(
            f"[CyberDaemon EQ] Downstream route switched live: "
            f"{old_target or '<none>'} -> {target_sink}; EQ node kept running."
        )
        return True

    def _set_default(self) -> bool:
        """
        Prefer wpctl when available.

        Without wpctl, keep the EQ fully usable without requiring an extra
        WirePlumber configuration. The direct PipeWire fallback marks the
        CyberDaemon EQ node as preferred, while the actual audio link remains
        managed by this class.
        """

        node_id = self._node_ids().get(
            self.NODE_NAME
        )

        if node_id is None:
            print(
                "[CyberDaemon EQ] "
                "EQ node ID not found."
            )
            return False

        wpctl = shutil.which("wpctl")

        if wpctl is not None:
            try:
                result = subprocess.run(
                    [
                        wpctl,
                        "set-default",
                        str(node_id),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=3.0,
                    check=False,
                )
            except (
                OSError,
                subprocess.SubprocessError,
            ) as exc:
                print(
                    "[CyberDaemon EQ] "
                    "wpctl unavailable:",
                    exc,
                )
            else:
                if result.returncode == 0:
                    return True

                print(
                    "[CyberDaemon EQ] "
                    "wpctl set-default failed:",
                    result.stderr.strip(),
                )

        # No hard WirePlumber dependency: keep our own PipeWire node
        # available and preferred without requiring user configuration.
        try:
            result = subprocess.run(
                [
                    "pw-cli",
                    "set-param",
                    str(node_id),
                    "Props",
                    json.dumps(
                        {
                            "priority.session": 2000,
                            "priority.driver": 2000,
                        }
                    ),
                ],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
        except (
            OSError,
            subprocess.SubprocessError,
        ) as exc:
            print(
                "[CyberDaemon EQ] "
                "PipeWire preference fallback failed:",
                exc,
            )
            return False

        if result.returncode != 0:
            print(
                "[CyberDaemon EQ] "
                "PipeWire preference fallback rejected:",
                result.stderr.strip(),
            )
            return False

        print(
            "[CyberDaemon EQ] "
            "Using direct PipeWire node preference "
            "(wpctl not available)."
        )

        return True

    def set_default(self) -> bool:
        """Make the CyberDaemon EQ sink the default output."""
        return self._set_default()

    def _update_live_gains(
        self,
        bands: tuple[float, ...],
    ) -> bool:
        """
        Update all EQ gains on the already-running filter chain.

        No PipeWire restart, no routing changes and no new filter graph.
        """
        node_id = self._node_ids().get(
            self.NODE_NAME
        )

        if node_id is None:
            print(
                "[CyberDaemon EQ] "
                "Live update: EQ node ID not found."
            )
            return False

        params: list[object] = []

        for index, gain in enumerate(
            bands,
            start=1,
        ):
            params.extend(
                [
                    f"eq_{index}:Gain",
                    float(gain),
                ]
            )

        payload = json.dumps(
            {
                "params": params,
            }
        )

        try:
            result = subprocess.run(
                [
                    "pw-cli",
                    "set-param",
                    str(node_id),
                    "Props",
                    payload,
                ],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
        except (
            OSError,
            subprocess.SubprocessError,
        ) as exc:
            print(
                "[CyberDaemon EQ] "
                "Live update failed:",
                exc,
            )
            return False

        if result.returncode != 0:
            print(
                "[CyberDaemon EQ] "
                "Live update rejected:",
                result.stderr.strip(),
            )
            return False

        self._state = EQState(
            bands
        )

        print(
            "[CyberDaemon EQ] "
            "Live gains updated:",
            list(bands),
        )

        return True
    # ================================================================
    # PUBLIC API
    # ================================================================

    def apply(
        self,
        bands: Iterable[float],
        target_sink: str | None = None,
        channels: int = 2,
    ) -> bool:
        """
        Apply a complete 10-band EQ curve.

        CyberDaemon keeps the application-facing EQ graph at eight channels
        while audio output is switched between the stereo downmix and HRIR
        branches. A downstream target change is handled by live link switching
        and never requires rebuilding the EQ node.
        """

        normalised = self._normalise_bands(
            bands
        )

        if channels not in (2, 8):
            raise ValueError("EQ channels must be 2 or 8.")

        if not self.available():
            print(
                "[CyberDaemon EQ] "
                "Required PipeWire tools are missing."
            )
            return False

        if target_sink is None:
            target_sink = self._find_hs80_sink()

            if target_sink is None:
                print(
                    "[CyberDaemon EQ] "
                    "HS80 MAX sink not found."
                )
                return False

        # ------------------------------------------------------------
        # LIVE UPDATE / LIVE ROUTE SWITCH
        # ------------------------------------------------------------
        # Keep the EQ sink and process alive when the channel layout is stable.
        # This is the critical part of seamless Surround toggling: applications
        # remain attached to the same eight-channel EQ capture node.
        if (
            self._process is not None
            and self._process.poll() is None
            and self._channels == channels
        ):
            if self._state.bands != normalised:
                if not self._update_live_gains(normalised):
                    print(
                        "[CyberDaemon EQ] Live EQ update failed; "
                        "keeping the current graph and route intact."
                    )
                    return False

            if self._target_sink != target_sink:
                if not self._switch_output_target(target_sink, channels):
                    print(
                        "[CyberDaemon EQ] Live route switch failed; "
                        "the existing EQ process was kept running."
                    )
                    return False

            self._state = EQState(normalised)
            print(
                "[CyberDaemon EQ] EQ graph kept running; "
                f"route={self._target_sink}; channels={channels}."
            )
            return True

        # ------------------------------------------------------------
        # FULL REBUILD (initial start or actual channel-layout change only)
        # ------------------------------------------------------------
        # Used for first start or an actual channel-layout change.
        self._stop_process()

        runtime_dir = os.environ.get(
            "XDG_RUNTIME_DIR"
        )

        fd, filename = tempfile.mkstemp(
            prefix="cyberdaemon-eq-",
            suffix=".conf",
            dir=runtime_dir or None,
            text=True,
        )

        os.close(fd)

        config_path = Path(filename)

        try:
            config_path.write_text(
                self._build_config(
                    normalised,
                    channels=channels,
                ),
                encoding="utf-8",
            )

        except OSError as exc:
            print(
                "[CyberDaemon EQ] "
                "Could not write config:",
                exc,
            )

            try:
                config_path.unlink(
                    missing_ok=True
                )
            except OSError:
                pass

            return False

        self._config_path = config_path

        if not self._start_process(
            config_path
        ):
            self._stop_process()
            return False

        if not self._wait_for_nodes():
            print(
                "[CyberDaemon EQ] "
                "Filter nodes did not appear."
            )

            self._stop_process()
            return False

        if not self._connect_output(
            target_sink,
            channels,
        ):
            self._stop_process()
            return False

        if not self._set_default():
            self._stop_process()
            return False

        self._state = EQState(
            normalised
        )

        self._target_sink = target_sink
        self._channels = channels

        print(
            "[CyberDaemon EQ] "
            "EQ active:",
            list(normalised),
        )

        print(
            "[CyberDaemon EQ] "
            "Target:",
            target_sink,
            "| Channels:",
            channels,
        )

        return True
    def apply_profile(
        self,
        profile,
    ) -> bool:
        """
        Apply the EQ curve stored in a CyberDaemon profile.
        """

        eq = getattr(
            profile,
            "eq",
            None,
        )

        bands = (
            getattr(
                eq,
                "bands",
                None,
            )
            if eq is not None
            else None
        )

        if bands is None:
            print(
                "[CyberDaemon EQ] "
                "Profile has no EQ bands:",
                getattr(
                    profile,
                    "name",
                    "<unknown>",
                ),
            )
            return False

        print(
            "[CyberDaemon EQ] "
            "Applying profile:",
            getattr(
                profile,
                "name",
                "<unknown>",
            ),
        )

        return self.apply(
            bands,
            target_sink=self._target_sink,
            channels=self._channels or 2,
        )

    def flat(self) -> bool:
        """
        Apply a completely flat EQ.
        """

        return self.apply(
            (0.0,) * len(EQ_FREQUENCIES),
            target_sink=self._target_sink,
            channels=self._channels or 2,
        )

    def stop(self) -> None:
        """
        Stop and remove the CyberDaemon EQ.
        """

        self._stop_process()


__all__ = [
    "EQ_FREQUENCIES",
    "EQState",
    "PipeWireEQ",
]