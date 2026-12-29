# howto — development context

## What this is

A stateless reader. It searches, indexes and shows reference material: the library's cards, Labs
and tool registry, and the functions, aliases and keys the user's shell defines. It never records
anything about the person running it. A feature that needs to remember what someone did, when they
did it, or what they prefer belongs in another tool that reads `howto ... --json`.

## What will look like a bug and is not

**The zsh lens starts an interactive zsh.** fzf and atuin bind their widgets when they load, so
the keys most worth finding appear in no file a parser could read. `index.zsh_bindkeys` asks the
live shell and a stock `zsh -f`, and indexes the difference. It runs in a new session so the
interactive zsh cannot take the terminal from an fzf preview. It is cached per process. Only the
picker's index, `howto list` and a `howto show` of a name shaped `<keymap> <key>` build it. A zsh row's preview
draws its card from the command and description the picker's line carries.

**howto reports facts about this machine and never diagnoses it.** `tools show` says whether the
row's command is on PATH. No command lists rows as stale or meant for another machine, and nothing
asks a machine manifest what this box should hold. Diagnosing a box against the rules for that box
belongs to whatever configures it.

**The registry's card renderers take plain arguments, not index rows.** Each lens in
`index.LENSES` passes its row's fields to them, so `find.cmd_show` can compose a registry card, a
card and a shell function on one page without `tools` importing `index`. `LENSES` is the one
roster of collections: what builds each one, how its row is drawn, and the order `howto show`
draws them in.

**`library.autosync` starts a pull on every run outside `howto library` and `howto shell`, and never
waits.** It is detached and fast-forward only. The pull holds an exclusive `flock` on the cache's
`library-sync.lock` for as long as it runs, and a run that finds it held starts no pull. The lock
file is never removed. A pull or first-run clone stalled below a minimum transfer rate gives up. A
failed pull leaves git's stderr in the cache's `library-sync.log`, which the next run that pulls
reports. Help screens, a group run bare and the fzf preview never start one.
`howto library sync` runs the same `library.pull_argv` in the foreground. It waits for the lock
rather than skipping, and it writes the same log.

## Content, config and cache are three different things

- **Content** — `cards/`, `labs/` and `tools/registry.yml`, in the library checkout under
  `$XDG_DATA_HOME/terminal-library/`. Authored often, so it never needs a release of this repo to
  change. `paths.library_dir()` is the only place that resolves the root, and every module reaches
  into a subdirectory of it.
- **Config** — `$XDG_CONFIG_HOME/howto/config.toml`, optional and only ever read.
- **Cache** — `$XDG_CACHE_HOME/howto/`, anything one recompute rebuilds.

The only file under `$XDG_STATE_HOME/howto/` is the self-update library's check timestamp, which
every tool built on it writes.

## One renderer per collection

`find` and `show` assemble a subject from every collection that has it and render none of it
themselves. `howto.tools` renders registry entries and the shell collections, and `howto.cards`
renders a card. A second renderer for the same shape is a second thing to keep in step.

## Every program howto starts goes through `howto.processes`

howto runs fzf, bat, tldr, git, zsh and the editor from `editor.editor_command`. `processes.run` starts each one and waits.
`processes.detach` starts the background pull and never waits. A program that is not installed
answers with exit 127 and one that runs past its timeout with 124, so no caller catches its own
exceptions. Both pickers, `find`/`choose` and `labs choose`, go through `find.run_fzf`, which
handles a missing fzf and fzf's exit 2 for both. There are no sanctioned exceptions: a new
`subprocess` call outside `processes.py` is a bypass.

## Generated config — never hand-edit

`.pre-commit-config.yaml`, `.github/workflows/validate.yml`, `.editorconfig`, `.markdownlint.yaml`
and the `pyproject.toml` keys named in its `managed` list are generated. Each generated file says so
on its first line. A hand edit outside a `# > custom:` marker is overwritten on the next regeneration.
`release.yml` is hand-written.
