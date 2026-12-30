"""Skill 5：检索版本化文案词库，保留原文命中位置和语境。"""

import re
import unicodedata
from dataclasses import dataclass

from listing_review.models import Finding


_FIELDS = ("title", "description")
_SEPARATORS = frozenset("-_‐‑‒–—·•/\u200b\u200c\u200d\ufeff")
_QUOTES = {"「": "」", "『": "』", "“": "”", "‘": "’", "《": "》", '"': '"', "'": "'"}
_QUOTE_BOUNDARIES = frozenset("。！？!?；;\r\n" + "".join(_QUOTES) + "".join(_QUOTES.values()))
_NEGATION = re.compile(
    r"(?:不(?:是|代表|等于|宣称|承诺|保证|具备|具有|使用|能|会|可)?|"
    r"并非|没有|无法(?:保证|承诺)?|不得(?:宣称|使用)?|禁止(?:宣称|使用)?|"
    r"避免(?:宣称|使用)?|不能(?:宣称|承诺|保证)?)\Z"
)
_QUALIFICATION = re.compile(r"^(?:认证|资质|证书|许可|标准|奖项|赛事|竞赛|实验室|检测机构|项目|称号|备案|名录)")


@dataclass(frozen=True)
class CopyMatch:
    finding: Finding
    needs_review: bool


@dataclass(frozen=True)
class CopyInspection:
    matches: tuple[CopyMatch, ...]
    missing_fields: tuple[str, ...]
    lexicon_available: bool

    @property
    def findings(self) -> tuple[Finding, ...]:
        return tuple(match.finding for match in self.matches)

    @property
    def confirmed_count(self) -> int:
        return sum(not match.needs_review for match in self.matches)


def _normalized_text(text: str) -> tuple[str, list[int]]:
    characters, offsets = [], []
    for offset, original in enumerate(text):
        for character in unicodedata.normalize("NFKC", original).casefold():
            if character in _SEPARATORS or (character.isspace() and character not in "\r\n\u2028\u2029"):
                continue
            characters.append(character)
            offsets.append(offset)
    return "".join(characters), offsets


def _prepare_terms(terms: object) -> list[tuple[dict, str]]:
    if not isinstance(terms, list) or not terms:
        return []

    prepared = []
    seen_ids = set()
    for term in terms:
        if not isinstance(term, dict) or not all(
            isinstance(term.get(key), str) and term[key].strip() for key in ("id", "text", "message")
        ):
            return []
        rule_id = term["id"]
        needle, _ = _normalized_text(term["text"])
        if not re.fullmatch(r"COPY-[0-9]+", rule_id) or rule_id in seen_ids or not needle.strip():
            return []
        seen_ids.add(rule_id)
        prepared.append((term, needle))
    return prepared


def _context_reason(text: str, start: int, end: int, needle: str) -> str | None:
    before = unicodedata.normalize("NFKC", text[max(0, start - 20):start]).rstrip(" \t")
    after = unicodedata.normalize("NFKC", text[end:end + 20]).lstrip(" \t")
    for opening, closing in _QUOTES.items():
        _, left_quote, prefix = before.rpartition(opening)
        suffix, right_quote, _ = after.partition(closing)
        if left_quote and right_quote and _QUOTE_BOUNDARIES.isdisjoint(prefix + suffix):
            return "命中词出现在引文中，需核对引用对象和完整句意"
    if _NEGATION.search(before):
        return "命中词前有否定或限制措辞，需核对其作用范围"
    if needle == "国家级" and _QUALIFICATION.match(after):
        return "命中词可能描述具体资质或称号，需核验凭证和适用范围"
    return None


def analyze_copy(context: dict, rules: dict) -> CopyInspection:
    """只读取原始标题、详情及该次执行的文案规则快照。"""
    context = context if isinstance(context, dict) else {}
    fields = {field: context.get(field) for field in _FIELDS}
    missing = tuple(field for field, text in fields.items() if not isinstance(text, str) or not text.strip())
    terms = _prepare_terms(rules.get("copy_terms") if isinstance(rules, dict) else None)
    matches = []
    for field, text in fields.items():
        if field in missing or not terms:
            continue
        normalized, offsets = _normalized_text(text)
        field_matches = []
        for term, needle in terms:
            for match in re.finditer(re.escape(needle), normalized):
                start = offsets[match.start()]
                end = offsets[match.end() - 1] + 1
                context_reason = _context_reason(text, start, end, needle)
                if context_reason:
                    message = f"{term['message']}。{context_reason}。可提交完整原文与相关证明，申请人工复核。"
                else:
                    advice = term.get("suggestion") or "改为可核验的客观描述，并补充相关依据"
                    message = f"{term['message']}。建议{advice}。"
                finding = Finding(term["id"], f"{field}:{start}", text[start:end], message)
                field_matches.append((start, CopyMatch(finding, context_reason is not None)))
        field_matches.sort(key=lambda entry: entry[0])
        matches.extend(match for _, match in field_matches)
    return CopyInspection(tuple(matches), missing, bool(terms))


def inspect_copy(context: dict, rules: dict) -> tuple[Finding, ...]:
    """保留原有证据查询接口。"""
    return analyze_copy(context, rules).findings
