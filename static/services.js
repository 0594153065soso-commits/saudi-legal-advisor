/* دليل الخدمات والإجراءات: بطاقة مستقلة لا تختلط بالتحليل القانوني. يعتمد على أدوات app.js (h, api, render…). */
"use strict";

const CHECK_LABELS = { current: ["ok", "تحقق حديث"], stale: ["warn", "يحتاج تحققاً جديداً"], changed: ["bad", "تغيّرت لدى الجهة"], unreachable: ["warn", "تعذر التحقق"] };
const outLink = (url, label, cls) => h("a", { href: url, target: "_blank", rel: "noopener noreferrer", class: cls || null }, label);

function sourceLink(item) {
  return outLink(item.source_url, item.page ? `المصدر: الدليل الرسمي، صفحة ${item.page}` : item.source_key === "page" ? "المصدر: صفحة الخدمة" : "المصدر: " + item.source_title, "ref");
}

function itemList(items) {
  return h("ul", {}, items.map((i) => h("li", {}, i.text, " ", sourceLink(i))));
}

function stepsView(steps) {
  const stages = [];
  for (const s of steps) {
    if (!stages.length || stages[stages.length - 1].name !== s.stage) stages.push({ name: s.stage, steps: [] });
    stages[stages.length - 1].steps.push(s);
  }
  return stages.map((g) => h("div", { class: "stage" }, h("h4", {}, g.name),
    h("ol", { class: "svc-steps", style: `--from:${g.steps[0].position - 1}` }, g.steps.map((s) => h("li", {}, s.text.split("\n").map((x, n) => (n ? h("div", {}, x) : x)), h("div", {}, sourceLink(s)))))));
}

function serviceView(s) {
  const f = s.freshness, [cls, label] = CHECK_LABELS[f.state], it = s.items;
  const steps = !it.step.length ? null : f.current ? stepsView(it.step)
    : h("details", { class: "old-steps" }, h("summary", {}, `عرض الخطوات كما كانت في ${f.last_verified_on}، وقد لا تطابق الحالية`), stepsView(it.step));
  const block = (title, items) => (items.length ? [h("h4", {}, title), itemList(items)] : null);
  return h("div", { class: "service" },
    h("p", {}, h("strong", {}, `خدمة «${s.title}»`), ` — ${s.authority}، ${s.platform} `, h("span", { class: "badge " + cls }, label)),
    h("p", { class: "small muted" }, "آخر تحقق من معلومات الخدمة: ", h("strong", { dir: "ltr" }, f.last_verified_on || "لا يوجد")),
    f.message ? h("div", { class: "notice warn", role: "alert" }, f.message) : null,
    h("div", { class: "row" }, outLink(s.service_url, "افتح الخدمة في ناجز", "btn"), h("span", { class: "small muted" }, "الدخول بحسابك أنت. لا نطلب كلمة مرور ولا رمز تحقق، ولا نقدّم الطلب نيابة عنك.")),
    it.condition.length || it.document.length || it.know.length ? h("details", { open: f.current }, h("summary", {}, "جهّز قبل أن تبدأ"),
      block("الشروط", it.condition), block("المستندات", it.document), block("انتبه", it.know)) : null,
    steps ? [h("h3", {}, "الخطوات من الدخول حتى الإرسال"), steps] : null,
    it.after.length ? [h("h3", {}, "بعد التقديم والمتابعة"), itemList(it.after)] : null,
    it.fee.length || it.duration.length ? h("dl", { class: "kv" },
      it.fee.map((i) => [h("dt", {}, "رسوم الخدمة الإلكترونية"), h("dd", {}, i.text, " ", sourceLink(i))]),
      it.duration.map((i) => [h("dt", {}, "مدة تنفيذ الخدمة"), h("dd", {}, i.text, " ", sourceLink(i))]),
      it.channel.length ? [h("dt", {}, "قنوات التقديم"), h("dd", {}, it.channel.map((i) => i.text).join("، "))] : null) : null,
    s.notes.length ? h("ul", { class: "small muted" }, s.notes.map((n) => h("li", {}, n))) : null,
    h("details", {}, h("summary", {}, "المصادر الرسمية وتواريخها"), h("ul", { class: "small" }, s.sources.map((x) => h("li", {}, outLink(x.url, x.title),
      ` — ${x.published || ""}، أُخذ في ${x.captured_on} (${x.method})`)))));
}

function lawRef(r) {
  return h("div", { class: "cite" }, h("div", { class: "small" }, r.document_id ? h("a", { href: `#/doc/${r.document_id}?article=${r.article_id}` }, `${r.title} — ${r.label}`) : outLink(r.url, `${r.title}`),
    r.warning ? [" ", h("span", { class: "badge warn" }, r.warning)] : null), h("blockquote", { class: "small" }, r.quote));
}

function resultView(r) {
  const law = r.points.length || r.court;
  return [
    h("div", { class: "notice" }, h("p", { class: "question" }, r.title), r.court ? h("p", {}, "الجهة: ", h("strong", {}, r.court)) : null),
    law ? h("section", { class: "section" }, h("h3", {}, "الإجراء النظامي"), h("p", { class: "small muted" }, "ما تقوله الأنظمة عن مسارك. افتح السند لترى نص المادة."),
      r.points.map((p) => h("div", { class: "point" }, h("p", {}, p.text, [...new Set(p.refs.map((x) => x.warning).filter(Boolean))].map((w) => [" ", h("span", { class: "badge warn" }, w)])), h("details", {}, h("summary", { class: "small" }, "السند النظامي"), p.refs.map(lawRef))))) : null,
    r.gaps.length ? h("div", { class: "notice warn" }, h("strong", {}, "ما لا نؤكده"), h("ul", {}, r.gaps.map((g) => h("li", {}, g)))) : null,
    r.service ? h("section", { class: "section" }, h("h3", {}, "طريقة التقديم الإلكتروني"), serviceView(r.service)) : null,
  ];
}

/* يعرض السؤال التالي أو النتيجة. submit(answers) يعيد حالة جديدة من الخادم. */
function procedureView(box, d, submit) {
  const err = h("div");
  const go = async (answers) => {
    try { procedureView(box, await submit(answers), submit); } catch (ex) { err.replaceChildren(errorBox(ex)); }
  };
  const back = d.given.length ? h("details", { open: !!d.question }, h("summary", { class: "small" }, `إجاباتك (${d.given.length})`),
    h("ul", { class: "small" }, d.given.map((g, i) => h("li", {}, g.question, " — ", h("strong", {}, g.answer), " ",
      h("button", { class: "ref", onclick: () => go(Object.fromEntries(d.given.slice(0, i).map((x) => [x.key, d.answers[x.key]]))) }, "تغيير"))))) : null;
  const nq = d.question;
  box.replaceChildren(
    back,
    nq ? h("div", {}, h("p", { class: "muted small" }, `سؤال ${nq.number} (بحد أقصى ${nq.max})`), h("p", { class: "question", id: "svcq" }, nq.question), h("p", { class: "why" }, "لماذا نسأل؟ ", nq.why),
      h("div", { class: "svc-options", role: "group", "aria-labelledby": "svcq" }, nq.options.map((o) =>
        h("button", { class: o.code === "unknown" ? "btn ghost" : "btn secondary", onclick: () => go({ ...d.answers, [nq.key]: o.code }) }, o.label)))) : null,
    d.result ? resultView(d.result) : null,
    d.message ? h("div", { class: "notice" }, d.message) : null,
    d.topic !== "money_claim" ? h("button", { class: "btn ghost", onclick: () => startMoney(box, submit) }, "طلبي مبلغ مالي، ساعدني في تحديد المسار") : null,
    err);
}

async function startMoney(box, submit) {
  try { procedureView(box, await api("/services/ask", { body: { topic: "money_claim" } }), submit); } catch (ex) { box.append(errorBox(ex)); }
}

function procedureCard(caseId) {
  const body = h("div", {}, loading());
  api(`/cases/${caseId}/procedure`).then((d) => procedureView(body, d, (answers) => api(`/cases/${caseId}/procedure`, { method: "PUT", body: { answers } })))
    .catch((e) => body.replaceChildren(errorBox(e)));
  return h("div", { class: "card procedure" }, h("h2", {}, "كيف أقدّم؟ خطوات الإجراء"),
    h("p", { class: "muted small" }, "هذه البطاقة منفصلة عن التحليل القانوني: تبيّن أين تقدّم وكيف، من أدلة الجهات الرسمية."), body);
}

async function pageServices(code) {
  render(loading());
  if (code) {
    // الموظف يرى الخطوات القديمة ولو تغيّرت الخدمة، ليقارنها بالصفحة الرسمية
    const s = await api(`${can("sources.manage") ? "/admin" : ""}/services/${encodeURIComponent(code)}`);
    const note = h("input", { type: "text", id: "chk-note", maxlength: 300, placeholder: "ماذا وجدت في صفحة الخدمة؟" });
    const mark = (status) => async () => {
      try { await api(`/admin/services/${s.code}/check`, { body: { status, note: note.value } }); toast("سُجلت نتيجة التحقق"); pageServices(code); } catch (ex) { toast(ex.message); }
    };
    render(h("p", { class: "muted small" }, h("a", { href: "#/services" }, "دليل الخدمات"), " / ", s.title), h("h1", {}, s.title), itemList(s.items.about), h("div", { class: "card" }, serviceView(s)),
      can("sources.manage") ? h("div", { class: "card no-print" }, h("h3", {}, "تسجيل تحقق جديد"), h("p", { class: "small muted" }, "افتح صفحة الخدمة الرسمية وقارنها بالخطوات أعلاه، ثم سجّل النتيجة بتاريخ اليوم."),
        h("label", { for: "chk-note" }, "ملاحظة التحقق"), note, h("div", { class: "row", style: "margin-top:10px" }, h("button", { class: "btn", onclick: mark("verified") }, "مطابقة"),
          h("button", { class: "btn ghost", onclick: mark("changed") }, "تغيّرت"), h("button", { class: "btn ghost", onclick: mark("unreachable") }, "تعذر التحقق"))) : null);
    return;
  }
  const list = await api("/services");
  const ta = h("textarea", { id: "svc-text", maxlength: 8000, style: "min-height:90px", placeholder: "مثال: سلفت شخصاً 50 ألف ريال ولم يرجعها، كيف أطالبه؟" });
  const out = h("div", {}, h("p", { class: "muted" }, "ستظهر هنا الأسئلة ثم الخطوات."));
  const ask = async (text) => {
    const submit = (answers) => api("/services/ask", { body: { text, answers, topic: "money_claim" } });
    try { procedureView(out, await api("/services/ask", { body: { text } }), submit); } catch (ex) { out.replaceChildren(errorBox(ex)); }
  };
  render(h("h1", {}, "دليل الخدمات والإجراءات"),
    h("p", { class: "muted" }, "اكتب ما تريد إنجازه، ونحدد لك الطريق وخطوات التقديم من الأدلة الرسمية. ما لم نوثقه نقول لك إننا لم نوثقه."),
    h("div", { class: "card" }, h("label", { for: "svc-text" }, "ماذا تريد أن تنجز؟"), ta,
      h("div", { class: "chips", style: "margin:10px 0" }, ["سلفت شخصاً مبلغاً ولم يرجعه", "عندي سند لأمر لم يُسدد", "لا أعرف كيف أرفع دعوى"].map((x) => h("button", { type: "button", class: "chip", onclick: () => { ta.value = x; ask(x); } }, x))),
      h("button", { class: "btn", onclick: () => (ta.value.trim() ? ask(ta.value) : toast("اكتب ما تريد إنجازه")) }, "أرشدني"),
      h("p", { class: "small muted" }, "لا نحفظ ما تكتبه هنا. لا تكتب رقم هوية أو حساب أو كلمة مرور أو رمز تحقق.")),
    h("div", { class: "card procedure", id: "svc-out" }, h("h2", {}, "طريقك"), out),
    h("h2", {}, "الخدمات الموثقة"),
    h("ul", { class: "clean card" }, list.map((s) => h("li", {}, h("a", { href: `#/services/${s.code}` }, s.title), ` — ${s.authority}، ${s.platform} `,
      h("span", { class: "badge " + CHECK_LABELS[s.freshness.state][0] }, "آخر تحقق ", h("bdi", { dir: "ltr" }, s.freshness.last_verified_on || "—"))))));
}
