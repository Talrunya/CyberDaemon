
from __future__ import annotations

import math
import struct
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

try:
    import numpy as np
except ImportError:
    np = None


MAX_WAV_DATA_SIZE = 64 * 1024 * 1024

PCM_GUID = bytes.fromhex(
    "0100000000001000800000aa00389b71"
)

FLOAT_GUID = bytes.fromhex(
    "0300000000001000800000aa00389b71"
)


@dataclass
class AudioValidationResult:
    source: str
    valid: bool
    sample_rate: int | None = None
    channels: int | None = None
    frame_count: int | None = None
    duration_seconds: float | None = None
    peak_linear: float | None = None
    peak_dbfs: float | None = None
    rms_linear: float | None = None
    rms_dbfs: float | None = None
    headroom_db: float | None = None
    clipped_samples: int = 0
    clipped_percentage: float = 0.0
    non_finite_samples: int = 0
    dc_offset: float | None = None
    recommended_preamp_db: float | None = None
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _dbfs(value: float) -> float:
    if value <= 0.0:
        return float("-inf")

    return 20.0 * math.log10(value)


def _decode_pcm(raw: bytes, sample_width: int) -> Any:
    if np is None:
        raise ValueError("NumPy is required for WAV decoding.")

    if sample_width not in (1, 2, 3, 4):
        raise ValueError(
            f"Unsupported PCM sample width: {sample_width}"
        )

    if len(raw) % sample_width:
        raise ValueError("PCM data length is not sample-aligned.")

    if sample_width == 1:
        values = np.frombuffer(raw, dtype=np.uint8)
        return (values.astype(np.float64) - 128.0) / 128.0

    if sample_width == 2:
        values = np.frombuffer(raw, dtype="<i2")
        return values.astype(np.float64) / 32768.0

    if sample_width == 3:
        values = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)

        integers = (
            values[:, 0].astype(np.int32)
            | (values[:, 1].astype(np.int32) << 8)
            | (values[:, 2].astype(np.int32) << 16)
        )

        integers = np.where(
            integers & 0x800000,
            integers - 0x1000000,
            integers,
        )

        return integers.astype(np.float64) / 8388608.0

    values = np.frombuffer(raw, dtype="<i4")
    return values.astype(np.float64) / 2147483648.0


def _decode_float(raw: bytes, sample_width: int) -> Any:
    if np is None:
        raise ValueError("NumPy is required for WAV decoding.")

    if sample_width not in (4, 8):
        raise ValueError(
            f"Unsupported IEEE Float sample width: {sample_width}"
        )

    if len(raw) % sample_width:
        raise ValueError("Float data is not sample-aligned.")

    dtype = "<f4" if sample_width == 4 else "<f8"
    return np.frombuffer(raw, dtype=dtype).astype(np.float64)


def _read_wav(path: Path) -> tuple[Any, int, int]:
    """
    Read PCM or IEEE Float RIFF/WAVE audio.

    Supports:
      - PCM format tag 1
      - IEEE Float format tag 3
      - WAVE_FORMAT_EXTENSIBLE with PCM or Float GUID

    The parser validates RIFF boundaries, chunk boundaries,
    format parameters and audio block alignment.
    """

    if np is None:
        raise ValueError("NumPy is required for WAV decoding.")

    file_size = path.stat().st_size

    if file_size < 12:
        raise ValueError("WAV file is too small.")

    with path.open("rb") as handle:
        header = handle.read(12)

        if len(header) != 12:
            raise ValueError("Incomplete WAV header.")

        if header[:4] != b"RIFF" or header[8:12] != b"WAVE":
            raise ValueError("Expected RIFF/WAVE file.")

        riff_size = struct.unpack_from("<I", header, 4)[0]
        riff_end = 8 + riff_size

        if riff_size < 4:
            raise ValueError("Invalid RIFF size.")

        if riff_end > file_size:
            raise ValueError("RIFF boundary exceeds file size.")

        if riff_end < 12:
            raise ValueError("Invalid RIFF boundary.")

        fmt: bytes | None = None
        raw_data: bytes | None = None
        position = 12

        while position + 8 <= riff_end:
            handle.seek(position)
            chunk_header = handle.read(8)

            if len(chunk_header) != 8:
                raise ValueError("Incomplete WAV chunk header.")

            chunk_id = chunk_header[:4]
            chunk_size = struct.unpack_from(
                "<I", chunk_header, 4
            )[0]

            chunk_start = position + 8
            chunk_end = chunk_start + chunk_size
            padded_end = chunk_end + (chunk_size & 1)

            if chunk_end > riff_end or padded_end > riff_end:
                raise ValueError(
                    f"WAV chunk {chunk_id!r} exceeds RIFF boundary."
                )

            if chunk_id == b"fmt ":
                if fmt is not None:
                    raise ValueError("Multiple WAV fmt chunks found.")

                if chunk_size < 16 or chunk_size > 4096:
                    raise ValueError("Invalid WAV fmt chunk size.")

                handle.seek(chunk_start)
                fmt = handle.read(chunk_size)

                if len(fmt) != chunk_size:
                    raise ValueError("Incomplete WAV fmt chunk.")

            elif chunk_id == b"data":
                if raw_data is not None:
                    raise ValueError(
                        "Multiple WAV data chunks are not supported."
                    )

                if chunk_size > MAX_WAV_DATA_SIZE:
                    raise ValueError(
                        "WAV audio data exceeds the 64 MiB safety limit."
                    )

                handle.seek(chunk_start)
                raw_data = handle.read(chunk_size)

                if len(raw_data) != chunk_size:
                    raise ValueError("Incomplete WAV data chunk.")

            position = padded_end

        if position != riff_end:
            raise ValueError("Invalid RIFF chunk alignment.")

    if fmt is None:
        raise ValueError("Missing WAV fmt chunk.")

    if raw_data is None:
        raise ValueError("Missing WAV data chunk.")

    (
        format_tag,
        channels,
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
    ) = struct.unpack_from("<HHIIHH", fmt, 0)

    if not 1 <= channels <= 64:
        raise ValueError(f"Unsupported channel count: {channels}")

    if sample_rate <= 0:
        raise ValueError("Invalid WAV sample rate.")

    valid_bits = bits_per_sample

    if format_tag == 0xFFFE:
        if len(fmt) < 40:
            raise ValueError("Invalid WAVE_FORMAT_EXTENSIBLE format.")

        extension_size = struct.unpack_from("<H", fmt, 16)[0]

        if extension_size < 22:
            raise ValueError("Invalid extensible WAV extension size.")

        valid_bits = struct.unpack_from("<H", fmt, 18)[0]
        channel_mask = struct.unpack_from("<I", fmt, 20)[0]
        subformat = fmt[24:40]

        if not 0 < valid_bits <= bits_per_sample:
            raise ValueError("Invalid extensible WAV valid bit count.")

        if subformat == PCM_GUID:
            format_tag = 1
        elif subformat == FLOAT_GUID:
            format_tag = 3
        else:
            raise ValueError("Unsupported extensible WAV subformat.")

        if channel_mask:
            if channel_mask.bit_count() != channels:
                raise ValueError(
                    "WAV channel mask does not match channel count."
                )

    if format_tag == 1:
        if bits_per_sample not in (8, 16, 24, 32):
            raise ValueError(
                f"Unsupported PCM bit depth: {bits_per_sample}"
            )

    elif format_tag == 3:
        if bits_per_sample not in (32, 64):
            raise ValueError(
                f"Unsupported IEEE Float bit depth: {bits_per_sample}"
            )

        if valid_bits != bits_per_sample:
            raise ValueError(
                "IEEE Float valid bits must match container bit depth."
            )

    else:
        raise ValueError(
            f"Unsupported WAV format tag: {format_tag}"
        )

    sample_width = bits_per_sample // 8
    expected_align = channels * sample_width

    if block_align != expected_align:
        raise ValueError("Invalid WAV block alignment.")

    expected_byte_rate = sample_rate * block_align

    if byte_rate != expected_byte_rate:
        raise ValueError("Invalid WAV byte rate.")

    if len(raw_data) % block_align:
        raise ValueError(
            "WAV data length is not aligned to complete audio frames."
        )

    if format_tag == 1:
        samples = _decode_pcm(raw_data, sample_width)
    else:
        samples = _decode_float(raw_data, sample_width)

    return samples, sample_rate, channels


def analyze_samples(
    samples: Any,
    sample_rate: int,
    channels: int,
    source: str = "memory",
    clipping_threshold: float = 0.999,
    headroom_target_db: float = -1.0,
) -> AudioValidationResult:

    result = AudioValidationResult(
        source=source,
        valid=False,
        sample_rate=sample_rate,
        channels=channels,
    )

    if np is None:
        result.errors.append(
            "NumPy is required for sample analysis."
        )
        return result

    if sample_rate <= 0 or channels <= 0:
        result.errors.append("Invalid sample rate or channel count.")
        return result

    if not math.isfinite(clipping_threshold):
        result.errors.append("Clipping threshold must be finite.")
        return result

    if not 0.0 < clipping_threshold <= 1.0:
        result.errors.append(
            "Clipping threshold must be greater than 0 and at most 1."
        )
        return result

    if not math.isfinite(headroom_target_db):
        result.errors.append("Headroom target must be finite.")
        return result

    if not -60.0 <= headroom_target_db <= 0.0:
        result.errors.append(
            "Headroom target must be between -60 and 0 dBFS."
        )
        return result

    try:
        data = np.asarray(samples, dtype=np.float64)
    except (TypeError, ValueError, OverflowError) as exc:
        result.errors.append(f"Invalid sample data: {exc}")
        return result

    if data.size == 0:
        result.errors.append("Audio sample data is empty.")
        return result

    if data.ndim == 2:
        if data.shape[1] == channels:
            data = data.reshape(-1)
        elif data.shape[0] == channels:
            data = data.T.reshape(-1)
        else:
            result.errors.append(
                "Sample array dimensions do not match channel count."
            )
            return result

    if data.ndim != 1:
        result.errors.append(
            "Samples must be a one-dimensional or two-dimensional array."
        )
        return result

    if data.size % channels:
        result.errors.append(
            "Sample count is not divisible by channel count."
        )
        return result

    original_sample_count = int(data.size)
    frame_count = original_sample_count // channels

    finite_mask = np.isfinite(data)
    result.non_finite_samples = int(
        np.count_nonzero(~finite_mask)
    )

    if result.non_finite_samples:
        result.warnings.append(
            "Non-finite samples detected (NaN or infinity). "
            "They are excluded from signal metrics."
        )

    if not np.any(finite_mask):
        result.errors.append("No finite audio samples remain.")
        return result

    finite_data = data[finite_mask]

    result.frame_count = frame_count
    result.duration_seconds = frame_count / sample_rate

    peak = float(np.max(np.abs(finite_data)))
    rms = float(np.sqrt(np.mean(np.square(finite_data))))

    result.peak_linear = peak
    result.peak_dbfs = _dbfs(peak)
    result.rms_linear = rms
    result.rms_dbfs = _dbfs(rms)

    result.headroom_db = (
        -result.peak_dbfs
        if peak > 0
        else float("inf")
    )

    result.dc_offset = float(np.mean(finite_data))

    clipped = np.abs(finite_data) >= clipping_threshold

    result.clipped_samples = int(
        np.count_nonzero(clipped)
    )

    result.clipped_percentage = (
        result.clipped_samples / finite_data.size
    ) * 100.0

    result.recommended_preamp_db = (
        headroom_target_db - result.peak_dbfs
        if peak > 0
        else 0.0
    )

    if peak > 1.0:
        result.warnings.append(
            "Samples exceed full scale. Digital overs are present."
        )

    if result.clipped_samples:
        result.warnings.append(
            f"{result.clipped_samples} samples meet or exceed "
            f"the clipping threshold ({clipping_threshold})."
        )

    if abs(result.dc_offset) > 0.05:
        result.warnings.append(
            "Significant DC offset detected."
        )

    if result.peak_dbfs > headroom_target_db:
        result.warnings.append(
            "Peak level exceeds the requested headroom target "
            f"of {headroom_target_db:.1f} dBFS."
        )

    result.valid = True
    return result


def analyze_wav(
    path: str | Path,
    clipping_threshold: float = 0.999,
    headroom_target_db: float = -1.0,
) -> AudioValidationResult:

    file_path = Path(path).expanduser()

    result = AudioValidationResult(
        source=str(file_path),
        valid=False,
    )

    if not file_path.is_file():
        result.errors.append("WAV file does not exist.")
        return result

    try:
        samples, sample_rate, channels = _read_wav(file_path)

        return analyze_samples(
            samples=samples,
            sample_rate=sample_rate,
            channels=channels,
            source=str(file_path),
            clipping_threshold=clipping_threshold,
            headroom_target_db=headroom_target_db,
        )

    except (OSError, ValueError, EOFError, struct.error) as exc:
        result.errors.append(f"WAV analysis failed: {exc}")
        return result


def print_validation_report(
    result: AudioValidationResult,
) -> None:

    print("=== CyberDaemon Audio Validation ===")
    print(f"Source:               {result.source}")
    print(f"Valid:                {result.valid}")
    print(f"Sample rate:          {result.sample_rate}")
    print(f"Channels:             {result.channels}")
    print(f"Frames:               {result.frame_count}")
    print(f"Duration:             {result.duration_seconds}")
    print(f"Peak:                 {result.peak_linear}")
    print(f"Peak dBFS:            {result.peak_dbfs}")
    print(f"RMS:                  {result.rms_linear}")
    print(f"RMS dBFS:             {result.rms_dbfs}")
    print(f"Headroom:             {result.headroom_db}")
    print(f"Clipped samples:      {result.clipped_samples}")
    print(f"Clipped percentage:   {result.clipped_percentage}")
    print(f"Non-finite samples:   {result.non_finite_samples}")
    print(f"DC offset:            {result.dc_offset}")
    print(f"Recommended preamp:   {result.recommended_preamp_db}")

    print("\n=== Warnings ===")

    if not result.warnings:
        print("None")

    for warning in result.warnings:
        print(f"- {warning}")

    print("\n=== Errors ===")

    if not result.errors:
        print("None")

    for error in result.errors:
        print(f"- {error}")
