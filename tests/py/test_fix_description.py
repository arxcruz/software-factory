"""The merge request's description after a fix (issue 106): the builder's answer, the commit message, the pending
description, and the update after the push, for GitHub and GitLab with the forge calls mocked. Real git."""
import json
import subprocess
from types import SimpleNamespace

import pytest

from factory import actions, fixer, forge, runner
from factory.core import pending_description as pending

D0 = "Adds a.\n\nNo tests were changed."
D1 = "Adds a and tests for it."
FILE0 = f"{D0}\n\nRelated-Issue: T-1\nDepends-On: https://h/o/r/pull/1\nDepends-On: https://h/o/r/pull/2\n\n{fixer.FOOTER}\n"
CFG = {"repos": [{"name": "app", "default_branch": "main"}], "prefixes": {"branch": "factory/"}}


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


def answer(text):
    return "changed it\n```factory\n" + json.dumps(text) + "\n```"


class Repo:
    def __init__(self, tmp, mp):
        for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                     "GIT_COMMITTER_EMAIL": "t@t"}.items():
            mp.setenv(k, v)
        origin, main = tmp / "origin.git", tmp / "main"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(main)], check=True)
        (main / "README").write_text("x\n")
        git(main, "add", ".")
        git(main, "commit", "-qm", "base")
        git(main, "remote", "add", "origin", str(origin))
        git(main, "push", "-q", "origin", "main")
        self.job = tmp / "jobs" / "T-1"
        (self.job / "worktrees").mkdir(parents=True)
        self.wt = self.job / "worktrees" / "app"
        git(main, "worktree", "add", "-q", "-b", "factory/T-1", str(self.wt))
        (self.wt / "a.txt").write_text("a\n")
        git(self.wt, "add", ".")
        git(self.wt, "commit", "-qm", f"Add a\n\n{D0}\n\nRelated-Issue: T-1\nAssisted-by: software-factory")
        git(self.wt, "push", "-q", "origin", "factory/T-1")
        (self.job / "mr-app-description.md").write_text(FILE0)
        (self.job / "state.json").write_text(json.dumps({"repos": [{"name": "app", "mr": {"number": 12}}]}))
        mp.setattr(fixer, "gate", lambda *a: (True, "GATE: PASS"))
        mp.setattr(fixer, "refresh_base", lambda *a: None)
        mp.setattr(fixer.config, "config_path", lambda: tmp / "config.json")
        self.n, self.prompts = 0, []

    def fix(self, said, instructions="change", **kw):
        """A fix whose builder edits a file and answers `said`. Returns (sha, report, outcome)."""
        def builder(prompt, wt):
            self.prompts.append(prompt)
            self.n += 1
            (wt / f"f{self.n}.txt").write_text(f"{self.n}\n")
            return said.pop(0) if isinstance(said, list) else said
        outcome = {}
        sha, report = fixer.apply(CFG, self.job, "app", instructions, builder, outcome=outcome, **kw)
        return sha, report, outcome

    def message(self):
        return git(self.wt, "log", "-1", "--format=%B")

    def push(self, sha):
        fixer.push(CFG, self.job, "app", sha)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    return Repo(tmp_path, monkeypatch)


class Forge:
    """The forge, mocked at the call to gh / glab. `body` is what it holds."""
    def __init__(self, mp, host, body):
        self.host, self.body, self.calls, self.fail = host, body, [], None
        mp.setattr(forge, "_upstream", lambda job, repo: (host, "o/r"))
        mp.setattr(forge, "_run", self.run)

    def run(self, cmd):
        self.calls.append(cmd)
        if self.fail == "read" and "-X" not in cmd:
            raise forge.ForgeError("gh api failed: boom")
        if "-X" in cmd:
            if self.fail == "write":
                raise forge.ForgeError(f"{cmd[0]} api failed: nope")
            self.body = cmd[-1].split("=", 1)[1]
            return {}
        return {"body": self.body} if cmd[0] == "gh" else {"description": self.body}

    def writes(self):
        return [c for c in self.calls if "-X" in c]


@pytest.fixture(params=["github.com", "gitlab.example.org"])
def fg(request, monkeypatch, repo):
    return Forge(monkeypatch, request.param, FILE0)


def push_action(repo, sha, text):
    return {"kind": "push", "value": "app", "sha": sha, "mr_description": text}


def update(repo, sha, text, notes=None):
    store = repo.job / "actions.json"
    store.write_text(json.dumps({"k": push_action(repo, sha, text)}))
    actions._update_description(repo.job, "k", push_action(repo, sha, text))
    return json.loads(store.read_text())["k"]


@pytest.fixture(autouse=True)
def notes(monkeypatch):
    """The activity lines, captured (not silenced): what the board would show."""
    said = []
    monkeypatch.setattr(actions, "_note", lambda ticket, text: said.append(text))
    monkeypatch.setattr(actions, "_decisions", lambda: {})
    return said


# ---- the builder's answer and the commit ----------------------------------------------------------

def test_still_true_keeps_the_message_and_leaves_nothing_pending(repo):
    before = repo.message()
    sha, report, outcome = repo.fix(answer({"description_ok": True}))
    assert repo.message() == before and "description" not in outcome
    assert pending.read(repo.job, "app") is None and "Description: before" not in report


@pytest.mark.parametrize("said", ["done", "```factory\nnot json\n```", answer({"description": "  "})])
def test_no_answer_or_an_unreadable_one_counts_as_still_true(repo, said):
    before = repo.message()
    repo.fix(said)
    assert repo.message() == before and pending.read(repo.job, "app") is None


def test_changed_description_is_in_the_commit_the_pending_file_and_the_report(repo):
    pushed = git(repo.wt, "rev-parse", "HEAD")
    sha, report, outcome = repo.fix(answer({"description": D1}))
    text = outcome["description"]
    assert text.startswith(D1) and text.endswith(f"{fixer.FOOTER}\n")
    assert pending.read(repo.job, "app") == (pushed, text)
    assert "Description: before" in report and "No tests were changed" in report and D1 in report
    # the old subject, the new body, then Related-Issue, both Depends-On in order, Assisted-by, each once
    assert repo.message() == (f"Add a\n\n{D1}\n\nRelated-Issue: T-1\nDepends-On: https://h/o/r/pull/1\n"
                              "Depends-On: https://h/o/r/pull/2\nAssisted-by: software-factory")
    assert text.index("Related-Issue") < text.index("Depends-On: https://h/o/r/pull/1") \
        < text.index("Depends-On: https://h/o/r/pull/2") < text.index(fixer.FOOTER)


def test_a_depends_on_line_the_commit_already_has_is_not_repeated(repo):
    git(repo.wt, "commit", "--amend", "-qm", "Add a\n\nbody\n\nDepends-On: https://h/o/r/pull/2\n"
                                              "Related-Issue: T-1\nAssisted-by: software-factory")
    git(repo.wt, "push", "-q", "--force", "origin", "factory/T-1")
    repo.fix(answer({"description": D1}))
    assert repo.message().count("Depends-On: https://h/o/r/pull/2") == 1
    assert repo.message().count("Depends-On:") == 2 and repo.message().count("Related-Issue:") == 1


def test_an_explicit_message_wins_for_the_commit_but_the_description_still_goes_on_the_push(repo):
    sha, report, outcome = repo.fix(answer({"description": D1}), message="my own subject")
    assert repo.message() == "my own subject\n\nRelated-Issue: T-1"
    assert D1 in outcome["description"] and pending.read(repo.job, "app")[1] == outcome["description"]


def test_the_last_review_rounds_answer_counts_not_the_first(repo):
    results = [SimpleNamespace(approved=False, complete=True, wanted={"app": "more"}, report="r", reason=""),
               SimpleNamespace(approved=True, complete=True, wanted={}, report="ok", reason="")]
    sha, report, outcome = repo.fix([answer({"description": "FIRST"}), answer({"description": "SECOND"})],
                                    review=lambda n: results[n - 1])
    assert outcome["description"].startswith("SECOND") and "FIRST" not in repo.message()


def test_a_fix_that_fails_writes_no_pending_file(repo):
    with pytest.raises(fixer.FixError):     # the builder edits nothing
        fixer.apply(CFG, repo.job, "app", "x", lambda p, w: answer({"description": D1}))
    assert pending.read(repo.job, "app") is None


# ---- what the builder is shown --------------------------------------------------------------------

def test_the_prompt_shows_the_factorys_text_without_trailers_and_the_pending_one_when_in_use(repo):
    repo.fix(answer({"description_ok": True}))
    prompt = repo.prompts[-1]
    assert "No tests were changed" in prompt and fixer.FOOTER not in prompt
    assert "> Related-Issue" not in prompt and "> Depends-On" not in prompt
    repo.fix(answer({"description": D1}))
    repo.fix(answer({"description_ok": True}))
    assert D1 in repo.prompts[-1] and "No tests were changed" not in repo.prompts[-1]


def test_a_job_without_a_description_file_has_no_such_section(repo):
    (repo.job / "mr-app-description.md").unlink()
    repo.fix("done")
    assert "The merge request's description" not in repo.prompts[-1]


def test_a_stale_pending_file_is_ignored_and_removed(repo):
    pending.write(repo.job, "app", "0" * 40, "OLD PENDING")
    repo.fix("done")
    assert pending.read(repo.job, "app") is None and "OLD PENDING" not in repo.prompts[-1]
    assert "No tests were changed" in repo.prompts[-1]


# ---- after the push -------------------------------------------------------------------------------

def test_the_push_writes_the_approved_text_and_the_pending_file_goes(repo, fg):
    sha, _, outcome = repo.fix(answer({"description": D1}))
    text = outcome["description"]
    repo.push(sha)
    action = update(repo, sha, text)
    [write] = fg.writes()
    assert write[-1].endswith("=" + text) and ("PATCH" in write if fg.host == "github.com" else "PUT" in write)
    assert (repo.job / "mr-app-description.md").read_text() == text and "description_error" not in action
    assert pending.read(repo.job, "app") is None


def test_an_edit_on_the_forge_is_not_overwritten_and_the_pending_file_goes(repo, fg, notes):
    sha, _, outcome = repo.fix(answer({"description": D1}))
    fg.body = "the owner rewrote this"
    action = update(repo, sha, outcome["description"])
    assert fg.writes() == [] and "edited on the forge" in action["description_error"]
    assert "pushed; did not update the description of !12: edited on the forge" in " ".join(notes)
    assert pending.read(repo.job, "app") is None
    assert (repo.job / "mr-app-description.md").read_text() == FILE0


def test_crlf_and_trailing_blanks_are_not_an_edit(repo, fg):
    sha, _, outcome = repo.fix(answer({"description": D1}))
    fg.body = FILE0.replace("\n", "\r\n") + "\n\n"
    update(repo, sha, outcome["description"])
    assert len(fg.writes()) == 1


def test_no_record_of_what_was_written_counts_as_an_edit(repo, fg):
    sha, _, outcome = repo.fix(answer({"description": D1}))
    (repo.job / "mr-app-description.md").unlink()
    action = update(repo, sha, outcome["description"])
    assert fg.writes() == [] and "description_error" in action


@pytest.mark.parametrize("fail", ["read", "write"])
def test_a_failed_update_keeps_the_text_for_the_next_fix_and_push(repo, fg, fail, notes):
    sha1, _, outcome = repo.fix(answer({"description": D1}))
    d1 = outcome["description"]
    repo.push(sha1)
    fg.fail = fail
    action = update(repo, sha1, d1)
    assert "description_error" in action
    error = "api failed: boom" if fail == "read" else "api failed: nope"
    assert error in action["description_error"]
    assert any(n.startswith("pushed; did not update the description of !12:") and error in n for n in notes)
    assert pending.read(repo.job, "app") == (sha1, d1) and (repo.job / "mr-app-description.md").read_text() == FILE0
    # the next fix: in use (not removed), shown to the builder, carried by its push, "before" D0, "after" D1
    sha2, report, outcome2 = repo.fix(answer({"description_ok": True}))
    assert pending.read(repo.job, "app") == (sha1, d1) and D1 in repo.prompts[-1]
    assert "description" not in outcome2 and pending.peek(repo.job, "app") == d1
    assert "No tests were changed" in fixer.description_section(repo.job, "app", d1)
    repo.push(sha2)
    fg.fail = None
    update(repo, sha2, d1)
    assert fg.body == d1 and (repo.job / "mr-app-description.md").read_text() == d1
    assert pending.read(repo.job, "app") is None


def test_two_fixes_before_one_push_the_first_push_fails_and_nothing_changes(repo, fg):
    sha1, _, outcome = repo.fix(answer({"description": D1}))
    d1 = outcome["description"]
    before = pending.read(repo.job, "app")
    sha2, _, outcome2 = repo.fix(answer({"description_ok": True}))
    assert "description" not in outcome2 and D1 in repo.prompts[-1]
    assert pending.read(repo.job, "app") == before
    with pytest.raises(fixer.FixError):
        repo.push(sha1)             # the HEAD moved on: push A is refused
    assert pending.read(repo.job, "app") == before and fg.writes() == []
    repo.push(sha2)
    update(repo, sha2, d1)
    assert fg.body == d1 and pending.read(repo.job, "app") is None


def test_a_second_fix_with_its_own_description_replaces_the_pending_one(repo):
    repo.fix(answer({"description": D1}))
    repo.fix(answer({"description": "D2"}))
    assert pending.peek(repo.job, "app").startswith("D2") and repo.message().count("D2") == 1


def test_a_push_of_another_commit_leaves_the_pending_file_alone(repo, fg):
    sha, _, outcome = repo.fix(answer({"description": D1}))
    pending.write(repo.job, "app", "h", "something else")
    update(repo, sha, outcome["description"])
    assert pending.read(repo.job, "app") == ("h", "something else")


# ---- reword, the card, old jobs -------------------------------------------------------------------

def test_a_reword_after_a_new_description_still_carries_it(repo):
    sha, _, outcome = repo.fix(answer({"description": D1}))
    sha2, report = fixer.reword(CFG, repo.job, "app", "the owner's message")
    assert repo.message() == "the owner's message\n\nRelated-Issue: T-1"
    assert pending.peek(repo.job, "app") == outcome["description"]


def test_the_card_says_update_or_that_it_will_not_overwrite(repo, fg):
    assert runner.description_card(repo.job, "app") == " and update the description"
    fg.body = "edited"
    assert "will not be overwritten" in runner.description_card(repo.job, "app")
    fg.fail = "read"
    assert "could not be checked" in runner.description_card(repo.job, "app")


def test_a_push_action_without_the_field_behaves_as_before(repo, monkeypatch):
    sha, _, _ = repo.fix(answer({"description_ok": True}))
    called = []
    monkeypatch.setattr(actions, "_update_description", lambda *a: called.append(a))
    monkeypatch.setattr(actions, "propose_recheck", lambda *a: None)
    monkeypatch.setattr(actions, "release", lambda *a: None)
    monkeypatch.setattr(actions, "propose", lambda *a, **k: None)
    (repo.job / "actions.json").write_text(json.dumps(
        {"p": {"kind": "push", "value": "app", "sha": sha, "status": "approved", "description": ""}}))
    assert actions.execute(CFG, repo.job) == [] and called == []
    assert json.loads((repo.job / "actions.json").read_text())["p"]["status"] == "done"


# ---- through the real runner.run_actions ----------------------------------------------------------

EXPECT1 = (f"{D1}\n\nRelated-Issue: T-1\nDepends-On: https://h/o/r/pull/1\nDepends-On: https://h/o/r/pull/2\n\n"
           f"{fixer.FOOTER}\n")


class Run:
    """fix actions run by runner.run_actions with the builder scripted; the push cards land in the real
    actions.json and the real pending file. The owner's approval is writing "approved" on the card."""
    def __init__(self, repo, mp):
        self.repo, self.said, self.count = repo, [], 0
        self.cfg = {**CFG, "policy": {"auto_fix": "auto"}}
        adapter = SimpleNamespace(capabilities={"edit_files"})
        mp.setattr(runner, "dash", lambda *a: None)
        mp.setattr(runner, "prepare", lambda *a: ("claude", {}, adapter))
        mp.setattr(runner, "fix_review_for", lambda *a: None)
        mp.setattr(runner, "handlers", lambda *a: {})
        mp.setattr(runner, "run_agent", self.agent)
        mp.setattr(actions.board, "request", lambda *a, **k: 7)
        mp.setattr(actions, "propose_recheck", lambda *a: None)
        mp.setattr(actions, "release", lambda *a: None)

    def agent(self, adapter, env, prompt, cwd, log, timeout, perms=None, **kw):
        self.repo.prompts.append(prompt)
        self.repo.n += 1
        (cwd / f"f{self.repo.n}.txt").write_text(f"{self.repo.n}\n")
        return {"text": self.said.pop(0)}

    def actions(self):
        return json.loads((self.repo.job / "actions.json").read_text())

    def fix(self, said=None, instructions="change", message=None):
        """Propose a fix and run it. Returns the key of the push card it proposed."""
        if said is not None:
            self.said = [said]
        before = set(self.actions()) if (self.repo.job / "actions.json").exists() else set()
        self.count += 1
        actions.propose(self.cfg, self.repo.job, f"fix:app:{self.count}", "fix", "app", instructions=instructions,
                        message=message, description="fix app")
        assert runner.run_actions(self.cfg, self.repo.job) == []
        [key] = [k for k, a in self.actions().items() if a["kind"] == "push" and k not in before]
        return key

    def report(self):
        return sorted((self.repo.job / "fixes").glob("2*.md"))[-1].read_text()

    def push(self, key):
        """The owner approves this card; whatever is approved runs. Returns (errors, the action)."""
        with actions._store(self.repo.job) as (data, _):
            data[key]["status"] = "approved"
        errors = actions.execute(self.cfg, self.repo.job)
        return errors, self.actions()[key]


@pytest.fixture
def run(repo, monkeypatch):
    return Run(repo, monkeypatch)


def before_after(report):
    head, after = report.split("**Description: after**")
    return head.split("**Description: before**")[1], after


def test_a_fix_that_gives_a_description_proposes_a_push_carrying_exactly_that_text(run, fg):
    key = run.fix(answer({"description": D1}))
    card = run.actions()[key]
    assert card["mr_description"] == EXPECT1 and " and update the description" in card["description"]
    before, after = before_after(run.report())
    assert "No tests were changed" in before and D1 in after and D1 not in before


def test_the_card_says_it_will_not_overwrite_when_the_forge_text_differs(run, fg):
    fg.body = "the owner rewrote this"
    key = run.fix(answer({"description": D1}))
    card = run.actions()[key]
    assert card["mr_description"] == EXPECT1
    assert "will not be overwritten" in card["description"] and " and update the description" not in card["description"]


def test_a_description_ok_fix_before_the_first_push_carries_the_unpushed_description(run, fg):
    keya = run.fix(answer({"description": D1}))
    keyb = run.fix(answer({"description_ok": True}))
    assert D1 in run.repo.prompts[-1] and "No tests were changed" not in run.repo.prompts[-1]
    card = run.actions()[keyb]
    assert card["mr_description"] == EXPECT1 and " and update the description" in card["description"]
    before, after = before_after(run.report())
    assert "No tests were changed" in before and D1 in after
    kept = pending.read(run.repo.job, "app")
    errors, stopped = run.push(keya)            # push A: the head moved on, it is refused
    assert errors and stopped["status"] == "stopped"
    assert pending.read(run.repo.job, "app") == kept and fg.writes() == []
    errors, done = run.push(keyb)
    assert errors == [] and done["status"] == "done" and "description_error" not in done
    assert fg.body == EXPECT1 and (run.repo.job / "mr-app-description.md").read_text() == EXPECT1
    assert pending.read(run.repo.job, "app") is None


def test_a_second_description_before_the_push_is_what_push_b_and_the_forge_get(run, fg):
    run.fix(answer({"description": D1}))
    keyb = run.fix(answer({"description": "D2"}))
    text = run.actions()[keyb]["mr_description"]
    assert text.startswith("D2\n") and "D1" not in text and text.endswith(f"{fixer.FOOTER}\n")
    assert run.repo.message().count("D2") == 1 and pending.peek(run.repo.job, "app") == text
    errors, done = run.push(keyb)
    assert errors == [] and fg.body == text and pending.read(run.repo.job, "app") is None


@pytest.mark.parametrize("fail", ["read", "write"])
def test_after_a_failed_update_the_next_fix_carries_the_text_and_its_push_writes_it(run, fg, notes, fail):
    keya = run.fix(answer({"description": D1}))
    fg.fail = fail
    errors, done = run.push(keya)
    error = "api failed: boom" if fail == "read" else "api failed: nope"
    assert errors == [] and done["status"] == "done" and error in done["description_error"]
    assert any(n.startswith("pushed; did not update the description of !12:") and error in n for n in notes)
    assert pending.read(run.repo.job, "app") == (done["sha"], EXPECT1)
    assert (run.repo.job / "mr-app-description.md").read_text() == FILE0
    fg.fail = None
    keyb = run.fix(answer({"description_ok": True}))
    assert D1 in run.repo.prompts[-1] and "No tests were changed" not in run.repo.prompts[-1]
    card = run.actions()[keyb]
    assert card["mr_description"] == EXPECT1 and " and update the description" in card["description"]
    before, after = before_after(run.report())
    assert "No tests were changed" in before and D1 in after
    errors, done = run.push(keyb)
    assert errors == [] and "description_error" not in done
    assert fg.body == EXPECT1 and (run.repo.job / "mr-app-description.md").read_text() == EXPECT1
    assert pending.read(run.repo.job, "app") is None
    assert any(n == "pushed; updated the description of !12" for n in notes)


def test_a_reword_after_a_new_description_carries_it_and_the_forge_gets_it(run, fg):
    run.fix(answer({"description": D1}))
    keyw = run.fix(instructions="", message="the owner's message")
    card = run.actions()[keyw]
    assert card["mr_description"] == EXPECT1 and " and update the description" in card["description"]
    before, after = before_after(run.report())
    assert "No tests were changed" in before and D1 in after
    errors, done = run.push(keyw)
    assert errors == [] and done["status"] == "done"
    assert fg.body == EXPECT1 and (run.repo.job / "mr-app-description.md").read_text() == EXPECT1
    assert run.repo.message() == "the owner's message\n\nRelated-Issue: T-1"
    assert pending.read(run.repo.job, "app") is None


def test_a_failed_update_leaves_the_push_done(repo, fg, monkeypatch):
    sha, _, outcome = repo.fix(answer({"description": D1}))
    fg.fail = "write"
    monkeypatch.setattr(actions, "propose_recheck", lambda *a: None)
    monkeypatch.setattr(actions, "release", lambda *a: None)
    monkeypatch.setattr(actions, "propose", lambda *a, **k: None)
    (repo.job / "actions.json").write_text(json.dumps(
        {"p": {"kind": "push", "value": "app", "sha": sha, "status": "approved", "description": "",
               "mr_description": outcome["description"]}}))
    assert actions.execute(CFG, repo.job) == []
    action = json.loads((repo.job / "actions.json").read_text())["p"]
    assert action["status"] == "done" and "nope" in action["description_error"]
    assert pending.read(repo.job, "app")[0] == sha
