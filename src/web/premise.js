// 前提分水岭（成立条件检验器）：0ms 纯本地重算，全部规则严格绑定已核对的原文证据。
import { TIER } from "/static/viz.js";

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
const cut = (t, n) => (t && t.length > n ? t.slice(0, n) + "…" : t || "");

/**
 * 构建前提分水岭交互组件。无条件话题（premises 为空）直接返回 null，绝不硬造假选项。
 * @param {object} premises 后端校验后的前提分水岭结构
 * @param {object} claimsById {claim_id: claim} 映射
 * @param {(cid:string)=>void} onJump 点击某论断/依据时的跳转回调
 * @param {(rule:object|null)=>void} onRuleChange 条件切换回调（0ms 联动高亮报告论断）
 */
export function buildPremiseBox(premises, claimsById, onJump, onRuleChange) {
  if (!premises || !(premises.dimensions || []).length || !(premises.rules || []).length) return null;

  const state = {};
  premises.dimensions.forEach((d) => { state[d.id] = d.options[0].id; });

  const dimsWrap = h("div", { class: "premise-dims" });
  const outWrap = h("div", { class: "premise-out", "aria-live": "polite" });

  const findRule = () =>
    premises.rules.find((r) => premises.dimensions.every((d) => r.when[d.id] === state[d.id])) || premises.rules[0];

  const render = () => {
    dimsWrap.replaceChildren(...premises.dimensions.map((d) =>
      h("div", { class: "premise-dim" },
        h("span", { class: "dlbl" }, d.label),
        h("div", { class: "pill-group", role: "radiogroup", "aria-label": d.label },
          ...d.options.map((o) =>
            h("button", {
              type: "button",
              class: "pill-btn" + (state[d.id] === o.id ? " on" : ""),
              role: "radio",
              "aria-checked": String(state[d.id] === o.id),
              onclick: () => { state[d.id] = o.id; render(); },
            }, o.label))))));

    const rule = findRule();
    if (onRuleChange) onRuleChange(rule);

    const anchor = claimsById[rule.evidence_claim_id];
    const ev = anchor && anchor.verdict && anchor.verdict.evidence;
    const tagRow = [];
    (rule.active_claims || []).forEach((cid) => {
      const c = claimsById[cid];
      if (!c) return;
      tagRow.push(h("button", { type: "button", class: "ptag ok", onclick: () => onJump && onJump(cid) },
        "✓ 适用：", cut(c.text, 24)));
    });
    (rule.caution_claims || []).forEach((cid) => {
      const c = claimsById[cid];
      if (!c) return;
      tagRow.push(h("button", { type: "button", class: "ptag warn", onclick: () => onJump && onJump(cid) },
        "⚠ 留意：", cut(c.text, 24)));
    });
    (rule.inactive_claims || []).slice(0, 2).forEach((cid) => {
      const c = claimsById[cid];
      if (!c) return;
      tagRow.push(h("button", { type: "button", class: "ptag dim", onclick: () => onJump && onJump(cid) },
        "暂不适用：", cut(c.text, 20)));
    });

    outWrap.replaceChildren(...[
      h("div", { class: "po-h" }, rule.headline),
      h("p", { class: "po-s" }, rule.summary),
      ev ? h("div", { class: "evq" },
        h("div", { class: "dhead", style: "margin-bottom:4px" },
          h("span", { class: "tier t" + ev.authority }, (TIER[ev.authority] || TIER[2]).code),
          h("a", { href: safeUrl(ev.url), target: "_blank", rel: "noopener noreferrer" }, ev.title),
          ev.year ? h("span", { class: "evsrc" }, ev.year + " 年") : null),
        h("mark", {}, cut((ev.quote || "").replace(/⋯/g, "；"), 140))) : null,
      tagRow.length ? h("div", { class: "premise-tags", style: "margin-top:10px" }, ...tagRow) : null,
    ].filter(Boolean));
  };

  const box = h("section", { class: "premise-box", "aria-label": "前提分水岭检验器" },
    h("div", { class: "premise-head" },
      h("h3", {}, premises.prompt || "按你的情况检验"),
      h("span", {}, "前提分水岭 · 0ms 本地重算")),
    h("p", { class: "premise-note" }, premises.note || "基于已核对的真实原文提炼成立条件；不同前提下适用结论不同。"),
    dimsWrap,
    outWrap);

  render();
  return box;
}
