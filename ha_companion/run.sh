#!/command/with-contenv /usr/bin/bashio
# Start script for the HA Companion add-on. Replaces the NetDaemon add-on's own run script.

APP_DIR="/app"
CONFIG="${APP_DIR}/apps/Charging/ChargingConfig.yaml"

if ! bashio::fs.file_exists "/data/options.json"; then
    bashio::exit.nok "This container only runs as a Home Assistant add-on."
fi

# Optional user override: /config is this add-on's own folder (Samba share "addon_configs").
if bashio::fs.file_exists "/config/ChargingConfig.yaml"; then
    bashio::log.info "Using /config/ChargingConfig.yaml instead of the built-in configuration"
    cp "/config/ChargingConfig.yaml" "${CONFIG}"
fi

# The "Dry run" toggle in the add-on UI always wins over the YAML file.
DRY_RUN=$(bashio::config 'dry_run' 'true')
if ! grep -qE '^[[:space:]]*dryRun:' "${CONFIG}"; then
    bashio::exit.nok "ChargingConfig.yaml has no 'dryRun:' line; refusing to start."
fi
sed -i -E "s/^([[:space:]]*dryRun:).*/\1 ${DRY_RUN}/" "${CONFIG}"
if [[ "${DRY_RUN}" == "true" ]]; then
    bashio::log.info "Dry run is ON: plugs will not be switched."
else
    bashio::log.warning "Dry run is OFF: the engine will switch plugs."
fi

export \
    HomeAssistant__Host="supervisor" \
    HomeAssistant__WebsocketPath="core/websocket" \
    HomeAssistant__Port=80 \
    HomeAssistant__Ssl=false \
    HomeAssistant__Token="${SUPERVISOR_TOKEN}" \
    Logging__LogLevel__Default="$(bashio::config 'log_level' 'information')" \
    NetDaemon__ApplicationConfigurationFolder="${APP_DIR}/apps"

cd "${APP_DIR}" || bashio::exit.nok "${APP_DIR} does not exist"
bashio::log.info "Starting HA Companion ..."
exec dotnet HaCompanion.dll
