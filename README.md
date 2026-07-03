# Diplomat Watcher — template

Aplicație de monitorizare săptămânală pe teme configurabile (diplomatice, legislative, jurisprudențiale). Rulează programat pe Windows, generează raport `.md` + `.html` + `.ics`, îl trimite pe email.

**Este un template.** Îl clonezi, editezi 5 fișiere de config, rulezi 3 comenzi, gata.

## Ce face

Fetch surse web publice → agent LLM face diff față de săptămâna trecută → generează raport structurat → trimite email către admin + beneficiar.

Prima instanță a acestei arhitecturi monitorizează inițiativele legislative ale unui deputat român, portându-se în ~2h la orice temă de watch (agenda MAE, sancțiuni UE, jurisprudență CEDO, tratate ONU, etc.).

## Structură

```
diplomat-watcher-template/
├── setup/                  # se rulează o singură dată la instalare
│   ├── 01_create_agent.py
│   ├── 02_update_agent_prompt.py
│   ├── system_prompt_diplomat.md    ← EDITEAZĂ cu temele tale
│   └── cloudflare_worker.js         ← EDITEAZĂ cu host-urile tale
├── runtime/                # se apelează săptămânal
│   ├── run_weekly.py
│   └── email_sender.py
├── local_runner/           # config Windows Task Scheduler
│   ├── .env.example        ← COPIAZĂ ca .env.local și completează
│   ├── run_weekly.ps1
│   └── setup_task_scheduler.ps1
└── docs/
    ├── INSTALL.md          ← ghid pas cu pas
    ├── ARCHITECTURE.md     ← cum funcționează
    ├── ADAPTATION_GUIDE.md ← cum îl adaptezi la tema ta
    └── TROUBLESHOOTING.md
```

## Instalare rapidă (5 pași)

```powershell
# 1. Clonezi repo-ul
git clone https://github.com/<owner>/diplomat-watcher-template
cd diplomat-watcher-template

# 2. Instalezi Python deps
pip install "anthropic>=0.92.0" "httpx>=0.27.0" pypdf

# 3. Editezi setup/system_prompt_diplomat.md cu temele tale
#    Editezi setup/cloudflare_worker.js cu host-urile tale
#    Deploy worker prin `npx wrangler deploy setup/cloudflare_worker.js`

# 4. Creezi agentul Anthropic (o singură dată)
$env:ANTHROPIC_API_KEY = "sk-ant-..."
python setup/01_create_agent.py
# Copiezi ID-urile returnate în local_runner/.env.local (folosind .env.example ca template)

# 5. Înregistrezi task-ul săptămânal
cd local_runner
powershell -ExecutionPolicy Bypass -File .\setup_task_scheduler.ps1
```

Detalii pe fiecare pas → [docs/INSTALL.md](docs/INSTALL.md).

## Cerințe

- Windows 10/11 cu PowerShell
- Python 3.11+
- Cont Anthropic (API key, acces beta la Managed Agents)
- Cont Cloudflare (free tier)
- Cont Gmail cu 2FA activat (pentru App Password)
- VS Code sau alt editor pentru personalizarea system prompt-ului

## Costuri estimate

- **Anthropic**, ~$3-8/rulare săptămânală (Sonnet 4.6, ~500K tokens sesiune)
- **Cloudflare Workers**, free tier acoperă cu marjă (100k requests/zi)
- **Gmail SMTP**, gratuit

Total, ~$15-40/lună.

## Licență

MIT. Vezi [LICENSE](LICENSE).

## Autor original

Andrei Nicolae Popa. Concept preluat din pipeline-ul intern „Burduja Watcher" (monitor inițiative legislative parlamentar), portat generic pentru comunitatea diplomatică/jurdică.

## Suport

Deschide un issue pe GitHub pentru bug-uri sau întrebări arhitecturale. Pentru rafinarea prompt-ului, folosește Claude/ChatGPT ca asistent conversațional.
