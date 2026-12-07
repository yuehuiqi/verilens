// 支柱一：知乎主站实景嵌入（阅读器一键信任层 + 划词核查 + 答主编辑器实时自检）。
// 全部证据、原文与改写 100% 绑定后端真实报告，不虚构任何链接或结论。
import { TIER } from "/static/viz.js";
import { buildPremiseBox } from "/static/premise.js";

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
const trimEnd = (t) => (t || "").replace(/[。；，、\s]+$/, "");

const LAB = {
  supported: { t: "有据", c: "var(--ok)" },
  outdated: { t: "已过时", c: "var(--old)" },
  refuted: { t: "有反例", c: "var(--bad)" },
  disputed: { t: "有争议", c: "var(--dis)" },
  unknown: { t: "无法判断", c: "var(--unk)" },
};

function makeCommentDraft(c, ev) {
  return "补充一个可核对的信息：关于「" + trimEnd(c.text) + "」，"
    + (ev.year ? ev.year + " 年的" : "") + "公开资料原文是「" + cut((ev.quote || "").replace(/⋯/g, "；"), 140) + "」"
    + (c.verdict.label === "outdated" ? "，该说法可能已经过时。" : "，与该说法存在出入。")
    + "来源：" + ev.title + " " + ev.url + " 供参考，以原文为准。";
}

function excerptEl(ex) {
  if (!ex || !ex.text || !ex.hl) return null;
  const [a, b] = ex.hl, chars = [...ex.text], slice = (i, j) => chars.slice(i, j).join("");
  return h("div", { class: "evq" }, ex.head ? "…" : "", slice(0, a), h("mark", {}, slice(a, b)), slice(b), ex.tail ? "…" : "");
}

export function clearSelPop() {
  document.querySelectorAll(".sel-pop").forEach((el) => el.remove());
}

/**
 * 渲染知乎主站实景页。
 * @param {object} opts { items, mount, copyText, rid }
 */
export function renderZhihuScenes({ items, mount, copyText, rid }) {
  clearSelPop();
  if (!items || !items.length) {
    mount(h("div", { class: "err" },
      h("b", {}, "暂未加载到可绑定的实景报告。"),
      " 请先在体检台或首页打开任意真实报告后再体验主站实景。",
      h("p", {}, h("a", { href: "#/" }, "返回首页"))));
    return;
  }

  let activeIdx = 0;
  let lensOn = true;
  let viewMode = "reader"; // reader | editor
  let selectedClaimId = null;
  const adoptedMap = {}; // sceneId -> Set(claimId)

  const root = h("div");
  mount(root);

  const render = () => {
    clearSelPop();
    const sc = items[activeIdx];
    const allClaims = [...(sc.claims || []), ...(sc.extra_claims || [])];
    const byId = Object.fromEntries(allClaims.map((c) => [c.id, c]));
    const primaryIds = new Set((sc.claims || []).map((c) => c.id));

    if (!selectedClaimId || !byId[selectedClaimId]) {
      const firstFlag = (sc.claims || []).find((c) => ["outdated", "refuted"].includes(c.verdict && c.verdict.label));
      selectedClaimId = (firstFlag || (sc.claims || [])[0] || {}).id || null;
    }

    // 统计本篇实景回答的核查分布
    const cnt = {};
    (sc.claims || []).forEach((c) => {
      const lab = c.verdict && c.verdict.label;
      if (lab) cnt[lab] = (cnt[lab] || 0) + 1;
    });
    const totalFacts = (sc.claims || []).length;
    const summaryParts = [];
    if (cnt.outdated) summaryParts.push(cnt.outdated + " 条已过时");
    if (cnt.refuted) summaryParts.push(cnt.refuted + " 条有反例");
    if (cnt.disputed) summaryParts.push(cnt.disputed + " 条有争议");
    if (cnt.supported) summaryParts.push(cnt.supported + " 条已核对有据");

    // 右侧档案证据抽屉
    const side = h("aside", { class: "zh-side", "aria-label": "真知镜证据档案抽屉" });
    let commentArea = null;

    const renderDrawer = () => {
      const c = byId[selectedClaimId];
      if (!c) {
        side.replaceChildren(h("h3", {}, "真知镜档案抽屉"), h("p", { class: "sub" }, "点击左侧任意高亮论断查看原文证据。"));
        return;
      }
      const v = c.verdict || {}, ev = v.evidence, lab = LAB[v.label] || LAB.unknown;
      const lvl = { high: 3, medium: 2, low: 1 }[v.confidence && v.confidence.level] || 0;
      const parts = ev && ev.quote ? ev.quote.split("⋯") : [];
      const canComment = ev && (v.label === "outdated" || v.label === "refuted");

      side.replaceChildren(...[
        h("h3", {},
          "档案证据抽屉",
          h("span", { class: "stamp s-" + (v.label || "unknown") }, lab.t)),
        h("p", { style: "font:600 15px/1.6 var(--serif);margin:6px 0 6px;color:var(--ink)" }, c.text),
        h("p", { style: "font-size:13.5px;color:var(--ink2);margin:0 0 10px" }, v.reason || ""),
        lvl ? h("div", { class: "evsrc", style: "margin-bottom:8px" },
          "可信度：", "●".repeat(lvl) + "○".repeat(3 - lvl),
          v.confidence && v.confidence.reasons ? "（" + v.confidence.reasons.join("，") + "）" : "") : null,
        ev ? h("div", { class: "drawer" },
          h("div", { class: "dhead" },
            h("span", { class: "tier t" + ev.authority }, (TIER[ev.authority] || TIER[2]).code + " " + (TIER[ev.authority] || TIER[2]).name),
            h("a", { href: safeUrl(ev.url), target: "_blank", rel: "noopener noreferrer" }, ev.title),
            ev.year ? h("span", { class: "evsrc" }, ev.year + " 年") : null),
          h("h4", { style: "margin:10px 0 4px;font-size:12.5px;color:var(--mute)" }, "QuoteGuard 程序核对命中的来源原文"),
          excerptEl(ev.excerpt) || h("div", { class: "evq" }, h("mark", {}, parts[0] || "")),
          ...parts.slice(1).map((pt, i) => h("div", { class: "evq" }, "另一处 " + (i + 2) + "：", h("mark", {}, pt))))
          : h("p", { class: "sub" }, "未找到可核对的外部原文，系统按规则保持「无法判断」。"),
        canComment ? h("div", { class: "action-row", style: "margin-top:10px" },
          h("button", {
            type: "button", class: "btn sm",
            onclick: () => {
              const draft = makeCommentDraft(c, ev);
              if (commentArea) {
                commentArea.value = draft;
                commentArea.scrollIntoView({ behavior: "smooth", block: "center" });
                commentArea.focus();
              } else {
                copyText(draft);
              }
            },
          }, "带入下方评论框（生成出处草稿）")) : null,
        h("div", { style: "margin-top:14px;padding-top:12px;border-top:1px solid var(--rule)" },
          h("div", { class: "evsrc", style: "margin-bottom:6px;display:flex;justify-content:space-between;align-items:center" },
            "本回答核查清单（" + totalFacts + " 条）",
            h("a", { href: (sc.report_kind === "audit" ? "#/a/" : "#/r/") + sc.report_id }, "查看完整体检报告 →")),
          h("div", { class: "zh-side-list" }, ...(sc.claims || []).map((item) => {
            const il = (item.verdict && item.verdict.label) || "unknown";
            return h("button", {
              type: "button",
              class: "zh-side-item" + (item.id === selectedClaimId ? " on" : ""),
              onclick: () => { selectedClaimId = item.id; syncSelectionHighlight(); renderDrawer(); },
            },
              h("span", {}, cut(item.text, 30)),
              h("span", { class: "z-badge b-" + il }, (LAB[il] || LAB.unknown).t));
          }))),
      ].filter(Boolean));
    };

    // 同步正文高亮选中态
    const spanMap = {};
    const syncSelectionHighlight = () => {
      Object.entries(spanMap).forEach(([cid, el]) => el.classList.toggle("sel", cid === selectedClaimId && lensOn));
    };

    // 左侧主卡片：知乎原生问答外观
    const feed = h("div", { class: "zh-feed" + (lensOn ? " lens-on" : "") });

    // 问题头部
    feed.append(h("div", { class: "zh-qhead" },
      h("div", { class: "zh-topics" },
        ...(sc.topics || []).map((t) => h("span", { class: "zh-topic" }, t)),
        h("span", { class: "zh-topic", style: "background:var(--sheet2);color:var(--mute);border:1px solid var(--rule)" }, sc.tag)),
      h("h2", { class: "zh-qtitle" }, sc.question),
      h("div", { class: "zh-qmeta" },
        h("span", {}, "实景数据 100% 绑定已核验真实报告 #" + sc.report_id),
        h("div", { class: "seg-toggle", role: "tablist", "aria-label": "视角切换" },
          h("button", {
            type: "button", role: "tab", "aria-selected": String(viewMode === "reader"),
            class: viewMode === "reader" ? "on" : "",
            onclick: () => { viewMode = "reader"; render(); },
          }, "读者阅读视角"),
          h("button", {
            type: "button", role: "tab", "aria-selected": String(viewMode === "editor"),
            class: viewMode === "editor" ? "on" : "",
            onclick: () => { viewMode = "editor"; render(); },
          }, "答主编辑器自检视角")))));

    if (viewMode === "reader") {
      // 标志性「真知镜信任层」一键拨动开关
      const toggleBtn = h("button", {
        type: "button", class: "lens-toggle", "aria-pressed": String(lensOn),
        onclick: () => { lensOn = !lensOn; render(); },
      },
        h("span", { class: "switch-track", "aria-hidden": "true" }),
        h("span", {}, lensOn ? "真知镜信任层：已开启" : "真知镜信任层：已关闭（查看未核查原貌）"));

      feed.append(h("div", { class: "lens-switch-bar" },
        toggleBtn,
        h("span", { class: "evsrc" }, lensOn ? "支持点击任意标注或鼠标划选正文核查" : "拨动左侧开关，一键显影过时与反例")));

      if (lensOn) {
        feed.append(h("div", { class: "lens-summary" },
          h("span", {}, h("b", {}, "本回答含 " + totalFacts + " 条事实论断："), summaryParts.join("，") + "。点击任意标注核对原文。"),
          h("span", { class: "evsrc" }, "QuoteGuard 逐句核对")));
      }

      // 回答正文区（支持鼠标划词弹出黑色浮动核查条）
      const bodyEl = h("div", { class: "zh-body" });
      (sc.paragraphs || []).forEach((para) => {
        const p = h("p");
        para.forEach((seg) => {
          if (!seg.claim_id) {
            p.append(document.createTextNode(seg.text));
            return;
          }
          const cid = seg.claim_id;
          const sp = h("span", {
            class: "z-hl l-" + (seg.label || "unknown") + (cid === selectedClaimId && lensOn ? " sel" : ""),
            "data-cid": cid,
            tabindex: lensOn ? "0" : null,
            role: lensOn ? "button" : null,
            onclick: () => {
              if (!lensOn) return;
              selectedClaimId = cid;
              syncSelectionHighlight();
              renderDrawer();
            },
            onkeydown: (e) => {
              if (lensOn && (e.key === "Enter" || e.key === " ")) {
                e.preventDefault();
                selectedClaimId = cid;
                syncSelectionHighlight();
                renderDrawer();
              }
            },
          }, seg.text);
          spanMap[cid] = sp;
          p.append(sp);
          if (lensOn && seg.badge) {
            p.append(h("button", {
              type: "button",
              class: "z-badge b-" + (seg.label || "unknown"),
              onclick: () => {
                selectedClaimId = cid;
                syncSelectionHighlight();
                renderDrawer();
              },
            }, seg.badge));
          }
        });
        bodyEl.append(p);
      });

      // 原地划词核查浮动工具条
      bodyEl.addEventListener("mouseup", () => {
        clearSelPop();
        const sel = window.getSelection();
        const txt = (sel ? sel.toString() : "").trim();
        if (txt.length < 6) return;
        const range = sel.rangeCount ? sel.getRangeAt(0) : null;
        if (!range) return;
        const rect = range.getBoundingClientRect();
        if (!rect.width && !rect.height) return;

        // 判断划选内容是否命中当前回答里已核查的论断
        const hit = (sc.claims || []).find((c) => c.text.includes(txt) || txt.includes(c.text.slice(0, 12)));
        const top = Math.max(12, rect.top - 44);
        const left = Math.min(window.innerWidth - 220, Math.max(12, rect.left + rect.width / 2 - 90));
        const pop = h("div", { class: "sel-pop", style: `top:${top}px;left:${left}px` },
          h("span", {}, "真知镜"),
          h("button", {
            type: "button",
            onclick: () => {
              clearSelPop();
              if (hit) {
                if (!lensOn) { lensOn = true; selectedClaimId = hit.id; render(); return; }
                selectedClaimId = hit.id;
                syncSelectionHighlight();
                renderDrawer();
              } else {
                const payload = txt.length >= 30 ? txt : (txt + "（来自知乎实景段落：" + sc.question + "）").slice(0, 300);
                location.hash = "#/audit/ai/" + encodeURIComponent(payload);
              }
            },
          }, hit ? "查看该句核查原文 →" : "带入审计台核查这句 →"));
        document.body.append(pop);
      });

      // 模拟评论框（点击「带入下方评论框」自动填入真实出处草稿）
      commentArea = h("textarea", {
        rows: 3,
        placeholder: "点击右侧证据抽屉里的「带入下方评论框」，可在此预览带原文链接的补充评论草稿（仅本地预览与复制，绝不自动代发）",
        "aria-label": "补充评论草稿预览框",
      });
      const copyCommentBtn = h("button", {
        type: "button", class: "btn sm ghost",
        onclick: async () => {
          if (!commentArea.value.trim()) return;
          copyCommentBtn.textContent = (await copyText(commentArea.value)) ? "已复制草稿" : "请手动复制";
          setTimeout(() => (copyCommentBtn.textContent = "复制评论草稿"), 1800);
        },
      }, "复制评论草稿");

      const author = sc.author || {};
      const ans = h("div", { class: "zh-ans" },
        h("div", { class: "zh-author" },
          h("div", { class: "zh-avatar", "aria-hidden": "true" }, (author.name || "知").slice(0, 1)),
          h("div", {},
            h("div", { class: "zh-aname" }, author.name || "知乎答主"),
            h("div", { class: "zh-abadge" }, (author.badge || "") + (author.updated ? " · " + author.updated : "")))),
        bodyEl,
        h("div", { class: "zh-actions" },
          h("span", { class: "zh-upvote" }, "▲ 赞同 " + (author.votes || 0)),
          h("span", {}, "💬 " + (author.comments || 0) + " 条评论"),
          h("span", { class: "evsrc" }, "提示：鼠标可划选正文任意句子原地核查")),
        h("div", { class: "zh-comment-box" },
          commentArea,
          h("div", { class: "zh-comment-bar" },
            h("span", {}, "仅本地生成带出处评论草稿，由用户核对后自行决定是否发布，系统不会替你发帖。"),
            copyCommentBtn)));
      feed.append(ans);
    } else {
      // 答主编辑器自检视角（支持一键采纳审慎改写、实时观察可追溯率提升）
      const adopted = adoptedMap[sc.id] || (adoptedMap[sc.id] = new Set());
      const rewrites = (sc.editor_draft && sc.editor_draft.rewrites) || {};

      // 对每个存在过时/反例且有真实证据的论断，提供严格基于已核对原文的改写参考（优先用 audit.rewrite）
      const fixable = (sc.claims || []).filter((c) => {
        const lab = c.verdict && c.verdict.label;
        return ["outdated", "refuted", "disputed"].includes(lab) && (rewrites[c.id] || (c.verdict && c.verdict.evidence));
      });
      const baseSup = (sc.claims || []).filter((c) => c.verdict && c.verdict.label === "supported").length;
      const nowSup = baseSup + [...adopted].filter((cid) => primaryIds.has(cid)).length;
      const pctBase = totalFacts ? Math.round((baseSup / totalFacts) * 100) : 0;
      const pctNow = totalFacts ? Math.round((nowSup / totalFacts) * 100) : 0;

      // 实时拼装编辑器草稿预览：已采纳的句子替换为带出处改写句
      const previewEl = h("div", { class: "editor-preview" });
      (sc.paragraphs || []).forEach((para) => {
        const p = h("p", { style: "margin:0 0 10px" });
        para.forEach((seg, idx) => {
          if (!seg.claim_id) { p.append(document.createTextNode(seg.text)); return; }
          const cid = seg.claim_id;
          const c = byId[cid];
          const rw = rewrites[cid];
          if (adopted.has(cid)) {
            let newText = rw ? rw.text : ((c.verdict && c.verdict.reason) || seg.text);
            const nextTxt = (para[idx + 1] && para[idx + 1].text) || "";
            if (/^[。；，！!?.]/.test(nextTxt)) newText = newText.replace(/[。；，！!?.]+$/, "");
            p.append(h("span", { class: "ed-adopted", title: "已采纳审慎改写" }, newText));
          } else {
            const lab = (c && c.verdict && c.verdict.label) || "unknown";
            p.append(h("span", {
              class: "ann u-" + lab,
              onclick: () => { selectedClaimId = cid; renderDrawer(); },
            }, seg.text));
          }
        });
        previewEl.append(p);
      });

      const pane = h("div", { class: "editor-pane" },
        h("div", { class: "rate-bar-wrap" },
          h("div", {},
            h("div", { class: "evsrc" }, "发布前事实可追溯率"),
            h("div", { class: "rb-num num" }, pctNow + "%",
              pctNow > pctBase ? h("span", { style: "font-size:14px;color:var(--ok);margin-left:8px" }, "+" + (pctNow - pctBase) + "%") : null)),
          h("div", { class: "rb-track" }, h("i", { style: `width:${pctNow}%` })),
          h("div", { class: "evsrc" }, nowSup + " / " + totalFacts + " 条事实论断有据可查（只检查，不代写整篇）")),
        h("div", { class: "evsrc", style: "margin-bottom:6px" }, "答主草稿实时预览（绿色高亮为已采纳的审慎改写句）"),
        previewEl,
        h("h3", { style: "margin:14px 0 8px;font:700 16px var(--serif)" }, "待修订的风险论断（" + fixable.length + " 条）"),
        ...(fixable.length ? fixable.map((c) => {
          const v = c.verdict || {}, ev = v.evidence || {}, rw = rewrites[c.id];
          const suggestion = rw ? rw.text : (v.reason || "");
          const isOn = adopted.has(c.id);
          return h("div", { class: "ed-card" },
            h("div", { class: "ed-card-head" },
              h("span", {}, h("span", { class: "stamp s-" + v.label }, (LAB[v.label] || LAB.unknown).t), " ", cut(c.text, 34)),
              h("button", {
                type: "button",
                class: "btn sm " + (isOn ? "ghost" : ""),
                onclick: () => {
                  if (isOn) adopted.delete(c.id); else adopted.add(c.id);
                  selectedClaimId = c.id;
                  render();
                },
              }, isOn ? "撤销采纳" : "采纳此句改写")),
            h("div", { class: "rewrite" },
              h("div", { class: "evsrc" }, rw ? "审慎改写参考（数字守卫：仅允许使用原文已有数字）" : "基于已核对原文的修订要点"),
              h("div", { class: "rw" }, suggestion),
              ev.url ? h("div", { class: "evsrc" }, "依据：",
                h("a", { href: safeUrl(ev.url), target: "_blank", rel: "noopener noreferrer" }, ev.title || "来源原文"),
                "　",
                h("button", { type: "button", class: "linkbtn", onclick: () => { selectedClaimId = c.id; renderDrawer(); } }, "在右侧核对原文")) : null));
        }) : [h("p", { class: "sub" }, "当前草稿暂无需要修订的过时或反例论断。")]));
      feed.append(pane);
    }

    // 若绑定了前提分水岭，在主卡片下方渲染 0ms 成立条件检验器
    const premBox = sc.premises ? buildPremiseBox(sc.premises, byId, (cid) => {
      if (byId[cid]) {
        selectedClaimId = cid;
        syncSelectionHighlight();
        renderDrawer();
      }
    }, null) : null;

    renderDrawer();

    root.replaceChildren(...[
      h("div", { class: "zh-top" },
        h("div", {},
          h("h1", {}, "知乎主站实景嵌入"),
          h("p", { class: "sub", style: "margin:4px 0 0" }, "预览「真知镜信任层」直接长在知乎问答页与答主编辑器里的真实体验：一键显影、划词核查、带出处评论草稿。")),
        rid ? h("a", { class: "btn sm ghost", href: "#/zhihu" }, "查看全部 3 个示范实景") : null),
      items.length > 1 ? h("div", { class: "zh-tabs", role: "tablist", "aria-label": "示范实景切换" },
        ...items.map((it, idx) => h("button", {
          type: "button", role: "tab", "aria-selected": String(idx === activeIdx),
          class: idx === activeIdx ? "on" : "",
          onclick: () => { activeIdx = idx; selectedClaimId = null; render(); },
        }, it.tab))) : null,
      h("div", { class: "zh-layout" },
        h("div", {}, feed, premBox),
        side),
    ].filter(Boolean));
  };

  render();
}
