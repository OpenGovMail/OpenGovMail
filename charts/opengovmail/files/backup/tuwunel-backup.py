# Asks Tuwunel for an online database backup and waits until it is done.
# The backup-trigger sidecar in Tuwunel's pod sees .backup-requested and
# sends Tuwunel SIGUSR2. Tuwunel writes meta/<id> when the backup is
# complete, then deletes the oldest backups down to tuwunel.backup.keep.
import pathlib, sys, time

backups = pathlib.Path(sys.argv[1])
keep = int(sys.argv[2])

def fail(msg):
    sys.exit(f"backup: FAILED: {msg}")

def backup_ids():
    meta = backups / "meta"
    return sorted(int(p.name) for p in meta.iterdir() if p.name.isdigit()) if meta.is_dir() else []

before = max(backup_ids(), default=0)
request = backups / ".backup-requested"
request.touch()
started = time.time()
while request.exists():
    if time.time() - started > 60:
        request.unlink(missing_ok=True)
        fail("Tuwunel's backup-trigger sidecar didn't pick up the request within 60 seconds. "
             "Is tuwunel.backup.trigger.enabled on, and the Tuwunel pod running?")
    time.sleep(2)

while True:
    ids = backup_ids()
    if ids and ids[-1] > before and len(ids) <= keep:
        break
    if time.time() - started > 3600:
        fail("Tuwunel made no new database backup within an hour. Look for 'backup' in its log.")
    time.sleep(5)
# Tuwunel deletes the old backups' files after their meta files.
time.sleep(10)
print(f"backup: Tuwunel made database backup {ids[-1]}")
