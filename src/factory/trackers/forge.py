"""GitHub and GitLab issues, through the `gh` / `glab` command line."""
import json
import re
import subprocess
from urllib.parse import quote

from factory import trust
from factory.core import held
from factory.trackers.base import Backend, TrackerError, register

HELD_TITLE = "(held: outside author)"


class Forge(Backend):
    """What GitHub and GitLab issues share; each subclass fills in the differences."""

    backlog_supported = True
    BACKLOG_PAGES = 5            # pages of 100 read at most while filling the limit

    tool = ""            # command line client
    default_host = ""

    id_pattern = r"issue-[0-9]+"

    def settings(self, cfg):
        return cfg.get("tracker") or {}

    def repo(self, cfg):
        s = self.settings(cfg)
        repo = s.get("repo") or s.get("project") or ""
        if not re.fullmatch(r"[\w.-]+(/[\w.-]+)+", repo):
            raise TrackerError("set tracker.repo (owner/name) in config.yaml")
        return s.get("host") or self.default_host, repo

    def validate(self, problems, section):
        section["repo"] = (str(section.get("repo") or "")).strip()
        if not re.match(r"^[^/\s]+(/[^/\s]+)+$", section["repo"]):
            problems.append("tracker.repo: needs owner/name")
        section["host"] = (str(section.get("host") or "")).strip() or self.default_host

    def api(self, cfg, path, method="GET", fields=()):
        host, _ = self.repo(cfg)
        cmd = [self.tool, "api", "--hostname", host, path]
        if method != "GET":
            cmd += ["-X", method]
        for key, value in fields:
            cmd += ["-f", f"{key}={value}"]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            raise TrackerError(f"{self.tool} api failed: {(r.stderr or r.stdout).strip()[:300]}")
        return json.loads(r.stdout or "null")

    def issue_path(self, cfg, ticket):
        if not self.valid_id(cfg, ticket):
            raise TrackerError(f"not an issue id: {ticket} (expected issue-<number>)")
        number = ticket.split("-", 1)[1]
        _, repo = self.repo(cfg)
        return self.path_of(repo, number)

    def labels(self, cfg, ticket):
        issue = self.api(cfg, self.issue_path(cfg, ticket)) or {}
        return [l["name"] if isinstance(l, dict) else l for l in issue.get("labels") or []]

    def me(self, cfg):
        user = self.api(cfg, "user") or {}
        return user.get("login") or user.get("username")

    def names_of(self, issue):
        return [a.get("login") or a.get("username") for a in issue.get("assignees") or []]

    # --- who may reach the agents (factory.trust) ------------------------------------------------

    def screen(self, cfg, ticket, issue):
        """The author of an issue and what that means for its text: {author, outside, reason, withheld}.
        An outside author's title and description are withheld together, and kept for the owner in
        jobs/.held/<ticket>.json unless the owner let exactly this text through."""
        host, repo = self.repo(cfg)
        login, uid = self.author_of(issue)
        number = ticket.split("-", 1)[1]
        ok, reason = trust.admit(cfg, host, repo, ticket, repo, "title+description", number, login,
                                 held.issue_text(issue.get("title"), self.body_of(issue)),
                                 issue.get("created_at"), uid)
        return {"author": login, "outside": not ok or reason == "let through", "reason": reason,
                "withheld": not ok}

    def checker(self, cfg, ticket):
        """check(kind, id, login, uid, text, ts) -> (shown, reason) for the texts of one issue."""
        host, repo = self.repo(cfg)
        return lambda kind, ident, login, uid, text, ts: trust.admit(
            cfg, host, repo, ticket, repo, kind, ident, login, text, ts, uid)

    def forget_deleted(self, cfg, ticket, listed):
        """Held comments of this issue that were not listed stay held. Only a 404 for the comment itself
        removes one (a failed request or a comment past the first 100 is no reason to forget it)."""
        host, repo = self.repo(cfg)
        for item in held.items(ticket, repo):
            if item.get("kind") != "comment" or str(item.get("id")) in listed:
                continue
            try:
                self.api(cfg, self.comment_path(repo, ticket.split("-", 1)[1], item.get("id")))
            except TrackerError as e:
                if held.is_not_found(str(e)):
                    held.remove(ticket, repo, "comment", item.get("id"))
            except (ValueError, subprocess.SubprocessError):
                pass

    def record(self, cfg, ticket, issue, people):
        host, repo = self.repo(cfg)
        comments = self.api(cfg, self.issue_path(cfg, ticket) + self.comments_route) or []
        out = _task_record(ticket, issue, people, self.body_of(issue), comments, self.me(cfg),
                           repo=repo, check=self.checker(cfg, ticket), author_of=self.author_of)
        self.forget_deleted(cfg, ticket, {str(c.get("id")) for c in comments if isinstance(c, dict)})
        return out

    def decorate(self, record, info):
        record.update(author=info["author"], outside=info["outside"], reason=info["reason"])
        if info["withheld"]:
            record["summary"] = HELD_TITLE
        return record

    def todos(self, cfg):
        host, repo = self.repo(cfg)
        rules = self.todo_rules(cfg)
        wanted, me = [], None
        if rules["assigned"]:
            me = self.me(cfg)
            wanted.append(("assigned", "assignee", me))
        wanted += [("labeled", "labels", label) for label in rules["labels"]]
        found = {}
        for matched, key, value in wanted:
            for issue in self.api(cfg, self.list_path(repo, key, value)) or []:
                if "pull_request" in issue:
                    continue  # github lists pull requests as issues
                number = issue.get("number") or issue.get("iid")
                people = self.names_of(issue)
                if f"issue-{number}" in found:
                    continue
                found[f"issue-{number}"] = self.decorate({
                    "ticket": f"issue-{number}", "summary": issue.get("title", ""),
                    "project": repo, "status": issue.get("state", ""), "matched": matched,
                    "assignee": ", ".join(people), "people": people}, self.screen(cfg, f"issue-{number}", issue))
        if found:
            me = me or self.me(cfg)       # to tell the owner's own tasks from other people's
            for record in found.values():
                record["mine"] = me in record.pop("people")
        return list(found.values())

    def backlog(self, cfg, exclude):
        host, repo = self.repo(cfg)
        rules = self.backlog_rules(cfg)
        # a forge's label filter means "has ALL of these", so each label is its own query and the answers are
        # merged: the newest N of the union are among the newest N of each query
        found = {}
        for label in rules["labels"] or [None]:
            kept = 0
            for page in range(1, self.BACKLOG_PAGES + 1):
                issues = self.api(cfg, self.backlog_path(repo, label, page)) or []
                for issue in issues:
                    if "pull_request" in issue:
                        continue                              # github lists pull requests as issues
                    number = issue.get("number") or issue.get("iid")
                    if f"issue-{number}" in exclude or number in found:
                        continue
                    found[number] = issue
                    kept += 1
                if kept >= rules["limit"] or len(issues) < 100:
                    break
        newest = sorted(found.values(), key=lambda i: i.get("created_at") or "", reverse=True)[:rules["limit"]]
        me = self.me(cfg) if newest else None
        out = []
        for issue in newest:
            people = self.names_of(issue)
            number = issue.get("number") or issue.get("iid")
            out.append(self.decorate({
                "ticket": f"issue-{number}", "summary": issue.get("title", ""), "project": repo,
                "status": issue.get("state", ""), "matched": "backlog", "assignee": ", ".join(people),
                "mine": me in people}, self.screen(cfg, f"issue-{number}", issue)))
        return out

    def url_template(self, cfg):
        host, repo = self.repo(cfg)
        return f"https://{host}/{repo}/{self.web_issues}/{{n}}"

    def new_issue_fields(self, cfg):
        # neither has story points on a plain issue (GitLab's weight is a paid feature), nor issue types
        return {"labels": True, "points": False, "types": [], "assign": True}

    def known_labels(self, cfg):
        # a label that does not exist yet is made when the issue is opened: these are only offered first
        _, repo = self.repo(cfg)
        try:
            known = [l.get("name") for l in self.api(cfg, self.labels_path(repo)) or [] if isinstance(l, dict)]
        except (TrackerError, ValueError, subprocess.SubprocessError):
            return []
        return [n for n in known if isinstance(n, str) and n][:100]

    def create_issue(self, cfg, issue):
        _, repo = self.repo(cfg)
        made = self.api(cfg, self.new_issue_path(repo), "POST", self.new_issue_body(cfg, issue)) or {}
        number = made.get("number") or made.get("iid")
        if not number:
            raise TrackerError(f"{self.tool} did not say which issue it opened")
        ticket, warnings = f"issue-{number}", []
        # a forge drops an assignee it does not accept without saying so: look, and assign again if needed
        if issue["assign"] and not self.names_of(made):
            try:
                self.assign_to_me(cfg, ticket)
            except TrackerError as e:
                warnings.append(f"not assigned to you: {e}")
        return {"ticket": ticket, "url": made.get("html_url") or made.get("web_url") or "", "warnings": warnings}


@register
class GitHub(Forge):
    name = "github"
    tool = "gh"
    default_host = "github.com"
    web_issues = "issues"

    def path_of(self, repo, number):
        return f"repos/{repo}/issues/{number}"

    def list_path(self, repo, key, value):
        return f"repos/{repo}/issues?state=open&per_page=50&{key}={quote(value)}"

    def backlog_path(self, repo, label, page):
        return (f"repos/{repo}/issues?state=open&sort=created&direction=desc&per_page=100&page={page}"
                + (f"&labels={quote(label)}" if label else ""))

    comments_route = "/comments?per_page=100"

    def author_of(self, issue):
        user = issue.get("user") or {}
        return user.get("login"), user.get("id")

    def body_of(self, issue):
        return issue.get("body")

    def comment_path(self, repo, number, comment_id):
        return f"repos/{repo}/issues/comments/{int(comment_id)}"

    def task(self, cfg, ticket):
        issue = self.api(cfg, self.issue_path(cfg, ticket))
        people = [a.get("login") for a in issue.get("assignees") or []]
        return self.record(cfg, ticket, issue, people)

    def assign_to_me(self, cfg, ticket):
        # PATCH replaces the whole list, so the owner ends up the only assignee
        self.api(cfg, self.issue_path(cfg, ticket), "PATCH", [("assignees[]", self.me(cfg))])

    def comment(self, cfg, ticket, text):
        self.api(cfg, self.issue_path(cfg, ticket) + "/comments", "POST", [("body", text)])

    def add_label(self, cfg, ticket, label):
        self.api(cfg, self.issue_path(cfg, ticket) + "/labels", "POST", [("labels[]", label)])

    def remove_label(self, cfg, ticket, label):
        try:
            self.api(cfg, self.issue_path(cfg, ticket) + f"/labels/{quote(label, safe='')}", "DELETE")
        except TrackerError as e:
            # a label that is already gone (it went between the read and the remove) is what was asked for
            if not (held.is_not_found(str(e)) or "label does not exist" in str(e).lower()):
                raise

    def close(self, cfg, ticket, status):
        self.api(cfg, self.issue_path(cfg, ticket), "PATCH", [("state", "closed"), ("state_reason", "completed")])

    def new_issue_path(self, repo):
        return f"repos/{repo}/issues"

    def labels_path(self, repo):
        return f"repos/{repo}/labels?per_page=100"

    def new_issue_body(self, cfg, issue):
        fields = [("title", issue["title"]), ("body", issue["body"])]
        fields += [("labels[]", label) for label in issue["labels"]]
        if issue["assign"]:
            fields.append(("assignees[]", self.me(cfg)))
        return fields


@register
class GitLab(Forge):
    name = "gitlab"
    tool = "glab"
    default_host = "gitlab.com"
    web_issues = "-/issues"

    def path_of(self, repo, number):
        return f"projects/{quote(repo, safe='')}/issues/{number}"

    def list_path(self, repo, key, value):
        key = "assignee_username" if key == "assignee" else key
        return (f"projects/{quote(repo, safe='')}/issues?state=opened&per_page=50"
                f"&{key}={quote(value)}")

    def backlog_path(self, repo, label, page):
        return (f"projects/{quote(repo, safe='')}/issues?state=opened&order_by=created_at&sort=desc&per_page=100&page={page}"
                + (f"&labels={quote(label)}" if label else ""))

    comments_route = "/notes?per_page=100"

    def author_of(self, issue):
        user = issue.get("author") or {}
        return user.get("username"), user.get("id")

    def body_of(self, issue):
        return issue.get("description")

    def comment_path(self, repo, number, comment_id):
        return f"projects/{quote(repo, safe='')}/issues/{number}/notes/{int(comment_id)}"

    def task(self, cfg, ticket):
        issue = self.api(cfg, self.issue_path(cfg, ticket))
        people = [a.get("username") for a in issue.get("assignees") or []]
        return self.record(cfg, ticket, issue, people)

    def assign_to_me(self, cfg, ticket):
        mine = (self.api(cfg, "user") or {}).get("id")
        if not mine:
            raise TrackerError("could not find your GitLab user id")
        self.api(cfg, self.issue_path(cfg, ticket), "PUT", [("assignee_ids[]", mine)])

    def comment(self, cfg, ticket, text):
        self.api(cfg, self.issue_path(cfg, ticket) + "/notes", "POST", [("body", text)])

    def add_label(self, cfg, ticket, label):
        self.api(cfg, self.issue_path(cfg, ticket), "PUT", [("add_labels", label)])

    def remove_label(self, cfg, ticket, label):
        self.api(cfg, self.issue_path(cfg, ticket), "PUT", [("remove_labels", label)])

    def close(self, cfg, ticket, status):
        self.api(cfg, self.issue_path(cfg, ticket), "PUT", [("state_event", "close")])

    def new_issue_path(self, repo):
        return f"projects/{quote(repo, safe='')}/issues"

    def labels_path(self, repo):
        return f"projects/{quote(repo, safe='')}/labels?per_page=100"

    def new_issue_body(self, cfg, issue):
        fields = [("title", issue["title"]), ("description", issue["body"])]
        if issue["labels"]:
            fields.append(("labels", ",".join(issue["labels"])))
        if issue["assign"]:
            mine = (self.api(cfg, "user") or {}).get("id")
            if not mine:
                raise TrackerError("could not find your GitLab user id")
            fields.append(("assignee_ids[]", mine))
        return fields


def _task_record(ticket, issue, people, body, comments, me, repo=None, check=None, author_of=None):
    """The task as Markdown for an agent. `check(kind, id, login, uid, text, ts) -> (shown, reason)` says
    whether a text may reach an agent (without it none may). The title and the description of an issue
    written by someone outside are held together; so is each outside comment. The record carries only
    references to what was held, never its text."""
    check = check or (lambda *a: (False, "unknown"))
    number = ticket.split("-", 1)[-1]
    login, uid = (author_of or (lambda i: ((i.get("user") or i.get("author") or {}).get("login")
                                           or (i.get("author") or {}).get("username"), None)))(issue)
    shown, _ = check("title+description", number, login, uid,
                     f"{issue.get('title') or ''}\n\n{body or ''}", issue.get("created_at"))
    title = issue.get("title", "") if shown else HELD_TITLE
    text = (body or "(empty)") if shown else f"[issue #{number} by {login}: held back, author not trusted]"
    refs = [] if shown else [{"repo": repo, "kind": "title+description", "id": number}]
    labels = [l["name"] if isinstance(l, dict) else l for l in issue.get("labels") or []]
    parts = [f"# {ticket} — {title}",
             f"State: {issue.get('state')} · Assignees: {', '.join(people) or 'none'}",
             "Labels: " + (", ".join(labels) or "none"),
             "## Description\n\n" + text]
    written = []
    for c in comments:
        if c.get("system"):
            continue
        who = (c.get("user") or c.get("author") or {}).get("login") or (c.get("author") or {}).get("username")
        cid = (c.get("author") or {}).get("id") if c.get("author") else (c.get("user") or {}).get("id")
        ok, _ = check("comment", c.get("id"), who, cid, c.get("body") or "", c.get("created_at"))
        if ok:
            written.append(f"**{who}**:\n{c.get('body', '')}")
        else:
            refs.append({"repo": repo, "kind": "comment", "id": c.get("id")})
            written.append(f"> [comment by {who} held back: author not trusted]")
    if written:
        parts.append("## Comments\n\n" + "\n\n".join(written))
    return {"summary": title, "status": issue.get("state", ""),
            "assigned_to_me": me in people, "assignee": ", ".join(people) or None,
            "issue_held": not shown, "held": refs,
            "markdown": "\n\n".join(parts) + "\n"}
