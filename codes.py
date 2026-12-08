"""Shared rules: location codes, scan cleaning and Code 39 validation (used by app, scanner and labels)."""
from __future__ import annotations

# Area A has positions 01-03; areas B-L and U have 01-05. Every position has levels H (high) and L (low).
AREA_POSITIONS = {"A": 3, **{area: 5 for area in "BCDEFGHIJKL"}, "U": 5}
LEVELS = ("H", "L")
LOCATION_PREFIX = "LOC"          # barcode value of a location label = LOC + location code
EMPTY = "EMPTY"                  # product_barcode of an emptied bin

LOCATION_CODES: tuple[str, ...] = tuple(
    f"{area}{position:02d}{level}"
    for area, positions in AREA_POSITIONS.items()
    for position in range(1, positions + 1)
    for level in LEVELS
)
_LOCATION_SET = frozenset(LOCATION_CODES)

# Characters Code 39 can encode (the asterisk is reserved for the start/stop character).
CODE39_CHARS = frozenset("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ -.$/+%")


def clean_scan(raw: str | None) -> str:
    """Normalise a scan: trim, uppercase, remove * (Code 39 start/stop characters)."""
    return (raw or "").strip().upper().replace("*", "")


def is_location_scan(value: str) -> bool:
    """True if the cleaned scan is a location label (LOC + code)."""
    return clean_scan(value).startswith(LOCATION_PREFIX)


def parse_location(value: str | None) -> str | None:
    """Return the location code (e.g. A01H) for 'LOCA01H' or 'A01H', or None if it is not a valid location."""
    code = clean_scan(value)
    if code.startswith(LOCATION_PREFIX):
        code = code[len(LOCATION_PREFIX):]
    return code if code in _LOCATION_SET else None


def location_barcode(code: str) -> str:
    """Barcode value printed on a location label, e.g. LOCA01H."""
    if code not in _LOCATION_SET:
        raise ValueError(f"invalid location code: {code!r}")
    return LOCATION_PREFIX + code


def product_barcode_problem(barcode: str) -> str | None:
    """Why a cleaned product barcode cannot be used, or None if it is acceptable."""
    if not barcode:
        return "empty barcode"
    if barcode == EMPTY:
        return "EMPTY is reserved for emptied bins"
    if barcode.startswith(LOCATION_PREFIX):
        return "this is a location barcode, not a product"
    if len(barcode) > 64:
        return "barcode is longer than 64 characters"
    if any(ord(ch) < 32 for ch in barcode):
        return "barcode contains control characters"
    return None


def code39_problem(value: str) -> str | None:
    """Why a value cannot be printed as Code 39, or None if it can. Never changes the value."""
    if not value:
        return "empty value"
    invalid = sorted({ch for ch in value if ch not in CODE39_CHARS})
    if invalid:
        shown = ", ".join(repr(ch) for ch in invalid)
        return (f"not valid Code 39: contains {shown}. Code 39 allows only 0-9, A-Z, space and - . $ / + % "
                "(no lowercase letters, no underscore, no asterisk inside the data)")
    return None


def z_variant(barcode: str) -> str | None:
    """A leading Y was sometimes a misread Z. Returns the Z-variant to OFFER the operator (never applied silently)."""
    return "Z" + barcode[1:] if barcode.startswith("Y") else None
