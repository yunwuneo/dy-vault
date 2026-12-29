from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from app.collectors.base import (
    MEDIA_REFERER,
    CollectedCollection,
    CollectedCreatorProfile,
    CollectedWork,
    MediaCandidate,
)
from app.collectors.errors import CollectorError, Unavailability
from app.collectors.identifiers import clean_creator_display_name, validate_sec_uid
from app.storage.exporter import is_valid_full_payload
from app.storage.layout import validate_aweme_id

ARTICLE_AWEME_TYPES = frozenset({163})
UNSUPPORTED_ARTICLE = "unsupported_article"

_CODECS = {
    "h264": "h264",
    "avc": "h264",
    "avc1": "h264",
    "hevc": "hevc",
    "h265": "hevc",
    "hvc1": "hevc",
    "hev1": "hevc",
    "bytevc1": "hevc",
    "bytevc2": "bytevc2",
    "h266": "bytevc2",
    "vvc": "bytevc2",
}


def _obj(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _array(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _identifier(value: Any) -> str | None:
    return str(value) if type(value) is int and value > 0 else _text(value)


def _number(value: Any) -> int | None:
    if type(value) is int:
        number = value
    elif isinstance(value, str) and len(value) <= 19 and value.isascii() and value.isdecimal():
        number = int(value)
    else:
        return None
    return number if 0 <= number < 2**63 else None


def _positive(value: Any) -> int | None:
    return _number(value) or None


def _fps(value: Any) -> float | None:
    if type(value) not in (int, float, str):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _urls(value: Any) -> list[str]:
    return list(
        dict.fromkeys(
            trimmed
            for url in _array(_obj(value).get("url_list"))
            if isinstance(url, str) and (trimmed := url.strip())
        )
    )


def _music_urls(value: Any) -> list[str]:
    urls = _urls(value)
    if urls:
        return urls
    uri = _text(_obj(value).get("uri"))
    if uri and uri.lower().startswith(("http://", "https://")):
        return [uri]
    return []


def _first_address(*addresses: Any) -> dict[str, Any]:
    return next((address for address in addresses if _urls(address)), {})


def _music_address(raw_item: dict[str, Any], music: dict[str, Any]) -> dict[str, Any]:
    added = _obj(raw_item.get("added_sound_music_info"))
    for candidate in (music.get("play_url"), music.get("audio_track"), added.get("play_url")):
        urls = _music_urls(candidate)
        if urls:
            return {"url_list": urls}
    return {}


def _asset(
    role: str,
    order: int,
    address: dict[str, Any],
    headers: dict[str, str],
    *,
    width: int | None = None,
    height: int | None = None,
    **metadata: Any,
) -> MediaCandidate:
    return MediaCandidate(
        role,
        order,
        _urls(address),
        headers.copy(),
        width=_positive(address.get("width")) or width,
        height=_positive(address.get("height")) or height,
        **metadata,
    )


def _codec(rate: dict[str, Any], video: dict[str, Any], address: dict[str, Any]) -> str | None:
    for source in (rate, address, video):
        value = _text(source.get("codec_type")) or _text(source.get("video_codec"))
        if value:
            codec = _CODECS.get(value.lower().replace(".", ""))
            if codec:
                return codec
        if source.get("is_bytevc2") is True or _number(source.get("is_bytevc2")) == 1:
            return "bytevc2"
        hevc_flags = (source.get("is_h265"), source.get("is_bytevc1"))
        if any(flag is True or _number(flag) == 1 for flag in hevc_flags):
            return "hevc"
        if source is not video and any(flag is False or _number(flag) == 0 for flag in hevc_flags):
            return "h264"
    return None


def _video_candidate(
    video: dict[str, Any],
    headers: dict[str, str],
    role: str = "video_primary",
    order: int = 0,
) -> MediaCandidate:
    variants = [
        (rate, _obj(rate.get("play_addr")))
        for rate in _array(video.get("bit_rate"))
        if isinstance(rate, dict) and _urls(rate.get("play_addr"))
    ]

    def quality(variant: tuple[dict[str, Any], dict[str, Any]]) -> tuple[int, int]:
        rate, address = variant
        width = _positive(address.get("width")) or _positive(rate.get("width")) or 0
        height = _positive(address.get("height")) or _positive(rate.get("height")) or 0
        return width * height, _positive(rate.get("bit_rate")) or 0

    rate, address = max(variants, key=quality, default=({}, _obj(video.get("play_addr"))))
    codec = _codec(rate, video, address)
    return _asset(
        role,
        order,
        address,
        headers,
        width=_positive(rate.get("width")) or _positive(video.get("width")),
        height=_positive(rate.get("height")) or _positive(video.get("height")),
        duration_ms=_positive(rate.get("duration")) or _positive(video.get("duration")),
        video_codec=codec,
        audio_codec=_text(rate.get("audio_codec")) or _text(video.get("audio_codec")),
        bitrate=_positive(rate.get("bit_rate")) or _positive(video.get("bit_rate")),
        fps=_fps(rate.get("FPS") or rate.get("fps")) or _fps(video.get("FPS") or video.get("fps")),
        gear_name=_text(rate.get("gear_name")) or _text(video.get("gear_name")),
        is_h265=codec == "hevc",
    )


def _published(unix: Any) -> tuple[str | None, int | None]:
    timestamp = _positive(unix)
    if timestamp is not None:
        try:
            published_at = datetime.fromtimestamp(timestamp, UTC).isoformat(timespec="microseconds")
        except (ValueError, OSError, OverflowError):
            pass
        else:
            return published_at.replace("+00:00", "Z"), timestamp
    return None, None


def _image_address(image: dict[str, Any]) -> dict[str, Any]:
    return _first_address(image, image.get("display_image"))


def _has_playable_media(item: dict[str, Any]) -> bool:
    images = _array(item.get("images"))
    is_album = bool(images) or _number(item.get("aweme_type")) == 68
    work_type = "image_album" if is_album else "video"
    if not is_valid_full_payload(item, availability="active", work_type=work_type):
        return False
    if is_album:
        return any(_image_address(_obj(image)) for image in images)
    return bool(_video_candidate(_obj(item.get("video")), {}).url_list)


def _flag(value: Any) -> bool:
    if isinstance(value, str):
        return value.lower() == "true" or _positive(value.removeprefix("-")) is not None
    return value is True or (type(value) is int and value != 0)


def _optional_bool_flag(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if type(value) is int and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        trimmed = value.strip().lower()
        if trimmed in {"1", "true"}:
            return True
        if trimmed in {"0", "false"}:
            return False
    return None


def _article_value(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in {"", "{}", "null", "[]"}
    return isinstance(value, (Mapping, list)) and bool(value)


def is_article_item(raw_item: Mapping[str, Any]) -> bool:
    if _number(raw_item.get("aweme_type")) in ARTICLE_AWEME_TYPES or _flag(raw_item.get("is_article")):
        return True
    content = raw_item.get("article_content")
    if _text(content) or (isinstance(content, Mapping) and content):
        return True
    info = raw_item.get("article_info")
    if isinstance(info, str) and _article_value(info):
        return True
    if isinstance(info, Mapping):
        article_id = _identifier(info.get("article_id"))
        if (
            (article_id and article_id.strip() != "0" and _article_value(article_id))
            or _positive(info.get("article_type"))
            or any(
                _article_value(info.get(key))
                for key in ("article_content", "fe_data", "article_title", "title", "content")
            )
        ):
            return True
    share = raw_item.get("share_info")
    shared_url = share.get("share_url") if isinstance(share, Mapping) else None
    for url in (raw_item.get("share_url"), shared_url):
        if isinstance(url, str):
            try:
                if "/article/" in urlsplit(url.strip()).path:
                    return True
            except ValueError:
                continue
    return False


def work_unavailability(
    item: dict[str, Any],
    *,
    envelope: dict[str, Any] | None = None,
    has_playable_media: bool | None = None,
) -> tuple[Unavailability, str] | None:
    envelope = envelope or {}
    sources = (_obj(item.get("status")), item, _obj(envelope.get("status")), envelope)

    def flagged(name: str) -> bool:
        return any(_flag(source.get(name)) for source in sources)

    if flagged("is_delete"):
        return "deleted_upstream", "is_delete"
    for source in (envelope, item):
        reason = _obj(source.get("filter_detail")).get("filter_reason")
        if type(reason) is int:
            reason = str(reason)
        if reason == "story_25_filter":
            return "story_25_filtered", reason
        if isinstance(reason, str) and reason.strip():
            return "restricted_upstream", reason
    for name in ("private_status", "part_see"):
        if flagged(name):
            if has_playable_media is None:
                has_playable_media = _has_playable_media(item)
            if not has_playable_media:
                return "private_upstream", name
            break
    for name in ("is_prohibited", "is_restricted"):
        if flagged(name):
            return "restricted_upstream", name
    return None


def normalize_aweme_item(
    raw_item: dict[str, Any], *, user_agent: str | None = None
) -> CollectedWork:
    aweme_id = validate_aweme_id(_identifier(raw_item.get("aweme_id")) or "")
    if is_article_item(raw_item):
        return CollectedWork(
            aweme_id=aweme_id,
            work_type="unknown",
            availability="active",
            is_stub=True,
            raw_payload=raw_item,
            is_top=_flag(raw_item.get("is_top")),
            desc_text=_text(raw_item.get("desc")) or "",
            upstream_reason=UNSUPPORTED_ARTICLE,
            is_ignored=True,
        )
    video, author, music, stats = (
        _obj(raw_item.get(key)) for key in ("video", "author", "music", "statistics")
    )
    headers = {"Referer": MEDIA_REFERER}
    if user_agent:
        headers["User-Agent"] = user_agent

    images = [_obj(image) for image in _array(raw_item.get("images"))]
    slides: list[MediaCandidate] = []
    live_videos: list[MediaCandidate] = []
    primary = None
    if images or _number(raw_item.get("aweme_type")) == 68:
        for index, image in enumerate(images, 1):
            address = _image_address(image)
            slides.append(
                _asset(
                    "image_slide",
                    index,
                    address,
                    headers,
                    width=_positive(image.get("width")),
                    height=_positive(image.get("height")),
                )
            )
            live = _video_candidate(_obj(image.get("video")), headers, "live_photo_video", index)
            if _number(image.get("live_photo_type")) == 1 or live.url_list:
                live_videos.append(live)
        work_type = "live_album" if live_videos else "image_album"
        media = slides + live_videos
    elif video:
        work_type = "video"
        primary = _video_candidate(video, headers)
        media = [primary]
    else:
        work_type = "unknown"
        media = []

    playable = (
        any(item.url_list for item in (slides if images else media))
        and is_valid_full_payload(raw_item, availability="active", work_type=work_type)
    )
    availability, reason = work_unavailability(raw_item, has_playable_media=playable) or (
        ("active", None) if playable else ("unknown", "incomplete_payload")
    )

    is_stub = availability != "active"
    music_duration = _positive(music.get("duration"))
    music_duration_ms = _number(1000 * music_duration) if music_duration is not None else None
    if is_stub:
        media = []
    else:
        cover = _first_address(video.get("origin_cover"), video.get("cover"))
        if not cover and (first_slide := next((slide for slide in slides if slide.url_list), None)):
            cover = {
                "url_list": first_slide.url_list,
                "width": first_slide.width,
                "height": first_slide.height,
            }
        avatar = _first_address(
            author.get("avatar_larger"), author.get("avatar_medium"), author.get("avatar_thumb")
        )
        music_address = _music_address(raw_item, music)
        if _urls(music_address):
            media.append(
                _asset("audio_bgm", 0, music_address, headers, duration_ms=music_duration_ms)
            )
        if cover:
            media.append(_asset("cover_origin", 0, cover, headers))
        if avatar:
            media.append(_asset("author_avatar", 0, avatar, headers))

    base_media = primary or (slides[0] if slides else None)
    hashtags = dict.fromkeys(
        name
        for field in ("text_extra", "cha_list")
        for item in _array(raw_item.get(field))
        if (name := _text(_obj(item).get("hashtag_name")) or _text(_obj(item).get("cha_name")))
    )
    published_at, published_at_unix = _published(raw_item.get("create_time"))
    return CollectedWork(
        aweme_id=aweme_id,
        work_type=work_type,
        availability=availability,
        is_stub=is_stub,
        raw_payload=raw_item,
        is_top=_flag(raw_item.get("is_top")),
        desc_text=_text(raw_item.get("desc")) or _text(raw_item.get("caption")) or "",
        hashtags=list(hashtags),
        author_sec_uid=_text(author.get("sec_uid")),
        author_uid=_identifier(author.get("uid")),
        author_unique_id=_identifier(author.get("unique_id")),
        author_nickname=_text(author.get("nickname")) or "",
        author_signature=_text(author.get("signature")),
        music_id=_identifier(music.get("id_str")) or _identifier(music.get("id")),
        music_title=_text(music.get("title")),
        music_author=_text(music.get("author")),
        ip_label=_text(raw_item.get("ip_label")) or _text(raw_item.get("ip_attribution")),
        duration_ms=(
            (primary.duration_ms if primary else None)
            or _positive(raw_item.get("duration"))
            or next((item.duration_ms for item in live_videos if item.duration_ms), None)
            or (music_duration_ms if images else None)
        ),
        image_count=len(slides),
        live_photo_count=len(live_videos),
        primary_width=base_media.width if base_media else None,
        primary_height=base_media.height if base_media else None,
        primary_codec=primary.video_codec if primary else None,
        is_h265=primary.is_h265 if primary else False,
        primary_bitrate=primary.bitrate if primary else None,
        primary_fps=primary.fps if primary else None,
        digg_count=_number(stats.get("digg_count")),
        comment_count=_number(stats.get("comment_count")),
        collect_count=_number(stats.get("collect_count")),
        share_count=_number(stats.get("share_count")),
        published_at=published_at,
        published_at_unix=published_at_unix,
        share_url=_text(raw_item.get("share_url"))
        or _text(_obj(raw_item.get("share_info")).get("share_url")),
        upstream_reason=reason,
        media_candidates=media,
        user_digged=_optional_bool_flag(raw_item.get("user_digged")),
        user_collected=_optional_bool_flag(raw_item.get("collect_stat")),
        aweme_type=_number(raw_item.get("aweme_type")),
    )


def normalize_collection_item(raw_col: dict[str, Any]) -> CollectedCollection:
    remote_id = _identifier(raw_col.get("collects_id"))
    if not remote_id:
        raise CollectorError("Douyin collection is missing its ID", code="INVALID_COLLECTION")
    return CollectedCollection(
        remote_id=remote_id,
        name=_text(raw_col.get("collects_name")) or "",
        description=_text(raw_col.get("description")),
        reported_item_count=_number(raw_col.get("total_number")),
        raw_meta=raw_col,
    )


def normalize_creator_profile(raw_user: dict[str, Any]) -> CollectedCreatorProfile:
    followers = _number(raw_user.get("follower_count"))
    if followers is None:
        followers = _number(raw_user.get("mplatform_followers_count"))
    return CollectedCreatorProfile(
        sec_uid=validate_sec_uid(_identifier(raw_user.get("sec_uid")) or ""),
        uid=_identifier(raw_user.get("uid")),
        unique_id=_text(raw_user.get("unique_id")),
        short_id=_identifier(raw_user.get("short_id")),
        nickname=clean_creator_display_name(_text(raw_user.get("nickname")) or "") or "",
        signature=_text(raw_user.get("signature")),
        avatar_urls=_urls(_first_address(
            raw_user.get("avatar_larger"), raw_user.get("avatar_medium"), raw_user.get("avatar_thumb")
        )),
        aweme_count=_number(raw_user.get("aweme_count")),
        follower_count=followers,
        following_count=_number(raw_user.get("following_count")),
        is_private=_flag(raw_user.get("secret")),
        is_banned=_flag(raw_user.get("is_ban")) or _flag(raw_user.get("user_deleted")),
        raw_meta=raw_user,
    )
