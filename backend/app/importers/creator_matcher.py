"""Classify offline import paths and resolve creator targets without I/O."""

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import PurePosixPath
from unicodedata import category, normalize

from app.collectors.identifiers import (
    clean_creator_display_name,
    normalize_creator_nickname,
    validate_sec_uid,
)
from app.db.models import Creator
from app.importers.parsers import path_numeric_id
from app.storage.layout import is_local_work_id

PRIMARY_ROLES = {"video_primary", "image_slide", "audio_bgm"}
DIRECTORY_MISMATCH = "CREATOR_DIR_SIDECAR_MISMATCH"
STRIPPED_UPLOAD_ROOT = "STRIPPED_UPLOAD_ROOT_DIR"
MATCH_WARNINGS = {
    "CREATOR_REDIRECTED_AFTER_MERGE",
    "TARGET_CREATOR_UNAVAILABLE",
    "TARGET_CREATOR_UNSUBSCRIBED",
}
_ROLE_DIRS = {
    "video",
    "videos",
    "image",
    "images",
    "cover",
    "covers",
    "audio",
    "avatar",
    "avatars",
    "meta",
}
_TIME_BUCKET = re.compile(r"(?:19|20)[0-9]{2}(?:[-_.]?(?:0[1-9]|1[0-2])(?:[-_.]?[0-3][0-9])?)?")
_TAB_SUFFIX = re.compile(
    r"_(?:posts?|like|favorite|mix|videos?|发布作品|主页作品|全部作品|作品)$", re.IGNORECASE
)
_DIR_UID = (
    re.compile(
        r"(?:^|[\s_\-\[\]()（）【】{}])(MS4wLjABAAAA[A-Za-z0-9_-]{16,244})(?=$|[\s\[\]()（）【】{}])"
    ),
    re.compile(
        r"(?:^|[\s\[\]()（）【】{}])(MS4wLjAB[A-Za-z0-9_-]{16,248})(?=$|[\s\[\]()（）【】{}])"
    ),
)
_UID_LABEL = r"uid[:_-]?[0-9]{5,20}"
_OPEN = r"[\[（(【{]"
_CLOSE = r"[\]）)】}]"
_SEPARATORS = r"[_\s-]+"
_EDGE = " \t_-·|.,:;"
_PREFIX = re.compile(
    rf"^(?:{_OPEN}\s*)?(?:post|user|douyin|dy|抖音|发布作品|主页作品|用户作品|作品|{_UID_LABEL})"
    rf"(?:(?:\s*{_CLOSE}){_SEPARATORS}?|{_SEPARATORS}(?:{_CLOSE}{_SEPARATORS}?)?|(?={_OPEN}))",
    re.IGNORECASE,
)
_SUFFIX_WORDS = (
    rf"posts?|aweme|videos?|albums?|mix|douyin|dy|抖音|发布|作品|主页|主页作品|发布作品|"
    rf"全部作品|视频|合集|backup|archive|备份|归档|{_UID_LABEL}|[0-9]{{6,20}}"
)
_SUFFIX = re.compile(
    rf"(?:{_SEPARATORS}(?:{_OPEN}\s*)?|{_OPEN}\s*)(?:{_SUFFIX_WORDS})"
    rf"\s*(?:{_CLOSE})?$",
    re.IGNORECASE,
)
_EMPTY_BRACKETS = re.compile(r"\[\s*\]|\(\s*\)|（\s*）|【\s*】|\{\s*\}")


def _work_id(segment: str) -> bool:
    return path_numeric_id(segment) is not None or is_local_work_id(segment)


def _creator_dir(parts: tuple[str, ...]) -> str | None:
    if len(parts) < 2:
        return None
    segment = parts[0]
    if (
        segment.casefold() in _ROLE_DIRS
        or _work_id(segment)
        or _TIME_BUCKET.fullmatch(segment)
        or segment == "unknown"
        and len(parts) >= 3
        and _work_id(parts[1])
    ):
        return None
    return segment


def upload_root_to_strip(paths: Iterable[str], override: bool | None = None) -> str | None:
    if override is not None:
        return (
            "" if override and any(len(PurePosixPath(path).parts) > 1 for path in paths) else None
        )
    parts = [parts for path in paths if (parts := PurePosixPath(path).parts)]
    roots = {part[0] for part in parts}
    if len(roots) != 1 or any(len(part) == 1 for part in parts):
        return None
    candidates = {name for part in parts if (name := _creator_dir(part[1:]))}
    if len(candidates) >= 2 or candidates and any(len(part) == 2 for part in parts):
        return roots.pop()
    return None


def _directory_identity(segment: str | None) -> tuple[str | None, str | None]:
    if not segment:
        return None, None
    # Preserve the complete segment until after the UID has been extracted.
    name = normalize("NFC", "".join(c for c in segment if category(c) not in {"Cc", "Cf", "Cs"}))
    without_tab = _TAB_SUFFIX.sub("", name)
    sec_uid = None
    for pattern in _DIR_UID:
        if match := pattern.search(without_tab):
            sec_uid = validate_sec_uid(match[1], require_prefix=True)
            start, end = match.span(1)
            name = without_tab[:start] + without_tab[end:]
            break
    name = _PREFIX.sub("", name).strip(_EDGE)
    name = _EMPTY_BRACKETS.sub("", name).strip(_EDGE)
    for _ in range(2):
        match = _SUFFIX.search(name)
        if not match or not name[: match.start()].strip(_EDGE):
            break
        name = name[: match.start()].strip(_EDGE)
    name = _EMPTY_BRACKETS.sub("", name).strip(_EDGE)
    return sec_uid, clean_creator_display_name(name)


@dataclass(frozen=True)
class DetectedCreator:
    source: str = "unassigned"
    sec_uid: str | None = None
    name: str | None = None
    warning: str | None = None

    @property
    def key(self) -> str:
        if self.sec_uid:
            return f"sec_uid:{self.sec_uid}"
        if self.name:
            return f"name:{normalize_creator_nickname(self.name)}"
        return "unassigned"


def detect_creator(
    files: list[dict],
    fields: dict,
    *,
    source_subpath: str | None = None,
    # Empty string means explicitly strip the first folder of each path.
    strip_root: str | None = None,
) -> DetectedCreator:
    primary = next((file for file in files if file["role"] in PRIMARY_ROLES), files[0])
    path = PurePosixPath(primary["rel_path"])
    if source_subpath:
        path = path.relative_to(PurePosixPath(source_subpath))
    parts = path.parts
    if len(parts) > 1 and (strip_root == "" or strip_root == parts[0]):
        parts = parts[1:]
    dir_uid, dir_name = _directory_identity(_creator_dir(parts))
    nickname = clean_creator_display_name(fields.get("author_nickname") or "")
    if isinstance(sec_uid := fields.get("author_sec_uid"), str):
        try:
            sec_uid = validate_sec_uid(sec_uid)
        except ValueError:
            pass
        else:
            return DetectedCreator("sidecar_sec_uid", sec_uid, nickname or dir_name or sec_uid[:16])
    if nickname and (normalized := normalize_creator_nickname(nickname)):
        mismatch = dir_name and normalized != normalize_creator_nickname(dir_name)
        return DetectedCreator(
            "sidecar_nickname", name=nickname, warning=DIRECTORY_MISMATCH if mismatch else None
        )
    if dir_uid:
        return DetectedCreator("dir_sec_uid", dir_uid, dir_name or dir_uid[:16])
    if dir_name and normalize_creator_nickname(dir_name):
        return DetectedCreator("dir_name", name=dir_name)
    return DetectedCreator()


@dataclass(frozen=True)
class CreatorTarget:
    action: str
    group_key: str
    creator_id: int | None = None
    name: str | None = None
    reason: str | None = None
    warnings: tuple[str, ...] = ()


def _unassigned(reason: str = "CREATOR_UNASSIGNED", *warnings: str) -> CreatorTarget:
    return CreatorTarget("unassigned", "unassigned", reason=reason, warnings=warnings)


def _existing(creator: Creator, *warnings: str) -> CreatorTarget:
    if creator.state == "unsubscribed":
        warnings += ("TARGET_CREATOR_UNSUBSCRIBED",)
    return CreatorTarget("match_existing", f"id:{creator.id}", creator.id, warnings=warnings)


class CreatorIndex:
    def __init__(self, creators: Iterable[Creator]):
        self.by_id = {creator.id: creator for creator in creators}
        self.by_sec_uid = {}
        self.locals_by_name = {}
        self.by_name = defaultdict(list)
        for creator in self.by_id.values():
            if creator.state == "merged":
                continue
            if creator.sec_uid is None:
                self.locals_by_name[creator.normalized_nickname] = creator
            else:
                self.by_sec_uid[creator.sec_uid] = creator
            self.by_name[creator.normalized_nickname].append(creator)

    def follow(self, creator_id: int) -> Creator | None:
        seen = set()
        while creator_id not in seen and (creator := self.by_id.get(creator_id)):
            if creator.state != "merged":
                return creator
            seen.add(creator_id)
            creator_id = creator.merged_into_creator_id
        return None


def match_creator(
    index: CreatorIndex,
    *,
    strategy: str,
    override: dict,
    default_creator_id: int | None,
    default_creator_name: str | None,
    detected_sec_uid: str | None,
    detected_name: str | None,
    display_names: dict[str, str],
) -> CreatorTarget:
    def new_local(name: str) -> CreatorTarget:
        normalized = normalize_creator_nickname(name)
        if creator := index.locals_by_name.get(normalized):
            return _existing(creator)
        return CreatorTarget(
            "create_local", f"new:{normalized}", name=display_names.setdefault(normalized, name)
        )

    if override.get("unassigned"):
        return _unassigned()
    creator_id = override.get("creator_id")
    create_name = override.get("create_name")
    if not override and strategy == "single_creator":
        creator_id, create_name = default_creator_id, default_creator_name
    if creator_id is not None:
        creator = index.follow(creator_id)
        if creator is None:
            return _unassigned("CREATOR_UNASSIGNED", "TARGET_CREATOR_UNAVAILABLE")
        warnings = ("CREATOR_REDIRECTED_AFTER_MERGE",) if creator.id != creator_id else ()
        return _existing(creator, *warnings)
    if create_name:
        return new_local(create_name)
    if strategy == "single_creator":
        return _unassigned()
    if detected_sec_uid and (creator := index.by_sec_uid.get(detected_sec_uid)):
        return _existing(creator)
    if not detected_name:
        return _unassigned()
    # A known but unmatched UID cannot be inferred from an online nickname.
    if detected_sec_uid:
        return new_local(detected_name)
    candidates = index.by_name[normalize_creator_nickname(detected_name)]
    preferred = [creator for creator in candidates if creator.state == "active"] or candidates
    if len(preferred) == 1:
        return _existing(preferred[0])
    if preferred:
        return _unassigned("AMBIGUOUS_CREATOR_NICKNAME")
    return new_local(detected_name)
