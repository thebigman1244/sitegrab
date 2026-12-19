#!/usr/bin/env bash
# Only call with public release files. Space requests for the public API quota.
set -euo pipefail
api=https://www.virustotal.com/api/v3
request() {
  curl --silent --show-error --fail --max-time 120 -H "x-apikey: ${VT_API_KEY:?}" "$@"
}
for file in "$@"; do
  hash=$(sha256sum "$file" | cut -d' ' -f1)
  report="https://www.virustotal.com/gui/file/$hash"
  echo "$file $report"
  id=$(request -F "file=@$file" "$api/files" | jq -er '.data.id')
  for attempt in {1..20}; do
    sleep 17
    result=$(request "$api/analyses/$id")
    if jq -e '.data.attributes.status == "completed"' <<< "$result" >/dev/null; then
      break
    fi
  done
  jq -e --arg hash "$hash" '
    .meta.file_info.sha256 == $hash and
    .data.attributes.status == "completed" and
    (.data.attributes.stats | .malicious == 0 and .suspicious == 0 and
      (.undetected + .harmless > 0))
  ' <<< "$result" >/dev/null || { echo "Review required: $report"; exit 1; }
  echo "$hash  $report" >> downloads/VirusTotal.txt
  sleep 17
done
