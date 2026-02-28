# Job Notifier Orchestrator

Main orchestrator that runs all scrapers and sends Telegram notifications for new jobs.

## Dependencies
- Python 3.12+ with venv: ~/job-bot/venv
- requests library for Telegram API
- LinkedIn scraper skill
- Naukri scraper skill
- Database module: ~/job-bot/database.py

## Usage
```bash
source ~/job-bot/venv/bin/activate
python3 ~/.openclaw/workspace/skills/job-notifier/notifier.py
```

## Features
- Runs LinkedIn and Naukri scrapers sequentially
- Fetches all unnotified jobs from database
- Sends formatted Telegram messages with job details
- Sends summary report after completion
- Marks jobs as notified to prevent duplicates

## Telegram Message Format
- Individual job notifications with title, company, location, score, and apply link
- Summary report with stats (total jobs, notified, pending)
- Timestamps in IST format
