"""A project's pack folder: set from the settings page and `factory edit project --set pack=`."""
import re
from pathlib import Path

import pytest
import yaml

from factory import config, lessons, pack
from factory.core import hub, paths, project_config as pc

from test_cmd_edit import made
from test_hub import box, call, server  # noqa: F401  (the hub fixtures)
from test_project_edit import HAND_WRITTEN, make

SRC = Path(__file__).resolve().parents[2]
REMOTE = {"url": "git@example.com:o/p.git", "ref": "v1", "commit": "ask"}


@pytest.fixture
def cfg(tmp_path):
    folder = tmp_path / "proj"
    folder.mkdir()
    f = folder / "config.yaml"
    f.write_text(HAND_WRITTEN)
    return f


def parsed(cfg):
    return yaml.safe_load(cfg.read_text())


def edit(cfg, create=False, **changes):
    return pc.edit(cfg, changes, lambda s: None, create_pack=create)


def snapshot(folder):
    return sorted((str(p.relative_to(folder)), p.read_bytes() if p.is_file() else None) for p in folder.rglob("*"))


# ---- pack.create / check_local ----

def test_happy_create_makes_what_init_made_and_check_local_knows_it(tmp_path):
    target = pack.create(tmp_path / "p")
    assert (target / "pack.yaml").read_text().endswith(f"format: {pack.FORMAT}\n")
    assert (target / "agents" / ".gitkeep").exists() and (target / "lessons" / "_shared" / ".gitkeep").exists()
    assert pack.check_local(target) == "pack"
    assert pack.check_local(tmp_path / "missing") == "empty"
    (tmp_path / "e").mkdir()
    assert pack.check_local(tmp_path / "e") == "empty"


def test_error_create_and_check_local_refuse_without_writing(tmp_path):
    other = tmp_path / "o"
    other.mkdir()
    (other / "x.txt").write_text("mine")
    with pytest.raises(pack.PackError):
        pack.create(other)
    with pytest.raises(pack.PackError, match="no pack.yaml"):
        pack.check_local(other)
    assert sorted(p.name for p in other.iterdir()) == ["x.txt"]
    (tmp_path / "f").write_text("")
    with pytest.raises(pack.PackError, match="file"):
        pack.check_local(tmp_path / "f")
    new = tmp_path / "new"
    new.mkdir()
    (new / "pack.yaml").write_text(f"format: {pack.FORMAT + 1}\n")
    with pytest.raises(pack.PackError, match="format"):
        pack.check_local(new)
    (new / "pack.yaml").write_text("name: x\n")
    with pytest.raises(pack.PackError, match="format"):
        pack.check_local(new)


# ---- project_config.edit ----

def test_happy_set_a_pack_stores_the_text_as_typed_and_the_pack_is_active(cfg, tmp_path, monkeypatch):
    target = pack.create(tmp_path / "packs" / "mine")
    before = parsed(cfg)
    assert edit(cfg, pack=str(target)) is True
    assert f"pack: {target}" in cfg.read_text() and parsed(cfg) == {**before, "pack": str(target)}
    monkeypatch.setenv("FACTORY_CONFIG", str(cfg))
    found = pack.active(config.load(cfg))
    assert found and found[0] == target
    assert pc.current(cfg)["pack"] == {"path": str(target), "editable": True}


def test_happy_clear_removes_the_key_and_keeps_the_rest_byte_identical(cfg, tmp_path):
    target = pack.create(tmp_path / "p")
    original = cfg.read_text()
    edit(cfg, pack=str(target))
    edit(cfg, pack="")
    assert cfg.read_text() == original
    assert pc.current(cfg)["pack"] == {"path": "", "editable": True}
    assert edit(cfg, pack=None) is False


def test_happy_missing_and_empty_folders_need_the_create_flag(cfg, tmp_path):
    missing, empty = tmp_path / "m" / "deep", tmp_path / "e"
    empty.mkdir()
    before = cfg.read_text()
    for folder in (missing, empty):
        with pytest.raises(pc.PackNeeded) as e:
            edit(cfg, pack=str(folder))
        assert e.value.path == str(folder.resolve()) and cfg.read_text() == before
    assert not missing.exists() and list(empty.iterdir()) == []
    for folder in (missing, empty):
        edit(cfg, create=True, pack=str(folder))
        assert pack.check_local(folder) == "pack" and (folder / "lessons" / "_shared").is_dir()
        assert parsed(cfg)["pack"] == str(folder)


def test_error_other_problems_are_reported_before_a_pack_is_made(cfg, tmp_path):
    with pytest.raises(pc.InvalidAnswers):
        edit(cfg, create=True, pack=str(tmp_path / "p"), policy={"push": "sometimes"})
    assert not (tmp_path / "p").exists()


def test_error_a_folder_with_other_files_or_a_file_is_refused_and_nothing_changes(cfg, tmp_path):
    other = tmp_path / "o"
    other.mkdir()
    (other / "x.txt").write_text("mine")
    afile = tmp_path / "a-file"
    afile.write_text("x")
    before, files = cfg.read_text(), snapshot(other)
    for target in (other, afile):
        for create in (False, True):
            with pytest.raises(pc.InvalidAnswers) as e:
                edit(cfg, create=create, pack=str(target))
            assert "pack:" in e.value.problems[0]
    assert cfg.read_text() == before and snapshot(other) == files


def test_error_a_pack_is_never_made_inside_the_engine_checkout(cfg):
    with pytest.raises(pc.InvalidAnswers, match="own checkout"):
        edit(cfg, create=True, pack=str(pack.ENGINE / "tmp-pack-never-made"))
    assert not (pack.ENGINE / "tmp-pack-never-made").exists()


def test_error_a_failed_create_takes_away_what_it_made_and_the_parents_it_made(cfg, tmp_path, monkeypatch):
    real = pack.create

    def half(target, notes=None):
        Path(target, "agents").mkdir(parents=True)          # the folders are made, then it fails
        raise OSError("disk full")
    monkeypatch.setattr(pack, "create", half)
    before = cfg.read_text()
    with pytest.raises(OSError):
        edit(cfg, create=True, pack=str(tmp_path / "m" / "deep"))
    assert cfg.read_text() == before
    assert not (tmp_path / "m" / "deep").exists() and not (tmp_path / "m").exists()
    # a parent that already existed stays, and so does anything else in it
    (tmp_path / "keep").mkdir()
    (tmp_path / "keep" / "mine.txt").write_text("1")
    with pytest.raises(OSError):
        edit(cfg, create=True, pack=str(tmp_path / "keep" / "a" / "b"))
    assert sorted(p.name for p in (tmp_path / "keep").iterdir()) == ["mine.txt"]
    monkeypatch.setattr(pack, "create", real)


def test_error_a_failed_write_takes_the_made_folder_away(cfg, tmp_path, monkeypatch):
    def fail(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(pc.shutil, "copy2", fail)
    fresh, empty = tmp_path / "fresh", tmp_path / "empty"
    empty.mkdir()
    for folder in (fresh, empty):
        with pytest.raises(OSError):
            edit(cfg, create=True, pack=str(folder))
    assert not fresh.exists() and empty.is_dir() and list(empty.iterdir()) == []


def test_error_a_folder_filled_between_check_and_create_is_left_alone(cfg, tmp_path, monkeypatch):
    real = pack.create
    folder = tmp_path / "race"
    folder.mkdir()

    def racing(target, notes=None):
        (Path(target) / "theirs.txt").write_text("theirs")     # somebody fills it first
        return real(target, notes)
    monkeypatch.setattr(pack, "create", racing)
    before = cfg.read_text()
    with pytest.raises((pc.InvalidAnswers, pack.PackError)):
        edit(cfg, create=True, pack=str(folder))
    assert (folder / "theirs.txt").read_text() == "theirs"
    assert sorted(p.name for p in folder.iterdir()) == ["theirs.txt"]
    assert cfg.read_text() == before


def test_error_a_failed_write_rolls_back_only_what_create_made(cfg, tmp_path, monkeypatch):
    real = pack.create

    def with_foreign(target, notes=None):
        made_at = real(target, notes)
        (made_at / "theirs.txt").write_text("theirs")
        return made_at
    monkeypatch.setattr(pack, "create", with_foreign)

    def fail(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(pc.shutil, "copy2", fail)
    folder = tmp_path / "fresh"
    with pytest.raises(OSError):
        edit(cfg, create=True, pack=str(folder))
    assert sorted(p.name for p in folder.iterdir()) == ["theirs.txt"]
    assert (folder / "theirs.txt").read_text() == "theirs"


def test_happy_relative_and_tilde_are_read_from_the_project_folder_and_kept_as_typed(cfg, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    pack.create(tmp_path / "packs" / "x")
    pack.create(home / "mypack")
    edit(cfg, pack="../packs/x")
    assert "pack: ../packs/x" in cfg.read_text()
    edit(cfg, pack="~/mypack")
    assert parsed(cfg)["pack"] == "~/mypack" and "pack: ~/mypack" in cfg.read_text()
    with pytest.raises(pc.PackNeeded) as e:
        edit(cfg, pack="~/later")
    assert e.value.path == str((home / "later").resolve())
    edit(cfg, create=True, pack="sub/new")                      # relative to config.yaml, not the cwd
    assert (cfg.parent / "sub" / "new" / "pack.yaml").is_file()


def test_happy_a_numeric_text_is_a_folder_not_a_number(cfg):
    edit(cfg, create=True, pack="123")
    assert parsed(cfg)["pack"] == "123" and (cfg.parent / "123" / "pack.yaml").is_file()


@pytest.mark.parametrize("remote", [REMOTE, {"path": "/somewhere", "commit": "never"}])
def test_happy_a_remote_pack_is_kept_by_any_other_save(cfg, monkeypatch, remote):
    text = cfg.read_text() + yaml.safe_dump({"pack": remote}, sort_keys=False)
    cfg.write_text(text)
    assert pc.current(cfg)["pack"] == {"raw": remote, "editable": False}
    edit(cfg, scheduler={"enabled": True, "interval_minutes": 5})
    after = cfg.read_text()
    assert parsed(cfg)["pack"] == remote
    assert yaml.safe_dump({"pack": remote}, sort_keys=False) in after
    assert after.count("pack:") == 1
    # the same through the hub's save
    monkeypatch.setattr(paths, "registered_projects", lambda: {"a": str(cfg.parent)})
    hub.save_settings("a", {"scheduler": {"enabled": False, "interval_minutes": 5}})
    assert parsed(cfg)["pack"] == remote and yaml.safe_dump({"pack": remote}, sort_keys=False) in cfg.read_text()


def test_happy_an_edit_without_pack_leaves_the_pack_text_alone(cfg):
    cfg.write_text(cfg.read_text() + "pack:   ~/odd   # my own note\n")
    edit(cfg, scheduler={"enabled": True, "interval_minutes": 9})
    assert "pack:   ~/odd   # my own note\n" in cfg.read_text()


def test_error_pack_must_be_text(cfg):
    with pytest.raises(pc.InvalidAnswers, match="pack"):
        edit(cfg, pack={"path": "/x"})


def test_happy_two_projects_may_share_a_pack(tmp_path):
    shared = pack.create(tmp_path / "shared")
    for n in ("one", "two"):
        d = tmp_path / n
        d.mkdir()
        (d / "config.yaml").write_text(HAND_WRITTEN)
        edit(d / "config.yaml", pack=str(shared))
        assert parsed(d / "config.yaml")["pack"] == str(shared)


# ---- the hub ----

def test_happy_the_hub_asks_then_creates_and_lessons_need_no_restart(server, box, monkeypatch, tmp_path):
    folder = make(box)
    where = tmp_path / "lessons-pack"
    status, data = call(server, "/api/projects/a/settings", {"pack": str(where)})
    assert status == 400 and data["ask"] == "create_pack" and data["path"] == str(where.resolve())
    assert not where.exists() and "pack" not in parsed(folder / "config.yaml")
    status, data = call(server, "/api/projects/a/settings", {"pack": str(where), "create_pack": True})
    assert status == 200 and data["settings"]["pack"] == {"path": str(where), "editable": True}
    assert pack.check_local(where) == "pack"
    # the next request reads the file again: approving a lesson now writes into the pack
    monkeypatch.setenv("FACTORY_CONFIG", str(folder / "config.yaml"))
    monkeypatch.setenv("JOBS_DIR", str(tmp_path / "jobs"))
    cfg = config.load(folder / "config.yaml")
    assert lessons.add([{"agent": lessons.agent_names(cfg)[0], "rule": "Always run the tests first.", "scope": "global"}], cfg) == 1
    lessons.approve("L1", cfg=config.load(folder / "config.yaml"))
    assert "Always run the tests first." in "".join(p.read_text() for p in (where / "lessons").rglob("*.md"))


def test_happy_the_board_sees_a_saved_pack_in_the_same_process(box, monkeypatch, tmp_path):
    from test_hub_page import board_module
    folder = make(box)
    monkeypatch.setenv("FACTORY_CONFIG", str(folder / "config.yaml"))
    monkeypatch.setenv("JOBS_DIR", str(tmp_path / "jobs"))
    (tmp_path / "jobs").mkdir(exist_ok=True)
    monkeypatch.setattr(paths, "registered_projects", lambda: {"a": Path(folder)})
    board = board_module()
    board.JOBS_DIR = tmp_path / "jobs"
    assert board.lessons_state()["pack"]["configured"] is False
    where = tmp_path / "board-pack"
    hub.save_settings("a", {"pack": str(where), "create_pack": True})
    state = board.lessons_state()["pack"]                    # no reload of the module
    assert state["configured"] and state["usable"] and state["writable"]
    assert Path(state["root"]).resolve() == where.resolve()


def test_error_the_hub_shows_the_reason_for_a_refused_folder(server, box, tmp_path):
    folder = make(box)
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "x").write_text("1")
    before = (folder / "config.yaml").read_text()
    status, data = call(server, "/api/projects/a/settings", {"pack": str(bad), "create_pack": True})
    assert status == 400 and "ask" not in data and "no pack.yaml" in " ".join(data["problems"])
    assert (folder / "config.yaml").read_text() == before and sorted(p.name for p in bad.iterdir()) == ["x"]


# ---- the CLI ----

def test_happy_cli_sets_and_clears_a_pack(cli, sandbox, monkeypatch, tmp_path):
    folder = made(sandbox, monkeypatch)
    home = Path(sandbox.env["HOME"])
    home.mkdir(exist_ok=True)
    target = pack.create(tmp_path / "p")
    r = cli.python("edit", "project", "a", "--set", f"pack={target}")
    assert r.rc == 0 and parsed(folder / "config.yaml")["pack"] == str(target)
    pack.create(home / "mine")
    r = cli.python("edit", "project", "a", "--set", "pack=~/mine")
    assert r.rc == 0 and parsed(folder / "config.yaml")["pack"] == "~/mine"
    r = cli.python("edit", "project", "a", "--set", "pack=")
    assert r.rc == 0 and "pack" not in parsed(folder / "config.yaml")


def test_error_cli_never_makes_a_pack_and_says_what_to_run(cli, sandbox, monkeypatch, tmp_path):
    folder = made(sandbox, monkeypatch)
    before = (folder / "config.yaml").read_text()
    (tmp_path / "empty").mkdir()
    for name in ("missing", "empty", "123"):
        r = cli.python("edit", "project", "a", "--set", f"pack={tmp_path / name}")
        assert r.rc == 1 and "factory init pack" in r.err
    r = cli.python("edit", "project", "a", "--set", "pack=relative-pack")
    assert r.rc == 1 and "factory init pack" in r.err and not (folder / "relative-pack").exists()
    assert not (tmp_path / "missing").exists() and list((tmp_path / "empty").iterdir()) == []
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "f").write_text("1")
    r = cli.python("edit", "project", "a", "--set", f"pack={tmp_path / 'other'}")
    assert r.rc != 0 and "no pack.yaml" in r.err
    assert (folder / "config.yaml").read_text() == before


def test_happy_cli_reads_a_relative_folder_from_the_project_not_the_cwd(cli, sandbox, monkeypatch, tmp_path):
    folder = made(sandbox, monkeypatch)
    assert Path.cwd() != folder and sandbox.root != folder          # the cli runs elsewhere
    pack.create(folder.parent / "packs" / "x")
    r = cli.python("edit", "project", "a", "--set", "pack=../packs/x")
    assert r.rc == 0 and "pack: ../packs/x" in (folder / "config.yaml").read_text()
    before = (folder / "config.yaml").read_text()
    r = cli.python("edit", "project", "a", "--set", "pack=../packs/nope")
    assert r.rc == 1 and str((folder.parent / "packs" / "nope").resolve()) in r.err
    assert "factory init pack" in r.err and not (folder.parent / "packs" / "nope").exists()
    assert (folder / "config.yaml").read_text() == before


def test_happy_cli_replaces_a_remote_pack_only_when_asked(cli, sandbox, monkeypatch, tmp_path):
    folder = made(sandbox, monkeypatch)
    f = folder / "config.yaml"
    f.write_text(f.read_text() + yaml.safe_dump({"pack": REMOTE}))
    assert cli.python("edit", "project", "a", "--set", "scheduler.enabled=yes").rc == 0
    assert parsed(f)["pack"] == REMOTE
    target = pack.create(tmp_path / "p")
    assert cli.python("edit", "project", "a", "--set", f"pack={target}").rc == 0
    assert parsed(f)["pack"] == str(target)


# ---- messages ----

def test_no_message_names_the_old_pack_script():
    bad = []
    for path in [*(SRC / "src").rglob("*.py"), *(SRC / "src").rglob("*.mjs"), *(SRC / "dashboard").rglob("*.mjs")]:
        text = re.sub(r'""".*?"""', "", path.read_text(), flags=re.S)   # docstrings may name the old wrapper
        for line in text.splitlines():
            if "pack.sh" in line and not line.lstrip().startswith("#") and "__doc__" not in line:
                bad.append(f"{path.name}: {line.strip()}")
    # the shim that maps `bin/pack.sh` calls to the commands legitimately names it
    assert [b for b in bad if not b.startswith("shims.py")] == []
