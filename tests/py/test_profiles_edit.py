"""profiles.spec_review in config.yaml: validated and edited by one code path, and `--set profiles.<key>`
changes one key and keeps the others."""
import yaml

from factory import profiles
from factory.core import project_config
from test_cmd_edit import made


def section(folder):
    return yaml.safe_load((folder / "config.yaml").read_text()).get("profiles")


def start(cli, sandbox, monkeypatch):
    folder = made(sandbox, monkeypatch)
    r = cli.python("edit", "project", "a", "--set", "profiles.default=work", "--set", "profiles.allowed=work,strong")
    assert r.rc == 0, r.err
    return folder


def test_happy_one_key_alone_keeps_the_others(cli, sandbox, monkeypatch):
    folder = start(cli, sandbox, monkeypatch)
    assert section(folder) == {"default": "work", "allowed": ["work", "strong"]}
    assert cli.python("edit", "project", "a", "--set", "profiles.spec_review=strong").rc == 0
    assert section(folder) == {"default": "work", "allowed": ["work", "strong"], "spec_review": "strong"}
    assert cli.python("edit", "project", "a", "--set", "profiles.default=strong").rc == 0
    assert section(folder) == {"default": "strong", "allowed": ["work", "strong"], "spec_review": "strong"}


def test_happy_an_empty_value_clears_the_reviewer_profile(cli, sandbox, monkeypatch):
    folder = start(cli, sandbox, monkeypatch)
    cli.python("edit", "project", "a", "--set", "profiles.spec_review=strong")
    assert cli.python("edit", "project", "a", "--set", "profiles.spec_review=").rc == 0
    assert section(folder) == {"default": "work", "allowed": ["work", "strong"]}


def test_error_a_name_that_is_not_allowed_or_not_text_is_refused(cli, sandbox, monkeypatch):
    folder = start(cli, sandbox, monkeypatch)
    before = (folder / "config.yaml").read_text()
    r = cli.python("edit", "project", "a", "--set", "profiles.spec_review=other")
    assert r.rc != 0 and "profiles.spec_review" in r.err and "not in profiles.allowed" in r.err
    r = cli.python("edit", "project", "a", "--set", "profiles.spec_review=[a, b]")
    assert r.rc != 0 and "not a profile name" in r.err
    assert (folder / "config.yaml").read_text() == before


def test_happy_the_settings_page_clears_with_an_empty_text_and_switches_off_with_an_empty_section(sandbox, tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("profiles:\n  default: work\n  allowed: [work, strong]\n  spec_review: strong\nrepos: []\n")
    say = lambda s: None
    project_config.edit(path, {"profiles": {"default": "work", "allowed": ["work", "strong"], "spec_review": ""}}, say)
    assert yaml.safe_load(path.read_text())["profiles"] == {"default": "work", "allowed": ["work", "strong"]}
    project_config.edit(path, {"profiles": {"spec_review": "strong"}}, say)
    project_config.edit(path, {"profiles": {}}, say)
    assert "profiles" not in yaml.safe_load(path.read_text())


def test_error_the_settings_page_gets_the_same_refusal(sandbox, tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("profiles:\n  default: work\n  allowed: [work]\nrepos: []\n")
    try:
        project_config.edit(path, {"profiles": {"spec_review": "ghost"}}, lambda s: None)
    except project_config.InvalidAnswers as e:
        assert "'ghost' is not in profiles.allowed" in str(e)
    else:
        raise AssertionError("not refused")


def test_happy_an_old_config_without_the_key_is_unchanged(sandbox):
    out = project_config._profiles([], {"profiles": {"default": "work", "allowed": ["work"]}})
    assert out == {"default": "work", "allowed": ["work"]}


def test_happy_the_hint_in_resolve_is_a_command_edit_accepts(cli, sandbox, monkeypatch):
    import re
    try:
        profiles.resolve({"profiles": {}}, None)
    except profiles.ProfileError as e:
        hint = str(e)
    else:           # a machine with a legacy agent.env: ask for a named profile instead
        hint = ""
    if not hint:
        return
    args = re.findall(r"--set (\S+)", hint)
    assert args, hint
    folder = made(sandbox, monkeypatch)
    cmd = ["edit", "project", "a"]
    for a in args:
        cmd += ["--set", a.replace("<name>", "work")]
    assert cli.python(*cmd).rc == 0
    assert section(folder) == {"default": "work", "allowed": ["work"]}
