// Execute the helper against a small event/layout fixture without browser packages.
const vm = require('node:vm');
const fs = require('node:fs');
const {script, scenario} = JSON.parse(fs.readFileSync(0, 'utf8'));
let mutations = [], observers = [], frames = [], focused = true, geometryReads = 0;
const docEvents = {}, winEvents = {};
class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase(); this.nodeType = 1; this.children = [];
    this.parentNode = null; this.style = {}; this.attributes = {};
    this.classes = new Set(); this._text = '';
    this.classList = {add: c => this.classes.add(c), remove: c => this.classes.delete(c)};
  }
  get textContent() { return this._text; }
  set textContent(value) { this._text = value; this.children = []; this.changed(); }
  changed() { mutations.push({target: this, type: 'childList'}); }
  appendChild(child) {
    if (child.parentNode) child.parentNode.children = child.parentNode.children.filter(c => c !== child);
    this.children.push(child); child.parentNode = this; this.changed(); return child;
  }
  contains(child) { return this === child || this.children.some(c => c.contains(child)); }
  setAttribute(name, value) { this.attributes[name] = value; }
  getAttribute(name) { return this.attributes[name] ?? null; }
  getBoundingClientRect() {
    geometryReads++;
    if (this.tagName === 'SPAN') return {left: 8, top: 8, right: 9, bottom: 24, width: 1, height: 16};
    return {left: 0, top: 0, right: 300, bottom: 100, width: 300, height: 100};
  }
}
const root = new Element('html'), body = new Element('body'), head = new Element('head');
root.appendChild(head); root.appendChild(body);
const input = new Element('textarea');
Object.assign(input, {value: 'test', selectionStart: 4, selectionEnd: 4,
  clientWidth: 300, offsetWidth: 300, clientHeight: 100, scrollTop: 0, scrollLeft: 0});
body.appendChild(input);
const doc = {body, head, documentElement: root, activeElement: input,
  hasFocus: () => focused, createElement: tag => new Element(tag),
  createTextNode: text => {const el = new Element('#text'); el._text = text; return el;},
  getElementById: id => {
    const find = el => el.id === id ? el : el.children.map(find).find(Boolean);
    return find(root) || null;
  },
  addEventListener: (name, fn) => (docEvents[name] ??= []).push(fn)};
const media = {};
const win = {document: doc, innerWidth: 1000, innerHeight: 800,
  matchMedia: query => media[query] ??= {matches: false, addEventListener: (_, fn) => {media[query].change = fn;}},
  getComputedStyle: () => ({fontFamily: 'sans-serif', fontSize: '16px', fontWeight: '400',
    lineHeight: '20px', borderLeftWidth: '0', borderRightWidth: '0', borderTopWidth: '0',
    borderBottomWidth: '0', paddingTop: '8px', paddingBottom: '8px', paddingLeft: '8px',
    paddingRight: '8px', overflowWrap: 'break-word', wordBreak: 'normal'}),
  requestAnimationFrame: fn => { frames.push(fn); return frames.length; },
  addEventListener: (name, fn) => (winEvents[name] ??= []).push(fn),
  MutationObserver: class {
    constructor(fn) { this.fn = fn; }
    observe(el) { this.el = el; observers.push(this); }
  },
  ResizeObserver: class { observe() {} disconnect() {} }
};
function flush() {
  const changes = mutations; mutations = [];
  for (const observer of observers) {
    const records = changes.filter(r => observer.el.contains(r.target));
    if (records.length) observer.fn(records);
  }
}
function tick() { const current = frames; frames = []; current.forEach(fn => fn()); flush(); }
function emit(target, name) { (target[name] || []).forEach(fn => fn({target: input})); }
const context = vm.createContext({window: {parent: win}, setTimeout: fn => fn(), console});
vm.runInContext(script, context);
mutations = []; // Observer starts after helper initialization.
if (scenario === 'idle') {
  tick(); tick(); const before = geometryReads;
  for (let i = 0; i < 10; i++) tick();
  console.log(JSON.stringify({extraReads: geometryReads - before, pending: frames.length}));
} else if (scenario === 'blur') {
  focused = false; emit(winEvents, 'blur'); tick();
  console.log(JSON.stringify({visible: win.__dqSmoothCaret.visible}));
} else if (scenario === 'interaction') {
  tick(); tick(); input.value += 'x'; input.selectionStart++; input.selectionEnd++;
  emit(docEvents, 'input'); tick(); tick();
  console.log(JSON.stringify({visible: win.__dqSmoothCaret.visible, pending: frames.length, value: input.value}));
} else if (scenario === 'reduced-motion') {
  tick(); const query = media['(prefers-reduced-motion: reduce)'];
  query.matches = true; query.change(); tick();
  const fallback = !root.classes.has('dq-smooth-caret-on') && !win.__dqSmoothCaret.visible;
  query.matches = false; query.change(); tick(); tick();
  console.log(JSON.stringify({fallback, restored: win.__dqSmoothCaret.visible, pending: frames.length}));
} else if (scenario === 'page-change') {
  tick(); tick(); const before = geometryReads;
  body.appendChild(new Element('div')); flush(); tick(); tick();
  console.log(JSON.stringify({updated: geometryReads > before, pending: frames.length}));
} else if (scenario === 'composition') {
  tick(); tick(); input.selectionStart = 0;
  emit(docEvents, 'select'); tick();
  const selected = win.__dqSmoothCaret.visible;
  emit(docEvents, 'compositionstart'); tick(); tick();
  const composing = win.__dqSmoothCaret.visible;
  input.selectionStart = input.selectionEnd;
  emit(docEvents, 'compositionend'); tick(); tick();
  console.log(JSON.stringify({selected, composing, finished: win.__dqSmoothCaret.visible,
    pending: frames.length, value: input.value}));
}
