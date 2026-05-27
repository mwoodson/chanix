from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from ..api.models import LiveStream
from ..epg.models import Program


@dataclass(frozen=True)
class StreamQualityInfo:
    width: int | None = None
    height: int | None = None
    video_codec: str | None = None
    fps: float | None = None
    video_bitrate: int | None = None
    audio_codec: str | None = None
    audio_channels: str | None = None
    audio_sample_rate: int | None = None
    audio_bitrate: int | None = None
    file_format: str | None = None


def format_program_subtitle(program: Program | None) -> str:
    if program is None:
        return "No program now"
    return f"{_local_time(program.start_utc)}-{_local_time(program.stop_utc)}  {program.title}"


def normalize_description(description: str | None) -> str:
    text = " ".join((description or "").split())
    return text or "No description available."


def snippet(description: str | None, *, limit: int = 160) -> str:
    text = normalize_description(description)
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def has_description(program: Program | None) -> bool:
    return bool(program is not None and " ".join((program.description or "").split()))


def mpv_osd_duration_ms(program: Program | None) -> int:
    return 10_000 if has_description(program) else 5_000


def mpv_title(channel: LiveStream, program: Program | None) -> str:
    if program is None:
        return channel.name
    return f"{channel.name} - {program.title}"


def mpv_osd_text(
    channel: LiveStream,
    program: Program | None,
    quality: StreamQualityInfo | None = None,
) -> str:
    quality_lines = stream_quality_lines(quality)
    if program is None:
        return "\n".join([channel.name, *quality_lines])
    lines = [
        channel.name,
        f"{_local_time(program.start_utc)}-{_local_time(program.stop_utc)}  {program.title}",
        snippet(program.description, limit=320),
    ]
    if quality_lines:
        lines.append("")
        lines.extend(quality_lines)
    return "\n".join(lines)


def stream_quality_lines(quality: StreamQualityInfo | None) -> list[str]:
    if quality is None:
        return []

    video_parts: list[str] = []
    if quality.width is not None and quality.height is not None:
        video_parts.append(f"{quality.width}x{quality.height}")
    if quality.video_codec:
        video_parts.append(quality.video_codec)
    if quality.fps is not None and quality.fps > 0:
        video_parts.append(f"{_format_number(quality.fps)} fps")
    if quality.video_bitrate is not None and quality.video_bitrate > 0:
        video_parts.append(_format_bitrate(quality.video_bitrate))

    audio_parts: list[str] = []
    if quality.audio_codec:
        audio_parts.append(quality.audio_codec)
    if quality.audio_channels:
        audio_parts.append(quality.audio_channels)
    if quality.audio_sample_rate is not None and quality.audio_sample_rate > 0:
        audio_parts.append(_format_sample_rate(quality.audio_sample_rate))
    if quality.audio_bitrate is not None and quality.audio_bitrate > 0:
        audio_parts.append(_format_bitrate(quality.audio_bitrate))

    lines: list[str] = []
    if video_parts:
        lines.append("Video: " + " • ".join(video_parts))
    if audio_parts:
        lines.append("Audio: " + " • ".join(audio_parts))
    if not lines and quality.file_format:
        lines.append(f"Format: {quality.file_format}")
    return lines


def stream_quality_from_mpv_properties(props: dict[str, Any]) -> StreamQualityInfo:
    return StreamQualityInfo(
        width=_int_or_none(props.get("width")),
        height=_int_or_none(props.get("height")),
        video_codec=_str_or_none(props.get("video-codec")),
        fps=_float_or_none(props.get("container-fps")) or _float_or_none(props.get("estimated-vf-fps")),
        video_bitrate=_int_or_none(props.get("video-bitrate")),
        audio_codec=_str_or_none(props.get("audio-codec")),
        audio_channels=_str_or_none(props.get("audio-params/hr-channels"))
        or _channel_count_label(_int_or_none(props.get("audio-params/channel-count"))),
        audio_sample_rate=_int_or_none(props.get("audio-params/samplerate")),
        audio_bitrate=_int_or_none(props.get("audio-bitrate")),
        file_format=_str_or_none(props.get("file-format")),
    )


def _local_time(timestamp_utc: int) -> str:
    return datetime.fromtimestamp(timestamp_utc).strftime("%H:%M")


def _str_or_none(value: Any) -> str | None:
    if isinstance(value, str):
        text = value.strip()
        return text or None
    return None


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return None


def _float_or_none(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    return None


def _channel_count_label(count: int | None) -> str | None:
    if count == 1:
        return "mono"
    if count == 2:
        return "stereo"
    if count is not None and count > 0:
        return f"{count} ch"
    return None


def _format_number(value: float) -> str:
    return str(int(value)) if value.is_integer() else f"{value:.2f}".rstrip("0").rstrip(".")


def _format_bitrate(bits_per_second: int) -> str:
    if bits_per_second >= 1_000_000:
        return f"{bits_per_second / 1_000_000:.1f} Mbps"
    return f"{round(bits_per_second / 1000)} kbps"


def _format_sample_rate(hz: int) -> str:
    if hz >= 1000:
        return f"{hz / 1000:g} kHz"
    return f"{hz} Hz"
