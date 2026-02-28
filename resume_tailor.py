import os
import google.generativeai as genai
from PyPDF2 import PdfReader
from docx import Document
import logging

# Set up logging
logger = logging.getLogger(__name__)

GEMINI_API_KEY = os.getenv("API_KEY")

if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)
    # Using Flash model for speed and lower cost
    model = genai.GenerativeModel('gemini-1.5-flash')
else:
    logger.warning("⚠️ No Gemini API Key found. Resume tailoring will fail.")
    model = None

# Placeholder for your resume text
RESUME_TEXT_FILE = "my_resume_text.txt"

def load_master_resume():
    """Loads the user's master resume from a text file."""
    if not os.path.exists(RESUME_TEXT_FILE):
        return None
    try:
        with open(RESUME_TEXT_FILE, 'r') as f:
            return f.read()
    except Exception as e:
        logger.error(f"Error reading resume file: {e}")
        return None

async def generate_tailored_application(job_description):
    """
    Uses Gemini to rewrite the resume summary and generate a cover letter.
    """
    if not model:
        return None

    resume_text = load_master_resume()
    if not resume_text:
        return "⚠️ Please upload your resume text to 'my_resume_text.txt' first."

    prompt = f"""
    You are an expert career coach. I have a Master Resume and a Job Description.
    
    JOB DESCRIPTION:
    {job_description[:3000]}
    
    MY RESUME:
    {resume_text[:3000]}
    
    TASK:
    1. Write a short, punchy Cover Letter (max 200 words) specifically for this job.
    2. Rewrite my "Professional Summary" to align with this job's keywords.
    3. List 5 "Key Skills" from my resume that match this job description.
    
    OUTPUT FORMAT:
    --- COVER LETTER ---
    (Text here)
    
    --- TAILORED SUMMARY ---
    (Text here)
    
    --- MATCHING SKILLS ---
    (Text here)
    """
    
    try:
        response = await model.generate_content_async(prompt)
        return response.text
    except Exception as e:
        logger.error(f"Gemini Error: {e}")
        return None
