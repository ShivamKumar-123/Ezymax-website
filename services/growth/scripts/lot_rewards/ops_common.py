"""Shared pieces of the cron-driven operations: server-time days, the ops folder layout, the log, the kill switch,
and the two internal HTTP calls the automation may make (support in-app notification, wallet adjustment credit).
Tokens are read from the environment and never logged."""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import config  # noqa: E402
from qualify import SERVER_UTC_OFFSET, server_day  # noqa: E402

UTC = timezone.utc
SCRIPTS = pathlib.Path(__file__).resolve().parent
TENANT = os.environ.get("TENANT_SLUG", "ezymex")


def ts(s: str) -> datetime:
    s = s.strip().replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    if "+" not in s[10:] and "-" not in s[10:]:
        s += "+00:00"
    return datetime.fromisoformat(s).astimezone(UTC)


def start_date() -> date:
    return server_day(ts(config.CAMPAIGN_START))


def end_date() -> date:
    return server_day(ts(config.CAMPAIGN_END))


def server_midnight(d: date) -> datetime:
    """00:00 server time of a server-time date, as a UTC instant."""
    return datetime(d.year, d.month, d.day, tzinfo=UTC) - SERVER_UTC_OFFSET


def today_server(now: datetime | None = None) -> date:
    return server_day(now or datetime.now(UTC))


def day_index(d: date) -> int:
    """Day 1 = CAMPAIGN_START's server date."""
    return (d - start_date()).days + 1


class Ops:
    """The ops folder: optins.csv, equity_snapshots.csv, runs/<date>/, logs, PAUSE / DONE markers."""

    def __init__(self, root: pathlib.Path):
        self.root = pathlib.Path(root)
        self.optins = self.root / "optins.csv"
        self.snapshots = self.root / "equity_snapshots.csv"
        self.runs = self.root / "runs"
        self.pause = self.root / "PAUSE"
        self.done = self.root / "DONE"
        self.log_path = self.root / "cycle-1-operations.log"

    def paused(self) -> bool:
        return self.pause.exists()

    def set_pause(self, reason: str) -> None:
        self.pause.write_text(f"{datetime.now(UTC).isoformat()} {reason}\n", encoding="utf-8")

    def log(self, line: str) -> None:
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now(UTC).isoformat(timespec='seconds')} | {line}\n")
        print(line)

    def run_dir(self, d: date, tag: str = "") -> pathlib.Path:
        p = self.runs / (d.isoformat() + (f"-{tag}" if tag else ""))
        p.mkdir(parents=True, exist_ok=True)
        return p


def sh(args: list[str], cwd: pathlib.Path | None = None) -> str:
    """Run one of our scripts; stdout returned, failure raised with stderr (tokens never appear in either)."""
    r = subprocess.run([sys.executable, *args], cwd=str(cwd or SCRIPTS), capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{args[0]} failed ({r.returncode}): {r.stderr.strip()[-800:]}")
    return r.stdout


def _call(url: str, headers: dict, body: dict | None, method: str = "POST", timeout: int = 20) -> tuple[int, dict]:
    req = urllib.request.Request(url, method=method, headers={**headers, "content-type": "application/json", "accept": "application/json"}, data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode() or "{}"
            return r.status, json.loads(raw)
    except urllib.error.HTTPError as e:
        raw = e.read().decode() or "{}"
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            return e.code, {"raw": raw[:300]}


def _token(name: str) -> str:
    t = os.environ.get(name)
    if not t:
        raise RuntimeError(f"{name} is not set")
    return t


def notify_in_app(user_id: int, title: str, body: str, link: str, dedupe_key: str) -> tuple[int, dict]:
    """One in-app notification through the support service; never e-mail (R9)."""
    base = os.environ.get("SUPPORT_URL") or "http://127.0.0.1:8100"
    h = {"x-ezymex-internal": _token("SUPPORT_INTERNAL_TOKEN"), "x-ezymex-tenant": TENANT, "x-ezymex-service": "growth"}
    return _call(f"{base.rstrip('/')}/v1/notify", h, {"type": "marketing.lot_rewards", "userId": user_id, "title": title, "body": body, "link": link, "email": False, "dedupeKey": dedupe_key, "severity": "info"})


def wallet_credit(user_id: int, amount: str, key: str, note: str) -> tuple[int, dict]:
    """One idempotent wallet credit (`kind: adjustment`) through the wallet's transfer endpoint - the same path the
    growth service's prize payouts use. The idempotency key is the whole protection against paying twice."""
    base = os.environ.get("WALLET_URL") or "http://127.0.0.1:8095"
    h = {"x-ezymex-internal": _token("WALLET_INTERNAL_TOKEN"), "x-ezymex-tenant": TENANT, "x-ezymex-service": "growth"}
    return _call(f"{base.rstrip('/')}/v1/wallets/transfers", h, {"idempotency_key": key, "user_id": user_id, "currency": "USDT", "amount": amount, "direction": "credit", "kind": "adjustment", "ref": key, "note": note})


def wallet_lookup(key: str) -> tuple[int, dict]:
    base = os.environ.get("WALLET_URL") or "http://127.0.0.1:8095"
    h = {"x-ezymex-internal": _token("WALLET_INTERNAL_TOKEN"), "x-ezymex-tenant": TENANT, "x-ezymex-service": "growth"}
    return _call(f"{base.rstrip('/')}/v1/wallets/transfers/{key}", h, None, method="GET")


def growth_banner(payload: dict) -> tuple[int, dict]:
    base = os.environ.get("GROWTH_URL") or "http://127.0.0.1:8101"
    h = {"x-ezymex-internal": _token("GROWTH_INTERNAL_TOKEN"), "x-ezymex-tenant": TENANT, "x-ezymex-staff-id": "lot-rewards-ops", "x-ezymex-staff-name": "Lot%20Rewards%20ops", "x-ezymex-staff-role": "admin"}
    return _call(f"{base.rstrip('/')}/v1/growth/admin/banners", h, payload)
