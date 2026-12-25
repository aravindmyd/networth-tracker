#!/bin/sh
# Container entrypoint: optionally apply database migrations, then exec the command.
set -eu

if [ "${WT_RUN_MIGRATIONS:-false}" = "true" ] || [ "${WT_RUN_MIGRATIONS:-false}" = "1" ]; then
    echo "Applying database migrations..."
    wealth-tracker migrate
fi

exec "$@"
