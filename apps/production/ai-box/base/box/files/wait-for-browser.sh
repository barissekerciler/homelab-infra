#!/usr/bin/env bash
# Sessions get the browser's tools only if it answers when they start.
for _ in $(seq 1 24); do
  curl -s -o /dev/null -m 3 "http://$BROWSER_HOST/mcp" && break
  sleep 5
done
