// בונה את ``codemirror.local.js``, העורך. ההגדרות — ``bundles.mjs``; ההסבר על החבילה — ``docs/webapp/editor.md``.
// הרצה: ``npm run build-cm``, או ``node webapp/static_build/build-cm.mjs``.

import { build } from 'esbuild';
import { codeMirrorScript } from './bundles.mjs';

await build({ ...codeMirrorScript, logLevel: 'info' });
