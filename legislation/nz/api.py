"""Requests to the NZ Legislation API and to legislation.govt.nz.

The API key is sent only in the X-Api-Key header, and only to the two hosts
below. Errors carry the HTTP status alone, never the URL or the reply body.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request

API_BASE = "https://api.legislation.govt.nz/v0"
API_HOST = "api.legislation.govt.nz"
TEXT_HOST = "www.legislation.govt.nz"
TIMEOUT = 30
USER_AGENT = "hs-legislation (weekly fetch)"

SEARCH_PATH = (
    "/works/?search_term=health%20and%20safety&search_field=title"
    "&sort_by=most_recently_updated&per_page=20"
)

_SAFE_ID = re.compile(r"^[0-9A-Za-z_~-]+$")


class FetchError(Exception):
    """A request that did not return 200. status is 0 when no HTTP reply came back."""

    def __init__(self, status: int):
        super().__init__(f"HTTP {status}")
        self.status = status


class _SameHostRedirect(urllib.request.HTTPRedirectHandler):
    # urllib copies every header, the key included, onto a redirected request.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old = urllib.parse.urlsplit(req.full_url)
        new = urllib.parse.urlsplit(newurl)
        if (new.scheme != "https" or new.hostname != old.hostname or new.username
                or new.port != old.port):
            raise FetchError(code)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_SameHostRedirect())


def versions_path(work_id: str) -> str:
    if not _SAFE_ID.fullmatch(work_id):
        raise ValueError("bad work ID")
    return f"/works/{work_id}/versions/?sort=desc"


def _check_host(url: str, host: str) -> None:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname != host or parts.username or parts.port:
        raise FetchError(0)


def _get(url: str, key: str, accept: str) -> bytes:
    req = urllib.request.Request(
        url, headers={"X-Api-Key": key, "Accept": accept, "User-Agent": USER_AGENT}
    )
    try:
        with _opener.open(req, timeout=TIMEOUT) as resp:
            if resp.status != 200:
                raise FetchError(resp.status)
            return resp.read()
    except urllib.error.HTTPError as e:
        raise FetchError(e.code) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise FetchError(0) from None


def get_json(path: str, key: str) -> dict:
    url = API_BASE + path
    _check_host(url, API_HOST)
    try:
        data = json.loads(_get(url, key, "application/json"))
    except ValueError:
        raise FetchError(200) from None
    if not isinstance(data, dict):
        raise FetchError(200)
    return data


def get_bytes(url: str, key: str) -> bytes:
    _check_host(url, TEXT_HOST)
    return _get(url, key, "application/xml")
