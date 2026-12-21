"""New-issue drafts: what the owner asks for on the board, before it is a task in the tracker.

A draft is a hidden folder of jobs/ (`jobs/.draft-<stamp>/`, left out of the board like
`.project`), so the runner can work on it with its own lock while other jobs run. Its
`draft.json` is the interview, one turn after the other:

  {"id": ".draft-...", "created": ts, "request": "<what the owner asked for>",
   "turns": [{"role": "owner", "text": ...} | {"role": "owner", "answers": {id: text}}
             | {"role": "owner", "feedback": ...} | {"role": "owner", "write_now": true}
             | {"role": "agent", "notes": md, "questions": [...]} | {"role": "agent", "notes": md, "issue": {...}}],
   "error": "", "created_issue": {"ticket", "url"} once opened}

The agent (agents/interview) answers the newest owner turn; the owner opens the task from the
agent's last draft, edited or not, with a click on the board. Nothing reaches the tracker before.
"""
import json
import re
import time
from datetime import datetime, timezone

from factory.core import paths

PREFIX = ".draft-"
ID = re.compile(r"\.draft-[0-9]{8}T[0-9]{6}[0-9]*Z")
MAX_ROUNDS = 3              # rounds of questions; after them the agent is told to write the issue
MAX_QUESTIONS = 6
MAX_REQUEST = 8000          # characters of what the owner typed
KEEP = 20                   # drafts kept; older finished ones are removed


class DraftError(Exception):
    pass


def jobs_dir():
    """Where drafts live: the project's jobs/. The board and the runner point it at their own."""
    return paths.jobs_dir()


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def valid(draft_id):
    return isinstance(draft_id, str) and bool(ID.fullmatch(draft_id))


def folder(draft_id):
    if not valid(draft_id):
        raise DraftError(f"not a draft: {draft_id}")
    return jobs_dir() / draft_id


def load(draft_id):
    try:
        return json.loads((folder(draft_id) / "draft.json").read_text())
    except (OSError, ValueError):
        raise DraftError(f"no such draft: {draft_id}")


def save(draft):
    path = folder(draft["id"]) / "draft.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(draft, indent=2) + "\n")
    tmp.replace(path)


def create(request):
    """A new draft for what the owner asked for; returns it."""
    text = request.strip() if isinstance(request, str) else ""
    if not text:
        raise DraftError("say what the issue is about")
    if len(text) > MAX_REQUEST:
        raise DraftError(f"too long: {MAX_REQUEST} characters at most")
    jobs_dir().mkdir(parents=True, exist_ok=True)
    for _ in range(100):           # two drafts in the same microsecond: the second waits for the next one
        draft_id = PREFIX + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f") + "Z"
        where = jobs_dir() / draft_id
        try:
            where.mkdir()
            break
        except FileExistsError:
            time.sleep(0.001)
    else:
        raise DraftError("could not make a new draft folder")
    # a state.json, so the runner takes it like any job (lock, runs/, profile); the dot keeps it off the board
    (where / "state.json").write_text(json.dumps({"ticket": draft_id, "phase": "fetch", "repos": [],
                                                  "history": [], "created": now(), "updated": now()}))
    draft = {"id": draft_id, "created": now(), "request": text,
             "turns": [{"role": "owner", "text": text, "ts": now()}], "error": ""}
    save(draft)
    prune()
    return draft


def prune():
    """Keep the newest KEEP drafts; an unfinished one is only removed when it is a week old."""
    import shutil
    found = sorted((p for p in jobs_dir().glob(PREFIX + "*") if valid(p.name)), key=lambda p: p.name)
    week = time.time() - 7 * 86400
    for old in found[:-KEEP]:
        try:
            draft = json.loads((old / "draft.json").read_text())
        except (OSError, ValueError):
            draft = {}
        if draft.get("created_issue") or old.stat().st_mtime < week:
            shutil.rmtree(old, ignore_errors=True)


def listing():
    """Every draft, newest first, in short."""
    out = []
    for p in sorted(jobs_dir().glob(PREFIX + "*"), key=lambda p: p.name, reverse=True):
        if not valid(p.name):
            continue
        try:
            draft = json.loads((p / "draft.json").read_text())
        except (OSError, ValueError):
            continue
        issue = last_issue(draft)
        out.append({"id": draft["id"], "created": draft.get("created"),
                    "title": (issue or {}).get("title") or draft.get("request", "")[:80],
                    "opened": draft.get("created_issue")})
    return out


def remove(draft_id):
    import shutil
    shutil.rmtree(folder(draft_id), ignore_errors=True)


def waiting_for_agent(draft):
    """True when the newest turn is the owner's: the agent has something to answer."""
    turns = draft.get("turns") or []
    return bool(turns) and turns[-1].get("role") == "owner" and not draft.get("created_issue")


def last_agent(draft):
    return next((t for t in reversed(draft.get("turns") or []) if t.get("role") == "agent"), None)


def last_issue(draft):
    return next((t["issue"] for t in reversed(draft.get("turns") or [])
                 if t.get("role") == "agent" and t.get("issue")), None)


def rounds(draft):
    return sum(1 for t in draft.get("turns") or [] if t.get("role") == "agent" and t.get("questions"))


def add_owner_turn(draft, turn):
    """The owner answered the questions, asked for changes to the draft, or wants it written now."""
    if draft.get("created_issue"):
        raise DraftError("this issue is already opened")
    if waiting_for_agent(draft):
        raise DraftError("the agent has not answered yet")
    if "answers" in turn:
        answers = turn["answers"]
        asked = (last_agent(draft) or {}).get("questions") or []
        if not isinstance(answers, dict) or not asked:
            raise DraftError("no questions to answer")
        known = {q["id"] for q in asked}
        kept = {k: str(v).strip()[:4000] for k, v in answers.items() if k in known and str(v).strip()}
        if not kept:
            raise DraftError("answer at least one question (or have it written now)")
        entry = {"role": "owner", "answers": kept}
    elif "feedback" in turn:
        text = str(turn["feedback"] or "").strip()
        if not text:
            raise DraftError("say what should change")
        entry = {"role": "owner", "feedback": text[:MAX_REQUEST]}
    elif turn.get("write_now"):
        entry = {"role": "owner", "write_now": True}
    else:
        raise DraftError("nothing to add")
    entry["ts"] = now()
    draft["turns"].append(entry)
    draft["error"] = ""
    save(draft)
    return draft


# --- what the agent answers --------------------------------------------------------------------

def clean_questions(raw):
    """The agent's questions, checked: [{id, question, why, options, multi}]."""
    if not isinstance(raw, list):
        return []
    out, seen = [], set()
    for n, q in enumerate(raw[:MAX_QUESTIONS], 1):
        if not isinstance(q, dict) or not str(q.get("question") or "").strip():
            continue
        qid = re.sub(r"[^\w-]", "-", str(q.get("id") or f"q{n}"))[:40] or f"q{n}"
        while qid in seen:
            qid += "-2"
        seen.add(qid)
        options = q.get("options") or []
        options = [str(o).strip()[:200] for o in options if isinstance(o, (str, int, float)) and str(o).strip()] \
            if isinstance(options, list) else []
        out.append({"id": qid, "question": str(q["question"]).strip()[:1000],
                    "why": str(q.get("why") or "").strip()[:500], "options": options[:8],
                    "multi": bool(q.get("multi")) and len(options) > 1})
    return out


def clean_issue(raw):
    """The agent's draft of the task, checked: {title, body, labels, type, points}, or None."""
    if not isinstance(raw, dict) or not str(raw.get("title") or "").strip():
        return None
    labels = raw.get("labels") or []
    labels = [labels] if isinstance(labels, str) else labels
    points = raw.get("points")
    return {"title": " ".join(str(raw["title"]).split())[:250], "body": str(raw.get("body") or "").strip(),
            "labels": [str(l).strip() for l in labels if isinstance(l, str) and l.strip()][:10] if isinstance(labels, list) else [],
            "type": str(raw.get("type") or "").strip()[:60],
            "points": points if isinstance(points, (int, float)) and not isinstance(points, bool) else None}


def add_agent_turn(draft, notes, verdict):
    """Record the agent's answer: questions, or a draft of the task. DraftError when it gave neither."""
    issue = clean_issue(verdict.get("issue")) if isinstance(verdict, dict) else None
    questions = clean_questions(verdict.get("questions")) if isinstance(verdict, dict) and not issue else []
    if not issue and not questions:
        raise DraftError("the agent returned neither questions nor a draft of the issue")
    turn = {"role": "agent", "notes": notes.strip(), "ts": now()}
    if issue:
        turn["issue"] = issue
    else:
        turn["questions"] = questions
    if isinstance(verdict, dict) and str(verdict.get("concern") or "").strip():
        turn["concern"] = str(verdict["concern"]).strip()[:2000]
    draft["turns"].append(turn)
    draft["error"] = ""
    save(draft)
    return draft


def owner_message(draft):
    """The owner's newest turn as the agent reads it."""
    turn = draft["turns"][-1]
    if "text" in turn:
        return "## What the owner wants\n\n" + turn["text"]
    if "answers" in turn:
        asked = {q["id"]: q for q in (last_agent(draft) or {}).get("questions") or []}
        lines = [f"- **{asked[k]['question']}**\n  {v}" for k, v in turn["answers"].items() if k in asked]
        skipped = [q["question"] for k, q in asked.items() if k not in turn["answers"]]
        text = "## The owner's answers\n\n" + "\n".join(lines)
        if skipped:
            text += "\n\nLeft unanswered (decide yourself, and say so under Assumptions):\n" + \
                "\n".join(f"- {q}" for q in skipped)
        return text
    if "feedback" in turn:
        return "## The owner asked for these changes to the draft\n\n" + turn["feedback"]
    return ("## The owner wants the issue written now\n\nWrite it with what you know. "
            "Put what you had to decide yourself under an Assumptions heading.")


def research_notes(draft):
    """The interview as notes for the task's spec and research (research/<ticket>/interview.md)."""
    parts = ["# Interview before the task was opened",
             "The owner described this task on the board and an agent interviewed them about it, "
             "reading the repositories, before it was opened. Their answers are decisions.",
             "## What the owner asked for\n\n" + draft.get("request", "")]
    asked = {}
    for turn in draft.get("turns") or []:
        if turn.get("role") == "agent":
            if turn.get("notes"):
                parts.append("## What the agent found\n\n" + turn["notes"])
            if turn.get("concern"):
                parts.append("## Concern raised\n\n" + turn["concern"])
            asked = {q["id"]: q for q in turn.get("questions") or []}
        elif turn.get("answers"):
            parts.append("## Questions and answers\n\n" + "\n".join(
                f"- **{asked.get(k, {}).get('question', k)}**\n  {v}" for k, v in turn["answers"].items()))
        elif turn.get("feedback"):
            parts.append("## The owner asked for changes\n\n" + turn["feedback"])
    return "\n\n".join(parts) + "\n"
