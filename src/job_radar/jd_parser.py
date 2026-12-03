from __future__ import annotations

import html
import re
from datetime import date, timezone, timedelta
from typing import Any

EN_NUMBERS = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "a": 1,
    "an": 1,
}
VI_NUMBERS = {
    "một": 1,
    "hai": 2,
    "ba": 3,
    "bốn": 4,
    "tư": 4,
    "năm": 5,
    "sáu": 6,
    "bảy": 7,
    "tám": 8,
    "chín": 9,
    "mười": 10,
}

EXPERIENCE_WORDS = re.compile(
    r"experience|exp\b|yoe|kinh nghiệm|\bkn\b|làm việc|background|track record",
    re.I,
)
OPTIONAL_WORDS = re.compile(
    r"prefer|nice[- ]to[- ]have|\bplus\b|bonus|advantage|desirable|ideally|"
    r"ưu tiên|lợi thế|điểm cộng|là một lợi thế",
    re.I,
)
STRONG_OPTIONAL = re.compile(
    r"\ba (?:big |huge |strong )?plus\b|nice[- ]to[- ]have|\bbonus\b|advantage|desirable|"
    r"lợi thế|điểm cộng|\bpreferred\W*$|\(preferred\)|\(ưu tiên\)",
    re.I,
)
REQUIRED_HEADER = re.compile(
    r"require|qualification|must|you have|what we need|who you are|yêu cầu|tiêu chuẩn|"
    r"responsibilit|mô tả|benefit|quyền lợi|about",
    re.I,
)
NOT_REQUIREMENT = re.compile(
    r"years? old|tuổi|day-?off|ngày phép|per year|mỗi năm|hàng năm|/năm|annual|"
    r"founded|established|thành lập|over the (?:last|past)|"
    r"for (?:over|more than) \d+ years,? (?:we|our)|"
    r"company with|công ty (?:có|với) (?:hơn|trên)",
    re.I,
)
UPPER_BOUND_PREFIX = re.compile(
    r"(?:^|\s|[(:])(?:dưới|under|less than|below|up to|tối đa|không quá|<)\s*$",
    re.I,
)

NUM = r"(\d+(?:[.,]5)?)"
EN_PATTERN = re.compile(
    NUM + r"\s*(?:\+|plus)?\s*(?:(?:-|–|to|~)\s*(?:under\s+|less than\s+)?" + NUM + r"\s*\+?\s*)?(?:years?|yrs?|yoe)\b",
    re.I,
)
EN_CONTEXT_PATTERN = re.compile(
    EN_PATTERN.pattern
    + r"\s+(?:of|in|with|working|developing|building|hands-on|professional|"
    r"programming|development|as|using|on|java|spring|backend|required|preferred)\b",
    re.I,
)
VI_PATTERN = re.compile(
    NUM + r"\s*\+?\s*(?:(?:-|–|đến|tới|~)\s*(?:dưới\s+)?" + NUM + r"\s*)?năm\b",
    re.I,
)
MONTH_PATTERN = re.compile(NUM + r"\s*\+?\s*(?:months?|tháng)\b", re.I)

CONVERT_PATTERN = re.compile(
    r"chuyển (?:lên |sang |thành )?(?:nhân viên |làm |hợp đồng )?chính thức|"
    r"trở thành (?:nhân viên )?chính thức|"
    r"(?:cơ hội|xem xét|xét|được) (?:được |để )?(?:ký |làm |tuyển |giữ lại |nhận )?"
    r"(?:hợp đồng |làm việc |vào )?(?:chính thức|lâu dài)|"
    r"ký hợp đồng (?:lao động )?chính thức|giữ lại làm việc|nhân viên chính thức sau|"
    r"return offer|full[- ]time offer|offer (?:of |for )?(?:a )?full[- ]time|"
    r"convert(?:ed|ing)? (?:to|into) (?:a )?(?:full[- ]time|permanent|official)|"
    r"conversion to (?:a )?(?:full[- ]time|permanent)|"
    r"(?:opportunit(?:y|ies)|chance|possibility) (?:to|for) (?:become|be|join|transition|move)\w*"
    r" (?:\w+ ){0,3}?(?:full[- ]time|permanent|official) (?:employee|position|role|staff|member)|"
    r"(?:full[- ]time|permanent|official) (?:position|role|employment) (?:after|upon)",
    re.I,
)
PAID_PATTERN = re.compile(
    r"có lương|có trợ cấp|trợ cấp|phụ cấp thực tập|hỗ trợ (?:chi phí|tài chính|lương)|"
    r"lương thực tập|\ballowance|paid internship|stipend|\bpaid\b",
    re.I,
)
TALENT_PROGRAM_PATTERN = re.compile(
    r"\b(?:talent|fresher|graduate|trainee|seed|launchpad|rookie|academy)\s+program\b|"
    r"\bmanagement\s+trainee\b|\bmomo\s+talent\b|"
    r"\b(?:young|tech|digital|future)\s+talent\b|"
    r"chương trình\s+(?:tài năng|đào tạo|fresher|intern|thực tập)|"
    r"tài năng trẻ|vườn ươm",
    re.I,
)
FRESH_GRAD_PATTERN = re.compile(
    r"\bfresh\s+grad(?:uate)?s?\b|"
    r"\bnew\s+grad(?:uate)?s?\b|"
    r"\bfresher(?:s)?\b|"
    r"fresher\s+welcome|welcome\s+fresher|"
    r"chấp nhận sinh viên mới ra trường|sinh viên mới ra trường|sv mới ra trường|"
    r"sinh viên năm cuối|"
    r"không yêu cầu kinh nghiệm|chưa có kinh nghiệm|"
    r"no (?:prior )?experience required|"
    r"mới tốt nghiệp|"
    r"\bintern(?:ship)?\b|thực tập|\btrainee\b",
    re.I,
)


def html_to_text(fragment: str) -> str:
    """Convert an HTML fragment into line-oriented plain text."""
    text = re.sub(
        r"<(?:script|style)[^>]*>.*?</(?:script|style)>",
        " ",
        fragment or "",
        flags=re.S | re.I,
    )
    text = re.sub(
        r"<(?:br|/p|/li|li|p|/h\d|h\d|/ul|/div|div|tr)[^>]*>",
        "\n",
        text,
        flags=re.I,
    )
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return "\n".join(
        re.sub(r"[ \t\xa0]+", " ", line).strip()
        for line in text.splitlines()
        if line.strip()
    )


def _normalize(line: str) -> str:
    s = line.lower()
    s = re.sub(
        r"\b([a-z]+)\s*\((\d+)\)",
        lambda m: m.group(2) if m.group(1) in EN_NUMBERS else m.group(0),
        s,
    )
    s = re.sub(r"(\d+)\s*\(([a-z]+)\)", r"\1", s)
    en_words = "|".join(k for k in EN_NUMBERS if len(k) > 2)
    s = re.sub(
        r"\b(" + en_words + r")\b(?=\s*\+?\s*(?:or more\s+)?(?:years?|yrs?)\b)",
        lambda m: str(EN_NUMBERS[m.group(1)]),
        s,
    )
    vi_words = "|".join(VI_NUMBERS)
    s = re.sub(
        r"(?<!\w)(" + vi_words + r")(?=\s+năm(?!\w))",
        lambda m: str(VI_NUMBERS[m.group(1)]),
        s,
    )
    return s


def extract_experience(text: str) -> dict[str, Any] | None:
    """Extract the strictest required experience mention from EN/VI job text."""
    if not text:
        return None
    best: dict[str, Any] | None = None
    optional_best: dict[str, Any] | None = None
    optional_section = False

    for raw in re.split(r"[\n•;]|(?<=[.!?])\s+", text):
        line = raw.strip()
        if not line or len(line) > 400:
            continue
        if len(line) <= 60 and not re.search(r"\d", line) and not line.endswith((".", "!", "?", ";")):
            if OPTIONAL_WORDS.search(line):
                optional_section = True
            elif REQUIRED_HEADER.search(line):
                optional_section = False
        if NOT_REQUIREMENT.search(line):
            continue

        has_exp_word = bool(EXPERIENCE_WORDS.search(line))
        norm = _normalize(line)
        values: list[float] = []
        upper_bounded = False
        first_pos = len(norm)
        patterns = (EN_PATTERN, VI_PATTERN) if has_exp_word else (EN_CONTEXT_PATTERN,)

        for pattern in patterns:
            for m in pattern.finditer(norm):
                v = float(m.group(1).replace(",", "."))
                if v <= 10:
                    has_range_upper = m.lastindex is not None and m.lastindex >= 2 and m.group(2) is not None
                    if not has_range_upper and UPPER_BOUND_PREFIX.search(norm[: m.start()]):
                        values.append(0.0)
                        upper_bounded = True
                    else:
                        values.append(v)
                    first_pos = min(first_pos, m.start())

        if not values and has_exp_word:
            for m in MONTH_PATTERN.finditer(norm):
                if UPPER_BOUND_PREFIX.search(norm[: m.start()]):
                    values.append(0.0)
                    upper_bounded = True
                else:
                    values.append(round(float(m.group(1).replace(",", ".")) / 12, 2))
                first_pos = min(first_pos, m.start())

        if not values:
            continue

        years = min(values)
        num = str(int(years)) if years.is_integer() else str(years)
        strict = (
            False
            if upper_bounded
            else bool(re.search(r"(?:more than|over|above|trên|hơn)\s*" + re.escape(num) + r"\b", norm))
        )
        hit = {
            "min_years": years,
            "strict": strict,
            "snippet": re.sub(r"\s+", " ", line).strip(" -•*")[:160],
        }
        optional = bool(
            optional_section
            or OPTIONAL_WORDS.search(norm[:first_pos])
            or STRONG_OPTIONAL.search(norm)
        )
        rank = years + (0.5 if strict else 0.0)
        if optional:
            if optional_best is None or rank > optional_best["_rank"]:
                optional_best = {**hit, "optional": True, "_rank": rank}
        elif best is None or rank > best["_rank"]:
            best = {**hit, "optional": False, "_rank": rank}

    result = best or optional_best
    if result:
        result.pop("_rank")
    return result


def extract_flags(text: str) -> list[str]:
    """Return subset of ['convert', 'paid', 'talent_program'] found in text."""
    flags: list[str] = []
    if not text:
        return flags
    if CONVERT_PATTERN.search(text):
        flags.append("convert")
    if PAID_PATTERN.search(text):
        flags.append("paid")
    if TALENT_PROGRAM_PATTERN.search(text):
        flags.append("talent_program")
    return flags


def detect_fresh_grad_welcome(
    title: str,
    text: str,
    provenance: dict[str, Any] | None = None,
) -> bool:
    """Return True if the job explicitly welcomes fresh grads, interns, or trainees."""
    if provenance and provenance.get("is_momo_talent"):
        return True
    combined = f"{title or ''}\n{text or ''}"
    return bool(FRESH_GRAD_PATTERN.search(combined))


def experience_label(info: dict[str, Any] | None) -> str:
    """Format an extracted experience dict into a concise Vietnamese label."""
    if not info:
        return "Không ghi số năm"
    if info.get("read") is False:
        return "Chưa đọc được JD"
    years = info.get("min_years")
    if years is None:
        return "Không ghi số năm"
    if years == 0:
        return "0 năm (nhận fresher)"
    sign = ">" if info.get("strict") else "≥"
    label = f"{sign} {years:g} năm" if years >= 1 else f"{sign} {round(years * 12):g} tháng"
    return label + (" (ưu tiên)" if info.get("optional") else "")


_MONTH_MAP = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}
_MONTH_NAMES = (
    r"Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?"
)
DEADLINE_CUE_PATTERN = re.compile(
    r"(?:hạn\s*(?:nộp(?:\s+hồ\s+sơ)?|ứng\s*tuyển|chót|đăng\s*ký)|"
    r"hết\s*hạn|"
    r"\bdeadline\b|"
    r"\bclosing\s+date\b|"
    r"\bapply\s+(?:by|before)\b|"
    r"\b(?:application|registration)\s+closes\b|"
    r"đến\s+hết\s+ngày|"
    r"trước\s+ngày)",
    re.I,
)
_ISO_DATE_RE = re.compile(r"(?<!\d)(20\d{2})[-/](0?[1-9]|1[0-2])[-/](0?[1-9]|[12]\d|3[01])(?!\d)")
_DMY_DATE_RE = re.compile(r"(?<!\d)(0?[1-9]|[12]\d|3[01])[./-](0?[1-9]|1[0-2])[./-](20\d{2})(?!\d)")
_EN_MDY_RE = re.compile(
    rf"(?<!\w)({_MONTH_NAMES})\.?\s+(0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?(?:\s*,?\s*(20\d{{2}}))?(?!\d)",
    re.I,
)
_EN_DMY_RE = re.compile(
    rf"(?<!\d)(0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?\s+({_MONTH_NAMES})\.?(?:\s*,?\s*(20\d{{2}}))?(?!\d)",
    re.I,
)
_DM_DATE_RE = re.compile(r"(?<!\d)(0?[1-9]|[12]\d|3[01])[./-](0?[1-9]|1[0-2])(?![./-]?\d)")


def _infer_year_for_month_day(month: int, day: int, ref: date) -> date | None:
    """Resolve a yearless month/day against reference_date, wrapping cleanly across New Year."""
    for year in (ref.year, ref.year + 1, ref.year - 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        if year == ref.year:
            if (ref - candidate).days > 180:
                try:
                    return date(ref.year + 1, month, day)
                except ValueError:
                    return candidate
            if (candidate - ref).days > 180:
                try:
                    return date(ref.year - 1, month, day)
                except ValueError:
                    return candidate
            return candidate
        return candidate
    return None


def _parse_date_candidate(window: str, ref: date) -> date | None:
    candidates: list[tuple[int, date]] = []

    for match in _ISO_DATE_RE.finditer(window):
        if match.start() > 35:
            continue
        try:
            candidates.append((match.start(), date(int(match.group(1)), int(match.group(2)), int(match.group(3)))))
        except ValueError:
            pass

    for match in _DMY_DATE_RE.finditer(window):
        if match.start() > 35:
            continue
        try:
            candidates.append((match.start(), date(int(match.group(3)), int(match.group(2)), int(match.group(1)))))
        except ValueError:
            pass

    for match in _EN_MDY_RE.finditer(window):
        if match.start() > 35:
            continue
        month = _MONTH_MAP[match.group(1).lower()]
        day = int(match.group(2))
        year_str = match.group(3)
        if year_str:
            try:
                candidates.append((match.start(), date(int(year_str), month, day)))
            except ValueError:
                pass
        else:
            inferred = _infer_year_for_month_day(month, day, ref)
            if inferred is not None:
                candidates.append((match.start(), inferred))

    for match in _EN_DMY_RE.finditer(window):
        if match.start() > 35:
            continue
        day = int(match.group(1))
        month = _MONTH_MAP[match.group(2).lower()]
        year_str = match.group(3)
        if year_str:
            try:
                candidates.append((match.start(), date(int(year_str), month, day)))
            except ValueError:
                pass
        else:
            inferred = _infer_year_for_month_day(month, day, ref)
            if inferred is not None:
                candidates.append((match.start(), inferred))

    if not candidates:
        for match in _DM_DATE_RE.finditer(window):
            if match.start() > 35:
                continue
            inferred = _infer_year_for_month_day(int(match.group(2)), int(match.group(1)), ref)
            if inferred is not None:
                candidates.append((match.start(), inferred))

    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


def extract_deadline(text: str, reference_date: date | None = None) -> date | None:
    """Extract an application deadline date appearing near an EN/VI deadline cue."""
    if not text:
        return None
    ref = reference_date or (
        date.today()
    )
    for cue in DEADLINE_CUE_PATTERN.finditer(text):
        window = text[cue.end() : cue.end() + 70]
        parsed = _parse_date_candidate(window, ref)
        if parsed is not None:
            return parsed
    return None


def deadline_label(deadline: date | None, today: date) -> str:
    """Format a concise Vietnamese countdown or expired label for a deadline date."""
    if deadline is None:
        return ""
    days_left = (deadline - today).days
    formatted = deadline.strftime("%d/%m")
    if days_left < 0:
        return f"ĐÃ HẾT HẠN ({formatted})"
    if days_left == 0:
        return f"⏳ Hạn chót hôm nay ({formatted})"
    return f"⏳ Còn {days_left} ngày (hạn {formatted})"
