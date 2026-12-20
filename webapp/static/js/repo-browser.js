/**
 * Repo Browser - Main JavaScript Module
 * 
 * Features:
 * - Tree View with lazy loading
 * - CodeMirror integration
 * - Global search with keyboard shortcuts
 * - Resizable sidebar
 * - Recent files (localStorage)
 */

// ========================================
// Configuration
// ========================================

const CONFIG = {
    // repoName יוגדר דינמית מה-HTML או מ-localStorage
    get repoName() {
        // 1. מ-HTML (הוזרק מה-template)
        const repoElement = document.getElementById('current-repo-name');
        const fromHtml = repoElement?.dataset?.repo;
        const source = repoElement?.dataset?.source || 'default';
        const fromStorage = localStorage.getItem('selectedRepo');
        if (fromStorage && (!fromHtml || source === 'default')) {
            return fromStorage;
        }
        if (fromHtml) return fromHtml;

        // 2. מ-localStorage
        if (fromStorage) return fromStorage;

        // 3. ברירת מחדל
        return 'CodeBot';
    },
    apiBase: '/repo/api',
    maxRecentFiles: 5,
    searchDebounceMs: 300,
    modeMap: {
        'python': 'python',
        'javascript': 'javascript',
        'typescript': 'javascript',
        'html': 'htmlmixed',
        'css': 'css',
        'scss': 'css',
        'json': 'javascript',
        'yaml': 'yaml',
        'markdown': 'markdown',
        'shell': 'shell',
        'bash': 'shell',
        'sql': 'sql',
        'text': 'null'
    }
};

/**
 * בודק אם הקובץ הוא קובץ Markdown
 */
function isMarkdownFile(path) {
    if (window.MarkdownLiveRenderer && typeof MarkdownLiveRenderer.isMarkdownFile === 'function') {
        return MarkdownLiveRenderer.isMarkdownFile(path);
    }
    if (!path) return false;
    const ext = path.split('.').pop().toLowerCase();
    return ext === 'md' || ext === 'markdown';
}

/**
 * בודק אם השפה היא Markdown
 */
function isMarkdownLanguage(language) {
    if (window.MarkdownLiveRenderer && typeof MarkdownLiveRenderer.isMarkdownLanguage === 'function') {
        return MarkdownLiveRenderer.isMarkdownLanguage(language);
    }
    if (!language) return false;
    const lang = language.toLowerCase();
    return lang === 'markdown' || lang === 'md';
}

// Current repo state (can change during session)
let currentRepo = CONFIG.repoName;
let repoMetadataByName = {};
let repoDropdownDocListenerAttached = false;

/**
 * דולק כל עוד מעבר בין ריפואים באוויר.
 *
 * **מה הוא סוגר:** ``switchRepo`` מקדם את ``currentRepo`` סינכרונית — וזה
 * מכוון ואין להפוך אותו, כי ``getRepoParam`` בונה ממנו כל קריאת API והשער
 * בראש ``switchRepo`` משווה מולו. אבל התצוגה מתעדכנת רק אחרי ההמתנות
 * שבדרך, ולעץ אין מצב טעינה, ולכן הוא נשאר מרונדר וקליקבילי כל אותו זמן.
 * בחירת קובץ בחלון הזה שולחת נתיב של הריפו הקודם מול ``getRepoParam()``
 * של החדש — קובץ שגוי או 404.
 *
 * **למה דגל אחד ב-``selectFile`` ולא נעילה של העץ:** ``selectFile`` היא
 * נקודת ההתכנסות של כל דרכי הפתיחה, וכל אחת מהן יושבת בקונטיינר אחר.
 * נעילה של העץ הייתה סוגרת חלק מהן, ומנייה של הנתיבים מתיישנת ברגע
 * שנוסף הבא. ``fileSelectionSeq`` שומר על בחירות שכבר באוויר; הדגל הזה
 * משלים אותו עבור בחירות חדשות שנפתחות בתוך החלון.
 */
let repoSwitchInFlight = false;

/**
 * התקרה על בקשה יוצאת שמחזיקה מצב.
 *
 * **למה זה נחוץ:** ``repoSwitchInFlight`` מכובה ב-``finally``, אבל
 * ``finally`` רץ רק כשגוף הפונקציה חוזר. חיבור half-open — מעבר רשת
 * בנייד, NAT שנפל — אינו עונה ואינו מתנתק, ו-``fetch`` בלי סיגנל תלוי
 * לנצח. בלי תקרה הדגל נשאר דלוק, והדפדפן נעול על פתיחת קבצים עד ריענון.
 * בשרת אין תקרה שתסיים את ההמתנה במקומנו: worker של gevent מודד את שתיקת
 * ה-worker ולא את אורך הבקשה (``docs/performance-sticky-notes``).
 *
 * ``AbortSignal.timeout`` נדחה עם ``TimeoutError`` ולא עם ``AbortError``,
 * ולכן הוא **אינו** נבלע ב-``catch`` של ``initTree`` ו-``loadFileTypes``
 * שמתעלמים מביטול מכוון — והמשתמש רואה הודעת שגיאה במקום עץ ישן.
 * מקור: MDN, ``AbortSignal.timeout()`` — *"The signal aborts with a
 * TimeoutError DOMException on timeout"*, Baseline מאפריל 2024.
 *
 * **המספר לא נמדד מול הייצור** — אין לי גישה ל-access_logs מכאן. הוא נגזר
 * מהתקרה שכן נמדדה בריפו: ``FETCH_TIMEOUT_MS`` ב-``webapp/templates/base.html``
 * עומד על 15 שניות מול מקסימום נמדד של 5.32 שניות בדגימת התזכורות. עץ הריפו
 * כבד יותר מאותו endpoint — ``api_tree`` ב-``webapp/routes/repo_browser.py``
 * מריץ ``find`` ו-``distinct`` עם regex על ``repo_files`` — ולכן נבחר כפול.
 * התקרה קיימת כדי שהדגל ישתחרר, לא כדי לכוון ביצועים.
 */
const REQUEST_DEADLINE_MS = 30 * 1000;

/**
 * מחזיר את ה-``signal`` שיש להעביר ל-``fetch``: התקרה לבדה, או התקרה
 * מחוברת לסיגנל הביטול שהקורא כבר מחזיק.
 *
 * הסיבה שמגיעה ל-``catch`` היא של הסיגנל שבוטל ראשון (מקור: MDN,
 * ``AbortSignal.any()`` — *"The reason will be set to the reason of the
 * first abort signal that is aborted"*), ולכן ביטול מכוון נשאר
 * ``AbortError`` ונבלע כמו קודם, ורק פקיעת התקרה מגיעה כ-``TimeoutError``.
 *
 * דפדפן שאינו מכיר את שני ה-APIים מקבל את מה שיש — נפילה-לאחור על היעדר
 * יכולת סטטי, לא על כשל בזמן ריצה. שניהם Baseline 2024, כלומר בפועל או
 * ששניהם קיימים או ששניהם אינם.
 */
function withRequestDeadline(signal) {
    let deadline = null;
    if (typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function') {
        deadline = AbortSignal.timeout(REQUEST_DEADLINE_MS);
    } else if (typeof AbortController === 'function') {
        const controller = new AbortController();
        setTimeout(() => controller.abort(), REQUEST_DEADLINE_MS);
        deadline = controller.signal;
    }
    if (!signal) return deadline || undefined;
    if (!deadline) return signal;
    if (typeof AbortSignal !== 'undefined' && typeof AbortSignal.any === 'function') {
        return AbortSignal.any([signal, deadline]);
    }
    return signal;
}

// ========================================
// State
// ========================================

let state = {
    currentFile: null,
    treeData: null,
    editor: null, // CodeMirror 5 instance
    editorView6: null, // CodeMirror 6 EditorView instance (fallback)
    expandedFolders: new Set(),
    selectedElement: null,
    searchTimeout: null,
    searchAbortController: null,
    searchLastQuery: '',
    // File type filter
    fileTypes: [],           // All available file types with counts
    selectedTypes: new Set(), // Currently selected types for filtering
    // AbortController למניעת race conditions
    treeAbortController: null,
    fileTypesAbortController: null,
    fileTypesLoading: false,   // flag למניעת קריאות מקבילות
    // הוספה חדשה:
    markdownPreviewEnabled: false,
    currentFileContent: null,  // שמירת התוכן לשימוש חוזר
    currentFileLanguage: null,
    editorFilePath: null,
    // לקובץ rst יש עמוד מרונדר מאתר התיעוד (``has_docs_page`` ב-``/api/file``).
    currentFileHasDocsPage: false,
    // הגרסה שמוצגת כשהיא אינה הנוכחית (גרסה מההיסטוריה), כדי שהעמוד יושווה אליה.
    currentFileRef: null
};

// ========================================
// Markdown Preview
// ========================================

/**
 * ההודעה מעל עמוד מאתר התיעוד, לפי ``freshness`` שהשרת מחזיר
 * (``services/docs_page_view.py``). עמוד שנבנה מהתוכן שמוצג (``current``)
 * מוצג בלי הודעה.
 */
const DOCS_PAGE_NOTES = {
    changed: 'התצוגה מהבנייה האחרונה של אתר התיעוד; הקובץ השתנה מאז',
    // ואחריו הקבצים עצמם (``changed_dependencies``) — ``setPreviewNote``.
    dependency_changed: 'התצוגה מהבנייה האחרונה של אתר התיעוד; קובץ שהעמוד נבנה ממנו השתנה מאז:',
    unknown: 'התצוגה מהבנייה האחרונה של אתר התיעוד; כרגע אי אפשר לבדוק אם הקובץ השתנה מאז'
};

/**
 * הודעת שגיאה בתוך אזור התצוגה (העורך או התצוגה המרונדרת): אייקון וטקסט
 * באדום. מחרוזת HTML ל-``innerHTML``; הטקסט עובר ``escapeHtml``.
 */
function errorMessageHtml(text) {
    return `
        <div class="error-message" style="padding: 20px; color: var(--accent-red);">
            <i class="bi bi-exclamation-triangle"></i>
            <span>${escapeHtml(text)}</span>
        </div>
    `;
}

/**
 * מונה של רינדורי התצוגה המרונדרת: כל ``renderPreview`` מקדם אותו, וכל כתיבה
 * לתצוגה בודקת שהיא עדיין של הרינדור האחרון (``previewIsCurrent``).
 *
 * הבחירה (``fileSelectionSeq``) לא משתנה כשעוברים בין גרסאות של אותו קובץ
 * בהיסטוריה, או כשמחליפים תצוגה הלוך ושוב. בלי המונה, רינדור איטי של גרסה
 * קודמת — עמוד מאתר התיעוד, וגם קובץ Markdown — היה נכתב מעל הגרסה שנבחרה
 * אחריו, יחד עם ההודעה שלו; והחיפוש הפתוח היה רץ שוב על התוכן הישן.
 */
let previewRenderSeq = 0;

/** האם רינדור של התצוגה עדיין רשאי לכתוב אליה: אותה בחירה, והרינדור האחרון. */
function previewIsCurrent(seq, renderSeq) {
    return selectionIsCurrent(seq) && renderSeq === previewRenderSeq;
}

/**
 * האם לקובץ יש תצוגה מרונדרת: קובץ Markdown, או קובץ rst שיש לו עמוד
 * מאתר התיעוד. שתיהן אותה תצוגה, ונבדלות רק במקור של המארקדאון
 * (``renderPreview``).
 */
function hasRenderedView(path, language) {
    return isMarkdownFile(path) || isMarkdownLanguage(language) || state.currentFileHasDocsPage;
}

/**
 * מציג/מסתיר את כפתור תצוגת Markdown
 */
function updateMarkdownToggleVisibility(path, language) {
    const toggleBtn = document.getElementById('markdown-preview-toggle');
    if (!toggleBtn) return;

    const rendered = hasRenderedView(path, language);
    toggleBtn.style.display = rendered ? 'flex' : 'none';
    toggleBtn.title = state.currentFileHasDocsPage
        ? 'תצוגה מרונדרת מאתר התיעוד (Ctrl+Shift+M)'
        : 'תצוגת Markdown (Ctrl+Shift+M)';

    // אם עברנו לקובץ שאין לו תצוגה מרונדרת, כבה את התצוגה
    if (!rendered && state.markdownPreviewEnabled) {
        disableMarkdownPreview();
    }
}

/**
 * ההודעה מעל התצוגה, לפי העמוד שהשרת החזיר: ``null`` מסתיר אותה (קובץ
 * Markdown), וכך גם עמוד שנבנה מהתוכן שמוצג. ``freshness`` שאינו מוכר מוצג
 * כ"אי אפשר לבדוק", ולא כעמוד עדכני. כשקובץ אחר שהעמוד נבנה ממנו השתנה,
 * הקבצים מוצגים אחרי ההודעה, כל אחד משמאל לימין בתוך השורה העברית.
 */
function setPreviewNote(page) {
    const note = document.getElementById('markdown-preview-note');
    if (!note) return;
    note.textContent = '';
    const freshness = page ? page.freshness : null;
    if (freshness === null || freshness === 'current') {
        note.hidden = true;
        return;
    }
    const changed = freshness === 'dependency_changed' && Array.isArray(page.changed_dependencies)
        ? page.changed_dependencies.filter((path) => typeof path === 'string' && path)
        : [];
    // בלי רשימת קבצים אין מה להראות אחרי הנקודתיים, ולכן גם זה "אי אפשר לבדוק".
    const key = freshness === 'dependency_changed' && !changed.length ? 'unknown' : freshness;
    note.append(DOCS_PAGE_NOTES[key] || DOCS_PAGE_NOTES.unknown);
    changed.forEach((path, index) => {
        note.append(index ? ', ' : ' ');
        const code = document.createElement('code');
        code.dir = 'ltr';
        code.textContent = path;
        note.append(code);
    });
    note.hidden = false;
}

/**
 * העמוד של קובץ rst מאתר התיעוד: המארקדאון ו-``freshness``.
 * זורק כשהבקשה נכשלה או שהתשובה אינה עמוד.
 */
async function fetchDocsPage(path, ref) {
    const params = new URLSearchParams({ repo: currentRepo });
    if (ref) params.set('ref', ref);
    const response = await fetch(
        `${CONFIG.apiBase}/docs-page/${encodeURIComponent(path)}?${params}`,
        { signal: withRequestDeadline() }
    );
    let data = null;
    try {
        data = await response.json();
    } catch (_) {
        // תשובה שאינה JSON (למשל דף שגיאה של שרת) נופלת בבדיקה שמתחת, עם הסטטוס שלה.
        data = null;
    }
    if (!response.ok || !data || typeof data.markdown !== 'string') {
        throw new Error((data && data.error) || `HTTP ${response.status}`);
    }
    return data;
}

/**
 * מרנדר את התצוגה של הקובץ הנוכחי. קובץ Markdown — מהתוכן שלו; קובץ rst —
 * מהעמוד שלו באתר התיעוד, עם ההודעה שאומרת אם הוא נבנה מהתוכן שמוצג.
 * הרינדור עצמו הוא אותו ``renderMarkdownPreview`` בשני המקרים.
 */
async function renderPreview(seq) {
    // **קריאה בלי ``seq`` שייכת לבחירה שמוצגת עכשיו** — מתג התצוגה, וגרסה
    // מההיסטוריה (``RepoState.setFileContent``). ``selectionIsCurrent`` מאשר
    // ``undefined`` תמיד, ולכן בלי הקיבוע הזה עמוד שנטען לקובץ הקודם, ונחת
    // אחרי שנבחר קובץ אחר, היה נכתב מעליו. ``previewRenderSeq`` לא שומר מזה
    // לבדו: בחירה חדשה שעוד לא הגיעה לרינדור (הקובץ שלה בטעינה) לא קידמה אותו.
    if (seq === undefined || seq === null) seq = fileSelectionSeq;
    const renderSeq = ++previewRenderSeq;
    if (!state.currentFileHasDocsPage) {
        setPreviewNote(null);
        await renderMarkdownPreview(state.currentFileContent, seq, renderSeq);
        return;
    }
    let page;
    try {
        page = await fetchDocsPage(state.currentFile, state.currentFileRef);
    } catch (error) {
        if (!previewIsCurrent(seq, renderSeq)) return;
        console.warn('Docs page failed to load', error);
        setPreviewNote(null);
        const previewContent = document.getElementById('markdown-preview-content');
        if (previewContent) {
            previewContent.innerHTML = errorMessageHtml(
                `העמוד מאתר התיעוד לא נטען: ${error && error.message ? error.message : String(error)}`
            );
        }
        return;
    }
    if (!previewIsCurrent(seq, renderSeq)) return;
    setPreviewNote(page);
    await renderMarkdownPreview(page.markdown, seq, renderSeq);
}

/**
 * מפעיל תצוגת Markdown
 */
async function enableMarkdownPreview(seq) {
    const editorWrapper = document.getElementById('code-editor-wrapper');
    const previewContainer = document.getElementById('markdown-preview-container');
    const toggleBtn = document.getElementById('markdown-preview-toggle');
    const previewContent = document.getElementById('markdown-preview-content');

    if (!editorWrapper || !previewContainer || !previewContent) return;

    state.markdownPreviewEnabled = true;

    // עדכון UI
    editorWrapper.style.display = 'none';
    previewContainer.style.display = 'block';
    toggleBtn?.classList.add('active');

    // רינדור התוכן
    await renderPreview(seq);

    emitRepoViewChanged();
}

/**
 * מכבה תצוגת Markdown
 */
function disableMarkdownPreview() {
    const editorWrapper = document.getElementById('code-editor-wrapper');
    const previewContainer = document.getElementById('markdown-preview-container');
    const toggleBtn = document.getElementById('markdown-preview-toggle');

    if (!editorWrapper || !previewContainer) return;

    state.markdownPreviewEnabled = false;

    // עדכון UI
    editorWrapper.style.display = 'block';
    previewContainer.style.display = 'none';
    toggleBtn?.classList.remove('active');

    // רענון CodeMirror
    setTimeout(() => {
        if (state.editor) {
            state.editor.refresh();
        }
    }, 100);

    emitRepoViewChanged();
}

/**
 * Toggle בין תצוגת קוד לתצוגת Markdown
 */
async function toggleMarkdownPreview() {
    if (state.markdownPreviewEnabled) {
        disableMarkdownPreview();
        await ensureCodeViewerInitialized();
    } else {
        await enableMarkdownPreview();
    }
    // חיפוש שפתוח בזמן המעבר עובר לתצוגה החדשה, עם המונה שלה.
    refreshInFileSearch();

    // שמירת העדפה ב-localStorage
    localStorage.setItem('repo-browser-markdown-preview', state.markdownPreviewEnabled);
}

/**
 * מבטיח שה-editor מאותחל לפני מעבר לקוד
 */
async function ensureCodeViewerInitialized() {
    if (state.editor || state.editorView6) {
        if (state.editorFilePath !== state.currentFile) {
            const language = state.currentFileLanguage || detectLanguage(state.currentFile);
            await initCodeViewer(state.currentFileContent, language);
            return;
        }
        if (state.editor) {
            state.editor.setValue(state.currentFileContent);
            state.editorFilePath = state.currentFile;
            return;
        }
        if (state.editorView6) {
            const view = state.editorView6;
            const docLength = view.state.doc.length;
            view.dispatch({
                changes: { from: 0, to: docLength, insert: String(state.currentFileContent || '') }
            });
            state.editorFilePath = state.currentFile;
            return;
        }
    }
    if (state.currentFileContent === null || state.currentFileContent === undefined) {
        return;
    }
    const language = state.currentFileLanguage || detectLanguage(state.currentFile);
    await initCodeViewer(state.currentFileContent, language);
}

/**
 * רינדור תוכן Markdown. ``seq`` ו-``renderSeq`` הם הבחירה והרינדור שהוא שייך
 * אליהם (``renderPreview``), וכל כתיבה לתצוגה בודקת את שניהם.
 */
async function renderMarkdownPreview(content, seq, renderSeq) {
    const previewContent = document.getElementById('markdown-preview-content');
    if (!previewContent || content === null || content === undefined) return;

    try {
        // בדיקה שה-MarkdownLiveRenderer זמין
        if (typeof MarkdownLiveRenderer === 'undefined' || !MarkdownLiveRenderer.isSupported()) {
            // Fallback: טעינת markdown-it אם לא נטען
            try {
                await loadMarkdownDependencies();
            } catch (err) {
                console.warn('Markdown dependencies failed to load', err);
            }
        }

        try {
            await ensureHighlightJsLoaded();
        } catch (err) {
            console.warn('Highlight.js failed to load', err);
        }

        if (typeof MarkdownLiveRenderer !== 'undefined' && MarkdownLiveRenderer.isSupported()) {
            // רינדור ה-Markdown ל-HTML (כולל שליפת עוגני HTML מפורשים מהכותרות —
            // ה-renderer רץ עם html:false, ראו webapp/static/js/md-anchors.js)
            const rendered = await MarkdownLiveRenderer.renderWithAnchors(content);
            // אותו נימוק כמו ב-``initCodeViewer``: הרינדור ארוך, ובזמנו
            // בחירה חדשה — או רינדור חדש של אותה בחירה, כמו גרסה אחרת
            // מההיסטוריה — יכולים להסתיים. כתיבה כאן הייתה דורסת אותם.
            if (!previewIsCurrent(seq, renderSeq)) return;
            previewContent.innerHTML = rendered.html;

            // שיפורים: syntax highlighting, math, mermaid + החלת העוגנים המפורשים
            try {
                await MarkdownLiveRenderer.enhance(previewContent, rendered.anchors);
            } catch (err) {
                console.warn('Markdown enhancements failed', err);
            }
            // ``enhance`` הוא ההמתנה האחרונה כאן, ואחריה עוד שתי פעולות
            // שמעטרות את **אותו** אלמנט תצוגה. בחירה חדשה שהסתיימה בזמנה
            // כבר החליפה את התוכן, והעיטור היה חל על ה-DOM שלה עם הנתונים
            // של הקובץ הישן. (נמצא בביקורת שיטתית של כל ההמתנות במסלול,
            // לא בדיווח — אותה מחלקה בדיוק.)
            if (!previewIsCurrent(seq, renderSeq)) return;
            applySyntaxHighlighting(previewContent);
            // הוספת גלילה חלקה לאנקורים בתפריט התוכן
            setupMarkdownAnchorScrolling(previewContent);
            return;
        }
    } catch (error) {
        console.warn('MarkdownLiveRenderer failed, falling back', error);
    }

    // **גם ה-fallback הוא כתיבה לתצוגה המשותפת.** הוא נקרא אחרי שלוש
    // המתנות (טעינת תלויות, highlight.js, הרינדור עצמו), ולכן בחירה חדשה
    // כבר יכולה להיות מוצגת. כתיבה כאן — בין אם ה-HTML הישן ובין אם הודעת
    // שגיאה — הייתה דורסת אותה. אין ``await`` בין הבדיקה לשתי הכתיבות,
    // ולכן בדיקה אחת כאן מכסה את שתיהן.
    if (!previewIsCurrent(seq, renderSeq)) return;

    try {
        // Fallback: רינדור בסיסי עם markdown-it
        const html = renderMarkdownFallback(content);
        previewContent.innerHTML = html;
        enhanceMarkdownFallback(previewContent);
        applySyntaxHighlighting(previewContent);
        // הוספת גלילה חלקה לאנקורים בתפריט התוכן
        setupMarkdownAnchorScrolling(previewContent);
    } catch (error) {
        console.error('Failed to render markdown:', error);
        previewContent.innerHTML = errorMessageHtml(`שגיאה ברינדור Markdown: ${error.message || ''}`);
    }
}

function renderMarkdownFallback(content) {
    if (typeof window.markdownit !== 'function') {
        return `<pre>${escapeHtml(content)}</pre>`;
    }
    const md = window.markdownit({
        breaks: true,
        linkify: true,
        typographer: true,
        html: false,
        highlight: function (str, lang) {
            return window.SafeHighlight ? window.SafeHighlight.markdownItHighlight(str, lang) : '';
        }
    });
    // קישור אוטומטי רק לכתובת עם פרוטוקול, ולא לשם קובץ כמו ``readme.md``. ההסבר בראש
    // webapp/static/js/md-linkify-plugin.js, שמשותף עם live-preview.js ועם md_preview.html.
    if (window.MdLinkifyPlugin) {
        md.use(window.MdLinkifyPlugin);
    } else {
        console.warn('md-linkify-plugin.js לא נטען: שם קובץ כמו readme.md יוצג כקישור לאתר');
    }
    // קישור שמוביל לעמוד נפתח בלשונית חדשה, ועוגן בתוך המסמך נשאר באותה לשונית. ההסבר בראש
    // webapp/static/js/md-link-target-plugin.js, שמשותף עם live-preview.js ועם md_preview.html.
    if (window.MdLinkTargetPlugin) {
        md.use(window.MdLinkTargetPlugin);
    } else {
        console.warn('md-link-target-plugin.js לא נטען: קישור בתצוגה יחליף את העמוד במקום להיפתח בלשונית חדשה');
    }
    // קוד בשורה ותאי טבלה מקבלים ``dir="auto"``, כדי ש-``--flag`` או ``C++`` לא יתהפכו בעמוד עברי. ההסבר בראש
    // webapp/static/js/md-auto-dir-plugin.js, שמשותף עם live-preview.js ועם md_preview.html.
    if (window.MdAutoDirPlugin) {
        md.use(window.MdAutoDirPlugin);
    } else {
        console.warn('md-auto-dir-plugin.js לא נטען: קוד בשורה ותאי טבלה יוצגו לפי כיוון העמוד');
    }
    return md.render(content || '');
}

function enhanceMarkdownFallback(root) {
    if (!root) return;
    const blocks = root.querySelectorAll('pre code');
    blocks.forEach(block => {
        try {
            // בדיקת עברית *לפני* hljs כדי שלא ישתנה ה-class
            if (window.RtlCode) {
                window.RtlCode.applyRtlIfHebrew(block);
            }
            // הדגשת תחביר בטוחה (מונע זיהוי שגוי כ-diff)
            if (window.SafeHighlight) {
                window.SafeHighlight.highlightBlock(block);
            }
            // קוד בתוך בלוק עברי משמאל לימין — *אחרי* ההדגשה, כמו ב-
            // highlightBlocks של live-preview.js, שהוא המסלול הרגיל כאן.
            // try משלו, ורחב בכוונה, מאותה סיבה כמו שם: חריגה היא באג, והיא
            // נרשמת במלואה. בלעדיו היא הייתה נתפסת למטה בתווית "enhance
            // failed", ומבטלת את כפתור ההעתקה של הבלוק.
            if (window.RtlCode) {
                try {
                    window.RtlCode.wrapInnerFences(block);
                } catch (err) {
                    console.warn('wrapInnerFences failed', err);
                }
            }
            const parent = block.closest('pre');
            if (parent) {
                parent.style.position = 'relative';
                // הוספת כפתור העתקה
                if (!parent.querySelector('.code-copy-btn')) {
                    const copyBtn = document.createElement('button');
                    copyBtn.className = 'code-copy-btn';
                    copyBtn.innerHTML = '<i class="bi bi-clipboard"></i>';
                    copyBtn.title = 'העתק קוד';
                    copyBtn.addEventListener('click', async (e) => {
                        e.preventDefault();
                        e.stopPropagation();
                        const code = block.textContent || '';
                        try {
                            await navigator.clipboard.writeText(code);
                            copyBtn.innerHTML = '<i class="bi bi-check2"></i>';
                            copyBtn.classList.add('copied');
                            setTimeout(() => {
                                copyBtn.innerHTML = '<i class="bi bi-clipboard"></i>';
                                copyBtn.classList.remove('copied');
                            }, 2000);
                        } catch (err) {
                            console.warn('Copy failed', err);
                        }
                    });
                    parent.appendChild(copyBtn);
                }
            }
        } catch (err) {
            console.warn('enhance failed', err);
        }
    });
}

function applySyntaxHighlighting(root) {
    if (window.SafeHighlight) {
        window.SafeHighlight.highlightAllBlocks(root);
    }
}

/**
 * הגדרת גלילה חלקה לקישורי עוגן בתוך תצוגת ה-Markdown
 * מאפשר לחיצה על פריטים בתפריט תוכן לגלול למקום הנכון
 */
function setupMarkdownAnchorScrolling(root) {
    if (!root) return;

    const container = document.getElementById('markdown-preview-container');
    if (!container) return;

    // מציאת כל קישורי העוגן הפנימיים
    root.querySelectorAll('a[href^="#"]').forEach(anchor => {
        anchor.addEventListener('click', (e) => {
            const href = anchor.getAttribute('href');
            if (!href || href === '#') return;

            // מניעת התנהגות ברירת מחדל תמיד כדי לא לדרוס את ה-URL hash
            e.preventDefault();

            let targetId;
            try {
                targetId = decodeURIComponent(href.slice(1));
            } catch (err) {
                // במקרה של קידוד URL לא תקין, נשתמש ב-href כמו שהוא
                targetId = href.slice(1);
            }

            const targetElement = document.getElementById(targetId);
            if (targetElement) {
                // חישוב המיקום היחסי בתוך ה-container
                const containerRect = container.getBoundingClientRect();
                const targetRect = targetElement.getBoundingClientRect();
                const relativeTop = targetRect.top - containerRect.top + container.scrollTop;

                // גלילה חלקה למיקום (עם מרווח קטן מלמעלה)
                container.scrollTo({
                    top: relativeTop - 20,
                    behavior: 'smooth'
                });
            }
        });
    });
}

// ``loadMarkdownDependencies`` ו-``ensureHighlightJsLoaded`` מגיעים מ-``markdown-deps.js``,
// שמשותף לדפדפן הקוד ולכרטיסים המרונדרים בחיפוש הגלובלי בעמוד הקבצים.

// ========================================
// Repo Management
// ========================================

/**
 * טוען את רשימת הריפויים הזמינים
 */
async function loadAvailableRepos() {
    try {
        const response = await fetch(`${CONFIG.apiBase}/repos`);
        const data = await response.json();

        if (data.success && data.repos) {
            if (data.current && data.current_source === 'user') {
                currentRepo = data.current;
                localStorage.setItem('selectedRepo', data.current);
            }
            repoMetadataByName = {};
            data.repos.forEach(repo => {
                if (repo && repo.repo_name) {
                    repoMetadataByName[repo.repo_name] = repo;
                }
            });
            const repoNames = new Set(data.repos.map(repo => repo.repo_name).filter(Boolean));
            if (repoNames.size > 0 && !repoNames.has(currentRepo)) {
                const fallback = repoNames.has(data.current)
                    ? data.current
                    : Array.from(repoNames)[0];
                currentRepo = fallback;
                localStorage.setItem('selectedRepo', currentRepo);
            }
            renderRepoSelector(data.repos, currentRepo);
            updateRepoDisplay(currentRepo);
        }
    } catch (error) {
        console.error('Failed to load repos:', error);
    }
}

/**
 * מרנדר את בורר הריפויים (בדסקטופ ובמובייל)
 */
function renderRepoSelector(repos, currentRepoName) {
    const desktopContainer = document.getElementById('repo-selector');
    const mobileContainer = document.getElementById('repo-selector-mobile');

    if (!desktopContainer && !mobileContainer) return;

    if (repos.length <= 1) {
        // אם יש רק ריפו אחד, אין צורך בבורר
        if (desktopContainer) desktopContainer.style.display = 'none';
        if (mobileContainer) mobileContainer.style.display = 'none';
        return;
    }

    const dropdownHtml = (idSuffix) => `
        <div class="repo-dropdown">
            <button class="repo-dropdown-toggle" id="repo-dropdown-toggle${idSuffix}">
                <i class="bi bi-github"></i>
                <span class="current-repo-name">${escapeHtml(currentRepoName)}</span>
                <i class="bi bi-chevron-down"></i>
            </button>
            <div class="repo-dropdown-menu" id="repo-dropdown-menu${idSuffix}">
                ${repos.map(repo => `
                    <div class="repo-dropdown-item ${repo.repo_name === currentRepoName ? 'active' : ''}"
                         data-repo="${escapeHtml(repo.repo_name)}">
                        <div class="repo-item-name">
                            <i class="bi bi-folder2"></i>
                            ${escapeHtml(repo.repo_name)}
                        </div>
                        <div class="repo-item-stats">
                            <span>${repo.total_files || 0} files</span>
                        </div>
                    </div>
                `).join('')}
            </div>
        </div>
    `;

    // רנדור לשני המיקומים
    if (desktopContainer) {
        desktopContainer.innerHTML = dropdownHtml('');
    }
    if (mobileContainer) {
        mobileContainer.innerHTML = dropdownHtml('-mobile');
    }

    // הוספת event listeners לכל container
    [desktopContainer, mobileContainer].filter(Boolean).forEach(container => {
        const toggle = container.querySelector('.repo-dropdown-toggle');
        const menu = container.querySelector('.repo-dropdown-menu');

        toggle?.addEventListener('click', (e) => {
            e.stopPropagation();
            menu.classList.toggle('open');
            toggle.classList.toggle('open');
        });

        // בחירת ריפו
        container.querySelectorAll('.repo-dropdown-item').forEach(item => {
            item.addEventListener('click', async () => {
                const repoName = item.dataset.repo;
                if (repoName && repoName !== currentRepo) {
                    await switchRepo(repoName);
                }
                menu?.classList.remove('open');
                toggle?.classList.remove('open');
            });
        });
    });

    // סגירה בלחיצה מחוץ ל-dropdown (פעם אחת בלבד)
    if (!repoDropdownDocListenerAttached) {
        document.addEventListener('click', () => {
            document.querySelectorAll('.repo-dropdown-menu').forEach(m => m.classList.remove('open'));
            document.querySelectorAll('.repo-dropdown-toggle').forEach(t => t.classList.remove('open'));
        });
        repoDropdownDocListenerAttached = true;
    }
}

/**
 * שומר את בחירת הריפו בשני המקומות הסמכותיים: ``localStorage`` (שמשרת גם
 * משתמש לא מחובר) וה-session בשרת.
 *
 * **חולץ מ-``switchRepo`` כדי שיהיה כותב אחד ולא שניים.** יש מסלול שני
 * שצריך לשמור בלי להחליף ריפו: כשקישור תזכורת מגיע עם ``?repo=``, השרת
 * כבר רינדר את הריפו הזה, ולכן ``switchRepo`` יוצא מיד בשורה הראשונה
 * ולא שומר דבר. עד שה-``?repo=`` נשאר ב-URL זה לא הורגש — הפרמטר החזיק
 * את הבחירה בעצמו. מרגע שהוא מנוקה, השמירה חייבת לקרות במפורש.
 */
async function persistSelectedRepo(repoName) {
    localStorage.setItem('selectedRepo', repoName);

    // שמירה בשרת (למשתמש מחובר)
    try {
        await fetch(`${CONFIG.apiBase}/select-repo`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ repo_name: repoName }),
            // **התקרה חשובה כאן במיוחד:** זו הקריאה היחידה במסלול המעבר
            // שאין לה שום מנגנון ביטול משלה, והיא הראשונה שהדגל מחכה לה.
            signal: withRequestDeadline()
        });
    } catch (e) {
        // לא קריטי - localStorage מספיק
        console.warn('Could not save repo selection to server:', e);
    }
}

/**
 * מחליף לריפו אחר
 */
async function switchRepo(repoName) {
    if (!repoName || repoName === currentRepo) return;

    // **הקידום מיידי, ולא רק ב-``showWelcomeScreen`` שבסוף.** בין כאן
    // לשם יש שני ``await`` (טעינת העץ וסוגי הקבצים), ובחלון הזה טעינת
    // קובץ מהריפו הקודם עדיין באוויר — היא הייתה מתחייבת על תוכן של ריפו
    // שכבר אינו מוצג.
    fileSelectionSeq += 1;

    // **הקידום סינכרוני, לפני ההמתנה לשמירה.** ``persistSelectedRepo``
    // כוללת POST, ואם ``currentRepo`` היה מתעדכן רק אחריו — כל מי שקורא
    // אותו בחלון הזה מקבל את הריפו הישן: ``getRepoParam`` בונה ממנו כל
    // קריאת API, והשער בראש הפונקציה הזו משווה מולו, כלומר קריאה שנייה
    // לא הייתה נחסמת ונוצרת החלפה כפולה.
    currentRepo = repoName;
    // **הדגל צמוד לקידום, ומאותה סיבה.** כל מה שבא אחריו מחכה לרשת, ובזמן
    // הזה התצוגה עדיין מתארת את הריפו הקודם.
    repoSwitchInFlight = true;

    try {
        // **הפאנל צמוד לקידום גם הוא.** ``showWelcomeScreen`` שבסוף רק
        // מחליפה ``display`` — היא מציגה מחדש את התוכן שכבר יושב בפאנל,
        // כלומר את הרשימה של הריפו הקודם. רינדור כאן, סינכרונית ולפני
        // ההמתנה הראשונה, הוא מה שמונע את זה; ``getRecentFiles`` כבר
        // נגזרת מ-``currentRepo`` החדש. **בתוך ה-``try``** כדי שגם חריגה
        // ממנו תעבור דרך ה-``finally`` ולא תשאיר את הדגל דלוק.
        loadRecentFiles();

        await persistSelectedRepo(repoName);

        // עדכון UI
        updateRepoDisplay(repoName);

        // איפוס state
        state.currentFile = null;
        state.expandedFolders.clear();
        state.selectedTypes.clear();
        saveFilterPreferences();
        clearSearchState();
        updateUrlHash(null);

        // טעינה מחדש של העץ
        await initTree();
        await loadFileTypes();

        // הצגת מסך פתיחה
        showWelcomeScreen();

        showToast(`Switched to ${repoName}`);
    } finally {
        // **ב-``finally`` ולא בנתיב ההצלחה.** כשל באמצע המעבר שמשאיר את
        // הדגל דלוק נועל את הדפדפן על פתיחת קבצים עד ריענון — כלומר הופך
        // תקלה חולפת אחת לשיתוק מתמשך.
        repoSwitchInFlight = false;
    }
}

/**
 * עדכון תצוגת שם הריפו ב-UI
 */
function updateRepoDisplay(repoName) {
    // עדכון בכותרת
    const repoNameEl = document.querySelector('.repo-name');
    if (repoNameEl) {
        repoNameEl.innerHTML = `<i class="bi bi-github"></i> ${escapeHtml(repoName)}`;
    }

    // עדכון ב-dropdown (בדסקטופ ובמובייל)
    document.querySelectorAll('.current-repo-name').forEach(el => {
        el.textContent = repoName;
    });

    // עדכון ה-active item
    document.querySelectorAll('.repo-dropdown-item').forEach(item => {
        item.classList.toggle('active', item.dataset.repo === repoName);
    });

    // עדכון המונים — חלק מאותה פעולה לוגית, ולכן באותו מקום
    renderRepoStats(repoName);

    // עדכון אלמנט נסתר עבור repo-history
    const currentRepoEl = document.getElementById('current-repo-name');
    if (currentRepoEl) {
        currentRepoEl.dataset.repo = repoName;
    }
}

/** שם הריפו כפי שהתבנית הדפיסה אותו ל-``#current-repo-name[data-repo]``. */
function repoNameFromDom() {
    const holder = document.getElementById('current-repo-name');
    return holder ? (holder.dataset.repo || '') : '';
}

/**
 * מודיע שהקובץ המוצג התחלף (או שאין קובץ).
 *
 * ``path === null`` פירושו "אין קובץ" — מסך הפתיחה. המאזין משתמש בזה כדי
 * לפרק את הפתקים, ולא נשאר עם פתקים של קובץ שכבר לא על המסך.
 *
 * ``repo`` נקרא מ-``#current-repo-name[data-repo]``, שהתבנית כבר מדפיסה —
 * ולא מ-``state``, שהוא פנימי לקובץ הזה.
 *
 * **הקורא רשאי להעביר ``repo`` מפורש, ואז הוא גובר.** טעינת קובץ היא
 * אסינכרונית, ו-``updateRepoDisplay`` יכול להחליף את ``data-repo`` בזמן
 * שהיא באוויר — ואז קריאה מה-DOM בסוף הטעינה הייתה מצמידה את הקובץ הישן
 * לריפו החדש. מי שמתחיל טעינה מצלם את הריפו בהתחלה ומעביר את הצילום.
 */
/**
 * מודיע שתצוגת הקובץ התחלפה בין קוד ל-Markdown.
 *
 * **נפלט מנקודת שינוי המצב עצמה** — ``enableMarkdownPreview`` /
 * ``disableMarkdownPreview`` — ולא מאתרי ההפעלה. גם הכפתור וגם
 * ``Ctrl+Shift+M`` עוברים דרכן, וכך גם כל קורא עתידי; פליטה מהמתג היתה
 * מנייה של אתרים שמישהו ישכח לעדכן.
 *
 * מי שמאזין (``repo-notes``) צריך את זה כי **הגולל מתחלף**: הפתקים
 * הנעוצים ממוקמים לפי גלילת הפאנל הפעיל, והחלפה בלי הודעה משאירה אותם
 * על ההיסט של הפאנל הקודם עד הגלילה הבאה.
 */
function emitRepoViewChanged() {
    try {
        document.dispatchEvent(new CustomEvent('repo:view-changed', {
            detail: { markdown: !!state.markdownPreviewEnabled }
        }));
    } catch (_) { /* אירוע שלא נשלח לא אמור להפיל את התצוגה */ }
}

function emitRepoFileEvent(path, repo) {
    try {
        const name = (repo === undefined || repo === null) ? repoNameFromDom() : repo;
        document.dispatchEvent(new CustomEvent('repo:file-loaded', {
            detail: { repo: name, path: path || null }
        }));
    } catch (_) { /* אירוע שלא נשלח לא אמור להפיל טעינת קובץ */ }
}

/**
 * מציג מסך פתיחה
 */
function showWelcomeScreen() {
    const welcome = document.getElementById('welcome-screen');
    const wrapper = document.getElementById('code-editor-wrapper');
    const header = document.getElementById('code-header');
    const footer = document.getElementById('code-footer');
    const previewContainer = document.getElementById('markdown-preview-container');
    const toggleBtn = document.getElementById('markdown-preview-toggle');

    if (welcome) welcome.style.display = 'block';
    if (wrapper) wrapper.style.display = 'none';
    if (header) header.style.display = 'none';
    if (footer) footer.style.display = 'none';
    if (previewContainer) previewContainer.style.display = 'none';
    if (toggleBtn) {
        toggleBtn.classList.remove('active');
        toggleBtn.style.display = 'none';
    }
    state.markdownPreviewEnabled = false;
    state.currentFile = null;
    state.currentFileContent = null;
    state.currentFileLanguage = null;
    state.editorFilePath = null;
    state.currentFileHasDocsPage = false;
    state.currentFileRef = null;
    // מסך הפתיחה הוא בחירה בפני עצמה — "אין קובץ". בלי הקידום, טעינה
    // שעדיין באוויר הייתה מתייצבת אחריו ומרכיבה פתקים מעל מסך הפתיחה.
    fileSelectionSeq += 1;
    emitRepoFileEvent(null);
}

/**
 * מחזיר פרמטר repo לקריאות API
 */
function getRepoParam() {
    return `repo=${encodeURIComponent(currentRepo)}`;
}

function normalizeRepoBaseUrl(repoUrl) {
    const raw = String(repoUrl || '').trim();
    if (!raw) return '';
    if (raw.startsWith('git@')) {
        const match = raw.match(/^git@([^:]+):(.+)$/);
        if (match) {
            const host = match[1];
            const path = match[2].replace(/\.git$/, '');
            return `https://${host}/${path}`;
        }
    }
    if (raw.startsWith('http://') || raw.startsWith('https://')) {
        return raw.replace(/\.git$/, '').replace(/\/$/, '');
    }
    return raw.replace(/\.git$/, '').replace(/\/$/, '');
}

function getRepoBaseUrl(repoName) {
    const meta = repoMetadataByName[repoName];
    const repoUrl = meta && meta.repo_url ? meta.repo_url : '';
    return normalizeRepoBaseUrl(repoUrl);
}

function getRepoDefaultBranch(repoName) {
    const meta = repoMetadataByName[repoName];
    const branch = meta && meta.default_branch ? String(meta.default_branch).trim() : '';
    return branch || 'main';
}

function getRepoTotalFiles(repoName) {
    const meta = repoMetadataByName[repoName];
    const total = meta ? meta.total_files : undefined;
    // בלי בדיקת הטיפוס: Number(null) ו-Number(false) ו-Number('') כולם 0,
    // ו-Number.isFinite מאשר אותם — ריפו שסונכרן חלקית היה מציג "0 files".
    return typeof total === 'number' && Number.isFinite(total) ? total : null;
}

/**
 * ממלא את מוני הריפו לפי הסימון ``data-repo-stat`` שבתבנית.
 *
 * זו נקודת העדכון היחידה של המונים אחרי שהדף נטען. עד כה הם רונדרו
 * בשרת פעם אחת ואיש לא נגע בהם בהחלפת ריפו, ולכן הם נשארו תקועים על
 * הערכים של הריפו הראשון.
 *
 * מונה חדש דורש שתי פעולות: סימון ``data-repo-stat`` בתבנית, ומיפוי
 * מתאים ב-``values`` כאן. בלי המיפוי הוא יוצג כ-``—``, ובדיקת
 * ``test_every_marked_stat_is_filled_by_the_renderer`` תיכשל.
 *
 * הערכים נלקחים מ-``repoMetadataByName`` שכבר יושב בזיכרון, ולכן
 * העדכון סינכרוני — אין ``await`` ואין סיכון שתגובה ישנה תדרוס חדשה.
 *
 * כשאין בכלל מטא-דאטה לריפו — למשל אם ``/api/repos`` לא הספיק לחזור —
 * הפונקציה לא נוגעת בכלום, כדי לא למחוק ערך תקין שהשרת כבר רינדר.
 * לעומת זאת מטא-דאטה שקיים אבל חסר בו השדה מוצג כ-``—``, כי שם הערך
 * הישן באמת שייך לריפו אחר.
 */
function renderRepoStats(repoName) {
    if (!repoMetadataByName[repoName]) {
        return;
    }
    const values = { total_files: getRepoTotalFiles(repoName) };
    document.querySelectorAll('[data-repo-stat]').forEach(el => {
        const value = values[el.dataset.repoStat];
        el.textContent = (value === null || value === undefined) ? '—' : String(value);
    });
}

// ========================================
// Initialization
// ========================================

async function initRepoBrowser() {
    const repoElement = document.getElementById('current-repo-name');
    const serverRepo = repoElement?.dataset?.repo;
    const serverSource = repoElement?.dataset?.source || 'default';
    const savedRepo = localStorage.getItem('selectedRepo');
    if (savedRepo && (!serverRepo || serverSource === 'default')) {
        currentRepo = savedRepo;
    } else if (serverRepo) {
        currentRepo = serverRepo;
    }
    updateRepoDisplay(currentRepo);

    // טען ריפויים זמינים
    await loadAvailableRepos();

    // רישום כפתור Markdown Preview
    const markdownToggle = document.getElementById('markdown-preview-toggle');
    if (markdownToggle) {
        markdownToggle.addEventListener('click', toggleMarkdownPreview);
    }

    // קיצור מקלדת: Ctrl+Shift+M
    document.addEventListener('keydown', (e) => {
        if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === 'm') {
            const toggleBtn = document.getElementById('markdown-preview-toggle');
            if (toggleBtn && toggleBtn.style.display !== 'none') {
                e.preventDefault();
                toggleMarkdownPreview();
            }
        }
    });

    // המשך אתחול רגיל
    initFileTypeFilter();
    initTree();
    initSearch();
    initResizer();
    initKeyboardShortcuts();
    initMobileSidebar();
    dropLegacyRecentFiles();
    loadRecentFiles();
    await applyInitialNavigationFromUrl();
}

document.addEventListener('DOMContentLoaded', async () => {
    await initRepoBrowser();
});

async function applyInitialNavigationFromUrl() {
    try {
        const url = new URL(window.location.href);
        const fileFromQuery = url.searchParams.get('file');
        const repoFromQuery = url.searchParams.get('repo');
        const hashRaw = (window.location.hash || '').replace(/^#/, '');
        const hashParams = new URLSearchParams(hashRaw);
        const fileFromHash = hashParams.get('file');
        const searchFromHash = hashParams.get('search');
        const repoFromHash = hashParams.get('repo');

        // בדיקה אם יש פרמטר repo ב-URL
        const targetRepo = (repoFromQuery || repoFromHash || '').trim();
        if (targetRepo) {
            // וידוא שהריפו קיים ברשימת הריפויים הזמינים
            if (!(repoMetadataByName && repoMetadataByName[targetRepo])) {
                console.warn(`Repo "${targetRepo}" not found in available repos, staying with "${currentRepo}"`);
            } else if (targetRepo !== currentRepo) {
                // החלף ריפו לפני פתיחת הקובץ. ``switchRepo`` שומר בעצמו.
                await switchRepo(targetRepo);
            } else {
                // **השרת כבר רינדר את הריפו הזה**, ולכן ``switchRepo`` היה
                // יוצא מיד בלי לשמור. בלי השמירה כאן, ניקוי הפרמטר בהמשך
                // היה מוחק את הכוונה בלי שאיש קלט אותה — והריענון הבא היה
                // נוחת על ריפו ברירת המחדל.
                await persistSelectedRepo(targetRepo);
            }
        }

        const initialFile = (fileFromQuery || fileFromHash || '').trim();
        if (initialFile) {
            // Open file without relying on tree selection (works even if folder nodes are not loaded yet)
            const normalized = initialFile.replace(/^\/+/, '');
            selectFile(normalized);
        }

        // Support legacy redirect: /repo/search?q=... -> /repo/#search=...
        const searchValue = (searchFromHash || '').trim();
        if (searchValue) {
            const searchInput = document.getElementById('global-search');
            if (searchInput) {
                searchInput.value = searchValue;
                performRepoSearch(searchValue);
                searchInput.focus();
            }
        }
    } catch (e) {
        // Never break the page because of URL parsing
        console.warn('Initial navigation parsing failed:', e);
    } finally {
        // **הניקוי ב-``finally`` בכוונה.** גם אם הצריכה נכשלה באמצע, פרמטר
        // כוונה שנשאר ב-URL ימשיך לכפות את עצמו בכל ריענון — וזה בדיוק
        // הכשל שהפונקציה הזו נועדה לסגור.
        consumeOneShotUrlParams();
    }
}

/**
 * מסיר מה-URL את פרמטרי הכוונה החד-פעמיים, ומשאיר את ה-hash כמו שהוא.
 *
 * ``repo``, ``note``, ``thread`` ו-``no_cache`` אומרים "פתח את X" — הוראה לטעינה אחת
 * (``thread`` — שרשור לפתוח בפתק, מהתראת תגובה של סוכן; ``sticky-notes.js`` לוכד אותו
 * בטעינת הסקריפט, לפני הניקוי, בדיוק כמו את ``note``).
 * הם אינם מתארים את מצב העמוד, ולכן אסור להם לשרוד אותה. כל עוד הם
 * נשארים, ``get_current_repo_name`` בשרת נותנת ל-``repo`` עדיפות **מעל
 * ה-session**, וכל ריענון מחזיר את המשתמש לריפו של הקישור המקורי — גם
 * אחרי שהוא כבר עבר לריפו אחר, וגם על חשבון הבחירה השמורה שלו.
 *
 * ה-hash הוא ההפך: ``#file=`` הוא מצב מתמשך שמתאר מה פתוח עכשיו,
 * ``updateUrlHash`` מתחזק אותו בכל ניווט, והוא חייב לשרוד.
 */
function consumeOneShotUrlParams() {
    try {
        const url = new URL(window.location.href);
        const oneShot = ['repo', 'note', 'note_id', 'thread', 'no_cache', 'nc'];
        let touched = false;
        for (const key of oneShot) {
            if (url.searchParams.has(key)) {
                url.searchParams.delete(key);
                touched = true;
            }
        }
        // בלי השער הזה כל טעינת עמוד הייתה כותבת היסטוריה בלי סיבה.
        if (!touched) return;

        // ``url.search`` כבר נושא את ``?`` כשיש פרמטרים, ומחרוזת ריקה כשאין —
        // ולכן שרשור ישיר נותן גם ``/repo/`` נקי וגם ``/repo/?x=1``.
        history.replaceState(null, '', url.pathname + url.search + url.hash);
    } catch (e) {
        // ניקוי URL אינו שווה שבירת עמוד.
        console.warn('Failed to clean one-shot URL params:', e);
    }
}

// ========================================
// Security helpers (XSS / quotes)
// ========================================

function escapeHtml(text) {
    if (text === null || text === undefined) return '';
    return String(text)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#039;");
}

function escapeJsStr(text) {
    if (text === null || text === undefined) return '';
    // Escape backslashes + single quotes for onclick="... '...'"
    return String(text).replace(/\\/g, '\\\\').replace(/'/g, "\\'");
}

// ========================================
// Tree View
// ========================================

async function initTree() {
    const treeContainer = document.getElementById('file-tree');
    if (!treeContainer) return;

    // ביטול בקשה קודמת אם קיימת (מניעת race condition)
    if (state.treeAbortController) {
        state.treeAbortController.abort();
    }
    state.treeAbortController = new AbortController();
    const signal = withRequestDeadline(state.treeAbortController.signal);

    try {
        // Build URL with repo and filter parameters
        let url = `${CONFIG.apiBase}/tree?${getRepoParam()}`;
        const filterParam = getFilterQueryParam();
        if (filterParam) {
            url += `&types=${encodeURIComponent(filterParam)}`;
        }
        
        const response = await fetch(url, { signal });
        const data = await response.json();
        state.treeData = data;
        renderTree(treeContainer, data);
    } catch (error) {
        // התעלמות משגיאת abort (זה בכוונה)
        if (error.name === 'AbortError') {
            return;
        }
        console.error('Failed to load tree:', error);
        treeContainer.innerHTML = `
            <div class="error-message">
                <i class="bi bi-exclamation-triangle"></i>
                <span>Failed to load file tree</span>
            </div>
        `;
    }
}

function renderTree(container, data, level = 0) {
    container.innerHTML = '';
    
    // Sort: folders first, then files, alphabetically
    const items = [...data].sort((a, b) => {
        if (a.type === 'directory' && b.type !== 'directory') return -1;
        if (a.type !== 'directory' && b.type === 'directory') return 1;
        return a.name.localeCompare(b.name);
    });

    items.forEach(item => {
        const node = createTreeNode(item, level);
        container.appendChild(node);
    });
}

function createTreeNode(item, level) {
    const node = document.createElement('div');
    node.className = 'tree-node';
    node.dataset.path = item.path;
    node.dataset.type = item.type;

    const itemEl = document.createElement('div');
    itemEl.className = 'tree-item';
    itemEl.style.paddingLeft = `${8 + level * 16}px`;

    // Toggle arrow for folders
    const toggle = document.createElement('span');
    toggle.className = `tree-toggle ${item.type !== 'directory' ? 'hidden' : ''}`;
    toggle.innerHTML = '<i class="bi bi-chevron-right"></i>';

    // Icon
    const icon = document.createElement('span');
    icon.className = `tree-icon ${getIconClass(item)}`;
    icon.innerHTML = getIcon(item);

    // Name
    const name = document.createElement('span');
    name.className = 'tree-name';
    name.textContent = item.name;

    itemEl.appendChild(toggle);
    itemEl.appendChild(icon);
    itemEl.appendChild(name);
    node.appendChild(itemEl);

    // Children container for folders
    if (item.type === 'directory') {
        const children = document.createElement('div');
        children.className = 'tree-children';
        node.appendChild(children);

        itemEl.addEventListener('click', (e) => {
            e.stopPropagation();
            toggleFolder(node, item);
        });
    } else {
        itemEl.addEventListener('click', (e) => {
            e.stopPropagation();
            selectFile(item.path, itemEl);
        });
    }

    return node;
}

async function toggleFolder(node, item) {
    const children = node.querySelector('.tree-children');
    const toggle = node.querySelector('.tree-toggle');
    const icon = node.querySelector('.tree-icon');
    const isExpanded = children.classList.contains('expanded');

    if (isExpanded) {
        // Collapse
        children.classList.remove('expanded');
        toggle.classList.remove('expanded');
        // עדכון class + innerHTML לאייקון (חשוב ל-Collapse All)
        icon.classList.remove('folder-open');
        icon.classList.add('folder');
        icon.innerHTML = '<i class="bi bi-folder-fill"></i>';
        state.expandedFolders.delete(item.path);
    } else {
        // Expand (עדכון UI רק אחרי טעינה מוצלחת)
        try {
            if (children.children.length === 0) {
                // spinner זמני בזמן טעינת children
                icon.innerHTML = '<div class="spinner-border spinner-border-sm" role="status"></div>';
                
                // Build URL with path and filter parameters
                let url = `${CONFIG.apiBase}/tree?${getRepoParam()}&path=${encodeURIComponent(item.path)}`;
                const filterParam = getFilterQueryParam();
                if (filterParam) {
                    url += `&types=${encodeURIComponent(filterParam)}`;
                }
                
                const response = await fetch(url);
                if (!response.ok) throw new Error('Network error');
                const data = await response.json();
                renderTree(children, data, getLevel(node) + 1);
            }

            children.classList.add('expanded');
            toggle.classList.add('expanded');
            // עדכון class + innerHTML לאייקון
            icon.classList.remove('folder');
            icon.classList.add('folder-open');
            icon.innerHTML = '<i class="bi bi-folder2-open"></i>';
            state.expandedFolders.add(item.path);
        } catch (error) {
            console.error('Failed to load folder:', error);
            showToast('Failed to load folder contents');
            // מחזירים אייקון סגור (למקרה ששמנו spinner)
            icon.classList.remove('folder-open');
            icon.classList.add('folder');
            icon.innerHTML = '<i class="bi bi-folder-fill"></i>';
        }
    }
}

function getLevel(node) {
    let level = 0;
    let parent = node.parentElement;
    while (parent && !parent.id) {
        if (parent.classList.contains('tree-children')) {
            level++;
        }
        parent = parent.parentElement;
    }
    return level;
}

function getIconClass(item) {
    if (item.type === 'directory') {
        return 'folder';
    }
    const ext = item.name.split('.').pop().toLowerCase();
    const classes = {
        'py': 'file-python',
        'js': 'file-javascript',
        'jsx': 'file-javascript',
        'ts': 'file-typescript',
        'tsx': 'file-typescript',
        'html': 'file-html',
        'htm': 'file-html',
        'css': 'file-css',
        'scss': 'file-css',
        'json': 'file-json',
        'md': 'file-markdown',
        'yml': 'file-yaml',
        'yaml': 'file-yaml',
        'sh': 'file-shell',
        'bash': 'file-shell',
        'sql': 'file-sql'
    };
    return classes[ext] || 'file-default';
}

function getIcon(item) {
    if (item.type === 'directory') {
        return '<i class="bi bi-folder-fill"></i>';
    }
    const ext = item.name.split('.').pop().toLowerCase();
    const icons = {
        'py': '<i class="bi bi-filetype-py"></i>',
        'js': '<i class="bi bi-filetype-js"></i>',
        'jsx': '<i class="bi bi-filetype-jsx"></i>',
        'ts': '<i class="bi bi-filetype-ts"></i>',   // תוקן: היה tsx בטעות
        'tsx': '<i class="bi bi-filetype-tsx"></i>',
        'html': '<i class="bi bi-filetype-html"></i>',
        'css': '<i class="bi bi-filetype-css"></i>',
        'scss': '<i class="bi bi-filetype-scss"></i>',
        'json': '<i class="bi bi-filetype-json"></i>',
        'md': '<i class="bi bi-filetype-md"></i>',
        'yml': '<i class="bi bi-filetype-yml"></i>',
        'yaml': '<i class="bi bi-filetype-yml"></i>',
        'sh': '<i class="bi bi-terminal"></i>',
        'sql': '<i class="bi bi-filetype-sql"></i>'
    };
    return icons[ext] || '<i class="bi bi-file-earmark-code"></i>';
}

// ========================================
// File Type Filter
// ========================================

async function initFileTypeFilter() {
    const filterToggle = document.getElementById('filter-toggle');
    const filterPanel = document.getElementById('filter-panel');
    const filterList = document.getElementById('filter-list');
    const selectAllBtn = document.getElementById('filter-select-all');
    const clearAllBtn = document.getElementById('filter-clear-all');
    
    if (!filterToggle || !filterPanel) return;
    
    // Load saved filter preferences
    loadFilterPreferences();
    
    // Toggle filter panel
    filterToggle.addEventListener('click', async () => {
        const isOpen = filterPanel.style.display !== 'none';
        
        if (isOpen) {
            filterPanel.style.display = 'none';
            // שמירה על active class אם יש פילטרים פעילים
            if (state.selectedTypes.size === 0) {
                filterToggle.classList.remove('active');
            }
        } else {
            filterPanel.style.display = 'flex';
            filterToggle.classList.add('active');
            
            // Load file types if not loaded yet
            if (state.fileTypes.length === 0) {
                await loadFileTypes();
            }
        }
    });
    
    // Select all button
    if (selectAllBtn) {
        selectAllBtn.addEventListener('click', () => {
            state.selectedTypes.clear();
            state.fileTypes.forEach(ft => state.selectedTypes.add(ft.language));
            renderFilterList();
            applyFilter();
            saveFilterPreferences();
        });
    }
    
    // Clear all button
    if (clearAllBtn) {
        clearAllBtn.addEventListener('click', () => {
            state.selectedTypes.clear();
            renderFilterList();
            applyFilter();
            saveFilterPreferences();
        });
    }
}

async function loadFileTypes() {
    const filterList = document.getElementById('filter-list');
    
    // מניעת קריאות מקבילות
    if (state.fileTypesLoading) {
        return;
    }
    
    // ביטול בקשה קודמת אם קיימת
    if (state.fileTypesAbortController) {
        state.fileTypesAbortController.abort();
    }
    state.fileTypesAbortController = new AbortController();
    const signal = withRequestDeadline(state.fileTypesAbortController.signal);
    
    state.fileTypesLoading = true;
    
    try {
        const response = await fetch(`${CONFIG.apiBase}/file-types?${getRepoParam()}`, { signal });
        
        // בדיקת HTTP errors (500, 404 וכו')
        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`);
        }
        
        const data = await response.json();
        
        // בדיקה שהתגובה היא מערך ולא אובייקט שגיאה
        if (Array.isArray(data)) {
            state.fileTypes = data;
            renderFilterList();
        } else if (data && data.error) {
            // טיפול בשגיאת API (JSON תקין עם שדה error)
            throw new Error(data.error);
        } else {
            throw new Error('Invalid response format');
        }
    } catch (error) {
        // התעלמות משגיאת abort (זה בכוונה)
        if (error.name === 'AbortError') {
            return;
        }
        console.error('Failed to load file types:', error);
        // הצגת שגיאה רק אם אין כבר נתונים טעונים
        if (state.fileTypes.length === 0) {
            filterList.innerHTML = `
                <div class="error-message" style="color: var(--text-muted); font-size: 12px;">
                    Failed to load file types
                </div>
            `;
        }
    } finally {
        state.fileTypesLoading = false;
    }
}

function renderFilterList() {
    const filterList = document.getElementById('filter-list');
    if (!filterList) return;
    
    if (state.fileTypes.length === 0) {
        filterList.innerHTML = '<div class="loading-filters">No file types found</div>';
        return;
    }
    
    // Language display names and icons
    const langInfo = {
        'python': { name: 'Python', icon: 'bi-filetype-py', ext: '.py' },
        'javascript': { name: 'JavaScript', icon: 'bi-filetype-js', ext: '.js' },
        'typescript': { name: 'TypeScript', icon: 'bi-filetype-ts', ext: '.ts' },
        'html': { name: 'HTML', icon: 'bi-filetype-html', ext: '.html' },
        'css': { name: 'CSS', icon: 'bi-filetype-css', ext: '.css' },
        'scss': { name: 'SCSS', icon: 'bi-filetype-scss', ext: '.scss' },
        'json': { name: 'JSON', icon: 'bi-filetype-json', ext: '.json' },
        'yaml': { name: 'YAML', icon: 'bi-filetype-yml', ext: '.yml' },
        'markdown': { name: 'Markdown', icon: 'bi-filetype-md', ext: '.md' },
        'shell': { name: 'Shell', icon: 'bi-terminal', ext: '.sh' },
        'sql': { name: 'SQL', icon: 'bi-filetype-sql', ext: '.sql' },
        'text': { name: 'Text', icon: 'bi-file-text', ext: '.txt' },
        'rst': { name: 'RST', icon: 'bi-file-text', ext: '.rst' },
        'go': { name: 'Go', icon: 'bi-file-code', ext: '.go' },
        'rust': { name: 'Rust', icon: 'bi-file-code', ext: '.rs' },
        'java': { name: 'Java', icon: 'bi-file-code', ext: '.java' },
        'kotlin': { name: 'Kotlin', icon: 'bi-file-code', ext: '.kt' },
        'c': { name: 'C', icon: 'bi-file-code', ext: '.c' },
        'cpp': { name: 'C++', icon: 'bi-file-code', ext: '.cpp' },
        'ruby': { name: 'Ruby', icon: 'bi-file-code', ext: '.rb' },
        'php': { name: 'PHP', icon: 'bi-file-code', ext: '.php' },
        'vue': { name: 'Vue', icon: 'bi-file-code', ext: '.vue' },
        'svelte': { name: 'Svelte', icon: 'bi-file-code', ext: '.svelte' }
    };
    
    filterList.innerHTML = state.fileTypes.map(ft => {
        const info = langInfo[ft.language] || { name: ft.language, icon: 'bi-file-code', ext: '' };
        const isActive = state.selectedTypes.has(ft.language);
        
        return `
            <label class="filter-item ${isActive ? 'active' : ''}" data-type="${escapeHtml(ft.language)}">
                <input type="checkbox" ${isActive ? 'checked' : ''}>
                <span class="filter-checkbox"></span>
                <i class="bi ${info.icon}"></i>
                <span class="filter-label">${escapeHtml(info.ext || ft.language)}</span>
                <span class="filter-count">(${ft.count})</span>
            </label>
        `;
    }).join('');
    
    // Add click handlers
    filterList.querySelectorAll('.filter-item').forEach(item => {
        item.addEventListener('click', (e) => {
            e.preventDefault();
            const type = item.dataset.type;
            
            if (state.selectedTypes.has(type)) {
                state.selectedTypes.delete(type);
                item.classList.remove('active');
            } else {
                state.selectedTypes.add(type);
                item.classList.add('active');
            }
            
            // Update checkbox state
            const checkbox = item.querySelector('input[type="checkbox"]');
            if (checkbox) checkbox.checked = state.selectedTypes.has(type);
            
            applyFilter();
            saveFilterPreferences();
        });
    });
    
    updateFilterBadge();
}

function applyFilter() {
    updateFilterBadge();
    
    // Re-fetch tree with filter
    initTree();
    
    // Collapse all expanded folders (they need to be re-fetched with filter)
    state.expandedFolders.clear();
}

function updateFilterBadge() {
    const badge = document.getElementById('filter-badge');
    const filterToggle = document.getElementById('filter-toggle');
    
    if (!badge) return;
    
    // ספירה רק של סוגים שקיימים בפועל ב-fileTypes (לא stale מ-localStorage)
    let count = state.selectedTypes.size;
    if (state.fileTypes.length > 0) {
        const validTypes = new Set(state.fileTypes.map(ft => ft.language));
        count = Array.from(state.selectedTypes).filter(t => validTypes.has(t)).length;
    }
    
    if (count > 0) {
        badge.textContent = count;
        badge.style.display = 'flex';
        if (filterToggle) filterToggle.classList.add('active');
    } else {
        badge.style.display = 'none';
        // Only remove active class if panel is closed
        const filterPanel = document.getElementById('filter-panel');
        if (filterToggle && (!filterPanel || filterPanel.style.display === 'none')) {
            filterToggle.classList.remove('active');
        }
    }
}

function getFilterQueryParam() {
    if (state.selectedTypes.size === 0) {
        return '';
    }
    return Array.from(state.selectedTypes).join(',');
}

function saveFilterPreferences() {
    try {
        localStorage.setItem('repoFilterTypes', JSON.stringify(Array.from(state.selectedTypes)));
    } catch (e) {
        console.warn('Failed to save filter preferences:', e);
    }
}

function loadFilterPreferences() {
    try {
        const saved = localStorage.getItem('repoFilterTypes');
        if (saved) {
            const types = JSON.parse(saved);
            if (Array.isArray(types)) {
                state.selectedTypes = new Set(types);
                updateFilterBadge();
            }
        }
    } catch (e) {
        console.warn('Failed to load filter preferences:', e);
    }
}

// ========================================
// File Selection & CodeMirror
// ========================================

/**
 * מונה הבחירות. כל בחירת קובץ מקבלת מספר, והאחרון הוא היחיד שרשאי לפלוט
 * ``repo:file-loaded``.
 *
 * **למה זה נחוץ:** הטעינה אסינכרונית, ושתי לחיצות מהירות משאירות שתי
 * טעינות באוויר. בלי המונה, זו שנחתה מאוחר יותר — לא זו שנבחרה אחרונה —
 * הייתה קובעת: פתקים של קובץ א' מעל תוכן של קובץ ב', או ניקוי (בכשל של
 * טעינה ישנה) שמפרק את הפתקים של הקובץ שכן הוצג.
 */
let fileSelectionSeq = 0;

/**
 * האם העבודה שהתחילה בבחירה ``seq`` עדיין רלוונטית.
 *
 * ``undefined``/``null`` פירושו "לא נבחרה בהקשר של בחירת קובץ" — למשל
 * מתג ה-Markdown, שרץ על הקובץ שכבר מוצג — ואז אין מה לבטל.
 *
 * **למה הבדיקה חוזרת אחרי כל ``await``:** בדיקה נקודתית אחת אחרי ה-fetch
 * אינה מספיקה, כי הרינדור עצמו אסינכרוני. ``initCodeViewer`` ממתין
 * ל-runtime של CodeMirror ורק אז הורס ובונה את העורך; ``renderMarkdownPreview``
 * ממתין לתלויות ורק אז כותב ``innerHTML``. בחלון הזה בחירה חדשה יכולה
 * להסתיים — ואז הישנה, כשהיא חוזרת, דורסת אותה.
 */
function selectionIsCurrent(seq) {
    return seq === undefined || seq === null || seq === fileSelectionSeq;
}

async function selectFile(path, element) {
    // **השער, לפני כל דבר אחר.** בזמן מעבר בין ריפואים הנתיב שביד הקורא
    // שייך לריפו הקודם, בעוד ``getRepoParam()`` כבר בונה את הבקשה מול
    // החדש — ולכן הבחירה הזו אינה חוקית, ואין טעם לשלוח אותה.
    //
    // **יציאה לפני קידום ``fileSelectionSeq``**: קידום כאן היה מבטל
    // בחירה לגיטימית שעדיין באוויר, בלי להעמיד דבר במקומה. ושקטה
    // בכוונה — זו החלטת ממשק ולא כשל שנבלע: המעבר עצמו מודיע על עצמו
    // (``showToast``), והעץ שמתחתיו מתחלף תוך רגע.
    if (repoSwitchInFlight) return;

    // הבחירה הזו היא האחרונה **נכון לרגע הזה**, וסינכרונית — כדי שטעינה
    // קודמת שעדיין באוויר תגלה בסופה שהיא כבר לא.
    const mySeq = ++fileSelectionSeq;
    // צילום הריפו בתחילת הבחירה. החלפת ריפו תוך כדי טעינה משנה את
    // ``data-repo``, וקריאה ממנו בסוף הטעינה הייתה מצמידה את הקובץ הזה
    // לריפו אחר — כלומר פתקים של ``(ריפו חדש, קובץ ישן)``, זוג שלא קיים.
    const repoAtStart = repoNameFromDom();

    // Close any active in-file search when switching files
    closeInFileSearch();

    // **ניקוי מיד, הרכבה רק בסוף.** הפתקים של הקובץ הקודם יושבים מעל אותו
    // קונטיינר, ובלי הניקוי כאן הם היו נשארים תלויים מעל התוכן החדש לכל
    // אורך הטעינה — ובכשל, גם מעל הודעת השגיאה.
    emitRepoFileEvent(null, repoAtStart);
    
    // Update selection UI
    if (state.selectedElement) {
        state.selectedElement.classList.remove('selected');
    }
    if (element) {
        element.classList.add('selected');
        state.selectedElement = element;
    }

    state.currentFile = path;
    state.currentFileContent = null;
    state.currentFileLanguage = null;
    state.editorFilePath = null;
    state.currentFileHasDocsPage = false;
    state.currentFileRef = null;

    // Update URL hash to persist state across refresh
    updateUrlHash(path);
    
    // Close mobile sidebar when file is selected
    if (window.innerWidth <= 768) {
        closeMobileSidebar();
    }

    // Show loading
    const wrapper = document.getElementById('code-editor-wrapper');
    const welcome = document.getElementById('welcome-screen');
    const header = document.getElementById('code-header');
    const footer = document.getElementById('code-footer');
    const previewContainer = document.getElementById('markdown-preview-container');
    const toggleBtn = document.getElementById('markdown-preview-toggle');

    welcome.style.display = 'none';
    wrapper.style.display = 'block';
    header.style.display = 'flex';
    footer.style.display = 'flex';
    if (previewContainer) previewContainer.style.display = 'none';
    if (toggleBtn) {
        toggleBtn.classList.remove('active');
        toggleBtn.style.display = 'none';
    }
    state.markdownPreviewEnabled = false;
    
    // Force the container to recalculate layout
    const container = document.getElementById('code-viewer-container');
    if (container) {
        container.style.display = 'flex';
        container.style.flexDirection = 'column';
    }

    try {
        // Fetch file content
        const response = await fetch(`${CONFIG.apiBase}/file/${encodeURIComponent(path)}?${getRepoParam()}`);
        const data = await response.json();

        // **בקשה שנעקפה יוצאת כאן, לפני כל התחייבות.** השומר שהיה קיים
        // עטף רק את פליטת אירוע הפתקים, בעוד ששאר מסלול ההתחייבות —
        // ``state.currentFileContent``, הכותרת, ה-breadcrumbs ו-CodeMirror
        // — רץ בכל מקרה. התוצאה: טעינה איטית של קובץ א' שנחתה אחרי שכבר
        // עברנו לב' דרסה את תוכן העורך בתוכן של א', בעוד הפתקים והכותרת
        // נשארו של ב'. יציאה אחת כאן מכסה את כל המסלול.
        if (mySeq !== fileSelectionSeq) return;

        if (data.error) {
            throw new Error(data.error);
        }

        // שמירת התוכן ל-state (הוספה חדשה)
        state.currentFileContent = data.content;

        const language = data.language || detectLanguage(path);
        state.currentFileLanguage = language;
        state.currentFileHasDocsPage = data.has_docs_page === true;

        // Update breadcrumbs
        updateBreadcrumbs(path);
        updateFileHeader(path);

        // Update file info
        updateFileInfo(data);

        // עדכון נראות כפתור Markdown (הוספה חדשה)
        updateMarkdownToggleVisibility(path, language);

        // בדיקה אם להציג Markdown או קוד
        const rendered = hasRenderedView(path, language);
        const savedPreference = localStorage.getItem('repo-browser-markdown-preview') === 'true';

        if (rendered && savedPreference) {
            // המשתמש העדיף תצוגת Markdown - הצג אותה
            await enableMarkdownPreview(mySeq);
        } else {
            // הצג קוד רגיל
            disableMarkdownPreview();
            await initCodeViewer(data.content, language, mySeq);
        }

        // הרינדור היה אסינכרוני — בדיקה חוזרת לפני שאר ההתחייבויות.
        if (mySeq !== fileSelectionSeq) return;

        // החיפוש נסגר בתחילת הבחירה, אבל אפשר לפתוח אותו שוב בזמן הטעינה — ואז הוא רץ על
        // מה שהוצג לפני שהקובץ הגיע.
        refreshInFileSearch();

        // Save to recent files
        addToRecentFiles(path);

        // התפר לפתקים — **רק אחרי שהקובץ באמת נטען, ורק אם זו עדיין
        // הבחירה הפעילה.** הרכבה מוקדמת (לפני ה-fetch) הייתה מעמידה פתקים
        // על קובץ שאולי נכשל להיטען; הרכבה של טעינה שנעקפה הייתה מעמידה
        // אותם על תוכן של קובץ אחר. מי שמאזין (sticky-notes) לא נכנס
        // לפנימיות של הדפדפן, והדפדפן לא יודע עליו.
        if (mySeq === fileSelectionSeq) emitRepoFileEvent(path, repoAtStart);

    } catch (error) {
        console.error('Failed to load file:', error);
        // כשל של טעינה **שנעקפה** אינו אומר כלום על הקובץ שכן מוצג: לא
        // ניקוי פתקים, וגם לא הודעת שגיאה שתידרס על תוכן תקין שכבר מוצג.
        // הניקוי בתחילת הבחירה כבר רץ.
        if (mySeq !== fileSelectionSeq) return;
        emitRepoFileEvent(null, repoAtStart);
        wrapper.innerHTML = errorMessageHtml(
            `Failed to load file: ${error && error.message ? error.message : String(error)}`
        );
    }
}

async function initCodeViewer(content, language, seq) {
    const wrapper = document.getElementById('code-editor-wrapper');
    if (!wrapper) return;

    const kind = await ensureCodeMirrorRuntime();

    // **בחירה חדשה גברה בזמן שחיכינו ל-runtime.** בלי היציאה כאן, הבחירה
    // הישנה הייתה הורסת את העורך שהחדשה כבר בנתה ובונה אותו מחדש עם
    // התוכן הישן — כלומר הישן מנצח דווקא בגלל שהוא איטי.
    if (!selectionIsCurrent(seq)) return;

    // Destroy previous instances
    if (state.editor) {
        try { state.editor.toTextArea(); } catch (_) {}
        state.editor = null;
    }
    if (state.editorView6) {
        try { state.editorView6.destroy(); } catch (_) {}
        state.editorView6 = null;
    }

    if (kind === 'cm5') {
        if (!document.getElementById('code-editor')) {
            wrapper.innerHTML = '<textarea id="code-editor"></textarea>';
        }

        const textarea = document.getElementById('code-editor');
        const mode = CONFIG.modeMap[language] || 'null';

        state.editor = CodeMirror.fromTextArea(textarea, {
            value: content,
            mode: mode,
            theme: 'dracula',
            lineNumbers: true,
            readOnly: true,
            lineWrapping: false,
            foldGutter: true,
            gutters: ['CodeMirror-linenumbers', 'CodeMirror-foldgutter'],
            styleActiveLine: true,
            matchBrackets: true,
            autoCloseBrackets: true,
            tabSize: 4,
            indentUnit: 4,
            extraKeys: {
                'Ctrl-F': 'findPersistent',
                'Cmd-F': 'findPersistent',
                'Ctrl-G': 'findNext',
                'Cmd-G': 'findNext',
                'Shift-Ctrl-G': 'findPrev',
                'Shift-Cmd-G': 'findPrev',
                'Ctrl-H': 'replace',
                'Cmd-Option-F': 'replace'
            }
        });

        state.editor.setValue(content);
        state.editorFilePath = state.currentFile;
        
        // Refresh editor after DOM update
        setTimeout(recalculateEditorHeight, 100);
        // **גם כאן, ולא רק בהחלפת התצוגה.** ``disableMarkdownPreview``
        // פולט לפני ש-``ensureCodeViewerInitialized`` בונה את העורך, ולכן
        // בקובץ ``.md`` שנפתח ישר בתצוגת Markdown הגולל של הקוד עדיין לא
        // קיים באותו רגע — הרענון היה no-op, ואירוע נוסף לא הגיע. הנקודה
        // הזו היא שינוי המצב "הגולל נהיה זמין".
        emitRepoViewChanged();
        return;
    }

    if (kind === 'cm6') {
        wrapper.innerHTML = '<div id="code-editor-cm6" style="height:100%;"></div>';
        const mountEl = document.getElementById('code-editor-cm6');

        const { EditorState, EditorView } = window.CodeMirror6;
        const basicSetup = window.CodeMirror6.basicSetup || [];

        const extensions = [...basicSetup];

        // שפה
        if (typeof window.CodeMirror6.getLanguageSupport === 'function') {
            const support = window.CodeMirror6.getLanguageSupport(language);
            if (support) extensions.push(support);
        }

        // Theme - use same logic as view_file (always 'dark' except for custom themes)
        const htmlTheme = (document.documentElement.getAttribute('data-theme') || '').toLowerCase();
        const isCustomTheme = htmlTheme === 'custom' || htmlTheme.startsWith('shared:');
        const themeName = isCustomTheme ? 'custom' : 'dark';
        
        try {
            if (window.editorManager && typeof window.editorManager.getTheme === 'function') {
                const themeExt = await window.editorManager.getTheme(themeName);
                if (themeExt) extensions.push(themeExt);
            }
        } catch (e) {
            console.warn('Failed to load editor theme:', e);
        }

        // Custom themes: load dynamic syntax highlighter with colors from syntax_colors
        if (isCustomTheme && window.CodeMirror6 && typeof window.CodeMirror6.getSyntaxHighlighter === 'function') {
            try {
                const customSyntaxHighlighter = window.CodeMirror6.getSyntaxHighlighter();
                if (customSyntaxHighlighter) extensions.push(customSyntaxHighlighter);
            } catch (e) {
                console.warn('Failed to load custom syntax highlighter:', e);
            }
        }

        // Read-only
        if (EditorView && EditorView.editable) {
            extensions.push(EditorView.editable.of(false));
        }
        if (EditorState && EditorState.readOnly) {
            extensions.push(EditorState.readOnly.of(true));
        }

        // **המתנה שנייה, ולכן בדיקה שנייה.** ``getTheme`` הוא ``await``
        // נוסף אחרי השומר שבראש הפונקציה, ובזמנו בחירה חדשה יכולה
        // להסתיים ולבנות את העורך שלה. בלי הבדיקה כאן, הבחירה הישנה
        // הייתה בונה עורך עם התוכן הישן ודורסת את ``state.editorView6``
        // — ובנוסף מרכיבה אותו לתוך ``mountEl`` שנלכד לפני ההמתנה וכבר
        // נותק מה-DOM.
        if (!selectionIsCurrent(seq)) return;

        const cmState = EditorState.create({
            doc: String(content || ''),
            extensions
        });

        state.editorView6 = new EditorView({
            state: cmState,
            parent: mountEl
        });
        state.editorFilePath = state.currentFile;

        // אותה סיבה כמו בענף cm5 — ראו שם.
        emitRepoViewChanged();
        return;
    }

    throw new Error('CodeMirror failed to load');
}

async function ensureCodeMirrorRuntime() {
    // Prefer CodeMirror 6 (consistent with rest of webapp)
    if (window.editorManager && typeof window.editorManager.loadCodeMirror === 'function') {
        try {
            await window.editorManager.loadCodeMirror();
        } catch (_) {
            // ignore - handled by checks below
        }
    }

    if (window.CodeMirror6 && window.CodeMirror6.EditorView && window.CodeMirror6.EditorState) {
        return 'cm6';
    }

    // Fallback to CodeMirror 5 from CDN (if CM6 not available)
    if (window.CodeMirror && typeof window.CodeMirror.fromTextArea === 'function') {
        return 'cm5';
    }

    return null;
}

function detectLanguage(path) {
    const ext = path.split('.').pop().toLowerCase();
    const langMap = {
        'py': 'python',
        'js': 'javascript',
        'jsx': 'javascript',
        'ts': 'typescript',
        'tsx': 'typescript',
        'html': 'html',
        'htm': 'html',
        'css': 'css',
        'scss': 'css',
        'json': 'json',
        'md': 'markdown',
        'yml': 'yaml',
        'yaml': 'yaml',
        'sh': 'shell',
        'bash': 'shell',
        'sql': 'sql'
    };
    return langMap[ext] || 'text';
}

function updateFileHeader(filePath) {
    const fileHeader = document.querySelector('.file-header');
    if (!fileHeader) return;

    fileHeader.innerHTML = `
        <div class="file-info">
            <i class="bi bi-file-earmark-code"></i>
            <span class="file-path" dir="ltr" title="${escapeHtml(filePath)}">
                ${escapeHtml(filePath)}
            </span>
        </div>
        <div class="file-actions file-header-actions">
            <a class="btn-icon file-edit-btn" href="/upload/from-repo?path=${encodeURIComponent(filePath)}&repo=${encodeURIComponent(currentRepo)}" target="_blank" title="ערוך / העתק קטעים" aria-label="ערוך קובץ">
                <i class="bi bi-pencil-square"></i>
            </a>
            <button class="file-history-btn" data-path="${escapeHtml(filePath)}" title="היסטוריית קובץ" aria-label="היסטוריית קובץ">
                <i class="bi bi-clock-history"></i>
                היסטוריה
            </button>
            <button class="btn-icon file-copy-btn" type="button" title="העתק תוכן" aria-label="העתק תוכן">
                <i class="bi bi-copy"></i>
                <span class="sr-only">העתק תוכן</span>
            </button>
        </div>
    `;

    // Event listener - NO inline onclick
    fileHeader.querySelector('.file-history-btn').addEventListener('click', function() {
        const path = this.dataset.path;
        if (path && window.RepoHistory) {
            RepoHistory.openHistoryPanel(path);
        }
    });

    fileHeader.querySelector('.file-copy-btn').addEventListener('click', copyFileContent);
}

function getCurrentFileContentForActions() {
    if (state.currentFileContent !== null && state.currentFileContent !== undefined) {
        return state.currentFileContent;
    }

    // Try CodeMirror 5 first
    if (state.editor && typeof state.editor.getValue === 'function') {
        return state.editor.getValue();
    }
    // Fallback to CodeMirror 6
    if (state.editorView6 && state.editorView6.state && state.editorView6.state.doc) {
        return state.editorView6.state.doc.toString();
    }

    return null;
}

function copyFileContent() {
    const content = getCurrentFileContentForActions();

    if (content !== null) {
        navigator.clipboard.writeText(content);
        showToast('Content copied!');
    } else {
        showToast('No content to copy');
    }
}

function updateBreadcrumbs(path) {
    const breadcrumb = document.getElementById('file-breadcrumb');
    const parts = path.split('/');
    
    if (breadcrumb) {
        // הוסף שם ריפו כקישור ראשון
        const repoLink = `<li class="breadcrumb-item"><a href="#" onclick="showWelcomeScreen(); return false;">${escapeHtml(currentRepo)}</a></li>`;

        const pathLinks = parts.map((part, index) => {
            const isLast = index === parts.length - 1;
            const partPath = parts.slice(0, index + 1).join('/');
            const safePart = escapeHtml(part);
            const safeJsPartPath = escapeJsStr(partPath);
            
            if (isLast) {
                return `<li class="breadcrumb-item active">${safePart}</li>`;
            }
            return `<li class="breadcrumb-item"><a href="#" onclick="navigateToFolder('${safeJsPartPath}')">${safePart}</a></li>`;
        }).join('');

        breadcrumb.innerHTML = repoLink + pathLinks;
    }

    // Update copy path button
    document.getElementById('copy-path').onclick = () => {
        navigator.clipboard.writeText(`${currentRepo}/${path}`);
        showToast('Path copied!');
    };
    
    // Update copy content button
    const copyContentBtn = document.getElementById('copy-content');
    if (copyContentBtn) {
        copyContentBtn.onclick = copyFileContent;
    }
    
    // Update GitHub link (encode path for special characters)
    const githubLink = document.getElementById('github-link');
    if (githubLink) {
        // Encode each path segment separately to preserve slashes
        const encodedPath = path.split('/').map(segment => encodeURIComponent(segment)).join('/');
        const repoBaseUrl = getRepoBaseUrl(currentRepo) || `https://github.com/amirbiron/${currentRepo}`;
        const defaultBranch = encodeURIComponent(getRepoDefaultBranch(currentRepo));
        githubLink.href = `${repoBaseUrl}/blob/${defaultBranch}/${encodedPath}`;
    }
}

function updateFileInfo(data) {
    const info = document.getElementById('file-info');
    const lines = data.content ? data.content.split('\n').length : 0;
    const size = data.content ? formatBytes(data.content.length) : '0 B';
    const lang = data.language || 'text';
    
    info.innerHTML = `
        <span><i class="bi bi-list-ol"></i> ${lines} lines</span>
        <span><i class="bi bi-hdd"></i> ${size}</span>
        <span><i class="bi bi-code"></i> ${lang}</span>
    `;
}

// הכלל ב-``utils/size-format.js``. המימוש הקודם נעצר ב-GB, ולכן מעל טרה-בייט
// הוא החזיר "3 undefined".
function formatBytes(bytes) {
    return window.SizeFormat.formatFileSize(bytes);
}

// ========================================
// Search
// ========================================

// ``error`` שחוזר מ-/repo/api/search הוא לפעמים פרוזה ולפעמים קוד מכונה.
// שירות החיפוש מחזיר ``invalid_pattern`` / ``search_failed`` כטוקן, והנתיב
// הזה הציג אותו למשתמש כמו שהוא — כלומר המילה ``invalid_pattern`` בתיבת
// התוצאות. המפה הזאת מתרגמת את הטוקנים לכותרת קריאה; כל ערך אחר מוצג
// כמו שהוא, כי שאר המצבים כבר נושאים פרוזה.
const SEARCH_ERROR_HEADINGS = {
    invalid_pattern: 'תבנית החיפוש אינה חוקית',
    search_failed: 'החיפוש נכשל',
};

// מציג כותרת ופירוט, ולא אחד מהם. ``message`` נושא את הסיבה המדויקת —
// ב-``invalid_pattern`` זו הודעת git עצמה — אבל בשני המצבים הישנים הוא
// המשך של ``error`` ולא תחליף לו, ולכן החלפה פשוטה הייתה מוחקת את
// הכותרת המסבירה. שניהם עוברים ``escapeHtml``: ``message`` הוא stderr
// גולמי שלא נוקה בשום שלב.
function renderSearchError(container, data) {
    const heading = SEARCH_ERROR_HEADINGS[data.error] || data.error;
    const detail = data.message && data.message !== heading ? data.message : '';
    container.innerHTML = `
        <div class="search-result-item">
            <span class="text-muted">${escapeHtml(heading)}</span>
            ${detail ? `<div class="search-result-preview">${escapeHtml(detail)}</div>` : ''}
        </div>
    `;
}

async function performRepoSearch(query) {
    const searchInput = document.getElementById('global-search');
    const dropdown = document.getElementById('search-results-dropdown');

    if (!searchInput || !dropdown) return;

    const resultsList = dropdown.querySelector('.search-results-list');
    const raw = typeof query === 'string' ? query : searchInput.value;
    const clean = (raw || '').trim();

    if (clean.length < 2) {
        if (state.searchAbortController) {
            state.searchAbortController.abort();
            state.searchAbortController = null;
        }
        state.searchLastQuery = '';
        dropdown.classList.add('hidden');
        if (resultsList) resultsList.innerHTML = '';
        dropdown.dataset.hasResults = 'false';
        return;
    }

    dropdown.classList.remove('hidden');
    if (resultsList) {
        resultsList.innerHTML = `
            <div class="search-result-item">
                <span class="text-muted">מחפש...</span>
            </div>
        `;
    }
    state.searchLastQuery = clean;

    if (state.searchAbortController) {
        state.searchAbortController.abort();
    }
    const controller = new AbortController();
    state.searchAbortController = controller;

    try {
        const response = await fetch(
            `${CONFIG.apiBase}/search?${getRepoParam()}&q=${encodeURIComponent(clean)}&type=content`,
            {
            signal: controller.signal
            }
        );
        const data = await response.json();

        if (!resultsList) return;
        const currentInput = (searchInput.value || '').trim();
        if (currentInput !== clean) {
            return;
        }

        if (data.error) {
            renderSearchError(resultsList, data);
            dropdown.dataset.hasResults = 'false';
        } else {
            renderSearchResults(resultsList, data.results || [], clean);
            dropdown.dataset.hasResults = 'true';
        }
        dropdown.classList.remove('hidden');
    } catch (error) {
        if (error && error.name === 'AbortError') {
            return;
        }
        console.error('Search failed:', error);
        if (resultsList) {
            resultsList.innerHTML = `
                <div class="search-result-item">
                    <span class="text-muted">Search unavailable</span>
                </div>
            `;
        }
        dropdown.dataset.hasResults = 'false';
        const currentInput = (searchInput.value || '').trim();
        if (currentInput === clean) {
            dropdown.classList.remove('hidden');
        }
    } finally {
        if (state.searchAbortController === controller) {
            state.searchAbortController = null;
        }
    }
}

function clearSearchState() {
    state.searchLastQuery = '';
    if (state.searchAbortController) {
        state.searchAbortController.abort();
        state.searchAbortController = null;
    }
    const dropdown = document.getElementById('search-results-dropdown');
    const resultsList = dropdown?.querySelector('.search-results-list');
    if (dropdown) {
        dropdown.classList.add('hidden');
        dropdown.dataset.hasResults = 'false';
    }
    if (resultsList) {
        resultsList.innerHTML = '';
    }
}

function initSearch() {
    const searchInput = document.getElementById('global-search');
    const dropdown = document.getElementById('search-results-dropdown');
    const shortcuts = document.querySelector('.search-shortcuts');
    
    if (!searchInput || !dropdown) return;
    
    const resultsList = dropdown.querySelector('.search-results-list');

    // הסתרת shortcuts כשיש טקסט בחיפוש (JS fallback)
    function updateShortcutsVisibility() {
        if (shortcuts) {
            shortcuts.style.opacity = searchInput.value.length > 0 ? '0' : '1';
        }
    }

    searchInput.addEventListener('input', (e) => {
        updateShortcutsVisibility();
        clearTimeout(state.searchTimeout);
        const query = e.target.value.trim();

        if (query.length < 2) {
            if (state.searchAbortController) {
                state.searchAbortController.abort();
                state.searchAbortController = null;
            }
            state.searchLastQuery = '';
            dropdown.classList.add('hidden');
            if (resultsList) resultsList.innerHTML = '';
            dropdown.dataset.hasResults = 'false';
            return;
        }

        if (query !== state.searchLastQuery) {
            if (state.searchAbortController) {
                state.searchAbortController.abort();
                state.searchAbortController = null;
            }
            dropdown.dataset.hasResults = 'false';
            if (resultsList) resultsList.innerHTML = '';
            dropdown.classList.add('hidden');
        }
    });

    searchInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
            e.preventDefault();
            performRepoSearch();
        } else if (e.key === 'Escape') {
            dropdown.classList.add('hidden');
        }
    });

    searchInput.addEventListener('focus', () => {
        updateShortcutsVisibility();
        if (searchInput.value.length >= 2
            && dropdown.dataset.hasResults === 'true'
            && searchInput.value.trim() === state.searchLastQuery) {
            dropdown.classList.remove('hidden');
        }
    });
    
    searchInput.addEventListener('blur', () => {
        // מחזירים את ה-shortcuts כשמאבדים פוקוס (רק אם ריק)
        setTimeout(() => {
            if (searchInput.value.length === 0 && shortcuts) {
                shortcuts.style.opacity = '1';
            }
        }, 100);
    });

    // Close dropdown when clicking outside
    document.addEventListener('click', (e) => {
        if (!e.target.closest('.search-wrapper') && !e.target.closest('.search-results-dropdown')) {
            dropdown.classList.add('hidden');
        }
    });
}

function renderSearchResults(container, results, query) {
    if (results.length === 0) {
        container.innerHTML = `
            <div class="search-result-item">
                <span class="text-muted">No results found</span>
            </div>
        `;
        return;
    }

    container.innerHTML = results.slice(0, 20).map(result => {
        const safePath = escapeHtml(result.path);
        const safeJsPath = escapeJsStr(result.path);
        const highlightedContent = result.content 
            ? highlightMatch(escapeHtml(result.content), query)
            : '';
        
        return `
            <div class="search-result-item" onclick="selectFile('${safeJsPath}')">
                <div class="search-result-path">
                    <span class="file-icon">${getIcon({name: result.path, type: 'file'})}</span>
                    <span>${safePath}</span>
                    ${result.line ? `<span class="search-result-line">L${result.line}</span>` : ''}
                </div>
                ${highlightedContent ? `<div class="search-result-preview">${highlightedContent}</div>` : ''}
            </div>
        `;
    }).join('');
}

function highlightMatch(text, query) {
    const escaped = query.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const regex = new RegExp(`(${escaped})`, 'gi');
    return text.replace(regex, '<mark>$1</mark>');
}

function focusSearch() {
    const searchInput = document.getElementById('global-search');
    if (searchInput) {
        searchInput.focus();
        searchInput.select();
    }
}

// In-file search state.
// ``view`` היא התצוגה שהחיפוש רץ עליה: ``'code'`` — ההתאמות הן היסטים בטקסט שבעורך;
// ``'rendered'`` — ההתאמות הן העטיפות ש-``TextHighlight`` יצר בתצוגה המרונדרת.
function emptySearchState() {
    return { matches: [], currentIndex: -1, query: '', view: 'code' };
}
let searchState = emptySearchState();

/** המחלקה של התאמה בתצוגה המרונדרת. משלה, כדי שהניקוי כאן לא יסיר הדגשה של רכיב אחר. */
const IN_FILE_SEARCH_HIT_CLASS = 'in-file-search-hit';

// Recalculate and apply editor height based on available viewport space
function recalculateEditorHeight() {
    const wrapper = document.getElementById('code-editor-wrapper');
    const header = document.getElementById('code-header');
    const footer = document.getElementById('code-footer');
    const searchBar = document.getElementById('in-file-search');
    const repoSearchBar = document.querySelector('.repo-search-bar');
    
    if (!wrapper) return;
    
    // Calculate used height
    const headerHeight = header && header.style.display !== 'none' ? header.offsetHeight : 0;
    const footerHeight = footer && footer.style.display !== 'none' ? footer.offsetHeight : 0;
    const searchBarHeight = searchBar && searchBar.style.display !== 'none' ? searchBar.offsetHeight : 0;
    const repoSearchHeight = repoSearchBar ? repoSearchBar.offsetHeight : 52;
    
    // Calculate available height (viewport - all fixed elements)
    const viewportHeight = window.innerHeight;
    const navbarHeight = 56; // --header-height
    const availableHeight = viewportHeight - navbarHeight - repoSearchHeight - headerHeight - footerHeight - searchBarHeight - 20;
    
    if (availableHeight > 200) {
        wrapper.style.height = availableHeight + 'px';
        if (state.editor) {
            state.editor.setSize(null, availableHeight + 'px');
            state.editor.refresh();
        }
    } else {
        // Clear fixed height, let CSS handle it
        wrapper.style.height = '';
        if (state.editor) {
            state.editor.setSize(null, '100%');
            state.editor.refresh();
        }
    }
}

function searchInFile() {
    // Show custom search bar (works on mobile too)
    const searchBar = document.getElementById('in-file-search');
    const searchInput = document.getElementById('in-file-search-input');
    const wrapper = document.getElementById('code-editor-wrapper');
    
    if (searchBar && searchInput) {
        searchBar.style.display = 'flex';
        searchInput.focus();
        searchInput.select();
        // Add search-active class for CSS styling
        if (wrapper) wrapper.classList.add('search-active');
        // Recalculate height after search bar appears
        setTimeout(recalculateEditorHeight, 50);
    } else if (state.editor) {
        // Fallback to CM5 built-in search
        state.editor.focus();
        if (typeof state.editor.execCommand === 'function') {
            state.editor.execCommand('find');
        }
    } else {
        showToast('Open a file first');
    }
}

function closeInFileSearch() {
    const searchBar = document.getElementById('in-file-search');
    const wrapper = document.getElementById('code-editor-wrapper');
    if (searchBar) {
        searchBar.style.display = 'none';
    }
    // Remove search-active class
    if (wrapper) wrapper.classList.remove('search-active');
    clearSearchHighlights();
    searchState = emptySearchState();
    document.getElementById('in-file-search-count').textContent = '';
    // Recalculate height after search bar closes
    setTimeout(recalculateEditorHeight, 50);
}

/**
 * השורש שהחיפוש בתוך הקובץ עובר עליו כשהתצוגה המרונדרת מוצגת (קובץ Markdown, או עמוד rst
 * מאתר התיעוד — אותו מיכל בשניהם), או ``null`` בתצוגת הקוד.
 */
function renderedSearchRoot() {
    if (!state.markdownPreviewEnabled) return null;
    return document.getElementById('markdown-preview-content');
}

/**
 * מחפש את ``query`` במה שמוצג עכשיו.
 *
 * **בתצוגה המרונדרת החיפוש עובר על ה-DOM שלה, ולא על המקור.** המקור אינו מה שמוצג: סימני
 * Markdown נעלמים ברינדור, ובעמוד rst המקור הוא rst והתצוגה היא העמוד מאתר התיעוד — כך שגם
 * הספירה לא הייתה נכונה. וההדגשה והגלילה של העורך אינן נראות, כי העורך מוסתר. לכן ההתאמות שם
 * הן העטיפות של ``TextHighlight``, אותה הדגשה כמו בחיפוש במסמך ובחיפוש בתוך פתק. בתצוגת הקוד
 * החיפוש נשאר על הטקסט שבעורך, כמו שהיה.
 */
function performInFileSearch(query) {
    // ההדגשות של חיפוש קודם יושבות ב-DOM של התצוגה המרונדרת, גם אחרי מעבר לתצוגת הקוד.
    clearSearchHighlights();
    const countEl = document.getElementById('in-file-search-count');
    if (!query || query.length < 1) {
        searchState = emptySearchState();
        countEl.textContent = '';
        return;
    }

    searchState = emptySearchState();
    searchState.query = query;

    const renderedRoot = renderedSearchRoot();
    if (renderedRoot) {
        searchState.view = 'rendered';
        // היעדר המודול הוא היעדר יכולת קבוע (הסקריפט לא נטען, והאזהרה נרשמה בטעינת העמוד).
        // אומרים את זה, ולא מחפשים במקור במקום: זה בדיוק החיפוש שאינו מתאים למה שמוצג.
        if (!window.TextHighlight) {
            countEl.textContent = 'Unavailable';
            return;
        }
        searchState.matches = window.TextHighlight.highlightWithin(
            renderedRoot, query, { className: IN_FILE_SEARCH_HIT_CLASS }
        );
    } else {
        const content = getCurrentFileContentForActions();

        if (content === null || content === undefined) return;

        // Find all matches (case insensitive)
        const regex = new RegExp(escapeRegex(query), 'gi');
        let match;
        while ((match = regex.exec(content)) !== null) {
            searchState.matches.push({
                index: match.index,
                length: match[0].length
            });
        }
    }

    // Update count display
    if (searchState.matches.length > 0) {
        countEl.textContent = `${searchState.matches.length} found`;
        findNextMatch();
    } else {
        countEl.textContent = 'No results';
    }
}

function findNextMatch() {
    if (searchState.matches.length === 0) return;
    
    searchState.currentIndex = (searchState.currentIndex + 1) % searchState.matches.length;
    goToMatch(searchState.currentIndex);
}

function findPrevMatch() {
    if (searchState.matches.length === 0) return;
    
    searchState.currentIndex = searchState.currentIndex <= 0 
        ? searchState.matches.length - 1 
        : searchState.currentIndex - 1;
    goToMatch(searchState.currentIndex);
}

function goToMatch(index) {
    const match = searchState.matches[index];
    if (!match) return;
    
    // Update count display
    const countEl = document.getElementById('in-file-search-count');
    countEl.textContent = `${index + 1} / ${searchState.matches.length}`;

    if (searchState.view === 'rendered') {
        // הפעילה בולטת, וכל השאר נשארות מודגשות. הגלילה היא של התצוגה בלבד: ``scrollIntoView``
        // היה גולל גם את העמוד (ראו ``scrollIntoViewWithin``). המודול טעון — ההתאמות הן עטיפות שהוא יצר.
        // ``setActive`` ולא ``classList`` על כל התאמה: התאמה שעוברת בין צמתים (מילה שחציה מודגש) עטופה בכמה חלקים,
        // וכולם צריכים להיצבע כפעילים — וגם ההורדה של הסימון מהקודמת חלה על כל החלקים שלה.
        const container = document.getElementById('markdown-preview-container');
        window.TextHighlight.setActive(container || document, IN_FILE_SEARCH_HIT_CLASS, match);
        if (container) window.TextHighlight.scrollIntoViewWithin(container, match);
        return;
    }

    // Navigate to match in editor
    if (state.editor) {
        const doc = state.editor.getDoc();
        const startPos = doc.posFromIndex(match.index);
        const endPos = doc.posFromIndex(match.index + match.length);
        
        // Select the match
        doc.setSelection(startPos, endPos);
        state.editor.scrollIntoView({ from: startPos, to: endPos }, 100);
        state.editor.focus();
    } else if (state.editorView6) {
        // CM6 navigation
        state.editorView6.dispatch({
            selection: { anchor: match.index, head: match.index + match.length },
            scrollIntoView: true
        });
        state.editorView6.focus();
    }
}

/**
 * מסיר את ההדגשות מהתצוגה המרונדרת. בתצוגת הקוד אין מה להסיר: שם ההתאמה היא בחירה בעורך.
 */
function clearSearchHighlights() {
    const root = document.getElementById('markdown-preview-content');
    // בלי המודול לא נוצרה אף הדגשה, ולכן אין מה לנקות.
    if (!root || !window.TextHighlight) return;
    window.TextHighlight.clearHighlights(root, IN_FILE_SEARCH_HIT_CLASS);
}

/**
 * מריץ שוב חיפוש פתוח על מה שמוצג עכשיו. נקרא אחרי כל החלפה של התוכן המוצג — מעבר בין
 * התצוגות, גרסה מההיסטוריה, וסוף טעינה של קובץ — כי ההתאמות שנמצאו שייכות למה שהוצג קודם:
 * היסטים בטקסט אחר, או עטיפות ב-DOM שכבר הוחלף.
 */
function refreshInFileSearch() {
    const searchBar = document.getElementById('in-file-search');
    const input = document.getElementById('in-file-search-input');
    if (!searchBar || !input || searchBar.style.display === 'none') return;
    performInFileSearch(input.value);
}

function escapeRegex(string) {
    return string.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

// Initialize in-file search input listener
document.addEventListener('DOMContentLoaded', () => {
    // היעדר המודול הוא היעדר יכולת קבוע לכל חיי העמוד, ולכן נרשם פעם אחת כאן — כמו בחיפוש
    // במסמך (``md_preview.html``). בתצוגת הקוד החיפוש עובד גם בלעדיו.
    if (!window.TextHighlight) {
        console.warn('repo-browser: utils/text-highlight.js did not load; in-file search in the rendered view is disabled');
    }
    const searchInput = document.getElementById('in-file-search-input');
    if (searchInput) {
        let debounceTimer;
        searchInput.addEventListener('input', () => {
            clearTimeout(debounceTimer);
            // דרך ``refreshInFileSearch`` ולא ישירות: הקלדה ואחריה ``Escape`` בתוך ההשהיה סוגרות
            // את החיפוש לפני שהטיימר רץ, וחיפוש ישיר היה מדגיש מחדש בתצוגה אחרי הסגירה.
            debounceTimer = setTimeout(refreshInFileSearch, 200);
        });
        
        searchInput.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') {
                e.preventDefault();
                if (e.shiftKey) {
                    findPrevMatch();
                } else {
                    findNextMatch();
                }
            } else if (e.key === 'Escape') {
                closeInFileSearch();
            }
        });
    }
});

// Make functions available globally
window.searchInFile = searchInFile;
window.closeInFileSearch = closeInFileSearch;
window.findNextMatch = findNextMatch;
window.findPrevMatch = findPrevMatch;
window.selectFile = selectFile;
window.showWelcomeScreen = showWelcomeScreen;
window.toggleMarkdownPreview = toggleMarkdownPreview;

window.RepoState = {
    get editor() {
        if (state.editor && typeof state.editor.setValue === 'function') {
            return state.editor;
        }
        if (state.editorView6) {
            return {
                setValue(value) {
                    const view = state.editorView6;
                    if (!view) return;
                    const docLength = view.state.doc.length;
                    view.dispatch({
                        changes: { from: 0, to: docLength, insert: String(value || '') }
                    });
                }
            };
        }
        return null;
    },
    get editorView6() {
        return state.editorView6;
    },
    /**
     * עדכון תוכן הקובץ המוצג – מעדכן את ה-state, ה-editor, ותצוגת Markdown אם פעילה.
     * משמש את viewFileAtCommit כדי להבטיח שהתוכן מתעדכן בכל מצב תצוגה.
     * ``options.ref`` — הקומיט של הגרסה שמוצגת, כשהיא מההיסטוריה: עמוד מאתר
     * התיעוד מושווה אליה, ולא לגרסה הנוכחית.
     */
    async setFileContent(content, options = {}) {
        state.currentFileContent = content;
        state.currentFileRef = options.ref || null;

        // עדכון ה-editor אם קיים
        if (state.editor && typeof state.editor.setValue === 'function') {
            state.editor.setValue(content);
        } else if (state.editorView6) {
            const view = state.editorView6;
            const docLength = view.state.doc.length;
            view.dispatch({
                changes: { from: 0, to: docLength, insert: String(content || '') }
            });
        }

        // אם תצוגת Markdown פעילה – עדכון הרינדור
        if (state.markdownPreviewEnabled) {
            await renderPreview();
        }
        refreshInFileSearch();
    }
};

// ========================================
// Keyboard Shortcuts
// ========================================

function initKeyboardShortcuts() {
    document.addEventListener('keydown', (e) => {
        // Ctrl+K or Cmd+K - Focus search
        if ((e.ctrlKey || e.metaKey) && e.key === 'k') {
            e.preventDefault();
            focusSearch();
        }
        
        // Escape - Close search dropdown
        if (e.key === 'Escape') {
            const dropdown = document.getElementById('search-results-dropdown');
            dropdown?.classList.add('hidden');
        }
    });
}

// ========================================
// Resizable Sidebar
// ========================================

function initResizer() {
    const resizer = document.getElementById('sidebar-resizer');
    const sidebar = document.getElementById('repo-sidebar');

    if (!resizer || !sidebar) return;

    // **Pointer Events ולא ענף מגע מקביל.** עכבר, מגע ועט מגיעים לאותם
    // ``pointerdown``/``pointermove``/``pointerup``, ולכן יש כאן מסלול קוד
    // אחד במקום שניים שנוטים להיסחף זה מזה. ``touch-action: pan-y`` על
    // ה-resizer ב-CSS הוא שמחלק את המחוות: הגלילה האנכית נשארת לדפדפן,
    // והתנועה האופקית מגיעה לכאן. כשהדפדפן מכריע שמדובר בגלילה הוא שולח
    // ``pointercancel``, ולכן יש לו מאזין למטה.
    let activePointer = null;
    let startX = 0;
    let startWidth = 0;
    // +1 כשהסיידבר משמאל למפריד, -1 כשהוא מימינו. ראו ``sidebarSign``.
    let widthSign = 1;

    /**
     * לאיזה כיוון להזיז את הקצה כדי להרחיב, נגזר מהפריסה בפועל.
     *
     * **למה מדידה ולא קבוע.** המפריד הוא גבול בין שני אזורים, והמשתמש
     * מצפה שהוא יעקוב אחרי האצבע. הנוסחה ``startWidth + dx`` נכונה רק
     * כשהסיידבר משמאל למפריד; בפריסת RTL הוא מימינו, ואז אותה נוסחה
     * מזיזה את הקצה **הפוך מהאצבע** — המפריד בורח ממנה. הסימן נגזר כאן
     * מהמיקומים האמיתיים, ולכן הוא נכון גם אם הכיוון או סדר האלמנטים
     * ישתנו, ואינו מניח RTL.
     */
    function sidebarSign() {
        const r = resizer.getBoundingClientRect();
        const s = sidebar.getBoundingClientRect();
        // מרכז מול מרכז: עמיד יותר מהשוואת קצוות כשיש חפיפה של פיקסל.
        return (s.left + s.right) / 2 < (r.left + r.right) / 2 ? 1 : -1;
    }

    // מהדק לגבולות במקום לזרוק ערך מחוץ לטווח. הצורה הקודמת התעלמה
    // מהעדכון כשהוא חרג, ולכן קפיצה אחת מעבר לגבול (גרירה מהירה, או אצבע
    // שזזה הרבה בין דגימות) הותירה את הסיידבר על הערך התקין האחרון ולא
    // על הגבול עצמו.
    function clampWidth(raw) {
        const cs = getComputedStyle(document.documentElement);
        const min = parseInt(cs.getPropertyValue('--sidebar-min-width'), 10);
        const max = parseInt(cs.getPropertyValue('--sidebar-max-width'), 10);
        if (!Number.isFinite(min) || !Number.isFinite(max)) return null;
        return Math.min(Math.max(raw, min), max);
    }

    function endDrag(e) {
        if (e.pointerId !== activePointer) return;
        activePointer = null;
        resizer.classList.remove('active');
        document.body.style.cursor = '';
        document.body.style.userSelect = '';
    }

    resizer.addEventListener('pointerdown', (e) => {
        // אצבע שנייה על המפריד באמצע גרירה אינה מתחילה גרירה שנייה.
        if (activePointer !== null) return;
        // רק הלחצן הראשי. במגע ובעט ``button`` הוא 0, ולכן התנאי אינו
        // חוסם אותם.
        if (e.button !== 0) return;

        activePointer = e.pointerId;
        startX = e.clientX;
        startWidth = sidebar.offsetWidth;
        // נמדד בתחילת כל גרירה ולא פעם אחת באתחול: הפריסה יכולה להשתנות
        // בין גרירה לגרירה (שינוי גודל חלון, החלפת ערכה, מעבר לנייד).
        widthSign = sidebarSign();
        // **לכידת המצביע.** בלעדיה גרירה במגע מתה ברגע שהאצבע יוצאת מרצועת
        // ארבעת הפיקסלים — כלומר כמעט מיד. עם הלכידה, האירועים ממשיכים
        // להגיע ל-resizer, והשחרור קורה מאליו ב-``pointerup``.
        // הלכידה היא שיפור, לא תנאי: אירוע לכוד עדיין מבעבע ל-``document``,
        // ולכן המאזינים שם עובדים איתה ובלעדיה. אם היא נכשלת, הגרירה
        // ממשיכה לעבוד במקום להיתקע במצב פעיל.
        try { resizer.setPointerCapture(e.pointerId); } catch (_) { /* ממשיכים בלי לכידה */ }
        resizer.classList.add('active');
        document.body.style.cursor = 'col-resize';
        document.body.style.userSelect = 'none';
        // מונע בחירת טקסט בעכבר, וגרירת-ברירת-מחדל של הדפדפן.
        e.preventDefault();
    });

    // **ההמשך מאזין על ``document`` ולא על המפריד.** עם לכידה האירועים
    // ממוענים למפריד ובכל זאת מבעבעים לכאן, ובלי לכידה — למשל אם
    // ``setPointerCapture`` נכשל — הם מגיעים לכאן ישירות. מסלול אחד שמכסה
    // את שני המצבים, במקום ענף גיבוי נפרד שיסתחף.
    document.addEventListener('pointermove', (e) => {
        if (e.pointerId !== activePointer) return;
        const width = clampWidth(startWidth + widthSign * (e.clientX - startX));
        if (width !== null) sidebar.style.width = `${width}px`;
    });

    document.addEventListener('pointerup', endDrag);
    // **``pointercancel`` אינו קישוט.** מחווה של המערכת שקוטעת את הגרירה —
    // וגם הכרעת הדפדפן שהתנועה היא גלילה אנכית, לפי ``touch-action: pan-y``
    // — שולחת אותו במקום ``pointerup``. בלעדיו הדגל היה נשאר דלוק,
    // והסיידבר היה ממשיך להשתנות בכל תזוזה הבאה.
    document.addEventListener('pointercancel', endDrag);
}

// ========================================
// Mobile Sidebar Toggle
// ========================================

function initMobileSidebar() {
    const sidebar = document.getElementById('repo-sidebar');
    const toggleBtn = document.getElementById('mobile-sidebar-toggle');
    const closeBtn = document.getElementById('sidebar-close');
    const overlay = document.getElementById('sidebar-overlay');
    
    if (!sidebar) return;
    
    // Open sidebar
    if (toggleBtn) {
        toggleBtn.addEventListener('click', () => {
            openMobileSidebar();
        });
    }
    
    // Close sidebar with X button
    if (closeBtn) {
        closeBtn.addEventListener('click', () => {
            closeMobileSidebar();
        });
    }
    
    // Close sidebar by clicking overlay
    if (overlay) {
        overlay.addEventListener('click', () => {
            closeMobileSidebar();
        });
    }
    
    // Close sidebar when selecting a file (on mobile)
    document.addEventListener('fileSelected', () => {
        if (window.innerWidth <= 768) {
            closeMobileSidebar();
        }
    });
    
    // Handle escape key
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && sidebar.classList.contains('open')) {
            closeMobileSidebar();
        }
    });
    
    // Handle window resize - close sidebar when going to desktop
    window.addEventListener('resize', () => {
        if (window.innerWidth > 768 && sidebar.classList.contains('open')) {
            closeMobileSidebar();
        }
    });
}

function openMobileSidebar() {
    const sidebar = document.getElementById('repo-sidebar');
    const overlay = document.getElementById('sidebar-overlay');
    
    if (sidebar) {
        sidebar.classList.add('open');
    }
    if (overlay) {
        overlay.classList.add('visible');
    }
    
    // Prevent body scroll when sidebar is open
    document.body.style.overflow = 'hidden';
}

function closeMobileSidebar() {
    const sidebar = document.getElementById('repo-sidebar');
    const overlay = document.getElementById('sidebar-overlay');
    
    if (sidebar) {
        sidebar.classList.remove('open');
    }
    if (overlay) {
        overlay.classList.remove('visible');
    }
    
    // Restore body scroll
    document.body.style.overflow = '';
}

// Make functions available globally
window.openMobileSidebar = openMobileSidebar;
window.closeMobileSidebar = closeMobileSidebar;

// ========================================
// Recent Files
// ========================================

function loadRecentFiles() {
    const container = document.getElementById('recent-files-list');
    if (!container) return;

    const recent = getRecentFiles();
    
    if (recent.length === 0) {
        container.innerHTML = '<li class="text-muted" style="cursor: default;">No recent files</li>';
        return;
    }

    container.innerHTML = recent.map(path => `
        <li onclick="selectFile('${escapeJsStr(path)}')">
            ${getIcon({name: path, type: 'file'})}
            <span>${escapeHtml(path.split('/').pop())}</span>
        </li>
    `).join('');
}

/**
 * המפתח ב-``localStorage`` של הרשימה, ממופתח לפי הריפו המוצג.
 *
 * **כותב אחד לשני הצדדים.** עד כה הקריאה והכתיבה נקבו במפתח הגלובלי
 * ``'recentFiles'`` כל אחת בנפרד, והרשימה הייתה משותפת לכל הריפואים: נתיב
 * שנשמר בריפו אחד הוצג בריפו אחר, ולחיצה עליו נשלחה מול ``getRepoParam()``
 * של הריפו הנוכחי — קובץ שגוי או 404 (אישיו #3276).
 *
 * מרחב-שמות לפי ריפו ב-``localStorage`` הוא המוסכמה שכבר קיימת כאן:
 * ``prefKey`` ב-``webapp/static/js/repo-notes.js`` בונה בדיוק כך את מפתח
 * העדפת הפתקים.
 */
function recentFilesKey() {
    return `recentFiles:${currentRepo}`;
}

/**
 * המפתח הגלובלי מלפני המיפתוח לפי ריפו.
 *
 * הרשומות שבו הן מחרוזות נתיב בלבד, בלי שום סימן לריפו שממנו הגיעו —
 * ולכן אין לאן למגר אותן: כל שיוך יהיה ניחוש, ובדיוק הניחוש הזה הוא הבאג.
 * הרשימה מתמלאת מחדש מעצמה תוך שימוש קצר, ולכן המפתח נמחק פעם אחת.
 */
const LEGACY_RECENT_FILES_KEY = 'recentFiles';

function dropLegacyRecentFiles() {
    try {
        localStorage.removeItem(LEGACY_RECENT_FILES_KEY);
    } catch (e) {
        // אחסון חסום (מצב פרטי, הרשאות) — אין מה לנקות וגם אין מה לשבור.
        console.warn('Failed to drop legacy recent files key:', e);
    }
}

function getRecentFiles() {
    try {
        const parsed = JSON.parse(localStorage.getItem(recentFilesKey()) || '[]');
        // **הערך הגיע מחוץ לתהליך.** ``localStorage`` פתוח לעריכה ידנית,
        // ונושא גם מה שגרסה קודמת של הקוד כתבה. ``JSON.parse`` מצליח יפה
        // על ``{}``, ``5`` ו-``"x"``, ואז ``.filter`` ו-``.map`` על התוצאה
        // זורקים — ``addToRecentFiles`` רצה בתוך ה-``try`` של ``selectFile``,
        // כך שקובץ שנטען בהצלחה היה מוצג כ-"Failed to load file".
        // זו גם המוסכמה שכבר קיימת בקובץ: ``loadFilterPreferences``.
        if (!Array.isArray(parsed)) return [];
        return parsed.filter(p => typeof p === 'string' && p);
    } catch {
        return [];
    }
}

function addToRecentFiles(path) {
    if (typeof path !== 'string' || !path) return;
    let recent = getRecentFiles();
    recent = recent.filter(p => p !== path);
    recent.unshift(path);
    recent = recent.slice(0, CONFIG.maxRecentFiles);
    try {
        localStorage.setItem(recentFilesKey(), JSON.stringify(recent));
    } catch (e) {
        // **העטיפה נוספה עם המיפתוח, כי המיפתוח הוא שמצדיק אותה:** במקום
        // מפתח אחד יש עכשיו מפתח לכל ריפו, כלומר צריכת אחסון שגדלה עם מספר
        // הריפואים, ו-``setItem`` זורק כשהמכסה מלאה. בלי העטיפה החריגה
        // מתפשטת ל-``catch`` של ``selectFile`` ומציגה שגיאת טעינה על קובץ
        // שנטען. הרשימה היא נוחות — כשל בשמירתה אינו מצדיק לשבור את התצוגה.
        console.warn('Failed to save recent files:', e);
    }
    loadRecentFiles();
}

// ========================================
// Utilities
// ========================================

/**
 * Update the URL hash with current file path (and optionally search query)
 * This allows the page state to persist across browser refresh
 * Preserves existing hash parameters that are not being updated
 */
function updateUrlHash(filePath, searchQuery) {
    try {
        // Parse existing hash parameters to preserve them
        const hashRaw = (window.location.hash || '').replace(/^#/, '');
        const params = new URLSearchParams(hashRaw);
        
        // Update or set file parameter
        if (filePath) {
            params.set('file', filePath);
        } else if (filePath === null) {
            // Explicitly remove if null
            params.delete('file');
        }
        
        // Update or set search parameter (only if explicitly provided)
        if (searchQuery !== undefined) {
            if (searchQuery) {
                params.set('search', searchQuery);
            } else {
                params.delete('search');
            }
        }
        
        const newHash = params.toString();
        
        // Use replaceState to avoid adding to browser history for each file selection
        if (newHash) {
            history.replaceState(null, '', '#' + newHash);
        } else {
            // Clear hash if no params
            history.replaceState(null, '', window.location.pathname + window.location.search);
        }
    } catch (e) {
        console.warn('Failed to update URL hash:', e);
    }
}

function showToast(message, duration = 2000) {
    const toast = document.createElement('div');
    toast.className = 'toast-message';
    toast.textContent = message;
    toast.style.cssText = `
        position: fixed;
        bottom: 20px;
        right: 20px;
        padding: 12px 20px;
        background: var(--bg-secondary);
        color: var(--text-primary);
        border-radius: 8px;
        box-shadow: 0 4px 12px rgba(0,0,0,0.3);
        z-index: 9999;
        animation: slideIn 0.3s ease;
    `;
    document.body.appendChild(toast);
    
    setTimeout(() => {
        toast.style.animation = 'slideOut 0.3s ease';
        setTimeout(() => toast.remove(), 300);
    }, duration);
}

function navigateToFolder(path) {
    // Find and expand the folder in tree (בלי CSS selector injection)
    const node = findNodeByPath(path);
    if (node) {
        const item = node.querySelector('.tree-item');
        item?.click();
    }
}

function findNodeByPath(path) {
    const nodes = document.querySelectorAll('[data-path]');
    for (const node of nodes) {
        if (node && node.dataset && node.dataset.path === path) {
            return node;
        }
    }
    return null;
}

// Collapse all folders
document.getElementById('collapse-all')?.addEventListener('click', () => {
    // Remove expanded class from children containers
    document.querySelectorAll('.tree-children.expanded').forEach(el => {
        el.classList.remove('expanded');
    });
    
    // Remove expanded class from toggle arrows
    document.querySelectorAll('.tree-toggle.expanded').forEach(el => {
        el.classList.remove('expanded');
    });
    
    // Reset folder icons from open to closed
    // תיקון: בלי זה, האייקונים נשארים פתוחים למרות שהתיקייה סגורה
    document.querySelectorAll('.tree-icon.folder-open').forEach(el => {
        el.classList.remove('folder-open');
        el.classList.add('folder');
        el.innerHTML = '<i class="bi bi-folder-fill"></i>';
    });
    
    // Clear state
    state.expandedFolders.clear();
});

