# Copies shared.db and every user_*.db with the SQLite online backup, which
# gives a consistent copy while Raven keeps writing, then checks each copy.
import datetime, pathlib, sqlite3, sys, urllib.parse

src = pathlib.Path(sys.argv[1])
dst = pathlib.Path(sys.argv[2])
if not (src / "shared.db").is_file():
    sys.exit(f"backup: FAILED: no shared.db in {src}. Is this Raven's data volume?")
dst.mkdir(parents=True)

dbs = [src / "shared.db"] + sorted(src.glob("user_*.db"))
for db in dbs:
    # Read-only, and wait up to 30 seconds for a write in progress to finish.
    uri = "file:" + urllib.parse.quote(str(db)) + "?mode=ro"
    source = sqlite3.connect(uri, uri=True, timeout=30)
    copy = sqlite3.connect(dst / db.name)
    try:
        source.backup(copy)
        result = copy.execute("PRAGMA quick_check").fetchone()[0]
        if result != "ok":
            sys.exit(f"backup: FAILED: the copy of {db.name} fails its check: {result}")
    finally:
        copy.close()
        source.close()

(dst.parent / "COPIED_AT").write_text(
    datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") + "\n")
print(f"backup: copied {len(dbs)} Raven databases")
