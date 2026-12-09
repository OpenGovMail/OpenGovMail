# Copies one component's data into /backup, run as the component's own user.
#
#   copy.py sqlite SRC DST [--require NAME] PATTERN...
#     Copies the databases in SRC that match PATTERN with the SQLite online
#     backup, which gives a consistent copy while the component keeps
#     writing, then checks each copy.
#   copy.py files SRC DST
#     Copies the files under SRC.
#
# Each copy is readable by group 65534, restic's group, and by nobody else.
# DST.permissions.txt records each original's mode, owner and group, for a
# restore. /backup/<component>/COPIED_AT records when the copy was made.
import argparse, datetime, os, pathlib, shutil, sqlite3, stat, sys, urllib.parse

GID = 65534
os.umask(0o027)

def fail(msg):
    sys.exit(f"backup: FAILED: {msg}")

def share(path):
    # The pod's supplementalGroups make this user a member of GID.
    os.chown(path, -1, GID, follow_symlinks=False)

def makedirs(path):
    # Create each missing directory under /backup, group-readable by GID.
    missing = []
    while not path.exists():
        missing.append(path)
        path = path.parent
    for d in reversed(missing):
        d.mkdir()
        share(d)

def record(src, dst, copied):
    # copied holds (path, lstat) pairs, taken when each was copied: a file the
    # component deletes afterwards still has its line.
    with open(f"{dst}.permissions.txt", "w") as out:
        out.write("# mode uid gid path, relative to " + str(src) + "\n")
        for p, st in [(src, src.lstat())] + copied:
            out.write(f"{stat.S_IMODE(st.st_mode):04o} {st.st_uid} {st.st_gid} {p.relative_to(src)}\n")
    share(f"{dst}.permissions.txt")

def stamp(dst):
    # dst is /backup/<component>/<part>; the record names the component.
    component = pathlib.Path("/backup") / dst.relative_to("/backup").parts[0]
    f = component / "COPIED_AT"
    f.write_text(datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") + "\n")
    share(f)

def sqlite_copy(src, dst, patterns, require):
    if require and not (src / require).is_file():
        fail(f"no {require} in {src}. Is the right volume mounted?")
    dbs = sorted({db for pattern in patterns for db in src.glob(pattern) if db.is_file()})
    if not dbs:
        fail(f"no databases matching {' '.join(patterns)} in {src}")
    makedirs(dst)
    copied = []
    for db in dbs:
        # Read-only, and wait up to 30 seconds for a write in progress to finish.
        uri = "file:" + urllib.parse.quote(str(db)) + "?mode=ro"
        try:
            source = sqlite3.connect(uri, uri=True, timeout=30)
            copy = sqlite3.connect(dst / db.name)
            try:
                source.backup(copy)
                result = copy.execute("PRAGMA quick_check").fetchone()[0]
            finally:
                copy.close()
                source.close()
        except sqlite3.Error as e:
            fail(f"could not copy {db}: {e}")
        if result != "ok":
            fail(f"the copy of {db} fails its check: {result}")
        share(dst / db.name)
        copied.append((db, db.lstat()))
    record(src, dst, copied)
    print(f"backup: copied {len(dbs)} databases from {src}")

def files_copy(src, dst):
    if not src.is_dir():
        fail(f"{src} is not a directory. Is the volume mounted?")
    makedirs(dst)
    copied = []

    def walk_error(e):
        if isinstance(e, FileNotFoundError):
            print(f"backup: skipped {e.filename}, which was deleted during the copy")
            return
        fail(f"could not read {e.filename}: {e.strerror}")

    for root, dirs, files in os.walk(src, onerror=walk_error):
        root = pathlib.Path(root)
        if root == src and "lost+found" in dirs:
            dirs.remove("lost+found")
        dirs.sort()
        for name in dirs + sorted(files):
            p = root / name
            target = dst / p.relative_to(src)
            try:
                st = p.lstat()
                if p.is_symlink():
                    os.symlink(os.readlink(p), target)
                elif p.is_dir():
                    target.mkdir()
                elif p.is_file():
                    shutil.copyfile(p, target)
                    os.chmod(target, 0o640)
                else:
                    print(f"backup: skipped {p}, which is not a file or a directory")
                    continue
            except FileNotFoundError:
                # Deleted since it was listed, such as an old RocksDB backup
                # file that Tuwunel prunes after a new backup.
                print(f"backup: skipped {p}, which was deleted during the copy")
                continue
            except OSError as e:
                fail(f"could not copy {p}: {e.strerror}")
            share(target)
            copied.append((p, st))
    record(src, dst, copied)
    print(f"backup: copied {len(copied)} files and directories from {src}")

parser = argparse.ArgumentParser()
sub = parser.add_subparsers(dest="kind", required=True)
sq = sub.add_parser("sqlite")
sq.add_argument("--require")
sq.add_argument("src", type=pathlib.Path)
sq.add_argument("dst", type=pathlib.Path)
sq.add_argument("patterns", nargs="+")
fs = sub.add_parser("files")
fs.add_argument("src", type=pathlib.Path)
fs.add_argument("dst", type=pathlib.Path)
args = parser.parse_args()
if args.kind == "sqlite":
    sqlite_copy(args.src, args.dst, args.patterns, args.require)
else:
    files_copy(args.src, args.dst)
stamp(args.dst)
