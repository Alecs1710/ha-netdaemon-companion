#!/usr/bin/with-contenv bashio
# Companion add-on: keeps your NetDaemon automations in /config/<folder> in sync with GitHub,
# restarts NetDaemon when they change (NetDaemon compiles them at start-up), and serves the web UI.

# bashio turns on "exit on any error". This script checks every step itself and must keep running
# (it also serves the web UI), so an unexpected failure is logged instead of stopping the add-on.
set +o errexit +o pipefail

REPOSITORY=$(bashio::config 'repository')
VERSION=$(bashio::config 'version')
FOLDER=$(bashio::config 'folder')
CHECK_EVERY_HOURS=$(bashio::config 'check_every_hours')
RESTART_NETDAEMON=$(bashio::config 'restart_netdaemon')

TARGET="/homeassistant/${FOLDER}"          # this add-on's view of HA's /config
NETDAEMON_FOLDER="/config/${FOLDER}/netdaemon" # the same folder, as NetDaemon sees it
STATUS_FILE="/data/status.json"                # read by the web UI
UPDATE_REQUEST="/data/update-now"              # created by the web UI's "Update now" button

git config --global --add safe.directory '*'
git config --global advice.detachedHead false

WARNINGS=()
warn() {
    bashio::log.warning "$1"
    WARNINGS+=("$1")
}

# The newest release tag, written either way (0.2.0 or v0.2.0), compared as versions so 0.10.0
# beats 0.9.0. Prints nothing when there is no release yet.
latest_release() {
    git ls-remote --tags --refs "${REPOSITORY}" 2>/dev/null \
        | sed 's#.*refs/tags/##' \
        | grep -E '^v?[0-9]+\.[0-9]+\.[0-9]+$' \
        | awk '{ n = $0; sub(/^v/, "", n); print n, $0 }' \
        | sort -V -k 1,1 | tail -n 1 | cut -d ' ' -f 2 || true
}

# The git ref to install: the newest release for "latest", otherwise the tag or branch named in the
# "version" option (e.g. v0.2.0 to roll back, or main for unreleased work).
resolve_ref() {
    if [[ "${VERSION}" != "latest" ]]; then
        echo "${VERSION}"
    else
        echo "${LATEST}"
    fi
}

find_netdaemon() {
    if bashio::config.has_value 'netdaemon_addon'; then
        bashio::config 'netdaemon_addon'
        return
    fi
    local slug
    for slug in $(bashio::apps); do
        case "${slug}" in
            *netdaemon6) echo "${slug}"; return ;;
        esac
    done
}

check_netdaemon_settings() {
    local slug="$1" options folder assembly
    options=$(bashio::app.options "${slug}" 2>/dev/null) || return 0
    folder=$(jq -r '.app_config_folder // empty' <<< "${options}")
    assembly=$(jq -r '.app_assembly // empty' <<< "${options}")
    if [[ "${folder}" != "${NETDAEMON_FOLDER}" ]]; then
        warn "NetDaemon's app_config_folder is '${folder}'. Set it to '${NETDAEMON_FOLDER}' on its Configuration tab."
    fi
    if [[ -n "${assembly}" ]]; then
        warn "NetDaemon's app_assembly is '${assembly}'. Clear it so NetDaemon compiles the source files."
    fi
}

# Sets CHANGED=true when the folder now holds a different commit than before.
sync_repository() {
    CHANGED=false
    local ref
    ref=$(resolve_ref)
    if [[ -z "${ref}" ]]; then
        warn "No release found in ${REPOSITORY}. Publish one on GitHub, or set version to a branch such as main."
        return 1
    fi

    if [[ ! -d "${TARGET}/.git" ]]; then
        if [[ -e "${TARGET}" ]] && [[ -n "$(ls -A "${TARGET}")" ]]; then
            warn "${TARGET} exists but is not managed by Companion. Remove or rename it, or choose another folder."
            return 1
        fi
        bashio::log.info "Downloading ${REPOSITORY} (${ref}) into /config/${FOLDER} ..."
        git clone --quiet --depth 1 --branch "${ref}" "${REPOSITORY}" "${TARGET}" || { warn "Download of ${ref} failed."; return 1; }
        CHANGED=true
        INSTALLED="${ref}"
        return 0
    fi

    git -C "${TARGET}" remote set-url origin "${REPOSITORY}"
    if [[ -n "$(git -C "${TARGET}" status --porcelain)" ]]; then
        warn "Files in /config/${FOLDER} were edited on this machine, so they are not updated: $(git -C "${TARGET}" status --porcelain | cut -c4- | tr '\n' ' ')- make changes on GitHub instead, or delete the folder and restart Companion to discard them."
        return 1
    fi

    local before after
    before=$(git -C "${TARGET}" rev-parse HEAD)
    git -C "${TARGET}" fetch --quiet --depth 1 origin "${ref}" || { warn "Download of ${ref} failed."; return 1; }
    git -C "${TARGET}" reset --quiet --hard FETCH_HEAD || return 1
    after=$(git -C "${TARGET}" rev-parse HEAD)
    [[ "${before}" != "${after}" ]] && CHANGED=true
    INSTALLED="${ref}"
    return 0
}

write_status() {
    local result="$1" commit="" message="" committed=""
    if [[ -d "${TARGET}/.git" ]]; then
        commit=$(git -C "${TARGET}" rev-parse --short HEAD 2>/dev/null)
        message=$(git -C "${TARGET}" log -1 --format='%s' 2>/dev/null)
        committed=$(git -C "${TARGET}" log -1 --format='%cI' 2>/dev/null)
    fi
    jq -n \
        --arg result "${result}" \
        --arg checked "$(date -Iseconds)" \
        --arg repository "${REPOSITORY}" \
        --arg wanted "${VERSION}" \
        --arg installed "${INSTALLED:-}" \
        --arg latest "${LATEST:-}" \
        --arg commit "${commit}" \
        --arg message "${message}" \
        --arg committed "${committed}" \
        --arg folder "/config/${FOLDER}" \
        --arg netdaemon "${NETDAEMON_SLUG:-}" \
        --argjson every "${CHECK_EVERY_HOURS}" \
        '{result: $result, checked: $checked, repository: $repository, wanted: $wanted,
          installed: $installed, latest: $latest, commit: $commit, message: $message,
          committed: $committed, folder: $folder, netdaemon: $netdaemon,
          checkEveryHours: $every, warnings: $ARGS.positional}' \
        --args "${WARNINGS[@]}" > "${STATUS_FILE}.tmp" && mv "${STATUS_FILE}.tmp" "${STATUS_FILE}"
}

update() {
    WARNINGS=()
    LATEST=$(latest_release)
    NETDAEMON_SLUG=$(find_netdaemon)

    if ! sync_repository; then
        bashio::log.warning "Update failed; NetDaemon keeps running the previous version."
        write_status "failed"
        return
    fi
    bashio::log.info "Automations at ${INSTALLED}: $(git -C "${TARGET}" log -1 --format='%h %s (%cr)')"

    if [[ -z "${NETDAEMON_SLUG}" ]]; then
        warn "NetDaemon V6 add-on not found. Install it from https://github.com/net-daemon/homeassistant-addon"
        write_status "ok"
        return
    fi
    check_netdaemon_settings "${NETDAEMON_SLUG}"

    if [[ "${CHANGED}" != "true" ]]; then
        bashio::log.info "No new version."
    elif ! bashio::var.true "${RESTART_NETDAEMON}"; then
        bashio::log.info "New version downloaded. Restart NetDaemon to load it."
    elif [[ "$(bashio::app.state "${NETDAEMON_SLUG}")" != "started" ]]; then
        bashio::log.info "New version downloaded. NetDaemon is stopped; it loads the new version when you start it."
    else
        bashio::log.info "New version downloaded; restarting NetDaemon (${NETDAEMON_SLUG}) to load it."
        bashio::app.restart "${NETDAEMON_SLUG}" || warn "Could not restart NetDaemon; restart it yourself to load the new version."
    fi
    write_status "ok"
}

start_web() {
    python3 /app/server.py &
    WEB_PID=$!
}

start_web
update

# Wait for the next scheduled check or the web UI's "Update now", keeping the web UI alive.
last=$(date +%s)
while true; do
    sleep 10
    if ! kill -0 "${WEB_PID}" 2>/dev/null; then
        bashio::log.warning "Web UI stopped; restarting it."
        start_web
    fi
    now=$(date +%s)
    if [[ -f "${UPDATE_REQUEST}" ]]; then
        rm -f "${UPDATE_REQUEST}"
        bashio::log.info "Update requested from the web UI."
        update
        last=${now}
    elif (( CHECK_EVERY_HOURS > 0 && now - last >= CHECK_EVERY_HOURS * 3600 )); then
        update
        last=${now}
    fi
done
