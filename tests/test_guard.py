import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from server.pipeline import independence, quoteguard  # noqa: E402


def test_quote_found_ignoring_punct_and_width():
    text = "调研发现，架构师与技术管理岗位的招聘年龄上限普遍放宽到 40至45岁。"
    span = quoteguard.locate("招聘年龄上限普遍放宽到40至45岁", text)
    assert span and text[span[0]:span[1]].startswith("招聘年龄")
    ex = quoteguard.excerpt(text, span, pad=5)
    assert ex["text"][ex["hl"][0]:ex["hl"][1]].replace(" ", "").endswith("45岁")


def test_fake_or_short_quote_rejected():
    text = "多数公务员岗位报考年龄上限为35周岁"
    assert quoteguard.locate("官方明确禁止裁员三十五岁以上员工", text) is None
    assert quoteguard.locate("35周岁", text) is None  # 太短，不接受


def test_independence_clusters_rewrites():
    a = "欧盟包装法将于2026年8月生效，未完成EPR注册的跨境卖家将面临下架和最高年营收百分之六的罚款，卖家需要尽快自查包装合规。"
    b = "欧盟包装法将于2026年8月生效，未完成EPR注册的卖家将面临下架以及最高年营收百分之六的罚款，跨境卖家要尽快自查包装合规。"
    c = "我在深圳做了八年外贸，最大的体会是客户关系比价格重要，信用证条款一定要逐条核对，别被低价订单冲昏头脑。"
    ids = independence.cluster([a, b, c])
    assert ids[0] == ids[1] != ids[2]


def test_sentence_selection_is_verbatim():
    text = "第一句是背景介绍。第二句才是关键数据：占比约18%。好。第三句补充说明情况。"
    sents = quoteguard.split_sentences(text)
    assert len(sents) == 3 and sents[1].startswith("第二句")  # 过短的「好。」并入前一句
    q = quoteguard.quote_from_ids(text, [1])
    assert q and quoteguard.locate(q, text)
    assert quoteguard.quote_from_ids(text, [7]) is None


def test_entity_mismatch_downgraded():
    from server.pipeline.models import JudgeOut
    from server.pipeline.run import validate_judgement, named_entities
    text = "上海老陈面馆单日营收8700元，年营业额约300万元。这是第二句话，用来凑够长度。"
    ev = [{"text": text}]
    j = JudgeOut(verdict="refuted", reason="x", evidence_index=0, sentence_ids=[0])
    claim = "上海一家名叫「老陈记」的面馆2023年营业额达到2.8亿元"
    assert named_entities(claim) == ["老陈记"]
    assert validate_judgement(j, ev, claim)["verdict"] == "unknown"
    assert validate_judgement(j, ev, "上海一家名叫「老陈面馆」的面馆营业额很高")["verdict"] == "refuted"


def test_non_adjacent_quote_is_verified_per_part():
    from server.pipeline import quoteguard as Q
    text = "第一句是关于拿破仑身高的描述。中间这句无关紧要的话。第三句说明他的身高约一点六九米。结尾一句话。"
    q = Q.quote_from_ids(text, [0, 2])
    assert Q.SEP in q and Q.locate(q, text) == Q.locate("第一句是关于拿破仑身高的描述。", text)
    assert Q.locate("第三句说明他的身高约一点六九米。" + Q.SEP + "第一句是关于拿破仑身高的描述。", text) is None  # 顺序必须对
    assert Q.locate("第一句是关于拿破仑身高的描述。" + Q.SEP + "编造的第二处内容在原文并不存在。", text) is None


def test_source_tiers():
    from server.pipeline.sources import tier
    assert tier("https://bk.taobao.com/x") == 0 and tier("https://www.gerenjianli.com/a") == 0
    assert tier("https://www.stats.gov.cn/a") == 4 and tier("https://www.bjnews.com.cn/a") == 3
    assert tier("https://post.smzdm.com/p/1") == 1 and tier("https://example.com/a") == 2


def test_source_tiers_match_domain_suffix_not_substring():
    from server.pipeline.sources import tier
    assert tier("https://sputniknews.cn/a") == 2 and tier("https://www.hinews.cn/a") == 2  # 不是 news.cn
    assert tier("https://www.news.cn/a") == 4 and tier("http://news.cnhubei.com/a") == 2
    assert tier("https://news.bjd.com.cn/a") == 3  # 北京日报，不是 jd.com
    assert tier("https://item.jd.com/1") == 0 and tier("https://www.51jianli.cn/a") == 0
    assert tier("https://www.sohu.com/a/123") == 1 and tier("https://www.sohu.com/") == 2
    assert tier("https://evil.example/?u=gov.cn") == 2


def test_quote_numbers_must_match_exactly():
    text = "全国劳动力人口平均年龄从1985年的32.25岁上升到2022年的39.72岁。"
    assert quoteguard.locate("平均年龄从1985年的32.25岁上升到2022年的39.72岁", text)
    assert quoteguard.locate("平均年龄从1985年的３２．２５岁，上升到2022年的39.72岁", text)  # 全角与标点差异放行
    assert quoteguard.locate("平均年龄从1985年的3.225岁上升到2022年的39.72岁", text) is None
    assert quoteguard.locate("985年的32.25岁上升到2022年的39.72岁", text) is None  # 截断半个数字
    assert quoteguard.explain("平均年龄从1985年的3.225岁上升到2022年", text)["ok"] is False


def test_plain_reason_removes_prompt_jargon():
    from server.pipeline.run import plain_reason
    assert plain_reason("并非45岁，claim不实。evidence 2 显示") == "并非45岁，该说法不实。证据 显示"
    assert plain_reason("证据5说的是国考，证据2026年才更新") == "证据说的是国考，证据2026年才更新"
