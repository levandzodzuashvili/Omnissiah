#!/usr/bin/env bash
set -euo pipefail

check() {
  local name="$1"; shift
  if "$@" >/dev/null 2>&1; then
    echo "OK   $name"
  else
    echo "FAIL $name  (command: $*)"
    exit 1
  fi
}

check "Claude Code" claude --version
check "Codex"       codex --version
check "Gemini"      gemini --version
check "Node"        node --version
check "Python"      python --version
check "Docker"      docker --version

# Lint/test tools used by the gate. npx --no-install fails fast if not in node_modules.
check "ESLint"      npx --no-install eslint --version
check "TypeScript"  npx --no-install tsc --version

echo "All CLIs available."
