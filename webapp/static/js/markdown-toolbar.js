/**
 * Markdown Toolbar
 * ================
 * סרגל כלים מהיר להזרקת תבניות Markdown.
 * תומך בשני הדפים: upload.html ו-edit_file.html
 */

const MarkdownToolbar = {
  // ---------- הגדרות תבניות ----------
  templates: {
    table: `| כותרת 1 | כותרת 2 |
|-----------|-----------|
| תוכן      | תוכן      |
`,

    details: `::: details לחצו כאן לתוכן מוסתר

תוכן שמוסתר עד ללחיצה.

:::
`,

    highlight: '==טקסט מודגש==',

    taskList: `- [ ] משימה ראשונה
- [ ] משימה שנייה
- [x] משימה שהושלמה
`,

    // Alerts / Callouts
    alerts: {
      note: `::: note
זהו בלוק מסוג **note** — טיפים כלליים או תזכורות חשובות 🧭
:::
`,
      tip: `::: tip
טיפ חכם 💡
נסה ללחוץ על הקיפול ולראות איך הוא מתנהג!
:::
`,
      important: `::: important
חשוב! זה בלוק **important** — דגש על נקודה קריטית.
:::
`,
      warning: `::: warning
⚠️ זה בלוק אזהרה — משהו שכדאי לשים לב אליו במיוחד.
:::
`,
      danger: `::: danger
🚨 זה בלוק **סכנה** — שימוש בזהירות!
:::
`,
      info: `::: info
בלוק מידע כללי 📘 — יכול לשמש להסברים טכניים או הערות מערכת.
:::
`,
      success: `::: success
🎯 הצלחה! הפעולה הושלמה בהצלחה.
:::
`,
      question: `::: question
❓ שאלה פתוחה — אפשר להוסיף תשובות מתחת.
:::
`,
      example: `::: example
🧩 דוגמה לשימוש בפיצ'ר חדש.
:::
`,
      quote: `::: quote
> "הדמיון חשוב מהידע." — איינשטיין
:::
`,
      experimental: `::: experimental
🧪 פיצ'ר ניסיוני — לבדיקה בלבד.
:::
`,
      deprecated: `::: deprecated
🚫 בלוק שהוכרז כמיושן — לא לשימוש יותר.
:::
`,
      todo: `::: todo
📝 משימה לביצוע בהמשך.
:::
`,
      abstract: `::: abstract
סיכום קצר של רעיון או פרק במסמך.
:::
`
    }
  },

  // ---------- מצב פנימי ----------
  _initialized: false,
  _dropdownOpen: false,

  // כמה פיקסלים צריך לגרור את הידית של מגירת ההתראות למטה כדי שהיא תיסגר. גרירה קצרה מזה חוזרת למקום.
  SHEET_CLOSE_DRAG_PX: 80,

  // ---------- אתחול ----------
  init() {
    if (this._initialized) return;

    this.bindEvents();
    this.bindSheetDrag();
    this.updateVisibility();
    this.moveToEditorRow(); // הוספה!
    this._initialized = true;

    // האזנה לשינויים בשם קובץ ושפה
    const filenameInput = document.getElementById('fileNameInput');
    const languageSelect = document.getElementById('languageSelect');

    if (filenameInput) {
      filenameInput.addEventListener('input', () => this.updateVisibility());
      filenameInput.addEventListener('blur', () => this.updateVisibility());
    }
    if (languageSelect) {
      languageSelect.addEventListener('change', () => this.updateVisibility());
    }
  },

  // ---------- אפשרויות הסרגל (מהמאקרו markdown_toolbar) ----------
  // data-md-inline: שורה פתוחה, בלי כפתור "MD", והסרגל נשאר במקומו ולא עובר לשורת העורך.
  // data-md-markdown-only: עמוד שכולו Markdown ואין בו שם קובץ ושפה; הסרגל והקיצורים פעילים תמיד.
  // שתיהן לעורך הציבורי (/markdown-editor). עמודי העריכה וההעלאה לא מציבים אותן.
  hasToolbarFlag(name) {
    const toolbar = document.querySelector('.md-toolbar-group');
    return !!(toolbar && toolbar.hasAttribute(name));
  },

  isInline() {
    return this.hasToolbarFlag('data-md-inline');
  },

  // ---------- בדיקה אם Markdown ----------
  isMarkdownContext() {
    if (this.hasToolbarFlag('data-md-markdown-only')) return true;

    const filenameInput = document.getElementById('fileNameInput');
    const languageSelect = document.getElementById('languageSelect');

    const filename = filenameInput ? filenameInput.value : '';
    const language = languageSelect ? languageSelect.value : '';

    return window.MarkdownFile.isFileName(filename) || window.MarkdownFile.isLanguage(language);
  },

  // ---------- הצגת/הסתרת הסרגל ----------
  updateVisibility() {
    const toolbar = document.querySelector('.md-toolbar-group');
    if (!toolbar) return;

    const isMarkdown = this.isMarkdownContext();
    toolbar.classList.toggle('is-visible', isMarkdown);
    if (!isMarkdown && this._dropdownOpen) {
      this.closeDropdown();
    }
  },

  updateOverflowState(isOpen) {
    const toolbar = document.querySelector('.md-toolbar-group');
    if (!toolbar) return;
    const host = toolbar.closest('.split-view');
    if (!host) return;
    host.classList.toggle('md-toolbar-open', !!isOpen);
  },

  // ---------- העברת הסרגל לשורת העורך ----------
  moveToEditorRow() {
    if (this.isInline()) return;
    const toolbar = document.querySelector('.md-toolbar-group');
    const editorActions = document.querySelector('.editor-switcher-actions');

    if (toolbar && editorActions) {
      // בדוק אם כבר הועבר
      if (editorActions.contains(toolbar)) return;

      // אחרי התא של ההודעות (``.editor-info-slot``), ביחידה האחרונה של קבוצת הכפתורים (``.editor-clip-tail``, עם
      // "הדבק"): הסרגל אחרון בשורה, והתא ממלא את הרווח שבין "הדבק" לסרגל — שם ההודעה הזמנית צפה
      // (``codemirror-custom.css``), ולכן היא לא מכסה את כפתור ה-MD. היחידה לא נשברת, ולכן כשהקבוצה נשברת לשתי
      // שורות (בטלפון) הסרגל נשאר באותה שורה עם "הדבק". בלי התא — אחרי code-tools-group או editor-clipboard-actions.
      const infoSlot = editorActions.querySelector('.editor-info-slot');
      const codeTools = editorActions.querySelector('.code-tools-group');
      const clipboardActions = editorActions.querySelector('.editor-clipboard-actions');

      if (infoSlot) {
        infoSlot.after(toolbar);
      } else if (codeTools) {
        codeTools.after(toolbar);
      } else if (clipboardActions) {
        clipboardActions.after(toolbar);
      } else {
        editorActions.appendChild(toolbar);
      }
    }
  },

  // ---------- קישור אירועים ----------
  bindEvents() {
    // Event Delegation על הסרגל
    document.addEventListener('click', (e) => this.handleClick(e));

    // סגירת dropdown בלחיצה מחוץ
    document.addEventListener('click', (e) => {
      if (!e.target.closest('.md-toolbar-group')) {
        this.closeDropdown();
      }
    });

    // קיצורי מקלדת
    document.addEventListener('keydown', (e) => this.handleKeydown(e));

    // Escape סוגר רמה אחת בכל פעם: כשמגירת ההתראות פתוחה הוא מחזיר לתפריט, ורק Escape נוסף סוגר את התפריט
    // (הכרעת המשתמש, 27.12.2026)
    document.addEventListener('keydown', (e) => {
      if (e.key !== 'Escape') return;
      if (this._dropdownOpen && this.isSheetOpen()) {
        this.setSheet(false);
      } else {
        this.closeDropdown();
      }
    });
  },

  // ---------- טיפול בלחיצות ----------
  handleClick(e) {
    // כפתור פתיחת Dropdown
    const trigger = e.target.closest('[data-md-action="toggle-dropdown"]');
    if (trigger) {
      e.preventDefault();
      this.toggleDropdown();
      return;
    }

    // "התראות" בתפריט "MD" של עמודי העריכה וההעלאה מעלה מגירה, והשורה שבראשה מחזירה לתפריט
    const sheetBtn = e.target.closest('[data-md-action="open-sheet"], [data-md-action="close-sheet"]');
    if (sheetBtn) {
      e.preventDefault();
      this.setSheet(sheetBtn.getAttribute('data-md-action') === 'open-sheet');
      return;
    }

    // "התראות ▾" בשורה הפתוחה (העורך הציבורי): תפריט שנפתח ונסגר בלחיצה
    const submenuBtn = e.target.closest('[data-md-action="toggle-submenu"]');
    if (submenuBtn) {
      e.preventDefault();
      const holder = submenuBtn.closest('.md-toolbar-submenu-trigger');
      const willOpen = !!holder && !holder.classList.contains('is-open');
      this.closeDropdown();
      if (holder && willOpen) {
        holder.classList.add('is-open');
        submenuBtn.setAttribute('aria-expanded', 'true');
        // כשהשורה יושבת בתוך ה-Split View (העורך הציבורי), התפריט יוצא מתחתיו, ו-overflow: hidden שלו היה
        // חותך אותו — אותו מנגנון שהתפריט של עמודי העריכה משתמש בו (toggleDropdown).
        this.updateOverflowState(true);
      }
      return;
    }

    // כפתורי הזרקה
    const actionBtn = e.target.closest('[data-md-insert]');
    if (actionBtn) {
      e.preventDefault();
      const templateKey = actionBtn.getAttribute('data-md-insert');
      this.insertTemplate(templateKey);
      this.closeDropdown();
      return;
    }

    // כפתור קישור חכם (מיוחד)
    const smartLinkBtn = e.target.closest('[data-md-action="smart-link"]');
    if (smartLinkBtn) {
      e.preventDefault();
      this.handleSmartLink();
      this.closeDropdown();
      return;
    }
  },

  // ---------- קיצורי מקלדת ----------
  handleKeydown(e) {
    // רק אם במצב Markdown
    if (!this.isMarkdownContext()) return;

    // אל "נחטוף" קיצורים כשמשתמש מקליד בשדות אחרים (שם קובץ/תיאור/תגיות/בחירת שפה וכו').
    // הפעלת הקיצורים רק כשהפוקוס בתוך העורך עצמו.
    const target = e && e.target ? e.target : null;
    const tag = target && target.tagName ? String(target.tagName).toUpperCase() : '';
    const isOtherTextarea = tag === 'TEXTAREA' && target.id !== 'codeTextarea';
    const isOtherInput = tag === 'INPUT' || tag === 'SELECT';
    const isContentEditable = !!(target && target.isContentEditable);
    const isEditorFocus =
      (target && target.id === 'codeTextarea') ||
      (target && typeof target.closest === 'function' && (
        target.closest('#editorContainer') ||
        target.closest('.cm-editor')
      ));

    if (isOtherInput || isOtherTextarea || isContentEditable || !isEditorFocus) {
      return;
    }

    const isMod = e.ctrlKey || e.metaKey;
    const isShift = e.shiftKey;

    // Ctrl+Shift+T = טבלה
    if (isMod && isShift && e.key.toUpperCase() === 'T') {
      e.preventDefault();
      this.insertTemplate('table');
      return;
    }

    // Ctrl+Shift+D = Details
    if (isMod && isShift && e.key.toUpperCase() === 'D') {
      e.preventDefault();
      this.insertTemplate('details');
      return;
    }

    // Ctrl+K = קישור חכם
    if (isMod && !isShift && e.key.toUpperCase() === 'K') {
      e.preventDefault();
      this.handleSmartLink();
      return;
    }

    // Ctrl+Shift+H = Highlight
    if (isMod && isShift && e.key.toUpperCase() === 'H') {
      e.preventDefault();
      this.insertTemplate('highlight');
      return;
    }

    // Ctrl+Shift+C = Checklist
    if (isMod && isShift && e.key.toUpperCase() === 'C') {
      e.preventDefault();
      this.insertTemplate('taskList');
      return;
    }
  },

  // ---------- פתיחה/סגירה של Dropdown ----------
  toggleDropdown() {
    const dropdown = document.querySelector('.md-toolbar-dropdown');
    const trigger = document.querySelector('.md-toolbar-trigger');
    if (!dropdown) return;

    this._dropdownOpen = !this._dropdownOpen;
    // התפריט נפתח תמיד בעמוד הראשון שלו, גם אם נסגר כשהמגירה הייתה פתוחה. המגירה מתאפסת בפתיחה ולא בסגירה: בסגירה
    // הפריטים שמתחתיה היו נחשפים לרגע, בזמן שהתפריט מתעמעם.
    if (this._dropdownOpen) this._setSheetState(false);
    dropdown.classList.toggle('is-open', this._dropdownOpen);
    this.updateOverflowState(this._dropdownOpen);

    // עדכון נגישות
    if (trigger) {
      trigger.setAttribute('aria-expanded', String(this._dropdownOpen));
    }

    // Focus על הפריט הראשון
    if (this._dropdownOpen) {
      const firstItem = dropdown.querySelector('.md-toolbar-item');
      if (firstItem) firstItem.focus();
    }
  },

  closeDropdown() {
    const dropdown = document.querySelector('.md-toolbar-dropdown');
    const trigger = document.querySelector('.md-toolbar-trigger');
    if (dropdown) {
      dropdown.classList.remove('is-open');
      this._dropdownOpen = false;
    }
    // תפריט ההתראות של השורה הפתוחה (ראו handleClick)
    document.querySelectorAll('.md-toolbar-submenu-trigger.is-open').forEach((holder) => {
      holder.classList.remove('is-open');
      const btn = holder.querySelector('[data-md-action="toggle-submenu"]');
      if (btn) btn.setAttribute('aria-expanded', 'false');
    });
    this.updateOverflowState(false);

    // עדכון נגישות (גם אם כבר סגור)
    if (trigger) {
      trigger.setAttribute('aria-expanded', 'false');
    }
  },

  // ---------- מגירת ההתראות (תפריט "MD" של עמודי העריכה וההעלאה) ----------
  _sheet() {
    return document.querySelector('.md-toolbar-sheet');
  },

  isSheetOpen() {
    const sheet = this._sheet();
    return !!sheet && sheet.classList.contains('is-open');
  },

  // המצב עצמו, בלי תנועה. מה שלא רואים הוא ``inert``, כדי ש-Tab לא ייכנס אליו: המגירה כשהיא סגורה, והפריטים של
  // התפריט כשהיא מכסה אותם.
  _setSheetState(open) {
    const sheet = this._sheet();
    if (!sheet) return;
    sheet.classList.toggle('is-open', open);
    sheet.style.transform = '';
    Array.from(sheet.parentElement.children).forEach((el) => {
      el.inert = el === sheet ? !open : open;
    });
    const button = document.querySelector('[data-md-action="open-sheet"]');
    if (button) button.setAttribute('aria-expanded', String(open));
  },

  // כמה פיקסלים המגירה נמוכה עכשיו מהמקום שלה כשהיא פתוחה, כולל גרירה או תנועה שעוד רצה. נמדד מול התפריט, שהמגירה
  // מכסה בדיוק (``inset: 0``, מתחת לגבול שלו).
  _sheetOffset(sheet) {
    const menu = sheet.parentElement;
    return sheet.getBoundingClientRect().top - (menu.getBoundingClientRect().top + menu.clientTop);
  },

  // פותח או סוגר את המגירה: המצב והפוקוס מתחלפים מיד, והתנועה היא שכבה מעליהם (``MOTION.mdSheet``). היא מתחילה מהמקום
  // שבו רואים את המגירה עכשיו, ולכן לחיצה באמצע התנועה, וגרירה שנעזבה, ממשיכות משם בלי קפיצה.
  setSheet(open) {
    const sheet = this._sheet();
    if (!sheet) return;
    const from = this._sheetOffset(sheet);
    sheet.getAnimations().forEach((animation) => animation.cancel());
    const wasOpen = this.isSheetOpen();
    this._setSheetState(open);
    if (wasOpen !== open) {
      // הרשימה נפתחת מראשה, גם אם בפעם הקודמת גללו בה: הפוקוס הולך להתראה הראשונה
      if (open) sheet.querySelector('.md-sheet-list').scrollTop = 0;
      const next = open
        ? sheet.querySelector('[data-md-insert]')
        : document.querySelector('[data-md-action="open-sheet"]');
      if (next) next.focus({ preventScroll: true });
    }
    if (!window.AnimUtils) return;
    window.AnimUtils.play([sheet], [
      { transform: `translateY(${from}px)` },
      { transform: open ? 'none' : 'translateY(100%)' },
    ], window.AnimUtils.MOTION.mdSheet);
  },

  // גרירת הידית שבראש המגירה: היא עוקבת אחרי האצבע כלפי מטה, ובעזיבה נסגרת או חוזרת למקום (SHEET_CLOSE_DRAG_PX).
  // הגרירה שייכת לאצבע שהתחילה אותה: נגיעה, תזוזה ועזיבה של אצבע אחרת על הידית לא נוגעות בה.
  bindSheetDrag() {
    const sheet = this._sheet();
    const grab = sheet && sheet.querySelector('.md-sheet-grab');
    if (!grab) return;
    let drag = null; // {id: האצבע שגוררת, startY: הנקודה שבה המגירה במקומה}

    const isDragging = (e) => drag !== null && e.pointerId === drag.id;
    const follow = (e) => {
      sheet.style.transform = `translateY(${Math.max(0, e.clientY - drag.startY)}px)`;
    };
    grab.addEventListener('pointerdown', (e) => {
      // לפי הלכידה ולא לפי ``drag`` לבדו: הדפדפן משחרר אותה בכל סיום, ולכן גרירה שנקטעה בלי אירוע לא נועלת את הידית
      const busy = drag !== null && grab.hasPointerCapture(drag.id);
      if (e.button !== 0 || busy) return;
      // תפיסה באמצע התנועה: המגירה נעצרת איפה שהיא, מתחת לאצבע
      drag = { id: e.pointerId, startY: e.clientY - this._sheetOffset(sheet) };
      sheet.getAnimations().forEach((animation) => animation.cancel());
      grab.setPointerCapture(e.pointerId);
      follow(e);
    });
    grab.addEventListener('pointermove', (e) => {
      if (isDragging(e)) follow(e);
    });
    grab.addEventListener('pointerup', (e) => {
      if (!isDragging(e)) return;
      follow(e);
      drag = null;
      this.setSheet(this._sheetOffset(sheet) <= this.SHEET_CLOSE_DRAG_PX);
    });
    // המערכת לקחה את הנגיעה (למשל מחוות מערכת): לא המשתמש עזב, ולכן המגירה חוזרת למקום
    grab.addEventListener('pointercancel', (e) => {
      if (!isDragging(e)) return;
      drag = null;
      this.setSheet(true);
    });
  },

  // ---------- הזרקת תבנית ----------
  insertTemplate(key) {
    let text = '';

    // בדיקה אם זה Alert
    if (key.startsWith('alert:')) {
      const alertType = key.replace('alert:', '');
      text = this.templates.alerts[alertType] || '';
    } else {
      text = this.templates[key] || '';
    }

    if (!text) {
      console.warn(`[MarkdownToolbar] Unknown template: ${key}`);
      return;
    }

    // שימוש ב-editorManager אם קיים
    if (window.editorManager && typeof window.editorManager.insertTextAtCursor === 'function') {
      const ok = !!window.editorManager.insertTextAtCursor(text);
      if (ok) {
        this.showStatus(`הוזרק: ${this.getTemplateLabel(key)}`);
        return;
      }
      // אם ההזרקה נכשלה (למשל מצב לא עקבי), ננסה fallback ל-textarea
    }

    // Fallback: הזרקה ישירה ל-textarea תוך שמירה על Undo/Redo
    const textarea = document.getElementById('codeTextarea');
    if (textarea) {
      textarea.focus();

      // אופציה א' (מודרנית ושומרת היסטוריה ברוב הדפדפנים):
      if (typeof textarea.setRangeText === 'function') {
        textarea.setRangeText(text, textarea.selectionStart, textarea.selectionEnd, 'end');
        // 'end' שם את הסמן בסוף הטקסט שהוזרק
      }
      // אופציה ב' (Legacy אבל עובדת מעולה ל-Undo):
      else if (document.execCommand && typeof document.execCommand === 'function') {
        document.execCommand('insertText', false, text);
      }
      // אופציה ג' (מוצא אחרון - שובר את Ctrl+Z):
      else {
        const start = textarea.selectionStart || 0;
        const end = textarea.selectionEnd || start;
        const value = textarea.value || '';
        textarea.value = value.slice(0, start) + text + value.slice(end);
        textarea.setSelectionRange(start + text.length, start + text.length);
      }

      // Dispatch input event לסנכרון (חשוב!)
      textarea.dispatchEvent(new Event('input', { bubbles: true }));
      this.showStatus(`הוזרק: ${this.getTemplateLabel(key)}`);
      return;
    }

    // אם אין יעד הזרקה בכלל
    this.showStatus('נכשל להזריק תבנית');
  },

  // ---------- קישור חכם ----------
  async handleSmartLink() {
    let selectedText = '';
    let clipboardUrl = '';

    // 🔑 חשוב: שומרים את מיקום הסלקציה עכשיו, לפני שהדיאלוגים יגרמו לאיבוד פוקוס!
    let savedStart = 0;
    let savedEnd = 0;
    const textarea = document.getElementById('codeTextarea');
    // גיבוי קואורדינטות מה-textarea (למקרה ש-editorManager קיים חלקית)
    let savedTextareaStart = 0;
    let savedTextareaEnd = 0;
    if (textarea) {
      savedTextareaStart = textarea.selectionStart || 0;
      savedTextareaEnd = textarea.selectionEnd || savedTextareaStart;
    }
    // גיבוי טווח מהעורך (CodeMirror/textarea) דרך editorManager כדי לשרוד prompt/blur
    let savedEditorFrom = null;
    let savedEditorTo = null;

    // קבלת טקסט מסומן + שמירת קואורדינטות
    if (window.editorManager && typeof window.editorManager.getSelectedTextOrAll === 'function') {
      if (typeof window.editorManager.getSelectionRange === 'function') {
        try {
          const r = window.editorManager.getSelectionRange();
          if (r && typeof r.from === 'number' && typeof r.to === 'number') {
            savedEditorFrom = r.from;
            savedEditorTo = r.to;
          }
        } catch (_) {}
      }
      const result = window.editorManager.getSelectedTextOrAll();
      if (result.usedSelection) {
        selectedText = result.text;
      }
      // editorManager ינהל את המיקום בעצמו
      savedStart = -1; // סימון שנשתמש ב-editorManager
    } else if (textarea) {
      savedStart = savedTextareaStart;
      savedEnd = savedTextareaEnd;
      if (savedEnd > savedStart) {
        selectedText = textarea.value.substring(savedStart, savedEnd);
      }
    }

    // קבלת URL מהלוח
    try {
      if (navigator.clipboard && navigator.clipboard.readText) {
        const clipText = await navigator.clipboard.readText();
        // בדיקה אם זה URL תקין
        if (clipText && /^https?:\/\/.+/.test(clipText.trim())) {
          clipboardUrl = clipText.trim();
        }
      }
    } catch (err) {
      // אם אין גישה ללוח (חסימת הרשאות), נמשיך ונבקש מהמשתמש להזין ידנית
      console.log('[MarkdownToolbar] Clipboard access denied or failed, falling back to manual input');
      // לא מציגים שגיאה למשתמש - פשוט ממשיכים לזרימה הידנית
    }

    // בניית הקישור
    let linkText = '';
    if (selectedText && clipboardUrl) {
      // יש גם טקסט וגם URL - מושלם!
      linkText = `[${selectedText}](${clipboardUrl})`;
    } else if (selectedText) {
      // יש רק טקסט - נבקש URL
      const url = window.prompt('הזן כתובת URL:', 'https://');
      if (url && url !== 'https://') {
        linkText = `[${selectedText}](${url})`;
      } else {
        this.showStatus('בוטל - לא הוזן URL');
        return;
      }
    } else if (clipboardUrl) {
      // יש רק URL - נבקש טקסט
      const text = window.prompt('הזן טקסט לקישור:', 'לחץ כאן');
      if (text) {
        linkText = `[${text}](${clipboardUrl})`;
      } else {
        // רק URL בלי טקסט
        linkText = clipboardUrl;
      }
    } else {
      // אין כלום - נפתח prompt
      const url = window.prompt('הזן כתובת URL:', 'https://');
      if (url && url !== 'https://') {
        const text = window.prompt('הזן טקסט לקישור:', 'לחץ כאן');
        linkText = text ? `[${text}](${url})` : url;
      } else {
        this.showStatus('בוטל');
        return;
      }
    }

    if (!linkText) return;

    // הזרקה / החלפה - משתמשים בקואורדינטות שנשמרו!
    if (savedStart === -1 && window.editorManager) {
      let handled = false;

      // העדפה: הזרקה בטווח שנשמר לפני prompt (כדי לא להכניס במקום שגוי אחרי blur)
      if (
        typeof window.editorManager.insertTextAtRange === 'function' &&
        typeof savedEditorFrom === 'number' &&
        typeof savedEditorTo === 'number'
      ) {
        const ok = !!window.editorManager.insertTextAtRange(linkText, savedEditorFrom, savedEditorTo);
        this.showStatus(ok ? 'קישור נוצר' : 'נכשל ליצור קישור');
        handled = true;
      } else if (typeof window.editorManager.insertTextAtCursor === 'function') {
        const ok = !!window.editorManager.insertTextAtCursor(linkText);
        this.showStatus(ok ? 'קישור נוצר' : 'נכשל ליצור קישור');
        handled = true;
      }

      // אם לא טיפלנו (editorManager קיים אבל חסרות פונקציות insert) — ננסה fallback ל-textarea למטה
      if (handled) {
        return;
      }
    }

    if (textarea) {
      textarea.focus();

      // אם editorManager היה זמין רק חלקית (getSelectedTextOrAll קיים אבל insertTextAtCursor לא),
      // savedStart עלול להיות -1. נשתמש בגיבוי מה-textarea כדי להימנע מאינדקסים שליליים/השחתת תוכן.
      const startForInsert = (savedStart === -1) ? savedTextareaStart : savedStart;
      const endForInsert = (savedStart === -1) ? savedTextareaEnd : savedEnd;
      const safeStart = Math.max(0, startForInsert || 0);
      const safeEnd = Math.max(safeStart, Math.max(0, endForInsert || 0));

      // שימוש בקואורדינטות שנשמרו (לא לקרוא selectionStart/End שוב!)
      if (typeof textarea.setRangeText === 'function') {
        textarea.setRangeText(linkText, safeStart, safeEnd, 'end');
      } else if (document.execCommand && typeof document.execCommand === 'function') {
        // צריך לשחזר את הסלקציה לפני execCommand
        textarea.setSelectionRange(safeStart, safeEnd);
        document.execCommand('insertText', false, linkText);
      } else {
        // Fallback אחרון
        const value = textarea.value || '';
        textarea.value = value.slice(0, safeStart) + linkText + value.slice(safeEnd);
        textarea.setSelectionRange(safeStart + linkText.length, safeStart + linkText.length);
      }

      textarea.dispatchEvent(new Event('input', { bubbles: true }));
      this.showStatus('קישור נוצר');
    } else {
      // אין יעד הזרקה — לא נטען עורך בדף/DOM לא זמין
      this.showStatus('נכשל ליצור קישור');
    }
  },

  // ---------- הצגת סטטוס ----------
  showStatus(message) {
    const statusEl = document.querySelector('.editor-info-status');
    if (!statusEl) return;

    statusEl.textContent = message;

    // ניקוי אחרי 2 שניות
    setTimeout(() => {
      if (statusEl.textContent === message) {
        statusEl.textContent = '';
      }
    }, 2000);
  },

  // ---------- תרגום מפתח לתווית ----------
  // שם של התראה הוא הכותרת שהיא מקבלת במסמך, מ-``ADMONITION_TITLES`` (``admonition-icons.js``, שנטען ב-
  // ``_live_preview_scripts.html`` בכל עמוד שיש בו את הסרגל), כמו בתפריט.
  getTemplateLabel(key) {
    if (key.startsWith('alert:')) {
      const title = (window.ADMONITION_TITLES || {})[key.slice('alert:'.length)];
      if (title) return `התראה - ${title}`;
      console.warn('[MarkdownToolbar] אין כותרת עברית להתראה (admonition-icons.js לא נטען?):', key);
      return 'התראה';
    }
    const labels = {
      table: 'טבלה',
      details: 'קיפול',
      highlight: 'מארקר',
      taskList: 'רשימת משימות'
    };
    return labels[key] || key;
  }
};

// אתחול אוטומטי
document.addEventListener('DOMContentLoaded', () => {
  MarkdownToolbar.init();
});

// ייצוא גלובלי
window.MarkdownToolbar = MarkdownToolbar;

// ניסיון נוסף אם editor-switcher נוצר מאוחר יותר
const mdObserver = new MutationObserver((mutations) => {
  for (const mutation of mutations) {
    if (mutation.addedNodes.length) {
      const editorSwitcher = document.querySelector('.editor-switcher-actions');
      if (editorSwitcher && MarkdownToolbar._initialized) {
        MarkdownToolbar.moveToEditorRow();
        MarkdownToolbar.updateVisibility();
        mdObserver.disconnect(); // 🛑 חשוב: עוצרים את המעקב אחרי שמצאנו - חוסך משאבים!
      }
    }
  }
});

if (document.body) {
  mdObserver.observe(document.body, { childList: true, subtree: true });
}

