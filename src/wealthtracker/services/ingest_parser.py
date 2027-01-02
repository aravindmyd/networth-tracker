"""Deterministic Indian bank email/SMS parser with hard-drop security filtering.

Runs strictly in memory using Python stdlib only. Messages containing OTPs, PINs, CVVs,
verification codes, password resets, or login alerts are dropped immediately before any
logging or database persistence.
"""

from __future__ import annotations

import hashlib
import html
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from typing import Literal

Direction = Literal["debit", "credit"]
Confidence = Literal["high", "medium", "low"]
PaymentMethod = Literal["upi", "credit_card", "debit_card", "bank_transfer", "cash", "other"]

# Hard-drop security filter: matched messages MUST NEVER be persisted or logged.
_SECURITY_DROP_RE = re.compile(
    r"(?:"
    r"\botp\b"
    r"|one[\s-]*time\s+(?:password|passcode|pin|code)"
    r"|verification\s+code"
    r"|security\s+code"
    r"|auth(?:entication)?\s+code"
    r"|\bcvv\b"
    r"|\bcvc\b"
    r"|\batm\s+pin\b"
    r"|\bmpin\b"
    r"|\btpin\b"
    r"|\bupi\s+pin\b"
    r"|reset\s+(?:your\s+)?password"
    r"|password\s+reset"
    r"|forgot\s+password"
    r"|login\s+(?:alert|attempt|notification|otp)"
    r"|sign[\s-]*in\s+(?:alert|attempt|code|detected)"
    r"|new\s+(?:device|login|sign[\s-]*in)"
    r"|do\s+not\s+share\s+(?:this|your)\s+(?:otp|code|pin)"
    r")",
    re.IGNORECASE,
)

# Non-transaction noise filter: drop promotional / mandate-only / balance-only alerts.
_NOISE_RE = re.compile(
    r"(?:"
    r"available\s+balance\s+is\s+(?:rs\.?|inr|₹)"
    r"|total\s+balance\s+is\s+(?:rs\.?|inr|₹)"
    r"|statement\s+is\s+generated"
    r"|statement\s+for\s+your\s+card"
    r"|e-statement\s+is\s+ready"
    r"|upcoming\s+auto[\s-]*debit"
    r"|mandate\s+(?:created|registered|modified|scheduled)"
    r"|pre[\s-]*approved\s+(?:loan|card|offer)"
    r"|apply\s+now"
    r"|cashback\s+offer"
    r")",
    re.IGNORECASE,
)

_TXN_ACTION_RE = re.compile(
    r"\b(?:"
    r"debited|spent|paid|withdrawn|sent|charged|purchase|txn|transaction|"
    r"credited|received|deposited|refund(?:ed)?|reversed|cashback\s+credited"
    r")\b",
    re.IGNORECASE,
)

_DEBIT_RE = re.compile(
    r"\b(?:debited|spent|paid|withdrawn|sent|charged|purchase|deducted|auto[\s-]*debited)\b",
    re.IGNORECASE,
)
_CREDIT_RE = re.compile(
    r"\b(?:credited|received|deposited|refund(?:ed)?|reversed|credit(?:ed)?\s+to)\b",
    re.IGNORECASE,
)

# Currency + Indian/Western comma-formatted amount.
_AMOUNT_RE = re.compile(
    r"(?:rs\.?|inr|₹)\s*([0-9]{1,3}(?:,[0-9]{2,3})*(?:\.[0-9]{1,2})?|[0-9]+(?:\.[0-9]{1,2})?)",
    re.IGNORECASE,
)

# Last 4 digits hints (account / card numbers).
_ACCOUNT_HINT_PATTERNS = (
    re.compile(
        r"(?:a/c|acct|account|card|ending|xx|x{2,}|\*{2,})[\s:.*#\-xX]*?(\d{4})\b",
        re.IGNORECASE,
    ),
    re.compile(r"(?:[xX*]{2,})(\d{4})\b"),
)

# Date patterns commonly used in Indian bank alerts.
_DATE_DMY_NUM_RE = re.compile(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})\b")
_DATE_DMY_MON_RE = re.compile(
    r"\b(\d{1,2})[\s\-/]*(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*[\s\-/,]*(\d{2,4})\b",
    re.IGNORECASE,
)
_DATE_YMD_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")

_MONTH_MAP = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "sept": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}

# Known Indian banks/issuers (including DLT SMS sender IDs). Order matters: CRED before generic card/UPI.
_BANK_DETECTORS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("CRED", re.compile(r"\bcred\b|cred\.club|credcl", re.IGNORECASE)),
    ("HDFC", re.compile(r"\bhdfc\b|hdfcbank|hdfcbk|hdfccb", re.IGNORECASE)),
    ("ICICI", re.compile(r"\bicici\b|icicibank|icicib", re.IGNORECASE)),
    (
        "SBI",
        re.compile(
            r"\bsbi\b|state\s+bank\s+of\s+india|onlinesbi|sbiinb|sbipsg|cbssbi|sbicrd",
            re.IGNORECASE,
        ),
    ),
    ("Axis", re.compile(r"\baxis\s*bank\b|axisbank|axisbk", re.IGNORECASE)),
    ("Kotak", re.compile(r"\bkotak\b|kotak\s+mahindra|kotakb", re.IGNORECASE)),
    ("Amex", re.compile(r"\bamex\b|american\s+express|amexin", re.IGNORECASE)),
)

# Merchant extraction patterns (ordered from most specific to generic).
_MERCHANT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:to\s+vpa|vpa)\s+([a-zA-Z0-9._\-]+@[a-zA-Z0-9._\-]+)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:spent|charged|purchase|txn|transaction)\b.{0,80}?\bat\s+([A-Za-z0-9&'.,/\-\s]{2,60}?)"
        r"(?:\s+(?:on|dated|for|via|using|from|avl|avail|ref|info|bal|if)\b|[.;,]|$)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\binfo\s*[:\-]\s*(?:upi/[a-z0-9]+/)?([A-Za-z0-9&'.,/\-\s]{2,60}?)"
        r"(?:\s+(?:on|dated|avl|avail|ref|bal)\b|[.;]|$)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:paid\s+to|transferred\s+to|sent\s+to|towards|favoring|in\s+favour\s+of)\s+"
        r"([A-Za-z0-9&'.,@/\-\s]{2,60}?)"
        r"(?:\s+(?:on|dated|via|using|from|avl|avail|ref|upi|bal|if)\b|[.;,]|$)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bat\s+([A-Za-z0-9&'.,/\-\s]{2,50}?)"
        r"(?:\s+(?:on|dated|for|via|using|from|avl|avail|ref|bal|if)\b|[.;,]|$)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:received\s+from|credited\s+by|from)\s+([A-Za-z0-9&'.,@/\-\s]{2,60}?)"
        r"(?:\s+(?:on|dated|via|using|to|avl|avail|ref|upi|bal|if)\b|[.;,]|$)",
        re.IGNORECASE,
    ),
)

_LONG_DIGIT_RUN_RE = re.compile(r"\d{5,}")
_WS_RE = re.compile(r"\s+")
_NORMALIZE_MERCHANT_RE = re.compile(r"[^a-z0-9]+")


class _HTMLTextExtractor(HTMLParser):
    """Safe stdlib HTML-to-text converter ignoring script/style/head contents."""

    _SKIP_TAGS = frozenset({"script", "style", "head", "noscript"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        if lower in self._SKIP_TAGS:
            self._skip_depth += 1
        elif self._skip_depth == 0 and lower in {"br", "p", "div", "tr", "td", "li", "h1", "h2", "h3"}:
            self._parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif self._skip_depth == 0 and lower in {"p", "div", "tr", "li", "h1", "h2", "h3"}:
            self._parts.append(" ")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data:
            self._parts.append(data)

    def get_text(self) -> str:
        return _WS_RE.sub(" ", "".join(self._parts)).strip()


def html_to_text(raw_html: str) -> str:
    """Convert HTML email body to compact plain text using stdlib html.parser."""
    if not raw_html:
        return ""
    parser = _HTMLTextExtractor()
    parser.feed(raw_html)
    parser.close()
    text = html.unescape(parser.get_text())
    return _WS_RE.sub(" ", text).strip()


def is_security_message(subject: str | None, body: str) -> bool:
    """Return True if the message looks like an OTP/PIN/CVV/password/login alert."""
    combined = f"{subject or ''}\n{body}"
    return bool(_SECURITY_DROP_RE.search(combined))


def parse_inr_amount_paise(text: str) -> int | None:
    """Parse first INR amount (Rs./INR/₹ with Indian lakh/crore or western commas) to paise."""
    for match in _AMOUNT_RE.finditer(text):
        raw_num = match.group(1).replace(",", "")
        try:
            rupees = Decimal(raw_num)
        except InvalidOperation:
            continue
        paise = int((rupees * 100).to_integral_value())
        if paise > 0:
            return paise
    return None


def _parse_year(raw_year: str) -> int:
    year = int(raw_year)
    if year < 100:
        return 2000 + year
    return year


def parse_transaction_date(text: str, *, fallback_date: date | None = None) -> date:
    """Extract a transaction date from alert text, falling back to fallback_date or today."""
    for match in _DATE_DMY_MON_RE.finditer(text):
        day = int(match.group(1))
        month = _MONTH_MAP.get(match.group(2).lower())
        year = _parse_year(match.group(3))
        if month is not None:
            try:
                return date(year, month, day)
            except ValueError:
                pass

    for match in _DATE_YMD_RE.finditer(text):
        year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
        try:
            return date(year, month, day)
        except ValueError:
            pass

    for match in _DATE_DMY_NUM_RE.finditer(text):
        day, month, year = int(match.group(1)), int(match.group(2)), _parse_year(match.group(3))
        try:
            return date(year, month, day)
        except ValueError:
            pass

    if fallback_date is not None:
        return fallback_date
    return datetime.now().date()


def detect_bank(sender: str | None, subject: str | None, body: str) -> str | None:
    """Identify Indian bank/issuer name from sender, subject, and body."""
    combined = f"{sender or ''}\n{subject or ''}\n{body}"
    for bank_name, pattern in _BANK_DETECTORS:
        if pattern.search(combined):
            return bank_name
    return None


def extract_account_hint(text: str) -> str | None:
    """Extract only the last 4 digits of an account or card number."""
    for pattern in _ACCOUNT_HINT_PATTERNS:
        match = pattern.search(text)
        if match:
            digits = match.group(1)
            if len(digits) == 4 and digits.isdigit():
                return digits
    return None


def detect_payment_method(text: str, bank: str | None) -> PaymentMethod:
    lower = text.lower()
    if bank == "Amex":
        return "credit_card"
    if bank == "CRED":
        return "credit_card"
    if "credit card" in lower or "cc ending" in lower:
        return "credit_card"
    if "debit card" in lower or "dc ending" in lower or "pos " in lower:
        return "debit_card"
    if "upi" in lower or "vpa" in lower or "@" in lower and "upi" in lower:
        return "upi"
    if "atm" in lower and "withdraw" in lower:
        return "cash"
    if any(token in lower for token in ("neft", "imps", "rtgs", "netbanking", "bank transfer")):
        return "bank_transfer"
    return "upi"


def _detect_direction(subject: str | None, body: str) -> Direction | None:
    # Prefer body wording first (email subjects like "CRED payment received" can say "received").
    for text in (body, subject or ""):
        if not text:
            continue
        debit_match = _DEBIT_RE.search(text)
        credit_match = _CREDIT_RE.search(text)
        if debit_match and credit_match:
            return "debit" if debit_match.start() <= credit_match.start() else "credit"
        if debit_match:
            return "debit"
        if credit_match:
            return "credit"
    return None


def _clean_merchant(raw: str) -> str:
    cleaned = _WS_RE.sub(" ", raw).strip(" .,:;-/()")
    cleaned = _LONG_DIGIT_RUN_RE.sub("****", cleaned)
    return cleaned[:200]


def _extract_merchant(body: str, subject: str | None, bank: str | None, direction: Direction) -> str:
    for pattern in _MERCHANT_PATTERNS:
        match = pattern.search(body)
        if match:
            candidate = _clean_merchant(match.group(1))
            if len(candidate) >= 2 and candidate.lower() not in {"your", "the", "a", "an", "rs", "inr"}:
                return candidate

    if bank == "CRED":
        return "CRED bill payment"

    if subject:
        cleaned_subj = _clean_merchant(subject)
        if cleaned_subj and len(cleaned_subj) >= 3:
            return cleaned_subj[:120]

    return f"{bank or 'Bank'} {'credit' if direction == 'credit' else 'debit'}"


def scrub_snippet(text: str, *, max_len: int = 240) -> str:
    """Return a compact, scrubbed snippet with digit runs > 4 chars masked."""
    compact = _WS_RE.sub(" ", text).strip()
    masked = _LONG_DIGIT_RUN_RE.sub(lambda m: f"****{m.group(0)[-4:]}", compact)
    if len(masked) > max_len:
        return masked[: max_len - 3].rstrip() + "..."
    return masked


def compute_fingerprint(
    *,
    direction: Direction,
    amount_paise: int,
    occurred_on: date,
    account_hint: str | None,
    merchant: str,
) -> str:
    """Deterministic SHA-256 deduplication fingerprint."""
    norm_merchant = _NORMALIZE_MERCHANT_RE.sub(" ", merchant.lower()).strip()
    payload = f"{direction}|{amount_paise}|{occurred_on.isoformat()}|{account_hint or ''}|{norm_merchant}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ParsedTransaction:
    bank: str | None
    direction: Direction
    amount_paise: int
    occurred_on: date
    merchant: str
    account_hint: str | None
    payment_method: PaymentMethod
    confidence: Confidence
    fingerprint: str
    raw_snippet: str


def parse_transaction_message(
    *,
    body: str,
    subject: str | None = None,
    sender: str | None = None,
    is_html: bool = False,
    fallback_date: date | None = None,
) -> ParsedTransaction | None:
    """Parse an email or SMS message into a ParsedTransaction, or None to drop.

    Hard-drops OTP/PIN/CVV/password/login messages immediately in memory.
    """
    plain = html_to_text(body) if is_html else _WS_RE.sub(" ", body or "").strip()
    clean_subject = _WS_RE.sub(" ", subject or "").strip() or None
    if not plain and not clean_subject:
        return None

    # 1. Hard-drop security alerts FIRST (never persist, never log).
    if is_security_message(clean_subject, plain):
        return None

    combined = f"{clean_subject or ''}\n{plain}".strip()

    # 2. Require an explicit transaction action verb (drops balance-only & promo messages).
    if not _TXN_ACTION_RE.search(combined):
        return None

    # 3. Drop known non-transaction alert templates unless clearly a real debit/credit.
    if _NOISE_RE.search(combined) and not re.search(
        r"\b(?:has\s+been\s+(?:debited|credited)|is\s+(?:debited|credited)|spent\s+(?:rs\.?|inr|₹)|paid\s+(?:rs\.?|inr|₹))\b",
        combined,
        re.IGNORECASE,
    ):
        return None

    # 4. Determine direction and amount.
    direction = _detect_direction(clean_subject, plain)
    if direction is None:
        return None

    amount_paise = parse_inr_amount_paise(plain)
    if amount_paise is None and clean_subject:
        amount_paise = parse_inr_amount_paise(clean_subject)
    if amount_paise is None or amount_paise <= 0:
        return None

    bank = detect_bank(sender, clean_subject, plain)
    occurred_on = parse_transaction_date(combined, fallback_date=fallback_date)
    account_hint = extract_account_hint(combined)
    payment_method = detect_payment_method(combined, bank)
    merchant = _extract_merchant(plain, clean_subject, bank, direction)
    confidence: Confidence = "high" if bank is not None else "medium"
    fingerprint = compute_fingerprint(
        direction=direction,
        amount_paise=amount_paise,
        occurred_on=occurred_on,
        account_hint=account_hint,
        merchant=merchant,
    )
    snippet = scrub_snippet(plain or (clean_subject or ""), max_len=240)

    return ParsedTransaction(
        bank=bank,
        direction=direction,
        amount_paise=amount_paise,
        occurred_on=occurred_on,
        merchant=merchant,
        account_hint=account_hint,
        payment_method=payment_method,
        confidence=confidence,
        fingerprint=fingerprint,
        raw_snippet=snippet,
    )
