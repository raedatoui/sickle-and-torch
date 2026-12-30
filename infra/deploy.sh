#!/usr/bin/env bash
# Deploys this checkout. Lint, types and unit tests must pass first. The project is in .firebaserc.
set -euo pipefail
cd "$(dirname "$0")/.."

usage='Usage: infra/deploy.sh web | mailing'

# These are not in Git, so a fresh checkout does not have them.
need() {
    if [ ! -e "$1" ]; then
        echo "Missing $1 ($2). Nothing was deployed." >&2
        exit 1
    fi
}

case "${1:-}" in
web)
    pnpm verify
    need apps/web/public/favicon.png 'the images of the site'
    need apps/web/src/app/fonts/Cambria.woff2 'the fonts of the site'
    need apps/web/src/app/fonts/OldNewspaperTypes.woff2 'the fonts of the site'
    need apps/web/.env.local 'the Firebase and reCAPTCHA settings of the form'
    pnpm build:web
    pnpm exec firebase deploy --only hosting
    ;;
mailing)
    pnpm verify
    need apps/mailing/.env 'the Mailgun key of the function'
    pnpm exec firebase deploy --only functions:sickle-mailing
    ;;
*)
    echo "$usage" >&2
    exit 1
    ;;
esac
