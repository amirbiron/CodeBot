// ה-HTML של הפתקים בעמוד הבית, כמו שהשרת שולח אותו — נבנה מראש מ-``content.mjs`` ונשמר בגיט כתבנית
// (``webapp/templates/_home_notes.html``).
//
// **למה מראש.** המנוע של הפתקים הוא JavaScript, והשרת הוא Python: בלי בנייה מראש הפתקים היו נוצרים רק בדפדפן, וגוגל ומנועי AI
// קוראים גם בלי להריץ JavaScript. לכן המנוע רץ כאן, ב-node, בזמן הבנייה. וגם הגולש רואה את הפתקים מיד, ולא אחרי שהסקריפט הגיע. הדפדפן לא בונה את הפתקים מחדש: ``page.mjs`` מתחבר למה שכבר בעמוד, ומרנדר מחדש רק פתק
// שהשתנה.
//
// הבנייה — ``npm run build-home``. ``tests/static-bundles-fresh.test.js`` נכשל כשהתבנית שבגיט אינה מה שיוצא מכאן.

import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { NOTES } from './content.mjs';
import { createMiniDocument } from './mini-dom.mjs';
import { renderNoteBody } from './note-view.mjs';

const escape = (text) => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

/** המנוע והפלטה האמיתיים, כמו שהדפדפן טוען אותם. */
function loadNoteModules(root, document) {
  const window = {};
  // ``URL`` אינו חלק מ-ECMAScript, ולכן אינו קיים בהקשר של ``vm`` בלי שמעבירים אותו (``utils/rtl-code.js`` בודק בו כתובת).
  const context = vm.createContext({ window, document, console, URL });
  for (const name of ['admonition-icons.js', 'utils/file-name.js', 'utils/rtl-code.js', 'sticky-md-render.js', 'utils/note-paper.js']) {
    const file = path.join(root, 'webapp/static/js', name);
    vm.runInContext(fs.readFileSync(file, 'utf8'), context, { filename: file });
  }
  return { engine: window.StickyMdRender, paper: window.NotePaper };
}

/** האטב שמחזיק את פתק הפתיחה. */
const CLIP_SHAPE = 'M9 26V62a8 8 0 0 0 16 0V16a11 11 0 0 0-22 0V64a14 14 0 0 0 28 0V28';
const CLIP = `<svg class="home-clip" viewBox="0 0 34 84" aria-hidden="true"><path d="${CLIP_SHAPE}" fill="none" stroke="#5f9fc4" stroke-width="5" stroke-linecap="round"></path><path d="${CLIP_SHAPE}" fill="none" stroke="#a9dcf5" stroke-width="2.6" stroke-linecap="round"></path></svg>`;

const comment = ({ tone, initials, author, when, text }) => `<div class="sticky-thread-comment" data-author-tone="${tone}">`
  + `<div class="sticky-thread-comment-head"><span class="sticky-thread-avatar" aria-hidden="true">${initials}</span>`
  + `<span class="sticky-thread-author">${author}</span><span class="sticky-thread-time">${when}</span></div>`
  + `<div class="sticky-thread-comment-body">${text}</div></div>`;

/** השרשור שעל פתק "שרשור": אותו מבנה ואותן מחלקות כמו ב-``sticky-notes.js``, עם הבועה מתחת לפתק. */
const THREAD = '<div class="sticky-thread-panel sticky-note-outside" id="home-thread-panel" data-tone="2" data-state="open" role="group" aria-label="שרשור 1">'
  + '<span class="sticky-thread-arrow" aria-hidden="true"></span>'
  + '<div class="sticky-thread-head"><span class="sticky-thread-dot" aria-hidden="true"></span><span class="sticky-thread-title">שרשור 1</span>'
  + '<span class="sticky-thread-meta">· 2 תגובות</span>'
  + '<button type="button" class="sticky-thread-close" data-act="thread" aria-label="סגירת השרשור">✕</button></div>'
  + '<div class="sticky-thread-body"><div class="sticky-thread-comments">'
  + comment({ tone: 'cc', initials: 'CC', author: 'Claude Code', when: 'לפני 4 דק׳', text: 'לשמור את ההיסטוריה 30 יום, או 90?' })
  + comment({ tone: 'user', initials: 'אנ', author: 'אני', when: 'עכשיו', text: '90. ותעדכן את המסמך.' })
  + '</div></div></div>'
  + '<div class="sticky-threads sticky-note-outside"><div class="sticky-thread-slot" data-tone="2">'
  + '<button type="button" class="sticky-thread-bubble is-active" data-act="thread" aria-controls="home-thread-panel" aria-expanded="true" aria-label="שרשור 1, 2 תגובות">1</button>'
  + '<span class="sticky-thread-stick" aria-hidden="true"></span><span class="sticky-thread-anchor" aria-hidden="true"></span></div></div>';

const button = (act, classes, label, title, glyph) => `<button type="button" class="sticky-note-btn${classes}" data-act="${act}" title="${title}" aria-label="${label}">${glyph}</button>`;

/** פתק אחד במקום שלו. המחלקות ``sticky-*`` הן של הפתק במוצר, ו-``home-*`` של העמוד הזה. */
function slot(note, { engine, paper }, document) {
  const body = document.createElement('div');
  renderNoteBody(body, note.text, { isHero: note.group === 'hero', engine });
  const color = paper.NOTE_COLORS[note.color];
  if (!color) throw new Error(`home-notes: לפתק ${note.id} צבע שאינו בפלטה: ${note.color}`);
  const threaded = note.id === 'thread';
  return `<div class="home-slot" id="home-note-${note.id}" data-note="${note.id}">`
    + (note.group === 'hero' ? CLIP : '')
    + `<article class="sticky-note home-note${threaded ? ' is-threads-below' : ''}" style="background-color: ${color.hex}">`
    + '<div class="sticky-note-header"><div class="sticky-note-actions">'
    + button('copy', ' sticky-note-copy', 'העתקה', 'העתק את תוכן הפתק', '⧉')
    + button('color', ' sticky-note-color', 'צבע הפתק', 'צבע הפתק', '🎨')
    + button('delete', '', 'מחיקה', 'מחיקה', '×')
    + '</div><div class="sticky-note-drag">'
    + button('rename', ' sticky-note-edit-title', 'עריכת שם הפתק', 'עריכת שם הפתק', '✎')
    + `<input class="sticky-note-title" type="text" name="home-note-title-${note.id}" value="${escape(note.title)}" placeholder="שם" aria-label="שם הפתק" maxlength="120" readonly tabindex="-1">`
    + '<button type="button" class="home-undo" data-act="undo" hidden>החזר מקור</button></div></div>'
    + `<div class="sticky-note-tasks" tabindex="0" role="group" aria-label="תוכן הפתק, הקישו Enter כדי לערוך">${body.innerHTML}</div>`
    + (threaded ? THREAD : '')
    + '</article>'
    + '<div class="home-gone" hidden><div class="home-gone__talk"><span>הפתק הוסר</span><button type="button" class="home-paper" data-act="restore">להחזיר</button></div></div>'
    + '</div>';
}

const HEADER = `{#
  הפתקים של עמוד הבית. נבנה מ-\`\`webapp/static_build/home-notes/content.mjs\`\` (\`\`npm run build-home\`\`); לא לערוך ביד.
  כל קבוצה היא macro, ו-\`\`index.html\`\` קובע איפה היא יושבת. ההסבר — \`\`docs/webapp/home-page.rst\`\`.
#}
`;

/**
 * טקסט של פתק אינו קוד של Jinja: סוגר מסולסל נכתב כישות, והדפדפן מציג אותו כסוגר. לא ``{% raw %}``, כי פתק שכתוב בו
 * ``{% endraw %}`` היה סוגר את הבלוק באמצע.
 */
const notJinja = (html) => html.replace(/[{}]/g, (brace) => `&#${brace.charCodeAt(0)};`);

/** התבנית המלאה. */
export function homeNotesTemplate(root, notes = NOTES) {
  const document = createMiniDocument();
  const modules = loadNoteModules(root, document);
  const macro = (group) => `{% macro ${group}() %}\n`
    + notes.filter((note) => note.group === group).map((note) => `${notJinja(slot(note, modules, document))}\n`).join('')
    + '{% endmacro %}\n';
  return HEADER + ['hero', 'play', 'thread', 'more'].map(macro).join('');
}
