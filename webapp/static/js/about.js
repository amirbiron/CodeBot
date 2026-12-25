/* התנועה בעמוד האודות (webapp/templates/about.html): הדגמת הכיווניות, הסלוגן, והציור שגדל מהעיגול. בלי הסקריפט, ועם הפחתת תנועה, ההדגמה והסלוגן מוצגים במצב הסופי שלהם. הציור נפתח בהפחתת תנועה בלי תנועה, ובלי הסקריפט הקישור פותח את הקובץ. */
(function () {
  var still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  var canWatch = 'IntersectionObserver' in window && !still;
  function once(el, threshold, fn) {
    new IntersectionObserver(function (entries, io) {
      if (!entries.some(function (e) { return e.isIntersecting; })) return;
      io.disconnect(); fn();
    }, { threshold: threshold }).observe(el);
  }

  // המשפט מתחיל בסדר השבור, וכל חלק גולש למקום הנכון. אפשר להחזיר ולראות שוב
  var box = document.getElementById('bidi');
  var line = box.querySelector('.bidi-line');
  var parts = Array.prototype.slice.call(line.children);
  var buttons = box.querySelectorAll('button');
  var touched = false;
  function setDir(dir, animate) {
    var from = parts.map(function (p) { return p.getBoundingClientRect().left; });
    parts.forEach(function (p) { p.getAnimations && p.getAnimations().forEach(function (a) { a.cancel(); }); });
    line.dir = dir;
    buttons.forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.dir === dir)); });
    if (!animate || still || !line.animate) return;
    parts.forEach(function (p, i) {
      var dx = from[i] - p.getBoundingClientRect().left;
      p.animate([{ transform: 'translateX(' + dx + 'px)' }, { transform: 'none' }], { duration: 750, easing: 'cubic-bezier(.35,1.3,.45,1)' });
    });
  }
  buttons.forEach(function (b) {
    b.addEventListener('click', function () { touched = true; setDir(b.dataset.dir, true); });
  });
  if (canWatch) {
    setDir('ltr', false);
    once(line, 1, function () { setTimeout(function () { if (!touched) setDir('rtl', true); }, 1100); });
  }

  // הסלוגן מתחיל מחובר, ומתנתק פעם אחת כשמגיעים אליו
  var slogan = document.getElementById('slogan');
  if (canWatch) {
    slogan.classList.add('linked');
    once(slogan, 0.75, function () { slogan.classList.add('play'); });
  }

  // הציור גדל מהעיגול לתמונה המלאה, וחוזר אליו. בלי הסקריפט הקישור פותח את הקובץ עצמו
  var link = document.getElementById('portrait');
  var small = link.querySelector('img');
  var viewer = document.getElementById('portrait-full');
  var full = viewer.querySelector('img');
  var grow = null, fade = null, closing = false;

  // שתי התמונות הן אותו ציור בשני גדלים, ולכן המצב הראשון הוא בדיוק מה שהעיגול מראה: אותו מקום, אותו גודל ואותו חלון עגול
  function frames() {
    var hole = link.getBoundingClientRect(), from = small.getBoundingClientRect(), to = full.getBoundingClientRect();
    var scale = from.width / to.width;
    var cut = [hole.top - from.top, from.right - hole.right, from.bottom - hole.bottom, hole.left - from.left, hole.width / 2]
      .map(function (px) { return px / scale + 'px'; });
    return [
      { transform: 'translate(' + (from.left - to.left) + 'px, ' + (from.top - to.top) + 'px) scale(' + scale + ')', clipPath: 'inset(' + cut.slice(0, 4).join(' ') + ' round ' + cut[4] + ')' },
      { transform: 'translate(0px, 0px) scale(1)', clipPath: 'inset(0px 0px 0px 0px round 12px)' }
    ];
  }
  function loadFull() {
    if (full.src === link.href) return;
    var original = new Image();
    original.src = link.href;
    // עד שהמקור יורד רואים את הגרסה הקטנה בגודל מלא, והוא מחליף אותה במקום. אם הוא לא ירד, היא נשארת
    original.decode().then(function () { full.src = link.href; }, function () {});
  }
  function open() {
    closing = false;
    loadFull();
    viewer.showModal();
    if (still || !full.animate) return;
    grow = full.animate(frames(), { duration: 420, easing: 'cubic-bezier(.2,1.25,.3,1)' });
    fade = viewer.animate([{ backgroundColor: 'transparent' }, {}], { duration: 300, easing: 'ease-out' });
    link.classList.add('grown');
  }
  function reset() {
    [grow, fade].forEach(function (a) { if (a) a.cancel(); });
    grow = fade = null;
    link.classList.remove('grown');
  }
  function shrink() {
    if (closing) return;
    closing = true;
    if (still || !full.animate) return viewer.close();
    if (grow && grow.playState === 'running') { grow.reverse(); fade.reverse(); }
    else {
      var back = { duration: 300, easing: 'cubic-bezier(.4,0,.2,1)', fill: 'forwards' };
      grow = full.animate(frames().reverse(), back);
      fade = viewer.animate([{}, { backgroundColor: 'transparent' }], back);
    }
    // הניקוי כאן ולא באירוע close, שנשלח אחרי שהפריים כבר צויר: בפריים הזה גם העיגול וגם התמונה היו מוסתרים, ופתיחה חדשה לפניו הייתה מתחילה עם שאריות של הסגירה
    grow.onfinish = function () { viewer.close(); reset(); };
  }
  if (viewer.showModal) {
    link.addEventListener('pointerenter', loadFull);
    link.addEventListener('click', function (e) {
      if (e.ctrlKey || e.metaKey || e.shiftKey) return;   // פתיחה בכרטיסייה חדשה נשארת של הדפדפן
      e.preventDefault();
      open();
    });
    viewer.addEventListener('click', shrink);   // כל לחיצה: על התמונה, מסביבה או על ה-✕
    viewer.addEventListener('wheel', function (e) { if (!e.ctrlKey) e.preventDefault(); }, { passive: false });   // העמוד שמאחור לא נגלל בעכבר
    viewer.addEventListener('cancel', function (e) { if (e.cancelable) { e.preventDefault(); shrink(); } });
    // לסגירה שהדפדפן עשה בעצמו. אם החלון כבר נפתח שוב, האירוע הוא של הסגירה הקודמת, ואסור לו לגעת בתנועה החדשה
    viewer.addEventListener('close', function () { if (!viewer.open) reset(); });
  }
})();
