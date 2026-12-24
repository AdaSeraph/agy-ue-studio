#!/usr/bin/env bash
set -euo pipefail

CHANNEL="${1:-stable}"
REF="${2:-}"
INSTALL_DIR="${AGY_PLUGIN_DIR:-$HOME/.gemini/config/plugins/agy-ue-studio}"
REPO="AdaSeraph/agy-ue-studio"

if [ -n "$REF" ]; then
  FEED_URL="https://github.com/$REPO/releases/download/$REF/update-feed.json"
elif [ "$CHANNEL" = "canary" ]; then
  FEED_URL="https://raw.githubusercontent.com/$REPO/update-feed/update-feed.json"
else
  FEED_URL="https://github.com/$REPO/releases/latest/download/update-feed.json"
fi

echo "[agy-ue-studio] Fetching feed: $FEED_URL"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

curl -fsSL "$FEED_URL" -o "$TMP_DIR/update-feed.json"
TAR_URL="$(node -e "console.log(JSON.parse(require('fs').readFileSync('$TMP_DIR/update-feed.json','utf8')).tarballUrl)")"
EXPECTED_SHA="$(node -e "console.log(JSON.parse(require('fs').readFileSync('$TMP_DIR/update-feed.json','utf8')).sha256.tarball || '')")"
VERSION="$(node -e "console.log(JSON.parse(require('fs').readFileSync('$TMP_DIR/update-feed.json','utf8')).version)")"

echo "[agy-ue-studio] Downloading $TAR_URL"
curl -fsSL "$TAR_URL" -o "$TMP_DIR/agy-ue-studio.tar.gz"

if [ -n "$EXPECTED_SHA" ]; then
  ACTUAL_SHA="$(node -e "const c=require('crypto'),f=require('fs');console.log(c.createHash('sha256').update(f.readFileSync('$TMP_DIR/agy-ue-studio.tar.gz')).digest('hex'))")"
  if [ "$ACTUAL_SHA" != "$EXPECTED_SHA" ]; then
    echo "SHA-256 mismatch! expected=$EXPECTED_SHA actual=$ACTUAL_SHA" >&2
    exit 1
  fi
  echo "[agy-ue-studio] SHA-256 verified."
fi

tar -xzf "$TMP_DIR/agy-ue-studio.tar.gz" -C "$TMP_DIR"
mkdir -p "$(dirname "$INSTALL_DIR")"
rm -rf "$INSTALL_DIR"
mv "$TMP_DIR/agy-ue-studio" "$INSTALL_DIR"

node "$INSTALL_DIR/cli/agy-ue-studio.mjs" doctor --strict
echo "[agy-ue-studio] Installed v$VERSION to $INSTALL_DIR"
