"""外部来源质量分级（按域名）。用于排序、置信度，并直接剔除购物页、简历站等明显不能当证据的来源。
分级由人工整理，不是权威性的绝对判断，只在同一次取证内相对地决定「谁先被看到」。"""
from __future__ import annotations

from urllib.parse import urlparse

DROP = ("taobao.com", "tmall.com", "jd.com", "1688.com", "pinduoduo.com", "gerenjianli.com", "aliexpress.com")
DROP_WORDS = ("jianli",)  # 简历站域名花样多，按主机名关键词剔除
TIER4 = ("gov.cn", "edu.cn", "xinhuanet.com", "news.cn", "people.com.cn", "cctv.com", "cnr.cn", "chinadaily.com.cn",
         "nature.com", "science.org", "who.int", "nasa.gov", "ncbi.nlm.nih.gov", "un.org", "stats.gov.cn")
TIER3 = ("bjnews.com.cn", "bjd.com.cn", "thepaper.cn", "caixin.com", "yicai.com", "nbd.com.cn", "cnfin.com", "stdaily.com", "cyol.com",
         "ctdsb.net", "jiemian.com", "infzm.com", "gmw.cn", "21jingji.com", "cs.com.cn", "zqrb.cn", "eastmoney.com",
         "reuters.com", "bbc.com", "36kr.com", "ithome.com", "ifeng.com", "cls.cn", "wallstreetcn.com", "sciencenet.cn",
         "guokr.com", "cnki.net", "gzdaily.com", "chinanews.com.cn", "legaldaily.com.cn", "zhonghuawang.com")
TIER1 = ("om.qq.com", "user.guancha.cn", "b2bwiki.baidu.com", "smzdm.com", "baijiahao.baidu.com", "toutiao.com", "mp.weixin.qq.com", "douban.com", "tieba.baidu.com",
         "csdn.net", "bilibili.com", "xiaohongshu.com", "weibo.com", "sohu.com/a")


def _host(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except Exception:
        return ""


def _hit(url: str, host: str, keys) -> bool:
    """按域名后缀匹配（含子域）。不能用子串：否则 sputniknews.cn 会命中 news.cn、bjd.com.cn 会命中 jd.com。
    键里带路径的（如 sohu.com/a）再比对路径前缀。"""
    for k in keys:
        dom, _, path = k.partition("/")
        if (host == dom or host.endswith("." + dom)) and (not path or urlparse(url).path.startswith("/" + path)):
            return True
    return False


def tier(url: str) -> int:
    """0=剔除，1=自媒体/社区，2=一般门户与网站，3=主流媒体与专业机构，4=官方与学术。"""
    u, h = (url or "").lower(), _host(url)
    if _hit(u, h, DROP) or any(w in h for w in DROP_WORDS):
        return 0
    if _hit(u, h, TIER4):
        return 4
    if _hit(u, h, TIER3):
        return 3
    if _hit(u, h, TIER1):
        return 1
    return 2
