(function () {
  // העזרים המשותפים: webapp/static/js/utils/editor-page-utils.js, שנטען לפני הקובץ הזה.
  const {
    waitFor, debounce, formatTime, setEditorContent, formFields, collectFormState, hasFormContent, storageAvailable,
  } = window.EditorPageUtils;

  document.addEventListener('DOMContentLoaded', async () => {
    const form = document.getElementById('uploadForm');
    if (!form) {
      return;
    }

    // השדות והקריאה שלהם — מ-``EditorPageUtils``, המקור המשותף לטיוטה בשני העמודים ולהודעה "אין חיבור לשרת".
    const fields = formFields();
    const fileNameInput = fields.fileName;
    const descriptionInput = fields.description;
    const tagsInput = fields.tags;
    const languageSelect = fields.language;
    const codeTextarea = fields.code;
    const sourceUrlInput = fields.sourceUrl;
    const sourceUrlTouched = document.getElementById('sourceUrlTouched');

    // --- טיוטה מקומית (Upload בלבד) ---
    const statusEl = document.getElementById('draftSaveStatus');
    const clearBtn = document.getElementById('clearDraftBtn');
    const storageKey = 'uploadDraft.v1';

    const supportsStorage = storageAvailable();

    if (!supportsStorage) {
      if (statusEl) statusEl.textContent = 'שמירה מקומית לא נתמכת בדפדפן';
      if (clearBtn) clearBtn.disabled = true;
      return;
    }

    const uploadSucceeded = form.getAttribute('data-upload-success') === '1';
    const shouldResetDraft = form.getAttribute('data-reset-draft') === '1';
    if (uploadSucceeded || shouldResetDraft) {
      removeDraft(true);
    }

    const fileFormManager = await waitFor(() => window.fileFormManager, { timeoutMs: 2500, intervalMs: 100 });

    const initialState = collectState();
    let lastSnapshot = JSON.stringify(initialState);

    const hasPrefill = hasFormContent(initialState);

    const existingDraft = loadDraft();
    toggleClearButton(!existingDraft);
    if (existingDraft && !hasPrefill) {
      applyDraft(existingDraft);
      lastSnapshot = JSON.stringify(collectState());
      updateStatus(existingDraft.savedAt);
    } else if (existingDraft && existingDraft.savedAt) {
      updateStatus(existingDraft.savedAt);
    } else {
      updateStatus(null);
    }

    const debouncedSave = debounce(saveDraft, 800);
    const intervalId = setInterval(saveDraft, 30000);

    const observedInputs = [
      fileNameInput,
      descriptionInput,
      tagsInput,
      sourceUrlInput,
      languageSelect,
      (window.editorManager && window.editorManager.textarea) || codeTextarea,
    ].filter(Boolean);

    observedInputs.forEach((el) => {
      const eventName = el === languageSelect ? 'change' : 'input';
      el.addEventListener(eventName, debouncedSave);
    });

    window.addEventListener('beforeunload', () => {
      saveDraft();
      clearInterval(intervalId);
    });

    if (clearBtn) {
      clearBtn.addEventListener('click', () => {
        const confirmed = window.confirm('למחוק את הטיוטה המקומית ולהתחיל מחדש?');
        if (!confirmed) {
          return;
        }
        removeDraft(true);
        resetFormFields();
        lastSnapshot = JSON.stringify(collectState());
      });
    }

    function collectState() {
      return collectFormState(fields);
    }

    function saveDraft() {
      const state = collectState();
      const snapshot = JSON.stringify(state);
      if (snapshot === lastSnapshot) {
        return;
      }
      if (!hasFormContent(state)) {
        removeDraft(true);
        lastSnapshot = snapshot;
        return;
      }
      const payload = { ...state, savedAt: Date.now() };
      try {
        localStorage.setItem(storageKey, JSON.stringify(payload));
        lastSnapshot = snapshot;
        updateStatus(payload.savedAt);
        toggleClearButton(false);
      } catch (err) {
        // eslint-disable-next-line no-console
        console.warn('[upload] failed to persist draft', err);
      }
    }

    function loadDraft() {
      try {
        const raw = localStorage.getItem(storageKey);
        if (!raw) return null;
        return JSON.parse(raw);
      } catch (err) {
        // eslint-disable-next-line no-console
        console.warn('[upload] failed to load draft', err);
        return null;
      }
    }

    function removeDraft(setStatus) {
      try {
        localStorage.removeItem(storageKey);
      } catch (err) {
        // eslint-disable-next-line no-console
        console.warn('[upload] failed to remove draft', err);
      }
      if (setStatus) {
        updateStatus(null);
      }
      toggleClearButton(true);
    }

    function applyDraft(draft) {
      if (!draft) return;
      if (fileNameInput && typeof draft.fileName === 'string') {
        fileNameInput.value = draft.fileName;
      }
      if (descriptionInput && typeof draft.description === 'string') {
        descriptionInput.value = draft.description;
        // המונה של התיבה (``utils/description-field.js``) מתעדכן ב-``input``.
        descriptionInput.dispatchEvent(new Event('input', { bubbles: true }));
      }
      if (tagsInput && typeof draft.tags === 'string') {
        tagsInput.value = draft.tags;
      }
      if (typeof draft.language === 'string' && languageSelect) {
        const optionExists = !!Array.from(languageSelect.options || []).find((opt) => opt.value === draft.language);
        if (optionExists) {
          languageSelect.value = draft.language;
          languageSelect.dispatchEvent(new Event('change'));
        }
      }
      if (typeof draft.code === 'string') {
        setEditorContent(draft.code, codeTextarea);
      }
      if (sourceUrlInput && typeof draft.sourceUrl === 'string') {
        sourceUrlInput.value = draft.sourceUrl;
        if (sourceUrlTouched) {
          sourceUrlTouched.value = draft.sourceUrl.trim() ? 'edited' : '0';
        }
        if (fileFormManager && fileFormManager.sourceUrlManager) {
          fileFormManager.sourceUrlManager.setOpen(!!draft.sourceUrl.trim(), { focus: false, markTouched: !!draft.sourceUrl.trim() });
        }
      }
    }

    function resetFormFields() {
      if (fileNameInput) fileNameInput.value = '';
      if (descriptionInput) {
        descriptionInput.value = '';
        descriptionInput.dispatchEvent(new Event('input', { bubbles: true }));
      }
      if (tagsInput) tagsInput.value = '';
      if (sourceUrlInput) sourceUrlInput.value = '';
      if (sourceUrlTouched) sourceUrlTouched.value = '0';
      setEditorContent('', codeTextarea);
      if (languageSelect) {
        languageSelect.value = 'text';
        languageSelect.dispatchEvent(new Event('change'));
      }
      if (fileFormManager && fileFormManager.sourceUrlManager) {
        fileFormManager.sourceUrlManager.setOpen(false, { focus: false, markTouched: false });
      }
    }

    function updateStatus(savedAt) {
      if (!statusEl) return;
      if (!savedAt) {
        statusEl.textContent = 'טיוטה טרם נשמרה';
        return;
      }
      statusEl.textContent = `נשמר לאחרונה ב-${formatTime(savedAt)}`;
    }

    function toggleClearButton(disable) {
      if (!clearBtn) return;
      clearBtn.disabled = !!disable;
    }
  });
})();

