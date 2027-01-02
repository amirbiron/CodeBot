/**
 * הקבצים שנבנים מ-``webapp/static_build`` ונשמרים בגיט — ``md_preview.bundle.js``, ``mermaid.bundle.js``,
 * ``code_tokens.bundle.js``, ``codemirror.local.js``, ``md_preview.bundle.css``, ומה שעמוד הבית מגיש: ``home_notes.bundle.js``,
 * ``home_notes.bundle.css`` וה-HTML של הפתקים (``_home_notes.html``) — נבנו מהקוד שבריפו.
 *
 * הרצה:  node tests/static-bundles-fresh.test.js
 * (קובץ עצמאי שמריץ את הבדיקות בעצמו ויוצא בקוד 1 בכישלון: ``.github/workflows/ci.yml`` מריץ את
 *  ``tests/*.test.js`` בלולאה עם ``node "$f"``.)
 *
 * **למה.** איש לא בונה אותם אוטומטית: בונים ביד ודוחפים, והדפדפן מקבל את מה שנדחף. שינוי ב-entry, בתוסף של Mermaid, בהגדרות
 * של esbuild או בגרסה של ספרייה, בלי בנייה מחדש, היה עובר בשקט — והאתר היה רץ על קוד ישן. כאן כל קובץ נבנה בזיכרון,
 * באותן הגדרות (``bundles.mjs``), ומושווה בייט-בייט לזה שבריפו. ``node_modules`` שמור בגיט, ולכן זה רץ גם ב-CI.
 *
 * **ומי שנשען על זה.** הקבצים מכווצים, ושמות של פונקציות ומשתנים לא נשארים בהם. לכן בדיקות ששומרות על התוכן שלהם קוראות את
 * המקור: ``tests/md-preview-mermaid-label-wrap.test.js``, ``tests/test_mermaid_pie_legend_rule.py`` ו-
 * ``tests/rtl-code-editor-blocks.test.js``. מה שמחבר בין המקור לבין מה שהדפדפן מקבל הוא הקובץ הזה.
 *
 * נכשל? ``npm run build-md``, ``npm run build-cm`` או ``npm run build-home``, לפי הקובץ. **עמוד הבית נבנה מהקבצים של הפתקים
 * במוצר**, ולכן גם שינוי ב-``sticky-md-render.js``, ב-``note-paper.js`` או ב-``sticky-notes.css`` מפיל כאן עד ש-
 * ``npm run build-home`` רץ.
 */
import fs from 'fs';
import path from 'path';
import { build } from 'esbuild';
import {
  ROOT, codeMirrorScript, codeTokensScript, homeNotesScript, homeNotesStyles, homeNotesTemplate,
  mdPreviewScript, mdPreviewStyles, mermaidScript,
} from '../webapp/static_build/bundles.mjs';

let passed = 0;
let failed = 0;

function report(name, error) {
  if (error) {
    failed += 1;
    console.log(`  ✗ ${name}\n      ${error}`);
  } else {
    passed += 1;
    console.log(`  ✓ ${name}`);
  }
}

console.log('static-bundles-fresh:');

const BUNDLES = [
  [mdPreviewScript, 'npm run build-md'],
  [mermaidScript, 'npm run build-md'],
  [codeTokensScript, 'npm run build-md'],
  [mdPreviewStyles, 'npm run build-md'],
  [codeMirrorScript, 'npm run build-cm'],
  [homeNotesScript, 'npm run build-home'],
  [homeNotesStyles, 'npm run build-home'],
];

await Promise.all(BUNDLES.map(async ([options, command]) => {
  // כל מה שהבנייה כותבת: הקובץ עצמו, מפת המקור, ובגיליון העיצוב גם הגופנים.
  const { outputFiles } = await build({ ...options, write: false, logLevel: 'silent' });
  const stale = outputFiles
    .filter((file) => !fs.existsSync(file.path) || !fs.readFileSync(file.path).equals(Buffer.from(file.contents)))
    .map((file) => path.relative(ROOT, file.path));
  report(path.basename(options.outfile), stale.length ? `לא נבנה מחדש: ${stale.join(', ')} — ${command}` : null);
}));

// ה-HTML של הפתקים בעמוד הבית: המנוע רץ כאן על ``content.mjs``, והתוצאה מושווית לתבנית שבגיט.
report(path.basename(homeNotesTemplate.outfile),
  fs.readFileSync(homeNotesTemplate.outfile, 'utf8') === homeNotesTemplate.render()
    ? null : `לא נבנה מחדש: ${path.relative(ROOT, homeNotesTemplate.outfile)} — npm run build-home`);

// בקרה: ההשוואה מסוגלת ליפול. אותה בנייה עם שינוי אחד בהגדרות נותנת קובץ אחר.
{
  const { outputFiles } = await build({
    ...mdPreviewScript, banner: { js: '/* changed */' }, write: false, logLevel: 'silent',
  });
  const script = outputFiles.find((file) => file.path === mdPreviewScript.outfile);
  let problem = null;
  if (!script) problem = `הבנייה לא כתבה את ${path.relative(ROOT, mdPreviewScript.outfile)}`;
  else if (fs.readFileSync(script.path).equals(Buffer.from(script.contents))) problem = 'הקובץ יצא זהה, וההשוואה לא בודקת כלום';
  report('בקרה — שינוי בהגדרות של הבנייה נתפס', problem);
}

console.log(`\n${passed} עברו, ${failed} נכשלו`);
process.exit(failed === 0 ? 0 : 1);
