"""
LinkedIn Session MCP Server
===========================

A FastMCP server that drives a real Google Chrome (headful, under Xvfb) via
Playwright, using a *copy* of a host Chrome profile so the LinkedIn login from
the desktop/GUI Chrome is mirrored here. It is the LinkedIn-specific sibling of
chrome-session-mcp: same session-sync / stealth / noVNC base, but the tool
surface is LinkedIn-only.

Tools (LinkedIn):
  * linkedin_list_unreplied  -> latest conversations you haven't replied to
                                (last message is from them) and/or unread.
  * linkedin_get_conversation -> full message history of one thread.
  * linkedin_get_profile_url  -> the other participant's profile URL for a thread.
  * linkedin_get_profile      -> a profile's content (name/headline/about/experience).
  * linkedin_send_message     -> send a message. GUARDED: does nothing unless
                                 confirm=True; defaults to a dry-run preview so it
                                 never messages anyone by accident.

Session / infra tools:
  * sync_session, session_status, live_view_url, linkedin_whoami,
    linkedin_open, linkedin_screenshot_url.

Resource behaviour: Chrome is launched lazily on the first tool call and torn
down automatically after IDLE_SHUTDOWN_S seconds of no tool activity, so an idle
container costs almost nothing (only the tiny Python process stays up). There is
no manual container start/stop tool by design.

Transport: streamable HTTP on 0.0.0.0:$MCP_PORT (default 8770), protected by a
static bearer token ($MCP_TOKEN).
"""

from __future__ import annotations

import asyncio
import base64
import functools
import json
import os
import random
import re
import sqlite3
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

from Crypto.Cipher import AES
from Crypto.Protocol.KDF import PBKDF2
from Crypto.Hash import SHA1, HMAC

# Prefer patchright (a patched Playwright that removes the CDP automation
# fingerprint) and fall back to vanilla playwright.
try:
    from patchright.async_api import async_playwright, BrowserContext, Page, Error as PWError
    USING_PATCHRIGHT = True
except ImportError:  # pragma: no cover
    from playwright.async_api import async_playwright, BrowserContext, Page, Error as PWError
    USING_PATCHRIGHT = False

from fastmcp import FastMCP
from fastmcp.utilities.types import Image

# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
HOST_PROFILE = os.environ.get("HOST_PROFILE", "/host-profile")
LIVE_PROFILE = os.environ.get("LIVE_PROFILE", "/profile")
CHROME_CHANNEL = os.environ.get("CHROME_CHANNEL", "chrome")
MCP_PORT = int(os.environ.get("MCP_PORT", "8770"))
MCP_TOKEN = os.environ.get("MCP_TOKEN", "")
# Background re-sync of host cookies. DEFAULT OFF (0): once you've logged in /
# passed a checkpoint by hand in the live view, the live profile is the source of
# truth; periodically re-injecting the (possibly logged-out / checkpointed) host
# cookies would silently knock you back to a verification. Turn on only if you
# keep the DESKTOP Chrome authoritative and want it auto-propagated.
SOFT_SYNC_INTERVAL = int(os.environ.get("SOFT_SYNC_INTERVAL", "0"))
DEFAULT_NAV_TIMEOUT = int(os.environ.get("NAV_TIMEOUT_MS", "45000"))
HEADLESS = os.environ.get("HEADLESS", "0") == "1"
# Close the browser after this many seconds of no tool activity (0 disables).
IDLE_SHUTDOWN_S = int(os.environ.get("IDLE_SHUTDOWN_S", "900"))

# Self-contained session. DEFAULT ON: the container keeps its OWN LinkedIn login
# (cookies + storage) in its persistent /profile — you log in ONCE via the live
# view and it stays. It does NOT depend on the Ubuntu desktop Chrome, so you can
# shut that GUI down to save resources. Set SEED_FROM_HOST=1 only if you instead
# want the desktop profile mirrored in at first boot.
SEED_FROM_HOST = os.environ.get("SEED_FROM_HOST", "0") == "1"
# Where per-call activity + detected checkpoints are logged (JSONL, persistent).
ACTIVITY_LOG = Path(os.environ.get("ACTIVITY_LOG", str(Path(LIVE_PROFILE) / "activity.jsonl")))

# --- anti-detection knobs -------------------------------------------------- #
USER_AGENT = os.environ.get("USER_AGENT", "")
LOCALE = os.environ.get("LOCALE", "en-US")
TIMEZONE = os.environ.get("TIMEZONE", "")
WEBGL_VENDOR = os.environ.get("WEBGL_VENDOR", "Intel Inc.")
WEBGL_RENDERER = os.environ.get("WEBGL_RENDERER", "Intel Iris OpenGL Engine")
STEALTH = os.environ.get("STEALTH", "1") == "1"
PROXY_SERVER = os.environ.get("PROXY_SERVER", "")
PROXY_USERNAME = os.environ.get("PROXY_USERNAME", "")
PROXY_PASSWORD = os.environ.get("PROXY_PASSWORD", "")

# --- human-like behaviour knobs (reduce LinkedIn's "please verify" checks) --- #
# LinkedIn flags automation mostly by RHYTHM + volume: fast back-to-back Voyager
# calls, no reading pauses, instant typing, cold API hits with no browsing. These
# knobs add human pacing/jitter. (The single biggest external factor is still the
# datacenter IP — set PROXY_SERVER to a residential/mobile proxy for the real fix.)
HUMANIZE = os.environ.get("HUMANIZE", "1") == "1"
# Minimum seconds enforced between consecutive Voyager API "actions" (+ jitter).
MIN_ACTION_GAP_S = float(os.environ.get("MIN_ACTION_GAP_S", "2.5"))
# Serve the inbox list from a short cache so repeated list calls don't re-hit the API.
INBOX_CACHE_TTL_S = int(os.environ.get("INBOX_CACHE_TTL_S", "45"))

if not USER_AGENT:
    try:
        _ver = subprocess.run(["google-chrome", "--version"], capture_output=True,
                              text=True, timeout=10).stdout.strip().split()[-1]
        if _ver and _ver[0].isdigit():
            USER_AGENT = (f"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                          f"(KHTML, like Gecko) Chrome/{_ver} Safari/537.36")
    except Exception:
        USER_AGENT = ""

PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")
SHOTS_DIR = Path(os.environ.get("SHOTS_DIR", "/app/shots"))
LIVE_VIEW_URL = os.environ.get("LIVE_VIEW_URL", "")

# LinkedIn endpoints. queryId hashes rotate with LinkedIn web releases, so we
# capture the live ones from the page at runtime (see _refresh_query_ids) and
# only fall back to these known-good defaults if capture fails.
LI = "https://www.linkedin.com"
MSG_GQL = LI + "/voyager/api/voyagerMessagingGraphQL/graphql"
QUERY_IDS = {
    "conversations": "messengerConversations.0d5e6781bbee71c3e51c8843c6519f48",
    "messages": "messengerMessages.5846eeb71c981f11e0134cb6626cc314",
}

RSYNC_EXCLUDES = [
    "Singleton*", "*.lock", "lockfile",
    "**/Cache/**", "**/Code Cache/**", "**/GPUCache/**", "**/ShaderCache/**",
    "**/GrShaderCache/**", "**/component_crx_cache/**", "**/Crashpad/**",
    "**/DawnCache/**", "**/DawnGraphiteCache/**", "**/DawnWebGPUCache/**",
    "**/Service Worker/CacheStorage/**",
]

# --------------------------------------------------------------------------- #
# Cookie decryption (Linux "basic" password store == fixed key "peanuts")
# --------------------------------------------------------------------------- #
_CHROME_EPOCH_OFFSET = 11644473600


def _linux_basic_key() -> bytes:
    return PBKDF2(b"peanuts", b"saltysalt", dkLen=16, count=1,
                  prf=lambda p, s: HMAC.new(p, s, SHA1).digest())


def _decrypt_cookie(encrypted: bytes, key: bytes) -> Optional[str]:
    if not encrypted:
        return ""
    try:
        if encrypted[:3] in (b"v10", b"v11"):
            enc = encrypted[3:]
            iv = b" " * 16
            cipher = AES.new(key, AES.MODE_CBC, iv)
            dec = cipher.decrypt(enc)
            pad = dec[-1]
            if 1 <= pad <= 16:
                dec = dec[:-pad]
            try:
                return dec.decode("utf-8")
            except UnicodeDecodeError:
                return dec[32:].decode("utf-8", "replace")
        return encrypted.decode("utf-8", "replace")
    except Exception:
        return None


def _host_cookie_db() -> Optional[Path]:
    for cand in (
        Path(HOST_PROFILE) / "Default" / "Network" / "Cookies",
        Path(HOST_PROFILE) / "Default" / "Cookies",
    ):
        if cand.exists():
            return cand
    return None


def _read_host_cookies() -> list[dict[str, Any]]:
    db = _host_cookie_db()
    if not db:
        return []
    key = _linux_basic_key()
    tmp = Path(tempfile.mkdtemp()) / "Cookies"
    try:
        tmp.write_bytes(db.read_bytes())
    except Exception:
        tmp = db
    cookies: list[dict[str, Any]] = []
    try:
        uri = f"file:{tmp}?mode=ro&immutable=1"
        con = sqlite3.connect(uri, uri=True)
        cur = con.execute(
            "SELECT host_key, name, encrypted_value, value, path, "
            "expires_utc, is_secure, is_httponly, samesite FROM cookies"
        )
        samesite_map = {0: "None", 1: "Lax", 2: "Strict", -1: "Lax"}
        for host_key, name, enc, plain, path, expires_utc, secure, httponly, samesite in cur:
            value = plain if plain else _decrypt_cookie(enc, key)
            if value is None:
                continue
            ck: dict[str, Any] = {
                "name": name, "value": value, "domain": host_key,
                "path": path or "/", "secure": bool(secure),
                "httpOnly": bool(httponly),
                "sameSite": samesite_map.get(samesite, "Lax"),
            }
            if expires_utc and expires_utc > 0:
                exp = expires_utc / 1_000_000 - _CHROME_EPOCH_OFFSET
                if exp > time.time():
                    ck["expires"] = exp
            cookies.append(ck)
        con.close()
    except Exception:
        return cookies
    return cookies


# --------------------------------------------------------------------------- #
# Browser manager (with idle auto-shutdown of Chrome)
# --------------------------------------------------------------------------- #
def _stealth_js() -> str:
    langs = [LOCALE, LOCALE.split("-")[0], "en"]
    return f"""
(() => {{
  try {{ Object.defineProperty(navigator, 'webdriver', {{get: () => undefined}}); }} catch(e) {{}}
  try {{ window.chrome = window.chrome || {{ runtime: {{}} }}; }} catch(e) {{}}
  try {{ Object.defineProperty(navigator, 'languages', {{get: () => {json.dumps(langs)}}}); }} catch(e) {{}}
  try {{
    const P = [{{name:'Chrome PDF Plugin'}}, {{name:'Chrome PDF Viewer'}}, {{name:'Native Client'}}];
    Object.defineProperty(navigator, 'plugins', {{get: () => P}});
  }} catch(e) {{}}
  try {{
    const patch = (proto) => {{
      const gp = proto.getParameter;
      proto.getParameter = function(p) {{
        if (p === 37445) return {json.dumps(WEBGL_VENDOR)};
        if (p === 37446) return {json.dumps(WEBGL_RENDERER)};
        return gp.apply(this, [p]);
      }};
    }};
    if (window.WebGLRenderingContext) patch(WebGLRenderingContext.prototype);
    if (window.WebGL2RenderingContext) patch(WebGL2RenderingContext.prototype);
  }} catch(e) {{}}
  try {{ Object.defineProperty(navigator, 'hardwareConcurrency', {{get: () => 8}}); }} catch(e) {{}}
  try {{ Object.defineProperty(navigator, 'deviceMemory', {{get: () => 8}}); }} catch(e) {{}}
}})();
"""


class BrowserManager:
    def __init__(self) -> None:
        self._pw = None
        self._ctx: Optional[BrowserContext] = None
        self._closed = True
        self._lock = asyncio.Lock()
        self._bg_started = False
        self.last_soft_sync = 0.0
        self.last_hard_sync = 0.0
        self._last_activity = 0.0
        self._hold_until = 0.0  # while now < this, the idle watchdog won't close Chrome

    def _launch_args(self) -> list[str]:
        return [
            "--no-sandbox", "--disable-dev-shm-usage", "--password-store=basic",
            "--no-first-run", "--no-default-browser-check",
            "--start-maximized", "--window-size=1920,1080",
            "--enable-unsafe-swiftshader", "--use-gl=angle", "--use-angle=swiftshader",
        ]

    def _on_ctx_close(self, *_a) -> None:
        self._closed = True

    async def _start_context(self) -> None:
        if self._pw is None:
            self._pw = await async_playwright().start()
        try:
            for lock in Path(LIVE_PROFILE).glob("Singleton*"):
                lock.unlink(missing_ok=True)
        except Exception:
            pass
        kwargs: dict[str, Any] = dict(
            user_data_dir=LIVE_PROFILE, channel=CHROME_CHANNEL, headless=HEADLESS,
            args=self._launch_args(), ignore_default_args=["--enable-automation"],
            no_viewport=True, accept_downloads=True, locale=LOCALE,
        )
        if USER_AGENT:
            kwargs["user_agent"] = USER_AGENT
        if TIMEZONE:
            kwargs["timezone_id"] = TIMEZONE
        if PROXY_SERVER:
            proxy: dict[str, Any] = {"server": PROXY_SERVER}
            if PROXY_USERNAME:
                proxy["username"] = PROXY_USERNAME
                proxy["password"] = PROXY_PASSWORD
            kwargs["proxy"] = proxy
        self._ctx = await self._pw.chromium.launch_persistent_context(**kwargs)
        self._closed = False
        self._ctx.on("close", self._on_ctx_close)
        if STEALTH:
            await self._ctx.add_init_script(_stealth_js())
        self._ctx.set_default_timeout(DEFAULT_NAV_TIMEOUT)
        if not self._ctx.pages:
            await self._ctx.new_page()

    async def ensure(self) -> BrowserContext:
        async with self._lock:
            first_boot = self._ctx is None
            if first_boot:
                # Self-contained by default: the container's own /profile holds the
                # login. Only seed from the desktop profile if SEED_FROM_HOST=1 AND
                # this is the very first boot (empty profile). Otherwise start from
                # whatever the persistent profile already has (your live-view login),
                # which survives restarts and never gets clobbered by the desktop.
                fresh = not (Path(LIVE_PROFILE) / "Default").exists()
                seeded = fresh and SEED_FROM_HOST and Path(HOST_PROFILE).exists()
                if seeded:
                    await self._hard_copy_profile()
                await self._start_context()
                if seeded:
                    await self._inject_cookies()
                self.last_hard_sync = time.time()
                if not self._bg_started:
                    self._bg_started = True
                    if SOFT_SYNC_INTERVAL > 0:
                        asyncio.create_task(self._sync_loop())
                    if IDLE_SHUTDOWN_S > 0:
                        asyncio.create_task(self._idle_loop())
            elif self._closed:
                # Relaunch from the persistent live profile and KEEP its login — do
                # NOT re-inject host cookies here (that is exactly what would undo a
                # verification you just passed by hand).
                await self._start_context()
            return self._ctx

    def hold(self, seconds: float) -> None:
        """Keep Chrome alive (block the idle watchdog) for `seconds` — used while
        you work in the live view by hand, so it isn't torn down under you."""
        self._hold_until = time.time() + max(0.0, seconds)
        self._last_activity = time.time()

    async def page(self) -> Page:
        ctx = await self.ensure()
        self._last_activity = time.time()
        pages = [p for p in ctx.pages if not p.is_closed()]
        if not pages:
            return await ctx.new_page()
        return pages[-1]

    async def close(self) -> None:
        async with self._lock:
            if self._ctx is not None:
                try:
                    await self._ctx.close()
                except Exception:
                    pass
                self._ctx = None
                self._closed = True

    async def _hard_copy_profile(self) -> None:
        Path(LIVE_PROFILE).mkdir(parents=True, exist_ok=True)
        excludes = []
        for e in RSYNC_EXCLUDES:
            excludes += ["--exclude", e]
        src = HOST_PROFILE.rstrip("/") + "/"
        dst = LIVE_PROFILE.rstrip("/") + "/"
        cmd = ["rsync", "-a", "--delete"] + excludes + [src, dst]
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        await proc.communicate()

    async def _inject_cookies(self) -> int:
        cookies = await asyncio.get_event_loop().run_in_executor(None, _read_host_cookies)
        if not cookies and self._ctx is not None:
            return 0
        if self._ctx is not None and cookies:
            try:
                await self._ctx.add_cookies(cookies)
            except Exception:
                ok = 0
                for c in cookies:
                    try:
                        await self._ctx.add_cookies([c])
                        ok += 1
                    except Exception:
                        continue
                return ok
        return len(cookies)

    async def soft_sync(self) -> int:
        n = await self._inject_cookies()
        self.last_soft_sync = time.time()
        return n

    async def hard_sync(self) -> None:
        async with self._lock:
            if self._ctx is not None:
                try:
                    await self._ctx.close()
                except Exception:
                    pass
                self._ctx = None
            await self._hard_copy_profile()
            await self._start_context()
        await self._inject_cookies()
        self.last_hard_sync = time.time()

    async def _sync_loop(self) -> None:
        while True:
            await asyncio.sleep(SOFT_SYNC_INTERVAL)
            # only bother if the browser is up
            if self._ctx is not None and not self._closed:
                try:
                    await self.soft_sync()
                except Exception:
                    pass

    async def _idle_loop(self) -> None:
        """Tear Chrome down after IDLE_SHUTDOWN_S of no tool activity, freeing its
        RAM. The container keeps running; the next tool call relaunches Chrome."""
        while True:
            await asyncio.sleep(min(60, max(15, IDLE_SHUTDOWN_S // 4)))
            if self._ctx is None or self._closed:
                continue
            if self._hold_until and time.time() < self._hold_until:
                continue  # a manual/live-view hold is active — don't tear Chrome down
            if self._last_activity and (time.time() - self._last_activity) > IDLE_SHUTDOWN_S:
                await self.close()


BM = BrowserManager()

ME_CACHE: dict[str, Any] = {}

# --------------------------------------------------------------------------- #
# MCP server
# --------------------------------------------------------------------------- #
mcp = FastMCP(
    name="linkedin-session",
    instructions=(
        "LinkedIn automation over a real logged-in Chrome that mirrors the user's "
        "desktop LinkedIn session. Use linkedin_list_unreplied to see conversations "
        "awaiting a reply, linkedin_get_conversation to read a thread, "
        "linkedin_get_profile_url + linkedin_get_profile to inspect a person. "
        "Sending is guarded: linkedin_send_message does nothing unless confirm=True. "
        "The session is SELF-CONTAINED: this browser keeps its own LinkedIn login in "
        "its persistent profile — it does NOT depend on any desktop Chrome. If anything "
        "returns not_logged_in, call live_view_url, open that URL and log in / clear the "
        "checkpoint BY HAND once in the live view, then simply resume calling the tools — "
        "the login persists across restarts. Do NOT call sync_session afterwards. "
        "linkedin_activity_log shows recent calls + which one triggered a verification. "
        "Be gentle with request volume — LinkedIn logs sessions out when hammered."
    ),
)


def _truncate(text: str, limit: int = 20000) -> str:
    if len(text) > limit:
        return text[:limit] + f"\n...[truncated {len(text) - limit} chars]"
    return text


# --------------------------------------------------------------------------- #
# Activity log: every tool call, its result, and any verification/checkpoint we
# hit — so we can see exactly which request preceded a "please verify" and learn.
# --------------------------------------------------------------------------- #
_CUR_TOOL = "?"
_LOG_MARKERS = ("not_logged_in", "authwall", "checkpoint", "unauthorized",
                "csrf", "challenge", "blocked")


def _log(event: str, **fields: Any) -> None:
    try:
        rec = {"ts": round(time.time(), 2), "tool": _CUR_TOOL, "event": event, **fields}
        ACTIVITY_LOG.parent.mkdir(parents=True, exist_ok=True)
        with ACTIVITY_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        # light rotation so it can't grow without bound
        if random.random() < 0.02:
            lines = ACTIVITY_LOG.read_text(encoding="utf-8").splitlines()
            if len(lines) > 4000:
                ACTIVITY_LOG.write_text("\n".join(lines[-2000:]) + "\n", encoding="utf-8")
    except Exception:
        pass


def _detect_block(url: str, body: str = "") -> Optional[str]:
    """Return a label if a URL/body looks like a login/checkpoint/challenge wall."""
    u = url or ""
    if "/checkpoint/" in u or "/challenge" in u:
        return "checkpoint"
    if "/authwall" in u:
        return "authwall"
    if "/uas/login" in u or u.rstrip("/").endswith("/login"):
        return "login"
    if "CSRF check failed" in (body or ""):
        return "csrf"
    return None


def logtool(name: str):
    """Wrap a tool so every call, its duration/result, and any detected checkpoint
    is written to the activity log (see linkedin_activity_log)."""
    def deco(fn):
        @functools.wraps(fn)
        async def wrapper(*args, **kwargs):
            global _CUR_TOOL
            _CUR_TOOL = name
            t0 = time.time()
            _log("call", args={k: str(v)[:80] for k, v in kwargs.items()})
            try:
                res = await fn(*args, **kwargs)
            except Exception as e:
                _log("error", ms=int((time.time() - t0) * 1000), error=str(e)[:200])
                raise
            marker = None
            if isinstance(res, str):
                low = res.lower()
                for m in _LOG_MARKERS:
                    if m in low:
                        marker = m
                        break
            _log("result", ms=int((time.time() - t0) * 1000), block=marker)
            if marker:
                _log("checkpoint", after=name, marker=marker)
            return res
        return wrapper
    return deco


def _enc(s: str) -> str:
    """Percent-encode a URN the way LinkedIn's RestLi expects (parens, commas,
    colons and '=' all encoded)."""
    return quote(s, safe="")


# --------------------------------------------------------------------------- #
# Human-like pacing helpers
# --------------------------------------------------------------------------- #
_last_action_ts = 0.0


async def _pace() -> None:
    """Enforce a human-like minimum gap (with jitter) between Voyager actions so
    we don't machine-gun the API — the pattern LinkedIn's anti-bot flags hardest."""
    global _last_action_ts
    if not HUMANIZE:
        return
    now = time.time()
    gap = MIN_ACTION_GAP_S + random.uniform(0.0, 2.0)
    wait = _last_action_ts + gap - now
    if wait > 0:
        await asyncio.sleep(wait)
    _last_action_ts = time.time()


async def _dwell(lo: float = 0.8, hi: float = 2.5) -> None:
    """A short randomized 'reading/thinking' pause."""
    if HUMANIZE:
        await asyncio.sleep(random.uniform(lo, hi))


async def _human_scroll(page: Page, rounds: tuple[int, int] = (2, 4)) -> None:
    """A few small, randomized scrolls, like a person skimming a page."""
    if not HUMANIZE:
        return
    try:
        for _ in range(random.randint(*rounds)):
            await page.mouse.wheel(0, random.randint(200, 650))
            await asyncio.sleep(random.uniform(0.3, 1.1))
    except Exception:
        pass


async def _gql_get(page: Page, url: str) -> dict:
    """Fetch a Voyager JSON endpoint from inside the logged-in page and parse it.
    Sends the same tracking headers (x-li-track / x-li-page-instance) the real
    LinkedIn web client sends, and is rate-paced so calls look human.
    Returns {"_status": int, ...json} or {"_status":.., "_error":..}."""
    await _pace()
    js = r"""
    async (url) => {
      const csrf = (document.cookie.match(/JSESSIONID="?([^";]+)"?/)||[])[1] || '';
      const tz = (Intl.DateTimeFormat().resolvedOptions().timeZone) || 'UTC';
      const dpr = window.devicePixelRatio || 1;
      const track = JSON.stringify({
        clientVersion: '1.13.0', mpVersion: '1.13.0', osName: 'web',
        timezoneOffset: -(new Date().getTimezoneOffset()) / 60, timezone: tz,
        deviceFormFactor: 'DESKTOP', mpName: 'voyager-web', displayDensity: dpr,
        displayWidth: (screen.width || 1920) * dpr,
        displayHeight: (screen.height || 1080) * dpr,
      });
      const uuid = (self.crypto && crypto.randomUUID) ? crypto.randomUUID() : String(Date.now());
      try {
        const r = await fetch(url, { headers: {
          'csrf-token': csrf,
          'accept': 'application/json',
          'x-restli-protocol-version': '2.0.0',
          'x-li-lang': 'en_US',
          'x-li-track': track,
          'x-li-page-instance': 'urn:li:page:messaging_index;' + uuid,
        }, credentials: 'include', referrerPolicy: 'strict-origin-when-cross-origin' });
        const text = await r.text();
        return { status: r.status, text };
      } catch (e) { return { status: 0, text: '', error: String(e) }; }
    }
    """
    res = await page.evaluate(js, url)
    status = res.get("status", 0)
    out: dict[str, Any] = {"_status": status}
    txt = res.get("text") or ""
    if res.get("error"):
        out["_error"] = res["error"]
    try:
        out.update(json.loads(txt))
    except Exception:
        out["_raw"] = txt[:400]
    return out


_warmed = False


async def _ensure_on_linkedin(page: Page) -> None:
    """Make sure the active page is on a linkedin.com origin so fetch() carries
    the session cookies. On a cold browser this also does a short human 'warm-up'
    (land on the feed, read, skim) before any API call, so we don't cold-fire the
    messaging API the instant Chrome launches — a classic bot tell."""
    global _warmed
    if not page.url.startswith(LI):
        await page.goto(LI + "/feed/", wait_until="domcontentloaded")
        if HUMANIZE and not _warmed:
            await _dwell(1.5, 3.5)
            await _human_scroll(page)
            _warmed = True


async def _refresh_query_ids(page: Page) -> None:
    """Capture the current messaging GraphQL queryId hashes from the page's own
    network calls, so we stay working when LinkedIn rotates them."""
    try:
        await page.goto(LI + "/messaging/", wait_until="domcontentloaded")
        for _ in range(12):
            found = await page.evaluate(r"""
            () => {
              const all = performance.getEntriesByType('resource').map(e => e.name);
              const grab = (frag) => {
                const u = all.filter(x => x.includes(frag + '.')).pop();
                if (!u) return null;
                const m = u.match(new RegExp(frag + '\\.([a-f0-9]+)'));
                return m ? (frag + '.' + m[1]) : null;
              };
              return { conversations: grab('messengerConversations'),
                       messages: grab('messengerMessages') };
            }
            """)
            if found.get("conversations") and found.get("messages"):
                QUERY_IDS["conversations"] = found["conversations"]
                QUERY_IDS["messages"] = found["messages"]
                return
            await asyncio.sleep(1.0)
    except Exception:
        pass


async def _get_me(page: Page, force: bool = False) -> dict:
    """Return {logged_in, profile_urn, name}. profile_urn is the messaging mailbox
    urn (urn:li:fsd_profile:...)."""
    if ME_CACHE and not force:
        return ME_CACHE
    await _ensure_on_linkedin(page)
    data = await _gql_get(page, LI + "/voyager/api/me")
    if data.get("_status") != 200:
        return {"logged_in": False, "_status": data.get("_status")}
    mini = data.get("miniProfile") or {}
    urn = mini.get("dashEntityUrn") or ""
    me = {
        "logged_in": bool(urn),
        "profile_urn": urn,
        "name": f"{mini.get('firstName','')} {mini.get('lastName','')}".strip(),
        "public_id": mini.get("publicIdentifier"),
    }
    if me["logged_in"]:
        ME_CACHE.clear()
        ME_CACHE.update(me)
    return me


def _participant_name(p: dict) -> str:
    pt = (p or {}).get("participantType") or {}
    m = pt.get("member")
    if m:
        fn = (m.get("firstName") or {}).get("text", "")
        ln = (m.get("lastName") or {}).get("text", "")
        return f"{fn} {ln}".strip()
    org = pt.get("organization")
    if org:
        return (org.get("name") or {}).get("text", "") or "?"
    return "?"


def _participant_profile_url(p: dict) -> Optional[str]:
    m = ((p or {}).get("participantType") or {}).get("member") or {}
    return m.get("profileUrl")


def _thread_id_from_urn(urn: str) -> Optional[str]:
    m = re.search(r",(2-[^)]+)\)", urn or "")
    return m.group(1) if m else None


def _conversation_urn(me_urn: str, thread: str) -> str:
    """Accept a bare threadId, a /messaging/thread/<id>/ url, or a full
    msg_conversation urn, and return the full conversation urn."""
    thread = thread.strip()
    if thread.startswith("urn:li:msg_conversation:"):
        return thread
    m = re.search(r"/messaging/thread/([^/?#]+)", thread)
    if m:
        thread = m.group(1)
    return f"urn:li:msg_conversation:({me_urn},{thread})"


_conv_cache: dict[str, Any] = {"ts": 0.0, "urn": "", "data": []}


async def _fetch_conversations(page: Page, me_urn: str, force: bool = False) -> list[dict]:
    # Serve from a short cache so back-to-back list/profile-url calls don't
    # hammer the messaging API (a volume signal LinkedIn watches).
    now = time.time()
    if (not force and HUMANIZE and _conv_cache["urn"] == me_urn
            and _conv_cache["data"] and now - _conv_cache["ts"] < INBOX_CACHE_TTL_S):
        return _conv_cache["data"]
    url = (f"{MSG_GQL}?queryId={QUERY_IDS['conversations']}"
           f"&variables=(mailboxUrn:{_enc(me_urn)})")
    data = await _gql_get(page, url)
    if data.get("_status") != 200:
        return []
    d = data.get("data") or {}
    cont = None
    for v in d.values():
        if isinstance(v, dict) and v.get("elements") is not None:
            cont = v
            break
    elements = (cont or {}).get("elements", []) or []
    if elements:
        _conv_cache.update(ts=time.time(), urn=me_urn, data=elements)
    return elements


def _row_from_conversation(e: dict, me_urn: str) -> dict:
    others = [p for p in (e.get("conversationParticipants") or [])
              if p.get("hostIdentityUrn") != me_urn]
    o = others[0] if others else {}
    msgs = ((e.get("messages") or {}).get("elements")) or []
    last = msgs[0] if msgs else {}
    sender_urn = (last.get("sender") or {}).get("hostIdentityUrn")
    body = (last.get("body") or {}).get("text")
    return {
        "name": _participant_name(o),
        "profile_url": _participant_profile_url(o),
        "thread_id": _thread_id_from_urn(e.get("entityUrn", "")),
        "unread": not e.get("read", True),
        "unread_count": e.get("unreadCount", 0),
        "last_activity_at": e.get("lastActivityAt"),
        "last_from_me": sender_urn == me_urn if sender_urn else None,
        "last_message": body,
        "group_chat": e.get("groupChat", False),
        "participant_count": len(e.get("conversationParticipants") or []),
    }


# --------------------------------------------------------------------------- #
# LinkedIn tools
# --------------------------------------------------------------------------- #
@mcp.tool
@logtool("whoami")
async def linkedin_whoami() -> str:
    """Check the mirrored LinkedIn login. Returns whether we're logged in, and the
    account name/profile urn. If not logged in, call live_view_url and log in by
    hand in the live view, then just retry (do NOT sync_session afterwards)."""
    page = await BM.page()
    me = await _get_me(page, force=True)
    return json.dumps(me, ensure_ascii=False)


@mcp.tool
@logtool("list_unreplied")
async def linkedin_list_unreplied(limit: int = 20, only_unread: bool = False,
                                  include_replied: bool = False) -> str:
    """List your most recent conversations that need attention.

    By default returns conversations where the LAST message is from the other
    person (i.e. you haven't replied yet) OR that are unread, newest first.
      * only_unread=True     -> only conversations LinkedIn marks unread.
      * include_replied=True -> also include threads where you sent the last
                                message (i.e. return the whole recent inbox).
    Each row has: name, profile_url, thread_id (pass to linkedin_get_conversation),
    unread, unread_count, last_from_me, last_message, last_activity_at (epoch ms).
    """
    page = await BM.page()
    me = await _get_me(page)
    if not me.get("logged_in"):
        return json.dumps({"error": "not_logged_in",
                           "hint": "call live_view_url, log in by hand in the live view, then just retry (do NOT sync_session)"})
    elements = await _fetch_conversations(page, me["profile_urn"])
    rows = [_row_from_conversation(e, me["profile_urn"]) for e in elements]
    rows.sort(key=lambda r: r.get("last_activity_at") or 0, reverse=True)

    def keep(r: dict) -> bool:
        if only_unread:
            return r["unread"]
        if include_replied:
            return True
        # "needs a reply": last message not from me, or unread
        return (r["last_from_me"] is False) or r["unread"]

    filtered = [r for r in rows if keep(r)][:max(1, limit)]
    return _truncate(json.dumps({
        "account": me.get("name"),
        "returned": len(filtered),
        "total_scanned": len(rows),
        "conversations": filtered,
    }, ensure_ascii=False, indent=1), 24000)


@mcp.tool
@logtool("get_conversation")
async def linkedin_get_conversation(thread: str, limit: int = 40) -> str:
    """Return the message history of one conversation, oldest→newest.

    `thread` may be a thread_id (from linkedin_list_unreplied), a full
    /messaging/thread/<id>/ URL, or a msg_conversation urn. Each message has:
    from, from_me, at (epoch ms), text.
    """
    page = await BM.page()
    me = await _get_me(page)
    if not me.get("logged_in"):
        return json.dumps({"error": "not_logged_in"})
    conv_urn = _conversation_urn(me["profile_urn"], thread)
    url = (f"{MSG_GQL}?queryId={QUERY_IDS['messages']}"
           f"&variables=(conversationUrn:{_enc(conv_urn)})")
    data = await _gql_get(page, url)
    if data.get("_status") != 200:
        return json.dumps({"error": "fetch_failed", "status": data.get("_status"),
                           "conversation_urn": conv_urn, "detail": data.get("_raw")})
    d = data.get("data") or {}
    cont = None
    for v in d.values():
        if isinstance(v, dict) and v.get("elements") is not None:
            cont = v
            break
    elements = (cont or {}).get("elements", []) or []
    msgs = []
    for m in elements:
        sender = m.get("sender") or {}
        msgs.append({
            "from": _participant_name(sender),
            "from_me": sender.get("hostIdentityUrn") == me["profile_urn"],
            "at": m.get("deliveredAt"),
            "text": (m.get("body") or {}).get("text", ""),
        })
    msgs.sort(key=lambda x: x.get("at") or 0)
    msgs = msgs[-max(1, limit):]
    await _dwell(0.5, 1.5)  # a beat of "reading" before the next action
    return _truncate(json.dumps({
        "conversation_urn": conv_urn,
        "count": len(msgs),
        "messages": msgs,
    }, ensure_ascii=False, indent=1), 24000)


@mcp.tool
@logtool("get_profile_url")
async def linkedin_get_profile_url(thread: str) -> str:
    """Return the other participant's profile URL for a conversation thread.
    `thread` = thread_id / thread URL / conversation urn (as in
    linkedin_get_conversation). For group chats, returns all other participants."""
    page = await BM.page()
    me = await _get_me(page)
    if not me.get("logged_in"):
        return json.dumps({"error": "not_logged_in"})
    tid = _thread_id_from_urn(_conversation_urn(me["profile_urn"], thread))
    elements = await _fetch_conversations(page, me["profile_urn"])
    for e in elements:
        if _thread_id_from_urn(e.get("entityUrn", "")) == tid:
            others = [p for p in (e.get("conversationParticipants") or [])
                      if p.get("hostIdentityUrn") != me["profile_urn"]]
            people = [{"name": _participant_name(p),
                       "profile_url": _participant_profile_url(p)} for p in others]
            if len(people) == 1:
                return json.dumps({"name": people[0]["name"],
                                   "profile_url": people[0]["profile_url"]}, ensure_ascii=False)
            return json.dumps({"group_chat": True, "participants": people}, ensure_ascii=False)
    return json.dumps({"error": "thread_not_found_in_recent_inbox", "thread_id": tid})


@mcp.tool
@logtool("get_profile")
async def linkedin_get_profile(profile_url: str) -> str:
    """Fetch a LinkedIn profile's visible content (name, headline, location, about,
    and recent experience). `profile_url` is a full https://www.linkedin.com/in/…
    URL (as returned by linkedin_get_profile_url) or a bare public id / member urn.
    Best-effort DOM scrape of the profile page."""
    page = await BM.page()
    me = await _get_me(page)
    if not me.get("logged_in"):
        return json.dumps({"error": "not_logged_in"})
    url = profile_url.strip()
    if not url.startswith("http"):
        url = f"{LI}/in/{url.strip('/')}"
    await page.goto(url, wait_until="domcontentloaded")
    try:
        await page.wait_for_selector("main h1", timeout=15000)
    except Exception:
        pass
    # Skim the page like a person (small human scrolls) to trigger lazy sections
    # instead of an instant programmatic jump.
    await _dwell(0.8, 1.8)
    if HUMANIZE:
        await _human_scroll(page, rounds=(3, 5))
        try:
            await page.mouse.wheel(0, -1200)
        except Exception:
            pass
    else:
        try:
            await page.evaluate("() => window.scrollTo(0, document.body.scrollHeight/2)")
            await asyncio.sleep(1.2)
            await page.evaluate("() => window.scrollTo(0, 0)")
        except Exception:
            pass
    if "/uas/login" in page.url or "/authwall" in page.url or "/checkpoint/" in page.url:
        return json.dumps({"error": "not_logged_in_or_authwall", "url": page.url,
                           "hint": "call live_view_url, log in / pass the checkpoint in the live view, then retry (do NOT sync_session)"})
    raw = await page.evaluate(r"""
    () => {
      const t = el => el ? el.innerText.replace(/[ \t]+\n/g,'\n').replace(/\n{3,}/g,'\n\n').trim() : null;
      const main = document.querySelector('main') || document.body;
      const h1 = document.querySelector('main h1') || document.querySelector('h1');
      return {
        url: window.location.href,
        name: t(h1),
        headline: t(main.querySelector('.text-body-medium.break-words')),
        location: t(main.querySelector('.text-body-small.inline.t-black--light.break-words')),
        text: t(main),
      };
    }
    """)
    # Trim LinkedIn's "recommended profiles / footer" noise from the tail and,
    # if the structured fields didn't resolve, derive them from the text — this
    # is more robust than LinkedIn's churning CSS class names.
    text = raw.get("text") or ""
    for marker in ("More profiles for you", "People you may know", "You might like",
                   "Explore Premium profiles", "More profiles"):
        i = text.find(marker)
        if i != -1:
            text = text[:i].rstrip()
    lines = [l for l in (text.split("\n")) if l.strip()]
    name = raw.get("name") or (lines[0] if lines else None)
    location = raw.get("location")
    if not location:
        for l in lines[1:6]:
            if "," in l and len(l) < 80 and "·" not in l and l != name:
                location = l.strip()
                break
    out = {
        "url": raw.get("url"),
        "name": name,
        "headline": raw.get("headline"),
        "location": location,
        "content": _truncate(text, 6000),
    }
    return _truncate(json.dumps(out, ensure_ascii=False, indent=1), 12000)


@mcp.tool
@logtool("send_message")
async def linkedin_send_message(thread: str, text: str, confirm: bool = False) -> str:
    """Send a message into a conversation thread. GUARDED.

    SAFETY: with confirm=False (the default) this does NOT send anything — it
    returns a preview of what would be sent. Only confirm=True actually sends.
    `thread` = thread_id / thread URL / conversation urn.
    """
    if not text or not text.strip():
        return json.dumps({"error": "empty_text"})
    page = await BM.page()
    me = await _get_me(page)
    if not me.get("logged_in"):
        return json.dumps({"error": "not_logged_in"})
    tid = _thread_id_from_urn(_conversation_urn(me["profile_urn"], thread))
    if not confirm:
        return json.dumps({
            "dry_run": True, "would_send": True, "thread_id": tid,
            "text_preview": text[:500],
            "note": "Nothing was sent. Call again with confirm=True to actually send.",
        }, ensure_ascii=False)
    # confirm=True: open the thread and type into the composer via the UI, the
    # way a person would (arrive, read a beat, type with human rhythm, then send).
    await page.goto(f"{LI}/messaging/thread/{tid}/", wait_until="domcontentloaded")
    await _dwell(1.0, 2.5)
    try:
        box = await page.wait_for_selector(".msg-form__contenteditable", timeout=15000)
    except Exception:
        return json.dumps({"error": "composer_not_found", "thread_id": tid})
    await box.click()
    await _dwell(0.4, 1.2)
    if HUMANIZE:
        # per-character typing with jitter + pauses after punctuation/spaces
        for ch in text:
            await page.keyboard.type(ch)
            await asyncio.sleep(random.uniform(0.03, 0.16))
            if ch in ".!?,،\n" and random.random() < 0.35:
                await asyncio.sleep(random.uniform(0.25, 0.9))
            elif ch == " " and random.random() < 0.08:
                await asyncio.sleep(random.uniform(0.2, 0.6))
        await _dwell(0.6, 1.6)  # re-read before sending
    else:
        await page.keyboard.type(text)
        await asyncio.sleep(0.4)
    try:
        btn = await page.wait_for_selector(".msg-form__send-button:not([disabled])", timeout=8000)
        await btn.click()
    except Exception:
        # fallback: Enter to send
        await page.keyboard.press("Enter")
    await asyncio.sleep(random.uniform(0.5, 1.0))
    return json.dumps({"sent": True, "thread_id": tid, "text": text[:500]}, ensure_ascii=False)


# --------------------------------------------------------------------------- #
# Session / infra tools
# --------------------------------------------------------------------------- #
@mcp.tool
async def sync_session(mode: str = "soft") -> str:
    """Pull LinkedIn login state FROM the host (desktop) Chrome profile.

    IMPORTANT: if you logged in / passed a checkpoint by hand in the LIVE VIEW,
    do NOT call this — the live browser is already logged in, and syncing would
    overwrite it with the (older, possibly logged-out) desktop profile and can
    bounce you back to a verification. Only use this to (re)seed FROM the desktop
    Chrome when that is the one that's properly logged in.
      mode='soft' -> inject the desktop profile's cookies into the live browser.
      mode='hard' -> wipe+recopy the whole desktop profile and relaunch.
    """
    ME_CACHE.clear()
    if mode == "hard":
        await BM.hard_sync()
        return ("Hard sync complete: relaunched from the DESKTOP profile. "
                "(If you had logged in via the live view, that has now been replaced.)")
    n = await BM.soft_sync()
    return f"Soft sync complete: injected {n} cookies from the desktop profile."


@mcp.tool
async def keep_session_alive(minutes: int = 30) -> str:
    """Keep Chrome running (pause the idle auto-close) for the given minutes, and
    make sure it's up now. Call this before you go pass a checkpoint / log in by
    hand in the live view so the browser isn't torn down while you work."""
    await BM.page()
    BM.hold(max(1, minutes) * 60)
    return json.dumps({"held_minutes": max(1, minutes),
                       "note": "Chrome will stay up for this long regardless of idle."},
                      ensure_ascii=False)


@mcp.tool
async def session_status() -> str:
    """Report browser/sync state and whether Chrome is currently up or idle-closed."""
    up = BM._ctx is not None and not BM._closed
    idle_for = (time.time() - BM._last_activity) if BM._last_activity else None
    return json.dumps({
        "chrome_running": up,
        "idle_seconds": int(idle_for) if idle_for is not None else None,
        "idle_shutdown_s": IDLE_SHUTDOWN_S,
        "last_soft_sync_epoch": int(BM.last_soft_sync),
        "last_hard_sync_epoch": int(BM.last_hard_sync),
        "logged_in_account": ME_CACHE.get("name"),
        "humanize": HUMANIZE,
        "min_action_gap_s": MIN_ACTION_GAP_S,
        "inbox_cache_ttl_s": INBOX_CACHE_TTL_S,
        "proxy": bool(PROXY_SERVER),
        "self_contained": not SEED_FROM_HOST,
        "seed_from_host": SEED_FROM_HOST,
    }, ensure_ascii=False)


@mcp.tool
async def linkedin_activity_log(limit: int = 40) -> str:
    """Return the most recent activity-log entries — every tool call, its result/
    duration, and any detected checkpoint/verification (event='checkpoint', with
    'after' = the tool that triggered it). Use this to see which request preceded
    a 'please verify' so we can make that step more human."""
    try:
        lines = ACTIVITY_LOG.read_text(encoding="utf-8").splitlines()
        return "\n".join(lines[-max(1, limit):]) or "(log empty)"
    except FileNotFoundError:
        return "(no activity yet)"
    except Exception as e:
        return json.dumps({"error": str(e)[:200], "log_path": str(ACTIVITY_LOG)})


@mcp.tool
async def linkedin_debug(script: str, url: str = "") -> str:
    """DEV/inspection: optionally navigate to `url`, then run a JS expression in the
    live page and return its JSON result. Used to tune the human DOM-driven flows
    against the real logged-in page (e.g. read the messaging list structure)."""
    page = await BM.page()
    if url:
        target = url if url.startswith("http") else (LI + "/" + url.lstrip("/"))
        await page.goto(target, wait_until="domcontentloaded")
        await _dwell(0.8, 1.8)
    blk = _detect_block(page.url)
    if blk:
        _log("checkpoint", after="debug", marker=blk, url=page.url)
    try:
        result = await page.evaluate(script)
    except PWError as e:
        return json.dumps({"error": str(e)[:300], "url": page.url})
    try:
        return _truncate(json.dumps({"url": page.url, "block": blk, "result": result},
                                    ensure_ascii=False, default=str), 15000)
    except TypeError:
        return _truncate(str(result), 15000)


@mcp.tool
async def refresh_query_ids() -> str:
    """Re-capture LinkedIn's current messaging GraphQL query ids from the live page.
    Call this if list/conversation tools start failing after a LinkedIn update."""
    page = await BM.page()
    await _ensure_on_linkedin(page)
    await _refresh_query_ids(page)
    return json.dumps({"query_ids": QUERY_IDS}, ensure_ascii=False)


@mcp.tool
async def live_view_url(hold_minutes: int = 30) -> str:
    """Return the live interactive noVNC URL to watch AND control this browser by
    hand — for logging into LinkedIn or solving a checkpoint/CAPTCHA.

    This also launches Chrome now and pins it up for `hold_minutes` so the idle
    watchdog can't tear it down while you work. A login/checkpoint you clear here
    is saved in the live profile and PERSISTS — afterwards just keep using the
    tools; do NOT call sync_session (that would overwrite your login)."""
    await BM.page()                       # make sure Chrome is up to view/control
    BM.hold(max(1, hold_minutes) * 60)    # don't idle-close while you work by hand
    if LIVE_VIEW_URL:
        return json.dumps({
            "live_view": LIVE_VIEW_URL,
            "held_minutes": max(1, hold_minutes),
            "note": ("open in a browser; log into LinkedIn / pass the checkpoint here. "
                     "It persists automatically — then just use the tools again. "
                     "Do NOT call sync_session afterwards."),
        }, ensure_ascii=False)
    return json.dumps({"error": "LIVE_VIEW_URL not configured"})


@mcp.tool
async def linkedin_open(path: str = "/feed/") -> str:
    """Navigate the browser to a linkedin.com path (debug helper). e.g. '/messaging/'
    or a full URL. Returns the resulting URL + title."""
    page = await BM.page()
    url = path if path.startswith("http") else (LI + "/" + path.lstrip("/"))
    await page.goto(url, wait_until="domcontentloaded")
    return json.dumps({"url": page.url, "title": await page.title()}, ensure_ascii=False)


async def _capture_png(full_page: bool = False) -> bytes:
    page = await BM.page()
    return await page.screenshot(full_page=full_page, type="png")


@mcp.tool
async def linkedin_screenshot_url(full_page: bool = False) -> str:
    """Screenshot the current browser page and return a clickable HTTPS link.
    Handy for eyeballing what the browser sees (e.g. a login/checkpoint)."""
    data = await _capture_png(full_page)
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{int(time.time())}-{base64.urlsafe_b64encode(os.urandom(6)).decode().rstrip('=')}.png"
    (SHOTS_DIR / name).write_bytes(data)
    try:
        shots = sorted(SHOTS_DIR.glob("*.png"), key=lambda p: p.stat().st_mtime)
        for old in shots[:-200]:
            old.unlink(missing_ok=True)
    except Exception:
        pass
    if PUBLIC_BASE_URL:
        return json.dumps({"url": f"{PUBLIC_BASE_URL}/shots/{name}", "bytes": len(data)})
    return json.dumps({"path": str(SHOTS_DIR / name), "bytes": len(data)})


@mcp.tool
async def linkedin_screenshot(full_page: bool = False) -> Image:
    """Screenshot the current browser page, returned inline as a PNG image."""
    return Image(data=await _capture_png(full_page), format="png")


# --------------------------------------------------------------------------- #
# Entrypoint: streamable HTTP with static bearer-token auth
# --------------------------------------------------------------------------- #
def build_app():
    from starlette.middleware import Middleware
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.responses import JSONResponse, PlainTextResponse
    from starlette.routing import Route, Mount
    from starlette.staticfiles import StaticFiles

    OPEN_PREFIXES = ("/health", "/shots/")

    class TokenAuth(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            if any(request.url.path.startswith(p) for p in OPEN_PREFIXES):
                return await call_next(request)
            if MCP_TOKEN:
                auth = request.headers.get("authorization", "")
                token = auth[7:] if auth.lower().startswith("bearer ") else ""
                if not token:
                    token = request.query_params.get("token", "")
                if token != MCP_TOKEN:
                    return JSONResponse({"error": "unauthorized"}, status_code=401)
            return await call_next(request)

    async def health(_request):
        return PlainTextResponse("ok")

    app = mcp.http_app(path="/mcp", middleware=[Middleware(TokenAuth)])
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    app.router.routes.append(Route("/health", health))
    app.router.routes.append(Mount("/shots", app=StaticFiles(directory=str(SHOTS_DIR)), name="shots"))
    return app


if __name__ == "__main__":
    import uvicorn
    app = build_app()
    uvicorn.run(app, host="0.0.0.0", port=MCP_PORT, log_level="info")
