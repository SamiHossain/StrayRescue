"""Phase 1 migration: add `status` and `urgency` columns to stray_cats.

Safe to run repeatedly: each column is added only if PRAGMA table_info shows it missing.
Existing rows are kept and receive the column default. With no database yet it does nothing.

Usage (from stray_animal_rescue/):
    python migrate_phase1.py [path/to/stray_cats.db]
Default path: stray_cats.db next to this script.
"""
import os
import sqlite3
import sys

TABLE = "stray_cats"

COLUMNS = {
    "status": (
        "TEXT NOT NULL DEFAULT 'needs_help' "
        "CHECK (status IN ('needs_help', 'in_progress', 'rescued'))"
    ),
    "urgency": (
        "TEXT NOT NULL DEFAULT 'medium' "
        "CHECK (urgency IN ('low', 'medium', 'high'))"
    ),
}


def existing_columns(conn):
    return {row[1] for row in conn.execute(f"PRAGMA table_info({TABLE})")}


def migrate(db_path):
    # A fresh install has nothing to migrate: the server creates the tables, with every column,
    # the first time it starts.
    if not os.path.exists(db_path):
        print(f"No database at {db_path} yet; it will be created when the server starts. Nothing to migrate.")
        return

    conn = sqlite3.connect(db_path)
    try:
        cols = existing_columns(conn)
        if not cols:
            print(f"Table '{TABLE}' not in {db_path} yet; it will be created when the server starts. Nothing to migrate.")
            return

        rows_before = conn.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0]
        print(f"Database: {os.path.abspath(db_path)}")
        print(f"Rows in {TABLE}: {rows_before}")

        with conn:  # one transaction: both columns or neither
            for name, ddl in COLUMNS.items():
                if name in cols:
                    print(f"  = {name}: already present, skipped")
                else:
                    conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN {name} {ddl}")
                    print(f"  + {name}: added")

        rows_after = conn.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0]
        if rows_after != rows_before:
            sys.exit(f"Row count changed: {rows_before} -> {rows_after}")

        print("Columns now:", ", ".join(row[1] for row in conn.execute(f"PRAGMA table_info({TABLE})")))
        print(f"Rows kept: {rows_after}")
    finally:
        conn.close()


if __name__ == "__main__":
    default = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stray_cats.db")
    migrate(sys.argv[1] if len(sys.argv) > 1 else default)
