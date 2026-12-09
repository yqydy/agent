import sqlite3
import sys
from contextlib import closing
from pathlib import Path

source, target = map(Path, sys.argv[1:3])
with target.open('xb'):
    pass
try:
    with closing(sqlite3.connect(f'{source.as_uri()}?mode=ro', uri=True)) as db, closing(sqlite3.connect(target)) as out:
        db.backup(out)
except Exception:
    target.unlink(missing_ok=True)
    raise
