"""ERCOT's archive of old reports, which needs a free account.

ERCOT's open page drops most reports after days or weeks. The archive keeps them for years, one by one and as
monthly files. This is for filling in past months from one laptop. Nothing that runs every day reads it, so the
project never depends on the account.

The three values come from .env, which git ignores. They go to ERCOT's sign-in page and its API in the body and the
headers of a request, never in an address, and no message printed here repeats them.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import requests

from .. import config
from . import http

NAMES = ("ERCOT_USERNAME", "ERCOT_PASSWORD", "ERCOT_SUBSCRIPTION_KEY")
SIGN_IN = "https://ercotb2c.b2clogin.com/ercotb2c.onmicrosoft.com/B2C_1_PUBAPI-ROPC-FLOW/oauth2/v2.0/token"
CLIENT = "fec253ea-0d06-4272-a5e6-b478baeecd70"             # ERCOT's public number for this sign-in, from its guide
API = "https://api.ercot.com/api/public-reports"
PAUSE = 2.1                     # seconds between requests: ERCOT allows 30 a minute
TOKEN_FOR = 50 * 60             # a token lasts an hour
MOST_FILES = 1000               # in one download, by ERCOT's limit

# What the study could read from it for Texas.
REPORTS = {
    "NP6-86-CD": "what each line's limit cost, by dispatch run",
    "NP6-788-CD": "prices by dispatch run",
    "NP1-346-ER": "plants that went out without a plan",
    "NP3-233-CD": "plant capacity on outage",
    "NP4-732-CD": "wind output and its forecast",
    "NP4-737-CD": "solar output and its forecast",
}


class NotSetUp(RuntimeError):
    """The account's values are not in .env yet."""


class Refused(RuntimeError):
    """ERCOT turned a request down."""


@dataclass(frozen=True)
class File:
    doc_id: int
    name: str
    posted: pd.Timestamp


def account(path: Path | None = None) -> dict[str, str]:
    """The three values, as typed. A password can hold an equals sign or a hash, so everything after the first
    equals sign counts, less any space at the ends."""
    path = Path(path or config.ROOT / ".env")
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    typed = {name.strip(): value.strip() for name, _, value in (line.partition("=") for line in lines)}
    empty = [name for name in NAMES if not typed.get(name)]
    if empty:
        raise NotSetUp(f"ERCOT's account is not set up. Still empty in {path.name}: {', '.join(empty)}")
    return {name: typed[name] for name in NAMES}


class Archive:
    """One signed-in visit. Requests are spaced out, and a token is replaced before it runs out."""

    def __init__(self, account: dict[str, str], send=requests.request, wait=time.sleep, clock=time.monotonic):
        self._account, self._send, self._wait, self._clock = account, send, wait, clock
        self._token, self._token_at, self._last = None, 0.0, None

    def _sign_in(self) -> str:
        if self._token is None or self._clock() - self._token_at > TOKEN_FOR:
            reply = self._send("POST", SIGN_IN, timeout=60, headers={"User-Agent": http.USER_AGENT}, data={
                "username": self._account["ERCOT_USERNAME"], "password": self._account["ERCOT_PASSWORD"], "grant_type": "password",
                "scope": f"openid {CLIENT} offline_access", "client_id": CLIENT, "response_type": "id_token"})
            token = reply.json().get("id_token") if reply.status_code == 200 else None
            if not token:
                code = re.search(r"AADB2C\d+", reply.text)
                raise Refused(f"ERCOT turned the sign-in down ({code.group() if code else reply.status_code}). Check ERCOT_USERNAME and ERCOT_PASSWORD in "
                              ".env: the email and password of the account, with no spaces or quotes around them.")
            self._token, self._token_at = token, self._clock()
        return self._token

    def _ask(self, method: str, path: str, **sent) -> requests.Response:
        renewed = False
        for attempt in range(6):
            token = self._sign_in()
            if self._last is not None and (left := PAUSE - (self._clock() - self._last)) > 0:
                self._wait(left)
            self._last = self._clock()
            reply = self._send(method, API + path, timeout=300, headers={
                "Ocp-Apim-Subscription-Key": self._account["ERCOT_SUBSCRIPTION_KEY"], "Authorization": f"Bearer {token}"}, **sent)
            if reply.status_code == 200:
                return reply
            if reply.status_code == 401 and not renewed:
                self._token, renewed = None, True
            elif reply.status_code == 429:
                self._wait(60)
            elif reply.status_code >= 500:
                self._wait(10 * (attempt + 1))
            else:
                break
        why = {401: "It did not accept the key. Check ERCOT_SUBSCRIPTION_KEY in .env: the primary key on the account's profile page."
                    if "subscription key" in reply.text else "The sign-in worked, but it did not accept the token that came back.",
               403: "It turns away requests from outside the United States, and accounts that are not subscribed to its Public API."}
        raise Refused(f"ERCOT turned down {path} ({reply.status_code}). {why.get(reply.status_code, '')}".strip())

    def listed(self, report: str, kind: str, since: pd.Timestamp | None = None, until: pd.Timestamp | None = None) -> list[File]:
        """Every file of a report, oldest first, or those posted between two moments on ERCOT's clock. `kind` is "bundle"
        for monthly files and "archive" for single ones."""
        between = {} if since is None else {"postDatetimeFrom": since.isoformat(), "postDatetimeTo": until.isoformat()}
        out, page, pages = [], 1, 1
        while page <= pages:
            reply = self._ask("GET", f"/{kind}/{report.lower()}", params={"page": page, "size": MOST_FILES, **between}).json()
            pages = int((reply.get("_meta") or {}).get("totalPages") or 1)
            out += [File(int(f["docId"]), f["friendlyName"], pd.Timestamp(f["postDatetime"])) for f in reply.get(f"{kind}s") or []]
            page += 1
        return sorted(out, key=lambda f: (f.posted, f.name))

    def month(self, report: str, doc_id: int) -> bytes:
        """A monthly file, from the address ERCOT lists for it. Asking for the older price files by number is refused."""
        return self._zip(report, self._ask("GET", f"/bundle/{report.lower()}", params={"download": doc_id}))

    def download(self, report: str, doc_ids: list[int]) -> bytes:
        """These single files in one zip, as ERCOT packs them."""
        if len(doc_ids) > MOST_FILES:
            raise ValueError(f"ERCOT sends at most {MOST_FILES:,} files at a time, and {len(doc_ids):,} were asked for")
        return self._zip(report, self._ask("POST", f"/archive/{report.lower()}/download", json={"docIds": list(doc_ids)}))

    @staticmethod
    def _zip(report: str, reply: requests.Response) -> bytes:
        if not reply.content.startswith(b"PK"):
            raise Refused(f"what ERCOT sent for {report} is not a zip")
        return reply.content


def survey(archive: Archive, reports: dict[str, str] = REPORTS, log=print) -> None:
    """How far back the monthly files of each report go."""
    day = lambda t: f"{t:%B} {t.day}, {t.year}"             # noqa: E731
    for report, holds in reports.items():
        files = archive.listed(report, "bundle")
        log(f"{report}, {holds}: " + (f"{len(files):,} monthly files, posted {day(files[0].posted)} to {day(files[-1].posted)}" if files else "no monthly files"))
