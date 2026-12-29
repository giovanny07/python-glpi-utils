# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2025-2026 Giovanny Rodriguez, Imagunet
"""Legacy REST API (GlpiAPI / AsyncGlpiAPI) against a real GLPI."""

from __future__ import annotations

import hashlib

import pytest

from glpi_utils import AsyncGlpiAPI, GlpiAPI, GlpiAPIError, GlpiNotFoundError, GlpiPermissionError

from .conftest import PASSWORD, URL, USER


def test_version_matches_server(legacy: GlpiAPI, glpi_version) -> None:
    assert legacy.version == glpi_version


def test_session_helpers(legacy: GlpiAPI) -> None:
    assert legacy.get_my_profiles()
    assert legacy.get_my_entities()
    assert "glpiID" in legacy.get_full_session()
    legacy.set_active_profile(legacy.get_my_profiles()[0]["id"])
    legacy.set_active_entity(0, is_recursive=True)
    assert legacy.get_active_entities()["id"] == 0


def test_search_applies_every_sort_key(legacy: GlpiAPI, run_id: str) -> None:
    name = f"it-sort-{run_id}"
    ids = [
        legacy.ticket.create({"name": f"{name}-{n}", "content": "x", "urgency": u})["id"]
        for n, u in (("a", 2), ("b", 2), ("c", 4))
    ]
    try:
        found = legacy.ticket.search(
            criteria=[{"field": 1, "searchtype": "contains", "value": name}],
            forcedisplay=[1, 10], sort=[10, 1], order=["ASC", "DESC"],
        )
        assert [row["1"][-1] for row in found["data"]] == ["b", "a", "c"]
    finally:
        legacy.ticket.delete([{"id": i} for i in ids], force_purge=True)


def test_list_search_options(legacy: GlpiAPI) -> None:
    options = legacy.list_search_options("Ticket")
    # The numbers used in docs/guides/crud.md.
    assert [options[n]["field"] for n in ("1", "12", "14", "15")] == ["name", "status", "type", "date"]


async def test_get_multiple_items(legacy: GlpiAPI, many_locations: int) -> None:
    wanted = [("Location", i["id"]) for i in legacy.location.get_all_pages()] + [("Entity", 0)]
    ids = [i for _, i in wanted]
    assert [i["id"] for i in legacy.get_multiple_items(wanted)] == ids
    async with AsyncGlpiAPI(url=URL) as api:
        await api.login(username=USER, password=PASSWORD)
        assert [i["id"] for i in await api.get_multiple_items(wanted)] == ids
    with pytest.raises(GlpiNotFoundError):
        legacy.get_multiple_items([("Entity", 0), ("Ticket", 99999999)])
    with pytest.raises(GlpiAPIError):
        legacy.get_multiple_items([("NoSuchType", 1)])


def test_limited_user_gets_permission_error(legacy: GlpiAPI, run_id: str) -> None:
    tid = legacy.ticket.create({"name": f"it-perm-{run_id}", "content": "x"})["id"]
    try:
        with GlpiAPI(url=URL) as api:
            api.login(username="post-only", password="postonly")
            with pytest.raises(GlpiPermissionError):
                api.get_multiple_items([("Ticket", tid)])
    finally:
        legacy.ticket.delete({"id": tid}, force_purge=True)


def test_upload_document(legacy: GlpiAPI, run_id: str, tmp_path) -> None:
    path = tmp_path / "ñ file.txt"
    path.write_text(run_id)
    did = legacy.upload_document(str(path), f"it-{run_id}")["id"]
    try:
        assert legacy.document.get(did)["filename"] == path.name
        assert legacy.download_document(did, tmp_path / "copy").read_text() == run_id
    finally:
        legacy.document.delete({"id": did}, force_purge=True)


@pytest.mark.parametrize("page_size", [7, 50])
def test_get_all_pages_returns_every_item_once(legacy: GlpiAPI, many_locations: int, page_size: int) -> None:
    items = legacy.location.get_all_pages(page_size=page_size)
    ids = [i["id"] for i in items]
    assert len(ids) == many_locations
    assert len(set(ids)) == len(ids)


def test_ticket_lifecycle_with_sub_items(legacy: GlpiAPI, run_id: str) -> None:
    name = f"it-legacy-{run_id}"
    tid = legacy.ticket.create({"name": name, "content": "integration test"})["id"]
    try:
        legacy.ticket.update({"id": tid, "status": 2})
        assert legacy.ticket.get(tid)["status"] == 2

        # GLPI does not take the parent from the URL; add_sub_item fills it in.
        legacy.ticket.add_sub_item(tid, "ITILFollowup", {"content": "followup"})
        legacy.ticket.add_sub_item(tid, "TicketTask", {"content": "task"})
        legacy.ticket.add_sub_item(tid, "ITILSolution", {"content": "solution"})
        assert len(legacy.ticket.get_sub_items(tid, "ITILFollowup")) == 1
        assert len(legacy.ticket.get_sub_items(tid, "TicketTask")) == 1

        found = legacy.ticket.search(
            criteria=[{"field": 1, "searchtype": "contains", "value": name}],
            forcedisplay=[1, 2],
        )
        assert found["totalcount"] == 1
    finally:
        legacy.ticket.delete({"id": tid}, force_purge=True)
    with pytest.raises(GlpiNotFoundError):
        legacy.ticket.get(tid)


def test_search_text_filters(legacy: GlpiAPI, many_locations: int, run_id: str) -> None:
    lid = legacy.location.create({"name": f"st-{run_id}"})["id"]
    try:
        found = legacy.location.get_all_pages(searchText={"name": f"st-{run_id}"})
        assert [i["id"] for i in found] == [lid]
    finally:
        legacy.location.delete({"id": lid}, force_purge=True)


def test_partial_bulk_create_reports_saved_ids(legacy: GlpiAPI, run_id: str) -> None:
    # GLPI refuses a followup whose parent does not exist.
    tid = legacy.ticket.create({"name": f"it-partial-{run_id}", "content": "x"})["id"]
    try:
        with pytest.raises(GlpiAPIError) as ctx:
            legacy.followup.create([
                {"itemtype": "Ticket", "items_id": tid, "content": "ok"},
                {"itemtype": "Ticket", "items_id": 99999999, "content": "refused"},
            ])
        assert ctx.value.status_code == 207
        assert [bool(r["id"]) for r in ctx.value.results] == [True, False]
    finally:
        legacy.ticket.delete({"id": tid}, force_purge=True)


async def test_async_upload_document(legacy: GlpiAPI, run_id: str, tmp_path) -> None:
    path = tmp_path / "ñ async file.txt"
    path.write_text(run_id)
    async with AsyncGlpiAPI(url=URL) as api:
        await api.login(username=USER, password=PASSWORD)
        assert await api.get_glpi_config() == legacy.get_glpi_config()
        did = (await api.upload_document(str(path), f"it-async-{run_id}"))["id"]
        copy = await api.download_document(did, tmp_path / "copy")
        assert copy.read_bytes() == path.read_bytes()
    try:
        doc = legacy.document.get(did)
        assert doc["filename"] == path.name
        assert doc["sha1sum"] == hashlib.sha1(path.read_bytes()).hexdigest()
    finally:
        legacy.document.delete({"id": did}, force_purge=True)


def test_download_document_without_file_raises(legacy: GlpiAPI, run_id: str, tmp_path) -> None:
    did = legacy.document.create({"name": f"it-nofile-{run_id}", "link": "http://example.com"})["id"]
    try:
        with pytest.raises(GlpiAPIError):
            legacy.download_document(did, tmp_path / "copy")
        assert not list(tmp_path.iterdir())
    finally:
        legacy.document.delete({"id": did}, force_purge=True)


async def test_large_bulk_create_returns_every_id(legacy: GlpiAPI, run_id: str) -> None:
    # 300 URLs in one Link header are more than aiohttp accepts.
    async with AsyncGlpiAPI(url=URL) as api:
        await api.login(username=USER, password=PASSWORD)
        created = await api.item("Budget").create([{"name": f"it-bulk-{run_id}-{i}"} for i in range(300)])
    try:
        assert len({r["id"] for r in created}) == 300
    finally:
        legacy.item("Budget").delete([{"id": r["id"]} for r in created], force_purge=True)


async def test_async_client(many_locations: int, glpi_version) -> None:
    async with AsyncGlpiAPI(url=URL) as api:
        await api.login(username=USER, password=PASSWORD)
        assert await api.get_version() == glpi_version
        ids = [i["id"] for i in await api.location.get_all_pages(page_size=50)]
        assert len(ids) == many_locations == len(set(ids))
