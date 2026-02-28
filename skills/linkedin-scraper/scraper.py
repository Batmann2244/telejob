#!/usr/bin/env python3
import sys
import os
import json
import time
import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

sys.path.insert(0, os.path.expanduser('~/job-bot'))
import database
import gemini_filter

load_dotenv(os.path.expanduser('~/job-bot/.env'))

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.5',
    'Referer': 'https://www.linkedin.com/',
}

def scrape_linkedin_jobs():
    jobs_found = []

    search_queries = [
        'backend developer',
        'backend engineer',
        'nodejs developer',
        'java backend developer',
    ]

    for query in search_queries:
        try:
            url = 'https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search'
            params = {
                'keywords': query,
                'location': 'Bengaluru, Karnataka, India',
                'f_TPR': 'r86400',   # Last 24 hours
                'f_E': '1,2',         # Entry level, Associate
                'start': 0,
                'count': 25,
            }

            print(f'[LinkedIn] Searching: "{query}"...')
            resp = requests.get(url, headers=HEADERS, params=params, timeout=15)

            if resp.status_code != 200:
                print(f'[LinkedIn] Got status {resp.status_code}, skipping')
                continue

            soup = BeautifulSoup(resp.text, 'html.parser')
            job_cards = soup.find_all('li')
            print(f'[LinkedIn] Found {len(job_cards)} job cards for "{query}"')

            for card in job_cards:
                try:
                    title_elem = card.find('h3', class_='base-search-card__title')
                    company_elem = card.find('h4', class_='base-search-card__subtitle')
                    location_elem = card.find('span', class_='job-search-card__location')
                    link_elem = card.find('a', class_='base-card__full-link')

                    if not title_elem or not link_elem:
                        continue

                    title = title_elem.get_text(strip=True)
                    company = company_elem.get_text(strip=True) if company_elem else 'Unknown'
                    location = location_elem.get_text(strip=True) if location_elem else 'Bengaluru'
                    job_url = link_elem.get('href', '').split('?')[0]  # Remove tracking params

                    if not job_url or database.job_exists(job_url):
                        continue

                    description = f"{title} at {company} in {location}"

                    print(f'[LinkedIn] Scoring: {title} at {company}')
                    score_result = gemini_filter.score_job(title, description, location)

                    if score_result['should_notify']:
                        added = database.add_job(
                            title=title,
                            company=company,
                            platform='LinkedIn',
                            url=job_url,
                            location=location,
                            posted_at=None,
                            description_snippet=description[:500],
                            match_score=score_result['score']
                        )
                        if added:
                            print(f'[LinkedIn] ✓ Added: {title} (score: {score_result["score"]})')
                            jobs_found.append({'title': title, 'company': company, 'url': job_url, 'score': score_result['score']})
                    else:
                        print(f'[LinkedIn] ✗ Skipped: {title} (score: {score_result["score"]})')

                    time.sleep(0.3)

                except Exception as e:
                    print(f'[LinkedIn] Error on card: {e}')
                    continue

            time.sleep(2)

        except Exception as e:
            print(f'[LinkedIn] Error for "{query}": {e}')
            continue

    return jobs_found

if __name__ == '__main__':
    print('[LinkedIn] Starting LinkedIn API scraper (no login required)...')
    jobs = scrape_linkedin_jobs()
    print(f'[LinkedIn] Done. {len(jobs)} new jobs added.')
    print(json.dumps(jobs, indent=2))
