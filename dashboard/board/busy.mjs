// Every button shows it was pressed: it turns busy (spinner, disabled) until the requests it started have
// finished, so a click is never silent.
export function installBusy() {
  if (typeof window === "undefined" || typeof document === "undefined" || !window.fetch) return;   // not a browser (tests)
  const native = window.fetch.bind(window);
  let press = null;
  const release = p => { p.btn.disabled = false; p.btn.classList.remove("busy"); };
  document.addEventListener("click", e => {
    const b = e.target.closest ? e.target.closest("button") : null;
    if (!b || b.disabled) return;
    press = {btn: b, t: Date.now(), n: 0, timer: null};
    const p = press;
    b.classList.add("busy");
    p.timer = setTimeout(() => { if (!p.n) release(p); }, 700);
  }, true);
  window.fetch = (...args) => {
    const req = native(...args);
    const p = press;
    if (!p || Date.now() - p.t > 5000 || !p.btn.isConnected) return req;
    p.n++; p.btn.disabled = true; p.btn.classList.add("busy"); clearTimeout(p.timer);
    const done = () => { if (--p.n === 0) p.timer = setTimeout(() => release(p), 350); };
    req.then(done, done);
    return req;
  };
}
