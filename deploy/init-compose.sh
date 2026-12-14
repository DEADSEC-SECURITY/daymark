#!/usr/bin/env bash
# Generate private configuration once for a fresh installation.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
set -C
for file in .env backend/.env; do
  if [[ -e "$file" || -L "$file" ]]; then
    echo "Keeping existing $file. Configure the installation manually." >&2
    exit 1
  fi
done

database=$(openssl rand -hex 24)
session=$(openssl rand -hex 32)
encryption=$(openssl rand 32 | openssl base64 -A | tr '+/' '-_')
version=$(git describe --tags --exact-match --match 'v[0-9]*' HEAD 2>/dev/null || true)
if [[ ! "$version" =~ ^v[0-9][a-zA-Z0-9_.-]*$ ]]; then
  version=$(sed -n 's/^DAYMARK_VERSION=//p' .env.compose.example)
fi
sed -f - .env.compose.example > .env <<SED
s/^DAYMARK_POSTGRES_PASSWORD=.*/DAYMARK_POSTGRES_PASSWORD=$database/
s/^DAYMARK_VERSION=.*/DAYMARK_VERSION=$version/
SED
sed -f - .env.example > backend/.env <<SED
s/replace-with-db-password/$database/
s/^DAYMARK_SESSION_SECRET=.*/DAYMARK_SESSION_SECRET=$session/
s/^DAYMARK_ENCRYPTION_KEY=.*/DAYMARK_ENCRYPTION_KEY=$encryption/
SED
echo "Prepared .env and backend/.env for Daymark $version. Back up both files privately."
