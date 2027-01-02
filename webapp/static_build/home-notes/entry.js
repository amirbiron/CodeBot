// הבאנדל של עמוד הבית. הסדר הוא סדר ההרצה: כל קובץ קורא מ-``window`` את מה שלפניו, כמו בתבניות של הלוחות.
//
// ``utils/file-name.js`` ו-``utils/animations.js`` לא כאן, כי ``base.html`` טוען אותם בכל עמוד. ``code_tokens.bundle.js`` לא
// נטען בכלל: הוא בא לזהות הערות בעברית בתוך בלוק קוד, אין כזה בפתקים של העמוד, והמנוע עובד גם בלעדיו.
import '../../static/js/admonition-icons.js';
import '../../static/js/utils/rtl-code.js';
import '../../static/js/sticky-md-render.js';
import '../../static/js/utils/note-paper.js';
import './page.mjs';
