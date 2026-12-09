"""Thin async wrapper around the Codeforces API.

All requests go through one shared aiohttp session and one lock, so the bot
never sends more than one request every MIN_GAP seconds (Codeforces asks
clients to stay under 1 request per 2 seconds).
"""
import asyncio
import time

import aiohttp

API_BASE = "https://codeforces.com/api/"
MIN_GAP = 2.0
TIMEOUT = aiohttp.ClientTimeout(total=30)

_session = None
_lock = asyncio.Lock()
_last_request = 0.0


class CFAPIError(Exception):
    """Codeforces could not be reached or returned a FAILED status."""


def set_session(session):
    global _session
    _session = session


async def _call(method, **params):
    global _session, _last_request
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession()

    async with _lock:
        wait = _last_request + MIN_GAP - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
        try:
            async with _session.get(API_BASE + method, params=params, timeout=TIMEOUT) as response:
                # Codeforces sometimes answers with an HTML error page, so don't trust the content type.
                data = await response.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
            raise CFAPIError(f"Could not reach Codeforces ({type(e).__name__})") from e
        finally:
            _last_request = time.monotonic()

    if not isinstance(data, dict) or data.get("status") != "OK":
        comment = data.get("comment", "unknown error") if isinstance(data, dict) else "bad response"
        raise CFAPIError(comment)
    return data["result"]


async def fetch_user_info(handle):
    """Returns the user's info dict, or None if the handle does not exist."""
    try:
        result = await _call("user.info", handles=handle)
    except CFAPIError as e:
        if "not found" in str(e).lower():
            return None
        raise
    return result[0] if result else None


async def fetch_submissions(handle, count=None):
    """Returns the user's submissions, newest first. count=None fetches all of them."""
    params = {"handle": handle}
    if count is not None:
        params.update({"from": 1, "count": count})
    return await _call("user.status", **params)


async def fetch_problemset():
    """Returns every problem in the Codeforces problemset."""
    result = await _call("problemset.problems")
    return result["problems"]
