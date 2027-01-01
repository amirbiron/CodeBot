// This entry imports libraries and exposes them on window: תצוגת המסמך (md_preview.html) והרנדרר של live-preview.js.
// Mermaid לא כאן: הוא נבנה לקובץ משלו (mermaid-entry.js), שנטען רק כשיש תרשים לצייר.
import MarkdownIt from 'markdown-it';
import { full as markdownItEmoji } from 'markdown-it-emoji';
import markdownItTaskLists from 'markdown-it-task-lists';
import markdownItAnchor from 'markdown-it-anchor';
import markdownItFootnote from 'markdown-it-footnote';
import markdownItTocDoneRight from 'markdown-it-toc-done-right';
import markdownItContainer from 'markdown-it-container';
import markdownItAdmonition from 'markdown-it-admonition';
import hljs from 'highlight.js/lib/common';
// KaTeX: md-math-plugin.js calls katex.renderToString while markdown-it renders; CSS is bundled separately
import katex from 'katex';

// Expose on window to keep template logic intact
if (typeof window !== 'undefined') {
  window.markdownit = (opts) => new MarkdownIt(opts);
  window.markdownitEmoji = markdownItEmoji;
  window.markdownitTaskLists = markdownItTaskLists;
  window.markdownitAnchor = markdownItAnchor;
  window.markdownitFootnote = markdownItFootnote;
  window.markdownitTocDoneRight = markdownItTocDoneRight;
  window.markdownitContainer = markdownItContainer;
  window.markdownitAdmonition = markdownItAdmonition;
  window.hljs = hljs;
  window.katex = katex;
}
