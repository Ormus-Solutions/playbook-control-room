"""Offline tests: they work on copies of the synthetic store, never on a real one."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import cr_profiles  # noqa: E402

STORE_NAME = "project-sentinel_control-room-0000.json"


class Case(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.config = Path(self.folder.name)
        self.store_dir = self.config / "plugins" / "store"
        self.store_dir.mkdir(parents=True)
        self.store = self.store_dir / STORE_NAME
        self.store.write_bytes((ROOT / "examples" / "store.example.json").read_bytes())
        os.chmod(self.store, 0o600)

    def run_tool(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        env = {"CLAUDE_CONFIG_DIR": str(self.config)}
        with (
            mock.patch.dict(os.environ, env),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = cr_profiles.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def data(self) -> dict:
        return json.loads(self.store.read_text(encoding="utf-8"))

    def settings(self) -> dict:
        return self.data()["settings.v1"]

    def save(self, data: dict) -> None:
        self.store.write_text(json.dumps(data), encoding="utf-8")

    def custom(self) -> dict[str, dict]:
        return {p["id"]: p for p in self.settings()["customProfiles"]}

    def backups(self) -> list[Path]:
        return sorted(self.store_dir.glob(STORE_NAME + ".bak-*"))


class Add(Case):
    def test_adds_the_profiles_and_saves_the_current_settings(self) -> None:
        before = self.data()
        code, _, _ = self.run_tool("add")
        self.assertEqual(code, 0)
        custom = self.custom()
        self.assertEqual(set(custom), {"before-ormus", "ormus", "ormus-open", "ormus-economy"})
        for name in cr_profiles.SECTIONS:
            self.assertEqual(custom["before-ormus"]["systems"][name], before["settings.v1"][name])

    def test_changes_nothing_but_the_saved_profiles(self) -> None:
        before = self.data()
        self.run_tool("add")
        after = self.data()
        del before["settings.v1"]["customProfiles"], after["settings.v1"]["customProfiles"]
        self.assertEqual(after, before)

    def test_backs_up_first_and_keeps_the_file_mode(self) -> None:
        before = self.store.read_bytes()
        self.run_tool("add")
        self.assertEqual([b.read_bytes() for b in self.backups()], [before])
        self.assertEqual(stat.S_IMODE(self.store.stat().st_mode), 0o600)
        self.assertEqual(list(self.store_dir.glob(".cr-*")), [])

    def test_a_backup_is_never_taken_for_the_store(self) -> None:
        self.run_tool("add")
        self.assertEqual(cr_profiles.find_store(str(self.store)), self.store)
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.config)}):
            self.assertEqual(cr_profiles.find_store(None), self.store)

    def test_a_second_run_writes_nothing(self) -> None:
        self.run_tool("add")
        first = self.store.read_bytes()
        code, out, _ = self.run_tool("add")
        self.assertEqual(code, 0)
        self.assertIn("nothing to write", out)
        self.assertEqual(self.store.read_bytes(), first)
        self.assertEqual(len(self.backups()), 1)

    def test_dry_run_writes_nothing(self) -> None:
        before = self.store.read_bytes()
        code, out, _ = self.run_tool("add", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("dry run", out)
        self.assertEqual(self.store.read_bytes(), before)
        self.assertEqual(self.backups(), [])

    def test_your_own_profile_of_the_same_name_is_not_overwritten(self) -> None:
        self.run_tool("add")
        data = self.data()
        mine = next(p for p in data["settings.v1"]["customProfiles"] if p["id"] == "ormus")
        mine["systems"]["answers"] = {"style": "quest"}
        self.save(data)
        before = self.store.read_bytes()
        code, _, err = self.run_tool("add")
        self.assertEqual(code, 2)
        self.assertIn("Ormus", err)
        self.assertEqual(self.store.read_bytes(), before)
        code, _, _ = self.run_tool("add", "--replace")
        self.assertEqual(code, 0)
        self.assertNotEqual(self.custom()["ormus"]["systems"]["answers"], {"style": "quest"})

    def test_settings_changed_since_the_first_copy_get_a_copy_of_their_own(self) -> None:
        self.run_tool("add")
        self.run_tool("remove")
        data = self.data()
        data["settings.v1"]["permissions"]["commit"] = "deny"
        self.save(data)
        code, out, _ = self.run_tool("add")
        self.assertEqual(code, 0)
        self.assertIn('save   "Before Ormus 2"', out)
        custom = self.custom()
        self.assertEqual(custom["before-ormus-2"]["systems"]["permissions"]["commit"], "deny")
        self.assertNotEqual(custom["before-ormus"]["systems"]["permissions"]["commit"], "deny")
        self.assertIn("nothing to write", self.run_tool("add")[1])

    def test_settings_equal_to_a_playbook_profile_are_copied_too(self) -> None:
        self.run_tool("add")
        data = self.data()
        data["settings.v1"].update(copy.deepcopy(self.custom()["ormus-open"]["systems"]))
        self.save(data)
        code, out, _ = self.run_tool("add")
        self.assertEqual(code, 0)
        self.assertIn('save   "Before Ormus 2"', out)
        self.assertEqual(
            self.custom()["before-ormus-2"]["systems"], self.custom()["ormus-open"]["systems"]
        )

    def test_half_an_emoji_in_the_store_survives(self) -> None:
        data = self.data()
        data["run.v1.x"] = {"title": "cut here " + chr(0xD83D)}
        self.store.write_text(json.dumps(data), encoding="ascii")
        self.assertEqual(self.run_tool("add")[0], 0)
        self.assertEqual(self.data()["run.v1.x"], data["run.v1.x"])

    def test_a_linked_store_stays_a_link(self) -> None:
        real = self.config / "synced.json"
        self.store.rename(real)
        self.store.symlink_to(real)
        self.assertEqual(self.run_tool("add")[0], 0)
        self.assertTrue(self.store.is_symlink())
        self.assertIn("ormus", json.dumps(json.loads(real.read_text(encoding="ascii"))))

    def test_settings_from_a_newer_plugin_are_refused(self) -> None:
        data = self.data()
        data["settings.v1"]["aNewSystem"] = {"on": True}
        self.save(data)
        before = self.store.read_bytes()
        code, _, err = self.run_tool("add")
        self.assertEqual(code, 2)
        self.assertIn("aNewSystem", err)
        self.assertEqual(self.store.read_bytes(), before)

    def test_before_ormus_is_never_overwritten(self) -> None:
        self.run_tool("add")
        saved = self.custom()["before-ormus"]
        data = self.data()
        data["settings.v1"]["answers"] = {"style": "mission"}
        self.save(data)
        self.run_tool("add")
        self.assertEqual(self.custom()["before-ormus"], saved)

    def test_more_profiles_than_control_room_keeps_is_refused(self) -> None:
        data = self.data()
        systems = {name: data["settings.v1"][name] for name in cr_profiles.SECTIONS}
        data["settings.v1"]["customProfiles"] = [
            {"id": f"p{n}", "name": f"p{n}", "createdAt": 0, "systems": systems}
            for n in range(cr_profiles.MAX_PROFILES - 3)
        ]
        self.save(data)
        before = self.store.read_bytes()
        code, _, err = self.run_tool("add")
        self.assertEqual(code, 2)
        self.assertIn(str(cr_profiles.MAX_PROFILES), err)
        self.assertEqual(self.store.read_bytes(), before)

    def test_a_write_during_the_run_stops_it(self) -> None:
        real = cr_profiles.shutil.copy2

        def copy_then_write(source: Path, target: Path) -> None:
            real(source, target)
            data = self.data()
            data["run.v1.other"] = {"from": "another session"}
            self.save(data)

        with mock.patch.object(cr_profiles.shutil, "copy2", copy_then_write):
            code, _, err = self.run_tool("add")
        self.assertEqual(code, 2)
        self.assertIn("changed", err)
        self.assertIn("run.v1.other", self.data())
        self.assertEqual(self.settings()["customProfiles"], [])
        self.assertEqual(list(self.store_dir.glob(".cr-*")), [])


class Refusals(Case):
    def assert_refused(self, words: str) -> None:
        before = self.store.read_bytes()
        code, _, err = self.run_tool("add")
        self.assertEqual(code, 2)
        self.assertIn(words, err)
        self.assertEqual(self.store.read_bytes(), before)

    def test_unknown_settings_shape(self) -> None:
        for key in ("version", "defaults"):
            data = json.loads(
                (ROOT / "examples" / "store.example.json").read_text(encoding="utf-8")
            )
            data["settings.v1"][key] = 99
            self.save(data)
            self.assert_refused("Nothing was changed")

    def test_no_settings_yet(self) -> None:
        self.save({"runs.counter.v1": 1})
        self.assert_refused("/cr profile")

    def test_a_missing_system(self) -> None:
        data = self.data()
        del data["settings.v1"]["plan"]
        self.save(data)
        self.assert_refused("plan")

    def test_not_json(self) -> None:
        self.store.write_text("{half", encoding="utf-8")
        self.assert_refused("not valid JSON")

    def test_no_store_file(self) -> None:
        self.store.unlink()
        code, _, err = self.run_tool("add")
        self.assertEqual(code, 2)
        self.assertIn('claude -p "/cr profile"', err)

    def test_two_store_files(self) -> None:
        (self.store_dir / "project-sentinel_control-room-1111.json").write_bytes(
            self.store.read_bytes()
        )
        code, _, err = self.run_tool("add")
        self.assertEqual(code, 2)
        self.assertIn("--store", err)
        code, _, _ = self.run_tool("add", "--store", str(self.store))
        self.assertEqual(code, 0)


class CheckAndRemove(Case):
    def test_check_fails_until_added(self) -> None:
        self.assertEqual(self.run_tool("check")[0], 1)
        self.run_tool("add")
        self.assertEqual(self.run_tool("check")[0], 0)

    def test_check_allows_keys_a_newer_plugin_adds(self) -> None:
        self.run_tool("add")
        data = self.data()
        for profile in data["settings.v1"]["customProfiles"]:
            profile["systems"]["autopilot"]["aNewKey"] = True
        self.save(data)
        self.assertEqual(self.run_tool("check")[0], 0)

    def test_check_says_when_the_settings_in_use_were_edited(self) -> None:
        self.run_tool("add")
        data = self.data()
        settings = data["settings.v1"]
        settings.update(copy.deepcopy(self.custom()["ormus"]["systems"]))
        settings["profile"] = "custom:ormus"
        self.save(data)
        self.assertIn('settings match "Ormus": yes', self.run_tool("check")[1])
        data["settings.v1"]["answers"] = {"style": "brief"}
        self.save(data)
        self.assertIn("no, edited since", self.run_tool("check")[1])

    def test_remove_is_refused_while_a_profile_is_in_use(self) -> None:
        self.run_tool("add")
        data = self.data()
        data["settings.v1"]["profile"] = "custom:ormus-open"
        self.save(data)
        before = self.store.read_bytes()
        code, _, err = self.run_tool("remove")
        self.assertEqual(code, 2)
        self.assertIn("Before Ormus", err)
        self.assertEqual(self.store.read_bytes(), before)

    def test_remove_keeps_what_you_changed_and_your_own_profiles(self) -> None:
        self.run_tool("add")
        data = self.data()
        custom = data["settings.v1"]["customProfiles"]
        next(p for p in custom if p["id"] == "ormus")["systems"]["answers"] = {"style": "quest"}
        custom.append({"id": "mine", "name": "mine", "createdAt": 0, "systems": {}})
        self.save(data)
        self.run_tool("remove")
        self.assertEqual(set(self.custom()), {"before-ormus", "ormus", "mine"})
        self.run_tool("remove", "--force")
        self.assertEqual(set(self.custom()), {"before-ormus", "mine"})


class Diff(Case):
    def marked(self, name: str = "Ormus") -> set[str]:
        code, out, _ = self.run_tool("diff", *name.split())
        self.assertEqual(code, 0)
        return {
            line.split(":")[0].strip()
            for line in out.splitlines()
            if "protects less or acts more" in line
        }

    def strict(self) -> None:
        data = self.data()
        settings = data["settings.v1"]
        settings["permissions"]["commit"] = "deny"
        settings["permissions"]["push"] = "deny"
        settings["subagents"].update(mode="block")
        settings["resources"]["level"] = "low"
        settings["plan"].update(gates=True, parkAt=70, holdAt=80)
        self.save(data)

    def test_diff_writes_nothing(self) -> None:
        before = self.store.read_bytes()
        self.marked()
        self.assertEqual(self.store.read_bytes(), before)

    def test_every_way_a_strict_reader_is_loosened_is_marked(self) -> None:
        self.strict()
        self.assertLessEqual(
            {
                "permissions.commit",
                "permissions.push",
                "subagents.mode",
                "resources.level",
                "plan.parkAt",
                "plan.holdAt",
            },
            self.marked(),
        )

    def test_a_budget_that_goes_or_stops_asking_is_marked(self) -> None:
        data = self.data()
        budget = {"costUsd": None, "durationMs": None, "handoffs": 2, "atLimit": "ask"}
        data["settings.v1"]["ops"]["budget"] = budget
        self.save(data)
        self.assertLessEqual({"ops.budget.atLimit", "ops.budget.handoffs"}, self.marked())
        systems = copy.deepcopy(cr_profiles.live_systems(self.settings()))
        without = copy.deepcopy(systems)
        without["ops"]["budget"] = None
        found = {c[0]: c[3] for c in cr_profiles.changes(systems, without)}
        self.assertEqual(found, {"ops.budget": True})
        self.assertEqual(
            {c[0]: c[3] for c in cr_profiles.changes(without, systems)}, {"ops.budget": False}
        )

    def test_a_reader_who_waits_to_continue_is_told(self) -> None:
        data = self.data()
        data["settings.v1"]["autopilot"]["continuation"] = "manual"
        self.save(data)
        self.assertIn("autopilot.continuation", self.marked())

    def test_spending_limits_and_alerts_that_go_are_marked(self) -> None:
        data = self.data()
        settings = data["settings.v1"]
        settings["ops"]["budget"] = {
            "costUsd": 5,
            "durationMs": 60000,
            "handoffs": None,
            "atLimit": "notify",
        }
        settings["plan"]["alerts"] = [25, 40]
        self.save(data)
        marked = self.marked()
        self.assertLessEqual({"ops.budget.costUsd", "ops.budget.durationMs", "plan.alerts"}, marked)
        self.assertNotIn("ops.budget.handoffs", marked)

    def test_what_the_plugin_starts_to_do_by_itself_is_marked(self) -> None:
        self.assertIn("guard.enabled", self.marked())
        live = cr_profiles.live_systems(self.settings())
        eager = copy.deepcopy(live)
        eager["ops"]["scout"] = "auto"
        eager["autopilot"]["fallbackToCompact"] = False
        found = {c[0]: c[3] for c in cr_profiles.changes(live, eager)}
        self.assertEqual(found, {"ops.scout": True, "autopilot.fallbackToCompact": False})
        back = {c[0]: c[3] for c in cr_profiles.changes(eager, live)}
        self.assertEqual(back, {"ops.scout": False, "autopilot.fallbackToCompact": True})

    def test_a_setting_your_store_does_not_name_is_shown(self) -> None:
        data = self.data()
        del data["settings.v1"]["permissions"]["dangerous"]
        self.save(data)
        self.assertIn("permissions.dangerous", self.marked("Ormus open"))

    def test_a_custom_machine_load_level_is_marked(self) -> None:
        data = self.data()
        data["settings.v1"]["resources"]["level"] = "custom"
        self.save(data)
        self.assertIn("resources.level", self.marked())

    def test_a_ceiling_of_a_gate_that_was_off_is_not_marked(self) -> None:
        self.assertNotIn("plan.parkAt", self.marked())

    def test_on_fresh_settings_ormus_loosens_no_permission_and_open_does(self) -> None:
        self.assertEqual({k for k in self.marked() if k.startswith("permissions.")}, set())
        opened = {k for k in self.marked("Ormus open") if k.startswith("permissions.")}
        self.assertIn("permissions.dangerous", opened)
        self.assertIn("permissions.gitDestructive", opened)

    def test_the_questions_ormus_turns_off_are_marked(self) -> None:
        self.assertLessEqual(
            {"cache.guardModelSwitch", "cache.coldResume", "ops.decisions"}, self.marked()
        )

    def test_a_name_the_playbook_does_not_have(self) -> None:
        code, _, err = self.run_tool("diff", "Nobody")
        self.assertEqual(code, 2)
        self.assertIn("Ormus open", err)


class Arguments(Case):
    def test_demo_takes_nothing_else(self) -> None:
        for extra in (["remove"], ["--store", str(self.store)]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                cr_profiles.main(["--demo", *extra])

    def test_remove_dry_run_writes_nothing(self) -> None:
        self.run_tool("add")
        before = self.store.read_bytes()
        self.assertIn("dry run", self.run_tool("remove", "--dry-run")[1])
        self.assertEqual(self.store.read_bytes(), before)

    def test_a_broken_profiles_file_is_a_message_not_a_crash(self) -> None:
        path = self.config / "p.json"
        empty = {name: {} for name in cr_profiles.SECTIONS}
        for text in (
            '{"format": 1, "profiles": ["x"]}',
            '{"format": 1, "profiles": [{"id": "a", "name": "a", "systems": {}}]}',
            json.dumps({"format": 1, "profiles": [{"id": "a", "name": "a", "systems": empty}]}),
        ):
            path.write_text(text, encoding="utf-8")
            code, _, err = self.run_tool("show", "--profiles", str(path))
            self.assertEqual(code, 2)
            self.assertIn("cr_profiles:", err)


class ShippedProfiles(unittest.TestCase):
    def setUp(self) -> None:
        loaded = cr_profiles.load_profiles(ROOT / "profiles" / "ormus.json")
        self.systems = {p["id"]: p["systems"] for p in loaded}

    def differing(self, left: str, right: str) -> set[str]:
        return {n for n in cr_profiles.SECTIONS if self.systems[left][n] != self.systems[right][n]}

    def test_open_differs_only_in_permissions_and_is_the_looser_one(self) -> None:
        self.assertEqual(self.differing("ormus", "ormus-open"), {"permissions"})
        self.assertEqual(set(self.systems["ormus-open"]["permissions"].values()), {"default"})
        # The example store holds a fresh install's permissions: Ormus keeps every one of them.
        store = json.loads((ROOT / "examples" / "store.example.json").read_text(encoding="utf-8"))
        self.assertEqual(self.systems["ormus"]["permissions"], store["settings.v1"]["permissions"])

    def test_economy_differs_only_in_an_earlier_hand_off(self) -> None:
        self.assertEqual(self.differing("ormus", "ormus-economy"), {"autopilot"})
        early = dict(self.systems["ormus-economy"]["autopilot"])
        normal = dict(self.systems["ormus"]["autopilot"])
        self.assertLess(early.pop("thresholdPercent"), normal.pop("thresholdPercent"))
        self.assertEqual(early, normal)

    def test_the_example_profiles_file_loads(self) -> None:
        self.assertTrue(cr_profiles.load_profiles(ROOT / "examples" / "profiles.example.json"))

    def test_an_id_control_room_would_rename_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "p.json"
            data = json.loads(
                (ROOT / "examples" / "profiles.example.json").read_text(encoding="utf-8")
            )
            data["profiles"][0]["id"] = "other"
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(cr_profiles.Problem):
                cr_profiles.load_profiles(path)


class Demo(unittest.TestCase):
    def test_the_demo_prints_the_expected_output(self) -> None:
        done = subprocess.run(
            ["bash", str(ROOT / "examples" / "run.sh")], capture_output=True, text=True, check=True
        )
        expected = (ROOT / "examples" / "expected-output.txt").read_text(encoding="utf-8")
        self.assertEqual(done.stdout, expected)


if __name__ == "__main__":
    unittest.main()
