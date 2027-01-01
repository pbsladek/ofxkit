#!/usr/bin/env bash
set -euo pipefail

export GH_REPO=pbsladek/ofxkit
branch=release-please--branches--main
label='autorelease: pending'

watch_push() {
    local workflow=$1 commit=$2 run
    for ((i=0; i<30; i++)); do
        run=$(gh run list --workflow "$workflow" --commit "$commit" --event push \
            --limit 1 --json databaseId --jq '.[0].databaseId // empty')
        if [[ -n "$run" ]]; then
            gh run watch "$run" --exit-status
            return
        fi
        sleep 4
    done
    echo "No $workflow push run found for $commit" >&2
    exit 1
}

pending_pr() {
    gh pr list --base main --head "$branch" --state "$1" --author @me --label "$label" \
        --json number,isCrossRepository --jq '.[] | select(.isCrossRepository == false) | .number'
}

pr=$(pending_pr merged)
if [[ -z "$pr" ]]; then
    gh auth token --hostname github.com | npx --yes --ignore-scripts release-please@17.13.1 \
        release-pr --repo-url="$GH_REPO" --target-branch=main --token=/dev/stdin
    pr=$(pending_pr open)
    if [[ ! "$pr" =~ ^[0-9]+$ ]]; then
        echo "Expected one release PR for your account. Check the commits since the last release." >&2
        exit 1
    fi

    dir=$(mktemp -d)
    trap 'rm -rf -- "$dir"' EXIT
    gh repo clone "$GH_REPO" "$dir/repo" -- --branch "$branch" --quiet
    (
        cd "$dir/repo"
        git merge-base --is-ancestor origin/main HEAD
        test "$(git rev-parse HEAD)" = "$(gh pr view "$pr" --json headRefOid --jq .headRefOid)"
        git diff --exit-code origin/main...HEAD -- . ':!.release-please-manifest.json' \
            ':!CHANGELOG.md' ':!pyproject.toml' ':!src/ofxkit/__init__.py' ':!uv.lock'
        uv lock
        git show origin/main:CHANGELOG.md | uv run --locked python -m scripts.release finalize-changelog
        if ! git diff --quiet -- uv.lock CHANGELOG.md; then
            git commit -m 'chore: finalize release notes and lockfile' -- uv.lock CHANGELOG.md
            git push origin "HEAD:$branch"
        fi
        head=$(git rev-parse HEAD)
        watch_push ci.yml "$head"
        gh pr checks "$pr" --watch --fail-fast
        gh pr merge "$pr" --merge --match-head-commit "$head"
    )
fi
[[ "$pr" =~ ^[0-9]+$ ]]
commit=$(gh pr view "$pr" --json mergeCommit --jq .mergeCommit.oid)
watch_push release.yml "$commit"
gh label create 'autorelease: tagged' --color 0E8A16 --force
gh pr edit "$pr" --remove-label "$label" --add-label 'autorelease: tagged'
