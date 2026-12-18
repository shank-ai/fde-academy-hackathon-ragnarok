"""Configuration and constants for the LaneSure claims assistant."""
import os
from datetime import date

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(APP_DIR)
DATA_DIR = os.environ.get(
    "DATA_DIR", os.path.join(REPO_ROOT, "data")
)
SCENARIO_DATE = date(2026, 12, 18)  # "today" in any question per hackathon/DATA.md

CACHE_PATH = os.path.join(APP_DIR, "media_cache.json")

# Effective dates parsed from the wording versions / approval addendum.
WORDING_VERSIONS = [
    ("v5", date(2026, 12, 15), "15_Policy_Wording_Private_Car_v5.pdf"),
    ("v4", date(2026, 10, 1), "01_Policy_Wording_Private_Car_v4.pdf"),
    ("v3", date(2025, 4, 1), "02_Policy_Wording_Private_Car_v3.pdf"),
]
ADDENDUM_EFFECTIVE = date(2027, 1, 1)

# Circular / bulletin / SOP source filenames and clause locators used in citations.
SOURCES = {
    "v3": "02_Policy_Wording_Private_Car_v3.pdf",
    "v4": "01_Policy_Wording_Private_Car_v4.pdf",
    "v5": "15_Policy_Wording_Private_Car_v5.pdf",
    "addon": "03_Addon_Covers_Wording.pdf",
    "sop": "04_Claims_Desk_SOP.docx",
    "sop_draft": "25_Claims_Desk_SOP_v2.4_under_review.docx",
    "guidelines": "05_Surveyor_Guidelines.pdf",
    "rate_tables": "06_Rate_Tables.xlsx",
    "network": "07_Network_Garages_as_of_2026-11-01.xlsx",
    "faq": "08_Customer_FAQ.md",
    "brochure": "09_Product_Brochure_2026.pdf",
    "manual": "16_Motor_Claims_Manual_2026.pdf",
    "grievance": "14_Grievance_Redressal_Policy.pdf",
    "addendum": "20_Rate_Card_Addendum_RC-2027-01.pdf",
    "labour": "26_Labour_Rate_Card_2026.xlsx",
    "authorisation": "Authorisation_CL-26-0002846_scan.pdf",
    "field_note": "SV-26-0002811_field_note.jpg",
    "chat": "chat_screenshot_CL-26-0001886.png",
    "fax": "fax_2026-12-11_0937.pdf",
    "recording": "helpline_recording_0412.wav",
    "siu": "23_SIU_Case_Summaries_Nov2026.pdf",
    "circular41": "Circular_LS-CL-2026-41_scanned.pdf",
    "circular43": "Circular_LS-CL-2026-43.pdf",
    "circular44": "Circular_LS-CL-2026-44_scanned.pdf",
    "circular33": "Circular_LS-CL-2026-33_scanned.pdf",
    "circular36": "Circular_LS-CL-2026-36.pdf",
    "memo_north2": "Memo_NR-2_2026-14_Delhi_NCR.pdf",
    "it_export": "24_IT_Service_Desk_Export_Dec2026.csv",
}
