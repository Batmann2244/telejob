"""job_siphon.py — Smart Telegram Job Siphon (V3)

Changes from V2:
 - Unified dedup via shared_db (cross-pipeline, no duplicate LinkedIn alerts)
 - Button data encodes job hash → proper status lifecycle in DB
 - "Later" button: 24h resurface via background loop
 - Selective Gemini: AI called only on ambiguous-keyword matches (saves quota)
 - Source quality counters updated on every action
 - Follow-up reminders: pings you 7 days after applying if no update
"""
from telethon import TelegramClient, events, Button
import json
import re
import asyncio
import os
import logging
import time
from datetime import datetime, timezone, timedelta
import google.generativeai as genai
import sys
from dotenv import load_dotenv

# Load env FIRST so that all submodule imports see API keys at init time
load_dotenv()

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import shared_db
from shared_db import (
    is_duplicate, mark_as_seen, update_status,
    enqueue_later, pop_due_later,
    get_funnel_stats, get_source_quality, get_applied_jobs, get_followup_due,
    log_health, is_pipeline_dead,
)

try:
    from resume_tailor import generate_tailored_application
except ImportError:
    async def generate_tailored_application(*a, **kw): return None

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG_FILE = "job_siphon.log"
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
CONFIG_FILE = "telegram_config.json"

with open(CONFIG_FILE) as f:
    config = json.load(f)

API_ID      = config["api_id"]
API_HASH    = config["api_hash"]
BOT_TOKEN   = config["bot_token"]
DEST_CHAT_ID = config["destination_chat_id"]
GEMINI_API_KEY = os.getenv("API_KEY")

genai.configure(api_key=GEMINI_API_KEY)
gemini_model = genai.GenerativeModel("gemini-1.0-pro")

TARGET_CHANNELS = [
    "jobscoupe", "jobsandinternshipsupdates", "jobsandinternshipsindia", "jobinfodia",
    "mycareerfeed", "proseeker", "jobsfodia", "jobupdates240", "offcampus_phodenge",
    "thebharathchandra", "freshers_it_jobs", "jobs_and_internships_updates",
    "FRESHERS_JOBS_ADDA", "hirefynder", "akashthedeveloper", "internfreak",
    "TorchBearerr", "internshiptojobs", "helloworldbyprince", "allcoding1_official",
    "PLACEMENTLELO", "placify100", "freshersvoice", "job4fresherss", "kickcharm",
    "jobupdateschannel", "gocareers", "offcampusjobsindia", "fresheroffcampus",
    "VtheTecheeChannel", "freshershunt", "jobformore", "thinkcareers",
    "arunchauhanofficial", "getjobss", "internshipsupdate", "jobsinternshipshub",
    "jobseekeras", "infytq_2022", "OceanOfJobs", "TechUprise_Updates",
    "work4freshers", "job4offcampus", "offcampusjobs_4u", "freshersjobs24",
    "dot_aware", "seekerasjobs", "seekeras", "seekerascommerce",
    "fresher_offcampus_drives", "placementdriveofficial",
    "OffCampus_Campus_Jobs_Internship", "jobmint", "jobsvillaa",
    "offcampusjobs4u", "jobalertsforu", "walkindrive",
    "qaconnect", "placement_fellas", "fresheradd",
]

# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------
POSITIVE_KEYWORDS = [
    r"(?i)software\s*engineer", r"(?i)sde", r"(?i)developer", r"(?i)intern",
    r"(?i)trainee", r"(?i)java", r"(?i)python", r"(?i)node\.?js", r"(?i)react",
    r"(?i)frontend", r"(?i)backend", r"(?i)full\s*stack", r"(?i)associate",
    r"(?i)junior", r"(?i)fresher", r"(?i)sdet", r"(?i)qa", r"(?i)devops", r"(?i)sre",
]

NEGATIVE_KEYWORDS = [
    r"(?i)bpo", r"(?i)sales", r"(?i)marketing", r"(?i)support", r"(?i)voice",
    r"(?i)telecaller", r"(?i)customer", r"(?i)senior", r"(?i)sr\.", r"(?i)lead",
    r"(?i)principal", r"(?i)manager", r"(?i)architect",
    r"(?i)2\+\s*years", r"(?i)3\+\s*years", r"(?i)4\+\s*years", r"(?i)5\+\s*years",
    r"(?i)course", r"(?i)lecture", r"(?i)bootcamp", r"(?i)training", r"(?i)webinar",
    r"(?i)placement\s*assistance", r"(?i)join\s*link", r"(?i)admissions",
    r"(?i)mining", r"(?i)surveyor", r"(?i)overman", r"(?i)apprentice",
    r"(?i)10th\s*pass", r"(?i)12th\s*pass", r"(?i)process\s*executive",
    r"(?i)process\s*associate", r"(?i)data\s*entry", r"(?i)back\s*office",
    r"(?i)civil", r"(?i)mechanical", r"(?i)electrical",
    r"(?i)nurse", r"(?i)pharma", r"(?i)medical",
]

# These pass positive regex but are often bad — trigger selective Gemini check
AMBIGUOUS_KEYWORDS = [
    r"(?i)salesforce", r"(?i)sap\b", r"(?i)wordpress", r"(?i)\.net\s+framework",
    r"(?i)mainframe", r"(?i)cobol", r"(?i)power\s*bi", r"(?i)tableau",
    r"(?i)sharepoint", r"(?i)data\s*analyst", r"(?i)data\s*science",
    r"(?i)machine\s*learning\s*engineer", r"(?i)php\b",
    r"(?i)angular\s*js", r"(?i)embedded", r"(?i)firmware",
]

POS_REGEX = [re.compile(p) for p in POSITIVE_KEYWORDS]
NEG_REGEX = [re.compile(n) for n in NEGATIVE_KEYWORDS]
AMB_REGEX = [re.compile(a) for a in AMBIGUOUS_KEYWORDS]

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def needs_ai_check(text: str) -> bool:
    """Only invoke Gemini when ambiguous signals are present."""
    return any(r.search(text) for r in AMB_REGEX)


async def check_with_ai(text: str) -> bool:
    try:
        prompt = f"""Act as a Technical Recruiter filtering jobs for a Junior/Fresher Engineer (0-2 yrs).
APPROVE ('YES') if: Developer / SDE / SDET / QA / DevOps role, 0-2 yrs exp, modern tech stack.
REJECT ('NO') if: >2 yrs required, legacy stack, non-technical, data science/ML research, paid training.
JOB: \"{text[:1500]}\"
Reply ONLY 'YES' or 'NO'."""
        resp = await gemini_model.generate_content_async(prompt)
        return resp.text.strip().upper() == "YES"
    except Exception as e:
        logging.error(f"Gemini error: {e}")
        return True  # fail-open


def clean_text(text: str):
    spam = [
        "join our", "whatsapp group", "telegram channel", "subscribe",
        "download resume", "click here to join", "follow us", "instagram",
        "link in bio", "more updates", "bit.ly", "tinyurl.com",
        "youtube.com", "youtu.be", "how to apply", "last date",
        "don't miss", "join telegram", "join whatsapp",
    ]
    lines, apply_link = [], None
    for line in text.split("\n"):
        ll = line.lower()
        if "http" in ll and any(w in ll for w in ("apply", "career", "job")):
            urls = re.findall(r"(https?://\S+)", line)
            if urls:
                apply_link = urls[0]
                lines.append(line.strip())
                continue
        if not any(s in ll for s in spam) and line.strip():
            lines.append(line.strip())
    return "\n".join(lines), apply_link


def get_time_ist(dt) -> str:
    utc = dt.replace(tzinfo=timezone.utc)
    ist = utc + timedelta(hours=5, minutes=30)
    return ist.strftime("%d %b, %H:%M")


def encode_btn(action: str, hash_: str) -> bytes:
    """Pack action+hash into ≤64-byte callback data."""
    return f"{action}:{hash_}".encode()


def decode_btn(data: bytes):
    """Returns (action, hash) or (data_str, None)."""
    parts = data.decode("utf-8", errors="replace").split(":", 1)
    if len(parts) == 2:
        return parts[0], parts[1]
    return parts[0], None


BUTTONS = lambda h: [
    [Button.inline("✅ Applied",      encode_btn("applied", h)),
     Button.inline("🗑️ Trash",       encode_btn("trash",   h))],
    [Button.inline("📝 Tailor",       encode_btn("tailor",  h)),
     Button.inline("🕒 Later (24h)", encode_btn("later",   h))],
]

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

async def main():
    user_client = TelegramClient("job_listener_session", API_ID, API_HASH)
    bot_client  = TelegramClient("job_bot_session",      API_ID, API_HASH)

    await user_client.start()
    await bot_client.start(bot_token=BOT_TOKEN)
    logging.info("🚀 Job Siphon V3 starting…")

    # ---- CALLBACK HANDLER ----

    @bot_client.on(events.CallbackQuery)
    async def callback_handler(event):
        action, hash_ = decode_btn(event.data)
        msg = await event.get_message()

        if action == "applied":
            update_status(hash_, "applied", label=1)
            await event.edit(f"✅ **APPLIED**\n\n{msg.message}", buttons=None)
            logging.info(f"👍 Applied — hash={hash_[:8]}")

            # Kick off interview-prep in background
            asyncio.create_task(_send_interview_prep(bot_client, DEST_CHAT_ID, msg.message))

        elif action == "trash":
            update_status(hash_, "trashed", label=0)
            await event.delete()
            logging.info(f"🗑️ Trashed — hash={hash_[:8]}")

        elif action == "later":
            update_status(hash_, "later")
            enqueue_later(hash_, hours=24)
            await event.answer("⏰ I'll remind you in 24 hours!", alert=False)
            logging.info(f"🕒 Later queued — hash={hash_[:8]}")

        elif action == "tailor":
            await event.answer("Generating tailored kit… please wait.", alert=False)
            job_desc = "\n".join(msg.message.split("\n")[4:])  # strip header lines
            tailored = await generate_tailored_application(job_desc)
            if tailored:
                for chunk in [tailored[i:i+4000] for i in range(0, len(tailored), 4000)]:
                    await bot_client.send_message(DEST_CHAT_ID, chunk, reply_to=msg.id)
            else:
                await event.answer("Failed — check API key / resume file.", alert=True)

        elif action == "responded":
            update_status(hash_, "responded")
            await event.edit(f"📩 **RESPONDED**\n\n{msg.message}", buttons=[
                [Button.inline("🎯 Interview", encode_btn("interview", hash_))],
                [Button.inline("❌ Rejected",  encode_btn("rejected",  hash_))],
            ])

        elif action == "interview":
            update_status(hash_, "interview")
            await event.edit(f"🎯 **INTERVIEW SCHEDULED**\n\n{msg.message}", buttons=[
                [Button.inline("🎉 Offer!",   encode_btn("offer",    hash_))],
                [Button.inline("❌ Rejected", encode_btn("rejected", hash_))],
            ])

        elif action in ("offer", "rejected"):
            update_status(hash_, action)
            icon = "🎉 **OFFER RECEIVED!**" if action == "offer" else "❌ **REJECTED**"
            await event.edit(f"{icon}\n\n{msg.message}", buttons=None)

    # ---- BACKGROUND: resurface "Later" jobs ----

    async def resurface_loop():
        while True:
            await asyncio.sleep(900)  # check every 15 min
            due = pop_due_later()
            for job in due:
                try:
                    h = job["hash"]
                    body = (job["raw_text"] or "")[:800]
                    msg  = f"⏰ **RESURFACE (Later)**\n\n{body}"
                    await bot_client.send_message(DEST_CHAT_ID, msg, buttons=BUTTONS(h), link_preview=False)
                    logging.info(f"⏰ Resurfaced later job hash={h[:8]}")
                except Exception as e:
                    logging.error(f"Resurface error: {e}")

    # ---- BACKGROUND: follow-up reminders ----

    async def followup_loop():
        while True:
            await asyncio.sleep(3600 * 6)  # check every 6h
            for job in get_followup_due(days=7):
                try:
                    h = job["hash"]
                    applied = job.get("applied_at", "")[:10]
                    text = (
                        f"🔔 **Follow-up Reminder**\n"
                        f"You applied to **{job.get('title','?')}** @ {job.get('company','?')} on {applied}.\n"
                        f"No update logged yet. Any news?\n"
                        f"{job.get('link','')}"
                    )
                    await bot_client.send_message(DEST_CHAT_ID, text, buttons=[
                        [Button.inline("📩 Got response", encode_btn("responded", h))],
                        [Button.inline("❌ Rejected",     encode_btn("rejected",  h))],
                    ], link_preview=False)
                    logging.info(f"🔔 Follow-up reminder sent hash={h[:8]}")
                except Exception as e:
                    logging.error(f"Follow-up error: {e}")

    # ---- BOT COMMANDS (stats / search) ----

    @bot_client.on(events.NewMessage(pattern=r"/stats"))
    async def cmd_stats(event):
        funnel = get_funnel_stats(days=7)
        funnel30 = get_funnel_stats(days=30)
        lines = [
            "📊 **Your Job Stats**",
            "",
            "**Last 7 days:**",
            f"  👁 Seen:    {funnel.get('seen', 0)}",
            f"  ✅ Applied: {funnel.get('applied', 0)}",
            f"  🗑 Trashed: {funnel.get('trashed', 0)}",
            f"  🕒 Later:   {funnel.get('later', 0)}",
            "",
            "**Last 30 days:**",
            f"  ✅ Applied: {funnel30.get('applied', 0)}",
        ]
        await event.reply("\n".join(lines))

    @bot_client.on(events.NewMessage(pattern=r"/applied"))
    async def cmd_applied(event):
        jobs = get_applied_jobs(days=30)
        if not jobs:
            await event.reply("No applications in last 30 days.")
            return
        lines = ["✅ **Applied (last 30 days):**", ""]
        for j in jobs[:15]:
            d = (j.get("applied_at") or "")[:10]
            lines.append(f"• {j.get('title','?')} @ {j.get('company','?')} — {d}")
        await event.reply("\n".join(lines))

    @bot_client.on(events.NewMessage(pattern=r"/sources"))
    async def cmd_sources(event):
        sources = get_source_quality(limit=15)
        lines = ["📡 **Source Quality (top 15):**", ""]
        for s in sources:
            bar = "⭐" * min(5, int(s["approval_rate"] // 5))
            lines.append(
                f"• {s['source'][:25]:<25} "
                f"sent={s['total_delivered']}  ✅={s['total_applied']}  "
                f"rate={s['approval_rate']}% {bar}"
            )
        await event.reply("\n".join(lines) or "No data yet.")

    # ---- PROCESS A SINGLE MESSAGE ----

    async def process_message(message, source_name="Unknown", channel_id=None):
        uid = f"{channel_id}_{message.id}"
        text = message.message or ""
        snippet = text[:50].replace("\n", " ")

        # 1. Cross-pipeline dedup
        is_dup, h = is_duplicate(text)
        if is_dup:
            logging.info(f"🚫 DUP [{source_name}] {snippet}…")
            return

        # 2. Negative regex
        for neg in NEG_REGEX:
            if neg.search(text):
                logging.info(f"🚫 NEG [{source_name}] {neg.pattern} | {snippet}…")
                return

        # 3. Positive regex
        if not any(p.search(text) for p in POS_REGEX):
            logging.info(f"🚫 NO-POS [{source_name}] {snippet}…")
            return

        # 4. Selective Gemini — only for ambiguous content
        if needs_ai_check(text):
            logging.info(f"🤖 AI check [{source_name}] (ambiguous keywords detected)")
            approved = await check_with_ai(text)
            if not approved:
                logging.info(f"❌ AI rejected [{source_name}] {snippet}…")
                return

        # 5. Format + send
        try:
            posted_at = get_time_ist(message.date)
            found_at  = datetime.now().strftime("%d %b, %H:%M")
            clean_msg, _ = clean_text(text)

            final = (
                f"**Source:** {source_name}\n"
                f"⏰ **Posted:** {posted_at}\n"
                f"📅 **Found:**  {found_at}\n\n"
                f"{clean_msg[:800]}"
            )
            if len(clean_msg) > 800:
                final += "…"

            await bot_client.send_message(
                DEST_CHAT_ID, final, buttons=BUTTONS(h), link_preview=False
            )

            # Register in unified DB
            mark_as_seen(h, source_name, pipeline="telegram",
                         raw_text=text, link="")

            logging.info(f"✅ Sent [{source_name}] hash={h[:8]}")
            await asyncio.sleep(2)
        except Exception as e:
            logging.error(f"Send error: {e}")
            if "flood" in str(e).lower():
                await asyncio.sleep(30)

    # ---- BATCH: last 48 h ----
    logging.info("📅 Fetching last 48 hours…")
    cutoff = datetime.now(timezone.utc) - timedelta(days=2)
    jobs_seen = 0
    dialogs = await user_client.get_dialogs()
    targets_lower = {t.lower() for t in TARGET_CHANNELS}
    for dialog in dialogs:
        uname = (getattr(dialog.entity, "username", None) or "").lower()
        if uname in targets_lower:
            logging.info(f"  Scanning {dialog.title}…")
            try:
                async for msg in user_client.iter_messages(dialog, offset_date=cutoff, reverse=True):
                    await process_message(msg, source_name=dialog.title, channel_id=dialog.id)
                    jobs_seen += 1
            except Exception as e:
                logging.error(f"Scan error {dialog.title}: {e}")

    log_health("telegram_siphon", jobs_seen)
    logging.info(f"✅ Batch done ({jobs_seen} msgs). Listening live…")

    # ---- Start background loops ----
    asyncio.create_task(resurface_loop())
    asyncio.create_task(followup_loop())

    # ---- LIVE LISTENER ----
    @user_client.on(events.NewMessage)
    async def live_handler(event):
        dialog_name = getattr(event.chat, "title", None) or getattr(event.chat, "username", "")
        uname = (getattr(event.chat, "username", None) or "").lower()
        if uname in targets_lower:
            await process_message(event.message, source_name=dialog_name, channel_id=event.chat_id)

    await bot_client.run_until_disconnected()


# ---------------------------------------------------------------------------
# Interview prep (called after "Applied")
# ---------------------------------------------------------------------------

async def _send_interview_prep(bot_client, dest_chat_id: int, job_text: str):
    """Generate 5 likely interview questions via Gemini and send them."""
    try:
        await asyncio.sleep(3)  # slight delay so "APPLIED" message appears first
        prompt = f"""You're a senior interviewer. Given this job description, list 5 likely technical interview questions (short, no answers needed):
JOB: \"{job_text[:1500]}\"
Format: numbered list only."""
        resp = await gemini_model.generate_content_async(prompt)
        await bot_client.send_message(
            dest_chat_id,
            f"🎯 **Interview Prep**\n\n{resp.text[:1500]}",
        )
    except Exception as e:
        logging.error(f"Interview prep error: {e}")


if __name__ == "__main__":
    asyncio.run(main())
