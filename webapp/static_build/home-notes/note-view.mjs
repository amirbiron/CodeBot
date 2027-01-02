// התצוגה של פתק בעמוד הבית: המנוע של הפתקים במוצר (``StickyMdRender``), ומה שהעמוד הזה צריך מעליו. רץ בשני מקומות — ב-node,
// כשבונים את ה-HTML שהשרת שולח, ובדפדפן, אחרי עריכה — ולכן ה-DOM נלקח מ-``body`` עצמו.

/**
 * בונה ב-``body`` את התצוגה של ``text``. ``isHero`` — פתק הפתיחה.
 *
 * - **כותרות אמיתיות.** המנוע בונה כותרת כ-``div``, כי בלוח אין לפתק מקום במבנה של העמוד. כאן הפתקים הם התוכן: שם המוצר
 *   בפתק הפתיחה הוא ה-``h1`` היחיד, וכל כותרת אחרת היא ``h3``, מתחת לשתי ה-``h2`` שעל הלוח. המחלקות וההיסט נשארים.
 * - **צ'קבוקס לחיץ.** במצב קריאה בלבד המנוע מכבה אותו. ``data-task`` — המקום שלו בין המשימות של הפתק, שלפיו הסימון נכתב
 *   בטקסט. ``checked`` נכתב גם כתכונה, כי ה-HTML שהשרת שולח אינו נושא מאפיינים.
 */
export function renderNoteBody(body, text, { isHero, engine }) {
  const document = body.ownerDocument;
  engine.render(body, text, { sourceOffsets: true });
  body.querySelectorAll('.sticky-task-box').forEach((box, i) => {
    box.disabled = false;
    box.dataset.task = String(i);
    if (box.checked) box.setAttribute('checked', '');
  });
  body.querySelectorAll('.sticky-md-h').forEach((line, i) => {
    const heading = document.createElement(isHero && i === 0 ? 'h1' : 'h3');
    for (const { name, value } of [...line.attributes]) heading.setAttribute(name, value);
    heading.append(...line.childNodes);
    line.replaceWith(heading);
  });
}
