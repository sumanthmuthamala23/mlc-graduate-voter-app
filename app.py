import streamlit as st
import pdfplumber
import pandas as pd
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
# MODULAR TEXT CLEANING & FIELD PARSING UTILITIES
# ==============================================================================
def keep_english_clean(text: str) -> str:
    """Strips Telugu Unicode characters and normalizes whitespace while preserving English text."""
    if not text:
        return ""
    # Remove Telugu Unicode block (\u0C00-\u0C7F) and stray OCR symbols
    cleaned = re.sub(r'[\u0C00-\u0C7F]+', ' ', str(text))
    cleaned = re.sub(r'[^\x20-\x7E\n]', ' ', cleaned)
    lines = [line.strip() for line in cleaned.split('\n') if line.strip()]
    joined = " ".join(lines)
    return re.sub(r'\s+', ' ', joined).strip()

def parse_relation_cell(raw_text: str) -> str:
    """Extracts clean English Father/Mother/Husband name and relation tag."""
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
    """Parses Column 9 into EPIC Number of AC (if any), PS No., and Sl. No."""
    if not raw_text:
        return "", ""
    
    txt = str(raw_text)
    
    # Extract EPIC Number (3 letters + 7 digits, e.g., RQN1008408, FGZ2484350)
    epic_match = re.search(r'\b([A-Za-z]{3}\d{7})\b', txt)
    epic_no = epic_match.group(1).upper() if epic_match else ""
    
    # Extract Assembly Constituency if present (e.g., 114-Madhira(SC))
    ac_match = re.search(r'(\d{2,3}\s*-\s*[A-Za-z\(\)\s]+)', txt)
    ac_name = re.sub(r'\s+', '', ac_match.group(1)).replace('(SCO)', '(SC)') if ac_match else ""
    
    epic_col_val = f"{epic_no} ({ac_name})" if (epic_no and ac_name) else (epic_no or ac_name)
    
    # Extract PS No. and Sl. No.
    ps_match = re.search(r'PS\.?\s*No\.?\s*[:\-]?\s*(\d+)', txt, re.IGNORECASE)
    if not ps_match:
        # Handle inverted OCR layout like "106\nPS.No."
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
    """Standardizes Gender to Male / Female / Third Gender."""
    txt = str(raw_text).lower()
    if "female" in txt or "స్త్రీ" in txt:
        return "Female"
    if "male" in txt or "పు" in txt:
        return "Male"
    if "third" in txt or "trans" in txt:
        return "Third Gender"
    return keep_english_clean(raw_text)

def parse_dob_cell(raw_text: str) -> str:
    """Extracts and cleans Date of Birth (e.g., 01-Jun-1996)."""
    cleaned = keep_english_clean(raw_text)
    dob_match = re.search(r'(\d{1,2}[\-\/\s]*[A-Za-z]{3}[\-\/\s]*\d{4})', cleaned)
    if dob_match:
        val = dob_match.group(1).replace(" ", "")
        # Normalize formats like 04-Nov1989- -> 04-Nov-1989
        val = re.sub(r'(\d{1,2})\-?([A-Za-z]{3})\-?(\d{4})\-?', r'\1-\2-\3', val)
        return val
    return cleaned.strip('-')

# ==============================================================================
# CORE PDF ELECTORAL ROLL EXTRACTION ENGINE
# ==============================================================================
def extract_electoral_roll_pdf(pdf_bytes: bytes, progress_bar=None, status_text=None):
    """Parses all pages of the Electoral Roll PDF into structured rows."""
    records = []
    part_info = {"Constituency": "", "Part No": "", "Polling Station": "", "Mandal": "", "District": ""}

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        total_pages = len(pdf.pages)

        # Extract Part Metadata from Page 1
        if total_pages > 0:
            p1_text = pdf.pages[0].extract_text() or ""
            part_m = re.search(r'Part\s*No\.?\s*[:\-]?\s*(\d+)', p1_text, re.IGNORECASE)
            if part_m:
                part_info["Part No"] = part_m.group(1)
            mandal_m = re.search(r'Mandal\(s\)\s*[:\-]?\s*([A-Za-z\s]+)', p1_text, re.IGNORECASE)
            if mandal_m:
                part_info["Mandal"] = mandal_m.group(1).strip().split('\n')[0]
            dist_m = re.search(r'District\s*[:\-]?\s*([A-Za-z\s]+)', p1_text, re.IGNORECASE)
            if dist_m:
                part_info["District"] = dist_m.group(1).strip().split('\n')[0]

        # Process Elector Pages (Page 2 onwards)
        for idx, page in enumerate(pdf.pages):
            if progress_bar and idx % 5 == 0:
                progress_bar.progress((idx + 1) / total_pages)
            if status_text and idx % 10 == 0:
                status_text.text(f"⏳ Scanning Page {idx + 1} of {total_pages} ({len(records):,} electors extracted)...")

            tables = page.extract_tables()
            for table in tables:
                for row in table:
                    if not row or len(row) < 9:
                        continue
                    
                    sl_raw = str(row[0] or "").strip()
                    # Verify row starts with a numeric Serial Number (skips header rows 1..10)
                    if not sl_raw.isdigit():
                        continue
                    if sl_raw == "1" and str(row[1] or "").strip() == "2":
                        continue

                    sl_no = int(sl_raw)
                    elector_name = keep_english_clean(row[1])
                    relation_name = parse_relation_cell(row[2])
                    address = keep_english_clean(row[3])
                    qualification = keep_english_clean(row[4])
                    occupation = keep_english_clean(row[5])
                    dob = parse_dob_cell(row[6])
                    gender = parse_gender_cell(row[7])
                    epic_no, ps_sl_no = parse_epic_ps_sl_cell(row[8])

                    records.append({
                        "Sl.No.": sl_no,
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

        if progress_bar:
            progress_bar.progress(1.0)
        if status_text:
            status_text.empty()

    df = pd.DataFrame(records)
    if not df.empty:
        df = df.sort_values(by="Sl.No.").reset_index(drop=True)
    return df, part_info

# ==============================================================================
# EXCEL & ZIP EXPORT BUILDERS
# ==============================================================================
def build_excel_bytes(df: pd.DataFrame) -> bytes:
    """Creates a clean, formatted .xlsx file in memory."""
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Electoral_Roll")
        worksheet = writer.sheets["Electoral_Roll"]
        
        # Auto-adjust column widths for clean readability
        for idx, col in enumerate(df.columns, 1):
            max_len = max(
                df[col].astype(str).map(len).max() if not df.empty else 10,
                len(str(col))
            )
            col_letter = worksheet.cell(row=1, column=idx).column_letter
            worksheet.column_dimensions[col_letter].width = min(max_len + 4, 48)
            
    return output.getvalue()

def build_zip_bytes(excel_bytes: bytes, excel_filename: str) -> bytes:
    """Compresses the Excel file into a lightweight .zip archive."""
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr(excel_filename, excel_bytes)
    return zip_buffer.getvalue()

# ==============================================================================
# MAIN APPLICATION UI (DIRECT UNLIMITED ACCESS - NO LOGIN REQUIRED)
# ==============================================================================
st.markdown("""
<div class="header-banner">
    <h2>📊 Graduate MLC Electoral Roll — PDF to Editable Excel Converter</h2>
    <p>Upload any Constituency Part PDF to extract, inspect, edit row-wise in real time, and download as Excel (.xlsx) or Compressed (.zip).</p>
</div>
""", unsafe_allow_html=True)

# Session state storage for extracted dataframe
if "elector_df" not in st.session_state:
    st.session_state.elector_df = None
if "part_meta" not in st.session_state:
    st.session_state.part_meta = {}
if "uploaded_pdf_name" not in st.session_state:
    st.session_state.uploaded_pdf_name = ""

# 1. File Uploader Section
uploaded_pdf = st.file_uploader(
    "📁 Attach Electoral Roll PDF File (Unlimited Pages Supported)",
    type=["pdf"],
    key="electoral_roll_pdf_uploader"
)

if uploaded_pdf is not None:
    file_id = f"{uploaded_pdf.name}_{uploaded_pdf.size}"
    if st.session_state.uploaded_pdf_name != file_id:
        progress = st.progress(0)
        status = st.empty()
        df_extracted, meta = extract_electoral_roll_pdf(
            uploaded_pdf.getvalue(), 
            progress_bar=progress, 
            status_text=status
        )
        st.session_state.elector_df = df_extracted
        st.session_state.part_meta = meta
        st.session_state.uploaded_pdf_name = file_id
        st.rerun()

# 2. Interactive Editable Table & Export Controls
if st.session_state.elector_df is not None and not st.session_state.elector_df.empty:
    df_current = st.session_state.elector_df
    meta = st.session_state.part_meta

    # Summary Metrics Bar
    m1, m2, m3, m4, m5 = st.columns(5)
    total_electors = len(df_current)
    male_count = len(df_current[df_current["Male / Female / Third Gender"] == "Male"])
    female_count = len(df_current[df_current["Male / Female / Third Gender"] == "Female"])
    part_no = meta.get("Part No", "N/A")
    mandal_name = meta.get("Mandal", "N/A")

    m1.metric("Total Electors", f"{total_electors:,}")
    m2.metric("Male Voters", f"{male_count:,}")
    m3.metric("Female Voters", f"{female_count:,}")
    m4.metric("Part Number", f"{part_no}")
    m5.metric("Mandal", f"{mandal_name}")

    st.divider()

    # Quick Search & Filter Controls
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
    
    # Live Editable Spreadsheet
    edited_df = st.data_editor(
        view_df,
        use_container_width=True,
        height=540,
        num_rows="dynamic",
        key="editable_elector_sheet"
    )

    # Sync edits back if unfiltered
    if not search_query.strip() and gender_filter == "All":
        st.session_state.elector_df = edited_df

    st.divider()

    # Export / Download Section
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
        if st.button("🔄 Clear & Upload New PDF", use_container_width=True):
            st.session_state.elector_df = None
            st.session_state.uploaded_pdf_name = ""
            st.rerun()

elif st.session_state.elector_df is not None and st.session_state.elector_df.empty:
    st.warning("⚠️ No structured electoral roll rows were detected in this PDF. Please ensure you uploaded a valid Graduate Constituency Electoral Roll PDF.")

st.markdown("""
<div class="developer-footer">
    Developed by <span>Sumanth Muthamala</span> | Graduate MLC Electoral Roll Console
</div>
""", unsafe_allow_html=True)
