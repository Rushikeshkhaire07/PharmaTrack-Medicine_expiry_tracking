"""Database initialization and inspection utility for PharmaTrack.

Usage:
    python database/init_db.py           # Create tables & seed demo data if empty
    python database/init_db.py --reset   # Drop & recreate tables, then re-seed demo data
    python database/init_db.py --status  # Print configured DB URI and row counts
"""

import argparse
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from pharmatrack import create_app
from pharmatrack.extensions import db
from pharmatrack.models import ActivityLog, Alert, Medicine, User
from pharmatrack.services.seed import seed_demo_data


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize or inspect PharmaTrack database.")
    parser.add_argument("--reset", action="store_true", help="Drop all tables, recreate, and re-seed demo data.")
    parser.add_argument("--status", action="store_true", help="Show table counts without modifying data.")
    args = parser.parse_args()

    app = create_app()
    with app.app_context():
        uri = app.config["SQLALCHEMY_DATABASE_URI"]
        if args.reset:
            db.drop_all()
            db.create_all()
            seed_demo_data()
            print(f"Reset and seeded database: {uri}")
        elif not args.status:
            db.create_all()
            created = seed_demo_data()
            print(f"Database ready ({'seeded' if created else 'already initialized'}): {uri}")

        print(f"Database URI : {uri}")
        print(f"Users        : {User.query.count()}")
        print(f"Medicines    : {Medicine.query.count()}")
        print(f"Alerts       : {Alert.query.count()}")
        print(f"ActivityLogs : {ActivityLog.query.count()}")


if __name__ == "__main__":
    main()
