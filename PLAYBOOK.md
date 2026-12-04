# Control Room, set up the way Ormus runs it: the playbook

This file is written for a coding agent (Claude Code) and is readable by a
person. Do the steps in order. Each step is one action, a "Verify:" command and
the result to expect. Stop at the first result that does not match and report
what you saw.

## Goal

The Project Sentinel plugin (the Control Room panel) is installed in Claude
Code, the profiles `Ormus`, `Ormus open` and `Ormus economy` are saved in it,
`Ormus` is in use, and the earlier settings are saved as `Before Ormus`.

## Before you start

| Need | Check | Expected | If it fails |
|---|---|---|---|
| Claude Code 2.1.289 or newer | `claude --version` | a version of 2.1.289 or higher | run `claude update` |
| Python 3.11 or newer | `python3 -c 'import sys; print(sys.version_info >= (3, 11))'` | `True` | install a newer Python from python.org or your package manager |
| git | `git --version` | a version line | install git |

Read "Safety" at the end before step 3. The plugin runs inside Claude Code and
acts by itself.

The `claude -p "/cr ..."` commands below run one Control Room command in a new,
short Claude Code process. The plugin answers it by itself. `< /dev/null` stops
a warning about missing input.

## Steps

### 1. Run the demo on the synthetic data

This shows what the profile tool does before anything on your machine changes.

```bash
bash examples/run.sh
```

Verify: `bash examples/run.sh | diff - examples/expected-output.txt && echo same`
Expected: `same`

### 2. Add the marketplace of the Ormus fork

A marketplace is a git repo that lists plugins. First look at what you have:

```bash
claude plugin marketplace list
```

If no `control-room` is listed, add it:

```bash
claude plugin marketplace add HermeticOrmus/project-sentinel
```

If `control-room` is listed with another source, stop and ask the person. To
switch, first copy the folder `plugins/store` of the Claude Code configuration
folder (`~/.claude` unless `CLAUDE_CONFIG_DIR` is set) to a safe place. Then run
`claude plugin marketplace remove control-room`, which also uninstalls the
plugin, and run the add command above. In our test the saved settings stayed
through the switch.

Verify: `claude plugin marketplace list`
Expected: `control-room` with the source `GitHub (HermeticOrmus/project-sentinel)`

### 3. Install the plugin

```bash
claude plugin install project-sentinel@control-room
```

If it was installed from this marketplace before, run
`claude plugin update project-sentinel@control-room`.

Verify: `claude plugin list`
Expected: `project-sentinel@control-room`, version `1.8.2`, enabled. This
playbook is tested with 1.8.2 only. If the version differs, tell the person and
continue only on their yes.

### 4. Keep the handoff notes out of git

With these profiles the plugin writes its handoff notes into `.control-room/`
inside your project. This adds that folder to your global git ignore file, so a
`git add -A` cannot publish the notes. Ask the person first.

```bash
file=$(git config --global --path core.excludesFile || echo "${XDG_CONFIG_HOME:-$HOME/.config}/git/ignore")
mkdir -p "$(dirname "$file")"
grep -qxF '.control-room/' "$file" 2>/dev/null || printf '\n.control-room/\n' >> "$file"
```

Verify: `d=$(mktemp -d) && git init -q "$d" && git -C "$d" check-ignore -q .control-room/run-1.md && echo ignored`
Expected: `ignored`

### 5. Let the plugin write its settings once

```bash
claude -p "/cr profile" < /dev/null
```

Verify: `ls "${CLAUDE_CONFIG_DIR:-$HOME/.claude}"/plugins/store/project-sentinel_control-room-*.json`
Expected: one file

### 6. Add the profiles

Ask the person to close their other Claude Code sessions first. A session that
has the plugin loaded keeps its own copy of the settings. If a Control Room
setting changes in it later, it writes that old copy back. The session that runs
this playbook counts too: change no Control Room setting in it, and close it
when you are done.

```bash
python3 src/cr_profiles.py add --dry-run
python3 src/cr_profiles.py add
```

The tool saves your settings as `Before Ormus`, adds the three profiles and
makes a backup of the file next to it. It does not change the settings in use.
Write down the name in its first line: it is your way back. `Before Ormus` is
the first copy. A later run saves the settings of that moment as
`Before Ormus 2` or higher, unless a copy already holds them. The tool stops if
Control Room would hold more than 12 saved profiles.

Verify: `python3 src/cr_profiles.py check`
Expected: `Ormus: there`, `Ormus open: there`, `Ormus economy: there` and
`your saved settings:` followed by that name

### 7. Look at what applying the profile changes

Applying a profile replaces all Control Room settings.

```bash
python3 src/cr_profiles.py diff Ormus
```

Show the whole output to the person and name the lines marked
`protects less or acts more`. Wait for their yes before step 8.

Verify: `python3 src/cr_profiles.py diff Ormus | tail -1`
Expected: a line like `22 values change; 4 protect less or let the plugin do more`
on a fresh install (your numbers depend on your settings)

### 8. Apply the profile Ormus

This uses Control Room's own command.

```bash
claude -p "/cr profile Ormus" < /dev/null
```

Verify: `python3 src/cr_profiles.py check`
Expected: `in use: custom:ormus` and `settings match "Ormus": yes`

### 9. Show the status bar in both places

Display settings are not part of a profile. First write down the value in the
`status bar:` line of `python3 src/cr_profiles.py check`: "Undo" puts it back.

```bash
claude -p "/cr hud both" < /dev/null
```

Verify: `python3 src/cr_profiles.py check`
Expected: `status bar: both`

### 10. Open the panel in a new session

Ask the person to start a new Claude Code session and type `/cr`.

Verify: the person looks at the screen
Expected: the Control Room panel opens and names the profile `Ormus`

## Adapt it

| Setting | Where | Example |
|---|---|---|
| Plain answers instead of Simplified Technical English | in a session | `/cr style standard` |
| Hand-off earlier or later | in the panel, under Context | 60% |
| Frontier Max off, to use fewer tokens | in a session | `/cr frontier off` |
| Ask again before a model switch | in a session | `/cr cache guard on` |
| Ask again before a cold resume | in the panel, under Context, Cache | Cold Resume Guard on |
| Another profile of this playbook | first see "Switch profiles" below | `/cr profile Ormus economy` |
| Your own profiles file | `--profiles` of the tool | `python3 src/cr_profiles.py --profiles examples/profiles.example.json show` |

To read what a profile sets: `python3 src/cr_profiles.py show`.

### Switch profiles

Applying a profile replaces the settings in use, your own changes included.
Close your sessions first, then run these in a terminal in the clone:

```bash
python3 src/cr_profiles.py add
python3 src/cr_profiles.py diff Ormus economy
claude -p "/cr profile Ormus economy" < /dev/null
```

The first command saves the settings you have now as a copy.

## Done when

- `python3 -m unittest discover -s tests` ends with `OK`.
- `claude plugin list` shows `project-sentinel@control-room` enabled.
- `python3 src/cr_profiles.py check` shows the three profiles, your saved
  settings and `in use: custom:ormus`.
- A new session shows the status bar, and `/cr` opens the panel.

## Undo

Close your Claude Code sessions first, the one that ran this playbook included,
and run these in a terminal in the clone. An open session can write the new
settings back. Undo replaces the settings in use. If you changed settings after
the install and want to keep them, run `python3 src/cr_profiles.py add` first:
it saves them as a copy.

1. Go back to your own settings. Use the name that step 6 printed at the
   install; `Before Ormus` is the first copy:

```bash
claude -p "/cr profile Before Ormus" < /dev/null
```

`python3 src/cr_profiles.py check` then shows `in use: custom:before-ormus`.

2. Take the three profiles out:

```bash
python3 src/cr_profiles.py remove
```

It prints three `remove` lines. After this, `check` shows the three profiles as
`missing` and exits with code 1. That is the expected result.

3. Set the status bar back to the value you wrote down in step 9, for example
   `claude -p "/cr hud band" < /dev/null`.
4. To remove the plugin too: `claude plugin uninstall project-sentinel@control-room`.
   If this playbook added the marketplace, also run
   `claude plugin marketplace remove control-room`. The store file stays.
5. The line `.control-room/` of step 4 can stay in your global git ignore.

Your saved settings stay as profiles until you delete them in Control Room.
Every write of the tool left a copy named `<store file>.bak-<time>` beside the
store file. If you ran `add --replace`, your replaced profile is in the backup
whose name that run printed, not in a later one. To bring it back, close all
sessions, copy the current store file aside, and copy that backup over the store
file. This puts the whole file back to that moment: the settings in use, the
profiles saved later and the run records too.

## Safety

- The plugin is code that runs inside your Claude Code. With these profiles it
  writes handoff notes into your project (`.control-room/`), clears the context
  and sends the next prompt by itself, and it can wake a parked run. Read its
  [security notes](https://github.com/HermeticOrmus/project-sentinel/blob/main/SECURITY.md)
  before you install it.
- The marketplace installs what the Ormus fork publishes at that moment. This
  playbook is tested with version 1.8.2.
- Applying a profile replaces all your Control Room settings. Step 7 shows what
  changes. Compared with a fresh install, `Ormus` stops asking before a model
  switch and a cold resume, and turns the decision inbox off.
- `Ormus open` sets every permission category of Control Room to Default. Those
  categories then deny and ask nothing. Your Claude Code permission mode and
  rules still apply.
- Token use moves both ways. The release check and the lazy-exit guard add to
  it. The lower effort, the router and the plan gates take from it.
- The tool reads Control Room's store file and writes only that file, plus the
  backup beside it. That file also holds the plugin's run records. The tool does
  not print or change them.
- The tool never sends anything, never uses the network and never reads a
  secret.
