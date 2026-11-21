#!/bin/sh
# Nightly Postgres backup (runs in the "backup" service). pg_dump custom format, checked by listing its
# contents, newest $BACKUP_KEEP kept. The stored files (/blobs: evidence, reports, videos) are archived too,
# newest $BLOB_KEEP kept, because the dump only holds their keys. Restore: see deploy/server/README.md.
set -eu
KEEP="${BACKUP_KEEP:-14}"
BLOB_KEEP="${BLOB_KEEP:-3}"
AT="${BACKUP_AT_UTC:-21:30}"

backup_once() {
  stamp=$(date -u +%Y%m%d-%H%M%S)
  out="/backups/paralax-$stamp.dump"
  pg_dump --format=custom --file="$out.part"
  pg_restore --list "$out.part" > /dev/null # fails on a broken dump
  mv "$out.part" "$out"
  ls -1t /backups/paralax-*.dump | tail -n +"$((KEEP + 1))" | xargs -r rm -f
  echo "backup ok: $out"
  if [ -d /blobs ]; then
    files="/backups/blobs-$stamp.tar.gz"
    tar -czf "$files.part" -C /blobs .
    tar -tzf "$files.part" > /dev/null # fails on a broken archive
    mv "$files.part" "$files"
    ls -1t /backups/blobs-*.tar.gz | tail -n +"$((BLOB_KEEP + 1))" | xargs -r rm -f
    echo "files ok: $files"
  fi
}

while true; do
  now=$(date -u +%s)
  next=$(date -u -d "$(date -u +%Y-%m-%d) $AT" +%s)
  [ "$next" -le "$now" ] && next=$((next + 86400))
  sleep $((next - now))
  backup_once || echo "backup FAILED" >&2
done
