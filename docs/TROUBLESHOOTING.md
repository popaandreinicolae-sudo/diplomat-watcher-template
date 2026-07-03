# Troubleshooting

Erori frecvente și fix-uri.

## Instalare

### `python: command not found`
Instalează Python 3.11+ de la [python.org](https://www.python.org/downloads/) cu opțiunea „Add to PATH" bifată. Restart PowerShell.

### `pip install anthropic` eșuează
Actualizează pip întâi:
```powershell
python -m pip install --upgrade pip
```

### `wrangler login` deschide browser, dar autentificarea nu se finalizează
Închide toate ferestrele browser, deschide una singură, rulează `wrangler login` din nou. Cookie-uri conflictuale pot bloca redirectul OAuth.

## Cloudflare Worker

### Worker returnează 403 „Host nu este pe lista albă"
Verifică `ALLOWED_HOSTS` în `cloudflare_worker.js` conține host-ul exact. Adaugă ambele variante, cu și fără `www.`. Re-deploy prin `wrangler deploy`.

### Worker returnează 522 „Connection timed out"
Upstream (site-ul sursă) e off sau blochează Cloudflare. Verifică cu curl direct din IP-ul tău. Dacă merge direct dar nu prin worker, adaugă path-ul la `_LOCAL_BYPASS_PATHS` în `runtime/run_weekly.py` (rutează automat local).

### Worker returnează 401 „Unauthorized"
WAF-ul site-ului sursă blochează IP-urile Cloudflare selectiv. Fallback local automat, dacă `_LOCAL_BYPASS_PATHS` include path-ul. Verifică log-ul `[fetch_tool] proxy 401 → fallback local IP RO`.

## Anthropic

### `Session error: An internal service error occurred`
Eroare tranzitorie API. Re-rulează manual, `run_weekly.ps1` din nou. Retry-urile automate se opresc după 3 tentative pentru a nu bloca inutil.

### `Agent not found`
`WATCHER_AGENT_ID` în `.env.local` e greșit sau agentul a fost șters. Rulează din nou `01_create_agent.py`, updatează ID-urile.

### `Session created but no output produced`
Agentul a rulat, dar nu a scris fișiere în `/mnt/session/outputs/`. Cauze frecvente:
- Timeout la fetch, verifică log
- Prompt prea vag, agentul nu știe ce să facă
- Retry-uri exhausted la API upstream

Verifică log-ul complet în `local_runner/logs/`. Ultimele linii înainte de `[done]` arată exact unde s-a oprit.

## Email

### Gmail refuză conexiunea
Verifică:
- 2FA activat pe contul Gmail
- App Password generat SPECIFIC (nu parola normală)
- App Password fără spații în `.env.local`

Test rapid:
```powershell
python -c "import smtplib, ssl; s = smtplib.SMTP_SSL('smtp.gmail.com', 465, context=ssl.create_default_context()); s.login('user@gmail.com', 'app_password_16_chars'); print('OK'); s.quit()"
```

### Emailul ajunge, dar diacriticele apar corupte (mojibake)
Vezi `email_sender.py`, secțiunea `BOM_SUFFIXES`. Trebuie să conțină `.md`, `.html`, `.txt`. Dacă lipsește un tip, adaugă-l. Restart nu e necesar, next run include fix-ul.

### Attașamentele ajung ca binar cu extensie ciudată
Verifică `_attachment_mime()` în `email_sender.py`. Fiecare extensie folosită trebuie să aibă un maptop MIME.

## Task Scheduler

### Task-ul nu se declanșează vineri 15:30
Verifică:
```powershell
Get-ScheduledTaskInfo -TaskName "Diplomat Watcher Weekly"
```

`LastTaskResult` interpretare:
- `0`, rulare cu succes
- `1`, exit code 1 al scriptului Python (verifică logs)
- `267009`, task running
- `2147943645`, task nu a rulat, condiție de trigger neîndeplinită (PC în sleep?)
- `3221225786`, STATUS_CONTROL_C_EXIT, procesul a fost întrerupt manual sau prin logout

### Task-ul rulează dar imediat exit cu code 1
Cauze frecvente:
- `.env.local` lipsește sau are erori de sintaxă
- Python nu e în PATH pentru user-ul care rulează task-ul
- Fișierul `run_weekly.ps1` nu are permisiuni de execuție

Verifică log complet în `local_runner/logs/run_<timestamp>.log`.

### PC-ul e în sleep vineri 15:30, task ratat
Task-ul are `StartWhenAvailable`, rulează când PC-ul revine online, DAR doar dacă întârzierea e < 24h. Pentru garanție 100%, folosește `Wake Timer`:
```powershell
$task = Get-ScheduledTask -TaskName "Diplomat Watcher Weekly"
$task.Settings.WakeToRun = $true
Set-ScheduledTask -TaskName "Diplomat Watcher Weekly" -Settings $task.Settings
```

## Prompt și raport

### Raportul e gol sau conține doar „nu am date"
Agentul nu a putut fetch nicio sursă. Verifică:
- Log-ul de fetch în `logs/`, arată statusurile HTTP
- URL-urile din prompt sunt corecte (mor rapid link-urile gov)
- Worker Cloudflare e deployat și accesibil

### Raportul conține cifre inventate
Prompt-ul nu are suficiente reguli anti-halucinare. Adaugă în `system_prompt_diplomat.md`:
```
Nicio cifră fără sursă primară citată în text. Dacă nu ai sursă, marchează [NEVERIFICAT].
```

### Raportul e prea lung
Prompt-ul are „executive summary max 5 bullet-uri" dar agentul îl ignoră. Fii mai strict:
```
Raportul .md are exact 3 secțiuni: (1) Executive summary, (2) Detaliu clustere active,
(3) Cronologii CCR. Fiecare secțiune maxim 500 cuvinte.
```

## Costuri

### Rulare săptămânală depășește $10
Verifică:
- Prompt cache activ? Sesiunea nouă cu prompt identic ar trebui să folosească cache-ul (~90% reducere pe input tokens)
- Numărul de tool calls per sesiune? Peste 30 este excesiv, reduce prin restricționarea temelor
- Modelul folosit? Sonnet 4.6 e ~$3/M tokens input, Opus 4.8 e mai scump

### `Prompt cache not being used`
Verifică `01_create_agent.py`, agentul are cache marker activ pe system prompt. Sesiunile foarte scurte (< 5 min) pot să nu prindă cache-ul.
