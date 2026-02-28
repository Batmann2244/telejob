import os
import csv
import logging
import asyncio
from datetime import datetime
from telethon import TelegramClient

# --- CONFIGURATION ---
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
TRAINING_FILE = os.path.join(DATA_DIR, "training_data.csv")
CONFIG_FILE = 'telegram_config.json'
REPORT_TIME = "20:00"  # 8 PM IST? Adjust as needed.

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def send_daily_digest():
    import json
    with open(CONFIG_FILE, 'r') as f:
        config = json.load(f)
    
    API_ID = config['api_id']
    API_HASH = config['api_hash']
    BOT_TOKEN = config['bot_token']
    DEST_CHAT_ID = config['destination_chat_id']

    client = TelegramClient('digest_bot_session', API_ID, API_HASH)
    await client.start(bot_token=BOT_TOKEN)

    try:
        # 1. Read the training data (which logs every click)
        if not os.path.exists(TRAINING_FILE):
            await client.send_message(DEST_CHAT_ID, "📊 **Daily Digest:** No data logged today.")
            return

        applied_count = 0
        trash_count = 0
        companies = []
        
        # Calculate "today" based on server time (UTC) or adjust for IST
        # Assuming logs are ISO format
        today_str = datetime.now().strftime("%Y-%m-%d")
        
        with open(TRAINING_FILE, 'r', encoding='utf-8') as f:
            reader = csv.reader(f)
            next(reader, None)  # Skip header
            for row in reader:
                # row = [text, label, source, timestamp]
                if len(row) < 4: continue
                
                timestamp = row[3] # ISO string
                label = row[1]
                text = row[0]
                
                if today_str in timestamp:
                    if label == '1':
                        applied_count += 1
                        # Extract Company Name (Heuristic: first line often has it)
                        # This is rough but gives a snapshot
                        first_line = text.split('\n')[0][:30]
                        companies.append(first_line)
                    elif label == '0':
                        trash_count += 1
        
        # 2. Format Message
        if applied_count == 0 and trash_count == 0:
            msg = "📊 **Daily Digest**\n\nNo activity recorded today. Take a break! 😴"
        else:
            company_list = "\n".join([f"• {c}" for c in companies[:5]])
            if len(companies) > 5:
                company_list += f"\n...and {len(companies)-5} more."
                
            msg = (
                f"📊 **Daily Recap** ({today_str})\n\n"
                f"✅ **Applied:** {applied_count}\n"
                f"🗑️ **Skipped:** {trash_count}\n\n"
                f"**Top Applications:**\n{company_list}\n\n"
                f"Great work! 🚀"
            )

        await client.send_message(DEST_CHAT_ID, msg)
        logger.info("✅ Daily digest sent.")
        
    except Exception as e:
        logger.error(f"❌ Digest Error: {e}")
    finally:
        await client.disconnect()

if __name__ == "__main__":
    asyncio.run(send_daily_digest())
