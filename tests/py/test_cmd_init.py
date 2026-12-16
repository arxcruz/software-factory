"""factory init pack: a private local pack."""


def test_usage_needs_an_object_and_a_folder(cli):
    assert cli.python("init").rc == 2
    assert cli.python("init", "pack").rc == 2


def test_error_an_unknown_object(cli):
    assert cli.python("init", "widget").rc == 2


def test_happy_a_local_pack_is_a_git_folder_with_no_remote(cli, tmp_path):
    folder = tmp_path / "pack"
    r = cli.python("init", "pack", str(folder))
    assert r.rc == 0 and "no remote is configured" in r.out
    assert (folder / ".git").is_dir()
