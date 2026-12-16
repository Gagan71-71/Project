#!/bin/bash
# Double-click this in Finder to run the stroke evidence review menu.
# It just opens formidable.sh from this folder in Terminal.
cd "$(dirname "$0")" || exit 1
bash ./formidable.sh "$@"
rc=$?
echo
printf 'Press Enter to close this window.'
read -r _
exit $rc
