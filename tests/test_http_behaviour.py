# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2025-2026 Giovanny Rodriguez, Imagunet
"""Failure handling and query encoding of the four clients against a local HTTP server."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from glpi_utils import (
    AsyncGlpiAPI,
    AsyncGlpiOAuthClient,
    GlpiAPI,
    GlpiAPIError,
    GlpiAuthError,
    GlpiConnectionError,
    GlpiNotFoundError,
    GlpiOAuthClient,
)

BINARY = b"\x89PNG\r\n\x1a\n\xff\x00" * 50_000
PARTIAL = [{"id": 7, "message": "added"}, {"id": False, "message": "refused"}]


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def _reply(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        sent = self.rfile.read(length).decode()
        self.server.content_type = self.headers.get("Content-Type", "")
        self.server.seen.append((self.command, self.path, sent))
        status, body, headers = 200, b"[]", {}
        if self.path.endswith("/token"):
            status, body = self.server.token_reply
        elif "Empty500" in self.path:
            status, body = 500, b""
        elif "Html502" in self.path:
            status, body = 502, b"<html>bad gateway</html>"
        elif "Drop" in self.path:
            self.close_connection = True
            return
        elif "Slow" in self.path:
            time.sleep(0.6)
        elif "Missing" in self.path:
            status, body = 404, b'{"status": "ERROR_ITEM_NOT_FOUND", "title": "Not found", "detail": null}'
        elif "Document/" in self.path:
            name = self.path.split("Document/")[1].split("/")[0]
            headers["Content-Type"] = "application/octet-stream"
            if name == "1":
                body = BINARY
            elif name == "2":  # GLPI 10 for a document without a file
                body = b""
                del headers["Content-Type"]
            elif name == "3":
                status, body = 404, b'["ERROR_ITEM_NOT_FOUND","Item not found"]'
            elif name == "4":  # login page of a proxy
                headers["Content-Type"] = "text/html; charset=UTF-8"
                body = b"<html>login</html>"
            elif name == "5":  # connection lost halfway
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                self.wfile.write(b"5\r\nhello\r\n")
                self.close_connection = True
                return
        elif "getMultipleItems" in self.path:
            query = parse_qs(urlsplit(self.path).query)
            ids = [int(query[f"items[{i}][items_id]"][0]) for i in range(sum("items_id" in k for k in query))]
            if len(self.path) > 8000:  # Apache's default limit
                status, body = 414, b"<html>Request-URI Too Long</html>"
            elif 404 in ids:
                status, body = 404, b'["ERROR_ITEM_NOT_FOUND","Item not found"]'
            elif "Nope" in self.path:  # GLPI 10 for an unknown itemtype
                body = b""
            else:
                body = json.dumps([{"id": i} for i in ids]).encode()
        elif self.path.endswith("/GraphQL"):
            query = json.loads(sent)["query"]
            reply = {"data": {"Ticket": [{"id": 1}]}}
            if "nope" in query:  # GLPI answers 200 to an invalid query
                reply = {"errors": [{"message": 'Cannot query field "nope"'}, {"message": "and more"}]}
            elif "secret" in query:  # the rest of the data still comes
                reply["errors"] = [{"message": "denied"}]
            elif "crash" in query:  # GLPI hides its own failures
                reply = []
            body = json.dumps(reply).encode()
        elif "Bulk" in self.path:
            items = json.loads(sent)["input"]
            if any(i["name"] == "drop" for i in items):
                self.close_connection = True
                return
            results = [{"id": False if i["name"] == "bad" else i["n"], "message": ""} for i in items]
            status, body = 201, json.dumps(results).encode()
            if not all(r["id"] for r in results):
                status, body = 207, json.dumps(["ERROR_GLPI_PARTIAL_ADD", results]).encode()
            # Like GLPI: every created URL in a single header.
            url = "https://glpi.subdomain.example.com/api.php/v1/NetworkEquipment"
            headers["Link"] = ",".join(f"{url}/{r['id']}" for r in results)
        elif "Partial" in self.path:
            status, body = 207, json.dumps(["ERROR_GLPI_PARTIAL_ADD", PARTIAL]).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass  # the client already timed out

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _reply


@pytest.fixture
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    srv.seen = []
    srv.token_reply = (200, b'{"access_token": "tok", "expires_in": 3600}')
    threading.Thread(target=srv.serve_forever, args=(0.01,), daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


CLIENTS = [GlpiAPI, AsyncGlpiAPI, GlpiOAuthClient, AsyncGlpiOAuthClient]
LEGACY = CLIENTS[:2]
OAUTH = CLIENTS[2:]


def call(cls, server, method, *args, **kwargs):
    """Call one client method, sync or async, and return its result."""
    api = cls(url=f"http://127.0.0.1:{server.server_port}", timeout=0.2)
    if cls in OAUTH:
        api._client_id, api._client_secret = "app", "s"
        api._token.store("tok", 3600)
    if cls in (GlpiAPI, GlpiOAuthClient):
        return getattr(api, method)(*args, **kwargs)

    async def run():
        async with api:
            return await getattr(api, method)(*args, **kwargs)

    return asyncio.run(run())


@pytest.mark.parametrize("cls", CLIENTS)
@pytest.mark.parametrize("itemtype, status", [("Empty500", 500), ("Html502", 502)])
def test_server_error_without_json_raises(server, cls, itemtype, status):
    with pytest.raises(GlpiAPIError) as ctx:
        call(cls, server, "create_item", itemtype, {"name": "x"})
    assert ctx.value.status_code == status
    assert ctx.value.message


@pytest.mark.parametrize("cls", CLIENTS)
@pytest.mark.parametrize("itemtype", ["Slow", "Drop"])
def test_network_failure_raises_connection_error(server, cls, itemtype):
    with pytest.raises(GlpiConnectionError):
        call(cls, server, "get_item", itemtype, 1)


@pytest.mark.parametrize("cls", OAUTH)
@pytest.mark.parametrize("reply", [
    (502, b"<html>bad gateway</html>"),
    (500, b""),
    (400, b'{"title": "Bad request"}'),
])
def test_token_endpoint_without_json_raises_auth_error(server, cls, reply):
    server.token_reply = reply
    with pytest.raises(GlpiAuthError) as ctx:
        call(cls, server, "authenticate")
    assert ctx.value.status_code == reply[0]
    if b"title" in reply[1]:
        assert "Bad request" in ctx.value.message


@pytest.mark.parametrize("cls", LEGACY)
def test_partial_bulk_keeps_per_item_results(server, cls):
    with pytest.raises(GlpiAPIError) as ctx:
        call(cls, server, "create_item", "Partial", [{"name": "a"}, {"name": "b"}])
    assert ctx.value.status_code == 207
    assert ctx.value.error_code == "ERROR_GLPI_PARTIAL_ADD"
    assert ctx.value.results == PARTIAL


@pytest.mark.parametrize("cls", LEGACY)
@pytest.mark.parametrize("method, args", [
    ("get_all_items", ("Ticket",)),
    ("get_all_pages", ("Ticket",)),
    ("get_sub_items", ("Ticket", 1, "TicketTask")),
])
def test_search_text_is_sent_in_bracket_notation(server, cls, method, args):
    call(cls, server, method, *args, searchText={"name": "srv", "is_active": True})
    query = parse_qs(urlsplit(server.seen[-1][1]).query)
    assert query["searchText[name]"] == ["srv"]
    assert query["searchText[is_active]"] == ["1"]
    assert "searchText" not in query


@pytest.mark.parametrize("cls", OAUTH)
@pytest.mark.parametrize("force, query", [(True, "force=true"), (False, "")])
def test_oauth_delete_force_purge(server, cls, force, query):
    call(cls, server, "delete_item", "Ticket", {"id": 5}, force_purge=force)
    method, path, _ = server.seen[-1]
    assert method == "DELETE"
    assert urlsplit(path).query == query


@pytest.mark.parametrize("cls", OAUTH)
def test_refresh_reuses_credentials_given_to_authenticate(server, cls):
    # Tokens that expire at once force a refresh on the next request.
    server.token_reply = (200, b'{"access_token": "tok", "expires_in": 0}')
    api = cls(url=f"http://127.0.0.1:{server.server_port}", client_id="app", client_secret="s")
    if cls is GlpiOAuthClient:
        api.authenticate("user", "pass")
        api.get_item("Ticket", 1)
        api.close()
    else:
        async def run():
            async with api:
                await api.authenticate("user", "pass")
                await api.get_item("Ticket", 1)

        asyncio.run(run())
    tokens = [parse_qs(sent) for _, path, sent in server.seen if path.endswith("/token")]
    assert [t["grant_type"] for t in tokens] == [["password"], ["password"]]
    assert tokens[1]["username"] == ["user"]


@pytest.mark.parametrize("cls", LEGACY)
@pytest.mark.parametrize("recursive", [True, False])
def test_set_active_entity_sends_a_json_boolean(server, cls, recursive):
    # GLPI answers 400 when is_recursive is 0/1.
    call(cls, server, "set_active_entity", 3, is_recursive=recursive)
    assert json.loads(server.seen[-1][2])["is_recursive"] is recursive


@pytest.mark.parametrize("cls", LEGACY)
def test_search_sends_every_sort_key(server, cls):
    call(cls, server, "search", "Ticket", sort=[10, 1], order=["ASC", "DESC"])
    query = parse_qs(urlsplit(server.seen[-1][1]).query)
    assert query == {"sort[0]": ["10"], "sort[1]": ["1"], "order[0]": ["ASC"], "order[1]": ["DESC"]}


@pytest.mark.parametrize("cls", LEGACY)
def test_search_keeps_a_single_sort_key(server, cls):
    call(cls, server, "search", "Ticket", sort=10, order="ASC", forcedisplay=None)
    assert parse_qs(urlsplit(server.seen[-1][1]).query) == {"sort": ["10"], "order": ["ASC"]}


@pytest.mark.parametrize("cls", OAUTH)
@pytest.mark.parametrize("kwargs, query", [
    ({"range": "10-29"}, {"start": ["10"], "limit": ["20"]}),
    ({}, {}),
    ({"limit": 5}, {"limit": ["5"]}),
])
def test_oauth_search_translates_range(server, cls, kwargs, query):
    call(cls, server, "search", "Ticket", **kwargs)
    assert parse_qs(urlsplit(server.seen[-1][1]).query) == query


@pytest.mark.parametrize("cls", OAUTH)
def test_oauth_error_code_is_the_glpi_identifier(server, cls):
    with pytest.raises(GlpiNotFoundError) as ctx:
        call(cls, server, "get_item", "Missing", 1)
    assert ctx.value.error_code == "ERROR_ITEM_NOT_FOUND"


@pytest.mark.parametrize("cls", LEGACY)
def test_upload_document_network_failure_raises_connection_error(server, tmp_path, cls, monkeypatch):
    path = tmp_path / "a.txt"
    path.write_text("x")
    monkeypatch.setattr(cls, "_base_url", f"http://127.0.0.1:{server.server_port}/Slow")
    with pytest.raises(GlpiConnectionError):
        call(cls, server, "upload_document", str(path))


@pytest.mark.parametrize("cls", LEGACY)
def test_upload_document_sends_manifest_and_file(server, tmp_path, cls):
    path = tmp_path / "ñ file.txt"
    path.write_text("hello")
    call(cls, server, "upload_document", str(path), "My doc")
    method, url, sent = server.seen[-1]
    assert (method, url) == ("POST", "/apirest.php/Document")
    assert server.content_type.startswith("multipart/form-data; boundary=")
    assert 'name="uploadManifest"' in sent
    assert json.dumps({"input": {"name": "My doc", "filename": ["ñ file.txt"]}}) in sent
    # PHP needs the literal brackets to build the array.
    assert 'name="filename[0]"; filename="ñ file.txt"' in sent
    assert "hello" in sent


@pytest.mark.parametrize("cls", LEGACY)
def test_get_glpi_config(server, cls):
    call(cls, server, "get_glpi_config")
    assert server.seen[-1][:2] == ("GET", "/apirest.php/getGlpiConfig")


def _bulk(count, **names):
    """Build *count* items numbered from 1; ``names={"n5": "bad"}`` renames item 5."""
    return [{"n": n, "name": names.get(f"n{n}", "ok")} for n in range(1, count + 1)]


@pytest.mark.parametrize("cls", LEGACY)
def test_large_bulk_create_returns_every_id(server, cls):
    # In one request the Link header exceeds what aiohttp (8 KB) and
    # http.client (64 KB) accept, after GLPI has saved the items.
    results = call(cls, server, "create_item", "Bulk", _bulk(1500))
    assert [r["id"] for r in results] == list(range(1, 1501))


@pytest.mark.parametrize("cls", LEGACY)
def test_large_bulk_create_reports_refused_items_and_continues(server, cls):
    with pytest.raises(GlpiAPIError) as ctx:
        call(cls, server, "create_item", "Bulk", _bulk(120, n5="bad"))
    assert ctx.value.status_code == 207
    assert len(ctx.value.results) == 120
    assert [i for i, r in enumerate(ctx.value.results, 1) if not r["id"]] == [5]


@pytest.mark.parametrize("cls", LEGACY)
def test_interrupted_bulk_create_keeps_saved_ids(server, cls):
    with pytest.raises(GlpiConnectionError) as ctx:
        call(cls, server, "create_item", "Bulk", _bulk(120, n70="drop"))
    assert [r["id"] for r in ctx.value.results] == list(range(1, 51))


@pytest.mark.parametrize("cls", CLIENTS)
def test_download_document_writes_the_exact_bytes(server, tmp_path, cls):
    target = tmp_path / "out.png"
    target.write_bytes(b"old")
    assert call(cls, server, "download_document", 1, str(target)) == target
    assert target.read_bytes() == BINARY
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize("cls", CLIENTS)
@pytest.mark.parametrize("document_id, error", [
    (2, GlpiAPIError),
    (3, GlpiNotFoundError),
    (4, GlpiAPIError),
    (5, GlpiConnectionError),
])
def test_failed_download_keeps_the_existing_file(server, tmp_path, cls, document_id, error):
    target = tmp_path / "out.png"
    target.write_bytes(b"old")
    with pytest.raises(error):
        call(cls, server, "download_document", document_id, str(target))
    assert target.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize("cls", CLIENTS)
def test_binary_answer_is_not_returned_as_text(server, cls):
    with pytest.raises(GlpiAPIError, match="download_document"):
        call(cls, server, "get_item", "Document", 1)


@pytest.mark.parametrize("cls", LEGACY)
def test_legacy_html_answer_raises_api_error(server, cls):
    with pytest.raises(GlpiAPIError, match="text/html"):
        call(cls, server, "get_item", "Document", 4)


@pytest.mark.parametrize("cls", LEGACY)
def test_get_multiple_items_encodes_the_query(server, cls):
    items = call(cls, server, "get_multiple_items", [("Ticket", 5), ("Computer", 7)], expand_dropdowns=True)
    assert [i["id"] for i in items] == [5, 7]
    assert parse_qs(urlsplit(server.seen[-1][1]).query) == {
        "items[0][itemtype]": ["Ticket"], "items[0][items_id]": ["5"],
        "items[1][itemtype]": ["Computer"], "items[1][items_id]": ["7"],
        "expand_dropdowns": ["1"],
    }


@pytest.mark.parametrize("cls", LEGACY)
def test_get_multiple_items_splits_long_lists_and_keeps_the_order(server, cls):
    # 1000 items in one URL are refused with 414.
    ids = list(range(2000, 1000, -1))
    items = call(cls, server, "get_multiple_items", [("NetworkEquipment", i) for i in ids])
    assert [i["id"] for i in items] == ids


@pytest.mark.parametrize("cls", LEGACY)
def test_get_multiple_items_without_items_sends_nothing(server, cls):
    assert call(cls, server, "get_multiple_items", []) == []
    assert not server.seen


@pytest.mark.parametrize("cls", LEGACY)
@pytest.mark.parametrize("item, error", [(("Ticket", 404), GlpiNotFoundError), (("Nope", 1), GlpiAPIError)])
def test_get_multiple_items_fails_if_one_is_missing(server, cls, item, error):
    with pytest.raises(error):
        call(cls, server, "get_multiple_items", [("Ticket", 1), item])


@pytest.mark.parametrize("cls", LEGACY)
def test_list_search_options(server, cls):
    call(cls, server, "list_search_options", "Ticket", raw=True)
    assert server.seen[-1][:2] == ("GET", "/apirest.php/listSearchOptions/Ticket?raw=1")


@pytest.mark.parametrize("cls", OAUTH)
def test_remove_team_member_sends_the_member_in_the_body(server, cls):
    call(cls, server, "remove_team_member", "Ticket", 7, "User", 2, "assigned")
    method, path, sent = server.seen[-1]
    assert (method, path) == ("DELETE", "/api.php/Assistance/Ticket/7/TeamMember")
    assert json.loads(sent) == {"type": "User", "id": 2, "role": "assigned"}


@pytest.mark.parametrize("cls", OAUTH)
def test_graphql_returns_the_whole_answer(server, cls):
    assert call(cls, server, "graphql", "{ Ticket { id } }") == {"data": {"Ticket": [{"id": 1}]}}
    partial = call(cls, server, "graphql", "{ Ticket { id secret } }")
    assert partial["data"] and partial["errors"] == [{"message": "denied"}]


@pytest.mark.parametrize("cls", OAUTH)
@pytest.mark.parametrize("query, message", [("{ nope }", 'field "nope"; and more'), ("{ crash }", "no data")])
def test_graphql_without_data_raises(server, cls, query, message):
    with pytest.raises(GlpiAPIError, match=message):
        call(cls, server, "graphql", query)


@pytest.mark.parametrize("cls", OAUTH)
@pytest.mark.parametrize("user", [("user", "pass"), ()])
def test_scope_is_sent_in_the_token_request(server, cls, user):
    api = cls(url=f"http://127.0.0.1:{server.server_port}", client_id="app", client_secret="s", scope="api graphql")
    if cls is GlpiOAuthClient:
        api.authenticate(*user)
    else:
        async def run():
            async with api:
                await api.authenticate(*user)

        asyncio.run(run())
    assert parse_qs(server.seen[-1][2])["scope"] == ["api graphql"]
