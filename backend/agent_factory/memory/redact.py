"""Redact secrets, emails and personal data before text reaches a model or the vector store.

Regexes catch secrets, emails, phones, cards, ids and street addresses; spaCy's local NER (en_core_web_sm)
catches person names. Without spaCy installed names pass through and a warning is logged once.
"""

from __future__ import annotations

import logging
import math
import re

log = logging.getLogger(__name__)
_nlp = None

_SECRETS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(r"\b(?:sk|pk|rk)-(?:ant-|proj-|or-)?[A-Za-z0-9_-]{16,}"),  # OpenAI, Anthropic, OpenRouter
    re.compile(r"\b(?:(?:sk|pk|rk)_(?:live|test)|whsec)_[A-Za-z0-9]{10,}"),  # Stripe
    re.compile(r"\b(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bxox[abprse]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b|\bya29\.[0-9A-Za-z_-]{20,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),  # JWT
]
_BEARER = re.compile(r"(\b(?:Bearer|Basic|token)\s+)[A-Za-z0-9._~+/=-]{12,}", re.I)
# a name ending in a secret word (STRIPE_SECRET_KEY=, GITHUB_TOKEN:, db_password=, SECRET_KEY_BASE=) keeps its name;
# its value is redacted if the name is a password or the value looks like a secret (see _secretish)
_ASSIGN = re.compile(r"""(\b(\w*(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|_key)"""
                     r"""(?:_\w+)?)["']?\s*[:=]\s*["']?)([^\s"',;]{4,})""", re.I)


def _entropy(s: str) -> float:
    return -sum(s.count(c) / len(s) * math.log2(s.count(c) / len(s)) for c in set(s))


def _secretish(v: str) -> bool:
    """Random-looking: mixed case + digits, or long with letters, digits and high entropy. `name1`, `created_at` pass."""
    if len(v) < 8 or v.startswith("["):
        return False
    lower, upper, digit = (any(f(c) for c in v) for f in (str.islower, str.isupper, str.isdigit))
    return (lower and upper and digit) or (len(v) >= 16 and digit and (lower or upper) and _entropy(v) >= 3.5)


def _assign(m: re.Match) -> str:
    password = re.search(r"pass|pwd", m.group(2), re.I)
    return m.group(1) + "[SECRET]" if password or _secretish(m.group(3)) else m.group(0)
_URL_PW = re.compile(r"(\b[a-z][a-z0-9+.-]*://[^\s:/@]+:)[^\s@/]+(@)", re.I)
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_STREET = re.compile(r"\b\d{1,5}[A-Za-z]?,?\s+(?:[A-Z][\w.'-]*\s+){1,4}(?:Street|St|Road|Rd|Avenue|Ave|Boulevard|Blvd|"
                     r"Lane|Ln|Drive|Dr|Court|Ct|Way|Place|Pl|Terrace|Highway|Hwy|Nagar|Marg|Layout|Cross|Main)\b\.?"
                     r"(?:,?\s*(?:Apt|Suite|Unit|Flat|#)\.?\s*\w+)?")
# a trailing sentence period is fine; a decimal point on either side is not
_DIGITS = re.compile(r"(?<!\w)(?<!\d\.)\+?\(?\d[\d \-().]{8,22}\d(?!\w)(?!\.\d)")


def _luhn(d: str) -> bool:
    s = sum(int(c) if i % 2 == 0 else (int(c) * 2 - 9 if int(c) > 4 else int(c) * 2) for i, c in enumerate(reversed(d)))
    return s % 10 == 0


def _number(m: re.Match) -> str:
    raw = m.group(0)
    d = re.sub(r"\D", "", raw)
    if 13 <= len(d) <= 19 and d[0] in "3456" and _luhn(d):
        return "[CARD]"
    if raw.count(".") == 1 and not raw.startswith("+"):  # a decimal number, not 415.555.0100
        return raw
    formatted = raw.startswith("+") or not raw.isdigit()  # bare long digit runs are usually ids/timestamps
    if 10 <= len(d) <= 15 and (formatted or len(d) == 10) and not re.match(r"\d{4}-\d{2}-\d{2}", raw):
        return "[PHONE]"
    return raw


def redact(text: str) -> str:
    for r in _SECRETS:
        text = r.sub("[SECRET]", text)
    text = _BEARER.sub(r"\1[SECRET]", text)
    text = _ASSIGN.sub(_assign, text)
    text = _URL_PW.sub(r"\1[SECRET]\2", text)
    text = _EMAIL.sub("[EMAIL]", text)
    text = _SSN.sub("[ID]", text)
    text = _STREET.sub("[ADDRESS]", text)
    return _names(_DIGITS.sub(_number, text))


def _names(text: str) -> str:
    global _nlp
    if _nlp is None:
        try:
            import spacy
            _nlp = spacy.load("en_core_web_sm", disable=["parser", "lemmatizer"])
        except (ImportError, OSError):
            log.warning("spaCy/en_core_web_sm missing: person names are not redacted")
            _nlp = False
    if not _nlp:
        return text
    for e in reversed(_nlp(text).ents):
        if e.label_ == "PERSON" and "[" not in e.text:
            text = text[:e.start_char] + "[NAME]" + text[e.end_char:]
    return text
