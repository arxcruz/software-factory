// The unlock banner, for a page whose POSTs need the key (`factory key` prints it).
// Mount <Lock/> once per page. While the page is locked the board still draws; every button that would
// change something is disabled with the hint, except the ones marked `data-readonly` (or inside such an element)
// and the banner's own. The key is never put in the page text or the console.
import {html, useState, useEffect, useStore, lockStore, unlock, LOCKED_HINT} from "/ui/lib.mjs";

const WANTED = new WeakMap();
const readonly = b => b.closest(".lock-banner") || b.closest("[data-readonly]");

// disable (or give back) the buttons that act; Preact redraws buttons, so this runs again while locked
export function syncButtons(locked) {
  for (const b of document.querySelectorAll("button")) {
    if (readonly(b)) continue;
    const mine = b.getAttribute("data-locked");
    if (locked) {
      if (mine === null) {
        b.setAttribute("data-locked", "1");
        b.setAttribute("data-title", b.title || "");
        // what the page wants for `disabled` while locked is kept here; the button itself stays disabled
        let wanted = !!b.disabled;
        b.disabled = true;
        WANTED.set(b, () => wanted);
        Object.defineProperty(b, "disabled", {configurable: true, get: () => true, set: v => { wanted = !!v; }});
      }
      b.title = LOCKED_HINT;
    } else if (mine !== null) {
      const wanted = WANTED.get(b);
      delete b.disabled;                         // back to the element's own property
      b.disabled = wanted ? wanted() : false;
      WANTED.delete(b);
      b.title = b.getAttribute("data-title") || "";
      b.removeAttribute("data-locked");
      b.removeAttribute("data-title");
    }
  }
}

export function Lock() {
  const {locked} = useStore(lockStore);
  const [typed, setTyped] = useState("");
  const [wrong, setWrong] = useState(false);
  useEffect(() => {
    syncButtons(locked);
    if (!locked) return undefined;
    const timer = setInterval(() => syncButtons(true), 500);
    if (timer && timer.unref) timer.unref();
    return () => clearInterval(timer);
  }, [locked]);
  const submit = async e => {
    if (e && e.preventDefault) e.preventDefault();
    let ok = false;
    try { ok = await unlock(typed); } catch { ok = false; }
    setWrong(!ok);
    if (ok) setTyped("");
  };
  if (!locked) return null;
  return html`<div class="lock-banner" id="lock-banner" role="alert">
    <span class="lock-text">${LOCKED_HINT}</span>
    <input id="lock-key" type="password" autocomplete="off" spellcheck="false" placeholder="key" value=${typed}
      onInput=${e => { setTyped(e.target.value); setWrong(false); }} onKeyDown=${e => { if (e.key === "Enter") submit(e); }} />
    <button id="lock-go" type="button" onClick=${submit}>Unlock</button>
    ${wrong ? html`<span class="lock-wrong">wrong key</span>` : null}
  </div>`;
}
