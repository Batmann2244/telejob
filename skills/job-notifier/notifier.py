#!/usr/bin/env python3
import sys
import os
import subprocess
import requests
from datetime import datetime
from dotenv import load_dotenv

sys.path.insert(0, os.path.expanduser('~/job-bot'))
import database

load_dotenv(os.path.expanduser('~/job-bot/.env'))

TELEGRAM_BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN')
TELEGRAM_CHAT_ID = os.getenv('TELEGRAM_CHAT_ID')
VENV_PATH = os.path.expanduser('~/job-bot/venv/bin/activate')
LINKEDIN_SCRAPER = os.path.expanduser('~/.openclaw/workspace/skills/linkedin-scraper/scraper.py')
NAUKRI_SCRAPER   = os.path.expanduser('~/.openclaw/workspace/skills/naukri-scraper/scraper.py')
INSTAHYRE_SCRAPER = os.path.expanduser('~/.openclaw/workspace/skills/instahyre-scraper/scraper.py')

def run_scraper(scraper_path, name):
    try:
        cmd = f'source {VENV_PATH} ; python3 {scraper_path}'
        result = subprocess.run(cmd, shell=True, executable='/bin/bash',
                                capture_output=True, text=True, timeout=300)
        print(f'[{name}] Exit code: {result.returncode}')
        if result.stdout:
            print(f'[{name}] Output:\n{result.stdout}')
        if result.stderr:
            # Only print actual errors, not FutureWarnings
            errors = [l for l in result.stderr.splitlines() if 'Error' in l or 'Traceback' in l or 'Exception' in l]
            if errors:
                print(f'[{name}] Errors:\n' + '\n'.join(errors))
        return result.returncode == 0
    except subprocess.TimeoutExpired:
        print(f'[{name}] Timed out after 5 minutes')
        return False
    except Exception as e:
        print(f'[{name}] Failed: {e}')
        return False

def send_telegram_message(message):
    url = f'https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage'
    try:
        response = requests.post(url, json={
            'chat_id': TELEGRAM_CHAT_ID,
            'text': message,
            'parse_mode': 'HTML',
            'disable_web_page_preview': False
        }, timeout=10)
        response.raise_for_status()
        print('[Telegram] Sent ✓')
        return True
    except Exception as e:
        print(f'[Telegram] Failed: {e}')
        return False

def format_job_message(job):
    timestamp = datetime.now().strftime('%d %b %Y, %I:%M %p')
    return f"""🔔 <b>New Job Match!</b>

<b>Title:</b> {job['title']}
<b>Company:</b> {job['company']}
<b>Location:</b> {job['location']}
<b>Platform:</b> {job['platform']}
<b>Match Score:</b> {job['match_score']}/100

<b>🔗 Apply:</b> <a href="{job['url']}">Click here</a>

<i>Found on {timestamp}</i>"""

def notify_new_jobs():
    print('=' * 60)
    print(f'Job Bot Started: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}')
    print('=' * 60)

    print('\n[1/3] Running LinkedIn scraper...')
    run_scraper(LINKEDIN_SCRAPER, 'LinkedIn')

    print('\n[2/3] Running Naukri scraper...')
    run_scraper(NAUKRI_SCRAPER, 'Naukri')

    print('\n[3/3] Running Instahyre scraper...')
    run_scraper(INSTAHYRE_SCRAPER, 'Instahyre')

    print('\n[Notifications] Fetching new matches...')
    jobs = database.get_unnotified_jobs()

    if not jobs:
        print('[Notifier] No new jobs found this run.')
        send_telegram_message(
            f"✅ <b>Job Bot Run Complete</b>\n\n"
            f"📊 No new matching jobs this run.\n\n"
            f"🕒 {datetime.now().strftime('%d %b %Y, %I:%M %p')}"
        )
    else:
        print(f'[Notifier] Sending {len(jobs)} notifications...')
        for job in jobs:
            if send_telegram_message(format_job_message(job)):
                database.mark_as_notified(job['id'])
                print(f'  ✓ Notified: {job["title"]} @ {job["company"]}')

        stats = database.get_statistics()
        send_telegram_message(
            f"✅ <b>Job Bot Run Complete</b>\n\n"
            f"📊 <b>This run:</b> {len(jobs)} new jobs\n"
            f"📦 <b>Total in DB:</b> {stats['total']} "
            f"(notified: {stats['notified']}, pending: {stats['pending']})\n\n"
            f"🕒 {datetime.now().strftime('%d %b %Y, %I:%M %p')}"
        )

    print('=' * 60)
    print('Job Bot Finished')
    print('=' * 60)

if __name__ == '__main__':
    notify_new_jobs()
