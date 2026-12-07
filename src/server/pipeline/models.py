from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel


class PlanOut(BaseModel):
    topic: str
    queries: List[str]
    time_sensitive: bool = True


class ClaimOut(BaseModel):
    text: str
    kind: str = "fact"  # fact | opinion | emotion | prediction
    time_sensitive: bool = False
    query: str = ""  # 用于外部核查的短关键词
    source_ids: List[str]


class StanceItem(BaseModel):
    id: str
    label: str
    summary: str
    claims: List[ClaimOut]


class StanceOut(BaseModel):
    stances: List[StanceItem]
    roles: Dict[str, str] = {}  # sid -> practitioner|scholar|media|layperson|marketing


class PickOut(BaseModel):
    evidence_index: Optional[int] = None
    sentence_ids: List[int] = []  # 选中的句子编号，引用文字由程序按编号取出（必然逐字）
    note: str = ""


class JudgeOut(BaseModel):
    verdict: str  # supported | outdated | refuted | disputed | unknown
    reason: str
    evidence_index: Optional[int] = None
    sentence_ids: List[int] = []


class ConcOut(BaseModel):
    headline: str
    bullets: List[str]


class RankItem(BaseModel):
    title: str
    why: str


class RankOut(BaseModel):
    topics: List[RankItem]


class ReviewOut(BaseModel):
    why: str = ""
    relation: str = ""  # contradicts | absence | average | single_case | other_object | compatible


class AuditClaim(BaseModel):
    text: str
    kind: str = "fact"
    time_sensitive: bool = False
    query: str = ""
    quote: str = ""  # 从原文逐字复制的原句，用于在原文中定位高亮


class AuditOut(BaseModel):
    title: str
    claims: List[AuditClaim]


class FavItemOut(BaseModel):
    i: int
    topic: str = ""
    time_sensitive: bool = False
    claim: str = ""
    query: str = ""
    thin: bool = False


class FavOut(BaseModel):
    items: List[FavItemOut]


class RewriteOut(BaseModel):
    text: str = ""


class PremiseOption(BaseModel):
    id: str
    label: str


class PremiseDim(BaseModel):
    id: str
    label: str
    options: List[PremiseOption] = []


class PremiseRule(BaseModel):
    when: Dict[str, str]
    headline: str
    summary: str
    active_claims: List[str] = []
    inactive_claims: List[str] = []
    caution_claims: List[str] = []
    evidence_claim_id: str = ""


class PremiseOut(BaseModel):
    has_conditions: bool = False
    prompt: str = "按你的情况检验"
    dimensions: List[PremiseDim] = []
    rules: List[PremiseRule] = []
