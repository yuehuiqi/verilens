import asyncio
import os
import sys
from pathlib import Path

os.environ["ZHIHU_MOCK"] = "1"
os.environ["LLM_MOCK"] = "1"
import tempfile
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="zz-test-")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from server.pipeline import run as pl  # noqa: E402
from server.pipeline.models import JudgeOut  # noqa: E402


def collect(topic):
    async def go():
        return [e async for e in pl.run(topic)]
    return asyncio.new_event_loop().run_until_complete(go())


def claims(r):
    return [c for s in r["stances"] for c in s["claims"]]


def test_full_pipeline_mock():
    ev = collect("35岁程序员转行还有出路吗")
    assert ev[-1]["type"] == "done"
    r = ev[-1]["report"]
    assert len(r["stances"]) == 3 and abs(sum(s["share"] for s in r["stances"]) - 1) < 0.05
    assert r["independence"]["independent"] <= r["independence"]["sources"]
    by_text = {c["text"]: c for c in claims(r)}
    # 非事实论断不核查，如实标注
    assert by_text["到了35岁转行只会焦虑，没有人能幸免"]["verdict"]["label"] == "emotion"
    assert by_text["未来五年初级岗位会继续萎缩"]["verdict"]["label"] == "prediction"
    assert by_text["远程接单比上班更适合资深程序员"]["verdict"]["label"] == "opinion"
    # 有真实引用的结论保留，且附原文高亮片段与置信度
    refuted = by_text["过了35岁企业几乎不再招聘程序员"]["verdict"]
    assert refuted["label"] == "refuted" and refuted["evidence"]["excerpt"]["hl"]
    assert refuted["confidence"]["level"] in ("low", "medium", "high")
    assert any(f["label"] == "refuted" for f in r["flags"])


def test_fabricated_quote_is_downgraded_end_to_end():
    r = collect("35岁程序员转行还有出路吗")[-1]["report"]
    c = {c["text"]: c for c in claims(r)}["超过七成资深开发者40岁后仍留在技术岗位"]
    assert c["verdict"]["label"] == "unknown" and c["verdict"]["evidence"] is None


def test_validate_judgement_rules():
    ev = [{"text": "调研显示行业整体稳定。架构师岗位的招聘年龄上限普遍放宽到40岁，需求稳定。"}]
    ok = pl.validate_judgement(JudgeOut(verdict="refuted", reason="x", evidence_index=0, sentence_ids=[1]), ev)
    assert ok["verdict"] == "refuted" and "放宽到40岁" in ok["quote"]
    for bad in (JudgeOut(verdict="refuted", reason="x", evidence_index=0, sentence_ids=[9]),
                JudgeOut(verdict="refuted", reason="x", evidence_index=3, sentence_ids=[0]),
                JudgeOut(verdict="supported", reason="x")):
        assert pl.validate_judgement(bad, ev)["verdict"] == "unknown"


def test_audit_pipeline_mock():
    from server.pipeline import audit

    async def go():
        return [e async for e in audit.run("", "zhida", question="35岁程序员怎么办")]
    ev = asyncio.new_event_loop().run_until_complete(go())
    r = ev[-1]["report"]
    assert r["kind"] == "audit" and r["mode"] == "zhida" and r["stats"]["facts"] == 2
    by = {c["text"]: c for c in r["claims"]}
    assert by["这是最好的选择"]["verdict"]["label"] == "opinion"
    assert by["多数公务员岗位报考年龄上限为35周岁"]["verdict"]["label"] == "supported"
    assert by["多数公务员岗位报考年龄上限为35周岁"]["span"]  # 原文位置已定位，可高亮
    assert any(e["type"] == "claim" for e in ev)


def test_gold_set_wellformed():
    import json, pathlib
    g = json.loads((pathlib.Path(__file__).resolve().parents[1] / "eval/gold.json").read_text(encoding="utf-8"))
    assert len(g) >= 30 and len({x["id"] for x in g}) == len(g)
    assert {x["expected"] for x in g} == {"supported", "refuted", "outdated", "unknown"}


def test_reconcile_outdated_refuted_agree():
    from server.pipeline.run import reconcile
    a = {"verdict": "outdated", "reason": "r1", "evidence_index": 0, "quote": "q"}
    b = {"verdict": "refuted", "reason": "r2", "evidence_index": 1, "quote": "q2"}
    j, ag = reconcile(a, b)
    assert j["verdict"] == "outdated" and ag == "agree"
    j, ag = reconcile(b, a)
    assert j["verdict"] == "outdated" and ag == "agree"
    c = {"verdict": "supported", "reason": "r3", "evidence_index": 0, "quote": "q"}
    assert reconcile(a, c)[1] == "split"


def test_single_flight_merges_concurrent_requests():
    """同一话题的并发请求只跑一次流水线，且都收到完整事件流。"""
    import asyncio
    from server import main

    calls = {"n": 0}

    async def fake():
        calls["n"] += 1
        yield {"type": "step", "name": "a", "pct": 10, "msg": "x"}
        await asyncio.sleep(0.05)
        yield {"type": "done", "pct": 100, "report": {"id": "t%d" % calls["n"], "topic": "t"}}

    async def go():
        main.db.save_report = lambda *a, **k: None
        fs = [main._start_or_join("topic:zz", fake) for _ in range(5)]
        assert sum(1 for _, started in fs if started) == 1
        outs = []
        for f, _ in fs:
            outs.append([e["type"] async for e in main._follow(f)])
        return outs
    outs = asyncio.new_event_loop().run_until_complete(go())
    assert calls["n"] == 1 and all(o == ["step", "done"] for o in outs)


def test_mirror_pipeline_mock(monkeypatch):
    import asyncio
    from server import config
    from server.pipeline import mirror
    monkeypatch.setattr(config, "OAUTH_MOCK", True)

    async def go():
        return [e async for e in mirror.run("t")]
    ev = asyncio.new_event_loop().run_until_complete(go())
    r = ev[-1]["report"]
    assert r["kind"] == "mirror" and r["total"] == 12 and "diversity" in r and r["thin"]
    assert "token" not in str(r)


def test_oauth_session_and_pending(monkeypatch):
    from server import oauth
    n = oauth.new_pending()
    assert oauth.consume_pending(n) and not oauth.consume_pending(n) and not oauth.consume_pending(None)
    sid = oauth.create_session("tok", 3600, {"fullname": "x"})
    assert oauth.get_session(sid)["token"] == "tok"
    oauth.drop_session(sid)
    assert oauth.get_session(sid) is None


def test_rewrite_guard_rejects_new_numbers(monkeypatch):
    from server.pipeline import audit
    from server.pipeline.models import RewriteOut
    c = {"text": "该机型售价为17999元", "verdict": {"evidence": {"quote": "官网显示该机型起售价为9999元", "title": "官网", "url": "https://a.cn/x", "year": 2026}}}

    def fake(txt):
        async def f(*a, **k):
            return RewriteOut(text=txt)
        return f
    run = lambda: asyncio.new_event_loop().run_until_complete(audit.rewrite_for(c))  # noqa: E731
    monkeypatch.setattr(audit.llm, "chat_json", fake("该机型起售价为9999元"))
    assert run()["text"] == "该机型起售价为9999元"
    monkeypatch.setattr(audit.llm, "chat_json", fake("该机型起售价为8888元"))
    assert run() is None


def test_offline_eval_cases():
    from server import evalcases
    mh = evalcases.minhash_check()
    assert mh["false_merge"].startswith("0/") and mh["near_dup_rate"] >= 0.8
    eg = evalcases.entity_check()
    assert eg["match_passed"] == "8/8" and eg["mismatch_rate"] >= 0.8


def test_rerun_keeps_featured_flag():
    import importlib
    from server import db
    importlib.reload(db)  # 其他用例替换过 save_report，这里用原始实现
    rep = {"id": "keepflag0001", "topic": "t", "stats": {}, "conclusion": {}}
    db.save_report(rep, featured=1)
    db.save_report(rep)  # 访客重跑
    assert any(r["id"] == "keepflag0001" for r in db.list_reports(featured_only=True))
    db.set_featured("keepflag0001", 0)
    assert not any(r["id"] == "keepflag0001" for r in db.list_reports(featured_only=True))


def test_global_daily_cap(monkeypatch):
    from server import config, main
    monkeypatch.setattr(config, "GLOBAL_LIMIT_PER_DAY", 3)
    main._all_hits.clear()
    assert [main._limited("10.0.0.%d" % i) for i in range(5)] == [False, False, False, True, True]
    main._all_hits.clear()


def test_highlight_only_uses_credible_negative_claims():
    from server.main import pick_highlight

    def claim(i, label, conf, auth):
        return {"id": i, "text": "某说法" + i, "sources": [{}], "verdict": {"label": label, "confidence": {"level": conf},
                "evidence": {"quote": "原文", "title": "t", "year": 2026, "authority": auth, "url": "https://a.cn", "excerpt": {"text": "原文"}}}}
    rep = lambda *cs: [{"id": "r", "topic": "T", "stances": [{"claims": list(cs)}]}]  # noqa: E731
    assert pick_highlight(rep(claim("a", "supported", "high", 4), claim("b", "refuted", "low", 4), claim("c", "refuted", "high", 1))) is None
    assert pick_highlight(rep(claim("a", "refuted", "medium", 3), claim("b", "outdated", "high", 4)))["claim_id"] == "b"


def test_errors_shown_to_users_never_leak_internals():
    from server import llm, main, zhihu_api
    raw = llm.LLMError('external2 HTTP 500: {"error": "upstream down"}')
    for e in (raw, KeyError("choices"), zhihu_api.QuotaError(30001, "rate limited"), ConnectionError("http://10.0.0.1")):
        m = main.friendly(e)
        assert "稍后再试" in m and not any(x in m for x in ("HTTP", "choices", "rate", "external", "10.0"))
    assert main.friendly(RuntimeError("文字太短，至少需要 30 个字")) == "文字太短，至少需要 30 个字"


def test_service_failure_marks_report_partial(monkeypatch):
    """核查中途模型故障：不崩溃、如实标为不完整，避免坏结果被当成定论缓存。"""
    async def boom(*a, **k):
        raise RuntimeError("down")
    ok = collect("35岁程序员转行还有出路吗")[-1]["report"]
    assert not ok["stats"]["partial"]
    monkeypatch.setattr(pl, "judge_once", boom)
    r = collect("35岁程序员转行还有出路吗")[-1]["report"]
    assert r["stats"]["partial"] and r["stats"]["verified"] == r["stats"]["unknown"]


def test_refuted_must_survive_independent_review(monkeypatch):
    """「有反例」复核：论证不成立降为无法判断；复核故障保留原判但可信度压到低；其他判定不进复核。"""
    from server import llm
    from server.pipeline.models import ReviewOut
    text = "统计公报显示全国平均租金回报率约为百分之二。各城市差异较大。"
    ev = {"title": "t", "url": "https://a.cn", "text": text, "edit_time": 1700000000, "authority": 4, "cluster": 0}
    j = {"verdict": "refuted", "reason": "r", "evidence_index": 0, "quote": "统计公报显示全国平均租金回报率约为百分之二。"}

    def reviewer(rel):
        async def f(*a, **k):
            if rel is None:
                raise llm.LLMError("down")
            return ReviewOut(relation=rel)
        monkeypatch.setattr(llm, "chat_json", f)
        return asyncio.run(pl.review_refuted("部分城市回报率很高", j, ev))
    assert reviewer("contradicts")["verdict"] == "refuted" and reviewer("contradicts")["review"] == "passed"
    for rel in pl.REVIEW_WHY:
        r = reviewer(rel)
        assert r["verdict"] == "unknown" and r["evidence_index"] is None and "复核未通过" in r["reason"]
    assert reviewer(None)["verdict"] == "refuted" and reviewer(None)["review"] == "skipped"
    assert reviewer("乱写")["review"] == "skipped"


def test_review_result_is_recorded_in_report():
    cs = [c for s in collect("35岁程序员转行还有出路吗")[-1]["report"]["stances"] for c in s["claims"] if c["kind"] == "fact"]
    assert any(c["verdict"]["label"] == "refuted" for c in cs)
    for c in cs:
        assert (c["verdict"].get("review") == "passed") == (c["verdict"]["label"] == "refuted")


def test_client_ip_trusts_xff_only_from_loopback():
    from types import SimpleNamespace
    from server.main import _client_ip

    req_local = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"),
                                headers={"x-forwarded-for": "203.0.113.5, 10.0.0.1"})
    assert _client_ip(req_local) == "203.0.113.5"

    req_v6 = SimpleNamespace(client=SimpleNamespace(host="::1"),
                             headers={"x-real-ip": "198.51.100.9"})
    assert _client_ip(req_v6) == "198.51.100.9"

    # 非本机反代来源不信任伪造的 X-Forwarded-For
    req_remote = SimpleNamespace(client=SimpleNamespace(host="1.2.3.4"),
                                 headers={"x-forwarded-for": "9.9.9.9"})
    assert _client_ip(req_remote) == "1.2.3.4"


def test_head_root_and_featured_ttl_protection(monkeypatch):
    import importlib
    import json
    from fastapi.testclient import TestClient
    from server import db, main
    from server.pipeline import run as pipeline

    importlib.reload(db)
    monkeypatch.setattr(main, "db", db)
    client = TestClient(main.app)

    assert client.head("/").status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/api/health").json()["engine"] == main.config.ENGINE

    topic = "受保护的精选话题测试"
    rid = pipeline.report_id(topic)
    old_rep = {
        "id": rid, "topic": topic, "created_at": 1000, "mode": "topic", "engine": "r6.1",
        "stances": [], "flags": [], "conclusion": {"headline": "精选原结论", "bullets": []},
        "stats": {"partial": False, "sources": 1, "claims": 0, "facts": 0, "verified": 0},
    }
    db.save_report(old_rep, featured=1)

    called = {"n": 0}

    async def boom_run(_topic):
        called["n"] += 1
        yield {"type": "done", "pct": 100, "report": dict(old_rep, conclusion={"headline": "新结论", "bullets": []})}

    monkeypatch.setattr(main.pipeline, "run", boom_run)
    # 超过 24h TTL 的精选报告在普通访问时直接命中缓存，不被重跑覆盖
    resp = client.get("/api/analyze", params={"topic": topic})
    assert resp.status_code == 200
    events = [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]
    assert called["n"] == 0 and events[-1]["cached"] is True
    assert events[-1]["report"]["conclusion"]["headline"] == "精选原结论"

    # 显式 fresh=true 时允许刷新
    resp2 = client.get("/api/analyze", params={"topic": topic, "fresh": "true"})
    assert resp2.status_code == 200 and called["n"] == 1


def test_zhihu_api_30002_raises_quota_error_without_retry(monkeypatch):
    from server import config, zhihu_api

    calls = {"n": 0}

    class FakeResp:
        status_code = 200

        def json(self):
            return {"Code": 30002, "Message": "quota exceeded"}

    class FakeClient:
        async def get(self, *a, **k):
            calls["n"] += 1
            return FakeResp()

        async def post(self, *a, **k):
            calls["n"] += 1
            return FakeResp()

    monkeypatch.setattr(zhihu_api, "_locks", lambda: (asyncio.Semaphore(2), asyncio.Lock(), FakeClient()))
    monkeypatch.setattr(config, "ZHIHU_MOCK", False)

    async def go_get():
        try:
            await zhihu_api._throttled_get("/api/v1/content/zhihu_search", {"Query": "x"})
            return None
        except zhihu_api.QuotaError as e:
            return e

    err = asyncio.run(go_get())
    assert isinstance(err, zhihu_api.QuotaError) and err.code == 30002 and calls["n"] == 1

    async def go_zhida():
        try:
            await zhihu_api.zhida_answer("测试30002问题")
            return None
        except zhihu_api.QuotaError as e:
            return e

    err2 = asyncio.run(go_zhida())
    assert isinstance(err2, zhihu_api.QuotaError) and err2.code == 30002


def test_llm_think_mapping():
    from server import llm
    for fast_task in ("plan", "conclude", "advocate", "skeptic", "stance",
                      "audit_extract", "audit_conclude", "rewrite", "fav_profile", "rank"):
        assert llm.THINK.get(fast_task) is False
    for deep_task in ("judge", "review"):
        assert llm.THINK.get(deep_task) is True


def test_oauth_profile_rejects_http200_error_body(monkeypatch):
    import httpx
    from server import config, oauth

    monkeypatch.setattr(config, "OAUTH_MOCK", False)

    def make_client(payload):
        class FakeResp:
            status_code = 200

            def json(self):
                return payload

        class FakeAsyncClient:
            def __init__(self, *a, **k):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def get(self, *a, **k):
                return FakeResp()

        return FakeAsyncClient

    monkeypatch.setattr(httpx, "AsyncClient", make_client({"code": 404, "data": "User don't exist"}))
    failed = False
    try:
        asyncio.run(oauth.profile("tok"))
    except RuntimeError:
        failed = True
    assert failed

    monkeypatch.setattr(httpx, "AsyncClient", make_client({"uid": 123456, "fullname": "真实用户", "headline": "hi"}))
    u = asyncio.run(oauth.profile("tok"))
    assert u["fullname"] == "真实用户"
