import os
from notion_client import Client
from datetime import datetime
import logging
import re

# Set up logging
logger = logging.getLogger(__name__)

# --- CONFIGURATION ---
# You need to provide these two values in your .env file or hardcode them here (not recommended for sharing)
NOTION_TOKEN = os.getenv("NOTION_TOKEN")
NOTION_DB_ID = os.getenv("NOTION_DB_ID")

notion = None
if NOTION_TOKEN:
    try:
        notion = Client(auth=NOTION_TOKEN)
    except Exception as e:
        logger.error(f"Failed to init Notion client: {e}")

def add_to_notion(job_text, source="Telegram"):
    """
    Parses a raw job text and adds a row to the Notion database.
    Expected Columns in Notion DB:
    - Role (Title)
    - Company (Text)
    - Status (Select: 'Applied')
    - Source (Select: 'Telegram', 'LinkedIn')
    - Applied Date (Date)
    - Link (URL)
    """
    if not notion:
        logger.warning("⚠️ Notion Token missing. Skipping Notion sync.")
        return False
    if not NOTION_DB_ID:
        logger.warning("⚠️ Notion Database ID missing. Skipping Notion sync.")
        return False

    try:
        # 1. Parse the Job Text (Heuristic)
        lines = [l.strip() for l in job_text.split('\n') if l.strip()]
        
        # Extract Link
        link = None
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
        for line in lines:
            if "hiring" in line.lower() or " at " in line.lower():
                company = line[:50]
                break

        # 2. Create Page in Notion
        # Note: We must construct properties carefully to match Notion's API format
        properties = {
            "Role": {"title": [{"text": {"content": title}}]},
            "Status": {"select": {"name": "Applied"}},
            "Source": {"select": {"name": source}},
            "Applied Date": {"date": {"start": datetime.now().strftime("%Y-%m-%d")}},
        }
        
        # Only add Link and Company if they are not None/Empty (Notion API can be strict)
        if link:
            properties["Link"] = {"url": link}
        
        # Assuming "Company" is a Text (Rich Text) property in Notion
        if company:
            properties["Company"] = {"rich_text": [{"text": {"content": company}}]}

        notion.pages.create(
            parent={"database_id": NOTION_DB_ID},
            properties=properties
        )
        logger.info(f"✅ Added to Notion: {title}")
        return True
    except Exception as e:
        logger.error(f"❌ Notion Error: {e}")
        return False
