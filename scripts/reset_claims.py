"""Empty the claims database, for example after testing and before the judges' run.

A bill seen under one claim ID counts as a duplicate when it arrives again under another. Test runs therefore leave
history that can make a genuine claim look like a copy.

python scripts/reset_claims.py          show what would be deleted
python scripts/reset_claims.py --yes    delete every claim, document and audit event
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, select

from backend.db import Base, engine, ensure_schema


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--yes", action="store_true", help="delete the rows")
    options = parser.parse_args()
    ensure_schema()
    print(f"Database: {engine.url.host or 'local'}/{engine.url.database}")
    with engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            count = connection.scalar(select(func.count()).select_from(table))
            if options.yes:
                connection.execute(table.delete())
            print(f"  {table.name}: {count} {'deleted' if options.yes else 'rows'}")
    if not options.yes:
        print("Nothing was deleted. Add --yes to delete these rows.")


if __name__ == "__main__":
    main()
