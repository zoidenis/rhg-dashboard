#!/usr/bin/env bash
# Backs up all application data volumes, including identity accounts and the
# Purchasing mail settings. Archives contain secrets, so keep them private.
#
# Each SQLite database is copied with SQLite's online backup (a consistent copy even while the app writes), checked
# with "PRAGMA integrity_check" and only then archived; every other file is archived as it is. A tar of the live
# files could catch a database and its WAL at different moments (audit R11, 17 Dec 2026). The script stops with an
# error when a copy is not sound or the disk has no room, so a failed night shows in cron's mail and the log.
set -euo pipefail
umask 077
DEST="${1:-/opt/rhg/backups}"
KEEP_DAYS="${KEEP_DAYS:-7}"
# any image of ours has Python and sqlite3; identity's is the smallest
IMAGE="${BACKUP_IMAGE:-rhg-identity:latest}"
mkdir -p "$DEST"
chmod 700 "$DEST"
STAMP=$(date +%F-%H%M)

# 7 days: Finance's archive is ~400 MB a day, and with 30 days the 25 GB disk filled up on 24 Nov 2026
# (identity could not open its database and pulse went down). The old archives go first, so a full disk cannot stop
# the clean-up, and the night is skipped when the room left is under twice the last night's archives.
# The newest archive of each volume always stays, whatever its age: when the backups stop working, the clean-up must
# not take the last good copy (from 18 to 23 Dec 2026 nothing was written and every older archive was deleted).
find "$DEST" -maxdepth 1 -name 'deploy_*-data-*.tar.gz' -mtime +$((KEEP_DAYS - 1)) | while read -r f; do
  v=$(basename "$f"); v="${v%%-data-*}-data"
  newest=$(ls -t "$DEST/$v"-*.tar.gz | head -1)
  [ "$f" = "$newest" ] || rm -f -- "$f"
done
last=$(find "$DEST" -name '*.tar.gz' -mtime -1 -printf '%s\n' 2>/dev/null | awk '{s+=$1} END {print s+0}')
free=$(df --output=avail -B1 "$DEST" | tail -1)
if [ "$last" -gt 0 ] && [ "$free" -lt $((last * 2)) ]; then
  echo "backup: not enough disk space in $DEST ($free bytes free, last night's archives $last bytes)" >&2
  exit 1
fi

failed=0
for v in deploy_finance-data deploy_purchasing-data deploy_identity-data deploy_work-data; do
  # RHG Work has a volume only once it was switched on (docker run -v would create an empty one)
  if [ "$v" = deploy_work-data ] && ! docker volume inspect "$v" >/dev/null 2>&1; then continue; fi
  out="/out/${v}-${STAMP}.tar.gz"
  # the volume is mounted writable only because SQLite needs its -shm file to read a database in WAL mode;
  # nothing in it is changed.
  # -i: the script reaches Python on stdin; without it Python reads nothing and ends well, having copied nothing.
  # --user 0: the image runs as rhg, who may not write into $DEST (root only)
  if docker run --rm -i --user 0 -v "$v":/data -v "$DEST":/out --entrypoint python "$IMAGE" - "$out" <<'PY'
import os, sqlite3, sys, tarfile, tempfile
from pathlib import Path

out, src = sys.argv[1], Path("/data")
stage = Path(tempfile.mkdtemp(prefix="dbcopy-"))
bad = []


def is_sqlite(p):
    try:
        with open(p, "rb") as f:
            return f.read(16) == b"SQLite format 3\x00"
    except OSError:
        return False


os.umask(0o077)
with tarfile.open(out + ".part", "w:gz") as tar:
    for p in sorted(src.rglob("*")):
        rel = p.relative_to(src)
        if not p.is_file() or p.name.endswith(("-wal", "-shm", "-journal")):
            continue
        if is_sqlite(p):
            copy = stage / (str(rel).replace("/", "__"))
            try:
                s = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=60)
                d = sqlite3.connect(copy)
                s.backup(d)
                s.close()
                check = d.execute("PRAGMA integrity_check").fetchone()[0]
                d.close()
            except sqlite3.Error as exc:
                check = f"cannot be copied ({exc})"
            if check != "ok":
                bad.append(f"{rel}: {check}")
                continue
            tar.add(copy, arcname=str(rel))
            copy.unlink()
            print(f"    {rel}: copied, integrity ok")
        else:
            tar.add(p, arcname=str(rel))
if bad:
    os.remove(out + ".part")
    print("    NOT SOUND: " + "; ".join(bad), file=sys.stderr)
    sys.exit(2)
# the archive opens and lists: what a restore needs first
with tarfile.open(out + ".part", "r:gz") as tar:
    n = len(tar.getnames())
os.replace(out + ".part", out)
print(f"    {n} files")
PY
     [ -s "$DEST/${v}-${STAMP}.tar.gz" ]
  then
    echo "  $DEST/${v}-${STAMP}.tar.gz"
  else
    echo "backup: $v FAILED, its archive was not kept" >&2
    failed=1
  fi
done
exit $failed
