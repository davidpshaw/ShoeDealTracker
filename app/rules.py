"""Pure matching logic: sizes, widths, price/discount thresholds, include/exclude rules."""
import re
from typing import Iterable, Optional, Protocol


class RuleLike(Protocol):
    kind: str
    field: str
    pattern: str


# --- sizes & widths ---------------------------------------------------------

# Width letters mean different things for men's and women's lasts.
_WIDTH_LETTERS = {
    "mens": {"b": "narrow", "d": "regular", "2e": "wide", "4e": "xwide"},
    "womens": {"2a": "narrow", "b": "regular", "d": "wide", "2e": "xwide"},
}
_WIDTH_WORDS = {
    "narrow": "narrow",
    "regular": "regular",
    "standard": "regular",
    "medium": "regular",
    "normal": "regular",
    "wide": "wide",
    "extra wide": "xwide",
    "extrawide": "xwide",
    "x-wide": "xwide",
    "xwide": "xwide",
    "xw": "xwide",
}
_WIDTH_RE = re.compile(
    r"\b(extra[\s-]?wide|x-?wide|xw|narrow|regular|standard|medium|normal|wide|"
    r"2a|aa|2e|ee|4e|eeee|b|d)\b"
)
_NUM = r"(\d{1,2}(?:\.[05])?)"


def normalize_width(token: str, gender: str = "mens") -> Optional[str]:
    t = token.strip().lower()
    t = {"aa": "2a", "ee": "2e", "eeee": "4e"}.get(t, t)
    if t in _WIDTH_WORDS:
        return _WIDTH_WORDS[t]
    t = re.sub(r"\s|-", "", t)
    if t in _WIDTH_WORDS:
        return _WIDTH_WORDS[t]
    return _WIDTH_LETTERS.get(gender, _WIDTH_LETTERS["mens"]).get(t)


def width_from_name(name: str, gender: str = "mens") -> Optional[str]:
    """Some retailers sell wide versions as separate products, e.g. 'Ghost 16 Wide'."""
    n = (name or "").lower()
    if re.search(r"\b(extra[\s-]?wide|x-?wide|4e)\b", n):
        return "xwide"
    if re.search(r"\b(wide|2e)\b", n):
        return "wide"
    if re.search(r"\bnarrow\b", n):
        return "narrow"
    return None


def _fmt(num: str) -> str:
    f = float(num)
    return str(int(f)) if f.is_integer() else str(f)


def parse_size(text: str, gender: str = "mens") -> Optional[tuple[str, Optional[str]]]:
    """Parse a size label like 'M 10.5 / W 12', 'US 10½ 2E', '10.5 D' -> ('10.5', 'wide')."""
    if not text:
        return None
    t = str(text).lower().replace("½", ".5").replace(" 1/2", ".5").replace("1/2", ".5")
    want = "w" if gender == "womens" else "m"
    num = None
    # Gender-labelled unisex sizes: "M 9 / W 10.5", "Men's 9", "Women's 10.5"
    for m in re.finditer(r"\b(men'?s|women'?s|m|w)\s*" + _NUM + r"(?![\d.])", t):
        if m.group(1)[0] == want:
            num = m.group(2)
            break
    if num is None:
        m = re.search(r"\bus\s*" + _NUM + r"(?![\d.])", t)
        if m:
            num = m.group(1)
    if num is None:
        m = re.search(r"(?<![\d.])" + _NUM + r"(?![\d.])", t)
        if m and float(m.group(1)) <= 20:
            num = m.group(1)
    if num is None:
        return None
    rest = t.replace(num, " ", 1)
    width = None
    wm = _WIDTH_RE.search(rest)
    if wm:
        width = normalize_width(wm.group(1), gender)
    return _fmt(num), width


def size_matches(
    options: Iterable[str],
    wanted_size: str,
    wanted_width: str = "regular",
    gender: str = "mens",
    product_name: str = "",
) -> bool:
    wanted = parse_size(wanted_size, gender)
    if not wanted:
        return False
    default_width = width_from_name(product_name, gender) or "regular"
    for opt in options:
        parsed = parse_size(opt, gender)
        if not parsed or parsed[0] != wanted[0]:
            continue
        if wanted_width in ("", "any"):
            return True
        if (parsed[1] or default_width) == wanted_width:
            return True
    return False


# --- price / discount -------------------------------------------------------


def discount_pct(price: Optional[float], original: Optional[float]) -> float:
    if price is None or not original or original <= 0 or price >= original:
        return 0.0
    return round((original - price) / original * 100, 1)


def passes_price(price: Optional[float], original: Optional[float], settings) -> bool:
    checks = []
    if settings.max_price is not None:
        checks.append(price is not None and price <= settings.max_price)
    if settings.min_discount_pct is not None:
        checks.append(discount_pct(price, original) >= settings.min_discount_pct)
    if not checks:
        return True
    return all(checks) if settings.match_mode == "both" else any(checks)


# --- include / exclude ------------------------------------------------------


def _rule_hits(rule: RuleLike, brand: str, name: str) -> bool:
    pat = (rule.pattern or "").strip().lower()
    if not pat:
        return False
    if rule.field == "brand":
        text = brand
    elif rule.field == "name":
        text = name
    else:
        text = f"{brand} {name}"
    return pat in text.lower()


def passes_rules(brand: Optional[str], name: Optional[str], rules: Iterable[RuleLike]) -> bool:
    """Excludes always win. If any include rules exist, at least one must match."""
    brand, name = brand or "", name or ""
    rules = list(rules)
    if any(r.kind == "exclude" and _rule_hits(r, brand, name) for r in rules):
        return False
    includes = [r for r in rules if r.kind == "include"]
    return not includes or any(_rule_hits(r, brand, name) for r in includes)
