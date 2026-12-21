
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List
import json
import os
import shutil
import tempfile
from datetime import datetime


APP_NAME = "CyberDaemon"


def _profile_file_path() -> Path:
    """
    Return the writable per-user profile store.

    Keep profiles in the same XDG config location used by the existing
    installation: ~/.config/CyberDaemon/profiles.json (or the configured
    XDG_CONFIG_HOME). This preserves the user's current profile database.
    """

    config_home = os.environ.get("XDG_CONFIG_HOME")
    if config_home:
        base = Path(config_home).expanduser()
    else:
        base = Path.home() / ".config"

    return base / APP_NAME / "profiles.json"


PROFILE_FILE = _profile_file_path()


@dataclass
class EQSettings:
    """Equalizer settings belonging to a headset profile."""

    preset: str = "Pure Direct"
    bands: List[float] = field(
        default_factory=lambda: [0.0] * 10
    )


@dataclass
class RGBSettings:
    """RGB lighting settings belonging to a headset profile."""

    effect: str = "Static"
    color: str = "#00E5FF"
    brightness: int = 100
    mic_muted_color: str = "#FF0000"
    mic_active_color: str = "#FFFFFF"


@dataclass
class SurroundSettings:
    """Software profile state for virtual surround."""

    enabled: bool = False
    lfe_gain: float = 0.0


@dataclass
class Profile:
    """Complete CyberDaemon headset software profile."""

    name: str

    eq: EQSettings = field(
        default_factory=EQSettings
    )

    sidetone: int = 0

    rgb: RGBSettings = field(
        default_factory=RGBSettings
    )

    surround: SurroundSettings = field(
        default_factory=SurroundSettings
    )

    # Slider position: 0..100 %, mapped by the audio worker to 0..+10 dB.
    # Stored per profile so each profile restores its own microphone level.
    microphone_boost_percent: int = 0

    # Stable ID of the microphone feedback sound pack selected for this profile.
    # The sound library resolves this ID to its active/muted audio pair.
    sound_id: str = "builtin:cyberdaemon_synth"


class ProfileManager:
    """
    Manage HS80 MAX software profiles.

    current_index:
        Index of the active profile.

    selected_index:
        Index of the profile currently selected in the UI.

    Selecting a profile does not activate it. Activation is an
    explicit operation through activate_profile().
    """

    FILE_VERSION = 7

    def __init__(self, profile_file=None):
        self.profile_file = (
            Path(profile_file).expanduser().resolve()
            if profile_file is not None
            else PROFILE_FILE
        )

        self.profiles = self._default_profiles()

        # The active profile.
        self.current_index = 0

        # The profile selected in the UI.
        self.selected_index = 0

        self.load()

    # ============================================================
    # DEFAULT PROFILES
    # ============================================================

    @staticmethod
    def _default_profiles():
        return [
            Profile(
                name="Clear Chat",
                eq=EQSettings(
                    preset="Clear Chat"
                ),
                sidetone=30,
                rgb=RGBSettings(
                    effect="Static",
                    color="#00E5FF",
                    brightness=100,
                ),
                surround=SurroundSettings(
                    enabled=True
                ),
            ),
            Profile(
                name="FPS",
                eq=EQSettings(
                    preset="FPS Competition"
                ),
                sidetone=20,
                rgb=RGBSettings(
                    effect="Static",
                    color="#FF00FF",
                    brightness=80,
                ),
                surround=SurroundSettings(
                    enabled=True
                ),
            ),
            Profile(
                name="Music",
                eq=EQSettings(
                    preset="Pure Direct"
                ),
                sidetone=0,
                rgb=RGBSettings(
                    effect="Static",
                    color="#00FF88",
                    brightness=100,
                ),
                surround=SurroundSettings(
                    enabled=False
                ),
            ),
            Profile(
                name="Bass Boost",
                eq=EQSettings(
                    preset="Bass Boost"
                ),
                sidetone=20,
                rgb=RGBSettings(
                    effect="Static",
                    color="#FF4400",
                    brightness=100,
                ),
                surround=SurroundSettings(
                    enabled=True
                ),
            ),
            Profile(
                name="MMO",
                eq=EQSettings(
                    preset="Movie Theater"
                ),
                sidetone=20,
                rgb=RGBSettings(
                    effect="Static",
                    color="#AA66FF",
                    brightness=100,
                ),
                surround=SurroundSettings(
                    enabled=True
                ),
            ),
        ]

    # ============================================================
    # INDEX HELPERS
    # ============================================================

    @staticmethod
    def _clamp_index(index, count):
        if count <= 0:
            return 0

        return max(
            0,
            min(int(index), count - 1),
        )

    def _validate_index(self, index):
        index = int(index)

        if not 0 <= index < len(self.profiles):
            raise IndexError(
                f"Profile index out of range: {index}"
            )

        return index

    def _resolve_profile(self, profile=None):
        """
        Resolve a target profile.

        When no profile is supplied, the active profile is used.
        This preserves the behavior of existing callers.
        """

        if profile is None:
            return self.current_profile

        if not isinstance(profile, Profile):
            raise TypeError(
                "profile must be a Profile instance."
            )

        if profile not in self.profiles:
            raise ValueError(
                "The profile does not belong to this ProfileManager."
            )

        return profile

    # ============================================================
    # ACTIVE AND SELECTED PROFILE
    # ============================================================

    @property
    def current_profile(self) -> Profile:
        """Return the currently active profile."""

        if not self.profiles:
            raise RuntimeError(
                "No profiles available."
            )

        self.current_index = self._clamp_index(
            self.current_index,
            len(self.profiles),
        )

        return self.profiles[self.current_index]

    @property
    def active_profile(self) -> Profile:
        """Explicit alias for current_profile."""

        return self.current_profile

    @property
    def selected_profile(self) -> Profile:
        """Return the profile currently selected in the UI."""

        if not self.profiles:
            raise RuntimeError(
                "No profiles available."
            )

        self.selected_index = self._clamp_index(
            self.selected_index,
            len(self.profiles),
        )

        return self.profiles[self.selected_index]

    @property
    def active_index(self) -> int:
        """Explicit alias for the active profile index."""

        return self.current_index

    # ============================================================
    # LOAD / SAVE
    # ============================================================

    def load(self):
        """
        Load profiles from JSON.

        Older files without selected_index remain valid.
        In that case the active profile is also selected.
        """

        if not self.profile_file.exists():
            self.profiles = self._default_profiles()
            self.current_index = 0
            self.selected_index = 0
            self.save()

            print(
                "[CyberDaemon] Created profile store: "
                f"{self.profile_file}"
            )
            return

        try:
            with self.profile_file.open(
                "r",
                encoding="utf-8",
            ) as handle:
                data = json.load(handle)

            if not isinstance(data, dict):
                raise ValueError(
                    "Profile file must contain a JSON object."
                )

            loaded_profiles = data.get(
                "profiles",
                [],
            )

            loaded_index = int(
                data.get(
                    "current_index",
                    0,
                )
            )

            loaded_selected_index = int(
                data.get(
                    "selected_index",
                    loaded_index,
                )
            )

            profiles = []

            for raw_profile in loaded_profiles:
                if not isinstance(raw_profile, dict):
                    continue

                eq_data = raw_profile.get(
                    "eq",
                    {},
                )

                if not isinstance(eq_data, dict):
                    eq_data = {}

                rgb_data = raw_profile.get(
                    "rgb",
                    {},
                )

                if not isinstance(rgb_data, dict):
                    rgb_data = {}

                surround_data = raw_profile.get(
                    "surround",
                    {},
                )

                if isinstance(surround_data, bool):
                    surround_data = {
                        "enabled": surround_data
                    }

                if not isinstance(surround_data, dict):
                    surround_data = {}

                try:
                    lfe_gain = float(
                        surround_data.get("lfe_gain", 0.0)
                    )
                except (TypeError, ValueError):
                    lfe_gain = 0.0

                lfe_gain = max(0.0, min(12.0, lfe_gain))

                bands = eq_data.get(
                    "bands",
                    [0.0] * 10,
                )

                if not isinstance(bands, list):
                    bands = [0.0] * 10

                normalized_bands = []

                for value in bands[:10]:
                    try:
                        normalized_bands.append(
                            float(value)
                        )
                    except (TypeError, ValueError):
                        normalized_bands.append(0.0)

                normalized_bands += (
                    [0.0] * (10 - len(normalized_bands))
                )

                try:
                    sidetone = int(
                        raw_profile.get("sidetone", 0)
                    )
                except (TypeError, ValueError):
                    sidetone = 0

                try:
                    brightness = int(
                        rgb_data.get("brightness", 100)
                    )
                except (TypeError, ValueError):
                    brightness = 100

                try:
                    microphone_boost_percent = int(
                        raw_profile.get("microphone_boost_percent", 0)
                    )
                except (TypeError, ValueError):
                    microphone_boost_percent = 0

                sound_id = raw_profile.get(
                    "sound_id",
                    "builtin:cyberdaemon_synth",
                )
                if not isinstance(sound_id, str) or not sound_id.strip():
                    sound_id = "builtin:cyberdaemon_synth"
                sound_id = sound_id.strip()

                profile = Profile(
                    name=str(
                        raw_profile.get(
                            "name",
                            "Unnamed",
                        )
                    ),
                    eq=EQSettings(
                        preset=str(
                            eq_data.get(
                                "preset",
                                "Pure Direct",
                            )
                        ),
                        bands=normalized_bands,
                    ),
                    sidetone=max(
                        0,
                        min(100, sidetone),
                    ),
                    rgb=RGBSettings(
                        effect=str(
                            rgb_data.get(
                                "effect",
                                "Static",
                            )
                        ),
                        color=str(
                            rgb_data.get(
                                "color",
                                "#00E5FF",
                            )
                        ),
                        brightness=max(
                            0,
                            min(100, brightness),
                        ),
                        mic_muted_color=str(
                            rgb_data.get("mic_muted_color", "#FF0000")
                        ).upper(),
                        mic_active_color=str(
                            rgb_data.get("mic_active_color", "#FFFFFF")
                        ).upper(),
                    ),
                    surround=SurroundSettings(
                        enabled=bool(
                            surround_data.get(
                                "enabled",
                                False,
                            )
                        ),
                        lfe_gain=lfe_gain,
                    ),
                    microphone_boost_percent=max(
                        0,
                        min(100, microphone_boost_percent),
                    ),
                    sound_id=sound_id,
                )

                profiles.append(profile)

            if not profiles:
                raise ValueError(
                    "Profile file contains no profiles."
                )

            self.profiles = profiles

            self.current_index = self._clamp_index(
                loaded_index,
                len(self.profiles),
            )

            self.selected_index = self._clamp_index(
                loaded_selected_index,
                len(self.profiles),
            )

            print(
                f"[CyberDaemon] Loaded {len(self.profiles)} "
                f"profiles from {self.profile_file}"
            )

            print(
                "[CyberDaemon] Active profile: "
                f"{self.current_profile.name}"
            )

            print(
                "[CyberDaemon] Selected profile: "
                f"{self.selected_profile.name}"
            )

        except (
            OSError,
            ValueError,
            TypeError,
            json.JSONDecodeError,
        ) as exc:
            print(
                f"[CyberDaemon] Profile load failed: {exc}"
            )

            # Never replace a profile file that could not be loaded unless
            # a separate copy of the original file was created successfully.
            backup_path = self._backup_unreadable_profile_file()

            if backup_path is None:
                print(
                    "[CyberDaemon] WARNING: The existing profile file "
                    "could not be backed up. It has been left untouched."
                )
                print(
                    "[CyberDaemon] Default profiles are available in "
                    "memory only; profile changes cannot safely be saved "
                    "until the profile file problem is resolved."
                )
                self.profiles = self._default_profiles()
                self.current_index = 0
                self.selected_index = 0
                self._profile_store_write_blocked = True
                return

            print(
                "[CyberDaemon] Original profile file backed up to: "
                f"{backup_path}"
            )
            print(
                "[CyberDaemon] Loading default profiles after the "
                "backup was created."
            )

            self.profiles = self._default_profiles()
            self.current_index = 0
            self.selected_index = 0
            self._profile_store_write_blocked = False
            self.save()

    def _backup_unreadable_profile_file(self):
        """Create a unique backup before replacing an unreadable profile file."""

        if not self.profile_file.exists():
            return None

        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        base_name = f"{self.profile_file.stem}.corrupt-{timestamp}"
        suffix = self.profile_file.suffix or ".json"
        backup_path = self.profile_file.with_name(base_name + suffix)

        counter = 1
        while backup_path.exists():
            backup_path = self.profile_file.with_name(
                f"{base_name}-{counter}{suffix}"
            )
            counter += 1

        try:
            shutil.copy2(self.profile_file, backup_path)
        except OSError as exc:
            print(
                "[CyberDaemon] Failed to back up unreadable profile file: "
                f"{exc}"
            )
            return None

        return backup_path

    def save(self):
        """Atomically persist all profiles."""

        if getattr(self, "_profile_store_write_blocked", False):
            raise RuntimeError(
                "Profile saving is blocked because the existing profile "
                "file could not be backed up safely."
            )

        self.profile_file.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        data = {
            "version": self.FILE_VERSION,
            "current_index": self.current_index,
            "selected_index": self.selected_index,
            "profiles": [
                asdict(profile)
                for profile in self.profiles
            ],
        }

        fd, temp_name = tempfile.mkstemp(
            prefix=".profiles-",
            suffix=".tmp",
            dir=str(self.profile_file.parent),
        )

        try:
            with os.fdopen(
                fd,
                "w",
                encoding="utf-8",
            ) as handle:
                json.dump(
                    data,
                    handle,
                    indent=4,
                    ensure_ascii=False,
                )

                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())

            os.replace(
                temp_name,
                self.profile_file,
            )

        finally:
            temp_path = Path(temp_name)

            if temp_path.exists():
                temp_path.unlink()

    # ============================================================
    # PROFILE SELECTION AND ACTIVATION
    # ============================================================

    def select_profile(self, index):
        """
        Select a profile in the UI.

        This does NOT activate the profile and does NOT change
        the audio or hardware configuration.
        """

        index = self._validate_index(index)

        self.selected_index = index
        self.save()

        profile = self.selected_profile

        print(
            "[CyberDaemon] Profile selected: "
            f"{profile.name}"
        )

        return profile

    def activate_profile(self, index):
        """
        Activate a profile.

        Activation changes both the active and selected profile.
        The caller is responsible for applying its settings to
        PipeWire and the headset hardware.
        """

        index = self._validate_index(index)

        self.current_index = index
        self.selected_index = index
        self.save()

        profile = self.current_profile

        print(
            "[CyberDaemon] Profile activated: "
            f"{profile.name}"
        )

        return profile

    def next_profile(self):
        """Switch to the next profile, used by the headset wheel."""

        if not self.profiles:
            raise RuntimeError(
                "No profiles available."
            )

        next_index = (
            self.current_index + 1
        ) % len(self.profiles)

        return self.activate_profile(next_index)

    # ============================================================
    # PROFILE MANAGEMENT
    # ============================================================

    def add_profile(self, profile):
        if not isinstance(profile, Profile):
            raise TypeError(
                "profile must be a Profile instance."
            )

        self.profiles.append(profile)

        # Adding a profile selects it but does not activate it.
        self.selected_index = len(self.profiles) - 1

        self.save()

        return profile

    def create_profile(
        self,
        name,
        source_profile=None,
    ):
        """
        Create a new profile.

        If source_profile is supplied, make a complete copy of it.
        Otherwise use clean defaults.

        The new profile is selected but NOT activated.
        """

        clean_name = (
            str(name).strip()
            or "New Profile"
        )

        if source_profile is None:
            profile = Profile(
                name=clean_name
            )

        else:
            if not isinstance(source_profile, Profile):
                raise TypeError(
                    "source_profile must be a Profile instance."
                )

            if source_profile not in self.profiles:
                raise ValueError(
                    "source_profile does not belong to this ProfileManager."
                )

            profile = Profile(
                name=clean_name,
                eq=EQSettings(
                    preset=source_profile.eq.preset,
                    bands=list(source_profile.eq.bands),
                ),
                sidetone=source_profile.sidetone,
                rgb=RGBSettings(
                    effect=source_profile.rgb.effect,
                    color=source_profile.rgb.color,
                    brightness=source_profile.rgb.brightness,
                    mic_muted_color=source_profile.rgb.mic_muted_color,
                    mic_active_color=source_profile.rgb.mic_active_color,
                ),
                surround=SurroundSettings(
                    enabled=source_profile.surround.enabled,
                    lfe_gain=source_profile.surround.lfe_gain,
                ),
                microphone_boost_percent=(
                    source_profile.microphone_boost_percent
                ),
                sound_id=source_profile.sound_id,
            )

        self.profiles.append(profile)

        # Select the new profile without changing current_index.
        self.selected_index = len(self.profiles) - 1

        self.save()

        print(
            "[CyberDaemon] Profile created: "
            f"{profile.name}"
        )

        return profile

    def rename_profile(
        self,
        index,
        name,
    ):
        index = self._validate_index(index)

        clean_name = str(name).strip()

        if not clean_name:
            raise ValueError(
                "Profile name cannot be empty."
            )

        self.profiles[index].name = clean_name

        self.save()

        return self.profiles[index]

    def delete_profile(self, index):
        index = self._validate_index(index)

        if len(self.profiles) <= 1:
            raise ValueError(
                "At least one profile must remain."
            )

        deleted = self.profiles.pop(index)

        # Keep the active profile pointing to the same object
        # whenever possible.
        if index < self.current_index:
            self.current_index -= 1
        elif index == self.current_index:
            self.current_index = min(
                index,
                len(self.profiles) - 1,
            )

        # Keep the selected profile pointing to the same object
        # whenever possible.
        if index < self.selected_index:
            self.selected_index -= 1
        elif index == self.selected_index:
            self.selected_index = min(
                index,
                len(self.profiles) - 1,
            )

        self.current_index = self._clamp_index(
            self.current_index,
            len(self.profiles),
        )

        self.selected_index = self._clamp_index(
            self.selected_index,
            len(self.profiles),
        )

        self.save()

        print(
            "[CyberDaemon] Profile deleted: "
            f"{deleted.name}"
        )

        return deleted

    # ============================================================
    # UPDATE / PERSIST
    # ============================================================

    def save_current_profile(self):
        self.save()

    def update_current(
        self,
        *,
        name=None,
        eq=None,
        sidetone=None,
        rgb=None,
        surround=None,
        microphone_boost_percent=None,
        sound_id=None,
        profile=None,
    ):
        """
        Update a profile.

        When profile is omitted, the active profile is updated.
        A specific profile can be supplied for editing an inactive
        profile without changing the active one.
        """

        target = self._resolve_profile(profile)

        if name is not None:
            clean_name = str(name).strip()

            if clean_name:
                target.name = clean_name

        if eq is not None:
            if not isinstance(eq, EQSettings):
                raise TypeError(
                    "eq must be an EQSettings instance."
                )

            target.eq = eq

        if sidetone is not None:
            target.sidetone = max(
                0,
                min(100, int(sidetone)),
            )

        if rgb is not None:
            if not isinstance(rgb, RGBSettings):
                raise TypeError(
                    "rgb must be an RGBSettings instance."
                )

            rgb.brightness = max(
                0,
                min(100, int(rgb.brightness)),
            )

            target.rgb = rgb

        if surround is not None:
            if isinstance(surround, SurroundSettings):
                target.surround = surround
            else:
                target.surround = SurroundSettings(
                    enabled=bool(surround)
                )

        if microphone_boost_percent is not None:
            target.microphone_boost_percent = max(
                0,
                min(100, int(microphone_boost_percent)),
            )

        if sound_id is not None:
            clean_sound_id = str(sound_id).strip()
            if not clean_sound_id:
                raise ValueError("sound_id cannot be empty.")
            target.sound_id = clean_sound_id

        self.save()

        return target

    def update_eq(
        self,
        *,
        preset=None,
        bands=None,
        profile=None,
    ):
        """Update EQ settings for the active or supplied profile."""

        target = self._resolve_profile(profile)

        if preset is not None:
            target.eq.preset = str(preset)

        if bands is not None:
            values = []

            for value in list(bands)[:10]:
                try:
                    values.append(float(value))
                except (TypeError, ValueError):
                    values.append(0.0)

            values += [0.0] * (10 - len(values))

            target.eq.bands = values

        self.save()

        return target.eq

    def update_sidetone(
        self,
        value,
        profile=None,
    ):
        """Update sidetone for the active or supplied profile."""

        target = self._resolve_profile(profile)

        target.sidetone = max(
            0,
            min(100, int(value)),
        )

        self.save()

        return target.sidetone

    def update_sound(
        self,
        sound_id,
        profile=None,
    ):
        """Store the selected sound-library ID for the active or supplied profile."""

        target = self._resolve_profile(profile)
        clean_sound_id = str(sound_id).strip()

        if not clean_sound_id:
            raise ValueError("sound_id cannot be empty.")

        target.sound_id = clean_sound_id
        self.save()

        return target.sound_id

    def update_microphone_boost(
        self,
        value,
        profile=None,
    ):
        """Update per-profile microphone boost slider position (0..100%)."""

        target = self._resolve_profile(profile)

        try:
            percent = int(value)
        except (TypeError, ValueError):
            percent = 0

        target.microphone_boost_percent = max(0, min(100, percent))

        self.save()

        return target.microphone_boost_percent

    def update_rgb(
        self,
        *,
        effect=None,
        color=None,
        brightness=None,
        mic_muted_color=None,
        mic_active_color=None,
        profile=None,
    ):
        """Update RGB for the active or supplied profile."""

        target = self._resolve_profile(profile)
        rgb = target.rgb

        if effect is not None:
            rgb.effect = str(effect)

        if color is not None:
            rgb.color = str(color)

        if brightness is not None:
            rgb.brightness = max(
                0,
                min(100, int(brightness)),
            )

        if mic_muted_color is not None:
            rgb.mic_muted_color = str(mic_muted_color).upper()

        if mic_active_color is not None:
            rgb.mic_active_color = str(mic_active_color).upper()

        self.save()

        return rgb

    def update_surround(
        self,
        enabled,
        profile=None,
    ):
        """Update surround for the active or supplied profile."""

        target = self._resolve_profile(profile)

        target.surround.enabled = bool(enabled)

        self.save()

        return target.surround.enabled

    def update_lfe_gain(
        self,
        value,
        profile=None,
    ):
        """Update the profile's LFE gain in the range 0 to +12 dB."""

        target = self._resolve_profile(profile)

        try:
            gain = float(value)
        except (TypeError, ValueError):
            gain = 0.0

        target.surround.lfe_gain = max(0.0, min(12.0, gain))

        self.save()

        return target.surround.lfe_gain
