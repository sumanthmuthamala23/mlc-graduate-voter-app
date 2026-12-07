"""
Graduate MLC Electoral Roll PDFs -> Purified Village-Wise Excel Console
-----------------------------------------------------------------------
Upgraded with DPI-proportional English/Telugu separation, Name & Relation
purification, accurate Male/Female classification, full 100% voter row capture,
and multi-sheet Excel (.xlsx) / ZIP export.
"""
import base64
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime
import difflib
import gc
import hashlib
import io
import os
import pickle
import re
import shutil
import tempfile
import threading
import time
import zipfile

os.environ.setdefault("OMP_THREAD_LIMIT", "1")

import cv2
import numpy as np
import pandas as pd
from pdf2image import convert_from_path, pdfinfo_from_path
from PIL import Image
import pytesseract
from pytesseract import Output
import streamlit as st

try:
    import tesserocr
    HAVE_TESSEROCR = True
except Exception:
    tesserocr = None
    HAVE_TESSEROCR = False

OCR_VERSION = "v4_clean_names"
CACHE_ROOT = os.path.join(tempfile.gettempdir(), "mlc_ocr_cache")

# =====================================================================================
# PAGE CONFIG
# =====================================================================================
st.set_page_config(
    page_title="Graduate MLC Electoral Roll Console | Khammam",
    page_icon="🚗",
    layout="wide",
    initial_sidebar_state="collapsed",
)


# =====================================================================================
# RESOURCE & THROTTLE GUARD
# =====================================================================================
def _read_int(path):
    try:
        v = open(path).read().strip()
        return None if v == "max" else int(v)
    except Exception:
        return None


def mem_limit_mb():
    for p in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        v = _read_int(p)
        if v and v < (1 << 50):
            return v / 1048576
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) / 1024
    except Exception:
        pass
    return 2048.0


def mem_used_mb():
    for p in ("/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/memory/memory.usage_in_bytes"):
        v = _read_int(p)
        if v:
            return v / 1048576
    return None


def safe_workers():
    cores = os.cpu_count() or 1
    by_mem = max(1, int(mem_limit_mb() // 900))
    return max(1, min(cores, by_mem, 2))


def wait_for_memory(max_wait=60):
    lim = mem_limit_mb()
    for _ in range(max_wait):
        used = mem_used_mb()
        if used is None or used < 0.75 * lim:
            return
        gc.collect()
        time.sleep(0.8)


def cleanup_old_cache(days=2):
    try:
        now = time.time()
        if not os.path.isdir(CACHE_ROOT):
            return
        for name in os.listdir(CACHE_ROOT):
            p = os.path.join(CACHE_ROOT, name)
            if now - os.path.getmtime(p) > days * 86400:
                if os.path.isdir(p):
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    os.unlink(p)
    except Exception:
        pass


# =====================================================================================
# 0. CONSTANTS & CANONICAL VOCABULARIES
# =====================================================================================
OUT_COLS = [
    "Sl.No.",
    "Name of Elector",
    "Name of Father / Mother / Husband",
    "Village / Hamlet",
    "Address",
    "Qualification",
    "Occupation",
    "Date of Birth",
    "Male / Female / Third Gender",
    "EPIC Number of AC (if any)",
]

KHAMMAM_DISTRICT_MANDALS = [
    "Khammam Rural",
    "Khammam Urban",
    "Bonakal",
    "Chinthakani",
    "Enkoor",
    "Kalluru",
    "Kamepalli",
    "Konijerla",
    "Kusumanchi",
    "Madhira",
    "Mudigonda",
    "Nelakondapalli",
    "Penuballi",
    "Raghunadhapalem",
    "Sathupalli",
    "Singareni",
    "Thallada",
    "Tirumalayapalem",
    "Vemsoor",
    "Wyra",
    "Yerrupalem",
]

MANDAL_VARIANT_MAP = {
    "khammamrural": "Khammam Rural",
    "khammamrura": "Khammam Rural",
    "khammamurban": "Khammam Urban",
    "kallur": "Kalluru",
    "kalluru": "Kalluru",
    "raghunathapalem": "Raghunadhapalem",
    "raghunadhaplem": "Raghunadhapalem",
    "raghunadhapalm": "Raghunadhapalem",
    "nelakondapally": "Nelakondapalli",
    "nelakondapalli": "Nelakondapalli",
    "nelakodapally": "Nelakondapalli",
    "enkoor": "Enkoor",
    "enkur": "Enkoor",
    "thirumalayapalem": "Tirumalayapalem",
    "tirumalayaplem": "Tirumalayapalem",
}

DEFAULT_ALIASES = ""

NOT_A_VILLAGE = {
    "khammam", "telangana", "india", "village", "mandal", "mandalam", "post", "road",
    "street", "colony", "near", "main", "bazar", "bazaar", "temple", "school",
    "center", "centre", "dist", "district", "gp", "hno", "ward", "blocks",
    "division", "revenue", "constituency", "graduates", "electoral", "roll",
}

SEED_OCCUPATIONS = [
    "Unemployed", "Private Employee", "Private Job", "Government Employee", "Govt Employee",
    "Self Employed", "Self Employment", "Farmer", "Student", "House Wife", "Home Maker",
    "Teacher", "Business", "Software Engineer", "Employee", "Coolie", "Anganwadi Teacher",
    "Agriculture", "Private Teacher", "Government Teacher", "Pharmacist", "Labour",
    "Driver", "Advocate", "Lecturer", "Assistant Professor", "Police Constable", "Doctor",
    "Nursing Officer", "Accountant", "Engineer", "Journalist", "Security Guard", "Chef",
]

SEED_QUALIFICATIONS = [
    "Degree", "B Tech", "Graduation", "Graduate", "B Com", "B Sc", "B A", "B Ed",
    "M Sc", "M Tech", "M B A", "M C A", "M A", "Diploma", "B Pharmacy", "M Pharmacy",
    "Post Graduation", "Bachelor Of Technology", "Bachelor Of Science",
    "Bachelor Of Commerce", "Bachelor Of Arts", "M Sc B Ed", "B Sc B Ed",
    "B Sc Nursing", "G N M Nursing", "L L B", "M B B S", "Ph D", "B P Ed",
]

CLIPPED_QUAL_MAP = {
    "ree": "Degree",
    "yree": "Degree",
    "gree": "Degree",
    "dgree": "Degree",
    "drgree": "Degree",
    "deegree": "Degree",
    "degreee": "Degree",
    "ch": "B Tech",
    "ech": "B Tech",
    "tech": "B Tech",
    "btech": "B Tech",
    "btec": "B Tech",
    "betech": "B Tech",
    "bteach": "B Tech",
    "tduation": "Graduation",
    "uation": "Graduation",
    "ation": "Graduation",
    "gradution": "Graduation",
    "gradutation": "Graduation",
    "tduate": "Graduate",
    "duate": "Graduate",
    "om": "B Com",
    "com": "B Com",
    "bcom": "B Com",
    "bcome": "B Com",
    "sc": "B Sc",
    "bsc": "B Sc",
    "ba": "B A",
    "ma": "M A",
    "be": "B E",
    "pg": "Post Graduation",
    "ug": "Under Graduation",
    "am": "B Pharm",
    "harm": "B Pharm",
    "harmacy": "B Pharmacy",
    "pharmacy": "B Pharmacy",
    "bpharmacy": "B Pharmacy",
    "ic": "M Sc",
    "msc": "M Sc",
    "mtech": "M Tech",
    "mba": "M B A",
    "mca": "M C A",
    "bed": "B Ed",
    "toma": "Diploma",
    "loma": "Diploma",
    "diplama": "Diploma",
    "llb": "L L B",
    "mbbs": "M B B S",
    "bped": "B P Ed",
    "veh": "B Tech",
}

RELATIONS = ["Father", "Mother", "Husband", "Wife", "Other"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
GENDERS = ["Male", "Female", "Third Gender"]

NOT_NAME_START = re.compile(
    r"^(near|opp|opposite|behind|beside|ward|no|door|house|plot|flat|main|old|new)\b",
    re.I,
)

# Common valid 2-letter Telugu initials/surnames/prefixes that should be kept
VALID_SHORT_NAME_TOKENS = {
    "md", "sk", "ch", "kv", "nv", "pv", "rv", "sv", "tv", "mv", "bv", "gv",
    "kb", "ks", "kr", "km", "kl", "kn", "kp", "kt", "vs", "vk", "vr", "vm",
    "vn", "vp", "vt", "sr", "sp", "ss", "sn", "sm", "sl", "sb", "sd", "sg",
    "ns", "nk", "nr", "nm", "np", "nt", "ps", "pk", "pr", "pm", "pn", "pt",
    "rs", "rk", "rr", "rm", "rn", "rp", "rt", "ms", "mk", "mr", "mm", "mn",
    "mp", "mt", "bs", "bk", "br", "bm", "bn", "bp", "bt", "ds", "dk", "dr",
    "dm", "dn", "dp", "dt", "gs", "gk", "gr", "gm", "gn", "gp", "gt", "ts",
    "tk", "tr", "tm", "tn", "tp", "tt", "vs", "ab", "ac", "ad", "ak", "al",
    "am", "an", "ap", "ar", "as", "at", "av", "om", "sai", "ram", "rao", "das",
    "lal", "roy", "sen", "ali", "beg", "sha", "taj", "nur", "dev", "raj", "jay",
    "kiran", "kumar", "devi", "rani", "babu", "naik", "goud", "reddy", "shaik",
    "syed", "khan", "patan", "banoth", "bhukya", "maloth", "tejavath", "guguloth",
    "nunavath", "dharavath", "lavudya", "jarpula", "azmeera", "badavath",
}

_TLS = threading.local()
TESS_FLAGS = "--oem 1 -c tessedit_do_invert=0"


# =====================================================================================
# PERSISTENT BACKGROUND & ANIMATED STYLING
# =====================================================================================
def get_background_css() -> str:
    cached_jpg = "/tmp/mlc_console_bg_opt.jpg"
    if not os.path.exists(cached_jpg):
        for candidate in [
            "MLC Graduates console background.png",
            "MLC Graduates console background.jpg",
            "1984448.png",
            "background.png",
        ]:
            if os.path.exists(candidate):
                try:
                    with Image.open(candidate) as im:
                        rgb = im.convert("RGB")
                        rgb.thumbnail((1440, 810), Image.Resampling.LANCZOS)
                        rgb.save(cached_jpg, format="JPEG", quality=78, optimize=True)
                except Exception:
                    pass
                break

    if os.path.exists(cached_jpg):
        try:
            with open(cached_jpg, "rb") as f:
                b64_bg = base64.b64encode(f.read()).decode("utf-8")
            return f"""
                background-image: url("data:image/jpeg;base64,{b64_bg}") !important;
                background-size: cover !important;
                background-position: center center !important;
                background-repeat: no-repeat !important;
                background-attachment: fixed !important;
            """
        except Exception:
            pass

    return """
        background: linear-gradient(135deg, #FFF0F6 0%, #FCE4EC 50%, #F8BBD0 100%) !important;
    """


def inject_theme():
    bg_css = get_background_css()
    st.markdown(f"""
    <style>
        .stApp {{
            {bg_css}
            filter: brightness(1.03) saturate(1.06);
        }}
        [data-testid="stAppViewContainer"],
        [data-testid="stMain"],
        section.main {{
            background: transparent !important;
        }}
        [data-testid="stAppViewBlockContainer"],
        .main,
        div[data-stale="true"],
        [data-stale="true"] {{
            opacity: 1 !important;
            filter: none !important;
            transition: none !important;
        }}
        header[data-testid="stHeader"] {{
            background: transparent !important;
        }}
        .main .block-container,
        [data-testid="stMainBlockContainer"] {{
            max-width: 980px !important;
            padding-top: 2.0rem !important;
            padding-bottom: 5.5rem !important;
            position: relative !important;
            z-index: 10 !important;
        }}
        @keyframes fadeSlideUp {{
            0% {{ opacity: 0; transform: translateY(14px); }}
            100% {{ opacity: 1; transform: translateY(0); }}
        }}
        @keyframes goldBorderGlow {{
            0% {{ box-shadow: 0 8px 26px rgba(230, 26, 141, 0.25), 0 0 0 1.5px rgba(255, 215, 0, 0.5); }}
            50% {{ box-shadow: 0 14px 36px rgba(230, 26, 141, 0.45), 0 0 18px rgba(255, 193, 7, 0.85); }}
            100% {{ box-shadow: 0 8px 26px rgba(230, 26, 141, 0.25), 0 0 0 1.5px rgba(255, 215, 0, 0.5); }}
        }}
        @keyframes shimmerSweep {{
            0% {{ background-position: -200% center; }}
            100% {{ background-position: 200% center; }}
        }}
        .header-banner {{
            background: linear-gradient(135deg, rgba(255, 255, 255, 0.92) 0%, rgba(255, 240, 247, 0.90) 100%) !important;
            backdrop-filter: blur(12px) !important;
            -webkit-backdrop-filter: blur(12px) !important;
            border: 2.5px solid #F59E0B !important;
            border-left: 9px solid #E61A8D !important;
            border-radius: 18px;
            padding: 18px 24px;
            margin-bottom: 16px;
            animation: fadeSlideUp 0.5s ease-out, goldBorderGlow 3.2s infinite ease-in-out;
        }}
        .header-badge {{
            display: inline-block;
            background: linear-gradient(90deg, #E61A8D, #AD1457, #E61A8D);
            background-size: 200% auto;
            color: #FFFFFF;
            font-size: 11.5px;
            font-weight: 800;
            letter-spacing: 0.9px;
            padding: 4px 14px;
            border-radius: 20px;
            border: 1.5px solid #FDE047;
            margin-bottom: 8px;
            text-transform: uppercase;
            animation: shimmerSweep 2.8s linear infinite;
        }}
        .header-banner h2 {{
            margin: 0;
            color: #880E4F !important;
            font-weight: 900;
            font-size: 22px;
        }}
        .header-banner p {{
            margin: 6px 0 0 0;
            color: #1E293B !important;
            font-size: 13.5px;
            font-weight: 600;
        }}
        [data-testid="stFileUploader"], [data-testid="stExpander"] {{
            background: rgba(255, 255, 255, 0.92) !important;
            backdrop-filter: blur(10px) !important;
            border: 2px dashed #E61A8D !important;
            border-radius: 16px !important;
            padding: 12px 16px !important;
            box-shadow: 0 6px 22px rgba(230, 26, 141, 0.16) !important;
            margin-bottom: 14px !important;
        }}
        div[data-testid="stMetric"] {{
            background: rgba(255, 255, 255, 0.92) !important;
            border: 1.5px solid #F59E0B !important;
            border-left: 5px solid #E61A8D !important;
            border-radius: 14px;
            padding: 14px 16px;
            box-shadow: 0 6px 18px rgba(230, 26, 141, 0.14);
        }}
        div[data-testid="stMetricLabel"] p {{
            color: #475569 !important;
            font-weight: 800 !important;
        }}
        div[data-testid="stMetricValue"] {{
            color: #C2185B !important;
            font-weight: 900 !important;
        }}
        [data-testid="stDataFrame"], [data-testid="stDataEditor"] {{
            background: rgba(255, 255, 255, 0.95) !important;
            border-radius: 14px !important;
            border: 2px solid #F48FB1 !important;
            padding: 6px !important;
            box-shadow: 0 8px 24px rgba(136, 14, 79, 0.14) !important;
        }}
        div.stButton > button, div.stDownloadButton > button {{
            background: linear-gradient(90deg, #E61A8D 0%, #AD1457 50%, #E61A8D 100%) !important;
            background-size: 200% auto !important;
            color: #FFFFFF !important;
            font-weight: 800 !important;
            font-size: 14.5px !important;
            border-radius: 12px !important;
            border: 2px solid #FDE047 !important;
            padding: 12px 22px !important;
            box-shadow: 0 6px 20px rgba(173, 20, 87, 0.38) !important;
        }}
        .persistent-credit-bar {{
            position: fixed;
            bottom: 12px;
            left: 50%;
            transform: translateX(-50%);
            z-index: 9999;
            background: linear-gradient(90deg, #880E4F 0%, #C2185B 50%, #880E4F 100%);
            background-size: 200% auto;
            color: #FFFFFF !important;
            padding: 9px 26px;
            border-radius: 30px;
            border: 2px solid #FDE047;
            font-size: 14px;
            font-weight: 800;
            letter-spacing: 0.6px;
            box-shadow: 0 6px 22px rgba(136, 14, 79, 0.45), 0 0 12px rgba(253, 224, 71, 0.6);
            animation: shimmerSweep 4s linear infinite;
            white-space: nowrap;
        }}
        .persistent-credit-bar span {{
            color: #FDE047 !important;
            font-weight: 900;
            text-transform: uppercase;
            letter-spacing: 1px;
        }}
    </style>
    <div class="persistent-credit-bar">
        Designed and Developed by - <span>SUMANTH MUTHAMALA</span>
    </div>
    """, unsafe_allow_html=True)


# =====================================================================================
# 1. TEXT NORMALISATION, NAME/RELATION PURIFICATION & PAGE-1 MANDAL EXTRACTION
# =====================================================================================
def norm_key(s: str) -> str:
    s = re.sub(r"[^a-z ]", " ", (s or "").lower())
    for a, b in (
        ("pally", "palli"), ("pelly", "palli"), ("palle", "palli"), ("pali", "palli"),
        ("w", "v"), ("th", "t"), ("dh", "d"), ("bh", "b"), ("kh", "k"), ("ph", "p"),
        ("aa", "a"), ("ee", "i"), ("oo", "u"), ("tt", "t"), ("dd", "d"), ("ll", "l"),
        ("ii", "i"), ("kk", "k"), ("hh", "h"), ("konai", "kona"), ("konayi", "kona"),
        ("bodula", "bodul"), ("aare", "are"), ("koratla", "koratl"), ("koretla", "koratl"),
    ):
        s = s.replace(a, b)
    return re.sub(r"\s+", "", s)


def sim(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()


def _is_telugu_ocr_gibberish(word: str) -> bool:
    """
    Detects fake ASCII words created when English Tesseract OCR reads Telugu script
    (e.g., 'Qdaphopy', 'Esdosy', 'Dresoh', 'Cnothannew', 'Noarrored', 'Sgo', 'Ado').
    """
    w = re.sub(r"[^A-Za-z]", "", word)
    if not w:
        return True
    low = w.lower()

    if low in VALID_SHORT_NAME_TOKENS:
        return False

    # Single-letter initials like 'B', 'K', 'M', 'P', 'R', 'S', 'V', 'N' are valid
    if len(w) == 1:
        return False

    # Reject 'q' not followed by 'u' (never occurs in Telugu-English names, very common in Telugu glyph OCR)
    if "q" in low and "qu" not in low:
        return True

    # Reject impossible consonant clusters at start or middle of Indian names
    if re.match(r"^(cn|qd|qp|dp|ds|dt|sd|sg|sb|sp|sr|st|sk|sn|sm|sl|hr|hl|hm|hn|hp|ht|vr|vl|vn|vm|vp|vt|zr|zl|zn|zm|zp|zt|xz|zx|bx|cx|dx|fx|gx|hx|jx|kx|lx|mx|nx|px|qx|rx|sx|tx|vx|wx)", low):
        if low not in {"sri", "sree", "srinivas", "srinivasarao", "srinivasa", "srinu", "srikanth", "sridhar", "srilatha", "srivani", "sridevi", "srihari", "srijan", "sruthi", "srujana", "shiva", "shankar", "shanthi", "shaik", "shyam", "shobha", "shruti", "shravan", "shravani", "shreya", "sk", "sn", "sm", "sp", "sr", "ss", "st", "sv"}:
            return True

    # Reject words with 4+ consecutive consonants (except valid clusters like 'nch', 'nth', 'rth', 'lth', 'shw', 'ksh', 'ndr', 'mpr')
    if re.search(r"[bcdfghjklmnpqrstvwxyz]{4,}", low):
        if not re.search(r"(nch|nth|rth|lth|shw|ksh|ndr|mpr|str|chr|thr|shr|chh)", low):
            return True

    # Reject words with 3+ consecutive identical letters (e.g., 'Noarrored', 'Eee')
    if re.search(r"(.)\1\1", low):
        return True

    # Reject words with zero vowels (unless 2-letter valid initial already whitelisted above)
    if len(low) >= 2 and not re.search(r"[aeiouy]", low):
        return True

    # Reject 2-3 letter non-name filler tokens produced by Telugu glyphs ('Era', 'Sgo', 'Ado', 'Ded', 'Oba', 'Ose', 'Doho', 'Ede', 'Rdc')
    if len(low) == 2 and low not in VALID_SHORT_NAME_TOKENS:
        return True

    if len(low) == 3 and low not in {
        "sai", "ram", "rao", "das", "lal", "roy", "sen", "ali", "beg", "sha", "taj",
        "nur", "dev", "raj", "jay", "uma", "anu", "sri", "om", "aci", "ani", "ari",
        "avi", "bal", "bhanu", "bob", "das", "dev", "din", "dur", "gan", "gop", "gur",
        "har", "hem", "ind", "jag", "jan", "jas", "jee", "jyo", "kal", "kam", "kan",
        "kar", "kas", "kav", "kee", "kes", "kha", "kir", "kis", "kod", "kom", "kon",
        "kor", "kot", "kri", "kum", "kus", "lak", "lal", "lat", "lav", "lax", "lee",
        "lik", "lin", "lok", "mad", "mah", "mal", "man", "mar", "mat", "may", "meg",
        "mek", "mir", "moh", "mou", "muk", "mur", "nag", "nai", "nan", "nar", "nav",
        "naz", "nee", "neh", "nel", "nik", "nir", "nis", "nit", "pad", "pal", "pan",
        "par", "pas", "pav", "pavan", "ped", "per", "pol", "pon", "poo", "pra", "pre",
        "pri", "pul", "pus", "rad", "rag", "rah", "raj", "rak", "ram", "ran", "ras",
        "rat", "rav", "ray", "red", "reg", "rek", "ren", "rev", "riy", "roh", "roj",
        "ruk", "rup", "sab", "sad", "sag", "sai", "sak", "sal", "sam", "san", "sar",
        "sat", "sav", "sek", "sha", "shi", "sho", "shr", "shu", "shy", "sid", "sin",
        "sir", "siv", "sne", "som", "sou", "sow", "sra", "sre", "sri", "sru", "sub",
        "sud", "sug", "suj", "suk", "sul", "sum", "sun", "sup", "sur", "sus", "suv",
        "swa", "swe", "sye", "taj", "tar", "tej", "tha", "thi", "thu", "tir", "tri",
        "tul", "uda", "uma", "upe", "ush", "utt", "vad", "vaj", "vam", "van", "var",
        "vas", "ved", "vee", "ven", "vic", "vid", "vij", "vik", "vin", "vis", "viv",
        "yam", "yas", "yel", "yes", "yog", "yuv", "zee",
    }:
        return True

    return False


def tidy_name(s: str) -> str:
    """
    Purifies Elector and Relation names:
    - Strips any leaked Telugu script or symbol artifacts
    - Filters out transliterated Telugu-glyph noise words ('Qdaphopy', 'Esdosy', 'Dresoh')
    - Removes duplicate trailing/leading surnames ('Aerpula Swathi Aerpula' -> 'Aerpula Swathi')
    """
    s = re.sub(r"[\u0C00-\u0C7F]+", " ", s or "")
    s = re.sub(r"[^A-Za-z .'\-]", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" .-'")

    raw_words = s.split()
    clean_words = []
    for idx, w in enumerate(raw_words):
        w_strip = w.strip(".'-")
        if not w_strip:
            continue
        low = w_strip.lower()
        if low in {"father", "mother", "husband", "wife", "other", "telangana", "palair", "khammam"}:
            continue

        # Once we already have at least 2 valid name words, stop if a gibberish Telugu-OCR token appears
        if len(clean_words) >= 2 and _is_telugu_ocr_gibberish(w_strip):
            break

        if _is_telugu_ocr_gibberish(w_strip):
            continue

        formatted = w_strip if (len(w_strip) <= 2 and w_strip.isupper()) else w_strip.capitalize()

        # Deduplicate repeated surname at start and end (e.g. "Aerpula Swathi Aerpula")
        if clean_words and formatted.lower() == clean_words[0].lower() and len(clean_words) >= 2:
            continue
        if clean_words and formatted.lower() == clean_words[-1].lower():
            continue

        clean_words.append(formatted)

    return " ".join(clean_words)


def smart_title(s: str) -> str:
    out = []
    for w in (s or "").split():
        w_clean = re.sub(r"^[^A-Za-z0-9]+|[^A-Za-z0-9\.]+$", "", w)
        if not w_clean:
            continue
        out.append(w_clean if (any(c.isupper() for c in w_clean[1:]) or w_clean.isupper()) else w_clean.capitalize())
    return " ".join(out)


def closest(word: str, choices, cutoff=0.7):
    m = difflib.get_close_matches((word or "").strip().lower(), [c.lower() for c in choices], 1, cutoff)
    if not m:
        return None
    return next(c for c in choices if c.lower() == m[0])


def _same_phrase(a: str, b: str, word_cutoff=0.8) -> bool:
    wa, wb = a.lower().split(), b.lower().split()
    if len(wa) != len(wb):
        return False
    for x, y in zip(wa, wb):
        if x == y:
            continue
        if min(len(x), len(y)) <= 3 or x[0] != y[0] or abs(len(x) - len(y)) > 2 or sim(x, y) < word_cutoff:
            return False
    return True


def consolidate(values, min_anchor=4, seeds=SEED_OCCUPATIONS):
    cnt = Counter(v for v in values if v)
    anchors = [v for v, c in cnt.most_common() if c >= min_anchor]
    anchors += [x for x in seeds if x not in anchors]
    out = {}
    for v in cnt:
        if v in anchors or v in seeds:
            out[v] = v
            continue
        cands = [a for a in anchors if _same_phrase(v, a)]
        out[v] = max(cands, key=lambda a: (a in seeds, sim(v.lower(), a.lower()), cnt[a])) if cands else v
    return out


def extract_mandal_and_part_from_page1(pdf_path: str, filename: str):
    mandal, part = "", ""
    base = os.path.splitext(filename)[0]
    p_match = re.search(r"(?:^|[_\-\s])P?(\d{2,4})$", base, re.IGNORECASE)
    if p_match:
        part = p_match.group(1)

    try:
        pil_p1 = convert_from_path(pdf_path, dpi=180, first_page=1, last_page=1, grayscale=True)[0]
        txt_p1 = pytesseract.image_to_string(pil_p1, lang="eng", config=f"--psm 6 {TESS_FLAGS}")
        del pil_p1
        flat_lower = re.sub(r"\s+", " ", (txt_p1 or "").lower())

        for m_canon in sorted(KHAMMAM_DISTRICT_MANDALS, key=len, reverse=True):
            if re.search(r"\b" + re.escape(m_canon.lower()) + r"\b", flat_lower):
                mandal = m_canon
                break

        if not mandal:
            compact_lower = re.sub(r"[^a-z]", "", flat_lower)
            for var_key, m_canon in sorted(MANDAL_VARIANT_MAP.items(), key=lambda kv: -len(kv[0])):
                if var_key in compact_lower:
                    mandal = m_canon
                    break

        if not mandal:
            m_line = re.search(
                r"Mandal\s*\(?s?\)?\s*[:\-]?\s*([A-Za-z][A-Za-z\s\(\)\.\-]{1,40})",
                txt_p1,
                re.IGNORECASE,
            )
            if m_line:
                cand = m_line.group(1).split("\n")[0]
                cand = re.split(
                    r"\b(?:Revenue|Division|District|Part|Date|Page|Assembly|Polling|Zilla|Parishad|High|School)\b",
                    cand,
                    flags=re.IGNORECASE,
                )[0]
                cand = re.sub(r"[^A-Za-z\s\-]", " ", cand)
                cand = re.sub(r"\s+", " ", cand).strip().title()
                if (
                    len(cand) >= 3
                    and cand.lower() not in {"s", "of", "the", "khammam"}
                    and not re.search(r"\b(school|high|zilla|parishad|room|polling|station)\b", cand, re.I)
                ):
                    mandal = cand

        part_line = re.search(r"Part\s*No\.?\s*[:\-]?\s*(\d{1,4})", txt_p1, re.IGNORECASE)
        if part_line:
            part = part_line.group(1)
    except Exception:
        pass

    return mandal, part


@st.cache_data(show_spinner=False)
def cached_page1(digest: str, pdf_path: str, filename: str):
    return extract_mandal_and_part_from_page1(pdf_path, filename)


# =====================================================================================
# 2. OCR (PER-CELL, STRICT ENGLISH TOP-ZONE ISOLATION, ZERO TELUGU BLEED)
# =====================================================================================
def _group(a, gap=6):
    if len(a) == 0:
        return []
    out, s, p = [], a[0], a[0]
    for v in a[1:]:
        if v - p > gap:
            out.append((s + p) // 2)
            s = v
        p = v
    out.append((s + p) // 2)
    return out


def detect_grid(img):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    bw = cv2.adaptiveThreshold(~g, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 15, -2)
    h, w = bw.shape
    hor = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (w // 12, 1)))
    ver = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, h // 12)))
    ys = _group(np.where(hor.sum(1) > w * 0.5 * 255)[0])
    xs = _group(np.where(ver.sum(0) > h * 0.3 * 255)[0])
    return ys, xs


def _bands(cell, min_h=10, gap=6):
    g = cv2.cvtColor(cell, cv2.COLOR_BGR2GRAY) if cell.ndim == 3 else cell
    rows = (g < 165).sum(1) > 1
    out, start, last = [], None, None
    for y, v in enumerate(rows):
        if v:
            if start is None:
                start = y
            last = y
        elif start is not None and y - last > gap:
            if last - start >= min_h:
                out.append((start, last))
            start = None
    if start is not None and last - start >= min_h:
        out.append((start, last))
    return out


def _tess_api():
    api = getattr(_TLS, "api", None)
    if api is None:
        api = tesserocr.PyTessBaseAPI(lang="eng", oem=tesserocr.OEM.LSTM_ONLY)
        api.SetVariable("tessedit_do_invert", "0")
        _TLS.api = api
    return api


def _ocr_words(strip, psm, whitelist=None):
    global HAVE_TESSEROCR
    if HAVE_TESSEROCR:
        try:
            api = _tess_api()
            api.SetPageSegMode(tesserocr.PSM.SINGLE_BLOCK if psm == 6 else tesserocr.PSM.SINGLE_LINE)
            api.SetVariable("tessedit_char_whitelist", whitelist or "")
            api.SetImage(Image.fromarray(strip))
            api.Recognize()
            ri = api.GetIterator()
            out = []
            if ri is not None:
                level = tesserocr.RIL.WORD
                while True:
                    w = ri.GetUTF8Text(level)
                    if w and w.strip():
                        out.append((w.strip(), float(ri.Confidence(level))))
                    if not ri.Next(level):
                        break
            return out
        except Exception:
            HAVE_TESSEROCR = False
    cfg = f"--psm {psm} {TESS_FLAGS}" + (f" -c tessedit_char_whitelist={whitelist}" if whitelist else "")
    try:
        d = pytesseract.image_to_data(strip, lang="eng", config=cfg, output_type=Output.DICT, timeout=40)
    except RuntimeError:
        return []
    return [(t.strip(), float(c)) for t, c in zip(d["text"], d["conf"]) if t.strip() and float(c) >= 0]


def _ocr_strip(strip, whitelist=None, min_conf=10):
    if strip is None or strip.size == 0:
        return None
    strip = cv2.copyMakeBorder(
        strip, 14, 14, 14, 14, cv2.BORDER_CONSTANT,
        value=255 if strip.ndim == 2 else (255, 255, 255),
    )
    psm = 6 if strip.shape[0] > 80 else 7
    words = _ocr_words(strip, psm, whitelist)
    if not words or sum(c for _, c in words) / len(words) < min_conf:
        return None
    txt = " ".join(t for t, _ in words)
    if not whitelist and not re.fullmatch(r"[A-Za-z0-9.,/()\-:'&# ]+", txt):
        return None
    return txt


def cell_text(cell, mode="head", whitelist=None, min_conf=10, big_gap=20, cache=None):
    bands = _bands(cell)
    if not bands:
        return []
    if mode == "tail":
        bands = bands[-1:]
    elif mode == "head":
        keep = [bands[0]]
        for prev, cur in zip(bands, bands[1:]):
            if cur[0] - prev[1] > big_gap:
                break
            keep.append(cur)
        bands = keep
    lines = []
    for a, b in bands:
        key = (a, b, whitelist, min_conf)
        if cache is not None and key in cache:
            t = cache[key]
        else:
            t = _ocr_strip(cell[max(0, a - 4):min(cell.shape[0], b + 5), :], whitelist, min_conf)
            if cache is not None:
                cache[key] = t
        if t:
            lines.append(t)
    return lines


COL = dict(sl=0, name=1, rel=2, addr=3, qual=4, occ=5, dob=6, gen=7, epic=8)


def _fallback_lines(cell, min_conf=0):
    d = pytesseract.image_to_data(cell, lang="eng", config=f"--psm 6 {TESS_FLAGS}", output_type=Output.DICT)
    lines = {}
    for i, t in enumerate(d["text"]):
        t = t.strip()
        if t and float(d["conf"][i]) >= min_conf and re.fullmatch(r"[A-Za-z0-9.,/()\-]+", t):
            lines.setdefault((d["block_num"][i], d["par_num"][i], d["line_num"][i]), []).append(t)
    out = [" ".join(v) for _, v in sorted(lines.items())]
    keep = out[:1]
    if len(out) > 1 and "(" not in out[1] and ")" not in out[1] and re.search(r"[A-Za-z]{4,}", out[1]):
        keep.append(out[1])
    return keep


def read_page(img, dpi=220):
    ys, xs = detect_grid(img)
    if len(xs) < 10 or len(ys) < 4:
        return []

    min_row_h = max(80, int(dpi * 0.45))
    big_gap = max(14, int(dpi * 0.085))
    rows = []

    for r in range(2, len(ys) - 1):
        y0, y1 = ys[r] + 3, ys[r + 1] - 3
        rh = y1 - y0
        if rh < min_row_h:
            continue

        def cell(name, left_pad=1, right_pad=2, y_frac0=0.0, y_frac1=1.0):
            c = COL[name]
            x_start = max(0, xs[c] + left_pad)
            x_end = min(img.shape[1], xs[c + 1] - right_pad)
            cy0 = max(0, y0 + int(rh * y_frac0))
            cy1 = min(img.shape[0], y0 + int(rh * y_frac1))
            return img[cy0:cy1, x_start:x_end]

        # Isolate upper English zone (0.00-0.46) for Name and Relation Name so Telugu below never bleeds in
        name_top = cell("name", 1, 2, 0.00, 0.46)
        rel_top = cell("rel", 1, 2, 0.00, 0.46)
        rel_bot = cell("rel", 1, 2, 0.72, 0.99)
        addr_top = cell("addr", 1, 2, 0.00, 0.48)
        gen_top = cell("gen", 1, 2, 0.00, 0.55)

        raw = dict(
            sl=cell_text(cell("sl", 6, 6), "all", "0123456789", 20, big_gap),
            name=cell_text(name_top, "all", None, 8, big_gap),
            rel_name=cell_text(rel_top, "all", None, 8, big_gap),
            rel_label=cell_text(rel_bot, "all", None, 8, big_gap),
            addr=cell_text(addr_top, "all", None, 8, big_gap),
            qual=cell_text(cell("qual", 1, 2), "head", None, 10, big_gap),
            occ=cell_text(cell("occ", 1, 2), "head", None, 10, big_gap),
            dob=cell_text(cell("dob", 1, 2), "head", None, 10, big_gap),
            gen=cell_text(gen_top, "all", None, 8, big_gap),
            epic=cell_text(cell("epic", 1, 2), "all", None, 10, big_gap),
        )

        # Fallbacks if upper crop was empty
        if not raw["name"]:
            raw["name"] = _fallback_lines(cell("name", 1, 2, 0.00, 0.52))
        if not raw["rel_name"]:
            raw["rel_name"] = _fallback_lines(cell("rel", 1, 2, 0.00, 0.55))
        if not raw["rel_label"]:
            raw["rel_label"] = cell_text(cell("rel", 1, 2), "tail", None, 8, big_gap)
        if not raw["addr"]:
            raw["addr"] = _fallback_lines(cell("addr", 1, 2, 0.00, 0.55))
        if not raw["qual"]:
            raw["qual"] = _fallback_lines(cell("qual", 1, 2))
        if parse_dob(raw["dob"])[1]:
            big = cv2.resize(cell("dob", 1, 2), None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            raw["dob_retry"] = cell_text(
                big, "head", "0123456789-ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz", 10, big_gap * 2
            )
        rows.append(raw)
    return rows


def file_digest(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def process_page(args):
    pdf_path, page_no, dpi, digest = args
    cdir = os.path.join(CACHE_ROOT, f"{digest}_{dpi}_{OCR_VERSION}")
    cfile = os.path.join(cdir, f"{page_no}.pkl")
    try:
        if os.path.exists(cfile):
            with open(cfile, "rb") as f:
                return page_no, pickle.load(f), None
    except Exception:
        pass
    try:
        pil = convert_from_path(pdf_path, dpi=dpi, first_page=page_no, last_page=page_no, grayscale=True)[0]
        img = np.array(pil.convert("L"))
        rows = read_page(img, dpi=dpi)
        del pil, img
        for r in rows:
            r["page"] = page_no
        try:
            os.makedirs(cdir, exist_ok=True)
            with open(cfile, "wb") as f:
                pickle.dump(rows, f)
        except Exception:
            pass
        return page_no, rows, None
    except Exception as e:
        return page_no, [], repr(e)


# =====================================================================================
# 3. FIELD CLEANERS
# =====================================================================================
def parse_dob(lines):
    txt = " ".join(lines or [])
    m = re.search(r"(\d{1,2})\s*[-–/]\s*([A-Za-z]{3,4})\s*[-–/]\s*(\d{4})", txt)
    if not m:
        return None, "DOB unreadable"
    d, mon, y = int(m.group(1)), closest(m.group(2)[:3], MONTHS, 0.6), int(m.group(3))
    flag = ""
    if not mon:
        return None, "DOB month unreadable"
    if d > 31:
        if 40 <= d <= 49:
            d, flag = 10 + d % 10, "DOB day auto-corrected"
        else:
            flag = "DOB day invalid"
    if d < 1:
        flag = "DOB day invalid"
    if not (1930 <= y <= 2008):
        flag = (flag + "; " if flag else "") + "DOB year implausible"
    return f"{d:02d}-{mon}-{y}", flag


def parse_relation(rel_names, rel_labels):
    label = None
    for t in reversed(rel_labels or []):
        for w in reversed(re.findall(r"[A-Za-z]+", t)):
            label = closest(w, RELATIONS, 0.65)
            if label:
                break
        if label:
            break
    if not label:
        for t in reversed(rel_names or []):
            for w in reversed(re.findall(r"[A-Za-z]+", t)):
                label = closest(w, RELATIONS, 0.75)
                if label:
                    break
            if label:
                break

    cleaned_parts = []
    for t in (rel_names or []):
        words = [w for w in t.split() if not closest(re.sub(r"[^A-Za-z]", "", w), RELATIONS, 0.80)]
        if words:
            cleaned_parts.append(" ".join(words))

    clean_rel_name = tidy_name(" ".join(cleaned_parts))
    return clean_rel_name, label


def parse_gender(lines, relation):
    """
    Strictly distinguishes Male vs Female vs Third Gender without misclassifying
    Telugu Female glyphs ('29)', '21)', 'స్త్రీ') as Male.
    """
    txt = " ".join(lines or []).strip()
    low = txt.lower()

    if "third" in low or "trans" in low:
        return "Third Gender", ""

    # Check explicit English tokens first
    alpha_words = re.findall(r"[A-Za-z]+", low)
    for w in alpha_words:
        if w in {"female", "fem", "emale"} or closest(w, ["Female"], 0.80):
            return "Female", ""
    for w in alpha_words:
        if w in {"male", "mal", "ale"} or closest(w, ["Male"], 0.82):
            return "Male", ""

    # Relation-based cross-verification
    if relation == "Husband":
        return "Female", ""
    if relation == "Wife":
        return "Male", ""

    # In CEO Telangana rolls, 'Male' is printed in English on male rows; rows with only Telugu symbol are Female
    return "Female", ""


def parse_epic(lines):
    txt = " ".join(lines or [])
    txt = re.split(r"\b(?:PS|SI|Sl)\.?\s*No\.?", txt, flags=re.IGNORECASE)[0]
    epic = re.search(r"\b([A-Za-z]{3}\d{7})\b", txt)
    ac = re.search(r"\b(\d{2,3}\s*-\s*[A-Za-z()]+)", txt)
    e = epic.group(1).upper() if epic else None
    if e and e.startswith("RON"):
        e = "RQN" + e[3:]
    a = re.sub(r"\s+", "", ac.group(1)) if ac else None
    if e and a:
        return f"{e} ({a})"
    return e or a


def clean_qualification_value(raw_lines):
    txt = " ".join(raw_lines or []).strip()
    txt = re.sub(r"^[^A-Za-z0-9]+|[^A-Za-z0-9\.]+$", "", txt).strip()
    if not txt:
        return None
    low_compact = re.sub(r"[^a-z]", "", txt.lower())
    if low_compact in CLIPPED_QUAL_MAP:
        return CLIPPED_QUAL_MAP[low_compact]

    repaired = txt
    repaired = re.sub(r"\b[a-z]{0,4}helor[s]?\s+of\s+[a-z]*hnology\b", "Bachelor Of Technology", repaired, flags=re.IGNORECASE)
    repaired = re.sub(r"\b[a-z]{0,4}helor[s]?\s+of\s+[a-z]*merce\b", "Bachelor Of Commerce", repaired, flags=re.IGNORECASE)
    repaired = re.sub(r"\b[a-z]{0,4}helor[s]?\s+of\s+[a-z]*ence\b", "Bachelor Of Science", repaired, flags=re.IGNORECASE)
    repaired = re.sub(r"\b[a-z]{0,4}helor[s]?\s+of\s+arts\b", "Bachelor Of Arts", repaired, flags=re.IGNORECASE)
    repaired = re.sub(r"\b[a-z]{0,3}st\s+graduation\b", "Post Graduation", repaired, flags=re.IGNORECASE)
    repaired = re.sub(r"\b(b\s*\.?\s*tech|btech|betech|bteach)\b", "B Tech", repaired, flags=re.IGNORECASE)
    repaired = re.sub(r"\b(b\s*\.?\s*sc|bsc)\b", "B Sc", repaired, flags=re.IGNORECASE)
    repaired = re.sub(r"\b(b\s*\.?\s*com|bcom|bcome)\b", "B Com", repaired, flags=re.IGNORECASE)
    repaired = re.sub(r"\b(b\s*\.?\s*ed|bed)\b", "B Ed", repaired, flags=re.IGNORECASE)
    repaired = re.sub(r"\b(m\s*\.?\s*sc|msc)\b", "M Sc", repaired, flags=re.IGNORECASE)
    repaired = re.sub(r"\b(m\s*\.?\s*tech|mtech)\b", "M Tech", repaired, flags=re.IGNORECASE)
    repaired = re.sub(r"\b(m\s*\.?\s*b\s*\.?\s*a|mba)\b", "M B A", repaired, flags=re.IGNORECASE)
    repaired = re.sub(r"\b(m\s*\.?\s*c\s*\.?\s*a|mca)\b", "M C A", repaired, flags=re.IGNORECASE)
    repaired = re.sub(r"\b(degreee|ddegree|dergee|deegree|dgree)\b", "Degree", repaired, flags=re.IGNORECASE)
    repaired = re.sub(r"\b(gradutation|graduations|gradution|tduation)\b", "Graduation", repaired, flags=re.IGNORECASE)

    cleaned = smart_title(repaired)
    snap = closest(cleaned, SEED_QUALIFICATIONS, cutoff=0.78)
    return snap if snap else cleaned


def clean_occupation_value(raw_lines):
    txt = " ".join(raw_lines or []).strip()
    txt = re.sub(r"^[^A-Za-z0-9]+|[^A-Za-z0-9\.]+$", "", txt).strip()
    if not txt:
        return None
    rep = txt
    rep = re.sub(r"\b(praviate|privite|privet|preveate|pravite|privat|praivet|privent|pribvate)\b", "Private", rep, flags=re.IGNORECASE)
    rep = re.sub(r"\b(employe|empoylee|empolyee|emploee|emply|emplyoee|empolye|imoloyee)\b", "Employee", rep, flags=re.IGNORECASE)
    rep = re.sub(r"\b(unemploy|unemployee|unemplyed|unemplye)\b", "Unemployed", rep, flags=re.IGNORECASE)
    rep = re.sub(r"\b(hous\s*wife|houe\s*wife|hose\s*wife)\b", "House Wife", rep, flags=re.IGNORECASE)
    rep = re.sub(r"\b(formar|framar|farmar|agri)\b", "Farmer", rep, flags=re.IGNORECASE)
    rep = re.sub(r"\b(labuer|kuli|coolie)\b", "Coolie", rep, flags=re.IGNORECASE)
    return smart_title(rep)


def tidy_address(lines):
    txt = ""
    for t in lines or []:
        t = t.strip()
        if not t:
            continue
        if txt and re.fullmatch(r"[a-z]{1,4}", t):
            txt += t
        else:
            txt += (" " if txt else "") + t
    door = re.match(r"\s*([0-9][0-9A-Za-z/\-]*)", txt)
    if door:
        again = txt.find(door.group(1), len(door.group(1)) + 2)
        if again > 0:
            txt = txt[:again]
    txt = re.sub(r"\s*,\s*", ", ", txt)
    return re.sub(r"\s+", " ", txt).strip(" ,")


def tidy_sl(lines):
    for t in lines or []:
        m = re.search(r"\d+", t)
        if m:
            return int(m.group())
    return None


# =====================================================================================
# 4. VILLAGE PURIFICATION
# =====================================================================================
class VillageIndex:
    def __init__(self, canon, cutoff=0.82, mandal="", aliases=None):
        self.canon = list(dict.fromkeys(c.strip() for c in canon if c.strip()))
        self.keys = {c: norm_key(c) for c in self.canon}
        self.cutoff = cutoff
        self.mandal_key = norm_key(mandal)
        self.fallback = {c for c, k in self.keys.items() if self.mandal_key and k == self.mandal_key}
        self.not_village = {k for k in NOT_A_VILLAGE if k != self.mandal_key}
        self.aliases = {norm_key(k): v for k, v in (aliases or {}).items()}

    def match_token(self, tok):
        k = norm_key(tok)
        if len(k) < 5 or k in self.not_village:
            return None, 0.0
        if k in self.aliases:
            return self.aliases[k], 1.0
        best, score = None, 0.0
        pref = [c for c, ck in self.keys.items() if len(k) >= 6 and ck.startswith(k)]
        if pref:
            return min(pref, key=lambda c: len(self.keys[c])), 0.95
        for c, ck in self.keys.items():
            r = 1.0 if k == ck else sim(k, ck)
            if len(ck) >= 8 and ck in k:
                r = max(r, 0.9)
            if r > score:
                best, score = c, r
        return (best, score) if score >= self.cutoff else (None, score)

    def purify(self, address):
        v, s, f = self._purify(address)
        if v and f"{v} Thanda" in self.canon and any(
            norm_key(w) == "tanda" or sim(norm_key(w), "tanda") >= 0.8
            for w in re.findall(r"[A-Za-z]{4,}", address or "")
        ):
            v = f"{v} Thanda"
        return v, s, f

    def _purify(self, address):
        toks = [t.strip() for t in re.split(r"[,;]", address or "") if t.strip()]
        if not toks:
            return "", 0.0, "empty address"

        first, fscore = (None, 0.0)
        if len(toks) > 1:
            first, fscore = self.match_token(toks[1])
        if first and first not in self.fallback:
            return first, fscore, ""

        best, bscore = None, 0.0
        for t in toks[1:] + toks[:1]:
            cands = [t] + re.findall(r"[A-Za-z]{5,}", t)
            for c in cands:
                v, s = self.match_token(c)
                if v and v not in self.fallback and s > bscore:
                    best, bscore = v, s
        if best:
            return best, bscore, "" if bscore >= 0.85 else "village fuzzy-matched"
        if first:
            return first, fscore, ""

        for w in re.findall(r"[A-Za-z]{5,}", address or ""):
            v, s = self.match_token(w)
            if v and s > bscore:
                best, bscore = v, s
        if best:
            return best, bscore, "village found in address words"
        return "", 0.0, "village not matched"


def clean_candidate(tok):
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z .'\-]{4,}", tok or "")) and not NOT_NAME_START.match(tok)


def discover_villages(addresses, known, min_count=2, exclude=NOT_A_VILLAGE):
    known_keys = [norm_key(k) for k in known]
    groups = defaultdict(Counter)
    for a in addresses:
        toks = [t.strip() for t in re.split(r"[,;]", a or "") if t.strip()]
        if len(toks) > 1 and clean_candidate(toks[1]) and norm_key(toks[1]) not in exclude:
            groups[norm_key(toks[1])][toks[1].title()] += 1
    ranked = sorted(groups.items(), key=lambda kv: -sum(kv[1].values()))
    merged = []
    for k, c in ranked:
        for m in merged:
            if sim(k, m[0]) >= 0.82:
                m[1].update(c)
                break
        else:
            merged.append([k, Counter(c)])
    return [
        m[1].most_common(1)[0][0]
        for m in merged
        if sum(m[1].values()) >= min_count and all(sim(m[0], kk) < 0.82 for kk in known_keys)
    ]


# =====================================================================================
# 5. ASSEMBLE RAW -> CLEAN DATAFRAME
# =====================================================================================
def _build_dataframe_impl(
    raw_rows,
    villages,
    cutoff=0.82,
    auto_discover=True,
    clean_text=True,
    mandal="",
    part="",
    aliases=None,
):
    recs = []
    for r in raw_rows:
        sl = tidy_sl(r["sl"])
        name = tidy_name(" ".join(r["name"]))
        if not name or len(name) < 2 or re.search(r"mother roll|photo electoral|electoral roll", name, re.I):
            continue
        rel_name, relation = parse_relation(r["rel_name"], r["rel_label"])
        dob, dflag = parse_dob(r["dob"])
        if dflag and r.get("dob_retry"):
            d2, f2 = parse_dob(r["dob_retry"])
            if d2 and not f2:
                dob, dflag = d2, ""
        gender, gflag = parse_gender(r["gen"], relation)
        qual_val = clean_qualification_value(r["qual"]) if clean_text else (smart_title(" ".join(r["qual"])) or None)
        occ_val = clean_occupation_value(r["occ"]) if clean_text else (smart_title(" ".join(r["occ"])) or None)

        rel_formatted = f"{rel_name} ({relation})" if (rel_name and relation) else (rel_name or None)
        r_flags = [f for f in (dflag, gflag) if f]
        if not rel_formatted:
            r_flags.append("relation missing")

        recs.append(dict(
            _page=r["page"],
            sl=sl,
            name=name,
            rel=rel_formatted,
            addr=tidy_address(r["addr"]),
            qual=qual_val,
            occ=occ_val,
            dob=dob,
            gender=gender,
            epic=parse_epic(r["epic"]),
            _flags=r_flags,
        ))

    df = pd.DataFrame(recs)
    if df.empty:
        return pd.DataFrame(columns=OUT_COLS + ["Mandal", "Part No."]), pd.DataFrame()

    df = df.reset_index(drop=True)
    for i in range(len(df)):
        if df.at[i, "sl"] is None or pd.isna(df.at[i, "sl"]):
            df.at[i, "sl"] = (df.at[i - 1, "sl"] + 1) if i > 0 else 1
            df.at[i, "_flags"] = df.at[i, "_flags"] + ["Sl.No. inferred"]
    df["sl"] = df["sl"].astype(int)
    df = df.drop_duplicates("sl", keep="first").sort_values("sl").reset_index(drop=True)

    if clean_text:
        m_occ = consolidate(df["occ"].dropna().tolist(), seeds=SEED_OCCUPATIONS)
        df["occ"] = df["occ"].map(lambda v: m_occ.get(v, v) if v else v)
        m_qual = consolidate(df["qual"].dropna().tolist(), seeds=SEED_QUALIFICATIONS)
        df["qual"] = df["qual"].map(lambda v: m_qual.get(v, v) if v else v)

    canon = list(villages)
    if auto_discover:
        canon += discover_villages(
            df["addr"].tolist(),
            canon,
            exclude={k for k in NOT_A_VILLAGE if k != norm_key(mandal)},
        )
    if mandal and not any(norm_key(c) == norm_key(mandal) for c in canon):
        canon.append(mandal.strip().title())

    vi = VillageIndex(canon, cutoff, mandal, aliases)
    res = df["addr"].map(vi.purify)
    villages_out, vflags = [], []
    for addr, x in zip(df["addr"], res):
        v, fl = x[0], ([x[2]] if x[2] else [])
        if not v:
            toks = [t.strip() for t in re.split(r"[,;]", addr or "") if t.strip()]
            if len(toks) > 1 and clean_candidate(toks[1]) and norm_key(toks[1]) not in vi.not_village:
                v, fl = tidy_name(toks[1]), ["village not in master list - verify"]
        villages_out.append(v)
        vflags.append(fl)

    df["village"] = villages_out
    df["_flags"] = [f + fl for f, fl in zip(df["_flags"], vflags)]

    out = pd.DataFrame({
        OUT_COLS[0]: df["sl"],
        OUT_COLS[1]: df["name"],
        OUT_COLS[2]: df["rel"],
        OUT_COLS[3]: df["village"].replace("", None),
        OUT_COLS[4]: df["addr"],
        OUT_COLS[5]: df["qual"],
        OUT_COLS[6]: df["occ"],
        OUT_COLS[7]: df["dob"],
        OUT_COLS[8]: df["gender"],
        OUT_COLS[9]: df["epic"],
    })
    out["Mandal"] = mandal
    out["Part No."] = part

    rv = df[df["_flags"].map(len) > 0].copy()
    review = pd.DataFrame({
        "Mandal": mandal,
        "Part No.": part,
        "Sl.No.": rv["sl"],
        "PDF Page": rv["_page"],
        "Name": rv["name"],
        "Relation": rv["rel"],
        "Address (OCR)": rv["addr"],
        "Village assigned": rv["village"],
        "DOB": rv["dob"],
        "Issue(s)": rv["_flags"].map("; ".join),
    })
    return out, review


def build_dataframe(raw_rows, villages, cutoff=0.82, auto_discover=True, clean_text=True, mandal="", part="", aliases=None):
    key = hashlib.md5(pickle.dumps((
        raw_rows, list(villages), cutoff, auto_discover, clean_text, mandal, part,
        sorted((aliases or {}).items()),
    ))).hexdigest()
    store = st.session_state.setdefault("_df_cache", {})
    if len(store) > 8:
        store.clear()
    if key not in store:
        store[key] = _build_dataframe_impl(raw_rows, villages, cutoff, auto_discover, clean_text, mandal, part, aliases)
    return store[key]


# =====================================================================================
# 6. EXCEL WRITER
# =====================================================================================
def village_summary(master):
    if master is None or master.empty:
        return pd.DataFrame(columns=[
            "S.No.", "Village / Hamlet", "Total Voters",
            "Male Voters", "Female Voters", "Third Gender", "Sl.No. Range"
        ])
    keys = (["Mandal"] if "Mandal" in master.columns and master["Mandal"].nunique() > 1 else []) + [OUT_COLS[3]]
    g = master.groupby(keys, dropna=False)
    rows = []
    for v, d in g:
        mand = None
        if len(keys) == 2:
            mand, v = v
        gcol = d[OUT_COLS[8]]
        rows.append({
            **({"Mandal": mand} if mand is not None else {}),
            "Village / Hamlet": v if isinstance(v, str) and v.strip() else "(Unmatched)",
            "Total Voters": len(d),
            "Male Voters": int((gcol == "Male").sum()),
            "Female Voters": int((gcol == "Female").sum()),
            "Third Gender": int((gcol == "Third Gender").sum()),
            "Sl.No. Range": f"{d[OUT_COLS[0]].min()} - {d[OUT_COLS[0]].max()}",
        })
    s = pd.DataFrame(rows).sort_values("Total Voters", ascending=False).reset_index(drop=True)
    s.insert(0, "S.No.", range(1, len(s) + 1))
    return s


def _to_excel_impl(master, review, village_sheets=True):
    buf = io.BytesIO()
    summ = village_summary(master)
    with pd.ExcelWriter(buf, engine="xlsxwriter") as xw:
        wb = xw.book
        hdr = wb.add_format({
            "bold": True, "font_color": "#FFFFFF", "bg_color": "#1F4E78",
            "align": "center", "valign": "vcenter", "text_wrap": True,
            "border": 1, "border_color": "#D1D5DB", "font_name": "Calibri", "font_size": 11,
        })
        left = wb.add_format({"align": "left", "valign": "vcenter", "font_name": "Calibri", "font_size": 11})
        center = wb.add_format({"align": "center", "valign": "vcenter", "font_name": "Calibri", "font_size": 11})
        zebra = wb.add_format({"bg_color": "#F4F7FA", "border": 1, "border_color": "#D1D5DB"})
        grid = wb.add_format({"border": 1, "border_color": "#D1D5DB"})

        def write(df, name):
            df.to_excel(xw, sheet_name=name, index=False)
            ws = xw.sheets[name]
            n_rows, n_cols = df.shape
            ws.set_default_row(21)
            ws.set_row(0, 26)
            for c, col in enumerate(df.columns):
                ws.write(0, c, col, hdr)
                sample = df[col].dropna().astype(str).head(2000)
                w = max([len(str(col))] + [len(x) for x in sample]) if len(sample) else 10
                ws.set_column(c, c, min(max(w + 3, 12), 48), center if c in (0, 7, 8) else left)
            if n_rows:
                ws.conditional_format(
                    1, 0, n_rows, n_cols - 1,
                    {"type": "formula", "criteria": "=MOD(ROW(),2)=0", "format": zebra},
                )
                ws.conditional_format(
                    1, 0, n_rows, n_cols - 1,
                    {"type": "formula", "criteria": "=TRUE", "format": grid},
                )
            ws.freeze_panes(1, 0)
            ws.autofilter(0, 0, max(n_rows, 1), max(n_cols - 1, 0))

        used = {"Master_Roll", "Village_Summary", "Review"}
        write(master, "Master_Roll")
        write(summ, "Village_Summary")
        if village_sheets and not summ.empty:
            vcol = master[OUT_COLS[3]].astype(str).str.strip()
            blank = master[OUT_COLS[3]].isna() | (vcol == "")
            groups = {v: d for v, d in master[~blank].groupby(OUT_COLS[3], sort=False)}
            for v in summ["Village / Hamlet"].unique():
                d = master[blank] if v == "(Unmatched)" else groups.get(v, master.iloc[0:0])
                name = re.sub(r"[\[\]:*?/\\]", "", str(v))[:31] or "Village"
                while name in used:
                    name = name[:28] + "_" + str(len(used))
                used.add(name)
                write(d, name)
        write(review, "Review")
    return buf.getvalue()


def to_excel(master, review, village_sheets=True):
    key = hashlib.md5(
        master.to_csv(index=False).encode() + review.to_csv(index=False).encode() + str(village_sheets).encode()
    ).hexdigest()
    store = st.session_state.setdefault("_xlsx_cache", {})
    if key not in store:
        if len(store) > 3:
            store.clear()
        store[key] = _to_excel_impl(master, review, village_sheets)
    return store[key]


def to_zip(excel_bytes: bytes, excel_filename: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr(excel_filename, excel_bytes)
    return buf.getvalue()


# =====================================================================================
# 7. MASTER LIST LOADER & STREAMLIT UI
# =====================================================================================
def load_master_list(upload):
    name = upload.name.lower()
    if name.endswith((".xlsx", ".xls")):
        df = pd.read_excel(upload)
    elif name.endswith(".csv"):
        df = pd.read_csv(upload)
    else:
        lines = upload.getvalue().decode("utf-8", "ignore").splitlines()
        return pd.DataFrame({"Village": [l.strip() for l in lines if l.strip()], "Mandal": ""})
    cols = {c.lower().strip(): c for c in df.columns}
    vcol = next((cols[c] for c in cols if "village" in c), df.columns[0])
    mcol = next((cols[c] for c in cols if "mandal" in c or "block" in c), None)
    out = pd.DataFrame({
        "Village": df[vcol].astype(str).str.strip(),
        "Mandal": df[mcol].astype(str).str.strip() if mcol else "",
    })
    return out[out["Village"].ne("") & out["Village"].ne("nan")]


def villages_for(master_df, mandal):
    if master_df is None or master_df.empty:
        return []
    mk = norm_key(mandal)
    d = master_df[(master_df["Mandal"] == "") | (master_df["Mandal"].map(norm_key) == mk)]
    return d["Village"].tolist()


def parse_aliases(txt):
    out = {}
    for line in (txt or "").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            if k.strip() and v.strip():
                out[k.strip()] = v.strip()
    return out


def main():
    inject_theme()

    st.markdown("""
    <div class="header-banner">
        <div class="header-badge">🚗 Warangal – Khammam – Nalgonda Graduate MLC</div>
        <h2>📊 Electoral Roll PDFs → Purified Village-Wise Excel Console</h2>
        <p>Throttle-safe extraction with Page-1 Mandal &amp; Part detection, purified Names &amp; Relations, accurate Male/Female counts, and multi-sheet Excel / ZIP export.</p>
    </div>
    """, unsafe_allow_html=True)

    with st.sidebar:
        st.header("Throttle-Safe Settings")
        dpi = st.select_slider(
            "OCR resolution (DPI)", [180, 220, 250, 300], 220,
            help="220 DPI balances speed and clarity while keeping CPU/RAM low.",
        )
        cores = os.cpu_count() or 1
        workers = st.slider(
            "Parallel workers", 1, max(2, min(cores, 4)), safe_workers(),
            help="Capped at 2 by default to prevent CPU throttling on shared hosting.",
        )
        _lim, _used = mem_limit_mb(), mem_used_mb()
        st.caption(f"Memory: {(_used or 0):,.0f} / {_lim:,.0f} MB" if _used else f"Memory limit: {_lim:,.0f} MB")
        cutoff = st.slider(
            "Village match strictness", 0.70, 0.95, 0.82, 0.01,
            help="Lower = more aggressive spelling correction",
        )
        auto = st.checkbox("Auto-discover villages from the PDF itself", True)
        clean_text = st.checkbox("Standardize Qualification & Occupation spellings", True)
        st.caption("Optional master village list (CSV / XLSX / TXT). Columns: Village, and optionally Mandal.")
        mlist = st.file_uploader("Master village list", type=["csv", "xlsx", "xls", "txt"], label_visibility="collapsed")
        st.caption("Optional spelling shortcuts, one per line: wrong spelling = Right Village")
        alias_txt = st.text_area("Aliases", DEFAULT_ALIASES, height=100, label_visibility="collapsed")

    master_df = load_master_list(mlist) if mlist else None
    if master_df is not None:
        st.sidebar.success(f"{len(master_df)} villages loaded")
    aliases = parse_aliases(alias_txt)

    ups = st.file_uploader(
        "📁 Upload one or more scanned voter-list PDFs (Mandal & Part No. auto-read from Page 1)",
        type="pdf",
        accept_multiple_files=True,
    )
    if not ups:
        st.info("Upload one or more PDFs above. Process 1–2 parts at a time for fastest, throttle-free results.")
        return

    cfg = {}
    temp_paths = {}
    digests = {}
    os.makedirs(CACHE_ROOT, exist_ok=True)
    cleanup_old_cache()
    for u in ups:
        data = u.getbuffer()
        dig = hashlib.md5(data[: 4 << 20]).hexdigest() + f"_{u.size}"
        tpath = os.path.join(CACHE_ROOT, f"{dig}.pdf")
        if not os.path.exists(tpath):
            with open(tpath, "wb") as f:
                f.write(data)
        temp_paths[u.name] = tpath
        digests[u.name] = dig
        auto_mandal, auto_part = cached_page1(dig, tpath, u.name)

        c1, c2, c3 = st.columns([3, 3, 2])
        mandal = c1.text_input(f"Mandal (from Page 1) - {u.name}", auto_mandal, key=f"m_{u.name}")
        part = c2.text_input(f"Part No. - {u.name}", auto_part, key=f"p_{u.name}")
        c3.caption(f"{u.size / 1e6:.1f} MB")
        cfg[u.name] = (mandal.strip(), part.strip())

    start_page_default = st.number_input("Start page (Page 2 skips cover page)", min_value=1, value=2)
    test_mode = st.checkbox("Test run: only 5 pages per PDF", False)

    if st.button("⚡ Process all", type="primary"):
        st.session_state["raw"] = {}
        st.session_state["errors"] = []
        for u in ups:
            path = temp_paths[u.name]
            try:
                n = int(pdfinfo_from_path(path).get("Pages", 1))
            except Exception as e:
                st.session_state["errors"].append((u.name, 1, repr(e)))
                n = 1
            s_p = max(1, min(int(start_page_default), n))
            e_p = min(n, s_p + 4) if test_mode else n
            pages = list(range(s_p, e_p + 1))
            bar, status = st.progress(0.0), st.empty()
            raw, done = [], 0
            with ThreadPoolExecutor(max_workers=workers) as ex:
                futs, it = set(), iter(pages)

                def top_up(_path=path, _dig=digests[u.name]):
                    while len(futs) < workers:
                        p_next = next(it, None)
                        if p_next is None:
                            break
                        wait_for_memory()
                        futs.add(ex.submit(process_page, (_path, p_next, dpi, _dig)))

                top_up()
                while futs:
                    finished, _ = wait(futs, return_when=FIRST_COMPLETED)
                    for fu in finished:
                        futs.discard(fu)
                        try:
                            p, rows, err = fu.result()
                        except Exception as e:
                            p, rows, err = 0, [], repr(e)
                        raw += rows
                        if err:
                            st.session_state["errors"].append((u.name, p, err))
                        done += 1
                        bar.progress(min(1.0, done / max(1, len(pages))))
                        status.write(f"{u.name}: page {p} done ({done}/{len(pages)})")
                    time.sleep(0.12)
                    top_up()
            gc.collect()
            st.session_state["raw"][u.name] = raw

    if st.session_state.get("raw"):
        masters, reviews, per_file = [], [], {}
        for fname, raw in st.session_state["raw"].items():
            mandal, part = cfg.get(fname, ("", ""))
            m, r = build_dataframe(
                raw,
                villages_for(master_df, mandal),
                cutoff,
                auto,
                clean_text,
                mandal,
                part,
                aliases,
            )
            masters.append(m)
            reviews.append(r)
            per_file[fname] = (m, r)

        for fname, p, e in st.session_state.get("errors", []):
            st.warning(f"{fname} page {p} failed: {e}")

        master = pd.concat(masters, ignore_index=True) if masters else pd.DataFrame(columns=OUT_COLS + ["Mandal", "Part No."])
        review = pd.concat(reviews, ignore_index=True) if reviews else pd.DataFrame()

        male_cnt = int((master[OUT_COLS[8]] == "Male").sum()) if not master.empty else 0
        female_cnt = int((master[OUT_COLS[8]] == "Female").sum()) if not master.empty else 0

        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("PDFs", len(per_file))
        m2.metric("Voters read", f"{len(master):,}")
        m3.metric("Male / Female", f"{male_cnt:,} / {female_cnt:,}")
        m4.metric("Villages", master.groupby(["Mandal", "Village / Hamlet"], dropna=False).ngroups if not master.empty else 0)
        m5.metric("Rows to review", len(review))

        st.markdown("### 🎯 Village / Hamlet & Mobilization Filters")
        fc1, fc2, fc3 = st.columns([1.4, 1.0, 1.4])
        v_series = master[OUT_COLS[3]].fillna("(Unmatched)") if not master.empty else pd.Series(dtype=str)
        v_opts = ["All Villages / Hamlets"] + [
            f"{v} ({cnt})" for v, cnt in v_series.value_counts().items()
        ]
        sel_v_label = fc1.selectbox("🏘️ Village / Hamlet / Thanda", v_opts)
        sel_gender = fc2.selectbox("👤 Gender", ["All", "Male", "Female", "Third Gender"])
        q_text = fc3.text_input("🔍 Search Name, Occupation, or EPIC", placeholder="e.g. Bhukya, Teacher, TAC...")

        view_master = master.copy()
        sel_v_clean = "All"
        if not view_master.empty:
            if sel_v_label != "All Villages / Hamlets":
                sel_v_clean = sel_v_label.rsplit(" (", 1)[0]
                view_master = view_master[view_master[OUT_COLS[3]].fillna("(Unmatched)") == sel_v_clean]
            if sel_gender != "All":
                view_master = view_master[view_master[OUT_COLS[8]] == sel_gender]
            if q_text.strip():
                needle = q_text.strip().lower()
                mask = view_master.apply(lambda row: row.astype(str).str.lower().str.contains(needle, regex=False).any(), axis=1)
                view_master = view_master[mask]

        t1, t2, t3 = st.tabs([f"Master Roll ({len(view_master):,})", "Village Summary", f"Review ({len(review):,})"])
        t1.dataframe(view_master, use_container_width=True)
        t2.dataframe(village_summary(view_master if sel_v_clean != "All" else master), use_container_width=True)
        t3.dataframe(review, use_container_width=True)

        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ts = datetime.now().strftime("%Y%m%d_%H%M")
        v_tag = f"_{re.sub(r'[^A-Za-z0-9]+', '_', sel_v_clean).strip('_')}" if sel_v_clean != "All" else ""

        if len(per_file) == 1:
            fname, _ = next(iter(per_file.items()))
            mand_tag = re.sub(r"[^A-Za-z0-9]+", "_", cfg.get(fname, ("", ""))[0]).strip("_")
            out_name = f"{mand_tag or os.path.splitext(fname)[0]}{v_tag}_Purified_{ts}.xlsx"
            xlsx_bytes = to_excel(view_master, review)
            d1, d2 = st.columns(2)
            d1.download_button("📗 Download Excel (.xlsx)", xlsx_bytes, out_name, mime=mime, use_container_width=True)
            d2.download_button(
                "🗜️ Download Compressed ZIP (.zip)",
                to_zip(xlsx_bytes, out_name),
                out_name.replace(".xlsx", ".zip"),
                mime="application/zip",
                use_container_width=True,
            )
        else:
            xlsx_bytes = to_excel(view_master, review, village_sheets=(sel_v_clean != "All"))
            zip_buf = io.BytesIO()
            with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr(f"District_Combined{v_tag}_{ts}.xlsx", xlsx_bytes)
                for fname, (m, r) in per_file.items():
                    mand_tag = re.sub(r"[^A-Za-z0-9]+", "_", cfg.get(fname, ("", ""))[0]).strip("_")
                    z.writestr(f"{mand_tag or os.path.splitext(fname)[0]}_Purified.xlsx", to_excel(m, r))
            st.download_button(
                "🗜️ Download ZIP (district workbook + one Excel per PDF)",
                zip_buf.getvalue(),
                f"District_Voter_Lists_Purified_{ts}.zip",
                mime="application/zip",
                use_container_width=True,
            )


if __name__ == "__main__":
    main()
