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
        "condition_description": "Orange tabby, looks hungry and has a slight limp.",
        "media_urls": ["https://dummyimage.com/600x400/000/fff&text=Cat1"],
        "location": {
            "lat": 23.8103,
            "lon": 90.4125
        }
    },
    {
        "condition_description": "Small black kitten crying near the drain.",
        "media_urls": ["https://dummyimage.com/600x400/000/fff&text=Cat2"],
        "location": {
            "lat": 23.7937, # Gulshan area
            "lon": 90.4066
        }
    },
    {
        "condition_description": "White cat, sleeping under a car. Appears healthy.",
        "media_urls": ["https://dummyimage.com/600x400/000/fff&text=Cat3"],
        "location": {
            "lat": 23.7330, # Dhanmondi, might be slightly >10km from 23.8103
            "lon": 90.3838
        }
    }
]

def report_cats():
    print("Reporting cats...")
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

def get_nearby_cats():
    lat = 23.8103
    lon = 90.4125
    radius_km = 10
    url = f"{BASE_URL}/cats/nearby?lat={lat}&lon={lon}&radius_km={radius_km}"
    print(f"\nSearching for cats within {radius_km}km of ({lat}, {lon})...")
    
    try:
        with urllib.request.urlopen(url) as response:
            cats = json.loads(response.read().decode('utf-8'))
            print(f"\n🐾 Found {len(cats)} cats nearby:\n" + "-"*40)
            for cat in cats:
                print(f"ID: {cat['id']}")
                print(f"Condition: {cat['condition_description']}")
                print(f"Location: {cat['lat']}, {cat['lon']} ({cat['distance_km']} km away)")
                print(f"Status: {cat['status']} / Urgency: {cat['urgency']}")
                print(f"Images: {', '.join(cat['media_urls'])}")
                print(f"Reported At: {cat['created_at']}")
                print("-" * 40)
    except urllib.error.URLError as e:
        print(f"❌ Failed to retrieve cats: {e}")

if __name__ == "__main__":
    report_cats()
    get_nearby_cats()
