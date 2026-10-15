import streamlit as st
from pypdf import PdfReader
from PIL import Image, ImageEnhance, ImageOps
import pandas as pd
import gspread
from google.oauth2.service_account import Credentials
import sqlite3
import hashlib
import re
import os
import io
import json
import base64
import requests
import urllib.parse
from datetime import datetime, timedelta

# Fallback local OCR engine
try:
    import pytesseract
    HAS_PYTESSERACT = True
except ImportError:
    HAS_PYTESSERACT = False

st.set_page_config(
    page_title="BRS | Warangal-Khammam-Nalgonda MLC Console",
    page_icon="🚗",
    layout="wide",
    initial_sidebar_state="expanded"
)

def get_banner_image():
    for filename in ["brs_banner_bg.png", "1461945.png", "brs_banner_bg.jpg", "brs_logo.webp", "brs_logo.jpg"]:
        if os.path.exists(filename):
            return filename
    return None

banner_img_path = get_banner_image()

# ==============================================================================
# DUAL-MODE ADAPTIVE THEME CSS (LIGHT & DARK MODE READY)
# ==============================================================================
st.markdown("""
<style>
    /* CSS Variables for Dynamic Light / Dark Mode */
    :root {
        --app-bg: linear-gradient(180deg, #FFF0F6 0%, #FFFFFF 50%, #FFEBF2 100%);
        --card-bg: #FFFFFF;
        --card-border: #F8BBD0;
        --text-main: #1E293B;
        --text-sub: #475569;
        --label-color: #880E4F;
        --input-bg: #FFF9FB;
        --input-border: #F48FB1;
        --input-text: #0F172A;
        --lens-bg: linear-gradient(135deg, #FFFFFF 0%, #FFF5F9 100%);
        --info-bg: #FFFFFF;
        --sidebar-bg: #FFF7FA;
    }

    /* Dark Mode Auto-Detection via Streamlit Theme and OS Prefers */
    @media (prefers-color-scheme: dark) {
        :root {
            --app-bg: linear-gradient(180deg, #12111A 0%, #1A1824 50%, #15131F 100%);
            --card-bg: #222030;
            --card-border: #D81B60;
            --text-main: #F8FAFC;
            --text-sub: #CBD5E1;
            --label-color: #FF80AB;
            --input-bg: #2B283D;
            --input-border: #AD1457;
            --input-text: #FFFFFF;
            --lens-bg: linear-gradient(135deg, #262335 0%, #201E2D 100%);
            --info-bg: #222030;
            --sidebar-bg: #181622;
        }
    }

    /* Support Streamlit's explicit dark theme tag */
    [data-theme="dark"] {
        --app-bg: linear-gradient(180deg, #12111A 0%, #1A1824 50%, #15131F 100%);
        --card-bg: #222030;
        --card-border: #D81B60;
        --text-main: #F8FAFC;
        --text-sub: #CBD5E1;
        --label-color: #FF80AB;
        --input-bg: #2B283D;
        --input-border: #AD1457;
        --input-text: #FFFFFF;
        --lens-bg: linear-gradient(135deg, #262335 0%, #201E2D 100%);
        --info-bg: #222030;
        --sidebar-bg: #181622;
    }

    .stApp {
        background: var(--app-bg) !important;
        color: var(--text-main) !important;
    }

    .main .block-container {
        max-width: 1240px;
        padding-top: 1rem;
        padding-bottom: 3.5rem;
    }

    .lens-header-card {
        background: var(--lens-bg);
        border: 2px solid var(--card-border);
        border-radius: 14px;
        padding: 14px 18px;
        margin-bottom: 16px;
        display: flex;
        align-items: center;
        gap: 12px;
        box-shadow: 0 4px 14px rgba(230, 26, 141, 0.12);
    }
    .lens-icon-badge {
        font-size: 28px;
        background: linear-gradient(135deg, #E61A8D 0%, #C2185B 100%);
        color: white;
        border-radius: 10px;
        padding: 6px 10px;
        display: inline-flex;
        align-items: center;
        justify-content: center;
    }
    .lens-title {
        font-size: 16px;
        font-weight: 800;
        color: var(--label-color);
        margin: 0;
    }
    .lens-desc {
        font-size: 12.5px;
        color: var(--text-sub);
        margin: 2px 0 0 0;
    }

    .voter-card-container {
        background: var(--card-bg) !important;
        border: 2px solid var(--card-border) !important;
        border-radius: 16px !important;
        padding: 24px 22px !important;
        box-shadow: 0 10px 28px rgba(230, 26, 141, 0.12) !important;
        margin-bottom: 20px;
    }

    .wa-card {
        background: rgba(46, 125, 50, 0.12);
        border: 2px solid #81C784;
        border-radius: 12px;
        padding: 16px 20px;
        margin: 16px 0;
    }

    .volunteer-admin-card {
        background: var(--card-bg);
        border: 1.5px solid var(--card-border);
        border-radius: 12px;
        padding: 16px;
        margin-bottom: 12px;
        box-shadow: 0 4px 12px rgba(230, 26, 141, 0.08);
    }

    label[data-testid="stWidgetLabel"] p {
        font-size: 14.5px !important;
        font-weight: 700 !important;
        color: var(--label-color) !important;
        margin-bottom: 4px !important;
    }

    .stTextInput input, .stSelectbox div[data-baseweb="select"] {
        background-color: var(--input-bg) !important;
        border: 1.5px solid var(--input-border) !important;
        border-radius: 8px !important;
        color: var(--input-text) !important;
        font-size: 14.5px !important;
        font-weight: 600 !important;
    }

    div.stButton > button:first-child, div.stFormSubmitButton > button:first-child {
        background: linear-gradient(90deg, #E61A8D 0%, #D81B60 100%) !important;
        color: #FFFFFF !important;
        font-size: 16px !important;
        font-weight: 800 !important;
        letter-spacing: 0.5px !important;
        border-radius: 10px !important;
        border: none !important;
        padding: 12px 24px !important;
        box-shadow: 0 6px 18px rgba(230, 26, 141, 0.38) !important;
        margin-top: 10px !important;
        transition: all 0.2s ease-in-out !important;
    }
    div.stButton > button:first-child:hover, div.stFormSubmitButton > button:first-child:hover {
        background: linear-gradient(90deg, #C2185B 0%, #880E4F 100%) !important;
        box-shadow: 0 8px 24px rgba(230, 26, 141, 0.50) !important;
        transform: translateY(-2px);
    }

    button[data-baseweb="tab"] {
        font-weight: 700 !important;
        font-size: 14.5px !important;
        color: var(--text-sub) !important;
    }
    button[data-baseweb="tab"][aria-selected="true"] {
        color: #E61A8D !important;
        border-bottom: 3px solid #E61A8D !important;
        font-weight: 800 !important;
    }

    .portal-info-box {
        background: var(--info-bg);
        border-left: 5px solid #E61A8D;
        border-radius: 12px;
        padding: 16px 20px;
        margin-top: 18px;
        box-shadow: 0 4px 16px rgba(230, 26, 141, 0.08);
        border: 1px solid var(--card-border);
    }
    .portal-info-box h4 {
        color: var(--label-color) !important;
        font-size: 16px !important;
        font-weight: 800 !important;
        margin: 0 0 6px 0 !important;
    }
    .portal-info-box p {
        color: var(--text-sub) !important;
        font-size: 13.5px !important;
        line-height: 1.5 !important;
        margin: 0 !important;
    }

    section[data-testid="stSidebar"] {
        background-color: var(--sidebar-bg) !important;
        border-right: 1.5px solid var(--card-border) !important;
    }

    div[data-testid="stMetric"] {
        background: var(--card-bg);
        border-left: 5px solid #E61A8D;
        border-radius: 12px;
        padding: 16px 20px;
        box-shadow: 0 4px 16px rgba(230, 26, 141, 0.10);
    }
    div[data-testid="stMetricValue"] {
        color: #E61A8D !important;
        font-weight: 800 !important;
    }

    .developer-footer {
        text-align: center;
        margin-top: 36px;
        padding-top: 14px;
        border-top: 1px dashed var(--card-border);
        font-size: 13px;
        color: var(--label-color);
        font-weight: 600;
        letter-spacing: 0.3px;
    }
    .developer-footer span {
        color: #E61A8D;
        font-weight: 800;
    }
</style>
""", unsafe_allow_html=True)

DB_FILE = "mlc_users.db"
SHEET_ID = "1DiP4t2s3aUt_fOLEMjhGCy_nacXUhIfEl-y7kdV3WBU"

VOTER_HEADERS = [
    "Timestamp", "Application ID", "Applicant Name", "Gender", 
    "Relation Name", "House Number", "Constituency", "Ack District", 
    "Ack Status", "Jurisdiction District", "Mandal", "Revenue Village / Ward", 
    "Reference Name", "Mobile Number", "Remarks", "Operator Username"
]

USER_HEADERS = [
    "Username", "Password", "Full Name", "Role", "Status", "Last Active", "Created At"
]

def render_top_poster():
    if banner_img_path:
        st.image(banner_img_path, use_container_width=True)

def render_footer():
    st.markdown("""
    <div class="developer-footer">
        Developed by <span>Sumanth Muthamala</span> | BRS Central War Room Console
    </div>
    """, unsafe_allow_html=True)

# Database Setup
def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS users (
                    username TEXT PRIMARY KEY,
                    password_hash TEXT,
                    full_name TEXT,
                    role TEXT,
                    status TEXT
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS duplicate_audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT,
                    application_id TEXT,
                    applicant_name TEXT,
                    operator TEXT
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS local_records (
                    application_id TEXT PRIMARY KEY,
                    applicant_name TEXT,
                    timestamp TEXT
                )''')
    c.execute("SELECT * FROM users WHERE username = 'admin'")
    if not c.fetchone():
        pwd_hash = hashlib.sha256("Admin@123".encode()).hexdigest()
        c.execute("INSERT INTO users VALUES ('admin', ?, 'BRS Central War Room', 'Admin', 'Approved')", (pwd_hash,))
    conn.commit()
    conn.close()

init_db()

# Safe Pre-Widget Session Cleanup
if st.session_state.get("clear_form_trigger", False):
    st.session_state["inp_app_id"] = ""
    st.session_state["inp_name"] = ""
    st.session_state["inp_gender"] = ""
    st.session_state["inp_relation"] = ""
    st.session_state["inp_house_no"] = ""
    st.session_state["inp_status"] = "Submitted"
    st.session_state["inp_ref_name"] = ""
    st.session_state["inp_mobile_no"] = ""
    st.session_state["inp_remarks"] = ""
    st.session_state["custom_village_input"] = ""
    st.session_state["last_file_hash"] = ""
    st.session_state["clear_form_trigger"] = False

# ==============================================================================
# OFFICIAL TELANGANA REVENUE JURISDICTION HIERARCHY
# Erstwhile Khammam, Warangal, and Nalgonda (11 Districts, 190+ Mandals)
# ==============================================================================
JURISDICTION_DATA = {
    "Khammam": {
        "Khammam Urban": ["Khammam (M Corp)", "Khanapuram Haveli", "Dhamsalapuram", "Mallemadugu", "Burhanpuram", "Velugumatla", "Polepalli"],
        "Khammam Rural": ["Arempula", "Edulapuram", "Gollapadu", "Theldarupalli", "Maddulapalli", "M.Venkatayapalem", "Gudimalla", "Jalpalli", "Thirthala"],
        "Raghunathapalem": ["Raghunathapalem", "Chimmapudi", "Eerlapudi", "Janakipuram", "Kamanchikal", "Koyachelaka", "Papatpally", "Venkatayapalem"],
        "Kusumanchi": ["Kusumanchi", "Palair", "Jillellapadu", "Kokkireni", "Mallaigudem", "Naikangudem", "Nelapatla", "Perikasingaram", "Pocharam"],
        "Thirumalayapalem": ["Thirumalayapalem", "Sublaid", "Errappaigudem", "Bachodu", "Bandampalli", "Jalpalli", "Kakarkal", "Patharlapadu"],
        "Nelakondapalli": ["Nelakondapalli", "Bodulabanda", "Appalanarasimhapuram", "Banigandlapadu", "Byrannagudem", "Chennaram", "Mandrajpally", "Panigiri"],
        "Mudigonda": ["Mudigonda", "Vallabhi", "Chirumarri", "Gokaraju Palli", "Kattukachavaram", "Madhapuram", "Mallaram", "Medepalli", "Pandillapalli"],
        "Chinthakani": ["Chinthakani", "Jagannadhapuram", "Boppudi", "Chinna Mandava", "Komatlagudem", "Nagulavancha", "Patha Bitragunta", "Thimmaraopeta"],
        "Wyra": ["Wyra", "Somavaram", "Gannavaram", "Karamthota", "Brahmanapalli", "Gollanapadu", "Govindapuram", "Musalimadugu", "Siripuram", "Vallapuram"],
        "Bonakal": ["Bonakal", "Allinagaram", "Brahmanapalli", "Chirunomula", "Choppakatlapalem", "Govindapuram", "Kalakota", "Mustikuntla", "Ravinuthala"],
        "Madhira": ["Madhira (M)", "Dendukuru", "Mallaram", "Siripuram", "Atkur", "Chavatapalli", "Didugupadu", "Rayapatnam", "Rompimalla", "Torraguntapalem"],
        "Yerrupalem": ["Yerrupalem", "Banigandlapadu", "Bheemavaram", "Gosaveedu", "Inagali", "Jamigollepalli", "Kesireddypalli", "Peddagopathi", "Remidicherla"],
        "Sathupalli": ["Sathupalli (M)", "Gangaram", "Kistaram", "Rejarla", "Bethupalli", "Cheruvumadhavaram", "Kakarlapalli", "Narayanapuram", "Rudrakshapalli"],
        "Vemsoor": ["Vemsoor", "Adavimallela", "Berigopala Puram", "Chowdavaram", "Duddepudi", "Kandukur", "Marlapadu", "Paturu", "Venkatapuram"],
        "Penuballi": ["Penuballi", "Karakavagu", "Lingagudem", "Bayyannagudem", "Bhimavaram", "Chinthalagudem", "Gangadevipadu", "Mandalapadu", "V.M.Banjara"],
        "Kallur": ["Kallur", "Chinnakorukondi", "Peruvancha", "Lokavaram", "Chandrugonda", "Chennur", "Gokavaram", "Mucherla", "Payapur", "Pocharam"],
        "Thallada": ["Thallada", "Billupadu", "Guntupalli", "Kalakota", "Kolanupalli", "Kothapeta", "Madhupalli", "Mittapalli", "Ramanagaram"],
        "Enkoor": ["Enkoor", "Nacharam", "Timmapeta", "Bhurhanpur", "Jannaram", "Kolanupalli", "Medepalli", "Rajalingampeta"],
        "Konijerla": ["Konijerla", "Basavapuram", "Ballepalli", "Chinna Gopapalli", "Gundrathimadugu", "Lalapuram", "Pallipadu", "Pedda Gopapalli", "Thanikella"],
        "Singareni": ["Singareni", "Karepalli", "Gate Karepalli", "Madharam", "Manikyanagaram", "Motlagudem", "Perupalli", "Relakayalapalli", "Vishwanathapalli"],
        "Kamepalli": ["Kamepalli", "Adavimallela", "Bada Thanda", "Cheruvumadhavaram", "Garla Vaddigudem", "Jagannadhapuram", "Manikyaram", "Ponnekal"]
    },
    "Bhadradri Kothagudem": {
        "Kothagudem": ["Kothagudem (M)", "Chunchupalli", "Garimellapadu", "Rudrampur", "Babu Camp", "Vidyanagar", "Penugadapa"],
        "Palvancha": ["Palvancha (M)", "Ghanpur", "Ulvanuru", "Karakavagu", "Yanambailu", "Pandurangapuram", "Seetharampuram"],
        "Chunchupalli": ["Chunchupalli", "Vidyanagar", "Penuballi", "Rudrampur", "Gouthampur", "Old Kothagudem"],
        "Laxmidevipalli": ["Laxmidevipalli", "Chatakonda", "Regalla", "Gangaram", "Punukuduchela", "Hemachandrapuram"],
        "Sujathanagar": ["Sujathanagar", "Nayanakonda", "Singabhupalem", "Mangapet", "Komararam", "Vegigudem"],
        "Julurpad": ["Julurpad", "Kakarla", "Padamata Narsapuram", "Kommapalli", "Bheemanapalli", "Vinobanagar"],
        "Chandrugonda": ["Chandrugonda", "Dammapeta", "Pokalagudem", "Thippanapalli", "Gannavaram", "Gurralacheruvu"],
        "Tekulapalli": ["Tekulapalli", "Sulthan Nagar", "Bodu", "Koppurai", "Madharam", "Rollapadu", "Gundepudi"],
        "Yellandu": ["Yellandu (M)", "Rompaid", "Sudimalla", "Komararam", "Mamillagudem", "Manikyaram", "Pocharam"],
        "Allapalli": ["Allapalli", "Markode", "Dhaner", "Gundlapadu", "Kothuru", "Ramanakkapet"],
        "Gundala": ["Gundala", "Allapalli", "Lingagudem", "Muthapuram", "Damaratogu", "Padigapuram", "Zinnelagudem"],
        "Manuguru": ["Manuguru (M)", "Samithi Singaram", "Pagideru", "Kondapuram", "Toggudem", "Koonavaram", "Chinaranagudem"],
        "Aswapuram": ["Aswapuram", "Nellipaka", "Chintiryala", "Gondigudem", "Kondapalli", "Manubothulagudem", "Mamidigudem"],
        "Burgampahad": ["Burgampahad", "Sarapaka", "Morampalli Banjara", "Iravandi", "Nagineniprolu", "Sompalli", "Motugudem"],
        "Pinapaka": ["Pinapaka", "Janampeta", "Bayyaram", "Madagudem", "Uppaka", "Pandillapalli", "Togagudem"],
        "Karakagudem": ["Karakagudem", "Bhatpalli", "Kothaguda", "Raghavapuram", "Motlagudem", "Samatbhatpalli"],
        "Cherla": ["Cherla", "Subbampeta", "Kurnapalli", "Lingapuram", "Moggallapalli", "Rallapuram", "Tepireddipalem"],
        "Dummugudem": ["Dummugudem", "Parnasala", "Sunnambatti", "Kothapalli", "Gowraram", "Marikala", "Pedanallaballi"],
        "Bhadrachalam": ["Bhadrachalam (GP)", "Seethampeta", "Nellipaka", "Kothuru", "Gundala", "Purushothapatnam"],
        "Aswaraopeta": ["Aswaraopeta", "Vinayakapuram", "Gundlapadu", "Achutapuram", "Gummadavalli", "Kavundinya Puram"],
        "Dammapeta": ["Dammapeta", "Apparaopeta", "Mandalapalli", "Nagupalli", "Gandugulapalli", "Katkur", "Patwarigudem"],
        "Mulakalapalli": ["Mulakalapalli", "Madhavaram", "Kamalapuram", "Pogallapalli", "Annaram", "Thimmapuram"],
        "Annapureddypalli": ["Annapureddypalli", "Gumpena", "Namazipeta", "Penugolu", "Peddagopathi", "Tallagudem"]
    },
    "Nalgonda": {
        "Nalgonda": ["Nalgonda (M)", "Panagallu", "Arjalabavi", "Cherlapally", "Appajipeta", "Chityala", "Dandepalli", "Gundlapalli", "Kanchanapalli"],
        "Narketpally": ["Narketpally", "Cheruvugattu", "Bommireddigudem", "Chityala", "Mandra", "Nemmani", "Shali Gouraram", "Thummalaguda"],
        "Chityal": ["Chityal (M)", "Gundrampally", "Vanipakala", "Velminedu", "Aregudem", "Chinna Kaparthy", "Pedda Kaparthy", "Pittampally"],
        "Kattangur": ["Kattangur", "Aitipamula", "Bollepally", "Garikabanda", "Inupamula", "Kalmalla", "Kurumarthy", "Mallaram"],
        "Nakrekal": ["Nakrekal (M)", "Chandampally", "Chityala", "Mangalpally", "Nomula", "Nellibanda", "Thipparthy", "Vallabhapur"],
        "Thipparthy": ["Thipparthy", "Anantharam", "Indloor", "Jungamreddiguda", "Madharam", "Pajjur", "Sarvaram", "Surepally"],
        "Kethepally": ["Kethepally", "Bhimaram", "Cheruvupally", "Gopala Puram", "Inparthi", "Kasarlapahad", "Korlapahad", "Uppalapahad"],
        "Saligouraram": ["Saligouraram", "Aitipamula", "Chitloor", "Madhavaram", "Perkakondaram", "Thakkallapahad", "Utkur"],
        "Munugode": ["Munugode", "Kommaravelli", "Pulipalpula", "Chikkepally", "Gudur", "Kalvakuntla", "Koratikal", "Singaram"],
        "Chandur": ["Chandur (M)", "Gundlepally", "Kasthala", "Nelmari", "Pallepahad", "Sheripally", "Thummalapally"],
        "Marriguda": ["Marriguda", "Dharmapuram", "Laxmidevipally", "Ramireddypally", "Sarampeta", "Sivannaguda", "Vattipally"],
        "Nampally": ["Nampally", "Chalmeda", "Devatpally", "Guntapally", "Mahammadapuram", "Mustipally", "Pasnoor", "Thummalapally"],
        "Gurrampode": ["Gurrampode", "Chamaledu", "Gandhammalla", "Junuthala", "Koppole", "Musalapally", "Nadigadda", "Pogilla"],
        "Kanagal": ["Kanagal", "Bobbilypally", "Cheruvuantharam", "Dorepally", "Gundlapally", "Pagidimarri", "Shabajpally", "Thurpu Pally"],
        "Devarakonda": ["Devarakonda (M)", "Tatipole", "Kondabheemanapalli", "Padamati Pally", "Seripally", "Chinthapally", "Mudigonda"],
        "Kondamallepally": ["Kondamallepally", "Balepally", "Chinthalagudem", "Devaracharla", "Gundlapally", "Kolmunthalapahad"],
        "Gundlapally (Dindi)": ["Dindi", "Gundlapally", "Gokaram", "Kamalapuram", "Kandukur", "Marriguda", "Thogapally"],
        "Chandampet": ["Chandampet", "Gannerlapally", "Kambalapally", "Nerudugommu", "Pedamunigal", "Pogilla", "Yerraguntapally"],
        "Neredugommu": ["Neredugommu", "Bugga Thanda", "Chinna Munigal", "Kacharajupally", "Vakati Thanda", "Yellareddyguda"],
        "Pedda Adiserlapally (P.A. Pally)": ["P.A. Pally", "Angadipeta", "Ghanpur", "Gudipally", "Kondrapole", "Thirumalagiri", "Vaddipatla"],
        "Peddavoora": ["Peddavoora", "Chinthapally", "Nandikonda (M)", "Pothunoor", "Pulicherla", "Sirasanagandla", "Tungathurthy"],
        "Anumula (Haliya)": ["Haliya (M)", "Anumula", "Chinna Anumula", "Ibrahimpet", "Marepally", "Perur", "Rajavaram", "Salkanoor"],
        "Thripuraram": ["Thripuraram", "Anjanapally", "Appalammagudem", "Dharmapuram", "Kampasagar", "Neelayagudem", "Satyanarayanapuram"],
        "Nidamanoor": ["Nidamanoor", "Bommireddyguda", "Chillapally", "Guntipally", "Marriguda", "Thumadam", "Venkateshwarnagar"],
        "Madugulapally": ["Madugulapally", "Chirumarthi", "Garikuntapally", "Kannekal", "Koppole", "Kukudlapally", "Thopicherla"],
        "Miryalaguda": ["Miryalaguda (M)", "Alagadapa", "Chinthapalli", "Gudur", "Keshawapuram", "Rayannaguda", "Thallagadda", "Venkatadripeta"],
        "Vemulapally": ["Vemulapally", "Amanagallu", "Buggalagudem", "Challagariga", "Madharam", "Molka Patnam", "Salakanoor"],
        "Damaracherla": ["Damaracherla", "Adavidevulapally", "Balajinagar", "Kallepally", "Kondrapole", "Narsapur", "Thallaveerappagudem"],
        "Adavidevulapally": ["Adavidevulapally", "Chityala", "Kothanandikonda", "Molakacharla", "Mukkamula", "Subbareddygudem"]
    },
    "Suryapet": {
        "Suryapet": ["Suryapet (M)", "Kudakuda", "Pillalamarri", "Balaemla", "Imampet", "Kesaram", "Pinnaipalem", "Tekumatla"],
        "Chivvemla": ["Chivvemla", "Ailapuram", "Balanayak Thanda", "Gumpula", "Kudakuda", "Thimmapuram", "Undrugonda"],
        "Mothey": ["Mothey", "Annariguda", "Burugugadda", "Mamillagudem", "Raghavapuram", "Sirikonda", "Vibhithapuram"],
        "Jajireddygudem (Arvapally)": ["Arvapally", "Jajireddygudem", "Kandagatla", "Kommala", "Thimmapuram", "Vangamarthy"],
        "Penpahad": ["Penpahad", "Anantharam", "Cheepunuthala", "Gajulmalkapuram", "Macharam", "Singareddypalem", "Thurpu Gudem"],
        "Atmakur (S)": ["Atmakur", "Aregudem", "Enbamula", "Gattusingaram", "Kaparthisingaram", "Nemmikal", "Patha Suryapet"],
        "Kodad": ["Kodad (M)", "Thogarrai", "Gudibanda", "Dora Kunta", "Komarabanda", "Nadigudem", "Tammarabanda"],
        "Chilkur": ["Chilkur", "Bethavolu", "Jerripothulagudem", "Kondapuram", "Mulkanoor", "Ramapuram", "Seetharampuram"],
        "Munagala": ["Munagala", "Barakathgudem", "Kalakova", "Kokkireni", "Madhavaram", "Nelamarri", "Repala", "Tadvai"],
        "Nadigudem": ["Nadigudem", "Chakrirala", "Karivirala", "Ratnavaram", "Siripuram", "Telugurao Peta", "Venkataramapuram"],
        "Ananthagiri": ["Ananthagiri", "Amancharla", "Channaram", "Gongulabanda", "Khanapuram", "Singavaram", "Tripuravaram"],
        "Huzurnagar": ["Huzurnagar (M)", "Burugugadda", "Macharam", "Gopalapuram", "Karakkagudem", "Lingagiri", "Ponugodu"],
        "Mattampally": ["Mattampally", "Alinagar", "Chintalapalem", "Gundlapally", "Mattampalli", "Pedaveedu", "Raghavapuram"],
        "Mellachervu": ["Mellachervu", "Dondapadu", "Kandibanda", "Kothuru", "Ramaswamy Gudem", "Vepalamadhavaram"],
        "Palakeedu": ["Palakeedu", "Alinagar", "Gundepuri", "Janpahad", "Mahankaligudem", "Sajjapuram", "Yellapuram"],
        "Garidepally": ["Garidepally", "Appannapet", "Kalmalacheruvu", "Kutubshapuram", "Ponugodu", "Rayangudem", "Thimmareddygudem"],
        "Nereducharla": ["Nereducharla (M)", "Bodaldinna", "Chilumuntala", "Fatehpur", "Penpahad", "Somavaram", "Yellammagudem"],
        "Thungathurthi": ["Thungathurthi", "Annaram", "Gotta", "Karvirela", "Maddirala", "Pasnoor", "Sangem", "Venkepally"],
        "Maddirala": ["Maddirala", "Chinna Madnoor", "Gorigepally", "Kuntlagudem", "Mamillagudem", "Mukundapuram", "Polumalla"],
        "Nagaram": ["Nagaram", "Etoor", "Mamillapally", "Pasnoor", "Phanigiri", "Pothireddypally", "Vardhapuram"],
        "Noothankal": ["Noothankal", "Bommireddygudem", "Chillapally", "Dirisinacharla", "Gundepuri", "Miryala", "Yellampeta"],
        "Thirumalagiri": ["Thirumalagiri (M)", "Bandapally", "Chinthakunta", "Jalalpuram", "Mamillagudem", "Nelamarri", "Thimmapuram"]
    },
    "Yadadri Bhuvanagiri": {
        "Bhongir": ["Bhongir (M)", "Rayagiri", "Bolligudem", "Anantharam", "Gouse Nagar", "Pagidipalli", "Thukkapur"],
        "Bibinagar": ["Bibinagar", "Gudur", "Jameelapet", "Kondamadugu", "Mahadevpur", "Padamati Somaram", "Raghavapuram"],
        "Bhoodan Pochampally": ["Pochampally (M)", "Bhimanapally", "Deshmukhi", "Jiblakpally", "Mukhtapur", "Revanapally"],
        "Choutuppal": ["Choutuppal (M)", "Lingojiguda", "Thallasingaram", "Dharmojigudem", "Gokaram", "Koyyalagudem", "Panthangi"],
        "Narayanpur": ["Narayanpur", "Chilkapally", "Gudur", "Jannaram", "Kotamarthy", "Pilligundla", "Sarvel", "Vankamamidi"],
        "Ramannapet": ["Ramannapet", "Bogaram", "Janampally", "Kakkerla", "Kommayagudem", "Siripuram", "Thummalaguda"],
        "Valigonda": ["Valigonda", "Arror", "Choutapally", "Golnepally", "Kanchanpally", "Proddutur", "Tekulasomaram", "Vemulakonda"],
        "Yadagirigutta": ["Yadagirigutta (M)", "Gundlapally", "Saidapuram", "Datwarpally", "Gowraipally", "Mallesham Pally", "Vangapally"],
        "Alair": ["Alair (M)", "Kolannur", "Shariefguda", "Bahilampur", "Gundlapally", "Manthapuri", "Tangutoor"],
        "Rajapet": ["Rajapet", "Challur", "Dudvenna", "Kurraram", "Potharam", "Raghavapuram", "Singaram"],
        "Turkapally": ["Turkapally", "Dharmaram", "Gandamalla", "Gopirajpally", "Madhavapur", "Rusthapur", "Venkatapur"],
        "M.Turkapally": ["M.Turkapally", "Chinnaturkapally", "Dharmaram", "Munigadapa", "Peddaturkapally", "Velpu Gonda"],
        "Motakondur": ["Motakondur", "Achanapally", "Chamalapally", "Gopalapuram", "Matedu", "Mutireddygudem"],
        "Atmakur (M)": ["Atmakur", "Kapkarthi", "Koremula", "Modugula", "Pallerla", "Rachapally", "Sarvepally", "Thukkapur"],
        "Gundala": ["Gundala", "Anantharam", "Brahmanapally", "Galanikota", "Sudhanpally", "Thurpu Pally", "Veldevi"],
        "Addagudur": ["Addagudur", "Chinna Padishala", "Chirragudur", "Dharmaram", "Kanchinapally", "Repaka", "Veldevi"],
        "Mothkur": ["Mothkur (M)", "Ammanabolu", "Dattappagudem", "Kondagadapapa", "Musipatla", "Panigiri", "Raghunathapuram"]
    },
    "Hanamkonda": {
        "Hanamkonda": ["Hanamkonda (M Corp)", "Waddepally", "Lashkar Singaram", "Kumarpally", "Nayeemnagar", "Subedari", "Balasamudram"],
        "Kazipet": ["Kazipet (M Corp)", "Madikonda", "Bheemaram", "Kadipikonda", "Somidi", "Tharalapally", "Rampur"],
        "Bheemaram": ["Bheemaram", "Hasanparthy", "Pegadapalli", "Siddapur", "Mupparam", "Vangapahad"],
        "Inavolu": ["Inavolu", "Kakkiralapally", "Kondaparthy", "Panthani", "Punnole", "Singaram", "Vanaparthy"],
        "Hasanparthy": ["Hasanparthy", "Ananthasagar", "Bhimaram", "Devannapet", "Jayagiri", "Nagaram", "Sulthanpur"],
        "Velair": ["Velair", "Ghanpur", "Mallikudurla", "Peechara", "Salarpur", "Veleda", "Yerrabelli"],
        "Dharmasagar": ["Dharmasagar", "Chinthapally", "Devanoor", "Elkurthy", "Kyathampally", "Peddapendyala", "Unikicherla"],
        "Elkathurthy": ["Elkathurthy", "Bhavanipet", "Dandepally", "Jeelugula", "Keshavapur", "Suraram", "Thimmapur"],
        "Bheemadevarpalli": ["Bheemadevarpalli", "Kothakonda", "Manikhyapur", "Mustafapur", "Mulkanoor", "Rampur", "Vangara"],
        "Kamalapur": ["Kamalapur", "Gundlapally", "Madannapet", "Marripellagudem", "Nerella", "Shanigaram", "Uppal"],
        "Parkal": ["Parkal (M)", "Kammaripalli", "Nagaram", "Pocharam", "Rajupet", "Rayaparthy", "Vellampally"],
        "Nadikuda": ["Nadikuda", "Choutapally", "Kowkonda", "Musthyalapally", "Narsakkapally", "Rayapally", "Varikole"],
        "Damera": ["Damera", "Kogilwai", "Ladella", "Orugonda", "Pasargonda", "Puligilla", "Singarajupally"],
        "Shayampet": ["Shayampet", "Gatla Kaniparthy", "Hussainpally", "Kothaguda", "Mylaram", "Neredpally", "Thimmapur"]
    },
    "Warangal": {
        "Warangal": ["Warangal (M Corp)", "Ursu", "Mamnoor", "Gorrekunta", "Deshaipet", "Kashibugga", "Enumamula", "Kareemabad"],
        "Khila Warangal": ["Khila Warangal", "Bollikunta", "Mamnoor", "Nayeemnagar", "Thimmapur", "Vasalamarri", "Alankar"],
        "Geesugonda": ["Geesugonda", "Dharmaram", "Gorrekunta", "Elkurthy", "Komatapally", "Mogilicherla", "Ookal", "Vanchana Giri"],
        "Atmakur": ["Atmakur", "Agarpeta", "Brahmanapally", "Chowdlapally", "Housebujurg", "Neerukulla", "Penchikalpet"],
        "Wardhannapet": ["Wardhannapet (M)", "Bandautlapally", "Dharmaram", "Inavolu", "Kothapally", "Nallabelli", "Upparapally"],
        "Parvathagiri": ["Parvathagiri", "Choutapally", "Enugallu", "Gopapuram", "Kalleda", "Ravichettu Thanda", "Rollakal", "Somaram"],
        "Rayaparthy": ["Rayaparthy", "Burahanpally", "Gannaram", "Jayaramthanda", "Keshavapuram", "Konduru", "Mylaram", "Perika Gudem"],
        "Sangem": ["Sangem", "Ashwaranpally", "Chinthapally", "Gavarigudem", "Kapulakanaparthy", "Laxmipuram", "Mondrai", "Theegarajupally"],
        "Narsampet": ["Narsampet (M)", "Rajupet", "Maheswaram", "Dasaripally", "Itikalpally", "Kammapally", "Madhannapet", "Muthojipet"],
        "Chennaraopet": ["Chennaraopet", "Ameenabad", "Chennapur", "Jhalli", "Lingagiri", "Papaiahpally", "Thimmarainpahad", "Yellareddygudem"],
        "Duggondi": ["Duggondi", "Adaviyangapally", "Chalaparthy", "Girnibavi", "Mandapalli", "Nachinapally", "Ponakallu", "Togarragudem"],
        "Khanapur": ["Khanapur", "Ashoknagar", "Budharaopet", "Dharmaraopet", "Kothur", "Mangapet", "Raghavapuram"],
        "Nekkonda": ["Nekkonda", "Appalraopeta", "Chandrugonda", "Gotlakonda", "Madipally", "Peddakorpole", "Reddial", "Venkatapur"]
    },
    "Jangaon": {
        "Jangaon": ["Jangaon (M)", "Yeshwanthapur", "Chowdaram", "Champak Hills", "Peddapahad", "Siddankigudem", "Venkatigadda"],
        "Lingalaghanpur": ["Lingalaghanpur", "Chetoor", "Ghanpur", "Jeedikallu", "Kallikur", "Kothapally", "Nelapogula", "Vangapally"],
        "Bachannapet": ["Bachannapet", "Alimpur", "Bandanagaram", "Chinnaramcherla", "Itikalpally", "Keshireddypally", "Nagireddypally"],
        "Devaruppula": ["Devaruppula", "Chinna Madnoor", "Kamareddygudem", "Kolukonda", "Manpahad", "Pedda Madnoor", "Singarajupally"],
        "Narmetta": ["Narmetta", "Agapet", "Bommakur", "Gandiramaram", "Hanumanthapur", "Kankalapally", "Malkapur", "Veldanda"],
        "Tharigoppula": ["Tharigoppula", "Akkaraju Pally", "Bonthupally", "Kamalapur", "Mirzapur", "Narsapur", "Solipur"],
        "Raghunathpally": ["Raghunathpally", "Ashwaraopally", "Banjupally", "Fathashapur", "Kalasamudram", "Kanchanpally", "Madharam"],
        "Station Ghanpur": ["Station Ghanpur", "Chagallu", "Shivunipally", "Ippaguda", "Meedidapally", "Raghunathpally", "Venkadath"],
        "Chilpur": ["Chilpur", "Chinnapendyala", "Fatehpur", "Kondapur", "Lingampally", "Mallikadurla", "Nashkal"],
        "Zaffergadh": ["Zaffergadh", "Alimpur", "Appireddypally", "Koonoor", "Raghunathpally", "Suraram", "Thimmapur", "Uppugal"],
        "Palakurthi": ["Palakurthi", "Valmidi", "Dharmathanda", "Chennur", "Gudur", "Kandigatla", "Laxminarayanapuram", "Mutharam"],
        "Kodakandla": ["Kodakandla", "Edunuthula", "Kamepally", "Lakshmakkapally", "Mondrai", "Narsimhulagudem", "Ramavaram"]
    },
    "Mahabubabad": {
        "Mahabubabad": ["Mahabubabad (M)", "Bethole", "Kambalapally", "Anantharam", "Gumdudur", "Jamandlapally", "Musalimadugu", "Shikharam"],
        "Kuravi": ["Kuravi", "Balharshiguda", "Chinna Thanda", "Gundrathimadugu", "Kandalgudem", "Modugulagudem", "Seetarampuram"],
        "Dornakal": ["Dornakal (M)", "Chilkodu", "Ravigudem", "Andanalapadu", "Gollacherla", "Marriguda", "Perumandlagudem", "Vennaram"],
        "Maripeda": ["Maripeda (M)", "Neelikurthy", "Yellampeta", "Abbaipalem", "Dharmaram", "Galivarigudem", "Rampur", "Thanamcherla"],
        "Narsimhulapet": ["Narsimhulapet", "Agapet", "Danthalapalle", "Jayapuram", "Komatlagudem", "Peddanagaram", "Reponi"],
        "Danthalapalle": ["Danthalapalle", "Bommakkapally", "Datla", "Gunturpally", "Kummarigudem", "Peddagopathi", "Vepalasingaram"],
        "Garla": ["Garla", "Budidampadu", "Gopalapuram", "Kalluru", "Mulkanoor", "Muthyalamma Gudem", "Rampur", "Seripuram"],
        "Bayyaram": ["Bayyaram", "Gandampally", "Garla", "Kambalapally", "Kothaguda", "Motlatothapally", "Pandipampula"],
        "Kesamudram": ["Kesamudram", "Inugurthy", "Korukondapally", "Arpanapally", "Berigudem", "Dhanasiri", "Intikanne", "Upparapally"],
        "Inugurthy": ["Inugurthy", "Chinna Mupparam", "Komatlagudem", "Maddulapally", "Pedda Mupparam", "Singaram"],
        "Nellikudur": ["Nellikudur", "Ali Nagar", "Brahmana Kothapally", "Chinna Mupparam", "Erra Cheruvu", "Madharam", "Narsimhulapet"],
        "Gudur": ["Gudur", "Ayodhyapur", "Bhupathipet", "Chinna Gudur", "Kongarigudem", "Matwada", "Narsapur", "Ponugodu"],
        "Kothaguda": ["Kothaguda", "Bavurugonda", "Gangaram", "Gudur", "Komatlagudem", "Musalimadugu", "Pogallapally"],
        "Gangaram": ["Gangaram", "Chintaguda", "Duginepally", "Komaram", "Kothaguda", "Madaguda", "Mamillagudem"],
        "Chinna Gudur": ["Chinna Gudur", "Chinna Nagaram", "Jayaram Thanda", "Kothapally", "Uggampally", "Vidyasagar"],
        "Seerole": ["Seerole", "Komatlagudem", "Madharam", "Malkapur", "Narsimhulapet", "Peddanagaram"]
    },
    "Jayashankar Bhupalpally": {
        "Bhupalpally": ["Bhupalpally (M)", "Kompally", "Gorlaveedu", "Jangadupally", "Kamalapur", "Moranchapally", "Nawabpet", "Pambapur"],
        "Chityal": ["Chityal", "Giddamutharam", "Jadalpalli", "Kailapur", "Mucherla", "Nainpaka", "Peddapur", "Thirumalapur"],
        "Ghanpur (Mulug)": ["Ghanpur", "Appanapally", "Bhudharaopet", "Chelpur", "Gandhinagar", "Kondapur", "Mylaram"],
        "Regonda": ["Regonda", "Roopireddypally", "Kanakapoor", "Chennapur", "Jagannadhpur", "Madathapally", "Repaka", "Sulthanpur"],
        "Mogullapally": ["Mogullapally", "Ankushapur", "Gundlakarthi", "Issipet", "Motlapally", "Mulkalapally", "Peddapur", "Rangapur"],
        "Tekumatla": ["Tekumatla", "Ankushapur", "Dubbagula", "Gaddalapally", "Kundanpally", "Raghavapur", "Venkatraopally"],
        "Malhar Rao": ["Malhar Rao", "Edlapally", "Khammampally", "Kondampet", "Mallaram", "Manthani", "Tadicherla"],
        "Kataram": ["Kataram", "Bayyaram", "Chintakani", "Danthanpally", "Gangaram", "Kothapally", "Medaram", "Sundarajupally"],
        "Mahadevpur": ["Mahadevpur", "Annaram", "Bommepally", "Kaleshwaram", "Medigadda", "Palimela", "Suraram"],
        "Palimela": ["Palimela", "Damarakunta", "Lenkalagadda", "Modumunja", "Pankena", "Sarvaipet"],
        "Mutharam": ["Mutharam", "Adavisrirampur", "Dharmaram", "Khammampally", "Odedu", "Potaram", "Sarvaipet"]
    },
    "Mulugu": {
        "Mulugu": ["Mulugu", "Bandaru", "Jaggannapet", "Incherla", "Kasimdevipeta", "Madhanapally", "Mallampally", "Pathipally"],
        "Venkatapur": ["Venkatapur", "Palampet (Ramappa)", "Laxmipuram", "Appapur", "Chinna Kothapally", "Narsapur", "Ramanakkapet"],
        "Govindaraopet": ["Govindaraopet", "Pasra", "Chalvai", "Garlavoddu", "Laknavaram", "Marlapally", "Rangapur"],
        "Tadvai (Sammakka Sarakka)": ["Tadvai", "Medaram", "Katapur", "Kalvapally", "Narlapur", "Oorattam", "Project Nagar"],
        "Eturnagaram": ["Eturnagaram", "Chinnaboinapally", "Dudekulapally", "Kondai", "Mullakatta", "Ramannagudem", "Roheer"],
        "Mangapet": ["Mangapet", "Akinepally Mallaram", "Brahmanapally", "Cherupally", "Kathigudem", "Komshipally", "Narsimhasagar"],
        "Kannaigudem": ["Kannaigudem", "Bussapur", "Chityala", "Gurrevula", "Muppanapally", "Rajannapet", "Thurpu Gudem"],
        "Wazeed": ["Wazeed", "Arunachalapuram", "Chelluru", "Kongala", "Morammagudem", "Penugolu", "Tekulagudem"],
        "Venkatapuram": ["Venkatapuram", "Alubaka", "Bojjiguppa", "Edira", "Marikala", "Morampally", "Patha Cheruvu"]
    }
}

# Auto-Detection Rule: Search any text/OCR slip against all districts, mandals, villages
def auto_detect_jurisdiction(full_text, hint_district=""):
    full_text_lower = full_text.lower()
    
    # 1. District identification
    matched_district = None
    if hint_district:
        for d in JURISDICTION_DATA.keys():
            if d.lower() in hint_district.lower() or hint_district.lower() in d.lower():
                matched_district = d
                break

    if not matched_district:
        for d in JURISDICTION_DATA.keys():
            if re.search(r'\b' + re.escape(d.lower()) + r'\b', full_text_lower):
                matched_district = d
                break

    if not matched_district:
        matched_district = "Khammam"

    # 2. Mandal identification within matched district (or global search if needed)
    matched_mandal = None
    for m in JURISDICTION_DATA[matched_district].keys():
        clean_m = re.sub(r'\(.*?\)', '', m).strip().lower()
        if len(clean_m) > 3 and clean_m in full_text_lower:
            matched_mandal = m
            break

    if not matched_mandal:
        # Cross-search all mandals across all districts
        for d, m_dict in JURISDICTION_DATA.items():
            for m in m_dict.keys():
                clean_m = re.sub(r'\(.*?\)', '', m).strip().lower()
                if len(clean_m) > 3 and clean_m in full_text_lower:
                    matched_district = d
                    matched_mandal = m
                    break
            if matched_mandal:
                break

    if not matched_mandal:
        available_m = sorted(list(JURISDICTION_DATA[matched_district].keys()))
        matched_mandal = available_m[0]

    # 3. Revenue Village / Ward identification
    matched_village = None
    for v in JURISDICTION_DATA[matched_district][matched_mandal]:
        clean_v = re.sub(r'\(.*?\)', '', v).strip().lower()
        if len(clean_v) > 3 and clean_v in full_text_lower:
            matched_village = v
            break

    if not matched_village:
        matched_village = sorted(JURISDICTION_DATA[matched_district][matched_mandal])[0]

    return matched_district, matched_mandal, matched_village

# Quick IP Geolocation Fallback
def fetch_device_location():
    try:
        r = requests.get("https://ipapi.co/json/", timeout=3)
        if r.status_code == 200:
            data = r.json()
            city = data.get("city", "")
            region = data.get("region", "")
            return f"{city}, {region}".strip(", ")
    except Exception:
        pass
    return None

# ==============================================================================
# PERMANENT GOOGLE SHEETS CONNECTOR (VOTERS & USERS)
# ==============================================================================
@st.cache_resource(ttl=300)
def get_google_sheet_client():
    scopes = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive"]
    creds = None
    if "gcp_service_account" in st.secrets:
        creds = Credentials.from_service_account_info(dict(st.secrets["gcp_service_account"]), scopes=scopes)
    elif os.path.exists("service_account.json"):
        creds = Credentials.from_service_account_file("service_account.json", scopes=scopes)
    else:
        return None, "Missing credentials file or Streamlit Cloud Secrets."

    try:
        gc = gspread.authorize(creds)
        spreadsheet = gc.open_by_key(SHEET_ID)
        return spreadsheet, None
    except Exception as e:
        return None, str(e)

def get_voter_worksheet():
    sp, err = get_google_sheet_client()
    if err:
        return None, err
    try:
        ws = sp.sheet1
        rows = ws.get_all_values()
        if not rows or rows[0] != VOTER_HEADERS:
            if not rows:
                ws.append_row(VOTER_HEADERS)
            else:
                ws.insert_row(VOTER_HEADERS, index=1)
        return ws, None
    except Exception as ex:
        return None, str(ex)

def get_users_worksheet():
    sp, err = get_google_sheet_client()
    if err:
        return None, err
    try:
        try:
            ws = sp.worksheet("Users")
        except gspread.exceptions.WorksheetNotFound:
            ws = sp.add_worksheet(title="Users", rows="500", cols="10")
            ws.append_row(USER_HEADERS)
            ws.append_row([
                "admin", "Admin@123", "BRS Central War Room", "Admin", 
                "Approved", datetime.now().strftime("%Y-%m-%d %H:%M:%S"), 
                datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            ])
        
        rows = ws.get_all_values()
        if not rows or rows[0] != USER_HEADERS:
            if not rows:
                ws.append_row(USER_HEADERS)
            else:
                ws.insert_row(USER_HEADERS, index=1)
        return ws, None
    except Exception as ex:
        return None, str(ex)

# ==============================================================================
# PERMANENT CLOUD AUTHENTICATION & VOLUNTEER CONTROLLER
# ==============================================================================
def load_all_users_from_cloud():
    ws, err = get_users_worksheet()
    if ws is None:
        return pd.DataFrame(columns=USER_HEADERS)
    try:
        data = ws.get_all_values()
        if len(data) > 1:
            df = pd.DataFrame(data[1:], columns=data[0])
            return df
        return pd.DataFrame(columns=USER_HEADERS)
    except Exception:
        return pd.DataFrame(columns=USER_HEADERS)

def verify_cloud_user(username, password):
    df = load_all_users_from_cloud()
    if df.empty or "Username" not in df.columns:
        if username == "admin" and password == "Admin@123":
            return ("BRS Central War Room", "Admin", "Approved")
        return None
    
    match = df[(df["Username"].str.strip().str.lower() == username.strip().lower()) & 
               (df["Password"] == password)]
    
    if not match.empty:
        row = match.iloc[0]
        update_user_last_active(row["Username"])
        return (row["Full Name"], row["Role"], row["Status"])
    return None

def register_cloud_user(username, password, full_name):
    df = load_all_users_from_cloud()
    if not df.empty and "Username" in df.columns:
        if username.strip().lower() in df["Username"].str.strip().str.lower().values:
            return False, "Username already exists. Please choose a different one."
    
    ws, err = get_users_worksheet()
    if ws is None:
        return False, f"Could not connect to Users Database: {err}"
    
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    new_user_row = [username.strip(), password.strip(), full_name.strip(), "Staff", "Pending", now_str, now_str]
    try:
        ws.append_row(new_user_row)
        return True, "Registration successful! Awaiting Admin approval in Central War Room."
    except Exception as e:
        return False, f"Error saving registration: {e}"

def update_user_status_cloud(username, new_status):
    ws, err = get_users_worksheet()
    if ws is None:
        return False
    try:
        data = ws.get_all_values()
        header = data[0]
        u_idx = header.index("Username")
        s_idx = header.index("Status")
        for i, row in enumerate(data[1:], start=2):
            if len(row) > u_idx and row[u_idx].strip().lower() == username.strip().lower():
                ws.update_cell(i, s_idx + 1, new_status)
                return True
        return False
    except Exception:
        return False

def reset_user_password_cloud(username, new_password):
    ws, err = get_users_worksheet()
    if ws is None:
        return False
    try:
        data = ws.get_all_values()
        header = data[0]
        u_idx = header.index("Username")
        p_idx = header.index("Password")
        for i, row in enumerate(data[1:], start=2):
            if len(row) > u_idx and row[u_idx].strip().lower() == username.strip().lower():
                ws.update_cell(i, p_idx + 1, new_password)
                return True
        return False
    except Exception:
        return False

def delete_user_cloud(username):
    ws, err = get_users_worksheet()
    if ws is None:
        return False
    try:
        data = ws.get_all_values()
        header = data[0]
        u_idx = header.index("Username")
        for i, row in enumerate(data[1:], start=2):
            if len(row) > u_idx and row[u_idx].strip().lower() == username.strip().lower():
                ws.delete_rows(i)
                return True
        return False
    except Exception:
        return False

def update_user_last_active(username):
    ws, err = get_users_worksheet()
    if ws is None:
        return
    try:
        data = ws.get_all_values()
        header = data[0]
        u_idx = header.index("Username")
        act_idx = header.index("Last Active")
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for i, row in enumerate(data[1:], start=2):
            if len(row) > u_idx and row[u_idx].strip().lower() == username.strip().lower():
                ws.update_cell(i, act_idx + 1, now_str)
                break
    except Exception:
        pass

def is_user_online(last_active_str):
    if not last_active_str or pd.isna(last_active_str):
        return False, "Never"
    try:
        dt = datetime.strptime(str(last_active_str).strip(), "%Y-%m-%d %H:%M:%S")
        if datetime.now() - dt <= timedelta(minutes=15):
            return True, "Active now"
        return False, dt.strftime("%d %b, %I:%M %p")
    except Exception:
        return False, str(last_active_str)

# Multi-Key Rotation Pool Retriever
def get_configured_api_keys():
    keys = []
    if st.session_state.get("custom_gemini_key", "").strip():
        keys.append(st.session_state["custom_gemini_key"].strip())

    try:
        if "GEMINI_API_KEYS" in st.secrets:
            val = st.secrets["GEMINI_API_KEYS"]
            if isinstance(val, list):
                keys.extend([str(k).strip() for k in val if str(k).strip()])
            elif isinstance(val, str):
                cleaned = val.replace('"', '').replace("'", "").replace('[', '').replace(']', '')
                for piece in cleaned.split(","):
                    if piece.strip():
                        keys.append(piece.strip())
        elif "GEMINI_API_KEY" in st.secrets:
            keys.append(str(st.secrets["GEMINI_API_KEY"]).strip())
    except Exception:
        pass

    for env_k in ["GEMINI_API_KEY", "GOOGLE_API_KEY"]:
        if os.environ.get(env_k):
            keys.append(os.environ[env_k].strip())

    seen = set()
    deduped = []
    for k in keys:
        clean_k = k.strip().replace('"', '').replace("'", "")
        if len(clean_k) > 15 and clean_k not in seen:
            seen.add(clean_k)
            deduped.append(clean_k)
    return deduped

# Image Enhancement Pipeline
def enhance_image_for_ocr(image_bytes):
    try:
        img = Image.open(io.BytesIO(image_bytes))
        img = ImageOps.exif_transpose(img)
        w, h = img.size
        if w > 1600 or h > 1600:
            img.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
        elif w < 900 or h < 900:
            scale_factor = max(900 / w, 900 / h)
            new_size = (int(w * scale_factor), int(h * scale_factor))
            img = img.resize(new_size, Image.Resampling.LANCZOS)

        gray = img.convert('L')
        enhanced_contrast = ImageEnhance.Contrast(gray).enhance(1.8)
        sharpened = ImageEnhance.Sharpness(enhanced_contrast).enhance(2.0)
        
        out_buf = io.BytesIO()
        sharpened.save(out_buf, format="JPEG", quality=85)
        return out_buf.getvalue(), "image/jpeg"
    except Exception:
        return image_bytes, "image/jpeg"

# Instant Text Parsing Rules
def extract_fields_from_raw_text(text):
    normalized = re.sub(r'[\r\t\f\v]', ' ', text)
    normalized = re.sub(r'[ \xa0]+', ' ', normalized)

    def search_value(regex_list):
        for pattern in regex_list:
            match = re.search(pattern, normalized, re.IGNORECASE)
            if match:
                val = match.group(1).strip().replace("$", "").strip()
                if val:
                    return val
        return ""

    parsed = {}
    parsed["application_id"] = search_value([
        r"Application\s*(?:Id|ID|No|Number)?\s*[:\-\|]?\s*([A-Z0-9]{8,25})",
        r"\b(F\d{10,20})\b",
        r"App\s*Id\s*[:\-\|]?\s*([A-Z0-9]+)"
    ])
    parsed["applicant_name"] = search_value([
        r"Applicant\s*Name\s*[:\-\|]?\s*([A-Za-z\s\.]+?)(?=\s*Gender|\s*Relation|\s*Father|\s*Husband|\n|$)",
        r"Name\s*of\s*Applicant\s*[:\-\|]?\s*([A-Za-z\s\.]+?)(?=\s*Gender|\s*Relation|\n|$)",
        r"Applicant\s*[:\-\|]?\s*([A-Za-z\s\.]+?)(?=\s*Gender|\n|$)"
    ])
    parsed["gender"] = search_value([
        r"Gender\s*[:\-\|]?\s*([A-Za-z]+)",
        r"\b(Male|Female|Transgender)\b"
    ])
    parsed["relation_name"] = search_value([
        r"Relation\s*Name\s*[:\-\|]?\s*([A-Za-z\s\.]+?)(?=\s*House|\s*Gender|\s*Address|\n|$)",
        r"(?:Father|Husband|Mother)\s*(?:Name)?\s*[:\-\|]?\s*([A-Za-z\s\.]+?)(?=\s*House|\n|$)"
    ])
    parsed["house_number"] = search_value([
        r"House\s*Number\s*[:\-\|]?\s*([A-Za-z0-9\-\/\s]+?)(?=\s*Mlc|\s*District|\s*Constituency|\n|$)",
        r"H\.?\s*No\.?\s*[:\-\|]?\s*([A-Za-z0-9\-\/\s]+?)(?=\s*Mlc|\s*District|\n|$)"
    ])
    parsed["mlc_constituency"] = search_value([
        r"(?:Mlc|Constituency)\s*Name\s*[:\-\|]?\s*([A-Za-z\-\s]+?)(?=\s*District|\s*Status|\n|$)",
        r"Constituency\s*[:\-\|]?\s*([A-Za-z\-\s]+?)(?=\s*District|\n|$)"
    ])
    parsed["district_name"] = search_value([
        r"District\s*Name\s*[:\-\|]?\s*([A-Za-z\s]+?)(?=\s*Current|\s*Status|\s*Ack|\n|$)",
        r"District\s*[:\-\|]?\s*([A-Za-z\s]+?)(?=\s*Current|\s*Status|\n|$)"
    ])

    status_match = search_value([
        r"Current\s*Status\s*[:\-\|]?\s*(Submitted|Pending|Approved|Rejected|Verified|In\s*Process)",
        r"Status\s*[:\-\|]?\s*(Submitted|Pending|Approved|Rejected|Verified|In\s*Process)",
        r"\b(Submitted|Pending|Approved|Rejected|Verified)\b"
    ])
    if not status_match or "application" in status_match.lower() or "f18" in status_match.lower():
        status_match = "Submitted"

    parsed["current_status"] = status_match
    return parsed

# Engine 1: Instant Offline Digital PDF Engine (< 0.05s)
def parse_acknowledgement_pdf(file_bytes):
    try:
        reader = PdfReader(io.BytesIO(file_bytes))
        full_text = ""
        for page in reader.pages:
            extracted = page.extract_text()
            if extracted:
                full_text += extracted + "\n"

        if len(full_text.strip()) < 15:
            return {}, ""

        parsed = extract_fields_from_raw_text(full_text)
        return parsed, full_text
    except Exception:
        return {}, ""

def clean_and_parse_json(text_content):
    txt = text_content.strip()
    match = re.search(r'(\{[\s\S]*\})', txt)
    if match:
        try:
            return json.loads(match.group(1))
        except Exception:
            pass
    try:
        return json.loads(txt)
    except Exception:
        return extract_fields_from_raw_text(text_content)

# Engine 2: 1-Second Google Lens AI Vision
def parse_with_google_lens(file_bytes, mime_type, api_keys):
    if not api_keys:
        return {}, "", "No API Keys Configured"

    b64_data = base64.b64encode(file_bytes).decode('utf-8')
    prompt_text = """You are an expert Google Lens OCR system scanning a CEO Telangana Form-18 Acknowledgement Slip / Graduate Voter Slip.
Extract these exact fields as JSON:
{
  "application_id": "starts with 'F' and digits, e.g. F180928310521426",
  "applicant_name": "Full Applicant Name",
  "gender": "Male or Female",
  "relation_name": "Father / Husband Name",
  "house_number": "House Number",
  "mlc_constituency": "Warangal-Khammam-Nalgonda",
  "district_name": "District Name (e.g. Khammam, Warangal, Nalgonda)",
  "mandal_name": "Mandal if visible on receipt",
  "village_name": "Revenue Village or Ward if visible",
  "current_status": "Submitted",
  "ocr_full_text": "all readable text"
}"""

    payload = {
        "contents": [{
            "parts": [
                {"inline_data": {"mime_type": mime_type, "data": b64_data}},
                {"text": prompt_text}
            ]
        }],
        "generationConfig": {"response_mime_type": "application/json"}
    }

    models = ["gemini-1.5-flash", "gemini-2.0-flash"]
    last_err = ""

    for key in api_keys:
        clean_key = key.strip()
        headers = {
            "x-goog-api-key": clean_key,
            "Content-Type": "application/json"
        }

        for model in models:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={clean_key}"
            try:
                res = requests.post(url, headers=headers, json=payload, timeout=12)
                if res.status_code == 200:
                    body = res.json()
                    text_content = body["candidates"][0]["content"]["parts"][0]["text"]
                    data = clean_and_parse_json(text_content)
                    
                    st_val = data.get("current_status", "")
                    if "application" in st_val.lower() or "f18" in st_val.lower() or not st_val:
                        data["current_status"] = "Submitted"

                    ocr_raw = data.pop("ocr_full_text", "")
                    return data, ocr_raw, "OK"
                else:
                    last_err = f"API Status {res.status_code}"
            except Exception as e:
                last_err = str(e)
                continue

    return {}, "", last_err

# Engine 3: Local Offline Tesseract OCR Fallback (< 0.8s)
def parse_with_offline_ocr(file_bytes):
    if not HAS_PYTESSERACT:
        return {}, "", "Pytesseract Not Installed"
    try:
        img = Image.open(io.BytesIO(file_bytes))
        raw_text = pytesseract.image_to_string(img)
        if len(raw_text.strip()) > 15:
            data = extract_fields_from_raw_text(raw_text)
            if data.get("application_id") or data.get("applicant_name"):
                return data, raw_text, "OK"
        return {}, raw_text, "No Text Found"
    except Exception as ex:
        return {}, "", str(ex)

# Universal Multi-Device Router with Auto-Location Hook
def extract_universal_document(uploaded_file, file_bytes, api_keys):
    filename = uploaded_file.name.lower() if hasattr(uploaded_file, 'name') else "image.jpg"

    if filename.endswith(".pdf"):
        data, raw_txt = parse_acknowledgement_pdf(file_bytes)
        if data.get("application_id") or data.get("applicant_name"):
            return data, raw_txt, "PDF Text Engine", ""

    enhanced_bytes, mime_type = enhance_image_for_ocr(file_bytes)

    lens_data, raw_txt, err_detail = parse_with_google_lens(enhanced_bytes, mime_type, api_keys)
    if lens_data.get("application_id") or lens_data.get("applicant_name"):
        return lens_data, raw_txt, "Google Lens AI", ""

    tess_data, tess_txt, tess_err = parse_with_offline_ocr(enhanced_bytes)
    if tess_data.get("application_id") or tess_data.get("applicant_name"):
        return tess_data, tess_txt, "Offline OCR Engine", ""

    return {}, "", "Failed", err_detail

# Session State Initialization
if "logged_in" not in st.session_state:
    st.session_state.logged_in = False
    st.session_state.username = None
    st.session_state.role = None
    st.session_state.full_name = None

widget_keys = {
    "inp_app_id": "",
    "inp_name": "",
    "inp_gender": "",
    "inp_relation": "",
    "inp_house_no": "",
    "inp_mlc": "Warangal-Khammam-Nalgonda",
    "inp_status": "Submitted",
    "inp_ref_name": "",
    "inp_mobile_no": "",
    "inp_remarks": "",
    "sel_district": "Khammam",
    "sel_mandal": "Khammam Urban",
    "sel_village": "Khammam (M Corp)",
    "custom_village_input": "",
    "last_file_hash": "",
    "lens_detected_raw": "",
    "last_engine": "",
    "last_saved_voter": None,
    "clear_form_trigger": False
}

for k, default_val in widget_keys.items():
    if k not in st.session_state:
        st.session_state[k] = default_val

# ==============================================================================
# AUTHENTICATION SCREEN
# ==============================================================================
if not st.session_state.logged_in:
    render_top_poster()

    _, col_form, _ = st.columns([1, 1.8, 1])

    with col_form:
        tab1, tab2 = st.tabs(["🔑 War Room Sign In", "📝 Volunteer Registration"])

        with tab1:
            with st.form("login_form"):
                uname = st.text_input("Username", placeholder="e.g. admin or volunteer username")
                pword = st.text_input("Password", type="password", placeholder="Enter your password")
                submit = st.form_submit_button("🚀 Sign In to Console", use_container_width=True)
                if submit:
                    user_info = verify_cloud_user(uname, pword)
                    if user_info:
                        fname, role, status = user_info
                        if status != "Approved":
                            st.error("⏳ Account pending War Room Admin approval in Google Sheets.")
                        else:
                            st.session_state.logged_in = True
                            st.session_state.username = uname
                            st.session_state.role = role
                            st.session_state.full_name = fname
                            st.rerun()
                    else:
                        st.error("Invalid Username or Password.")

        with tab2:
            with st.form("register_form"):
                new_name = st.text_input("Full Name", placeholder="Your Full Name")
                new_uname = st.text_input("Desired Username", placeholder="Choose username (e.g. khammam_kavitha)")
                new_pwd = st.text_input("Password", type="password", placeholder="Create password")
                reg_submit = st.form_submit_button("Submit Registration", use_container_width=True)
                if reg_submit:
                    if not new_uname or not new_pwd or not new_name:
                        st.warning("All fields are required.")
                    else:
                        ok, msg = register_cloud_user(new_uname, new_pwd, new_name)
                        if ok:
                            st.success(msg)
                        else:
                            st.error(msg)

        st.markdown("""
        <div class="portal-info-box">
            <h4>🌸 భారత రాష్ట్ర సమితి (BRS) — War Room Console</h4>
            <p><strong>Warangal – Khammam – Nalgonda Graduate MLC Constituency</strong></p>
            <p style="margin-top: 6px;">
                🔍 <strong>Fast 1-Second Auto Scanner:</strong><br>
                Upload any Form-18 PDF, WhatsApp screenshot, or phone photo. Location and voter fields auto-fill automatically.
            </p>
        </div>
        """, unsafe_allow_html=True)

        render_footer()

    st.stop()

# ==============================================================================
# AUTHENTICATED WORKSPACE
# ==============================================================================
configured_keys = get_configured_api_keys()

with st.sidebar:
    st.markdown("""
    <div style="display:flex; align-items:center; gap:8px; margin-bottom:12px;">
        <span style="font-size:24px;">🚗</span>
        <h3 style="margin:0; color:#E61A8D;">BRS War Room</h3>
    </div>
    """, unsafe_allow_html=True)
    st.markdown(f"**Operator:** {st.session_state.full_name}")
    st.markdown(f"**Role:** `{st.session_state.role}`")
    st.caption(f"🔑 Active OCR Engines Loaded: **{len(configured_keys)} Keys**")
    if st.button("Log Out", use_container_width=True):
        st.session_state.logged_in = False
        st.rerun()
    st.divider()

    with st.expander("⚙️ Gemini API Key (For Google Lens)"):
        st.caption("Active keys loaded securely from Streamlit Secrets.")
        custom_k = st.text_input("Add Additional Key", type="password", value=st.session_state.get("custom_gemini_key", ""))
        if custom_k:
            st.session_state["custom_gemini_key"] = custom_k
            configured_keys = get_configured_api_keys()

render_top_poster()

# Top Tab Navigation
if st.session_state.role == "Admin":
    main_tab1, main_tab2, main_tab3 = st.tabs([
        "📥 Data Ingestion & Form-18 Processing", 
        "📊 War Room Analytics & Mandal Breakdown",
        "👥 Volunteer Management & Access Control"
    ])
else:
    main_tab1 = st.container()

# ==============================================================================
# TAB 1: FORM-18 ENTRY & AUTO-LOCATION PIPELINE
# ==============================================================================
with main_tab1:
    upload_col, data_col = st.columns([1, 1.25], gap="large")

    with upload_col:
        st.markdown("""
        <div class="lens-header-card">
            <div class="lens-icon-badge">⚡</div>
            <div>
                <div class="lens-title">Instant Form-18 Scanner</div>
                <div class="lens-desc">Auto-Extracts Voter Details & Auto-Detects Jurisdiction Location</div>
            </div>
        </div>
        """, unsafe_allow_html=True)

        input_choice = st.radio("Choose Input Method:", ["📁 Upload File (Screenshot/JPEG/PDF)", "📷 Live Camera Scan"], horizontal=True)

        target_file_obj = None
        target_bytes = None

        if input_choice == "📁 Upload File (Screenshot/JPEG/PDF)":
            target_file_obj = st.file_uploader(
                "Drop Form-18 Screenshot or Document",
                type=["pdf", "png", "jpg", "jpeg", "webp"],
                key="form18_universal_uploader"
            )
            if target_file_obj:
                target_bytes = target_file_obj.getvalue()
        else:
            cam_pic = st.camera_input("Point camera at Form-18 slip", key="form18_camera_scanner")
            if cam_pic:
                target_file_obj = cam_pic
                target_bytes = cam_pic.getvalue()

        if target_bytes:
            current_hash = hashlib.md5(target_bytes).hexdigest()

            if st.session_state["last_file_hash"] != current_hash:
                with st.spinner("⚡ Extracting voter data & fetching location..."):
                    extracted_info, raw_ocr, engine_used, err_detail = extract_universal_document(target_file_obj, target_bytes, configured_keys)

                    if extracted_info.get("application_id") or extracted_info.get("applicant_name"):
                        st.session_state["inp_app_id"] = str(extracted_info.get("application_id", ""))
                        st.session_state["inp_name"] = str(extracted_info.get("applicant_name", ""))
                        st.session_state["inp_gender"] = str(extracted_info.get("gender", ""))
                        st.session_state["inp_relation"] = str(extracted_info.get("relation_name", ""))
                        st.session_state["inp_house_no"] = str(extracted_info.get("house_number", ""))
                        st.session_state["inp_mlc"] = str(extracted_info.get("mlc_constituency", "")) or "Warangal-Khammam-Nalgonda"
                        st.session_state["inp_status"] = str(extracted_info.get("current_status", "Submitted"))
                        
                        # AUTOMATIC DEEP LOCATION FETCHING
                        hint_dist = str(extracted_info.get("district_name", "")).strip()
                        search_corpus = f"{hint_dist} {extracted_info.get('mandal_name', '')} {extracted_info.get('village_name', '')} {raw_ocr}"
                        det_district, det_mandal, det_village = auto_detect_jurisdiction(search_corpus, hint_dist)

                        st.session_state["sel_district"] = det_district
                        st.session_state["sel_mandal"] = det_mandal
                        st.session_state["sel_village"] = det_village

                        st.session_state["lens_detected_raw"] = raw_ocr
                        st.session_state["last_file_hash"] = current_hash
                        st.session_state["last_engine"] = engine_used
                        st.rerun()
                    else:
                        st.error(f"Could not parse document. {err_detail}")

        if st.session_state["inp_app_id"]:
            engine_label = st.session_state.get("last_engine", "Extracted")
            st.success(f"✅ **{engine_label}**: Autofilled **{st.session_state['inp_name']}** (`{st.session_state['inp_app_id']}`)")
            st.caption(f"📍 **Auto-Detected Location:** `{st.session_state['sel_district']}` ➜ `{st.session_state['sel_mandal']}` ➜ `{st.session_state['sel_village']}`")
            
            if st.session_state["lens_detected_raw"]:
                with st.expander("📋 Lens Detected Raw Text"):
                    st.text(st.session_state["lens_detected_raw"][:800])

    with data_col:
        st.markdown("#### 2. Review & Tag Jurisdiction Details")

        st.markdown('<div class="voter-card-container">', unsafe_allow_html=True)
        st.markdown("##### 👤 Applicant Information")
        c1, c2 = st.columns(2)
        app_id = c1.text_input("Application ID", key="inp_app_id")
        name = c2.text_input("Applicant Name", key="inp_name")

        c3, c4, c5 = st.columns(3)
        gender = c3.text_input("Gender", key="inp_gender")
        relation = c4.text_input("Relation Name", key="inp_relation")
        house_no = c5.text_input("House Number", key="inp_house_no")

        c6, c7 = st.columns(2)
        mlc_const = c6.text_input("Constituency", key="inp_mlc")
        status = c7.text_input("Status", key="inp_status")

        st.markdown("---")
        
        # Jurisdiction Header with Quick Live Location Action
        j_col1, j_col2 = st.columns([1.6, 1])
        with j_col1:
            st.markdown("##### 📍 Tag Jurisdiction (Auto-Fetched)")
        with j_col2:
            if st.button("📍 Fetch Device Location", use_container_width=True):
                dev_loc = fetch_device_location()
                if dev_loc:
                    st.toast(f"Detected Area: {dev_loc}")
                    d_d, d_m, d_v = auto_detect_jurisdiction(dev_loc)
                    st.session_state["sel_district"] = d_d
                    st.session_state["sel_mandal"] = d_m
                    st.session_state["sel_village"] = d_v
                    st.rerun()
                else:
                    st.caption("Location detection unavailable.")
        
        all_districts = list(JURISDICTION_DATA.keys())
        if st.session_state["sel_district"] not in all_districts:
            st.session_state["sel_district"] = all_districts[0]

        selected_district = st.selectbox(
            "Select District", 
            all_districts, 
            key="sel_district"
        )
        
        available_mandals = sorted(list(JURISDICTION_DATA[selected_district].keys()))
        if st.session_state.get("sel_mandal") not in available_mandals:
            st.session_state["sel_mandal"] = available_mandals[0]

        selected_mandal = st.selectbox(
            "Select Mandal", 
            available_mandals, 
            key="sel_mandal"
        )
        
        village_options = sorted(JURISDICTION_DATA[selected_district][selected_mandal]) + ["Other / Enter Manually"]
        if st.session_state.get("sel_village") not in village_options:
            st.session_state["sel_village"] = village_options[0]

        selected_village = st.selectbox(
            "Select Revenue Village / Ward", 
            village_options, 
            key="sel_village"
        )
        
        if selected_village == "Other / Enter Manually":
            final_village = st.text_input("Enter Revenue Village / Ward / Colony Name", placeholder="Type village or ward name", key="custom_village_input")
        else:
            final_village = selected_village

        st.markdown("---")
        st.markdown("##### 🤝 Party Volunteer & Reference Details")
        r1, r2 = st.columns(2)
        ref_name = r1.text_input("Party Reference / Cadre Name", placeholder="Mandal Incharge / Cadre Name", key="inp_ref_name")
        mobile_no = r2.text_input("Voter Mobile Number", placeholder="10-digit mobile number", key="inp_mobile_no")
        
        clean_mobile = re.sub(r'[^0-9]', '', mobile_no.strip())
        is_mobile_valid = True
        if clean_mobile:
            if not re.match(r'^[6-9]\d{9}$', clean_mobile):
                is_mobile_valid = False
                st.caption("⚠️ Please enter a valid 10-digit Indian mobile number starting with 6, 7, 8, or 9.")

        remarks = st.text_area("Remarks / Notes", placeholder="e.g., Form-18 acknowledged, Degree certificate verified, Supporter", key="inp_remarks")

        save_btn = st.button("🚗 Save & Submit to BRS Voter Database", use_container_width=True)
        st.markdown('</div>', unsafe_allow_html=True)

        # 📲 1-Click WhatsApp Voter Confirmation Card
        if st.session_state.get("last_saved_voter"):
            voter = st.session_state["last_saved_voter"]
            v_name = voter.get("name", "")
            v_id = voter.get("app_id", "")
            v_phone = voter.get("mobile", "")
            v_const = voter.get("constituency", "Warangal-Khammam-Nalgonda")

            st.markdown('<div class="wa-card">', unsafe_allow_html=True)
            st.markdown(f"**🎉 Successfully Registered:** `{v_name}` ({v_id})")
            
            if v_phone and re.match(r'^[6-9]\d{9}$', v_phone):
                msg_body = (
                    f"🌸 *భారత రాష్ట్ర సమితి (BRS) — War Room*\n\n"
                    f"నమస్కారం {v_name} గారు,\n"
                    f"మీ MLC గ్రాడ్యుయేట్ ఓటర్ నమోదు (Form-18) దరఖాస్తు విజయవంతంగా BRS War Room రికార్డులలో నమోదయింది.\n\n"
                    f"📌 *Application ID:* {v_id}\n"
                    f"📍 *Constituency:* {v_const}\n\n"
                    f"నల్గొండ - వరంగల్ - ఖమ్మం గ్రాడ్యుయేట్ ఎమ్మెల్సీ ఎన్నికల్లో మన ఓటు — *కారు గుర్తుకే* 🚗"
                )
                encoded_msg = urllib.parse.quote(msg_body)
                wa_url = f"https://wa.me/91{v_phone}?text={encoded_msg}"
                st.link_button(f"📲 Send Instant WhatsApp Confirmation to {v_phone}", wa_url, use_container_width=True)
            else:
                st.caption("ℹ️ Voter mobile number not provided. Record saved to Central Database.")
            st.markdown('</div>', unsafe_allow_html=True)

        if save_btn:
            if not app_id or not name:
                st.error("Application ID and Applicant Name are mandatory.")
            elif clean_mobile and not is_mobile_valid:
                st.error("Please provide a valid 10-digit mobile number or leave it blank.")
            else:
                ws, err = get_voter_worksheet()
                if ws is None:
                    st.error(f"Database Connection Failed: {err}")
                else:
                    try:
                        rows = ws.get_all_values()
                        header_row = rows[0] if rows else VOTER_HEADERS
                        idx = header_row.index("Application ID") if "Application ID" in header_row else 1
                        existing_ids = [r[idx] for r in rows[1:] if len(r) > idx]

                        if app_id in existing_ids:
                            st.warning(f"⚠️ Duplicate Detected! Application ID {app_id} already exists in database.")
                        else:
                            new_entry = [
                                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                app_id, name, gender, relation, house_no,
                                mlc_const, selected_district, status,
                                selected_district, selected_mandal, final_village,
                                ref_name, clean_mobile, remarks, st.session_state.username
                            ]
                            ws.append_row(new_entry)
                            
                            st.session_state["last_saved_voter"] = {
                                "name": name,
                                "app_id": app_id,
                                "mobile": clean_mobile,
                                "constituency": mlc_const
                            }

                            st.success(f"🎉 Successfully Ingested: {name} ({app_id}) to BRS Central Records!")
                            
                            st.session_state["clear_form_trigger"] = True
                            st.rerun()
                    except Exception as ex:
                        st.error(f"Error appending row: {ex}")

    render_footer()

# ==============================================================================
# TAB 2: WAR ROOM ANALYTICS & DEMOGRAPHICS
# ==============================================================================
if st.session_state.role == "Admin":
    with main_tab2:
        st.markdown("### 📊 Constituency Consolidation Dashboard")

        ws, err = get_voter_worksheet()
        if ws is None:
            st.error(f"Cannot load live analytics: {err}")
        else:
            try:
                sheet_data = ws.get_all_values()
                if len(sheet_data) <= 1:
                    st.info("No applications recorded yet.")
                else:
                    df = pd.DataFrame(sheet_data[1:], columns=sheet_data[0])

                    today_str = datetime.now().strftime("%Y-%m-%d")
                    today_votes = df[df["Timestamp"].str.startswith(today_str)].shape[0] if "Timestamp" in df.columns else 0

                    m1, m2, m3, m4 = st.columns(4)
                    total_votes = len(df)
                    unique_voters = df["Application ID"].nunique() if "Application ID" in df.columns else total_votes
                    active_operators = df["Operator Username"].nunique() if "Operator Username" in df.columns else 1

                    m1.metric("Total Ingested Votes", f"{total_votes:,}")
                    m2.metric("Today's Mobilization", f"{today_votes:,}")
                    m3.metric("Unique Verified Voters", f"{unique_voters:,}")
                    m4.metric("Active War Room Cadre", f"{active_operators}")

                    st.write("")
                    csv_bytes = df.to_csv(index=False).encode('utf-8')
                    st.download_button(
                        label="📥 Download Complete Voter Database (.CSV)",
                        data=csv_bytes,
                        file_name=f"BRS_MLC_Voters_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
                        mime="text/csv",
                        use_container_width=True
                    )

                    st.divider()

                    # Demographic Insights Card
                    st.subheader("🎯 Voter Demographic Insights")
                    demo_col1, demo_col2 = st.columns([1, 1.4])
                    with demo_col1:
                        if "Gender" in df.columns:
                            gender_series = df["Gender"].str.capitalize().value_counts().reset_index()
                            gender_series.columns = ["Gender", "Count"]
                            st.write("**Gender Distribution**")
                            st.dataframe(gender_series, use_container_width=True, hide_index=True)
                    with demo_col2:
                        if "Gender" in df.columns:
                            st.bar_chart(gender_series.set_index("Gender"), color="#E61A8D")

                    st.divider()

                    # Operator & Cadre Leaderboard
                    lead_col1, lead_col2 = st.columns(2)
                    with lead_col1:
                        st.subheader("🏆 Top Operator Leaderboard")
                        if "Operator Username" in df.columns:
                            operator_counts = df["Operator Username"].value_counts().reset_index()
                            operator_counts.columns = ["Operator", "Voters Ingested"]
                            st.dataframe(operator_counts, use_container_width=True, hide_index=True)

                    with lead_col2:
                        st.subheader("🤝 Top Party Reference / Cadre")
                        if "Reference Name" in df.columns:
                            valid_refs = df[df["Reference Name"].str.strip() != ""]
                            if not valid_refs.empty:
                                ref_counts = valid_refs["Reference Name"].value_counts().head(10).reset_index()
                                ref_counts.columns = ["Reference / Cadre", "Total Mobilized"]
                                st.dataframe(ref_counts, use_container_width=True, hide_index=True)
                            else:
                                st.caption("No party references tagged yet.")

                    st.divider()

                    st.subheader("📍 Mandal-Wise Mobilization Breakdown")
                    d_col1, _ = st.columns([1, 2])
                    with d_col1:
                        dist_filter = st.selectbox(
                            "Filter by Revenue District",
                            ["All Districts"] + sorted(list(df["Jurisdiction District"].dropna().unique()))
                        )

                    filtered_df = df if dist_filter == "All Districts" else df[df["Jurisdiction District"] == dist_filter]

                    if "Mandal" in filtered_df.columns and not filtered_df.empty:
                        mandal_counts = filtered_df["Mandal"].value_counts().reset_index()
                        mandal_counts.columns = ["Mandal", "Total Ingested Votes"]

                        t_col, c_col = st.columns([1, 1.4])
                        with t_col:
                            st.write(f"**Mandal Summary ({dist_filter})**")
                            st.dataframe(mandal_counts, use_container_width=True, hide_index=True)
                        with c_col:
                            st.write(f"**Mandal Distribution Chart**")
                            st.bar_chart(mandal_counts.set_index("Mandal"), color="#E61A8D")

                    with st.expander("📄 View Latest 50 Ingested Voter Records"):
                        st.dataframe(df.tail(50), use_container_width=True)

            except Exception as e:
                st.error(f"Error computing dashboard analytics: {e}")

        render_footer()

# ==============================================================================
# TAB 3: VOLUNTEER MANAGEMENT & ACCESS CONTROL (ADMIN ONLY)
# ==============================================================================
if st.session_state.role == "Admin":
    with main_tab3:
        st.markdown("### 👥 Central Volunteer Control Room")
        st.caption("All volunteer accounts are permanently stored and managed in your Google Sheets `Users` tab.")

        users_df = load_all_users_from_cloud()

        if users_df.empty or "Username" not in users_df.columns:
            st.warning("No volunteer accounts found in Google Sheets.")
        else:
            total_volunteers = len(users_df)
            approved_count = len(users_df[users_df["Status"] == "Approved"])
            pending_count = len(users_df[users_df["Status"] == "Pending"])
            
            online_count = 0
            online_statuses = {}
            for _, u_row in users_df.iterrows():
                is_on, last_seen_text = is_user_online(u_row.get("Last Active", ""))
                online_statuses[u_row["Username"]] = (is_on, last_seen_text)
                if is_on:
                    online_count += 1

            k1, k2, k3, k4 = st.columns(4)
            k1.metric("Total Enrolled Volunteers", f"{total_volunteers}")
            k2.metric("Active Online Volunteers", f"🟢 {online_count}")
            k3.metric("Approved Access", f"{approved_count}")
            k4.metric("Pending Approvals", f"⏳ {pending_count}")

            st.divider()

            st.subheader("📋 Volunteer Roster & Credentials")

            status_filter = st.radio(
                "Filter Volunteer List:", 
                ["All Volunteers", "Pending Only", "Approved Only", "Online Now 🟢"], 
                horizontal=True
            )

            display_df = users_df.copy()
            if status_filter == "Pending Only":
                display_df = display_df[display_df["Status"] == "Pending"]
            elif status_filter == "Approved Only":
                display_df = display_df[display_df["Status"] == "Approved"]
            elif status_filter == "Online Now 🟢":
                online_usernames = [u for u, (on, _) in online_statuses.items() if on]
                display_df = display_df[display_df["Username"].isin(online_usernames)]

            if display_df.empty:
                st.info("No volunteers match this filter.")
            else:
                for _, u_row in display_df.iterrows():
                    u_name = u_row["Username"]
                    f_name = u_row["Full Name"]
                    u_pass = u_row["Password"]
                    u_status = u_row["Status"]
                    is_on, last_seen = online_statuses.get(u_name, (False, "Never"))

                    status_badge = "🟢 **Online**" if is_on else f"⚪ **Offline** ({last_seen})"
                    approval_badge = "✅ Approved" if u_status == "Approved" else "⏳ Pending Approval"

                    with st.container():
                        st.markdown(f"""
                        <div class="volunteer-admin-card">
                            <div style="display:flex; justify-content:space-between; align-items:center;">
                                <div>
                                    <span style="font-size:16px; font-weight:800; color:var(--label-color);">{f_name}</span>
                                    <span style="font-size:13px; color:var(--text-sub); margin-left:8px;">(@{u_name})</span>
                                </div>
                                <div>
                                    <span style="font-size:13px; font-weight:700; margin-right:12px;">{status_badge}</span>
                                    <span style="font-size:13px; font-weight:700; color:{'#2E7D32' if u_status == 'Approved' else '#E65100'};">{approval_badge}</span>
                                </div>
                            </div>
                            <div style="margin-top:8px; font-size:13px; color:var(--text-main);">
                                🔑 <strong>Password:</strong> <code>{u_pass}</code> | <strong>Role:</strong> {u_row.get('Role', 'Staff')} | <strong>Enrolled:</strong> {u_row.get('Created At', 'N/A')}
                            </div>
                        </div>
                        """, unsafe_allow_html=True)

                        ac1, ac2, ac3, ac4 = st.columns([1, 1, 1.2, 1.4])

                        with ac1:
                            if u_status == "Pending":
                                if st.button(f"Approve ✅", key=f"apprv_{u_name}", use_container_width=True):
                                    update_user_status_cloud(u_name, "Approved")
                                    st.success(f"Approved {f_name}")
                                    st.rerun()
                            else:
                                if u_name != "admin":
                                    if st.button(f"Revoke ⏸️", key=f"revk_{u_name}", use_container_width=True):
                                        update_user_status_cloud(u_name, "Pending")
                                        st.warning(f"Revoked {f_name}")
                                        st.rerun()

                        with ac2:
                            if u_name != "admin":
                                if st.button(f"Delete 🗑️", key=f"del_{u_name}", use_container_width=True):
                                    delete_user_cloud(u_name)
                                    st.error(f"Deleted {f_name}")
                                    st.rerun()

                        with ac3:
                            with st.popover(f"Reset Password 🔒"):
                                new_pwd_val = st.text_input("New Password", key=f"reset_pwd_{u_name}")
                                if st.button("Confirm Reset", key=f"btn_reset_{u_name}"):
                                    if new_pwd_val:
                                        reset_user_password_cloud(u_name, new_pwd_val)
                                        st.success(f"Password reset for {u_name}!")
                                        st.rerun()

                        with ac4:
                            dispatch_msg = (
                                f"🌸 *BRS War Room Console — Login Credentials*\n\n"
                                f"నమస్కారం {f_name} గారు,\n"
                                f"మీ వాలంటీర్ ఖాతా BRS MLC Console లో ఆమోదించబడింది.\n\n"
                                f"👤 *Username:* {u_name}\n"
                                f"🔑 *Password:* {u_pass}\n"
                                f"🌐 *Console Link:* https://brs-mlc-voter-console.streamlit.app\n\n"
                                f"నల్గొండ - వరంగల్ - ఖమ్మం గ్రాడ్యుయేట్ ఎమ్మెల్సీ ఎన్నికల్లో మన ఓటు — *కారు గుర్తుకే* 🚗"
                            )
                            wa_dispatch_url = f"https://wa.me/?text={urllib.parse.quote(dispatch_msg)}"
                            st.link_button("📲 Share Credentials", wa_dispatch_url, use_container_width=True)

            st.divider()

            # Direct Volunteer Enrollment
            st.subheader("➕ Direct Volunteer Enrollment (Admin)")
            with st.form("admin_create_volunteer_form"):
                ca1, ca2, ca3 = st.columns(3)
                ad_name = ca1.text_input("Full Name", placeholder="e.g. Ramesh Reddy")
                ad_uname = ca2.text_input("Username", placeholder="e.g. warangal_ramesh")
                ad_pwd = ca3.text_input("Assign Password", placeholder="e.g. BRS@2026")
                add_sub = st.form_submit_button("Create & Pre-Approve Volunteer", use_container_width=True)
                if add_sub:
                    if not ad_name or not ad_uname or not ad_pwd:
                        st.warning("All fields are required.")
                    else:
                        ok, msg = register_cloud_user(ad_uname, ad_pwd, ad_name)
                        if ok:
                            update_user_status_cloud(ad_uname, "Approved")
                            st.success(f"Volunteer '{ad_name}' created and pre-approved!")
                            st.rerun()
                        else:
                            st.error(msg)

        render_footer()
