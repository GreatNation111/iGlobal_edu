"""Optional one-time provisioning before enabling iTEST Keypoints retrieval."""
import os
import sys
from pathlib import Path
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from keypoints_ai_routes import ensure_ai_indexes


def main():
    load_dotenv()
    uri = os.environ.get('MONGODB_URI')
    if not uri:
        raise SystemExit('MONGODB_URI is required in the IES deployment environment.')
    with MongoClient(uri) as client:
        try:
            database = client.get_database()
        except Exception:
            database = client.get_database('iglobals_edu')
        ensure_ai_indexes(database)
    print('iTEST Keypoints text and TTL indexes are ready.')


if __name__ == '__main__':
    main()
