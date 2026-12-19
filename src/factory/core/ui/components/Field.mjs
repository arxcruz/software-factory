// Form pieces shared by the pages. Each is a small function component: props in, markup out.
import {html} from "/ui/lib.mjs";

// a label, its input and an optional help line; `hidden` hides the whole row
export function Field({label, help, hidden, children}) {
  return html`<div hidden=${hidden}><label>${label}</label>${children}${help ? html`<div class="note">${help}</div>` : null}</div>`;
}

// a <select> over a list of values; "" shows as "(none)"
export function Choice({options, value, onChange, id}) {
  return html`<select id=${id} value=${value} onChange=${ev => onChange(ev.target.value)}>
    ${options.map(o => html`<option value=${o} selected=${o === value}>${o || "(none)"}</option>`)}</select>`;
}

// a text input that reports its value
export function Text({value, onChange, ...rest}) {
  return html`<input ...${rest} value=${value} onInput=${ev => onChange(ev.target.value)} />`;
}

// a checkbox with its text beside it
export function Check({checked, onChange, children, ...rest}) {
  return html`<label style="display:flex;gap:8px;align-items:center;margin:2px 0">
    <input type="checkbox" ...${rest} style="width:auto" checked=${checked} onChange=${ev => onChange(ev.target.checked)} />${children}</label>`;
}
