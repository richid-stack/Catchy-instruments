#!/bin/sh
cd "$(dirname "$0")"
if command -v python3 >/dev/null 2>&1; then
  exec python3 serve.py
fi
echo "Python 3 was not found on this computer."
echo "You do not need it: open index.html in Chrome or Edge and click 'Open pack folder'."
read -r _
