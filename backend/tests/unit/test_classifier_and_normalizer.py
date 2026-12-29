import json
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import pytest
from sqlalchemy import select

from app.collectors.base import MEDIA_REFERER, MediaCandidate
from app.collectors.classifier import classify_response
from app.collectors.errors import (
    CollectorError,
    ContentUnavailableError,
    RateLimitedError,
    SessionExpiredError,
    VerificationRequiredError,
)
from app.collectors.normalizer import (
    is_article_item,
    normalize_aweme_item,
    normalize_collection_item,
)
from app.db.migrations import upgrade_database
from app.db.models import MediaAsset
from app.db.session import DatabaseManager
from app.repositories.works_repo import WorksRepository
from app.storage.exporter import is_valid_full_payload
from app.storage.layout import LibraryLayout


@pytest.mark.parametrize("fields", [
    {"aweme_type": 163},
    {"aweme_type": "163"},
    {"is_article": "true"},
    {"article_content": "长文"},
    {"article_content": {"blocks": ["长文"]}},
    {"article_info": '{"article_type":1}'},
    {"article_info": {"article_id": 123}},
    {"article_info": {"article_type": "1"}},
    {"article_info": {"fe_data": {"blocks": []}}},
    {"article_info": {"article_title": "标题"}},
    {"article_info": {"title": "标题"}},
    {"article_info": {"content": "长文"}},
    {"article_info": {"article_content": "长文"}},
    {"share_url": "https://www.douyin.com/article/123?example=1"},
    {"share_info": {"share_url": "/article/123"}},
])
def test_articles_are_ignored_even_if_payload_has_media_metadata(douyin_fixture, fields):
    item = {**douyin_fixture("works")["h264"], **fields}
    assert is_article_item(item)
    work = normalize_aweme_item(item)
    assert work.is_ignored and work.is_stub
    assert work.work_type == "unknown" and work.availability == "active"
    assert work.upstream_reason == "unsupported_article" and work.media_candidates == []
    assert work.raw_payload == item


@pytest.mark.parametrize(("name", "aweme_type"), [
    ("h264", 0), ("h264", 4), ("album", 2), ("album", 68), ("live", 150),
])
@pytest.mark.parametrize("info", [
    {}, None, " {}", "null", "[]", {"article_type": 0},
    {"article_id": "0", "article_type": "0", "article_title": " "},
])
def test_empty_article_fields_and_paths_in_query_do_not_hide_ordinary_works(
    douyin_fixture, name, aweme_type, info,
):
    item = {
        **douyin_fixture("works")[name],
        "aweme_type": aweme_type,
        "is_article": 0,
        "article_content": {},
        "article_info": info,
        "share_url": "https://www.douyin.com/video/123?redirect=/article/456",
    }
    assert not is_article_item(item)
    assert not normalize_aweme_item(item).is_ignored


@pytest.mark.parametrize(
    ("http_status", "body", "exception", "code"),
    [
        (401, "", SessionExpiredError, "SESSION_EXPIRED"),
        (200, '{"status_code":"2483"}', SessionExpiredError, "SESSION_EXPIRED"),
        (200, '{"error_code":"401"}', SessionExpiredError, "SESSION_EXPIRED"),
        (200, '{"status_code":0,"is_login":false}', SessionExpiredError, "SESSION_EXPIRED"),
        (200, '{"is_login":"FaLsE"}', SessionExpiredError, "SESSION_EXPIRED"),
        (200, '{"data":{"is_login":"FALSE"}}', SessionExpiredError, "SESSION_EXPIRED"),
        (200, '{"data":{"error_code":"2483"}}', SessionExpiredError, "SESSION_EXPIRED"),
        (200, '{"data":{"status_message":"请先登录"}}', SessionExpiredError, "SESSION_EXPIRED"),
        (200, '{"status_code":1,"status_msg":"请先登录"}', SessionExpiredError, "SESSION_EXPIRED"),
        (200, "Not logged in", SessionExpiredError, "SESSION_EXPIRED"),
        (429, "", RateLimitedError, "RATE_LIMITED"),
        (403, "Blocked by ArgusSecurityPlugin", RateLimitedError, "ARGUS_REJECTED"),
        (403, "<html>Forbidden</html>", RateLimitedError, "GATEWAY_REJECTED"),
        (
            403,
            "<html>ArgusSecurityPlugin /verify_center</html>",
            VerificationRequiredError,
            "VERIFICATION_REQUIRED",
        ),
        (200, " \n\t", RateLimitedError, "EMPTY_RESPONSE"),
        (
            200,
            '<html><script src="/secsdk/check.js"></script></html>',
            VerificationRequiredError,
            "VERIFICATION_REQUIRED",
        ),
        (
            200,
            "<html>ttwid verification</html>",
            VerificationRequiredError,
            "VERIFICATION_REQUIRED",
        ),
        (200, "<html>captcha</html>", VerificationRequiredError, "VERIFICATION_REQUIRED"),
        (200, "<html>verify_page</html>", VerificationRequiredError, "VERIFICATION_REQUIRED"),
        (200, "<html>BDTuring</html>", VerificationRequiredError, "VERIFICATION_REQUIRED"),
        (403, "<html>_wafChallengeId</html>", VerificationRequiredError, "VERIFICATION_REQUIRED"),
        (200, "<html>unexpected</html>", CollectorError, "INVALID_RESPONSE"),
        (200, "[]", CollectorError, "INVALID_RESPONSE"),
        (200, '{"invalid":NaN}', CollectorError, "INVALID_RESPONSE"),
        (200, '{"invalid":1e999}', CollectorError, "INVALID_RESPONSE"),
        (
            200,
            '{"is_login":false,"captcha":{}}',
            SessionExpiredError,
            "SESSION_EXPIRED",
        ),
        (502, "<html>Bad gateway</html>", CollectorError, "UPSTREAM_HTTP_ERROR"),
        (302, "Redirect", CollectorError, "UPSTREAM_HTTP_ERROR"),
        (200, '{"status_code":7654}', CollectorError, "UPSTREAM_STATUS_ERROR"),
        (200, '{"status_code":"unknown"}', CollectorError, "UPSTREAM_STATUS_ERROR"),
        (
            200,
            '{"status_code":0,"data":{"error_code":7654}}',
            CollectorError,
            "UPSTREAM_STATUS_ERROR",
        ),
    ],
)
def test_response_classification_exact_exception(http_status, body, exception, code):
    with pytest.raises(exception) as raised:
        classify_response(http_status, body)
    assert type(raised.value) is exception
    assert raised.value.http_status == http_status
    assert raised.value.code == code


@pytest.mark.parametrize("status_code", [8, 2154, 2156, 10000, 10001, "10001"])
def test_all_business_risk_codes(status_code):
    with pytest.raises(VerificationRequiredError) as raised:
        classify_response(200, json.dumps({"status_code": status_code}))
    assert raised.value.upstream_status_code == int(status_code)


@pytest.mark.parametrize(
    "payload",
    [
        {"status_code": 0, "error_code": "2154"},
        {"status_code": 0, "data": {"error_code": 2154}},
        {"status_code": 0, "data": {"status_code": 2154}},
    ],
)
def test_error_envelope_verification_preserves_triggering_code(payload):
    with pytest.raises(VerificationRequiredError) as raised:
        classify_response(200, json.dumps(payload))
    assert raised.value.upstream_status_code == 2154


@pytest.mark.parametrize("empty", [None, "", False, 0, {}, []])
def test_falsy_challenge_values_and_business_subtrees_are_ignored(empty):
    payload = {
        "status_code": 0,
        "verify_ticket": empty,
        "aweme_list": [{"verify_ticket": "work-field"}],
        "aweme_detail": {"captcha": "work-field"},
        "extra": {"verify_data": {"verify_page": empty}, "collects_list": [{"captcha": True}]},
    }
    assert classify_response(200, json.dumps(payload)) == payload


@pytest.mark.parametrize(
    ("name", "error"),
    [
        ("session_expired", SessionExpiredError),
        ("verify_ticket", VerificationRequiredError),
        ("decision_conf", VerificationRequiredError),
        ("risk_status", VerificationRequiredError),
    ],
)
def test_auth_and_verification_envelopes(douyin_fixture, name, error):
    payload = douyin_fixture("responses")[name]
    with pytest.raises(error) as raised:
        classify_response(200, json.dumps(payload, ensure_ascii=False), expect_work_detail=True)
    assert "offline-fixture-challenge" not in str(raised.value)


@pytest.mark.parametrize(
    ("retry_after", "expected"),
    [("2.5", 2.5), ("-4", 0.0), ("Infinity", None), ("invalid", None), (None, None)],
)
def test_retry_after_seconds(retry_after, expected):
    headers = {"rEtRy-AfTeR": retry_after} if retry_after is not None else None
    with pytest.raises(RateLimitedError) as raised:
        classify_response(429, "", headers)
    assert raised.value.retry_after_seconds == expected


def test_retry_after_http_date():
    retry_at = datetime.now(UTC) + timedelta(seconds=45)
    with pytest.raises(RateLimitedError) as raised:
        classify_response(429, "", {"Retry-After": format_datetime(retry_at, usegmt=True)})
    assert 42 < raised.value.retry_after_seconds <= 45


@pytest.mark.parametrize(
    ("name", "availability", "reason"),
    [
        ("deleted", "deleted_upstream", "is_delete"),
        ("private", "private_upstream", "private_status"),
        ("story_filter", "story_25_filtered", "story_25_filter"),
        ("restricted", "restricted_upstream", "is_prohibited"),
    ],
)
def test_unavailable_details_preserve_raw_tombstone(douyin_fixture, name, availability, reason):
    payload = douyin_fixture("responses")[name]
    with pytest.raises(ContentUnavailableError) as raised:
        classify_response(200, json.dumps(payload), expect_work_detail=True)
    assert raised.value.availability == availability
    assert raised.value.upstream_reason == reason
    assert raised.value.raw_payload == payload


@pytest.mark.parametrize("detail", [{}, {"aweme_detail": None}, {"aweme_detail": {}}])
def test_missing_detail_is_unavailable_only_in_success_envelope(detail):
    with pytest.raises(ContentUnavailableError) as raised:
        classify_response(200, json.dumps({"status_code": 0, **detail}), expect_work_detail=True)
    assert raised.value.availability == "deleted_upstream"
    assert raised.value.upstream_reason == "missing_aweme_detail"

    with pytest.raises(CollectorError) as missing_status:
        classify_response(200, json.dumps(detail), expect_work_detail=True)
    assert type(missing_status.value) is CollectorError
    assert missing_status.value.code == "INVALID_RESPONSE"


def test_invalid_business_status_or_detail_shape_has_distinct_error():
    with pytest.raises(CollectorError) as failed:
        classify_response(200, '{"status_code":7654}', expect_work_detail=True)
    assert type(failed.value) is CollectorError
    assert failed.value.code == "UPSTREAM_STATUS_ERROR"
    with pytest.raises(CollectorError) as malformed:
        classify_response(200, '{"status_code":0,"aweme_detail":[]}', expect_work_detail=True)
    assert malformed.value.code == "INVALID_RESPONSE"


def test_valid_response_keeps_raw_fields_and_ignores_caption_marker(douyin_fixture):
    item = douyin_fixture("works")["h264"]
    item["desc"] = "今天在做 captcha 字体设计"
    payload = {"status_code": 0, "aweme_detail": item, "extra": {"query_id": "offline-fixture"}}
    assert classify_response(200, json.dumps(payload), expect_work_detail=True) == payload
    assert "fixture-secret" not in str(CollectorError("msToken=fixture-secret"))


def test_h264_video_metadata_and_play_addr_fallback(douyin_fixture):
    item = douyin_fixture("works")["h264"]
    work = normalize_aweme_item(item, user_agent="Fixture Browser")
    assert work.raw_payload is item
    assert work.availability == "active" and not work.is_stub
    assert work.work_type == "video"
    assert work.desc_text == item["desc"]
    assert work.hashtags == ["雨天", "散步"]
    assert work.published_at == "2026-01-01T00:00:00.000000Z"
    assert work.published_at_unix == 1767225600
    assert work.author_uid == "7100001" and work.author_unique_id == "demo_street"
    assert work.author_signature == "记录寻常天气"
    assert work.ip_label == "示例属地" and work.comment_count == 0
    assert work.share_url == item["share_info"]["share_url"]
    assert (work.primary_width, work.primary_height, work.primary_codec) == (1080, 1920, "h264")
    assert work.duration_ms == 18400 and work.primary_fps == 30
    assert not work.is_h265
    candidates = {item.role: item for item in work.media_candidates}
    assert candidates["video_primary"].url_list == item["video"]["play_addr"]["url_list"]
    assert set(candidates) == {"video_primary", "cover_origin", "author_avatar"}
    for candidate in candidates.values():
        assert candidate.required_headers == {
            "Referer": MEDIA_REFERER,
            "User-Agent": "Fixture Browser",
        }


def test_video_ranks_resolution_before_bitrate_and_preserves_codec_hints(douyin_fixture):
    item = douyin_fixture("works")["hevc"]
    work = normalize_aweme_item(item)
    video = work.media_candidates[0]
    assert (work.primary_width, work.primary_height) == (3840, 2160)
    assert work.primary_bitrate == 6900000 and work.primary_fps == 59.94
    assert work.primary_codec == "hevc" and work.is_h265
    assert video.gear_name == "normal_4k_1" and video.is_h265
    assert video.url_list == item["video"]["bit_rate"][2]["play_addr"]["url_list"]

    item["video"]["bit_rate"].pop()
    work_2k = normalize_aweme_item(item)
    assert work_2k.primary_width == 2560
    assert work_2k.primary_codec == "hevc" and work_2k.is_h265
    item["video"]["bit_rate"][1]["codec_type"] = "bytevc2"
    work_vvc = normalize_aweme_item(item)
    assert work_vvc.primary_codec == "bytevc2" and not work_vvc.is_h265


@pytest.mark.parametrize(("field", "value"), [("is_h265", 0), ("is_bytevc1", "0")])
@pytest.mark.parametrize("on_variant", [True, False])
def test_local_h264_flag_overrides_parent_hevc(douyin_fixture, field, value, on_variant):
    item = douyin_fixture("works")["h264"]
    video = item["video"]
    video.pop("codec_type")
    video["is_h265"] = 1
    address = video["play_addr"]
    source = {field: value, "play_addr": address} if on_variant else address
    if on_variant:
        video["bit_rate"] = [source]
    else:
        source[field] = value
    work = normalize_aweme_item(item)
    assert work.primary_codec == "h264" and not work.is_h265
    source["is_bytevc2"] = 1
    assert normalize_aweme_item(item).primary_codec == "bytevc2"


def test_media_urls_are_trimmed_and_deduplicated_in_upstream_order(douyin_fixture):
    item = douyin_fixture("works")["h264"]
    first, second = item["video"]["play_addr"]["url_list"]
    item["video"]["play_addr"]["url_list"] = [f"  {first} ", "", second, first, f" {second}\n"]
    work = normalize_aweme_item(item)
    assert work.media_candidates[0].url_list == [first, second]


def test_album_cover_audio_and_avatar(douyin_fixture):
    item = douyin_fixture("works")["album"]
    work = normalize_aweme_item(item)
    assert work.work_type == "image_album"
    assert work.image_count == 2 and work.live_photo_count == 0
    assert (work.primary_width, work.primary_height) == (1080, 1440)
    assert (work.music_id, work.music_title, work.music_author) == ("710003", "落叶", "示例音乐人")
    assets = {(asset.role, asset.sort_order): asset for asset in work.media_candidates}
    assert assets["image_slide", 1].url_list == assets["cover_origin", 0].url_list
    assert assets["image_slide", 2].url_list == item["images"][1]["url_list"]
    assert assets["audio_bgm", 0].url_list == item["music"]["play_url"]["url_list"]
    assert assets["audio_bgm", 0].duration_ms == 12000
    assert assets["author_avatar", 0].url_list == item["author"]["avatar_medium"]["url_list"]
    assert all(asset.required_headers == {"Referer": MEDIA_REFERER} for asset in assets.values())


def test_mixed_live_photo_uses_original_slide_index(douyin_fixture):
    item = douyin_fixture("works")["live"]
    work = normalize_aweme_item(item)
    assert work.work_type == "live_album" and work.live_photo_count == 2
    assert work.image_count == 4
    assert [a.sort_order for a in work.media_candidates if a.role == "image_slide"] == [1, 2, 3, 4]
    live_assets = [a for a in work.media_candidates if a.role == "live_photo_video"]
    assert [a.sort_order for a in live_assets] == [2, 4]
    for asset in live_assets:
        image = item["images"][asset.sort_order - 1]
        assert asset.url_list == image["video"]["play_addr"]["url_list"]

    item["images"][1].pop("video")
    marker_only = normalize_aweme_item(item)
    assert marker_only.work_type == "live_album"
    assert (
        next(
            a
            for a in marker_only.media_candidates
            if (a.role, a.sort_order) == ("live_photo_video", 2)
        )
        .to_asset_candidate()
        .status
        == "unavailable"
    )


@pytest.mark.parametrize("name", ["h264", "album", "live"])
def test_upsert_filters_only_video_bgm_by_setting(douyin_fixture, name):
    works = douyin_fixture("works")
    item = works[name]
    item["music"] = works["album"]["music"]
    work = normalize_aweme_item(item)
    assert "audio_bgm" in {candidate.role for candidate in work.media_candidates}
    assert "audio_bgm" in {asset.role for asset in work.as_upsert_kwargs(True)["assets"]}
    default_roles = {asset.role for asset in work.as_upsert_kwargs()["assets"]}
    assert ("audio_bgm" in default_roles) == (work.work_type != "video")


def test_live_album_bgm_falls_back_to_uri_and_added_sound_music_info(douyin_fixture):
    item = douyin_fixture("works")["live"]
    item["music"] = {
        "title": "海风",
        "play_url": {"uri": "https://cdn-a.example.com/a/sea.mp3", "url_list": []},
    }
    work = normalize_aweme_item(item)
    bgm = next(a for a in work.media_candidates if a.role == "audio_bgm")
    assert bgm.url_list == ["https://cdn-a.example.com/a/sea.mp3"]

    item["music"] = {"title": "海风", "play_url": {"uri": "not-a-url", "url_list": []}}
    item["added_sound_music_info"] = {
        "play_url": {"url_list": ["https://cdn-b.example.com/a/added.m4a"]}
    }
    work2 = normalize_aweme_item(item)
    bgm2 = next(a for a in work2.media_candidates if a.role == "audio_bgm")
    assert bgm2.url_list == ["https://cdn-b.example.com/a/added.m4a"]


@pytest.mark.parametrize("name", ["h264", "album", "live"])
@pytest.mark.parametrize("flag", ["private_status", "part_see"])
def test_playable_private_work_is_active_in_both_list_and_detail(douyin_fixture, name, flag):
    item = douyin_fixture("works")[name]
    item["status"] = {flag: 1}
    payload = {"status_code": 0, "aweme_detail": item}
    assert classify_response(200, json.dumps(payload), expect_work_detail=True) == payload
    work = normalize_aweme_item(item)
    assert work.availability == "active" and work.media_candidates
    assert not work.is_stub

    item["status"]["is_delete"] = True
    item["filter_detail"] = {"filter_reason": "story_25_filter"}
    work = normalize_aweme_item(item)
    assert work.availability == "deleted_upstream" and not work.media_candidates
    with pytest.raises(ContentUnavailableError) as raised:
        classify_response(200, json.dumps(payload), expect_work_detail=True)
    assert raised.value.availability == "deleted_upstream"


@pytest.mark.parametrize("raw_reason", ["upstream_filter_102", 102, 0])
def test_restricted_work_preserves_upstream_filter_reason(raw_reason):
    item = {"aweme_id": "123", "filter_detail": {"filter_reason": raw_reason}}
    payload = {"status_code": 0, "aweme_detail": item}
    work = normalize_aweme_item(item)
    assert (work.availability, work.upstream_reason) == ("restricted_upstream", str(raw_reason))
    with pytest.raises(ContentUnavailableError) as raised:
        classify_response(200, json.dumps(payload), expect_work_detail=True)
    assert raised.value.availability == "restricted_upstream"
    assert raised.value.upstream_reason == str(raw_reason)


@pytest.mark.parametrize(
    ("extra", "availability", "reason"),
    [
        ({}, "unknown", "incomplete_payload"),
        ({"status": {"is_delete": True}}, "deleted_upstream", "is_delete"),
        ({"status": {"private_status": 2}}, "private_upstream", "private_status"),
        ({"status": {"part_see": True}}, "private_upstream", "part_see"),
        (
            {"filter_detail": {"filter_reason": "story_25_filter"}},
            "story_25_filtered",
            "story_25_filter",
        ),
    ],
)
def test_normalize_residual_work(extra, availability, reason):
    raw = {"aweme_id": "123", **extra}
    work = normalize_aweme_item(raw)
    assert work.is_stub and work.availability == availability and work.upstream_reason == reason
    assert not work.media_candidates
    assert work.raw_payload == raw


@pytest.mark.parametrize("bad_id", ["1/2", "123\n", "１２３", "123" * 11, None, True])
def test_normalization_validates_work_id(bad_id):
    with pytest.raises(ValueError, match="Invalid aweme_id"):
        normalize_aweme_item({"aweme_id": bad_id})


def test_media_candidates_reject_cookie_header():
    with pytest.raises(ValueError, match="Referer or User-Agent"):
        MediaCandidate("video_primary", 0, [], {"cOoKiE": "fixture"})


def test_normalize_collection_preserves_raw_metadata(douyin_fixture):
    raw = douyin_fixture("pages")["collections"]["collects_list"][0]
    collection = normalize_collection_item(raw)
    assert collection.remote_id == "720001" and collection.name == "周末见闻"
    assert collection.description == "散步与短途旅行" and collection.reported_item_count == 2
    assert collection.raw_meta is raw
    with pytest.raises(CollectorError, match="missing its ID"):
        normalize_collection_item({"collects_name": "无 ID"})


async def test_normalized_payload_round_trips_through_m1_repository(tmp_path, douyin_fixture):
    db = DatabaseManager(tmp_path / "vault.db")
    await db.initialize()
    try:
        upgrade_database(db.db_path)
        repository = WorksRepository(db, LibraryLayout(tmp_path / "library"))
        item = douyin_fixture("works")["hevc"]
        item["status"] = {"private_status": 1}
        work = normalize_aweme_item(item, user_agent="Fixture Browser")
        assert is_valid_full_payload(
            work.raw_payload, availability=work.availability, work_type=work.work_type
        )
        saved = await repository.upsert_work(**work.as_upsert_kwargs())
        assert saved.availability == "active"
        assert saved.primary_codec == "hevc" and saved.primary_width == 3840
        assert saved.primary_bitrate == 6900000 and saved.is_stub == 0
        directory = repository.layout.root / saved.storage_rel_dir
        assert json.loads((directory / "raw_initial.json").read_text()) == item
        assert json.loads((directory / "raw_latest.json").read_text()) == item

        async with db.read_session() as session:
            video = await session.scalar(
                select(MediaAsset).where(MediaAsset.role == "video_primary")
            )
            assert video.gear_name == "normal_4k_1"
            assert json.loads(video.candidate_urls_json) == work.media_candidates[0].url_list
            assert (
                json.loads(video.required_headers_json) == work.media_candidates[0].required_headers
            )

        residual = douyin_fixture("responses")["private"]["aweme_detail"]
        stub = normalize_aweme_item(residual)
        assert not is_valid_full_payload(
            stub.raw_payload, availability=stub.availability, work_type=stub.work_type
        )
        updated = await repository.upsert_work(**stub.as_upsert_kwargs())
        assert updated.id == saved.id and updated.availability == "private_upstream"
        assert json.loads((directory / "raw_tombstone.json").read_text()) == residual
        assert json.loads((directory / "raw_initial.json").read_text()) == item
        assert json.loads((directory / "raw_latest.json").read_text()) == item

        new_stub = normalize_aweme_item({"aweme_id": "174", "status": {"is_delete": True}})
        fresh = await repository.upsert_work(**new_stub.as_upsert_kwargs())
        assert fresh.is_stub and fresh.archive_status == "metadata_only"
        stub_directory = repository.layout.root / fresh.storage_rel_dir
        assert (stub_directory / "raw_tombstone.json").is_file()
        assert not (stub_directory / "raw_initial.json").exists()
    finally:
        await db.close()
