#!/bin/bash
# Is precies deze code het afgelopen etmaal al groen door Validate gekomen? Schrijft ja=true of ja=false naar GITHUB_OUTPUT.
# Kijkt naar de inhoud (tree), niet naar de commit: na samenvoegen heeft dezelfde code een andere commit.
# Lukt het opvragen niet, dan is het antwoord nee en wordt er gewoon getest.
tree=$(git rev-parse 'HEAD^{tree}')
sinds=$(date -u -d '24 hours ago' +%Y-%m-%dT%H:%M:%SZ)
export tree
n=$(gh api -X GET "repos/$GITHUB_REPOSITORY/actions/workflows/validate.yml/runs" \
  -f status=success -f event=push -f created=">=$sinds" -F per_page=100 \
  --jq '[.workflow_runs[] | select(.head_commit.tree_id == env.tree)] | length') || n=0
ja=false; [ "${n:-0}" -gt 0 ] 2>/dev/null && ja=true
echo "Code $tree al getest: $ja"
echo "ja=$ja" >> "${GITHUB_OUTPUT:-/dev/null}"
