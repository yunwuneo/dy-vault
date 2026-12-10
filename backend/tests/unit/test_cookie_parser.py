import hashlib
import json

import pytest

from app.collectors.cookie_parser import MAX_CREDENTIALS_BYTES, parse_credentials
from app.collectors.errors import CookieParseError


@pytest.mark.parametrize("prefix", ["", "Cookie: ", "cOoKiE:"])
def test_cookie_header_and_fingerprint(prefix):
    parsed = parse_credentials(f"{prefix} ttwid=fixture%3D; sessionid=fake-session")
    assert parsed.detected_format == "header"
    expected = "sessionid=fake-session; ttwid=fixture%3D"
    assert parsed.credentials.cookie_header == expected
    assert parsed.credentials.cookies == {"ttwid": "fixture%3D", "sessionid": "fake-session"}
    assert parsed.meta == {
        "present_keys": ["sessionid", "ttwid"],
        "missing_recommended_keys": ["sessionid_ss", "uifid", "msToken"],
        "cookie_count": 2,
        "fingerprint_sha256_8": hashlib.sha256(expected.encode()).hexdigest()[:8],
        "detected_format": "header",
    }
    assert parse_credentials(expected, "header").meta == parsed.meta
    assert "fake-session" not in repr(parsed)
    assert "fixture%3D" not in repr(parsed)


@pytest.mark.parametrize("prefix", ["", "Cookie: "])
def test_cookie_header_keeps_literal_prefix_and_comma_inside_value(prefix):
    parsed = parse_credentials(f"{prefix}sessionid=fixture-cookie:keep,comma")
    assert parsed.credentials.cookies == {"sessionid": "fixture-cookie:keep,comma"}


def test_cookie_header_strips_surrounding_newlines_but_rejects_embedded():
    parsed = parse_credentials("\r\n  Cookie: sessionid=fake-session; bare_token; ttwid=fixture%3D \r\n")
    assert parsed.detected_format == "header"
    assert parsed.credentials.cookies == {"sessionid": "fake-session", "ttwid": "fixture%3D"}
    with pytest.raises(CookieParseError):
        parse_credentials("sessionid=fake-session\r\nX-Injected: 1", "header")
    with pytest.raises(CookieParseError):
        parse_credentials("bare_token_only", "header")


@pytest.mark.parametrize(
    ("format_name", "envelope", "expiry_name"),
    [
        ("cookie_editor_json", lambda items: items, "expirationDate"),
        ("storage_state_json", lambda items: {"cookies": items, "origins": []}, "expires"),
    ],
)
def test_json_formats_filter_domain_and_only_positive_past_expiration(
    format_name, envelope, expiry_name
):
    items = [
        {"domain": ".douyin.com", "name": "UIFID", "value": "imported", expiry_name: 400},
        {"domain": "DOUYIN.COM", "name": "sessionid", "value": "retained", expiry_name: -1},
        {"domain": "douyin.com", "name": "ttwid", "value": "session-only", expiry_name: 0},
        {"domain": "douyin.com", "name": "msToken", "value": "boundary", expiry_name: 200},
        {"domain": "douyin.com", "name": "obsolete", "value": "skip", expiry_name: 199},
        {"domain": ".example.com", "name": "tracker", "value": "skip"},
        {"domain": "douyin.com.example.com", "name": "lookalike", "value": "skip"},
    ]
    raw = json.dumps(envelope(items))
    parsed = parse_credentials(raw, now=200)
    assert parsed == parse_credentials(raw, format_name, now=200)
    assert parsed.detected_format == format_name
    assert parsed.meta["present_keys"] == ["UIFID", "msToken", "sessionid", "ttwid"]
    assert parsed.meta["missing_recommended_keys"] == ["sessionid_ss"]


def test_netscape_crlf_cookie_and_httponly_prefix():
    raw = "\r\n".join(
        [
            "# Netscape HTTP Cookie File",
            "",
            "#HttpOnly_.douyin.com\tTRUE\t/\tTRUE\t0\tsessionid\tfixture-value",
            "douyin.com\tFALSE\t/\tTRUE\t400\tttwid\tsecond%3D",
            ".douyin.com\tTRUE\t/\tTRUE\t199\tignored\told",
            "example.com\tFALSE\t/\tFALSE\t0\tignored\tforeign",
        ]
    )
    parsed = parse_credentials(raw, now=200)
    assert parsed == parse_credentials(raw, "netscape_txt", now=200)
    assert parsed.detected_format == "netscape_txt"
    assert parsed.credentials.cookie_header == "sessionid=fixture-value; ttwid=second%3D"


@pytest.mark.parametrize("format_name", ["cookie_editor_json", "storage_state_json", "netscape_txt"])
def test_import_prefers_www_then_longest_matching_path(format_name):
    rows = [
        (".www.douyin.com", "/aweme/v1", "0", "sessionid", "fixture-specific,matching"),
        ("www.douyin.com", "/", "0", "sessionid", "less-specific-path"),
        (".douyin.com", "/aweme/v1/web/", "0", "sessionid", "less-specific-domain"),
        ("www.douyin.com", "/aweme/v1/web/aweme/", "0", "sessionid", "too-narrow"),
        ("www.douyin.com", "/aweme/v1/we", "0", "prefix_only", "no-slash-boundary"),
        ("www.douyin.com", "/login", "0", "login_only", "wrong-path"),
        ("www.douyin.com", "/aweme/v1/web/", "0", "ttwid", "exact-api-path"),
        ("live.douyin.com", "/", "not-a\rtimestamp", "foreign", "unexpected-subdomain"),
        ("www.douyin.com.example.com", "/", "not-a-timestamp", "foreign", "wrong-domain"),
    ]
    if format_name == "netscape_txt":
        raw = "\n".join(
            f"{domain}\tTRUE\t{path}\tTRUE\t{expires}\t{name}\t{value}"
            for domain, path, expires, name, value in rows
        )
    else:
        items = [
            dict(domain=domain, path=path, expires=expires, name=name, value=value)
            for domain, path, expires, name, value in rows
        ]
        raw = json.dumps({"cookies": items} if format_name == "storage_state_json" else items)
    assert parse_credentials(raw, format_name, now=200).credentials.cookies == {
        "sessionid": "fixture-specific,matching",
        "ttwid": "exact-api-path",
    }


def test_netscape_expiration_accepts_and_floors_fractional_timestamps():
    raw = (
        "www.douyin.com\tFALSE\t/\tTRUE\t200.5\texpired\tfixture-expired\n"
        ".douyin.com\tTRUE\t/\tTRUE\t201.5\tsessionid\tfixture-retained"
    )
    assert parse_credentials(raw, "netscape_txt", now=200.25).credentials.cookies == {
        "sessionid": "fixture-retained",
    }
    with pytest.raises(CookieParseError) as error:
        parse_credentials(raw.replace("200.5", "invalid"), "netscape_txt", now=200.25)
    assert error.value.line_number == 1


@pytest.mark.parametrize(
    ("raw", "format_name", "line"),
    [
        ("sessionid=synthetic-private\r\nX-Header: set", "header", None),
        ("Cookie: x=synthetic-private\x00", "header", None),
        ("sessionid=synthetic-private; bad name=e", "header", None),
        ('[\n{"value": "synthetic-private"\n]', "cookie_editor_json", 3),
        (
            '[{"domain":".douyin.com","name":"x","value":"synthetic-private\\nboom"}]',
            "cookie_editor_json",
            None,
        ),
        (
            "# Netscape HTTP Cookie File\n\n.douyin.com\tTRUE\t/\tFALSE\tsynthetic-private",
            "netscape_txt",
            3,
        ),
        (
            "# Netscape HTTP Cookie File\n.douyin.com\tTRUE\t/\tTRUE\t0\tx\tsynthetic-private\r",
            "netscape_txt",
            2,
        ),
    ],
)
def test_invalid_cookie_diagnostics_do_not_keep_raw_input(raw, format_name, line):
    with pytest.raises(CookieParseError) as captured:
        parse_credentials(raw, format_name)
    error = captured.value
    assert error.format_hint == format_name
    assert error.line_number == line
    assert "synthetic-private" not in repr(error)
    assert "synthetic-private" not in repr(vars(error))
    assert error.__context__ is None


def test_credentials_limit_applies_to_bytes_and_user_agent_is_single_line():
    prefix = b"sessionid="
    at_limit = prefix + b"z" * (MAX_CREDENTIALS_BYTES - len(prefix))
    assert parse_credentials(at_limit).meta["cookie_count"] == 1
    with pytest.raises(CookieParseError, match="512 KiB"):
        parse_credentials(at_limit + b"z")
    with pytest.raises(CookieParseError, match="512 KiB"):
        parse_credentials("字" * (MAX_CREDENTIALS_BYTES // 2))
    with pytest.raises(CookieParseError, match="User-Agent"):
        parse_credentials("key=fake", user_agent="fake\r\nCookie: dummy")
    with pytest.raises(CookieParseError, match="UTF-8") as captured:
        parse_credentials(b"key=synthetic-private\xff")
    assert captured.value.__context__ is None


def test_empty_or_entirely_expired_credentials_are_rejected():
    with pytest.raises(CookieParseError, match="No usable"):
        parse_credentials("Cookie:")
    raw = '[{"domain":".douyin.com","name":"x","value":"fake","expires":20}]'
    with pytest.raises(CookieParseError, match="No usable"):
        parse_credentials(raw, now=21)
