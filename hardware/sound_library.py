"""Persistent sound-pack library for CyberDaemon microphone feedback.

Built-in packs are shipped with the application under ui/assets/sounds/builtin.
User-imported packs live beside profiles.json under
~/.config/CyberDaemon/sounds/custom and therefore survive application updates.

A pack contains two WAV cues:
- mic_active.wav: microphone boom down / microphone active
- mic_muted.wav: microphone boom up / microphone muted

Importing one WAV file uses the same cue for both states. Importing two files
allows separate active and muted feedback sounds.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional
import json
import os
import re
import shutil
import tempfile
import uuid
import wave


APP_NAME = "CyberDaemon"
MAX_WAV_BYTES = 20 * 1024 * 1024
MAX_DURATION_SECONDS = 8.0
SUPPORTED_SAMPLE_RATES = {8000, 11025, 16000, 22050, 24000, 32000, 44100, 48000}


@dataclass(frozen=True)
class SoundPack:
    """One selectable pair of microphone feedback cues."""

    sound_id: str
    name: str
    active_path: Path
    muted_path: Path
    built_in: bool

    @property
    def available(self) -> bool:
        return self.active_path.is_file() and self.muted_path.is_file()


class SoundLibraryError(RuntimeError):
    """Raised when a sound pack cannot be imported, read, or removed."""


class SoundLibrary:
    """Manage built-in and user-imported microphone feedback sound packs."""

    BUILTIN_PACKS = (
        {
            "id": "builtin:cyberdaemon_classic",
            "name": "CyberDaemon Classic",
            "active": "cyberdaemon_mic_active.wav",
            "muted": "cyberdaemon_mic_muted.wav",
        },
        {
            "id": "builtin:cyberdaemon_chime",
            "name": "CyberDaemon Chime",
            "active": "cyberdaemon_mic_active_v2.wav",
            "muted": "cyberdaemon_mic_muted_v2.wav",
        },
        {
            "id": "builtin:cyberdaemon_synth",
            "name": "CyberDaemon Synth",
            "active": "cyberdaemon_synth_mic_active.wav",
            "muted": "cyberdaemon_synth_mic_muted.wav",
        },
    )

    def __init__(self, data_directory: Optional[Path] = None,
                 builtin_directory: Optional[Path] = None):
        if data_directory is None:
            xdg_config_home = os.environ.get("XDG_CONFIG_HOME")
            config_home = (
                Path(xdg_config_home).expanduser()
                if xdg_config_home
                else Path.home() / ".config"
            )
            data_directory = config_home / APP_NAME / "sounds"

        self.data_directory = Path(data_directory).expanduser().resolve()
        self.custom_directory = self.data_directory / "custom"

        if builtin_directory is None:
            project_root = Path(__file__).resolve().parents[1]
            builtin_directory = (
                project_root / "ui" / "assets" / "sounds" / "builtin"
            )
        self.builtin_directory = Path(builtin_directory).expanduser().resolve()

        self.custom_directory.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _safe_name(name: str) -> str:
        clean = re.sub(r"\s+", " ", str(name)).strip()
        clean = re.sub(r"[\x00-\x1f]", "", clean)
        if not clean:
            raise SoundLibraryError("Bitte gib dem Soundpaket einen Namen.")
        if len(clean) > 48:
            clean = clean[:48].rstrip()
        return clean

    @staticmethod
    def _validate_wav(path: Path) -> Path:
        source = Path(path).expanduser().resolve()
        if not source.is_file():
            raise SoundLibraryError(f"Audiodatei nicht gefunden: {source}")
        if source.suffix.lower() != ".wav":
            raise SoundLibraryError("Unterstützt werden WAV-Dateien.")

        try:
            size = source.stat().st_size
            if size <= 44 or size > MAX_WAV_BYTES:
                raise SoundLibraryError(
                    "Die WAV-Datei ist leer oder größer als 20 MB."
                )

            with wave.open(str(source), "rb") as wav_file:
                channels = wav_file.getnchannels()
                sample_width = wav_file.getsampwidth()
                sample_rate = wav_file.getframerate()
                frame_count = wav_file.getnframes()
                compression = wav_file.getcomptype()

            if channels not in (1, 2):
                raise SoundLibraryError(
                    "WAV muss Mono oder Stereo sein."
                )
            if sample_width not in (1, 2, 3, 4):
                raise SoundLibraryError(
                    "Die WAV-Bittiefe wird nicht unterstützt."
                )
            if sample_rate not in SUPPORTED_SAMPLE_RATES:
                raise SoundLibraryError(
                    "Die WAV-Abtastrate wird nicht unterstützt "
                    "(8 bis 48 kHz)."
                )
            if frame_count <= 0:
                raise SoundLibraryError("Die WAV-Datei enthält kein Audio.")
            duration = frame_count / float(sample_rate)
            if duration > MAX_DURATION_SECONDS:
                raise SoundLibraryError(
                    "Feedback-Sounds dürfen maximal 8 Sekunden lang sein."
                )
            if compression != "NONE":
                raise SoundLibraryError("Komprimierte WAV-Dateien werden nicht unterstützt.")

        except (wave.Error, EOFError, OSError) as exc:
            raise SoundLibraryError(
                f"Ungültige oder beschädigte WAV-Datei: {exc}"
            ) from exc

        return source

    def list_sounds(self) -> list[SoundPack]:
        """Return all built-in and imported sound packs, built-ins first."""
        packs: list[SoundPack] = []

        for spec in self.BUILTIN_PACKS:
            active = self.builtin_directory / spec["active"]
            muted = self.builtin_directory / spec["muted"]
            packs.append(SoundPack(
                sound_id=spec["id"],
                name=spec["name"],
                active_path=active,
                muted_path=muted,
                built_in=True,
            ))

        try:
            custom_directories = sorted(
                (path for path in self.custom_directory.iterdir() if path.is_dir()),
                key=lambda path: path.name.casefold(),
            )
        except OSError as exc:
            raise SoundLibraryError(
                f"Soundordner kann nicht gelesen werden: {exc}"
            ) from exc

        for folder in custom_directories:
            metadata_path = folder / "pack.json"
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                sound_id = str(metadata.get("id", "")).strip()
                name = self._safe_name(metadata.get("name", folder.name))
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                continue

            if not sound_id.startswith("custom:"):
                continue

            packs.append(SoundPack(
                sound_id=sound_id,
                name=name,
                active_path=folder / "mic_active.wav",
                muted_path=folder / "mic_muted.wav",
                built_in=False,
            ))

        return packs

    def get_sound(self, sound_id: str) -> Optional[SoundPack]:
        """Resolve a stable profile sound ID to its audio files."""
        target = str(sound_id or "").strip()
        for pack in self.list_sounds():
            if pack.sound_id == target:
                return pack
        return None

    def resolve_sound_file(self, sound_id: str, microphone_muted: bool) -> Optional[Path]:
        """Return the cue file for the current microphone state."""
        pack = self.get_sound(sound_id)
        if pack is None or not pack.available:
            return None
        return pack.muted_path if microphone_muted else pack.active_path

    def import_sound_pack(self, name: str, active_file: Path,
                          muted_file: Optional[Path] = None) -> SoundPack:
        """Import one WAV or a pair of WAV cues into the custom library.

        If muted_file is omitted, the active cue is copied for both states.
        The source files are never moved or modified.
        """
        clean_name = self._safe_name(name)
        active_source = self._validate_wav(Path(active_file))
        muted_source = (
            self._validate_wav(Path(muted_file))
            if muted_file is not None
            else active_source
        )

        pack_uuid = uuid.uuid4().hex
        sound_id = f"custom:{pack_uuid}"
        folder = self.custom_directory / pack_uuid
        folder.mkdir(parents=False, exist_ok=False)

        try:
            shutil.copy2(active_source, folder / "mic_active.wav")
            if muted_source == active_source:
                shutil.copy2(active_source, folder / "mic_muted.wav")
            else:
                shutil.copy2(muted_source, folder / "mic_muted.wav")

            metadata = {
                "id": sound_id,
                "name": clean_name,
                "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "format": "wav",
            }
            metadata_temp = folder / "pack.json.tmp"
            metadata_temp.write_text(
                json.dumps(metadata, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            metadata_temp.replace(folder / "pack.json")

        except OSError as exc:
            shutil.rmtree(folder, ignore_errors=True)
            raise SoundLibraryError(
                f"Soundpaket konnte nicht gespeichert werden: {exc}"
            ) from exc

        pack = SoundPack(
            sound_id=sound_id,
            name=clean_name,
            active_path=folder / "mic_active.wav",
            muted_path=folder / "mic_muted.wav",
            built_in=False,
        )
        return pack

    def delete_sound(self, sound_id: str, profiles=None) -> None:
        """Delete a custom pack unless a profile still references it."""
        pack = self.get_sound(sound_id)
        if pack is None:
            raise SoundLibraryError("Soundpaket wurde nicht gefunden.")
        if pack.built_in:
            raise SoundLibraryError("Mitgelieferte CyberDaemon-Sounds können nicht gelöscht werden.")

        if profiles is not None:
            for profile in profiles:
                if getattr(profile, "sound_id", None) == pack.sound_id:
                    profile_name = getattr(profile, "name", "Unbekannt")
                    raise SoundLibraryError(
                        f"Der Sound wird noch im Profil '{profile_name}' verwendet."
                    )

        folder = pack.active_path.parent
        try:
            shutil.rmtree(folder)
        except OSError as exc:
            raise SoundLibraryError(
                f"Soundpaket konnte nicht gelöscht werden: {exc}"
            ) from exc

    def ensure_default_sound(self, preferred_id: str = "builtin:cyberdaemon_synth") -> str:
        """Return preferred ID when available, otherwise first available pack.

        The profile can retain its original stable ID while bundled assets are
        not yet installed; callers use this method when choosing a runtime
        fallback and should not overwrite the saved profile automatically.
        """
        preferred = self.get_sound(preferred_id)
        if preferred is not None and preferred.available:
            return preferred.sound_id
        for pack in self.list_sounds():
            if pack.available:
                return pack.sound_id
        return ""
