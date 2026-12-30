/**
 * הכרטיס "גיבוי אוטומטי ל-Drive" בעמוד ההגדרות (``components/drive_backup_card.html``).
 *
 * **הכרטיס לא מחשב, הוא מציג.** באיזה מצב "הבא בתור" ומה יעבור לפח בגיבוי הבא — השרת אומר
 * (``webapp/drive_backup_card.py``). מה שנשאר כאן: המילים, והשוואה אחת. לכל גיבוי מגיע ``trash_below``, והוא יעבור
 * לפח אם "לשמור לפחות" קטן ממנו — ולכן הבורר מעדכן את הרשימה מיד, בלי לשאול שוב את השרת ובלי עותק של המדיניות.
 *
 * **שתי קריאות.** ``/api/drive/status`` ממלאת את הכרטיס ולא פונה לגוגל. ``/api/drive/backups`` מחכה לגוגל, נשלחת אחרי
 * שהכרטיס כבר מוצג, וכשהיא נכשלת רק הרשימה מציגה הודעה.
 *
 * התאריכים מגיעים מהשרת עם אזור זמן, ומוצגים בשעון של המכשיר.
 */
(function () {
  'use strict';

  /** תקרת זמן לכל בקשה. בלעדיה בקשה שלא חוזרת הייתה משאירה את הכפתור על "מגבה..." או את הבורר נעול לשמירה. */
  const REQUEST_DEADLINE_MS = 20000;
  /** לרשימה יותר זמן: השרת מחדש את החיבור, קורא את התיקייה ואז את הגיבויים. */
  const LIST_DEADLINE_MS = 40000;
  const POLL_EVERY_MS = 1000;
  /** כמה זמן "גבה עכשיו" ממתין לתוצאה לפני שהוא אומר שהגיבוי ממשיך ברקע. */
  const BACKUP_WAIT_MS = 5 * 60 * 1000;

  /** כמה שורות מוצגות בכל רשימה, וממתי בכלל מקצרים: רשימה שהקיצור היה מסתיר ממנה שורה אחת מוצגת כולה. */
  const ROWS_SHOWN = 5;
  const SHORTEN_FROM = 7;

  const WEEK = ['ראשון', 'שני', 'שלישי', 'רביעי', 'חמישי', 'שישי', 'שבת'];
  const EVERY = { daily: 'כל יום', every3: 'כל 3 ימים', weekly: 'כל שבוע', biweekly: 'כל שבועיים', monthly: 'כל חודש' };

  /** סיבות הכשל — ``FAILURE_*`` ב-``webapp/backup_scheduler.py``. */
  const FAILURES = {
    storage_full: 'אין מקום ב-Google Drive',
    auth_required: 'נדרש להתחבר מחדש ל-Google Drive',
    connection_failed: 'לא הצלחנו להתחבר ל-Google Drive',
    upload_failed: 'ההעלאה ל-Google Drive לא הושלמה',
    exception: 'שגיאה ביצירת הגיבוי',
  };

  const NOT_LOADED = 'לא הצלחנו לטעון את הרשימה מ-Google Drive';
  const AFTER_RECONNECT = 'הרשימה תופיע אחרי חיבור מחדש';

  const el = (id) => document.getElementById(id);

  /** מה שהכרטיס יודע עכשיו. ``backups`` הוא ``null`` כל עוד הרשימה לא נטענה. */
  const state = { status: null, keep: null, savedKeep: null, backups: null, openList: false, openTrash: false, backingUp: false };

  /** מספר הבקשה האחרונה של הרשימה (``loadBackups``). */
  let listTurn = 0;

  // -- רשת --

  async function api(path, body, deadline) {
    const options = { headers: { Accept: 'application/json' } };
    if (body !== undefined) {
      options.method = 'POST';
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
      // בחירה שנעשתה רגע לפני סגירת העמוד נשמרת בכל זאת
      options.keepalive = true;
    }
    // תקרת הזמן חלה על כל ההמתנה, כולל קריאת הגוף. ``AbortController`` ולא ``AbortSignal.timeout``, שחסר בדפדפנים ישנים
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), deadline || REQUEST_DEADLINE_MS);
    options.signal = controller.signal;
    try {
      const response = await fetch(path, options);
      return await response.json();
    } finally {
      clearTimeout(timer);
    }
  }

  /** התשובה, או חריגה עם ההסבר של השרת כשהוא סירב. */
  function accepted(data) {
    if (data.ok) return data;
    const refusal = new Error(data.error || '');
    refusal.fromServer = true;
    throw refusal;
  }

  /** מה להגיד על כשל: ההסבר של השרת כשיש כזה, ואחרת ``otherwise`` — הטקסט של תקלת רשת הוא של הדפדפן, באנגלית. */
  const explain = (err, otherwise) => (err.fromServer && err.message ? err.message : otherwise);

  // -- מילים --

  const count = (n) => (n === 1 ? 'גיבוי אחד' : `${n} גיבויים`);

  const ago = (iso) => window.RelativeTime.format(iso);

  const two = (n) => String(n).padStart(2, '0');
  const clock = (date) => `${two(date.getHours())}:${two(date.getMinutes())}`;
  const dayOf = (date) => `${date.getDate()}.${date.getMonth() + 1}`;

  /** מועד עתידי: "היום ב-08:23", "מחר ב-05:48", ומשם "יום שני, 4.1" — לפי ימים בלוח השנה של המכשיר. */
  function upcoming(iso) {
    const at = new Date(iso);
    const midnight = (date) => new Date(date.getFullYear(), date.getMonth(), date.getDate());
    // עיגול ולא חלוקה: ביום של מעבר שעון יש 23 או 25 שעות
    const days = Math.round((midnight(at) - midnight(new Date())) / 86400000);
    if (days === 0) return `היום ב-${clock(at)}`;
    if (days === 1) return `מחר ב-${clock(at)}`;
    return `יום ${WEEK[at.getDay()]}, ${dayOf(at)}`;
  }

  function say(text, bad) {
    const line = el('drive-message');
    line.textContent = text || '';
    line.className = bad ? 'drive-card__bad' : 'drive-card__quiet';
    line.hidden = !text;
  }

  // -- הכרטיס --

  function show(id, visible) {
    el(id).hidden = !visible;
  }

  function renderLast(last) {
    const failed = !!(last && last.failure);
    el('drive-last-when').textContent = last ? ago(last.at) : 'עוד לא היה גיבוי';
    const result = el('drive-last-result');
    result.hidden = !last;
    result.querySelector('.drive-card__ok').toggleAttribute('hidden', failed);
    result.querySelector('.drive-card__bad').toggleAttribute('hidden', !failed);
    el('drive-last-text').textContent = failed ? `נכשל: ${FAILURES[last.failure] || FAILURES.exception}` : 'הצליח';
    el('drive-last-success').textContent = failed && last.last_success_at ? `הצליח לאחרונה ${ago(last.last_success_at)}` : '';
    show('drive-last-success', failed && !!last.last_success_at);
    show('drive-full-note', failed && last.failure === 'storage_full');
  }

  function renderNext(status) {
    const every = EVERY[status.schedule] || '';
    const next = status.next;
    const [when, note] = {
      off: () => ['כבוי', 'אין גיבוי מתוזמן'],
      paused: () => ['מושהה', 'עד חיבור מחדש'],
      running: () => ['רץ עכשיו', every],
      due: () => ['בדקות הקרובות', every],
      retry: () => [upcoming(next.at), 'ניסיון חוזר'],
      scheduled: () => [upcoming(next.at), every],
    }[next.state]();
    el('drive-next-when').textContent = when;
    el('drive-next-note').textContent = note;
  }

  function renderFolder(name, link) {
    const holder = el('drive-folder');
    if (!link) {
      holder.textContent = name;
      return;
    }
    const a = document.createElement('a');
    a.href = link;
    a.target = '_blank';
    a.rel = 'noopener';
    a.textContent = name;
    holder.replaceChildren(a);
  }

  function renderButton() {
    const button = el('btn-drive-backup-now');
    button.disabled = state.backingUp || !!(state.status && state.status.needs_reconnect);
    button.textContent = state.backingUp ? 'מגבה...' : 'גבה עכשיו ל-Drive';
  }

  function renderStatus() {
    const status = state.status;
    const connected = !!status.connected;
    const expired = !!status.needs_reconnect;
    // רשימה שעוד בדרך שייכת לחיבור שכבר לא פעיל
    if (!connected || expired) listTurn += 1;
    show('drive-loading', false);
    show('drive-not-connected', !connected);
    show('drive-connected', connected);
    show('btn-drive-backup-now', connected);
    show('drive-connected-ok', connected && !expired);
    show('drive-reconnect-warning', expired);
    if (!connected) return;
    if (status.email) el('drive-email-display').textContent = `מחובר: ${status.email}`;
    el('drive-schedule-select').value = status.schedule || 'off';
    el('drive-retention-days').textContent = status.retention_days;
    renderLast(status.last);
    renderNext(status);
    renderButton();
    if (expired) {
      state.backups = null;
      renderBackups(AFTER_RECONNECT);
    }
  }

  // -- "לשמור לפחות" --

  function renderKeep(roll) {
    const { min, max } = state.status.keep;
    const reel = el('drive-keep-reel');
    if (reel.childElementCount !== max - min + 1) {
      reel.replaceChildren(...Array.from({ length: max - min + 1 }, (_, i) => {
        const number = document.createElement('span');
        number.textContent = min + i;
        return number;
      }));
    }
    // ``transition`` ב-``style`` ולא ``Element.animate``: לחיצה באמצע הגלגול ממשיכה מהמקום שרואים
    // (``docs/webapp/theming_and_css.rst``, "אנימציות של מעבר מצב", החריג של הכלל השלישי)
    const { MOTION, canAnimate } = window.AnimUtils;
    reel.style.transition = roll && canAnimate(reel) ? `transform ${MOTION.driveKeepRoll.duration}ms ${MOTION.driveKeepRoll.easing}` : 'none';
    reel.style.setProperty('--keep-index', state.keep - min);
    el('drive-keep-value').textContent = state.keep;
    el('drive-keep-more').disabled = state.keep >= max;
    el('drive-keep-less').disabled = state.keep <= min;
  }

  let savingKeep = false;
  let keepEdits = 0;

  /** שומר את המספר שעל המסך. בקשה אחת בכל רגע: לחיצה שבאה באמצע נשלחת כשהקודמת נגמרת, ולכן האחרונה היא שנשמרת. */
  async function saveKeep() {
    if (savingKeep) return;
    savingKeep = true;
    try {
      while (state.keep !== state.savedKeep) {
        const wanted = state.keep;
        accepted(await api('/api/drive/keep', { keep: wanted }));
        state.savedKeep = wanted;
      }
      say('');
    } catch (err) {
      // המספר חוזר למה ששמור בשרת: הוא קובע מה יעבור לפח, ולכן המסך לא יציג בחירה שלא נשמרה
      state.keep = state.savedKeep;
      renderKeep(true);
      renderBackups();
      say(explain(err, 'הבחירה לא נשמרה. אפשר לנסות שוב.'), true);
    } finally {
      savingKeep = false;
    }
  }

  function changeKeep(by) {
    const { min, max } = state.status.keep;
    const next = Math.min(max, Math.max(min, state.keep + by));
    if (next === state.keep) return;
    state.keep = next;
    keepEdits += 1;
    renderKeep(true);
    renderBackups();
    saveKeep();
  }

  // -- שתי הרשימות --

  const leaves = (backup) => backup.trash_below !== null && state.keep < backup.trash_below;

  function row(backup) {
    const at = new Date(backup.created_at);
    const li = document.createElement('li');
    li.className = 'drive-card__row';
    li.dataset.id = backup.id;
    const cell = (text, className) => {
      const bdi = document.createElement('bdi');
      bdi.dir = 'ltr';
      bdi.textContent = text;
      if (className) bdi.className = className;
      return bdi;
    };
    const when = document.createElement('span');
    when.className = 'drive-card__when';
    when.append(cell(`${dayOf(at)}.${at.getFullYear()}`), cell(clock(at), 'drive-card__quiet'));
    li.append(when, cell(backup.size === null ? '' : window.SizeFormat.formatFileSize(backup.size)));
    return li;
  }

  /** ממלא רשימה אחת: עד ``ROWS_SHOWN`` שורות ו"עוד N גיבויים", או את כולן אחרי שפתחו אותה. */
  function fill(id, backups, open) {
    const hidden = open || backups.length < SHORTEN_FROM ? 0 : backups.length - ROWS_SHOWN;
    const list = el(id);
    list.querySelector('ul').replaceChildren(...backups.slice(0, backups.length - hidden).map(row));
    const more = list.querySelector('.drive-card__more');
    more.hidden = !hidden;
    more.querySelector('span').textContent = `עוד ${count(hidden)}`;
  }

  function renderBackups(message) {
    const backups = state.backups;
    const loaded = Array.isArray(backups);
    const text = message || (loaded && !backups.length ? 'עוד אין גיבויים בתיקייה הזו' : '');
    if (text || loaded) {
      el('drive-list-message').textContent = text;
      show('drive-list-message', !!text);
    }
    show('drive-list', loaded && backups.length > 0);
    show('drive-list-total', loaded && backups.length > 0);
    const leaving = loaded ? backups.filter(leaves) : [];
    show('drive-trash-group', leaving.length > 0);
    if (!loaded) return;
    fill('drive-list', backups, state.openList);
    const total = backups.reduce((sum, backup) => sum + (backup.size || 0), 0);
    el('drive-list-total').textContent = `${count(backups.length)} · ${window.SizeFormat.formatFileSize(total)}`;
    fill('drive-trash', leaving, state.openTrash);
    const verb = leaving.length === 1 ? 'יעבור' : 'יעברו';
    el('drive-trash-title').textContent = `בגיבוי הבא ${verb} לפח של Drive`;
    el('drive-trash-count').textContent = count(leaving.length);
    el('drive-next-effect').textContent = leaving.length
      ? `בגיבוי הבא ${count(leaving.length)} ${verb} לפח של Drive`
      : 'בגיבוי הבא שום גיבוי לא יעבור לפח של Drive';
  }

  /** השורות של גיבויים שכבר אינם ברשימה החדשה יוצאות הצידה, ורק אז הרשימה מתחלפת. */
  async function slideOut(fresh) {
    if (!Array.isArray(state.backups)) return;
    const { MOTION, play } = window.AnimUtils;
    const stay = new Set(fresh.map((backup) => backup.id));
    const gone = Array.from(document.querySelectorAll('#drive-backup-section .drive-card__row')).filter((li) => !stay.has(li.dataset.id));
    const { shift, duration, easing } = MOTION.driveRowLeave;
    // סוף השורה: שמאלה בעמוד עברי
    const x = getComputedStyle(el('drive-list')).direction === 'rtl' ? -shift : shift;
    const running = play(gone, [{ opacity: 1, transform: 'none' }, { opacity: 0, transform: `translateX(${x}px)` }], { duration, easing });
    await Promise.allSettled(running.map((animation) => animation.finished));
  }

  async function loadBackups() {
    // רק התשובה לבקשה האחרונה מוצגת: שינוי תדירות שולח בקשה חדשה בזמן שהקודמת עוד בדרך
    const turn = ++listTurn;
    let data;
    try {
      data = await api('/api/drive/backups', undefined, LIST_DEADLINE_MS);
    } catch (_err) {
      // רשת, תקרת הזמן, או תשובה שאינה JSON — מבחינת הכרטיס אותו דבר: הרשימה לא הגיעה
      data = { ok: false };
    }
    if (turn !== listTurn) return;
    if (!data.ok) {
      if (data.error === 'auth_required') {
        // השרת רשם שהחיבור נדחה; הסטטוס החדש מציג את האזהרה ואת כפתור החיבור
        await loadStatus();
        return;
      }
      state.backups = null;
      renderBackups(NOT_LOADED);
      return;
    }
    await slideOut(data.backups);
    if (turn !== listTurn) return;
    state.backups = data.backups;
    renderFolder(data.folder.name, data.folder.link);
    renderBackups();
  }

  async function loadStatus() {
    const edits = keepEdits;
    try {
      state.status = accepted(await api('/api/drive/status'));
    } catch (_err) {
      show('drive-loading', false);
      say('לא הצלחנו לטעון את מצב הגיבוי. אפשר לרענן את העמוד.', true);
      return false;
    }
    // סטטוס שיצא לפני לחיצה על הבורר מחזיר את המספר הקודם, ולכן הוא לא דורס את מה שהמשתמש בחר בינתיים
    if (state.status.connected && !savingKeep && edits === keepEdits) {
      state.keep = state.savedKeep = state.status.keep.value;
      renderKeep(false);
    }
    renderStatus();
    return true;
  }

  async function load() {
    if (!await loadStatus() || !state.status.connected || state.status.needs_reconnect) return;
    if (!state.backups) {
      renderFolder(state.status.folder_name, null);
      renderBackups('טוען את הרשימה מ-Drive...');
    }
    await loadBackups();
  }

  // -- פעולות --

  async function changeSchedule(schedule) {
    try {
      accepted(await api('/api/drive/schedule', { schedule }));
      say('');
    } catch (err) {
      say(explain(err, 'התדירות לא נשמרה. אפשר לנסות שוב.'), true);
    }
    // גם אחרי כשל: הבורר חוזר למה ששמור. המועד הבא השתנה, ואיתו מה שיעבור לפח
    await load();
  }

  const wait = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });

  /** ממתין לסוף הגיבוי שרץ בשרת. ``false`` כשהוא עוד לא נגמר אחרי ``BACKUP_WAIT_MS``. */
  async function backupFinished() {
    const deadline = Date.now() + BACKUP_WAIT_MS;
    while (Date.now() < deadline) {
      await wait(POLL_EVERY_MS);
      try {
        const data = await api('/api/drive/backup-status');
        if (data.manual_backup_status === 'done' || data.manual_backup_status === 'error') return true;
      } catch (_err) {
        // דגימה אחת שנכשלה לא אומרת שהגיבוי נכשל. ממשיכים עד תקרת הזמן
      }
    }
    return false;
  }

  async function backupNow() {
    if (state.backingUp) return;
    state.backingUp = true;
    renderButton();
    say('');
    try {
      accepted(await api('/api/drive/backup-now', {}));
      if (!await backupFinished()) say('הגיבוי עדיין רץ ברקע.');
    } catch (err) {
      say(explain(err, 'הגיבוי לא התחיל. אפשר לנסות שוב.'), true);
    } finally {
      state.backingUp = false;
      renderButton();
    }
    // התוצאה, וגם סיבת הכשל, מוצגות במשבצת "גיבוי אחרון"
    await load();
  }

  async function disconnect() {
    if (!window.confirm('לנתק את Google Drive? הגיבויים האוטומטיים ייפסקו.')) return;
    try {
      accepted(await api('/api/drive/disconnect', {}));
      state.backups = null;
      say('');
    } catch (err) {
      say(explain(err, 'הניתוק לא הושלם. אפשר לנסות שוב.'), true);
    }
    await load();
  }

  /** החזרה מגוגל אחרי חיבור (``_settings_redirect`` ב-``webapp/drive_auth.py``). */
  function readConnectResult() {
    const params = new URLSearchParams(window.location.search);
    if (params.get('drive_connected') === '1') say('Google Drive חובר בהצלחה');
    else if (params.get('drive_error')) say(`שגיאה בחיבור Drive: ${params.get('drive_error')}`, true);
    else return;
    window.history.replaceState({}, '', `${window.location.pathname}#drive-backup-section`);
  }

  function init() {
    if (!el('drive-backup-section')) return;
    el('btn-drive-backup-now').addEventListener('click', backupNow);
    el('btn-drive-disconnect').addEventListener('click', disconnect);
    el('drive-schedule-select').addEventListener('change', (event) => changeSchedule(event.target.value));
    el('drive-keep-more').addEventListener('click', () => changeKeep(1));
    el('drive-keep-less').addEventListener('click', () => changeKeep(-1));
    el('drive-list').querySelector('.drive-card__more').addEventListener('click', () => { state.openList = true; renderBackups(); });
    el('drive-trash').querySelector('.drive-card__more').addEventListener('click', () => { state.openTrash = true; renderBackups(); });
    readConnectResult();
    load();
  }

  // ``DOMContentLoaded`` ולא מיד: הסקריפט נטען ב-``defer``, וכשהוא רץ ``utils/animations.js``, שגם הוא ב-``defer`` ונמצא
  // אחריו בעמוד, עוד לא רץ. האירוע נשלח אחרי כל הסקריפטים המושהים. בלי ההמתנה תשובה מהירה של ``/api/drive/status``
  // הקדימה את ``AnimUtils``, והכרטיס נשאר על "טוען..." (נמדד בכרומיום, 30.12.2026).
  document.addEventListener('DOMContentLoaded', init);
})();
