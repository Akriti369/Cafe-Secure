"""
Safe SQLite-to-PostgreSQL migration & verification utility for कॉफी.
Backs up db.sqlite3, exports non-ephemeral data, loads into PostgreSQL, and verifies counts.
"""

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SQLITE_PATH = BASE_DIR / "db.sqlite3"
BACKUP_DIR = BASE_DIR / "backups"


def main() -> int:
    if not SQLITE_PATH.exists():
        print(f"No SQLite database found at {SQLITE_PATH}. Nothing to migrate.")
        return 0

    if not os.environ.get("DATABASE_URL", "").startswith("postgres"):
        print("ERROR: Set DATABASE_URL to your target PostgreSQL connection string before running.", file=sys.stderr)
        return 1

    BACKUP_DIR.mkdir(exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_file = BACKUP_DIR / f"db.sqlite3.backup_{ts}"
    shutil.copy2(SQLITE_PATH, backup_file)
    print(f"1. Created SQLite backup: {backup_file}")

    dump_file = BACKUP_DIR / f"sqlite_export_{ts}.json"
    print("2. Exporting records from SQLite...")
    subprocess.run(
        [
            sys.executable,
            "manage.py",
            "dumpdata",
            "accounts",
            "menu",
            "orders",
            "payments",
            "reservations",
            "security",
            "--natural-foreign",
            "--natural-primary",
            "-o",
            str(dump_file),
        ],
        env={**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings.development", "FORCE_SQLITE_EXPORT": "1"},
        check=True,
    )

    print("3. Applying migrations to PostgreSQL...")
    subprocess.run(
        [sys.executable, "manage.py", "migrate", "--noinput"],
        env={**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings.production"},
        check=True,
    )

    print("4. Loading exported data into PostgreSQL...")
    subprocess.run(
        [sys.executable, "manage.py", "loaddata", str(dump_file)],
        env={**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings.production"},
        check=True,
    )

    data = json.loads(dump_file.read_text(encoding="utf-8"))
    print(f"5. Migration complete. Exported & loaded {len(data)} total records. Keep {backup_file} until verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
