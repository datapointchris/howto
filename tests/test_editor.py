"""The command line every `edit` verb runs."""

from pathlib import Path

import pytest

from howto import editor


@pytest.mark.parametrize(
    ('visual', 'editor_value', 'argv'),
    [
        ('code --wait', 'nano', ['code', '--wait']),
        ('   ', 'emacsclient -t', ['emacsclient', '-t']),
        (None, None, ['vi']),
    ],
)
def test_the_editor_is_visual_then_editor_then_vi_split_on_whitespace(monkeypatch, visual, editor_value, argv):
    for variable, value in (('VISUAL', visual), ('EDITOR', editor_value)):
        if value is None:
            monkeypatch.delenv(variable, raising=False)
        else:
            monkeypatch.setenv(variable, value)
    ran: list[list[str]] = []
    monkeypatch.setattr(editor.processes, 'run', ran.append)

    editor.open_in_editor(Path('/tmp/card.md'))

    assert ran == [[*argv, '/tmp/card.md']]
