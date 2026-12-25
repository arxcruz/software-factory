"""The acceptance points of a spec, and the reviewer's answers to them, handled in code.

Code reads the points from spec.md and numbers them (P1, P2, ...); the reviewer answers by id; code
joins the answers of the parts of a split review and enforces the rule. The reviewer's own wording
of a point and its own "approved" decide nothing. Pure functions: no files, no git.
"""
import re

HEADINGS = ("acceptance", "acceptance criteria", "done when", "definition of done")
STATUSES = ("met", "not met", "not proven")
CATEGORIES = ("security", "data-loss")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
ITEM = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+(.*)$")
PREFIX = re.compile(r"^(?:\d+(?:\.\d+)*[.):]?\s+)")


def _is_acceptance(title):
    title = PREFIX.sub("", title.strip().strip("*_` ")).strip().rstrip(":").strip().lower()
    return title in HEADINGS


def section_of(spec):
    """The text of the acceptance section, or None. It ends at the next heading of the same or a higher level.
    Headings inside a fenced block are not headings."""
    lines, inside, level, out, fenced = spec.splitlines(), False, 0, [], False
    for line in lines:
        if line.lstrip().startswith("```"):
            fenced = not fenced
        match = None if fenced else HEADING.match(line)
        if match:
            if inside and len(match.group(1)) <= level:
                break
            if not inside and _is_acceptance(match.group(2)):
                inside, level = True, len(match.group(1))
                continue
        if inside:
            out.append(line)
    return "\n".join(out) if inside else None


def read_points(spec):
    """[(id, text)] in the order read; [] when the spec has no acceptance section (or it is empty).
    The points are the list items of the section (an indented continuation belongs to its item); a
    section without list items has each non-empty paragraph as a point."""
    body = section_of(spec or "")
    if body is None:
        return []
    items, current, base = [], None, None
    for line in body.splitlines():
        match = ITEM.match(line)
        if match and (base is None or len(match.group(1)) <= base):
            base = len(match.group(1)) if base is None else min(base, len(match.group(1)))
            current = [match.group(2).strip()]
            items.append(current)
        elif current is not None and line.strip() and line.startswith((" ", "\t")):
            current.append(line.strip())
        elif current is not None and not line.strip():
            continue
        elif current is not None and line.strip():
            current = None          # text that is not part of an item: it ends it
    texts = [" ".join(i) for i in items]
    if not texts:
        paragraphs, para = [], []
        for line in body.splitlines() + [""]:
            if line.strip():
                para.append(line.strip())
            elif para:
                paragraphs.append(" ".join(para))
                para = []
        texts = paragraphs
    return [(f"P{n}", t) for n, t in enumerate((t for t in texts if t.strip()), 1)]


def out_of_scope(points, here, others, never_merge=False):
    """Split the points for a fix of the repository `here`: (judged, [(id, text, why)]).
    A point is out of scope when its text names another repository of the job and not `here`, or when
    `here` is a never-merge test repository (its change is judged by the fix instructions alone)."""
    def names(text, repo):
        return re.search(rf"(?<![\w-]){re.escape(repo)}(?![\w-])", text) is not None
    judged, skipped = [], []
    for pid, text in points:
        if never_merge:
            skipped.append((pid, text, f"{here} is a never-merge test repository: the job's points are not judged here"))
        elif any(names(text, o) for o in others if o != here) and not names(text, here):
            named = ", ".join(o for o in others if o != here and names(text, o))
            skipped.append((pid, text, f"it names {named}, not {here}"))
        else:
            judged.append((pid, text))
    return judged, skipped


def match_repo(name, repos, only=None):
    """The repository an answer or a finding names: its name, with or without its owner. With one
    repository (`only`, or a job of one) a missing name is that repository. None when nobody can tell."""
    if only:
        return only
    name = str(name or "").strip()
    if not name and len(repos) == 1:
        return repos[0]
    return next((r for r in repos if r in (name, name.rsplit("/", 1)[-1])), None)


def answers_of(verdict, ids, repos, only=None):
    """(answers, ignored): the well-formed answers about known ids, each with the repository it names
    (None when nobody can tell), and the ids or entries that were ignored."""
    got, ignored = [], []
    raw = verdict.get("acceptance")
    for a in raw if isinstance(raw, list) else []:
        if not isinstance(a, dict):
            ignored.append(repr(a)[:60])
            continue
        pid = str(a.get("id") or "").strip().upper()
        if pid not in ids:
            ignored.append(pid or "(no id)")
            continue
        status = str(a.get("status") or "").strip().lower().replace("_", " ")
        if status not in STATUSES:
            status = "not proven"           # an answer that is not one of the three proves nothing
        category = str(a.get("category") or "").strip().lower().replace("_", "-")
        got.append({"id": pid, "status": status, "evidence": str(a.get("evidence") or "").strip(),
                    "category": category if category in CATEGORIES else "",
                    "repo": match_repo(a.get("repo") or a.get("repository"), repos, only)})
    return got, ignored


def join(points, parts, single=None):
    """Join the answers of every part by id. `parts` is a list of answer lists.
    Returns {id: {"id", "text", "status", "evidence", "category", "repo", "answered"}}.
    `not met` in any part wins; else `met` in any part; else `not proven`; an id nobody answers is
    `not proven` (answered False). The category is the most severe any part gave. The repo is that of
    the answers that decided the status, None if they name different ones (or none)."""
    out = {}
    for pid, text in points:
        given = [a for part in parts for a in part if a["id"] == pid]
        status = next((s for s in ("not met", "met", "not proven") if any(a["status"] == s for a in given)), None)
        deciding = [a for a in given if a["status"] == status]
        category = next((c for c in CATEGORIES if any(a["category"] == c for a in given)), "")
        repos = {a["repo"] for a in deciding}
        repo = single or (next(iter(repos)) if len(repos) == 1 else None)
        out[pid] = {"id": pid, "text": text, "status": status or "not proven",
                    "evidence": " / ".join(dict.fromkeys(a["evidence"] for a in deciding if a["evidence"])),
                    "category": category, "repo": repo, "answered": bool(given)}
    return out


def blocks(entry):
    """Does this joined point refuse the approval? (Its repository never decides that.)"""
    if not entry["answered"] or entry["status"] == "not met":
        return True
    return entry["status"] == "not proven" and entry["category"] in CATEGORIES


def why_not_passed(entry):
    return ("nobody answered it" if not entry["answered"]
            else "its repository cannot be told (missing, not a repository of this job, or the parts disagree)")
