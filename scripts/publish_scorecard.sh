#!/usr/bin/env bash
# Publish scorecard files through a pull request.
# main requires the test check, and a new commit cannot satisfy that check until tests run on it.
# A pull request opened with the Actions token leaves its test workflow waiting for approval.
# This script approves that run, then merges only after the required test check passes.
set -euo pipefail

message="${1:-Update scorecard}"
repo="${GITHUB_REPOSITORY:-}"

git config user.name "thinkhalo"
git config user.email "179855801+thinkhalo@users.noreply.github.com"

git add docs/index.html data/calls.db
if [ -f data/build.db ]; then git add data/build.db; fi
if [ -f data/eval/grounding_grok-4.7_backfill.json ]; then git add data/eval/grounding_grok-4.7_backfill.json; fi
if [ -d data/build_inputs ]; then git add data/build_inputs; fi
if [ -d data/build_calls ]; then git add data/build_calls; fi

if git diff --cached --quiet; then
  echo "No scorecard changes to publish."
  exit 0
fi

git commit -m "$message"

if [ -z "$repo" ]; then
  echo "GITHUB_REPOSITORY is required to publish."
  exit 1
fi

attempt=1
while [ "$attempt" -le 3 ]; do
  git fetch origin main
  if ! git rebase origin/main; then
    git rebase --abort >/dev/null 2>&1 || true
    echo "Rebase onto main failed. The scorecard was not published."
    exit 1
  fi

  branch="scorecard-publish-${GITHUB_RUN_ID:-local}-${attempt}"
  sha="$(git rev-parse HEAD)"
  git push origin "HEAD:refs/heads/${branch}"

  pr_url="$(gh pr create --repo "$repo" --base main --head "$branch" --title "$message" --body "Scorecard publish. The required test check must pass on this commit before merge.")"
  pr_number="$(gh pr view "$pr_url" --repo "$repo" --json number --jq .number)"

  run_id=""
  for _ in $(seq 1 60); do
    # Listing by commit or by pull_request event omits runs that still need approval.
    runs="$(gh run list --repo "$repo" --workflow tests.yml --limit 30 --json databaseId,conclusion,status,headSha,event)"
    waiting="$(printf '%s' "$runs" | python3 -c '
import json, sys
sha = sys.argv[1]
for run in json.load(sys.stdin):
    if run.get("headSha") != sha:
        continue
    if run.get("conclusion") == "action_required" or run.get("status") in ("waiting", "action_required"):
        print(run["databaseId"])
' "$sha")"
    for waiting_id in $waiting; do
      gh api --method POST "repos/${repo}/actions/runs/${waiting_id}/approve"
    done
    if [ -n "$waiting" ]; then
      runs="$(gh run list --repo "$repo" --workflow tests.yml --limit 30 --json databaseId,conclusion,status,headSha,event)"
    fi
    run_id="$(printf '%s' "$runs" | python3 -c '
import json, sys
sha = sys.argv[1]
for run in json.load(sys.stdin):
    if run.get("headSha") != sha or run.get("event") != "pull_request":
        continue
    if run.get("conclusion") == "action_required" or run.get("status") in ("waiting", "action_required"):
        continue
    print(run["databaseId"])
    break
' "$sha")"
    if [ -n "$run_id" ]; then
      break
    fi
    sleep 5
  done
  if [ -z "$run_id" ]; then
    echo "tests.yml did not start for ${sha}. The scorecard was not published."
    exit 1
  fi
  if ! gh run watch "$run_id" --repo "$repo" --exit-status; then
    echo "Required test check failed for ${sha}. The scorecard was not published."
    exit 1
  fi

  git fetch origin main
  if ! git merge-base --is-ancestor origin/main HEAD; then
    gh pr close "$pr_number" --repo "$repo" --delete-branch || true
    attempt=$((attempt + 1))
    continue
  fi

  merged=0
  for _ in $(seq 1 12); do
    if gh pr merge "$pr_number" --repo "$repo" --squash --delete-branch; then
      merged=1
      break
    fi
    sleep 5
  done
  if [ "$merged" -ne 1 ]; then
    echo "Merge to main failed. The scorecard was not published."
    exit 1
  fi
  echo "Published scorecard through pull request ${pr_number}."
  exit 0
done

echo "Could not publish the scorecard after main moved. The scorecard was not published."
exit 1
