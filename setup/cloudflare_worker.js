/**
 * Diplomat Watcher — Cloudflare Worker proxy
 *
 * Bypass pentru WAF-uri și geo-blocking pe surse guvernamentale/diplomatice.
 * Worker-ul rulează pe IP-uri Cloudflare (acceptate de majoritatea site-urilor
 * gov din UE și internațional).
 *
 * Folosire:
 *   GET https://YOUR-WORKER.workers.dev/?url=<URL_ENCODED>
 *
 * Proxy-ul validează host-ul țintă contra listei albe. Pe orice alt host, 403.
 *
 * PERSONALIZARE:
 *   Adaugă/scoate host-uri din ALLOWED_HOSTS după temele de interes.
 *   Exemplele de mai jos acoperă surse diplomatice UE/internaționale uzuale.
 */

const ALLOWED_HOSTS = new Set([
  // România MAE + Guvern
  "www.mae.ro",
  "mae.ro",
  "gov.ro",
  "www.gov.ro",

  // UE — instituții
  "eur-lex.europa.eu",
  "www.eur-lex.europa.eu",
  "eeas.europa.eu",
  "www.consilium.europa.eu",
  "consilium.europa.eu",
  "www.europarl.europa.eu",
  "ec.europa.eu",
  "commission.europa.eu",

  // Sancțiuni
  "www.sanctionsmap.eu",
  "sanctionsmap.eu",

  // ONU
  "www.un.org",
  "un.org",
  "treaties.un.org",
  "www.undp.org",
  "digitallibrary.un.org",

  // Consiliul Europei + CEDO
  "www.coe.int",
  "coe.int",
  "hudoc.echr.coe.int",
  "www.echr.coe.int",

  // OSCE
  "www.osce.org",
  "osce.org",

  // NATO
  "www.nato.int",
  "nato.int",

  // MAE-uri partenere (adaugă/scoate după interes)
  "www.diplomatie.gouv.fr",
  "www.state.gov",
  "www.gov.uk",
  "www.auswaertiges-amt.de",
  "www.mae.it",

  // Utile
  "web.archive.org",
  "archive.org",
]);

const BROWSER_HEADERS = {
  "User-Agent":
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 " +
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
  Accept:
    "text/html,application/xhtml+xml,application/xml;q=0.9," +
    "image/avif,image/webp,*/*;q=0.8",
  "Accept-Language": "ro-RO,ro;q=0.9,en-US;q=0.8,en;q=0.7,fr;q=0.6",
  "Cache-Control": "no-cache",
};

export default {
  async fetch(request) {
    const url = new URL(request.url);

    if (url.pathname === "/_status") {
      return new Response(
        JSON.stringify({
          ok: true,
          service: "diplomat-watcher-proxy",
          allowed_hosts: [...ALLOWED_HOSTS],
        }),
        { headers: { "content-type": "application/json" } }
      );
    }

    const target = url.searchParams.get("url");
    if (!target) {
      return new Response(
        "Missing ?url= parameter. Usage: /?url=<url-encoded-target>",
        { status: 400, headers: { "content-type": "text/plain" } }
      );
    }

    let parsedTarget;
    try {
      parsedTarget = new URL(target);
    } catch {
      return new Response("Invalid URL in ?url= parameter", { status: 400 });
    }

    if (!ALLOWED_HOSTS.has(parsedTarget.hostname)) {
      return new Response(
        `Host '${parsedTarget.hostname}' nu este pe lista albă. ` +
          `Hosts permise: ${[...ALLOWED_HOSTS].join(", ")}`,
        { status: 403, headers: { "content-type": "text/plain" } }
      );
    }

    let upstreamResponse;
    try {
      upstreamResponse = await fetch(parsedTarget.toString(), {
        method: request.method,
        headers: BROWSER_HEADERS,
      });
    } catch (e) {
      return new Response(
        `Eroare upstream catre ${parsedTarget.hostname}: ${e.message}`,
        { status: 502, headers: { "content-type": "text/plain" } }
      );
    }

    const responseHeaders = new Headers();
    const passthroughHeaders = [
      "content-type",
      "content-language",
      "last-modified",
      "etag",
    ];
    for (const h of passthroughHeaders) {
      const v = upstreamResponse.headers.get(h);
      if (v) responseHeaders.set(h, v);
    }
    responseHeaders.set("x-proxy-upstream-status", String(upstreamResponse.status));
    responseHeaders.set("x-proxy-upstream-host", parsedTarget.hostname);
    responseHeaders.set("x-proxy-source", "diplomat-watcher-cf-worker");

    const body = await upstreamResponse.arrayBuffer();
    return new Response(body, {
      status: upstreamResponse.status,
      headers: responseHeaders,
    });
  },
};
