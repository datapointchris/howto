"""The library checkout — cards, Labs and the tool registry — and keeping it current.

The library is authored far more often than howto is released, so it does not
ship inside howto. It is a git checkout under `$XDG_DATA_HOME/terminal-library/`,
which means writing a card and having a card are the same act on every machine
— the tldr model, where pages live upstream and the client fetches them.

Not `howto update`: that verb is reserved for a tool updating *itself*. The
library and the binary are two different things to bring up to date, and giving
them one word would make "did you update?" an ambiguous question.

howto clones it on first use, so a new machine needs no setup step that can be
forgotten — which is the whole reason the remote is named here rather than left
to the checkout. `sync` afterwards asks git where it came from, so a fork or a
moved remote keeps working without this constant being right forever.

The clone happens once; the pull happens on every run, detached and never waited
on. A tool that *waited* on the network every command would be one you stopped
running, but nothing here waits: the command returns at its own speed and the
cards are current by the next one, which is what makes `sync` a verb nobody has
to remember.

The outcome of the last background pull is cache, not state. It is one line,
rebuilt by the next pull, and losing it costs one warning that the next run
would have printed anyway.
"""

import fcntl
import os
import subprocess
from pathlib import Path
from typing import Annotated

import typer
from rich.text import Text

from howto import cards
from howto import labs
from howto import processes
from howto.editor import open_in_editor
from howto.paths import cache_dir
from howto.paths import library_dir
from howto.paths import library_source
from howto.render import console
from howto.render import error_console
from howto.shell import CARD_OR_LAB_ID

LIBRARY_DIR = library_dir()

SYNC_LOG = cache_dir() / 'library-sync.log'
SYNC_LOCK = cache_dir() / 'library-sync.lock'

# A clone or pull that moves fewer than this many bytes a second for this many
# seconds gives up. Without a bound, a pull stalled on a dead route would hold
# the lock, and nothing would sync again until it ended. A first-run clone
# stalled the same way would hold the command that started it.
TRANSFER_LOW_SPEED_BYTES = 1000
TRANSFER_LOW_SPEED_SECONDS = 60


def low_speed_bound() -> list[str]:
    """git's `-c` options that end a transfer stalled below the low-speed bound.

    git aborts the transfer itself, so a clone stopped this way removes the
    directory it created. A process timeout would kill git instead, and leave
    a partial `.git` that reads as a finished checkout.
    """
    return ['-c', f'http.lowSpeedLimit={TRANSFER_LOW_SPEED_BYTES}', '-c', f'http.lowSpeedTime={TRANSFER_LOW_SPEED_SECONDS}']


# Asking what a command does is not asking howto to do anything. A help screen
# reads no cards, so a pull started for one is work nobody asked for.
HELP_FLAGS = frozenset({'--help', '-h'})

# Where the library comes from on a machine that has none yet. Overridable so a
# fork, a mirror, or a test can point somewhere else without patching code.
LIBRARY_REMOTE = os.environ.get('HOWTO_LIBRARY_REMOTE') or 'https://github.com/datapointchris/terminal-library.git'


def git(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return processes.run(['git', *args], cwd=cwd, capture=True)


def is_checkout(path: Path) -> bool:
    return (path / '.git').exists()


def remote_url(path: Path) -> str:
    result = git('remote', 'get-url', 'origin', cwd=path)
    return result.stdout.strip() if result.returncode == 0 else ''


def ensure_cloned() -> bool:
    """Clone the library on a machine that has none. True if it is there now.

    Called on every invocation, so the common path is one `exists()` and no
    process spawn. A failure is a warning rather than an error: the shell
    collections — functions, aliases, keys — need no library, and refusing to
    search them because a clone failed would be the tail wagging the dog.
    """
    if is_checkout(LIBRARY_DIR):
        return True
    if LIBRARY_DIR.exists() and any(LIBRARY_DIR.iterdir()):
        # Something is already there that git did not put there. Adopting it
        # would mean deciding whose files win, which is not howto's call.
        return False
    error_console.print(Text(f'Fetching the library into {LIBRARY_DIR}…'), soft_wrap=True)
    LIBRARY_DIR.parent.mkdir(parents=True, exist_ok=True)
    result = git(*low_speed_bound(), 'clone', '--quiet', LIBRARY_REMOTE, str(LIBRARY_DIR))
    if result.returncode != 0:
        error_console.print(Text(f'  could not clone {LIBRARY_REMOTE}:'), soft_wrap=True)
        error_console.print(Text(f'  {(result.stderr or result.stdout).strip().splitlines()[0]}'), soft_wrap=True)
        return False
    return True


def pull_argv() -> list[str]:
    """The one pull of the library, for the background pull and `sync` alike.

    `--ff-only` is what makes this safe to point at a checkout cards are
    authored in. It refuses rather than merging, and git declines to overwrite a
    modified file, so an unfinished card is never the price of a sync.

    The sync log keeps git's stderr on failure and is emptied on success, so
    "non-empty" means "the last pull failed". It is the only channel a detached
    pull has, and `sync` writes it the same way, so a pull by hand clears a
    failure the person just fixed.
    """
    return [
        'sh',
        '-c',
        'log="$1"; shift; "$@" 2>"$log" && : >"$log"',
        'sh',
        str(SYNC_LOG),
        'git',
        *low_speed_bound(),
        'pull',
        '--ff-only',
    ]


def worth_a_pull(argv: list[str], machine_driven: frozenset[str]) -> bool:
    """Whether this invocation is one where fetching the library earns its cost.

    Two ways it does not. Another program is driving one of the
    `machine_driven` commands, where "once per run" is not once per command: an
    fzf preview pane redraws on every keystroke. Or the line asks for help,
    which reads no cards at all.
    """
    return machine_driven.isdisjoint(argv) and HELP_FLAGS.isdisjoint(argv)


def claim_sync(wait: bool = False) -> int | None:
    """The descriptor of the held pull lock, or None if it could not be taken.

    Without it, two pulls started together would collide, and the loser dies on
    git's own index.lock with a message that reads like a real failure of the
    remote.

    An exclusive flock on an open descriptor. The background pull takes it
    without waiting and skips its pull when another holds it. `sync` waits,
    because a person asked for this pull. The kernel frees the lock when the last
    process holding the descriptor exits, however it exits, so a pull killed
    mid-flight leaves nothing to clear. The file is never removed: a process that
    removed it would let the next one lock a new file while a pull still held the
    old one.
    """
    SYNC_LOCK.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(SYNC_LOCK, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError:
        return None
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        if not wait:
            os.close(descriptor)
            return None
        if error_console.is_terminal:
            error_console.print('Waiting for the background pull of the library to finish…')
        fcntl.flock(descriptor, fcntl.LOCK_EX)
    return descriptor


def last_sync_failure() -> str:
    """The first line of git's error from the last pull, or '' when it succeeded."""
    try:
        last = SYNC_LOG.read_text().strip()
    except OSError:
        return ''
    return last.splitlines()[0] if last else ''


def report_last_sync_failure() -> str:
    """Say that the last background pull failed, since nothing else can. The failure reported, or ''.

    A detached pull has nowhere to print. Cards that quietly stopped updating
    read as cards that stopped changing, and the reader concludes there is
    nothing new.
    """
    if last := last_sync_failure():
        error_console.print(Text(f'The library last failed to sync: {last}'), soft_wrap=True)
        error_console.print(Text('  retry with howto library sync', style='cyan'), soft_wrap=True)
    return last


def autosync() -> bool:
    """Pull the library on every run, in the background. True if a pull started.

    Detached and never waited on: the cards are current by the time you read one
    without anything having waited for the network, and a pull against a dead
    route costs the command nothing. The root callback calls it only where
    `worth_a_pull` says a pull earns its cost.
    """
    if not is_checkout(LIBRARY_DIR):
        return False
    report_last_sync_failure()
    lock = claim_sync()
    if lock is None:
        return False
    # The child inherits the locked descriptor, so the lock is held for exactly
    # as long as the pull runs, after this process has exited.
    try:
        return processes.detach(pull_argv(), cwd=LIBRARY_DIR, pass_fds=(lock,))
    finally:
        os.close(lock)


def explain_missing() -> int:
    """Say there is no checkout, and print the clone to run by hand.

    The command names `LIBRARY_REMOTE`, the remote the clone on first run uses,
    so running it by hand repeats that clone and nothing else.
    `$HOWTO_LIBRARY_REMOTE` points both at a fork or a mirror.
    """
    # soft_wrap: a path rich has wrapped mid-way is a path you cannot copy, and
    # the whole point of this message is the command underneath it.
    error_console.print(Text(f'No library checkout at {LIBRARY_DIR}.'), soft_wrap=True)
    error_console.print('howto clones it on first run; if that failed, do it by hand:')
    error_console.print(Text(f'  git clone {LIBRARY_REMOTE} {LIBRARY_DIR}', style='cyan'), soft_wrap=True)
    return 1


def cmd_sync() -> int:
    """Fast-forward the library checkout, under the same lock as the background pull."""
    if not is_checkout(LIBRARY_DIR):
        return explain_missing()
    lock = claim_sync(wait=True)
    if lock is None:
        error_console.print(Text(f'Cannot open the pull lock at {SYNC_LOCK}.'), soft_wrap=True)
        return 1
    try:
        result = processes.run(pull_argv(), cwd=LIBRARY_DIR, capture=True)
    finally:
        os.close(lock)
    if result.returncode != 0:
        error_console.print(Text(f'git pull failed in {LIBRARY_DIR}:'), soft_wrap=True)
        error_console.print(Text(f'  {last_sync_failure() or result.stderr.strip() or f"exited {result.returncode}"}'), soft_wrap=True)
        return 1
    console.print(Text.from_markup('[green]✓[/] ') + Text(result.stdout.strip() or 'Already up to date.'))
    return 0


def cmd_status() -> int:
    """Where the library is, where it came from, and whether it is dirty.

    Authoring happens in this checkout, so "have I committed the card I wrote"
    is a question with a real answer that is otherwise a `cd` away.
    """
    if not is_checkout(LIBRARY_DIR):
        return explain_missing()
    console.print(Text(f'path    {LIBRARY_DIR}  (from {library_source()})'), soft_wrap=True)
    console.print(Text(f'remote  {remote_url(LIBRARY_DIR) or "(none)"}'), soft_wrap=True)
    dirty = git('status', '--porcelain', cwd=LIBRARY_DIR).stdout.strip()
    if not dirty:
        console.print(Text.from_markup('[green]✓[/] nothing uncommitted'))
        return 0
    console.print(Text(f'{len(dirty.splitlines())} uncommitted change(s)', style='yellow'))
    for line in dirty.splitlines():
        console.print(Text(f'  {line}'), no_wrap=True, overflow='ellipsis')
    return 0


def cmd_path() -> int:
    """The checkout path, for scripting. One line, nothing else."""
    print(LIBRARY_DIR)
    return 0


def cmd_edit(what: str) -> int:
    """Open a card, or else a Lab, by its id, as the collection that owns each one resolves it."""
    item_id = what.removesuffix('.md')
    for collection in (cards.load_cards(), labs.load_labs()):
        if item_id in collection:
            open_in_editor(collection[item_id]['path'])
            return 0
    error_console.print(Text(f'No card or Lab named {what!r} under {LIBRARY_DIR}.'))
    hint = Text('See every id with ')
    hint.append('howto cards list', style='cyan')
    hint.append(' and ')
    hint.append('howto labs list', style='cyan')
    error_console.print(hint)
    return 1


LIBRARY_HELP = """The library checkout: cards, Labs and the tool registry.

Examples:

```text
howto library status           where it is, and anything uncommitted
howto library sync             pull the latest cards, Labs and registry now
howto library edit git-rebase  open a card or Lab in your editor by its id
cd "$(howto library path)"     go to the checkout to commit what you wrote
```
"""

app = typer.Typer(name='library', no_args_is_help=True, help=LIBRARY_HELP)


@app.command('sync')
def sync_command() -> None:
    """Fetch the latest cards, Labs and registry.

    Examples:

    ```text
    howto library sync             pick up a card written on another machine
    ```
    """
    raise typer.Exit(cmd_sync())


@app.command('status')
def status_command() -> None:
    """Where the library lives and whether anything is uncommitted.

    Examples:

    ```text
    howto library status           check for cards written but not yet committed
    ```
    """
    raise typer.Exit(cmd_status())


@app.command('path')
def path_command() -> None:
    """Print the library checkout path.

    Examples:

    ```text
    cd "$(howto library path)"     go to the checkout to commit or push
    ```
    """
    raise typer.Exit(cmd_path())


@app.command('edit')
def edit_command(
    what: Annotated[str, typer.Argument(help='A card or Lab id.', metavar=CARD_OR_LAB_ID)],
) -> None:
    """Open a card or Lab in your editor, wherever it lives: $VISUAL, then $EDITOR, then vi.

    Examples:

    ```text
    howto library edit git-rebase  edit a card without knowing its directory
    howto library edit git-stash   the same for a Lab
    ```
    """
    raise typer.Exit(cmd_edit(what))
