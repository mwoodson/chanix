# Chanix UI Plan

Phase 1 keeps PyQt Widgets and reshapes the app into a 3-zone media-browser shell:

- Top toolbar: search, refresh, settings, and lightweight status
- Left rail: playlists + groups
- Center: primary channel browser with hide/order controls
- Right inspector: now/next EPG card + schedule list

Guiding rule: keep backend/state boundaries UI-agnostic so a future QML/web shell can reuse the same models, store, and refresh/playback APIs.

Legacy 4-column splitter sizing is treated as transitional; the shell now persists the outer 3-zone widths.
