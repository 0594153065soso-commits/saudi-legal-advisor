/* المستشار القانوني الذكي السعودي — واجهة الويب (بدون أطر خارجية).
   كل نص قادم من الخادم أو المستخدم يُعرض عبر textContent فقط (حماية من XSS). */
"use strict";

// ------------------------------------------------------------------ أدوات عامة
// DOM يحوّل null إلى النص «null» في append/replaceChildren؛ نتجاهل القيم الفارغة ونسطّح المصفوفات في كل الواجهة
for (const m of ["append", "prepend", "replaceChildren"]) {
  const orig = Element.prototype[m];
  Element.prototype[m] = function (...kids) { return orig.apply(this, kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false)); };
}
const $app = document.getElementById("app");
const state = { token: localStorage.getItem("sla_token"), me: null, meta: null, domains: [], page: 0 };

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style") el.style.cssText = v; // عبر CSSOM: متوافق مع سياسة CSP
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "html") throw new Error("ممنوع");
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const t = (s) => document.createTextNode(s);

function render(...nodes) {
  $app.replaceChildren(...nodes);
  $app.focus({ preventScroll: true });
  window.scrollTo(0, 0);
}

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg; el.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (el.hidden = true), 4000);
}

async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (state.token) headers.Authorization = "Bearer " + state.token;
  let body = opts.body;
  if (body && !(body instanceof FormData)) { headers["Content-Type"] = "application/json"; body = JSON.stringify(body); }
  const method = opts.method || (body ? "POST" : "GET"), page = state.page;
  // انتقل المستخدم قبل وصول الرد: لا يُكمل طلب القراءة، وإلا رسمت الصفحة السابقة نفسها فوق الجديدة
  const left = () => method === "GET" && !opts.anyPage && page !== state.page;
  let r;
  try { r = await fetch("/api" + path, { method, headers, body }); }
  catch { if (left()) return new Promise(() => {}); throw new Error("تعذر الوصول إلى الخادم. تحقق من اتصالك وحاول مرة أخرى."); }
  let data = null;
  try { data = await r.json(); } catch { /* ignore */ }
  if (left()) return new Promise(() => {});
  if (r.status === 401 && state.token && !/^\/me\/(password|delete|mfa)/.test(path)) logout(false); // خطأ كلمة المرور داخل الإعدادات لا ينهي الجلسة
  if (!r.ok) {
    let msg = data && data.detail;
    if (Array.isArray(msg)) msg = "تحقق من الحقول المدخلة: " + msg.map((e) => e.loc.slice(-1)[0]).join("، ");
    throw new Error(msg || "تعذر إتمام الطلب. تحقق من اتصالك وحاول مرة أخرى.");
  }
  return data;
}

// زر فشل طلبه بلا معالجة خاصة: يظهر سببه بدل أن يبدو الزر معطلاً
window.addEventListener("unhandledrejection", (e) => { e.preventDefault(); toast((e.reason && e.reason.message) || "حدث خطأ غير متوقع. حاول مرة أخرى."); });

function errorBox(e) { return h("div", { class: "notice bad", role: "alert" }, e.message || String(e)); }
function loading(msg = "جارٍ التحميل…") { return h("p", { class: "muted" }, h("span", { class: "spinner" }), " ", msg); }
function saveToken(token) { state.token = token; localStorage.setItem("sla_token", token); }
const fmtDate = (s) => (s ? String(s).slice(0, 10) : "—");
const can = (perm) => state.me && state.me.permissions.includes(perm);
const isStaff = () => state.me && ["admin", "reviewer", "content_manager"].includes(state.me.user.role);

function statusBadge(code, label) {
  const cls = code === "in_force" ? "ok" : code === "unverified" || code === "amended" ? "warn" : code === "draft" || code === "repealed" ? "bad" : "";
  return h("span", { class: "badge " + cls }, label || code);
}
const autoBadge = (mode) => (mode === "auto_official" ? h("span", { class: "badge", title: "أُخذ النص آلياً من الجهة الحكومية الرسمية واجتاز فحوصاً آلية، ولم يراجعه محامٍ" }, "اعتُمد آلياً من المصدر الرسمي — لم يراجعه محامٍ") : null);
const STATUS_WARNINGS = {
  auto_gazette: "النص كما نُشر في أم القرى — لم نتحقق من تعديلاته اللاحقة ولا من حالته الحالية، ولم يراجعه محامٍ",
  auto_ocr: "قُرئ آلياً من صورة الملف الرسمي وقد تبقى فيه أخطاء قراءة، فقارنه بالملف — لم نتحقق من تعديلاته ولا من حالته الحالية، ولم يراجعه محامٍ",
  auto_consolidated: "نسخة نشرتها الجهة المختصة في موقعها — لم نتحقق من تعديلات بعد تاريخها ولا من حالتها الحالية، ولم يراجعها محامٍ",
};
// في القائمة يكفي وسم قصير مع حالة النفاذ، والتنبيه كاملاً في صفحة الوثيقة ومع كل نص يُستشهد به
const LIST_NOTES = { auto_gazette: "كما نُشر في أم القرى", auto_ocr: "قُرئ آلياً من صورة وقد تبقى فيه أخطاء" };
const approvalBadge = (mode) => (STATUS_WARNINGS[mode] ? h("span", { class: "badge warn" }, STATUS_WARNINGS[mode]) : autoBadge(mode));
// وثيقة لم تُحسم حالة نفاذها: تبقى في المكتبة ولا تُعرض على أنها نافذة
const statusNotice = (code, isDemo) => (code === "unverified" && !isDemo ? h("p", { class: "notice warn small" }, h("strong", {}, "حالة النفاذ غير محسومة: "), "هذا نص منشور رسمياً لم نتحقق من أنه الساري الآن، فلا تستند إليه على أنه نافذ قبل الرجوع إلى المصدر الرسمي.") : null);
const proofNote = (p) => (p ? h("p", { class: "small muted" }, "سند حالة النفاذ: ", p.text, " ", h("a", { href: p.url, target: "_blank", rel: "noopener noreferrer" }, "المصدر")) : null);
const demoBadge = (isDemo) => (isDemo ? h("span", { class: "badge warn", title: "نص مصاغ للتجربة وليس نصاً رسمياً" }, "بيانات تجريبية") : null);

function logout(redirect = true) {
  state.token = null; state.me = null; localStorage.removeItem("sla_token");
  buildNav(); if (redirect) location.hash = "#/";
}

// ------------------------------------------------------------------ التنقل
function buildNav() {
  const nav = document.getElementById("nav");
  const links = [["#/", "الرئيسية"], ["#/new", "اشرح مشكلتك"], ["#/services", "دليل الخدمات"], ["#/library", "المكتبة"], ["#/judgments", "الأحكام"], ["#/search", "بحث متقدم"]];
  if (state.me) {
    if (can("case.own")) links.push(["#/dashboard", "لوحتي"], ["#/cases", "قضاياي"], ["#/reports", "التقارير"]);
    links.push(["#/alerts", "التنبيهات"]);
    if (can("compare.use")) links.push(["#/compare", "المقارنة"]);
    if (isStaff()) links.push(["#/admin", "الإدارة"]);
  }
  links.push(["#/help", "المساعدة"]);
  const cur = location.hash.split("?")[0] || "#/";
  nav.replaceChildren(
    ...links.map(([href, label]) => h("a", { href, class: cur === href ? "active" : null }, label)),
    h("button", { class: "linklike", onclick: toggleTheme, "aria-label": "تبديل الوضع الفاتح والداكن" }, document.documentElement.dataset.theme === "dark" ? "الوضع الفاتح" : "الوضع الداكن"),
    state.me ? h("a", { href: "#/settings" }, state.me.user.display_name) : h("a", { href: "#/login" }, "دخول"),
    state.me ? h("button", { class: "linklike", onclick: () => logout() }, "خروج") : h("a", { href: "#/register", class: "btn" }, "إنشاء حساب"),
  );
}
function toggleTheme() {
  const d = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = d; localStorage.setItem("sla_theme", d); buildNav();
}
document.documentElement.dataset.theme = localStorage.getItem("sla_theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
document.getElementById("menuBtn").addEventListener("click", (e) => {
  const n = document.getElementById("nav"); n.classList.toggle("open"); e.target.setAttribute("aria-expanded", n.classList.contains("open"));
});

document.querySelector(".skip").addEventListener("click", (e) => { e.preventDefault(); $app.focus(); }); // الروابط هنا مسارات، فلا يُترك «#app» للموجّه

function requireLogin() {
  if (!state.me) { sessionStorage.setItem("sla_next", location.hash); location.hash = "#/login"; return false; }
  return true;
}

// ------------------------------------------------------------------ الصفحات
const EXAMPLES = [
  "الشركة فصلتني بدون إشعار قبل شهرين وما صرفوا راتبي الأخير ولا مكافأة نهاية الخدمة، اشتغلت عندهم 4 سنوات.",
  "المؤجر يبي يطلعني من الشقة قبل نهاية العقد وأنا مسدد الإيجار كامل، وش حقوقي؟",
  "أبغى أسدد التمويل الشخصي سداد مبكر والبنك يطلب رسوم كبيرة ما ذكروها لي وقت التوقيع.",
  "ورّدت بضاعة لمؤسسة حسب عقد توريد وما سددوا الفاتورة من ثلاثة أشهر.",
];

function pageHome() {
  render(
    h("section", { class: "hero" },
      h("h1", {}, "اشرح مشكلتك القانونية بلغتك، واحصل على معلومات موثقة بمصادرها"),
      h("p", { class: "lead" }, "لا تحتاج أن تعرف اسم القضية أو النظام. صف ما حدث، وسنطرح عليك أسئلة قصيرة واحداً تلو الآخر، ثم نعرض لك النصوص النظامية المعتمدة ذات الصلة مع مصدر كل معلومة."),
      h("div", { class: "row" }, h("a", { class: "btn big", href: "#/new" }, "اشرح مشكلتك"), h("a", { class: "btn secondary", href: "#/services" }, "كيف أقدّم الطلب؟"), h("a", { class: "btn secondary", href: "#/library" }, "تصفح المكتبة")),
    ),
    h("div", { class: "grid" },
      h("div", { class: "card" }, h("h2", { class: "card-title" }, "كيف تعمل المنصة؟"),
        h("ol", { class: "steps" }, h("li", {}, "تكتب وصف المشكلة."), h("li", {}, "نسألك سؤالاً واحداً في كل مرة لسد النواقص، ونوضح سبب كل سؤال."),
          h("li", {}, "نبحث فقط في مكتبة الوثائق المعتمدة داخل المنصة."), h("li", {}, "تحصل على تحليل منظم: الوقائع، النصوص، الخيارات، وما لا نعرفه."))),
      h("div", { class: "card" }, h("h2", { class: "card-title" }, "قاعدتنا الأساسية"),
        h("p", {}, "لا إجابة قانونية بلا سند قابل للتحقق. كل نص نعرضه يمكنك فتحه في وثيقته الأصلية، ونتحقق برمجياً من أن الاقتباس موجود فعلاً في المادة."),
        h("p", { class: "muted small" }, "إذا لم نجد سنداً كافياً نقول ذلك بوضوح بدلاً من التخمين.")),
      h("div", { class: "card" }, h("h2", { class: "card-title" }, "حدود الخدمة"),
        h("ul", {}, h("li", {}, "معلومات قانونية عامة، وليست استشارة أو تمثيلاً قانونياً."), h("li", {}, "لا نتنبأ بحكم المحكمة ولا نضمن نتيجة."),
          h("li", {}, "لا نتواصل مع الجهات الحكومية نيابة عنك."), h("li", {}, state.meta.official_documents > 0 ? `المكتبة فيها ${state.meta.official_documents} وثيقة رسمية، وليست كل الأنظمة.` : "التغطية الحالية تبدأ بأربعة مجالات: العقارات، العمل، البنوك والتمويل، التجارة والعقود."))),
    ),
  );
}

function pageLogin(isRegister) {
  const err = h("div");
  const email = h("input", { type: "email", id: "email", autocomplete: "email", required: true });
  const pw = h("input", { type: "password", id: "pw", autocomplete: isRegister ? "new-password" : "current-password", required: true });
  const name = h("input", { type: "text", id: "name", autocomplete: "name" });
  const terms = h("input", { type: "checkbox", id: "terms" });
  const invite = h("input", { type: "text", id: "invite", autocomplete: "off", required: true });
  const mfa = h("input", { type: "text", id: "mfa", autocomplete: "one-time-code", maxlength: "11", dir: "ltr" });
  const mfaWrap = h("div", { hidden: true }, h("label", { for: "mfa" }, "رمز التحقق", h("span", { class: "hint" }, "6 أرقام من تطبيق المصادقة، أو رمز استرداد بصيغة xxxxx-xxxxx")), mfa);
  const form = h("form", { class: "card", style: "max-width:460px", onsubmit: async (e) => {
    e.preventDefault(); err.replaceChildren();
    try {
      const body = isRegister ? { email: email.value, password: pw.value, display_name: name.value, accept_terms: terms.checked, invite_code: invite.value } : { email: email.value, password: pw.value };
      if (!isRegister && !mfaWrap.hidden && mfa.value) body.mfa_code = mfa.value.trim();
      const r = await api(isRegister ? "/auth/register" : "/auth/login", { body });
      if (r.mfa_required) { mfaWrap.hidden = false; mfa.focus(); err.replaceChildren(h("div", { class: "notice" }, r.message)); return; }
      if (r.mfa_setup_required) sessionStorage.setItem("sla_next", "#/settings");
      saveToken(r.token); await loadMe();
      if (mustChange()) { location.hash = "#/password"; return; }
      const next = sessionStorage.getItem("sla_next"); sessionStorage.removeItem("sla_next");
      location.hash = next || "#/dashboard";
    } catch (ex) { err.replaceChildren(errorBox(ex)); }
  } },
    h("h1", {}, isRegister ? "إنشاء حساب" : "تسجيل الدخول"),
    isRegister ? [h("label", { for: "name" }, "الاسم الذي نناديك به"), name] : null,
    isRegister && state.meta.pilot ? [h("label", { for: "invite" }, "رمز الدعوة", h("span", { class: "hint" }, "التسجيل الآن للمدعوين إلى التجربة المحدودة")), invite] : null,
    h("label", { for: "email" }, "البريد الإلكتروني"), email,
    h("label", { for: "pw" }, "كلمة المرور", isRegister ? h("span", { class: "hint" }, "10 أحرف على الأقل، حروف وأرقام") : null), pw, isRegister ? null : mfaWrap,
    isRegister ? h("label", { class: "check" }, terms, h("span", {}, "أوافق على ", h("a", { href: "#/help/terms", target: "_blank" }, "الشروط"), " و", h("a", { href: "#/help/privacy", target: "_blank" }, "سياسة الخصوصية"), "، وأفهم أن المنصة تقدم معلومات عامة وليست استشارة قانونية.")) : null,
    err, h("div", { class: "row", style: "margin-top:14px" }, h("button", { class: "btn" }, isRegister ? "إنشاء الحساب" : "دخول"),
      isRegister ? h("a", { href: "#/login" }, "لديك حساب؟ سجّل الدخول") : h("a", { href: "#/register" }, "ليس لديك حساب؟ أنشئ حساباً")),
    isRegister ? null : h("p", { class: "muted small" }, "نسيت كلمة المرور؟ ", supportLink("راسل الدعم"), " من بريدك المسجل، ويعطيك المدير كلمة مؤقتة بعد التحقق منك."),
    h("p", { class: "muted small" }, "لن نطلب منك رقم الهوية أو أرقام الحسابات أو كلمات مرور أي جهة."),
  );
  render(form);
}

const mustChange = () => state.me && state.me.user.must_change_password;
function supportLink(label) {
  const mail = state.meta && state.meta.operator.support_email;
  return mail ? h("a", { href: `mailto:${mail}` }, label) : h("span", {}, label);
}

function passwordForm(onDone) {
  const field = (id, ac) => h("input", { type: "password", id, autocomplete: ac, required: true });
  const cur = field("pwCur", "current-password"), next = field("pwNew", "new-password"), again = field("pwAgain", "new-password");
  const out = h("div");
  return h("form", { onsubmit: async (e) => {
    e.preventDefault(); out.replaceChildren();
    if (next.value !== again.value) { out.replaceChildren(errorBox(new Error("كلمتا المرور الجديدتان غير متطابقتين"))); return; }
    try { const r = await api("/me/password", { body: { current_password: cur.value, new_password: next.value } }); saveToken(r.token); await loadMe(); toast(r.message); onDone(); }
    catch (ex) { out.replaceChildren(errorBox(ex)); }
  } },
    h("label", { for: "pwCur" }, "كلمة المرور الحالية"), cur,
    h("label", { for: "pwNew" }, "كلمة المرور الجديدة", h("span", { class: "hint" }, "10 أحرف على الأقل، حروف وأرقام")), next,
    h("label", { for: "pwAgain" }, "أعد كتابة الجديدة"), again, out,
    h("button", { class: "btn", style: "margin-top:12px" }, "تغيير كلمة المرور"));
}

function pagePassword() {
  if (!requireLogin()) return;
  render(h("div", { class: "card", style: "max-width:460px" }, h("h1", {}, "غيّر كلمة المرور"),
    mustChange() ? h("div", { class: "notice warn" }, "دخلت بكلمة مرور مؤقتة. اختر كلمة خاصة بك لتتابع.") : null,
    passwordForm(() => { location.hash = "#/dashboard"; })));
}

async function pageDashboard() {
  if (!requireLogin()) return;
  if (!can("case.own")) { location.hash = isStaff() ? "#/admin" : "#/"; return; }
  render(loading());
  try {
    const [cases, me] = await Promise.all([api("/cases"), api("/me")]);
    state.me = me;
    const plan = me.plan || {};
    render(
      h("h1", {}, "مرحباً ", me.user.display_name),
      h("div", { class: "row" }, h("a", { class: "btn big", href: "#/new" }, "اشرح مشكلة جديدة")),
      h("div", { class: "grid" },
        h("div", { class: "card" }, h("h3", {}, "باقتك"), h("p", {}, plan.name_ar || "—"),
          h("p", { class: "small muted" }, `التحليلات هذا الشهر: ${me.usage.analyses || 0} من ${plan.monthly_analyses ?? "غير محدود"}`),
          h("a", { href: "#/plans" }, "الاشتراكات")),
        h("div", { class: "card" }, h("h3", {}, "دورك"), h("p", {}, me.user.role_ar)),
      ),
      h("h2", {}, "آخر القضايا"),
      cases.length ? h("ul", { class: "clean card" }, cases.slice(0, 6).map(caseItem))
        : h("div", { class: "card empty" }, "لا توجد قضايا بعد. ابدأ بشرح مشكلتك، وسنرشدك خطوة بخطوة."),
    );
  } catch (e) { render(errorBox(e)); }
}

function caseItem(c) {
  return h("li", {}, h("a", { href: `#/case/${c.id}` }, c.title), " ",
    h("span", { class: "badge" }, c.status === "analyzed" ? "تم التحليل" : "قيد جمع المعلومات"), " ",
    h("span", { class: "muted small" }, fmtDate(c.updated_at)));
}

async function pageCases() {
  if (!requireLogin()) return;
  render(loading());
  try {
    const cases = await api("/cases");
    render(h("h1", {}, "سجل القضايا"), cases.length ? h("ul", { class: "clean card" }, cases.map(caseItem)) : h("div", { class: "card empty" }, "لا توجد قضايا محفوظة."));
  } catch (e) { render(errorBox(e)); }
}

function pageNew() {
  if (!requireLogin()) return;
  const ta = h("textarea", { id: "desc", maxlength: 8000, placeholder: "مثال: استأجرت شقة بعقد سنة، والمالك يطلب مني الخروج بعد 6 أشهر…" });
  const sel = h("select", { id: "dom" }, h("option", { value: "" }, "لا أعرف — حدده أنت"),
    state.domains.map((d) => h("option", { value: d.code }, d.name_ar + (d.is_mvp ? "" : " (تغطية محدودة)"))));
  const err = h("div");
  render(
    h("h1", {}, "اشرح مشكلتك"),
    h("p", { class: "muted" }, "اكتب ما حدث بلغتك العادية، حتى لو كانت عامية. اذكر: ماذا حدث، ومتى تقريباً، ومن الطرف الآخر، وماذا تريد. لا تكتب رقم الهوية أو أرقام الحسابات؛ وإن كتبتها سنخفيها تلقائياً."),
    h("div", { class: "card" },
      h("label", { for: "desc" }, "وصف المشكلة"), ta,
      h("p", { class: "small", style: "margin-top:14px" }, "أمثلة يمكنك البدء منها:"),
      h("div", { class: "chips" }, EXAMPLES.map((ex) => h("button", { type: "button", class: "chip", onclick: () => { ta.value = ex; ta.focus(); } }, ex.slice(0, 48) + "…"))),
      h("label", { for: "dom" }, "المجال ", h("span", { class: "hint" }, "اختياري — إن لم تعرفه سنحدده من الوصف")), sel,
      err,
      h("div", { class: "row", style: "margin-top:16px" }, h("button", { class: "btn big", onclick: async (e) => {
        err.replaceChildren(); e.target.disabled = true;
        try {
          const r = await api("/cases", { body: { description: ta.value, domain: sel.value || null } });
          if (r.pii_masked) toast("أخفينا بيانات شخصية من الوصف حفاظاً على خصوصيتك.");
          location.hash = `#/case/${r.case.id}`;
        } catch (ex) { err.replaceChildren(errorBox(ex)); e.target.disabled = false; }
      } }, "التالي: أسئلة قصيرة")),
      h("p", { class: "muted small" }, "ما الذي سيحدث بعد ذلك؟ سنحدد المجال المحتمل، ثم نطرح عليك عدداً قليلاً من الأسئلة واحداً تلو الآخر. يمكنك تخطي أي سؤال."),
    ),
  );
}

async function pageCase(id) {
  if (!requireLogin()) return;
  render(loading());
  let c;
  try { c = await api(`/cases/${id}`); } catch (e) { render(errorBox(e)); return; }
  const doms = c.detected_domains.map((d) => d.name_ar);
  const qBox = h("div", { class: "card" });
  const filesBox = h("div", { class: "card" });
  const analyzeBox = h("div", { class: "card" });

  // أسئلة المتابعة: سؤال واحد في كل مرة
  function renderQuestion(nq) {
    if (!nq) {
      qBox.replaceChildren(h("h2", {}, "اكتملت الأسئلة"), h("p", {}, "لدينا ما يكفي للبدء في التحليل. يمكنك إرفاق مستندات قبل التحليل إن رغبت."));
      return;
    }
    const total = 7;
    if (nq.options) {
      // سؤال الصفة: خيارات محددة، ولا نفترض أي طرف أنت
      const err = h("div");
      qBox.replaceChildren(
        h("p", { class: "muted small" }, `سؤال ${nq.asked}`),
        h("p", { class: "question", id: "roleq" }, nq.question),
        h("p", { class: "why" }, "لماذا نسأل؟ ", nq.why),
        h("div", { class: "row", role: "group", "aria-labelledby": "roleq" }, nq.options.map((o) =>
          h("button", { class: o.code === "unknown" ? "btn ghost" : "btn", onclick: async () => {
            try { await api(`/cases/${id}/answers`, { body: { key: nq.key, answer: o.code } }); await pageCase(id); }
            catch (ex) { err.replaceChildren(errorBox(ex)); }
          } }, o.label))), err);
      return;
    }
    const inp = h("textarea", { style: "min-height:80px", id: "ans" });
    const err = h("div");
    const send = async (val) => {
      try { const r = await api(`/cases/${id}/answers`, { body: { key: nq.key, answer: val } }); renderQuestion(r.next_question); }
      catch (ex) { err.replaceChildren(errorBox(ex)); }
    };
    qBox.replaceChildren(
      h("p", { class: "muted small" }, `سؤال ${nq.asked} (بحد أقصى ${total})`),
      h("div", { class: "progress", "aria-hidden": "true" }, h("span", { style: `width:${Math.min(100, (nq.asked - 1) / total * 100)}%` })),
      h("label", { for: "ans", class: "question" }, nq.question),
      h("p", { class: "why" }, "لماذا نسأل؟ ", nq.why), inp, err,
      h("div", { class: "row", style: "margin-top:10px" },
        h("button", { class: "btn", onclick: () => inp.value.trim() ? send(inp.value) : toast("اكتب إجابة أو اختر «لا أعرف»") }, "التالي"),
        h("button", { class: "btn ghost", onclick: () => send("لا أعرف") }, "لا أعرف / تخطَّ"),
        h("button", { class: "btn ghost", onclick: async () => { await api(`/cases/${id}/skip-questions`, { method: "POST" }); renderQuestion(null); } }, "تخطَّ كل الأسئلة")),
    );
    inp.focus();
  }

  function renderFiles(files) {
    const consent = h("input", { type: "checkbox", id: "consent" });
    const inp = h("input", { type: "file", id: "file", accept: ".pdf,.docx,.png,.jpg,.jpeg,.txt" });
    const out = h("div");
    filesBox.replaceChildren(
      h("h2", {}, "المستندات (اختياري)"),
      h("p", { class: "muted small" }, "PDF أو DOCX أو صور أو نص. نشفّر الملف عند التخزين، ونخفي البيانات الشخصية من النص المستخرج، ونحذفه تلقائياً بعد انتهاء مدة الاحتفاظ. لا نستخدم مستنداتك لتدريب النماذج."),
      files.length ? h("ul", { class: "clean" }, files.map((f) => h("li", {}, f.filename, " ",
        f.user_confirmed_text ? h("span", { class: "badge ok" }, "النص مؤكد") : h("span", { class: "badge warn" }, "النص غير مؤكد"), " ",
        h("button", { class: "ref", onclick: () => showFile(f.id, out) }, "عرض النص والتنبيهات"), " ",
        h("button", { class: "ref", onclick: async () => { if (confirm("حذف الملف نهائياً؟")) { await api(`/files/${f.id}`, { method: "DELETE" }); pageCase(id); } } }, "حذف")))) : null,
      h("label", { for: "file" }, "إرفاق مستند"), inp,
      (state.meta.external_ai || {}).enabled && h("label", { class: "check" }, consent, h("span", {}, "أوافق على معالجة نص المستند لدى مزود نموذج لغوي خارجي عند تفعيله (بعد إخفاء البيانات الشخصية). بدون موافقتك يُعالج المستند داخل المنصة فقط.")),
      h("button", { class: "btn secondary", onclick: async (e) => {
        if (!inp.files[0]) return toast("اختر ملفاً أولاً");
        const fd = new FormData(); fd.append("file", inp.files[0]); fd.append("external_consent", consent.checked ? "true" : "false");
        e.target.disabled = true;
        try { const r = await api(`/cases/${id}/files`, { body: fd }); toast(r.message); await pageCase(id); }
        catch (ex) { out.replaceChildren(errorBox(ex)); e.target.disabled = false; }
      } }, "رفع المستند"), out);
  }

  async function showFile(fid, out) {
    const [f, fl] = await Promise.all([api(`/files/${fid}`), api(`/files/${fid}/flags`)]);
    const ta = h("textarea", {}, f.text);
    out.replaceChildren(h("div", { class: "notice" },
      h("h3", {}, "النص المستخرج من: ", f.filename),
      h("p", { class: "small muted" }, "النص المستخرج آلياً قد يحتوي أخطاء، ولا يُعد دليلاً مؤكداً قبل مراجعتك. صحّحه إن لزم ثم أكّده."), ta,
      h("button", { class: "btn", onclick: async () => { await api(`/files/${fid}/confirm`, { body: { text: ta.value } }); toast("تم تأكيد النص"); pageCase(id); } }, "أكّد النص"),
      h("h3", {}, "بنود تحتاج انتباهاً"),
      fl.flags.length ? h("ul", {}, fl.flags.map((x) => h("li", {}, h("strong", {}, x.title, ": "), x.reason, h("blockquote", { class: "small" }, x.clause),
        x.related.length ? h("div", { class: "small" }, "نصوص ذات صلة: ", x.related.map((r) => [h("a", { href: `#/doc/${r.document_id}?article=${r.article_id}` }, `${r.title} — ${r.label}`), " ", approvalBadge(r.approval_mode), " "])) : null,
        h("div", { class: "small muted" }, x.note)))) : h("p", { class: "muted" }, "لم تُرصد بنود تحتاج تنبيهاً آلياً."),
    ));
  }

  const ext = state.meta.external_ai || {};
  const consentBox = ext.enabled ? (() => {
    const cb = h("input", { type: "checkbox", id: "aiConsent", checked: !!c.external_ai_consent });
    cb.addEventListener("change", async () => {
      try { await api(`/cases/${id}/consent`, { body: { external_ai: cb.checked } }); toast(cb.checked ? "سُجلت موافقتك لهذه القضية" : "سُحبت الموافقة"); }
      catch (ex) { toast(ex.message); cb.checked = !cb.checked; }
    });
    return h("div", { class: "notice" }, h("strong", {}, "اختياري: التحليل بمزود ذكاء اصطناعي خارجي"),
      h("dl", { class: "kv small" }, h("dt", {}, "المزود"), h("dd", {}, ext.provider, " — ", ext.model), h("dt", {}, "ما يُرسل"), h("dd", {}, ext.data_sent),
        h("dt", {}, "الغرض"), h("dd", {}, ext.purpose), h("dt", {}, "الاحتفاظ"), h("dd", {}, ext.retention), h("dt", {}, "مكان المعالجة"), h("dd", {}, ext.location)),
      h("label", { class: "check" }, cb, h("span", {}, "أوافق على إرسال بيانات هذه القضية فقط إلى المزود المذكور. بدون موافقتك يُجرى التحليل داخل المنصة.")));
  })() : null;
  analyzeBox.replaceChildren(
    h("h2", {}, "التحليل"), consentBox,
    c.files.some((f) => !f.user_confirmed_text) ? h("div", { class: "notice warn" }, "لديك مستندات لم تؤكد نصها بعد؛ لن تدخل في التحليل حتى تراجع نصها وتؤكده.") : null,
    h("p", { class: "muted small" }, "سنبحث في المكتبة المعتمدة فقط، ونتحقق من كل استشهاد قبل عرضه. قد يستغرق ذلك لحظات."),
    h("button", { class: "btn big", onclick: async (e) => {
      e.target.disabled = true; e.target.replaceChildren(h("span", { class: "spinner" }), " جارٍ البحث والتحقق…");
      try { const r = await api(`/cases/${id}/analyze`, { method: "POST" }); location.hash = `#/analysis/${r.analysis_id}`; }
      catch (ex) { analyzeBox.append(errorBox(ex)); e.target.disabled = false; e.target.textContent = "حلّل مشكلتي"; }
    } }, "حلّل مشكلتي"),
    c.analyses.length ? h("div", {}, h("h3", {}, "تحليلات سابقة"), h("ul", {}, c.analyses.map((a) => h("li", {}, h("a", { href: `#/analysis/${a.id}` }, "تحليل ", fmtDate(a.created_at)), " — ",
      h("span", { class: "small muted" }, "بصفة: ", a.role_label || "غير محددة"))))) : null,
  );

  render(
    h("p", { class: "muted small" }, h("a", { href: "#/cases" }, "قضاياي"), " / ", c.title),
    h("h1", {}, c.title),
    h("div", { class: "card" }, h("h3", {}, "وصفك"), h("p", {}, c.description),
      h("p", { class: "small" }, "المجال المحتمل: ", doms.length ? doms.join("، ") : "لم يتحدد بعد", c.chosen_domain ? " (اخترته بنفسك)" : " (تحديد آلي أولي)")),
    c.role_options && c.role_options.length && c.user_role ? roleCard(c) : null,
    qBox, filesBox, analyzeBox, procedureCard(id),
    h("details", { class: "card" }, h("summary", {}, "سجل أحداث القضية"), h("ul", {}, c.events.map((ev) => h("li", { class: "small" }, fmtDate(ev.created_at), " — ", ev.note)))),
    h("button", { class: "btn ghost no-print", onclick: async () => { if (confirm("حذف القضية وكل ما يتعلق بها نهائياً؟")) { await api(`/cases/${id}`, { method: "DELETE" }); location.hash = "#/cases"; } } }, "حذف القضية"),
  );
  if (c.answers.length) qBox.prepend(h("details", {}, h("summary", { class: "small" }, `إجاباتك السابقة (${c.answers.length})`), h("ul", { class: "small" }, c.answers.map((a) => h("li", {}, a.question, " — ", a.answer)))));
  renderQuestion(c.next_question);
  renderFiles(c.files);
}

function roleCard(c) {
  const sel = h("select", { id: "role-sel" }, h("option", { value: "" }, "— اختر —"),
    c.role_options.map((o) => h("option", { value: o.code, selected: o.code === c.user_role }, o.label)),
    h("option", { value: "unknown", selected: c.user_role === "unknown" }, "غير ذلك / لا أعرف"));
  const src = { stated: "أخذناها من عبارتك الصريحة في الوصف", answer: "حسب إجابتك", changed: "عدّلتها بنفسك" }[c.user_role_source] || "";
  return h("div", { class: "card" },
    h("h3", {}, "صفتك في النزاع"),
    h("p", {}, c.user_role_label ? [h("strong", {}, c.user_role_label), src ? h("span", { class: "muted small" }, " (", src, ")") : null]
      : h("span", { class: "muted" }, "غير محددة. لن ننسب إليك حقوقاً أو التزامات حتى تحددها.")),
    h("div", { class: "row" }, h("label", { for: "role-sel", class: "small" }, "تغيير الصفة:"), sel,
      h("button", { class: "btn ghost", onclick: async () => {
        if (!sel.value) return toast("اختر صفة");
        try { await api(`/cases/${c.id}/role`, { body: { role: sel.value } }); toast("حُفظت الصفة. أعد التحليل ليظهر أثرها."); location.reload(); }
        catch (ex) { toast(ex.message); }
      } }, "حفظ")));
}

// ------------------------------------------------------------------ عرض التحليل
function citeRef(ct) {
  return h("a", { class: "ref", href: `#/doc/${ct.document_id}?article=${ct.article_id}&version=${ct.version_id}` }, `[${ct.document_title} — ${ct.article_label}]`);
}

const EXPL_STATUS_AR = { relevance: "ملاحظة صلة", pending_review: "بانتظار مراجعة مختص", human_reviewed: "راجعه مختص", human_rejected: "رفضه المراجع", rejected_auto: "لم يجتز الفحص الآلي" };

function analysisView(full, opts = {}) {
  // التقرير المشترك لا يحمل ما يخص وقائع صاحبه، فتغيب عنه أقسام كاملة
  const res = { strengths: [], weaknesses: [], judgments: [], legal_texts: [], options: [], ...full };
  const S = (letter, title, ...body) => h("section", { class: "section card" }, h("h2", {}, h("span", { class: "letter" }, letter + "."), title), ...body);
  const list = (items, empty = "لا يوجد") => (items && items.length ? h("ul", {}, items.map((x) => h("li", {}, x))) : h("p", { class: "muted" }, empty));
  const claimList = (items, empty) => (items && items.length ? h("ul", {}, items.map((x) => h("li", {}, x.text, " ", (x.citations || []).map(citeRef),
    x.support_ar ? h("div", { class: "small muted" }, "✓ ", x.support_ar) : null))) : h("p", { class: "muted small" }, empty));
  const partiesView = (p) => {
    const none = "لم نجد نصاً يذكر هذا الطرف صراحة.";
    const parts = [];
    if (p.role_notice) parts.push(h("div", { class: "notice warn" }, p.role_notice));
    else if (p.user_label) parts.push(h("p", { class: "small" }, "صفتك: ", h("strong", {}, p.user_label), " · الطرف المقابل: ", h("strong", {}, p.other_label)));
    for (const g of p.groups || []) {
      const who = g.is_user === true ? ` (أنت)` : g.is_user === false && g.label === p.other_label ? " (الطرف الآخر)" : "";
      parts.push(h("h3", {}, "حقوق ", g.label, who), claimList(g.rights, none), h("h3", {}, "التزامات ", g.label, who), claimList(g.obligations, none));
    }
    if (p.unattributed && p.unattributed.length) parts.push(h("details", {}, h("summary", { class: "small" }, `نصوص ذات صلة لا تحدد صاحب الحق صراحة (${p.unattributed.length})`),
      h("p", { class: "muted small" }, "لم ننسب هذه النصوص لأي طرف لأن صيغتها لا تذكره صراحة (مثل الضمائر). ارجع إليها بنفسك أو مع محامٍ."),
      claimList(p.unattributed, "")));
    parts.push(h("p", { class: "muted small" }, "الإسناد آلي بحسب صيغة النص، ولا يغني عن قراءة المادة كاملة."));
    return parts;
  };
  const out = [];
  if (res.demo_data_used) out.push(h("div", { class: "notice warn" }, h("strong", {}, "تنبيه: "), "هذا التحليل استند إلى «بيانات تجريبية» مصاغة لاختبار المنصة، وليست نصوصاً نظامية رسمية. لا تعتمد عليها في أي قرار."));
  if (res.newer_notice) out.push(h("div", { class: "notice warn" }, h("strong", {}, "تنبيه: "), res.newer_notice));
  if (res.unverified_status_notice) out.push(h("div", { class: "notice warn" }, h("strong", {}, "تنبيه: "), res.unverified_status_notice));
  if (res.outdated_notice) out.push(h("div", { class: "notice warn" }, res.outdated_notice));
  if (res.held_sources) out.push(h("div", { class: "notice warn" }, h("p", {}, res.held_notice), h("ul", {}, res.held_sources.map((x) => h("li", {}, h("a", { href: `#/doc/${x.document_id}?article=${x.article_id}` }, x.title, " — ", x.label))))));
  if (res.flags && res.flags.urgent) out.push(h("div", { class: "notice bad" }, h("strong", {}, "قد تكون قضيتك عاجلة: "), "ذكرتَ مهلة أو موعداً أو إجراءً قريباً. ننصح بمراجعة محامٍ مرخص أو الجهة المختصة فوراً وعدم انتظار أي خطوة أخرى."));
  if (res.external_ai_notice) out.push(h("div", { class: "notice" }, res.external_ai_notice));
  if (res.fallback_notice) out.push(h("div", { class: "notice warn" }, res.fallback_notice));
  if (res.quota_notice) out.push(h("div", { class: "notice warn" }, res.quota_notice));
  if (res.facts && res.facts.pending_documents && res.facts.pending_documents.length) out.push(h("div", { class: "notice warn" }, "مستندات لم تُستخدم لأن نصها غير مؤكد: ", res.facts.pending_documents.join("، ")));
  if (res.prediction_notice) out.push(h("div", { class: "notice" }, res.prediction_notice));
  if (res.injection_notice) out.push(h("div", { class: "notice warn" }, res.injection_notice));
  if (res.status === "insufficient_sources") {
    out.push(h("div", { class: "notice warn" }, h("strong", {}, res.summary)),
      opts.shared ? null : S("ي", "الخطوات العملية التالية", list(res.next_steps)),
      opts.shared ? null : S("ك", "ما الذي لا نعرفه؟", list(res.unknowns, "—")));
  } else {
    const f = res.facts || {};
    out.push(
      S("أ", "ملخص سريع", h("p", {}, res.summary)),
      f.user ? S("ب", "فهم الوقائع",
        h("h3", {}, "ما ذكرتَه (رواية لم تثبت بعد)"), list((f.user || []).map((x) => x.text)),
        h("h3", {}, "ما استُخرج من المستندات"), list((f.documents || []).map((x) => `${x.text} — ${x.source} (${x.note})`), "لا توجد مستندات أو لم يُستخرج منها شيء."),
        h("h3", {}, "افتراضات تحتاج تأكيداً"), list((f.assumptions || []).map((x) => x.text)),
        f.conflicts && f.conflicts.length ? [h("h3", {}, "تعارضات"), list(f.conflicts.map((x) => x.text))] : null) : null,
      S("ج", "التكييف القانوني المحتمل", h("p", {}, (res.classification.domains || []).map((d) => d.name_ar).join("، ") || "غير محدد"), h("p", { class: "muted small" }, res.classification.note)),
      S("د", "موقف الأطراف", partiesView(res.parties)),
      opts.shared ? null : S("هـ", "تقييم الموقف", h("p", { class: "question" }, res.assessment.text), h("p", { class: "muted small" }, "وصف تفسيري لا يمثل نسبة نجاح ولا توقعاً لحكم المحكمة.")),
      opts.shared ? null : S("و", "نقاط القوة والضعف",
        h("h3", {}, "نقاط القوة"), res.strengths.length ? h("ul", {}, res.strengths.map((x) => h("li", {}, x.text, " ", h("span", { class: "badge" }, x.basis), " ", x.citations.map(citeRef)))) : h("p", { class: "muted" }, "لا يوجد"),
        h("h3", {}, "نقاط الضعف والمخاطر"), res.weaknesses.length ? h("ul", {}, res.weaknesses.map((x) => h("li", {}, x.text, " ", h("span", { class: "badge" }, x.basis), " ", x.citations.map(citeRef)))) : h("p", { class: "muted" }, "لا يوجد")),
      S("ز", "النصوص النظامية", res.legal_texts.map((lt) => h("div", { class: "cite" },
        h("div", { class: "row" }, h("strong", {}, lt.document_title, " — ", lt.article_label), statusBadge(lt.legal_status, lt.legal_status_ar), demoBadge(lt.is_demo), approvalBadge(lt.approval_mode),
          h("span", { class: "muted small" }, "الجهة: ", lt.issuer, " · الإصدار ", lt.version_no)),
        statusNotice(lt.legal_status, lt.is_demo), proofNote(lt.status_proof),
        h("p", { class: "small" }, h("strong", {}, "النص يقول:")),
        h("blockquote", {}, "«", lt.quote, "»"), newerBox(lt.newer),
        h("p", { class: "explain" }, h("strong", {}, "تفسير المنصة: "), lt.explanation, " ", h("em", {}, "(", lt.explanation_note, ")"),
          lt.explanation_status ? [" ", h("span", { class: lt.explanation_status === "human_reviewed" ? "badge ok" : "badge" }, EXPL_STATUS_AR[lt.explanation_status] || "")] : null),
        h("p", { class: "small muted" }, "آخر تحقق من المصدر الرسمي: ", lt.last_verified_at ? fmtDate(lt.last_verified_at) : "لم يُتحقق بعد", " · آخر مراجعة داخلية: ", fmtDate(lt.last_internal_review_at)),
        h("div", { class: "row small" }, h("a", { href: `#/doc/${lt.document_id}?article=${lt.article_id}&version=${lt.version_id}` }, "افتح المادة في الوثيقة"),
          lt.official_url ? h("a", { href: lt.official_url, target: "_blank", rel: "noopener noreferrer" }, "المصدر الرسمي") : h("span", { class: "muted" }, "لا يوجد رابط رسمي مسجل"),
          opts.analysisId ? h("button", { class: "ref no-print", onclick: () => reportCitation(opts.analysisId, lt.article_id) }, "الإبلاغ عن خطأ في الاستشهاد") : null)))),
      opts.shared ? null : S("ح", "الأحكام المنشورة ذات الصلة", res.judgments.length ? res.judgments.map((j) => h("div", { class: "cite" },
        h("div", { class: "row" }, h("strong", {}, j.dispute_type), demoBadge(j.is_demo), h("span", { class: "muted small" }, j.court, " · ", fmtDate(j.date), " · الاتجاه: ", j.outcome_direction)),
        j.principle ? h("p", {}, "المبدأ: ", j.principle) : null,
        h("p", { class: "small" }, "أوجه التشابه (مصطلحات مشتركة): ", j.similarities.join("، ") || "—"),
        h("p", { class: "small muted" }, "اشتراك المصطلحات لا يعني تشابه الوقائع ولا انطباق الحكم على قضيتك."),
        h("p", { class: "small" }, "عناصر في الحكم لا تظهر في وصفك: ", j.differences.join("، ") || "—"),
        h("p", { class: "small muted" }, j.unknowns), h("p", { class: "small muted" }, j.limits), j.note ? h("p", { class: "small" }, j.note) : null,
        h("a", { class: "small", href: `#/judgment/${j.id}` }, "تفاصيل الحكم")))
        : h("p", { class: "muted" }, "لا توجد أحكام منشورة ذات صلة في المصادر المعتمدة المتاحة لدينا.")),
      S("ط", "الخيارات والحلول", h("p", { class: "muted small" }, "مرتبة دون ضمان نتيجة."), h("ol", {}, res.options.map((o) => h("li", {}, h("strong", {}, o.title), ": ", o.desc,
        o.authorities && o.authorities.length ? h("div", { class: "small" }, "جهات ذات صلة: ", o.authorities.map((a) => [h("a", { href: a.url, target: "_blank", rel: "noopener noreferrer" }, a.name_ar), " "])) : null,
        h("div", { class: "small muted" }, o.note))))),
      opts.shared ? null : S("ي", "الخطوات العملية التالية", list(res.next_steps)),
      opts.shared ? null : S("ك", "ما الذي لا نعرفه؟", h("p", { class: "muted small" }, "هذه النقاط قد تغير التقييم إذا اتضحت."),
        res.unknowns_detail ? (res.unknowns_detail.length ? h("ul", {}, res.unknowns_detail.map((u) => h("li", {}, u.text, u.impact ? h("div", { class: "small muted" }, "أثرها: ", u.impact) : null))) : h("p", { class: "muted" }, "—")) : list(res.unknowns, "—")),
    );
  }
  if (res.auto_approval_notice) out.push(h("div", { class: "notice" }, res.auto_approval_notice));
  out.push(S("ل", "تنبيه", h("p", {}, res.disclaimer)));
  if (res.model) out.push(h("p", { class: "muted small" }, "النموذج المستخدم: ", res.model, res.rejected_citations && res.rejected_citations.length ? ` · استُبعد ${res.rejected_citations.length} استشهاد لم يجتز التحقق` : ""));
  return out;
}

async function reportCitation(aid, articleId) {
  const reason = prompt("ما الخطأ في هذا الاستشهاد؟");
  if (!reason) return;
  try { const r = await api(`/analyses/${aid}/citation-reports`, { body: { article_id: articleId, reason } }); toast(r.message); } catch (e) { toast(e.message); }
}

async function pageAnalysis(id) {
  if (!requireLogin()) return;
  render(loading());
  try {
    const a = await api(`/analyses/${id}`);
    const notes = can("analysis.annotate") ? (() => {
      const ta = h("textarea", {}, a.lawyer_notes || ""); const ap = h("input", { type: "checkbox" });
      return h("div", { class: "card no-print" }, h("h2", {}, "ملاحظات المحامي"), ta, h("label", { class: "check" }, ap, h("span", {}, "أعتمد هذا التحليل مع ملاحظاتي")),
        h("button", { class: "btn", onclick: async () => { await api(`/analyses/${id}/notes`, { body: { notes: ta.value, approve: ap.checked } }); toast("حُفظت الملاحظات"); } }, "حفظ"));
    })() : (a.lawyer_notes ? h("div", { class: "card" }, h("h2", {}, "ملاحظات المحامي"), h("p", {}, a.lawyer_notes)) : null);
    render(
      h("p", { class: "muted small no-print" }, h("a", { href: `#/case/${a.case_id}` }, "العودة للقضية")),
      h("h1", {}, "تقرير تحليل: ", a.title),
      h("p", { class: "muted small" }, "تاريخ التحليل: ", fmtDate(a.created_at), " · رقم نسخة التقرير: ", String(a.report_version || 1), " · إصدار المنصة: ", a.app_version || "—", " · تاريخ العرض/الطباعة: ", fmtDate(new Date().toISOString()), a.lawyer_approved ? " · معتمد من محامٍ" : ""),
      h("p", { class: "muted small" }, "حدود التقرير: معلومات قانونية عامة مبنية على مكتبة المنصة كما كانت وقت التحليل، وليست استشارة قانونية ولا تنبؤاً بحكم. الشروح غير المعتمدة بشرياً لا تظهر فيه."),
      h("p", {}, "بُني هذا التحليل على صفتك: ", h("strong", {}, a.role_label || "غير محددة")),
      a.role_changed_since ? h("div", { class: "notice warn" }, h("strong", {}, "تنبيه: "),
        "صفتك في القضية الآن «", a.current_role_label || "غير محددة", "»، وهذا التحليل بُني على صفة مختلفة. لا تعتمد عليه، وأعد التحليل من صفحة القضية.") : null,
      h("div", { class: "row no-print" },
        h("button", { class: "btn", onclick: () => window.print() }, "طباعة / حفظ PDF"),
        h("button", { class: "btn ghost", onclick: async () => {
          const r = await api(`/analyses/${id}/share`, { method: "POST" });
          const url = `${location.origin}/#/shared/${r.token}`;
          try { await navigator.clipboard.writeText(url); toast("نُسخ رابط للقراءة فقط صالح 7 أيام (لا يتضمن وقائعك التفصيلية)."); } catch { prompt("انسخ الرابط:", url); }
        } }, "مشاركة آمنة"),
        h("button", { class: "btn ghost", onclick: async () => {
          if (!confirm("ستتوقف كل روابط المشاركة السابقة لهذا التقرير. متابعة؟")) return;
          toast((await api(`/analyses/${id}/share`, { method: "DELETE" })).message);
        } }, "إلغاء روابط المشاركة")),
      ...analysisView(a.result, { analysisId: a.id }), feedbackBox("analysis", a.description, (a.result.legal_texts || []).map((t) => t.article_id)), notes,
    );
  } catch (e) { render(errorBox(e)); }
}

async function pageShared(token) {
  render(loading());
  try {
    const a = await api(`/shared/${token}`);
    render(h("div", { class: "notice" }, "تقرير مشترك للقراءة فقط. لا يتضمن وقائع صاحبه ولا تقييم موقفه."), h("h1", {}, a.title), ...analysisView(a.result, { shared: true }));
  } catch (e) { render(errorBox(e)); }
}

async function pageReports() {
  if (!requireLogin()) return;
  render(loading());
  try {
    const rs = await api("/reports");
    render(h("h1", {}, "التقارير المحفوظة"), rs.length ? h("ul", { class: "clean card" }, rs.map((r) => h("li", {}, h("a", { href: `#/analysis/${r.id}` }, r.title), " ", h("span", { class: "muted small" }, fmtDate(r.created_at)))))
      : h("div", { class: "card empty" }, "لا توجد تقارير بعد. بعد تحليل أي قضية يُحفظ التقرير هنا تلقائياً."));
  } catch (e) { render(errorBox(e)); }
}

// ------------------------------------------------------------------ المكتبة
function filters(onChange, withStatus = true) {
  const dom = h("select", { "aria-label": "المجال" }, h("option", { value: "" }, "كل المجالات"), state.domains.map((d) => h("option", { value: d.code }, d.name_ar)));
  const typ = h("select", { "aria-label": "نوع الوثيقة" }, h("option", { value: "" }, "كل الأنواع"), Object.entries(state.meta.doc_types).map(([k, v]) => h("option", { value: k }, v)));
  const st = h("select", { "aria-label": "الحالة" }, h("option", { value: "" }, "كل الحالات"), Object.entries(state.meta.legal_status).filter(([k]) => !["draft", "repealed", "expired"].includes(k)).map(([k, v]) => h("option", { value: k }, v)));
  [dom, typ, st].forEach((s) => s.addEventListener("change", onChange));
  return { el: h("div", { class: "row" }, dom, typ, withStatus ? st : null), get: () => ({ domain: dom.value, doc_type: typ.value, status: st.value }) };
}

async function pageLibrary() {
  const listBox = h("div", {}, loading());
  const f = filters(load, false);
  const plain = (s) => s.replace(/[\u064B-\u0652\u0640]/g, "").replace(/[أإآ]/g, "ا").replace(/ة/g, "ه").replace(/ى/g, "ي");
  const find = h("input", { type: "search", "aria-label": "ابحث باسم النظام", placeholder: "ابحث باسم النظام، مثل: نظام العمل", oninput: () => show() });
  let all = [];
  async function load() {
    const p = f.get(); const qs = new URLSearchParams(Object.entries(p).filter(([, v]) => v));
    try {
      all = await api("/library/documents?" + qs);
      show();
    } catch (e) { listBox.replaceChildren(errorBox(e)); }
  }
  function show() {
    const words = plain(find.value).split(/\s+/).filter(Boolean);
    const docs = all.filter((d) => { const title = plain(d.title); return words.every((w) => title.includes(w)); });
    listBox.replaceChildren(h("p", { class: "muted small", role: "status" }, `عدد الوثائق: ${docs.length}`), docs.length ? h("div", { class: "table-wrap card" }, h("table", { class: "stack" }, h("thead", {}, h("tr", {}, ["العنوان", "النوع", "الجهة", "الحالة", "آخر تحقق"].map((x) => h("th", {}, x)))),
        h("tbody", {}, docs.map((d) => h("tr", {}, h("td", {}, h("a", { href: `#/doc/${d.id}` }, d.title), " ", demoBadge(d.is_demo), LIST_NOTES[d.approval_mode] ? h("span", { class: "badge warn", title: STATUS_WARNINGS[d.approval_mode] }, LIST_NOTES[d.approval_mode]) : null), h("td", {}, d.doc_type_ar), h("td", {}, d.issuer),
          h("td", {}, statusBadge(d.legal_status, d.legal_status_ar)), h("td", {}, fmtDate(d.last_verified_at)))))))
        : h("div", { class: "card empty" }, words.length ? "لا وثيقة بهذا الاسم في المكتبة. جرّب كلمة واحدة من الاسم، أو ابحث داخل النصوص من «بحث متقدم»." : "لا توجد وثائق معتمدة في هذا التصنيف بعد."));
  }
  render(h("h1", {}, "مكتبة الأنظمة والوثائق"),
    h("p", { class: "muted" }, "نصوص مأخوذة من مواقع الجهات الرسمية، ومع كل وثيقة رابط مصدرها. ما لم نتحقق من حالة نفاذه أو من تعديلاته يظهر عليه تنبيه."),
    state.meta.official_documents === 0 ? h("div", { class: "notice warn" }, "لم تُستورد بعد نصوص رسمية إلى المكتبة. الوثائق الظاهرة حالياً «بيانات تجريبية» لاختبار المنصة فقط.") : null,
    h("div", { style: "margin-bottom:10px" }, find), f.el, listBox, h("p", {}, h("a", { href: "#/help/sources" }, "سجل المصادر الرسمية وحالة ربط كل مصدر")));
  load();
}

// مادة حُجب نصها لأن تعديلها لم يُدمج: القديم والتعديل متجاوران، والتنبيه قبلهما دائماً
function amendedBox(m, link) {
  return h("div", { class: "amended" },
    h("p", { class: "notice warn" }, h("strong", {}, "ليس النص النافذ: "), "عُدلت هذه المادة ولم يُدمج تعديلها. اقرأ النص القديم مع التعديل، وارجع إلى ", link ? h("a", { href: link, target: "_blank", rel: "noopener noreferrer" }, "الصفحة الرسمية") : "الصفحة الرسمية", " للنص الحالي."),
    h("div", { class: "amended-cols" },
      h("div", {}, h("h4", {}, "النص قبل التعديل"), h("p", {}, m.old_text || "لا نص للمادة في الصفحة قبل التعديل.")),
      h("div", {}, h("h4", {}, m.notes.length > 1 ? `التعديلات بترتيبها (${m.notes.length})` : "نص التعديل"), m.notes.length ? m.notes.map((n) => h("p", {}, n)) : h("p", {}, "الصفحة تذكر أن المادة معدلة ولا تعرض نص التعديل."))));
}

// مادة اعتُمد نصها المعدل بعد مطابقته بمصدرين رسميين: سند التعديل وتاريخاه، والنص السابق عند الطلب
function adoptedBox(m, current) {
  return h("div", { class: "small muted" },
    h("p", {}, "عُدلت بموجب ", m.instrument, ". النشر: ", m.published, ". النفاذ: ", m.effective, "."),
    m.note ? h("p", {}, m.note) : null,
    h("p", {}, "المصادر: ", m.sources.map((s, i) => [i ? "، " : "", h("a", { href: s.url, target: "_blank", rel: "noopener noreferrer" }, s.name)])),
    m.old_text === current ? null : h("details", {}, h("summary", {}, "النص السابق، للاطلاع وليس النص النافذ"), h("p", {}, m.old_text)));
}

// تعديل رسمي صدر ولم يدخل نص المكتبة: تنبيه بجانب المادة، والنص الجديد عند الطلب
function newerBox(n) {
  if (!n) return null;
  const old = n.started && !["added", "grace"].includes(n.change);
  return h("div", { class: "notice warn" }, h("strong", {}, n.what, ": "), `${n.instrument}، نُشر في ${fmtDate(n.published)}. `,
    n.started === null ? `يبدأ العمل به قرابة ${fmtDate(n.effective_on)} بحساب المدة التي يذكرها، ولم نتحقق من التاريخ في مصدر رسمي. تأكد منه قبل أن تبني على المعروض هنا. ` : n.started ? "" : `يبدأ العمل به قرابة ${fmtDate(n.effective_on)}، والمعروض هنا هو المعمول به حتى ذلك الموعد. `, old ? "المعروض هنا هو النص السابق. " : "",
    h("a", { href: n.source, target: "_blank", rel: "noopener noreferrer" }, "الصفحة الرسمية"),
    n.new_text ? h("details", {}, h("summary", {}, n.change === "replaced" || n.change === "removed" ? "نص الإلغاء كما نُشر" : "نص التعديل كما نُشر"), h("p", { class: "pre" }, n.new_text)) : null,
    n.also.map(newerBox));
}

const RATING_AR = { yes: "نعم", partly: "جزئياً", no: "لا" };
const REASON_AR = { wrong_law: "النظام غير الصحيح", wrong_article: "المادة غير الصحيحة", outdated: "نص قديم أو ملغى", unclear: "غير مفهوم", no_result: "لا نتيجة", other: "سبب آخر" };
// التجربة المحدودة: يرى المستخدم سؤاله بعد الإخفاء ويعدله قبل أن يُحفظ، ولا يُحفظ شيء دون ضغطه «إرسال»
function feedbackBox(kind, question, articleIds) {
  if (!state.meta.pilot || !state.me || !question) return null;
  const box = h("section", { class: "card no-print", "aria-label": "تقييم النتيجة" });
  const open = async (rating) => {
    try {
      const text = h("textarea", { id: "fbQ", maxlength: "5000" }, (await api("/feedback/preview", { body: { text: question.slice(0, 5000) } })).text);
      const reason = h("select", { id: "fbR" }, h("option", { value: "" }, "بلا تحديد"), Object.entries(REASON_AR).map(([k, v]) => h("option", { value: k }, v)));
      const note = h("textarea", { id: "fbN", maxlength: "1000" }), err = h("div", { role: "alert" });
      box.replaceChildren(h("h2", {}, "تقييمك: ", RATING_AR[rating]),
        h("div", { class: "notice" }, "هذا ما سيُحفظ مع تقييمك. أخفينا ما تعرفنا عليه من أرقام وبريد، ولا نتعرف على الأسماء، فاحذف أي اسم أو تفصيل يدل عليك أو على غيرك."),
        h("label", { for: "fbQ" }, "سؤالك كما سيُحفظ"), text, rating === "yes" ? null : [h("label", { for: "fbR" }, "ما المشكلة؟"), reason],
        h("label", { for: "fbN" }, "ملاحظة (اختياري)"), note, err,
        h("p", { class: "muted small" }, "لا يُحفظ معه اسمك ولا بريدك ولا وقت الإرسال، فلا يُحذف مع حسابك." + (kind === "analysis" ? " لكن سؤالاً مطابقاً لوصف قضية محفوظة لديك يمكن رده إليها، فغيّر صياغته إن أردت ألا يُعرف." : "")),
        h("div", { class: "row" }, h("button", { class: "btn", onclick: async (e) => {
          e.target.disabled = true;
          try {
            const r = await api("/feedback", { body: { kind, rating, question: text.value, reason: rating === "yes" ? null : reason.value || null, note: note.value, article_ids: [...new Set(articleIds)].slice(0, 5) } });
            box.replaceChildren(h("p", { role: "status" }, r.message));
          } catch (ex) { e.target.disabled = false; err.replaceChildren(errorBox(ex)); }
        } }, "إرسال التقييم"), h("button", { class: "btn ghost", onclick: start }, "إلغاء")));
      text.focus();
    } catch (ex) { toast(ex.message); }
  };
  const start = () => box.replaceChildren(h("h2", {}, "هل أفادتك هذه النتيجة؟"), h("div", { class: "row" }, Object.entries(RATING_AR).map(([k, v]) => h("button", { class: "btn ghost", onclick: () => open(k) }, v))));
  start();
  return box;
}

async function pageSearch() {
  const inp = h("input", { type: "search", id: "sq", placeholder: "مثال: هل يحق للمؤجر إخراجي قبل نهاية العقد؟" });
  const out = h("div");
  const f = filters(() => run());
  async function run() {
    if (!inp.value.trim()) return;
    out.replaceChildren(loading("جارٍ البحث في المكتبة المعتمدة…"));
    const p = { q: inp.value, ...f.get() }; const qs = new URLSearchParams(Object.entries(p).filter(([, v]) => v));
    try {
      const r = await api("/library/search?" + qs);
      out.replaceChildren(r.results.length ? h("div", {}, r.results.map((x) => h("div", { class: "cite" },
        h("div", { class: "row" }, h("a", { href: `#/doc/${x.document_id}?article=${x.id}` }, x.title, " — ", x.label), statusBadge(x.legal_status, x.legal_status_ar), demoBadge(x.is_demo), approvalBadge(x.approval_mode)),
        statusNotice(x.legal_status, x.is_demo), proofNote(x.status_proof),
        h("p", {}, x.text.length > 400 ? x.text.slice(0, 400) + "…" : x.text), newerBox(x.newer),
        x.match_reasons && x.match_reasons.length ? h("p", { class: "small muted" }, "سبب الظهور: ", x.match_reasons.join(" · ")) : null))) : h("div", { class: "notice warn" }, r.message),
        r.amended && r.amended.length ? h("section", {}, h("h2", {}, "مواد معدلة قد تخص سؤالك"), r.amended.map((m) => h("div", { class: "cite" }, h("a", { href: `#/doc/${m.document_id}?article=${m.article_id}` }, m.title, " — ", m.label), amendedBox(m, m.official_url)))) : null,
        feedbackBox("search", p.q, r.results.map((x) => x.id)) || "",
        state.me ? null : h("p", { class: "muted small" }, "الزوار يرون 5 نتائج. سجّل الدخول لنتائج أكثر."));
    } catch (e) { out.replaceChildren(errorBox(e)); }
  }
  render(h("h1", {}, "البحث المتقدم"), h("p", { class: "muted" }, "ابحث بلغتك الطبيعية. نجمع بين البحث النصي والدلالي، ونبحث في الوثائق المعتمدة فقط."),
    h("form", { class: "card", onsubmit: (e) => { e.preventDefault(); run(); } }, h("label", { for: "sq" }, "سؤالك أو الكلمات"), inp, h("div", { style: "margin-top:10px" }, f.el), h("button", { class: "btn", style: "margin-top:10px" }, "بحث")), out);
}

async function pageDoc(id, params) {
  render(loading());
  try {
    const d = await api(`/library/documents/${id}` + (params.get("version") ? `?version_id=${params.get("version")}` : ""));
    const target = Number(params.get("article"));
    const hidden = d.articles.filter((a) => a.text.includes("ولم يُدمج تعديلها آلياً")); // app/boe.py: UNMERGED
    const vSel = h("select", { "aria-label": "الإصدار" }, d.versions.map((v) => h("option", { value: v.id, selected: v.id === d.shown_version_id }, `الإصدار ${v.version_no} — ${d.versions.length && v.review_status === "approved" ? "المعتمد الحالي" : v.review_status === "superseded" ? "سابق" : v.review_status} (${fmtDate(v.created_at)})`)));
    vSel.addEventListener("change", () => { location.hash = `#/doc/${id}?version=${vSel.value}`; });
    const diffBox = h("div");
    const prev = d.versions.filter((v) => v.id !== d.shown_version_id);
    render(
      h("p", { class: "muted small" }, h("a", { href: "#/library" }, "المكتبة"), " / ", d.title),
      h("h1", {}, d.title), statusNotice(d.legal_status, d.is_demo), proofNote(d.status_proof), d.is_demo ? h("div", { class: "notice warn" }, d.usage_rights) : null, d.legal_status === "repealed" ? h("div", { class: "notice bad" }, h("strong", {}, "ليس نافذاً: "), d.status_evidence || "أُلغيت هذه الوثيقة أو حلت محلها أخرى.") : STATUS_WARNINGS[d.approval_mode] ? h("div", { class: "notice warn" }, STATUS_WARNINGS[d.approval_mode]) : null,
      newerBox(d.newer_document), d.newer_added.map(newerBox),
      hidden.length ? h("div", { class: "notice warn" }, h("strong", {}, "تنبيه: "), `عُدلت ${hidden.length} من مواد هذه الوثيقة ولم يُدمج تعديلها آلياً، فلا تعتمد عليها الإجابات. يُعرض نصها القديم وبجانبه التعديل حيث توفرا: ${hidden.map((a) => a.label.replace("المادة ", "")).join("، ")}. راجعها في الرابط الرسمي.`) : null,
      h("div", { class: "card" }, h("dl", { class: "kv" },
        h("dt", {}, "النوع"), h("dd", {}, d.doc_type_ar), h("dt", {}, "الجهة المصدرة"), h("dd", {}, d.issuer), h("dt", {}, "الرقم"), h("dd", {}, d.doc_number || "—"),
        h("dt", {}, "الحالة"), h("dd", {}, statusBadge(d.legal_status, d.legal_status_ar), d.legal_status === "repealed" ? null : approvalBadge(d.approval_mode), d.status_evidence ? h("span", { class: "small muted" }, " السند: ", d.status_evidence) : null),
        h("dt", {}, "تاريخ الإصدار"), h("dd", {}, fmtDate(d.issued_at)), h("dt", {}, "تاريخ النشر"), h("dd", {}, fmtDate(d.published_at)),
        h("dt", {}, "تاريخ النفاذ"), h("dd", {}, fmtDate(d.effective_at)), h("dt", {}, "آخر تعديل"), h("dd", {}, fmtDate(d.amended_at)),
        h("dt", {}, "آخر تحقق من المصدر الرسمي"), h("dd", {}, d.last_verified_at ? fmtDate(d.last_verified_at) : "لم يُتحقق بعد"),
        h("dt", {}, "آخر مراجعة داخلية للنص"), h("dd", {}, fmtDate(d.last_internal_review_at)), h("dt", {}, "الاختصاص"), h("dd", {}, d.jurisdiction),
        h("dt", {}, "المصدر"), h("dd", {}, d.source_name || "—", " ", d.official_url ? h("a", { href: d.official_url, target: "_blank", rel: "noopener noreferrer" }, "الرابط الرسمي") : null),
        h("dt", {}, "المعرف"), h("dd", {}, d.uid), h("dt", {}, "حقوق الاستخدام"), h("dd", {}, d.usage_rights)),
        d.chain && d.chain.length ? h("div", { class: "notice" }, h("strong", {}, "سلسلة التعديل والإلغاء: "), d.chain.map((c) => [c.relation_ar, " ", h("a", { href: `#/doc/${c.id}` }, c.title), ` (${c.legal_status_ar || c.legal_status}) · `])) : null,
        d.links.length ? h("p", { class: "small" }, "وثائق مرتبطة: ", d.links.map((l) => [h("a", { href: `#/doc/${l.id}` }, l.title), ` (${l.relation}) `])) : null,
        h("div", { class: "row", style: "margin-top:8px" }, vSel,
          prev.length ? h("button", { class: "btn ghost", onclick: async () => {
            const r = await api(`/library/documents/${id}/diff?old=${prev[0].id}&new=${d.shown_version_id}`);
            diffBox.replaceChildren(h("div", { class: "card diff" }, h("h3", {}, `مقارنة الإصدار ${r.old_version} بالإصدار ${r.new_version}`), r.ops.map((o) => h("div", { class: o.op }, o.op === "added" ? "+ " : o.op === "removed" ? "− " : "", o.text))));
          } }, "قارن بالإصدار السابق") : null)),
      diffBox,
      h("div", { class: "card" }, d.articles.map((a) => h("div", { class: "article" + (a.id === target ? " target" : ""), id: `art-${a.id}` }, h("strong", {}, a.label), d.amended && d.amended[a.label] && hidden.includes(a) ? amendedBox(d.amended[a.label], d.official_url) : h("p", {}, a.text), d.adopted && d.adopted[a.label] ? adoptedBox(d.adopted[a.label], a.text) : null, newerBox(d.newer[a.label])))),
    );
    if (target) { const el = document.getElementById(`art-${target}`); if (el) el.scrollIntoView({ block: "center" }); }
  } catch (e) { render(errorBox(e)); }
}

async function pageJudgments() {
  const inp = h("input", { type: "search", "aria-label": "ابحث في الأحكام المنشورة", placeholder: "ابحث في الأحكام المنشورة" });
  const out = h("div", {}, loading());
  async function run() {
    try {
      const r = await api("/judgments?" + new URLSearchParams({ q: inp.value }));
      out.replaceChildren(h("p", { class: "muted small" }, r.note), r.results.length ? r.results.map((j) => h("div", { class: "cite" },
        h("div", { class: "row" }, h("a", { href: `#/judgment/${j.id}` }, j.dispute_type), demoBadge(j.is_demo), h("span", { class: "muted small" }, j.court, " · ", fmtDate(j.judgment_date))),
        h("p", { class: "small" }, j.principle || ""))) : h("div", { class: "card empty" }, "لا توجد أحكام مطابقة."));
    } catch (e) { out.replaceChildren(errorBox(e)); }
  }
  render(h("h1", {}, "الأحكام والمبادئ المنشورة"), h("form", { class: "row", onsubmit: (e) => { e.preventDefault(); run(); } }, inp, h("button", { class: "btn" }, "بحث")), out);
  run();
}

async function pageJudgment(id) {
  render(loading());
  try {
    const j = await api(`/judgments/${id}`);
    const kv = [["المحكمة أو اللجنة", j.court], ["الدائرة", j.circuit], ["رقم القضية", j.case_number], ["التاريخ", fmtDate(j.judgment_date)], ["نوع النزاع", j.dispute_type],
      ["الوقائع المنشورة", j.facts], ["الطلبات", j.claims], ["المسائل القانونية", j.legal_issues], ["النصوص المستند إليها", j.relied_texts], ["المبدأ", j.principle],
      ["المنطوق", j.ruling], ["حالة النشر", j.publication_status], ["درجة النهائية", j.finality || "غير معلومة من مصدر موثوق"]];
    render(h("h1", {}, j.dispute_type), j.is_demo ? h("div", { class: "notice warn" }, "حكم تجريبي لاختبار المنصة وليس حكماً حقيقياً.") : null,
      h("div", { class: "card" }, h("dl", { class: "kv" }, kv.map(([k, v]) => [h("dt", {}, k), h("dd", {}, v || "—")])),
        j.source_url ? h("a", { href: j.source_url, target: "_blank", rel: "noopener noreferrer" }, "المصدر") : null),
      h("p", { class: "muted small" }, "الحكم المنشور للاستئناس؛ لا يضمن نتيجة قضية أخرى."));
  } catch (e) { render(errorBox(e)); }
}

async function pageCompare() {
  if (!requireLogin()) return;
  if (!can("compare.use")) { render(h("h1", {}, "المقارنة"), h("div", { class: "notice" }, "المقارنة متاحة في الباقة الاحترافية وباقات المحامين والشركات."), h("a", { href: "#/plans" }, "الاشتراكات")); return; }
  const a = h("textarea", { "aria-label": "النص الأول", placeholder: "النص الأول (مثلاً نسخة العقد القديمة)" }), b = h("textarea", { "aria-label": "النص الثاني", placeholder: "النص الثاني" });
  const out = h("div"); const jOut = h("div"); const jIds = h("input", { type: "text", "aria-label": "أرقام الأحكام", placeholder: "أرقام الأحكام مفصولة بفاصلة، مثل: 1,2" });
  render(h("h1", {}, "مقارنة الوثائق والأحكام"),
    h("div", { class: "card" }, h("h2", {}, "مقارنة نصين"), h("div", { class: "grid" }, a, b),
      h("button", { class: "btn", onclick: async () => {
        if (!a.value.trim() || !b.value.trim()) { toast("ألصق النصين أولاً"); return; }
        try {
          const r = await api("/compare/texts", { body: { left_text: a.value, right_text: b.value } });
          out.replaceChildren(h("div", { class: "diff card" }, r.ops.map((o) => h("div", { class: o.op }, o.op === "added" ? "+ " : o.op === "removed" ? "− " : "", o.text))));
        } catch (e) { out.replaceChildren(errorBox(e)); }
      } }, "قارن"), out),
    h("div", { class: "card" }, h("h2", {}, "مقارنة أحكام منشورة"), jIds, h("button", { class: "btn", onclick: async () => {
      try {
        const r = await api("/compare/judgments", { body: { ids: jIds.value.split(/[,،\s]+/).map(Number).filter(Boolean) } });
        jOut.replaceChildren(h("p", { class: "small" }, "مصطلحات مشتركة: ", r.common_terms.join("، ")), h("p", { class: "muted small" }, r.note),
          h("div", { class: "grid" }, r.judgments.map((j) => h("div", { class: "cite" }, h("strong", {}, j.dispute_type), h("p", { class: "small" }, j.facts), h("p", { class: "small" }, "الاتجاه: ", j.outcome_direction || "—"), h("p", { class: "small muted" }, "عناصر خاصة: ", j.unique_terms.join("، "))))));
      } catch (e) { jOut.replaceChildren(errorBox(e)); }
    } }, "قارن الأحكام"), jOut));
}

async function pageAlerts() {
  render(loading());
  try {
    const al = await api("/alerts");
    render(h("h1", {}, "التنبيهات والتحديثات"), h("p", { class: "muted" }, "تنبيهات اعتماد إصدارات جديدة من الوثائق في المجالات التي تهمك. يمكنك اختيار اهتماماتك من الإعدادات."),
      al.length ? h("ul", { class: "clean card" }, al.map((a) => h("li", {}, h("strong", {}, a.title), h("p", { class: "small" }, a.body), a.document_id ? h("a", { href: `#/doc/${a.document_id}`, class: "small" }, "عرض الوثيقة") : null, " ", h("span", { class: "muted small" }, fmtDate(a.created_at)))))
        : h("div", { class: "card empty" }, "لا توجد تنبيهات حالياً."));
  } catch (e) { render(errorBox(e)); }
}

async function pagePlans() {
  render(loading());
  try {
    const ps = await api("/plans");
    const lim = (v) => (v === null || v === undefined ? "غير محدود" : v);
    render(h("h1", {}, "الاشتراكات والفواتير"),
      h("div", { class: "notice" }, ps.some((p) => p.price_sar_monthly != null) ? "الدفع الإلكتروني غير مفعّل بعد. للاشتراك أو تغيير الباقة " : "الأسعار لم تُحدد بعد، والدفع الإلكتروني غير مفعّل. للاستفسار ", supportLink("راسل الدعم"), "."),
      h("div", { class: "grid" }, ps.map((p) => h("div", { class: "card" }, h("h2", {}, p.name_ar), h("p", { class: "question" }, p.price_sar_monthly != null ? `${p.price_sar_monthly} ريال شهرياً` : "السعر يحدد لاحقاً"),
        h("ul", { class: "small" }, h("li", {}, "التحليلات الشهرية: ", lim(p.monthly_analyses)), h("li", {}, "عمليات البحث: ", lim(p.monthly_searches)), h("li", {}, "رفع المستندات: ", lim(p.max_uploads)),
          p.can_compare ? h("li", {}, "مقارنة الوثائق والأحكام") : null, p.multi_user ? h("li", {}, "حسابات متعددة وصلاحيات") : null, p.private_library ? h("li", {}, "مكتبة داخلية خاصة") : null),
        state.me && state.me.user.plan_code === p.code ? h("span", { class: "badge ok" }, "باقتك الحالية") : null))));
  } catch (e) { render(errorBox(e)); }
}

function legalPage(title, sections, ...more) {
  return h("div", { class: "card" }, h("h2", {}, title), sections.map(([head, text]) => [h("h3", {}, head), h("p", {}, text)]), more,
    h("p", { class: "muted small" }, "تاريخ الإصدار: ", state.meta.terms_version));
}

async function pageHelp(sub) {
  render(loading());
  const get = (path, tab) => (sub === tab ? api(path) : null);
  const [gl, au, src] = await Promise.all([get("/glossary", "glossary"), get("/authorities", "authorities"), get("/sources", "sources")]);
  const op = state.meta.operator, who = op.name || "الجهة المشغلة (لم يُحدد اسمها بعد)";
  const tabs = { guide: "كيف أستخدم المنصة", glossary: "شرح المصطلحات", authorities: "دليل الجهات", sources: "سجل المصادر", terms: "الشروط", privacy: "الخصوصية", contact: "تواصل معنا" };
  const cur = tabs[sub] ? sub : "guide";
  const body = {
    guide: () => h("div", { class: "card" }, h("ol", { class: "steps" },
      h("li", {}, "اضغط «اشرح مشكلتك» واكتب ما حدث بلغتك. لا تحتاج معرفة اسم النظام."),
      h("li", {}, "أجب عن الأسئلة القصيرة. كل سؤال يوضح سبب طرحه، ويمكنك تخطيه."),
      h("li", {}, "أرفق مستنداتك إن وجدت، وراجع النص المستخرج منها وأكّده."),
      h("li", {}, "اضغط «حلّل مشكلتي». ستحصل على تقرير منظم من 12 قسماً."),
      h("li", {}, "افتح كل استشهاد لترى المادة كاملة في وثيقتها، وتحقق من حالتها وتاريخ آخر تحقق."),
      h("li", {}, "احفظ التقرير أو اطبعه أو شاركه برابط آمن مؤقت.")),
      h("h2", { class: "card-title" }, "ماذا تعني أوصاف التقييم؟"), h("ul", {},
        h("li", {}, "«توجد نصوص تدعم الموقف وفق الوقائع الحالية»: وجدنا نصوصاً معتمدة تتصل بحقك بحسب روايتك."),
        h("li", {}, "«الموقف محتمل ويتوقف على إثبات محدد»: النص موجود لكن نتيجته تعتمد على ما تستطيع إثباته."),
        h("li", {}, "«توجد نقاط ضعف أو مخاطر»: هناك التزامات أو تعارضات قد يُحتج بها عليك."),
        h("li", {}, "«المعلومات غير كافية»: نحتاج تفاصيل أكثر."), h("li", {}, "«لا يظهر سند كافٍ»: لم نجد في مكتبتنا المعتمدة ما يكفي، ولن نخمّن."))),
    glossary: () => h("dl", { class: "card kv" }, gl.map((g) => [h("dt", {}, g.term), h("dd", {}, g.explanation)])),
    authorities: () => h("ul", { class: "clean card" }, au.map((a) => h("li", {}, h("a", { href: a.url, target: "_blank", rel: "noopener noreferrer" }, a.name_ar), " — ", a.role_ar))),
    sources: () => h("div", { class: "table-wrap card" }, h("p", { class: "small muted" }, "قائمة بداية بالجهات الرسمية. «يحتاج مراجعة» تعني أن شروط الاستخدام وطريقة الوصول لم تراجع بعد، ولم تُربط آلياً."),
      h("table", {}, h("thead", {}, h("tr", {}, ["الجهة", "الفئة", "طريقة الوصول", "الحالة", "آخر تحقق"].map((x) => h("th", {}, x)))),
        h("tbody", {}, src.map((s) => h("tr", {}, h("td", {}, h("a", { href: s.home_url, target: "_blank", rel: "noopener noreferrer" }, s.name_ar)), h("td", {}, s.category), h("td", {}, ACCESS_AR[s.access_method] || s.access_method),
          h("td", {}, s.status === "active" ? h("span", { class: "badge ok" }, "نشط") : s.status === "stopped" ? h("span", { class: "badge bad" }, "متوقف") : h("span", { class: "badge warn" }, "يحتاج مراجعة")), h("td", {}, fmtDate(s.last_verified_at))))))),
    terms: () => legalPage("شروط الاستخدام", [
      ["ما هذه الخدمة", `تشغّل المنصة ${who}. تعرض نصوصاً نظامية سعودية منشورة من جهاتها الرسمية، وتربط وصفك للمشكلة بما يتصل بها من مواد.`],
      ["ليست استشارة ولا تمثيلاً", "ما تعرضه المنصة معلومات عامة تُختار آلياً، ولا تنشئ علاقة محامٍ بموكل، ولا تغني عن محامٍ مرخص. لا نتوقع حكم المحكمة ولا نضمن نتيجة. إن كانت لديك مهلة أو جلسة قريبة فراجع محامياً أو الجهة المختصة فوراً."],
      ["دقة النصوص", "ننقل النص من مصدره الرسمي ونذكر رابطه وتاريخ أخذه، وننبه حين لا نعرف حالة نفاذه أو تعديلاته. النسخة الرسمية عند الجهة المصدرة هي المرجع عند أي اختلاف، والمكتبة لا تشمل كل الأنظمة."],
      ["ما يلزمك", "أن تكون بلغت 18 سنة أو تستخدم المنصة بعلم وليك، وأن تحفظ كلمة مرورك، وأن تصف ما حدث بصدق، وألا تكتب بيانات غيرك بلا حاجة ولا حق."],
      ["ما لا يُسمح به", "تعطيل المنصة أو تجاوز حدودها أو سحب محتواها آلياً، أو استخدامها في الإضرار بغيرك أو انتحال صفته، أو تقديم تقاريرها على أنها صادرة من محامٍ أو جهة رسمية."],
      ["الباقات", "حدود كل باقة وسعرها إن وُجد معروضة في صفحة الاشتراكات. لا يُحصّل منك شيء داخل المنصة قبل أن يظهر السعر وتوافق عليه."],
      ["إيقاف الحساب", "لك أن تحذف حسابك متى شئت من صفحة الحساب والخصوصية. ولنا أن نوقف حساباً يخالف هذه الشروط بعد إشعاره، إلا إن كان في الانتظار ضرر على غيره."],
      ["النظام الواجب التطبيق", "تخضع هذه الشروط لأنظمة المملكة العربية السعودية وتختص بها محاكمها، ولا ينقص شيء فيها حقاً يقرره لك النظام."],
      ["تغيير الشروط", "إن غيّرنا الشروط غيّرنا تاريخ إصدارها أدناه."],
    ]),
    privacy: () => legalPage("سياسة الخصوصية", [
      ["من المسؤول عن بياناتك", `${who} هي جهة التحكم في بياناتك وفق نظام حماية البيانات الشخصية.`],
      ["ما نجمعه ولماذا", "بريدك واسمك لفتح الحساب، ووصف مشكلتك وإجاباتك والمستندات التي ترفعها لتقديم التحليل، وسجل بالعمليات الحساسة لحماية الحسابات. لا نطلب رقم هويتك ولا أرقام حساباتك."],
      ["كيف نحميها", "نخفي آلياً ما نتعرف عليه من أرقام الهوية والجوال والآيبان والبطاقات والبريد في النصوص، وقد يفوتنا بعضها فلا تكتبها. الملفات المرفوعة ونصوصها مشفرة عند التخزين. وصف القضية محفوظ في قاعدة بيانات المنصة ولا يصل إليه غيرك إلا مشغّل الخادم."],
      ...(state.meta.pilot ? [["تقييمات التجربة المحدودة", "إن قيّمت نتيجة حفظنا السؤال الذي وافقت على إرساله بعد أن تراه، وتقييمك وملاحظتك وعناوين المواد المعروضة واليوم، بلا اسمك ولا بريدك، فلا تُحذف مع حسابك. وسؤال مطابق لوصف قضية محفوظة لديك يمكن رده إليها ما دامت محفوظة. نستعملها لتحسين الإجابات ونحذفها بعد انتهاء التجربة."]] : []),
      ["كم نحتفظ بها", `${state.meta.auto_delete_files ? `المستندات تُحذف آلياً بعد ${state.meta.file_retention_days} يوماً من رفعها.` : "المستندات تبقى على الجهاز الذي يشغّل المنصة حتى تحذفها."} القضايا والتقارير تبقى حتى تحذفها أو تحذف حسابك. سجل العمليات يبقى بعد حذف الحساب بلا هوية صاحبه. وقد تبقى نسخ احتياطية إلى حين دورها في الحذف.`],
      ["مع من نشاركها", (state.meta.external_ai || {}).enabled ? "لا نبيع بياناتك. لا يُرسل وصف قضيتك إلى مزود ذكاء اصطناعي خارجي إلا إذا وافقت على ذلك في القضية نفسها، ولك سحب موافقتك." : "لا نبيع بياناتك، ولا نرسلها إلى أي مزود خارجي: التحليل كله يجري داخل المنصة. ولا تُستخدم لتدريب نماذج."],
      ["الروابط التي تشاركها", "الرابط المشترك يعرض النصوص النظامية دون وقائعك، وينتهي بعد 7 أيام، ويمكنك إلغاؤه من صفحة التقرير."],
      ["ملفات الارتباط", "لا نستخدم ملفات ارتباط ولا أدوات تتبع. يُحفظ في متصفحك رمز دخولك وتفضيلات العرض فقط."],
      ["حقوقك", "لك أن تطلع على بياناتك وتنزّل نسخة منها وتطلب تصحيحها وتحذفها. التنزيل والحذف متاحان من صفحة الحساب والخصوصية، وما عداهما بمراسلة الدعم. ولك أن تشتكي إلى الهيئة السعودية للبيانات والذكاء الاصطناعي (سدايا)."],
    ], h("a", { href: "#/settings" }, "الحساب والخصوصية")),
    contact: () => h("div", { class: "card" }, h("h2", {}, "تواصل معنا"),
      h("dl", { class: "kv" }, h("dt", {}, "الجهة المشغلة"), h("dd", {}, op.name || "لم تُحدد بعد"), h("dt", {}, "بريد الدعم"), h("dd", {}, op.support_email ? h("a", { href: `mailto:${op.support_email}` }, op.support_email) : "لم يُحدد بعد")),
      h("p", { class: "muted small" }, "للإبلاغ عن خطأ في استشهاد بعينه استخدم الزر الموجود تحته في التقرير، ليصلنا مع مادته.")),
  }[cur]();
  render(h("h1", {}, "مركز المساعدة"), h("div", { class: "tabs" }, Object.entries(tabs).map(([k, v]) => h("button", { class: k === cur ? "on" : null, onclick: () => (location.hash = `#/help/${k}`) }, v))), body);
}

function deleteForm() {
  const pw = h("input", { type: "password", id: "delPw", autocomplete: "current-password", required: true });
  const out = h("div");
  return h("form", { onsubmit: async (e) => {
    e.preventDefault();
    if (!confirm("سيُحذف حسابك وكل قضاياك ومستنداتك وتقاريرك نهائياً. هل أنت متأكد؟")) return;
    try { await api("/me/delete", { body: { password: pw.value } }); logout(); toast("حُذف الحساب وبياناته"); }
    catch (ex) { out.replaceChildren(errorBox(ex)); }
  } }, h("p", { class: "small" }, "يُحذف الحساب والقضايا والمستندات والتقارير نهائياً، ولا يمكن استرجاعها. نزّل نسخة من بياناتك أولاً إن أردت."),
    h("label", { for: "delPw" }, "كلمة المرور للتأكيد"), pw, out, h("button", { class: "btn danger", style: "margin-top:10px" }, "احذف حسابي نهائياً"));
}

async function pageSettings() {
  if (!requireLogin()) return;
  const me = await api("/me");
  const boxes = state.domains.map((d) => h("label", { class: "check" }, h("input", { type: "checkbox", value: d.code, checked: me.interests.includes(d.code) }), h("span", {}, d.name_ar)));
  render(h("h1", {}, "الحساب والخصوصية"),
    h("div", { class: "card" }, h("dl", { class: "kv" }, h("dt", {}, "الاسم"), h("dd", {}, me.user.display_name), h("dt", {}, "البريد"), h("dd", {}, me.user.email), h("dt", {}, "الدور"), h("dd", {}, me.user.role_ar), h("dt", {}, "الباقة"), h("dd", {}, me.plan ? me.plan.name_ar : "—"))),
    h("div", { class: "card" }, h("h2", {}, "اهتماماتي (للتنبيهات)"), h("div", { class: "grid" }, boxes),
      h("button", { class: "btn", onclick: async () => { await api("/me/interests", { method: "PUT", body: { domains: boxes.map((b) => b.querySelector("input")).filter((i) => i.checked).map((i) => i.value) } }); toast("حُفظت الاهتمامات"); } }, "حفظ")),
    mfaCard(me.user, me.mfa_recovery_codes_left),
    h("div", { class: "card" }, h("h2", {}, "بياناتي"),
      h("div", { class: "row" },
        h("button", { class: "btn ghost", onclick: async () => {
          const data = await api("/me/export"); const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
          const a = h("a", { href: URL.createObjectURL(blob), download: "my-data.json" }); document.body.append(a); a.click(); a.remove();
        } }, "تنزيل نسخة من بياناتي")),
      h("details", { style: "margin-top:14px" }, h("summary", {}, "حذف حسابي وبياناتي"), deleteForm())),
    h("div", { class: "card" }, h("h2", {}, "كلمة المرور والجلسات"), passwordForm(() => pageSettings()),
      h("hr"), h("p", { class: "small" }, "إن دخلت من جهاز لا تستخدمه الآن فأنهِ كل الجلسات، ثم سجّل الدخول من جديد."),
      h("button", { class: "btn ghost", onclick: async () => { const r = await api("/me/logout-all", { method: "POST" }); logout(); toast(r.message); } }, "إنهاء كل الجلسات")),
    h("div", { class: "card" }, h("h2", {}, "حجم الخط"), h("div", { class: "row" }, [14, 16, 18, 20].map((s) => h("button", { class: "chip", onclick: () => { document.documentElement.style.setProperty("--fs", s + "px"); localStorage.setItem("sla_fs", s); } }, s === 16 ? "عادي" : s + "px")))));
}

function mfaCard(user, codesLeft) {
  const box = h("div");
  const setToken = saveToken;
  const code = () => h("input", { type: "text", inputmode: "numeric", autocomplete: "one-time-code", maxlength: "6", placeholder: "123456" });
  if (user.mfa_enabled) {
    const pw = h("input", { type: "password", autocomplete: "current-password", placeholder: "كلمة المرور" }); const c = code();
    box.append(h("p", {}, h("span", { class: "badge ok" }, "مفعّل"), " يُطلب رمز من تطبيق المصادقة عند كل تسجيل دخول. رموز الاسترداد المتبقية: ", String(codesLeft ?? "—"), ". يمكن إدخال رمز استرداد مكان رمز التطبيق عند الدخول."),
      h("div", { class: "row" }, h("button", { class: "btn ghost", onclick: async () => {
        try { const r = await api("/me/mfa/recovery-codes", { body: { password: pw.value, code: c.value.trim() } }); box.append(h("pre", { style: "direction:ltr;user-select:all" }, r.recovery_codes.join("\n")), h("p", { class: "small muted" }, "الرموز السابقة لم تعد صالحة.")); }
        catch (ex) { box.append(errorBox(ex)); }
      } }, "توليد رموز استرداد جديدة (أدخل كلمة المرور والرمز أدناه)")),
      h("div", { class: "row" }, pw, c, h("button", { class: "btn danger", onclick: async () => {
        try { const r = await api("/me/mfa/disable", { body: { password: pw.value, code: c.value.trim() } }); setToken(r.token); toast("عُطّل التحقق بخطوتين"); pageSettings(); }
        catch (ex) { box.append(errorBox(ex)); }
      } }, "تعطيل")));
  } else {
    const staff = ["content_manager", "reviewer", "admin"].includes(user.role);
    box.append(h("p", {}, h("span", { class: "badge warn" }, "غير مفعّل"), staff ? " حسابك إداري: صلاحيات الإدارة تتطلب التحقق بخطوتين في بيئة الإنتاج." : " ننصح بتفعيله لحماية قضاياك ومستنداتك."),
      h("button", { class: "btn", onclick: async (e) => {
        try {
          const r = await api("/me/mfa/setup", { body: {} }); e.target.remove(); const c = code();
          box.append(h("p", {}, "أضف هذا السر يدوياً في تطبيق المصادقة (مثل Google Authenticator أو Microsoft Authenticator)، ثم أدخل الرمز الظاهر:"),
            h("code", { style: "direction:ltr;display:block;padding:8px;user-select:all;word-break:break-all" }, r.secret),
            h("p", { class: "muted small" }, "لا تشارك هذا السر مع أحد. لن يُعرض مرة أخرى بعد التفعيل."),
            h("div", { class: "row" }, c, h("button", { class: "btn", onclick: async () => {
              try {
                const x = await api("/me/mfa/enable", { body: { code: c.value.trim() } }); setToken(x.token); toast(x.message);
                box.replaceChildren(h("div", { class: "notice" }, h("strong", {}, "رموز الاسترداد (تُعرض مرة واحدة فقط): "), "احفظها في مكان آمن. كل رمز يُستخدم مرة واحدة لتسجيل الدخول إذا فقدت تطبيق المصادقة."),
                  h("pre", { style: "direction:ltr;user-select:all", "aria-label": "رموز الاسترداد" }, x.recovery_codes.join("\n")),
                  h("button", { class: "btn", onclick: () => pageSettings() }, "حفظتها، متابعة"));
              }
              catch (ex) { box.append(errorBox(ex)); }
            } }, "تأكيد التفعيل")));
        } catch (ex) { box.append(errorBox(ex)); }
      } }, "إعداد التحقق بخطوتين"));
  }
  return h("div", { class: "card" }, h("h2", {}, "التحقق بخطوتين"), box);
}

// ------------------------------------------------------------------ لوحة الإدارة
async function pageAdmin(tab) {
  if (!requireLogin()) return;
  if (!isStaff()) { render(h("div", { class: "notice bad" }, "هذه الصفحة لفريق إدارة المحتوى فقط.")); return; }
  const tabs = { stats: "نظرة عامة", library: "حالة المكتبة", collection: "حصر المصادر", queue: "قائمة المراجعة", import: "استيراد وثيقة", docs: "الوثائق", sources: "سجل المصادر", judgments: "الأحكام", citations: "بلاغات الاستشهاد" };
  if (can("explanations.review")) tabs.explanations = "مراجعة الشروح";
  if (can("users.manage")) Object.assign(tabs, { users: "المستخدمون", plans: "الباقات والأسعار", pilot: "تقييمات التجربة", audit: "سجل التدقيق" });
  const cur = tabs[tab] ? tab : "stats";
  const body = h("div", {}, loading());
  render(h("h1", {}, "لوحة الإدارة"), h("div", { class: "tabs" }, Object.entries(tabs).map(([k, v]) => h("button", { class: k === cur ? "on" : null, onclick: () => (location.hash = `#/admin/${k}`) }, v))), body);
  try { body.replaceChildren(await ADMIN[cur]()); } catch (e) { body.replaceChildren(errorBox(e)); }
}

const QUALITY_AR = { unknown: "غير مقيّمة", good: "جيدة", needs_review: "تحتاج مراجعة", poor: "ضعيفة" };
function extractionBox(v) {
  const sel = h("select", {}, Object.entries(QUALITY_AR).map(([k, l]) => h("option", { value: k, selected: k === v.extraction_quality }, l)));
  const notes = h("input", { type: "text", placeholder: "ما الذي قارنته بالأصل؟", value: v.extraction_notes || "" });
  return h("div", { class: "notice" },
    h("div", { class: "small" }, "الملف الأصلي: ", v.original_filename, " · طريقة الاستخراج: ", v.extraction_method, " · البصمة: ", h("code", { dir: "ltr" }, v.original_sha256.slice(0, 16), "…"),
      " · جودة الاستخراج: ", h("strong", {}, QUALITY_AR[v.extraction_quality])),
    h("div", { class: "row small" },
      h("button", { class: "btn ghost", onclick: async () => {
        const r = await fetch(`/api/admin/versions/${v.version_id}/original`, { headers: { Authorization: `Bearer ${state.token}` } });
        if (!r.ok) return toast((await r.json()).detail || "تعذر التنزيل");
        const url = URL.createObjectURL(await r.blob()); const a = h("a", { href: url, download: v.original_filename }); document.body.append(a); a.click(); a.remove(); URL.revokeObjectURL(url);
      } }, "تنزيل الأصل للمقارنة"), sel, notes,
      h("button", { class: "btn ghost", onclick: async () => { try { await api(`/admin/versions/${v.version_id}/extraction`, { body: { quality: sel.value, notes: notes.value } }); toast("حُفظ التقييم"); pageAdmin("queue"); } catch (e) { toast(e.message); } } }, "حفظ التقييم")),
    h("p", { class: "small muted" }, "لا يمكن اعتماد نص مستخرج من ملف قبل تقييم جودته بـ«جيدة» بعد مقارنته بالأصل."));
}

const ACCESS_AR = { official_api: "API رسمي", manual_download: "تنزيل يدوي", rss: "RSS", public_web: "صفحة ويب عامة", manual_entry: "إدخال يدوي", manual: "يدوي" };
const SRC_STATUS_AR = { active: "نشط", needs_review: "يحتاج مراجعة", stopped: "متوقف" };
const tbl = (heads, rowsArr, cls) => h("div", { class: "table-wrap card" }, h("table", { class: cls }, h("thead", {}, h("tr", {}, heads.map((x) => h("th", {}, x)))), h("tbody", {}, rowsArr)));

const ADMIN = {
  async pilot() {
    const d = await api("/admin/pilot");
    const del = (id) => async () => { if (!confirm("حذف هذا التقييم نهائياً؟")) return; await api(`/admin/pilot/${id}`, { method: "DELETE" }); pageAdmin("pilot"); };
    return h("div", {}, d.on ? null : h("div", { class: "notice warn" }, "التجربة المحدودة غير مفعّلة (PILOT_MODE)."),
      h("div", { class: "row" }, Object.entries(RATING_AR).map(([k, v]) => h("span", {}, `${v}: ${d.counts[k] || 0}`)),
        h("button", { class: "btn ghost", onclick: async () => {
          const r = await fetch("/api/admin/pilot.csv", { headers: { Authorization: `Bearer ${state.token}` } });
          if (!r.ok) return toast("تعذر التنزيل");
          const url = URL.createObjectURL(await r.blob()); const a = h("a", { href: url, download: "pilot-feedback.csv" }); document.body.append(a); a.click(); a.remove(); URL.revokeObjectURL(url);
        } }, "تنزيل الكل (CSV)")),
      d.items.length ? d.items.map((r) => h("div", { class: "card" }, h("p", {}, h("strong", {}, RATING_AR[r.rating]), r.reason ? ` · ${REASON_AR[r.reason]}` : "", ` · ${r.kind === "search" ? "بحث" : "تحليل قضية"} · ${r.day} · ${r.app_version}`),
        h("p", { class: "pre" }, r.question), r.note ? h("p", {}, "ملاحظة: ", r.note) : null, r.shown.length ? h("p", { class: "small muted" }, "ما عُرض: ", r.shown.join("؛ ")) : null,
        h("button", { class: "btn ghost", onclick: del(r.id) }, "حذف"))) : h("div", { class: "card empty" }, "لا تقييمات بعد."));
  },
  async stats() {
    const [s, ready, ops] = await Promise.all([api("/admin/stats"), can("audit.read") ? api("/admin/readiness") : null, can("audit.read") ? api("/admin/alerts") : null]);
    const blockers = ready ? ready.launch_blockers : [];
    const labels = { documents: "الوثائق", approved_documents: "وثائق معتمدة", demo_documents: "وثائق تجريبية", pending_versions: "إصدارات قيد المراجعة", articles_indexed: "مواد مفهرسة",
      judgments: "الأحكام", sources: "المصادر المسجلة", sources_active: "مصادر نشطة", users: "المستخدمون", analyses: "التحليلات", unsupported_answers: "إجابات بلا سند كافٍ", open_citation_reports: "بلاغات استشهاد مفتوحة" };
    return h("div", {}, ops && ops.alerts.length ? h("div", { class: "notice warn", role: "status" }, h("strong", {}, "تنبيهات التشغيل:"), h("ul", {}, ops.alerts.map((a) => h("li", {}, a.message)))) : null,
      blockers.length ? h("div", { class: "notice warn" }, h("strong", {}, "قبل فتح المنصة للجمهور:"), h("ul", {}, blockers.map((b) => h("li", {}, b.message)))) : null,
      h("div", { class: "grid" }, Object.entries(labels).map(([k, v]) => h("div", { class: "card" }, h("div", { class: "muted small" }, v), h("div", { class: "question" }, s[k])))));
  },
  async library() {
    const s = await api("/admin/library-status");
    const cols = { documents: "الوثائق", official: "رسمية", demo: "تجريبية", approved: "معتمدة داخلياً", pending_review: "قيد المراجعة", status_verified: "حالتها موثقة رسمياً", with_original_file: "لها ملف أصلي", eligible_strict: "صالحة للإنتاج (الوضع الصارم)" };
    const t = s.totals;
    return h("div", {},
      t.eligible_strict === 0 ? h("div", { class: "notice bad" }, h("strong", {}, "لا توجد وثيقة صالحة للاستخدام في الإنتاج بعد. "), "في الوضع الصارم ستمتنع المنصة عن الإجابة حتى تُستورد وثائق رسمية وتُراجع ويُوثق مصدرها وحالتها.") : null,
      h("p", { class: "small muted" }, "أرقام فعلية من قاعدة البيانات بتاريخ ", fmtDate(s.generated_at), ". المصادر: ", t.sources, " (النشطة ", t.sources_active, ") · الأحكام الرسمية: ", t.judgments_official, " · التجريبية: ", t.judgments_demo),
      tbl(["المجال", ...Object.values(cols)], s.by_domain.filter((d) => d.documents || ["labor", "real_estate", "banking", "commerce"].includes(d.domain)).map((d) => h("tr", {}, h("td", {}, d.name_ar), Object.keys(cols).map((k) => h("td", {}, d[k]))))));
  },
  async collection() {
    const s = await api("/admin/collection-status");
    const t = s.totals;
    const CHECK_AR = { reachable: "متاح", unreachable: "غير متاح", blocked_by_network: "محجوب من شبكة الخادم", error: "خطأ", robots_disallow: "يمنعه robots.txt" };
    const TSTAT_AR = { pending: "بانتظار التنزيل", url_unknown: "الرابط غير معروف بعد", downloaded: "نُزّل", failed: "فشل", duplicate: "مكرر", skipped_terms: "تُرك احتراماً للقيود" };
    const kv = { sources: "الجهات المسجلة", sources_reachable: "جهات وصلنا إليها", sources_blocked_by_network: "جهات محجوبة من الشبكة", sources_never_checked: "جهات لم تُفحص", sources_compliance_reviewed: "بطاقات امتثال مراجعة",
      targets: "وثائق مستهدفة", targets_with_known_url: "لها رابط رسمي معروف", targets_downloaded: "نُزّلت فعلاً", official_documents: "وثائق رسمية في المكتبة", official_with_original: "لها أصل محفوظ وبصمة",
      official_pending_review: "تنتظر مراجعة قانونية", official_approved: "معتمدة", official_repealed_or_amended: "معدلة أو ملغاة", extraction_failures: "إخفاقات استخراج", judgments_official: "أحكام رسمية", attempts_logged: "محاولات مسجلة" };
    return h("div", {},
      h("div", { class: "notice" }, h("strong", {}, s.label, ": "), "الأرقام من قاعدة البيانات بتاريخ ", fmtDate(s.generated_at), ". تسجيل جهة أو هدف ليس دليلاً على جمع وثائقه."),
      h("div", { class: "grid" }, Object.entries(kv).map(([k, v]) => h("div", { class: "card" }, h("div", { class: "muted small" }, v), h("div", { class: "question" }, t[k])))),
      can("sources.manage") ? h("div", { class: "row" }, h("button", { class: "btn ghost", onclick: async () => { try { const r = await api("/admin/collection/check-sources", { body: {} }); toast("انتهى الفحص: " + JSON.stringify(r.by_result)); pageAdmin("collection"); } catch (e) { toast(e.message); } } }, "فحص الوصول إلى الجهات الآن")) : null,
      h("h3", {}, "التغطية حسب القطاع"),
      tbl(["القطاع", "مستهدفة", "نُزّلت", "التغطية", "وثائق", "معتمدة"], s.by_sector.map((x) => h("tr", {}, h("td", {}, x.name_ar), h("td", {}, x.targets), h("td", {}, x.downloaded), h("td", {}, x.coverage_pct === null ? "—" : x.coverage_pct + "%"), h("td", {}, x.documents), h("td", {}, x.approved)))),
      h("h3", {}, "الجهات والمصادر"),
      tbl(["الجهة", "النطاق", "آخر فحص", "النتيجة", "وثائق", "معتمدة"], s.sources.map((x) => h("tr", {}, h("td", {}, x.name_ar), h("td", { dir: "ltr" }, x.allowed_domain), h("td", {}, x.last_check_at ? fmtDate(x.last_check_at) : "لم يُفحص"), h("td", { title: x.last_check_detail || "" }, CHECK_AR[x.last_check_result] || "—"), h("td", {}, x.documents), h("td", {}, x.approved)))),
      h("h3", {}, "النواقص حسب الأولوية"),
      tbl(["الأولوية", "الوثيقة", "القطاع", "الحالة", "السبب"], s.gaps_by_priority.map((g) => h("tr", {}, h("td", {}, g.priority), h("td", {}, g.title), h("td", {}, g.sector), h("td", {}, TSTAT_AR[g.status] || g.status), h("td", { class: "small" }, g.last_error || "")))),
      s.failures.length ? h("div", {}, h("h3", {}, "الإخفاقات المسجلة"), tbl(["النوع", "النتيجة", "العدد"], s.failures.map((f) => h("tr", {}, h("td", {}, f.kind), h("td", {}, f.outcome), h("td", {}, f.n))))) : null);
  },
  async explanations() {
    const q = await api("/admin/explanations");
    if (!q.length) return h("div", { class: "card empty" }, "لا توجد شروح بانتظار المراجعة.");
    return h("div", {}, h("p", { class: "muted small" }, "الشرح لا يظهر للمستخدم إلا بعد اعتمادك. لا يغير الشرح الاقتباس ولا بيانات الوثيقة. اكتب سبب قرارك دائماً."),
      q.map((e) => {
        const reason = h("input", { type: "text", placeholder: "سبب القرار (إلزامي)" });
        const edit = h("textarea", { style: "min-height:80px" }, e.generated_text);
        const act = async (decision) => {
          try { await api(`/admin/explanations/${e.id}`, { body: { decision, reason: reason.value, text: decision === "edit" ? edit.value : null } }); toast("حُفظ القرار"); pageAdmin("explanations"); }
          catch (ex) { toast(ex.message); }
        };
        return h("div", { class: "card" }, h("h3", {}, e.document_title, " — ", e.article_label, " ", demoBadge(e.is_demo)),
          h("p", { class: "small" }, h("strong", {}, "نص المادة: ")), h("blockquote", {}, e.article_text),
          h("p", { class: "small" }, h("strong", {}, "شرح النموذج (", e.model, "):")), edit,
          h("p", { class: "small muted" }, "الفحص الآلي: ", e.auto_check.level === "supported" ? "منقول حرفياً" : "يحتاج حكمك — " + (e.auto_check.reason || "صياغة حرة")),
          h("div", { class: "row" }, reason,
            h("button", { class: "btn", onclick: () => act("approve") }, "اعتماد كما هو"),
            h("button", { class: "btn ghost", onclick: () => act("edit") }, "اعتماد بعد التعديل"),
            h("button", { class: "btn ghost", onclick: () => act("reject") }, "رفض")));
      }));
  },
  async queue() {
    const q = await api("/admin/review-queue");
    if (!q.length) return h("div", { class: "card empty" }, "لا توجد إصدارات بانتظار المراجعة.");
    return h("div", {}, q.map((v) => {
      const notes = h("input", { type: "text", placeholder: "ملاحظات المراجعة" }); const diff = h("div");
      return h("div", { class: "card" }, h("h3", {}, v.title, ` — الإصدار ${v.version_no}`), h("p", { class: "small muted" }, v.change_summary || "", " · البصمة: ", v.sha256.slice(0, 16), "…"),
        v.original_sha256 ? extractionBox(v) : h("p", { class: "small muted" }, "نص مُدخل يدوياً (لا ملف أصلي مرفق). قارنه بالمصدر الرسمي قبل الاعتماد."),
        h("div", { class: "row" }, h("a", { href: `#/doc/${v.document_id}?version=${v.version_id}` }, "عرض النص"),
          v.approved_version_id ? h("button", { class: "btn ghost", onclick: async () => {
            const r = await api(`/library/documents/${v.document_id}/diff?old=${v.approved_version_id}&new=${v.version_id}`);
            diff.replaceChildren(h("div", { class: "diff" }, r.ops.filter((o) => o.op !== "equal").map((o) => h("div", { class: o.op }, o.op === "added" ? "+ " : "− ", o.text))));
          } }, "مقارنة بالمعتمد") : null),
        diff, can("content.approve") ? h("div", { class: "row", style: "margin-top:8px" }, notes,
          h("button", { class: "btn", onclick: async () => { try { await api(`/admin/versions/${v.version_id}/review`, { body: { approve: true, notes: notes.value } }); toast("اعتُمد"); pageAdmin("queue"); } catch (e) { toast(e.message); } } }, "اعتماد"),
          h("button", { class: "btn ghost", onclick: async () => { try { await api(`/admin/versions/${v.version_id}/review`, { body: { approve: false, notes: notes.value } }); toast("رُفض"); pageAdmin("queue"); } catch (e) { toast(e.message); } } }, "رفض"))
          : h("p", { class: "small muted" }, "الاعتماد من صلاحية المراجع القانوني."));
    }));
  },
  async import() {
    const srcs = await api("/admin/sources");
    const F = {};
    const field = (k, label, el) => { F[k] = el; return [h("label", {}, label), el]; };
    const out = h("div");
    const file = h("input", { type: "file", accept: ".pdf,.docx,.txt" });
    return h("div", { class: "card" },
      h("p", { class: "muted small" }, "الصق النص الرسمي كما هو، مع عناوين المواد بصيغة «المادة (1):» أو «المادة الأولى:». ستُقسَّم المواد وتُفهرس تلقائياً، وتبقى الوثيقة «قيد المراجعة» حتى يعتمدها مراجع آخر. لا تستورد إلا من مصدر رسمي يسمح بذلك."),
      field("title", "العنوان الرسمي", h("input", { type: "text" })),
      field("doc_type", "نوع الوثيقة", h("select", {}, Object.entries(state.meta.doc_types).map(([k, v]) => h("option", { value: k }, v)))),
      field("issuer", "الجهة المصدرة", h("input", { type: "text" })),
      field("doc_number", "رقم الوثيقة", h("input", { type: "text" })),
      field("source_id", "المصدر الرسمي", h("select", {}, h("option", { value: "" }, "—"), srcs.map((s) => h("option", { value: s.id }, s.name_ar)))),
      field("official_url", "الرابط الرسمي (يجب أن يكون ضمن نطاق المصدر)", h("input", { type: "text", dir: "ltr" })),
      field("domain_code", "المجال", h("select", {}, h("option", { value: "" }, "—"), state.domains.map((d) => h("option", { value: d.code }, d.name_ar)))),
      field("issued_at", "تاريخ الإصدار", h("input", { type: "date" })), field("published_at", "تاريخ النشر", h("input", { type: "date" })), field("effective_at", "تاريخ النفاذ", h("input", { type: "date" })),
      field("legal_status", "الحالة النظامية", h("select", {}, Object.entries(state.meta.legal_status).map(([k, v]) => h("option", { value: k, selected: k === "unverified" }, v)))),
      field("status_evidence", "سند الحالة (مطلوب لحالة «نافذة»)", h("input", { type: "text" })),
      field("usage_rights", "ملاحظات حقوق الاستخدام", h("input", { type: "text" })),
      field("text", "النص الكامل", h("textarea", { style: "min-height:260px" })),
      h("label", {}, "أو ارفع ملف النص (PDF/DOCX/TXT)"), file, out,
      h("button", { class: "btn", style: "margin-top:12px", onclick: async () => {
        const meta = {}; for (const [k, el] of Object.entries(F)) if (el.value) meta[k] = k === "source_id" ? Number(el.value) : el.value;
        try {
          let r;
          if (file.files[0]) { const fd = new FormData(); fd.append("file", file.files[0]); fd.append("meta", JSON.stringify({ ...meta, text: "placeholder-from-file" })); r = await api("/admin/documents/upload", { body: fd }); }
          else r = await api("/admin/documents", { body: meta });
          out.replaceChildren(h("div", { class: "notice" }, r.message, " ", h("a", { href: `#/doc/${r.document_id}` }, "عرض")));
        } catch (e) { out.replaceChildren(errorBox(e)); }
      } }, "استيراد"));
  },
  async docs() {
    const ds = await api("/admin/documents");
    return tbl(["الوثيقة", "الحالة", "مفعلة", "قيد المراجعة", "إجراءات"], ds.map((d) => {
      const ta = h("textarea", { style: "min-height:120px", placeholder: "الصق النص المحدث لإنشاء إصدار جديد" });
      return h("tr", {}, h("td", {}, h("a", { href: `#/doc/${d.id}` }, d.title), " ", demoBadge(d.is_demo), h("div", { class: "small muted" }, d.source_name || "")),
        h("td", {}, statusBadge(d.legal_status, state.meta.legal_status[d.legal_status])), h("td", {}, d.is_enabled ? "نعم" : "لا"), h("td", {}, d.pending_versions),
        h("td", {}, h("button", { class: "ref", onclick: async () => { await api(`/admin/documents/${d.id}`, { method: "PATCH", body: { is_enabled: d.is_enabled ? 0 : 1 } }); pageAdmin("docs"); } }, d.is_enabled ? "إيقاف" : "تفعيل"),
          can("content.approve") ? (() => {
            const notes = h("input", { type: "text", placeholder: "ملاحظات المقارنة بالنص الرسمي (10 أحرف على الأقل)" });
            const st = h("select", {}, [["unverified", "الحالة تبقى غير متحقق منها"], ["in_force", "نافذة (موثق)"], ["amended", "معدلة (موثق)"]].map(([v, l]) => h("option", { value: v }, l)));
            const run = async (matches) => { try { await api(`/admin/documents/${d.id}/official-check`, { body: { matches, notes: notes.value, status_confirmed: st.value } }); toast("سُجل التحقق"); pageAdmin("docs"); } catch (e) { toast(e.message); } };
            return h("details", {}, h("summary", { class: "small" }, "تحقق من المصدر الرسمي"), notes, st,
              h("div", { class: "row" }, h("button", { class: "btn ghost", onclick: () => run(true) }, "النص مطابق للرسمي"), h("button", { class: "btn ghost", onclick: () => run(false) }, "غير مطابق (إيقاف)")));
          })() : null,
          h("details", {}, h("summary", { class: "small" }, "إصدار جديد"), ta, h("button", { class: "btn ghost", onclick: async () => { const r = await api(`/admin/documents/${d.id}/versions`, { body: { text: ta.value, change_summary: "تحديث" } }); toast(r.message); } }, "إرسال للمراجعة"))));
    }));
  },
  async sources() {
    const ss = await api("/admin/sources");
    return tbl(["الجهة", "النطاق", "الوصول", "الحالة", "آخر فحص", "إجراءات"], ss.map((s) => h("tr", {},
      h("td", {}, h("a", { href: s.home_url, target: "_blank", rel: "noopener noreferrer" }, s.name_ar), h("div", { class: "small muted" }, s.access_notes)), h("td", { dir: "ltr" }, s.allowed_domain), h("td", {}, ACCESS_AR[s.access_method] || s.access_method),
      h("td", {}, SRC_STATUS_AR[s.status] || s.status), h("td", { class: "small" }, fmtDate(s.last_sync_at), " ", s.last_sync_result || ""),
      h("td", {}, can("sources.manage") ? [
        h("button", { class: "ref", onclick: async () => { const r = await api(`/admin/sources/${s.id}/check`, { method: "POST" }); toast(r.result); pageAdmin("sources"); } }, "فحص الرابط"), " ",
        h("select", { onchange: async (e) => { await api(`/admin/sources/${s.id}`, { method: "PATCH", body: { status: e.target.value } }); toast("حُدّثت الحالة"); } },
          ["active", "needs_review", "stopped"].map((v) => h("option", { value: v, selected: v === s.status }, { active: "نشط", needs_review: "يحتاج مراجعة", stopped: "متوقف" }[v])))] : null))));
  },
  async judgments() {
    const js = await api("/admin/judgments");
    const F = {}; const field = (k, label, el) => { F[k] = el; return [h("label", {}, label), el]; };
    const form = h("details", { class: "card" }, h("summary", {}, "إضافة حكم منشور"),
      field("court", "المحكمة أو اللجنة", h("input", { type: "text" })), field("dispute_type", "نوع النزاع", h("input", { type: "text" })),
      field("domain_code", "المجال", h("select", {}, h("option", { value: "" }, "—"), state.domains.map((d) => h("option", { value: d.code }, d.name_ar)))),
      field("judgment_date", "التاريخ", h("input", { type: "date" })), field("facts", "الوقائع المنشورة", h("textarea", {})), field("legal_issues", "المسائل القانونية", h("textarea", {})),
      field("principle", "المبدأ (إن كان منشوراً)", h("textarea", {})), field("ruling", "المنطوق بالقدر المسموح", h("textarea", {})), field("outcome_direction", "اتجاه الحكم", h("input", { type: "text" })),
      field("source_url", "رابط المصدر", h("input", { type: "text", dir: "ltr" })),
      h("button", { class: "btn", onclick: async () => { const b = {}; for (const [k, el] of Object.entries(F)) if (el.value) b[k] = el.value; try { await api("/admin/judgments", { body: b }); toast("أضيف الحكم قيد المراجعة"); pageAdmin("judgments"); } catch (e) { toast(e.message); } } }, "إضافة"));
    return h("div", {}, form, tbl(["النزاع", "المحكمة", "المراجعة", ""], js.map((j) => h("tr", {}, h("td", {}, j.dispute_type, " ", demoBadge(j.is_demo)), h("td", {}, j.court), h("td", {}, j.review_status),
      h("td", {}, j.review_status === "pending" && can("content.approve") ? h("button", { class: "ref", onclick: async () => { await api(`/admin/judgments/${j.id}/review`, { body: { approve: true } }); pageAdmin("judgments"); } }, "اعتماد") : null)))));
  },
  async citations() {
    if (!can("citations.review")) return h("p", { class: "muted" }, "من صلاحية المراجع.");
    const rs = await api("/admin/citation-reports");
    if (!rs.length) return h("div", { class: "card empty" }, "لا توجد بلاغات.");
    return tbl(["الوثيقة", "المادة", "السبب", "الحالة", ""], rs.map((r) => h("tr", {}, h("td", {}, r.title || "—"), h("td", {}, r.label || "—"), h("td", {}, r.reason), h("td", {}, r.status),
      h("td", {}, r.status === "open" ? [h("button", { class: "ref", onclick: async () => { await api(`/admin/citation-reports/${r.id}`, { body: { status: "resolved" } }); pageAdmin("citations"); } }, "تمت المعالجة"), " ",
        h("button", { class: "ref", onclick: async () => { await api(`/admin/citation-reports/${r.id}`, { body: { status: "dismissed" } }); pageAdmin("citations"); } }, "رفض")] : null))));
  },
  async users() {
    const us = await api("/admin/users");
    const roles = ["individual", "pro", "lawyer", "company", "content_manager", "reviewer", "admin"];
    const plans = await api("/plans");
    return tbl(["المستخدم", "الدور", "الباقة", "الحالة", "كلمة المرور"], us.filter((u) => !u.email.startsWith("auto-approval@")).map((u) => h("tr", {}, h("td", {}, u.display_name, h("div", { class: "small muted", dir: "ltr" }, u.email)),
      h("td", {}, h("select", { "aria-label": `دور ${u.display_name}`, onchange: async (e) => { try { await api(`/admin/users/${u.id}`, { method: "PATCH", body: { role: e.target.value } }); toast("حُدّث الدور"); } catch (er) { toast(er.message); } } }, roles.map((r) => h("option", { value: r, selected: r === u.role }, r)))),
      h("td", {}, h("select", { "aria-label": `باقة ${u.display_name}`, onchange: async (e) => { await api(`/admin/users/${u.id}`, { method: "PATCH", body: { plan_code: e.target.value } }); toast("حُدّثت الباقة"); } }, plans.map((p) => h("option", { value: p.code, selected: p.code === u.plan_code }, p.name_ar)))),
      h("td", {}, u.is_active ? "نشط" : "معطل", " ", u.id === state.me.user.id ? null : h("button", { class: "ref", onclick: async () => {
        if (u.is_active && !confirm(`تعطيل حساب ${u.display_name}؟ لن يستطيع الدخول حتى تعيد تفعيله.`)) return;
        await api(`/admin/users/${u.id}`, { method: "PATCH", body: { is_active: u.is_active ? 0 : 1 } }); toast("حُدّثت الحالة"); pageAdmin("users");
      } }, u.is_active ? "تعطيل" : "تفعيل")),
      h("td", {}, u.id === state.me.user.id ? "—" : h("button", { class: "ref", onclick: async (e) => {
        if (!confirm(`كلمة مرور مؤقتة لحساب ${u.display_name}؟ ستتوقف كلمته الحالية وتنتهي جلساته.`)) return;
        const cell = e.target.parentNode, r = await api(`/admin/users/${u.id}/reset-password`, { method: "POST" });
        cell.replaceChildren(h("code", { style: "direction:ltr;user-select:all" }, r.temporary_password), h("div", { class: "small muted" }, r.message));
      } }, "كلمة مؤقتة")))), "stack");
  },
  async plans() {
    const ps = await api("/plans");
    return h("div", {}, h("p", { class: "muted small" }, "لا توجد أسعار افتراضية. اترك الحقل فارغاً لإبقائه دون تغيير."), ps.map((p) => {
      const F = { price_sar_monthly: h("input", { type: "number", step: "0.01", placeholder: p.price_sar_monthly ?? "غير محدد" }), vat_percent: h("input", { type: "number", placeholder: p.vat_percent ?? "—" }),
        discount_percent: h("input", { type: "number", placeholder: p.discount_percent ?? "—" }), monthly_analyses: h("input", { type: "number", placeholder: p.monthly_analyses ?? "غير محدود" }), max_uploads: h("input", { type: "number", placeholder: p.max_uploads ?? "غير محدود" }) };
      return h("div", { class: "card" }, h("h3", {}, p.name_ar), h("div", { class: "grid" }, Object.entries({ price_sar_monthly: "السعر الشهري (ريال)", vat_percent: "الضريبة %", discount_percent: "الخصم %", monthly_analyses: "التحليلات الشهرية", max_uploads: "حد المستندات" }).map(([k, v]) => h("div", {}, h("label", {}, v), F[k]))),
        h("button", { class: "btn", onclick: async () => { const b = {}; for (const [k, el] of Object.entries(F)) if (el.value !== "") b[k] = Number(el.value); await api(`/admin/plans/${p.code}`, { method: "PATCH", body: b }); toast("حُفظت"); pageAdmin("plans"); } }, "حفظ"));
    }));
  },
  async audit() {
    const [log, aa] = await Promise.all([api("/admin/audit-log"), api("/admin/answer-audit")]);
    return h("div", {}, h("h2", {}, "سجل التحليلات (بلا محتوى القضايا)"), tbl(["الوقت", "النتيجة", "النموذج", "مقاطع مسترجعة", "مستشهد بها", "مستبعدة"], aa.map((a) => h("tr", {}, h("td", {}, a.created_at), h("td", {}, a.outcome), h("td", {}, a.model), h("td", {}, a.retrieved.length), h("td", {}, a.cited.length), h("td", {}, a.rejected_citations.length)))),
      h("h2", {}, "سجل الإجراءات الإدارية"), tbl(["الوقت", "المنفذ", "الإجراء", "الهدف", "تفاصيل"], log.map((l) => h("tr", {}, h("td", {}, l.created_at), h("td", {}, l.actor_id ?? "—"), h("td", {}, l.action), h("td", {}, l.target), h("td", { class: "small" }, l.details)))));
  },
};

// ------------------------------------------------------------------ الموجّه
async function loadMe() {
  if (!state.token) { state.me = null; return; }
  try { state.me = await api("/me", { anyPage: true }); } catch { state.me = null; }
  buildNav();
}

async function router() {
  const [path, qs] = (location.hash.slice(1) || "/").split("?");
  const params = new URLSearchParams(qs || "");
  const parts = path.split("/").filter(Boolean);
  state.page += 1;
  buildNav();
  document.getElementById("nav").classList.remove("open");
  document.getElementById("menuBtn").setAttribute("aria-expanded", "false");
  const routes = {
    "": pageHome, login: () => pageLogin(false), register: () => pageLogin(true), dashboard: pageDashboard, new: pageNew,
    case: () => pageCase(parts[1]), analysis: () => pageAnalysis(parts[1]), shared: () => pageShared(parts[1]), cases: pageCases, reports: pageReports,
    library: pageLibrary, services: () => pageServices(parts[1]), search: pageSearch, doc: () => pageDoc(parts[1], params), judgments: pageJudgments, judgment: () => pageJudgment(parts[1]),
    compare: pageCompare, alerts: pageAlerts, plans: pagePlans, help: () => pageHelp(parts[1]), settings: pageSettings, password: pagePassword, admin: () => pageAdmin(parts[1]),
  };
  if (mustChange() && !["password", "help", "shared"].includes(parts[0])) { location.hash = "#/password"; return; }
  const fn = routes[parts[0] || ""];
  if (!fn) { render(h("div", { class: "card empty" }, "الصفحة غير موجودة. ", h("a", { href: "#/" }, "العودة للرئيسية"))); return; }
  try { await fn(); } catch (e) { render(errorBox(e)); }
  const h1 = $app.querySelector("h1");
  document.title = (h1 && parts[0] ? h1.textContent + " · " : "") + "المستشار القانوني الذكي السعودي";
}

(async function init() {
  const fs = localStorage.getItem("sla_fs"); if (fs) document.documentElement.style.setProperty("--fs", fs + "px");
  try {
    [state.meta, state.domains] = await Promise.all([api("/meta"), api("/domains")]);
  } catch (e) { render(errorBox(e)); return; }
  if (state.meta.demo_documents > 0 && !state.meta.strict_sources) {
    const b = document.getElementById("demoBanner"); b.hidden = false;
    b.textContent = "تنبيه: تحتوي المكتبة حالياً على «بيانات تجريبية» لاختبار المنصة، وهي ليست نصوصاً نظامية رسمية.";
  }
  await loadMe();
  window.addEventListener("hashchange", router);
  router();
})();
