"""linkedin_siphon.py — LinkedIn Job Scraper (V2)

Changes from V1:
 - Cross-pipeline dedup via shared_db (won't resend jobs already seen from Telegram)
 - Health check: alerts on Telegram if cookie is dead (0 results for 3 runs)
 - Source quality tracked per-job in shared_db
"""
import logging
import requests
import os
import json
import re
import time
import random
from bs4 import BeautifulSoup
from dotenv import load_dotenv
import asyncio
from telethon import TelegramClient, Button
from datetime import datetime

import sys
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from shared_db import (
    is_duplicate, mark_as_seen, compute_hash,
    log_health, is_pipeline_dead,
)

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG_FILE = "linkedin.log"
logging.basicConfig(
    filename=LOG_FILE, level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
console = logging.StreamHandler()
console.setLevel(logging.INFO)
console.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
logging.getLogger("").addHandler(console)

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
load_dotenv()
LINKEDIN_COOKIE = os.getenv("LINKEDIN_COOKIE")
CONFIG_FILE = "telegram_config.json"
GEMINI_API_KEY = os.getenv("API_KEY")

BASE_URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
PARAMS = {
    "keywords": "backend developer",
    "location": "Bangalore Urban, Karnataka, India",
    "f_TPR": "r86400",
    "sortBy": "DD",
    "start": 0,
}

with open(CONFIG_FILE) as f:
    config = json.load(f)

API_ID       = config["api_id"]
API_HASH     = config["api_hash"]
BOT_TOKEN    = config["bot_token"]
DEST_CHAT_ID = config["destination_chat_id"]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/91.0.4472.124 Safari/537.36"
    ),
    "Cookie": f"li_at={LINKEDIN_COOKIE}",
    "Accept-Language": "en-US,en;q=0.9",
}

# ---------------------------------------------------------------------------
# Regex pre-filter
# ---------------------------------------------------------------------------
NEGATIVE_KEYWORDS = [
    r"(?i)5\+\s*years", r"(?i)6\+\s*years", r"(?i)senior", r"(?i)principal",
    r"(?i)manager", r"(?i)architect", r"(?i)\.net\b", r"(?i)mainframe",
    r"(?i)2\+\s*years", r"(?i)3\+\s*years", r"(?i)4\+\s*years",
]
NEG_REGEX = [re.compile(n) for n in NEGATIVE_KEYWORDS]


def regex_ok(text: str) -> bool:
    return not any(r.search(text) for r in NEG_REGEX)


# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------

def encode_btn(action: str, hash_: str) -> bytes:
    return f"{action}:{hash_}".encode()


async def send_telegram_alert(job: dict, jd_text: str):
    client = TelegramClient("linkedin_bot_session", API_ID, API_HASH)
    await client.start(bot_token=BOT_TOKEN)
    try:
        found_at = datetime.now().strftime("%d %b, %H:%M")
        h = compute_hash(jd_text or job["title"] + job["company"])

        buttons = [
            [Button.inline("✅ Applied",       encode_btn("applied", h)),
             Button.inline("🗑️ Trash",         encode_btn("trash",   h))],
        ]

        caption = (
            f"🔵 **LinkedIn**\n"
            f"**{job['title']}**\n"
            f"🏢 {job['company']}\n"
            f"📍 {job['location']}\n"
            f"⏰ **Age:** {job['time_posted']}\n"
            f"📅 **Found:** {found_at}\n\n"
            f"📝 {job['snippet'][:300]}…\n\n"
            f"🔗 {job['link']}"
        )
        await client.send_message(DEST_CHAT_ID, caption, buttons=buttons, link_preview=False)
        logging.info(f"✅ Sent: {job['title']} @ {job['company']}")
    except Exception as e:
        logging.error(f"Telegram error: {e}")
    finally:
        await client.disconnect()


async def send_health_alert(message: str):
    client = TelegramClient("linkedin_bot_session", API_ID, API_HASH)
    await client.start(bot_token=BOT_TOKEN)
    try:
        await client.send_message(DEST_CHAT_ID, message)
    finally:
        await client.disconnect()


# ---------------------------------------------------------------------------
# Scraper
# ---------------------------------------------------------------------------

def scrape_jobs():
    logging.info("🕵️ LinkedIn Siphon V2 starting…")
    jobs_sent = 0

    for start in range(0, 101, 25):
        logging.info(f"📄 Page {start // 25 + 1}…")
        PARAMS["start"] = start
        try:
            resp = requests.get(BASE_URL, params=PARAMS, headers=HEADERS, timeout=20)
            if resp.status_code != 200:
                logging.error(f"LinkedIn API error: {resp.status_code}")
                break

            soup = BeautifulSoup(resp.text, "html.parser")
            cards = soup.find_all("li")

            for card in cards:
                try:
                    title_tag = card.find("h3", class_="base-search-card__title")
                    if not title_tag:
                        continue
                    title    = title_tag.text.strip()
                    company  = card.find("h4").text.strip()
                    location = card.find("span", class_="job-search-card__location").text.strip()
                    time_tag = card.find("time")
                    time_posted = time_tag.text.strip() if time_tag else "Recently"
                    link_tag = card.find("a", class_="base-card__full-link")
                    link = link_tag["href"] if link_tag else ""

                    m = re.search(r"view/[^/]+-(\d+)", link) or re.search(r"currentJobId=(\d+)", link)
                    job_id = m.group(1) if m else "unknown"

                    # Fetch full JD
                    jd_text = ""
                    jd_url  = f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"
                    jd_resp = requests.get(jd_url, headers=HEADERS, timeout=15)
                    if jd_resp.status_code == 200:
                        jd_soup = BeautifulSoup(jd_resp.text, "html.parser")
                        desc = (
                            jd_soup.find("div", class_="description__text") or
                            jd_soup.find("div", class_="show-more-less-html__markup")
                        )
                        if desc:
                            jd_text = desc.get_text(separator="\n").strip()

                    combined = f"{title} {company} {jd_text}"

                    # Cross-pipeline dedup
                    is_dup, h = is_duplicate(combined)
                    if is_dup:
                        logging.info(f"⏭️ DUP (cross-pipeline): {title}")
                        continue

                    # Regex filter
                    if not regex_ok(jd_text):
                        logging.info(f"🚫 REGEX: {title}")
                        continue

                    job_data = {
                        "title": title, "company": company, "location": location,
                        "time_posted": time_posted,
                        "link": link.split("?")[0],
                        "snippet": jd_text[:200].replace("\n", " "),
                    }

                    asyncio.run(send_telegram_alert(job_data, combined))

                    # Register in shared DB
                    mark_as_seen(h, source="linkedin", pipeline="linkedin",
                                 title=title, company=company,
                                 raw_text=combined[:2000], link=job_data["link"])

                    jobs_sent += 1
                    time.sleep(2)

                except Exception as e:
                    logging.error(f"Card error: {e}")

            time.sleep(random.randint(5, 10))

        except Exception as e:
            logging.error(f"Loop error: {e}")
            break

    # Health check
    log_health("linkedin_siphon", jobs_sent)
    logging.info(f"✅ LinkedIn done — {jobs_sent} jobs sent")

    if is_pipeline_dead("linkedin_siphon", n=3):
        msg = (
            "⚠️ **LinkedIn Health Alert**\n"
            "0 jobs found in the last 3 consecutive runs.\n"
            "Possible cause: `li_at` cookie expired. Please refresh it.\n"
            "Check: `linkedin.log`"
        )
        asyncio.run(send_health_alert(msg))
        logging.warning("🚨 LinkedIn health alert sent — 3 consecutive zero runs")


if __name__ == "__main__":
    jitter = random.randint(60, 600)
    logging.info(f"😴 Jitter sleep {jitter}s")
    time.sleep(jitter)
    scrape_jobs()
