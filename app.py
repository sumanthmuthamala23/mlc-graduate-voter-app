import streamlit as st
import fitz  # PyMuPDF
import pytesseract
from PIL import Image, ImageEnhance, ImageOps
import pandas as pd
import sqlite3
import hashlib
import gc
import os
import re
import io
import zipfile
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

CACHE_DB = "/tmp/electoral_roll_cache.db"
TEMP_PDF_PATH = "/tmp/active_electoral_roll.pdf"

COLUMNS = [
    "Sl.No.",
    "Name of Elector",
    "Name of Father / Mother / Husband",
    "Address",
    "Qualification",
    "Occupation",
    "Date of Birth",
    "Male / Female / Third Gender",
    "EPIC Number of AC (if any)",
    "PS no. and Sl. No."
]

# ==============================================================================
# PERSISTENT DISK CACHE (SURVIVES RERUNS & PREVENTS MEMORY RESET)
# ==============================================================================
def init_cache_db():
    conn = sqlite3.connect(CACHE_DB)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS roll_rows (
            file_hash TEXT,
            sl_no INTEGER,
            elector_name TEXT,
            relation_name TEXT,
            address TEXT,
            qualification TEXT,
            occupation TEXT,
            dob TEXT,
            gender TEXT,
            epic_no TEXT,
            ps_sl_no TEXT,
            PRIMARY KEY (file_hash, sl_no, elector_name)
        )
    """)
    conn.commit()
    conn.close()

init_cache_db()

def save_rows_to_cache(file_hash: str, rows: list):
    if not rows:
        return
    conn = sqlite3.connect(CACHE_DB)
    c = conn.cursor()
    for r in rows:
        c.execute("""
            INSERT OR REPLACE INTO roll_rows VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            file_hash,
            r["Sl.No."],
            r["Name of Elector"],
            r["Name of Father / Mother / Husband"],
            r["Address"],
            r["Qualification"],
            r["Occupation"],
            r["Date of Birth"],
            r["Male / Female / Third Gender"],
            r["EPIC Number of AC (if any)"],
            r["PS no. and Sl. No."]
        ))
    conn.commit()
    conn.close()

def load_rows_from_cache(file_hash: str) -> pd.DataFrame:
    conn = sqlite3.connect(CACHE_DB)
    df = pd.read_sql_query("""
        SELECT 
            sl_no AS "Sl.No.",
            elector_name AS "Name of Elector",
            relation_name AS "Name of Father / Mother / Husband",
            address AS "Address",
            qualification AS "Qualification",
            occupation AS "Occupation",
            dob AS "Date of Birth",
            gender AS "Male / Female / Third Gender",
            epic_no AS "EPIC Number of AC (if any)",
            ps_sl_no AS "PS no. and Sl. No."
        FROM roll_rows
        WHERE file_hash = ?
        ORDER BY sl_no ASC
    """, conn, params=(file_hash,))
    conn.close()
    return df

def clear_cache_for_hash(file_hash: str):
    conn = sqlite3.connect(CACHE_DB)
    conn.execute("DELETE FROM roll_rows WHERE file_hash = ?", (file_hash,))
    conn.commit()
    conn.close()

# ==============================================================================
# CLEAN ENGLISH TEXT & FIELD SANITIZATION
# ==============================================================================
def clean_english_text(text: str, is_name: bool = False) -> str:
    if not text:
        return ""
    txt = re.sub(r'[\u0C00-\u0C7F]+', ' ', str(text))
    txt = re.sub(r'[^\x20-\x7E\n]', ' ', txt)

    cleaned_lines = []
    for line in txt.split('\n'):
        line = re.sub(r'^[\|\[\]\{\}\/\\]+|[\|\[\]\{\}\/\\]+$', '', line).strip()
        if not line:
            continue
        if is_name:
            line = re.sub(r'^[A-Z]{2,4}\s+\d{2,4}\s+', '', line)
            line = re.sub(r'^[Il1\|]\s+|\s+[Il1\|]$', '', line)
            alpha_chars = [c for c in line if c.isalpha()]
            if not alpha_chars:
                continue
            upper_ratio = sum(1 for c in alpha_chars if c.isupper()) / len(alpha_chars)
            if len(alpha_chars) >= 3 and upper_ratio < 0.15:
                continue
        cleaned_lines.append(line)

    return re.sub(r'\s+', ' ', " ".join(cleaned_lines)).strip()

def parse_relation_clean(raw_text: str) -> str:
    if not raw_text:
        return ""
    rel_type = ""
    name_lines = []
    for line in str(raw_text).split('\n'):
        line = line.strip()
        if not line:
            continue
        m_rel = re.search(r'\b(Father|Mother|Husband|Wife|Other)\b', line, re.IGNORECASE)
        if m_rel:
            rel_type = m_rel.group(1).capitalize()
            rem = re.sub(r'\b(Father|Mother|Husband|Wife|Other)\b', '', line, flags=re.IGNORECASE).strip()
            if rem:
                c_rem = clean_english_text(rem, is_name=True)
                if c_rem:
                    name_lines.append(c_rem)
        else:
            c_line = clean_english_text(line, is_name=True)
            if c_line:
                name_lines.append(c_line)

    full_name = re.sub(r'\s+', ' ', " ".join(name_lines)).strip()
    tokens = full_name.split()
    dedup = []
    for t in tokens:
        if not dedup or dedup[-1].lower() != t.lower():
            dedup.append(t)
    full_name = " ".join(dedup)
    return f"{full_name} ({rel_type})" if (rel_type and full_name) else full_name

def clean_address_text(raw_text: str) -> str:
    if not raw_text:
        return ""
    eng_lines = []
    for line in str(raw_text).split('\n'):
        line = line.strip()
        if not line:
            continue
        if len(re.findall(r'[\u0C00-\u0C7F]', line)) >= 2:
            break
        c = clean_english_text(line, is_name=False)
        if len(c) >= 2:
            eng_lines.append(c)
    addr = re.sub(r'\s+', ' ', " ".join(eng_lines)).strip()
    return re.sub(r'^[Il\|]\s*-\s*', '1-', addr)

def clean_qualification(raw_text: str) -> str:
    txt = clean_english_text(raw_text, is_name=False)
    txt = re.sub(r'^[\|\[\]Il1]\s+', '', txt).strip()
    for pat, rep in [
        (r'\bB\s*Tech\b|\bBtech\b|\bBetech\b', 'B Tech'),
        (r'\bB\s*Sc\b|\bBsc\b', 'B Sc'),
        (r'\bB\s*Com\b|\bBcom\b', 'B Com'),
        (r'\bB\s*Ed\b|\bBed\b', 'B Ed'),
        (r'\bDegreee\b|\bDdegree\b', 'Degree'),
        (r'\bGradutation\b', 'Graduation'),
    ]:
        txt = re.sub(pat, rep, txt, flags=re.IGNORECASE)
    return txt

def clean_occupation(raw_text: str) -> str:
    txt = clean_english_text(raw_text, is_name=False)
    txt = re.sub(r'^[\|\[\]Il1]\s+', '', txt).strip()
    for pat, rep in [
        (r'\bPraviate\b|\bPrivite\b|\bPrivet\b|\bPreveate\b', 'Private'),
        (r'\bEmploye\b|\bEmpoylee\b|\bEmpolyee\b', 'Employee'),
        (r'\bUnemploy\b|\bUnemployee\b', 'Unemployed'),
        (r'\bHous\s*Wife\b|\bHoue\s*Wife\b', 'House Wife'),
    ]:
        txt = re.sub(pat, rep, txt, flags=re.IGNORECASE)
    return txt

def clean_dob(raw_text: str) -> str:
    txt = clean_english_text(raw_text, is_name=False)
    m = re.search(r'(\d{1,2})\s*[\-\/]?\s*([A-Za-z]{3})\s*[\-\/]?\s*(\d{4})', txt)
    if m:
        return f"{m.group(1).zfill(2)}-{m.group(2).capitalize()}-{m.group(3)}"
    return txt.strip('-')

def clean_gender(raw_text: str) -> str:
    txt = str(raw_text).lower()
    if "female" in txt or "స్త్రీ" in txt:
        return "Female"
    if "male" in txt or "పు" in txt:
        return "Male"
    if "third" in txt or "trans" in txt:
        return "Third Gender"
    return "Male" if "m" in txt else ""

def parse_epic_and_ps(raw_text: str):
    txt = clean_english_text(raw_text, is_name=False)
    epic_m = re.search(r'\b([A-Za-z]{3}\d{7})\b', txt)
    epic_no = epic_m.group(1).upper() if epic_m else ""
    if epic_no.startswith("RON"):
        epic_no = "RQN" + epic_no[3:]

    ac_name = ""
    if "madhira" in txt.lower():
        ac_name = "114-Madhira(SC)"
    elif "khammam" in txt.lower():
        ac_name = "112-Khammam"
    elif "wyra" in txt.lower():
        ac_name = "115-Wyra(ST)"
    elif "palair" in txt.lower():
        ac_name = "113-Palair"
    elif "sathupalli" in txt.lower():
        ac_name = "116-Sathupalli(SC)"
    else:
        ac_m = re.search(r'(\d{2,3}\s*-\s*[A-Za-z\(\)]+)', txt)
        if ac_m:
            ac_name = ac_m.group(1).replace('(SCq)', '(SC)').replace('(SCO)', '(SC)')

    epic_col = f"{epic_no} ({ac_name})" if (epic_no and ac_name) else (epic_no or ac_name)

    ps_no = ""
    ps_m = re.search(r'PS\.?\s*No\.?\s*[:\-]?\s*(\d+)', txt, re.IGNORECASE)
    if ps_m:
        ps_no = ps_m.group(1)
    else:
        ps_inv = re.search(r'\b(\d{1,3})\s*PS\.?\s*No\.?', txt, re.IGNORECASE)
        if ps_inv:
            ps_no = ps_inv.group(1)

    sl_no = ""
    sl_m = re.search(r'(?:SI|Sl)\.?\s*No\.?\s*[:\-]?\s*([\d,]+)', txt, re.IGNORECASE)
    if sl_m:
        sl_no = sl_m.group(1).replace(',', '')
    else:
        sl_inv = re.search(r'\b([\d,]{1,5})\s*(?:SI|Sl)\.?\s*No\.?', txt, re.IGNORECASE)
        if sl_inv:
            sl_no = sl_inv.group(1).replace(',', '')

    parts = []
    if ps_no:
        parts.append(f"PS No: {ps_no}")
    if sl_no:
        parts.append(f"Sl No: {sl_no}")
    return epic_col, " | ".join(parts)

# ==============================================================================
# SINGLE-PAGE EXTRACTION (CHECKS TABLE BODY FOR VECTOR WORDS BEFORE OCR)
# ==============================================================================
def extract_single_page(page: fitz.Page) -> list:
    pw = page.rect.width
    ph = page.rect.height

    x_ratios = [0.025, 0.066, 0.193, 0.317, 0.483, 0.576, 0.663, 0.740, 0.803, 0.903]
    x_cols = [r * pw for r in x_ratios]

    row_top = 0.198 * ph
    row_bot = 0.882 * ph
    step = (row_bot - row_top) / 4.0
    row_bounds = [(row_top + i * step, row_top + (i + 1) * step) for i in range(4)]

    # Check if native words exist INSIDE the table body (not just header/footer)
    all_words = page.get_text("words")
    body_words = [w for w in all_words if row_top <= w[1] <= row_bot]
    has_native_body = len(body_words) >= 12

    rendered_img = None
    scale_x = scale_y = 1.0
    if not has_native_body:
        pix = page.get_pixmap(dpi=150, colorspace=fitz.csGRAY)
        rendered_img = Image.open(io.BytesIO(pix.tobytes("png")))
        scale_x = rendered_img.width / pw
        scale_y = rendered_img.height / ph

    records = []
    for (y1, y2) in row_bounds:
        cy1 = y1 + 2
        cy2 = y2 - 2

        def read_cell(col_idx: int, top_only: bool = False) -> str:
            cx1 = x_cols[col_idx] + 2
            cx2 = x_cols[col_idx + 1] - 2
            cell_y2 = cy1 + (cy2 - cy1) * 0.56 if top_only else cy2

            if has_native_body:
                words = [
                    w for w in body_words
                    if w[0] >= (cx1 - 2) and w[2] <= (cx2 + 2)
                    and w[1] >= (cy1 - 2) and w[3] <= (cell_y2 + 2)
                ]
                if not words:
                    return ""
                words.sort(key=lambda item: (round(item[1] / 6.0), item[0]))
                lines_out = []
                cur_y = round(words[0][1] / 6.0)
                cur_line = []
                for w in words:
                    wy = round(w[1] / 6.0)
                    if wy == cur_y:
                        cur_line.append(w[4])
                    else:
                        lines_out.append(" ".join(cur_line))
                        cur_y = wy
                        cur_line = [w[4]]
                if cur_line:
                    lines_out.append(" ".join(cur_line))
                return "\n".join(lines_out)
            else:
                box = (
                    int(cx1 * scale_x),
                    int(cy1 * scale_y),
                    int(cx2 * scale_x),
                    int(cell_y2 * scale_y)
                )
                crop = ImageOps.expand(rendered_img.crop(box), border=6, fill=255)
                crop = ImageEnhance.Contrast(crop).enhance(2.0)
                return pytesseract.image_to_string(crop, lang="eng", config="--psm 6").strip()

        sl_raw = read_cell(0, top_only=False)
        sl_digits = re.sub(r'\D', '', sl_raw)
        if not sl_digits:
            continue

        elector_name = clean_english_text(read_cell(1, top_only=True), is_name=True)
        if not elector_name:
            elector_name = clean_english_text(read_cell(1, top_only=False), is_name=True)
        if not elector_name:
            continue

        relation_name = parse_relation_clean(read_cell(2, top_only=False))
        address = clean_address_text(read_cell(3, top_only=True)) or clean_address_text(read_cell(3, top_only=False))
        qualification = clean_qualification(read_cell(4, top_only=True))
        occupation = clean_occupation(read_cell(5, top_only=True))
        dob = clean_dob(read_cell(6, top_only=True))
        gender = clean_gender(read_cell(7, top_only=True))
        epic_no, ps_sl_no = parse_epic_and_ps(read_cell(8, top_only=False))

        records.append({
            "Sl.No.": int(sl_digits),
            "Name of Elector": elector_name,
            "Name of Father / Mother / Husband": relation_name,
            "Address": address,
            "Qualification": qualification,
            "Occupation": occupation,
            "Date of Birth": dob,
            "Male / Female / Third Gender": gender,
            "EPIC Number of AC (if any)": epic_no,
            "PS no. and Sl. No.": ps_sl_no
        })

    if rendered_img is not None:
        rendered_img.close()
    return records

def extract_cover_metadata(pdf_path: str) -> dict:
    part_info = {"Part No": "N/A", "Mandal": "N/A", "District": "N/A"}
    try:
        doc = fitz.open(pdf_path)
        if len(doc) > 0:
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
        doc.close()
    except Exception:
        pass
    return part_info

# ==============================================================================
# FORMATTED EXCEL & COMPRESSED ZIP GENERATORS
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
            ws.column_dimensions[col_letter].width = min(max_len + 5, 45)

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
# MAIN APPLICATION UI (CHUNKED AUTO-RESUMING PIPELINE)
# ==============================================================================
st.markdown("""
<div class="header-banner">
    <h2>📊 Graduate MLC Electoral Roll — Clean English Excel Converter</h2>
    <p>Auto-saving chunked extraction engine: processes unlimited pages safely with zero memory resets, live row-wise editing, and Excel (.xlsx) / Compressed (.zip) download.</p>
</div>
""", unsafe_allow_html=True)

# Session State Keys
defaults = {
    "active_file_hash": "",
    "active_file_name": "",
    "total_pages": 0,
    "part_meta": {"Part No": "N/A", "Mandal": "N/A", "District": "N/A"},
    "is_running": False,
    "cursor_page": 2,
    "target_end_page": 2,
    "target_start_page": 2,
}
for k, v in defaults.items():
    if k not in st.session_state:
        st.session_state[k] = v

uploaded_pdf = st.file_uploader(
    "📁 Attach Electoral Roll PDF File (Unlimited Pages Supported)",
    type=["pdf"],
    key="electoral_roll_pdf_uploader"
)

if uploaded_pdf is not None:
    file_sig = hashlib.md5(f"{uploaded_pdf.name}_{uploaded_pdf.size}".encode()).hexdigest()

    # Save PDF to disk once to keep RAM usage near zero
    if st.session_state.active_file_hash != file_sig or not os.path.exists(TEMP_PDF_PATH):
        with open(TEMP_PDF_PATH, "wb") as f:
            f.write(uploaded_pdf.getbuffer())
        with fitz.open(TEMP_PDF_PATH) as tmp_doc:
            num_pages = len(tmp_doc)
        st.session_state.active_file_hash = file_sig
        st.session_state.active_file_name = uploaded_pdf.name
        st.session_state.total_pages = num_pages
        st.session_state.part_meta = extract_cover_metadata(TEMP_PDF_PATH)
        st.session_state.is_running = False
        st.session_state.cursor_page = 2 if num_pages > 1 else 1
        gc.collect()

    total_pages_in_pdf = st.session_state.total_pages
    st.info(f"📄 Loaded **{uploaded_pdf.name}** ({total_pages_in_pdf} Pages detected).")

    col_p1, col_p2, col_btn, col_stop = st.columns([1, 1, 1.4, 0.8])
    with col_p1:
        start_pg = st.number_input(
            "Start Page",
            min_value=1,
            max_value=total_pages_in_pdf,
            value=2 if total_pages_in_pdf > 1 else 1,
            disabled=st.session_state.is_running
        )
    with col_p2:
        end_pg = st.number_input(
            "End Page",
            min_value=1,
            max_value=total_pages_in_pdf,
            value=total_pages_in_pdf,
            disabled=st.session_state.is_running
        )
    with col_btn:
        st.write("")
        st.write("")
        if st.button("🚀 Start / Resume Full Extraction", use_container_width=True, disabled=st.session_state.is_running):
            if start_pg > end_pg:
                st.error("Start Page cannot be greater than End Page.")
            else:
                st.session_state.target_start_page = int(start_pg)
                st.session_state.target_end_page = int(end_pg)
                if st.session_state.cursor_page < int(start_pg) or st.session_state.cursor_page > int(end_pg):
                    st.session_state.cursor_page = int(start_pg)
                st.session_state.is_running = True
                st.rerun()

    with col_stop:
        st.write("")
        st.write("")
        if st.session_state.is_running:
            if st.button("⏹️ Pause", use_container_width=True):
                st.session_state.is_running = False
                st.rerun()
        else:
            if st.button("🗑️ Reset Cache", use_container_width=True):
                clear_cache_for_hash(st.session_state.active_file_hash)
                st.session_state.cursor_page = int(start_pg)
                st.rerun()

    # ==========================================================================
    # CHUNKED AUTO-ADVANCING EXTRACTION LOOP (15 PAGES PER CYCLE -> ZERO CRASH)
    # ==========================================================================
    if st.session_state.is_running and os.path.exists(TEMP_PDF_PATH):
        cur_p = st.session_state.cursor_page
        end_p = st.session_state.target_end_page
        start_p = st.session_state.target_start_page
        total_span = max(1, (end_p - start_p + 1))

        if cur_p <= end_p:
            chunk_size = 15
            chunk_end = min(cur_p + chunk_size - 1, end_p)

            pct_done = min(1.0, max(0.0, (cur_p - start_p) / total_span))
            st.progress(pct_done)
            st.warning(f"⚡ Extracting Pages **{cur_p} to {chunk_end}** of **{end_p}** (Auto-saving to disk so progress never resets)...")

            doc = fitz.open(TEMP_PDF_PATH)
            chunk_records = []
            for p_num in range(cur_p, chunk_end + 1):
                if p_num == 1 and total_pages_in_pdf > 1:
                    continue
                chunk_records.extend(extract_single_page(doc[p_num - 1]))
            doc.close()

            save_rows_to_cache(st.session_state.active_file_hash, chunk_records)
            gc.collect()

            if chunk_end >= end_p:
                st.session_state.is_running = False
                st.session_state.cursor_page = end_p + 1
            else:
                st.session_state.cursor_page = chunk_end + 1

            st.rerun()
        else:
            st.session_state.is_running = False
            st.rerun()

# ==============================================================================
# DISPLAY SAVED RECORDS FROM DISK CACHE + EDITABLE SHEET + EXCEL / ZIP EXPORT
# ==============================================================================
if st.session_state.active_file_hash:
    df_current = load_rows_from_cache(st.session_state.active_file_hash)
    meta = st.session_state.part_meta

    if not df_current.empty:
        if not st.session_state.is_running and st.session_state.cursor_page > st.session_state.target_end_page and st.session_state.target_end_page > 2:
            st.success(f"✅ Extraction Complete! **{len(df_current):,}** clean English voter records ready.")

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

        st.divider()

        f_col1, f_col2 = st.columns([2, 1])
        with f_col1:
            search_query = st.text_input(
                "🔍 Search Elector Name, Relation, Address, or EPIC Number:",
                placeholder="Type name, EPIC (e.g. RQN1008408), or village..."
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
            key="editable_elector_sheet"
        )

        st.divider()

        st.markdown("### 📥 Export & Download Options")
        base_name = st.session_state.active_file_name.rsplit(".", 1)[0] if st.session_state.active_file_name else f"Electoral_Roll_Part_{part_no}"
        timestamp_tag = datetime.now().strftime("%Y%m%d_%H%M")
        excel_filename = f"{base_name}_Clean_English_{timestamp_tag}.xlsx"
        zip_filename = f"{base_name}_Compressed_{timestamp_tag}.zip"

        excel_data = build_excel_bytes(edited_df)
        zip_data = build_zip_bytes(excel_data, excel_filename)

        dl_col1, dl_col2 = st.columns(2)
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

st.markdown("""
<div class="developer-footer">
    Developed by <span>Sumanth Muthamala</span> | Graduate MLC Electoral Roll Console
</div>
""", unsafe_allow_html=True)
