import gspread
from oauth2client.service_account import ServiceAccountCredentials
import logging
import re
import os
from datetime import datetime

# --- CONFIGURATION ---
SCOPE = ['https://spreadsheets.google.com/feeds', 'https://www.googleapis.com/auth/drive']
CREDENTIALS_FILE = 'google_sheet_creds.json'  # You need to upload this file!
SHEET_NAME = 'Job Applications' # Create a sheet with this name

logger = logging.getLogger(__name__)

def add_to_sheet(job_text, source="Telegram"):
    """
    Parses job text and appends a row to Google Sheets.
    Columns: [Date, Role/Title, Company, Link, Status, Source]
    """
    if not os.path.exists(CREDENTIALS_FILE):
        logging.warning(f"⚠️ Google Sheet credentials file '{CREDENTIALS_FILE}' not found. Skipping sync.")
        return False

    try:
        # 1. Connect to Google Sheets
        creds = ServiceAccountCredentials.from_json_keyfile_name(CREDENTIALS_FILE, SCOPE)
        client = gspread.authorize(creds)
        sheet = client.open(SHEET_NAME).sheet1  # Open the first tab

        # 2. Parse the Job Text (Heuristic)
        lines = [l.strip() for l in job_text.split('\n') if l.strip()]
        
        # Extract Link
        link = "No Link"
        match = re.search(r'(https?://\S+)', job_text)
        if match:
            link = match.group(1)
            
        # Extract Title (First non-metadata line)
        title = "Unknown Role"
        for line in lines:
            if "Source:" in line or "Posted At:" in line or "Found At:" in line or "http" in line:
                continue
            title = line[:100]  # First meaningful line is usually the title
            break
            
        # Extract Company (Often the second line or mentions "Hiring")
        company = "Unknown Company"
        # Very naive company extractor: look for lines with "Hiring" or "at"
        for line in lines:
            if "hiring" in line.lower() or " at " in line.lower():
                company = line[:50]
                break

        # 3. Append Row
        today = datetime.now().strftime("%Y-%m-%d")
        row = [today, title, company, link, "Applied", source]
        
        sheet.append_row(row)
        logging.info(f"✅ Added to Google Sheet: {title} @ {company}")
        return True

    except Exception as e:
        logging.error(f"❌ Google Sheet Error: {e}")
        return False
