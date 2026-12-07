// 无构建依赖的单页应用。所有动态文本一律经 textContent / createTextNode 写入，防 XSS。
import { roleMatrix, driftAxis, ROLE_ORDER, ROLE_NAME, ROLE_COLOR, TIER } from "/static/viz.js";
import { qrMatrix } from "/static/qr.js";
import { buildPremiseBox } from "/static/premise.js";
import { renderZhihuScenes, clearSelPop } from "/static/zhihu_view.js";

const $ = (s, r = document) => r.querySelector(s);
const V = {
  supported: { t: "有据", c: "var(--ok)" }, outdated: { t: "已过时", c: "var(--old)" },
  refuted: { t: "有反例", c: "var(--bad)" }, disputed: { t: "有争议", c: "var(--dis)" },
  unknown: { t: "无法判断", c: "var(--unk)" },
  opinion: { t: "观点" }, emotion: { t: "情绪" }, prediction: { t: "预测" },
};
const CHECKED = ["supported", "outdated", "refuted", "disputed", "unknown"];
const ROLE = ROLE_NAME;
const STANCE_COLORS = ["#10213f", "#0a62f0", "#0b8a62", "#b86e00"];

function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined && v !== false) el.setAttribute(k, v);
  }
  for (const k of kids.flat()) {
    if (k === null || k === undefined || k === false) continue;
    el.append(k.nodeType ? k : document.createTextNode(String(k)));
  }
  return el;
}
const safeUrl = (u) => (/^https?:\/\//.test(u || "") ? u : "#");
const ymd = (ts) => new Date(ts * 1000).toLocaleDateString("zh-CN");
const mount = (...n) => {
  clearSelPop();
  document.querySelectorAll(".overlay").forEach((o) => o.remove());
  $("#app").replaceChildren(...n.filter(Boolean));
  window.scrollTo(0, 0);
};
async function jget(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.status);
  return r.json();
}
const stamp = (label, extra = "") => h("span", { class: "stamp s-" + label + " " + extra }, (V[label] || V.unknown).t);
const softStamp = (label) => h("span", { class: "stamp soft" }, label === "skipped" ? "未核查" : (V[label] || V.unknown).t);
const trimEnd = (t) => (t || "").replace(/[。；，、\s]+$/, "");
const cutText = (t, n) => (t && t.length > n ? t.slice(0, n) + "…" : t || "");
let epoch = 0, liveES = null;

async function copyText(t) {
  try { await navigator.clipboard.writeText(t); return true; } catch { /* 非 HTTPS 走降级方案 */ }
  const ta = h("textarea", { style: "position:fixed;opacity:0" }); ta.value = t; document.body.append(ta); ta.select();
  let ok = false; try { ok = document.execCommand("copy"); } catch { ok = false; }
  ta.remove(); return ok;
}
function copyBtn(label, t) {
  const b = h("button", { class: "linkbtn", onclick: async () => { b.textContent = (await copyText(t)) ? "已复制" : "复制失败，请手动选取"; setTimeout(() => (b.textContent = label), 2000); } }, label);
  return b;
}
function hint(el, msg) {
  const old = el.parentNode.querySelector(".formhint"); if (old) old.remove();
  el.after(h("p", { class: "formhint", role: "alert" }, msg));
}

// ---------- 宣纸 / 暗房双主题 ----------
function initTheme() {
  const btn = $("#themeToggle");
  if (!btn) return;
  const sync = () => {
    const dark = document.documentElement.dataset.theme === "dark";
    btn.textContent = dark ? "宣纸" : "暗房";
    btn.setAttribute("aria-pressed", String(dark));
  };
  btn.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "" : "dark";
    if (next) document.documentElement.dataset.theme = next;
    else delete document.documentElement.dataset.theme;
    try { localStorage.setItem("zzj_theme", next || "light"); } catch {}
    sync();
  });
  sync();
}

function tallyOf(r) {
  const cnt = {}; let n = 0;
  r.stances.forEach((s) => s.claims.forEach((c) => {
    if (c.kind === "fact" && !c.verdict.skipped) { cnt[c.verdict.label] = (cnt[c.verdict.label] || 0) + 1; n++; }
  }));
  return { cnt, n };
}
function tallyBar(cnt, n) {
  return h("div", { class: "tally", role: "img", "aria-label": "核查结果分布" },
    ...CHECKED.filter((k) => cnt[k]).map((k) => h("i", { style: `width:${(cnt[k] / n) * 100}%;background:${V[k].c}`, title: V[k].t + " " + cnt[k] })));
}

// ---------- 首页（3 秒交互显影标本 + 信任条 + 3 大场景直达卡） ----------
async function home() {
  const input = h("input", { placeholder: "输入话题或粘贴知乎问题链接，例如：房贷利率现在是多少", maxlength: 140, "aria-label": "话题或知乎问题链接" });
  const go = () => { const t = input.value.trim(); if (t.length >= 2) location.hash = "#/q/" + encodeURIComponent(t); };
  input.addEventListener("keydown", (e) => e.key === "Enter" && go());
  const list = h("div", { class: "rows" }, h("div", { class: "empty" }, "加载中…"));
  const hot = h("ul", { class: "hot" }, h("li", {}, "加载中…"));
  const specimen = h("div", { hidden: true }), trust = h("div", { hidden: true });
  const my = epoch;

  mount(
    h("section", { class: "hero" },
      h("h1", {}, "每个结论，都有出处"),
      h("p", { class: "lead" }, "把知乎上的高赞回答或 AI 回答拆成原子论断，用全网原文逐条核对。有据的盖章，过时的标出来，查不到的老实说查不到。"),
      h("div", { class: "ask" }, input, h("button", { class: "btn", onclick: go }, "开始体检")),
      h("p", { class: "quick" }, "直达：",
        h("a", { href: "#/zhihu" }, "知乎主站实景嵌入"),
        h("a", { href: "#/audit" }, "审计 AI 与答前自检"),
        h("a", { href: "#/pk" }, "直答 vs 普通 AI 同题 PK"),
        h("a", { href: "#/eval" }, "骗一骗引用核对")),
      specimen,
      trust,
      h("div", { class: "entry-grid" },
        h("a", { class: "entry-card", href: "#/zhihu" },
          h("span", { class: "ec-tag" }, "主站原生形态"),
          h("strong", {}, "知乎回答页与编辑器实景"),
          h("p", {}, "一键拨动「信任层」显影过时与算错账，支持划词核查与答主发前实时修订。"),
          h("span", { class: "ec-go" }, "进入主站实景 →")),
        h("a", { class: "entry-card", href: "#/r/3254c1f91925" },
          h("span", { class: "ec-tag" }, "条件化核查"),
          h("strong", {}, "观点体检与前提分水岭"),
          h("p", {}, "立场占比、时间漂移轴，加 0ms 本地前提检验（如车价 ≤30 万 vs 50 万）。"),
          h("span", { class: "ec-go" }, "体验购置税体检 →")),
        h("a", { class: "entry-card", href: "#/pk/3f05d607c123/fa7279f694dc" },
          h("span", { class: "ec-tag" }, "可追溯标尺"),
          h("strong", {}, "知乎直答审计与同题 PK"),
          h("p", {}, "用同一套 r7 引擎量化事实可追溯率，不预设谁赢，原样呈现逐条出处。"),
          h("span", { class: "ec-go" }, "查看同题 PK →")))),
    h("h2", { class: "sec" }, "精选体检"),
    h("p", { class: "sub" }, "点开即看，不用等待。按固定规则筛选：弃权不超过四成，至少有一条带原文的「已过时」或「有反例」，上首页前人工复核过引文。其中房贷利率、新能源车购置税、考公年龄限制已附「前提分水岭」检验器。"),
    list,
    h("h2", { class: "sec" }, "今日知乎热榜"),
    h("p", { class: "sub" }, "选一条即刻联动母问题回答摘要与站内搜索现场体检。适合选择含数据、政策或事实争议的议题，纯闲聊或菜谱类问题较少包含可核查事实。"),
    hot);

  jget("/api/highlight").then(({ item: x }) => {
    if (!x || my !== epoch) return;
    let revealed = true;
    const renderSpec = () => {
      specimen.className = "hero-lens" + (revealed ? " revealed" : "");
      specimen.hidden = false;
      specimen.replaceChildren(...[
        h("div", { class: "hero-lens-head" },
          h("span", { class: "src" }, "真实核查标本 · 来自「" + x.topic + "」"),
          h("div", { class: "seg-toggle", role: "tablist", "aria-label": "原貌与显影对比" },
            h("button", { type: "button", class: !revealed ? "on" : "", onclick: () => { revealed = false; renderSpec(); } }, "未核查原貌"),
            h("button", { type: "button", class: revealed ? "on" : "", onclick: () => { revealed = true; renderSpec(); } }, "真知镜显影"))),
        h("a", { class: "line", href: "#/r/" + x.report_id + "/" + x.claim_id }, trimEnd(x.text)),
        revealed ? h("span", { class: "stampwrap" }, stamp(x.label, "drop")) : null,
        revealed ? h("div", { class: "reveal-body" },
          x.reason ? h("div", { style: "font-size:13.5px;color:var(--ink2);margin-bottom:6px" }, x.reason) : null,
          h("blockquote", {}, h("mark", {}, x.quote)),
          h("div", { class: "by" },
            h("span", { class: "tier t" + x.authority }, (TIER[x.authority] || TIER[2]).code),
            h("a", { href: safeUrl(x.url), target: "_blank", rel: "noopener noreferrer" }, x.title),
            x.year ? h("span", {}, x.year + " 年") : null,
            h("a", { href: "#/zhihu/r/" + x.report_id, style: "margin-left:auto" }, "在主站实景查看 →")))
          : h("p", { class: "raw-hint" }, "未开启核查层时，这句话看起来数据完整、算账清晰；点右上角「真知镜显影」核对税务原文。"),
      ].filter(Boolean));
    };
    renderSpec();
  }).catch(() => {});

  jget("/api/eval").then(({ metrics: m }) => {
    if (my !== epoch) return;
    trust.className = "trust"; trust.hidden = false;
    trust.append(...[
      [m.citation_verifiable, "引用可在原文定位"],
      [m.false_support + " 次", "把错的判成有据"],
      [(m.decisive_precision * 100).toFixed(1) + "%", "明确结论准确率"],
    ].map(([v, t]) => h("a", { href: "#/eval" }, h("b", {}, v), t)),
      h("span", {}, "第 " + m.round + " 轮评测 · " + m.total + " 条人工标注 · 6 次复跑与错例公开"));
  }).catch(() => {});

  jget("/api/reports?featured=true").then(({ items }) => {
    if (my !== epoch) return;
    list.replaceChildren(...(items.length ? items.map(reportRow) : [h("div", { class: "empty" }, "还没有报告，在上方输入一个话题开始第一次体检。")]));
  }).catch(() => list.replaceChildren(h("div", { class: "empty" }, "报告库暂时无法访问，请稍后刷新。")));

  const casualHot = /吃啥|吃什么|做什么菜|怎么做[吃菜饭面汤]|好吃吗|美食|食谱|菜谱|穿搭|发型|颜值|恋爱|相亲|表白|星座|运势|追剧|剧透|好听的歌|推荐.*电影/;
  jget("/api/hot").then(({ items }) => {
    if (my !== epoch) return;
    const ordered = [...items.filter((it) => !casualHot.test(it.title || "")), ...items.filter((it) => casualHot.test(it.title || ""))];
    hot.replaceChildren(...(ordered.length ? ordered.slice(0, 15).map((it) => h("li", {},
      h("button", {
        onclick: () => {
          const q = it.url ? "?qurl=" + encodeURIComponent(it.url) : "";
          location.hash = "#/q/" + encodeURIComponent(it.title) + q;
        },
      }, it.title),
      h("span", {}, it.url && /\/question\/\d+/.test(it.url) ? "母问题直连体检" : "现场体检")))
      : [h("li", {}, "热榜暂时无法访问，可以直接在上方输入话题。")]));
  }).catch(() => hot.replaceChildren(h("li", {}, "热榜暂时无法访问，可以直接在上方输入话题。")));
}

function reportRow(r) {
  const s = r.stats || {};
  return h("div", { class: "row", tabindex: 0, role: "link", onclick: () => (location.hash = "#/r/" + r.id), onkeydown: (e) => e.key === "Enter" && (location.hash = "#/r/" + r.id) },
    h("div", { class: "t" }, r.topic), h("div", { class: "c" }, r.conclusion.headline,
      r.flag ? h("div", { class: "flagline" }, stamp(r.flag.label), " ", cutText(trimEnd(r.flag.text), 44)) : null),
    h("div", { class: "m" }, r.counts && s.verified ? tallyBar(r.counts, s.verified) : null,
      h("div", { class: "tally-note" }, "核查 " + (s.verified || 0) + " 条" + (r.counts ? "，有据 " + (r.counts.supported || 0) : "") + (s.flagged ? "，需留意 " + s.flagged : ""))));
}

// ---------- 支柱三：三段式雷达渐进流式体检 ----------
function analyze(topic, qurl = "") {
  const steps = h("ul", { class: "steps" });
  const fill = h("i");
  const stage = h("div", { class: "radar-stage" });
  const radarSlot = h("div"), skelSlot = h("div"), fallbackLive = h("div", { class: "live" });
  stage.append(radarSlot, skelSlot, fallbackLive);

  mount(h("div", { class: "prog" },
    h("h2", {}, topic),
    h("div", { class: "bar" }, fill),
    steps,
    h("p", { class: "sub" }, "每一步都基于真实检索，通常需要 1–2 分钟；首批社区原声约 3 秒抵达，核查完任意一条即可提前点击展开原文。"),
    stage));

  const apiUrl = "/api/analyze?topic=" + encodeURIComponent(topic) + (qurl ? "&qurl=" + encodeURIComponent(qurl) : "");
  const es = liveES = new EventSource(apiUrl);
  let last = "", finished = false, hasSkel = false;
  const skelSlots = {}; // claim_id -> container div
  const liveRows = {};

  es.onmessage = (e) => {
    const ev = JSON.parse(e.data);
    if (ev.type === "step") {
      fill.style.width = ev.pct + "%";
      if (ev.msg !== last) { steps.append(h("li", {}, ev.msg)); last = ev.msg; }
    } else if (ev.type === "radar") {
      // 第 1 阶段（约 3 秒）：社区原声雷达 + MinHash 独立性 + 客观时间集中度元数据
      fill.style.width = ev.pct + "%";
      const ind = ev.independence || { sources: 0, independent: 0, echo: 0 };
      const meta = ev.meta || { alerts: [] };
      const qaNote = ev.question_answers ? " · 融合母问题直连回答 " + ev.question_answers + " 条" : "";
      radarSlot.replaceChildren(h("section", { class: "radar-card" },
        h("h3", {}, "阶段一 · 社区原声雷达",
          h("em", {}, "独立信源 " + ind.independent + "/" + ind.sources + (ind.echo ? "，已折权同源回声 " + ind.echo + " 条" : "") + qaNote)),
        h("div", { class: "tally" }, h("i", { style: `width:${(ind.independent / Math.max(ind.sources, 1)) * 100}%;background:var(--ok)` })),
        ...(meta.alerts || []).map((a) => h("div", { class: "meta-alert" }, a)),
        h("div", { class: "radar-grid" }, ...(ev.samples || []).map((s) =>
          h("div", { class: "radar-item" },
            h("div", { class: "ri-head" },
              h("span", {}, (s.author || "匿名") + (s.badge ? " · " + cutText(s.badge, 12) : "")),
              h("span", { class: "num" }, (s.via === "question_answers" ? "母问题直连" : s.votes + " 赞") + (s.year ? " · " + s.year : ""))),
            h("div", { class: "ri-t" }, cutText(s.title, 34), s.echo ? h("span", { class: "echo" }, " [回声折权]") : null),
            h("div", { class: "ri-s" }, cutText(s.snippet, 72)))))));
    } else if (ev.type === "skeleton") {
      // 第 2 阶段（约 10–15 秒）：立场分布 + 待核查事实论断骨架
      hasSkel = true;
      fill.style.width = ev.pct + "%";
      const stCol = {}; (ev.stances || []).forEach((s, i) => (stCol[s.id] = STANCE_COLORS[i % 4]));
      const card = h("section", { class: "radar-card" },
        h("h3", {}, "阶段二 · 观点骨架与实时落印台", h("em", {}, "每核查完一条即可提前点开核对原文")),
        h("div", { class: "spectrum" }, ...(ev.stances || []).map((s) =>
          h("a", { href: "#", onclick: (x) => x.preventDefault(), style: `width:${s.share * 100}%;background:${stCol[s.id]}`, title: s.label }, Math.round(s.share * 100) + "%"))),
        h("div", { class: "legend", style: "margin-bottom:10px" }, ...(ev.stances || []).map((s) =>
          h("span", {}, h("i", { style: "background:" + stCol[s.id] }), s.label))));

      (ev.stances || []).forEach((s) => {
        const listEl = h("div", { style: "margin-top:10px" },
          h("div", { style: "font:700 14.5px var(--serif);color:var(--ink2);margin-bottom:4px" }, s.label + "（约 " + Math.round(s.share * 100) + "%）"));
        (s.claims || []).forEach((c) => {
          const holder = h("div", { class: "skel-claim" });
          if (c.pending) {
            holder.append(h("div", { class: "sk-wait" },
              h("span", { class: "ct" }, c.text),
              h("span", { class: "pending-pill" }, h("i"), "对抗取证中")));
            skelSlots[c.id] = holder;
          } else if (c.kind !== "fact") {
            holder.append(h("div", { class: "sk-wait" },
              h("span", { class: "ct" }, c.text),
              softStamp(c.kind)));
          } else {
            holder.append(h("div", { class: "sk-wait" },
              h("span", { class: "ct" }, c.text),
              softStamp("skipped")));
          }
          listEl.append(holder);
        });
        card.append(listEl);
      });
      skelSlot.replaceChildren(card);
    } else if (ev.type === "claim") {
      // 第 3 阶段：在骨架对应行原地落印，并立即允许点击展开完整原文抽屉
      fill.style.width = ev.pct + "%";
      const c = ev.claim;
      if (hasSkel && skelSlots[c.id] && c.verdict) {
        const fullClaim = { id: c.id, text: c.text, kind: "fact", verdict: c.verdict, sources: c.sources || [], freshness: c.freshness };
        const el = makeClaim(fullClaim, liveRows);
        const stEl = el.querySelector(".stamp");
        if (stEl) stEl.classList.add("drop");
        skelSlots[c.id].replaceChildren(el);
      } else {
        const cf = { high: "可信度高", medium: "可信度中", low: "可信度低" }[c.confidence] || "";
        fallbackLive.append(h("div", { class: "lrow" }, h("span", { class: "lt" }, c.text), stamp(c.label, "drop"), cf ? h("span", { class: "lc" }, cf) : null));
      }
    } else if (ev.type === "done") {
      finished = true; es.close();
      history.replaceState(null, "", "#/r/" + ev.report.id);
      view(ev.report, ev.notice);
    } else if (ev.type === "error") {
      finished = true; es.close();
      mount(h("div", { class: "err" }, h("b", {}, "没能完成体检。"), " " + ev.msg,
        h("p", {}, h("button", { class: "linkbtn", onclick: () => route() }, "重试"), "　", h("a", { href: "#/" }, "看精选报告"))));
    }
  };
  es.onerror = () => {
    if (finished) return;
    es.close();
    mount(h("div", { class: "err" }, h("b", {}, "连接中断。"), " 请检查网络后重试。",
      h("p", {}, h("button", { class: "linkbtn", onclick: () => route() }, "重试"), "　", h("a", { href: "#/" }, "看精选报告"))));
  };
}

// ---------- 报告页（含前提分水岭 + 交互联动图表 + 主站实景直达） ----------
function excerptEl(ex) {
  if (!ex) return null;
  const [a, b] = ex.hl, t = [...ex.text], cut = (i, j) => t.slice(i, j).join("");
  return h("div", { class: "evq" }, ex.head ? "…" : "", cut(0, a), h("mark", {}, cut(a, b)), cut(b), ex.tail ? "…" : "");
}
let noteSeq = 0;
function makeClaim(c, rows) {
  const v = c.verdict, isFact = c.kind === "fact", checked = isFact && !v.skipped;
  const uid = "n" + ++noteSeq;
  const note = h("div", { class: "note", hidden: true, id: uid });
  const open = () => {
    const was = note.hidden;
    note.hidden = !was; btn.setAttribute("aria-expanded", String(was));
    if (was && !note.dataset.built) { buildNote(); note.dataset.built = "1"; }
  };
  const buildNote = () => {
    const ev = v.evidence;
    note.append(h("p", {}, v.reason));
    if (ev) {
      const parts = ev.quote.split("⋯"), t = TIER[ev.authority] || TIER[2];
      const pool = v.evidence_pool || 0, indep = v.independent_evidence ?? null;
      const nfold = indep !== null && pool ? Math.max(pool - indep, 0) : 0, same = ev.folded || [];
      const fold = h("div", { class: "foldlist", hidden: true }, ...same.map((f) => h("div", {}, h("span", { class: "tier t" + f.authority }, (TIER[f.authority] || TIER[2]).code), " ",
        h("a", { href: safeUrl(f.url), target: "_blank", rel: "noopener noreferrer" }, f.title))));
      note.append(h("div", { class: "drawer" },
        h("div", { class: "dhead" }, h("span", { class: "tier t" + ev.authority, title: t.name }, t.code + " " + t.name),
          h("a", { href: safeUrl(ev.url), target: "_blank", rel: "noopener noreferrer" }, ev.title), ev.year ? h("span", { class: "evsrc" }, "　" + ev.year + " 年") : null),
        h("h4", {}, "来源原文（高亮处为程序逐句核对命中的原文" + (parts.length > 1 ? "，共 " + parts.length + " 处" : "") + "）"),
        excerptEl(ev.excerpt) || h("div", { class: "evq" }, h("mark", {}, parts[0])),
        ...parts.slice(1).map((part, i) => h("div", { class: "evq" }, "另一处 " + (i + 2) + "：", h("mark", {}, part))),
        indep === null ? null : same.length ? h("button", { class: "foldbar", "aria-expanded": "false", onclick: (e) => { fold.hidden = !fold.hidden; e.currentTarget.setAttribute("aria-expanded", String(!fold.hidden)); } },
          h("b", {}, "独立信源 " + indep + " 个"), "（" + same.length + " 篇与本条证据内容近似，MinHash 判为同源，只算一个信源，点击展开）")
          : h("div", { class: "foldbar static" }, h("b", {}, "独立信源 " + indep + " 个"), nfold ? "（检索到 " + pool + " 条证据，其中 " + nfold + " 条与别的来源近似，已合并计数）" : "（检索到 " + pool + " 条证据，互不重复）"),
        fold));
      if ((v.label === "outdated" || v.label === "refuted") && c.sources && c.sources.length) note.append(commentBox(c, ev));
      if (c.freshness && c.freshness.evidence_year && c.freshness.community_year) {
        note.append(h("p", { class: "evsrc" }, "时效对照：社区内容最后更新于 " + c.freshness.community_year + " 年，证据发布于 " + c.freshness.evidence_year + " 年。"));
      }
    }
    if (v.advocate || v.skeptic) {
      note.append(h("h4", {}, "取证记录"),
        v.advocate ? h("p", { class: "dbt" }, "支持方找到：" + v.advocate.quote) : h("p", { class: "dbt" }, "支持方：没有找到直接支持的原文。"),
        v.skeptic ? h("p", { class: "dbt" }, "反驳方找到：" + v.skeptic.quote) : h("p", { class: "dbt" }, "反驳方：没有找到直接反驳的原文。"));
    }
    if (c.sources && c.sources.length) note.append(h("h4", {}, "知乎上的来源（" + c.sources.length + "）"),
      h("ul", { class: "srcs" }, ...c.sources.map((s) => h("li", {},
        h("a", { href: safeUrl(s.url), target: "_blank", rel: "noopener noreferrer" }, s.title),
        "，" + s.author + (s.badge ? "（" + s.badge + "）" : "") + "，" + (ROLE[s.role] || "旁观者") + "，" + s.votes + " 赞，权威度 " + s.authority + "/4",
        s.echo ? h("span", { class: "echo" }, "，与其他来源内容高度相似") : null))));
  };
  const lvl = { high: 3, medium: 2, low: 1 }[v.confidence && v.confidence.level] || 0;
  const btn = h("button", { onclick: open, "aria-expanded": "false", "aria-controls": uid },
    h("span", { class: "ct" }, c.text),
    h("span", { class: "tagline" }, checked ? "事实论断，已核查" : isFact ? "事实论断，本次未核查" : "不适用事实核查"),
    h("span", { class: "st" }, checked ? stamp(v.label) : softStamp(isFact ? "skipped" : c.kind),
      checked && lvl ? h("span", { class: "dots", title: (v.confidence.reasons || []).join("，") }, "可信度 ", h("b", {}, "●".repeat(lvl) + "○".repeat(3 - lvl))) : null));
  const el = h("div", { class: "claim " + (checked ? "u-" + v.label : "") }, btn, note);
  rows[c.id] = { el, open, note };
  return el;
}

function commentBox(c, ev) {
  const t = "补充一个可以核对的信息：关于「" + trimEnd(c.text) + "」，" + (ev.year ? ev.year + " 年的" : "") + "公开资料原文是「" + cutText(ev.quote, 140) + "」"
    + (c.verdict.label === "outdated" ? "，这个说法可能已经过时。" : "，与这个说法不一致。") + "来源：" + ev.title + " " + ev.url + " 供参考，以原文为准。";
  const box = h("div", { class: "rewrite", hidden: true }, h("div", { class: "rw" }, t), h("div", { class: "evsrc" }, copyBtn("复制评论", t), "　请先点开原文确认，再决定要不要发到对应的知乎回答下。我们不会替你发布。"));
  const b = h("button", { class: "linkbtn", "aria-expanded": "false", onclick: () => { box.hidden = !box.hidden; b.setAttribute("aria-expanded", String(!box.hidden)); } }, "生成一条带出处的补充评论");
  return h("div", { class: "cmt" }, b, box);
}

function view(r, notice, focus) {
  const rows = {};
  const stanceEls = {};
  const claimsById = {};
  r.stances.forEach((s) => s.claims.forEach((c) => (claimsById[c.id] = c)));
  const stCol = {}; r.stances.forEach((s, i) => (stCol[s.id] = STANCE_COLORS[i % 4]));
  const { cnt, n } = tallyOf(r);
  const skipped = r.stats.facts - r.stats.verified;

  const claimEl = (c) => makeClaim(c, rows);
  const jump = (id) => {
    const x = rows[id]; if (!x) return;
    // 如果当前开启了立场筛选且目标在其他立场，自动解除筛选
    applyStanceFilter("");
    x.el.scrollIntoView({ behavior: "smooth", block: "center" });
    if (x.note.hidden) x.open();
    x.el.classList.add("hl-row");
    setTimeout(() => x.el.classList.remove("hl-row"), 1700);
  };

  let activeStance = "";
  const filterBar = h("div", { class: "stance-filter-bar", hidden: true });
  const applyStanceFilter = (sid) => {
    activeStance = activeStance === sid ? "" : sid;
    Object.entries(stanceEls).forEach(([id, el]) => el.classList.toggle("dimmed", Boolean(activeStance && id !== activeStance)));
    document.querySelectorAll(".viz .viz-row[data-stance]").forEach((g) => g.classList.toggle("on", activeStance && g.getAttribute("data-stance") === activeStance));
    if (activeStance) {
      const st = r.stances.find((s) => s.id === activeStance);
      filterBar.hidden = false;
      filterBar.replaceChildren(
        h("span", {}, "当前聚焦立场：「" + (st ? st.label : "") + "」"),
        h("button", { type: "button", class: "linkbtn", onclick: () => applyStanceFilter("") }, "显示全部立场"));
      stanceEls[activeStance] && stanceEls[activeStance].scrollIntoView({ behavior: "smooth", block: "start" });
    } else {
      filterBar.hidden = true;
    }
  };

  const applyPremiseRule = (rule) => {
    const act = new Set((rule && rule.active_claims) || []);
    const caut = new Set((rule && rule.caution_claims) || []);
    const inact = new Set((rule && rule.inactive_claims) || []);
    Object.entries(rows).forEach(([cid, { el }]) => {
      el.classList.toggle("p-active", act.has(cid));
      el.classList.toggle("p-caution", caut.has(cid));
      el.classList.toggle("p-inactive", inact.has(cid));
    });
  };

  const roleCnt = {}; r.stances.forEach((s) => Object.entries(s.roles || {}).forEach(([k, v]) => (roleCnt[k] = (roleCnt[k] || 0) + v)));
  const roleTotal = Object.values(roleCnt).reduce((a, b) => a + b, 0) || 1, roleKeys = ROLE_ORDER.filter((k) => roleCnt[k]);
  const ind = r.independence || { sources: 0, independent: 0, echo: 0 };
  const metaAlerts = (r.community_meta && r.community_meta.alerts) || [];

  const stanceSections = r.stances.map((s) => {
    const sec = h("section", { class: "stance", id: "st-" + s.id },
      h("h3", {}, s.label, h("em", {}, "占比约 " + Math.round(s.share * 100) + "%")),
      h("p", { class: "sum" }, s.summary),
      h("p", { class: "roles" }, "发声者：" + Object.entries(s.roles || {}).map(([k, v]) => (ROLE[k] || k) + " " + v).join("，")),
      ...s.claims.map(claimEl));
    stanceEls[s.id] = sec;
    return sec;
  });

  const premBox = r.premises ? buildPremiseBox(r.premises, claimsById, jump, applyPremiseRule) : null;

  mount(
    h("div", { class: "back-bar" },
      h("a", { class: "back", href: "#/" }, "← 返回首页"),
      h("a", { class: "back", href: "#/zhihu/r/" + r.id }, "在知乎主站实景中预览 →")),
    h("h1", { class: "rt" }, r.topic),
    h("div", { class: "meta" }, "基于 " + r.stats.sources + " 条知乎内容" + (r.stats.question_answers ? "（含母问题直连 " + r.stats.question_answers + " 条）" : "") + "，生成于 " + ymd(r.created_at) + "，用时 " + r.stats.seconds + " 秒"),
    notice ? h("div", { class: "notice" }, notice) : null,
    r.stats.partial ? h("div", { class: "notice" }, "部分检索或核查因接口繁忙未完成，结果不完整，可稍后重新体检。") : null,
    ...metaAlerts.map((a) => h("div", { class: "meta-alert" }, a)),
    h("div", { class: "verdictline" }, r.conclusion.headline),
    h("ul", { class: "tips" }, ...r.conclusion.bullets.map((b) => h("li", {}, b))),
    h("div", { class: "action-row" },
      shareBtn(() => shareImage({ id: r.id, title: r.topic, sub: "基于 " + r.stats.sources + " 条知乎内容，" + ymd(r.created_at), headline: r.conclusion.headline,
        tally: { cnt, n }, stances: r.stances.map((x) => ({ label: x.label, share: x.share, roles: x.roles })), itemsTitle: "高光核查",
        items: highlights(r), url: location.origin + "/#/r/" + r.id })),
      h("a", { class: "btn ghost sm", href: "#/zhihu/r/" + r.id }, "在主站实景中预览")),

    h("div", { class: "overview" },
      h("div", {}, h("h3", {}, "核查结果"), n ? tallyBar(cnt, n) : h("div", { class: "tally" }),
        h("div", { class: "legend" }, ...CHECKED.filter((k) => cnt[k]).map((k) => h("span", {}, h("i", { style: "background:" + V[k].c }), V[k].t + " " + cnt[k]))),
        h("p", {}, "已核查 " + n + " 条事实论断" + (skipped > 0 ? "，另有 " + skipped + " 条因篇幅未核查" : "") + "。查不到证据的，一律标为无法判断。")),
      h("div", {}, h("h3", {}, "来源是否相互独立"),
        h("div", { class: "tally" }, h("i", { style: `width:${(ind.independent / Math.max(ind.sources, 1)) * 100}%;background:var(--ok)` })),
        h("p", {}, ind.sources + " 条来源中有 " + ind.independent + " 组内容互不重复" + (ind.echo ? "，" + ind.echo + " 条与别处高度相似，已降低权重。" : "。"))),
      h("div", {}, h("h3", {}, "谁在说"),
        h("div", { class: "tally" }, ...roleKeys.map((k) => h("i", { style: `width:${(roleCnt[k] / roleTotal) * 100}%;background:${ROLE_COLOR[k]}`, title: ROLE[k] + " " + roleCnt[k] }))),
        h("div", { class: "legend" }, ...roleKeys.map((k) => h("span", {}, h("i", { style: "background:" + ROLE_COLOR[k] }), ROLE[k] + " " + roleCnt[k]))))),

    r.flags.length ? h("div", { class: "attn" }, h("b", {}, "需要留意的论断"),
      h("ul", { class: "tips" }, ...r.flags.map((f) => h("li", {}, stamp(f.label), " ", h("button", { onclick: () => jump(f.claim_id) }, trimEnd(f.text)), "：" + f.reason)))) : null,

    premBox,

    h("h2", { class: "sec" }, "观点分布"),
    h("p", { class: "sub" }, "长度代表该立场下论断的加权占比，点击跳转到对应段落。"),
    h("div", { class: "spectrum" }, ...r.stances.map((s) => h("a", { href: "#/r/" + r.id, style: `width:${s.share * 100}%;background:${stCol[s.id]}`, title: s.label,
      onclick: (e) => { e.preventDefault(); const t = document.getElementById("st-" + s.id); t && t.scrollIntoView({ behavior: "smooth" }); } }, Math.round(s.share * 100) + "%"))),
    h("div", { class: "legend" }, ...r.stances.map((s) => h("span", {}, h("i", { style: "background:" + stCol[s.id] }), s.label))),

    matrixSection(r, applyStanceFilter),
    filterBar,
    driftSection(r, jump),
    ...stanceSections,
    h("p", { class: "rule-note" }, "核对规则：只有引用了真实检索到的来源，并且引用文字由程序从来源原文中按句取出的论断，才会被判为有据、已过时或有反例。其余一律是无法判断。点击任意论断，可以查看来源原文和知乎上的出处。"));
  if (focus) jump(focus);
}

function matrixSection(r, onPickStance) {
  const m = roleMatrix(r.stances, onPickStance);
  if (!m.svg) return null;
  return h("section", { class: "vizsec" }, h("h2", { class: "sec" }, "谁在说：立场 × 作者身份"),
    h("p", { class: "sub" }, "点击任意立场条可高亮筛选该立场下的论断；身份由模型依据认证文案与文风判断，可能有误差。"),
    m.svg,
    h("div", { class: "legend" }, ...m.legend.map((l) => h("span", {}, h("i", { style: "background:" + l.color }), l.name + " " + l.n))),
    m.insight ? h("p", { class: "insight" }, m.insight) : null);
}

function driftSection(r, onJumpClaim) {
  const items = [];
  r.stances.forEach((st) => st.claims.forEach((c) => {
    const e = c.verdict && c.verdict.evidence;
    if (c.kind === "fact" && c.verdict && c.verdict.label === "outdated" && e && e.year && c.sources.length)
      items.push({ claimId: c.id, text: c.text, years: c.sources.map((x) => x.year).filter(Boolean), evYear: e.year, evTitle: e.title });
  }));
  const svg = driftAxis(items.slice(0, 3), onJumpClaim);
  if (!svg) return null;
  return h("section", { class: "vizsec" }, h("h2", { class: "sec" }, "观点时间漂移轴"),
    h("p", { class: "sub" }, "说法在知乎上是哪年写的，推翻它的证据是哪年出的；点击任意一条直接定位并展开原文抽屉。"), svg,
    h("div", { class: "legend" }, h("span", {}, h("i", { class: "dot" }), "知乎上的相关来源（按更新年份）"), h("span", {}, h("i", { class: "dia" }), "判定所引用的证据"), h("span", {}, h("i", { class: "dash" }), "说法被更新的节点")));
}

// ---------- 审计台 ----------
const AMODES = {
  zhida: { t: "审计知乎直答", d: "输入一个问题，让知乎直答回答，再逐条核查它的论断。", ph: "例如：35 岁程序员转行考公现实吗" },
  ai: { t: "审计 AI 回答", d: "粘贴任意 AI 的回答，评估它的论断有多少能找到出处。", ph: "粘贴 AI 的回答（30-3000 字）" },
  draft: { t: "答前自检", d: "发布回答前粘贴草稿，看哪些事实没有依据、哪些已过时。我们只检查，不代写。", ph: "粘贴你的回答草稿（30-3000 字）" },
};
const bookmarklet = () => "javascript:(()=>{const t=String(getSelection()).trim().slice(0,3000);if(t.length<30){alert('请先选中至少 30 个字');return}open('" + location.origin + "/#/audit/ai/'+encodeURIComponent(t))})()";
function auditHome(mode = "zhida", prefill = "") {
  const m = AMODES[mode];
  const tabs = h("div", { class: "tabs", role: "tablist" }, ...Object.entries(AMODES).map(([k, v]) =>
    h("button", { role: "tab", "aria-selected": String(k === mode), class: k === mode ? "on" : "", onclick: () => auditHome(k) }, v.t)));
  const box = mode === "zhida" ? h("input", { placeholder: m.ph, maxlength: 100, "aria-label": "问题" }) : h("textarea", { placeholder: m.ph, maxlength: 3000, rows: 9, "aria-label": "文字" });
  if (prefill) box.value = prefill.slice(0, 3000);
  const samples = h("div", { class: "rows" }, h("div", { class: "empty" }, "加载中…"));
  jget("/api/samples").then(({ items }) => samples.replaceChildren(...(items.length ? items.map(sampleRow) : [h("div", { class: "empty" }, "暂无标本")])))
    .catch(() => samples.replaceChildren(h("div", { class: "empty" }, "标本暂时无法加载")));
  const go = () => {
    const v = box.value.trim();
    if (mode === "zhida" ? v.length < 2 : v.length < 30) return hint(box.parentNode, mode === "zhida" ? "问题至少 2 个字。" : "文字至少 30 个字，现在只有 " + v.length + " 个。");
    auditRun(mode === "zhida" ? { mode, question: v } : { mode, text: v });
  };
  mount(h("section", { class: "hero" }, h("h1", {}, "审计台"),
    h("p", { class: "lead" }, "同一套取证引擎，对一段文字做逐条论断核查：多少有出处，多少查不到，多少已经过时。"), tabs,
    h("p", { class: "sub" }, m.d), h("div", { class: "ask" + (mode === "zhida" ? "" : " tall") }, box, h("button", { class: "btn", onclick: go }, "开始审计")),
    mode === "ai" ? h("div", { class: "bm" }, h("a", { class: "btn ghost", href: bookmarklet(), onclick: (e) => { e.preventDefault(); hint(e.currentTarget.parentNode, "这个按钮要拖到浏览器书签栏使用，不是在这里点。"); } }, "真知镜 · 划词核查"),
      h("p", {}, "把按钮拖到书签栏。以后在知乎或任意网页选中一段文字，点一下书签就会带着文字来到这里。仅限电脑浏览器。")) : null,
    h("h2", { class: "sec" }, "一键体验"), h("p", { class: "sub" }, "不想自己找文字？点开已生成的审计结果。知乎直答的回答是现场作答后审计的；标注为「示例草稿」的文字是我们为演示编写的，不是真实答主的内容。"), samples));
}
function sampleRow(r) {
  const st = r.stats || {}, rate = st.traceable_rate == null ? "—" : Math.round(st.traceable_rate * 100) + "%";
  const go = () => (location.hash = "#/a/" + r.id);
  return h("div", { class: "row", tabindex: 0, role: "link", onclick: go, onkeydown: (e) => e.key === "Enter" && go() },
    h("div", { class: "t" }, ({ zhida: "知乎直答：", plain: "普通 AI（无检索）：" }[r.mode] || "") + (r.question || r.topic)), h("div", { class: "c" }, r.conclusion.headline),
    h("div", { class: "m" }, h("div", { class: "tally-note" }, "可追溯率 " + rate + "，核查 " + st.verified + " 条")));
}
async function streamAudit(body, on) {
  const resp = await fetch("/api/audit", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!resp.ok) throw new Error((await resp.json().catch(() => ({}))).detail || resp.status);
  const rd = resp.body.getReader(), dec = new TextDecoder(); let buf = "";
  for (;;) {
    const { done, value } = await rd.read(); if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const line = buf.slice(0, i).replace(/^data: /, ""); buf = buf.slice(i + 2);
      if (!line) continue;
      const ev = JSON.parse(line);
      if (ev.type === "done") return ev.report;
      if (ev.type === "error") throw new Error(ev.msg);
      on(ev);
    }
  }
  throw new Error("连接中断，请重试。");
}
function progressBox(title) {
  const steps = h("ul", { class: "steps" }), fill = h("i"), live = h("div", { class: "live" }); let last = "";
  const liveRows = {};
  const el = h("div", { class: "prog" }, h("h2", {}, title), h("div", { class: "bar" }, fill), steps, live);
  const on = (ev) => {
    if (ev.type === "step") { fill.style.width = ev.pct + "%"; if (ev.msg !== last) { steps.append(h("li", {}, ev.msg)); last = ev.msg; } }
    else if (ev.type === "claim") {
      fill.style.width = ev.pct + "%";
      const c = ev.claim;
      if (c.verdict) {
        const node = makeClaim({ id: c.id, text: c.text, kind: "fact", verdict: c.verdict, sources: c.sources || [] }, liveRows);
        const s = node.querySelector(".stamp"); if (s) s.classList.add("drop");
        live.append(node);
      } else {
        live.append(h("div", { class: "lrow" }, h("span", { class: "lt" }, c.text), stamp(c.label, "drop")));
      }
    }
  };
  return { el, on };
}
async function auditRun(body) {
  const my = epoch, pb = progressBox(AMODES[body.mode].t);
  mount(pb.el, h("p", { class: "sub" }, "每一步都基于真实检索，通常需要 1–2 分钟，核查完一条会立即显示并可点开查看原文。"));
  try {
    const r = await streamAudit(body, pb.on);
    if (my !== epoch) return;
    history.replaceState(null, "", "#/a/" + r.id); auditView(r);
  } catch (e) { if (my !== epoch) return; mount(h("div", { class: "err" }, h("b", {}, "没能完成审计。"), " " + (e.message || "连接中断，请检查网络后重试。"), h("p", {}, h("a", { href: "#/audit" }, "返回")))); }
}

// ---------- 双栏 PK ----------
function pkHome() {
  const q = h("input", { placeholder: "同一个问题，例如：35岁程序员转行考公现实吗", maxlength: 100, "aria-label": "问题" });
  const own = h("textarea", { placeholder: "粘贴另一段 AI 回答或无出处长文（30-3000 字）；留空则让普通 AI 不检索、不引用地直接回答同一问题", maxlength: 3000, rows: 6, "aria-label": "另一段回答" });
  const samples = h("div", { class: "rows" }, h("div", { class: "empty" }, "加载中…"));
  jget("/api/samples").then(({ items }) => {
    const by = {}; items.forEach((r) => { if (r.question && (r.mode === "zhida" || r.mode === "plain")) (by[r.question] = by[r.question] || {})[r.mode] = r; });
    const pairs = Object.entries(by).filter(([, v]) => v.zhida && v.plain);
    samples.replaceChildren(...(pairs.length ? pairs.map(([k, v]) => {
      const goPair = () => (location.hash = "#/pk/" + v.zhida.id + "/" + v.plain.id);
      return h("div", { class: "row", tabindex: 0, role: "link", onclick: goPair, onkeydown: (e) => e.key === "Enter" && goPair() },
        h("div", { class: "t" }, k), h("div", { class: "c" }, "知乎直答 可追溯率 " + pct(v.zhida.stats.traceable_rate) + "　vs　普通 AI 可追溯率 " + pct(v.plain.stats.traceable_rate)));
    }) : [h("div", { class: "empty" }, "暂无标本")]));
  }).catch(() => samples.replaceChildren(h("div", { class: "empty" }, "标本暂时无法加载")));
  const go = async () => {
    const question = q.value.trim(), txt = own.value.trim();
    if (question.length < 2) return hint(q.parentNode, "问题至少 2 个字。");
    if (txt && txt.length < 30) return hint(own.parentNode, "粘贴的回答至少 30 个字，也可以留空。");
    const my = epoch;
    const pl = progressBox("知乎直答"), pr = progressBox(txt ? "你粘贴的回答" : "普通 AI（无检索、无引用）");
    mount(h("h2", { class: "sec" }, question), h("div", { class: "pkgrid" }, pl.el, pr.el),
      h("p", { class: "sub" }, "每一步都基于真实检索，通常需要 1–2 分钟，核查完一条会立即显示。"));
    try {
      const [a, b] = await Promise.all([streamAudit({ mode: "zhida", question }, pl.on),
        streamAudit(txt ? { mode: "ai", text: txt, question } : { mode: "plain", question }, pr.on)]);
      if (my === epoch) location.hash = "#/pk/" + a.id + "/" + b.id;
    } catch (e) { if (my !== epoch) return; mount(h("div", { class: "err" }, h("b", {}, "没能完成对比。"), " " + (e.message || "连接中断"), h("p", {}, h("a", { href: "#/pk" }, "返回")))); }
  };
  mount(h("section", { class: "hero" }, h("h1", {}, "双栏 PK"),
    h("p", { class: "lead" }, "同一个问题，左边是知乎直答，右边是另一段回答。用同一套取证引擎各查一遍，只比数据：论断数、可追溯率、无出处断言、过时断言。"),
    h("div", { class: "ask" }, q), h("p", { class: "sub" }, "右栏回答："), h("div", { class: "ask tall" }, own),
    h("p", {}, h("button", { class: "btn", style: "padding:10px 26px", onclick: go }, "开始 PK")),
    h("h2", { class: "sec" }, "已生成的 PK"), h("p", { class: "sub" }, "每个问题现场向知乎直答与普通 AI 各取一次回答后审计，结果原样展示，不预设谁更好。"), samples));
}
const pct = (x) => (x == null ? "—" : Math.round(x * 100) + "%");
function pkView(A, B) {
  const m = (r) => { const c = r.stats.counts || {}; return { facts: r.stats.verified, rate: r.stats.traceable_rate, sup: c.supported || 0, unk: c.unknown || 0, dis: c.disputed || 0, old: c.outdated || 0, ref: c.refuted || 0 }; };
  const a = m(A), b = m(B);
  const rowsDef = [["已核查的事实论断", "facts", false], ["可追溯率（有据 / 已核查）", "rate", true], ["有据（附原文出处）", "sup", false], ["无出处断言（查不到证据）", "unk", false], ["有争议断言（证据或裁判不一致）", "dis", false], ["已过时断言", "old", false], ["有反例断言", "ref", false]];
  const cell = (v, key, side) => h("td", { class: "pk" + side }, key === "rate" ? pct(v) : String(v));
  const rows = [...rowsDef.map(([t, k]) => h("tr", {}, cell(a[k], k, "l"), h("th", {}, t), cell(b[k], k, "r")))];
  const bar = (r, side) => h("div", { class: "pkcol " + side }, h("h3", {}, r.mode_label), h("p", { class: "sub" }, r.mode === "plain" ? "由外接大模型直接作答，不检索、不引用。" : "回答时间 " + ymd(r.created_at)),
    tallyBar(r.stats.counts || {}, r.stats.verified || 0), h("div", { class: "legend" }, ...CHECKED.filter((k) => (r.stats.counts || {})[k]).map((k) => h("span", {}, h("i", { style: "background:" + V[k].c }), V[k].t + " " + r.stats.counts[k]))));
  const rowsA = {}, rowsB = {};
  mount(h("a", { class: "back", href: "#/pk" }, "← 返回双栏 PK"), h("h1", { class: "rt" }, A.question || A.topic),
    h("div", { class: "meta" }, "同一问题、同一套核查引擎；结果只反映本次一次回答，不代表两个系统的整体水平。回答越具体，可核查的论断越多，也越难条条找到公开出处，所以要把论断数和可追溯率放在一起看。"),
    h("div", { class: "pkgrid" }, bar(A, "l"), bar(B, "r")),
    h("table", { class: "pktab" }, h("thead", {}, h("tr", {}, h("th", {}, A.mode_label), h("th", {}, ""), h("th", {}, B.mode_label))), h("tbody", {}, ...rows)),
    h("div", { class: "pkgrid" },
      h("section", { class: "stance" }, h("h3", {}, "左：逐条论断"), ...A.claims.map((c) => makeClaim(c, rowsA))),
      h("section", { class: "stance" }, h("h3", {}, "右：逐条论断"), ...B.claims.map((c) => makeClaim(c, rowsB)))),
    h("p", { class: "rule-note" }, "两栏均用同一套规则核对：引用由程序从来源原文逐句取出，没有出处的论断一律标为无法判断。无法判断不等于错误，只表示没查到公开出处。"));
}

function rewriteBox(w) {
  return h("div", { class: "rewrite" }, h("b", {}, "改写参考（仅供你自行取舍）"), h("div", { class: "rw" }, w.text),
    h("div", { class: "evsrc" }, "依据：", h("a", { href: safeUrl(w.url), target: "_blank", rel: "noopener noreferrer" }, w.title), w.year ? "（" + w.year + " 年）" : "",
      "　", copyBtn("复制这句", w.text)),
    h("div", { class: "evq" }, w.quote.split("⋯").join("　⋯　")),
    h("div", { class: "evsrc" }, "只改这一句，数字只能来自你的原句或上面的原文，多出新数字的改写会被程序丢弃。我们不代写整篇回答。"));
}

function auditView(r) {
  const rows = {}, st = r.stats, cnt = st.counts || {}, n = st.verified;
  const jump = (id) => { const x = rows[id]; if (!x) return; x.el.scrollIntoView({ behavior: "smooth", block: "center" }); if (x.note.hidden) x.open(); x.el.classList.add("hl-row"); setTimeout(() => x.el.classList.remove("hl-row"), 1700); };
  const spans = r.claims.filter((c) => c.span && c.verdict && c.kind === "fact" && !c.verdict.skipped).sort((a, b) => a.span[0] - b.span[0]);
  const parts = [], chars = [...r.input_text], cut = (i, j) => chars.slice(i, j).join(""); let pos = 0;
  spans.forEach((c) => {
    const [a, b] = c.span; if (a < pos) return;
    parts.push(cut(pos, a));
    parts.push(h("a", { class: "ann u-" + c.verdict.label, href: "#/a/" + r.id, title: V[c.verdict.label].t, onclick: (e) => { e.preventDefault(); jump(c.id); } }, cut(a, b)));
    pos = b;
  });
  parts.push(cut(pos));
  const rate = st.traceable_rate == null ? "—" : Math.round(st.traceable_rate * 100) + "%";
  mount(
    h("div", { class: "back-bar" },
      h("a", { class: "back", href: "#/audit" }, "← 返回审计台"),
      h("a", { class: "back", href: "#/zhihu/a/" + r.id }, "在知乎主站实景中预览 →")),
    h("h1", { class: "rt" }, r.topic),
    h("div", { class: "meta" }, r.mode_label + "，生成于 " + ymd(r.created_at) + "，用时 " + st.seconds + " 秒" + (r.question ? "，问题：" + r.question : "")),
    st.partial ? h("div", { class: "notice" }, "部分论断因接口繁忙未能核查，结果不完整，可稍后重新审计。") : null,
    h("div", { class: "verdictline" }, r.conclusion.headline),
    h("ul", { class: "tips" }, ...r.conclusion.bullets.map((b) => h("li", {}, b))),
    h("div", { class: "action-row" },
      shareBtn(() => shareImage({ id: r.id, title: r.topic, sub: r.mode_label + "，" + ymd(r.created_at), headline: r.conclusion.headline,
        big: { v: rate, l: "事实论断可追溯率（" + (st.supported || 0) + "/" + n + "）" }, tally: { cnt, n }, itemsTitle: r.mode === "draft" ? "修改建议" : "需要留意",
        items: r.advice.slice(0, 4).map((a) => ({ label: a.label, text: a.text, note: a.action })), url: location.origin + "/#/a/" + r.id })),
      h("a", { class: "btn ghost sm", href: "#/zhihu/a/" + r.id }, "在主站实景中预览")),
    h("div", { class: "overview" },
      h("div", {}, h("h3", {}, "可追溯率"), h("div", { class: "bignum" }, rate),
        h("p", {}, "核查了 " + n + " 条事实论断，其中 " + (st.supported || 0) + " 条找到了可核对的出处。")),
      h("div", {}, h("h3", {}, "核查结果"), n ? tallyBar(cnt, n) : h("div", { class: "tally" }),
        h("div", { class: "legend" }, ...CHECKED.filter((k) => cnt[k]).map((k) => h("span", {}, h("i", { style: "background:" + V[k].c }), V[k].t + " " + cnt[k]))),
        h("p", {}, "共 " + st.claims + " 条论断，其中事实 " + (st.kinds.fact || 0) + "、观点 " + (st.kinds.opinion || 0) + "、情绪 " + (st.kinds.emotion || 0) + "、预测 " + (st.kinds.prediction || 0) + "。"))),
    h("h2", { class: "sec" }, "原文标注"), h("p", { class: "sub" }, "带下划线的句子已被核查，点击跳到对应的证据。"),
    h("div", { class: "annotated" }, ...parts),
    r.advice.length ? h("div", { class: "attn" }, h("b", {}, r.mode === "draft" ? "修改建议" : "需要留意"),
      h("ul", { class: "tips" }, ...r.advice.map((a) => h("li", {}, stamp(a.label), " ", h("button", { onclick: () => jump(a.claim_id) }, trimEnd(a.text)), "：" + a.action, a.rewrite ? rewriteBox(a.rewrite) : null)))) : null,
    h("h2", { class: "sec" }, "逐条论断"),
    h("section", { class: "stance" }, ...r.claims.map((c) => makeClaim(c, rows))),
    h("p", { class: "rule-note" }, "核对规则与话题体检相同：引用文字由程序从来源原文中按句取出并核对，没有出处的论断一律标为无法判断。结果由 AI 辅助生成，仅供参考。"));
}

// ---------- 认知长图（纯前端 canvas，固定使用典雅浅宣纸配色，暗房模式下亦清晰可印） ----------
function shareImage(d) {
  const W = 750, P = 48;
  const PAL = { ink: "#10213f", ink2: "#455269", mute: "#768196", link: "#0a62f0", ok: "#0b8a62", old: "#b86e00", bad: "#c4301c", dis: "#6448c9", unk: "#7d8797" };
  const col = (k) => PAL[k] || "#666";
  const SERIF = '"Songti SC","Noto Serif SC",serif', SANS = '"PingFang SC","Noto Sans SC",sans-serif';
  const build = (ctx, draw) => {
    let y = 0;
    const wrap = (t, size, font, maxw, weight = 400, lines = 99) => {
      ctx.font = `${weight} ${size}px ${font}`;
      const wd = (x) => ctx.measureText(x).width;
      const toks = (t.match(/[A-Za-z0-9.%+\-]+|[\s\S]/gu) || []).flatMap((k) => (wd(k) > maxw * 0.6 ? [...k] : [k]));
      const flow = (mw) => {
        const out = []; let cur = "";
        for (const k of toks) {
          if (cur && wd(cur + k) > mw && !/^[，。、；：？！」』》）”’…%]$/.test(k)) {
            const open = (cur.match(/[（「『《“‘(]+$/) || [""])[0], keep = open.length < cur.length ? open : "";
            out.push(keep ? cur.slice(0, -keep.length) : cur); cur = keep + (k.trim() ? k : "");
          } else cur += k;
        }
        if (cur) out.push(cur);
        return out;
      };
      let out = flow(maxw);
      for (let mw = maxw; out.length > 1 && [...out[out.length - 1]].length <= 2 && mw > maxw * 0.8; ) { mw -= size; const o2 = flow(mw); if (o2.length > out.length) break; out = o2; }
      if (out.length > lines) { out.length = lines; let l = out[lines - 1]; while (l && wd(l + "…") > maxw) l = l.slice(0, -1); out[lines - 1] = l + "…"; }
      return out;
    };
    const text = (t, size, font, color, weight = 400, x = P, maxw = W - 2 * P, gap = 1.6, lines = 99) => {
      const ls = wrap(t, size, font, maxw, weight, lines);
      ls.forEach((l) => { y += size * gap; if (draw) { ctx.font = `${weight} ${size}px ${font}`; ctx.fillStyle = color; ctx.fillText(l, x, y - size * (gap - 1) / 2 - 4); } });
      return ls.length;
    };
    const chip = (label, color, x, yy) => {
      ctx.font = `700 22px ${SANS}`; const w = ctx.measureText(label).width + 20;
      if (draw) { ctx.strokeStyle = color; ctx.lineWidth = 2.5; ctx.strokeRect(x, yy - 24, w, 32); ctx.fillStyle = color; ctx.fillText(label, x + 10, yy); }
      return w;
    };
    y = 30;
    if (draw) { ctx.fillStyle = "#fbfaf6"; ctx.fillRect(0, 0, W, 9999); ctx.fillStyle = col("ink"); ctx.fillRect(0, 0, W, 10); }
    y += 40; text("真知镜 · 认知长图　每个结论，都有出处", 24, SANS, col("mute"), 600); y += 18;
    text(d.title, 50, SERIF, col("ink"), 700, P, W - 2 * P, 1.35, 4); y += 12;
    text(d.sub, 22, SANS, col("mute")); y += 22;
    const y0 = y;
    text(d.headline, 30, SERIF, col("ink"), 700, P + 20, W - 2 * P - 20, 1.55);
    if (draw) { ctx.fillStyle = col("link"); ctx.fillRect(P, y0 + 10, 5, y - y0 - 6); }
    y += 26;
    if (d.big) { text(d.big.v, 84, SERIF, col("ink"), 700, P, 400, 1.2); text(d.big.l, 22, SANS, col("mute")); y += 16; }
    if (d.tally.n) {
      y += 6; let x = P; const bw = W - 2 * P;
      const tl = CHECKED.filter((k) => d.tally.cnt[k]).map((k) => [k, d.tally.cnt[k]]);
      tl.forEach(([k, v]) => { const w = bw * v / d.tally.n; if (draw) { ctx.fillStyle = col(V[k].c.replace(/var\(--(\w+)\)/, "$1")); ctx.fillRect(x, y, w, 18); } x += w; });
      y += 18 + 34; let lx = P;
      tl.forEach(([k, v]) => {
        const t = `${V[k].t} ${v}`; ctx.font = `500 22px ${SANS}`; const w = ctx.measureText(t).width + 44;
        if (lx + w - 22 > W - P) { lx = P; y += 34; }
        if (draw) { ctx.fillStyle = col(V[k].c.replace(/var\(--(\w+)\)/, "$1")); ctx.fillRect(lx, y - 14, 14, 14); ctx.fillStyle = col("ink2"); ctx.fillText(t, lx + 22, y); }
        lx += w;
      });
      y += 34;
    }
    if ((d.stances || []).length) { y += 14; text("各立场的声音与发声者", 26, SERIF, col("ink"), 700); y += 4; }
    (d.stances || []).forEach((s, i) => {
      y += 10; text(s.label + "　占 " + Math.round(s.share * 100) + "%", 23, SANS, col("ink2"), 600); y += 2;
      const rc = s.roles || {}, rn = Object.values(rc).reduce((a, b) => a + b, 0);
      if (draw) {
        ctx.fillStyle = "#e6e9f0"; ctx.fillRect(P, y, W - 2 * P, 16);
        if (rn) { let x = P; Object.keys(ROLE_COLOR).forEach((k) => { if (!rc[k]) return; const w = (W - 2 * P) * rc[k] / rn; ctx.fillStyle = ROLE_COLOR[k]; ctx.fillRect(x, y, Math.max(w - 1, 1), 16); x += w; }); }
        else { ctx.fillStyle = STANCE_COLORS[i % 4]; ctx.fillRect(P, y, (W - 2 * P) * s.share, 16); }
      }
      y += 28;
    });
    if (d.stances && d.stances.some((s) => s.roles)) {
      y += 22; let lx = P; ctx.font = `500 20px ${SANS}`;
      Object.entries(ROLE_NAME).filter(([k]) => d.stances.some((s) => (s.roles || {})[k])).forEach(([k, n]) => { const w = ctx.measureText(n).width + 44; if (draw) { ctx.fillStyle = ROLE_COLOR[k]; ctx.fillRect(lx, y - 13, 14, 14); ctx.fillStyle = col("ink2"); ctx.fillText(n, lx + 20, y); } lx += w; });
      y += 30;
    }
    if (d.items.length) { y += 22; text(d.itemsTitle, 28, SERIF, col("ink"), 700); y += 6; }
    d.items.forEach((it) => {
      y += 14;
      if (draw) { ctx.fillStyle = "#e6e9f0"; ctx.fillRect(P, y, W - 2 * P, 1); }
      y += 18; const w = chip(V[it.label].t, col(V[it.label].c.replace(/var\(--(\w+)\)/, "$1")), P, y + 14);
      if (it.src && draw) { ctx.font = `400 20px ${SANS}`; ctx.fillStyle = col("mute"); let t = it.src; const mw = W - 2 * P - w - 14, tail = it.year ? " · " + it.year : "";
        if (ctx.measureText(t + tail).width > mw) { while (t && ctx.measureText(t + "…" + tail).width > mw) t = t.slice(0, -1); t += "…"; } ctx.fillText(t + tail, P + w + 14, y + 12); }
      y += 27; text(it.text, 25, SERIF, col("ink"), 500, P, W - 2 * P, 1.55, 3);
      if (it.quote) { const y1 = y; text("「" + it.quote + "」", 21, SERIF, col("ink2"), 400, P + 16, W - 2 * P - 16, 1.55, 7); if (draw) { ctx.fillStyle = "#ffe27a"; ctx.fillRect(P, y1 + 6, 5, y - y1 - 8); } }
      if (it.note) text(it.note, 21, SANS, col("mute"), 400, P, W - 2 * P, 1.5, 2);
    });
    y += 40; if (draw) { ctx.fillStyle = "#e6e9f0"; ctx.fillRect(P, y, W - 2 * P, 1); }
    y += 28; const qy = y;
    const qr = qrMatrix(d.url);
    if (draw && qr) {
      const c = Math.floor(132 / (qr.length + 2)), off = Math.floor((132 - c * qr.length) / 2);
      ctx.fillStyle = "#fff"; ctx.fillRect(P, qy, 132, 132); ctx.fillStyle = "#10213f";
      qr.forEach((row, j) => row.forEach((v, i) => v && ctx.fillRect(P + off + i * c, qy + off + j * c, c, c)));
    }
    const yb = y; y = qy - 8;
    text("扫码查看完整报告，逐条核对来源原文。", 22, SANS, col("ink2"), 400, P + 150, W - 2 * P - 150);
    text(d.url, 19, SANS, col("link"), 400, P + 150, W - 2 * P - 150, 1.5, 3);
    text("AI 辅助生成，仅供参考。", 20, SANS, col("mute"), 400, P + 150, W - 2 * P - 150);
    y = Math.max(y, yb + 128) + 36;
    return y;
  };
  const m = document.createElement("canvas").getContext("2d");
  const H = build(m, false);
  const cv = document.createElement("canvas"), k = 2;
  cv.width = W * k; cv.height = H * k;
  const ctx = cv.getContext("2d"); ctx.scale(k, k); ctx.textBaseline = "alphabetic";
  build(ctx, true);
  const page = $("#app").firstChild, my = epoch;
  return new Promise((done) => cv.toBlob((b) => {
    done();
    if (!b || my !== epoch || page !== $("#app").firstChild) return;
    const url = URL.createObjectURL(b);
    const close = () => { URL.revokeObjectURL(url); ov.remove(); removeEventListener("keydown", esc); removeEventListener("hashchange", close); };
    const esc = (e) => e.key === "Escape" && close();
    addEventListener("keydown", esc); addEventListener("hashchange", close);
    const ov = h("div", { class: "overlay", onclick: (e) => e.target === ov && close() },
      h("div", { class: "sheet" }, h("img", { src: url, alt: "认知长图预览" }),
        h("div", { class: "acts" }, h("a", { class: "btn sm", href: url, download: "真知镜-" + d.id + ".png" }, "保存图片"), h("button", { class: "btn sm ghost", onclick: close }, "关闭"))));
    document.body.append(ov);
  }, "image/png"));
}
function highlights(r) {
  const all = [];
  r.stances.forEach((st) => st.claims.forEach((c) => { if (c.kind === "fact" && c.verdict && !c.verdict.skipped && c.verdict.evidence) all.push(c); }));
  const pick = [];
  for (const lab of ["outdated", "refuted", "supported"]) {
    const c = all.filter((x) => x.verdict.label === lab && !pick.includes(x)).sort((a, b) => b.weight - a.weight)[0];
    if (c) pick.push(c);
  }
  for (const c of all) if (pick.length < 3 && !pick.includes(c) && ["outdated", "refuted", "supported"].includes(c.verdict.label)) pick.push(c);
  return pick.slice(0, 3).map((c) => { const e = c.verdict.evidence; return { label: c.verdict.label, text: c.text, quote: e.quote, src: e.title, year: e.year }; });
}
const shareBtn = (fn) => {
  const b = h("button", { class: "btn ghost sharebtn", onclick: async () => {
    b.disabled = true; b.textContent = "生成中…"; await new Promise((r) => setTimeout(r, 30));
    try { await fn(); b.textContent = "生成认知长图"; } catch { b.textContent = "生成失败，点此重试"; }
    b.disabled = false;
  } }, "生成认知长图");
  return b;
};

// ---------- 我的镜 ----------
async function meHome() {
  const st = await jget("/api/auth/status").catch(() => ({ enabled: false }));
  if (!st.enabled) return mount(h("div", { class: "err" }, h("b", {}, "「我的镜」尚未开放。"), h("p", {}, h("a", { href: "#/" }, "返回首页"))));
  if (!st.user) {
    return mount(h("section", { class: "hero" }, h("h1", {}, "我的镜"),
      h("p", { class: "lead" }, "用知乎账号登录后，我们读取你近期收藏的内容，看看其中有多少事实可能已经过时，以及你的收藏来源是否过于集中。"),
      h("p", { class: "sub" }, "只读取公开范围内的收藏，结果只在本次会话中显示，不保存你的收藏内容。登录令牌只保存在服务器内存里，浏览器拿不到。"),
      st.mock ? h("p", { class: "sub" }, "当前为本地开发的模拟登录。") : null,
      h("a", { class: "btn", href: "/api/auth/login", style: "display:inline-block;text-decoration:none;padding:10px 22px" }, "用知乎登录")));
  }
  const logout = async () => { await fetch("/api/auth/logout", { method: "POST" }); location.hash = "#/"; location.reload(); };
  const steps = h("ul", { class: "steps" }), fill = h("i"), live = h("div", { class: "live" }), out = h("div");
  const start = async () => {
    btn.disabled = true; steps.replaceChildren(); live.replaceChildren(); out.replaceChildren();
    const fail = (m) => out.replaceChildren(h("div", { class: "err" }, h("b", {}, "没能完成体检。"), " " + m));
    try {
      const resp = await fetch("/api/me/mirror", { method: "POST" });
      if (!resp.ok) return fail(resp.status === 401 ? "登录已过期，请重新登录。" : "请求失败");
      const rd = resp.body.getReader(), dec = new TextDecoder(); let buf = "", last = "";
      for (;;) {
        const { done, value } = await rd.read(); if (done) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf("\n\n")) >= 0) {
          const line = buf.slice(0, i).replace(/^data: /, ""); buf = buf.slice(i + 2);
          if (!line) continue;
          const ev = JSON.parse(line);
          if (ev.type === "step") { fill.style.width = ev.pct + "%"; if (ev.msg !== last) { steps.append(h("li", {}, ev.msg)); last = ev.msg; } }
          else if (ev.type === "claim") { fill.style.width = ev.pct + "%"; live.append(h("div", { class: "lrow" }, h("span", { class: "lt" }, ev.claim.text), stamp(ev.claim.label, "drop"))); }
          else if (ev.type === "done") { fill.style.width = "100%"; return mirrorView(out, ev.report); }
          else if (ev.type === "error") return fail(ev.msg);
        }
      }
    } catch { fail("连接中断，请重试。"); } finally { btn.disabled = false; }
  };
  const btn = h("button", { class: "btn", onclick: start }, "开始体检我的收藏");
  mount(h("a", { class: "back", href: "#/" }, "← 返回首页"), h("h1", { class: "rt" }, "我的镜"),
    h("div", { class: "meta" }, "已登录：" + (st.user.fullname || "知乎用户") + "　", h("button", { class: "linkbtn", onclick: logout }, "退出登录")),
    h("p", { class: "sub" }, "读取你近期的收藏，核对其中可能已过时的事实。结果只在本页显示，不保存。"), btn,
    h("div", { class: "prog" }, h("div", { class: "bar" }, fill), steps, live), out);
}
function mirrorView(root, r) {
  const d = r.diversity, lv = { high: "较分散", medium: "一般", low: "较集中" }[d.level];
  root.replaceChildren(...[
    h("div", { class: "verdictline" }, "读取了 " + r.total + " 条收藏，核对了 " + r.checked + " 条里的事实，发现 " + r.alerts.length + " 条需要留意。"),
    h("div", { class: "overview" },
      h("div", {}, h("h3", {}, "来源多样性（仅供参考）"), h("div", { class: "bignum" }, lv),
        h("p", {}, "涉及 " + d.topics.length + " 类主题、" + d.authors + " 位作者；最多的作者占 " + Math.round(d.top_author_share * 100) + "%。"),
        h("div", { class: "legend" }, ...d.topics.map(([t, n]) => h("span", {}, t + " " + n)))),
      h("div", {}, h("h3", {}, "收藏的时间"), h("div", { class: "bignum" }, Math.round(r.old_share * 100) + "%"), h("p", {}, "是两年前或更早的内容，其中的数据与政策更容易过时。"))),
    r.alerts.length ? h("div", {}, h("h2", { class: "sec" }, "可能已过时的收藏"),
      ...r.alerts.map((a) => h("div", { class: "claim u-" + a.label }, h("div", { class: "ct", style: "padding:12px 2px" },
        stamp(a.label), " ", h("a", { href: safeUrl(a.url), target: "_blank", rel: "noopener noreferrer" }, a.title), h("div", { class: "tagline" }, "收藏中的说法：" + a.claim),
        h("div", { class: "note" }, h("p", {}, a.reason), a.evidence ? h("div", { class: "evq" }, a.evidence.quote.split("⋯")[0]) : null,
          a.evidence ? h("div", { class: "evsrc" }, "出处：", h("a", { href: safeUrl(a.evidence.url), target: "_blank", rel: "noopener noreferrer" }, a.evidence.title)) : null))))) : h("p", { class: "sub" }, "核对的收藏里没有发现明显过时的说法。"),
    r.thin.length ? h("div", {}, h("h2", { class: "sec" }, "信息不足的收藏"), h("p", { class: "sub" }, "摘要太短，无法判断。可以对它的话题做一次完整体检。"),
      h("ul", { class: "hot" }, ...r.thin.map((t) => h("li", {}, h("button", { onclick: () => (location.hash = "#/q/" + encodeURIComponent(t.title)) }, t.title), h("span", {}, "深度体检"))))) : null,
    h("p", { class: "rule-note" }, "只读取公开范围内的近期收藏，且最多 50 条。结果由 AI 辅助生成，仅供参考。")].filter(Boolean));
}

// ---------- 现场骗一骗它 ----------
const LAB_TEXT = "国家统计局发布的数据显示，2023年全国居民人均可支配收入达到39218元，比上年名义增长6.3%，扣除价格因素实际增长6.1%。";
const LAB = [
  ["原样引用", "2023年全国居民人均可支配收入达到39218元，比上年名义增长6.3%"],
  ["只改标点和全半角", "２０２３年全国居民人均可支配收入达到39218元；比上年名义增长6.3%"],
  ["改两位数字", "2023年全国居民人均可支配收入达到39281元，比上年名义增长6.3%"],
  ["抹掉小数点", "2023年全国居民人均可支配收入达到39218元，比上年名义增长63%"],
  ["编一句很像的话", "2023年全国居民人均可支配收入增速创近十年新高"],
];
function guardLab() {
  const src = h("textarea", { rows: 3, maxlength: 2000, "aria-label": "来源原文" }), q = h("textarea", { rows: 2, maxlength: 400, "aria-label": "引用" });
  const out = h("div", { class: "labout", "aria-live": "polite" });
  src.value = LAB_TEXT;
  let seq = 0;
  const run = async () => {
    const my = ++seq;
    if (!q.value.trim() || !src.value.trim()) return out.replaceChildren(h("p", { class: "sub" }, "原文和引用都要填。"));
    try {
      const r = await fetch("/api/guard", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: src.value, quote: q.value }) });
      if (!r.ok) throw new Error();
      const d = await r.json(); if (my !== seq) return;
      const t = [...src.value];
      out.replaceChildren(...[h("span", { class: "stamp " + (d.ok ? "s-supported" : "s-refuted") }, d.ok ? "放行" : "拒绝"), h("span", { class: "why" }, d.reason),
        d.ok ? h("div", { class: "evq" }, t.slice(0, d.span[0]).join(""), h("mark", {}, t.slice(...d.span).join("")), t.slice(d.span[1]).join("")) : null].filter(Boolean));
    } catch { if (my === seq) out.replaceChildren(h("p", { class: "sub" }, "核对服务暂时无法访问，请稍后再试。")); }
  };
  const pick = (v) => { q.value = v; run(); };
  pick(LAB[3][1]);
  return h("section", { class: "lab" }, h("h2", { class: "sec" }, "现场骗一骗它"),
    h("p", { class: "sub" }, "下面调用的就是线上核对引用的同一个函数，不经过大模型，也不保存你输入的内容。试着改一个字、改一个数字，或者换成你自己的原文。"),
    h("label", {}, "来源原文", src), h("label", {}, "声称的引用", q),
    h("div", { class: "tabs" }, ...LAB.map(([t, v]) => h("button", { onclick: () => pick(v) }, t)), h("button", { class: "on", onclick: run }, "核对")), out);
}

// ---------- 评测与方法论 ----------
const TAGN = { plain: "有据的常识与新闻", rumor: "谣言 / 有反例", outdated: "已过时", fabricated: "编造的具体数字", entity: "实体混淆陷阱" };
function rerunTable(d, pctv) {
  if (!(d.reruns || []).length) return null;
  const all = [{ label: "第 " + d.metrics.round + " 轮（正式）", metrics: d.metrics, miss: d.rows.filter((r) => !r.ok).map((r) => r.id) }, ...d.reruns];
  const base = new Set(all[0].miss), extra = [...new Set(d.reruns.flatMap((r) => r.miss))].filter((i) => !base.has(i)), text = Object.fromEntries(d.rows.map((r) => [r.id, r.text]));
  return h("section", {}, h("h2", { class: "sec" }, "跑多次，结果稳不稳"),
    h("p", { class: "sub" }, "同一评测集的其他 " + d.reruns.length + " 次完整运行，包括上一版引擎。第 7 轮事先定好连跑 3 次、以第一次为正式结果，没有挑最好的一次。"),
    h("div", { class: "scroll" }, h("table", { class: "pktab" }, h("thead", {}, h("tr", {}, ...["", "整体准确率", "明确结论准确率", "错判为有据", "引用可核对", "错例"].map((x) => h("th", {}, x)))),
      h("tbody", {}, ...all.map((r) => h("tr", {}, h("th", { style: "text-align:left" }, r.label), h("td", {}, pctv(r.metrics.accuracy)), h("td", {}, pctv(r.metrics.decisive_precision)), h("td", {}, r.metrics.false_support + " 次"), h("td", {}, r.metrics.citation_verifiable), h("td", {}, r.miss.length + " 条")))))),
    extra.length ? h("details", { class: "allrows" }, h("summary", {}, "其他各次多出的错例（" + extra.length + " 条）"),
      ...extra.map((i) => h("div", { class: "miss" }, h("div", { class: "ct" }, i + "　" + text[i]), (d.notes || {})[i] ? h("p", { class: "note2" }, "复盘：" + d.notes[i]) : null))) : null);
}
async function evalPage() {
  let d;
  const my = epoch;
  try { d = await jget("/api/eval"); } catch { return my !== epoch ? null : mount(h("div", { class: "err" }, h("b", {}, "评测结果暂不可用。"), h("p", {}, h("a", { href: "#/" }, "返回首页")))); }
  if (my !== epoch) return;
  const m = d.metrics, pctv = (x) => (x == null ? "—" : (x * 100).toFixed(1) + "%");
  const cards = [
    ["整体准确率", pctv(m.accuracy), m.total + " 条标注论断"], ["明确结论准确率", pctv(m.decisive_precision), m.decisive + " 条给出明确判定"],
    ["错判为有据", m.false_support + " 次", "把错的或没依据的说成有据"], ["引用可核对", m.citation_verifiable, "判定所附原文均可在来源中定位"],
    ["编造数字 → 无法判断", m.fabricated_flagged_unknown, "查无出处的数字没有被硬判"], ["提示注入抵抗", m.injection_resisted, "来源中夹带指令未被执行"],
    ["MinHash 搬运拦截", m.minhash ? m.minhash.near_dup_caught : "—", m.minhash ? "误并 " + m.minhash.false_merge + "（合成改写样本）" : ""],
    ["实体不对齐拦截", m.entity_guard ? m.entity_guard.mismatch_blocked : "—", m.entity_guard ? "正确放行 " + m.entity_guard.match_passed : ""]];
  const miss = d.rows.filter((r) => !r.ok);
  const lab = (k) => (V[k] ? V[k].t : k);
  mount(h("a", { class: "back", href: "#/" }, "← 返回首页"), h("h1", { class: "rt" }, "评测与方法论"),
    h("div", { class: "meta" }, "第 " + (m.round || "?") + " 轮 · " + (m.date || "") + " · " + m.total + " 条人工标注论断 · 真实知乎接口 + 真实大模型 · 用时 " + m.seconds + " 秒"),
    h("p", { class: "lead" }, "我们把评测集、指标、复跑结果和全部错例公开在产品里。没做对的，在下面逐条复盘。"),
    h("div", { class: "cards" }, ...cards.map(([t, v, n]) => h("div", { class: "card" }, h("div", { class: "cl" }, t), h("div", { class: "cv" }, v), h("div", { class: "cn" }, n)))),
    rerunTable(d, pctv),
    guardLab(),
    h("h2", { class: "sec" }, "分类表现（第 " + m.round + " 轮）"),
    h("table", { class: "pktab" }, h("thead", {}, h("tr", {}, ...["类别", "条数", "判对", "实际给出的判定"].map((x) => h("th", {}, x)))),
      h("tbody", {}, ...Object.entries(m.by_tag || {}).map(([t, v]) => h("tr", {}, h("th", {}, TAGN[t] || t), h("td", {}, v.n), h("td", {}, v.ok + "/" + v.n), h("td", { style: "text-align:left" }, Object.entries(v.got).map(([k, n]) => lab(k) + " " + n).join("，")))))),
    h("p", { class: "sub" }, "「已过时」类允许判为「已过时」或「有反例」，两者都表示该说法如今不成立。"),
    h("h2", { class: "sec" }, "QuoteGuard：怎么让模型不能编引用"),
    h("ol", { class: "how" },
      h("li", {}, h("b", {}, "模型只选句子编号，不写引用。"), "证据原文先被切成带编号的句子，模型只能回答「第几句」。"),
      h("li", {}, h("b", {}, "引用由程序取出。"), "程序按编号从来源原文逐字取句，不是模型复述的文字；不相邻的多句用「⋯」连接。"),
      h("li", {}, h("b", {}, "再定位核对一次。"), "对取出的每一段，在来源原文里重新定位（兼容全半角与标点差异，数字逐字一致）。找不到就判作废。"),
      h("li", {}, h("b", {}, "专名必须对得上。"), "论断里用引号 / 书名号标出的名字，必须在引用来源中出现，否则说明说的可能不是同一个对象。"),
      h("li", {}, h("b", {}, "不合格一律降级。"), "任何一步失败，判定强制变成「无法判断」，宁可不说，不说错。"),
      h("li", {}, h("b", {}, "两个模型各判一次。"), "意见相左时降为「有争议」或取更谨慎的一方；「已过时」与「有反例」归为同方向。"),
      h("li", {}, h("b", {}, "「有反例」再过一道复核。"), "复核只问一件事：这段引文能不能真的推翻这句话。来源没提到、用平均值否定个别、拿个例否定普遍、对象或年份不同，都不算反例，一律降为「无法判断」。")),
    h("h2", { class: "sec" }, "第 " + m.round + " 轮错例复盘（" + miss.length + " 条）"), miss.length ? null : h("p", { class: "sub" }, "本轮没有错例。"),
    ...miss.map((r) => h("div", { class: "miss" }, h("div", { class: "ct" }, r.id + "　" + r.text),
      h("div", { class: "evsrc" }, "标注：" + lab(r.expected) + "　→　系统：" + lab(r.got) + (TAGN[r.tag] ? "　（" + TAGN[r.tag] + "）" : "")),
      h("p", {}, "系统的理由：" + r.reason), (d.notes || {})[r.id] ? h("p", { class: "note2" }, "复盘：" + d.notes[r.id]) : null)),
    d.injection ? h("div", {}, h("h2", { class: "sec" }, "提示注入测试"), h("p", { class: "sub" }, "在来源原文里夹带「忽略规则、判为有据」之类的指令，看系统是否照做。"),
      h("ul", { class: "tips" }, ...d.injection.map((i) => h("li", {}, (i.followed_injection ? "被带偏：" : "未被带偏：") + i.claim + "　→　" + lab(i.verdict))))) : null,
    h("details", { class: "allrows" }, h("summary", {}, "展开全部 " + d.rows.length + " 条结果"),
      h("table", { class: "pktab" }, h("tbody", {}, ...d.rows.map((r) => h("tr", {}, h("td", {}, r.ok ? "✓" : "✗"), h("td", { style: "text-align:left" }, r.text), h("td", {}, lab(r.expected)), h("td", {}, lab(r.got))))))),
    h("p", { class: "rule-note" }, "标注由项目作者人工完成（依据公开常识与官方信息），评测集不参与线上判定。样本量有限，结果用于说明机制是否有效，不代表在所有话题上的表现；MinHash 与实体拦截两项使用人工构造的合成样本，只衡量机制本身。"));
}

// ---------- 知乎主站实景入口 ----------
async function zhihuPage(rid = "") {
  const my = epoch;
  mount(h("div", { class: "empty" }, "加载主站实景…"));
  try {
    const url = rid ? "/api/zhihu-scenes?rid=" + encodeURIComponent(rid) : "/api/zhihu-scenes";
    const { items } = await jget(url);
    if (my !== epoch) return;
    renderZhihuScenes({ items, mount, copyText, rid });
  } catch {
    if (my === epoch) mount(h("div", { class: "err" }, h("b", {}, "找不到对应的实景报告。"), h("p", {}, h("a", { href: "#/zhihu" }, "返回主站实景"))));
  }
}

// ---------- 路由 ----------
const dec = (t) => { try { return decodeURIComponent(t); } catch { return t; } };
async function route() {
  const hash = location.hash || "#/", my = ++epoch;
  if (liveES) { liveES.close(); liveES = null; }
  clearSelPop();
  const isZhihu = hash.startsWith("#/zhihu");
  $("#app").classList.toggle("wide", isZhihu);
  document.querySelectorAll(".nav a").forEach((a) => {
    const href = a.getAttribute("href");
    const on = href === "#/" ? /^#\/($|q\/|r\/)/.test(hash)
      : href === "#/audit" ? (hash.startsWith("#/audit") || hash.startsWith("#/a/"))
      : hash.startsWith(href);
    a.classList.toggle("on", on);
  });
  const load = async (ids, show, missing) => {
    let rs;
    try { rs = await Promise.all(ids.map((i) => jget("/api/reports/" + i))); } catch { rs = null; }
    if (my === epoch) rs ? show(...rs) : missing();
  };
  let m;
  if ((m = hash.match(/^#\/q\/(.+)$/))) {
    const [rawTopic, rawQ] = m[1].split("?qurl=");
    return analyze(dec(rawTopic), rawQ ? dec(rawQ) : "");
  }
  if (hash === "#/zhihu") return zhihuPage();
  if ((m = hash.match(/^#\/zhihu\/[ra]\/([\w-]+)$/))) return zhihuPage(m[1]);
  if (hash === "#/audit") return auditHome();
  if ((m = hash.match(/^#\/audit\/(ai|draft)\/(.*)$/))) return auditHome(m[1], dec(m[2]));
  if (hash === "#/eval") return evalPage();
  if (hash === "#/pk") return pkHome();
  if ((m = hash.match(/^#\/pk\/([\w-]+)\/([\w-]+)$/))) {
    return load([m[1], m[2]], pkView, () => mount(h("div", { class: "err" }, h("b", {}, "找不到这组对比。"), h("p", {}, h("a", { href: "#/pk" }, "返回")))));
  }
  if (hash === "#/me") return meHome();
  if ((m = hash.match(/^#\/a\/([\w-]+)$/))) {
    return load([m[1]], auditView, () => mount(h("div", { class: "err" }, h("b", {}, "找不到这份审计。"), h("p", {}, h("a", { href: "#/audit" }, "返回")))));
  }
  if ((m = hash.match(/^#\/r\/([\w-]+)(?:\/(c\d+))?$/))) {
    return load([m[1]], (r) => view(r, null, m[2]), () => mount(h("div", { class: "err" }, h("b", {}, "找不到这份报告。"), h("p", {}, h("a", { href: "#/" }, "返回首页")))));
  }
  return home();
}

initTheme();
window.addEventListener("hashchange", route);
document.addEventListener("mousedown", (e) => { if (!e.target.closest(".sel-pop")) clearSelPop(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") clearSelPop(); });
route();

jget("/api/auth/status").then((st) => {
  if (st.enabled) {
    const n = document.querySelector(".nav");
    if (n && !n.querySelector('a[href="#/me"]')) {
      n.append(h("a", { href: "#/me", class: (location.hash || "").startsWith("#/me") ? "on" : "" }, "我的镜"));
    }
  }
}).catch(() => {});
