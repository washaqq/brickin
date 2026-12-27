"""Zero-dependency LDraw (.ldr/.mpd) & Studio (.io) BOM parser, buildability analyzer, and tray exporter."""

from __future__ import annotations

import io
import math
import re
import sqlite3
import zipfile
from collections import defaultdict
from typing import Any

from backend.db_core import COLOR_FAMILIES, tr_lower
from backend.repos.inventory import infer_color_family, normalize_color_family

MAX_LDRAW_BYTES: int = 5 * 1024 * 1024  # 5 MB
MAX_IO_UNCOMPRESSED_BYTES: int = 15 * 1024 * 1024  # 15 MB
MAX_SUBMODEL_DEPTH: int = 16
MAX_VISIT_BUDGET: int = 200_000
VALID_MATCH_MODES: tuple[str, ...] = ("exact", "color_family", "any_color")

_ZIP_CHUNK_SIZE: int = 64 * 1024
_FILE_HEADER_RE = re.compile(r"^\s*0\s+FILE\s+(.+?)\s*$", re.IGNORECASE)
_CR_LF_RE = re.compile(r"[\r\n]+")
_PAREN_RE = re.compile(r"\([^)]*\)")
_NON_WORD_RE = re.compile(r"[\s\-_/]+")

# Official LDConfig.ldr color codes mapped to English/Turkish names and canonical db_core.COLOR_FAMILIES keys.
LDRAW_COLOR_MAP: dict[int, dict[str, str]] = {
    0: {"name_en": "Black", "name_tr": "Siyah", "family": "black"},
    1: {"name_en": "Blue", "name_tr": "Mavi", "family": "blue"},
    2: {"name_en": "Green", "name_tr": "Yeşil", "family": "green"},
    3: {"name_en": "Dark Turquoise", "name_tr": "Koyu Turkuaz", "family": "blue"},
    4: {"name_en": "Red", "name_tr": "Kırmızı", "family": "red"},
    5: {"name_en": "Dark Pink", "name_tr": "Koyu Pembe", "family": "pink"},
    6: {"name_en": "Brown", "name_tr": "Kahverengi", "family": "brown_tan"},
    7: {"name_en": "Light Gray", "name_tr": "Açık Gri", "family": "gray"},
    8: {"name_en": "Dark Gray", "name_tr": "Koyu Gri", "family": "gray"},
    9: {"name_en": "Light Blue", "name_tr": "Açık Mavi", "family": "blue"},
    10: {"name_en": "Bright Green", "name_tr": "Parlak Yeşil", "family": "green"},
    11: {"name_en": "Light Turquoise", "name_tr": "Açık Turkuaz", "family": "blue"},
    14: {"name_en": "Yellow", "name_tr": "Sarı", "family": "yellow"},
    15: {"name_en": "White", "name_tr": "Beyaz", "family": "white"},
    16: {"name_en": "Main Color", "name_tr": "Ana Renk", "family": "multicolor_other"},
    17: {"name_en": "Light Green", "name_tr": "Açık Yeşil", "family": "green"},
    18: {"name_en": "Light Yellow", "name_tr": "Açık Sarı", "family": "yellow"},
    19: {"name_en": "Tan", "name_tr": "Bej", "family": "brown_tan"},
    20: {"name_en": "Light Violet", "name_tr": "Açık Menekşe", "family": "purple"},
    22: {"name_en": "Purple", "name_tr": "Mor", "family": "purple"},
    25: {"name_en": "Orange", "name_tr": "Turuncu", "family": "orange"},
    26: {"name_en": "Magenta", "name_tr": "Macenta", "family": "purple"},
    27: {"name_en": "Lime", "name_tr": "Limon Yeşili", "family": "green"},
    28: {"name_en": "Dark Tan", "name_tr": "Koyu Bej", "family": "brown_tan"},
    29: {"name_en": "Bright Pink", "name_tr": "Parlak Pembe", "family": "pink"},
    33: {"name_en": "Trans Dark Blue", "name_tr": "Şeffaf Koyu Mavi", "family": "transparent"},
    34: {"name_en": "Trans Green", "name_tr": "Şeffaf Yeşil", "family": "transparent"},
    36: {"name_en": "Trans Red", "name_tr": "Şeffaf Kırmızı", "family": "transparent"},
    40: {"name_en": "Trans Black", "name_tr": "Şeffaf Siyah", "family": "transparent"},
    41: {"name_en": "Trans Light Blue", "name_tr": "Şeffaf Açık Mavi", "family": "transparent"},
    42: {"name_en": "Trans Neon Green", "name_tr": "Şeffaf Neon Yeşil", "family": "transparent"},
    46: {"name_en": "Trans Yellow", "name_tr": "Şeffaf Sarı", "family": "transparent"},
    47: {"name_en": "Trans Clear", "name_tr": "Şeffaf", "family": "transparent"},
    57: {"name_en": "Trans Orange", "name_tr": "Şeffaf Turuncu", "family": "transparent"},
    70: {"name_en": "Reddish Brown", "name_tr": "Kızıl Kahve", "family": "brown_tan"},
    71: {"name_en": "Light Bluish Gray", "name_tr": "Açık Mavimsi Gri", "family": "gray"},
    72: {"name_en": "Dark Bluish Gray", "name_tr": "Koyu Mavimsi Gri", "family": "gray"},
    73: {"name_en": "Medium Blue", "name_tr": "Orta Mavi", "family": "blue"},
    74: {"name_en": "Medium Green", "name_tr": "Orta Yeşil", "family": "green"},
    80: {"name_en": "Metallic Silver", "name_tr": "Metalik Gümüş", "family": "metallic_pearl"},
    82: {"name_en": "Metallic Gold", "name_tr": "Metalik Altın", "family": "metallic_pearl"},
    85: {"name_en": "Dark Purple", "name_tr": "Koyu Mor", "family": "purple"},
    191: {"name_en": "Bright Light Orange", "name_tr": "Açık Parlak Turuncu", "family": "orange"},
    226: {"name_en": "Bright Light Yellow", "name_tr": "Açık Parlak Sarı", "family": "yellow"},
    288: {"name_en": "Dark Green", "name_tr": "Koyu Yeşil", "family": "green"},
    297: {"name_en": "Pearl Gold", "name_tr": "Sedef Altın", "family": "metallic_pearl"},
    320: {"name_en": "Dark Red", "name_tr": "Koyu Kırmızı", "family": "red"},
    321: {"name_en": "Dark Azure", "name_tr": "Koyu Gök Mavisi", "family": "blue"},
    322: {"name_en": "Medium Azure", "name_tr": "Orta Gök Mavisi", "family": "blue"},
    323: {"name_en": "Light Aqua", "name_tr": "Açık Su Mavisi", "family": "blue"},
    378: {"name_en": "Sand Green", "name_tr": "Kum Yeşili", "family": "green"},
    462: {"name_en": "Medium Orange", "name_tr": "Orta Turuncu", "family": "orange"},
    484: {"name_en": "Dark Orange", "name_tr": "Koyu Turuncu", "family": "orange"},
}

_DEFAULT_COLOR_VISUAL: tuple[str, float] = ("#94a3b8", 1.0)
_DEFAULT_PART_DIMS: tuple[float, float, float, bool] = (20.0, 24.0, 20.0, True)

# Official LDConfig.ldr RGB hex values and opacity (0.55 for transparent colors, 1.0 for opaque).
LDRAW_COLOR_VISUALS: dict[int, tuple[str, float]] = {
    0: ("#05131d", 1.0),
    1: ("#0055bf", 1.0),
    2: ("#237841", 1.0),
    3: ("#008f9b", 1.0),
    4: ("#c91a09", 1.0),
    5: ("#c870a0", 1.0),
    6: ("#583927", 1.0),
    7: ("#9ba19d", 1.0),
    8: ("#6d6e5c", 1.0),
    9: ("#b4d2e3", 1.0),
    10: ("#4b9f4a", 1.0),
    11: ("#55a5af", 1.0),
    14: ("#f2cd37", 1.0),
    15: ("#ffffff", 1.0),
    16: ("#94a3b8", 1.0),
    17: ("#c2dab8", 1.0),
    18: ("#fbe696", 1.0),
    19: ("#e4cd9e", 1.0),
    20: ("#c9cae2", 1.0),
    22: ("#81007b", 1.0),
    25: ("#fe8a18", 1.0),
    26: ("#923978", 1.0),
    27: ("#bbe90b", 1.0),
    28: ("#958a73", 1.0),
    29: ("#e4adc8", 1.0),
    33: ("#0020a0", 0.55),
    34: ("#84b68d", 0.55),
    36: ("#c91a09", 0.55),
    40: ("#635f52", 0.55),
    41: ("#aee9ef", 0.55),
    42: ("#f8f184", 0.55),
    46: ("#f5cd2f", 0.55),
    47: ("#fcfcfc", 0.55),
    57: ("#f08f1c", 0.55),
    70: ("#582a12", 1.0),
    71: ("#a0a5a9", 1.0),
    72: ("#6c6e68", 1.0),
    73: ("#5a93db", 1.0),
    74: ("#73dca1", 1.0),
    80: ("#a5a9b4", 1.0),
    82: ("#dbac34", 1.0),
    85: ("#3f3691", 1.0),
    191: ("#f8bb3d", 1.0),
    226: ("#fff03a", 1.0),
    288: ("#184632", 1.0),
    297: ("#aa7f2e", 1.0),
    320: ("#720e0f", 1.0),
    321: ("#078bc9", 1.0),
    322: ("#36aebf", 1.0),
    323: ("#adc3c0", 1.0),
    378: ("#a0bcac", 1.0),
    462: ("#ffa70b", 1.0),
    484: ("#a95500", 1.0),
}

# Approximate bounding dimensions (width_ldu, height_ldu, depth_ldu, has_studs).
# 1 stud = 20 LDU, 1 plate = 8 LDU, 1 brick = 24 LDU.
LDRAW_PART_DIMS: dict[str, tuple[float, float, float, bool]] = {
    # Bricks
    "3005": (20.0, 24.0, 20.0, True),    # 1x1
    "3004": (40.0, 24.0, 20.0, True),    # 1x2
    "3622": (60.0, 24.0, 20.0, True),    # 1x3
    "3010": (80.0, 24.0, 20.0, True),    # 1x4
    "3009": (120.0, 24.0, 20.0, True),   # 1x6
    "3008": (160.0, 24.0, 20.0, True),   # 1x8
    "6111": (200.0, 24.0, 20.0, True),   # 1x10
    "6112": (240.0, 24.0, 20.0, True),   # 1x12
    "3003": (40.0, 24.0, 40.0, True),    # 2x2
    "2357": (40.0, 24.0, 40.0, True),    # 2x2 corner
    "3002": (60.0, 24.0, 40.0, True),    # 2x3
    "3001": (80.0, 24.0, 40.0, True),    # 2x4
    "2456": (120.0, 24.0, 40.0, True),   # 2x6
    "3007": (160.0, 24.0, 40.0, True),   # 2x8
    "3006": (200.0, 24.0, 40.0, True),   # 2x10
    "2454": (40.0, 120.0, 20.0, True),   # 1x2x5
    "30145": (40.0, 72.0, 40.0, True),   # 2x2x3
    # Plates
    "3024": (20.0, 8.0, 20.0, True),     # 1x1
    "3023": (40.0, 8.0, 20.0, True),     # 1x2
    "3794": (40.0, 8.0, 20.0, True),     # 1x2 jumper
    "15573": (40.0, 8.0, 20.0, True),    # 1x2 jumper groove
    "3623": (60.0, 8.0, 20.0, True),     # 1x3
    "3710": (80.0, 8.0, 20.0, True),     # 1x4
    "3666": (120.0, 8.0, 20.0, True),    # 1x6
    "3460": (160.0, 8.0, 20.0, True),    # 1x8
    "4477": (200.0, 8.0, 20.0, True),    # 1x10
    "60479": (240.0, 8.0, 20.0, True),   # 1x12
    "3022": (40.0, 8.0, 40.0, True),     # 2x2
    "3021": (60.0, 8.0, 40.0, True),     # 2x3
    "3020": (80.0, 8.0, 40.0, True),     # 2x4
    "3795": (120.0, 8.0, 40.0, True),    # 2x6
    "3034": (160.0, 8.0, 40.0, True),    # 2x8
    "3832": (200.0, 8.0, 40.0, True),    # 2x10
    "3031": (80.0, 8.0, 80.0, True),     # 4x4
    "3032": (120.0, 8.0, 80.0, True),    # 4x6
    "3035": (160.0, 8.0, 80.0, True),    # 4x8
    "3030": (200.0, 8.0, 80.0, True),    # 4x10
    "3029": (240.0, 8.0, 80.0, True),    # 4x12
    "3958": (120.0, 8.0, 120.0, True),   # 6x6
    "3036": (160.0, 8.0, 120.0, True),   # 6x8
    "3033": (200.0, 8.0, 120.0, True),   # 6x10
    "3028": (240.0, 8.0, 120.0, True),   # 6x12
    "3027": (320.0, 8.0, 120.0, True),   # 6x16
    "41539": (160.0, 8.0, 160.0, True),  # 8x8
    "91405": (320.0, 8.0, 320.0, True),  # 16x16
    # Tiles
    "3070": (20.0, 8.0, 20.0, False),    # 1x1
    "3070a": (20.0, 8.0, 20.0, False),   # 1x1 no groove
    "3070b": (20.0, 8.0, 20.0, False),   # 1x1 with groove
    "98138": (20.0, 8.0, 20.0, False),   # 1x1 round
    "3069": (40.0, 8.0, 20.0, False),    # 1x2
    "3069a": (40.0, 8.0, 20.0, False),   # 1x2 no groove
    "3069b": (40.0, 8.0, 20.0, False),   # 1x2 with groove
    "63864": (60.0, 8.0, 20.0, False),   # 1x3
    "2431": (80.0, 8.0, 20.0, False),    # 1x4
    "6636": (120.0, 8.0, 20.0, False),   # 1x6
    "4162": (160.0, 8.0, 20.0, False),   # 1x8
    "3068": (40.0, 8.0, 40.0, False),    # 2x2
    "3068a": (40.0, 8.0, 40.0, False),   # 2x2 no groove
    "3068b": (40.0, 8.0, 40.0, False),   # 2x2 with groove
    "87079": (80.0, 8.0, 40.0, False),   # 2x4
    # Slopes
    "54200": (20.0, 16.0, 20.0, False),  # 30 1x1x2/3
    "85984": (40.0, 16.0, 20.0, False),  # 30 1x2x2/3
    "3040": (20.0, 24.0, 40.0, False),   # 45 2x1
    "3040a": (20.0, 24.0, 40.0, False),  # 45 2x1
    "3040b": (20.0, 24.0, 40.0, False),  # 45 2x1
    "3039": (40.0, 24.0, 40.0, False),   # 45 2x2
    "3038": (60.0, 24.0, 40.0, False),   # 45 2x3
    "3037": (80.0, 24.0, 40.0, False),   # 45 2x4
    "3044": (20.0, 24.0, 40.0, False),   # 45 2x1 double
    "3048": (40.0, 24.0, 40.0, False),   # 45 1x2 triple
    # Round bricks, plates & cones
    "3062a": (20.0, 24.0, 20.0, True),   # 1x1 round brick
    "3062b": (20.0, 24.0, 20.0, True),   # 1x1 round brick
    "3941": (40.0, 24.0, 40.0, True),    # 2x2 round brick
    "4073": (20.0, 8.0, 20.0, True),     # 1x1 round plate
    "6141": (20.0, 8.0, 20.0, True),     # 1x1 round plate
    "85861": (20.0, 8.0, 20.0, True),    # 1x1 round plate open stud
    "3942c": (40.0, 48.0, 40.0, True),   # 2x2x2 cone
    "4740": (40.0, 8.0, 40.0, False),    # 2x2 inverted dish
    # Technic beams (liftarms)
    "32523": (60.0, 16.0, 20.0, False),  # 1x3 thick
    "32316": (100.0, 16.0, 20.0, False), # 1x5 thick
    "32524": (140.0, 16.0, 20.0, False), # 1x7 thick
    "40490": (180.0, 16.0, 20.0, False), # 1x9 thick
    "32525": (220.0, 16.0, 20.0, False), # 1x11 thick
    "32278": (300.0, 16.0, 20.0, False), # 1x15 thick
    "32526": (100.0, 16.0, 60.0, False), # 3x5 L-shape thick
}

FAMILY_TO_LDRAW_COLOR: dict[str, int] = {
    "white": 15,
    "black": 0,
    "gray": 71,
    "red": 4,
    "orange": 25,
    "yellow": 14,
    "green": 2,
    "blue": 1,
    "purple": 22,
    "pink": 29,
    "brown_tan": 70,
    "transparent": 47,
    "metallic_pearl": 80,
    "multicolor_other": 16,
}

# Shade qualifier tokens that must not be ignored when performing exact shade matching.
_SHADE_QUALIFIERS: frozenset[str] = frozenset(
    {
        "dark",
        "light",
        "bright",
        "medium",
        "sand",
        "trans",
        "transparent",
        "pearl",
        "metallic",
        "chrome",
        "bluish",
        "reddish",
        "neon",
        "azure",
        "aqua",
        "koyu",
        "açık",
        "acik",
        "parlak",
        "orta",
        "kum",
        "şeffaf",
        "seffaf",
        "sedef",
        "metalik",
        "krom",
        "mavimsi",
        "kızıl",
        "kizil",
        "gök",
        "gok",
        "su",
    }
)


def _norm_color_token(text: str) -> str:
    """Normalize a color string for case/separator-insensitive matching (preserving Turkish chars)."""
    s = tr_lower(str(text or "").strip())
    s = _PAREN_RE.sub(" ", s)
    s = s.replace("grey", "gray")
    s = _NON_WORD_RE.sub(" ", s).strip()
    return s


def _norm_color_en(text: str) -> str:
    """Normalize an English color string for case/separator-insensitive matching."""
    s = str(text or "").strip().lower()
    s = _PAREN_RE.sub(" ", s)
    s = s.replace("grey", "gray")
    s = _NON_WORD_RE.sub(" ", s).strip()
    return s


def _build_color_name_to_ldraw() -> dict[str, int]:
    mapping: dict[str, int] = {}
    for code, meta in LDRAW_COLOR_MAP.items():
        en_key = _norm_color_en(meta["name_en"])
        tr_key = _norm_color_token(meta["name_tr"])
        if en_key:
            mapping[en_key] = code
        if tr_key:
            mapping[tr_key] = code
    # Common aliases (English BrickLink/Rebrickable & Turkish shorthand)
    aliases: dict[str, int] = {
        "gray": 71,
        "gri": 71,
        "grey": 71,
        "light gray": 7,
        "dark gray": 8,
        "light bluish gray": 71,
        "dark bluish gray": 72,
        "trans blue": 33,
        "trans red": 36,
        "trans green": 34,
        "trans yellow": 46,
        "trans orange": 57,
        "trans black": 40,
        "trans clear": 47,
        "trans light blue": 41,
        "trans neon green": 42,
        "beige": 19,
        "gold": 297,
        "altın": 297,
        "altin": 297,
        "silver": 80,
        "gümüş": 80,
        "gumus": 80,
        "pink": 29,
        "pembe": 29,
        "reddish brown": 70,
        "kızıl kahverengi": 70,
        "kizil kahve": 70,
        "kırmızı": 4,
        "kirmizi": 4,
        "yeşil": 2,
        "yesil": 2,
        "sarı": 14,
        "sari": 14,
        "açık gri": 7,
        "acik gri": 7,
        "açık mavimsi gri": 71,
        "acik mavimsi gri": 71,
        "koyu mavimsi gri": 72,
        "şeffaf": 47,
        "seffaf": 47,
        "lime green": 27,
        "bright light orange": 191,
        "bright light yellow": 226,
    }
    for alias, code in aliases.items():
        mapping.setdefault(_norm_color_token(alias), code)
        mapping.setdefault(_norm_color_en(alias), code)
    return mapping


COLOR_NAME_TO_LDRAW: dict[str, int] = _build_color_name_to_ldraw()


class LDrawError(ValueError):
    """Domain error carrying a stable i18n message key while remaining a ValueError."""

    def __init__(self, i18n_key: str) -> None:
        self.i18n_key = i18n_key
        super().__init__(i18n_key)


def normalize_part_code(raw: str) -> str:
    """Normalize an LDraw or inventory part code (strip dir prefixes, lowercase, drop trailing .dat)."""
    cleaned = str(raw or "").strip().replace("\\", "/")
    if not cleaned:
        return ""
    base = cleaned.rsplit("/", 1)[-1].strip().lower()
    if base.endswith(".dat"):
        base = base[:-4].strip()
    return base


def _normalize_submodel_key(raw: str) -> str:
    cleaned = str(raw or "").strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.strip("/").lower()


def _is_safe_zip_member(name: str) -> bool:
    if not name or "\x00" in name or name.startswith(("/", "\\")) or ":" in name:
        return False
    parts = re.split(r"[/\\]+", name)
    return ".." not in parts


def _decode_ldraw_bytes(raw_bytes: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("latin-1", errors="replace")


def _pick_io_model_rank(filename: str) -> tuple[int, str] | None:
    base = filename.replace("\\", "/").rsplit("/", 1)[-1].lower()
    if base == "model.ldr":
        return (0, base)
    if base == "model2.ldr":
        return (1, base)
    if base.endswith(".ldr"):
        return (2, base)
    if base.endswith(".mpd"):
        return (3, base)
    return None


def extract_ldraw_text(raw_bytes: bytes, filename: str = "") -> str:
    """Validate and extract LDraw text from raw .ldr/.mpd bytes or a Studio .io ZIP archive."""
    if not isinstance(raw_bytes, (bytes, bytearray)) or len(raw_bytes) == 0:
        raise LDrawError("errors.ldraw_invalid_file")
    data = bytes(raw_bytes)
    if len(data) > MAX_LDRAW_BYTES:
        raise LDrawError("errors.ldraw_file_too_large")

    is_zip = data.startswith((b"PK\x03\x04", b"PK\x05\x06")) or str(filename or "").lower().endswith(".io")
    if is_zip:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                infos = zf.infolist()
                declared_total = 0
                for info in infos:
                    if not _is_safe_zip_member(info.filename):
                        raise LDrawError("errors.ldraw_invalid_file")
                    if info.is_dir():
                        continue
                    if info.file_size < 0:
                        raise LDrawError("errors.ldraw_invalid_file")
                    declared_total += info.file_size
                    if declared_total > MAX_IO_UNCOMPRESSED_BYTES:
                        raise LDrawError("errors.ldraw_file_too_large")

                chosen_rank: tuple[int, str] | None = None
                chosen_bytes: bytes | None = None
                actual_total = 0

                for info in infos:
                    if info.is_dir():
                        continue
                    rank = _pick_io_model_rank(info.filename)
                    keep = rank is not None and (chosen_rank is None or rank[0] < chosen_rank[0])
                    buf = bytearray() if keep else None
                    with zf.open(info, "r") as fp:
                        while True:
                            chunk = fp.read(_ZIP_CHUNK_SIZE)
                            if not chunk:
                                break
                            actual_total += len(chunk)
                            if actual_total > MAX_IO_UNCOMPRESSED_BYTES:
                                raise LDrawError("errors.ldraw_file_too_large")
                            if buf is not None:
                                buf.extend(chunk)
                    if keep and buf is not None:
                        chosen_rank = rank
                        chosen_bytes = bytes(buf)

                if chosen_bytes is None:
                    raise LDrawError("errors.ldraw_no_model_found")
                decoded = _decode_ldraw_bytes(chosen_bytes)
        except LDrawError:
            raise
        except (zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError, KeyError, OSError) as exc:
            raise LDrawError("errors.ldraw_invalid_file") from exc

        if "\x00" in decoded or not decoded.strip():
            raise LDrawError("errors.ldraw_invalid_file")
        return decoded

    if b"\x00" in data:
        raise LDrawError("errors.ldraw_invalid_file")
    decoded = _decode_ldraw_bytes(data)
    if "\x00" in decoded or not decoded.strip():
        raise LDrawError("errors.ldraw_invalid_file")
    return decoded


def _color_meta(code: int) -> dict[str, str]:
    meta = LDRAW_COLOR_MAP.get(code)
    if meta is not None:
        return meta
    return {
        "name_en": f"LDraw #{code}",
        "name_tr": f"LDraw #{code}",
        "family": "multicolor_other",
    }


def _color_visual(code: int) -> tuple[str, float]:
    return LDRAW_COLOR_VISUALS.get(code, _DEFAULT_COLOR_VISUAL)


def _lookup_part_dims(part_code: str) -> tuple[float, float, float, bool]:
    key = normalize_part_code(part_code)
    dims = LDRAW_PART_DIMS.get(key)
    if dims is not None:
        return dims
    if len(key) > 1 and key[-1].isalpha() and key[-2].isdigit():
        dims = LDRAW_PART_DIMS.get(key[:-1])
        if dims is not None:
            return dims
    return _DEFAULT_PART_DIMS


def _parse_ldraw_color(color_tok: str) -> tuple[int, str | None, bool]:
    """Parse an LDraw color token into (color_code, direct_hex_or_none, is_valid)."""
    if color_tok.lower().startswith("0x2"):
        hex_part = color_tok[3:].strip()
        if len(hex_part) == 6:
            try:
                int(hex_part, 16)
                return (-1, f"#{hex_part.lower()}", True)
            except ValueError:
                pass
        return (-1, None, True)
    try:
        return (int(color_tok), None, True)
    except ValueError:
        return (16, None, False)


def _split_ldraw_blocks(text: str, main_name: str = "") -> tuple[dict[str, list[str]], str, int]:
    """Split an LDraw .ldr/.mpd document into normalized submodel blocks and select the root."""
    lines = str(text or "").splitlines()
    blocks: dict[str, list[str]] = {}
    current_key: str | None = None

    for line in lines:
        m = _FILE_HEADER_RE.match(line)
        if m:
            raw_name = m.group(1).strip()
            key = _normalize_submodel_key(raw_name)
            if not key:
                key = f"__unnamed_{len(blocks)}"
            current_key = key
            blocks.setdefault(current_key, [])
            continue
        if current_key is not None:
            blocks[current_key].append(line)

    if not blocks:
        return ({"__main__": lines}, "__main__", 0)

    submodels_found = max(0, len(blocks) - 1)
    main_key = next(iter(blocks))
    if main_name:
        cand = _normalize_submodel_key(main_name)
        cand_base = cand.rsplit("/", 1)[-1]
        if cand in blocks:
            main_key = cand
        elif cand_base in blocks:
            main_key = cand_base
    return (blocks, main_key, submodels_found)


def _compose_transform(
    parent: tuple[float, ...], child: tuple[float, ...]
) -> tuple[float, ...]:
    """Multiply two LDraw 4x4 affine transforms (tx, ty, tz, a, b, c, d, e, f, g, h, i)."""
    px, py, pz, pa, pb, pc, pd, pe, pf, pg, ph, pi = parent
    cx, cy, cz, ca, cb, cc, cd, ce, cf, cg, ch, ci = child
    return (
        pa * cx + pb * cy + pc * cz + px,
        pd * cx + pe * cy + pf * cz + py,
        pg * cx + ph * cy + pi * cz + pz,
        pa * ca + pb * cd + pc * cg,
        pa * cb + pb * ce + pc * ch,
        pa * cc + pb * cf + pc * ci,
        pd * ca + pe * cd + pf * cg,
        pd * cb + pe * ce + pf * ch,
        pd * cc + pe * cf + pf * ci,
        pg * ca + ph * cd + pi * cg,
        pg * cb + ph * ce + pi * ch,
        pg * cc + ph * cf + pi * ci,
    )


def _transform_point(
    xf: tuple[float, ...], x: float, y: float, z: float
) -> tuple[float, float, float]:
    tx, ty, tz, a, b, c, d, e, f, g, h, i = xf
    return (
        a * x + b * y + c * z + tx,
        d * x + e * y + f * z + ty,
        g * x + h * y + i * z + tz,
    )


def parse_ldraw_bom(text: str, main_name: str = "") -> dict[str, Any]:
    """Parse an LDraw .ldr or multi-part .mpd document into an aggregated BOM."""
    blocks, main_key, submodels_found = _split_ldraw_blocks(text, main_name=main_name)

    warnings: list[str] = []
    memo: dict[tuple[str, int], dict[tuple[str, int], int]] = {}
    visits = 0
    budget_exceeded = False

    def _hit_budget() -> bool:
        nonlocal visits, budget_exceeded
        if budget_exceeded:
            return True
        visits += 1
        if visits > MAX_VISIT_BUDGET:
            budget_exceeded = True
            warnings.append(
                f"Max LDraw visit budget ({MAX_VISIT_BUDGET}) exceeded; BOM truncated"
            )
            return True
        return False

    def _walk(
        block_key: str,
        inherited_color: int,
        depth: int,
        visiting: frozenset[str],
    ) -> tuple[dict[tuple[str, int], int], bool]:
        if _hit_budget():
            return ({}, False)
        memo_key = (block_key, inherited_color)
        cached = memo.get(memo_key)
        if cached is not None:
            return (cached, True)

        local_counts: dict[tuple[str, int], int] = defaultdict(int)
        fully_resolved = True
        for raw_line in blocks.get(block_key, ()):
            if _hit_budget():
                return (local_counts, False)
            stripped = raw_line.strip()
            if not stripped or stripped[0] != "1":
                continue
            tokens = stripped.split()
            if len(tokens) < 15 or tokens[0] != "1":
                continue
            color_tok = tokens[1]
            raw_color, _, valid_color = _parse_ldraw_color(color_tok)
            if not valid_color:
                warnings.append(f"Invalid color code '{color_tok}' in '{block_key}'")
            effective_color = inherited_color if raw_color == 16 else raw_color

            raw_part = " ".join(tokens[14:]).strip()
            if not raw_part:
                continue

            sub_key = _normalize_submodel_key(raw_part)
            if sub_key in blocks:
                if sub_key in visiting:
                    warnings.append(f"Cycle detected in submodel '{raw_part}'")
                    fully_resolved = False
                    continue
                if depth >= MAX_SUBMODEL_DEPTH:
                    warnings.append(
                        f"Max submodel depth ({MAX_SUBMODEL_DEPTH}) exceeded at '{raw_part}'"
                    )
                    fully_resolved = False
                    continue
                sub_counts, sub_resolved = _walk(
                    sub_key, effective_color, depth + 1, visiting | {sub_key}
                )
                for k, v in sub_counts.items():
                    local_counts[k] += v
                if not sub_resolved:
                    fully_resolved = False
                if budget_exceeded:
                    return (local_counts, False)
                continue

            part_code = normalize_part_code(raw_part)
            if not part_code:
                continue
            local_counts[(part_code, effective_color)] += 1

        if fully_resolved and not budget_exceeded:
            memo[memo_key] = local_counts
        return (local_counts, fully_resolved)

    counts, _ = _walk(main_key, 16, 0, frozenset({main_key}))

    bom: list[dict[str, Any]] = []
    total_parts = 0
    for (part_code, color_code), qty in sorted(counts.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        meta = _color_meta(color_code)
        total_parts += qty
        bom.append(
            {
                "part_code": part_code,
                "ldraw_color": int(color_code),
                "color_name": meta["name_en"],
                "color_family": meta["family"],
                "qty": int(qty),
            }
        )

    return {
        "total_parts": total_parts,
        "unique_parts": len(bom),
        "submodels_found": submodels_found,
        "bom": bom,
        "warnings": warnings,
    }


def extract_ldraw_scene(
    text: str,
    *,
    main_name: str = "",
    item_statuses: dict[tuple[str, int], str] | None = None,
    max_instances: int = 2000,
    max_primitives: int = 4000,
) -> dict[str, Any]:
    """Extract positioned 3D part instances, inline primitives, bounds, and steps from LDraw text."""
    blocks, main_key, _ = _split_ldraw_blocks(text, main_name=main_name)
    status_lookup = item_statuses or {}
    inst_limit = max(0, int(max_instances))
    prim_limit = max(0, int(max_primitives))

    instances: list[dict[str, Any]] = []
    primitives: list[dict[str, Any]] = []
    truncated = False
    budget_exceeded = False
    visits = 0
    max_step = 0

    min_x = min_y = min_z = math.inf
    max_x = max_y = max_z = -math.inf
    has_bounds = False

    def _expand_bounds(px: float, py: float, pz: float) -> None:
        nonlocal min_x, min_y, min_z, max_x, max_y, max_z, has_bounds
        if not has_bounds:
            min_x = max_x = px
            min_y = max_y = py
            min_z = max_z = pz
            has_bounds = True
            return
        if px < min_x:
            min_x = px
        elif px > max_x:
            max_x = px
        if py < min_y:
            min_y = py
        elif py > max_y:
            max_y = py
        if pz < min_z:
            min_z = pz
        elif pz > max_z:
            max_z = pz

    identity: tuple[float, ...] = (
        0.0, 0.0, 0.0,
        1.0, 0.0, 0.0,
        0.0, 1.0, 0.0,
        0.0, 0.0, 1.0,
    )

    def _walk(
        block_key: str,
        parent_xf: tuple[float, ...],
        inherited_color: int,
        inherited_hex: str | None,
        current_step: int,
        depth: int,
        visiting: frozenset[str],
    ) -> None:
        nonlocal truncated, budget_exceeded, visits, max_step
        if budget_exceeded or (len(instances) >= inst_limit and len(primitives) >= prim_limit and truncated):
            return
        step = current_step
        for raw_line in blocks.get(block_key, ()):
            if budget_exceeded or (len(instances) >= inst_limit and len(primitives) >= prim_limit and truncated):
                return
            visits += 1
            if visits > MAX_VISIT_BUDGET:
                truncated = True
                budget_exceeded = True
                return
            stripped = raw_line.strip()
            if not stripped:
                continue
            lead = stripped[0]
            if lead == "0":
                if depth == 0:
                    tokens = stripped.split()
                    if len(tokens) >= 2 and tokens[1].upper() == "STEP":
                        step += 1
                continue

            if lead == "1":
                tokens = stripped.split()
                if len(tokens) < 15 or tokens[0] != "1":
                    continue
                raw_color, raw_hex, _ = _parse_ldraw_color(tokens[1])
                if raw_color == 16:
                    effective_color = inherited_color
                    effective_hex = inherited_hex
                else:
                    effective_color = raw_color
                    effective_hex = raw_hex

                try:
                    vals = tuple(float(t) for t in tokens[2:14])
                except ValueError:
                    continue
                if not all(math.isfinite(v) for v in vals):
                    continue

                raw_part = " ".join(tokens[14:]).strip()
                if not raw_part:
                    continue

                world_xf = _compose_transform(parent_xf, vals)
                sub_key = _normalize_submodel_key(raw_part)
                if sub_key in blocks:
                    if sub_key in visiting or depth >= MAX_SUBMODEL_DEPTH:
                        continue
                    _walk(
                        sub_key,
                        world_xf,
                        effective_color,
                        effective_hex,
                        step,
                        depth + 1,
                        visiting | {sub_key},
                    )
                    if budget_exceeded or (len(instances) >= inst_limit and len(primitives) >= prim_limit and truncated):
                        return
                    continue

                if len(instances) >= inst_limit:
                    truncated = True
                    continue

                part_code = normalize_part_code(raw_part)
                if not part_code:
                    continue

                w, hh, dd, has_studs = _lookup_part_dims(part_code)
                wx, wy, wz, a, b, c, d, e, f, g, h, i = world_xf
                hw, hd = w * 0.5, dd * 0.5
                y0 = -4.0 if has_studs else 0.0
                for lx in (-hw, hw):
                    for ly in (y0, hh):
                        for lz in (-hd, hd):
                            px, py, pz = _transform_point(world_xf, lx, ly, lz)
                            _expand_bounds(px, py, pz)

                if effective_hex is not None:
                    hex_color, alpha = effective_hex, 1.0
                else:
                    hex_color, alpha = _color_visual(effective_color)

                status = status_lookup.get((part_code, effective_color), "unknown")
                if step > max_step:
                    max_step = step
                instances.append(
                    {
                        "part_code": part_code,
                        "ldraw_color": int(effective_color),
                        "hex": hex_color,
                        "alpha": alpha,
                        "status": status,
                        "step": step,
                        "pos": [round(wx, 2), round(wy, 2), round(wz, 2)],
                        "rot": [
                            round(a, 4), round(b, 4), round(c, 4),
                            round(d, 4), round(e, 4), round(f, 4),
                            round(g, 4), round(h, 4), round(i, 4),
                        ],
                        "dims": [round(w, 2), round(hh, 2), round(dd, 2)],
                        "studs": has_studs,
                    }
                )
                continue

            if lead in ("3", "4"):
                tokens = stripped.split()
                vert_count = 3 if lead == "3" else 4
                expected_len = 2 + vert_count * 3
                if len(tokens) < expected_len or tokens[0] != lead:
                    continue
                if len(primitives) >= prim_limit:
                    truncated = True
                    continue
                raw_color, raw_hex, _ = _parse_ldraw_color(tokens[1])
                if raw_color == 16:
                    effective_color = inherited_color
                    effective_hex = inherited_hex
                else:
                    effective_color = raw_color
                    effective_hex = raw_hex

                try:
                    coords = [float(t) for t in tokens[2:expected_len]]
                except ValueError:
                    continue
                if not all(math.isfinite(v) for v in coords):
                    continue

                verts: list[list[float]] = []
                for idx in range(0, len(coords), 3):
                    vx, vy, vz = _transform_point(
                        parent_xf, coords[idx], coords[idx + 1], coords[idx + 2]
                    )
                    _expand_bounds(vx, vy, vz)
                    verts.append([round(vx, 2), round(vy, 2), round(vz, 2)])

                if effective_hex is not None:
                    hex_color, alpha = effective_hex, 1.0
                else:
                    hex_color, alpha = _color_visual(effective_color)

                if step > max_step:
                    max_step = step
                primitives.append(
                    {
                        "color": int(effective_color),
                        "hex": hex_color,
                        "alpha": alpha,
                        "step": step,
                        "verts": verts,
                    }
                )

    _walk(main_key, identity, 16, None, 1, 0, frozenset({main_key}))

    if has_bounds:
        cx = (min_x + max_x) * 0.5
        cy = (min_y + max_y) * 0.5
        cz = (min_z + max_z) * 0.5
        dx = max_x - cx
        dy = max_y - cy
        dz = max_z - cz
        bounds = {
            "min": [round(min_x, 2), round(min_y, 2), round(min_z, 2)],
            "max": [round(max_x, 2), round(max_y, 2), round(max_z, 2)],
            "center": [round(cx, 2), round(cy, 2), round(cz, 2)],
            "radius": round(math.sqrt(dx * dx + dy * dy + dz * dz), 2),
        }
    else:
        bounds = {
            "min": [0.0, 0.0, 0.0],
            "max": [0.0, 0.0, 0.0],
            "center": [0.0, 0.0, 0.0],
            "radius": 0.0,
        }

    return {
        "instances": instances,
        "primitives": primitives,
        "bounds": bounds,
        "instance_count": len(instances),
        "primitive_count": len(primitives),
        "step_count": max_step,
        "truncated": truncated,
    }


def _exact_color_rank(
    ldraw_color: int,
    bom_color_name: str,
    inv_raw: str,
) -> int:
    """Return 0 for exact color match, 1 for safe alias/modifier-clean match, -1 for mismatch."""
    inv_en = _norm_color_en(inv_raw)
    inv_tr = _norm_color_token(inv_raw)
    if not inv_en and not inv_tr:
        return -1

    meta = LDRAW_COLOR_MAP.get(ldraw_color)
    candidates_en: list[str] = []
    candidates_tr: list[str] = []
    if bom_color_name:
        candidates_en.append(_norm_color_en(bom_color_name))
        candidates_tr.append(_norm_color_token(bom_color_name))
    if meta:
        candidates_en.append(_norm_color_en(meta["name_en"]))
        candidates_tr.append(_norm_color_token(meta["name_tr"]))

    for cand in candidates_en:
        if cand and inv_en == cand:
            return 0
    for cand in candidates_tr:
        if cand and inv_tr == cand:
            return 0

    # Check direct alias map (skip generic Main Color 16)
    if ldraw_color != 16:
        mapped = COLOR_NAME_TO_LDRAW.get(inv_en)
        if mapped is None:
            mapped = COLOR_NAME_TO_LDRAW.get(inv_tr)
        if mapped == ldraw_color:
            return 0

    # Token subset check without conflicting shade qualifiers (e.g., Red vs Dark Red must NOT match)
    inv_tokens = set(inv_tr.split()) | set(inv_en.split())
    inv_quals = inv_tokens & _SHADE_QUALIFIERS
    for cand in (*candidates_en, *candidates_tr):
        if not cand:
            continue
        cand_tokens = set(cand.split())
        cand_quals = cand_tokens & _SHADE_QUALIFIERS
        if inv_quals != cand_quals:
            continue
        if cand_tokens and (cand_tokens.issubset(inv_tokens) or inv_tokens.issubset(cand_tokens)):
            return 1

    return -1


def analyze_buildability(
    conn: sqlite3.Connection,
    warehouse_id: int,
    bom_result: dict[str, Any],
    match_mode: str = "exact",
) -> dict[str, Any]:
    """Compare a parsed BOM against active warehouse stock without double-counting physical rows."""
    mode = str(match_mode or "exact").strip().lower()
    if mode not in VALID_MATCH_MODES:
        raise LDrawError("errors.ldraw_invalid_match_mode")

    wid = int(warehouse_id)
    db_rows = conn.execute(
        """
        SELECT part_id, part_code, color, color_family, quantity
        FROM parts
        WHERE warehouse_id = ? AND inventory_status = 'Active'
        ORDER BY part_id ASC
        """,
        (wid,),
    ).fetchall()

    pool: list[dict[str, Any]] = []
    by_code: dict[str, list[int]] = defaultdict(list)
    for row in db_rows:
        norm_code = normalize_part_code(row["part_code"] or "")
        if not norm_code:
            continue
        raw_color = str(row["color"] or "").strip()
        fam = normalize_color_family(row["color_family"]) or infer_color_family(raw_color)
        if fam not in COLOR_FAMILIES:
            fam = "multicolor_other"
        idx = len(pool)
        pool.append(
            {
                "part_code": norm_code,
                "color_raw": raw_color,
                "color_family": fam,
                "remaining": max(0, int(row["quantity"] or 0)),
            }
        )
        by_code[norm_code].append(idx)

    items: list[dict[str, Any]] = []
    total_required = 0
    total_available = 0
    total_missing = 0
    unique_complete = 0
    unique_missing = 0

    for entry in bom_result.get("bom") or ():
        part_code = normalize_part_code(str(entry.get("part_code") or ""))
        ldraw_color = int(entry.get("ldraw_color", 16))
        color_name = str(entry.get("color_name") or _color_meta(ldraw_color)["name_en"])
        color_family = str(entry.get("color_family") or _color_meta(ldraw_color)["family"])
        if color_family not in COLOR_FAMILIES:
            color_family = "multicolor_other"
        required = max(0, int(entry.get("qty") or 0))

        candidates: list[tuple[int, int]] = []
        for idx in by_code.get(part_code, ()):
            p = pool[idx]
            if p["remaining"] <= 0:
                continue
            exact_rank = _exact_color_rank(ldraw_color, color_name, p["color_raw"])
            if mode == "exact":
                if exact_rank >= 0:
                    candidates.append((exact_rank, idx))
            elif mode == "color_family":
                if exact_rank >= 0:
                    candidates.append((exact_rank, idx))
                elif p["color_family"] == color_family:
                    candidates.append((2, idx))
            else:  # any_color
                if exact_rank >= 0:
                    candidates.append((exact_rank, idx))
                elif p["color_family"] == color_family:
                    candidates.append((2, idx))
                else:
                    candidates.append((3, idx))

        candidates.sort(key=lambda pair: (pair[0], pair[1]))

        need = required
        available = 0
        for _, idx in candidates:
            if need <= 0:
                break
            take = min(need, pool[idx]["remaining"])
            if take > 0:
                pool[idx]["remaining"] -= take
                available += take
                need -= take

        missing = max(0, required - available)
        if missing == 0:
            status = "ok"
            unique_complete += 1
        elif available > 0:
            status = "partial"
            unique_missing += 1
        else:
            status = "missing"
            unique_missing += 1

        total_required += required
        total_available += available
        total_missing += missing

        items.append(
            {
                "part_code": part_code,
                "ldraw_color": ldraw_color,
                "color_name": color_name,
                "color_family": color_family,
                "required": required,
                "available": available,
                "missing": missing,
                "status": status,
            }
        )

    buildability_pct = (
        100.0 if total_required == 0 else round((total_available / total_required) * 100.0, 1)
    )
    missing_items = [it for it in items if it["missing"] > 0]

    return {
        "match_mode": mode,
        "total_required": total_required,
        "total_available": total_available,
        "total_missing": total_missing,
        "buildability_pct": buildability_pct,
        "unique_required": len(items),
        "unique_complete": unique_complete,
        "unique_missing": unique_missing,
        "submodels_found": int(bom_result.get("submodels_found", 0)),
        "items": items,
        "missing_items": missing_items,
        "warnings": list(bom_result.get("warnings") or []),
    }


def _sanitize_header_line(text: str) -> str:
    return _CR_LF_RE.sub(" ", str(text or "")).strip()


def resolve_ldraw_color_code(color_name: str = "", color_family: str = "") -> int:
    """Resolve an inventory color name or canonical color family to an LDraw color code."""
    en_key = _norm_color_en(color_name)
    tr_key = _norm_color_token(color_name)
    if en_key in COLOR_NAME_TO_LDRAW:
        return COLOR_NAME_TO_LDRAW[en_key]
    if tr_key in COLOR_NAME_TO_LDRAW:
        return COLOR_NAME_TO_LDRAW[tr_key]
    fam = normalize_color_family(color_family) or infer_color_family(color_name)
    return FAMILY_TO_LDRAW_COLOR.get(fam, 16)


def export_parts_as_ldr_tray(parts_rows: list[dict[str, Any]], title: str = "Parts Tray") -> str:
    """Export inventory parts as an LDraw grid tray (.ldr) with 10 columns spaced 80 LDU apart."""
    safe_title = _sanitize_header_line(title) or "Parts Tray"
    lines: list[str] = [
        f"0 {safe_title}",
        "0 Name: parts_tray.ldr",
        "0 Author: Inventory Export",
    ]
    placed = 0
    for row in parts_rows:
        raw_code = str(row.get("part_code") or "")
        safe_code = normalize_part_code(_sanitize_header_line(raw_code))
        if not safe_code:
            continue
        color_name = str(row.get("color") or row.get("color_name") or "")
        color_family = str(row.get("color_family") or "")
        color_code = resolve_ldraw_color_code(color_name, color_family)
        x = (placed % 10) * 80
        z = (placed // 10) * 80
        lines.append(f"1 {color_code} {x} 0 {z} 1 0 0 0 1 0 0 0 1 {safe_code}.dat")
        placed += 1
    return "\n".join(lines) + "\n"
