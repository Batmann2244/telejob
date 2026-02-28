"""regex_tuner.py — Weekly pattern analysis.

Scans training_data.csv, finds keywords that appear most in TRASHED jobs
that were not caught by any NEGATIVE_KEYWORD regex, then reports candidates
to add to the reject list.

Run manually or via cron every Sunday:
  0 9 * * 0  cd ~/.openclaw/workspace && venv/bin/python regex_tuner.py
"""
import csv
import re
import os
import sys
import json
import asyncio
import logging
from collections import Counter
from dotenv import load_dotenv

load_dotenv()
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

TRAINING_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "training_data.csv")

# Current negative patterns (keep in sync with job_siphon.py)
CURRENT_NEGATIVES = [
    r"(?i)bpo", r"(?i)sales", r"(?i)marketing", r"(?i)support", r"(?i)voice",
    r"(?i)telecaller", r"(?i)customer", r"(?i)senior", r"(?i)sr\.", r"(?i)lead",
    r"(?i)principal", r"(?i)manager", r"(?i)architect",
    r"(?i)2\+\s*years", r"(?i)3\+\s*years", r"(?i)4\+\s*years", r"(?i)5\+\s*years",
    r"(?i)course", r"(?i)lecture", r"(?i)bootcamp", r"(?i)training", r"(?i)webinar",
    r"(?i)placement\s*assistance", r"(?i)join\s*link", r"(?i)admissions",
    r"(?i)mining", r"(?i)surveyor", r"(?i)data\s*entry", r"(?i)back\s*office",
    r"(?i)civil", r"(?i)mechanical", r"(?i)electrical", r"(?i)nurse",
]
NEG_COMPILED = [re.compile(p) for p in CURRENT_NEGATIVES]

# Tokens to ignore when looking for candidates (too generic)
STOPWORDS = {
    "the", "a", "an", "and", "or", "in", "of", "for", "to", "is", "are",
    "be", "will", "with", "at", "by", "on", "we", "you", "your", "our",
    "us", "as", "from", "that", "this", "it", "its", "have", "has",
    "not", "can", "do", "if", "been", "job", "work", "role", "position",
    "company", "team", "good", "great", "strong", "ability", "skills",
    "experience", "knowledge", "working", "using", "looking",
}


def missed_by_regex(text: str) -> bool:
    """True if none of the current negative patterns match."""
    return not any(r.search(text) for r in NEG_COMPILED)


def extract_tokens(text: str) -> list[str]:
    words = re.findall(r"\b[a-z][a-z0-9.#+\-]{2,}\b", text.lower())
    return [w for w in words if w not in STOPWORDS]


def analyze():
    if not os.path.exists(TRAINING_CSV):
        print("No training data yet. Click some ✅ / 🗑️ buttons first!")
        return

    trashed_slipped = []   # trashed AND not caught by current regex → false negatives
    applied_texts   = []   # approved jobs

    with open(TRAINING_CSV, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            text  = row.get("text", "")
            label = row.get("label", "")
            if label == "0" and missed_by_regex(text):   # trashed, slipped through
                trashed_slipped.append(text)
            elif label == "1":
                applied_texts.append(text)

    if not trashed_slipped:
        print("✅ No false negatives found — your regex is tight!")
        return

    print(f"\n📊 {len(trashed_slipped)} trashed jobs slipped through regex.\n")

    # Token frequency in trashed-slipped vs applied
    trash_counter   = Counter()
    applied_counter = Counter()

    for t in trashed_slipped:
        trash_counter.update(extract_tokens(t))
    for t in applied_texts:
        applied_counter.update(extract_tokens(t))

    # Score = how much more common in trash than in applied
    total_trash   = max(len(trashed_slipped), 1)
    total_applied = max(len(applied_texts), 1)

    candidates = []
    for token, tc in trash_counter.items():
        if tc < 3:                      # appear ≥3 times in trash
            continue
        ac = applied_counter.get(token, 0)
        trash_rate   = tc   / total_trash
        applied_rate = ac   / total_applied
        if applied_rate > 0.05:         # don't suggest tokens common in good jobs
            continue
        score = trash_rate - applied_rate
        candidates.append((score, token, tc, ac))

    candidates.sort(reverse=True)

    print("🔍 Candidate reject keywords (sorted by trash-signal):\n")
    print(f"  {'Token':<25} {'In Trash':>10} {'In Applied':>12} {'Score':>8}")
    print("  " + "-" * 60)
    for score, token, tc, ac in candidates[:20]:
        print(f"  {token:<25} {tc:>10} {ac:>12} {score:>8.3f}")

    print("\n💡 Suggested additions to NEGATIVE_KEYWORDS in job_siphon.py:")
    for _, token, tc, _ in candidates[:10]:
        print(f"    r'(?i){re.escape(token)}',  # seen in {tc} trashed jobs")


# ---- Optional: send report to Telegram ----

async def send_report(report: str):
    from telethon import TelegramClient
    with open("telegram_config.json") as f:
        config = json.load(f)
    client = TelegramClient("digest_bot_session", config["api_id"], config["api_hash"])
    await client.start(bot_token=config["bot_token"])
    try:
        for chunk in [report[i:i+4000] for i in range(0, len(report), 4000)]:
            await client.send_message(config["destination_chat_id"], chunk)
    finally:
        await client.disconnect()


if __name__ == "__main__":
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        analyze()
    output = buf.getvalue()
    print(output)

    # Send to Telegram if --notify flag
    if "--notify" in sys.argv and output.strip():
        asyncio.run(send_report(f"🔧 **Weekly Regex Tuner Report**\n\n```\n{output[:3500]}\n```"))
        print("Report sent to Telegram.")
