from __future__ import annotations

from collections.abc import Iterable, Mapping

# Common country/network suffixes Xtream and providers append/strip inconsistently.
_SUFFIXES = (
    ".us", ".uk", ".ca", ".de", ".fr", ".it", ".es", ".au",
    ".nl", ".pt", ".br", ".mx", ".ar", ".tr", ".pl",
)


def normalize_epg_id(s: str) -> str:
    """Lowercase, strip whitespace, drop trailing country/network suffix."""
    s = s.strip().lower()
    for suf in _SUFFIXES:
        if s.endswith(suf):
            s = s[: -len(suf)]
            break
    return s


def build_epg_id_index(xmltv_channel_ids: Iterable[str]) -> dict[str, str]:
    """Map lookup-key -> original XMLTV channel id.

    Index includes both the lowercase-stripped form and the normalized form
    so a channel's `epg_channel_id` can match either way.
    """
    idx: dict[str, str] = {}
    for cid in xmltv_channel_ids:
        if not cid:
            continue
        # later entries don't overwrite earlier ones for a given key
        idx.setdefault(cid.strip().lower(), cid)
        idx.setdefault(normalize_epg_id(cid), cid)
    return idx


def match_channel_to_epg(
    channel_epg_id: str | None,
    epg_index: Mapping[str, str],
) -> str | None:
    """Return the matched XMLTV channel id for a channel's `epg_channel_id`."""
    if not channel_epg_id:
        return None
    s = channel_epg_id.strip()
    if not s:
        return None
    found = epg_index.get(s.lower())
    if found is not None:
        return found
    return epg_index.get(normalize_epg_id(s))
