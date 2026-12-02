"""Offline storage administration, not a worker or web application."""

import argparse

from jobfinder.storage.database import Database, backup, default_path, inspect_database, restore


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", default=str(default_path()))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Initialize a new/empty file or validate an existing schema")
    commands.add_parser("check", help="Read-only schema and integrity verification")
    for name in ("backup", "restore"):
        command = commands.add_parser(name)
        command.add_argument(
            "destination", help="New destination file; existing files are rejected"
        )
    args = parser.parse_args()
    if args.command == "init":
        db = Database(args.database)
        try:
            db.initialize()
        finally:
            db.close()
    elif args.command == "check":
        from pathlib import Path

        inspect_database(Path(args.database))
    elif args.command == "backup":
        backup(args.database, args.destination)
    else:
        restore(args.database, args.destination)
    print("Storage operation completed successfully.")


if __name__ == "__main__":
    main()
