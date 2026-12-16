"""Post `recheck` on a job's test-only merge request(s). Ported from bin/recheck.sh.

After a new patchset is pushed for any repo of a job, the job's test-only MR
(the never-merge repos) must be re-run against it or its Zuul results go
stale. One `recheck` comment per recorded MR, labeled bot-generated. A dedup
window (300 s, RECHECK_DEDUP_WINDOW) keeps a multi-repo submit batch to one.
"""
import os
import time

from factory.core import config, paths, proc
from factory.core.jsonio import read_json
from factory.errors import FactoryError

MESSAGE = ("recheck\n\n(bot-generated, posted by the software-factory agent on behalf of the owner — "
           "re-running against a new patchset of a dependency MR, per the factory's recheck "
           "pre-authorization.)")


def recorded_mrs(state, never_merge):
    """(project, number) for each test-only repo that has a GitLab MR link."""
    found = []
    for repo in state.get("repos") or []:
        if repo.get("name", "").split("~")[0] not in never_merge:
            continue
        url = (repo.get("mr") or {}).get("web_url")
        if not url or "/-/merge_requests/" not in url:
            continue
        project = url.split("/-/merge_requests/")[0]
        project = project.split("://", 1)[-1].split("/", 1)[-1]
        found.append((project, url.rsplit("/", 1)[-1]))
    return found


def run(ticket, approved, say, warn):
    """Returns the exit code."""
    if "/" in ticket or ".." in ticket:  # the stamp is rewritten: never accept an escape
        raise FactoryError(f"recheck: invalid ticket: {ticket}")
    sf = paths.state_file(ticket)
    if not sf.is_file():
        raise FactoryError(f"recheck: no job {ticket}")
    mode = config.get("policy.recheck_comment", "ask")
    if mode == "never":
        say("recheck: policy is never — not posting")
        return 0
    if mode != "auto" and not approved:
        say("recheck: waiting for your approval (policy is ask)")
        return 0
    window = int(os.environ.get("RECHECK_DEDUP_WINDOW", 300))
    stamp = paths.job_dir(ticket) / ".recheck-stamp"
    now = int(time.time())
    if stamp.is_file() and now - int(stamp.read_text().strip() or 0) < window:
        say(f"recheck: posted within the last {window}s — skipping (batch dedup)")
        return 0
    if config.get("ci.type", "zuul") != "zuul":
        say("recheck: CI is not zuul — nothing to do")
        return 0
    mrs = recorded_mrs(read_json(sf, {}), config.repo_names("never-merge"))
    if not mrs:
        say(f"recheck: no test-only MR recorded for {ticket} — nothing to do")
        return 0
    posted = 0
    for project, number in mrs:
        p = proc.run(["glab", "mr", "note", number, "--repo", project, "--message", MESSAGE])
        if p.returncode == 0:
            say(f"recheck: posted on {project} !{number}")
            posted += 1
        else:
            warn(f"recheck: glab mr note failed for {project} !{number} (continuing)")
    if posted:  # stamp only when something was posted, so a failed attempt retries
        stamp.write_text(f"{now}\n")
    if approved and posted < len(mrs):  # an approved comment that was not posted must show as failed
        warn(f"recheck: posted {posted} of {len(mrs)}")
        return 1
    return 0
