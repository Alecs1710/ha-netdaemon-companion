#!/usr/bin/with-contenv bashio
# Companion add-on: the web UI (app/server.py) does everything: it copies the C# runtime into
# NetDaemon's app folder, generates your automations, restarts NetDaemon when needed and serves the UI.

# bashio turns on "exit on any error"; the server handles its own errors.
set +o errexit +o pipefail

export COMPANION_RESTART_NETDAEMON="$(bashio::config 'restart_netdaemon')"
if bashio::config.has_value 'netdaemon_addon'; then
    export COMPANION_NETDAEMON_ADDON="$(bashio::config 'netdaemon_addon')"
fi

bashio::log.info "Starting Companion ${COMPANION_VERSION:-}"
while true; do
    python3 /app/server.py
    bashio::log.warning "Companion stopped unexpectedly (exit code $?); starting it again in 5 seconds."
    sleep 5
done
