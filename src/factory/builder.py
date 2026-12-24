"""New work: build each scoped repo, check, review, then submit.

The agents only edit files (builder) or read (reviewer). Worktrees, checks,
commits and merge requests are done here. `ctx` supplies the agent and
progress callbacks, so this module knows nothing about profiles.
"""
import json
import os
import re
import subprocess
from pathlib import Path

from factory import config
from factory import fixer
from factory import incidents
from factory import pack
from factory.core import paths, worktrees
from factory.core import submit as submit_core
from factory.errors import FactoryError

ENGINE = Path(__file__).resolve().parents[2]
BLOCK = re.compile(r"```factory\s*\n(.*?)\n```", re.S)
REVIEW_ROUNDS = 2


def verdict_of(text):
    match = BLOCK.search(text)
    try:
        data = json.loads(match.group(1))
        return data if isinstance(data, dict) else {}
    except (AttributeError, ValueError):
        return {}


def script(job, name, *args):
    env = dict(os.environ, JOBS_DIR=str(job.parent))
    r = subprocess.run([str(ENGINE / "bin" / name), *args], env=env,
                       capture_output=True, text=True, timeout=1800)
    if r.returncode != 0:
        raise fixer.FixError(f"{name} failed: {(r.stderr or r.stdout).strip()[-600:]}")
    return r.stdout


def submit_mr(job, repo, title, description_file, depends_flags):
    """Open the merge request (factory submit); returns its output."""
    urls = [depends_flags[i + 1] for i in range(0, len(depends_flags), 2)]
    said = []
    try:
        with paths.use_jobs_dir(job.parent):
            submit_core.run(job.name, repo, title, description_file, urls, said.append, said.append)
    except FactoryError as e:
        raise fixer.FixError(f"submit.sh failed: {str(e).strip()[-600:]}")
    return "\n".join(said)


def read_state(job):
    return json.loads((job / "state.json").read_text())


def scoped(cfg, job):
    """Scoped repos in the order the spec gave (dependency order), with
    never-merge test repos last."""
    flags = {r["name"]: r["flags"] for r in cfg["repos"]}
    names = [r["name"] for r in read_state(job).get("repos", [])]
    return sorted(names, key=lambda n: "never-merge" in flags.get(n, []))


def spec_age_note(worktree, base, recorded, repo):
    """Compare the commit the spec was written against with the one the worktree really starts from (the
    merge base of its HEAD and the default branch, not the clone's branch as it is now). Returns a
    sentence when they differ, else None. Any failure of the comparison gives None."""
    try:
        if not recorded:
            return None
        start = None
        for ref in (base, f"upstream/{base}", f"origin/{base}"):
            if fixer.git(worktree, "rev-parse", "--verify", "--quiet", ref + "^{commit}", check=False):
                start = fixer.git(worktree, "merge-base", "HEAD", ref)
                break
        if not start or start == recorded:
            return None
        if subprocess.run(["git", "-C", str(worktree), "merge-base", "--is-ancestor", recorded, start],
                          capture_output=True, timeout=60).returncode == 0:
            kind = "newer"
        else:
            kind = "different"
        return (f"{repo}: the build starts from a {kind} commit than the spec was written against "
                f"(spec {recorded[:10]}, build {start[:10]})")
    except Exception:
        return None


def prepare_worktree(cfg, job, repo, memory, save, note=None):
    """A fresh factory branch at the default branch, or the one we left."""
    try:
        worktrees.create(job.name, repo)
    except FactoryError as e:
        raise fixer.FixError(f"worktree.sh failed: {e}")
    worktree = job / "worktrees" / repo
    entry = next((r for r in cfg["repos"] if r["name"] == repo), {})
    base = entry.get("default_branch", "main")
    if note:
        recorded = memory.get("written_against")
        said = spec_age_note(worktree, base, recorded.get(repo) if isinstance(recorded, dict) else None, repo)
        if said:
            note(said)
    branch = fixer.git(worktree, "branch", "--show-current")
    prefix = cfg["prefixes"]["branch"]
    if branch in ("", base, "main", "master") or (prefix and not branch.startswith(prefix)):
        raise fixer.FixError(f"{repo}: '{branch}' is not a factory branch")
    # a repo configured as a fork must have its upstream remote; your own repository has none
    if entry.get("upstream") and subprocess.run(
            ["git", "-C", str(worktree), "remote", "get-url", "upstream"], capture_output=True).returncode != 0:
        raise fixer.FixError(f"{repo} is a fork but has no upstream remote: add it "
                             f"(git remote add upstream {entry['upstream']}) or run the clone step again")
    mine = memory.setdefault("built", {}).get(repo)
    if mine and fixer.git(worktree, "rev-parse", "HEAD") == mine \
            and not fixer.git(worktree, "status", "--porcelain"):
        return worktree, base, True
    if memory.get("editing") == repo:  # our own interrupted edit
        fixer.git(worktree, "reset", "--hard")
        fixer.git(worktree, "clean", "-fd")
    if fixer.git(worktree, "status", "--porcelain") \
            or fixer.git(worktree, "rev-list", "--count", f"{base}..HEAD") != "0":
        raise fixer.FixError(f"{repo} already has work on {branch} that the factory "
                             "did not make; not touching it")
    return worktree, base, False


def edit_and_commit(cfg, job, repo, instructions, ctx, memory, save, amend):
    worktree = job / "worktrees" / repo
    memory["editing"] = repo
    save()
    summary = fixer.edit(cfg, job, repo, worktree, instructions, ctx.builder,
                         lambda step: ctx.progress(f"{repo}: {step}"))
    meta = verdict_of(summary)
    if amend:
        fixer.git(worktree, "commit", "--amend", "--no-edit")
    else:
        title = str(meta.get("title") or f"{job.name}: {read_state(job).get('summary', '')}")
        title = " ".join(title.split())[:100]
        body = str(meta.get("description") or BLOCK.sub("", summary)).strip()
        message = (f"{title}\n\n{body}\n\nRelated-Issue: {job.name}\n"
                   "Assisted-by: software-factory")
        fixer.git(worktree, "commit", "-m", message)
        (job / f"mr-{repo}-title.txt").write_text(title + "\n")
        (job / f"mr-{repo}-description.md").write_text(
            f"{body}\n\nRelated-Issue: {job.name}\n\n_(built by software-factory)_\n")
    memory.pop("editing", None)
    memory.setdefault("built", {})[repo] = fixer.git(worktree, "rev-parse", "HEAD")
    save()


def diffs(cfg, job):
    out = []
    for repo in scoped(cfg, job):
        worktree = job / "worktrees" / repo
        entry = next((r for r in cfg["repos"] if r["name"] == repo), {})
        base = entry.get("default_branch", "main")
        diff = fixer.git(worktree, "diff", f"{base}...HEAD")
        out.append(f"## {repo}\n\n```diff\n{diff[:40000]}\n```")
    return "\n\n".join(out)


def findings_of(verdict, repos):
    """What the reviewer wants changed: ({repo: instructions}, [entries no repository of the job matches]).

    The repository is read from "repo" or "repository", with or without its owner. An entry that names none
    belongs to the job's only repository; with several, or with a name the job does not have, nobody can tell."""
    found, lost = {}, []
    fixes = verdict.get("fixes")
    for f in fixes if isinstance(fixes, list) else []:
        if not isinstance(f, dict) or not str(f.get("instructions") or "").strip():
            continue
        text = str(f["instructions"]).strip()
        name = str(f.get("repo") or f.get("repository") or "").strip()
        repo = next((r for r in repos if r in (name, name.rsplit("/", 1)[-1])), None)
        if not name and len(repos) == 1:
            repo = repos[0]
        if repo:
            found[repo] = f"{found[repo]}\n\n{text}" if repo in found else text
        else:
            lost.append((name or "no repository named", text))
    return found, lost


def review(cfg, job, ctx, number):
    """Fresh-eyes review. Returns (approved, report, findings by repo, findings that match no repo)."""
    ctx.progress(f"reviewer is reading the changes (round {number})")
    parts = [pack.prompt("review", cfg),
             f"Job {job.name}. Your working directory is its folder."]
    rules = config.config_path().with_name("project.md")
    if rules.is_file():
        parts.append("## Project rules\n\n" + rules.read_text())
    parts.append("## Spec\n\n" + (job / "spec.md").read_text())
    parts.append("# Changes\n\n" + diffs(cfg, job))
    text = ctx.reviewer("\n\n".join(parts))
    verdict = verdict_of(text)
    if "approved" not in verdict:
        raise fixer.FixError("the reviewer did not return its verdict block")
    report = BLOCK.sub("", text).strip()
    (job / "reviews").mkdir(exist_ok=True)
    existing = len(list((job / "reviews").glob("review-*.md")))
    findings, lost = findings_of(verdict, scoped(cfg, job))
    if lost:  # the block is not in the report: keep what no builder will get where the owner can read it
        report += "\n\n## Not passed to a builder: no repository of this job matches\n\n" + "\n".join(
            f"- **{name}**: {text}" for name, text in lost)
    (job / "reviews" / f"review-{existing + 1}.md").write_text(report + "\n")
    if findings or not verdict["approved"]:
        incidents.record_for_job(job, "build", "review-findings",
                                 "\n".join(f"{r}: {t}" for r, t in findings.items()) or report,
                                 step=f"review-{existing + 1}")
    return bool(verdict["approved"]), report, findings, lost


def build(cfg, job, ctx, memory, save):
    """Build and review every scoped repo. Returns {repo: commit sha}."""
    repos = scoped(cfg, job)
    if not repos or not (job / "spec.md").is_file():
        raise fixer.FixError("no spec or no repositories in scope")
    ctx.phase("build", "building the approved spec")
    for repo in repos:
        ctx.progress(f"{repo}: preparing the worktree")
        _, _, done = prepare_worktree(cfg, job, repo, memory, save, ctx.progress)
        if done:
            continue
        others = ", ".join(r for r in repos if r != repo) or "none"
        edit_and_commit(cfg, job, repo,
                        f"Implement the part of the spec that belongs to {repo}. "
                        f"Other repositories in this job: {others}.",
                        ctx, memory, save, amend=False)
    ctx.phase("review", "changes built and checked")
    for number in range(1, REVIEW_ROUNDS + 2):
        approved, report, wanted, lost = review(cfg, job, ctx, number)
        if approved:
            return {repo: memory["built"][repo] for repo in repos}
        if number > REVIEW_ROUNDS or not wanted:
            why = f" after {number} rounds" if number > REVIEW_ROUNDS else (
                ", and its findings name no repository of this job (" + ", ".join(n for n, _ in lost) + ")" if lost
                else ", and the reviewer gave no instructions for the builder")
            raise fixer.FixError(f"the review did not pass{why}; see reviews/ under 'chat':\n"
                                 + report[:800])
        if lost:
            ctx.progress("some review findings name no repository of this job ("
                         + ", ".join(n for n, _ in lost) + "): see reviews/ under 'chat'")
        for repo, text in wanted.items():
            edit_and_commit(cfg, job, repo, "Address these review findings:\n\n" + text,
                            ctx, memory, save, amend=True)


def submit(cfg, job, commits, ctx):
    """Open a merge request per repo, exactly with the approved commits."""
    for repo, sha in commits.items():
        worktree = job / "worktrees" / repo
        if fixer.git(worktree, "rev-parse", "HEAD") != sha \
                or fixer.git(worktree, "status", "--porcelain"):
            raise fixer.FixError(f"{repo} changed since you approved it: not submitting")
    zuul = (cfg.get("ci") or {}).get("type") == "zuul"
    links = {}
    for repo in commits:
        entry = next((r for r in read_state(job)["repos"] if r["name"] == repo), {})
        if (entry.get("mr") or {}).get("number"):
            links[repo] = entry["mr"]["url"]  # submitted by an earlier attempt
            continue
        ctx.progress(f"{repo}: opening the merge request")
        title = (job / f"mr-{repo}-title.txt").read_text().strip()
        depends = [x for url in links.values() for x in ("--depends-on", url)] if zuul else []
        submit_mr(job, repo, title, str(job / f"mr-{repo}-description.md"), depends)
        entry = next((r for r in read_state(job)["repos"] if r["name"] == repo), {})
        url = (entry.get("mr") or {}).get("url")
        if not url:
            raise fixer.FixError(f"{repo}: submitted, but no merge request URL was returned")
        links[repo] = url
    ctx.phase("submitted", "merge requests open")
    return links
