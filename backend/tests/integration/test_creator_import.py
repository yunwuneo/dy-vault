import json
import shutil
from pathlib import PurePosixPath

import pytest
from test_creators import CREATORS, CreatorCollector, create
from test_local_import import IMPORTS, ORIGIN, client_for, commit_batch, make_video, png, wait_for

from app.collectors.registry import CollectorRegistry
from app.config import Settings
from app.main import create_app
from app.storage.exporter import read_work_meta_json

WORKS = "/api/v1/works"
ACCOUNTS = "/api/v1/accounts"
WORK_ID = "7432112345678901234"
OFFLINE_UID = "MS4wLjABAAAAoffline_creator001"


async def payload(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


async def new_account(client, label):
    return (
        await payload(
            await client.post(
                ACCOUNTS,
                headers=ORIGIN,
                json={"label": label, "adapter_name": "fixture"},
            ),
            201,
        )
    )["id"]


@pytest.fixture
async def import_vault(tmp_path):
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    adapter = CreatorCollector()
    collectors = CollectorRegistry()
    collectors.register("fixture", lambda **_: adapter)
    (tmp_path / "library").mkdir(exist_ok=True)
    app = create_app(
        Settings(
            data_dir=tmp_path / "data",
            library_dir=tmp_path / "library",
            scheduler_enabled=False,
            import_dir=incoming,
        ),
        collectors=collectors,
    )
    async with client_for(app) as client:
        account_id = await new_account(client, "Import fixture")
        await payload(
            await client.put(
                f"{ACCOUNTS}/{account_id}/credentials",
                headers=ORIGIN,
                json={"raw": "sessionid=fixture; ttwid=fixture"},
            )
        )
        yield app, client, adapter, account_id, incoming


async def preview_items(client, batch, **query):
    return (await payload(await client.get(f"{batch}/items", params=query)))["items"]


async def groups(client, batch, **query):
    return (await payload(await client.get(f"{batch}/creator-groups", params=query)))["items"]


async def upload_files(client, batch_id, files):
    parts = []
    for path, contents in files.items():
        parts.extend(
            [
                ("files", (PurePosixPath(path).name, contents)),
                ("relative_paths", (None, path)),
            ]
        )
    uploaded = await payload(
        await client.post(
            f"{IMPORTS}/uploads/{batch_id}/files",
            headers=ORIGIN,
            files=parts,
        )
    )
    assert uploaded["accepted_count"] == len(files)


async def creator_works(client, creator_id, **query):
    return (await payload(await client.get(WORKS, params={"creator_id": creator_id, **query})))[
        "items"
    ]


async def test_directory_import_remap_and_bind_preserve_the_archive(import_vault):
    app, client, adapter, account, incoming = import_vault
    alice_id = (await create(client, account, local_nickname="ＡＬＩＣＥ"))["id"]
    for index, relative in enumerate(
        (
            "Alice/2025/work/photo.png",
            "Bob/photo.png",
            "Carol/photo.png",
            "loose.png",
        )
    ):
        image = incoming / "backup" / relative
        image.parent.mkdir(parents=True, exist_ok=True)
        image.write_bytes(png(bytes([index, 20, 40])))

    accepted = await payload(
        await client.post(
            f"{IMPORTS}/scans",
            headers=ORIGIN,
            json={"subpath": "backup", "target_mode": "creator", "target_account_id": account},
        ),
        202,
    )
    batch_id = accepted["id"]
    batch = f"{IMPORTS}/batches/{batch_id}"
    preview = await wait_for(client, batch_id, "preview_ready")
    assert preview["target_account_label"] == "Import fixture"
    assert preview["creator_strategy"] == "auto_dir"
    assert preview["items_unassigned_creator"] == 1
    assert preview["creator_groups_count"] == 4
    assert preview["items_selected"] == 3
    grouping = await groups(client, batch)
    assert [group["creator_group_key"] for group in grouping] == [
        "unassigned",
        "new:bob",
        "new:carol",
        f"id:{alice_id}",
    ]
    assert (await groups(client, batch, page=2, page_size=1))[0] == grouping[1]
    assert grouping[-1]["target_creator_nickname"] == "ＡＬＩＣＥ"
    assert grouping[-1]["target_creator_state"] == "active"
    assert grouping[-1]["target_creator_is_local"] is True
    assert grouping[-1]["items_selected_importable"] == 1

    (loose,) = await preview_items(
        client, batch, creator_group_key="unassigned", creator_action="unassigned"
    )
    assert loose["match_reason"] == "CREATOR_UNASSIGNED"
    assert loose["selected"] is False
    assert (
        await client.patch(
            f"{batch}/items/{loose['id']}",
            headers=ORIGIN,
            json={"selected": True},
        )
    ).json()["error"]["code"] == "IMPORT_ITEM_NOT_SELECTABLE"
    selected = await payload(
        await client.post(
            f"{batch}/items/bulk-select",
            headers=ORIGIN,
            json={"action": "select_all", "creator_group_key": "unassigned"},
        )
    )
    assert selected["items_selected"] == 3

    remapped = await payload(
        await client.post(
            f"{batch}/creator-groups/remap",
            headers=ORIGIN,
            json={"source_group_key": "unassigned", "create_name": "ＢＯＢ", "auto_select": True},
        )
    )
    assert remapped["items_unassigned_creator"] == 0
    assert remapped["items_selected"] == 4
    assert (await groups(client, batch))[0]["items_total"] == 2
    assert (
        len(
            await preview_items(
                client, batch, creator_group_key="new:bob", creator_action="create_local"
            )
        )
        == 2
    )
    assert (await preview_items(client, batch, edited_only=True))[0]["id"] == loose["id"]

    complete = await commit_batch(client, batch_id)
    assert complete["items_imported"] == 4
    summary = {creator["nickname"]: creator for creator in complete["committed_creators"]}
    bob = summary["Bob"]
    carol = summary["Carol"]
    assert bob == {
        "id": bob["id"],
        "nickname": "Bob",
        "kind": "local",
        "state": "active",
        "is_local": True,
        "works_attached": 2,
    }
    assert summary["ＡＬＩＣＥ"]["id"] == alice_id
    assert {
        entry["id"]
        for entry in (
            await payload(
                await client.get(
                    CREATORS,
                    params={"account_id": account},
                )
            )
        )["items"]
    } == {alice_id, bob["id"], carol["id"]}
    bob_works = await creator_works(client, bob["id"], account_id=account, source="creator")
    assert len(bob_works) == 2
    assert all(work["author_nickname"] == "Bob" for work in bob_works)
    bob_work = bob_works[0]
    layout = app.state.library_layout
    work_dir = layout.work_dir(
        layout.compute_work_rel_dir(bob_work["aweme_id"], None), aweme_id=bob_work["aweme_id"]
    )
    provenance = json.loads((work_dir / "import_source.json").read_text())
    assert provenance["schema_version"] == 1
    assert provenance["creator_target"]["account_id"] == account
    assert provenance["creator_target"]["creator_strategy"] == "auto_dir"
    assert {
        entry["id"]
        for entry in (
            await payload(
                await client.get(
                    WORKS,
                    params={"source": "local_import"},
                )
            )
        )["items"]
    } >= {entry["id"] for entry in bob_works}
    assert adapter.profile_calls == []

    bind_body = {"input_text": "https://www.douyin.com/user/example-creator", "sync_enabled": False}
    bound = await payload(
        await client.post(f"{CREATORS}/{bob['id']}/bind", headers=ORIGIN, json=bind_body)
    )
    assert bound["action"] == "bound"
    assert bound["creator"]["id"] == bob["id"]
    assert bound["creator"]["kind"] == "online"
    assert {work["author_sec_uid"] for work in await creator_works(client, bob["id"])} == {
        bound["creator"]["sec_uid"]
    }
    assert (
        await payload(
            await client.post(
                f"{CREATORS}/{carol['id']}/bind",
                headers=ORIGIN,
                json=bind_body,
            ),
            409,
        )
    )["error"]["code"] == "CONFLICT_CREATOR_DUPLICATE"
    merged = await payload(
        await client.post(
            f"{CREATORS}/{carol['id']}/bind",
            headers=ORIGIN,
            json={**bind_body, "merge_if_exists": True},
        )
    )
    assert merged["action"] == "merged"
    assert merged["moved_works"] == 1
    assert merged["creator"]["id"] == bob["id"]
    assert await creator_works(client, carol["id"]) == []
    assert len(await creator_works(client, bob["id"])) == 3
    after_merge = {
        entry["id"]: entry
        for entry in (await payload(await client.get(batch)))["committed_creators"]
    }
    assert set(after_merge) == {alice_id, bob["id"]}
    assert after_merge[bob["id"]]["works_attached"] == 3
    detail = await payload(await client.get(f"{WORKS}/{bob_work['id']}"))
    assert detail["creators"][0]["has_local_source"] is True
    assert detail["creators"][0]["has_remote_source"] is False


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="Requires ffmpeg")
@pytest.mark.parametrize(
    "options",
    [
        {"attach_creator_on_duplicate": True},
        {"attach_relation_on_duplicate": True},
        {"attach_relation_on_duplicate": True, "attach_creator_on_duplicate": False},
    ],
)
async def test_wrapped_upload_commits_primary_before_attaching_cross_directory_duplicate(
    import_vault, tmp_path, options
):
    _, client, adapter, account, _ = import_vault
    alice = await create(
        client,
        account,
        input_text="https://www.douyin.com/user/example-creator",
        sync_enabled=False,
    )
    adapter.profile_calls.clear()
    video = tmp_path / "clip.mp4"
    make_video(video, "red")
    clip = video.read_bytes()
    upload = await payload(
        await client.post(
            f"{IMPORTS}/uploads",
            headers=ORIGIN,
            json={"target_mode": "creator", "target_account_id": account},
        ),
        201,
    )
    batch_id = upload["id"]
    batch = f"{IMPORTS}/batches/{batch_id}"
    await upload_files(
        client,
        batch_id,
        {
            f"export/Alice/{WORK_ID}.mp4": clip,
            f"export/Alice/{WORK_ID}.json": json.dumps(
                {
                    "aweme_id": WORK_ID,
                    "title": "Coauthored clip",
                    "author_nickname": "Original author",
                    "author_sec_uid": alice["sec_uid"],
                }
            ).encode(),
            f"export/post_Bob_{OFFLINE_UID}_posts/{WORK_ID}.mp4": clip,
        },
    )
    await payload(await client.post(f"{IMPORTS}/uploads/{batch_id}/scan", headers=ORIGIN), 202)
    preview = await wait_for(client, batch_id, "preview_ready")
    assert preview["warnings"] == ["STRIPPED_UPLOAD_ROOT_DIR"]
    assert preview["items_selected"] == preview["items_duplicate"] == 1
    grouping = await groups(client, batch)
    assert grouping[0]["detected_sec_uids"] == [OFFLINE_UID]
    assert grouping[0]["items_attachable_duplicate"] == 1
    (duplicate,) = await preview_items(client, batch, creator_action="create_local")
    assert duplicate["match_reason"] == "DUPLICATE_IN_BATCH"
    assert duplicate["diff"]["will_attach_creator"]
    assert duplicate["diff"]["will_write_import_source"] is False
    selection = await payload(
        await client.post(
            f"{batch}/items/bulk-select",
            headers=ORIGIN,
            json={"creator_group_key": "new:bob", "action": "select_all"},
        )
    )
    assert selection["items_selected"] == 2
    (duplicates,) = await groups(client, batch, page_size=1)
    assert duplicates["items_selected"] == 1 and duplicates["items_selected_importable"] == 0

    result = await commit_batch(client, batch_id, **options)
    assert (result["items_imported"], result["items_skipped"], result["items_failed"]) == (1, 1, 0)
    first, second = await preview_items(client, batch)
    assert first["committed_work_id"] == second["committed_work_id"]
    assert second["commit_status"] == "skipped"
    assert adapter.profile_calls == []
    (alice_work,) = await creator_works(client, alice["id"])
    assert alice_work["author_nickname"] == "Original author"
    assert alice_work["has_import_source"] is True
    summary = {entry["nickname"]: entry for entry in result["committed_creators"]}
    assert summary[alice["nickname"]]["works_attached"] == 1
    if options.get("attach_creator_on_duplicate") is False:
        assert set(summary) == {alice["nickname"]}
    else:
        bob = await payload(await client.get(f"{CREATORS}/{summary['Bob']['id']}"))
        assert bob["sec_uid"] is None
        assert bob["sync_enabled"] is False
        assert bob["origin"] == "local_import"
        assert summary["Bob"]["works_attached"] == 1
        assert await creator_works(client, bob["id"]) == [alice_work]


async def test_import_keeps_different_authors_when_attaching_to_an_online_creator(import_vault):
    _, client, _, account, _ = import_vault
    target = await create(client, account, input_text="https://www.douyin.com/user/example-creator")
    target_options = {
        "target_mode": "creator", "target_account_id": account,
        "creator_strategy": "single_creator", "default_creator_id": target["id"],
    }

    async def archive(identity, media, target_config, nickname=None, *, duplicate=False):
        upload = await payload(await client.post(
            f"{IMPORTS}/uploads", headers=ORIGIN, json=target_config,
        ), 201)
        batch_id = upload["id"]
        files = {f"{identity}.png": media}
        if nickname:
            files[f"{identity}.json"] = json.dumps(
                {"aweme_id": identity, "author_nickname": nickname},
            ).encode()
        await upload_files(client, batch_id, files)
        await payload(await client.post(f"{IMPORTS}/uploads/{batch_id}/scan", headers=ORIGIN), 202)
        await wait_for(client, batch_id, "preview_ready")
        if duplicate:
            batch = f"{IMPORTS}/batches/{batch_id}"
            (item,) = await preview_items(client, batch)
            assert item["match_status"] == "duplicate_skip"
            await payload(await client.patch(
                f"{batch}/items/{item['id']}", headers=ORIGIN, json={"selected": True},
            ))
        return await commit_batch(client, batch_id, **({"attach_creator_on_duplicate": True} if duplicate else {}))

    second_id = "7432112345678901235"
    media = png(b"\x20\x20\x40")
    assert (await archive(WORK_ID, png(b"\x10\x20\x40"), target_options, "Sidecar author"))["items_imported"] == 1
    assert (await archive(second_id, media, {}, "Existing author"))["items_imported"] == 1
    assert (await archive(second_id, media, target_options, duplicate=True))["items_skipped"] == 1

    works = await creator_works(client, target["id"])
    assert {work["author_nickname"]: work["author_sec_uid"] for work in works} == {
        "Sidecar author": None, "Existing author": None,
    }


async def test_import_reactivation_refreshes_prior_work_metadata(import_vault):
    app, client, _, account, incoming = import_vault
    target = await create(client, account, local_nickname="Archived creator")
    (incoming / "first").mkdir()
    (incoming / "first" / "photo.png").write_bytes(png(b"\x00\x20\x40"))
    (incoming / "second").mkdir()
    (incoming / "second" / "photo.png").write_bytes(png(b"\x10\x20\x40"))

    async def import_photo(subpath):
        started = await payload(await client.post(f"{IMPORTS}/scans", headers=ORIGIN, json={
            "subpath": subpath, "target_mode": "creator", "target_account_id": account,
            "creator_strategy": "single_creator", "default_creator_id": target["id"],
        }), 202)
        await wait_for(client, started["id"], "preview_ready")
        assert (await commit_batch(client, started["id"]))["items_imported"] == 1

    await import_photo("first")
    (work,) = await creator_works(client, target["id"])
    storage = await app.state.works.get_work(work["id"])
    directory = app.state.library_layout.work_dir(storage.storage_rel_dir, aweme_id=storage.aweme_id)

    def creator_state():
        (creator,) = (
            row["creator"] for row in read_work_meta_json(directory)["relations"] if "creator" in row
        )
        return creator["creator_state"]

    await payload(await client.delete(f"{CREATORS}/{target['id']}", headers=ORIGIN))
    await app.state.creators._meta_queue.join()
    assert creator_state() == "unsubscribed"

    await import_photo("second")
    await app.state.creators._meta_queue.join()
    assert creator_state() == "active"


async def test_import_updated_events_use_http_boolean_and_summary_fields(import_vault):
    app, client, _, account, _ = import_vault
    bus = app.state.event_bus
    subscription = bus.subscribe()
    try:
        upload = await payload(await client.post(
            f"{IMPORTS}/uploads", headers=ORIGIN, json={
                "target_mode": "creator", "target_account_id": account, "strip_upload_root": True,
            },
        ), 201)
        await payload(await client.post(f"{IMPORTS}/batches/{upload['id']}/cancel", headers=ORIGIN))
        events = [subscription.queue.get_nowait() for _ in range(subscription.queue.qsize())]
    finally:
        bus.unsubscribe(subscription)
    created, canceled = [event.data for event in events if event.name == "import.updated"]
    assert created["strip_upload_root"] is canceled["strip_upload_root"] is True
    assert canceled["status"] == "canceled"
    assert canceled["target_account_label"] is None
    assert canceled["items_unassigned_creator"] == canceled["creator_groups_count"] == 0
    assert canceled["committed_creators"] == []


async def test_upload_scan_config_and_preview_replan(import_vault):
    _, client, _, account, _ = import_vault
    existing = await create(client, account, local_nickname="Assigned")
    upload = await payload(await client.post(f"{IMPORTS}/uploads", headers=ORIGIN), 201)
    batch_id = upload["id"]
    batch = f"{IMPORTS}/batches/{batch_id}"
    assert upload["target_mode"] == "library"
    assert upload["committed_creators"] == []
    await upload_files(client, batch_id, {"backup/Only creator/photo.png": png(b"\x00\x20\x40")})
    await payload(
        await client.post(
            f"{IMPORTS}/uploads/{batch_id}/scan",
            headers=ORIGIN,
            json={
                "target_mode": "creator",
                "target_account_id": account,
                "strip_upload_root": False,
            },
        ),
        202,
    )
    preview = await wait_for(client, batch_id, "preview_ready")
    assert preview["strip_upload_root"] is False
    (item,) = await preview_items(client, batch)
    assert item["creator_group_key"] == "new:backup"

    async def config(**changes):
        return await payload(
            await client.patch(f"{batch}/creator-config", headers=ORIGIN, json=changes)
        )

    item_url = f"{batch}/items/{item['id']}"
    assert (await config(strip_upload_root=True))["warnings"] == ["STRIPPED_UPLOAD_ROOT_DIR"]
    assert (await preview_items(client, batch))[0]["creator_group_key"] == "new:only creator"
    assert (await config(strip_upload_root=None))["warnings"] == []
    assert (await preview_items(client, batch))[0]["creator_group_key"] == "new:backup"
    single = await config(
        creator_strategy="single_creator", default_creator_name="ＡＳＳＩＧＮＥＤ"
    )
    assert single["default_creator_name"] == "ＡＳＳＩＧＮＥＤ"
    assert (await preview_items(client, batch))[0]["target_creator_id"] == existing["id"]
    await payload(
        await client.patch(
            f"{batch}/creator-config",
            headers=ORIGIN,
            json={"default_creator_id": 9999},
        ),
        404,
    )
    assert (await preview_items(client, batch))[0]["target_creator_id"] == existing["id"]
    changed = await payload(
        await client.patch(
            item_url,
            headers=ORIGIN,
            json={"creator_override": {"unassigned": True}},
        )
    )
    assert changed["has_creator_override"] and not changed["selected"]
    redirected = await payload(
        await client.post(
            f"{batch}/creator-groups/remap",
            headers=ORIGIN,
            json={
                "item_ids": [item["id"]],
                "target_creator_id": existing["id"],
                "auto_select": True,
            },
        )
    )
    assert redirected["items_selected"] == 1
    await config(default_creator_id=existing["id"], clear_item_overrides=True)
    (cleared,) = await preview_items(client, batch)
    assert cleared["target_creator_id"] == existing["id"] and not cleared["has_creator_override"]
    with_override = await payload(
        await client.patch(
            item_url,
            headers=ORIGIN,
            json={"creator_override": {"create_name": "Manual"}},
        )
    )
    assert with_override["creator_group_key"] == "new:manual"
    reset = await payload(
        await client.patch(
            item_url,
            headers=ORIGIN,
            json={"creator_override": {"reset": True}},
        )
    )
    assert reset["target_creator_id"] == existing["id"] and not reset["has_creator_override"]
    assert (await commit_batch(client, batch_id))["committed_creators"][0]["id"] == existing["id"]


async def test_creator_configuration_validation_and_legacy_library_defaults(import_vault):
    _, client, _, account, _ = import_vault
    other_account = await new_account(client, "Other account")
    foreign = await create(client, other_account, local_nickname="Foreign")
    options = {"target_mode": "creator", "target_account_id": account}
    invalid_default = {
        **options,
        "creator_strategy": "single_creator",
        "default_creator_id": foreign["id"],
    }
    for route in ("uploads", "scans"):
        response = await client.post(f"{IMPORTS}/{route}", headers=ORIGIN, json=invalid_default)
        assert response.status_code == 404, response.text
    assert (
        await client.post(
            f"{IMPORTS}/scans",
            headers=ORIGIN,
            json={
                **options,
                "strip_upload_root": True,
            },
        )
    ).status_code == 422

    uploaded = await payload(
        await client.post(f"{IMPORTS}/uploads", headers=ORIGIN, json=options), 201
    )
    batch_id = uploaded["id"]
    batch = f"{IMPORTS}/batches/{batch_id}"
    await upload_files(client, batch_id, {"root/photo.png": png(b"\x00\x21\x40")})
    assert (await client.patch(f"{batch}/creator-config", json={})).status_code == 403
    assert (
        await client.post(
            f"{batch}/creator-groups/remap",
            json={
                "source_group_key": "unassigned",
                "unassigned": True,
            },
        )
    ).status_code == 403
    assert (
        await client.post(
            f"{IMPORTS}/uploads/{batch_id}/scan",
            headers=ORIGIN,
            json=invalid_default,
        )
    ).status_code == 404
    await payload(
        await client.post(
            f"{IMPORTS}/uploads/{batch_id}/scan",
            headers=ORIGIN,
            json={"target_account_id": 9999},
        ),
        404,
    )
    await payload(await client.post(f"{ACCOUNTS}/{account}/archive", headers=ORIGIN))
    for method, route in (
        ("POST", f"{IMPORTS}/uploads/{batch_id}/scan"),
        ("PATCH", f"{batch}/creator-config"),
    ):
        rejected = await payload(await client.request(method, route, headers=ORIGIN, json={}), 409)
        assert rejected["error"]["code"] == "ACCOUNT_ARCHIVED"
    for route in ("uploads", "scans"):
        rejected = await payload(
            await client.post(f"{IMPORTS}/{route}", headers=ORIGIN, json=options), 409
        )
        assert rejected["error"]["code"] == "ACCOUNT_ARCHIVED"

    await payload(
        await client.post(
            f"{IMPORTS}/uploads/{batch_id}/scan",
            headers=ORIGIN,
            json={
                "target_mode": "library",
            },
        ),
        202,
    )
    legacy = await wait_for(client, batch_id, "preview_ready")
    assert legacy["target_mode"] == "library" and legacy["target_account_id"] is None
    assert legacy["creator_groups_count"] == legacy["items_unassigned_creator"] == 0
    (item,) = await preview_items(client, batch)
    assert item["creator_action"] is None and not item["diff"]["will_attach_creator"]
    assert (
        await client.post(
            f"{batch}/commit",
            headers=ORIGIN,
            json={
                "attach_creator_on_duplicate": True,
            },
        )
    ).status_code == 422
    assert (await commit_batch(client, batch_id))["committed_creators"] == []


async def test_archiving_target_account_blocks_remap_and_commit(import_vault):
    _, client, _, account, incoming = import_vault
    album = incoming / "Creator"
    album.mkdir()
    (album / "photo.png").write_bytes(png(b"\x00\x20\x40"))
    accepted = await payload(
        await client.post(
            f"{IMPORTS}/scans",
            headers=ORIGIN,
            json={"target_mode": "creator", "target_account_id": account},
        ),
        202,
    )
    batch_id = accepted["id"]
    await wait_for(client, batch_id, "preview_ready")
    await payload(await client.post(f"{ACCOUNTS}/{account}/archive", headers=ORIGIN))
    batch = f"{IMPORTS}/batches/{batch_id}"
    for endpoint, data in (
        ("creator-groups/remap", {"source_group_key": "new:creator", "create_name": "Other"}),
        ("commit", {}),
    ):
        rejected = await payload(
            await client.post(f"{batch}/{endpoint}", headers=ORIGIN, json=data), 409
        )
        assert rejected["error"]["code"] == "ACCOUNT_ARCHIVED"
