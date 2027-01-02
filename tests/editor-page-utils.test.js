'use strict';
/**
 * בדיקות ל-``webapp/static/js/utils/editor-page-utils.js`` — העזרים של עמודי העורך והטיוטה.
 *
 * הרצה:  node tests/editor-page-utils.test.js
 * (הג'וב ``JS Tests (node)`` ב-CI מרים כל ``tests/*.test.js`` לבד.)
 *
 * הקובץ נטען כמו בדפדפן — script קלאסי שמגדיר ``window.EditorPageUtils`` — כי ``package.json`` מוגדר
 * ``"type": "module"``, כמו ב-``tests/size-format.test.js``.
 *
 * **שני חלקים.** הראשון בודק את הפונקציות. השני בודק את החיווט, ושם הסיכון האמיתי: הצרכנים קוראים את
 * ``window.EditorPageUtils`` כבר כשהם נטענים, ולכן תבנית שטוענת צרכן בלי לטעון את העזרים לפניו מפילה את
 * הסקריפט כולו — בעמוד העריכה זו הטיוטה, בעמוד ההעלאה גם העורך עצמו (``file-form-manager.js``). והוא בודק
 * שאף צרכן לא חזר להחזיק עותק משלו: עד העורך הציבורי היו שלושה.
 *
 * **ומה לא:** שהטיוטה נשמרת ומשוחזרת בדפדפן אמיתי. את זה בודק ``tests/test_markdown_editor_browser.py``.
 */

import fs from 'fs';
import path from 'path';
import vm from 'vm';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.join(__dirname, '..');
const JS_DIR = path.join(REPO_ROOT, 'webapp', 'static', 'js');
const TEMPLATES_DIR = path.join(REPO_ROOT, 'webapp', 'templates');
const MODULE_PATH = path.join(JS_DIR, 'utils', 'editor-page-utils.js');

/** הצרכנים — קבצים שקוראים את ``window.EditorPageUtils`` בזמן הטעינה. */
const CONSUMERS = ['edit-draft.js', 'upload-page.js', 'file-form-manager.js', 'editor-offline-notice.js', 'markdown-editor.js',
  'markdown-editor-export.js', 'editor-tidy.js'];
/** הפונקציות שהיו מועתקות; צרכן שמגדיר אחת מהן מחדש הוא עותק חדש. */
const SHARED_NAMES = ['sleep', 'waitFor', 'debounce', 'formatTime', 'getEditorContent', 'setEditorContent', 'formFields',
  'collectFormState', 'loadedFormState', 'hasFormContent', 'downloadBlob'];
/**
 * **הבוררים של שדות הטופס** — עד דצמבר 2026 ``edit-draft.js`` ו-``upload-page.js`` החזיקו כל אחד את הרשימה ואת הקריאה שלה
 * (``collectState``), והצרכן השלישי (ההודעה "אין חיבור לשרת") היה עותק שלישי. צרכן שמחפש שדה בעצמו הוא עותק חדש.
 */
const FIELD_SELECTORS = ['input[name="file_name"]', 'textarea[name="description"]', 'input[name="tags"]', 'textarea[name="code"]'];
/** מי שקורא את מצב הטופס (``collectFormState``). ``file-form-manager.js`` מנהל את העורך עצמו, ומאתר את השדות שלו לפי התצורה. */
const FORM_STATE_CONSUMERS = ['edit-draft.js', 'upload-page.js', 'editor-offline-notice.js'];

class FakeEvent {
  constructor(type, init) { this.type = type; this.bubbles = !!(init && init.bubbles); }
}

function load(extra) {
  const sandbox = {
    window: {}, setTimeout, clearTimeout, Promise, Date, Intl, Event: FakeEvent, ...extra,
  };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(MODULE_PATH, 'utf8'), sandbox);
  return { utils: sandbox.window.EditorPageUtils, sandbox };
}

let passed = 0, failed = 0;
const pending = [];
function check(name, fn) {
  const run = async () => {
    try { await fn(); passed += 1; }
    catch (e) { failed += 1; console.error(`✗ ${name}\n    ${e && e.message}`); }
  };
  pending.push(run);
}
function eq(actual, expected, what) {
  if (actual !== expected) {
    throw new Error(`${what || ''} — ציפיתי ל-${JSON.stringify(expected)}, קיבלתי ${JSON.stringify(actual)}`);
  }
}
function ok(value, what) { if (!value) throw new Error(what || 'ציפיתי לאמת'); }

// ── הפונקציות ───────────────────────────────────────────────────────────────

check('המודול מוקפא וחושף את כל העזרים', () => {
  const { utils } = load();
  ok(Object.isFrozen(utils), 'לא מוקפא');
  [...SHARED_NAMES, 'storageAvailable'].forEach((name) => eq(typeof utils[name], 'function', name));
});

check('waitFor מחזיר את הערך כשהוא מופיע', async () => {
  const { utils } = load();
  let calls = 0;
  const value = await utils.waitFor(() => (++calls >= 3 ? 'ready' : null), { timeoutMs: 1000, intervalMs: 5 });
  eq(value, 'ready');
  eq(calls, 3, 'מספר הבדיקות');
});

check('waitFor מחזיר null כשהזמן עבר', async () => {
  const { utils } = load();
  const value = await utils.waitFor(() => undefined, { timeoutMs: 30, intervalMs: 5 });
  eq(value, null);
});

check('waitFor — חריגה מ-fn היא באג ועולה, ולא נבלעת כ"עוד לא"', async () => {
  // R10: עד המעבר לקובץ המשותף היא נבלעה, ובאג ב-fn נראה כמו "לא נטען בזמן".
  const { utils } = load();
  let error = null;
  try {
    await utils.waitFor(() => { throw new TypeError('bug'); }, { timeoutMs: 30, intervalMs: 5 });
  } catch (e) { error = e; }
  ok(error && error.message === 'bug', 'החריגה לא עלתה');
});

check('debounce קורא פעם אחת, עם הארגומנטים האחרונים', async () => {
  const { utils } = load();
  const seen = [];
  const fn = utils.debounce((v) => seen.push(v), 20);
  fn(1); fn(2); fn(3);
  await new Promise((r) => setTimeout(r, 60));
  eq(JSON.stringify(seen), '[3]');
});

check('formatTime מחזיר שעה ודקה', () => {
  const { utils } = load();
  const text = utils.formatTime(new Date(2026, 9, 31, 9, 5).getTime());
  ok(/^\d{2}:\d{2}$/.test(text), `לא בצורת HH:MM: ${JSON.stringify(text)}`);
  ok(text.endsWith(':05'), text);
});

check('storageAvailable — כן כשאפשר לכתוב, לא כשהכתיבה זורקת', () => {
  const store = {};
  const good = { setItem: (k, v) => { store[k] = v; }, removeItem: (k) => { delete store[k]; } };
  eq(load({ localStorage: good }).utils.storageAvailable(), true);
  eq(Object.keys(store).length, 0, 'מפתח הבדיקה נשאר באחסון');
  const bad = { setItem: () => { throw new Error('QuotaExceededError'); }, removeItem: () => {} };
  eq(load({ localStorage: bad }).utils.storageAvailable(), false);
});

check('getEditorContent קורא מ-CodeMirror כשהוא קיים, ואחרת מה-textarea', () => {
  const textarea = { value: 'from-textarea' };
  const { utils, sandbox } = load();
  eq(utils.getEditorContent(textarea), 'from-textarea');
  sandbox.window.editorManager = { cmInstance: { state: { doc: { toString: () => 'from-cm' } } }, textarea };
  eq(utils.getEditorContent(textarea), 'from-cm');
});

check('setEditorContent — כשל של CodeMirror עולה, וה-textarea לא משתנה לבד', () => {
  // עד המעבר לכאן הכשל נבלע וה-textarea התעדכן, כלומר העורך והטיוטה הציגו טקסטים שונים.
  const textarea = { value: 'old', dispatchEvent: () => {} };
  const view = { state: { doc: { length: 3 } }, dispatch: () => { throw new Error('cm broke'); } };
  const { utils, sandbox } = load();
  sandbox.window.editorManager = { cmInstance: view, textarea };
  let error = null;
  try { utils.setEditorContent('new', textarea); } catch (e) { error = e; }
  ok(error && error.message === 'cm broke', 'החריגה לא עלתה');
  eq(textarea.value, 'old', 'ה-textarea');
});

check('setEditorContent מחליף את כל התוכן ומודיע ב-input', () => {
  const events = [];
  const textarea = { value: 'old', dispatchEvent: (e) => events.push(e) };
  const dispatched = [];
  const view = { state: { doc: { length: 3 } }, dispatch: (tr) => dispatched.push(tr) };
  const { utils, sandbox } = load();
  sandbox.window.editorManager = { cmInstance: view, textarea };
  utils.setEditorContent('new', textarea);
  eq(JSON.stringify(dispatched), JSON.stringify([{ changes: { from: 0, to: 3, insert: 'new' }, userEvent: 'input.replace' }]));
  eq(textarea.value, 'new');
  eq(events.length, 1);
  eq(events[0].type, 'input');
  eq(events[0].bubbles, true, 'bubbles');
});

check('collectFormState קורא את כל השדות, ואת הקוד דרך getEditorContent', () => {
  const { utils, sandbox } = load();
  const fields = {
    fileName: { value: 'a.md' }, description: { value: 'תיאור' }, tags: { value: '#x' }, language: { value: 'markdown' },
    code: { value: 'from-textarea' }, sourceUrl: { value: 'https://e.x' },
  };
  sandbox.window.editorManager = { cmInstance: { state: { doc: { toString: () => 'from-cm' } } }, textarea: fields.code };
  eq(JSON.stringify(utils.collectFormState(fields)), JSON.stringify({
    fileName: 'a.md', description: 'תיאור', tags: '#x', language: 'markdown', code: 'from-cm', sourceUrl: 'https://e.x',
  }));
  // שדה שאין בעמוד הוא מחרוזת ריקה, ולא חריגה.
  sandbox.window.editorManager = null;
  eq(JSON.stringify(utils.collectFormState({ fileName: null, description: null, tags: null, language: null, code: null, sourceUrl: null })),
    JSON.stringify({ fileName: '', description: '', tags: '', language: '', code: '', sourceUrl: '' }));
});

check('loadedFormState — מה שהתבנית רינדרה, גם אחרי שהמשתמש הקליד', () => {
  const { utils } = load();
  const field = (defaultValue, value) => ({ defaultValue, value });
  const option = (value, defaultSelected) => ({ value, defaultSelected });
  const fields = {
    fileName: field('a.md', 'b.md'), description: field('', 'הוקלד'), tags: field('#x', '#x'),
    language: { value: 'python', options: [option('markdown', false), option('python', false)] },
    code: field('שורה', 'שורה ועוד'), sourceUrl: null,
  };
  eq(JSON.stringify(utils.loadedFormState(fields)), JSON.stringify({
    fileName: 'a.md', description: '', tags: '#x', language: 'markdown', code: 'שורה', sourceUrl: '',
  }), 'בלי אפשרות מסומנת — הראשונה, כמו בדפדפן');
  fields.language.options[1].defaultSelected = true;
  eq(utils.loadedFormState(fields).language, 'python', 'אפשרות שמסומנת בתבנית');
  eq(utils.loadedFormState({ fileName: null, description: null, tags: null, language: null, code: null, sourceUrl: null }).language, '');
});

check('hasFormContent — כל תוכן נחשב, רווחים לא, והשפה לא', () => {
  const { utils } = load();
  const empty = { fileName: '', description: '', tags: '', language: 'python', code: '', sourceUrl: '' };
  eq(utils.hasFormContent(empty), false, 'רק שפה');
  eq(utils.hasFormContent({ ...empty, code: '  \n ' }), false, 'רווחים');
  ['fileName', 'description', 'tags', 'code', 'sourceUrl'].forEach((key) => {
    eq(utils.hasFormContent({ ...empty, [key]: 'x' }), true, key);
  });
});

check('formFields — לפי id, ואחרת לפי name', () => {
  const byId = { fileNameInput: 'name-by-id', languageSelect: 'lang', codeTextarea: 'code-by-id', sourceUrlInput: 'src' };
  const bySelector = {
    'input[name="file_name"]': 'name-by-name', 'textarea[name="description"]': 'desc', 'input[name="tags"]': 'tags',
    'textarea[name="code"]': 'code-by-name',
  };
  const document = {
    ids: byId,
    getElementById(id) { return this.ids[id] || null; },
    querySelector: (sel) => bySelector[sel] || null,
  };
  const { utils } = load({ document });
  eq(JSON.stringify(utils.formFields()), JSON.stringify({
    fileName: 'name-by-id', description: 'desc', tags: 'tags', language: 'lang', code: 'code-by-id', sourceUrl: 'src',
  }));
  document.ids = {};
  const fallback = utils.formFields();
  eq(fallback.fileName, 'name-by-name');
  eq(fallback.code, 'code-by-name');
  eq(fallback.language, null);
});

// ── החיווט ──────────────────────────────────────────────────────────────────

function templates(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) return templates(full);
    return entry.name.endsWith('.html') ? [full] : [];
  });
}

/** המיקום של תגית ה-script שטוענת את הקובץ, או -1. */
function scriptIndex(src, file) {
  const re = new RegExp(`<script[^>]*filename='js/${file.replace(/[.]/g, '\\.')}'[^>]*>`);
  const m = re.exec(src);
  return m ? m.index : -1;
}

check('כל תבנית שטוענת צרכן טוענת את העזרים לפניו', () => {
  let consumersSeen = 0;
  templates(TEMPLATES_DIR).forEach((file) => {
    const src = fs.readFileSync(file, 'utf8');
    const utilsAt = scriptIndex(src, 'utils/editor-page-utils.js');
    CONSUMERS.forEach((consumer) => {
      const at = scriptIndex(src, consumer);
      if (at === -1) return;
      consumersSeen += 1;
      const name = path.relative(TEMPLATES_DIR, file);
      ok(utilsAt !== -1, `${name} טוען את ${consumer} בלי utils/editor-page-utils.js`);
      ok(utilsAt < at, `${name} טוען את utils/editor-page-utils.js אחרי ${consumer}`);
    });
  });
  // בקרה: אם התבניות יפסיקו לטעון צרכנים בשמות האלה, הבדיקה הייתה עוברת בלי לבדוק כלום
  ok(consumersSeen >= CONSUMERS.length, `נמצאו רק ${consumersSeen} טעינות של צרכנים`);
});

check('אף צרכן אינו מחזיק עותק משלו של העזרים', () => {
  CONSUMERS.forEach((consumer) => {
    const src = fs.readFileSync(path.join(JS_DIR, consumer), 'utf8');
    ok(/\bwin(dow)?\.EditorPageUtils\b/.test(src), `${consumer} אינו קורא את window.EditorPageUtils`);
    SHARED_NAMES.forEach((name) => {
      ok(!new RegExp(`function\\s+${name}\\s*\\(`).test(src), `${consumer} מגדיר עותק של ${name}`);
    });
    if (FORM_STATE_CONSUMERS.includes(consumer)) {
      ok(src.includes('collectFormState('), `${consumer} אינו קורא את הטופס דרך collectFormState`);
      FIELD_SELECTORS.forEach((selector) => {
        ok(!src.includes(selector), `${consumer} מחפש בעצמו את ${selector} — הבוררים ב-formFields`);
      });
    }
  });
});

(async () => {
  for (const run of pending) {
    // eslint-disable-next-line no-await-in-loop
    await run();
  }
  console.log(`editor-page-utils: ${passed} passed, ${failed} failed`);
  if (failed) process.exit(1);
})();
