"""Search the federated index, then hand you off to whoever owns the answer.

`howto find` is one motion: fuzzy-match a line, press Enter, get how to use that
thing, assembled from every collection that has it. `howto show` is that same
composite when you already know the name, and it is a command rather than a
picker callback because knowing the name is the common case.

`howto choose` is the same picker ending somewhere else: it prints the row's
invocation and nothing else, so the thing you pointed at can be run rather than
only read. Landing it on the prompt is the shell's half — see `howto.shell` —
and has to be, because the line editor belongs to the parent process this one
cannot reach into.

fzf is shelled out to rather than reimplemented. It is already the picker
everywhere else on a terminal, and a Python reimplementation would be a worse
one that also had to be maintained.

Nothing here renders a subject itself, or names a collection. Each lens in
`index.LENSES` declares how its row is drawn, and hands off to whatever owns it —
`howto.tools` for anything out of the registry or the shell files, `howto.cards`
for a card — because a second renderer is a second thing to keep in step with
the first.
"""

from typing import Annotated

import typer
from rich.text import Text

from howto import index
from howto import processes
from howto.render import console
from howto.render import error_console
from howto.render import literal_markup
from howto.render import print_json_rows
from howto.render import strip_control_sequences

FZF_FAILED = 2

# The fields of one picker line, in order. `index_lines` writes them,
# `fzf_position` numbers them for fzf's options, and `parse_row` reads a pick
# back by name, so this tuple alone sets the order.
ROW_FIELDS = ('display', 'source', 'name', 'invocation', 'command', 'description')


def fzf_position(field: str) -> int:
    """Where fzf finds one field of a picker line. fzf counts fields from 1."""
    return ROW_FIELDS.index(field) + 1


FZF_COMMON = [
    '--delimiter=\t',
    f'--with-nth={fzf_position("display")}',
    '--tiebreak=begin,length',
    '--no-hscroll',
    '--preview-window=right:62%',
]

# What fzf runs per highlighted row, given the row's collection, name, command
# and description. The last two are what a zsh row's card is drawn from.
PREVIEW = 'howto __preview ' + ' '.join(f'{{{fzf_position(field)}}}' for field in ('source', 'name', 'command', 'description'))

# The header is the only thing on screen naming which picker you are in, so it
# is named here rather than quoted at the call site — two commands share one
# picker, and a copy-paste header is the drift that makes them indistinguishable.
FIND_HEADER = 'Enter shows how to use it'
CHOOSE_HEADER = 'Enter puts it on your command line'

WITHOUT_A_PICKER = 'Without a picker, [cyan]howto show <name>[/] shows one thing and [cyan]howto list --json[/] lists all of them.'


def run_fzf(lines: list[str], options: list[str], without_a_picker: str) -> str | None:
    """Pick one line with fzf: the row, '' when the pick was canceled, None when fzf is missing or failed.

    Every picker in howto runs through here with its own fzf options, and
    `without_a_picker` says what to type instead when fzf cannot run.

    Canceling and having no picker are different answers and every caller has
    to tell them apart. `choose` is read back through `$(...)`, where exit status
    is the caller's only signal — a missing binary reported as success is an
    empty command line with no explanation of why.

    fzf exits 1 for no match and 130 for Esc, both a pick of nothing. It exits 2
    when it cannot run at all, as with no terminal to draw on, and prints why to
    the stderr captured here.
    """
    result = processes.run(['fzf', *options], input='\n'.join(lines), capture=True)
    if result.returncode == processes.NOT_INSTALLED:
        error_console.print('fzf is not installed on this machine.')
        error_console.print(without_a_picker)
        return None
    if result.returncode == FZF_FAILED:
        said = result.stderr.strip().splitlines()
        error_console.print(f'fzf could not run: {said[0] if said else f"exited {result.returncode}"}')
        error_console.print(without_a_picker)
        return None
    return result.stdout.strip()


def index_picker(query: str, header: str) -> list[str]:
    """The fzf options for a pick over the index, which `find` and `choose` share."""
    return [*FZF_COMMON, f'--query={query}', '--prompt=howto ❯ ', f'--preview={PREVIEW}', f'--header={header}']


def index_lines(entries: list[index.Entry]) -> list[str]:
    """Each entry's `ROW_FIELDS`, tab-separated. Only the display is shown and searched.

    The invocation rides along rather than being looked up again after the pick.
    `--with-nth` means fzf neither displays nor matches it, and re-resolving a
    name through a second `build_index()` is a second answer that can disagree
    with the row the human actually pointed at.

    The command and description ride along for the preview of a zsh row, which
    draws its card from them rather than asking zsh for its keymaps again on
    every highlighted row.
    """
    return ['\t'.join(row_field(entry, field) for field in ROW_FIELDS) for entry in entries]


def row_field(entry: index.Entry, field: str) -> str:
    """One field of an entry's picker line, the display cleared of terminal control sequences.

    A tab inside a value becomes a space, because a tab ends the field and would
    move every later field one place along.
    """
    value = strip_control_sequences(entry.display()) if field == 'display' else str(getattr(entry, field))
    return value.replace('\t', ' ')


def parse_row(line: str) -> dict[str, str]:
    """A picked line's fields, keyed by their names in `ROW_FIELDS`."""
    return dict(zip(ROW_FIELDS, line.split('\t'), strict=True))


def explain_empty_index() -> int:
    error_console.print('Nothing indexed. Fetch the library with [cyan]howto library sync[/].')
    return 1


def cmd_find(term: str, sources: list[str] | None) -> int:
    entries = index.build_index(sources)
    if not entries:
        return explain_empty_index()
    selected = run_fzf(index_lines(entries), index_picker(term, FIND_HEADER), WITHOUT_A_PICKER)
    if selected is None:
        return 1
    if not selected:
        return 0
    # The rows the picker was built from are every collection's when no
    # `--source` narrowed them, and then the composite reads them rather than
    # building them again. A narrowed pick still opens every collection's view.
    return cmd_show(parse_row(selected)['name'], None if sources else entries)


def cmd_choose(term: str, sources: list[str] | None) -> int:
    """The same pick, ending on the command line instead of in a card.

    `find` answers "tell me about this" and `choose` answers "give me this to
    run" — two terminal acts over one picker, so neither has to be a mode of the
    other. Plain `print` rather than the console: this string is the answer a
    caller reads back through `$(...)`, and a style code or a wrap in it would
    land on the prompt verbatim.
    """
    entries = index.build_index(sources)
    if not entries:
        return explain_empty_index()
    selected = run_fzf(index_lines(entries), index_picker(term, CHOOSE_HEADER), WITHOUT_A_PICKER)
    if selected is None:
        return 1
    if not selected:
        return 0
    print(parse_row(selected)['invocation'])
    return 0


def lens_sources(subject: str, sources: list[str] | None = None) -> dict[str, index.Entry]:
    """Every indexed row whose name is this subject, keyed by collection.

    `howto show` wants all of them that could hold the name, which is the
    composite. A preview already knows which collection its row came from, and
    narrowing to it reads that collection's files and nothing else.
    """
    return {entry.source: entry for entry in index.build_index(sources) if entry.name == subject}


def cmd_show(subject: str, entries: list[index.Entry] | None = None) -> int:
    """How to use one tool or command, from every collection in the library that has it.

    Assembled in the order of `index.LENSES`, so the same subject reads the same
    way every time, and each section names the collection it came from — a
    composite that hides its sources is one you cannot go and correct.

    `entries` is every collection's rows when the caller has already built
    them, as `find` has. Otherwise each collection that could hold the name is
    built here. The zsh one could only for a name shaped like its rows, which
    matters because building it starts an interactive zsh.
    """
    if entries is None:
        found = lens_sources(subject, [source for source, lens in index.LENSES.items() if lens.could_hold(subject)])
    else:
        found = {entry.source: entry for entry in entries if entry.name == subject}
    if not found:
        error_console.print(Text(f'Nothing known about {subject!r} in any collection.'))
        error_console.print(f'Collections searched: {", ".join(index.LENSES)}')
        hint = Text('Search for it with ')
        hint.append(f'howto find {subject}', style='cyan')
        hint.append(', or list every name with ')
        hint.append('howto list', style='cyan')
        error_console.print(hint)
        return 1

    console.rule(f'[cyan]{literal_markup(subject)}', align='left')
    console.print(Text(f'Found in: {", ".join(sorted(found))}', style='blue'))

    for source, lens in index.LENSES.items():
        if source in found:
            lens.show(found[source])
    return 0


TermArgument = Annotated[list[str] | None, typer.Argument(help='What to search for.')]

LensOption = Annotated[
    list[str] | None,
    typer.Option('--source', help=f'Limit to one collection (repeatable): {", ".join(index.LENSES)}'),
]


def lenses(source: list[str] | None) -> list[str] | None:
    """The `--source` list, or a usage error naming what it could have been."""
    unknown = [name for name in source or [] if name not in index.LENSES]
    if unknown:
        raise typer.BadParameter(f'unknown source(s) {", ".join(unknown)}; choose from {", ".join(index.LENSES)}')
    return source


def find_command(term: TermArgument = None, source: LensOption = None) -> None:
    """Search everything and open all that is known about the one you pick.

    Examples:

    ```text
    howto find stash               search everything, and open what you pick
    howto find --source card git   only the cards that mention git
    howto find                     browse every row, starting from nothing
    ```
    """
    raise typer.Exit(cmd_find(' '.join(term or []), lenses(source)))


def choose_command(term: TermArgument = None, source: LensOption = None) -> None:
    """Pick one thing and print what you would type to run it — read, never opened.

    `$(howto choose)` in any shell. `howto shell widgets zsh` emits the zsh half
    that lands the pick on the line editor instead of on stdout.

    Examples:

    ```text
    howto choose                   pick a command and print it, ready to run
    howto choose --source alias    only your aliases
    $(howto choose docker)         run the docker command you pick
    ```
    """
    raise typer.Exit(cmd_choose(' '.join(term or []), lenses(source)))


def show_command(subject: Annotated[str, typer.Argument(help='The name of a tool, card, function, alias or key.')]) -> None:
    """How to use one tool or command, from every collection that has it.

    Examples:

    ```text
    howto show bat                 every collection's entry for bat, on one page
    howto show git-rebase          a card, found by its id
    ```
    """
    raise typer.Exit(cmd_show(subject))


def preview_command(
    source: Annotated[str, typer.Argument()],
    name: Annotated[str, typer.Argument()],
    command: Annotated[str, typer.Argument()] = '',
    description: Annotated[str, typer.Argument()] = '',
) -> None:
    """Render one row for the fzf preview pane.

    Runs once per keystroke, so it builds at most the one collection fzf named
    rather than the whole index. A lens that previews from the line builds none:
    its row is drawn from the name, command and description the picker's line
    carries. That matters most for the zsh lens, because building it starts an
    interactive zsh. A source fzf could not have produced, or a row its
    collection does not hold, renders nothing: the preview pane is not where a
    usage error is worth printing.
    """
    lens = index.LENSES.get(source)
    if lens is None:
        raise typer.Exit(0)
    entry: index.Entry | None = index.Entry(source=source, name=name, invocation=name, command=command, description=description)
    if not lens.previews_from_line:
        entry = lens_sources(name, [source]).get(source)
    raise typer.Exit(lens.preview(entry) if entry else 0)


def list_command(
    as_json: Annotated[bool, typer.Option('--json', help='Output as JSON to stdout.')] = False,
) -> None:
    """Every indexed row, as the picker sees it.

    A terminal gets one line per row, cut to its width so the list scans. A
    pipe gets every row whole, because fzf matches the whole line, and the tags
    at its end are the first thing a cut drops.

    Examples:

    ```text
    howto list                     everything the picker searches, one row each
    howto list | rg docker         the rows that mention docker, tags included
    howto list --json              source, name, invocation, description per row
    ```
    """
    entries = index.build_index()
    if as_json:
        print_json_rows(
            'rows', [{'source': e.source, 'name': e.name, 'invocation': e.invocation, 'description': e.description} for e in entries]
        )
        raise typer.Exit(0)
    if not console.is_terminal:
        for entry in entries:
            print(entry.display())
        raise typer.Exit(0)
    for entry in entries:
        console.print(Text(strip_control_sequences(entry.display())), no_wrap=True, overflow='ellipsis')
    raise typer.Exit(0)
