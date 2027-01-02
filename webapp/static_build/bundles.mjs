// ההגדרות של esbuild לכל קובץ שנבנה מ-``webapp/static_build`` ונשמר בגיט — מקור אחד לסקריפטים שבונים
// (``build-md-preview.mjs``, ``build-cm.mjs``, ``build-home-notes.mjs``) ולטסט שמוודא שהקבצים שבריפו נבנו מהקוד שבריפו
// (``tests/static-bundles-fresh.test.js``).
//
// **למה הטסט.** שום דבר לא בונה את הקבצים האלה אוטומטית: בונים ביד ושומרים בגיט, והדפדפן מקבל את מה שנשמר. עד דצמבר
// 2026 כל טסט חיפש בתוך הבאנדל את השם שעניין אותו, והכיווץ מוחק שמות. עכשיו הטסט בונה בזיכרון ומשווה בייט-בייט, ולכן
// הוא תופס כל שינוי שלא נבנה, ומה שבודק את התוכן קורא את המקור.
//
// - **כיווץ** (``minify``). הקבצים יורדים לדפדפן כמו שהם, ובלעדיו הם גדולים פי שניים בערך.
// - ``absWorkingDir`` — שורש הריפו, תמיד: esbuild כותב בפלט נתיבים יחסית לתיקייה שממנה רצים (ב-CSS, שאינו מכווץ,
//   ``katex_inline_css`` ב-``webapp/markdown_editor.py`` מחפש אותם). כך אין הבדל מאיפה מריצים את הבנייה.
// - **Mermaid בקובץ משלו.** הוא רוב המשקל, ורוב המסמכים בלי תרשים. הוא נטען רק כשיש תרשים לצייר — ``loadMermaid``
//   ב-``webapp/static/js/markdown-deps.js``. התוסף ``mermaidLabelWrapFix`` מפיל בכוונה בנייה שאין בה Mermaid, ולכן הוא
//   רק כאן.
// - **highlight.js פעמיים.** הוא בתוך ``md_preview.bundle.js``, ולבדו ב-``code_tokens.bundle.js``: העמודים עם פתקים צריכים
//   רק את הזיהוי של הערות ומחרוזות, ולא את כל תצוגת המסמך. שניהם נבנים מאותה חבילה, ולכן הגרסה זהה.
// - **עמוד הבית — הסקריפט, העיצוב וגם ה-HTML של הפתקים.** הפתקים שם בנויים מהקבצים של הפתקים במוצר, ולכן שינוי במנוע,
//   ב-``note-paper.js`` או ב-``sticky-notes.css`` דורש גם ``npm run build-home``. הטסט אומר את זה.

import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { homeNotesTemplate as renderHomeNotes } from './home-notes/server-html.mjs';
import { mermaidLabelWrapFix } from './mermaid-label-wrap-fix.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const ROOT = path.resolve(HERE, '../..');

const source = (name) => path.join(HERE, name);
const output = (rel) => path.join(ROOT, 'webapp/static', rel);

const FONT_FILES = { '.ttf': 'file', '.woff': 'file', '.woff2': 'file', '.eot': 'file', '.svg': 'file' };
const BANNER = '/* Built by webapp/static_build. Do not edit directly. */';

/** מה שמשותף לכל קובצי ה-JS. */
const SCRIPT = {
  absWorkingDir: ROOT,
  bundle: true,
  format: 'iife',
  platform: 'browser',
  minify: true,
};

/** markdown-it עם התוספים, highlight.js ו-KaTeX. */
export const mdPreviewScript = {
  ...SCRIPT,
  entryPoints: [source('md-preview-entry.js')],
  outfile: output('js/md_preview.bundle.js'),
  target: ['es2019'],
  banner: { js: BANNER },
  sourcemap: true,
};

export const mermaidScript = {
  ...SCRIPT,
  entryPoints: [source('mermaid-entry.js')],
  outfile: output('js/mermaid.bundle.js'),
  target: ['es2019'],
  banner: { js: BANNER },
  // בלי מפת מקור: היא שוקלת כ-10MB, וזה קוד של ספרייה ולא שלנו.
  // תוויות ארוכות ב-Mermaid נחתכו ביחס פיקסלים שאינו שלם — ההסבר בראש mermaid-label-wrap-fix.mjs.
  plugins: [mermaidLabelWrapFix()],
};

/** highlight.js לזיהוי בלבד, בשביל בלוקי הקוד בפתקים. ההסבר בראש ``code-tokens-entry.js``. */
export const codeTokensScript = {
  ...SCRIPT,
  entryPoints: [source('code-tokens-entry.js')],
  outfile: output('js/code_tokens.bundle.js'),
  target: ['es2019'],
  banner: { js: BANNER },
  // בלי מפת מקור, כמו Mermaid: זה קוד של ספרייה ולא שלנו.
};

/** העורך. ההסבר — ``docs/webapp/editor.md``. */
export const codeMirrorScript = {
  ...SCRIPT,
  entryPoints: [source('codemirror.bundle.entry.mjs')],
  outfile: output('js/codemirror.local.js'),
  target: ['es2018'],
  legalComments: 'none',
  define: { 'process.env.NODE_ENV': JSON.stringify('production') },
};

/** הצבעים של highlight.js וה-CSS של KaTeX. לא מכווץ: ``katex_inline_css`` חותך ממנו לפי הערות הנתיב. */
export const mdPreviewStyles = {
  absWorkingDir: ROOT,
  entryPoints: [source('md-preview-style.css')],
  outfile: output('css/md_preview.bundle.css'),
  bundle: true,
  loader: { '.css': 'css', ...FONT_FILES },
  assetNames: 'fonts/[name]-[hash]',
  banner: { css: '/* Built for md_preview without CDN. Do not edit directly. */' },
  sourcemap: true,
};

/** עמוד הבית: המנוע והנייר של הפתקים, והעמוד עצמו. ההסבר — ``docs/webapp/home-page.rst``. */
export const homeNotesScript = {
  ...SCRIPT,
  entryPoints: [source('home-notes/entry.js')],
  outfile: output('js/home_notes.bundle.js'),
  // ``??=``, שדות פרטיים ו-``Array.at``: דפדפנים מ-2022 והלאה, כמו ה-CSS של העמוד.
  target: ['es2022'],
  banner: { js: BANNER },
};

/** העיצוב של עמוד הבית, עם הפתק כמו במוצר. קובצי הגופן נשארים איפה שהם: הכתובות שלהם יחסיות לתיקייה של הפלט. */
export const homeNotesStyles = {
  absWorkingDir: ROOT,
  entryPoints: [source('home-notes/entry.css')],
  outfile: output('css/home_notes.bundle.css'),
  bundle: true,
  minify: true,
  external: ['*.woff2'],
  banner: { css: BANNER },
};

/** ה-HTML של הפתקים. לא esbuild: המנוע רץ ב-node, והתוצאה היא תבנית של Jinja. */
export const homeNotesTemplate = {
  outfile: path.join(ROOT, 'webapp/templates/_home_notes.html'),
  render: () => renderHomeNotes(ROOT),
};
