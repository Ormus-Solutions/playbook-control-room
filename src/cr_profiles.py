#!/usr/bin/env python3
"""cr_profiles: add the profiles of this playbook to Control Room (the Project Sentinel plugin).

Control Room keeps its settings in one JSON file per plugin, under
~/.claude/plugins/store/. This tool adds named profiles to that file and
nothing else. It does not change the settings in use: you apply a profile
with Control Room's own command, `/cr profile <name>`.

  cr_profiles.py show              what each profile of the playbook sets
  cr_profiles.py add [--dry-run]   save your settings as "Before Ormus", add the profiles
  cr_profiles.py diff [NAME]       what applying a profile would change in your settings
  cr_profiles.py check             are the profiles there, and which one is in use
  cr_profiles.py remove            take the playbook's profiles out again
  cr_profiles.py --demo            the whole round on synthetic data, in a temp folder

Options: --store PATH (the plugin's store file), --profiles PATH (a profiles
file), --replace (add: overwrite a profile of the same name that differs),
--force (remove: also take out a profile you changed).

CLAUDE_CONFIG_DIR is honoured, as Claude Code does.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PROFILES = ROOT / "profiles" / "ormus.json"
EXAMPLE_STORE = ROOT / "examples" / "store.example.json"

STORE_GLOB = "project-sentinel_control-room-*.json"
SETTINGS_KEY = "settings.v1"
# The shape this tool knows: settings version 1, saved under the defaults of 1.7.0 and later.
SETTINGS_VERSION = 1
DEFAULTS_MARKER = 2
# Every system a profile holds (Display settings are not part of a profile).
SECTIONS = (
    "autopilot",
    "frontier",
    "qa",
    "guard",
    "router",
    "subagents",
    "focus",
    "resources",
    "permissions",
    "progress",
    "answers",
    "cache",
    "ops",
    "plan",
)
# Control Room keeps at most this many saved profiles and silently drops the rest.
MAX_PROFILES = 12
# Your own settings are saved as "Before Ormus", then "Before Ormus 2", and so on.
BEFORE_NAME = "Before Ormus"
BEFORE_ID = "before-ormus"
# What the saved settings hold besides the systems. Anything else comes from a newer plugin.
OTHER_KEYS = ("version", "defaults", "profile", "ui", "customProfiles")

Json = dict[str, Any]


class Problem(Exception):
    """A state this tool will not guess about. The message says what to do."""


def config_dir() -> Path:
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(env).expanduser() if env else Path.home() / ".claude"


def find_store(explicit: str | None) -> Path:
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise Problem(f"no store file at {path}")
        return path
    folder = config_dir() / "plugins" / "store"
    found = sorted(folder.glob(STORE_GLOB))
    if not found:
        raise Problem(
            f"no Control Room store file in {folder}.\n"
            'Install the plugin, then run: claude -p "/cr profile"'
        )
    if len(found) > 1:
        names = "\n".join(f"  {p}" for p in found)
        raise Problem(f"more than one store file; pick one with --store:\n{names}")
    return found[0]


def read_json(path: Path) -> tuple[Json, bytes]:
    raw = path.read_bytes()
    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise Problem(f"{path} is not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise Problem(f"{path} does not hold a JSON object")
    return data, raw


def settings_of(store: Json, path: Path) -> Json:
    settings = store.get(SETTINGS_KEY)
    if not isinstance(settings, dict):
        raise Problem(
            f'{path} has no saved settings yet. Run: claude -p "/cr profile", then try again.'
        )
    shape = (settings.get("version"), settings.get("defaults"))
    if shape != (SETTINGS_VERSION, DEFAULTS_MARKER):
        raise Problem(
            f"the saved settings have version {shape[0]} and defaults marker {shape[1]}; this tool "
            f"knows {SETTINGS_VERSION} and {DEFAULTS_MARKER}. Install the tested plugin version "
            "(see PLAYBOOK.md). Nothing was changed."
        )
    missing = [name for name in SECTIONS if not isinstance(settings.get(name), dict)]
    if missing:
        raise Problem(f"the saved settings lack: {', '.join(missing)}. Nothing was changed.")
    custom = settings.get("customProfiles", [])
    if not isinstance(custom, list) or not all(isinstance(p, dict) for p in custom):
        raise Problem("customProfiles in the store is not a list of objects. Nothing was changed.")
    return settings


def load_profiles(path: Path) -> list[Json]:
    data, _ = read_json(path)
    profiles = data.get("profiles")
    if data.get("format") != 1 or not isinstance(profiles, list) or not profiles:
        raise Problem(f'{path} needs "format": 1 and a non-empty "profiles" list')
    seen: set[str] = set()
    for profile in profiles:
        check_profile(profile, path)
        if profile["id"] in seen or is_snapshot_id(profile["id"]):
            raise Problem(f'{path}: the id "{profile["id"]}" is used twice or reserved')
        seen.add(profile["id"])
    return profiles


def check_profile(profile: object, path: Path) -> None:
    if not isinstance(profile, dict):
        raise Problem(f"{path}: each profile must be an object")
    ident, name = profile.get("id"), profile.get("name")
    if not isinstance(ident, str) or not isinstance(name, str) or not 0 < len(name) <= 40:
        raise Problem(f"{path}: each profile needs an id and a name of 1 to 40 characters")
    if ident != slug(name):
        raise Problem(f'{path}: the id of "{name}" must be "{slug(name)}"')
    systems = profile.get("systems")
    if (
        not isinstance(systems, dict)
        or sorted(systems) != sorted(SECTIONS)
        or not all(isinstance(value, dict) for value in systems.values())
    ):
        raise Problem(f'{path}: "{name}" must set exactly these systems: {", ".join(SECTIONS)}')
    reference, _ = read_json(PROFILES)
    absent = list(missing_keys(reference["profiles"][0]["systems"], systems, ""))
    if absent:
        raise Problem(f'{path}: "{name}" lacks: {", ".join(absent[:5])}')


def missing_keys(reference: Json, given: Json, prefix: str) -> Iterator[str]:
    """Settings a profile of this playbook names that the given one does not."""
    for key, value in reference.items():
        name = f"{prefix}{key}"
        if key not in given:
            yield name
        elif isinstance(value, dict) and name != "ops.budget":
            if isinstance(given[key], dict):
                yield from missing_keys(value, given[key], f"{name}.")
            else:
                yield name


def is_snapshot_id(ident: str) -> bool:
    rest = ident.removeprefix(BEFORE_ID)
    return ident.startswith(BEFORE_ID) and (rest == "" or rest[1:].isdigit() and rest[0] == "-")


def slug(name: str) -> str:
    """The id Control Room makes from a name: lowercase letters, digits and dashes."""
    out = ""
    for char in name.lower():
        if char.isascii() and char.isalnum():
            out += char
        elif not out.endswith("-"):
            out += "-"
    return out.strip("-")[:32] or "profile"


def holds(theirs: object, ours: object) -> bool:
    """Every value of ours is in theirs. A newer plugin may add keys; that is not a change."""
    if isinstance(ours, dict):
        return isinstance(theirs, dict) and all(
            key in theirs and holds(theirs[key], value) for key, value in ours.items()
        )
    return type(theirs) is type(ours) and theirs == ours


def by_id(custom: list[Json], ident: str) -> Json | None:
    return next((p for p in custom if p.get("id") == ident), None)


def write_store(path: Path, store: Json, seen: bytes) -> Path:
    """Backup, then replace the file in one step, unless it changed since we read it."""
    # Escaped to ASCII: the plugin may have cut a text in the middle of an emoji, and half
    # of one cannot be written as UTF-8.
    text = json.dumps(store)
    # A store that is a link (a synced or dotfiles folder) stays a link: its target is replaced.
    target = path.resolve()
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    backup = path.with_name(f"{path.name}.bak-{stamp}")
    number = 1
    while backup.exists():
        number += 1
        backup = path.with_name(f"{path.name}.bak-{stamp}-{number}")
    shutil.copy2(path, backup)
    mode = stat.S_IMODE(target.stat().st_mode)
    handle, temp = tempfile.mkstemp(dir=target.parent, prefix=".cr-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="ascii") as out:
            out.write(text)
        os.chmod(temp, mode)
        if target.read_bytes() != seen:
            raise Problem(
                "the store changed while this ran: a Claude Code session is writing to it. "
                "Close your sessions and run the step again. Nothing was changed."
            )
        os.replace(temp, target)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return backup


def describe(systems: Json) -> list[str]:
    auto, front = systems["autopilot"], systems["frontier"]
    router, perms = systems["router"], systems["permissions"]
    plan, cache = systems["plan"], systems["cache"]

    def on(flag: object) -> str:
        return "on" if flag else "off"

    ask = sorted(k for k, v in perms.items() if v == "ask")
    deny = sorted(k for k, v in perms.items() if v == "deny")
    # The classes trivial, simple, standard and hard route only the main conversation.
    used = ("explore", "plan", "general")
    if router["mainLoop"]:
        used = ("trivial", "simple", "standard", "hard", *used)
    routed = ", ".join(
        f"{k} {router['custom'][k]}" for k in used if router["custom"][k] != "session"
    )
    if auto["thresholdMode"] == "percent":
        point = f"{auto['thresholdPercent']}% of the context"
    else:
        point = f"{auto['thresholdTokens']} tokens"
    return [
        f"autopilot        {on(auto['enabled'])}, hand-off at {point}, notes in {auto['handoffFile']}",
        f"frontier max     {on(front['enabled'])}, effort {front['effort']}",
        f"release check    {on(systems['qa']['enabled'])}",
        f"lazy-exit guard  {on(systems['guard']['enabled'])}",
        f"model router     {router['strategy']}"
        + (f" ({routed})" if router["strategy"] == "custom" else ""),
        f"subagents        {systems['subagents']['mode']}",
        f"answer style     {systems['answers']['style']}",
        f"plan gates       {on(plan['gates'])}, economy at {plan['economyAt']}%, park at {plan['parkAt']}%",
        f"cache questions  model switch {on(cache['guardModelSwitch'])}, cold resume {on(cache['coldResume'])}",
        f"asks first       {', '.join(ask) if ask else 'nothing added by Control Room'}",
        f"denies           {', '.join(deny) if deny else 'nothing added by Control Room'}",
    ]


def cmd_show(profiles: list[Json]) -> int:
    for profile in profiles:
        print(f"{profile['name']}")
        for line in describe(profile["systems"]):
            print(f"  {line}")
    return 0


def live_systems(settings: Json) -> Json:
    return {name: settings[name] for name in SECTIONS}


def refuse_newer_settings(settings: Json) -> None:
    unknown = sorted(set(settings) - set(SECTIONS) - set(OTHER_KEYS))
    if unknown:
        raise Problem(
            f"your settings hold systems this tool does not know: {', '.join(unknown)}. A newer "
            "plugin wrote them. Nothing was changed."
        )


def snapshot(custom: list[Json], settings: Json) -> str:
    """Make sure the settings in use are saved under a name; add to custom if they are not."""
    live = live_systems(settings)
    for old in custom:
        if is_snapshot_id(str(old.get("id"))) and old.get("systems") == live:
            return f'keep   "{old.get("name")}" (it holds your settings as they are now)'
    name, number = BEFORE_NAME, 1
    while by_id(custom, slug(name)) is not None:
        number += 1
        name = f"{BEFORE_NAME} {number}"
    custom.append(
        {
            "id": slug(name),
            "name": name,
            "createdAt": int(time.time() * 1000),
            "systems": copy.deepcopy(live),
        }
    )
    return f'save   "{name}" (your settings as they are now)'


def refuse_clashes(custom: list[Json], profiles: list[Json]) -> None:
    clashes = [
        p["name"]
        for p in profiles
        if (old := by_id(custom, p["id"])) is not None
        and not holds(old.get("systems"), p["systems"])
    ]
    if clashes:
        raise Problem(
            f"you already have a different profile named: {', '.join(clashes)}.\n"
            "Nothing was changed. Rename yours in Control Room, or run add --replace."
        )


def merge(custom: list[Json], profile: Json) -> str:
    old = by_id(custom, profile["id"])
    if old is None:
        custom.append(copy.deepcopy(profile))
        return f'add    "{profile["name"]}"'
    if holds(old.get("systems"), profile["systems"]):
        return f'same   "{profile["name"]}" (already there)'
    custom[custom.index(old)] = copy.deepcopy(profile)
    return f'replace "{profile["name"]}" (yours is in the backup)'


def cmd_add(path: Path, profiles: list[Json], dry_run: bool, replace: bool) -> int:
    store, seen = read_json(path)
    settings = settings_of(store, path)
    refuse_newer_settings(settings)
    custom: list[Json] = copy.deepcopy(settings.get("customProfiles", []))
    if not replace:
        refuse_clashes(custom, profiles)
    lines = [snapshot(custom, settings)]
    lines += [merge(custom, profile) for profile in profiles]
    if len(custom) > MAX_PROFILES:
        raise Problem(
            f"that makes {len(custom)} saved profiles and Control Room keeps {MAX_PROFILES}. "
            "Delete some in Control Room (Setup), then run add again. Nothing was changed."
        )
    for line in lines:
        print(line)
    if custom == settings.get("customProfiles", []):
        print("nothing to write")
        return 0
    if dry_run:
        print("dry run: nothing was written")
        return 0
    settings["customProfiles"] = custom
    backup = write_store(path, store, seen)
    print(f"written. Backup: {backup.name}")
    print("Next: cr_profiles.py diff Ormus, to see what applying it changes.")
    print("Restart every Claude Code session that was open before this step.")
    return 0


def leaves(value: object, prefix: str) -> dict[str, object]:
    if not isinstance(value, dict):
        return {prefix: value}
    out: dict[str, object] = {}
    for key, inner in value.items():
        out.update(leaves(inner, f"{prefix}.{key}" if prefix else key))
    return out


def rank(*order: str) -> Callable[[object, object], bool]:
    """Looser when the value moves down the order. A value with no rank is marked too."""

    def looser(old: object, new: object) -> bool:
        if old not in order or new not in order:
            return True
        return order.index(str(new)) < order.index(str(old))

    return looser


def turned_off(old: object, new: object) -> bool:
    return bool(old) and not new


def turned_on(old: object, new: object) -> bool:
    return bool(new) and not old


def raised(old: object, new: object) -> bool:
    return isinstance(old, int | float) and isinstance(new, int | float) and new > old


def limit_gone(old: object, new: object) -> bool:
    """A budget limit that is removed or raised."""
    return old is not None and (new is None or raised(old, new))


def alert_lost(old: object, new: object) -> bool:
    return isinstance(old, list) and isinstance(new, list) and any(v not in new for v in old)


def acts_more(old: object, new: object) -> bool:
    order = ("off", "suggest", "auto")
    if old not in order or new not in order:
        return True
    return order.index(str(new)) > order.index(str(old))


# For each setting where a change can protect the reader less, or let the plugin act with
# nobody asking: the test of the old and the new value. Permissions are added below.
LOOSER: dict[str, Callable[[object, object], bool]] = {
    "subagents.mode": rank("unrestricted", "limit", "ask", "block"),
    "plan.economy.forks": rank("allow", "deny"),
    "ops.budget.atLimit": rank("notify", "ask", "finish"),
    "resources.level": rank("off", "high", "medium", "low"),
    "resources.enforcement": rank("inform", "limit", "strict"),
    # Protections and questions that can be turned off.
    "qa.enabled": turned_off,
    "plan.gates": turned_off,
    "cache.guardModelSwitch": turned_off,
    "cache.coldResume": turned_off,
    "ops.decisions": turned_off,
    "subagents.countTeammates": turned_off,
    # Things the plugin then does by itself.
    "autopilot.enabled": turned_on,
    "autopilot.autoContinue": turned_on,
    "autopilot.fallbackToCompact": turned_on,
    "autopilot.continuation": lambda old, new: old == "manual" and new != "manual",
    "guard.enabled": turned_on,
    "ops.watchers": turned_on,
    "ops.scout": acts_more,
    "cache.keepWarm": turned_on,
    # Limits and warnings.
    "subagents.limit": raised,
    "resources.cpu": raised,
    "resources.ram": raised,
    "cache.coldResumeTokens": raised,
    "plan.economyAt": raised,
    "plan.parkAt": raised,
    "plan.holdAt": raised,
    "plan.economy.thresholdTokens": raised,
    "plan.alerts": alert_lost,
    "ops.budget": lambda old, new: isinstance(old, dict) and new is None,
    "ops.budget.costUsd": limit_gone,
    "ops.budget.durationMs": limit_gone,
    "ops.budget.handoffs": limit_gone,
}


def protects_nothing(key: str, live: Json) -> bool:
    """A limit of a system that is off protects nobody."""
    if key in ("plan.economyAt", "plan.parkAt", "plan.holdAt", "plan.economy.thresholdTokens"):
        return not live["plan"].get("gates")
    if key in ("resources.cpu", "resources.ram"):
        return live["resources"].get("level") == "off"
    if key == "subagents.limit":
        return live["subagents"].get("mode") != "limit"
    return False


def loosens(key: str, old: object, new: object, live: Json) -> bool:
    if key.startswith("permissions."):
        return rank("default", "ask", "deny")(old, new)
    test = LOOSER.get(key)
    return test is not None and not protects_nothing(key, live) and test(old, new)


def changes(live: Json, systems: Json) -> list[tuple[str, object, object, bool]]:
    before, after = leaves(live, ""), leaves(systems, "")
    # A budget that appears or goes is one change, not one per field.
    for side, other, source in ((before, after, systems), (after, before, live)):
        if side.get("ops.budget", 0) is None and isinstance(source["ops"].get("budget"), dict):
            for key in [k for k in other if k.startswith("ops.budget.")]:
                del other[key]
            other["ops.budget"] = source["ops"]["budget"]
    out = []
    for key, new in after.items():
        if key not in before:
            # Your settings do not name it, so what the change does cannot be judged: marked.
            out.append((key, "(not set)", new, True))
        elif before[key] != new:
            out.append((key, before[key], new, loosens(key, before[key], new, live)))
    return out


def cmd_diff(path: Path, profiles: list[Json], name: str) -> int:
    store, _ = read_json(path)
    settings = settings_of(store, path)
    profile = by_id(profiles, slug(name))
    if profile is None:
        names = ", ".join(p["name"] for p in profiles)
        raise Problem(f'no profile "{name}" in this playbook. There are: {names}')
    found = changes(live_systems(settings), profile["systems"])
    print(f'applying "{profile["name"]}" replaces your Control Room settings:')
    for key, old, new, loose in found:
        mark = "   <-- protects less or acts more" if loose else ""
        print(f"  {key}: {json.dumps(old)} -> {json.dumps(new)}{mark}")
    loose_count = sum(1 for change in found if change[3])
    print(f"{len(found)} values change; {loose_count} protect less or let the plugin do more")
    return 0


def cmd_check(path: Path, profiles: list[Json]) -> int:
    store, _ = read_json(path)
    settings = settings_of(store, path)
    custom: list[Json] = settings.get("customProfiles", [])
    good = True
    for profile in profiles:
        old = by_id(custom, profile["id"])
        if old is None:
            state, good = "missing", False
        elif holds(old.get("systems"), profile["systems"]):
            state = "there"
        else:
            state, good = "there, but changed", False
        print(f"{profile['name']}: {state}")
    saved = [str(p.get("name")) for p in custom if is_snapshot_id(str(p.get("id")))]
    print(f"your saved settings: {', '.join(saved) if saved else 'none'}")
    active = str(settings.get("profile", ""))
    print(f"in use: {active}")
    for profile in profiles:
        if active == f"custom:{profile['id']}":
            same = holds(live_systems(settings), profile["systems"])
            print(f'settings match "{profile["name"]}": {"yes" if same else "no, edited since"}')
    ui = settings.get("ui")
    print(f"status bar: {ui.get('hud') if isinstance(ui, dict) else 'unknown'}")
    return 0 if good else 1


def cmd_remove(path: Path, profiles: list[Json], dry_run: bool, force: bool) -> int:
    store, seen = read_json(path)
    settings = settings_of(store, path)
    custom: list[Json] = settings.get("customProfiles", [])
    ours = {p["id"]: p for p in profiles}
    active = str(settings.get("profile", ""))
    if active.startswith("custom:") and active.removeprefix("custom:") in ours:
        raise Problem(
            "one of the playbook's profiles is in use. First go back to your own settings:\n"
            f'  claude -p "/cr profile {BEFORE_NAME}"   (or the later name that add printed)\n'
            "Then run remove again. Nothing was changed."
        )
    kept: list[Json] = []
    removed = 0
    for old in custom:
        profile = ours.get(str(old.get("id")))
        if profile is None:
            kept.append(old)
        elif holds(old.get("systems"), profile["systems"]) or force:
            print(f'remove "{old.get("name")}"')
            removed += 1
        else:
            print(f'keep   "{old.get("name")}" (you changed it; --force removes it too)')
            kept.append(old)
    if not removed:
        print("nothing to remove")
        return 0
    if dry_run:
        print("dry run: nothing was written")
        return 0
    settings["customProfiles"] = kept
    backup = write_store(path, store, seen)
    print(f"written. Backup: {backup.name}")
    print("The copies of your own settings stay; delete them in Control Room if you like.")
    return 0


def demo_step(title: str, run: Callable[[], int]) -> None:
    print(f"== {title}")
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = run()
    for line in buffer.getvalue().splitlines():
        # Backup names carry the time, so the demo prints a fixed word instead.
        if line.startswith("written. Backup:"):
            line = "written. Backup: (a copy of the store)"
        print(line)
    print(f"exit {code}")


def demo(profiles: list[Json]) -> int:
    with tempfile.TemporaryDirectory() as folder:
        store = Path(folder) / "project-sentinel_control-room-demo.json"
        shutil.copy(EXAMPLE_STORE, store)
        demo_step("add --dry-run", lambda: cmd_add(store, profiles, True, False))
        demo_step("add", lambda: cmd_add(store, profiles, False, False))
        demo_step("diff Ormus", lambda: cmd_diff(store, profiles, "Ormus"))
        demo_step("add again", lambda: cmd_add(store, profiles, False, False))
        demo_step("check", lambda: cmd_check(store, profiles))
        demo_step("remove", lambda: cmd_remove(store, profiles, False, False))
        demo_step("check after remove", lambda: cmd_check(store, profiles))
    return 0


def parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Add this playbook's profiles to Control Room.")
    parser.add_argument("command", nargs="?", choices=("show", "add", "diff", "check", "remove"))
    parser.add_argument("name", nargs="*", help="diff: the profile (default: Ormus)")
    parser.add_argument(
        "--demo", action="store_true", help="run on synthetic data in a temp folder"
    )
    parser.add_argument("--store", help="the plugin's store file")
    parser.add_argument("--profiles", help="a profiles file")
    parser.add_argument(
        "--dry-run", action="store_true", help="add or remove: print, write nothing"
    )
    parser.add_argument("--replace", action="store_true", help="add: overwrite a differing profile")
    parser.add_argument("--force", action="store_true", help="remove: also profiles you changed")
    args = parser.parse_args(argv)
    if args.demo and (args.command or args.store or args.profiles):
        parser.error("--demo takes no command, --store or --profiles")
    if not args.demo and args.command is None:
        parser.error("give a command: show, add, diff, check, remove, or --demo")
    if args.name and args.command != "diff":
        parser.error("only diff takes a profile name")
    return args


def run_command(args: argparse.Namespace) -> int:
    profiles = load_profiles(Path(args.profiles or PROFILES).expanduser())
    if args.demo:
        return demo(profiles)
    if args.command == "show":
        return cmd_show(profiles)
    path = find_store(args.store)
    if args.command == "add":
        return cmd_add(path, profiles, args.dry_run, args.replace)
    if args.command == "diff":
        return cmd_diff(path, profiles, " ".join(args.name) or "Ormus")
    if args.command == "check":
        return cmd_check(path, profiles)
    return cmd_remove(path, profiles, args.dry_run, args.force)


def main(argv: list[str] | None = None) -> int:
    args = parse(argv)
    try:
        return run_command(args)
    except (Problem, OSError) as error:
        print(f"cr_profiles: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
