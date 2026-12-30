/* فحص دليل الخدمات في متصفح حقيقي على خادم عامل، بعرض الجوال والحاسوب:
   node tests/browser/services.cjs http://127.0.0.1:8000
   لا يحتاج مكتبة أنظمة: يفحص الأسئلة والمراحل والتركيز، لا نتيجة المسار النظامي. */
const { chromium } = require("playwright");
const [base] = process.argv.slice(2);
const problems = [];
const ok = (cond, what) => { console.log(cond ? "✓" : "✗", what); if (!cond) problems.push(what); };

(async () => {
  const browser = await chromium.launch();
  for (const width of [320, 390, 1280]) {
    const ctx = await browser.newContext({ viewport: { width, height: 800 }, locale: "ar-SA", hasTouch: width < 700 });
    const page = await ctx.newPage(), say = (t) => `${t} بعرض ${width}`;
    page.on("pageerror", (e) => problems.push(`خطأ في الصفحة: ${e.message}`));
    page.on("console", (m) => { if (m.type() === "error") problems.push(m.text()); });
    const fits = async (what) => ok(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth) <= 1, say(`${what} بلا تمرير أفقي`));
    const focused = (id) => page.waitForFunction((x) => document.activeElement.id === x, id, { timeout: 5000 }).then(() => true, () => false);
    const pick = async (label) => { const old = await page.locator("#svcq").innerText(); await page.locator(".svc-options").getByRole("button", { name: label, exact: true }).click();
      await page.waitForFunction((x) => (document.querySelector("#svcq") || {}).innerText !== x, old); };
    const ask = async (text) => { await page.fill("#svc-text", text); await page.getByRole("button", { name: "أرشدني" }).click(); };

    await page.goto(`${base}/#/services`); await page.waitForSelector("#svc-text");
    await ask("أنا كفيل وصاحبي ما سدد القرض"); await page.waitForSelector("#svcq");
    ok((await page.locator("#svcq").innerText()).includes("لك أم عليك"), say("أول سؤال: لمن المبلغ"));
    await pick("عليّ: يُطلب مني السداد أو التنفيذ، أو أنا كفيل");
    await pick("طلب تنفيذ أو أمر من محكمة التنفيذ");
    await page.locator(".svc-options").getByRole("button", { name: "سددته أو سددت بعضه خارج المحكمة", exact: true }).click();
    ok(await focused("svcr") && await page.locator("#svc-out details.stage").count() > 1 && (await page.locator("#svc-out").innerText()).includes("إثبات السداد"), say("من عليه المبلغ يرى خدمته هو"));
    await fits("خطوات من عليه المبلغ");

    await ask("سلفت شخصاً 50 ألف ريال ولم يرجعها"); await page.waitForSelector("#svcq");
    await pick("لي: أريد أن يصلني"); ok(await focused("svcq"), say("التركيز ينتقل إلى السؤال التالي"));
    await fits("السؤال");
    await pick("شيك"); await pick("7 أشهر أو أقل");
    await page.locator(".svc-given li").nth(1).getByRole("button").click();
    ok(await page.locator(".svc-options button[aria-pressed=true]").innerText() === "شيك", say("تغيير الإجابة يبدأ من الاختيار السابق"));
    await page.getByRole("button", { name: "إلغاء التغيير" }).click();
    ok(await page.locator(".svc-given li").count() === 3, say("إلغاء التغيير لا يضيّع إجابة"));
    ok(await page.evaluate(() => [...document.querySelectorAll(".svc-options button, .svc-given button")].every((e) => e.getBoundingClientRect().height >= 43)), say("الأزرار تكفي للمس"));

    await ask("كيف اقدم رد على دعوى"); await page.waitForFunction(() => (document.querySelector("#svcq") || {}).innerText?.includes("دعوى جديدة"));
    ok(await page.locator("#svc-out details.stage").count() === 0, say("من يرد على دعوى يُسأل قبل أي خطوة"));
    await pick("الدعوى مرفوعة عليّ وأريد الرد أو المتابعة");
    await page.locator(".svc-options").getByRole("button", { name: "لم تُعقد الجلسة الأولى بعد", exact: true }).click();
    ok(await focused("svcr") && (await page.locator("#svc-out").innerText()).includes("مذكرة الدفاع الأولى"), say("المدعى عليه يرى مذكرة الدفاع لا رفع الدعوى"));

    await ask("وصلني إخطار مطالبة مالية"); await page.waitForFunction(() => (document.querySelector("#svcq") || {}).innerText?.includes("ينطبق عليك"));
    ok(await page.locator("#svc-out details.stage").count() === 0, say("خدمة طُلبت باسمها: سؤال قبل الخطوات"));
    await page.locator(".svc-options").getByRole("button", { name: "وصلني إخطار يطالبني أنا", exact: true }).click();
    ok(await focused("svcr") && !(await page.locator("#svc-out").innerText()).includes("أرسل إخطار") && (await page.locator("#svcr").innerText()).includes("منصة التسوية"), say("من وصله الإخطار لا يرى خطوات إرساله"));
    await fits("نتيجة الطرف الآخر");

    await ask("أبغى أجدد رخصة القيادة"); await page.waitForSelector("#svcm");
    ok(await page.locator("#svc-out details.stage").count() === 0 && (await page.locator("#svcm").innerText()).includes("لا نخمّن"), say("خدمة غير موثقة: لا خطوات"));
    ok(await page.locator("#svc-out .svc-authorities a[href^='https://www.absher.sa']").count() === 1, say("خدمة غير موثقة: رابط الجهة الرسمية"));
    ok(await page.getByRole("heading", { name: "ما لم نوثقه بعد" }).count() === 1, say("قائمة ما لم يوثق"));
    await fits("القائمة");

    await page.goto(`${base}/#/services/enforcement`); await page.waitForSelector("details.stage");
    const stages = page.locator("details.stage"), n = await stages.count();
    ok(n > 1 && await page.locator("details.stage[open]").count() === 1, say("المراحل مطوية إلا الأولى"));
    ok(/20\d\d/.test(await page.locator(".svc-dates").innerText()), say("تاريخ الدليل وآخر تحقق بجوار الخطوات"));
    await stages.nth(0).getByRole("checkbox").check();
    ok(await page.locator(".svc-progress progress").evaluate((e) => e.value) === 1 && !(await stages.nth(0).evaluate((e) => e.open)) && await stages.nth(1).evaluate((e) => e.open),
      say("إنجاز مرحلة يطويها ويفتح التالية ويزيد التقدم"));
    await fits("الخطوات");
    await ctx.close();
  }
  await browser.close();
  if (problems.length) { console.error(problems.join("\n")); process.exit(1); }
})().catch((e) => { console.error(e); process.exit(1); });
