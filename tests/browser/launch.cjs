/* فحص الواجهة في متصفح حقيقي على خادم عامل:
   ADMIN_EMAIL=… ADMIN_PASSWORD=… node tests/browser/launch.cjs http://127.0.0.1:8000 [مجلد الصور]
   يفشل عند أي خطأ في المتصفح، أو صفحة أعرض من الشاشة، أو خطوة لم تتم. */
const { chromium } = require("playwright");
const [base, shots] = process.argv.slice(2);
const problems = [];
const ok = (cond, what) => { console.log(cond ? "✓" : "✗", what); if (!cond) problems.push(what); };

(async () => {
  const browser = await chromium.launch();
  const session = async (width) => {
    const ctx = await browser.newContext({ viewport: { width, height: 850 }, locale: "ar-SA" });
    const page = await ctx.newPage();
    page.expected = 0; // ردود خطأ نطلبها عمداً
    page.on("pageerror", (e) => problems.push(`خطأ في الصفحة ${page.url()}: ${e.message}`));
    page.on("console", (m) => { if (m.type() === "error" && !(page.expected && /status of 4/.test(m.text()))) problems.push(`${page.url()}: ${m.text()}`); });
    page.on("dialog", (d) => d.accept());
    page.go = async (hash) => { await page.goto(`${base}/#${hash}`); await page.waitForFunction(() => document.querySelector("#app h1, #app .notice, #app .card") && !document.querySelector("#app .spinner")); };
    page.has = (text) => page.locator("#app", { hasText: text }).first().waitFor({ timeout: 8000 }).then(() => true, () => false);
    page.fits = async (name) => {
      const extra = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      ok(extra <= 1, `${name} بعرض ${width} بلا تمرير أفقي${extra > 1 ? ` (زيادة ${extra})` : ""}`);
      if (shots) await page.screenshot({ path: `${shots}/${name.replace(/[^\p{L}\d]+/gu, "-")}-${width}.png` });
    };
    return page;
  };
  const register = async (page, email) => {
    await page.go("/register");
    await page.fill("#name", "زائر الفحص"); await page.fill("#email", email); await page.fill("#pw", "Passw0rd1234"); await page.check("#terms");
    await page.click("form button.btn"); await page.waitForURL(/dashboard/);
  };
  const stamp = Date.now();

  for (const width of [390, 1280]) {
    const page = await session(width), email = `check${stamp}w${width}@example.com`;
    for (const [hash, name] of [["/", "الرئيسية"], ["/library", "المكتبة"], ["/plans", "الاشتراكات"], ["/help", "المساعدة"], ["/help/terms", "الشروط"], ["/help/privacy", "الخصوصية"],
      ["/help/contact", "تواصل"], ["/help/glossary", "المصطلحات"], ["/help/sources", "المصادر"], ["/judgments", "الأحكام"], ["/search", "البحث"], ["/login", "الدخول"], ["/register", "التسجيل"]]) {
      await page.go(hash); await page.fits(name);
    }
    await page.go("/library"); await page.fill("#app input[type=search]", "العمل"); ok(await page.has("عدد الوثائق"), "البحث باسم النظام");
    await page.go("/search"); await page.fill("#sq", "فصلوني من الشغل بدون سبب"); await page.click("form button.btn");
    ok(await page.locator(".cite").first().waitFor().then(() => true, () => false), "البحث يعرض مواد"); await page.fits("نتائج البحث");
    await page.locator(".cite a").first().click(); await page.waitForURL(/#\/doc\//); await page.locator(".article.target").waitFor(); await page.fits("الوثيقة");

    await register(page, email); await page.fits("لوحة المستخدم");
    // رد بطيء من صفحة سابقة لا يرسمها فوق الصفحة الحالية
    await page.route("**/api/reports", async (r) => { await new Promise((d) => setTimeout(d, 700)); await r.continue().catch(() => {}); });
    await page.goto(`${base}/#/reports`); await page.go("/new"); await page.waitForTimeout(1000); ok(await page.locator("#desc").count() === 1, "رد متأخر لا يستبدل الصفحة الحالية"); await page.unroute("**/api/reports");
    await page.fill("#desc", "الشركة فصلتني بدون سبب بعد اربع سنوات وما صرفوا راتبي الاخير ولا مكافاة نهاية الخدمة"); await page.fits("قضية جديدة");
    await page.click("button.btn.big"); await page.waitForURL(/#\/case\//); await page.locator(".question").first().waitFor();
    const role = page.locator("[role=group] button").first();
    if (await role.count()) { await role.click(); await page.locator("#ans").waitFor(); ok(true, "اختيار الصفة يفتح السؤال التالي بلا إعادة تحميل"); }
    await page.getByText("تخطَّ كل الأسئلة").click(); await page.has("اكتملت الأسئلة"); await page.fits("القضية");
    await page.getByRole("button", { name: "حلّل مشكلتي" }).click(); await page.waitForURL(/#\/analysis\//); ok(await page.has("النصوص النظامية"), "التحليل يعرض النصوص النظامية"); await page.fits("التقرير");
    const analysis = page.url();

    // المشاركة ثم إلغاؤها
    const shared = page.waitForResponse((r) => /\/share$/.test(r.url()) && r.request().method() === "POST");
    await page.getByRole("button", { name: "مشاركة آمنة" }).click(); const token = (await (await shared).json()).token;
    const guest = await session(width); await guest.go(`/shared/${token}`);
    ok(await guest.has("للقراءة فقط") && await guest.has("النصوص النظامية"), "التقرير المشترك يفتح للزائر");
    ok(!(await guest.locator("#app").innerText()).includes("اربع سنوات"), "التقرير المشترك بلا وقائع صاحبه"); await guest.fits("التقرير المشترك");
    await page.goto(analysis); await page.getByRole("button", { name: "إلغاء روابط المشاركة" }).click(); await page.locator("#toast", { hasText: "أُلغيت" }).waitFor();
    guest.expected = 1; await guest.reload(); ok(await guest.has("غير صالح أو منتهي"), "الرابط الملغى لا يفتح"); await guest.context().close();

    // كلمة المرور والجلسات والحذف
    await page.go("/settings"); await page.fits("الحساب"); page.expected = 1;
    await page.fill("#pwCur", "wrong-pass-1"); await page.fill("#pwNew", "NewPassw0rd99"); await page.fill("#pwAgain", "NewPassw0rd99"); await page.getByRole("button", { name: "تغيير كلمة المرور" }).click();
    ok(await page.has("كلمة المرور الحالية غير صحيحة") && /settings/.test(page.url()), "كلمة حالية خاطئة: رسالة واضحة والجلسة باقية"); page.expected = 0;
    await page.fill("#pwCur", "Passw0rd1234"); await page.getByRole("button", { name: "تغيير كلمة المرور" }).click(); await page.locator("#toast", { hasText: "تغيّرت كلمة المرور" }).waitFor(); ok(true, "تغيير كلمة المرور");

    // كلمة مؤقتة من المدير تفرض التغيير
    if (process.env.ADMIN_EMAIL) {
      const admin = await session(width); await admin.go("/login"); await admin.fill("#email", process.env.ADMIN_EMAIL); await admin.fill("#pw", process.env.ADMIN_PASSWORD);
      await admin.click("form button.btn"); await admin.waitForURL(/admin|settings/); await admin.go("/admin"); await admin.has("مواد مفهرسة"); await admin.fits("الإدارة");
      await admin.go("/admin/users"); const row = admin.locator("tr", { hasText: email }); await row.getByRole("button", { name: "كلمة مؤقتة" }).click();
      const temp = await row.locator("code").innerText(); await admin.fits("المستخدمون"); await admin.context().close();
      const back = await session(width); await back.go("/login"); await back.fill("#email", email); await back.fill("#pw", temp); await back.click("form button.btn"); await back.waitForURL(/password/);
      back.expected = 1; await back.goto(`${base}/#/cases`); await back.waitForURL(/password/); ok(true, "الكلمة المؤقتة تلزم صاحبها بتغييرها"); await back.fits("تغيير الكلمة");
      await back.fill("#pwCur", temp); await back.fill("#pwNew", "FinalPass123"); await back.fill("#pwAgain", "FinalPass123"); await back.getByRole("button", { name: "تغيير كلمة المرور" }).click(); await back.waitForURL(/dashboard/);
      await back.go("/settings"); await back.locator("summary", { hasText: "حذف حسابي" }).click(); await back.fill("#delPw", "FinalPass123"); await back.getByRole("button", { name: "احذف حسابي نهائياً" }).click();
      await back.locator("#toast", { hasText: "حُذف الحساب" }).waitFor(); ok(true, "حذف الحساب بكلمة المرور"); await back.context().close();
    }
    await page.context().close();
  }
  await browser.close();
  if (problems.length) { console.log("\nمشكلات:\n" + [...new Set(problems)].join("\n")); process.exit(1); }
  console.log("\nالواجهة سليمة على الجوال والحاسوب");
})().catch((e) => { console.error([...new Set(problems)].join("\n"), "\n", e.message); process.exit(1); });
