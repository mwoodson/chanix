from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Program:
    epg_channel_id: str
    start_utc: int
    stop_utc: int
    title: str
    description: str | None


@dataclass(frozen=True)
class XmltvChannel:
    """A `<channel>` element from the XMLTV header."""

    id: str
    display_name: str
    icon_url: str | None
