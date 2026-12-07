// 原生 SVG 可视化：零依赖、支持双主题与点击联动。文本一律用 textContent，防 XSS。
const NS = "http://www.w3.org/2000/svg";
function s(tag, attrs = {}, ...kids) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined) el.setAttribute(k, v);
  }
  for (const k of kids.flat()) if (k !== null && k !== undefined && k !== false) el.append(k.nodeType ? k : document.createTextNode(String(k)));
  return el;
}
const tip = (t) => s("title", {}, t);

export const ROLE_ORDER = ["practitioner", "scholar", "media", "layperson", "marketing"];
export const ROLE_NAME = { practitioner: "从业者", scholar: "研究者", media: "媒体", layperson: "旁观者", marketing: "营销号" };
export const ROLE_COLOR = { practitioner: "#0b8a62", scholar: "#0a62f0", media: "#28416b", layperson: "#737d90", marketing: "#c8321f" };
export const TIER = {
  4: { code: "T4", name: "官方 / 学术" }, 3: { code: "T3", name: "主流媒体" },
  2: { code: "T2", name: "一般站点" }, 1: { code: "T1", name: "自媒体 / 社区" },
};

const narrow = () => window.innerWidth < 560;

/** 立场 × 作者身份 矩阵：每个立场一根 100% 堆叠条，支持点击立场行联动筛选/高亮。 */
export function roleMatrix(stances, onPick) {
  const rows = stances.map((st) => {
    const c = st.roles || {}, n = ROLE_ORDER.reduce((a, k) => a + (c[k] || 0), 0);
    return { id: st.id, label: st.label, c, n };
  }).filter((r) => r.n > 0);
  if (!rows.length) return { svg: null, insight: "" };
  const all = {}; ROLE_ORDER.forEach((k) => (all[k] = rows.reduce((a, r) => a + (r.c[k] || 0), 0)));
  rows.push({ id: "", label: "全部来源", c: all, n: ROLE_ORDER.reduce((a, k) => a + all[k], 0), total: true });
  const W = narrow() ? 350 : 720, L = narrow() ? 96 : 156, R = narrow() ? 4 : 20, cut = narrow() ? 6 : 10, bw = W - L - R, rh = 44, top = 8, H = top + rows.length * rh + 6;
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, class: "viz", role: "img", "aria-label": "立场与作者身份分布矩阵" });
  rows.forEach((r, i) => {
    const y = top + i * rh;
    const lab = r.label.length > cut ? r.label.slice(0, cut - 1) + "…" : r.label;
    const gAttrs = onPick ? {
      class: "viz-row", "data-stance": r.id, tabindex: "0", role: "button",
      "aria-label": r.total ? "显示全部立场" : `筛选立场：${r.label}`,
      onclick: () => onPick(r.id),
      onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onPick(r.id); } },
    } : {};
    const g = s("g", gAttrs);
    if (onPick) g.append(s("rect", { x: 2, y: y + 1, width: W - 4, height: rh - 6, rx: 6, class: "viz-hit" }));
    g.append(s("text", { x: L - 10, y: y + 23, "text-anchor": "end", class: r.total ? "vl b" : "vl" }, lab, tip(r.label)));
    let x = L;
    ROLE_ORDER.forEach((k) => {
      const v = r.c[k] || 0; if (!v) return;
      const w = bw * v / r.n, pct = Math.round(100 * v / r.n);
      g.append(s("rect", { x, y: y + 6, width: Math.max(w - 1.5, 1), height: 28, fill: ROLE_COLOR[k], rx: 3 }, tip(`${r.label}：${ROLE_NAME[k]} ${v} 次（${pct}%）`)));
      if (w > 34) g.append(s("text", { x: x + w / 2 - 0.75, y: y + 25, "text-anchor": "middle", class: "vt" }, pct + "%"));
      x += w;
    });
    svg.append(g);
  });
  const share = (r, ks) => ks.reduce((a, k) => a + (r.c[k] || 0), 0) / r.n;
  const body = rows.filter((r) => !r.total && r.n >= 3);
  let insight = "";
  if (body.length >= 2) {
    const weak = [...body].sort((a, b) => share(b, ["layperson", "marketing"]) - share(a, ["layperson", "marketing"]))[0];
    const pro = [...body].sort((a, b) => share(b, ["practitioner", "scholar"]) - share(a, ["practitioner", "scholar"]))[0];
    const w = Math.round(100 * share(weak, ["layperson", "marketing"])), p = Math.round(100 * share(pro, ["practitioner", "scholar"]));
    insight = `「${weak.label}」的发声者中旁观者与营销号合计 ${w}%；「${pro.label}」的发声者中从业者与研究者合计 ${p}%。`;
  }
  const legend = ROLE_ORDER.filter((k) => all[k]).map((k) => ({ k, name: ROLE_NAME[k], color: ROLE_COLOR[k], n: all[k] }));
  return { svg, insight, legend };
}

/** 观点时间漂移轴：社区说法年份 vs 最新权威证据年份；点击任意一条直接定位并展开原文抽屉。 */
export function driftAxis(items, onPick) {
  const ok = items.filter((d) => d.evYear && d.years.length);
  if (!ok.length) return null;
  const ys = ok.flatMap((d) => d.years.concat([d.evYear])).filter(Boolean);
  let lo = Math.min(...ys), hi = Math.max(...ys);
  if (hi - lo < 3) lo = hi - 3;
  lo -= 1; hi += 1;
  const small = narrow(), W = small ? 350 : 720, L = small ? 16 : 30, R = small ? 16 : 30, rowH = 108, maxc = small ? 21 : 44, H = ok.length * rowH + 14;
  const X = (y) => L + (W - L - R) * (y - lo) / (hi - lo);
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, class: "viz", role: "img", "aria-label": "观点时间漂移轴" });
  ok.forEach((d, i) => {
    const y0 = 10 + i * rowH, ay = y0 + 68;
    const ex = X(d.evYear);
    const clickable = onPick && d.claimId;
    const g = s("g", clickable ? {
      class: "viz-row", tabindex: "0", role: "button",
      "aria-label": `点击核对已过时论断：${d.text}`,
      onclick: () => onPick(d.claimId),
      onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onPick(d.claimId); } },
    } : {});
    if (clickable) g.append(s("rect", { x: 4, y: y0 - 4, width: W - 8, height: rowH - 8, rx: 8, class: "viz-hit" }));
    g.append(s("text", { x: L, y: y0 + 16, class: "vl b" }, d.text.length > maxc ? d.text.slice(0, maxc) + "…" : d.text, tip(d.text)));
    if (clickable && !small) g.append(s("text", { x: W - R, y: y0 + 16, "text-anchor": "end", class: "vt link" }, "点击核对原文 →"));
    const cmin = Math.min(...d.years), cmax = Math.max(...d.years);
    g.append(s("rect", { x: X(cmin) - 8, y: ay - 22, width: Math.max(X(cmax) - X(cmin), 0) + 16, height: 44, rx: 6, fill: "var(--bad)", opacity: ".11" }));
    g.append(s("line", { x1: L, x2: W - R, y1: ay, y2: ay, stroke: "var(--ink2)", "stroke-width": 1.5, opacity: ".6" }));
    const step = Math.max(1, Math.ceil(36 * (hi - lo) / (W - L - R)));
    for (let y = Math.ceil(lo); y <= Math.floor(hi); y += step) {
      g.append(s("line", { x1: X(y), x2: X(y), y1: ay - 4, y2: ay + 4, stroke: "var(--ink2)", opacity: ".6" }),
        s("text", { x: X(y), y: ay + 20, "text-anchor": "middle", class: "vt dark" }, y));
    }
    const cnt = {}; d.years.forEach((y) => (cnt[y] = (cnt[y] || 0) + 1));
    Object.entries(cnt).forEach(([y, n]) => {
      for (let k = 0; k < Math.min(n, 4); k++) g.append(s("circle", { cx: X(+y), cy: ay - 12 - k * 11, r: 4.5, fill: "var(--bad)" }, tip(`知乎来源 ${y} 年 ×${n}`)));
    });
    g.append(s("line", { x1: ex, x2: ex, y1: y0 + 28, y2: ay + 6, stroke: "var(--bad)", "stroke-width": 2, "stroke-dasharray": "5 4" }),
      s("path", { d: `M${ex} ${ay - 8} l8 8 l-8 8 l-8 -8 z`, fill: "var(--ok)" }, tip(`引用的证据：${d.evTitle || ""}（${d.evYear} 年）`)),
      s("text", { x: ex, y: y0 + 40, "text-anchor": ex > W - 140 ? "end" : "start", dx: ex > W - 140 ? -6 : 6, class: "vt red" }, "过时节点 · 证据 " + d.evYear + " 年"));
    svg.append(g);
  });
  return svg;
}
