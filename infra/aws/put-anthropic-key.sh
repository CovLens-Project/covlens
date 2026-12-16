#!/usr/bin/env bash
# Run by a person, in their own terminal. Stores ANTHROPIC_API_KEY as a SecureString (also used to rotate it).
# The key is typed without echo and never goes through argv, a file, or shell history.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

if [[ "$DRY_RUN" == 1 ]]; then
  say "+ read -rs (prompt for the key, hidden)"
  printf 'dry-run-placeholder\n' | OVERWRITE=true ssm_put_secret "${SSM_PREFIX}/ANTHROPIC_API_KEY"
  exit 0
fi

[[ -t 0 ]] || die "run this in an interactive terminal; do not pipe the key in"
printf 'Anthropic API key (input is hidden): ' >&2
read -rs key
printf '\n' >&2
printf '%s\n' "$key" | OVERWRITE=true ssm_put_secret "${SSM_PREFIX}/ANTHROPIC_API_KEY"
unset key
