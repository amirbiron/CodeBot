// עמוד הבית: הפתקים מגיעים מהשרת מוכנים (``_home_notes.html``), וכאן הם נעשים חיים — כתיבה, שם, צבע, גרירה, סימון משימה,
// מחיקה והחזרה. מה שנשמר, נשמר בדפדפן (``changes.mjs``). ההסבר — ``docs/webapp/home-page.rst``.
//
// **הפתקים הם של המוצר:** המנוע (``StickyMdRender``), הפלטה, בורר הצבע וההתפוררות (``NotePaper``) והתזמונים
// (``AnimUtils.MOTION``). מה שכאן הוא רק מה שמייחד את העמוד. ``sticky-notes.js`` לא נטען: הוא מנהל פתקים מול השרת.

import { createChanges } from './changes.mjs';
import { NOTES } from './content.mjs';
import { renderNoteBody } from './note-view.mjs';
import { columnsOf, createRedThread } from './red-thread.mjs';

const { StickyMdRender, NotePaper } = window;

/** כמה פיקסלים מהפתק נשארים תמיד בתוך הלוח, כדי שאפשר יהיה לתפוס אותו ולהחזיר. */
const ALWAYS_IN_REACH = 90;
/** כמה זמן הכפתור של ההעתקה מראה אם היא הצליחה. */
const COPY_FEEDBACK_MS = 1200;

const board = document.getElementById('homeBoard');
if (board) start();

function start() {
  const changes = createChanges(NOTES, NotePaper.NOTE_COLORS);
  const restoreAll = board.querySelector('#homeRestoreAll');
  const views = new Map(NOTES.map((note) => [note.id, createView(note)]));
  const thread = createRedThread({
    board,
    svg: board.querySelector('.home-thread'),
    label: board.querySelector('.home-thread-label'),
    noteBox: (id) => views.get(id).box(),
    onReach: (id) => motion(views.get(id).note, [
      { transform: 'none' }, { transform: 'translate(5px, -5px) rotate(.7deg)' }, { transform: 'none' },
    ], 'homeTug'),
  });

  restoreAll.addEventListener('click', () => {
    changes.reset(NOTES.map((note) => note.id));
    views.forEach((view) => view.revert());
    thread.draw();
  });

  window.addEventListener('resize', () => views.forEach((view) => view.paint()));

  function motion(el, keyframes, name) {
    const utils = window.AnimUtils;
    if (utils && utils.MOTION) utils.play([el], keyframes, utils.MOTION[name]);
  }

  /** פתק אחד: האלמנטים שלו, ומה שעושים איתם. */
  function createView(original) {
    const { id } = original;
    const slot = board.querySelector(`#home-note-${id}`);
    const find = (selector) => slot.querySelector(selector);
    const note = find('.home-note'), body = find('.sticky-note-tasks'), header = find('.sticky-note-header');
    const title = find('.sticky-note-title'), gone = find('.home-gone'), undo = find('.home-undo');
    const now = () => changes.now(id);
    let writing = null;
    let shown = { x: 0, y: 0 };

    function change(fields) {
      changes.set(id, fields);
      paint();
    }

    function render() {
      renderNoteBody(body, now().text, { isHero: original.group === 'hero', engine: StickyMdRender });
    }

    /** כל מה שנראה חוץ מהטקסט: הצבע, המקום, השם, והאם הפתק כאן. */
    function paint() {
      const state = now();
      note.style.backgroundColor = NotePaper.noteColorHex(state.color);
      slot.classList.toggle('is-off', state.off);
      gone.hidden = !state.off;
      undo.hidden = !changes.changed(id);
      restoreAll.hidden = !changes.any();
      if (title.readOnly) title.value = state.title;
      place(state);
    }

    /** הפתק חזר למקור. אם המכחול עוד צובע, הקנבס שלו מראה צבע שכבר אינו של הפתק, ולכן הוא יורד. */
    function revert() {
      NotePaper.removePaintCover(note);
      render();
      paint();
    }

    /**
     * המקום שאליו הפתק נגרר. **הפתק תמיד נשאר בהישג יד:** מיקום שנשמר במסך רחב היה יוצא כולו מהמסך של טאבלט לאורך, ולכן
     * מה שמוצג (``shown``) נעצר בגבול הלוח, ומה שנשמר לא משתנה עד שגוררים שוב.
     */
    function place({ x, y }) {
      const area = board.getBoundingClientRect(), home = slot.getBoundingClientRect();
      const within = (value, low, high) => Math.min(Math.max(value, Math.min(low, 0)), Math.max(high, 0));
      shown = {
        x: within(x, area.left - home.right + ALWAYS_IN_REACH, area.right - home.left - ALWAYS_IN_REACH),
        y: within(y, area.top - home.top, area.bottom - home.top - ALWAYS_IN_REACH),
      };
      note.style.setProperty('--home-moved', `${shown.x}px ${shown.y}px`);
    }

    // ----- כתיבה -----

    function write(caret) {
      if (writing) return;
      const field = document.createElement('textarea');
      field.className = 'sticky-note-content';
      field.setAttribute('aria-label', `עריכת הפתק ${now().title}`.trim());
      field.value = now().text;
      field.style.minHeight = `${Math.max(body.offsetHeight, 220)}px`;
      body.hidden = true;
      body.after(field);
      writing = field;
      field.focus({ preventScroll: true });
      const at = caret === null ? field.value.length : caret;
      field.setSelectionRange(at, at);
      field.addEventListener('input', () => { change({ text: field.value }); thread.draw(); });
      field.addEventListener('keydown', (event) => {
        if (event.key !== 'Escape' && !(event.key === 'Enter' && (event.ctrlKey || event.metaKey))) return;
        event.preventDefault();
        field.blur();
        body.focus({ preventScroll: true });
      });
      field.addEventListener('blur', () => {
        writing = null;
        field.remove();
        body.hidden = false;
        render();
        thread.draw();
      });
      thread.draw();
    }

    body.addEventListener('click', (event) => {
      if (StickyMdRender.isViewControl(event.target) || !window.getSelection().isCollapsed) return;
      write(StickyMdRender.sourceOffsetAt(event.target));
    });
    body.addEventListener('keydown', (event) => {
      if (event.key !== 'Enter' || event.target !== body) return;
      event.preventDefault();
      write(null);
    });
    body.addEventListener('change', (event) => {
      const box = event.target.closest('.sticky-task-box');
      if (!box) return;
      const lines = now().text.split('\n');
      const tasks = lines.flatMap((line, i) => (StickyMdRender.TASK_LINE_RE.test(line) ? [i] : []));
      const at = tasks[Number(box.dataset.task)];
      if (at === undefined) return;
      lines[at] = lines[at].replace(/\[[ xX]\]/, box.checked ? '[x]' : '[ ]');
      change({ text: lines.join('\n') });
    });
    // פתיחה וסגירה של בלוק מתקפל משנות את הגובה של הפתק. האירוע ``toggle`` לא מבעבע.
    body.addEventListener('toggle', () => thread.draw(), true);

    // ----- השם -----

    const renameButton = find('[data-act="rename"]');
    function rename(on) {
      if (title.readOnly !== on) return;
      title.readOnly = !on;
      title.tabIndex = on ? 0 : -1;
      note.classList.toggle('is-editing-title', on);
      renameButton.textContent = on ? '✔' : '✎';
      if (on) {
        title.focus({ preventScroll: true });
        title.select();
      } else {
        title.blur();
        window.getSelection().removeAllRanges();
      }
    }
    // בלי זה הלחיצה על ✔ מוציאה קודם את המיקוד מהשדה, העריכה נסגרת, והלחיצה עצמה פותחת אותה שוב.
    renameButton.addEventListener('mousedown', (event) => { if (!title.readOnly) event.preventDefault(); });
    title.addEventListener('input', () => change({ title: title.value }));
    title.addEventListener('blur', () => rename(false));
    title.addEventListener('keydown', (event) => {
      if (event.key !== 'Enter' && event.key !== 'Escape') return;
      event.preventDefault();
      rename(false);
      renameButton.focus({ preventScroll: true });
    });

    // ----- הכפתורים -----

    let copyTimer = 0;
    const actions = {
      copy(button) {
        const show = (ok) => {
          button.classList.remove('is-copy-done', 'is-copy-fail');
          button.classList.add(ok ? 'is-copy-done' : 'is-copy-fail');
          button.textContent = ok ? '✓' : '✗';
          clearTimeout(copyTimer);
          copyTimer = setTimeout(() => {
            button.classList.remove('is-copy-done', 'is-copy-fail');
            button.textContent = '⧉';
          }, COPY_FEEDBACK_MS);
        };
        // בעמוד שאינו ``https`` אין ``navigator.clipboard`` בכלל, והדפדפן יכול גם לסרב.
        if (navigator.clipboard) navigator.clipboard.writeText(now().text).then(() => show(true), () => show(false));
        else show(false);
      },
      color(button) {
        NotePaper.openColorPicker({
          note,
          color: () => now().color,
          host: document.body,
          onPick: (color) => change({ color }),
          returnFocus: () => button,
        });
      },
      // **פתק שנמחק מתפורר, כמו במוצר**, אף שכאן אפשר להחזיר אותו (הכרעת אמיר, 2.1.2027): הפתקים כאן מייצגים את הפתקים
      // במוצר, ושם המחיקה סופית. "להחזיר" הוא של העמוד, מחוץ לפתק. הפתק מוסתר ולא יורד, והמקום שלו נשאר באותו גובה.
      delete() {
        gone.style.minHeight = `${note.offsetHeight}px`;
        try {
          NotePaper.crumbleNote(note, slot);
        } catch (err) {
          // האבק הוא קישוט, והמחיקה היא המצב.
          console.warn('home: the crumble could not run; the note is removed without it', err);
        }
        change({ off: true });
        motion(gone, [{ opacity: 0 }, { opacity: 0, offset: 0.75 }, { opacity: 1 }], 'homeGone');
        thread.draw();
        find('[data-act="restore"]').focus({ preventScroll: true });
      },
      restore() {
        change({ off: false });
        motion(note, [{ opacity: 0, transform: 'scale(.9)' }, { opacity: 1, transform: 'none' }], 'homeBack');
        thread.draw();
        body.focus({ preventScroll: true });
      },
      rename: () => rename(title.readOnly),
      undo() {
        changes.reset([id]);
        revert();
        thread.draw();
        body.focus({ preventScroll: true });
      },
      thread() {
        const panel = find('.sticky-thread-panel'), bubble = find('.sticky-thread-bubble');
        panel.hidden = !panel.hidden;
        bubble.classList.toggle('is-active', !panel.hidden);
        bubble.setAttribute('aria-expanded', String(!panel.hidden));
        if (panel.hidden) bubble.focus({ preventScroll: true });
        thread.draw();
      },
    };
    slot.addEventListener('click', (event) => {
      const button = event.target.closest('[data-act]');
      if (button) actions[button.dataset.act](button);
    });

    // ----- גרירה מהכותרת. בטלפון אין: שם הכותרת גוללת את העמוד כרגיל. -----

    header.addEventListener('pointerdown', (event) => {
      if (event.button || event.target.closest('button, .is-editing-title input') || columnsOf(board) === 1) return;
      event.preventDefault();
      const startX = event.clientX - shown.x, startY = event.clientY - shown.y;
      let moved = false;
      header.setPointerCapture(event.pointerId);
      note.classList.add('is-held');
      const move = (e) => {
        moved = true;
        place({ x: e.clientX - startX, y: e.clientY - startY });
        thread.draw();
      };
      const drop = () => {
        header.removeEventListener('pointermove', move);
        header.removeEventListener('pointerup', drop);
        header.removeEventListener('pointercancel', drop);
        note.classList.remove('is-held');
        if (moved) change({ x: Math.round(shown.x), y: Math.round(shown.y) });
        thread.draw();
      };
      header.addEventListener('pointermove', move);
      header.addEventListener('pointerup', drop);
      header.addEventListener('pointercancel', drop);
    });

    if (now().text !== original.text) render();
    paint();
    return { note, paint, revert, box: () => (now().off ? gone : note) };
  }
}
