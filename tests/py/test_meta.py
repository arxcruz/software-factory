"""Rules every command must meet. These fail the suite, not just warn."""
import re
from pathlib import Path

import pytest

TESTS = Path(__file__).parent


def commands():
    try:
        from factory import registry
    except ImportError:
        return []
    return registry.names()


@pytest.mark.parametrize("verb", commands())
def test_every_command_has_a_test_module(verb):
    module = TESTS / f"test_cmd_{verb.replace('-', '_')}.py"
    assert module.is_file(), f"command '{verb}' has no {module.name}"


@pytest.mark.parametrize("verb", commands())
def test_every_command_is_covered_by_the_basic_cases(verb):
    text = (TESTS / f"test_cmd_{verb.replace('-', '_')}.py").read_text()
    for case in ("usage", "happy", "error"):
        assert re.search(rf"def test_\w*{case}", text), f"test_cmd_{verb}.py has no *{case}* test"
