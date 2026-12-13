"""Masks personal identifiers on the laptop before any text is sent to a cloud AI provider.

Regex-based: catches structured identifiers reliably (Aadhaar, ABHA, PAN, phone, email, bank,
GPS, DOB) and labelled names ("Name: ...", "Smt. ..."). Unlabelled names in free text can slip
through - which is why spreadsheets of people are never read cell-by-cell (see extract.py).
"""
from __future__ import annotations

import re
from collections import Counter

_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
      [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
      [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
      [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
      [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
      [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def verhoeff_ok(num: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(num)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


NAME_LABEL = (r"(?:name|naam|patient(?: name)?|beneficiary(?: name)?|father'?s? name|husband'?s? name|"
              r"mother'?s? name|guardian(?: name)?|respondent|participant|नाम)")
HONORIFIC = r"(?:Shri|Smt|Sri|Kumari|Km|Mr|Mrs|Ms|Miss)\.?"

PATTERNS = [
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    ("ABHA", re.compile(r"\b\d{2}-\d{4}-\d{4}-\d{4}\b")),
    ("ABHA", re.compile(r"\b[\w.]{3,}@(?:abdm|sbx)\b", re.I)),
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    ("IFSC", re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")),
    ("GPS", re.compile(r"\b-?\d{1,2}\.\d{4,},\s*-?\d{1,3}\.\d{4,}\b")),
    ("DOB", re.compile(r"(?i)\b(?:dob|d\.o\.b\.?|date of birth|birth date)\s*[:\-]?\s*\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}")),
    ("BANK_AC", re.compile(r"(?i)\b(?:a/?c|account)\s*(?:no\.?|number|#)?\s*[:\-]?\s*\d{9,18}\b")),
    ("NIKSHAY_ID", re.compile(r"(?i)\bnikshay\s*(?:id|no\.?)\s*[:\-]?\s*\d{6,12}\b")),
]

AADHAAR = re.compile(r"(?<!\d)(\d{4})[ -]?(\d{4})[ -]?(\d{4})(?!\d)")
PHONE = re.compile(r"(?<![\d])(?:\+?91[\s-]?|0)?([6-9]\d{4})[\s-]?(\d{5})(?![\d])")
LABELLED_NAME = re.compile(r"(\b(?i:" + NAME_LABEL + r")\s*[:\-]\s*)([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,3})")
HONORIFIC_NAME = re.compile(r"\b" + HONORIFIC + r"\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})")


def mask_text(text: str, keep_domains=("piramalfoundation.org", "piramal.com"), counter: Counter | None = None) -> str:
    """Return text with identifiers replaced by [TYPE] tags. counter (optional) tallies masks."""
    if not text:
        return text
    c = counter if counter is not None else Counter()

    def sub(tag):
        def f(m):
            c[tag] += 1
            return f"[{tag}]"
        return f

    def email_sub(m):
        e = m.group(0)
        if any(e.lower().endswith("@" + d) for d in keep_domains):
            return e  # organisational contact addresses are not beneficiary data and help fill Owner/Grievance fields
        c["EMAIL"] += 1
        return "[EMAIL]"

    out = text
    for tag, pat in PATTERNS:
        out = pat.sub(email_sub if tag == "EMAIL" else sub(tag), out)

    def aadhaar_sub(m):
        num = "".join(m.groups())
        if num[0] in "01" or not verhoeff_ok(num):
            return m.group(0)
        c["AADHAAR"] += 1
        return "[AADHAAR]"

    out = AADHAAR.sub(aadhaar_sub, out)

    def phone_sub(m):
        # toll-free/helpline numbers (1800-, 104, 14xxx) never match: mobiles start 6-9 and have 10 digits
        c["PHONE"] += 1
        return "[PHONE]"

    out = PHONE.sub(phone_sub, out)

    def name_sub(m):
        c["NAME"] += 1
        return m.group(1) + "[NAME]"

    out = LABELLED_NAME.sub(name_sub, out)

    def hon_sub(m):
        c["NAME"] += 1
        return "[NAME]"

    out = HONORIFIC_NAME.sub(hon_sub, out)
    return out
