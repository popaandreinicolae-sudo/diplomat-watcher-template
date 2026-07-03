"""
Trimite raportul săptămânal pe email via Gmail SMTP.

Calculează SHA-256 pentru fiecare atașament și-l include în footer pentru
verificare integritate.
"""

from __future__ import annotations

import hashlib
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from pathlib import Path

GMAIL_SMTP_HOST = "smtp.gmail.com"
GMAIL_SMTP_PORT = 465  # SSL


@dataclass(frozen=True)
class EmailConfig:
    smtp_user: str
    smtp_password: str
    sender_address: str = ""

    @property
    def from_addr(self) -> str:
        return self.sender_address or self.smtp_user


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


TEXT_LIKE_SUFFIXES = {".md", ".html", ".htm", ".ics", ".txt", ".csv"}

# Suffixe care primesc BOM UTF-8 ca să forțeze Notepad/Gmail-preview să
# detecteze automat encoding-ul UTF-8 (default Windows e CP1252 = mojibake).
# .ics e EXCLUS — RFC 5545 nu garantează că BOM e tolerat de toți parser-ii
# de calendar (Outlook/Apple).
BOM_SUFFIXES = {".md", ".html", ".htm", ".txt"}
UTF8_BOM = "﻿"


def _attachment_mime(name: str) -> tuple[str, str]:
    suffix = Path(name).suffix.lower()
    if suffix == ".md":
        return "text", "markdown"
    if suffix == ".html" or suffix == ".htm":
        return "text", "html"
    if suffix == ".ics":
        return "text", "calendar"
    if suffix == ".json":
        return "application", "json"
    if suffix == ".docx":
        return (
            "application",
            "vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
    return "application", "octet-stream"


def _is_text_like(name: str) -> bool:
    return Path(name).suffix.lower() in TEXT_LIKE_SUFFIXES


def send_report(
    config: EmailConfig,
    *,
    recipients: list[str],
    subject: str,
    body_text: str,
    attachments: list[Path],
) -> dict[str, str]:
    """
    Trimite mailul cu atașamente. Returnează dict {filename: sha256} pentru log.

    `recipients` se scurtează la valori unice non-vide.
    """

    clean_recipients = [r.strip() for r in recipients if r and r.strip()]
    if not clean_recipients:
        raise ValueError("Niciun destinatar valid.")

    hashes: dict[str, str] = {}
    for att in attachments:
        if not att.exists():
            raise FileNotFoundError(f"Atașament lipsă: {att}")
        hashes[att.name] = _sha256_file(att)

    hash_block_lines = ["", "Hash integritate (SHA-256):"]
    hash_block_lines.extend(
        f"  {name} = {digest}" for name, digest in hashes.items()
    )
    full_body = body_text.rstrip() + "\n" + "\n".join(hash_block_lines) + "\n"

    msg = EmailMessage()
    msg["From"] = config.from_addr
    msg["To"] = ", ".join(clean_recipients)
    msg["Subject"] = subject
    msg.set_content(full_body)

    for att in attachments:
        maintype, subtype = _attachment_mime(att.name)
        if _is_text_like(att.name):
            # Pentru text/* trimitem string + charset utf-8 explicit ca să
            # nu ajungă atașamentul la us-ascii și să corupă diacriticele
            # românești. Python `add_attachment(str, ...)` rutează spre
            # set_text_content care acceptă DOAR subtype + charset (NU și
            # maintype — implicit "text"). Asta e tot ce ne trebuie.
            content = att.read_text(encoding="utf-8")
            # Adaugă BOM UTF-8 (dacă nu există deja) pentru .md/.html/.txt —
            # forțează Notepad/Gmail-preview să detecteze UTF-8 automat.
            if Path(att.name).suffix.lower() in BOM_SUFFIXES:
                if not content.startswith(UTF8_BOM):
                    content = UTF8_BOM + content
            msg.add_attachment(
                content,
                subtype=subtype,
                filename=att.name,
                charset="utf-8",
            )
        else:
            with att.open("rb") as f:
                msg.add_attachment(
                    f.read(),
                    maintype=maintype,
                    subtype=subtype,
                    filename=att.name,
                )

    context = ssl.create_default_context()
    with smtplib.SMTP_SSL(
        GMAIL_SMTP_HOST, GMAIL_SMTP_PORT, context=context, timeout=60
    ) as server:
        server.login(config.smtp_user, config.smtp_password)
        server.send_message(msg)

    return hashes
