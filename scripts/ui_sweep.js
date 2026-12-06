// 前端巡检：在浏览器控制台粘贴运行。逐页打开、展开全部折叠项，检查 JS 报错、横向溢出、脏文本、重复 id。
(async () => {
  let posters = 0;
  const errs = [], out = [], sleep = (t) => new Promise((s) => setTimeout(s, t));
  addEventListener("error", (e) => errs.push(e.message));
  addEventListener("unhandledrejection", (e) => errs.push("rej " + e.reason));
  const get = async (u) => (await (await fetch(u)).json()).items;
  const samples = await get("/api/samples"), reps = await get("/api/reports?featured=true");
  const routes = ["#/", "#/audit", "#/pk", "#/eval", "#/me", "#/r/none", ...samples.map((s) => "#/a/" + s.id), ...reps.map((r) => "#/r/" + r.id)];
  samples.filter((s) => s.mode === "zhida").forEach((a) => { const b = samples.find((x) => x.mode === "plain" && x.question === a.question); if (b) routes.push("#/pk/" + a.id + "/" + b.id); });
  for (const r of routes) {
    const old = document.querySelector("#app").firstChild;
    location.hash = r; // 等新页面真正换上来再检查，避免查到上一页
    for (let i = 0; i < 80 && document.querySelector("#app").firstChild === old; i++) await sleep(100);
    await sleep(500);
    document.querySelectorAll(".claim>button,.foldbar:not(.static),.cmt>.linkbtn,summary").forEach((b) => b.click()); await sleep(80);
    const t = document.querySelector("#app").innerText, vw = document.documentElement.clientWidth, ids = [...document.querySelectorAll("[id]")].map((e) => e.id);
    const dirty = t.match(/\b(null|undefined|NaN)\b|\[object/g) || [], over = document.documentElement.scrollWidth > vw + 1, dup = ids.length - new Set(ids).size;
    const wide = over ? [...document.querySelectorAll("#app *")].filter((e) => e.getBoundingClientRect().right > vw + 1).slice(0, 3).map((e) => e.tagName + "." + (e.className.baseVal ?? e.className)) : [];
    if (dirty.length || over || dup) out.push({ r, dirty, wide, dup });
    const sb = document.querySelector(".sharebtn"); // 逐页生成海报
    if (sb) { sb.click(); for (let i = 0; i < 50 && !document.querySelector(".sheet img")?.naturalHeight; i++) await sleep(100); if (document.querySelector(".sheet img")?.naturalHeight > 1000) posters++; else out.push({ r, poster: "fail" }); }
  }
  location.hash = "#/"; await sleep(1500);
  const stray = document.querySelectorAll(".overlay").length; // 切页后不应残留弹层
  return { stray, width: innerWidth, pages: routes.length, posters, errs, problems: out };
})();
