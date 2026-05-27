from __future__ import annotations

from pathlib import Path

from chanix.api.xtream_client import XtreamCredentials
from chanix.config import (
    AppConfig,
    IptvProfile,
    PlaybackConfig,
    RefreshConfig,
    UiConfig,
    default_profile_db_path,
    delete_profile,
    load_app_config,
    load_profile,
    ordered_profile_names,
    ordered_profiles,
    reorder_profile,
    save_app_config,
    set_playback_config,
    set_active_profile,
    set_refresh_config,
    set_ui_config,
    upsert_profile,
)


def test_save_and_load_multiple_profiles_with_active_profile(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    config = AppConfig(
        active_profile="work",
        profiles={
            "home": IptvProfile(
                name="home",
                credentials=XtreamCredentials(
                    base_url="https://home.example",
                    username="home-user",
                    password="home-pass",
                ),
            ),
            "work": IptvProfile(
                name="work",
                credentials=XtreamCredentials(
                    base_url="https://work.example",
                    username="work-user",
                    password="work-pass",
                ),
            ),
        },
    )

    save_app_config(config, cfg_path)
    loaded = load_app_config(cfg_path)

    assert loaded.active_profile == "work"
    assert list(loaded.profiles) == ["home", "work"]
    assert loaded.profiles["home"].credentials.username == "home-user"
    assert loaded.profiles["work"].credentials.base_url == "https://work.example"
    assert loaded.version == 2
    assert loaded.ui.theme == "dark"
    assert loaded.ui.reorder_jump_size == 10
    assert loaded.playback.show_mpv_info_key == "i"
    assert loaded.refresh.program_poll_ms == 60_000


def test_default_profile_db_path_respects_xdg_and_sanitizes_name(
    tmp_path: Path, monkeypatch,
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))

    assert default_profile_db_path("My Profile/../..") == (
        tmp_path / "xdg-data" / "chanix" / "My-Profile.sqlite"
    )
    assert default_profile_db_path("...///") == (
        tmp_path / "xdg-data" / "chanix" / "default.sqlite"
    )


def test_load_profile_falls_back_to_legacy_env_and_dotenv(
    tmp_path: Path, monkeypatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    monkeypatch.delenv("IPTV_HOST", raising=False)
    monkeypatch.delenv("IPTV_USER", raising=False)
    monkeypatch.delenv("IPTV_PASS", raising=False)

    (tmp_path / ".env").write_text(
        "IPTV_HOST=https://legacy.example\n"
        "IPTV_USER=legacy-user\n"
        "IPTV_PASS=legacy-pass\n"
    )

    profile = load_profile()

    assert profile is not None
    assert profile.name == "env"
    assert profile.credentials.base_url == "https://legacy.example"
    assert profile.credentials.username == "legacy-user"
    assert profile.credentials.password == "legacy-pass"


def test_named_missing_profile_does_not_fall_back_to_env(
    tmp_path: Path, monkeypatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    monkeypatch.delenv("IPTV_HOST", raising=False)
    monkeypatch.delenv("IPTV_USER", raising=False)
    monkeypatch.delenv("IPTV_PASS", raising=False)
    (tmp_path / ".env").write_text(
        "IPTV_HOST=https://legacy.example\n"
        "IPTV_USER=legacy-user\n"
        "IPTV_PASS=legacy-pass\n"
    )

    assert load_profile("missing") is None


def test_load_old_config_shape_uses_defaults(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(
        """
{
  "active_profile": "legacy",
  "profiles": [
    {
      "name": "legacy",
      "host": "https://legacy.example",
      "username": "legacy-user",
      "password": "legacy-pass"
    }
  ]
}
""".strip()
    )

    loaded = load_app_config(cfg_path)

    assert loaded.active_profile == "legacy"
    assert loaded.profiles["legacy"].enabled is True
    assert loaded.ui.splitter_sizes == [180, 220, 520, 360]
    assert loaded.ui.reorder_jump_size == 10
    assert loaded.refresh.startup_delay_ms == 3_000


def test_delete_and_set_active_profile_preserve_other_sections() -> None:
    config = AppConfig(
        active_profile="home",
        profiles={
            "home": IptvProfile(
                name="home",
                credentials=XtreamCredentials("https://home.example", "u1", "p1"),
            ),
            "work": IptvProfile(
                name="work",
                credentials=XtreamCredentials("https://work.example", "u2", "p2"),
            ),
        },
    )

    updated = set_active_profile(config, "work")
    assert updated.active_profile == "work"
    assert updated.refresh.program_poll_ms == 60_000

    deleted = delete_profile(updated, "work")
    assert deleted.active_profile == "home"
    assert list(deleted.profiles) == ["home"]


def test_save_and_load_new_config_sections(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    config = AppConfig(
        active_profile=None,
        profiles={},
        ui=UiConfig(theme="midnight", splitter_sizes=[100, 200, 300, 400], reorder_jump_size=25),
        playback=PlaybackConfig(show_mpv_info_key="o", info_osd_duration_ms=15000),
        refresh=RefreshConfig(startup_delay_ms=5000, program_poll_ms=90000),
    )

    save_app_config(config, cfg_path)
    loaded = load_app_config(cfg_path)

    assert loaded.ui.theme == "midnight"
    assert loaded.ui.splitter_sizes == [100, 200, 300, 400]
    assert loaded.ui.reorder_jump_size == 25
    assert loaded.playback.show_mpv_info_key == "o"
    assert loaded.playback.info_osd_duration_ms == 15000
    assert loaded.refresh.startup_delay_ms == 5000
    assert loaded.refresh.program_poll_ms == 90000


def test_section_setters_replace_only_target_section() -> None:
    config = AppConfig(active_profile=None, profiles={})

    config = set_ui_config(config, UiConfig(theme="light", splitter_sizes=[1, 2, 3, 4], reorder_jump_size=12))
    config = set_playback_config(config, PlaybackConfig(show_mpv_info_key="x", info_osd_duration_ms=12000))
    config = set_refresh_config(config, RefreshConfig(startup_delay_ms=4000, program_poll_ms=70000))

    assert config.ui.theme == "light"
    assert config.ui.splitter_sizes == [1, 2, 3, 4]
    assert config.ui.reorder_jump_size == 12
    assert config.playback.show_mpv_info_key == "x"
    assert config.playback.info_osd_duration_ms == 12000
    assert config.refresh.startup_delay_ms == 4000
    assert config.refresh.program_poll_ms == 70000


def test_profile_order_round_trip_and_reorder(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    config = AppConfig(
        active_profile="home",
        profiles={
            "home": IptvProfile("home", XtreamCredentials("https://home.example", "u", "p")),
            "work": IptvProfile("work", XtreamCredentials("https://work.example", "u", "p")),
        },
        profile_order=["work", "home"],
    )

    save_app_config(config, cfg_path)
    loaded = load_app_config(cfg_path)

    assert ordered_profile_names(loaded) == ["work", "home"]
    assert [profile.name for profile in ordered_profiles(loaded)] == ["work", "home"]
    moved = reorder_profile(loaded, "home", -1)
    assert ordered_profile_names(moved) == ["home", "work"]


def test_profile_order_appends_new_profiles_and_drops_deleted() -> None:
    config = AppConfig(
        active_profile="home",
        profiles={
            "home": IptvProfile("home", XtreamCredentials("https://home.example", "u", "p")),
        },
        profile_order=["home"],
    )

    config = upsert_profile(
        config,
        IptvProfile("work", XtreamCredentials("https://work.example", "u", "p")),
        make_active=False,
    )
    assert ordered_profile_names(config) == ["home", "work"]

    config = delete_profile(config, "home")
    assert ordered_profile_names(config) == ["work"]
