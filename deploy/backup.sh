#!/bin/sh
# Back up / restore everything CabinetSight stores: the Postgres database and the photos, evidence and reports.
#   docker compose run --rm backup                       -> ./backups/cabinetsight-<time>.tar.gz (newest $KEEP kept)
#   docker compose run --rm backup restore <file name>   -> saves the current state first, then restores
set -eu
umask 077
B=${BACKUP_DIR:-/backups}
D=${FILES_DIR:-/data}
KEEP=${KEEP:-7}
T=""
cleanup() { [ -z "$T" ] || rm -rf "${T:?}"; T=""; }
trap cleanup EXIT

backup() {
  N="$1-$(date -u +%Y%m%d-%H%M%S)"
  T=$(mktemp -d "$B/.tmp-XXXXXX")
  pg_dump -Fc -f "$T/db.dump"                   # database first: a run saved meanwhile only adds files, never a row without files
  tar -C "$D" -cf "$T/files.tar" .
  tar -C "$T" -czf "$T/all.tar.gz" db.dump files.tar
  tar -tzf "$T/all.tar.gz" >/dev/null
  mv "$T/all.tar.gz" "$B/$N.tar.gz"             # appears only when complete
  cleanup
  echo "saved $N.tar.gz ($(du -h "$B/$N.tar.gz" | cut -f1))"
}

case "${1:-backup}" in
  backup)
    backup cabinetsight
    # only our own scheduled backups are rotated; before-restore copies are kept
    ls -1 "$B" | grep '^cabinetsight-[0-9]*-[0-9]*\.tar\.gz$' | sort -r | tail -n +"$((KEEP + 1))" | while read -r f; do
      rm "${B:?}/${f:?}"
      echo "removed old $f"
    done
    ;;
  restore)
    F="$B/$(basename "${2:?which file? see ./backups}")"
    [ -f "$F" ] || { echo "not found: $F" >&2; exit 1; }
    tar -tzf "$F" db.dump files.tar >/dev/null  # refuse damaged or foreign files before touching anything
    backup before-restore
    T=$(mktemp -d "$B/.tmp-XXXXXX")
    tar -C "$T" -xzf "$F"
    pg_restore --clean --if-exists --no-owner --single-transaction -d "$PGDATABASE" "$T/db.dump"
    tar -C "$D" -xf "$T/files.tar"
    echo "restored $(basename "$F"): $(psql -Atc 'select count(*) from runs') runs"
    ;;
  *) echo "usage: backup | restore <file name>" >&2; exit 2 ;;
esac
