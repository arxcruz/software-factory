"""How commands and objects are registered."""
import pytest

from factory import registry


def test_has_and_names():
    assert registry.has("check") and not registry.has("nope")
    assert "check" in registry.names()
    assert registry.names() == sorted(registry.names())


def test_aliases_count_as_the_verb():
    @registry.command("alias-test", "x", aliases=("at",), hidden=True)
    def run(args):
        return 0
    try:
        assert registry.has("at") and registry.has("alias-test")
        assert "at" not in registry.names()
        from factory.cli import main
        assert main(["at"]) == 0
    finally:
        registry._commands.pop("alias-test")


def test_a_verb_with_objects_dispatches_on_the_object():
    registry.verb("obj-test", "x")
    seen = []

    @registry.add_object("obj-test", "one", "first")
    def one(args):
        seen.append("one")

    try:
        from factory.cli import main
        assert main(["obj-test", "one"]) == 0 and seen == ["one"]
        with pytest.raises(SystemExit) as e:
            main(["obj-test", "two"])
        assert e.value.code == 2
    finally:
        registry._commands.pop("obj-test")


def test_load_is_idempotent():
    before = registry.names()
    registry.load()
    assert registry.names() == before
