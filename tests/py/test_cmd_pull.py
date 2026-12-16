"""factory pull pack: update the remote pack to its pinned ref."""


def test_usage_knows_its_flags(cli):
    assert cli.python("pull").rc == 2
    assert cli.python("pull", "pack", "--bogus").rc == 2


def test_happy_the_flag_to_accept_is_known(cli):
    r = cli.python("pull", "pack", "--yes")
    assert "unrecognized" not in r.err  # it reaches the pack, which has no remote here


def test_error_a_pack_that_is_not_remote_cannot_be_pulled(cli):
    r = cli.python("pull", "pack")
    assert r.rc == 1 and "sync is for a remote pack" in r.err
