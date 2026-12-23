# Gastos Tarjetas — Claude project instructions

## Version bumping & changelog (MANDATORY)

Every commit that changes any code or behaviour MUST:

1. **Bump the version** in ALL three places (keep them in sync):
   - `config.yaml` → `version: "X.Y.Z"`
   - `rootfs/app/config.py` → `APP_VERSION = "X.Y.Z"`

2. **Prepend a new entry** to `CHANGELOG.md` with the same version number.
   - Use the existing Spanish prose style.
   - One bullet per logical change; be specific (what changed, why, where).
   - Place the new entry ABOVE the previous top entry.

Never commit without doing both. If a PR/push contains more than one logical
change, group them under a single version entry — don't split into micro-bumps
unless the changes are deployed separately.

3. **Push to GitHub** immediately after committing (`git push`).
   Every session that produces a commit must end with a push — GitHub must
   never lag behind the local repo.

## Exhaustive analysis before proposing (MANDATORY)

Before proposing a fix or adding diagnostic code, **read and understand the
relevant code in full**. Do not jump to "add logging to find out" if the answer
is already in the code.

Concrete checklist when a bug is reported:

1. **Read every line of the relevant function(s)** — not just the part that
   seems related. A sign bug in `_parse_one` is visible by reading `_parse_one`;
   there is no need for a diagnostic commit first.
2. **Trace the data path end-to-end** before drawing conclusions: API response →
   parser/scraper → `insert_movimientos_raw` → DB → UI. Each step can transform
   the value.
3. **Check for unconditional transforms** (`abs()`, sign flips, type casts) that
   apply regardless of the condition being tested. These are a common source of
   "the code looks right but the result is wrong" bugs.
4. **Cross-check with similar code** — if AMEX and Galicia scrapers handle the
   same concept (payments), read how they do it before writing new logic.

Only add diagnostic logging when the cause genuinely cannot be determined from
reading the code (e.g., unknown external API response shape). Never add a
diagnostic commit as a substitute for code analysis.

## Implementation quality (MANDATORY)

Before committing any feature, mentally trace the **full path** from the code
change to what the user actually sees/gets. If that path is broken, the feature
is not done — fix it first, then commit.

Concrete examples of what this means:

- **Logging**: `logger.debug()` does NOT appear in the HA add-on Log tab because
  the root handler is at INFO level. If the goal is "user sees per-payment
  detail in the log", use `log_fn()` (appends to the run log shown in the panel)
  or `logger.info()`. Never use `logger.debug()` for output the user is supposed
  to read.
- **UI controls**: a checkbox/button/field that triggers behaviour must be wired
  end-to-end: definition in `scraper_credentials.py` → rendered in `app.js` →
  value saved via `saveScraperConfig` → read in the scraper's `run()`. All four
  steps must exist before committing.
- **API fields**: if you add a field to `raw_data`, also add its label to the JS
  subtitle renderer if it's meant to be visible in the panel.

In short: **don't commit half-implementations**. A feature is done when it works,
not when the code that should make it work exists.

## Configuration must live in the UI (MANDATORY)

Every configurable value — thresholds, pattern lists, flags, texts — must be
editable from the UI. **Never hardcode configuration in Python.**

- **Scraper-specific config** (dias, filtro_fecha_api, usuario_default, etc.) →
  define in `scraper_credentials.py`, render in `app.js`, save via
  `saveScraperConfig`, read in the scraper's `run()`.
- **Global / cross-scraper config** (dedup prefixes, behaviour flags, etc.) →
  expose in Config → the most relevant section. Create a new subsection if
  needed (e.g. Config → Importación for dedup rules).
- A sensible default is fine, but the user must be able to override it from
  the UI without touching code.

Examples of things that must NOT stay hardcoded:
- `_GENERIC_PREFIXES` / `_GENERIC_DESCS` in `scrapers_db.py`
- Any numerical threshold used in matching/dedup logic
- Any flag that changes scraper behaviour

## No data migrations, no personal data (MANDATORY)

The repository is public.

- **No data migrations in code.** Cleaning or fixing the data of a particular
  installation is done outside the repo (from the UI, or with an untracked
  script on the database). `init_db()` may create tables and columns and seed
  the initial data of a new database.
- **No personal data** anywhere in the repo (code, comments, docs, changelog,
  examples): no names, account or card numbers, tax ids, domains, device names
  or real amounts. Use obviously made-up values.

## Security

- NEVER commit anything inside `samples/` — those files contain real personal
  financial PDFs. The directory is `.gitignore`d; keep it that way.

## UI / Design conventions (MANDATORY)

Toda UI nueva (botones, chips, iconos, toggles, colores, fechas) **debe seguir
`DESIGN.md`** en la raíz del add-on. Antes de agregar o cambiar un botón/control,
leer `DESIGN.md` y reusar el vocabulario de emojis y los patrones ya definidos.
**Ningún control nuevo sin validación:** solo se usan los del catálogo de
`DESIGN.md`. Si hace falta uno nuevo (o una variante), mostrárselo al usuario y
esperar su OK **antes** de implementarlo; después se agrega al catálogo.

## Code conventions

- Sign convention: `monto > 0` = egreso (money out), `monto < 0` = ingreso.
  This applies to ALL sources.
- CC parsers (amex, bbva_mc, bbva_visa, galicia_mc) return positive = expense
  already; non-CC parsers need the sign flipped in `upload.py`.
- `_CC_FUENTES` in `db.py` is the authoritative list of credit-card sources.
- Parser instance attributes set after `parse()` (`fecha_vencimiento`,
  `stmt_total_ars`, `stmt_total_usd`, `saldo_final`) are read in `upload.py`
  via `getattr(PARSERS[fuente], "attr", None)`.
