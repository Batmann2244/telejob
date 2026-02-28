# LinkedIn Job Scraper

Scrapes job listings from LinkedIn for backend developer positions in Bengaluru.

## Usage
This skill is automatically triggered by the job-notifier orchestrator every 3 hours.

## Dependencies
- playwright
- playwright-stealth
- python-dotenv
- google-generativeai

## Environment Variables
- LINKEDIN_EMAIL
- LINKEDIN_PASSWORD
- GEMINI_API_KEY

## Output
Returns JSON array of matching jobs that were added to the database.
