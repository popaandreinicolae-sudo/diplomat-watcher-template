"""
Orchestrator săptămânal — Diplomat Watcher — monitor săptămânal teme.

Rulează prin GitHub Actions cron, vineri ~15:30 Europe/Bucharest.

Flow:
  1. Citește configurarea din mediu (API keys, IDs).
  2. Creează sesiune Managed Agents cu memory store atașat.
  3. Stream-first: deschide stream, trimite kickoff, așteaptă terminal.
  4. Listează + descarcă /mnt/session/outputs/ (raport.md/.html/.ics + _status.json).
  5. Decide destinatari (admin only dacă is_draft sau infrastructure_down).
  6. Trimite mail cu hash SHA-256 în footer.

Variabile de mediu obligatorii:
  ANTHROPIC_API_KEY
  WATCHER_AGENT_ID
  WATCHER_ENV_ID
  WATCHER_MEMORY_STORE_ID
  GMAIL_USER             (= popa.andrei.nicolae@gmail.com)
  GMAIL_APP_PASSWORD     (16-char Gmail App Password, fără spații)
  ADMIN_EMAIL            (= popa.andrei.nicolae@gmail.com)

Variabile opționale:
  BENEFICIAR_EMAIL           (= beneficiar@example.com). Dacă lipsește sau raportul
                         e DRAFT, mailul merge doar la admin.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import anthropic
import httpx

from email_sender import EmailConfig, send_report

PROXY_BASE = "https://YOUR-WORKER-SUBDOMAIN.workers.dev/?url="
# 16.05.2026: cdep.ro a migrat URL-urile la prefix /ords/pls/...
# Vechiul /pls/parlam/... returnează 404 → 522 cascade.
PRELAUNCH_HEALTHCHECK_URL = (
    "https://www.cdep.ro/ords/pls/parlam/structura2015.mp?idm=46&leg=2024&cam=2&idl=1"
)

BUCHAREST = ZoneInfo("Europe/Bucharest")

KICKOFF_MESSAGE = """\
Execută workflow-ul săptămânal de monitorizare conform system prompt-ului tău.

Memory store-ul „watcher-state" e mountat la /mnt/memory/watcher-state/.
Citește state-ul precedent din /mnt/memory/watcher-state/state.json
(poate fi gol/lipsă la prima rulare — generează BASELINE și menționează asta
în raport).

La sfârșit scrie OBLIGATORIU în /mnt/session/outputs/:
  • raport_watcher_YYYY-MM-DD.md
  • raport_watcher_YYYY-MM-DD.html
  • raport_watcher_YYYY-MM-DD.ics
  • _status.json (sumar pentru orchestrator — vezi PASUL 12 din prompt)

ȘI copii ale celor 3 rapoarte în /mnt/memory/watcher-state/rapoarte/.
ȘI state.json actualizat în /mnt/memory/watcher-state/state.json.

Confirmă scurt când termini ("Raport generat."). NU repeta conținutul
raportului în mesaj — orchestratorul îl citește din fișiere.
"""

# Pe ce status-uri ne oprim din streaming.
TERMINAL_STOP_REASONS = {"end_turn", "retries_exhausted"}


def env_or_die(name: str) -> str:
    val = os.environ.get(name)
    if not val:
        print(f"ERROR: variabila de mediu {name} nu e setată.", file=sys.stderr)
        sys.exit(1)
    return val


def env_optional(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def wait_for_cdep_up(
    max_attempts: int = 20,
    wait_between_s: int = 60,
) -> tuple[bool, list[str]]:
    """
    Face polling pe cdep.ro prin proxy până e UP (upstream 200) sau până se
    epuizează `max_attempts` (default: 20 încercări × 60s = 20 min total).

    Întoarce (success, log_lines).

    Asta evită să creezi sesiune Anthropic care va eșua la PASUL 1
    (infrastructure_down) — economisind ~$3-5 per attempt eșuat.
    """
    log: list[str] = []
    proxy_url = PROXY_BASE + quote(PRELAUNCH_HEALTHCHECK_URL, safe="")

    for attempt in range(1, max_attempts + 1):
        t0 = time.monotonic()
        try:
            with httpx.Client(timeout=30.0) as client:
                r = client.get(proxy_url)
            elapsed = time.monotonic() - t0
            upstream_status = r.headers.get("x-proxy-upstream-status", "?")
            line = (
                f"[prelaunch] attempt {attempt}/{max_attempts}: "
                f"proxy={r.status_code}, upstream={upstream_status}, "
                f"{elapsed:.1f}s, {len(r.content)}B"
            )
            print(line)
            log.append(line)

            if r.status_code == 200 and upstream_status == "200":
                msg = f"[prelaunch] cdep.ro UP la attempt {attempt}. Pornesc sesiunea."
                print(msg)
                log.append(msg)
                return True, log
        except (httpx.HTTPError, OSError) as e:
            line = f"[prelaunch] attempt {attempt}/{max_attempts}: eroare proxy: {e}"
            print(line)
            log.append(line)

        if attempt < max_attempts:
            print(f"[prelaunch] cdep.ro down, aștept {wait_between_s}s...")
            time.sleep(wait_between_s)

    msg = (
        f"[prelaunch] cdep.ro down după {max_attempts} încercări "
        f"({max_attempts * wait_between_s // 60} min total). "
        f"Skip sesiune Anthropic, trimit mail [INFRA] direct."
    )
    print(msg)
    log.append(msg)
    return False, log


_STREAM_RETRYABLE_EXC = (
    httpx.RemoteProtocolError,
    httpx.ReadError,
    httpx.ReadTimeout,
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.WriteError,
    anthropic.APIConnectionError,
)


ALLOWED_FETCH_HOSTS = {
    "www.cdep.ro",
    "cdep.ro",
    "www.senat.ro",
    "senat.ro",
    "www.clr.ro",
    "clr.ro",
    "www.ces.ro",
    "ces.ro",
    "monitoruloficial.ro",
    "www.monitoruloficial.ro",
    "legislatie.just.ro",
    "web.archive.org",
    "archive.org",
}


_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


_LOCAL_BYPASS_PATHS = (
    "/ords/pls/proiecte/",
    "/ords/pls/parlam/",
    "/ords/pls/caseta/",
)


def _is_local_bypass_url(url: str) -> bool:
    low = url.lower()
    if low.endswith(".pdf") or ".pdf?" in low:
        return True
    return any(p in low for p in _LOCAL_BYPASS_PATHS)


def _fetch_local(url: str) -> tuple[int, str]:
    """
    Fetch direct din IP RO al masinii utilizator, ocolind proxy-ul Cloudflare.
    WAF cdep.ro returneaza 401 pentru IP-uri Cloudflare pe `/ords/pls/proiecte/`,
    dar accepta IP RO. PDF-urile la fel, plus depasesc free tier worker.

    Pentru PDF: extrage textul cu pypdf si returneaza paginile concatenate.
    Pentru HTML: returneaza body raw.
    """
    try:
        with httpx.Client(timeout=120.0, follow_redirects=True) as c:
            r = c.get(url, headers={"User-Agent": _BROWSER_UA})
    except (httpx.HTTPError, OSError) as e:
        return 0, f"Eroare network local: {e}"

    if r.status_code != 200:
        return r.status_code, f"HTTP {r.status_code} la fetch local: {url[:120]}"

    is_pdf = url.lower().endswith(".pdf") or ".pdf?" in url.lower() or (
        r.headers.get("content-type", "").lower().startswith("application/pdf")
    )

    if not is_pdf:
        text = r.text
        print(
            f"[fetch_tool] HTML descarcat local {url[:80]} "
            f"({len(r.content)}B)"
        )
        return 200, text

    try:
        from io import BytesIO

        from pypdf import PdfReader

        reader = PdfReader(BytesIO(r.content))
        pages = []
        for i, page in enumerate(reader.pages, 1):
            txt = (page.extract_text() or "").strip()
            if txt:
                pages.append(f"--- Pagina {i} ---\n{txt}")
        text = "\n\n".join(pages) if pages else "(PDF fara text extractibil)"
        print(
            f"[fetch_tool] PDF descarcat local {url[:80]} "
            f"({len(r.content)}B, {len(reader.pages)} pagini, {len(text)} car. text)"
        )
        return 200, text
    except Exception as e:
        return 200, f"PDF descarcat ({len(r.content)}B), extractie esuata: {e}"


def _fetch_pdf_local(url: str) -> tuple[int, str]:
    return _fetch_local(url)


def fetch_via_proxy(
    target_url: str, max_retries: int = 10, base_wait: float = 5.0
) -> tuple[int, str]:
    """
    Fetch un URL prin proxy-ul Cloudflare cu retry agresiv.
    Întoarce (upstream_status, body_text). Pe orice eroare HTTP/network,
    upstream_status=0 și body_text = mesajul de eroare.

    Exceptii rutare directa locala (IP RO al masinii utilizator):
    - URL-uri PDF (extragere lead-semnatar)
    - URL-uri cdep.ro `/ords/pls/proiecte/`, `/ords/pls/parlam/`,
      `/ords/pls/caseta/` (WAF cdep.ro returneaza 401 pentru IP-uri
      Cloudflare pe aceste cai, dar accepta IP RO local)

    Until 10 retries cu wait constant base_wait*attempt — da cdep.ro
    timp sa iasa din eventuale ferestre de downtime.

    Daca proxy-ul returneaza 401 dupa un retry, fallback automat local.
    """
    if _is_local_bypass_url(target_url):
        return _fetch_local(target_url)

    proxy_url = PROXY_BASE + quote(target_url, safe="")
    last_status = 0
    last_body = ""

    for attempt in range(1, max_retries + 1):
        try:
            with httpx.Client(timeout=45.0) as client:
                r = client.get(proxy_url)
            upstream = int(r.headers.get("x-proxy-upstream-status", r.status_code))
            last_status = upstream
            last_body = r.text
            if upstream == 200:
                print(
                    f"[fetch_tool] OK {target_url[:80]} (attempt {attempt}/{max_retries}, "
                    f"{len(r.content)}B)"
                )
                return upstream, r.text
            if upstream in (301, 302, 304):
                return upstream, r.text
            if upstream == 401 and attempt >= 2:
                print(
                    f"[fetch_tool] proxy 401 dupa {attempt} retry-uri → fallback local IP RO"
                )
                return _fetch_local(target_url)
            print(
                f"[fetch_tool] upstream {upstream} (attempt {attempt}/{max_retries}) "
                f"pentru {target_url[:80]}"
            )
        except (httpx.HTTPError, OSError) as e:
            last_body = f"Eroare network: {e}"
            print(f"[fetch_tool] network error attempt {attempt}: {e}")

        if attempt < max_retries:
            time.sleep(base_wait)

    if last_status == 401:
        print(f"[fetch_tool] proxy 401 final → fallback local IP RO")
        return _fetch_local(target_url)

    return last_status, last_body


def _handle_custom_tool_use(client, session_id, event) -> None:
    """Răspunde la agent.custom_tool_use cu user.custom_tool_result."""
    tool_name = getattr(event, "name", None) or getattr(event, "tool_name", None)
    tool_use_id = getattr(event, "id", None)
    tool_input = getattr(event, "input", None) or {}

    print(f"[tool_call] {tool_name} input={tool_input}")

    if tool_name != "fetch_cdep_page":
        result_text = f"Tool necunoscut: {tool_name}"
        is_error = True
    else:
        target = (tool_input or {}).get("url", "").strip()
        if not target:
            result_text = "EROARE: parametrul 'url' lipsă."
            is_error = True
        else:
            try:
                from urllib.parse import urlparse

                parsed = urlparse(target)
            except Exception as e:
                result_text = f"EROARE: URL invalid: {e}"
                is_error = True
            else:
                if parsed.hostname not in ALLOWED_FETCH_HOSTS:
                    result_text = (
                        f"EROARE: host '{parsed.hostname}' NU e pe lista albă. "
                        f"Permise: {sorted(ALLOWED_FETCH_HOSTS)}"
                    )
                    is_error = True
                else:
                    upstream, body = fetch_via_proxy(target)
                    if upstream == 200:
                        result_text = body
                        is_error = False
                    else:
                        result_text = (
                            f"EROARE upstream {upstream} pentru {target} "
                            f"(după 10 retry-uri). Body: {body[:500]}"
                        )
                        is_error = True

    client.beta.sessions.events.send(
        session_id=session_id,
        events=[
            {
                "type": "user.custom_tool_result",
                "custom_tool_use_id": tool_use_id,
                "content": [{"type": "text", "text": result_text}],
                "is_error": is_error,
            }
        ],
    )
    print(
        f"[tool_call] response trimis (is_error={is_error}, len={len(result_text)}B)"
    )


def _handle_event(client, session_id: str, event) -> str:
    """
    Returnează „terminal" dacă sesiunea s-a terminat și loop-ul trebuie oprit,
    altfel „continue".
    """
    etype = event.type

    if etype == "session.status_terminated":
        print("[stream] session terminated")
        return "terminal"

    if etype == "session.status_idle":
        stop = getattr(event, "stop_reason", None)
        stop_type = getattr(stop, "type", None) if stop else None
        if stop_type == "requires_action":
            # Așteaptă un user.custom_tool_result — îl trimitem când vedem
            # event.agent.custom_tool_use.
            print(f"[stream] idle requires_action: {stop}")
            return "continue"
        print(f"[stream] session idle (stop_reason={stop_type})")
        return "terminal"

    if etype == "agent.custom_tool_use":
        _handle_custom_tool_use(client, session_id, event)
        return "continue"

    if etype == "agent.message":
        for block in event.content:
            btype = getattr(block, "type", None)
            if btype == "text":
                text = getattr(block, "text", "") or ""
                if text.strip():
                    print(f"[agent] {text.strip()[:300]}")

    elif etype == "session.error":
        err = getattr(event, "error", None)
        print(f"[stream] ERROR event: {err}")

    elif etype == "span.model_request_end":
        usage = getattr(event, "model_usage", None)
        if usage:
            print(
                f"[usage] in={getattr(usage, 'input_tokens', 0)} "
                f"out={getattr(usage, 'output_tokens', 0)} "
                f"cache_read={getattr(usage, 'cache_read_input_tokens', 0)}"
            )

    return "continue"


def stream_until_terminal(
    client: anthropic.Anthropic,
    session_id: str,
    max_reconnects: int = 6,
) -> None:
    """
    Deschide stream înainte de send (stream-first), trimite kickoff o dată,
    drenează evenimentele până la stare terminală.

    Pe drop de SSE (RemoteProtocolError, ReadTimeout etc.) reconectează și
    consolidează istoricul prin events.list() — deduplică pe event.id ca să
    nu re-proceseze evenimente deja văzute. Vezi
    shared/managed-agents-client-patterns.md → Lossless stream reconnect.
    """

    seen_event_ids: set[str] = set()
    kickoff_sent = False

    for attempt in range(max_reconnects + 1):
        try:
            with client.beta.sessions.events.stream(
                session_id=session_id
            ) as stream:
                if not kickoff_sent:
                    client.beta.sessions.events.send(
                        session_id=session_id,
                        events=[
                            {
                                "type": "user.message",
                                "content": [
                                    {"type": "text", "text": KICKOFF_MESSAGE}
                                ],
                            }
                        ],
                    )
                    kickoff_sent = True
                else:
                    # Pe reconnect, drenează istoricul pierdut prin events.list
                    print(
                        f"[stream] reconnect #{attempt} — drenez istoric via events.list"
                    )
                    history = client.beta.sessions.events.list(
                        session_id=session_id, limit=1000
                    )
                    for ev in history.data:
                        eid = getattr(ev, "id", None)
                        if eid and eid in seen_event_ids:
                            continue
                        if eid:
                            seen_event_ids.add(eid)
                        if _handle_event(client, session_id, ev) == "terminal":
                            return

                for event in stream:
                    eid = getattr(event, "id", None)
                    if eid and eid in seen_event_ids:
                        continue
                    if eid:
                        seen_event_ids.add(eid)
                    if _handle_event(client, session_id, event) == "terminal":
                        return

                # Stream s-a închis fără session.status_terminated/idle —
                # verifică status real și decide dacă continui.
                s = client.beta.sessions.retrieve(session_id=session_id)
                print(f"[stream] stream închis natural; session.status={s.status}")
                if s.status in ("idle", "terminated"):
                    return
                # altfel fall-through la retry

        except _STREAM_RETRYABLE_EXC as e:
            if attempt >= max_reconnects:
                raise
            wait = min(2 ** attempt, 30)
            print(
                f"[stream] {type(e).__name__}: {e} — reconnect #{attempt + 1} în {wait}s"
            )
            time.sleep(wait)

    raise RuntimeError(
        f"Stream max reconnects ({max_reconnects}) depășit pentru sesiunea {session_id}"
    )


def wait_for_status_settle(
    client: anthropic.Anthropic, session_id: str, max_wait_s: float = 5.0
) -> str:
    """
    Stream-ul emite session.status_idle puțin înaintea write-back-ului
    de status. Dă timp să se sedimenteze înainte de file listing.
    """

    deadline = time.monotonic() + max_wait_s
    last_status = ""
    while time.monotonic() < deadline:
        s = client.beta.sessions.retrieve(session_id=session_id)
        last_status = s.status
        if s.status != "running":
            return last_status
        time.sleep(0.3)
    return last_status


def download_outputs(
    client: anthropic.Anthropic, session_id: str, dest: Path
) -> dict[str, Path]:
    """
    Listează fișiere scope-uite la sesiune și le descarcă local.
    Întoarce dict {filename: local_path}.
    """

    dest.mkdir(parents=True, exist_ok=True)
    downloaded: dict[str, Path] = {}

    # Indexing lag ~1-3s între idle și apariția fișierelor în files.list
    for attempt in range(4):
        files_iter = client.beta.files.list(
            scope_id=session_id,
            betas=["managed-agents-2026-04-01"],
        )
        files = list(files_iter)
        if files:
            break
        print(f"[download] încercare {attempt + 1}/4 — niciun fișier încă, aștept 2s")
        time.sleep(2)
    else:
        files = []

    for f in files:
        local_path = dest / f.filename
        try:
            resp = client.beta.files.download(f.id)
            resp.write_to_file(local_path)
            downloaded[f.filename] = local_path
            print(f"[download] {f.filename} ({f.size_bytes} bytes)")
        except Exception as e:
            print(f"[download] EROARE la {f.filename}: {e}")

    return downloaded


def build_subject_and_body(
    status: dict, session_id: str, today_buc: datetime
) -> tuple[str, str, bool, bool]:
    """
    Returnează (subject, body, is_draft, infrastructure_down).
    """

    today_str_dot = today_buc.strftime("%d.%m.%Y")
    today_str = today_buc.strftime("%Y-%m-%d")

    is_draft = bool(
        status.get("is_draft", True) or not status.get("self_check_passed", False)
    )
    infrastructure_down = bool(status.get("infrastructure_down", False))
    is_baseline = bool(status.get("is_baseline", False))

    if infrastructure_down:
        prefix = "[INFRA] "
    elif is_draft:
        prefix = "[VERIF NECESAR] "
    elif is_baseline:
        prefix = "[BASELINE] "
    else:
        prefix = ""

    n_critic = status.get("n_critic", "?")
    n_atentie = status.get("n_atentie", "?")
    n_adopt = status.get("n_adopt", "?")
    n_nou = status.get("n_nou", "?")

    if is_baseline:
        # La baseline n-avem DIFF (NOI/MODIFICATE/ADOPTATE), doar lookahead.
        subject = (
            f"{prefix}Raport săptămânal {today_str_dot} — "
            f"{n_critic}C / {n_atentie}A (baseline, fără DIFF)"
        )
    else:
        subject = (
            f"{prefix}Raport săptămânal {today_str_dot} — "
            f"{n_critic}C / {n_atentie}A / {n_adopt}adopt / {n_nou}NOI"
        )

    n_prim = status.get("n_prim", "?")
    n_co = status.get("n_co", "?")
    n_mod = status.get("n_mod", "?")

    body_lines = [
        "Bună ziua,",
        "",
        "Atașat este raportul automat săptămânal cu stadiul inițiativelor",
        "legislative inițiate sau co-inițiate de domnul deputat",
        "beneficiar.",
        "",
        f"Generat: {today_buc.strftime('%A, %d.%m.%Y, ora %H:%M')} (Europe/Bucharest)",
        f"Săptămâna acoperită: {status.get('saptamana_acoperita', '(necalculată)')}",
        "",
        "Sumar:",
        f"  • Inițiator principal (PRIM):     {n_prim}",
        f"  • Co-inițiator (CO):              {n_co}",
        f"  • CRITIC săptămâna viitoare:      {n_critic}",
        f"  • ATENȚIE (8–14 zile):            {n_atentie}",
        f"  • Schimbări săptămâna aceasta:    {n_mod} MOD · {n_nou} NOI",
        f"  • Promulgate / adoptate cumulat:  {n_adopt}",
        "",
        "Atașamente:",
        f"  • raport_watcher_{today_str}.md   — versiune text completă",
        f"  • raport_watcher_{today_str}.html — versiune HTML cu design",
        f"  • raport_watcher_{today_str}.ics  — calendar invite (CRITIC + ATENȚIE)",
        "",
        "Surse oficiale verificate: cdep.ro, senat.ro, clr.ro (Consiliul",
        "Legislativ), ces.ro (Consiliul Economic și Social), Monitorul Oficial.",
        "",
        "Pentru orice nelămurire, contactați coordonatorul tehnic.",
    ]
    body = "\n".join(body_lines)

    if infrastructure_down:
        body = (
            "ATENȚIE: Infrastructura cdep.ro / senat.ro a fost indisponibilă.\n"
            "Nu s-a generat raport complet. Retry sugerat duminică.\n\n"
            + body
        )

    if is_draft and not infrastructure_down:
        body = (
            "ATENȚIE: Raportul a eșuat verificările interne. NU a fost\n"
            "trimis la deputat. Verifică _status.json pentru detalii.\n\n"
            + body
        )

    return subject, body, is_draft, infrastructure_down


def build_admin_anomalies_email(status: dict, session_id: str, today_str_dot: str) -> str:
    """
    Construiește body-ul mailului separat trimis DOAR la admin cu
    anomaliile detectate. Burduja NU vede acest mail.
    """
    anomalies = status.get("anomalies") or []
    anomalies_count = status.get("anomalies_count", len(anomalies))

    lines = [
        f"Notă internă administrator (Andrei) — raport {today_str_dot}",
        "",
        f"Sesiune Anthropic: {session_id}",
        f"Anomalii detectate: {anomalies_count}",
        "",
        "Lista (din _status.json, NU vizibilă în raport):",
        "",
    ]
    if not anomalies:
        lines.append("  (lista goală — _status.json nu conține detalii)")
    else:
        for i, a in enumerate(anomalies, 1):
            atype = a.get("type", "alt_tip")
            severity = a.get("severity", "?")
            pl_x = a.get("pl_x") or "—"
            msg = a.get("msg", "")
            lines.append(f"  {i}. [{severity.upper()}] {atype} · {pl_x}")
            lines.append(f"     {msg}")
            lines.append("")
    lines.extend(
        [
            "",
            "Anomaliile sunt analizate doar de tine (juristul administrator).",
            "Burduja NU primește acest mail.",
        ]
    )
    return "\n".join(lines)


def send_failure_email(
    email_config: EmailConfig,
    admin_email: str,
    subject_suffix: str,
    body_text: str,
) -> None:
    """Trimite mail de eroare doar la admin, fără atașamente."""
    try:
        send_report(
            email_config,
            recipients=[admin_email],
            subject=f"[EROARE] Watcher Weekly — {subject_suffix}",
            body_text=body_text,
            attachments=[],
        )
    except Exception as e:
        print(f"[fatal] eșec trimitere mail eroare: {e}", file=sys.stderr)


def main() -> int:
    api_key = env_or_die("ANTHROPIC_API_KEY")
    agent_id = env_or_die("WATCHER_AGENT_ID")
    env_id = env_or_die("WATCHER_ENV_ID")
    memory_store_id = env_or_die("WATCHER_MEMORY_STORE_ID")
    smtp_user = env_or_die("GMAIL_USER")
    smtp_password = env_or_die("GMAIL_APP_PASSWORD")
    admin_email = env_or_die("ADMIN_EMAIL")
    deputy_email = env_optional("BENEFICIAR_EMAIL")

    email_config = EmailConfig(smtp_user=smtp_user, smtp_password=smtp_password)

    today_buc = datetime.now(BUCHAREST)
    today_str = today_buc.strftime("%Y-%m-%d")
    today_str_dot = today_buc.strftime("%d.%m.%Y")
    title = f"Watcher Weekly — {today_str}"

    # Pre-launch health-check: așteaptă cdep.ro UP până la 20 min înainte
    # să creăm sesiunea Anthropic. Asta evită cheltuirea de tokens când
    # cdep.ro e jos (pattern observat: instabil cu ferestre de uptime).
    print(f"[{today_buc.isoformat()}] Pre-launch: verific cdep.ro prin proxy...")
    cdep_up, prelaunch_log = wait_for_cdep_up()

    if not cdep_up:
        # Cdep.ro a rămas jos 20 min consecutive. Trimitem mail [INFRA]
        # direct, fără să creăm sesiune Anthropic (economisim tokens).
        body = (
            f"ATENȚIE: cdep.ro a fost indisponibil 20 minute consecutive prin proxy.\n"
            f"Niciun raport generat — sesiune Anthropic NU a fost creată\n"
            f"(economisire tokens).\n\n"
            f"Log pre-launch:\n"
            + "\n".join(f"  {line}" for line in prelaunch_log)
            + f"\n\nRetry automat la urmatoarea rulare cron sau manual din\n"
            f"GitHub Actions (workflow_dispatch).\n"
        )
        send_failure_email(
            email_config,
            admin_email,
            f"{today_str_dot} — cdep.ro down 20 min",
            body,
        )
        print("[prelaunch] cdep.ro down 20 min, mail trimis, EXIT 0.")
        return 0

    client = anthropic.Anthropic(api_key=api_key)

    print(f"[{today_buc.isoformat()}] Pornind sesiune: {title}")

    try:
        session = client.beta.sessions.create(
            agent=agent_id,
            environment_id=env_id,
            title=title,
            resources=[
                {
                    "type": "memory_store",
                    "memory_store_id": memory_store_id,
                    "access": "read_write",
                }
            ],
            metadata={"week": today_str, "trigger": "github-actions"},
        )
    except Exception as e:
        send_failure_email(
            email_config,
            admin_email,
            today_str,
            f"sessions.create a eșuat: {e!r}",
        )
        raise

    print(f"[session] creat: {session.id} (status={session.status})")

    try:
        stream_until_terminal(client, session.id)
    except Exception as e:
        send_failure_email(
            email_config,
            admin_email,
            today_str,
            f"streaming a eșuat pentru session {session.id}: {e!r}",
        )
        raise

    final_status = wait_for_status_settle(client, session.id)
    print(f"[session] status final: {final_status}")

    output_dir = Path(tempfile.mkdtemp(prefix="burduja_outputs_"))
    downloaded = download_outputs(client, session.id, output_dir)

    if not downloaded:
        send_failure_email(
            email_config,
            admin_email,
            today_str,
            (
                f"Sesiunea {session.id} a terminat fără să scrie fișiere în "
                f"/mnt/session/outputs/.\n\n"
                f"Inspectează cu:\n"
                f"  ant beta:sessions:events list --session-id {session.id}"
            ),
        )
        return 2

    status_path = downloaded.get("_status.json")
    status: dict = {}
    if status_path and status_path.exists():
        try:
            status = json.loads(status_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            print(f"[status] _status.json invalid: {e}")

    subject, body, is_draft, infra_down = build_subject_and_body(
        status, session.id, today_buc
    )

    if is_draft or infra_down or not deputy_email:
        recipients = [admin_email]
    else:
        recipients = [admin_email, deputy_email]

    attachments = sorted(
        path for name, path in downloaded.items() if name != "_status.json"
    )

    print(f"[email] subject: {subject}")
    print(f"[email] recipients: {recipients}")
    print(f"[email] atașamente: {[p.name for p in attachments]}")

    hashes = send_report(
        email_config,
        recipients=recipients,
        subject=subject,
        body_text=body,
        attachments=attachments,
    )

    for name, digest in hashes.items():
        print(f"[hash] {name} = {digest}")

    # Mail SEPARAT la admin cu anomaliile (NU vizibil deputatului).
    # Trimitem doar dacă există anomalies > 0 sau lista nevidă.
    anomalies = status.get("anomalies") or []
    anomalies_count = status.get("anomalies_count", len(anomalies))
    if anomalies_count and not infra_down:
        admin_body = build_admin_anomalies_email(status, session.id, today_str_dot)
        admin_subject = (
            f"[ADMIN] Burduja {today_str_dot} — {anomalies_count} anomalii"
        )
        try:
            send_report(
                email_config,
                recipients=[admin_email],
                subject=admin_subject,
                body_text=admin_body,
                attachments=[],
            )
            print(
                f"[admin-mail] trimis cu {anomalies_count} anomalii (DOAR la admin)"
            )
        except Exception as e:
            print(f"[admin-mail] eșec trimitere: {e}", file=sys.stderr)

    print("[done]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
