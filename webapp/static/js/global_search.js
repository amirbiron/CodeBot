// Global search client-side logic
(function(){
  // מספר התוצאות שנשלח כשאין בחירה מפורשת. שלושה מקומות חייבים להסכים
  // על הערך הזה: ה-``selected`` שב-``webapp/templates/files.html``, הקבוע
  // הזה, וברירת המחדל של ``/api/search/global`` ב-``webapp/app.py``.
  // הם בשלוש שפות ואי אפשר לחלוק ביניהם קבוע, ולכן ההערה הזו היא הקישור.
  const DEFAULT_RESULTS_PER_PAGE = '10';

  // החיפוש בתיעוד (``POST /api/search/docs``, אדמין בלבד). השרת מגביל כל שלב משלו: שני החלקים
  // מול המסד (``SEARCH_DB_TIMEOUT_SECONDS`` כל אחד) והטמעת השאלה (``QUERY_EMBED_DEADLINE_SECONDS``),
  // ב-``services/docs_search_service.py``. הדדליין כאן ארוך מסכומם, כדי שיעצור רק בקשה שנתקעה
  // בדרך ולא חיפוש שהשרת עוד עונה עליו. ``tests/test_docs_search_files_page.py`` משווה ביניהם.
  const DOCS_SEARCH_DEADLINE_MS = 30000;

  // "חלץ" מעל התוצאות של החיפוש בתיעוד (``POST /api/search/docs/extract``). השרת מגביל את קריאת הסעיפים מהמסד
  // (``SEARCH_DB_TIMEOUT_SECONDS``) ואת הקריאה למודל (``EXTRACT_DEADLINE_SECONDS`` ב-``services/docs_extract_service.py``).
  // הדדליין כאן ארוך מסכומן, ו-``tests/test_docs_search_files_page.py`` משווה ביניהם.
  const DOCS_EXTRACT_DEADLINE_MS = 75000;

  let currentSearchQuery = '';
  let currentSearchPage = 1;
  let suggestionsTimeout = null;
  let shortcutCatalog = null;
  let shortcutCatalogPromise = null;
  let lastShortcutQuery = '';
  // מונה החיפושים: רק החיפוש האחרון מציג תוצאות ומחזיר את הכפתור למצבו. חיפוש בתיעוד נמשך
  // כמה שניות, ו-Enter, הצעה או מעבר עמוד מתחילים חיפוש חדש גם כשהכפתור מושבת. בלי המונה,
  // התשובה שמגיעה אחרונה הייתה נכתבת, גם כשהיא של החיפוש הישן.
  let searchSeq = 0;
  let searchButtonHtml = null;
  // ההצעה "חפש כל מילה בנפרד" שעל המסך (``wordsSearchOffer``), או ``null``. שינוי בשדה החיפוש מוריד אותה.
  let wordsSearchOfferBox = null;
  // הסעיפים של החיפוש האחרון בתיעוד. "העתק כמארקדאון" מפנה לכאן לפי מספר הכרטיס.
  let docsResults = [];
  // מה ש"חלץ" שולח ומה שהוא מציג, מהחיפוש בתיעוד שמוצג עכשיו: השאלה, המזהים של הסעיפים, והאם האינדקס שלם.
  // ``null`` כשאין חיפוש כזה על המסך.
  let docsExtractContext = null;
  const META_ICONS = {
    score: '<svg fill="currentColor" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2l3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01L12 2z"/></svg>',
    size: '<svg fill="currentColor" viewBox="0 0 24 24" aria-hidden="true"><path d="M14 2H6c-1.1 0-1.99.9-1.99 2L4 20c0 1.1.89 2 1.99 2H18c1.1 0 2-.9 2-2V8l-6-6zm2 16H8v-2h8v2zm0-4H8v-2h8v2zm-3-5V3.5L18.5 9H13z"/></svg>',
    time: '<svg fill="currentColor" viewBox="0 0 24 24" aria-hidden="true"><path d="M11.99 2C6.47 2 2 6.48 2 12s4.47 10 9.99 10C17.52 22 22 17.52 22 12S17.52 2 11.99 2zM12 20c-4.42 0-8-3.58-8-8s3.58-8 8-8 8 3.58 8 8-3.58 8-8 8zm.5-13H11v6l5.25 3.15.75-1.23-4.5-2.67z"/></svg>'
  };

  const LANGUAGE_BADGE_MAP = {
    javascript: { className: 'lang-js', label: 'JavaScript' },
    js: { className: 'lang-js', label: 'JavaScript' },
    typescript: { className: 'lang-ts', label: 'TypeScript' },
    ts: { className: 'lang-ts', label: 'TypeScript' },
    python: { className: 'lang-python', label: 'Python' },
    py: { className: 'lang-python', label: 'Python' },
    react: { className: 'lang-react', label: 'React (JSX)' },
    'react (jsx)': { className: 'lang-react', label: 'React (JSX)' },
    jsx: { className: 'lang-react', label: 'React (JSX)' },
    'react.js': { className: 'lang-react', label: 'React (JSX)' },
    'react js': { className: 'lang-react', label: 'React (JSX)' },
    vue: { className: 'lang-vue', label: 'Vue' },
    'vue.js': { className: 'lang-vue', label: 'Vue' },
    'vue js': { className: 'lang-vue', label: 'Vue' },
    html: { className: 'lang-html', label: 'HTML' },
    htm: { className: 'lang-html', label: 'HTML' },
    css: { className: 'lang-css', label: 'CSS' },
    java: { className: 'lang-java', label: 'Java' },
    csharp: { className: 'lang-csharp', label: 'C#' },
    'c#': { className: 'lang-csharp', label: 'C#' },
    cpp: { className: 'lang-cpp', label: 'C++' },
    'c++': { className: 'lang-cpp', label: 'C++' },
    go: { className: 'lang-go', label: 'Go' },
    golang: { className: 'lang-go', label: 'Go' },
    php: { className: 'lang-php', label: 'PHP' },
    ruby: { className: 'lang-ruby', label: 'Ruby' },
    rb: { className: 'lang-ruby', label: 'Ruby' },
    rust: { className: 'lang-rust', label: 'Rust' },
    json: { className: 'lang-json', label: 'JSON' },
    sql: { className: 'lang-sql', label: 'SQL' },
    yaml: { className: 'lang-yaml', label: 'YAML' },
    yml: { className: 'lang-yaml', label: 'YAML' },
    markdown: { className: 'lang-markdown', label: 'Markdown' },
    md: { className: 'lang-markdown', label: 'Markdown' },
    shell: { className: 'lang-shell', label: 'Shell' },
    bash: { className: 'lang-shell', label: 'Shell' },
    sh: { className: 'lang-shell', label: 'Shell' },
    text: { className: 'lang-unknown', label: 'Text' }
  };

  const MARKDOWN_EXTENSIONS = new Set(['md','markdown']);

  function $(id){ return document.getElementById(id); }

  document.addEventListener('DOMContentLoaded', function(){
    const input = $('globalSearchInput');
    const btn = $('searchBtn');
    const clearBtn = document.getElementById('clearSearchInputBtn');
    if (!input || !btn) return;

    input.addEventListener('keypress', function(e){
      if (e.key === 'Enter') performGlobalSearch();
    });
    input.addEventListener('input', function(e){
      // ההצעה "חפש כל מילה בנפרד" מתארת את השאילתה שחיפשו, לא את זו שבשדה עכשיו.
      dropWordsSearchOffer();
      const q = (e.target.value || '').trim();
      try { if (clearBtn) clearBtn.style.display = q.length ? 'inline-flex' : 'none'; } catch(_) {}
      if (suggestionsTimeout) clearTimeout(suggestionsTimeout);
      if (q.length >= 2){
        suggestionsTimeout = setTimeout(function(){ fetchSuggestions(q); }, 250);
      } else {
        hideSuggestions();
      }
    });

    document.addEventListener('click', function(e){
      const inBox = e.target.closest('.search-box-wrapper');
      const inSug = e.target.closest('#searchSuggestions');
      if (!inBox && !inSug) hideSuggestions();
    });
    document.addEventListener('click', function(e){
      const copyBtn = e.target.closest('button[data-command-copy]');
      if (!copyBtn) return;
      e.preventDefault();
      const text = copyBtn.getAttribute('data-command-copy') || '';
      copyToClipboard(text, copyBtn, 'לא הצלחתי להעתיק את הפקודה ללוח');
    });
    document.addEventListener('click', function(e){
      const copyBtn = e.target.closest('button[data-docs-copy]');
      if (!copyBtn) return;
      e.preventDefault();
      const result = docsResults[Number(copyBtn.getAttribute('data-docs-copy'))];
      if (result) copyToClipboard(result.markdown, copyBtn, 'לא הצלחתי להעתיק את הסעיף ללוח');
    });
    document.addEventListener('click', function(e){
      const extractBtn = e.target.closest('button[data-docs-extract]');
      if (!extractBtn) return;
      e.preventDefault();
      performDocsExtract(extractBtn);
    });
    document.addEventListener('click', function(e){
      const expandBtn = e.target.closest('button[data-rendered-expand]');
      if (!expandBtn) return;
      e.preventDefault();
      const card = expandBtn.closest('.search-result-card');
      const clip = card ? card.querySelector('[data-rendered-clip]') : null;
      if (!clip) return;
      const collapsed = clip.classList.toggle('is-collapsed');
      syncExpandButton(expandBtn, clip);
      // בכרטיס של קובץ החלון המכווץ חוזר אל ההתאמה, ובפתוח אין מה לגלול (``placeClipAtHit``).
      placeClipAtHit(clip);
      // הסעיף התקצר מעל הכפתור, והגלילה זזה רק בחלק מהקיצור, ולכן ראש הכרטיס נשאר הרבה מעל המסך. המסך
      // חוזר לראש הכרטיס — קובץ המקור והכותרת — גם כשהכרטיס המכווץ גבוה מהמסך, שם ``nearest`` היה מיישר
      // את התחתית וחותך את הראש. כרטיס שראשו על המסך לא זז. ``scrollIntoView`` גולל את מי שבאמת מחזיק את
      // הכרטיס, ובעמוד הזה זה ``body`` ולא החלון (Issue #3534, ``theming_and_css``).
      if (collapsed && card.getBoundingClientRect().top < 0) card.scrollIntoView({ block: 'start' });
    });
    const typeSelect = $('searchType');
    if (typeSelect) typeSelect.addEventListener('change', syncFiltersWithSearchType);
    syncFiltersWithSearchType();
    // Initialize clear button visibility + behavior
    try { if (clearBtn) clearBtn.style.display = (input.value && input.value.trim().length) ? 'inline-flex' : 'none'; } catch(_) {}
    if (clearBtn) {
      clearBtn.addEventListener('click', function(){
        try { input.value = ''; } catch(_) {}
        dropWordsSearchOffer();
        try { input.focus(); } catch(_) {}
        try { hideSuggestions(); } catch(_) {}
        try { clearBtn.style.display = 'none'; } catch(_) {}
      });
    }
    ensureCommandCatalog().catch(()=>{});
  });

  // איפוס חיפוש גלובלי: שדות, פילטרים ותוצאות
  function clearSearch(){
    try {
      const input = document.getElementById('globalSearchInput');
      const suggestions = document.getElementById('searchSuggestions');
      const clearBtn = document.getElementById('clearSearchInputBtn');
      const container = document.getElementById('searchResultsContainer');
      const info = document.getElementById('searchInfo');
      const results = document.getElementById('searchResults');
      const pagination = document.getElementById('searchPagination');

      if (input) { input.value = ''; input.focus(); }
      if (suggestions) { suggestions.hidden = true; suggestions.innerHTML = ''; }
      if (clearBtn) { clearBtn.style.display = 'none'; }

      // אפס סלקטים לערכי ברירת המחדל (תוכן / 10 / רלוונטיות).
      // ``DEFAULT_RESULTS_PER_PAGE`` חייב להישאר תואם ל-``selected`` שב-
      // ``files.html`` ולברירת המחדל של ``/api/search/global`` ב-``app.py``.
      try { const el = document.getElementById('searchType'); if (el) el.value = 'content'; } catch(_){}
      try { const el = document.getElementById('resultsPerPage'); if (el) el.value = DEFAULT_RESULTS_PER_PAGE; } catch(_){}
      try { const el = document.getElementById('sortOrder'); if (el) el.value = 'relevance'; } catch(_){}
      // שינוי ``value`` בקוד אינו שולח ``change``, ולכן הסינון מוחזר כאן במפורש.
      syncFiltersWithSearchType();

      // נקה פילטרי שפה (UI חדש עם צ'קבוקסים + badge)
      try {
        const dd = document.getElementById('languageFilterDropdown');
        if (dd) {
          dd.querySelectorAll('input.lang-checkbox:checked').forEach(cb => { cb.checked = false; });
        }
        const countEl = document.getElementById('languageSelectedCount');
        if (countEl) { countEl.style.display = 'none'; countEl.textContent = '0'; }
      } catch(_){}

      // תאימות לאחור: select#filterLanguages
      try {
        const sel = document.getElementById('filterLanguages');
        if (sel) { Array.from(sel.options).forEach(o => { o.selected = false; }); }
      } catch(_){}

      // נקה תוצאות
      if (info) info.innerHTML = '';
      if (results) results.innerHTML = '';
      if (pagination) pagination.innerHTML = '';
      if (container) container.style.display = 'none';

      // עדכן מצב פנימי
      currentSearchQuery = '';
      currentSearchPage = 1;
      docsResults = [];
      docsExtractContext = null;
      // חיפוש שעוד באוויר לא יכתוב תוצאות אחרי הניקוי. הוא גם לא יחזיר את הכפתור, ולכן כאן.
      searchSeq += 1;
      resetSearchButton();
    } catch (e) {
      // לא להשתיק, אבל לא להפיל את הדף
      try { console.warn('clearSearch failed', e); } catch(_) {}
    }
  }
  window.clearSearch = clearSearch;

  // ``page`` ו-``per_page``: השרת בונה קטע רק לתוצאות של העמוד שמוצג (``api_semantic_search``), גם כשהוא מחזיר את
  // כל התוצאות מההתחלה ועד סוף העמוד, והחיתוך לעמוד נשאר כאן.
  async function performSemanticSearch(query, options = {}){
    const { limit = 20, language = null, page = 1, perPage = limit } = options;
    const response = await fetch('/api/search/semantic', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
      credentials: 'same-origin',
      body: JSON.stringify({ query, limit, language, page, per_page: perPage })
    });
    if (!response.ok) {
      throw new Error('Semantic search failed: ' + response.status);
    }
    return await response.json();
  }

  async function performGlobalSearch(page){
    page = page || 1;
    const input = $('globalSearchInput');
    const btn = $('searchBtn');
    if (!input || !btn) return;
    const q = (input.value || '').trim();
    if (!q){
      alert('נא להזין טקסט לחיפוש');
      return;
    }
    currentSearchQuery = q;
    currentSearchPage = page;

    const seq = ++searchSeq;
    // "חלץ" ותוצאת החילוץ שייכים לחיפוש הקודם, ולכן הם יורדים מהמסך עכשיו ולא כשהתשובה החדשה מגיעה. זה גם מה
    // שמונע הצגה של חילוץ שעוד באוויר: התיבה שהוא היה כותב אליה כבר לא בעמוד. הבדיקה של ``searchSeq`` כשהוא חוזר
    // רק עוצרת אותו מלהמשיך לעבוד בשבילה.
    removeDocsExtract();
    // הכפתור נשמר כשהוא במנוחה. חיפוש שמתחיל בזמן שאחר באוויר היה שומר את "מחפש..." ומחזיר אותו.
    if (searchButtonHtml === null) searchButtonHtml = btn.innerHTML;
    btn.disabled = true; btn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> מחפש...';
    try{
      // ענף משלו, בלי נפילה לחיפוש בקבצים: ``/api/search/global`` הופך סוג שאינו מכיר ל"תוכן",
      // ותוצאות של קבצים היו מוצגות כאילו הן תשובה על התיעוד.
      if (($('searchType')?.value || 'content') === 'docs') {
        await performDocsSearch(q, seq);
        return;
      }
      const payload = {
        query: q,
        search_type: ($('searchType')?.value || 'content'),
        page: page,
        limit: parseInt($('resultsPerPage')?.value || DEFAULT_RESULTS_PER_PAGE, 10),
        sort: ($('sortOrder')?.value || 'relevance'),
        filters: { languages: getSelectedLanguages() }
      };
      if (!payload.filters.languages || payload.filters.languages.length === 0) delete payload.filters;

      if (payload.search_type === 'semantic') {
        const perPage = Math.max(1, payload.limit || 20);
        const totalLimit = Math.min(50, perPage * page);
        const languages = (payload.filters && payload.filters.languages) ? payload.filters.languages : [];
        const language = (languages && languages.length) ? languages[0] : null;
        try {
          const semanticData = await performSemanticSearch(q, { limit: totalLimit, language, page, perPage });
          if (seq !== searchSeq) return;
          const semanticResults = Array.isArray(semanticData.results) ? semanticData.results : [];
          const startIdx = (page - 1) * perPage;
          const endIdx = startIdx + perPage;
          const mappedResults = semanticResults.map(r => ({
            file_id: r.file_id || '',
            file_name: r.file_name || '',
            language: r.language || '',
            tags: Array.isArray(r.tags) ? r.tags : [],
            score: typeof r.score === 'number' ? r.score : 0,
            excerpt: r.excerpt || null,
            matches: Array.isArray(r.matches) ? r.matches : [],
            updated_at: r.updated_at || ''
          }));
          displayResults({
            success: true,
            query: q,
            total_results: semanticData.total || mappedResults.length,
            page: page,
            per_page: perPage,
            results: mappedResults.slice(startIdx, endIdx)
          }, { seq });
          return;
        } catch (err) {
          if (seq !== searchSeq) return;
          console.error('Semantic search error:', err);
          // fallback to standard search
        }
      }

      const res = await fetch('/api/search/global', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify(payload)
      });
      if (seq !== searchSeq) return;

      if (res.status === 401 || res.redirected) {
        window.location.href = '/login?next=' + encodeURIComponent(location.pathname + location.search + location.hash);
        return;
      }

      const contentType = res.headers.get('content-type') || '';
      if (!contentType.includes('application/json')) {
        const text = await res.text();
        if (/<html[\s\S]*<\/html>/i.test(text)) {
          window.location.href = '/login?next=' + encodeURIComponent(location.pathname + location.search + location.hash);
          return;
        }
        throw new Error('Unexpected response from server');
      }

      const data = await res.json();
      if (seq !== searchSeq) return;
      if (res.ok && data && data.success){
        displayResults(data, { languagesFiltered: Boolean(payload.filters), seq });
      } else {
        alert(data.error || 'אירעה שגיאה בחיפוש');
      }
    } catch (e){
      if (seq !== searchSeq) return;
      console.error('search error', e);
      alert('אירעה שגיאה בחיפוש');
    } finally {
      if (seq === searchSeq) { resetSearchButton(); hideSuggestions(); }
    }
  }
  window.performGlobalSearch = performGlobalSearch;

  function resetSearchButton(){
    const btn = $('searchBtn');
    if (!btn || searchButtonHtml === null) return;
    btn.disabled = false;
    btn.innerHTML = searchButtonHtml;
  }

  // החיפוש בתיעוד מחזיר את הסעיפים המובילים: בלי עמודים, בלי מיון ובלי סינון לפי שפה. הפקדים
  // האלה מושבתים כשהוא נבחר, כדי שבחירה בהם לא תיראה כאילו השפיעה.
  function syncFiltersWithSearchType(){
    const isDocs = ($('searchType')?.value === 'docs');
    ['resultsPerPage', 'sortOrder', 'languageFilterBtn'].forEach(function(id){
      const el = $(id);
      if (el) el.disabled = isDocs;
    });
  }

  // ── חיפוש בתיעוד ─────────────────────────────────────────────────────────

  // הסיבות של ``index_unavailable`` (``services/docs_search_service.py``). לכל אחת מהן יש מה לעשות
  // בעמוד הניהול של האינדקס, ולכן ההודעה מקשרת אליו.
  const DOCS_INDEX_PROBLEMS = {
    not_indexed: 'האינדקס של התיעוד עוד לא נבנה.',
    vector_search_unavailable: 'המסד לא תומך בחיפוש וקטורי.',
    vector_index_missing: 'האינדקס הווקטורי של התיעוד לא קיים ב-Atlas.',
    vector_index_error: 'האינדקס הווקטורי של התיעוד במצב שגיאה ב-Atlas.',
    vector_index_not_queryable: 'האינדקס הווקטורי של התיעוד עוד לא מוכן לחיפוש.',
    vector_index_dimensions_mismatch: 'המימד של האינדקס הווקטורי שונה מהמימד שהתיעוד הוטמע בו.'
  };

  const DOCS_SEARCH_PROBLEMS = {
    embedding_unavailable: 'אין מפתח ל-Gemini, ולכן אי אפשר להטמיע את השאלה.',
    embedding_timeout: 'הטמעת השאלה לקחה יותר מדי זמן. נסו שוב.',
    embedding_quota: 'Gemini הגביל את קצב הבקשות. נסו שוב בעוד רגע.',
    embedding_failed: 'הטמעת השאלה נכשלה.',
    search_timeout: 'החיפוש במסד לקח יותר מדי זמן. נסו שוב.',
    search_failed: 'החיפוש הווקטורי נכשל.',
    database_unavailable: 'המסד לא זמין כרגע.',
    empty_query: 'נא להזין שאלה.',
    query_too_long: 'השאלה ארוכה מדי.',
    admin_only: 'החיפוש בתיעוד זמין לאדמינים בלבד.',
    impersonation_active: 'החיפוש בתיעוד לא זמין בזמן התחזות.',
    timeout: 'החיפוש לא הסתיים בזמן. נסו שוב.',
    network: 'לא הצלחתי להגיע לשרת.'
  };

  function docsOption(){
    const select = $('searchType');
    return select ? select.querySelector('option[value="docs"]') : null;
  }

  async function performDocsSearch(query, seq){
    const option = docsOption();
    const searchUrl = option ? option.dataset.searchUrl : '';
    const adminUrl = option ? option.dataset.adminUrl : '';
    // רק כשההגדרות של החילוץ לא ריקות כולן (``docs_extract_offered`` בתבנית). בלעדיה אין כפתור "חלץ".
    const extractUrl = option ? (option.dataset.extractUrl || '') : '';
    let res;
    let data = null;
    try {
      res = await fetch(searchUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify({ query }),
        signal: AbortSignal.timeout(DOCS_SEARCH_DEADLINE_MS)
      });
      if (res.status === 401 || res.redirected) {
        window.location.href = '/login?next=' + encodeURIComponent(location.pathname + location.search + location.hash);
        return;
      }
      if ((res.headers.get('content-type') || '').includes('application/json')) {
        data = await res.json();
      }
    } catch (err) {
      if (seq !== searchSeq) return;
      console.warn('docs search failed', err);
      // ``AbortSignal.timeout`` מבטל עם ``DOMException`` בשם ``TimeoutError``
      // (https://developer.mozilla.org/en-US/docs/Web/API/AbortSignal/timeout_static).
      showDocsProblem(err && err.name === 'TimeoutError' ? 'timeout' : 'network', '', adminUrl);
      return;
    }
    if (seq !== searchSeq) return;
    if (!res.ok || !data || data.ok !== true || !Array.isArray(data.results)) {
      const code = data && typeof data.error === 'string' ? data.error : 'http_' + res.status;
      const reason = data && typeof data.reason === 'string' ? data.reason : '';
      showDocsProblem(code, reason, adminUrl);
      return;
    }
    await renderDocsResults(query, data, adminUrl, extractUrl, seq);
  }

  function adminLinkHtml(adminUrl){
    return adminUrl ? ' <a href="' + escapeHtml(adminUrl) + '">לעמוד הניהול של האינדקס</a>' : '';
  }

  function showDocsProblem(code, reason, adminUrl){
    const container = $('searchResultsContainer');
    const info = $('searchInfo');
    const results = $('searchResults');
    const pagination = $('searchPagination');
    if (!container || !info || !results || !pagination) return;
    const indexProblem = code === 'index_unavailable';
    const message = indexProblem
      ? (DOCS_INDEX_PROBLEMS[reason] || 'האינדקס של התיעוד לא זמין.')
      : (DOCS_SEARCH_PROBLEMS[code] || 'החיפוש בתיעוד נכשל.');
    const detail = escapeHtml(indexProblem && reason ? reason : code);
    info.innerHTML = '<div class="alert alert-warning" data-testid="docs-search-problem">' +
      escapeHtml(message) + ' <code>' + detail + '</code>' + (indexProblem ? adminLinkHtml(adminUrl) : '') +
      '</div>';
    renderCommandShortcuts('');
    results.innerHTML = '';
    pagination.innerHTML = '';
    docsResults = [];
    docsExtractContext = null;
    container.style.display = 'block';
  }

  function docsStatusHtml(query, count, data, adminUrl){
    const commit = typeof data.source_commit === 'string' && data.source_commit
      ? 'האינדקס נכון לקומיט <code>' + escapeHtml(data.source_commit.slice(0, 7)) + '</code>.'
      : 'אין קומיט שהאינדקס הושלם עבורו.';
    const complete = data.index_complete === true;
    return '<div class="alert ' + (complete ? 'alert-info' : 'alert-warning') + '" data-testid="docs-search-status">' +
      'נמצאו <strong>' + count + '</strong> סעיפים בתיעוד עבור "' + escapeHtml(query) + '". ' + commit +
      (complete ? '' : ' האינדקס לא מעודכן לפריסה האחרונה של האתר, וייתכן שחסרים בו סעיפים.') +
      adminLinkHtml(adminUrl) +
      '</div>';
  }

  // כתובת הסעיף באתר נבנית בשרת מחלקים שנבדקו (``section_url`` ב-``services/docs_search_contract.py``).
  // כאן רק מוודאים שהיא https לפני שהיא נכנסת ל-``href``, בלי לסמוך על צורת המחרוזת.
  function docsSiteUrl(value){
    try {
      const url = new URL(String(value || ''));
      return url.protocol === 'https:' ? url.href : '';
    } catch (_) {
      // לא כתובת מלאה: הכרטיס יוצג בלי כפתור לאתר.
      return '';
    }
  }

  // השביל שמעל הכותרת והכותרת עצמה, מסעיף בתשובה של השרת. הכרטיס ותוצאת "חלץ" מציגים סעיף מכאן.
  function docsHeading(r){
    const trail = Array.isArray(r.breadcrumb) ? r.breadcrumb.filter(function(part){ return typeof part === 'string'; }) : [];
    return {
      path: trail.slice(0, -1),
      title: typeof r.title === 'string' && r.title ? r.title : (trail[trail.length - 1] || '')
    };
  }

  function docsSiteLinkHtml(siteUrl){
    return siteUrl
      ? '<a class="btn btn-primary btn-icon" href="' + escapeHtml(siteUrl) + '" target="_blank" rel="noopener">' +
          '<i class="fas fa-book-open"></i><span class="btn-text"> פתח באתר התיעוד</span>' +
        '</a>'
      : '';
  }

  function renderDocsCard(r, index){
    const heading = docsHeading(r);
    const path = heading.path;
    const title = heading.title;
    const sourcePath = typeof r.source_path === 'string' ? r.source_path : '';
    const score = typeof r.score === 'number' && isFinite(r.score) ? r.score.toFixed(2) : '—';
    const siteUrl = docsSiteUrl(r.url);
    return (
      '<article class="search-result-card search-result-card--docs glass-card" role="listitem" dir="rtl" data-testid="docs-result">' +
        '<div class="result-card-header">' +
          '<div class="docs-result-heading">' +
            // נתיב נקרא משמאל לימין גם בכרטיס מימין לשמאל, כמו ``.file-path`` בדפדפן הריפו.
            (sourcePath ? '<div class="docs-result-file"><span dir="ltr">' + escapeHtml(sourcePath) + '</span></div>' : '') +
            (path.length ? '<div class="docs-result-trail">' + path.map(escapeHtml).join(' ← ') + '</div>' : '') +
            '<div class="docs-result-title">' + escapeHtml(title) + '</div>' +
          '</div>' +
          '<div class="meta-item docs-result-score">' + META_ICONS.score + '<span>ציון: ' + score + '</span></div>' +
        '</div>' +
        renderedSurfaceHtml('data-docs-body="' + index + '"') +
        '<div class="result-card-footer docs-result-actions">' +
          expandButtonHtml('הצג את כל הסעיף', 'כווץ את הסעיף') +
          docsSiteLinkHtml(siteUrl) +
          '<button type="button" class="btn btn-secondary btn-icon" data-docs-copy="' + index + '">' +
            '<i class="fas fa-copy"></i><span class="btn-text"> העתק כמארקדאון</span>' +
          '</button>' +
        '</div>' +
      '</article>'
    );
  }

  async function renderDocsResults(query, data, adminUrl, extractUrl, seq){
    const container = $('searchResultsContainer');
    const info = $('searchInfo');
    const results = $('searchResults');
    const pagination = $('searchPagination');
    if (!container || !info || !results || !pagination) return;

    docsResults = data.results.map(function(r){
      return Object.assign({}, r, { markdown: typeof r.markdown === 'string' ? r.markdown : '' });
    });
    docsExtractContext = {
      query: query,
      sectionIds: docsResults.map(function(r){ return r.section_id; }).filter(function(id){ return typeof id === 'string'; }),
      indexComplete: data.index_complete === true
    };
    info.innerHTML = docsStatusHtml(query, docsResults.length, data, adminUrl);
    renderCommandShortcuts('');
    pagination.innerHTML = '';
    if (!docsResults.length) {
      results.innerHTML = '<p class="text-muted">לא נמצאו סעיפים</p>';
      container.style.display = 'block';
      return;
    }
    results.innerHTML = (extractUrl && docsExtractContext.sectionIds.length ? docsExtractBarHtml() : '') +
      '<div class="results-container"><div class="global-search-results stagger-feed" role="list">' +
      docsResults.map(renderDocsCard).join('') + '</div></div>';
    container.style.display = 'block';
    container.scrollIntoView({ behavior: 'smooth', block: 'start' });

    const renderer = await loadMarkdownRenderer();
    if (seq !== searchSeq) return;

    const bodies = results.querySelectorAll('[data-docs-body]');
    for (let i = 0; i < bodies.length; i += 1) {
      await renderMarkdownInto(bodies[i], docsResults[i].markdown, 'docs-result-' + i + '-', renderer);
      if (seq !== searchSeq) return;
      watchClip(bodies[i]);
    }
  }

  // ── התצוגה המרונדרת בכרטיס: משותפת לכרטיסי "תיעוד" ולכרטיסים של קבצי Markdown ─────────────────────────

  // המשטח של כרטיס מרונדר: אותו משטח ואותו עיצוב כמו בדפדפן הריפו (``markdown-preview.css``), מימין לשמאל, ובתוכו
  // החלון שמתקפל. ``bodyAttr`` — המאפיין של הגוף, שהקורא מוצא אותו לפיו.
  function renderedSurfaceHtml(bodyAttr){
    return '<div class="markdown-preview-container rendered-surface" dir="rtl">' +
        '<div class="rendered-clip is-collapsed" data-rendered-clip>' +
          '<div class="markdown-preview-content markdown-body" data-rendered-body ' + bodyAttr + '></div>' +
        '</div>' +
      '</div>';
  }

  // כפתור ההרחבה של החלון. התוכן והמצב נקבעים ב-``syncExpandButton`` כשהכפתור נחשף, והנוסח — מכאן.
  function expandButtonHtml(expandText, collapseText){
    return '<button type="button" class="btn btn-secondary btn-icon" data-rendered-expand hidden' +
      ' data-expand-text="' + escapeHtml(expandText) + '" data-collapse-text="' + escapeHtml(collapseText) + '"></button>';
  }

  // ``MarkdownLiveRenderer`` אחרי שהתלויות שלו נטענו, או ``null`` כשאין אותו. הכרטיסים ותוצאת "חלץ" מרונדרים בו.
  async function loadMarkdownRenderer(){
    try {
      if (typeof window.loadMarkdownDependencies !== 'function' || typeof window.MarkdownLiveRenderer === 'undefined') {
        throw new Error('markdown_scripts_missing');
      }
      await window.loadMarkdownDependencies();
      if (!window.MarkdownLiveRenderer.isSupported()) throw new Error('markdown_renderer_unsupported');
      return window.MarkdownLiveRenderer;
    } catch (err) {
      console.warn('Markdown dependencies failed to load', err);
      return null;
    }
  }

  // ההודעה מעל המקור כשהרינדור לא זמין — בכרטיס של "תיעוד" (``renderMarkdownInto``) ובכרטיס של קובץ
  // (``showExcerptSource``).
  const RENDER_UNAVAILABLE_NOTE = 'התצוגה המעוצבת לא נטענה, ולכן מוצג המקור.';

  // מארקדאון בתוך ``body``: אותו רינדור כמו בדפדפן הריפו (``renderWithAnchors`` ואז ``enhance``), עם קידומת
  // ``idPrefix`` למזהים — גם לעוגנים המפורשים (``<a id>``), שנכנסים לעמוד רק ב-``enhance``. כשהרינדור לא זמין, מוצג
  // המקור עם הודעה גלויה, ולא גוף ריק או רינדור חלקי שנראה תקין. מחזיר ``true`` כשהרינדור הצליח.
  async function renderMarkdownInto(body, markdown, idPrefix, renderer){
    if (renderer) {
      try {
        const rendered = await renderer.renderWithAnchors(markdown);
        body.innerHTML = rendered.html;
        const explicit = explicitAnchorIds(rendered.anchors);
        scopeIds(body, idPrefix, explicit);
        await renderer.enhance(body, scopedAnchors(rendered.anchors, idPrefix));
        return true;
      } catch (err) {
        console.warn('markdown render failed', err);
      }
    }
    body.innerHTML = '<p class="rendered-note">' + escapeHtml(RENDER_UNAVAILABLE_NOTE) + '</p>' +
      '<pre class="rendered-source" dir="auto">' + escapeHtml(markdown) + '</pre>';
    return false;
  }

  // הקיפול של גוף שכבר מוצג: המדידה הראשונה, וכל תמונה שנטענת מודדת שוב. תמונה מקבלת גובה רק כשהיא נטענת — אחרי
  // המדידה, ובטעינה עצלה (``lazyLoadImages`` ב-``live-preview.js``) אולי רק כשהכרטיס מתקרב למסך. לכן כל תמונה
  // שנטענת, או שנכשלת ומוצג במקומה הסמל של תמונה שבורה, מודדת שוב — ובכרטיס של קובץ גם מזיזה את ההתאמה, ולכן
  // החלון חוזר אליה (``placeClipAtHit``).
  function watchClip(body){
    const clip = body.closest('[data-rendered-clip]');
    const card = body.closest('.search-result-card');
    const expandBtn = card ? card.querySelector('[data-rendered-expand]') : null;
    if (!clip || !expandBtn) return;
    settleClip(clip, expandBtn);
    placeClipAtHit(clip);
    body.querySelectorAll('img').forEach(function(img){
      if (img.complete) return;
      const remeasure = function(){ settleClip(clip, expandBtn); placeClipAtHit(clip); };
      img.addEventListener('load', remeasure, { once: true });
      img.addEventListener('error', remeasure, { once: true });
    });
  }

  // תוכן שגבוה מהחלון המקופל נשאר מקופל, עם כפתור ההרחבה; תוכן שנכנס בו נפתח, ואין כפתור. המדידה נעשית במצב
  // המקופל, ולכן ``is-collapsed`` חוזר לפניה. אחרי שהכפתור הוצג המצב שייך לגולש, ותמונה שנטענת אחר כך לא
  // משנה אותו.
  function settleClip(clip, expandBtn){
    if (!expandBtn.hidden) return;
    clip.classList.add('is-collapsed');
    if (clip.scrollHeight > clip.clientHeight) {
      syncExpandButton(expandBtn, clip);
      expandBtn.hidden = false;
    } else {
      clip.classList.remove('is-collapsed');
    }
  }

  // המצב של כרטיס הוא ``is-collapsed`` על החלון שלו, וכל מה שכפתור ההרחבה מראה נגזר ממנו כאן, ביחד: הטקסט,
  // האייקון ו-``aria-expanded``. כשהלחיצה עדכנה רק את הטקסט ואת ``aria-expanded``, האייקון נשאר "הרחב" גם אחרי
  // שהסעיף נפתח — והאייקון הוא מה שרואים, כי ``.btn .btn-text`` ב-``base.html`` מסתיר את הטקסט כשהאייקונים נטענו.
  // שני האייקונים מוגדרים ב-``all.min.css`` של Font Awesome 6.4.0, שנטען ב-``base.html``. הנוסח — מהכפתור
  // (``expandButtonHtml``): "הצג את כל הסעיף" בכרטיס של "תיעוד", ו"הצג הכל" בכרטיס של קובץ.
  function syncExpandButton(button, clip){
    const expanded = !clip.classList.contains('is-collapsed');
    const text = expanded ? button.dataset.collapseText : button.dataset.expandText;
    button.setAttribute('aria-expanded', expanded ? 'true' : 'false');
    button.innerHTML = (expanded
      ? '<i class="fas fa-down-left-and-up-right-to-center"></i>'
      : '<i class="fas fa-up-right-and-down-left-from-center"></i>') +
      '<span class="btn-text"> ' + escapeHtml(text || '') + '</span>';
  }

  // **החלון המכווץ זז אל ההתאמה.** בכרטיס של "תיעוד" הוא תמיד מתחיל מלמעלה, וההצללה רק בתחתית. בכרטיס של קובץ,
  // כשההתאמה הראשונה שמוצגת נמוכה מהחלון, הוא נגלל אליה — שליש מגובה החלון מעליה — ואז יש תוכן מוסתר גם מעליו, ולכן
  // גם הצללה למעלה (``has-above``), ובתחתית רק כשיש עוד תוכן מתחת (``at-end``). ``scrollIntoViewWithin`` לא גולל
  // בכוונה מכל שהוא ``overflow: hidden``, ולכן הגלילה כאן, ב-``scrollTop`` — ציר אנכי בלבד, שאינו תלוי בכיוון.
  // בחלון פתוח (או בלי התאמה מסומנת) — אין גלילה ואין הצללה מלמעלה.
  function placeClipAtHit(clip){
    const hit = clip.querySelector('[data-excerpt-hit]');
    if (!clip.classList.contains('is-collapsed') || !hit) {
      clip.scrollTop = 0;
      clip.classList.remove('has-above', 'at-end');
      return;
    }
    const top = hit.getBoundingClientRect().top - clip.getBoundingClientRect().top + clip.scrollTop;
    const room = clip.scrollHeight - clip.clientHeight;
    const wanted = top + hit.getBoundingClientRect().height > clip.clientHeight ? top - clip.clientHeight / 3 : 0;
    clip.scrollTop = Math.max(0, Math.min(wanted, room));
    clip.classList.toggle('has-above', clip.scrollTop > 0);
    clip.classList.toggle('at-end', clip.scrollTop >= room - 1);
  }

  // מזהים בתוך כרטיס מקבלים קידומת משלו. שני סעיפים עם אותה כותרת היו נותנים אותו ``id``, וקישור
  // ¶ או הערת שוליים בכרטיס אחד היו קופצים לכרטיס אחר. רץ לפני ``enhance``, כי התרשימים של
  // Mermaid נשענים על המזהים שהם יוצרים בעצמם. ``explicit`` — המזהים של העוגנים המפורשים, שעוד אינם בעמוד
  // (``explicitAnchorIds``): קישור אליהם מקבל את הקידומת כמו קישור לכותרת, והעוגן מקבל אותה ב-``scopedAnchors``.
  function scopeIds(root, prefix, explicit){
    root.querySelectorAll('[id]').forEach(function(el){ el.id = prefix + el.id; });
    root.querySelectorAll('a[href^="#"]').forEach(function(a){
      const target = a.getAttribute('href').slice(1);
      if (target && (explicit.has(target) || root.querySelector('[id="' + CSS.escape(prefix + target) + '"]'))) {
        a.setAttribute('href', '#' + prefix + target);
      }
    });
  }

  // העוגנים המפורשים (``## סעיף <a id="x"></a>``) נשלפים מהמקור לפני הרינדור (``MdAnchors.extractExplicitAnchors``),
  // ו-``enhance`` מכניס אותם לעמוד אחריו — ובודק אז אם המזהה כבר תפוס **בכל העמוד** (``takenIds`` ב-``md-anchors.js``).
  // בלי הקידומת, אותו עוגן בשני כרטיסים נכנס רק לראשון, והקישור אליו מהשני קופץ לכרטיס הראשון.
  function explicitAnchorIds(anchors){
    const ids = new Set();
    (Array.isArray(anchors) ? anchors : []).forEach(function(entry){
      (entry && Array.isArray(entry.ids) ? entry.ids : []).forEach(function(id){ if (id) ids.add(id); });
    });
    return ids;
  }

  function scopedAnchors(anchors, prefix){
    return (Array.isArray(anchors) ? anchors : []).map(function(entry){
      if (!entry || !Array.isArray(entry.ids)) return entry;
      return Object.assign({}, entry, { ids: entry.ids.map(function(id){ return id ? prefix + id : id; }) });
    });
  }

  // ── "חלץ" בחיפוש בתיעוד ──────────────────────────────────────────────────

  // הקודים של ``services/docs_extract_service.py``. קוד שאינו כאן נלקח מ-``DOCS_SEARCH_PROBLEMS`` (למשל
  // ``database_unavailable`` או ``admin_only``), ואחרת מוצגת הודעה כללית עם הקוד.
  const DOCS_EXTRACT_PROBLEMS = {
    extract_not_configured: 'החילוץ לא מוגדר.',
    extract_misconfigured: 'ההגדרות של החילוץ לא תקינות.',
    extract_needs_gevent: 'השרת לא רץ עם gevent, ולכן אי אפשר להגביל את זמן החילוץ.',
    extract_timeout: 'המודל לא ענה בזמן. נסו שוב.',
    extract_quota: 'הספק של המודל הגביל את קצב הבקשות. נסו שוב בעוד רגע.',
    extract_failed: 'הקריאה למודל נכשלה.',
    extract_bad_answer: 'המודל ענה בצורה לא צפויה. נסו שוב.',
    sections_gone: 'הסעיפים כבר לא באינדקס. חפשו שוב.',
    sections_too_large: 'הסעיפים ארוכים מדי לשליחה למודל.',
    invalid_section_ids: 'רשימת הסעיפים לא תקינה.',
    database_timeout: 'קריאת הסעיפים מהמסד לקחה יותר מדי זמן. נסו שוב.',
    timeout: 'החילוץ לא הסתיים בזמן. נסו שוב.'
  };

  // האייקון של הנצנוצים ו"חושב" עם הנקודות — ``utils/agent-ui.js``, המשותף ל"שאל את המסמך" בתצוגת ה-Markdown. הוא נטען
  // מ-``base.html`` בלי ``defer`` ולפני הקובץ הזה. **הכרעה סטטית על היעדר יכולת:** בלעדיו הכפתור מוצג בלי אייקון ו"מחלץ"
  // בלי נקודות, ושאר החיפוש ממשיך לעבוד — ולא חריגה בטעינה שמפילה את כל החיפוש הגלובלי.
  const AGENT_UI = window.AgentUi || null;
  if (!AGENT_UI) console.warn('global_search: utils/agent-ui.js did not load; the extract button has no icon');

  // התוכן של הכפתור כשאינו רץ: האייקון ואחריו הטקסט. מקור אחד, לכפתור החדש ולחזרה אחרי חילוץ. הטקסט עטוף ב-``span``
  // כי התוכן מופיע בהדרגה (``setDocsExtractRunning``), ואת ה-``opacity`` אפשר להנפיש רק על אלמנט.
  const DOCS_EXTRACT_IDLE_HTML = (AGENT_UI ? AGENT_UI.SPARKLES_ICON : '') + '<span>בקשו מהסוכן לחלץ</span>';
  // התוכן בזמן ריצה: "מחלץ" ושלוש נקודות, עם התנועה של ``thinking-text`` מ-finesse (``is-thinking`` ב-``global_search.css``).
  const DOCS_EXTRACT_RUNNING_HTML = AGENT_UI ? AGENT_UI.thinkingHtml('מחלץ') : '<span>מחלץ</span>';

  // מדליק או מכבה את התנועה של "מחלץ" — המחלקה מאותו מודול שבונה את התוכן שלה (``AgentUi.THINKING_CLASS``). בלי המודול
  // התוכן הוא טקסט בלבד, ואין מה להדליק.
  function setDocsExtractThinking(button, on){
    if (AGENT_UI) button.classList.toggle(AGENT_UI.THINKING_CLASS, on);
  }

  // הכפתור נושא את שלוש המחלקות של "לוחות פתקים" בשורת הקטגוריות (``files.html``): ``btn btn-secondary btn-icon``,
  // ומשם הגודל, הצבעים והגבול שלו בכל ערכה. ``docs-extract-btn`` מוסיף רק את הנצנוץ ואת מצב הריצה.
  function docsExtractBarHtml(){
    return '<div class="docs-extract" dir="rtl" data-docs-extract-bar data-testid="docs-extract">' +
        '<div class="docs-extract-actions">' +
          '<button type="button" class="btn btn-secondary btn-icon docs-extract-btn" data-docs-extract>' +
            DOCS_EXTRACT_IDLE_HTML +
          '</button>' +
        '</div>' +
        '<div class="docs-extract-result" data-docs-extract-result tabindex="-1" hidden></div>' +
      '</div>';
  }

  function removeDocsExtract(){
    const bar = document.querySelector('[data-docs-extract-bar]');
    if (bar) bar.remove();
  }

  // הקפיצה בלחיצה שרצה עכשיו על הכפתור, כדי שהחזרה בסוף החילוץ תבטל אותה לפני שהיא מודדת רוחב.
  const docsExtractPresses = new WeakMap();

  // בזמן ריצה הכפתור מושבת, ובמקום "בקשו מהסוכן לחלץ" מופיע "מחלץ". המצב — ``aria-disabled``, ``is-running``,
  // ``aria-busy`` והתוכן — מתחלף מיד, והתנועה היא שכבה מעליו (הכללים של ``AnimUtils`` ב-``utils/animations.js``):
  // - **``aria-disabled`` ולא ``disabled``.** כפתור ``disabled`` שהפוקוס עליו מאבד אותו ל-``body`` (ב-HTML, "focus
  //   fixup"; נמדד בכרומיום 158: מיד עם תחילת הריצה), ומי שהפעיל אותו מהמקלדת היה נזרק לראש העמוד כבר בלחיצה. כך
  //   הפוקוס נשאר עליו: אחרי כשל שאולי יעבור הוא עדיין שם, ואחרי תשובה הוא עובר לתשובה (``retireDocsExtract``). לחיצה
  //   בזמן ריצה נעצרת ב-``performDocsExtract``, לפי ``is-running``.
  // - הרוחב עובר לרוחב של התוכן החדש ב-``animateWidth``, כמו ``morph-popover`` של finesse, והתוכן מופיע בהדרגה.
  //   ``clip``: בהרחבה בחזרה התוכן הרחב כבר בפנים, והקופסה עוד צרה.
  // - בלחיצה הכפתור גם קופץ (``pressDocsExtract``). ``animateWidth`` מודד ב-``getBoundingClientRect``, שכולל את ה-``scale``
  //   של הקפיצה, ולכן היא מתחילה אחרי המדידה, ובחזרה היא מבוטלת לפניה.
  // - "מחלץ" מתחיל לזוז (``is-thinking``) כשהכיווץ נגמר. כיווץ שבוטל, כי החילוץ נגמר לפניו וההרחבה בחזרה החליפה
  //   אותו, לא מדליק אותו.
  function setDocsExtractRunning(button, running){
    const AU = window.AnimUtils;
    const press = docsExtractPresses.get(button);
    if (press) {
      press.cancel();
      docsExtractPresses.delete(button);
    }
    if (running) button.setAttribute('aria-disabled', 'true');
    else button.removeAttribute('aria-disabled');
    button.classList.toggle('is-running', running);
    setDocsExtractThinking(button, false);
    button.setAttribute('aria-busy', running ? 'true' : 'false');
    const swap = function(){ button.innerHTML = running ? DOCS_EXTRACT_RUNNING_HTML : DOCS_EXTRACT_IDLE_HTML; };
    if (!AU || !AU.animateWidth) {
      swap();
      if (running) setDocsExtractThinking(button, true);
      return;
    }
    const morph = AU.animateWidth(button, swap, Object.assign({ clip: true }, AU.MOTION.extractMorph));
    AU.play(button.children, [{ opacity: 0 }, { opacity: 1 }], AU.MOTION.extractMorphContent);
    if (!running) return;
    pressDocsExtract(AU, button);
    if (!morph) {
      setDocsExtractThinking(button, true);
      return;
    }
    morph.finished.then(function(){
      if (button.classList.contains('is-running')) setDocsExtractThinking(button, true);
    }, function(){
      // ``finished`` נדחה ב-``AbortError`` רק כשהכיווץ מבוטל (MDN, ``Animation.cancel()``), כלומר כשהכפתור כבר חזר
      // למצבו. אין כשל לדווח ואין מה להדליק.
    });
  }

  // הקפיצה בלחיצה, מ-``command-button`` של finesse, בערכים של ``MOTION.extractPress``: עלייה ל-``scale``, החזקה,
  // וירידה. הקפיץ הוא ה-``easing`` של העלייה ושל הירידה: ``easing`` על מסגרת חל על הקטע שמתחיל בה ועד המסגרת הבאה
  // (MDN, "Keyframe formats"), ובלי ``easing`` לאנימציה כולה ההחזקה באמצע נשארת קבועה.
  function pressDocsExtract(AU, button){
    const motion = AU.MOTION.extractPress;
    const up = motion.rise / motion.duration;
    const scaled = 'scale(' + motion.scale + ')';
    const played = AU.play([button], [
      { transform: 'scale(1)', easing: motion.easing },
      { transform: scaled, offset: up },
      { transform: scaled, offset: 1 - up, easing: motion.easing },
      { transform: 'scale(1)' }
    ], { duration: motion.duration });
    if (played.length) docsExtractPresses.set(button, played[0]);
  }

  async function performDocsExtract(button){
    const context = docsExtractContext;
    const option = docsOption();
    const extractUrl = option ? (option.dataset.extractUrl || '') : '';
    const bar = button.closest('[data-docs-extract-bar]');
    const box = bar ? bar.querySelector('[data-docs-extract-result]') : null;
    if (!context || !extractUrl || !box || button.classList.contains('is-running')) return;
    // החילוץ שייך לחיפוש שמוצג עכשיו. חיפוש חדש מקדם את ``searchSeq`` ומוריד את הכפתור, ותשובה שמגיעה אחריו
    // לא מוצגת.
    const seq = searchSeq;
    setDocsExtractRunning(button, true);
    box.hidden = true;
    box.innerHTML = '';
    let res;
    let data = null;
    try {
      res = await fetch(extractUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify({ query: context.query, section_ids: context.sectionIds }),
        signal: AbortSignal.timeout(DOCS_EXTRACT_DEADLINE_MS)
      });
      if (res.status === 401 || res.redirected) {
        if (seq === searchSeq) setDocsExtractRunning(button, false);
        window.location.href = '/login?next=' + encodeURIComponent(location.pathname + location.search + location.hash);
        return;
      }
      if ((res.headers.get('content-type') || '').includes('application/json')) {
        data = await res.json();
      }
    } catch (err) {
      if (seq !== searchSeq) return;
      console.warn('docs extract failed', err);
      // ``AbortSignal.timeout`` מבטל עם ``DOMException`` בשם ``TimeoutError``, כמו בחיפוש.
      showDocsExtractProblem(box, err && err.name === 'TimeoutError' ? 'timeout' : 'network', '');
      endDocsExtract(button, box, true);
      return;
    }
    // אחרי חיפוש חדש הכפתור והתיבה כבר לא בעמוד, ומה שנשאר לעשות שייך לחיפוש הקודם.
    if (seq !== searchSeq) return;
    if (!res.ok || !data || data.ok !== true || typeof data.found !== 'boolean') {
      const code = data && typeof data.error === 'string' ? data.error : 'http_' + res.status;
      const detail = data && typeof data.detail === 'string' ? data.detail : '';
      showDocsExtractProblem(box, code, detail);
      // ``retry`` נקבע בשרת (``NO_RETRY_CODES`` ב-``services/docs_extract_service.py``). רק ``false`` מפורש מוריד את
      // הכפתור: תשובה בלי השדה — ``admin_api_required``, או שרת ישן או פרוקסי שעונים בלי JSON — היא כשל שאולי יעבור.
      endDocsExtract(button, box, !(data && data.retry === false));
      return;
    }
    if (!data.found) {
      box.innerHTML = '<div class="alert alert-info" data-testid="docs-extract-not-found">' +
        'לא נמצא בסעיפים קטע שעונה על השאלה.' +
        (context.indexComplete ? '' : ' האינדקס לא מעודכן לפריסה האחרונה של האתר, וייתכן שחסרים בו סעיפים.') +
        '</div>';
      box.hidden = false;
      endDocsExtract(button, box, false);
      return;
    }
    // הקטע מוצג לפני שהכפתור יורד, כדי שהשורה של הכפתור תתקפל והתשובה תעלה למקומו. הרינדור של המארקדאון אחר כך.
    const quote = placeDocsExtractFound(box, data);
    endDocsExtract(button, box, false);
    const renderer = await loadMarkdownRenderer();
    if (seq !== searchSeq) return;
    const body = box.querySelector('[data-docs-extract-body]');
    if (body) await renderMarkdownInto(body, quote, 'docs-extract-', renderer);
  }

  // מה קורה לכפתור כשהחילוץ נגמר. אחרי "נמצא" ו"לא נמצא" — וגם אחרי כשל שניסיון חוזר לא יתקן — הכפתור יורד, והוא
  // חוזר רק עם החיפוש הבא (``renderDocsResults`` בונה אותו מחדש): הנצנוץ שלו מזמין ללחוץ, ולחיצה כאן רק הייתה מריצה
  // שוב את אותו חילוץ. אחרי כשל שאולי יעבור (``retry``) הכפתור חוזר למצבו, והנצנוץ איתו, כהזמנה לנסות שוב.
  function endDocsExtract(button, box, retry){
    if (retry) setDocsExtractRunning(button, false);
    else retireDocsExtract(button, box);
  }

  // הכפתור יורד מהמסך, והשורה שלו מתקפלת בקפיץ — התנועה של ``sidebar-collapse`` מ-finesse (``MOTION.extractCollapse``)
  // — כך שהתשובה שמתחתיה עולה למקומו ולא קופצת. הכפתור יוצא מהעמוד מיד (``animateHeight`` מריץ את ההוצאה בתוכה), והקיפול
  // הוא רק השורה שנשארת ריקה. השורה היא ההורה של הכפתור, ולא לפי מחלקה: ``docs-extract-actions`` היא גם השורה של
  // "פתח באתר התיעוד" בתוך התשובה. **פוקוס:** מי שהפעיל את הכפתור מהמקלדת נשאר עם הפוקוס על כפתור שכבר לא בעמוד, והדפדפן
  // היה מחזיר אותו לראש העמוד; לכן הוא עובר לתיבת התשובה (``tabindex="-1"`` ב-``docsExtractBarHtml``).
  function retireDocsExtract(button, box){
    const AU = window.AnimUtils;
    const row = button.parentElement;
    const hadFocus = document.activeElement === button;
    const press = docsExtractPresses.get(button);
    if (press) {
      press.cancel();
      docsExtractPresses.delete(button);
    }
    const leave = function(){ button.remove(); };
    if (row && AU && AU.animateHeight) {
      AU.animateHeight(row, leave, Object.assign({ clip: true }, AU.MOTION.extractCollapse));
    } else {
      leave();
    }
    if (hadFocus) box.focus();
  }

  function showDocsExtractProblem(box, code, detail){
    const message = DOCS_EXTRACT_PROBLEMS[code] || DOCS_SEARCH_PROBLEMS[code] || 'החילוץ נכשל.';
    box.innerHTML = '<div class="alert alert-warning" data-testid="docs-extract-problem">' +
      escapeHtml(message) + ' <code>' + escapeHtml(code) + '</code>' +
      (detail ? ' <span class="docs-extract-detail" dir="auto">' + escapeHtml(detail) + '</span>' : '') +
      '</div>';
    box.hidden = false;
  }

  // הקטע כמו שהמודל החזיר אותו, עם השביל, הכותרת והקישור של הסעיף שממנו הוא נלקח (אותו ``url`` של הכרטיס, כולל
  // הקפיצה לעדכון ביומן עדכונים). כאן רק השלד והתיבה הגלויה; המארקדאון מרונדר כמו סעיף בכרטיס ב-``performDocsExtract``,
  // שמקבל מכאן את הקטע.
  function placeDocsExtractFound(box, data){
    const section = data.section && typeof data.section === 'object' ? data.section : {};
    const quote = typeof data.quote === 'string' ? data.quote : '';
    const heading = docsHeading(section);
    box.innerHTML =
      '<div class="docs-extract-found" data-testid="docs-extract-found">' +
        '<div class="docs-result-heading">' +
          (heading.path.length ? '<div class="docs-result-trail">' + heading.path.map(escapeHtml).join(' ← ') + '</div>' : '') +
          '<div class="docs-result-title">' + escapeHtml(heading.title) + '</div>' +
        '</div>' +
        '<div class="markdown-preview-container docs-extract-surface">' +
          '<div class="markdown-preview-content markdown-body" data-docs-extract-body></div>' +
        '</div>' +
        '<div class="docs-extract-actions">' + docsSiteLinkHtml(docsSiteUrl(section.url)) + '</div>' +
      '</div>';
    box.hidden = false;
    return quote;
  }

  function getSelectedLanguages(){
    // תמיכה ב־UI חדש: תפריט קטן שנפתח עם צ'קבוקסים
    const dropdown = document.getElementById('languageFilterDropdown');
    if (dropdown) {
      const checked = dropdown.querySelectorAll('input.lang-checkbox:checked');
      if (checked && checked.length) {
        return Array.from(checked).map(cb => cb.value);
      }
    }
    // תאימות לאחור: select#filterLanguages
    const sel = $('filterLanguages');
    if (!sel) return [];
    return Array.from(sel.selectedOptions || []).map(o => o.value);
  }

  // ``context.languagesFiltered`` — האם החיפוש הזה נשלח עם סינון שפה (``payload.filters``). ``context.seq`` — המספר של
  // החיפוש (``searchSeq``): הקטעים המרונדרים נבנים אחרי ההמתנה לרינדור, ונעצרים כשחיפוש חדש כבר התחיל.
  function displayResults(data, context){
    context = context || {};
    const container = $('searchResultsContainer');
    const info = $('searchInfo');
    const results = $('searchResults');
    const pagination = $('searchPagination');
    if (!container || !info || !results || !pagination) return;

    info.innerHTML = '<div class="alert alert-info">נמצאו <strong>' + (data.total_results||0) + '</strong> תוצאות עבור "' + escapeHtml(data.query||'') + '" (מציג ' + (data.results?.length||0) + ')</div>';
    renderCommandShortcuts(data.query || currentSearchQuery || '');

    // ``innerHTML`` שלמטה מחליף את מה שהיה כאן, וההצעה של החיפוש הקודם יורדת איתו.
    wordsSearchOfferBox = null;
    let cards = null;
    if (!data.results || data.results.length === 0){
      results.innerHTML = '<p class="text-muted">לא נמצאו תוצאות</p>';
      if (data.words_search_suggested) {
        wordsSearchOfferBox = wordsSearchOffer(data.query || '', Boolean(context.languagesFiltered));
        results.appendChild(wordsSearchOfferBox);
      }
    } else {
      const cardsHtml = data.results.map(renderCard).join('');
      results.innerHTML = '<div class="results-container"><div class="global-search-results stagger-feed" role="list">' + cardsHtml + '</div></div>';
      // השם נכנס אחרי השלד, דרך ``FileName.fill`` (``utils/file-name.js``) — לא כמחרוזת ב-``innerHTML``. כך שם עברי
      // שנגמר בחלק לטיני מוצג עם הסיומת בקצה השמאלי, וכל שם מבודד מהכרטיס, שהוא ``direction: ltr``
      // (``global_search.css``) — בלי הבידוד גם ``ערכות.md`` יצא שם עם הסיומת מימין. כרטיס אחד לכל תוצאה, באותו סדר.
      cards = results.querySelectorAll('.search-result-card');
      data.results.forEach(function (r, i) {
        const nameLink = cards[i] ? cards[i].querySelector('.file-name') : null;
        if (nameLink) window.FileName.fill(nameLink, r.file_name || '');
      });
    }

    renderPagination(pagination, data);
    container.style.display = 'block';
    // **הקטעים נכנסים רק אחרי שהמכל גלוי.** קטע של מקור ממולא מיד, ונמדד מיד: הקיפול (``settleClip``) משווה
    // ``scrollHeight`` ל-``clientHeight``, והסימון בוחר את ההתאמה שמצוירת (``TextHighlight.isRendered``). במכל
    // ``display: none`` — בחיפוש הראשון, ואחרי ניקוי — שניהם אפס ושום התאמה אינה מצוירת: הקטע היה נפתח כולו, בלי
    // הצללה ובלי גלילה אל ההתאמה.
    if (cards) {
      fillExcerpts(cards, data.results, context.seq).catch(function(err){ console.error('search excerpts failed', err); });
    }
    container.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  // ── הקטע בכרטיס של קובץ ────────────────────────────────────────────────────────────────────────

  // ``excerpt`` מהשרת (``Excerpt.to_json`` ב-``services/search_excerpt.py``), או ``null`` כשהצורה לא מוכרת. השרת מחליט
  // אם הקובץ הוא Markdown (``kind``), ולא הדפדפן.
  function excerptOf(r){
    const ex = r && r.excerpt;
    if (!ex || typeof ex !== 'object' || typeof ex.text !== 'string') return null;
    if (ex.kind !== 'markdown' && ex.kind !== 'code') return null;
    return ex;
  }

  // מה לסמן ואיך — ``Mark`` מהשרת. ``words``: כל מונח כמילה שלמה, כמו ש"טקסט" מצא (``SearchTerms``); ``literal``: כל
  // מופע, כמו "תוכן". בלי מודול המילים, ``words`` מסמן כמו ``literal`` — עדיף מילה מסומנת גם בתוך מילה אחרת על פני
  // אף סימון — ונכתבת אזהרה.
  function markOptions(mark){
    const terms = mark && Array.isArray(mark.terms) ? mark.terms.filter(function(t){ return typeof t === 'string' && t; }) : [];
    const opts = { className: 'global-search-highlight' };
    if (mark && mark.mode === 'words') {
      if (window.SearchTerms) opts.accept = window.SearchTerms.wholeWordAcceptor();
      else console.warn('global_search: utils/search-terms.js did not load; words are marked inside other words too');
    }
    return { terms: (mark && (mark.mode === 'words' || mark.mode === 'literal')) ? terms : [], opts: opts };
  }

  // מסמן את ההתאמות שמתחת ל-``root``, ומחזיר אותן (העטיפה הראשונה של כל אחת). הראשונה שמצוירת מקבלת
  // ``data-excerpt-hit`` — אליה החלון המכווץ זז (``placeClipAtHit``). בלי ``TextHighlight`` אין סימון, וזה נכתב.
  function markHits(root, mark){
    const plan = markOptions(mark);
    if (!plan.terms.length) return [];
    if (!window.TextHighlight) {
      console.warn('global_search: utils/text-highlight.js did not load; matches are not marked');
      return [];
    }
    const heads = window.TextHighlight.highlightWithin(root, plan.terms, plan.opts);
    const shown = heads.find(function(h){ return window.TextHighlight.isRendered(h); });
    if (shown) shown.setAttribute('data-excerpt-hit', '');
    return heads;
  }

  // התאמה בתוך ``::: details`` סגור קיימת בעמוד ואינה נראית: הבלוק נפתח, ולא עוברים למקור.
  function openAround(hit){
    for (let el = hit.closest('details'); el; el = el.parentElement && el.parentElement.closest('details')) {
      el.open = true;
    }
  }

  // המקור של קטע בשורות שלמות, בתוך ``body``, עם ההתאמות מסומנות. ההגדרות של קישורים שנוספו לרינדור אינן כאן.
  // ``note`` — הודעה שאומרת למה מוצג המקור, כשהרינדור לא זמין (``RENDER_UNAVAILABLE_NOTE``). היא נכנסת לשורה של
  // הכרטיס שמעל המשטח (``[data-excerpt-note]``), מחוץ לחלון המכווץ: בתוך החלון היא הייתה בראש הגוף, והחלון — שנגלל
  // אל ההתאמה (``placeClipAtHit``) — היה מסתיר אותה.
  function showExcerptSource(body, excerpt, note){
    const pre = document.createElement('pre');
    pre.className = 'rendered-source';
    pre.setAttribute('dir', 'auto');
    pre.setAttribute('data-excerpt-source', '');
    pre.textContent = excerpt.text;
    body.replaceChildren(pre);
    if (note) {
      const card = body.closest('.search-result-card');
      const slot = card ? card.querySelector('[data-excerpt-note]') : null;
      if (slot) {
        slot.textContent = note;
        slot.hidden = false;
      } else {
        console.warn('global_search: no [data-excerpt-note] in the card; the source is shown without its note');
      }
    }
    markHits(pre, excerpt.mark);
  }

  // קישור לעוגן בתוך המסמך שהיעד שלו אינו בקטע היה משנה את הכתובת של עמוד הקבצים. הוא מוביל למסמך עצמו —
  // ``/md/<מזהה הקובץ>`` עם העוגן — ונפתח בלשונית חדשה, כמו כל קישור לעמוד (``md-link-target-plugin.js``). עוגן
  // שהיעד שלו בקטע כבר קיבל את הקידומת של הכרטיס (``scopeIds``) ונשאר בעמוד.
  function routeOuterAnchors(body, fileId){
    body.querySelectorAll('a[href^="#"]').forEach(function(a){
      const target = a.getAttribute('href').slice(1);
      if (!target || body.querySelector('[id="' + CSS.escape(target) + '"]')) return;
      a.setAttribute('href', '/md/' + encodeURIComponent(fileId) + '#' + target);
      a.setAttribute('target', '_blank');
      a.setAttribute('rel', 'noopener noreferrer');
    });
  }

  // הכותרת של הסעיף, בלי סימני Markdown: היא מרונדרת כמו כותרת במסמך — כולל עוגן מפורש (``<a id>``) שהרינדור מסיר —
  // ונלקח ממנה הטקסט, בלי סמל הקישור (``header-anchor``, ``markdown-it-anchor``). בלי הרינדור — כמו שהיא במקור.
  async function headingText(renderer, raw){
    if (!renderer) return raw;
    try {
      const rendered = await renderer.renderWithAnchors('# ' + raw);
      const box = document.createElement('div');
      box.innerHTML = rendered.html;
      const heading = box.querySelector('h1');
      if (!heading) return raw;
      heading.querySelectorAll('.header-anchor').forEach(function(a){ a.remove(); });
      return heading.textContent.trim() || raw;
    } catch (err) {
      console.warn('excerpt heading render failed', err);
      return raw;
    }
  }

  // ממלא את הקטעים בכרטיסים. כרטיס קוד ומקור — מיד. כרטיס מרונדר — אחרי שהרינדור נטען, בחיפוש הראשון שמחזיר
  // תוצאה כזו, כרטיס אחרי כרטיס. אחרי כל המתנה נבדק ``searchSeq``: חיפוש חדש מחליף את הכרטיסים, והקטעים הישנים לא
  // נכתבים לתוכם. הסדר: רינדור ו-``enhance`` (הדגשת התחביר ו-Mermaid מחליפים את התוכן), סימון, ורק אז הבדיקה אם
  // ההתאמה נראית: בתוך ``details`` סגור — הבלוק נפתח; ואם היא לא נמצאה בעמוד בכלל — למשל בכתובת של קישור, בהגדרת
  // קישור, בקוד של תרשים — מוצג המקור. כשהרינדור לא זמין, מוצג המקור עם ההודעה — מסומן, והחלון זז אל ההתאמה, כמו
  // בכל קטע של מקור. נקרא רק כשהמכל גלוי (``displayResults``).
  async function fillExcerpts(cards, items, seq){
    const pending = [];
    items.forEach(function(r, i){
      const card = cards[i];
      const ex = excerptOf(r);
      if (!card || !ex) return;
      if (ex.kind === 'code') {
        const code = card.querySelector('[data-excerpt-code]');
        if (code) { code.textContent = ex.text; markHits(code, ex.mark); }
        return;
      }
      const body = card.querySelector('[data-rendered-body]');
      if (!body) return;
      if (!ex.render) {
        showExcerptSource(body, ex);
        watchClip(body);
        return;
      }
      pending.push({ card: card, body: body, r: r, ex: ex, index: i });
    });
    if (!pending.length) return;
    const renderer = await loadMarkdownRenderer();
    if (seq !== searchSeq) return;
    for (const item of pending) {
      const ex = item.ex;
      if (ex.heading) {
        const text = await headingText(renderer, ex.heading);
        if (seq !== searchSeq) return;
        const slot = item.card.querySelector('[data-excerpt-heading]');
        if (slot) { slot.textContent = text; slot.hidden = false; }
      }
      const markdown = ex.definitions ? ex.text + '\n\n' + ex.definitions : ex.text;
      const rendered = await renderMarkdownInto(item.body, markdown, 'file-result-' + item.index + '-', renderer);
      if (seq !== searchSeq) return;
      if (!rendered) {
        showExcerptSource(item.body, ex, RENDER_UNAVAILABLE_NOTE);
      } else {
        routeOuterAnchors(item.body, item.r.file_id || '');
        let heads = markHits(item.body, ex.mark);
        if (heads.length && !item.body.querySelector('[data-excerpt-hit]')) {
          openAround(heads[0]);
          heads = markHits(item.body, ex.mark);
        }
        if (!heads.length && markOptions(ex.mark).terms.length) showExcerptSource(item.body, ex);
      }
      watchClip(item.body);
    }
  }

  // "תוכן" לא מצא את המחרוזת המדויקת, ו"טקסט" יחפש כל מילה בנפרד. השרת אומר מתי זה יחפש משהו אחר
  // (``words_search_suggested`` בתשובה, לפי ``words_search_differs`` ב-``search_engine.py``), ולכן אין כאן
  // פירוק משלו של השאילתה למילים. הכפתור מריץ כ"טקסט", מהעמוד הראשון, את ``query`` — השאילתה שההצעה
  // נבנתה עליה — ולכן ההצעה יורדת ברגע שהשדה משתנה (``dropWordsSearchOffer``). עם סינון שפה, "לא נמצאה"
  // נכון רק לשפות שנבחרו, וכך ההודעה אומרת; "טקסט" ירוץ עם אותו סינון.
  function wordsSearchOffer(query, languagesFiltered){
    const box = document.createElement('div');
    const text = document.createElement('p');
    text.className = 'text-muted';
    text.textContent = (languagesFiltered
      ? 'המחרוזת המדויקת לא נמצאה בשפות שנבחרו.'
      : 'המחרוזת המדויקת לא נמצאה.') + ' אפשר לחפש כל מילה בנפרד.';
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn btn-secondary btn-sm';
    btn.textContent = 'חפש כל מילה בנפרד';
    btn.addEventListener('click', function(){
      const input = $('globalSearchInput');
      // ביטוח למה שמשנה את השדה בלי ``input`` — כמו כפתור הניקוי: החיפוש קורא מהשדה, וכאן הוא חייב להיות
      // השאילתה שההצעה מתארת.
      if (!input || (input.value || '').trim() !== query) {
        dropWordsSearchOffer();
        return;
      }
      // לחיצה אחת, חיפוש אחד: הכפתור נשאר על המסך עד שהתשובה מחליפה את התוצאות.
      btn.disabled = true;
      const select = $('searchType');
      if (select) select.value = 'text';
      // שינוי ``value`` בקוד אינו שולח ``change``, ולכן הסינון מוחזר כאן במפורש — כמו ב-``clearSearch``.
      syncFiltersWithSearchType();
      performGlobalSearch(1);
    });
    box.append(text, btn);
    return box;
  }

  function dropWordsSearchOffer(){
    if (wordsSearchOfferBox) wordsSearchOfferBox.remove();
    wordsSearchOfferBox = null;
  }

  // הכרטיס של קובץ: הראש (שם הקובץ, השפה) והתחתית (ציון, גודל, תאריך) משותפים, ובאמצע הקטע — תצוגת קוד, או
  // תצוגה מרונדרת כשהשרת אומר שהקובץ הוא Markdown. התוכן עצמו נכנס אחרי ה-``innerHTML`` (``fillExcerpts``). תוצאה
  // בלי קטע — קובץ ריק, או "חיפוש חכם" שהתוכן שלו לא נקרא מהמסד (``api_semantic_search``) — מקבלת שורה שאומרת את
  // זה, ולא תיבת קוד ריקה. מימין לשמאל: בכרטיס, שהוא ``direction: ltr``, הנקודה שבסוף המשפט הייתה עוברת לצד ימין.
  function renderCard(r) {
    const ex = excerptOf(r);
    const icon = fileIcon(r.language || '');
    const badgeMeta = languageBadgeMeta(r.language, r.file_name);
    const badgeHtml = '<span class="global-search-lang-badge badge ' + badgeMeta.className + '" title="שפת הקובץ">' + escapeHtml(badgeMeta.label.toUpperCase()) + '</span>';
    const scoreValue = typeof r.score === 'number' ? r.score.toFixed(2) : '—';
    const sizeValue = humanSize(r.size || 0);
    const updatedValue = formatDate(r.updated_at) || '—';

    return (
      '<article class="search-result-card glass-card' + (ex && ex.kind === 'markdown' ? ' search-result-card--rendered' : '') +
        '" role="listitem" data-testid="file-result">' +
        '<div class="result-card-header">' +
          '<div class="file-info">' +
            '<span class="file-icon" aria-hidden="true">' + icon + '</span>' +
            // השם עצמו נכנס אחרי ה-``innerHTML``, ב-``displayResults``. הקישור — לתצוגה המרונדרת (``/md/``) כשהשרת
            // אומר שהקובץ הוא Markdown (``ex.kind``), ואחרת לתצוגת הקוד. תוצאה בלי קטע לא נושאת את ההכרעה, ולכן
            // נפתחת בתצוגת הקוד גם כשהיא Markdown — מתוך שם יש כפתור לתצוגה המרונדרת.
            '<a href="' + (ex && ex.kind === 'markdown' ? '/md/' : '/file/') + encodeURIComponent(r.file_id || '') +
              '" target="_blank" class="file-name" title="' + escapeHtml(r.file_name || '') + '"></a>' +
          '</div>' +
          badgeHtml +
        '</div>' +
        (!ex
          ? '<p class="rendered-note" dir="rtl" data-excerpt-none>אין קטע להצגה.</p>'
          : ex.kind === 'markdown'
          ? '<div class="excerpt-heading" data-excerpt-heading hidden></div>' +
            '<p class="rendered-note" dir="rtl" data-excerpt-note hidden></p>' +
            renderedSurfaceHtml('') +
            '<div class="excerpt-actions">' + expandButtonHtml('הצג הכל', 'כווץ') + '</div>'
          : '<div class="result-card-snippet">' +
              '<pre class="mb-0" dir="ltr"><code data-excerpt-code></code></pre>' +
            '</div>') +
        '<div class="result-card-footer">' +
          '<div class="meta-item">' + META_ICONS.score + '<span>ציון: ' + scoreValue + '</span></div>' +
          '<div class="meta-item">' + META_ICONS.size + '<span>' + escapeHtml(sizeValue) + '</span></div>' +
          '<div class="meta-item">' + META_ICONS.time + '<span>' + escapeHtml(updatedValue) + '</span></div>' +
        '</div>' +
      '</article>'
    );
  }

  function renderPagination(container, data){
    const total = Math.max(0, parseInt(data.total_results || 0, 10));
    const per = Math.max(1, parseInt(data.per_page || 20, 10));
    const page = Math.max(1, parseInt(data.page || 1, 10));
    const pages = Math.max(1, Math.ceil(total / per));
    if (pages <= 1){ container.innerHTML=''; return; }
    let html = '<nav><ul class="pagination justify-content-center">';
    html += '<li class="page-item ' + (page===1?'disabled':'') + '"><a class="page-link" href="#" onclick="performGlobalSearch(' + (page-1) + ');return false;"><i class="fas fa-chevron-right"></i></a></li>';
    const start = Math.max(1, page-2), end = Math.min(pages, page+2);
    for (let i=start;i<=end;i++){
      html += '<li class="page-item ' + (i===page?'active':'') + '"><a class="page-link" href="#" onclick="performGlobalSearch(' + i + ');return false;">' + i + '</a></li>';
    }
    html += '<li class="page-item ' + (page===pages?'disabled':'') + '"><a class="page-link" href="#" onclick="performGlobalSearch(' + (page+1) + ');return false;"><i class="fas fa-chevron-left"></i></a></li>';
    html += '</ul></nav>';
    container.innerHTML = html;
  }

  async function fetchSuggestions(q){
    try{
      const res = await fetch('/api/search/suggestions?q=' + encodeURIComponent(q), {
        headers: { 'Accept': 'application/json' },
        credentials: 'same-origin'
      });

      if (res.status === 401 || res.redirected) {
        window.location.href = '/login?next=' + encodeURIComponent(location.pathname + location.search + location.hash);
        return;
      }

      const contentType = res.headers.get('content-type') || '';
      if (!contentType.includes('application/json')) { hideSuggestions(); return; }

      const data = await res.json();
      if (data && data.suggestions && data.suggestions.length){
        showSuggestions(data.suggestions);
      } else hideSuggestions();
    } catch (e){ hideSuggestions(); }
  }

  function showSuggestions(items){
    const box = $('searchSuggestions');
    const input = $('globalSearchInput');
    if (!box || !input) return;
    while (box.firstChild) box.removeChild(box.firstChild);
    items.forEach(function(s){
      const a = document.createElement('a');
      a.href = '#';
      // מחלקה של הפרויקט, לא של Bootstrap: הוובאפ אינו טוען את ה-CSS של
      // Bootstrap, ולכן list-group-item לא עיצב כאן דבר וההצעות נדבקו זו לזו.
      a.className = 'search-suggestion';
      a.setAttribute('role', 'option');
      // הצעה יכולה להיות שם קובץ (``search_engine.py``, ``get_user_filenames``) — ``FileName.fill`` מציג אותו עם הסיומת
      // בקצה השמאלי, וכל הצעה אחרת מבודדת בכיוון שלה. הטקסט עצמו לא משתנה.
      window.FileName.fill(a, String(s || ''));
      a.addEventListener('click', function(e){
        e.preventDefault();
        input.value = String(s || '');
        hideSuggestions();
        performGlobalSearch();
      });
      box.appendChild(a);
    });
    box.hidden = false;
  }
  function hideSuggestions(){ const box = $('searchSuggestions'); if (box) box.hidden = true; }

  // אייקון השפה מגיע מ-window.langIcon (base.html) — מקור אמת אחד לכל האפליקציה
  function fileIcon(lang){
    const sizes = (window.LANG_ICON_DATA && window.LANG_ICON_DATA.sizes) || {};
    return window.langIcon ? window.langIcon(lang, sizes.search || 28) : '';
  }

  function languageBadgeMeta(lang, fileName){
    const normalized = String(lang || '').trim().toLowerCase();
    const extension = getFileExtension(fileName);
    if (normalized === 'text' && MARKDOWN_EXTENSIONS.has(extension)) {
      return LANGUAGE_BADGE_MAP.markdown;
    }
    const direct = normalized ? LANGUAGE_BADGE_MAP[normalized] : null;
    if (direct) return direct;
    if (extension && LANGUAGE_BADGE_MAP[extension]) {
      return LANGUAGE_BADGE_MAP[extension];
    }
    return { className: 'lang-unknown', label: lang ? String(lang) : 'לא ידוע' };
  }

  function getFileExtension(name){
    if (!name || typeof name !== 'string') return '';
    const lastDot = name.lastIndexOf('.');
    if (lastDot === -1) return '';
    return name.slice(lastDot + 1).toLowerCase();
  }
  // הכלל ב-``utils/size-format.js``. המימוש הקודם נעצר ב-MB, ולכן קובץ של
  // 2 ג'יגה הוצג כ-"2048 MB".
  function humanSize(bytes){ return window.SizeFormat.formatFileSize(bytes); }
  function formatDate(s){ try{ const d=new Date(s); return d.toLocaleString('he-IL'); }catch(e){ return ''; } }
  // מקודד גם מרכאות: הפונקציה בונה גם ערכי מאפיינים — ``title`` של שם הקובץ בכרטיס, ``href`` ו-``data-command-copy`` —
  // ושם קובץ עם ``"`` היה יוצא מהמאפיין, וכל מה שאחריו היה נקרא כמאפיינים חדשים. בטקסט — אותה תצוגה.
  function escapeHtml(t){
    return String(t||'').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  async function ensureCommandCatalog(){
    if (shortcutCatalog) return shortcutCatalog;
    if (shortcutCatalogPromise) return shortcutCatalogPromise;
    shortcutCatalogPromise = fetch('/static/data/commands.json', {
      headers: { 'Accept': 'application/json' },
      cache: 'no-store',
      credentials: 'same-origin'
    })
      .then(res => {
        if (!res.ok) throw new Error('failed to load commands catalog');
        return res.json();
      })
      .then(list => {
        if (!Array.isArray(list)) return [];
        shortcutCatalog = list
          .filter(item => item && item.name && item.type)
          .map(normalizeCommandRecord);
        return shortcutCatalog;
      })
      .catch(err => {
        try { console.warn('command shortcuts load failed', err); } catch(_) {}
        shortcutCatalog = [];
        return shortcutCatalog;
      });
    return shortcutCatalogPromise;
  }

  function normalizeCommandRecord(raw){
    const name = String(raw.name || '').trim();
    const type = String(raw.type || '').trim().toLowerCase();
    const description = String(raw.description || '').trim();
    const docLink = String(raw.doc_link || raw.docLink || '').trim();
    const args = Array.isArray(raw.arguments) ? raw.arguments.map(a => String(a || '').trim()).filter(Boolean) : [];
    return {
      name,
      type,
      description,
      doc_link: docLink,
      arguments: args,
      _nameLower: name.toLowerCase(),
      _descriptionLower: description.toLowerCase()
    };
  }

  function renderCommandShortcuts(query){
    const wrapper = $('commandShortcuts');
    if (!wrapper) return;
    const trimmed = String(query || '').trim();
    lastShortcutQuery = trimmed;
    if (!trimmed){
      wrapper.innerHTML = '';
      wrapper.style.display = 'none';
      return;
    }
    ensureCommandCatalog().then(() => {
      if (lastShortcutQuery !== trimmed) return;
      const matches = rankCommandShortcuts(trimmed);
      if (!matches.length){
        wrapper.innerHTML = '';
        wrapper.style.display = 'none';
        return;
      }
      wrapper.innerHTML = matches.map(renderShortcutCard).join('');
      wrapper.style.display = 'grid';
    }).catch(() => {
      if (lastShortcutQuery === trimmed){
        wrapper.innerHTML = '';
        wrapper.style.display = 'none';
      }
    });
  }

  function rankCommandShortcuts(query){
    if (!shortcutCatalog || !shortcutCatalog.length) return [];
    const lowered = String(query || '').trim().toLowerCase();
    if (!lowered) return [];
    const tokens = lowered.split(/\s+/).filter(Boolean);
    const hints = {
      preferChatOps: query.trim().startsWith('/'),
      preferCli: query.trim().startsWith('./') || query.includes('.sh'),
      preferPlaybook: lowered.includes('playbook') || lowered.includes('runbook')
    };
    return shortcutCatalog
      .map(cmd => ({ cmd, score: scoreCommandMatch(cmd, lowered, tokens, hints) }))
      .filter(item => item.score > 0)
      .sort((a, b) => b.score - a.score)
      .slice(0, 3)
      .map(item => item.cmd);
  }

  function scoreCommandMatch(cmd, loweredQuery, tokens, hints){
    if (!loweredQuery) return 0;
    let score = 0;
    let matched = false;

    if (cmd._nameLower === loweredQuery) { score += 40; matched = true; }
    else if (cmd._nameLower.startsWith(loweredQuery)) { score += 25; matched = true; }
    else if (cmd._nameLower.includes(loweredQuery)) { score += 15; matched = true; }

    if (cmd._descriptionLower.includes(loweredQuery)) { score += 6; matched = true; }

    tokens.forEach(token => {
      if (!token) return;
      if (cmd._nameLower.includes(token)) { score += 6; matched = true; }
      else if (cmd._descriptionLower.includes(token)) { score += 2; matched = true; }
    });

    if (!matched) return 0;

    if (hints.preferChatOps && cmd.type === 'chatops') score += 4;
    if (hints.preferCli && cmd.type === 'cli') score += 4;
    if (hints.preferPlaybook && cmd.type === 'playbook') score += 4;
    if (cmd.type === 'chatops' && cmd.name.startsWith('/')) score += 2;
    if (cmd.type === 'cli' && cmd.name.startsWith('./')) score += 2;
    return score;
  }

  function renderShortcutCard(cmd){
    const meta = commandTypeMeta(cmd.type);
    return (
      '<div class="command-shortcut-card glass-card">' +
        '<div class="shortcut-topline">' +
          '<span class="shortcut-type badge badge-secondary">' + meta.icon + ' ' + meta.label + '</span>' +
        '</div>' +
        '<div class="shortcut-name">' + escapeHtml(cmd.name) + '</div>' +
        '<p class="shortcut-description">' + escapeHtml(cmd.description || '') + '</p>' +
        (cmd.arguments && cmd.arguments.length
          ? '<div class="shortcut-arguments"><span class="shortcut-arguments-label">ארגומנטים:</span> ' +
            cmd.arguments.map(a => '<code>' + escapeHtml(a) + '</code>').join(' ') +
            '</div>'
          : '') +
        '<div class="shortcut-actions">' +
          '<button type="button" class="btn btn-secondary btn-icon" data-command-copy="' + escapeHtml(cmd.name) + '">' +
            '<i class="fas fa-copy"></i><span class="btn-text"> העתק</span>' +
          '</button>' +
          (cmd.doc_link
            ? '<a class="btn btn-primary btn-icon" href="' + escapeHtml(cmd.doc_link) + '" target="_blank" rel="noopener">' +
                '<i class="fas fa-book-open"></i><span class="btn-text"> פתח תיעוד</span>' +
              '</a>'
            : '') +
        '</div>' +
      '</div>'
    );
  }

  function commandTypeMeta(type){
    const t = String(type || '').toLowerCase();
    const map = {
      chatops: { label: 'ChatOps', icon: '🤖' },
      cli: { label: 'CLI', icon: '💻' },
      playbook: { label: 'Playbook', icon: '📘' }
    };
    return map[t] || { label: 'Command', icon: '⚡' };
  }

  // משותף לכפתור ההעתקה של קיצורי הפקודות ול"העתק כמארקדאון" בכרטיסי התיעוד. רק ההודעה בכשל שונה.
  async function copyToClipboard(text, btn, failureMessage){
    const value = String(text || '').trim();
    if (!value) return;
    const previous = btn ? btn.innerHTML : '';
    try {
      if (navigator.clipboard && navigator.clipboard.writeText){
        await navigator.clipboard.writeText(value);
      } else {
        fallbackCopy(value);
      }
      showCopyFeedback(btn, previous);
    } catch (err){
      try {
        fallbackCopy(value);
        showCopyFeedback(btn, previous);
      } catch (copyErr){
        alert(failureMessage);
      }
    }
  }

  function fallbackCopy(text){
    const textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.setAttribute('readonly', '');
    textarea.style.position = 'fixed';
    textarea.style.opacity = '0';
    document.body.appendChild(textarea);
    textarea.focus();
    textarea.select();
    let success = false;
    try {
      success = document.execCommand('copy');
    } catch (err){
      throw err || new Error('document.execCommand(copy) failed');
    } finally {
      document.body.removeChild(textarea);
    }
    if (!success){
      throw new Error('document.execCommand(copy) returned false');
    }
  }

  function showCopyFeedback(btn, originalHtml){
    if (!btn) return;
    const previous = originalHtml || btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = '<i class="fas fa-check"></i><span class="btn-text"> הועתק</span>';
    setTimeout(function(){
      btn.disabled = false;
      btn.innerHTML = previous;
    }, 1600);
  }
})();
