from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections import Counter
from dataclasses import replace

from app.collectors.base import AccountCredentials, CollectedWork, PageResult
from app.collectors.cookie_parser import MAX_CREDENTIALS_BYTES, parse_credentials
from app.collectors.errors import CollectorError, ContentUnavailableError, CookieParseError
from app.collectors.registry import get_adapter
from app.security.redaction import install_log_redaction


def _works_summary(page: PageResult[CollectedWork]) -> dict[str, object]:
    return {
        "count": len(page.items),
        "has_more": page.has_more,
        "types": dict(Counter(work.work_type for work in page.items)),
        "availability": dict(Counter(work.availability for work in page.items)),
    }


def _print_summary(scope: str, **values: object) -> None:
    print(json.dumps({"scope": scope, **values}, ensure_ascii=False))


async def _run(credentials: AccountCredentials, aweme_id: str | None) -> int:
    adapter = get_adapter()
    session = await adapter.check_session(credentials)
    sec_uid = session.sec_uid or credentials.sec_uid
    _print_summary("session", valid=session.valid, has_sec_uid=bool(sec_uid))
    if not session.valid:
        return 1

    credentials = replace(credentials, sec_uid=sec_uid, uid=session.uid)
    if credentials.sec_uid:
        _print_summary("likes", **_works_summary(await adapter.fetch_likes_page(credentials)))
    else:
        _print_summary("likes", status="missing_sec_uid")
    _print_summary("bookmarks", **_works_summary(await adapter.fetch_bookmarks_page(credentials)))
    collections = await adapter.fetch_collections_page(credentials)
    _print_summary("collections", count=len(collections.items), has_more=collections.has_more)
    if collections.items:
        items = await adapter.fetch_collection_items_page(
            credentials, collections.items[0].remote_id
        )
        _print_summary("collection_items", **_works_summary(items))
    if aweme_id:
        try:
            work = await adapter.fetch_work_detail(credentials, aweme_id)
        except ContentUnavailableError as error:
            _print_summary("work_detail", availability=error.availability)
        else:
            _print_summary("work_detail", type=work.work_type, availability=work.availability)
    return 0 if credentials.sec_uid else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe Douyin using a manually supplied session")
    parser.add_argument("--aweme-id", help="Optionally probe one work by its numeric ID")
    args = parser.parse_args()
    install_log_redaction()

    raw = os.environ.get("DY_VAULT_SMOKE_COOKIE")
    if not raw and not sys.stdin.isatty():
        stdin_data = sys.stdin.buffer.read(MAX_CREDENTIALS_BYTES + 1)
        if len(stdin_data) <= MAX_CREDENTIALS_BYTES and stdin_data.endswith(b"\n"):
            stdin_data = stdin_data.removesuffix(b"\n").removesuffix(b"\r")
        raw = stdin_data
    if not raw:
        print("Supply DY_VAULT_SMOKE_COOKIE or pass credentials on stdin.", file=sys.stderr)
        return 2

    try:
        credentials = parse_credentials(
            raw, sec_uid=os.environ.get("DY_VAULT_SMOKE_SEC_UID")
        ).credentials
        return asyncio.run(_run(credentials, args.aweme_id))
    except CookieParseError as error:
        _print_summary(
            "credentials", status="invalid", format=error.format_hint, line=error.line_number
        )
        return 2
    except CollectorError as error:
        _print_summary("error", status=error.code or "COLLECTOR_ERROR")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
