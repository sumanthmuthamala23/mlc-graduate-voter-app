import streamlit as st
import fitz  # PyMuPDF
import pytesseract
from PIL import Image, ImageEnhance, ImageOps
import pandas as pd
import numpy as np
import sqlite3
import difflib
import gc
import re
import os
import io
import json
import time
import base64
import zipfile
import requests
from datetime import datetime

# ==============================================================================
# PAGE CONFIGURATION
# ==============================================================================
st.set_page_config(
    page_title="Graduate MLC Electoral Roll Console | Khammam",
    page_icon="🚗",
    layout="wide",
    initial_sidebar_state="collapsed"
)

DB_PATH = "/tmp/electoral_roll_checkpoint.db"
TEMP_PDF_PATH = "/tmp/active_roll_stream.pdf"

TARGET_COLUMNS = [
    "Sl.No.",
    "Name of Elector",
    "Name of Father / Mother / Husband",
    "Village / Hamlet",
    "Address",
    "Qualification",
    "Occupation",
    "Date of Birth",
    "Male / Female / Third Gender",
    "EPIC Number of AC (if any)"
]

# ==============================================================================
# TELANGANA JURISDICTION & VILLAGEINFO.IN DYNAMIC LOOKUP + SPELLING NORMALIZER
# ==============================================================================
MLC_DISTRICTS_AND_MANDALS = {
    "khammam": [
        "bonakal", "chinthakani", "enkoor", "kalluru", "kamepalli", "khammam",
        "khammam rural", "khammam urban", "konijerla", "kusumanchi", "madhira",
        "mudigonda", "nelakondapalli", "penuballi", "raghunadhapalem", "raghunathapalem",
        "sathupalli", "singareni", "thallada", "tirumalayapalem", "vemsoor", "wyra", "yerrupalem"
    ],
    "bhadradri kothagudem": [
        "allapalli", "annapureddypalli", "aswapuram", "aswaraopeta", "bhadrachalam",
        "burgampahad", "chandrugonda", "cherla", "chunchupalli", "dammapeta", "dummugudem",
        "gundala", "julurpad", "karakagudem", "kothagudem", "laxmidevipalli", "manuguru",
        "mulakalapalli", "palvancha", "pinapaka", "sujathanagar", "tekulapalli", "yellandu"
    ],
    "hanumakonda": [
        "bheemadevarpalli", "bheemaram", "damera", "dharmasagar", "elkathurthy",
        "hanumakonda", "hasanparthy", "inavolu", "kamalapur", "kazipet", "nadikuda",
        "parkal", "shayampet", "velair"
    ],
    "warangal": [
        "atmakur", "chennaraopet", "duggondi", "geesugonda", "khanapur", "khila warangal",
        "narsampet", "nekkonda", "parvathagiri", "rayaparthy", "sangem", "warangal", "wardhannapet"
    ],
    "mahabubabad": [
        "bayyaram", "chinna gudur", "danthalapalle", "dornakal", "gangaram", "garla",
        "gudur", "inugurthy", "kesamudram", "kothaguda", "kuravi", "mahabubabad",
        "maripeda", "narsimhulapet", "nellikudur", "seerole"
    ],
    "jangaon": [
        "bachannapet", "chilpur", "devaruppula", "jangaon", "kod指定", "kodakandla",
        "lingalaghanpur", "narmetta", "palakurthi", "raghunathpally", "station ghanpur",
        "tharigoppula", "zaffergadh"
    ],
    "jayashankar bhupalpally": [
        "bhupalpally", "chityal", "ghanpur", "kataram", "mahadevpur", "malhar rao",
        "mogullapally", "mutharam", "palimela", "regonda", "tekumatla"
    ],
    "mulugu": [
        "eturnagaram", "govindaraopet", "kannaigudem", "mangapet", "mulugu",
        "tadvai", "venkatapur", "venkatapuram", "wazeed"
    ],
    "nalgonda": [
        "adavidevulapally", "anumula", "chandampet", "chandur", "chityal", "damaracherla",
        "devarakonda", "gundlapally", "gurrampode", "haliya", "kanagal", "kattangur",
        "kethepally", "kondamallepally", "madugulapally", "marriguda", "miryalaguda",
        "munugode", "nakrekal", "nalgonda", "nampally", "narketpally", "neredugommu",
        "nidamanoor", "pedda adiserlapally", "peddavoora", "saligouraram", "thipparthy",
        "thripuraram", "vemulapally"
    ],
    "suryapet": [
        "ananthagiri", "arvapally", "atmakur", "chilkur", "chivvemla", "garidepally",
        "huzurnagar", "jajireddygudem", "kodad", "maddirala", "mattampally", "mellachervu",
        "mothey", "munagala", "nadigudem", "nagaram", "nereducharla", "noothankal",
        "palakeedu", "penpahad", "suryapet", "thirumalagiri", "thungathurthi"
    ],
    "yadadri bhuvanagiri": [
        "addagudur", "alair", "atmakur", "bhongir", "bhoodan pochampally", "bibinagar",
        "choutuppal", "gundala", "motakondur", "mothkur", "narayanpur", "rajapet",
        "ramannapet", "turkapally", "valigonda", "yadagirigutta"
    ]
}

ALL_KNOWN_MANDALS_AND_DISTRICTS = set(MLC_DISTRICTS_AND_MANDALS.keys())
for _m_list in MLC_DISTRICTS_AND_MANDALS.values():
    ALL_KNOWN_MANDALS_AND_DISTRICTS.update(_m_list)

@st.cache_data(ttl=86400, show_spinner=False)
def fetch_official_villages_from_villageinfo(district_name: str, mandal_name: str) -> list:
    """Fetches official revenue village names for the detected District & Mandal from villageinfo.in."""
    if not district_name or not mandal_name or district_name == "N/A" or mandal_name == "N/A":
        return []
    dist_slug = re.sub(r'[^a-z0-9]+', '-', district_name.strip().lower()).strip('-')
    mandal_slug = re.sub(r'[^a-z0-9]+', '-', mandal_name.strip().lower()).strip('-')
    url = f"https://villageinfo.in/telangana/{dist_slug}/{mandal_slug}.html"
    try:
        resp = requests.get(url, timeout=6, headers={"User-Agent": "Mozilla/5.0"})
        if resp.status_code == 200:
            # Extract village links matching /telangana/<dist>/<mandal>/<village>.html
            pattern = rf'/telangana/{re.escape(dist_slug)}/{re.escape(mandal_slug)}/([a-z0-9\-]+)\.html'
            slugs = set(re.findall(pattern, resp.text, flags=re.IGNORECASE))
            villages = []
            for s in slugs:
                v_title = " ".join(w.capitalize() for w in s.split('-'))
                if len(v_title) >= 3:
                    villages.append(v_title)
            return sorted(list(set(villages)))
    except Exception:
        pass
    return []

def phonetic_skeleton(name: str) -> str:
    """Normalizes Telugu-English transliteration variants (e.g., Yerraboduthanda vs Errabodu Thanda, Kesupally vs Kesupalli)."""
    s = re.sub(r'[^a-z0-9]', '', name.lower())
    # Normalize common Telugu-to-English spelling variations
    s = s.replace('thanda', 'tanda').replace('thada', 'tanda').replace('thnda', 'tanda')
    s = s.replace('pally', 'palli').replace('pallie', 'palli').replace('pallay', 'palli')
    s = s.replace('puram', 'pur').replace('purm', 'pur').replace('pura', 'pur')
    s = s.replace('madharam', 'madaram').replace('madhram', 'madaram')
    s = s.replace('raghavapuram', 'ragavapur').replace('raghavapur', 'ragavapur')
    s = s.replace('bajar', 'bazar').replace('colany', 'colony').replace('colny', 'colony')
    s = s.replace('dh', 'd').replace('th', 't').replace('bh', 'b').replace('kh', 'k').replace('ph', 'p')
    s = s.replace('ee', 'i').replace('oo', 'u').replace('aa', 'a')
    if s.startswith('ye'):
        s = 'e' + s[2:]
    s = re.sub(r'(.)\1+', r'\1', s)
    return s

def extract_raw_locality_from_address(address: str, mandal_hint: str = "", district_hint: str = "") -> str:
    """Extracts the primary Village, Thanda, Hamlet, or Colony from a CEO Telangana address string."""
    if not address:
        return "Unassigned / Review"

    # Remove leading house numbers (e.g. "1-16,", "H.No 3-89,", "4-83/4,", "8-32/K,")
    cleaned = re.sub(
        r'^(?:H\.?\s*No\.?|Door\s*No\.?|Plot\s*No\.?|House\s*No\.?)?\s*[\dA-Za-z\-\/]+\s*,\s*',
        '',
        address.strip(),
        flags=re.IGNORECASE
    )
    parts = [p.strip() for p in cleaned.split(',') if p.strip()]
    if not parts:
        return "Unassigned / Review"

    ignore_admin = set(ALL_KNOWN_MANDALS_AND_DISTRICTS)
    if mandal_hint and mandal_hint != "N/A":
        ignore_admin.add(mandal_hint.strip().lower())
    if district_hint and district_hint != "N/A":
        ignore_admin.add(district_hint.strip().lower())

    generic_words = {
        'main road', 'street', 'bazar', 'bazaar', 'village', 'gp', 'post',
        'mandal', 'district', 'dist', 'telangana', 'india', 'near', 'opp', 'opposite'
    }

    # Priority 1: Any segment containing a strong habitation/hamlet suffix
    habitation_suffixes = re.compile(
        r'\b(thanda|tanda|gudem|palli|pally|puram|peta|pet|wada|vada|nagar|colony|banjara|banjar|kunta|giri|cherla|palem|padu)\b',
        re.IGNORECASE
    )
    # Prefer specific hamlet/thanda over generic "Sc Colony" if both exist
    specific_habitats = []
    colony_habitats = []
    for p in parts:
        p_clean = re.sub(r'\b(village|gp|mandal|dist|district|post|enkur|enkoor|khammam)\b', '', p, flags=re.IGNORECASE).strip(" -.,")
        if not p_clean or p_clean.lower() in ignore_admin or p_clean.lower() in generic_words:
            continue
        if re.fullmatch(r'[\d\-\/A-Za-z]{1,6}', p_clean) and any(c.isdigit() for c in p_clean):
            continue
        if habitation_suffixes.search(p_clean):
            if re.search(r'\b(colony|ward)\b', p_clean, re.IGNORECASE):
                colony_habitats.append(p_clean)
            else:
                specific_habitats.append(p_clean)

    if specific_habitats:
        return specific_habitats[0].title()

    # Priority 2: First non-mandal, non-district meaningful place segment
    for p in parts:
        p_clean = re.sub(r'\b(village|gp|mandal|dist|district|post)\b', '', p, flags=re.IGNORECASE).strip(" -.,")
        if not p_clean or p_clean.lower() in ignore_admin or p_clean.lower() in generic_words:
            continue
        if re.fullmatch(r'[\d\-\/A-Za-z]{1,6}', p_clean) and any(c.isdigit() for c in p_clean):
            continue
        if len(p_clean) >= 3:
            return p_clean.title()

    if colony_habitats:
        return colony_habitats[0].title()

    return "Unassigned / Review"

def assign_normalized_villages(df: pd.DataFrame, district_name: str = "", mandal_name: str = "") -> pd.DataFrame:
    """Normalizes spelling variants across the whole DataFrame and maps to official villageinfo.in names where matched."""
    if df.empty:
        return df

    official_villages = fetch_official_villages_from_villageinfo(district_name, mandal_name)
    official_skel_map = {phonetic_skeleton(v): v for v in official_villages if len(phonetic_skeleton(v)) >= 4}

    raw_localities = [
        extract_raw_locality_from_address(addr, mandal_name, district_name)
        for addr in df["Address"].astype(str).tolist()
    ]

    # Count frequency of each raw locality to pick the cleanest canonical spelling
    freq = {}
    for loc in raw_localities:
        if loc != "Unassigned / Review":
            freq[loc] = freq.get(loc, 0) + 1

    # Cluster variants by phonetic skeleton
    skel_to_canonical = {}
    for loc, count in sorted(freq.items(), key=lambda x: -x[1]):
        sk = phonetic_skeleton(loc)
        if not sk or len(sk) < 3:
            continue

        # 1. Check exact phonetic match against official villageinfo.in revenue villages
        if sk in official_skel_map:
            skel_to_canonical[sk] = official_skel_map[sk]
            continue

        # 2. Check close phonetic match against already-seen canonical clusters
        matched_sk = None
        for existing_sk in skel_to_canonical:
            if sk == existing_sk:
                matched_sk = existing_sk
                break
            if len(sk) >= 6 and len(existing_sk) >= 6:
                ratio = difflib.SequenceMatcher(None, sk, existing_sk).ratio()
                if ratio >= 0.86:
                    matched_sk = existing_sk
                    break

        if matched_sk:
            skel_to_canonical[sk] = skel_to_canonical[matched_sk]
        else:
            # Clean title formatting (e.g., "Yerraboduthanda" -> "Yerrabodu Thanda")
            pretty = re.sub(r'([a-z])(Thanda|Tanda|Gudem|Puram|Peta|Nagar|Colony)\b', r'\1 \2', loc)
            skel_to_canonical[sk] = pretty

    normalized_col = []
    for loc in raw_localities:
        if loc == "Unassigned / Review":
            normalized_col.append(loc)
        else:
            sk = phonetic_skeleton(loc)
            normalized_col.append(skel_to_canonical.get(sk, loc))

    df["Village / Hamlet"] = normalized_col
    return df

# ==============================================================================
# PERSISTENT SQLITE CHECKPOINT STORE (PREVENTS RESTARTING FROM PAGE 2)
# ==============================================================================
def init_checkpoint_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS done_pages (
            file_sig TEXT,
            page_num_1indexed INTEGER,
            PRIMARY KEY (file_sig, page_num_1indexed)
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS extracted_voters (
            file_sig TEXT,
            sl_no INTEGER,
            elector_name TEXT,
            relation_name TEXT,
            village_hamlet TEXT,
            address TEXT,
            qualification TEXT,
            occupation TEXT,
            dob TEXT,
            gender TEXT,
            epic_no TEXT,
            PRIMARY KEY (file_sig, sl_no)
        )
    """)
    # Migrate older schema if village_hamlet column wasn't present
    cur.execute("PRAGMA table_info(extracted_voters)")
    cols = {row[1] for row in cur.fetchall()}
    if "village_hamlet" not in cols:
        cur.execute("ALTER TABLE extracted_voters ADD COLUMN village_hamlet TEXT DEFAULT ''")
    conn.commit()
    conn.close()

init_checkpoint_db()

def get_completed_pages(file_sig: str) -> set:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    cur = conn.cursor()
    cur.execute("SELECT page_num_1indexed FROM done_pages WHERE file_sig = ?", (file_sig,))
    pages = {int(row[0]) for row in cur.fetchall()}
    conn.close()
    return pages

def save_page_checkpoint(file_sig: str, page_num_1indexed: int, rows: list):
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    cur = conn.cursor()
    for r in rows:
        cur.execute("""
            INSERT OR REPLACE INTO extracted_voters (
                file_sig, sl_no, elector_name, relation_name, village_hamlet,
                address, qualification, occupation, dob, gender, epic_no
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            file_sig,
            int(r["Sl.No."]),
            r["Name of Elector"],
            r["Name of Father / Mother / Husband"],
            r.get("Village / Hamlet", ""),
            r["Address"],
            r["Qualification"],
            r["Occupation"],
            r["Date of Birth"],
            r["Male / Female / Third Gender"],
            r["EPIC Number of AC (if any)"]
        ))
    cur.execute("""
        INSERT OR REPLACE INTO done_pages VALUES (?, ?)
    """, (file_sig, int(page_num_1indexed)))
    conn.commit()
    conn.close()

def load_checkpoint_df(file_sig: str) -> pd.DataFrame:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    df = pd.read_sql_query("""
        SELECT
            sl_no AS "Sl.No.",
            elector_name AS "Name of Elector",
            relation_name AS "Name of Father / Mother / Husband",
            village_hamlet AS "Village / Hamlet",
            address AS "Address",
            qualification AS "Qualification",
            occupation AS "Occupation",
            dob AS "Date of Birth",
            gender AS "Male / Female / Third Gender",
            epic_no AS "EPIC Number of AC (if any)"
        FROM extracted_voters
        WHERE file_sig = ?
        ORDER BY sl_no ASC
    """, conn, params=(file_sig,))
    conn.close()
    if not df.empty:
        df["Sl.No."] = df["Sl.No."].astype(int)
    return df

def clear_checkpoint_for_file(file_sig: str):
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("DELETE FROM done_pages WHERE file_sig = ?", (file_sig,))
    conn.execute("DELETE FROM extracted_voters WHERE file_sig = ?", (file_sig,))
    conn.commit()
    conn.close()

# ==============================================================================
# ULTRA-LIGHT PERSISTENT BACKGROUND + ANIMATED CRYSTAL-GLASS THEME
# ==============================================================================
def get_background_css() -> str:
    cached_jpg = "/tmp/mlc_console_bg_opt.jpg"
    if not os.path.exists(cached_jpg):
        for candidate in [
            "MLC Graduates console background.png",
            "MLC Graduates console background.jpg",
            "1984448.png",
            "background.png"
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
        with open(cached_jpg, "rb") as f:
            b64_bg = base64.b64encode(f.read()).decode("utf-8")
        return f"""
            background-image: url("data:image/jpeg;base64,{b64_bg}") !important;
            background-size: cover !important;
            background-position: center center !important;
            background-repeat: no-repeat !important;
            background-attachment: fixed !important;
        """
    return """
        background: linear-gradient(135deg, #FFF0F6 0%, #FCE4EC 50%, #F8BBD0 100%) !important;
    """

def inject_animated_theme():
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
            max-width: 940px !important;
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

        @keyframes radarPulse {{
            0% {{ transform: scale(0.92); box-shadow: 0 0 0 0 rgba(230, 26, 141, 0.85); }}
            70% {{ transform: scale(1.12); box-shadow: 0 0 0 14px rgba(230, 26, 141, 0); }}
            100% {{ transform: scale(0.92); box-shadow: 0 0 0 0 rgba(230, 26, 141, 0); }}
        }}

        @keyframes floatOrb {{
            0%, 100% {{ transform: translateY(0px) scale(1); opacity: 0.7; }}
            50% {{ transform: translateY(-14px) scale(1.15); opacity: 1; }}
        }}

        .floating-sparkle-left {{
            position: fixed;
            top: 16%;
            left: 30%;
            font-size: 22px;
            pointer-events: none;
            z-index: 5;
            animation: floatOrb 3.8s ease-in-out infinite;
        }}
        .floating-sparkle-right {{
            position: fixed;
            top: 26%;
            right: 32%;
            font-size: 22px;
            pointer-events: none;
            z-index: 5;
            animation: floatOrb 4.4s ease-in-out infinite 1.2s;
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

        .processing-glass-box {{
            background: linear-gradient(135deg, rgba(255, 255, 255, 0.95) 0%, rgba(255, 240, 248, 0.94) 100%) !important;
            border: 2.5px solid #E61A8D !important;
            border-radius: 16px;
            padding: 16px 22px;
            margin: 12px 0;
            display: flex;
            align-items: center;
            gap: 14px;
            box-shadow: 0 10px 30px rgba(230, 26, 141, 0.28);
            animation: goldBorderGlow 2.5s infinite ease-in-out;
        }}
        .pulse-orb {{
            width: 18px;
            height: 18px;
            border-radius: 50%;
            background: #E61A8D;
            flex-shrink: 0;
            animation: radarPulse 1.2s infinite;
        }}
        .processing-text {{
            color: #880E4F !important;
            font-weight: 800;
            font-size: 14.5px;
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

        label[data-testid="stWidgetLabel"] p {{
            color: #880E4F !important;
            font-weight: 800 !important;
            background: rgba(255, 255, 255, 0.90);
            padding: 3px 10px;
            border-radius: 8px;
            border: 1px solid #F8BBD0;
            display: inline-block;
        }}

        .stTextInput input, .stSelectbox div[data-baseweb="select"] {{
            background-color: rgba(255, 255, 255, 0.96) !important;
            border: 1.5px solid #E61A8D !important;
            border-radius: 10px !important;
            color: #0F172A !important;
            font-weight: 700 !important;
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

    <div class="floating-sparkle-left">✨</div>
    <div class="floating-sparkle-right">🌸</div>
    <div class="persistent-credit-bar">
        Designed and Developed by - <span>SUMANTH MUTHAMALA</span>
    </div>
    """, unsafe_allow_html=True)

inject_animated_theme()

# ==============================================================================
# API KEY POOL RETRIEVER
# ==============================================================================
def get_api_keys() -> list:
    keys = []
    if st.session_state.get("custom_api_key", "").strip():
        keys.append(st.session_state["custom_api_key"].strip())
    try:
        if "GEMINI_API_KEYS" in st.secrets:
            val = st.secrets["GEMINI_API_KEYS"]
            if isinstance(val, list):
                keys.extend([str(k).strip() for k in val if str(k).strip()])
            elif isinstance(val, str):
                cleaned = val.replace('"', '').replace("'", "").replace('[', '').replace(']', '')
                keys.extend([p.strip() for p in cleaned.split(",") if p.strip()])
        elif "GEMINI_API_KEY" in st.secrets:
            keys.append(str(st.secrets["GEMINI_API_KEY"]).strip())
    except Exception:
        pass
    for env_k in ["GEMINI_API_KEY", "GOOGLE_API_KEY"]:
        if os.environ.get(env_k):
            keys.append(os.environ[env_k].strip())
    seen = set()
    out = []
    for k in keys:
        clean_k = k.strip().replace('"', '').replace("'", "")
        if len(clean_k) > 15 and clean_k not in seen:
            seen.add(clean_k)
            out.append(clean_k)
    return out

# ==============================================================================
# EXACT PDF ADDRESS PURIFICATION & COLUMN SANITIZATION
# ==============================================================================
def purify_pdf_address(raw_text: str) -> str:
    if not raw_text:
        return ""
    txt = re.sub(r'[\u0C00-\u0C7F]+', ' ', str(raw_text))
    txt = re.sub(r'[^\x20-\x7E\n]', ' ', txt)

    cleaned_lines = []
    for line in txt.split('\n'):
        line = re.sub(r'^[\|\[\]\{\}\\]+|[\|\[\]\{\}\\]+$', '', line).strip()
        if not line:
            continue
        tokens = []
        for tok in line.split():
            tok_clean = re.sub(r'^[\|\[\]\{\}]+|[\|\[\]\{\}]+$', '', tok)
            if not tok_clean or tok_clean in ['|', ']', '[', '{', '}', '~', '`']:
                continue
            if re.fullmatch(r'[a-z]{2,4}', tok_clean) and tok_clean not in [
                'and', 'of', 'in', 'at', 'to', 'no', 'st', 'rd', 'nd', 'th',
                'near', 'opp', 'road', 'main', 'post', 'dist', 'ward', 'gp', 'hno', 'bc', 'sc', 'oc', 'vtc'
            ]:
                continue
            tokens.append(tok_clean)
        if tokens:
            cleaned_lines.append(" ".join(tokens))

    addr = re.sub(r'\s+', ' ', " ".join(cleaned_lines)).strip()
    addr = re.sub(r'\s*,\s*', ', ', addr)
    addr = re.sub(r',+', ',', addr).strip(' ,')
    return addr

def clean_epic_only(raw_val: str) -> str:
    if not raw_val:
        return ""
    txt = re.sub(r'[\u0C00-\u0C7F]+', ' ', str(raw_val))
    txt = re.split(r'\b(?:PS|SI|Sl)\.?\s*No\.?', txt, flags=re.IGNORECASE)[0]

    epic_m = re.search(r'\b([A-Za-z]{3}\d{7})\b', txt)
    epic_no = epic_m.group(1).upper() if epic_m else ""
    if epic_no.startswith("RON"):
        epic_no = "RQN" + epic_no[3:]
    if epic_no.startswith("SPL"):
        epic_no = "SLP" + epic_no[3:]

    ac_name = ""
    ac_m = re.search(r'(\d{2,3}\s*-\s*[A-Za-z\(\)]+)', txt)
    if ac_m:
        ac_name = re.sub(r'\s+', '', ac_m.group(1)).replace('(SCq)', '(SC)').replace('(SCO)', '(SC)')
    elif "wyra" in txt.lower():
        ac_name = "115-Wyra(ST)"
    elif "madhira" in txt.lower():
        ac_name = "114-Madhira(SC)"
    elif "khammam" in txt.lower():
        ac_name = "112-Khammam"
    elif "palair" in txt.lower():
        ac_name = "113-Palair"
    elif "sathupalli" in txt.lower():
        ac_name = "116-Sathupalli(SC)"

    if epic_no and ac_name:
        return f"{epic_no} ({ac_name})"
    return epic_no or ac_name

def filter_pure_english_name(raw_text: str) -> str:
    if not raw_text:
        return ""
    txt = re.sub(r'[\u0C00-\u0C7F]+', ' ', str(raw_text))
    txt = re.sub(r'[^\x20-\x7E\n]', ' ', txt)

    valid_lines = []
    for line in txt.split('\n'):
        line = re.sub(r'^[\|\[\]\{\}\/\\\-\.\,\:]+|[\|\[\]\{\}\/\\]+$', '', line).strip()
        if not line:
            continue
        clean_words = []
        for w in line.split():
            w_clean = re.sub(r'^[^\w]+|[^\w\.]+$', '', w)
            if not w_clean:
                continue
            if not re.match(r'^[A-Z][a-zA-Z\.]*$', w_clean):
                continue
            if len(w_clean) == 1 and w_clean not in ['B', 'K', 'M', 'N', 'P', 'R', 'S', 'V']:
                continue
            if w_clean.lower() in [
                'colony', 'bazar', 'street', 'road', 'main', 'village', 'thanda',
                'hno', 'sc', 'st', 'bc', 'oc', 'str', 'col', 'baz', 'pur', 'cc', 'ba', 'pu', 'hn'
            ]:
                continue
            clean_words.append(w_clean)
        if clean_words:
            valid_lines.append(" ".join(clean_words))

    return re.sub(r'\s+', ' ', " ".join(valid_lines)).strip()

def filter_clean_field(raw_text: str) -> str:
    if not raw_text:
        return ""
    txt = re.sub(r'[\u0C00-\u0C7F]+', ' ', str(raw_text))
    txt = re.sub(r'[^\x20-\x7E\n]', ' ', txt)
    lines = [
        re.sub(r'^[\|\[\]\{\}\/\\]+|[\|\[\]\{\}\/\\]+$', '', l).strip()
        for l in txt.split('\n')
        if l.strip()
    ]
    return re.sub(r'\s+', ' ', " ".join(lines)).strip()

def sanitize_record(rec: dict, forced_sl: int = None) -> dict:
    if forced_sl is not None:
        sl_num = int(forced_sl)
    else:
        sl_digits = re.sub(r'\D', '', str(rec.get("Sl.No.", "")))
        if not sl_digits:
            return None
        sl_num = int(sl_digits)

    name = filter_pure_english_name(rec.get("Name of Elector", ""))
    if not name:
        return None

    rel_raw = str(rec.get("Name of Father / Mother / Husband", ""))
    rel_type = ""
    m_rel = re.search(r'\b(Father|Mother|Husband|Wife|Other)\b', rel_raw, re.IGNORECASE)
    if m_rel:
        rel_type = m_rel.group(1).capitalize()
        rel_raw = re.sub(r'\b(Father|Mother|Husband|Wife|Other)\b', '', rel_raw, flags=re.IGNORECASE)
    rel_name = filter_pure_english_name(rel_raw)
    rel = f"{rel_name} ({rel_type})" if (rel_type and rel_name) else rel_name

    addr = purify_pdf_address(rec.get("Address", ""))
    qual = filter_clean_field(rec.get("Qualification", ""))
    occ = filter_clean_field(rec.get("Occupation", ""))
    dob = filter_clean_field(rec.get("Date of Birth", ""))
    gen = str(rec.get("Male / Female / Third Gender", "")).lower()
    epic = clean_epic_only(rec.get("EPIC Number of AC (if any)", ""))

    for pat, rep in [
        (r'\bB\s*Tech\b|\bBtech\b|\bBetech\b|\bBteach\b', 'B Tech'),
        (r'\bB\s*Sc\b|\bBsc\b', 'B Sc'),
        (r'\bB\s*Com\b|\bBcom\b', 'B Com'),
        (r'\bB\s*Ed\b|\bBed\b', 'B Ed'),
        (r'\bDegreee\b|\bDdegree\b|\bDergee\b|\bDeegree\b', 'Degree'),
        (r'\bGradutation\b|\bGraduations\b', 'Graduation'),
    ]:
        qual = re.sub(pat, rep, qual, flags=re.IGNORECASE)

    for pat, rep in [
        (r'\bPraviate\b|\bPrivite\b|\bPrivet\b|\bPreveate\b|\bPravite\b|\bPrivat\b', 'Private'),
        (r'\bEmploye\b|\bEmpoylee\b|\bEmpolyee\b|\bEmploee\b|\bEmply\b', 'Employee'),
        (r'\bUnemploy\b|\bUnemployee\b', 'Unemployed'),
        (r'\bHous\s*Wife\b|\bHoue\s*Wife\b|\bHose\s*Wife\b', 'House Wife'),
        (r'\bFormar\b|\bFramar\b', 'Farmer'),
    ]:
        occ = re.sub(pat, rep, occ, flags=re.IGNORECASE)

    if "female" in gen or "స్త్రీ" in gen:
        gen_clean = "Female"
    elif "male" in gen or "పు" in gen:
        gen_clean = "Male"
    elif "third" in gen or "trans" in gen:
        gen_clean = "Third Gender"
    else:
        gen_clean = ""

    m_dob = re.search(r'(\d{1,2})\s*[\-\/]?\s*([A-Za-z]{3})\s*[\-\/]?\s*(\d{4})', dob)
    if m_dob:
        dob = f"{m_dob.group(1).zfill(2)}-{m_dob.group(2).capitalize()}-{m_dob.group(3)}"

    return {
        "Sl.No.": sl_num,
        "Name of Elector": name,
        "Name of Father / Mother / Husband": rel,
        "Village / Hamlet": "",
        "Address": addr,
        "Qualification": qual,
        "Occupation": occ,
        "Date of Birth": dob,
        "Male / Female / Third Gender": gen_clean,
        "EPIC Number of AC (if any)": epic
    }

# ==============================================================================
# ENGINE 1: GEMINI VISION
# ==============================================================================
def extract_batch_with_gemini(page_images_b64: list, assigned_key: str):
    if not assigned_key or not page_images_b64:
        return [], "No API Key"

    prompt = """Extract ALL voter rows from these Telangana Graduate Constituency Electoral Roll pages into a JSON array.
Rules:
1. Extract ONLY the ENGLISH text for each field. Completely exclude all Telugu script.
2. Preserve exact Sl.No. in sequential order.
3. For 'Name of Father / Mother / Husband', format as: "English Name (Father)" or "(Husband)" or "(Mother)" or "(Other)".
4. For 'Address', extract the exact full English address as printed in the PDF (house number, village, landmark, mandal).
5. For 'EPIC Number of AC (if any)', extract ONLY the EPIC ID and Assembly Constituency (e.g. "SLP0993386 (115-Wyra(ST))"). DO NOT include PS.No. or Sl.No.
6. Return ONLY a JSON array of objects with these exact keys:
[
  {
    "Sl.No.": 1,
    "Name of Elector": "...",
    "Name of Father / Mother / Husband": "...",
    "Address": "...",
    "Qualification": "...",
    "Occupation": "...",
    "Date of Birth": "DD-MMM-YYYY",
    "Male / Female / Third Gender": "Male or Female",
    "EPIC Number of AC (if any)": "..."
  }
]"""

    parts = [{"text": prompt}]
    for b64_img in page_images_b64:
        parts.append({"inline_data": {"mime_type": "image/jpeg", "data": b64_img}})

    payload = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"response_mime_type": "application/json", "temperature": 0.0}
    }

    clean_k = assigned_key.strip()
    endpoints = [
        f"https://aiplatform.googleapis.com/v1/publishers/google/models/{{model}}:generateContent?key={clean_k}",
        f"https://generativelanguage.googleapis.com/v1beta/models/{{model}}:generateContent?key={clean_k}"
    ]

    headers = {"x-goog-api-key": clean_k, "Content-Type": "application/json"}
    models = ["gemini-2.5-flash", "gemini-2.0-flash"]
    last_err = ""

    for ep_template in endpoints:
        for model in models:
            url = ep_template.format(model=model)
            try:
                res = requests.post(url, headers=headers, json=payload, timeout=30)
                if res.status_code == 200:
                    raw_txt = res.json()["candidates"][0]["content"]["parts"][0]["text"]
                    m = re.search(r'(\[[\s\S]*\])', raw_txt)
                    arr = json.loads(m.group(1)) if m else json.loads(raw_txt)
                    cleaned_rows = []
                    for item in arr:
                        s_rec = sanitize_record(item)
                        if s_rec and s_rec["Name of Elector"]:
                            cleaned_rows.append(s_rec)
                    return cleaned_rows, "OK"
                elif res.status_code == 429:
                    last_err = "429"
                    time.sleep(0.6)
                    continue
                else:
                    last_err = f"HTTP {res.status_code}"
            except Exception as e:
                last_err = str(e)
                continue

    return [], last_err

# ==============================================================================
# ENGINE 2: FAST & INDEX-SAFE STREAMING COLUMN OCR
# ==============================================================================
def detect_outer_table_numpy(gray_np: np.ndarray):
    h, w = gray_np.shape
    dark = (gray_np < 165).astype(np.uint8)

    row_sums = dark.sum(axis=1)
    h_rows = np.where(row_sums > int(w * 0.55))[0]

    col_sums = dark.sum(axis=0)
    v_cols = np.where(col_sums > int(h * 0.45))[0]

    y_top = int(h_rows[0]) if len(h_rows) > 0 else int(0.055 * h)
    y_bot = int(h_rows[-1]) if len(h_rows) > 0 else int(0.885 * h)
    x_left = int(v_cols[0]) if len(v_cols) > 0 else int(0.025 * w)
    x_right = int(v_cols[-1]) if len(v_cols) > 0 else int(0.974 * w)

    if (y_bot - y_top) < int(0.65 * h):
        y_top, y_bot = int(0.055 * h), int(0.885 * h)
    if (x_right - x_left) < int(0.85 * w):
        x_left, x_right = int(0.025 * w), int(0.974 * w)

    return x_left, y_top, x_right, y_bot

def ocr_box_fast(pil_img: Image.Image, box: tuple, psm: int = 6) -> str:
    crop = pil_img.crop(box)
    hist = crop.histogram()
    total_px = crop.width * crop.height
    if total_px == 0 or (sum(hist[:200]) / total_px) < 0.004:
        return ""
    padded = ImageOps.expand(crop, border=5, fill=255)
    enhanced = ImageEnhance.Contrast(padded).enhance(2.1)
    return pytesseract.image_to_string(enhanced, lang="eng", config=f"--oem 1 --psm {psm}").strip()

def extract_single_page_streaming(page: fitz.Page, page_num_1indexed: int) -> list:
    pix = page.get_pixmap(dpi=120, colorspace=fitz.csGRAY)
    pil_img = Image.frombytes("L", [pix.width, pix.height], pix.samples)
    gray_np = np.asarray(pil_img)

    x_left, y_top, x_right, y_bot = detect_outer_table_numpy(gray_np)
    tw = x_right - x_left
    th = y_bot - y_top

    col_rel = [0.000, 0.043, 0.174, 0.295, 0.483, 0.581, 0.673, 0.754, 0.820, 0.925]
    x_cols = [x_left + int(r * tw) for r in col_rel]

    body_top = y_top + int(0.172 * th)
    row_h = (y_bot - body_top) / 4.0

    records = []
    for r_i in range(4):
        expected_sl = (page_num_1indexed - 2) * 4 + (r_i + 1)

        ry1 = int(body_top + r_i * row_h) + 3
        ry2 = int(body_top + (r_i + 1) * row_h) - 3
        rh = ry2 - ry1
        if rh <= 10:
            continue

        def cell_box(c_idx: int, y0_f: float, y1_f: float) -> tuple:
            return (
                x_cols[c_idx] + 4,
                ry1 + int(rh * y0_f),
                x_cols[c_idx + 1] - 4,
                ry1 + int(rh * y1_f)
            )

        nm_raw = ocr_box_fast(pil_img, cell_box(1, 0.00, 0.40), psm=6)
        if not filter_pure_english_name(nm_raw):
            nm_raw = ocr_box_fast(pil_img, cell_box(1, 0.00, 0.48), psm=6)
        if not filter_pure_english_name(nm_raw):
            continue

        rel_name_raw = ocr_box_fast(pil_img, cell_box(2, 0.00, 0.40), psm=6)
        rel_tag_raw = ocr_box_fast(pil_img, cell_box(2, 0.76, 0.98), psm=7)
        addr_raw = ocr_box_fast(pil_img, cell_box(3, 0.00, 0.42), psm=6)
        qual_raw = ocr_box_fast(pil_img, cell_box(4, 0.00, 0.46), psm=6)
        occ_raw = ocr_box_fast(pil_img, cell_box(5, 0.00, 0.46), psm=6)
        dob_raw = ocr_box_fast(pil_img, cell_box(6, 0.00, 0.46), psm=7)
        gen_raw = ocr_box_fast(pil_img, cell_box(7, 0.00, 0.46), psm=7)
        epic_raw = ocr_box_fast(pil_img, cell_box(8, 0.00, 0.62), psm=6)

        raw_rec = {
            "Sl.No.": expected_sl,
            "Name of Elector": nm_raw,
            "Name of Father / Mother / Husband": f"{rel_name_raw}\n{rel_tag_raw}",
            "Address": addr_raw,
            "Qualification": qual_raw,
            "Occupation": occ_raw,
            "Date of Birth": dob_raw,
            "Male / Female / Third Gender": gen_raw,
            "EPIC Number of AC (if any)": epic_raw
        }
        s_rec = sanitize_record(raw_rec, forced_sl=expected_sl)
        if s_rec:
            records.append(s_rec)

    pil_img.close()
    del gray_np, pil_img, pix
    fitz.TOOLS.store_shrink(100)
    return records

# ==============================================================================
# CHECKPOINTED RESUMABLE ORCHESTRATOR
# ==============================================================================
def run_resumable_extraction(uploaded_file_obj, file_sig: str, progress_bar, status_placeholder):
    t_start = time.time()

    if not os.path.exists(TEMP_PDF_PATH) or st.session_state.get("last_written_sig") != file_sig:
        uploaded_file_obj.seek(0)
        with open(TEMP_PDF_PATH, "wb") as f_out:
            while True:
                chunk = uploaded_file_obj.read(1024 * 1024)
                if not chunk:
                    break
                f_out.write(chunk)
        st.session_state["last_written_sig"] = file_sig
        gc.collect()

    doc = fitz.open(TEMP_PDF_PATH)
    total_pages = len(doc)

    part_info = st.session_state.get("part_meta", {"Part No": "N/A", "Mandal": "N/A", "District": "N/A"})
    if part_info.get("Part No") == "N/A" and total_pages > 0:
        try:
            p1_text = doc[0].get_text() or ""
            if len(p1_text.strip()) < 30:
                pix1 = doc[0].get_pixmap(dpi=100)
                p1_img = Image.frombytes("RGB", [pix1.width, pix1.height], pix1.samples)
                p1_text = pytesseract.image_to_string(p1_img, lang="eng")
                p1_img.close()
                del p1_img, pix1
                fitz.TOOLS.store_shrink(100)

            part_m = re.search(r'Part\s*No\.?\s*[:\-]?\s*(\d+)', p1_text, re.IGNORECASE)
            if part_m:
                part_info["Part No"] = part_m.group(1)
            mandal_m = re.search(r'Mandal\(s\)\s*[:\-]?\s*([A-Za-z\s]+)', p1_text, re.IGNORECASE)
            if mandal_m:
                part_info["Mandal"] = mandal_m.group(1).strip().split('\n')[0]
            dist_m = re.search(r'District\s*[:\-]?\s*([A-Za-z\s]+)', p1_text, re.IGNORECASE)
            if dist_m:
                part_info["District"] = dist_m.group(1).strip().split('\n')[0]
            st.session_state["part_meta"] = part_info
        except Exception:
            pass

    start_idx = 1 if total_pages > 1 else 0
    done_pages = get_completed_pages(file_sig)
    remaining_indices = [
        idx for idx in range(start_idx, total_pages)
        if 0 <= idx < len(doc) and (idx + 1) not in done_pages
    ]

    total_span = max(1, total_pages - start_idx)
    already_done_count = len(done_pages)

    api_keys = get_api_keys()
    engine_used = "Resumable Column Engine (Auto-Checkpoint)"

    def update_glass_status(msg: str):
        elapsed = time.time() - t_start
        status_placeholder.markdown(f"""
        <div class="processing-glass-box">
            <div class="pulse-orb"></div>
            <div class="processing-text">{msg} &nbsp;•&nbsp; ⏱️ {elapsed:.1f}s</div>
        </div>
        """, unsafe_allow_html=True)

    chunk_limit = 8
    processed_this_cycle = 0

    for p_idx in remaining_indices:
        current_doc_len = len(doc)
        if p_idx < 0 or p_idx >= current_doc_len:
            break

        p_num_1 = p_idx + 1
        page_rows = []

        if api_keys:
            try:
                pix = doc[p_idx].get_pixmap(dpi=120, colorspace=fitz.csGRAY)
                img = Image.frombytes("L", [pix.width, pix.height], pix.samples)
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=76)
                b64_single = base64.b64encode(buf.getvalue()).decode("utf-8")
                img.close()
                del img, pix
                fitz.TOOLS.store_shrink(100)

                key_idx = p_num_1 % len(api_keys)
                gem_rows, _ = extract_batch_with_gemini([b64_single], api_keys[key_idx])
                del b64_single
                if gem_rows:
                    engine_used = f"Gemini Vision AI ({len(api_keys)} Keys)"
                    page_rows = gem_rows
            except Exception:
                page_rows = []

        if not page_rows:
            try:
                page_rows = extract_single_page_streaming(doc[p_idx], p_num_1)
            except IndexError:
                break
            except Exception:
                page_rows = []

        save_page_checkpoint(file_sig, p_num_1, page_rows)
        already_done_count += 1
        processed_this_cycle += 1

        progress_bar.progress(min(1.0, already_done_count / total_span))
        current_df = load_checkpoint_df(file_sig)
        update_glass_status(
            f"[{engine_used}] Saved {len(current_df):,} electors (Page {p_num_1} of {current_doc_len})"
        )

        if processed_this_cycle % 4 == 0:
            gc.collect()

        if processed_this_cycle >= chunk_limit:
            break

    try:
        doc.close()
    except Exception:
        pass
    fitz.TOOLS.store_shrink(100)
    gc.collect()

    updated_done = get_completed_pages(file_sig)
    still_has_more = any(
        (idx + 1) not in updated_done
        for idx in range(start_idx, total_pages)
    )

    return load_checkpoint_df(file_sig), part_info, engine_used, round(time.time() - t_start, 1), still_has_more

# ==============================================================================
# MULTI-SHEET EXCEL GENERATOR (MASTER ROLL + VILLAGE SUMMARY + VILLAGE TABS)
# ==============================================================================
def sanitize_sheet_name(raw_name: str, used_names: set) -> str:
    """Creates a valid, unique <= 31-character Excel sheet tab name."""
    cleaned = re.sub(r'[\\\/\?\*\[\]\:]', ' ', str(raw_name)).strip()
    cleaned = re.sub(r'\s+', ' ', cleaned)
    if not cleaned:
        cleaned = "Other_Habitation"
    base = cleaned[:28]
    candidate = base
    counter = 2
    while candidate.lower() in used_names:
        suffix = f"_{counter}"
        candidate = f"{base[:31 - len(suffix)]}{suffix}"
        counter += 1
    used_names.add(candidate.lower())
    return candidate

def style_worksheet(ws, df_sheet: pd.DataFrame, header_hex: str = "AD1457"):
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

    header_fill = PatternFill(start_color=header_hex, end_color=header_hex, fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    cell_font = Font(name="Calibri", size=11, bold=False, color="1E293B")
    zebra_fill = PatternFill(start_color="FFF5F8", end_color="FFF5F8", fill_type="solid")
    thin_border = Border(
        left=Side(style="thin", color="E2E8F0"),
        right=Side(style="thin", color="E2E8F0"),
        top=Side(style="thin", color="E2E8F0"),
        bottom=Side(style="thin", color="E2E8F0")
    )

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    for col_idx, col_name in enumerate(df_sheet.columns, 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin_border

        max_len = max(
            df_sheet[col_name].astype(str).map(len).max() if not df_sheet.empty else 12,
            len(str(col_name))
        )
        ws.column_dimensions[cell.column_letter].width = min(max_len + 5, 46)

    ws.row_dimensions[1].height = 28

    for r_idx in range(2, len(df_sheet) + 2):
        ws.row_dimensions[r_idx].height = 22
        for c_idx in range(1, len(df_sheet.columns) + 1):
            c = ws.cell(row=r_idx, column=c_idx)
            c.font = cell_font
            c.border = thin_border
            c.alignment = Alignment(
                horizontal="center" if c_idx in [1, 8, 9] else "left",
                vertical="center"
            )
            if r_idx % 2 == 0:
                c.fill = zebra_fill

def build_multisheet_excel_bytes(df: pd.DataFrame, include_village_tabs: bool = True) -> bytes:
    output = io.BytesIO()
    used_tab_names = set()

    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        # Sheet 1: Master Electoral Roll
        df.to_excel(writer, index=False, sheet_name="Master_Roll")
        used_tab_names.add("master_roll")
        style_worksheet(writer.sheets["Master_Roll"], df, header_hex="AD1457")

        # Sheet 2: Village / Hamlet Summary Breakdown
        if "Village / Hamlet" in df.columns and not df.empty:
            summary_rows = []
            grouped = df.groupby("Village / Hamlet", dropna=False)
            for v_name, grp in grouped:
                male_cnt = int((grp["Male / Female / Third Gender"] == "Male").sum())
                female_cnt = int((grp["Male / Female / Third Gender"] == "Female").sum())
                other_cnt = int((grp["Male / Female / Third Gender"] == "Third Gender").sum())
                summary_rows.append({
                    "Village / Hamlet": v_name,
                    "Total Voters": len(grp),
                    "Male Voters": male_cnt,
                    "Female Voters": female_cnt,
                    "Third Gender": other_cnt,
                    "Sl.No. Range": f"{int(grp['Sl.No.'].min())} - {int(grp['Sl.No.'].max())}"
                })
            summary_df = pd.DataFrame(summary_rows).sort_values(by="Total Voters", ascending=False).reset_index(drop=True)
            summary_df.insert(0, "S.No.", range(1, len(summary_df) + 1))

            summary_df.to_excel(writer, index=False, sheet_name="Village_Summary")
            used_tab_names.add("village_summary")
            style_worksheet(writer.sheets["Village_Summary"], summary_df, header_hex="880E4F")

            # Individual Tabs per Village / Hamlet (sorted by voter count descending)
            if include_village_tabs:
                for v_name in summary_df["Village / Hamlet"].tolist():
                    v_df = df[df["Village / Hamlet"] == v_name].sort_values(by="Sl.No.").reset_index(drop=True)
                    tab_title = sanitize_sheet_name(v_name, used_tab_names)
                    v_df.to_excel(writer, index=False, sheet_name=tab_title)
                    style_worksheet(writer.sheets[tab_title], v_df, header_hex="C2185B")

    return output.getvalue()

def build_zip_bytes(excel_bytes: bytes, excel_filename: str) -> bytes:
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr(excel_filename, excel_bytes)
    return zip_buffer.getvalue()

# ==============================================================================
# MAIN APPLICATION UI
# ==============================================================================
st.markdown("""
<div class="header-banner">
    <div class="header-badge">🚗 Warangal – Khammam – Nalgonda Graduate MLC</div>
    <h2>⚡ Electoral Roll PDF to Village-Wise Clean English Excel Console</h2>
    <p>Extracts Page 2 to Last Page with automatic Village / Hamlet classification, spelling normalization, live mobilization filters, and multi-sheet Excel (.xlsx) / Compressed (.zip) export.</p>
</div>
""", unsafe_allow_html=True)

active_keys_count = len(get_api_keys())
with st.expander(f"⚙️ API Key Configuration ({active_keys_count} Keys Active from Secrets)"):
    k_in = st.text_input("Add Extra Gemini / Vertex API Key", type="password", value=st.session_state.get("custom_api_key", ""))
    if k_in:
        st.session_state["custom_api_key"] = k_in

if "part_meta" not in st.session_state:
    st.session_state.part_meta = {"Part No": "N/A", "Mandal": "N/A", "District": "N/A"}
if "last_engine" not in st.session_state:
    st.session_state.last_engine = ""
if "last_time" not in st.session_state:
    st.session_state.last_time = 0.0

uploaded_pdf = st.file_uploader(
    "📁 Attach Electoral Roll PDF File (Automatically Extracts, Normalizes Villages & Resumes)",
    type=["pdf"],
    key="electoral_roll_pdf_uploader"
)

if uploaded_pdf is not None:
    file_sig = f"{uploaded_pdf.name}_{uploaded_pdf.size}_{st.session_state.get('custom_api_key', '')}"
    done_pages_set = get_completed_pages(file_sig)

    if not os.path.exists(TEMP_PDF_PATH) or st.session_state.get("last_written_sig") != file_sig:
        uploaded_pdf.seek(0)
        with open(TEMP_PDF_PATH, "wb") as f_out:
            while True:
                chunk = uploaded_pdf.read(1024 * 1024)
                if not chunk:
                    break
                f_out.write(chunk)
        st.session_state["last_written_sig"] = file_sig

    with fitz.open(TEMP_PDF_PATH) as tmp_doc:
        total_pdf_pages = len(tmp_doc)

    start_idx = 1 if total_pdf_pages > 1 else 0
    total_span = max(1, total_pdf_pages - start_idx)
    has_pending_pages = any((idx + 1) not in done_pages_set for idx in range(start_idx, total_pdf_pages))

    if has_pending_pages:
        progress = st.progress(min(1.0, len(done_pages_set) / total_span))
        status_box = st.empty()
        df_res, meta_res, eng_used, elapsed_sec, still_more = run_resumable_extraction(
            uploaded_pdf, file_sig, progress, status_box
        )
        st.session_state.part_meta = meta_res
        st.session_state.last_engine = eng_used
        st.session_state.last_time = round(st.session_state.get("last_time", 0.0) + elapsed_sec, 1)
        if still_more:
            st.rerun()

    df_current = load_checkpoint_df(file_sig)
    if not df_current.empty:
        meta = st.session_state.part_meta
        dist_name = meta.get("District", "N/A")
        mandal_name = meta.get("Mandal", "N/A")
        part_no = meta.get("Part No", "N/A")

        # Apply Village/Hamlet Extraction + Canonical Spelling Normalization
        df_current = assign_normalized_villages(df_current, dist_name, mandal_name)

        m1, m2, m3, m4, m5 = st.columns(5)
        total_electors = len(df_current)
        male_count = len(df_current[df_current["Male / Female / Third Gender"] == "Male"])
        female_count = len(df_current[df_current["Male / Female / Third Gender"] == "Female"])
        unique_villages = df_current["Village / Hamlet"].nunique()

        m1.metric("Total Electors", f"{total_electors:,}")
        m2.metric("Male Voters", f"{male_count:,}")
        m3.metric("Female Voters", f"{female_count:,}")
        m4.metric("Villages / Hamlets", f"{unique_villages}")
        m5.metric("Part / Mandal", f"{part_no} • {mandal_name}")

        max_sl = int(df_current["Sl.No."].max())
        missing_sl = sorted(list(set(range(1, max_sl + 1)) - set(df_current["Sl.No."].astype(int).tolist())))
        if not missing_sl:
            st.success(f"✅ [{st.session_state.last_engine}] Completed in **{st.session_state.last_time}s** — All {total_electors:,} voters (Sl.No. 1 to {max_sl:,}) extracted & grouped across {unique_villages} Villages/Hamlets!")
        else:
            st.warning(f"⚠️ Extracted {total_electors:,} rows (Sl.No. 1 to {max_sl:,}). Missing Sl.No.: {missing_sl}")

        with st.expander("📊 Village / Hamlet & Constituency Voter Strength Breakdown", expanded=False):
            v_col1, v_col2 = st.columns(2)
            with v_col1:
                st.markdown("**Top Villages / Hamlets by Voter Count**")
                v_counts = df_current["Village / Hamlet"].value_counts().head(12)
                st.bar_chart(v_counts, color="#E61A8D")
            with v_col2:
                st.markdown("**Top Qualifications**")
                q_counts = df_current["Qualification"].replace("", pd.NA).dropna().value_counts().head(8)
                st.bar_chart(q_counts, color="#AD1457")

        st.divider()

        # ======================================================================
        # MULTI-DIMENSIONAL MOBILIZATION FILTER CONTROLS
        # ======================================================================
        st.markdown("### 🎯 Village / Hamlet & Mobilization Filter Controls")
        f_col1, f_col2, f_col3 = st.columns([1.4, 1.0, 1.4])

        village_counts_map = df_current["Village / Hamlet"].value_counts().to_dict()
        village_options = ["All Villages / Hamlets"] + [
            f"{v} ({cnt} voters)" for v, cnt in village_counts_map.items()
        ]
        with f_col1:
            selected_village_label = st.selectbox(
                "🏘️ Filter by Village / Hamlet / Thanda:",
                village_options
            )

        with f_col2:
            gender_filter = st.selectbox(
                "👤 Filter by Gender:",
                ["All", "Male", "Female", "Third Gender"]
            )

        with f_col3:
            search_query = st.text_input(
                "🔍 Search Name, Surname, Occupation, or EPIC:",
                placeholder="e.g. Bhukya, Teacher, SLP0993386..."
            )

        view_df = df_current.copy()
        selected_village_clean = "All"
        if selected_village_label != "All Villages / Hamlets":
            selected_village_clean = selected_village_label.rsplit(" (", 1)[0]
            view_df = view_df[view_df["Village / Hamlet"] == selected_village_clean]

        if gender_filter != "All":
            view_df = view_df[view_df["Male / Female / Third Gender"] == gender_filter]

        if search_query.strip():
            q = search_query.strip().lower()
            mask = view_df.apply(lambda r: r.astype(str).str.lower().str.contains(q, regex=False).any(), axis=1)
            view_df = view_df[mask]

        st.markdown(f"### ✏️ Editable Electoral Roll Sheet — Showing **{len(view_df):,}** Voters (Click any cell to edit Village/Hamlet or Voter Details)")
        edited_df = st.data_editor(
            view_df,
            use_container_width=True,
            height=540,
            num_rows="dynamic",
            column_config={
                "Sl.No.": st.column_config.NumberColumn("Sl.No.", format="%d", step=1),
                "Village / Hamlet": st.column_config.TextColumn("Village / Hamlet", help="Edit to reassign voter's village or hamlet")
            },
            key="editable_elector_sheet"
        )

        st.divider()

        # ======================================================================
        # MULTI-SHEET EXCEL & FILTERED EXPORT CONTROLS
        # ======================================================================
        st.markdown("### 📥 Export Village-Wise Multi-Sheet Excel & Shareable ZIP")
        include_tabs = st.checkbox(
            "📑 Create Separate Excel Sheet Tabs for Each Village / Hamlet (Recommended for Mandal & Village Coordinators)",
            value=True
        )

        base_name = uploaded_pdf.name.rsplit(".", 1)[0] if uploaded_pdf else f"Electoral_Roll_Part_{part_no}"
        if selected_village_clean != "All":
            safe_v_tag = re.sub(r'[^A-Za-z0-9]+', '_', selected_village_clean).strip('_')
            base_name = f"{base_name}_{safe_v_tag}"

        timestamp_tag = datetime.now().strftime("%Y%m%d_%H%M")
        excel_filename = f"{base_name}_VillageWise_{timestamp_tag}.xlsx"
        zip_filename = f"{base_name}_Compressed_{timestamp_tag}.zip"

        excel_data = build_multisheet_excel_bytes(edited_df, include_village_tabs=include_tabs)
        zip_data = build_zip_bytes(excel_data, excel_filename)

        dl_col1, dl_col2, dl_col3 = st.columns([1.3, 1.2, 1])
        with dl_col1:
            st.download_button(
                label=f"📗 Download Multi-Sheet Excel (.xlsx) — {len(edited_df):,} Rows",
                data=excel_data,
                file_name=excel_filename,
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True
            )
        with dl_col2:
            st.download_button(
                label=f"🗜️ Download Compressed File (.zip) — Fast Share",
                data=zip_data,
                file_name=zip_filename,
                mime="application/zip",
                use_container_width=True
            )
        with dl_col3:
            if st.button("🔄 Re-Extract From Page 2", use_container_width=True):
                clear_checkpoint_for_file(file_sig)
                st.session_state.last_time = 0.0
                st.rerun()
    else:
        st.warning("⚠️ No elector rows could be detected in this PDF.")
