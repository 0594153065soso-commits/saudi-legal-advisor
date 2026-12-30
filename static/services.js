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

/* المراحل المنجزة تُحفظ في هذا المتصفح لخطوات القضية وحدها. إن تعذر الحفظ عملت المراحل بلا حفظ. */
function doneStore(key) {
  let done = [];
  try { const v = key && JSON.parse(localStorage.getItem("sla_steps:" + key)); if (Array.isArray(v)) done = v; } catch { /* قيمة تالفة أو تخزين ممنوع */ }
  return { has: (n) => done.includes(n), set: (n, on) => {
    done = on ? [...new Set([...done, n])] : done.filter((x) => x !== n);
    try { if (key) localStorage.setItem("sla_steps:" + key, JSON.stringify(done)); } catch { /* بلا حفظ */ }
  } };
}

/* مراحل قابلة للطي: أول مرحلة لم تنجز مفتوحة، وإنجاز مرحلة يطويها ويفتح التالية */
function stepsView(steps, key) {
  const stages = [], done = doneStore(key);
  for (const s of steps) {
    if (!stages.length || stages[stages.length - 1].name !== s.stage) stages.push({ name: s.stage, steps: [] });
    stages[stages.length - 1].steps.push(s);
  }
  const text = h("span", { role: "status", "aria-live": "polite" }), bar = h("progress", { max: stages.length, value: 0, "aria-label": "تقدمك في المراحل" });
  const count = () => { bar.value = stages.filter((g) => done.has(g.name)).length; text.textContent = `أنجزت ${bar.value} من ${stages.length} ${stages.length > 10 ? "مرحلة" : "مراحل"}`; };
  const next = stages.find((g) => !done.has(g.name));
  const boxes = stages.map((g, n) => {
    const box = h("details", { class: "stage" + (done.has(g.name) ? " done" : ""), open: g === next },
      h("summary", {}, h("strong", {}, g.name), " ", h("span", { class: "small muted" }, g.steps.length === 1 ? "خطوة واحدة" : g.steps.length === 2 ? "خطوتان" : `${g.steps.length} ${g.steps.length > 10 ? "خطوة" : "خطوات"}`)),
      h("ol", { class: "svc-steps", style: `--from:${g.steps[0].position - 1}` }, g.steps.map((s) => h("li", {}, s.text.split("\n").map((x, i) => (i ? h("div", {}, x) : x)), h("div", {}, sourceLink(s))))),
      h("label", { class: "stage-done no-print" }, h("input", { type: "checkbox", checked: done.has(g.name), onchange: (e) => {
        done.set(g.name, e.target.checked); box.classList.toggle("done", e.target.checked); count();
        if (!e.target.checked) return;
        box.open = false;
        const after = boxes.find((b, i) => i > n && !b.classList.contains("done"));
        if (after) after.open = true;
        (after || box).querySelector("summary").focus();
      } }), "أنهيت هذه المرحلة"));
    return box;
  });
  count();
  return h("div", {}, h("div", { class: "svc-progress" }, text, bar), boxes);
}
window.addEventListener("beforeprint", () => document.querySelectorAll("details.stage").forEach((d) => { d.open = true; }));

function datesView(s) {
  const f = s.freshness;
  return h("p", { class: "small svc-dates" }, s.sources.filter((x) => x.kind !== "gazette").map((x) => [x.kind === "guide" ? "الدليل الرسمي: " : "صفحة الخدمة: ", h("strong", {}, x.published || "بلا تاريخ معلن"), " · "]),
    "آخر تحقق منا: ", h("strong", {}, h("bdi", { dir: "ltr" }, f.last_verified_on || "لا يوجد")));
}

function serviceView(s, key) {
  const f = s.freshness, [cls, label] = CHECK_LABELS[f.state], it = s.items;
  const block = (title, items) => (items.length ? [h("h4", {}, title), itemList(items)] : null);
  return h("div", { class: "service" },
    h("p", {}, h("strong", {}, `خدمة «${s.title}»`), ` — ${s.authority}، ${s.platform} `, h("span", { class: "badge " + cls }, label)),
    f.message ? [h("div", { class: "notice warn", role: "alert" }, f.message), datesView(s)] : null,
    h("div", { class: "row" }, outLink(s.service_url, `افتح الخدمة في ${s.platform}`, "btn"), h("span", { class: "small muted" }, "الدخول بحسابك أنت. لا نطلب كلمة مرور ولا رمز تحقق، ولا نقدّم الطلب نيابة عنك.")),
    it.condition.length || it.document.length || it.know.length ? h("details", { open: true }, h("summary", {}, "جهّز قبل أن تبدأ"),
      block("الشروط", it.condition), block("المستندات", it.document), block("انتبه", it.know)) : null,
    it.step.length ? [h("h3", {}, "الخطوات من الدخول حتى الإرسال"), f.message ? null : datesView(s), stepsView(it.step, key && `${key}:${s.code}`)] : null,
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

/* ما لم نوثقه: الجهة ورابطها الرسمي والسبب، بلا خطوات */
function authoritiesView(list) {
  return list.length ? h("ul", { class: "small svc-authorities" }, list.map((a) => h("li", {}, a.title, ": ", outLink(a.url, a.authority), " ", h("span", { class: "badge warn" }, "غير موثق"), " ", h("span", { class: "muted" }, a.why)))) : null;
}

function resultView(r, key) {
  const law = r.points.length || r.court;
  return [
    h("div", { class: "notice" }, h("p", { class: "question", id: "svcr", tabindex: "-1" }, r.title), r.court ? h("p", {}, "الجهة: ", h("strong", {}, r.court)) : null),
    law ? h("section", { class: "section" }, h("h3", {}, "الإجراء النظامي"), h("p", { class: "small muted" }, "ما تقوله الأنظمة عن مسارك. افتح السند لترى نص المادة."),
      r.points.map((p) => h("div", { class: "point" }, h("p", {}, p.text, [...new Set(p.refs.map((x) => x.warning).filter(Boolean))].map((w) => [" ", h("span", { class: "badge warn" }, w)])), h("details", {}, h("summary", { class: "small" }, "السند النظامي"), p.refs.map(lawRef))))) : null,
    r.gaps.length ? h("div", { class: "notice warn" }, h("strong", {}, "ما لا نؤكده"), h("ul", {}, r.gaps.map((g) => h("li", {}, g)))) : null,
    r.service ? h("section", { class: "section" }, h("h3", {}, "طريقة التقديم الإلكتروني"), serviceView(r.service, key)) : null,
    authoritiesView(r.authorities),
    r.also.length ? h("p", { class: "small" }, "خدمات موثقة قد تحتاجها: ", r.also.map((s, n) => [n ? "، " : "", h("a", { href: `#/services/${s.code}` }, s.title)])) : null,
  ];
}

function questionView(nq, chosen, choose) {
  const groups = [];
  for (const o of nq.options) {
    if (!groups.length || groups[groups.length - 1].name !== (o.group || null)) groups.push({ name: o.group || null, options: [] });
    groups[groups.length - 1].options.push(o);
  }
  return h("div", {}, h("p", { class: "muted small" }, `سؤال ${nq.number} (بحد أقصى ${nq.max})`), h("h3", { class: "question", id: "svcq", tabindex: "-1" }, nq.question), h("p", { class: "why" }, "لماذا نسأل؟ ", nq.why),
    h("div", { class: "svc-options", role: "group", "aria-labelledby": "svcq" }, groups.map((g) => [g.name ? h("h4", {}, g.name) : null, g.options.map((o) =>
      h("button", { class: o.code === "unknown" ? "btn ghost" : "btn secondary", "aria-pressed": chosen === undefined ? null : String(o.code === chosen), onclick: () => choose(o.code) }, o.label))])));
}

/* يعرض السؤال التالي أو النتيجة. submit(answers, topic) يعيد حالة جديدة من الخادم.
   أثناء التغيير تبقى كل الإجابات (kept)، والخادم يستعمل منها ما يسأل عنه المسار الجديد. */
function procedureView(box, d, submit, { key = null, focus = false, edit = null } = {}) {
  const err = h("div", { "aria-live": "polite" });
  const show = (state, extra) => procedureView(box, state, submit, { key, focus: true, ...extra });
  const answer = async (k, code) => {
    box.querySelectorAll(".svc-options button").forEach((b) => { b.disabled = true; }); // ضغطة ثانية لا تسبق الأولى
    try { show(await submit({ ...d.kept, [k]: code }, d.topic)); } catch (ex) {
      box.querySelectorAll(".svc-options button").forEach((b) => { b.disabled = false; });
      err.replaceChildren(errorBox(ex));
    }
  };
  const nq = edit || d.question;
  box.replaceChildren(...[
    d.given.length && !edit ? h("details", { class: "svc-given", open: !!d.question }, h("summary", { class: "small" }, `إجاباتك (${d.given.length})`),
      h("ul", { class: "small" }, d.given.map((g) => h("li", {}, g.question, " — ", h("strong", {}, g.answer), " ",
        h("button", { class: "ref", "aria-label": `تغيير إجابة: ${g.question}`, onclick: () => show(d, { edit: g }) }, "تغيير"))))) : null,
    edit ? h("p", { class: "small muted" }, "غيّر هذه الإجابة وحدها. إجاباتك الأخرى محفوظة.") : null,
    nq ? questionView(nq, edit ? edit.code : undefined, (code) => answer(nq.key, code)) : null,
    edit ? h("button", { class: "btn ghost", onclick: () => show(d) }, "إلغاء التغيير") : null,
    d.result && !edit ? resultView(d.result, key) : null,
    d.message ? h("div", { class: "notice", id: "svcm", tabindex: "-1" }, d.message) : null,
    d.message ? authoritiesView(d.authorities) : null,
    d.topic !== "money_claim" && !edit ? h("button", { class: "btn ghost", onclick: () => startMoney(box, submit, key) }, "طلبي مبلغ مالي، ساعدني في تحديد المسار") : null,
    err].flat(Infinity).filter(Boolean));
  if (focus) (box.querySelector("#svcq") || box.querySelector("#svcr") || box.querySelector("#svcm"))?.focus();
}

async function startMoney(box, submit, key) {
  try { procedureView(box, await api("/services/ask", { body: { topic: "money_claim" } }), submit, { key, focus: true }); } catch (ex) { box.append(errorBox(ex)); }
}

function procedureCard(caseId) {
  const body = h("div", {}, loading());
  api(`/cases/${caseId}/procedure`).then((d) => procedureView(body, d, (answers, topic) => api(`/cases/${caseId}/procedure`, { method: "PUT", body: { answers, topic } }), { key: caseId }))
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
  const [list, missing] = await Promise.all([api("/services"), api("/services/undocumented")]);
  const ta = h("textarea", { id: "svc-text", maxlength: 8000, style: "min-height:90px", placeholder: "مثال: سلفت شخصاً 50 ألف ريال ولم يرجعها، كيف أطالبه؟" });
  const out = h("div", {}, h("p", { class: "muted" }, "ستظهر هنا الأسئلة ثم الخطوات."));
  const ask = async (text) => {
    const submit = (answers, topic) => api("/services/ask", { body: { text, answers, topic } });
    try { procedureView(out, await api("/services/ask", { body: { text } }), submit, { focus: true }); } catch (ex) { out.replaceChildren(errorBox(ex)); }
  };
  render(h("h1", {}, "دليل الخدمات والإجراءات"),
    h("p", { class: "muted" }, "اكتب ما تريد إنجازه، ونحدد لك الطريق وخطوات التقديم من الأدلة الرسمية. ما لم نوثقه نقول لك إننا لم نوثقه."),
    h("div", { class: "card" }, h("label", { for: "svc-text" }, "ماذا تريد أن تنجز؟"), ta,
      h("div", { class: "chips", style: "margin:10px 0" }, ["سلفت شخصاً مبلغاً ولم يرجعه", "عندي سند لأمر لم يُسدد", "لا أعرف كيف أرفع دعوى", "رفعوا علي دعوى", "ما نزل راتبي"].map((x) => h("button", { type: "button", class: "chip", onclick: () => { ta.value = x; ask(x); } }, x))),
      h("button", { class: "btn", onclick: () => (ta.value.trim() ? ask(ta.value) : toast("اكتب ما تريد إنجازه")) }, "أرشدني"),
      h("p", { class: "small muted" }, "لا نحفظ ما تكتبه هنا. لا تكتب رقم هوية أو حساب أو كلمة مرور أو رمز تحقق.")),
    h("div", { class: "card procedure", id: "svc-out" }, h("h2", {}, "طريقك"), out),
    h("h2", {}, "الخدمات الموثقة"),
    h("div", { class: "card" }, [...new Set(list.map((s) => s.group))].map((g) => [h("h3", {}, g), h("ul", { class: "clean" }, list.filter((s) => s.group === g).map((s) => h("li", {}, h("a", { href: `#/services/${s.code}` }, s.title), ` — ${s.authority}، ${s.platform} `,
      h("span", { class: "badge " + CHECK_LABELS[s.freshness.state][0] }, "آخر تحقق ", h("bdi", { dir: "ltr" }, s.freshness.last_verified_on || "—")))))])),
    h("h2", {}, "ما لم نوثقه بعد"),
    h("div", { class: "card" }, h("p", { class: "small muted" }, "لا نعرض خطوات لهذه الخدمات. ابدأ من موقع الجهة الرسمية."), authoritiesView(missing)));
}
