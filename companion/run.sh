#!/usr/bin/with-contenv bashio
# Companion add-on: keeps your NetDaemon automations in /config/<folder> in sync with GitHub
# and restarts NetDaemon when they change (NetDaemon compiles them at start-up).

REPOSITORY=$(bashio::config 'repository')
BRANCH=$(bashio::config 'branch')
FOLDER=$(bashio::config 'folder')
CHECK_EVERY_HOURS=$(bashio::config 'check_every_hours')
RESTART_NETDAEMON=$(bashio::config 'restart_netdaemon')

TARGET="/homeassistant/${FOLDER}"          # this add-on's view of HA's /config
NETDAEMON_FOLDER="/config/${FOLDER}/netdaemon" # the same folder, as NetDaemon sees it

git config --global --add safe.directory '*'

find_netdaemon() {
    if bashio::config.has_value 'netdaemon_addon'; then
        bashio::config 'netdaemon_addon'
        return
    fi
    local slug
    for slug in $(bashio::addons); do
        case "${slug}" in
            *netdaemon6) echo "${slug}"; return ;;
        esac
    done
}

check_netdaemon_settings() {
    local slug="$1" options folder assembly
    options=$(bashio::addon.options "${slug}" 2>/dev/null) || return 0
    folder=$(jq -r '.app_config_folder // empty' <<< "${options}")
    assembly=$(jq -r '.app_assembly // empty' <<< "${options}")
    if [[ "${folder}" != "${NETDAEMON_FOLDER}" ]]; then
        bashio::log.warning "NetDaemon's app_config_folder is '${folder}'. Set it to '${NETDAEMON_FOLDER}' on its Configuration tab."
    fi
    if [[ -n "${assembly}" ]]; then
        bashio::log.warning "NetDaemon's app_assembly is '${assembly}'. Clear it so NetDaemon compiles the source files."
    fi
}

# Sets CHANGED=true when the folder now holds a different commit than before.
sync_repository() {
    CHANGED=false
    if [[ ! -d "${TARGET}/.git" ]]; then
        if [[ -e "${TARGET}" ]] && [[ -n "$(ls -A "${TARGET}")" ]]; then
            bashio::log.error "${TARGET} exists but is not managed by Companion. Remove or rename it, or choose another folder."
            return 1
        fi
        bashio::log.info "Downloading ${REPOSITORY} (${BRANCH}) into /config/${FOLDER} ..."
        git clone --quiet --depth 1 --branch "${BRANCH}" "${REPOSITORY}" "${TARGET}" || return 1
        CHANGED=true
        return 0
    fi

    git -C "${TARGET}" remote set-url origin "${REPOSITORY}"
    if [[ -n "$(git -C "${TARGET}" status --porcelain)" ]]; then
        bashio::log.error "Files in /config/${FOLDER} were edited on this machine, so they are not updated:"
        git -C "${TARGET}" status --short | while read -r line; do bashio::log.error "  ${line}"; done
        bashio::log.error "Make changes on GitHub instead. To discard the local edits, delete the folder and restart Companion."
        return 1
    fi

    local before after
    before=$(git -C "${TARGET}" rev-parse HEAD)
    git -C "${TARGET}" fetch --quiet --depth 1 origin "${BRANCH}" || return 1
    git -C "${TARGET}" reset --quiet --hard FETCH_HEAD || return 1
    after=$(git -C "${TARGET}" rev-parse HEAD)
    [[ "${before}" != "${after}" ]] && CHANGED=true
    return 0
}

update() {
    local slug
    if ! sync_repository; then
        bashio::log.warning "Update failed; NetDaemon keeps running the previous version."
        return
    fi
    bashio::log.info "Automations at: $(git -C "${TARGET}" log -1 --format='%h %s (%cr)')"

    slug=$(find_netdaemon)
    if [[ -z "${slug}" ]]; then
        bashio::log.warning "NetDaemon V6 add-on not found. Install it from https://github.com/net-daemon/homeassistant-addon"
        return
    fi
    check_netdaemon_settings "${slug}"

    if [[ "${CHANGED}" != "true" ]]; then
        bashio::log.info "No new version."
        return
    fi
    if ! bashio::var.true "${RESTART_NETDAEMON}"; then
        bashio::log.info "New version downloaded. Restart NetDaemon to load it."
        return
    fi
    if [[ "$(bashio::addon.state "${slug}")" != "started" ]]; then
        bashio::log.info "New version downloaded. NetDaemon is stopped; it loads the new version when you start it."
        return
    fi
    bashio::log.info "New version downloaded; restarting NetDaemon (${slug}) to load it."
    bashio::addon.restart "${slug}" || bashio::log.warning "Could not restart NetDaemon; restart it yourself to load the new version."
}

update
if (( CHECK_EVERY_HOURS == 0 )); then
    bashio::log.info "Automatic checks are off. Restart Companion to check for a new version."
    exec sleep infinity
fi
while true; do
    sleep $(( CHECK_EVERY_HOURS * 3600 ))
    update
done
