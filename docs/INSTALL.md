# Ghid instalare pas cu pas

Timp estimat, 2-3 ore pentru prima instalare. La rulări ulterioare, doar edit prompt + `02_update_agent_prompt.py`.

## Prerequisite conturi

Creează-ți în avans:
- **Anthropic**, [console.anthropic.com](https://console.anthropic.com), cere acces beta Managed Agents dacă nu îl ai activ
- **Cloudflare**, [dash.cloudflare.com](https://dash.cloudflare.com), plan Free e suficient
- **Gmail**, activează 2FA la [myaccount.google.com/security](https://myaccount.google.com/security), apoi generează un App Password

## Pas 1, clonare și dependințe

```powershell
cd C:\Users\<USERNAME>\Downloads
git clone https://github.com/<owner>/diplomat-watcher-template
cd diplomat-watcher-template

# Verifică Python
python --version   # trebuie >= 3.11

# Instalează dependințele
pip install "anthropic>=0.92.0" "httpx>=0.27.0" pypdf
```

## Pas 2, personalizează system prompt-ul

Deschide `setup/system_prompt_diplomat.md` în VS Code.

Înlocuiește câmpurile `{{...}}` cu datele beneficiarului:
- `{{NUME_BENEFICIAR}}`, ex. „Andreea Popescu"
- `{{FUNCȚIE}}`, ex. „Consilier diplomatic"
- `{{INSTITUȚIA}}`, ex. „MAE, Direcția Uniunea Europeană"

Personalizează secțiunea **TEME PRIORITARE** cu 3-6 clustere de interes concrete. Fii specific, cu cât mai concret, cu atât raportul iese mai focalizat.

Personalizează secțiunea **SURSE AUTORITATIVE** cu URL-urile pe care le folosești zilnic. Ordinea contează, e ordinea de credibilitate.

## Pas 3, deploy Cloudflare Worker

Instalează wrangler global:
```powershell
npm install -g wrangler
wrangler login
```

Editează `setup/cloudflare_worker.js`, verifică lista `ALLOWED_HOSTS` conține host-urile tale (adaugă, șterge).

Creează un `wrangler.toml` minimal în root:
```toml
name = "diplomat-watcher-proxy"
main = "setup/cloudflare_worker.js"
compatibility_date = "2024-01-01"
```

Deploy:
```powershell
wrangler deploy
```

Notează URL-ul returnat, ceva de forma `https://diplomat-watcher-proxy.<username>.workers.dev`. Îl folosești la pasul 5.

## Pas 4, creare agent Anthropic

```powershell
$env:ANTHROPIC_API_KEY = "sk-ant-api03-..."
python setup/01_create_agent.py
```

Output-ul returnează 3 ID-uri:
```
WATCHER_AGENT_ID=agent_...
WATCHER_ENV_ID=env_...
WATCHER_MEMORY_STORE_ID=memstore_...
```

Copiază-le, îți trebuie la pasul 5.

## Pas 5, config secrete locale

```powershell
cd local_runner
cp .env.example .env.local
notepad .env.local
```

Completează valorile:
```
ANTHROPIC_API_KEY=sk-ant-api03-...
WATCHER_AGENT_ID=agent_...        (din pasul 4)
WATCHER_ENV_ID=env_...            (din pasul 4)
WATCHER_MEMORY_STORE_ID=memstore_... (din pasul 4)
GMAIL_USER=admin@example.com
GMAIL_APP_PASSWORD=xxxxxxxxxxxxxxxx  (din pasul prerequisites)
ADMIN_EMAIL=admin@example.com
BENEFICIAR_EMAIL=diplomat@example.com
WATCHER_PROXY_URL=https://diplomat-watcher-proxy.<username>.workers.dev
```

Salvează. **NU comita .env.local, este exclus din .gitignore.**

Editează `runtime/run_weekly.py` la constanta `PROXY_BASE` să folosească URL-ul din `WATCHER_PROXY_URL`. Alternativ, exportă `WATCHER_PROXY_URL` ca env var și modifică `PROXY_BASE` să-l citească dinamic (una din personalizările pe care le lași pentru utilizatorul avansat).

## Pas 6, primul test manual

```powershell
cd local_runner
.\run_weekly.ps1
```

Vezi log-ul în `local_runner/logs/run_YYYY-MM-DD_HH-MM-SS.log`. Dacă primești email-ul, gata. Dacă nu, vezi [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## Pas 7, înregistrare Task Scheduler

```powershell
# Deschide PowerShell ca Administrator
cd C:\Users\<USERNAME>\Downloads\diplomat-watcher-template\local_runner
powershell -ExecutionPolicy Bypass -File .\setup_task_scheduler.ps1
```

Verifică:
```powershell
Get-ScheduledTaskInfo -TaskName "Diplomat Watcher Weekly"
```

`NextRunTime` trebuie să afișeze vineri următoare 15:30 (sau ora setată).

## Iterații ulterioare

Când vrei să modifici system prompt-ul:
```powershell
notepad setup/system_prompt_diplomat.md
# editezi ce vrei
python setup/02_update_agent_prompt.py
# publică versiunea nouă
```

Următoarea rulare programată folosește automat versiunea nouă. Sesiunile în curs (dacă există) NU sunt afectate.

## Pauză temporară (vacanță etc.)

Dezactivare temporară:
```powershell
Disable-ScheduledTask -TaskName "Diplomat Watcher Weekly"
```

Re-activare:
```powershell
Enable-ScheduledTask -TaskName "Diplomat Watcher Weekly"
```

Reprogramare la o dată viitoare:
```powershell
$newTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Friday -At "2026-09-04T15:30:00"
Set-ScheduledTask -TaskName "Diplomat Watcher Weekly" -Trigger $newTrigger
```

## Dezinstalare

```powershell
Unregister-ScheduledTask -TaskName "Diplomat Watcher Weekly" -Confirm:$false
wrangler delete
# Șterge agentul manual din console.anthropic.com
# Șterge folder-ul diplomat-watcher-template
```
