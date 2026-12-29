#!/usr/bin/env bash
# Usage: upload.sh <file>
# Uploads to GoFile and prints the link. GOFILE_TOKEN is optional.
set -u

AUTH=()
[ "${GOFILE_TOKEN:-}" ] && AUTH=(-H "Authorization: Bearer $GOFILE_TOKEN")

for i in 1 2 3 4 5; do
    REPLY="$(curl -sS --max-time 1800 "${AUTH[@]}" -F "file=@$1" https://upload.gofile.io/uploadfile)"
    LINK="$(jq -r '.data.downloadPage // empty' <<< "$REPLY" 2> /dev/null)"
    if [ "$LINK" ]; then
        echo "$LINK"
        exit 0
    fi
    echo "Upload failed, try $i: $REPLY" >&2
    sleep $((i * 10))
done

exit 1
