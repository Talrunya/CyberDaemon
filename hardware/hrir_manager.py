
from __future__ import annotations

import os
import struct
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


DEFAULT_HRIR_DIRECTORIES = (
    Path(__file__).resolve().parent / "assets" / "hrir",
    Path("~/.local/share/cyberdaemon/hrir"),
    Path("~/.config/CyberDaemon/hrir"),
    Path("~/.local/share/pipewire/hrir_hesuvi"),
    Path("/usr/local/share/pipewire/hrir_hesuvi"),
    Path("/usr/share/pipewire/hrir_hesuvi"),
    Path("/usr/local/share/cyberdaemon/hrir"),
    Path("/usr/share/cyberdaemon/hrir"),
)

SUPPORTED_EXTENSIONS = {".wav"}

WAVE_FORMAT_PCM = 0x0001
WAVE_FORMAT_IEEE_FLOAT = 0x0003
WAVE_FORMAT_EXTENSIBLE = 0xFFFE

PCM_SUBFORMAT_GUID = bytes.fromhex(
    "0100000000001000800000aa00389b71"
)

FLOAT_SUBFORMAT_GUID = bytes.fromhex(
    "0300000000001000800000aa00389b71"
)


@dataclass
class HRIRFileInfo:
    path: str
    exists: bool
    readable: bool
    valid_wav: bool
    channels: int | None = None
    sample_rate: int | None = None
    sample_width_bytes: int | None = None
    bits_per_sample: int | None = None
    frame_count: int | None = None
    duration_seconds: float | None = None
    compression_type: str | None = None
    format_tag: int | None = None
    format_name: str | None = None
    channel_mask: int | None = None
    file_size_bytes: int | None = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    valid_bits_per_sample: int | None = None

    @property
    def is_multichannel(self) -> bool:
        return self.channels is not None and self.channels > 2

    @property
    def has_14_channels(self) -> bool:
        return self.channels == 14

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class HRIRManagerReport:
    search_directories: list[str]
    files: list[HRIRFileInfo]
    discovered_count: int
    valid_count: int
    warnings: list[str] = field(default_factory=list)

    @property
    def valid_files(self) -> list[HRIRFileInfo]:
        return [item for item in self.files if item.valid_wav]

    @property
    def multichannel_files(self) -> list[HRIRFileInfo]:
        return [
            item for item in self.valid_files
            if item.is_multichannel
        ]

    @property
    def fourteen_channel_files(self) -> list[HRIRFileInfo]:
        return [
            item for item in self.valid_files
            if item.has_14_channels
        ]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _search_directories() -> list[Path]:
    directories = [
        path.expanduser()
        for path in DEFAULT_HRIR_DIRECTORIES
    ]

    xdg_data_home = os.environ.get("XDG_DATA_HOME")

    if xdg_data_home:
        directories.insert(
            0,
            Path(xdg_data_home).expanduser()
            / "pipewire"
            / "hrir_hesuvi",
        )

    unique: list[Path] = []
    seen: set[str] = set()

    for directory in directories:
        key = str(directory.resolve(strict=False))

        if key not in seen:
            seen.add(key)
            unique.append(directory)

    return unique


def _read_exact(handle, size: int) -> bytes:
    if size < 0:
        raise ValueError("Negative read size.")

    data = handle.read(size)

    if len(data) != size:
        raise ValueError("Unexpected end of WAV file.")

    return data


def _parse_wav(path: Path, info: HRIRFileInfo) -> None:
    """
    Validate RIFF/WAVE structure and extract audio metadata.

    Audio payload is not loaded into memory.

    Supports:
      - PCM
      - IEEE Float
      - WAVE_FORMAT_EXTENSIBLE with PCM or Float GUID
    """

    with path.open("rb") as handle:
        header = _read_exact(handle, 12)

        if header[:4] != b"RIFF":
            raise ValueError("Unsupported container: expected RIFF.")

        if header[8:12] != b"WAVE":
            raise ValueError("Invalid WAV signature.")

        riff_size = struct.unpack_from("<I", header, 4)[0]

        if riff_size < 4:
            raise ValueError("Invalid RIFF size.")

        file_size = path.stat().st_size
        riff_end = 8 + riff_size

        if riff_end > file_size:
            raise ValueError(
                "RIFF boundary exceeds physical file size."
            )

        if riff_end < 12:
            raise ValueError("Invalid RIFF boundary.")

        fmt_data: bytes | None = None
        data_size: int | None = None

        position = 12

        while position + 8 <= riff_end:
            handle.seek(position)

            chunk_header = _read_exact(handle, 8)
            chunk_id = chunk_header[:4]

            chunk_size = struct.unpack_from(
                "<I",
                chunk_header,
                4,
            )[0]

            chunk_start = position + 8
            chunk_end = chunk_start + chunk_size
            padded_end = chunk_end + (chunk_size & 1)

            if chunk_end > riff_end or padded_end > riff_end:
                raise ValueError(
                    f"Chunk {chunk_id!r} exceeds RIFF boundary."
                )

            if chunk_id == b"fmt ":
                if fmt_data is not None:
                    raise ValueError(
                        "Multiple WAV fmt chunks found."
                    )

                if not 16 <= chunk_size <= 4096:
                    raise ValueError(
                        "Invalid WAV fmt chunk size."
                    )

                handle.seek(chunk_start)
                fmt_data = _read_exact(handle, chunk_size)

            elif chunk_id == b"data":
                if data_size is not None:
                    raise ValueError(
                        "Multiple WAV data chunks are not supported."
                    )

                data_size = chunk_size

            position = padded_end

        if position != riff_end:
            raise ValueError(
                "Invalid RIFF chunk alignment or trailing fragment."
            )

        if fmt_data is None:
            raise ValueError("WAV fmt chunk is missing.")

        if data_size is None:
            raise ValueError("WAV data chunk is missing.")

        (
            format_tag,
            channels,
            sample_rate,
            byte_rate,
            block_align,
            container_bits,
        ) = struct.unpack_from("<HHIIHH", fmt_data, 0)

        if not 1 <= channels <= 64:
            raise ValueError(
                f"Unsupported channel count: {channels}"
            )

        if sample_rate <= 0:
            raise ValueError("Invalid sample rate.")

        if byte_rate <= 0:
            raise ValueError("Invalid byte rate.")

        if block_align <= 0:
            raise ValueError("Invalid block alignment.")

        valid_bits = container_bits
        channel_mask: int | None = None

        if format_tag == WAVE_FORMAT_EXTENSIBLE:
            if len(fmt_data) < 40:
                raise ValueError(
                    "WAVE_FORMAT_EXTENSIBLE fmt chunk is incomplete."
                )

            extension_size = struct.unpack_from(
                "<H",
                fmt_data,
                16,
            )[0]

            if extension_size < 22:
                raise ValueError(
                    "Invalid WAVE_FORMAT_EXTENSIBLE extension size."
                )

            if 18 + extension_size > len(fmt_data):
                raise ValueError(
                    "WAVE_FORMAT_EXTENSIBLE extension exceeds fmt chunk."
                )

            declared_valid_bits = struct.unpack_from(
                "<H",
                fmt_data,
                18,
            )[0]

            channel_mask = struct.unpack_from(
                "<I",
                fmt_data,
                20,
            )[0]

            subformat_guid = fmt_data[24:40]

            if subformat_guid == PCM_SUBFORMAT_GUID:
                format_tag = WAVE_FORMAT_PCM
                info.format_name = (
                    "PCM (WAVE_FORMAT_EXTENSIBLE)"
                )

            elif subformat_guid == FLOAT_SUBFORMAT_GUID:
                format_tag = WAVE_FORMAT_IEEE_FLOAT
                info.format_name = (
                    "IEEE Float (WAVE_FORMAT_EXTENSIBLE)"
                )

            else:
                raise ValueError(
                    "Unsupported WAVE_FORMAT_EXTENSIBLE subformat."
                )

            # A value of zero means the container bit depth.
            valid_bits = declared_valid_bits or container_bits

            if not 1 <= valid_bits <= container_bits:
                raise ValueError(
                    "Invalid WAVE_FORMAT_EXTENSIBLE valid bit count."
                )

            if channel_mask:
                if channel_mask.bit_count() != channels:
                    raise ValueError(
                        "WAV channel mask does not match channel count."
                    )

        elif format_tag == WAVE_FORMAT_PCM:
            info.format_name = "PCM"

        elif format_tag == WAVE_FORMAT_IEEE_FLOAT:
            info.format_name = "IEEE Float"

        else:
            raise ValueError(
                f"Unsupported WAV format tag: {format_tag}"
            )

        if format_tag == WAVE_FORMAT_PCM:
            if container_bits not in (8, 16, 24, 32):
                raise ValueError(
                    f"Unsupported PCM container bit depth: "
                    f"{container_bits}"
                )

        elif format_tag == WAVE_FORMAT_IEEE_FLOAT:
            if container_bits not in (32, 64):
                raise ValueError(
                    f"Unsupported IEEE Float bit depth: "
                    f"{container_bits}"
                )

            if valid_bits != container_bits:
                raise ValueError(
                    "IEEE Float valid bits must match container bit depth."
                )

        sample_width_bytes = container_bits // 8

        expected_block_align = channels * sample_width_bytes

        if block_align != expected_block_align:
            raise ValueError(
                "Invalid WAV block alignment: "
                f"expected {expected_block_align}, got {block_align}."
            )

        expected_byte_rate = sample_rate * block_align

        if byte_rate != expected_byte_rate:
            raise ValueError(
                "Invalid WAV byte rate: "
                f"expected {expected_byte_rate}, got {byte_rate}."
            )

        if data_size <= 0:
            raise ValueError("WAV file contains no audio data.")

        if data_size % block_align != 0:
            raise ValueError(
                "Audio data size is not divisible by block alignment."
            )

        frame_count = data_size // block_align

        if frame_count <= 0:
            raise ValueError("WAV file contains no audio frames.")

        info.channels = channels
        info.sample_rate = sample_rate
        info.sample_width_bytes = sample_width_bytes

        # Preserve the physical container depth.
        info.bits_per_sample = container_bits
        info.valid_bits_per_sample = valid_bits

        info.frame_count = frame_count
        info.duration_seconds = frame_count / sample_rate
        info.compression_type = "NONE"
        info.format_tag = format_tag
        info.channel_mask = channel_mask

        if valid_bits != container_bits:
            info.warnings.append(
                f"Container uses {container_bits} bits with "
                f"{valid_bits} valid bits."
            )

        if channels == 14:
            info.warnings.append(
                "14-channel WAV detected. Channel mapping must "
                "be validated separately."
            )

        elif channels == 2:
            info.warnings.append(
                "Stereo file detected. Verify whether this file "
                "contains a usable binaural HRIR."
            )

        elif channels == 1:
            info.warnings.append(
                "Mono file detected. Verify whether this file "
                "contains usable HRIR data."
            )


def _inspect_wav(path: Path) -> HRIRFileInfo:
    info = HRIRFileInfo(
        path=str(path),
        exists=path.exists(),
        readable=False,
        valid_wav=False,
    )

    if not info.exists:
        info.errors.append("File does not exist.")
        return info

    try:
        info.file_size_bytes = path.stat().st_size
    except OSError as exc:
        info.errors.append(f"Could not read file size: {exc}")
        return info

    if not path.is_file():
        info.errors.append("Path is not a regular file.")
        return info

    if not os.access(path, os.R_OK):
        info.errors.append(
            "File is not readable by the current user."
        )
        return info

    info.readable = True

    if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        info.errors.append("Unsupported file extension.")
        return info

    try:
        _parse_wav(path, info)
        info.valid_wav = True

    except (OSError, ValueError, EOFError, struct.error) as exc:
        info.errors.append(
            f"WAV inspection failed: {exc}"
        )

    return info


def discover_hrir_files(
    additional_paths: list[str | Path] | None = None,
    recursive: bool = False,
) -> HRIRManagerReport:
    directories = _search_directories()

    if additional_paths:
        for item in additional_paths:
            path = Path(item).expanduser()

            if path.is_dir():
                directories.append(path)
            else:
                directories.append(path.parent)

    unique_directories: list[Path] = []
    seen_directories: set[str] = set()

    for directory in directories:
        key = str(directory.resolve(strict=False))

        if key not in seen_directories:
            seen_directories.add(key)
            unique_directories.append(directory)

    discovered: list[Path] = []
    seen_files: set[str] = set()

    def add_file(path: Path) -> None:
        key = str(path.resolve(strict=False))

        if key not in seen_files:
            seen_files.add(key)
            discovered.append(path)

    for item in additional_paths or []:
        path = Path(item).expanduser()

        if path.is_file():
            add_file(path)

    for directory in unique_directories:
        if not directory.is_dir():
            continue

        try:
            candidates = (
                directory.rglob("*")
                if recursive
                else directory.iterdir()
            )

            for candidate in candidates:
                if (
                    candidate.is_file()
                    and candidate.suffix.lower() in SUPPORTED_EXTENSIONS
                ):
                    add_file(candidate)

        except OSError:
            continue

    files = [
        _inspect_wav(path)
        for path in sorted(discovered, key=lambda item: str(item))
    ]

    warnings: list[str] = []

    if not files:
        warnings.append(
            "No HRIR WAV files were found in the configured directories."
        )

    invalid_count = sum(
        1 for item in files if not item.valid_wav
    )

    if invalid_count:
        warnings.append(
            f"{invalid_count} discovered file(s) could not be "
            "validated as readable WAV files."
        )

    return HRIRManagerReport(
        search_directories=[
            str(directory)
            for directory in unique_directories
        ],
        files=files,
        discovered_count=len(files),
        valid_count=sum(
            1 for item in files if item.valid_wav
        ),
        warnings=warnings,
    )


def inspect_hrir_file(
    path: str | Path,
) -> HRIRFileInfo:
    return _inspect_wav(Path(path).expanduser())


def print_hrir_report(
    report: HRIRManagerReport,
) -> None:
    print("=== CyberDaemon HRIR Manager ===")
    print(f"Discovered files: {report.discovered_count}")
    print(f"Valid WAV files: {report.valid_count}")
    print(f"Multichannel files: {len(report.multichannel_files)}")
    print(
        f"14-channel files: {len(report.fourteen_channel_files)}"
    )

    print("\n=== Search Directories ===")

    for directory in report.search_directories:
        exists = Path(directory).is_dir()
        print(f"[{'FOUND' if exists else 'MISSING'}] {directory}")

    print("\n=== HRIR Files ===")

    if not report.files:
        print("No HRIR files found.")

    for item in report.files:
        print(f"\nFile: {item.path}")
        print(f"  Exists:          {item.exists}")
        print(f"  Readable:        {item.readable}")
        print(f"  Valid WAV:       {item.valid_wav}")
        print(f"  Format:          {item.format_name}")
        print(f"  Format tag:      {item.format_tag}")
        print(f"  Channels:        {item.channels}")
        print(f"  Sample rate:     {item.sample_rate}")
        print(f"  Sample width:    {item.sample_width_bytes} bytes")
        print(f"  Container bits:  {item.bits_per_sample}")
        print(f"  Valid bits:      {item.valid_bits_per_sample}")
        print(f"  Frames:          {item.frame_count}")
        print(f"  Duration:        {item.duration_seconds}")
        print(f"  Channel mask:    {item.channel_mask}")

        for warning in item.warnings:
            print(f"  WARNING: {warning}")

        for error in item.errors:
            print(f"  ERROR: {error}")

    print("\n=== Warnings ===")

    if not report.warnings:
        print("None")

    for warning in report.warnings:
        print(f"- {warning}")
