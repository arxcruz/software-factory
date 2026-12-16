"""docs/cli.md lists every command, so it cannot fall behind."""
from pathlib import Path

from factory import registry

DOC = (Path(__file__).resolve().parents[2] / "docs" / "cli.md").read_text()


def test_every_visible_command_is_documented():
    missing = []
    for c in registry.all_commands():
        if c.hidden:
            continue
        if c.objects:
            missing += [f"factory {c.name} {o}" for o in c.objects if f"`factory {c.name} {o}`" not in DOC]
        elif f"`factory {c.name}" not in DOC:
            missing.append(f"factory {c.name}")
    assert not missing, f"add to docs/cli.md: {missing}"


def test_the_documented_commands_exist():
    import re
    known = {c.name for c in registry.all_commands()}
    for verb in re.findall(r"^\| `factory (\w+)", DOC, flags=re.M):
        assert verb in known, f"docs/cli.md mentions a command that is gone: {verb}"
