// בונה את הקבצים של תצוגת ה-Markdown: ``md_preview.bundle.js``, ``mermaid.bundle.js`` ו-``md_preview.bundle.css``, ואת
// הזיהוי של הערות ומחרוזות לבלוקי הקוד בפתקים, ``code_tokens.bundle.js``.
// ההגדרות וההסבר — ``bundles.mjs``. הרצה: ``npm run build-md``, או ``node webapp/static_build/build-md-preview.mjs``.

import { build } from 'esbuild';
import { codeTokensScript, mdPreviewScript, mdPreviewStyles, mermaidScript } from './bundles.mjs';

for (const options of [mdPreviewScript, mermaidScript, mdPreviewStyles, codeTokensScript]) {
  await build({ ...options, logLevel: 'info' });
}
