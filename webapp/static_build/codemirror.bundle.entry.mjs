import { EditorState, Compartment, Prec, RangeSetBuilder } from '@codemirror/state';
import { EditorView, keymap, drawSelection, dropCursor, highlightSpecialChars, highlightActiveLine, highlightActiveLineGutter, rectangularSelection, crosshairCursor, lineNumbers, Decoration, Direction, ViewPlugin } from '@codemirror/view';
import { history, defaultKeymap, historyKeymap, undo, redo, undoDepth, redoDepth } from '@codemirror/commands';
import { foldGutter, foldKeymap, bracketMatching, syntaxHighlighting, HighlightStyle, syntaxTree } from '@codemirror/language';
import { highlightSelectionMatches, searchKeymap } from '@codemirror/search';
import { autocompletion, completionKeymap, closeBrackets, closeBracketsKeymap } from '@codemirror/autocomplete';
import { MergeView } from '@codemirror/merge';
import { classHighlighter, tags } from '@lezer/highlight';

// Languages
import { python } from '@codemirror/lang-python';
import { javascript } from '@codemirror/lang-javascript';
import { html } from '@codemirror/lang-html';
import { css } from '@codemirror/lang-css';
import { sql } from '@codemirror/lang-sql';
import { json } from '@codemirror/lang-json';
import { markdown } from '@codemirror/lang-markdown';
import { xml } from '@codemirror/lang-xml';
import { LanguageDescription } from '@codemirror/language';

// 🎨 LanguageDescription list for nested code blocks in Markdown
const codeLanguages = [
  LanguageDescription.of({
    name: 'python',
    alias: ['py', 'python3'],
    extensions: ['py', 'pyw'],
    load: () => Promise.resolve(python()),
  }),
  LanguageDescription.of({
    name: 'javascript',
    alias: ['js', 'node'],
    extensions: ['js', 'mjs', 'cjs'],
    load: () => Promise.resolve(javascript()),
  }),
  LanguageDescription.of({
    name: 'typescript',
    alias: ['ts'],
    extensions: ['ts', 'tsx'],
    load: () => Promise.resolve(javascript({ typescript: true })),
  }),
  LanguageDescription.of({
    name: 'html',
    alias: ['htm'],
    extensions: ['html', 'htm'],
    load: () => Promise.resolve(html()),
  }),
  LanguageDescription.of({
    name: 'css',
    extensions: ['css'],
    load: () => Promise.resolve(css()),
  }),
  LanguageDescription.of({
    name: 'json',
    extensions: ['json'],
    load: () => Promise.resolve(json()),
  }),
  LanguageDescription.of({
    name: 'sql',
    extensions: ['sql'],
    load: () => Promise.resolve(sql()),
  }),
  LanguageDescription.of({
    name: 'xml',
    extensions: ['xml', 'xsl', 'xsd'],
    load: () => Promise.resolve(xml()),
  }),
];

// Theme
import { oneDark } from '@codemirror/theme-one-dark';

// ==========================================
// 🎨 Dynamic HighlightStyle from syntax_colors
// ==========================================

/**
 * מיפוי שמות tags מה-JSON ל-tags objects של @lezer/highlight
 * תואם ל-VSCODE_TO_CM_TAG ב-theme_parser_service.py
 */
const TAG_NAME_MAP = {
  // Comments
  comment: tags.comment,
  lineComment: tags.lineComment,
  blockComment: tags.blockComment,
  docComment: tags.docComment,
  
  // Strings
  string: tags.string,
  'special(string)': tags.special(tags.string),
  regexp: tags.regexp,
  escape: tags.escape,
  character: tags.character,
  
  // Keywords
  keyword: tags.keyword,
  controlKeyword: tags.controlKeyword,
  moduleKeyword: tags.moduleKeyword,
  definitionKeyword: tags.definitionKeyword,
  operatorKeyword: tags.operatorKeyword,
  modifier: tags.modifier,
  unit: tags.unit,
  
  // Functions & Variables
  variableName: tags.variableName,
  'local(variableName)': tags.local(tags.variableName),
  'definition(variableName)': tags.definition(tags.variableName),
  'constant(variableName)': tags.constant(tags.variableName),
  'function(variableName)': tags.function(tags.variableName),
  // 🔑 CodeMirror Python parser משתמש ב-function(definition(...)) לא definition(function(...))!
  'function(definition(variableName))': tags.function(tags.definition(tags.variableName)),
  'definition(function(variableName))': tags.definition(tags.function(tags.variableName)),  // fallback
  'standard(function(variableName))': tags.standard(tags.function(tags.variableName)),
  'special(function(variableName))': tags.special(tags.function(tags.variableName)),
  // Properties שנקראים כפונקציות (method calls)
  'function(propertyName)': tags.function(tags.propertyName),
  self: tags.self,
  
  // Types & Classes
  typeName: tags.typeName,
  className: tags.className,
  namespace: tags.namespace,
  'standard(typeName)': tags.standard(tags.typeName),
  'standard(className)': tags.standard(tags.className),
  'definition(className)': tags.definition(tags.className),
  macroName: tags.macroName,
  
  // Constants & Numbers
  atom: tags.atom,
  bool: tags.bool,
  number: tags.number,
  integer: tags.integer,
  float: tags.float,
  null: tags.null,
  
  // Operators
  operator: tags.operator,
  definitionOperator: tags.definitionOperator,
  compareOperator: tags.compareOperator,
  logicOperator: tags.logicOperator,
  arithmeticOperator: tags.arithmeticOperator,
  bitwiseOperator: tags.bitwiseOperator,
  
  // Properties & Attributes
  propertyName: tags.propertyName,
  'definition(propertyName)': tags.definition(tags.propertyName),
  attributeName: tags.attributeName,
  
  // Tags (HTML/XML)
  tagName: tags.tagName,
  angleBracket: tags.angleBracket,
  
  // Punctuation
  punctuation: tags.punctuation,
  separator: tags.separator,
  bracket: tags.bracket,
  brace: tags.brace,
  paren: tags.paren,
  squareBracket: tags.squareBracket,
  
  // Markup
  heading: tags.heading,
  heading1: tags.heading1,
  heading2: tags.heading2,
  strong: tags.strong,
  emphasis: tags.emphasis,
  link: tags.link,
  quote: tags.quote,
  list: tags.list,
  monospace: tags.monospace,
  inserted: tags.inserted,
  deleted: tags.deleted,
  changed: tags.changed,
  
  // Special
  meta: tags.meta,
  processingInstruction: tags.processingInstruction,
  labelName: tags.labelName,
  content: tags.content,
  url: tags.url,
  invalid: tags.invalid,
};

/**
 * מיפוי Fallback - אם tag מורכב חסר, נשתמש ב-base tag
 * לדוגמה: אם אין function(variableName), נשתמש בצבע של variableName
 */
const FALLBACK_MAP = {
  'function(variableName)': 'variableName',
  'function(definition(variableName))': 'variableName',
  'definition(function(variableName))': 'variableName',
  'standard(function(variableName))': 'variableName',
  'special(function(variableName))': 'variableName',
  'local(variableName)': 'variableName',
  'constant(variableName)': 'variableName',
  'definition(variableName)': 'variableName',
  'function(propertyName)': 'propertyName',
  'definition(propertyName)': 'propertyName',
  'definition(className)': 'className',
  'standard(className)': 'className',
  'standard(typeName)': 'typeName',
  'bool': 'atom',
  'null': 'atom',
  'integer': 'number',
  'float': 'number',
  'controlKeyword': 'keyword',
  'definitionKeyword': 'keyword',
  'moduleKeyword': 'keyword',
  'operatorKeyword': 'keyword',
  'definitionOperator': 'operator',
  'compareOperator': 'operator',
  'logicOperator': 'operator',
  'arithmeticOperator': 'operator',
  'lineComment': 'comment',
  'blockComment': 'comment',
  'docComment': 'comment',
  'special(string)': 'string',
  'regexp': 'string',
};

/**
 * יוצר HighlightStyle דינמי מנתוני syntax_colors מה-JSON
 * עם fallback חכם ל-tags חסרים
 */
function createDynamicHighlightStyle(syntaxColors) {
  if (!syntaxColors || typeof syntaxColors !== 'object') {
    return null;
  }
  
  const specs = [];
  const processedTags = new Set();
  
  // שלב 1: הוספת כל הצבעים שהוגדרו במפורש
  for (const [tagName, style] of Object.entries(syntaxColors)) {
    const tag = TAG_NAME_MAP[tagName];
    if (!tag) {
      const simpleTag = tags[tagName];
      if (simpleTag) {
        specs.push({ tag: simpleTag, ...style });
        processedTags.add(tagName);
      }
      continue;
    }
    
    specs.push({ tag, ...style });
    processedTags.add(tagName);
  }
  
  // שלב 2: הוספת fallbacks עבור tags חסרים
  for (const [derivedTag, baseTag] of Object.entries(FALLBACK_MAP)) {
    // אם ה-derived tag לא הוגדר, אבל ה-base tag כן - נשתמש בצבע של ה-base
    if (!processedTags.has(derivedTag) && syntaxColors[baseTag]) {
      const tag = TAG_NAME_MAP[derivedTag];
      if (tag) {
        specs.push({ tag, ...syntaxColors[baseTag] });
      }
    }
  }
  
  if (specs.length === 0) {
    return null;
  }
  
  console.log('[CM Bundle] Created HighlightStyle with', specs.length, 'rules (including fallbacks)');
  return HighlightStyle.define(specs);
}

/**
 * מחזיר את syntax_colors מה-JSON element בדף
 */
function getSyntaxColorsFromPage() {
  if (typeof document === 'undefined') return null;
  
  // Shared theme has priority over custom theme
  const el = document.getElementById('shared-syntax-colors-data')
          || document.getElementById('syntax-colors-data');
  if (!el) return null;
  
  try {
    return JSON.parse(el.textContent || '{}');
  } catch (e) {
    console.warn('[CM Bundle] Failed to parse syntax-colors-data:', e);
    return null;
  }
}

// שמירת ה-HighlightStyle הדינמי + hash לזיהוי שינויים
let cachedDynamicHighlighter = null;
let cachedSyntaxColorsHash = null;

/**
 * יוצר hash פשוט מה-syntax colors לזיהוי שינויים
 */
function hashSyntaxColors(syntaxColors) {
  if (!syntaxColors) return null;
  try {
    return JSON.stringify(syntaxColors);
  } catch {
    return null;
  }
}

/**
 * מאפס את ה-cache של ה-syntax highlighter (לשימוש כש-theme משתנה)
 */
function invalidateSyntaxHighlighterCache() {
  cachedDynamicHighlighter = null;
  cachedSyntaxColorsHash = null;
  console.log('[CM Bundle] Syntax highlighter cache invalidated');
}

/**
 * מחזיר את ה-syntax highlighter המתאים לערכה הנוכחית
 */
function getSyntaxHighlighter() {
  if (typeof document === 'undefined') {
    return syntaxHighlighting(classHighlighter);
  }
  
  const htmlTheme = document.documentElement.getAttribute('data-theme');
  
  // אם זו ערכה מותאמת - נסה ליצור HighlightStyle דינמי
  if (htmlTheme === 'custom') {
    const syntaxColors = getSyntaxColorsFromPage();
    const currentHash = hashSyntaxColors(syntaxColors);
    
    // בדיקה אם הנתונים השתנו מאז ה-cache האחרון
    if (cachedDynamicHighlighter !== null && currentHash === cachedSyntaxColorsHash) {
      return cachedDynamicHighlighter;
    }
    
    // נתונים חדשים או שונים - יצירת highlighter חדש
    if (syntaxColors && Object.keys(syntaxColors).length > 0) {
      const dynamicStyle = createDynamicHighlightStyle(syntaxColors);
      if (dynamicStyle) {
        cachedDynamicHighlighter = syntaxHighlighting(dynamicStyle);
        cachedSyntaxColorsHash = currentHash;
        console.log('[CM Bundle] Using dynamic HighlightStyle with', Object.keys(syntaxColors).length, 'colors');
        return cachedDynamicHighlighter;
      }
    }
    
    // fallback to classHighlighter
    cachedDynamicHighlighter = syntaxHighlighting(classHighlighter);
    cachedSyntaxColorsHash = currentHash;
    return cachedDynamicHighlighter;
  }
  
  // ערכות רגילות - classHighlighter (CSS overrides)
  return syntaxHighlighting(classHighlighter);
}

// ``gutters: false`` — בלי העמודה שבצד הטקסט: בלי מספרי שורות ובלי חיצי קיפול (קיצורי הקיפול במקלדת נשארים).
// העורך הציבורי (האפשרות gutters של EditorManager). ``basicSetup`` הוא ברירת המחדל, עם העמודה.
function createBasicSetup({ gutters = true } = {}) {
  return [
    ...(gutters ? [lineNumbers(), highlightActiveLineGutter()] : []),
    highlightSpecialChars(),
    history(),
    ...(gutters ? [foldGutter()] : []),
    drawSelection(),
    dropCursor(),
    EditorState.allowMultipleSelections.of(true),
    bracketMatching(),
    closeBrackets(),
    autocompletion(),
    rectangularSelection(),
    crosshairCursor(),
    highlightActiveLine(),
    highlightSelectionMatches(),
    // 🎨 classHighlighter כ-fallback - ערכות מותאמות משתמשות ב-dynamic HighlightStyle
    syntaxHighlighting(classHighlighter),
    keymap.of([
      ...closeBracketsKeymap,
      ...defaultKeymap,
      ...searchKeymap,
      ...historyKeymap,
      ...foldKeymap,
      ...completionKeymap
    ])
  ];
}

const basicSetup = createBasicSetup();

const languageCompartment = new Compartment();
const themeCompartment = new Compartment();

function getLanguageSupport(name) {
  switch (String(name || '').toLowerCase()) {
    case 'python': return python();
    case 'javascript': return javascript();
    case 'typescript': return javascript({ typescript: true });
    case 'html': return html();
    case 'css': return css();
    case 'sql': return sql();
    case 'json': return json();
    // 🎨 Markdown with nested code block highlighting
    case 'markdown':
    case 'md':
      return markdown({ codeLanguages });
    case 'xml': return xml();
    default: return [];
  }
}

// 🧭 כיוון: הכל מימין לשמאל, חוץ מקוד (rtlExceptCodeBlocks)
// העורך של מסמכי Markdown — העורך הציבורי, ועמודי העריכה וההעלאה כשהשפה היא Markdown (האפשרות textDirection של
// EditorManager): כל העורך מימין לשמאל — ``codemirror-container--rtl`` ב-codemirror-custom.css — ורק שורות קוד משמאל לימין. בלוק קוד הוא
// הצומת ``FencedCode`` (בין ``` ``` ```, כולל שורות הגדר) או ``CodeBlock`` (שורות מוזחות) בעץ התחביר של
// @lezer/markdown, כלומר מה שהמנתח של Markdown בעורך כבר זיהה, ולא ביטוי משלנו. perLineTextDirection גורם
// ל-CodeMirror לקרוא את הכיוון של כל שורה בנפרד, כך שהסמן, הבחירה והחצים עוקבים אחריו.
//
// אילו שורות של הבלוק הן קוד — לא כאן: ``ltrLines(text, fenceLines)`` מגיעה מבחוץ, והיא הכלל של התצוגה החיה
// (``RtlCode.codeBlockLtrLines`` ב-utils/rtl-code.js, ש-editor-manager.js מעביר). בלוק עם הסבר בעברית ובלי שפה נשאר
// מימין, כמו בתצוגה. עותק של הכלל בחבילה היה נבנה ונפרס בנפרד מהמקור, ומתרחק ממנו. בלי הפונקציה — כל הבלוק משמאל.
//
// ההכרעה היא על הבלוק כולו, גם כשרק חלק ממנו על המסך: לפי החלק הגלוי, בלוק ארוך היה מחליף צד בזמן גלילה.
//
// עד אוקטובר 2026 כל שורה קיבלה dir="auto", כלומר כיוון לפי האות החזקה הראשונה בה — ושורות שמתחילות באות
// לטינית או בלי אותיות בכלל (``- [x] משימה``, ``|---:|:---:|``, קישור באנגלית בתוכן עניינים) יצאו משמאל לימין
// בתוך מסמך עברי.
const LTR_CODE_LINE = Decoration.line({ attributes: { dir: 'ltr' } });
const CODE_BLOCK_NODES = new Set(['FencedCode', 'CodeBlock']);

// כמה משורות הבלוק הן גדר, לפי המנתח: הפותחת והסוגרת הן ``CodeMark``, והסוגרת היא הילד האחרון של הצומת
function fenceLineCount({ name, node: { firstChild, lastChild } }) {
  if (name !== 'FencedCode') return 0;
  return lastChild.name === 'CodeMark' && lastChild.from !== firstChild.from ? 2 : 1;
}

const wholeBlockIsLtr = (text) => [{ from: 0, to: text.split('\n').length }];

function buildCodeBlockDirection(view, ltrLines) {
  const builder = new RangeSetBuilder();
  const tree = syntaxTree(view.state);
  const doc = view.state.doc;
  let lastLine = 0;
  let block = null; // הבלוק האחרון שהוכרע: בלוק שנפרש על כמה טווחים גלויים נשאל פעם אחת
  for (const { from, to } of view.visibleRanges) {
    tree.iterate({
      from,
      to,
      enter(node) {
        if (!CODE_BLOCK_NODES.has(node.name)) return undefined;
        if (!block || block.from !== node.from) {
          const ranges = ltrLines(doc.sliceString(node.from, node.to), fenceLineCount(node));
          block = { from: node.from, firstLine: doc.lineAt(node.from).number, ranges };
        }
        const firstVisible = doc.lineAt(Math.max(node.from, from)).number;
        const lastVisible = doc.lineAt(Math.min(node.to, to)).number;
        for (const range of block.ranges) {
          const last = Math.min(lastVisible, block.firstLine + range.to - 1);
          for (let n = Math.max(firstVisible, lastLine + 1, block.firstLine + range.from); n <= last; n += 1) {
            const line = doc.line(n);
            builder.add(line.from, line.from, LTR_CODE_LINE);
            lastLine = n;
          }
        }
        return false;
      },
    });
  }
  return builder.finish();
}

const codeBlockDirectionPlugin = (ltrLines) => ViewPlugin.fromClass(class {
  constructor(view) {
    this.decorations = buildCodeBlockDirection(view, ltrLines);
  }

  update(update) {
    // גם כשהעץ התקדם בלי שינוי בטקסט: המנתח עובד ברקע, ובלוק שעוד לא פוענח מקבל את הכיוון שלו כשהוא מגיע
    if (update.docChanged || update.viewportChanged || syntaxTree(update.startState) !== syntaxTree(update.state)) {
      this.decorations = buildCodeBlockDirection(update.view, ltrLines);
    }
  }
}, { decorations: (value) => value.decorations });

// שורה באנגלית: הסדר בתוך השורה משמאל לימין, כדי שהנקודה תישאר בסוף המשפט, והשורה עצמה נשארת מימין לשמאל ומיושרת לימין.
// איזו שורה היא "באנגלית" — לא כאן: ``isLatinOnly`` מגיעה מבחוץ, והיא הכלל של התצוגה (``RtlCode.isLatinOnly`` ב-
// utils/rtl-code.js), מאותה סיבה כמו ``ltrLines`` שלמעלה.
//
// הסימון מתחיל אחרי סימני ה-Markdown שבתחילת השורה, והם נשארים בקצה הימני, כמו בשורה בעברית. שתי שורות לא מסומנות:
// שורה של בלוק קוד, שהכיוון שלה נקבע למעלה; ושורה שיש בה ``|``, כי היא יכולה להיות שורה של טבלה, וסידור של השורה כולה
// משמאל לימין היה הופך את סדר העמודות. לפי ``|`` ולא לפי המנתח: הוא לא מכיר טבלאות (``markdown()`` בלי GFM), ולפי שורת
// ההפרדה הכותרת של טבלה הייתה קופצת מצד לצד ברגע שמקלידים אותה.
//
// ``bidiIsolate`` ו-``bidiIsolatedRanges`` — כדי ש-CodeMirror ידע על הבידוד, ולא רק הדפדפן: בלעדיהם הסמן, החצים והלחיצה
// מחושבים לפי סדר אחר ממה שמצויר. ``outerDecorations`` — כדי שהסימון יעטוף את ההדגשות של השורה ולא ייחתך על ידן.
// מקור: @codemirror/view 6.38.6, ``MarkDecorationSpec.bidiIsolate``, ``EditorView.bidiIsolatedRanges`` ו-``EditorView.outerDecorations``.
//
// **וכתובת, בכל שורה אחרת:** ``https://example.com/docs/`` בתוך משפט בעברית משמאל לימין, וכל חלק עברי בכתובת מימין לשמאל
// בתוכה, כמו בתצוגה. איפה הכתובות ואיך הן מתחלקות — ``urlIsolates`` מגיעה מבחוץ (``RtlCode.urlIsolates``). קטע בתוך קטע
// נתמך: ``getIsolatedRanges`` ב-@codemirror/view בונה עץ (``inner``), והדפדפן מקבל אלמנט בתוך אלמנט. זה חל גם על שורה עם
// ``|``, כי הסימון הוא של הכתובת לבדה ולא של השורה.
//
// **ושורה שכל מה שיש בה הוא כתובת** (``isUrlLine``, גם היא מבחוץ) היא שורה משמאל לימין: ``cm-url-line`` ב-codemirror-custom.css
// מצמיד אותה לשמאל כשהיא נשברת. סימן של רשימה או ציטוט בתחילת השורה נשאר בקצה הימני כמו בשאר השורות, ולכן שורה כזו לא
// מיושרת כך. וכתובת באמצע משפט לא: השורה שלה מימין לשמאל, וקופסה בתוך שורה כזו שוברת את הצביעה של סימון (ראו שם).
const LTR_ISOLATE = Decoration.mark({ inclusive: true, attributes: { dir: 'ltr' }, bidiIsolate: Direction.LTR });
const RTL_ISOLATE = Decoration.mark({ inclusive: true, attributes: { dir: 'rtl' }, bidiIsolate: Direction.RTL });
const URL_LINE = Decoration.line({ class: 'cm-url-line', attributes: { dir: 'ltr' } });
// ציטוט, פריט רשימה, כותרת ופתיחה של קופסה (``:::``, ``!!!``), בכל שילוב, ואחריהם הסוגריים של משימה
const LINE_MARKERS_RE = /^\s*(?:(?:>|:{3,}|(?:[-+*]|\d{1,9}[.)]|#{1,6}|!{3,})(?=\s))\s*)*(?:\[[ xX]\](?=\s)\s*)?/;

function visibleCodeBlocks(view, from, to) {
  const { doc } = view.state;
  const blocks = [];
  syntaxTree(view.state).iterate({
    from,
    to,
    enter(node) {
      if (!CODE_BLOCK_NODES.has(node.name)) return undefined;
      blocks.push({ first: doc.lineAt(node.from).number, last: doc.lineAt(node.to).number });
      return false;
    },
  });
  return blocks;
}

function buildLineIsolates(view, isLatinOnly, urlIsolates, isUrlLine) {
  const lines = new RangeSetBuilder();
  const isolates = new RangeSetBuilder();
  const { doc } = view.state;
  let lastLine = 0; // שורה ארוכה יכולה להופיע בשני טווחים גלויים
  for (const { from, to } of view.visibleRanges) {
    const blocks = visibleCodeBlocks(view, from, to);
    const last = doc.lineAt(to).number;
    for (let n = Math.max(lastLine + 1, doc.lineAt(from).number); n <= last; n += 1) {
      lastLine = n;
      const line = doc.line(n);
      if (blocks.some((block) => block.first <= n && n <= block.last)) continue;
      const start = LINE_MARKERS_RE.exec(line.text)[0].length;
      if (!line.text.slice(0, start).trim() && isUrlLine(line.text)) {
        lines.add(line.from, line.from, URL_LINE);
      } else if (!line.text.includes('|') && isLatinOnly(line.text.slice(start))) {
        isolates.add(line.from + start, line.to, LTR_ISOLATE);
        continue;
      }
      for (const part of urlIsolates(line.text)) {
        isolates.add(line.from + part.from, line.from + part.to, part.dir === 'rtl' ? RTL_ISOLATE : LTR_ISOLATE);
      }
    }
  }
  return { lines: lines.finish(), isolates: isolates.finish() };
}

const lineIsolatesPlugin = (...rules) => ViewPlugin.fromClass(class {
  constructor(view) {
    this.marks = buildLineIsolates(view, ...rules);
  }

  update(update) {
    if (update.docChanged || update.viewportChanged || syntaxTree(update.startState) !== syntaxTree(update.state)) {
      this.marks = buildLineIsolates(update.view, ...rules);
    }
  }
}, {
  decorations: (value) => value.marks.lines,
  provide(plugin) {
    const isolates = (view) => {
      const value = view.plugin(plugin);
      return value ? value.marks.isolates : Decoration.none;
    };
    return [EditorView.outerDecorations.of(isolates), Prec.lowest(EditorView.bidiIsolatedRanges.of(isolates))];
  },
});

// בלי ``isLatinOnly``, ``urlIsolates`` ו-``isUrlLine`` — בלי הסימון של שורות באנגלית ושל כתובות, כמו שבלי ``ltrLines`` כל בלוק קוד משמאל
function rtlExceptCodeBlocks(ltrLines = wholeBlockIsLtr, isLatinOnly = null, urlIsolates = () => [], isUrlLine = () => false) {
  return [
    EditorView.perLineTextDirection.of(true),
    codeBlockDirectionPlugin(ltrLines),
    isLatinOnly ? lineIsolatesPlugin(isLatinOnly, urlIsolates, isUrlLine) : [],
  ];
}

function getTheme(name) {
  // 🎨 ערכה מותאמת אישית: לא טוענים oneDark כדי לתת ל-syntax_css לעבוד
  // ה-classHighlighter ב-basicSetup יוצר classes (tok-*) שה-CSS דורס
  if (typeof document !== 'undefined') {
    const htmlTheme = document.documentElement.getAttribute('data-theme');
    if (htmlTheme === 'custom') {
      return []; // Custom theme - use CSS classes only
    }
  }
  
  const themeName = String(name || '').toLowerCase();
  if (themeName === 'dark' || themeName === 'dim') {
    return oneDark || [];
  }
  if (typeof document !== 'undefined') {
    const htmlTheme = document.documentElement.getAttribute('data-theme');
    if (htmlTheme === 'dark' || htmlTheme === 'dim') {
      return oneDark || [];
    }
  }
  return [];
}

const api = {
  EditorState,
  EditorView,
  basicSetup,
  createBasicSetup,
  keymap,
  Compartment,
  languageCompartment,
  themeCompartment,
  getLanguageSupport,
  getTheme,
  getSyntaxHighlighter,
  rtlExceptCodeBlocks,
  createDynamicHighlightStyle,
  invalidateSyntaxHighlighterCache,  // 🆕 לאיפוס cache כש-theme משתנה
  MergeView,
  syntaxHighlighting,
  HighlightStyle,
  tags,
  // ההיסטוריה של העורך — אותן פקודות ש-``historyKeymap`` מפעיל ב-Ctrl+Z / Ctrl+Y. כפתורי "בטל" ו"בצע שוב"
  // ב-``editor-manager.js`` מפעילים אותן, ונעזרים ב-``undoDepth`` / ``redoDepth`` כדי לדעת מתי אין מה לבטל.
  undo,
  redo,
  undoDepth,
  redoDepth
};

if (typeof window !== 'undefined') {
  console.log('[CM Bundle] Assigning CodeMirror6 to window');
  window.CodeMirror6 = api;
}

// Remove export default to prevent issues in some IIFE bundlers
// export default api;
