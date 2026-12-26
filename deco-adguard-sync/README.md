# Homeassistant Apps by me (actually Claude, but with my ideas)

# Deco → AdGuard Sync — Home Assistant Add-on

Automatically syncs connected devices from your **TP-Link Deco XE75 Pro** into **AdGuard Home** as persistent clients, using both devices' local APIs.

## How it works

1. Connects to the Deco and fetches all currently connected devices
2. Filters out infrastructure devices by minimum IP (configurable)
3. Compares against existing AdGuard Home clients — **Deco data takes precedence**:
   - If a device's fixed (non-randomized) MAC matches an existing AdGuard client, that client is updated: name and IP are synced, the old IP is removed.
   - Otherwise, if the device's name matches an existing client, its IP is updated (old IP removed). This is the primary match for phones, since iOS/Android randomize their MAC per network.
   - Devices with a generic/default hostname — `wlan0`, `lwip0`, `dot`, AdGuard's own `none-N` placeholders, or any name Deco reports for more than one device in the same run — are never matched or renamed by that name, since it isn't a reliable identity (it previously caused unrelated devices to get merged into one corrupted client). If such a device has its own fixed MAC it's still created, just under a disambiguated name (e.g. `H110-79f4`); only devices with both an ambiguous name and no usable MAC are skipped entirely.
   - If nothing matches, a new client is created — unless the device only has a randomized MAC, in which case it's skipped to avoid cluttering AdGuard with throwaway entries (configurable).
   - Whenever a device's IP is (re)assigned to a client, if another AdGuard client still holds that IP it's released from it first (and that other client is deleted if it had no other id) — this is what actually prevents duplicate-IP conflicts as DHCP leases churn.
4. **Any** AdGuard client whose IP/CIDR falls inside `network_cidr` — not just the ones this add-on created — that stops appearing on the Deco for more than `stale_days` is removed from AdGuard. Clients outside that network, or identified only by MAC/ClientID (no way to place them on a network), are never touched.
5. All new/updated clients keep global settings and global blocked services enabled
6. Every device listed in `parental_exempt` (by name or MAC) has Parental Control turned off on that client — ad-blocking and safe browsing stay on. Re-applied every sync, so it keeps working across IP/name changes as long as the device is still identifiable.
7. Every device listed in `unfiltered_devices` gets **everything** turned off (parental, filtering, safe browsing) — meant for IoT/media devices that break when their telemetry or API domains get blocked. Same matching and re-apply behavior as `parental_exempt`.

The sync runs once on startup, then automatically every `sync_interval_minutes` (default 30).

## Installation

1. In Home Assistant go to **Settings → Add-ons → Add-on Store**
2. Click the **⋮** menu (top right) → **Repositories**
3. Add: `https://github.com/sebabordon/deco-to-adguard`
4. Click **Add** → **Close**
5. Find **"Deco → AdGuard Sync"** in the store and install it
6. Go to the **Configuration** tab and fill in your credentials
7. Click **Start**

## Configuration

| Option | Description | Example |
|---|---|---|
| `deco_host` | URL of your main Deco node | `https://10.0.2.1` |
| `deco_pass` | Deco local admin password | set in Deco app → More → Local Management |
| `agh_host` | AdGuard Home URL with port | `https://10.0.2.232:3002` |
| `agh_user` | AdGuard Home username | `admin` |
| `agh_pass` | AdGuard Home password | — |
| `pihole_enabled` | Sync to Pi-hole (also needs `pihole_host`) | `true` |
| `pihole_host` | Pi-hole v6 hostname, IP or URL; empty disables Pi-hole sync. Pi-hole add-on on the same Home Assistant: `http://127.0.0.1:31415` | `10.0.2.5` or `http://10.0.2.5:8080` |
| `pihole_pass` | Pi-hole web/API password; empty with `127.0.0.1:31415` | — |
| `pihole_exempt_group` | Pi-hole group for `parental_exempt` devices (no parental lists) | `Adultos` |
| `pihole_unfiltered_group` | Pi-hole group (no lists) for `unfiltered_devices` | `Unfiltered` |
| `pihole_local_dns` | Write each device to Pi-hole `dns.hosts` (names + reverse DNS) | `true` |
| `pihole_dns_suffix` | Domain suffix for those records | empty |
| `adguard_enabled` | Sync to AdGuard Home (turn off for Pi-hole only) | `true` |
| `uptime_kuma_enabled` | Create Uptime Kuma ping monitors (also needs `uptime_kuma_url`) | `false` |
| `uptime_kuma_url` | Uptime Kuma URL | `http://10.0.2.232:3001` |
| `uptime_kuma_user` / `uptime_kuma_pass` | Uptime Kuma login (API keys can't manage monitors; 2FA must be off) | — |
| `uptime_kuma_group` | Group monitor the device monitors go into (created if missing); empty = top level | `Red local` |
| `uptime_kuma_interval` | Seconds between pings per monitor | `300` (5 min) |
| `uptime_kuma_retries` | Retries (every 60 s) before a device is marked DOWN | `3` |
| `uptime_kuma_pause_offline` | Pause monitors of devices not connected to the Deco, resume them when they're back | `true` |
| `uptime_kuma_categories` | Subgroups inside `uptime_kuma_group`, one per entry as `Group: keyword, keyword`; a device goes to the group whose longest keyword appears in its name (keywords of ≤3 letters must be a whole word) | `Home automation: blink, amazon, hue, …` |
| `uptime_kuma_default_category` | Subgroup for devices matching no category; empty = main group | `Other` |
| `include_deco_nodes` | Also sync the Deco mesh units (not part of the client list; `min_ip_suffix` doesn't apply and their monitors are never paused) | `true` |
| `uptime_kuma_node_category` | Subgroup for the Deco units | `Network` |
| `uptime_kuma_exclude` | Devices that get no monitor (phones, laptops), one name or MAC per entry | `iPhone Titular`, `aa:bb:cc:dd:ee:ff` |
| `min_ip_suffix` | Minimum last IP octet to export | `100` → exports from x.x.x.100 upward |
| `run_on_start` | Run a sync immediately on startup | `true` |
| `sync_interval_minutes` | Minutes between syncs (5-1440) | `30` |
| `stale_days` | Days a client can go unseen before it's removed from AdGuard | `7`, `0` disables cleanup |
| `exclude_random_mac` | Skip creating new AdGuard clients for devices with a randomized MAC | `true` |
| `network_cidr` | Network this sync manages; stale cleanup only ever touches clients inside it | `10.0.2.0/23` |
| `parental_exempt` | Devices with Parental Control forced off (ad-block/safe browsing stay on), one name or MAC per entry | `TabletSala`, `Apple TV Living`, `aa:bb:cc:dd:ee:ff` |
| `unfiltered_devices` | Devices with every AdGuard block forced off (parental + filtering + safe browsing), one name or MAC per entry | `Echo Dot Cocina`, `Sonoff Bomba`, `aa:bb:cc:dd:ee:ff` |

### About `min_ip_suffix`

This filters out infrastructure devices (router, APs, switches, servers) which typically have low IPs like `.1`, `.2`, `.10`, etc.

For example, with `min_ip_suffix: 100`, only devices with IPs ending in `.100` or higher will be exported to AdGuard Home.

## Pi-hole sync

When `pihole_host` is set, devices are also pushed to Pi-hole **v6** (REST API) as clients: identifier = fixed MAC (or IP if none), name stored in the client comment, default group. Changed IP/MAC/name are updated; clients the add-on created and haven't seen for `stale_days` are deleted (clients it didn't create are never touched). Randomized-MAC devices aren't created, same as AdGuard. **Groups:** every device lives in exactly one group. Default = everyone else (put your parental/adult lists here); `parental_exempt` devices go ONLY to `pihole_exempt_group` (default `Adultos`: attach normal ad lists, not the adult ones); `unfiltered_devices` go ONLY to `pihole_unfiltered_group` (default `Unfiltered`: no lists). Missing groups are created automatically and re-applied every sync.

## Uptime Kuma sync

When `uptime_kuma_enabled` is on and `uptime_kuma_url` is set, every synced device gets a **ping** monitor in Uptime Kuma (1.23 or 2.x), inside the `uptime_kuma_group` group. Uptime Kuma has no REST API for monitors, so the add-on logs in over Socket.IO like the web UI does. Monitors it owns are tagged in their description as `deco-adguard-sync:<MAC>`; renamed or re-IP'd devices update their monitor, and monitors of devices unseen for `stale_days` are deleted. Monitors you created by hand are never modified, and a device whose IP already has a manual monitor is skipped. Randomized-MAC devices and anything in `uptime_kuma_exclude` get no monitor. With `uptime_kuma_pause_offline` (default on), a device that isn't connected to the Deco at sync time gets its monitor paused instead of showing DOWN, and resumed when it reconnects; the lag either way is at most `sync_interval_minutes`. Monitors you paused by hand stay paused. With `uptime_kuma_categories`, monitors are split into subgroups by keywords in the device name (`MacBook Air` → Computers, `Airport Time Capsule` → Network, since the longest matching keyword wins); changing the categories moves existing monitors on the next sync, and subgroups the add-on created that end up empty and out of the config are deleted. Notifications are not attached automatically: set a default notification in Uptime Kuma, or add one to the group.

## Notes

- **`parental_exempt` / `unfiltered_devices` matching**: each entry must match either the device's fixed MAC, or the exact name the client ends up with in AdGuard after sync (for devices with an ambiguous/generic Deco hostname, that's the disambiguated name, e.g. `H110-79f4` — check the AdGuard client list once if unsure). Matching by MAC is more robust since it doesn't depend on naming. Both options set `filtering_enabled`/`safebrowsing_enabled` explicitly (`true` for `parental_exempt`, `false` for `unfiltered_devices`) and don't follow later changes to AdGuard's global toggles. If the same device is in both lists, `unfiltered_devices` wins (it's applied second).
- **Stale cleanup is aggressive within `network_cidr`**: any AdGuard client in that range not reported by the Deco for `stale_days` gets deleted, including ones you created manually in the AdGuard UI. If you keep static AdGuard clients for devices the Deco doesn't see (e.g. a device connected to a different AP, or identified only by a CIDR you assigned), either give them an IP outside `network_cidr` or lower `stale_days`/set it to `0`.
- The first time a client is seen missing, its "last seen" is just recorded (not deleted yet) — real deletions only happen after `stale_days` of confirmed absence, so upgrading to this version doesn't wipe anything on the first run.
- SSL certificate verification is disabled for both the Deco and AdGuard Home connections, since both typically use self-signed certificates on local networks
- "Last seen" state for the stale cleanup is stored in `/data/deco_adguard_state.json`, which persists across add-on restarts/updates
- A device is considered to have a "randomized MAC" when the locally-administered bit of its first octet is set — the standard signal for iOS/Android per-network privacy MACs
- To force an immediate sync without waiting for the next run, simply restart the add-on

## Requirements

- TP-Link Deco XE75 Pro (or compatible Deco model)
- AdGuard Home with API access enabled
- Local Management enabled on the Deco app (More → Local Management)
