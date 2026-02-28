#!/usr/bin/env python3
import sys
import os
import json
import time
import requests
from dotenv import load_dotenv
from datetime import datetime, timedelta

sys.path.insert(0, os.path.expanduser('~/job-bot'))
import database
import gemini_filter

load_dotenv(os.path.expanduser('~/job-bot/.env'))

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko)',
    'Accept': 'application/json, text/plain, */*',
    'Referer': 'https://www.instahyre.com/'
}

# The user's requested regions
LOCATIONS = os.getenv('LOCATIONS', 'NCR, Noida, Bengaluru, Remote, Delhi, Hyderabad, Mumbai, Pune').split(',')
MAX_AGE_HOURS = int(os.getenv('MAX_JOB_AGE_HOURS', '48'))

def scrape_instahyre_jobs():
    jobs_found = []

    search_queries = [
        'software engineer',
        'frontend',
        'fullstack',
        'devops',
        'sre'
    ]

    for query in search_queries:
        for loc in LOCATIONS:
            loc = loc.strip()
            if not loc: continue
            
            try:
                url = 'https://www.instahyre.com/api/v1/job_search'
                params = {
                    'skills': query,
                    'location': loc,
                    'experience': '0,1'
                }

                print(f'[Instahyre] Searching: "{query}" in {loc}...')
                resp = requests.get(url, headers=HEADERS, params=params, timeout=15)
                resp.raise_for_status()
                data = resp.json()

                job_list = data.get('objects', [])
                print(f'[Instahyre] Found {len(job_list)} jobs for "{query}" in {loc}')

                for job in job_list:
                    try:
                        title = job.get('title', '').strip()
                        employer = job.get('employer', {})
                        company = employer.get('company_name', 'Unknown').strip()
                        
                        # Timestamp check for Instahyre (No direct API param, so we filter locally)
                        # Let's check 'creation_date' if available, otherwise 'modification_date', otherwise assume recent
                        date_str = job.get('modification_date') or job.get('creation_date')
                        if date_str:
                            try:
                                # Example: 2024-05-10T12:00:00Z
                                post_date = datetime.strptime(date_str[:19], '%Y-%m-%dT%H:%M:%S')
                                age_hours = (datetime.utcnow() - post_date).total_seconds() / 3600
                                if age_hours > MAX_AGE_HOURS:
                                    print(f'[Instahyre] - Skipped {title}: Too old ({int(age_hours)} hours)')
                                    continue
                            except Exception as e:
                                pass # proceed if date parsing fails

                        public_url = job.get('public_url', '')
                        job_url = 'https://www.instahyre.com' + public_url if public_url else ''

                        if not job_url or database.job_exists(job_url):
                            continue

                        keywords_str = ", ".join(job.get('keywords', []))
                        employer_desc = employer.get('description', '')
                        description = f"Keywords: {keywords_str}. Company info: {employer_desc}"
                        description = description[:1500]

                        print(f'[Instahyre] Scoring: {title} at {company}')
                        score_result = gemini_filter.score_job(title, description, loc)

                        if score_result['should_notify']:
                            added = database.add_job(
                                title=title,
                                company=company,
                                platform='Instahyre',
                                url=job_url,
                                location=loc,
                                posted_at=date_str or 'Recent',
                                description_snippet=description[:500],
                                match_score=score_result['score']
                            )
                            if added:
                                print(f'[Instahyre] ✓ Added: {title} (score: {score_result["score"]})')
                                jobs_found.append({'title': title, 'company': company, 'url': job_url, 'score': score_result['score']})
                        else:
                            print(f'[Instahyre] ✗ Skipped: {title} (score: {score_result["score"]})')

                        time.sleep(0.5)

                    except Exception as e:
                        print(f'[Instahyre] Error on job: {e}')
                        continue

                time.sleep(2)

            except Exception as e:
                print(f'[Instahyre] API error for "{query}" in {loc}: {e}')
                continue

    return jobs_found

if __name__ == '__main__':
    print('[Instahyre] Starting API scraper...')
    jobs = scrape_instahyre_jobs()
    print(f'[Instahyre] Done. {len(jobs)} new jobs added.')
    print(json.dumps(jobs, indent=2))
