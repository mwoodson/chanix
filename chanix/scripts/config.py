"""Manage Chanix provider profiles.

Examples:
    python -m chanix.scripts.config set default --host http://example:8080 --user alice
    python -m chanix.scripts.config list
    python -m chanix.scripts.config use default
    python -m chanix.scripts.config path
"""

from __future__ import annotations

import argparse
import getpass
from pathlib import Path

from ..api.xtream_client import XtreamCredentials
from ..config import (
    AppConfig,
    IptvProfile,
    active_profile,
    config_path,
    delete_profile,
    load_app_config,
    ordered_profiles,
    profile_db_path,
    save_app_config,
    set_active_profile,
    upsert_profile,
)


def _cmd_path() -> int:
    print(config_path())
    return 0


def _cmd_list(config: AppConfig) -> int:
    if not config.profiles:
        print(f"No profiles configured. Config path: {config_path()}")
        return 0

    for profile in ordered_profiles(config):
        marker = "*" if profile.name == config.active_profile else " "
        print(f"{marker} {profile.name}: {profile.credentials.base_url}")
        print(f"    user: {profile.credentials.username}")
        print(f"    db:   {profile_db_path(profile)}")
    return 0


def _cmd_use(config: AppConfig, name: str) -> int:
    if name not in config.profiles:
        print(f"Unknown profile: {name}")
        return 1
    save_app_config(set_active_profile(config, name))
    print(f"Default profile: {name}")
    return 0


def _cmd_set(args: argparse.Namespace) -> int:
    config = load_app_config()
    existing = active_profile(config, args.name)

    password = args.password
    if password is None and existing is not None and not args.prompt_password:
        password = existing.credentials.password
    if password is None:
        password = getpass.getpass("IPTV password: ")

    db_path = Path(args.db).expanduser() if args.db else None
    if db_path is None and existing is not None:
        db_path = existing.db_path

    profile = IptvProfile(
        name=args.name,
        credentials=XtreamCredentials(
            base_url=args.host,
            username=args.user,
            password=password,
        ),
        db_path=db_path,
    )
    save_app_config(upsert_profile(config, profile, make_active=not args.no_activate))
    active_suffix = " and made default" if not args.no_activate else ""
    print(f"Saved profile {args.name!r}{active_suffix}.")
    print(f"Config path: {config_path()}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage Chanix config profiles")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("path", help="Print the config file path")
    sub.add_parser("list", help="List configured profiles")

    use_parser = sub.add_parser("use", help="Set the default profile")
    use_parser.add_argument("name")

    set_parser = sub.add_parser("set", help="Create or update a profile")
    set_parser.add_argument("name")
    set_parser.add_argument("--host", required=True, help="Xtream host/base URL")
    set_parser.add_argument("--user", required=True, help="Xtream username")
    set_parser.add_argument("--password", help="Xtream password; omitted prompts securely")
    set_parser.add_argument("--prompt-password", action="store_true", help="Prompt even when updating an existing profile")
    set_parser.add_argument("--db", help="Optional SQLite DB path for this profile")
    set_parser.add_argument("--no-activate", action="store_true", help="Save without making this profile the default")

    args = parser.parse_args()
    if args.command == "path":
        return _cmd_path()

    config = load_app_config()
    if args.command == "list":
        return _cmd_list(config)
    if args.command == "use":
        return _cmd_use(config, args.name)
    if args.command == "set":
        return _cmd_set(args)

    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
