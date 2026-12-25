/** Just enough of a document for React to mount the page once in a test and to draw it again as the state changes. It lays nothing out and draws nothing: it
 * is there to see what one mounted tree does, which tests that draw each state afresh cannot. */
type Listener = (e: unknown) => void;

class MiniNode {
  parentNode: MiniElement | null = null;
  childNodes: MiniNode[] = [];
  listeners = new Map<string, Set<Listener>>();
  constructor(readonly nodeType: number, readonly nodeName: string, public ownerDocument: MiniDocument | null) {}
  get firstChild() { return this.childNodes[0] ?? null; }
  get lastChild() { return this.childNodes[this.childNodes.length - 1] ?? null; }
  get nextSibling(): MiniNode | null { const l = this.parentNode?.childNodes ?? []; return l[l.indexOf(this) + 1] ?? null; }
  get previousSibling(): MiniNode | null { const l = this.parentNode?.childNodes ?? []; return l[l.indexOf(this) - 1] ?? null; }
  get isConnected(): boolean { let n: MiniNode | null = this; while (n && n.nodeType !== 9) n = n.parentNode; return !!n; } // eslint-disable-line @typescript-eslint/no-this-alias
  get parentElement() { return this.parentNode; }
  appendChild(c: MiniNode) { return this.insertBefore(c, null); }
  insertBefore(c: MiniNode, before: MiniNode | null) {
    c.parentNode?.removeChild(c);
    const i = before ? this.childNodes.indexOf(before) : -1;
    if (i < 0) this.childNodes.push(c); else this.childNodes.splice(i, 0, c);
    c.parentNode = this as unknown as MiniElement;
    return c;
  }
  removeChild(c: MiniNode) { this.childNodes = this.childNodes.filter((x) => x !== c); c.parentNode = null; return c; }
  remove() { this.parentNode?.removeChild(this); }
  contains(n: MiniNode | null): boolean { return !!n && (n === this || this.childNodes.some((c) => c.contains(n))); }
  get textContent(): string { return this.childNodes.map((c) => c.textContent).join(""); }
  set textContent(t: string) { for (const c of [...this.childNodes]) this.removeChild(c); if (t) this.appendChild(new MiniText(t, this.ownerDocument)); }
  addEventListener(k: string, f: Listener) { (this.listeners.get(k) ?? this.listeners.set(k, new Set()).get(k)!).add(f); }
  removeEventListener(k: string, f: Listener) { this.listeners.get(k)?.delete(f); }
  dispatchEvent() { return true; }
  getRootNode() { return this.ownerDocument; }
}
class MiniText extends MiniNode {
  constructor(public data: string, doc: MiniDocument | null) { super(3, "#text", doc); }
  get nodeValue() { return this.data; }
  set nodeValue(v: string) { this.data = v; }
  get textContent() { return this.data; }
  set textContent(v: string) { this.data = v; }
}
class MiniElement extends MiniNode {
  attributes = new Map<string, string>();
  style: Record<string, unknown> = { setProperty: () => undefined, removeProperty: () => undefined };
  scrollTop = 0; scrollLeft = 0; clientWidth = 900; clientHeight = 200; offsetWidth = 200; offsetHeight = 100; scrollWidth = 0; scrollHeight = 0;
  value = ""; checked = false; open = false; tabIndex = 0;
  classList = { add: () => undefined, remove: () => undefined, toggle: () => false, contains: () => false };
  dataset: Record<string, string> = {};
  constructor(readonly tagName: string, readonly namespaceURI: string, doc: MiniDocument) { super(1, tagName, doc); }
  get localName() { return this.tagName.toLowerCase(); }
  get children() { return this.childNodes.filter((c) => c.nodeType === 1); }
  get offsetParent() { return this.parentNode; }
  setAttribute(k: string, v: string) { this.attributes.set(k, String(v)); }
  setAttributeNS(_: string, k: string, v: string) { this.setAttribute(k, v); }
  getAttribute(k: string) { return this.attributes.get(k) ?? null; }
  hasAttribute(k: string) { return this.attributes.has(k); }
  removeAttribute(k: string) { this.attributes.delete(k); }
  getBoundingClientRect() { return { left: 0, top: 0, right: 900, bottom: 200, width: 900, height: 200, x: 0, y: 0 }; }
  querySelector() { return null; }
  querySelectorAll() { return []; }
  closest() { return null; }
  matches() { return false; }
  focus() { this.ownerDocument!.activeElement = this; }
  blur() { this.ownerDocument!.activeElement = this.ownerDocument!.body; }
  scrollIntoView() {}
  setPointerCapture() {}
  getContext() { return null; }
  /** every element with this attribute, in order */
  having(k: string, v?: string): MiniElement[] {
    const own = this.attributes.has(k) && (v === undefined || this.attributes.get(k) === v) ? [this as MiniElement] : [];
    return [...own, ...this.childNodes.flatMap((c) => (c instanceof MiniElement ? c.having(k, v) : []))];
  }
}
class MiniDocument extends MiniNode {
  documentElement: MiniElement; body: MiniElement; head: MiniElement; activeElement: MiniElement; hidden = false; visibilityState = "visible"; defaultView: unknown = null;
  constructor() {
    super(9, "#document", null);
    const mk = (t: string) => new MiniElement(t, "http://www.w3.org/1999/xhtml", this);
    this.documentElement = mk("HTML"); this.head = mk("HEAD"); this.body = mk("BODY");
    this.appendChild(this.documentElement); this.documentElement.appendChild(this.head); this.documentElement.appendChild(this.body);
    this.activeElement = this.body;
  }
  createElement(t: string) { return new MiniElement(t.toUpperCase(), "http://www.w3.org/1999/xhtml", this); }
  createElementNS(ns: string, t: string) { return new MiniElement(t, ns, this); }
  createTextNode(t: string) { return new MiniText(t, this); }
  createComment(t: string) { const c = new MiniText(t, this); Object.defineProperty(c, "nodeType", { value: 8 }); Object.defineProperty(c, "textContent", { value: "" }); return c; }
  querySelector() { return null; }
  querySelectorAll() { return []; }
  getElementById() { return null; }
}
export type { MiniElement };

/** Puts the stand-in where the page looks for it; `stub` is vi.stubGlobal. */
export function installDom(stub: (name: string, value: unknown) => void, w = 1440, h = 900): MiniDocument {
  const doc = new MiniDocument();
  const listeners = { addEventListener: () => undefined, removeEventListener: () => undefined, dispatchEvent: () => true };
  const store = new Map<string, string>();
  const storage = { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v), removeItem: (k: string) => void store.delete(k) };
  const win: Record<string, unknown> = {
    ...listeners, document: doc, innerWidth: w, innerHeight: h, devicePixelRatio: 1, location: { href: "http://127.0.0.1/", protocol: "http:", reload: () => undefined }, navigator: { userAgent: "test", platform: "MacIntel", clipboard: {} }, confirm: () => true, open: () => null,
    getComputedStyle: () => ({ getPropertyValue: () => "" }), matchMedia: () => ({ matches: false, ...listeners }), requestAnimationFrame: () => 0, cancelAnimationFrame: () => undefined, localStorage: storage, sessionStorage: storage,
    HTMLElement: MiniElement, HTMLIFrameElement: class {}, HTMLInputElement: class {}, Element: MiniElement, Node: MiniNode, SVGElement: class {}, event: undefined,
  };
  win.window = win; win.self = win; doc.defaultView = win;
  for (const k of ["document", "location", "navigator", "getComputedStyle", "matchMedia", "requestAnimationFrame", "cancelAnimationFrame", "localStorage", "sessionStorage", "HTMLElement", "HTMLIFrameElement", "HTMLInputElement", "Element", "Node", "SVGElement"]) stub(k, win[k]);
  stub("window", win);
  stub("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  stub("CSS", { escape: (x: string) => x });
  stub("IS_REACT_ACT_ENVIRONMENT", true);
  return doc;
}
