"use strict";
/* طلبات الأكل — PWA. Hash routes, one JSON API, re-render on every change. */

const $ = (s, el = document) => el.querySelector(s);

// ---------- language ----------
// Arabic (right to left) or English (left to right): the person's choice, else the phone's language.
// index.html sets <html lang dir> the same way before the page draws.
const LANG = (() => {
  try { const l = localStorage.getItem("lang"); if (l === "ar" || l === "en") return l; } catch {}
  return /^ar\b/i.test(navigator.language || "") ? "ar" : "en";
})();
const EN = LANG === "en";
/** The app's wording in the person's language: tr("رجوع", "Back") */
const tr = (ar, en) => (EN ? en : ar);
const view = $("#view");
const S = { me: null, page: null, timer: null, data: {}, ui: { q: "", cat: "", plat: "" }, favs: { r: new Set(), i: new Set() } };

// ---------- helpers ----------

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const amount = (h) => (h % 100 === 0 ? String(h / 100) : (h / 100).toFixed(2));
const money = (h) => `${amount(h)} ${tr("ر.س", "SAR")}`;
const signed = (h) => (h > 0 ? "+" : "") + money(h);
const fee = (h) => (h ? money(h) : tr("مجاني", "Free"));
const toHalalas = (v) => {
  const t = String(v ?? "").trim().replace(/[٠-٩]/g, (d) => "٠١٢٣٤٥٦٧٨٩".indexOf(d)).replace("٫", ".").replace(",", ".");
  return /^\d+(\.\d+)?$/.test(t) ? Math.round(parseFloat(t) * 100) : null;
};
const clockFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Riyadh", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const dateFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Riyadh", day: "2-digit", month: "2-digit" });
const clock = (ts) => clockFmt.format(new Date(ts * 1000));
const day = (ts) => dateFmt.format(new Date(ts * 1000));
const now = () => Math.floor(Date.now() / 1000);
function left(ts) {
  const s = ts - now();
  if (s <= 0) return tr("انتهى", "Ended");
  const m = Math.floor(s / 60), sec = s % 60;
  // the clock digits read left to right, but "1س 20د" is Arabic and must read right to left inside them
  if (m >= 60) return tr(`\u2067${Math.floor(m / 60)}س ${m % 60}د\u2069`, `${Math.floor(m / 60)}h ${m % 60}m`);
  return `${m}:${String(sec).padStart(2, "0")}`;
}
const countdown = (ts) => `<span class="count" data-until="${ts}">${left(ts)}</span>`;
const itemLabel = (l) => l.item + (l.variant ? ` (${l.variant})` : "");
// a dish can be shared: l.with = [{user, status: pending|accepted}], l.parts = {uid: what they pay}
const partOf = (l, uid) => l.parts?.[uid] ?? (l.user.id === uid ? l.price * l.qty : 0);
const sharers = (l) => (l.with || []).filter((w) => w.status === "accepted");
const sharesWithMe = (l) => sharers(l).some((w) => w.user.id === S.me.id);
const invitedMe = (l) => (l.with || []).some((w) => w.user.id === S.me.id && w.status === "pending");
const firstName = (u) => u.name.split(" ")[0];
const eatersOf = (lines) => [...new Set(lines.flatMap((l) => [l.user.id, ...sharers(l).map((w) => w.user.id)]))];

// looks: emoji per food type / dish, and a stable colour per name
const EMOJI = [
  [/بيبسي|ببسي|كولا|سفن|ميرندا|مشروب|عصير|موية|مياه|ماء|لبن|pepsi|cola|coke|7up|sprite|mirinda|fanta|drink|juice|water|soda|laban|buttermilk|smoothie|lemonade|mojito/i, "🥤"], [/بطاطس|فرايز|بطاطا|fries|potato|wedges/i, "🍟"], [/صوص|ثومية|مايونيز|sauce|garlic|toum|mayo|ketchup|dip/i, "🥫"],
  [/شاورما|تورتيلا|راب|shawarma|shawerma|tortilla|wrap|burrito/i, "🌯"], [/برجر|برقر|burger/i, "🍔"], [/بيتزا|pizza/i, "🍕"], [/ايسكريم|آيسكريم|آيس كريم|ايس كريم|جيلاتو|ice ?cream|gelato/i, "🍦"], [/باستا|معكرونة|مكرونة|سباغيتي|لازانيا|pasta|macaroni|spaghetti|lasagn|penne|fettuccine/i, "🍝"],
  [/سوشي|ياباني|sushi|japanese/i, "🍣"], [/سلط|صحي|دايت|salad|healthy|diet/i, "🥗"], [/سمك|بحري|روبيان|جمبري|fish|seafood|shrimp|prawn/i, "🐟"], [/فلافل|طعمية|falafel/i, "🧆"],
  [/مشاوي|مشويات|كباب|شيش|تكا|فحم|grill|kebab|kabab|shish|tikka|charcoal|bbq/i, "🍢"], [/رز|مندي|كبسة|بخاري|مضغوط|مظبي|برياني|هندي|rice|mandi|kabsa|bukhari|madghout|mathbi|biryani|indian/i, "🍛"],
  [/دجاج|بروستد|مقلي|ستربس|نقرز|وجبة|chicken|broast|fried|strips|nuggets|meal|combo/i, "🍗"], [/ساندو|سندو|صامولي|sandwich|sub\b|samoli/i, "🥪"], [/حلى|حلويات|كيك|كنافة|آيس|dessert|sweet|cake|kunafa|knafeh|cookie|brownie/i, "🍰"],
  [/قهوة|كافيه|لاتيه|coffee|cafe|café|latte|espresso|cappuccino|americano|mocha/i, "☕"], [/فطور|فول|بيض|breakfast|foul|egg|omelet/i, "🍳"],
];
// a photo per food type for the filter row on the home page (webapp/cuisines/<name>.png); most specific first
const CUISINE = [
  [/شاورما|shawarma|shawerma/i, "shawarma"], [/بيتزا|pizza/i, "pizza"], [/برجر|برقر|burger/i, "burger"], [/ايسكريم|آيسكريم|آيس كريم|ايس كريم|جيلاتو|ice ?cream|gelato/i, "icecream"],
  [/باستا|معكرونة|مكرونة|سباغيتي|لازانيا|pasta|macaroni|spaghetti|lasagn/i, "pasta"], [/سوشي|sushi/i, "sushi"], [/ياباني|رامن|japanese|ramen/i, "japanese"], [/كوري|korean/i, "korean"],
  [/صيني|آسيوي|اسيوي|تايلندي|chinese|asian|thai/i, "asian"], [/هندي|برياني|indian|biryani/i, "indian"], [/باكستاني|pakistani/i, "pakistani"], [/مكسيكي|تاكو|mexican|taco/i, "mexican"],
  [/لبناني|مناقيش|فطائر|lebanese|manakeesh|manakish|fatayer|pies/i, "lebanese"], [/مصري|كشري|egyptian|koshari|koshary/i, "egyptian"], [/إيطالي|ايطالي|italian/i, "italian"], [/أمريكي|امريكي|سناك|american|snack/i, "american"],
  [/فلافل|طعمية|falafel/i, "falafel"], [/سلط|salad/i, "salad"], [/صحي|دايت|healthy|diet/i, "healthy"], [/نباتي|vegan|vegetarian/i, "vegan"], [/نقانق|هوت دوق|هوت دوج|hot ?dog|sausage/i, "hotdog"],
  [/بحري|سمك|روبيان|جمبري|seafood|fish|shrimp|prawn/i, "seafood"], [/مشاوي|مشويات|كباب|شيش|تكا|فحم|grill|kebab|kabab|shish|tikka|charcoal|bbq/i, "grills"], [/ملحمة|لحوم|ستيك|butcher|meat|steak/i, "butcher"],
  [/دجاج مقلي|بروستد|مقلي|ستربس|سريع|fried chicken|broast|fried|strips|fast ?food/i, "fastfood"], [/رز|مندي|كبسة|بخاري|مضغوط|مظبي|سعودي|شعبي|rice|mandi|kabsa|bukhari|madghout|mathbi|saudi|traditional/i, "saudi"],
  [/عربي|arab/i, "arabic"], [/ساندو|سندو|صامولي|sandwich|samoli/i, "sandwich"], [/فطور|فول|بيض|إفطار|افطار|breakfast|foul|egg/i, "breakfast"], [/معجنات|كرواسون|pastr|croissant/i, "pastry"],
  [/مخبوزات|مخبز|دونات|baker|bread|donut|doughnut/i, "bakery"], [/حلى|حلويات|كيك|كنافة|dessert|sweet|cake|kunafa|knafeh/i, "dessert"], [/قهوة|كافيه|لاتيه|coffee|cafe|café|latte/i, "coffee"], [/محمصة|محامص|roaster/i, "roastery"],
  [/عصير|عصائر|juice/i, "juice"], [/مشروب|بيبسي|كولا|drink|beverage|pepsi|cola/i, "drinks"], [/بقالة|سوبر ?ماركت|ماركت|grocery|groceries|supermarket|market/i, "grocery"], [/خيري|صدقة|charity/i, "charity"],
  [/عالمي|international|world/i, "international"],
];
const typePhoto = (t) => { const hit = CUISINE.find(([re]) => re.test(t || "")); return hit && `/cuisines/${hit[1]}.png?v=1`; };
const typeIcon = (t) => (typePhoto(t) ? `<img src="${typePhoto(t)}" alt="" loading="lazy" onerror="this.replaceWith('${typeEmoji(t)}')">` : typeEmoji(t));
const typeEmoji = (t) => (EMOJI.find(([re]) => re.test(t || "")) || [0, "🍽"])[1];
const restEmoji = (r) => typeEmoji((r.types || []).join(" ") || r.restaurant || r.name);
const dishEmoji = (name, fallback) => { const e = typeEmoji(name); return e === "🍽" ? fallback : e; };
const hue = (s) => [...String(s)].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);
const coverBg = (s) => { const h = hue(s); return `background:linear-gradient(135deg,hsl(${h} 78% 60%),hsl(${(h + 35) % 360} 85% 46%))`; };
/** A restaurant's real photo (from its delivery app page) when we have one, else its colour gradient and emoji. */
const photoOf = (rid) => S.me?.covers?.[rid];
const logoOf = (rid) => S.me?.logos?.[rid];
const logoBox = (name, rid, cls = "logo") => logoOf(rid)
  ? `<div class="${cls} has-img"><img src="${logoOf(rid)}" alt="" loading="lazy"></div>` : `<div class="${cls}">${esc(initial(name))}</div>`;
const coverOf = (name, rid) => (photoOf(rid) ? `background:var(--fill) url('${photoOf(rid)}') center/cover no-repeat` : coverBg(name));
const coverEmo = (rid, emo) => (photoOf(rid) ? "" : emo);
const initial = (s) => [...String(s || "").replace(/^ال(?=..)/, "")][0] || tr("؟", "?");
const ava = (u, online = false, size = "") =>
  `<span class="ava ${size}" style="background:hsl(${hue(u.name)} 58% 32%)">${esc(initial(u.name))}${u.photo ? `<img data-av="${esc(u.photo)}" alt="">` : ""}${online ? `<i class="online"></i>` : ""}</span>`;
const svg = (d) => `<svg class="i" viewBox="0 0 24 24">${d}</svg>`;

/* Profile photos are behind the login at /api/avatar/... A plain <img> can't send the header that gets past
   ngrok's warning page, so each photo is fetched once with it and shown from memory; the letter stays if it fails. */
const avatars = new Map();
function showAvatar(img) {
  const url = img.dataset.av;
  let p = avatars.get(url);
  if (!p) {
    p = fetch(url, { credentials: "same-origin", headers: { "ngrok-skip-browser-warning": "1" } })
      .then((r) => (r.ok && (r.headers.get("content-type") || "").startsWith("image/") ? r.blob() : Promise.reject(new Error("no photo"))))
      .then((b) => URL.createObjectURL(b));
    avatars.set(url, p);
    p.catch(() => avatars.delete(url));
  }
  p.then((src) => { img.src = src; }, () => img.remove());
}
/** A profile photo full size over the page. It grows out of the small one (`from`, a selector: the page may
    redraw under it) and shrinks back into it; a tap anywhere (or Esc) closes it. */
/** A dish photo opens big instead of adding the dish; the rest of the row still adds it. */
document.addEventListener("click", (e) => {
  const img = e.target.closest?.(".dish .pic.has-img img");
  if (!img) return;
  e.preventDefault();
  e.stopPropagation();
  const d = img.closest(".dish");
  viewPhoto(img.src, d.dataset.name, `.dish[data-item="${d.dataset.item}"] .pic`, true);
}, true);

function viewPhoto(src, name, from, dish = false) {
  const v = document.createElement("div");
  v.className = "photo-view" + (dish ? " dish-view" : "");
  v.innerHTML = `<div class="pv-bg"></div><figure><img src="${esc(src)}" alt=""><figcaption>${esc(name)}</figcaption></figure>`;
  document.body.appendChild(v);
  const img = $("img", v), bg = $(".pv-bg", v), cap = $("figcaption", v);
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const ease = "cubic-bezier(.22, 1, .36, 1)";  // fast start, long soft landing
  // where the small photo is, as a transform of the big one
  const startAt = () => {
    const el = $(from);
    if (!el) return "scale(.6)";
    const a = el.getBoundingClientRect(), b = img.getBoundingClientRect();
    const k = a.width / b.width;
    return `translate(${a.left + a.width / 2 - (b.left + b.width / 2)}px, ${a.top + a.height / 2 - (b.top + b.height / 2)}px) scale(${k})`;
  };
  const small = dish ? "40px" : "50%";  // the corner the small photo has, scaled up with it
  const grow = still ? [{ opacity: 0 }, { opacity: 1 }]
    : [{ transform: startAt(), borderRadius: small }, { transform: "none", borderRadius: "28px" }];
  document.body.classList.add("photo-open");
  $(from)?.classList.add("pv-src");
  img.animate(grow, { duration: still ? 150 : 420, easing: ease, fill: "both" });
  bg.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 320, easing: "ease-out", fill: "both" });
  cap.animate([{ opacity: 0, transform: "translateY(8px)" }, { opacity: 1, transform: "none" }], { duration: 260, delay: 180, easing: "ease-out", fill: "both" });
  let closing = false;
  const close = () => {
    if (closing) return;
    closing = true;
    document.removeEventListener("keydown", onKey);
    const shrink = still ? [{ opacity: 1 }, { opacity: 0 }]
      : [{ transform: "none", borderRadius: "28px" }, { transform: startAt(), borderRadius: small }];
    cap.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 120, fill: "both" });
    bg.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 300, easing: "ease-in-out", fill: "both" });
    img.animate(shrink, { duration: still ? 150 : 340, easing: ease, fill: "both" }).finished
      .finally(() => { document.body.classList.remove("photo-open"); document.querySelectorAll(".pv-src").forEach((x) => x.classList.remove("pv-src")); v.remove(); });
  };
  const onKey = (e) => { if (e.key === "Escape") close(); };
  v.onclick = close;
  document.addEventListener("keydown", onKey);
  haptic(6);
}
new MutationObserver(() => { document.querySelectorAll("img[data-av]:not([src])").forEach(showAvatar); iconize(); })
  .observe(document.documentElement, { childList: true, subtree: true });
// brand colours of the ordering apps and the banks / wallets
const PLAT = { hungerstation: ["#FFD200", "#17171C"], jahez: ["#D7263D", "#fff"], ninja: ["#5B2BD9", "#fff"], locate: ["#0EA5E9", "#fff"],
  keeta: ["#FFC20E", "#17171C"], toyou: ["#FF6A00", "#fff"], direct: ["#12A150", "#fff"], other: ["#71717A", "#fff"] };
const PAY = { stcbank: "#4F008C", barq: "#00A88E", alrajhi: "#1F3F99", alinma: "#8A5A2B", snb: "#00704A", sab: "#C8102E", riyad: "#0C4DA2",
  albilad: "#E2A400", urpay: "#00B3E3", other: "#71717A" };
const platName = (k) => (S.me?.platforms || {})[k] || "";
// the delivery app restaurants can be brought in from (an optional server add-on): {name, note} or null
const importer = () => S.me?.importer || null;
// x is a restaurant or order: "other" carries its own typed name
// a restaurant can be ordered from several apps (x.apps, the main one first)
const appsOf = (x) => x.apps || (x.platform ? [{ key: x.platform, name: x.platform_name || platName(x.platform) }] : []);
const mainApp = (x) => x.platform_name || platName(x.platform);
const platOf = (x) => appsOf(x).map((a) => a.name).join(tr(" أو ", " or "));
const appKey = (a) => (a.key === "other" ? "other:" + a.name : a.key);
const platBadge = (x, cls = "") => appsOf(x).filter((a) => PLAT[a.key]).map((a) =>
  `<span class="plat ${cls}" style="background:${PLAT[a.key][0]};color:${PLAT[a.key][1]}">${esc(a.name)}</span>`).join("");
const reduced = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const haptic = (p = 10) => { try { navigator.vibrate && navigator.vibrate(p); } catch {} };
async function copy(text, what) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const t = document.createElement("textarea");
    t.value = text;
    document.body.appendChild(t);
    t.select();
    document.execCommand("copy");
    t.remove();
  }
  haptic();
  toast(tr(`📋 نُسخ ${what || ""}`, `📋 Copied ${what || ""}`).trim());
}
function ago(ts) {
  if (!ts) return tr("ما دخل التطبيق بعد", "Hasn't joined yet");
  const s = now() - ts;
  if (s < 300) return tr("متصل الآن", "Online now");
  if (s < 3600) return tr(`آخر ظهور قبل ${Math.floor(s / 60)} د`, `Last seen ${Math.floor(s / 60)}m ago`);
  if (s < 86400) return tr(`آخر ظهور قبل ${Math.floor(s / 3600)} س`, `Last seen ${Math.floor(s / 3600)}h ago`);
  if (s < 7 * 86400) return tr(`آخر ظهور قبل ${Math.floor(s / 86400)} يوم`, `Last seen ${Math.floor(s / 86400)}d ago`);
  return tr(`آخر ظهور ${day(ts)}`, `Last seen ${day(ts)}`);
}
/** "قبل 5 د" / "قبل 3 ساعات" / "أمس": when something happened (ago() is worded for "last seen") */
function since(ts) {
  const s = now() - ts;
  if (s < 60) return tr("الحين", "Just now");
  if (s < 3600) return tr(`قبل ${Math.floor(s / 60)} د`, `${Math.floor(s / 60)}m ago`);
  if (s < 86400) return tr(`قبل ${Math.floor(s / 3600)} س`, `${Math.floor(s / 3600)}h ago`);
  if (s < 2 * 86400) return tr("أمس", "Yesterday");
  if (s < 7 * 86400) return tr(`قبل ${Math.floor(s / 86400)} أيام`, `${Math.floor(s / 86400)} days ago`);
  return day(ts);
}
const setFavs = (f) => f && (S.favs = { r: new Set(f.r), i: new Set(f.i) });
const heart = (kind, id, cls = "") => {
  const on = S.favs[kind].has(id);
  return `<button class="heart ${cls} ${on ? "on" : ""}" data-fav="${kind}:${id}" aria-label="${on ? tr("إزالة من المفضلة", "Remove from favorites") : tr("أضف للمفضلة", "Add to favorites")}">${ic("heart")}</button>`;
};
const I = {
  search: svg('<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>'),
  back: svg('<path d="M5 12h14M13 6l6 6-6 6"/>'),
  flame: svg('<path d="M12 3c.6 3.2 4.5 5.4 4.5 10a4.5 4.5 0 0 1-9 0c0-1.8.8-3.1 1.8-4.1.2 1.6 1 2.6 2.2 2.9-.6-3.2-.1-6 .5-8.8z"/>'),
  wallet: svg('<path d="M19 7V5a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h14a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H5a2 2 0 0 1-2-2V6"/><circle cx="16" cy="13.5" r="1.3"/>'),
};

/* One drawn icon set for the app's own buttons, labels and empty screens. Emoji stay for food and in messages,
   but a button that starts with a known emoji shows the matching icon instead (see iconize). */
const ICONS = {
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/>',
  card: '<rect x="3" y="5.5" width="18" height="13" rx="2.5"/><path d="M3 10h18M7 15h3"/>',
  utensils: '<path d="M6 3v6a2 2 0 0 0 4 0V3M8 3v18M17 21V3c-2.2 1.2-3.5 4-3.5 7.5V13H17"/>',
  receipt: '<path d="M6 3h12v18l-2-1.4L14 21l-2-1.4L10 21l-2-1.4L6 21z"/><path d="M9.5 8h5M9.5 12h5M9.5 16h3"/>',
  cart: '<circle cx="9" cy="20" r="1.4"/><circle cx="17" cy="20" r="1.4"/><path d="M3 4h2.2l2.4 11.2a1.5 1.5 0 0 0 1.5 1.2h7.8a1.5 1.5 0 0 0 1.5-1.1L21 8H6"/>',
  exit: '<path d="M10 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h4M14 16l4-4-4-4M18 12H9"/>',
  bell: '<path d="M6 10a6 6 0 0 1 12 0c0 5 2 6.5 2 6.5H4S6 15 6 10z"/><path d="M10 20a2 2 0 0 0 4 0"/>',
  camera: '<path d="M4 8h3l1.5-2.5h7L17 8h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z"/><circle cx="12" cy="13" r="3.5"/>',
  phone: '<rect x="6.5" y="2.5" width="11" height="19" rx="2.5"/><path d="M11 18h2"/>',
  clipboard: '<rect x="5" y="4.5" width="14" height="16.5" rx="2"/><path d="M9 4.5V3h6v1.5M9 11h6M9 15h4"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  lock: '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3"/>',
  ballot: '<rect x="4" y="11" width="16" height="9.5" rx="2"/><path d="M8 11V4.5h8V11M10 7.5h4M4 15h16"/>',
  dice: '<rect x="3.5" y="3.5" width="17" height="17" rx="4.5"/><g fill="currentColor" stroke="none"><circle cx="8.5" cy="8.5" r="1.4"/><circle cx="15.5" cy="8.5" r="1.4"/><circle cx="12" cy="12" r="1.4"/><circle cx="8.5" cy="15.5" r="1.4"/><circle cx="15.5" cy="15.5" r="1.4"/></g>',
  pencil: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/>',
  image: '<rect x="3" y="4" width="18" height="16" rx="2.5"/><circle cx="9" cy="9.5" r="1.8"/><path d="M21 16l-5-5-9 9"/>',
  flame: '<path d="M12 3c.6 3.2 4.5 5.4 4.5 10a4.5 4.5 0 0 1-9 0c0-1.8.8-3.1 1.8-4.1.2 1.6 1 2.6 2.2 2.9-.6-3.2-.1-6 .5-8.8z"/>',
  send: '<path d="M21 3 3 10.5l7 2.5 2.5 7z"/><path d="M10 13l5-5"/>',
  download: '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
  chart: '<path d="M4 20V10M10 20V4M16 20v-7M2.5 20h19"/>',
  eye: '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/>',
  tag: '<path d="M3 12V4h8l10 10-8 8z"/><circle cx="7.5" cy="8" r="1.4"/>',
  bolt: '<path d="M13 2.5 5 13.5h6l-1 8 8-11h-6z"/>',
  timer: '<circle cx="12" cy="13.5" r="7.5"/><path d="M12 9.5v4l2.5 1.5M10 2.5h4"/>',
  undo: '<path d="M9 7 5 11l4 4"/><path d="M5 11h10a4.5 4.5 0 0 1 0 9h-3"/>',
  external: '<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
  store: '<path d="M4.5 9.5 6 4h12l1.5 5.5M4 9.5h16a3 3 0 0 1-5.4 1.8 3 3 0 0 1-5.2 0A3 3 0 0 1 4 9.5zM5.5 12.5V20h13v-7.5M10 20v-4h4v4"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.6 3.4-5.5 6.5-5.5s5.7 1.9 6.5 5.5"/><circle cx="17" cy="9" r="2.6"/><path d="M16.5 14.6c2.6.2 4.4 2 5 4.9"/>',
  userPlus: '<circle cx="10" cy="8" r="3.5"/><path d="M3.5 20c.8-3.6 3.4-5.5 6.5-5.5s5.7 1.9 6.5 5.5M18.5 7v6M15.5 10h6"/>',
  alert: '<circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.5M12 16.5v.01"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  calendar: '<rect x="3.5" y="5" width="17" height="15.5" rx="2.5"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
  sparkles: '<path d="M11 3l1.8 4.7 4.7 1.8-4.7 1.8L11 16l-1.8-4.7-4.7-1.8 4.7-1.8z"/><path d="M18.5 14.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z"/>',
  heart: '<path d="M12 20s-7.5-4.6-7.5-10A4.3 4.3 0 0 1 12 7.2 4.3 4.3 0 0 1 19.5 10c0 5.4-7.5 10-7.5 10z"/>',
  scooter: '<circle cx="6" cy="17" r="2.5"/><circle cx="18" cy="17" r="2.5"/><path d="M8.5 17h7M14 5h2.5l2.8 9.8M18 10h-5l-2.5 4.5H4.5"/>',
  hourglass: '<path d="M7 3h10M7 21h10M8 3c0 4.5 8 5 8 9s-8 4.5-8 9M16 3c0 4.5-8 5-8 9s8 4.5 8 9"/>',
  trophy: '<path d="M8 4h8v5a4 4 0 0 1-8 0zM8 6H5a3 3 0 0 0 3 4M16 6h3a3 3 0 0 1-3 4M12 13v4M8.5 20.5h7M9.5 17h5v3.5h-5z"/>',
  wrench: '<path d="M14.7 6.3a4 4 0 0 1 5 5l-2-2-2.4.6-.6 2.4 2 2a4 4 0 0 1-5-5L5.2 15.8a1.6 1.6 0 1 0 2.3 2.3"/>',
  chef: '<path d="M7 14a4 4 0 0 1-.6-7.9A5 5 0 0 1 16 5a4 4 0 0 1 1 8v7H7z"/><path d="M7 17h10"/>',
};
const ic = (name) => svg(ICONS[name]);
const EMOJI_ICON = {
  "✅": "check", "✓": "check", "➕": "plus", "🗑": "trash", "💳": "card", "🍽": "utensils", "🧾": "receipt", "🛒": "cart", "🚪": "exit",
  "🔔": "bell", "📷": "camera", "📱": "phone", "📲": "phone", "📋": "clipboard", "❌": "x", "⏰": "clock", "🔒": "lock", "🗳": "ballot",
  "🎲": "dice", "✏": "pencil", "🖼": "image", "🔥": "flame", "📨": "send", "📥": "download", "📊": "chart", "👁": "eye", "🏷": "tag",
  "⚡": "bolt", "⏱": "timer", "↩": "undo", "↗": "external", "🏪": "store", "🤝": "users", "👥": "users", "🙋": "userPlus", "😕": "alert",
  "🔍": "search", "📅": "calendar", "✨": "sparkles", "🛵": "scooter", "⏳": "hourglass", "🏆": "trophy", "🛠": "wrench", "🧑‍🍳": "chef", "⚠": "alert",
};
const LEAD = new RegExp(`^\\s*(${Object.keys(EMOJI_ICON).sort((a, b) => b.length - a.length).join("|")})\\uFE0F?\\s*`, "u");
/** Swap the emoji a button, label or empty screen starts with for its drawn icon. Safe to run again. */
function iconize(root = document) {
  root.querySelectorAll(".btn, .banner, .order-state, .pill, .note-edit, .live .cta, #cartbar .grow, .settings-row .ic, .empty .emoji, .tile .big-emo, .track i, .org-panel b").forEach((el) => {
    const t = el.firstChild;
    if (!t || t.nodeType !== 3) return;
    const m = t.data.match(LEAD);
    if (!m) return;
    t.data = t.data.slice(m[0].length);
    el.insertAdjacentHTML("afterbegin", ic(EMOJI_ICON[m[1]]));
    el.classList.add("has-ic");
  });
}

function toast(msg, bad = false, action = null) {
  const t = $("#toast");
  t.textContent = msg;
  if (action) {  // e.g. {label: "Undo", fn}
    const b = document.createElement("button");
    b.type = "button";
    b.className = "toast-act";
    b.textContent = action.label;
    b.onclick = (e) => { e.stopPropagation(); t.hidden = true; action.fn(); };
    t.append(b);
  }
  t.className = bad ? "bad" : action ? "has-act" : "";
  t.hidden = false;
  clearTimeout(toast.t);
  toast.t = setTimeout(() => (t.hidden = true), action ? 5000 : 2600);
}

class ApiError extends Error {}

// GET answers kept until the server's change stamp moves, so switching tabs needs no round trip.
// They are also saved on the phone, so the app opens at once on what it last showed and checks for news behind it.
const cache = new Map();
const SAVED = "fs-cache-1-" + LANG;  // the server answers in the app language, so each language keeps its own copy
let saveTimer;
function saveCache() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    try { localStorage.setItem(SAVED, JSON.stringify({ stamp: S.stamp, at: Date.now(), entries: [...cache] })); } catch {}
  }, 800);
}
function loadCache() {
  try {
    const s = JSON.parse(localStorage.getItem(SAVED) || "null");
    if (!s || Date.now() - s.at > 3 * 86400e3) return;
    s.entries.forEach(([k, v]) => cache.set(k, v));
    S.stamp = s.stamp;
  } catch {}
}
function forgetCache() {
  cache.clear();
  try { localStorage.removeItem(SAVED); } catch {}
}

async function api(path, data, method) {
  const opts = { method: method || (data === undefined ? "GET" : "POST"), credentials: "same-origin", headers: { "ngrok-skip-browser-warning": "1", "X-Lang": LANG } };
  const get = opts.method === "GET" && path !== "/stamp";
  if (get && S.stamp) {
    const c = cache.get(path);
    if (c && c.stamp === S.stamp) return JSON.parse(c.text);
  }
  if (opts.method !== "GET") {  // the server takes writes as JSON only, DELETE included
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(data ?? {});
  }
  let res;
  try {
    res = await fetch("/api" + path, opts);
  } catch {
    throw new ApiError(tr("لا يوجد اتصال، حاول مرة أخرى", "No connection, try again"));
  }
  const text = await res.text().catch(() => "");
  let j = {};
  try { j = JSON.parse(text); } catch {}
  const st = res.headers.get("X-Stamp");
  if (st) { S.stamp = st; S.stampAt = Date.now(); }
  if (get && res.ok && j.ok && st) { cache.set(path, { stamp: st, text: JSON.stringify(j.data) }); saveCache(); }
  if (res.status === 503) {
    S.me = null;
    $("#tabs").hidden = true;
    $("#dock").hidden = true;
    hideCart();
    view.innerHTML = `<div class="card empty" style="margin-top:30vh"><span class="emoji">🛠</span><b>${tr("نحدّث التطبيق", "Updating the app")}</b><div class="muted small" style="margin-top:6px">${tr("ارجع بعد شوي 🙏", "Check back in a bit 🙏")}</div></div>`;
    throw new ApiError(tr("نحدّث التطبيق، ارجع بعد شوي", "Updating the app, check back in a bit"));
  }
  if (res.status === 401) {
    S.me = null;
    forgetCache();
    showLogin();
    throw new ApiError(tr("سجّل الدخول أولاً", "Please sign in first"));
  }
  if (!res.ok || !j.ok) throw new ApiError(j.error || tr("حدث خطأ، حاول مرة أخرى", "Something went wrong, try again"));
  return j.data;
}

/** Run an action, show its error as a toast, then refresh the page. Returns whether it worked. */
async function act(fn, done, sound) {
  try {
    await fn();
    if (sound) sfx(sound);
    if (done) toast(done);
    closeSheet();
    await render(true);
    return true;
  } catch (e) {
    toast(e.message, true);
    return false;
  }
}

// buttons that work the same on every page: favorite hearts, "transfer to" and "new restaurant" buttons
document.addEventListener("click", async (e) => {
  if (e.target.closest("[data-new-rest]")) return newRestaurant();
  const code = e.target.closest("[data-code]"), ol = e.target.closest("[data-offer-link]"), oc = e.target.closest("[data-offer]");
  if (code || ol || oc) {
    e.preventDefault();
    e.stopPropagation();
    if (code) return copy(code.dataset.code, tr("الكود", "code"));
    if (ol) return (location.hash = `#/offers/${ol.dataset.offerLink}`);
    const o = S.offers?.get(+oc.dataset.offer);
    return o ? offerSheet(o) : (location.hash = `#/offers/${oc.dataset.offer}`);
  }
  const fav = e.target.closest("[data-fav]"), tx = e.target.closest("[data-transfer]");
  if (!fav && !tx) return;
  e.preventDefault();
  e.stopPropagation();
  if (tx) return transferSheet(tx.dataset.transfer);
  const [kind, id] = fav.dataset.fav.split(":");
  try {
    const { on } = await api("/favorites", { kind, id: +id });
    S.favs[kind][on ? "add" : "delete"](+id);
    document.querySelectorAll(`[data-fav="${kind}:${id}"]`).forEach((b) => {
      b.classList.toggle("on", on);
      if (!reduced()) b.animate([{ transform: "scale(1)" }, { transform: "scale(1.45)" }, { transform: "scale(1)" }], { duration: 350, easing: "ease-out" });
    });
    haptic(on ? [10, 30, 10] : 8);
    toast(on ? tr("❤️ أُضيف للمفضلة", "❤️ Added to favorites") : tr("شِلناه من المفضلة", "Removed from favorites"));
  } catch (err) {
    toast(err.message, true);
  }
}, true);

/** `hero` pages draw their own header (cover image) instead of the sticky title bar. */
function setTitle(t, back, hero = false) {
  $("#title").textContent = t;
  $("#back").hidden = !back;
  document.body.classList.toggle("hero", hero);
  document.title = t;
}
const goBack = () => (history.length > 1 ? history.back() : (location.hash = "#/"));

// ---------- sheet (bottom modal) ----------

function openSheet(html, onMount) {
  const sh = $("#sheet"), body = $(".sheet-body", sh);
  clearTimeout(closeSheet.t);
  const again = !sh.hidden && !sh.classList.contains("closing");  // one sheet straight after another: no second slide-in
  sh.classList.remove("closing");
  sh.classList.toggle("again", again);
  // the page behind shrinks back from the top of the screen, like a card under the sheet
  const top = Math.max(0, window.scrollY - view.offsetTop);
  view.style.transformOrigin = `50% ${top}px`;
  view.style.setProperty("--sheet-top", `${top}px`);  // where the screen's top edge is on the page, for its rounded corners
  body.innerHTML = `<button class="sheet-x" type="button" aria-label="${tr("إغلاق", "Close")}">${ic("x")}</button>${html}`;
  body.scrollTop = 0;
  body.style.transform = "";
  sh.hidden = false;
  document.documentElement.classList.add("sheet-open");  // the page behind must not scroll under the finger
  $(".sheet-x", body).onclick = closeSheet;
  if (onMount) onMount(body);
}
function closeSheet() {
  if (document.activeElement && document.activeElement.blur) document.activeElement.blur();  // drop the keyboard
  const sh = $("#sheet"), body = $(".sheet-body", sh);
  document.documentElement.classList.remove("sheet-open");
  if (sh.hidden || sh.classList.contains("closing")) return;
  const gone = () => {
    sh.hidden = true;
    sh.classList.remove("closing");
    body.style.transition = body.style.transform = "";
  };
  if (reduced()) return gone();
  // slide down from wherever a finger left it
  body.style.transition = "";
  sh.classList.add("closing");
  closeSheet.t = setTimeout(gone, 280);
}
$(".sheet-bg").addEventListener("click", closeSheet);
// swipe a sheet down to close it (from its top, or anywhere once it is scrolled to the top)
(() => {
  const body = $(".sheet-body");
  let y0 = null, dy = 0;
  body.addEventListener("touchstart", (e) => {
    y0 = body.scrollTop <= 0 && e.touches.length === 1 && !e.target.closest("input, textarea, select") ? e.touches[0].clientY : null;
    dy = 0;
  }, { passive: true });
  body.addEventListener("touchmove", (e) => {
    if (y0 === null) return;
    dy = e.touches[0].clientY - y0;
    if (dy <= 0 || body.scrollTop > 0) { dy = 0; body.style.transform = ""; return; }
    body.style.transition = "none";
    body.style.transform = `translateY(${dy}px)`;
  }, { passive: true });
  body.addEventListener("touchend", () => {
    if (y0 === null) return;
    y0 = null;
    body.style.transition = "transform .2s";
    if (dy > 90) closeSheet();
    else body.style.transform = "";
  });
})();
// the phone's back button / back swipe closes an open sheet instead of leaving the page
window.addEventListener("hashchange", () => { if (!$("#sheet").hidden) closeSheet(); });

function confirmSheet(text, yes, fn, danger = true) {
  openSheet(`<div class="title" style="margin:8px 0 16px">${text}</div>
    <div class="btns"><button class="btn ${danger ? "danger" : ""}" id="yes">${yes}</button>
    <button class="btn ghost" id="no">${tr("رجوع", "Back")}</button></div>`, (b) => {
    $("#yes", b).onclick = fn;
    $("#no", b).onclick = closeSheet;
  });
}

// ---------- login ----------

let loginPoll = null;

async function showLogin() {
  $("#tabs").hidden = true;
  $("#dock").hidden = true;
  setTitle(tr("طلبات الأكل", "Food Orders"));
  clearInterval(S.timer);
  view.innerHTML = `<div class="login">
    <img src="/icons/icon-192.png" alt="">
    <h2>${tr("طلبات الأكل 🍔", "Food Orders 🍔")}</h2>
    <p class="muted">${tr("اطلبوا الأكل مع الفريق، صوّتوا على المطعم، وتابعوا الحسابات.", "Order food with your team, vote on where to eat, and keep track of who owes what.")}</p>
    <a class="btn block tg" id="tg" target="_blank" rel="noopener">${tr("✈️ دخول عبر تيليجرام", "✈️ Sign in with Telegram")}</a>
    <ol class="steps">
      <li>${tr("اضغط الزر، سيفتح بوت الطلبات في تيليجرام", "Tap the button to open the orders bot in Telegram")}</li>
      <li>${tr("اضغط <b>Start</b> ثم <b>✅ نعم، سجّل دخولي</b>", "Tap <b>Start</b>, then <b>✅ Yes, sign me in</b>")}</li>
      <li>${tr("ارجع إلى هنا، ستدخل تلقائياً", "Come back here, you'll be signed in automatically")}</li>
    </ol>
    <p class="muted small" id="lstate"></p>
  </div>`;
  await newLoginCode();
}

async function newLoginCode() {
  clearInterval(loginPoll);
  try {
    const { code, link, mini } = await api("/login/start", {});
    $("#tg").href = link;
    // opened in a browser (an old Telegram button, a shared link): one tap opens the app inside Telegram,
    // already signed in. The installed app keeps the code sign-in, since that is what signs *it* in.
    if (mini && !standalone() && !$("#tg-mini")) {
      const page = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean).join("_");
      $("#tg").insertAdjacentHTML("beforebegin", `<a class="btn block" id="tg-mini" href="${mini}${page ? "=" + encodeURIComponent(page) : ""}">${tr("⚡ افتح داخل تيليجرام — تدخل على طول", "⚡ Open in Telegram — instant sign-in")}</a>
        <div class="muted small" style="margin:10px 0 6px;text-align:center">${tr("أو سجّل دخول هنا في المتصفح:", "Or sign in here in the browser:")}</div>`);
      $("#tg").classList.add("ghost");
    }
    const started = Date.now();
    const poll = async () => {
      if (Date.now() - started > 9 * 60 * 1000) return newLoginCode();
      try {
        const r = await fetch("/api/login/poll?code=" + encodeURIComponent(code), { credentials: "same-origin", headers: { "ngrok-skip-browser-warning": "1" } });
        if (r.status === 410) return newLoginCode();
        const j = await r.json();
        if (j.ok && j.data.done) {
          clearInterval(loginPoll);
          document.removeEventListener("visibilitychange", poll);
          await boot();
        }
      } catch {}
    };
    loginPoll = setInterval(poll, 2000);
    document.addEventListener("visibilitychange", poll);
  } catch (e) {
    $("#lstate") && ($("#lstate").textContent = e.message);
  }
}

// ---------- router ----------

const ROUTES = [
  [/^\/$/, pageHome, "home"],
  [/^\/order\/(\d+)$/, pageOrder, "home"],
  [/^\/new(?:\/(\d+))?$/, pageNew, "home"],
  [/^\/split(?:\/(\d+))?$/, pageSplit, "home"],
  [/^\/r\/(\d+)$/, pageStore, "home"],
  [/^\/vote$/, pageVote, "home"],
  [/^\/team$/, pageTeam, "team"],
  [/^\/u\/(\d+)$/, pageProfile, "team"],
  [/^\/money$/, pageMoney, "money"],
  [/^\/balances$/, pageBalances, "more"],
  [/^\/menu$/, pageMenu, "home"],
  [/^\/menu\/(\d+)$/, pageRestaurant, "home"],
  [/^\/import\/(\d+)$/, pageImport, "home"],
  [/^\/bowl\/(\d+)(?:\/(\d+))?(?:\/for\/(\d+))?(?:\/b\/([\w-]+))?$/, pageBowl, "home"],
  [/^\/try\/(\d+)(?:\/([\w-]+))?$/, (rid, bid) => pageBowl(null, null, null, bid, rid), "home"],
  [/^\/(?:orders|history)$/, pageOrders, "orders"],
  [/^\/offers(?:\/(\d+))?$/, pageOffers, "offers"],
  [/^\/month(?:\/(\d+)\/(\d+))?$/, pageMonth, "more"],
  [/^\/more$/, pageMore, "more"],
];

function route() {
  const path = location.hash.replace(/^#/, "") || "/";
  for (const [re, fn, tab] of ROUTES) {
    const m = path.match(re);
    if (m) return { fn, tab, args: m.slice(1), path };
  }
  return { fn: pageHome, tab: "home", args: [], path: "/" };
}

/** Grey stand-ins shaped like the page that is coming, shown while it loads. */
function skeleton(path) {
  const ln = (w, cls = "") => `<div class="sk sk-line ${cls}" style="width:${w}%"></div>`;
  const rows = (n, thumb) => `<div class="sk-card">${Array.from({ length: n }, (_, i) =>
    `<div class="sk-row">${thumb === "ava" ? `<div class="sk sk-ava"></div>` : thumb === "sq" ? `<div class="sk sk-sq"></div>` : ""}<div class="grow">${ln(70 - (i % 3) * 12)}${ln(34 - (i % 2) * 8, "sm")}</div>${thumb === "pic" ? `<div class="sk sk-thumb"></div>` : ""}</div>`).join("")}</div>`;
  const chips = (n) => `<div class="sk-rail">${Array.from({ length: n }, (_, i) => `<div class="sk sk-chip" style="width:${[64, 92, 84, 76][i % 4]}px"></div>`).join("")}</div>`;
  if (/^\/(r|order)\//.test(path)) {
    document.body.classList.add("hero");
    return `<div class="sk sk-hero"></div><div class="sk-card sk-store">${ln(55, "lg")}${ln(35)}<div class="sk sk-btn"></div></div>${ln(30, "sec")}${rows(4, "pic")}`;
  }
  if (path === "/") {
    return `${ln(25, "sm")}${ln(55, "lg")}<div class="sk sk-search"></div><div class="sk-duo"><div class="sk sk-tile"></div><div class="sk sk-tile"></div><div class="sk sk-tile"></div></div>
      <div class="sk-rail">${'<div class="sk sk-circle"></div>'.repeat(5)}</div><div class="sk sk-cover"></div><div class="sk sk-cover"></div>`;
  }
  if (path === "/orders") {
    return `<div class="sk-duo">${'<div class="sk sk-stat"></div>'.repeat(3)}</div>${chips(4)}${ln(30, "sec")}${rows(5, "sq")}`;
  }
  if (path === "/offers") {
    const offer = `<div class="sk-card sk-offer"><div class="sk-row"><div class="sk sk-sq"></div><div class="grow">${ln(40)}${ln(22, "sm")}</div></div>${ln(85)}${ln(30, "sm")}</div>`;
    return `<div class="sk sk-chip" style="width:96px;margin:10px 0"></div>${chips(4)}${offer.repeat(3)}`;
  }
  if (path === "/money") {
    return `<div class="sk sk-balance"></div><div class="sk-card" style="height:150px"></div>${ln(30, "sec")}${rows(3, "sq")}`;
  }
  if (path === "/more" || /^\/u\//.test(path)) {
    return `<div class="sk-me"><div class="sk sk-big-ava"></div>${ln(45, "lg")}<div class="sk sk-chip" style="width:110px"></div>
      <div class="sk-rail" style="justify-content:center;margin:12px 0 0"><div class="sk sk-chip" style="width:110px;height:34px"></div><div class="sk sk-chip" style="width:110px;height:34px"></div></div></div>
      <div class="sk-card" style="height:90px"></div>${rows(2)}`;
  }
  if (path === "/team") {
    return `<div class="sk sk-board"></div><div class="sk sk-search"></div>${rows(6, "ava")}`;
  }
  return `${rows(3, "ava")}${rows(4, "ava")}`;
}

/* Moving between pages: a page opened from another slides in from the side it was tapped toward (left in Arabic),
   going back slides the other way, and switching tabs just fades. */
const trail = [];
function pageMotion(path, tab) {
  const roots = ["/", "/orders", "/offers", "/team", "/money", "/more"];
  let kind = S.fly ? "tab" : "fwd";  // a restaurant's cover is growing into the page: the page just fades in under it
  if (trail.length > 1 && trail[trail.length - 2] === path) { trail.pop(); kind = "back"; }
  else if (roots.includes(path)) { kind = "tab"; trail.length = 0; trail.push(path); }
  else trail.push(path);
  if (reduced()) return;
  // a new page comes in from the end side of the reading direction (left in Arabic, right in English)
  const x = (kind === "fwd" ? -36 : kind === "back" ? 36 : 0) * (EN ? -1 : 1);
  view.animate([{ transform: `translateX(${x}px)`, opacity: 0 }, { transform: "none", opacity: 1 }],
    { duration: kind === "tab" ? 180 : 300, easing: "cubic-bezier(.22,1,.36,1)" });
}

/* Tapping a restaurant's card: its cover lifts off the card and grows into the top of the restaurant's page,
   like a delivery app, then hands over to the page's own cover once it has drawn. */
document.addEventListener("click", (e) => {
  const cover = !e.defaultPrevented && e.target.closest?.("a.rest")?.querySelector(".cover");
  if (!cover || reduced() || e.target.closest(".heart")) return;
  S.fly?.remove();
  const r = cover.getBoundingClientRect(), f = cover.cloneNode(true);
  f.querySelectorAll(".heart, .tag, .offer-tag").forEach((x) => x.remove());
  f.classList.add("fly-cover");
  Object.assign(f.style, { left: `${r.left}px`, top: `${r.top}px`, width: `${r.width}px`, height: `${r.height}px` });
  document.body.append(f);
  S.fly = f;
});

function flyCover(store) {
  const f = S.fly, to = store && view.querySelector(".sk-hero, .store-hero");
  S.fly = null;
  if (!f) return;
  if (!to) return f.remove();
  const b = to.getBoundingClientRect();
  f.animate([{}, { left: `${b.left}px`, top: `${b.top}px`, width: `${b.width}px`, height: `${b.height}px`, borderRadius: "0", fontSize: "84px" }],
    { duration: 420, easing: "cubic-bezier(.22,1,.36,1)", fill: "forwards" }).finished.then(async () => {
    for (let i = 0; i < 60 && !view.querySelector(".store-hero"); i++) await new Promise((ok) => setTimeout(ok, 50));
    f.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 200, fill: "forwards" }).finished.then(() => f.remove());
  }, () => f.remove());
}

/** Render the current page. `soft` re-renders in place (keeps scroll), used by actions and polling. */
// typed or filled-in text the person has not saved yet; a background refresh must not wipe it
const unsaved = () => !!view.querySelector(".bowl-page, .split-page")
  || [...view.querySelectorAll("input, textarea")].some((el) => el.type !== "file" && el.type !== "checkbox" && el.value !== el.defaultValue);

/** Slide the glass drop under the open tab, stretching a little on the way like a drop of water. */
function movePill(still = false) {
  const pill = $("#tab-pill"), a = $("#tabs a.on");
  if (!pill || $("#tabs").hidden) return;
  if (!a) { pill.style.opacity = "0"; return; }
  const x = a.offsetLeft + 1, w = a.offsetWidth - 2, was = pill._x;
  pill.classList.toggle("still", still || was === undefined || pill.style.opacity === "0");
  pill.style.opacity = "1";
  pill.style.width = w + "px";
  pill.style.transform = `translateX(${x}px)`;
  if (was !== undefined && was !== x && !still && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
    pill.animate([{ scale: "1 1" }, { scale: "1.18 .9", offset: .35 }, { scale: "1 1" }], { duration: 450, easing: "ease-out" });
  }
  pill._x = x;
}
addEventListener("resize", () => movePill(true));

async function render(soft = false, background = false) {
  if (!S.me) return;
  const r = route();
  const fresh = !soft || !S.page || S.page.path !== r.path;
  if (background && !fresh && unsaved()) return;
  document.body.classList.toggle("soft-render", !fresh);  // entrance animations only on a new page
  if (fresh) {
    S.page = r;
    closeSheet();
    window.scrollTo(0, 0);
    view.innerHTML = skeleton(r.path);
    pageMotion(r.path, r.tab);
    flyCover(/^\/r\//.test(r.path));
    hideCart();
    hideMiniHead();
  }
  document.querySelectorAll("#tabs a").forEach((a) => a.classList.toggle("on", a.dataset.tab === r.tab));
  movePill();
  try {
    const t0 = performance.now();
    await r.fn(...r.args);
    if (fresh && performance.now() - t0 > 90 && !reduced()) view.animate([{ opacity: 0.35 }, { opacity: 1 }], { duration: 220, easing: "ease-out" });
    heroScroll();  // a redraw puts a fresh cover in place: give it the scroll position again
    S.shown = S.stamp;
    refreshDock();
    view.querySelectorAll("[data-back]").forEach((b) => (b.onclick = goBack));
    if (fresh && Date.now() - (S.stampAt || 0) > 4000) checkStamp();  // drawn from memory: make sure it is current
  } catch (e) {
    if (!(e instanceof ApiError) || S.me) view.innerHTML = `<div class="empty"><span class="emoji">😕</span>${esc(e.message)}</div>`;
  }
}

window.addEventListener("hashchange", () => render());
$("#back").addEventListener("click", goBack);

/** Restaurant logos and banners live outside the pages' data: fetch them again after a change, so ones added
    meanwhile (a restaurant brought in from a delivery app, someone's upload) show without reopening the app. */
async function pictures() {
  try {
    const me = await api("/me");
    Object.assign(S.me, { covers: me.covers || {}, logos: me.logos || {} });
  } catch {}
}

/** Ask the server (a few bytes) whether anything changed; redraw only if it did. */
async function checkStamp() {
  if (!S.me || document.hidden) return;
  try { await api("/stamp"); } catch { return; }
  if (S.stamp === S.shown) return;
  const before = JSON.stringify([S.me.covers, S.me.logos]);
  await pictures();
  if (!$("#sheet").hidden) return;
  const a = document.activeElement;
  if (a && /INPUT|TEXTAREA|SELECT/.test(a.tagName)) return;
  // a restaurant's page stays as it is (its scroll and open menu), unless its photos just arrived
  const pics = JSON.stringify([S.me.covers, S.me.logos]) !== before;
  if (S.page?.fn !== pageNew && (S.page?.fn !== pageStore || pics)) render(true, true);
}
// look for changes every few seconds while visible, unless someone is typing or a sheet is open
setInterval(checkStamp, 6000);
setInterval(() => {
  document.querySelectorAll("[data-until]").forEach((el) => (el.textContent = left(+el.dataset.until)));
  document.querySelectorAll("[data-eta]").forEach((el) => (el.textContent = etaLeft(+el.dataset.eta)));
}, 1000);
document.addEventListener("visibilitychange", () => !document.hidden && checkStamp());

// Safari on iPhone ignores user-scalable=no, so pinching is stopped here too (its gesture events, and any
// two-finger move): the app never zooms
["gesturestart", "gesturechange", "gestureend"].forEach((t) => document.addEventListener(t, (e) => e.preventDefault(), { passive: false }));
document.addEventListener("touchmove", (e) => { if (e.touches.length > 1) e.preventDefault(); }, { passive: false });

// ---------- pull to refresh ----------
// Drag down from the top of any page: the page follows the finger, and on letting go everything is fetched fresh.
(() => {
  const ptr = document.createElement("div");
  ptr.id = "ptr";
  ptr.innerHTML = `<img src="/icons/icon-192.png" alt="">`;
  document.body.appendChild(ptr);
  const PULL = 70, MAX = 120, HOLD = 58;
  let y0 = null, dy = 0, busy = false;
  const set = (d, anim) => {
    const ease = anim ? "transform .45s cubic-bezier(.32,.72,0,1), opacity .3s" : "none";
    ptr.style.transition = view.style.transition = ease;
    const pull = Math.min(d, MAX), top = $("#top");
    const head = top && getComputedStyle(top).display !== "none" ? Math.max(0, top.getBoundingClientRect().bottom - ptr.offsetTop) : 0;
    // in the middle of the gap the page leaves under the title bar
    const y = d > 0 ? head + (pull * 0.8) / 2 - 22 : head - 60;
    ptr.style.transform = `translate(-50%, ${y}px) rotate(${busy ? 0 : d * 2.5}deg) scale(${Math.min(1, 0.5 + d / PULL / 2)})`;
    ptr.style.opacity = d > 8 ? Math.min(1, d / PULL) : 0;
    view.style.transform = d > 0 ? `translateY(${pull * 0.8}px)` : "";
    ptr.classList.toggle("ready", d >= PULL);
    if (!d && anim) setTimeout(() => { if (!busy && y0 === null) view.style.transition = ""; }, 460);  // hand the page back to its own motion
  };
  document.addEventListener("touchstart", (e) => {
    y0 = !busy && S.me && window.scrollY <= 0 && $("#sheet").hidden && e.touches.length === 1 ? e.touches[0].clientY : null;
    dy = 0;
  }, { passive: true });
  document.addEventListener("touchmove", (e) => {
    if (y0 === null) return;
    const raw = e.touches[0].clientY - y0;
    dy = raw > 0 ? MAX * (1 - Math.exp(-raw / 260)) : 0;  // harder to pull the further it goes, like a rubber band
    if (raw < 0 || window.scrollY > 0) { y0 = null; return set(0, true); }
    if (dy >= PULL && !ptr.classList.contains("ready")) haptic(8);
    set(dy, false);
  }, { passive: true });
  document.addEventListener("touchend", async () => {
    if (y0 === null) return;
    y0 = null;
    if (dy < PULL) return set(0, true);
    busy = true;
    set(HOLD, true);
    ptr.classList.add("spin");
    cache.clear();
    try {
      await Promise.all([pictures().then(() => render(true)), new Promise((r) => setTimeout(r, 650))]);
      haptic(10);
    } finally {
      ptr.classList.remove("spin");
      busy = false;
      set(0, true);
    }
  });
})();

// ---------- home ----------

function voteLive(v) {
  const total = v.options.reduce((n, o) => n + o.voters.length, 0);
  const mine = v.options.find((o) => o.mine);
  return `<a class="live vote" href="#/vote" data-emoji="🗳">
    <span class="kicker"><span class="dot"></span> ${tr("تصويت شغّال", "Vote in progress")}</span>
    <h3>${v.status === "type" ? tr("وش ناكل اليوم؟", "What are we eating today?") : tr(`من أي مطعم؟ ${esc(v.category)}`, `Which restaurant? ${esc(v.category)}`)}</h3>
    <div class="sub">${tr(`${total} صوّتوا`, `${total} voted`)}${mine ? tr(` · صوتك: ${esc(mine.label)}`, ` · Your vote: ${esc(mine.label)}`) : ""}</div>
    <span class="cta">${mine ? tr("غيّر صوتك", "Change your vote") : tr("🗳 صوّت الآن", "🗳 Vote now")}</span>
    <div class="clock"><b>${countdown(v.ends_at)}</b><small>${tr("باقي", "left")}</small></div>
  </a>`;
}

// how a running order looks on the home page: [card class, label, what it means now]
function liveState(o) {
  if (o.status === "open") return ["", `<span class="dot"></span> ${tr("طلب جماعي مفتوح", "Group order open")}`, ""];
  if (o.ordered_at && !o.arrived_at) return ["road", `<span class="dot"></span> ${tr("الأكل في الطريق", "Food on the way")}`, tr("🔒 الطلب مقفول · انطلب من المطعم", "🔒 Order closed · placed with the restaurant")];
  if (o.status === "locked") return ["locked", tr("🔒 الطلب مقفول", "🔒 Order closed"), tr("ما تقدر تضيف الحين · المنظم يطلب من المطعم", "You can't add now · the organizer is ordering")];
  return ["bill", tr("🧾 بانتظار الفاتورة", "🧾 Waiting for the bill"), o.arrived_at ? tr("✅ وصل الأكل · المنظم يعتمد الفاتورة", "✅ Food arrived · the organizer is confirming the bill") : tr("المنظم يعتمد الفاتورة", "The organizer is confirming the bill")];
}

function orderLive(o) {
  const open = o.status === "open", road = o.ordered_at && !o.arrived_at;
  const [cls, kicker, state] = liveState(o);
  return `<a class="live ${cls}" href="#/order/${o.id}" data-emoji="${road ? "🛵" : restEmoji(o)}">
    <span class="kicker">${kicker}</span>
    <h3>${esc(o.restaurant)}</h3>
    <div class="sub">${tr(`${esc(o.creator.name)} فتح الطلب · ${o.people} ${o.people === 1 ? "مشارك" : "مشاركين"}`, `${esc(o.creator.name)} started it · ${o.people} ${o.people === 1 ? "person" : "people"}`)}${o.platform ? tr(` · من ${esc(platOf(o))}`, ` · via ${esc(platOf(o))}`) : ""}</div>
    ${state ? `<div class="state">${state}</div>` : ""}
    <span class="cta">${road ? tr(`🛵 يوصل ${clock(o.eta_at)}`, `🛵 Arrives ${clock(o.eta_at)}`) : !open ? tr("عرض الطلب", "View order") : o.joined ? tr("🛒 عدّل طلبك", "🛒 Edit your order") : tr("➕ أضف طلبك", "➕ Add your order")}</span>
    ${open ? `<div class="clock"><b>${countdown(o.add_cutoff)}</b><small>${tr("باقي", "left")}</small></div>`
      : road ? `<div class="clock"><b>${etaLeft(o.eta_at)}</b><small>${tr("للوصول", "to arrive")}</small></div>` : ""}
  </a>`;
}

function restCard(r, open) {
  return `<a class="rest" href="#/r/${r.id}" data-name="${esc(r.name)}" data-types="${esc(r.types.join(","))}" data-plat="${esc(r.platform)}">
    <div class="cover ${photoOf(r.id) ? "photo" : ""}" style="${coverOf(r.name, r.id)}"><span class="emo">${coverEmo(r.id, restEmoji(r))}</span>
      ${open ? `<span class="tag pill solid"><span class="dot"></span> ${tr("طلب مفتوح", "Order open")}</span>` : ""}
      ${r.offer ? `<span class="offer-tag">🔥 ${r.offer.pct ? `${r.offer.pct}%` : tr("عرض", "Deal")}</span>` : ""}
      ${heart("r", r.id, "on-cover")}</div>
    <div class="body">${logoBox(r.name, r.id)}
      <div class="row" style="padding-inline-end:64px;gap:8px"><h4 class="ellipsis">${esc(r.name)}</h4>${platBadge(r)}</div>
      <div class="facts"><span>${r.types.length ? r.types.map(esc).join(" · ") : tr("متنوع", "Various")}</span>
        <span>${r.items ? tr(`${r.items} صنف`, `${r.items} ${r.items === 1 ? "item" : "items"}`) : tr("المنيو قريباً", "Menu coming soon")}</span>
        ${r.from ? `<span>${tr(`يبدأ من ${money(r.from)}`, `From ${money(r.from)}`)}</span>` : ""}
        ${r.shared ? `<span>${tr("👥 فاتورة مشتركة", "👥 Split bill")}</span>` : ""}</div>
    </div></a>`;
}

function railFilter(id, options, current) {
  return `<div class="rail ${id === "plats" ? "rail-sm" : ""}" id="${id}">${options.map(([k, t, e]) => id === "plats"
    ? `<button class="chip ${current === k ? "on" : ""}" data-k="${esc(k)}">${t}</button>`
    : `<button class="cat ${current === k ? "on" : ""}" data-k="${esc(k)}"><i class="${String(e).startsWith("<img") ? "pic" : String(e).startsWith("<svg") ? "all" : ""}">${e}</i><span>${esc(t)}</span></button>`).join("")}</div>`;
}

async function pageHome() {
  setTitle(tr("طلبات الأكل", "Food Orders"), false, true);
  const [d, all] = await Promise.all([api("/home"), api("/restaurants")]);
  const rs = all.restaurants;
  setFavs(all.favs);
  S.data.rests = rs;
  updateBadge(d.pending);
  const openFor = new Set(d.orders.filter((o) => o.status === "open").map((o) => o.restaurant_id));
  rs.sort((a, b) => openFor.has(b.id) - openFor.has(a.id) || (b.items > 0) - (a.items > 0));
  const types = [...new Set(rs.flatMap((r) => r.types))];
  const plats = [...new Map(rs.flatMap(appsOf).sort((a, b) => Object.keys(S.me.platforms).indexOf(a.key) - Object.keys(S.me.platforms).indexOf(b.key))
    .map((a) => [appKey(a), a])).values()];
  if (!types.includes(S.ui.cat)) S.ui.cat = "";
  if (!plats.some((a) => appKey(a) === S.ui.plat)) S.ui.plat = "";
  const favs = rs.filter((r) => S.favs.r.has(r.id));
  const notif = pushState();
  view.innerHTML = `
    <div class="hello"><div class="grow"><div class="muted">${tr(`أهلاً ${esc(S.me.name.split(" ")[0])} 👋`, `Hi ${esc(S.me.name.split(" ")[0])} 👋`)}</div><h2>${tr("وش نطلب اليوم؟", "What are we eating today?")}</h2></div>
      <a class="me-dot" href="#/more">${esc(initial(S.me.name))}${S.me.photo ? `<img data-av="${esc(S.me.photo)}" alt="">` : ""}</a></div>
    <div class="search">${I.search}<input class="input" id="q" type="search" placeholder="${tr("ابحث عن مطعم أو نوع أكل", "Search restaurants or cuisines")}" value="${esc(S.ui.q)}"></div>
    ${notif === "off" ? `<div class="banner">🔔 <span class="grow">${tr("فعّل الإشعارات عشان تعرف أول ما يفتح طلب", "Turn on notifications to know as soon as an order opens")}</span><button class="btn sm" id="en">${tr("تفعيل", "Turn on")}</button></div>` : ""}
    ${notif === "install" ? `<div class="banner">📲 <span class="grow">${tr("للإشعارات على الآيفون: مشاركة ← إضافة إلى الشاشة الرئيسية", "For notifications on iPhone: Share → Add to Home Screen")}</span></div>` : ""}
    ${d.vote ? voteLive(d.vote) : ""}
    ${d.orders.map(orderLive).join("")}
    ${d.net || d.pending ? `<a class="card tap wallet" href="#/money"><span class="ic">${I.wallet}</span>
      <span class="grow"><b>${d.pending ? tr(`${d.pending} دفعة بانتظار تأكيدك`, `${d.pending} ${d.pending === 1 ? "payment" : "payments"} to confirm`) : tr("رصيدك", "Your balance")}</b><div class="small muted">${d.net > 0 ? tr("لك عند الفريق", "The team owes you") : d.net < 0 ? tr("عليك للفريق", "You owe the team") : tr("حساباتك", "Your balance")}</div></span>
      ${d.net ? `<b class="price ${d.net > 0 ? "pos" : "neg"}">${signed(d.net)}</b>` : ""}</a>` : ""}
    <div class="duo quad">
      <button class="tile" id="dice"><span class="big-emo" id="die">🎲</span><b>${tr("وش ناكل؟", "What to eat?")}</b><small>${tr("خلّ التطبيق يختار", "Let the app pick")}</small></button>
      <a class="tile" href="#/vote"><span class="big-emo">🗳</span><b>${d.vote ? tr("التصويت شغّال", "Vote in progress") : tr("سوّوا تصويت", "Start a vote")}</b><small>${d.vote ? tr("صوّت الحين", "Vote now") : tr("والطلب يفتح لحاله", "The order opens by itself")}</small></a>
      <a class="tile" href="#/split"><span class="big-emo">🧾</span><b>${tr("تقسيم قطة", "Split a bill")}</b><small>${tr("طلبتوا من برّا؟", "Ordered outside the app?")}</small></a>
      <button class="tile" data-new-rest><span class="big-emo">🏪</span><b>${tr("مطعم جديد", "New restaurant")}</b><small>${importer() ? tr(`من ${esc(importer().name)}`, `From ${esc(importer().name)}`) : tr("أضفه بنفسك", "Add it yourself")}</small></button>
    </div>
    ${favs.length ? `<div class="section">${tr("مفضلاتي ❤️", "My favorites ❤️")}</div><div class="rail">${favs.map((r) => `<a class="mini" href="#/r/${r.id}"><span class="mini-cover" style="${coverOf(r.name, r.id)}">${coverEmo(r.id, restEmoji(r))}</span><b class="ellipsis">${esc(r.name)}</b></a>`).join("")}</div>` : ""}
    ${types.length ? railFilter("cats", [["", tr("الكل", "All"), ic("utensils")], ...types.map((t) => [t, t, typeIcon(t)])], S.ui.cat) : ""}
    <div class="section"><span>${tr("المطاعم", "Restaurants")} <small id="cnt"></small></span></div>
    ${plats.length ? railFilter("plats", [["", tr("كل التطبيقات", "All apps")], ...plats.map((a) => [appKey(a), `<i class="pdot" style="background:${PLAT[a.key][0]}"></i>${esc(a.name)}`])], S.ui.plat) : ""}
    <div id="rests">${rs.map((r) => restCard(r, openFor.has(r.id))).join("")}</div>
    <div class="card empty" id="none" hidden><span class="emoji">🔍</span>${tr("ما لقينا مطعم بهذا الاسم", "No restaurant matches that")}</div>
    ${rs.length ? "" : `<div class="card empty"><span class="emoji">🏪</span>${tr("لا توجد مطاعم بعد", "No restaurants yet")}<div class="btns"><button class="btn" data-new-rest>${tr("أضف مطعماً", "Add a restaurant")}</button></div></div>`}`;
  const visible = () => {
    const q = S.ui.q.trim().toLowerCase();  // English names: "pizza" finds "Pizza"
    return rs.filter((r) => (!S.ui.cat || r.types.includes(S.ui.cat)) && (!S.ui.plat || appsOf(r).some((a) => appKey(a) === S.ui.plat))
      && (!q || r.name.toLowerCase().includes(q) || r.types.some((t) => t.toLowerCase().includes(q))));
  };
  const filter = () => {
    const ids = new Set(visible().map((r) => r.id));
    view.querySelectorAll(".rest").forEach((el) => (el.hidden = !ids.has(+el.getAttribute("href").split("/").pop())));
    $("#cnt").textContent = tr(`${ids.size} مطعم`, String(ids.size));
    $("#none").hidden = ids.size > 0 || !rs.length;
  };
  $("#q").oninput = (e) => { S.ui.q = e.target.value; filter(); };
  for (const [box, key] of [["#cats", "cat"], ["#plats", "plat"]]) {
    const el = $(box);
    if (el) el.querySelectorAll("[data-k]").forEach((b) => (b.onclick = () => {
      S.ui[key] = b.dataset.k;
      el.querySelectorAll("[data-k]").forEach((x) => x.classList.toggle("on", x === b));
      haptic(6);
      filter();
    }));
  }
  filter();
  $("#dice").onclick = () => randomSheet(visible().length ? visible() : rs, openFor);
  const en = $("#en");
  if (en) en.onclick = enablePush;
}

function updateBadge(n) {
  const b = $("#badge");
  b.hidden = !n;
  b.textContent = n || "";
}

/** "What should we eat?" — spin a reel of restaurants and land on one. */
function randomSheet(pool, openFor) {
  if (!pool.length) return toast(tr("ما فيه مطاعم للاختيار", "No restaurants to pick from"), true);
  const H = 72;
  const spin = (b) => {
    const pick = pool[Math.floor(Math.random() * pool.length)];
    const reel = Array.from({ length: 24 }, () => pool[Math.floor(Math.random() * pool.length)]).concat(pick);
    $("#reel", b).innerHTML = reel.map((r) => `<div class="reel-row"><span>${restEmoji(r)}</span>${esc(r.name)}</div>`).join("");
    $("#pick", b).innerHTML = "";
    $("#again", b).disabled = true;
    const anim = $("#reel", b).animate([{ transform: "translateY(0)" }, { transform: `translateY(-${(reel.length - 1) * H}px)` }],
      { duration: reduced() ? 1 : 2200, easing: "cubic-bezier(.12,.75,.18,1)", fill: "forwards" });
    anim.onfinish = () => {
      haptic([20, 40, 30]);
      $("#again", b).disabled = false;
      $("#pick", b).innerHTML = `<div class="pick-card pop">
        <div class="row"><span class="avatar" style="${coverOf(pick.name, pick.id)};font-size:26px">${coverEmo(pick.id, restEmoji(pick))}</span>
          <span class="grow"><b style="font-size:18px">${esc(pick.name)}</b><div class="small muted">${pick.types.map(esc).join(" · ") || tr("متنوع", "Various")} ${pick.platform ? "· " + esc(platOf(pick)) : ""}</div></span></div>
        <div class="btns">${openFor.has(pick.id) ? `<a class="btn" href="#/r/${pick.id}">${tr("🛒 فيه طلب مفتوح، أضف طلبك", "🛒 There's an open order, add yours")}</a>` : `<a class="btn" href="#/new/${pick.id}">${tr("🍽 افتح طلب منه", "🍽 Start an order here")}</a>`}<a class="btn ghost" href="#/r/${pick.id}">${tr("المنيو", "Menu")}</a></div></div>`;
      $("#pick", b).querySelectorAll("a").forEach((a) => a.addEventListener("click", closeSheet));
    };
  };
  openSheet(`<div class="row between"><p class="title">${tr("🎲 وش ناكل اليوم؟", "🎲 What are we eating today?")}</p><span class="small muted">${tr(`من ${pool.length} مطعم`, `From ${pool.length} ${pool.length === 1 ? "restaurant" : "restaurants"}`)}</span></div>
    <div class="slot"><div id="reel"></div></div><div id="pick"></div>
    <button class="btn soft block" id="again" style="margin-top:12px">${tr("🎲 جرّب ثاني", "🎲 Spin again")}</button>`, (b) => {
    $("#again", b).onclick = () => spin(b);
    spin(b);
  });
}

// ---------- restaurant (store) ----------

function storeHero(name, emoji, tools = "", rid = 0) {
  miniHead(name, rid, tools);
  return `<div class="store-hero ${photoOf(rid) ? "photo" : ""}" style="${coverOf(name, rid)}"><span class="emo">${coverEmo(rid, emoji)}</span>
    <div class="tools"><button class="icon-btn" data-back aria-label="${tr("رجوع", "Back")}">${I.back}</button><span class="row" style="gap:8px">${tools}</span></div></div>`;
}
/** The restaurant's logo sitting on the edge of its cover, at the top of the card under it. */
const storeLogo = (name, rid) => (logoOf(rid) ? `<div class="store-logo"><img src="${logoOf(rid)}" alt=""></div>` : "");

/* Once the cover scrolls away, a slim bar with the restaurant's name takes its place at the top.
   It lives outside the page: the page's entrance animation would otherwise carry it along. */
function miniHead(name, rid, tools) {
  let mh = $("#minihead");
  if (!mh) {
    mh = document.createElement("div");
    mh.id = "minihead";
    document.body.appendChild(mh);
  }
  mh.innerHTML = `<button class="icon-btn" aria-label="${tr("رجوع", "Back")}">${I.back}</button>
    ${logoOf(rid) ? `<span class="mh-logo"><img src="${logoOf(rid)}" alt=""></span>` : ""}<b class="grow ellipsis">${esc(name)}</b>${tools}`;
  $("button", mh).onclick = goBack;
  mh.hidden = false;
  heroScroll();
}
const hideMiniHead = () => { const mh = $("#minihead"); if (mh) { mh.hidden = true; mh.classList.remove("show"); } };
function heroScroll() {
  const mh = $("#minihead"), hero = view.querySelector(".store-hero");
  if (!mh || mh.hidden) return;
  const y = scrollY;
  mh.classList.toggle("show", y > 130);
  if (!hero || reduced()) return;
  // the cover drifts slower than the page, and stretches when pulled down past the top
  hero.style.transform = y > 0 ? `translateY(${Math.min(y, 260) * 0.4}px)` : `scale(${1 - y / 220})`;
  $(".tools", hero).style.opacity = Math.max(0, 1 - y / 120);
}
window.addEventListener("scroll", heroScroll, { passive: true });

function dish(it, emo, n, opts = {}) {
  const vs = it.variants, priced = vs.some((v) => v.price);
  return `<button class="dish" data-item="${it.id}" data-name="${esc(it.name)}">
    <span class="txt"><b>${S.favs.i.has(it.id) ? `<span class="fav-mark">❤️</span>` : ""}${esc(it.name)}</b>
      ${vs.length > 1 ? `<div class="small muted ellipsis">${vs.map((v) => esc(v.name)).join(" · ")}</div>` : ""}
      ${priced ? `<span class="price">${priceRange(it)}</span>` : ""}</span>
    <span class="pic ${it.photo ? "has-img" : "no-img"}" ${it.photo ? "" : `style="--h:${hue(it.name)}"`}>${it.photo ? `<img src="${it.photo}" alt="" loading="lazy">` : `<i>${dishEmoji(it.name, emo)}</i>`}${opts.add ? `<span class="add ${n ? "has" : ""}">${opts.check ? (n ? "✓" : "") : n || "+"}</span>` : ""}</span>
  </button>`;
}

/** Menu split by section, with a sticky row of section tabs when there is more than one section. */
function menuSections(items, draw, extra = "") {
  const groups = [];
  for (const it of items) {
    const last = groups[groups.length - 1];
    if (last && last.name === it.section) last.items.push(it);
    else groups.push({ name: it.section, items: [it] });
  }
  const favs = items.filter((it) => S.favs.i.has(it.id));
  if (favs.length && items.length > 4) groups.unshift({ name: tr("❤️ مفضلاتك", "❤️ Your favorites"), items: favs, fav: true });
  const named = groups.length > 1;
  const title = (g) => g.name || tr("أصناف أخرى", "Other items");
  return `${named ? `<div class="sec-rail" id="secs">${groups.map((g, i) => `<button class="chip ${i ? "" : "on"}" data-sec="${i}">${esc(title(g))}</button>`).join("")}</div>` : ""}
    ${groups.map((g, i) => `${named ? `<div class="sec-title" id="sec-${i}">${esc(title(g))} <small>${g.items.length}</small></div>` : ""}
      <div class="card" style="padding:0 16px">${g.items.map(draw).join("")}${i === groups.length - 1 ? extra : ""}</div>`).join("")}`;
}

function wireSections() {
  const rail = $("#secs");
  if (!rail) return;
  rail.querySelectorAll("[data-sec]").forEach((b) => (b.onclick = () => {
    const t = $(`#sec-${b.dataset.sec}`);
    window.scrollTo({ top: t.getBoundingClientRect().top + scrollY - 64, behavior: reduced() ? "auto" : "smooth" });
  }));
}

// highlight the section tab of the part of the menu on screen
window.addEventListener("scroll", () => {
  const rail = $("#secs");
  if (!rail) return;
  let at = 0;
  view.querySelectorAll(".sec-title").forEach((el, i) => { if (el.getBoundingClientRect().top < 90) at = i; });
  rail.querySelectorAll("[data-sec]").forEach((b, i) => {
    if (b.classList.toggle("on", i === at) && i === at && rail.dataset.at !== String(at)) {
      rail.dataset.at = at;
      b.scrollIntoView({ inline: "center", block: "nearest", behavior: "smooth" });
    }
  });
}, { passive: true });

async function pageStore(rid) {
  const [r, home, all] = await Promise.all([api(`/restaurants/${rid}`), api("/home"), api("/restaurants")]);
  setFavs(r.favs);
  setTitle(r.name, true, true);
  const info = all.restaurants.find((x) => x.id === r.id) || {};
  const open = home.orders.find((o) => o.restaurant_id === r.id && o.status === "open");
  const emo = restEmoji(r), bs = buildersOf(r);
  view.innerHTML = `${storeHero(r.name, emo, heart("r", r.id, "icon-btn"), r.id)}
    <div class="store-card ${logoOf(r.id) ? "has-logo" : ""}">${storeLogo(r.name, r.id)}<div class="row between"><h2 class="ellipsis">${esc(r.name)}</h2>${platBadge(r, "lg")}</div>
      <div class="muted small">${r.types.length ? r.types.map(esc).join(" · ") : tr("متنوع", "Various")}</div>
      <div class="stats"><div><b>${bs.length ? bs.reduce((n, b) => n + b.sections.reduce((m, sec) => m + sec.items.length, 0), 0) : r.menu.length}</b><small>${bs.length ? tr("مكوّن", "ingredients") : tr("صنف", r.menu.length === 1 ? "item" : "items")}</small></div>
        <div><b>${info.from ? money(info.from) : "—"}</b><small>${tr("يبدأ من", "From")}</small></div>
        <div><b>${r.shared ? tr("مشتركة", "Split") : tr("كل واحد طلبه", "Pay your own")}</b><small>${tr("الفاتورة", "Bill")}</small></div></div>
      ${open ? `<a class="btn block" href="#/order/${open.id}" style="margin-top:14px">${tr(`🛒 أضف طلبك · باقي ${countdown(open.add_cutoff)}`, `🛒 Add your order · ${countdown(open.add_cutoff)} left`)}</a>`
        : `<a class="btn block" href="#/new/${r.id}" style="margin-top:14px">${tr("🍽 افتح طلب جماعي من هنا", "🍽 Start a group order here")}</a>`}
      ${r.link ? `<a class="btn ghost block" href="${esc(r.link)}" target="_blank" rel="noopener" style="margin-top:8px">${tr("📱 افتح المطعم في", "📱 Open in")} ${esc(mainApp(r) || tr("التطبيق", "the app"))}</a>` : ""}
    </div>
    ${offerBanner(r.offer)}
    ${bs.length ? `<div class="section">${tr("المنيو", "Menu")}</div>
      ${bs.map((b) => builderCard(b, open ? `#/bowl/${open.id}/b/${b.id}` : `#/try/${r.id}/${b.id}`, open ? tr("ابدأ", "Start") : tr("👀 جرّب", "👀 Try it"),
        b.sections.map((sec) => esc(sec.name)).join(" · "))).join("")}` : `<div class="section">${tr("المنيو", "Menu")} <a class="small" href="#/menu/${r.id}">${tr("✏️ تعديل المنيو", "✏️ Edit menu")}</a></div>
    ${r.menu.length ? menuSections(r.menu, (it) => dish(it, emo, 0))
      : `<div class="card empty"><span class="emoji">📋</span>${tr("المنيو فاضي", "The menu is empty")}<div class="btns"><a class="btn soft" href="#/menu/${r.id}">${tr("أضف الأصناف", "Add items")}</a></div></div>`}`}`;
  wireSections();
  view.querySelectorAll(".dish[data-item]").forEach((b) => (b.onclick = () =>
    itemPreview(r.menu.find((it) => it.id === +b.dataset.item), emo, open, r.id)));
}

/** The top of a dish sheet: its photo edge to edge, or its emoji on a colour when it has none. */
const dishHero = (it, emo, fallback) => it?.photo
  ? `<div class="sheet-hero photo"><img id="hero-pic" src="${it.photo}" alt=""></div>`
  : `<div class="sheet-hero" style="${coverBg(it ? it.name : fallback)}"><span id="hero-pic">${it ? dishEmoji(it.name, emo) : "✍️"}</span></div>`;
const dishAbout = (it) => (it.about || it.calories ? `<div class="dish-about">${it.about ? `<p>${esc(it.about)}</p>` : ""}${it.calories
  ? `<span class="kcal">${I.flame}${tr(`${it.calories} سعرة`, `${it.calories} cal`)}</span>` : ""}</div>` : "");

/** Item details outside an open order: prices, favorite, and a way into ordering. */
function itemPreview(it, emo, open, rid) {
  openSheet(`${dishHero(it, emo)}
    <div class="row between"><p class="title" style="font-size:22px">${esc(it.name)}</p>${heart("i", it.id, "icon-btn")}</div>
    ${it.section ? `<div class="small muted">${esc(it.section)}</div>` : ""}${dishAbout(it)}
    <div class="list" style="margin-top:8px">${it.variants.filter((v) => v.price).map((v) => `<div class="line list-item"><span class="grow">${esc(v.name || tr("السعر", "Price"))}</span><b class="price">${money(v.price)}</b></div>`).join("")}</div>
    <a class="btn block" style="margin-top:14px" href="${open ? `#/order/${open.id}` : `#/new/${rid}`}">${open ? tr("🛒 أضفه في الطلب المفتوح", "🛒 Add it to the open order") : tr("🍽 افتح طلب جماعي", "🍽 Start a group order")}</a>`, (b) => {
    b.querySelector("a.btn").addEventListener("click", closeSheet);
  });
}

// ---------- build-your-own bowl (restaurants with a builder, see foodbot/builder.py) ----------

let bowlLib = null;
/** webapp/bowl.js, the bowl's drawing, loaded the first time a builder page opens. */
function loadBowl() {
  return bowlLib || (bowlLib = new Promise((ok, bad) => {
    const s = document.createElement("script");
    s.src = "/bowl.js?v=3";
    s.onload = () => ok(window.Bowl);
    s.onerror = () => { bowlLib = null; s.remove(); bad(new Error(tr("ما قدرت أفتح الصفحة، جرّب مرة ثانية", "Couldn't open it, try again"))); };
    document.head.appendChild(s);
  }));
}

/** A build-your-own restaurant's (or order's) builders; apps' data from before several builders had only `builder`. */
const buildersOf = (x) => (x && (x.builders || (x.builder ? [x.builder] : []))) || [];
/** A builder's dish ("بول", "سلطة"): Arabic words that agree with it (feminine when it ends in ة). */
const isFem = (b) => (b.noun || "").endsWith("ة");
/** The card that opens a builder (store page, order page). */
const builderCard = (b, href, action, sub) => `<a class="card tap bowl-cta" href="${href}"><span class="bowl-cta-ic">${esc(b.emoji || "🥗")}</span><span class="grow"><b>${esc(b.name)}</b>
    ${sub ? `<div class="small muted">${sub}</div>` : ""}
    <div class="small muted">${tr(`يبدأ من ${money(b.price)}${b.discount ? ` · خصم ${b.discount}%` : ""}`, `From ${money(b.price)}${b.discount ? ` · ${b.discount}% off` : ""}`)}</div></span>
    <span class="btn sm">${action}</span></a>`;
/** A built dish line's parts, under its name. */
const bowlParts = (l) => (l.bowl ? `<div class="bowl-parts">${l.bowl.text.map(esc).join("<br>")}</div>` : "");

// highlight the builder page's section chip of the part on screen (below the bowl and the chips, which stay on top)
window.addEventListener("scroll", () => {
  const rail = $("#bsecs");
  if (!rail) return;
  const line = rail.getBoundingClientRect().bottom + 24;
  let at = 0;
  const chips = [...rail.querySelectorAll("[data-bsec]")];
  chips.forEach((b, i) => { const t = $(`#bsec-${b.dataset.bsec}`); if (t && t.getBoundingClientRect().top < line) at = i; });
  chips.forEach((b, i) => {
    if (b.classList.toggle("on", i === at) && rail.dataset.at !== String(at)) {
      rail.dataset.at = at;
      b.scrollIntoView({ inline: "center", block: "nearest", behavior: "smooth" });
    }
  });
}, { passive: true });

/** Build a dish (a bowl, a salad...), with the bowl filling up as you pick. #/bowl/<order>[/b/<builder>]: a new one;
    #/bowl/<order>/<line>: edit mine; #/bowl/<order>/for/<user>[/b/<builder>]: the organizer, for someone who ate with
    us (while the bill is reviewed); #/try/<restaurant>[/<builder>]: a preview with no order, to play with (what you
    build waits for the next order there). With no builder named, the restaurant's first one. */
async function pageBowl(oid, lid, forUid, bid, tryRid) {
  const [B, o, home] = await Promise.all([loadBowl(),
    tryRid ? api(`/restaurants/${tryRid}`).then((r) => ({ id: null, restaurant_id: r.id, name: r.name, builder: r.builder, builders: r.builders, lines: [] }))
      : api(`/orders/${oid}`),
    tryRid ? api("/home") : null]);
  const cfgs = buildersOf(o);
  if (!cfgs.length) return location.replace(tryRid ? `#/r/${tryRid}` : `#/order/${oid}`);
  // in a preview: an order here that opened meanwhile, which the dish can go into
  const openNow = home ? home.orders.find((x) => x.restaurant_id === o.restaurant_id && x.status === "open") : null;
  const line = lid ? o.lines.find((l) => l.id === +lid && l.bowl && l.user.id === S.me.id) : null;
  const cfg = line ? cfgs.find((c) => c.id === (line.bowl.builder || "bowl")) : cfgs.find((c) => c.id === bid) || cfgs[0];
  if (!cfg) {
    toast(tr("هذا الصنف لم يعد موجوداً", "This dish is no longer available"), true);
    return location.replace(`#/order/${oid}`);
  }
  const team = forUid ? (S.data.team || (S.data.team = await api("/team").catch(() => []))) : [];
  const forWho = forUid ? team.find((p) => p.id === +forUid) : null;
  const mode = tryRid ? "try" : line ? "edit" : forWho ? "for" : "new";
  if (mode !== "try" && (mode === "for" ? !(o.is_creator && ["locked", "closed"].includes(o.status)) : o.status !== "open")) {
    toast(tr("ما تقدر تعدّل هذا الطلب الحين", "This order can't be changed now"), true);
    return location.replace(`#/order/${oid}`);
  }
  const items = {}, secs = {}, maxEach = cfg.max_each || 5;
  cfg.sections.forEach((sec) => { secs[sec.key] = sec; sec.items.forEach((it) => (items[it.id] = { ...it, sec: sec.key })); });
  const draw = (sec) => B.drawOf(sec), freeOf = (sec) => B.freeOf(cfg, sec);
  const most = (id) => Math.min(secs[items[id].sec].max_each || maxEach, maxEach);  // the most of one item
  const sauces = cfg.sections.filter((sec) => draw(sec) === "sauce").map((sec) => sec.key);
  const empty = () => { const out = { side: false, qty: {} }; cfg.sections.forEach((sec) => (out[sec.key] = [])); return out; };
  const clean = (p) => {
    const out = empty(), qty = (p && p.qty) || {};
    for (const sec of cfg.sections) out[sec.key] = [...new Set((p && p[sec.key]) || [])].filter((id) => items[id]?.sec === sec.key).slice(0, sec.max || 99);
    out.side = !!(p && p.side) && sauces.some((k) => out[k].length);
    for (const sec of cfg.sections) for (const id of out[sec.key]) if (Number.isInteger(qty[id]) && qty[id] > 1) out.qty[id] = Math.min(qty[id], most(id));
    return out;
  };
  const many = (id) => s.qty[id] || 1;
  const named = (id) => items[id].name + (many(id) > 1 ? ` ×${many(id)}` : "");
  const draftKey = `bowl-draft-${o.restaurant_id}${cfg === cfgs[0] ? "" : `-${cfg.id}`}`;
  let draft = null;
  try { draft = JSON.parse(localStorage.getItem(draftKey) || "null"); } catch {}
  // where the picks start: the dish being edited, else my last unfinished one here, else the restaurant's sample
  let s, touched = true;
  if (line) s = clean(line.bowl.picks);
  else if (mode === "for") s = empty();
  else if (draft) s = clean(draft);
  else { s = clean(cfg.sample || {}); touched = false; }
  const past = mode === "for" ? [] : (await api(`/restaurants/${o.restaurant_id}/bowls?builder=${encodeURIComponent(cfg.id)}`).catch(() => ({ bowls: [] }))).bowls;

  // the dish in words: "بول" / "سلطة", with Arabic words that agree with it
  const noun = cfg.noun || tr("بول", "bowl"), theN = tr(`ال${noun}`, `the ${noun}`), g = (m, f) => (isFem(cfg) ? f : m);
  const Noun = noun.charAt(0).toUpperCase() + noun.slice(1);
  const first = cfg.sections.find((sec) => sec.min > 0) || cfg.sections[0];  // where a dish starts (the bowl's rice)
  const missing = () => cfg.sections.find((sec) => s[sec.key].length < sec.min);
  const kinds = (n) => tr(n === 1 ? "نوع واحد" : n === 2 ? "نوعين" : `${n} أنواع`, n === 1 ? "1 kind" : `${n} kinds`);
  const prices = (list) => [...new Set(list.map((i) => i.price))];
  // what one more adds, when the section's items share a price
  const adds = (list) => (prices(list).length === 1 ? tr(`بـ +${money(list[0].price)}`, `adds ${money(list[0].price)}`) : tr("بسعرها", "costs its price"));
  /** A section's rules in a line: how many to pick, what the price includes, and more of one. Limits count kinds. */
  function rule(sec) {
    const list = sec.items.filter((i) => !i.premium), f = freeOf(sec), ps = prices(list), out = [];
    const once = sec.max_each === 1 && sec.max !== 1;
    out.push(sec.min > 0
      ? tr(`${sec.max > 1 ? `اختر نوع أو ${kinds(sec.max)}` : "اختر نوع"}${once ? "، كل نوع مرة وحدة" : ""}.`, `Pick ${sec.max > 1 ? `1 or ${kinds(sec.max)}` : "1"}${once ? ", each once" : ""}.`)
      : tr(`اختياري${sec.max ? `، لحد ${kinds(sec.max)}` : ""}.`, `Optional${sec.max ? `, up to ${kinds(sec.max)}` : ""}.`));
    if (f === 1) out.push(tr(`واحد مشمول في السعر، وكل زيادة ${adds(list)}.`, `One is included in the price, each extra one ${adds(list)}.`));
    else if (f > 1) out.push(tr(`أي ${f} مشمولة، وبعدها كل وحدة ${adds(list)}.`, `Any ${f} are included. After that, each one ${adds(list)}.`));
    else if (ps.length === 1 && ps[0] === 0) out.push(tr("كلها مشمولة في السعر.", "All included in the price."));
    else if (ps.includes(0)) {
      const paid = list.filter((i) => i.price);
      out.push(paid.length <= 2 ? tr(`${paid.map((i) => `${esc(i.name)} بـ +${money(i.price)}`).join(" و")}، والباقي مشمول.`, `${paid.map((i) => `${esc(i.name)} adds ${money(i.price)}`).join(" and ")}; the rest are included.`)
        : tr("مشمولة في السعر، إلا اللي عليه سعر.", "Included in the price, except the ones with a price."));
    } else out.push(tr("كل واحد بسعره.", "Each one at its price."));
    if (sec.min > 0 && sec.max_each !== 1) out.push(tr("تبي أكثر من واحد؟ اضغط + عليه.", "Want more of one? Tap + on it."));
    return out.join(" ");
  }
  const opt = (it) => `<div class="bowl-opt" data-id="${esc(it.id)}"><button type="button" class="bowl-pick" aria-pressed="false"><canvas width="72" height="72" id="bi-${esc(it.id)}" aria-hidden="true"></canvas>
    <span class="tx"><span class="nm">${esc(it.name)}</span><span class="pr" id="bp-${esc(it.id)}"></span></span></button>
    <span class="stepper bowl-qty" hidden><button type="button" data-step="-1" aria-label="${tr(`أقل من ${esc(it.name)}`, `Less ${esc(it.name)}`)}">−</button><b aria-live="polite"></b><button type="button" data-step="1" aria-label="${tr(`زيادة ${esc(it.name)}`, `More ${esc(it.name)}`)}">+</button></span></div>`;
  const grid = (list) => (list.length ? `<div class="bowl-grid">${list.map(opt).join("")}</div>` : "");
  const serve = `<div class="row between bowl-serve"><span class="small">${tr("تقديم الصوص", "Serve the sauce")}</span><div class="seg"><button type="button" data-side="0">${tr("في الطبق", "In the bowl")}</button><button type="button" data-side="1">${tr("على جنب", "On the side")}</button></div></div>`;
  const section = (sec) => {
    const premium = sec.items.filter((i) => i.premium), f = freeOf(sec);
    return `<div class="sec-title row between" id="bsec-${esc(sec.key)}"><span>${esc(sec.name)}</span><small id="bc-${esc(sec.key)}"></small></div><div class="hint bowl-rule">${rule(sec)}</div>${grid(sec.items.filter((i) => !i.premium))}
    ${premium.length ? `<div class="bowl-sub">${tr("مميزة ✨", "Premium ✨")}</div><div class="hint bowl-rule">${tr(`دايماً بسعرها${f ? `، وما تدخل في الـ ${f} المشمولة` : ""}.`, `Always charged${f ? `, never part of the ${f} included` : ""}.`)}</div>${grid(premium)}` : ""}
    ${sec.key === sauces[0] ? serve : ""}`;
  };
  const title = mode === "edit" ? tr(`✏️ عدّل ${theN}`, `✏️ Edit your ${noun}`) : mode === "for" ? tr(`${cfg.emoji || "🥗"} ${noun} ${forWho.name}`, `${cfg.emoji || "🥗"} ${forWho.name}'s ${noun}`) : cfg.name;
  const draws = mode === "new" || mode === "try";  // keeps an unfinished dish for next time
  setTitle(title, true, true);  // no app header: the bowl stays on top, with its own back button
  const plus = (h) => (h ? `+${money(h)}` : tr("مشمول", "Included"));
  const [s1, s2] = cfg.sections;
  const thumbTitle = (p) => (p[s1.key] || []).map((id) => items[id].name).join(tr(" و", " and "))
    + (s2 && (p[s2.key] || []).length ? tr(" مع ", " with ") + p[s2.key].map((id) => items[id].name).join(tr(" و", " and ")) : "");
  const when = (ts) => { const d = Math.floor((now() - ts) / 86400); return d < 1 ? tr("اليوم", "Today") : d < 2 ? tr("أمس", "Yesterday") : day(ts); };

  view.innerHTML = `<div class="bowl-page">
    <section class="bowl-stage" id="bstage" aria-label="${tr(theN, `Your ${noun}`)}">
      <div class="bowl-top" id="btop">
        <button type="button" class="icon-btn" data-back aria-label="${tr("رجوع", "Back")}">${I.back}</button>
        <div class="grow"><b>${esc(title)}</b>${mode === "try" ? ` <span class="bowl-try">${tr("معاينة", "Preview")}</span>` : ""}<div class="small muted" id="bsub"></div></div>
        <button type="button" class="btn sm ghost" id="bbrk">🧾 ${tr("الحساب", "Breakdown")}</button>
        <button type="button" class="btn sm ghost" id="bclr" aria-label="${tr(`امسح ${theN}`, `Clear the ${noun}`)}">${tr("مسح", "Clear")}</button>
      </div>
      <canvas id="bcv" role="img"></canvas>
      <div class="bowl-tag" id="btag" hidden><span id="btagt"></span><button type="button" id="btags" hidden></button><button type="button" id="btagx">${tr("شيل", "Remove")}</button></div>
      <i class="probe" id="bpb" style="color:var(--card)"></i><i class="probe" id="bpi" style="color:var(--text)"></i><i class="probe" id="bps" style="color:var(--bowl-shade)"></i><i class="probe" id="bpk" style="color:var(--text)"></i>
    </section>
    <nav class="sec-rail bowl-rail" id="bsecs">${cfg.sections.map((sec) => `<button class="chip" data-bsec="${esc(sec.key)}">${esc(sec.name)} <small id="bt-${esc(sec.key)}"></small></button>`).join("")}${past.length ? `<button class="chip" data-bsec="history">🕘 ${tr("السابقة", "Past")} <small>${past.length}</small></button>` : ""}</nav>
    ${cfg.sections.map(section).join("")}
    ${past.length ? `<div class="sec-title" id="bsec-history">${tr("🕘 طلباتك السابقة", `🕘 Your past ${noun}s`)}</div><div class="hint bowl-rule">${tr("من طلباتك هنا، بأسعار المنيو الحين.", "From your orders here, at today's menu prices.")}</div>
      ${past.map((h, i) => `<article class="card bowl-hist"><canvas width="112" height="112" data-th="${i}" aria-hidden="true"></canvas>
        <div class="grow"><div class="row between"><b>${esc(thumbTitle(h.picks))}</b><b class="price">${money(h.pay)}</b></div>
          <div class="small muted">${h.text.slice(1).map(esc).join(" · ")}</div>
          <div class="small muted">${when(h.at)}${h.n > 1 ? tr(` · طلبته ${h.n} مرات`, ` · ordered ${h.n} times`) : ""}</div>
          <div class="btns" style="margin-top:8px">${mode === "new" ? `<button class="btn sm" data-again="${i}">🔁 ${tr("اطلبه مرة ثانية", "Order it again")}</button>` : ""}<button class="btn sm ghost" data-load="${i}">✏️ ${draws ? tr("عدّل عليه", "Edit it") : tr("استخدمه", "Use it")}</button></div></div></article>`).join("")}` : ""}
  </div>`;

  const sc = B.scene({ canvas: $("#bcv"), stage: $("#bstage"), top: $("#btop"), cfg,
    tag: { box: $("#btag"), text: $("#btagt"), side: $("#btags"), remove: $("#btagx") },
    probes: { bg: $("#bpb"), ink: $("#bpi"), shade: $("#bps"), sink: $("#bpk") },
    text: { hint: tr(`اختر ${first.name} عشان تبدأ`, `Pick a ${first.name.toLowerCase()} to start`), pour: tr("في الطبق", "In the bowl"), side: tr("على جنب", "On the side") },
    onRemove: (id) => toggle(id), onSide: () => { s.side = !s.side; touched = true; ui(); sc.set(s); } });
  sc.icons();
  view.querySelectorAll("[data-th]").forEach((c) => sc.thumb(c, past[+c.dataset.th].picks));

  const submitLabel = mode === "edit" ? tr("💾 احفظ التعديل", "💾 Save changes") : mode === "for" ? tr(`➕ ${g("أضفه", "أضفها")} لـ ${firstName(forWho)}`, `➕ Add for ${firstName(forWho)}`)
    : mode === "try" ? tr("👀 معاينة", "👀 Preview") : tr("🛒 أضف للطلب", "🛒 Add to order");
  const options = (p) => ({ ...p, builder: cfg.id });  // what the server gets: the picks and which builder
  const added = () => tr(`✅ أضفنا ${theN} لطلبك`, `✅ Your ${noun} is in the order`);
  function ui() {
    const q = B.quote(cfg, s);
    for (const id in items) {
      const it = items[id], a = s[it.sec], on = a.includes(id), sec = secs[it.sec], full = !!sec.max && a.length >= sec.max;
      // picked: what all of it adds; not picked: what one would add
      const lab = on ? plus(q.costs[id]) : full ? "" : plus(B.quote(cfg, { ...s, [it.sec]: [...a, id] }).total - q.total);
      const pr = $(`#bp-${CSS.escape(id)}`), b = view.querySelector(`.bowl-opt[data-id="${CSS.escape(id)}"]`), st = b.querySelector(".bowl-qty");
      pr.textContent = lab;
      pr.className = "pr " + (lab === tr("مشمول", "Included") ? "free" : lab ? "paid" : "");
      b.querySelector(".bowl-pick").setAttribute("aria-pressed", on);
      b.classList.toggle("on", on);
      b.classList.toggle("full", !on && full);
      st.hidden = !on || most(id) < 2;
      st.querySelector("b").textContent = many(id);
      st.querySelector('[data-step="1"]').disabled = many(id) >= most(id);
    }
    for (const sec of cfg.sections) {
      const k = sec.key, f = q.sec[k], el = $(`#bc-${CSS.escape(k)}`);
      // sections dropped as pieces with free ones show a meter of them; the others how many kinds are picked
      if (f.free && ["pieces", "leaves"].includes(draw(sec)))
        el.innerHTML = `<span class="bowl-meter" aria-hidden="true">${Array.from({ length: f.free }, (_, i) => `<i class="${i < f.used ? "on" : ""}"></i>`).join("")}</span> ${tr(`${f.used} من ${f.free} مشمولة${f.extra ? `، ${f.extra} زيادة` : ""}`, `${f.used} of ${f.free} included${f.extra ? `, ${f.extra} extra` : ""}`)}`;
      else el.textContent = sec.max ? tr(`${s[k].length} من ${sec.max}`, `${s[k].length} of ${sec.max}`) : String(s[k].length || "");
      $(`#bt-${CSS.escape(k)}`).textContent = s[k].length || "";
    }
    view.querySelectorAll("[data-side]").forEach((b) => b.classList.toggle("on", (b.dataset.side === "1") === s.side));
    $("#bsub").innerHTML = touched ? (cfg.includes ? tr(`${money(cfg.price)} ويشمل ${esc(cfg.includes)}`, `${money(cfg.price)} includes ${esc(cfg.includes)}`) : tr(`يبدأ من ${money(cfg.price)}`, `From ${money(cfg.price)}`))
      : tr(`${noun} ${g("مقترح", "مقترحة")}. غيّر أي شي، أو <button type="button" class="linkish" id="bempty">ابدأ من الصفر</button>`, `A sample ${noun}. Change anything, or <button type="button" class="linkish" id="bempty">start empty</button>`);
    const e = $("#bempty");
    if (e) e.onclick = clearBowl;
    const names = cfg.sections.filter((sec) => draw(sec) !== "sauce").flatMap((sec) => s[sec.key].map(named));
    $("#bcv").setAttribute("aria-label", names.length ? names.join(tr("، ", ", ")) : tr(`${noun} ${g("فاضي", "فاضية")}`, `An empty ${noun}`));
    showCart(`<span class="grow">${submitLabel}</span>${cfg.discount ? `<span class="bowl-off">${tr(`خصم ${cfg.discount}%`, `-${cfg.discount}%`)}</span>` : ""}<span class="price">${money(q.pay)}${q.off ? ` <s>${money(q.total)}</s>` : ""}</span>`, submit);
    $("#cartbar").classList.toggle("todo", !!missing());
    if (draws) try { localStorage.setItem(draftKey, JSON.stringify(s)); } catch {}
  }
  function toggle(id, btn) {
    const it = items[id], a = s[it.sec], i = a.indexOf(id), sec = secs[it.sec];
    if (i >= 0) { a.splice(i, 1); delete s.qty[id]; }
    else if (sec.max && a.length >= sec.max) {
      toast(tr(`تقدر تختار ${sec.max} بس من ${sec.name}. شيل واحد أول.`, `You can pick up to ${sec.max} from ${sec.name}. Remove one first.`), true);
      if (btn) { btn.classList.remove("shake"); void btn.offsetWidth; btn.classList.add("shake"); }
      return;
    } else { a.push(id); haptic(8); }
    if (!sauces.some((k) => s[k].length)) s.side = false;
    touched = true;
    ui();
    sc.set(s);
  }
  /** One more (d = 1) or one less (-1) of a picked item; one less of the last one takes it out. */
  function step(id, d) {
    if (!s[items[id].sec].includes(id)) return;
    const n = many(id) + d;
    if (n < 1) return toggle(id);
    if (n > most(id)) return toast(tr(`تقدر تاخذ ${most(id)} بس من ${items[id].name}`, `You can have up to ${most(id)} of ${items[id].name}`), true);
    if (n === 1) delete s.qty[id];
    else s.qty[id] = n;
    haptic(6);
    touched = true;
    ui();
    sc.set(s);
  }
  function clearBowl() {
    const snap = JSON.parse(JSON.stringify(s));
    if (!cfg.sections.some((sec) => snap[sec.key].length)) return;
    s = empty();
    touched = true;
    ui();
    sc.set(s);
    toast(tr(`مسحنا ${theN}`, `${Noun} cleared`), false, { label: tr("تراجع", "Undo"), fn: () => { s = snap; ui(); sc.set(s, 140); } });
  }
  function load(p, msg) {
    const prev = JSON.parse(JSON.stringify(s));
    s = clean(p);
    touched = true;
    ui();
    sc.set(s, 120);
    window.scrollTo({ top: 0, behavior: reduced() ? "auto" : "smooth" });
    toast(msg, false, { label: tr("تراجع", "Undo"), fn: () => { s = prev; ui(); sc.set(s, 120); } });
  }
  /** The first section still missing a pick: say so and show it. */
  function needs() {
    const sec = missing();
    if (!sec) return false;
    toast(tr(`اختر من ${sec.name} أولاً`, `Pick from ${sec.name} first`), true);
    scrollToSec(sec.key);
    return true;
  }
  async function submit() {
    if (mode === "try") return tryInfo();
    if (needs()) return;
    $("#cartbar").disabled = true;
    try {
      if (mode === "edit") await api(`/lines/${line.id}/bowl`, { options: options(s) });
      else if (mode === "for") await api(`/orders/${o.id}/eaters`, { user_id: forWho.id, options: options(s) });
      else { await api(`/orders/${o.id}/lines`, { options: options(s) }); try { localStorage.removeItem(draftKey); } catch {} }
      sfx(mode === "edit" ? "soft" : "chime");
      toast(mode === "edit" ? tr(`✅ عدّلنا ${theN}`, `✅ ${Noun} updated`) : mode === "for" ? tr(`✅ ${firstName(forWho)} انحسب معانا`, `✅ ${firstName(forWho)} is counted in`) : added());
      location.replace(`#/order/${o.id}`);
    } catch (e) {
      toast(e.message, true);
    } finally {
      $("#cartbar").disabled = false;
    }
  }
  /** The preview's bottom bar: nothing goes into an order from here; the way to an order. */
  function tryInfo() {
    openSheet(`<p class="title">👀 ${tr("هذي معاينة", "This is a preview")}</p>
      <p class="muted">${tr(`جرّب براحتك: ما ينضاف شي لأي طلب ولا يوصل أحد تنبيه. ${theN} اللي ${g("بنيته", "بنيتها")} ${g("محفوظ", "محفوظة")} على جوالك، ولما ينفتح طلب من ${esc(o.name)} ${g("تلقاه جاهز", "تلقاها جاهزة")}.`,
        `Try anything: nothing goes into an order and nobody gets notified. Your ${noun} stays saved on this phone, ready when an order from ${esc(o.name)} opens.`)}</p>
      <div class="price" style="margin:6px 0 2px">${money(B.quote(cfg, s).pay)}</div>
      <div class="btns">${openNow ? `<button class="btn" id="tadd">🛒 ${tr(`${g("أضفه", "أضفها")} للطلب المفتوح`, "Add it to the open order")}</button>`
        : `<a class="btn" href="#/new/${o.restaurant_id}" id="tnew">🍽 ${tr("افتح طلب جماعي", "Start a group order")}</a>`}
        <button class="btn ghost" id="no">${tr("كمّل التجربة", "Keep trying")}</button></div>`, (b) => {
      $("#no", b).onclick = closeSheet;
      const n = $("#tnew", b);
      if (n) n.addEventListener("click", closeSheet);
      const a = $("#tadd", b);
      if (a) a.onclick = async () => {
        if (missing()) { closeSheet(); return needs(); }
        a.disabled = true;
        try {
          await api(`/orders/${openNow.id}/lines`, { options: options(s) });
          try { localStorage.removeItem(draftKey); } catch {}
          closeSheet();
          sfx("chime");
          toast(added());
          location.replace(`#/order/${openNow.id}`);
        } catch (e) {
          a.disabled = false;
          toast(e.message, true);
        }
      };
    });
  }
  function breakdown() {
    const q = B.quote(cfg, s);
    const rows = cfg.sections.flatMap((sec) => s[sec.key].map((id) => `<div class="line list-item"><span class="muted small" style="min-width:64px">${esc(items[id].premium ? tr("مميزة", "Premium") : sec.name)}</span><span class="grow">${esc(named(id))}</span><b class="price small">${plus(q.costs[id])}</b></div>`)).join("");
    const vat = cfg.vat ? q.pay - Math.round(q.pay / (1 + cfg.vat / 100)) : 0;
    const side = sauces.some((k) => s[k].length) ? (s.side ? tr(" الصوص على جنب.", " Sauce on the side.") : tr(" الصوص في الطبق.", " Sauce drizzled on top.")) : "";
    openSheet(`<p class="title">🧾 ${tr(`حساب ${theN}`, `Your ${noun}`)}</p>
      <div class="list"><div class="line list-item"><span class="grow"><b>${esc(cfg.name)}</b></span><b class="price small">${money(cfg.price)}</b></div>${rows}</div>
      <div class="divider"></div>
      <div class="row between"><span>${tr("المجموع", "Subtotal")}</span><span class="price">${money(q.total)}</span></div>
      ${q.off ? `<div class="row between"><span>${tr(`خصم ${cfg.discount}%`, `${cfg.discount}% off`)}</span><span class="price pos">-${money(q.off)}</span></div>` : ""}
      <div class="row between" style="margin-top:6px"><b>${tr("الإجمالي", "Total")}</b><b class="price">${money(q.pay)}</b></div>
      ${vat ? `<div class="row between small muted"><span>${tr(`ضريبة ${cfg.vat}%`, `VAT ${cfg.vat}%`)}</span><span>${tr(`شاملة · ${money(vat)}`, `Included · ${money(vat)}`)}</span></div>` : ""}
      <div class="hint">${cfg.includes ? tr(`سعر ${theN} يشمل ${esc(cfg.includes)}.`, `The ${noun} price includes ${esc(cfg.includes)}.`) : ""}${cfg.vat ? tr(" كل الأسعار شاملة الضريبة.", " All prices include VAT.") : ""}${side}</div>
      <div class="btns"><button class="btn ghost" id="no">${tr("تمام", "Done")}</button></div>`, (b) => ($("#no", b).onclick = closeSheet));
  }

  view.querySelectorAll(".bowl-opt").forEach((b) => {
    b.querySelector(".bowl-pick").onclick = () => toggle(b.dataset.id, b);
    b.querySelectorAll("[data-step]").forEach((x) => (x.onclick = () => step(b.dataset.id, +x.dataset.step)));
  });
  view.querySelectorAll("[data-side]").forEach((b) => (b.onclick = () => { s.side = b.dataset.side === "1" && sauces.some((k) => s[k].length); touched = true; ui(); sc.set(s); haptic(6); }));
  const scrollToSec = (key) => {
    const rail = $("#bsecs"), t = $(`#bsec-${CSS.escape(key)}`);
    const stuck = (parseFloat(getComputedStyle(rail).top) || 0) + rail.offsetHeight;  // where the chips end once stuck
    window.scrollTo({ top: t.getBoundingClientRect().top + scrollY - stuck - 6, behavior: reduced() ? "auto" : "smooth" });
  };
  view.querySelectorAll("[data-bsec]").forEach((b) => (b.onclick = () => scrollToSec(b.dataset.bsec)));
  view.querySelectorAll("[data-load]").forEach((b) => (b.onclick = () => load(past[+b.dataset.load].picks, tr(`حمّلنا ${theN}`, `${Noun} loaded`))));
  view.querySelectorAll("[data-again]").forEach((b) => (b.onclick = async () => {
    try {
      await api(`/orders/${o.id}/lines`, { options: options(past[+b.dataset.again].picks) });
      sfx("chime");
      toast(added());
      location.replace(`#/order/${o.id}`);
    } catch (e) {
      toast(e.message, true);
    }
  }));
  $("#bclr").onclick = clearBowl;
  $("#bbrk").onclick = breakdown;
  ui();
  sc.set(s, reduced() ? 0 : 230);
}

// ---------- order ----------

const TRACK = [["open", "🛒", tr("الإضافة", "Adding")], ["locked", "⏳", tr("توقفت", "Locked")], ["closed", "🧾", tr("الفاتورة", "Bill")], ["finalized", "✓", tr("معتمد", "Approved")]];

// one clear line on the order page saying where the order is now
function orderState(o) {
  const [cls, text] = o.status === "open" ? ["open", `<span class="dot"></span> ${tr(`الطلب مفتوح · أضف طلبك قبل ${clock(o.add_cutoff)}`, `Order open · add yours before ${clock(o.add_cutoff)}`)}`]
    : o.status === "cancelled" ? ["off", tr("❌ الطلب ملغي", "❌ Order cancelled")]
    : o.ordered_at && !o.arrived_at ? ["road", tr(`🛵 الأكل في الطريق · يوصل ${clock(o.eta_at)}`, `🛵 The food's on the way · arrives ${clock(o.eta_at)}`)]
    : o.status === "locked" ? ["locked", tr("🔒 الطلب مقفول · المنظم يطلب من المطعم", "🔒 Order locked · the organizer is ordering from the restaurant")]
    : o.status === "closed" ? ["bill", tr("🧾 الطلب مقفول · بانتظار اعتماد الفاتورة", "🧾 Order locked · waiting for the bill to be approved")]
    : ["done", tr("✅ الطلب خلص · الفاتورة معتمدة", "✅ All done · bill approved")];
  return `<div class="order-state ${cls}">${text}</div>`;
}

function tracker(status) {
  if (status === "cancelled") return "";
  const at = TRACK.findIndex(([s]) => s === status);
  return `<div class="track">${TRACK.map(([, e, t], i) => `<div class="st ${i < at ? "done" : i === at ? "now" : ""}"><i>${i < at ? "✓" : e}</i>${t}</div>`).join("")}</div>`;
}

async function pageOrder(id) {
  const o = await api(`/orders/${id}`);
  if (o.kind === "split") return splitView(o);
  S.data.order = o;
  S.favs.i = new Set(o.fav_items);
  setTitle(`${o.restaurant} · #${o.id}`, true, true);
  const emo = restEmoji(o);
  const mine = o.lines.filter((l) => l.user.id === S.me.id);
  // everyone eating, with their own dishes and the dishes they share with someone else
  const byUser = new Map();
  const row = (u) => byUser.get(u.id) || byUser.set(u.id, { user: u, own: [], shared: [] }).get(u.id);
  o.lines.forEach((l) => { row(l.user).own.push(l); sharers(l).forEach((w) => row(w.user).shared.push(l)); });
  const open = o.status === "open";

  let html = `${storeHero(o.restaurant, emo, "", o.restaurant_id)}
    <div class="store-card ${logoOf(o.restaurant_id) ? "has-logo" : ""}">${storeLogo(o.restaurant, o.restaurant_id)}<div class="row between"><h2 class="ellipsis">${esc(o.restaurant)}</h2><span class="row" style="gap:6px">${platBadge(o)}<span class="muted small">#${o.id}</span></span></div>
      <a class="row small muted" style="margin-top:4px;color:inherit" href="#/u/${o.creator.id}">${ava(o.creator)} <span>${tr("المنظم", "Organizer")} <b style="color:var(--text)">${esc(o.creator.name)}</b></span></a>
      ${orderState(o)}
      ${tracker(o.status)}
      <div class="stats">
        <div><b>${open ? countdown(o.add_cutoff) : clock(o.close_at)}</b><small>${open ? tr(`باقي (حتى ${clock(o.add_cutoff)})`, `left (until ${clock(o.add_cutoff)})`) : tr("الإغلاق", "Closes")}</small></div>
        ${o.shared ? `<div><b>${byUser.size}</b><small>${tr("مشاركين", byUser.size === 1 ? "person" : "people")}</small></div><div><b>${tr("بالتساوي", "Equally")}</b><small>${tr("الفاتورة", "Bill")}</small></div>`
          : `<div><b>${fee(o.delivery_fee)}</b><small>${tr("التوصيل", "Delivery")}</small></div><div><b>${fee(o.service_fee)}</b><small>${tr("الخدمة", "Service")}</small></div>`}
      </div>
      ${o.is_creator && o.link && o.status !== "finalized" && o.status !== "cancelled" ? `<a class="btn ghost block" href="${esc(o.link)}" target="_blank" rel="noopener" style="margin-top:12px">${tr("📱 افتح المطعم في", "📱 Open in")} ${esc(mainApp(o) || tr("التطبيق", "the app"))}</a>` : ""}
    </div>
    ${offerBanner(o.offer)}`;

  let team = "";
  team += `<div class="section">${o.shared ? tr("بياكلون معنا", "Eating with us") : tr("طلبات الفريق", "Team orders")} <small>${tr(`${byUser.size} ${byUser.size === 1 ? "شخص" : "أشخاص"}`, `${byUser.size} ${byUser.size === 1 ? "person" : "people"}`)}</small></div>`;
  if (!o.lines.length) team += `<div class="card empty"><span class="emoji">🙋</span>${tr("لا أحد بعد، كن أول واحد", "No one yet, be the first!")}</div>`;
  else if (o.shared) team += sharedEveryone(o);
  else {
    team += `<div class="card list">`;
    for (const [, p] of byUser) {
      const uid = p.user.id;
      const sub = [...p.own, ...p.shared].filter((l) => l.available).reduce((n, l) => n + partOf(l, uid), 0);
      const ok = o.status !== "open" || (o.confirmed || []).includes(uid);
      team += `<div class="list-item"><a class="person" href="#/u/${uid}" style="color:inherit">${ava(p.user)}<span class="grow">${esc(p.user.name)}${o.status === "open" ? (ok ? ` <span class="pill ok-pill">${tr("✅ أكّد", "✅ Confirmed")}</span>` : ` <span class="pill gray">${tr("⏳ ما أكّد", "⏳ Not confirmed")}</span>`) : ""}</span><span class="price small muted">${money(sub)}</span></a>
        ${p.own.map((l) => `<div class="line ${l.available ? "" : "strike"}" style="padding-inline-start:38px"><span class="grow small">${l.qty}× ${esc(itemLabel(l))}${bowlParts(l)}${l.note ? `<div class="note">📝 ${esc(l.note)}</div>` : ""}${shareNote(l)}</span><span class="price small">${money(l.price * l.qty)}</span>${o.is_creator && ["open", "locked", "closed"].includes(o.status) ? `<button class="btn sm ghost" data-edit-l="${l.id}" aria-label="${tr("تعديل", "Edit")}">✏️</button>` : ""}</div>`).join("")}
        ${p.shared.map((l) => `<div class="line shared-row ${l.available ? "" : "strike"}" style="padding-inline-start:38px"><span class="grow small">🤝 ${tr("يتقاسم", "Sharing")} ${l.qty}× ${esc(itemLabel(l))} <span class="muted">${tr("مع", "with")} ${esc(firstName(l.user))}</span></span><span class="price small muted">${money(partOf(l, uid))}</span></div>`).join("")}</div>`;
    }
    const total = o.lines.filter((l) => l.available).reduce((n, l) => n + l.price * l.qty, 0);
    team += `<div class="divider"></div><div class="row between"><b>${tr("مجموع الأصناف", "Items total")}</b><b class="price">${money(total)}</b></div></div>`;
  }

  if (o.lines.length && !(o.is_creator && ["locked", "closed"].includes(o.status)) && o.status !== "cancelled") {
    team += `<button class="btn ghost block" style="margin-top:12px" id="sumbtn">${tr("📋 ملخص الطلب للمطعم", "📋 Order summary for the restaurant")}</button>`;
  }

  // the organizer's next step, up top where it is seen
  if (o.is_creator && ["open", "locked", "closed"].includes(o.status)) {
    html += `<div class="card org-panel"><div class="row between"><b>${tr("🧑‍🍳 لوحة المنظم", "🧑‍🍳 Organizer panel")}</b><span class="pill">${open ? tr("١ · الإضافة", "1 · Adding") : o.ordered_at ? tr("٣ · الفاتورة", "3 · Bill") : tr("٢ · اطلب من المطعم", "2 · Order from the restaurant")}</span></div>
      <div class="small muted" style="margin:6px 0 10px">${open
        ? tr("لما الكل يضيف ويأكد، اقفل الإضافة واطلب من المطعم.", "Once everyone has added and confirmed, lock the order and place it with the restaurant.")
        : tr("اطلب من المطعم وحدّد وقت الوصول، بعدين راجع الفاتورة تحت واعتمدها.", "Place the order with the restaurant and set the arrival time, then review the bill below and approve it.")}</div>
      ${open ? `<button class="btn soft block" id="extend">${tr("⏰ مدّد الوقت", "⏰ Extend time")}</button>
        <div class="btns"><button class="btn" id="close">${tr("🔒 اقفل الإضافة الآن", "🔒 Lock the order now")}</button><button class="btn danger" id="cancel">${tr("إلغاء الطلب", "Cancel order")}</button></div>`
        : `<button class="btn soft block" id="go-bill">${tr("🧾 روح للفاتورة", "🧾 Go to the bill")}</button>${o.status === "locked" && !o.ordered_at
          ? `<button class="btn ghost block" id="extend" style="margin-top:8px">${tr("⏰ افتح الإضافة من جديد", "⏰ Reopen the order")}</button>` : ""}`}</div>`;
  }
  if (open) html += o.lines.filter(invitedMe).map(inviteCard).join("");
  if (open && o.lines.length) html += confirmBoard(o);
  html += deliveryCard(o);
  if (o.receipt) html += `<button class="card row tap receipt-row" id="see-receipt"><span class="road-ic">🧾</span><span class="grow"><b>${tr("فاتورة المطعم", "The restaurant's bill")}</b><div class="small muted">${tr("الصورة اللي رفعها المنظم", "The photo the organizer added")}</div></span><span class="chev">‹</span></button>`;
  if (open) html += team;  // while adding: everyone's orders first, the menu after
  if (o.is_creator && ["locked", "closed"].includes(o.status) && o.lines.length) html += summaryCard(o);
  if (o.status === "finalized") html += sharesCard(o);
  if (o.is_creator && ["locked", "closed"].includes(o.status)) html += billEditor(o);
  if (!open) html += team;
  if (open && o.shared) html += sharedMine(o, mine, emo);
  else if (open) html += o.builder ? bowlPicker(o, mine) : menuPicker(o, mine, emo);
  view.innerHTML = html;

  const withMe = o.lines.filter(sharesWithMe);
  if (open && !o.shared && (mine.length || withMe.length)) {
    const total = [...mine, ...withMe].reduce((n, l) => n + partOf(l, S.me.id), 0);
    const ok = (o.confirmed || []).includes(S.me.id);
    showCart(`<span class="n">${mine.reduce((n, l) => n + l.qty, 0) + withMe.length}</span><span class="grow">${ok ? tr("✅ طلبك مؤكد · عرض السلة", "✅ Order confirmed · View cart") : tr("⚠️ أكّد طلبك", "⚠️ Confirm your order")}</span><span class="price">${money(total)}</span>`, () => cartSheet(o));
    $("#cartbar").classList.toggle("todo", !ok);
  } else hideCart();
  wireSections();
  wireOrder(o, mine, emo);
}

/** Under a dish in the team list: who shares it, and who has not answered yet. */
function shareNote(l) {
  const yes = sharers(l), wait = (l.with || []).filter((w) => w.status === "pending");
  if (!yes.length && !wait.length) return "";
  return `<div class="share-note">👥 ${yes.length ? tr(`مع ${yes.map((w) => esc(firstName(w.user))).join("، ")} · كل واحد ${money(partOf(l, l.user.id))}`, `with ${yes.map((w) => esc(firstName(w.user))).join(", ")} · ${money(partOf(l, l.user.id))} each`) : ""}${
    wait.length ? `${yes.length ? " · " : ""}<span class="muted">⏳ ${tr(`بانتظار ${wait.map((w) => esc(firstName(w.user))).join("، ")}`, `waiting for ${wait.map((w) => esc(firstName(w.user))).join(", ")}`)}</span>` : ""}</div>`;
}

/** Someone asked me to share their dish: say yes (the price is split) or no. */
function inviteCard(l) {
  const each = Math.round((l.price * l.qty) / (sharers(l).length + 2));
  return `<div class="card invite-card"><div class="row" style="gap:10px">${ava(l.user)}<span class="grow"><b>${esc(l.user.name)}</b> ${tr("يبي يتقاسم معك", "wants to share with you")}
      <div class="inv-dish">${dishEmoji(l.item, "🍽")} ${l.qty > 1 ? `${l.qty}× ` : ""}${esc(itemLabel(l))}</div>
      <div class="small muted">${tr(`السعر ${money(l.price * l.qty)} · نصيبك ${money(each)}`, `Price ${money(l.price * l.qty)} · your share ${money(each)}`)}${sharers(l).length ? tr(` (مع ${sharers(l).map((w) => esc(firstName(w.user))).join("، ")} كمان)`, ` (with ${sharers(l).map((w) => esc(firstName(w.user))).join(", ")} too)`) : ""}</div></span></div>
    <div class="btns" style="margin-top:10px"><button class="btn ok" data-inv-yes="${l.id}">${tr("✅ موافق، ناكلها سوا", "✅ Sure, let's share")}</button><button class="btn ghost" data-inv-no="${l.id}">${tr("لا، شكراً", "No, thanks")}</button></div></div>`;
}

/** Pick teammates from a drop-down; shows the picked ones as chips. Returns {get()}. */
async function partnerField(root, chosen, onChange) {
  const box = $("#pp", root), sel = $("#psel", root);
  const team = S.data.team || (S.data.team = await api("/team").catch(() => []));
  const draw = () => {
    box.innerHTML = chosen.map((id) => { const u = team.find((p) => p.id === id); return u ? `<span class="chip on pchip">${ava(u)}${esc(firstName(u))}<button type="button" data-unpick="${id}" aria-label="${tr("شيل", "Remove")}">✕</button></span>` : ""; }).join("");
    sel.innerHTML = `<option value="">${tr("➕ اختر شخص من الفريق", "➕ Pick a teammate")}</option>${team.filter((p) => p.id !== S.me.id && !chosen.includes(p.id))
      .map((p) => `<option value="${p.id}">${esc(p.name)}${p.online ? " 🟢" : ""}</option>`).join("")}`;
    box.querySelectorAll("[data-unpick]").forEach((x) => (x.onclick = () => { chosen.splice(chosen.indexOf(+x.dataset.unpick), 1); draw(); onChange(); }));
  };
  sel.onchange = () => { if (sel.value) { chosen.push(+sel.value); haptic(6); draw(); onChange(); } };
  draw();
}

/** Ask one more teammate to share a dish already in my cart. */
function shareSheet(o, l) {
  const chosen = [];
  openSheet(`<p class="title">${tr("👥 مين ياكل معك؟", "👥 Who's eating with you?")}</p>
    <div class="small muted">${l.qty > 1 ? `${l.qty}× ` : ""}${esc(itemLabel(l))} · ${money(l.price * l.qty)}</div>
    <label class="field">${tr("اختر من الفريق", "Pick from the team")}</label><div id="pp" class="chips"></div><select class="input" id="psel"></select>
    <div class="hint" id="ph">${tr("يوصله إشعار يوافق أو يعتذر، ولما يوافق السعر يتقسم بينكم.", "They'll get a notification to accept or decline. Once they accept, the price is split between you.")}</div>
    <div class="btns"><button class="btn" id="ok">${tr("📨 أرسل الدعوة", "📨 Send invite")}</button><button class="btn ghost" id="no">${tr("رجوع", "Back")}</button></div>`, (b) => {
    const upd = () => ($("#ph", b).textContent = chosen.length ? tr(`لو وافقوا: كل واحد ${money(Math.round((l.price * l.qty) / (sharers(l).length + chosen.length + 1)))}`, `If they accept: ${money(Math.round((l.price * l.qty) / (sharers(l).length + chosen.length + 1)))} each`) : tr("يوصله إشعار يوافق أو يعتذر، ولما يوافق السعر يتقسم بينكم.", "They'll get a notification to accept or decline. Once they accept, the price is split between you."));
    partnerField(b, chosen, upd);
    $("#no", b).onclick = () => cartSheet(S.data.order);
    $("#ok", b).onclick = async () => {
      if (!chosen.length) return toast(tr("اختر شخص", "Pick someone"), true);
      try {
        for (const id of chosen) await api(`/lines/${l.id}/partners`, { user_id: id });
        toast(tr("📨 وصلتهم الدعوة، أول ما يوافقون يتقسم السعر", "📨 Invite sent — the price is split as soon as they accept"));
        await render(true);
        cartSheet(S.data.order);
      } catch (e) {
        toast(e.message, true);
      }
    };
  });
}

/** Who confirmed and who did not, for everyone in the order to see while adding is open. */
function confirmBoard(o) {
  const people = [...new Map(o.lines.flatMap((l) => [l.user, ...sharers(l).map((w) => w.user)]).map((u) => [u.id, u])).values()];
  const done = people.filter((u) => (o.confirmed || []).includes(u.id));
  const waiting = people.filter((u) => !(o.confirmed || []).includes(u.id));
  const chip = (u) => `<a class="cb-person" href="#/u/${u.id}">${ava(u)}<bdi>${esc(u.name.split(" ")[0])}</bdi>${u.id === S.me.id ? ` <small>${tr("(أنت)", "(you)")}</small>` : ""}</a>`;
  return `<div class="card confirm-board">
    <div class="row between"><b>${tr("✍️ تأكيد الطلبات", "✍️ Confirmations")}</b><span class="pill ${waiting.length ? "gray" : "ok-pill"}">${tr(`${done.length} من ${people.length} أكدوا`, `${done.length} of ${people.length} confirmed`)}</span></div>
    <div class="bar-track cb-bar"><i style="width:${Math.round((100 * done.length) / people.length)}%"></i></div>
    ${done.length ? `<div class="cb-label">${tr("✅ أكدوا", "✅ Confirmed")}</div><div class="cb-list">${done.map(chip).join("")}</div>` : ""}
    ${waiting.length ? `<div class="cb-label todo">${tr("⏳ ما أكدوا لسه", "⏳ Not confirmed yet")} <small>${tr("اللي ما يأكد ما ينحسب", "unconfirmed orders don't count")}</small></div><div class="cb-list">${waiting.map(chip).join("")}</div>`
      : `<div class="small pos" style="margin-top:8px">${tr("الكل أكد طلبه 👌", "Everyone's confirmed 👌")}</div>`}
    ${o.is_creator && waiting.some((u) => u.id !== S.me.id) ? `<button class="btn ghost block" id="nudge" style="margin-top:10px">${tr("🔔 ذكّر اللي ما أكدوا", "🔔 Remind the rest")}</button>` : ""}
  </div>`;
}

function extendSheet(o) {
  const base = Math.max(o.add_cutoff, Math.floor(Date.now() / 1000));
  const reopen = o.status !== "open";
  openSheet(`<p class="title">⏰ ${reopen ? tr("افتح الإضافة من جديد", "Reopen the order") : tr("مدّد وقت الإضافة", "Extend the time")}</p>
    <p class="muted small">${reopen ? tr("من الحين", "Starting now") : tr(`آخر وقت الحالي ${clock(o.add_cutoff)}`, `Current deadline ${clock(o.add_cutoff)}`)} · ${tr("نبلّغ الكل بالوقت الجديد", "we'll let everyone know the new time")}</p>
    <div class="chips">${[5, 10, 15, 20, 30, 45, 60].map((m) => `<button class="chip ext-chip" data-ext="${m}"><b>${tr(`+${m} د`, `+${m} min`)}</b><small>${tr(`حتى ${clock(base + m * 60)}`, `until ${clock(base + m * 60)}`)}</small></button>`).join("")}</div>
    <label class="field">${tr("أو اكتب عدد الدقائق", "Or enter the minutes")}</label>
    <div class="row" style="gap:8px"><input class="input grow" id="ext-min" type="number" inputmode="numeric" min="1" max="180" placeholder="${tr("مثلاً 25", "e.g. 25")}"><button class="btn" id="ext-go">${tr("مدّد", "Extend")}</button></div>`, (b) => {
    const go = (m) => act(() => api(`/orders/${o.id}/extend`, { minutes: m }), tr(`⏰ تمدد الوقت ${m} دقيقة، وبلّغنا الكل`, `⏰ Extended by ${m} min — everyone's been told`));
    b.querySelectorAll("[data-ext]").forEach((c) => (c.onclick = () => go(+c.dataset.ext)));
    $("#ext-go", b).onclick = () => {
      const m = parseInt($("#ext-min", b).value, 10);
      if (!(m >= 1 && m <= 180)) return toast(tr("❗ اكتب عدد دقائق بين 1 و180", "❗ Enter between 1 and 180 minutes"), true);
      go(m);
    };
  });
}

// ---------- order summary (what the organizer tells the restaurant) ----------

/** Same item + size + note counted once: [{label, qty, notes:[{note, who}]}] */
function summaryGroups(o) {
  const by = new Map();
  for (const l of o.lines.filter((x) => x.available)) {
    const key = l.bowl ? `bowl:${l.id}` : itemLabel(l);
    const g = by.get(key) || by.set(key, { label: l.bowl ? l.bowl.kiosk_name : key, qty: 0, notes: [], price: 0,
      parts: l.bowl ? l.bowl.kiosk : null, who: l.bowl ? l.user.name : "" }).get(key);
    g.qty += l.qty;
    g.price += l.price * l.qty;
    if (l.note) g.notes.push({ note: l.note, who: l.user.name, qty: l.qty });
  }
  return [...by.values()].sort((a, b) => b.qty - a.qty);
}

const peopleWord = (n) => tr(n === 1 ? "شخص واحد" : n === 2 ? "شخصين" : `${n} أشخاص`, n === 1 ? "1 person" : `${n} people`);

function summaryText(o, perPerson) {
  const live = o.lines.filter((l) => l.available);
  const people = eatersOf(live).length;
  const total = live.reduce((n, l) => n + l.price * l.qty, 0);
  const out = [tr(`🧾 طلب #${o.id} — ${o.restaurant}`, `🧾 Order #${o.id} — ${o.restaurant}`)];
  if (o.platform) out.push(`📱 ${platOf(o)}`);
  out.push("");
  if (perPerson) {
    // a shared dish is listed under whoever added it, and under each person sharing it
    const by = new Map();
    const add = (u, l) => (by.get(u.id) || by.set(u.id, { name: u.name, ls: [] }).get(u.id)).ls.push(l);
    live.forEach((l) => { add(l.user, l); sharers(l).forEach((w) => add(w.user, l)); });
    for (const [uid, p] of by) {
      out.push(`👤 ${p.name}`);
      p.ls.forEach((l) => {
        const others = [l.user, ...sharers(l).map((w) => w.user)].filter((u) => u.id !== uid);
        out.push(`  • ${l.qty}× ${l.bowl ? l.bowl.kiosk_name : itemLabel(l)}${l.note ? ` (${l.note})` : ""}${others.length ? tr(` 👥 متقاسمها مع ${others.map(firstName).join(" و")}`, ` 👥 shared with ${others.map(firstName).join(" & ")}`) : ""}`);
        if (l.bowl) l.bowl.kiosk.forEach((t) => out.push(`     ${t}`));
      });
    }
  } else {
    for (const g of summaryGroups(o)) {
      out.push(`• ${g.qty}× ${g.label}${g.who ? ` (${g.who})` : ""}`);
      if (g.parts) g.parts.forEach((t) => out.push(`   ${t}`));
      g.notes.forEach((n) => out.push(`   ↳ ${n.qty > 1 ? n.qty + "× " : ""}${n.note}`));
    }
  }
  out.push("");
  const pcs = live.reduce((n, l) => n + l.qty, 0);
  out.push(`👥 ${peopleWord(people)} · ${tr(`${pcs} قطعة`, `${pcs} ${pcs === 1 ? "item" : "items"}`)}`);
  if (!o.shared) out.push(`💰 ${tr("المجموع", "Total")} ${money(total)}${o.delivery_fee ? ` + ${tr("توصيل", "delivery")} ${money(o.delivery_fee)}` : ""}${o.service_fee ? ` + ${tr("خدمة", "service")} ${money(o.service_fee)}` : ""}`);
  return out.join("\n");
}

function summaryCard(o, inSheet = false) {
  const groups = summaryGroups(o);
  const pieces = groups.reduce((n, g) => n + g.qty, 0);
  const shared = o.lines.filter((l) => l.available && sharers(l).length);
  return `${inSheet ? `<p class="title">${tr("📋 ملخص الطلب", "📋 Order summary")}</p>` : `<div class="section">${tr("📋 ملخص الطلب", "📋 Order summary")} <small>${tr("للمطعم", "for the restaurant")}</small></div>`}
    <div class="${inSheet ? "" : "card"} summary">
      ${inSheet ? "" : `<div class="hint" style="margin:0 0 8px">${tr("انسخه والصقه في التطبيق أو اقرأه للمطعم", "Copy and paste it into the app, or read it out to the restaurant")}</div>`}
      <div class="seg"><button class="on" data-mode="items">${tr("حسب الصنف", "By item")}</button><button data-mode="people">${tr("حسب الشخص", "By person")}</button></div>
      <div class="sum-list" data-view="items">${groups.map((g) => `<div class="sum-row"><b class="sum-qty">${g.qty}×</b><span class="grow">${esc(g.label)}${g.who ? ` <span class="muted small">· ${esc(g.who)}</span>` : ""}${g.parts ? `<div class="bowl-parts" dir="ltr">${g.parts.map(esc).join("<br>")}</div>` : ""}
          ${g.notes.map((n) => `<div class="note">↳ ${n.qty > 1 ? n.qty + "× " : ""}${esc(n.note)} <span class="muted">· ${esc(n.who)}</span></div>`).join("")}</span>
          ${o.shared ? "" : `<span class="price small muted">${money(g.price)}</span>`}</div>`).join("")}
        ${shared.length ? `<div class="sum-shared">${shared.map((l) => `<div>👥 ${l.qty}× ${esc(itemLabel(l))}: ${tr(`متقاسمينها ${[l.user, ...sharers(l).map((w) => w.user)].map((u) => esc(firstName(u))).join(" و")} · كل واحد ${money(partOf(l, l.user.id))}`, `shared by ${[l.user, ...sharers(l).map((w) => w.user)].map((u) => esc(firstName(u))).join(" & ")} · ${money(partOf(l, l.user.id))} each`)}</div>`).join("")}</div>` : ""}</div>
      <div class="sum-list" data-view="people" hidden><pre class="sum-pre">${esc(summaryText(o, true))}</pre></div>
      <div class="divider"></div>
      <div class="row between small"><span class="muted">${tr(`${pieces} قطعة`, `${pieces} ${pieces === 1 ? "item" : "items"}`)} · ${peopleWord(eatersOf(o.lines.filter((l) => l.available)).length)}</span>
        ${o.shared ? "" : `<b>${money(o.lines.filter((l) => l.available).reduce((n, l) => n + l.price * l.qty, 0))}</b>`}</div>
      <div class="btns"><button class="btn" data-sum="copy">${tr("📋 نسخ الملخص", "📋 Copy summary")}</button>${navigator.share ? `<button class="btn ghost" data-sum="share">${tr("↗️ مشاركة", "↗️ Share")}</button>` : ""}</div>
    </div>`;
}

function wireSummary(o, root) {
  let mode = "items";
  root.querySelectorAll(".seg button").forEach((b) => (b.onclick = () => {
    mode = b.dataset.mode;
    root.querySelectorAll(".seg button").forEach((x) => x.classList.toggle("on", x === b));
    root.querySelectorAll(".sum-list").forEach((el) => (el.hidden = el.dataset.view !== mode));
    haptic(6);
  }));
  root.querySelectorAll("[data-sum]").forEach((b) => (b.onclick = async () => {
    const text = summaryText(o, mode === "people");
    if (b.dataset.sum === "copy") return copy(text, tr("الملخص", "Summary"));
    try { await navigator.share({ text }); } catch {}
  }));
}

// ---------- on the way ----------

function etaLeft(ts) {
  const s = ts - now();
  if (s <= 0) return tr("الحين", "Now");
  const m = Math.ceil(s / 60);
  return m >= 60 ? tr(`${Math.floor(m / 60)}س ${m % 60}د`, `${Math.floor(m / 60)}h ${m % 60}m`) : tr(`${m} د`, `${m} min`);
}

function deliveryCard(o) {
  if (o.status === "cancelled" || o.status === "open") return "";
  if (o.arrived_at) return `<div class="card row arrived"><span class="road-ic">🍽</span><span class="grow"><b>${tr("وصل الأكل", "The food's here")}</b><div class="small muted">${tr(`الساعة ${clock(o.arrived_at)}`, `at ${clock(o.arrived_at)}`)}</div></span></div>`;
  if (o.ordered_at) {
    const span = Math.max(60, o.eta_at - o.ordered_at), pct = Math.min(100, Math.max(4, ((now() - o.ordered_at) / span) * 100));
    const late = now() > o.eta_at;
    return `<div class="card road-card">
      <div class="row between"><span><b>${tr("🛵 الأكل في الطريق", "🛵 The food's on the way")}</b><div class="small muted">${tr(`طلب الساعة ${clock(o.ordered_at)} · يوصل تقريباً`, `Ordered at ${clock(o.ordered_at)} · arrives around`)} <b style="color:var(--text)">${clock(o.eta_at)}</b></div></span>
        <span class="road-left ${late ? "late" : ""}"><b data-eta="${o.eta_at}">${etaLeft(o.eta_at)}</b><small>${late ? tr("تأخر شوي", "a bit late") : tr("باقي", "left")}</small></span></div>
      <div class="road-track"><div class="road-fill" style="width:${pct}%"></div><span class="scooter" style="inset-inline-start:calc(${pct}% - 18px)">🛵</span><span class="road-end">🏢</span></div>
      ${o.is_creator ? `<div class="btns"><button class="btn ok" id="arrived">${tr("✅ وصل الأكل", "✅ Food's here")}</button><button class="btn ghost" id="eta">${tr("⏱ تعديل الوقت", "⏱ Change time")}</button></div>` : ""}
    </div>`;
  }
  if (!o.is_creator) return "";
  return `<div class="card road-card"><b>${tr("🛵 طلبت من المطعم؟", "🛵 Placed the order?")}</b><div class="small muted">${tr("اختر متى يوصل تقريباً ونبلّغ كل اللي في الطلب، أو اضغط «وصل الأكل» أول ما يوصل", "Pick roughly when it'll arrive and we'll let everyone know, or tap “Food's here” once it's here")}</div>
    <div class="chips" style="margin-top:10px">${[20, 30, 45, 60, 90].map((m) => `<button class="chip" data-eta-m="${m}">${tr(`${m} د`, `${m} min`)}</button>`).join("")}</div>
    <div class="btns"><button class="btn ok" id="arrived">${tr("✅ وصل الأكل", "✅ Food's here")}</button></div></div>`;
}

function etaSheet(o) {
  openSheet(`<p class="title">${tr("⏱ متى يوصل الأكل؟", "⏱ When will the food arrive?")}</p><p class="muted small">${tr("من الحين", "From now")}</p>
    <div class="chips">${[10, 15, 20, 30, 45, 60, 90].map((m) => `<button class="chip" data-eta-m="${m}">${tr(`${m} د`, `${m} min`)}</button>`).join("")}</div>`, (b) =>
    b.querySelectorAll("[data-eta-m]").forEach((c) => (c.onclick = () => setEta(o, +c.dataset.etaM))));
}

const setEta = (o, minutes) => act(() => api(`/orders/${o.id}/ordered`, { minutes }), o.ordered_at ? tr("⏱ تم تحديث الوقت", "⏱ Time updated") : tr("🛵 بلّغنا الكل إن الأكل في الطريق", "🛵 We told everyone the food's on the way"));

function wireDelivery(o) {
  view.querySelectorAll("[data-eta-m]").forEach((c) => (c.onclick = () => setEta(o, +c.dataset.etaM)));
  const ar = $("#arrived"), eta = $("#eta");
  if (ar) ar.onclick = () => act(() => api(`/orders/${o.id}/arrived`, {}), tr("🍽 بلّغنا الكل إن الأكل وصل", "🍽 We told everyone the food's here"), "success")
    .then((done) => done && celebrate(["🍽", "😋", "🎉"]));
  if (eta) eta.onclick = () => etaSheet(o);
}

/** At a build-your-own restaurant: the way into building each of its dishes, instead of the menu. */
function bowlPicker(o, mine) {
  return `<div class="section">${tr("طلبك", "Your order")} <small>${tr("ابنِ طلبك على كيفك", "Build it your way")}</small></div>
    ${buildersOf(o).map((b) => {
      const n = mine.filter((l) => l.bowl && (l.bowl.builder || "bowl") === b.id).length;
      return builderCard(b, `#/bowl/${o.id}/b/${b.id}`, n ? tr(`➕ ${b.noun} ${isFem(b) ? "ثانية" : "ثاني"}`, `➕ Another ${b.noun}`) : tr("ابدأ", "Start"));
    }).join("")}`;
}

function menuPicker(o, mine, emo) {
  const items = o.menu.filter((it) => it.variants.length);
  const n = (it) => mine.filter((l) => !l.custom && l.item === it.name).reduce((s, l) => s + l.qty, 0);
  const custom = `<button class="dish custom" id="custom"><span class="txt"><b>${tr("صنف من خارج المنيو", "Item not on the menu")}</b><div class="small muted">${tr("اكتب اسمه وسعره، ونحفظه في المنيو", "Enter its name and price, and we'll save it to the menu")}</div></span><span class="pic">✍️<span class="add">+</span></span></button>`;
  return `${items.length > 6 ? `<div class="search" style="margin-top:16px">${I.search}<input class="input" id="mq" type="search" placeholder="${tr("ابحث في المنيو", "Search the menu")}"></div>` : ""}
    <div class="section">${tr("المنيو", "Menu")} <small>${tr("اضغط على الصنف لإضافته", "Tap an item to add it")}</small></div>
    ${menuSections(items, (it) => dish(it, emo, n(it), { add: true }), custom)}`;
}

function sharedMine(o, mine, emo) {
  const choice = mine[0]?.item;
  return `<div class="section">${tr("وش بتاكل؟", "What are you having?")} <small>${tr("الفاتورة تنقسم بالتساوي", "The bill is split equally")}</small></div>
    <div class="card" style="padding:0 16px">${o.menu.map((it) => dish(it, emo, it.name === choice ? 1 : 0, { add: true, check: true })).join("")}
      ${o.menu.length ? "" : `<div class="empty">${tr("لا توجد خيارات في المنيو بعد", "No menu options yet")}</div>`}</div>
    ${choice ? ((o.confirmed || []).includes(S.me.id) ? `<div class="banner ok-banner">✅ <span class="grow">${tr(`طلبك مؤكد: ${esc(choice)}`, `Your order is confirmed: ${esc(choice)}`)}</span></div>`
      : `<button class="btn ok block" id="confirm-shared">${tr(`✅ أكّد طلبي: ${esc(choice)}`, `✅ Confirm my order: ${esc(choice)}`)}</button><div class="hint">${tr("⚠️ التأكيد إجباري: اللي ما يأكد ما ينحسب معنا لما تقفل الإضافة", "⚠️ Confirming is a must: unconfirmed orders won't count once the order is locked")}</div>`) : ""}
    ${choice ? `<button class="btn ghost block" data-pick="">${tr("🚪 لن آكل معكم", "🚪 Count me out")}</button>` : ""}`;
}

function sharedEveryone(o) {
  const by = new Map();
  o.lines.forEach((l) => (by.get(l.item) || by.set(l.item, []).get(l.item)).push(l));
  return `<div class="card list">${[...by].map(([item, ls]) => `<div class="list-item"><div class="person"><span class="grow">${dishEmoji(item, restEmoji(o))} ${esc(item)}</span><span class="pill gray">${ls.length}</span></div>
    <div class="muted small">${ls.map((l) => `<span class="${l.available ? "" : "strike"}">${esc(l.user.name)}</span>`).join(tr("، ", ", "))}</div></div>`).join("")}</div>`;
}

function sharesCard(o) {
  const total = o.shares.reduce((n, s) => n + s.total, 0);
  const me = o.shares.find((s) => s.user.id === S.me.id);
  const paid = (s) => s.user.id === o.creator.id ? `<span class="pill gray">${o.kind === "split" ? tr("💳 دفع الفاتورة", "💳 Paid the bill") : tr("👑 المنظم", "👑 Organizer")}</span>`
    : !s.unpaid ? `<span class="pill ok">${tr("✅ دفع", "✅ Paid")}</span>`
    : s.unpaid < s.total ? `<span class="pill warn">${tr(`باقي ${money(s.unpaid)}`, `${money(s.unpaid)} left`)}</span>` : `<span class="pill bad">${tr("ما دفع", "Not paid")}</span>`;
  let mine = "";
  if (me && me.user.id !== o.creator.id) {
    mine = `<div class="row between"><span>${tr("نصيبك", "Your share")}</span><span class="huge">${money(me.total)}</span></div>`;
    if (!me.unpaid) mine += `<div class="order-state done">${tr(`✅ دفعت نصيبك لـ ${esc(o.creator.name)}`, `✅ You paid ${esc(o.creator.name)} your share`)}</div>`;
    else if (o.pending >= me.unpaid) mine += `<div class="order-state locked">${tr(`⏳ حوّلت · بانتظار تأكيد ${esc(o.creator.name)}`, `⏳ Sent · waiting for ${esc(o.creator.name)} to confirm`)}</div>`;
    else mine += `<button class="btn block" style="margin-top:10px" data-transfer="${o.creator.id}">${tr(`💳 حوّل ${me.unpaid < me.total ? `الباقي ${money(me.unpaid)} ` : ""}لـ ${esc(o.creator.name)}`, `💳 Send ${me.unpaid < me.total ? `the remaining ${money(me.unpaid)} ` : ""}to ${esc(o.creator.name)}`)}</button>`;
    mine += `<div class="divider"></div>`;
  }
  return `<div class="card">${mine}
    <div class="row between"><b>${tr("الإجمالي", "Total")}</b><b class="price">${money(total)}</b></div>
    <div class="list">${o.shares.map((s) => `<div class="line list-item">${ava(s.user)}<span class="grow">${esc(s.user.name)}</span>${paid(s)}<span class="price">${money(s.total)}</span></div>`).join("")}</div>
  </div>`;
}

function billEditor(o) {
  const split = o.split || [];
  let h = `<div class="section" id="bill">${tr("🧾 الفاتورة", "🧾 Bill")} <small>${tr("للمنظم", "organizer only")}</small></div><div class="card">`;
  if (o.shared) {
    h += `<label class="field" style="margin-top:0">${tr("إجمالي الفاتورة كاملة (شامل التوصيل)", "Full bill total (incl. delivery)")}</label>
      <div class="row"><input class="input num grow" id="btotal" inputmode="decimal" value="${o.bill_total ? amount(o.bill_total) : ""}" placeholder="${tr("مثال: 240", "e.g. 240")}"><button class="btn sm" id="savetotal">${tr("حفظ", "Save")}</button></div>
      <div class="hint">${tr("اضغط على اسم من لم يأكل لاستبعاده من التقسيم", "Tap anyone who didn't eat to leave them out of the split")}</div>
      <div class="chips" style="margin-top:10px">${o.lines.map((l) => `<button class="chip ${l.available ? "" : "strike"}" data-toggle="${l.id}">${l.available ? "✓" : "⛔"} ${esc(l.user.name)} · ${esc(l.item)}</button>`).join("")}</div>`;
  } else {
    h += `<button class="receipt-cta" id="scan"><span class="big-emo">📸</span><span class="grow"><b>${o.receipt ? tr("صوّر الفاتورة من جديد", "Scan the bill again") : tr("صوّر فاتورة المطعم", "Scan the restaurant's bill")}</b>
        <small>${tr("نقرأ الأصناف والأسعار ونعدّل أسعار الكل عليها", "We read the dishes and prices and set everyone's prices from it")}</small></span><span class="chev">‹</span></button>
      <input type="file" id="scanfile" accept="image/*" hidden>
      <div class="list">${o.lines.map((l) => `<div class="line list-item ${l.available ? "" : "strike"}">
        <span class="grow"><b>${esc(l.user.name)}</b><div class="small">${l.qty}× ${esc(itemLabel(l))}</div>${l.note ? `<div class="note">📝 ${esc(l.note)}</div>` : ""}${sharers(l).length
          ? `<div class="chips" style="margin-top:4px">${sharers(l).map((w) => `<span class="pchip-sm accepted">🤝 ${esc(firstName(w.user))}<button type="button" data-unshare="${l.id}:${w.user.id}" aria-label="${tr("شيل", "Remove")}">✕</button></span>`).join("")}</div>` : ""}</span>
        <input class="input num" style="width:84px;min-height:38px" inputmode="decimal" data-price="${l.id}" value="${amount(l.price)}" aria-label="${tr("سعر الحبة", "Unit price")}">
        <button class="btn sm ghost" data-edit-l="${l.id}" aria-label="${tr("تعديل", "Edit")}">✏️</button>
        <button class="btn sm ${l.available ? "danger" : "soft"}" data-toggle="${l.id}">${l.available ? "⛔" : "↩️"}</button>
      </div>`).join("")}</div>
      <div class="hint">${tr("غيّر سعر الحبة إذا اختلف (مثلاً زيادة جبن)، أو ✏️ للملاحظة والإضافات، أو ⛔ إذا كان الصنف غير متوفر", "Change the unit price if it's different (e.g. extra cheese), tap ✏️ for notes and extras, or ⛔ if the item isn't available")}</div>
      <div class="row" style="margin-top:12px;gap:8px">
        <div class="grow"><label class="field">${tr("🚚 التوصيل", "🚚 Delivery")}</label><input class="input num" id="fdel" inputmode="decimal" value="${amount(o.delivery_fee)}"></div>
        <div class="grow"><label class="field">${tr("🛎 الخدمة", "🛎 Service")}</label><input class="input num" id="fsrv" inputmode="decimal" value="${amount(o.service_fee)}"></div>
      </div><button class="btn soft block" id="savefees" style="margin-top:10px">${tr("حفظ الرسوم", "Save fees")}</button>`;
  }
  h += `<button class="btn soft block" id="add-eater" style="margin-top:12px">${tr("➕ أضف حد أكل معانا", "➕ Add someone who ate with us")}</button>`;
  if (split.length) {
    h += `<div class="divider"></div><div class="muted small">${tr("التقسيم الحالي", "Current split")}</div><div class="list">${split.map((s) => `<div class="line list-item">${ava(s.user)}<span class="grow">${esc(s.user.name)}</span><span class="price">${money(s.total)}</span></div>`).join("")}</div>`;
  }
  h += `<div class="btns"><button class="btn ok" id="fin">${tr("✅ اعتماد الفاتورة", "✅ Approve bill")}</button><button class="btn danger" id="cancel">${tr("إلغاء", "Cancel")}</button></div></div>`;
  return h;
}

/** The organizer counts in someone who ate with us but wasn't in the order: a dish of their own, or a share of
 *  one on the bill. Their part, and their part of delivery and service, is then worked out like everyone's. */
async function eaterSheet(o) {
  const team = S.data.team || (S.data.team = await api("/team").catch(() => []));
  const menu = o.menu || [], lines = o.lines.filter((l) => l.available);
  const counted = new Set(lines.map((l) => l.user.id));
  const people = o.shared ? team.filter((p) => !counted.has(p.id)) : team;
  let how = "own", bid = o.builder ? buildersOf(o)[0].id : null;
  openSheet(`<p class="title">${tr("➕ أضف حد أكل معانا", "➕ Add someone who ate with us")}</p>
    <div class="small muted">${o.shared
      ? tr("ما كان في الطلب بس أكل معانا: الفاتورة تتقسم عليه هو كمان.", "Not in the order but ate with us: the bill is split with them too.")
      : tr("ما كان في الطلب بس أكل معانا: ينحسب عليه اللي أكله، والتوصيل والخدمة يتقسموا عليه كمان.", "Not in the order but ate with us: they pay for what they ate, and share delivery and service too.")}</div>
    <label class="field">${tr("مين؟", "Who?")}</label>
    <select class="input" id="who"><option value="">${tr("اختر من الفريق", "Pick a teammate")}</option>${people.map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join("")}</select>
    ${o.shared ? `<label class="field">${tr("أكل إيه؟", "What did they eat?")}</label>
      <select class="input" id="item">${menu.map((it) => `<option value="${it.id}">${esc(it.name)}</option>`).join("")}</select>`
    : `<label class="field">${tr("أكل إيه؟", "What did they eat?")}</label>
      ${o.builder ? buildersOf(o).map((x, i) => `<button class="radio ${i ? "" : "on"}" data-how="own" data-b="${esc(x.id)}"><i></i><span class="grow">${esc(x.emoji || "🥗")} ${tr(`نبني له ${x.noun}`, `Build them a ${x.noun}`)}</span></button>`).join("")
        : `<button class="radio on" data-how="own"><i></i><span class="grow">${tr("🍽 صنف لوحده", "🍽 A dish of their own")}</span></button>`}
      ${lines.length ? `<button class="radio" data-how="share"><i></i><span class="grow">${tr("🤝 قسم صنف مع حد", "🤝 Shared someone's dish")}</span></button>` : ""}
      <div id="own">${o.builder ? `<div class="hint">${tr("بعد ما تختار الشخص، نفتح لك الصفحة تبني له طلبه.", "Once you pick the person, the builder opens so you can build theirs.")}</div>` : `
        <select class="input" id="dish"><option value="">${tr("اختر الصنف", "Pick the dish")}</option>${menu.flatMap((it) => it.variants.map((v) =>
          `<option value="${v.id}">${esc(it.name)}${v.name ? ` (${esc(v.name)})` : ""} · ${money(v.price)}</option>`)).join("")}<option value="custom">${tr("✍️ صنف من خارج المنيو", "✍️ Not on the menu")}</option></select>
        <div id="cust" hidden><input class="input" id="cname" style="margin-top:8px" placeholder="${tr("اسم الصنف", "Dish name")}"><input class="input num" id="cprice" style="margin-top:8px" inputmode="decimal" placeholder="${tr("سعر الحبة", "Unit price")}"></div>
        <label class="field">${tr("الكمية", "Quantity")}</label><input class="input num" id="eq" inputmode="numeric" value="1">`}
      </div>
      <div id="share" hidden>
        <select class="input" id="line">${lines.map((l) => `<option value="${l.id}">${esc(l.user.name)}: ${l.qty > 1 ? `${l.qty}× ` : ""}${esc(itemLabel(l))} · ${money(l.price * l.qty)}</option>`).join("")}</select>
        <div class="hint">${tr("سعر الصنف يتقسم بالتساوي بينه وبين اللي بياكلوه.", "The dish's price is split equally between them and whoever else is eating it.")}</div>
      </div>`}
    <div class="btns"><button class="btn" id="ok">${tr("➕ أضفه", "➕ Add them")}</button><button class="btn ghost" id="no">${tr("رجوع", "Back")}</button></div>`, (b) => {
    b.querySelectorAll("[data-how]").forEach((el) => (el.onclick = () => {
      how = el.dataset.how;
      if (el.dataset.b) bid = el.dataset.b;
      b.querySelectorAll("[data-how]").forEach((x) => x.classList.toggle("on", x === el));
      $("#own", b).hidden = how !== "own";
      $("#share", b).hidden = how !== "share";
      haptic(6);
    }));
    const dish = $("#dish", b);
    if (dish) dish.onchange = () => ($("#cust", b).hidden = dish.value !== "custom");
    $("#no", b).onclick = closeSheet;
    $("#ok", b).onclick = () => {
      const user_id = +$("#who", b).value;
      if (!user_id) return toast(tr("اختر الشخص", "Pick the person"), true);
      const body = { user_id };
      if (o.builder && how === "own") {
        closeSheet();
        location.hash = `#/bowl/${o.id}/for/${user_id}${bid ? `/b/${bid}` : ""}`;
        return;
      }
      if (o.shared) body.item_id = +$("#item", b).value;
      else if (how === "share") body.share_line = +$("#line", b).value;
      else if (dish.value === "custom") {
        const price = toHalalas($("#cprice", b).value);
        body.custom_name = $("#cname", b).value.trim();
        if (!body.custom_name || !price) return toast(tr("اكتب اسم الصنف وسعره", "Enter the dish name and price"), true);
        body.custom_price = amount(price);
      } else if (dish.value) body.variant_id = +dish.value;
      else return toast(tr("اختر الصنف", "Pick the dish"), true);
      if (!o.shared && how === "own") body.qty = Math.min(50, Math.max(1, parseInt($("#eq", b).value, 10) || 1));
      const who = people.find((p) => p.id === user_id);
      act(() => api(`/orders/${o.id}/eaters`, body), tr(`✅ ${firstName(who)} انحسب معانا`, `✅ ${firstName(who)} is counted in`), "success");
    };
  });
}

function wireOrder(o, mine, emo) {
  const on = (sel, fn) => { const el = $(sel); if (el) el.onclick = fn; };
  view.querySelectorAll("[data-inv-yes]").forEach((b) => (b.onclick = () =>
    act(() => api(`/lines/${b.dataset.invYes}/answer`, { accept: true }), tr("🤝 تمام، السعر يتقسم بينكم", "🤝 Done, the price is split between you"), "success")));
  view.querySelectorAll("[data-inv-no]").forEach((b) => (b.onclick = () =>
    act(() => api(`/lines/${b.dataset.invNo}/answer`, { accept: false }), tr("تم، بلّغناه", "Done, we let them know"), "soft")));
  const items = (o.menu || []).filter((it) => it.variants.length);
  on("#custom", () => itemSheet(o, null, emo));
  on("#extend", () => extendSheet(o));
  on("#nudge", async () => {
    try {
      const r = await api(`/orders/${o.id}/nudge`, {});
      toast(tr(`🔔 ذكّرنا ${peopleWord(r.sent)}`, `🔔 Reminded ${peopleWord(r.sent)}`));
    } catch (e) {
      toast(e.message, true);
    }
  });
  on("#go-bill", () => $("#bill")?.scrollIntoView({ behavior: "smooth", block: "start" }));
  on("#add-eater", () => eaterSheet(o));
  view.querySelectorAll("[data-unshare]").forEach((b) => (b.onclick = () => {
    const [lid, user_id] = b.dataset.unshare.split(":").map(Number);
    act(() => api(`/lines/${lid}/unshare`, { user_id }), tr("تم، شلناه من الصنف", "Done, taken off the dish"));
  }));
  on("#see-receipt", () => openSheet(`<p class="title">${tr("🧾 فاتورة المطعم", "🧾 The restaurant's bill")}</p><img class="receipt-img" data-av="${esc(o.receipt)}" alt="">`));
  on("#scan", () => $("#scanfile").click());
  const scan = $("#scanfile");
  if (scan) scan.onchange = () => {
    const f = scan.files[0];
    scan.value = "";  // the same photo picked again still reads it again
    if (f) scanReceipt(o, f);
  };
  on("#confirm-shared", () => act(() => api(`/orders/${o.id}/confirm`, {}), tr("✅ تم تأكيد طلبك", "✅ Your order is confirmed"), "success"));
  on("#sumbtn", () => openSheet(summaryCard(o, true), wireSummary.bind(null, o)));
  wireSummary(o, view);
  wireDelivery(o);
  on("#close", () => confirmSheet(tr("إغلاق الطلب الآن؟ لن يستطيع أحد الإضافة بعدها.", "Lock the order now? No one will be able to add anything after this."), tr("🔒 نعم، أغلق", "🔒 Yes, lock it"), () => act(() => api(`/orders/${o.id}/close`, {}), tr("🔒 تم الإغلاق", "🔒 Order locked")), false));
  on("#cancel", () => confirmSheet(tr("إلغاء الطلب كاملاً؟ لن يُحسب على أحد شيء.", "Cancel the whole order? No one will be charged anything."), tr("⚠️ نعم، ألغِ الطلب", "⚠️ Yes, cancel the order"), () => act(() => api(`/orders/${o.id}/cancel`, {}), tr("تم الإلغاء", "Order cancelled"), "soft")));
  on("#fin", () => confirmSheet(tr("اعتماد الفاتورة؟ سيُحسب نصيب كل شخص ويصبح ديناً لك.", "Approve the bill? Everyone's share will be worked out and they'll owe it to you."), tr("✅ نعم، اعتمد", "✅ Yes, approve"), () => act(() => api(`/orders/${o.id}/finalize`, {}), tr("✅ تم الاعتماد", "✅ Bill approved")), false));
  on("#savetotal", () => {
    const v = toHalalas($("#btotal").value);
    if (!v) return toast(tr("اكتب المبلغ رقماً", "Enter the amount as a number"), true);
    act(() => api(`/orders/${o.id}/fees`, { total: amount(v) }), tr("تم الحفظ", "Saved"));
  });
  on("#savefees", () => {
    const d = toHalalas($("#fdel").value), s = toHalalas($("#fsrv").value);
    if (d === null || s === null) return toast(tr("اكتب أرقاماً فقط (0 = مجاني)", "Numbers only (0 = free)"), true);
    act(() => api(`/orders/${o.id}/fees`, { delivery: amount(d), service: amount(s) }), tr("تم الحفظ", "Saved"));
  });
  const mq = $("#mq");
  if (mq) mq.oninput = () => {
    const q = mq.value.trim().toLowerCase();  // English names: "pizza" finds "Pizza"
    view.querySelectorAll(".dish[data-item]").forEach((el) => (el.hidden = !el.dataset.name.toLowerCase().includes(q)));
    view.querySelectorAll("#secs, .sec-title").forEach((el) => (el.hidden = !!q));
  };
  view.querySelectorAll(".dish[data-item]").forEach((el) => (el.onclick = () => {
    if (o.shared) {
      const picked = mine[0]?.item === el.dataset.name;
      haptic();
      return act(() => api(`/orders/${o.id}/pick`, { item_id: picked ? null : +el.dataset.item }), picked ? tr("لن تُحسب معنا", "You're out of this one") : tr("✅ تم تسجيلك", "✅ You're in"));
    }
    itemSheet(o, items.find((it) => it.id === +el.dataset.item), emo);
  }));
  view.querySelectorAll("[data-pick]").forEach((b) => (b.onclick = () => act(() => api(`/orders/${o.id}/pick`, { item_id: null }), tr("لن تُحسب معنا", "You're out of this one"))));
  view.querySelectorAll("[data-toggle]").forEach((b) => (b.onclick = () => act(() => api(`/bill-lines/${b.dataset.toggle}`, { toggle: true }))));
  view.querySelectorAll("[data-edit-l]").forEach((b) => (b.onclick = () => lineEditSheet(o, o.lines.find((l) => l.id === +b.dataset.editL))));
  view.querySelectorAll("[data-price]").forEach((inp) => (inp.onchange = () => {
    const v = toHalalas(inp.value);
    if (v === null) return toast(tr("اكتب رقماً فقط", "Numbers only"), true);
    act(() => api(`/bill-lines/${inp.dataset.price}`, { price: amount(v) }), tr("تم تعديل السعر", "Price updated"));
  }));
}

// ---------- the bill's photo ----------

/** Send the bill's photo to be read, then show what was found to check before anything changes. */
async function scanReceipt(o, file) {
  openSheet(`<div class="empty" style="padding:36px 0"><span class="emoji spin-soft">🧾</span><b>${tr("نقرأ الفاتورة…", "Reading the bill…")}</b>
    <div class="small muted">${tr("ثواني ونطابقها مع طلبات الكل", "A few seconds to match it to everyone's orders")}</div></div>`);
  try {
    const image = await shrinkImage(file, 3000);
    const r = await api(`/orders/${o.id}/receipt`, { image });
    receiptSheet(o, r);
  } catch (e) {
    closeSheet();
    toast(e.message, true);
  }
}

/** What the bill says next to what the app has: each dish's price from the bill (changeable), the fees, and
    the total. When the bill's total is still different (a discount, a fee not read), the difference is spread
    over the dishes by their price, so the app's total comes out exactly the bill's. */
function receiptSheet(o, r) {
  const items = r.items, used = new Set(r.groups.flatMap((g) => g.match));
  const extra = items.filter((it) => !used.has(it.i));
  const itemText = (it) => `${it.qty ? `${it.qty}× ` : ""}${it.name} · ${amount(it.price)}`;
  const fee = (v, now) => amount(v ?? now);
  openSheet(`<p class="title">${tr("🧾 مطابقة الفاتورة", "🧾 Match the bill")}</p>
    <p class="muted small" style="margin-top:-6px">${tr("راجع الأسعار اللي قريناها، وعدّل أي شي قبل التطبيق", "Check the prices we read and fix anything before applying")}</p>
    <details class="rc-photo"><summary>${tr("📄 عرض صورة الفاتورة", "📄 Show the bill's photo")}</summary><img class="receipt-img" data-av="${esc(r.receipt)}" alt=""></details>
    <div class="rc-list">${r.groups.map((g, n) => `<div class="rc-g ${g.match.length ? (g.sure ? "ok" : "guess") : "miss"}" data-g="${n}">
      <div class="row between"><b>${g.qty}× ${esc(g.item)}${g.variant ? ` <span class="muted">(${esc(g.variant)})</span>` : ""}</b>
        <span class="rc-tag">${g.match.length ? (g.sure ? "✅" : tr("🤔 تأكد", "🤔 Check")) : tr("⚠️ ما لقيناه", "⚠️ Not found")}</span></div>
      <div class="small muted">${g.lines.map((l) => `${esc(l.user.name)}${l.qty > 1 ? ` ×${l.qty}` : ""}`).join("، ")}</div>
      <div class="row" style="gap:8px;margin-top:8px">
        <select class="input grow rc-sel" data-g="${n}"><option value="">${tr("— مو موجود في الفاتورة —", "— Not on the bill —")}</option>
          ${g.match.length > 1 ? `<option value="m" selected>${esc(g.match.map((i) => itemText(items[i])).join(" + "))}</option>` : ""}
          ${items.map((it) => `<option value="${it.i}" ${g.match.length === 1 && g.match[0] === it.i ? "selected" : ""}>${esc(itemText(it))}</option>`).join("")}</select>
        <input class="input num rc-price" data-g="${n}" inputmode="decimal" style="width:86px" value="${amount(g.suggest ?? g.unit)}" aria-label="${tr("سعر الحبة", "Unit price")}">
      </div>
      <div class="small rc-was" data-g="${n}"></div>
    </div>`).join("")}</div>
    ${extra.length ? `<div class="banner warn" style="margin-top:12px">⚠️ <span class="grow">${tr("في الفاتورة وما لقيناه في الطلب:", "On the bill but not in the order:")} ${extra.map((it) => esc(itemText(it))).join("، ")}</span></div>` : ""}
    <div class="row" style="gap:8px;margin-top:14px">
      <div class="grow"><label class="field">${tr("🚚 التوصيل", "🚚 Delivery")}</label><input class="input num" id="rc-del" inputmode="decimal" value="${fee(r.delivery, r.now.delivery)}"></div>
      <div class="grow"><label class="field">${tr("🛎 الخدمة", "🛎 Service")}</label><input class="input num" id="rc-srv" inputmode="decimal" value="${fee(r.service, r.now.service)}"></div>
    </div>
    ${r.discount ? `<div class="small muted" style="margin-top:6px">${tr(`🏷 خصم في الفاتورة: ${money(r.discount)}`, `🏷 Discount on the bill: ${money(r.discount)}`)}</div>` : ""}
    <div class="rc-total">
      <div class="row between"><span>${tr("إجمالي الفاتورة", "Bill total")}</span><input class="input num" id="rc-total" inputmode="decimal" style="width:110px" value="${r.total != null ? amount(r.total) : ""}" placeholder="${tr("اكتبه", "Enter it")}"></div>
      <div class="row between"><span>${tr("مجموع التطبيق", "App total")}</span><b id="rc-app"></b></div>
      <label class="row rc-spread" id="rc-spread-row"><input type="checkbox" id="rc-spread" checked><span class="grow small">${tr("وزّع الفرق (الخصم) على الأصناف بالتناسب", "Spread the difference (discount) over the dishes by price")}</span></label>
      <div id="rc-state" class="rc-state"></div>
    </div>
    <button class="btn ok block" id="rc-apply" style="margin-top:12px">${tr("✅ طبّق الأسعار", "✅ Apply the prices")}</button>`, (b) => {
    const $$ = (sel) => [...b.querySelectorAll(sel)];
    const val = (el) => toHalalas(el.value);
    let plan = null;
    const compute = () => {
      const units = r.groups.map((g, n) => val(b.querySelector(`.rc-price[data-g="${n}"]`)));
      const del = val($("#rc-del", b)), srv = val($("#rc-srv", b)), total = val($("#rc-total", b));
      const was = (us, note) => r.groups.forEach((g, n) => {
        const u = us && us[n], w = b.querySelector(`.rc-was[data-g="${n}"]`);
        w.innerHTML = u != null && u !== g.unit ? tr(`كان ${money(g.unit)} ← صار ${money(u)}${note ? " بعد الخصم" : ""}`, `Was ${money(g.unit)} → now ${money(u)}${note ? " after the discount" : ""}`) : "";
      });
      if (units.some((u) => u === null) || del === null || srv === null) {
        was(null);
        plan = null;
        $("#rc-app", b).textContent = "—";
        $("#rc-state", b).innerHTML = `<span class="bad">${tr("اكتب الأسعار أرقاماً", "Prices must be numbers")}</span>`;
        return;
      }
      const sum = (us) => r.groups.reduce((t, g, n) => t + us[n] * g.qty, 0);
      let us = units, d = del, s = srv;
      const diff = total ? total - (sum(units) + del + srv) : 0;
      const spread = $("#rc-spread", b).checked && diff !== 0 && sum(units) > 0;
      $("#rc-spread-row", b).hidden = !total || diff === 0;
      if (spread) {
        const k = (sum(units) + diff) / sum(units);
        us = units.map((u) => Math.round(u * k));
        const left = total - (sum(us) + d + s);  // halalas lost to rounding go on the service fee
        if (s + left >= 0) s += left; else if (d + left >= 0) d += left;
      }
      const app = sum(us) + d + s;
      plan = { us, d, s, exact: !!total && app === total };
      was(us, spread && diff < 0);
      $("#rc-app", b).textContent = money(app);
      $("#rc-state", b).innerHTML = !total ? `<span class="warn-t">${tr("⚠️ اكتب إجمالي الفاتورة عشان نتأكد إنه مطابق", "⚠️ Enter the bill total so we can check it matches")}</span>`
        : app === total ? `<span class="ok-t">${tr("✅ مطابق للفاتورة بالضبط", "✅ Matches the bill exactly")}</span>`
        : `<span class="bad">${tr(`⚠️ فرق ${money(Math.abs(total - app))}`, `⚠️ Off by ${money(Math.abs(total - app))}`)}</span>`;
    };
    $$(".rc-sel").forEach((sel) => (sel.onchange = () => {
      const g = r.groups[+sel.dataset.g], inp = b.querySelector(`.rc-price[data-g="${sel.dataset.g}"]`);
      if (sel.value === "m") inp.value = amount(g.suggest);
      else if (sel.value !== "") {
        const it = items[+sel.value];
        inp.value = amount(Math.round(it.price / (it.read_qty || g.qty)));
      }
      compute();
    }));
    $$("input").forEach((el) => (el.oninput = el.onchange = compute));
    compute();
    $("#rc-apply", b).onclick = () => {
      if (!plan) return toast(tr("اكتب الأسعار أرقاماً", "Prices must be numbers"), true);
      const prices = {};
      r.groups.forEach((g, n) => g.lines.forEach((l) => (prices[l.id] = amount(plan.us[n]))));
      act(() => api(`/orders/${o.id}/receipt/apply`, { prices, delivery: amount(plan.d), service: amount(plan.s) }),
        tr("🧾 تم تعديل الأسعار حسب الفاتورة", "🧾 Prices set from the bill"), "success")
        .then((done) => done && plan.exact && celebrate(["🧾", "✅", "🎯"]));
    };
  });
}

function priceRange(it) {
  const ps = it.variants.map((v) => v.price);
  const lo = Math.min(...ps), hi = Math.max(...ps);
  return lo === hi ? money(lo) : tr(`من ${money(lo)}`, `from ${money(lo)}`);
}

function showCart(html, onClick) {
  const c = $("#cartbar");
  c.innerHTML = html;
  c.onclick = onClick;
  c.hidden = false;
  c.style.animation = S.cartShown ? "none" : "";
  S.cartShown = true;
  document.body.classList.add("has-cart");
  drawDock();
}
function hideCart() {
  $("#cartbar").hidden = true;
  S.cartShown = false;
  document.body.classList.remove("has-cart");
  drawDock();
}

// ---------- celebrations ----------

/** A burst of confetti (and a few emoji) falling over the app, for the good moments. */
function celebrate(emoji = ["🎉"]) {
  haptic();
  if (reduced()) return;
  const box = document.createElement("div");
  box.className = "confetti";
  const colors = ["#FF5A1F", "#FF8A00", "#FFC20E", "#12A150", "#3B82F6", "#E5383B"];
  for (let i = 0; i < 46; i++) {
    const p = document.createElement("i"), em = i < 9;
    if (em) p.textContent = emoji[i % emoji.length];
    else p.style.background = colors[i % colors.length];
    p.className = em ? "em" : "";
    box.append(p);
    const x0 = 50 + (Math.random() - 0.5) * 30, dx = (Math.random() - 0.5) * 70, up = 18 + Math.random() * 22;
    const turn = (Math.random() - 0.5) * 900, t = 1500 + Math.random() * 1100;
    p.style.left = `${x0}vw`;
    p.animate([{ transform: "translate(0, 0) rotate(0)", opacity: 1 },
      { transform: `translate(${dx * 0.4}vw, -${up}vh) rotate(${turn * 0.3}deg)`, opacity: 1, offset: 0.25 },
      { transform: `translate(${dx}vw, 70vh) rotate(${turn}deg)`, opacity: 0 }],
      { duration: t, delay: Math.random() * 180, easing: "cubic-bezier(.2,.7,.4,1)", fill: "both" });
  }
  document.body.append(box);
  setTimeout(() => box.remove(), 3000);
}

// ---------- the order bar ----------
// Like a delivery app: the latest order (open, closed, on the way, or arrived) sits in a bar above the tabs on
// every page, until 12 hours after it started. A finished one can be closed with ✕.

const dockOff = () => { try { return +localStorage.getItem("dockOff") || 0; } catch { return 0; } };

/** Where the order is: [step 1-4, class, title, line under it, what sits at the end]. */
function dockState(o) {
  const until = (ts, small) => `<span class="dock-time"><b data-until="${ts}">${left(ts)}</b><small>${small}</small></span>`;
  if (o.status === "open") return [1, "", tr("🟢 طلب جماعي مفتوح", "🟢 Group order open"),
    o.joined ? tr("طلبك فيه · تقدر تعدّله", "You're in · you can still change it") : tr("أضف طلبك قبل ما يقفل", "Add yours before it closes"),
    until(o.add_cutoff, tr("باقي", "left"))];
  if (o.ordered_at && !o.arrived_at) return [3, "road", tr("🛵 الأكل في الطريق", "🛵 Food on the way"),
    tr(`يوصل تقريباً ${clock(o.eta_at)}`, `Arrives around ${clock(o.eta_at)}`),
    `<span class="dock-time"><b data-eta="${o.eta_at}">${etaLeft(o.eta_at)}</b><small>${tr("للوصول", "to arrive")}</small></span>`];
  if (o.arrived_at && o.status === "finalized") return [4, "done", tr("✅ وصل الأكل", "✅ Food's here"),
    o.share != null ? tr(`بالعافية · نصيبك ${money(o.share)}`, `Enjoy · your share ${money(o.share)}`) : tr(`وصل الساعة ${clock(o.arrived_at)} · بالعافية`, `Arrived at ${clock(o.arrived_at)} · enjoy`), ""];
  if (o.arrived_at) return [4, "done", tr("🍽 وصل الأكل!", "🍽 The food's here!"), tr("المنظم يعتمد الفاتورة", "The organizer is confirming the bill"), ""];
  if (o.status === "finalized") return [4, "done", tr("✅ اكتمل الطلب", "✅ Order complete"),
    o.share != null ? tr(`نصيبك ${money(o.share)}`, `Your share ${money(o.share)}`) : tr("الفاتورة معتمدة", "The bill is confirmed"), ""];
  return [2, "locked", tr("🔒 الطلب مقفول", "🔒 Order closed"), tr("المنظم يطلب من المطعم", "The organizer is ordering"), ""];
}

function drawDock() {
  const d = $("#dock"), o = S.latest;
  const show = o && !S.cartShown && dockOff() !== o.id && S.page && S.page.path !== `/order/${o.id}`
    && ![pageNew, pageImport].includes(S.page.fn);
  d.hidden = !show;
  document.body.classList.toggle("has-dock", !!show);
  if (!show) return;
  const [step, cls, title, line, end] = dockState(o);
  d.className = cls;
  d.href = `#/order/${o.id}`;
  d.innerHTML = `${logoBox(o.restaurant, o.restaurant_id, "logo-sm")}
    <span class="grow"><span class="dock-k">${title}</span><b class="ellipsis">${esc(o.restaurant)}</b><small class="ellipsis">${line}</small></span>
    ${end || (step === 4 ? `<button class="dock-x" aria-label="${tr("إخفاء", "Hide")}">✕</button>` : "")}
    <span class="dock-steps">${[1, 2, 3, 4].map((i) => `<i class="${i <= step ? "on" : ""}"></i>`).join("")}</span>`;
  const x = d.querySelector(".dock-x");
  if (x) x.onclick = (e) => {
    e.preventDefault();
    e.stopPropagation();
    try { localStorage.setItem("dockOff", String(o.id)); } catch {}
    drawDock();
  };
}

/** The latest order, fetched again only when something changed (api() answers from memory otherwise). */
async function refreshDock() {
  try { S.latest = await api("/latest"); } catch {}
  drawDock();
}

/** Throw the dish (its photo, else its emoji) from where it was picked into the cart bar: it arcs up and lands on
    the count, which pops, and the bar gives a little bounce. */
async function flyToCart(from, emoji, photo) {
  const bar = $("#cartbar");
  if (reduced() || !from) return;
  for (let i = 0; i < 8 && bar.hidden; i++) await new Promise((ok) => setTimeout(ok, 50));  // the first dish: its bar is still coming
  if (bar.hidden) return;
  const n = $(".n", bar), to = (n || bar).getBoundingClientRect();
  const el = document.createElement("div");
  el.className = "fly" + (photo ? " pic" : "");
  if (photo) el.innerHTML = `<img src="${photo}" alt="">`;
  else el.textContent = emoji;
  const x0 = from.left + from.width / 2 - 24, y0 = from.top + from.height / 2 - 24;
  el.style.left = `${x0}px`;
  el.style.top = `${y0}px`;
  document.body.appendChild(el);
  const dx = to.left + to.width / 2 - 24 - x0, dy = to.top + to.height / 2 - 24 - y0, lift = Math.min(160, Math.abs(dy) * 0.5 + 60);
  // points along a curve that rises first and drops onto the count, shrinking and spinning a little on the way
  const frames = Array.from({ length: 11 }, (_, k) => {
    const t = k / 10, x = dx * t, y = dy * t * t - lift * 4 * t * (1 - t) * 0.6;
    return { transform: `translate(${x}px,${y}px) scale(${1.6 - 1.25 * t}) rotate(${t * (EN ? 20 : -20)}deg)`, opacity: t > 0.92 ? 0.6 : 1 };
  });
  el.animate(frames, { duration: 700, easing: "cubic-bezier(.45,0,.55,1)" }).onfinish = () => {
    el.remove();
    n?.animate([{ transform: "scale(1)" }, { transform: "scale(1.45)" }, { transform: "scale(.9)" }, { transform: "scale(1)" }], { duration: 420, easing: "ease-out" });
    bar.animate([{ transform: "translateY(0) scale(1)" }, { transform: "translateY(3px) scale(1.04, .94)" }, { transform: "translateY(-2px) scale(.99, 1.02)" }, { transform: "none" }], { duration: 380, easing: "ease-out" });
    haptic(15);
  };
}

function cartSheet(o) {
  const mine = o.lines.filter((l) => l.user.id === S.me.id), withMe = o.lines.filter(sharesWithMe);
  if (!mine.length && !withMe.length) return closeSheet();
  const total = [...mine, ...withMe].reduce((n, l) => n + partOf(l, S.me.id), 0);
  const who = (l) => (l.with || []).map((w) => `<span class="pchip-sm ${w.status}">${w.status === "accepted" ? "✅" : "⏳"} ${esc(firstName(w.user))}<button data-unshare="${l.id}:${w.user.id}" aria-label="${tr("شيل", "Remove")}">✕</button></span>`).join("");
  openSheet(`<div class="row between"><p class="title">${tr("🛒 سلتي", "🛒 My cart")}</p><span class="muted small">${esc(o.restaurant)}</span></div>
    <div class="list" style="margin-top:8px">${mine.map((l) => `<div class="line list-item">
      <span class="grow"><b>${esc(itemLabel(l))}</b>${bowlParts(l)}<button class="note-edit" data-note-l="${l.id}">${l.note ? `📝 ${esc(l.note)} ✏️` : tr("📝 أضف ملاحظة", "📝 Add a note")}</button>
        <div class="share-row">${who(l)}<button class="note-edit" data-share="${l.id}">👥 ${l.with?.length ? tr("أضف", "Add") : tr("حد ياكل معك؟", "Sharing with someone?")}</button></div>
        <div class="small price" style="margin-top:2px">${sharers(l).length ? tr(`نصيبك ${money(partOf(l, S.me.id))} <span class="muted">من ${money(l.price * l.qty)}</span>`, `Your share ${money(partOf(l, S.me.id))} <span class="muted">of ${money(l.price * l.qty)}</span>`) : money(l.price * l.qty)}</div></span>
      ${l.bowl ? `<span class="stepper"><button data-qty="${l.id}:0" aria-label="${tr("شيل", "Remove")}">🗑</button><a class="bowl-edit" href="#/bowl/${o.id}/${l.id}" aria-label="${tr("عدّل", "Edit")}">✏️</a></span>`
        : `<span class="stepper"><button data-qty="${l.id}:${l.qty - 1}" aria-label="${tr("أنقص", "Decrease")}">${l.qty > 1 ? "−" : "🗑"}</button><b>${l.qty}</b><button data-qty="${l.id}:${l.qty + 1}" aria-label="${tr("زد", "Increase")}">+</button></span>`}
    </div>`).join("")}</div>
    ${withMe.length ? `<div class="po-h">${tr("🤝 تتقاسمها مع غيرك", "🤝 Shared with others")}</div><div class="list">${withMe.map((l) => `<div class="line list-item">
      <span class="grow"><b>${l.qty > 1 ? `${l.qty}× ` : ""}${esc(itemLabel(l))}</b><div class="small muted">${tr(`طلب ${esc(l.user.name)}`, `${esc(l.user.name)}'s order`)}${sharers(l).length > 1 ? tr(` · معكم ${sharers(l).filter((w) => w.user.id !== S.me.id).map((w) => esc(firstName(w.user))).join("، ")}`, ` · also with ${sharers(l).filter((w) => w.user.id !== S.me.id).map((w) => esc(firstName(w.user))).join(", ")}`) : ""}</div>
        <div class="small price">${tr(`نصيبك ${money(partOf(l, S.me.id))} <span class="muted">من ${money(l.price * l.qty)}</span>`, `Your share ${money(partOf(l, S.me.id))} <span class="muted">of ${money(l.price * l.qty)}</span>`)}</div></span>
      <button class="btn sm ghost" data-unshare="${l.id}:${S.me.id}">${tr("طلّعني", "Leave")}</button></div>`).join("")}</div>` : ""}
    <div class="divider"></div>
    <div class="row between"><span>${tr("مجموع أصنافي", "My items total")}</span><b class="price">${money(total)}</b></div>
    ${o.delivery_fee || o.service_fee ? `<div class="hint">${tr("+ نصيبك من التوصيل والخدمة يُحسب عند اعتماد الفاتورة", "+ your share of delivery and service is added when the bill is approved")}</div>` : ""}
    ${(o.confirmed || []).includes(S.me.id)
      ? `<div class="banner ok-banner" style="margin-top:12px">✅ <span class="grow">${tr("طلبك مؤكد مع الفريق. لو عدّلت شي لازم تأكد من جديد.", "Your order is confirmed. If you change anything, you'll need to confirm again.")}</span></div>`
      : `<button class="btn ok block" id="confirm" style="margin-top:12px">${tr(`✅ أكّد طلبي (${money(total)})`, `✅ Confirm my order (${money(total)})`)}</button>
         <div class="hint">${tr("⚠️ اللي ما يأكد طلبه ما ينحسب لما تقفل الإضافة", "⚠️ Unconfirmed orders don't count once the order is locked")}</div>`}
    <div class="btns"><button class="btn ghost" id="more">${tr("➕ أضف المزيد", "➕ Add more")}</button><button class="btn ghost" id="leave">${tr("🚪 انسحاب", "🚪 Leave order")}</button></div>`, (b) => {
    $("#more", b).onclick = () => { closeSheet(); if (buildersOf(o).length === 1) location.hash = `#/bowl/${o.id}`; };
    b.querySelectorAll(".bowl-edit").forEach((x) => x.addEventListener("click", closeSheet));
    const cf = $("#confirm", b);
    if (cf) cf.onclick = () => confirmSheet(`<div style="text-align:start"><div style="margin-bottom:8px">${tr(`تأكيد طلبك من ${esc(o.restaurant)}:`, `Confirm your order from ${esc(o.restaurant)}:`)}</div>
        ${[...mine, ...withMe].map((l) => `<div class="small" style="font-weight:500">• ${l.qty}× ${esc(itemLabel(l))}${l.note ? ` <span class="muted">(${esc(l.note)})</span>` : ""}${
          l.user.id !== S.me.id ? ` <span class="muted">🤝 ${tr("مع", "with")} ${esc(firstName(l.user))}</span>` : sharers(l).length ? ` <span class="muted">👥 ${tr(`مع ${sharers(l).map((w) => esc(firstName(w.user))).join("، ")}`, `with ${sharers(l).map((w) => esc(firstName(w.user))).join(", ")}`)}</span>` : ""}</div>`).join("")}
        <div style="margin-top:8px">${tr("المجموع:", "Total:")} <b>${money(total)}</b> <span class="small muted">${tr("+ نصيبك من التوصيل", "+ your share of delivery")}</span></div></div>`,
      tr("✅ تمام، أكّد", "✅ Yes, confirm"), () => act(() => api(`/orders/${o.id}/confirm`, {}), tr("✅ تم تأكيد طلبك مع الفريق", "✅ Your order is confirmed"), "success"), false);
    b.querySelectorAll("[data-note-l]").forEach((x) => (x.onclick = () => noteSheet(o, mine.find((l) => l.id === +x.dataset.noteL), () => cartSheet(S.data.order))));
    b.querySelectorAll("[data-share]").forEach((x) => (x.onclick = () => shareSheet(o, mine.find((l) => l.id === +x.dataset.share))));
    b.querySelectorAll("[data-unshare]").forEach((x) => (x.onclick = async () => {
      const [lid, uid] = x.dataset.unshare.split(":").map(Number);
      try {
        await api(`/lines/${lid}/unshare`, { user_id: uid });
        sfx("soft");
        await render(true);
        cartSheet(S.data.order);
      } catch (e) {
        toast(e.message, true);
      }
    }));
    $("#leave", b).onclick = () => confirmSheet(tr("سحب كل طلباتك من هذا الطلب؟", "Remove all your items from this order?"), tr("🚪 نعم، انسحب", "🚪 Yes, leave"), () => act(() => api(`/orders/${o.id}/leave`, {}), tr("تم سحب طلبك", "You've left the order")));
    b.querySelectorAll("[data-qty]").forEach((btn) => (btn.onclick = async () => {
      const [lid, q] = btn.dataset.qty.split(":");
      haptic(8);
      try {
        await api(`/lines/${lid}`, { qty: +q });
        await render(true);
        cartSheet(S.data.order);
      } catch (e) {
        toast(e.message, true);
      }
    }));
  });
}

const NOTE_CHIPS = tr(["🌶 حار", "🧀 زيادة جبن", "🥫 صوص زيادة", "🧅 بدون بصل", "🥒 بدون مخلل", "🍅 بدون طماطم", "🧊 بدون ثلج"], ["🌶 Spicy", "🧀 Extra cheese", "🥫 Extra sauce", "🧅 No onion", "🥒 No pickles", "🍅 No tomato", "🧊 No ice"]);
const noteChips = () => `<div class="chips note-chips">${NOTE_CHIPS.map((c) => `<button type="button" class="chip" data-note="${c.slice(c.indexOf(" ") + 1)}">${c}</button>`).join("")}</div>`;
/** Tapping a chip adds its words to the note, or takes them out again. */
function wireNoteChips(root, input) {
  const sync = () => root.querySelectorAll("[data-note]").forEach((c) => c.classList.toggle("on", input.value.split(tr("، ", ", ")).includes(c.dataset.note)));
  root.querySelectorAll("[data-note]").forEach((c) => (c.onclick = () => {
    const parts = input.value.split(tr("،", ",")).map((s) => s.trim()).filter(Boolean);
    const i = parts.indexOf(c.dataset.note);
    if (i >= 0) parts.splice(i, 1); else parts.push(c.dataset.note);
    input.value = parts.join(tr("، ", ", "));
    haptic(6);
    sync();
  }));
  input.addEventListener("input", sync);
  sync();
}

/** Edit the note on my own line while the order is open. */
function noteSheet(o, l, after) {
  openSheet(`<p class="title">${tr(`📝 ملاحظاتك على ${esc(itemLabel(l))}`, `📝 Notes on ${esc(itemLabel(l))}`)}</p>
    ${noteChips()}<input class="input" id="nt" maxlength="200" placeholder="${tr("مثال: حار، زيادة جبن", "e.g. spicy, extra cheese")}" value="${esc(l.note)}">
    <div class="hint">${tr("المنظم يشوفها ويبلغ المطعم. لو الإضافة عليها فلوس، المنظم يعدّل سعرك.", "The organizer sees it and tells the restaurant. If an extra costs more, they'll adjust your price.")}</div>
    <div class="btns"><button class="btn" id="ok">${tr("حفظ", "Save")}</button><button class="btn ghost" id="no">${tr("رجوع", "Back")}</button></div>`, (b) => {
    wireNoteChips(b, $("#nt", b));
    $("#no", b).onclick = after || closeSheet;
    $("#ok", b).onclick = async () => {
      try {
        await api(`/lines/${l.id}`, { note: $("#nt", b).value });
        toast(tr("✅ تم حفظ الملاحظة", "✅ Note saved"));
        await render(true);
        after ? after() : closeSheet();
      } catch (e) {
        toast(e.message, true);
      }
    };
  });
}

/** The organizer fixes one person's line: price per piece (extras) and the note. */
function lineEditSheet(o, l) {
  openSheet(`<div class="row">${ava(l.user)}<span class="grow"><p class="title" style="margin:0">${tr(`✏️ طلب ${esc(l.user.name)}`, `✏️ ${esc(l.user.name)}'s order`)}</p>
      <div class="small muted">${l.qty}× ${esc(itemLabel(l))}</div>${bowlParts(l)}</span></div>
    ${l.note ? `<div class="banner" style="margin-top:12px">📝 <span class="grow">${esc(l.note)}</span></div>` : ""}
    <label class="field">${tr("سعر الحبة", "Unit price")}</label>
    <div class="row" style="gap:8px"><input class="input num grow" id="lp" inputmode="decimal" value="${amount(l.price)}">
      ${[1, 2, 3, 5].map((n) => `<button class="btn sm soft" data-add="${n * 100}">+${n}</button>`).join("")}</div>
    <div class="hint" id="lpt"></div>
    <label class="field">${tr("الملاحظة", "Note")}</label><input class="input" id="ln" maxlength="200" value="${esc(l.note)}" placeholder="${tr("مثال: زيادة جبن +2", "e.g. extra cheese +2")}">
    <div class="btns"><button class="btn" id="ok">${tr("حفظ", "Save")}</button><button class="btn ghost" id="no">${tr("رجوع", "Back")}</button></div>`, (b) => {
    const inp = $("#lp", b);
    const upd = () => { const v = toHalalas(inp.value); $("#lpt", b).textContent = v !== null ? `${tr(`الإجمالي على ${l.user.name.split(" ")[0]}: ${money(v * l.qty)}`, `${l.user.name.split(" ")[0]}'s total: ${money(v * l.qty)}`)}${v !== l.price ? tr(` (كان ${money(l.price * l.qty)})`, ` (was ${money(l.price * l.qty)})`) : ""}` : ""; };
    b.querySelectorAll("[data-add]").forEach((x) => (x.onclick = () => { inp.value = amount((toHalalas(inp.value) || 0) + +x.dataset.add); upd(); haptic(6); }));
    inp.oninput = upd;
    upd();
    $("#no", b).onclick = closeSheet;
    $("#ok", b).onclick = () => {
      const v = toHalalas(inp.value);
      if (v === null) return toast(tr("اكتب السعر رقماً", "Enter the price as a number"), true);
      act(() => api(`/bill-lines/${l.id}`, { price: amount(v), note: $("#ln", b).value }),
        v !== l.price && l.user.id !== S.me.id ? tr(`✅ تم، وصل ${l.user.name.split(" ")[0]} إشعار بالسعر الجديد`, `✅ Done — ${l.user.name.split(" ")[0]} was notified of the new price`) : tr("✅ تم الحفظ", "✅ Saved"));
    };
  });
}

function itemSheet(o, it, emo) {
  let qty = 1, variant = it && it.variants.length === 1 ? it.variants[0].id : null;
  const partners = [];
  const unit = () => (it ? (it.variants.find((v) => v.id === variant) || {}).price : toHalalas($("#cprice")?.value)) || 0;
  const icon = it ? dishEmoji(it.name, emo) : "✍️";
  openSheet(`${dishHero(it, emo, o.restaurant)}
    <div class="row between"><p class="title" style="font-size:22px">${it ? esc(it.name) : tr("صنف من خارج المنيو", "Item not on the menu")}</p>${it ? heart("i", it.id, "icon-btn") : ""}</div>
    ${it ? dishAbout(it) : ""}
    ${it ? (it.variants.length > 1 ? `<label class="field">${tr("اختر الحجم / النوع", "Choose a size / type")} <span class="pill gray">${tr("مطلوب", "Required")}</span></label>
        <div>${it.variants.map((v) => `<button class="radio ${v.id === variant ? "on" : ""}" data-v="${v.id}"><i></i><span class="grow">${esc(v.name || "—")}</span><span class="price">${money(v.price)}</span></button>`).join("")}</div>`
      : `<div class="price big" style="margin-top:4px">${money(it.variants[0].price)}</div>`)
      : `<label class="field">${tr("اسم الصنف", "Item name")}</label><input class="input" id="cname" placeholder="${tr("مثال: بطاطس كبير", "e.g. large fries")}">
         <label class="field">${tr("سعر الحبة", "Unit price")}</label><input class="input num" id="cprice" inputmode="decimal" placeholder="${tr("مثال: 9", "e.g. 9")}">
         <label class="check"><input type="checkbox" id="csave" checked><span>${tr(`احفظه في منيو ${esc(o.restaurant)} عشان يلقاه الكل`, `Save it to ${esc(o.restaurant)}'s menu so everyone can find it`)}</span></label>`}
    <label class="field">${tr("📝 ملاحظات وإضافات (اختياري)", "📝 Notes & extras (optional)")}</label>${noteChips()}<input class="input" id="note" maxlength="200" placeholder="${tr("مثال: حار، زيادة جبن، بدون بصل", "e.g. spicy, extra cheese, no onion")}">
    <div class="hint">${tr("المنظم يشوفها. لو الإضافة عليها فلوس، المنظم يعدّل سعرك.", "The organizer sees it. If an extra costs more, they'll adjust your price.")}</div>
    <label class="field">${tr("👥 حد بياكلها معك؟ (اختياري)", "👥 Sharing it with someone? (optional)")}</label>
    <div id="pp" class="chips"></div><select class="input" id="psel"><option value="">${tr("➕ اختر شخص من الفريق", "➕ Pick a teammate")}</option></select>
    <div class="hint" id="ph">${tr("يوصله إشعار يوافق، ولما يوافق السعر يتقسم بينكم.", "They'll get a notification to accept. Once they do, the price is split between you.")}</div>
    <div class="sheet-foot"><span class="stepper lg"><button id="minus" aria-label="${tr("أنقص", "Decrease")}">−</button><b id="qty">1</b><button id="plus" aria-label="${tr("زد", "Increase")}">+</button></span>
      <button class="btn grow" id="ok">${tr("أضف للسلة", "Add to cart")}<span id="tot"></span></button></div>`, (b) => {
    wireNoteChips(b, $("#note", b));
    const upd = () => {
      $("#qty", b).textContent = qty;
      const u = unit();
      $("#tot", b).textContent = u ? ` · ${money(u * qty)}` : "";
      $("#ph", b).textContent = partners.length && u
        ? tr(`لو وافقوا: يتقسم على ${partners.length + 1}، كل واحد ${money(Math.round((u * qty) / (partners.length + 1)))}`, `If they accept: split ${partners.length + 1} ways, ${money(Math.round((u * qty) / (partners.length + 1)))} each`)
        : tr("يوصله إشعار يوافق، ولما يوافق السعر يتقسم بينكم.", "They'll get a notification to accept. Once they do, the price is split between you.");
    };
    partnerField(b, partners, upd);
    b.querySelectorAll("[data-v]").forEach((el) => (el.onclick = () => {
      variant = +el.dataset.v;
      b.querySelectorAll("[data-v]").forEach((x) => x.classList.toggle("on", x === el));
      haptic(6);
      upd();
    }));
    const bump = () => $("#qty", b).animate([{ transform: "scale(1.35)" }, { transform: "scale(1)" }], { duration: 180 });
    $("#plus", b).onclick = () => { qty = Math.min(50, qty + 1); upd(); bump(); haptic(6); };
    $("#minus", b).onclick = () => { qty = Math.max(1, qty - 1); upd(); bump(); haptic(6); };
    const cp = $("#cprice", b);
    if (cp) cp.oninput = upd;
    upd();
    $("#ok", b).onclick = async () => {
      const note = $("#note", b).value, from = $("#hero-pic", b).getBoundingClientRect();
      let body;
      if (it) {
        if (!variant) return toast(tr("اختر الحجم / النوع", "Choose a size / type"), true);
        body = { variant_id: variant, qty, note, partners };
      } else {
        const name = $("#cname", b).value.trim(), price = toHalalas(cp.value);
        if (!name || !price) return toast(tr("اكتب اسم الصنف وسعره", "Enter the item name and price"), true);
        body = { custom_name: name, custom_price: amount(price), qty, note, save: $("#csave", b).checked, partners };
      }
      if (await act(() => api(`/orders/${o.id}/lines`, body), partners.length ? tr("✅ انضاف للسلة، ووصلت الدعوة 📨 — لا تنسى تأكد طلبك", "✅ Added to cart and invite sent 📨 — don't forget to confirm your order")
        : body.save ? tr("✅ انضاف للسلة وللمنيو — لا تنسى تأكد طلبك", "✅ Added to cart and the menu — don't forget to confirm your order") : tr("✅ انضاف للسلة — لا تنسى تأكد طلبك", "✅ Added to cart — don't forget to confirm your order"), "pop")) flyToCart(from, icon, it?.photo);
    };
  });
}

// ---------- new order ----------

async function pageNew(preset) {
  setTitle(tr("طلب جماعي جديد", "New group order"), true);
  const { restaurants } = await api("/restaurants");
  if (!restaurants.length) {
    view.innerHTML = `<div class="card empty"><span class="emoji">🏪</span>${tr("لا توجد مطاعم بعد", "No restaurants yet")}<div class="btns"><button class="btn" data-new-rest>${tr("أضف مطعماً", "Add a restaurant")}</button></div></div>`;
    return;
  }
  const pre = restaurants.find((r) => r.id === +preset);
  const f = { rid: pre ? pre.id : null, cut: { minutes: 30 }, close: { after: 0 } };
  view.innerHTML = `
    <div class="card">
      <label class="field" style="margin-top:0">🍽 ${tr("المطعم", "Restaurant")}</label>
      <div class="chips" id="rests">${restaurants.map((r) => `<button class="chip ${r.id === f.rid ? "on" : ""}" data-r="${r.id}" data-shared="${r.shared ? 1 : 0}">${restEmoji(r)} ${esc(r.name)}</button>`).join("")}</div>
    </div>
    <div class="card">
      <label class="field" style="margin-top:0">⏰ ${tr("آخر وقت لإضافة الطلبات", "Last call for adding items")}</label>
      <div class="chips" id="cut">${[15, 30, 45, 60, 90, 120].map((m) => `<button class="chip ${m === 30 ? "on" : ""}" data-m="${m}">${tr(`بعد ${m} د`, `In ${m} min`)}</button>`).join("")}
        <input class="input num" type="time" id="cutclock" style="width:130px;min-height:40px" aria-label="${tr("وقت محدد", "Specific time")}"></div>
      <label class="field">🔒 ${tr("متى يُغلق الطلب نهائياً؟", "When does the order close for good?")}</label>
      <div class="chips" id="close">${[[0, tr("مع وقت الإضافة", "At last call")], [10, tr("+10 د", "+10 min")], [15, tr("+15 د", "+15 min")], [30, tr("+30 د", "+30 min")]].map(([m, t]) => `<button class="chip ${m === 0 ? "on" : ""}" data-m="${m}">${t}</button>`).join("")}
        <input class="input num" type="time" id="closeclock" style="width:130px;min-height:40px" aria-label="${tr("وقت محدد", "Specific time")}"></div>
    </div>
    <div class="card" id="fees" ${pre && pre.shared ? "hidden" : ""}><div class="row" style="gap:8px">
      <div class="grow"><label class="field" style="margin-top:0">🚚 ${tr("التوصيل", "Delivery")}</label><input class="input num" id="del" inputmode="decimal" placeholder="${tr("0 = مجاني", "0 = free")}"></div>
      <div class="grow"><label class="field" style="margin-top:0">🛎 ${tr("الخدمة", "Service")}</label><input class="input num" id="srv" inputmode="decimal" placeholder="${tr("0 = مجانية", "0 = free")}"></div>
    </div><div class="hint">${tr("تقدر تعدّل الرسوم لاحقاً من الفاتورة", "You can change the fees later from the bill")}</div></div>
    <button class="btn block" id="go" style="margin-top:8px">🍽 ${tr("افتح الطلب للفريق", "Open the order to the team")}</button>`;
  const pickIn = (box, cb) => box.querySelectorAll(".chip").forEach((c) => (c.onclick = () => {
    box.querySelectorAll(".chip").forEach((x) => x.classList.toggle("on", x === c));
    cb(c);
  }));
  pickIn($("#rests"), (c) => {
    f.rid = +c.dataset.r;
    $("#fees").hidden = c.dataset.shared === "1";
  });
  pickIn($("#cut"), (c) => { f.cut = { minutes: +c.dataset.m }; $("#cutclock").value = ""; });
  pickIn($("#close"), (c) => { f.close = { after: +c.dataset.m }; $("#closeclock").value = ""; });
  $("#cutclock").onchange = (e) => { if (e.target.value) { f.cut = { clock: e.target.value }; $("#cut").querySelectorAll(".chip").forEach((x) => x.classList.remove("on")); } };
  $("#closeclock").onchange = (e) => { if (e.target.value) { f.close = { clock: e.target.value }; $("#close").querySelectorAll(".chip").forEach((x) => x.classList.remove("on")); } };
  $("#go").onclick = async () => {
    if (!f.rid) return toast(tr("اختر المطعم", "Pick a restaurant"), true);
    const del = toHalalas($("#del").value || "0"), srv = toHalalas($("#srv").value || "0");
    if (del === null || srv === null) return toast(tr("اكتب الرسوم أرقاماً فقط", "Fees must be numbers only"), true);
    $("#go").disabled = true;
    try {
      const { id } = await api("/orders", { restaurant_id: f.rid, cutoff: f.cut, close: f.close, delivery: amount(del), service: amount(srv) });
      toast(tr("✅ فُتح الطلب", "✅ Order is open"));
      location.hash = `#/order/${id}`;
    } catch (e) {
      toast(e.message, true);
      $("#go").disabled = false;
    }
  };
}

// ---------- split a bill ----------

const isoDay = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Riyadh" });  // 2026-12-30
const longDay = new Intl.DateTimeFormat(tr("ar-SA-u-ca-gregory-nu-latn", "en-GB"), { timeZone: "Asia/Riyadh", weekday: "long", day: "numeric", month: "long" });
const dayOf = (iso) => longDay.format(new Date(`${iso}T12:00:00+03:00`));
const dayParts = (iso) => {
  const d = new Date(`${iso}T12:00:00+03:00`);
  const f = (o) => new Intl.DateTimeFormat(tr("ar-SA-u-ca-gregory-nu-latn", "en-GB"), { timeZone: "Asia/Riyadh", ...o }).format(d);
  return { wd: f({ weekday: "short" }), n: f({ day: "numeric" }), m: f({ month: "short" }) };
};

/** A bill paid outside the app (by phone, at the restaurant) split in it: each share lands on the balance like an
 *  app order, owed to whoever paid. A new one starts with me in it, since whoever records it usually ate too. */
async function pageSplit(oid) {
  setTitle(oid ? tr("تعديل القطة", "Edit the split") : tr("تقسيم قطة", "Split a bill"), true);
  const [team, { restaurants }, o] = await Promise.all([
    S.data.team || api("/team").then((t) => (S.data.team = t)).catch(() => []),
    api("/restaurants"), oid ? api(`/orders/${oid}`) : null]);
  // deleted, paid towards since, or not a split at all (Back after deleting it, an old link): show it instead
  if (o && (o.kind !== "split" || !o.can_edit)) return location.replace(`#/order/${oid}`);
  // most bills get recorded the same day or soon after: the last four days are one tap, anything older opens the
  // phone's own date picker (the server takes up to a year back)
  const recent = [0, 1, 2, 3].map((i) => isoDay.format(new Date(Date.now() - i * 864e5)));
  const today = recent[0], oldest = isoDay.format(new Date(Date.now() - 365 * 864e5));
  const f = o ? {
    name: o.restaurant, date: o.meal_on, payer: o.creator.id, mode: o.mode,
    people: o.shares.map((s) => ({ id: s.user.id, amount: o.mode === "each" ? amount(s.items) : "" })),
    total: o.bill_total ? amount(o.bill_total) : "", del: o.delivery_fee ? amount(o.delivery_fee) : "", srv: o.service_fee ? amount(o.service_fee) : "",
  } : { name: "", date: today, payer: S.me.id, mode: "each", people: [{ id: S.me.id, amount: "" }], total: "", del: "", srv: "" };
  const who = (id) => team.find((t) => t.id === id) || { id, name: "?" };
  const label = (id) => (id === S.me.id ? tr("أنا", "Me") : esc(who(id).name));
  view.innerHTML = `<div class="split-page">
    <div class="card">
      <label class="field" style="margin-top:0">🍽 ${tr("المطعم", "Restaurant")}</label>
      <input class="input" id="sp-rest" list="sp-rests" autocomplete="off" value="${esc(f.name)}" placeholder="${tr("اختر من القائمة أو اكتب اسمه", "Pick one or type its name")}">
      <datalist id="sp-rests">${restaurants.map((r) => `<option value="${esc(r.name)}"></option>`).join("")}</datalist>
      <label class="field">📅 ${tr("متى أكلتوا؟", "When did you eat?")}</label>
      <div class="sp-days">${recent.map((iso) => `<button type="button" class="sp-day" data-day="${iso}"><span class="sp-day-in"></span></button>`).join("")}
        <label class="sp-day more" id="sp-more"><span class="sp-day-in"></span>
          <input type="date" id="sp-date" min="${oldest}" max="${today}" aria-label="${tr("اختر يوم أقدم", "Pick an earlier day")}"></label></div>
      <label class="field">💳 ${tr("مين دفع للمطعم؟", "Who paid the restaurant?")}</label>
      <select class="input" id="sp-payer">${team.map((p) => `<option value="${p.id}" ${p.id === f.payer ? "selected" : ""}>${label(p.id)}</option>`).join("")}</select>
      <div class="hint">${tr("الفلوس ترجع له، ونصيبه هو ما ينحسب عليه دين.", "The money goes back to them; their own share is no debt.")}</div>
    </div>
    <div class="card">
      <b>👥 ${tr("مين أكل؟", "Who ate?")}</b>
      <div class="seg sp-mode" id="sp-mode"><button type="button" data-mode="each">${tr("كل واحد مبلغه", "Each their own amount")}</button><button type="button" data-mode="equal">${tr("بالتساوي", "Equally")}</button></div>
      <div id="sp-totalbox" hidden><label class="field">${tr("إجمالي الأكل (بدون التوصيل والخدمة)", "Food total (without delivery and service)")}</label>
        <input class="input num" id="sp-total" inputmode="decimal" value="${esc(f.total)}" placeholder="${tr("مثال: 120", "e.g. 120")}"></div>
      <div class="list" id="sp-people"></div>
      <button type="button" class="btn soft block" id="sp-add" style="margin-top:8px">➕ ${tr("أضف شخص", "Add someone")}</button>
    </div>
    <div class="card"><div class="row" style="gap:8px">
      <div class="grow"><label class="field" style="margin-top:0">🚚 ${tr("التوصيل", "Delivery")}</label><input class="input num" id="sp-del" inputmode="decimal" value="${esc(f.del)}" placeholder="0"></div>
      <div class="grow"><label class="field" style="margin-top:0">🛎 ${tr("الخدمة", "Service")}</label><input class="input num" id="sp-srv" inputmode="decimal" value="${esc(f.srv)}" placeholder="0"></div>
    </div><div class="hint">${tr("يتقسمون بالتساوي على اللي أكلوا.", "Split equally between everyone who ate.")}</div></div>
    <label class="receipt-cta"><span class="big-emo">📷</span><span class="grow"><b id="sp-photo-t">${o && o.receipt ? tr("غيّر صورة الفاتورة", "Change the bill's photo") : tr("صورة الفاتورة (اختياري)", "The bill's photo (optional)")}</b>
      <small class="muted">${tr("تظهر للكل عشان يتأكدون", "Everyone can see it to check")}</small></span><input type="file" accept="image/*" id="sp-photo" hidden></label>
  </div>`;

  const sum = () => {
    const fees = (toHalalas(f.del || "0") || 0) + (toHalalas(f.srv || "0") || 0);
    const food = f.mode === "equal" ? toHalalas(f.total || "0") || 0 : f.people.reduce((n, p) => n + (toHalalas(p.amount || "0") || 0), 0);
    return food + fees;
  };
  const bar = () => showCart(`<span class="n">🧾</span><span class="grow">${oid ? tr("احفظ التعديل", "Save changes") : tr("سجّل القطة", "Record the split")}</span><b>${money(sum())}</b>`, submit);
  const each = () => f.people.length ? Math.round(sum() / f.people.length) : 0;
  const people = () => {
    $("#sp-people").innerHTML = f.people.map((p, i) => `<div class="line list-item">${ava(who(p.id))}
      <span class="grow">${label(p.id)}${p.id === f.payer ? ` <span class="pill gray">${tr("💳 دفع", "💳 Paid")}</span>` : ""}</span>
      ${f.mode === "each" ? `<input class="input num sp-amt" data-i="${i}" inputmode="decimal" placeholder="0" value="${esc(p.amount)}" style="width:92px" aria-label="${tr("المبلغ", "Amount")}">`
        : `<span class="muted small">≈ ${money(each())}</span>`}
      <button type="button" class="icon-btn" data-rm="${i}" aria-label="${tr("شيل", "Remove")}">${ic("x")}</button></div>`).join("")
      || `<div class="hint">${tr("أضف اللي أكلوا معك.", "Add the people who ate.")}</div>`;
    view.querySelectorAll(".sp-amt").forEach((el) => (el.oninput = () => { f.people[+el.dataset.i].amount = el.value; bar(); }));
    view.querySelectorAll("[data-rm]").forEach((b) => (b.onclick = () => { f.people.splice(+b.dataset.rm, 1); haptic(6); people(); bar(); }));
  };
  const mode = (m) => {
    f.mode = m;
    $("#sp-mode").querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.mode === m));
    $("#sp-totalbox").hidden = m !== "equal";
    people();
    bar();
  };
  const tile = (iso, top) => { const p = dayParts(iso); return `<small>${top || p.wd}</small><b>${p.n}</b><small>${p.m}</small>`; };
  // repaints in place: the date input stays in the page, or the phone's picker would close under the finger
  const days = () => {
    const older = !recent.includes(f.date);
    view.querySelectorAll("[data-day]").forEach((b, i) => {
      b.classList.toggle("on", b.dataset.day === f.date);
      b.firstChild.innerHTML = tile(b.dataset.day, [tr("اليوم", "Today"), tr("أمس", "Yesterday")][i]);
    });
    $("#sp-more").classList.toggle("on", older);
    $("#sp-more .sp-day-in").innerHTML = older ? tile(f.date) : `<span class="emo">📅</span><small>${tr("يوم أقدم", "Earlier")}</small>`;
    $("#sp-date").value = older ? f.date : "";
  };
  view.querySelectorAll("[data-day]").forEach((b) => (b.onclick = () => { f.date = b.dataset.day; haptic(6); days(); }));
  $("#sp-date").onchange = (e) => { if (e.target.value) { f.date = e.target.value; haptic(6); days(); } };
  // phones open the picker on a tap; a computer's mouse only opens it from the tiny calendar icon
  $("#sp-date").onclick = (e) => { if (matchMedia("(pointer: fine)").matches) try { e.target.showPicker(); } catch (_) { /* old browser */ } };
  $("#sp-mode").querySelectorAll("button").forEach((b) => (b.onclick = () => { mode(b.dataset.mode); haptic(6); }));
  $("#sp-payer").onchange = (e) => { f.payer = +e.target.value; people(); };
  $("#sp-total").oninput = (e) => { f.total = e.target.value; if (f.mode === "equal") people(); bar(); };
  $("#sp-del").oninput = (e) => { f.del = e.target.value; bar(); };
  $("#sp-srv").oninput = (e) => { f.srv = e.target.value; bar(); };
  $("#sp-photo").onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try {
      f.image = await shrinkImage(file);
      $("#sp-photo-t").textContent = tr("✅ أُضيفت صورة الفاتورة", "✅ The bill's photo is added");
    } catch (err) { toast(err.message, true); }
  };
  $("#sp-add").onclick = () => {
    const left = team.filter((p) => !f.people.some((x) => x.id === p.id));
    if (!left.length) return toast(tr("كل الفريق موجود", "Everyone is already in"));
    const picked = new Set();
    openSheet(`<p class="title">${tr("➕ مين أكل معكم؟", "➕ Who ate with you?")}</p>
      ${left.map((p) => `<button type="button" class="radio" data-u="${p.id}"><i></i>${ava(p)}<span class="grow">${label(p.id)}</span></button>`).join("")}
      <div class="sheet-foot"><button class="btn block" id="sp-pick">${tr("أضفهم", "Add them")}</button></div>`, (b) => {
      b.querySelectorAll("[data-u]").forEach((el) => (el.onclick = () => {
        const id = +el.dataset.u;
        picked.has(id) ? picked.delete(id) : picked.add(id);
        el.classList.toggle("on", picked.has(id));
        haptic(6);
      }));
      $("#sp-pick", b).onclick = () => {
        left.filter((p) => picked.has(p.id)).forEach((p) => f.people.push({ id: p.id, amount: "" }));
        closeSheet();
        people();
        bar();
      };
    });
  };
  let saving = false;
  async function submit() {
    if (saving) return;
    const typed = $("#sp-rest").value.trim();
    const listed = restaurants.find((r) => r.name.trim().toLowerCase() === typed.toLowerCase());
    const body = {
      restaurant_id: listed ? listed.id : o && typed === o.restaurant ? o.restaurant_id : null, restaurant_name: typed,
      date: f.date, payer_id: f.payer, mode: f.mode, total: f.total, delivery: f.del || "0", service: f.srv || "0",
      people: f.people.map((p) => ({ user_id: p.id, amount: p.amount })), image: f.image || null,
    };
    saving = true;
    try {
      const { id } = await api(oid ? `/splits/${oid}` : "/splits", body);
      toast(oid ? tr("✅ انحفظ التعديل", "✅ Changes saved") : tr("✅ انسجّلت القطة وانبعت لكل واحد نصيبه", "✅ Split recorded — everyone got their share"));
      location.hash = `#/order/${id}`;
    } catch (e) {
      toast(e.message, true);
    } finally {
      saving = false;
    }
  }
  days();
  mode(f.mode);
}

/** A split's own page: who paid, everyone's share and what is still unpaid, the bill's photo. */
function splitView(o) {
  setTitle(`${o.restaurant} · ${tr("قطة", "Split")}`, true, true);
  const gone = o.status === "deleted";
  let html = `${storeHero(o.restaurant, restEmoji(o), "", o.restaurant_id)}
    <div class="store-card ${logoOf(o.restaurant_id) ? "has-logo" : ""}">${storeLogo(o.restaurant, o.restaurant_id)}
      <h2 class="ellipsis">${esc(o.restaurant)}</h2>
      <div class="small muted" style="margin-top:4px">🧾 ${tr("قطة", "Split")} · ${dayOf(o.meal_on)}</div>
      <a class="row small muted" style="margin-top:6px;color:inherit" href="#/u/${o.creator.id}">${ava(o.creator)} <span>${tr("دفعها", "Paid by")} <b style="color:var(--text)">${o.creator.id === S.me.id ? tr("أنت", "you") : esc(o.creator.name)}</b></span></a>
      ${o.recorded_by.id !== o.creator.id ? `<div class="small muted" style="margin-top:4px">${tr(`سجّلها ${esc(o.recorded_by.name)}`, `Recorded by ${esc(o.recorded_by.name)}`)}</div>` : ""}
      ${gone ? `<div class="order-state off">${tr("🗑 انحذفت القطة، وما عاد على أحد منها شيء", "🗑 This split was deleted — nobody owes anything for it")}</div>` : ""}
      <div class="stats">
        ${gone ? "" : `<div><b>${o.shares.length}</b><small>${tr("أكلوا", "Ate")}</small></div>`}
        <div><b>${fee(o.delivery_fee)}</b><small>${tr("التوصيل", "Delivery")}</small></div>
        <div><b>${fee(o.service_fee)}</b><small>${tr("الخدمة", "Service")}</small></div>
      </div>
    </div>`;
  if (!gone) html += sharesCard(o);
  if (o.receipt) html += `<button class="card row tap receipt-row" id="see-receipt"><span class="road-ic">🧾</span><span class="grow"><b>${tr("فاتورة المطعم", "The restaurant's bill")}</b><div class="small muted">${tr("الصورة اللي انرفعت مع القطة", "The photo added with the split")}</div></span><span class="chev">‹</span></button>`;
  if (o.can_edit) html += `<div class="btns" style="margin-top:12px"><a class="btn soft" href="#/split/${o.id}">✏️ ${tr("عدّل", "Edit")}</a><button class="btn danger" id="sp-del">🗑 ${tr("احذف", "Delete")}</button></div>
    <div class="hint" style="text-align:center">${tr("تقدر تعدّلها أو تحذفها لين أحد يحوّل للّي دفع.", "You can change or delete it until someone pays whoever paid.")}</div>`;
  view.innerHTML = html;
  const see = $("#see-receipt");
  if (see) see.onclick = () => openSheet(`<p class="title">${tr("🧾 فاتورة المطعم", "🧾 The restaurant's bill")}</p><img class="receipt-img" data-av="${esc(o.receipt)}" alt="">`);
  const del = $("#sp-del");
  if (del) del.onclick = () => confirmSheet(tr("تحذف القطة؟ ما عاد ينحسب على أحد منها شيء، ويوصلهم إشعار.", "Delete the split? Nobody will owe anything for it, and they'll be told."),
    tr("🗑 احذفها", "🗑 Delete it"), async () => {
      try {
        await api(`/splits/${o.id}`, {}, "DELETE");
        closeSheet();
        toast(tr("🗑 انحذفت القطة", "🗑 Split deleted"));
        location.hash = "#/";
      } catch (e) { toast(e.message, true); }
    });
}

// ---------- vote ----------

const VOTE_STEPS = [
  ["type", tr("⏱ مدة التصويت على نوع الأكل", "⏱ How long to vote on the food type"), [5, 10, 15, 20, 30, 60], (m) => tr(`${m} د`, `${m} min`)],
  ["rest", tr("⏱ مدة التصويت على المطعم", "⏱ How long to vote on the restaurant"), [5, 10, 15, 20, 30, 60], (m) => tr(`${m} د`, `${m} min`)],
  ["add", tr("⏰ بعد فتح الطلب، كم دقيقة للإضافة؟", "⏰ Once the order opens, how long to add items?"), [15, 30, 45, 60, 90, 120], (m) => tr(`${m} د`, `${m} min`)],
  ["close", tr("🔒 الإغلاق بعد آخر وقت للإضافة", "🔒 Close after last call"), [0, 10, 15, 30], (m) => (m ? tr(`+${m} د`, `+${m} min`) : tr("مع وقت الإضافة", "At last call"))],
];

async function pageVote() {
  setTitle(tr("التصويت", "Vote"), true);
  const { vote: v, types } = await api("/vote");
  if (v) return drawVote(v);
  const single = types.length === 1;
  const f = { type: 10, rest: 10, add: 30, close: 0 };
  view.innerHTML = `<div class="card"><p class="title">🗳 ${tr("طلب جديد بالتصويت", "New order by vote")}</p>
    <p class="muted small">${tr("نصوّت على نوع الأكل، ثم على المطعم، ثم يُفتح الطلب تلقائياً. التعادل يعيد التصويت بين المتعادلين فقط.", "We vote on the food type, then the restaurant, then the order opens automatically. A tie means a re-vote between the tied options only.")}</p>
    ${VOTE_STEPS.filter(([k]) => !(single && k === "type")).map(([k, q, opts, lab]) => `<label class="field">${q}</label>
      <div class="chips" data-k="${k}">${opts.map((m) => `<button class="chip ${f[k] === m ? "on" : ""}" data-m="${m}">${lab(m)}</button>`).join("")}</div>`).join("")}
    <div class="muted small" style="margin-top:14px">${tr("الأنواع:", "Types:")} ${types.map(esc).join(tr("، ", ", "))}</div>
    <button class="btn block" id="go" style="margin-top:16px">🗳 ${tr("ابدأ التصويت", "Start the vote")}</button></div>`;
  view.querySelectorAll("[data-k]").forEach((box) => box.querySelectorAll(".chip").forEach((c) => (c.onclick = () => {
    f[box.dataset.k] = +c.dataset.m;
    box.querySelectorAll(".chip").forEach((x) => x.classList.toggle("on", x === c));
  })));
  $("#go").onclick = () => act(() => api("/vote", single ? { ...f, type: 0 } : f), tr("🗳 بدأ التصويت", "🗳 Vote started"));
}

function drawVote(v) {
  const total = v.options.reduce((n, o) => n + o.voters.length, 0);
  const max = Math.max(1, ...v.options.map((o) => o.voters.length));
  view.innerHTML = `<div class="card">
      <div class="row between"><p class="title">${v.status === "type" ? tr("ماذا نأكل اليوم؟", "What are we eating today?") : tr(`من أي مطعم؟ (${esc(v.category)})`, `Which restaurant? (${esc(v.category)})`)}</p><span class="pill">${tr(`باقي ${countdown(v.ends_at)}`, `${countdown(v.ends_at)} left`)}</span></div>
      ${v.runoff ? `<div class="banner" style="margin:10px 0 0">⚖️ ${tr("إعادة تصويت بين الخيارات المتعادلة", "Re-vote between the tied options")}</div>` : ""}
      <div class="meta"><span>👤 ${tr("المنظم:", "Organizer:")} <b>${esc(v.creator.name)}</b></span><span>⏰ ${tr("ينتهي", "Ends")} <b>${clock(v.ends_at)}</b></span><span>👥 ${tr(`${total} صوّتوا`, `${total} voted`)}</span></div>
    </div>
    ${v.options.map((o) => `<button class="option ${o.mine ? "mine" : ""}" data-i="${o.index}">
      <span class="bar" style="width:${(o.voters.length / max) * 100}%"></span>
      <span class="row between"><span class="row" style="gap:0"><span class="oe">${typeEmoji(o.label)}</span><b>${o.mine ? "✅ " : ""}${esc(o.label)}</b></span><span class="votes">${o.voters.length}</span></span>
      ${o.voters.length ? `<div class="small muted">${o.voters.map((u) => esc(u.name)).join(tr("، ", ", "))}</div>` : ""}
    </button>`).join("")}
    <p class="muted small" style="text-align:center">${tr("اضغط على اختيارك، ويمكنك تغييره قبل انتهاء الوقت", "Tap your pick, you can change it until time runs out")}</p>
    ${v.is_creator ? `<div class="section">${tr("للمنظم", "Organizer only")}</div><div class="btns"><button class="btn soft" id="end">⏭ ${tr("إنهاء التصويت الآن", "End the vote now")}</button><button class="btn danger" id="cancel">❌ ${tr("إلغاء", "Cancel")}</button></div>` : ""}`;
  view.querySelectorAll("[data-i]").forEach((b) => (b.onclick = () => act(() => api(`/vote/${v.id}/cast`, { round: v.round, index: +b.dataset.i }), tr("✅ تم تسجيل صوتك", "✅ Vote counted"))));
  const end = $("#end"), cancel = $("#cancel");
  if (end) end.onclick = () => confirmSheet(tr("إنهاء هذه الجولة الآن؟", "End this round now?"), tr("⏭ نعم، أنهِ", "⏭ Yes, end it"), () => act(async () => {
    await api(`/vote/${v.id}/end`, { round: v.round });
    const h = await api("/home");
    if (!h.vote && h.orders.length) location.hash = `#/order/${h.orders[h.orders.length - 1].id}`;
  }), false);
  if (cancel) cancel.onclick = () => confirmSheet(tr("إلغاء التصويت؟", "Cancel the vote?"), tr("⚠️ نعم، ألغِ", "⚠️ Yes, cancel"), () => act(() => api(`/vote/${v.id}/cancel`, {}), tr("تم الإلغاء", "Cancelled"), "soft"));
}

// ---------- money ----------

async function pageMoney() {
  setTitle(tr("حساباتي", "Balance"));
  const b = await api("/money");
  const pendingIn = b.pending.filter((p) => p.payee.id === S.me.id);
  const pendingOut = b.pending.filter((p) => p.payer.id === S.me.id);
  updateBadge(pendingIn.length);
  const first = (u) => esc(u.name.split(" ")[0]);
  const person = (x, side) => `<div class="debt ${side}">
      <a class="debt-who" href="#/u/${x.user.id}">${ava(x.user, false, "lg")}<span class="grow"><b>${esc(x.user.name)}</b>
        <small class="muted">${side === "owe" ? tr("تحوّل له", "You pay them") : x.reminded_at ? tr(`ذكّرته ${since(x.reminded_at)}`, `Reminded ${since(x.reminded_at)}`) : tr("ينتظر منه", "Owes you")}</small></span>
        <b class="debt-amt">${money(x.amount)}</b></a>
      ${x.payable < x.amount && x.payable > 0 ? `<div class="small muted debt-note">⏳ ${tr(`${money(x.amount - x.payable)} بانتظار التأكيد`, `${money(x.amount - x.payable)} awaiting confirmation`)}</div>` : ""}
      <div class="debt-actions">${side === "owe"
        ? x.payable > 0 ? `<button class="btn sm" data-transfer="${x.user.id}">💳 ${tr(`حوّل لـ ${first(x.user)}`, `Pay ${first(x.user)}`)}</button>`
          : `<span class="pill gray grow" style="text-align:center">⏳ ${tr(`حوّلت، ينتظر تأكيد ${first(x.user)}`, `Sent, waiting for ${first(x.user)} to confirm`)}</span>`
        : `<button class="btn sm ghost" data-remind="${x.user.id}" ${x.reminded_at ? "disabled" : ""}>${x.reminded_at ? tr("✓ ذكّرته", "✓ Reminded") : tr("🔔 ذكّره", "🔔 Remind")}</button>
           ${x.payable > 0 ? `<button class="btn sm soft" data-in="${x.user.id}">📥 ${tr("استلمت منه", "Got paid")}</button>` : ""}`}</div></div>`;
  const act1 = (a) => {
    const share = a.kind === "share";
    const icon = share ? "🧾" : a.kind === "in" ? "📥" : "💸";
    const title = share ? tr(`نصيبك من ${esc(a.title)}`, `Your share of ${esc(a.title)}`) : a.kind === "in" ? tr(`استلمت من ${esc(a.who.name)}`, `Received from ${esc(a.who.name)}`) : tr(`حوّلت لـ ${esc(a.who.name)}`, `Paid ${esc(a.who.name)}`);
    const sub = share ? (a.mine ? tr("أنت المنظم", "You organized") : tr(`المنظم ${esc(a.who.name)}`, `Organized by ${esc(a.who.name)}`)) : a.method ? esc(a.method) : "";
    return `<${share ? `a href="#/order/${a.order_id}"` : "div"} class="act-row"><span class="act-ic ${a.kind}">${icon}</span>
      <span class="grow"><b>${title}</b><small class="muted">${day(a.at)}${sub ? ` · ${sub}` : ""}</small></span>
      <b class="act-amt ${a.kind}">${a.kind === "in" ? "+" : a.kind === "out" ? "" : ""}${money(a.amount)}</b></${share ? "a" : "div"}>`;
  };
  const clear = !b.owe.length && !b.due.length;
  // everything I owed is paid (or everything owed to me came in) since this phone last looked: celebrate it
  const was = localStorageGet("money") || "";
  localStorageSet("money", `${b.owe.length},${b.due.length}`);
  const [owed, due] = was.split(",").map(Number);
  if (was && ((owed && !b.owe.length) || (due && !b.due.length))) setTimeout(() => celebrate(["💸", "🤝", "✨"]), 350);
  view.innerHTML = `<div class="card purse ${b.net > 0 ? "up" : b.net < 0 ? "down" : "even"}">
      <div class="purse-top"><span>${b.net > 0 ? tr("لك عند الفريق", "The team owes you") : b.net < 0 ? tr("عليك للفريق", "You owe the team") : tr("حساباتك", "Your balance")}</span>${b.month.orders ? `<span class="purse-month">${tr(`هالشهر ${money(b.month.spent)}`, `This month ${money(b.month.spent)}`)}</span>` : ""}</div>
      <div class="purse-amt">${b.net ? money(Math.abs(b.net)) : tr("صافية ✨", "All settled ✨")}</div>
      <div class="purse-split">
        <div><small>⬆️ ${tr("لك", "Owed to you")}</small><b>${money(b.due_total)}</b><span>${b.due.length ? peopleWord(b.due.length) : "—"}</span></div>
        <div><small>⬇️ ${tr("عليك", "You owe")}</small><b>${money(b.owe_total)}</b><span>${b.owe.length ? peopleWord(b.owe.length) : "—"}</span></div>
      </div></div>
    ${pendingIn.length ? `<div class="section">🔔 ${tr("يحتاج تأكيدك", "Needs your confirmation")} <small>${pendingIn.length}</small></div>${pendingIn.map((p) => `<div class="card confirm-pay">
      <div class="row">${ava(p.payer, false, "lg")}<span class="grow"><b>${esc(p.payer.name)}</b> ${tr("يقول إنه حوّل لك", "says they paid you")}
        <div class="small muted">${p.method ? `${tr("عن طريق", "via")} <b style="color:var(--text)">${esc(p.method)}</b> · ` : ""}${since(p.created_at)}</div></span><b class="big">${money(p.amount)}</b></div>
      <div class="btns"><button class="btn ok" data-pay="${p.id}:ok">✅ ${tr("استلمت", "Got it")}</button><button class="btn ghost" data-pay="${p.id}:no">❌ ${tr("ما وصلني", "Didn't get it")}</button></div></div>`).join("")}` : ""}
    ${b.owe.length ? `<div class="section">⬇️ ${tr("عليك", "You owe")} <small class="neg">${money(b.owe_total)}</small></div><div class="card debts">${b.owe.map((x) => person(x, "owe")).join("")}</div>` : ""}
    ${b.due.length ? `<div class="section">⬆️ ${tr("لك", "Owed to you")} <small class="pos">${money(b.due_total)}</small></div><div class="card debts">${b.due.map((x) => person(x, "due")).join("")}</div>` : ""}
    ${clear && !pendingIn.length ? `<div class="card empty"><span class="emoji">🤝</span><b>${tr("ما عليك ولا لك شي", "You're all square")}</b><div class="small muted" style="margin-top:4px">${tr("كل الحسابات مع الفريق صافية", "Everything with the team is settled")}</div></div>` : ""}
    ${pendingOut.length ? `<div class="section">⏳ ${tr("حوّلت وينتظر التأكيد", "Sent, awaiting confirmation")}</div><div class="card list">${pendingOut.map((p) => `<div class="line list-item">
      ${ava(p.payee)}<span class="grow">${tr(`<b>${money(p.amount)}</b> لـ ${esc(p.payee.name)}`, `<b>${money(p.amount)}</b> to ${esc(p.payee.name)}`)}<div class="small muted">${p.method ? `${esc(p.method)} · ` : ""}${since(p.created_at)}</div></span>
      <button class="btn sm ghost" data-pay="${p.id}:del">${tr("إلغاء", "Cancel")}</button></div>`).join("")}</div>` : ""}
    ${b.activity.length ? `<div class="section">🕘 ${tr("آخر الحركات", "Recent activity")}</div><div class="card acts">${b.activity.map(act1).join("")}</div>` : ""}
    <div class="btns"><a class="btn ghost" href="#/balances">📊 ${tr("أرصدة الفريق كله", "Team balances")}</a><a class="btn ghost" href="#/orders">🧾 ${tr("الطلبات السابقة", "Past orders")}</a></div>`;
  const find = (list, id) => list.find((x) => x.user.id === +id);
  view.querySelectorAll("[data-in]").forEach((el) => (el.onclick = () => paySheet(find(b.due, el.dataset.in), false)));
  view.querySelectorAll("[data-remind]").forEach((el) => (el.onclick = () => remindPerson(find(b.due, el.dataset.remind).user)));
  view.querySelectorAll("[data-pay]").forEach((el) => (el.onclick = () => {
    const [pid, action] = el.dataset.pay.split(":");
    act(() => api(`/payments/${pid}`, { action }), { ok: tr("✅ تم التأكيد", "✅ Confirmed"), no: tr("تم الرفض", "Declined"), del: tr("تم الإلغاء", "Cancelled") }[action],
      action === "ok" ? "cash" : "soft");
  }));
}

/** Nudge someone who owes you: a push notification and a Telegram message from the bot. */
function remindPerson(u) {
  act(() => api("/remind", { to: u.id }), tr(`🔔 وصله تذكير، ${u.name.split(" ")[0]} بيشوفه الحين`, `🔔 Reminder sent, ${u.name.split(" ")[0]} will see it now`));
}

function paySheet(x, paying, method = "") {
  openSheet(`<p class="title">${paying ? tr(`💸 كم حوّلت لـ ${esc(x.user.name)}؟`, `💸 How much did you send ${esc(x.user.name)}?`) : tr(`📥 كم استلمت من ${esc(x.user.name)}؟`, `📥 How much did you get from ${esc(x.user.name)}?`)}</p>
    <p class="muted small">${tr("المستحق:", "Due:")} ${money(x.payable)}${paying ? tr(" — لن يتغير الرصيد حتى يؤكد الاستلام", " — the balance won't change until they confirm") : ""}</p>
    <input class="input num" id="amt" inputmode="decimal" value="${amount(x.payable)}">
    <div class="btns"><button class="btn" id="ok">${paying ? tr("💸 أرسل للتأكيد", "💸 Send for confirmation") : tr("📥 سجّل الاستلام", "📥 Record payment")}</button><button class="btn ghost" id="no">${tr("رجوع", "Back")}</button></div>`, (b) => {
    $("#no", b).onclick = closeSheet;
    $("#ok", b).onclick = () => {
      const v = toHalalas($("#amt", b).value);
      if (!v) return toast(tr("اكتب مبلغاً صحيحاً", "Enter a valid amount"), true);
      if (v > x.payable) return toast(tr(`المبلغ أكبر من المستحق (${money(x.payable)})`, `That's more than what's due (${money(x.payable)})`), true);
      act(() => api(paying ? "/pay" : "/receive", paying ? { to: x.user.id, amount: amount(v), method } : { from: x.user.id, amount: amount(v) }),
        paying ? tr(`✅ أُرسل طلب التأكيد إلى ${x.user.name}`, `✅ Sent to ${x.user.name} to confirm`) : tr("✅ تم التسجيل", "✅ Recorded"), "cash");
    };
  });
}

function methodCard(m, mine, pickable = false) {
  const row = (label, value, what) => value ? `<div class="copy-row"><span class="grow"><small>${label}</small><b dir="ltr">${esc(what === tr("الآيبان", "IBAN") ? value.replace(/(.{4})/g, "$1 ").trim() : value)}</b></span>
    <button class="btn sm soft" data-copy="${esc(value)}" data-what="${what}">${tr("نسخ", "Copy")}</button></div>` : "";
  return `<div class="method ${pickable ? "pickable" : ""}" style="--m:${PAY[m.kind] || "#71717A"}" ${pickable ? `data-via="m:${m.id}"` : ""}>
    <div class="row between"><b class="method-name"><i class="pdot" style="background:${PAY[m.kind] || "#71717A"}"></i>${esc(m.label)}</b>${pickable ? `<span class="pick-dot" aria-hidden="true"></span>` : ""}
      ${mine ? `<span class="row" style="gap:6px"><button class="btn sm ghost" data-edit-m="${m.id}">${tr("تعديل", "Edit")}</button><button class="btn sm danger" data-del-m="${m.id}" aria-label="${tr("حذف", "Delete")}">🗑</button></span>` : ""}</div>
    ${m.holder ? `<div class="small muted" style="margin-top:2px">${tr(`باسم ${esc(m.holder)}`, `Name: ${esc(m.holder)}`)}</div>` : ""}
    ${row(m.kind === "stcbank" || m.kind === "barq" || m.kind === "urpay" ? tr("رقم الجوال / الحساب", "Mobile / account number") : tr("رقم الحساب", "Account number"), m.account, tr("الرقم", "Number"))}
    ${row(tr("الآيبان", "IBAN"), m.iban, tr("الآيبان", "IBAN"))}
    ${m.note ? `<div class="small muted" style="margin-top:6px">📝 ${esc(m.note)}</div>` : ""}
  </div>`;
}

/** Pay someone: their accounts to copy, then "I transferred" records a payment for them to confirm. */
async function transferSheet(uid) {
  try {
    const [p, b] = await Promise.all([api(`/users/${uid}`), api("/money")]);
    const x = b.owe.find((o) => o.user.id === +uid);
    const due = x ? x.payable : 0;
    openSheet(`<div class="row">${ava(p.user)}<span class="grow"><p class="title">💳 ${tr(`حوّل لـ ${esc(p.user.name)}`, `Pay ${esc(p.user.name)}`)}</p>
        <div class="small muted">${due ? `${tr("المستحق عليك:", "You owe:")} <b style="color:var(--text)">${money(due)}</b>` : tr("ما عليك له شي حالياً", "You don't owe them anything right now")}</div></span></div>
      ${due ? `<div class="copy-row" style="margin-top:12px"><span class="grow"><small>${tr("المبلغ", "Amount")}</small><b>${amount(due)}</b></span><button class="btn sm soft" data-copy="${amount(due)}" data-what="${tr("المبلغ", "Amount")}">${tr("نسخ", "Copy")}</button></div>` : ""}
      <div class="section" style="margin-top:14px">${due ? tr("حوّلت له عن طريق إيش؟", "How did you pay them?") : tr("طرق الدفع", "Payment methods")}</div>
      ${p.methods.length ? p.methods.map((m) => methodCard(m, false, !!due)).join("") : `<div class="banner">🤷 ${tr(`${esc(p.user.name)} ما أضاف طرق دفع في ملفه بعد`, `${esc(p.user.name)} hasn't added any payment methods yet`)}</div>`}
      ${due ? `<div class="chips" style="margin-top:6px"><button class="chip" data-via="cash">💵 ${tr("كاش", "Cash")}</button><button class="chip" data-via="t:">✏️ ${tr("طريقة ثانية", "Something else")}</button></div>
        <input class="input" id="via-t" maxlength="30" placeholder="${tr("مثال: بنك الجزيرة، Apple Pay", "e.g. Bank transfer, Apple Pay")}" hidden style="margin-top:8px">
        <div class="sheet-foot"><button class="btn ok grow" id="done">✅ ${tr(`حوّلت ${money(due)}`, `I sent ${money(due)}`)}</button><button class="btn ghost" id="part">${tr("مبلغ آخر", "Other amount")}</button></div>` : ""}`, (s) => {
      wireCopy(s);
      const done = $("#done", s);
      if (!done) return;
      let via = p.methods.length === 1 ? `m:${p.methods[0].id}` : "";
      const pick = (v) => {
        via = v;
        s.querySelectorAll("[data-via]").forEach((el) => el.classList.toggle(el.classList.contains("chip") ? "on" : "picked", el.dataset.via === v));
        $("#via-t", s).hidden = v !== "t:";
        if (v === "t:") $("#via-t", s).focus();
      };
      if (via) pick(via);
      s.querySelectorAll("[data-via]").forEach((el) => el.addEventListener("click", () => { pick(el.dataset.via); haptic(6); }));
      const chosen = () => {
        if (!via) { toast(tr("اختر عن طريق إيش حوّلت", "Pick how you paid"), true); return null; }
        if (via === "t:") {
          const t = $("#via-t", s).value.trim();
          if (!t) { toast(tr("اكتب طريقة التحويل", "Enter how you paid"), true); return null; }
          return "t:" + t;
        }
        return via;
      };
      done.onclick = () => { const m = chosen(); if (m) act(() => api("/pay", { to: +uid, amount: amount(due), method: m }), tr(`✅ أُرسل لـ ${p.user.name} يؤكد الاستلام`, `✅ Sent to ${p.user.name} to confirm`), "cash"); };
      $("#part", s).onclick = () => { const m = chosen(); if (m) paySheet(x, true, m); };
    });
  } catch (e) {
    toast(e.message, true);
  }
}

function wireCopy(root) {
  root.querySelectorAll("[data-copy]").forEach((b) => (b.onclick = (e) => {
    e.preventDefault();
    copy(b.dataset.copy, b.dataset.what);
    b.textContent = tr("✓ نُسخ", "✓ Copied");
    setTimeout(() => (b.textContent = tr("نسخ", "Copy")), 1500);
  }));
}

async function pageBalances() {
  setTitle(tr("أرصدة الجميع", "Team balances"), true);
  const d = await api("/balances");
  if (!d.balances.length) {
    view.innerHTML = `<div class="card empty"><span class="emoji">✨</span>${tr("لا توجد ديون حالياً، الكل خالص", "No debts right now, everyone's settled")}</div>`;
    return;
  }
  view.innerHTML = `<div class="card list">${d.balances.map((b) => `<a class="line list-item" href="#/u/${b.user.id}" style="color:inherit">${ava(b.user)}<span class="grow">${esc(b.user.name)}</span><b class="price ${b.net > 0 ? "pos" : "neg"}">${signed(b.net)}</b></a>`).join("")}</div>
    <div class="section">🔁 ${tr("تفاصيل الديون", "Who owes whom")}</div>
    <div class="card list">${d.debts.map((x) => `<div class="line list-item"><span class="grow">${tr(`${esc(x.from.name)} ← لـ ${esc(x.to.name)}`, `${esc(x.from.name)} → ${esc(x.to.name)}`)}</span><span class="price">${money(x.amount)}</span></div>`).join("")}</div>`;
}

// ---------- restaurants ----------

async function pageMenu() {
  setTitle(tr("المطاعم", "Restaurants"));
  const all = await api("/restaurants");
  setFavs(all.favs);
  // a restaurant on two apps shows under both
  const order = Object.keys(S.me.platforms);
  const groups = [...new Map(all.restaurants.flatMap(appsOf).sort((a, b) => order.indexOf(a.key) - order.indexOf(b.key)).map((a) => [appKey(a), a])).values()]
    .map((a) => [a, all.restaurants.filter((r) => appsOf(r).some((x) => appKey(x) === appKey(a)))]);
  const none = all.restaurants.filter((r) => !appsOf(r).length);
  if (none.length) groups.push([null, none]);
  view.innerHTML = `<button class="btn block" id="new" style="margin-top:8px">➕ ${tr("أضف مطعم جديد", "Add a new restaurant")}</button>
    ${groups.map(([f, rs]) => `<div class="section">${f ? `<span class="row" style="gap:8px"><i class="pdot lg" style="background:${PLAT[f.key][0]}"></i>${esc(f.name)}</span>` : tr("بدون تطبيق محدد", "No app set")} <small>${tr(`${rs.length} مطعم`, rs.length === 1 ? "1 restaurant" : `${rs.length} restaurants`)}</small></div>
      ${rs.map((r) => restCard(r, false)).join("")}`).join("")}`;
  $("#new").onclick = () => newRestaurant();
}

/** A new restaurant: found in the delivery app (when the server has an importer) by name or link and brought in
    with its menu, or added by hand. */
function newRestaurant(name = "") {
  const imp = importer(), n = imp ? esc(imp.name) : "";
  openSheet(`<p class="title">🏪 ${tr("مطعم جديد", "New restaurant")}</p>
    <label class="field">${tr("اسم المطعم", "Restaurant name")}</label><input class="input" id="nm" maxlength="200" enterkeyhint="${imp ? "search" : "done"}" placeholder="${tr("مثال: البيك", "e.g. Albaik")}" value="${esc(name)}" autofocus>
    ${imp ? `<div class="hint">${tr(`ندوّر عليه في ${n} ونجيبه بالمنيو والأسعار والصور. تقدر كمان تلصق رابطه من ${n}.`, `We look it up on ${n} and bring it in with its menu, prices and photos. You can also paste its ${n} link.`)}</div>` : ""}
    <div class="btns">${imp ? `<button class="btn" id="find">🔎 ${tr(`ابحث في ${n}`, `Search ${n}`)}</button>` : ""}<button class="btn${imp ? " ghost" : ""}" id="add">➕ ${imp ? tr("أضف يدوي", "Add by hand") : tr("أضف المطعم", "Add the restaurant")}</button></div>
    <div id="imp-list"></div>`, (b) => {
    const nm = $("#nm", b), list = $("#imp-list", b), find = $("#find", b);
    const add = async () => {
      try {
        const { id } = await api("/restaurants", { name: nm.value });
        closeSheet();
        location.hash = `#/menu/${id}`;
      } catch (e) {
        toast(e.message, true);
      }
    };
    const search = async () => {
      const q = nm.value.trim();
      if (q.length < 2) return toast(tr("اكتب اسم المطعم", "Enter the restaurant name"), true);
      nm.blur();
      find.disabled = true;
      list.innerHTML = `<div class="imp-wait">${tr(`⏳ ندوّر في ${n}…`, `⏳ Searching ${n}…`)}</div>`;
      try {
        const { results } = await api(`/import/search?q=${encodeURIComponent(q)}`);
        list.innerHTML = results.length ? `<div class="section" style="margin-top:14px">${tr("اختر المطعم", "Pick the restaurant")}</div>
          <div class="card" style="padding:0 14px">${results.map((r) => `<button class="imp-row" data-imp="${r.id}">
            <span class="imp-logo">${r.logo ? `<img src="${esc(r.logo)}" alt="" loading="lazy">` : esc(initial(r.title))}</span>
            <span class="grow" style="min-width:0"><b class="ellipsis">${esc(r.title)}</b>
              <span class="small muted ellipsis">${esc(r.kinds)}</span>
              <span class="small muted">${[r.rating ? `⭐ ${esc(r.rating)}` : "", r.km ? tr(`${esc(r.km)} كم`, `${esc(r.km)} km`) : "", r.open === false ? tr("مقفل الحين", "Closed now") : ""].filter(Boolean).join(" · ")}</span></span>
            ${r.have ? `<span class="pill gray">${tr("موجود", "Added")}</span>` : `<span class="imp-go">${I.back}</span>`}</button>`).join("")}</div>`
          : `<div class="imp-wait">${tr(`ما لقيناه في ${n}. جرّب اسم ثاني، أو أضفه يدوي.`, `Not found on ${n}. Try another name, or add it by hand.`)}</div>`;
        list.querySelectorAll("[data-imp]").forEach((el) => (el.onclick = () => {
          const r = results.find((x) => x.id === +el.dataset.imp);
          closeSheet();
          location.hash = r.have ? `#/r/${r.have}` : `#/import/${r.id}`;
        }));
      } catch (e) {
        list.innerHTML = "";
        toast(e.message, true);
      }
      find.disabled = false;
    };
    $("#add", b).onclick = add;
    if (find) find.onclick = search;
    nm.onkeydown = (e) => { if (e.key === "Enter") (imp ? search : add)(); };
    setTimeout(() => nm.focus(), 250);
  });
}

/** A restaurant's menu in the delivery app, to look over (and leave out whole sections) before adding it. */
async function pageImport(vid) {
  const m = await api(`/import/${vid}`), n = esc(importer()?.name || ""), note = importer()?.note || "";
  setTitle(m.name, true, true);
  const skip = new Set(), all = m.sections.reduce((n, s) => n + s.items.length, 0);
  const count = () => m.sections.reduce((n, s, i) => n + (skip.has(i) ? 0 : s.items.length), 0);
  const addLabel = () => tr(`➕ أضف المطعم · ${count()} صنف`, `➕ Add the restaurant · ${count()} ${count() === 1 ? "item" : "items"}`);
  miniHead(m.name, 0, "");
  view.innerHTML = `<div class="store-hero ${m.cover ? "photo" : ""}" style="${m.cover ? `background:var(--fill) url('${esc(m.cover)}') center/cover no-repeat` : coverBg(m.name)}">
      <div class="tools"><button class="icon-btn" data-back aria-label="${tr("رجوع", "Back")}">${I.back}</button></div></div>
    <div class="store-card ${m.logo ? "has-logo" : ""}">${m.logo ? `<div class="store-logo"><img src="${esc(m.logo)}" alt=""></div>` : ""}
      <div class="row between"><h2 class="ellipsis">${esc(m.name)}</h2>${n ? `<span class="pill gray">${tr(`من ${n}`, `From ${n}`)}</span>` : ""}</div>
      <div class="muted small">${esc(m.kinds)}</div>
      <div class="stats"><div><b>${all}</b><small>${tr("صنف", all === 1 ? "item" : "items")}</small></div>
        <div><b>${m.photos}</b><small>${tr("صورة", m.photos === 1 ? "photo" : "photos")}</small></div>
        <div><b>${m.rating ? `⭐ ${esc(m.rating)}` : "—"}</b><small>${tr("التقييم", "Rating")}</small></div></div>
      ${m.have ? `<a class="btn block" href="#/r/${m.have}" style="margin-top:14px">${tr("✅ المطعم موجود عندنا، افتحه", "✅ Already added, open it")}</a>`
        : `<button class="btn block imp-add" style="margin-top:14px">${addLabel()}</button>`}
    </div>
    ${m.have || !note ? "" : `<div class="hint" style="margin:12px 4px 0">${esc(note)}</div>`}
    ${m.sections.map((s, i) => `<div class="sec-title row between" style="gap:8px"><span>${esc(s.name || tr("أصناف أخرى", "Other items"))} <small>${s.items.length}</small></span>
        ${m.have ? "" : `<button class="chip on" data-skip="${i}">${tr("✓ نضيفه", "✓ Adding")}</button>`}</div>
      <div class="card imp-sec" id="imp-sec-${i}" style="padding:0 16px">${s.items.map((it) => `<div class="dish imp-dish">
        <span class="txt"><b>${esc(it.name)}</b>${it.about ? `<div class="small muted imp-about">${esc(it.about)}</div>` : ""}
          <span class="price">${it.price ? money(it.price) : "—"}${it.kcal ? ` <span class="kcal">${I.flame}${tr(`${it.kcal} سعرة`, `${it.kcal} cal`)}</span>` : ""}</span></span>
        <span class="pic ${it.image ? "has-img" : ""}">${it.image ? `<img src="${esc(it.image)}" alt="" loading="lazy">` : dishEmoji(it.name, "🍽")}</span></div>`).join("")}</div>`).join("")}
    ${m.have ? "" : `<button class="btn block imp-add" style="margin-top:16px">${addLabel()}</button>`}`;
  view.querySelectorAll("[data-skip]").forEach((c) => (c.onclick = () => {
    const i = +c.dataset.skip, off = !skip.has(i);
    if (off) skip.add(i); else skip.delete(i);
    c.classList.toggle("on", !off);
    c.textContent = off ? tr("مو مضاف", "Left out") : tr("✓ نضيفه", "✓ Adding");
    $(`#imp-sec-${i}`).classList.toggle("off", off);
    view.querySelectorAll(".imp-add").forEach((b) => (b.textContent = addLabel()));
    haptic(6);
  }));
  view.querySelectorAll(".imp-add").forEach((b) => (b.onclick = async () => {
    if (!count()) return toast(tr("اختر قسم واحد على الأقل", "Pick at least one section"), true);
    view.querySelectorAll(".imp-add").forEach((x) => { x.disabled = true; x.textContent = tr("⏳ نضيف المطعم ونحمّل الصور…", "⏳ Adding it and loading the photos…"); });
    try {
      const res = await api(`/import/${vid}`, { skip: [...skip] });
      await pictures();
      sfx("chime");
      toast(tr(`✅ أضفنا ${m.name} · ${res.items} صنف`, `✅ Added ${m.name} · ${res.items} ${res.items === 1 ? "item" : "items"}`));
      location.replace(`#/r/${res.id}`);
    } catch (e) {
      toast(e.message, true);
      view.querySelectorAll(".imp-add").forEach((x) => { x.disabled = false; x.textContent = addLabel(); });
    }
  }));
}

async function pageRestaurant(rid) {
  const [r, all] = await Promise.all([api(`/restaurants/${rid}`), api("/restaurants")]);
  setTitle(tr(`تعديل: ${r.name}`, `Edit: ${r.name}`), true);
  const sections = [...new Set(r.menu.map((it) => it.section).filter(Boolean))];
  const groups = [];
  for (const it of r.menu) {
    const g = groups[groups.length - 1];
    if (g && g.name === it.section) g.items.push(it);
    else groups.push({ name: it.section, items: [it] });
  }
  view.innerHTML = `<div class="card pics">
      <div class="pics-cover ${photoOf(r.id) ? "photo" : ""}" style="${coverOf(r.name, r.id)}">${photoOf(r.id) ? "" : `<span>${restEmoji(r)}</span>`}
        ${logoBox(r.name, r.id)}</div>
      <div class="hint" style="margin:44px 0 10px">${tr("الشعار يطلع على كرت المطعم، والبانر صورة الأكل اللي فوق.", "The logo shows on the restaurant card, the banner is the food photo up top.")}</div>
      <div class="btns" style="margin-top:0">
        <button class="btn soft" data-pic="logo">🏷 ${logoOf(r.id) ? tr("غيّر الشعار", "Change logo") : tr("ارفع الشعار", "Upload logo")}</button>
        <button class="btn soft" data-pic="cover">🖼 ${photoOf(r.id) ? tr("غيّر البانر", "Change banner") : tr("ارفع البانر", "Upload banner")}</button></div>
      ${logoOf(r.id) || photoOf(r.id) ? `<div class="row" style="gap:8px;margin-top:8px;justify-content:center">
        ${logoOf(r.id) ? `<button class="btn sm ghost" data-unpic="logo">🗑 ${tr("شيل الشعار", "Remove logo")}</button>` : ""}
        ${photoOf(r.id) ? `<button class="btn sm ghost" data-unpic="cover">🗑 ${tr("شيل البانر", "Remove banner")}</button>` : ""}</div>` : ""}
      <input type="file" id="pic-in" accept="image/*" hidden>
    </div>
    <div class="card">
      <div class="row between"><span>📱 ${tr("نطلب منه عن طريق", "We order via")}</span><button class="btn sm soft" id="plat">${r.platform ? esc(appsOf(r).map((a) => a.name).join(tr("، ", ", "))) : tr("اختر التطبيق", "Pick the app")}</button></div>
      <div class="divider"></div>
      <div class="row between"><span>🏷 ${tr("النوع", "Type")}</span><button class="btn sm soft" id="types">${r.types.length ? r.types.map(esc).join(tr("، ", ", ")) : tr("حدّد النوع", "Set the type")}</button></div>
      <div class="divider"></div>
      <div class="row between"><span class="grow">👥 ${tr("فاتورة مشتركة", "Split bill")}<div class="small muted">${tr("كل شخص يختار فقط، والإجمالي يُقسم بالتساوي", "Everyone just picks, and the total is split evenly")}</div></span>
        <button class="btn sm ${r.shared ? "" : "ghost"}" id="shared">${r.shared ? tr("مفعّل", "On") : tr("غير مفعّل", "Off")}</button></div>
    </div>
    ${r.builder ? `<div class="section">${tr("المنيو", "Menu")}</div>${buildersOf(r).map((b) => `<div class="card"><b>${esc(b.emoji || "🥗")} ${esc(b.name)}</b>
      <div class="small muted" style="margin-top:4px">${b.sections.map((sec) => `${esc(sec.name)} ${sec.items.length}`).join(" · ")}</div></div>`).join("")}
      <div class="hint">${tr("هذا المطعم «اصنع بنفسك»: كل واحد يبني طلبه. الأقسام والأسعار تتعدّل من ملف الإعداد.", "This restaurant is build-your-own: everyone builds their order. Its sections and prices come from its config file.")}</div>` : ""}
    <div ${r.builder ? "hidden" : ""}>
    <div class="section">${tr("الأصناف", "Items")} <small>${r.menu.length}</small></div>
    ${r.menu.length ? groups.map((g) => `${sections.length ? `<div class="sec-title">${esc(g.name || tr("بدون قسم", "No section"))}</div>` : ""}<div class="card list" style="padding-top:4px;padding-bottom:4px">${g.items.map((it) => `<div class="line list-item"><span class="grow"><b>${esc(it.name)}</b>
        ${r.shared ? "" : `<div class="small muted">${it.variants.map((v) => `${esc(v.name)} ${amount(v.price)}`.trim()).join(tr("، ", ", "))}</div>`}</span>
        <button class="btn sm ghost" data-sec-item="${it.id}" aria-label="${tr("القسم", "Section")}">📂</button>
        <button class="btn sm ghost" data-del="${it.id}" aria-label="${tr("حذف", "Delete")}">🗑</button></div>`).join("")}</div>`).join("")
      : `<div class="card empty">${tr("لا توجد أصناف بعد", "No items yet")}</div>`}
    <div class="section">➕ ${tr("إضافة / تعديل أصناف", "Add / edit items")}</div>
    <div class="card">
      <button class="btn soft block" id="photo">📷 ${tr("أضف الأصناف من صورة المنيو", "Add items from a menu photo")}</button>
      <input type="file" id="photo-in" accept="image/*" multiple hidden>
      <div class="hint" id="photo-hint" style="margin:6px 0 12px">${tr("صوّر المنيو أو اختار سكرين شوت، وأنا أطلع الأصناف والأسعار، وتراجعها قبل الحفظ. تقدر تختار أكثر من صورة.", "Snap the menu or pick a screenshot, I'll pull out the items and prices, and you review them before saving. You can pick more than one photo.")}</div>
      <textarea class="input" id="items" placeholder="${r.shared ? tr("دجاج شواية\nدجاج على الفحم", "Rotisserie chicken\nCharcoal chicken") : tr("# وجبات\nشاورما دجاج: صغير 12، كبير 18\n# مشروبات\nبيبسي 3", "# Meals\nChicken shawarma: small 12, large 18\n# Drinks\nPepsi 3")}"></textarea>
      <div class="hint">${r.shared ? tr("كل خيار في سطر، بدون أسعار.", "One option per line, no prices.") : tr("كل صنف في سطر: <code>بيبسي 3</code> أو بأحجام <code>شاورما: صغير 12، كبير 18</code>. إذا كتبت اسم صنف موجود تتحدث أسعاره.", "One item per line: <code>Pepsi 3</code> or with sizes <code>Shawarma: small 12, large 18</code>. Typing an existing item's name updates its prices.")}
        <br>${tr("للأقسام اكتب سطر يبدأ بـ <code># مشروبات</code> والأصناف اللي تحته تنحط فيه.", "For sections, write a line starting with <code># Drinks</code> and the items below it go into it.")}</div>
      <button class="btn block" id="save" style="margin-top:10px">${tr("حفظ الأصناف", "Save items")}</button>
    </div>
    </div>
    <div class="btns"><button class="btn danger" id="delr">🗑 ${tr("حذف المطعم", "Delete restaurant")}</button></div>`;
  const setPic = async (kind, image) => {
    const res = await api(`/restaurants/${rid}/image`, { kind, image });
    Object.assign(S.me, { covers: res.covers, logos: res.logos });
  };
  const picIn = $("#pic-in");
  view.querySelectorAll("[data-pic]").forEach((b) => (b.onclick = () => {
    picIn.onchange = async () => {
      const f = picIn.files[0];
      picIn.value = "";
      if (!f) return;
      b.disabled = true;
      b.textContent = tr("⏳ جاري الرفع…", "⏳ Uploading…");
      act(async () => setPic(b.dataset.pic, b.dataset.pic === "logo" ? await squareImage(f, 256, "image/png") : await shrinkImage(f, 1200)),
        b.dataset.pic === "logo" ? tr("✅ تم رفع الشعار", "✅ Logo uploaded") : tr("✅ تم رفع البانر", "✅ Banner uploaded")).then((ok) => ok || render(true));
    };
    picIn.click();
  }));
  view.querySelectorAll("[data-unpic]").forEach((b) => (b.onclick = () => act(() => setPic(b.dataset.unpic, ""), tr("تم", "Done"))));
  $("#shared").onclick = () => act(() => api(`/restaurants/${rid}`, { shared: !r.shared }), tr("تم التحديث", "Updated"));
  $("#plat").onclick = () => {
    const pick = appsOf(r).map((a) => a.key);  // in the order they were picked; the first is the main one
    openSheet(`<p class="title">📱 ${tr(`من وين نطلب من ${esc(r.name)}؟`, `Where do we order ${esc(r.name)} from?`)}</p>
      <div class="hint">${tr("تقدر تختار أكثر من تطبيق ✔️", "You can pick more than one app ✔️")}</div>
      <div class="plat-grid">${Object.entries(S.me.platforms).map(([k, t]) => `<button class="plat-opt ${pick.includes(k) ? "on" : ""}" data-p="${k}"><i style="background:${PLAT[k][0]};color:${PLAT[k][1]}">${esc(t.slice(0, 1))}</i>${esc(t)}<b class="plat-n"></b></button>`).join("")}</div>
      <div id="plw" ${pick.includes("other") ? "" : "hidden"}><label class="field">${tr("اسم التطبيق أو طريقة الطلب", "App name or how to order")}</label>
      <input class="input" id="pl" maxlength="30" placeholder="${tr("مثال: مرسول، اتصال بالمطعم، واتساب", "e.g. Mrsool, call the restaurant, WhatsApp")}" value="${esc(r.platform_label || "")}"></div>
      <label class="field">${tr("رابط المطعم في التطبيق (اختياري)", "Restaurant link in the app (optional)")}</label>
      <input class="input" id="link" dir="ltr" inputmode="url" placeholder="https://..." value="${esc(r.link)}">
      <div class="hint">${tr("من التطبيق: افتح المطعم ← مشاركة ← نسخ الرابط. يظهر زر يفتح المطعم مباشرة.", "In the app: open the restaurant → Share → Copy link. A button will show up that opens the restaurant directly.")}</div>
      <div class="btns"><button class="btn" id="ok">${tr("حفظ", "Save")}</button><button class="btn ghost" id="no">${tr("رجوع", "Back")}</button></div>`, (b) => {
      const mark = () => b.querySelectorAll("[data-p]").forEach((x) => {
        const i = pick.indexOf(x.dataset.p);
        x.classList.toggle("on", i >= 0);
        $(".plat-n", x).textContent = pick.length > 1 && i >= 0 ? (i === 0 ? tr("الأساسي", "Main") : "") : "";
      });
      mark();
      b.querySelectorAll("[data-p]").forEach((el) => (el.onclick = () => {
        const k = el.dataset.p, i = pick.indexOf(k);
        if (i >= 0) pick.splice(i, 1); else pick.push(k);
        mark();
        $("#plw", b).hidden = !pick.includes("other");
        if (k === "other" && i < 0) $("#pl", b).focus();
        haptic(6);
      }));
      $("#no", b).onclick = closeSheet;
      $("#ok", b).onclick = () => {
        if (!pick.length) return toast(tr("اختر التطبيق", "Pick the app"), true);
        if (pick.includes("other") && !$("#pl", b).value.trim()) return toast(tr("اكتب اسم التطبيق", "Enter the app name"), true);
        act(() => api(`/restaurants/${rid}`, { platforms: pick, platform_label: $("#pl", b).value.trim(), link: $("#link", b).value.trim() }), tr("تم الحفظ", "Saved"));
      };
    });
  };
  $("#types").onclick = () => openSheet(`<p class="title">🏷 ${tr("نوع الأكل", "Food type")}</p>
    <p class="muted small">${tr("يُستخدم في التصويت والتصنيفات. لأكثر من نوع افصل بينها بفاصلة.", "Used for voting and categories. For more than one type, separate them with commas.")}</p>
    <input class="input" id="t" value="${esc(r.types.join(tr("، ", ", ")))}" placeholder="${tr("مثال: رز ودجاج، مشاوي", "e.g. Rice & chicken, Grills")}">
    ${all.types.length ? `<div class="chips" style="margin-top:10px">${all.types.filter((t) => t !== "أخرى" && t !== "Other").map((t) => `<button class="chip" data-t="${esc(t)}">${esc(t)}</button>`).join("")}</div>` : ""}
    <div class="btns"><button class="btn" id="ok">${tr("حفظ", "Save")}</button><button class="btn ghost" id="no">${tr("رجوع", "Back")}</button></div>`, (b) => {
    const inp = $("#t", b);
    b.querySelectorAll("[data-t]").forEach((c) => (c.onclick = () => {
      const cur = inp.value.split(/[،,]/).map((s) => s.trim()).filter(Boolean);
      if (!cur.includes(c.dataset.t)) cur.push(c.dataset.t);
      inp.value = cur.join(tr("، ", ", "));
    }));
    $("#no", b).onclick = closeSheet;
    $("#ok", b).onclick = () => {
      if (!inp.value.trim()) return toast(tr("اكتب نوعاً واحداً على الأقل", "Enter at least one type"), true);
      act(() => api(`/restaurants/${rid}`, { types: inp.value }), tr("تم الحفظ", "Saved"));
    };
  });
  $("#photo").onclick = () => $("#photo-in").click();
  $("#photo-in").onchange = async (e) => {
    const files = [...e.target.files];
    e.target.value = "";
    if (!files.length) return;
    const btn = $("#photo"), box = $("#items");
    btn.disabled = true;
    let found = 0, missing = 0;
    for (const [i, f] of files.entries()) {
      btn.textContent = tr(`⏳ أقرأ الصورة${files.length > 1 ? ` ${i + 1} من ${files.length}` : ""}…`, `⏳ Reading photo${files.length > 1 ? ` ${i + 1} of ${files.length}` : ""}…`);
      try {
        const res = await api(`/restaurants/${rid}/photo`, { image: await shrinkImage(f) });
        box.value = (box.value.trim() ? box.value.trim() + "\n" : "") + res.text;
        found += res.items;
        missing += res.missing;
      } catch (err) {
        toast(err.message, true);
      }
    }
    btn.disabled = false;
    btn.textContent = tr("📷 أضف الأصناف من صورة المنيو", "📷 Add items from a menu photo");
    if (!found) return;
    $("#photo-hint").innerHTML = tr(
      `✅ لقيت <b>${found === 1 ? "صنف واحد" : found <= 10 ? `${found} أصناف` : `${found} صنف`}</b>. راجعها تحت وعدّل اللي يحتاج${missing ? `، و<b>${missing === 1 ? "سطر واحد" : `${missing} سطور`}</b> عليه <code>?</code> ما قدرت أقرأ سعره، اكتبه بدال علامة الاستفهام` : ""}. بعدين اضغط <b>حفظ الأصناف</b>.`,
      `✅ Found <b>${found === 1 ? "1 item" : `${found} items`}</b>. Check them below and fix anything off${missing ? `. <b>${missing === 1 ? "1 line" : `${missing} lines`}</b> marked <code>?</code> had a price I couldn't read, type it in place of the question mark` : ""}. Then tap <b>Save items</b>.`);
    box.style.minHeight = "320px";
    box.scrollIntoView({ behavior: "smooth", block: "center" });
    haptic(12);
  };
  $("#save").onclick = async () => {
    try {
      const res = await api(`/restaurants/${rid}/items`, { text: $("#items").value });
      toast(tr(`✅ أُضيف ${res.added} وعُدّل ${res.updated}` + (res.bad.length ? ` — لم أفهم ${res.bad.length} سطر` : ""),
        `✅ ${res.added} added, ${res.updated} updated` + (res.bad.length ? ` — couldn't read ${res.bad.length === 1 ? "1 line" : `${res.bad.length} lines`}` : "")), res.bad.length > 0);
      await render(true);
      if (res.bad.length) $("#items").value = res.bad.join("\n");
    } catch (e) {
      toast(e.message, true);
    }
  };
  view.querySelectorAll("[data-sec-item]").forEach((b) => (b.onclick = () => {
    const it = r.menu.find((x) => x.id === +b.dataset.secItem);
    openSheet(`<p class="title">📂 ${tr(`قسم «${esc(it.name)}»`, `Section for “${esc(it.name)}”`)}</p>
      ${sections.length ? `<div class="chips" style="margin-top:10px">${sections.map((s) => `<button class="chip ${s === it.section ? "on" : ""}" data-s="${esc(s)}">${esc(s)}</button>`).join("")}</div>` : ""}
      <label class="field">${tr("أو قسم جديد", "Or a new section")}</label><input class="input" id="s" placeholder="${tr("مثال: مشروبات", "e.g. Drinks")}" value="${esc(it.section)}">
      <div class="btns"><button class="btn" id="ok">${tr("حفظ", "Save")}</button><button class="btn ghost" id="no">${tr("بدون قسم", "No section")}</button></div>`, (s) => {
      s.querySelectorAll("[data-s]").forEach((c) => (c.onclick = () => ($("#s", s).value = c.dataset.s)));
      $("#ok", s).onclick = () => act(() => api(`/items/${it.id}`, { section: $("#s", s).value }), tr("تم النقل", "Moved"));
      $("#no", s).onclick = () => act(() => api(`/items/${it.id}`, { section: "" }), tr("تم", "Done"));
    });
  }));
  view.querySelectorAll("[data-del]").forEach((b) => (b.onclick = () =>
    confirmSheet(tr("حذف هذا الصنف من المنيو؟", "Remove this item from the menu?"), tr("🗑 نعم، احذف", "🗑 Yes, delete"), () => act(() => api(`/items/${b.dataset.del}`, undefined, "DELETE"), tr("تم الحذف", "Deleted")))));
  $("#delr").onclick = () => confirmSheet(tr(`حذف مطعم ${esc(r.name)} وكل المنيو الخاص به؟`, `Delete ${esc(r.name)} and its whole menu?`), tr("⚠️ نعم، احذف", "⚠️ Yes, delete"), async () => {
    try {
      await api(`/restaurants/${rid}`, undefined, "DELETE");
      closeSheet();
      toast(tr("تم الحذف", "Deleted"));
      location.hash = "#/";
    } catch (e) {
      toast(e.message, true);
    }
  });
}

// ---------- team & profiles ----------

async function pageTeam() {
  setTitle(tr("الفريق", "Team"));
  const [people, home] = await Promise.all([api("/team"), api("/home")]);
  const online = people.filter((p) => p.online).length;
  const board = home.board;
  view.innerHTML = `<a class="card tap board-mini" href="#/month" style="margin-top:4px">
      <div class="row between"><b>🏆 ${tr("لوحة الشهر", "Monthly board")}</b><span class="small muted">${tr("الكل ‹", "See all ›")}</span></div>
      ${board && board.length ? `<div class="board-row">${board.map((a) => `<div class="mini-award"><span class="ae">${a.emoji}</span>${ava(a.users[0])}
        <small class="ellipsis">${esc(a.title)}</small><b class="ellipsis"><bdi>${esc(a.users[0].name.split(" ")[0])}</bdi></b></div>`).join("")}</div>`
        : `<div class="small muted" style="margin-top:6px">${tr("شهر جديد بدأ 🎉 الألقاب تطلع مع أول طلب", "New month 🎉 titles show up with the first order")}</div>`}</a>
    <div class="search">${I.search}<input class="input" id="tq" type="search" placeholder="${tr("ابحث عن شخص", "Search people")}"></div>
    <div class="row small muted" style="margin:10px 2px 0"><span class="on-dot"></span> ${tr(`${online} متصل الآن · ${people.length} عضو`, `${online} online now · ${people.length === 1 ? "1 member" : `${people.length} members`}`)}</div>
    <div class="card list" style="padding:0 16px">${people.map((p) => `<a class="person-row" href="#/u/${p.id}" data-n="${esc(p.name)}">
      ${ava(p, p.online, "lg")}<span class="grow"><b>${esc(p.name)}${p.id === S.me.id ? ` <span class="pill gray">${tr("أنت", "You")}</span>` : ""}</b>
        <div class="small muted ellipsis">${p.title ? esc(p.title) + " · " : ""}${p.online ? `<span class="pos">${tr("متصل الآن", "Online now")}</span>` : ago(p.last_seen)}</div></span>
      <span class="center"><b>${p.orders}</b><small class="muted">${tr("طلب", p.orders === 1 ? "order" : "orders")}</small></span></a>`).join("")}</div>`;
  $("#tq").oninput = (e) => view.querySelectorAll("[data-n]").forEach((el) => (el.hidden = !el.dataset.n.toLowerCase().includes(e.target.value.trim().toLowerCase())));
}

function statsBlock(st) {
  const tile = (v, t) => `<div class="stat"><b>${v}</b><small>${t}</small></div>`;
  return `<div class="stat-grid">${tile(st.orders, tr("طلب", st.orders === 1 ? "order" : "orders"))}${tile(money(st.total), tr("إجمالي الصرف", "Total spent"))}${tile(money(st.month), tr("هذا الشهر", "This month"))}
      ${tile(st.orders ? money(st.avg) : "—", tr("متوسط الطلب", "Avg. order"))}${tile(st.organized, tr("طلب نظّمه", "Organized"))}${tile(st.last ? day(st.last) : "—", tr("آخر طلب", "Last order"))}</div>
    ${st.restaurants.length ? `<div class="card"><div class="small muted" style="margin-bottom:6px">🏆 ${tr("أكثر المطاعم", "Top restaurants")}</div>${st.restaurants.map((r, i) => `<div class="bar-row"><span class="grow">${["🥇", "🥈", "🥉"][i]} ${esc(r.name)}</span><span class="bar-track"><i style="width:${(r.orders / st.restaurants[0].orders) * 100}%"></i></span><b>${r.orders}</b></div>`).join("")}</div>` : ""}
    ${st.items.length ? `<div class="card"><div class="small muted" style="margin-bottom:6px">😋 ${tr("أكثر الأصناف", "Top items")}</div><div class="chips">${st.items.map((it) => `<span class="chip" style="cursor:default">${dishEmoji(it.name, "🍽")} ${esc(it.name)} <b>×${it.qty}</b></span>`).join("")}</div></div>` : ""}`;
}

async function pageProfile(uid, settings = false) {
  const p = await api(`/users/${uid}`);
  const u = p.user;
  if (!settings) setTitle(u.name, true);
  let html = `<div class="profile-hero">
      ${ava(u, u.online, "xl")}
      <h2>${esc(u.name)}</h2>
      ${u.username ? `<a class="tg-user" href="https://t.me/${esc(u.username)}" target="_blank" rel="noopener"><bdi dir="ltr">@${esc(u.username)}</bdi></a>` : ""}
      ${u.title ? `<div class="muted">${esc(u.title)}</div>` : ""}
      <div class="small ${u.online ? "pos" : "muted"}" style="margin-top:4px">${u.online ? tr("● متصل الآن", "● Online now") : ago(u.last_seen)}</div>
      ${u.bio ? `<p class="bio">${esc(u.bio)}</p>` : ""}
      ${p.me ? `<div class="row" style="justify-content:center;gap:8px;margin-top:10px"><button class="btn sm ghost" id="edit">✏️ ${tr("تعديل الملف", "Edit profile")}</button>
        <button class="btn sm soft" id="pic">📷 ${u.photo ? tr("غيّر صورتك", "Change photo") : tr("أضف صورتك", "Add a photo")}</button>${u.photo ? `<button class="btn sm ghost" id="unpic" aria-label="${tr("شيل الصورة", "Remove photo")}">🗑</button>` : ""}</div>
        <input type="file" id="pic-in" accept="image/*" hidden>` : ""}
      ${S.me.admin && !S.me.admin.viewing && !p.me ? `<button class="btn sm soft" id="view-as" style="margin-top:10px">👁 ${tr("شوف التطبيق من عنده", "See the app as them")}</button>` : ""}
    </div>`;
  if (settings && S.me.admin && !S.me.admin.viewing) {
    html += `<button class="card row tap admin-card" id="view-pick"><span class="grow"><b>👁 ${tr("وضع الأدمن", "Admin mode")}</b>
      <div class="small muted">${tr("شوف التطبيق من عند أي شخص في الفريق، لايف", "See the app as anyone on the team, live")}</div></span><span class="muted">${tr("‹", "›")}</span></button>`;
  }
  if (!p.me && (p.i_owe || p.owes_me)) {
    html += `<div class="card row">${p.i_owe ? `<span class="grow">${tr("عليك له", "You owe them")} <b class="neg">${money(p.i_owe)}</b></span><button class="btn sm" data-transfer="${u.id}">💳 ${tr("حوّل", "Pay")}</button>`
      : `<span class="grow">${tr("لك عنده", "They owe you")} <b class="pos">${money(p.owes_me)}</b></span><button class="btn sm ghost" id="remind-u">🔔 ${tr("ذكّره", "Remind")}</button>`}</div>`;
  }
  // lists that grow (accounts, favourites, orders) stay one card tall: swipe sideways, or "see all"
  const many = p.methods.length > 1;
  const historyRow = (h) => `<a class="line list-item" href="#/order/${h.id}" style="color:inherit"><span class="grow"><b>${esc(h.restaurant)}</b><div class="small muted">#${h.id} · ${day(h.date)}</div></span><span class="price">${money(h.total)}</span></a>`;
  html += `<div class="section"><span>💳 ${tr("طرق الدفع", "Payment methods")} ${p.methods.length ? `<small>${p.methods.length}</small>` : ""}</span>${p.me ? `<button class="btn sm soft" id="addm">➕ ${tr("أضف", "Add")}</button>` : ""}</div>
    ${p.methods.length ? `<div class="${many ? "rail method-rail" : ""}">${p.methods.map((m) => methodCard(m, p.me)).join("")}</div>${many ? `<div class="hint rail-hint">${tr("اسحب للجنب عشان تشوف الباقي ←", "Swipe to see more →")}</div>` : ""}`
      : `<div class="card empty" style="padding:18px">${p.me ? tr("أضف حساباتك عشان الفريق يعرف وين يحوّل لك", "Add your accounts so the team knows where to pay you") : tr("ما أضاف طرق دفع بعد", "No payment methods yet")}</div>`}
    <div class="section">📊 ${tr("الإحصائيات", "Stats")}</div>${statsBlock(p.stats)}
    ${p.favorites.length ? `<div class="section"><span>❤️ ${tr(`${p.me ? "مطاعمي" : "مطاعمه"} المفضلة`, p.me ? "My favorite restaurants" : "Favorite restaurants")} <small>${p.favorites.length}</small></span></div>
      <div class="rail">${p.favorites.map((r) => `<a class="mini" href="#/r/${r.id}"><span class="mini-cover" style="${coverOf(r.name, r.id)}">${coverEmo(r.id, restEmoji(r))}</span><b class="ellipsis">${esc(r.name)}</b></a>`).join("")}</div>` : ""}
    <div class="section"><span>📜 ${p.me ? tr("آخر طلباتي", "My recent orders") : tr("آخر طلباته", "Recent orders")}</span>${p.history.length > 3 ? `<button class="btn sm ghost" id="all-orders">${tr(`عرض الكل (${p.history.length})`, `See all (${p.history.length})`)}</button>` : ""}</div>
    ${p.history.length ? `<div class="card list" style="padding:0 16px">${p.history.slice(0, 3).map(historyRow).join("")}</div>`
      : `<div class="card empty" style="padding:18px">${tr("ما فيه طلبات معتمدة بعد", "No confirmed orders yet")}</div>`}`;
  if (settings) html += settingsBlock();
  view.innerHTML = html;
  wireCopy(view);
  const big = $(".profile-hero .ava");
  big.onclick = () => { const img = $("img[src]", big); if (img) viewPhoto(img.src, u.name, ".profile-hero .ava"); };
  const edit = $("#edit");
  if (edit) edit.onclick = () => openSheet(`<p class="title">✏️ ${tr("ملفي", "My profile")}</p>
    <label class="field">${tr("المسمى / القسم", "Title / department")}</label><input class="input" id="pt" maxlength="40" placeholder="${tr("مثال: مطوّر، المبيعات", "e.g. Developer, Sales")}" value="${esc(u.title)}">
    <label class="field">${tr("نبذة", "Bio")}</label><textarea class="input" id="pb" maxlength="200" style="min-height:90px" placeholder="${tr("مثال: أحب الشاورما وأكره البصل 🧅", "e.g. Love shawarma, hate onions 🧅")}">${esc(u.bio)}</textarea>
    <div class="btns"><button class="btn" id="ok">${tr("حفظ", "Save")}</button><button class="btn ghost" id="no">${tr("رجوع", "Back")}</button></div>`, (b) => {
    $("#no", b).onclick = closeSheet;
    $("#ok", b).onclick = () => act(() => api("/profile", { title: $("#pt", b).value, bio: $("#pb", b).value }), tr("✅ تم الحفظ", "✅ Saved"));
  });
  const pic = $("#pic"), picIn = $("#pic-in"), unpic = $("#unpic");
  const setPic = async (image) => {
    const { photo } = await api("/profile/photo", { image });
    S.me.photo = photo;
  };
  if (pic) {
    pic.onclick = () => picIn.click();
    picIn.onchange = async () => {
      const f = picIn.files[0];
      if (!f) return;
      pic.disabled = true;
      pic.textContent = tr("⏳ جاري الرفع…", "⏳ Uploading…");
      act(async () => setPic(await squareImage(f, 384)), tr("✅ تم تحديث صورتك", "✅ Photo updated")).then((ok) => ok || render(true));
    };
  }
  if (unpic) unpic.onclick = () => confirmSheet(tr("تشيل صورتك؟", "Remove your photo?"), tr("🗑 نعم، شيلها", "🗑 Yes, remove it"), () => act(() => setPic(""), tr("تم", "Done")));
  const all = $("#all-orders");
  if (all) all.onclick = () => openSheet(`<p class="title">📜 ${p.me ? tr("طلباتي", "My orders") : tr(`طلبات ${esc(u.name)}`, `${esc(u.name)}'s orders`)} <small class="muted">${p.history.length}</small></p>
    <div class="list">${p.history.map(historyRow).join("")}</div>`, (b) => b.querySelectorAll("a").forEach((a) => a.addEventListener("click", closeSheet)));
  const addm = $("#addm");
  if (addm) addm.onclick = () => methodSheet(null);
  view.querySelectorAll("[data-edit-m]").forEach((b) => (b.onclick = () => methodSheet(p.methods.find((m) => m.id === +b.dataset.editM))));
  view.querySelectorAll("[data-del-m]").forEach((b) => (b.onclick = () =>
    confirmSheet(tr("حذف طريقة الدفع هذي؟", "Delete this payment method?"), tr("🗑 نعم، احذف", "🗑 Yes, delete"), () => act(() => api(`/pay-methods/${b.dataset.delM}`, undefined, "DELETE"), tr("تم الحذف", "Deleted")))));
  const rem = $("#remind-u");
  if (rem) rem.onclick = () => remindPerson(u);
  if (settings) wireSettings();
  const va = $("#view-as"), vp = $("#view-pick");
  if (va) va.onclick = () => viewAs(u.id);
  if (vp) vp.onclick = viewPicker;
}

function methodSheet(m) {
  let kind = m ? m.kind : "";
  const wallet = (k) => ["stcbank", "barq", "urpay"].includes(k);
  openSheet(`<p class="title">${m ? tr("تعديل طريقة الدفع", "Edit payment method") : tr("💳 طريقة دفع جديدة", "💳 New payment method")}</p>
    <div class="plat-grid">${Object.entries(S.me.pay_kinds).map(([k, t]) => `<button class="plat-opt ${k === kind ? "on" : ""}" data-k="${k}"><i style="background:${PAY[k]};color:#fff">${esc(t.slice(0, 1))}</i>${esc(t)}</button>`).join("")}</div>
    <div id="mlw" ${kind === "other" ? "" : "hidden"}><label class="field">${tr("اسم طريقة الدفع", "Payment method name")}</label><input class="input" id="ml" maxlength="30" placeholder="${tr("مثال: بنك الجزيرة، Apple Pay، كاش", "e.g. Bank transfer, Apple Pay, Cash")}" value="${esc(m && m.kind === "other" ? m.label : "")}"></div>
    <label class="field">${tr("اسم صاحب الحساب", "Account holder name")}</label><input class="input" id="mh" maxlength="60" value="${esc(m ? m.holder : S.me.name)}">
    <label class="field" id="mal">${wallet(kind) ? tr("رقم الجوال المربوط", "Linked mobile number") : tr("رقم الحساب", "Account number")}</label><input class="input num" id="ma" maxlength="40" inputmode="numeric" value="${esc(m ? m.account : "")}" placeholder="${wallet(kind) ? "05xxxxxxxx" : ""}">
    <label class="field">${tr("الآيبان (اختياري)", "IBAN (optional)")}</label><input class="input num" id="mi" maxlength="34" dir="ltr" placeholder="SA00 0000 0000 0000 0000 0000" value="${esc(m ? m.iban : "")}">
    <label class="field">${tr("ملاحظة (اختياري)", "Note (optional)")}</label><input class="input" id="mn" maxlength="100" placeholder="${tr("مثال: الأفضل التحويل على برق", "e.g. Barq preferred")}" value="${esc(m ? m.note : "")}">
    <div class="btns"><button class="btn" id="ok">${tr("حفظ", "Save")}</button><button class="btn ghost" id="no">${tr("رجوع", "Back")}</button></div>`, (b) => {
    b.querySelectorAll("[data-k]").forEach((el) => (el.onclick = () => {
      kind = el.dataset.k;
      b.querySelectorAll("[data-k]").forEach((x) => x.classList.toggle("on", x === el));
      $("#mal", b).textContent = wallet(kind) ? tr("رقم الجوال المربوط", "Linked mobile number") : tr("رقم الحساب", "Account number");
      $("#mlw", b).hidden = kind !== "other";
      if (kind === "other") $("#ml", b).focus();
      haptic(6);
    }));
    $("#no", b).onclick = closeSheet;
    $("#ok", b).onclick = () => {
      if (!kind) return toast(tr("اختر البنك أو المحفظة", "Pick a bank or wallet"), true);
      if (kind === "other" && !$("#ml", b).value.trim()) return toast(tr("اكتب اسم طريقة الدفع", "Enter the payment method name"), true);
      act(() => api("/pay-methods", { id: m ? m.id : 0, kind, label: $("#ml", b).value, holder: $("#mh", b).value, account: $("#ma", b).value, iban: $("#mi", b).value, note: $("#mn", b).value }), tr("✅ تم الحفظ", "✅ Saved"));
    };
  });
}

// ---------- more (my profile + settings) ----------

// the number every release bumps in index.html (app.js?v=N), so the version shown is always the one running
const APP_VERSION = new URL(document.currentScript?.src || location.href).searchParams.get("v") || "?";

function settingsBlock() {
  const p = pushState();
  return `<div class="section">${tr("⚙️ الإعدادات", "⚙️ Settings")}</div>
    <div class="card list" style="padding:0 16px">
      <a class="settings-row" href="#/orders"><span class="ic">🧾</span><span class="grow">${tr("طلبات الفريق السابقة", "Past team orders")}</span><span class="muted">${tr("‹", "›")}</span></a>
      <a class="settings-row" href="#/month"><span class="ic">🏆</span><span class="grow">${tr("لوحة الشهر", "Monthly leaderboard")}</span><span class="muted">${tr("‹", "›")}</span></a>
      <a class="settings-row" href="#/balances"><span class="ic">📊</span><span class="grow">${tr("أرصدة الفريق", "Team balances")}</span><span class="muted">${tr("‹", "›")}</span></a>
    </div>
    <div class="card">
      <div class="small muted" style="margin-bottom:6px">${tr("🌐 اللغة · Language", "🌐 Language · اللغة")}</div>
      <div class="seg" id="lang">${[["ar", "العربية"], ["en", "English"]].map(([k, name]) =>
        `<button data-l="${k}" lang="${k}" class="${LANG === k ? "on" : ""}">${name}</button>`).join("")}</div>
    </div>
    <div class="card">
      <div class="small muted" style="margin-bottom:6px">${tr("🌓 المظهر", "🌓 Appearance")}</div>
      <div class="seg" id="theme">${[["auto", tr("تلقائي", "Auto")], ["light", tr("☀️ فاتح", "☀️ Light")], ["dark", tr("🌙 داكن", "🌙 Dark")]].map(([k, t]) =>
        `<button data-t="${k}" class="${theme() === k ? "on" : ""}">${t}</button>`).join("")}</div>
      <div class="row between" style="margin-top:6px"><span>${tr("🔊 أصوات التطبيق", "🔊 App sounds")}</span>
        <span class="row" style="gap:6px"><button class="btn sm soft" id="snd-test">${tr("جرّب الصوت", "Test sound")}</button>
        <button class="btn sm ${soundOn() ? "" : "ghost"}" id="snd">${soundOn() ? tr("مفعّل", "On") : tr("مطفي", "Off")}</button></span></div>
      <div class="hint">${tr("أصوات هادية للتأكيد والدفع والإشعارات، وصفّارة عالية 🚨 بس لما يوصل الأكل. تشتغل والتطبيق مفتوح؛ والتطبيق مقفل يطلع صوت إشعار الجوال العادي.", "Soft sounds for confirmations, payments and notifications, and a loud 🚨 siren only when the food arrives. They play while the app is open; when it's closed you get your phone's normal notification sound.")}</div>
    </div>
    <div class="card">
      ${p === "on" ? `<div class="row between"><span>${tr("🔔 الإشعارات مفعّلة", "🔔 Notifications are on")}</span><button class="btn sm soft" id="test">${tr("تجربة", "Test")}</button></div>`
      : p === "install" ? tr(`📲 على الآيفون: افتح هذا الموقع في Safari ثم <b>مشاركة ← إضافة إلى الشاشة الرئيسية</b>، وافتح التطبيق من الشاشة الرئيسية لتفعيل الإشعارات.`, `📲 On iPhone: open this site in Safari, tap <b>Share → Add to Home Screen</b>, then open the app from your home screen to turn on notifications.`)
      : p === "denied" ? tr(`🔕 الإشعارات ممنوعة لهذا التطبيق. فعّلها من إعدادات الجهاز.`, `🔕 Notifications are blocked for this app. Turn them on in your device settings.`)
      : p === "unsupported" ? tr(`هذا المتصفح لا يدعم الإشعارات.`, `This browser doesn't support notifications.`)
      : `<div class="row between"><span>${tr("🔕 الإشعارات غير مفعّلة", "🔕 Notifications are off")}</span><button class="btn sm" id="en">${tr("تفعيل", "Turn on")}</button></div>`}
    </div>
    <div class="btns"><button class="btn ghost" id="out">${tr("تسجيل الخروج", "Log out")}</button></div>
    <div class="app-version">${tr("إصدار التطبيق", "App version")} <bdi dir="ltr">v${APP_VERSION}</bdi></div>`;
}

function wireSettings() {
  const on = (s, f) => { const el = $(s); if (el) el.onclick = f; };
  on("#en", enablePush);
  on("#test", () => act(() => api("/push/test", {}), tr("أُرسل إشعار تجربة", "Test notification sent")));
  on("#snd-test", () => {
    openSheet(`<p class="title">${tr("🔊 جرّب الأصوات", "🔊 Try the sounds")}</p><div class="card list" style="padding:0 16px">${[
      ["chime", tr("🔔 إشعار", "🔔 Notification")], ["pop", tr("🛒 أضفت للسلة", "🛒 Added to cart")], ["success", tr("✅ أكدت طلبك", "✅ Order confirmed")], ["cash", tr("💸 دفع واستلام", "💸 Paid & received")], ["soft", tr("↩️ إلغاء", "↩️ Cancel")], ["alarm", tr("🚨 وصل الأكل (عالي)", "🚨 Food's here (loud)")]]
      .map(([k, t]) => `<button class="person-row" style="width:100%;border:0;background:none;text-align:start" data-snd="${k}">${t}</button>`).join("")}</div>`,
    (b) => b.querySelectorAll("[data-snd]").forEach((x) => x.onclick = () => x.dataset.snd === "alarm" ? alarm(true) : sfx(x.dataset.snd, true)));
  });
  on("#snd", () => { localStorageSet("sound", soundOn() ? "0" : "1"); render(true); });
  document.querySelectorAll("#theme [data-t]").forEach((b) => b.onclick = () => { setTheme(b.dataset.t); render(true); });
  document.querySelectorAll("#lang [data-l]").forEach((b) => b.onclick = () => setLang(b.dataset.l));
  on("#out", () => confirmSheet(tr("تسجيل الخروج من هذا الجهاز؟", "Log out of this device?"), tr("نعم، اخرج", "Yes, log out"), async () => {
    await api("/logout", {}).catch(() => {});
    forgetCache();
    closeSheet();
    S.me = null;
    showLogin();
  }));
}

async function pageMore() {
  setTitle(tr("حسابي", "Me"));
  await pageProfile(S.me.id, true);
}

// ---------- offers ----------
// read every 15 minutes from public Telegram offer channels (or pasted by hand), see foodbot/offers.py

function rememberOffers(list) {
  S.offers = S.offers || new Map();
  (list || []).forEach((o) => S.offers.set(o.id, o));
}
const offerRest = (o) => o.restaurant_id && (S.data.rests || []).find((r) => r.id === o.restaurant_id);
const offerEmoji = (o) => { const r = offerRest(o); return r ? restEmoji(r) : typeEmoji(`${o.name} ${o.headline} ${o.text.slice(0, 160)}`); };
const offerDeal = (o) => (o.pct ? `${o.pct}%` : o.amount ? `${amount(o.amount)} ${tr("ر.س", "SAR")}` : "");
const offerCond = (o) => [o.min ? tr(`حد أدنى ${money(o.min)}`, `Min. order ${money(o.min)}`) : "", o.max ? tr(`بحد أقصى ${money(o.max)}`, `Up to ${money(o.max)} off`) : ""].filter(Boolean).join(" · ");
const offerApps = (o) => o.apps.map((a) => PLAT[a.key]
  ? `<span class="plat" style="background:${PLAT[a.key][0]};color:${PLAT[a.key][1]}">${esc(a.name)}</span>`
  : `<span class="plat plain">${esc(a.name)}</span>`).join("");
const codeChips = (codes) => codes.map((c) => `<button class="code-chip" data-code="${esc(c)}" aria-label="${tr(`انسخ الكود ${esc(c)}`, `Copy code ${esc(c)}`)}"><b dir="ltr">${esc(c)}</b><span>${tr("📋 نسخ", "📋 Copy")}</span></button>`).join("");
function offerEnds(o) {
  const s = o.expires_at - now();
  return s < 3600 ? tr(`⏳ باقي ${countdown(o.expires_at)}`, `⏳ ${countdown(o.expires_at)} left`) : s < 86400 ? tr(`⏳ ينتهي ${clock(o.expires_at)}`, `⏳ Ends ${clock(o.expires_at)}`) : tr(`📅 لين ${day(o.expires_at)}`, `📅 Until ${day(o.expires_at)}`);
}

const offerNote = (o) => (o.reports ? tr("⚠️ واحد قال الكود ما يشتغل", "⚠️ Someone said the code doesn't work") : o.manual_by ? tr("✍️ من الفريق", "✍️ Added by the team") : "");

function offerCard(o) {
  return `<div class="card offer" id="offer-${o.id}" data-offer="${o.id}" role="button" tabindex="0">
    <div class="offer-top"><span class="offer-emo" style="${coverOf(o.name, o.restaurant_id)}">${coverEmo(o.restaurant_id, offerEmoji(o))}</span>
      <div class="grow" style="min-width:0"><b class="ellipsis offer-name">${esc(o.name)}</b>
        <div class="offer-meta">${o.restaurant_id ? `<span class="pill ok">${tr("⭐ من مطاعمنا", "⭐ Our spot")}</span>` : ""}${offerApps(o)}<span>${since(o.posted_at)}</span></div></div>
      ${offerDeal(o) ? `<span class="offer-pct">${offerDeal(o)}</span>` : ""}</div>
    ${o.headline ? `<div class="offer-head">${esc(o.headline)}</div>` : ""}
    ${offerCond(o) ? `<div class="small muted">${offerCond(o)}</div>` : ""}
    ${o.codes.length ? `<div class="codes">${codeChips(o.codes)}</div>` : ""}
    <div class="offer-foot"><span>${offerEnds(o)}</span><span class="ellipsis">${offerNote(o)}</span></div>
  </div>`;
}

function reportOffer(id) {
  haptic(8);
  return act(async () => {
    const { hidden } = await api(`/offers/${id}/report`, {});
    toast(hidden ? tr("👎 شِلنا العرض، شكراً", "👎 Offer removed, thanks") : tr("شكراً، بلّغنا الفريق", "Thanks, we've told the team"));
  }, "", "soft");
}

/** On a restaurant or an open order: "this place has an offer", with its code one tap away. */
const offerBanner = (x) => x ? `<div class="banner offer-banner" data-offer-link="${x.id}" role="button">🔥
  <span class="grow"><b>${tr("عليه عرض: ", "Offer: ")}${esc(x.headline || tr("شوف التفاصيل", "See details"))}</b><div class="small muted">${x.codes.length ? tr("انسخ الكود وحطه وقت الطلب", "Copy the code and use it when you order") : tr("اضغط للتفاصيل", "Tap for details")}</div></span>
  ${codeChips(x.codes.slice(0, 1))}</div>` : "";

async function orderFrom(o) {
  const r = offerRest(o);
  if (!r) {
    closeSheet();
    return newRestaurant(o.name);
  }
  const home = await api("/home").catch(() => ({ orders: [] }));
  const open = home.orders.find((x) => x.restaurant_id === r.id && x.status === "open");
  closeSheet();
  location.hash = open ? `#/order/${open.id}` : `#/new/${r.id}`;
}

/** Everything about one offer, with "order from it" and "the code doesn't work". */
function offerSheet(o) {
  const r = offerRest(o);
  openSheet(`<div class="sheet-hero" style="${coverOf(o.name, o.restaurant_id)}">${coverEmo(o.restaurant_id, offerEmoji(o))}</div>
    <div class="row between"><p class="title">${esc(o.name)}</p>${offerDeal(o) ? `<span class="offer-pct">${offerDeal(o)}</span>` : ""}</div>
    <div class="offer-meta" style="margin-top:4px">${r ? `<span class="pill ok">${tr("⭐ من مطاعمنا", "⭐ Our spot")}</span>` : ""}${offerApps(o)}<span>${since(o.posted_at)}</span></div>
    ${o.headline ? `<div class="offer-head">${esc(o.headline)}</div>` : ""}
    ${offerCond(o) ? `<div class="small muted">${offerCond(o)}</div>` : ""}
    ${o.codes.length ? `<div class="codes big">${codeChips(o.codes)}</div>` : ""}
    <div class="small muted" style="margin-top:8px">${offerEnds(o)}${o.reports ? tr(` · ⚠️ ${o.reports === 1 ? "واحد قال" : `${o.reports} قالوا`} الكود ما يشتغل`, o.reports === 1 ? " · ⚠️ 1 person says the code doesn't work" : ` · ⚠️ ${o.reports} people say the code doesn't work`) : ""}</div>
    ${o.text ? `<div class="offer-text">${esc(o.text)}</div>` : ""}
    <div class="btns"><button class="btn" id="go">${r ? tr("🍽 اطلب منه", "🍽 Order from here") : tr("🏪 أضفه لمطاعمنا", "🏪 Add to our spots")}</button>
      <button class="btn danger" id="dead" ${o.reported ? "disabled" : ""}>${o.reported ? tr("✓ بلّغت عنه", "✓ Reported") : tr("👎 الكود ما يشتغل", "👎 Code doesn't work")}</button></div>`, (b) => {
    $("#go", b).onclick = () => orderFrom(o);
    $("#dead", b).onclick = () => { if (!o.reported) reportOffer(o.id); };
  });
}

function addOfferSheet() {
  openSheet(`<p class="title">${tr("✍️ أضف عرض", "✍️ Add an offer")}</p>
    <label class="field">${tr("الصق رسالة العرض", "Paste the offer message")}</label>
    <textarea class="input" id="ot" rows="7" maxlength="2000" placeholder="${tr("مايسترو بيتزا 🍕&#10;خصم 50% على كامل المنيو&#10;الكود: RETURN50", "Maestro Pizza 🍕&#10;50% off the whole menu&#10;Code: RETURN50")}"></textarea>
    <div class="hint">${tr("التطبيق يطلّع منها المطعم والخصم والكود لحاله.", "The app picks out the restaurant, discount and code by itself.")}</div>
    <div class="btns"><button class="btn" id="add">${tr("🔥 أضف", "🔥 Add")}</button><button class="btn ghost" id="no">${tr("رجوع", "Back")}</button></div>`, (b) => {
    $("#no", b).onclick = closeSheet;
    $("#add", b).onclick = () => act(async () => {
      const { id } = await api("/offers", { text: $("#ot", b).value });
      S.ui.offerOpen = id;
    }, tr("🔥 أُضيف العرض", "🔥 Offer added"), "success");
    setTimeout(() => $("#ot", b).focus(), 250);
  });
}

async function pageOffers(id) {
  setTitle(tr("🔥 العروض", "🔥 Offers"));
  const [d, all] = await Promise.all([api("/offers"), api("/restaurants")]);
  S.data.rests = all.restaurants;
  rememberOffers(d.active);
  const f = S.ui.offf || "all";
  const picks = { all: () => true, ours: (o) => o.restaurant_id, codes: (o) => o.codes.length, apps: (o) => o.apps.length };
  const list = d.active.filter(picks[f] || picks.all);
  const n = (k) => d.active.filter(picks[k]).length;
  view.innerHTML = `
    <div class="row between" style="margin-top:6px"><span class="muted small">${tr(`${d.active.length} عرض شغّال`, `${d.active.length} live ${d.active.length === 1 ? "offer" : "offers"}`)}</span>
      <button class="btn sm soft" id="add-offer">${tr("✍️ أضف عرض", "✍️ Add offer")}</button></div>
    <div class="rail rail-sm" id="of" style="margin-top:10px">${[["all", tr("الكل", "All")], ["ours", tr("⭐ مطاعمنا", "⭐ Our spots")], ["codes", tr("🎟 فيها كود", "🎟 With code")], ["apps", tr("🛵 تطبيقات التوصيل", "🛵 Delivery apps")]]
      .map(([k, l]) => `<button class="chip ${f === k ? "on" : ""}" data-k="${k}">${l} <small>${n(k)}</small></button>`).join("")}</div>
    ${list.length ? list.map(offerCard).join("") : `<div class="card empty"><span class="emoji">🔥</span>${d.active.length ? tr("ما فيه عروض هنا", "No offers here") : tr("ما فيه عروض شغّالة الحين", "No live offers right now")}<div class="small" style="margin-top:6px">${tr("نشيّك على العروض الجديدة كل ربع ساعة", "We check for new offers every 15 minutes")}</div></div>`}`;
  view.querySelectorAll("#of [data-k]").forEach((b) => (b.onclick = () => { S.ui.offf = b.dataset.k; haptic(6); render(true); }));
  $("#add-offer").onclick = addOfferSheet;
  // opened from a restaurant's banner (#/offers/12) or right after adding one: show that offer once
  const want = +id || S.ui.offerOpen;
  if (want && S.ui.offerShown !== want && S.offers.get(want)) {
    S.ui.offerShown = want;
    S.ui.offerOpen = 0;
    offerSheet(S.offers.get(want));
  }
}

const monthFmt = new Intl.DateTimeFormat(tr("ar-SA-u-ca-gregory-nu-latn", "en-GB"), { timeZone: "Asia/Riyadh", month: "long", year: "numeric" });
const weekdayFmt = new Intl.DateTimeFormat(tr("ar-SA-u-nu-latn", "en-GB"), { timeZone: "Asia/Riyadh", weekday: "long" });

/** Past orders: what each one cost me, what is paid and what is still owed, grouped by month. */
async function pageOrders() {
  setTitle(tr("الطلبات", "Orders"));
  const [{ orders, summary: t }, home] = await Promise.all([api("/past"), api("/home")]);
  const f = S.ui.past || "all";
  const unpaid = (o) => (o.me && o.me.unpaid) || (o.collect && o.collect.unpaid);
  const pick = { all: () => true, mine: (o) => o.me, org: (o) => o.collect, open: unpaid }[f] || (() => true);
  const list = orders.filter(pick);
  const months = [...new Map(list.map((o) => [monthFmt.format(new Date(o.at * 1000)), []])).entries()];
  list.forEach((o) => months.find(([k]) => k === monthFmt.format(new Date(o.at * 1000)))[1].push(o));
  const n = (k) => orders.filter({ mine: (o) => o.me, org: (o) => o.collect, open: unpaid }[k]).length;
  // orders still going (open, being ordered, on the way) sit on top, the same cards as on the home page
  view.innerHTML = `${home.orders.length ? `<div class="section" style="margin-top:4px">${tr("🔥 شغّالة الحين", "🔥 Going on now")} <small>${home.orders.length}</small></div>
    ${home.orders.map(orderLive).join("")}<div class="section">${tr("الطلبات السابقة", "Past orders")}</div>` : ""}
    <div class="po-stats">
      <div><small>${tr("طلبات شاركت فيها", "Orders joined")}</small><b>${t.joined}</b></div>
      <div><small>${tr("صرفت الشهر هذا", "Spent this month")}</small><b>${money(t.month)}</b></div>
      <div><small>${tr("صرفت من البداية", "Spent all time")}</small><b>${money(t.spent)}</b></div>
    </div>
    ${t.owe || t.due ? `<a class="po-due card tap" href="#/money">
      ${t.owe ? `<span class="neg">${tr(`⏳ عليك <b>${money(t.owe)}</b> من طلبات ما انسدّت`, `⏳ You owe <b>${money(t.owe)}</b> from unpaid orders`)}</span>` : ""}
      ${t.due ? `<span class="pos">${tr(`💰 لك <b>${money(t.due)}</b> عند الفريق من طلبات نظّمتها`, `💰 The team owes you <b>${money(t.due)}</b> from orders you organized`)}</span>` : ""}
      <span class="muted small">${tr("روح لحساباتي ‹", "Go to Balance ›")}</span></a>` : ""}
    <div class="rail rail-sm" id="pf" style="margin-top:12px">${[["all", tr("الكل", "All"), orders.length], ["mine", tr("شاركت فيها", "Joined"), n("mine")], ["org", tr("👑 نظّمتها", "👑 Organized"), n("org")], ["open", tr("⏳ غير مسدّدة", "⏳ Unpaid"), n("open")]]
      .map(([k, l, c]) => `<button class="chip ${f === k ? "on" : ""}" data-k="${k}">${l} <small>${c}</small></button>`).join("")}</div>
    ${months.length ? months.map(([m, os]) => `<div class="section row between"><span>${m}</span>
        <small>${ordersCount(os.filter((o) => o.status === "finalized").length)}${os.some((o) => o.me) ? `${tr(" · نصيبك ", " · Your share ")}${money(os.reduce((a, o) => a + (o.me ? o.me.share : 0), 0))}` : ""}</small></div>
      ${os.map(pastCard).join("")}`).join("")
    : `<div class="card empty"><span class="emoji">🧾</span>${orders.length ? tr("ما فيه طلبات هنا", "No orders here") : tr("لا توجد طلبات سابقة بعد", "No past orders yet")}</div>`}`;
  view.querySelectorAll("#pf [data-k]").forEach((b) => b.onclick = () => { S.ui.past = b.dataset.k; haptic(6); render(true); });
  // keep the cards someone opened open when the page refreshes in the background
  S.ui.pastOpen = S.ui.pastOpen || new Set();
  view.querySelectorAll(".po").forEach((el) => el.ontoggle = () => S.ui.pastOpen[el.open ? "add" : "delete"](+el.dataset.id));
}

const ordersCount = (k) => tr(k === 1 ? "طلب واحد" : k === 2 ? "طلبين" : k <= 10 ? `${k} طلبات` : `${k} طلب`, k === 1 ? "1 order" : `${k} orders`);

function pastStatus(o) {
  if (o.status === "cancelled") return `<span class="pill gray">${tr("❌ ملغي", "❌ Cancelled")}</span>`;
  if (o.collect) return o.collect.unpaid ? `<span class="pill warn">${tr(`👑 باقي لك ${money(o.collect.unpaid)}`, `👑 ${money(o.collect.unpaid)} owed to you`)}</span>` : `<span class="pill ok">${tr("👑 انسدّ كله", "👑 All paid")}</span>`;
  if (!o.me) return `<span class="pill gray">${tr("ما شاركت", "Didn't join")}</span>`;
  if (!o.me.unpaid) return `<span class="pill ok">${tr("✅ مدفوع", "✅ Paid")}</span>`;
  return o.me.unpaid < o.me.share ? `<span class="pill warn">${tr(`⏳ باقي ${money(o.me.unpaid)}`, `⏳ ${money(o.me.unpaid)} left`)}</span>` : `<span class="pill bad">${tr("⏳ ما انسدّ", "⏳ Unpaid")}</span>`;
}

function pastCard(o) {
  const split = o.kind === "split", off = o.status === "cancelled";
  const d = split ? new Date(`${o.meal_on}T12:00:00+03:00`) : new Date(o.at * 1000);
  const c = o.collect, paid = c && c.total ? Math.round(100 * (c.total - c.unpaid) / c.total) : 0;
  return `<details class="po card ${off ? "off" : ""}" data-id="${o.id}" ${S.ui.pastOpen?.has(o.id) ? "open" : ""}>
    <summary class="po-head">
      <span class="po-cover" style="${coverOf(o.restaurant, o.restaurant_id)}">${coverEmo(o.restaurant_id, restEmoji(o))}</span>
      <span class="grow" style="min-width:0">
        <b class="ellipsis">${esc(o.restaurant)}</b>
        <span class="po-sub">${split ? `<span class="pill gray">${tr("🧾 قطة", "🧾 Split")}</span> ${weekdayFmt.format(d)} ${dateFmt.format(d)}` : `${weekdayFmt.format(d)} ${day(o.at)} · ${clock(o.at)}`}${o.platform && !split ? ` · <i class="pdot" style="background:${PLAT[o.platform][0]}"></i>${esc(platOf(o))}` : ""}</span>
        <span class="po-sub">${split ? (o.creator.id === S.me.id ? tr("💳 أنت اللي دفعت", "💳 You paid") : tr(`دفعها ${esc(o.creator.name)}`, `Paid by ${esc(o.creator.name)}`))
          : o.creator.id === S.me.id ? tr("👑 أنت المنظم", "👑 You organized") : tr(`المنظم ${esc(o.creator.name)}`, `Organizer: ${esc(o.creator.name)}`)}${o.people ? ` · 👥 ${o.people}` : ""}${o.shared ? tr(" · فاتورة مشتركة", " · Split bill") : ""}</span>
      </span>
      <span class="po-amt">${o.me ? `<b>${money(o.me.share)}</b><small>${tr("نصيبك", "Your share")}</small>` : off ? "" : `<b class="muted">${money(o.total)}</b><small>${tr("الإجمالي", "Total")}</small>`}${pastStatus(o)}</span>
    </summary>
    <div class="po-body">
      ${o.me && o.me.items.length ? `<div class="po-h">${tr("🍽 طلبك", "🍽 Your order")}</div>${o.me.items.map((i) => `<div class="po-line"><span class="grow">${i.qty > 1 ? `<b>${i.qty}×</b> ` : ""}${esc(i.name)}${i.with?.length ? ` <span class="muted small">${tr("👥 مع", "👥 with")} ${i.with.map((u) => esc(firstName(u))).join(tr("، ", ", "))}</span>` : ""}</span>${o.shared ? "" : `<span>${money(i.price)}</span>`}</div>`).join("")}` : ""}
      ${off ? `<div class="muted small">${tr("انلغى الطلب وما انحسب على أحد شيء.", "This order was cancelled — nobody was charged.")}</div>` : `
      <div class="po-h">${tr("🧾 الفاتورة", "🧾 Bill")}</div>
      <div class="po-line"><span class="grow">${tr(`إجمالي الطلب (${o.people} ${o.people === 1 ? "شخص" : "أشخاص"})`, `Order total (${o.people} ${o.people === 1 ? "person" : "people"})`)}</span><b>${money(o.total)}</b></div>
      ${o.delivery ? `<div class="po-line muted"><span class="grow">${tr("🛵 التوصيل", "🛵 Delivery")}</span><span>${money(o.delivery)}</span></div>` : ""}
      ${o.service ? `<div class="po-line muted"><span class="grow">${tr("رسوم الخدمة", "Service fee")}</span><span>${money(o.service)}</span></div>` : ""}
      ${o.me ? `<div class="po-line"><span class="grow">${tr("نصيبك", "Your share")}</span><b>${money(o.me.share)}</b></div>
        ${o.creator.id !== S.me.id ? `<div class="po-line ${o.me.unpaid ? "neg" : "pos"}"><span class="grow">${o.me.unpaid ? tr(`باقي عليك لـ ${esc(o.creator.name)}`, `You still owe ${esc(o.creator.name)}`) : tr(`سدّدت لـ ${esc(o.creator.name)}`, `You paid ${esc(o.creator.name)}`)}</span><b>${o.me.unpaid ? money(o.me.unpaid) : "✅"}</b></div>` : ""}` : ""}
      ${c && c.people.length ? `<div class="po-h">${tr(`👑 التحصيل · ${money(c.total - c.unpaid)} من ${money(c.total)}`, `👑 Collected · ${money(c.total - c.unpaid)} of ${money(c.total)}`)}</div>
        <div class="po-bar"><i style="width:${paid}%"></i></div>
        ${c.people.map((p) => `<div class="po-line"><span class="grow row" style="gap:8px">${ava(p.user)}${esc(p.user.name)}</span>
          ${p.unpaid ? `<span class="neg">${tr(`باقي ${money(p.unpaid)}`, `${money(p.unpaid)} left`)}</span>` : `<span class="pos">✅ ${money(p.share)}</span>`}</div>`).join("")}` : ""}`}
      <a class="btn soft block" href="#/order/${o.id}" style="margin-top:12px">${split ? tr("افتح القطة ‹", "Open the split ›") : tr(`افتح الطلب #${o.id} ‹`, `Open order #${o.id} ›`)}</a>
    </div></details>`;
}

async function pageMonth(y, m) {
  const d = await api("/month" + (y ? `?y=${y}&m=${m}` : ""));
  setTitle(tr(`🏆 لوحة ${d.title}`, `🏆 ${d.title} leaderboard`), true);
  const prev = d.month === 1 ? [d.year - 1, 12] : [d.year, d.month - 1];
  const next = d.month === 12 ? [d.year + 1, 1] : [d.year, d.month + 1];
  view.innerHTML = `<div class="btns" style="margin-top:0"><a class="btn ghost sm" href="#/month/${prev[0]}/${prev[1]}">${tr("→ السابق", "← Previous")}</a><a class="btn ghost sm" href="#/month/${next[0]}/${next[1]}">${tr("التالي ←", "Next →")}</a></div>
    ${d.awards && d.awards.length ? `<div class="awards">${d.awards.map((a, i) => `<div class="award ${i === 0 ? "first" : ""}">
        <span class="ae">${a.emoji}</span><small>${esc(a.title)}</small>
        <div class="avas">${a.users.map((u) => `<a href="#/u/${u.id}">${ava(u, false, i === 0 ? "lg" : "")}</a>`).join("")}</div>
        <b class="ellipsis">${a.users.map((u) => `<bdi>${esc(u.name.split(" ")[0])}</bdi>`).join(tr("، ", ", "))}</b><span class="small muted">${esc(a.value)}</span></div>`).join("")}</div>
      ${d.top_item ? `<div class="card row" style="gap:10px;margin-top:12px"><span style="font-size:28px">${dishEmoji(d.top_item.name)}</span><span class="grow"><span class="small muted">${tr("صنف الشهر", "Item of the month")}</span><br><b>${esc(d.top_item.name)}</b></span><span class="pill">${d.top_item.qty}×</span></div>` : ""}` : ""}
    ${d.orders ? `<div class="section">${tr("📊 الأرقام", "📊 The numbers")}</div><div class="row" style="gap:10px"><div class="card grow" style="text-align:center"><div class="muted small">${tr("الطلبات", "Orders")}</div><div class="big">${d.orders}</div></div>
      <div class="card grow" style="text-align:center"><div class="muted small">${tr("إجمالي الصرف", "Total spent")}</div><div class="big">${money(d.total)}</div></div></div>
      <div class="section">${tr("👤 صرف كل شخص", "👤 Spend per person")}</div><div class="card list">${d.people.map((p, i) => `<a class="line list-item" href="#/u/${p.user.id}" style="color:inherit"><span>${i + 1}.</span>${ava(p.user)}<span class="grow">${esc(p.user.name)}</span><span class="price">${money(p.total)}</span></a>`).join("")}</div>
      <div class="section">${tr("🏆 أكثر المطاعم طلباً", "🏆 Most ordered restaurants")}</div><div class="card list">${d.restaurants.map((r, i) => `<div class="line list-item"><span class="grow">${i + 1}. ${esc(r.name)}</span><span>${tr(`${r.orders} طلب`, `${r.orders} ${r.orders === 1 ? "order" : "orders"}`)}</span></div>`).join("")}</div>`
    : `<div class="card empty"><span class="emoji">📅</span>${tr(`لا توجد طلبات معتمدة في ${esc(d.title)}`, `No confirmed orders in ${esc(d.title)}`)}</div>`}`;
}

// ---------- push ----------

const standalone = () => window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
const isIOS = () => /iPhone|iPad|iPod/.test(navigator.userAgent);

function pushState() {
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
    return isIOS() && !standalone() ? "install" : "unsupported";
  }
  if (Notification.permission === "denied") return "denied";
  if (Notification.permission === "granted" && localStorageGet("push") === "1") return "on";
  return "off";
}

function localStorageGet(k) {
  try { return localStorage.getItem(k); } catch { return null; }
}
function localStorageSet(k, v) {
  try { localStorage.setItem(k, v); } catch {}
}

function b64ToBytes(s) {
  const pad = "=".repeat((4 - (s.length % 4)) % 4);
  const raw = atob((s + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

async function enablePush() {
  try {
    const perm = await Notification.requestPermission();
    if (perm !== "granted") return toast(tr("لم يتم السماح بالإشعارات", "Notifications weren't allowed"), true);
    const reg = await navigator.serviceWorker.ready;
    let sub = await reg.pushManager.getSubscription();
    if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(S.me.vapid) });
    await api("/push/subscribe", { subscription: sub.toJSON() });
    localStorageSet("push", "1");
    toast(tr("🔔 تم تفعيل الإشعارات", "🔔 Notifications turned on"));
    render(true);
  } catch (e) {
    toast(tr("تعذّر تفعيل الإشعارات: ", "Couldn't turn on notifications: ") + (e.message || e), true);
  }
}

/** Keep the server's copy of this device's push subscription fresh. */
async function syncPush() {
  if (pushState() !== "on") return;
  try {
    const reg = await navigator.serviceWorker.ready;
    const sub = await reg.pushManager.getSubscription();
    if (sub) await api("/push/subscribe", { subscription: sub.toJSON() });
    else localStorageSet("push", "0");
  } catch {}
}

/** The middle square of a photo, `size` px (profile photos and logos). Logos keep transparency as PNG. */
async function squareImage(file, size, type = "image/jpeg") {
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise((ok, bad) => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => bad(new Error(tr("ما قدرت أفتح الصورة", "Couldn't open the photo"))); i.src = url; });
    const side = Math.min(img.naturalWidth, img.naturalHeight);
    const c = document.createElement("canvas");
    c.width = c.height = Math.min(size, side);
    c.getContext("2d").drawImage(img, (img.naturalWidth - side) / 2, (img.naturalHeight - side) / 2, side, side, 0, 0, c.width, c.height);
    return c.toDataURL(type, 0.9);
  } finally {
    URL.revokeObjectURL(url);
  }
}

/** Phone photos are large: send at most 2400px on the long side, as JPEG. */
async function shrinkImage(file, max = 2400) {
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise((ok, bad) => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => bad(new Error(tr("ما قدرت أفتح الصورة", "Couldn't open the photo"))); i.src = url; });
    const k = Math.min(1, max / Math.max(img.naturalWidth, img.naturalHeight));
    const c = document.createElement("canvas");
    c.width = Math.round(img.naturalWidth * k);
    c.height = Math.round(img.naturalHeight * k);
    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    return c.toDataURL("image/jpeg", 0.9);
  } finally {
    URL.revokeObjectURL(url);
  }
}

// ---------- theme + alarm sound ----------

const theme = () => { const t = localStorageGet("theme"); return t === "light" || t === "dark" ? t : "auto"; };
function setTheme(t) {
  localStorageSet("theme", t);
  if (t === "auto") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = t;
  barColor();
}

/** The phone's top bar (clock, battery) takes the page's background, in light and dark, also when chosen in the app. */
function barColor() {
  const t = document.documentElement.dataset.theme;
  document.querySelectorAll('meta[name="theme-color"]').forEach((m) => {
    const mode = (m.dataset.media ??= m.media || "").includes("dark") ? "dark" : "light";
    if (t) { m.media = ""; m.content = t === "dark" ? "#0E0E11" : "#F6F6F8"; }
    else { m.media = m.dataset.media; m.content = mode === "dark" ? "#0E0E11" : "#F6F6F8"; }
  });
}
barColor();

/** Switch the app's language: the server keeps it for this person's notifications, then the app starts over in it. */
async function setLang(l) {
  if (l === LANG) return;
  localStorageSet("lang", l);
  await api("/lang", { lang: l }).catch(() => {});
  forgetCache();
  location.reload();
}

const soundOn = () => localStorageGet("sound") !== "0";
let audio = null;
// Browsers only let a page make sound after a tap, so open the audio on the first one
function unlockAudio() {
  try {
    audio = audio || new (window.AudioContext || window.webkitAudioContext)();
    if (audio.state === "suspended") audio.resume();
  } catch {}
}
["pointerdown", "keydown"].forEach((ev) => document.addEventListener(ev, unlockAudio, { capture: true, passive: true }));

/** A loud siren (rising and falling square wave), about 3 seconds. */
function alarm(force = false) {
  if (!force && !soundOn()) return;
  unlockAudio();
  if (!audio) return;
  const t0 = audio.currentTime + 0.05;
  const out = audio.createDynamicsCompressor();
  out.connect(audio.destination);
  const gain = audio.createGain();
  gain.gain.setValueAtTime(0, t0);
  gain.gain.linearRampToValueAtTime(1, t0 + 0.03);
  gain.gain.setValueAtTime(1, t0 + 2.9);
  gain.gain.linearRampToValueAtTime(0, t0 + 3);
  gain.connect(out);
  for (const [type, mul] of [["square", 1], ["sawtooth", 1.5]]) {
    const osc = audio.createOscillator();
    osc.type = type;
    for (let i = 0; i < 6; i++) {
      osc.frequency.setValueAtTime(650 * mul, t0 + i * 0.5);
      osc.frequency.linearRampToValueAtTime(1500 * mul, t0 + i * 0.5 + 0.25);
      osc.frequency.linearRampToValueAtTime(650 * mul, t0 + i * 0.5 + 0.5);
    }
    osc.connect(gain);
    osc.start(t0);
    osc.stop(t0 + 3);
  }
  if (navigator.vibrate) navigator.vibrate([600, 150, 600, 150, 1200]);
}

// Soft sounds for everything else: [frequency Hz, start s, length s, wave, volume]
const SOUNDS = {
  chime: [[880, 0, 0.35, "sine", 0.25], [1320, 0.12, 0.45, "sine", 0.2]],             // a notification
  pop: [[520, 0, 0.08, "triangle", 0.3], [780, 0.05, 0.1, "triangle", 0.25]],         // added to the cart
  success: [[523, 0, 0.18, "sine", 0.3], [659, 0.1, 0.18, "sine", 0.3], [784, 0.2, 0.4, "sine", 0.3]], // order confirmed
  cash: [[1568, 0, 0.09, "square", 0.08], [2093, 0.07, 0.25, "square", 0.08],          // money: a coin, then a happy chord
    [523, 0.22, 0.5, "triangle", 0.3], [659, 0.3, 0.5, "triangle", 0.28], [784, 0.38, 0.5, "triangle", 0.26], [1047, 0.46, 0.7, "sine", 0.25]],
  soft: [[440, 0, 0.12, "sine", 0.2], [349, 0.08, 0.2, "sine", 0.18]],               // cancelled / declined
};
function sfx(name, force = false) {
  if (!force && !soundOn()) return;
  unlockAudio();
  if (!audio || !SOUNDS[name]) return;
  const t0 = audio.currentTime + 0.02;
  for (const [f, at, len, type, vol] of SOUNDS[name]) {
    const osc = audio.createOscillator(), gain = audio.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(f, t0 + at);
    gain.gain.setValueAtTime(0, t0 + at);
    gain.gain.linearRampToValueAtTime(vol, t0 + at + 0.01);
    gain.gain.exponentialRampToValueAtTime(0.001, t0 + at + len);
    osc.connect(gain).connect(audio.destination);
    osc.start(t0 + at);
    osc.stop(t0 + at + len + 0.02);
  }
}

// ---------- test mode ----------
// A bar on top: who the tester is acting as, and a sheet to switch to any teammate.
function testBar() {
  const bar = document.createElement("button");
  bar.id = "testbar";
  const me = S.me.id === S.me.test.tester;
  bar.innerHTML = tr(`🧪 وضع التجربة · ${me ? "أنت" : `أنت الآن: <b>${esc(S.me.name)}</b>`} <u>تبديل</u>`, `🧪 Test mode · ${me ? "You" : `Now acting as: <b>${esc(S.me.name)}</b>`} <u>Switch</u>`);
  bar.classList.toggle("acting", !me);
  document.body.appendChild(bar);
  bar.onclick = async () => {
    const people = await api("/team");
    openSheet(`<p class="title">${tr("🧪 جرّب التطبيق كأنك…", "🧪 Try the app as…")}</p>
      <div class="hint" style="margin-bottom:8px">${tr("كل الإشعارات ورسايل تيليجرام توصلك أنت بس، ومكتوب عليها كانت رايحة لمين.", "All notifications and Telegram messages come only to you, labeled with who they were meant for.")}</div>
      <div class="card list" style="padding:0 16px">${people.map((p) => `<button class="person-row" style="width:100%;border:0;background:none;text-align:start" data-as="${p.id}">
        ${ava(p, false, "lg")}<span class="grow"><b>${esc(p.name)}</b>${p.id === S.me.test.tester ? ` <span class="pill gray">${tr("أنت", "You")}</span>` : ""}</span>${p.id === S.me.id ? "✓" : ""}</button>`).join("")}</div>`, (b) => {
      b.querySelectorAll("[data-as]").forEach((x) => (x.onclick = async () => {
        await api("/test/as", { uid: +x.dataset.as === S.me.test.tester ? 0 : +x.dataset.as });
        forgetCache();
        location.reload();
      }));
    });
  };
}

// ---------- admin: see the app as any teammate ----------
// Read-only: the server refuses every change while viewing, and the person is not shown as online.
async function viewAs(uid) {
  try {
    await api("/admin/view", { uid });
  } catch (e) {
    return toast(e.message, true);
  }
  forgetCache();
  location.hash = "#/";
  location.reload();
}

async function viewPicker() {
  const people = (await api("/team")).filter((p) => p.id !== S.me.admin.id);
  openSheet(`<p class="title">${tr("👁 شوف التطبيق من عند…", "👁 See the app as…")}</p>
    <div class="hint" style="margin-bottom:8px">${tr("تشوف كل شي زي ما يشوفه هو بالضبط ولحظة بلحظة، بدون ما تقدر تعدّل شي باسمه، وما يبان له إنك دخلت.", "You see everything exactly as they do, live, without being able to change anything for them — and they won't know you looked.")}</div>
    ${S.me.admin.viewing ? `<button class="btn block" data-view="0" style="margin-bottom:10px">${tr("↩️ رجوع لحسابي", "↩️ Back to my account")}</button>` : ""}
    <div class="card list" style="padding:0 16px">${people.map((p) => `<button class="person-row" style="width:100%;border:0;background:none;text-align:start" data-view="${p.id}">
      ${ava(p, p.online, "lg")}<span class="grow"><b>${esc(p.name)}</b></span>${p.id === S.me.id ? "✓" : ""}</button>`).join("")}</div>`, (b) =>
    b.querySelectorAll("[data-view]").forEach((x) => (x.onclick = () => viewAs(+x.dataset.view))));
}

function viewBar() {
  const bar = document.createElement("div");
  bar.id = "viewbar";
  bar.innerHTML = `<button class="grow" id="vb-switch">${tr(`👁 تشوف كأنك <b>${esc(S.me.name)}</b> · تبديل`, `👁 Viewing as <b>${esc(S.me.name)}</b> · Switch`)}</button><button id="vb-back">${tr("↩️ حسابي", "↩️ My account")}</button>`;
  document.body.appendChild(bar);
  document.body.classList.add("viewing");
  $("#vb-switch").onclick = viewPicker;
  $("#vb-back").onclick = () => viewAs(0);
}

// ---------- boot ----------

// ---------- opened from Telegram (Mini App) ----------
// Telegram hands the page signed data about who opened it; the server checks the signature and signs
// them in, so a tap on "open the app" in Telegram lands inside the app with no login steps.
const TG = (() => {
  const m = location.href.match(/[#?&]tgWebAppData=([^&]*)/);
  const init = m ? decodeURIComponent(m[1]) : "";
  const q = new URLSearchParams(location.search);
  const start = (init && new URLSearchParams(init).get("start_param")) || q.get("go") || "";
  return { init, start };
})();

function tgEvent(type, data = {}) {
  try {
    if (window.TelegramWebviewProxy) window.TelegramWebviewProxy.postEvent(type, JSON.stringify(data));
    else if (window.parent !== window) window.parent.postMessage(JSON.stringify({ eventType: type, eventData: data }), "*");
  } catch {}
}

/** "order_6" -> "#/order/6", "vote" -> "#/vote" */
function startPage(param) {
  const [page, id] = param.split("_");
  return { order: `#/order/${id}`, vote: "#/vote", r: `#/r/${id}`, money: "#/money", team: "#/team" }[page] || "#/";
}

async function telegramSignIn() {
  if (TG.start || TG.init) {
    history.replaceState(null, "", "/" + startPage(TG.start));  // drop Telegram's data from the address
  }
  if (!TG.init) return;
  tgEvent("web_app_ready");
  tgEvent("web_app_expand");
  const me = await fetch("/api/me", { credentials: "same-origin" }).catch(() => null);
  if (me && me.status !== 401) return;  // already signed in on this device
  await fetch("/api/login/telegram", {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "ngrok-skip-browser-warning": "1" },
    body: JSON.stringify({ init_data: TG.init }),
  }).catch(() => {});
}

async function boot() {
  await telegramSignIn();
  if (!TG.init) loadCache();
  try {
    const me = await api("/me");
    S.me = { ...me.user, vapid: me.vapid, platforms: me.platforms, pay_kinds: me.pay_kinds, covers: me.covers || {}, logos: me.logos || {}, importer: me.importer || null, test: me.test, admin: me.admin };
  } catch {
    return;
  }
  $("#tabs").hidden = false;
  movePill(true);
  // the server sends notifications in the language the person last used the app in
  if (S.me.lang !== LANG && !S.me.admin?.viewing) api("/lang", { lang: LANG }).catch(() => {});
  if (S.me.test) testBar();
  if (S.me.admin?.viewing) viewBar();
  else syncPush();
  await render();
  checkStamp();  // the first screen may have come from the phone's saved copy: is there anything newer?
  // warm the other tabs so the first tap on them is instant
  setTimeout(() => ["/home", "/restaurants", "/money", "/team", "/past"].forEach((p) => api(p).catch(() => {})), 300);
}

// the page's own fixed words (tab bar, header) carry their English in data-en
if (EN) document.querySelectorAll("[data-en]").forEach((el) => (el.textContent = el.dataset.en));
document.querySelectorAll("[data-en-label]").forEach((el) => EN && el.setAttribute("aria-label", el.dataset.enLabel));

// once per phone: replace the browser's saved copy of the first page, in case another site's page was kept there
try {
  if (!localStorage.getItem("page-fresh")) {
    fetch("/", { cache: "reload", headers: { "ngrok-skip-browser-warning": "1" } })
      .then((r) => r.ok && localStorage.setItem("page-fresh", "1")).catch(() => {});
  }
} catch {}

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
  navigator.serviceWorker.addEventListener("message", (e) => {
    if (e.data?.url) location.hash = e.data.url.replace(/^\/?#?/, "#");
    // a new version of the app was downloaded in the background: switch to it when nothing is in progress
    if (e.data?.update && $("#sheet").hidden && !unsaved()) location.reload();
    if (e.data?.alert) {
      if (e.data.alert.sound === "alarm") { alarm(); if (document.visibilityState === "visible") celebrate(["🍽", "😋", "🎉"]); }
      else sfx("chime");
      if (document.visibilityState === "visible") { toast(`${e.data.alert.title} — ${e.data.alert.body}`); render(true, true); }
    }
  });
}
boot();
