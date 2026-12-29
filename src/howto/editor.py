"""Opening a file in the user's editor, for every command that edits one.

Each `edit` verb opens what it owns through `open_in_editor`, so every command
lands on the same program. That program is `$VISUAL`, then `$EDITOR`, then
`vi`. `$VISUAL` names the full-screen editor and `$EDITOR` the line editor for
dumb terminals, so the full-screen one wins where both are set. `vi` is the one
editor POSIX requires a machine to have. A blank variable is skipped, because
there is no program named by it to run.

The value is a command line rather than a program name, so `code --wait` works.
It is split on whitespace and never run through a shell, because a shell would
run whatever else the variable held. An editor whose path holds a space is
reached through a wrapper on `$PATH`.
"""

import os
from pathlib import Path

from howto import processes

EDITOR_VARIABLES = ('VISUAL', 'EDITOR')
DEFAULT_EDITOR = 'vi'


def editor_command() -> list[str]:
    """The editor's program and its arguments, from the first variable that names one."""
    for variable in EDITOR_VARIABLES:
        if words := os.environ.get(variable, '').split():
            return words
    return [DEFAULT_EDITOR]


def open_in_editor(path: Path) -> None:
    processes.run([*editor_command(), str(path)])
