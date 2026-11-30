"""Shared pieces of the Trading Competition's cron operations: server-time days, the ops folder (one folder per
window), the live window (window.json), the per-window progress file, the log, the kill switch, and every call
that reaches outside the ops folder (in-app notice, wallet credit for the cash alternative, the growth switch,
the public website check) - the latter through `External`, which in simulate / dry mode logs what it would do and
touches nothing. Tokens are read from the environment and never logged.

The Lot Rewards runner next door owns the qualification itself (qualify.py, revenue.py) and this package imports
it: one qualification function, two programmes.
"""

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

SCRIPTS = pathlib.Path(__file__).resolve().parent
LOT_REWARDS = SCRIPTS.parent / "lot_rewards"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(1, str(LOT_REWARDS))
import comp_config as config  # noqa: E402
from qualify import SERVER_UTC_OFFSET, server_day  # noqa: E402  (the Lot Rewards qualification, shared)

UTC = timezone.utc
TENANT = os.environ.get("TENANT_SLUG", "ezymex")
WINDOW_FILE_ENV = "COMPETITION_WINDOW_FILE"
PUBLIC_SITE = os.environ.get("COMPETITION_PUBLIC_SITE") or os.environ.get("LOT_REWARDS_PUBLIC_SITE") or "https://ezymex.com"


def ts(s: str) -> datetime:
    s = s.strip().replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    if "+" not in s[10:] and "-" not in s[10:]:
        s += "+00:00"
    return datetime.fromisoformat(s).astimezone(UTC)


def server_midnight(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=UTC) - SERVER_UTC_OFFSET


def server_iso(d: date, time_: str = "00:00:00") -> str:
    return f"{d.isoformat()}T{time_}+03:00"


def today_server(now: datetime | None = None) -> date:
    return server_day(now or datetime.now(UTC))


def long_date(d: date) -> str:
    return f"{d.day} {d.strftime('%B')} {d.year}"


def short_date(d: date) -> str:
    return f"{d.day} {d.strftime('%B')}"


# ------------------------------------------------------------------------------------------------ the live window
@dataclass
class Window:
    """The live window as kept in <ops>/window.json. Window 1 is the default from config.py (no file needed)."""

    n: int = 1
    start: str = "2026-12-01T00:00:00+03:00"
    end: str = "2026-12-30T23:59:59+03:00"
    rulesVersion: str = "competition-rules-v1"
    allowEarlyClose: bool = True
    dir: str = "windows/1"
    postId: int | None = None  # the Client Area post that carries this window's terms
    closedNowAt: str | None = None
    closedAt: str | None = None
    # the published numbers of THIS window (the owner's next-window settings are written in when it rolls)
    depositTiers: list | None = None
    windowDays: int | None = None
    minQualifiedEntrants: int | None = None
    coverMultiple: float | None = None
    cashShare: float | None = None
    positionShares: dict | None = None
    splitShare: float | None = None

    @classmethod
    def default(cls) -> "Window":
        return cls(n=1, start=config.WINDOW_START, end=config.WINDOW_END, rulesVersion=config.RULES_VERSION, allowEarlyClose=config.ALLOW_EARLY_CLOSE, dir="windows/1")

    @classmethod
    def load(cls, path: pathlib.Path) -> "Window":
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls(**{k: v for k, v in raw.items() if k in cls.__dataclass_fields__})

    def to_json(self) -> dict:
        return asdict(self)

    def start_day(self) -> date:
        return server_day(ts(self.start))

    def end_day(self) -> date:
        return server_day(ts(self.end))

    def award_day(self) -> date:
        return self.end_day() + timedelta(days=config.AWARD_DAY_OFFSET)

    def api_window(self) -> dict:
        return {
            "n": self.n, "start": self.start, "end": self.end, "rulesVersion": self.rulesVersion, "allowEarlyClose": self.allowEarlyClose,
            "depositTiers": [int(x) for x in (self.depositTiers or config.DEPOSIT_TIERS)],
            "windowDays": int(self.windowDays or config.WINDOW_DAYS),
            "minQualifiedEntrants": int(self.minQualifiedEntrants or config.MIN_QUALIFIED_ENTRANTS),
            "coverMultiple": float(self.coverMultiple or config.COVER_MULTIPLE),
            "cashShare": float(self.cashShare or config.CASH_SHARE),
            "positionShares": self.positionShares or {str(k): float(v) for k, v in config.POSITION_SHARES.items()},
            "splitShare": float(self.splitShare or config.SPLIT_SHARE),
            "positionsSplit": list(config.POSITIONS_SPLIT),
        }

    def days(self) -> int:
        return int(self.windowDays or config.WINDOW_DAYS)


def next_window(prev: Window, start_day: date | None = None, settings: dict | None = None) -> Window:
    """The window after `prev`: starts the day after its end at 00:00 server time, runs its own number of days,
    same frozen rules, its own folder and its own award keys. `settings` is the owner's next-window form from the
    Back Office (growth `competition.settings.next`): it is applied HERE and nowhere else, so an open window is
    always judged by the terms it published."""
    sett = {k: v for k, v in (settings or {}).items() if v is not None}
    days = int(sett.get("windowDays") or prev.days())
    s = start_day or (prev.end_day() + timedelta(days=1))
    e = s + timedelta(days=days - 1)
    n = prev.n + 1
    return Window(
        n=n, start=server_iso(s), end=server_iso(e, "23:59:59"), rulesVersion=config.RULES_VERSION, allowEarlyClose=True, dir=f"windows/{n}",
        postId=prev.postId,  # the same Client Area post carries every window's terms; its content is replaced
        depositTiers=sett.get("depositTiers") or prev.depositTiers,
        windowDays=days,
        minQualifiedEntrants=sett.get("minQualifiedEntrants") or prev.minQualifiedEntrants,
        coverMultiple=sett.get("coverMultiple") or prev.coverMultiple,
        cashShare=sett.get("cashShare") or prev.cashShare,
        positionShares=sett.get("positionShares") or prev.positionShares,
        splitShare=sett.get("splitShare") or prev.splitShare,
    )


def frozen_end(w: Window, closed_now_at: str) -> Window:
    return Window(**{**w.to_json(), "end": ts(closed_now_at).isoformat(), "closedNowAt": closed_now_at})


# ------------------------------------------------------------------------------------------------ the ops folder
class Ops:
    """<ops>/: window.json (the live window), equity_snapshots.csv, PAUSE, archive/, id-mapping.json.
    Per window, in <ops>/<window.dir>: entrants.csv, runs/<date>/, winners.csv, awards_*.csv, progress.json,
    window-<n>-operations.log."""

    def __init__(self, root: pathlib.Path):
        self.root = pathlib.Path(root)
        self.window_file = self.root / "window.json"
        self.snapshots = self.root / "equity_snapshots.csv"
        self.pause = self.root / "PAUSE"
        self.archive = self.root / "archive"
        self.window = Window.load(self.window_file) if self.window_file.exists() else Window.default()
        self.bind()

    def bind(self) -> None:
        if self.window_file.exists():
            os.environ[WINDOW_FILE_ENV] = str(self.window_file)
        else:
            os.environ.pop(WINDOW_FILE_ENV, None)
        importlib.reload(config)
        self.wdir = self.root / self.window.dir if self.window.dir else self.root
        self.entrants = self.wdir / "entrants.csv"
        self.runs = self.wdir / "runs"
        self.winners = self.wdir / "winners.csv"
        self.progress_file = self.wdir / "progress.json"
        self.log_path = self.wdir / f"window-{self.window.n}-operations.log"

    def write_window(self, w: Window) -> None:
        self.window = w
        self.root.mkdir(parents=True, exist_ok=True)
        self.window_file.write_text(json.dumps(w.to_json(), indent=2) + "\n", encoding="utf-8")
        self.bind()
        self.wdir.mkdir(parents=True, exist_ok=True)
        if not self.entrants.exists():
            self.entrants.write_text("user_id,deposit_tier,first_deposit_usd,credited_at,entered_at,pseudonym\n", encoding="utf-8")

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
        """The Back Office cleared the PAUSE (growth `pauseClearedAt` newer than the file): remove it. The only way
        a PAUSE is removed."""
        if not self.paused() or not api or not api.get("pauseClearedAt"):
            return None
        since = self.pause_since()
        cleared = ts(api["pauseClearedAt"])
        if since is None or cleared <= since:
            return None
        was = self.pause_reason()
        self.pause.unlink()
        return f"PAUSE cleared from the Back Office by {api.get('pauseClearedBy') or '?'} at {cleared.isoformat(timespec='seconds')} (was: {was or 'see log'})"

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
    r = subprocess.run([sys.executable, *args], cwd=str(cwd or SCRIPTS), capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{args[0]} failed ({r.returncode}): {r.stderr.strip()[-800:] or r.stdout.strip()[-800:]}")
    return r.stdout


# ------------------------------------------------------------------------------------------------ internal HTTP
def _call(url: str, headers: dict, body: dict | None, method: str = "POST", timeout: int = 20) -> tuple[int, dict]:
    req = urllib.request.Request(url, method=method, headers={**headers, "content-type": "application/json", "accept": "application/json"}, data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode() or "{}")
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
    base = os.environ.get("SUPPORT_URL") or "http://127.0.0.1:8100"
    h = {"x-ezymex-internal": _token("SUPPORT_INTERNAL_TOKEN"), "x-ezymex-tenant": TENANT, "x-ezymex-service": "growth"}
    return _call(f"{base.rstrip('/')}/v1/notify", h, {"type": "marketing.competition", "userId": user_id, "title": title, "body": body, "link": link, "email": False, "dedupeKey": dedupe_key, "severity": "info"})


def wallet_credit(user_id: int, amount: str, key: str, note: str) -> tuple[int, dict]:
    base = os.environ.get("WALLET_URL") or "http://127.0.0.1:8095"
    h = {"x-ezymex-internal": _token("WALLET_INTERNAL_TOKEN"), "x-ezymex-tenant": TENANT, "x-ezymex-service": "growth"}
    return _call(f"{base.rstrip('/')}/v1/wallets/transfers", h, {"idempotency_key": key, "user_id": user_id, "currency": "USDT", "amount": amount, "direction": "credit", "kind": "adjustment", "ref": key, "note": note})


def wallet_lookup(key: str) -> tuple[int, dict]:
    base = os.environ.get("WALLET_URL") or "http://127.0.0.1:8095"
    h = {"x-ezymex-internal": _token("WALLET_INTERNAL_TOKEN"), "x-ezymex-tenant": TENANT, "x-ezymex-service": "growth"}
    return _call(f"{base.rstrip('/')}/v1/wallets/transfers/{key}", h, None, method="GET")


def _growth_headers() -> dict:
    return {"x-ezymex-internal": _token("GROWTH_INTERNAL_TOKEN"), "x-ezymex-tenant": TENANT, "x-ezymex-service": "competition-runner", "x-ezymex-staff-id": "competition-ops", "x-ezymex-staff-name": "Competition%20ops", "x-ezymex-staff-role": "admin"}


def _growth_base() -> str:
    return (os.environ.get("GROWTH_URL") or "http://127.0.0.1:8101").rstrip("/")


def competition_get() -> dict | None:
    """The owner's switch, prize table, winners and history; None when the API is unreachable."""
    try:
        st, res = _call(f"{_growth_base()}/v1/growth/admin/competition", _growth_headers(), None, method="GET")
    except (RuntimeError, urllib.error.URLError, TimeoutError, OSError):
        return None
    return res if st == 200 else None


def put_status(body: dict) -> tuple[int, dict]:
    return _call(f"{_growth_base()}/v1/growth/admin/competition/status", _growth_headers(), body, method="PUT")


def put_rules(body: dict) -> tuple[int, dict]:
    return _call(f"{_growth_base()}/v1/growth/admin/competition/rules", _growth_headers(), body, method="PUT")


def put_entrants(body: dict) -> tuple[int, dict]:
    """The runner's entrant rows for the open window (Back Office only; never public)."""
    return _call(f"{_growth_base()}/v1/growth/admin/competition/entrants", _growth_headers(), body, method="PUT")


def post_window(body: dict) -> tuple[int, dict]:
    return _call(f"{_growth_base()}/v1/growth/admin/competition/windows", _growth_headers(), body)


def post_winners(body: dict) -> tuple[int, dict]:
    return _call(f"{_growth_base()}/v1/growth/admin/competition/winners", _growth_headers(), body)


def growth_banner(payload: dict) -> tuple[int, dict]:
    """Create a Client Area post or banner."""
    return _call(f"{_growth_base()}/v1/growth/admin/banners", _growth_headers(), payload)


def growth_banner_patch(banner_id: int, payload: dict) -> tuple[int, dict]:
    return _call(f"{_growth_base()}/v1/growth/admin/banners/{int(banner_id)}", _growth_headers(), payload, method="PATCH")


def fetch_public(url: str, timeout: int = 30) -> str:
    sep = "&" if "?" in url else "?"
    req = urllib.request.Request(f"{url}{sep}v={int(time.time())}", headers={"cache-control": "no-cache", "pragma": "no-cache", "user-agent": "ezymex-competition-check/1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def website_check(must: list[str], must_not: list[str], pages: tuple[str, ...] = config.PUBLIC_PAGE_PATHS, must_pages: tuple[str, ...] = config.PUBLIC_MUST_PATHS) -> tuple[bool, str]:
    """The public site follows the live window:

      * the new window's dates are checked where they are published (the terms page);
      * the old window's dates must be gone from every public page;
      * the homepage carries the section and no date of any window - it shows prizes, nothing else.
    """
    problems = []
    for path in pages:
        try:
            html = fetch_public(PUBLIC_SITE.rstrip("/") + path)
        except Exception as e:  # noqa: BLE001
            problems.append(f"{path}: fetch failed ({str(e)[:80]})")
            continue
        if path in must_pages:
            for m in must:
                if m not in html:
                    problems.append(f"{path}: missing '{m}'")
        if path in config.DATE_FREE_PAGES:
            if config.SECTION_MARKER not in html:
                problems.append(f"{path}: the competition section is missing")
            for m in must:  # the homepage never prints a window's dates
                if m in html:
                    problems.append(f"{path}: shows the window's date '{m}'")
        for m in must_not:
            if m in html:
                problems.append(f"{path}: still shows '{m}'")
    return (not problems), (
        "; ".join(problems)
        if problems
        else f"ok: {', '.join(must)} shown on {', '.join(must_pages)}; the section on {', '.join(config.DATE_FREE_PAGES)} with no date; {', '.join(must_not) or 'nothing'} absent from {', '.join(pages)}"
    )


class External:
    """Every call that changes something outside the ops folder. `mode`: live | simulate | dry."""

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
        return put_status(body) if self.live else self._would("PUT competition/status", body)

    def put_rules(self, body: dict) -> tuple[int, dict]:
        shown = {**body, "rulesMd": body["rulesMd"][:160] + f"… ({len(body['rulesMd'])} chars)"}
        return put_rules(body) if self.live else self._would("PUT competition/rules", shown)

    def post_window(self, body: dict) -> tuple[int, dict]:
        return post_window(body) if self.live else self._would("POST competition/windows", body)

    def post_winners(self, body: dict) -> tuple[int, dict]:
        return post_winners(body) if self.live else self._would("POST competition/winners", body)

    def post_banner(self, body: dict) -> tuple[int, dict]:
        shown = {**body, "content": (body.get("content") or "")[:120] + f"… ({len(body.get('content') or '')} chars)"} if body.get("content") else body
        return growth_banner(body) if self.live else self._would("POST banners (Client Area terms post)", shown)

    def banner_patch(self, banner_id: int, body: dict) -> tuple[int, dict]:
        shown = {**body, "content": (body.get("content") or "")[:120] + f"… ({len(body.get('content') or '')} chars)"} if body.get("content") else body
        return growth_banner_patch(banner_id, body) if self.live else self._would(f"PATCH banners/{banner_id} (Client Area terms post)", shown)

    def put_entrants(self, body: dict) -> tuple[int, dict]:
        shown = {**body, "entrants": f"[{len(body.get('entrants') or [])} rows]"}
        return put_entrants(body) if self.live else self._would("PUT competition/entrants", shown)

    def notify(self, user_id: int, title: str, body: str, link: str, key: str) -> tuple[int, dict]:
        return notify_in_app(user_id, title, body, link, key) if self.live else self._would(f"NOTIFY user {user_id}", {"title": title, "body": body, "dedupeKey": key})

    def check_site(self, must: list[str], must_not: list[str]) -> tuple[bool, str]:
        if not self.live:
            self._would("CHECK ezymex.com", {"must": must, "mustOn": list(config.PUBLIC_MUST_PATHS), "sectionNoDateOn": list(config.DATE_FREE_PAGES), "mustNot": must_not, "mustNotOn": list(config.PUBLIC_PAGE_PATHS)})
            return True, "simulated"
        return website_check(must, must_not)
