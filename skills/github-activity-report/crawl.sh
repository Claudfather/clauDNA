#!/bin/bash
# Per-repo crawl for GitHub activity stats.
# Avoids the search API's 1,000-result pagination cap by hitting each repo's
# pulls and commits endpoints directly.
#
# Required env vars:
#   SCOPE          GitHub org login OR username (personal scope)
#   SINCE_DATE     YYYY-MM-DD (window start, inclusive)
#   UNTIL_DATE     YYYY-MM-DD (window end, inclusive)
#   OUT            output dir: the exact private session scratch directory the
#                  calling skill supplies, holding repos.txt
#
# Optional:
#   SCOPE_TYPE     "org" or "user" (default: org). Affects which API path lists repos.
#                  Repos must already be listed in $OUT/repos.txt — this script does not
#                  list repos itself; the calling skill writes that file.

set -eu
set -o pipefail

: "${SCOPE:?SCOPE is required (org login or username)}"
: "${SINCE_DATE:?SINCE_DATE is required (YYYY-MM-DD)}"
: "${UNTIL_DATE:?UNTIL_DATE is required (YYYY-MM-DD)}"
: "${OUT:?OUT is required: the allocated private session scratch directory holding repos.txt}"

SINCE="${SINCE_DATE}T00:00:00Z"
UNTIL="${UNTIL_DATE}T23:59:59Z"

mkdir -p "$OUT"

if [ ! -s "$OUT/repos.txt" ]; then
  echo "ERROR: $OUT/repos.txt not found or empty. The calling skill should write the repo list there before invoking this script." >&2
  exit 2
fi

# Reports are consumable only after the complete crawl succeeds.
rm -f "$OUT/per_repo.tsv" "$OUT/prs.jsonl" "$OUT/commits.jsonl"
stage=$(mktemp -d "$OUT/.crawl.XXXXXX")
trap 'rm -rf "$stage"' EXIT
: > "$stage/prs.jsonl"
: > "$stage/commits.jsonl"
printf 'repo\tprs\tcommits\n' > "$stage/per_repo.tsv"

read_page() {
  local endpoint=$1 query=$2
  local context="$repo $endpoint page $page"
  if ! gh api "repos/$SCOPE/$repo/$endpoint?$query&per_page=100&page=$page" > "$stage/page"; then
    printf 'ERROR: request failed for %s\n' "$context" >&2
    return 1
  fi
  # Validate the container, identifiers and fields needed to count/filter a page.
  # GitHub permits missing attribution on both PRs and commits.
  if ! n=$(jq -ser --arg endpoint "$endpoint" '
    def timestamp:
      type == "string" and
      test("^[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt]([01][0-9]|2[0-3]):[0-5][0-9]:([0-5][0-9]|60)([.][0-9]+)?([Zz]|[+-]([01][0-9]|2[0-3]):[0-5][0-9])$") and
      (.[:10] as $date | try (($date + "T00:00:00Z" | fromdateiso8601 | todateiso8601 | .[:10]) == $date) catch false);
    def nullable_string: . == null or type == "string";
    def valid_row:
      type == "object" and
      (if $endpoint == "pulls" then
         (.number | type == "number" and . > 0 and . == floor) and
         (.created_at | timestamp) and has("merged_at") and (.merged_at | . == null or timestamp) and
         (.state | type == "string") and has("user") and (.user | . == null or (.login | type == "string"))
       else
         (.sha | type == "string" and length > 0) and has("author") and
         (.author | . == null or (type == "object" and (.login | nullable_string))) and
         (.commit | type == "object" and has("author")) and
         (.commit.author | . == null or (type == "object" and (.name | nullable_string) and (.date | . == null or timestamp)))
       end);
    if length == 1 and (.[0] | type == "array" and length <= 100 and all(.[]; valid_row))
    then (.[0] | length) else error("invalid page") end
  ' "$stage/page"); then
    printf 'ERROR: invalid response for %s\n' "$context" >&2
    return 1
  fi
}

i=0
total=$(wc -l < "$OUT/repos.txt" | tr -d ' ')
while IFS= read -r repo || [ -n "$repo" ]; do
  [ -z "$repo" ] && continue
  i=$((i+1))
  printf '[%s/%s] %s\n' "$i" "$total" "$repo" >&2
  pr_count=0
  page=1
  while :; do
    read_page pulls 'state=all&sort=created&direction=desc'
    jq -c --arg s "$SINCE_DATE" --arg u "$UNTIL_DATE" --arg r "$repo" '
      .[] | select(.created_at[:10] >= $s and .created_at[:10] <= $u)
          | {repo: $r, user: .user.login, created: .created_at, merged: .merged_at, state, number}
    ' "$stage/page" > "$stage/rows"
    cat "$stage/rows" >> "$stage/prs.jsonl"
    pr_count=$((pr_count + $(wc -l < "$stage/rows")))
    [ "$n" -lt 100 ] && break
    oldest=$(jq -r '.[-1].created_at[:10]' "$stage/page")
    [[ "$oldest" < "$SINCE_DATE" ]] && break
    page=$((page+1))
    if [ "$page" -gt 100 ]; then
      echo "ERROR: $repo pulls pagination limit reached before completion" >&2
      exit 1
    fi
  done

  commit_count=0
  page=1
  while :; do
    read_page commits "since=$SINCE&until=$UNTIL"
    jq -c --arg r "$repo" '
      .[] | {repo: $r, sha, author: (.author.login // .commit.author.name), date: .commit.author.date}
    ' "$stage/page" >> "$stage/commits.jsonl"
    commit_count=$((commit_count + n))
    [ "$n" -lt 100 ] && break
    page=$((page+1))
    if [ "$page" -gt 100 ]; then
      echo "ERROR: $repo commits pagination limit reached before completion" >&2
      exit 1
    fi
  done
  printf '%s\t%s\t%s\n' "$repo" "$pr_count" "$commit_count" >> "$stage/per_repo.tsv"
done < "$OUT/repos.txt"

mv "$stage/prs.jsonl" "$stage/commits.jsonl" "$stage/per_repo.tsv" "$OUT/"
echo "DONE" >&2
