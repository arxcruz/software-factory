"""factory get: one value from config.yaml."""
import subprocess

from conftest import CONFIG, ROOT


def test_usage_needs_a_key(cli):
    assert cli.python("get").rc == 2


def test_happy_a_value(cli):
    assert cli.python("get", "tracker.project").out == "PROJ\n"
    assert cli.python("get", "ci.type").out == "zuul\n"


def test_happy_a_missing_key_prints_the_default_or_nothing(cli):
    assert cli.python("get", "no.such.key", "fallback").out == "fallback\n"
    assert cli.python("get", "no.such.key").out == "\n"


def test_happy_lists_print_one_item_per_line(cli, sandbox):
    sandbox.write_config(CONFIG.replace("repos:", "profiles: {allowed: [a, b]}\nrepos:"))
    assert cli.python("get", "profiles.allowed").out == "a\nb\n"


def test_happy_booleans_print_like_the_shell_expects(cli, sandbox):
    sandbox.write_config(CONFIG + "scheduler: {enabled: true, other: false}\n")
    assert cli.python("get", "scheduler.enabled").out == "true\n"
    assert cli.python("get", "scheduler.other").out == "false\n"


def test_happy_prefixes_have_defaults(cli, sandbox):
    sandbox.write_config("tracker: {type: jira}\n")
    assert cli.python("get", "prefixes.branch").out == "factory/\n"


def test_parity_with_the_script(cli, sandbox):
    old = subprocess.run([str(ROOT / "bin" / "cfg.sh"), "get", "ci.type"], env=sandbox.env,
                         capture_output=True, text=True)
    assert old.stdout == cli.python("get", "ci.type").out


def test_error_a_config_that_is_not_yaml_is_reported_not_a_traceback(cli, sandbox):
    sandbox.write_config("a: [unclosed\n")
    r = cli.python("get", "a")
    assert r.rc == 1 and "config.yaml is not valid YAML" in r.err and "Traceback" not in r.err
