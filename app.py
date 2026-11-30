import streamlit as st
import fitz  # PyMuPDF
import cv2
import pytesseract
from PIL import Image, ImageEnhance, ImageOps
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
from concurrent.futures import ThreadPoolExecutor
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
# PERSISTENT BRIGHT BACKGROUND + ANIMATED CRYSTAL-GLASS DESIGN SYSTEM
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
        /* 1. LOCKED BRIGHT FULL-SCREEN BACKGROUND (NEVER DIMS DURING PROCESSING) */
        html, body, .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {{
            {bg_css}
            filter: brightness(1.03) saturate(1.05);
        }}

        /* Prevent Streamlit from dimming/greying out the screen while processing */
        [data-testid="stAppViewBlockContainer"],
        .main,
        div[data-stale="true"],
        [data-stale="true"] {{
            opacity: 1 !important;
            filter: none !important;
            transition: none !important;
        }}

        /* Hide default Streamlit top status bar dimmers & make header transparent */
        header[data-testid="stHeader"] {{
            background: transparent !important;
        }}
        [data-testid="stStatusWidget"] {{
            background: rgba(255, 255, 255, 0.90) !important;
            border: 1.5px solid #E61A8D !important;
            border-radius: 20px !important;
            padding: 4px 12px !important;
            box-shadow: 0 4px 14px rgba(230, 26, 141, 0.25) !important;
        }}

        /* Centered Workspace Leaving Left & Right Portraits 100% Visible */
        .main .block-container {{
            max-width: 920px;
            padding-top: 2.2rem;
            padding-bottom: 3.5rem;
            position: relative;
            z-index: 2;
        }}

        /* 2. KEYFRAME ANIMATIONS */
        @keyframes fadeSlideUp {{
            0% {{ opacity: 0; transform: translateY(18px); }}
            100% {{ opacity: 1; transform: translateY(0); }}
        }}

        @keyframes goldBorderGlow {{
            0% {{ box-shadow: 0 8px 26px rgba(230, 26, 141, 0.22), 0 0 0 1px rgba(255, 215, 0, 0.4); }}
            50% {{ box-shadow: 0 12px 34px rgba(230, 26, 141, 0.42), 0 0 14px rgba(255, 193, 7, 0.75); }}
            100% {{ box-shadow: 0 8px 26px rgba(230, 26, 141, 0.22), 0 0 0 1px rgba(255, 215, 0, 0.4); }}
        }}

        @keyframes shimmerSweep {{
            0% {{ background-position: -200% center; }}
            100% {{ background-position: 200% center; }}
        }}

        @keyframes radarPulse {{
            0% {{ transform: scale(0.95); box-shadow: 0 0 0 0 rgba(230, 26, 141, 0.7); }}
            70% {{ transform: scale(1.05); box-shadow: 0 0 0 14px rgba(230, 26, 141, 0); }}
            100% {{ transform: scale(0.95); box-shadow: 0 0 0 0 rgba(230, 26, 141, 0); }}
        }}

        @keyframes floatSparkle {{
            0%, 100% {{ transform: translateY(0px) rotate(0deg); opacity: 0.75; }}
            50% {{ transform: translateY(-16px) rotate(180deg); opacity: 1; }}
        }}

        /* Floating Decorative Sparkles */
        .bg-sparkle-1, .bg-sparkle-2, .bg-sparkle-3 {{
            position: fixed;
            pointer-events: none;
            z-index: 1;
            font-size: 20px;
            animation: floatSparkle 4.5s ease-in-out infinite;
        }}
        .bg-sparkle-1 {{ top: 14%; left: 32%; animation-delay: 0s; }}
        .bg-sparkle-2 {{ top: 28%; right: 34%; animation-delay: 1.5s; }}
        .bg-sparkle-3 {{ bottom: 18%; left: 36%; animation-delay: 2.8s; }}

        /* 3. BRIGHT CRYSTAL-GLASS HEADER BANNER */
        .header-banner {{
            background: linear-gradient(135deg, rgba(255, 255, 255, 0.88) 0%, rgba(255, 240, 247, 0.86) 100%) !important;
            backdrop-filter: blur(12px) !important;
            -webkit-backdrop-filter: blur(12px) !important;
            border: 2px solid #F59E0B !important;
            border-left: 8px solid #E61A8D !important;
            border-radius: 18px;
            padding: 20px 26px;
            margin-bottom: 18px;
            animation: fadeSlideUp 0.6s ease-out, goldBorderGlow 3.5s infinite ease-in-out;
        }}
        .header-badge {{
            display: inline-block;
            background: linear-gradient(90deg, #E61A8D, #AD1457, #E61A8D);
            background-size: 200% auto;
            color: #FFFFFF;
            font-size: 11.5px;
            font-weight: 800;
            letter-spacing: 0.8px;
            padding: 4px 12px;
            border-radius: 20px;
            border: 1px solid #FDE047;
            margin-bottom: 8px;
            text-transform: uppercase;
            animation: shimmerSweep 3s linear infinite;
        }}
        .header-banner h2 {{
            margin: 0;
            background: linear-gradient(90deg, #880E4F 0%, #E61A8D 50%, #AD1457 100%);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            font-weight: 900;
            font-size: 23px;
        }}
        .header-banner p {{
            margin: 6px 0 0 0;
            color: #1E293B !important;
            font-size: 13.5px;
            font-weight: 600;
        }}

        /* 4. BRIGHTENED GLASS UPLOADER & EXPANDER */
        [data-testid="stFileUploader"], [data-testid="stExpander"] {{
            background: rgba(255, 255, 255, 0.86) !important;
            backdrop-filter: blur(12px) !important;
            border: 2px dashed #E61A8D !important;
            border-radius: 16px !important;
            padding: 12px 16px !important;
            box-shadow: 0 6px 20px rgba(230, 26, 141, 0.14) !important;
            animation: fadeSlideUp 0.7s ease-out;
            transition: transform 0.25s ease, border-color 0.25s ease;
        }}
        [data-testid="stFileUploader"]:hover {{
            border-color: #F59E0B !important;
            transform: translateY(-2px);
        }}

        /* 5. ANIMATED LIVE PROCESSING CARD (BACKGROUND REMAINS BRIGHT BEHIND IT) */
        .processing-glass-box {{
            background: linear-gradient(135deg, rgba(255, 255, 255, 0.92) 0%, rgba(255, 245, 250, 0.90) 100%) !important;
            backdrop-filter: blur(14px) !important;
            border: 2px solid #E61A8D !important;
            border-radius: 16px;
            padding: 16px 22px;
            margin: 14px 0;
            display: flex;
            align-items: center;
            gap: 14px;
            box-shadow: 0 10px 30px rgba(230, 26, 141, 0.24);
            animation: fadeSlideUp 0.4s ease-out;
        }}
        .pulse-orb {{
            width: 18px;
            height: 18px;
            border-radius: 50%;
            background: #E61A8D;
            flex-shrink: 0;
            animation: radarPulse 1.4s infinite;
        }}
        .processing-text {{
            color: #880E4F !important;
            font-weight: 800;
            font-size: 14.5px;
        }}

        /* 6. ANIMATED METRIC CARDS */
        div[data-testid="stMetric"] {{
            background: rgba(255, 255, 255, 0.88) !important;
            backdrop-filter: blur(12px) !important;
            border: 1.5px solid #F59E0B !important;
            border-left: 5px solid #E61A8D !important;
            border-radius: 14px;
            padding: 14px 16px;
            box-shadow: 0 6px 18px rgba(230, 26, 141, 0.14);
            animation: fadeSlideUp 0.6s ease-out;
            transition: transform 0.25s ease, box-shadow 0.25s ease;
        }}
        div[data-testid="stMetric"]:hover {{
            transform: translateY(-4px) scale(1.02);
            box-shadow: 0 10px 26px rgba(230, 26, 141, 0.26);
        }}
        div[data-testid="stMetricLabel"] p {{
            color: #475569 !important;
            font-weight: 800 !important;
            font-size: 13px !important;
        }}
        div[data-testid="stMetricValue"] {{
            color: #C2185B !important;
            font-weight: 900 !important;
        }}

        /* 7. BRIGHT TABLE & INPUT CONTROLS */
        [data-testid="stDataFrame"], [data-testid="stDataEditor"] {{
            background: rgba(255, 255, 255, 0.92) !important;
            backdrop-filter: blur(10px) !important;
            border-radius: 14px !important;
            border: 2px solid #F48FB1 !important;
            padding: 6px !important;
            box-shadow: 0 8px 24px rgba(136, 14, 79, 0.14) !important;
            animation: fadeSlideUp 0.75s ease-out;
        }}

        label[data-testid="stWidgetLabel"] p {{
            color: #880E4F !important;
            font-weight: 800 !important;
            background: rgba(255, 255, 255, 0.85);
            padding: 3px 10px;
            border-radius: 8px;
            border: 1px solid #F8BBD0;
            display: inline-block;
        }}

        .stTextInput input, .stSelectbox div[data-baseweb="select"] {{
            background-color: rgba(255, 255, 255, 0.94) !important;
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
            transform: translateY(-3px) scale(1.01);
            box-shadow: 0 10px 28px rgba(230, 26, 141, 0.55) !important;
        }}

        /* 9. FOOTER CARD */
        .developer-footer {{
            text-align: center;
            margin-top: 32px;
            padding: 12px 20px;
            background: rgba(255, 255, 255, 0.88);
            backdrop-filter: blur(10px);
            border: 1.5px solid #F59E0B;
            border-radius: 14px;
            font-size: 13.5px;
            color: #1E293B;
            font-weight: 700;
            box-shadow: 0 4px 16px rgba(136, 14, 79, 0.12);
        }}
        .developer-footer span {{
            color: #C2185B;
            font-weight: 900;
        }}
    </style>

    <div class="bg-sparkle-1">✨</div>
    <div class="bg-sparkle-2">🌸</div>
    <div class="bg-sparkle-3">✨</div>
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
# STRICT ENGLISH SANITIZATION (EXCLUDES TELUGU, BORDER NOISE, PS.NO. & SL.NO.)
# ==============================================================================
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

def filter_pure_english(raw_text: str, is_name: bool = False) -> str:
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
            w_clean = re.sub(r'^[^\w]+|[^\w\-\/\.\,\(\)]+$', '', w)
            if not w_clean:
                continue
            if is_name:
                if not re.match(r'^[A-Z][a-zA-Z\.]*$', w_clean):
                    continue
                if len(w_clean) == 1 and w_clean not in ['B', 'K', 'M', 'N', 'P', 'R', 'S', 'V']:
                    continue
                if w_clean.lower() in [
                    'colony', 'bazar', 'street', 'road', 'main', 'village', 'thanda',
                    'hno', 'sc', 'st', 'bc', 'oc', 'str', 'col', 'baz', 'pur', 'cc', 'ba', 'pu', 'hn'
                ]:
                    continue
            else:
                if re.search(r'[\)\(\]\[\{\}\~\`\@\#\$\%\^\*\=\+]', w_clean):
                    continue
                alpha = [c for c in w_clean if c.isalpha()]
                if len(alpha) >= 2 and not any(c.isupper() for c in alpha) and not any(c.isdigit() for c in w_clean):
                    if w_clean.lower() not in [
                        'and', 'of', 'in', 'at', 'to', 'no', 'st', 'rd', 'nd', 'th',
                        'near', 'opp', 'road', 'street', 'colony', 'village', 'post',
                        'mandal', 'dist', 'bazar', 'main'
                    ]:
                        continue
            clean_words.append(w_clean)

        if clean_words:
            valid_lines.append(" ".join(clean_words))

    return re.sub(r'\s+', ' ', " ".join(valid_lines)).strip()

def sanitize_record(rec: dict, forced_sl: int = None) -> dict:
    if forced_sl is not None:
        sl_num = int(forced_sl)
    else:
        sl_digits = re.sub(r'\D', '', str(rec.get("Sl.No.", "")))
        if not sl_digits:
            return None
        sl_num = int(sl_digits)

    name = filter_pure_english(rec.get("Name of Elector", ""), is_name=True)
    if not name:
        return None

    rel_raw = str(rec.get("Name of Father / Mother / Husband", ""))
    rel_type = ""
    m_rel = re.search(r'\b(Father|Mother|Husband|Wife|Other)\b', rel_raw, re.IGNORECASE)
    if m_rel:
        rel_type = m_rel.group(1).capitalize()
        rel_raw = re.sub(r'\b(Father|Mother|Husband|Wife|Other)\b', '', rel_raw, flags=re.IGNORECASE)
    rel_name = filter_pure_english(rel_raw, is_name=True)
    rel = f"{rel_name} ({rel_type})" if (rel_type and rel_name) else rel_name

    addr = filter_pure_english(rec.get("Address", ""), is_name=False)
    qual = filter_pure_english(rec.get("Qualification", ""), is_name=False)
    occ = filter_pure_english(rec.get("Occupation", ""), is_name=False)
    dob = str(rec.get("Date of Birth", "")).strip()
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
4. For 'EPIC Number of AC (if any)', extract ONLY the EPIC ID and Assembly Constituency (e.g. "SLP0993386 (115-Wyra(ST))"). DO NOT include PS.No. or Sl.No.
5. Return ONLY a JSON array of objects with these exact keys:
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
    if clean_k.startswith("AQ."):
        endpoints = [
            f"https://aiplatform.googleapis.com/v1beta1/publishers/google/models/{{model}}:generateContent?key={clean_k}",
            f"https://generativelanguage.googleapis.com/v1beta/models/{{model}}:generateContent?key={clean_k}"
        ]
    else:
        endpoints = [
            f"https://generativelanguage.googleapis.com/v1beta/models/{{model}}:generateContent?key={clean_k}"
        ]

    headers = {"x-goog-api-key": clean_k, "Content-Type": "application/json"}
    models = ["gemini-2.5-flash", "gemini-2.0-flash"]
    last_err = ""

    for ep_template in endpoints:
        for model in models:
            url = ep_template.format(model=model)
            try:
                res = requests.post(url, headers=headers, json=payload, timeout=35)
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
                    time.sleep(1.0)
                    continue
                else:
                    last_err = f"HTTP {res.status_code}"
            except Exception as e:
                last_err = str(e)
                continue

    return [], last_err

# ==============================================================================
# ENGINE 2: DETERMINISTIC 4-ROW-PER-PAGE OCR (PROCESSES ALL PAGES TO THE END)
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

def extract_page_deterministic(page_png_bytes: bytes, page_num_1indexed: int) -> list:
    pil_img = Image.open(io.BytesIO(page_png_bytes)).convert("L")
    gray_np = np.array(pil_img)

    x_left, y_top, x_right, y_bot = detect_outer_table_box(gray_np)
    tw = x_right - x_left
    th = y_bot - y_top

    col_rel = [0.000, 0.043, 0.174, 0.295, 0.483, 0.581, 0.673, 0.754, 0.820, 0.925]
    x_cols = [x_left + int(r * tw) for r in col_rel]

    body_top = y_top + int(0.172 * th)
    row_h = (y_bot - body_top) / 4.0

    records = []
    for r_i in range(4):
        expected_sl = (page_num_1indexed - 2) * 4 + (r_i + 1)

        ry1 = int(body_top + r_i * row_h) + 4
        ry2 = int(body_top + (r_i + 1) * row_h) - 4
        rh = ry2 - ry1
        if rh <= 10:
            continue

        def read_zone(c_idx: int, y_start_frac: float, y_end_frac: float) -> str:
            cx1 = x_cols[c_idx] + 6
            cx2 = x_cols[c_idx + 1] - 6
            zy1 = ry1 + int(rh * y_start_frac)
            zy2 = ry1 + int(rh * y_end_frac)
            crop = ImageOps.expand(pil_img.crop((cx1, zy1, cx2, zy2)), border=8, fill=255)
            crop = ImageEnhance.Contrast(crop).enhance(2.2)
            return pytesseract.image_to_string(crop, lang="eng", config="--psm 6").strip()

        name_raw = read_zone(1, 0.0, 0.38)
        if not filter_pure_english(name_raw, is_name=True):
            name_raw = read_zone(1, 0.0, 0.48)
        if not filter_pure_english(name_raw, is_name=True):
            continue

        rel_name_raw = read_zone(2, 0.0, 0.38)
        rel_tag_raw = read_zone(2, 0.76, 0.98)
        addr_raw = read_zone(3, 0.0, 0.38)
        qual_raw = read_zone(4, 0.0, 0.45)
        occ_raw = read_zone(5, 0.0, 0.45)
        dob_raw = read_zone(6, 0.0, 0.45)
        gen_raw = read_zone(7, 0.0, 0.45)
        epic_raw = read_zone(8, 0.0, 0.62)

        raw_rec = {
            "Sl.No.": expected_sl,
            "Name of Elector": name_raw,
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

    return records

# ==============================================================================
# MASTER EXTRACTION ORCHESTRATOR (LIVE ANIMATED STATUS OVER BRIGHT BACKGROUND)
# ==============================================================================
def process_pdf_to_clean_records(pdf_bytes: bytes, progress_bar, status_placeholder):
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    total_pages = len(doc)

    part_info = {"Part No": "N/A", "Mandal": "N/A", "District": "N/A"}
    if total_pages > 0:
        p1_text = doc[0].get_text() or ""
        if len(p1_text.strip()) < 30:
            pix1 = doc[0].get_pixmap(dpi=130)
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
    engine_used = "Deterministic 4-Row English OCR"

    def update_glass_status(msg: str):
        status_placeholder.markdown(f"""
        <div class="processing-glass-box">
            <div class="pulse-orb"></div>
            <div class="processing-text">{msg}</div>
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
                pix = doc[p_idx].get_pixmap(dpi=145, colorspace=fitz.csGRAY)
                img = Image.open(io.BytesIO(pix.tobytes("png")))
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=80)
                b64_list.append(base64.b64encode(buf.getvalue()).decode("utf-8"))
            assigned_key = api_keys[b_i % len(api_keys)]
            batches.append((b64_list, assigned_key))

        first_rows, _ = extract_batch_with_gemini(batches[0][0], batches[0][1])
        if first_rows:
            engine_used = f"Parallel Gemini Vision ({len(api_keys)} Keys)"
            for r in first_rows:
                records_by_sl[r["Sl.No."]] = r
            progress_bar.progress(1 / max(1, len(batches)))
            update_glass_status(f"[{engine_used}] Extracted {len(records_by_sl):,} records (1/{len(batches)} batches)...")

            if len(batches) > 1:
                with ThreadPoolExecutor(max_workers=min(5, len(api_keys))) as ex:
                    futures = [ex.submit(extract_batch_with_gemini, b[0], b[1]) for b in batches[1:]]
                    for idx_f, fut in enumerate(futures, start=2):
                        b_rows, _ = fut.result()
                        for r in b_rows:
                            records_by_sl[r["Sl.No."]] = r
                        progress_bar.progress(idx_f / len(batches))
                        update_glass_status(
                            f"[{engine_used}] Extracted {len(records_by_sl):,} records ({idx_f}/{len(batches)} batches)..."
                        )

    # Step B: Deterministic 4-Row Full Sweep (Processes EVERY page from Page 2 to Last Page)
    for step_i, p_idx in enumerate(target_indices):
        p_num_1 = p_idx + 1
        needed_sls = [(p_num_1 - 2) * 4 + (r_i + 1) for r_i in range(4)]
        if any(sl not in records_by_sl for sl in needed_sls):
            pix = doc[p_idx].get_pixmap(dpi=200, colorspace=fitz.csGRAY)
            page_rows = extract_page_deterministic(pix.tobytes("png"), p_num_1)
            for r in page_rows:
                if r["Sl.No."] not in records_by_sl:
                    records_by_sl[r["Sl.No."]] = r

        if step_i % 6 == 0 or step_i == len(target_indices) - 1:
            progress_bar.progress((step_i + 1) / max(1, len(target_indices)))
            update_glass_status(
                f"[{engine_used}] Scanning & Extracting Electors: {len(records_by_sl):,} rows ready (Page {p_num_1} of {total_pages})..."
            )

    doc.close()
    progress_bar.empty()
    status_placeholder.empty()

    df = pd.DataFrame(list(records_by_sl.values()), columns=TARGET_COLUMNS)
    if not df.empty:
        df["Sl.No."] = df["Sl.No."].astype(int)
        df = df.sort_values(by="Sl.No.", ascending=True).reset_index(drop=True)
    return df, part_info, engine_used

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
    <h2>📊 Electoral Roll PDF to Clean English Excel Console</h2>
    <p>Automatically extracts Page 2 to Last Page into 9 clean English columns (Sl.No. through EPIC Number), with live row-wise editing and Excel (.xlsx) / Compressed (.zip) download.</p>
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
        df_res, meta_res, eng_used = process_pdf_to_clean_records(uploaded_pdf.getvalue(), progress, status_box)
        st.session_state.elector_df = df_res
        st.session_state.part_meta = meta_res
        st.session_state.last_engine = eng_used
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
        st.success(f"✅ [{st.session_state.last_engine}] 100% Exact Match: All {total_electors:,} voters (Sl.No. 1 to {max_sl:,}) extracted in sequence with zero missing rows!")
    else:
        st.warning(f"⚠️ Extracted {total_electors:,} rows (Sl.No. 1 to {max_sl:,}). Missing Sl.No.: {missing_sl}")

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

st.markdown("""
<div class="developer-footer">
    Developed by <span>Sumanth Muthamala</span> | Revenue Inspector • PA to MLC Khammam
</div>
""", unsafe_allow_html=True)
