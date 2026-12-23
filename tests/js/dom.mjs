// A small DOM, enough for Preact to render into and for a test to click, type and look.
// Not a browser: no layout, no CSS, no focus rings. It supports what the pages' components use.
const TEXT = 3, ELEMENT = 1;
const BOOL = new Set(["hidden", "disabled", "required", "checked", "selected", "readonly"]);
const ATTR = {className: "class", htmlFor: "for", readOnly: "readonly"};
const REFLECT = ["id", "className", "hidden", "disabled", "title", "type", "placeholder", "required", "min", "pattern", "name", "htmlFor",
  "role", "autocomplete", "href", "src", "readOnly"];

class Node {
  constructor(doc) { this.ownerDocument = doc; this.parentNode = null; this.childNodes = []; this.listeners = {}; }
  get firstChild() { return this.childNodes[0] || null; }
  get nextSibling() { const p = this.parentNode; return p ? p.childNodes[p.childNodes.indexOf(this) + 1] || null : null; }
  appendChild(n) { return this.insertBefore(n, null); }
  insertBefore(n, ref) {
    if (n.parentNode) n.parentNode.childNodes.splice(n.parentNode.childNodes.indexOf(n), 1);
    const at = ref ? this.childNodes.indexOf(ref) : this.childNodes.length;
    this.childNodes.splice(at < 0 ? this.childNodes.length : at, 0, n);
    n.parentNode = this;
    return n;
  }
  removeChild(n) { this.childNodes.splice(this.childNodes.indexOf(n), 1); n.parentNode = null; return n; }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  addEventListener(type, fn, capture) { (this.listeners[type] ||= []).push({fn, capture: !!capture}); }
  removeEventListener(type, fn, capture) {
    this.listeners[type] = (this.listeners[type] || []).filter(l => !(l.fn === fn && l.capture === !!capture));
  }
  dispatchEvent(ev) {
    ev.target = ev.target || this;
    const path = [];
    for (let n = this; n; n = n.parentNode) path.push(n);   // the target, its parents, up to the document
    const fire = (n, capture) => {
      ev.currentTarget = n;
      for (const l of (n.listeners[ev.type] || []).slice()) if (l.capture === capture) l.fn.call(n, ev);
    };
    for (const n of path.slice(1).reverse()) { if (!ev.stopped) fire(n, true); }   // capture, top down
    if (!ev.stopped) { fire(this, true); fire(this, false); }                      // at the target
    if (ev.bubbles) for (const n of path.slice(1)) { if (!ev.stopped) fire(n, false); }   // bubble, bottom up
    return !ev.defaultPrevented;
  }
  get textContent() { return this.nodeType === TEXT ? this.data : this.childNodes.map(c => c.textContent).join(""); }
  set textContent(v) { for (const c of this.childNodes.slice()) this.removeChild(c); if (v !== "" && v != null) this.appendChild(this.ownerDocument.createTextNode(String(v))); }
}

class Text extends Node {
  constructor(doc, data) { super(doc); this.data = data; this.nodeType = TEXT; }
}

export class Element extends Node {
  constructor(doc, ns, tag) {
    super(doc);
    this.nodeType = ELEMENT; this.namespaceURI = ns; this.localName = tag.toLowerCase(); this.tagName = tag.toUpperCase();
    this.attrs = {}; this.style = {setProperty(k, v) { this[k] = v; }, removeProperty(k) { delete this[k]; }, cssText: ""};
    this._value = ""; this._checked = false;
  }
  get attributes() { return Object.entries(this.attrs).map(([name, value]) => ({name, value})); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  get value() { return this._value; }   set value(v) { this._value = v == null ? "" : String(v); }
  get checked() { return this._checked; } set checked(v) { this._checked = !!v; }
  get selected() { return this._selected || false; } set selected(v) { this._selected = !!v; }
  get innerHTML() { return this._html || ""; } set innerHTML(v) { this._html = String(v); this.textContent = ""; }
  get classList() {
    const el = this, list = () => (el.attrs.class || "").split(/\s+/).filter(Boolean);
    return {add: c => el.attrs.class = [...new Set([...list(), c])].join(" "), remove: c => el.attrs.class = list().filter(x => x !== c).join(" "), contains: c => list().includes(c)};
  }
  closest(sel) { for (let n = this; n && n.nodeType === ELEMENT; n = n.parentNode) if (n.matches(sel)) return n; return null; }
  focus() { this.ownerDocument.activeElement = this; }
  click() { this.dispatchEvent(new Event("click", {bubbles: true})); }
  // one compound selector: tag#id.class[attr="v"]:not(compound), several separated by commas
  matches(sel) {
    return sel.split(/,(?![^(]*\))/).some(part => {
      const m = part.trim().match(/^([a-z0-9]*)(#[\w-]+)?((?:\.[\w-]+)*)(?:\[([\w-]+)(?:="?([^"\]]*)"?)?\])?(?::not\((.+)\))?$/i);
      if (!m) return false;
      const [, tag, id, cls, attr, val, not] = m;
      if (tag && this.localName !== tag.toLowerCase()) return false;
      if (id && this.attrs.id !== id.slice(1)) return false;
      if (cls && !cls.slice(1).split(".").every(c => (this.attrs.class || "").split(/\s+/).includes(c))) return false;
      if (attr && !(attr in this.attrs && (val === undefined || this.attrs[attr] === val))) return false;
      return !not || !this.matches(not);
    });
  }
  // "a b c": an element matching c that has an ancestor matching b that has an ancestor matching a
  matchesPath(parts) {
    if (!this.matches(parts[parts.length - 1])) return false;
    let need = parts.length - 2;
    for (let n = this.parentNode; n && need >= 0; n = n.parentNode) if (n.nodeType === ELEMENT && n.matches(parts[need])) need--;
    return need < 0;
  }
  querySelectorAll(sel) {
    const alternatives = sel.split(/,(?![^(]*\))/).map(a => a.trim().split(/\s+(?![^(]*\))/));
    const found = [];
    const walk = n => { for (const c of n.childNodes) if (c.nodeType === ELEMENT) { if (alternatives.some(p => c.matchesPath(p))) found.push(c); walk(c); } };
    walk(this);
    return found;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
for (const prop of REFLECT) {
  const attr = ATTR[prop] || prop, bool = BOOL.has(prop.toLowerCase());
  Object.defineProperty(Element.prototype, prop, {
    get() { return bool ? attr in this.attrs : (this.attrs[attr] ?? ""); },
    set(v) { if (bool) { if (v) this.attrs[attr] = ""; else delete this.attrs[attr]; } else this.attrs[attr] = String(v); }});
}

export class Event {
  constructor(type, init = {}) { this.type = type; this.bubbles = !!init.bubbles; this.defaultPrevented = false; Object.assign(this, init); }
  preventDefault() { this.defaultPrevented = true; }
  stopPropagation() { this.stopped = true; }
}

class Document extends Node {
  constructor() {
    super(null);
    this.ownerDocument = this; this.nodeType = 9; this.activeElement = null;
    this.body = new Element(this, "http://www.w3.org/1999/xhtml", "body");
    this.appendChild(this.body);
  }
  createElementNS(ns, tag) { return new Element(this, ns, tag); }
  createElement(tag) { return new Element(this, "http://www.w3.org/1999/xhtml", tag); }
  createTextNode(data) { return new Text(this, String(data)); }
  getElementById(id) { return this.body.querySelector("#" + id); }
  querySelectorAll(sel) { return this.body.querySelectorAll(sel); }
  querySelector(sel) { return this.body.querySelector(sel); }
}

// install the globals a page expects and return the document
export function installDom() {
  const document = new Document();
  const store = new Map([["factory.key", "test-key"]]);   // the page tests run unlocked: the owner has pasted the key
  Object.assign(globalThis, {document, window: globalThis, Node, Event, Element, innerWidth: 1000, innerHeight: 800,
    localStorage: {getItem: k => store.has(k) ? store.get(k) : null, setItem: (k, v) => store.set(k, String(v)), removeItem: k => store.delete(k)},
    requestAnimationFrame: cb => setTimeout(cb, 0), cancelAnimationFrame: id => clearTimeout(id)});
  return document;
}

// wait for Preact's batched renders and effects
export async function settle() {
  for (let i = 0; i < 3; i++) await new Promise(r => setTimeout(r, 15));
}

// type into an input / pick in a select / tick a checkbox the way a person would
export async function type(el, value) { el.value = value; el.dispatchEvent(new Event("input", {bubbles: true})); await settle(); }
export async function pick(el, value) { el.value = value; el.dispatchEvent(new Event("change", {bubbles: true})); await settle(); }
export async function tick(el, on) { el.checked = on; el.dispatchEvent(new Event("change", {bubbles: true})); await settle(); }
export async function click(el) { el.click(); await settle(); }
