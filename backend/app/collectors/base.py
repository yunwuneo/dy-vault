from __future__ import annotations

from dataclasses import dataclass, field, fields
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from app.repositories.works_repo import AssetCandidate

MEDIA_REFERER = "https://www.douyin.com/"
_MEDIA_HEADER_NAMES = {"referer": "Referer", "user-agent": "User-Agent"}


@dataclass(frozen=True)
class AccountCredentials:
    cookie_header: str = field(repr=False)
    cookies: dict[str, str] = field(repr=False)
    user_agent: str | None = None
    sec_uid: str | None = field(default=None, repr=False)
    uid: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class SessionHealth:
    valid: bool
    sec_uid: str | None = None
    uid: str | None = None
    nickname: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class MediaCandidate:
    role: str
    sort_order: int
    url_list: list[str] = field(repr=False)
    required_headers: dict[str, str]
    width: int | None = None
    height: int | None = None
    duration_ms: int | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    bitrate: int | None = None
    fps: float | None = None
    gear_name: str | None = None
    is_h265: bool = False

    def __post_init__(self) -> None:
        if any(name.lower() not in _MEDIA_HEADER_NAMES for name in self.required_headers):
            raise ValueError("Media candidate headers must be Referer or User-Agent")

    def to_asset_candidate(self) -> AssetCandidate:
        from app.repositories.works_repo import AssetCandidate

        return AssetCandidate(
            role=self.role,
            sort_order=self.sort_order,
            urls=tuple(self.url_list),
            headers={
                _MEDIA_HEADER_NAMES[name.lower()]: value
                for name, value in self.required_headers.items()
                if name.lower() in _MEDIA_HEADER_NAMES
            },
            gear_name=self.gear_name,
            status="pending" if self.url_list else "unavailable",
        )


@dataclass(frozen=True)
class CollectedWork:
    aweme_id: str
    work_type: str
    availability: str
    is_stub: bool
    raw_payload: dict[str, Any] = field(repr=False)
    desc_text: str = ""
    hashtags: list[str] = field(default_factory=list)
    author_sec_uid: str | None = None
    author_uid: str | None = None
    author_unique_id: str | None = None
    author_nickname: str = ""
    author_signature: str | None = None
    music_id: str | None = None
    music_title: str | None = None
    music_author: str | None = None
    ip_label: str | None = None
    duration_ms: int | None = None
    image_count: int = 0
    live_photo_count: int = 0
    primary_width: int | None = None
    primary_height: int | None = None
    primary_codec: str | None = None
    is_h265: bool = False
    primary_bitrate: int | None = None
    primary_fps: float | None = None
    digg_count: int | None = None
    comment_count: int | None = None
    collect_count: int | None = None
    share_count: int | None = None
    published_at: str | None = None
    published_at_unix: int | None = None
    share_url: str | None = None
    upstream_reason: str | None = None
    media_candidates: list[MediaCandidate] = field(default_factory=list)
    is_ignored: bool = False
    is_top: bool = False
    user_digged: bool | None = None
    user_collected: bool | None = None
    aweme_type: int | None = None

    def as_upsert_kwargs(self, include_video_audio_track: bool = False) -> dict[str, Any]:
        """Build keyword arguments for the M1 WorksRepository.upsert_work method."""
        excluded = {
            "aweme_id",
            "work_type",
            "availability",
            "is_stub",
            "raw_payload",
            "upstream_reason",
            "media_candidates",
            "is_ignored",
            "is_top",
            "user_digged",
            "user_collected",
            "aweme_type",
        }
        return {
            "aweme_id": self.aweme_id,
            "payload": self.raw_payload,
            "work_type": self.work_type,
            "availability": self.availability,
            "upstream_reason": self.upstream_reason,
            "metadata": {
                item.name: getattr(self, item.name)
                for item in fields(self)
                if item.name not in excluded
            },
            "assets": [
                item.to_asset_candidate()
                for item in self.media_candidates
                if include_video_audio_track
                or self.work_type != "video"
                or item.role != "audio_bgm"
            ],
        }


@dataclass(frozen=True)
class CollectedCollection:
    remote_id: str
    name: str
    description: str | None
    reported_item_count: int | None
    raw_meta: dict[str, Any] = field(repr=False)


@dataclass(frozen=True)
class CollectedCreatorProfile:
    sec_uid: str
    uid: str | None = None
    unique_id: str | None = None
    short_id: str | None = None
    nickname: str = ""
    signature: str | None = None
    avatar_urls: list[str] = field(default_factory=list, repr=False)
    aweme_count: int | None = None
    follower_count: int | None = None
    following_count: int | None = None
    is_private: bool = False
    is_banned: bool = False
    raw_meta: dict[str, Any] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class PageResult[T]:
    items: list[T]
    next_cursor: str | None
    has_more: bool
    raw_page_meta: dict[str, Any]


class CollectorAdapter(Protocol):
    name: str

    async def check_session(self, credentials: AccountCredentials) -> SessionHealth: ...

    async def fetch_likes_page(
        self, credentials: AccountCredentials, cursor: str | None = None, count: int = 18
    ) -> PageResult[CollectedWork]: ...

    async def fetch_bookmarks_page(
        self, credentials: AccountCredentials, cursor: str | None = None, count: int = 18
    ) -> PageResult[CollectedWork]: ...

    async def fetch_collections_page(
        self, credentials: AccountCredentials, cursor: str | None = None, count: int = 20
    ) -> PageResult[CollectedCollection]: ...

    async def fetch_collection_items_page(
        self,
        credentials: AccountCredentials,
        collection_remote_id: str,
        cursor: str | None = None,
        count: int = 18,
    ) -> PageResult[CollectedWork]: ...

    async def fetch_work_detail(
        self, credentials: AccountCredentials, aweme_id: str
    ) -> CollectedWork: ...

    async def set_work_like(
        self, credentials: AccountCredentials, aweme_id: str, *, liked: bool
    ) -> None: ...

    async def set_work_bookmark(
        self,
        credentials: AccountCredentials,
        aweme_id: str,
        *,
        bookmarked: bool,
        aweme_type: int = 0,
    ) -> None: ...


    async def fetch_user_profile(
        self, credentials: AccountCredentials, sec_uid: str
    ) -> CollectedCreatorProfile: ...

    async def fetch_user_posts_page(
        self, credentials: AccountCredentials, sec_uid: str,
        cursor: str | None = None, count: int = 18,
    ) -> PageResult[CollectedWork]: ...

    async def fetch_user_following_page(
        self, credentials: AccountCredentials, cursor: str | None = None,
        count: int = 20, *, source_type: int = 4,
    ) -> PageResult[CollectedCreatorProfile]: ...
