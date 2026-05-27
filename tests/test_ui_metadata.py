from __future__ import annotations

from chanix.api.models import LiveStream
from chanix.epg.models import Program
from chanix.ui.metadata import (
    StreamQualityInfo,
    format_program_subtitle,
    has_description,
    mpv_osd_text,
    mpv_osd_duration_ms,
    mpv_title,
    normalize_description,
    snippet,
    stream_quality_from_mpv_properties,
    stream_quality_lines,
)


def _channel() -> LiveStream:
    return LiveStream(
        stream_id=1,
        name="Channel One",
        category_id=None,
        epg_channel_id=None,
        logo_url=None,
        added_utc=None,
        is_adult=False,
        archive_duration_hours=0,
    )


def test_format_program_subtitle_uses_time_and_title() -> None:
    program = Program("epg", 0, 1800, "Morning Show", None)

    assert format_program_subtitle(program).endswith("  Morning Show")
    assert "-" in format_program_subtitle(program)


def test_description_normalization_and_snippet() -> None:
    assert normalize_description("  a\n\n b   c ") == "a b c"
    assert normalize_description(None) == "No description available."
    assert snippet("abcdef", limit=4) == "abc…"


def test_mpv_metadata_texts() -> None:
    channel = _channel()
    program = Program("epg", 0, 1800, "Morning Show", "A nice long description")

    assert mpv_title(channel, program) == "Channel One - Morning Show"
    osd = mpv_osd_text(channel, program)
    assert "Channel One" in osd
    assert "Morning Show" in osd
    assert "A nice long description" in osd
    assert has_description(program) is True
    assert mpv_osd_duration_ms(program) == 10_000


def test_mpv_metadata_without_program_falls_back_to_channel() -> None:
    channel = _channel()

    assert mpv_title(channel, None) == "Channel One"
    assert mpv_osd_text(channel, None) == "Channel One"
    assert has_description(None) is False
    assert mpv_osd_duration_ms(None) == 5_000


def test_blank_description_uses_shorter_osd_duration() -> None:
    program = Program("epg", 0, 1800, "Morning Show", "   \n  ")

    assert has_description(program) is False
    assert mpv_osd_duration_ms(program) == 5_000


def test_stream_quality_lines_format_video_and_audio() -> None:
    quality = StreamQualityInfo(
        width=1920,
        height=1080,
        video_codec="h264",
        fps=59.94,
        video_bitrate=5_200_000,
        audio_codec="aac",
        audio_channels="stereo",
        audio_sample_rate=48_000,
        audio_bitrate=128_000,
    )

    assert stream_quality_lines(quality) == [
        "Video: 1920x1080 • h264 • 59.94 fps • 5.2 Mbps",
        "Audio: aac • stereo • 48 kHz • 128 kbps",
    ]


def test_stream_quality_from_mpv_properties_normalizes_values() -> None:
    quality = stream_quality_from_mpv_properties(
        {
            "width": 1280,
            "height": 720,
            "video-codec": "hevc",
            "container-fps": 50.0,
            "audio-codec": "mp4a",
            "audio-params/channel-count": 2,
            "audio-params/samplerate": 44100,
        }
    )

    assert stream_quality_lines(quality) == [
        "Video: 1280x720 • hevc • 50 fps",
        "Audio: mp4a • stereo • 44.1 kHz",
    ]


def test_mpv_osd_text_includes_quality_when_available() -> None:
    osd = mpv_osd_text(
        _channel(),
        None,
        StreamQualityInfo(width=720, height=576, video_codec="mpeg2video"),
    )

    assert osd == "Channel One\nVideo: 720x576 • mpeg2video"


def test_mpv_osd_text_separates_description_from_quality() -> None:
    osd = mpv_osd_text(
        _channel(),
        Program("epg", 0, 1800, "Morning Show", "A detailed description."),
        StreamQualityInfo(width=1920, height=1080, video_codec="h264"),
    )

    assert "A detailed description.\n\nVideo: 1920x1080 • h264" in osd
