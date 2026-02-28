# Job Siphon 🕵️‍♂️

A unified automated job hunting bot that scrapes LinkedIn and monitors Telegram channels for specific job roles (Engineering, SDE, etc.), filters them using Regex + AI, and delivers them to you via a personal Telegram bot.

## Features

- **Multi-Pipeline:**
  - `linkedin_siphon.py`: Scrapes LinkedIn Jobs (guest API).
  - `job_siphon.py`: Listens to 60+ Telegram job channels (Userbot).
- **Smart Filtering:**
  - **Regex Layer:** Instant pass/fail on keywords (e.g., must have "Python", no "Senior" or "5+ years").
  - **AI Layer:** Uses Google Gemini to analyze "ambiguous" jobs that Regex can't decide on.
- **Unified Database:** Dedups jobs across pipelines so you don't see the same post twice.
- **Application Tracking:**
  - Inline buttons: `Applied`, `Trash`, `Later`, `Tailor`.
  - Stats command: `/stats` to see your funnel.
- **Resume Tailoring:** Generates custom cover letters using your resume text.

## Setup

1. **Install Dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

2. **Configuration:**
   Create a `telegram_config.json` file:
   ```json
   {
     "api_id": 12345,
     "api_hash": "YOUR_API_HASH",
     "bot_token": "YOUR_BOT_TOKEN",
     "destination_chat_id": 123456789
   }
   ```
   Create a `.env` file:
   ```bash
   API_KEY=your_gemini_api_key
   LINKEDIN_COOKIE="li_at=..."
   ```

3. **Run:**
   - **Telegram Listener:** `python job_siphon.py`
   - **LinkedIn Scraper:** `python linkedin_siphon.py`

## Project Structure

- `job_siphon.py`: Main Telegram listener & bot logic.
- `linkedin_siphon.py`: LinkedIn scraper script.
- `shared_db.py`: SQLite database handler (the "brain").
- `resume_tailor.py`: AI resume customization tool.
