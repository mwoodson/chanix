from __future__ import annotations

import gzip
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import IO, cast

from lxml import etree

from .models import Program, XmltvChannel


def _open_xmltv(path: str) -> IO[bytes]:
    with open(path, "rb") as f:
        magic = f.read(2)
    if magic == b"\x1f\x8b":
        return cast(IO[bytes], gzip.open(path, "rb"))
    return open(path, "rb")


def _parse_xmltv_time(s: str) -> int | None:
    """XMLTV time: YYYYMMDDHHMMSS [+/-HHMM]. Returns Unix UTC seconds or None."""
    if not s:
        return None
    s = s.strip()
    parts = s.split(maxsplit=1)
    stamp = parts[0]
    tz = parts[1].strip() if len(parts) > 1 else "+0000"
    if len(stamp) != 14 or not stamp.isdigit():
        return None
    if len(tz) != 5 or tz[0] not in "+-" or not tz[1:].isdigit():
        tz = "+0000"
    try:
        sign = 1 if tz[0] == "+" else -1
        tz_h = int(tz[1:3])
        tz_m = int(tz[3:5])
        offset_sec = sign * (tz_h * 3600 + tz_m * 60)
        # interpret stamp as UTC, then back out the declared offset to get true UTC
        naive_as_utc = datetime(
            year=int(stamp[0:4]),
            month=int(stamp[4:6]),
            day=int(stamp[6:8]),
            hour=int(stamp[8:10]),
            minute=int(stamp[10:12]),
            second=int(stamp[12:14]),
            tzinfo=timezone.utc,
        )
        return int(naive_as_utc.timestamp()) - offset_sec
    except (ValueError, OverflowError):
        return None


def _free_processed(elem: etree._Element) -> None:
    """Free memory for an iterparse element and its preceding siblings."""
    elem.clear()
    parent = elem.getparent()
    if parent is None:
        return
    prev = elem.getprevious()
    while prev is not None:
        del parent[0]
        prev = elem.getprevious()


def parse_channels(path: str) -> Iterator[XmltvChannel]:
    """Yield XmltvChannel for each `<channel>` in the file (streaming)."""
    f = _open_xmltv(path)
    try:
        ctx = etree.iterparse(f, events=("end",), tag="channel", huge_tree=True)
        for _, elem in ctx:
            cid = elem.get("id") or ""
            if not cid:
                _free_processed(elem)
                continue
            dn_el = elem.find("display-name")
            display_name = (
                (dn_el.text or "").strip()
                if dn_el is not None and dn_el.text is not None
                else cid
            )
            icon_el = elem.find("icon")
            icon_url = icon_el.get("src") if icon_el is not None else None
            yield XmltvChannel(
                id=cid,
                display_name=display_name or cid,
                icon_url=icon_url,
            )
            _free_processed(elem)
    finally:
        f.close()


def parse_programs(path: str) -> Iterator[Program]:
    """Yield Program for each `<programme>` in the file (streaming)."""
    f = _open_xmltv(path)
    try:
        ctx = etree.iterparse(f, events=("end",), tag="programme", huge_tree=True)
        for _, elem in ctx:
            cid = elem.get("channel") or ""
            start = _parse_xmltv_time(elem.get("start") or "")
            stop = _parse_xmltv_time(elem.get("stop") or "")
            if not cid or start is None or stop is None or stop <= start:
                _free_processed(elem)
                continue
            title_el = elem.find("title")
            title = (
                (title_el.text or "").strip()
                if title_el is not None and title_el.text is not None
                else ""
            )
            desc_el = elem.find("desc")
            description: str | None = None
            if desc_el is not None and desc_el.text is not None:
                desc_text = desc_el.text.strip()
                description = desc_text or None
            yield Program(
                epg_channel_id=cid,
                start_utc=start,
                stop_utc=stop,
                title=title,
                description=description,
            )
            _free_processed(elem)
    finally:
        f.close()
