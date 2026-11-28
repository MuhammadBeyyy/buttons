"""Optional link checking (the ONLY network feature in MPC OMA).

* Off by default; runs only when enabled in ``oma.yaml`` or with an explicit
  ``--allow-network`` flag on ``oma check-links``.
* Sends a HEAD request (falling back to GET) to the URL only — no
  opportunity content, research text or personal data is ever sent.
* Honours robots.txt, uses a timeout, a per-host delay and a per-run cap.
* A reachable link is NOT proof that an opportunity is genuine, and says
  nothing about eligibility; results are recorded as "reachable" only.
"""

from __future__ import annotations

import time
import urllib.error
import urllib.request
import urllib.robotparser
from dataclasses import dataclass
from typing import Callable, Optional
from urllib.parse import urlsplit

from mpc_oma.config import LinkCheckConfig
from mpc_oma.normalize import is_valid_url, registrable_domain


@dataclass
class LinkResult:
    url: str
    reachable: bool
    status_code: Optional[int]
    final_url: Optional[str]
    note: str


class _NoBodyRedirect(urllib.request.HTTPRedirectHandler):
    max_redirections = 5


def _robots_allowed(url: str, cfg: LinkCheckConfig, cache: dict[str, Optional[urllib.robotparser.RobotFileParser]]) -> bool:
    parts = urlsplit(url)
    base = f"{parts.scheme}://{parts.netloc}"
    if base not in cache:
        rp = urllib.robotparser.RobotFileParser()
        rp.set_url(base + "/robots.txt")
        try:
            req = urllib.request.Request(base + "/robots.txt", headers={"User-Agent": cfg.user_agent})
            with urllib.request.urlopen(req, timeout=cfg.timeout_seconds) as resp:
                rp.parse(resp.read(200_000).decode("utf-8", "replace").splitlines())
            cache[base] = rp
        except Exception:
            cache[base] = None  # no robots.txt reachable -> no restriction known
    rp = cache[base]
    return True if rp is None else rp.can_fetch(cfg.user_agent, url)


def check_url(url: str, cfg: LinkCheckConfig, robots_cache: Optional[dict] = None,
              opener: Optional[Callable[..., object]] = None) -> LinkResult:
    if not is_valid_url(url):
        return LinkResult(url, False, None, None, "Malformed URL (not checked)")
    robots_cache = robots_cache if robots_cache is not None else {}
    if cfg.respect_robots_txt and not _robots_allowed(url, cfg, robots_cache):
        return LinkResult(url, False, None, None, "Not checked: the site's robots.txt disallows automated access")
    open_fn = opener or urllib.request.build_opener(_NoBodyRedirect()).open
    last_err = ""
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, method=method, headers={"User-Agent": cfg.user_agent, "Accept": "text/html,*/*"})
        try:
            with open_fn(req, timeout=cfg.timeout_seconds) as resp:  # type: ignore[attr-defined]
                code = getattr(resp, "status", None) or resp.getcode()
                final = resp.geturl()
                note = "Reachable"
                if registrable_domain(final) != registrable_domain(url):
                    note += f"; redirects to a different site ({registrable_domain(final)})"
                return LinkResult(url, 200 <= code < 400, code, final, note)
        except urllib.error.HTTPError as exc:
            if method == "HEAD" and exc.code in (403, 405, 400, 501):
                last_err = f"HTTP {exc.code}"
                continue
            return LinkResult(url, False, exc.code, None, f"HTTP error {exc.code}")
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            if method == "HEAD":
                continue
    return LinkResult(url, False, None, None, f"Not reachable ({last_err})")


class PoliteChecker:
    """Applies per-host delays and the per-run cap."""

    def __init__(self, cfg: LinkCheckConfig, sleep: Callable[[float], None] = time.sleep,
                 opener: Optional[Callable[..., object]] = None) -> None:
        self.cfg = cfg
        self.sleep = sleep
        self.opener = opener
        self.last_hit: dict[str, float] = {}
        self.robots: dict = {}
        self.count = 0
        self.cache: dict[str, LinkResult] = {}

    def check(self, url: str) -> Optional[LinkResult]:
        if url in self.cache:
            return self.cache[url]
        if self.count >= self.cfg.max_links_per_run:
            return None
        host = urlsplit(url).netloc
        wait = self.cfg.delay_between_requests_seconds - (time.monotonic() - self.last_hit.get(host, -1e9))
        if wait > 0:
            self.sleep(wait)
        res = check_url(url, self.cfg, self.robots, self.opener)
        self.last_hit[host] = time.monotonic()
        self.count += 1
        self.cache[url] = res
        return res
