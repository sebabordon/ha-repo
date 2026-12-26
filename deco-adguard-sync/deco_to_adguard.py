#!/usr/bin/env python3
"""
deco_to_adguard.py
==================
1. Obtiene los dispositivos conectados al TP-Link Deco XE75 Pro
   (filtrando los que tengan IP >= 10.0.2.100)
2. Guarda el resultado en un YAML compatible con AdGuard Home
3. Sincroniza los clientes con AdGuard Home via API:
   - Los dispositivos del Deco tienen precedencia: si un cliente ya
     existe (por MAC fija o por nombre), se actualiza su IP quitando
     la anterior.
   - Los dispositivos nuevos con MAC aleatoria (randomizacion de
     privacidad de iOS/Android) no se crean como clientes nuevos,
     salvo que ya existiera un cliente con ese nombre.
   - Los clientes de AdGuard dentro de la red gestionada (network_cidr)
     que dejan de verse en el Deco por mas de N dias se borran.

Dependencias:
    pip install tplinkrouterc6u pyyaml requests

Uso basico (pide contraseñas interactivamente):
    python deco_to_adguard.py

Con argumentos:
    python deco_to_adguard.py \
        --deco-host  https://10.0.2.1 \
        --deco-pass  'TuContrasena' \
        --agh-host   https://10.0.2.232:3002 \
        --agh-user   admin \
        --agh-pass   'TuContrasena' \
        --output     clientes_adguard.yaml \
        --dry-run
"""

import argparse
import base64
import getpass
import ipaddress
import json
import re
import sys
import threading
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
import yaml

try:
    from tplinkrouterc6u import TPLinkDecoClient
except ImportError:
    print("[ERROR] Falta la libreria tplinkrouterc6u.")
    print("        Instalala con:  pip install tplinkrouterc6u")
    sys.exit(1)

import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

DECO_HOST_DEFAULT  = "https://10.0.2.1"
AGH_HOST_DEFAULT   = "https://10.0.2.232:3002"
AGH_USER_DEFAULT   = "admin"
OUTPUT_DEFAULT     = "clientes_adguard.yaml"
STATE_FILE_DEFAULT = "/data/deco_adguard_state.json"
STALE_DAYS_DEFAULT = 7
MIN_IP_SUFFIX      = 100  # override via --min-ip
NETWORK_DEFAULT    = "10.0.2.0/23"

def normalize_mac(mac: str) -> str:
    digits = re.sub(r"[^0-9a-fA-F]", "", mac)
    if len(digits) != 12:
        raise ValueError(f"MAC invalida: {mac!r}")
    return ":".join(digits[i:i+2].lower() for i in range(0, 12, 2))

def is_locally_administered_mac(mac_norm: str) -> bool:
    """Detecta MACs aleatorias (privacidad de red de iOS/Android):
    el bit 'locally administered' (0x02) del primer octeto esta seteado."""
    first_octet = int(mac_norm.split(":")[0], 16)
    return bool(first_octet & 0x02)

def is_ip_id(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False

_MAC_RE = re.compile(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$")

def is_mac_id(value: str) -> bool:
    return bool(_MAC_RE.match(value.lower()))

_GENERIC_NAMES = {"wlan0", "lwip0", "dot", "eth0", "eth1", "localhost", "unknown"}
_GENERIC_NAME_RE = re.compile(r"^none-\d+$", re.IGNORECASE)

def is_generic_name(raw_name: str, name_counts: dict[str, int]) -> bool:
    """Nombres tecnicos/por defecto (interfaz de red, placeholder de AdGuard) o que
    Deco reporta identicos para mas de un dispositivo en esta misma corrida no son
    identidad confiable: no se usan para matchear ni para crear clientes nuevos."""
    n = raw_name.strip().lower()
    if not n:
        return True
    if n in _GENERIC_NAMES or _GENERIC_NAME_RE.match(n):
        return True
    if name_counts.get(sanitize_name(raw_name), 0) > 1:
        return True
    return False

def client_in_network(client: dict, network: ipaddress.IPv4Network) -> bool:
    """True si alguno de los ids del cliente (IP o CIDR) cae dentro de la red gestionada.
    Clientes identificados solo por MAC o ClientID no se pueden ubicar en una red,
    asi que se consideran fuera (protegidos)."""
    for id_ in client.get("ids", []):
        try:
            if "/" in id_:
                if ipaddress.ip_network(id_, strict=False).overlaps(network):
                    return True
            elif ipaddress.ip_address(id_) in network:
                return True
        except ValueError:
            continue
    return False

def sanitize_name(name: str) -> str:
    name = name.strip()
    return name if name else "Sin nombre"

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

def load_state(path: str) -> dict:
    p = Path(path)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        print(f"[WARN] No se pudo leer el estado ({path}): {exc}. Se empieza de cero.")
        return {}

def parse_json_list(raw: str, flag_name: str) -> list[str]:
    try:
        value = json.loads(raw)
        if not isinstance(value, list):
            raise ValueError("no es una lista")
        return value
    except (json.JSONDecodeError, ValueError) as exc:
        print(f"[WARN] {flag_name} invalido ({exc}), se ignora.")
        return []

def save_state(path: str, state: dict) -> None:
    p = Path(path)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError as exc:
        print(f"[WARN] No se pudo guardar el estado ({path}): {exc}")

def build_agh_client(name: str, mac: str, ip: str) -> dict:
    ids = []
    if ip:
        ids.append(ip)
    if mac:
        ids.append(mac)
    if not ids:
        raise ValueError(f"'{name}' no tiene IP ni MAC valida.")
    return {
        "name": sanitize_name(name),
        "ids": ids,
        "use_global_settings": True,
        "filtering_enabled": False,
        "parental_enabled": False,
        "safebrowsing_enabled": False,
        "use_global_blocked_services": True,
        "blocked_services": [],
        "upstreams": [],
        "tags": [],
    }

def fetch_deco_nodes(client, url: str) -> list[dict]:
    """Los propios equipos Deco de la malla: no figuran en la lista de clientes.
    Se piden aparte (admin/device?form=device_list) y se marcan con node=True.
    No se les aplica min_ip_suffix (el principal suele ser .1)."""
    try:
        raw = client.request("admin/device?form=device_list",
                             json.dumps({"operation": "read"})).get("device_list", [])
    except Exception as exc:
        print(f"[WARN] No se pudieron obtener los nodos Deco: {exc}")
        return []
    nodes = []
    for item in raw:
        ip = item.get("device_ip") or ""
        if not ip and item.get("role") == "master":
            ip = urllib.parse.urlparse(url).hostname or ""
        try:
            ipaddress.ip_address(ip)
        except ValueError:
            print(f"[WARN] Nodo Deco sin IP, se omite: {item.get('mac')}")
            continue
        label = ""
        custom = item.get("custom_nickname")
        if custom:
            try:
                label = base64.b64decode(custom, validate=True).decode()
            except (ValueError, UnicodeDecodeError):
                label = custom
        label = (label or (item.get("nickname") or "").replace("_", " ")).strip()
        if not label.lower().startswith("deco"):
            label = f"Deco {label}".strip()
        nodes.append({"name": label, "mac": item.get("mac") or "", "ip": ip, "node": True})
    return nodes


def merge_deco_nodes(devices: list[dict], nodes: list[dict]) -> list[dict]:
    """Agrega los nodos; si alguno tambien figuraba como cliente (misma IP o MAC)
    queda solo la entrada de nodo."""
    def mac_id(mac: str) -> str:
        return re.sub(r"[^0-9a-f]", "", (mac or "").lower())

    ips = {n["ip"] for n in nodes}
    macs = {mac_id(n["mac"]) for n in nodes} - {""}
    return [d for d in devices if d["ip"] not in ips and mac_id(d["mac"]) not in macs] + nodes


def fetch_devices(host: str, password: str, include_nodes: bool = True) -> list[dict]:
    url = host if host.startswith("http") else f"https://{host}"
    print(f"\n[Deco] Conectando a {url} ...")
    try:
        client = TPLinkDecoClient(url, password, verify_ssl=False)
        client.authorize()
    except Exception as exc:
        print(f"[ERROR] No se pudo autenticar en el Deco: {exc}")
        sys.exit(1)
    print("[Deco] Autenticacion OK. Obteniendo dispositivos ...")
    try:
        status = client.get_status()
    except Exception as exc:
        print(f"[ERROR] No se pudo obtener el estado: {exc}")
        sys.exit(1)
    threshold = int(ipaddress.ip_address(f"10.0.2.{MIN_IP_SUFFIX}"))
    all_devices = status.devices
    print(f"[Deco] Total dispositivos: {len(all_devices)}")
    devices = []
    skipped = 0
    for d in all_devices:
        ip   = getattr(d, "ipaddr",   "") or ""
        mac  = getattr(d, "macaddr",  "") or ""
        name = getattr(d, "hostname", "") or ""
        try:
            if int(ipaddress.ip_address(ip)) < threshold:
                skipped += 1
                continue
        except ValueError:
            skipped += 1
            continue
        devices.append({"name": name, "mac": mac, "ip": ip})
    print(f"[Deco] Exportados (IP >= 10.0.2.{MIN_IP_SUFFIX}): {len(devices)}")
    print(f"[Deco] Omitidos   (IP <  10.0.2.{MIN_IP_SUFFIX} o sin IP): {skipped}")
    if include_nodes:
        nodes = fetch_deco_nodes(client, url)
        for n in nodes:
            print(f"[Deco] Nodo de la malla: {n['name']} ({n['ip']})")
        devices = merge_deco_nodes(devices, nodes)
    return devices

def build_yaml(devices: list[dict]) -> str:
    agh_clients = []
    for dev in devices:
        name = dev["name"] or dev["mac"] or "Desconocido"
        mac_norm = None
        if dev["mac"]:
            try:
                mac_norm = normalize_mac(dev["mac"])
            except ValueError:
                mac_norm = None
        if mac_norm and is_locally_administered_mac(mac_norm):
            mac_norm = None  # no se usa como id, es aleatoria
        try:
            agh_clients.append(build_agh_client(name, mac_norm or "", dev["ip"]))
        except ValueError as exc:
            print(f"[WARN] Saltando '{name}': {exc}")
    return yaml.dump(
        {"clients": agh_clients},
        allow_unicode=True,
        default_flow_style=False,
        sort_keys=False,
        indent=2,
    )

def _register(existing_by_name: dict, existing_by_id: dict, client: dict) -> None:
    existing_by_name[client["name"]] = client
    for id_ in client.get("ids", []):
        existing_by_id[id_.lower()] = client

def _unregister(existing_by_name: dict, existing_by_id: dict, client: dict) -> None:
    existing_by_name.pop(client["name"], None)
    for id_ in client.get("ids", []):
        existing_by_id.pop(id_.lower(), None)

def apply_add(session, url, payload, existing_by_name, existing_by_id, dry_run) -> bool:
    if dry_run:
        print(f"  [~] Dry-run add: {payload['name']} {payload['ids']}")
    else:
        r = session.post(f"{url}/control/clients/add", json=payload)
        if r.status_code != 200:
            print(f"  [!] Error agregando '{payload['name']}': {r.status_code} {r.text}")
            return False
        print(f"  [+] Agregado: {payload['name']} {payload['ids']}")
    _register(existing_by_name, existing_by_id, payload)
    return True

def apply_update(session, url, old_name, payload, existing_by_name, existing_by_id, dry_run) -> bool:
    if dry_run:
        print(f"  [~] Dry-run update: '{old_name}' -> '{payload['name']}' {payload['ids']}")
    else:
        r = session.post(f"{url}/control/clients/update",
                          json={"name": old_name, "data": payload})
        if r.status_code != 200:
            print(f"  [!] Error actualizando '{old_name}': {r.status_code} {r.text}")
            return False
        print(f"  [*] Actualizado: '{old_name}' -> '{payload['name']}' {payload['ids']}")
    old = existing_by_name.get(old_name)
    if old:
        _unregister(existing_by_name, existing_by_id, old)
    _register(existing_by_name, existing_by_id, payload)
    return True

def apply_delete(session, url, name, existing_by_name, existing_by_id, dry_run, reason="") -> bool:
    suffix = f" ({reason})" if reason else ""
    if dry_run:
        print(f"  [~] Dry-run delete: '{name}'{suffix}")
    else:
        r = session.post(f"{url}/control/clients/delete", json={"name": name})
        if r.status_code != 200:
            print(f"  [!] Error borrando '{name}': {r.status_code} {r.text}")
            return False
        print(f"  [x] Borrado: '{name}'{suffix}")
    client = existing_by_name.get(name)
    if client:
        _unregister(existing_by_name, existing_by_id, client)
    return True

def release_ip(session, url, ip, exclude_name, existing_by_name, existing_by_id, dry_run) -> None:
    """Si otro cliente ya tiene esta IP, se la saca (Deco manda). Si se queda sin
    ids, se borra: era un registro obsoleto que solo identificaba esa IP vieja."""
    holder = existing_by_id.get(ip.lower())
    if not holder or holder["name"] == exclude_name:
        return
    remaining = [i for i in holder.get("ids", []) if i != ip]
    if remaining:
        payload = dict(holder)
        payload["ids"] = remaining
        print(f"  [~] Liberando IP {ip} de '{holder['name']}' (ahora es de otro dispositivo)")
        apply_update(session, url, holder["name"], payload, existing_by_name, existing_by_id, dry_run)
    else:
        apply_delete(session, url, holder["name"], existing_by_name, existing_by_id, dry_run,
                     reason=f"se quedaba sin ids al liberar {ip}")

def apply_exemptions(session, url, exempt_list, existing_by_name, existing_by_id, dry_run,
                      disable_filtering: bool, label: str):
    """Fuerza parental_enabled=false (y opcionalmente filtering/safebrowsing) para los
    clientes de la lista (matcheados por MAC o por nombre)."""
    desired = {
        "use_global_settings": False,
        "parental_enabled": False,
        "filtering_enabled": not disable_filtering,
        "safebrowsing_enabled": not disable_filtering,
    }
    applied = unchanged = missing = 0
    for raw_entry in exempt_list:
        entry = raw_entry.strip()
        if not entry:
            continue
        mac = None
        try:
            mac = normalize_mac(entry)
        except ValueError:
            mac = None
        client = existing_by_id.get(mac) if mac else None
        if not client:
            client = existing_by_name.get(entry)
        if not client:
            missing += 1
            print(f"  [?] Excepcion '{label}' '{entry}' no encontrada (todavia) en AdGuard.")
            continue
        if all(client.get(k) == v for k, v in desired.items()):
            unchanged += 1
            continue
        payload = dict(client)
        payload.update(desired)
        if apply_update(session, url, client["name"], payload, existing_by_name, existing_by_id, dry_run):
            print(f"  [p] {label}: '{client['name']}'")
            applied += 1
    return applied, unchanged, missing

def sync_to_adguard(
    devices: list[dict],
    agh_host: str,
    agh_user: str,
    agh_pass: str,
    state: dict,
    stale_days: int = STALE_DAYS_DEFAULT,
    exclude_random_mac: bool = True,
    network: str = NETWORK_DEFAULT,
    parental_exempt: list[str] | None = None,
    unfiltered_devices: list[str] | None = None,
    dry_run: bool = False,
) -> None:
    managed_network = ipaddress.ip_network(network, strict=False)
    url = agh_host.rstrip("/")
    print(f"\n[AdGuard] Conectando a {url} ...")
    session = requests.Session()
    session.auth = (agh_user, agh_pass)
    session.verify = False
    try:
        resp = session.get(f"{url}/control/clients")
        resp.raise_for_status()
    except Exception as exc:
        print(f"[ERROR] No se pudo conectar a AdGuard Home: {exc}")
        sys.exit(1)
    existing_clients = resp.json().get("clients", [])
    existing_by_name: dict[str, dict] = {c["name"]: c for c in existing_clients}
    existing_by_id: dict[str, dict] = {}
    for c in existing_clients:
        for id_ in c.get("ids", []):
            existing_by_id[id_.lower()] = c
    print(f"[AdGuard] Clientes existentes: {len(existing_clients)}")

    name_counts: dict[str, int] = {}
    for dev in devices:
        if dev["name"].strip():
            n = sanitize_name(dev["name"])
            name_counts[n] = name_counts.get(n, 0) + 1

    added = updated = unchanged = skipped_random = skipped_generic = failed = 0
    current_names: set[str] = set()
    now = now_iso()

    for dev in devices:
        raw_name = dev["name"] or ""
        ip = dev["ip"]
        mac_norm = None
        if dev["mac"]:
            try:
                mac_norm = normalize_mac(dev["mac"])
            except ValueError:
                mac_norm = None
        is_random = bool(mac_norm) and is_locally_administered_mac(mac_norm)
        usable_mac = mac_norm if (mac_norm and not is_random) else None
        generic = is_generic_name(raw_name, name_counts)
        name = None if generic else sanitize_name(raw_name)

        if not ip and not usable_mac:
            print(f"[WARN] Saltando '{raw_name or dev['mac']}': no tiene IP ni MAC utilizable.")
            continue

        matched, match_reason = None, None
        if usable_mac and usable_mac.lower() in existing_by_id:
            matched, match_reason = existing_by_id[usable_mac.lower()], "mac"
        elif name and name in existing_by_name:
            matched, match_reason = existing_by_name[name], "name"

        if matched:
            if ip:
                release_ip(session, url, ip, matched["name"], existing_by_name, existing_by_id, dry_run)
            old_ids = matched.get("ids", [])
            new_ids = []
            if ip:
                new_ids.append(ip)
            for id_ in old_ids:
                if is_ip_id(id_) or is_mac_id(id_):
                    continue  # se reemplazan por la IP/MAC actuales, no se acumulan
                if id_ not in new_ids:
                    new_ids.append(id_)
            if usable_mac and usable_mac not in new_ids:
                new_ids.append(usable_mac)
            # Si matcheo por MAC y el Deco reporta un nombre real (no generico), el Deco manda.
            new_name = name if (match_reason == "mac" and name) else matched["name"]
            current_names.add(new_name)

            changed = set(new_ids) != set(old_ids) or new_name != matched["name"]
            if changed:
                payload = dict(matched)
                payload["ids"] = new_ids
                payload["name"] = new_name
                if apply_update(session, url, matched["name"], payload, existing_by_name, existing_by_id, dry_run):
                    updated += 1
                else:
                    failed += 1
            else:
                unchanged += 1
            state[new_name] = {"last_seen": now, "ip": ip, "mac": usable_mac}
            continue

        # Sin match: cliente nuevo
        if generic:
            if not usable_mac:
                skipped_generic += 1
                print(f"  [-] Nombre generico/ambiguo sin MAC fija, no se crea: "
                      f"'{raw_name or dev['mac']}' ({dev['mac']})")
                continue
            # Nombre ambiguo pero MAC fija: hay identidad confiable, no se pierde el
            # dispositivo, solo se desambigua el nombre para no chocar con otros.
            base = sanitize_name(raw_name) if raw_name.strip() else "Dispositivo"
            name = f"{base}-{usable_mac.replace(':', '')[-4:]}"
            while name in existing_by_name:
                name += "x"
            print(f"  [i] Nombre ambiguo '{raw_name or 'sin nombre'}', se crea como "
                  f"'{name}' (MAC fija confirma identidad)")
        if is_random and exclude_random_mac:
            skipped_random += 1
            print(f"  [-] MAC aleatoria, no se crea cliente nuevo: '{name}' ({dev['mac']})")
            continue

        if ip:
            release_ip(session, url, ip, None, existing_by_name, existing_by_id, dry_run)
        current_names.add(name)
        try:
            payload = build_agh_client(name, usable_mac or "", ip)
        except ValueError as exc:
            print(f"[WARN] Saltando '{name}': {exc}")
            continue
        if apply_add(session, url, payload, existing_by_name, existing_by_id, dry_run):
            added += 1
        else:
            failed += 1
            continue
        state[name] = {"last_seen": now, "ip": ip, "mac": usable_mac}

    deleted = 0
    if stale_days > 0:
        now_dt = datetime.now(timezone.utc)
        for c in list(existing_by_name.values()):
            if c["name"] in current_names:
                continue
            if not client_in_network(c, managed_network):
                continue  # fuera de la red gestionada, se protege
            last_seen = state.get(c["name"], {}).get("last_seen")
            if last_seen is None:
                state[c["name"]] = {"last_seen": now}
                print(f"  [?] '{c['name']}' (dentro de la red) sin historial, se registra ahora "
                      f"(se evaluara en {stale_days} dias si sigue ausente).")
                continue
            age = now_dt - datetime.fromisoformat(last_seen)
            if age >= timedelta(days=stale_days):
                if apply_delete(session, url, c["name"], existing_by_name, existing_by_id, dry_run,
                                 reason=f"sin verse hace {age.days}d"):
                    state.pop(c["name"], None)
                    deleted += 1
            else:
                remaining = stale_days - age.days
                print(f"  [.] '{c['name']}' ausente, en periodo de gracia ({remaining}d restantes).")

    parental_applied = parental_unchanged = parental_missing = 0
    if parental_exempt:
        parental_applied, parental_unchanged, parental_missing = apply_exemptions(
            session, url, parental_exempt, existing_by_name, existing_by_id, dry_run,
            disable_filtering=False, label="Sin control parental")

    unfiltered_applied = unfiltered_unchanged = unfiltered_missing = 0
    if unfiltered_devices:
        unfiltered_applied, unfiltered_unchanged, unfiltered_missing = apply_exemptions(
            session, url, unfiltered_devices, existing_by_name, existing_by_id, dry_run,
            disable_filtering=True, label="Sin ningun bloqueo")

    print(f"\n[AdGuard] Resumen: {added} agregados, {updated} actualizados, "
          f"{unchanged} sin cambios, {skipped_random} omitidos (MAC aleatoria), "
          f"{skipped_generic} omitidos (nombre ambiguo), "
          f"{deleted} borrados (stale), {failed} errores. "
          f"Excepciones parentales: {parental_applied} aplicadas, "
          f"{parental_unchanged} sin cambios, {parental_missing} no encontradas. "
          f"Sin bloqueos: {unfiltered_applied} aplicados, "
          f"{unfiltered_unchanged} sin cambios, {unfiltered_missing} no encontrados.")
    if dry_run:
        print("[AdGuard] Modo dry-run: no se realizaron cambios reales.")

def sync_to_pihole(
    devices: list[dict],
    host: str,
    password: str,
    state: dict,
    stale_days: int = STALE_DAYS_DEFAULT,
    exclude_random_mac: bool = True,
    dry_run: bool = False,
    exempt_group: str = "Adultos",
    unfiltered_group: str = "Unfiltered",
    parental_exempt: list[str] | None = None,
    unfiltered_devices: list[str] | None = None,
    local_dns_suffix: str | None = None,
) -> None:
    """Sincroniza los dispositivos del Deco como 'clients' de Pi-hole v6.
    Pi-hole identifica cada cliente por un unico identificador (MAC fija o IP) y
    guarda el nombre del dispositivo en el campo 'comment'. Solo se borran por
    stale los clientes que este add-on creo/vio (rastreados en el state)."""
    url = host.rstrip("/")
    if not url.startswith("http"):
        url = f"http://{url}"
    print(f"\n[Pi-hole] Conectando a {url} ...")
    session = requests.Session()
    session.verify = False
    try:
        r = session.post(f"{url}/api/auth", json={"password": password}, timeout=15)
        r.raise_for_status()
        sess = r.json().get("session", {})
        if not sess.get("valid"):
            raise RuntimeError(sess.get("message") or "autenticacion rechazada")
        if sess.get("sid"):
            session.headers["sid"] = sess["sid"]
    except Exception as exc:
        print(f"[ERROR] No se pudo autenticar en Pi-hole: {exc}")
        return
    try:
        _sync_pihole_clients(session, url, devices, state, stale_days, exclude_random_mac, dry_run,
                             exempt_group, unfiltered_group,
                             parental_exempt or [], unfiltered_devices or [])
        if local_dns_suffix is not None:
            sync_pihole_local_dns(session, url, devices, state, local_dns_suffix, stale_days, dry_run)
    finally:
        try:
            session.delete(f"{url}/api/auth", timeout=10)
        except requests.RequestException:
            pass

def _dns_label(name: str) -> str:
    """Nombre del Deco -> etiqueta DNS valida ('Apple TV Living' -> 'apple-tv-living')."""
    label = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return label[:63]

def sync_pihole_local_dns(session, url, devices, state, suffix: str, stale_days: int,
                          dry_run: bool) -> None:
    """Carga 'IP nombre.sufijo' en dns.hosts de Pi-hole para que resuelva nombres (y PTR) de
    los dispositivos, ya que el Deco no sirve DNS inverso. Solo toca los registros que este
    add-on creo (rastreados en el state); los demas se respetan. Un unico PATCH = un solo
    reload de dnsmasq."""
    suffix = suffix.strip().strip(".").lower()
    try:
        r = session.get(f"{url}/api/config/dns/hosts", timeout=15)
        r.raise_for_status()
        existing = list(r.json().get("config", {}).get("dns", {}).get("hosts", []))
    except Exception as exc:
        print(f"[WARN] DNS local: no se pudo leer dns.hosts de Pi-hole: {exc}")
        return

    name_counts: dict[str, int] = {}
    for dev in devices:
        if dev["name"].strip():
            n = sanitize_name(dev["name"])
            name_counts[n] = name_counts.get(n, 0) + 1

    desired: dict[str, str] = {}  # fqdn -> ip
    for dev in devices:
        raw, ip = dev["name"] or "", dev["ip"]
        if not ip or is_generic_name(raw, name_counts):
            continue
        label = _dns_label(raw)
        if not label:
            continue
        fqdn = f"{label}.{suffix}" if suffix else label
        if fqdn in desired and desired[fqdn] != ip:
            print(f"  [-] DNS local: nombre duplicado '{fqdn}', se omite {ip}")
            continue
        desired[fqdn] = ip

    managed: dict = state.setdefault("_pihole_dns", {})
    now = now_iso()
    now_dt = datetime.now(timezone.utc)

    def parse(entry: str):
        parts = entry.split()
        return (parts[0], parts[1].lower()) if len(parts) >= 2 else (None, None)

    # Registros ajenos (no creados por este add-on) se conservan tal cual.
    foreign_hosts = set()
    result: list[str] = []
    for entry in existing:
        ip, host = parse(entry)
        if host is None or host in managed:
            continue  # los gestionados se reconstruyen abajo
        foreign_hosts.add(host)
        result.append(entry)

    for fqdn, ip in sorted(desired.items()):
        if fqdn in foreign_hosts:
            print(f"  [?] DNS local: '{fqdn}' ya existe en Pi-hole (no es de este add-on), no se toca.")
            continue
        result.append(f"{ip} {fqdn}")
        managed[fqdn] = {"ip": ip, "last_seen": now}

    deleted = 0
    for fqdn, info in list(managed.items()):
        if fqdn in desired:
            continue
        age = now_dt - datetime.fromisoformat(info["last_seen"])
        if stale_days > 0 and age >= timedelta(days=stale_days):
            managed.pop(fqdn, None)
            deleted += 1
            print(f"  [x] DNS local borrado: {fqdn} (sin verse hace {age.days}d)")
        elif stale_days == 0:
            managed.pop(fqdn, None)  # sin periodo de gracia
            deleted += 1
        else:
            result.append(f"{info['ip']} {fqdn}")  # periodo de gracia: se conserva

    # Un mismo IP con dos nombres gestionados: el PTR devolveria el viejo; gana el actual.
    ip_to_current = {ip: fqdn for fqdn, ip in desired.items()}
    result = [e for e in result
              if not (parse(e)[1] in managed and parse(e)[1] not in desired
                      and parse(e)[0] in ip_to_current)]
    for fqdn in [f for f in managed if f not in desired and managed[f]["ip"] in ip_to_current]:
        managed.pop(fqdn, None)

    if sorted(result) == sorted(existing):
        print(f"[Pi-hole] DNS local: {len(desired)} registros, sin cambios.")
        return
    if dry_run:
        print(f"[Pi-hole] Dry-run DNS local: {len(desired)} registros, {deleted} borrados.")
        return
    r = session.patch(f"{url}/api/config", json={"config": {"dns": {"hosts": sorted(result)}}},
                      timeout=30)
    if r.status_code not in (200, 201):
        print(f"[ERROR] DNS local: Pi-hole rechazo el cambio: {r.status_code} {r.text}")
        return
    print(f"[Pi-hole] DNS local actualizado: {len(desired)} registros "
          f"({len(result)} en total en dns.hosts), {deleted} borrados.")

def _ph_quote(identifier: str) -> str:
    return urllib.parse.quote(identifier, safe="")

def _ph_ensure_group(session, url, name: str, dry_run: bool) -> int | None:
    """Devuelve el id del grupo de Pi-hole con ese nombre, creandolo si no existe."""
    name = name.strip()
    if not name:
        return None
    def lookup():
        r = session.get(f"{url}/api/groups", timeout=15)
        r.raise_for_status()
        for g in r.json().get("groups", []):
            if g.get("name", "").lower() == name.lower():
                return g["id"]
        return None
    try:
        gid = lookup()
        if gid is not None:
            return gid
        if dry_run:
            print(f"  [~] Dry-run: se crearia el grupo '{name}'")
            return -1
        r = session.post(f"{url}/api/groups",
                         json={"name": name, "comment": "Creado por Deco sync", "enabled": True},
                         timeout=15)
        if r.status_code not in (200, 201):
            print(f"  [!] No se pudo crear el grupo '{name}': {r.status_code} {r.text}")
            return None
        print(f"  [+] Grupo creado: '{name}' (asignale listas en Pi-hole si hace falta)")
        return lookup()
    except Exception as exc:
        print(f"[WARN] Error con el grupo '{name}': {exc}")
        return None

def _ph_in_list(entries: list[str], names: set[str], mac: str | None) -> bool:
    for raw in entries:
        e = raw.strip()
        if not e:
            continue
        try:
            if mac and normalize_mac(e) == mac:
                return True
        except ValueError:
            pass
        if e.lower() in names:
            return True
    return False

def _sync_pihole_clients(session, url, devices, state, stale_days, exclude_random_mac, dry_run,
                         exempt_group="Adultos", unfiltered_group="Unfiltered",
                         parental_exempt=(), unfiltered_devices=()) -> None:
    try:
        resp = session.get(f"{url}/api/clients", timeout=15)
        resp.raise_for_status()
    except Exception as exc:
        print(f"[ERROR] No se pudieron leer los clientes de Pi-hole: {exc}")
        return
    existing = resp.json().get("clients", [])
    by_id = {c["client"].lower(): c for c in existing}
    by_comment = {(c.get("comment") or "").strip(): c for c in existing if (c.get("comment") or "").strip()}
    print(f"[Pi-hole] Clientes existentes: {len(existing)}")

    exempt_id = _ph_ensure_group(session, url, exempt_group, dry_run) if parental_exempt else None
    unfilt_id = _ph_ensure_group(session, url, unfiltered_group, dry_run) if unfiltered_devices else None

    def desired_groups(names: set[str], mac, current: list[int] | None) -> list[int]:
        """Cada dispositivo sincronizado queda en UN solo grupo."""
        if unfilt_id is not None and _ph_in_list(unfiltered_devices, names, mac):
            return [unfilt_id]
        if exempt_id is not None and _ph_in_list(parental_exempt, names, mac):
            return [exempt_id]
        # Resto: un solo grupo. Corrige clientes migrados de 1.6.x ([0, parental], [0, ...]):
        # si estan en Default, quedan solo en Default; si estan en otro grupo propio, se respeta uno.
        base = sorted({g for g in (current or []) if g not in (exempt_id, unfilt_id)})
        return [0] if (not base or 0 in base) else [base[0]]

    ph_state = state.setdefault("_pihole", {})
    name_counts: dict[str, int] = {}
    for dev in devices:
        if dev["name"].strip():
            n = sanitize_name(dev["name"])
            name_counts[n] = name_counts.get(n, 0) + 1

    def add(identifier, comment, groups):
        if dry_run:
            print(f"  [~] Dry-run add: {comment} ({identifier})")
            return True
        r = session.post(f"{url}/api/clients",
                         json={"client": identifier, "comment": comment, "groups": groups}, timeout=15)
        if r.status_code not in (200, 201):
            print(f"  [!] Error agregando '{comment}': {r.status_code} {r.text}")
            return False
        print(f"  [+] Agregado: {comment} ({identifier})")
        return True

    def update(identifier, comment, groups):
        if dry_run:
            print(f"  [~] Dry-run update: {comment} ({identifier})")
            return True
        r = session.put(f"{url}/api/clients/{_ph_quote(identifier)}",
                        json={"comment": comment, "groups": groups}, timeout=15)
        if r.status_code not in (200, 201):
            print(f"  [!] Error actualizando '{comment}': {r.status_code} {r.text}")
            return False
        print(f"  [*] Actualizado: {comment} ({identifier})")
        return True

    def delete(identifier, reason=""):
        suffix = f" ({reason})" if reason else ""
        if dry_run:
            print(f"  [~] Dry-run delete: {identifier}{suffix}")
            return True
        r = session.delete(f"{url}/api/clients/{_ph_quote(identifier)}", timeout=15)
        if r.status_code not in (200, 204):
            print(f"  [!] Error borrando '{identifier}': {r.status_code} {r.text}")
            return False
        print(f"  [x] Borrado: {identifier}{suffix}")
        return True

    added = updated = unchanged = skipped = deleted = failed = 0
    seen_comments: set[str] = set()
    now = now_iso()

    for dev in devices:
        raw_name = dev["name"] or ""
        ip = dev["ip"]
        mac_norm = None
        if dev["mac"]:
            try:
                mac_norm = normalize_mac(dev["mac"])
            except ValueError:
                mac_norm = None
        is_random = bool(mac_norm) and is_locally_administered_mac(mac_norm)
        usable_mac = mac_norm if (mac_norm and not is_random) else None
        generic = is_generic_name(raw_name, name_counts)
        name = None if generic else sanitize_name(raw_name)
        identifier = usable_mac or ip
        if not identifier:
            continue

        matched = by_id.get(identifier.lower())
        if not matched and name:
            matched = by_comment.get(name)

        if matched:
            comment = name or (matched.get("comment") or "").strip() or identifier
            names = {comment.lower(), raw_name.strip().lower()}
            current = matched.get("groups") or [0]
            groups = desired_groups(names, usable_mac, current)
            seen_comments.add(comment)
            if matched["client"].lower() != identifier.lower():
                # Pi-hole no permite cambiar el identificador: se reemplaza conservando grupos
                if delete(matched["client"], reason="identificador cambio") and add(identifier, comment, groups):
                    by_id.pop(matched["client"].lower(), None)
                    updated += 1
                else:
                    failed += 1
                    continue
            elif (matched.get("comment") or "").strip() != comment or set(groups) != set(current):
                if update(identifier, comment, groups):
                    updated += 1
                else:
                    failed += 1
                    continue
            else:
                unchanged += 1
            ph_state[comment] = {"last_seen": now, "id": identifier}
            continue

        if generic:
            if not usable_mac:
                skipped += 1
                continue
            base = sanitize_name(raw_name) if raw_name.strip() else "Dispositivo"
            name = f"{base}-{usable_mac.replace(':', '')[-4:]}"
        if is_random and exclude_random_mac:
            skipped += 1
            print(f"  [-] MAC aleatoria, no se crea cliente nuevo: '{name}' ({dev['mac']})")
            continue
        seen_comments.add(name)
        new_groups = desired_groups({name.lower(), raw_name.strip().lower()}, usable_mac, None)
        if add(identifier, name, new_groups):
            added += 1
            ph_state[name] = {"last_seen": now, "id": identifier}
            by_id[identifier.lower()] = {"client": identifier, "comment": name, "groups": new_groups}
        else:
            failed += 1

    if stale_days > 0:
        now_dt = datetime.now(timezone.utc)
        for comment, info in list(ph_state.items()):
            if comment in seen_comments:
                continue
            age = now_dt - datetime.fromisoformat(info["last_seen"])
            if age < timedelta(days=stale_days):
                print(f"  [.] '{comment}' ausente en Pi-hole, periodo de gracia ({stale_days - age.days}d restantes).")
                continue
            current = by_comment.get(comment) or by_id.get((info.get("id") or "").lower())
            if current is None or delete(current["client"], reason=f"sin verse hace {age.days}d"):
                ph_state.pop(comment, None)
                deleted += 1 if current else 0

    print(f"\n[Pi-hole] Resumen: {added} agregados, {updated} actualizados, {unchanged} sin cambios, "
          f"{skipped} omitidos, {deleted} borrados (stale), {failed} errores.")
    if dry_run:
        print("[Pi-hole] Modo dry-run: no se realizaron cambios reales.")

# ---------------------------------------------------------------------------
# Uptime Kuma (Socket.IO: no REST API para crear monitores; las API keys solo
# sirven para /metrics). Cada dispositivo -> un monitor "ping". Los monitores
# propios se marcan en la descripcion con KUMA_MARK:<clave>, asi nunca se tocan
# los creados a mano.
# ---------------------------------------------------------------------------
KUMA_MARK = "deco-adguard-sync"
KUMA_GROUP_KEY = "__group__"


class KumaError(RuntimeError):
    pass


class KumaClient:
    def __init__(self, url: str, timeout: int = 20):
        import socketio  # import diferido: solo hace falta si Uptime Kuma esta configurado
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.monitors: dict[int, dict] = {}
        self.version = ""
        self._list_event = threading.Event()
        self._info_event = threading.Event()
        self.sio = socketio.Client(reconnection=False, ssl_verify=False)

        @self.sio.on("monitorList")
        def _on_list(data):
            self.monitors = {int(k): v for k, v in (data or {}).items()}
            self._list_event.set()

        @self.sio.on("info")
        def _on_info(data):
            if (data or {}).get("version"):
                self.version = data["version"]
                self._info_event.set()

    @property
    def major(self) -> int:
        try:
            return int(self.version.split(".")[0])
        except (ValueError, IndexError):
            return 2

    def call(self, event: str, *args):
        try:
            res = self.sio.call(event, args if len(args) != 1 else args[0], timeout=self.timeout)
        except Exception as exc:
            raise KumaError(f"{event}: {exc}") from exc
        if not isinstance(res, dict) or not res.get("ok"):
            raise KumaError(f"{event}: {(res or {}).get('msg') if isinstance(res, dict) else res}")
        return res

    def login(self, user: str, password: str) -> None:
        self.sio.connect(self.url, transports=["websocket"], wait_timeout=self.timeout)
        res = self.sio.call("login", {"username": user, "password": password, "token": ""},
                            timeout=self.timeout)
        if not res.get("ok"):
            if res.get("tokenRequired"):
                raise KumaError("el usuario tiene 2FA activado; no soportado")
            raise KumaError(res.get("msg") or "login rechazado")
        if not self._list_event.wait(self.timeout):
            raise KumaError("no llego la lista de monitores")
        self._info_event.wait(5)

    def refresh(self) -> None:
        """El server reenvia monitorList tras cada cambio; esperamos el proximo."""
        self._list_event.clear()
        self._list_event.wait(self.timeout)

    def close(self) -> None:
        try:
            self.sio.disconnect()
        except Exception:
            pass

    def new_monitor(self, mtype: str, name: str, key: str, hostname: str | None,
                    parent: int | None, interval: int, retries: int = 0) -> dict:
        m = {
            "type": mtype, "name": name, "description": f"{KUMA_MARK}:{key}",
            "parent": parent, "interval": interval, "retryInterval": kuma_retry_interval(interval),
            "resendInterval": 0, "maxretries": retries, "upsideDown": False,
            "notificationIDList": {}, "accepted_statuscodes": ["200-299"],
            "kafkaProducerBrokers": [], "kafkaProducerSaslOptions": {"mechanism": "None"},
        }
        if hostname:
            m["hostname"] = hostname
        if mtype == "ping":
            m["packetSize"] = 56
            m["timeout"] = 10
        if self.major >= 2:
            m["conditions"] = []
            m["rabbitmqNodes"] = []
            if mtype == "ping":
                m["ping_count"] = 1
                m["ping_per_request_timeout"] = 2
        return m


def kuma_retry_interval(interval: int) -> int:
    """Los reintentos van cada 60s (o el intervalo si es menor): con 300s y 3
    reintentos, un equipo caido se marca DOWN en ~8 min en vez de 20."""
    return min(60, interval)


def _kuma_is_group_key(key: str) -> bool:
    return key.startswith("__")


def _kuma_cat_key(name: str) -> str:
    return f"__cat__:{name.strip().lower()}"


def _kuma_norm(text: str) -> str:
    return re.sub(r"[^0-9a-z]+", " ", text.lower()).strip()


def parse_kuma_categories(entries: list[str]) -> list[tuple[str, list[str]]]:
    """'Grupo: kw1, kw2' -> [(grupo, [kw...])]. Entradas sin ':' son un grupo sin
    palabras clave (util como destino por defecto)."""
    cats = []
    for raw in entries or []:
        name, _, kws = (raw or "").partition(":")
        name = name.strip()
        if not name:
            continue
        words = [_kuma_norm(k) for k in kws.split(",")]
        cats.append((name, [w for w in words if w]))
    return cats


def kuma_category_for(names: list[str], categories: list[tuple[str, list[str]]]) -> str | None:
    """Categoria cuyo keyword mas largo aparece en el nombre (gana el mas largo:
    'airport' le gana a 'air'; 'echo' a 'dot'). Keywords de hasta 3 letras
    ('pi', 'air', 'hue', 'dot') tienen que ser una palabra entera del nombre;
    los mas largos alcanza con que esten contenidos ('iphone' en 'iPhone15').
    Separadores ignorados: 'home assistant' matchea 'Home-Assistant' y
    'homeassistant'. Empate -> la categoria que esta primero en la lista."""
    best, best_len = None, 0
    for raw in names:
        norm = _kuma_norm(raw)
        if not norm:
            continue
        tokens = set(norm.split())
        joined = norm.replace(" ", "")
        for cat, kws in categories:
            for kw in kws:
                if len(kw.replace(" ", "")) <= 3:
                    hit = kw in tokens or f" {kw} " in f" {norm} "
                else:
                    hit = kw in norm or kw.replace(" ", "") in joined
                if hit and len(kw) > best_len:
                    best, best_len = cat, len(kw)
    return best


def _kuma_key(desc: str | None) -> str | None:
    prefix = f"{KUMA_MARK}:"
    desc = (desc or "").strip()
    return desc[len(prefix):] if desc.startswith(prefix) else None


def sync_to_uptime_kuma(
    devices: list[dict],
    url: str,
    user: str,
    password: str,
    state: dict,
    stale_days: int = STALE_DAYS_DEFAULT,
    exclude_random_mac: bool = True,
    dry_run: bool = False,
    exclude: list[str] | None = None,
    group_name: str = "",
    interval: int = 300,
    retries: int = 3,
    pause_offline: bool = True,
    categories: list[str] | None = None,
    default_category: str = "",
    node_category: str = "",
) -> None:
    """Un monitor ping por dispositivo del Deco. Clave estable = MAC fija (o
    nombre si la MAC es aleatoria). Se actualizan nombre/IP; los monitores de
    este add-on que no se ven hace stale_days se borran. Los monitores hechos a
    mano nunca se tocan, y si ya hay uno manual para esa IP no se crea otro."""
    print(f"\n[Uptime Kuma] Conectando a {url} ...")
    kuma = KumaClient(url)
    try:
        kuma.login(user, password)
    except Exception as exc:
        print(f"[ERROR] No se pudo autenticar en Uptime Kuma: {exc}")
        kuma.close()
        return
    try:
        _sync_kuma_monitors(kuma, devices, state, stale_days, exclude_random_mac, dry_run,
                            exclude or [], group_name.strip(), interval, retries, pause_offline,
                            parse_kuma_categories(categories or []), (default_category or "").strip(),
                            (node_category or "").strip())
    finally:
        kuma.close()


def _sync_kuma_monitors(kuma: KumaClient, devices, state, stale_days, exclude_random_mac,
                        dry_run, exclude, group_name, interval, retries, pause_offline,
                        categories=(), default_category="", node_category="") -> None:
    print(f"[Uptime Kuma] Version {kuma.version or 'desconocida'}, monitores existentes: {len(kuma.monitors)}")
    k_state = state.setdefault("_uptime_kuma", {})
    managed = {}          # clave -> monitor
    manual_hosts = set()  # hostnames de monitores que no son de este add-on
    for m in kuma.monitors.values():
        key = _kuma_key(m.get("description"))
        if key:
            managed[key] = m
        elif m.get("hostname"):
            manual_hosts.add(m["hostname"].strip().lower())

    dry_counter = [0]
    parents = {m["id"]: m.get("parent") for m in kuma.monitors.values()}  # id -> parent tras los cambios

    def ensure_group(key: str, name: str, parent: int | None, lookup_parent: bool) -> int | None:
        """Devuelve el id del grupo (lo crea si falta). En dry-run devuelve un id
        negativo ficticio para que el resto del flujo funcione."""
        group = managed.get(key)
        if group is None:
            group = next((m for m in kuma.monitors.values()
                          if m.get("type") == "group" and m.get("name") == name
                          and (not lookup_parent or m.get("parent") == parent)), None)
        if group is not None:
            changes = {}
            if _kuma_key(group.get("description")) == key:
                if group.get("name") != name:
                    changes["name"] = name
                if group.get("parent") != parent:
                    changes["parent"] = parent
            if changes:
                if not dry_run:
                    kuma.call("editMonitor", {**group, **changes})
                group.update(changes)
                parents[group["id"]] = group.get("parent")
                print(f"  [*] Grupo actualizado: {name} {changes}")
            return group["id"]
        if dry_run:
            print(f"  [~] Dry-run: se crearia el grupo '{name}'")
            dry_counter[0] -= 1
            managed[key] = {"id": dry_counter[0], "name": name, "type": "group", "parent": parent,
                            "description": f"{KUMA_MARK}:{key}", "active": True}
            return dry_counter[0]
        res = kuma.call("add", kuma.new_monitor("group", name, key, None, parent, interval))
        gid = int(res["monitorID"])
        managed[key] = {"id": gid, "name": name, "type": "group", "parent": parent,
                        "description": f"{KUMA_MARK}:{key}", "active": True}
        print(f"  [+] Grupo creado: {name}")
        return gid

    root_id = ensure_group(KUMA_GROUP_KEY, group_name, None, False) if group_name else None
    cat_ids: dict[str, int | None] = {}

    def parent_for(names: list[str], is_node: bool = False) -> int | None:
        if not categories:
            return root_id
        cat = (node_category if is_node else "") or kuma_category_for(names, categories) or default_category
        if not cat:
            return root_id
        if cat not in cat_ids:
            cat_ids[cat] = ensure_group(_kuma_cat_key(cat), cat, root_id, True)
        return cat_ids[cat]

    name_counts: dict[str, int] = {}
    for dev in devices:
        if dev["name"].strip():
            n = sanitize_name(dev["name"])
            name_counts[n] = name_counts.get(n, 0) + 1

    added = updated = unchanged = skipped = deleted = failed = paused = resumed = 0
    seen: set[str] = set()
    now = now_iso()

    for dev in devices:
        raw_name = dev["name"] or ""
        ip = dev["ip"]
        mac_norm = None
        if dev["mac"]:
            try:
                mac_norm = normalize_mac(dev["mac"])
            except ValueError:
                mac_norm = None
        is_random = bool(mac_norm) and is_locally_administered_mac(mac_norm)
        usable_mac = mac_norm if (mac_norm and not is_random) else None
        generic = is_generic_name(raw_name, name_counts)
        if generic:
            if not usable_mac:
                skipped += 1
                continue
            base = sanitize_name(raw_name) if raw_name.strip() else "Dispositivo"
            name = f"{base}-{usable_mac.replace(':', '')[-4:]}"
        else:
            name = sanitize_name(raw_name)
        if not ip:
            continue
        if _ph_in_list(exclude, {name.lower(), raw_name.strip().lower()}, usable_mac):
            skipped += 1
            continue
        key = usable_mac or f"name:{name.lower()}"
        current = managed.get(key)
        is_node = bool(dev.get("node"))
        node_flag = {"node": True} if is_node else {}
        parent_id = parent_for([name, raw_name], is_node)

        if current is None:
            if is_random and exclude_random_mac:
                skipped += 1
                print(f"  [-] MAC aleatoria, no se crea monitor: '{name}' ({dev['mac']})")
                continue
            if ip.lower() in manual_hosts:
                skipped += 1
                print(f"  [=] {name} ({ip}) ya tiene un monitor manual, se deja como esta")
                continue
            seen.add(key)
            if dry_run:
                print(f"  [~] Dry-run add: {name} ({ip})")
                added += 1
                continue
            try:
                kuma.call("add", kuma.new_monitor("ping", name, key, ip, parent_id, interval, retries))
                print(f"  [+] Agregado: {name} ({ip})")
                added += 1
                k_state[key] = {"last_seen": now, "name": name, **node_flag}
            except KumaError as exc:
                print(f"  [!] Error agregando '{name}': {exc}")
                failed += 1
            continue

        seen.add(key)
        paused_by_sync = bool(k_state.get(key, {}).get("paused_by_sync"))
        k_state[key] = {"last_seen": now, "name": name, **node_flag}
        if paused_by_sync and not current.get("active"):
            # Volvio a conectarse al Deco: se reactiva (solo si lo pausamos nosotros).
            if dry_run:
                print(f"  [~] Dry-run resume: {name}")
            else:
                try:
                    kuma.call("resumeMonitor", current["id"])
                    print(f"  [>] Reactivado: {name} (conectado otra vez)")
                    resumed += 1
                except KumaError as exc:
                    print(f"  [!] Error reactivando '{name}': {exc}")
                    k_state[key]["paused_by_sync"] = True
                    failed += 1
        changes = {}
        if current.get("name") != name:
            changes["name"] = name
        if (current.get("hostname") or "") != ip:
            changes["hostname"] = ip
        if current.get("interval") != interval:
            changes["interval"] = interval
        if current.get("retryInterval") != kuma_retry_interval(interval):
            changes["retryInterval"] = kuma_retry_interval(interval)
        if current.get("maxretries") != retries:
            changes["maxretries"] = retries
        if current.get("parent") != parent_id:
            changes["parent"] = parent_id
        if not changes:
            unchanged += 1
            continue
        if dry_run:
            print(f"  [~] Dry-run update: {name} {changes}")
            updated += 1
            continue
        try:
            kuma.call("editMonitor", {**current, **changes})
            parents[current["id"]] = changes.get("parent", current.get("parent"))
            print(f"  [*] Actualizado: {name} {changes}")
            updated += 1
        except KumaError as exc:
            print(f"  [!] Error actualizando '{name}': {exc}")
            failed += 1

    # Los monitores de dispositivos que no se vieron en este sync tambien se
    # reubican (por su nombre) si cambiaron las categorias o el grupo.
    for key, m in managed.items():
        if _kuma_is_group_key(key) or key in seen:
            continue
        want = parent_for([m.get("name") or ""], bool(k_state.get(key, {}).get("node")))
        if m.get("parent") == want:
            continue
        if dry_run:
            print(f"  [~] Dry-run move: {m.get('name')} -> parent {want}")
            continue
        try:
            kuma.call("editMonitor", {**m, "parent": want})
            parents[m["id"]] = want
            m["parent"] = want
            print(f"  [*] Movido de grupo: {m.get('name')}")
            updated += 1
        except KumaError as exc:
            print(f"  [!] Error moviendo '{m.get('name')}': {exc}")
            failed += 1

    # Monitores propios cuyo dispositivo no esta conectado al Deco: se pausan
    # (gris, sin eventos) para no hacer ruido, y se reactivan cuando vuelve.
    # Un monitor pausado a mano nunca se reactiva (solo los que pausamos aca).
    if pause_offline:
        for key, m in managed.items():
            if _kuma_is_group_key(key) or key in seen or not m.get("active"):
                continue
            info = k_state.setdefault(key, {"last_seen": now, "name": m.get("name")})
            if info.get("node"):
                continue  # un nodo Deco caido es justamente lo que hay que ver como DOWN
            if dry_run:
                print(f"  [~] Dry-run pause: {m.get('name')}")
                continue
            try:
                kuma.call("pauseMonitor", m["id"])
                info["paused_by_sync"] = True
                print(f"  [||] Pausado: {m.get('name')} (no conectado al Deco)")
                paused += 1
            except KumaError as exc:
                print(f"  [!] Error pausando '{m.get('name')}': {exc}")
                failed += 1

    # Monitores propios que ya no aparecen: periodo de gracia y despues se borran.
    if stale_days > 0:
        now_dt = datetime.now(timezone.utc)
        for key, m in managed.items():
            if _kuma_is_group_key(key) or key in seen:
                continue
            info = k_state.setdefault(key, {"last_seen": now, "name": m.get("name")})
            age = now_dt - datetime.fromisoformat(info["last_seen"])
            if age < timedelta(days=stale_days):
                print(f"  [.] '{m.get('name')}' ausente, periodo de gracia ({stale_days - age.days}d restantes).")
                continue
            if dry_run:
                print(f"  [~] Dry-run delete: {m.get('name')}")
                continue
            try:
                kuma.call("deleteMonitor", m["id"])
                print(f"  [x] Borrado: {m.get('name')} (sin verse hace {age.days}d)")
                k_state.pop(key, None)
                deleted += 1
            except KumaError as exc:
                print(f"  [!] Error borrando '{m.get('name')}': {exc}")
                failed += 1
    # Grupos de categoria que este add-on creo y ya no se usan: se borran si
    # quedaron vacios (nunca se borra un grupo con monitores adentro).
    used_groups = {KUMA_GROUP_KEY} | {_kuma_cat_key(c) for c in cat_ids}
    obsolete = [(k, m) for k, m in managed.items()
                if _kuma_is_group_key(k) and k not in used_groups and m.get("id", 0) > 0]
    if obsolete and not dry_run:
        for key, m in obsolete:
            if any(p == m["id"] for mid, p in parents.items() if mid != m["id"]):
                print(f"  [.] Grupo '{m.get('name')}' ya no esta en la config pero tiene monitores; se deja.")
                continue
            try:
                kuma.call("deleteMonitor", m["id"])
                print(f"  [x] Grupo borrado: {m.get('name')} (vacio, ya no esta en la config)")
            except KumaError as exc:
                print(f"  [!] Error borrando grupo '{m.get('name')}': {exc}")
    for key in list(k_state):
        if key not in managed and key not in seen:
            k_state.pop(key, None)  # monitor borrado a mano en Uptime Kuma

    print(f"\n[Uptime Kuma] Resumen: {added} agregados, {updated} actualizados, {unchanged} sin cambios, "
          f"{paused} pausados, {resumed} reactivados, {skipped} omitidos, {deleted} borrados (stale), "
          f"{failed} errores.")
    if dry_run:
        print("[Uptime Kuma] Modo dry-run: no se realizaron cambios reales.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Sincroniza clientes del Deco XE75 Pro -> AdGuard Home.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--deco-host", default=DECO_HOST_DEFAULT)
    parser.add_argument("--deco-pass", default=None)
    parser.add_argument("--agh-host",  default=AGH_HOST_DEFAULT)
    parser.add_argument("--agh-user",  default=AGH_USER_DEFAULT)
    parser.add_argument("--agh-pass",  default=None)
    parser.add_argument("--no-adguard", action="store_true",
                        help="No sincronizar con AdGuard Home (solo Pi-hole)")
    parser.add_argument("--pihole-host", default="",
                        help="URL o IP de Pi-hole v6 (si se omite, no se sincroniza Pi-hole)")
    parser.add_argument("--pihole-pass", default=None)
    parser.add_argument("--pihole-local-dns", action="store_true",
                        help="Cargar 'IP nombre.sufijo' de cada dispositivo en dns.hosts de Pi-hole (nombres + DNS inverso)")
    parser.add_argument("--pihole-dns-suffix", default="",
                        help="Sufijo de dominio para los registros DNS locales (ej. home.example.com)")
    parser.add_argument("--pihole-exempt-group", default="Adultos",
                        help="Grupo de Pi-hole (sin listas parentales) donde van los dispositivos de --parental-exempt-json")
    parser.add_argument("--pihole-unfiltered-group", default="Unfiltered",
                        help="Grupo (sin listas) donde van los dispositivos de --unfiltered-json")
    parser.add_argument("--kuma-url", default="",
                        help="URL de Uptime Kuma (si se omite, no se sincroniza)")
    parser.add_argument("--kuma-user", default="")
    parser.add_argument("--kuma-pass", default=None)
    parser.add_argument("--kuma-group", default="Red local",
                        help="Grupo de Uptime Kuma donde van los monitores (vacio = sin grupo)")
    parser.add_argument("--kuma-interval", type=int, default=300,
                        help="Segundos entre pings de cada monitor")
    parser.add_argument("--kuma-retries", type=int, default=3,
                        help="Reintentos (cada 60s) antes de marcar un monitor como caido")
    parser.add_argument("--kuma-no-pause-offline", dest="kuma_pause_offline", action="store_false",
                        help="No pausar los monitores de dispositivos que no estan conectados al Deco")
    parser.add_argument("--kuma-categories-json", default="[]",
                        help='JSON: ["Grupo: kw1, kw2", ...] subgrupos por palabra clave en el nombre')
    parser.add_argument("--kuma-default-category", default="",
                        help="Subgrupo para dispositivos que no matchean ninguna categoria")
    parser.add_argument("--kuma-exclude-json", default="[]",
                        help="Lista JSON de nombres o MACs que no llevan monitor")
    parser.add_argument("--output",    default=OUTPUT_DEFAULT)
    parser.add_argument("--state-file", default=STATE_FILE_DEFAULT,
                        help="Archivo donde se guarda la ultima vez visto de cada dispositivo")
    parser.add_argument("--stale-days", type=int, default=STALE_DAYS_DEFAULT,
                        help="Dias sin verse en el Deco antes de borrar el cliente en AdGuard (0 desactiva)")
    parser.add_argument("--network", default=NETWORK_DEFAULT,
                        help="Red gestionada (CIDR). Clientes de AdGuard fuera de esta red nunca se borran por stale")
    parser.add_argument("--parental-exempt-json", default="[]",
                        help="Lista JSON de nombres o MACs sin control parental, ej: '[\"TabletSala\",\"aa:bb:cc:dd:ee:ff\"]'")
    parser.add_argument("--unfiltered-json", default="[]",
                        help="Lista JSON de nombres o MACs sin NINGUN bloqueo (parental+filtering+safebrowsing off)")
    parser.add_argument("--no-deco-nodes", dest="deco_nodes", action="store_false",
                        help="No incluir los propios equipos Deco de la malla")
    parser.add_argument("--kuma-node-category", default="Network",
                        help="Subgrupo de Uptime Kuma para los equipos Deco")
    parser.add_argument("--min-ip", dest="min_ip", type=int, default=None,
                        help="Ultimo octeto minimo de IP a exportar (default: 100)")
    parser.add_argument("--no-exclude-random-mac", dest="exclude_random_mac",
                        action="store_false",
                        help="Crear tambien clientes nuevos para dispositivos con MAC aleatoria")
    parser.add_argument("--no-upload", action="store_true",
                        help="Solo genera el YAML, no sincroniza con AdGuard")
    parser.add_argument("--dry-run",   action="store_true",
                        help="Muestra que se haria sin hacer cambios reales")
    parser.add_argument("--print",     dest="print_yaml", action="store_true",
                        help="Imprime el YAML en consola")
    parser.set_defaults(exclude_random_mac=True, kuma_pause_offline=True)
    return parser.parse_args()

def main() -> None:
    args = parse_args()
    # Permitir override del MIN_IP_SUFFIX via argumento
    global MIN_IP_SUFFIX
    if args.min_ip is not None:
        MIN_IP_SUFFIX = args.min_ip

    deco_pass = args.deco_pass or getpass.getpass("[?] Contrasena del Deco: ")
    agh_pass  = None
    use_agh = not args.no_upload and not args.no_adguard
    use_ph = not args.no_upload and bool(args.pihole_host)
    pihole_pass = None
    if use_ph:
        # Vacio es valido: el add-on de Pi-hole no tiene password en 127.0.0.1.
        # Solo se pregunta a mano; dentro del add-on no hay terminal.
        pihole_pass = args.pihole_pass
        if not pihole_pass and sys.stdin.isatty():
            pihole_pass = getpass.getpass("[?] Contrasena de Pi-hole: ")
    use_kuma = not args.no_upload and bool(args.kuma_url)
    kuma_pass = None
    if use_kuma:
        kuma_pass = args.kuma_pass or getpass.getpass("[?] Contrasena de Uptime Kuma: ")
    if use_agh:
        agh_pass = args.agh_pass or getpass.getpass("[?] Contrasena de AdGuard Home: ")
    devices = fetch_devices(args.deco_host, deco_pass, include_nodes=args.deco_nodes)
    if not devices:
        print("[!] No se encontraron dispositivos. Saliendo.")
        sys.exit(0)
    yaml_str = build_yaml(devices)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write("# Generado automaticamente por deco_to_adguard.py\n\n")
        f.write(yaml_str)
    print(f"\n[OK] YAML guardado: {args.output}")
    if args.print_yaml:
        print("\n" + "-" * 60)
        print(yaml_str)
        print("-" * 60)
    if not args.no_upload:
        parental_exempt = parse_json_list(args.parental_exempt_json, "--parental-exempt-json")
        unfiltered_devices = parse_json_list(args.unfiltered_json, "--unfiltered-json")
        state = load_state(args.state_file)
        if not use_agh and not use_ph and not use_kuma:
            print("[WARN] Ningun destino configurado (AdGuard desactivado y sin pihole_host): nada que sincronizar.")
        # Cada destino es independiente: si uno falla o no responde, el otro igual se sincroniza.
        if use_ph:
            try:
                sync_to_pihole(
                    devices, args.pihole_host, pihole_pass,
                    state=state,
                    stale_days=args.stale_days,
                    exclude_random_mac=args.exclude_random_mac,
                    dry_run=args.dry_run,
                    exempt_group=args.pihole_exempt_group,
                    unfiltered_group=args.pihole_unfiltered_group,
                    parental_exempt=parental_exempt,
                    unfiltered_devices=unfiltered_devices,
                    local_dns_suffix=args.pihole_dns_suffix if args.pihole_local_dns else None,
                )
            except Exception as exc:
                print(f"[ERROR] Fallo la sincronizacion con Pi-hole: {exc}")
        if use_agh:
            try:
                sync_to_adguard(
                    devices, args.agh_host, args.agh_user, agh_pass,
                    state=state,
                    stale_days=args.stale_days,
                    exclude_random_mac=args.exclude_random_mac,
                    network=args.network,
                    parental_exempt=parental_exempt,
                    unfiltered_devices=unfiltered_devices,
                    dry_run=args.dry_run,
                )
            except SystemExit:
                print("[ERROR] AdGuard Home no disponible; se continua sin el.")
            except Exception as exc:
                print(f"[ERROR] Fallo la sincronizacion con AdGuard: {exc}")
        if use_kuma:
            try:
                sync_to_uptime_kuma(
                    devices, args.kuma_url, args.kuma_user, kuma_pass,
                    state=state,
                    stale_days=args.stale_days,
                    exclude_random_mac=args.exclude_random_mac,
                    dry_run=args.dry_run,
                    exclude=parse_json_list(args.kuma_exclude_json, "--kuma-exclude-json"),
                    group_name=args.kuma_group,
                    interval=args.kuma_interval,
                    retries=args.kuma_retries,
                    pause_offline=args.kuma_pause_offline,
                    categories=parse_json_list(args.kuma_categories_json, "--kuma-categories-json"),
                    default_category=args.kuma_default_category,
                    node_category=args.kuma_node_category,
                )
            except Exception as exc:
                print(f"[ERROR] Fallo la sincronizacion con Uptime Kuma: {exc}")
        if not args.dry_run:
            save_state(args.state_file, state)

if __name__ == "__main__":
    main()
