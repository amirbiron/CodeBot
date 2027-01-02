// בונה את מה שעמוד הבית מגיש ונשמר בגיט: הסקריפט, העיצוב, וה-HTML של הפתקים. ההרצה: ``npm run build-home``.
import fs from 'node:fs';
import { build } from 'esbuild';
import { homeNotesScript, homeNotesStyles, homeNotesTemplate } from './bundles.mjs';

fs.writeFileSync(homeNotesTemplate.outfile, homeNotesTemplate.render());
await Promise.all([build(homeNotesScript), build(homeNotesStyles)]);
console.log('עמוד הבית נבנה');
