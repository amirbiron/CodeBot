/**
 * search-terms.js — מה נחשב מילה שלמה בחיפוש "טקסט", בדפדפן: העותק של ``_token_search_terms`` ב-``search_engine.py``.
 *
 * **למה עותק.** חיפוש "טקסט" מוצא כל מילה בשאילתה כמילה שלמה: המילה כמו שהיא, חלק של שם בקוד (``getUserId`` ←
 * ``user``), ובעברית גם בלי אותיות השימוש שבראשה (``שבקובץ`` ← ``קובץ``) — ולא חלק אחר של מילה, ולכן ``port`` לא
 * מוצא את ``report``. הכרטיס בחיפוש הגלובלי מסמן את המילים אחרי הרינדור, בעמוד, ו-``TextHighlight`` מוצא גם חלק של
 * מילה. בלי הכלל הזה, חיפוש ``port`` היה מסמן גם את ``report`` שבאותו קטע. השרת לא יכול לשלוח היסטים במקומו: הם של
 * המקור, והסימון הוא בעמוד המרונדר, שבו סימני ה-Markdown כבר אינם.
 *
 * **שני העותקים חייבים להסכים**, ו-``tests/test_search_terms_sync.py`` מריץ את שניהם על אותה רשימת מילים ומשווה.
 *
 * - **מילה** — רצף של ``[\p{L}\p{N}_]``: התו ``\w`` של פייתון במחרוזת, שהוא ``[a-zA-Z0-9_]`` ועוד כל תו ש-
 *   ``str.isalnum()`` מחזיר עליו אמת (התיעוד של ``re``), כלומר אותיות (``L*``) וספרות ומספרים (``N*``).
 * - **החלקים של שם** — ``PART_BOUNDARY``, אותו ביטוי כמו ``_IDENTIFIER_PART_BOUNDARY`` (רגיש לרישיות, על המילה המקורית).
 * - **אורך** — מונח קצר מ-``MIN_TERM_LENGTH`` תווים לא נחשב, וכמו בפייתון התווים הם נקודות קוד ולא יחידות UTF-16.
 * - **אותיות שימוש** — עד ``HEBREW_PREFIX_MAX`` מתוך ``HEBREW_PREFIX_LETTERS``, כל עוד נשארים לפחות
 *   ``MIN_TERM_LENGTH`` תווים.
 *
 * שימוש: ``TextHighlight.highlightWithin(root, words, { className, accept: SearchTerms.wholeWordAcceptor() })``.
 */
(function () {
  'use strict';

  var WORD_RE = /[\p{L}\p{N}_]+/gu;
  var PART_BOUNDARY = /_+|(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=[0-9])(?=[A-Za-z])/g;
  var MIN_TERM_LENGTH = 2;
  var HEBREW_PREFIX_LETTERS = 'ובהכלמש';
  var HEBREW_PREFIX_MAX = 3;

  function codePoints(text) {
    return Array.from(text).length;
  }

  /** החלקים של ``token`` לפי ``PART_BOUNDARY``, עם ההיסט של כל אחד — ``re.split`` של פייתון, בלי החלקים הריקים. */
  function partsOf(token) {
    var parts = [];
    var last = 0;
    PART_BOUNDARY.lastIndex = 0;
    var m;
    while ((m = PART_BOUNDARY.exec(token)) !== null) {
      if (m.index > last) parts.push({ text: token.slice(last, m.index), start: last });
      last = m.index + m[0].length;
      if (m[0].length === 0) PART_BOUNDARY.lastIndex += 1;
    }
    if (last < token.length) parts.push({ text: token.slice(last), start: last });
    return parts;
  }

  /**
   * המונחים של מילה אחת, כל אחד עם הטווח שלו במילה (``start``–``end``, ביחידות של מחרוזת JS): המילה, החלקים של שם,
   * וכל אחד מהם בלי אותיות השימוש שבראשו. ``term`` באותיות קטנות — אותה קבוצה כמו ``_token_search_terms``.
   */
  function termSpans(token) {
    var words = [{ text: token, start: 0 }];
    var parts = partsOf(token);
    if (!(parts.length === 1 && parts[0].text === token)) words = words.concat(parts);
    var spans = [];
    for (var i = 0; i < words.length; i++) {
      var word = words[i];
      var lowered = word.text.toLowerCase();
      var end = word.start + word.text.length;
      if (codePoints(lowered) >= MIN_TERM_LENGTH) spans.push({ term: lowered, start: word.start, end: end });
      var rest = lowered;
      var stripped = 0;
      for (var k = 0; k < HEBREW_PREFIX_MAX; k++) {
        if (HEBREW_PREFIX_LETTERS.indexOf(rest.charAt(0)) === -1 || codePoints(rest) - 1 < MIN_TERM_LENGTH) break;
        rest = rest.slice(1);
        stripped += 1;
        spans.push({ term: rest, start: word.start + stripped, end: end });
      }
    }
    return spans;
  }

  /** קבוצת המונחים של מילה — ל-``tests/test_search_terms_sync.py``. */
  function termsOf(token) {
    var out = {};
    termSpans(token).forEach(function (span) { out[span.term] = true; });
    return Object.keys(out).sort();
  }

  /**
   * פונקציה ל-``accept`` של ``TextHighlight``: מופע בטקסט נשאר מסומן רק כשהוא בדיוק הטווח של אחד המונחים של המילה
   * שהוא בתוכה. מופע שעובר את גבול המילה, או שהוא חלק אחר שלה (``port`` בתוך ``report``), נדחה. המילים של כל טקסט
   * נשמרות בפעם הראשונה שהוא נבדק, כי בלוק קוד ארוך הוא טקסט אחד עם הרבה מופעים.
   */
  function wholeWordAcceptor() {
    var cachedText = null;
    var tokens = [];
    return function accept(text, start, end) {
      if (text !== cachedText) {
        cachedText = text;
        tokens = [];
        WORD_RE.lastIndex = 0;
        var m;
        while ((m = WORD_RE.exec(text)) !== null) tokens.push({ start: m.index, end: m.index + m[0].length });
      }
      var lo = 0;
      var hi = tokens.length - 1;
      while (lo <= hi) {
        var mid = (lo + hi) >> 1;
        var token = tokens[mid];
        if (token.end <= start) { lo = mid + 1; continue; }
        if (token.start > start) { hi = mid - 1; continue; }
        if (end > token.end) return false;
        var spans = termSpans(text.slice(token.start, token.end));
        for (var s = 0; s < spans.length; s++) {
          if (token.start + spans[s].start === start && token.start + spans[s].end === end) return true;
        }
        return false;
      }
      return false;
    };
  }

  var api = Object.freeze({ termsOf: termsOf, termSpans: termSpans, wholeWordAcceptor: wholeWordAcceptor });
  if (typeof window !== 'undefined') window.SearchTerms = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();
