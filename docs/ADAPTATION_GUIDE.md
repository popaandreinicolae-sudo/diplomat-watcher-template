# Ghid de adaptare, cum îl faci al tău

Cinci fișiere de editat, restul rămâne intact. Estimare timp, 30-90 minute.

## 1. `setup/system_prompt_diplomat.md`

Cel mai important. Definește CE monitorizezi și CUM apare în raport.

### Câmpuri de completat

- `{{NUME_BENEFICIAR}}`
- `{{FUNCȚIE}}`
- `{{INSTITUȚIA}}`

### Secțiuni de personalizat

**TEME PRIORITARE**, 3-6 clustere concrete. Fii specific, nu abstract:

Slabă: „monitorizează UE"
Bună: „monitorizează pachete de sancțiuni UE împotriva Federației Ruse, publicate în JOUE seria L. Alertă pe orice nou pachet sau completare listă persoane fizice/juridice."

**SURSE AUTORITATIVE**, ordonează după credibilitate. Prima e cea autoritativă, ultimele sunt fallback-uri.

**MEMORIE PERSISTENTĂ**, definește structura `state.json` cu chei per cluster tematic. Ex:

```json
{
  "sanctiuni_ue": {
    "ultimul_pachet_nr": 15,
    "ultimul_check": "2026-06-28",
    "persoane_pe_lista": 2431,
    "entitati_pe_lista": 587
  },
  "cauze_cedo_ro": {
    "ultima_cauza_communicated": "...",
    "hotarari_luna_curenta": []
  }
}
```

### Reguli de stil

Prompt-ul include reguli de stil (DOOM 3, apoziții cu virgule, etc.). Adaptează-le sau păstrează-le, dar fii consistent cu limba de raportare (dacă raportul iese în engleză, elimină regulile DOOM și adaugă echivalent English style).

### Format `_status.json`

Contoare custom pe temele tale. Ex:
```json
{
  "n_sanctiuni_noi": 2,
  "n_cauze_cedo_noi": 5,
  "n_directive_transpunere_pending": 3,
  ...
}
```

## 2. `setup/cloudflare_worker.js`

Editează `ALLOWED_HOSTS`, lista albă de host-uri.

Sunt deja pre-populate cu MAE.ro, EEAS, Consiliul UE, ONU, CEDO, NATO, OSCE, câteva MAE-uri partenere. Adaugă/scoate în funcție de sursele tale.

**Important**, host-urile trebuie EXACTE. „www.mae.ro" și „mae.ro" sunt intrări separate (unele redirect, altele nu). Adaugă ambele variante.

## 3. `local_runner/.env.example` → `.env.local`

Copiază fișierul și completează secretele. Detalii în [INSTALL.md](INSTALL.md#pas-5-config-secrete-locale).

## 4. `runtime/run_weekly.py`, constanta `PROXY_BASE`

La linia ~45, înlocuiește `YOUR-WORKER-SUBDOMAIN.workers.dev` cu subdomeniul tău Cloudflare.

Alternativ, adaugă acest patch pentru a-l citi din env var:
```python
PROXY_BASE = os.environ.get(
    "WATCHER_PROXY_URL",
    "https://YOUR-WORKER-SUBDOMAIN.workers.dev"
).rstrip("/") + "/?url="
```

## 5. `local_runner/setup_task_scheduler.ps1`, ora trigger

La linia ~42, schimbă:
```powershell
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Friday -At "3:30PM"
```

în ora + ziua care se potrivesc ritmului tău. Exemple:
```powershell
# Luni 08:00, briefing de început de săptămână
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At "8:00AM"

# Zilnic 06:00, monitor intens
$trigger = New-ScheduledTaskTrigger -Daily -At "6:00AM"
```

## Ce NU trebuie schimbat

- `runtime/email_sender.py` (complet generic)
- `setup/02_update_agent_prompt.py` (folosește variabile de mediu)
- `setup/01_create_agent.py` (referință numai la fișierul prompt, care e generic)
- `local_runner/run_weekly.ps1` (wrapper generic)

## Testare incrementală

Nu edita totul deodată. Follow-up sugerat:

1. Pornește cu system prompt-ul minimal (o singură temă, 2-3 surse)
2. Rulare manuală, vezi raportul
3. Adaugă a doua temă în prompt
4. Re-publică prin `02_update_agent_prompt.py`
5. Rulare manuală, vezi diferența
6. Repetă până raportul iese cum vrei

Iterație rapidă, prompt → publish → rulare → observație → prompt.

## Când ai nevoie de ajutor

- **Prompt-ul iese slab (raport haotic, hedging excesiv)**, dă prompt-ul tău Claude/ChatGPT într-o conversație separată, cere refactor
- **Sursa nouă nu e accesibilă**, verifică host-ul în `ALLOWED_HOSTS`, re-deploy worker
- **PDF-uri returnă text gol**, pypdf nu gestionează scanuri, adaugă Tesseract OCR pentru un fix (adaugă cost + complexity)
- **Costurile Anthropic explodează**, verifică prompt caching (activat by default), reduce numărul de fetch-uri per sesiune, restrânge temele
