"""Text held back from the agents: jobs/.held/<ticket>.json.

A comment, a title or a description written by someone the owner does not
trust (see factory.trust) is kept here, in full and raw, so the owner can read
it on the board. It is nowhere else: not in the job folder, an event, a log,
the chat or a prompt, which carry only a count, ids and authors. The agents'
read folders do not include this one, and nothing links to it.

An item is identified by the triple (repo, kind, id): a job can have several
repositories and the same id can repeat across them (and across kinds on one
forge). The triple de-duplicates items, finds one, matches the allow list and
addresses an item in the board's route and in `factory allow`.

The file also holds the allow list: the owner's "let this through", bound to
the sha256 of the full original text. A text that changes after that no longer
matches and is held again.

Only the factory process, the dashboard and `factory allow` use this module.
"""
import hashlib
import re

from factory.core import paths
from factory.core.clock import now
from factory.core.jsonio import read_json, write_json
from factory.core.locks import dir_lock
from factory.errors import FactoryError

KINDS = ("comment", "review-comment", "review", "issue", "title+description", "merge request")
EDITED = "edited since you let it through"


_NOT_FOUND = re.compile(r"\bHTTP 404\b|\bHTTP/[\d.]+ 404\b|\b404 (?:\w+ )?Not Found\b", re.I)


def is_not_found(text):
    """True when a gh/glab error says the forge answered HTTP 404. A "404" elsewhere in the text (the
    body of a 500, an id) is not a status and does not count."""
    return bool(_NOT_FOUND.search(str(text or "")))


def sha(text):
    """The hash an approval is bound to: over the full original text."""
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def sha_issue(title, description):
    """A title and a description are held (and approved) together."""
    return sha(f"{title or ''}\n\n{description or ''}")


def issue_text(title, description):
    return f"{title or ''}\n\n{description or ''}"


def folder():
    return paths.jobs_dir() / ".held"


def _ticket(ticket):
    ticket = str(ticket or "")
    if not ticket or "/" in ticket or ".." in ticket or ticket.startswith("."):
        raise FactoryError(f"not a job: {ticket!r}")
    return ticket


def _file(ticket):
    return folder() / f"{_ticket(ticket)}.json"


def _lock(ticket):
    return dir_lock(folder(), f".lock-{_ticket(ticket)}", busy="held lock busy")


def triple(item):
    return (str(item.get("repo")), str(item.get("kind")), str(item.get("id")))


def ref(item):
    """What may be written outside this file: where the item is, never its text."""
    return {"repo": item.get("repo"), "kind": item.get("kind"), "id": item.get("id")}


def load(ticket):
    data = read_json(_file(ticket), {})
    data = data if isinstance(data, dict) else {}
    items, allow = data.get("items"), data.get("allow")
    return {"items": [i for i in items if isinstance(i, dict)] if isinstance(items, list) else [],
            "allow": [a for a in allow if isinstance(a, dict)] if isinstance(allow, list) else []}


def _save(ticket, data):
    write_json(_file(ticket), data)


def items(ticket, repo=None):
    return [i for i in load(ticket)["items"] if repo is None or i.get("repo") == repo]


def tickets():
    return sorted(p.stem for p in folder().glob("*.json")) if folder().is_dir() else []


def lookup(repo, kind, id, ticket=None):
    """Every stored item with this triple (in one job, or in all of them)."""
    want = (str(repo), str(kind), str(id))
    found = []
    for t in ([ticket] if ticket else tickets()):
        found += [dict(i, ticket=t) for i in load(t)["items"] if triple(i) == want]
    return found


def find(repo, kind, id, ticket=None):
    """The one item with this triple, or None when there is none or more than one."""
    found = lookup(repo, kind, id, ticket)
    return found[0] if len(found) == 1 else None


def allowed(ticket, item, text_sha=None):
    """Did the owner let this text through? The entry must match the triple and the hash."""
    want = triple(item)
    text_sha = text_sha or item.get("sha256")
    return any(triple(a) == want and a.get("sha256") == text_sha for a in load(ticket)["allow"])


def allow(ticket, repo, kind, id, text_sha, by="owner"):
    """The owner lets one item through. Refuses a missing field, no such item, more than one, and a
    hash that is not the stored text's: the owner approves exactly what they saw."""
    fields = {"repo": repo, "kind": kind, "id": id, "sha256": text_sha}
    missing = [k for k, v in fields.items() if v is None or str(v).strip() == ""]
    if missing:
        raise FactoryError(f"missing: {', '.join(missing)}")
    with _lock(ticket):
        data = load(ticket)
        found = [i for i in data["items"] if triple(i) == (str(repo), str(kind), str(id))]
        if not found:
            raise FactoryError(f"nothing held for {repo} {kind} {id} on {ticket}")
        if len(found) > 1:
            raise FactoryError(f"more than one item matches {repo} {kind} {id}: nothing let through")
        if found[0].get("sha256") != str(text_sha):
            raise FactoryError("the text is not the one you saw (its hash differs): look again")
        data["allow"] = [a for a in data["allow"] if triple(a) != triple(found[0])]
        data["allow"].append({"repo": found[0]["repo"], "kind": found[0]["kind"], "id": found[0]["id"],
                              "sha256": str(text_sha), "by": by, "ts": now()})
        _save(ticket, data)
    return found[0]


def hold(ticket, repo, kind, id, author, ts, text, reason, file=None, line=None, listed=True, mr=None):
    """Keep one text. A known item keeps its first_seen; a new text replaces the stored one (and a text
    the owner had let through is held again). `mr` is the number of the merge request it belongs to.
    Returns the stored item.

    Two flags say who has been given the text: `shown` (the board's refresh did) and `released` (the
    runner's poll did). Both are kept only while the text is unchanged."""
    digest = sha(text)
    with _lock(ticket):
        data = load(ticket)
        key = (str(repo), str(kind), str(id))
        item = next((i for i in data["items"] if triple(i) == key), None)
        had_approval = any(triple(a) == key for a in data["allow"])
        if item is None:
            item = {"repo": repo, "kind": kind, "id": id, "first_seen": now()}
            data["items"].append(item)
        changed = item.get("sha256") not in (None, digest)
        if changed and had_approval:
            reason = EDITED
        keep_released = bool(item.get("released")) and not changed
        item.update({"author": author, "ts": ts, "text": text, "sha256": digest, "reason": reason})
        for name, value in (("file", file), ("line", line)):
            if value is not None:
                item[name] = value
        keep_shown = bool(item.get("shown")) and not changed
        if mr is not None:
            item["mr"] = int(mr)
        item.pop("released", None)
        item.pop("shown", None)
        if keep_released:
            item["released"] = True       # unchanged text that was let through stays released
        if keep_shown:
            item["shown"] = True
        if listed:
            item["last_seen_ok"] = now()
        _save(ticket, data)
        return dict(item)


def mark(ticket, repo, kind, id, **fields):
    """Set fields on a stored item (released, last_seen_ok); None removes one."""
    with _lock(ticket):
        data = load(ticket)
        for i in data["items"]:
            if triple(i) == (str(repo), str(kind), str(id)):
                for k, v in fields.items():
                    if v is None:
                        i.pop(k, None)
                    else:
                        i[k] = v
        _save(ticket, data)


def remove(ticket, repo, kind, id):
    """Drop an item (the forge answered 404 for it, or its author is trusted now)."""
    with _lock(ticket):
        data = load(ticket)
        data["items"] = [i for i in data["items"] if triple(i) != (str(repo), str(kind), str(id))]
        _save(ticket, data)


def touched(ticket):
    """Has anything for this job been held or let through? (then its ticket.md may be out of date)"""
    try:
        data = load(ticket)
    except FactoryError:
        return False
    return bool(data["items"] or data["allow"])


def summary(refs):
    """'2 comments held from outside (acme/api: 123, 456; authors x, y)': counts, ids and authors only."""
    refs = list(refs)
    if not refs:
        return ""
    where = {}
    for r in refs:
        where.setdefault(str(r.get("repo")), []).append(str(r.get("id")))
    authors = sorted({str(r.get("author")) for r in refs if r.get("author")})
    ids = "; ".join(f"{repo}: {', '.join(found)}" for repo, found in where.items())
    return (f"{len(refs)} item{'s' if len(refs) != 1 else ''} held from outside ({ids}"
            + (f"; authors {', '.join(authors)}" if authors else "") + ")")
