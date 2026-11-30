import streamlit as st
import fitz  # PyMuPDF
import pytesseract
from PIL import Image, ImageEnhance, ImageOps
import pandas as pd
import numpy as np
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

# ==============================================================================
# CLEAN ENGLISH TEXT & FIELD SANITIZATION
# ==============================================================================
def strip_telugu_and_noise(text: str) -> str:
    if not text:
        return ""
    # Remove Telugu Unicode block (\u0C00-\u0C7F)
    txt = re.sub(r'[\u0C00-\u0C7F]+', ' ', str(text))
    # Keep printable ASCII and newlines
    txt = re.sub(r'[^\x20-\x7E\n]', ' ', txt)
    lines = []
    for line in txt.split('\n'):
        line = re.sub(r'^[\|\[\]\{\}\/\\]+|[\|\[\]\{\}\/\\]+$', '', line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)

def clean_elector_name(raw_text: str) -> str:
    txt = strip_telugu_and_noise(raw_text)
    valid_lines = []
    for line in txt.split('\n'):
        line = line.strip()
        # Filter out stray single-character border reads or pure punctuation
        line = re.sub(r'^[Il1\|]\s+|\s+[Il1\|]$', '', line).strip()
        alpha = [c for c in line if c.isalpha()]
        if not alpha:
            continue
        # English names in CEO rolls are capitalized (Title Case or UPPERCASE)
        upper_ratio = sum(1 for c in alpha if c.isupper()) / len(alpha)
        if len(alpha) >= 2 and upper_ratio >= 0.15:
            valid_lines.append(line)

    full = re.sub(r'\s+', ' ', " ".join(valid_lines)).strip()
    return full

def clean_relation_name(raw_text: str) -> str:
    txt = strip_telugu_and_noise(raw_text)
    rel_type = ""
    name_parts = []
    for line in txt.split('\n'):
        line = line.strip()
        if not line:
            continue
        m_rel = re.search(r'\b(Father|Mother|Husband|Wife|Other)\b', line, re.IGNORECASE)
        if m_rel:
            rel_type = m_rel.group(1).capitalize()
            rem = re.sub(r'\b(Father|Mother|Husband|Wife|Other)\b', '', line, flags=re.IGNORECASE).strip()
            if rem:
                c = clean_elector_name(rem)
                if c:
                    name_parts.append(c)
        else:
            c = clean_elector_name(line)
            if c:
                name_parts.append(c)

    full = re.sub(r'\s+', ' ', " ".join(name_parts)).strip()
    # Deduplicate adjacent repeated words
    tokens = full.split()
    dedup = []
    for t in tokens:
        if not dedup or dedup[-1].lower() != t.lower():
            dedup.append(t)
    full = " ".join(dedup)
    return f"{full} ({rel_type})" if (rel_type and full) else full

def clean_address(raw_text: str) -> str:
    if not raw_text:
        return ""
    eng_lines = []
    for line in str(raw_text).split('\n'):
        line = line.strip()
        if not line:
            continue
        # Stop at the duplicate Telugu address block below the English address
        if len(re.findall(r'[\u0C00-\u0C7F]', line)) >= 2:
            break
        cleaned = strip_telugu_and_noise(line).replace('\n', ' ').strip()
        if len(cleaned) >= 2:
            eng_lines.append(cleaned)
    addr = re.sub(r'\s+', ' ', " ".join(eng_lines)).strip()
    return re.sub(r'^[Il\|]\s*-\s*', '1-', addr)

def clean_qualification(raw_text: str) -> str:
    txt = strip_telugu_and_noise(raw_text).replace('\n', ' ').strip()
    txt = re.sub(r'^[\|\[\]Il1]\s+', '', txt).strip()
    for pat, rep in [
        (r'\bB\s*Tech\b|\bBtech\b|\bBetech\b|\bBteach\b', 'B Tech'),
        (r'\bB\s*Sc\b|\bBsc\b', 'B Sc'),
        (r'\bB\s*Com\b|\bBcom\b', 'B Com'),
        (r'\bB\s*Ed\b|\bBed\b', 'B Ed'),
        (r'\bDegreee\b|\bDdegree\b|\bDergee\b|\bDeegree\b', 'Degree'),
        (r'\bGradutation\b|\bGraduations\b', 'Graduation'),
    ]:
        txt = re.sub(pat, rep, txt, flags=re.IGNORECASE)
    return re.sub(r'\s+', ' ', txt).strip()

def clean_occupation(raw_text: str) -> str:
    txt = strip_telugu_and_noise(raw_text).replace('\n', ' ').strip()
    txt = re.sub(r'^[\|\[\]Il1]\s+', '', txt).strip()
    for pat, rep in [
        (r'\bPraviate\b|\bPrivite\b|\bPrivet\b|\bPreveate\b|\bPravite\b|\bPrivat\b', 'Private'),
        (r'\bEmploye\b|\bEmpoylee\b|\bEmpolyee\b|\bEmploee\b|\bEmply\b', 'Employee'),
        (r'\bUnemploy\b|\bUnemployee\b', 'Unemployed'),
        (r'\bHous\s*Wife\b|\bHoue\s*Wife\b|\bHose\s*Wife\b', 'House Wife'),
        (r'\bFormar\b|\bFramar\b', 'Farmer'),
    ]:
        txt = re.sub(pat, rep, txt, flags=re.IGNORECASE)
    return re.sub(r'\s+', ' ', txt).strip()

def clean_dob(raw_text: str) -> str:
    txt = strip_telugu_and_noise(raw_text).replace('\n', ' ').strip()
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
    return ""

def parse_epic_and_ps(raw_text: str):
    txt = strip_telugu_and_noise(raw_text).replace('\n', ' ')
    # EPIC Number: 3 letters + 7 digits (e.g. SLP0993386, BBQ2692077, RQN1008408)
    epic_m = re.search(r'\b([A-Za-z]{3}\d{7})\b', txt)
    epic_no = epic_m.group(1).upper() if epic_m else ""
    if epic_no.startswith("RON"):
        epic_no = "RQN" + epic_no[3:]
    if epic_no.startswith("SPL"):
        epic_no = "SLP" + epic_no[3:]

    # Assembly Constituency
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

    epic_col = f"{epic_no} ({ac_name})" if (epic_no and ac_name) else (epic_no or ac_name)

    # PS No. and Sl. No.
    ps_no = ""
    ps_m = re.search(r'PS\.?\s*No\.?\s*[:\-]?\s*(\d+)', txt, re.IGNORECASE)
    if ps_m:
        ps_no = ps_m.group(1)
    else:
        ps_inv = re.search(r'\b(\d{1,3})\s*PS\.?\s*No\.?', txt, re.IGNORECASE)
        if ps_inv:
            ps_no = ps_inv.group(1)

    sl_no = ""
    sl_m = re.search(r'(?:SI|Sl)\.?\s*No\.?\s*[:\-]?\s*([\d,\.]+)', txt, re.IGNORECASE)
    if sl_m:
        sl_no = sl_m.group(1).replace(',', '').replace('.', '')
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
# DYNAMIC ROW-ANCHORED TABLE EXTRACTION (VECTOR FIRST + FAST OCR FALLBACK)
# ==============================================================================
def detect_table_grid(page: fitz.Page):
    """Finds exact X column borders and Y row dividers using PDF vector drawings or fast grayscale projection."""
    pw, ph = page.rect.width, page.rect.height
    drawings = page.get_drawings()

    v_coords = []
    h_coords = []
    for d in drawings:
        rect = d.get("rect")
        if not rect:
            continue
        rw = rect.width
        rh = rect.height
        # Vertical table border line
        if rw < 3.0 and rh > ph * 0.45:
            v_coords.append(round((rect.x0 + rect.x1) / 2.0, 1))
        # Horizontal table border line
        if rh < 3.0 and rw > pw * 0.65:
            h_coords.append(round((rect.y0 + rect.y1) / 2.0, 1))

    def cluster(vals, tol=4.0):
        if not vals:
            return []
        vals = sorted(vals)
        groups = [[vals[0]]]
        for v in vals[1:]:
            if v - groups[-1][-1] <= tol:
                groups[-1].append(v)
            else:
                groups.append([v])
        return [sum(g) / len(g) for g in groups]

    x_lines = cluster(v_coords, tol=5.0)
    y_lines = cluster(h_coords, tol=5.0)

    # Filter y_lines to the main table region (between 10% and 92% of page height)
    y_lines = [y for y in y_lines if 0.08 * ph <= y <= 0.92 * ph]

    # Calibrated fallback ratios for CEO Telangana Landscape Form-18 Rolls
    if len(x_lines) < 10:
        ratios = [0.025, 0.066, 0.193, 0.317, 0.483, 0.576, 0.663, 0.740, 0.803, 0.903, 0.974]
        x_lines = [r * pw for r in ratios]

    # Extract the data row intervals (each row is ~16-18% of page height)
    row_intervals = []
    for i in range(len(y_lines) - 1):
        y1, y2 = y_lines[i], y_lines[i + 1]
        if (y2 - y1) > 0.11 * ph:
            row_intervals.append((y1, y2))

    if not row_intervals:
        row_top = 0.198 * ph
        row_bot = 0.882 * ph
        step = (row_bot - row_top) / 4.0
        row_intervals = [(row_top + i * step, row_top + (i + 1) * step) for i in range(4)]

    return x_lines, row_intervals

def extract_page_electors(page: fitz.Page) -> list:
    pw, ph = page.rect.width, page.rect.height
    x_cols, row_intervals = detect_table_grid(page)

    all_words = page.get_text("words")
    # Check if words exist inside the elector table rows
    y_min_table = row_intervals[0][0]
    y_max_table = row_intervals[-1][1]
    body_words = [w for w in all_words if y_min_table <= w[1] <= y_max_table]
    has_vector_table = len(body_words) >= 12

    rendered_img = None
    scale_x = scale_y = 1.0
    if not has_vector_table:
        pix = page.get_pixmap(dpi=160, colorspace=fitz.csGRAY)
        rendered_img = Image.open(io.BytesIO(pix.tobytes("png")))
        scale_x = rendered_img.width / pw
        scale_y = rendered_img.height / ph

    records = []
    for (y1, y2) in row_intervals:
        cy1 = y1 + 1.5
        cy2 = y2 - 1.5

        def get_cell(col_idx: int, top_fraction: float = 1.0) -> str:
            cx1 = x_cols[col_idx] + 1.5
            cx2 = x_cols[col_idx + 1] - 1.5
            cell_y2 = cy1 + (cy2 - cy1) * top_fraction

            if has_vector_table:
                words = [
                    w for w in body_words
                    if ((w[0] + w[2]) / 2.0) >= cx1
                    and ((w[0] + w[2]) / 2.0) <= cx2
                    and ((w[1] + w[3]) / 2.0) >= cy1
                    and ((w[1] + w[3]) / 2.0) <= cell_y2
                ]
                if not words:
                    return ""
                words.sort(key=lambda item: (round(item[1] / 5.0), item[0]))
                lines_out = []
                cur_y = round(words[0][1] / 5.0)
                cur_line = []
                for w in words:
                    wy = round(w[1] / 5.0)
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
                    max(0, int(cx1 * scale_x)),
                    max(0, int(cy1 * scale_y)),
                    min(rendered_img.width, int(cx2 * scale_x)),
                    min(rendered_img.height, int(cell_y2 * scale_y))
                )
                crop = ImageOps.expand(rendered_img.crop(box), border=6, fill=255)
                crop = ImageEnhance.Contrast(crop).enhance(2.1)
                return pytesseract.image_to_string(crop, lang="eng", config="--psm 6").strip()

        # Column 0: Sl.No.
        sl_raw = get_cell(0, top_fraction=1.0)
        sl_digits = re.sub(r'\D', '', sl_raw)
        if not sl_digits:
            continue

        # Column 1: Name of Elector (English is in the top 55% of the cell)
        elector_name = clean_elector_name(get_cell(1, top_fraction=0.58))
        if not elector_name:
            elector_name = clean_elector_name(get_cell(1, top_fraction=1.0))
        if not elector_name:
            continue

        # Column 2: Name of Father / Mother / Husband
        relation_name = clean_relation_name(get_cell(2, top_fraction=1.0))

        # Column 3: Address (English address is in top 55% of cell)
        address = clean_address(get_cell(3, top_fraction=0.58))
        if not address:
            address = clean_address(get_cell(3, top_fraction=1.0))

        # Column 4: Qualification
        qualification = clean_qualification(get_cell(4, top_fraction=0.60))

        # Column 5: Occupation
        occupation = clean_occupation(get_cell(5, top_fraction=0.60))

        # Column 6: Date of Birth
        dob = clean_dob(get_cell(6, top_fraction=0.65))

        # Column 7: Gender
        gender = clean_gender(get_cell(7, top_fraction=1.0))

        # Column 8: EPIC Number of AC & PS No. / Sl. No.
        epic_no, ps_sl_no = parse_epic_and_ps(get_cell(8, top_fraction=1.0))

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

def extract_full_roll_fast(pdf_bytes: bytes, progress_bar, status_text):
    """Extracts Page 2 to Last Page in a single fast pass."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    total_pages = len(doc)

    # Extract Cover Page (Page 1) Summary Metadata
    part_info = {"Part No": "N/A", "Mandal": "N/A", "District": "N/A", "Expected Total": 0}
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
        tot_m = re.search(r'Total\s+(\d[\d,]*)', p1_text, re.IGNORECASE)
        if tot_m:
            part_info["Expected Total"] = int(tot_m.group(1).replace(',', ''))

    # Extract Page 2 to Last Page (0-indexed: 1 to total_pages - 1)
    start_idx = 1 if total_pages > 1 else 0
    target_count = max(1, total_pages - start_idx)
    records = []

    for i, page_idx in enumerate(range(start_idx, total_pages)):
        records.extend(extract_page_electors(doc[page_idx]))
        if i % 8 == 0 or i == target_count - 1:
            progress_bar.progress((i + 1) / target_count)
            status_text.text(f"⚡ Extracted {len(records):,} electors (Page {page_idx + 1} of {total_pages})...")

    doc.close()
    progress_bar.progress(1.0)
    status_text.empty()

    df = pd.DataFrame(records)
    if not df.empty:
        df = df.drop_duplicates(subset=["Sl.No."]).sort_values(by="Sl.No.").reset_index(drop=True)
    return df, part_info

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
# MAIN APPLICATION UI (SIMPLE, ONE-CLICK EXTRACTION FROM PAGE 2 TO LAST PAGE)
# ==============================================================================
st.markdown("""
<div class="header-banner">
    <h2>📊 Graduate MLC Electoral Roll — PDF to Clean English Excel Converter</h2>
    <p>Upload any Constituency Electoral Roll PDF to automatically extract all rows from Page 2 to the last page into a clean, editable English spreadsheet.</p>
</div>
""", unsafe_allow_html=True)

if "elector_df" not in st.session_state:
    st.session_state.elector_df = None
if "part_meta" not in st.session_state:
    st.session_state.part_meta = {}
if "processed_sig" not in st.session_state:
    st.session_state.processed_sig = ""

uploaded_pdf = st.file_uploader(
    "📁 Attach Electoral Roll PDF File (Automatically Extracts Page 2 to Last Page)",
    type=["pdf"],
    key="electoral_roll_pdf_uploader"
)

if uploaded_pdf is not None:
    sig = f"{uploaded_pdf.name}_{uploaded_pdf.size}"
    if st.session_state.processed_sig != sig:
        progress = st.progress(0)
        status = st.empty()
        df_res, meta_res = extract_full_roll_fast(uploaded_pdf.getvalue(), progress, status)
        st.session_state.elector_df = df_res
        st.session_state.part_meta = meta_res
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

    # Verify Serial Number Sequence Integrity
    max_sl = int(df_current["Sl.No."].max())
    expected_set = set(range(1, max_sl + 1))
    actual_set = set(df_current["Sl.No."].astype(int).tolist())
    missing_sl = sorted(list(expected_set - actual_set))
    if not missing_sl:
        st.success(f"✅ Verified 100% Serial Continuity: All Sl.No. 1 to {max_sl:,} extracted cleanly in order.")
    else:
        st.info(f"ℹ️ Extracted {total_electors:,} rows (Sl.No. 1 to {max_sl:,}). Missing Sl.No. if any: {missing_sl[:15]}")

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
    st.warning("⚠️ No elector rows could be detected in this PDF. Please verify it is a valid Graduate MLC Electoral Roll PDF.")

st.markdown("""
<div class="developer-footer">
    Developed by <span>Sumanth Muthamala</span> | Graduate MLC Electoral Roll Console
</div>
""", unsafe_allow_html=True)
