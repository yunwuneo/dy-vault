import pytest

from app.collectors.identifiers import normalize_creator_nickname
from app.db.models import Creator
from app.importers.creator_matcher import (
    DIRECTORY_MISMATCH,
    CreatorIndex,
    detect_creator,
    match_creator,
    upload_root_to_strip,
)
from app.importers.models import SourceFile
from app.importers.parsers import _nfo, parse_json_record

SEC_UID = "MS4wLjABAAAAexample_A1-example"
WORK_ID = "7432112345678901234"


def detect(path, fields=None, **options):
    return detect_creator([{"rel_path": path, "role": "video_primary"}], fields or {}, **options)


def creator(creator_id, nickname, *, sec_uid=None, state="active", merged_into=None):
    return Creator(
        id=creator_id,
        nickname=nickname,
        normalized_nickname=normalize_creator_nickname(nickname),
        sec_uid=sec_uid,
        state=state,
        merged_into_creator_id=merged_into,
    )


def test_creator_directories_are_relative_to_selected_subpath_and_primary_media():
    files = [
        {"rel_path": "backup/list.json", "role": None},
        {"rel_path": f"backup/Alice/2025/11/{WORK_ID}/video.mp4", "role": "video_primary"},
    ]
    assert detect_creator(files, {}, source_subpath="backup").name == "Alice"
    assert detect("backup/旅行/Bob/2024/images/001.jpg", source_subpath="backup/旅行").name == "Bob"


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        (["我的备份/Alice/1.mp4", "我的备份/Bob/2.mp4"], "我的备份"),
        (["export/Alice/1.mp4", "export/index.json"], "export"),
        (["export/Alice/1.mp4"], None),
        (["Alice/1.mp4", "Alice/2.mp4"], None),
        (["Alice/2024/1.mp4", "Alice/2025-11/2.mp4"], None),
        ([f"Alice/{WORK_ID}/video.mp4", "Alice/local_bed0bed0bed0bed0/video.mp4"], None),
        (["Alice/images/001.png", "Alice/meta/info.json"], None),
        (["Alice/1.mp4", "Bob/2.mp4"], None),
        (["export/Alice/1.mp4", "export/Bob/2.mp4", "loose.mp4"], None),
        ([], None),
    ],
)
def test_upload_wrapper_heuristic(paths, expected):
    assert upload_root_to_strip(iter(paths)) == expected


def test_wrapper_overrides():
    path = "我的备份/Alice/1.mp4"
    assert detect(path, strip_root=upload_root_to_strip([path], True)).name == "Alice"
    assert detect(path, strip_root=upload_root_to_strip([path], False)).name == "我的备份"
    assert detect("loose.mp4", strip_root="").source == "unassigned"


@pytest.mark.parametrize(
    ("segment", "name", "sec_uid"),
    [
        (f"post_山风_{SEC_UID}_posts", "山风", SEC_UID),
        (f"抖音-山风【{SEC_UID}】_全部作品", "山风", SEC_UID),
        (f"user_Alice (MS4wLjAB{'X' * 18})", "Alice", f"MS4wLjAB{'X' * 18}"),
        ("uid:12345-小河（123456789）_backup", "小河", None),
        ("发布作品_12345678_post", "12345678", None),
        ("1234567890", "1234567890", None),
        ("[douyin] Cafe\u0301\u202e 频道_归档", "Café 频道", None),
        ("DYMOND", "DYMOND", None),
    ],
)
def test_clean_downloader_directories(segment, name, sec_uid):
    detected = detect(f"{segment}/video.mp4")
    assert (detected.name, detected.sec_uid) == (name, sec_uid)


@pytest.mark.parametrize(
    "path",
    [
        "video.mp4",
        "Videos/video.mp4",
        f"2025-11/{WORK_ID}/video.mp4",
        f"{WORK_ID}/video.mp4",
        f"unknown/{WORK_ID}/video.mp4",
        "local_bed0bed0bed0bed0/video.mp4",
        "[]/video.mp4",
    ],
)
def test_structural_paths_are_unassigned(path):
    assert detect(path).key == "unassigned"


def test_five_detection_priorities_and_sidecar_mismatch():
    path = f"post_Alice_{SEC_UID}_post/video.mp4"
    sidecar = detect(path, {"author_sec_uid": "different-uid", "author_nickname": "Bob"})
    assert (sidecar.source, sidecar.sec_uid, sidecar.name) == (
        "sidecar_sec_uid",
        "different-uid",
        "Bob",
    )
    assert detect(path, {"author_sec_uid": "different-uid"}).name == "Alice"
    nickname = detect(path, {"author_sec_uid": "self", "author_nickname": "Bob"})
    assert (nickname.source, nickname.key, nickname.warning) == (
        "sidecar_nickname",
        "name:bob",
        DIRECTORY_MISMATCH,
    )
    assert detect(path, {"author_nickname": "ＡＬＩＣＥ"}).warning is None
    assert detect(path).source == "dir_sec_uid"
    assert detect("Alice/video.mp4").source == "dir_name"
    assert detect("video.mp4").source == "unassigned"


@pytest.mark.parametrize(
    "metadata",
    [
        {"sec_user_id": SEC_UID},
        {"author": {"sec_uid": "../invalid", "sec_user_id": SEC_UID}},
        {"uploader_url": f"https://www.douyin.com/user/{SEC_UID}"},
        {"channel_url": f"https://www.douyin.com/user/{SEC_UID}"},
        {"channel_id": SEC_UID},
    ],
)
def test_creator_sidecars_extract_sec_uid_offline(metadata):
    file = SourceFile("video.info.json", 1, 1, 1, 1)
    assert (
        parse_json_record({"title": "Clip", **metadata}, file).fields["author_sec_uid"] == SEC_UID
    )
    assert (
        parse_json_record(
            {"title": "Clip", "author_sec_uid": "self", "channel_id": "external-channel"}, file
        ).fields.get("author_sec_uid")
        is None
    )


@pytest.mark.parametrize("id_type", ["sec_uid", "douyin_sec_uid"])
def test_creator_nfo_uniqueid(id_type):
    assert (
        _nfo(f'<movie><uniqueid type="{id_type}">{SEC_UID}</uniqueid></movie>').fields[
            "author_sec_uid"
        ]
        == SEC_UID
    )


def test_matching_uses_uid_and_active_state_before_guessing_nickname():
    index = CreatorIndex(
        [
            creator(1, "Alice", sec_uid=SEC_UID),
            creator(2, "ALICE", sec_uid="another-uid"),
            creator(3, "Bob", state="unsubscribed"),
            creator(4, "ＢＯＢ", sec_uid="bob-online"),
            creator(5, "Old", state="merged", merged_into=1),
            creator(6, "Carol", state="unsubscribed"),
        ]
    )
    names = {}

    def match(name, uid=None, *, override=None, strategy="auto_dir", default_name=None):
        return match_creator(
            index,
            strategy=strategy,
            override=override or {},
            default_creator_id=None,
            default_creator_name=default_name,
            detected_sec_uid=uid,
            detected_name=name,
            display_names=names,
        )

    assert match("Alice").reason == "AMBIGUOUS_CREATOR_NICKNAME"
    assert match("Mismatch", SEC_UID).creator_id == 1
    assert match("Alice", "unverified-uid").action == "create_local"
    assert match("BOB").creator_id == 4
    assert match("Carol").warnings == ("TARGET_CREATOR_UNSUBSCRIBED",)
    assert match("Bob", strategy="single_creator", default_name="bob").creator_id == 3
    assert match("Bob", override={"creator_id": 5}).warnings == ("CREATOR_REDIRECTED_AFTER_MERGE",)
    assert match("Bob", override={"creator_id": 99}).warnings == ("TARGET_CREATOR_UNAVAILABLE",)
    assert match("Bob", override={"unassigned": True}).action == "unassigned"
    assert match("New Name").name == match("ＮＥＷ　ＮＡＭＥ").name == "New Name"
