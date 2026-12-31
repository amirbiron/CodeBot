/**
 * Multi-Select Manager for Code Files
 * מערכת בחירה מרובה לקבצים בווב אפ
 */

/**
 * גישה ל-sessionStorage — המקום היחיד בקובץ שנוגע בו.
 *
 * האחסון שומר את מצב הבחירה ואת הקבצים שנבחרו לטעינה הבאה של העמוד, ותו לא:
 * אחרי האתחול שום דבר בעמוד לא קורא ממנו. לכן אחסון חסום (חלון פרטי, הגדרת
 * דפדפן — אז גם הגישה ל-``sessionStorage`` עצמו זורקת) או מלא פירושו רק שהמצב לא
 * יישמר לרענון הבא, ואין כאן מה לדווח. עד נובמבר 2026 ``persistSelection`` כתב בלי
 * ``try``, ולכן כתיבה שזרקה עצרה את ``clearSelection`` באמצע — וכשזה קרה בסוף פעולה
 * מרובה שהצליחה, הצ'קבוקסים נשארו והוצגה שגיאה על פעולה שהשרת ביצע.
 */
const selectionStorage = {
    get(key) {
        try { return sessionStorage.getItem(key); } catch (e) { return null; }
    },
    set(key, value) {
        try { sessionStorage.setItem(key, value); } catch (e) { /* ראו למעלה */ }
    },
    remove(key) {
        try { sessionStorage.removeItem(key); } catch (e) { /* ראו למעלה */ }
    },
};

class MultiSelectManager {
    constructor() {
        // שימוש ב-Map במקום Set כדי למנוע כפילויות
        // Key: fileId, Value: {id, name}
        this.selectedFiles = new Map();
        this.toolbar = document.getElementById('bulkActionsToolbar');
        this.lastSelectedIndex = -1;
        this.modeActive = false;
        this.toggleBtn = null;
        // התנועה שרצה עכשיו על כל כרטיס — ראו setCardSelected
        this.cardMotions = new WeakMap();
        this.init();
    }
    
    init() {
        // מצב ברירת מחדל: כבוי; שחזור מ-sessionStorage אם הופעל בעבר
        this.modeActive = selectionStorage.get('multiModeActive') === 'true';

        // הגדרת event listeners
        this.setupCheckboxListeners();
        this.setupKeyboardShortcuts();
        this.setupSelectAllButton();
        this.setupModeToggleButton();
        this.applyModeState(this.modeActive);
        this.restoreSelection();

        console.log('MultiSelectManager initialized');
    }
    
    setupCheckboxListeners() {
        // Event delegation לכל השינויים ב-checkboxes
        document.addEventListener('change', (e) => {
            if (e.target.classList.contains('file-checkbox')) {
                this.handleFileSelection(e.target);
            }
        });
        
        // תמיכה ב-Shift+Click לבחירת טווח
        document.addEventListener('click', (e) => {
            if (e.target.classList.contains('file-checkbox') && e.shiftKey) {
                e.preventDefault();
                this.handleRangeSelection(e.target);
            }
        });
    }
    
    /**
     * המקום היחיד שמסמן כרטיס כנבחר ומחזיר אותו. המחלקה ``selected`` מתחלפת מיד, והיא שקובעת ב-CSS כמה
     * הכרטיס שוקע; התנועה רצה מעליה, מהגודל שרואים עכשיו אל הגודל שה-CSS קובע.
     *
     * ``animate: false`` — כשהסימון משוחזר בטעינת העמוד: התנועה אומרת שמשהו קרה עכשיו.
     */
    setCardSelected(card, selected, { animate = true } = {}) {
        if (card.classList.contains('selected') === selected) return;
        const motion = animate ? window.AnimUtils : null;
        // נקרא לפני ההחלפה, ולכן כולל תנועה שעוד רצה: לחיצה באמצע ממשיכה מהמקום שרואים.
        const from = motion ? getComputedStyle(card).scale : null;
        card.classList.toggle('selected', selected);
        if (!motion) return;
        // בלי הביטול היעד של התנועה החדשה היה הערך של הישנה, ולא של ה-CSS.
        this.cardMotions.get(card)?.cancel();
        const [running] = motion.play([card], [{ scale: from, offset: 0 }], motion.MOTION.filePick);
        if (running) this.cardMotions.set(card, running);
    }

    handleFileSelection(checkbox, { animate = true } = {}) {
        // אל תאפשר בחירה כשמצב מרובה כבוי
        if (!this.modeActive) {
            // ודא שה-UI נשאר לא מסומן אם מסיבה כלשהי התקבל change
            checkbox.checked = false;
            return;
        }
        const fileId = checkbox.dataset.fileId;
        const fileName = checkbox.dataset.fileName;
        const fileCard = checkbox.closest('.file-card');
        
        if (checkbox.checked) {
            // שימוש ב-Map.set מבטיח שאין כפילויות - מחליף ערך קיים
            this.selectedFiles.set(fileId, {
                id: fileId,
                name: fileName
            });
            this.setCardSelected(fileCard, true, { animate });
        } else {
            // מחיקה לפי key (fileId) - פשוט ויעיל
            this.selectedFiles.delete(fileId);
            this.setCardSelected(fileCard, false, { animate });
        }
        
        // שמור אינדקס אחרון שנבחר
        const allCheckboxes = Array.from(document.querySelectorAll('.file-checkbox'));
        this.lastSelectedIndex = allCheckboxes.indexOf(checkbox);
        
        this.updateToolbar();
        this.persistSelection();
    }
    
    handleRangeSelection(checkbox) {
        const allCheckboxes = Array.from(document.querySelectorAll('.file-checkbox'));
        const currentIndex = allCheckboxes.indexOf(checkbox);
        
        if (this.lastSelectedIndex === -1) {
            this.lastSelectedIndex = currentIndex;
            return;
        }
        
        const start = Math.min(this.lastSelectedIndex, currentIndex);
        const end = Math.max(this.lastSelectedIndex, currentIndex);
        
        // בחר/בטל בחירה של כל הקבצים בטווח
        for (let i = start; i <= end; i++) {
            const cb = allCheckboxes[i];
            if (!cb.checked) {
                cb.checked = true;
                this.handleFileSelection(cb);
            }
        }
    }
    
    updateToolbar() {
        // Map.size נותן את המספר הנכון של קבצים ייחודיים
        const count = this.selectedFiles.size;
        
        if (!this.toolbar) {
            console.warn('Toolbar element not found');
            return;
        }
        
        const countElement = this.toolbar.querySelector('.selected-count');
        
        if (count > 0) {
            if (countElement) {
                countElement.textContent = count;
            }
            
            this.toolbar.classList.remove('hidden');
            this.toolbar.classList.add('visible');
        } else {
            this.toolbar.classList.remove('visible');
            this.toolbar.classList.add('hidden');
        }
    }
    
    setupKeyboardShortcuts() {
        document.addEventListener('keydown', (e) => {
            // Ctrl+A או Cmd+A - בחר הכל
            if ((e.ctrlKey || e.metaKey) && e.key === 'a') {
                // רק אם לא בתוך input או textarea
                if (e.target.tagName !== 'INPUT' && e.target.tagName !== 'TEXTAREA') {
                    e.preventDefault();
                    this.selectAll();
                }
            }
            
            // Escape - נקה בחירה
            if (e.key === 'Escape') {
                this.clearSelection();
            }
            
            // Delete - מחק קבצים נבחרים (אופציונלי - לא מופעל כברירת מחדל)
            // כדי להפעיל, הסר את ההערות והוסף את ה-endpoint בbackend
            /*
            if (e.key === 'Delete' && this.selectedFiles.size > 0) {
                if (confirm(`האם למחוק ${this.selectedFiles.size} קבצים?`)) {
                    this.deleteSelected();
                }
            }
            */
        });
    }
    
    setupSelectAllButton() {
        // חיבור כפתור "בחר הכל" הקיים ב-HTML
        const selectAllBtn = document.getElementById('selectAllBtn');
        if (!selectAllBtn) return;
        selectAllBtn.addEventListener('click', () => this.selectAll());
    }
    
    selectAll() {
        if (!this.modeActive) {
            return;
        }
        const checkboxes = document.querySelectorAll('.file-checkbox');
        const allChecked = this.selectedFiles.size === checkboxes.length;
        
        checkboxes.forEach(checkbox => {
            // אם הכל מסומן - בטל סימון, אחרת סמן הכל
            checkbox.checked = !allChecked;
            this.handleFileSelection(checkbox);
        });
    }
    
    clearSelection() {
        // נקה מצב פנימי ו-UI ללא תלות במצב מרובה
        this.selectedFiles.clear();
        // בטל סימון תיבות
        document.querySelectorAll('.file-checkbox:checked').forEach(checkbox => {
            checkbox.checked = false;
        });
        // הסר הדגשה ויזואלית מכרטיסים שנבחרו
        document.querySelectorAll('.file-card.selected').forEach(card => {
            this.setCardSelected(card, false);
        });
        // אפס אינדקס אחרון
        this.lastSelectedIndex = -1;
        // עדכן תצוגת סרגל הכלים ושמור מצב
        this.updateToolbar();
        this.persistSelection();
    }
    
    // מחיקה קבוצתית (soft delete)
    // הערה: אין ניהול overlay כאן – זה מנוהל ב-BulkActions
    deleteSelected(ttlDays) {
        const fileIds = Array.from(this.selectedFiles.values()).map(f => f.id);
        if (fileIds.length === 0) return Promise.resolve();
        // גוף הבקשה: אם לא הועבר ttlDays – אל תשלח את השדה כדי שהשרת ישתמש בברירת המחדל מה-ENV
        const payload = { file_ids: fileIds };
        if (ttlDays !== undefined && ttlDays !== null && String(ttlDays).trim() !== '') {
            payload.ttl_days = ttlDays;
        }
        return fetch('/api/files/bulk-delete', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        })
        .then(r => r.json())
        .then(result => {
            if (!result.success) throw new Error(result.error || 'delete failed');
            window.bulkActions?.showNotification(`${result.deleted} קבצים הועברו לסל המחזור`, 'success');
            fileIds.forEach(id => {
                const card = document.querySelector(`[data-file-id="${id}"]`);
                if (card) {
                    card.style.transition = 'opacity 0.3s, transform 0.3s';
                    card.style.opacity = '0';
                    card.style.transform = 'scale(0.97)';
                    setTimeout(() => card.remove(), 250);
                }
            });
            this.finishBulkAction();
        })
        .catch(err => {
            console.error('Error deleting files:', err);
            window.bulkActions?.showNotification('שגיאה במחיקה', 'error');
        });
    }
    
    persistSelection() {
        // שמור בחירה ב-sessionStorage לשמירה בין עמודים
        // עם Map, שומרים רק את ה-keys (file IDs)
        const fileIds = Array.from(this.selectedFiles.keys());
        selectionStorage.set('selectedFiles', JSON.stringify(fileIds));
    }
    
    restoreSelection() {
        // שחזר בחירה אחרי מעבר עמוד או רענון
        const stored = selectionStorage.get('selectedFiles');
        if (stored) {
            try {
                const fileIds = JSON.parse(stored);
                if (this.modeActive) {
                    fileIds.forEach(id => {
                        const checkbox = document.querySelector(`.file-checkbox[data-file-id="${id}"]`);
                        if (checkbox) {
                            checkbox.checked = true;
                            this.handleFileSelection(checkbox, { animate: false });
                        }
                    });
                } else {
                    // אם המצב לא פעיל, ננקה בחירה שנשמרה כדי למנוע בלבול
                    selectionStorage.remove('selectedFiles');
                }
            } catch (e) {
                console.error('Error restoring selection:', e);
                selectionStorage.remove('selectedFiles');
            }
        }
    }
    
    // API Methods
    getSelectedFiles() {
        // החזר את כל הערכים מה-Map כמערך
        return Array.from(this.selectedFiles.values());
    }
    
    getSelectedCount() {
        return this.selectedFiles.size;
    }
    
    addToSelection(fileId, fileName) {
        // Map.set מבטיח ייחודיות אוטומטית
        this.selectedFiles.set(fileId, { id: fileId, name: fileName });
        this.updateToolbar();
        this.persistSelection();
    }
    
    removeFromSelection(fileId) {
        // מחיקה פשוטה לפי key
        if (this.selectedFiles.delete(fileId)) {
            this.updateToolbar();
            this.persistSelection();
        }
    }

    // ---- Multi-select mode toggle ----
    setupModeToggleButton() {
        this.toggleBtn = document.getElementById('multiSelectToggleBtn');
        if (!this.toggleBtn) return;
        this.toggleBtn.addEventListener('click', () => this.toggleMode());
        this.renderToggleButton();
    }

    toggleMode() {
        this.setMode(!this.modeActive);
    }

    /**
     * המקום היחיד שמדליק ומכבה את מצב הבחירה המרובה: המשתנה, המחלקה על ``body``
     * (שמציגה את הצ'קבוקסים), הכפתור, ומה שנשמר לטעינה הבאה.
     *
     * **מה שעל המסך קודם**, ורק אחריו האחסון וניקוי הבחירה: אם משהו מאוחר יותר
     * נכשל, הצ'קבוקסים כבר נעלמו — כלומר התוצאה שהמשתמש ביקש כבר קרתה.
     */
    setMode(active) {
        this.modeActive = !!active;
        this.applyModeState(this.modeActive);
        this.renderToggleButton();
        selectionStorage.set('multiModeActive', this.modeActive ? 'true' : 'false');
        if (!this.modeActive) {
            this.clearSelection();
        }
    }

    /**
     * פעולה על הנבחרים הצליחה: מנקים את הבחירה **ויוצאים** ממצב הבחירה, כך
     * שהצ'קבוקסים נעלמים. דרך ``setMode`` ולא רק ``clearSelection``, כי המצב נשמר
     * ב-sessionStorage — פעולה שמרעננת את העמוד (הוספת תגיות) הייתה מחזירה את
     * הצ'קבוקסים אחרי הרענון. בכשל לא קוראים לזה: הבחירה נשארת לניסיון נוסף.
     */
    finishBulkAction() {
        this.setMode(false);
    }

    applyModeState(active) {
        const root = document.body;
        if (active) {
            root.classList.add('multi-select-active');
        } else {
            root.classList.remove('multi-select-active');
        }
    }

    renderToggleButton() {
        if (!this.toggleBtn) return;
        // שם הכפתור נשאר "בחירה מרובה"; נשנה ויזואלית את הסגנון בלבד
        this.toggleBtn.classList.toggle('btn-primary', this.modeActive);
        this.toggleBtn.classList.toggle('btn-secondary', !this.modeActive);
    }
}

// אתחול המערכת כשהדף נטען
document.addEventListener('DOMContentLoaded', () => {
    // בדוק אם אנחנו בדף הקבצים
    if (document.querySelector('.files-grid') || document.querySelector('.file-card')) {
        window.multiSelect = new MultiSelectManager();
        console.log('Multi-select system initialized');
    }
});