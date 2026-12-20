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


def test_every_link_in_the_docs_leads_somewhere():
    """A page that links to a file or an anchor that is gone is a bug in the page."""
    import re
    root = Path(__file__).resolve().parents[2]
    pages = [root / "README.md", root / "INSTALL.md", *sorted((root / "docs").glob("*.md"))]
    broken = []
    for page in pages:
        text = page.read_text()
        text = re.sub(r"```.*?```", "", text, flags=re.S)
        for target in re.findall(r"\]\(([^)\s]+)\)", text):
            if re.match(r"[a-z]+:", target):
                continue                                              # http(s), mailto
            path, _, anchor = target.partition("#")
            found = (page.parent / path).resolve() if path else page
            if not found.exists():
                broken.append(f"{page.name}: {target}")
            elif anchor and found.suffix == ".md":
                heads = {re.sub(r"[^\w\- ]", "", h.lower()).strip().replace(" ", "-") for h in re.findall(r"^#+ (.+)$", found.read_text(), flags=re.M)}
                if anchor not in heads:
                    broken.append(f"{page.name}: {target} (no such heading)")
    assert not broken, broken


def test_the_policy_table_matches_the_defaults():
    """docs/approvals.md lists every policy key with the default a new project gets."""
    import re
    from factory.core.project_config import POLICY
    text = (Path(__file__).resolve().parents[2] / "docs" / "approvals.md").read_text()
    rows = dict(re.findall(r"^\| `(\w+)` \|.*\| `(auto|ask|never|\d+)` \|$", text, flags=re.M))
    assert rows == {k: str(v) for k, v in POLICY.items()}


def test_the_config_reference_example_is_a_valid_config_and_every_key_is_explained():
    import re
    import yaml
    from factory.core import project_config
    text = (Path(__file__).resolve().parents[2] / "docs" / "config.md").read_text()
    block = re.search(r"```yaml\n(.*?)```", text, flags=re.S).group(1)
    project_config.build_config(yaml.safe_load(block))          # raises, listing every problem, if it is not valid
    for section in ("project", "prefixes", "tracker", "ci", "profiles", "runner", "scheduler", "policy", "repos"):
        assert f"## `{section}`" in text, section
    for key in project_config.POLICY:
        assert f"`{key}`" in (Path(__file__).resolve().parents[2] / "docs" / "approvals.md").read_text()


def test_every_built_in_agent_is_in_the_agents_page():
    root = Path(__file__).resolve().parents[2]
    text = (root / "docs" / "agents.md").read_text()
    missing = [d.name for d in sorted((root / "agents").iterdir()) if (d / "agent.yaml").is_file() and f"`{d.name}`" not in text]
    assert not missing, f"add to docs/agents.md: {missing}"


def test_every_page_of_the_docs_is_in_the_index():
    root = Path(__file__).resolve().parents[2] / "docs"
    index = (root / "README.md").read_text()
    missing = [p.name for p in sorted(root.glob("*.md")) if p.name != "README.md" and not p.name.startswith("cli-") and p.name not in index]
    assert not missing, f"add to docs/README.md: {missing}"
