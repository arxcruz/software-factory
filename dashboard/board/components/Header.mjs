// The board's top bar: the refresh buttons, the shortcuts to the windows, the default agent profile.
// The windows themselves are views of the Modal; this opens them through `window` (the board's actions).
import {html, useState, useEffect, useRef, api, createStore, useStore, postJSON} from "/ui/lib.mjs";
import {flash, showError} from "/ui/components/Toasts.mjs";
import {boardState, setFilter, setSearch} from "/board/components/Board.mjs";
import {FILTERS, counts} from "/board/cards.mjs";

// what the page fetched last: filled by app.mjs after each poll
export const header = createStore({refresh: {}, lessonsPending: 0, profiles: {allowed: []}});

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const clock = at => new Date(at).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});

// "refreshing…" while the board looks at its tasks, then when it last did and how many tasks wait
export function refreshText(r) {
  if (r.running) return "refreshing…";
  if (!r.at) return "";
  return "refreshed " + clock(r.at) + (r.waiting === null || r.waiting === undefined ? "" : " · " + r.waiting + " waiting");
}

// what a manual refresh answered, as one line (and whether it was a problem)
export function refreshSummary(j) {
  const said = [`${plural(j.checked, "job")} with an open merge request checked`,
    j.waiting === null ? "waiting tasks: could not read" : plural(j.waiting, "waiting task")];
  return (j.errors || []).length ? {text: said.join(" · ") + "\n" + j.errors.join("\n"), bad: true} : {text: said.join(" · "), bad: false};
}

const call = name => window[name] && window[name]();

export function Header() {
  const {refresh, lessonsPending, profiles} = useStore(header);
  const [busy, setBusy] = useState("");          // "status" or "repos" while one of those runs
  const board = useStore(boardState);
  const seen = useRef(null);
  const n = counts(board.jobs, board.decisions);

  // an error from a refresh nobody clicked shows once, as a toast
  useEffect(() => {
    if (refresh.running || !refresh.at || refresh.at === seen.current) return;
    seen.current = refresh.at;
    if (refresh.by === "timer" && (refresh.errors || []).length) showError("refresh: " + refresh.errors.join("\n"));
  }, [refresh]);

  const refreshStatus = async () => {
    setBusy("status");
    try {
      const j = await (await postJSON("/api/refresh")).json();
      if (j.status === "already running") flash("a refresh is already running");
      else { const s = refreshSummary(j); flash(s.text, s.bad); }
    } catch (err) { showError("refresh failed: " + err); }
    setBusy(""); call("refresh");
  };
  const refreshRepos = async () => {
    setBusy("repos");
    try {
      const j = await (await postJSON("/api/update-repos")).json();
      flash((j.output || "repos are up to date").trim(), !j.ok);
    } catch (err) { showError("update failed: " + err); }
    setBusy(""); call("refresh");
  };
  const setProfile = async e => {
    try { await api("/api/default-profile", {profile: e.target.value}); }
    catch (err) { showError(err.message || "could not switch"); }
  };

  return html`<div class="head">
    <h1>software-factory</h1>
    <button id="refresh" disabled=${busy === "status"} title="Run bin/check.sh on jobs with submitted MRs" onClick=${refreshStatus}>${busy === "status" ? "refreshing…" : "refresh status"}</button>
    <span id="refresh-state" class="note">${refreshText(refresh)}</span>
    <button id="update-repos" disabled=${busy === "repos"} title="Fetch remotes, rebase main branches and job worktrees (factory sync)" onClick=${refreshRepos}>${busy === "repos" ? "refreshing repos…" : "refresh repos"}</button>
    <button id="new-issue-btn" data-readonly="1" title="Open a new issue in the tracker: an agent checks it against the repositories and asks you a few questions first" onClick=${() => call("viewNewIssue")}>new issue</button>
    <button id="project-chat" data-readonly="1" title="Ask about the whole project: standup, factory problems" onClick=${() => window.viewOutput(".project")}>project chat</button>
    <button id="agents-btn" data-readonly="1" title="The agents the factory runs, and the ones your pack adds" onClick=${() => call("viewAgents")}>agents</button>
    <button id="lessons-btn" data-readonly="1" title="What the factory proposes to learn from its mistakes" onClick=${() => call("viewLessons")}>lessons<span id="lessons-n">${lessonsPending ? html` <span class="pill warn">${lessonsPending}</span>` : ""}</span></button>
    <button id="build-rca-btn" data-readonly="1" title="Root-cause a CI build from its link, no ticket needed" onClick=${() => call("viewBuildRcas")}>RCA build</button>
    <span id="default-profile">${(profiles.allowed || []).length < 2 ? "" : html`default profile <select onChange=${setProfile}>${profiles.allowed.map(n =>
      html`<option value=${n} selected=${n === profiles.default}>${n}</option>`)}</select>`}</span>
    <input type="search" id="board-search" data-readonly="1" placeholder="search cards" aria-label="Search cards by ticket or title"
        value=${board.search || ""} onInput=${e => setSearch(e.target.value)} onKeyDown=${e => { if (e.key === "Escape") setSearch(""); }} />
    ${Object.entries(FILTERS).map(([key, label]) => html`<button data-readonly="1" class=${"filter" + (board.filter[key] ? " on" : "") + (key === "failing" && n[key] ? " crit" : "")} id=${"filter-" + key}
        title=${"Dim the cards that are not " + label} aria-pressed=${!!board.filter[key]} onClick=${() => setFilter(key, !board.filter[key])}>${label} (${n[key]})</button>`)}
    <button id="check-all" title="Check every job that has a merge request" onClick=${() => call("requestCheckAll")}>check all</button>
  </div>`;
}
