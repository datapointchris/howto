"""The file shape cards and Labs share: front matter in, title from the first H1."""

import subprocess

from howto import markdown
from howto import processes


def test_a_card_reaches_the_terminal_with_no_control_sequence_left_in_it(tmp_path, monkeypatch):
    """A card is text howto did not write, so nothing in it may set the clipboard, retitle the window or move the cursor."""
    card = tmp_path / 'card.md'
    card.write_text('# T\na\x1b]52;c;cHduZWQ=\x07b\x1b]0;title\x1b\\c\x1b[2J\x1b[31md\x9b1Ae\x1b(Bf\x07\x00\x85\tg\nh\n')
    sent = []

    def bat(argv, **kwargs):
        sent.append(kwargs['input'])
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(processes, 'run', bat)

    markdown.render_body(card)

    assert sent == ['# T\nabcdef\tg\nh\n']


def test_front_matter_splits_from_the_body():
    meta, body = markdown.split_frontmatter('---\ntags: [a, b]\n---\n\n# Heading\nbody\n')
    assert meta == {'tags': ['a', 'b']}
    assert body.startswith('# Heading')
    assert markdown.split_frontmatter('# Heading\nbody\n') == ({}, '# Heading\nbody\n')


def test_a_scalar_front_matter_block_reads_as_none():
    assert markdown.split_frontmatter('---\nfoo\n---\n# H\n')[0] == {}


def test_the_title_is_the_first_h1():
    assert markdown.first_heading('# The Title\n\ntext\n## Sub\n') == 'The Title'
    assert markdown.first_heading('no heading here\n') == ''


def test_slugify():
    assert markdown.slugify('Find Files Fast!') == 'find-files-fast'
    assert markdown.slugify('  rg/search  ') == 'rgsearch'
