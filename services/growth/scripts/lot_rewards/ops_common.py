"""Shared pieces of the cron-driven operations: server-time days, the ops folder layout (one folder per cycle), the
live cycle (cycle.json), the per-cycle progress file (one-off actions done), the log, the kill switch, and every
call that reaches outside the ops folder (support in-app notification, wallet adjustment credit, growth banners and
posts, the Lot Rewards switch, the public website check) - the latter through `External`, which in simulate / dry
mode logs what it would do and touches nothing. Tokens are read from the environment and never logged."""

from __future__ import annotations

import importlib
import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import config  # noqa: E402
from qualify import SERVER_UTC_OFFSET, server_day  # noqa: E402

UTC = timezone.utc
SCRIPTS = pathlib.Path(__file__).resolve().parent
TENANT = os.environ.get("TENANT_SLUG", "ezymex")
CYCLE_FILE_ENV = "LOT_REWARDS_CYCLE_FILE"
CYCLE_DAYS = 21
PUBLIC_SITE = os.environ.get("LOT_REWARDS_PUBLIC_SITE") or "https://ezymex.com"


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


def server_iso(d: date, time_: str = "00:00:00") -> str:
    """A server-time wall-clock instant of a server-time date, written with the server offset (GMT+3)."""
    return f"{d.isoformat()}T{time_}+03:00"


def today_server(now: datetime | None = None) -> date:
    return server_day(now or datetime.now(UTC))


def day_index(d: date) -> int:
    """Day 1 = CAMPAIGN_START's server date."""
    return (d - start_date()).days + 1


def long_date(d: date) -> str:
    return f"{d.day} {d.strftime('%B')} {d.year}"


def short_date(d: date) -> str:
    return f"{d.day} {d.strftime('%B')}"


# ------------------------------------------------------------------------------------------------ the live cycle
@dataclass
class Cycle:
    """The live cycle as kept in <ops>/cycle.json. Cycle 1 is the default from config.py (no file needed)."""

    n: int = 1
    start: str = "2026-11-29T00:00:00+03:00"
    end: str = "2026-12-19T23:59:59+03:00"
    rulesVersion: str = "cycle-1-rules-v1"
    allowEarlyClose: bool = False
    perClientFeeCap: bool = False  # from cycle 2: reward <= 50% of the client's own qualifying-trade fees (published term)
    postId: int | None = 3  # the rules post in the Client Area: its content is replaced on every roll
    bannerId: int | None = 4  # the dashboard banner: its dates and text follow the cycle
    dir: str = ""  # ops sub-folder; "" = the ops root (cycle 1 keeps its files where they are)
    closedNowAt: str | None = None  # set when the owner closed the cycle early: `end` is frozen at this instant
    closedAt: str | None = None  # set when the runner closed the cycle (after the final payout)

    @classmethod
    def default(cls) -> "Cycle":
        return cls(n=1, start="2026-11-29T00:00:00+03:00", end="2026-12-19T23:59:59+03:00", rulesVersion=config.RULES_VERSION, allowEarlyClose=False, postId=3, bannerId=4, dir="")

    @classmethod
    def load(cls, path: pathlib.Path) -> "Cycle":
        raw = json.loads(path.read_text(encoding="utf-8"))
        known = {k: v for k, v in raw.items() if k in cls.__dataclass_fields__}
        return cls(**known)

    def to_json(self) -> dict:
        return asdict(self)

    def start_day(self) -> date:
        return server_day(ts(self.start))

    def end_day(self) -> date:
        return server_day(ts(self.end))

    def payout_day(self) -> date:
        return self.end_day() + timedelta(days=1)

    def api_cycle(self) -> dict:
        return {"n": self.n, "start": self.start, "end": self.end, "rulesVersion": self.rulesVersion, "allowEarlyClose": self.allowEarlyClose, "perClientFeeCap": self.perClientFeeCap}


def next_cycle(prev: Cycle, start_day: date | None = None) -> Cycle:
    """The cycle after `prev`: starts the day after prev's end (or on `start_day`) at 00:00 server time, runs 21
    days, same frozen rules; from cycle 2 the published rules carry the early-termination clause. The Client Area
    post and banner are reused (their content is replaced)."""
    s = start_day or (prev.end_day() + timedelta(days=1))
    e = s + timedelta(days=CYCLE_DAYS - 1)
    n = prev.n + 1
    return Cycle(n=n, start=server_iso(s), end=server_iso(e, "23:59:59"), rulesVersion=config.RULES_VERSION, allowEarlyClose=True, perClientFeeCap=True, postId=prev.postId, bannerId=prev.bannerId, dir=f"cycles/{n}")


def frozen_end(cycle: Cycle, closed_now_at: str) -> Cycle:
    """The cycle with its end frozen at the owner's early-close instant (nothing after it counts)."""
    return Cycle(**{**cycle.to_json(), "end": ts(closed_now_at).isoformat(), "closedNowAt": closed_now_at})


# ------------------------------------------------------------------------------------------------ the ops folder
class Ops:
    """The ops folder. Shared across cycles at the root: cycle.json (the live cycle), equity_snapshots.csv, PAUSE,
    archive/cycle-<n>/. Per cycle, in <root>/<cycle.dir> (cycle 1: the root itself): optins.csv, runs/<date>/,
    payouts_*.csv, waiting_list.csv, finance.csv, tripwire.json, results/, progress.json,
    cycle-<n>-operations.log.

    Constructing an Ops binds config.py to the live cycle: LOT_REWARDS_CYCLE_FILE points at cycle.json (or is unset
    without one) and config is reloaded, for this process and for every script it starts."""

    def __init__(self, root: pathlib.Path):
        self.root = pathlib.Path(root)
        self.cycle_file = self.root / "cycle.json"
        self.snapshots = self.root / "equity_snapshots.csv"
        self.pause = self.root / "PAUSE"
        self.archive = self.root / "archive"
        self.cycle = Cycle.load(self.cycle_file) if self.cycle_file.exists() else Cycle.default()
        self.bind()

    def bind(self) -> None:
        if self.cycle_file.exists():
            os.environ[CYCLE_FILE_ENV] = str(self.cycle_file)
        else:
            os.environ.pop(CYCLE_FILE_ENV, None)
        importlib.reload(config)
        self.cdir = self.root / self.cycle.dir if self.cycle.dir else self.root
        self.optins = self.cdir / "optins.csv"
        self.runs = self.cdir / "runs"
        self.results = self.cdir / "results"
        self.progress_file = self.cdir / "progress.json"
        self.log_path = self.cdir / f"cycle-{self.cycle.n}-operations.log"

    def write_cycle(self, cycle: Cycle) -> None:
        """Persist the live cycle, create its folder (with an empty optins.csv) and rebind config."""
        self.cycle = cycle
        self.root.mkdir(parents=True, exist_ok=True)
        self.cycle_file.write_text(json.dumps(cycle.to_json(), indent=2) + "\n", encoding="utf-8")
        self.bind()
        self.cdir.mkdir(parents=True, exist_ok=True)
        if not self.optins.exists():
            self.optins.write_text("user_id,opted_in_at\n", encoding="utf-8")

    # one-off actions of the cycle (day-7 check, prompts, payout, close, website check): done once, caught up if missed
    def progress(self) -> dict:
        return json.loads(self.progress_file.read_text(encoding="utf-8")) if self.progress_file.exists() else {}

    def mark(self, key: str, value=None) -> None:
        p = self.progress()
        p[key] = value if value is not None else datetime.now(UTC).isoformat(timespec="seconds")
        self.progress_file.parent.mkdir(parents=True, exist_ok=True)
        self.progress_file.write_text(json.dumps(p, indent=2) + "\n", encoding="utf-8")

    def paused(self) -> bool:
        return self.pause.exists()

    def pause_reason(self) -> str:
        return self.pause.read_text(encoding="utf-8").strip()[:200] if self.paused() else ""

    def pause_since(self) -> datetime | None:
        """When the PAUSE was written: the ISO instant it starts with, else the file's mtime."""
        if not self.paused():
            return None
        first = self.pause_reason().split(" ", 1)[0]
        try:
            return ts(first)
        except ValueError:
            return datetime.fromtimestamp(self.pause.stat().st_mtime, UTC)

    def set_pause(self, reason: str) -> None:
        self.pause.write_text(f"{datetime.now(UTC).isoformat()} {reason}\n", encoding="utf-8")

    def clear_pause_if_marked(self, api: dict | None) -> str | None:
        """The Back Office cleared the PAUSE (growth `pauseClearedAt` newer than the file): remove it. Returns the
        log line, or None when nothing changed. This is the only way the runner removes a PAUSE."""
        if not self.paused() or not api or not api.get("pauseClearedAt"):
            return None
        since = self.pause_since()
        cleared = ts(api["pauseClearedAt"])
        if since is None or cleared <= since:
            return None
        self.pause.unlink()
        return f"PAUSE cleared from the Back Office by {api.get('pauseClearedBy') or '?'} at {cleared.isoformat(timespec='seconds')} (was: {self.pause_reason() or 'see log'})"

    def log(self, line: str) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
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
        raise RuntimeError(f"{args[0]} failed ({r.returncode}): {r.stderr.strip()[-800:] or r.stdout.strip()[-800:]}")
    return r.stdout


# ------------------------------------------------------------------------------------------------ internal HTTP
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


def _growth_headers() -> dict:
    return {"x-ezymex-internal": _token("GROWTH_INTERNAL_TOKEN"), "x-ezymex-tenant": TENANT, "x-ezymex-service": "lot-rewards-runner", "x-ezymex-staff-id": "lot-rewards-ops", "x-ezymex-staff-name": "Lot%20Rewards%20ops", "x-ezymex-staff-role": "admin"}


def _growth_base() -> str:
    return (os.environ.get("GROWTH_URL") or "http://127.0.0.1:8101").rstrip("/")


def growth_banner(payload: dict) -> tuple[int, dict]:
    return _call(f"{_growth_base()}/v1/growth/admin/banners", _growth_headers(), payload)


def growth_banner_patch(banner_id: int, payload: dict) -> tuple[int, dict]:
    return _call(f"{_growth_base()}/v1/growth/admin/banners/{int(banner_id)}", _growth_headers(), payload, method="PATCH")


def growth_banner_get(banner_id: int) -> dict | None:
    st, res = _call(f"{_growth_base()}/v1/growth/admin/banners", _growth_headers(), None, method="GET")
    if st != 200:
        return None
    return next((b for b in res.get("items", []) if b.get("id") == banner_id), None)


def lot_rewards_get() -> dict | None:
    """The owner's switch (state, cycle, status, history, pauseClearedAt) from the growth service; None when
    unreachable."""
    try:
        st, res = _call(f"{_growth_base()}/v1/growth/admin/lot-rewards", _growth_headers(), None, method="GET")
    except (RuntimeError, urllib.error.URLError, TimeoutError, OSError):
        return None
    return res if st == 200 else None


def lot_rewards_put_status(body: dict) -> tuple[int, dict]:
    """The runner's report: {cycle, status} and, for its own two moves (closing -> closed, closed_now -> closed), state."""
    return _call(f"{_growth_base()}/v1/growth/admin/lot-rewards/status", _growth_headers(), body, method="PUT")


def lot_rewards_put_rules(body: dict) -> tuple[int, dict]:
    return _call(f"{_growth_base()}/v1/growth/admin/lot-rewards/rules", _growth_headers(), body, method="PUT")


def lot_rewards_post_cycle(body: dict) -> tuple[int, dict]:
    return _call(f"{_growth_base()}/v1/growth/admin/lot-rewards/cycles", _growth_headers(), body)


def fetch_public(url: str, timeout: int = 30) -> str:
    """One cache-busted GET of a public page (the website guard); the body as text."""
    sep = "&" if "?" in url else "?"
    req = urllib.request.Request(f"{url}{sep}v={int(time.time())}", headers={"cache-control": "no-cache", "pragma": "no-cache", "user-agent": "ezymex-lot-rewards-check/1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def website_check(must: list[str], must_not: list[str], pages: tuple[str, ...] = ("/trade-to-win", "/")) -> tuple[bool, str]:
    """The public site shows the live cycle: every `must` string on every page, no `must_not` string anywhere."""
    problems = []
    for path in pages:
        try:
            html = fetch_public(PUBLIC_SITE.rstrip("/") + path)
        except Exception as e:  # noqa: BLE001 - reported, retried next run
            problems.append(f"{path}: fetch failed ({str(e)[:80]})")
            continue
        for m in must:
            if m not in html:
                problems.append(f"{path}: missing '{m}'")
        for m in must_not:
            if m in html:
                problems.append(f"{path}: still shows '{m}'")
    return (not problems), ("; ".join(problems) if problems else f"ok: {', '.join(must)} shown; {', '.join(must_not) or 'nothing'} absent")


class External:
    """Every call that changes something outside the ops folder, in one place. `mode` is "live" (calls are made),
    "simulate" (a sandbox rehearsal: logged as WOULD ..., nothing sent) or "dry" (the same, for --dry-run).
    Reads (the switch, a banner's current content) are real in every mode."""

    def __init__(self, ops: Ops, mode: str = "live"):
        self.ops, self.mode = ops, mode
        self.calls: list[dict] = []

    @property
    def live(self) -> bool:
        return self.mode == "live"

    def _would(self, what: str, body: dict | None) -> tuple[int, dict]:
        self.calls.append({"what": what, "body": body})
        self.ops.log(f"WOULD {what}: {json.dumps(body, ensure_ascii=False)[:1200] if body is not None else ''}")
        return 200, {"simulated": True}

    def put_status(self, body: dict) -> tuple[int, dict]:
        return lot_rewards_put_status(body) if self.live else self._would("PUT lot-rewards/status", body)

    def put_rules(self, body: dict) -> tuple[int, dict]:
        return lot_rewards_put_rules(body) if self.live else self._would("PUT lot-rewards/rules", {**body, "rulesMd": body["rulesMd"][:160] + f"… ({len(body['rulesMd'])} chars)"})

    def post_cycle(self, body: dict) -> tuple[int, dict]:
        return lot_rewards_post_cycle(body) if self.live else self._would("POST lot-rewards/cycles", body)

    def banner_patch(self, banner_id: int, body: dict) -> tuple[int, dict]:
        shown = {**body, "content": body["content"][:160] + f"… ({len(body['content'])} chars)"} if "content" in body else body
        return growth_banner_patch(banner_id, body) if self.live else self._would(f"PATCH banners/{banner_id}", shown)

    def banner_get(self, banner_id: int) -> dict | None:
        try:
            return growth_banner_get(banner_id)
        except (RuntimeError, urllib.error.URLError, TimeoutError, OSError):
            return None

    def check_site(self, must: list[str], must_not: list[str]) -> tuple[bool, str]:
        if not self.live:
            self._would("CHECK ezymex.com", {"must": must, "mustNot": must_not})
            return True, "simulated"
        return website_check(must, must_not)
