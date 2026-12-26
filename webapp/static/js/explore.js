{
'use strict';
const $ = id => document.getElementById(id);
const calm = matchMedia('(prefers-reduced-motion:reduce)');

/* ---------- צבעים: לכל חול ארבעה גוונים, כדי שגרגרים ייראו כמו גרגרים ---------- */
const SAND = {
  ochre: ['#f7a600', '#ffbe2e', '#e39100', '#ffd05c'],
  iron:  ['#cf2318', '#e53e2c', '#b01810', '#f05a44'],
  teal:  ['#00a096', '#16b8ab', '#00857d', '#48cfc0'],
  chalk: ['#fff4e2', '#ffffff', '#f5e0c0', '#ffeacb'],
  violet:['#6b2c91', '#8340ab', '#541f75', '#9a58c4'],
  pink:  ['#ff86a3', '#ff9db4', '#f2708f', '#ffb3c5'],
  plum:  ['#2a0845', '#3a1060', '#1f0535', '#471873']
};
const rgb = h => [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)];
const RGB = Object.fromEntries(Object.entries(SAND).map(([k, v]) => [k, v.map(rgb)]));
const clamp = (v, a, b) => v < a ? a : v > b ? b : v;
const pack = (c, m = 1, a = 255) => (a << 24 | clamp(c[2] * m, 0, 255) << 16 | clamp(c[1] * m, 0, 255) << 8 | clamp(c[0] * m, 0, 255)) >>> 0;
const rng = s => () => { s = s + 0x6D2B79F5 | 0; let t = Math.imul(s ^ s >>> 15, 1 | s); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
const grain = r => r < .5 ? 0 : r < .75 ? 1 : r < .93 ? 2 : 3;

/* ---------- מה נשמר ומה עף: מתוך הטבלה ב-README ---------- */
const FINDS = [
  { c: 'ochre',  name: 'החלטה',         keep: 'החלטה, והנימוק שלה',                       toss: 'סיכום של מה שנעשה בסשן' },
  { c: 'iron',   name: 'מלכודת',        keep: 'מלכודת שכבר הפילה ניסיון, עם הסימפטום שלה', toss: 'התקדמות וסטטוס משימות' },
  { c: 'teal',   name: 'מדידה',         keep: 'מדידה אמיתית ממערכת חיה, עם התאריך',         toss: 'מספרי שורות ומספר טסטים' },
  { c: 'chalk',  name: 'חלופה שנפסלה',  keep: 'חלופה שנשקלה ונפסלה, ולמה',                 toss: 'הסבר של מה שהקוד כבר אומר' },
  { c: 'violet', name: 'מוסכמה',        keep: 'מוסכמה שהסשנים הבאים ממשיכים לפיה',          toss: 'העתקה של קוד שלם' }
];
const TURN = [0, 4, 2, 3, 1];            // סדר הסשנים
const FIRST = [{ f: 2, s: 11, n: .11 }, { f: 3, s: 5, n: .07 }, { f: 1, s: 23, n: .11 }];

/* ---------- בקבוק: צורה, קיבולת, ואיך גרגר מתגלגל עד שהוא נח ---------- */
const SHAPES = {
  round: { neck: .088, cy: .6, ry: .4, rx: .425, p: 2.4, end: .966 },
  tall:  { neck: .07,  cy: .62, ry: .42, rx: .25, p: 4, end: .975 },
  drop:  { neck: .06,  cy: .68, ry: .36, rx: .33, p: 2, end: .97 },
  cube:  { neck: .075, cy: .6, ry: .395, rx: .32, p: 6, end: .97 }
};
const half = (t, s) => {
  const k = Math.abs((t - s.cy) / s.ry);
  const body = k < 1 ? s.rx * Math.pow(1 - Math.pow(k, s.p), 1 / Math.min(s.p, 2.6)) : 0;
  const m = clamp(.5 + .5 * (body - s.neck) / .07, 0, 1);
  return s.neck + (body - s.neck) * m + .07 * m * (1 - m) * .5;
};
class Flask {
  constructor(H, shape = SHAPES.round, ratio = .92) {
    this.s = shape; this.H = Math.round(H); this.W = Math.round(H * ratio); this.cx = this.W / 2;
    const { W, H: h } = this;
    this.hw = new Float32Array(h);
    for (let y = 0; y < h; y++) this.hw[y] = y / h > shape.end ? 0 : half(y / h, shape) * h;
    this.floor = new Int16Array(W).fill(-1); this.ceil = new Int16Array(W); this.cap = 0;
    for (let x = 0; x < W; x++) for (let y = h - 1, run = false; y >= 0; y--) {
      const inside = Math.abs(x + .5 - this.cx) < this.hw[y];
      if (inside && !run) { run = true; this.floor[x] = y; }
      if (inside) { this.ceil[x] = y; if (y > h * .2) this.cap++; }
    }
    this.R = Math.max(...this.hw);
    this.clear();
  }
  clear() { this.top = this.floor.slice(); this.lay = new Uint8Array(this.W * this.H); this.pix = new Uint32Array(this.W * this.H); this.n = 0; }
  aim(layer) {                            // לכל שכבה שתי נקודות מזיגה, ומהן נוצרות הדיונות
    const r = rng(layer.s), m = r() < .5 ? -1 : 1, a = m * (.25 + r() * .55) * this.R, b = -m * (.2 + r() * .6) * this.R, w = .36 + r() * .34;
    return q => this.cx + (q() < w ? a : b) + (q() + q() + q() - 1.5) * this.R * .5;
  }
  drop(x, q) {                            // מחזיר את התא שבו הגרגר נח
    x = clamp(Math.round(x), 0, this.W - 1);
    const open = c => c >= 0 && c < this.W && this.floor[c] >= 0 && this.top[c] >= this.ceil[c];
    if (!open(x)) { let d = 1; while (d < this.W && !open(x - d) && !open(x + d)) d++; if (d >= this.W) return -1; x = open(x - d) ? x - d : x + d; }
    for (let i = 0; i < 500; i++) {
      const y = this.top[x], d = q() < .5 ? 1 : -1; let go = 0;
      for (const e of [d, -d]) if (open(x + e)) { const f = this.top[x + e] - y, g = open(x + 2 * e) ? this.top[x + 2 * e] - y : f; if (f > 1 || f === 1 && (g > 1 || q() < .8) || f === 0 && g > 0 && q() < .7) { go = e; break; } }
      if (!go) break; x += go;
    }
    return this.top[x]-- * this.W + x;
  }
  put(cell, c, li, q) {
    const x = cell % this.W, y = cell / this.W | 0, u = (x + .5 - this.cx) / (this.hw[y] || 1);
    this.lay[cell] = li + 1; this.n++;
    return this.pix[cell] = pack(RGB[c][grain(q())], .7 + .36 * Math.sqrt(Math.max(0, 1 - u * u)) + .05 * u, 128 + q() * 127);
  }
  pour(layer, li) {
    const q = rng(layer.s * 977 + 3), aim = this.aim(layer), c = FINDS[layer.f].c;
    for (let i = Math.round(layer.n * this.cap); i--;) { const k = this.drop(aim(q), q); if (k < 0) break; this.put(k, c, li, q); }
  }
}
const glass = (s, { cork = false, ink = '#2a0845', ratio = .92, tag = '' } = {}) => {
  const W = 1000 * ratio, cx = W / 2, L = [], R = [];
  for (let y = 0; y <= s.end * 1000; y += 12) { const w = half(y / 1000, s) * 1000 + 9; R.push(`${(cx + w).toFixed(1)} ${y}`); L.unshift(`${(cx - w).toFixed(1)} ${y}`); }
  const n = s.neck * 1000 + 9, by = s.end * 1000 + 14, bw = half(s.end, s) * 1000, body = `M${R.join('L')}Q${cx + bw + 4} ${by} ${cx + bw - 26} ${by}H${cx - bw + 26}Q${cx - bw - 4} ${by} ${L.join('L')}`;
  const sh = [];
  for (let y = s.cy - s.ry * .62; y <= s.cy + s.ry * .28; y += .02) sh.push(`${(cx + (half(y, s) * .8) * 1000).toFixed(1)} ${(y * 1000).toFixed(1)}`);
  return `<svg viewBox="0 0 ${W} 1000" aria-hidden="true">
    <ellipse cx="${cx - 40}" cy="${by + 4}" rx="${s.rx * 1050}" ry="22" fill="${ink}" opacity=".22"/>
    <path d="${body}Z" fill="#fff" fill-opacity=".14" stroke="${ink}" stroke-width="13" stroke-linejoin="round"/>
    <path d="M${sh.join('L')}" fill="none" stroke="#fff" stroke-width="24" stroke-linecap="round" opacity=".62"/>
    <path d="M${cx - s.rx * 740} ${s.cy * 1000 + 40}q-8 90 38 170" fill="none" stroke="#fff" stroke-width="12" stroke-linecap="round" opacity=".4"/>
    ${cork ? `<path d="M${cx - n + 14} 60V-34q0-16 16-16h${2 * n - 60}q16 0 16 16V60Z" fill="#d79a5b" stroke="${ink}" stroke-width="13"/><path d="M${cx - n + 40} -14h30m24 26h34" stroke="#a86b32" stroke-width="9" stroke-linecap="round"/>` : ''}
    <rect x="${cx - n - 20}" y="${cork ? 40 : -20}" width="${2 * n + 40}" height="44" rx="20" fill="#fff" fill-opacity=".5" stroke="${ink}" stroke-width="13"/>
    ${tag}</svg>`;
};

/* ---------- הזיכרון של הדף: השכבות נשמרות בדפדפן ---------- */
const KEY = 'ck-sand-v1';
const count = v => Number.isInteger(v) && v >= 0;
const usable = d => d && count(d.mine) && count(d.turn) && Array.isArray(d.layers)      // שמירה פגומה הייתה מפילה את העמוד בכל כניסה
  && d.layers.every(l => l && count(l.f) && l.f < FINDS.length && Number.isFinite(l.s) && l.s > 0 && Number.isFinite(l.n) && l.n > 0 && l.n < .5);
let layers = FIRST.slice(), mine = 0, turn = 0, keeps = false, back = false;
try {
  localStorage.setItem(KEY + '-t', '1'); keeps = localStorage.getItem(KEY + '-t') === '1';
  const d = JSON.parse(localStorage.getItem(KEY));
  if (usable(d)) { layers = d.layers; mine = d.mine; turn = d.turn; back = mine > 0; }
} catch { keeps = false; }
const save = () => { try { localStorage.setItem(KEY, JSON.stringify({ layers, mine, turn })); } catch { keeps = false; } };

/* ---------- הכותרת מחול ---------- */
const hero = document.querySelector('.hero'), cv = $('sand'), gone = $('gone'), jar = $('jar'), cap = $('cap'), endBtn = $('end');
jar.innerHTML = glass(SHAPES.round);
const HOME = 0, CHAT = 1, FIND = 2, FALL = 3, DEAD = 4, FORM = 5;
let cell, GW, GH, buf, bytes, flask, ox, oy, slide = 0, G, phase = 'loading', clock = 0, since = 0, left = 0, cur, aimAt, live = false, ptr = null, stir = 0;

const paint = (() => {                    // כל תא הוא חרוז קטן: אור מלמעלה, צל על הרקע, וניצוץ פה ושם
  const gl = cv.getContext('webgl2', { premultipliedAlpha: true, antialias: false });
  if (!gl) { const c2 = cv.getContext('2d'); cv.style.imageRendering = 'pixelated';
    return { size() { cv.width = GW; cv.height = GH; }, draw() { const im = new ImageData(new Uint8ClampedArray(bytes), GW, GH); for (let i = 3; i < im.data.length; i += 4) if (im.data[i]) im.data[i] = 255; c2.putImageData(im, 0, 0); } }; }
  const sh = (t, s) => { const o = gl.createShader(t); gl.shaderSource(o, s); gl.compileShader(o); return o; };
  const p = gl.createProgram();
  gl.attachShader(p, sh(gl.VERTEX_SHADER, `#version 300 es
out vec2 v;void main(){vec2 q=vec2(gl_VertexID&1,gl_VertexID>>1)*2.;v=vec2(q.x,1.-q.y);gl_Position=vec4(q*2.-1.,0,1);}`));
  gl.attachShader(p, sh(gl.FRAGMENT_SHADER, `#version 300 es
precision highp float;uniform sampler2D s;uniform vec2 g;uniform float t;in vec2 v;out vec4 o;
void main(){vec2 p=v*g;ivec2 c=ivec2(p);vec2 f=fract(p)-.5;vec4 a=texelFetch(s,c,0);
if(a.a<.01){float k=texelFetch(s,c+ivec2(1,-1),0).a>0.?1.:0.;k+=texelFetch(s,c+ivec2(2,-2),0).a>0.?.7:0.;k*=.13;o=vec4(vec3(.165,.03,.27)*k,k);return;}
float seed=fract(a.a*255.*.6180339);vec3 q=a.rgb*(1.+dot(f,vec2(.42,-.62)));q*=1.-.26*smoothstep(.4,.7,length(f));
float z=step(.93,seed)*pow(max(0.,sin(t*1.3+seed*900.)),24.);q+=z*(.9-.9*length(f));o=vec4(q,1);}`));
  gl.linkProgram(p); gl.useProgram(p);
  const u = n => gl.getUniformLocation(p, n), ug = u('g'), ut = u('t');
  gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
  for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.NEAREST);
  for (const k of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, k, gl.CLAMP_TO_EDGE);
  return {
    size() { const d = Math.min(devicePixelRatio || 1, 2); cv.width = Math.round(GW * cell * d); cv.height = Math.round(GH * cell * d); cv.style.width = GW * cell + 'px'; cv.style.height = GH * cell + 'px';
      gl.viewport(0, 0, cv.width, cv.height); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, GW, GH, 0, gl.RGBA, gl.UNSIGNED_BYTE, null); gl.uniform2f(ug, GW, GH); },
    draw(t) { gl.uniform1f(ut, calm.matches ? 0 : t); gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, GW, GH, gl.RGBA, gl.UNSIGNED_BYTE, bytes); gl.drawArrays(gl.TRIANGLES, 0, 3); }
  };
})();

function letters(forming) {               // דוגם את המילים שבכותרת והופך כל נקודה בהן לגרגר
  const h = hero.getBoundingClientRect(), r = gone.getBoundingClientRect(), cs = getComputedStyle(gone);
  const mark = document.createElement('i'); mark.style.cssText = 'display:inline-block;width:0;height:0'; gone.append(mark);
  const base = mark.getBoundingClientRect().bottom - h.top; mark.remove();
  const c = document.createElement('canvas'); c.width = GW; c.height = GH;
  const x = c.getContext('2d', { willReadFrequently: true });
  x.scale(1 / cell, 1 / cell); x.font = `700 ${cs.fontSize} Karantina,"Arial Narrow",Impact,sans-serif`; x.direction = 'rtl'; x.textAlign = 'right'; x.fillText(gone.textContent, r.right - h.left, base);
  const y0 = Math.max(0, (r.top - h.top) / cell - 20 | 0), y1 = Math.min(GH, (r.bottom - h.top) / cell + 30 | 0), px = x.getImageData(0, y0, GW, y1 - y0).data, at = [];
  for (let i = 3, k = 0; i < px.length; i += 4, k++) if (px[i] > 110) at.push(k);
  const N = at.length, q = Math.random, f = FINDS[TURN[turn % 5]], share = clamp(flask.cap * .1 / N, .16, .6);
  cur = { f: TURN[turn % 5], s: 1 + (q() * 1e6 | 0), n: 0 }; aimAt = flask.aim(cur);
  G = { N, x: new Float32Array(N), y: new Float32Array(N), vx: new Float32Array(N), vy: new Float32Array(N), hx: new Float32Array(N), hy: new Float32Array(N), t: new Float32Array(N), col: new Uint32Array(N), st: new Uint8Array(N), find: new Uint8Array(N) };
  at.forEach((k, i) => {
    const hx = k % GW, hy = y0 + (k / GW | 0), hit = q() < share; G.hx[i] = hx; G.hy[i] = hy; G.find[i] = hit;
    G.col[i] = pack(RGB[hit ? f.c : 'plum'][grain(q())], hit ? 1 : .9 + q() * .5, 128 + q() * 127);
    if (forming) { G.st[i] = FORM; G.x[i] = GW + q() * 60; G.y[i] = hy + (q() - .5) * 120; G.t[i] = (GW - hx) / GW * .9 + q() * .35; }
    else { G.x[i] = hx; G.y[i] = hy; }
  });
}
function fit() {                          // Karantina צר מאוד. אם הוא לא נטען, הגופן החלופי רחב ממנו, והכותרת הייתה נחתכת
  const h1 = gone.parentElement, room = h1.clientWidth;
  for (const [e, max] of [[gone, room], [$('stay'), innerWidth > 820 ? room * .56 : room]]) {
    e.style.fontSize = ''; const w = e.offsetWidth;
    if (w > max) e.style.fontSize = Math.floor(parseFloat(getComputedStyle(e).fontSize) * max / w) + 'px';
  }
}
function lay() {                          // מידות, ומזיגה מחדש של מה ששמור
  fit();
  const w = hero.clientWidth, h = hero.clientHeight, b = jar.getBoundingClientRect(), t = hero.getBoundingClientRect();
  cell = w < 700 ? 1.6 : 2.5; GW = Math.ceil(w / cell); GH = Math.ceil(h / cell);
  bytes = new Uint8Array(GW * GH * 4); buf = new Uint32Array(bytes.buffer);
  flask = new Flask(b.height / cell); ox = Math.round((b.left - t.left) / cell); oy = Math.round((b.top - t.top) / cell);
  layers.forEach((l, i) => flask.pour(l, i)); paint.size(); labels(); drawMine();
}
function labels(fresh = -1) {
  jar.querySelectorAll('.tag').forEach(e => e.remove());
  const sum = layers.map(() => [0, 0]);
  for (let y = 0; y < flask.H; y++) for (let x = Math.round(flask.cx + flask.hw[y] * .55), e = flask.cx + flask.hw[y] - 1; x < e; x++) { const l = flask.lay[y * flask.W + x]; if (l) { sum[l - 1][0] += y; sum[l - 1][1]++; } }
  let last = 1e9;
  layers.forEach((l, i) => {
    if (!sum[i][1]) return;
    const y = Math.min(sum[i][0] / sum[i][1] * cell, last - 21); last = y; if (y < 0) return;
    const e = document.createElement('span'); e.className = 'tag' + (i === fresh ? ' new' : ''); e.textContent = FINDS[l.f].name;
    e.style.top = y + 'px'; e.style.left = (flask.cx + flask.hw[clamp(y / cell | 0, 0, flask.H - 1)]) * cell + 10 + 'px'; jar.append(e);
  });
}
const full = () => flask.n > flask.cap * .84;
const offer = () => { endBtn.textContent = full() ? 'הבקבוק מלא. להתחיל נושא חדש' : 'לסיים גם את הסשן הזה'; };
function finish() {                       // הסשן נגמר
  if (phase !== 'alive') return;
  if (full()) return fresh();
  phase = 'ending'; since = clock; endBtn.disabled = true; gone.textContent = 'הסשן נגמר.'; left = 0;
  for (let i = 0; i < G.N; i++) { left += G.find[i]; G.t[i] = since + (GW - G.hx[i]) / GW * 1.25 + Math.random() * .4; }
  cap.textContent = 'הסשן נגמר…'; wake();
}
function settled() {
  let n = 0; for (const v of G.find) n += v;
  cur.n = n / flask.cap; layers = [...layers, cur]; mine++; turn++; save();
  const f = FINDS[cur.f];
  cap.replaceChildren(...[['b', `נשמר: ${f.keep}.`], ['span', `עף ברוח: ${f.toss}.`]].map(([t, s]) => { const e = document.createElement(t); e.textContent = s; return e; }));
  labels(layers.length - 1); drawMine();
  gone.textContent = 'סשן חדש.'; phase = 'forming'; since = clock; letters(!calm.matches); if (calm.matches) phase = 'alive';
  endBtn.disabled = false; offer();
}
function fresh() {                        // הפיך זז: הבקבוק המלא יוצא שמאלה למדף, וריק נכנס מימין
  const go = () => { layers = []; mine = 0; flask.clear(); labels(); save(); drawMine(); endBtn.textContent = 'לסיים את הסשן'; cap.textContent = 'נושא חדש, מסמך חדש. הבקבוק הקודם פינה לו מקום.'; };
  if (calm.matches) { go(); wake(); return; }
  phase = 'swap'; since = clock; endBtn.disabled = true; jar.querySelectorAll('.tag').forEach(e => e.remove()); swap = go; wake();
}
let swap;
const ease = t => t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;

function step() {
  clock += 1 / 60;
  const { N, x, y, vx, vy, hx, hy, t, st, find } = G, nx = ox + flask.cx, ny = oy - 6, nw = flask.hw[4] - 1.5, R = 30, q = Math.random;
  let busy = 0;
  if (phase === 'swap') {
    const k = (clock - since) / .7, off = ox + flask.W + 20; busy = 1;
    if (k < 1) slide = -off * ease(k); else { if (swap) { swap(); swap = null; } slide = (GW - ox) * (1 - ease(Math.min(1, k - 1))) ; if (k >= 2) { slide = 0; phase = 'alive'; endBtn.disabled = false; } }
    jar.style.transform = `translateX(${slide * cell}px)`;
  }
  for (let i = 0; i < N; i++) {
    let s = st[i]; if (s === DEAD) continue;
    if (s === FORM) { if (clock - since < t[i]) { busy = 1; continue; } }
    if ((s === HOME) && phase === 'ending' && clock > t[i]) { s = st[i] = find[i] ? FIND : CHAT; vx[i] = -q() * 1.4; vy[i] = (q() - .65) * 1.6; t[i] = clock; }
    if (s === HOME || s === FORM) {
      const dx = hx[i] - x[i], dy = hy[i] - y[i], k = s === FORM ? .03 : .07;
      if (ptr) { const px = x[i] - ptr.x, py = y[i] - ptr.y, d = px * px + py * py; if (d < R * R) { const m = Math.sqrt(d) || 1, w = (1 - m / R) * 2.6; vx[i] += px / m * w + ptr.vx * .12; vy[i] += py / m * w + ptr.vy * .12; } }
      vx[i] = (vx[i] + dx * k) * .8; vy[i] = (vy[i] + dy * k) * .8; x[i] += vx[i]; y[i] += vy[i];
      if (dx * dx + dy * dy + vx[i] * vx[i] < .05) { if (!ptr) { x[i] = hx[i]; y[i] = hy[i]; vx[i] = vy[i] = 0; } if (s === FORM) st[i] = HOME; } else busy = 1;
      continue;
    }
    busy = 1; const age = clock - t[i];
    if (s === CHAT) {
      const n = Math.sin(y[i] * .045 + clock * 2.1) + Math.sin(x[i] * .03 - clock * 1.4 + y[i] * .02);
      vx[i] += -.075 - q() * .05; vy[i] += n * .05 + .012; vx[i] *= .985; vy[i] *= .965; x[i] += vx[i]; y[i] += vy[i];
      if (x[i] < -2 || y[i] < -2 || y[i] > GH || q() < (age > 1.1 ? .022 : 0)) st[i] = DEAD;
    } else if (s === FIND) {
      const dx = nx - x[i], dy = ny - 10 - y[i], r = Math.sqrt(dx * dx + dy * dy) || 1, pull = Math.min(9, 1 + age * 4.2), spin = Math.min(4.6, r * .044) * Math.max(0, 1.15 - age * .5);
      vx[i] += ((dx / r * pull + dy / r * spin) - vx[i]) * .085; vy[i] += ((dy / r * pull - dx / r * spin) - vy[i]) * .085; x[i] += vx[i]; y[i] += vy[i];
      if (r < 9 + age * 2 || age > 4) { st[i] = FALL; x[i] = nx + (q() + q() - 1) * nw; y[i] = ny; vy[i] = 1.6 + q(); hx[i] = aimAt(q); }
    } else {
      vy[i] = Math.min(5, vy[i] + .13); y[i] += vy[i];
      const fy = y[i] - oy | 0, w = fy > 0 && fy < flask.H ? flask.hw[fy] : nw;
      if (fy > flask.H * .17) x[i] += (hx[i] + ox - x[i]) * .055;
      x[i] = clamp(x[i], nx - w + 1.5, nx + w - 1.5);
      const cx = clamp(x[i] - ox | 0, 0, flask.W - 1);
      if (fy >= flask.top[cx] || fy >= flask.H - 2) { const k = flask.drop(cx, q); if (k >= 0) flask.put(k, FINDS[cur.f].c, layers.length, q); st[i] = DEAD; left--; }
    }
  }
  if (phase === 'ending' && left <= 0 && clock - since > 2.2) settled();
  if (phase === 'forming' && clock - since > 1.3) phase = 'alive';
  if (ptr) { ptr.vx *= .8; ptr.vy *= .8; }
  stir = busy;
}
function draw() {
  buf.fill(0);
  const s = Math.round(slide), F = flask;
  for (let y = 0; y < F.H; y++) { const gy = y + oy; if (gy < 0 || gy >= GH) continue; for (let x = 0, k = y * F.W; x < F.W; x++, k++) { const c = F.pix[k]; if (c) { const gx = x + ox + s; if (gx >= 0 && gx < GW) buf[gy * GW + gx] = c; } } }
  for (let i = 0; i < G.N; i++) { const st = G.st[i]; if (st === DEAD || st === FORM && clock - since < G.t[i]) continue; const x = Math.round(G.x[i]), y = Math.round(G.y[i]); if (x >= 0 && x < GW && y >= 0 && y < GH) buf[y * GW + x] = G.col[i]; }
  paint.draw(performance.now() / 1000);
}
let raf = 0, prev = 0, acc = 0, tick = 0;
function loop(now) {
  raf = 0; if (!live) return;
  acc = Math.min(acc + (now - prev) / 1000, .05); prev = now; let k = 0;
  while (acc >= 1 / 60 - .0005 && k++ < 3) { step(); acc -= 1 / 60; }
  if (stir || ptr || ++tick % 3 === 0) draw();        // במנוחה מספיק ניצוץ ב-20 פריימים בשנייה
  if (!calm.matches || stir) raf = requestAnimationFrame(loop);
}
function wake() { if (!live) return; if (calm.matches) { instant(); draw(); return; } if (!raf) { prev = performance.now(); raf = requestAnimationFrame(loop); } }
function instant() {                      // בהפחתת תנועה השכבה פשוט מופיעה
  if (phase !== 'ending') return; const q = Math.random;
  for (let i = 0; i < G.N; i++) if (G.find[i]) { const k = flask.drop(aimAt(q), q); if (k >= 0) flask.put(k, FINDS[cur.f].c, layers.length, q); }
  settled();
}

/* ---------- אצבע בחול ---------- */
const at = e => { const r = hero.getBoundingClientRect(); return { x: (e.clientX - r.left) / cell, y: (e.clientY - r.top) / cell }; };
let down = null;
hero.addEventListener('pointermove', e => { if (!live) return; const p = at(e); ptr = { ...p, vx: ptr ? p.x - ptr.x : 0, vy: ptr ? p.y - ptr.y : 0 }; wake(); }, { passive: true });
hero.addEventListener('pointerdown', e => { if (!live) return; down = e.target === gone ? [e.clientX, e.clientY] : null; ptr = { ...at(e), vx: 0, vy: 0 }; wake(); }, { passive: true });
for (const n of ['pointerleave', 'pointercancel']) hero.addEventListener(n, () => { ptr = null; down = null; });
hero.addEventListener('pointerup', e => { if (e.pointerType !== 'mouse') ptr = null; if (down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) < 8) finish(); down = null; });
endBtn.addEventListener('click', finish);

/* ---------- הבקבוק שלכם, בסוף הדף ---------- */
const bottle = (host, shape, list, H, ratio, opt) => {
  const f = new Flask(H, shape, ratio); list.forEach((l, i) => f.pour(l, i));
  const c = document.createElement('canvas'); c.width = f.W; c.height = f.H;
  const b = new Uint8ClampedArray(f.pix.buffer); for (let i = 3; i < b.length; i += 4) if (b[i]) b[i] = 255;
  c.getContext('2d').putImageData(new ImageData(b, f.W, f.H), 0, 0);
  host.innerHTML = glass(shape, { ...opt, ratio }); host.prepend(c);
};
function drawMine() {
  bottle($('mine'), SHAPES.round, layers, Math.max(120, Math.round($('mine').clientHeight / 2.2)), .92, { cork: true, ink: '#fff4e2' });
  const n = mine === 1 ? 'נוספה לו שכבה אחת' : `נוספו לו ${mine} שכבות`;
  $('keep').textContent = (mine ? `זה הבקבוק שלכם. מאז שהגעתם ${n}.` : 'זה הבקבוק מראש הדף. כל סשן שתסיימו שם יוסיף לו שכבה.') + (keeps && mine ? ' תסגרו את הדף ותחזרו מאוחר יותר מאותו דפדפן, וכל השכבות יחכו לכם כאן.' : '');
}

/* ---------- גבולות בין שכבות: דיונות של גרגרים ---------- */
function edges() {
  document.querySelectorAll('.edge').forEach((c, n) => {
    const w = c.width = Math.ceil(c.clientWidth / 2.5), h = c.height = Math.ceil(c.clientHeight / 2.5), x = c.getContext('2d'), im = x.createImageData(w, h), b = new Uint32Array(im.data.buffer), q = rng(n * 71 + 9), d = c.dataset;
    const p = [q() * 9, q() * 9, q() * 9], wave = (i, a) => Math.sin(i / w * 5.2 + p[0] + a) * .5 + Math.sin(i / w * 11 + p[1] - a) * .24 + Math.sin(i / w * 23 + p[2]) * .08;
    for (let i = 0; i < w; i++) {
      const up = d.a2 && i < w / 2 && innerWidth > 820 ? d.a2 === 'violet' ? 'violet' : d.a2 : d.a;    // מעל הגבול יכולים להיות שני צבעים זה לצד זה
      const top = h * (.4 + wave(i, 0) * .3), bot = Math.max(top + h * .07, h * (.62 + wave(i, .9) * .3));
      for (let j = 0; j < h; j++) {
        const e = j + (q() + q() - 1) * 5, k = e < top ? up : e < bot ? d.mid : d.b, far = Math.max(top - j, j - bot, 0), near = Math.exp(-far / (h * .1)) * Math.min(1, Math.min(j, h - 1 - j) / (h * .1));
        b[j * w + i] = pack(RGB[k][q() < near ? grain(q()) : 0]);
      }
    }
    x.putImageData(im, 0, 0);
  });
}

/* ---------- המדף ---------- */
const DOCS = [
  { t: 'Billing', s: 'round', w: 1, l: [[1, 7, .2], [0, 31, .24], [3, 12, .16], [1, 44, .12]], d: [[0, 'מחייבים רק אחרי אישור מספק הסליקה, כי ניסיון חוזר חייב לקוח פעמיים.'], [1, 'ה-webhook מגיע לפעמים לפני שההזמנה נשמרה. הסימפטום: חיוב בלי הזמנה.'], [3, 'לשמור סכומים כמספר עשרוני. נפסל בגלל שגיאות עיגול.']] },
  { t: 'התחברות', s: 'tall', w: .62, l: [[4, 3, .2], [2, 18, .26], [3, 9, .1], [4, 27, .2]], d: [[0, 'הטוקן מתחדש בשרת ולא בדפדפן, כדי שלא יישאר אצל המשתמש.'], [2, 'כניסה ראשונה לוקחת 1.8 שניות. נמדד על המערכת החיה, לא מקומית.'], [4, 'כל בדיקת הרשאה עוברת דרך פונקציה אחת.']] },
  { t: 'מסד נתונים', s: 'drop', w: .8, l: [[2, 6, .22], [3, 14, .14], [1, 29, .24], [2, 40, .14]], d: [[1, 'בניית אינדקס בשעות היום האטה את כל האתר. עושים את זה בלילה.'], [2, 'השאילתה של עמוד הבית: 40 אלפיות שנייה עם האינדקס, 900 בלעדיו.'], [3, 'מסד נפרד לכל לקוח. נפסל, כי כל שינוי מבנה היה הופך לעשרות שינויים.']] },
  { t: 'ממשק', s: 'cube', w: .78, l: [[3, 8, .16], [4, 21, .2], [1, 13, .18], [2, 33, .22]], d: [[4, 'צבעים מגיעים רק ממשתני הערכה, אף פעם לא קבועים בקוד.'], [1, 'בעברית, translateX לא מתהפך לבד. הסימפטום: תפריט שנכנס מהצד הלא נכון.'], [0, 'בטלפון החלון נפתח מלמטה, כי המקלדת הסתירה את כפתור השמירה.']] }
];
const shelf = document.querySelector('.shelf');
const open = i => {
  shelf.querySelectorAll('button').forEach((b, k) => { b.setAttribute('aria-selected', k === i); b.tabIndex = k === i ? 0 : -1; });
  $('doc').innerHTML = DOCS[i].d.map(([f, t]) => `<div style="--c:${SAND[FINDS[f].c][0]}"><h3>${FINDS[f].name}</h3><p>${t}</p></div>`).join('');
};
shelf.innerHTML = DOCS.map((d, i) => `<button type="button" role="tab" id="d${i}" aria-controls="doc" style="flex-basis:${d.w * 270}px"><strong>${d.t}</strong><span class="flask" style="aspect-ratio:${d.w}"></span></button>`).join('');
function stock() { shelf.querySelectorAll('.flask').forEach((e, i) => { const d = DOCS[i]; bottle(e, SHAPES[d.s], d.l.map(([f, s, n]) => ({ f, s, n })), Math.max(70, Math.round(e.clientHeight / 2.2)), d.w, { cork: true }); }); }
shelf.addEventListener('click', e => { const b = e.target.closest('button'); if (b) open(+b.id.slice(1)); });
shelf.addEventListener('keydown', e => { const d = { ArrowLeft: 1, ArrowRight: -1 }[e.key]; if (!d) return; e.preventDefault(); const i = (+document.activeElement.id.slice(1) + d + DOCS.length) % DOCS.length; open(i); $('d' + i).focus(); });

/* ---------- העתקה וחותמת ---------- */
document.querySelectorAll('.copy').forEach(b => b.addEventListener('click', async () => {
  const u = b.querySelector('u'); let ok = true;
  try { await navigator.clipboard.writeText(b.querySelector('span').textContent); } catch { ok = false; const r = document.createRange(); r.selectNodeContents(b.querySelector('span')); const s = getSelection(); s.removeAllRanges(); s.addRange(r); }
  u.textContent = ok ? 'הועתק' : 'הטקסט מסומן, אפשר להעתיק'; b.classList.remove('is-copied'); void b.offsetWidth; if (ok) b.classList.add('is-copied');
  setTimeout(() => { u.textContent = 'להעתיק את ההנחיה'; b.classList.remove('is-copied'); }, 2400);
}));
$('stamp').addEventListener('click', e => { e.currentTarget.classList.add('off'); e.currentTarget.disabled = true; $('stampsay').textContent = 'ירדה. בפתק אמיתי היא חוזרת רק אם הסוכן החליט שוב בלעדיכם.'; });

/* ---------- יוצאים לדרך ---------- */
edges(); stock(); open(0);
const fonts = Promise.race([document.fonts.load('700 100px Karantina', 'הסשן נגמר.'), new Promise(r => setTimeout(r, 2500))]);
fonts.catch(() => {}).then(() => {
  if (back) { gone.textContent = 'סשן חדש.'; cap.textContent = 'חזרתם, והשכבות מהפעם הקודמת עדיין כאן. בשביל זה יש בקבוק.'; }
  lay(); letters(false); if (back) offer();
  gone.classList.add('sandy'); live = true; phase = 'alive'; endBtn.disabled = false; draw(); wake();      // עד כאן אין בקבוק לסיים אליו, והכפתור כבוי מהתבנית
  const seen = new IntersectionObserver(([e]) => { live = e.isIntersecting; if (live) wake(); }); seen.observe(hero);
  if (!back && !calm.matches) setTimeout(() => { if (live && phase === 'alive' && !mine) finish(); }, 1700);
  let w = innerWidth, h = innerHeight, late = 0;
  addEventListener('resize', () => { clearTimeout(late); late = setTimeout(() => {
    if (innerWidth === w && Math.abs(innerHeight - h) < 140) return; w = innerWidth; h = innerHeight;
    if (phase === 'ending') settled(); else if (swap) { swap(); swap = null; }      // באמצע תנועה: מה שהלחיצה ביקשה נשמר, ומדלגים לסוף
    phase = 'alive'; endBtn.disabled = false; slide = 0; jar.style.transform = '';
    lay(); letters(false); if (mine) offer(); edges(); stock(); draw(); wake();
  }, 220); });
});
}
