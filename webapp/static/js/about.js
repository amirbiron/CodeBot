/* שתי התנועות של עמוד האודות (webapp/templates/about.html). בלי הסקריפט, ועם הפחתת תנועה, העמוד מוצג במצב הסופי של שתיהן. */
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
})();
