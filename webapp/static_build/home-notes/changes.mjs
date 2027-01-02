// מה שהגולש שינה בפתקים של עמוד הבית, ב-``localStorage`` של הדפדפן. לשרת לא נשלח כלום.
//
// **נשמר רק מה שהשתנה, ולא הפתק כולו:** שדה שחזר לערך המקורי יורד. כך תיקון נוסח שלנו מגיע גם למי שגרר פתק, צבע אותו או
// שינה את השם שלו, ו"השתנה" הוא פשוט "יש לו רשומה". מי ששינה את הטקסט עצמו — וגם סימון של משימה הוא שינוי בטקסט — נשאר עם
// הטקסט שלו, עד שהוא מחזיר את המקור.

const KEY = 'ck-home-notes';

/** השדות שאפשר לשנות, ומה נחשב ערך תקין לכל אחד. מה שלא כאן, או לא תקין, לא נקרא מהאחסון. */
const FIELDS = {
  text: (value) => typeof value === 'string',
  title: (value) => typeof value === 'string',
  color: (value, { colors }) => typeof value === 'string' && Object.hasOwn(colors, value),
  x: Number.isFinite,
  y: Number.isFinite,
  off: (value) => value === true,
};

/** ההפרש בין ``change`` למקור, בלי שדות ששווים לו. ``null`` כשלא נשאר כלום. */
function trimmed(change, note) {
  const kept = Object.entries(change).filter(([field, value]) => value !== note[field]);
  return kept.length ? Object.fromEntries(kept) : null;
}

/**
 * ``notes`` — הפתקים המקוריים (``content.mjs``); ``colors`` — הפלטה.
 *
 * **אחסון חסום, מלא או פגום לא מפיל את העמוד:** הוא עובד כרגיל, ורק לא זוכר. דפדפן יכול לחסום את ``localStorage`` (ואז גם
 * הגישה אליו זורקת), ומה ששמור שם יכול להיות מגרסה אחרת או ערוך ביד — ולכן כל שדה נבדק, ולא רק שה-JSON נקרא.
 *
 * **האחסון משותף לכל הלשוניות, ולכן הוא המקור ולא מה שבזיכרון:** כל שינוי קורא אותו מחדש ומחיל עליו רק את עצמו. כתיבה של מה
 * שנקרא כשהעמוד עלה הייתה מוחקת את מה שנעשה מאז בלשונית אחרת.
 */
export function createChanges(notes, colors) {
  const originals = new Map(notes.map((note) => [note.id, { ...note, x: 0, y: 0, off: false }]));

  /** מה ששמור עכשיו, או ``null`` כשאי אפשר לקרוא. */
  function read() {
    let stored;
    try {
      stored = JSON.parse(localStorage.getItem(KEY));
    } catch {
      // אחסון חסום, או טקסט שאינו JSON: אין מה לקרוא, וזה מצב תקין. מה שכבר בזיכרון נשאר: זה הדבר התקין האחרון שנקרא.
      return null;
    }
    const found = new Map();
    if (!stored || typeof stored !== 'object') return found;
    for (const [id, note] of originals) {
      const entry = Object.hasOwn(stored, id) ? stored[id] : null;
      if (!entry || typeof entry !== 'object') continue;
      const valid = Object.entries(entry).filter(([field, value]) => Object.hasOwn(FIELDS, field) && FIELDS[field](value, { colors }));
      const change = trimmed(Object.fromEntries(valid), note);
      if (change) found.set(id, change);
    }
    return found;
  }

  let changes = read() ?? new Map();

  /**
   * מה שהעמוד הזה שינה ועוד לא נכתב: לכל פתק ``{fromOriginal, fields}`` — האם הוא הוחזר קודם למקור, ואילו שדות השתנו מאז. ריק
   * אחרי כל כתיבה שהצליחה. **רק השינוי נשמר כאן, ולא הפתק:** כשאחסון מלא מתפנה, נכתב מה שהשתנה כאן מעל מה ששמור אז, ולא
   * תמונה ישנה של הכול.
   */
  const unsaved = new Map();

  function refresh() {
    changes = read() ?? changes;
    for (const [id, { fromOriginal, fields }] of unsaved) {
      const change = trimmed({ ...(fromOriginal ? {} : changes.get(id)), ...fields }, originals.get(id));
      if (change) changes.set(id, change);
      else changes.delete(id);
    }
  }

  function save() {
    refresh();
    try {
      if (changes.size) localStorage.setItem(KEY, JSON.stringify(Object.fromEntries(changes)));
      else localStorage.removeItem(KEY);
      unsaved.clear();
    } catch {
      // אחסון חסום או מלא: השינוי נשאר בעמוד עד שסוגרים אותו.
    }
  }

  return {
    /** הפתק כמו שהוא עכשיו: המקור, ומעליו מה שהשתנה. */
    now: (id) => ({ ...originals.get(id), ...changes.get(id) }),
    changed: (id) => changes.has(id),
    any: () => changes.size > 0,
    set(id, fields) {
      const before = unsaved.get(id);
      unsaved.set(id, { fromOriginal: Boolean(before?.fromOriginal), fields: { ...before?.fields, ...fields } });
      save();
    },
    reset(ids) {
      ids.forEach((id) => unsaved.set(id, { fromOriginal: true, fields: {} }));
      save();
    },
    /** ``show`` נקרא אחרי שינוי בלשונית אחרת. הדפדפן שולח ``storage`` רק ללשוניות האחרות (MDN, "Window: storage event"). */
    onChangeElsewhere(show) {
      window.addEventListener('storage', (event) => {
        // ``key`` ריק: כל האחסון נוקה.
        if (event.key !== null && event.key !== KEY) return;
        refresh();
        show();
      });
    },
  };
}
