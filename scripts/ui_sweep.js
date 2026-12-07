// 前端巡检：在浏览器控制台粘贴运行。逐页打开、展开全部折叠项、测试主站实景与前提分水岭交互，检查 JS 报错、横向溢出、脏文本、重复 id。
(async () => {
  let posters = 0, premChecks = 0, zhihuChecks = 0;
  const errs = [], out = [], sleep = (t) => new Promise((s) => setTimeout(s, t));
  addEventListener("error", (e) => errs.push(e.message));
  addEventListener("unhandledrejection", (e) => errs.push("rej " + e.reason));
  const get = async (u) => (await (await fetch(u)).json()).items || [];
  const samples = await get("/api/samples"), reps = await get("/api/reports?featured=true");
  const routes = ["#/", "#/zhihu", "#/audit", "#/pk", "#/eval", "#/me", "#/r/none", ...samples.map((s) => "#/a/" + s.id), ...reps.map((r) => "#/r/" + r.id)];
  if (reps[0]) routes.push("#/zhihu/r/" + reps[0].id);
  samples.filter((s) => s.mode === "zhida").forEach((a) => { const b = samples.find((x) => x.mode === "plain" && x.question === a.question); if (b) routes.push("#/pk/" + a.id + "/" + b.id); });
  for (const r of routes) {
    const old = document.querySelector("#app").firstChild;
    location.hash = r; // 等新页面真正换上来再检查，避免查到上一页或加载占位
    for (let i = 0; i < 80 && document.querySelector("#app").firstChild === old; i++) await sleep(100);
    for (let i = 0; i < 80 && /^\s*(正在)?(加载|装载|连接)/.test(document.querySelector("#app").innerText || ""); i++) await sleep(100);
    await sleep(350);
    document.querySelectorAll(".claim>button,.foldbar:not(.static),.cmt>.linkbtn,summary").forEach((b) => b.click()); await sleep(80);
    // 前提分水岭 0ms 切换巡检
    const pBtns = [...document.querySelectorAll(".premise-box .pill-btn")];
    if (pBtns.length >= 2) { pBtns[1].click(); await sleep(50); pBtns[0].click(); await sleep(50); premChecks++; }
    // 主站实景核心交互巡检（信任层开关 + 编辑器视角 + 采纳改写）
    if (r === "#/zhihu") {
      const sw = document.querySelector(".lens-toggle");
      if (sw) { sw.click(); await sleep(80); sw.click(); await sleep(80); zhihuChecks++; }
      const edBtn = document.querySelectorAll(".seg-toggle button")[1];
      if (edBtn) {
        edBtn.click(); await sleep(120);
        const adopt = document.querySelector(".ed-card-head button");
        if (adopt) { adopt.click(); await sleep(80); }
        zhihuChecks++;
        const rdBtn = document.querySelectorAll(".seg-toggle button")[0];
        if (rdBtn) { rdBtn.click(); await sleep(80); }
      }
    }
    const t = document.querySelector("#app").innerText, vw = document.documentElement.clientWidth, ids = [...document.querySelectorAll("[id]")].map((e) => e.id);
    const dirty = t.match(/\b(null|undefined|NaN)\b|\[object/g) || [], over = document.documentElement.scrollWidth > vw + 1, dup = ids.length - new Set(ids).size;
    const wide = over ? [...document.querySelectorAll("#app *")].filter((e) => e.getBoundingClientRect().right > vw + 1).slice(0, 3).map((e) => e.tagName + "." + (e.className.baseVal ?? e.className)) : [];
    if (dirty.length || over || dup) out.push({ r, dirty, wide, dup });
    const sb = document.querySelector(".sharebtn"); // 逐页生成海报
    if (sb) { sb.click(); for (let i = 0; i < 50 && !document.querySelector(".sheet img")?.naturalHeight; i++) await sleep(100); if (document.querySelector(".sheet img")?.naturalHeight > 1000) posters++; else out.push({ r, poster: "fail" }); }
  }
  location.hash = "#/"; await sleep(800);
  const stray = document.querySelectorAll(".overlay,.sel-pop").length; // 切页后不应残留弹层
  return { stray, width: innerWidth, pages: routes.length, posters, premChecks, zhihuChecks, errs, problems: out };
})();
