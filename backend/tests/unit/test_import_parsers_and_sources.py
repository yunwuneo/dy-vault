import json
import os
import time
from types import SimpleNamespace

import pytest

from app.importers import grouper, planner, sources
from app.importers.models import Group, Metadata, SourceError, SourceFile
from app.importers.parsers import _nfo, _text_sidecar, parse_json_record
from app.importers.sniff import sniff_media
from app.storage.exporter import _without_absolute_paths


def test_text_sidecar_with_blank_lines_parses_in_linear_time():
    text = "\n" * 20_000 + "  标题：归档测试\n\n作品ID: 7123456789012345678\n作者: 示例"
    start = time.perf_counter()
    metadata = _text_sidecar(text)
    assert time.perf_counter() - start < 0.2
    assert metadata.aweme_id == "7123456789012345678"
    assert metadata.fields == {"desc_text": "归档测试", "author_nickname": "示例"}


@pytest.mark.parametrize("text", ["<movie>" * 17, "<movie>" + "<tag />" * 5000])
def test_nfo_rejects_limit_breaches_before_the_end_of_document(text):
    with pytest.raises(SourceError) as error:
        _nfo(text)
    assert error.value.code == "NFO_XML_LIMIT"


@pytest.mark.parametrize("declaration", ['<!DOCTYPE movie>', '<!DOCTYPE movie SYSTEM "remote.dtd">'])
def test_nfo_rejects_doctype_declarations(declaration):
    with pytest.raises(SourceError) as error:
        _nfo(declaration + "<movie />")
    assert error.value.code == "UNSAFE_NFO_XML"


def test_nfo_keeps_declaration_like_text_inside_plot():
    text = (
        '<movie xmlns="urn:nfo"><!-- <!DOCTYPE movie> -->'
        '<plot><![CDATA[Examples of <!DOCTYPE> and <!ENTITY>]]></plot>'
        '<uniqueid type="douyin">7123456789012345678</uniqueid></movie>'
    )
    assert _nfo(text).fields["desc_text"] == "Examples of <!DOCTYPE> and <!ENTITY>"
    assert _nfo(text).aweme_id == "7123456789012345678"


def test_flat_video_sidecar_expands_nested_metadata_and_description_hashtags():
    identity = "7123456789012345601"
    metadata = parse_json_record(
        {
            "aweme_id": identity,
            "desc": "示例说明 #备份，#归档 #备份 ##",
            "kind": "video",
            "create_time_iso": "2025-01-02T03:04:05Z",
            "duration_ms": 1250,
            "image_count": 0,
            "author": {
                "uid": "42",
                "sec_uid": "sample-sec-id",
                "unique_id": "sample-author",
                "nickname": "示例作者",
                "signature": "示例签名",
            },
            "music": {"id": 67, "title": "示例音乐", "author": "示例音乐人"},
            "statistics": {
                "digg_count": "27",
                "comment_count": 0,
                "collect_count": str(2**63 - 1),
                "share_count": 2,
            },
        },
        SourceFile(f"sample_{identity}.json", 0, 0, 0, 0),
    )

    assert (metadata.detected_format, metadata.aweme_id, metadata.work_type) == (
        "flat_json",
        identity,
        "video",
    )
    assert metadata.fields == {
        "desc_text": "示例说明 #备份，#归档 #备份 ##",
        "author_nickname": "示例作者",
        "author_uid": "42",
        "author_sec_uid": "sample-sec-id",
        "author_unique_id": "sample-author",
        "author_signature": "示例签名",
        "music_id": "67",
        "music_title": "示例音乐",
        "music_author": "示例音乐人",
        "published_at": "2025-01-02T03:04:05.000000Z",
        "published_at_unix": 1735787045,
        "duration_ms": 1250,
        "image_count": 0,
        "digg_count": 27,
        "comment_count": 0,
        "collect_count": 2**63 - 1,
        "share_count": 2,
        "hashtags": ["备份", "归档"],
    }


def test_flat_album_metadata_groups_numbered_images(tmp_path):
    identity = "7123456789012345602"
    album = tmp_path / f"示例图集_{identity}"
    album.mkdir()
    for name in ("img_02.jpg", "img_01.jpg"):
        (album / name).write_bytes(b"\xff\xd8\xff")
    (album / "metadata.json").write_text(
        json.dumps(
            {
                "aweme_id": identity,
                "desc": "图集说明 #备用话题",
                "kind": "album",
                "is_image_post": True,
                "image_count": 2,
                "hashtags": ["#图集", "##"],
                "publish_time": "2025-02-03T04:05:06Z",
                "author": {"nickname": "示例摄影师"},
                "music": {"title": "示例配乐", "author": "示例音乐人"},
                "statistics": {"like_count": "11", "collect_count": "1", "repost_count": "3"},
                "评论数量": "5",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    reader = sources.DirectorySourceReader(tmp_path)
    deadline = time.monotonic() + 10

    def canceled():
        return False

    scan = reader.scan(
        "",
        recursive=True,
        max_depth=4,
        max_entries=10,
        max_files=10,
        deadline=deadline,
        canceled=canceled,
    )
    (group,) = grouper.group_files(reader, scan, deadline=deadline, canceled=canceled)
    metadata = group.metadata
    assert not scan.warnings
    assert metadata.detected_format == "flat_json"
    assert metadata.aweme_id == identity
    assert metadata.work_type == "image_album"
    assert metadata.fields["desc_text"] == "图集说明 #备用话题"
    assert metadata.fields["author_nickname"] == "示例摄影师"
    assert metadata.fields["published_at"] == "2025-02-03T04:05:06.000000Z"
    assert metadata.fields["image_count"] == 2
    assert metadata.fields["music_title"] == "示例配乐"
    assert metadata.fields["music_author"] == "示例音乐人"
    assert metadata.fields["hashtags"] == ["图集"]
    assert [metadata.fields[f"{name}_count"] for name in ("digg", "comment", "collect", "share")] == [
        11,
        5,
        1,
        3,
    ]
    assert [(asset.source.path.name, asset.key) for asset in group.media] == [
        ("img_01.jpg", ("image_slide", 1)),
        ("img_02.jpg", ("image_slide", 2)),
    ]


def test_flat_metadata_ignores_malformed_values_and_uses_valid_aliases():
    metadata = parse_json_record(
        {
            "aweme_id": "7123456789012345603",
            "work_type": [],
            "kind": {},
            "is_image_post": True,
            "author": [],
            "music": {"id": [], "title": "示例配乐"},
            "duration_ms": 0,
            "image_count": -1,
            "digg_count": True,
            "点赞数量": "000000000000000000004",
            "statistics": {
                "comment_count": str(2**63),
                "collect_count": -1,
                "share_count": "2.5",
            },
        },
        SourceFile("metadata.json", 0, 0, 0, 0),
    )

    assert metadata.work_type == "image_album"
    assert metadata.fields == {"music_title": "示例配乐", "digg_count": 4}


@pytest.fixture
def sniff_sample(tmp_path):
    reader = sources.DirectorySourceReader(tmp_path)

    def sniff(suffix, header):
        path = tmp_path / ("sample" + suffix)
        path.write_bytes(header)
        info = path.stat()
        return sniff_media(
            reader, SourceFile(path.name, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
        )

    return sniff


@pytest.mark.parametrize(
    ("suffix", "header", "expected"),
    [
        (".mp4", b"\x00\x00\x00\x14ftypqt  \x00\x00\x00\x00qt  ", (".mov", "video/quicktime")),
        (".mov", b"\x00\x00\x00\x10ftypisom\x00\x00\x00\x00", (".mp4", "video/mp4")),
        (".jpg", b"RIFF\x08\x00\x00\x00WEBP", (".webp", "image/webp")),
        (".jpg", b"\x89PNG\r\n\x1a\n", (".png", "image/png")),
        (".webp", b"\xff\xd8\xff", (".jpeg", "image/jpeg")),
        (".mp4", b"\x00\x00\x00\x10ftypM4A \x00\x00\x00\x00", (".m4a", "audio/mp4")),
        (".mp3", b"\x00\x00\x00\x10ftypM4B \x00\x00\x00\x00", (".m4a", "audio/mp4")),
        (".m4a", b"\x00\x00\x00\x10ftypmp42\x00\x00\x00\x00", (".m4a", "audio/mp4")),
        (".m4a", b"\xff\xfb\x90\x64", (".mp3", "audio/mpeg")),
        (".bin", b"\xff\xd8\xff", None),
    ],
)
def test_sniff_media_infers_mime_within_whitelisted_suffixes(sniff_sample, suffix, header, expected):
    assert sniff_sample(suffix, header) == expected


@pytest.mark.parametrize(
    ("suffix", "header"),
    [
        (".jpg", b"\x00\x00\x00\x10ftypvvic\x00\x00\x00\x00"),
        (".jpg", b"plain text"),
        (".mp4", b"\x00\x00\x00\x10ftypvvic\x00\x00\x00\x00"),
        (".mp4", b"\x00\x00\x00\x10ftypqt  "),
        (".mp4", b"\xff\xd8\xff"),
        (".mp4", b"ID3"),
        (".m4a", b"\xff\xfb\x00\x00"),
        (".heif", b"\xff\xd8\xff"),
    ],
)
def test_sniff_media_rejects_invalid_or_unsupported_signatures(sniff_sample, suffix, header):
    with pytest.raises(SourceError) as error:
        sniff_sample(suffix, header)
    assert error.value.code == "UNSUPPORTED_MEDIA_FORMAT"


def test_redact_absolute_paths_preserves_relative_import_paths():
    paths = ["folder (1)/video.mp4", "[2025]/video.mp4", "author.name/video.mp4"]
    assert _without_absolute_paths(paths) == paths
    assert _without_absolute_paths(
        ["/home/demo/video.mp4", 'path="C:\\Users\\demo\\video.mp4"', "(/library/video.mp4"]
    ) == ["[REDACTED]", 'path="[REDACTED]"', "([REDACTED]"]


@pytest.mark.parametrize("code", ["IMPORT_CANCELED", "SCAN_TIMEOUT"])
def test_make_item_propagates_scan_control_signals(code, tmp_path, monkeypatch):
    def interrupt(*_args):
        raise SourceError(code, "Scan interrupted")

    monkeypatch.setattr(planner, "local_identity", interrupt)
    group = Group("sample", [], [], Metadata())
    with pytest.raises(SourceError) as error:
        planner.make_item(1, sources.SourceReader(tmp_path), group, 0, lambda: False)
    assert error.value.code == code


def test_browse_filters_non_directories_and_bounds_direct_counts(tmp_path, monkeypatch):
    child = tmp_path / "album"
    child.mkdir()
    for index in range(4):
        (child / f"media-{index}.png").touch()
    (tmp_path / "plain.txt").touch()
    (tmp_path / "link").symlink_to(child, target_is_directory=True)
    monkeypatch.setattr(sources, "_BROWSE_MAX_CHILDREN", 2)
    reader = sources.DirectorySourceReader(tmp_path)
    entries, direct_file_count = reader.browse("")
    assert entries == [
        {"name": "album", "subpath": "album", "direct_file_count": 2, "direct_subdir_count": 0}
    ]
    assert direct_file_count == 1
    monkeypatch.setattr(sources, "_BROWSE_MAX_ENTRIES", 0)
    assert reader.browse("") == ([], 0)


def test_browse_stops_counting_when_time_budget_expires(tmp_path, monkeypatch):
    child = tmp_path / "album"
    child.mkdir()
    for index in range(4):
        (child / f"media-{index}.png").touch()
    ticks = iter([0.0, 0.0, 0.0, sources._BROWSE_TIMEOUT_SECONDS])
    monkeypatch.setattr(sources, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    entries, _ = sources.DirectorySourceReader(tmp_path).browse("")
    assert entries[0]["direct_file_count"] == 1


def test_source_closes_descriptor_when_fdopen_fails(tmp_path, monkeypatch):
    (tmp_path / "sample.png").touch()
    descriptors = []

    def fail(fd, _mode):
        descriptors.append(fd)
        raise OSError("Cannot create file stream")

    monkeypatch.setattr(sources.os, "fdopen", fail)
    with pytest.raises(SourceError, match="changed since inspection"):
        with sources.SourceReader(tmp_path).open(SourceFile("sample.png", 0, 0, 0, 0)):
            pytest.fail("Expected fdopen to fail")
    (fd,) = descriptors
    with pytest.raises(OSError, match="Bad file descriptor"):
        os.fstat(fd)


def test_grouper_pairs_prefixed_live_photo_videos_with_album_slides(tmp_path):
    from app.importers.grouper import group_files

    album = tmp_path / "CreatorA" / "作品" / "Sample_7655480023973260992"
    album.mkdir(parents=True)
    jpg = b"\xff\xd8\xff\xe0" + b"\x00" * 16
    mp4 = b"\x00\x00\x00\x10ftypisom\x00\x00\x00\x00"
    (album / "metadata.json").write_text(
        json.dumps({"aweme_id": "7655480023973260992", "desc": "Sample", "kind": "album"}),
        encoding="utf-8",
    )
    for idx in (1, 2, 7, 10):
        (album / f"img_{idx:02d}.jpg").write_bytes(jpg)
    for idx in (7, 10):
        (album / f"live_{idx:02d}.mp4").write_bytes(mp4)

    reader = sources.DirectorySourceReader(tmp_path)
    scan = reader.scan(
        "",
        recursive=True,
        max_depth=16,
        max_entries=100,
        max_files=100,
        deadline=time.monotonic() + 30,
        canceled=lambda: False,
    )
    (group,) = group_files(reader, scan, deadline=time.monotonic() + 30, canceled=lambda: False)
    assert group.error_code is None
    assert group.metadata.work_type == "live_album"
    assert group.metadata.fields["image_count"] == 4
    assert group.metadata.fields["live_photo_count"] == 2
    assert [(asset.role, asset.order, asset.source.path.name) for asset in group.media] == [
        ("image_slide", 1, "img_01.jpg"),
        ("image_slide", 2, "img_02.jpg"),
        ("image_slide", 3, "img_07.jpg"),
        ("image_slide", 4, "img_10.jpg"),
        ("live_photo_video", 3, "live_07.mp4"),
        ("live_photo_video", 4, "live_10.mp4"),
    ]
