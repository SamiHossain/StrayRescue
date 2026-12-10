import urllib.request
import json
import urllib.error

import os
import sys

# Emoji output crashes on Windows consoles using cp1252.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE_URL = os.environ.get("STRAYRESCUE_API_URL", "http://127.0.0.1:8080")

cats_to_report = [
    {
        "condition_description": "Friendly ginger cat in Uttara, looks like it needs some water.",
        "media_urls": ["https://placecats.com/neo/300/200"],
        "location": {
            "lat": 23.8759,
            "lon": 90.3984
        }
    },
    {
        "condition_description": "Small black and white kitten spotted in Banani near a grocery store.",
        "media_urls": ["https://placecats.com/millie/300/200"],
        "location": {
            "lat": 23.7940,
            "lon": 90.4043
        }
    },
    {
        "condition_description": "Scared looking tabby in Mohammadpur hiding under vehicles.",
        "media_urls": ["https://placecats.com/neo/300/200"],
        "location": {
            "lat": 23.7658,
            "lon": 90.3584
        }
    },
    {
        "condition_description": "Injured white cat in Dhanmondi, has a limp.",
        "media_urls": ["https://placecats.com/millie/300/200"],
        "location": {
            "lat": 23.7461,
            "lon": 90.3742
        }
    },
    {
        "condition_description": "Mother cat with kittens in Badda, very hungry.",
        "media_urls": ["https://placecats.com/neo/300/200"],
        "location": {
            "lat": 23.7805,
            "lon": 90.4267
        }
    }
]

def report_cats():
    print("Seeding database with 5 demo cats...")
    for cat in cats_to_report:
        req = urllib.request.Request(
            f"{BASE_URL}/cats/report",
            data=json.dumps(cat).encode('utf-8'),
            headers={'Content-Type': 'application/json'}
        )
        try:
            with urllib.request.urlopen(req) as response:
                result = json.loads(response.read().decode('utf-8'))
                print(f"✅ Reported: {result['condition_description'][:30]}... (ID: {result['id']})")
        except urllib.error.URLError as e:
            print(f"❌ Failed to report: {e}")

if __name__ == "__main__":
    report_cats()
