// Mermaid והתצורה של האתר, בקובץ משלהם (``mermaid.bundle.js``) שנטען רק כשיש תרשים לצייר: ``loadMermaid``
// ב-``webapp/static/js/markdown-deps.js``. שניהם כאן יחד, ולכן כל מי שיש לו ``window.mermaid`` יש לו גם את התצורה.
import mermaid from 'mermaid';
// התצורה של Mermaid באתר — ההסבר ב-mermaid-site-config.mjs
import { mermaidSiteConfig } from './mermaid-site-config.mjs';

if (typeof window !== 'undefined') {
  window.mermaid = mermaid;
  window.mermaidSiteConfig = mermaidSiteConfig;
}
