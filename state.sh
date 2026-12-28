#!/usr/bin/env bash
# Keeps the database as one compressed commit on the bot-state branch.
set -euo pipefail
B=bot-state; DB=data/coins.db; mkdir -p data
if [ "$1" = restore ]; then
  rc=0; git ls-remote --exit-code --heads origin $B >/dev/null || rc=$?
  [ $rc -eq 2 ] && exit 0      # no state yet
  [ $rc -eq 0 ] || exit $rc    # never continue with an empty database after a network error
  git fetch -q --depth=1 origin $B
  git show FETCH_HEAD:coins.db.gz | gunzip > $DB.tmp
  mv $DB.tmp $DB
else
  [ -f $DB ] || exit 0
  T=$(mktemp -d); gzip -nc $DB > $T/s.gz
  blob=$(git hash-object -w $T/s.gz)
  tree=$(printf '100644 blob %s\tcoins.db.gz\n' $blob | git mktree)
  c=$(git -c user.name=bot -c user.email=bot@users.noreply.github.com commit-tree $tree -m state)
  for i in 1 2 3; do git push -qf origin $c:refs/heads/$B && exit 0; sleep 5; done
  exit 1
fi
