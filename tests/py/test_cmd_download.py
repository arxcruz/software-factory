"""factory download: fetch a CI build's logs for a root-cause analysis."""
import os

import pytest

from conftest import CONFIG


def downloader(tmp_path, body, name="dl"):
    path = tmp_path / name
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(0o755)
    return path


def configure(sandbox, path, api="https://zuul.example/api", tenant="t1"):
    text = CONFIG.replace('ci: {type: zuul, bot: zuul-bot, api: "https://zuul.example/api", tenant: t1}',
                          f'ci: {{type: zuul, api: "{api}", tenant: "{tenant}", log_downloader: "{path}"}}')
    sandbox.write_config(text)


def test_usage_needs_build_and_folder(cli):
    assert cli.python("download").rc == 2
    assert cli.python("download", "abc").rc == 2


def test_happy_runs_the_downloader_with_the_configured_api_and_tenant(cli, sandbox, tmp_path):
    dl = downloader(tmp_path, 'echo "$@" > "$DL_ARGS"; echo fetched\n')
    configure(sandbox, dl)
    target = tmp_path / "out"
    r = cli.python("download", "abc123", str(target), env={"DL_ARGS": str(tmp_path / "args")})
    assert r.rc == 0 and r.out.strip() == "fetched" and target.is_dir()
    assert (tmp_path / "args").read_text().strip() == (
        f"--api https://zuul.example/api --tenant t1 --build-id abc123 --download-dir {target}")


def test_happy_the_environment_overrides_the_configured_api_and_tenant(cli, sandbox, tmp_path):
    dl = downloader(tmp_path, 'echo "$@" > "$DL_ARGS"\n')
    configure(sandbox, dl)
    cli.python("download", "abc", str(tmp_path / "o"), env={"DL_ARGS": str(tmp_path / "args"),
                                                              "RCA_API": "https://other/api", "RCA_TENANT": "t9"})
    assert "--api https://other/api --tenant t9" in (tmp_path / "args").read_text()


def test_happy_a_relative_downloader_is_found_in_the_factory_dir(cli, sandbox, tmp_path):
    engine = tmp_path / "engine"
    (engine / "local").mkdir(parents=True)
    dl = engine / "local" / "dl"
    dl.write_text("#!/usr/bin/env bash\necho relative ok\n")
    dl.chmod(0o755)
    configure(sandbox, "local/dl")
    assert cli.python("download", "abc", str(tmp_path / "o")).out.strip() == "relative ok"


def test_happy_a_python_downloader_runs_through_uv_after_a_kerberos_check(cli, sandbox, tmp_path):
    dl = tmp_path / "fetch.py"
    dl.write_text("# a downloader\n")
    configure(sandbox, dl)
    sandbox.tools.fake("klist")
    sandbox.tools.fake("uv")
    r = cli.python("download", "abc", str(tmp_path / "o"))
    assert r.rc == 0
    assert sandbox.tools.calls("klist") == [["-s"]]
    call = sandbox.tools.calls("uv")[0]
    assert call[:6] == ["run", "--with", "requests", "--with", "requests_kerberos", str(dl)]
    assert "--build-id" in call and "abc" in call


def test_error_no_kerberos_ticket_for_a_python_downloader(cli, sandbox, tmp_path):
    dl = tmp_path / "fetch.py"
    dl.write_text("# a downloader\n")
    configure(sandbox, dl)
    sandbox.tools.fake("klist")
    sandbox.tools.reply("klist", "-s", rc=1)
    sandbox.tools.fake("uv")
    r = cli.python("download", "abc", str(tmp_path / "o"))
    assert r.rc == 1 and "no valid kerberos ticket — run kinit first" in r.err and not sandbox.tools.calls("uv")


def test_error_a_downloader_that_fails_shows_its_output_and_its_exit_code(cli, sandbox, tmp_path):
    dl = downloader(tmp_path, 'echo "HTTP 403 from the log api" >&2; exit 4\n')
    configure(sandbox, dl)
    r = cli.python("download", "abc", str(tmp_path / "o"))
    assert r.rc == 4
    assert "HTTP 403 from the log api" in r.err and "downloader failed (exit 4) for build abc" in r.err


def test_error_a_build_without_a_manifest_says_so(cli, sandbox, tmp_path):
    dl = downloader(tmp_path, 'echo "IndexError: list index out of range" >&2; exit 1\n')
    configure(sandbox, dl)
    r = cli.python("download", "abc", str(tmp_path / "o"))
    assert r.rc == 1 and "no zuul_manifest for build abc" in r.err and "NODE_FAILURE" in r.err


@pytest.mark.parametrize("text,message", [
    ('ci: {type: zuul, log_downloader: "/x"}', "set ci.api and ci.tenant in config.yaml"),
    ('ci: {type: zuul, api: "https://a", tenant: t}', "set ci.log_downloader in config.yaml"),
    ('ci: {type: zuul, api: "https://a", tenant: t, log_downloader: "/nonexistent/dl"}',
     "downloader not found: /nonexistent/dl"),
])
def test_error_missing_configuration(cli, sandbox, tmp_path, text, message):
    sandbox.write_config(CONFIG.replace('ci: {type: zuul, bot: zuul-bot, api: "https://zuul.example/api", tenant: t1}', text))
    r = cli.python("download", "abc", str(tmp_path / "o"), env={"RCA_API": "", "RCA_TENANT": ""})
    assert r.rc == 1 and message in r.err


def test_parity_with_the_script(cli, sandbox, tmp_path):
    dl = downloader(tmp_path, 'echo "$@"\n')
    configure(sandbox, dl)
    a = cli.legacy("download", "abc", str(tmp_path / "o1"))
    b = cli.python("download", "abc", str(tmp_path / "o2"))
    assert a.rc == b.rc == 0 and a.out.replace("o1", "o2") == b.out
