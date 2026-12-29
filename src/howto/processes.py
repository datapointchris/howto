"""Every program howto starts, started here.

howto hands work to other programs: fzf picks, bat and tldr render, git reads
and pulls the library, zsh reports its keymaps, and the editor edits. Each of
them goes through `run`, or through `detach` when nothing waits on it, so a
missing program, a timeout or a new way to start one is handled in one place.

A program that is not installed, or that runs past its timeout, answers the way
a shell would: an exit status a caller can test, and an empty stdout. Callers
decide what that means for their own question, rather than each catching its
own exceptions.
"""

import subprocess
from collections.abc import Sequence
from pathlib import Path

# The statuses a shell gives a command it cannot find, and coreutils `timeout`
# gives one it had to stop.
NOT_INSTALLED = 127
TIMED_OUT = 124


def run(
    argv: Sequence[str],
    *,
    input: str | None = None,
    capture: bool = False,
    cwd: Path | None = None,
    timeout: float | None = None,
    away_from_terminal: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Run a program to completion and return how it ended.

    `capture` keeps stdout and stderr for the caller. Without it both go to the
    terminal, which is what an editor, a pager or a picker needs.

    `away_from_terminal` starts the program in a session of its own with no
    stdin. A program that would claim the controlling terminal then has none to
    claim.
    """
    try:
        return subprocess.run(
            list(argv),
            input=input,
            text=True,
            capture_output=capture,
            cwd=cwd,
            timeout=timeout,
            check=False,
            stdin=subprocess.DEVNULL if away_from_terminal else None,
            start_new_session=away_from_terminal,
        )
    except FileNotFoundError:
        return subprocess.CompletedProcess(list(argv), NOT_INSTALLED, '', f'{argv[0]} is not installed')
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(list(argv), TIMED_OUT, '', f'{argv[0]} ran past {timeout}s and was stopped')


def detach(argv: Sequence[str], *, cwd: Path | None = None, pass_fds: Sequence[int] = ()) -> bool:
    """Start a program that outlives this process and is never waited on. False if it could not start.

    It runs in its own session with its output discarded, so nothing it does can
    reach the terminal of a command that has already returned. A descriptor in
    `pass_fds` stays open in it, which is how it holds a lock for as long as it
    runs.
    """
    try:
        subprocess.Popen(
            list(argv),
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            pass_fds=tuple(pass_fds),
        )
    except OSError:
        return False
    return True
