/* עמוד השיטה (/topic-doc): המיון, המפה והצ'קליסט. התיעוד: docs/webapp/topic-doc-page.rst. */
(function(){
"use strict";
/* ================= תוכן ================= */
var ROWS = {
  decision:{label:"החלטה והסיבה שלה", text:"טוקן ל־30 יום עם רענון שקט, כדי לא לזרוק משתמשים באמצע עבודה."},
  trap:{label:"מלכודת שכבר נפלו בה", text:"שעון השרת מפגר ב־5 דקות. מוסיפים מרווח של 10 דקות בבדיקת התוקף."},
  rejected:{label:"דרך שנפסלה ולמה", text:"קוד חד־פעמי במייל. המיילים הגיעו באיחור ומשתמשים נטשו."}
};
var NEW_ROW = {kind:"trap", label:"מלכודת", text:"הרענון השקט נכשל כששתי לשוניות מרעננות יחד. רק אחת מרעננת, והשנייה מחכה לה."};
var ITEMS = [
  {what:"שיניתי את צבע כפתור ההתחברות לכחול כהה יותר.",
   no:"צבע של כפתור לא ישנה איך הסשן הבא יפעל. זה רעש, אפשר לדלג.", ok:"נשאר בחוץ. צבע של כפתור הוא רעש."},
  {kind:"decision", what:"הוחלט: טוקן ההתחברות תקף ל־30 יום, עם רענון שקט ברקע.", why:"כי משתמשים נזרקו החוצה באמצע עבודה.",
   no:"בלי השורה הזו הסוכן הבא יקצר את התוקף שוב. שווה לשמור.", ok:"נכתב במסמך. הסוכן הבא לא יקצר את התוקף."},
  {kind:"trap", what:"התגלה: שעון השרת מפגר ב־5 דקות, ולכן טוקן חדש נדחה כאילו עוד לא נכנס לתוקף.", why:"התיקון: מרווח של 10 דקות בבדיקת התוקף.",
   no:"בלי השורה הזו הסוכן הבא ייפול לאותה מלכודת. שווה לשמור.", ok:"נכתב במסמך. המלכודת הזו מסומנת."},
  {what:"תיקנתי שגיאת כתיב במסך ההתחברות.",
   no:"התיקון כבר בקוד, והסשן הבא לא צריך לדעת עליו. אפשר לדלג.", ok:"נשאר בחוץ. התיקון כבר בקוד."},
  {kind:"rejected", what:"נוסתה ונפסלה: כניסה עם קוד חד־פעמי במייל.", why:"המיילים הגיעו באיחור, ומשתמשים נטשו באמצע.",
   no:"בלי השורה הזו הסוכן הבא יציע את זה שוב. שווה לשמור.", ok:"נכתב במסמך. אף סוכן לא יציע את זה שוב."},
  {what:"הרצתי את הבדיקות בסוף הסשן. כולן עברו.",
   no:"זה סיכום של הסשן, לא ידע על הנושא. אפשר לדלג.", ok:""}
];
var TRIP = {
  without:{title:"עבר חודש. סוכן חדש, בלי מסמך", end:"שלוש טעויות, וכולן כבר קרו פעם", stops:[
    {t:"כבר נפסל", p:"הוא מציע כניסה עם קוד חד־פעמי במייל."},
    {t:"אותה מלכודת", p:"הוא בודק תוקף בלי מרווח שעון, וטוקנים חדשים נדחים."},
    {t:"הפוך ממה שהוחלט", p:"הוא מקצר את תוקף הטוקן, ומשתמשים נזרקים עוד יותר."}]},
  "with":{title:"אותה משימה, הפעם עם המסמך", end:"הסוכן שכח. המסמך זכר.", stops:[
    {t:"לא נכנס לשם", p:"קוד במייל כבר נפסל, אז הוא ממשיך הלאה."},
    {t:"עוקף", p:"הוא מוסיף מרווח שעון מההתחלה."},
    {t:"ממשיך מההחלטה", p:"הטוקן נשאר ל־30 יום, והוא בודק למה הרענון השקט נכשל."}]}
};

/* ================= עזרים ================= */
var $ = function(id){ return document.getElementById(id); };
var calm = matchMedia("(prefers-reduced-motion: reduce)");
var narrow = matchMedia("(max-width:640px)");
var wait = function(ms){ return new Promise(function(r){ setTimeout(r, ms); }); };
var OUT = "cubic-bezier(.16,1,.3,1)", IO = "cubic-bezier(.6,0,.2,1)";
/* שלא ישבור שורה אחרי מקף: ״חד־פעמי״, ״ל־30״ */
function nb(t){ return (t||"").replace(/־/g,"־\u2060"); }
function icon(n){ return '<svg class="ic" aria-hidden="true"><use href="#i-'+n+'"/></svg>'; }
function sg(n){ return '<svg class="sg" aria-hidden="true"><use href="#sg-'+n+'"/></svg>'; }
function anim(el, frames, opts){
  if(calm.matches || !el.animate) return Promise.resolve();
  var a = el.animate(frames, opts);
  return a.finished.then(function(){ return a; }, function(){});
}

/* ================= מעבר בין שלבים ================= */
var stages = [0,1,2,3].map(function(n){ return $("stage"+n); });
var here = 0;
function goTo(n){
  stopTrip(); stopRoutine();
  document.body.style.setProperty("--from", n < here ? "40px" : "-40px");
  here = n;
  stages.forEach(function(s,i){ s.hidden = i !== n; s.classList.remove("enter"); });
  $("bar").hidden = n === 0;
  document.body.classList.toggle("on-map", n === 2);
  Array.prototype.forEach.call($("steps").children, function(li,i){
    var done = i+1 < n;
    li.className = done ? "done" : i+1 === n ? "on" : "";
    li.querySelector("b").innerHTML = done ? icon("check") : i+1;
    if(i+1 === n) li.setAttribute("aria-current","step"); else li.removeAttribute("aria-current");
  });
  window.scrollTo(0,0);
  if(n > 0){
    void stages[n].offsetWidth;
    stages[n].classList.add("enter");
    var h = stages[n].querySelector("#play[hidden] ~ #done1 h2") || stages[n].querySelector("h2");
    h.focus({preventScroll:true});
  }
  if(n === 1) shape();
  if(n === 2) trip("without");
  if(n === 3) routine();
}
$("go1").onclick = function(){ goTo(1); };
$("go2").onclick = function(){ goTo(2); };
$("back").onclick = function(){ goTo(here-1); };

/* ================= שלב 1 ================= */
function rowHtml(kind, label, text, extra){
  return sg(kind)+'<div><strong>'+label+(extra||"")+'</strong><div class="txt"><span>'+nb(text)+'</span></div></div>';
}
var rowEl = {};
Object.keys(ROWS).forEach(function(k){
  var li = document.createElement("li");
  li.className = "row empty";
  li.innerHTML = rowHtml(k, ROWS[k].label, ROWS[k].text);
  li.querySelector(".txt").setAttribute("aria-hidden","true");
  $("rows1").appendChild(li); rowEl[k] = li;
  var li3 = document.createElement("li");
  li3.className = "row"; li3.innerHTML = rowHtml(k, ROWS[k].label, ROWS[k].text);
  $("rows3").appendChild(li3);
});

var sign = $("sign"), at = 0, busy = false;
$("ticks").innerHTML = ITEMS.map(function(){ return '<i aria-hidden="true"></i>'; }).join("") + "<span></span>";
var tickEls = $("ticks").querySelectorAll("i"), tickText = $("ticks").querySelector("span");

/* קו המתאר של השלט: מלבן מעוגל עם חוד שמצביע שמאלה, אל המסמך */
function outline(w, h, tip, r, dx, dy){
  var p = [[tip,0],[w,0],[w,h],[tip,h],[0,h/2]], d = "";
  p.forEach(function(v,i){
    var a = p[(i+p.length-1)%p.length], b = p[(i+1)%p.length];
    var toward = function(q){ var x=q[0]-v[0], y=q[1]-v[1], l=Math.hypot(x,y), k=Math.min(r,l/2)/l; return (v[0]+x*k+dx).toFixed(1)+" "+(v[1]+y*k+dy).toFixed(1); };
    d += (i?"L":"M")+toward(a)+"Q"+(v[0]+dx).toFixed(1)+" "+(v[1]+dy).toFixed(1)+" "+toward(b);
  });
  return d+"Z";
}
function shape(){
  var w = sign.offsetWidth, h = sign.offsetHeight; if(!w) return;
  var tip = narrow.matches ? 30 : 48;
  $("faceOut").setAttribute("d", outline(w,h,tip,16,0,0));
  $("faceIn").setAttribute("d", outline(w-13,h-10,tip-3,11,8,5));
}
if(window.ResizeObserver) new ResizeObserver(shape).observe(sign);

function show(i){
  var it = ITEMS[i];
  $("what").textContent = nb(it.what); $("why").textContent = nb(it.why);
  tickEls.forEach(function(t,j){ t.classList.toggle("now", j === i); });
  tickText.textContent = "קרה בסשן: "+(i+1)+" מתוך "+ITEMS.length;
  shape();
}
show(0);

function note(cls, ic, text){
  var n = $("note"); n.className = "note "+cls; n.innerHTML = (ic?icon(ic):"")+"<span>"+text+"</span>";
}
/* השלט הבא מתקרב מרחוק, כמו בנסיעה */
function approach(){
  return anim(sign, [{transform:"translateY(-46px) scale(.22)",opacity:0},{opacity:1,offset:.35},{transform:"none",opacity:1}], {duration:620,easing:OUT});
}
function fillRow(kind){
  var li = rowEl[kind];
  li.classList.remove("empty"); li.classList.add("stamp");
  li.querySelector(".txt").removeAttribute("aria-hidden");
  var d = $("doc1"); d.classList.remove("hit"); void d.offsetWidth; d.classList.add("hit");
}
function decide(save, from){
  if(busy || at >= ITEMS.length) return;
  var it = ITEMS[at], start = from || "none";
  armed(false);
  if(save !== !!it.kind){
    note("no","", it.no);
    sign.style.transform = "";
    if(from) anim(sign,[{transform:from},{transform:"none"}],{duration:420,easing:OUT});
    else anim(sign,[{transform:"none"},{transform:"translateX(12px)"},{transform:"translateX(-12px)"},{transform:"translateX(8px)"},{transform:"translateX(-5px)"},{transform:"none"}],{duration:430});
    return;
  }
  busy = true;
  var leave;
  if(save){
    var s = sign.getBoundingClientRect(), t = rowEl[it.kind].getBoundingClientRect(), m = new DOMMatrix(start === "none" ? "" : getComputedStyle(sign).transform);
    var x = t.left+t.width/2-(s.left+s.width/2)+m.e, y = t.top+t.height/2-(s.top+s.height/2)+m.f, k = Math.max(.25, t.width/s.width*.8);
    /* מרכז הסיבוב של השלט יושב מתחתיו, ולכן מתקנים את הגובה לפי הכיווץ */
    y += sign.offsetHeight*.8*(k-1);
    leave = anim(sign,[{transform:start,opacity:1},{opacity:1,offset:.7},{transform:"translate("+x+"px,"+y+"px) scale("+k+")",opacity:0}],{duration:560,easing:IO,fill:"forwards"});
    setTimeout(function(){ fillRow(it.kind); }, calm.matches ? 0 : 440);
  } else {
    /* דילוג: חולפים על פני השלט והוא יוצא הצידה */
    leave = anim(sign,[{transform:start,opacity:1},{opacity:1,offset:.45},{transform:"translateX(70vw) scale(1.5) rotate(5deg)",opacity:0}],{duration:460,easing:"cubic-bezier(.5,0,.9,.4)",fill:"forwards"});
  }
  tickEls[at].classList.remove("now");
  tickEls[at].classList.add(it.kind || "left");
  note(save ? "ok" : "", save ? "check" : "skip", it.ok);
  leave.then(function(a){
    sign.style.transform = "";
    at++;
    if(at >= ITEMS.length){ if(a) a.cancel(); finish(); busy = false; return; }
    show(at);
    if(a) a.cancel();
    $("say").textContent = ITEMS[at].what+" "+(ITEMS[at].why||"");
    approach();
    busy = false;
  });
}
function finish(){
  var focusIn = $("play").contains(document.activeElement);
  $("play").hidden = true; $("done1").hidden = false; $("done1").parentNode.classList.add("done"); $("stage1").classList.remove("sorting");
  if(focusIn) $("t1b").focus({preventScroll:true});
  anim($("done1"),[{opacity:0,transform:"translateY(18px)"},{opacity:1,transform:"none"}],{duration:480,easing:OUT});
  if(calm.matches) return;
  /* פרץ אחד, ואז שקט */
  var d = $("doc1"), colors = ["#1F5FD0","#D62B39","#2F3A44","#FF8B1F"];
  for(var i=0;i<16;i++) (function(i){
    var p = document.createElement("i"), ang = i/16*360, far = 210+(i%3)*60;
    p.className = "spark"; p.style.background = colors[i%4]; d.appendChild(p);
    p.animate([{transform:"rotate("+ang+"deg) translateY(-120px) scaleY(.3)",opacity:0},{opacity:1,offset:.3},{transform:"rotate("+ang+"deg) translateY(-"+(far+90)+"px)",opacity:0}],{duration:850,easing:OUT}).onfinish = function(){ p.remove(); };
  })(i);
}
function armed(on){ $("doc1").classList.toggle("armed", on); }
$("keep").onclick = function(){ decide(true); };
$("skip").onclick = function(){ decide(false); };
["pointerenter","focus"].forEach(function(e){ $("keep").addEventListener(e, function(ev){ if(ev.type === "focus" ? $("keep").matches(":focus-visible") : ev.pointerType === "mouse") armed(true); }); });
["pointerleave","blur"].forEach(function(e){ $("keep").addEventListener(e, function(){ armed(false); }); });

/* גרירה: שמאלה למסמך, ימינה החוצה */
var drag = null;
sign.addEventListener("pointerdown", function(e){
  if(busy || e.button) return;
  drag = {x:e.clientX, dx:0}; sign.setPointerCapture(e.pointerId); sign.classList.add("held");
});
sign.addEventListener("pointermove", function(e){
  if(!drag) return;
  drag.dx = e.clientX-drag.x;
  sign.style.transform = "translateX("+drag.dx+"px) rotate("+(drag.dx*.015)+"deg)";
  armed(drag.dx < -70); $("skip").classList.toggle("pressed", drag.dx > 70); $("keep").classList.toggle("pressed", drag.dx < -70);
});
function drop(e){
  if(!drag) return;
  var dx = drag.dx, from = sign.style.transform; drag = null;
  sign.classList.remove("held"); $("skip").classList.remove("pressed"); $("keep").classList.remove("pressed");
  if(e.type === "pointerup" && Math.abs(dx) > 70) return decide(dx < 0, from);
  armed(false); sign.style.transform = "";
  if(dx) anim(sign,[{transform:from},{transform:"none"}],{duration:380,easing:OUT});
}
sign.addEventListener("pointerup", drop);
sign.addEventListener("pointercancel", drop);

/* ================= שלב 2: מפה ================= */
var MAPS = {
  wide:{box:"0 0 1200 372", road:46, side:34, puck:23, doc:[1062,34,1], start:[1118,286], flag:[70,84], sign:66,
    a:"M1118 286C1060 310 1000 306 930 290", dead:"M930 290C872 276 862 200 862 100", b0:"M930 290C860 274 780 262 700 232",
    pit:"M700 232C670 221 640 208 610 196", b1:"M610 196C580 184 550 174 520 166", round:"M700 232C668 220 670 288 614 288S562 181 520 166",
    c:"M520 166C480 156 450 152 410 150", wrong:"M410 150C330 148 330 300 236 306", good:"M410 150C320 148 228 132 138 107", tip:"M138 107L70 86",
    wall:[862,92,0], hole:[610,196], sac:[218,307], signs:{rejected:[958,190],trap:[738,128],decision:[420,56]}, miss:[[862,54],[640,142],[150,307]],
    label:[92,150], land:["M-10 190C60 150 150 210 140 270S40 380-20 340-70 230-10 190Z","M440 286C490 240 560 318 660 312S842 306 830 334 560 352 470 342 402 324 440 286Z","M960 60C1010 50 1040 100 1010 140S920 160 915 120 930 66 960 60Z","M180 40C240 10 330 20 340 60S250 110 200 96 140 60 180 40Z"],
    houses:[[1000,206,-6],[1032,176,-6],[770,40,8],[806,62,8],[560,60,14],[526,84,14],[330,234,-20],[60,250,5],[96,226,5]],
    trees:[[720,322],[742,330],[700,336],[1010,100],[1030,86],[330,40],[352,52],[312,58],[180,210],[160,226],[960,352],[984,346],[480,320]]},
  tall:{box:"0 0 360 660", road:38, side:28, puck:18, doc:[118,8,.72], start:[312,60], face:90, flag:[306,626], sign:52,
    a:"M312 60C318 104 312 136 300 172", dead:"M300 172C288 204 262 208 232 208", b0:"M300 172C290 216 300 262 306 300",
    pit:"M306 300C309 320 308 336 306 356", b1:"M306 356C304 376 300 392 298 410", round:"M306 300C311 326 236 312 236 358S292 384 298 410",
    c:"M298 410C296 432 294 446 292 466", wrong:"M292 466C288 506 262 522 236 524", good:"M292 466C296 510 306 536 306 570", tip:"M306 570V622",
    wall:[224,208,90], hole:[306,356], sac:[224,524], signs:{rejected:[256,132],trap:[250,266],decision:[236,452]}, miss:[[242,170],[262,356],[184,524]],
    label:[222,632], land:["M-20 60C80 40 170 80 150 130S-10 170-40 150Z","M-30 400C60 380 130 420 110 470S-20 500-40 480Z"], houses:[[30,96,-6],[62,82,-6],[40,440,8]], trees:[[110,110],[126,122],[84,430],[340,250],[344,440]]}
};
var NS = "http://www.w3.org/2000/svg", M, svgEl = $("mapSvg"), run = 0, mode = "without";
function S(tag, attrs, parent){ var e = document.createElementNS(NS, tag); for(var k in attrs) e.setAttribute(k, attrs[k]); (parent||svgEl).appendChild(e); return e; }
function signAt(kind, p, size, parent, pole){
  var g = S("g",{"class":"g-sign"},parent);
  if(pole) S("path",{d:"M"+p[0]+" "+(p[1]+size*.4)+"v"+size*.95,stroke:"#8A9791","stroke-width":7,"stroke-linecap":"round"},g);
  S("use",{href:"#sg-"+kind,x:p[0]-size/2,y:p[1]-size/2,width:size,height:size},g);
  return g;
}
function draw(withDoc){
  M = narrow.matches ? MAPS.tall : MAPS.wide;
  svgEl.innerHTML = ""; svgEl.setAttribute("viewBox", M.box);
  M.land.forEach(function(d){ S("path",{d:d,fill:"var(--land-2)"}); });
  M.houses.forEach(function(h){ S("rect",{x:h[0]-13,y:h[1]-10,width:26,height:20,rx:3,fill:"var(--land-3)",transform:"rotate("+h[2]+" "+h[0]+" "+h[1]+")"}); });
  M.trees.forEach(function(t,i){ S("circle",{cx:t[0],cy:t[1],r:7+i%3*2,fill:"var(--land-3)"}); });
  [["round",M.side],["dead",M.side],["wrong",M.side],["a",M.road],["b0",M.road],["pit",M.road],["b1",M.road],["c",M.road],["good",M.road],["tip",M.road]].forEach(function(r){ S("path",{d:M[r[0]],"class":"asph","stroke-width":r[1]}); });
  S("circle",{cx:M.sac[0],cy:M.sac[1],r:M.road*.78,fill:"var(--asphalt)"});
  ["a","b0","pit","b1","c","good","tip","dead","wrong","round"].forEach(function(k){ S("path",{d:M[k],"class":"dash"}); });
  /* מחסום בסוף הדרך שנפסלה */
  var w = S("g",{transform:"translate("+M.wall[0]+" "+M.wall[1]+") rotate("+M.wall[2]+")"}), W = M.side+26;
  S("rect",{x:-W/2,y:-9,width:W,height:18,rx:5,fill:"#fff"},w);
  for(var i=0;i<3;i++) S("rect",{x:-W/2+6+i*(W/3),y:-9,width:W/6,height:18,fill:"#D62B39"},w);
  /* הבור */
  var h = S("g",{transform:"translate("+M.hole[0]+" "+M.hole[1]+")"}), r = M.road*.42;
  S("path",{d:"M"+-r*1.25+" 2L"+-r*.8+" "+-r*.7+"L"+-r*.1+" "+-r*.62+"L"+r*.5+" "+-r*.86+"L"+r*1.2+" "+-r*.2+"L"+r*.9+" "+r*.62+"L"+r*.1+" "+r*.8+"L"+-r*.7+" "+r*.7+"Z",fill:"#12181C",stroke:"#8E9AA0","stroke-width":4,"stroke-linejoin":"round"},h);
  M.trails = S("g",{});
  /* יעד */
  var f = S("g",{transform:"translate("+M.flag[0]+" "+M.flag[1]+")"});
  S("circle",{r:M.road*.62,fill:"var(--ok)"},f);
  S("path",{d:"M5 13V-13M5 -12H-11l4 5.500-4 5.500H5",fill:"none",stroke:"#fff","stroke-width":3.6,"stroke-linejoin":"round","stroke-linecap":"round"},f);
  S("text",{x:M.label[0],y:M.label[1]}).textContent = "ההתחברות תוקנה";
  /* המסמך שליד נקודת היציאה */
  var d = S("g",{transform:"translate("+M.doc[0]+" "+M.doc[1]+") scale("+M.doc[2]+")"});
  if(withDoc){
    S("path",{d:"M0 0H92L116 24V160H0Z",fill:"#fff",stroke:"var(--ink)","stroke-width":4,"stroke-linejoin":"round",transform:"matrix(-1 0 0 1 116 0)"},d);
    ["decision","trap","rejected"].forEach(function(k,i){ S("use",{href:"#sg-"+k,x:78,y:24+i*43,width:28,height:28},d); S("path",{d:"M66 "+(33+i*43)+"H18M66 "+(43+i*43)+"H34",stroke:"#9FB0A5","stroke-width":5,"stroke-linecap":"round"},d); });
  } else {
    S("path",{d:"M0 0H116V160H0Z",fill:"none",stroke:"var(--soft)","stroke-width":4,"stroke-dasharray":"10 10","stroke-linejoin":"round"},d);
    var t = S("text",{x:58,y:86,style:"font-size:21px;fill:var(--soft)"},d); t.textContent = "אין מסמך";
  }
  M.signsG = S("g",{}); M.missG = S("g",{});
  /* הסוכן: סמן ניווט */
  M.puckG = S("g",{}); M.puckIn = S("g",{},M.puckG);
  S("circle",{r:M.puck+5,fill:"rgb(0 0 0/.22)",cy:4},M.puckIn);
  S("circle",{r:M.puck+4,fill:"#fff"},M.puckIn);
  S("circle",{r:M.puck,fill:"var(--agent)"},M.puckIn);
  M.head = S("path",{d:"M11 0-8 -9.500-4 0-8 9.500Z",fill:"#fff",stroke:"#fff","stroke-width":2,"stroke-linejoin":"round"},M.puckIn);
  place(M.start[0], M.start[1], M.face || 180);
}
function place(x,y,deg){ M.puckG.setAttribute("transform","translate("+x+" "+y+")"); if(deg !== undefined) M.head.setAttribute("transform","rotate("+deg+")"); }
/* נסיעה לאורך קטע. back = נסיעה חזרה, בלי לצבוע שוב */
function go(key, ms, color, me, back){
  var ref = S("path",{d:M[key],"class":"trail",stroke:color}, M.trails), len = ref.getTotalLength();
  if(back) ref.remove();
  else { ref.setAttribute("stroke-dasharray", len+" "+(len+40)); ref.setAttribute("stroke-dashoffset", len); }
  return new Promise(function(done){
    var t0;
    function put(k){
      var l = back ? len*(1-k) : len*k, p = ref.getPointAtLength(l), q = ref.getPointAtLength(Math.max(0,Math.min(len,l+(back?-2:2)))), o = ref.getPointAtLength(Math.max(0,Math.min(len,l+(back?2:-2))));
      place(p.x, p.y, Math.atan2(q.y-o.y,q.x-o.x)*180/Math.PI);
      if(!back) ref.setAttribute("stroke-dashoffset", len*(1-k));
    }
    if(calm.matches){ put(1); return done(); }
    requestAnimationFrame(function step(now){
      if(me !== run) return;
      if(t0 === undefined) t0 = now;
      var k = Math.min(1,(now-t0)/ms); put(k<.5 ? 2*k*k : 1-Math.pow(-2*k+2,2)/2);
      if(k<1) requestAnimationFrame(step); else done();
    });
  });
}
function miss(i){
  var p = M.miss[i], g = S("g",{"class":"g-miss"},M.missG), r = M.puck*.86;
  S("circle",{cx:p[0],cy:p[1],r:r,fill:"#D62B39",stroke:"#fff","stroke-width":4},g);
  S("path",{d:"M"+(p[0]-r*.36)+" "+(p[1]-r*.36)+"l"+r*.72+" "+r*.72+"m0 "+-r*.72+"l"+-r*.72+" "+r*.72,stroke:"#fff","stroke-width":4.500,"stroke-linecap":"round"},g);
  anim(g,[{transform:"scale(0)"},{transform:"scale(1.25)",offset:.6},{transform:"scale(1)"}],{duration:380,easing:"ease-out"});
}
function stop(i){
  var s = TRIP[mode].stops[i], el = $("stops").children[i], good = mode === "with";
  el.className = "stop "+(good?"ok":"no");
  el.innerHTML = "<strong>"+icon(good?"check":"x")+s.t+"</strong><p>"+nb(s.p)+"</p>";
  void el.offsetWidth; el.classList.add("in");
  if(narrow.matches) el.scrollIntoView({block:"center",behavior:calm.matches?"auto":"smooth"});
}
function stopTrip(){ run++; }
function tripEnd(){
  var good = mode === "with";
  $("end").innerHTML = '<p class="big '+(good?"ok":"no")+'">'+TRIP[mode].end+"</p><div>"+
    (good ? '<button class="key" type="button" data-to="without">'+icon("again")+'שוב בלי מסמך</button><button class="key next" type="button" data-to="3">לוקחים את זה הביתה'+icon("next")+"</button>"
          : '<button class="key next" type="button" data-to="with">עכשיו עם המסמך'+icon("next")+"</button>")+"</div>";
  anim($("end"),[{opacity:0,transform:"translateY(14px)"},{opacity:1,transform:"none"}],{duration:420,easing:OUT});
  $("end").scrollIntoView({block:"nearest",behavior:calm.matches?"auto":"smooth"});
}
$("end").addEventListener("click", function(e){
  var b = e.target.closest("button"); if(!b) return;
  if(b.dataset.to === "3") goTo(3); else { trip(b.dataset.to); $("t2").focus({preventScroll:true}); window.scrollTo({top:0,behavior:calm.matches?"auto":"smooth"}); }
});
async function trip(which){
  var me = ++run, live = function(){ return me === run; };
  mode = which;
  $("t2").textContent = TRIP[which].title;
  Array.prototype.forEach.call($("stops").children, function(s){ s.className = "stop"; s.innerHTML = ""; });
  $("end").innerHTML = "";
  draw(which === "with");
  if(!calm.matches) await wait(650);
  if(!live()) return;
  if(which === "without"){
    var red = "#FF6B73";
    await go("a",620,red,me); if(!live()) return;
    await go("dead",620,red,me); if(!live()) return;
    miss(0); stop(0);
    await anim(M.puckIn,[{transform:"none"},{transform:"scale(1.15,.8)"},{transform:"none"}],{duration:260});
    await wait(calm.matches?0:420); if(!live()) return;
    await go("dead",480,red,me,true); if(!live()) return;
    await go("b0",620,red,me); if(!live()) return;
    await go("pit",380,red,me); if(!live()) return;
    miss(1); stop(1);
    await anim(M.puckIn,[{transform:"none"},{transform:"scale(.55) rotate(-24deg)",offset:.25},{transform:"scale(.55) rotate(18deg)",offset:.5},{transform:"scale(.6) rotate(-12deg)",offset:.75},{transform:"none"}],{duration:900});
    if(!live()) return;
    await go("b1",380,red,me); if(!live()) return;
    await go("c",340,red,me); if(!live()) return;
    await go("wrong",760,red,me); if(!live()) return;
    miss(2); stop(2);
  } else {
    var green = "#4CD08A", from = [M.doc[0]+58*M.doc[2], M.doc[1]+80*M.doc[2]];
    /* שלוש השורות יוצאות מהמסמך והופכות לשלטים בדרך */
    var jobs = ["rejected","trap","decision"].map(function(k,i){
      var p = M.signs[k], g = signAt(k,p,M.sign,M.signsG,true);
      return anim(g,[{transform:"translate("+(from[0]-p[0])+"px,"+(from[1]-p[1])+"px) scale(.4)",opacity:0},{opacity:1,offset:.2},{transform:"translate(0,-14px) scale(1.05)",offset:.86},{transform:"none",opacity:1}],{duration:820,delay:i*170,easing:IO,fill:"backwards"});
    });
    await Promise.all(jobs); if(!live()) return;
    await go("a",560,green,me); if(!live()) return;
    stop(0);
    await go("b0",640,green,me); if(!live()) return;
    stop(1);
    await go("round",760,green,me); if(!live()) return;
    await go("c",340,green,me); if(!live()) return;
    stop(2);
    await go("good",820,green,me); if(!live()) return;
  }
  if(!calm.matches) await wait(450);
  if(live()) tripEnd();
}
narrow.addEventListener("change", function(){ shape(); if(here === 2) trip(mode); });

/* ================= שלב 3 ================= */
var routineRun = 0;
function stopRoutine(){ routineRun++; }
/* הקובץ להורדה יושב מתחת לקצה המסך, ומה שמעליו נראה כמו סוף העמוד. לכן העמוד גולל אליו לבד, פעם אחת, אחרי שהצ'קליסט נגמר.
   מי שכבר נגע, גלל או הקליד מחליט בעצמו. וכשהסוף רחוק (טלפון) לא גוללים, כי הפרומפט היה נעלם מהמסך. */
var REST = 1500, touched = false;
["pointerdown","wheel","keydown"].forEach(function(e){ window.addEventListener(e, function(){ touched = true; }, {capture:true, passive:true}); });
function showTheEnd(){
  var rest = document.documentElement.scrollHeight - window.innerHeight;
  if(touched || window.scrollY > 0 || rest > window.innerHeight*.75) return;
  window.scrollTo({top:rest, behavior:"smooth"});
}
async function routine(){
  touched = false;
  var me = ++routineRun, live = function(){ return me === routineRun; }, checks = $("checks").children;
  Array.prototype.forEach.call(checks, function(c){ c.classList.remove("in"); });
  var old = $("rows3").querySelector(".fold"); if(old) old.remove();
  var li = document.createElement("li"); li.className = "fold shut";
  li.innerHTML = '<div><div class="row">'+rowHtml(NEW_ROW.kind, NEW_ROW.label, NEW_ROW.text, '<span class="fresh">נוסף עכשיו</span>')+"</div></div>";
  $("rows3").appendChild(li);
  var q = calm.matches;
  if(!q) await wait(700); if(!live()) return;
  /* 1: קורא */
  await anim($("beam"),[{translate:"0 -100%"},{translate:"0 "+$("doc3").offsetHeight+"px"}],{duration:1100,easing:"cubic-bezier(.45,.1,.55,.9)"});
  if(!live()) return; checks[0].classList.add("in");
  if(!q) await wait(650); if(!live()) return;
  /* 2: מעדכן */
  li.classList.remove("shut");
  if(!q) await wait(650); if(!live()) return;
  checks[1].classList.add("in");
  if(!q) await wait(750); if(!live()) return;
  /* 3: רק מה שחשוב */
  checks[2].classList.add("in");
  if(q) return;
  await wait(REST); if(live()) showTheEnd();
}
$("restart").onclick = function(){
  at = 0; busy = false;
  Object.keys(rowEl).forEach(function(k){ rowEl[k].className = "row empty"; rowEl[k].querySelector(".txt").setAttribute("aria-hidden","true"); });
  tickEls.forEach(function(t){ t.className = ""; });
  $("play").hidden = false; $("done1").hidden = true; $("done1").parentNode.classList.remove("done"); $("stage1").classList.add("sorting");
  note("","","אפשר גם לגרור את השלט: שמאלה למסמך, ימינה החוצה.");
  show(0); goTo(0); $("go1").focus({preventScroll:true});
};
$("copy").onclick = function(){
  var btn = this, label = btn.querySelector("span");
  var text = Array.prototype.map.call($("checks").querySelectorAll("p"), function(p){ return p.textContent.trim(); }).join(" ");
  function done(ok){
    label.textContent = ok ? "הועתק" : "לא הועתק"; btn.querySelector("use").setAttribute("href", ok ? "#i-check" : "#i-copy");
    $("say").textContent = ok ? "הפרומפט הועתק" : "ההעתקה נכשלה, אפשר לסמן את הטקסט ולהעתיק ידנית";
    setTimeout(function(){ label.textContent = "העתק"; btn.querySelector("use").setAttribute("href","#i-copy"); }, 2000);
  }
  function old(){
    var ta = document.createElement("textarea"), ok = false; ta.value = text; ta.style.cssText = "position:fixed;opacity:0";
    document.body.appendChild(ta); ta.select(); try{ ok = document.execCommand("copy"); }catch(e){} ta.remove(); btn.focus(); done(ok);
  }
  if(navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(function(){ done(true); }, old); else old();
};
})();
