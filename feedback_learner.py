import pandas as pd
import os
import csv
from datetime import datetime

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
TRAINING_FILE = os.path.join(DATA_DIR, "training_data.csv")

# Ensure CSV exists with headers
if not os.path.exists(TRAINING_FILE):
    with open(TRAINING_FILE, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(["text", "label", "source", "timestamp"]) # label: 1=Applied, 0=Trash

def log_user_feedback(text, label, source="telegram"):
    """
    Logs the user's decision to the training dataset.
    label: 1 for Positive (Applied), 0 for Negative (Trash)
    """
    try:
        with open(TRAINING_FILE, 'a', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            # Basic cleaning to avoid CSV breakages
            clean_text = text.replace('\n', ' ').replace('\r', '').strip()
            writer.writerow([clean_text, label, source, datetime.now().isoformat()])
        print(f"✅ Logged feedback: {'Applied' if label==1 else 'Trash'}")
    except Exception as e:
        print(f"❌ Error logging feedback: {e}")

def get_stats():
    if not os.path.exists(TRAINING_FILE):
        return "No data yet."
    try:
        df = pd.read_csv(TRAINING_FILE)
        return df['label'].value_counts().to_dict()
    except Exception as e:
        return str(e)
