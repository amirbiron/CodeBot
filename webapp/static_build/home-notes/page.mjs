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
    draggedDown: (id) => views.get(id).draggedDown(),
    onReach: (id) => motion(views.get(id).note, [
      { transform: 'none' }, { transform: 'translate(5px, -5px) rotate(.7deg)' }, { transform: 'none' },
    ], 'homeTug'),
  });

  /**
   * **אחרי כל שינוי שיכול להזיז פתקים אחרים:** קודם כל פתק שנגרר חוזר לתוך הגבולות החדשים, ורק אז החוט נמדד. פתק אחד שהתקצר
   * מקצר את הלוח, ופתק אחר שנגרר עד התחתית שלו היה נשאר מתחתיו. בזמן גרירה זז רק הפתק שביד, ולכן שם נמדד רק החוט.
   */
  function settle() {
    views.forEach((view) => view.place());
    thread.draw();
  }

  function showAll() {
    views.forEach((view) => view.show());
    settle();
  }

  restoreAll.addEventListener('click', () => {
    changes.reset(NOTES.map((note) => note.id));
    showAll();
  });
  changes.onChangeElsewhere(showAll);

  new ResizeObserver(settle).observe(board);
  // גם שינוי בגובה החלון בלבד, שהלוח לא מרגיש בו: החוט מתקדם לפי מה שרואים.
  window.addEventListener('resize', settle);
  // הגופן שהגיע משנה את הגובה של הפתקים. ``ResizeObserver`` רואה רק שינוי בגובה הלוח כולו, ולא הזזה שבתוכו.
  document.fonts.ready.then(settle);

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
    const title = find('.sticky-note-title'), gone = find('.home-gone'), goneTalk = find('.home-gone__talk'), undo = find('.home-undo');
    const now = () => changes.now(id);
    let writing = null;
    let rendered = original.text;
    let shown = { x: 0, y: 0 };

    function change(fields) {
      changes.set(id, fields);
      paint();
    }

    function render() {
      rendered = now().text;
      renderNoteBody(body, rendered, { isHero: original.group === 'hero', engine: StickyMdRender });
      wakeTasks();
    }

    /** המנוע, במצב קריאה בלבד, מכבה את תיבות הסימון, וכך הן גם מגיעות מהשרת. כאן יש מי שמקשיב להן. */
    function wakeTasks() {
      body.querySelectorAll('.sticky-task-box').forEach((box) => { box.disabled = false; });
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
      place();
    }

    /**
     * מציג את הפתק מחדש לפי מה ששמור: אחרי "החזר מקור", ואחרי שינוי בלשונית אחרת. אם המכחול עוד צובע, הקנבס שלו מראה צבע
     * שאולי כבר אינו של הפתק, ולכן הוא יורד.
     *
     * **הטקסט נבנה מחדש רק אם הוא השתנה**, כי בנייה מחדש מוציאה את המיקוד מתיבת סימון וסוגרת בלוק מתקפל שפתחו. **ושדה כתיבה
     * פתוח מקבל את הטקסט החדש:** הוא נשאר פתוח כשעוברים לחלון אחר, וההקלדה הבאה בו הייתה מוחקת את מה שנכתב שם.
     */
    function show() {
      NotePaper.removePaintCover(note);
      const { text } = now();
      if (writing) {
        if (writing.value !== text) writing.value = text;
      } else if (text !== rendered) render();
      paint();
    }

    /**
     * המקום שאליו הפתק נגרר. **הפתק תמיד נשאר בהישג יד:** מיקום שנשמר במסך רחב היה יוצא כולו מהמסך של טאבלט לאורך, ולכן
     * מה שמוצג (``shown``) נעצר בגבול הלוח, ומה שנשמר לא משתנה עד שגוררים שוב. בטלפון אין גרירה, והפתק במקום שלו.
     *
     * ``--home-moved`` על המקום של הפתק ולא על הפתק עצמו, כי גם "הפתק הוסר" יושב לפיו. **"להחזיר" נעצר בגבול הלוח לבד:** הוא
     * באמצע המקום הריק, וכשרק הקצה של המקום הריק בתוך הלוח הכפתור היה יוצא מהמסך, בלי דרך להגיע אליו.
     */
    function place({ x, y } = now()) {
      const removed = !gone.hidden;
      let next = { x: 0, y: 0 }, talk = { x: 0, y: 0 };
      if ((x || y) && columnsOf(board) > 1) {
        const area = board.getBoundingClientRect(), home = slot.getBoundingClientRect();
        const within = (value, low, high) => Math.min(Math.max(value, Math.min(low, 0)), Math.max(high, 0));
        next = {
          x: within(x, area.left - home.right + ALWAYS_IN_REACH, area.right - home.left - ALWAYS_IN_REACH),
          y: within(y, area.top - home.top, area.bottom - home.top - ALWAYS_IN_REACH),
        };
        const inside = (center, half, low, high) => Math.min(Math.max(0, low + half - center), high - half - center);
        if (removed) {
          talk = {
            x: inside(home.left + home.width / 2 + next.x, goneTalk.offsetWidth / 2, area.left, area.right),
            y: inside(home.top + home.height / 2 + next.y, goneTalk.offsetHeight / 2, area.top, area.bottom),
          };
        }
      }
      if (removed) goneTalk.style.translate = `${talk.x}px ${talk.y}px`;
      if (next.x === shown.x && next.y === shown.y) return;
      shown = next;
      slot.style.setProperty('--home-moved', `${shown.x}px ${shown.y}px`);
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
      field.addEventListener('input', () => { change({ text: field.value }); settle(); });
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
        settle();
      });
      settle();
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
      // לפי ההיסט של השורה במקור, ולא לפי המקום של התיבה בין התיבות: שורה כמו ``- [ ]`` בתוך בלוק קוד נשארת טקסט, וספירה
      // של תיבות הייתה מסמנת אותה במקום את המשימה. הסימון הוא תו אחד במקום תו אחד, ולכן ההיסטים של שאר השורות נשארים.
      const offset = StickyMdRender.sourceOffsetAt(box);
      const { text } = now();
      const task = offset === null ? null : StickyMdRender.TASK_LINE_RE.exec(text.slice(offset).split('\n', 1)[0]);
      if (!task) return;
      const mark = offset + task[1].length;
      // התיבה כבר מראה את הסימון, ולכן אין מה לבנות מחדש
      rendered = text.slice(0, mark) + (box.checked ? 'x' : ' ') + text.slice(mark + 1);
      change({ text: rendered });
    });
    // פתיחה וסגירה של בלוק מתקפל משנות את הגובה של הפתק. האירוע ``toggle`` לא מבעבע.
    body.addEventListener('toggle', settle, true);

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
        settle();
        find('[data-act="restore"]').focus({ preventScroll: true });
      },
      restore() {
        change({ off: false });
        motion(note, [{ opacity: 0, transform: 'scale(.9)' }, { opacity: 1, transform: 'none' }], 'homeBack');
        settle();
        body.focus({ preventScroll: true });
      },
      rename: () => rename(title.readOnly),
      undo() {
        changes.reset([id]);
        show();
        settle();
        body.focus({ preventScroll: true });
      },
      thread() {
        const panel = find('.sticky-thread-panel'), bubble = find('.sticky-thread-bubble');
        panel.hidden = !panel.hidden;
        bubble.classList.toggle('is-active', !panel.hidden);
        bubble.setAttribute('aria-expanded', String(!panel.hidden));
        if (panel.hidden) bubble.focus({ preventScroll: true });
        settle();
      },
    };
    slot.addEventListener('click', (event) => {
      const button = event.target.closest('[data-act]');
      if (button) actions[button.dataset.act](button);
    });

    // ----- גרירה מהכותרת. בטלפון אין: שם הכותרת גוללת את העמוד כרגיל. -----

    const startsDrag = (target) => !target.closest('button, .is-editing-title input') && columnsOf(board) > 1;
    // **החסימה של הגלילה כאן ולא ב-CSS:** ``touch-action: none`` על אלמנט חל גם על הכפתורים שבתוכו, והחלקה שמתחילה על כפתור
    // לא הייתה גוללת את העמוד (ההסבר והמדידה — ``sticky-notes.css``, ליד ``.sticky-note-drag``).
    header.addEventListener('touchstart', (event) => { if (startsDrag(event.target)) event.preventDefault(); }, { passive: false });
    header.addEventListener('pointerdown', (event) => {
      if (event.button || !startsDrag(event.target)) return;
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
        settle();
      };
      header.addEventListener('pointermove', move);
      header.addEventListener('pointerup', drop);
      header.addEventListener('pointercancel', drop);
    });

    if (now().text !== original.text) render();
    else wakeTasks();
    paint();
    return { note, place, show, box: () => (now().off ? gone : note), draggedDown: () => shown.y };
  }
}
