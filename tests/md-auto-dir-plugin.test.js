/**
 * טסטים ל-webapp/static/js/md-auto-dir-plugin.js — קוד בתוך שורה ותאי טבלה מקבלים ``dir="auto"``, ושורה שכולה באנגלית
 * וכתובת בקישור נעטפות ב-``<bdi dir="ltr">``.
 *
 * הרצה:  node tests/md-auto-dir-plugin.test.js
 * (קובץ עצמאי שמריץ את הבדיקות בעצמו ויוצא בקוד 1 בכישלון: ``.github/workflows/ci.yml`` רץ בלולאה על
 *  ``tests/*.test.js`` עם ``node "$f"``.)
 *
 * **הבאג.** העמודים בוובאפ הם ``dir="rtl"``, וקוד בשורה ותא בטבלה ירשו את הכיוון הזה: ``--flag`` הוצג ``flag--``,
 * ``foo()`` הוצג ``()foo`` ו-``C++`` בטבלה הוצג ``++C``. ההסבר המלא בראש התוסף.
 *
 * **מה נבדק כאן:**
 * - ההתנהגות: ``dir="auto"`` על כל ``code`` של קוד בשורה — גם בתוך כותרת, הדגשה, קישור ותא — ועל כל ``th`` ו-``td``;
 *   לא על בלוק קוד (גדר או הזחה); היישור שהוגדר בשורת ההפרדה נשמר; ועם ``md-source-lines-plugin.js``, בכל סדר
 *   התקנה, התא נושא גם את ``data-row-line`` / ``data-col`` וגם את ``dir``.
 * - הרנדרר של ``live-preview.js``: אין בוובאפ כלל ``code_inline`` שאינו כותב את מאפייני הטוקן. כלל כזה ישב שם עד
 *   התיקון, ומחק את ``dir`` בשקט בתצוגה החיה, בייצוא, בדפדפן הריפו ובכרטיסי החיפוש בתיעוד.
 * - החיווט: כל מקום שיוצר את markdown-it מתקין את התוסף, וכל תבנית שמארחת רנדרר טוענת את הקובץ עם
 *   ``?v={{ static_version }}``, לפני ``live-preview.js``.
 * - שורה באנגלית: מה נעטף ומה לא — כל שורה לבד, משימה, הדגשה על שתי שורות, תמונה, תא — ושה-``id`` של כותרת ותוכן
 *   העניינים לא משתנים. הכלל עצמו (``RtlCode.isLatinOnly``) נבדק כאן גם הוא.
 * - כתובת בקישור: איזה קישור הוא כתובת ואיך היא מתחלקת (``RtlCode.isUrlLink``, ``RtlCode.urlParts``), ומה התוסף בונה ממנה.
 * - כתובת בטקסט של העורך: איפה היא מתחילה ונגמרת (``RtlCode.urlIsolates``), מול linkify-it ומול הפתק.
 * - בקרה: בלי התוסף אין ``dir``, וכלל ``code_inline`` כמו זה שהוסר מוחק אותו גם כשהתוסף מותקן.
 *
 * הרינדור כאן הוא markdown-it מ-``node_modules``, אותה גרסה שבבאנדל שהדפדפן טוען (``md_preview.bundle.js``), עם
 * האפשרויות של העמודים (``breaks``, ``linkify``, ``typographer``, ``html: false``). מה שהדפדפן מצייר מהמאפיין — הסדר
 * של התווים על המסך והיישור — נבדק בכרומיום, בעמודים האמיתיים, ב-``tests/test_md_auto_dir_browser.py``.
 *
 * הקבצים הנבדקים נטענים כמו בדפדפן — script קלאסי שמגדיר משתנה על ``window`` — כי ``package.json`` מוגדר
 * ``"type": "module"`` ולכן ``require()`` רגיל לא היה עובד עליהם.
 */
import fs from 'fs';
import path from 'path';
import vm from 'vm';
import { fileURLToPath } from 'url';
import MarkdownIt from 'markdown-it';
import taskLists from 'markdown-it-task-lists';
import anchor from 'markdown-it-anchor';
import tocDoneRight from 'markdown-it-toc-done-right';
import { full as emoji } from 'markdown-it-emoji';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.join(__dirname, '..');
const JS_DIR = path.join(ROOT, 'webapp', 'static', 'js');
const MODULE_PATH = path.join(JS_DIR, 'md-auto-dir-plugin.js');

function loadWindow(...files) {
  // ``URL`` אינו חלק מ-ECMAScript, ולכן אינו קיים בהקשר של ``vm`` בלי שמעבירים אותו; ``isUrlLink`` משווה בו כתובות.
  return loadInto({ window: {}, URL }, files);
}

function loadInto(sandbox, files) {
  vm.createContext(sandbox);
  for (const file of files) vm.runInContext(fs.readFileSync(path.join(JS_DIR, file), 'utf8'), sandbox);
  return sandbox.window;
}

// **עם ``utils/file-name.js`` ו-``utils/rtl-code.js`` באותו ``window``, כמו בכל עמוד שטוען את התוסף** (בדיקות החיווט
// למטה): מהראשון התוסף קורא את הפירוק של שם קובץ עברי, ומהשני — איזו שורה היא באנגלית. ``bareAutoDirPlugin`` — בלעדיהם,
// לבקרה.
const pageWindow = loadWindow('utils/file-name.js', 'utils/rtl-code.js', 'md-auto-dir-plugin.js');
const autoDirPlugin = pageWindow.MdAutoDirPlugin;
const bareAutoDirPlugin = loadWindow('md-auto-dir-plugin.js').MdAutoDirPlugin;
const sourceLines = loadWindow('md-source-lines-plugin.js').MdSourceLines;

let passed = 0;
let failed = 0;

function check(name, condition, actual) {
  if (condition) {
    passed += 1;
    console.log('  ✅', name);
  } else {
    failed += 1;
    console.log('  ❌', name, actual !== undefined ? '\n     actual: ' + JSON.stringify(actual) : '');
  }
}

/** האפשרויות של הרנדררים בעמודים (``md_preview.html``, ``ensureRenderer`` ב-``live-preview.js``). */
function pageMd() {
  return new MarkdownIt({ breaks: true, linkify: true, typographer: true, html: false });
}

/** כל התגיות הפותחות מהסוג ``tag`` ב-HTML, כטקסט. */
function openTags(html, tag) {
  return [...html.matchAll(new RegExp(`<${tag}(?=[\\s>])[^>]*>`, 'g'))].map((m) => m[0]);
}

const INLINE = [
  'פסקה עם `--flag` באמצע',
  '# כותרת עם `foo()`',
  'מודגש: **הריצו `npm install` לפני**',
  'קישור: [`readme.md`](https://example.com/readme)',
  'שם קובץ בעברית: `הפניות-שלא-חלו.md`',
].join('\n\n');

const TABLE = [
  '| שם | ערך | מימין |',
  '|---|---|---:|',
  '| שפה | C++ | x |',
  '| פונקציה | `foo()` | y |',
].join('\n');

const BLOCKS = [
  '```js',
  'const a = `x`;',
  '```',
  '',
  '    indented();',
].join('\n');

console.log('קוד בשורה מקבל dir="auto"');
{
  const html = pageMd().use(autoDirPlugin).render(INLINE);
  const codes = openTags(html, 'code');
  check('חמישה קטעי קוד בשורה, בפסקה, בכותרת, בהדגשה, בקישור ובשם בעברית', codes.length === 5, codes);
  // שם הקובץ העברי (``הפניות-שלא-חלו.md``) — ``dir="rtl"`` (``FileName.codeDir``); כל השאר ``dir="auto"``.
  check('ארבעה עם dir="auto", ושם הקובץ העברי עם dir="rtl"',
    JSON.stringify(codes) === JSON.stringify(['<code dir="auto">', '<code dir="auto">', '<code dir="auto">', '<code dir="auto">',
      '<code dir="rtl">']), codes);
}

console.log('תאי טבלה מקבלים dir="auto", והיישור מהמסמך נשמר');
{
  const html = pageMd().use(autoDirPlugin).render(TABLE);
  const cells = [...openTags(html, 'th'), ...openTags(html, 'td')];
  check('תשעה תאים', cells.length === 9, cells);
  check('כולם עם dir="auto"', cells.every((tag) => /\sdir="auto"/.test(tag)), cells);
  const right = cells.filter((tag) => /style="text-align:right"/.test(tag));
  check('שלושת התאים בעמודה שהוגדרה ---: שומרים על text-align:right', right.length === 3, right);
  check('קוד בשורה בתוך תא — גם הוא עם dir="auto"', /<td dir="auto" data-md-cell="short"><code dir="auto">foo\(\)<\/code><\/td>/.test(html), html);
}

console.log('כל תא מסומן לפי מה שמוצג בו (data-md-cell) — מה אסור לשבור');
{
  const md = pageMd().use(autoDirPlugin).use(emoji);
  const mathWindow = loadWindow('md-math-plugin.js');
  md.use(mathWindow.MdMathPlugin, { katex: { renderToString: () => '<span class="katex">x</span>' } });
  const fitOf = (cell) => {
    const td = openTags(md.render(`| כותרת |\n|---|\n| ${cell} |\n`), 'td')[0];
    const mark = /data-md-cell="([^"]*)"/.exec(td);
    return mark ? mark[1] : null;
  };
  const exactly = (n) => 'א'.repeat(n);
  const CASES = {
    'טווח': ['85-100', 'number'],
    'תאריך': ['2026-12-31', 'number'],
    'טלפון': ['050-123-4567', 'number'],
    'טווח עם פסיקים': ['1,200-1,500', 'number'],
    'מספר מודגש': ['**85-100**', 'number'],
    'מספר בקוד': ['`85-100`', 'number'],
    'אימוג\'י בלבד': ['✅', 'number'],
    'טקסט קצר': ['ישראל ישראלי', 'short'],
    'מספר עם מילה': ['050-123-4567 נייד', 'short'],
    'בדיוק באורך של תא קצר': [exactly(32), 'short'],
    'תו אחד יותר': [exactly(33), 'long'],
    'אימוג\'י נספר כתו אחד': ['א' + '😀'.repeat(31), 'short'],
    'קישור נספר לפי הטקסט שלו ולא לפי הכתובת': ['[קצר](https://example.com/a/very/long/address/that/is/hidden)', 'short'],
    'רצף רווחים נספר כרווח אחד, כמו שהוא מוצג': [`א${' '.repeat(40)}ב`, 'short'],
    'רווחים שאינם נשברים נספרים כולם': [`א${'\u00a0'.repeat(40)}ב`, 'long'],
    'גם בקצה של תא': [`אב${'&nbsp;'.repeat(40)}`, 'long'],
    'תא ריק': ['', null],
    'תמונה בלבד — הטקסט החלופי לא מוצג': ['![טקסט חלופי](https://example.com/a.png)', null],
    'נוסחה בלבד — מקור ה-LaTeX לא מוצג': ['$\\frac{\\alpha+\\beta+\\gamma+\\delta}{\\epsilon+\\zeta}$', null],
  };
  for (const [name, [cell, expected]] of Object.entries(CASES)) {
    const actual = fitOf(cell);
    check(`${name} — ${expected}`, actual === expected, actual);
  }
  const heads = openTags(md.render(TABLE), 'th');
  check('גם כותרת של עמודה מסומנת', heads.every((t) => t.includes('data-md-cell="short"')), heads);
}

console.log('שם קובץ עברי בקוד בשורה: dir="rtl" והסיומת ב-<bdi>');
{
  const md = pageMd().use(autoDirPlugin);
  const one = (src) => md.renderInline(src);
  check('מדריך-תצוגת-Markdown-RTL.md — מפורק',
    one('`מדריך-תצוגת-Markdown-RTL.md`') === '<code dir="rtl">מדריך-תצוגת-Markdown-RTL.<bdi>md</bdi></code>',
    one('`מדריך-תצוגת-Markdown-RTL.md`'));
  check('Report-דוח-Q3.md — מפורק, גם כשהשם מתחיל באנגלית',
    one('`Report-דוח-Q3.md`') === '<code dir="rtl">Report-דוח-Q3.<bdi>md</bdi></code>', one('`Report-דוח-Q3.md`'));
  // ההחלטה מתי מפרקים נבדקת לעומק ב-``tests/file-name.test.js``; כאן — שהתוסף שואל אותה, ושהוא לא מפרק סתם.
  for (const keep of ['morass-Tech-theme.json', 'docs/מדריך/Guide-RTL.md', '--flag', 'git commit -m "הודעה"']) {
    const out = one('`' + keep + '`');
    check(`${keep} — נשאר dir="auto" ובלי <bdi>`, out === `<code dir="auto">${md.utils.escapeHtml(keep)}</code>`, out);
  }
  // שם קובץ עם עברית שלא מפורק — ``dir="rtl"`` בלי ``<bdi>``. ``dir="auto"`` היה בוחר ב-``pdf-…`` וב-``Handoff: …`` את
  // האות הלטינית הראשונה, והמילים היו מתהפכות.
  for (const name of ['ערכות.md', 'דוח.tar.gz', 'pdf-עברי-ל-markdown-אפיון-גרסה-ראשונה.md',
    'Handoff: שרשורי תגובות על פתקים — סשן 2.md']) {
    check(`${name} — dir="rtl" ובלי <bdi>`, one('`' + name + '`') === `<code dir="rtl">${name}</code>`, one('`' + name + '`'));
  }
  check('הטקסט עובר בריחה גם כשהשם מפורק',
    one('`<b>דוח-RTL.md`') === '<code dir="rtl">&lt;b&gt;דוח-RTL.<bdi>md</bdi></code>', one('`<b>דוח-RTL.md`'));
  const html = pageMd().use(autoDirPlugin).render('| שם |\n|---|\n| `מדריך-RTL.md` |');
  check('גם בתוך תא, והתא נשאר dir="auto"', /<td dir="auto" data-md-cell="short"><code dir="rtl">מדריך-RTL\.<bdi>md<\/bdi><\/code><\/td>/.test(html), html);
  const both = pageMd().use(sourceLines.plugin).use(autoDirPlugin).render('`מדריך-RTL.md` ו-`foo()`');
  check('יחד עם md-source-lines-plugin.js', /<code dir="rtl">מדריך-RTL\.<bdi>md<\/bdi><\/code>/.test(both) &&
    /<code dir="auto">foo\(\)<\/code>/.test(both), both);
}

console.log('הכלל: שורה באנגלית היא אותיות לטיניות בלי אף אות עברית');
{
  const { isLatinOnly } = pageWindow.RtlCode;
  // אות יוונית או קירילית נקראת משמאל לימין, ולכן היא לא מפריעה; וגם BOM בתחילת הקובץ, שיושב צמוד לצורות התצוגה של ערבית
  for (const text of ['It is short.', 'v2.0!', 'a', 'C++', '--flag', 'α is the first letter.', 'Привет means hello.', '\uFEFFIt is short.', 'Nice 😀.']) check(`${text} — באנגלית`, isLatinOnly(text) === true);
  for (const text of ['משפט בעברית.', 'CodeKeeper הוא כלי', 'A long English sentence with one א', '|---:|', '123.', '', null,
    // ``שׁ`` כתו אחד (U+FB2A), וכאות עם ניקוד; ומשפט בערבית עם מילה באנגלית
    'A \uFB2A.', 'A \u05E9\u05C1.', 'مرحبا Hello كيف']) {
    check(`${text} — לא`, isLatinOnly(text) === false);
  }
  // כל אות מכתב שנקרא מימין לשמאל, לפי טבלאות הכתבים של ה-Node שמריץ את הבדיקה
  const RTL_LETTER = /(?=\p{L})(?:\p{Script=Hebrew}|\p{Script=Arabic}|\p{Script=Syriac}|\p{Script=Thaana}|\p{Script=Nko}|\p{Script=Samaritan}|\p{Script=Mandaic}|\p{Script=Adlam}|\p{Script=Phoenician}|\p{Script=Hanifi_Rohingya})/u;
  const LTR_LETTER = /(?=\p{L})(?:\p{Script=Latin}|\p{Script=Greek}|\p{Script=Cyrillic})/u;
  const wrong = [];
  let rtlLetters = 0;
  for (let c = 0; c <= 0x10FFFF; c += 1) {
    if (c >= 0xD800 && c <= 0xDFFF) continue;
    const ch = String.fromCodePoint(c);
    const rtl = RTL_LETTER.test(ch);
    if (rtl) rtlLetters += 1;
    if ((rtl && isLatinOnly(`A ${ch}`)) || (LTR_LETTER.test(ch) && !isLatinOnly(`A ${ch}`))) wrong.push(c.toString(16));
  }
  check('כל אות מכתב שנקרא מימין לשמאל מזוהה, ואף אות לטינית, יוונית או קירילית לא', rtlLetters > 1000 && wrong.length === 0, wrong.slice(0, 20));
}

console.log('שורה באנגלית נעטפת ב-<bdi dir="ltr">, והבלוק שלה נשאר בלי dir');
{
  // כל התוספים שנוגעים בתוכן של שורה, בסדר ובאפשרויות של ``md_preview.html``.
  const md = pageMd().use(autoDirPlugin).use(emoji).use(taskLists, { label: true, enabled: true })
    .use(anchor, { permalink: anchor.permalink.linkInsideHeader({ symbol: '¶' }) });
  const LTR = (html) => `<bdi dir="ltr">${html}</bdi>`;
  const BOX = '<label><input class="task-list-item-checkbox" checked=""type="checkbox">';
  const PILCROW = '<a class="header-anchor" href="#what-is-it%3F">¶</a>';
  const cases = {
    'פסקה': ['It is short.', `<p>${LTR('It is short.')}</p>`],
    'כותרת — ה-¶ נשאר בחוץ, וה-id לא משתנה':
      ['# What is it?', `<h1 id="what-is-it%3F" tabindex="-1">${LTR('What is it?')} ${PILCROW}</h1>`],
    'פריט רשימה': ['- Item one.', `<ul>\n<li>${LTR('Item one.')}</li>\n</ul>`],
    'משימה — הצ\'קבוקס והרווח שאחריו בחוץ':
      ['- [x] Ship it!', `<ul class="contains-task-list">\n<li class="task-list-item enabled">${BOX} ${LTR('Ship it!')}</label></li>\n</ul>`],
    'ציטוט': ['> Quote me.', `<blockquote>\n<p>${LTR('Quote me.')}</p>\n</blockquote>`],
    'כל שורה בפסקה לבד': ['First line.\nשורה שנייה.\nThird one!',
      `<p>${LTR('First line.')}<br>\nשורה שנייה.<br>\n${LTR('Third one!')}</p>`],
    'גם אחרי ירידת שורה מפורשת': ['One.\\\nTwo.', `<p>${LTR('One.')}<br>\n${LTR('Two.')}</p>`],
    'הדגשה על שתי שורות באנגלית — נעטפות יחד': ['**Bold over\ntwo lines.**',
      `<p>${LTR('<strong>Bold over<br>\ntwo lines.</strong>')}</p>`],
    'הדגשה על שתי שורות, ובאחת עברית — בלי עטיפה': ['**Bold over\nשתי שורות.**',
      '<p><strong>Bold over<br>\nשתי שורות.</strong></p>'],
    'והשורות שלידה כן': ['Before.\n**Bold over\nשתי שורות.**\nAfter.',
      `<p>${LTR('Before.')}<br>\n<strong>Bold over<br>\nשתי שורות.</strong><br>\n${LTR('After.')}</p>`],
    'קוד בשורה נספר, ונשאר dir="auto"': ['`foo()`.', `<p>${LTR('<code dir="auto">foo()</code>.')}</p>`],
    'תמונה לבדה — הטקסט החלופי לא נספר': ['![Alt text](x.png)', '<p><img src="x.png" alt="Alt text"></p>'],
    'תא בטבלה — dir="auto" בלי עטיפה': ['| a |\n|---|\n| It is. |', '<table>\n<thead>\n<tr>\n<th dir="auto" data-md-cell="short">a</th>\n</tr>\n</thead>\n'
      + '<tbody>\n<tr>\n<td dir="auto" data-md-cell="short">It is.</td>\n</tr>\n</tbody>\n</table>'],
    'אות עברית אחת — בלי עטיפה': ['CodeKeeper הוא כלי לניהול קוד.', '<p>CodeKeeper הוא כלי לניהול קוד.</p>'],
    'בלי אותיות': ['2026: 100%.', '<p>2026: 100%.</p>'],
    'אימוג\'י הוא לא טקסט באנגלית': [':smile:', '<p>😄</p>'],
  };
  for (const [name, [source, expected]] of Object.entries(cases)) {
    const html = md.render(source).trim();
    check(name, html === expected, html);
  }
  // שורה שכולה תגיות, בלי שום טקסט: אין מה לעטוף, והיא חוזרת כמו שהיא
  const tagsOnly = pageMd();
  tagsOnly.core.ruler.after('inline', 'tags_only', (state) => {
    for (const token of state.tokens.filter((t) => t.type === 'inline')) {
      const tag = new state.Token('html_inline', '', 0);
      tag.content = '<input type="checkbox">';
      token.children = [tag];
    }
  });
  const only = tagsOnly.use(autoDirPlugin).render('x').trim();
  check('שורה שכולה html_inline', only === '<p><input type="checkbox"></p>', only);
  const code = md.render(BLOCKS);
  check('בלוק קוד — בלי עטיפה', !code.includes('<bdi'), code);
  check('md.renderInline — אין בלוק, ולכן אין שורה', md.renderInline('It is short.') === 'It is short.', md.renderInline('It is short.'));
}

console.log('הכלל: קישור הוא כתובת כשהטקסט המוצג שלו הוא הכתובת עצמה');
{
  const { isUrlLink } = pageWindow.RtlCode;
  const yes = [
    ['https://example.com/docs/', 'https://example.com/docs/'],
    // אותה כתובת, כשרק צד אחד מקודד: אותיות מול ``%D7%90``, רווח מול ``%20``, דומיין מול ``xn--``, ואותיות קטנות בקידוד
    ['https://example.com/אב/ג ד', 'https://example.com/%D7%90%D7%91/%D7%92%20%D7%93'],
    ['https://example.com/%d7%90', 'https://example.com/%D7%90'],
    ['https://דוגמה.קום/', 'https://xn--6dbbec0c.xn--9dbq2a/'],
    ['https://example.com', 'https://example.com/'],
    ['https://example.com/a|b', 'https://example.com/a%7Cb'],
    // קידוד שאינו UTF-8 נשאר כמו שהוא, ולא מפיל את ההשוואה
    ['https://example.com/%E9', 'https://example.com/%e9'],
  ];
  for (const [text, href] of yes) check(`${text} — כתובת`, isUrlLink(text, href) === true);
  const no = [
    ['התיעוד של Markdown.', 'https://example.com'], ['https://a.com', 'https://b.com'], ['https://a.com/x לקריאה', 'https://a.com/x'],
    // נתיב יחסי ושם קובץ: שם קובץ עברי מוצג לפי ``FileName``, עם הסיומת משמאל
    ['מדריך.md', 'מדריך.md'], ['docs/a.md', 'docs/a.md'], ['#סעיף', '#סעיף'],
    ['example.com', 'https://example.com'], ['', ''], ['', null], [null, null],
  ];
  for (const [text, href] of no) check(`${text} ← ${href} — לא`, isUrlLink(text, href) === false);
  // סביבה בלי ``URL`` נופלת בקול. אילו היא ענתה "לא כתובת", כל הבדיקות על כתובות היו עוברות בה בלי לבדוק כלום.
  const bare = loadInto({ window: {} }, ['utils/rtl-code.js']).RtlCode;
  let thrown = null;
  try { bare.isUrlLink('https://a.com', 'https://a.com'); } catch (e) { thrown = e.name; }
  check('בלי URL בסביבה — ReferenceError, ולא "לא כתובת"', thrown === 'ReferenceError', thrown);
}

console.log('הכלל: הכתובת מתחלקת במפרידים, וכל חלק עברי עומד לבדו');
{
  const { urlParts } = pageWindow.RtlCode;
  // ``[חלק]`` — קטע מימין לשמאל; כל השאר כמו שהוא.
  const dump = (text) => urlParts(text).map((p) => (p.rtl ? `[${p.text}]` : p.text)).join('·');
  const cases = {
    'https://example.com/docs/?a=1#b': 'https://example.com/docs/?a=1#b',
    'https://example.com/תחקור-איך-נבנה/אוטומציה-בקלות': 'https://example.com/·[תחקור-איך-נבנה]·/·[אוטומציה-בקלות]',
    'https://דוגמה.קום/א?ב=ג&ד=ה#ו': 'https://·[דוגמה]·.·[קום]·/·[א]·?·[ב]·=·[ג]·&·[ד]·=·[ה]·#·[ו]',
    'https://example.com/קובץ חדש.pdf': 'https://example.com/·[קובץ חדש]·.pdf',
    // מקף, קו תחתון, סוגריים ו-``+`` הם חלק מהמילים: החלק נקרא כיחידה אחת
    'https://he.wikipedia.org/wiki/תל_אביב_(עיר)': 'https://he.wikipedia.org/wiki/·[תל_אביב_(עיר)]',
    'https://example.com/?q=שלום+עולם': 'https://example.com/?q=·[שלום+עולם]',
    'https://example.com/Markdown-מדריך/x': 'https://example.com/·[Markdown-מדריך]·/x',
    'user@example.com': 'user@example.com',
    '': '',
  };
  for (const [text, expected] of Object.entries(cases)) {
    check(text || '(ריק)', dump(text) === expected, dump(text));
    check(`${text || '(ריק)'} — ובחיבור, אותו טקסט`, urlParts(text).map((p) => p.text).join('') === text);
  }
}

console.log('כתובות בשורת מקור, לעורך: אותם גבולות כמו בתצוגה, והחלקים העבריים בתוכן');
{
  const { urlIsolates } = pageWindow.RtlCode;
  // כמו ``dump`` שלמעלה, על שורה שלמה: ``{כתובת}``, ובתוכה ``[חלק עברי]``.
  const dump = (text) => {
    const at = {};
    urlIsolates(text).forEach(({ from, to, dir }) => {
      const [open, close] = dir === 'ltr' ? '{}' : '[]';
      at[from] = (at[from] || '') + open;
      at[to] = close + (at[to] || '');
    });
    return [...Array(text.length + 1).keys()].map((i) => (at[i] || '') + (text[i] || '')).join('');
  };
  const cases = {
    'ראו https://example.com/תחקור-איך/אוטומציה כאן': 'ראו {https://example.com/[תחקור-איך]/[אוטומציה]} כאן',
    '(ראו https://example.com/docs/).': '(ראו {https://example.com/docs/}).',
    '[https://a.com/א](https://a.com/א)': '[{https://a.com/[א]}]({https://a.com/[א]})',
    'https://a.com/תל_אביב_(עיר), ועוד': '{https://a.com/[תל_אביב_(עיר)]}, ועוד',
    '<https://a.com/x> ו-ftp://b.com/y': '<{https://a.com/x}> ו-{ftp://b.com/y}',
    // סימני Markdown צמודים, שבעורך הם טקסט על המסך: נשארים מחוץ לכתובת
    '**https://a.com/x/**': '**{https://a.com/x/}**', '`https://a.com/x/`': '`{https://a.com/x/}`', '|https://a.com/x/|ב|': '|{https://a.com/x/}|ב|',
    'abchttps://a.com': 'abchttps://a.com', 'https://': 'https://', 'example.com/א/': 'example.com/א/', '': '',
  };
  for (const [text, expected] of Object.entries(cases)) check(text || '(ריק)', dump(text) === expected, dump(text));
  check('null', urlIsolates(null).length === 0);

  // **מול מי שקובע מה קישור בתצוגה** (linkify-it, כמו שהעמודים מגדירים אותו): אותן כתובות ואותם גבולות. הקורפוס בלי סימני
  // Markdown צמודים ובלי נקודתיים בסוף — שם ההבדל מכוון, והוא במקרים שלמעלה.
  const { linkify } = pageMd();
  linkify.set({ fuzzyLink: false, fuzzyEmail: false });
  const corpus = [
    'ראו https://example.com/docs/.', '(ראו https://example.com/a)', '[https://a.com/א](https://a.com/א)', '[טקסט](https://a.com/x_(y))',
    'https://a.com/א?ב=ג&ד=[ה]#ו', '<https://a.com/x>', 'https://a.com/x, http://b.com/y; ftp://c.com/z!', 'HTTPS://A.com/X', 'https://a.com/x"y',
    '[1]: https://a.com/x "כותרת"', 'https://a.com:8080/x', 'https://a.com/x...', 'https://a.com/a)b', 'https://דוגמה.קום/א', 'ב-https://a.com/%D7%90',
    'abchttps://a.com', 'https://.',
  ];
  const found = corpus.map((text) => urlIsolates(text).filter((p) => p.dir === 'ltr').map(({ from, to }) => [from, to]));
  const theirs = corpus.map((text) => (linkify.match(text) || []).map((m) => [m.index, m.lastIndex]));
  const different = corpus.filter((_, i) => JSON.stringify(found[i]) !== JSON.stringify(theirs[i]));
  check('אותם גבולות כמו linkify-it', different.length === 0, different);
  check('וברוב השורות באמת יש כתובת', found.filter((f) => f.length).length > corpus.length / 2);

  // שורה שכולה כתובת אחת, שהעורך מצמיד לשמאל כשהיא נשברת: סביב הכתובת מותרים רווחים וסימנים בלבד.
  const { isUrlLine } = pageWindow.RtlCode;
  const alone = ['https://a.com/x', 'https://a.com/תחקור-איך/אוטומציה', '.https://a.com/x', 'https://a.com/א.', '  https://a.com/x  ', '**https://a.com/x**', '<https://a.com/x>', '(https://a.com/x)', '🔗 https://a.com/x'];
  const notAlone = ['ראו https://a.com/x', 'https://a.com/x כאן', 'See https://a.com/x', '1 https://a.com/x', '[כאן](https://a.com/x)', '[https://a.com/x](https://a.com/x)', 'https://a.com/x https://a.com/y', '| https://a.com/x |', 'https://', 'example.com/x', '...', ''];
  for (const text of alone) check(`שורה שהיא כתובת: ${text}`, isUrlLine(text) === true);
  for (const text of notAlone) check(`ולא: ${text || '(ריק)'}`, isUrlLine(text) === false);
  check('null אינו שורה שהיא כתובת', isUrlLine(null) === false);

  // לינארי: העורך שואל את זה על כל שורה גלויה, בכל הקלדה. גדילה פי 4 באורך לא מגדילה את הזמן הרבה יותר מפי 4.
  // הזמן הקצר מכמה ריצות, כדי שהפרעה חד-פעמית במכונה לא תיראה כמו גדילה.
  const time = (text) => Math.min(...Array.from({ length: 7 }, () => {
    const start = process.hrtime.bigint();
    urlIsolates(text);
    return Number(process.hrtime.bigint() - start);
  }));
  for (const unit of ['ahttps://', 'https://a.com/א/', 'https://((((', 'https://a.....']) {
    const growth = time(unit.repeat(40000)) / time(unit.repeat(10000));
    check(`זמן ליניארי: ${unit}`, growth < 10, growth);
  }
}

console.log('כתובת בקישור: קופסה משמאל לימין סביב הקישור, וכל חלק עברי ב-<bdi dir="rtl">');
{
  const md = pageMd().use(autoDirPlugin).use(emoji);
  const BOX = (href, html) => `<bdi class="url-link" dir="ltr"><a href="${href}">${html}</a></bdi>`;
  const RTL = (text) => `<bdi dir="rtl">${text}</bdi>`;
  const AB = 'https://example.com/%D7%90%D7%91/%D7%92%D7%93';
  const AB_HTML = `https://example.com/${RTL('אב')}/${RTL('גד')}`;
  const cases = {
    'חשופה, בתוך משפט': ['ראו https://example.com/docs/ כאן.', `ראו ${BOX('https://example.com/docs/', 'https://example.com/docs/')} כאן.`],
    'מקודדת — מוצגת מפוענחת, ומחולקת': [`ראו ${AB} כאן`, `ראו ${BOX(AB, AB_HTML)} כאן`],
    'עם %20': ['https://example.com/%D7%90%20%D7%91', BOX('https://example.com/%D7%90%20%D7%91', `https://example.com/${RTL('א ב')}`)],
    'בסוגריים משולשים': ['<https://example.com/אב/גד>', BOX(AB, AB_HTML)],
    'מפורשת — [כתובת](כתובת)': ['[https://example.com/אב/גד](https://example.com/אב/גד)', BOX(AB, AB_HTML)],
    'מפורשת, ומודגשת בתוך התווית': ['[**https://example.com/אב/גד**](https://example.com/אב/גד)', BOX(AB, `<strong>${AB_HTML}</strong>`)],
    // הטיפוגרף משנה את הטקסט של תווית מפורשת, ולכן הזיהוי רץ לפניו
    'מפורשת, עם -- שהטיפוגרף מחליף': ['[https://example.com/a--b](https://example.com/a--b)', BOX('https://example.com/a--b', 'https://example.com/a–b')],
    'מפורשת, עם תו בריחה וישות': ['[https://example.com/a\\_b?c&amp;d](https://example.com/a_b?c&d)',
      BOX('https://example.com/a_b?c&amp;d', 'https://example.com/a_b?c&amp;d')],
    'מייל': ['user@example.com', BOX('mailto:user@example.com', 'user@example.com')],
    'תווית רגילה — לא משתנה': ['[התיעוד של Markdown.](https://example.com)', '<a href="https://example.com">התיעוד של Markdown.</a>'],
    'כתובת אחת שמובילה לאחרת — תווית': ['[https://a.com](https://b.com)', '<a href="https://b.com">https://a.com</a>'],
    'קוד בתווית — תווית': ['[`https://a.com`](https://a.com)', '<a href="https://a.com"><code dir="auto">https://a.com</code></a>'],
    'כתובת ואחריה קוד בתווית — תווית': ['[https://a.com/`x`](https://a.com/)', '<a href="https://a.com/">https://a.com/<code dir="auto">x</code></a>'],
    'נתיב יחסי — תווית': ['[docs/a.md](docs/a.md)', '<a href="docs/a.md">docs/a.md</a>'],
    'שני קישורים בשורה': ['https://a.com/א ו-[ב](https://b.com)',
      `${BOX('https://a.com/%D7%90', `https://a.com/${RTL('א')}`)} ו-<a href="https://b.com">ב</a>`],
  };
  for (const [name, [source, expected]] of Object.entries(cases)) {
    const html = md.renderInline(source);
    check(name, html === expected, html);
    check(`${name} — הטקסט המוצג והיעד לא משתנים`, html.replace(/<\/?bdi[^>]*>/g, '') === pageMd().use(bareAutoDirPlugin).use(emoji).renderInline(source));
  }
  const cell = md.render('| כתובת |\n|---|\n| https://a.com/א/ |');
  check('בתא', cell.includes(`<td dir="auto" data-md-cell="short">${BOX('https://a.com/%D7%90/', `https://a.com/${RTL('א')}/`)}</td>`), cell);
  const english = md.render('See https://example.com/docs/.').trim();
  check('שורה באנגלית עם כתובת — שתי העטיפות',
    english === `<p><bdi dir="ltr">See ${BOX('https://example.com/docs/', 'https://example.com/docs/')}.</bdi></p>`, english);
}

console.log('ה-id של כותרת ותוכן העניינים זהים עם התוסף ובלעדיו');
{
  const source = '[[toc]]\n\n# What is it?\n\n## Use `foo()` now.\n\n### Mixed עברית https://example.com/א/ב\n\n#### **Bold** and [link](u).\n';
  const withPlugins = (md) => md.use(anchor, {}).use(tocDoneRight).render(source);
  const [mine, plain] = [withPlugins(pageMd().use(autoDirPlugin)), withPlugins(pageMd())];
  const ids = (html) => [...html.matchAll(/<h\d id="([^"]*)"/g)].map((m) => m[1]);
  const toc = (html) => (/<nav[\s\S]*<\/nav>/.exec(html) || [''])[0];
  check('ארבע כותרות, אותם מזהים', ids(mine).length === 4 && ids(mine).join() === ids(plain).join(), ids(mine));
  check('אותו תוכן עניינים', toc(mine).includes('What is it?') && toc(mine) === toc(plain), toc(mine));
}

console.log('שורה שנבנית כמחרוזת — כותרת של קופסה ופריט בתוכן העניינים (lineHtml)');
{
  const { lineHtml } = autoDirPlugin;
  const { escapeHtml } = pageMd().utils;
  check('באנגלית — עטופה', lineHtml('Read this!', escapeHtml) === '<bdi dir="ltr">Read this!</bdi>');
  check('בעברית — כמו שהיא', lineHtml('קראו את זה!', escapeHtml) === 'קראו את זה!');
  check('הטקסט עובר בריחה גם בתוך העטיפה', lineHtml('<img src=x>?', escapeHtml) === '<bdi dir="ltr">&lt;img src=x&gt;?</bdi>',
    lineHtml('<img src=x>?', escapeHtml));
  const toc = pageMd().use(anchor, {}).use(tocDoneRight, { format: (title) => lineHtml(title, escapeHtml) })
    .render('[[toc]]\n\n# What is it?\n\n# מה זה?');
  check('תוכן העניינים, עם אותה אפשרות כמו בעמודים', toc.includes('<a href="#what-is-it%3F"><bdi dir="ltr">What is it?</bdi></a>')
    && />מה זה\?<\/a>/.test(toc), toc);
  // שני הרנדררים שבונים קופסאות ותוכן עניינים — אף כותרת לא נכתבת עוד ישירות דרך ``escapeHtml``.
  for (const rel of [['templates', 'md_preview.html'], ['static', 'js', 'live-preview.js']]) {
    const src = fs.readFileSync(path.join(ROOT, 'webapp', ...rel), 'utf8');
    const name = rel[rel.length - 1];
    check(`${name}: שתי הכותרות דרך lineHtml`, (src.match(/\$\{lineHtml\(\s*title\s*\)\}/g) || []).length === 2);
    check(`${name}: תוכן העניינים דרך lineHtml`, /markdownitTocDoneRight, \{[^}]*format: lineHtml/.test(src));
  }
}

console.log('פסקה של אלפי שורות: העטיפה לא משנה את הטקסט');
{
  const lines = Array.from({ length: 20000 }, (_, i) => (i % 3 ? `Line ${i}.` : `שורה ${i}.`));
  const html = pageMd().use(autoDirPlugin).render(lines.join('\n'));
  check('כל השורות, לפי הסדר', html.replace(/<[^>]+>/g, '').trim() === lines.join('\n'), html.slice(0, 200));
  check('ורק השורות באנגלית עטופות', openTags(html, 'bdi').length === lines.filter((l) => l.startsWith('Line')).length);
}

console.log('בלוק קוד לא מקבל dir — הכיוון שלו נקבע ב-utils/rtl-code.js');
{
  const html = pageMd().use(autoDirPlugin).render(BLOCKS);
  const codes = openTags(html, 'code');
  check('שני בלוקים, גדר והזחה', codes.length === 2, codes);
  check('אף אחד מהם בלי dir', codes.every((tag) => !/\sdir=/.test(tag)), codes);
}

console.log('יחד עם md-source-lines-plugin.js, בכל סדר התקנה');
{
  const orders = {
    'auto-dir ואז source-lines': () => pageMd().use(autoDirPlugin).use(sourceLines.plugin),
    'source-lines ואז auto-dir': () => pageMd().use(sourceLines.plugin).use(autoDirPlugin),
  };
  for (const [name, make] of Object.entries(orders)) {
    const html = make().render(TABLE);
    const tds = openTags(html, 'td');
    const both = tds.filter((tag) => /\sdir="auto"/.test(tag) && /\sdata-row-line="\d+"/.test(tag) && /\sdata-col="\d+"/.test(tag));
    check(`${name}: כל ששת התאים נושאים dir, data-row-line ו-data-col`, tds.length === 6 && both.length === 6, tds);
  }
}

// ---------------------------------------------------------------------------
// הרנדרר של live-preview.js — אין כלל code_inline שמוחק את המאפיינים
// ---------------------------------------------------------------------------

function walk(dir, accept, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, accept, out);
    else if (accept(entry.name)) out.push(full);
  }
  return out;
}

const SOURCES = [
  ...walk(path.join(ROOT, 'webapp', 'templates'), (name) => name.endsWith('.html')),
  ...walk(path.join(ROOT, 'webapp', 'static'), (name) => name.endsWith('.js') && !name.endsWith('.bundle.js')),
];

/**
 * כמה כללי ``code_inline`` בטקסט מוחלפים ידנית (``rules.code_inline = ...``) בלי לקרוא ל-``renderAttrs``. כלל כזה
 * מוחק את ``dir`` שהתוסף כתב על הטוקן. הגוף נחתך עד ההשמה הבאה לכלל רינדור, או עד 1,500 תווים — מה שקודם.
 */
function codeInlineOffenders(src) {
  let count = 0;
  for (const match of src.matchAll(/rules\.code_inline\s*=(?!=)/g)) {
    const body = src.slice(match.index, match.index + 1500).split(/rules\.\w+\s*=(?!=)/)[1] || '';
    if (!/renderAttrs/.test(body)) count += 1;
  }
  return count;
}

console.log('אין בוובאפ כלל code_inline שאינו כותב את מאפייני הטוקן');
{
  const offenders = SOURCES.filter((file) => codeInlineOffenders(fs.readFileSync(file, 'utf8')) > 0)
    .map((file) => path.relative(ROOT, file));
  check('אין כלל code_inline שמוחק מאפיינים', offenders.length === 0, offenders);
}

// ---------------------------------------------------------------------------
// חיווט
// ---------------------------------------------------------------------------

console.log('חיווט: כל מקום שיוצר את markdown-it מתקין את התוסף');
{
  const sites = [];
  const missing = [];
  for (const file of SOURCES) {
    if (file === MODULE_PATH) continue;
    const src = fs.readFileSync(file, 'utf8');
    // שתי הצורות שבהן נוצר מופע: קריאה ישירה עם אפשרויות (``live-preview.js``, ``repo-browser.js``), והצורה של
    // ``md_preview.html``, שבוחרת בין ``window.markdownit`` לאובייקט גיבוי. הבדיקה על ``expected`` למטה תופסת צורה שלישית.
    const creates = (src.match(/\bwindow\.markdownit\s*\(\s*\{|\bwindow\.markdownit\s*\?\s*window\.markdownit\b/g) || []).length;
    if (!creates) continue;
    const rel = path.relative(ROOT, file);
    sites.push(rel);
    const installs = (src.match(/\.use\(\s*window\.MdAutoDirPlugin\s*\)/g) || []).length;
    if (installs < creates) missing.push(`${rel} (${creates} יצירות, ${installs} התקנות)`);
  }
  // בלי זה, סריקה שלא מצאה כלום — למשל אחרי שינוי בצורת הכתיבה — הייתה עוברת.
  const expected = [
    path.join('webapp', 'templates', 'md_preview.html'),
    path.join('webapp', 'static', 'js', 'live-preview.js'),
    path.join('webapp', 'static', 'js', 'repo-browser.js'),
  ];
  check('הסריקה מצאה את המקומות הידועים', expected.every((rel) => sites.includes(rel)), sites);
  check('כל מקום שיוצר את markdown-it מתקין את התוסף', missing.length === 0, missing);
}

console.log('חיווט: כל תבנית שמארחת רנדרר טוענת את התוסף');
{
  // התבניות שמארחות רנדרר הן אלה שטוענות את ``md-mark-plugin.js`` — התוסף האח, שכל הרנדררים מתקינים — ובנוסף כל
  // תבנית שטוענת את ``live-preview.js``, כדי שתבנית שתטען אותו בלי המארקר לא תיפול בין הכיסאות.
  const templates = walk(path.join(ROOT, 'webapp', 'templates'), (name) => name.endsWith('.html'));
  const hosts = [];
  const missing = [];
  for (const file of templates) {
    const src = fs.readFileSync(file, 'utf8');
    const mark = src.search(/<script[^>]*js\/md-mark-plugin\.js/);
    const live = src.search(/<script[^>]*js\/live-preview\.js/);
    if (mark < 0 && live < 0) continue;
    const rel = path.relative(ROOT, file);
    hosts.push(rel);
    const plugin = src.search(/<script[^>]*js\/md-auto-dir-plugin\.js'\) \}\}\?v=\{\{ static_version \}\}/);
    if (plugin < 0 || (live >= 0 && plugin > live)) missing.push(rel);
  }
  const expected = [
    path.join('webapp', 'templates', '_live_preview_scripts.html'),
    path.join('webapp', 'templates', 'files.html'),
    path.join('webapp', 'templates', 'md_preview.html'),
    path.join('webapp', 'templates', 'repo', 'base_repo.html'),
  ];
  check('הסריקה מצאה את התבניות הידועות', expected.every((rel) => hosts.includes(rel)), hosts);
  check('כולן טוענות את md-auto-dir-plugin.js עם ?v={{ static_version }}, לפני live-preview.js',
    missing.length === 0, missing);
}

console.log('חיווט: כל עמוד שטוען את התוסף מקבל את utils/file-name.js לפניו');
{
  // התוסף קורא את הפירוק של שם קובץ עברי מ-``window.FileName`` בזמן הרינדור. בלעדיו שם כזה מוצג עם הסיומת באמצע, ורק
  // אזהרה בקונסול אומרת למה. ``base.html`` טוען אותו ב-``<head>``, בלי ``defer`` — לפני כל בלוק של עמוד, ולכן לפני כל
  // סקריפט, דחוי או לא. כל תבנית שטוענת את התוסף יורשת מ-``base.html``, חוץ מה-partial ``_live_preview_scripts.html``:
  // כל מי שכולל אותו יורש מ-``base.html``, או טוען את ``file-name.js`` בעצמו לפני ה-include (עמוד הייצוא המעוצב).
  const templatesDir = path.join(ROOT, 'webapp', 'templates');
  const templates = walk(templatesDir, (name) => name.endsWith('.html'));
  const read = (file) => fs.readFileSync(file, 'utf8');
  const tagRe = (attrs) => new RegExp(`<script src="\\{\\{ url_for\\('static', filename='js/utils/file-name\\.js'\\) \\}\\}\\?v=\\{\\{ static_version \\}\\}"${attrs}></script>`);

  const base = read(path.join(templatesDir, 'base.html'));
  const headEnd = base.indexOf('</head>');
  const baseTag = tagRe('').exec(base);
  check('base.html טוען את file-name.js עם ?v=, בלי defer, בתוך <head>', !!baseTag && baseTag.index < headEnd,
    baseTag ? baseTag.index : 'לא נמצא');

  // יורש מ-``base.html``, ישירות או דרך תבנית ביניים (``base_boards.html``, ``repo/base_repo.html``).
  const extendsBase = (file, seen = new Set()) => {
    const m = /\{%\s*extends\s+"([^"]+)"\s*%\}/.exec(read(file));
    if (!m) return false;
    if (m[1] === 'base.html') return true;
    const parent = path.join(templatesDir, m[1]);
    return !seen.has(parent) && fs.existsSync(parent) && extendsBase(parent, new Set([...seen, parent]));
  };
  const hosts = [];
  const problems = [];
  for (const file of templates) {
    const src = read(file);
    if (src.search(/<script[^>]*js\/md-auto-dir-plugin\.js/) < 0) continue;
    const rel = path.relative(ROOT, file);
    hosts.push(rel);
    if (extendsBase(file)) continue;
    if (path.basename(file) !== '_live_preview_scripts.html') { problems.push(`${rel}: אינו יורש מ-base.html`); continue; }
    for (const includer of templates) {
      const isrc = read(includer);
      const inc = isrc.search(/\{%\s*include\s+"_live_preview_scripts\.html"\s*%\}/);
      if (inc < 0 || extendsBase(includer)) continue;
      const own = tagRe(' defer').exec(isrc) || tagRe('').exec(isrc);
      if (!own || own.index > inc) problems.push(`${path.relative(ROOT, includer)}: כולל את ${rel} בלי file-name.js לפניו`);
    }
  }
  const known = ['_live_preview_scripts.html', 'files.html', 'md_preview.html', path.join('repo', 'base_repo.html')]
    .map((name) => path.join('webapp', 'templates', name));
  check('הסריקה מצאה את התבניות הידועות', known.every((rel) => hosts.includes(rel)), hosts);
  check('בכולן file-name.js נטען לפני התוסף', problems.length === 0, problems);
}

console.log('חיווט: כל תבנית שטוענת את התוסף טוענת גם את utils/rtl-code.js, שממנו הוא קורא את הכלל של שורה באנגלית');
{
  const templates = walk(path.join(ROOT, 'webapp', 'templates'), (name) => name.endsWith('.html'));
  const hosts = templates.filter((file) => /<script[^>]*js\/md-auto-dir-plugin\.js/.test(fs.readFileSync(file, 'utf8')));
  const missing = hosts.filter((file) => !/<script[^>]*js\/utils\/rtl-code\.js'\) \}\}\?v=\{\{ static_version \}\}/.test(fs.readFileSync(file, 'utf8')));
  check('הסריקה מצאה את ארבע התבניות הידועות', hosts.length >= 4, hosts.map((f) => path.relative(ROOT, f)));
  check('בכולן rtl-code.js נטען', missing.length === 0, missing.map((f) => path.relative(ROOT, f)));
}

// ---------------------------------------------------------------------------
// בקרה: אותם מקרים בלי התוסף, ועם כלל code_inline כמו זה שהוסר. בדיקה שאינה נופלת שם אינה בודקת כלום.
// ---------------------------------------------------------------------------

console.log('בקרה — בלי התוסף');
{
  const md = pageMd();
  const codes = openTags(md.render(INLINE), 'code');
  check('קוד בשורה בלי dir', codes.length === 5 && codes.every((tag) => tag === '<code>'), codes);
  const html = md.render(TABLE);
  const cells = [...openTags(html, 'th'), ...openTags(html, 'td')];
  check('תאים בלי dir', cells.length === 9 && cells.every((tag) => !/\sdir=/.test(tag)), cells);
  check('שורה באנגלית בלי עטיפה', md.render('It is short.').trim() === '<p>It is short.</p>', md.render('It is short.'));
}

console.log('בקרה — התוסף בלי utils/rtl-code.js: שורה באנגלית וכתובת נשארות כמו שהן');
{
  const html = pageMd().use(bareAutoDirPlugin).render('It is short.').trim();
  check('בלי עטיפה', html === '<p>It is short.</p>', html);
  const link = pageMd().use(bareAutoDirPlugin).renderInline('https://example.com/א/ב');
  check('כתובת בלי קופסה', link === '<a href="https://example.com/%D7%90/%D7%91">https://example.com/א/ב</a>', link);
}

console.log('בקרה — התוסף בלי utils/file-name.js: שם קובץ עברי אינו מפורק, וכל השאר כמו תמיד');
{
  const md = pageMd().use(bareAutoDirPlugin);
  const out = md.renderInline('`מדריך-תצוגת-Markdown-RTL.md` ו-`foo()`');
  check('בלי <bdi>, ושני הקודים dir="auto"', out === '<code dir="auto">מדריך-תצוגת-Markdown-RTL.md</code> ו-<code dir="auto">foo()</code>', out);
}

console.log('בקרה — כלל code_inline שאינו כותב את המאפיינים, כמו זה שהוסר מ-live-preview.js');
{
  const md = pageMd().use(autoDirPlugin);
  md.renderer.rules.code_inline = (tokens, idx) => `<code class="inline-code">${md.utils.escapeHtml(tokens[idx].content)}</code>`;
  const codes = openTags(md.render(INLINE), 'code');
  check('dir נמחק, אף שהתוסף מותקן', codes.length === 5 && codes.every((tag) => !/\sdir=/.test(tag)), codes);
}

console.log('בקרה — הסורק של כללי code_inline מזהה כלל כזה, ולא כלל שכותב את המאפיינים');
{
  // הכלל שישב ב-``ensureRenderer`` עד התיקון, כלשונו. בלי הבקרה הזו, סורק שאינו מוצא כלום היה מאשר את עצמו.
  const removed = [
    'md.renderer.rules.code_inline = (tokens, idx, options, env, slf) => {',
    '  try {',
    "    const content = tokens[idx] && typeof tokens[idx].content === 'string' ? tokens[idx].content : '';",
    '    const escaped = escapeHtml(content);',
    '    return `<code class="inline-code">${escaped}</code>`;',
    '  } catch (_) {',
    "    return defaultInlineCode ? defaultInlineCode(tokens, idx, options, env, slf) : '';",
    '  }',
    '};',
  ].join('\n');
  check('הכלל שהוסר מזוהה', codeInlineOffenders(removed) === 1);
  const keeps = "md.renderer.rules.code_inline = (t, i, o, e, slf) => '<code' + slf.renderAttrs(t[i]) + '>' + x + '</code>';";
  check('כלל שכותב את המאפיינים אינו מזוהה', codeInlineOffenders(keeps) === 0);
}

console.log(`\n${passed} עברו, ${failed} נכשלו`);
if (failed) process.exit(1);
