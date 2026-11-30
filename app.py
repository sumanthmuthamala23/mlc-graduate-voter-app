import streamlit as st
import fitz  # PyMuPDF
import pytesseract
from PIL import Image, ImageEnhance, ImageOps
import pandas as pd
import numpy as np
import re
import io
import zipfile
from concurrent.futures import ThreadPoolExecutor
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
# TEXT SANITIZATION & DOMAIN-SPECIFIC ELECTORAL ROLL CLEANERS
# ==============================================================================
def clean_english_text(text: str, is_name: bool = False) -> str:
    """Removes Telugu Unicode, border line artifacts, and stray symbols."""
    if not text:
        return ""
    # Strip Telugu Unicode range
    txt = re.sub(r'[\u0C00-\u0C7F]+', ' ', str(text))
    # Keep standard printable ASCII
    txt = re.sub(r'[^\x20-\x7E\n]', ' ', txt)

    cleaned_lines = []
    for line in txt.split('\n'):
        line = line.strip()
        if not line:
            continue
        # Remove leading/trailing vertical border artifacts like |, ], [, I, l, 1 when isolated
        line = re.sub(r'^[\|\[\]\{\}\/\\]+|[\|\[\]\{\}\/\\]+$', '', line).strip()
        if is_name:
            # Strip leading noise tokens like "ROK 063" or isolated single-char border reads
            line = re.sub(r'^[A-Z]{2,4}\s+\d{2,4}\s+', '', line)
            line = re.sub(r'^[Il1\|]\s+', '', line)
            line = re.sub(r'\s+[Il1\|]$', '', line)
            # Filter out lines that are pure garbage/punctuation or mostly lowercase gibberish from Telugu OCR
            alpha_chars = [c for c in line if c.isalpha()]
            if not alpha_chars:
                continue
            # Real English names in this roll are Title Case or UPPERCASE
            upper_ratio = sum(1 for c in alpha_chars if c.isupper()) / len(alpha_chars)
            if len(alpha_chars) >= 3 and upper_ratio < 0.15:
                continue
        if line:
            cleaned_lines.append(line)

    result = re.sub(r'\s+', ' ', " ".join(cleaned_lines)).strip()
    return result

def parse_relation_clean(raw_text: str) -> str:
    """Extracts clean English relation name + (Father/Mother/Husband/Other)."""
    if not raw_text:
        return ""
    lines = [l.strip() for l in str(raw_text).split('\n') if l.strip()]
    rel_type = ""
    name_lines = []

    for line in lines:
        m_rel = re.search(r'\b(Father|Mother|Husband|Wife|Other)\b', line, re.IGNORECASE)
        if m_rel:
            rel_type = m_rel.group(1).capitalize()
            # Remove the relation keyword from the line in case it shares a line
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
    # Deduplicate repeated tokens caused by double-line reads
    tokens = full_name.split()
    dedup_tokens = []
    for t in tokens:
        if not dedup_tokens or dedup_tokens[-1].lower() != t.lower():
            dedup_tokens.append(t)
    full_name = " ".join(dedup_tokens)

    if rel_type and full_name:
        return f"{full_name} ({rel_type})"
    return full_name

def clean_address_text(raw_text: str) -> str:
    """Extracts only the top English address lines and removes bottom Telugu lines."""
    if not raw_text:
        return ""
    lines = [l.strip() for l in str(raw_text).split('\n') if l.strip()]
    eng_lines = []
    for line in lines:
        # Stop if we hit heavy Telugu script lines (the duplicate Telugu address below English)
        telugu_chars = len(re.findall(r'[\u0C00-\u0C7F]', line))
        if telugu_chars >= 2:
            break
        cleaned = clean_english_text(line, is_name=False)
        # Skip single-character OCR artifacts from Telugu below
        if len(cleaned) >= 2:
            eng_lines.append(cleaned)

    addr = re.sub(r'\s+', ' ', " ".join(eng_lines)).strip()
    # Clean common house number punctuation glitches
    addr = re.sub(r'^[Il\|]\s*-\s*', '1-', addr)
    return addr

def clean_qualification(raw_text: str) -> str:
    txt = clean_english_text(raw_text, is_name=False)
    txt = re.sub(r'^[\|\[\]Il1]\s+', '', txt).strip()
    # Normalize common OCR misreads of standard degrees
    replacements = [
        (r'\bB\s*Tech\b', 'B Tech'),
        (r'\bBtech\b', 'B Tech'),
        (r'\bBetech\b', 'B Tech'),
        (r'\bB\s*Sc\b', 'B Sc'),
        (r'\bBsc\b', 'B Sc'),
        (r'\bB\s*Com\b', 'B Com'),
        (r'\bBcom\b', 'B Com'),
        (r'\bB\s*Ed\b', 'B Ed'),
        (r'\bBed\b', 'B Ed'),
        (r'\bDegreee\b', 'Degree'),
        (r'\bDdegree\b', 'Degree'),
        (r'\bGradutation\b', 'Graduation'),
    ]
    for pat, rep in replacements:
        txt = re.sub(pat, rep, txt, flags=re.IGNORECASE)
    return txt

def clean_occupation(raw_text: str) -> str:
    txt = clean_english_text(raw_text, is_name=False)
    txt = re.sub(r'^[\|\[\]Il1]\s+', '', txt).strip()
    replacements = [
        (r'\bPraviate\b', 'Private'),
        (r'\bPrivite\b', 'Private'),
        (r'\bPrivet\b', 'Private'),
        (r'\bPreveate\b', 'Private'),
        (r'\bEmploye\b', 'Employee'),
        (r'\bEmpoylee\b', 'Employee'),
        (r'\bEmpolyee\b', 'Employee'),
        (r'\bUnemploy\b', 'Unemployed'),
        (r'\bUnemployee\b', 'Unemployed'),
        (r'\bHous\s*Wife\b', 'House Wife'),
        (r'\bHoue\s*Wife\b', 'House Wife'),
    ]
    for pat, rep in replacements:
        txt = re.sub(pat, rep, txt, flags=re.IGNORECASE)
    return txt

def clean_dob(raw_text: str) -> str:
    txt = clean_english_text(raw_text, is_name=False)
    # Match DD-MMM-YYYY even if hyphens are missing or trailing
    m = re.search(r'(\d{1,2})\s*[\-\/]?\s*([A-Za-z]{3})\s*[\-\/]?\s*(\d{4})', txt)
    if m:
        day = m.group(1).zfill(2)
        mon = m.group(2).capitalize()
        yr = m.group(3)
        return f"{day}-{mon}-{yr}"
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

    # EPIC Number: 3 uppercase letters + 7 digits
    epic_m = re.search(r'\b([A-Za-z]{3}\d{7})\b', txt)
    epic_no = epic_m.group(1).upper() if epic_m else ""
    # Fix common OCR prefix RON -> RQN
    if epic_no.startswith("RON"):
        epic_no = "RQN" + epic_no[3:]

    # Assembly Constituency cleanup (fixes "14-Madhira(SCq)" -> "114-Madhira(SC)")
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
# DYNAMIC LINE-DETECTED TABLE CELL EXTRACTION (PREVENTS BORDER BLEED & SHIFT)
# ==============================================================================
def detect_grid_lines(gray_img: np.ndarray):
    """Detects exact vertical and horizontal black table grid lines in the rendered page."""
    h, w = gray_img.shape
    # Binarize dark lines
    binary = (gray_img < 140).astype(np.uint8)

    # Horizontal projection to find row dividers
    row_sums = binary.sum(axis=1)
    h_lines = np.where(row_sums > w * 0.65)[0]

    # Group consecutive pixels into single line centers
    def group_lines(indices, min_gap=15):
        if len(indices) == 0:
            return []
        groups = [[indices[0]]]
        for idx in indices[1:]:
            if idx - groups[-1][-1] <= min_gap:
                groups[-1].append(idx)
            else:
                groups.append([idx])
        return [int(np.mean(g)) for g in groups]

    y_lines = group_lines(h_lines, min_gap=20)

    # Vertical projection within the table vertical span
    if len(y_lines) >= 3:
        y_top, y_bot = y_lines[0], y_lines[-1]
        table_slice = binary[y_top:y_bot, :]
        col_sums = table_slice.sum(axis=0)
        v_lines = np.where(col_sums > (y_bot - y_top) * 0.65)[0]
        x_lines = group_lines(v_lines, min_gap=15)
    else:
        x_lines = []

    return x_lines, y_lines

def ocr_cell_clean(pil_crop: Image.Image, psm: int = 6) -> str:
    # Add white border padding so Tesseract never hallucinates edge artifacts
    padded = ImageOps.expand(pil_crop, border=8, fill=255)
    enhanced = ImageEnhance.Contrast(padded).enhance(2.2)
    return pytesseract.image_to_string(enhanced, lang="eng", config=f"--psm {psm}").strip()

def extract_page_records(page_data: tuple) -> list:
    """Extracts all elector rows from a single PDF page using native vector words or line-detected OCR."""
    page_idx, pdf_bytes = page_data
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    page = doc[page_idx]

    # Render at 220 DPI for crisp character recognition
    pix = page.get_pixmap(dpi=220, colorspace=fitz.csGRAY)
    img = Image.open(io.BytesIO(pix.tobytes("png")))
    w, h = img.size
    gray_np = np.array(img)

    x_lines, y_lines = detect_grid_lines(gray_np)

    # Validate detected grid (expecting 11 vertical lines for 10 columns, and >= 4 horizontal lines)
    if len(x_lines) >= 10:
        # Take the 11 main table vertical borders
        x_cols = x_lines[:11]
    else:
        # Fallback calibrated ratios if border lines are faint
        ratios = [0.026, 0.066, 0.193, 0.317, 0.483, 0.576, 0.663, 0.740, 0.803, 0.903, 0.974]
        x_cols = [int(r * w) for r in ratios]

    # Identify the 4 elector data rows (skipping the top header rows)
    data_row_bounds = []
    if len(y_lines) >= 6:
        # In CEO Telangana rolls, the last 4 intervals between horizontal lines are the 4 elector rows
        for i in range(len(y_lines) - 4, len(y_lines)):
            y1, y2 = y_lines[i - 1], y_lines[i]
            if (y2 - y1) > int(h * 0.10):
                data_row_bounds.append((y1, y2))

    if not data_row_bounds:
        row_top = int(0.198 * h)
        row_bot = int(0.882 * h)
        step = (row_bot - row_top) // 4
        data_row_bounds = [(row_top + i * step, row_top + (i + 1) * step) for i in range(4)]

    # Check if native embedded vector words exist on this page
    native_words = page.get_text("words")  # (x0, y0, x1, y1, word, block, line, word_no)
    scale_x = w / page.rect.width
    scale_y = h / page.rect.height
    has_native = len(native_words) > 40

    records = []
    margin_x = 6
    margin_y = 5

    for (y1, y2) in data_row_bounds:
        cy1 = y1 + margin_y
        cy2 = y2 - margin_y
        if cy2 <= cy1:
            continue

        def get_cell_text(col_idx: int, top_only: bool = False) -> str:
            cx1 = x_cols[col_idx] + margin_x
            cx2 = x_cols[col_idx + 1] - margin_x
            cell_y2 = cy1 + int((cy2 - cy1) * 0.56) if top_only else cy2

            if has_native:
                cell_words = [
                    w_item for w_item in native_words
                    if (w_item[0] * scale_x) >= (cx1 - 2)
                    and (w_item[2] * scale_x) <= (cx2 + 2)
                    and (w_item[1] * scale_y) >= (cy1 - 2)
                    and (w_item[3] * scale_y) <= (cell_y2 + 2)
                ]
                if cell_words:
                    cell_words.sort(key=lambda item: (round(item[1], 1), item[0]))
                    return " ".join(item[4] for item in cell_words)

            crop_img = img.crop((cx1, cy1, cx2, cell_y2))
            return ocr_cell_clean(crop_img, psm=6)

        # Col 0: Sl.No.
        sl_raw = get_cell_text(0, top_only=False)
        sl_digits = re.sub(r'\D', '', sl_raw)
        if not sl_digits:
            continue

        # Col 1: Name of Elector (Top half is pure English; bottom half is Telugu)
        name_raw = get_cell_text(1, top_only=True)
        elector_name = clean_english_text(name_raw, is_name=True)
        if not elector_name:
            # Retry full cell if name wrapped lower
            elector_name = clean_english_text(get_cell_text(1, top_only=False), is_name=True)
        if not elector_name:
            continue

        # Col 2: Father/Mother/Husband (Top has English name, bottom has Father/Husband tag)
        rel_raw = get_cell_text(2, top_only=False)
        relation_name = parse_relation_clean(rel_raw)

        # Col 3: Address (Top half is English address, bottom half is Telugu duplicate)
        addr_raw = get_cell_text(3, top_only=True)
        address = clean_address_text(addr_raw)
        if not address:
            address = clean_address_text(get_cell_text(3, top_only=False))

        # Col 4: Qualification
        qual_raw = get_cell_text(4, top_only=True)
        qualification = clean_qualification(qual_raw)

        # Col 5: Occupation
        occ_raw = get_cell_text(5, top_only=True)
        occupation = clean_occupation(occ_raw)

        # Col 6: Date of Birth
        dob_raw = get_cell_text(6, top_only=True)
        dob = clean_dob(dob_raw)

        # Col 7: Gender
        gen_raw = get_cell_text(7, top_only=True)
        gender = clean_gender(gen_raw)

        # Col 8: EPIC Number, AC Name, PS No., Sl. No.
        epic_raw = get_cell_text(8, top_only=False)
        epic_no, ps_sl_no = parse_epic_and_ps(epic_raw)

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

    doc.close()
    return records

# ==============================================================================
# PARALLEL PDF BATCH ORCHESTRATOR
# ==============================================================================
def process_electoral_roll_pdf(pdf_bytes: bytes, start_page: int, end_page: int, progress_bar, status_text):
    records = []
    part_info = {"Part No": "N/A", "Mandal": "N/A", "District": "N/A"}

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    total_pdf_pages = len(doc)

    # Extract Cover Page Metadata
    if total_pdf_pages > 0:
        p1_text = doc[0].get_text() or ""
        if len(p1_text.strip()) < 30:
            pix1 = doc[0].get_pixmap(dpi=150)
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

    p_start = max(1, start_page) - 1
    p_end = min(total_pdf_pages, end_page)
    target_indices = [idx for idx in range(p_start, p_end) if not (idx == 0 and total_pdf_pages > 1)]
    total_targets = max(1, len(target_indices))

    batch_size = 12
    for b_start in range(0, len(target_indices), batch_size):
        batch_idxs = target_indices[b_start : b_start + batch_size]
        tasks = [(idx, pdf_bytes) for idx in batch_idxs]

        with ThreadPoolExecutor(max_workers=4) as executor:
            for page_recs in executor.map(extract_page_records, tasks):
                records.extend(page_recs)

        done_count = min(b_start + batch_size, total_targets)
        progress_bar.progress(done_count / total_targets)
        status_text.text(
            f"⚡ Extracted {len(records):,} clean English records ({done_count} of {total_targets} pages processed)..."
        )

    progress_bar.progress(1.0)
    status_text.empty()

    df = pd.DataFrame(records)
    if not df.empty:
        df = df.drop_duplicates(subset=["Sl.No.", "Name of Elector"]).sort_values(by="Sl.No.").reset_index(drop=True)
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

        # Clean Arial/Calibri styling so Excel renders crisp English fonts with zero overlap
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
# MAIN APPLICATION UI (DIRECT UNLIMITED ACCESS)
# ==============================================================================
st.markdown("""
<div class="header-banner">
    <h2>📊 Graduate MLC Electoral Roll — Clean English Excel Converter</h2>
    <p>Extracts clean, error-free English rows from Constituency Electoral Roll PDFs with live row-wise editing and Excel (.xlsx) / Compressed (.zip) download.</p>
</div>
""", unsafe_allow_html=True)

if "elector_df" not in st.session_state:
    st.session_state.elector_df = None
if "part_meta" not in st.session_state:
    st.session_state.part_meta = {}

uploaded_pdf = st.file_uploader(
    "📁 Attach Electoral Roll PDF File (Unlimited Pages Supported)",
    type=["pdf"],
    key="electoral_roll_pdf_uploader"
)

if uploaded_pdf is not None:
    pdf_raw_bytes = uploaded_pdf.getvalue()
    with fitz.open(stream=pdf_raw_bytes, filetype="pdf") as tmp_doc:
        total_pages_in_pdf = len(tmp_doc)

    st.info(f"📄 Loaded **{uploaded_pdf.name}** ({total_pages_in_pdf} Pages detected).")

    col_p1, col_p2, col_btn = st.columns([1, 1, 1.5])
    with col_p1:
        start_pg = st.number_input("Start Page", min_value=1, max_value=total_pages_in_pdf, value=2 if total_pages_in_pdf > 1 else 1)
    with col_p2:
        end_pg = st.number_input("End Page", min_value=1, max_value=total_pages_in_pdf, value=total_pages_in_pdf)
    with col_btn:
        st.write("")
        st.write("")
        run_extraction = st.button("🚀 Extract & Convert to Clean Excel", use_container_width=True)

    if run_extraction:
        if start_pg > end_pg:
            st.error("Start Page cannot be greater than End Page.")
        else:
            progress = st.progress(0)
            status = st.empty()
            df_extracted, meta = process_electoral_roll_pdf(
                pdf_raw_bytes,
                int(start_pg),
                int(end_pg),
                progress,
                status
            )
            st.session_state.elector_df = df_extracted
            st.session_state.part_meta = meta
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
        if st.button("🔄 Clear & Reset Sheet", use_container_width=True):
            st.session_state.elector_df = None
            st.rerun()

elif st.session_state.elector_df is not None and st.session_state.elector_df.empty:
    st.warning("⚠️ No elector rows could be read in the selected page range. Please verify the pages contain the standard 10-column electoral roll table.")

st.markdown("""
<div class="developer-footer">
    Developed by <span>Sumanth Muthamala</span> | Graduate MLC Electoral Roll Console
</div>
""", unsafe_allow_html=True)
