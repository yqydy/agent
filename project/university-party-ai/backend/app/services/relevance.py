"""Local query expansion and passage scoring, independent of an optional remote reranker."""
import re

import jieba

from .. import db
from .document_scope import COHORT, EDITION, Scope

# Use bidirectional alternatives only when a whole term occurs in the request.
_ALIASES = (
    ("截止", "最晚", "期限", "截至"), ("报送", "上报", "提交"),
    ("材料", "资料", "档案"), ("转移", "转接", "转出"), ("办理", "手续"),
    ("保留", "暂留", "留校"), ("发函", "函调"), ("签收", "签字", "交接"),
    ("缴纳", "交纳", "缴费"), ("会议", "开会", "召开"), ("到场", "到会"),
    ("同意", "批准", "审批", "批复"), ("频率", "多久一次", "每月", "每年", "每季度"),
    ("任期", "一届"), ("纸质", "纸质版"), ("线上", "网上"), ("线下", "现场"),
)
_QUESTION = re.compile(r"请问|请告诉我|我想知道|如何|怎么|什么|哪个|哪些|多少|在哪|是否|为什么|能否|一般|通常|需要|具体|根据|按照|通知要求|历史版")
_TEMPORAL = re.compile(r"几月|哪天|时候|日期|时间|期限|多久|截止|何时|最晚|多长|几天|几次|多长时间|频率")
_DATE = re.compile(r"(?:\d+|[一二三四五六七八九十]+)(?:个)?(?:天|日|周|月|年|季度|学时)|每(?:年|月|周|季度)")


def focus(query: str, scope: Scope) -> str:
    text = EDITION.sub(" ", COHORT.sub(" ", query))
    for name in scope.schools:
        text = text.replace(name, " ")
    text = _QUESTION.sub(" ", text)
    return text.strip(" ：，。！？?") if len(re.sub(r"\W", "", text)) >= 2 else query


def alternatives(text: str) -> tuple[str, ...]:
    words = []
    for group in _ALIASES:
        if any(term in text for term in group):
            words.extend(term for term in group if term not in text)
    return tuple(dict.fromkeys(words))[:10]


class Scorer:
    def __init__(self, query: str, focused: str, expanded: tuple[str, ...]):
        self.expanded = expanded
        self.temporal = bool(_TEMPORAL.search(query))
        self.words = {w for w in jieba.cut(focused.lower()) if len(w) >= 2 and w.isalnum()}
        self.grams = {w for w in db.tokenize_for_fts(focused).split() if len(w) == 2}
        self.article = re.search(r"第[一二三四五六七八九十百零〇\d]+条", query)
        self.total = sum(min(len(w), 5) for w in self.words)

    def score(self, text: str) -> float:
        text = text.lower()
        exact = sum(min(len(w), 5) for w in self.words if w in text) / max(1, self.total)
        overlap = sum(w in text for w in self.grams) / max(1, len(self.grams))
        score = 0.56 * exact + 0.44 * overlap
        if self.expanded:
            score += min(0.12, sum(w in text for w in self.expanded) * 0.04)
        if self.temporal and _DATE.search(text):
            score += 0.1
        if self.article and self.article[0] in text:
            score += 0.35
        return min(1.0, score)
