import streamlit as st
import pdfplumber
import fitz  # PyMuPDF for fast, low-memory page rendering
import pytesseract
from PIL import Image, ImageEnhance
import pandas as pd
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
# FIELD CLEANING & PARSING HELPERS
# ==============================================================================
def keep_english_clean(text: str) -> str:
    if not text:
        return ""
    cleaned = re.sub(r'[\u0C00-\u0C7F]+', ' ', str(text))
    cleaned = re.sub(r'[^\x20-\x7E\n]', ' ', cleaned)
    lines = [line.strip() for line in cleaned.split('\n') if line.strip()]
    joined = " ".join(lines)
    return re.sub(r'\s+', ' ', joined).strip()

def parse_relation_cell(raw_text: str) -> str:
    if not raw_text:
        return ""
    lines = [l.strip() for l in str(raw_text).split('\n') if l.strip()]
    relation_type = ""
    english_parts = []
    for line in lines:
        if re.fullmatch(r'(Father|Mother|Husband|Wife|Other)', line, re.IGNORECASE):
            relation_type = line.capitalize()
        else:
            eng = keep_english_clean(line)
            if eng and not re.fullmatch(r'(Father|Mother|Husband|Wife|Other)', eng, re.IGNORECASE):
                english_parts.append(eng)
    full_rel_name = re.sub(r'\s+', ' ', " ".join(english_parts)).strip()
    if relation_type and full_rel_name:
        return f"{full_rel_name} ({relation_type})"
    return full_rel_name

def parse_epic_ps_sl_cell(raw_text: str):
    if not raw_text:
        return "", ""
    txt = str(raw_text)
    epic_match = re.search(r'\b([A-Za-z]{3}\d{7})\b', txt)
    epic_no = epic_match.group(1).upper() if epic_match else ""
    ac_match = re.search(r'(\d{2,3}\s*-\s*[A-Za-z\(\)\s]+)', txt)
    ac_name = re.sub(r'\s+', '', ac_match.group(1)).replace('(SCO)', '(SC)') if ac_match else ""
    epic_col_val = f"{epic_no} ({ac_name})" if (epic_no and ac_name) else (epic_no or ac_name)

    ps_match = re.search(r'PS\.?\s*No\.?\s*[:\-]?\s*(\d+)', txt, re.IGNORECASE)
    if not ps_match:
        ps_inv = re.search(r'(\d+)\s*PS\.?\s*No\.?', txt, re.IGNORECASE)
        ps_no = ps_inv.group(1) if ps_inv else ""
    else:
        ps_no = ps_match.group(1)

    sl_match = re.search(r'(?:SI|Sl)\.?\s*No\.?\s*[:\-]?\s*([\d,]+)', txt, re.IGNORECASE)
    if not sl_match:
        sl_inv = re.search(r'([\d,]+)\s*(?:SI|Sl)\.?\s*No\.?', txt, re.IGNORECASE)
        ac_sl_no = sl_inv.group(1).replace(',', '') if sl_inv else ""
    else:
        ac_sl_no = sl_match.group(1).replace(',', '')

    ps_sl_parts = []
    if ps_no:
        ps_sl_parts.append(f"PS No: {ps_no}")
    if ac_sl_no:
        ps_sl_parts.append(f"Sl No: {ac_sl_no}")
    return epic_col_val, " | ".join(ps_sl_parts)

def parse_gender_cell(raw_text: str) -> str:
    txt = str(raw_text).lower()
    if "female" in txt or "స్త్రీ" in txt:
        return "Female"
    if "male" in txt or "పు" in txt:
        return "Male"
    if "third" in txt or "trans" in txt:
        return "Third Gender"
    return keep_english_clean(raw_text)

def parse_dob_cell(raw_text: str) -> str:
    cleaned = keep_english_clean(raw_text)
    dob_match = re.search(r'(\d{1,2}[\-\/\s]*[A-Za-z]{3}[\-\/\s]*\d{4})', cleaned)
    if dob_match:
        val = dob_match.group(1).replace(" ", "")
        val = re.sub(r'(\d{1,2})\-?([A-Za-z]{3})\-?(\d{4})\-?', r'\1-\2-\3', val)
        return val
    return cleaned.strip('-')

# ==============================================================================
# SCANNED PAGE GRID-CROPPED OCR ENGINE (HANDLES IMAGE-ONLY ELECTORAL ROLLS)
# ==============================================================================
def ocr_crop(img_crop: Image.Image, psm: int = 6) -> str:
    gray = img_crop.convert("L")
    gray = ImageEnhance.Contrast(gray).enhance(2.0)
    return pytesseract.image_to_string(gray, lang="eng", config=f"--psm {psm}").strip()

def parse_scanned_elector_page(page_pixmap_bytes: bytes) -> list:
    """Slices a scanned electoral roll page into its 4 elector rows and 9 data columns."""
    img = Image.open(io.BytesIO(page_pixmap_bytes))
    w, h = img.size

    # Standard CEO Telangana Landscape Form-18 Electoral Roll Grid Proportions
    # Table body spans vertically from ~19.5% to ~88.5% of page height (4 equal rows)
    row_top_pct = 0.195
    row_bot_pct = 0.885
    row_h = (row_bot_pct - row_top_pct) / 4.0

    # Horizontal column boundaries (percentages of page width)
    col_bounds = [
        (0.025, 0.068),  # Col 1: Sl.No.
        (0.068, 0.195),  # Col 2: Name of Elector
        (0.195, 0.320),  # Col 3: Father/Mother/Husband
        (0.320, 0.485),  # Col 4: Address
        (0.485, 0.578),  # Col 5: Qualification
        (0.578, 0.665),  # Col 6: Occupation
        (0.665, 0.742),  # Col 7: Date of Birth
        (0.742, 0.805),  # Col 8: Gender
        (0.805, 0.905),  # Col 9: EPIC / AC / PS No / Sl No
    ]

    page_records = []
    for r_idx in range(4):
        y1 = int((row_top_pct + r_idx * row_h) * h) + 4
        y2 = int((row_top_pct + (r_idx + 1) * row_h) * h) - 4

        # First check Sl.No. cell to skip blank slots on the last page
        sl_box = (int(col_bounds[0][0] * w) + 2, y1, int(col_bounds[0][1] * w) - 2, y2)
        sl_raw = ocr_crop(img.crop(sl_box), psm=6)
        sl_digits = re.sub(r'\D', '', sl_raw)
        if not sl_digits:
            continue

        cells = []
        for c_idx in range(1, 9):
            x1 = int(col_bounds[c_idx][0] * w) + 3
            x2 = int(col_bounds[c_idx][1] * w) - 3
            cells.append(ocr_crop(img.crop((x1, y1, x2, y2)), psm=6))

        elector_name = keep_english_clean(cells[0])
        if not elector_name and not sl_digits:
            continue

        relation_name = parse_relation_cell(cells[1])
        address = keep_english_clean(cells[2])
        qualification = keep_english_clean(cells[3])
        occupation = keep_english_clean(cells[4])
        dob = parse_dob_cell(cells[5])
        gender = parse_gender_cell(cells[6])
        epic_no, ps_sl_no = parse_epic_ps_sl_cell(cells[7])

        page_records.append({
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

    return page_records

# ==============================================================================
# HYBRID PDF PROCESSOR (VECTOR + SCANNED OCR AUTO-SWITCH)
# ==============================================================================
def process_electoral_roll_hybrid(pdf_bytes: bytes, start_page: int, end_page: int, progress_bar, status_text):
    records = []
    part_info = {"Part No": "N/A", "Mandal": "N/A", "District": "N/A"}

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    total_pdf_pages = len(doc)

    # Extract Cover Page (Page 1) Metadata via OCR or Text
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

    # Clamp page range (1-indexed user input -> 0-indexed fitz)
    p_start = max(1, start_page) - 1
    p_end = min(total_pdf_pages, end_page)
    target_indices = list(range(p_start, p_end))
    total_targets = max(1, len(target_indices))

    # Render target pages in batches and run parallel OCR
    batch_size = 8
    for b_start in range(0, len(target_indices), batch_size):
        batch_idxs = target_indices[b_start : b_start + batch_size]
        pix_payloads = []
        for idx in batch_idxs:
            # Skip Page 1 cover sheet automatically if included
            if idx == 0 and total_pdf_pages > 1:
                continue
            pix = doc[idx].get_pixmap(dpi=180)
            pix_payloads.append(pix.tobytes("png"))

        with ThreadPoolExecutor(max_workers=4) as executor:
            batch_results = list(executor.map(parse_scanned_elector_page, pix_payloads))
            for res_list in batch_results:
                records.extend(res_list)

        done_count = min(b_start + batch_size, total_targets)
        progress_bar.progress(done_count / total_targets)
        status_text.text(
            f"⚡ Processed {done_count} of {total_targets} selected pages — Extracted {len(records):,} electors so far..."
        )

    doc.close()
    progress_bar.progress(1.0)
    status_text.empty()

    df = pd.DataFrame(records)
    if not df.empty:
        df = df.drop_duplicates(subset=["Sl.No.", "Name of Elector"]).sort_values(by="Sl.No.").reset_index(drop=True)
    return df, part_info

# ==============================================================================
# EXCEL & ZIP EXPORT BUILDERS
# ==============================================================================
def build_excel_bytes(df: pd.DataFrame) -> bytes:
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Electoral_Roll")
        worksheet = writer.sheets["Electoral_Roll"]
        for idx, col in enumerate(df.columns, 1):
            max_len = max(
                df[col].astype(str).map(len).max() if not df.empty else 10,
                len(str(col))
            )
            col_letter = worksheet.cell(row=1, column=idx).column_letter
            worksheet.column_dimensions[col_letter].width = min(max_len + 4, 48)
    return output.getvalue()

def build_zip_bytes(excel_bytes: bytes, excel_filename: str) -> bytes:
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr(excel_filename, excel_bytes)
    return zip_buffer.getvalue()

# ==============================================================================
# MAIN APPLICATION UI (DIRECT ACCESS - NO LOGIN REQUIRED)
# ==============================================================================
st.markdown("""
<div class="header-banner">
    <h2>📊 Graduate MLC Electoral Roll — Scanned & Digital PDF to Editable Excel</h2>
    <p>Upload any Constituency Electoral Roll PDF (including scanned image rolls) to extract all 10 columns, edit row-wise, and download as Excel (.xlsx) or Compressed (.zip).</p>
</div>
""", unsafe_allow_html=True)

if "elector_df" not in st.session_state:
    st.session_state.elector_df = None
if "part_meta" not in st.session_state:
    st.session_state.part_meta = {}
if "last_run_sig" not in st.session_state:
    st.session_state.last_run_sig = ""

uploaded_pdf = st.file_uploader(
    "📁 Attach Electoral Roll PDF File (Supports Scanned & Digital PDFs)",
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
        run_extraction = st.button("🚀 Extract & Convert to Editable Excel", use_container_width=True)

    if run_extraction:
        if start_pg > end_pg:
            st.error("Start Page cannot be greater than End Page.")
        else:
            progress = st.progress(0)
            status = st.empty()
            df_extracted, meta = process_electoral_roll_hybrid(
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
    excel_filename = f"{base_name}_Editable_{timestamp_tag}.xlsx"
    zip_filename = f"{base_name}_Compressed_{timestamp_tag}.zip"

    excel_data = build_excel_bytes(edited_df)
    zip_data = build_zip_bytes(excel_data, excel_filename)

    dl_col1, dl_col2, dl_col3 = st.columns([1.2, 1.2, 1])
    with dl_col1:
        st.download_button(
            label=f"📗 Download Excel File (.xlsx) — {len(edited_df):,} Rows",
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
