/* The build-your-own dish (a bowl, a salad...): an illustrated bowl that fills as you pick, for restaurants with
   builders (see foodbot/builder.py). Loaded on demand by app.js (pageBowl), which owns the page, the picker and the
   prices. Each section's "draw" says how its picks show: rice (a layer at the bottom), leaves (greens dropped as a
   bed), pieces (dropped on top) or sauce (drizzled, or in a cup on the side).

   The drawing and animation come from the "Create your own bowl" artifact, with its author's permission.
   Its icons are from Lucide (ISC license). Each ingredient's config "look" picks one of the drawing presets below
   (LK: how pieces fall and are drawn, RICE: rice textures, SAUCE: sauce colours); unknown looks get a default. */
"use strict";
(() => {
const TAU = Math.PI * 2;
const rng=a=>()=>{a|=0;a=a+0x6D2B79F5|0;let t=Math.imul(a^a>>>15,1|a);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296};
const hash=s=>{let h=2166136261;for(let i=0;i<s.length;i++){h^=s.charCodeAt(i);h=Math.imul(h,16777619)}return h>>>0};

/** How many of a section the price includes (configs from before sections had their own count: free_addons). */
const freeOf = (cfg, sec) => sec.free ?? (sec.key === "addon" ? cfg.free_addons : sec.included) ?? 0;
/** How a section is drawn: rice, leaves, pieces or sauce. */
const drawOf = (sec) => sec.draw || (sec.key === "base" ? "rice" : sec.key === "dressing" ? "sauce" : "pieces");

/** Price of a dish, the same rules as foodbot/builder.py (the server's price is the one that counts). Each one of
    an item (s.qty) counts as a pick; a section's free ones go to the priciest non-premium ones picked.
    -> {total, pay, off, costs: {id: what all of it adds}, sec: {key: {free, used, extra}}, used, extra (add-ons)} */
function quote(cfg, s) {
  const items = {};
  cfg.sections.forEach((sec) => sec.items.forEach((it) => (items[it.id] = it)));
  const costs = {}, qty = s.qty || {}, secs = {};
  for (const sec of cfg.sections) {
    const ids = s[sec.key] || [], n = freeOf(cfg, sec);
    const units = ids.flatMap((id) => Array(qty[id] || 1).fill(id));  // each one of an item, in pick order
    ids.forEach((id) => (costs[id] = 0));
    const can = units.map((id, i) => i).filter((i) => !items[units[i]].premium);
    const free = new Set(can.sort((a, b) => items[units[b]].price - items[units[a]].price || a - b).slice(0, n));
    secs[sec.key] = { free: n, used: Math.min(n, can.length), extra: Math.max(0, can.length - n) };
    units.forEach((id, i) => { if (!free.has(i)) costs[id] += items[id].price; });
  }
  const total = cfg.price + Object.values(costs).reduce((a, b) => a + b, 0);
  const pay = Math.round((total * (100 - cfg.discount)) / 100);
  // used and extra: the add-on meter of an app.js from before builders, if it loads this file
  const addon = secs.addon || { used: 0, extra: 0 };
  return { total, pay, off: total - pay, costs, sec: secs, used: addon.used, extra: addon.extra };
}

/** The bowl scene on opts.canvas inside opts.stage. opts: {canvas, stage, top, tag: {box, text, side, remove},
    probes: {bg, ink, shade, sink}, cfg, text: {hint, pour, side}, onRemove(id), onSide()}. */
function scene(opts) {
const els = { cv: opts.canvas, stage: opts.stage, top: opts.top, tag: opts.tag.box, tagt: opts.tag.text, tags: opts.tag.side,
  tagx: opts.tag.remove, pb: opts.probes.bg, pi: opts.probes.ink, ps: opts.probes.shade, pk: opts.probes.sink, sseg: {} };
const $ = (id) => els[id] || (id.startsWith("i-") ? document.getElementById("b" + id) : null);
const RM = matchMedia("(prefers-reduced-motion: reduce)").matches;
const TXT = opts.text;
const FONT = getComputedStyle(document.body).fontFamily || "system-ui, sans-serif";
const IT = {};
opts.cfg.sections.forEach((sec) => sec.items.forEach((it) => (IT[it.id] = { id: it.id, name: it.name, sec: sec.key, draw: drawOf(sec), price: it.price, prem: it.premium, look: it.look })));
/* What is in the bowl: base = rice picks, pieces = leaves and pieces (in section order), dressing = sauce picks */
const S = { base: [], pieces: [], dressing: [], side: false, qty: {} };
/** A dish's picks (by section key) -> {base, pieces, leaves, dressing}, in the config's section order. */
function split(p) {
  const out = { base: [], pieces: [], leaves: [], dressing: [] };
  for (const sec of opts.cfg.sections) for (const id of p[sec.key] || []) {
    const d = IT[id] && IT[id].draw;
    if (d === "rice") out.base.push(id);
    else if (d === "sauce") out.dressing.push(id);
    else if (d) { out.pieces.push(id); if (d === "leaves") out.leaves.push(id); }
  }
  return out;
}
/* How each ingredient falls: n pieces, s size, t thickness, p spread, b bounce, f leaf drift, w scatter wide, fk footprint, c crumb colour, d drawing */
const LK={
gchicken:{n:6,s:.19,t:.06,p:.2,b:.1,c:'#d9a866',d:'gchicken'},tikka:{n:7,s:.08,t:.08,p:.2,b:.15,c:'#c85226',d:'tikka'},
crispy:{n:5,s:.14,t:.07,p:.2,b:.12,c:'#e0a03f',d:'crispy'},kufta:{n:4,s:.2,t:.07,p:.18,b:.1,c:'#7a4a2e',d:'kufta'},
steak:{n:6,s:.17,t:.05,p:.2,b:.1,c:'#a8463a',d:'steak'},salmon:{n:2,s:.22,t:.08,p:.12,b:.06,c:'#f08a5d',d:'salmon'},
shrimp:{n:6,s:.1,t:.06,p:.2,b:.15,c:'#f08a68',d:'shrimp'},
iceberg:{n:7,s:.2,t:.03,p:.28,b:0,f:2.2,fk:.8,c:'#cfe79a',d:'iceberg'},romaine:{n:6,s:.24,t:.03,p:.28,b:0,f:2.4,fk:.6,c:'#8fc060',d:'romaine'},
arugula:{n:11,s:.12,t:.02,p:.3,b:0,f:2,c:'#4a8a2c',d:'arugula'},cabbage:{n:16,s:.15,t:.02,p:.3,b:.05,f:3.2,fk:.5,c:'#8a2f7a',d:'cabbage'},
tomato:{n:6,s:.1,t:.07,p:.22,b:.3,c:'#e3412b',d:'tomato'},cuctom:{n:16,s:.055,t:.05,p:.22,b:.2,c:'#9fca6a',d:'cuctom'},
sesamecuc:{n:8,s:.11,t:.03,p:.22,b:.12,c:'#c4df92',d:'sesame'},pico:{n:26,s:.036,t:.035,p:.2,b:.2,c:'#d9341f',d:'pico'},
pepper:{n:12,s:.15,t:.03,p:.25,b:.2,fk:.5,c:'#d8261c',d:'pepper'},fajita:{n:10,s:.16,t:.035,p:.24,b:.12,fk:.5,c:'#6a8a3a',d:'fajita'},
carrot:{n:16,s:.14,t:.025,p:.25,b:.25,fk:.45,c:'#f2801f',d:'carrot'},broccoli:{n:6,s:.11,t:.09,p:.22,b:.2,c:'#4f8a35',d:'broccoli'},
mushroom:{n:8,s:.11,t:.03,p:.22,b:.1,c:'#9b7a5a',d:'mushroom'},corn:{n:26,s:.033,t:.035,p:.22,b:.3,c:'#f4c43c',d:'corn'},
sundried:{n:7,s:.1,t:.03,p:.22,b:.08,c:'#a8261d',d:'sundried'},sweetpotato:{n:10,s:.066,t:.08,p:.22,b:.2,c:'#e07a2e',d:'sweetpot'},
batata:{n:10,s:.066,t:.08,p:.22,b:.2,c:'#e0b04e',d:'batata'},lemon:{n:2,s:.15,t:.06,p:.12,b:.2,c:'#f2c81f',d:'lemon'},
chickpea:{n:16,s:.047,t:.07,p:.22,b:.32,c:'#dbb46e',d:'chickpea'},blackbeans:{n:20,s:.042,t:.035,p:.22,b:.28,c:'#2a2226',d:'bbean'},
redbeans:{n:14,s:.055,t:.04,p:.22,b:.28,c:'#86222a',d:'rbean'},olives:{n:10,s:.056,t:.025,p:.24,b:.22,c:'#2a1f26',d:'olive'},
jalapeno:{n:9,s:.066,t:.02,p:.24,b:.18,c:'#5e8f2c',d:'jalapeno'},pickledonion:{n:9,s:.09,t:.02,p:.24,b:.12,c:'#d1478e',d:'pickonion'},
onionsumac:{n:10,s:.1,t:.02,p:.24,b:.1,fk:.5,c:'#e8c8d8',d:'onionsumac'},halloumi:{n:4,s:.13,t:.05,p:.16,b:.1,c:'#f0dfb0',d:'halloumi'},
feta:{n:14,s:.045,t:.04,p:.3,b:.12,c:'#f4f1e6',d:'feta'},parmesan:{n:22,s:.08,t:.012,p:.4,b:.04,f:3.6,w:1,fk:.45,c:'#f1e0a0',d:'parmesan'},
crispyonion:{n:16,s:.06,t:.025,p:.42,b:.15,w:1,c:'#c98428',d:'crispyonion'},sumac:{n:5,s:.14,t:.004,p:.38,b:0,f:2,w:1,c:'#8e2433',d:'sumac'},
avocado:{n:5,s:.17,t:.05,p:.14,b:.06,c:'#9cc040',d:'avocado'},guac:{n:1,s:.22,t:.12,p:.05,b:.04,c:'#8cb23c',d:'guac'},
quinoa:{n:5,s:.12,t:.03,p:.2,b:.04,c:'#e3cf95',d:'quinoa'},kale:{n:7,s:.17,t:.03,p:.28,b:0,f:2.4,fk:.8,c:'#3d6e33',d:'kale'},
cucumber:{n:9,s:.1,t:.03,p:.24,b:.15,c:'#a8d277',d:'cucumber'},beet:{n:9,s:.075,t:.07,p:.22,b:.2,c:'#9c1c4a',d:'beet'},
dates:{n:5,s:.1,t:.06,p:.22,b:.15,c:'#6b3517',d:'dates'},pomegranate:{n:24,s:.035,t:.035,p:.24,b:.3,c:'#c8102e',d:'pomseed'},
egg:{n:2,s:.16,t:.07,p:.14,b:.08,c:'#f4c43c',d:'egg'},fries:{n:14,s:.15,t:.025,p:.34,b:.2,w:1,fk:.4,c:'#e8b04a',d:'fries'},
pecan:{n:8,s:.07,t:.03,p:.34,b:.15,w:1,c:'#9a4f1c',d:'pecan'},walnut:{n:8,s:.07,t:.035,p:.34,b:.15,w:1,c:'#b8854a',d:'walnut'},
seeds:{n:4,s:.14,t:.004,p:.38,b:0,f:2,w:1,c:'#efe0b8',d:'seeds'},zaatar:{n:5,s:.14,t:.004,p:.38,b:0,f:2,w:1,c:'#6b7a3a',d:'zaatar'}
};
const RICE={
cilantro:{bg:'#ddd5bd',gr:['#fbf8ef','#f2ede0','#fffdf8','#e8e1cc'],fl:['#3f8f2f','#2f7a24','#5aa642']},
zaffron:{bg:'#d99a2a',gr:['#f8cc4e','#f3bc3a','#fbe6a4','#fff4d8','#eba12c','#f6d77a']},
brown:{bg:'#8e6c48',gr:['#c9a47a','#b8936a','#d8bb92','#a7835c']},
shareya:{bg:'#ddd5bd',gr:['#fbf8ef','#f2ede0','#fffdf8','#ebe4d0'],ve:['#c7883a','#b0702a','#d99f4e']}};
const SAUCE={tahini:['#e3cb98','#a9894f','#f6ead0'],spicytahini:['#df9d5c','#a8622a','#f2c896'],dill:['#e4ead0','#98a676','#f8faee'],masala:['#e47c2c','#a8501a','#f5ad6c'],chutney:['#55a338','#346f20','#8ccc6a'],chili:['#c42f1c','#86190d','#e86a52'],cucyog:['#ebf0de','#a7b190','#ffffff'],goddess:['#8cbd58','#587f2c','#b9dc8a'],cilantrodr:['#6aa845','#40742a','#9bcf78'],ranch:['#f1ecdc','#b3a98d','#ffffff'],lemontahini:['#efe2b4','#b5a26a','#fbf4dc'],peanut:['#c98a4a','#8a5420','#e8b47e']};


const LKI = {}, RICEI = {}, SAUCEI = {};
const LK_DEFAULT = { n: 8, s: .08, t: .05, p: .22, b: .2, c: "#c9a36a", d: "chickpea" };
for (const id in IT) {
  const look = IT[id].look, d = IT[id].draw;
  if (d === "rice") RICEI[id] = RICE[look] || RICE.cilantro;
  else if (d === "sauce") SAUCEI[id] = SAUCE[look] || SAUCE.tahini;
  else {
    const lk = LK[look] || LK_DEFAULT;
    // greens a dish starts with fall as a bed over the whole bowl: more leaves, spread wide
    LKI[id] = d === "leaves" ? { ...lk, n: Math.round(lk.n * 3.6), p: Math.max(lk.p, .56), w: 1, b: 0 } : lk;
  }
}
/* Scene geometry: bowl radius is 1 unit, camera looks down at 38 degrees */
const EL=38*Math.PI/180,SN=Math.sin(EL),CS=Math.cos(EL),SQ=.72;
const D=.56,RO=1.075,DO=.7,RF=.46,LEVEL=-.25,G=RM?90:17,RMAX=.8;let RX=1.05,RZ=.6,RW=2.7;
const ENV=[];for(let i=0;i<=64;i++){const x=RO*(1-2*i/64);let m=0;for(let j=0;j<=60;j++){const h=DO*j/60,r=RF+(RO-RF)*Math.sqrt(Math.max(0,1-(h/DO)*(h/DO)));if(r>=Math.abs(x)){const y=h*CS+SN*Math.sqrt(r*r-x*x);if(y>m)m=y}}ENV.push([x,m])}

/* Drawing helpers for ingredient sprites */
const C=(g,c)=>{g.fillStyle=c;g.fill()},K=(g,c,w)=>{g.strokeStyle=c;g.lineWidth=w;g.stroke()};
function el(g,x,y,rx,ry,a){g.beginPath();g.ellipse(x,y,Math.max(0,rx),Math.max(0,ry),a||0,0,TAU)}
function rr(g,x,y,w,h,r){g.beginPath();g.moveTo(x+r,y);g.arcTo(x+w,y,x+w,y+h,r);g.arcTo(x+w,y+h,x,y+h,r);g.arcTo(x,y+h,x,y,r);g.arcTo(x,y,x+w,y,r);g.closePath()}
function blob(g,rx,ry,n,w,r){const p=[];for(let i=0;i<n;i++){const a=i/n*TAU,q=1+(r()-.5)*w;p.push([Math.cos(a)*rx*q,Math.sin(a)*ry*q])}g.beginPath();for(let i=0;i<=n;i++){const a=p[i%n],b=p[(i+1)%n],mx=(a[0]+b[0])/2,my=(a[1]+b[1])/2;if(i)g.quadraticCurveTo(a[0],a[1],mx,my);else g.moveTo(mx,my)}g.closePath()}
function rad(g,u,a,b,c){const q=g.createRadialGradient(-u*.35,-u*.45,u*.05,0,0,u*1.15);q.addColorStop(0,a);q.addColorStop(.5,b);q.addColorStop(1,c);return q}
function lin(g,y0,y1,s){const q=g.createLinearGradient(0,y0,0,y1);s.forEach((c,i)=>q.addColorStop(i/(s.length-1),c));return q}
function grill(g,u,n,c,w,a){g.save();g.rotate(a);g.lineCap='round';g.strokeStyle=c;g.lineWidth=w;for(let i=0;i<n;i++){const x=(i-(n-1)/2)*u*.62;g.beginPath();g.moveTo(x,-u*1.4);g.lineTo(x,u*1.4);g.stroke()}g.restore()}
function arcS(g,cx,cy,r,a0,a1,cols,ws){g.lineCap='round';cols.forEach((c,i)=>{g.beginPath();g.arc(cx,cy,r,a0,a1);K(g,c,ws[i])})}
function flat(g,r,k){g.scale(1,SQ*(k||1));g.rotate(r()*TAU)}
function dots(g,u,n,cols,sz,r,sx,sy){for(let i=0;i<n;i++){const a=r()*TAU,d=Math.sqrt(r());el(g,Math.cos(a)*d*u*(sx||1),Math.sin(a)*d*u*(sy||1),u*sz*(.6+r()*.8),u*sz*(.6+r()*.8),r()*3);C(g,cols[(r()*cols.length)|0])}}
function cube(g,u,r,top,front,edge){g.rotate((r()-.5)*.9);rr(g,-u*.82,-u*.6,u*1.64,u*1.4,u*.24);C(g,front);K(g,edge,u*.07);rr(g,-u*.82,-u*.6,u*1.64,u*.84,u*.24);C(g,top)}
const SP={
tomato(g,u,r){g.scale(1,.88);blob(g,u,u*.95,11,.08,r);g.fillStyle=rad(g,u,'#ff7c5c','#e2402a','#9c1c10');g.fill();K(g,'rgba(90,10,5,.5)',u*.06);blob(g,u*.74,u*.7,9,.1,r);C(g,'#f36a4e');const n=2+(r()*2|0),a0=r()*TAU;for(let i=0;i<n;i++){g.save();g.rotate(a0+i/n*TAU);el(g,u*.36,0,u*.23,u*.15);C(g,'rgba(255,208,150,.92)');for(let j=0;j<3;j++){el(g,u*(.24+j*.09),(r()-.5)*u*.1,u*.045,u*.03);C(g,'#efd98e')}g.restore()}el(g,0,0,u*.11,u*.11);C(g,'#fbb49b');el(g,-u*.45,-u*.55,u*.24,u*.09,-.5);C(g,'rgba(255,255,255,.5)')},
chickpea(g,u,r){blob(g,u,u*.92,9,.12,r);g.fillStyle=rad(g,u,'#f5dca2','#dcb56f','#a9783a');g.fill();K(g,'rgba(110,70,20,.45)',u*.08);g.beginPath();g.moveTo(-u*.15,-u*.85);g.quadraticCurveTo(u*.3,-u*.15,-u*.05,u*.55);K(g,'rgba(150,100,45,.55)',u*.09);el(g,-u*.38,-u*.4,u*.22,u*.13,-.5);C(g,'rgba(255,250,232,.55)')},
bbean(g,u,r){g.rotate(r()*TAU);el(g,0,0,u,u*.62);g.fillStyle=rad(g,u,'#4a3f45','#1e181c','#0a0708');g.fill();el(g,-u*.32,-u*.22,u*.4,u*.14,-.1);C(g,'rgba(255,255,255,.25)');el(g,u*.12,u*.36,u*.24,u*.07,.1);C(g,'rgba(238,232,220,.85)')},
rbean(g,u,r){g.rotate(r()*TAU);g.beginPath();g.moveTo(-u,0);g.bezierCurveTo(-u,-u*.78,u,-u*.78,u,0);g.bezierCurveTo(u,u*.62,u*.28,u*.6,0,u*.32);g.bezierCurveTo(-u*.28,u*.6,-u,u*.62,-u,0);g.closePath();g.fillStyle=rad(g,u,'#c0505a','#86222a','#4a0d13');g.fill();K(g,'rgba(40,0,6,.45)',u*.07);el(g,-u*.35,-u*.28,u*.34,u*.1,-.15);C(g,'rgba(255,225,225,.38)')},
corn(g,u,r){g.rotate((r()-.5)*1.2);g.beginPath();g.moveTo(-u*.8,-u*.55);g.quadraticCurveTo(0,-u*1.05,u*.8,-u*.55);g.quadraticCurveTo(u*.95,u*.45,0,u);g.quadraticCurveTo(-u*.95,u*.45,-u*.8,-u*.55);g.closePath();g.fillStyle=rad(g,u,'#ffe892','#f4c43c','#cc8c1a');g.fill();K(g,'rgba(150,90,10,.45)',u*.08);if(r()<.35){el(g,u*.15,u*.15,u*.38,u*.28,.4);C(g,'rgba(85,48,15,.55)')}el(g,-u*.25,-u*.38,u*.26,u*.13,-.3);C(g,'rgba(255,255,255,.55)')},
olive(g,u,r){g.scale(1,.82);el(g,0,0,u,u*.96);g.fillStyle=rad(g,u,'#5a4650','#2a1f26','#140d11');g.fill();g.globalCompositeOperation='destination-out';el(g,u*.06,0,u*.42,u*.4);C(g,'#000');g.globalCompositeOperation='source-over';el(g,u*.06,0,u*.44,u*.42);K(g,'#5b4850',u*.07);g.beginPath();g.arc(0,0,u*.78,3.5,4.6);K(g,'rgba(255,255,255,.3)',u*.08)},
sesame(g,u,r){g.scale(1,SN*1.2);g.rotate(r()*TAU);g.beginPath();g.arc(0,u*.3,u,Math.PI,TAU);g.closePath();g.fillStyle=rad(g,u,'#eaf5c7','#c7e192','#9cc566');g.fill();g.beginPath();g.arc(0,u*.3,u*.94,Math.PI+.05,TAU-.05);K(g,'#2a5f27',u*.13);for(let i=0;i<7;i++){const a=Math.PI+r()*Math.PI,d=r()*u*.75;el(g,Math.cos(a)*d,u*.3+Math.sin(a)*d,u*.08,u*.045,r()*3);C(g,i<6?'#fff3d4':'#2a2420')}g.beginPath();g.arc(0,u*.3,u*.6,Math.PI+.5,TAU-.7);K(g,'rgba(255,255,255,.45)',u*.07)},
carrot(g,u,r){flat(g,r);rr(g,-u,-u*.13,u*2,u*.26,u*.12);C(g,'#ef7d1c');K(g,'rgba(150,60,0,.5)',u*.04);g.beginPath();g.moveTo(-u*.88,-u*.04);g.lineTo(u*.88,-u*.04);K(g,'rgba(255,196,128,.85)',u*.05)},
pepper(g,u,r,k){const c=[['#d8261c','#ff7a5f','#8e120c'],['#f2bd22','#ffe27a','#b0800a'],['#3d8a2a','#86c862','#1f5a16']][k%3];flat(g,r);arcS(g,0,u*1.55,u*1.7,-Math.PI/2-.52,-Math.PI/2+.52,[c[2],c[0]],[u*.38,u*.28]);g.beginPath();g.arc(0,u*1.55,u*1.62,-Math.PI/2-.4,-Math.PI/2+.25);K(g,c[1],u*.07)},
fajita(g,u,r,k){const c=[['#c8301e','#e8644a','#7a1a0e'],['#3c7f2a','#79b55a','#1f4a16'],['#e9d8b4','#f8eedb','#a7865a']][k%3];flat(g,r);arcS(g,0,u*1.4,u*1.55,-Math.PI/2-.55,-Math.PI/2+.55,[c[2],c[0]],[u*.4,u*.3]);g.beginPath();g.arc(0,u*1.4,u*1.48,-Math.PI/2-.4,-Math.PI/2+.2);K(g,c[1],u*.06);for(let i=0;i<3;i++){const a=-Math.PI/2-.4+i*.36+r()*.1;el(g,Math.cos(a)*u*1.55,u*1.4+Math.sin(a)*u*1.55,u*.05,u*.16,a);C(g,'rgba(40,25,12,.7)')}},
cabbage(g,u,r){flat(g,r);arcS(g,0,u*1.2,u*1.4,-Math.PI/2-.6,-Math.PI/2+.5,['#5e1f55','#8a2f7d'],[u*.24,u*.17]);g.beginPath();g.arc(0,u*1.2,u*1.36,-Math.PI/2-.5,-Math.PI/2+.3);K(g,'rgba(230,200,230,.85)',u*.05)},
iceberg(g,u,r){flat(g,r,1.2);blob(g,u,u*.8,14,.36,r);g.fillStyle=rad(g,u,'#f5fbe0','#d7eca6','#a3cd68');g.fill();K(g,'rgba(110,160,60,.55)',u*.04);g.lineCap='round';for(let i=0;i<4;i++){g.beginPath();g.moveTo(-u*.65,u*.08);g.quadraticCurveTo(-u*.1,(i-1.5)*u*.2,u*.62,(i-1.5)*u*.38);K(g,'rgba(250,255,236,.9)',u*.05)}},
romaine(g,u,r){flat(g,r,1.15);g.beginPath();const n=14;for(let i=0;i<=n;i++){const t=i/n,x=-u+2*u*t,y=-u*.44*Math.pow(Math.sin(Math.PI*t),.7)*(1+.12*Math.sin(t*25));if(i)g.lineTo(x,y);else g.moveTo(x,y)}for(let i=n;i>=0;i--){const t=i/n;g.lineTo(-u+2*u*t,u*.4*Math.pow(Math.sin(Math.PI*t),.7)*(1+.12*Math.cos(t*23)))}g.closePath();g.fillStyle=lin(g,-u*.45,u*.45,['#4b8a31','#a9d47c','#c7e59a','#a2cf74','#4b8a31']);g.fill();K(g,'rgba(40,90,25,.5)',u*.03);g.beginPath();g.moveTo(-u*.95,0);g.quadraticCurveTo(0,-u*.04,u*.85,0);g.lineCap='round';K(g,'#eef7d9',u*.09)},
arugula(g,u,r,k){flat(g,r);const c=['#4a8a2c','#3c7a24','#56983a'][k%3];g.beginPath();g.moveTo(-u,0);g.lineTo(u*.8,0);K(g,'#8db45c',u*.06);for(let i=0;i<4;i++){const x=-u*.45+i*u*.4,s=u*(.2+i*.06);el(g,x,-s*.62,s,s*.55,-.55);C(g,c);el(g,x,s*.62,s,s*.55,.55);C(g,c)}el(g,u*.92,0,u*.3,u*.25);C(g,c)},
kale(g,u,r){flat(g,r,1.2);blob(g,u,u*.85,26,.42,r);g.fillStyle=rad(g,u,'#6fa052','#3d6e33','#21442a');g.fill();K(g,'rgba(20,45,20,.6)',u*.05);blob(g,u*.62,u*.5,18,.4,r);C(g,'rgba(120,170,95,.35)');g.beginPath();g.moveTo(-u*.8,u*.1);g.lineTo(u*.6,-u*.1);g.lineCap='round';K(g,'#93bb7c',u*.08)},
mushroom(g,u,r){flat(g,r,1.1);g.beginPath();g.moveTo(-u,u*.05);g.quadraticCurveTo(-u,-u*.88,0,-u*.88);g.quadraticCurveTo(u,-u*.88,u,u*.05);g.lineTo(u*.32,u*.1);g.lineTo(u*.3,u*.85);g.quadraticCurveTo(0,u*.97,-u*.3,u*.85);g.lineTo(-u*.32,u*.1);g.closePath();g.fillStyle=rad(g,u,'#e6d2ae','#cdb38a','#a88a62');g.fill();K(g,'#5d3f29',u*.12);g.save();g.clip();grill(g,u,2,'rgba(70,44,24,.55)',u*.16,.6);g.restore()},
broccoli(g,u,r){g.rotate((r()-.5)*.8);rr(g,-u*.2,u*.05,u*.4,u*.85,u*.14);C(g,'#a7c879');const cs=['#4f8a35','#3f7a2c','#5f9a40','#356b26'];for(let i=0;i<12;i++){const a=r()*TAU,d=r()*u*.55,s=u*(.24+r()*.12);el(g,Math.cos(a)*d,-u*.22+Math.sin(a)*d*.7,s,s);C(g,cs[(r()*4)|0])}for(let i=0;i<20;i++){el(g,(r()-.5)*u*1.3,-u*.22+(r()-.5)*u*.9,u*.05,u*.05);C(g,'rgba(25,55,18,.5)')}for(let i=0;i<7;i++){el(g,-u*.3+(r()-.5)*u*.6,-u*.5+(r()-.5)*u*.4,u*.07,u*.07);C(g,'rgba(170,215,120,.6)')}},
sweetpot(g,u,r){cube(g,u,r,'#f59a4c','#cf621f','rgba(110,40,0,.5)');dots(g,u*.7,4,['rgba(120,50,10,.5)'],.12,r,1,.6)},
batata(g,u,r){cube(g,u,r,'#f1c96a','#cc9533','rgba(120,75,10,.5)');dots(g,u*.75,6,['#b8301b','#c8401f'],.09,r,1,.65);dots(g,u*.75,4,['#3d7e2c'],.07,r,1,.65)},
cuctom(g,u,r,k){if(k%2)cube(g,u,r,'#ee5d3e','#bf321e','rgba(90,10,0,.5)');else{cube(g,u,r,'#d6ecaa','#9dca69','rgba(40,90,20,.5)');rr(g,-u*.82,u*.25,u*1.64,u*.55,u*.2);C(g,'#2f6b2b')}if(r()<.5){el(g,u*.2,-u*.2,u*.16,u*.08,r()*3);C(g,'#3b8a2c')}},
pico(g,u,r,k){const c=[['#e34a30','#b8301e'],['#f6f1e6','#d9d0bd'],['#e34a30','#b8301e'],['#4a9a34','#2f7424'],['#f6f1e6','#d9d0bd']][k%5];cube(g,u,r,c[0],c[1],'rgba(60,30,10,.35)')},
lemon(g,u,r){flat(g,r,1.25);g.beginPath();g.ellipse(0,u*.3,u,u*.95,0,Math.PI,TAU);g.closePath();C(g,'#f2c81f');g.beginPath();g.ellipse(0,u*.3,u*.86,u*.8,0,Math.PI,TAU);g.closePath();C(g,'#fff4c8');g.beginPath();g.ellipse(0,u*.3,u*.8,u*.74,0,Math.PI,TAU);g.closePath();g.fillStyle=rad(g,u,'#fff2a6','#fbe27a','#f0c94a');g.fill();for(let i=1;i<5;i++){const a=Math.PI+i/5*Math.PI;g.beginPath();g.moveTo(0,u*.3);g.lineTo(Math.cos(a)*u*.8,u*.3+Math.sin(a)*u*.74);K(g,'rgba(255,250,220,.9)',u*.05)}},
sundried(g,u,r){flat(g,r,1.2);blob(g,u,u*.62,11,.42,r);g.fillStyle=rad(g,u,'#d9483a','#a8261d','#5c0f0b');g.fill();K(g,'rgba(50,5,0,.5)',u*.06);for(let i=0;i<3;i++){g.beginPath();g.moveTo(-u*.6,(i-1)*u*.22);g.quadraticCurveTo(0,(i-1)*u*.22+u*.15*(r()-.5),u*.6,(i-1)*u*.2);K(g,'rgba(70,8,4,.35)',u*.05)}el(g,-u*.3,-u*.2,u*.25,u*.08,-.2);C(g,'rgba(255,230,200,.4)')},
jalapeno(g,u,r){g.scale(1,SQ*1.1);el(g,0,0,u,u*.92);g.fillStyle=rad(g,u,'#86b84a','#4f8a26','#2f5c16');g.fill();el(g,0,0,u*.78,u*.72);C(g,'#bcd67a');g.globalCompositeOperation='destination-out';el(g,0,0,u*.5,u*.46);C(g,'#000');g.globalCompositeOperation='source-over';for(let i=0;i<4;i++){const a=r()*TAU;el(g,Math.cos(a)*u*.32,Math.sin(a)*u*.3,u*.11,u*.08,a);C(g,'#f2ebc4')}},
pickonion(g,u,r){flat(g,r);const e=Math.PI*(1+r()*.7);arcS(g,0,0,u*.74,0,e,['#a81f66','#ee86bd'],[u*.3,u*.2]);g.beginPath();g.arc(0,0,u*.74,0,e);K(g,'rgba(255,232,246,.75)',u*.05)},
onionsumac(g,u,r){flat(g,r);arcS(g,0,u*.9,u*1.1,-Math.PI/2-.7,-Math.PI/2+.7,['#c78aa6','#f6eaf0'],[u*.26,u*.18]);for(let i=0;i<7;i++){const a=-Math.PI/2-.6+r()*1.2,d=u*(1.1+(r()-.5)*.25);el(g,Math.cos(a)*d,u*.9+Math.sin(a)*d,u*.045,u*.045);C(g,'#8e2433')}},
halloumi(g,u,r){flat(g,r,1.2);rr(g,-u,-u*.62,u*2,u*1.24,u*.18);g.fillStyle=rad(g,u,'#fff8e2','#f3e6c2','#d9bd80');g.fill();K(g,'rgba(170,120,50,.6)',u*.06);g.save();g.clip();grill(g,u,3,'rgba(150,88,30,.75)',u*.2,.5);g.restore()},
feta(g,u,r){blob(g,u,u*.85,8,.45,r);g.fillStyle=rad(g,u,'#ffffff','#f3f0e4','#d3cdb9');g.fill();K(g,'rgba(150,140,110,.4)',u*.07);for(let i=0;i<3;i++){el(g,(r()-.5)*u,(r()-.5)*u*.8,u*.08,u*.06);C(g,'rgba(190,180,150,.5)')}},
parmesan(g,u,r){flat(g,r);arcS(g,0,u*1.6,u*1.75,-Math.PI/2-.5,-Math.PI/2+.5,['#d6be72','#f3e3a6'],[u*.2,u*.13])},
crispyonion(g,u,r){g.rotate(r()*TAU);arcS(g,0,0,u*.6,0,Math.PI*1.3,['#7f4612','#d18c32','rgba(255,214,140,.7)'],[u*.36,u*.24,u*.06])},
sumac(g,u,r){g.scale(1,SQ);for(let i=0;i<70;i++){const a=r()*TAU,d=Math.sqrt(r())*u,s=u*(.025+r()*.03);el(g,Math.cos(a)*d,Math.sin(a)*d,s,s);C(g,['#8e2433','#a8323f','#6e1825','#b84a55'][(r()*4)|0])}},
avocado(g,u,r){flat(g,r,1.25);g.beginPath();g.moveTo(-u,u*.1);g.bezierCurveTo(-u*.6,-u*.8,u*.6,-u*.8,u,u*.1);g.bezierCurveTo(u*.55,-u*.25,-u*.55,-u*.25,-u,u*.1);g.closePath();g.fillStyle=lin(g,-u*.55,0,['#38591a','#8cb43c','#d0e182','#e8f0a6']);g.fill();K(g,'rgba(40,60,15,.5)',u*.04)},
guac(g,u,r){g.scale(1,SQ*1.25);blob(g,u,u*.9,12,.22,r);g.fillStyle=rad(g,u,'#b6d262','#8cb23c','#5c8024');g.fill();K(g,'rgba(50,80,20,.5)',u*.04);g.beginPath();for(let t=0;t<=1;t+=.02){const a=t*TAU*1.6,d=u*.72*(1-t),x=Math.cos(a)*d,y=Math.sin(a)*d*.8;if(t)g.lineTo(x,y);else g.moveTo(x,y)}K(g,'rgba(210,228,140,.7)',u*.07);dots(g,u*.8,14,['#d9341f','#f4efe2','#3e7e2c'],.04,r)},
quinoa(g,u,r){g.scale(1,SQ);blob(g,u*.95,u*.85,10,.25,r);C(g,'rgba(160,130,80,.35)');for(let i=0;i<70;i++){const a=r()*TAU,d=Math.sqrt(r())*u*.9;el(g,Math.cos(a)*d,Math.sin(a)*d,u*.075,u*.07);C(g,['#efe0b4','#e3cf95','#f6ebc8','#d9bf80','#efe0b4','#b9654a'][(r()*6)|0])}},
gchicken(g,u,r){flat(g,r,1.25);rr(g,-u,-u*.42,u*2,u*.84,u*.38);g.fillStyle=lin(g,-u*.42,u*.42,['#f5dcb0','#e2b47c','#b98248']);g.fill();K(g,'rgba(120,75,30,.5)',u*.05);g.save();g.clip();grill(g,u,3,'rgba(95,52,18,.72)',u*.16,.7);g.restore();g.beginPath();g.moveTo(-u*.7,-u*.22);g.lineTo(u*.6,-u*.26);g.lineCap='round';K(g,'rgba(255,245,225,.45)',u*.06)},
tikka(g,u,r){cube(g,u,r,'#e46d32','#b1431c','rgba(70,20,5,.5)');dots(g,u*.7,5,['rgba(60,22,8,.7)'],.13,r,1,.6);el(g,-u*.3,-u*.3,u*.3,u*.08,-.2);C(g,'rgba(255,220,190,.45)')},
crispy(g,u,r){flat(g,r,1.3);blob(g,u,u*.62,12,.3,r);g.fillStyle=rad(g,u,'#f6c86e','#e0a03f','#a6641a');g.fill();K(g,'rgba(110,60,10,.5)',u*.05);g.save();g.clip();for(let i=0;i<46;i++){const s=u*(.04+r()*.05);el(g,(r()-.5)*2*u,(r()-.5)*1.3*u,s,s);C(g,['rgba(255,228,150,.85)','rgba(160,92,22,.6)','rgba(250,206,120,.8)'][(r()*3)|0])}g.restore()},
kufta(g,u,r){flat(g,r,1.3);rr(g,-u,-u*.36,u*2,u*.72,u*.36);g.fillStyle=lin(g,-u*.36,u*.36,['#a26845','#6e3d24','#4a2616']);g.fill();K(g,'rgba(40,18,8,.5)',u*.05);g.save();g.clip();grill(g,u,3,'rgba(28,12,4,.55)',u*.14,.9);dots(g,u*.9,16,['#5d8c3a','#e6d6b0'],.035,r,1,.35);g.restore();g.beginPath();g.moveTo(-u*.7,-u*.2);g.lineTo(u*.7,-u*.2);g.lineCap='round';K(g,'rgba(255,220,190,.25)',u*.06)},
steak(g,u,r){flat(g,r,1.25);rr(g,-u,-u*.48,u*2,u*.96,u*.3);C(g,'#3e2217');rr(g,-u*.86,-u*.34,u*1.72,u*.68,u*.22);g.fillStyle=rad(g,u,'#e89385','#c75b4d','#8a3a2e');g.fill();el(g,-u*.3,-u*.12,u*.35,u*.08,-.1);C(g,'rgba(255,230,220,.3)')},
salmon(g,u,r){flat(g,r,1.2);rr(g,-u,-u*.55,u*2,u*1.1,u*.3);g.fillStyle=rad(g,u,'#ffb78e','#f2895c','#c75832');g.fill();K(g,'rgba(130,50,20,.45)',u*.05);g.save();g.clip();for(let i=-3;i<=3;i++){const x=i*u*.3;g.beginPath();g.moveTo(x-u*.15,-u*.6);g.quadraticCurveTo(x+u*.16,0,x-u*.15,u*.6);K(g,'rgba(255,228,208,.75)',u*.06)}grill(g,u,2,'rgba(120,50,20,.45)',u*.2,.8);g.restore()},
cucumber(g,u,r){flat(g,r);el(g,0,0,u,u*.95);g.fillStyle=rad(g,u,'#eef6d2','#cfe6a2','#a6cd70');g.fill();K(g,'#2f6b25',u*.16);el(g,0,0,u*.7,u*.66);K(g,'rgba(160,200,110,.6)',u*.05);for(let i=0;i<7;i++){const a=i/7*TAU+r()*.3;el(g,Math.cos(a)*u*.34,Math.sin(a)*u*.32,u*.09,u*.05,a);C(g,'#f6f8e4')}},
beet(g,u,r){cube(g,u,r,'#b8285e','#7a1238','rgba(60,0,20,.5)');el(g,-u*.3,-u*.3,u*.26,u*.08,-.2);C(g,'rgba(255,190,220,.35)')},
dates(g,u,r){g.rotate(r()*TAU);el(g,0,0,u,u*.55);g.fillStyle=rad(g,u,'#b0703f','#6b3517','#3a1a08');g.fill();K(g,'rgba(30,10,0,.5)',u*.05);for(let i=0;i<3;i++){g.beginPath();g.moveTo(-u*.6,(i-1)*u*.18);g.quadraticCurveTo(0,(i-1)*u*.18+(r()-.5)*u*.2,u*.6,(i-1)*u*.16);K(g,'rgba(40,15,0,.35)',u*.05)}el(g,-u*.35,-u*.22,u*.28,u*.08,-.15);C(g,'rgba(255,220,180,.35)')},
pomseed(g,u,r){g.rotate(r()*TAU);blob(g,u,u*.85,6,.2,r);g.fillStyle=rad(g,u,'#ff7a88','#d01c35','#7a0a1a');g.fill();el(g,-u*.3,-u*.3,u*.25,u*.15,-.4);C(g,'rgba(255,255,255,.6)')},
egg(g,u,r){flat(g,r,1.2);el(g,0,0,u,u*.72);g.fillStyle=rad(g,u,'#ffffff','#f7f2e4','#d9d0b8');g.fill();K(g,'rgba(150,140,110,.4)',u*.05);el(g,u*.04,u*.04,u*.48,u*.42);g.fillStyle=rad(g,u*.5,'#ffe07a','#f6b21f','#cf800a');g.fill()},
fries(g,u,r){g.rotate(r()*TAU);rr(g,-u,-u*.1,u*2,u*.2,u*.08);g.fillStyle=lin(g,-u*.1,u*.1,['#f8d27a','#e8a83a','#c27f1c']);g.fill();K(g,'rgba(120,70,10,.45)',u*.03)},
pecan(g,u,r){g.rotate(r()*TAU);el(g,0,0,u,u*.58);g.fillStyle=rad(g,u,'#d2843f','#9a4f1c','#5c2a0a');g.fill();K(g,'rgba(50,20,0,.5)',u*.06);g.beginPath();g.moveTo(-u*.85,0);g.lineTo(u*.85,0);K(g,'rgba(60,25,5,.6)',u*.08);for(const s of[-1,1])for(let i=0;i<3;i++){g.beginPath();g.arc((i-1)*u*.5,s*u*.08,u*.26,s>0?0:Math.PI,s>0?Math.PI:TAU);K(g,'rgba(60,25,5,.45)',u*.06)}el(g,-u*.3,-u*.25,u*.25,u*.08,-.2);C(g,'rgba(255,220,170,.45)')},
walnut(g,u,r){blob(g,u,u*.85,10,.3,r);g.fillStyle=rad(g,u,'#e6c08e','#b8854a','#7a5226');g.fill();K(g,'rgba(90,55,20,.5)',u*.06);for(let i=0;i<4;i++){g.beginPath();const a=r()*TAU;g.arc(Math.cos(a)*u*.3,Math.sin(a)*u*.3,u*.3,a,a+2);K(g,'rgba(110,70,30,.55)',u*.07)}},
seeds(g,u,r){g.scale(1,SQ);for(let i=0;i<46;i++){const a=r()*TAU,d=Math.sqrt(r())*u;el(g,Math.cos(a)*d,Math.sin(a)*d,u*.05,u*.028,r()*3);C(g,['#f6ecd0','#e8d6a4','#fff8e4','#d9c48e'][(r()*4)|0])}},
zaatar(g,u,r){g.scale(1,SQ);for(let i=0;i<70;i++){const a=r()*TAU,d=Math.sqrt(r())*u,s=u*(.025+r()*.03);el(g,Math.cos(a)*d,Math.sin(a)*d,s,s);C(g,['#6b7a3a','#8a9a4a','#4f5a2a','#b8a868'][(r()*4)|0])}},
shrimp(g,u,r){flat(g,r,1.3);arcS(g,0,0,u*.56,-.3,Math.PI*1.25,['#d45434','#f39673'],[u*.52,u*.4]);for(let i=0;i<5;i++){const a=-.05+i*.62,c=Math.cos(a)*u*.56,s=Math.sin(a)*u*.56;g.beginPath();g.moveTo(c*.62,s*.62);g.lineTo(c*1.38,s*1.38);K(g,'rgba(196,66,38,.55)',u*.05)}g.beginPath();g.arc(0,0,u*.42,.1,Math.PI*1.1);K(g,'rgba(255,222,206,.75)',u*.08);g.save();g.translate(Math.cos(-.3)*u*.56,Math.sin(-.3)*u*.56);g.rotate(-.3-Math.PI/2+.3);g.beginPath();g.moveTo(0,0);g.lineTo(-u*.34,-u*.4);g.lineTo(0,-u*.26);g.lineTo(u*.34,-u*.4);g.closePath();C(g,'#c63f28');g.restore();el(g,-u*.2,u*.42,u*.05,u*.16,.5);C(g,'rgba(70,25,10,.5)')}
};
function riceIcon(x,id){const p=RICEI[id],r=rng(hash(id));x.save();x.translate(36,40);x.scale(1,.78);el(x,0,0,29,27);C(x,p.bg);x.clip();for(let i=0;i<170;i++){const a=r()*TAU,d=Math.sqrt(r())*31;el(x,Math.cos(a)*d,Math.sin(a)*d,4.2,1.6,r()*3);C(x,p.gr[(r()*p.gr.length)|0])}if(p.fl)for(let i=0;i<16;i++){el(x,(r()-.5)*46,(r()-.5)*42,1.8,1.3,r()*3);C(x,p.fl[(r()*p.fl.length)|0])}if(p.ve)for(let i=0;i<12;i++){x.beginPath();const a=r()*TAU,d=r()*20;x.arc(Math.cos(a)*d,Math.sin(a)*d,5,r()*6,r()*6+1.4);K(x,p.ve[(r()*3)|0],1.8)}x.restore()}
function sauceIcon(x,id){const [m,d,l]=SAUCEI[id];x.save();x.translate(36,40);x.scale(1,.74);el(x,0,0,29,29);C(x,'#f7f4ec');K(x,'rgba(0,0,0,.14)',2);el(x,0,2,23,22);C(x,m);K(x,d,2.5);x.beginPath();x.arc(-2,0,12,3.4,5.6);K(x,l,4);x.restore()}
function icon(id){const c=$('i-'+id);if(!c)return;const x=c.getContext('2d'),it=IT[id];x.clearRect(0,0,72,72);if(it.draw==='rice')return riceIcon(x,id);if(it.draw==='sauce')return sauceIcon(x,id);
  const lk=LKI[id],n=lk.s>.165?1:lk.s>.075?3:6,u=n===1?25:n===3?15:9,pos=n===1?[[36,38]]:n===3?[[24,44],[48,45],[36,25]]:[[22,30],[39,23],[52,35],[27,48],[46,51],[37,38]];
  pos.forEach(([a,b],i)=>{x.save();x.translate(a,b);SP[lk.d](x,u,rng(hash(id)+i*31),i);x.restore()})}

/* Scene */
const cv=$('cv'),g=cv.getContext('2d'),stage=$('stage');
let W=0,H=0,DPR=1,SC=100,CX=0,CY=0,SX=0,TOPH=0,SEGOK=false,COL={bg:'#fff',ink:'#1c1a15',shade:'rgba(122,72,0,.42)',sink:'#1c1a15'};
let PCS=[],SV=[],PR=[],CR=[],TAGS=[],SL=null,settleAt=0,SPR={};
const TEX={},DZ={},BV={items:[],L:-D,tL:-D};
const P=(x,y,z)=>[CX+x*SC,CY+(z*SN-y*CS)*SC];
const SHD=(()=>{const c=document.createElement('canvas');c.width=c.height=64;const x=c.getContext('2d'),q=x.createRadialGradient(32,32,2,32,32,32);q.addColorStop(0,'rgba(20,12,0,.5)');q.addColorStop(1,'rgba(20,12,0,0)');x.fillStyle=q;x.fillRect(0,0,64,64);return c})();
const SPECK=(()=>{const c=document.createElement('canvas');c.width=256;c.height=128;const x=c.getContext('2d'),r=rng(7);for(let i=0;i<300;i++){x.fillStyle=r()<.5?'rgba(255,255,255,.4)':'rgba(0,0,0,.4)';x.beginPath();x.arc(r()*256,r()*128,r()*1.2+.3,0,TAU);x.fill()}return c})();

/* Height field over the bowl, so pieces pile up on what is already there */
const N=60,CELL=2/N,HB=new Float32Array(N*N),HM=new Float32Array(N*N);
const cc=i=>-1+(i+.5)*CELL,ci=v=>Math.max(0,Math.min(N-1,Math.floor((v+1)/CELL)));
function buildHB(L){const f=Math.max(0,Math.min(1,(L+D)/(D+LEVEL)));for(let j=0;j<N;j++)for(let i=0;i<N;i++){const x=cc(i),z=cc(j),r2=x*x+z*z,fl=r2>=1?0:-D*(1-r2);HB[j*N+i]=Math.max(fl,L+.055*f*(1-r2))}}
function smax(x,z,r){let m=-9;const i0=ci(x-r),i1=ci(x+r),j0=ci(z-r),j1=ci(z+r),rr2=r*r+CELL*CELL*.5;for(let j=j0;j<=j1;j++){const dz=cc(j)-z;for(let i=i0;i<=i1;i++){const dx=cc(i)-x;if(dx*dx+dz*dz<=rr2){const v=HM[j*N+i];if(v>m)m=v}}}return m>-9?m:HM[ci(z)*N+ci(x)]}
function stamp(x,z,r,b,t){const i0=ci(x-r),i1=ci(x+r),j0=ci(z-r),j1=ci(z+r);for(let j=j0;j<=j1;j++){const dz=cc(j)-z;for(let i=i0;i<=i1;i++){const dx=cc(i)-x,d2=(dx*dx+dz*dz)/(r*r);if(d2<1){const h=b+t*Math.sqrt(1-d2),k=j*N+i;if(h>HM[k])HM[k]=h}}}}
function settle(){HM.set(HB);for(const p of PCS){if(p.st===2)continue;const b=smax(p.x,p.z,p.fp*.55);p.ry=b+p.t*.5;stamp(p.x,p.z,p.fp,b,p.t)}}
const inside=(x,z,m)=>x*x+z*z<=m*m&&z<.58;
const gauss=()=>(Math.random()+Math.random()+Math.random()-1.5)*1.15;
function pickCenter(lk){if(lk.w)return[(Math.random()-.5)*.1,-.06];let best=[0,-.05],bs=1e9;
  for(let k=0;k<40;k++){const a=Math.random()*TAU,r=Math.sqrt(Math.random())*.6,x=Math.cos(a)*r,z=Math.sin(a)*r*.9-.04;if(!inside(x,z,.62))continue;let s=smax(x,z,.06)*2,n=2;for(let q=0;q<6;q++){const b=q/6*TAU;s+=smax(x+Math.cos(b)*lk.p*.8,z+Math.sin(b)*lk.p*.8,.05);n++}const v=s/n+Math.max(0,z)*.06+Math.random()*.012;if(v<bs){bs=v;best=[x,z]}}
  return best}
function slide(x,z,fp){for(let k=0;k<6;k++){let bx=x,bz=z,bh=smax(x,z,fp*.5);for(let a=0;a<8;a++){const an=a/8*TAU+k,nx=x+Math.cos(an)*fp*.7,nz=z+Math.sin(an)*fp*.7;if(!inside(nx,nz,RMAX-fp*.4))continue;const h=smax(nx,nz,fp*.5);if(h<bh-fp*.3){bh=h;bx=nx;bz=nz}}if(bx===x&&bz===z)break;x=bx;z=bz}return[x,z]}
function addIng(id,delay,hand){hand=hand||0;
  const lk=LKI[id],now=performance.now(),gap=RM?0:Math.min(60,420/lk.n),m=RMAX-lk.s*.4;
  buildHB(BV.tL);settle();const [cx,cz]=pickCenter(lk);let top=-9;
  for(let i=0;i<lk.n;i++){
    let x,z,k=0;do{x=cx+gauss()*lk.p;z=cz+gauss()*lk.p*.85;k++}while(!inside(x,z,m)&&k<20);
    if(!inside(x,z,m)){const d=Math.hypot(x,z)||1,f=m/d*.98;x*=f;z=Math.min(z*f,.56)}
    const fp=lk.s*(lk.fk||.75);[x,z]=slide(x,z,fp);
    const b=smax(x,z,fp*.55),ry=b+lk.t*.5;stamp(x,z,fp,b,lk.t);if(ry>top)top=ry;
    const y0=(CY+z*SN*SC+40+Math.random()*90)/(CS*SC);
    PCS.push({id,hand,v:(Math.random()*5)|0,x,z,y:RM?ry:Math.max(y0,ry+.5),vy:-1.2,ry,fp,t:lk.t,b:lk.b,f:lk.f||0,t0:now+delay+i*gap,st:0,sq:0,sp:(Math.random()-.5)*3,ph:Math.random()*TAU});
  }
  buildHB(BV.L);settle();
  TAGS.push({id,text:IT[id].name+(hand?` ×${hand+1}`:''),x:cx,z:cz,y:top+.1,t0:now+delay+(RM?0:420)});if(TAGS.length>3)TAGS.shift();
}
function remIng(id,from){from=from||0;const now=performance.now();for(const p of PCS)if(p.id===id&&(p.hand||0)>=from&&p.st!==2){if(p.st===0){p.dead=1;continue}p.st=2;p.pt=now+(RM?0:Math.random()*120)}settleAt=now+(RM?0:150);TAGS=TAGS.filter(t=>t.id!==id)}
function crumbs(p){const [x,y]=P(p.x,p.y,p.z),c=LKI[p.id].c;for(let i=0;i<3;i++)CR.push({x,y,vx:(Math.random()-.5)*170,vy:-110-Math.random()*170,l:0,c,r:1.5+Math.random()*2.2})}
function pour(id,half){if(RM)return;const p=RICEI[id],now=performance.now();for(let i=0;i<64;i++){let x,z,k=0;do{x=(Math.random()-.5)*1.3;z=(Math.random()-.5)*1.1-.05;k++}while((x*x+z*z>.4||(half&&x<.06))&&k<30);PR.push({x,z,y:(CY+z*SN*SC+20+Math.random()*140)/(CS*SC),vy:-1,t0:now+i*8,a:Math.random()*3,c:p.gr[(Math.random()*p.gr.length)|0]})}}
function syncBases(){
  for(const b of BV.items)if(!S.base.includes(b.id))b.dead=1;
  for(const id of S.base)if(!BV.items.some(b=>b.id===id&&!b.dead)){const n=BV.items.filter(b=>!b.dead).length;BV.items.push({id,x0:n?1.2:-1.2,x1:1.2,a:1,ta:1,dead:0});riceTex(id);pour(id,n>0)}
  const alive=S.base.map(id=>BV.items.find(b=>b.id===id&&!b.dead));
  if(alive.length===1){alive[0].tx0=-1.2;alive[0].tx1=1.2}
  if(alive.length===2){alive[0].tx0=-1.2;alive[0].tx1=0;alive[1].tx0=0;alive[1].tx1=1.2}
  for(const b of BV.items)if(b.dead){if(!alive.length)b.ta=0;else if(b.x1<=.01){b.tx0=-1.2;b.tx1=-1.2}else if(b.x0>=-.01){b.tx0=1.2;b.tx1=1.2}else b.ta=0}
  BV.tL=alive.length?LEVEL:-D;
}
function syncSauces(delay){const now=performance.now();for(const s of SV)if(!S.dressing.includes(s.id))s.dead=1;
  for(const id of S.dressing)if(!SV.some(s=>s.id===id&&!s.dead)){SV.push({id,t:0,tv:0,r:0,rv:0,fill:0,t0:now+(delay||0),dead:0});if(!S.side)TAGS.push({text:IT[id].name,x:0,z:-.1,y:.02,t0:now+(delay||0)+500,sauce:1})}
  S.dressing.forEach((id,i)=>{const s=SV.find(s=>s.id===id&&!s.dead);if(s)s.slot=i})}
function sync(step){step=step||0;syncBases();
  // one handful per one of an ingredient (p.hand numbers them), so 3 chicken drop 3 handfuls
  const want=new Map(S.pieces.map(id=>[id,S.qty[id]||1])),have=new Map();
  for(const p of PCS)if(p.st!==2&&!p.dead)have.set(p.id,Math.max(have.get(p.id)||0,(p.hand||0)+1));
  for(const [id,n] of have)if(!want.has(id))remIng(id);else if(n>want.get(id))remIng(id,want.get(id));
  let d=step&&S.base.length&&BV.L<LEVEL-.05?650:0;
  for(const [id,n] of want)for(let h=Math.min(have.get(id)||0,n);h<n;h++){addIng(id,d,h);d+=step}
  syncSauces(step?d+250:0);dirty()}
function wipe(){PCS=[];SV=[];PR=[];CR=[];TAGS=[];BV.items=[];BV.L=BV.tL=-D;buildHB(-D);settle();sync()}

function riceTex(id){let c=TEX[id];if(c)return c;const n=1024,k=n/2.2,p=RICEI[id],r=rng(hash(id));c=document.createElement('canvas');c.width=c.height=n;const x=c.getContext('2d');x.fillStyle=p.bg;x.fillRect(0,0,n,n);
  for(let i=0;i<7200;i++){const px=r()*n,py=r()*n,a=r()*Math.PI,l=(.034+r()*.014)*k,w=l*.36,ca=Math.cos(a),sa=Math.sin(a);x.setTransform(ca,sa,-sa,ca,px,py);x.fillStyle='rgba(60,40,10,.16)';x.beginPath();x.ellipse(1.5,2,l/2,w/2,0,0,TAU);x.fill();x.fillStyle=p.gr[(r()*p.gr.length)|0];x.beginPath();x.ellipse(0,0,l/2,w/2,0,0,TAU);x.fill();x.fillStyle='rgba(255,255,255,.42)';x.beginPath();x.ellipse(-l*.12,-w*.14,l*.24,w*.16,0,0,TAU);x.fill()}
  x.setTransform(1,0,0,1,0,0);
  if(p.fl)for(let i=0;i<900;i++){const px=r()*n,py=r()*n,s=4+r()*6;x.fillStyle=p.fl[(r()*p.fl.length)|0];x.beginPath();x.moveTo(px,py);x.lineTo(px+s*(r()-.2),py+s*(r()-.5));x.lineTo(px+s*(r()-.5),py+s*(r()+.2));x.closePath();x.fill()}
  if(p.ve){x.lineCap='round';for(let i=0;i<520;i++){const px=r()*n,py=r()*n,a=r()*TAU;x.beginPath();x.arc(px,py,10+r()*14,a,a+.8+r()*.8);x.strokeStyle=p.ve[(r()*3)|0];x.lineWidth=4+r()*2;x.stroke()}}
  return TEX[id]=c}
function sprite(id,v){const key=id+'|'+v;let c=SPR[key];if(c)return c;const lk=LKI[id],u=Math.max(2,lk.s*SC*DPR),n=Math.ceil(u*2.8)+4;c=document.createElement('canvas');c.width=c.height=n;const x=c.getContext('2d');x.translate(n/2,n/2);SP[lk.d](x,u,rng(hash(id)+v*7919),v);return SPR[key]=c}

function zig(a,offs){const ux=Math.cos(a),uz=Math.sin(a),pts=[];let dir=1;offs.forEach((d,i)=>{const L=Math.sqrt(Math.max(0,.41-d*d)),n=Math.max(3,Math.round(L*2/.028));for(let j=0;j<=n;j++){const t=(-L+2*L*j/n)*dir,w=Math.sin(j*.5+i*2)*.014;pts.push([ux*t-uz*(d+w),uz*t+ux*(d+w)])}dir=-dir});return pts}
const ZZ=[zig(.38,[-.44,-.22,0,.22,.44]),zig(-1,[-.36,-.12,.12,.36])];

let raf=0,last=0;
function dirty(){if(!raf)raf=requestAnimationFrame(frame)}
function frame(now){raf=0;const dt=last?Math.min(.034,Math.max(0,(now-last)/1000)):.016;last=now;const busy=step(dt,now);draw(now);if(busy){if(!raf)raf=requestAnimationFrame(frame)}else last=0}
function step(dt,now){
  let busy=false;
  if(SL){const t=Math.min(1,(now-SL.t0)/SL.d),e=t<.5?2*t*t:1-(2-2*t)*(2-2*t)/2;SX=SL.a+(SL.b-SL.a)*e;busy=true;if(t>=1){const f=SL.then;SL=null;if(f)f()}}
  let mv=false;const kx=1-Math.exp(-dt*(RM?80:7));
  for(const b of BV.items)for(const [c,t] of [['x0','tx0'],['x1','tx1'],['a','ta']]){if(b[t]===undefined)continue;const d=b[t]-b[c];if(Math.abs(d)>.002){b[c]+=d*kx;mv=true}else if(d){b[c]=b[t];mv=true}}
  BV.items=BV.items.filter(b=>!(b.dead&&(b.a<.02||b.x1-b.x0<.005)));
  const dl=BV.tL-BV.L;if(Math.abs(dl)>.0008){BV.L+=dl*(1-Math.exp(-dt*(RM?80:dl>0?3.4:4.5)));mv=true}else if(dl){BV.L=BV.tL;mv=true}
  if(mv){buildHB(BV.L);settle();busy=true}
  if(settleAt){busy=true;if(now>=settleAt){settleAt=0;settle()}}
  for(const p of PCS){
    if(p.st===0){if(now>=p.t0)p.st=1;else{busy=true;continue}}
    if(p.st===2){busy=true;if(now>=p.pt&&!p.cr){p.cr=1;crumbs(p)}if(now-p.pt>=260)p.dead=1;continue}
    if(p.y>p.ry+1e-4||p.vy>0){busy=true;p.vy-=G*dt;if(p.f&&p.vy<-p.f)p.vy=-p.f;p.y+=p.vy*dt;
      if(p.y<=p.ry){const v=-p.vy;p.y=p.ry;if(v>1.1&&p.b>0){p.vy=v*p.b;p.sq=Math.min(1,v*.09)}else{p.vy=0;if(!p.ld){p.ld=1;p.sq=Math.max(p.sq,.3)}}}}
    else if(p.y<p.ry-1e-4){busy=true;p.y+=(p.ry-p.y)*Math.min(1,dt*14);p.vy=0;if(p.ry-p.y<.001)p.y=p.ry}
    if(p.sq>.01){busy=true;p.sq*=Math.exp(-dt*12)}else p.sq=0;
  }
  if(PCS.some(p=>p.dead))PCS=PCS.filter(p=>!p.dead);
  for(const s of SV){
    if(now<s.t0){busy=true;continue}
    const wt=!s.dead&&!S.side?1:0,wr=!s.dead&&S.side?1:0;
    if(s.t!==wt){busy=true;s.tv=wt>s.t?1:-1;s.t=wt>s.t?Math.min(1,s.t+dt/(RM?.01:.8)):Math.max(0,s.t-dt/(RM?.01:.3))}else s.tv=0;
    const d=wr-s.r;if(RM){s.r=wr;s.rv=0}else if(Math.abs(d)>.001||Math.abs(s.rv)>.001){busy=true;s.rv+=(d*190-s.rv*13)*dt;s.r+=s.rv*dt;if(wr===0&&s.r<0){s.r=0;s.rv=0}}else{s.r=wr;s.rv=0}
    if(s.r>.6&&s.fill<1){busy=true;s.fill=Math.min(1,s.fill+dt*(RM?99:2.2))}
  }
  SV=SV.filter(s=>!(s.dead&&s.t<=0&&s.r<=.01));
  for(const q of PR){if(now<q.t0){busy=true;continue}q.vy-=G*dt;q.y+=q.vy*dt;busy=true;if(q.y<=BV.L+.02)q.dead=1}
  if(PR.length)PR=PR.filter(q=>!q.dead);
  for(const c of CR){c.l+=dt;c.vy+=900*dt;c.x+=c.vx*dt;c.y+=c.vy*dt;busy=true}
  if(CR.length)CR=CR.filter(c=>c.l<.55);
  if(TAGS.some(t=>now-t.t0<1800))busy=true;else TAGS=[];
  return busy;
}

/* Drawing */
function lip(back){g.beginPath();if(back){g.ellipse(CX,CY,RO*SC,RO*SN*SC,0,Math.PI,TAU);g.ellipse(CX,CY,SC,SN*SC,0,TAU,Math.PI,true)}else{g.ellipse(CX,CY,RO*SC,RO*SN*SC,0,Math.PI,0,true);g.ellipse(CX,CY,SC,SN*SC,0,0,Math.PI)}g.closePath();
  const q=g.createLinearGradient(CX-RO*SC,0,CX+RO*SC,0);q.addColorStop(0,back?'#d6c29c':'#c9b088');q.addColorStop(.35,back?'#f3e7cc':'#e7d4ae');q.addColorStop(1,back?'#c9b287':'#b39a6e');g.fillStyle=q;g.fill()}
function back(){
  let [x,y]=P(.22,-DO,.18);g.save();g.translate(x,y);g.scale(1,SN);let q=g.createRadialGradient(0,0,.3*SC,0,0,1.3*SC);q.addColorStop(0,COL.shade);q.addColorStop(1,'rgba(0,0,0,0)');g.fillStyle=q;g.beginPath();g.arc(0,0,1.3*SC,0,TAU);g.fill();g.restore();
  [x,y]=P(.03,-DO,.04);g.save();g.translate(x,y);g.scale(1,SN);q=g.createRadialGradient(0,0,.2*SC,0,0,.62*SC);q.addColorStop(0,COL.shade);q.addColorStop(1,'rgba(0,0,0,0)');g.fillStyle=q;g.beginPath();g.arc(0,0,.62*SC,0,TAU);g.fill();g.restore();
  g.beginPath();g.ellipse(CX,CY,SC,SN*SC,0,0,TAU);q=g.createLinearGradient(0,CY-SN*SC,0,CY+SN*SC);q.addColorStop(0,'#336649');q.addColorStop(.55,'#1d3d2b');q.addColorStop(1,'#0e2318');g.fillStyle=q;g.fill();
  g.save();g.clip();g.globalAlpha=.25;g.drawImage(SPECK,CX-SC,CY-SN*SC,2*SC,2*SN*SC);g.globalAlpha=1;el(g,CX+.28*SC,CY-.5*SN*SC,.5*SC,.2*SN*SC);C(g,'rgba(255,255,255,.07)');g.restore();
  lip(true);g.beginPath();g.ellipse(CX,CY,SC,SN*SC,0,Math.PI,TAU);K(g,'rgba(15,40,26,.6)',1.2);
}
function base(){
  if(!BV.items.length||BV.L<=-D+.004)return;const L=BV.L,f=Math.max(0,Math.min(1,(L+D)/(D+LEVEL))),rL=Math.sqrt(Math.max(0,1+L/D)),[bx,by]=P(0,L+.03*f,0);let am=0;
  g.save();g.beginPath();g.ellipse(CX,CY,SC,SN*SC,0,0,TAU);g.clip();
  for(const b of BV.items){if(b.a<=0||b.x1-b.x0<=0)continue;am=Math.max(am,b.a);const tex=riceTex(b.id);g.save();g.beginPath();g.ellipse(bx,by,rL*SC,rL*SN*SC,0,0,TAU);g.clip();g.beginPath();g.rect(CX+b.x0*SC,by-SC,(b.x1-b.x0)*SC,2*SC);g.clip();g.globalAlpha=b.a;g.translate(bx,by);g.scale(SC,SN*SC);g.drawImage(tex,-1.1,-1.1,2.2,2.2);g.restore()}
  g.globalAlpha=am;g.translate(bx,by);g.scale(1,SN);const q=g.createRadialGradient(-.25*SC,-.35*SC,.05*SC,0,0,Math.max(.06*SC,rL*SC));q.addColorStop(0,'rgba(255,255,236,.24)');q.addColorStop(.55,'rgba(255,255,236,0)');q.addColorStop(1,'rgba(40,24,4,.38)');g.fillStyle=q;g.beginPath();g.arc(0,0,rL*SC,0,TAU);g.fill();
  g.restore();g.globalAlpha=1}
function grains(){if(!PR.length)return;const now=performance.now(),s=Math.max(1.4,.017*SC);for(const q of PR){if(now<q.t0)continue;const [x,y]=P(q.x,q.y,q.z);el(g,x,y,s,s*.45,q.a);C(g,q.c)}}
function pieces(now){
  const v=PCS.filter(p=>p.st);v.sort((a,b)=>(a.y*SN+a.z*CS)-(b.y*SN+b.z*CS));
  for(const p of v){const spr=sprite(p.id,p.v);let k=1,al=1;
    if(p.st===2&&now>=p.pt){const t=Math.min(1,(now-p.pt)/260);k=t<.3?1+.25*t/.3:1.25*(1-(t-.3)/.7);al=t<.45?1:Math.max(0,1-(t-.45)/.55)}
    const h=p.y-p.ry;let [x,y]=P(p.x,p.y,p.z);if(p.f&&h>0)x+=Math.sin(now*.005+p.ph)*Math.min(h,1)*.12*SC;
    const sa=Math.max(0,1-h/1.3)*al;if(sa>.03){const [sx,sy]=P(p.x+.02,p.ry-p.t*.42,p.z+.025),w=p.fp*2.4*SC*k;g.globalAlpha=sa*.8;g.drawImage(SHD,sx-w/2,sy-w*SN/2,w,w*SN)}
    g.globalAlpha=al;const w=spr.width/DPR*k,hh=spr.height/DPR*k,rot=h>.01?p.sp*Math.min(h,1.3):0;
    if(rot||p.sq){g.save();g.translate(x,y);g.rotate(rot);if(p.sq)g.scale(1+.22*p.sq,1-.3*p.sq);g.drawImage(spr,-w/2,-hh/2,w,hh);g.restore()}else g.drawImage(spr,x-w/2,y-hh/2,w,hh)}
  g.globalAlpha=1}
function drizzle(s){if(s.t<=.001){delete DZ[s.id];return}const pts=ZZ[s.slot||0],n=Math.max(2,Math.floor(pts.length*s.t)),[m,d,l]=SAUCEI[s.id],o=[];
  for(let i=0;i<n;i++){const [x,z]=pts[i];o.push(P(x,smax(x,z,.03)+.016+(s.slot?.006:0),z))}DZ[s.id]=o;
  const path=()=>{g.beginPath();g.moveTo(o[0][0],o[0][1]);for(let i=1;i<o.length-1;i++)g.quadraticCurveTo(o[i][0],o[i][1],(o[i][0]+o[i+1][0])/2,(o[i][1]+o[i+1][1])/2);g.lineTo(o[o.length-1][0],o[o.length-1][1])};
  const w=Math.max(3,.032*SC);g.lineCap='round';g.lineJoin='round';
  g.save();g.translate(0,1.4);path();g.globalAlpha=.55;K(g,d,w+2);g.restore();path();K(g,m,w);g.save();g.translate(-.6,-1);path();g.globalAlpha=.6;K(g,l,Math.max(1,w*.28));g.restore();
  if(s.tv>0){const [hx,hy]=o[o.length-1];el(g,hx,hy-w*1.6,w*.5,w*.75);C(g,m)}}
function ao(){g.save();g.beginPath();g.ellipse(CX,CY,SC,SN*SC,0,0,TAU);g.clip();g.translate(CX,CY-.12*SN*SC);g.scale(1,SN);const q=g.createRadialGradient(0,0,.6*SC,0,0,1.1*SC);q.addColorStop(0,'rgba(0,0,0,0)');q.addColorStop(1,'rgba(0,0,0,.45)');g.fillStyle=q;g.fillRect(-1.3*SC,-1.3*SC,2.6*SC,2.6*SC);g.restore()}
function front(){
  g.beginPath();g.ellipse(CX,CY,RO*SC,RO*SN*SC,0,Math.PI,0,true);for(const [x,y] of ENV)g.lineTo(CX+x*SC,CY+y*SC);g.closePath();
  let q=g.createLinearGradient(CX-RO*SC,0,CX+RO*SC,0);q.addColorStop(0,'#123322');q.addColorStop(.2,'#2f6d4a');q.addColorStop(.42,'#25593d');q.addColorStop(.75,'#173f2a');q.addColorStop(1,'#0c2216');g.fillStyle=q;g.fill();
  g.save();g.clip();const hb=(DO*CS+RF*SN+.05)*SC;q=g.createLinearGradient(0,CY,0,CY+hb);q.addColorStop(0,'rgba(255,255,255,.05)');q.addColorStop(1,'rgba(0,0,0,.3)');g.fillStyle=q;g.fillRect(CX-RO*SC,CY,2*RO*SC,hb);
  g.globalAlpha=.35;g.drawImage(SPECK,CX-RO*SC,CY,2*RO*SC,hb);g.globalAlpha=1;el(g,CX-.62*SC,CY+.4*SC,.07*SC,.2*SC,-.25);C(g,'rgba(255,255,255,.13)');g.restore();
  lip(false);g.beginPath();g.ellipse(CX,CY,RO*SC,RO*SN*SC,0,Math.PI,0,true);K(g,'rgba(80,60,30,.4)',1.2);g.beginPath();g.ellipse(CX,CY,SC,SN*SC,0,0,Math.PI);K(g,'rgba(255,250,236,.7)',1)}
function wrap(t,mw){const out=[];let line='';for(const s of t.split(' ')){const tr=line?line+' '+s:s;if(g.measureText(tr).width>mw&&line){out.push(line);line=s}else line=tr}out.push(line);return out.slice(0,3)}
function ramekin(s){if(s.r<.01)return;const [m,d,l]=SAUCEI[s.id],[bx,by]=P(s.slot?-RX:RX,-DO,RZ),rx=.25*SC,ry=rx*SN,ht=.17*CS*SC,k=Math.max(0,s.r);
  g.save();g.translate(bx,by);g.scale(k,k);
  g.save();g.scale(1,SN);const q=g.createRadialGradient(.07*SC,.05*SC,.05*SC,.07*SC,.05*SC,.38*SC);q.addColorStop(0,COL.shade);q.addColorStop(1,'rgba(0,0,0,0)');g.fillStyle=q;g.beginPath();g.arc(.07*SC,.05*SC,.38*SC,0,TAU);g.fill();g.restore();
  g.beginPath();g.moveTo(-rx,-ht);g.lineTo(-rx,0);g.ellipse(0,0,rx,ry,0,Math.PI,0,true);g.lineTo(rx,-ht);g.ellipse(0,-ht,rx,ry,0,0,Math.PI);g.closePath();
  const q2=g.createLinearGradient(-rx,0,rx,0);q2.addColorStop(0,'#c9c2b2');q2.addColorStop(.3,'#fbf9f3');q2.addColorStop(.7,'#e7e1d4');q2.addColorStop(1,'#b5ad9b');g.fillStyle=q2;g.fill();
  el(g,0,-ht,rx,ry);C(g,'#fdfbf6');el(g,0,-ht,rx*.86,ry*.86);C(g,'#d6cfbf');
  if(s.fill>.01){const f=s.fill;el(g,0,-ht+.015*SC,rx*.8*f,ry*.8*f);const q3=g.createLinearGradient(0,-ht-ry,0,-ht+ry);q3.addColorStop(0,l);q3.addColorStop(1,m);g.fillStyle=q3;g.fill();K(g,d,1.2);el(g,-rx*.28*f,-ht-ry*.2*f,rx*.2*f,ry*.12*f,-.2);C(g,'rgba(255,255,255,.55)')}
  const fs=Math.round(Math.max(13,Math.min(17,SC*.065)));g.font=`650 ${fs}px ${FONT}`;g.fillStyle=COL.sink;g.textAlign='center';g.textBaseline='top';wrap(IT[s.id].name,rx*RW).forEach((t,i)=>g.fillText(t,0,ry+8+i*(fs+3)));
  g.restore()}
function crumbsD(){for(const c of CR){g.globalAlpha=Math.max(0,1-c.l/.55);el(g,c.x,c.y,c.r,c.r);C(g,c.c)}g.globalAlpha=1}
function tags(now){if(!TAGS.length)return;const fs=Math.round(Math.max(13,Math.min(16,SC*.06)));g.font=`650 ${fs}px ${FONT}`;g.textAlign='center';g.textBaseline='middle';
  for(const t of TAGS){const a=(now-t.t0)/1000;if(a<0||a>1.8)continue;const al=a<.15?a/.15:a>1.4?(1.8-a)/.4:1,y0=t.sauce?P(0,smax(0,-.1,.2)+.05,-.1)[1]:P(t.x,t.y,t.z)[1],x=P(t.x,0,t.z)[0],h=fs*1.9,y=Math.max(TOPH+h/2+4,y0-fs*1.5),w=g.measureText(t.text).width+fs*1.4;
    g.globalAlpha=al;rr(g,x-w/2,y-h/2,w,h,h/2);C(g,COL.bg);g.fillStyle=COL.ink;g.fillText(t.text,x,y+1)}
  g.globalAlpha=1}
function hint(){if(S.base.length||PCS.length||BV.items.length||SV.length)return;const fs=Math.round(Math.max(14,Math.min(20,SC*.075)));g.font=`650 ${fs}px ${FONT}`;g.textAlign='center';g.textBaseline='middle';g.fillStyle='rgba(255,255,255,.72)';g.fillText(TXT.hint,CX,CY+.12*SC)}
function draw(now){g.setTransform(DPR,0,0,DPR,0,0);g.clearRect(0,0,W,H);if(SX)g.translate(SX,0);back();base();grains();pieces(now);for(const s of SV)drizzle(s);ao();hint();front();for(const s of SV)ramekin(s);crumbsD();tags(now)}

function segVis(){$('sseg').hidden=!(SEGOK&&S.dressing.length)}
function layout(){const r=stage.getBoundingClientRect(),dpr=Math.min(2,window.devicePixelRatio||1);W=r.width;H=r.height;cv.width=Math.max(1,Math.round(W*dpr));cv.height=Math.max(1,Math.round(H*dpr));
  SEGOK=false;const top=$('top').offsetHeight+2,av=Math.max(120,H-(SEGOK?62:6)-top);TOPH=top;
  /* Sauce cups sit in front of the bowl on tall stages and beside it on short, wide ones, whichever leaves the bigger bowl */
  const f=Math.min((W-32)/2.8,(av-42)/1.75),sd=Math.min((W-16)/3.66,(av-42)/1.45,(av-6)/1.64),side=sd>f,sc=Math.max(50,Math.min(side?sd:f,460));
  RX=side?1.38:1.05;RZ=side?.1:.6;RW=side?3.4:2.7;
  if(Math.abs(sc-SC)>.5||dpr!==DPR)SPR={};SC=sc;DPR=dpr;CX=W/2;
  const span=side?Math.max(1.64*SC+6,1.45*SC+42):1.75*SC+42;CY=top+.68*SC+Math.max(0,(av-span)/2);segVis();hideTag();dirty()}
function readCols(){const c=id=>getComputedStyle($(id)).color;COL={bg:c('pb'),ink:c('pi'),shade:c('ps'),sink:c('pk')};dirty()}

/* Tap an ingredient in the bowl to name it, with a quick remove */
function hit(px,py){
  const vis=PCS.filter(p=>p.st===1&&p.y-p.ry<.05).sort((a,b)=>(b.y*SN+b.z*CS)-(a.y*SN+a.z*CS));
  for(const p of vis){const [x,y]=P(p.x,p.y,p.z),r=Math.max(14,LKI[p.id].s*SC*.85);if((px-x)*(px-x)+(py-y)*(py-y)<r*r)return p.id}
  for(const s of SV){if(s.dead)continue;if(s.r>.5){const [x,y]=P(s.slot?-RX:RX,-DO+.12,RZ);if(Math.abs(px-x)<.32*SC&&Math.abs(py-y)<.28*SC)return s.id}const z=DZ[s.id];if(s.t>.5&&z)for(const [x,y] of z)if((px-x)*(px-x)+(py-y)*(py-y)<110)return s.id}
  if(S.base.length&&BV.L>-D+.08){const dx=(px-CX)/SC,dy=(py-CY)/(SN*SC);if(dx*dx+dy*dy<.85)return S.base.length>1&&px>CX?S.base[1]:S.base[0]}
  return null}
let tagT=0;
function showTag(id,x,y){const t=$('tag'),ts=$('tags'),dr=IT[id].draw==='sauce';t.dataset.id=id;$('tagt').textContent=IT[id].name;ts.hidden=!dr;ts.textContent=S.side?TXT.pour:TXT.side;t.hidden=false;const w=t.offsetWidth;t.style.left=Math.max(w/2+8,Math.min(W-w/2-8,x))+'px';t.style.top=Math.max(t.offsetHeight+22,y)+'px';clearTimeout(tagT);tagT=setTimeout(hideTag,4500)}
function hideTag(){$('tag').hidden=true}
cv.addEventListener('pointerdown',e=>{const r=cv.getBoundingClientRect(),x=e.clientX-r.left,y=e.clientY-r.top,h=hit(x-SX,y);if(h)showTag(h,x,y);else hideTag()});
cv.addEventListener('pointermove',e=>{if(e.pointerType!=='mouse')return;const r=cv.getBoundingClientRect();cv.style.cursor=hit(e.clientX-r.left-SX,e.clientY-r.top)?'pointer':''});
$('tagx').addEventListener('click',()=>{const id=$('tag').dataset.id;hideTag();if(IT[id])opts.onRemove(id)});
$('tags').addEventListener('click',()=>{hideTag();opts.onSide()});

function thumb(c,p){const x=c.getContext('2d'),n=c.width,r=n/2,rd=rng(7),s=split(p);x.clearRect(0,0,n,n);
  el(x,r,r,r-1,r-1);C(x,'#24583b');el(x,r,r,r*.9,r*.9);C(x,'#e6d6b4');el(x,r,r,r*.82,r*.82);C(x,'#1d3d2b');
  if(s.leaves.length){x.save();el(x,r,r,r*.74,r*.74);x.clip();x.fillStyle=LKI[s.leaves[0]].c;x.fillRect(0,0,n,n);for(let k=0;k<26;k++){el(x,rd()*n,rd()*n,n*.07,n*.04,rd()*3);C(x,LKI[s.leaves[k%s.leaves.length]].c);el(x,rd()*n,rd()*n,n*.05,n*.02,rd()*3);C(x,'rgba(255,255,255,.18)')}x.restore()}
  s.base.forEach((id,i)=>{const p=RICEI[id];x.save();el(x,r,r,r*.74,r*.74);x.clip();if(s.base.length>1){x.beginPath();x.rect(i?r:0,0,r,n);x.clip()}x.fillStyle=p.bg;x.fillRect(0,0,n,n);for(let k=0;k<90;k++){el(x,rd()*n,rd()*n,n*.03,n*.012,rd()*3);C(x,p.gr[(rd()*p.gr.length)|0])}x.restore()});
  const it=s.pieces.filter(id=>IT[id].draw!=='leaves').slice(0,7),sz=n*.4;
  it.forEach((id,i)=>{const a=i/it.length*TAU-Math.PI/2,d=it.length>1?r*.36:0,ic=$('i-'+id);if(ic)x.drawImage(ic,r+Math.cos(a)*d-sz/2,r+Math.sin(a)*d-sz/2,sz,sz)});
  if(s.dressing.length&&!p.side){x.beginPath();x.moveTo(r*.5,r*.75);x.quadraticCurveTo(r,r*1.45,r*1.5,r*.8);x.lineCap='round';K(x,SAUCEI[s.dressing[0]][0],n*.045)}}

let alive = true;
function destroy() {
  if (!alive) return;
  alive = false;
  ro.disconnect();
  mo.disconnect();
  if (raf) cancelAnimationFrame(raf);
}
const ro = new ResizeObserver(() => (stage.isConnected ? layout() : destroy()));
ro.observe(stage);
const mo = new MutationObserver(() => (stage.isConnected ? readCols() : destroy()));
mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "class", "style"] });
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => alive && readCols());
buildHB(-D); settle(); layout(); readCols();
if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { if (alive) { layout(); readCols(); } });
let k = 0;
const warm = () => { const ids = Object.keys(RICEI); const id = ids[k++]; if (id && alive) { riceTex(id); setTimeout(warm, 450); } };
setTimeout(warm, 3500);
return {
  /** Show these picks; `step` (ms) staggers the ingredients that drop in. */
  set(p, step) { const s = split(p); S.base = s.base; S.pieces = s.pieces; S.dressing = s.dressing; S.side = !!p.side; S.qty = { ...(p.qty || {}) }; hideTag(); sync(step || 0); },
  icons() { for (const id in IT) icon(id); },
  thumb, layout, destroy,
};
}

window.Bowl = { quote, scene, freeOf, drawOf };
})();
