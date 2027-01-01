(function(){
  try { console.log('[EditorManager] Script loaded at:', new Date().toISOString(), 'url:', (typeof import.meta !== 'undefined' && import.meta && import.meta.url) ? import.meta.url : (document.currentScript && document.currentScript.src)); } catch(_) {}
  // מפה בסיסית בין סיומות לקיצורי שפות שנתמכות ב-CodeMirror אצלנו
  const EXTENSION_LANGUAGE_MAP = {
    py: 'python',
    pyw: 'python',
    js: 'javascript',
    mjs: 'javascript',
    cjs: 'javascript',
    jsx: 'javascript',
    ts: 'typescript',
    tsx: 'typescript',
    html: 'html',
    htm: 'html',
    css: 'css',
    scss: 'css',
    less: 'css',
    sql: 'sql',
    json: 'json',
    md: 'markdown',
    markdown: 'markdown',
    yml: 'yaml',
    yaml: 'yaml',
    xml: 'xml',
    sh: 'shell',
    bash: 'shell',
    zsh: 'shell',
    ps1: 'shell',
    go: 'go',
    java: 'java',
    cs: 'csharp',
    csharp: 'csharp',
    'd.ts': 'typescript'
  };
  /** הבחירה להסתיר את מספרי השורות (כפתור הפס, ``toggleGutter``). אחת לכל המסמכים, במכשיר הזה. */
  const GUTTER_STORAGE_KEY = 'editorGutter';
  const GUTTER_HIDDEN = 'hidden';

  class EditorManager {
    constructor() {
      this.currentEditor = this.loadPreference();
      this.gutterHidden = this.loadGutterHidden();
      this._lastTouch = null; // recordTouches
      this.cmInstance = null;
      this.textarea = null;
      this.loadingElement = null;
      this.isLoading = false;
      this.loadingPromise = null;
      this.themeTurn = 0; // updateTheme
      // נשמור CDN אחיד לכל המודולים כדי למנוע חוסר תאימות בין מחלקות
      this._cdnUrl = null;
      // מצב משותף למעבר בין עורכים: "איפה המשתמש היה" (שורה אחרונה שנצפתה)
      this._sharedLastLine = 1;
      this._textareaLineHeightCache = null;
      try { console.log('[EditorManager] Initialized with preferred editor:', this.currentEditor); } catch(_) {}
    }

    _getTextareaLineHeightPx(textareaEl) {
      // ב-Textarea, getComputedStyle(lineHeight) יכול להחזיר "normal" ולכן parseFloat נכשל.
      // כדי שחישוב שורה לפי scrollTop יהיה יציב, ננסה להפיק line-height בפיקסלים בצורה בטוחה.
      try {
        const ta = textareaEl;
        if (!ta || !window.getComputedStyle) return 19; // fallback סביר

        if (!this._textareaLineHeightCache) {
          this._textareaLineHeightCache = new WeakMap();
        }
        const cached = this._textareaLineHeightCache.get(ta);
        if (cached && typeof cached === 'number' && cached > 0) {
          return cached;
        }

        const cs = window.getComputedStyle(ta);
        const lhRaw = cs ? cs.lineHeight : '';
        const lh = parseFloat(lhRaw);
        if (lh && !Number.isNaN(lh) && lh > 0) {
          this._textareaLineHeightCache.set(ta, lh);
          return lh;
        }

        // אם line-height הוא "normal" (או משהו לא מספרי) – נמדוד בפועל באמצעות probe.
        try {
          const body = document && document.body;
          if (body) {
            const probe = document.createElement('div');
            probe.style.position = 'absolute';
            probe.style.visibility = 'hidden';
            probe.style.pointerEvents = 'none';
            probe.style.whiteSpace = 'pre';
            probe.style.padding = '0';
            probe.style.margin = '0';
            probe.style.border = '0';
            // העתקה של סטייל פונט רלוונטי
            try { probe.style.fontFamily = cs.fontFamily; } catch(_) {}
            try { probe.style.fontSize = cs.fontSize; } catch(_) {}
            try { probe.style.fontWeight = cs.fontWeight; } catch(_) {}
            try { probe.style.fontStyle = cs.fontStyle; } catch(_) {}
            try { probe.style.letterSpacing = cs.letterSpacing; } catch(_) {}
            try { probe.style.lineHeight = cs.lineHeight; } catch(_) {}

            body.appendChild(probe);
            let h1 = 0;
            let h2 = 0;
            try {
              probe.textContent = 'X';
              h1 = probe.getBoundingClientRect().height || 0;
              probe.textContent = 'X\nX';
              h2 = probe.getBoundingClientRect().height || 0;
            } finally {
              try { probe.remove(); } catch(_) {}
            }
            const measured = (h2 > 0 && h1 > 0) ? (h2 - h1) : 0;
            if (measured && measured > 0) {
              this._textareaLineHeightCache.set(ta, measured);
              return measured;
            }
            if (h2 && h2 > 0) {
              const approx = h2 / 2;
              if (approx > 0) {
                this._textareaLineHeightCache.set(ta, approx);
                return approx;
              }
            }
          }
        } catch(_) {}

        const fsRaw = cs ? cs.fontSize : '';
        const fs = parseFloat(fsRaw);
        if (fs && !Number.isNaN(fs) && fs > 0) {
          const approx = fs * 1.2; // הערכה שמרנית יותר ל-"normal"
          this._textareaLineHeightCache.set(ta, approx);
          return approx;
        }
      } catch(_) {}
      return 19;
    }

    loadPreference() {
      try {
        // קדימות: localStorage, אחר כך העדפת שרת (אם קיימת), ולבסוף ברירת מחדל codemirror
        const saved = localStorage.getItem('preferredEditor');
        if (saved === 'codemirror' || saved === 'simple') return saved;
        const serverPref = (window.__serverPreferredEditor || '').toLowerCase();
        if (serverPref === 'codemirror' || serverPref === 'simple') return serverPref;
      } catch(_) {}
      // ברירת מחדל חדשה: עורך מתקדם (CodeMirror)
      return 'codemirror';
    }

    savePreference(editorType) {
      try { localStorage.setItem('preferredEditor', editorType); } catch(_) {}
      try {
        // שולחים לשני נתיבי API תואמים לאחור; אחד מהם ייקלט בהתאם לדיפלוי
        fetch('/api/ui_prefs', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ editor: editorType })
        }).catch(()=>{});
        fetch('/api/user/preferences', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ editor_type: editorType })
        }).catch(()=>{});
      } catch(_) {}
    }

    loadGutterHidden() {
      try {
        return localStorage.getItem(GUTTER_STORAGE_KEY) === GUTTER_HIDDEN;
      } catch (_) {
        // אחסון חסום בדפדפן: אין בחירה לזכור, והפס מוצג כרגיל
        return false;
      }
    }

    saveGutterHidden(hidden) {
      try {
        if (hidden) localStorage.setItem(GUTTER_STORAGE_KEY, GUTTER_HIDDEN);
        else localStorage.removeItem(GUTTER_STORAGE_KEY);
      } catch (err) {
        console.warn('[EditorManager] the line-numbers choice was not saved; it holds until this page closes', err);
      }
    }

    async initEditor(container, options = {}) {
      // fixedEditor: עורך קבוע, לעמוד שאין בו בחירה בין עורכים (העורך הציבורי, /markdown-editor).
      // תמיד CodeMirror, בלי כפתור המתג, ובלי להתחשב בהעדפה או לשמור אותה: ההעדפה שייכת לעמודי
      // העריכה וההעלאה, ושמירתה נשלחת ל-API של משתמש מחובר. אם CodeMirror נכשל, העורך הפשוט
      // עולה כרגיל, כדי שאפשר יהיה להמשיך לכתוב, אבל ההעדפה לא נשמרת.
      // textDirection — הכיוון של העורך:
      // - 'rtl' — עורך של טקסט בעברית (העורך הציבורי): הכל מימין לשמאל, חוץ מקוד (rtlExceptCodeBlocks בחבילה של
      //   CodeMirror, לפי הכללים של RtlCode).
      // - 'by-language' — עמודי העריכה וההעלאה, שהשפה בהם מתחלפת בזמן העבודה: כמו 'rtl' כשהשפה של העורך היא Markdown,
      //   ומשמאל לימין בכל שפה אחרת. הכיוון מתחלף יחד עם השפה (updateLanguage).
      // - בלי האפשרות (עמוד שליחת הסניפט) — משמאל לימין, כמו עורך קוד.
      // gutters: false — בלי העמודה שבצד הטקסט, כלומר בלי מספרי שורות ובלי חיצי קיפול (createBasicSetup).
      const {
        language = 'text', value = '', theme = 'dark', fixedEditor = false, textDirection = 'ltr', gutters = true,
      } = options;
      this.fixedEditor = !!fixedEditor;
      if (this.fixedEditor) this.currentEditor = 'codemirror';
      this.textDirection = (textDirection === 'rtl' || textDirection === 'by-language') ? textDirection : 'ltr';
      this.language = language;
      this.gutters = gutters !== false;
      try { console.log('[EditorManager] initEditor called with:', { language, theme, valueLength: (typeof value === 'string' ? value.length : 0) }); } catch(_) {}
      this.textarea = container.querySelector('textarea[name="code"]');
      if (!this.textarea) { try { console.warn('[EditorManager] Textarea not found in container'); } catch(_) {} return; }
      try { console.log('[EditorManager] Textarea found:', this.textarea); } catch(_) {}
      try {
        this.textarea.classList.add('editor-textarea');
      } catch(_) {}
      this.applyTextareaDirection();
      this.guardAgainstTouchesOutside(container);

      this.watchTextareaFullPaste();

      let fallback = false;
      if (this.currentEditor === 'codemirror') {
        try {
          console.log('[EditorManager] Initializing CodeMirror editor...');
          await this.initCodeMirror(container, { language, value, theme });
        } catch (e) {
          // אם Codemirror נכשל – ניפול חזרה לפשוט ונשמור העדפה
          console.warn('Falling back to simple editor due to CM init error', e);
          this.currentEditor = 'simple';
          if (!this.fixedEditor) this.savePreference('simple');
          this.initSimpleEditor(container, { value });
          fallback = true;
        }
      } else {
        this.initSimpleEditor(container, { value });
      }
      // הוסף את כפתור המתג פעם אחת, וטקסט תואם למצב בפועל
      this.addSwitcherButton(container);
      if (fallback) {
        try {
          const btn = container.querySelector('.editor-switcher .btn-switch-editor span');
          if (btn) btn.textContent = 'עורך מתקדם';
          const switcherEl = container.querySelector('.editor-switcher');
          if (switcherEl) this.updateInfoBanner(switcherEl);
        } catch(_) {}
      }
    }

    initSimpleEditor(container, { value }) {
      try {
        if (this.cmInstance) {
          // העתקת התוכן חזרה ל-textarea והרס העורך
          try { this.textarea.value = this.cmInstance.state.doc.toString(); } catch(_) {}
          this.teardownSelectionFix();
          try { this.cmInstance.destroy(); } catch(_) {}
          this.cmInstance = null;
        }
        this.textarea.style.display = 'block';
        const existing = container.querySelector('.codemirror-container');
        if (existing) existing.remove();
        if (typeof value === 'string' && value && this.textarea.value !== value) {
          this.textarea.value = value;
        }
      } catch(_) {}
      this.syncHistoryButtons();
      this.syncGutter();
    }

    async initCodeMirror(container, { language, value, theme }) {
      this.language = language;
      // אם יש כבר טעינה פעילה, נחכה שתסתיים כדי למנוע מצב ביניים
      if (this.isLoading && this.loadingPromise) {
        await this.loadingPromise;
        if (!this.cmInstance) {
          throw new Error('codemirror_init_failed');
        }
        return;
      }

      this.loadingPromise = (async () => {
        try {
          this.isLoading = true;
          this.showLoading(container);
          // עד שהעורך עולה אין לו היסטוריה, ו"בטל" / "בצע שוב" מושבתים (בהחלפה מהעורך הפשוט הם היו פעילים)
          this.syncHistoryButtons();
          this.syncGutter();
          try { console.log('[EditorManager] initCodeMirror called'); } catch(_) {}
          try { console.log('[EditorManager] Loading indicator shown'); } catch(_) {}
          // הסתרת textarea
          this.textarea.style.display = 'none';

          // יצירת container
          const cmWrapper = document.createElement('div');
          cmWrapper.className = 'codemirror-container';
          this.textarea.parentNode.insertBefore(cmWrapper, this.textarea.nextSibling);

          if (!window.CodeMirror6) {
            try { console.log('[EditorManager] window.CodeMirror6 not found, loading modules...'); } catch(_) {}
            // מגן נגד תקיעת טעינה שקטה של מודולים חיצוניים
            // מוגדל ל~30s כדי לאפשר כשל/ניסיון בכל CDN (8s * 3) + שוליים
            await this.withTimeout(this.loadCodeMirror(), 30000, 'codemirror_core_load');
          }

          // אימות בסיסי שהמודולים נטענו עם ה-API הצפוי
          if (!window.CodeMirror6 || !window.CodeMirror6.EditorView || !window.CodeMirror6.EditorState) {
            throw new Error('codemirror_modules_missing');
          }
          const { EditorState, EditorView, basicSetup, Compartment, languageCompartment, themeCompartment } = window.CodeMirror6;

          // השפה של עכשיו, ולא הפרמטר: בזמן שהחבילה נטענה המשתמש כבר יכול היה לבחור שפה אחרת, ו-updateLanguage רשם אותה
          const builtLanguage = this.language;
          const langSupport = await this.withTimeout(this.getLanguageSupport(builtLanguage), 12000, 'codemirror_lang_load');
          // זיהוי theme אפקטיבי מה-HTML (dark/dim => oneDark, custom => no theme)
          // 🎨 Custom themes: לא טוענים oneDark כדי לתת ל-syntax_css CSS classes לעבוד
          const htmlTheme = (typeof document !== 'undefined' && document.documentElement) ? document.documentElement.getAttribute('data-theme') : '';
          const effectiveTheme = (htmlTheme === 'custom') ? 'custom' : ((htmlTheme === 'dark' || htmlTheme === 'dim' || htmlTheme === 'nebula') ? 'dark' : theme);
          const themeExt = await this.withTimeout(this.getTheme(effectiveTheme), 12000, 'codemirror_theme_load');

          // 🎨 Custom themes: טוען dynamic syntax highlighter במקום classHighlighter
          // getSyntaxHighlighter() מחזירה syntaxHighlighting(dynamicStyle) עם צבעים מ-syntax_colors,
          // או syntaxHighlighting(classHighlighter) כ-fallback אם אין syntax_colors
          let customSyntaxHighlighter = null;
          if (htmlTheme === 'custom' && window.CodeMirror6.getSyntaxHighlighter) {
            try {
              customSyntaxHighlighter = window.CodeMirror6.getSyntaxHighlighter();
            } catch(_) {}
          }

          // מתחלף יחד עם השפה (updateLanguage), כמו languageCompartment
          this.directionCompartment = new Compartment();
          const directionExt = this.getTextDirectionExtension(builtLanguage);
          this.markContainerDirection(cmWrapper, directionExt);
          // לפני שה-EditorView נבנה: אחרת הפס מצויר לרגע בכל טעינה, ואז נעלם
          this.syncGutter(cmWrapper);

          const debouncedSync = this.debounce((val) => {
            this.textarea.value = val;
            try { this.textarea.dispatchEvent(new Event('input', { bubbles: true })); } catch(_) {}
          }, 100);

          const state = EditorState.create({
            doc: (this.textarea.value || value || ''),
            extensions: [
              ...this.getBasicSetup(basicSetup),
              languageCompartment.of(langSupport || []),
              themeCompartment.of(themeExt || []),
              // 🎨 אם יש custom theme עם syntax highlighter, מוסיפים אותו כדי לדרוס את ה-classHighlighter שב-basicSetup
              ...(customSyntaxHighlighter ? [customSyntaxHighlighter] : []),
              this.directionCompartment.of(directionExt),
              ...this.getFullPasteExtension(EditorState, EditorView),
              ...this.getHistoryButtonsExtension(EditorView),
              EditorView.lineWrapping,
              EditorView.updateListener.of((update) => {
                if (update.docChanged) {
                  debouncedSync(update.state.doc.toString());
                }
              })
            ]
          });

          this.cmInstance = new EditorView({ state, parent: cmWrapper });
          try { console.log('[EditorManager] CodeMirror editor instance created'); } catch(_) {}
          this.registerSelectionFix();
          this.syncHistoryButtons();
          // והשפה שנבחרה אחרי שהתחלנו לבנות: מה-CDN, גם התמיכה בשפה והערכה נטענות מהרשת. בכוונה בלי await: העורך כבר
          // עומד, והשפה מצטרפת כשהיא מגיעה. המתנה כאן הייתה מחזיקה את isLoading ואת "טוען עורך..." כל עוד הרשת שותקת,
          // ותקרת זמן שזורקת (withTimeout) הייתה מפילה עורך שעובד לעורך הפשוט, ושומרת את זה כהעדפה של המשתמש.
          // updateLanguage תופס ורושם את הכשלים שלו.
          if (this.language !== builtLanguage) this.updateLanguage(this.language);
        } catch (e) {
          console.error('CodeMirror init failed', e);
          this.currentEditor = 'simple';
          this.initSimpleEditor(container, { value });
          try {
            // הסרת באנרי שגיאה קודמים כדי למנוע הצטברות
            container.querySelectorAll('.editor-error-banner').forEach(el => el.remove());
            // הודעת שגיאה ידידותית למשתמש ופעולת fallback
            const errBanner = document.createElement('div');
            errBanner.className = 'editor-error-banner alert alert-error';
            errBanner.style.marginTop = '.5rem';
            errBanner.textContent = 'טעינת העורך המתקדם נכשלה (' + (e.message || 'unknown error') + '). הוחזר לעורך הפשוט.';
            container.appendChild(errBanner);
          } catch(_) {}
          throw e;
        } finally {
          this.hideLoading(container);
          this.isLoading = false;
        }
      })();

      return await this.loadingPromise;
    }

    /**
     * האם העורך מימין לשמאל, בשפה הזו (האפשרות textDirection של initEditor). לפי השפה ולא לפי שם הקובץ: בלוקי הקוד
     * מזוהים לפי המנתח של Markdown, והוא פעיל לפי השפה. שם שנגמר ב-.md מחליף את השפה בעצמו (LanguageDetector.autoDetect
     * ב-file-form-manager.js).
     */
    isRightToLeft(language) {
      if (this.textDirection === 'by-language') return window.MarkdownFile.isLanguage(language);
      return this.textDirection === 'rtl';
    }

    /**
     * הכיוון של העורך הפשוט. מימין לשמאל — כולו: ב-textarea אין כיוון לשורה בודדת, ולכן גם בלוק קוד מימין
     * (editor-textarea--rtl ב-codemirror-custom.css). הסגנון שעל האלמנט גובר על המחלקה, ולכן במעבר לימין הוא מוסר.
     */
    applyTextareaDirection() {
      const ta = this.textarea;
      if (!ta) return;
      const rtl = this.isRightToLeft(this.language);
      ta.setAttribute('dir', rtl ? 'rtl' : 'ltr');
      ta.classList.toggle('editor-textarea--rtl', rtl);
      ta.style.direction = rtl ? '' : 'ltr';
      ta.style.textAlign = rtl ? '' : 'left';
    }

    /** המחלקה של עורך מימין לשמאל (codemirror-custom.css) נכנסת ויוצאת יחד עם התוסף: אחד בלי השני הוא עורך שבור. */
    markContainerDirection(wrapper, directionExt) {
      wrapper.classList.toggle('codemirror-container--rtl', directionExt.length > 0);
    }

    /**
     * האם אפשר להסתיר את מספרי השורות בשפה הזו: רק במסמך Markdown של עמודי העריכה וההעלאה (הכרעת המשתמש, 27.12.2026).
     * בקובץ קוד הפס מוצג תמיד, גם כשהבחירה השמורה היא "מוסתר"; ובעורך הציבורי אין פס מלכתחילה (gutters: false).
     */
    canHideGutter(language) {
      return this.gutters && this.textDirection === 'by-language' && this.isRightToLeft(language);
    }

    /**
     * הכפתור הקטן שמעל הפס: מסתיר את מספרי השורות ומחזיר אותם, והבחירה נשמרת במכשיר לכל המסמכים. חיצי הקיפול יושבים באותו
     * פס, ולכן הם נעלמים וחוזרים איתו. ההסתרה היא מחלקה ולא בנייה מחדש של העורך, ולכן קטעים מקופלים ו"בטל" נשמרים.
     *
     * התנועה: בהצגה הפס נכנס מהצד שלו (MOTION.gutterIn), ובהסתרה הוא נעלם מיד, כדי שהטקסט יזוז פעם אחת ולא בהדרגה. הצד
     * נמדד ולא נגזר מהכיוון: כשהחבילה נטענה מה-CDN העורך משמאל לימין גם ב-Markdown, והפס משמאל.
     */
    toggleGutter() {
      this.gutterHidden = !this.gutterHidden;
      this.saveGutterHidden(this.gutterHidden);
      this.syncGutter();
      const view = this.cmInstance;
      if (!view || this.gutterHidden || !window.AnimUtils) return;
      const strip = view.dom.querySelector('.cm-gutters');
      if (!strip) return;
      const s = strip.getBoundingClientRect(), e = view.dom.getBoundingClientRect();
      const side = s.left + s.right > e.left + e.right ? 1 : -1;
      window.AnimUtils.play([strip], [
        { transform: `translateX(${side * 100}%)` }, { transform: 'none' },
      ], window.AnimUtils.MOTION.gutterIn);
    }

    /**
     * הפס והכפתור שלו, לפי השפה של עכשיו ולפי הבחירה השמורה. **שניהם במקום אחד ובאותו רגע:** הכפתור הוא הדרך היחידה
     * להחזיר פס מוסתר, ולכן כפתור מוסתר ליד פס מוסתר הוא מבוי סתום. בהחלפת שפה זה קורה מיד, בלי לחכות לתמיכה בשפה: מה-CDN
     * היא מגיעה מהרשת, ולפעמים לא מגיעה. (הכיוון של העורך כן מחכה לה, כי הוא מתחלף יחד עם התוסף — updateLanguage.)
     *
     * הפס — מחלקה על המכל של העורך (codemirror-custom.css). הכפתור — מוצג רק כשיש פס להסתיר: מסמך Markdown, ולא בעורך
     * הפשוט; ולחוץ כשהפס מוצג.
     */
    syncGutter(wrapper = this.cmInstance && this.cmInstance.dom.parentElement) {
      const canHide = this.canHideGutter(this.language);
      if (wrapper) wrapper.classList.toggle('codemirror-container--no-gutter', this.gutterHidden && canHide);
      // בלי מדידה מחדש העורך לא יודע שרוחב הטקסט השתנה, והשורה שבראש החלון זזה
      if (this.cmInstance) this.cmInstance.requestMeasure();
      const btn = this._gutterButton;
      if (!btn) return;
      btn.hidden = this.currentEditor !== 'codemirror' || !canHide;
      btn.setAttribute('aria-pressed', String(!this.gutterHidden));
      btn.title = this.gutterHidden ? 'הצג מספרי שורות' : 'הסתר מספרי שורות';
    }

    /**
     * איפה האצבע נגעה באמת בפעם האחרונה (``_lastTouch``), או null אחרי עכבר. עובדה אחת של העמוד, ולכן מאזין אחד על
     * document לכל העורכים שבו.
     */
    recordTouches() {
      if (this._recordsTouches) return;
      this._recordsTouches = true;
      document.addEventListener('pointerdown', (event) => {
        this._lastTouch = event.pointerType === 'mouse' ? null : { x: event.clientX, y: event.clientY };
      }, { capture: true, passive: true });
    }

    /**
     * נגיעה ליד העורך לא נכנסת אליו. אצבע היא שטח ולא נקודה, ו-Chrome מחשיב נגיעה עד כ-10 פיקסלים מהעורך כנגיעה בו: הוא
     * מזיז את הנקודה אל תוך העורך, הסמן נכנס לטקסט, ובנייד נפתחת מקלדת. CSS לא מבטל את זה (מה ש-CSS כן מבטל — "הטקסט
     * הקרוב" — ב-split-view.css, ליד ``.main-content:has(.split-view)``).
     *
     * ``pointerdown`` מגיע עם הנקודה שהאצבע נגעה בה באמת, ו-``mousedown``, שבו הפוקוס עובר, כבר עם הנקודה המתוקנת. לכן
     * הראשון נרשם (recordTouches), והשני נעצר כשהנקודה האמיתית מחוץ לעורך. עכבר לא נוגע: אין לו שטח, ומה שהוא מדווח הוא
     * מה שהוא לחץ.
     */
    guardAgainstTouchesOutside(container) {
      this.recordTouches();
      if (container._touchGuarded) return;
      container._touchGuarded = true;
      container.addEventListener('mousedown', (event) => {
        const touch = this._lastTouch;
        const surface = touch && event.target.closest('.codemirror-container, textarea[name="code"]');
        if (!surface) return;
        const r = surface.getBoundingClientRect();
        if (touch.x >= r.left && touch.x <= r.right && touch.y >= r.top && touch.y <= r.bottom) return;
        event.preventDefault();
        event.stopPropagation();
      }, true);
    }

    /**
     * התוסף של הכיוון, כשהעורך מימין לשמאל בשפה הזו (isRightToLeft); אחרת רשימה ריקה.
     * הוא קיים רק בחבילה המקומית (codemirror.local.js). כשהעורך נטען מה-CDN — הנפילה של loadCodeMirror
     * כשהחבילה המקומית לא עלתה — אין אותו, והעורך נשאר בכיוון אחד, משמאל לימין.
     *
     * הכללים באים מ-RtlCode (utils/rtl-code.js), ליד הכללים של התצוגה: אילו שורות בבלוק קוד הן קוד (codeBlockLtrLines),
     * איזו שורה היא שורה באנגלית, שהפיסוק נשאר בסוף שלה (isLatinOnly), איפה בשורה יש כתובת, שנקראת משמאל לימין
     * (urlIsolates), ואיזו שורה היא כולה כתובת, שנצמדת לשמאל כשהיא נשברת (isUrlLine). הפונקציות נבחרות כאן, כשהעורך נבנה וכשהשפה
     * מתחלפת, והתוסף קורא להן שוב בכל שינוי בטקסט, בגלילה ובהתקדמות של המנתח. לכן בעמוד עם עורך מימין לשמאל
     * rtl-code.js נטען לפני שהעורך נבנה: בלעדיו כל בלוק קוד נשאר כולו משמאל לימין, בשורה באנגלית הנקודה בצד הלא נכון, וכתובת מתבלבלת.
     */
    getTextDirectionExtension(language) {
      if (!this.isRightToLeft(language)) return [];
      const cm = window.CodeMirror6;
      if (cm && typeof cm.rtlExceptCodeBlocks === 'function') {
        const rules = window.RtlCode;
        if (rules) return cm.rtlExceptCodeBlocks(rules.codeBlockLtrLines, rules.isLatinOnly, rules.urlIsolates, rules.isUrlLine);
        console.warn('[EditorManager] RtlCode.codeBlockLtrLines, RtlCode.isLatinOnly, RtlCode.urlIsolates and RtlCode.isUrlLine are missing (utils/rtl-code.js did not load); every code block stays left-to-right, an English line shows its period on the wrong side, an address in a Hebrew line is out of order, and a wrapped address is not aligned to the left');
        return cm.rtlExceptCodeBlocks();
      }
      console.warn('[EditorManager] rtlExceptCodeBlocks is missing from the loaded CodeMirror bundle; the editor stays left-to-right');
      return [];
    }

    /** ``basicSetup``, או בלי העמודה שבצד הטקסט כשביקשו gutters: false (createBasicSetup — בחבילה המקומית
     *  ובמסלול ה-CDN של loadCodeMirror). */
    getBasicSetup(basicSetup) {
      if (this.gutters) return basicSetup;
      const cm = window.CodeMirror6;
      if (cm && typeof cm.createBasicSetup === 'function') {
        return cm.createBasicSetup({ gutters: false });
      }
      console.warn('[EditorManager] createBasicSetup is missing from the loaded CodeMirror bundle; the gutters stay');
      return basicSetup;
    }

    /**
     * הדבקה שמחליפה את כל המסמך — לתוך עורך ריק, או אחרי "בחר הכל" — משאירה את הסמן ואת העורך בתחילת המסמך,
     * ומודיעה לתצוגה החיה לחזור גם היא להתחלה (``editor:document-replaced`` על ה-textarea). בלי זה CodeMirror
     * גלל אל הסמן, שנשאר בסוף הטקסט שהודבק, בזמן שהתצוגה נשארה בראש המסמך. הדבקה לתוך טקסט קיים לא משתנה:
     * שם הסמן אחרי מה שהודבק הוא המקום שבו ממשיכים לכתוב. ``input.paste`` הוא ה-userEvent של הדבקה ב-CodeMirror,
     * וכפתור "הדבק" מסמן כך גם את ההדבקה שלו (``insertTextAtCursor``).
     */
    getFullPasteExtension(EditorState, EditorView) {
      const replacesWholeDocument = (tr) => {
        if (!tr.docChanged || !tr.isUserEvent('input.paste')) return false;
        const oldLength = tr.startState.doc.length;
        let whole = false;
        tr.changes.iterChanges((fromA, toA) => {
          if (fromA === 0 && toA === oldLength) whole = true;
        });
        return whole;
      };
      return [
        EditorState.transactionFilter.of((tr) => (
          replacesWholeDocument(tr)
            ? [tr, { selection: { anchor: 0 }, scrollIntoView: true, sequential: true }]
            : tr
        )),
        EditorView.updateListener.of((update) => {
          if (update.transactions.some(replacesWholeDocument)) this.notifyDocumentReplaced();
        }),
      ];
    }

    notifyDocumentReplaced() {
      if (!this.textarea) return;
      this.textarea.dispatchEvent(new CustomEvent('editor:document-replaced', { bubbles: true }));
    }

    /** המקבילה של getFullPasteExtension בעורך הפשוט: הדבקה שמחליפה את כל הטקסט משאירה את הסמן בהתחלה. */
    watchTextareaFullPaste() {
      const ta = this.textarea;
      if (!ta || ta._fullPasteWatched) return;
      ta._fullPasteWatched = true;
      let wholeBeforePaste = false;
      ta.addEventListener('beforeinput', (event) => {
        if (event.inputType !== 'insertFromPaste') return;
        wholeBeforePaste = ta.selectionStart === 0 && ta.selectionEnd === ta.value.length;
      });
      ta.addEventListener('input', (event) => {
        if (event.inputType !== 'insertFromPaste' || !wholeBeforePaste) return;
        wholeBeforePaste = false;
        this.resetTextareaToStart();
      });
    }

    resetTextareaToStart() {
      const ta = this.textarea;
      if (!ta) return;
      ta.setSelectionRange(0, 0);
      ta.scrollTop = 0;
      this.notifyDocumentReplaced();
    }

    addSwitcherButton(container) {
      if (container.querySelector('.editor-switcher')) return;
      const switcher = document.createElement('div');
      switcher.className = 'editor-switcher';
      switcher.innerHTML = `
        <div class="editor-switcher-row">
          <div class="editor-switcher-actions">
            ${this.fixedEditor ? '' : `<button type="button" class="btn-switch-editor" title="החלף עורך">
              <i class="fas fa-exchange-alt"></i>
              <span>${this.currentEditor === 'simple' ? 'עורך מתקדם' : 'עורך פשוט'}</span>
            </button>`}
            <div class="editor-clipboard-actions" role="group" aria-label="פעולות עריכה">
              <span class="editor-clip-head">
                <button type="button" class="btn-editor-clip btn-editor-history btn-editor-undo" title="בטל (Ctrl+Z)" aria-label="בטל" aria-keyshortcuts="Control+Z">
                  <i class="fas fa-arrow-rotate-left" aria-hidden="true"></i>
                </button>
                <button type="button" class="btn-editor-clip btn-editor-history btn-editor-redo" title="בצע שוב (Ctrl+Y)" aria-label="בצע שוב" aria-keyshortcuts="Control+Y">
                  <i class="fas fa-arrow-rotate-right" aria-hidden="true"></i>
                </button>
                <button type="button" class="btn-editor-clip btn-editor-select" title="בחר את כל הקוד">
                  <i class="fas fa-arrows-alt"></i>
                  <span>בחר הכל</span>
                </button>
                <button type="button" class="btn-editor-clip btn-editor-copy" title="העתק את הקוד">
                  <i class="far fa-copy"></i>
                  <span>העתק</span>
                </button>
              </span>
              <span class="editor-clip-tail">
                <button type="button" class="btn-editor-clip btn-editor-paste" title="הדבק מהלוח">
                  <i class="fas fa-paste"></i>
                  <span>הדבק</span>
                </button>
                <span class="editor-info-slot">
                  <span class="editor-info-status" aria-live="polite"></span>
                  <span class="editor-info-primary"></span>
                </span>
              </span>
            </div>
          </div>
        </div>
      `;
      const codeLabel = container.querySelector('label') || container;
      codeLabel.parentNode.insertBefore(switcher, codeLabel.nextSibling);
      this.updateInfoBanner(switcher);

      const toggleBtn = switcher.querySelector('.btn-switch-editor');
      if (toggleBtn) toggleBtn.addEventListener('click', async () => {
        // לפני החלפת עורך: נזכור את השורה האחרונה שהמשתמש "עומד עליה" (לפי גלילה/viewport)
        const lastLine = this.getCurrentVisibleLine() || 1;
        this._sharedLastLine = lastLine;
        const prev = this.currentEditor;
        this.currentEditor = prev === 'simple' ? 'codemirror' : 'simple';
        if (this.currentEditor === 'codemirror') {
          const lang = this.getSelectedLanguage() || 'text';
          try {
            await this.initCodeMirror(container, { language: lang, value: this.textarea.value, theme: 'dark' });
          } catch (e) {
            this.currentEditor = 'simple';
            this.initSimpleEditor(container, { value: this.textarea.value });
          }
        } else {
          this.initSimpleEditor(container, { value: this.cmInstance ? this.cmInstance.state.doc.toString() : this.textarea.value });
        }
        // אחרי שהעורך החדש מוכן: החזר את המשתמש לאותה שורה (מיקום משותף בין העורכים)
        try {
          const targetLine = this._sharedLastLine || lastLine || 1;
          this._scheduleRestoreLinePosition(targetLine);
        } catch(_) {}
        this.savePreference(this.currentEditor);
        try {
          const label = switcher.querySelector('.btn-switch-editor span');
          if (label) label.textContent = this.currentEditor === 'simple' ? 'עורך מתקדם' : 'עורך פשוט';
        } catch(_) {}
        this.updateInfoBanner(switcher);
      });

      const selectBtn = switcher.querySelector('.btn-editor-select');
      if (selectBtn) {
        selectBtn.addEventListener('click', () => this.handleSelectAll(switcher));
      }
      const copyBtn = switcher.querySelector('.btn-editor-copy');
      if (copyBtn) {
        copyBtn.addEventListener('click', () => this.handleClipboardCopy(switcher));
      }
      const pasteBtn = switcher.querySelector('.btn-editor-paste');
      if (pasteBtn) {
        pasteBtn.addEventListener('click', () => this.handleClipboardPaste(switcher));
      }
      switcher.querySelectorAll('.btn-editor-history').forEach((btn) => {
        // הכפתור לא לוקח את הפוקוס: אם הסמן בעורך הוא נשאר שם (והמקלדת בטאבלט נשארת פתוחה), ואם לא — שום דבר
        // לא מקבל פוקוס, ובטאבלט לא נפתחת מקלדת. ``mousedown`` הוא האירוע שהפוקוס עובר בו, גם בנגיעה.
        btn.addEventListener('mousedown', (event) => event.preventDefault());
      });
      const undoBtn = switcher.querySelector('.btn-editor-undo');
      if (undoBtn) undoBtn.addEventListener('click', () => this.runHistoryCommand('undo'));
      const redoBtn = switcher.querySelector('.btn-editor-redo');
      if (redoBtn) redoBtn.addEventListener('click', () => this.runHistoryCommand('redo'));
      this._historySwitcher = switcher;
      this.syncHistoryButtons();
      this.addGutterButton(switcher);
    }

    /**
     * הכפתור של מספרי השורות (toggleGutter), בתחילת שורת הכפתורים — מעל הפס. בעמוד שאין בו מה להסתיר (העורך הציבורי, עמוד
     * שליחת הסניפט) הוא לא נבנה בכלל, והשורה נשארת כמו שהיא. בעמודי העריכה וההעלאה הוא נבנה תמיד ומוסתר לפי השפה
     * (syncGutter), כי היא מתחלפת בזמן העבודה.
     */
    addGutterButton(switcher) {
      if (!this.gutters || this.textDirection !== 'by-language') return;
      const actions = switcher.querySelector('.editor-switcher-actions');
      const edge = document.createElement('div');
      edge.className = 'editor-switcher-edge';
      edge.innerHTML = `
        <button type="button" class="btn-editor-clip btn-editor-gutter" aria-label="מספרי שורות">
          <svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true">
            <path class="gutter-icon-strip" stroke="none" d="M9 1.7h2.3a1 1 0 0 1 1 1v8.6a1 1 0 0 1-1 1H9z"/>
            <rect x="1.7" y="1.7" width="10.6" height="10.6" rx="1.6"/>
            <path d="M9 1.7v10.6"/>
          </svg>
        </button>
      `;
      actions.replaceWith(edge);
      edge.append(actions);
      this._gutterButton = edge.querySelector('.btn-editor-gutter');
      // הלחיצה לא לוקחת את הפוקוס, כמו "בטל" ו"בצע שוב" (ההסבר ב-addSwitcherButton)
      this._gutterButton.addEventListener('mousedown', (event) => event.preventDefault());
      this._gutterButton.addEventListener('click', () => this.toggleGutter());
      this.syncGutter();
    }

    /**
     * "בטל" / "בצע שוב" מהכפתורים: הפקודות ``undo`` / ``redo`` של ההיסטוריה של CodeMirror, אותן ש-``historyKeymap``
     * של ``@codemirror/commands`` מפעיל ב-Ctrl+Z / Ctrl+Y (נבדק בגרסה 6.10.0), ולכן הכפתור והמקלדת עובדים על אותה
     * היסטוריה. הפוקוס לא עובר לעורך (בטאבלט זה היה פותח מקלדת).
     *
     * **בעורך הפשוט אין כפתורים** (``syncHistoryButtons`` מסתיר אותם). ל-textarea אין היסטוריה משלו: ה"בטל" של
     * הדפדפן (``document.execCommand('undo')``) הוא מחסנית אחת לכל העמוד. נמדד בכרומיום בעמוד העריכה: הקלדה בעורך,
     * ואחריה בשדה שם הקובץ — הכפתור ביטל את מה שהוקלד בשם הקובץ, גם כשהפוקוס הועבר קודם ל-textarea; והפעולה
     * העבירה את הפוקוס ל-textarea, כלומר בטאבלט הייתה פותחת מקלדת.
     */
    runHistoryCommand(direction) {
      if (this.currentEditor !== 'codemirror' || !this.cmInstance) return false;
      const command = window.CodeMirror6 && window.CodeMirror6[direction];
      if (typeof command !== 'function') {
        console.warn(`[EditorManager] ${direction} is missing from the loaded CodeMirror bundle`);
        return false;
      }
      return command(this.cmInstance);
    }

    /**
     * מצב הכפתורים: "בטל" מושבת כשאין מה לבטל, ו"בצע שוב" כשאין מה לבצע שוב (``undoDepth`` / ``redoDepth``), והם
     * מתעדכנים אחרי כל שינוי (``getHistoryButtonsExtension``) ובכל החלפת עורך. בזמן שהעורך המתקדם עוד נטען —
     * מושבתים. בעורך הפשוט — מוסתרים (הסיבה ב-``runHistoryCommand``).
     */
    syncHistoryButtons(state) {
      const switcher = this._historySwitcher;
      if (!switcher) return;
      const undoBtn = switcher.querySelector('.btn-editor-undo');
      const redoBtn = switcher.querySelector('.btn-editor-redo');
      if (!undoBtn || !redoBtn) return;
      const simple = this.currentEditor === 'simple';
      undoBtn.hidden = simple;
      redoBtn.hidden = simple;
      if (simple) return;
      const editorState = state || (this.cmInstance && this.cmInstance.state);
      const cm = window.CodeMirror6;
      if (!editorState || !cm || typeof cm.undoDepth !== 'function' || typeof cm.redoDepth !== 'function') {
        undoBtn.disabled = true;
        redoBtn.disabled = true;
        return;
      }
      undoBtn.disabled = cm.undoDepth(editorState) === 0;
      redoBtn.disabled = cm.redoDepth(editorState) === 0;
    }

    /** מעדכן את כפתורי "בטל" / "בצע שוב" אחרי כל עדכון של העורך שיש בו טרנזקציה (``syncHistoryButtons``). */
    getHistoryButtonsExtension(EditorView) {
      return [
        EditorView.updateListener.of((update) => {
          if (update.transactions.length) this.syncHistoryButtons(update.state);
        }),
      ];
    }

    getSelectedLanguage() {
      try {
        const sel = document.getElementById('languageSelect') || document.getElementById('language');
        const val = sel && sel.value;
        if (typeof val === 'string' && val.trim()) return val;
      } catch(_) {}
      return null;
    }

    inferLanguageFromFilename(filename) {
      try {
        if (!filename || typeof filename !== 'string') {
          return null;
        }
        const normalized = filename.trim().toLowerCase();
        if (!normalized) {
          return null;
        }
        const sanitized = normalized.split(/[\\/]/).pop();
        if (!sanitized || sanitized.endsWith('.')) {
          return null;
        }
        const parts = sanitized.split('.');
        if (parts.length < 2) {
          return null;
        }
        if (parts.length >= 2) {
          const lastTwo = parts.slice(-2).join('.');
          if (EXTENSION_LANGUAGE_MAP[lastTwo]) {
            return EXTENSION_LANGUAGE_MAP[lastTwo];
          }
        }
        const ext = parts[parts.length - 1];
        return EXTENSION_LANGUAGE_MAP[ext] || null;
      } catch(_) {
        return null;
      }
    }

    /**
     * התווית שבקצה שורת הכפתורים — רק בעורך הפשוט ("עורך טקסט בסיסי"). בעורך המתקדם אין תווית: עד נובמבר 2026
     * היא אמרה "קיצורי מקלדת זמינים", ותפסה רוחב שכפתורי "בטל" / "בצע שוב" צריכים (החלטת המשתמש: מי שרגיל לקיצורים
     * ינסה אותם גם כאן).
     */
    updateInfoBanner(switcher) {
      const target = switcher ? switcher.querySelector('.editor-info-primary') : null;
      if (!target) return;
      const simple = this.currentEditor === 'simple';
      target.hidden = !simple;
      target.innerHTML = simple ? '<i class="fas fa-info-circle"></i> עורך טקסט בסיסי' : '';
    }

    // --- Shared position (line) handling between editors ---
    getCurrentVisibleLine() {
      // עדיפות: שורה עליונה שנראית (viewport) כדי לשמר גלילה גם אם הסמן לא זז.
      // fallback: שורת הסמן.
      try {
        if (this.cmInstance && this.cmInstance.state) {
          const view = this.cmInstance;
          try {
            // דרך יציבה: שימוש ב-lineBlockAtHeight עם scrollTop (CM6)
            if (typeof view.lineBlockAtHeight === 'function' && view.scrollDOM && typeof view.scrollDOM.scrollTop === 'number') {
              const block = view.lineBlockAtHeight((view.scrollDOM.scrollTop || 0) + 8);
              const topLine = view.state.doc.lineAt(block.from).number;

              // אם הסמן בתוך ה-viewport – נשמור את שורת הסמן (זה מה שהמשתמש "עומד עליו")
              let cursorLine = null;
              try {
                const head = (view.state.selection && view.state.selection.main) ? view.state.selection.main.head : 0;
                cursorLine = view.state.doc.lineAt(head).number;
              } catch(_) {}

              try {
                const height = (view.scrollDOM && typeof view.scrollDOM.clientHeight === 'number') ? view.scrollDOM.clientHeight : 0;
                if (height && height > 0) {
                  const bottomBlock = view.lineBlockAtHeight((view.scrollDOM.scrollTop || 0) + height - 8);
                  const bottomLine = view.state.doc.lineAt(bottomBlock.from).number;
                  if (cursorLine && cursorLine >= topLine && cursorLine <= bottomLine) {
                    return cursorLine;
                  }
                }
              } catch(_) {}

              if (typeof topLine === 'number' && topLine > 0) return topLine;
            }
          } catch(_) {}
          try {
            // fallback: viewport (אם זמין)
            if (view.viewport && typeof view.viewport.from === 'number') {
              const topLine = view.state.doc.lineAt(view.viewport.from).number;
              if (typeof topLine === 'number' && topLine > 0) return topLine;
            }
          } catch(_) {}
          try {
            const head = (view.state.selection && view.state.selection.main) ? view.state.selection.main.head : 0;
            const ln = view.state.doc.lineAt(head).number;
            if (typeof ln === 'number' && ln > 0) return ln;
          } catch(_) {}
        }
      } catch(_) {}

      try {
        if (this.textarea) {
          const ta = this.textarea;
          const value = ta.value || '';
          const totalLines = Math.max(1, (value.split('\n').length || 1));

          // חישוב שורה של הסמן (cursor)
          let cursorLine = 1;
          try {
            const pos = (typeof ta.selectionStart === 'number') ? ta.selectionStart : 0;
            const before = value.slice(0, Math.max(0, Math.min(pos, value.length)));
            cursorLine = before.split('\n').length || 1;
            cursorLine = Math.min(totalLines, Math.max(1, cursorLine));
          } catch(_) { cursorLine = 1; }

          // חישוב לפי scrollTop/lineHeight (עם fallback בטוח ל-"normal")
          try {
            const lh = this._getTextareaLineHeightPx(ta);
            const topLine = Math.min(totalLines, Math.max(1, Math.floor((ta.scrollTop || 0) / lh) + 1));
            const visibleLines = Math.max(1, Math.floor(((ta.clientHeight || 0) * 1.0) / lh));
            const bottomLine = Math.min(totalLines, Math.max(topLine, topLine + visibleLines - 1));

            // אם הסמן נמצא בתוך ה-viewport, זה בדרך כלל "הקו הפעיל" שהמשתמש מצפה לשמור.
            if (cursorLine >= topLine && cursorLine <= bottomLine) {
              return cursorLine;
            }
            return topLine;
          } catch(_) {}
          return cursorLine || 1;
        }
      } catch(_) {}

      return 1;
    }

    _scheduleRestoreLinePosition(lineNumber) {
      // לפעמים (בעיקר ב-CodeMirror) ה-layout עוד לא הסתיים מיד אחרי init,
      // ואז scroll/selection יכולים "לקפוץ". נעשה ניסיון אחד אחרי frame,
      // ואם עדיין לא הגענו לשורה הרצויה – ניסיון נוסף קצר.
      const target = Math.max(1, parseInt(lineNumber || 1, 10) || 1);
      const attempt = () => {
        try { this.restoreLinePosition(target); } catch(_) {}
      };
      const verifyAndMaybeRetry = () => {
        try {
          const current = this.getCurrentVisibleLine() || 1;
          if (Math.abs(current - target) > 1) {
            attempt();
          }
        } catch(_) {}
      };

      try {
        if (typeof requestAnimationFrame === 'function') {
          requestAnimationFrame(() => {
            attempt();
            setTimeout(verifyAndMaybeRetry, 60);
          });
          return;
        }
      } catch(_) {}

      setTimeout(() => {
        attempt();
        setTimeout(verifyAndMaybeRetry, 60);
      }, 0);
    }

    restoreLinePosition(lineNumber) {
      const line = Math.max(1, parseInt(lineNumber || 1, 10) || 1);
      try {
        if (this.cmInstance && this.cmInstance.state) {
          const view = this.cmInstance;
          const maxLines = Math.max(1, view.state.doc.lines || 1);
          const targetLine = Math.min(maxLines, Math.max(1, line));
          const info = view.state.doc.line(targetLine);
          const pos = info ? info.from : 0;
          try { view.focus(); } catch(_) {}
          view.dispatch({
            selection: { anchor: pos },
            scrollIntoView: true
          });
          return true;
        }
      } catch(_) {}

      try {
        if (this.textarea) {
          const ta = this.textarea;
          const value = ta.value || '';
          const lines = value.split('\n');
          const maxLines = Math.max(1, lines.length || 1);
          const targetLine = Math.min(maxLines, Math.max(1, line));
          // מצא offset לתחילת השורה (1-based)
          let offset = 0;
          for (let i = 0; i < targetLine - 1; i++) {
            offset += (lines[i] || '').length + 1; // + '\n'
          }
          try { ta.focus(); } catch(_) {}
          try { ta.setSelectionRange(offset, offset); } catch(_) {}
          // נסה ליישר גלילה לשורה
          try {
            const lh = this._getTextareaLineHeightPx(ta);
            ta.scrollTop = Math.max(0, (targetLine - 1) * lh);
          } catch(_) {}
          return true;
        }
      } catch(_) {}

      return false;
    }

    getEditorContent() {
      try {
        if (this.cmInstance && this.cmInstance.state) {
          return this.cmInstance.state.doc.toString();
        }
      } catch(_) {}
      try {
        if (this.textarea) {
          return this.textarea.value || '';
        }
      } catch(_) {}
      return '';
    }

    getSelectedTextOrAll() {
      // מחזיר טקסט מסומן (אם יש) עם fallback לכל התוכן.
      // תומך גם ב-CodeMirror 6 (כולל multi-selection) וגם ב-textarea רגיל.
      try {
        if (this.cmInstance && this.cmInstance.state) {
          const view = this.cmInstance;
          const sel = view.state.selection;
          const ranges = sel && Array.isArray(sel.ranges) ? sel.ranges : [];
          const nonEmpty = ranges.filter(r => r && typeof r.from === 'number' && typeof r.to === 'number' && r.from !== r.to);
          if (nonEmpty.length > 0) {
            const parts = [];
            for (const r of nonEmpty) {
              const from = Math.max(0, Math.min(r.from, r.to));
              const to = Math.max(0, Math.max(r.from, r.to));
              try {
                parts.push(view.state.sliceDoc(from, to));
              } catch(_) {
                try {
                  parts.push(view.state.doc.sliceString(from, to));
                } catch(_) {}
              }
            }
            const text = parts.join('\n');
            if (typeof text === 'string' && text.length > 0) {
              return { text, usedSelection: true };
            }
          }
          // חשוב: אם CodeMirror פעיל אבל אין בחירה, אסור ליפול ל-textarea המוסתר
          // כי הוא עלול להכיל selectionStart/End ישנים ותוכן לא מסונכרן מיידית.
          return { text: view.state.doc.toString(), usedSelection: false };
        }
      } catch(_) {}

      try {
        if (this.textarea) {
          const ta = this.textarea;
          const value = ta.value || '';
          const start = (typeof ta.selectionStart === 'number') ? ta.selectionStart : 0;
          const end = (typeof ta.selectionEnd === 'number') ? ta.selectionEnd : start;
          const from = Math.max(0, Math.min(start, end, value.length));
          const to = Math.max(0, Math.min(Math.max(start, end), value.length));
          if (to > from) {
            const selectedText = value.substring(from, to);
            if (typeof selectedText === 'string' && selectedText.length > 0) {
              return { text: selectedText, usedSelection: true };
            }
          }
        }
      } catch(_) {}

      return { text: this.getEditorContent() || '', usedSelection: false };
    }

    getSelectionRange() {
      // מחזיר טווח בחירה/סמן נוכחי (from/to) עבור העורך הפעיל.
      // שימושי במיוחד כשפותחים prompt שעלול לגרום לאיבוד focus/selection.
      try {
        if (this.cmInstance && this.cmInstance.state) {
          const view = this.cmInstance;
          const mainSel = (view.state.selection && view.state.selection.main) ? view.state.selection.main : null;
          const from = mainSel ? Math.max(0, Math.min(mainSel.from, mainSel.to)) : view.state.doc.length;
          const to = mainSel ? Math.max(0, Math.max(mainSel.from, mainSel.to)) : view.state.doc.length;
          return { from, to };
        }
      } catch(_) {}

      try {
        if (this.textarea) {
          const ta = this.textarea;
          const value = ta.value || '';
          const start = (typeof ta.selectionStart === 'number') ? ta.selectionStart : 0;
          const end = (typeof ta.selectionEnd === 'number') ? ta.selectionEnd : start;
          const from = Math.max(0, Math.min(start, end, value.length));
          const to = Math.max(0, Math.min(Math.max(start, end), value.length));
          return { from, to };
        }
      } catch(_) {}

      return { from: 0, to: 0 };
    }

    // ``focus: false`` — בלי להעביר פוקוס לעורך, בלי להזיז את הסמן ובלי לגלול אליו: לשינוי שבא מבחוץ, כמו
    // לחיצה על צ'קבוקס של משימה בתצוגה החיה (בנייד, פוקוס היה פותח מקלדת).
    insertTextAtRange(nextText, from, to, { focus = true } = {}) {
      const text = typeof nextText === 'string' ? nextText : '';
      if (!text) return false;
      const fRaw = (typeof from === 'number' && Number.isFinite(from)) ? from : 0;
      const tRaw = (typeof to === 'number' && Number.isFinite(to)) ? to : fRaw;
      const f = Math.max(0, Math.min(fRaw, tRaw));
      const t = Math.max(0, Math.max(fRaw, tRaw));

      // CodeMirror: החלפה בטווח מפורש (שומר על הטווח גם אחרי blur/prompt)
      try {
        if (this.cmInstance && this.cmInstance.state) {
          const view = this.cmInstance;
          const docLen = view.state.doc.length;
          const fromSafe = Math.max(0, Math.min(f, docLen));
          const toSafe = Math.max(0, Math.min(t, docLen));
          if (!focus) {
            view.dispatch({ changes: { from: fromSafe, to: toSafe, insert: text } });
            return true;
          }
          try { view.focus(); } catch(_) {}
          view.dispatch({
            changes: { from: fromSafe, to: toSafe, insert: text },
            selection: { anchor: fromSafe + text.length },
            scrollIntoView: true
          });
          return true;
        }
      } catch(_) {}

      // textarea: החלפה בטווח מפורש תוך שמירה על Undo/Redo
      try {
        if (this.textarea) {
          const ta = this.textarea;
          const value = ta.value || '';
          const fromSafe = Math.max(0, Math.min(f, value.length));
          const toSafe = Math.max(0, Math.min(t, value.length));
          if (focus) {
            try { ta.focus(); } catch(_) {}
          }

          if (typeof ta.setRangeText === 'function') {
            ta.setRangeText(text, fromSafe, toSafe, focus ? 'end' : 'preserve');
          } else if (focus && document.execCommand && typeof document.execCommand === 'function') {
            // execCommand כותב במקום שבו הפוקוס נמצא, ולכן רק כשהעורך קיבל אותו
            try { ta.setSelectionRange(fromSafe, toSafe); } catch(_) {}
            document.execCommand('insertText', false, text);
          } else {
            const nextValue = value.slice(0, fromSafe) + text + value.slice(toSafe);
            ta.value = nextValue;
            const caret = fromSafe + text.length;
            try { ta.setSelectionRange(caret, caret); } catch(_) {}
          }

          try { ta.dispatchEvent(new Event('input', { bubbles: true })); } catch(_) {}
          return true;
        }
      } catch(_) {}

      return false;
    }

    setEditorContent(nextValue) {
      const value = typeof nextValue === 'string' ? nextValue : '';
      try {
        if (this.cmInstance && this.cmInstance.state) {
          const view = this.cmInstance;
          view.dispatch({
            changes: { from: 0, to: view.state.doc.length, insert: value },
            selection: { anchor: value.length }
          });
        }
      } catch(_) {}
      try {
        if (this.textarea) {
          this.textarea.value = value;
          this.textarea.dispatchEvent(new Event('input', { bubbles: true }));
        }
      } catch(_) {}
    }

    // ``userEvent`` — התווית של הפעולה ב-CodeMirror. כפתור "הדבק" מעביר ``input.paste``, כמו הדבקה מהמקלדת, כדי
    // שהדבקה שמחליפה את כל המסמך תתנהג אותו דבר בשתי הדרכים (getFullPasteExtension).
    insertTextAtCursor(nextText, { userEvent } = {}) {
      const text = typeof nextText === 'string' ? nextText : '';
      if (!text) return false;

      // CodeMirror: החלף בחירה/הדבק בנקודת הסמן
      try {
        if (this.cmInstance && this.cmInstance.state) {
          const view = this.cmInstance;
          const mainSel = (view.state.selection && view.state.selection.main) ? view.state.selection.main : null;
          const from = mainSel ? mainSel.from : view.state.doc.length;
          const to = mainSel ? mainSel.to : view.state.doc.length;
          try { view.focus(); } catch(_) {}
          view.dispatch({
            changes: { from, to, insert: text },
            selection: { anchor: from + text.length },
            scrollIntoView: true,
            ...(userEvent ? { userEvent } : {}),
          });
          return true;
        }
      } catch(_) {}

      // עורך פשוט (textarea): החלף בחירה/הדבק בנקודת הסמן
      try {
        if (this.textarea) {
          const ta = this.textarea;
          const value = ta.value || '';
          const start = (typeof ta.selectionStart === 'number') ? ta.selectionStart : value.length;
          const end = (typeof ta.selectionEnd === 'number') ? ta.selectionEnd : start;
          try { ta.focus(); } catch(_) {}

          // חשוב: להימנע משינוי ישיר של value כדי לשמור Undo/Redo
          if (typeof ta.setRangeText === 'function') {
            ta.setRangeText(text, start, end, 'end');
          } else if (document.execCommand && typeof document.execCommand === 'function') {
            try { ta.setSelectionRange(start, end); } catch(_) {}
            document.execCommand('insertText', false, text);
          } else {
            // fallback אחרון - עלול לשבור Undo/Redo
            const nextValue = value.slice(0, start) + text + value.slice(end);
            ta.value = nextValue;
            const caret = start + text.length;
            try { ta.setSelectionRange(caret, caret); } catch(_) {}
          }

          try { ta.dispatchEvent(new Event('input', { bubbles: true })); } catch(_) {}
          return true;
        }
      } catch(_) {}

      return false;
    }

    async handleClipboardCopy(switcher) {
      const { text: content, usedSelection } = this.getSelectedTextOrAll();
      let success = false;
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(content);
          success = true;
        }
      } catch (err) {
        console.warn('clipboard write failed', err);
      }
      if (!success) {
        try {
          const helper = document.createElement('textarea');
          helper.value = content;
          helper.setAttribute('readonly', '');
          helper.style.position = 'fixed';
          helper.style.opacity = '0';
          helper.style.pointerEvents = 'none';
          document.body.appendChild(helper);
          helper.focus();
          helper.select();
          helper.setSelectionRange(0, helper.value.length);
          success = document.execCommand('copy');
          helper.remove();
        } catch (err) {
          console.warn('execCommand copy failed', err);
          success = false;
        }
      }
      this.showClipboardNotice(
        switcher,
        success ? (usedSelection ? 'הקטע הנבחר הועתק' : 'כל הקוד הועתק') : 'נכשלה העתקה'
      );
    }

    async handleClipboardPaste(switcher) {
      let text = '';
      let usedPrompt = false;
      try {
        if (navigator.clipboard && navigator.clipboard.readText) {
          text = await navigator.clipboard.readText();
        } else {
          usedPrompt = true;
          text = window.prompt('הדבק כאן את הקוד שברצונך להכניס לעורך:') || '';
        }
      } catch (err) {
        console.warn('clipboard read failed', err);
        usedPrompt = true;
        text = window.prompt('הדבק כאן את הקוד שברצונך להכניס לעורך:') || '';
      }
      if (!text) {
        this.showClipboardNotice(switcher, usedPrompt ? 'לא הוזן טקסט' : 'הלוח ריק');
        return;
      }
      // התנהגות רצויה: הדבקה במיקום הסמן בלבד (או החלפה אם מסומן טקסט)
      const ta = this.currentEditor === 'simple' ? this.textarea : null;
      const wholeTextarea = !!ta && ta.selectionStart === 0 && ta.selectionEnd === ta.value.length;
      const ok = this.insertTextAtCursor(text, { userEvent: 'input.paste' });
      if (ok && wholeTextarea) this.resetTextareaToStart();
      if (!ok) {
        // fallback נדיר: אם לא הצלחנו לזהות סמן/בחירה, לא נחסום את המשתמש
        this.setEditorContent(text);
      }
      this.showClipboardNotice(switcher, 'הטקסט הודבק');
    }

    showClipboardNotice(switcher, message) {
      if (!switcher) return;
      try {
        const status = switcher.querySelector('.editor-info-status');
        if (!status) return;
        status.textContent = message || '';
        if (!this._statusTimers) {
          this._statusTimers = new WeakMap();
        }
        const prevTimer = this._statusTimers.get(status);
        if (prevTimer) clearTimeout(prevTimer);
        if (!message) return;
        const timer = setTimeout(() => {
          status.textContent = '';
          this._statusTimers.delete(status);
        }, 2500);
        this._statusTimers.set(status, timer);
      } catch(_) {}
    }

    handleSelectAll(switcher) {
      const success = this.selectAllContent({ scrollIntoView: true });
      this.showClipboardNotice(switcher, success ? 'כל הקוד סומן' : 'לא היה מה לסמן');
    }

    registerSelectionFix() {
      try {
        this.teardownSelectionFix();
        if (!this.cmInstance || !this.cmInstance.contentDOM) return;
        const handler = (event) => {
          const key = (event.key || '').toLowerCase();
          if (key === 'a' && (event.metaKey || event.ctrlKey)) {
            event.preventDefault();
            this.selectAllContent({ scrollIntoView: true, silent: true });
          }
        };
        this.cmInstance.contentDOM.addEventListener('keydown', handler);
        this._selectionFixHandler = handler;
      } catch(_) {}
    }

    teardownSelectionFix() {
      try {
        if (this._selectionFixHandler && this.cmInstance && this.cmInstance.contentDOM) {
          this.cmInstance.contentDOM.removeEventListener('keydown', this._selectionFixHandler);
        }
      } catch(_) {}
      this._selectionFixHandler = null;
    }

    unfoldAllSections() {
      try {
        if (!this.cmInstance) return;
        const mods = (window.CodeMirror6 && window.CodeMirror6._mods) || {};
        if (mods.langMod && typeof mods.langMod.unfoldAll === 'function') {
          mods.langMod.unfoldAll(this.cmInstance);
          return;
        }
        if (mods.foldMod && typeof mods.foldMod.unfoldAll === 'function') {
          mods.foldMod.unfoldAll(this.cmInstance);
        }
      } catch(_) {}
    }

    selectAllContent({ scrollIntoView = false, silent = false } = {}) {
      try {
        if (this.cmInstance && this.cmInstance.state) {
          this.unfoldAllSections();
          this.cmInstance.focus();
          const docLength = this.cmInstance.state.doc.length;
          this.cmInstance.dispatch({
            selection: { anchor: 0, head: docLength },
            scrollIntoView
          });
          return docLength > 0 || !silent;
        }
        if (this.textarea) {
          this.textarea.focus();
          this.textarea.select();
          return this.textarea.value && this.textarea.value.length > 0;
        }
      } catch(_) {}
      return false;
    }

    /**
     * מחליף את השפה של העורך, ואיתה את הכיוון שלו (isRightToLeft). הטקסט לא משתנה, ולכן הטופס לא נחשב "שונה" בגלל ההחלפה.
     * השפה נרשמת ב-this.language גם כשאין עורך מתקדם: העורך הפשוט מקבל ממנה את הכיוון שלו, ועורך שעוד נטען — את השפה
     * (initCodeMirror).
     */
    async updateLanguage(lang) {
      this.language = lang;
      this.applyTextareaDirection();
      this.syncGutter();
      if (!this.cmInstance || !window.CodeMirror6) return;
      try {
        const { languageCompartment } = window.CodeMirror6;
        const support = await this.getLanguageSupport(lang);
        // בזמן ההמתנה (מה-CDN התמיכה בשפה נטענת מהרשת) אפשר היה לבחור שפה אחרת, או לעבור לעורך הפשוט
        const view = this.cmInstance;
        if (this.language !== lang || !view) return;
        const directionExt = this.getTextDirectionExtension(lang);
        this.markContainerDirection(view.dom.parentElement, directionExt);
        view.dispatch({
          effects: [
            languageCompartment.reconfigure(support || []),
            this.directionCompartment.reconfigure(directionExt),
          ],
        });
        // CodeMirror קורא את הכיוון של העורך מה-CSS רק במדידה, והחלפה של מחלקה על המכל לא מפעילה אותה לבד
        view.requestMeasure();
      } catch(e) { console.warn('updateLanguage failed', e); }
    }

    async updateTheme(themeName) {
      if (!this.cmInstance || !window.CodeMirror6) return;
      this.themeTurn += 1;
      const turn = this.themeTurn;
      try {
        const { themeCompartment } = window.CodeMirror6;
        const themeExt = await this.getTheme(themeName);
        // כמו ב-updateLanguage: מה-CDN הערכה הכהה נטענת מהרשת והבהירה לא, ולכן בקשה ישנה יכולה לחזור אחרי החדשה. ובינתיים אפשר
        // היה לעבור לעורך הפשוט
        const view = this.cmInstance;
        if (this.themeTurn !== turn || !view) return;
        view.dispatch({ effects: themeCompartment.reconfigure(themeExt || []) });
      } catch(e) { console.warn('updateTheme failed', e); }
    }

    async loadCodeMirror() {
      // נסה קודם טעינה מקומית (bundle) כדי לעבוד גם ללא CDN
      try {
        // הכתובת נגזרת מזו של הקובץ הזה: אותה תיקייה ואותו ``?v=`` שהתבנית כתבה, ולכן החבילה נשמרת במטמון של הדפדפן ומתחלפת
        // בדיפלוי. ``import.meta.url`` כי הקובץ הוא מודול, ובמודול ``document.currentScript`` הוא ``null``. עד דצמבר 2026 ה-``?v=``
        // היה השעה הנוכחית, והחבילה ירדה מחדש בכל כניסה לעמוד.
        const ownUrl = new URL(import.meta.url);
        const bundleUrl = new URL('codemirror.local.js', ownUrl);
        bundleUrl.search = ownUrl.search;
        const localUrl = bundleUrl.href;

        try { console.log('[EditorManager] Attempting to load local CodeMirror bundle from:', localUrl); } catch(_) {}
        
        // טעינה באמצעות תגית script רגילה (יותר אמין מ-dynamic import בסביבות מסוימות)
        await new Promise((resolve, reject) => {
            const s = document.createElement('script');
            // הערה: הסרנו את type="module" כי ה-build עבר לפורמט IIFE
            // s.type = 'module'; 
            s.src = localUrl;
            s.onload = () => {
                try { console.log('[EditorManager] Script tag loaded successfully'); } catch(_) {}
                resolve();
            };
            s.onerror = (e) => {
                try { console.error('[EditorManager] Script tag failed to load', e); } catch(_) {}
                reject(new Error('Script tag load failed'));
            };
            document.head.appendChild(s);
        });

        // בדיקה האם ה-API זמין (ה-bundle אמור להגדיר את window.CodeMirror6)
        if (window.CodeMirror6 && window.CodeMirror6.EditorView && window.CodeMirror6.EditorState) {
          this._cdnUrl = null;
          try { console.log('[EditorManager] Local CodeMirror bundle loaded successfully (immediate check)'); } catch(_) {}
          return;
        } else {
             try { console.warn('[EditorManager] Local script loaded but CodeMirror6 missing. keys:', window.CodeMirror6 ? Object.keys(window.CodeMirror6) : 'undefined'); } catch(_) {}
        }

        // המתנה קצרה (עד ~2000ms) למקרה שה-bundle מגדיר את window.CodeMirror6 באיחור קצר
        // הוגדל מ-500ms ל-2000ms ליתר ביטחון
        {
          let attempts = 0;
          while (
            (!window.CodeMirror6 ||
             !window.CodeMirror6.EditorView ||
             !window.CodeMirror6.EditorState) &&
            attempts < 40
          ) {
            await new Promise((resolve) => setTimeout(resolve, 50));
            attempts++;
          }
        }

        if (window.CodeMirror6 && window.CodeMirror6.EditorView && window.CodeMirror6.EditorState) {
          this._cdnUrl = null;
          try { console.log('[EditorManager] Local CodeMirror bundle attached on window'); } catch(_) {}
          return;
        }

        console.warn('codemirror.local.js נטען אבל window.CodeMirror6 חסר או לא תקין');
      } catch (e) {
        console.error('אי אפשר לטעון את bundle המקומי של CodeMirror:', e);
        /* נמשיך ל-CDN אם אין bundle מקומי או כשהנתיב המקומי לא זמין */
      }

      // בוחרים CDN אחד לכלל המודולים כדי למנוע ערבוב מחלקות/סינגלטונים
      const cdnCandidates = [
        { name: 'jsdelivr', url: (pkg) => `https://cdn.jsdelivr.net/npm/${pkg}@6?module` },
        { name: 'unpkg',    url: (pkg) => `https://unpkg.com/${pkg}@6?module` },
        // fallback אחרון: שימוש ב-esm.sh תוך הצבעה לגרסת משנה יציבה יותר במידת האפשר
        { name: 'esm',      url: (pkg) => `https://esm.sh/${pkg}@6?bundle` }
      ];

      let chosen = null;
      let stateMod, viewMod, cmdMod, langMod, searchMod, acMod, gutterMod, cbMod, mbMod, foldMod;
      let lastErr;
      for (const cdn of cdnCandidates) {
        try {
          const u = cdn.url;
          // טוענים את כל מודולי הבסיס במקביל עם timeout הגיוני
          const [
            state,
            view,
            cmd,
            lang,
            search,
            ac,
            gutter,
            closebrackets,
            matchbrackets,
            fold
          ] = await Promise.all([
            this.withTimeout(import(u('@codemirror/state')), 12000, '@codemirror/state'),
            this.withTimeout(import(u('@codemirror/view')), 12000, '@codemirror/view'),
            this.withTimeout(import(u('@codemirror/commands')), 12000, '@codemirror/commands'),
            this.withTimeout(import(u('@codemirror/language')), 12000, '@codemirror/language'),
            this.withTimeout(import(u('@codemirror/search')), 12000, '@codemirror/search'),
            this.withTimeout(import(u('@codemirror/autocomplete')), 12000, '@codemirror/autocomplete'),
            this.withTimeout(import(u('@codemirror/gutter')), 12000, '@codemirror/gutter'),
            this.withTimeout(import(u('@codemirror/closebrackets')), 12000, '@codemirror/closebrackets'),
            this.withTimeout(import(u('@codemirror/matchbrackets')), 12000, '@codemirror/matchbrackets'),
            this.withTimeout(import(u('@codemirror/fold')), 12000, '@codemirror/fold')
          ]);
          stateMod = state; viewMod = view; cmdMod = cmd; langMod = lang; searchMod = search; acMod = ac; gutterMod = gutter; cbMod = closebrackets; mbMod = matchbrackets; foldMod = fold;
          chosen = cdn;
          break;
        } catch (e) {
          lastErr = e;
          // ננסה את ה-CDN הבא
        }
      }
      if (!chosen) throw lastErr || new Error('codemirror_core_import_failed');
      try { console.log('[EditorManager] CDN selected:', chosen.name); } catch(_) {}

      // שמירת ה-CDN הנבחר לשימוש בהמשך (שפות/נושא)
      this._cdnUrl = chosen.url;

      // אותה אפשרות כמו createBasicSetup בחבילה המקומית (codemirror.bundle.entry.mjs): gutters: false — בלי
      // מספרי שורות ובלי חיצי קיפול
      const createBasicSetup = ({ gutters = true } = {}) => [
        (gutters && gutterMod && typeof gutterMod.lineNumbers === 'function') ? gutterMod.lineNumbers() : [],
        (gutters && viewMod && typeof viewMod.highlightActiveLineGutter === 'function') ? viewMod.highlightActiveLineGutter() : [],
        (viewMod && typeof viewMod.highlightSpecialChars === 'function') ? viewMod.highlightSpecialChars() : [],
        (cmdMod && typeof cmdMod.history === 'function') ? cmdMod.history() : [],
        !gutters ? [] : (foldMod && typeof foldMod.foldGutter === 'function') ? foldMod.foldGutter() : (langMod && typeof langMod.foldGutter === 'function') ? langMod.foldGutter() : [],
        (viewMod && typeof viewMod.drawSelection === 'function') ? viewMod.drawSelection() : [],
        (viewMod && typeof viewMod.dropCursor === 'function') ? viewMod.dropCursor() : [],
        stateMod.EditorState.allowMultipleSelections.of(true),
        (mbMod && typeof mbMod.bracketMatching === 'function') ? mbMod.bracketMatching() : (langMod && typeof langMod.bracketMatching === 'function') ? langMod.bracketMatching() : [],
        (cbMod && typeof cbMod.closeBrackets === 'function') ? cbMod.closeBrackets() : [],
        (acMod && typeof acMod.autocompletion === 'function') ? acMod.autocompletion() : [],
        (viewMod && typeof viewMod.rectangularSelection === 'function') ? viewMod.rectangularSelection() : [],
        (viewMod && typeof viewMod.crosshairCursor === 'function') ? viewMod.crosshairCursor() : [],
        (viewMod && typeof viewMod.highlightActiveLine === 'function') ? viewMod.highlightActiveLine() : [],
        (searchMod && typeof searchMod.highlightSelectionMatches === 'function') ? searchMod.highlightSelectionMatches() : [],
        (viewMod && typeof viewMod.keymap === 'object' && typeof viewMod.keymap.of === 'function') ? viewMod.keymap.of([
          ...(cbMod && Array.isArray(cbMod.closeBracketsKeymap) ? cbMod.closeBracketsKeymap : (acMod && Array.isArray(acMod.closeBracketsKeymap) ? acMod.closeBracketsKeymap : [])),
          ...(Array.isArray(cmdMod?.defaultKeymap) ? cmdMod.defaultKeymap : []),
          ...(Array.isArray(searchMod?.searchKeymap) ? searchMod.searchKeymap : []),
          ...(Array.isArray(cmdMod?.historyKeymap) ? cmdMod.historyKeymap : []),
          ...(Array.isArray(foldMod?.foldKeymap) ? foldMod.foldKeymap : (Array.isArray(langMod?.foldKeymap) ? langMod.foldKeymap : [])),
          ...(Array.isArray(acMod?.completionKeymap) ? acMod.completionKeymap : [])
        ]) : []
      ];
      const basicSetup = createBasicSetup();

      try { console.log('[EditorManager] CodeMirror core modules loaded'); } catch(_) {}
      window.CodeMirror6 = {
        EditorState: stateMod.EditorState,
        EditorView: viewMod.EditorView,
        basicSetup,
        createBasicSetup,
        keymap: viewMod.keymap,
        Compartment: stateMod.Compartment,
        languageCompartment: new stateMod.Compartment(),
        themeCompartment: new stateMod.Compartment(),
        // ההיסטוריה — כמו בחבילה המקומית (codemirror.bundle.entry.mjs), לכפתורי "בטל" ו"בצע שוב"
        undo: cmdMod.undo,
        redo: cmdMod.redo,
        undoDepth: cmdMod.undoDepth,
        redoDepth: cmdMod.redoDepth,
        _cdnUrl: this._cdnUrl,
        // Expose modules for diagnostics
        _mods: { stateMod, viewMod, cmdMod, langMod, searchMod, acMod, gutterMod, cbMod, mbMod, foldMod }
      };
    }

    async getLanguageSupport(lang) {
      // אם bundle מקומי זמין – נשתמש בו
      try {
        if (window.CodeMirror6 && typeof window.CodeMirror6.getLanguageSupport === 'function') {
          return window.CodeMirror6.getLanguageSupport(lang);
        }
      } catch(_) {}
      const gen = this._cdnUrl || ((pkg) => `https://cdn.jsdelivr.net/npm/${pkg}@6?module`);
      const key = String(lang || '').toLowerCase();
      try {
        switch (key) {
          case 'text':
          case 'plain':
            return [];
          case 'python': {
            const m = await import(gen('@codemirror/lang-python')); return m.python();
          }
          case 'javascript': {
            const m = await import(gen('@codemirror/lang-javascript')); return m.javascript();
          }
          case 'typescript': {
            const m = await import(gen('@codemirror/lang-javascript')); return m.javascript({ typescript: true });
          }
          case 'html': {
            const m = await import(gen('@codemirror/lang-html')); return m.html();
          }
          case 'css': {
            const m = await import(gen('@codemirror/lang-css')); return m.css();
          }
          case 'sql': {
            const m = await import(gen('@codemirror/lang-sql')); return m.sql();
          }
          case 'json': {
            const m = await import(gen('@codemirror/lang-json')); return m.json();
          }
          case 'markdown':
          case 'md': {
            // 🎨 Markdown with nested code block highlighting
            // Load common languages for fenced code blocks
            const [mdModule, langModule, pyModule, jsModule, htmlModule, cssModule, jsonModule, sqlModule, xmlModule] = await Promise.all([
              import(gen('@codemirror/lang-markdown')),
              import(gen('@codemirror/language')),
              import(gen('@codemirror/lang-python')),
              import(gen('@codemirror/lang-javascript')),
              import(gen('@codemirror/lang-html')),
              import(gen('@codemirror/lang-css')),
              import(gen('@codemirror/lang-json')),
              import(gen('@codemirror/lang-sql')),
              import(gen('@codemirror/lang-xml')),
            ]);
            const { LanguageDescription } = langModule;
            const codeLanguages = [
              LanguageDescription.of({ name: 'python', alias: ['py', 'python3'], extensions: ['py', 'pyw'], load: () => Promise.resolve(pyModule.python()) }),
              LanguageDescription.of({ name: 'javascript', alias: ['js', 'node'], extensions: ['js', 'mjs', 'cjs'], load: () => Promise.resolve(jsModule.javascript()) }),
              LanguageDescription.of({ name: 'typescript', alias: ['ts'], extensions: ['ts', 'tsx'], load: () => Promise.resolve(jsModule.javascript({ typescript: true })) }),
              LanguageDescription.of({ name: 'html', alias: ['htm'], extensions: ['html', 'htm'], load: () => Promise.resolve(htmlModule.html()) }),
              LanguageDescription.of({ name: 'css', extensions: ['css'], load: () => Promise.resolve(cssModule.css()) }),
              LanguageDescription.of({ name: 'json', extensions: ['json'], load: () => Promise.resolve(jsonModule.json()) }),
              LanguageDescription.of({ name: 'sql', extensions: ['sql'], load: () => Promise.resolve(sqlModule.sql()) }),
              LanguageDescription.of({ name: 'xml', extensions: ['xml', 'xsl', 'xsd'], load: () => Promise.resolve(xmlModule.xml()) }),
            ];
            return mdModule.markdown({ codeLanguages });
          }
          case 'xml': {
            const m = await import(gen('@codemirror/lang-xml')); return m.xml();
          }
          case 'bash':
          case 'shell': {
            const m = await import(gen('@codemirror/lang-shell')); return m.shell();
          }
          case 'go': {
            const m = await import(gen('@codemirror/lang-go')); return m.go();
          }
          case 'java': {
            const m = await import(gen('@codemirror/lang-java')); return m.java();
          }
          case 'yaml': {
            const m = await import(gen('@codemirror/lang-yaml')); return m.yaml();
          }
          case 'csharp': {
            try {
              const langMod = await import(gen('@codemirror/language'));
              const legacy = await import(gen('@codemirror/legacy-modes/mode/clike'));
              if (langMod && legacy && legacy.csharp && langMod.StreamLanguage && typeof langMod.StreamLanguage.define === 'function') {
                return langMod.StreamLanguage.define(legacy.csharp);
              }
            } catch (err) {
              console.warn('C# language load failed, continuing without language support', err);
            }
            return [];
          }
          default:
            return [];
        }
      } catch(err) {
        console.warn('Language load failed, continuing without language support', err);
        return [];
      }
    }

    async getTheme(name) {
      try {
        if (window.CodeMirror6 && typeof window.CodeMirror6.getTheme === 'function') {
          return window.CodeMirror6.getTheme(name);
        }
      } catch(_) {}
      if (name === 'dark') {
        const gen = this._cdnUrl || ((pkg) => `https://cdn.jsdelivr.net/npm/${pkg}@6?module`);
        try { const mod = await import(gen('@codemirror/theme-one-dark')); return mod.oneDark || []; } catch(err) { console.warn('Theme load failed, using default theme', err); return []; }
      }
      return [];
    }

    debounce(fn, wait) {
      let t;
      return (...args) => {
        clearTimeout(t);
        t = setTimeout(() => fn(...args), wait);
      };
    }

    // מגן כללי ל-async שמונע תקיעות שקטות ומדווח הקשר לשגיאה
    withTimeout(promise, ms, label) {
      return new Promise((resolve, reject) => {
        let settled = false;
        const id = setTimeout(() => {
          if (settled) return;
          settled = true;
          const err = new Error(`timeout_${label || 'operation'}`);
          err.code = 'ETIMEOUT';
          reject(err);
        }, ms);
        Promise.resolve(promise).then(
          (val) => { if (!settled) { settled = true; clearTimeout(id); resolve(val); } },
          (err) => { if (!settled) { settled = true; clearTimeout(id); reject(err); } }
        );
      });
    }

    showLoading(container){
      if (container.querySelector('.editor-loading')) return;
      const el = document.createElement('div');
      el.className = 'editor-loading';
      el.innerHTML = '<div class="spinner"><i class="fas fa-spinner fa-spin"></i> טוען עורך...</div>';
      container.classList.add('editor-transitioning');
      container.appendChild(el);
      try {
        const btn = container.querySelector('.btn-switch-editor');
        if (btn) { btn.disabled = true; btn.classList.add('is-loading'); }
      } catch(_) {}
    }
    hideLoading(container){
      const el = container.querySelector('.editor-loading');
      if (el) el.remove();
      container.classList.remove('editor-transitioning');
      try {
        const btn = container.querySelector('.btn-switch-editor');
        if (btn) { btn.disabled = false; btn.classList.remove('is-loading'); }
      } catch(_) {}
    }
  }

  window.editorManager = new EditorManager();
  try { console.log('[EditorManager] Assigned window.editorManager instance'); } catch(_) {}
})();
