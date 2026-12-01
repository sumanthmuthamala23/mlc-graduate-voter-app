import streamlit as st
import fitz  # PyMuPDF
import cv2
import pytesseract
from PIL import Image, ImageEnhance, ImageOps, ImageDraw
import pandas as pd
import numpy as np
import re
import os
import io
import json
import time
import base64
import zipfile
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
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

# ==============================================================================
# PERSISTENT BRIGHT BACKGROUND + ANIMATED CRYSTAL-GLASS & VISUAL MODULATIONS
# ==============================================================================
def inject_animated_theme():
    bg_file = None
    for candidate in [
        "MLC Graduates console background.png",
        "MLC Graduates console background.jpg",
        "1984448.png",
        "background.png"
    ]:
        if os.path.exists(candidate):
            bg_file = candidate
            break

    if bg_file:
        with open(bg_file, "rb") as f:
            b64_bg = base64.b64encode(f.read()).decode("utf-8")
        ext = "jpeg" if bg_file.lower().endswith((".jpg", ".jpeg")) else "png"
        bg_css = f"""
            background-image: url("data:image/{ext};base64,{b64_bg}") !important;
            background-size: cover !important;
            background-position: center center !important;
            background-repeat: no-repeat !important;
            background-attachment: fixed !important;
        """
    else:
        bg_css = """
            background: linear-gradient(135deg, #FFF0F6 0%, #FCE4EC 50%, #F8BBD0 100%) !important;
        """

    st.markdown(f"""
    <style>
        /* 1. LOCKED FULL-SCREEN BACKGROUND (100% BRIGHT EVEN DURING PROCESSING) */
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

        /* Centered Workspace Leaving Left & Right Portraits Completely Visible */
        .main .block-container,
        [data-testid="stMainBlockContainer"] {{
            max-width: 900px !important;
            padding-top: 2.0rem !important;
            padding-bottom: 5.5rem !important;
            position: relative !important;
            z-index: 10 !important;
        }}

        /* 2. KEYFRAME ANIMATIONS */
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
            left: 31%;
            font-size: 22px;
            pointer-events: none;
            z-index: 5;
            animation: floatOrb 3.8s ease-in-out infinite;
        }}
        .floating-sparkle-right {{
            position: fixed;
            top: 26%;
            right: 33%;
            font-size: 22px;
            pointer-events: none;
            z-index: 5;
            animation: floatOrb 4.4s ease-in-out infinite 1.2s;
        }}

        /* 3. HEADER BANNER WITH GOLD & MAGENTA GLOW */
        .header-banner {{
            background: linear-gradient(135deg, rgba(255, 255, 255, 0.92) 0%, rgba(255, 240, 247, 0.90) 100%) !important;
            backdrop-filter: blur(14px) !important;
            -webkit-backdrop-filter: blur(14px) !important;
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

        /* 4. BRIGHTENED UPLOADER & EXPANDER */
        [data-testid="stFileUploader"], [data-testid="stExpander"] {{
            background: rgba(255, 255, 255, 0.92) !important;
            backdrop-filter: blur(12px) !important;
            border: 2px dashed #E61A8D !important;
            border-radius: 16px !important;
            padding: 12px 16px !important;
            box-shadow: 0 6px 22px rgba(230, 26, 141, 0.16) !important;
            margin-bottom: 14px !important;
            transition: transform 0.25s ease, border-color 0.25s ease;
        }}
        [data-testid="stFileUploader"]:hover {{
            border-color: #F59E0B !important;
            transform: translateY(-2px);
        }}

        /* 5. LIGHTNING-SPEED LIVE PROCESSING CARD */
        .processing-glass-box {{
            background: linear-gradient(135deg, rgba(255, 255, 255, 0.95) 0%, rgba(255, 240, 248, 0.94) 100%) !important;
            backdrop-filter: blur(14px) !important;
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

        /* 6. ANIMATED METRIC CARDS */
        div[data-testid="stMetric"] {{
            background: rgba(255, 255, 255, 0.92) !important;
            backdrop-filter: blur(12px) !important;
            border: 1.5px solid #F59E0B !important;
            border-left: 5px solid #E61A8D !important;
            border-radius: 14px;
            padding: 14px 16px;
            box-shadow: 0 6px 18px rgba(230, 26, 141, 0.14);
            transition: transform 0.25s ease, box-shadow 0.25s ease;
        }}
        div[data-testid="stMetric"]:hover {{
            transform: translateY(-3px) scale(1.02);
            box-shadow: 0 10px 26px rgba(230, 26, 141, 0.28);
        }}
        div[data-testid="stMetricLabel"] p {{
            color: #475569 !important;
            font-weight: 800 !important;
        }}
        div[data-testid="stMetricValue"] {{
            color: #C2185B !important;
            font-weight: 900 !important;
        }}

        /* 7. BRIGHT TABLE & INPUT CONTROLS */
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

        /* 8. SHIMMERING ACTION & DOWNLOAD BUTTONS */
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
            transition: all 0.25s ease !important;
        }}
        div.stButton > button:hover, div.stDownloadButton > button:hover {{
            background-position: right center !important;
            transform: translateY(-2px);
            box-shadow: 0 10px 28px rgba(230, 26, 141, 0.55) !important;
        }}

        /* 9. BOLD HIGHLIGHTED FOOTER (ALWAYS VISIBLE EVEN DURING PROCESSING) */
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

TARGET_COLUMNS = [
    "Sl.No.",
    "Name of Elector",
    "Name of Father / Mother / Husband",
    "Address",
    "Qualification",
    "Occupation",
    "Date of Birth",
    "Male / Female / Third Gender",
    "EPIC Number of AC (if any)"
]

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
# EXACT PDF ADDRESS PURIFICATION & ENGLISH SANITIZATION
# ==============================================================================
def purify_pdf_address(raw_text: str) -> str:
    """Preserves exact English address as printed in the PDF while removing Telugu script."""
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
            if not tok_clean or tok_clean in ['|', ']', '[', '{', '}', '~', '`', '---', '===', '___']:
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
        if l.strip() and not set(l.strip()) <= {'-', '=', '_', '|', '.'}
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
        "Address": addr,
        "Qualification": qual,
        "Occupation": occ,
        "Date of Birth": dob,
        "Male / Female / Third Gender": gen_clean,
        "EPIC Number of AC (if any)": epic
    }

# ==============================================================================
# ENGINE 1: PARALLEL MULTI-KEY GEMINI VISION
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
                    time.sleep(0.8)
                    continue
                else:
                    last_err = f"HTTP {res.status_code}"
            except Exception as e:
                last_err = str(e)
                continue

    return [], last_err

# ==============================================================================
# ENGINE 2: SINGLE-PASS BAR-SEPARATED COMPOSITE PAGE OCR (ZERO REGEX MISSES!)
# ==============================================================================
def detect_outer_table_box(gray_np: np.ndarray):
    h, w = gray_np.shape
    _, thresh = cv2.threshold(gray_np, 170, 255, cv2.THRESH_BINARY_INV)

    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(50, w // 8), 1))
    h_mask = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, h_kernel, iterations=1)
    h_rows = np.where(h_mask.sum(axis=1) > (w * 255 * 0.50))[0]

    v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(50, h // 8)))
    v_mask = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, v_kernel, iterations=1)
    v_cols = np.where(v_mask.sum(axis=0) > (h * 255 * 0.40))[0]

    y_top = int(h_rows[0]) if len(h_rows) > 0 else int(0.055 * h)
    y_bot = int(h_rows[-1]) if len(h_rows) > 0 else int(0.885 * h)
    x_left = int(v_cols[0]) if len(v_cols) > 0 else int(0.025 * w)
    x_right = int(v_cols[-1]) if len(v_cols) > 0 else int(0.974 * w)

    if (y_bot - y_top) < int(0.65 * h):
        y_top, y_bot = int(0.055 * h), int(0.885 * h)
    if (x_right - x_left) < int(0.85 * w):
        x_left, x_right = int(0.025 * w), int(0.974 * w)

    return x_left, y_top, x_right, y_bot

def extract_single_page_composite_ocr(page_png_bytes: bytes, page_num_1indexed: int) -> list:
    """Packs all 36 field crops of a page separated by solid black divider bars so Tesseract reads the whole page in 1 fast pass."""
    pil_img = Image.open(io.BytesIO(page_png_bytes)).convert("L")
    gray_np = np.array(pil_img)

    x_left, y_top, x_right, y_bot = detect_outer_table_box(gray_np)
    tw = x_right - x_left
    th = y_bot - y_top

    col_rel = [0.000, 0.043, 0.174, 0.295, 0.483, 0.581, 0.673, 0.754, 0.820, 0.925]
    x_cols = [x_left + int(r * tw) for r in col_rel]

    body_top = y_top + int(0.172 * th)
    row_h = (y_bot - body_top) / 4.0

    # 9 fields per row x 4 rows = 36 slots in exact fixed order
    slot_specs = []
    for r_i in range(4):
        ry1 = int(body_top + r_i * row_h) + 4
        ry2 = int(body_top + (r_i + 1) * row_h) - 4
        rh = ry2 - ry1
        if rh <= 10:
            continue

        def box_for(c_idx, y0_f, y1_f):
            return (
                x_cols[c_idx] + 5,
                ry1 + int(rh * y0_f),
                x_cols[c_idx + 1] - 5,
                ry1 + int(rh * y1_f)
            )

        slot_specs.extend([
            (r_i, "NM", box_for(1, 0.00, 0.42)),
            (r_i, "RN", box_for(2, 0.00, 0.42)),
            (r_i, "RT", box_for(2, 0.76, 0.98)),
            (r_i, "AD", box_for(3, 0.00, 0.44)),
            (r_i, "QL", box_for(4, 0.00, 0.46)),
            (r_i, "OC", box_for(5, 0.00, 0.46)),
            (r_i, "DB", box_for(6, 0.00, 0.46)),
            (r_i, "GN", box_for(7, 0.00, 0.46)),
            (r_i, "EP", box_for(8, 0.00, 0.62)),
        ])

    if not slot_specs:
        return []

    strip_w = 500
    slot_h = 54
    sep_h = 10
    total_h = len(slot_specs) * (slot_h + sep_h)

    composite = Image.new("L", (strip_w, total_h), 255)
    draw = ImageDraw.Draw(composite)

    for idx, (r_i, f_code, box) in enumerate(slot_specs):
        y_pos = idx * (slot_h + sep_h)
        crop = pil_img.crop(box)
        cw, ch = crop.size
        if cw > 2 and ch > 2:
            scale = min((strip_w - 24) / cw, (slot_h - 8) / ch)
            nw, nh = max(1, int(cw * scale)), max(1, int(ch * scale))
            resized = ImageEnhance.Contrast(crop.resize((nw, nh), Image.Resampling.BILINEAR)).enhance(2.2)
            composite.paste(resized, (12, y_pos + (slot_h - nh) // 2))
        # Draw solid black divider bar that Tesseract reads as '=====' or '-----'
        draw.rectangle([10, y_pos + slot_h + 2, strip_w - 10, y_pos + slot_h + 7], fill=0)

    # Single Tesseract call per page!
    raw_ocr = pytesseract.image_to_string(composite, lang="eng", config="--psm 6")

    # Split blocks at horizontal divider lines (--- / === / ___)
    blocks = []
    cur_lines = []
    for line in raw_ocr.split("\n"):
        s = line.strip()
        if not s:
            continue
        if len(s) >= 4 and len(set(s)) <= 2 and any(ch in s for ch in ['-', '=', '_', '~']):
            blocks.append(" ".join(cur_lines))
            cur_lines = []
        else:
            cur_lines.append(s)
    if cur_lines:
        blocks.append(" ".join(cur_lines))

    # Map blocks back to row fields
    row_data = {0: {}, 1: {}, 2: {}, 3: {}}
    for idx, (r_i, f_code, _) in enumerate(slot_specs):
        if idx < len(blocks):
            row_data[r_i][f_code] = blocks[idx]

    records = []
    for r_i in range(4):
        expected_sl = (page_num_1indexed - 2) * 4 + (r_i + 1)
        f_map = row_data.get(r_i, {})
        nm = f_map.get("NM", "")
        if not filter_pure_english_name(nm):
            continue

        raw_rec = {
            "Sl.No.": expected_sl,
            "Name of Elector": nm,
            "Name of Father / Mother / Husband": f"{f_map.get('RN', '')}\n{f_map.get('RT', '')}",
            "Address": f_map.get("AD", ""),
            "Qualification": f_map.get("QL", ""),
            "Occupation": f_map.get("OC", ""),
            "Date of Birth": f_map.get("DB", ""),
            "Male / Female / Third Gender": f_map.get("GN", ""),
            "EPIC Number of AC (if any)": f_map.get("EP", "")
        }
        s_rec = sanitize_record(raw_rec, forced_sl=expected_sl)
        if s_rec:
            records.append(s_rec)

    return records

# ==============================================================================
# MASTER EXTRACTION ORCHESTRATOR
# ==============================================================================
def process_pdf_to_clean_records(pdf_bytes: bytes, progress_bar, status_placeholder):
    t_start = time.time()
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    total_pages = len(doc)

    part_info = {"Part No": "N/A", "Mandal": "N/A", "District": "N/A"}
    if total_pages > 0:
        p1_text = doc[0].get_text() or ""
        if len(p1_text.strip()) < 30:
            pix1 = doc[0].get_pixmap(dpi=120)
            p1_text = pytesseract.image_to_string(Image.open(io.BytesIO(pix1.tobytes("png"))), lang="eng")

        part_m = re.search(r'Part\s*No\.?\s*[:\-]?\s*(\d+)', p1_text, re.IGNORECASE)
        if part_m:
            part_info["Part No"] = part_m.group(1)
        mandal_m = re.search(r'Mandal\(s\)\s*[:\-]?\s*([A-Za-z\s]+)', p1_text, re.IGNORECASE)
        if mandal_m:
            part_info["Mandal"] = mandal_m.group(1).strip().split('\n')[0]
        dist_m = re.search(r'District\s*[:\-]?\s*([A-Za-z\s]+)', p1_text, re.IGNORECASE)
        if dist_m:
            part_info["District"] = dist_m.group(1).strip().split('\n')[0]

    start_idx = 1 if total_pages > 1 else 0
    target_indices = list(range(start_idx, total_pages))

    api_keys = get_api_keys()
    records_by_sl = {}
    engine_used = "Lightning Bar-Segmented Engine"

    def update_glass_status(msg: str):
        elapsed = time.time() - t_start
        status_placeholder.markdown(f"""
        <div class="processing-glass-box">
            <div class="pulse-orb"></div>
            <div class="processing-text">{msg} &nbsp;•&nbsp; ⏱️ {elapsed:.1f}s</div>
        </div>
        """, unsafe_allow_html=True)

    # Step A: Attempt Fast Parallel Multi-Key Gemini Vision
    if api_keys:
        batch_size = 6
        batches = []
        for b_i, i in enumerate(range(0, len(target_indices), batch_size)):
            b_idxs = target_indices[i : i + batch_size]
            b64_list = []
            for p_idx in b_idxs:
                pix = doc[p_idx].get_pixmap(dpi=140, colorspace=fitz.csGRAY)
                img = Image.open(io.BytesIO(pix.tobytes("png")))
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=78)
                b64_list.append(base64.b64encode(buf.getvalue()).decode("utf-8"))
            assigned_key = api_keys[b_i % len(api_keys)]
            batches.append((b64_list, assigned_key))

        first_rows, _ = extract_batch_with_gemini(batches[0][0], batches[0][1])
        if first_rows:
            engine_used = f"Parallel Gemini Vision ({len(api_keys)} Keys)"
            for r in first_rows:
                records_by_sl[r["Sl.No."]] = r
            progress_bar.progress(1 / max(1, len(batches)))
            update_glass_status(f"[{engine_used}] Extracted {len(records_by_sl):,} records (1/{len(batches)} batches)")

            if len(batches) > 1:
                with ThreadPoolExecutor(max_workers=min(5, len(api_keys))) as ex:
                    futures = [ex.submit(extract_batch_with_gemini, b[0], b[1]) for b in batches[1:]]
                    for idx_f, fut in enumerate(as_completed(futures), start=2):
                        b_rows, _ = fut.result()
                        for r in b_rows:
                            records_by_sl[r["Sl.No."]] = r
                        progress_bar.progress(idx_f / len(batches))
                        update_glass_status(
                            f"[{engine_used}] Extracted {len(records_by_sl):,} records ({idx_f}/{len(batches)} batches)"
                        )

    # Step B: Lightning Composite OCR Sweep for all remaining pages
    missing_page_tasks = []
    for p_idx in target_indices:
        p_num_1 = p_idx + 1
        needed_sls = [(p_num_1 - 2) * 4 + (r_i + 1) for r_i in range(4)]
        if any(sl not in records_by_sl for sl in needed_sls):
            pix = doc[p_idx].get_pixmap(dpi=175, colorspace=fitz.csGRAY)
            missing_page_tasks.append((pix.tobytes("png"), p_num_1))

    doc.close()

    if missing_page_tasks:
        total_tasks = len(missing_page_tasks)
        done_tasks = 0
        with ThreadPoolExecutor(max_workers=2) as pool:
            future_map = {
                pool.submit(extract_single_page_composite_ocr, png_b, p_n): p_n
                for (png_b, p_n) in missing_page_tasks
            }
            for fut in as_completed(future_map):
                page_rows = fut.result()
                for r in page_rows:
                    if r["Sl.No."] not in records_by_sl:
                        records_by_sl[r["Sl.No."]] = r
                done_tasks += 1
                if done_tasks % 4 == 0 or done_tasks == total_tasks:
                    progress_bar.progress(done_tasks / total_tasks)
                    update_glass_status(
                        f"[{engine_used}] Fast Extraction: {len(records_by_sl):,} electors ready ({done_tasks}/{total_tasks} pages)"
                    )

    progress_bar.empty()
    status_placeholder.empty()

    df = pd.DataFrame(list(records_by_sl.values()), columns=TARGET_COLUMNS)
    if not df.empty:
        df["Sl.No."] = df["Sl.No."].astype(int)
        df = df.sort_values(by="Sl.No.", ascending=True).reset_index(drop=True)
    return df, part_info, engine_used, round(time.time() - t_start, 1)

# ==============================================================================
# FORMATTED EXCEL & COMPRESSED ZIP BUILDERS
# ==============================================================================
def build_excel_bytes(df: pd.DataFrame) -> bytes:
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Electoral_Roll")
        ws = writer.sheets["Electoral_Roll"]

        header_fill = PatternFill(start_color="AD1457", end_color="AD1457", fill_type="solid")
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

        for col_idx, col_name in enumerate(df.columns, 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = thin_border

            max_len = max(
                df[col_name].astype(str).map(len).max() if not df.empty else 12,
                len(str(col_name))
            )
            col_letter = cell.column_letter
            ws.column_dimensions[col_letter].width = min(max_len + 5, 48)

        ws.row_dimensions[1].height = 28

        for r_idx in range(2, len(df) + 2):
            ws.row_dimensions[r_idx].height = 22
            for c_idx in range(1, len(df.columns) + 1):
                c = ws.cell(row=r_idx, column=c_idx)
                c.font = cell_font
                c.border = thin_border
                c.alignment = Alignment(
                    horizontal="center" if c_idx in [1, 7, 8] else "left",
                    vertical="center"
                )
                if r_idx % 2 == 0:
                    c.fill = zebra_fill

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
    <h2>⚡ Electoral Roll PDF to Clean English Excel Console</h2>
    <p>Lightning-speed extraction from Page 2 to Last Page into 9 clean English columns (Sl.No. through EPIC Number), with purified PDF addresses, live editing, and Excel (.xlsx) / Compressed (.zip) export.</p>
</div>
""", unsafe_allow_html=True)

active_keys_count = len(get_api_keys())
with st.expander(f"⚙️ API Key Configuration ({active_keys_count} Keys Active from Secrets)"):
    k_in = st.text_input("Add Extra Gemini / Vertex API Key", type="password", value=st.session_state.get("custom_api_key", ""))
    if k_in:
        st.session_state["custom_api_key"] = k_in

if "elector_df" not in st.session_state:
    st.session_state.elector_df = None
if "part_meta" not in st.session_state:
    st.session_state.part_meta = {}
if "processed_sig" not in st.session_state:
    st.session_state.processed_sig = ""
if "last_engine" not in st.session_state:
    st.session_state.last_engine = ""
if "last_time" not in st.session_state:
    st.session_state.last_time = 0.0

uploaded_pdf = st.file_uploader(
    "📁 Attach Electoral Roll PDF File (Automatically Extracts Page 2 to Last Page)",
    type=["pdf"],
    key="electoral_roll_pdf_uploader"
)

if uploaded_pdf is not None:
    sig = f"{uploaded_pdf.name}_{uploaded_pdf.size}_{st.session_state.get('custom_api_key', '')}"
    if st.session_state.processed_sig != sig:
        progress = st.progress(0)
        status_box = st.empty()
        df_res, meta_res, eng_used, elapsed_sec = process_pdf_to_clean_records(uploaded_pdf.getvalue(), progress, status_box)
        st.session_state.elector_df = df_res
        st.session_state.part_meta = meta_res
        st.session_state.last_engine = eng_used
        st.session_state.last_time = elapsed_sec
        st.session_state.processed_sig = sig
        st.rerun()

if st.session_state.elector_df is not None and not st.session_state.elector_df.empty:
    df_current = st.session_state.elector_df
    meta = st.session_state.part_meta

    m1, m2, m3, m4, m5 = st.columns(5)
    total_electors = len(df_current)
    male_count = len(df_current[df_current["Male / Female / Third Gender"] == "Male"])
    female_count = len(df_current[df_current["Male / Female / Third Gender"] == "Female"])
    part_no = meta.get("Part No", "N/A")
    mandal_name = meta.get("Mandal", "N/A")

    m1.metric("Extracted Electors", f"{total_electors:,}")
    m2.metric("Male Voters", f"{male_count:,}")
    m3.metric("Female Voters", f"{female_count:,}")
    m4.metric("Part Number", f"{part_no}")
    m5.metric("Mandal", f"{mandal_name}")

    max_sl = int(df_current["Sl.No."].max())
    missing_sl = sorted(list(set(range(1, max_sl + 1)) - set(df_current["Sl.No."].astype(int).tolist())))
    if not missing_sl:
        st.success(f"✅ [{st.session_state.last_engine}] Completed in **{st.session_state.last_time}s** — 100% Exact Match: All {total_electors:,} voters (Sl.No. 1 to {max_sl:,}) extracted in sequence!")
    else:
        st.warning(f"⚠️ Completed in **{st.session_state.last_time}s** — Extracted {total_electors:,} rows (Sl.No. 1 to {max_sl:,}). Missing Sl.No.: {missing_sl}")

    with st.expander("📊 Live Constituency Visual Analytics (Gender & Qualification Breakdown)", expanded=False):
        v_col1, v_col2 = st.columns(2)
        with v_col1:
            st.markdown("**Gender Distribution**")
            g_counts = df_current["Male / Female / Third Gender"].value_counts()
            st.bar_chart(g_counts, color="#E61A8D")
        with v_col2:
            st.markdown("**Top Qualifications**")
            q_counts = df_current["Qualification"].replace("", pd.NA).dropna().value_counts().head(8)
            st.bar_chart(q_counts, color="#AD1457")

    st.divider()

    f_col1, f_col2 = st.columns([2, 1])
    with f_col1:
        search_query = st.text_input(
            "🔍 Search Elector Name, Relation, Address, or EPIC Number:",
            placeholder="Type name, EPIC (e.g. SLP0993386), or village..."
        )
    with f_col2:
        gender_filter = st.selectbox(
            "Filter by Gender:",
            ["All", "Male", "Female", "Third Gender"]
        )

    view_df = df_current.copy()
    if gender_filter != "All":
        view_df = view_df[view_df["Male / Female / Third Gender"] == gender_filter]
    if search_query.strip():
        q = search_query.strip().lower()
        mask = view_df.apply(lambda r: r.astype(str).str.lower().str.contains(q, regex=False).any(), axis=1)
        view_df = view_df[mask]

    st.markdown("### ✏️ Editable Electoral Roll Sheet (Click any cell to edit, add, or delete rows)")
    edited_df = st.data_editor(
        view_df,
        use_container_width=True,
        height=540,
        num_rows="dynamic",
        column_config={
            "Sl.No.": st.column_config.NumberColumn("Sl.No.", format="%d", step=1)
        },
        key="editable_elector_sheet"
    )

    if not search_query.strip() and gender_filter == "All":
        st.session_state.elector_df = edited_df

    st.divider()

    st.markdown("### 📥 Export & Download Options")
    base_name = uploaded_pdf.name.rsplit(".", 1)[0] if uploaded_pdf else f"Electoral_Roll_Part_{part_no}"
    timestamp_tag = datetime.now().strftime("%Y%m%d_%H%M")
    excel_filename = f"{base_name}_Clean_English_{timestamp_tag}.xlsx"
    zip_filename = f"{base_name}_Compressed_{timestamp_tag}.zip"

    excel_data = build_excel_bytes(edited_df)
    zip_data = build_zip_bytes(excel_data, excel_filename)

    dl_col1, dl_col2, dl_col3 = st.columns([1.2, 1.2, 1])
    with dl_col1:
        st.download_button(
            label=f"📗 Download Clean Excel (.xlsx) — {len(edited_df):,} Rows",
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
        if st.button("🔄 Clear & Upload New PDF", use_container_width=True):
            st.session_state.elector_df = None
            st.session_state.processed_sig = ""
            st.rerun()

elif st.session_state.elector_df is not None and st.session_state.elector_df.empty:
    st.warning("⚠️ No elector rows could be detected in this PDF.")
