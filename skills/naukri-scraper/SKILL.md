# Naukri Job Scraper

Scrapes backend developer jobs from Naukri.com with 0-2 years experience in Bengaluru.

## Dependencies
- Python 3.12+ with venv: ~/job-bot/venv
- Playwright with Chromium
- Database module: ~/job-bot/database.py
- Gemini filter: ~/job-bot/gemini_filter.py

## Usage
```bash
source ~/job-bot/venv/bin/activate
python3 ~/.openclaw/workspace/skills/naukri-scraper/scraper.py
```

## Features
- No authentication required
- Filters by experience (0-2 years) and location (Bengaluru)
- Posts from last 24 hours
- Gemini AI + keyword scoring
- Automatic deduplication via SQLite
