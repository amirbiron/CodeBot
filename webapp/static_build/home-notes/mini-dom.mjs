// DOM מדומה קטן: מספיק כדי שהמנוע של הפתקים (``sticky-md-render.js``) ירוץ ב-node, ושמה שהוא בנה ייכתב כ-HTML.
//
// **למה לא ספרייה.** המנוע נוגע בכמה פעולות DOM בסיסיות בלבד, והבנייה רצה גם בבדיקה ב-CI. ספרייה של DOM שלם הייתה עוד
// תלות ב-``node_modules`` ששמור בגיט, בשביל קובץ אחד.
//
// **מה שלא נתמך זורק, ולא נעלם.** כל אובייקט כאן סגור (``Object.preventExtensions``), והמנוע רץ ב-strict: כשהוא יתחיל
// לכתוב תכונה שאין כאן, הבנייה תיפול בשמה, ולא תוציא HTML שחסר בו משהו. ושה-HTML הזה באמת מה שהדפדפן היה בונה, נבדק
// בכרומיום, מול המנוע באותו עמוד: ``test_the_served_notes_are_what_the_engine_builds_in_the_browser`` ב-
// ``tests/test_home_page_browser.py``.

/** תגיות בלי תגית סגירה (HTML, "Void elements"). */
const VOID_TAGS = new Set(['br', 'hr', 'img', 'input']);

const escapeText = (text) => text.replace(/&/g, '&amp;').replace(/\u00a0/g, '&nbsp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const escapeAttribute = (text) => escapeText(text).replace(/"/g, '&quot;');

const camelToAttribute = (name) => `data-${name.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`)}`;

class MiniText {
  constructor(text) {
    this.parentNode = null;
    this.data = String(text);
    Object.preventExtensions(this);
  }

  get textContent() { return this.data; }

  get outerHTML() { return escapeText(this.data); }
}

/** HTML מוכן, כמו שנמסר ל-``innerHTML``. אצל המנוע אלה רק האייקונים של תיבות ההדגשה, מחרוזות קבועות בקוד. */
class MiniRaw {
  constructor(html) {
    this.parentNode = null;
    this.html = html;
    Object.preventExtensions(this);
  }

  get textContent() { throw new Error('mini-dom: textContent of raw HTML is not supported'); }

  get outerHTML() { return this.html; }
}

class MiniElement {
  #attributes = new Map();

  #document;

  constructor(document, tag) {
    this.#document = document;
    this.localName = tag;
    this.parentNode = null;
    this.childNodes = [];
    // מאפיין של צ'קבוקס שאינו תכונה ב-HTML: מי שכותב את ה-HTML מעביר אותו לתכונה ``checked`` בעצמו (``note-view.mjs``).
    this.checked = false;
    const element = this;
    this.classList = Object.freeze({
      add: (...names) => element.#writeClasses([...element.#classes(), ...names]),
      remove: (...names) => element.#writeClasses(element.#classes().filter((name) => !names.includes(name))),
      contains: (name) => element.#classes().includes(name),
    });
    this.dataset = new Proxy({}, {
      get: (_, name) => element.getAttribute(camelToAttribute(name)) ?? undefined,
      set: (_, name, value) => { element.setAttribute(camelToAttribute(name), value); return true; },
    });
    const styles = new Map();
    this.style = Object.preventExtensions({
      get textAlign() { return styles.get('text-align') || ''; },
      set textAlign(value) {
        styles.set('text-align', value);
        element.setAttribute('style', [...styles].map(([name, set]) => `${name}: ${set};`).join(' '));
      },
    });
    Object.preventExtensions(this);
  }

  #classes() { return this.className.split(/\s+/).filter(Boolean); }

  #writeClasses(names) { this.className = [...new Set(names)].join(' '); }

  get ownerDocument() { return this.#document; }

  get parentElement() { return this.parentNode; }

  // ----- תכונות -----
  setAttribute(name, value) { this.#attributes.set(name, String(value)); }

  getAttribute(name) { return this.#attributes.has(name) ? this.#attributes.get(name) : null; }

  removeAttribute(name) { this.#attributes.delete(name); }

  get attributes() { return [...this.#attributes].map(([name, value]) => ({ name, value })); }

  // תכונות שהמאפיין שלהן משקף אותן (HTML, "Reflecting content attributes in IDL attributes").
  get className() { return this.getAttribute('class') || ''; }

  set className(value) { this.setAttribute('class', value); }

  get type() { return this.getAttribute('type') || ''; }

  set type(value) { this.setAttribute('type', value); }

  get disabled() { return this.#attributes.has('disabled'); }

  set disabled(on) { this.#toggle('disabled', on); }

  get open() { return this.#attributes.has('open'); }

  set open(on) { this.#toggle('open', on); }

  #toggle(name, on) {
    if (on) this.setAttribute(name, '');
    else this.removeAttribute(name);
  }

  // ----- עץ -----
  get children() { return this.childNodes.filter((node) => node instanceof MiniElement); }

  appendChild(node) {
    node.parentNode?.removeChild(node);
    node.parentNode = this;
    this.childNodes.push(node);
    return node;
  }

  append(...nodes) { nodes.forEach((node) => this.appendChild(node)); }

  removeChild(node) {
    this.childNodes.splice(this.childNodes.indexOf(node), 1);
    node.parentNode = null;
    return node;
  }

  replaceWith(node) {
    const parent = this.parentNode;
    parent.childNodes[parent.childNodes.indexOf(this)] = node;
    node.parentNode = parent;
    this.parentNode = null;
  }

  get textContent() { return this.childNodes.map((node) => node.textContent).join(''); }

  set textContent(text) {
    this.#empty();
    if (text !== '') this.appendChild(new MiniText(text));
  }

  set innerHTML(html) {
    this.#empty();
    this.appendChild(new MiniRaw(html));
  }

  #empty() {
    this.childNodes.forEach((node) => { node.parentNode = null; });
    this.childNodes = [];
  }

  // ----- חיפוש: מחלקה אחת בלבד (``.name``) -----
  querySelectorAll(selector) {
    const found = /^\.([\w-]+)$/.exec(selector);
    if (!found) throw new Error(`mini-dom: unsupported selector ${selector}`);
    const walk = (node) => node.children.flatMap((child) => [
      ...(child.classList.contains(found[1]) ? [child] : []), ...walk(child),
    ]);
    return walk(this);
  }

  // ----- כתיבה -----
  get innerHTML() { return this.childNodes.map((node) => node.outerHTML).join(''); }

  get outerHTML() {
    const attributes = this.attributes.map(({ name, value }) => ` ${name}="${escapeAttribute(value)}"`).join('');
    const open = `<${this.localName}${attributes}>`;
    return VOID_TAGS.has(this.localName) ? open : `${open}${this.innerHTML}</${this.localName}>`;
  }
}

export function createMiniDocument() {
  const document = {
    createElement: (tag) => new MiniElement(document, tag),
    createTextNode: (text) => new MiniText(text),
  };
  return Object.freeze(document);
}
