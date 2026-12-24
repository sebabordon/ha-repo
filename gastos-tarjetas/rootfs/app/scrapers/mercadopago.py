"""
Scraper MercadoPago Argentina — API REST.

No usa Selenium. Lee los movimientos de la cuenta usando el API oficial
de MercadoPago con el Access Token personal del usuario.

Cómo obtener el Access Token:
  1. Ir a https://www.mercadopago.com.ar/developers/panel
  2. Crear (o abrir) una aplicación
  3. Producción → Credenciales de producción → Access Token
  4. Pegarlo en la UI del add-on: Config → Scrapers → MercadoPago

El token se envía como:  Authorization: Bearer {access_token}

Endpoints usados:
  GET  /users/me                            → ID y datos del usuario autenticado
  GET  /v1/users/{collector_id}            → nombre del receptor de transferencias salientes (best-effort)
  GET  /v1/payments/search?payer.id=…      → pagos realizados (egresos)
  GET  /v1/payments/search?collector.id=…  → cobros recibidos (ingresos)
  GET  /users/{user_id}/mercadopago_account/balance → saldo disponible (403 en cuentas personales)
  GET/POST /v1/account/release_report[/list|/{f}] → saldo real (BALANCE_AMOUNT) al corte del reporte
  POST /v1/account/settlement_report        → solicitar reporte de movimientos
  GET  /v1/account/settlement_report/list  → lista reportes listos
  GET  /v1/account/settlement_report/{f}   → descargar CSV del reporte

Pagos con tarjeta de crédito (payment_type_id == "credit_card"):
  Se EXCLUYEN. Esos cargos aparecen en el resumen de la tarjeta (AMEX, BBVA,
  Galicia, etc.) y se importan vía PDF. Importarlos también desde MP sería
  un duplicado. Solo se importan pagos desde billetera (account_money),
  débito, transferencias, QR, etc.

Release report:
  Cubre movimientos que no aparecen en /v1/payments/search, principalmente
  transferencias a CVU/CBU externo ("Retiro a CBU"). Se genera de forma
  asincrónica: POST crea el reporte, se hace polling hasta que esté listo
  (status="processed") y luego se descarga el CSV.
  Dedup: filas cuyo SOURCE_ID coincide con un payment_id ya importado se
  omiten; solo se importan los movimientos nuevos.
"""

import asyncio
import csv as csv_mod
import io
import json
import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Optional

import httpx

from .base import BaseScraper, MovimientoRaw, ScraperResult
from scrapers_db import upsert_scraper_status

logger = logging.getLogger(__name__)

_BASE         = "https://api.mercadopago.com"
_DIAS_DEFAULT = 60    # días hacia atrás a consultar si no se configura otro valor
_PAGE_SIZE    = 50    # máximo que acepta la API

# Argentina no tiene horario de verano → UTC-3 fijo
_ART = timezone(timedelta(hours=-3))

# Tarjeta de crédito Mercado Pago: emisor 12468 («Tarjeta Mercado Pago» en
# /v1/payment_methods/card_issuers). Sus compras no tienen resumen PDF, así que
# en vez de descartarlas (como el resto de las tarjetas de crédito) van a su
# propia cuenta, una fila por cuota.
_TARJETA_MP_ISSUER = "12468"
_TARJETA_MP_FUENTE = "tarjeta_mp"
_TARJETA_MP_NOMBRE = "Tarjeta MP"
_TARJETA_MP_MESES  = 25   # ventana de búsqueda: cubre compras en hasta 24 cuotas

# Códigos técnicos que puede devolver la API en reason/description; los filtramos
# para no usarlos como nombre del comercio.
# Patrón para detectar transferencias salientes con collector_id pendiente de resolver.
# Generado por _build_description_base (Regla 3, sign=+1).
_TRANSFER_ID_RE = re.compile(r"^(Transferencia(?:: .+)?) \[id:(\d+)\]$")

_TECHNICAL_CODES = frozenset({
    "debit_card", "credit_card", "prepaid_card", "account_money", "ticket",
    "bank_transfer", "atm", "checkout_on", "checkout_pro", "regular_payment",
    "money_transfer", "money_outflows", "pos_payment", "partition_transfer",
})


class MercadoPagoScraper(BaseScraper):
    fuente       = "mercadopago"
    nombre       = "MercadoPago"
    login_origin = "https://www.mercadopago.com.ar"

    # ── Punto de entrada (override: no usa Selenium) ──────────────────────────

    async def run(self, config: dict) -> ScraperResult:
        """Implementación vía API REST. No invoca el pipeline de Selenium."""
        now_iso = datetime.utcnow().isoformat()
        upsert_scraper_status(self.fuente, estado="running", ultimo_run=now_iso)
        log: list[str] = []

        def _l(msg: str) -> None:
            logger.info("[mp] %s", msg)
            log.append(msg)

        access_token = (config.get("access_token") or "").strip()
        if not access_token:
            err = "No hay access_token configurado para MercadoPago."
            upsert_scraper_status(self.fuente, estado="error", error_msg=err)
            return ScraperResult(fuente=self.fuente, error=err, log_lines=log)

        # Usuario default para etiquetar gastos importados
        self._default_usuario = (config.get("usuario") or "").strip()

        debug_log = bool(config.get("debug_log"))

        dias = int(config.get("dias") or _DIAS_DEFAULT)
        settlement_stale_hours = int(config.get("settlement_stale_hours") or 1)
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type":  "application/json",
        }

        try:
            async with httpx.AsyncClient(headers=headers, timeout=30) as client:

                # 1. Identificar al usuario
                _l("Consultando /users/me …")
                resp = await client.get(f"{_BASE}/users/me")
                resp.raise_for_status()
                user_data = resp.json()
                user_id   = user_data["id"]
                _l(f"Usuario: {user_data.get('nickname', '?')} (id={user_id})")

                # 2. Obtener IDs de pagos ya presentes en la DB (para dedup)
                existing_ids = _get_existing_payment_ids(dias)
                _l(f"Payment IDs ya conocidos en DB: {len(existing_ids)}")

                # 3. Egresos e ingresos vía /v1/payments/search
                today_art  = datetime.now(_ART).date()
                since_date = today_art - timedelta(days=dias - 1)
                movimientos, stats = await self._fetch_all(
                    client, user_id, dias, existing_ids, _l, debug_log
                )
                _l(
                    f"Nuevos: {stats['egresos']} egresos, "
                    f"{stats['ingresos']} ingresos "
                    f"({stats['skipped']} ya existían)"
                )

                # 3b. Resolver nombres de receptores en transferencias salientes (nuevas).
                await self._enrich_transfer_names(client, movimientos, _l)

                # 3b2. Enriquecer retroactivamente transferencias ya en DB sin nombre.
                await self._retroactive_enrich_transfers(client, _l)

                # 3b3. Reservas ya guardadas sin dirección verificada: hasta 2.0.36
                #      todo partition_transfer se guardaba como "hacia Reserva".
                await self._retroactive_fix_reservas(client, _l)

                # 3c. Settlement report: captura transferencias a CBU externo que
                #     no aparecen en /v1/payments/search (ej. retiros a banco).
                rpt_movs = await self._fetch_settlement_report(
                    client, since_date, today_art, existing_ids, _l, debug_log,
                    stale_hours=settlement_stale_hours,
                )
                movimientos.extend(rpt_movs)

                # 3d. Tarjeta Mercado Pago → cuenta propia, una fila por cuota.
                tmp_movs, tmp_consumo = await self._fetch_tarjeta_mp(
                    client, user_id, existing_ids, config.get("tarjeta_mp_cierre"), _l,
                )
                movimientos.extend(tmp_movs)

                # 4. Saldo: primero la API directa (da 403 en cuentas personales);
                #    si no hay, el release report re-ancla el saldo al valor real.
                saldos = await self._fetch_balance(client, user_id, _l)
                if not saldos:
                    saldos = await self._fetch_release_balance(client, movimientos, _l)
                if saldos:
                    # run() propio (sin Selenium) → BaseScraper no persiste solo.
                    # Con saldo absoluto el scheduler no aplica el delta.
                    self._persist_saldos(saldos)

            result = ScraperResult(
                fuente      = self.fuente,
                movimientos = movimientos,
                saldos      = saldos,
                log_lines   = log,
                consumos    = {_TARJETA_MP_FUENTE: tmp_consumo} if tmp_consumo else {},
                consumo_movs = {_TARJETA_MP_FUENTE: self.tarjeta_movs} if tmp_consumo else {},
            )
            upsert_scraper_status(
                self.fuente,
                estado             = "ok",
                ultimo_ok          = now_iso,
                error_msg          = None,
                movimientos_nuevos = len(movimientos),
                saldo_ars          = saldos.get("mercadopago", {}).get("saldo_ars"),
                last_log           = "\n".join(log),
            )
            return result

        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            body = exc.response.text[:300]
            if code == 401:
                err = "Access Token inválido o expirado (401). Regeneralo en el panel de desarrolladores de MP."
            else:
                err = f"Error HTTP {code}: {body}"
            _l(f"ERROR: {err}")
            upsert_scraper_status(
                self.fuente, estado="error", error_msg=err, last_log="\n".join(log)
            )
            return ScraperResult(fuente=self.fuente, error=err, log_lines=log)

        except Exception as exc:
            err = str(exc)
            _l(f"ERROR: {err}")
            upsert_scraper_status(
                self.fuente, estado="error", error_msg=err, last_log="\n".join(log)
            )
            return ScraperResult(fuente=self.fuente, error=err, log_lines=log)

    # ── Fetch de pagos ────────────────────────────────────────────────────────

    async def _fetch_all(
        self,
        client: httpx.AsyncClient,
        user_id: int,
        dias: int,
        existing_ids: set,
        log_fn,
        debug: bool = False,
    ) -> tuple[list[MovimientoRaw], dict]:
        """Trae egresos (payer) e ingresos (collector) del período.

        Corre la query de collector PRIMERO para identificar qué payment_ids de
        account_fund son depósitos propios (payer==collector==user). Luego la
        query de payer usa ese set para diferir solo esos IDs; cualquier
        account_fund que no esté ahí es un retiro a CBU externa y se captura.
        """
        today_art  = datetime.now(_ART).date()
        since_date = today_art - timedelta(days=dias - 1)
        since = f"{since_date}T00:00:00.000-03:00"
        until = f"{today_art}T23:59:59.999-03:00"

        movimientos: list[MovimientoRaw] = []
        stats = {"egresos": 0, "ingresos": 0, "skipped": 0}

        # 1. Collector primero: los account_fund que aparecen aquí son depósitos propios.
        log_fn(f"Consultando ingresos (últimos {dias} días) …")
        ingr_movs, skipped_i, deposit_ids = await self._paginate(
            client, user_id, "collector.id", since, until, -1, existing_ids, log_fn, debug
        )
        movimientos.extend(ingr_movs)
        stats["ingresos"] = len(ingr_movs)
        stats["skipped"] += skipped_i

        # 2. Payer: diferir account_fund en deposit_ids; los demás son retiros externos.
        log_fn(f"Consultando egresos (últimos {dias} días) …")
        egr_movs, skipped_e, _ = await self._paginate(
            client, user_id, "payer.id", since, until, +1, existing_ids, log_fn, debug,
            deposit_ids=deposit_ids,
        )
        movimientos.extend(egr_movs)
        stats["egresos"] = len(egr_movs)
        stats["skipped"] += skipped_e

        return movimientos, stats

    async def _paginate(
        self,
        client: httpx.AsyncClient,
        user_id: int,
        role_param: str,
        since: str,
        until: str,
        sign: int,
        existing_ids: set,
        log_fn,
        debug: bool = False,
        deposit_ids: Optional[set] = None,
    ) -> tuple[list[MovimientoRaw], int, set]:
        """Pagina /v1/payments/search y convierte resultados."""
        movs:        list[MovimientoRaw] = []
        skipped:     int = 0
        cc_skipped:  int = 0
        rej_skipped: int = 0
        offset:      int = 0
        af_ids_seen: set = set()  # account_fund IDs vistos (para devolver al caller)

        # Statuses que descartamos: el pago no ocurrió o fue revertido.
        _SKIP_STATUSES = frozenset({"rejected", "cancelled", "charged_back", "refunded"})

        while True:
            params = {
                role_param:   user_id,
                "sort":       "date_created",
                "criteria":   "desc",
                "range":      "date_created",
                "begin_date": since,
                "end_date":   until,
                # Sin filtro de status: la API devuelve approved + in_process + pending.
                # Filtramos rejected/cancelled en código para no perder pagos recientes
                # que aún no fueron aprobados (ej. tarjeta prepaga T+0).
                "limit":      _PAGE_SIZE,
                "offset":     offset,
            }
            resp = await client.get(f"{_BASE}/v1/payments/search", params=params)
            resp.raise_for_status()
            data    = resp.json()
            results = data.get("results", [])
            if not results:
                break

            for payment in results:
                pid        = payment.get("id")
                pay_type   = payment.get("payment_type_id", "")
                op_type    = payment.get("operation_type", "")
                status     = payment.get("status", "")
                amount     = payment.get("transaction_amount", 0)
                reason     = (payment.get("reason") or payment.get("description") or "")[:30]
                payer_id   = (payment.get("payer") or {}).get("id", "?")
                coll_id    = payment.get("collector_id", "?")
                fecha_dbg  = (payment.get("date_created") or "")[:10]

                # Campos extra para debug: enriquecen la descripción de transferencias
                payer_email  = (payment.get("payer") or {}).get("email", "")
                payer_ident  = (payment.get("payer") or {}).get("identification") or {}
                payer_dni    = f"{payer_ident.get('type','')}:{payer_ident.get('number','')}" if payer_ident else ""
                ext_ref      = (payment.get("external_reference") or "")[:40]
                td           = payment.get("transaction_details") or {}
                td_ref       = (td.get("payment_method_reference_id") or "")[:40]
                td_bank      = (td.get("financial_institution") or "")

                def _dbg(tag: str) -> None:
                    if debug:
                        log_fn(
                            f"  [dbg] {tag:<12} id={pid} {fecha_dbg} status={status}"
                            f" payer={payer_id} coll={coll_id} type={pay_type} op={op_type}"
                            f" amt={amount:.2f} reason={reason}"
                        )
                        if payer_email: log_fn(f"           payer_email={payer_email}")
                        if payer_dni:   log_fn(f"           payer_ident={payer_dni}")
                        if ext_ref:     log_fn(f"           ext_ref={ext_ref}")
                        if td_ref:      log_fn(f"           td_ref={td_ref}")
                        if td_bank:     log_fn(f"           td_bank={td_bank}")

                # Registrar IDs de account_fund antes de cualquier filtro:
                # permite saber qué IDs aparecieron en la collector query.
                if op_type == "account_fund" and pid:
                    af_ids_seen.add(pid)

                # Excluir pagos fallidos o revertidos
                if status in _SKIP_STATUSES:
                    rej_skipped += 1
                    _dbg("OMITIDO-ST")
                    continue

                # Tarjeta Mercado Pago: la procesa _fetch_tarjeta_mp (cuotas).
                if pay_type == "credit_card" and str(payment.get("issuer_id")) == _TARJETA_MP_ISSUER:
                    _dbg("TARJETA-MP")
                    continue

                # Excluir pagos con tarjeta de crédito: esos cargos ya aparecen
                # en el resumen de la tarjeta y se importan vía PDF.
                if pay_type == "credit_card":
                    cc_skipped += 1
                    _dbg("OMITIDO-CC")
                    if debug:
                        card = payment.get("card") or {}
                        log_fn(
                            f"           card: method={payment.get('payment_method_id')}"
                            f" last4={card.get('last_four_digits')}"
                            f" first6={card.get('first_six_digits')}"
                            f" holder={(card.get('cardholder') or {}).get('name')}"
                            f" cuotas={payment.get('installments')}"
                            f" desc={(payment.get('description') or '')[:60]}"
                            f" stmt={payment.get('statement_descriptor')}"
                            f" approved={(payment.get('date_approved') or '')[:19]}"
                        )
                    continue

                # partition_transfer: aparece en ambas queries (payer=user, collector=user).
                # Es siempre "main account → Reserva" (egreso). Capturar en la query
                # de payer (sign=+1) y diferir en la de collector para no duplicar.
                if op_type == "partition_transfer" and sign == -1:
                    _dbg("DEFER-OUT")
                    continue

                # account_fund en payer query: diferir solo si el ID apareció en la
                # collector query (= depósito propio, payer==collector==user).
                # Si NO está en deposit_ids → retiro a CBU externa → capturar como egreso.
                if op_type == "account_fund" and sign == +1:
                    if deposit_ids is None or pid in deposit_ids:
                        _dbg("DEFER-IN")
                        continue
                    _dbg("RETIRO-CBU")  # externo → cae al procesamiento normal

                if pid and pid in existing_ids:
                    skipped += 1
                    _dbg("YA-EXISTE")
                    continue

                mov, drop_reason = self._payment_to_movimiento(payment, sign)
                if mov:
                    movs.append(mov)
                    if pid:
                        existing_ids.add(pid)
                    _dbg("NUEVO")
                else:
                    # Siempre visible (no solo en debug) para no perder drops silenciosos.
                    log_fn(
                        f"  [!] SIN-DATOS id={pid} {fecha_dbg} amt={amount} "
                        f"op={op_type} motivo={drop_reason}"
                    )
                    _dbg("SIN-DATOS")

            total  = data.get("paging", {}).get("total", 0)
            offset += len(results)
            if offset >= total or len(results) < _PAGE_SIZE:
                break

        cc_note  = f", {cc_skipped} tarjeta crédito omitidos"  if cc_skipped  else ""
        rej_note = f", {rej_skipped} rechazados/cancelados"    if rej_skipped else ""
        log_fn(f"  → {len(movs)} nuevos ({skipped} ya existían{cc_note}{rej_note})")
        return movs, skipped, af_ids_seen

    # ── Conversión de pagos ───────────────────────────────────────────────────

    def _payment_to_movimiento(
        self, p: dict, sign: int
    ) -> tuple[Optional[MovimientoRaw], str]:
        """
        Convierte un objeto payment de la API en un único MovimientoRaw.

        sign = +1  → egreso  (user pagó  → monto positivo en nuestra convención)
        sign = -1  → ingreso (user cobró → monto negativo)

        Devuelve (movimiento, "") en caso de éxito,
        o (None, motivo) cuando el pago no puede convertirse.
        """
        try:
            # Usar date_created (momento de la transacción, lo que muestra la app MP).
            # date_approved es la fecha de liquidación: para tarjeta prepaga es T+1,
            # lo que desplazaba la fecha un día hacia adelante.
            fecha_str = (p.get("date_created") or p.get("date_approved") or "")[:10]
            if not fecha_str or len(fecha_str) < 10:
                return None, "sin_fecha"

            monto = float(p.get("transaction_amount", 0))
            if monto <= 0:
                return None, f"monto={monto}"

            # Reserva: el signo sale de la dirección real (origen/destino), no de
            # la query — partition_transfer aparece igual en las dos.
            if p.get("operation_type") == "partition_transfer":
                rdir, _, _ = _reserva_info(p)
                if rdir:
                    sign = -1 if rdir == "desde" else +1

            moneda      = "USD" if p.get("currency_id") == "USD" else "ARS"
            monto_final = round(monto * sign, 2)

            desc = self._build_description(p, sign)
            if not desc:
                return None, "sin_descripcion"

            raw_data = self._build_raw_data(p, sign)
            return MovimientoRaw(
                fuente      = "mercadopago",
                fecha       = fecha_str,
                descripcion = desc,
                monto       = monto_final,
                moneda      = moneda,
                raw_data    = raw_data,
            ), ""
        except Exception as exc:
            logger.warning("[mp] Error convirtiendo payment id=%s: %s", p.get("id"), exc)
            return None, f"excepcion: {exc}"

    def _build_raw_data(self, p: dict, sign: int = +1) -> dict:
        """Construye el diccionario raw_data con todos los campos relevantes."""
        raw_data: dict = {
            "payment_id":      p.get("id"),
            "status":          p.get("status"),
            "operation_type":  p.get("operation_type"),
            "payment_method":  p.get("payment_method_id"),
            "payment_type_id": p.get("payment_type_id"),
            "installments":    p.get("installments"),
            "status_detail":   p.get("status_detail"),
            "collector_id":    p.get("collector_id"),
        }

        if p.get("operation_type") == "partition_transfer":
            rdir, rid, rname = _reserva_info(p)
            if rdir:
                raw_data["reserva_dir"]    = rdir
                raw_data["reserva_id"]     = rid
                raw_data["reserva_nombre"] = rname

        # Para ingresos (sign=-1): guardar datos del pagador
        if sign == -1:
            payer = p.get("payer") or {}
            first = (payer.get("first_name") or "").strip()
            last  = (payer.get("last_name")  or "").strip()
            nick  = (payer.get("nickname")   or "").strip()
            email = (payer.get("email")      or "").strip()
            payer_name = f"{first} {last}".strip() or nick
            if payer_name:
                raw_data["payer_name"]  = payer_name
            if email:
                raw_data["payer_email"] = email

        # Descriptor en extracto bancario (útil para identificar el comercio)
        stmt_desc = (p.get("statement_descriptor") or "").strip()
        if stmt_desc:
            raw_data["statement_descriptor"] = stmt_desc

        # Punto de interacción (QR/POS)
        poi = p.get("point_of_interaction") or {}
        poi_type = poi.get("type", "")
        if poi_type:
            raw_data["poi_type"] = poi_type
            biz = poi.get("business_info") or {}
            poi_name = (biz.get("sub_unit") or biz.get("unit") or "").strip()
            if poi_name:
                raw_data["poi_name"] = poi_name

        # Usuario default (Q2)
        default_usuario = getattr(self, "_default_usuario", "")
        if default_usuario:
            raw_data["usuario"] = default_usuario

        return raw_data

    async def _enrich_transfer_names(
        self,
        client: httpx.AsyncClient,
        movimientos: list[MovimientoRaw],
        log_fn,
    ) -> None:
        """Resuelve nombres de receptores en transferencias salientes (best-effort).

        Para cada movimiento cuya descripción tiene el patrón "[id:NNNNN]" (generado
        por _build_description_base para money_transfer egresos), llama a
        GET /v1/users/{collector_id} y, si devuelve un nombre, lo incorpora:
          "Transferencia: Alquiler [id:123]" → "Juan Pérez — Transferencia: Alquiler"
        Si la llamada falla (403, 404, error de red), la descripción queda sin cambios.
        """
        to_enrich: list[tuple[MovimientoRaw, int, str]] = []
        unique_ids: set[int] = set()
        for mov in movimientos:
            if not mov.raw_data or mov.monto <= 0:
                continue
            if mov.raw_data.get("operation_type") != "money_transfer":
                continue
            collector_id = mov.raw_data.get("collector_id")
            if not collector_id:
                continue
            m = _TRANSFER_ID_RE.match(mov.descripcion or "")
            if not m:
                continue
            cid = int(collector_id)
            to_enrich.append((mov, cid, m.group(1)))
            unique_ids.add(cid)

        if not to_enrich:
            return

        name_cache: dict[int, str] = {}
        for cid in unique_ids:
            try:
                resp = await client.get(f"{_BASE}/v1/users/{cid}")
                if resp.status_code == 200:
                    data  = resp.json()
                    first = (data.get("first_name") or "").strip()
                    last  = (data.get("last_name")  or "").strip()
                    name  = f"{first} {last}".strip() or (data.get("nickname") or "").strip()
                    if name:
                        name_cache[cid] = name
            except Exception:
                pass  # best-effort; descripción queda con [id:xxx]

        if not name_cache:
            return

        log_fn(f"  → {len(name_cache)} nombre(s) de receptor MP resueltos")
        for mov, cid, base_label in to_enrich:
            name = name_cache.get(cid)
            if name:
                mov.descripcion = f"{name} — {base_label}"

    async def _retroactive_enrich_transfers(self, client: httpx.AsyncClient, log_fn) -> None:
        """
        Busca en la DB movimientos_raw de MP con '[id:NNN]' en la descripción
        (aún sin nombre resuelto) y actualiza descripcion en movimientos_raw y gastos.
        Respeta descripcion_editada: no sobreescribe ediciones manuales del usuario.
        """
        from scrapers_db import get_unresolved_transfer_descriptions, update_transfer_description

        candidates = get_unresolved_transfer_descriptions("mercadopago")
        if not candidates:
            return

        to_update: list[tuple[int, Optional[int], int, str]] = []  # (raw_id, gasto_id, cid, base_label)
        unique_ids: set[int] = set()
        for row in candidates:
            m = _TRANSFER_ID_RE.match(row["descripcion"] or "")
            if not m:
                continue
            try:
                raw = json.loads(row["raw_data"] or "{}")
            except Exception:
                continue
            if raw.get("operation_type") != "money_transfer":
                continue
            cid_raw = raw.get("collector_id")
            if not cid_raw:
                continue
            cid = int(cid_raw)
            to_update.append((row["id"], row["gasto_id"], cid, m.group(1)))
            unique_ids.add(cid)

        if not to_update:
            return

        name_cache: dict[int, str] = {}
        for cid in unique_ids:
            try:
                resp = await client.get(f"{_BASE}/v1/users/{cid}")
                if resp.status_code == 200:
                    data  = resp.json()
                    first = (data.get("first_name") or "").strip()
                    last  = (data.get("last_name")  or "").strip()
                    name  = f"{first} {last}".strip() or (data.get("nickname") or "").strip()
                    if name:
                        name_cache[cid] = name
            except Exception:
                pass

        if not name_cache:
            return

        updated = 0
        for raw_id, gasto_id, cid, base_label in to_update:
            name = name_cache.get(cid)
            if name:
                update_transfer_description(raw_id, gasto_id, f"{name} — {base_label}")
                updated += 1

        if updated:
            log_fn(f"  → {updated} transferencia(s) existente(s) actualizadas con nombre del receptor")

    async def _fetch_tarjeta_mp(
        self,
        client: httpx.AsyncClient,
        user_id: int,
        existing_ids: set,
        cierre_cfg,
        log_fn,
    ) -> tuple[list, Optional[tuple]]:
        """
        Compras con la Tarjeta Mercado Pago → fuente `tarjeta_mp`, una fila por
        cuota ya vencida: «<desc> CUOTA 01/02» con fecha = compra + (i-1) meses,
        id `{payment_id}_c{i}` (dedup). Monto = lo realmente cobrado
        (transaction_details: installment_amount / total_paid_amount, ya con
        descuentos); la última cuota absorbe el redondeo. Las cuotas futuras se
        emiten en el run del mes que les toca (la búsqueda mira 25 meses), así
        el widget de cuotas pendientes las proyecta igual que las de los PDF.

        Devuelve (movimientos nuevos, (consumo_ars, 0.0) del período abierto)
        o ([], None) si no hay compras con la tarjeta.
        """
        today = datetime.now(_ART).date()
        since = (datetime.now(timezone.utc) - timedelta(days=31 * _TARJETA_MP_MESES))
        until = datetime.now(timezone.utc)
        payments: list = []
        offset = 0
        try:
            while True:
                resp = await client.get(f"{_BASE}/v1/payments/search", params={
                    "payer.id":        user_id,
                    "payment_type_id": "credit_card",
                    "issuer_id":       _TARJETA_MP_ISSUER,
                    "range":           "date_created",
                    "begin_date":      since.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                    "end_date":        until.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                    "sort":            "date_created",
                    "criteria":        "desc",
                    "limit":           _PAGE_SIZE,
                    "offset":          offset,
                })
                if resp.status_code != 200:
                    log_fn(f"Tarjeta MP: búsqueda status {resp.status_code}")
                    return [], None
                data = resp.json()
                res  = data.get("results") or []
                payments += res
                offset += len(res)
                if not res or offset >= (data.get("paging") or {}).get("total", 0):
                    break
        except Exception as exc:
            log_fn(f"Tarjeta MP: error buscando pagos — {exc}")
            return [], None

        # Sólo compras de la tarjeta, aprobadas (los filtros de la API se
        # vuelven a chequear por si los ignorara).
        payments = [
            p for p in payments
            if str(p.get("issuer_id")) == _TARJETA_MP_ISSUER
            and p.get("payment_type_id") == "credit_card"
            and p.get("status") == "approved"
        ]
        if not payments:
            return [], None

        from db import ensure_cuenta_tarjeta_mp
        if ensure_cuenta_tarjeta_mp(_TARJETA_MP_FUENTE, _TARJETA_MP_NOMBRE):
            log_fn(f"Tarjeta MP: cuenta «{_TARJETA_MP_NOMBRE}» creada")

        inicio = _inicio_periodo_tarjeta(today, cierre_cfg)
        nuevos: list = []
        consumo = 0.0
        self.tarjeta_movs = []          # cuotas que forman el consumo abierto
        for p in payments:
            fecha_compra = (p.get("date_created") or "")[:10]
            try:
                f0 = date.fromisoformat(fecha_compra)
            except ValueError:
                continue
            n     = max(int(p.get("installments") or 1), 1)
            td    = p.get("transaction_details") or {}
            total = float(td.get("total_paid_amount") or p.get("transaction_amount") or 0)
            cuota = float(td.get("installment_amount") or 0) or round(total / n, 2)
            # Título de la compra (ej. el artículo de ML) o el descriptor del
            # resumen (ej. MERPAGO*MERCADOLIBRE); poi_name sería "checkout_on".
            base  = ((p.get("description") or "").strip()
                     or (p.get("statement_descriptor") or "").strip()
                     or _TARJETA_MP_NOMBRE)
            for i in range(1, n + 1):
                fecha_i = _sumar_meses(f0, i - 1)
                if fecha_i > today:
                    break
                monto_i = cuota if i < n else round(total - cuota * (n - 1), 2)
                if fecha_i > inicio:
                    consumo += monto_i
                    self.tarjeta_movs.append([
                        fecha_i.isoformat(), round(monto_i, 2),
                        "USD" if p.get("currency_id") == "USD" else "ARS",
                        f"{base} CUOTA {i:02d}/{n:02d}" if n > 1 else base,
                    ])
                uid = f"{p.get('id')}_c{i}"
                if uid in existing_ids:
                    continue
                desc = f"{base} CUOTA {i:02d}/{n:02d}" if n > 1 else base
                raw  = self._build_raw_data(p, +1)
                raw.update({"payment_id": uid, "cuota": i, "cuotas": n,
                            "tarjeta_last4": (p.get("card") or {}).get("last_four_digits")})
                nuevos.append(MovimientoRaw(
                    fuente      = _TARJETA_MP_FUENTE,
                    fecha       = fecha_i.isoformat(),
                    descripcion = desc,
                    monto       = round(monto_i, 2),
                    moneda      = "USD" if p.get("currency_id") == "USD" else "ARS",
                    raw_data    = raw,
                ))
                existing_ids.add(uid)
        log_fn(
            f"Tarjeta MP: {len(payments)} compra(s), {len(nuevos)} cuota(s) nuevas; "
            f"consumo del período (desde {inicio + timedelta(days=1):%d/%m}) ${consumo:,.2f}"
        )
        for m in nuevos:
            log_fn(f"  [tmp] {m.fecha}  {m.descripcion[:50]:<50} {m.monto:>12,.2f}")
        return nuevos, (round(consumo, 2), 0.0)

    async def _retroactive_fix_reservas(self, client: httpx.AsyncClient, log_fn) -> None:
        """
        Corrige los movimientos de Reserva guardados antes de leer la dirección
        real: consulta cada pago y, si el signo o la descripción no coinciden,
        los arregla en movimientos_raw y en el gasto vinculado. Guarda
        reserva_dir/id/nombre en raw_data, así cada movimiento se revisa una vez.
        """
        from scrapers_db import get_unverified_reserva_raws, fix_reserva_movimiento

        rows = get_unverified_reserva_raws("mercadopago")
        if not rows:
            return
        fixed = verified = 0
        for row in rows:
            try:
                raw = json.loads(row["raw_data"] or "{}")
            except Exception:
                continue
            pid = raw.get("payment_id")
            if not pid:
                continue
            try:
                resp = await client.get(f"{_BASE}/v1/payments/{pid}")
            except Exception as exc:
                log_fn(f"  Reserva: error consultando pago {pid} — {exc}")
                continue
            if resp.status_code != 200:
                log_fn(f"  Reserva: pago {pid} status {resp.status_code}")
                continue
            p = resp.json()
            rdir, rid, rname = _reserva_info(p)
            if not rdir:
                log_fn(f"  Reserva: pago {pid} sin origen/destino claro — sin cambios")
                continue
            sign      = -1 if rdir == "desde" else +1
            monto_old = float(row["monto"])
            monto_new = round(abs(monto_old) * sign, 2)
            desc_new  = _reserva_desc(p, sign)
            raw.update({"reserva_dir": rdir, "reserva_id": rid, "reserva_nombre": rname})
            changed = monto_new != monto_old or desc_new != row["descripcion"]
            fix_reserva_movimiento(
                row["id"], row["gasto_id"], monto_new, desc_new, json.dumps(raw),
                update_amount=changed,
            )
            verified += 1
            if changed:
                fixed += 1
                log_fn(
                    f"  Reserva corregida {row['fecha']}: «{row['descripcion']}» {monto_old:,.2f} "
                    f"→ «{desc_new}» {monto_new:,.2f}"
                )
        log_fn(f"Reservas: {verified} movimiento(s) verificados, {fixed} actualizados")

    def _build_description_base(self, p: dict, sign: int = +1) -> str:
        """
        Construye la descripción base sin sufijo de cuotas.

        Reglas explícitas (primer match gana):
          1. partition_transfer       → "Transferencia desde/hacia Reserva"
          2. account_fund             → "Depósito bancario"
          3. account_money+transfer   → "{sender} — Transferencia: {reason}" (sign=-1)
                                        "Transferencia: {reason}" (sign=+1)
          4. account_money+regular    → reason directo (si no es código técnico)
          5. Resto                    → lógica genérica: poi_name / merchant / reason /
                                        stmt_desc / op_label / "MercadoPago"
        """
        pay_type    = p.get("payment_type_id", "")
        op_type     = p.get("operation_type", "")
        _raw_reason = (p.get("reason") or p.get("description") or "").strip()

        # ── Helper: nombre del pagador (disponible en collector query, sign=-1) ──
        def _payer_name() -> str:
            payer = p.get("payer") or {}
            first = (payer.get("first_name") or "").strip()
            last  = (payer.get("last_name")  or "").strip()
            nick  = (payer.get("nickname")   or "").strip()
            email = (payer.get("email")      or "").strip()
            return f"{first} {last}".strip() or nick or email

        # ── Regla 1: partition_transfer ────────────────────────────────────────
        if op_type == "partition_transfer":
            return _reserva_desc(p, sign)

        # ── Regla 2: depósito bancario o retiro a CBU (account_fund) ─────────────
        if op_type == "account_fund":
            if sign == +1:
                return "Retiro a CBU"
            return "Depósito bancario"

        # ── Regla 3: transferencia entre cuentas MP ────────────────────────────
        if pay_type == "account_money" and op_type == "money_transfer":
            label = f"Transferencia: {_raw_reason}" if _raw_reason else "Transferencia"
            if sign == -1:
                sender = _payer_name()
                return f"{sender} — {label}" if sender else label
            collector_id = p.get("collector_id") or ""
            suffix = f" [id:{collector_id}]" if collector_id else ""
            return f"{label}{suffix}"

        # ── Regla 3: pago regular con billetera → reason directo ───────────────
        if pay_type == "account_money" and op_type == "regular_payment":
            if _raw_reason and _raw_reason not in _TECHNICAL_CODES:
                return _raw_reason
            # reason vacío o código técnico → caer a lógica genérica abajo

        # ── Lógica genérica para otros tipos (QR/POS, e-commerce, etc.) ────────

        # Nombre del pagador (solo para ingresos no cubiertos por reglas anteriores)
        payer_name = ""
        if sign == -1:
            payer = p.get("payer") or {}
            first = (payer.get("first_name") or "").strip()
            last  = (payer.get("last_name")  or "").strip()
            nick  = (payer.get("nickname")   or "").strip()
            payer_name = f"{first} {last}".strip() or nick

        # Nombre del negocio desde el punto de interacción (QR/POS)
        poi_name = ""
        try:
            biz      = (p.get("point_of_interaction") or {}).get("business_info") or {}
            poi_name = (biz.get("sub_unit") or biz.get("unit") or "").strip()
        except Exception:
            pass

        # Nombre del ítem en additional_info (filtrar códigos técnicos)
        merchant = ""
        try:
            items = (p.get("additional_info") or {}).get("items") or []
            if items:
                candidate = (items[0].get("title") or "").strip()
                if candidate and candidate not in _TECHNICAL_CODES:
                    merchant = candidate
        except Exception:
            pass

        # Razón textual (descartar si es código técnico)
        reason = _raw_reason if (" " in _raw_reason and _raw_reason not in _TECHNICAL_CODES) else ""

        # Descriptor en extracto bancario
        stmt_desc = (p.get("statement_descriptor") or "").strip()

        # Etiqueta del tipo de operación
        op_label = {
            "regular_payment":    "Pago",
            "money_transfer":     "Transferencia",
            "recurring_payment":  "Pago recurrente",
            "account_fund":       "Carga de saldo",
            "investment":         "Inversión",
            "pos_payment":        "Pago QR",
            "checkout_pro":       "Compra online",
            "checkout_on":        "Compra online",
            "money_outflows":     "Transferencia saliente",
            "money_release":      "Liberación de fondos",
            "partition_transfer": "Transferencia interna",
        }.get(op_type, "")

        # Para ingresos: anteponer nombre del pagador
        if payer_name:
            extra = poi_name or merchant or reason or stmt_desc or op_label or ""
            return f"{payer_name} — {extra}" if extra else payer_name

        # Para egresos: mejor nombre comercial disponible
        best_name = poi_name or merchant or ""
        if best_name and reason and best_name.lower() not in reason.lower():
            return f"{best_name} — {reason}"
        if best_name:
            return best_name
        if reason:
            return reason
        if stmt_desc:
            return stmt_desc
        if op_label:
            return op_label
        return "MercadoPago"

    def _build_description(self, p: dict, sign: int = +1) -> str:
        """Descripción completa; agrega sufijo "(N cuotas)" si aplica."""
        base         = self._build_description_base(p, sign)
        installments = int(p.get("installments", 1) or 1)
        # Los pagos CC ya son excluidos antes de llegar aquí; este sufijo aplica
        # a cuotas de otros medios (débito diferido, etc.) si existieran.
        if installments > 1:
            base += f" ({installments} cuotas)"
        return base

    # ── Settlement report (transferencias a CBU externo) ─────────────────────

    async def _fetch_settlement_report(
        self,
        client: httpx.AsyncClient,
        since_date: date,
        until_date: date,
        existing_ids: set,
        log_fn,
        debug: bool = False,
        stale_hours: int = 1,
    ) -> list[MovimientoRaw]:
        """
        Descarga el settlement report de MP para capturar retiros a CVU/CBU externo.

        Estrategia "generar hoy, usar mañana":
          1. GET /list → descargar el reporte más reciente disponible (0 s de espera).
          2. POST para solicitar un reporte nuevo de los últimos 10 días, pero solo si
             el reporte más reciente NO es de hoy (evita generar múltiples reportes —
             y múltiples notificaciones por mail — cuando el scraper corre varias veces
             el mismo día).

        El dedup por existing_ids maneja cualquier solapamiento entre reportes consecutivos.
        Si el token no tiene permiso (401/403) se loguea y se devuelve lista vacía.
        """
        _URL = f"{_BASE}/v1/account/settlement_report"

        # ── Paso 0: asegurar que EXTERNAL_REFERENCE esté en la config ───────────
        await self._ensure_settlement_config(client, _URL, log_fn)

        # ── Paso 1: usar el reporte existente más reciente ────────────────────
        rpt_data, latest_dt = await self._download_latest_settlement(
            client, _URL, log_fn
        )
        result = []
        if rpt_data is not None:
            result = self._parse_settlement_csv(rpt_data, existing_ids, log_fn, debug)

        # ── Paso 2: solicitar reporte nuevo si el existente supera el umbral ──
        # Las transferencias a CBU externo solo aparecen en el settlement report,
        # no en /v1/payments/search. El umbral (stale_hours) es configurable desde
        # la UI del scraper (campo "settlement_stale_hours", default 1h).
        now_art = datetime.now(_ART)
        if latest_dt is None or (now_art - latest_dt).total_seconds() > stale_hours * 3600:
            await self._request_settlement_report(client, _URL, log_fn)
        else:
            age_min = int((now_art - latest_dt).total_seconds() / 60)
            log_fn(f"Settlement report: reporte de hace {age_min} min, no se solicita nuevo (umbral {stale_hours}h)")

        return result

    async def _ensure_settlement_config(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        log_fn,
    ) -> None:
        """
        Asegura que EXTERNAL_REFERENCE esté en las columnas del settlement report
        y que notifier_emails esté vacío (para evitar emails cada vez que se genera).
        GET config → si todo está bien, no hace nada. Si falta algo, hace PUT.
        El campo `scheduled` es read-only y se omite del PUT.
        """
        config_url = f"{base_url}/config"
        try:
            resp = await client.get(config_url)
            if resp.status_code != 200:
                return
            config  = resp.json() or {}
            columns = config.get("columns") or []
            has_ext_ref    = any(c.get("key") == "EXTERNAL_REFERENCE" for c in columns)
            has_emails     = bool(config.get("notifier_emails"))
            if has_ext_ref and not has_emails:
                return  # ya configurado correctamente, nada que hacer
            changes = []
            if not has_ext_ref:
                config["columns"] = columns + [{"key": "EXTERNAL_REFERENCE"}]
                changes.append("agregado EXTERNAL_REFERENCE")
            if has_emails:
                config["notifier_emails"] = []
                changes.append("notifier_emails vaciado")
            config.pop("scheduled", None)  # read-only, no enviar en PUT
            put = await client.put(config_url, json=config)
            if put.status_code == 200:
                log_fn(f"Settlement report: config actualizada — {', '.join(changes)}")
            else:
                log_fn(f"Settlement report: no se pudo actualizar config ({put.status_code})")
        except Exception as exc:
            log_fn(f"Settlement report: error actualizando config — {exc}")

    async def _request_settlement_report(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        log_fn,
    ) -> None:
        """Solicita un nuevo settlement report de los últimos 10 días sin esperar resultado."""
        today_art = datetime.now(_ART).date()
        win_since = today_art - timedelta(days=9)
        since_utc = datetime(
            win_since.year, win_since.month, win_since.day, 0, 0, 0, tzinfo=_ART
        ).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        until_utc = datetime(
            today_art.year, today_art.month, today_art.day, 23, 59, 59, tzinfo=_ART
        ).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        log_fn("Settlement report: solicitando nuevo reporte (disponible en próxima ejecución) …")
        try:
            resp = await client.post(
                base_url, json={"begin_date": since_utc, "end_date": until_utc},
            )
        except Exception as exc:
            log_fn(f"Settlement report: error solicitando nuevo — {exc}")
            return

        if resp.status_code in (401, 403):
            log_fn(f"Settlement report: sin permiso para solicitar ({resp.status_code})")
        elif resp.status_code in (200, 201, 202, 203):
            rdata     = resp.json() if resp.text else {}
            report_id = rdata.get("id") or rdata.get("file_name") or "?"
            log_fn(f"Settlement report: nuevo solicitado id={report_id}")
        else:
            log_fn(f"Settlement report: POST status {resp.status_code}")

    async def _download_latest_settlement(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        log_fn,
    ) -> tuple[Optional[bytes], Optional[datetime]]:
        """
        Consulta la lista de reportes y descarga el más reciente si existe.
        Devuelve (raw_bytes, datetime_created_art) o (None, None).
        El datetime se usa para decidir si hay que generar uno nuevo
        (comparando con un umbral de horas, no solo la fecha).
        """
        try:
            list_resp = await client.get(f"{base_url}/list")
            if list_resp.status_code != 200:
                return None, None
            reports = [
                r for r in (list_resp.json() or [])
                if str(r.get("file_name") or "").strip()
            ]
            if not reports:
                return None, None
            reports.sort(key=lambda r: r.get("date_created") or "", reverse=True)
            latest   = reports[0]
            rpt_file = str(latest["file_name"]).strip()

            # Parsear timestamp completo para comparar con umbral de horas
            rpt_dt: Optional[datetime] = None
            raw_dt = (latest.get("date_created") or "").strip()
            if raw_dt:
                try:
                    rpt_dt = datetime.fromisoformat(raw_dt.replace("Z", "+00:00"))
                    if rpt_dt.tzinfo is None:
                        rpt_dt = rpt_dt.replace(tzinfo=timezone.utc)
                    rpt_dt = rpt_dt.astimezone(_ART)
                except ValueError:
                    pass

            log_fn(f"Settlement report: usando existente {rpt_file} ({raw_dt[:16]})")
            csv_bytes = await self._download_settlement_file(client, base_url, rpt_file, log_fn)
            return csv_bytes, rpt_dt
        except Exception as exc:
            log_fn(f"Settlement report: error consultando lista — {exc}")
            return None, None

    async def _download_settlement_file(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        file_name: str,
        log_fn,
    ) -> Optional[bytes]:
        """Descarga un archivo de reporte por nombre. Devuelve bytes o None."""
        try:
            dl = await client.get(f"{base_url}/{file_name}", timeout=60)
            if dl.status_code == 200:
                log_fn(f"Settlement report: descargando {file_name} …")
                return dl.content
            log_fn(f"Settlement report: download status {dl.status_code}")
        except Exception as exc:
            log_fn(f"Settlement report: error descargando — {exc}")
        return None

    @staticmethod
    def _settlement_bytes_to_rows(data: bytes) -> list[dict]:
        """
        Convierte el contenido del settlement report a lista de dicts con las
        mismas claves que el CSV (columnas en mayúsculas).
        MP devuelve a veces CSV con separador ";" y a veces xlsx binario.
        Detección: si empieza con PK (magic bytes de ZIP/xlsx) → openpyxl.
        """
        if data[:2] == b"PK":
            import openpyxl
            # MP cambió el xlsx a encabezados en español; mapeamos a los nombres
            # en inglés que espera _parse_settlement_csv.
            _COL_MAP = {
                "FECHA DE ORIGEN":                              "TRANSACTION_DATE",
                "NÚMERO DE IDENTIFICACIÓN":                     "EXTERNAL_REFERENCE",
                "ID DE OPERACIÓN EN MERCADO PAGO":              "SOURCE_ID",
                "TIPO DE MEDIO DE PAGO":                        "PAYMENT_METHOD_TYPE",
                "MEDIO DE PAGO":                                "PAYMENT_METHOD",
                "TIPO DE OPERACIÓN":                            "TRANSACTION_TYPE",
                "VALOR DE LA COMPRA":                           "TRANSACTION_AMOUNT",
                "MONEDA":                                       "TRANSACTION_CURRENCY",
                "COMISIONES + IVA":                             "FEE_AMOUNT",
                "MONTO NETO DE LA OPERACIÓN":                   "SETTLEMENT_NET_AMOUNT",
                "DATOS EXTRA":                                  "METADATA",
                "IMPUESTOS COBRADOS POR RETENCIONES DE IIBB":   "TAXES_AMOUNT",
                "DETALLE DE LA VENTA":                          "DESCRIPTION",
                "NÚMERO DE IDENTIFICACIÓN DEL PAGADOR":         "PAYER_ID_NUMBER",
                "PAGADOR":                                      "PAYER_NAME",
                "BANCO DE ORIGEN":                              "POI_BANK_NAME",
            }
            # TRANSACTION_TYPE values also changed to Spanish
            _TYPE_MAP = {
                "Pago aprobado":            "SETTLEMENT",
                "Devolución":               "REFUND",
                "Contracargo":              "CHARGEBACK",
                "Retiro":                   "WITHDRAWAL",
                "Retiro cancelado":         "WITHDRAWAL_CANCEL",
                "Retención":                "TAX_WITHHELD",
                "Tarjeta de crédito":       "SETTLEMENT",
                "Tarjeta de débito":        "SETTLEMENT",
            }
            wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            ws = wb.active
            rows_iter = ws.iter_rows(values_only=True)
            raw_headers = [str(h).strip() if h is not None else "" for h in next(rows_iter, [])]
            headers = [_COL_MAP.get(h, h) for h in raw_headers]
            result = []
            for row in rows_iter:
                d = {
                    headers[i]: (str(v).strip() if v is not None else "")
                    for i, v in enumerate(row)
                    if i < len(headers)
                }
                tt = d.get("TRANSACTION_TYPE", "")
                d["TRANSACTION_TYPE"] = _TYPE_MAP.get(tt, tt)
                result.append(d)
            wb.close()
            return result
        # CSV con separador ";"
        text = data.decode("utf-8", errors="replace")
        return list(csv_mod.DictReader(io.StringIO(text), delimiter=";"))

    def _parse_settlement_csv(  # noqa: C901 (long but linear)
        self,
        csv_text: bytes,
        existing_ids: set,
        log_fn,
        debug: bool = False,
    ) -> list[MovimientoRaw]:
        """
        Parsea el CSV del settlement report usando TODAS las columnas del glosario oficial.

        Separador: ";"
        Columnas usadas: todas las documentadas, con prioridad a DESCRIPTION y PAYER_NAME
        para construir descripciones legibles.

        TRANSACTION_TYPE según glosario:
          SETTLEMENT        → pago aprobado (sign determina egreso/ingreso)
          REFUND            → devolución de dinero (ingreso)
          CHARGEBACK        → contracargo (ingreso)
          DISPUTE           → reclamo (ingreso o egreso según sign)
          WITHDRAWAL        → retiro a cuenta bancaria (egreso)
          WITHDRAWAL_CANCEL → retiro cancelado (ingreso — dinero que vuelve)
          PAYOUT            → extracción de efectivo en ATM (egreso)
          PAYOUTS           → variante argentina de WITHDRAWAL (egreso)

        SOURCE_ID con 13+ dígitos = ID interno MP (timestamp ms), no payment_id.
        Suelen ser intereses de Mercado Crédito. Se agregan filas con mismo SOURCE_ID
        para evitar importar parciales del mismo rendimiento.

        Dedup: SOURCE_IDs ya en existing_ids se omiten.
        """
        # TRANSACTION_TYPE → clasificación
        _WITHDRAWAL_TYPES = frozenset({
            "PAYOUTS", "PAYOUT", "WITHDRAWAL", "MONEY_TRANSFER_WITHDRAWAL",
        })
        _REFUND_TYPES   = frozenset({"REFUND", "CHARGEBACK"})
        _CANCEL_TYPES   = frozenset({"WITHDRAWAL_CANCEL"})
        _EMPTY_METADATA = frozenset({"[{}]", "{}", "[]", ""})

        movs:    list[MovimientoRaw] = []
        skipped: int = 0

        # ── Pre-leer y agregar filas con mismo SOURCE_ID ──────────────────────
        # Varios SOURCE_IDs de 13 dígitos (rendimientos) aparecen en múltiples
        # filas con montos parciales. Los sumamos para importar el total correcto.
        try:
            raw_rows = self._settlement_bytes_to_rows(csv_text)
        except Exception as exc:
            log_fn(f"Settlement report: error leyendo archivo — {exc}")
            return []

        # Agrupar: clave = source_id si no vacío, sino posición en la lista
        aggregated: dict = {}
        for i, row in enumerate(raw_rows):
            sid = (row.get("SOURCE_ID") or "").strip()
            key = sid if sid else f"__row_{i}"
            if key in aggregated:
                aggregated[key]["amount"] += _safe_float(
                    row.get("TRANSACTION_AMOUNT", "0")
                )
                aggregated[key]["net_amt"] += _safe_float(
                    row.get("SETTLEMENT_NET_AMOUNT", "0")
                )
            else:
                aggregated[key] = {
                    "row":    row,
                    "amount": _safe_float(row.get("TRANSACTION_AMOUNT", "0")),
                    "net_amt": _safe_float(row.get("SETTLEMENT_NET_AMOUNT", "0")),
                }

        try:
            for key, agg in aggregated.items():
                row     = agg["row"]
                amount  = agg["amount"]
                net_amt = agg["net_amt"]

                # ── Leer todas las columnas del glosario ─────────────────────
                tx_type    = (row.get("TRANSACTION_TYPE")    or "").strip().upper()
                source_id  = (row.get("SOURCE_ID")           or "").strip()
                ext_ref    = (row.get("EXTERNAL_REFERENCE")  or "").strip()
                date_str   = (row.get("TRANSACTION_DATE")    or "")[:10]
                currency   = (row.get("TRANSACTION_CURRENCY") or "ARS").strip()
                description= (row.get("DESCRIPTION")         or "").strip()
                payer_name = (row.get("PAYER_NAME")          or "").strip()
                payer_id_t = (row.get("PAYER_ID_TYPE")       or "").strip()
                payer_id_n = (row.get("PAYER_ID_NUMBER")     or "").strip()
                pay_method = (row.get("PAYMENT_METHOD")      or "").strip()
                pay_mtype  = (row.get("PAYMENT_METHOD_TYPE") or "").strip()
                poi_bank   = (row.get("POI_BANK_NAME")       or "").strip()
                poi_wallet = (row.get("POI_WALLET_NAME")     or "").strip()
                store_name = (row.get("STORE_NAME")          or "").strip()
                store_id   = (row.get("STORE_ID")            or "").strip()
                pos_name   = (row.get("POS_NAME")            or "").strip()
                pos_id     = (row.get("POS_ID")              or "").strip()
                order_id   = (row.get("ORDER_ID")            or "").strip()
                pack_id    = (row.get("PACK_ID")             or "").strip()
                ship_id    = (row.get("SHIPPING_ID")         or "").strip()
                installm   = (row.get("INSTALLMENTS")        or "").strip()
                franchise  = (row.get("FRANCHISE")           or "").strip()
                last4      = (row.get("LAST_FOUR_DIGITS")    or "").strip()
                bus_unit   = (row.get("BUSINESS_UNIT")       or "").strip()
                sub_unit   = (row.get("SUB_UNIT")            or "").strip()
                fee_amt    = _safe_float(row.get("FEE_AMOUNT",            "0"))
                real_amt   = _safe_float(row.get("REAL_AMOUNT",           "0"))
                coupon     = _safe_float(row.get("COUPON_AMOUNT",         "0"))
                mkp_fee    = _safe_float(row.get("MKP_FEE_AMOUNT",        "0"))
                tax_amt    = _safe_float(row.get("TAXES_AMOUNT",          "0"))
                metadata   = (row.get("METADATA")            or "").strip()

                if debug:
                    parts = [
                        f"  [rpt] {tx_type:<16} src={source_id or '-':<15} "
                        f"{date_str} amt={amount:>14,.2f} {currency}"
                    ]
                    if pay_mtype:   parts.append(f"pmt={pay_mtype}")
                    if description: parts.append(f"desc={description[:35]}")
                    if payer_name:  parts.append(f"payer={payer_name[:20]}")
                    if store_name:  parts.append(f"store={store_name[:20]}")
                    if poi_bank:    parts.append(f"bank={poi_bank[:20]}")
                    if ext_ref:     parts.append(f"ext={ext_ref[:25]}")
                    if metadata and metadata not in _EMPTY_METADATA:
                        parts.append(f"meta={metadata[:30]}")
                    log_fn("  ".join(parts))

                # Ignorar filas sin fecha o monto nulo
                if not date_str or len(date_str) < 10:
                    continue
                if amount == 0 and net_amt == 0:
                    continue

                # Dedup
                src_int = _try_int(source_id)
                if src_int and src_int in existing_ids:
                    skipped += 1
                    continue

                # ── Clasificar tipo de operación ──────────────────────────────
                is_withdrawal = tx_type in _WITHDRAWAL_TYPES
                is_refund     = tx_type in _REFUND_TYPES
                is_cancel     = tx_type in _CANCEL_TYPES
                is_egreso     = is_withdrawal or (
                    not is_refund and not is_cancel and amount < 0
                )

                effective = abs(net_amt) if net_amt != 0 else abs(amount)

                # ── Construir descripción ─────────────────────────────────────
                # Prioridad: DESCRIPTION → PAYER_NAME → store/pos → ext_ref → genérico
                if is_egreso:
                    monto = round(effective, 2)
                    if description:
                        desc = description
                    elif is_withdrawal:
                        # Incluir el monto en la descripción para que el motor de
                        # reglas pueda distinguir retiros de distinto valor (el CSV
                        # no provee nombre del destinatario ni CBU).
                        amt_str = f"${monto:,.0f}".replace(",", ".")
                        desc = f"Retiro a CVU/CBU {amt_str}"
                    else:
                        desc = _clean_report_desc(ext_ref) or "Egreso"

                elif is_refund:
                    monto = -round(effective, 2)
                    desc  = description or "Devolución/Contracargo"

                elif is_cancel:
                    monto = -round(effective, 2)
                    desc  = description or "Retiro cancelado"

                elif len(source_id) >= 13 and source_id.isdigit():
                    # ID interno MP (rendimientos/intereses Mercado Crédito)
                    monto = -round(effective, 2)
                    desc  = description or "Intereses/Rendimientos"

                else:
                    # Ingreso genérico: priorizar PAYER_NAME si viene
                    monto = -round(effective, 2)
                    if payer_name and description:
                        desc = f"{payer_name} — {description}"
                    elif payer_name:
                        desc = payer_name
                    elif description:
                        desc = description
                    else:
                        desc = (
                            store_name or pos_name or
                            _clean_report_desc(ext_ref) or
                            tx_type or "Ingreso"
                        )

                moneda = "USD" if currency == "USD" else "ARS"

                # ── raw_data: todas las columnas con valor ────────────────────
                raw: dict = {
                    "payment_id":          src_int,
                    "source_id":           source_id   or None,
                    "transaction_type":    tx_type     or None,
                    "external_ref":        ext_ref     or None,
                    "description":         description or None,
                    "payer_name":          payer_name  or None,
                    "payer_id":            (f"{payer_id_t}:{payer_id_n}"
                                           if payer_id_t and payer_id_n else None),
                    "payment_method":      pay_method  or None,
                    "payment_method_type": pay_mtype   or None,
                    "poi_bank_name":       poi_bank    or None,
                    "poi_wallet_name":     poi_wallet  or None,
                    "store_name":          store_name  or None,
                    "store_id":            store_id    or None,
                    "pos_name":            pos_name    or None,
                    "pos_id":              pos_id      or None,
                    "order_id":            order_id    or None,
                    "pack_id":             pack_id     or None,
                    "shipping_id":         ship_id     or None,
                    "installments":        installm    or None,
                    "franchise":           franchise   or None,
                    "last_four_digits":    last4       or None,
                    "business_unit":       bus_unit    or None,
                    "sub_unit":            sub_unit    or None,
                    "fee_amount":          fee_amt     or None,
                    "real_amount":         real_amt    or None,
                    "coupon_amount":       coupon      or None,
                    "mkp_fee_amount":      mkp_fee     or None,
                    "taxes_amount":        tax_amt     or None,
                    "metadata": (
                        metadata if metadata not in _EMPTY_METADATA else None
                    ),
                }
                raw = {k: v for k, v in raw.items() if v is not None}
                if self._default_usuario:
                    raw["usuario"] = self._default_usuario

                movs.append(MovimientoRaw(
                    fuente      = "mercadopago",
                    fecha       = date_str,
                    descripcion = desc,
                    monto       = monto,
                    moneda      = moneda,
                    raw_data    = raw,
                ))
                if src_int:
                    existing_ids.add(src_int)

        except Exception as exc:
            log_fn(f"Settlement report: error parseando CSV — {exc}")

        note = f" ({skipped} ya existían)" if skipped else ""
        log_fn(f"Settlement report: {len(movs)} movimientos nuevos{note}")
        return movs

    # ── Saldo ─────────────────────────────────────────────────────────────────

    async def _fetch_balance(
        self, client: httpx.AsyncClient, user_id: int, log_fn
    ) -> dict:
        """Consulta el saldo disponible de la cuenta."""
        try:
            resp = await client.get(f"{_BASE}/users/{user_id}/mercadopago_account/balance")
            if resp.status_code == 200:
                data     = resp.json()
                currency = data.get("currency_id", "ARS")
                saldo    = float(data.get("available_balance", 0))
                log_fn(f"Saldo disponible: ${saldo:,.2f} {currency}")
                key = "saldo_usd" if currency == "USD" else "saldo_ars"
                return {"mercadopago": {key: saldo}}
            log_fn(f"Saldo: status {resp.status_code} — ignorado")
        except Exception as exc:
            log_fn(f"Saldo no disponible: {exc}")
        return {}

    # ── Saldo vía release report ("Dinero disponible") ────────────────────────

    async def _fetch_release_balance(
        self,
        client: httpx.AsyncClient,
        new_movs: list,
        log_fn,
    ) -> dict:
        """
        Saldo real a partir del release report de MP, que trae BALANCE_AMOUNT
        (saldo después de cada operación, incluidos los rendimientos diarios
        `asset_management` que el resto de las APIs no exponen).

        El endpoint /mercadopago_account/balance da 403 para cuentas personales,
        así que este es el único saldo "de verdad" que se puede obtener.

        Se ancla SOLO con un reporte cuyo período llegue hasta el cierre de ayer
        (o más): con un ancla vieja habría que sumar semanas de movimientos, y
        justo lo que no se importa (rendimientos, Reserva…) es lo que desfasa el
        saldo. El saldo final es:

            saldo = BALANCE_AMOUNT al corte
                    + efecto de los movimientos MP posteriores al corte
                      (los ya guardados en movimientos_raw + los nuevos de este run)

        Si no hay reporte de ayer, se pide uno con período cerrado (hasta ayer
        23:59, MP lo genera en minutos) y se devuelve {}: el scheduler aplica el
        delta de siempre y el próximo run re-ancla. Un pedido por día.
        """
        _URL = f"{_BASE}/v1/account/release_report"
        now_art = datetime.now(_ART)
        today = now_art.date()
        yesterday_end = datetime(today.year, today.month, today.day, tzinfo=_ART) - timedelta(seconds=1)

        reports: list = []
        try:
            list_resp = await client.get(f"{_URL}/list")
            if list_resp.status_code != 200:
                log_fn(f"Release report: lista status {list_resp.status_code}")
                return {}
            for r in list_resp.json() or []:
                fn = str(r.get("file_name") or "").strip()
                if not fn.lower().endswith(".csv") or (r.get("currency_id") or "ARS") != "ARS":
                    continue
                end_dt = _parse_mp_dt(r.get("end_date"))
                created = _parse_mp_dt(r.get("date_created"), wall_utc=True)
                if end_dt and created:
                    reports.append((end_dt, created, fn))
        except Exception as exc:
            log_fn(f"Release report: error consultando lista — {exc}")
            return {}

        # El de período más reciente; a igual período, el generado último.
        reports.sort(key=lambda t: (t[0], t[1]), reverse=True)
        fresh = [t for t in reports if t[0] >= yesterday_end]
        if not fresh:
            viejo = f"el último es hasta {reports[0][0]:%Y-%m-%d}" if reports else "no hay ninguno"
            log_fn(f"Release report: no hay reporte hasta ayer ({viejo}) — se usa el delta")
            await self._request_release_report(client, _URL, today, log_fn)
            return {}

        end_dt, created, file_name = fresh[0]
        # Corte: lo que pase primero entre el fin del período y la generación.
        cutoff = min(end_dt, created)
        # Si MP generó el archivo después del fin del período, el día de corte
        # está completo en el reporte.
        full_day = end_dt <= created
        try:
            dl = await client.get(f"{_URL}/{file_name}", timeout=60)
            if dl.status_code != 200:
                log_fn(f"Release report: descarga {file_name} status {dl.status_code} — se usa el delta")
                return {}
            parsed = _parse_release_csv(dl.content)
        except Exception as exc:
            log_fn(f"Release report: error descargando {file_name} — {exc}")
            return {}
        if parsed is None:
            log_fn(f"Release report: {file_name} sin BALANCE_AMOUNT — se usa el delta")
            return {}

        bal, last_row_dt, source_ids = parsed
        post = _movs_after_cutoff(cutoff.date(), source_ids, new_movs, full_day)
        delta = -round(sum(m for _, _, m in post), 2)
        saldo = round(bal + delta, 2)
        log_fn(
            f"Release report: {file_name} (corte {cutoff:%Y-%m-%d %H:%M}, "
            f"último mov. {last_row_dt or '?'}) saldo al corte=${bal:,.2f}"
        )
        for fecha, desc, monto in post:
            log_fn(f"  [saldo] posterior al corte {fecha} {desc[:40]:<40} {-monto:>14,.2f}")
        log_fn(
            f"Saldo real (release report): ${bal:,.2f} "
            f"{'+' if delta >= 0 else '-'} ${abs(delta):,.2f} "
            f"({len(post)} mov. posteriores) = ${saldo:,.2f}"
        )
        return {"mercadopago": {"saldo_ars": saldo}}

    async def _request_release_report(
        self, client: httpx.AsyncClient, url: str, today: date, log_fn,
    ) -> None:
        """Pide un release report de los 3 días cerrados hasta ayer 23:59 (ART)."""
        begin = datetime(today.year, today.month, today.day, tzinfo=_ART) - timedelta(days=3)
        end   = datetime(today.year, today.month, today.day, tzinfo=_ART) - timedelta(seconds=1)
        try:
            resp = await client.post(url, json={
                "begin_date": begin.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "end_date":   end.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            })
            if resp.status_code in (200, 201, 202):
                log_fn(f"Release report: solicitado hasta {end:%Y-%m-%d} (disponible en próxima ejecución)")
            else:
                log_fn(f"Release report: POST status {resp.status_code}")
        except Exception as exc:
            log_fn(f"Release report: error solicitando — {exc}")

    # ── Stubs Selenium (nunca se invocan; BaseScraper los declara) ───────────

    def check_session(self, driver) -> bool:
        return False

    def do_login(self, driver, config: dict) -> None:
        pass

    def scrape(self, driver, config: dict) -> ScraperResult:
        return ScraperResult(fuente=self.fuente)


# ── Helpers CSV ───────────────────────────────────────────────────────────────

def _safe_float(s: object) -> float:
    """Convierte a float tolerando coma decimal y valores vacíos."""
    try:
        return float(str(s or "0").replace(",", "."))
    except Exception:
        return 0.0


def _try_int(s: str) -> Optional[int]:
    """Convierte a int; devuelve None si no es posible."""
    try:
        return int(s)
    except Exception:
        return None


def _clean_report_desc(desc: str) -> str:
    """
    Limpia descripciones técnicas del release report CSV.
    Los prefijos pre_payout_/pos_payout_/payout_ no son útiles para el usuario.
    """
    if not desc:
        return ""
    for prefix in ("pre_payout_", "pos_payout_", "payout_"):
        if desc.lower().startswith(prefix):
            return "Retiro a CBU"
    return desc


# ── Helpers DB ────────────────────────────────────────────────────────────────

def _sumar_meses(d: date, meses: int) -> date:
    """d + N meses, con el día recortado al último del mes si no existe."""
    import calendar
    m = d.month - 1 + meses
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def _inicio_periodo_tarjeta(today: date, cierre_cfg) -> date:
    """
    Último cierre anterior a hoy (el período abierto es lo posterior a esa
    fecha). cierre_cfg = día del mes (1-31, recortado al fin de mes); vacío o
    inválido = mes calendario (cierre el último día del mes anterior).
    """
    import calendar
    try:
        dia = int(str(cierre_cfg).strip())
        if not 1 <= dia <= 31:
            raise ValueError
    except (TypeError, ValueError):
        return today.replace(day=1) - timedelta(days=1)
    este = today.replace(day=min(dia, calendar.monthrange(today.year, today.month)[1]))
    if este < today:
        return este
    prev = _sumar_meses(today.replace(day=1), -1)
    return prev.replace(day=min(dia, calendar.monthrange(prev.year, prev.month)[1]))


def _reserva_info(p: dict) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """
    Dirección real de un partition_transfer (cuenta ↔ Reserva), según las
    subparticiones de `amounts`:
      · origen  (payer.transaction_source.partitions[0].subpartition)  → "desde"
      · destino (collector.transaction_destination.subpartition)       → "hacia"
    Devuelve (dir, id_reserva, nombre_reserva) o (None, None, None) si MP no
    trae una sola de las dos.
    """
    a = p.get("amounts") or {}
    parts = (((a.get("payer") or {}).get("transaction_source") or {}).get("partitions") or [{}])
    src = (parts[0] if parts else {}).get("subpartition") or {}
    dst = ((a.get("collector") or {}).get("transaction_destination") or {}).get("subpartition") or {}
    if src.get("id") and not dst.get("id"):
        return "desde", src.get("id"), src.get("name")
    if dst.get("id") and not src.get("id"):
        return "hacia", dst.get("id"), dst.get("name")
    return None, None, None


def _reserva_desc(p: dict, sign: int) -> str:
    """'Transferencia hacia Reserva Guita' / 'Transferencia desde Reserva Guita'."""
    _, _, name = _reserva_info(p)
    base = "Transferencia desde Reserva" if sign == -1 else "Transferencia hacia Reserva"
    return f"{base} {name}" if name else base


def _parse_mp_dt(value, wall_utc: bool = False) -> Optional[datetime]:
    """
    ISO de MP (con Z o con offset) → datetime en ART. None si no parsea.

    wall_utc=True: ignora el offset y toma la hora como UTC. El `date_created`
    de /release_report/list viene en hora UTC pero etiquetado "-04:00" (ej. el
    archivo `…-manual-2026-12-10-144542.csv`, generado 14:45 ART = 17:45Z, trae
    date_created "2026-12-10T17:45:42.000-04:00").
    """
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None or wall_utc:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(_ART)


def _parse_release_csv(data: bytes):
    """
    Lee el CSV del release report. Devuelve (saldo_final, fecha_último_mov,
    set de SOURCE_ID) o None si no tiene BALANCE_AMOUNT.

    El saldo final es el BALANCE_AMOUNT de la última fila con DATE (la fila de
    totales del final viene sin fecha y con BALANCE_AMOUNT en 0).
    """
    text = data.decode("utf-8-sig", "replace")
    sep = ";" if text.count(";") > text.count(",") else ","
    rows = list(csv_mod.DictReader(io.StringIO(text, newline=""), delimiter=sep))
    if not rows or "BALANCE_AMOUNT" not in rows[0]:
        return None
    bal = None
    last_dt = None
    source_ids: set = set()
    for r in rows:
        sid = (r.get("SOURCE_ID") or "").strip()
        if sid:
            source_ids.add(sid)
        fecha = (r.get("DATE") or "").strip()
        val = (r.get("BALANCE_AMOUNT") or "").strip()
        if not fecha or not val:
            continue
        try:
            bal = float(val)
            last_dt = fecha[:16].replace("T", " ")
        except ValueError:
            continue
    if bal is None:
        return None
    return bal, last_dt, source_ids


def _movs_after_cutoff(cutoff_date: date, source_ids: set, new_movs: list,
                       full_day: bool = False) -> list:
    """
    Movimientos MP (fecha, descripción, monto) que el release report todavía no
    refleja: los de fecha posterior al día de corte y, si el corte es a mitad del
    día (full_day=False), los de ese mismo día cuyo payment_id no figura en el
    reporte. Incluye los ya guardados en
    movimientos_raw y los nuevos de este run (aún no insertados).
    monto sigue la convención de gastos: positivo = egreso.
    """
    from scrapers_db import _conn

    seen: set = set()
    out: list = []

    def _consider(pid, fecha: str, desc: str, monto: float) -> None:
        key = str(pid) if pid is not None else f"{fecha}|{desc}|{monto}"
        if key in seen:
            return
        try:
            f = date.fromisoformat(fecha[:10])
        except ValueError:
            return
        if f < cutoff_date or (full_day and f == cutoff_date):
            return
        if f == cutoff_date and pid is not None and str(pid).split("_c")[0] in source_ids:
            return
        seen.add(key)
        out.append((fecha[:10], desc or "", float(monto)))

    since = cutoff_date.isoformat()
    try:
        with _conn() as conn:
            rows = conn.execute(
                "SELECT fecha, descripcion, monto, raw_data FROM movimientos_raw "
                "WHERE fuente='mercadopago' AND moneda='ARS' AND fecha >= ? "
                "AND estado IN ('new','imported','matched','ignored')",
                (since,),
            ).fetchall()
        for row in rows:
            pid = None
            if row["raw_data"]:
                try:
                    pid = json.loads(row["raw_data"]).get("payment_id")
                except Exception:
                    pass
            _consider(pid, row["fecha"], row["descripcion"], float(row["monto"]))
    except Exception as exc:
        logger.warning("[mp] No se pudieron leer movimientos posteriores al corte: %s", exc)

    for m in new_movs:
        if (m.moneda or "ARS") != "ARS" or m.fuente != "mercadopago":
            continue
        pid = (m.raw_data or {}).get("payment_id")
        _consider(pid, m.fecha, m.descripcion, float(m.monto))

    out.sort(key=lambda t: t[0])
    return out


def _get_existing_payment_ids(dias: int) -> set:
    """
    Devuelve el conjunto de payment_id ya almacenados en movimientos_raw
    para 'mercadopago', sin filtro de fecha.
    Evita insertar duplicados en runs consecutivos.

    Sin límite de fecha: el settlement report puede cubrir fechas anteriores
    al período consultado por la API (ej. el CSV incluye el 30/04 pero la API
    solo trae los últimos 30 días desde hoy = desde el 01/05).

    Incluye tanto IDs simples (int) como sub-IDs de cuotas (str "{id}_c{i}").
    """
    from scrapers_db import _conn

    ids: set = set()
    try:
        with _conn() as conn:
            rows = conn.execute(
                "SELECT raw_data FROM movimientos_raw "
                "WHERE fuente IN ('mercadopago', ?) "
                "AND estado IN ('new','imported','matched','ignored')",
                (_TARJETA_MP_FUENTE,),
            ).fetchall()
        for row in rows:
            if row["raw_data"]:
                try:
                    d = json.loads(row["raw_data"])
                    if pid := d.get("payment_id"):
                        ids.add(pid)
                except Exception:
                    pass
    except Exception as exc:
        logger.warning("[mp] No se pudo leer payment_ids existentes: %s", exc)
    return ids
