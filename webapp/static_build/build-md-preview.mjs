// בונה את הקבצים של תצוגת ה-Markdown: ``md_preview.bundle.js``, ``mermaid.bundle.js`` ו-``md_preview.bundle.css``.
// ההגדרות וההסבר — ``bundles.mjs``. הרצה: ``npm run build-md``, או ``node webapp/static_build/build-md-preview.mjs``.

import { build } from 'esbuild';
import { mdPreviewScript, mdPreviewStyles, mermaidScript } from './bundles.mjs';

for (const options of [mdPreviewScript, mermaidScript, mdPreviewStyles]) {
  await build({ ...options, logLevel: 'info' });
}
