"""factory curate: propose lessons from new incidents (always the project job)."""
from factory.cli import main
from factory.errors import FactoryError


def test_usage_rejects_a_ticket(cli):
    r = cli.python("curate", "PROJ-1")
    assert r.rc == 2 and "unrecognized arguments" in r.err


def test_happy_runs_on_the_project_job(executed):
    assert main(["curate"]) == 0
    assert executed == [("curate", ".project", {})]


def test_happy_passes_the_profile(executed):
    main(["curate", "--profile", "p"])
    assert executed == [("curate", ".project", {"profile": "p"})]


def test_error_a_failing_runner_is_reported(monkeypatch, capsys):
    from factory import runner

    def boom(*a, **k):
        raise FactoryError("runner: no agent profile")
    monkeypatch.setattr(runner, "execute", boom)
    assert main(["curate"]) == 1
    assert "runner: no agent profile" in capsys.readouterr().err
