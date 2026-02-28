#!/usr/bin/env python3
import sys
import os
import json
import time
import requests
from dotenv import load_dotenv

sys.path.insert(0, os.path.expanduser('~/job-bot'))
import database
import gemini_filter

load_dotenv(os.path.expanduser('~/job-bot/.env'))

HEADERS = {
    'appid': '109',
    'systemid': 'jobsearch',
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Content-Type': 'application/json',
    'Accept': 'application/json',
    'Referer': 'https://www.naukri.com/',
}

def scrape_naukri_jobs():
    jobs_found = []

    search_queries = [
        'backend developer',
        'backend engineer',
        'nodejs developer',
        'java developer',
    ]

    for query in search_queries:
        try:
            url = 'https://www.naukri.com/jobapi/v3/search'
            params = {
                'noOfResults': 20,
                'urlType': 'search_by_keyword',
                'searchType': 'adv',
                'location': 'bengaluru',
                'keyword': query,
                'experienceList': '0,1',
                'jobAge': 1,
                'src': 'jobsearchDesk',
            }

            print(f'[Naukri] Searching: "{query}"...')
            resp = requests.get(url, headers=HEADERS, params=params, timeout=15)
            resp.raise_for_status()
            data = resp.json()

            job_list = data.get('jobDetails', [])
            print(f'[Naukri] Found {len(job_list)} jobs for "{query}"')

            for job in job_list:
                try:
                    title = job.get('title', '').strip()
                    company = job.get('companyName', 'Unknown').strip()
                    location = ', '.join(job.get('placeholders', [{}])[0].get('label', 'Bengaluru').split(',')[:2]) if job.get('placeholders') else 'Bengaluru'
                    job_url = job.get('jdURL', '')
                    if not job_url.startswith('http'):
                        job_url = 'https://www.naukri.com' + job_url

                    description = job.get('jobDescription', '') or f"{title} at {company}"
                    description = description[:1500]

                    if database.job_exists(job_url):
                        print(f'[Naukri] - Duplicate: {title}')
                        continue

                    print(f'[Naukri] Scoring: {title} at {company}')
                    score_result = gemini_filter.score_job(title, description, location)

                    if score_result['should_notify']:
                        added = database.add_job(
                            title=title,
                            company=company,
                            platform='Naukri',
                            url=job_url,
                            location=location,
                            posted_at=job.get('footerPlaceholderLabel', ''),
                            description_snippet=description[:500],
                            match_score=score_result['score']
                        )
                        if added:
                            print(f'[Naukri] ✓ Added: {title} (score: {score_result["score"]})')
                            jobs_found.append({'title': title, 'company': company, 'url': job_url, 'score': score_result['score']})
                    else:
                        print(f'[Naukri] ✗ Skipped: {title} (score: {score_result["score"]})')

                    time.sleep(0.5)

                except Exception as e:
                    print(f'[Naukri] Error on job: {e}')
                    continue

            time.sleep(2)

        except Exception as e:
            print(f'[Naukri] API error for "{query}": {e}')
            continue

    return jobs_found

if __name__ == '__main__':
    print('[Naukri] Starting Naukri API scraper...')
    jobs = scrape_naukri_jobs()
    print(f'[Naukri] Done. {len(jobs)} new jobs added.')
    print(json.dumps(jobs, indent=2))
