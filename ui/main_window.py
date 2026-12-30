from PySide6.QtCore import Qt, QSize, QTimer
import shutil
import subprocess
from PySide6.QtGui import QColor
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
    QMenu,
    QSystemTrayIcon,
)

from hardware.profiles import ProfileManager
from hardware.sound_library import SoundLibrary
from hardware.worker import HardwareWorker
from hardware.pipewire_eq import PipeWireEQ
from hardware.pipewire_surround import PipeWireSurround
from hardware.pipewire_stereo import PipeWireStereoDownmix
from hardware.firmware import FirmwareManager
from hardware.sidetone import SidetonePage
from .overview import OverviewPage
from .diagnostics_page import DiagnosticsPage
from .cyberdaemon_logo import asset
from .lighting import LightingPage
from .equalizer import EqualizerPage
from .profiles_page import ProfilesPage
from .sounds_page import SoundsPage
from hardware.sidetone import SidetonePage
from hardware.settings import SettingsPage
from .theme import (
    CYAN,
    GREEN,
    MAGENTA,
    TEXT_SECONDARY,
    apply_theme,
)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()

        self.setWindowTitle("CyberDaemon // HS80 MAX")
        self.setWindowIcon(
            QIcon(str(asset("cyberdaemon_emblem.png")))
        )
        self.resize(1200, 850)
        self.setMinimumSize(1000, 730)

        self._quitting = False

        apply_theme(QApplication.instance())

        self.pages = {}
        self.nav_buttons = {}

        self.hardware_worker = None
        self.profile_manager = ProfileManager()
        self.sound_library = SoundLibrary()
        self._last_microphone_muted = None
        self._sound_feedback_process = None
        self.pipewire_eq = PipeWireEQ()
        self.pipewire_surround = PipeWireSurround()
        self.pipewire_stereo = PipeWireStereoDownmix()

        self.firmware_manager = FirmwareManager()

        self._firmware_check_timer = QTimer(self)
        self._firmware_check_timer.setInterval(
            60 * 60 * 1000
        )
        self._firmware_check_timer.timeout.connect(
            self._automatic_firmware_check
        )
        self._firmware_check_timer.start()

        self._setup_tray()

        self._build_ui()
        self._start_hardware_worker()
        self._show_page("Overview")

        # Keep the Overview audio cards synchronized with the real
        # active profile and PipeWire processing state.
        self._audio_overview_timer = QTimer(self)
        self._audio_overview_timer.setInterval(1000)
        self._audio_overview_timer.timeout.connect(
            self._update_audio_overview
        )
        self._audio_overview_timer.start()
        self._update_audio_overview()
        self._update_auto_shutdown_overview()

        # Show the officially documented HS80 MAX receiver target immediately.
        settings_page = self.pages.get("Settings")
        if settings_page is not None:
            known = self.firmware_manager.known_latest_versions()
            receiver_latest = known.get("receiver")
            if receiver_latest:
                settings_page.set_firmware_versions(
                    receiver_latest=receiver_latest
                )

    # ========================================================
    # SYSTEM TRAY
    # ========================================================

    def _setup_tray(self):
        """Create the CyberDaemon system tray icon and menu."""

        self.tray_icon = QSystemTrayIcon(
            self.windowIcon(),
            self,
        )

        self.tray_icon.setToolTip(
            "CyberDaemon // HS80 MAX"
        )

        menu = QMenu(self)

        open_action = menu.addAction(
            "OPEN CYBERDAEMON"
        )
        open_action.triggered.connect(
            self._show_from_tray
        )

        menu.addSeparator()

        quit_action = menu.addAction(
            "EXIT CYBERDAEMON"
        )
        quit_action.triggered.connect(
            self._quit_from_tray
        )

        self.tray_icon.setContextMenu(menu)

        self.tray_icon.activated.connect(
            self._tray_activated
        )

        self.tray_icon.show()

    def _show_from_tray(self):
        """Restore the editor window."""

        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _tray_activated(self, reason):
        """Open the editor from the system tray."""

        if reason == QSystemTrayIcon.Trigger:
            self._show_from_tray()

    def _quit_from_tray(self):
        """Actually terminate CyberDaemon and leave no process behind."""

        self._quitting = True

        if hasattr(self, "tray_icon"):
            self.tray_icon.hide()

        # With setQuitOnLastWindowClosed(False), closing the main window
        # alone does NOT terminate QApplication. Explicitly quit the
        # event loop after the normal closeEvent shutdown path.
        self.close()

        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _notify_profile_switch(self, profile_name):
        """Show a short native notification for wheel profile changes."""

        if not hasattr(self, "tray_icon"):
            return

        self.tray_icon.showMessage(
            "CYBERDAEMON",
            f"PROFILE SWITCHED TO // {profile_name.upper()}",
            QSystemTrayIcon.Information,
            1600,
        )

    # ========================================================
    # HARDWARE
    # ========================================================

    def _start_hardware_worker(self):
        """Start background HS80 MAX hardware polling."""

        self.hardware_worker = HardwareWorker(self)

        self.hardware_worker.status_updated.connect(
            self._hardware_status_updated
        )

        self.hardware_worker.connection_changed.connect(
            self._hardware_connection_changed
        )

        self.hardware_worker.error.connect(
            self._hardware_error
        )

        self.hardware_worker.listener_data.connect(
            self._hardware_listener_data
        )

        if hasattr(self.hardware_worker, "volume_changed"):
            self.hardware_worker.volume_changed.connect(
                self._volume_changed
            )

        lighting_page = self.pages.get("Lighting")

        if lighting_page is not None:
            lighting_page.rgb_apply_requested.connect(
                self._lighting_apply_requested
            )
            mic_colors_signal = getattr(
                lighting_page,
                "mic_colors_apply_requested",
                None,
            )
            if mic_colors_signal is not None:
                mic_colors_signal.connect(
                    self._microphone_colors_apply_requested
                )

        # RGB edits made on the Profiles page must update the Lighting page
        # and the headset immediately. Both pages share the same ProfileManager,
        # but their widgets keep separate display state unless synchronized.
        profiles_page = self.pages.get("Profiles")
        if profiles_page is not None:
            profile_lighting_signal = getattr(
                profiles_page,
                "lighting_apply_requested",
                None,
            )
            if profile_lighting_signal is not None:
                profile_lighting_signal.connect(
                    self._profile_lighting_apply_requested
                )

        sidetone_page = self.pages.get("Sidetone")

        if sidetone_page is not None:
            sidetone_page.sidetone_apply_requested.connect(
                self.hardware_worker.set_sidetone
            )

            # The microphone boost is a global PipeWire input setting, not a
            # per-profile hardware control. Restore its saved value in the UI
            # without emitting a new command, then connect future slider edits.
            microphone_boost_signal = getattr(
                sidetone_page,
                "microphone_boost_apply_requested",
                None,
            )
            if microphone_boost_signal is not None:
                microphone_boost_signal.connect(
                    self.hardware_worker.set_microphone_boost
                )

            boost_value_setter = getattr(
                sidetone_page,
                "set_microphone_boost_value",
                None,
            )
            boost_value_getter = getattr(
                self.hardware_worker,
                "get_microphone_boost",
                None,
            )
            if callable(boost_value_setter) and callable(boost_value_getter):
                boost_value_setter(boost_value_getter())
        settings_page = self.pages.get("Settings")

        if settings_page is not None:
            settings_page.sleep_timer_changed.connect(
                self.hardware_worker.set_sleep_timer
            )
            settings_page.sleep_timer_changed.connect(
                lambda *_: self._update_auto_shutdown_overview()
            )

            auto_power_signal = getattr(
                settings_page,
                "auto_power_off_changed",
                None,
            )
            if auto_power_signal is not None:
                auto_power_signal.connect(
                    self.hardware_worker.set_auto_power_off
                )
                auto_power_signal.connect(
                    lambda *_: self._update_auto_shutdown_overview()
                )

            check_signal = getattr(
                settings_page,
                "firmware_check_requested",
                None,
            )
            if check_signal is not None:
                check_signal.connect(
                    self._manual_firmware_check
                )

            update_signal = getattr(
                settings_page,
                "firmware_update_requested",
                None,
            )
            if update_signal is not None:
                update_signal.connect(
                    self._firmware_update_requested
                )

        self.hardware_worker.start()

    def _hardware_status_updated(self, status):
        """Forward live hardware data to the overview."""

        overview = self.pages.get("Overview")

        if overview is not None:
            overview.update_status(status)

        firmware = getattr(
            status,
            "firmware",
            None,
        )

        if firmware:
            self.firmware_manager.headset_info.current = str(
                firmware
            )

            settings_page = self.pages.get("Settings")
            if settings_page is not None:
                setter = getattr(
                    settings_page,
                    "set_firmware_versions",
                    None,
                )
                if callable(setter):
                    setter(
                        current=str(firmware)
                    )

    def _hardware_connection_changed(self, connected):
        """Update connection indicators."""

        overview = self.pages.get("Overview")

        if overview is not None:
            overview.set_connection_status(connected)

        if connected:
            self._set_topbar_status(
                "●  CONNECTED",
                GREEN,
            )

            settings_page = self.pages.get("Settings")
            if settings_page is not None:
                set_hardware_available = getattr(
                    settings_page,
                    "set_hardware_available",
                    None,
                )
                if callable(set_hardware_available):
                    set_hardware_available(True)
                set_hardware_online = getattr(
                    settings_page,
                    "set_hardware_online",
                    None,
                )
                if callable(set_hardware_online):
                    set_hardware_online(True)

            self._restore_active_profile()

            # Give FirmwareManager the same live HID objects already owned
            # by HardwareWorker. No second HID connection is opened.
            self.firmware_manager.headset = (
                getattr(
                    self.hardware_worker,
                    "headset",
                    None,
                )
            )
            self.firmware_manager.receiver = (
                getattr(
                    self.hardware_worker,
                    "receiver",
                    None,
                )
            )

            settings_page = self.pages.get("Settings")

            if settings_page is not None:

                auto_power_off_enabled = True
                enabled_getter = getattr(
                    settings_page,
                    "auto_power_off_enabled",
                    None,
                )
                if callable(enabled_getter):
                    auto_power_off_enabled = bool(enabled_getter())

                self.hardware_worker.set_auto_power_off(
                    auto_power_off_enabled
                )

                if auto_power_off_enabled:
                    self.hardware_worker.set_sleep_timer(
                        settings_page.current_sleep_timer()
                    )
        else:
            # Ignore a new initial-state report after reconnect; it is not a
            # user-operated boom-arm transition and should not play feedback.
            self._last_microphone_muted = None
            self._set_topbar_status(
                "●  DISCONNECTED",
                MAGENTA,
            )

            settings_page = self.pages.get("Settings")
            if settings_page is not None:
                set_hardware_available = getattr(
                    settings_page,
                    "set_hardware_available",
                    None,
                )
                if callable(set_hardware_available):
                    set_hardware_available(False)
                set_hardware_online = getattr(
                    settings_page,
                    "set_hardware_online",
                    None,
                )
                if callable(set_hardware_online):
                    set_hardware_online(False)

    # ========================================================
    # FIRMWARE
    # ========================================================

    def _read_firmware_versions_live(self):
        """Read both firmware versions through the existing Bragi receiver handle."""

        headset = getattr(self.hardware_worker, "headset", None)
        receiver = getattr(self.hardware_worker, "receiver", None)

        self.firmware_manager.headset = headset
        self.firmware_manager.receiver = receiver

        # FirmwareManager owns the confirmed Bragi parsing and child routing:
        # headset = child 1, wireless receiver = child 0.
        versions = self.firmware_manager.read_current_versions()

        headset_version = versions.get("headset")
        receiver_version = versions.get("receiver")

        if headset_version:
            print(
                "[CyberDaemon Firmware] Headset firmware:",
                headset_version,
            )
        else:
            print(
                "[CyberDaemon Firmware] Headset read failed:",
                self.firmware_manager.headset_info.error,
            )

        if receiver_version:
            print(
                "[CyberDaemon Firmware] Receiver firmware:",
                receiver_version,
            )
        else:
            print(
                "[CyberDaemon Firmware] Receiver read failed:",
                self.firmware_manager.receiver_info.error,
            )

        return headset_version, receiver_version

    def _update_firmware_current_from_hardware(self):
        """Use the firmware value already read by HardwareWorker."""

        worker = self.hardware_worker
        headset = getattr(
            worker,
            "headset",
            None,
        )

        if headset is None:
            return None

        version = getattr(
            headset.status,
            "firmware",
            None,
        )

        if version:
            self.firmware_manager.headset_info.current = str(
                version
            )

        return version

    def _manual_firmware_check(self):
        """Handle the Settings manual firmware check."""

        current = (
            self._update_firmware_current_from_hardware()
        )

        headset_current, receiver_current = (
            self._read_firmware_versions_live()
        )

        if headset_current:
            current = headset_current

        settings_page = self.pages.get("Settings")

        if settings_page is not None:
            settings_page.set_firmware_versions(
                current=(
                    str(current)
                    if current
                    else None
                ),
                receiver_current=(
                    str(receiver_current)
                    if receiver_current
                    else None
                ),
            )

        if receiver_current:
            self.firmware_manager.receiver_info.current = str(
                receiver_current
            )

        known = self.firmware_manager.known_latest_versions()

        # Official receiver target only; headset latest remains unavailable
        # until the actual Corsair metadata source is identified.
        result = self.firmware_manager.check_for_updates(
            headset_latest=None,
            receiver_latest=known.get("receiver"),
        )

        if settings_page is not None:
            headset_info, receiver_info = result

            settings_page.set_firmware_versions(
                current=str(current) if current else None,
                receiver_latest=receiver_info.latest,
            )

            headset_status = (
                "LATEST SOURCE PENDING"
                if headset_info.latest is None
                else headset_info.status
            )

            receiver_status = receiver_info.status

            settings_page.set_firmware_status(
                headset_status,
                receiver_status,
            )

            settings_page.finish_firmware_check(
                True,
                (
                    "CHECK COMPLETE // "
                    f"RECEIVER {receiver_status}"
                ),
            )

    def _automatic_firmware_check(self):
        """Run the scheduled 12-hour check hook."""

        if not self.firmware_manager.automatic_check_due():
            return

        current = (
            self._update_firmware_current_from_hardware()
        )

        settings_page = self.pages.get("Settings")

        if settings_page is not None and current:
            settings_page.set_firmware_versions(
                current=str(current)
            )

        known = self.firmware_manager.known_latest_versions()

        self.firmware_manager.check_for_updates(
            headset_latest=None,
            receiver_latest=known.get("receiver"),
        )

        self.firmware_manager.mark_automatic_check()

        # Notify only when the comparison establishes an actual update.
        for component, latest in (
            self.firmware_manager.get_new_update_notifications()
        ):
            if hasattr(self, "tray_icon"):
                self.tray_icon.showMessage(
                    "CYBERDAEMON",
                    (
                        f"NEW FIRMWARE AVAILABLE // "
                        f"{component} {latest}"
                    ),
                    QSystemTrayIcon.Information,
                    5000,
                )

    def _firmware_update_requested(
        self,
        current_version,
        latest_version,
    ):
        """Safe placeholder until the real Corsair flasher is ready."""

        del current_version
        del latest_version

        settings_page = self.pages.get("Settings")
        if settings_page is not None:
            settings_page.finish_firmware_update(
                False,
                "FLASHER NOT READY",
            )

    def _volume_changed(self, value):
        """Forward live system volume changes to the overview."""
        overview = self.pages.get("Overview")
        if overview is None:
            return

        setter = getattr(overview, "set_volume", None)
        if callable(setter):
            setter(int(value))
        else:
            # Current Overview already polls PipeWire every 250 ms.
            # Trigger an immediate refresh when the worker changes volume.
            refresh = getattr(overview, "update_system_volume", None)
            if callable(refresh):
                refresh()

    def _update_auto_shutdown_overview(self):
        """Keep the Overview auto-shutdown value synchronized with Settings."""
        overview = self.pages.get("Overview")
        settings_page = self.pages.get("Settings")
        if overview is None or settings_page is None:
            return

        setter = getattr(
            overview,
            "set_auto_shutdown_status",
            None,
        )
        enabled_getter = getattr(
            settings_page,
            "auto_power_off_enabled",
            None,
        )
        timer_getter = getattr(
            settings_page,
            "current_sleep_timer",
            None,
        )

        if not callable(setter) or not callable(enabled_getter):
            return

        try:
            enabled = bool(enabled_getter())
            minutes = timer_getter() if enabled and callable(timer_getter) else None
            setter(enabled, minutes)
        except Exception as exc:
            print(
                "[CyberDaemon] Could not update Auto-Shutdown Overview:",
                exc,
            )

    def _update_audio_overview(self):
        """Refresh Overview cards from the active profile and live PipeWire state."""
        overview = self.pages.get("Overview")
        if overview is None:
            return

        chain_setter = getattr(
            overview,
            "set_audio_chain_status",
            None,
        )
        config_setter = getattr(
            overview,
            "set_audio_configuration",
            None,
        )
        if not callable(chain_setter) or not callable(config_setter):
            return

        try:
            profile = self.profile_manager.current_profile
        except Exception as exc:
            print("[CyberDaemon] Could not read active profile for Overview:", exc)
            return

        # EQ is considered active only while its managed PipeWire process
        # is running and a successful target sink has been selected.
        eq_process = getattr(self.pipewire_eq, "_process", None)
        eq_running = (
            eq_process is not None
            and eq_process.poll() is None
            and bool(self.pipewire_eq.target_sink)
        )

        surround_running = bool(self.pipewire_surround.active)
        stereo_running = bool(self.pipewire_stereo.active)

        surround_settings = getattr(profile, "surround", None)
        surround_requested = bool(
            getattr(surround_settings, "enabled", False)
        )

        if surround_running and surround_requested:
            surround_status = "ON"
        elif not surround_requested and not surround_running:
            surround_status = "OFF"
        else:
            surround_status = "UNAVAILABLE"

        try:
            hrir_path = self.pipewire_surround._find_hrir()
            hrir_available = hrir_path is not None and hrir_path.is_file()
        except Exception as exc:
            print("[CyberDaemon] Could not verify HRIR file for Overview:", exc)
            hrir_available = False

        profiles_page = self.pages.get("Profiles")
        if profiles_page is not None:
            availability_setter = getattr(
                profiles_page,
                "set_surround_available",
                None,
            )
            if callable(availability_setter):
                availability_setter(hrir_available)

        if surround_running and hrir_available:
            hrir_status = "LOADED"
        elif hrir_available:
            hrir_status = "READY"
        else:
            hrir_status = "NOT FOUND"

        dsp_active = eq_running and (
            (surround_running and surround_requested)
            or stereo_running
        )

        chain_setter(
            equalizer="ACTIVE" if eq_running else "INACTIVE",
            surround=surround_status,
            hrir=hrir_status,
            pipewire_dsp="ACTIVE" if dsp_active else "INACTIVE",
        )

        lfe_gain = getattr(surround_settings, "lfe_gain", 0.0)
        try:
            lfe_text = f"+{float(lfe_gain):g} dB"
        except (TypeError, ValueError):
            lfe_text = "NOT VERIFIED"

        try:
            sidetone = f"{int(profile.sidetone)} %"
        except (AttributeError, TypeError, ValueError):
            sidetone = "NOT VERIFIED"

        config_setter(
            active_profile=str(getattr(profile, "name", "NOT VERIFIED")),
            lfe_bass=lfe_text,
            sidetone=sidetone,
        )

    def _equalizer_changed(self, preset, bands):
        """Apply live EQ edits using the profile's complete audio route."""
        profile = self.profile_manager.current_profile
        try:
            ok = self._apply_audio_chain(profile, bands)
            if ok:
                print(
                    "[CyberDaemon] Live EQ updated:",
                    profile.name,
                    preset,
                    list(bands[:10]),
                )
            else:
                print("[CyberDaemon] Live audio-chain update returned False.")
        except Exception as exc:
            print("[CyberDaemon] Live EQ update failed:", exc)

    def _restore_active_profile(self):
        profile = self.profile_manager.current_profile
        print(
            "[CyberDaemon] Restoring active profile:",
            profile.name,
        )
        self._load_profile_everywhere(profile, apply_hardware=True)

    def _load_profile_everywhere(self, profile, apply_hardware=True):
        equalizer_page = self.pages.get("Equalizer")
        if equalizer_page is not None:
            loader = getattr(equalizer_page, "load_profile", None)
            if callable(loader):
                loader(profile)
        sidetone_page = self.pages.get("Sidetone")
        if sidetone_page is not None:
            loader = getattr(sidetone_page, "load_profile", None)
            if callable(loader):
                loader(profile)
        lighting_page = self.pages.get("Lighting")
        if lighting_page is not None:
            lighting_page.load_profile(profile)

        profiles_page = self.pages.get("Profiles")
        if profiles_page is not None:
            refresh = getattr(profiles_page, "refresh_profiles", None)
            if callable(refresh):
                refresh(select_current=True)
            editor = getattr(profiles_page, "_load_profile_into_editor", None)
            if callable(editor):
                editor(profile)

        self._update_profile_ui()

        sounds_page = self.pages.get("Sounds")
        if sounds_page is not None:
            updater = getattr(sounds_page, "update_active_profile", None)
            if callable(updater):
                updater(profile)

        # Profile-owned microphone settings are restored whenever a profile
        # becomes active. Inactive profile edits are never sent to hardware.
        if apply_hardware and self.hardware_worker is not None:
            try:
                self.hardware_worker.set_sidetone(int(profile.sidetone))
            except Exception as exc:
                print("[CyberDaemon] Profile sidetone apply failed:", exc)
            try:
                self.hardware_worker.set_microphone_boost(
                    int(getattr(profile, "microphone_boost_percent", 0))
                )
            except Exception as exc:
                print("[CyberDaemon] Profile microphone boost apply failed:", exc)

        # EQ remains the permanent default sink. With Surround enabled,
        # the complete eight-channel EQ output feeds the eight-channel
        # Surround input; only Surround's final HRIR output is stereo.
        self._apply_audio_chain(profile, profile.eq.bands)

        if apply_hardware and self.hardware_worker is not None:
            color = QColor(profile.rgb.color)
            if color.isValid():
                self._lighting_apply_requested(
                    color.red(),
                    color.green(),
                    color.blue(),
                    profile.rgb.brightness,
                    profile.rgb.effect,
                )

    def _apply_audio_chain(self, profile, bands) -> bool:
        """Apply Surround when available, otherwise keep EQ active via stereo downmix."""
        surround_settings = getattr(profile, "surround", None)
        surround_enabled = bool(
            getattr(surround_settings, "enabled", False)
        )
        lfe_gain = getattr(surround_settings, "lfe_gain", 0.0)

        try:
            self.pipewire_surround.set_lfe_gain(lfe_gain)
        except Exception as exc:
            print("[CyberDaemon] Could not set Surround LFE gain:", exc)

        # Both routes use the same physical endpoint. The EQ stays eight-channel
        # and feeds either the HRIR Surround branch or the stereo downmix branch.
        try:
            physical_target = self.pipewire_surround._find_hs80_sink()
        except Exception as exc:
            print("[CyberDaemon] Could not find HS80 output:", exc)
            physical_target = None
        if not physical_target:
            print("[CyberDaemon] HS80 MAX output not found; current audio route kept.")
            return False

        old_eq_target = self.pipewire_eq.target_sink
        surround_was_active = self.pipewire_surround.active
        stereo_was_active = self.pipewire_stereo.active

        if surround_enabled:
            # Prepare the HRIR branch first. The EQ is switched only after its
            # eight input ports and stereo physical output have appeared.
            try:
                if self.pipewire_surround.active:
                    surround_ok = self.pipewire_surround.ensure_target(physical_target)
                else:
                    surround_ok = self.pipewire_surround.start(physical_target)
            except Exception as exc:
                print("[CyberDaemon] Surround start failed:", exc)
                surround_ok = False

            if surround_ok:
                eq_ok = bool(
                    self.pipewire_eq.apply(
                        bands,
                        target_sink=self.pipewire_surround.INPUT_NAME,
                        channels=8,
                    )
                )
                if not eq_ok:
                    print("[CyberDaemon] Could not switch live EQ route to Surround.")
                    # Leave the old route untouched; remove only a newly started
                    # HRIR branch if the EQ could not be connected to it.
                    if not surround_was_active and old_eq_target != self.pipewire_surround.INPUT_NAME:
                        self.pipewire_surround.stop()
                    return False

                # Once the EQ is feeding HRIR, the bypass branch is no longer needed.
                if self.pipewire_stereo.active:
                    self.pipewire_stereo.stop()
                print(
                    "[CyberDaemon] Audio route switched live: "
                    "EQ 8ch -> Surround 8ch -> HS80 2ch; EQ/browser stream kept running."
                )
                return True

            # Missing or unusable HRIR must not disable the equalizer or silence
            # the headset. Fall through to the same stereo downmix used when
            # Surround is intentionally disabled. The profile's Surround setting
            # remains enabled so it can become active automatically once a valid
            # HRIR file is installed.
            print(
                "[CyberDaemon] Surround unavailable; falling back to "
                "EQ 8ch -> Stereo Downmix 8ch -> HS80 2ch."
            )

        # Surround OFF, or requested but unavailable: prepare the eight-to-two
        # channel downmix branch. This preserves multichannel content and avoids
        # rebuilding the EQ sink.
        try:
            if self.pipewire_stereo.active:
                stereo_ok = self.pipewire_stereo.ensure_target(physical_target)
            else:
                stereo_ok = self.pipewire_stereo.start(physical_target)
        except Exception as exc:
            print("[CyberDaemon] Stereo downmix start failed:", exc)
            stereo_ok = False

        if not stereo_ok:
            print("[CyberDaemon] Stereo downmix unavailable; previous route kept.")
            return False

        eq_ok = bool(
            self.pipewire_eq.apply(
                bands,
                target_sink=self.pipewire_stereo.INPUT_NAME,
                channels=8,
            )
        )
        if not eq_ok:
            print("[CyberDaemon] Could not switch live EQ route to stereo downmix.")
            # If the branch was newly created but could not be selected, remove
            # it and leave the currently selected route intact.
            if not stereo_was_active and old_eq_target != self.pipewire_stereo.INPUT_NAME:
                self.pipewire_stereo.stop()
            return False

        if self.pipewire_surround.active:
            self.pipewire_surround.stop()

        if surround_enabled:
            print(
                "[CyberDaemon] Surround requested but unavailable; "
                "stereo fallback active: EQ 8ch -> Stereo Downmix 8ch -> HS80 2ch."
            )
        else:
            print(
                "[CyberDaemon] Audio route switched live: "
                "EQ 8ch -> Stereo Downmix 8ch -> HS80 2ch; EQ/browser stream kept running."
            )
        return True

    def _sync_surround(self, profile, eq_ok=True):
        """Compatibility wrapper for existing callers."""
        if not eq_ok:
            if self.pipewire_surround.active:
                self.pipewire_surround.stop()
            return False
        return self._apply_audio_chain(profile, profile.eq.bands)

    def _surround_changed(self, profile, enabled):
        """Apply a live Surround toggle from the Profiles page."""
        profiles_page = self.pages.get("Profiles")
        if profiles_page is None or profile is None:
            return

        # Editing a non-active profile only changes its saved state.
        try:
            is_active = (
                self.profile_manager.profiles.index(profile)
                == self.profile_manager.current_index
            )
        except ValueError:
            return

        if not is_active:
            return

        if not self._apply_audio_chain(profile, profile.eq.bands):
            if enabled:
                profiles_page.set_surround_enabled(
                    False,
                    save=True,
                    profile=profile,
                )

    def _lfe_gain_changed(self, profile, gain_db):
        """Apply the LFE bass boost through a live control; keep audio nodes intact."""
        if profile is not self.profile_manager.current_profile:
            return

        surround_settings = getattr(profile, "surround", None)
        if not bool(getattr(surround_settings, "enabled", False)):
            # The profile value is already saved by ProfilesPage. It will be
            # applied when Surround is next started.
            return

        try:
            if self.pipewire_surround.set_lfe_gain(gain_db):
                print(
                    f"[CyberDaemon] LFE bass boost changed live to +{float(gain_db):g} dB."
                )
            else:
                print(
                    "[CyberDaemon] LFE bass boost could not be changed live; "
                    "the Surround filter-chain was left running."
                )
        except Exception as exc:
            print("[CyberDaemon] Live LFE gain update failed:", exc)

    def _hardware_error(self, message):
        """Handle hardware errors."""

        print(f"[CyberDaemon] Hardware error: {message}")

        self._set_topbar_status(
            "●  ERROR",
            MAGENTA,
        )

    def _profile_lighting_apply_requested(
        self,
        red,
        green,
        blue,
        brightness,
        effect,
    ):
        """Synchronize RGB edits from Profiles into Lighting and the headset."""
        profile = self.profile_manager.current_profile
        lighting_page = self.pages.get("Lighting")

        if lighting_page is not None:
            loader = getattr(lighting_page, "load_profile", None)
            if callable(loader):
                # load_profile also emits the normal Lighting hardware signal.
                # Block page signals here so this update is applied exactly once
                # through the explicit call below, without changing its UI logic.
                previous_block_state = lighting_page.blockSignals(True)
                try:
                    loader(profile)
                finally:
                    lighting_page.blockSignals(previous_block_state)

        self._lighting_apply_requested(
            red,
            green,
            blue,
            brightness,
            effect,
        )

    def _lighting_apply_requested(
        self,
        red,
        green,
        blue,
        brightness,
        effect,
    ):
        """Queue the selected lighting state and synchronize Profiles UI."""

        # Lighting edits already update the shared ProfileManager. Reflect the
        # new values in the Profiles editor when it is currently showing the
        # active profile; never replace the editor for a different profile.
        profiles_page = self.pages.get("Profiles")
        active_profile = self.profile_manager.current_profile
        if (
            profiles_page is not None
            and getattr(profiles_page, "_selected_profile", None)
            is active_profile
        ):
            editor_loader = getattr(
                profiles_page,
                "_load_profile_into_editor",
                None,
            )
            if callable(editor_loader):
                editor_loader(active_profile)

        print(
            "[CyberDaemon] Lighting apply requested:",
            f"R={red}",
            f"G={green}",
            f"B={blue}",
            f"Brightness={brightness}",
            f"Effect={effect}",
        )

        if self.hardware_worker is None:
            print(
                "[CyberDaemon] Lighting apply failed: "
                "hardware worker is not available."
            )
            return

        if not self.hardware_worker.isRunning():
            print(
                "[CyberDaemon] Lighting apply failed: "
                "hardware worker is not running."
            )
            return

        self.hardware_worker.apply_rgb(
            red,
            green,
            blue,
            brightness,
            effect,
        )

    def _microphone_colors_apply_requested(
        self,
        muted_color,
        active_color,
    ):
        """Apply the two profile-specific microphone boom indicator colors."""
        if self.hardware_worker is None or not self.hardware_worker.isRunning():
            print(
                "[CyberDaemon] Microphone RGB apply skipped: "
                "hardware worker is not running."
            )
            return

        self.hardware_worker.apply_mic_indicator_colors(
            muted_color,
            active_color,
        )

    def _hardware_listener_data(self, data):
        """Handle asynchronous HS80 MAX hardware events."""

        if len(data) < 4:
            return

        # HS80 MAX microphone boom state notification (property 0xA6).
        # The first report establishes the initial state; only real transitions
        # generate a sound, so reconnect/startup notifications stay silent.
        if (
            len(data) >= 6
            and data[0] == 0x03
            and data[1] == 0x01
            and data[2] == 0x01
            and data[3] == 0xA6
        ):
            muted = data[5] != 0
            previous = self._last_microphone_muted
            self._last_microphone_muted = bool(muted)
            if previous is not None and bool(previous) != bool(muted):
                self._play_microphone_feedback(bool(muted))

        # ----------------------------------------------------
        # Scroll wheel press
        # ----------------------------------------------------
        #
        # HS80 MAX:
        #   03 01 02 01 ... = press
        #   03 01 02 00 ... = release
        #
        # Only react to the press.
        #

        if (
            data[0] == 0x03
            and data[1] == 0x01
            and data[2] == 0x02
            and data[3] == 0x01
        ):
            profile = self.profile_manager.next_profile()

            print(
                f"[CyberDaemon] Active profile: "
                f"{profile.name}"
            )

            self._notify_profile_switch(
                profile.name
            )

            self._load_profile_everywhere(
                profile,
                apply_hardware=True,
            )

    def _play_microphone_feedback(self, microphone_muted):
        """Play the active profile's microphone-state WAV cue."""
        profile = self.profile_manager.current_profile
        sound_id = str(getattr(profile, "sound_id", "") or "")
        sound_file = self.sound_library.resolve_sound_file(
            sound_id,
            bool(microphone_muted),
        )

        if sound_file is None or not sound_file.is_file():
            print(
                "[CyberDaemon SOUNDS] No available cue for profile:",
                profile.name,
                sound_id,
            )
            return

        player = shutil.which("pw-play") or shutil.which("paplay")
        if player is None:
            print("[CyberDaemon SOUNDS] Neither pw-play nor paplay is available.")
            return

        previous = self._sound_feedback_process
        self._sound_feedback_process = None
        if previous is not None and previous.poll() is None:
            try:
                previous.terminate()
            except OSError:
                pass

        try:
            self._sound_feedback_process = subprocess.Popen(
                [player, str(sound_file)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            print(
                "[CyberDaemon SOUNDS] Playing:",
                profile.name,
                "MIC MUTED" if microphone_muted else "MIC ACTIVE",
                sound_file.name,
            )
        except OSError as exc:
            print("[CyberDaemon SOUNDS] Playback failed:", exc)

    def _profile_sound_changed(self, profile, sound_id):
        """Refresh sound status when the active profile changes its pack."""
        if profile is self.profile_manager.current_profile:
            print(
                "[CyberDaemon SOUNDS] Active profile sound changed:",
                profile.name,
                sound_id,
            )
        sounds_page = self.pages.get("Sounds")
        if sounds_page is not None:
            sounds_page.update_active_profile(self.profile_manager.current_profile)

    # ========================================================
    # UI
    # ========================================================

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)

        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        main_layout.addWidget(
            self._create_topbar()
        )

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        body.addWidget(
            self._create_sidebar()
        )

        self.stack = QStackedWidget()
        body.addWidget(
            self.stack,
            1,
        )

        main_layout.addLayout(
            body,
            1,
        )

        self._create_pages()

    # ========================================================
    # TOP BAR
    # ========================================================

    def _create_topbar(self):
        frame = QFrame()
        frame.setObjectName("topbar")
        frame.setFixedHeight(84)

        layout = QHBoxLayout(frame)
        layout.setContentsMargins(
            24,
            0,
            24,
            0,
        )

        brand = QLabel()
        brand.setObjectName("brand")
        brand.setFixedSize(330, 72)
        brand.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        brand_pixmap = QPixmap(str(asset("cyberdaemon_wordmark.png")))
        if not brand_pixmap.isNull():
            brand.setPixmap(
                brand_pixmap.scaled(
                    325,
                    72,
                    Qt.KeepAspectRatio,
                    Qt.SmoothTransformation,
                )
            )

        separator = QLabel("//")
        separator.setStyleSheet(
            f"color: {MAGENTA}; "
            "font-size: 13px; "
            "font-weight: 700;"
        )

        device = QLabel("HS80 MAX")
        device.setStyleSheet(
            f"color: {TEXT_SECONDARY}; "
            "font-size: 16px; "
            "font-weight: 800;"
            "letter-spacing: 1px;"
        )

        layout.addWidget(brand)
        layout.addSpacing(10)
        layout.addWidget(separator)
        layout.addSpacing(10)
        layout.addWidget(device)

        layout.addStretch()

        self.topbar_status = QLabel(
            "●  CHECKING"
        )
        self.topbar_status.setStyleSheet(
            f"color: {CYAN}; "
            "font-size: 10px; "
            "font-weight: 800;"
        )

        receiver = QLabel("USB RECEIVER")
        receiver.setStyleSheet(
            f"color: {CYAN}; "
            "font-size: 10px; "
            "font-weight: 700;"
        )

        layout.addWidget(
            self.topbar_status
        )
        layout.addSpacing(24)
        layout.addWidget(receiver)

        return frame

    def _set_topbar_status(self, text, color):
        self.topbar_status.setText(text)

        self.topbar_status.setStyleSheet(
            f"color: {color}; "
            "font-size: 10px; "
            "font-weight: 800;"
        )

    # ========================================================
    # SIDEBAR
    # ========================================================

    def _create_sidebar(self):
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(210)

        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(
            14,
            20,
            10,
            20,
        )
        layout.setSpacing(3)

        self._add_section(
            layout,
            "SYSTEM",
        )

        self._add_nav(
            layout,
            "Overview",
            "OVERVIEW",
        )

        self._add_nav(
            layout,
            "Diagnostics",
            "DIAGNOSTICS",
        )

        self._add_section(
            layout,
            "AUDIO",
        )

        self._add_nav(
            layout,
            "Equalizer",
            "EQUALIZER",
        )

        self._add_nav(
            layout,
            "Sidetone",
            "MIC & SIDETONE",
        )

        self._add_nav(
            layout,
            "Sounds",
            "SOUNDS",
        )

        self._add_section(
            layout,
            "LIGHTING",
        )

        self._add_nav(
            layout,
            "Lighting",
            "LIGHTING",
        )

        self._add_section(
            layout,
            "INPUT",
        )

        self._add_nav(

            layout,

            "Settings",

            "SETTINGS",

        )

        self._add_section(
            layout,
            "PROFILES",
        )

        self._add_nav(
            layout,
            "Profiles",
            "PROFILES",
        )

        layout.addStretch()

        footer_row = QHBoxLayout()
        footer_row.setSpacing(7)

        tux = QSvgWidget(str(asset("linux_tux.svg")))
        tux.setFixedSize(24, 24)

        footer = QLabel(
            "CYBERDAEMON // LINUX"
            "<br>"
            "© 2026 Talrunya"
        )

        footer.setStyleSheet(
            f"color: {TEXT_SECONDARY}; "
            "font-size: 9px; "
            "font-weight: 700;"
        )

        footer_row.addWidget(tux)
        footer_row.addWidget(footer)
        footer_row.addStretch()
        layout.addLayout(footer_row)

        return sidebar

    def _add_section(self, layout, title):
        label = QLabel(title)

        label.setObjectName(
            "eyebrow"
        )

        label.setContentsMargins(
            4,
            10,
            0,
            4,
        )

        layout.addWidget(label)

    def _add_nav(
        self,
        layout,
        page_name,
        text,
    ):
        button = QPushButton(text)

        icon_name = {
            "Overview": "icon_overview.svg",
            "Diagnostics": "icon_diagnostics.svg",
            "Equalizer": "icon_equalizer.svg",
            "Sidetone": "icon_sidetone.svg",
            "Sounds": "icon_headphones.svg",
            "Lighting": "icon_lighting.svg",
            "Settings": "icon_settings.svg",
            "Profiles": "icon_profiles.svg",
        }.get(page_name)

        if icon_name:
            button.setIcon(QIcon(str(asset(icon_name))))
            button.setIconSize(QSize(22, 22))

        button.setObjectName("nav")
        button.setCheckable(True)
        button.setCursor(
            Qt.PointingHandCursor
        )

        button.clicked.connect(
            lambda checked=False,
            name=page_name:
            self._show_page(name)
        )

        layout.addWidget(button)

        self.nav_buttons[
            page_name
        ] = button

    # ========================================================
    # PAGES
    # ========================================================

    def _create_pages(self):
        # ----------------------------------------------------
        # Overview
        # ----------------------------------------------------
        overview = OverviewPage()
        self.pages["Overview"] = overview
        self.stack.addWidget(overview)

        # ----------------------------------------------------
        # Diagnostics
        # ----------------------------------------------------
        diagnostics = DiagnosticsPage()
        self.pages["Diagnostics"] = diagnostics
        self.stack.addWidget(diagnostics)

        # ----------------------------------------------------
        # Equalizer
        # ----------------------------------------------------
        equalizer = EqualizerPage(
            profile_manager=self.profile_manager
        )
        self.pages["Equalizer"] = equalizer
        self.stack.addWidget(equalizer)
        equalizer.eq_changed.connect(
            self._equalizer_changed
        )

        # ----------------------------------------------------
        # Sidetone / Microphone / Buttons
        # ----------------------------------------------------
        # ----------------------------------------------------
      
        sidetone_page = SidetonePage(
            profile_manager=self.profile_manager
        )

        self.pages["Sidetone"] = sidetone_page
        self.stack.addWidget(sidetone_page)

        # ----------------------------------------------------
        # Sounds
        # ----------------------------------------------------
        sounds_page = SoundsPage(
            profile_manager=self.profile_manager,
            sound_library=self.sound_library,
        )
        self.pages["Sounds"] = sounds_page
        self.stack.addWidget(sounds_page)

        # ----------------------------------------------------
        # Settings
        # ----------------------------------------------------
        settings_page = SettingsPage()
        self.pages["Settings"] = settings_page
        self.stack.addWidget(settings_page)

        # Power controls are only usable while the headset is connected.
        set_hardware_available = getattr(
            settings_page,
            "set_hardware_available",
            None,
        )
        if callable(set_hardware_available):
            set_hardware_available(False)

        

        # ----------------------------------------------------
        # Lighting
        # ----------------------------------------------------
        lighting_page = LightingPage(
            profile_manager=self.profile_manager
        )
        self.pages["Lighting"] = lighting_page
        self.stack.addWidget(lighting_page)

        # ----------------------------------------------------
        # Profiles
        # ----------------------------------------------------
        profiles_page = ProfilesPage(
            profile_manager=self.profile_manager,
            sound_library=self.sound_library,
        )
        self.pages["Profiles"] = profiles_page
        self.stack.addWidget(profiles_page)

        profiles_page.profile_activated.connect(
            self._profile_page_activated
        )
        profiles_page.surround_changed.connect(
            self._surround_changed
        )
        profiles_page.lfe_gain_changed.connect(
            self._lfe_gain_changed
        )

        if hasattr(profiles_page, "sound_changed"):
            profiles_page.sound_changed.connect(
                self._profile_sound_changed
            )

        if hasattr(profiles_page, "sidetone_changed"):
            profiles_page.sidetone_changed.connect(
                lambda profile, value: (
                    self.hardware_worker.set_sidetone(value)
                    if self.hardware_worker is not None
                    else None
                )
            )

        if hasattr(profiles_page, "microphone_boost_changed"):
            profiles_page.microphone_boost_changed.connect(
                lambda profile, value: (
                    self.hardware_worker.set_microphone_boost(value)
                    if self.hardware_worker is not None
                    else None
                )
            )

        sounds_page = self.pages.get("Sounds")
        if sounds_page is not None and hasattr(sounds_page, "library_changed"):
            sounds_page.library_changed.connect(
                profiles_page.refresh_sound_library
            )

    def _create_placeholder_page(
        self,
        title,
        subtitle,
    ):
        page = QWidget()

        layout = QVBoxLayout(page)

        layout.setContentsMargins(
            30,
            28,
            30,
            28,
        )

        layout.setSpacing(8)

        title_label = QLabel(title)
        title_label.setObjectName(
            "pageTitle"
        )

        subtitle_label = QLabel(
            subtitle
        )

        subtitle_label.setObjectName(
            "eyebrow"
        )

        layout.addWidget(
            title_label
        )

        layout.addWidget(
            subtitle_label
        )

        layout.addSpacing(20)

        card = QFrame()
        card.setObjectName("card")

        card_layout = QVBoxLayout(card)

        card_layout.setContentsMargins(
            22,
            22,
            22,
            22,
        )

        ready = QLabel(
            "MODULE READY"
        )

        ready.setObjectName(
            "eyebrow"
        )

        description = QLabel(
            "Dieses Modul ist vorbereitet.\n\n"
            "Die eigentliche Hardware-Funktion "
            "wird später separat angebunden."
        )

        description.setStyleSheet(
            "font-size: 14px; "
            "font-weight: 600;"
        )

        card_layout.addWidget(
            ready
        )

        card_layout.addSpacing(8)

        card_layout.addWidget(
            description
        )

        card_layout.addStretch()

        layout.addWidget(
            card,
            1,
        )

        return page

    # ========================================================
    # PROFILES
    # ========================================================

    def _update_profile_ui(self):
        """Refresh the active profile indicator if the page provides one."""
        page = self.pages.get("Profiles")
        if page is None:
            return

        updater = getattr(page, "update_active_profile", None)
        if callable(updater):
            updater()

    # ========================================================
    # PROFILE SYNCHRONIZATION
    # ========================================================

    def _profile_page_activated(self, profile):
        print(
            f"[CyberDaemon] Profile page selected: {profile.name}"
        )
        self._load_profile_everywhere(
            profile,
            apply_hardware=True,
        )

    # ========================================================
    # NAVIGATION
    # ========================================================

    def _show_page(self, page_name):
        page = self.pages.get(
            page_name
        )

        if page is None:
            return

        self.stack.setCurrentWidget(
            page
        )

        for name, button in (
            self.nav_buttons.items()
        ):
            button.setChecked(
                name == page_name
            )

    # ========================================================
    # SHUTDOWN
    # ========================================================

    def closeEvent(self, event):
        """Hide to tray unless the user explicitly chose EXIT."""

        if not self._quitting:
            self.hide()
            self.tray_icon.show()
            event.ignore()
            return

        if (
            self.hardware_worker
            is not None
        ):
            self.hardware_worker.stop()

        feedback_process = getattr(self, "_sound_feedback_process", None)
        if feedback_process is not None and feedback_process.poll() is None:
            try:
                feedback_process.terminate()
            except OSError:
                pass

        sounds_page = self.pages.get("Sounds")
        if sounds_page is not None:
            stop_preview = getattr(sounds_page, "_stop_preview", None)
            if callable(stop_preview):
                stop_preview()

        try:
            self.pipewire_stereo.stop()
        except Exception as exc:
            print(
                "[CyberDaemon] Stereo downmix shutdown warning:",
                exc,
            )

        try:
            self.pipewire_surround.stop()
        except Exception as exc:
            print(
                "[CyberDaemon] Surround shutdown warning:",
                exc,
            )

        try:
            self.pipewire_eq.stop()
        except Exception as exc:
            print(
                "[CyberDaemon] EQ shutdown warning:",
                exc,
            )

        event.accept()


def create_window():
    return MainWindow()