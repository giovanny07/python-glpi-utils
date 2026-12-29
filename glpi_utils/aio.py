# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2025-2026 Giovanny Rodriguez, Imagunet

"""
glpi_utils.aio
~~~~~~~~~~~~~~

Asynchronous GLPI REST API client powered by ``aiohttp``.

The public interface mirrors :class:`~glpi_utils.api.GlpiAPI` exactly so
callers can swap between sync and async with minimal changes.

Requires the optional ``aiohttp`` dependency::

    pip install glpi-utils[async]
"""

from __future__ import annotations

import asyncio
import logging
import os
from base64 import b64encode
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Optional, Union

from ._resource import AsyncItemProxy
from .api import (
    _DOWNLOAD_CHUNK,
    _ITEMTYPE_MAP,
    DEFAULT_PAGE_SIZE,
    _boolify_params,
    _check_is_file,
    _check_multiple_items,
    _chunk_results,
    _create_chunks,
    _flatten_search_params,
    _multiple_items_queries,
    _parse_content_range,
    _raise_for_glpi_error,
    _raise_for_refused,
    _replace_file,
    _unexpected_body,
    _upload_manifest,
    _with_parent_link,
)
from .exceptions import GlpiAPIError, GlpiAuthError, GlpiConnectionError, GlpiError
from .logger import EmptyHandler, SensitiveFilter
from .version import GLPIVersion

log = logging.getLogger(__name__)
log.addHandler(EmptyHandler())
log.addFilter(SensitiveFilter())


@contextmanager
def _network_errors(url: str) -> Iterator[None]:
    """Turn aiohttp transport errors and timeouts into ``GlpiConnectionError``."""
    import aiohttp

    try:
        yield
    except asyncio.TimeoutError as exc:
        raise GlpiConnectionError(f"Request to {url} timed out: {exc}") from exc
    except aiohttp.ClientError as exc:
        raise GlpiConnectionError(f"Cannot reach GLPI at {url}: {exc}") from exc


def _is_text(content_type: str) -> bool:
    """Tell whether a non-JSON answer can be returned as text (the HL API serves CSV and XML)."""
    return not content_type or content_type.startswith("text/") or "xml" in content_type


async def _read_body(response: Any, text_ok: bool = True) -> Any:
    """Return the decoded JSON body, or the raw text of errors and, with *text_ok*, of text answers."""
    try:
        return await response.json(content_type=None)
    except ValueError:
        content_type = response.headers.get("Content-Type", "")
        if response.status < 400 and not (text_ok and _is_text(content_type)):
            raise _unexpected_body(response.status, content_type) from None
        return await response.text(errors="replace")


def _raise_for_status(status: int, body: Any) -> None:
    """Async counterpart of ``_raise_for_glpi_error``, for a body already read."""
    _raise_for_glpi_error(SimpleNamespace(  # type: ignore[arg-type]
        status_code=status, json=lambda: body, text="" if body is None else str(body),
    ))


async def _download(
    client: Any, url: str, headers: dict[str, Any], path: Union[str, Path], raise_error: Callable[[int, Any], None]
) -> Path:
    """Stream *url* to *path* with the HTTP session of *client*."""
    import aiohttp

    dest = Path(path)
    # Like requests: the timeout limits each wait, not the whole transfer.
    timeout = aiohttp.ClientTimeout(total=None, sock_connect=client._timeout, sock_read=client._timeout)
    with _network_errors(client._url):
        async with client._get_http().get(url, headers=headers, timeout=timeout) as response:
            if response.status >= 400:
                raise_error(response.status, await _read_body(response))
            _check_is_file(response.status, response.headers.get("Content-Type", ""))
            with _replace_file(dest) as fh:
                async for chunk in response.content.iter_chunked(_DOWNLOAD_CHUNK):
                    fh.write(chunk)
    return dest


class AsyncGlpiAPI:
    """Asynchronous client for the GLPI legacy REST API (``/apirest.php``).

    Must be used with ``await``::

        import asyncio
        from glpi_utils import AsyncGlpiAPI

        async def main():
            api = AsyncGlpiAPI(url="https://glpi.example.com")
            await api.login(username="glpi", password="glpi")

            # Single page
            tickets = await api.ticket.get_all()

            # All pages automatically
            all_tickets = await api.ticket.get_all_pages()

            # Memory-efficient iteration
            async for page in api.ticket.iter_pages(page_size=100):
                for ticket in page:
                    process(ticket)

            await api.logout()

        asyncio.run(main())

    Can also be used as an async context manager::

        async with AsyncGlpiAPI(url="https://glpi.example.com") as api:
            await api.login(username="glpi", password="glpi")
            version = await api.get_version()

    Parameters
    ----------
    url : str or None
    app_token : str or None
    verify_ssl : bool
    timeout : int
    """

    def __init__(
        self,
        url: Optional[str] = None,
        app_token: Optional[str] = None,
        verify_ssl: bool = True,
        timeout: int = 30,
    ) -> None:
        try:
            import aiohttp  # noqa: F401
        except ImportError as exc:
            raise ImportError(
                "AsyncGlpiAPI requires 'aiohttp'. "
                "Install it with: pip install glpi-utils[async]"
            ) from exc

        self._url = (url or os.environ.get("GLPI_URL", "")).rstrip("/")
        if not self._url:
            raise ValueError("A GLPI URL is required. Pass url= or set GLPI_URL.")
        self._app_token = app_token or os.environ.get("GLPI_APP_TOKEN")
        self._verify_ssl = verify_ssl
        self._timeout = timeout

        self._session_token: Optional[str] = None
        self._http: Any = None
        self._version: Optional[GLPIVersion] = None
        self._proxies: dict[str, Any] = {}

    # ------------------------------------------------------------------
    # Async context manager
    # ------------------------------------------------------------------

    async def __aenter__(self) -> AsyncGlpiAPI:
        return self

    async def __aexit__(self, *_: Any) -> None:
        if self._session_token:
            try:
                await self.logout()
            except Exception:
                pass
        if self._http and not self._http.closed:
            await self._http.close()

    # ------------------------------------------------------------------
    # Fluent accessors
    # ------------------------------------------------------------------

    def __getattr__(self, name: str) -> AsyncItemProxy:
        lower = name.lower()
        if lower in _ITEMTYPE_MAP:
            if lower not in self._proxies:
                self._proxies[lower] = AsyncItemProxy(self, _ITEMTYPE_MAP[lower])
            return self._proxies[lower]
        raise AttributeError(
            f"{self.__class__.__name__!r} has no attribute {name!r}. "
            "Use api.item('YourItemtype') for non-standard item types."
        )

    def item(self, itemtype: str) -> AsyncItemProxy:
        """Return an :class:`~glpi_utils._resource.AsyncItemProxy` for any itemtype."""
        if itemtype not in self._proxies:
            self._proxies[itemtype] = AsyncItemProxy(self, itemtype)
        return self._proxies[itemtype]

    # ------------------------------------------------------------------
    # Internal HTTP helpers
    # ------------------------------------------------------------------

    @property
    def _base_url(self) -> str:
        return f"{self._url}/apirest.php"

    def _get_http(self) -> Any:
        """Lazily create the aiohttp ClientSession."""
        import aiohttp

        if self._http is None or self._http.closed:
            connector = aiohttp.TCPConnector(ssl=self._verify_ssl)
            self._http = aiohttp.ClientSession(connector=connector)
        return self._http

    def _default_headers(self) -> dict[str, Any]:
        headers: dict[str, Any] = {"Content-Type": "application/json"}
        if self._app_token:
            headers["App-Token"] = self._app_token
        if self._session_token:
            headers["Session-Token"] = self._session_token
        return headers

    async def _request(
        self,
        method: str,
        path: str,
        *,
        headers: Optional[dict[str, Any]] = None,
        params: Optional[dict[str, Any]] = None,
        json: Any = None,
    ) -> Any:
        body, _ = await self._request_with_headers(
            method, path, headers=headers, params=params, json=json
        )
        return body

    async def _request_with_headers(
        self,
        method: str,
        path: str,
        *,
        headers: Optional[dict[str, Any]] = None,
        params: Optional[dict[str, Any]] = None,
        json: Any = None,
        data: Any = None,
    ) -> tuple[Any, Any]:
        """Like ``_request`` but returns ``(body, response_headers)``."""
        import aiohttp

        url = f"{self._base_url}/{path.lstrip('/')}"
        merged_headers = {**self._default_headers(), **(headers or {})}
        if data is not None:
            del merged_headers["Content-Type"]  # aiohttp sets the multipart boundary

        log.debug("ASYNC %s %s params=%s", method.upper(), url, params)

        http = self._get_http()
        timeout = aiohttp.ClientTimeout(total=self._timeout)

        with _network_errors(self._url):
            async with http.request(
                method, url,
                headers=merged_headers,
                params=params,
                json=json,
                data=data,
                timeout=timeout,
            ) as response:
                resp_headers = dict(response.headers)
                log.debug("Response %s from %s", response.status, url)

                body = None if response.status == 204 else await _read_body(response, text_ok=False)
                _raise_for_status(response.status, body)
                return body, resp_headers

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------

    async def login(
        self,
        username: Optional[str] = None,
        password: Optional[str] = None,
        user_token: Optional[str] = None,
    ) -> None:
        """Authenticate and obtain a session token."""
        username   = username   or os.environ.get("GLPI_USER")
        password   = password   or os.environ.get("GLPI_PASSWORD")
        user_token = user_token or os.environ.get("GLPI_USER_TOKEN")

        auth_headers: dict[str, Any] = {}

        if user_token:
            auth_headers["Authorization"] = f"user_token {user_token}"
        elif username and password:
            credentials = b64encode(f"{username}:{password}".encode()).decode()
            auth_headers["Authorization"] = f"Basic {credentials}"
        else:
            raise GlpiAuthError("Provide username+password or user_token.")

        data = await self._request("GET", "initSession", headers=auth_headers)
        self._session_token = data["session_token"]
        log.debug("Async session established.")

    async def logout(self) -> None:
        """Terminate the active GLPI session."""
        if self._session_token:
            try:
                await self._request("GET", "killSession")
            finally:
                self._session_token = None
                log.debug("Async session terminated.")

    # ------------------------------------------------------------------
    # Version
    # ------------------------------------------------------------------

    @property
    def version(self) -> Optional[GLPIVersion]:
        """Return cached version (call ``await api.get_version()`` to fetch)."""
        return self._version

    async def get_version(self) -> GLPIVersion:
        """Fetch and cache the GLPI server version."""
        raw = None
        try:
            data = await self._request("GET", "getGlpiConfig")
            raw = (
                (data.get("cfg_glpi") or {}).get("version")
                or (data.get("cfg_glpi") or {}).get("glpi_version")
                or data.get("glpi_version")
                or data.get("version")
            )
        except GlpiAPIError:
            raw = None
        if not raw:
            try:
                session = await self._request("GET", "getFullSession")
                raw = (
                    (session.get("session") or {}).get("glpi_version")
                    or session.get("glpi_version")
                )
            except GlpiAPIError:
                raw = None
        self._version = GLPIVersion(raw or "0.0.0")
        return self._version

    # ------------------------------------------------------------------
    # Session utilities
    # ------------------------------------------------------------------

    async def get_my_profiles(self) -> list[Any]:
        return (await self._request("GET", "getMyProfiles"))["myprofiles"]

    async def get_active_profile(self) -> dict[str, Any]:
        return (await self._request("GET", "getActiveProfile"))["active_profile"]

    async def set_active_profile(self, profile_id: int) -> None:
        await self._request("POST", "changeActiveProfile", json={"profiles_id": profile_id})

    async def get_my_entities(self, is_recursive: bool = False) -> list[Any]:
        return (
            await self._request(
                "GET", "getMyEntities", params={"is_recursive": int(is_recursive)}
            )
        )["myentities"]

    async def get_active_entities(self) -> dict[str, Any]:
        return (await self._request("GET", "getActiveEntities"))["active_entity"]

    async def set_active_entity(self, entity_id: int, is_recursive: bool = False) -> None:
        await self._request(
            "POST", "changeActiveEntities",
            json={"entities_id": entity_id, "is_recursive": is_recursive},  # GLPI refuses 0/1 here
        )

    async def get_full_session(self) -> dict[str, Any]:
        return (await self._request("GET", "getFullSession"))["session"]

    async def get_glpi_config(self) -> dict[str, Any]:
        """Return global GLPI configuration."""
        return await self._request("GET", "getGlpiConfig")

    # ------------------------------------------------------------------
    # Item CRUD
    # ------------------------------------------------------------------

    async def get_item(self, itemtype: str, item_id: int, **kwargs: Any) -> dict[str, Any]:
        params = _boolify_params(kwargs)
        return await self._request("GET", f"{itemtype}/{item_id}", params=params)

    async def get_all_items(self, itemtype: str, **kwargs: Any) -> list[Any]:
        """Return a single page of items (default range ``0-49``).

        Use :meth:`get_all_pages` to retrieve all items automatically.
        """
        params = _boolify_params(kwargs)
        if "range" not in params:
            params["range"] = f"0-{DEFAULT_PAGE_SIZE - 1}"
        return await self._request("GET", itemtype, params=params)

    async def get_all_pages(
        self,
        itemtype: str,
        page_size: int = DEFAULT_PAGE_SIZE,
        **kwargs: Any,
    ) -> list[Any]:
        """Fetch **all** items of *itemtype* by iterating pages automatically.

        Parameters
        ----------
        itemtype : str
        page_size : int
            Items per request (default: 50).
        **kwargs
            Extra GLPI parameters: ``sort``, ``order``, ``searchText``,
            ``is_deleted``, ``expand_dropdowns``, etc.

        Returns
        -------
        list
            All matching items as a flat list of dicts.
        """
        results: list[Any] = []
        async for page in self.iter_pages(itemtype, page_size=page_size, **kwargs):
            results.extend(page)
        return results

    async def iter_pages(
        self,
        itemtype: str,
        page_size: int = DEFAULT_PAGE_SIZE,
        **kwargs: Any,
    ) -> AsyncIterator[list[Any]]:
        """Yield one page of items at a time asynchronously.

        Parameters
        ----------
        itemtype : str
        page_size : int
        **kwargs
            Same as :meth:`get_all_pages`.

        Yields
        ------
        list
            One page per iteration.
        """
        params = _boolify_params(kwargs)
        start = 0
        fetched = 0

        while True:
            end = start + page_size - 1
            params["range"] = f"{start}-{end}"

            page_items, resp_headers = await self._request_with_headers(
                "GET", itemtype, params=params
            )

            if not page_items:
                return

            fetched += len(page_items)
            yield page_items

            total = _parse_content_range(resp_headers.get("Content-Range", ""))

            if total is not None and fetched >= total:
                return
            if len(page_items) < page_size:
                return

            start += page_size

    async def get_multiple_items(self, items: Sequence[tuple[str, int]], **kwargs: Any) -> list[Any]:
        """Return several items by ID; see :meth:`GlpiAPI.get_multiple_items`."""
        results: list[Any] = []
        for query in _multiple_items_queries(items, _boolify_params(kwargs)):
            results += _check_multiple_items(await self._request("GET", "getMultipleItems", params=query))
        return results

    async def list_search_options(self, itemtype: str, raw: bool = False) -> dict[str, Any]:
        """Return the fields ``search`` accepts; see :meth:`GlpiAPI.list_search_options`."""
        params = {"raw": 1} if raw else None
        return await self._request("GET", f"listSearchOptions/{itemtype}", params=params)

    async def search(self, itemtype: str, **kwargs: Any) -> dict[str, Any]:
        params = _boolify_params(_flatten_search_params(kwargs))
        return await self._request("GET", f"search/{itemtype}", params=params)

    async def create_item(self, itemtype: str, input_data: Any, **kwargs: Any) -> Any:
        """Create one or several items; see :meth:`GlpiAPI.create_item`."""
        chunks = _create_chunks(input_data)
        if len(chunks) == 1:
            return await self._request("POST", itemtype, json={"input": input_data, **kwargs})
        results: list[Any] = []
        for chunk in chunks:
            try:
                results += await self._request("POST", itemtype, json={"input": chunk, **kwargs})
            except GlpiError as exc:
                results += _chunk_results(exc, results)
        _raise_for_refused(results)
        return results

    async def update_item(self, itemtype: str, input_data: Any, **kwargs: Any) -> list[Any]:
        payload: dict[str, Any] = {"input": input_data}
        payload.update(kwargs)
        return await self._request("PUT", itemtype, json=payload)

    async def delete_item(
        self,
        itemtype: str,
        input_data: Any,
        force_purge: bool = False,
        history: bool = True,
    ) -> list[Any]:
        payload: dict[str, Any] = {
            "input": input_data,
            "force_purge": int(force_purge),
            "history": int(history),
        }
        return await self._request("DELETE", itemtype, json=payload)

    # ------------------------------------------------------------------
    # Sub-items
    # ------------------------------------------------------------------

    async def get_sub_items(
        self, itemtype: str, item_id: int, sub_itemtype: str, **kwargs: Any
    ) -> list[Any]:
        params = _boolify_params(kwargs)
        return await self._request(
            "GET", f"{itemtype}/{item_id}/{sub_itemtype}", params=params
        )

    async def add_sub_item(
        self,
        itemtype: str,
        item_id: int,
        sub_itemtype: str,
        input_data: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"input": _with_parent_link(itemtype, item_id, sub_itemtype, input_data)}
        payload.update(kwargs)
        return await self._request(
            "POST", f"{itemtype}/{item_id}/{sub_itemtype}", json=payload
        )

    async def list_item_types(self) -> list[Any]:
        return await self._request("GET", "listItemtypes")

    async def upload_document(self, file_path: str, document_name: Optional[str] = None) -> dict[str, Any]:
        """Upload a file as a GLPI Document; see :meth:`GlpiAPI.upload_document`."""
        import aiohttp

        fp, manifest = _upload_manifest(file_path, document_name)
        with fp.open("rb") as fh:
            form = aiohttp.FormData(quote_fields=False)  # keep the brackets of filename[0]
            form.add_field("uploadManifest", manifest, content_type="application/json")
            form.add_field("filename[0]", fh, filename=fp.name)
            body, _ = await self._request_with_headers("POST", "Document", data=form)
        return body

    async def download_document(self, document_id: int, path: Union[str, Path]) -> Path:
        """Download the file of a Document; see :meth:`GlpiAPI.download_document`."""
        headers = {**self._default_headers(), "Accept": "application/octet-stream"}
        return await _download(self, f"{self._base_url}/Document/{document_id}", headers, path, _raise_for_status)
