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
from datetime import datetime

# ==============================================================================
# PAGE CONFIGURATION & DUAL-MODE ADAPTIVE STYLING
# ==============================================================================
st.set_page_config(
    page_title="Electoral Roll PDF to Excel Console | MLC War Room",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="collapsed"
)

st.markdown("""
<style>
    :root {
        --bg-gradient: linear-gradient(180deg, #FFF0F6 0%, #FFFFFF 50%, #FFEBF2 100%);
        --card-bg: #FFFFFF;
        --border-color: #F48FB1;
        --accent-color: #E61A8D;
        --text-primary: #1E293B;
        --text-secondary: #475569;
    }

    @media (prefers-color-scheme: dark) {
        :root {
            --bg-gradient: linear-gradient(180deg, #12111A 0%, #1A1824 50%, #15131F 100%);
            --card-bg: #222030;
            --border-color: #D81B60;
            --accent-color: #FF4081;
            --text-primary: #F8FAFC;
            --text-secondary: #CBD5E1;
        }
    }

    [data-theme="dark"] {
        --bg-gradient: linear-gradient(180deg, #12111A 0%, #1A1824 50%, #15131F 100%);
        --card-bg: #222030;
        --border-color: #D81B60;
        --accent-color: #FF4081;
        --text-primary: #F8FAFC;
        --text-secondary: #CBD5E1;
    }

    .stApp {
        background: var(--bg-gradient) !important;
        color: var(--text-primary) !important;
    }

    .main .block-container {
        max-width: 1380px;
        padding-top: 1.2rem;
        padding-bottom: 3rem;
    }

    .header-banner {
        background: var(--card-bg);
        border: 2px solid var(--border-color);
        border-left: 8px solid var(--accent-color);
        border-radius: 14px;
        padding: 18px 24px;
        margin-bottom: 20px;
        box-shadow: 0 6px 20px rgba(230, 26, 141, 0.10);
    }
    .header-banner h2 {
        margin: 0;
        color: var(--accent-color);
        font-weight: 800;
        font-size: 22px;
    }
    .header-banner p {
        margin: 4px 0 0 0;
        color: var(--text-secondary);
        font-size: 14px;
    }

    div[data-testid="stMetric"] {
        background: var(--card-bg);
        border: 1.5px solid var(--border-color);
        border-left: 5px solid var(--accent-color);
        border-radius: 12px;
        padding: 14px 18px;
        box-shadow: 0 4px 12px rgba(230, 26, 141, 0.08);
    }
    div[data-testid="stMetricValue"] {
        color: var(--accent-color) !important;
        font-weight: 800 !important;
    }

    div.stButton > button, div.stDownloadButton > button {
        background: linear-gradient(90deg, #E61A8D 0%, #C2185B 100%) !important;
        color: #FFFFFF !important;
        font-weight: 700 !important;
        border-radius: 10px !important;
        border: none !important;
        padding: 10px 20px !important;
        box-shadow: 0 4px 14px rgba(230, 26, 141, 0.30) !important;
        transition: all 0.2s ease !important;
    }
    div.stButton > button:hover, div.stDownloadButton > button:hover {
        transform: translateY(-2px);
        box-shadow: 0 6px 20px rgba(230, 26, 141, 0.45) !important;
    }

    .developer-footer {
        text-align: center;
        margin-top: 40px;
        padding-top: 14px;
        border-top: 1px dashed var(--border-color);
        font-size: 13px;
        color: var(--text-secondary);
        font-weight: 600;
    }
    .developer-footer span {
        color: var(--accent-color);
        font-weight: 800;
    }
</style>
""", unsafe_allow_html=True)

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
        if len(k) > 15 and k not in seen:
            seen.add(k)
            out.append(k)
    return out

# ==============================================================================
# TEXT & FIELD SANITIZATION (STRICT ENGLISH, NO PS.NO. OR SL.NO.)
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

def filter_english_lines(raw_text: str, is_name: bool = False) -> str:
    if not raw_text:
        return ""
    txt = re.sub(r'[\u0C00-\u0C7F]+', ' ', str(raw_text))
    txt = re.sub(r'[^\x20-\x7E\n]', ' ', txt)
    valid = []
    for line in txt.split('\n'):
        line = re.sub(r'^[\|\[\]\{\}\/\\]+|[\|\[\]\{\}\/\\]+$', '', line).strip()
        line = re.sub(r'^[Il1\|]\s+|\s+[Il1\|]$', '', line).strip()
        if not line:
            continue
        if is_name:
            alpha = [c for c in line if c.isalpha()]
            if not alpha:
                continue
            upper_ratio = sum(1 for c in alpha if c.isupper()) / len(alpha)
            if len(alpha) >= 2 and upper_ratio >= 0.18:
                valid.append(line)
        else:
            if len(line) >= 2:
                valid.append(line)
    return re.sub(r'\s+', ' ', " ".join(valid)).strip()

def sanitize_record(rec: dict) -> dict:
    sl_digits = re.sub(r'\D', '', str(rec.get("Sl.No.", "")))
    if not sl_digits:
        return None

    name = filter_english_lines(rec.get("Name of Elector", ""), is_name=True)
    if not name:
        return None

    rel_raw = str(rec.get("Name of Father / Mother / Husband", ""))
    rel_type = ""
    m_rel = re.search(r'\b(Father|Mother|Husband|Wife|Other)\b', rel_raw, re.IGNORECASE)
    if m_rel:
        rel_type = m_rel.group(1).capitalize()
        rel_raw = re.sub(r'\b(Father|Mother|Husband|Wife|Other)\b', '', rel_raw, flags=re.IGNORECASE)
    rel_name = filter_english_lines(rel_raw, is_name=True)
    rel = f"{rel_name} ({rel_type})" if (rel_type and rel_name) else rel_name

    addr = filter_english_lines(rec.get("Address", ""), is_name=False)
    qual = filter_english_lines(rec.get("Qualification", ""), is_name=False)
    occ = filter_english_lines(rec.get("Occupation", ""), is_name=False)
    dob = filter_english_lines(rec.get("Date of Birth", ""), is_name=False)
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
        "Sl.No.": int(sl_digits),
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
# ENGINE 1: GEMINI VISION BATCH EXTRACTOR (WITH STATUS REPORTING & RETRY)
# ==============================================================================
def extract_batch_with_gemini(page_images_b64: list, api_keys: list):
    if not api_keys or not page_images_b64:
        return [], "No API Keys"

    prompt = """Extract ALL voter rows from these Telangana Graduate Constituency Electoral Roll table pages into a JSON array.
Rules:
1. Extract ONLY the ENGLISH text for each field. Completely ignore Telugu script.
2. For 'Name of Father / Mother / Husband', format as: "English Name (Father)" or "(Husband)" or "(Mother)" or "(Other)".
3. For 'EPIC Number of AC (if any)', extract ONLY the EPIC ID and Assembly Constituency (e.g. "SLP0993386 (115-Wyra(ST))"). DO NOT include PS.No. or Sl.No.
4. Return ONLY a JSON array of objects with these exact keys:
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
        "contents": [{"parts": parts}],
        "generationConfig": {"response_mime_type": "application/json", "temperature": 0.0}
    }

    models = ["gemini-2.5-flash", "gemini-2.0-flash"]
    last_err = ""

    for key in api_keys:
        clean_k = key.strip()
        headers = {"x-goog-api-key": clean_k, "Content-Type": "application/json"}
        for model in models:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={clean_k}"
            try:
                res = requests.post(url, headers=headers, json=payload, timeout=35)
                if res.status_code == 200:
                    raw_txt = res.json()["candidates"][0]["content"]["parts"][0]["text"]
                    m = re.search(r'(\[[\s\S]*\])', raw_txt)
                    arr = json.loads(m.group(1)) if m else json.loads(raw_txt)
                    cleaned_rows = []
                    for item in arr:
                        s_rec = sanitize_record(item)
                        if s_rec:
                            cleaned_rows.append(s_rec)
                    return cleaned_rows, "OK"
                elif res.status_code == 429:
                    last_err = "Rate Limit (429)"
                    time.sleep(1.5)
                    continue
                else:
                    last_err = f"HTTP {res.status_code}"
                    break
            except Exception as e:
                last_err = str(e)
                continue

    return [], last_err

# ==============================================================================
# ENGINE 2: OPENCV MORPHOLOGICAL LINE DETECTOR + TOP-HALF TESSERACT OCR
# ==============================================================================
def detect_opencv_grid(gray_np: np.ndarray):
    h, w = gray_np.shape
    _, thresh = cv2.threshold(gray_np, 165, 255, cv2.THRESH_BINARY_INV)

    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(40, w // 12), 1))
    h_mask = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, h_kernel, iterations=2)
    h_proj = np.where(h_mask.sum(axis=1) > (w * 255 * 0.55))[0]

    v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(40, h // 10)))
    v_mask = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, v_kernel, iterations=2)
    v_proj = np.where(v_mask.sum(axis=0) > (h * 255 * 0.45))[0]

    def group_coords(arr, gap=12):
        if len(arr) == 0:
            return []
        groups = [[arr[0]]]
        for val in arr[1:]:
            if val - groups[-1][-1] <= gap:
                groups[-1].append(val)
            else:
                groups.append([val])
        return [int(np.mean(g)) for g in groups]

    return group_coords(v_proj, gap=15), group_coords(h_proj, gap=15)

def extract_page_opencv_ocr(page_png_bytes: bytes) -> list:
    pil_img = Image.open(io.BytesIO(page_png_bytes)).convert("L")
    w, h = pil_img.size
    gray_np = np.array(pil_img)

    x_lines, y_lines = detect_opencv_grid(gray_np)
    if len(x_lines) < 10:
        ratios = [0.025, 0.066, 0.193, 0.317, 0.483, 0.576, 0.663, 0.740, 0.803, 0.903, 0.974]
        x_lines = [int(r * w) for r in ratios]

    row_boxes = []
    for i in range(len(y_lines) - 1):
        if (y_lines[i + 1] - y_lines[i]) > int(h * 0.11):
            row_boxes.append((y_lines[i], y_lines[i + 1]))
    if not row_boxes:
        top, bot = int(0.198 * h), int(0.882 * h)
        step = (bot - top) // 4
        row_boxes = [(top + i * step, top + (i + 1) * step) for i in range(4)]

    records = []
    for (y1, y2) in row_boxes:
        cy1, cy2 = y1 + 5, y2 - 5
        if cy2 <= cy1:
            continue

        def ocr_box(c_idx, top_frac=0.52):
            cx1, cx2 = x_lines[c_idx] + 5, x_lines[c_idx + 1] - 5
            by2 = cy1 + int((cy2 - cy1) * top_frac)
            crop = ImageOps.expand(pil_img.crop((cx1, cy1, cx2, by2)), border=8, fill=255)
            crop = ImageEnhance.Contrast(crop).enhance(2.2)
            return pytesseract.image_to_string(crop, lang="eng", config="--psm 6").strip()

        sl_txt = ocr_box(0, 1.0)
        sl_digits = re.sub(r'\D', '', sl_txt)
        if not sl_digits:
            continue

        # In Col 2 (Relation), English name is in top 48% and "Father/Husband" is in bottom 22%
        rel_top = ocr_box(2, 0.48)
        cx1, cx2 = x_lines[2] + 5, x_lines[3] - 5
        rel_bot_crop = ImageOps.expand(pil_img.crop((cx1, cy1 + int((cy2 - cy1) * 0.76), cx2, cy2)), border=8, fill=255)
        rel_bot = pytesseract.image_to_string(rel_bot_crop, lang="eng", config="--psm 6").strip()

        raw_rec = {
            "Sl.No.": int(sl_digits),
            "Name of Elector": ocr_box(1, 0.48),
            "Name of Father / Mother / Husband": f"{rel_top}\n{rel_bot}",
            "Address": ocr_box(3, 0.48),
            "Qualification": ocr_box(4, 0.55),
            "Occupation": ocr_box(5, 0.55),
            "Date of Birth": ocr_box(6, 0.60),
            "Male / Female / Third Gender": ocr_box(7, 0.55),
            "EPIC Number of AC (if any)": ocr_box(8, 0.65)
        }
        s_rec = sanitize_record(raw_rec)
        if s_rec:
            records.append(s_rec)
    return records

# ==============================================================================
# MASTER EXTRACTION ORCHESTRATOR (AUTO-FALLBACK BETWEEN GEMINI & OPENCV)
# ==============================================================================
def process_pdf_to_clean_records(pdf_bytes: bytes, progress_bar, status_text):
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    total_pages = len(doc)

    # Extract Cover Page (Page 1) Summary Metadata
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
    total_targets = max(1, len(target_indices))

    api_keys = get_api_keys()
    all_records = []
    engine_used = "OpenCV + Tesseract OCR"
    gemini_active = len(api_keys) > 0

    batch_size = 4
    total_batches = (len(target_indices) + batch_size - 1) // batch_size

    for b_num, i in enumerate(range(0, len(target_indices), batch_size), start=1):
        b_idxs = target_indices[i : i + batch_size]
        batch_rows = []

        if gemini_active:
            b64_list = []
            for p_idx in b_idxs:
                pix = doc[p_idx].get_pixmap(dpi=145, colorspace=fitz.csGRAY)
                img = Image.open(io.BytesIO(pix.tobytes("png")))
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=82)
                b64_list.append(base64.b64encode(buf.getvalue()).decode("utf-8"))

            batch_rows, err_msg = extract_batch_with_gemini(b64_list, api_keys)
            if batch_rows:
                engine_used = "Gemini Vision AI"
            else:
                # If API key is invalid or blocked, disable Gemini for remaining batches and fall back seamlessly
                if "400" in err_msg or "401" in err_msg or "403" in err_msg:
                    gemini_active = False

        # Automatic Offline OpenCV + Top-Half OCR Fallback if Gemini returned empty
        if not batch_rows:
            for p_idx in b_idxs:
                pix = doc[p_idx].get_pixmap(dpi=180, colorspace=fitz.csGRAY)
                batch_rows.extend(extract_page_opencv_ocr(pix.tobytes("png")))

        all_records.extend(batch_rows)
        progress_bar.progress(b_num / max(1, total_batches))
        status_text.text(
            f"⚡ [{engine_used}] Extracted {len(all_records):,} clean English records ({b_num}/{total_batches} batches)..."
        )

    doc.close()
    progress_bar.progress(1.0)
    status_text.empty()

    df = pd.DataFrame(all_records, columns=TARGET_COLUMNS)
    if not df.empty:
        df = df.drop_duplicates(subset=["Sl.No."]).sort_values(by="Sl.No.").reset_index(drop=True)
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
# MAIN APPLICATION UI (SIMPLE, ONE-CLICK EXTRACTION)
# ==============================================================================
st.markdown("""
<div class="header-banner">
    <h2>📊 Graduate MLC Electoral Roll — PDF to Clean English Excel Converter</h2>
    <p>Attach any Constituency Electoral Roll PDF to extract Page 2 to Last Page into 9 clean English columns (up to EPIC Number), edit row-wise, and download as Excel (.xlsx) or Compressed (.zip).</p>
</div>
""", unsafe_allow_html=True)

with st.expander("⚙️ Optional: Paste Gemini API Key (For Instant 15-Second AI Vision Extraction)"):
    k_in = st.text_input("Gemini API Key (starts with AIzaSy...)", type="password", value=st.session_state.get("custom_api_key", ""))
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
        status = st.empty()
        df_res, meta_res, eng_used = process_pdf_to_clean_records(uploaded_pdf.getvalue(), progress, status)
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
        st.success(f"✅ [{st.session_state.last_engine}] 100% Sequence Verified: All Sl.No. 1 to {max_sl:,} extracted cleanly in English.")
    else:
        st.info(f"ℹ️ [{st.session_state.last_engine}] Extracted {total_electors:,} rows (Sl.No. 1 to {max_sl:,}). Missing Sl.No. if any: {missing_sl[:15]}")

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
        height=560,
        num_rows="dynamic",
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
    Developed by <span>Sumanth Muthamala</span> | Graduate MLC Electoral Roll Console
</div>
""", unsafe_allow_html=True)
