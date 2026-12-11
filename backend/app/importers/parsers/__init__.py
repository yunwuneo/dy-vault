"""Recognize archive sidecars and retain bounded metadata and raw payload references."""

import json
import math
import re
from contextlib import suppress
from datetime import UTC, datetime
from itertools import islice
from pathlib import PurePosixPath
from typing import Any
from xml.etree import ElementTree
from xml.parsers import expat
from zoneinfo import ZoneInfo

from app.api.errors import AppError
from app.collectors.identifiers import BARE_SEC_UID_RE, validate_sec_uid
from app.collectors.normalizer import normalize_aweme_item
from app.db.models import ASSET_ROLES, WORK_TYPES, format_utc
from app.importers.models import Metadata, SourceError, SourceFile
from app.importers.sniff import MIB, SIDECAR_MAX_BYTES, read_text
from app.importers.sources import SourceReader
from app.security.redaction import redact_text
from app.security.url_guard import DOUYIN_ALLOWED_DOMAINS, sanitize_and_validate_url
from app.services.url_resolver import extract_aweme_id_from_url, extract_sec_uid_from_url
from app.storage.exporter import is_valid_full_payload
from app.storage.layout import validate_aweme_id

_FIELDS = {
    "aweme_id": (
        "aweme_id",
        "awemeid",
        "item_id",
        "video_id",
        "id",
        "作品id",
        "视频id",
        "作品编号",
    ),
    "desc_text": (
        "desc",
        "desc_text",
        "description",
        "caption",
        "title",
        "plot",
        "文案",
        "标题",
        "描述",
        "作品标题",
    ),
    "author_nickname": (
        "nickname",
        "author_nickname",
        "author",
        "uploader",
        "creator",
        "channel",
        "作者",
        "昵称",
        "作者昵称",
    ),
    "author_uid": ("author_uid", "uploader_id", "作者id"),
    "author_sec_uid": ("author_sec_uid", "sec_uid", "sec_user_id"),
    "author_unique_id": ("author_unique_id", "unique_id", "抖音号"),
    "author_signature": ("author_signature",),
    "published_at": (
        "published_at",
        "create_time",
        "create_time_iso",
        "publish_time",
        "created_at",
        "timestamp",
        "release_date",
        "upload_date",
        "date",
        "premiered",
        "aired",
        "发布时间",
        "发布日期",
        "时间",
    ),
    "share_url": ("share_url", "webpage_url", "url", "链接", "分享链接", "作品链接"),
    "hashtags": ("hashtags", "tags", "tag", "话题", "标签"),
    "music_title": ("music_title", "bgm", "音乐", "音乐标题"),
    "music_author": ("music_author", "音乐作者"),
    "music_id": ("music_id",),
    "work_type": ("work_type", "作品类型"),
    "duration_ms": ("duration_ms",),
    "image_count": ("image_count",),
}
_NESTED_FIELDS = {
    "author": {
        "author_nickname": "nickname",
        "author_uid": "uid",
        "author_sec_uid": "sec_uid",
        "author_unique_id": "unique_id",
        "author_signature": "signature",
    },
    "music": {"music_title": "title", "music_author": "author", "music_id": "id"},
}
_COUNTS = {
    "digg_count": ("digg_count", "like_count", "点赞数", "点赞数量"),
    "comment_count": ("comment_count", "评论数", "评论数量"),
    "collect_count": ("collect_count", "收藏数", "收藏数量"),
    "share_count": ("share_count", "repost_count", "分享数", "分享数量"),
}
_KIND_TYPES = {
    "album": "image_album",
    "image": "image_album",
    "images": "image_album",
    "note": "image_album",
    "video": "video",
    "live": "live_album",
    "live_album": "live_album",
}
_PRIORITY = {
    "dy_vault": 0.98,
    "douyin_raw": 0.95,
    "ytdlp_info": 0.90,
    "flat_json": 0.82,
    "nfo_xml": 0.75,
    "sidecar_txt": 0.60,
}
_URL = re.compile(r"https?://[^\s\u3000<>]+", re.IGNORECASE)
_HASHTAG = re.compile(r"#([\w·-]+)")
_ID = re.compile(r"(?<![0-9])[0-9]{16,20}(?![0-9])")
_DATE_PREFIX = re.compile(
    r"^(?:\[)?(20[0-9]{2}[-_.]?[01][0-9][-_.]?[0-3][0-9]"
    r"(?:[ T_][0-2][0-9][:-]?[0-5][0-9][:-]?[0-5][0-9])?)(?:\])?(?=[_\s.-]|$)"
)
_SHANGHAI = ZoneInfo("Asia/Shanghai")


def numeric_id(value: Any) -> str | None:
    if type(value) not in {int, str}:
        return None
    try:
        return validate_aweme_id(str(value).strip())
    except ValueError:
        return None


def path_numeric_id(value: str) -> str | None:
    value = value.strip()
    if len(value) in {10, 13, 14} or len(value) == 17 and value.startswith(("19", "20")):
        return None
    return numeric_id(value)


def filename_id(name: str) -> str | None:
    candidates = [match[0] for match in _ID.finditer(name) if path_numeric_id(match[0])]
    strong = [value for value in candidates if len(value) == 19 and value[0] in "67"]
    values = set(strong or candidates)
    return next(iter(values)) if len(values) == 1 else None


def clean_text(value: Any, limit: int = 4096) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.encode("utf-8", errors="replace").decode().replace("\x00", "").strip()
    return redact_text(value[:limit]) if value else None


def published(value: Any) -> str | None:
    try:
        if isinstance(value, str):
            value = value.strip()
            if re.fullmatch(r"(?:19|20)[0-9]{6}", value):
                stamp = datetime.strptime(value, "%Y%m%d")
            elif re.fullmatch(r"-?[0-9]{9,13}(?:\.[0-9]+)?", value):
                return published(float(value))
            else:
                stamp = datetime.fromisoformat(value.replace("/", "-"))
        elif type(value) in {int, float} and math.isfinite(value):
            stamp = datetime.fromtimestamp(value / 1000 if abs(value) >= 10**12 else value, UTC)
        else:
            return None
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=_SHANGHAI)
        return format_utc(stamp)
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def allowed_share(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) > 2048:
        return None
    try:
        url = sanitize_and_validate_url(value, allowed_domains=DOUYIN_ALLOWED_DOMAINS)
        resolved = extract_aweme_id_from_url(url)
        if resolved is not None:
            return resolved[1]
        # Avoid retaining tracking parameters and credentials in imported links.
        return url.partition("?")[0].partition("#")[0]
    except (AppError, ValueError):
        return None


def _tags(value: Any) -> list[str]:
    if isinstance(value, str):
        value = re.split(r"[,，、\s]+", value)
    if not isinstance(value, list):
        return []
    return list(
        dict.fromkeys(
            name
            for item in value[:128]
            if (tag := clean_text(item, 128)) and (name := tag.lstrip("#").strip())
        )
    )


def _normalized(value: Any) -> dict:
    if not isinstance(value, dict):
        return {}
    return {key.strip().casefold(): item for key, item in value.items() if isinstance(key, str)}


def _bounded_int(value: Any, minimum: int = 0) -> int | None:
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        digits = value.lstrip("0") or "0"
        value = int(digits) if len(digits) <= 19 else None
    return value if type(value) is int and minimum <= value < 2**63 else None


def _field_value(field: str, value: Any) -> Any:
    if field in {"aweme_id", "author_uid"}:
        return numeric_id(value)
    if field == "author_sec_uid":
        if isinstance(value, str):
            with suppress(ValueError):
                return validate_sec_uid(value)
        return None
    if field == "published_at":
        return published(value)
    if field == "share_url":
        return allowed_share(value)
    if field == "hashtags":
        return _tags(value) or None
    if field == "work_type":
        return value if value in WORK_TYPES else None
    if field in {"duration_ms", "image_count"}:
        return _bounded_int(value, minimum=int(field == "duration_ms"))
    if field in {"author_signature", "music_id"} and type(value) is int:
        return clean_text(str(value), 256)
    return clean_text(value, 4096 if field == "desc_text" else 256)


def _fields(raw: dict, *, hashtag_text: str | None = None) -> dict:
    normalized = _normalized(raw)
    nested = {}
    for container, names in _NESTED_FIELDS.items():
        obj = _normalized(normalized.get(container))
        nested.update({field: obj.get(key) for field, key in names.items()})
        if container == "author":
            nested["author_sec_uid"] = (
                _field_value("author_sec_uid", obj.get("sec_uid"))
                or obj.get("sec_user_id")
            )
    result = {}
    for field, aliases in _FIELDS.items():
        for value in (*(normalized.get(alias) for alias in aliases), nested.get(field)):
            if (valid := _field_value(field, value)) is not None:
                result[field] = valid
                break
    if "author_sec_uid" not in result:
        for key in ("uploader_url", "channel_url"):
            url = normalized.get(key)
            if isinstance(url, str) and (identity := extract_sec_uid_from_url(url)):
                result["author_sec_uid"] = identity[0]
                break
        else:
            channel_id = normalized.get("channel_id")
            if isinstance(channel_id, str) and BARE_SEC_UID_RE.fullmatch(channel_id):
                result["author_sec_uid"] = validate_sec_uid(channel_id, require_prefix=True)

    stats = _normalized(normalized.get("statistics"))
    for field, aliases in _COUNTS.items():
        for value in (
            *(normalized.get(alias) for alias in aliases),
            *(stats.get(alias) for alias in (*aliases, field.removesuffix("_count"))),
        ):
            if (count := _bounded_int(value)) is not None:
                result[field] = count
                break

    if "work_type" not in result:
        kind = normalized.get("kind")
        mapped = _KIND_TYPES.get(kind.strip().casefold()) if isinstance(kind, str) else None
        if mapped:
            result["work_type"] = mapped
        elif normalized.get("is_image_post") is True:
            result["work_type"] = "image_album"
    if "hashtags" not in result:
        text = result.get("desc_text", "") if hashtag_text is None else hashtag_text
        if tags := _tags([match[1] for match in islice(_HASHTAG.finditer(text), 128)]):
            result["hashtags"] = tags
    return result


def _metadata(kind: str, fields: dict, *, allow_url_id: bool = True) -> Metadata:
    identity = fields.pop("aweme_id", None)
    work_type = fields.pop("work_type", "unknown")
    share = fields.get("share_url")
    if allow_url_id and identity is None and share:
        resolved = extract_aweme_id_from_url(share)
        if resolved:
            identity = resolved[0]
    if stamp := fields.get("published_at"):
        fields["published_at_unix"] = int(datetime.fromisoformat(stamp).timestamp())
    return Metadata(kind, _PRIORITY[kind], identity, kind if identity else None, work_type, fields)


def _vault(data: dict) -> Metadata:
    raw = dict(data)
    for container in ("author", "music"):
        if isinstance(data.get(container), dict):
            raw.update({f"{container}_{key}": value for key, value in data[container].items()})
    if isinstance(stats := data.get("statistics"), dict):
        for name in ("digg", "comment", "collect", "share"):
            value = stats.get(name)
            if type(value) is int and 0 <= value < 2**63:
                raw[f"{name}_count"] = value
    meta = _metadata("dy_vault", _fields(raw))
    if value := clean_text(data.get("ip_label"), 256):
        meta.fields["ip_label"] = value
    if isinstance(assets := data.get("assets"), list):
        for asset in assets[:20000]:
            if not isinstance(asset, dict) or asset.get("role") not in ASSET_ROLES:
                continue
            role, order = asset["role"], asset.get("sort_order", 0)
            if type(order) is int and (
                1 <= order <= 20000 if role in {"image_slide", "live_photo_video"} else order == 0
            ):
                meta.historical.add((role, order))
    return meta


def unwrap(data: Any, location: tuple[str | int, ...] = ()) -> tuple[Any, tuple[str | int, ...]]:
    for _ in range(5):
        if not isinstance(data, dict) or numeric_id(data.get("aweme_id")):
            break
        for name in ("aweme_detail", "aweme", "data", "response", "body", "result", "item"):
            if isinstance(data.get(name), dict):
                data = data[name]
                location += (name,)
                break
        else:
            break
    return data, location


def parse_json_record(
    data: Any,
    file: SourceFile,
    location: tuple[str | int, ...] = (),
    *,
    index_id: str | None = None,
) -> Metadata:
    data, location = unwrap(data, location)
    if not isinstance(data, dict):
        return Metadata()
    if index_id is not None and "aweme_id" not in data:
        data = {"aweme_id": index_id, **data}
    if type(data.get("schema_version")) is int and data["schema_version"] == 1:
        return _vault(data)
    if numeric_id(data.get("aweme_id")) and (
        "video" in data
        or "images" in data
        or "aweme_type" in data
        or file.path.stem.startswith("raw_")
    ):
        aweme = normalize_aweme_item(data)
        fields = aweme.as_upsert_kwargs(True)["metadata"]
        fields["share_url"] = allowed_share(fields["share_url"])
        fields = {
            key: clean_text(value, 4096 if key == "desc_text" else 256)
            if isinstance(value, str) and key != "share_url"
            else value
            for key, value in fields.items()
        }
        fields["hashtags"] = _tags(fields.get("hashtags"))
        fields["author_sec_uid"] = _fields(data).get("author_sec_uid")
        meta = Metadata("douyin_raw", 0.95, aweme.aweme_id, "douyin_raw", aweme.work_type, fields)
        meta.historical = {(item.role, item.sort_order) for item in aweme.media_candidates}
        variant = file.path.stem
        if is_valid_full_payload(data, availability=aweme.availability, work_type=aweme.work_type):
            key = variant if variant in {"raw_initial", "raw_latest"} else "raw_full"
            meta.raw_refs[key] = (file, location)
        elif variant == "raw_tombstone" and aweme.availability != "active":
            meta.raw_refs["raw_tombstone"] = (file, location)
        return meta
    if file.path.name.lower().endswith(".info.json") or any(
        key in data for key in ("extractor", "extractor_key", "_type")
    ):
        fields = _fields(data)
        extractor = str(data.get("extractor_key") or data.get("extractor") or "").lower()
        is_douyin = extractor in {"douyin", "douyin:video", "douyinvideo"}
        if not is_douyin:
            fields.pop("aweme_id", None)
        meta = _metadata("ytdlp_info", fields, allow_url_id=is_douyin)
        if not is_douyin:
            meta.warnings.add("NON_DOUYIN_EXTRACTOR")
        if type(data.get("duration")) in {float, int} and 0 < data["duration"] < 10**8:
            meta.fields["duration_ms"] = round(data["duration"] * 1000)
        return meta
    fields = _fields(data)
    return _metadata("flat_json", fields) if len(fields) >= 2 else Metadata()


def parse_index(data: Any) -> list[tuple[tuple[str | int, ...], dict, str | None]] | None:
    if isinstance(data, list):
        iterable = enumerate(data[:50000])
        base: tuple[str | int, ...] = ()
    elif isinstance(data, dict):
        if isinstance(data.get("aweme_list"), list):
            iterable = enumerate(data["aweme_list"][:50000])
            base = ("aweme_list",)
        elif isinstance(data.get("data"), dict) and isinstance(
            data["data"].get("aweme_list"), list
        ):
            iterable = enumerate(data["data"]["aweme_list"][:50000])
            base = ("data", "aweme_list")
        elif data and all(numeric_id(key) for key in data):
            return [
                ((key,), value, key)
                for key, value in list(data.items())[:50000]
                if isinstance(value, dict)
            ]
        else:
            return None
    else:
        return None
    return [(base + (key,), value, None) for key, value in iterable if isinstance(value, dict)]


class _NfoTreeBuilder(ElementTree.TreeBuilder):
    def __init__(self):
        super().__init__()
        self.depth = 0
        self.count = 0

    def start(self, tag, attrs):
        self.depth += 1
        self.count += 1
        if self.depth > 16 or self.count > 5000:
            raise SourceError("NFO_XML_LIMIT", "XML exceeds its depth or node limit")
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)


def _nfo(text: str) -> Metadata:
    def reject_declaration(*_args):
        raise SourceError("UNSAFE_NFO_XML", "XML declarations for entities and DTDs are forbidden")

    # XMLParser's C implementation hides Expat, so connect the tree target directly.
    def expanded_name(name: str) -> str:
        return "{" + name if "}" in name else name

    target = _NfoTreeBuilder()
    parser = expat.ParserCreate(namespace_separator="}")
    parser.StartElementHandler = lambda name, attrs: target.start(
        expanded_name(name), {expanded_name(key): value for key, value in attrs.items()}
    )
    parser.EndElementHandler = lambda name: target.end(expanded_name(name))
    parser.CharacterDataHandler = target.data
    parser.StartDoctypeDeclHandler = reject_declaration
    parser.EntityDeclHandler = reject_declaration
    parser.UnparsedEntityDeclHandler = reject_declaration
    parser.ExternalEntityRefHandler = reject_declaration
    parser.Parse(text, True)
    root = target.close()

    values: dict[str, Any] = {}
    tags = []
    for element in root.iter():
        name = element.tag.rsplit("}", 1)[-1].lower()
        if name == "uniqueid":
            id_type = element.attrib.get("type", "").lower()
            if id_type in {"douyin", "aweme"}:
                name = "aweme_id"
            elif id_type in {"sec_uid", "douyin_sec_uid"}:
                name = "author_sec_uid"
        if name == "tag":
            tags.append(element.text)
        elif element.text and element.text.strip():
            values.setdefault(name, element.text)
    if tags:
        values["tags"] = tags
    return _metadata("nfo_xml", _fields(values))


def _text_sidecar(text: str) -> Metadata:
    pairs = {}
    for line in text.splitlines():
        if match := re.match(r"([^:：]{1,50})[:：][ \t]*(.+)$", line.lstrip()):
            pairs[match[1]] = match[2]
    fields = _fields(pairs, hashtag_text=text)
    if not fields.get("share_url"):
        fields["share_url"] = next(
            (
                safe
                for match in _URL.finditer(text)
                if (safe := allowed_share(match[0].rstrip("。；，,);")))
            ),
            None,
        )
    if not fields.get("desc_text"):
        fields["desc_text"] = clean_text(_URL.sub("", text))
    return _metadata("sidecar_txt", {key: value for key, value in fields.items() if value})


def parse_sidecar(reader: SourceReader, file: SourceFile) -> Metadata:
    suffix = file.path.suffix.lower()
    limit = MIB if suffix == ".nfo" else SIDECAR_MAX_BYTES
    text = read_text(reader, file, limit)
    try:
        if suffix == ".nfo":
            return _nfo(text)
        if suffix == ".txt":
            return _text_sidecar(text)
        return parse_json_record(json.loads(text), file)
    except (expat.ExpatError, ValueError, TypeError, OverflowError, RecursionError):
        return Metadata(warnings={"INVALID_SIDECAR"})


def filename_fallback(path: PurePosixPath, stem: str) -> Metadata:
    identity = filename_id(stem)
    stamp = None
    if match := _DATE_PREFIX.match(stem):
        timestamp = match[1].replace(".", "-").replace("_", "T" if ":" in match[1] else "-")
        stamp = published(timestamp)
        stem = stem[match.end() :]
    if identity:
        stem = stem.replace(identity, "", 1)
    title = clean_text(re.sub(r"[_\s]+", " ", stem).strip(" []-"))
    if title is None and not identity and path.stem:
        title = clean_text(path.stem)
    fields = {"desc_text": title, "published_at": stamp}
    if stamp:
        fields["published_at_unix"] = int(datetime.fromisoformat(stamp).timestamp())
    return Metadata(
        "pure_media",
        0.45 if identity else 0.25,
        identity,
        "filename" if identity else None,
        fields=fields,
    )
