"""Markdown files with front matter: the primitives Labs and cards both need.

Labs and cards are one file shape — YAML frontmatter, a `# ` title, a body
rendered through bat — and differ only in which directory they are read from,
which is not a difference worth two implementations.

Nothing here knows about either collection. A caller supplies the path.
"""

from pathlib import Path

import yaml

from howto import processes
from howto.render import strip_control_sequences

# libyaml's loader where PyYAML was built with it, as its wheels are. It parses
# several times faster than the pure-Python one, and every card's frontmatter
# goes through it.
SafeLoader: type[yaml.CSafeLoader | yaml.SafeLoader]
try:
    from yaml import CSafeLoader as SafeLoader
except ImportError:
    from yaml import SafeLoader


def split_frontmatter(text: str) -> tuple[dict, str]:
    """(frontmatter dict, body) for a card's text.

    The frontmatter carries only `tags`; a card's title is its first `# `
    heading rather than a frontmatter field, which
    keeps markdownlint happy (no duplicate H1) and means the rendered card reads
    the same as the file.
    """
    parts = text.split('---', 2) if text.startswith('---') else []
    if len(parts) < 3:
        return {}, text
    front, body = parts[1], parts[2].lstrip('\n')
    meta = yaml.load(front, Loader=SafeLoader) if front else None
    # A block that parses to a scalar — `---\nfoo\n---` — would otherwise be
    # handed back for a caller to call .get() on.
    return (meta if isinstance(meta, dict) else {}), body


def strip_frontmatter(text: str) -> str:
    """The card body with its leading YAML frontmatter block removed."""
    return split_frontmatter(text)[1]


def first_heading(body: str) -> str:
    """The first level-1 markdown heading (`# ...`) in a body, or ''."""
    for line in body.splitlines():
        if line.startswith('# '):
            return line[2:].strip()
    return ''


def slugify(name: str) -> str:
    """A card's filename stem: lowercase, spaces to hyphens, nothing else kept."""
    slug = name.strip().lower().replace(' ', '-')
    return ''.join(character for character in slug if character.isalnum() or character == '-')


def render_body(path: Path, *, for_preview: bool = False) -> None:
    """Render a card's markdown body (frontmatter stripped) through bat.

    Color is forced because the output is often piped — into a pager, into an
    fzf preview pane — and bat would otherwise strip it on seeing no terminal.
    A preview additionally suppresses paging, which would hang the pane.
    """
    # Stripped before bat sees it, so the only escape sequences on the terminal
    # are the ones bat writes to color the markdown.
    body = strip_control_sequences(strip_frontmatter(path.read_text()).lstrip('\n'))
    args = ['bat', '--style=plain', '--language=markdown', '--color=always']
    if for_preview:
        args.append('--paging=never')
    if processes.run(args, input=body).returncode == processes.NOT_INSTALLED:
        # bat absent: fall back to raw text so the card is still readable. Plain
        # print, because a card is markdown full of brackets and backticks that
        # a rich Console would read as markup and rewrap.
        print(body)
