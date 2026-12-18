#!/bin/zsh
set -eu
cd "$0:A:h"
if curl --noproxy '*' -fsS --max-time 2 http://127.0.0.1:8765/ 2>/dev/null | grep -q '<title>SkillLoom'; then
  open http://127.0.0.1:8765/
else
  exec python3 studio.py
fi
