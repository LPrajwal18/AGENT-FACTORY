"""Redact secrets, emails and personal data before text reaches a model or the vector store.

shortcut: regex rules only (no Presidio NER), so personal names and street addresses pass through; add Presidio
if the owner ingests customer data.
"""

from __future__ import annotations

import re

_SECRETS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(r"\b(?:sk|pk|rk)-(?:ant-|proj-|or-)?[A-Za-z0-9_-]{16,}"),  # OpenAI, Anthropic, OpenRouter, Stripe
    re.compile(r"\b(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bxox[abprse]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b|\bya29\.[0-9A-Za-z_-]{20,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),  # JWT
]
_BEARER = re.compile(r"(\b(?:Bearer|Basic|token)\s+)[A-Za-z0-9._~+/=-]{12,}", re.I)
_ASSIGN = re.compile(r"""((?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|client[_-]?secret)["']?\s*[:=]\s*["']?)[^\s"',;]{4,}""", re.I)
_URL_PW = re.compile(r"(\b[a-z][a-z0-9+.-]*://[^\s:/@]+:)[^\s@/]+(@)", re.I)
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_DIGITS = re.compile(r"(?<![\w.])\+?\d[\d \-().]{8,22}\d(?![\w.])")


def _luhn(d: str) -> bool:
    s = sum(int(c) if i % 2 == 0 else (int(c) * 2 - 9 if int(c) > 4 else int(c) * 2) for i, c in enumerate(reversed(d)))
    return s % 10 == 0


def _number(m: re.Match) -> str:
    raw = m.group(0)
    d = re.sub(r"\D", "", raw)
    if 13 <= len(d) <= 19 and d[0] in "3456" and _luhn(d):
        return "[CARD]"
    formatted = raw.startswith("+") or not raw.isdigit()  # bare long digit runs are usually ids/timestamps
    if 10 <= len(d) <= 15 and (formatted or len(d) == 10) and not re.match(r"\d{4}-\d{2}-\d{2}", raw):
        return "[PHONE]"
    return raw


def redact(text: str) -> str:
    for r in _SECRETS:
        text = r.sub("[SECRET]", text)
    text = _BEARER.sub(r"\1[SECRET]", text)
    text = _ASSIGN.sub(r"\1[SECRET]", text)
    text = _URL_PW.sub(r"\1[SECRET]\2", text)
    text = _EMAIL.sub("[EMAIL]", text)
    text = _SSN.sub("[ID]", text)
    return _DIGITS.sub(_number, text)
