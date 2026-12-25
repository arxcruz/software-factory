"""What the reviewer asks for reaches the builder, or the job says why it does not."""
import json
from types import SimpleNamespace

import pytest

from factory import builder, fixer


def findings(*fixes, repos=("app",)):
    return builder.findings_of({"approved": False, "fixes": list(fixes)}, list(repos))


@pytest.mark.parametrize("entry", [{"repo": "app"}, {"repository": "app"}, {"repo": "owner/app"}, {}])
def test_happy_a_finding_finds_its_repository(entry):
    assert findings({**entry, "instructions": "fix the test"}) == ({"app": "fix the test"}, [])


def test_happy_two_findings_for_one_repository_are_both_kept():
    got, lost = findings({"repo": "app", "instructions": "one"}, {"repo": "app", "instructions": "two"})
    assert got == {"app": "one\n\ntwo"} and lost == []


def test_edge_a_finding_nobody_can_place_is_never_guessed():
    got, lost = findings({"repo": "other", "instructions": "a"})
    assert got == {} and lost == [("other", "a")]
    got, lost = findings({"instructions": "b"}, {"repo": "lib", "instructions": "c"}, repos=("app", "lib"))
    assert got == {"lib": "c"} and lost == [("no repository named", "b")]


@pytest.mark.parametrize("fixes", [None, "text", [None, "x", {"repo": "app"}, {"repo": "app", "instructions": " "}]])
def test_error_a_malformed_list_is_no_finding(fixes):
    assert builder.findings_of({"approved": False, "fixes": fixes}, ["app"]) == ({}, [])


@pytest.fixture
def run(tmp_path, monkeypatch):
    """build() with a scripted reviewer; the worktree and the builder's edits are recorded, not made."""
    job = tmp_path / "T-1"
    job.mkdir()
    (job / "spec.md").write_text("# spec\n")
    edits, said = [], []
    memory = {"built": {"app": "sha"}}
    monkeypatch.setattr(builder, "scoped", lambda cfg, job: ["app"])
    monkeypatch.setattr(builder, "prepare_worktree", lambda *a: (None, "main", True))
    monkeypatch.setattr(builder, "diffs", lambda cfg, job: "diff")
    monkeypatch.setattr(builder.pack, "prompt", lambda name, cfg=None: "review")
    monkeypatch.setattr(builder.config, "config_path", lambda: tmp_path / "config.yaml")
    monkeypatch.setattr(builder.incidents, "record_for_job", lambda *a, **k: None)
    monkeypatch.setattr(builder, "edit_and_commit",
                        lambda cfg, job, repo, text, ctx, memory, save, amend, label=None: edits.append((repo, text, amend)))

    def go(*verdicts):
        answers = iter(verdicts)
        ctx = SimpleNamespace(phase=lambda *a: None, progress=said.append,
                              reviewer=lambda prompt: f"report\n\n```factory\n{json.dumps(next(answers))}\n```")
        return builder.build({}, job, ctx, memory, lambda: None)

    return SimpleNamespace(go=go, edits=edits, said=said, job=job)


def test_happy_a_finding_under_repository_goes_to_the_builder(run):
    # the reviewer of issue-109 wrote "repository": the finding was dropped and the job stopped
    refused = {"approved": False, "fixes": [{"repository": "app", "instructions": "prove it"}]}
    assert run.go(refused, {"approved": True, "fixes": []}) == {"app": "sha"}
    assert run.edits == [("app", "Address these review findings:\n\nprove it", True)]


def test_error_a_finding_for_no_repository_of_the_job_says_so(run):
    with pytest.raises(fixer.FixError, match=r"name no repository of this job \(other\)"):
        run.go({"approved": False, "fixes": [{"repo": "other", "instructions": "prove it"}]})
    assert run.edits == [] and "prove it" in (run.job / "reviews" / "review-1.md").read_text()


def test_error_a_refusal_without_instructions_says_so(run):
    with pytest.raises(fixer.FixError, match="gave no instructions"):
        run.go({"approved": False, "fixes": []})


def test_edge_the_rounds_still_end(run):
    refused = {"approved": False, "fixes": [{"repo": "app", "instructions": "again"}]}
    with pytest.raises(fixer.FixError, match="after 3 rounds"):
        run.go(refused, refused, refused)
    assert len(run.edits) == builder.REVIEW_ROUNDS


def test_happy_the_prompt_shows_the_format_the_factory_reads():
    text = (builder.ENGINE / "agents" / "review" / "prompt.md").read_text()
    example = json.loads(builder.BLOCK.findall(text)[-1])
    assert example["approved"] is False
    assert builder.findings_of(example, ["<name>"])[0] == {"<name>": "<exactly what to change and why>"}
