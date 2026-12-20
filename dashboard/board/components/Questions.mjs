// The refinement questions of a job: answer them and the job resumes.
import {html, useState, createStore, useStore} from "/ui/lib.mjs";

export const questionsView = createStore({job: null});

export function Questions() {
  const {job} = useStore(questionsView);
  const [answers, setAnswers] = useState({}), [msg, setMsg] = useState({text: "", err: false});
  if (!job) return null;
  const save = async () => {
    setMsg({text: "saving…", err: false});
    let r;
    try { r = await fetch("/api/answers/" + job.ticket, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({answers})}); }
    catch (e) { setMsg({text: "could not reach the board", err: true}); return; }
    if (!r.ok) { setMsg({text: (await r.text()).replace(/^"|"$/g, ""), err: true}); return; }
    setMsg({text: "saved — job resumed", err: false}); window.closeModal(); window.refresh();
  };
  return html`<div id="questions">
    ${(job.questions || []).map((q, i) => { const id = q.id ?? i; return html`<div class="q" key=${id}><div class="qt">${i + 1}. ${q.question}</div>
      ${q.why ? html`<div class="qw">${q.why}</div>` : null}
      ${q.options?.length ? html`<div class="qw">options: ${q.options.join(" / ")}</div>` : null}
      <textarea placeholder="your answer" value=${answers[id] ?? ""} onInput=${e => setAnswers(a => ({...a, [id]: e.target.value}))}></textarea></div>`; })}
    <button onClick=${save}>Save answers & resume</button>
    <div class=${"msg" + (msg.err ? " err" : "")} id=${"msg-" + job.ticket}>${msg.text}</div>
  </div>`;
}
