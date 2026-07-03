# Arhitectură sistem

## Diagramă flux

```
   ┌──────────────────────────────────────────────────────────┐
   │  Windows Task Scheduler                                  │
   │  Trigger: vineri 15:30 (configurabil)                    │
   └───────────────────────────┬──────────────────────────────┘
                               │ apel PowerShell
                               ▼
   ┌──────────────────────────────────────────────────────────┐
   │  local_runner/run_weekly.ps1                             │
   │  - Încarcă .env.local                                    │
   │  - Instalează dependințe idempotent                      │
   │  - Apel runtime/run_weekly.py                            │
   │  - Log complet în logs/run_TIMESTAMP.log                 │
   └───────────────────────────┬──────────────────────────────┘
                               │
                               ▼
   ┌──────────────────────────────────────────────────────────┐
   │  runtime/run_weekly.py (orchestrator)                    │
   │                                                          │
   │  1. Pre-launch health check pe URL primar (20 min max)   │
   │  2. Deschide sesiune Anthropic Managed Agent             │
   │  3. Expune custom tool fetch_source_page agentului       │
   │  4. Stream evenimente în timp real:                      │
   │     - agent.custom_tool_use → răspunde cu fetch          │
   │     - agent.message         → log în stdout              │
   │     - session.idle          → colectează output-uri      │
   │  5. Download .md/.html/.ics/_status.json                 │
   │  6. Rutare email pe baza _status.json                    │
   │     - admin only dacă is_draft sau infrastructure_down   │
   │     - admin + beneficiar altfel                          │
   │  7. Trimite mail secundar cu anomalii, doar admin        │
   │  8. Log final, exit code 0                               │
   └──────┬───────────────────────────────────────┬───────────┘
          │                                       │
          ▼                                       ▼
   ┌──────────────┐                    ┌─────────────────────────┐
   │ CLOUDFLARE   │                    │  ANTHROPIC MANAGED      │
   │ WORKER PROXY │                    │  AGENTS API             │
   │              │                    │                         │
   │ - Whitelist  │                    │  - Agent versionat      │
   │   host-uri   │                    │  - Session/environment  │
   │ - Headers    │                    │  - Memory store         │
   │   browser    │                    │    persistent           │
   │ - Bypass     │                    │  - Custom tool binding  │
   │   geo/WAF    │                    │  - Prompt cache activ   │
   └──────┬───────┘                    └────────────┬────────────┘
          │                                         │
          ▼                                         ▼
   ┌─────────────────────────┐          ┌──────────────────────┐
   │  Surse web publice      │          │ Gmail SMTP           │
   │  (guv, UE, ONU, etc.)   │          │ Port 465 SSL         │
   └─────────────────────────┘          │ App Password auth    │
                                        │ Charset UTF-8 + BOM  │
                                        └──────────┬───────────┘
                                                   │
                                                   ▼
                                        ┌──────────────────────┐
                                        │ Admin + Beneficiar   │
                                        └──────────────────────┘
```

## Componente în detaliu

### 1. Task Scheduler
Nu are alt rol decât să declanșeze `run_weekly.ps1` la interval fix. Configurație stocată în profilul Windows al utilizatorului.

### 2. run_weekly.ps1
Wrapper minimal, încarcă `.env.local` ca variabile de mediu, apoi apel `python runtime/run_weekly.py`. Logging complet cu `Start-Transcript`.

### 3. runtime/run_weekly.py
Componenta principală. Orchestrează întreaga sesiune. Cca 700 linii, structurat pe:
- `fetch_via_proxy`, cu retry și fallback local
- `_fetch_local`, direct din IP local (pentru PDF-uri sau path-uri blocate WAF)
- `_handle_custom_tool_use`, răspunde la request-urile tool-ului agentului
- `build_report_email`, compune mail principal
- `build_admin_anomalies_email`, compune mail secundar cu anomalii
- `main`, glue-code

### 4. Cloudflare Worker
JS single-file, 100 linii. Deployat pe `<subdomain>.workers.dev`. Fetch upstream cu headers browser-realiste. Whitelist strict la host-uri, altfel 403.

De ce Cloudflare, nu proxy Python direct:
- IP-uri Cloudflare acceptate de majoritatea gov (spre deosebire de IP-uri data center Anthropic sau alte cloud-uri)
- Free tier generos (100k requests/zi)
- Latență scăzută (edge network)

### 5. Anthropic Managed Agents
Agentul este creat o singură dată prin `01_create_agent.py`. Are:
- **System prompt** versionat (fiecare edit → versiune nouă publicată prin `02_update_agent_prompt.py`)
- **Custom tool** `fetch_source_page` cu schema JSON declarată
- **Environment** (sandbox execuție, fișiere generate în `/mnt/session/outputs/`)
- **Memory store** persistent între sesiuni (`state.json` pentru delta detection)

Sesiunile noi iau automat versiunea cea mai recentă a system prompt-ului. Sesiunile în curs păstrează versiunea pinned la momentul creării.

### 6. email_sender.py
50 linii, un singur pachet Python standard library. Trimite mail via Gmail SMTP port 465 SSL. Include BOM UTF-8 la atașamentele `.md`/`.html`/`.txt` (fixează detecția encoding în Gmail preview și Notepad). Adaugă hash SHA-256 în footer pentru integritate.

## Alegeri de design justificate

**De ce Managed Agents și nu Claude Chat direct**, memoria persistentă între rulări (delta detection săptămânal) și abilitatea agentului să apeleze tool-uri într-un loop de ~20-30 iterații fără intervenție umană.

**De ce sesiuni Anthropic separate (nu chat continuu)**, controlul explicit al costului per rulare + izolarea failure-urilor + trigger-uri clare de restart.

**De ce Task Scheduler Windows și nu cron Linux/GitHub Actions**, dependența de IP-ul local RO pentru fetch-urile care returnează 401 pe IP-uri data center (pattern observat pe cdep.ro `/ords/pls/`, poate apărea și la alte surse gov).

**De ce Cloudflare Workers și nu server dedicat**, cost zero până la scale industrial, deploy dintr-un CLI, zero maintenance.

**De ce Gmail SMTP și nu SendGrid/Mailgun**, cost zero, deja are 2FA activat, App Password stabil.

## Ce NU face acest sistem

- Nu are UI web (dacă vrei dashboard, adaugă separat, ex. o pagină React care citește `_status.json`)
- Nu are autentificare per utilizator (single-user, deploy per beneficiar)
- Nu execută acțiuni în afara fetch + email (nu postează pe Twitter, nu deschide tickets, etc.)
- Nu are alerte real-time (dacă apare eveniment urgent între rulări, nu-l vezi până vineri următoare)

## Extensii posibile

- **Alerte instant** pe evenimente critice, adaugă un watch loop mai des (ex. zilnic) care verifică keyword-uri prestabilite și trimite mail doar la match
- **Dashboard web**, expune `_status.json` printr-un endpoint HTTP + frontend static
- **Integrare Notion/Airtable**, replace `email_sender.py` cu un post pe API către sistemul tău preferat
- **Multi-tenant**, un singur worker Cloudflare, mai mulți orchestrators, prin variabile de mediu diferite per instanță
