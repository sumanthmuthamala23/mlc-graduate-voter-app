"""
Graduate MLC Electoral Roll PDFs -> Purified Village-Wise Excel Console
-----------------------------------------------------------------------
Pipeline:
  1. Inspect Page 1 of each PDF to auto-detect Mandal & Part No. (with manual override)
  2. Render PDF pages at configurable DPI
  3. Detect table grid lines with OpenCV -> isolate every cell cleanly
  4. Extract the English block of each cell (separating Telugu script below)
  5. Purify all columns: Sl.No., Name, Relation, Village/Hamlet, Address,
     Qualification, Occupation, Date of Birth, Male/Female/Third Gender, EPIC, Mandal, Part No.
  6. Normalize villages & hamlets via master list + phonetic keys + fuzzy/prefix matching
  7. Export styled Excel (.xlsx) & Compressed (.zip): Master_Roll, Village_Summary,
     per-village tabs, and Review
"""
import base64
import gc
import time
import hashlib
import pickle
import threading
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime
import difflib
import io
import os
import re
import tempfile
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

try:  # OPTIONAL fast OCR engine (persistent, no process start per call)
    import tesserocr
    HAVE_TESSEROCR = True
except Exception:
    tesserocr = None
    HAVE_TESSEROCR = False

OCR_VERSION = "v6"  # bump to invalidate the on-disk page cache after changing OCR logic
CACHE_ROOT = os.path.join(tempfile.gettempdir(), "mlc_ocr_cache")

# =====================================================================================
# PAGE CONFIG (MUST BE CALLED ONCE BEFORE OTHER ST COMMANDS)
# =====================================================================================
st.set_page_config(
    page_title="Graduate MLC Electoral Roll Console | Khammam",
    page_icon="🚗",
    layout="wide",
    initial_sidebar_state="collapsed",
)


# =====================================================================================
# RESOURCE GUARD (prevents the "Oh no. Error running app" crash caused by running out of RAM)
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
    """Each worker needs roughly 600-700 MB (page image + tesseract). Never exceed what the box can hold."""
    cores = os.cpu_count() or 1
    by_mem = max(1, int(mem_limit_mb() // 750))
    return max(1, min(cores, by_mem, 4))


def wait_for_memory(max_wait=90):
    """Pause new work while memory is above 80% so the server is never killed."""
    lim = mem_limit_mb()
    for _ in range(max_wait):
        used = mem_used_mb()
        if used is None or used < 0.80 * lim:
            return
        gc.collect()
        time.sleep(1)


def cleanup_old_cache(days=3):
    try:
        now = time.time()
        for name in os.listdir(CACHE_ROOT):
            p = os.path.join(CACHE_ROOT, name)
            if now - os.path.getmtime(p) > days * 86400:
                if os.path.isdir(p):
                    import shutil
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

DEFAULT_ALIASES = """Khammam Rural = Khammam
M V Palem = M Venkatayapalem
Mv Palem = M Venkatayapalem"""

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


# =====================================================================================
# LIGHTWEIGHT THEME: background image only - no animations, glow, blur or gradients
# =====================================================================================
@st.cache_resource(show_spinner=False)
def get_theme_html() -> str:
    """Built once per server process (was rebuilt and re-sent on every click)."""
    cached_jpg = os.path.join(tempfile.gettempdir(), "mlc_console_bg_light.jpg")
    if not os.path.exists(cached_jpg):
        for candidate in ["MLC Graduates console background.png", "MLC Graduates console background.jpg",
                          "1984448.png", "background.png"]:
            if os.path.exists(candidate):
                try:
                    with Image.open(candidate) as im:
                        rgb = im.convert("RGB")
                        rgb.thumbnail((1280, 720), Image.Resampling.LANCZOS)
                        rgb.save(cached_jpg, format="JPEG", quality=70, optimize=True)
                except Exception:
                    pass
                break
    bg = "background: #FCE4EC !important;"
    if os.path.exists(cached_jpg):
        try:
            with open(cached_jpg, "rb") as f:
                b64 = base64.b64encode(f.read()).decode("utf-8")
            bg = ('background: #FCE4EC url("data:image/jpeg;base64,%s") center / cover no-repeat fixed !important;' % b64)
        except Exception:
            pass
    css = """
    <style>
        .stApp { %s }
        [data-testid="stAppViewContainer"], [data-testid="stMain"], section.main,
        header[data-testid="stHeader"] { background: transparent !important; }
        [data-testid="stMainBlockContainer"], .main .block-container {
            max-width: 980px !important; padding-top: 2rem !important; padding-bottom: 4.5rem !important;
        }
        *, *::before, *::after { animation: none !important; transition: none !important; }
        .header-banner { background: rgba(255,255,255,0.94); border: 2px solid #F59E0B;
            border-left: 8px solid #E61A8D; border-radius: 14px; padding: 16px 22px; margin-bottom: 14px; }
        .header-badge { display: inline-block; background: #C2185B; color: #fff; font-size: 11.5px;
            font-weight: 800; padding: 3px 12px; border-radius: 16px; margin-bottom: 8px; text-transform: uppercase; }
        .header-banner h2 { margin: 0; color: #880E4F !important; font-weight: 900; font-size: 22px; }
        .header-banner p { margin: 6px 0 0 0; color: #1E293B !important; font-size: 13.5px; font-weight: 600; }
        [data-testid="stFileUploader"], [data-testid="stExpander"] { background: rgba(255,255,255,0.94) !important;
            border: 2px dashed #E61A8D !important; border-radius: 12px !important; padding: 10px 14px !important; margin-bottom: 12px !important; }
        div[data-testid="stMetric"] { background: rgba(255,255,255,0.94) !important; border: 1px solid #F59E0B !important;
            border-left: 5px solid #E61A8D !important; border-radius: 10px; padding: 12px 14px; }
        div[data-testid="stMetricLabel"] p { color: #475569 !important; font-weight: 800 !important; }
        div[data-testid="stMetricValue"] { color: #C2185B !important; font-weight: 900 !important; }
        [data-testid="stDataFrame"], [data-testid="stDataEditor"] { background: rgba(255,255,255,0.96) !important;
            border-radius: 10px !important; border: 1px solid #F48FB1 !important; padding: 4px !important; }
        div.stButton > button, div.stDownloadButton > button { background: #C2185B !important; color: #fff !important;
            font-weight: 800 !important; border-radius: 10px !important; border: 1px solid #FDE047 !important; padding: 10px 20px !important; }
        .persistent-credit-bar { position: fixed; bottom: 10px; left: 50%%; transform: translateX(-50%%); z-index: 9999;
            background: #880E4F; color: #fff !important; padding: 7px 22px; border-radius: 24px; border: 1px solid #FDE047;
            font-size: 13.5px; font-weight: 800; white-space: nowrap; }
        .persistent-credit-bar span { color: #FDE047 !important; font-weight: 900; text-transform: uppercase; }
    </style>
    <div class="persistent-credit-bar">Designed and Developed by - <span>SUMANTH MUTHAMALA</span></div>
    """ % bg
    return css


def inject_theme():
    st.markdown(get_theme_html(), unsafe_allow_html=True)


# =====================================================================================
# 1. TEXT NORMALISATION & PAGE-1 MANDAL / PART EXTRACTION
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


def tidy_name(s: str) -> str:
    s = re.sub(r"[^A-Za-z .'\-]", " ", s or "")
    s = re.sub(r"\s+", " ", s).strip(" .-'")
    words = []
    for w in s.split():
        if w.lower() in {"father", "mother", "husband", "wife", "other"}:
            continue
        words.append(w if (len(w) <= 2 and w.isupper()) else w.capitalize())
    return " ".join(words)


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


@st.cache_data(show_spinner=False)
def cached_page1(digest: str, pdf_path: str, filename: str):
    return extract_mandal_and_part_from_page1(pdf_path, filename)


def extract_mandal_and_part_from_page1(pdf_path: str, filename: str):
    """Extracts Mandal name and Part No. from Page 1 without mistaking school/center names for Mandal."""
    mandal, part = "", ""
    base = os.path.splitext(filename)[0]
    p_match = re.search(r"(?:^|[_\-\s])P?(\d{2,4})$", base, re.IGNORECASE)
    if p_match:
        part = p_match.group(1)

    try:
        pil_p1 = convert_from_path(pdf_path, dpi=200, first_page=1, last_page=1, grayscale=True)[0]
        txt_p1 = pytesseract.image_to_string(pil_p1, lang="eng", config=f"--psm 6 {TESS_FLAGS}")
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


# =====================================================================================
# 2. OCR (PER-CELL, ZERO LEFT-BORDER CLIPPING, ENGLISH BLOCK ONLY)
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


def _strip_rules(c):
    """Whiten the table's ruling lines. Left in, they join every text line into ONE band, so Telugu
    lines get read as English garbage and the digit/gender cells fail."""
    if c.ndim == 3:
        c = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY)
    c = c.copy()
    ink = c < 165
    c[:, ink.mean(0) > 0.6] = 255
    c[ink.mean(1) > 0.8, :] = 255
    return c


def _bands(cell, min_h=12, gap=7, _split=True):
    out = _bands_raw(cell, min_h, gap)
    if not _split:
        return out
    final = []
    for a, b in out:
        if b - a > 60:   # two lines fused (English + Telugu touching) -> cut at the thin valley between them
            sub = _bands_raw(cell[a:b + 1], min_h, 2)
            if len(sub) > 1:
                final += [(a + x, a + y) for x, y in sub]
                continue
        final.append((a, b))
    return final


def _bands_raw(cell, min_h=12, gap=7):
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


_TLS = threading.local()
TESS_FLAGS = "--oem 1 -c tessedit_do_invert=0"


def _tess_api():
    """One persistent tesserocr engine per thread (model loaded once, not per call)."""
    api = getattr(_TLS, "api", None)
    if api is None:
        api = tesserocr.PyTessBaseAPI(lang="eng", oem=tesserocr.OEM.LSTM_ONLY)
        api.SetVariable("tessedit_do_invert", "0")
        _TLS.api = api
    return api


def _ocr_words(strip, psm, whitelist=None):
    """Return [(word, confidence)] using the fastest engine available."""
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
            HAVE_TESSEROCR = False  # engine unusable here -> stay on pytesseract from now on
    cfg = f"--psm {psm} {TESS_FLAGS}" + (f" -c tessedit_char_whitelist={whitelist}" if whitelist else "")
    try:
        d = pytesseract.image_to_data(strip, lang="eng", config=cfg, output_type=Output.DICT, timeout=45)
    except RuntimeError:  # tesseract hung on this tiny strip -> skip it instead of losing the whole page
        return []
    return [(t.strip(), float(c)) for t, c in zip(d["text"], d["conf"]) if t.strip() and float(c) >= 0]


def _ocr_strip_c(strip, whitelist=None, min_conf=10):
    """OCR one text band -> (text or None, mean confidence)."""
    if strip is None or strip.size == 0:
        return None, 0.0
    strip = cv2.copyMakeBorder(strip, 14, 14, 14, 14, cv2.BORDER_CONSTANT, value=255 if strip.ndim == 2 else (255, 255, 255))
    psm = 6 if strip.shape[0] > 90 else 7
    words = _ocr_words(strip, psm, whitelist)
    if not words:
        return None, 0.0
    conf = sum(c for _, c in words) / len(words)
    if conf < min_conf:
        return None, conf
    txt = " ".join(t for t, _ in words)
    if not whitelist:
        txt = re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9.,/()\-:'&# ]", " ", txt)).strip()
        if len(txt) < 2:
            return None, conf
    return txt, conf


def _ocr_strip(strip, whitelist=None, min_conf=10):
    return _ocr_strip_c(strip, whitelist, min_conf)[0]


TELUGU_CONF = 40  # a later band read below this is Telugu script mis-read as English (digits lower real conf to ~55)


def cell_text(cell, mode="head", whitelist=None, min_conf=10, big_gap=26, cache=None, telugu_conf=TELUGU_CONF):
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
    for i, (a, b) in enumerate(bands):
        key = (a, b, whitelist, min_conf)
        if cache is not None and key in cache:
            t, conf = cache[key]
        else:
            t, conf = _ocr_strip_c(cell[max(0, a - 4):min(cell.shape[0], b + 5), :], whitelist, min_conf)
            if cache is not None:
                cache[key] = (t, conf)
        if mode == "head" and not whitelist and i > 0 and conf < telugu_conf:
            break  # Telugu line (read as garbage) - the English block has ended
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


def _ocr_data(canvas, psm, whitelist=None):
    """Words with position: [(text, conf, top, height)] for one image."""
    global HAVE_TESSEROCR
    if HAVE_TESSEROCR:
        try:
            api = _tess_api()
            api.SetPageSegMode(tesserocr.PSM.SINGLE_BLOCK)
            api.SetVariable("tessedit_char_whitelist", whitelist or "")
            api.SetImage(Image.fromarray(canvas))
            api.Recognize()
            ri, out = api.GetIterator(), []
            if ri is not None:
                lv = tesserocr.RIL.WORD
                while True:
                    w = ri.GetUTF8Text(lv)
                    if w and w.strip():
                        l, t, r, bt = ri.BoundingBox(lv)
                        out.append((w.strip(), float(ri.Confidence(lv)), t, bt - t))
                    if not ri.Next(lv):
                        break
            return out
        except Exception:
            HAVE_TESSEROCR = False
    cfg = f"--psm {psm} {TESS_FLAGS}" + (f" -c tessedit_char_whitelist={whitelist}" if whitelist else "")
    try:
        d = pytesseract.image_to_data(canvas, lang="eng", config=cfg, output_type=Output.DICT, timeout=120)
    except RuntimeError:
        return []
    return [(t.strip(), float(c), int(tp), int(h)) for t, c, tp, h in zip(d["text"], d["conf"], d["top"], d["height"])
            if t.strip() and float(c) >= 0]


def _batch_ocr(strips, whitelist=None, per_call=20):
    """OCR many one-line strips with few Tesseract calls: stack them in one tall image with white gaps,
    read it once, hand every word back to the strip it sits in. Returns [(raw text, mean conf)]."""
    GAP = 44
    out = [("", 0.0)] * len(strips)
    for s0 in range(0, len(strips), per_call):
        chunk = strips[s0:s0 + per_call]
        W = max(c.shape[1] for c in chunk) + 28
        H = sum(c.shape[0] for c in chunk) + GAP * (len(chunk) + 1)
        canvas = np.full((H, W), 255, np.uint8)
        spans, y = [], GAP
        for c in chunk:
            h, w = c.shape[:2]
            canvas[y:y + h, 14:14 + w] = c
            spans.append((y, y + h))
            y += h + GAP
        per = [[] for _ in chunk]
        for t, conf, top, hh in _ocr_data(canvas, 6, whitelist):
            cy = top + hh / 2
            k = min(range(len(spans)), key=lambda i: 0 if spans[i][0] - GAP / 2 <= cy <= spans[i][1] + GAP / 2
                    else min(abs(cy - spans[i][0]), abs(cy - spans[i][1])))
            per[k].append((t, conf))
        for i, w in enumerate(per):
            if w:
                out[s0 + i] = (" ".join(t for t, _ in w), sum(c for _, c in w) / len(w))
    return out


def _finish(raw_txt, conf, whitelist, min_conf):
    if not raw_txt or conf < min_conf:
        return None, conf
    txt = raw_txt
    if not whitelist:
        txt = re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9.,/()\-:'&# ]", " ", txt)).strip()
        if len(txt) < 2:
            return None, conf
    return txt, conf


# field -> (column, which bands, whitelist, min_conf, telugu_conf)
_PLAN = (
    ("name", "name", "head", None, 10, 75),
    ("rel_name", "rel", "head", None, 10, 75),
    ("rel_label", "rel", "tail", None, 10, TELUGU_CONF),
    ("addr", "addr", "head", None, 10, TELUGU_CONF),
    ("qual", "qual", "head", None, 10, TELUGU_CONF),
    ("occ", "occ", "head", None, 10, TELUGU_CONF),
    ("dob", "dob", "head", None, 10, TELUGU_CONF),
    ("gen", "gen", "head", None, 10, TELUGU_CONF),
    ("epic", "epic", "all", None, 10, TELUGU_CONF),
)


def _pick_bands(cell, mode, big_gap=26):
    bands = _bands(cell)
    if not bands or mode == "all":
        return bands
    if mode == "tail":
        return bands[-1:]
    keep = [bands[0]]
    for prev, cur in zip(bands, bands[1:]):
        if cur[0] - prev[1] > big_gap:
            break
        keep.append(cur)
    return keep


def read_page(img):
    ys, xs = detect_grid(img)
    if len(xs) < 10 or len(ys) < 4:
        return []

    def make_cell(y0, y1):
        def cell(name, left_pad=4, right_pad=4):
            c = COL[name]
            return _strip_rules(img[y0:y1, max(0, xs[c] + left_pad):min(img.shape[1], xs[c + 1] - right_pad)])
        return cell

    # ---- phase 1: locate every English text band on the page (no OCR yet)
    rows, txt_strips, txt_index, dig_strips = [], [], {}, []
    for r in range(2, len(ys) - 1):
        y0, y1 = ys[r] + 4, ys[r + 1] - 4
        if y1 - y0 < 150:
            continue
        cell = make_cell(y0, y1)
        ri = len(rows)
        plan = {}
        for field, col, mode, wl, mc, tc in _PLAN:
            c = cell(col)
            bands = _pick_bands(c, mode)
            plan[field] = bands
            for a, b in bands:
                key = (ri, col, a, b)
                if key not in txt_index:
                    txt_index[key] = len(txt_strips)
                    txt_strips.append(c[max(0, a - 4):min(c.shape[0], b + 5), :])
        sl_cell = cell("sl", 6, 6)
        sl_bands = _pick_bands(sl_cell, "head")
        sl_idx = []
        for a, b in sl_bands:
            sl_idx.append(len(dig_strips))
            dig_strips.append(sl_cell[max(0, a - 4):min(sl_cell.shape[0], b + 5), :])
        rows.append(dict(cell=cell, plan=plan, sl_idx=sl_idx))

    # ---- phase 2: few big OCR calls instead of ~60 tiny ones
    txt_res = _batch_ocr(txt_strips) if txt_strips else []
    dig_res = _batch_ocr(dig_strips, "0123456789") if dig_strips else []

    # ---- phase 3: assemble each voter row
    out = []
    for ri, row in enumerate(rows):
        cell = row["cell"]
        raw = {}
        for field, col, mode, wl, mc, tc in _PLAN:
            lines = []
            for i, (a, b) in enumerate(row["plan"][field]):
                t, conf = _finish(*txt_res[txt_index[(ri, col, a, b)]], wl, mc)
                if mode == "head" and i > 0 and conf < tc:
                    break
                if t:
                    lines.append(t)
            raw[field] = lines
        sl_lines = []
        for i in row["sl_idx"]:
            t, _c = _finish(*dig_res[i], "0123456789", 25)
            if t:
                sl_lines.append(t)
        raw["sl"] = sl_lines
        if not raw["sl"]:
            sl_cell = cell("sl", 6, 6)
            for fx in (3, 2):
                big_sl = cv2.resize(sl_cell, None, fx=fx, fy=fx, interpolation=cv2.INTER_CUBIC)
                raw["sl"] = cell_text(big_sl, "head", "0123456789", 5, 120)
                if raw["sl"]:
                    break
        if not raw["addr"]:
            raw["addr"] = _fallback_lines(cell("addr"))
        if not raw["qual"]:
            raw["qual"] = _fallback_lines(cell("qual"))
        if parse_dob(raw["dob"])[1]:
            big = cv2.resize(cell("dob"), None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            raw["dob_retry"] = cell_text(
                big, "head", "0123456789-ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz", 10, 70)
        out.append(raw)
    return out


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
        if os.path.exists(cfile):  # resume: page already read earlier
            with open(cfile, "rb") as f:
                return page_no, pickle.load(f), None
    except Exception:
        pass
    try:
        pil = convert_from_path(pdf_path, dpi=dpi, first_page=page_no, last_page=page_no, grayscale=True)[0]
        img = np.array(pil.convert("L"))
        rows = read_page(img)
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
        for w in reversed(t.split()):
            label = closest(w, RELATIONS, 0.6)
            if label:
                break
        if label:
            break
    if not label:
        for t in reversed(rel_names or []):
            for w in reversed(t.split()):
                label = closest(w, RELATIONS, 0.72)
                if label:
                    break
    names = []
    for t in (rel_names or []):
        words = [w for w in t.split() if not closest(w, RELATIONS, 0.82)]
        if words:
            names.append(" ".join(words))
    return tidy_name(join_wrapped(names)), label


def parse_gender(lines, relation):
    txt = " ".join(lines or "").strip() if not isinstance(lines, str) else lines
    low = txt.lower()
    if "third" in low or "trans" in low:
        return "Third Gender", ""
    words = re.findall(r"[a-z]+", low)
    for w in words:                      # exact words first, Female before Male
        if w in {"female", "femal", "emale", "female"}:
            return "Female", ""
    for w in words:
        if w in {"male", "mal", "ale"}:
            return "Male", ""
    best, score = None, 0.0               # fuzzy: pick the CLOSER of the two, never first-come
    for w in words:
        for g in ("male", "female"):
            r = sim(w, g)
            if r > score:
                best, score = g, r
    if best and score >= 0.7:
        return best.capitalize(), ""
    if relation == "Wife":
        return "Female", "gender inferred from relation"
    if relation == "Husband":
        return "Female", "gender inferred from relation"
    return "Male", "gender unreadable - verify"


def parse_epic(lines):
    txt = " ".join(lines or [])
    txt = re.split(r"\b(?:PS|SI|Sl)\.?\s*No\.?", txt, flags=re.IGNORECASE)[0]
    epic = re.search(r"\b([A-Za-z]{3})\s?([0-9OoIlSsB]{7})\b", txt)   # OCR may read 0 as O, 1 as I/l, 5 as S, 8 as B
    if epic:
        digits = epic.group(2).translate(str.maketrans("OoIlSsB", "0011558"))
        epic = re.match(r"(.*)", epic.group(1) + digits)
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


def join_wrapped(lines):
    """Join OCR lines. A line that continues in lower case ('Mangal' / 'agudem') is a word the
    PDF wrapped in the middle, so it is glued without a space."""
    out = ""
    for t in lines or []:
        t = t.strip()
        if not t:
            continue
        if out and re.match(r"[a-z]", t) and not out.endswith((",", " ", "-", "/")):
            out += t
        else:
            out += (" " if out else "") + t
    return out


def tidy_address(lines):
    txt = join_wrapped(lines)
    txt = re.sub(r"^\s*(\d+)\s+(\d+)\b(?=\s*,)", r"\1-\2", txt)          # "2 129,Khammam" -> "2-129,Khammam"
    m = re.match(r"\s*(\d[\dA-Za-z/\-]*)\s+([A-Za-z].*)$", txt)         # "6-20 Peddathanda", "2-87 Maddulapalli, Sc Colony"
    if m and not re.match(r"\s*\S+\s*,", txt):
        txt = f"{m.group(1)}, {m.group(2)}"
    door = re.match(r"\s*(?:(?:H\.?\s?No|D\.?\s?No)\.?:?\s*)?(\d[\dA-Za-z/\-]+)", txt)   # door no. printed again = start of the Telugu copy
    if door:
        rest = txt[door.end():]
        pat = r"\s?".join(re.escape(ch) for ch in door.group(1))   # tolerate OCR spaces inside "2-8 7/4E"
        again = re.search(r"(?<![\w/\-])" + pat + r"(?![\w/\-])", rest)
        if again:
            txt = txt[:door.end()] + re.sub(r"[\s,]*(?:H\.?\s?No|D\.?\s?No)\.?:?\s*$", "", rest[:again.start()], flags=re.I)
    txt = re.sub(r"\s*,\s*", ", ", txt)
    return re.sub(r"\s+", " ", txt).strip(" ,")


def tidy_sl(lines):
    for t in lines or []:
        m = re.search(r"\d+", t)
        if m:
            return int(m.group())
    return None


_CONFUSE = (("rn", "m"), ("vv", "w"), ("cl", "d"), ("0", "o"), ("1", "l"), ("i", "l"), ("5", "s"), ("8", "b"))


def _confusion_key(w):
    w = w.lower()
    for a_, b_ in _CONFUSE:
        w = w.replace(a_, b_)
    return w


def purify_person_names(names, rel_names, min_common=3):
    """Fix OCR look-alike slips (rn/m, I/l, 0/O ...) by following the spelling the same roll uses for
    that word many times. Genuinely different names (Venkateswar / Venkateswarlu) are never merged."""
    def words(v):
        return re.findall(r"[A-Za-z]+", v or "")

    freq = Counter()
    for col in (names, rel_names):
        for v in col.dropna():
            for w in words(v):
                if len(w) >= 3:
                    freq[w.lower()] += 1
    by_key = defaultdict(list)
    by_initial = defaultdict(list)
    for w, c in freq.items():
        if c >= min_common:
            by_key[_confusion_key(w)].append(w)
            by_initial[w[0]].append(w)

    def snap(w):
        lw = w.lower()
        if len(lw) < 4 or freq.get(lw, 0) >= min_common:
            return w
        cands = [c for c in by_key.get(_confusion_key(lw), []) if c != lw and freq[c] >= 3 * freq[lw]]
        if cands:
            return max(cands, key=lambda c: freq[c]).capitalize()
        if freq.get(lw, 0) == 1 and len(lw) >= 5:    # one letter missing/extra INSIDE a word seen 8+ times elsewhere
            for c in by_initial.get(lw[0], []):
                if freq[c] >= 8 and c[-1] == lw[-1] and abs(len(c) - len(lw)) == 1 and sim(c, lw) >= 0.9:
                    short, long_ = sorted((c, lw), key=len)
                    if any(long_[:i] + long_[i + 1:] == short for i in range(1, len(long_) - 1)):
                        return c.capitalize()
        return w

    def fix(v):
        if not isinstance(v, str) or not v:
            return v
        return " ".join(snap(w) if (len(w) > 2 or not w.isupper()) else w for w in v.split())

    return names.map(fix), rel_names.map(fix)


# =====================================================================================
# 4. VILLAGE PURIFICATION
# =====================================================================================
class VillageIndex:
    def __init__(self, canon, cutoff=0.82, mandal="", aliases=None):
        self.canon = list(dict.fromkeys(c.strip() for c in canon if c.strip()))
        self.keys = {c: norm_key(c) for c in self.canon}
        self.cutoff = cutoff
        self.mandal_key = norm_key(mandal)
        self.fallback = {c for c, k in self.keys.items() if (self.mandal_key and k == self.mandal_key) or k in GENERIC_PLACES}
        self.not_village = {k for k in NOT_A_VILLAGE if k != self.mandal_key and k != "khammam"}
        self.aliases = {norm_key(k): v for k, v in (aliases or {}).items()}
        self.generic = next((c for c, k in self.keys.items() if k == norm_key("Khammam")), None)

    def match_token(self, tok):
        v, sc = self._match_core(tok)
        if v is None and " " in (tok or "").strip():
            words = re.findall(r"[A-Za-z]{4,}", tok)
            cands = []
            for w in words + [" ".join(p) for p in zip(words, words[1:])]:
                v2, s2 = self._match_core(w)
                if v2 and s2 >= 0.9 and v2 not in self.fallback:
                    cands.append((s2, v2))
            if cands:
                return max(cands)[1], 0.9
        return v, sc

    def nearest(self, tok, floor=0.75):
        k = norm_key(tok)
        best, score = None, 0.0
        for c, ck in self.keys.items():
            if c in self.fallback:
                continue
            r = sim(k, ck)
            if r > score:
                best, score = c, r
        return (best, score) if score >= floor else (None, score)

    def _match_core(self, tok):
        k = norm_key(tok)
        if len(k) < 5 or k in self.not_village:
            return None, 0.0
        if k in self.aliases:
            return self.aliases[k], 1.0
        if self.generic and any(sim(k, g) >= 0.8 for g in GENERIC_PLACES):
            return self.generic, 1.0
        if self.generic and all(any(sim(norm_key(w), g) >= 0.8 for g in GENERIC_WORDS) for w in re.findall(r"[A-Za-z]+", tok)):
            return self.generic, 1.0   # "Khammam Rural Khammam", "Rural Mandal" ...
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
        raw_toks = list(toks)
        toks = [toks[0]] + [clean_village_token(t) for t in toks[1:]] if toks else toks
        toks = [toks[0]] + [t for t in toks[1:] if t] if toks else toks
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
        if bscore < 0.9:   # colony/building tokens were skipped above, but may still end with a village name
            for t in raw_toks[1:]:
                if clean_village_token(t):
                    continue
                for w in re.findall(r"[A-Za-z]{5,}", t):
                    v, s2 = self.match_token(w)
                    if v and v not in self.fallback and s2 >= 0.9 and s2 > bscore:
                        best, bscore = v, s2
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


BUILDING_WORDS = {
    "towers", "tower", "apartment", "apartments", "complex", "residency", "enclave", "colony", "nagar",
    "road", "street", "layout", "flat", "flats", "hno", "dno", "block", "gardens", "garden", "lane",
    "ward", "market", "bazar", "bazaar", "temple", "school", "office", "hospital", "mosque", "church",
    "bank", "park", "township", "villas", "villa", "heights", "plaza", "mall", "avenue", "cross",
}
GENERIC_WORDS = {norm_key(x) for x in ("khammam", "rural", "urban", "mandal")}
GENERIC_PLACES = {norm_key(x) for x in ("khammam", "khammam rural", "khammam urban", "khammam mandal")}
VILLAGE_NOISE = {"mandal", "district", "dist", "municipality", "muncipality", "village", "post", "beside", "near"}


def clean_village_token(t):
    """'Gurralapadu 575-94' -> 'Gurralapadu';  'Khammam Rural Mandal' -> 'Khammam Rural'."""
    t = re.sub(r"\S*\d\S*", " ", t or "")
    words = [w for w in re.findall(r"[A-Za-z]+", t)
             if w.lower() not in VILLAGE_NOISE and sim(w.lower(), "village") < 0.8 and sim(w.lower(), "district") < 0.85]
    if any(w.lower() in BUILDING_WORDS or w.lower().endswith(("nagar", "colony", "apartment", "apartments", "towers")) for w in words):
        return ""   # "Karthikeya Towers", "Sc Colony", "Mothi Nagar" are places inside a village, not villages
    return " ".join(words).strip()


def clean_candidate(tok):
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z .'\-]{4,}", tok or "")) and not NOT_NAME_START.match(tok)


VILLAGE_SUFFIX = re.compile(r"(thanda|tanda|gudem|palli|palle|pally|palem|puram|peta|petta|padu|konda|cheruvu|varam|vaaram)$", re.I)


def discover_villages(addresses, known, min_count=2, exclude=NOT_A_VILLAGE):
    """Find village names that are missing from the master list. A name counts if it is the village
    slot of the address >= min_count times, or it repeats later in addresses (>=5 times, or >=2 times
    when it ends like a village: -thanda, -gudem, -palli, -puram ...)."""
    known_keys = [norm_key(k) for k in known]
    first, later = defaultdict(Counter), defaultdict(Counter)
    for a in addresses:
        toks = [t.strip() for t in re.split(r"[,;]", a or "") if t.strip()]
        for pos, t in enumerate(toks[1:], start=1):
            cand = clean_village_token(t)
            if not cand or not clean_candidate(cand):
                continue
            k = norm_key(cand)
            if k in exclude or any(sim(k, g) >= 0.8 for g in GENERIC_PLACES):
                continue
            (first if pos == 1 else later)[k][cand.title()] += 1
    clusters = []   # [key, spelling counter, n_first, n_later]
    for src, is_first in ((first, True), (later, False)):
        for k, c in sorted(src.items(), key=lambda kv: -sum(kv[1].values())):
            for m in clusters:
                if sim(k, m[0]) >= 0.82:
                    m[1].update(c)
                    m[2 if is_first else 3] += sum(c.values())
                    break
            else:
                clusters.append([k, Counter(c), sum(c.values()) if is_first else 0, 0 if is_first else sum(c.values())])
    out = []
    for key, spell, n1, n2 in clusters:
        rep = spell.most_common(1)[0][0]
        ok = n1 >= min_count or (n2 >= 2 and VILLAGE_SUFFIX.search(rep.split()[-1] if rep.split() else rep))
        if ok and all(sim(key, kk) < 0.82 for kk in known_keys):
            out.append((rep, n1 + n2))
    singles = [(r, n) for r, n in out if len(r.split()) == 1]
    final = []
    for r, n in out:
        ws = r.split()
        if len(ws) >= 2 and any(
            sim(norm_key(w), norm_key(sr)) >= 0.85 and sn >= 3 * n for w in ws for sr, sn in singles
        ):
            continue
        final.append(r)
    return final


# =====================================================================================
# 5. ASSEMBLE RAW -> CLEAN DATAFRAME
# =====================================================================================
def fix_serials(raw_rows, window=20):
    """Voters are printed consecutively, so true serial = row position + a (nearly) constant offset.
    The most common offset in a window around each row beats a single misread digit (e.g. 971)."""
    ocr = [tidy_sl(r["sl"]) for r in raw_rows]
    offs = [(v - i) if v is not None else None for i, v in enumerate(ocr)]
    out = []
    for i, v in enumerate(ocr):
        win = [o for o in offs[max(0, i - window): i + window + 1] if o is not None]
        if not win:
            out.append((None, None))
            continue
        s_i = i + Counter(win).most_common(1)[0][0]
        out.append((s_i, None if v == s_i else ("Sl.No. corrected" if v is not None else "Sl.No. inferred")))
    return out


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
    serials = fix_serials(raw_rows)
    for r, (sl, sl_flag) in zip(raw_rows, serials):
        name = tidy_name(join_wrapped(r["name"]))
        if not name or len(name) < 3 or re.search(r"mother roll|photo electoral|electoral roll", name, re.I):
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

        recs.append(dict(
            _page=r["page"],
            sl=sl,
            name=name,
            rel_name=rel_name,
            relation=relation,
            addr=tidy_address(r["addr"]),
            qual=qual_val,
            occ=occ_val,
            dob=dob,
            gender=gender,
            epic=parse_epic(r["epic"]),
            _flags=[f for f in (dflag, gflag, sl_flag) if f],
        ))

    df = pd.DataFrame(recs)
    if df.empty:
        return pd.DataFrame(columns=OUT_COLS + ["Mandal", "Part No."]), pd.DataFrame()

    df = df.reset_index(drop=True)
    n = len(df)
    for i in range(n):                       # forward: previous serial + 1
        if (df.at[i, "sl"] is None or pd.isna(df.at[i, "sl"])) and i > 0 and not pd.isna(df.at[i - 1, "sl"]):
            df.at[i, "sl"] = df.at[i - 1, "sl"] + 1
            df.at[i, "_flags"] = df.at[i, "_flags"] + ["Sl.No. inferred"]
    for i in range(n - 2, -1, -1):           # backward: leading gaps, next serial - 1
        if (df.at[i, "sl"] is None or pd.isna(df.at[i, "sl"])) and not pd.isna(df.at[i + 1, "sl"]):
            df.at[i, "sl"] = df.at[i + 1, "sl"] - 1
            df.at[i, "_flags"] = df.at[i, "_flags"] + ["Sl.No. inferred"]
    for i in range(n):
        if df.at[i, "sl"] is None or pd.isna(df.at[i, "sl"]):
            df.at[i, "sl"] = 1
            df.at[i, "_flags"] = df.at[i, "_flags"] + ["Sl.No. inferred"]
    df["sl"] = df["sl"].astype(int)
    df = df.drop_duplicates(["sl", "name"], keep="first").sort_values("sl", kind="stable").reset_index(drop=True)

    if clean_text:
        old_n, old_r = df["name"].copy(), df["rel_name"].copy()
        df["name"], df["rel_name"] = purify_person_names(df["name"], df["rel_name"])
        for i in range(len(df)):
            if df.at[i, "name"] != old_n[i] or df.at[i, "rel_name"] != old_r[i]:
                df.at[i, "_flags"] = df.at[i, "_flags"] + ["name spelling auto-corrected - verify"]
    df["rel"] = [
        f"{n} ({r})" if isinstance(n, str) and n and isinstance(r, str) and r else (n if isinstance(n, str) and n else None)
        for n, r in zip(df["rel_name"], df["relation"])
    ]

    if clean_text:
        m_occ = consolidate(df["occ"].dropna().tolist(), seeds=SEED_OCCUPATIONS)
        df["occ"] = df["occ"].map(lambda v: m_occ.get(v, v) if v else v)
        m_qual = consolidate(df["qual"].dropna().tolist(), seeds=SEED_QUALIFICATIONS)
        df["qual"] = df["qual"].map(lambda v: m_qual.get(v, v) if v else v)

    canon = list(villages)
    if not any(norm_key(c) == "khammam" for c in canon):
        canon.append("Khammam")
    if auto_discover:
        canon += discover_villages(
            df["addr"].tolist(),
            canon,
            exclude=set(NOT_A_VILLAGE) | GENERIC_PLACES,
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
            cand = next((c for c in (clean_village_token(t) for t in toks[1:]) if c), "")
            if cand and clean_candidate(cand) and norm_key(cand) not in vi.not_village:
                near, _sc = vi.nearest(cand, 0.75)
                if near:
                    v, fl = near, ["village spelling snapped to nearest - verify"]
                elif len(cand.split()) <= 2:
                    v, fl = tidy_name(cand), ["village not in master list - verify"]
            if not v and vi.generic and re.search(r"colony|nagar|road|street|rural|khammam|beside|near|centre|chowk", addr or "", re.I):
                v, fl = vi.generic, ["village assumed (town locality) - verify"]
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
        "Address (OCR)": rv["addr"],
        "Village assigned": rv["village"],
        "DOB": rv["dob"],
        "Issue(s)": rv["_flags"].map("; ".join),
    })
    return out, review


def build_dataframe(raw_rows, villages, cutoff=0.82, auto_discover=True, clean_text=True, mandal="", part="", aliases=None):
    """Cached wrapper: re-clicking widgets no longer re-runs the heavy fuzzy matching."""
    key = hashlib.md5(pickle.dumps((raw_rows, list(villages), cutoff, auto_discover, clean_text, mandal, part,
                                    sorted((aliases or {}).items())))).hexdigest()
    store = st.session_state.setdefault("_df_cache", {})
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
    g = master.groupby(keys if len(keys) > 1 else keys[0], dropna=False)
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
    """xlsxwriter version: styles whole columns / ranges instead of every cell (5-10x faster)."""
    buf = io.BytesIO()
    summ = village_summary(master)
    with pd.ExcelWriter(buf, engine="xlsxwriter") as xw:
        wb = xw.book
        hdr = wb.add_format({"bold": True, "font_color": "#FFFFFF", "bg_color": "#1F4E78", "align": "center",
                             "valign": "vcenter", "text_wrap": True, "border": 1, "border_color": "#D1D5DB",
                             "font_name": "Calibri", "font_size": 11})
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
                ws.conditional_format(1, 0, n_rows, n_cols - 1,
                                      {"type": "formula", "criteria": "=MOD(ROW(),2)=0", "format": zebra})
                ws.conditional_format(1, 0, n_rows, n_cols - 1,
                                      {"type": "formula", "criteria": "=TRUE", "format": grid})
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
    """Cached: the workbook is rebuilt only when the data actually changes."""
    key = hashlib.md5(
        master.to_csv(index=False).encode() + review.to_csv(index=False).encode() + str(village_sheets).encode()
    ).hexdigest()
    store = st.session_state.setdefault("_xlsx_cache", {})
    if key not in store:
        if len(store) > 6:
            store.clear()
        store[key] = _to_excel_impl(master, review, village_sheets)
    return store[key]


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
        <p>Auto-detects Mandal &amp; Part No. from Page 1 of each PDF, purifies all columns (Male &amp; Female voters, Qualification, Occupation, Address, and Village/Hamlet), and exports clean multi-sheet Excel / ZIP.</p>
    </div>
    """, unsafe_allow_html=True)

    with st.sidebar:
        st.header("Extraction & Purification Settings")
        dpi = st.select_slider("OCR resolution (DPI)", [200, 250, 300], 300, help="300 = best accuracy. 250 is ~25% faster with a small accuracy drop.")
        cores = os.cpu_count() or 1
        workers = st.slider("Parallel workers", 1, max(2, min(cores, 8)), safe_workers(),
                            help="Auto-set to what this machine's memory can hold. More workers = faster ONLY if RAM allows.")
        _lim, _used = mem_limit_mb(), mem_used_mb()
        st.caption(f"Memory: {(_used or 0):,.0f} / {_lim:,.0f} MB" if _used else f"Memory limit: {_lim:,.0f} MB")
        cutoff = st.slider(
            "Village match strictness", 0.70, 0.95, 0.82, 0.01,
            help="Lower = more aggressive spelling correction"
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
        st.info("Upload one or more PDFs above. Mandal name and Part No. are automatically read from Page 1 of each PDF and can be adjusted below.")
        return

    cfg = {}
    temp_paths = {}
    digests = {}
    os.makedirs(CACHE_ROOT, exist_ok=True)
    cleanup_old_cache()
    for u in ups:
        data = u.getbuffer()
        dig = hashlib.md5(data[: 4 << 20]).hexdigest() + f"_{u.size}"  # fast fingerprint (first 4 MB + size)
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
                    while len(futs) < workers + 1:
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
                        except Exception as e:  # a single bad page must never stop the whole job
                            p, rows, err = 0, [], repr(e)
                        raw += rows
                        if err:
                            st.session_state["errors"].append((u.name, p, err))
                        done += 1
                        bar.progress(min(1.0, done / max(1, len(pages))))
                        status.write(f"{u.name}: page {p} done ({done}/{len(pages)})")
                    top_up()
            gc.collect()
            raw.sort(key=lambda r: r.get("page", 0))   # pages finish out of order; restore PDF order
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

        t1, t2, t3 = st.tabs(["Master roll", "Village summary", "Review"])
        t1.dataframe(master, width="stretch")
        t2.dataframe(village_summary(master), width="stretch")
        t3.dataframe(review, width="stretch")

        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ts = datetime.now().strftime("%Y%m%d_%H%M")
        if len(per_file) == 1:
            fname, (m, r) = next(iter(per_file.items()))
            mand_tag = re.sub(r"[^A-Za-z0-9]+", "_", cfg.get(fname, ("", ""))[0]).strip("_")
            out_name = f"{mand_tag or os.path.splitext(fname)[0]}_Purified_{ts}.xlsx"
            st.download_button("📗 Download Excel (.xlsx)", to_excel(m, r), out_name, mime=mime, width="stretch")
        else:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr(f"District_Combined_{ts}.xlsx", to_excel(master, review, village_sheets=False))
                for fname, (m, r) in per_file.items():
                    mand_tag = re.sub(r"[^A-Za-z0-9]+", "_", cfg.get(fname, ("", ""))[0]).strip("_")
                    z.writestr(f"{mand_tag or os.path.splitext(fname)[0]}_Purified.xlsx", to_excel(m, r))
            st.download_button(
                "🗜️ Download ZIP (district workbook + one Excel per PDF)",
                buf.getvalue(),
                f"District_Voter_Lists_Purified_{ts}.zip",
                mime="application/zip",
                width="stretch",
            )
if __name__ == "__main__":
    main()
