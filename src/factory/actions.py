"""Outward actions: proposed by the runner, gated by the project policy.

Kept in jobs/<T>/actions.json, one entry per key, so nothing is posted
twice and a declined action is not raised again. policy auto = execute,
ask = approval card on the board, never = dropped.
"""
import fcntl
import json
import subprocess
from contextlib import contextmanager
from pathlib import Path

from factory import fixer
from factory import forge
from factory import incidents
from factory import tracker
from factory.core import decisions as board
from factory.core import fix_rounds, fix_state, paths, pending_description, recheck, relabel, report
from factory.errors import FactoryError

ENGINE = Path(__file__).resolve().parents[2]
POLICY_KEY = {"comment": "tracker_comment", "label": "tracker_label",
              "fix": "auto_fix", "push": "push", "reply": "review_replies",
              "transition": "tracker_transition", "close": "tracker_close", "build": "after_spec_approval",
              "assign": "tracker_assign",
              "submit": "open_mr", "points": "tracker_story_points",
              "unlabel": "tracker_refine_label", "refine-label": "tracker_refine_label",
              "bug": "factory_bug", "recheck": "recheck_comment",
              "newmr": "auto_fix", "newmr-submit": "open_mr"}
# Some comments have a policy key of their own (action["policy_key"]), because
# the owner wants them off while other tracker comments stay on.
POLICY_DEFAULT = {"push_comment": "never"}   # the merge request already shows a new revision
RETRYABLE = ("fix", "push", "build", "submit", "recheck", "newmr", "newmr-submit")  # safe to run again
SLOW = ("fix", "build", "submit", "newmr", "newmr-submit")  # need an agent or take long: see `handlers`


@contextmanager
def _store(job):
    with open(job / ".actions-lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = job / "actions.json"
        data = json.loads(path.read_text()) if path.is_file() else {}

        def save():
            path.write_text(json.dumps(data, indent=2) + "\n")

        yield data, save
        save()


def headline(text, limit=200):
    """A reason in one short line, for the board's activity and a job's history: the first line, with the line
    after it when the first is only a lead-in ("It said:"), markdown marks taken off, cut at `limit`. The whole
    text is kept where it is read in full (the action's error, in the chat window)."""
    lines = [ln.strip().replace("**", "").replace("`", "").lstrip("#").strip() for ln in str(text).splitlines()]
    lines = [ln for ln in lines if ln]
    used = 2 if len(lines) > 1 and lines[0].endswith(":") else 1
    one = " ".join(lines[:used])
    if len(one) > limit:
        return one[:limit - 1].rstrip() + "…"
    return one + (" …" if len(lines) > used else "")


def _note(ticket, text):
    try:
        board.note(ticket, text)
    except FactoryError:
        pass


def _decisions():
    try:
        return {d["id"]: d for d in board.all_decisions()}
    except KeyError:
        return {}


def propose(cfg, job, key, kind, value, description="", hold=False, **extra):
    """Record an action once. Nothing is executed here (see execute).
    A held action waits for release() (a reply waits for the push)."""
    with _store(job) as (data, _):
        if key in data:
            return
        action = {"kind": kind, "value": value, "description": description, **extra}
        if hold:
            action["status"] = "held"
        elif not _gate(cfg, job, key, action):
            return  # not recorded, so it is raised again next run
        data[key] = action


def _gate(cfg, job, key, action):
    """Apply the policy: sets the status, raising a card for 'ask'."""
    kind, value = action["kind"], action["value"]
    policy = cfg.get("policy") or {}
    policy_key = action.get("policy_key") or POLICY_KEY[kind]   # not `key`: that is the action's own
    mode = policy.get(policy_key, POLICY_DEFAULT.get(policy_key, "ask"))
    if action.get("always_ask") and mode == "auto":
        mode = "ask"
    if kind in ("submit", "newmr-submit"):  # opening a merge request also pushes: stricter wins
        order = ("auto", "ask", "never")
        mode = max(mode, policy.get("push", "ask"),
                   key=lambda m: order.index(m) if m in order else 1)
    others = []
    if kind == "label" and mode in ("auto", "ask"):
        prefix = (cfg.get("prefixes") or {}).get("label", "")
        own = [relabel.name(prefix, s) for s in relabel.STAGES]
        if value in own:
            action["removes_stages"] = True   # the card below says so: only what was shown is removed
            others = [n for n in own if n != value]
    if mode in ("auto", "never"):
        action["status"] = "approved" if mode == "auto" else "skipped"
        return True
    label_text = f"add label: {value}"
    if others:
        label_text += f" (and remove {', '.join(others)} if present)"
    what = {"assign": "assign the task to you", "label": label_text, "comment": f"post comment: {value}",
            "transition": f"move the task to {value}",
            "close": f"close the task (move it to {value})",
            "points": f"set story points to {value}", "unlabel": f"remove label: {value}",
            "refine-label": f"add label: {value}", "bug": f"file a factory issue: {value}"}
    try:
        decision = board.request(job.name, f"runner:{key}", action.get("description") or what[kind])
    except FactoryError:
        return False
    action.update(status="waiting", decision=decision)
    return True


def propose_recheck(cfg, job, tag):
    """A new revision makes test-only merge requests stale (Zuul only)."""
    if (cfg.get("ci") or {}).get("type", "zuul") != "zuul":
        return
    test_only = {r["name"] for r in cfg["repos"] if "never-merge" in r["flags"]}
    state = json.loads((job / "state.json").read_text())
    if any(r["name"].split("~")[0] in test_only and (r.get("mr") or {}).get("web_url")
           for r in state.get("repos", [])):
        propose(cfg, job, f"recheck:{tag}", "recheck", "test-only merge requests",
                description="post 'recheck' on the test-only merge request(s)")


def withdraw(job, repo):
    """The job stopped following `repo`: its unfinished steps are skipped.
    Returns the ids of the approval cards still waiting, for the owner's UI
    to decline."""
    cards = []
    with _store(job) as (data, _):
        for action in data.values():
            if action.get("value") == repo and action["status"] in ("waiting", "approved", "held"):
                if action["status"] == "waiting":
                    cards.append(action["decision"])
                action["status"] = "skipped"
    return cards


def forget_stopped(job, kind):
    """Allow a stopped step to be proposed again (the owner pressed start)."""
    with _store(job) as (data, _):
        for key in [k for k, a in data.items()
                    if a["kind"] == kind and a["status"] in ("stopped", "skipped", "declined", "dismissed")]:
            del data[key]


def release(cfg, job, repo):
    """The change is pushed: replies that waited for it may go out."""
    with _store(job) as (data, _):
        for key, action in data.items():
            if action["status"] == "held" and action.get("repo") == repo:
                _gate(cfg, job, key, action)


def execute(cfg, job, handlers=None):
    """Run every approved action. Tracker posts that fail are retried on the
    next run; a failed fix or push is not (it needs a person). `handlers`
    runs the slow kinds (fix); the caller holds the job's runner lock."""
    errors, tried = [], set()
    while True:
        item = _claim(job, tried, handlers or {})
        if not item:
            return errors
        key, action = item
        tried.add(key)
        status = "done"
        try:
            if action["kind"] == "label":
                if _is_late(cfg, job, action["value"]):
                    status = "skipped"
                else:
                    tracker.add_label(cfg, job.name, action["value"])
                    _record_label(job, action["value"])
                    if action.get("removes_stages"):
                        _remove_other_stages(cfg, job, key, action["value"])
            elif action["kind"] == "transition":
                tracker.transition(cfg, job.name, action["value"])
            elif action["kind"] == "close":
                tracker.close(cfg, job.name, action["value"])
            elif action["kind"] == "assign":
                tracker.assign_to_me(cfg, job.name)
                _record_assignee(job)
            elif action["kind"] == "points":
                tracker.set_points(cfg, job.name, value_of(action))
            elif action["kind"] == "unlabel":
                tracker.remove_label(cfg, job.name, action["value"])
            elif action["kind"] == "refine-label":
                tracker.add_label(cfg, job.name, action["value"])
                _record_label(job, action["value"])
            elif action["kind"] == "bug":
                try:
                    report.file_issue(action["value"], action["body"], action["label"])
                except FactoryError as e:
                    raise RuntimeError(str(e).strip()[-300:])
            elif action["kind"] == "comment":
                tracker.comment(cfg, job.name, action["value"])
            elif action["kind"] == "push":
                fixer.push(cfg, job, action["value"], action["sha"])
                if action.get("mr_description"):      # never raises: a failed update does not undo the push
                    _update_description(job, key, action)
                if action.get("decision"):
                    # the owner approved this push by hand (a push policy approved by itself has no card, so no
                    # decision): the branch has been read and accepted, so its unapproved-fix record ends
                    fix_state.record_clear(job, action["value"])
                if action.get("ci_round"):   # a CI fix went out by itself: one round (policy.fix_rounds)
                    fix_rounds.bump(job, action["value"])
                propose_recheck(cfg, job, action["sha"][:12])
                release(cfg, job, action["value"])
                propose(cfg, job, f"comment:pushed:{action['sha'][:12]}", "comment",
                        forge.signed(cfg, f"Pushed a new revision of {action['value']} "
                                          f"({action['sha'][:10]})."), policy_key="push_comment")
            elif action["kind"] == "recheck":
                said, warned = [], []
                try:
                    with paths.use_jobs_dir(job.parent):
                        code = recheck.run(job.name, True, said.append, warned.append)
                except FactoryError as e:
                    raise RuntimeError(str(e).strip()[-300:])
                if code != 0:
                    raise RuntimeError(("\n".join(warned) or "\n".join(said)).strip()[-300:])
            elif action["kind"] == "reply":
                forge.reply(cfg, job, action["repo"], action["number"], action["value"],
                            action.get("comment_id"), action.get("resolve", False))
            else:
                handlers[action["kind"]](action)
            if status == "done":
                _note(job.name, f"done: {key}")
        except Exception as e:
            status = "failed" if action["kind"] in ("label", "comment") else "stopped"
            errors.append(str(e))
            with _store(job) as (data, _):
                data[key]["error"] = str(e)[:3000]
            _note(job.name, f"could not run {key}: {headline(e)}")
        with _store(job) as (data, _):
            data[key]["status"] = status


def mr_number(job, repo):
    """The number of the repository's merge request, from the job's state; None when it has none."""
    try:
        state = json.loads((job / "state.json").read_text())
        number = next((r.get("mr") or {} for r in state.get("repos", []) if r.get("name") == repo), {}).get("number")
        return int(number) if number is not None else None
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def _update_description(job, key, action):
    """After a push: write the approved description to the merge request, unless the owner edited it there.
    Whatever happens the push stays `done`; a failure is said in the activity and stored on the action."""
    repo, text, sha = action["value"], action["mr_description"], action["sha"]
    number = mr_number(job, repo)
    label = f"!{number}" if number is not None else repo
    problem, keep = None, False
    try:
        if number is None:
            problem, keep = "no merge request number is recorded for it", True
        elif forge.owner_edited(job, repo, number):
            problem = "edited on the forge (or not known to be the factory's text)"
        else:
            forge.update_description(job, repo, number, text)
            target = fixer.description_file(job, repo)
            temporary = target.with_name(target.name + ".tmp")
            temporary.write_text(text)
            temporary.replace(target)
    except Exception as e:      # the forge could not be read, or the update failed: kept for the next push
        problem, keep = str(e).strip()[:300] or type(e).__name__, True
    try:
        if keep and problem:
            pending_description.rehead_if(job, repo, text, sha)
        else:       # written, or refused because of the owner's edit
            pending_description.drop_if(job, repo, text)
    except OSError as e:
        problem = (problem or "") + f" (the pending description could not be updated: {e})"
    try:        # an OSError here must not turn a successful push into "stopped"
        if problem:
            _note(job.name, f"pushed; did not update the description of {label}: {problem}")
            with _store(job) as (data, _):
                data[key]["description_error"] = problem
        else:
            _note(job.name, f"pushed; updated the description of {label}")
    except OSError:
        pass


def _stage_of(cfg, value):
    """(prefix, stage) when `value` is one of the project's own stage labels, else (prefix, None)."""
    prefix = (cfg.get("prefixes") or {}).get("label", "")
    for s in relabel.STAGES:
        if relabel.name(prefix, s) == value:
            return prefix, s
    return prefix, None


def _is_late(cfg, job, value):
    """A stage label approved after a later stage finished is not applied: a task never moves back."""
    prefix, stage = _stage_of(cfg, value)
    if stage is None:
        return False
    later = relabel.STAGES[relabel.STAGES.index(stage) + 1:]
    with _store(job) as (data, _):
        done = [s for s in later if (data.get(f"label:{s}") or {}).get("status") == "done"]
    if not done:
        return False
    _note(job.name, f"label:{stage} not applied: the task is already at {relabel.name(prefix, done[-1])}")
    return True


def _remove_other_stages(cfg, job, key, value):
    """Take the project's other stage labels off the task. A failure here is noted, never fatal."""
    prefix, stage = _stage_of(cfg, value)
    failed = None
    try:
        have = set(tracker.labels(cfg, job.name))
    except Exception as e:
        failed = (None, e)
        have = set()
    for s in relabel.STAGES:
        other = relabel.name(prefix, s)
        if s == stage or other not in have:
            continue
        try:
            tracker.remove_label(cfg, job.name, other)
            _forget_label(job, other)
        except Exception as e:
            failed = failed or (other, e)
    if failed:
        label, err = failed
        with _store(job) as (data, _):
            data[key]["unlabel_error"] = str(err)[:3000]
        what = f"label {label}" if label else "the stage labels"
        _note(job.name, f"could not remove {what} from {job.name}: {headline(err)}")


def _forget_label(job, label):
    path = job / "state.json"
    try:
        state = json.loads(path.read_text())
    except (OSError, ValueError):
        return
    applied = (state.get("jira") or {}).get("labels_applied")
    if isinstance(applied, list) and label in applied:
        applied.remove(label)
        path.write_text(json.dumps(state, indent=2) + "\n")


def _claim(job, tried, handlers):
    """Take the next runnable action. Claimed before it runs, so a second
    process cannot run it too."""
    decisions = _decisions()
    with _store(job) as (data, _):
        for key, action in data.items():
            if action["status"] == "waiting":
                verdict = decisions.get(action["decision"], {}).get("status")
                if verdict not in ("approved", "declined"):
                    continue
                action["status"] = verdict
            if key in tried or action["status"] not in ("approved", "failed"):
                continue
            if action["kind"] in SLOW and action["kind"] not in handlers:
                continue
            action["status"] = "running"
            return key, dict(action)
    return None


def _record_assignee(job):
    """The card reads the job's state: it says "you" as soon as the tracker does, not at the next start."""
    path = Path(job) / "state.json"
    try:
        state = json.loads(path.read_text())
    except (OSError, ValueError):
        return
    state.update(assignee="you", assigned_to_me=True)
    path.write_text(json.dumps(state, indent=2) + "\n")


def status_of(job, key):
    """Where an action stands (waiting, approved, done, stopped, declined, skipped...), or None."""
    try:
        return json.loads((Path(job) / "actions.json").read_text())[key]["status"]
    except (OSError, ValueError, KeyError):
        return None


def declined_fix(job, repo, instructions, message):
    """The key of a fix on this job that the owner declined and that says the
    same thing (same repo, instructions and message, spacing aside), or None."""
    def norm(text):
        return " ".join(str(text or "").split())
    try:
        data = json.loads((Path(job) / "actions.json").read_text())
    except (OSError, ValueError):
        return None
    for key, a in data.items():
        if a.get("kind") == "fix" and a.get("status") == "declined" and a.get("value") == repo \
                and norm(a.get("instructions")) == norm(instructions) and norm(a.get("message")) == norm(message):
            return key
    return None


def value_of(action):
    return action["value"]


def stopped(job):
    """Steps that did not go through, for the owner to run again or remove:
    a step that stopped, or a tracker post that failed."""
    try:
        data = json.loads((job / "actions.json").read_text())
    except (OSError, ValueError):
        return []
    return [{"key": k, "kind": a["kind"], "value": a["value"],
             "description": a.get("description", ""), "error": a.get("error", ""), "retryable": a["kind"] in RETRYABLE}
            for k, a in data.items() if a.get("status") in ("stopped", "failed")]


def summary(job):
    """The job's fix and push steps as [{kind, status, value}], for the board to place the card. Read-only,
    no lock: a missing, unreadable or half-written file gives []."""
    try:
        data = json.loads((Path(job) / "actions.json").read_text())
        return [{"kind": a["kind"], "status": a.get("status"), "value": a.get("value")}
                for a in data.values() if a.get("kind") in ("fix", "push")]
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return []


def dismiss(job, key):
    """The owner does not want this step any more. It stays on record, so it
    is not proposed again (a new start clears it, see forget_stopped)."""
    with _store(job) as (data, _):
        action = data.get(key)
        if not action or action["status"] not in ("stopped", "failed"):
            return False
        action["status"] = "dismissed"
        if action.get("error") and not incidents.classify(action["error"]):  # a classified one was recorded when it failed
            incidents.record_for_job(job, incidents.agent_of_kind(action["kind"]),
                                     "dismissed", action["error"], step=key)
        return True


def retry(job, key):
    """The owner asked again: that is a fresh approval of the same step."""
    with _store(job) as (data, _):
        action = data.get(key)
        if not action or action["status"] != "stopped" or action["kind"] not in RETRYABLE:
            return False
        action["status"] = "approved"
        return True


def _record_label(job, label):
    path = job / "state.json"
    state = json.loads(path.read_text())
    applied = state.setdefault("jira", {}).setdefault("labels_applied", [])
    if label not in applied:
        applied.append(label)
        path.write_text(json.dumps(state, indent=2) + "\n")
