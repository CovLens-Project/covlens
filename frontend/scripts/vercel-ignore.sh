#!/bin/sh
# Vercel ignoreCommand: exit 0 skips the build, anything else builds.
# Vercel clones shallow (depth 10), so after many backend merges the last
# deployed commit is often missing and every main commit used to build,
# which burned the Hobby daily deployment limit.
paths=". ../packages ../pnpm-lock.yaml ../package.json ../pnpm-workspace.yaml"
prev="$VERCEL_GIT_PREVIOUS_SHA"
[ -n "$prev" ] || exit 1

if ! git cat-file -e "$prev^{commit}" 2>/dev/null; then
  git fetch --quiet --deepen=200 origin 2>/dev/null || true
fi
if git cat-file -e "$prev^{commit}" 2>/dev/null; then
  # shellcheck disable=SC2086
  git diff --quiet "$prev" HEAD -- $paths
  exit $?
fi

# Still unreachable: main is squash-merged, so one commit is one PR.
# shellcheck disable=SC2086
git diff --quiet HEAD^ HEAD -- $paths
