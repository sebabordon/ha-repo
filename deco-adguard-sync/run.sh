#!/usr/bin/with-contenv bashio

DECO_HOST=$(bashio::config 'deco_host')
DECO_PASS=$(bashio::config 'deco_pass')
AGH_HOST=$(bashio::config 'agh_host')
AGH_USER=$(bashio::config 'agh_user')
AGH_PASS=$(bashio::config 'agh_pass')
MIN_IP=$(bashio::config 'min_ip_suffix')
RUN_ON_START=$(bashio::config 'run_on_start')
SYNC_MINUTES=$(bashio::config 'sync_interval_minutes')
if [ -z "$SYNC_MINUTES" ] || [ "$SYNC_MINUTES" = "null" ]; then SYNC_MINUTES=30; fi
STALE_DAYS=$(bashio::config 'stale_days')
EXCLUDE_RANDOM_MAC=$(bashio::config 'exclude_random_mac')
NETWORK_CIDR=$(bashio::config 'network_cidr')
PIHOLE_ENABLED=$(bashio::config 'pihole_enabled')
PIHOLE_HOST=$(bashio::config 'pihole_host')
PIHOLE_PASS=$(bashio::config 'pihole_pass')
PIHOLE_EXEMPT_GROUP=$(bashio::config 'pihole_exempt_group')
PIHOLE_UNFILTERED_GROUP=$(bashio::config 'pihole_unfiltered_group')
PIHOLE_LOCAL_DNS=$(bashio::config 'pihole_local_dns')
PIHOLE_DNS_SUFFIX=$(bashio::config 'pihole_dns_suffix')
ADGUARD_ENABLED=$(bashio::config 'adguard_enabled')
KUMA_ENABLED=$(bashio::config 'uptime_kuma_enabled')
KUMA_URL=$(bashio::config 'uptime_kuma_url')
KUMA_USER=$(bashio::config 'uptime_kuma_user')
KUMA_PASS=$(bashio::config 'uptime_kuma_pass')
KUMA_GROUP=$(bashio::config 'uptime_kuma_group')
KUMA_INTERVAL=$(bashio::config 'uptime_kuma_interval')
KUMA_RETRIES=$(bashio::config 'uptime_kuma_retries')
KUMA_PAUSE_OFFLINE=$(bashio::config 'uptime_kuma_pause_offline')
KUMA_EXCLUDE_JSON=$(jq -c '.uptime_kuma_exclude // []' /data/options.json)
KUMA_CATEGORIES_JSON=$(jq -c '.uptime_kuma_categories // []' /data/options.json)
KUMA_DEFAULT_CATEGORY=$(bashio::config 'uptime_kuma_default_category')
KUMA_NODE_CATEGORY=$(bashio::config 'uptime_kuma_node_category')
INCLUDE_DECO_NODES=$(bashio::config 'include_deco_nodes')
# bashio::config imprime los valores de una lista uno por linea (no JSON), asi
# que para pasarle un array real al script leemos /data/options.json directo.
PARENTAL_EXEMPT_JSON=$(jq -c '.parental_exempt // []' /data/options.json)
UNFILTERED_JSON=$(jq -c '.unfiltered_devices // []' /data/options.json)

run_sync() {
    bashio::log.info "Iniciando sincronizacion Deco -> AdGuard Home..."
    EXTRA_ARGS=()
    if ! bashio::var.true "$EXCLUDE_RANDOM_MAC"; then
        EXTRA_ARGS+=(--no-exclude-random-mac)
    fi
    [ "$INCLUDE_DECO_NODES" = "false" ] && EXTRA_ARGS+=(--no-deco-nodes)
    if [ "$PIHOLE_ENABLED" != "false" ] && [ -n "$PIHOLE_HOST" ] && [ "$PIHOLE_HOST" != "null" ]; then
        EXTRA_ARGS+=(--pihole-host "$PIHOLE_HOST" "--pihole-pass=$PIHOLE_PASS")
        [ -n "$PIHOLE_EXEMPT_GROUP" ] && [ "$PIHOLE_EXEMPT_GROUP" != "null" ] && EXTRA_ARGS+=(--pihole-exempt-group "$PIHOLE_EXEMPT_GROUP")
        if bashio::var.true "$PIHOLE_LOCAL_DNS"; then
            EXTRA_ARGS+=(--pihole-local-dns)
            [ "$PIHOLE_DNS_SUFFIX" != "null" ] && EXTRA_ARGS+=("--pihole-dns-suffix=$PIHOLE_DNS_SUFFIX")
        fi
        [ -n "$PIHOLE_UNFILTERED_GROUP" ] && [ "$PIHOLE_UNFILTERED_GROUP" != "null" ] && EXTRA_ARGS+=(--pihole-unfiltered-group "$PIHOLE_UNFILTERED_GROUP")
    fi
    if bashio::var.true "$KUMA_ENABLED" && [ -n "$KUMA_URL" ] && [ "$KUMA_URL" != "null" ]; then
        EXTRA_ARGS+=(--kuma-url "$KUMA_URL" "--kuma-user=$KUMA_USER" "--kuma-pass=$KUMA_PASS" \
                     "--kuma-exclude-json=$KUMA_EXCLUDE_JSON" "--kuma-categories-json=$KUMA_CATEGORIES_JSON")
        [ "$KUMA_DEFAULT_CATEGORY" != "null" ] && EXTRA_ARGS+=("--kuma-default-category=$KUMA_DEFAULT_CATEGORY")
        [ "$KUMA_NODE_CATEGORY" != "null" ] && EXTRA_ARGS+=("--kuma-node-category=$KUMA_NODE_CATEGORY")
        [ "$KUMA_GROUP" != "null" ] && EXTRA_ARGS+=("--kuma-group=$KUMA_GROUP")
        [ -n "$KUMA_INTERVAL" ] && [ "$KUMA_INTERVAL" != "null" ] && EXTRA_ARGS+=(--kuma-interval "$KUMA_INTERVAL")
        [ -n "$KUMA_RETRIES" ] && [ "$KUMA_RETRIES" != "null" ] && EXTRA_ARGS+=(--kuma-retries "$KUMA_RETRIES")
        [ "$KUMA_PAUSE_OFFLINE" = "false" ] && EXTRA_ARGS+=(--kuma-no-pause-offline)
    fi
    if [ "$ADGUARD_ENABLED" = "false" ]; then
        EXTRA_ARGS+=(--no-adguard)
    fi
    python3 /app/deco_to_adguard.py \
        --deco-host  "$DECO_HOST" \
        "--deco-pass=$DECO_PASS" \
        --agh-host   "$AGH_HOST" \
        --agh-user   "$AGH_USER" \
        "--agh-pass=$AGH_PASS" \
        --min-ip     "$MIN_IP" \
        --stale-days "$STALE_DAYS" \
        --network    "$NETWORK_CIDR" \
        --parental-exempt-json "$PARENTAL_EXEMPT_JSON" \
        --unfiltered-json "$UNFILTERED_JSON" \
        --state-file /data/deco_adguard_state.json \
        --output     /tmp/clientes_adguard.yaml \
        "${EXTRA_ARGS[@]}"
    bashio::log.info "Sincronizacion completada."
}

# Correr al inicio si está habilitado
if bashio::var.true "$RUN_ON_START"; then
    run_sync
fi

# Loop: correr cada sync_interval_minutes
bashio::log.info "Programando sync cada ${SYNC_MINUTES} minutos..."
while true; do
    sleep $((SYNC_MINUTES * 60))
    run_sync
done
