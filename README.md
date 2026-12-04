# Control Room, set up the way Ormus runs it

Install the Control Room plugin for Claude Code and add the Ormus profiles to it.

## What it is

Control Room is the panel of [Project Sentinel](https://github.com/HermeticOrmus/project-sentinel),
a Claude Code plugin that keeps long runs on track. Before the context fills,
Claude writes handoff notes, clears the context and continues in a fresh one
(the plugin calls this Autopilot). A status bar shows the context, the plan
usage and the run's milestones. Policies for effort, models, subagents and
risky actions are set in one place.

All of those settings together are a "profile". This playbook installs the
plugin from the Ormus fork and adds three profiles to it. The pattern is
called configuration as data: the setup is a file that a program adds and
removes, so nobody clicks through a panel and misses a switch.

Applying a profile replaces all your Control Room settings. It does not merge
them. Your own settings are first saved as a profile named "Before Ormus", and
`diff` shows every value that would change before you apply.

## What it saved me

The author's setup, as it is: with these settings a long run hands off to a
fresh context instead of stopping at a full one, and the milestones in the
status bar show how far it is. Nothing was measured for this playbook, so no
numbers are claimed.

## The three profiles

| Setting | `Ormus` | `Ormus open` | `Ormus economy` |
|---|---|---|---|
| Autopilot hand-off | 80% of the context | 80% | 30% |
| Permission categories | the plugin's fresh-install defaults | all on Default | the plugin's fresh-install defaults |
| Force push, resets, dangerous commands | denied by Control Room | no deny from these categories | denied by Control Room |

**Start with `Ormus`.** `Ormus open` is the exact setup the author runs. Its
permission categories add no question and no deny, so for those your Claude
Code permission settings alone decide. Other parts of the plugin still act: the
plan gates refuse forks and hold automated turns, and the plugin can refuse an
obviously destructive command if its own check fails. Apply `Ormus open` only
if you know what your own permission settings allow.

**If your settings are stricter than a fresh install, every profile here
loosens them**: permissions, subagent limits, machine-load limits, budgets and
earlier plan gates are all replaced. Compared with a fresh install, `Ormus`
turns off three questions and turns on the guard that pushes Claude to
continue. Run `diff` first and read the lines marked `protects less or acts more`.

All three also set:

| System | Value | What you notice |
|---|---|---|
| Frontier Max | on, effort High (a fresh install has Extra High), a hard turn is lifted to Extra High | thorough work; less effort than the plugin's default on easy turns |
| Release check | on | Claude is told to verify before it says done |
| Lazy-exit guard | on, standard | Claude is pushed to continue when it stops early |
| Model router | subagents only: Explore and general agents on Sonnet; Plan agents keep your model; a model Claude picks itself is kept | cheaper subagents, same main model |
| Answer style | Simplified Technical English | short, plain sentences |
| Cache questions | no question before a model switch or a cold resume | fewer dialogs, and a large re-read can happen without asking |
| Operations | watchers on, decision inbox off, a notice after 4 handoffs | a run can park and wake itself |
| Plan gates | on: economy at 60% of the 7-day window, park and hold at 99%; alerts at 50, 75, 90 | from 60% Explore agents use Haiku and forks are refused; at 99% the run writes its notes and waits for the reset |

## Who it is for

People who run Claude Code for long tasks and want it to carry on past a full
context. Skip it if you use only Codex or Grok: this is a Claude Code plugin.
Skip it if you do not want a plugin that sends prompts and clears the context
by itself.

## Requirements

| Tool | Version | Check |
|---|---|---|
| Claude Code | 2.1.289 or newer, with plugin support | `claude --version` |
| Python | 3.11 or newer | `python3 --version` |
| git | any recent version | `git --version` |
| Project Sentinel | 1.8.2 (the Ormus fork; installed in the steps) | `claude plugin list` |
| Herdr | not needed for this playbook | none |

Tested on Linux with Claude Code 2.1.336 and Project Sentinel 1.8.2, on a
fresh Claude Code configuration folder. macOS and Windows are not tested with
this playbook.

## Quick start

### Hand it to your agent

```bash
git clone https://github.com/Ormus-Solutions/playbook-control-room
cd playbook-control-room
```

Clone this repo, open Claude Code inside the clone, and paste this:

```text
Read PLAYBOOK.md in this repo and follow it step by step to install Control
Room and apply the profile "Ormus". After each step, run its "Verify:" command
and compare the result with "Expected:". If they differ, stop and tell me what
you saw. Ask me before each step that installs something or changes a file
outside this repo. Before you apply the profile, show me the output of the diff
step and wait for my yes. Do not apply "Ormus open" unless I ask for it by that
name. When you finish, run the "Done when" checks, show me their output, and
tell me how to undo it.
```

### Do it by hand

Close your other Claude Code sessions first. If you already have a marketplace
named `control-room`, read step 2 of [PLAYBOOK.md](PLAYBOOK.md) first. Then run
these in a terminal, in the clone:

```bash
claude plugin marketplace add HermeticOrmus/project-sentinel
claude plugin install project-sentinel@control-room
claude plugin list   # continue if project-sentinel shows 1.8.2, the tested version
claude -p "/cr profile" < /dev/null
python3 src/cr_profiles.py add
python3 src/cr_profiles.py diff Ormus
```

Read the diff. If you want those changes, continue:

```bash
claude -p "/cr profile Ormus" < /dev/null
python3 src/cr_profiles.py check
claude -p "/cr hud both" < /dev/null
```

The `check` must show `Ormus: there`, `in use: custom:ormus` and
`settings match "Ormus": yes`. Note its `status bar:` line before the last
command: it is what "Undo" in [PLAYBOOK.md](PLAYBOOK.md) puts back. Then add
`.control-room/` to your global git ignore (step 4), open a new Claude Code
session and type `/cr`.

## Preview

The output of `bash examples/run.sh`. It runs the whole round on a synthetic
store in a temp folder and does not touch your settings:

```text
== add --dry-run
save   "Before Ormus" (your settings as they are now)
add    "Ormus"
add    "Ormus open"
add    "Ormus economy"
dry run: nothing was written
exit 0
== add
save   "Before Ormus" (your settings as they are now)
add    "Ormus"
add    "Ormus open"
add    "Ormus economy"
written. Backup: (a copy of the store)
Next: cr_profiles.py diff Ormus, to see what applying it changes.
Restart every Claude Code session that was open before this step.
exit 0
== diff Ormus
applying "Ormus" replaces your Control Room settings:
  autopilot.thresholdPercent: 70 -> 80
  autopilot.handoffFile: "NEXT_SESSION_PROMPT.md" -> ".control-room/run-{run}.md"
  frontier.effort: "xhigh" -> "high"
  frontier.autoEscalate: false -> true
  qa.enabled: false -> true
  guard.enabled: false -> true   <-- protects less or acts more
  router.strategy: "off" -> "custom"
  router.mainLoop: true -> false
  router.custom.explore: "haiku" -> "sonnet"
  subagents.limit: 2 -> 3
  answers.style: "standard" -> "ste"
  cache.guardModelSwitch: true -> false   <-- protects less or acts more
  cache.coldResume: true -> false   <-- protects less or acts more
  ops.decisions: true -> false   <-- protects less or acts more
  ops.scout: "suggest" -> "off"
  plan.rate: false -> true
  plan.gates: false -> true
  plan.parkAt: 85 -> 99
  plan.holdAt: 95 -> 99
  plan.economy.thresholdTokens: 150000 -> 10000000
  plan.alerts: [] -> [50, 75, 90]
  ops.budget: null -> {"costUsd": null, "durationMs": null, "handoffs": 4, "atLimit": "notify"}
22 values change; 4 protect less or let the plugin do more
exit 0
== add again
keep   "Before Ormus" (it holds your settings as they are now)
same   "Ormus" (already there)
same   "Ormus open" (already there)
same   "Ormus economy" (already there)
nothing to write
exit 0
== check
Ormus: there
Ormus open: there
Ormus economy: there
your saved settings: Before Ormus
in use: normal
status bar: band
exit 0
== remove
remove "Ormus"
remove "Ormus open"
remove "Ormus economy"
written. Backup: (a copy of the store)
The copies of your own settings stay; delete them in Control Room if you like.
exit 0
== check after remove
Ormus: missing
Ormus open: missing
Ormus economy: missing
your saved settings: Before Ormus
in use: normal
status bar: band
exit 1
```

## Files

| Path | What it is |
|---|---|
| `PLAYBOOK.md` | the steps, for an agent or a person |
| `profiles/ormus.json` | the three profiles |
| `src/cr_profiles.py` | shows, adds, compares, checks and removes the profiles |
| `examples/` | a synthetic store, an example profiles file and the expected output |
| `tests/` | offline tests that pin the behaviour on the synthetic data |
| `check.sh` | the one gate: tests, placeholders, scrub |
| `scripts/scrub.sh` | the scrub check, copied from playbook-packaging |
| `CHANGELOG.md` | what changed, newest first |

## Credits

Project Sentinel is made by its contributors, first by
[Arjun0014](https://github.com/Arjun0014/project-sentinel), under the MIT
license. The Ormus fork adds the plan gates, the Economy profile and a leaner
handoff. This playbook is by Ormus (Ormus Solutions), packaged with
[playbook-packaging](https://github.com/Ormus-Solutions/playbook-packaging).
MIT license.
