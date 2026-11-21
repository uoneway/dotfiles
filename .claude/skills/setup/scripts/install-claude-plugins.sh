#!/bin/bash
# install-claude-plugins.sh — settings.base.json에서 켜 둔 Claude Code 플러그인을 설치한다.
# enabledPlugins는 "켜짐"만 기록하고 설치는 하지 않는다. 대화형 세션을 띄운 적 없는 머신에서는
# 켜 둔 플러그인이 설치되지 않은 채 남아 훅이 돌지 않는다. 이미 설치된 것은 건너뛴다.
# 실패해도 다른 설정에 영향이 없도록 경고만 내고 0을 돌려준다.
# Usage: bash install-claude-plugins.sh

DOTFILES="$(cd "$(dirname "$0")/../../../../" && pwd)"
BASE="$DOTFILES/config/ai/claude/settings.base.json"
INSTALLED="$HOME/.claude/plugins/installed_plugins.json"

[ -f "$BASE" ] || { echo "  [skip] settings.base.json not found"; exit 0; }

# ssh로 실행되는 원격 apply에서는 ~/.local/bin이 PATH에 없다.
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) PATH="$HOME/.local/bin:$PATH" ;; esac
if ! command -v claude >/dev/null 2>&1; then
  echo "  [warn] claude not found — enabled plugins not installed"
  exit 0
fi

missing="$(python3 -I - "$BASE" "$INSTALLED" <<'PY'
import json, os, sys
base = json.load(open(sys.argv[1]))
installed = {}
if os.path.exists(sys.argv[2]):
    data = json.load(open(sys.argv[2]))
    installed = data.get("plugins", data)
for name, on in (base.get("enabledPlugins") or {}).items():
    if on is True and not installed.get(name):
        print(name)
PY
)" || { echo "  [warn] could not read plugin state"; exit 0; }

[ -n "$missing" ] || { echo "  [ok] enabled Claude Code plugins are installed"; exit 0; }

for p in $missing; do
  if claude plugin install "$p" >/dev/null 2>&1; then
    echo "  [ok] installed plugin: $p"
  else
    echo "  [warn] could not install plugin: $p (run: claude plugin install $p)"
  fi
done
exit 0
