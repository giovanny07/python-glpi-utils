# Changelog

All notable changes to **python-glpi-utils** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).
This project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [2.2.0] – 2026-12-29

### Added

- **`remove_team_member()` on the OAuth2 clients** removes a user, group or
  supplier from a ticket, change or problem. GLPI takes the member in the body
  of the DELETE, which `delete()` cannot send.
- **`graphql(query)` on the OAuth2 clients**, and the `scope` argument it needs
  (`scope="api graphql"`; the default is still `"api"`). GLPI reports invalid
  queries with HTTP 200; they raise `GlpiAPIError`.

### Documentation

- OAuth2 guide: full paths for collections without an alias, team members,
  GraphQL, and why uploading a file needs the legacy client.

---

## [2.1.0] – 2026-12-29

### Added

- **`download_document(document_id, path)` on the four clients.** It streams
  the file to disk and replaces an existing file only when the download
  completes.
- **`list_search_options(itemtype)` on the legacy clients**: the field numbers
  that `search()` takes, with their names and search types.
- **`get_multiple_items([(itemtype, id), ...])` on the legacy clients**: several
  items of any type by ID. Long lists are split, since GLPI takes them in the
  URL and web servers refuse it with 414.

### Fixed

- **A binary answer raises `GlpiAPIError`** instead of being returned as
  damaged text by the OAuth2 clients. CSV and XML are still returned as text.
- **A successful answer that is not JSON (for example the HTML page of a login
  portal) raises `GlpiAPIError` on the legacy clients.** The sync client leaked
  `JSONDecodeError` and the async client returned the page as text.

### Changed

- **Stability plan.** 2.1.0 and 2.2.0 add features and stay Beta; the library
  becomes stable in 2.3.0, under the same conditions as before.

---

## [2.0.4] – 2026-12-29

### Added

- **`AsyncGlpiAPI.upload_document()` and `AsyncGlpiAPI.get_glpi_config()`**,
  matching the sync client.

---

## [2.0.3] – 2026-12-29

### Fixed

- **Creating long lists on the legacy clients returns the ids.** GLPI saves
  every item and then lists all their URLs in one `Link` header, which exceeded
  the limit of the HTTP libraries: somewhere between 150 and 300 items the async
  client raised an aiohttp error, and between 500 and 2000 the sync client
  raised `GlpiConnectionError`. Retrying duplicated the items. Lists are now
  sent 50 at a time; if one request fails, `results` on the exception tells
  which items were saved.

---

## [2.0.2] – 2026-12-29

### Fixed

- **`GlpiOAuthClient` / `AsyncGlpiOAuthClient` reject lists with a clear
  `ValueError`** in `create_item`, `update_item`, `delete_item` and
  `add_sub_item`, before sending anything. The High-Level API has no bulk
  endpoints: GLPI answered 201 to a list in `create_item` and created a single
  empty item (HL API 2.3 and 3.0, checked on GLPI 11.0.9 and 12.0.0), while
  `update_item` and `delete_item` failed with a misleading 404. An item without
  `"id"` in `update_item` / `delete_item` now also raises `ValueError` instead
  of that 404. Bulk operations still work on the legacy clients.
- **`searchText={...}` filters again on the legacy clients.** The dict was not
  encoded as `searchText[field]=value`: the sync client returned every item
  unfiltered and the async client raised `TypeError`.
- **`force_purge=True` purges on the OAuth2 clients** (`?force=true`). It was
  ignored and the item stayed in the trash.
- **An HTTP error with an empty body raises `GlpiAPIError`** instead of
  returning `None` as if the call had succeeded (all clients).
- **Token refresh reuses the credentials passed to `authenticate(username,
  password)`.** The refresh fell back to `client_credentials`, and the next
  request failed with 401.
- **Async clients raise `GlpiConnectionError` on timeouts and dropped
  connections, and `GlpiAPIError` on non-JSON error pages** (for example a 502
  from a proxy), like the sync clients. `TimeoutError` and `JSONDecodeError`
  used to leak. A non-JSON or empty reply from the token endpoint raises
  `GlpiAuthError` in both OAuth2 clients.
- **`set_active_entity()` works.** It sent `is_recursive` as `0`/`1`, which
  GLPI refuses with 400.
- **`search(sort=[...], order=[...])` on the legacy clients applies every sort
  key**, not only the last one.
- **`search(range="a-b")` on the OAuth2 clients is translated to
  `start`/`limit`**, as in `get_all()`. It was ignored.
- **`error_code` on the OAuth2 clients is GLPI's identifier**, for example
  `ERROR_ITEM_NOT_FOUND`, as documented. It was the HTTP status as text
  (`"404"`); code comparing against that must use `status_code`.
- **`upload_document()` raises `GlpiConnectionError`** on network failures and
  timeouts instead of leaking `requests` exceptions.

### Added

- **`GlpiAPIError.results`**: per-item results of a legacy bulk call that
  failed in full or in part (HTTP 207), so the items already saved are known.

---

## [2.0.1] – 2026-10-13

No behaviour changes from 2.0.0 (type annotations and import order only). This
release updates the package metadata and the
README shown on PyPI (supported GLPI versions, project status).

### Changed

- **Status and stability plan in the README.** The project stays Beta. It
  becomes stable in 2.1.0 after four consecutive weeks of passing integration
  runs (GLPI 10, 11, 12) with no public API change. From then on, the public
  API is the names exported by `glpi_utils` and `glpi_utils.oauth` without a
  leading underscore. Removing or changing one needs a new major version and is
  preceded by at least one minor release with a `DeprecationWarning`.

### Removed

- **GLPI 9.x is no longer listed as supported.** The README and docs claimed
  "9.1 and later" (one page said "tested on 9.x"), but no 9.x release was ever
  tested and the official `glpi/glpi` images start at 10.0. Supported: GLPI
  10.0, 11.x and 12.x; the High-Level API clients need 11.0.6+.

### Added

- **Integration tests against real GLPI in CI** (`tests/integration`,
  `.github/workflows/integration.yaml`): both clients, sync and async, against
  the latest patch of `glpi/glpi:10.0`, `11.0` and `12.0` on every pull request
  and weekly. Each bug fixed in 1.5.0 has a test that fails on the old
  behaviour. Skipped locally unless `GLPI_IT_URL` is set.
- **DCO sign-off required on contributions** (`DCO`, `dco` CI check).
- **Lint and type checks in CI:** `ruff check` (rules in `ruff.toml`) and
  `mypy --strict`, pinned versions; the code base is clean on both.

---

## [2.0.0] – 2026-10-13

**License change: MIT → AGPL-3.0-or-later.** From 2.0.0 on, python-glpi-utils is
distributed under the GNU Affero General Public License, version 3 or (at your
option) any later version. Releases up to and including 1.5.0 stay under the MIT
License. The major version bump marks the license change only: the Python API
is identical to 1.5.0, so pins such as `glpi-utils~=1.5` keep resolving to MIT
releases until you choose to upgrade.

### Changed

- `LICENSE` now holds the AGPL v3 text from gnu.org; `setup.cfg` declares
  `license_expression = AGPL-3.0-or-later`.
- Every Python file carries `SPDX-License-Identifier: AGPL-3.0-or-later` and
  `Copyright (C) 2025-2026 Giovanny Rodriguez, Imagunet`.
- README, docs and contributing guides state the new license; the comparison
  table lists each library's license.

---

## [1.5.0] – 2026-10-13

GLPI 12.0.0 support. Verified against live GLPI 10.0.28 (legacy API), 11.0.9 and
12.0.0 containers (legacy API, HL API 2.3 and 3.0, sync and async clients).

**Behaviour change:** `GlpiOAuthClient.search()` / `AsyncGlpiOAuthClient.search()`
now take an RSQL `filter` and return a list. The previous implementation called
`/api.php/search/...`, a path the HL API does not have (it answered 404), so no
working code depended on it. Migrate by passing `filter="..."` instead of
legacy search-engine `criteria`.

### Added

- **`api_version` pinning for the OAuth2 clients.** On GLPI 12, unversioned
  `/api.php/...` requests are served by HL API 3.0, so an upgrade from GLPI 11
  silently changed response schemas. `api_version="2.3"` (or `"3.0"`, or the
  `GLPI_API_VERSION` env var) prefixes every request with `/api.php/v2.3`.
  The token endpoint stays unversioned. Exposed as `api.api_version`.
- **`get_api_versions()`** on both OAuth2 clients: returns the versions the
  server offers (`GET /api.php/`).
- **`get_version()` on `AsyncGlpiOAuthClient`**, matching the sync client.
- `ChangeTask`, `ProblemTask`, `ChangeValidation` sub-item routes.

### Fixed

- **OAuth2 auto-pagination duplicated and dropped items past 100 results.** The
  HL API ignores `range` and returns its default limit of 100, so `iter_pages()`
  re-read the first 100 items on every page. On GLPI 12.0.0 with 130 locations,
  1.4.5 returned 200 rows, 100 of them unique, and never the last 30. Pagination
  now sends `start`/`limit`; `get_all(range="a-b")` is translated to
  `start`/`limit`.
- **`get_version()` on the OAuth2 client always returned `0.0.0`.** The API root
  has no version field; the version is now read from
  `GET /Setup/Config/core/version`.
- **Timeline documents went to the wrong route.** `Document` appeared twice in the
  route map, so `add_sub_item("Ticket", id, "Document", ...)` hit
  `Assistance/Ticket/{id}/Management/Document`. Sub-items now use their own map
  (`Timeline/Document`); `api.document` still uses `Management/Document`.
- **Legacy `add_sub_item()` failed for followups, tasks and solutions.** GLPI's
  legacy API does not take the parent from `POST /Ticket/{id}/ITILFollowup`, so
  the item arrived unlinked and GLPI answered "You don't have permission to
  perform this action" (reproduced on GLPI 10.0.28, 11.0.9 and 12.0.0, including
  the README example). `GlpiAPI.add_sub_item()` and `AsyncGlpiAPI.add_sub_item()`
  now add `itemtype`/`items_id` for `ITILFollowup`, `ITILSolution` and
  `Document_Item`, and the foreign key (`tickets_id`, `changes_id`...) for
  `<Parent>Task`, `<Parent>Validation` and `<Parent>Cost`, unless the caller
  already set them.
- **`SoftwareLicense` now maps to `Management/License`.** `Assets/SoftwareLicense`
  was deprecated in HL API 2.4, removed in 3.0, and returns HTTP 500 on
  GLPI 12.0.0 under v2.3.

### Changed

- README, `docs/index.md` and `docs/guides/oauth2.md` document GLPI 12, the
  version table, HL API 3.0 schema changes, `start`/`limit` pagination and RSQL
  search. Package metadata lists GLPI 12.x.

### Known issues

- `Knowledgebase/Category` (alias `KnowledgebaseCategory`) exists only up to HL
  API 2.3; on 3.0 it returns 404. On the legacy API, GLPI 12 removed the
  `KnowbaseItemCategory` itemtype, and requests for it fail with `GlpiAPIError`.
- On GLPI 12, `TicketValidation` no longer accepts `users_id_validate`; pass
  `itemtype_target` and `items_id_target` instead (GLPI change, not handled by
  the library).
- Custom asset `state` → `status` (HL API 3.0) comes from the GLPI 12 changelog;
  it was not exercised live because the test instances had no custom assets.

### Tests

- `tests/test_glpi12.py`: 30 tests for version normalization and URLs,
  `start`/`limit` pagination (sync and async), route fixes, version discovery and
  RSQL search.

---

## [1.4.5] – 2026-06-22

### Fixed

- **Search parameter encoding**: `search()` now flattens `criteria`, `metacriteria`
  and `forcedisplay` into PHP-style bracket notation (`criteria[0][field]=126`)
  before passing them to the HTTP client. Previously, Python lists/dicts were passed
  directly, causing GLPI to silently return no results on criteria-based searches
  (e.g. searching computers by IP address, serial number, etc.).
  Affects both `GlpiAPI.search()` (sync) and `AsyncGlpiAPI.search()` (async).
  Fixes [#1](https://github.com/giovanny07/python-glpi-utils/issues/1).

### Tests

- 10 new tests for search parameter flattening: unit tests for `_flatten_search_params()`
  and integration tests verifying `search()` sends correctly encoded params.

---

## [1.4.4] – 2026-03-16

### Added

- **30 new unit tests** covering GLPI 11 HL API v2 behaviors (`tests/test_oauth.py`):
  - `TestHlRoute` (12 tests): verifies `_hl_route()` mapping for all namespaces
    (`Assistance/`, `Assets/`, `Administration/`, `Management/`, `Dropdowns/`,
    `Knowledgebase/`, `Timeline/`) and fallback for unknown types.
  - `TestGlpiOAuthClientCredentials` (3 tests): `username`/`password` in constructor,
    env var fallback, and that `authenticate()` uses them automatically.
  - `TestGlpiOAuthClientHLSemantics` (13 tests): namespaced GET routes, `PATCH` for
    updates, ID in URL not body, no `{"input":...}` wrapper on create/add_sub_item,
    `DELETE` with no body, `Content-Type` only on requests with a JSON payload,
    `Timeline/Followup` route on sub-item operations. Total test count: **74**.

### Changed

- **README**: OAuth2 section rewritten — password grant with constructor credentials,
  note on `client_credentials` limitation, GLPI 11.0.6+ recommendation, full CRUD
  + Timeline sub-item example, async example updated.
- **`docs/guides/oauth2.md`**: Rewritten for HL API v2 — removed `client_credentials`
  example for `api` scope, added GLPI 11.0.6 warning, documented `username`/`password`
  in constructor, added HL API route map table, updated sub-item examples to use
  `ITILFollowup` via `Timeline/Followup`.
- **`docs/guides/quickstart.md`**: OAuth2 section updated — `username`/`password` env
  vars added, constructor examples updated.
- **`examples/oauth2/basic_oauth2.py`**: Rewritten with env vars, password grant in
  constructor, followup example, no hardcoded credentials.

---

## [1.4.3] – 2026-03-16

### Fixed

- **Timeline sub-item routes**: The GLPI 11 HL API v2 nests followups, tasks, solutions,
  validations and documents under a `Timeline/` path, not as direct sub-items.
  Correct routes: `Assistance/Ticket/{id}/Timeline/Followup`, `.../Timeline/Task`,
  `.../Timeline/Solution`, `.../Timeline/Validation`, `.../Timeline/Document`.
  Updated `_HLAPI_ROUTE_MAP` accordingly for `ITILFollowup`, `TicketTask`,
  `ITILSolution`, `TicketValidation` and `Document`.
- **`add_sub_item` no `{"input":...}` wrapper**: Sub-item creation in HL API v2
  requires the object body sent directly, same as `create_item`. Removed the legacy
  wrapper from both `GlpiOAuthClient` and `AsyncGlpiOAuthClient`.

### Notes

- **GLPI 11.0.5 known bug**: `DELETE /Assistance/Ticket/{id}` and
  `POST .../Timeline/Followup` return `ERROR_RIGHT_MISSING` regardless of profile
  permissions. Confirmed fixed in **GLPI 11.0.6**. Recommend upgrading.

---

## [1.4.2] – 2026-03-16

### Changed

- Version bump only — no code changes. Published to resolve a PyPI conflict
  where the `v1.4.1` release workflow failed mid-publish leaving the index
  in an inconsistent state.

---

## [1.4.1] – 2026-03-16

### Added

- **`_HLAPI_ROUTE_MAP`**: Complete route map for the GLPI 11 High-Level API (`/api.php`).
  The HL API uses namespaced paths instead of flat itemtypes. 35 itemtypes mapped across
  5 namespaces: `Assistance/`, `Assets/`, `Administration/`, `Management/`, `Dropdowns/`,
  `Knowledgebase/` and `Project/`.
- **`_hl_route(itemtype)`** helper: Resolves any GLPI itemtype to its correct HL API path.
  Falls back to the itemtype name as-is for unmapped types (plugins, custom assets).

### Changed

- **`GlpiOAuthClient` / `AsyncGlpiOAuthClient`** now accept `username` and `password`
  in the constructor. They are used automatically in `authenticate()` and token refresh,
  removing the need to pass credentials on every call.
- **`client_credentials` grant**: Documented as unsupported for the `api` scope in GLPI 11
  (only works for `inventory`). The `password` grant is the recommended method for scripts.
- **Update operations** now use `PATCH /{route}/{id}` instead of `PUT` — GLPI 11 HL API
  only accepts `GET`, `PATCH`, `DELETE` on individual resources.
- **Create operations** now send the object directly as the JSON body (no `{"input": ...}`
  wrapper) — HL API v2 does not use the legacy input wrapper.
- **Delete operations** now use `DELETE /{route}/{id}` with no request body.

### Fixed

- **`__getattr__` recursion bug** in both OAuth clients: accessing `api.ticket` triggered
  recursive `__getattr__` calls when `_proxies` was not yet in `__dict__`, causing the proxy
  to be created with a corrupted session reference. The `Authorization: Bearer` header was
  never sent, resulting in `ERROR_UNAUTHENTICATED` on every request after `authenticate()`.
  Fixed by using `object.__getattribute__` to access `_proxies` safely.
- **`Content-Type: application/json` on GET requests**: GLPI 11 interprets this header as
  requiring a JSON body, returning `"Cuerpo JSON inválido"` on GET requests that have no
  body. Fixed by only including `Content-Type` when there is a JSON payload.
- **Token endpoint**: Fixed `_token_url` construction when the base URL included
  `/api.php/v2.2` — the token endpoint is always `/api.php/token` regardless of API version.

---

## [1.4.0] – 2026-03-16

### Added

- **`_HLAPI_ROUTE_MAP`** (initial version): First namespace-aware route map for the GLPI 11
  High-Level API. Covered core itemtypes: `Assistance/Ticket`, `Assets/Computer`,
  `Administration/User`, etc.
- **`_hl_route(itemtype)`** helper introduced to resolve itemtypes to their HL API paths.

### Changed

- **CRUD operations adapted for HL API v2 semantics**:
  - `create_item`: body sent directly without `{"input": ...}` wrapper.
  - `update_item`: uses `PATCH /{route}/{id}` with ID extracted from input dict.
  - `delete_item`: uses `DELETE /{route}/{id}` with no request body.

---

## [1.3.9] – 2026-03-16

### Added

- **`_HLAPI_ROUTE_MAP`** (preliminary): Initial route map covering `Assistance/Ticket`,
  `Assets/Computer`, `Administration/User`, `Management/Contract` and a subset of other
  common itemtypes, derived from the GLPI 11 Swagger endpoint list.

---

## [1.3.8] – 2026-03-16

### Fixed

- **`Content-Type: application/json` on GET requests**: `_auth_headers()` previously
  included `Content-Type` on every request. GLPI 11 interprets this header as requiring
  a valid JSON body, returning `"Cuerpo JSON inválido"` (400) on GET requests with no body.
  Fixed with a `with_content_type` flag — only sent when a JSON payload is present.

---

## [1.3.7] – 2026-03-16

### Fixed

- **Token URL construction**: `_token_url` now always resolves to `/api.php/token`
  regardless of what the base URL contains. Passing a URL with `/api.php/v2.2` no longer
  causes double-path issues on the token and API endpoints.

---

## [1.3.6] – 2026-03-16

### Changed

- **`GlpiOAuthClient` / `AsyncGlpiOAuthClient`** ahora aceptan `username` y `password` en el constructor. Estos se usan automáticamente en `authenticate()` y en re-autenticaciones (`_ensure_token`), evitando tener que pasarlos en cada llamada.
- **`client_credentials` grant documentado como no soportado** para el scope `api` en GLPI 11 (solo funciona para `inventory`). El grant recomendado es `password`.

### Fixed

- Re-autenticación automática (`_ensure_token`) fallaba silenciosamente cuando no se pasaban username/password en `authenticate()` inicial.

---

## [1.3.5] – 2026-03-16

### Fixed

- **`GlpiOAuthClient` / `AsyncGlpiOAuthClient` — `__getattr__` recursion bug:**
  Accessing `api.ticket` (o cualquier proxy) disparaba recursión en `__getattr__`
  cuando `_proxies` no existía aún en `__dict__`, dejando el proxy sin sesión válida.
  El header `Authorization: Bearer` nunca se enviaba → `ERROR_UNAUTHENTICATED`.
  Fix: usar `object.__getattribute__` para acceder a `_proxies` de forma segura.

---

## [1.3.4] – 2026-03-12

### Changed

- **GLPI compatibility clarified across all docs:** The legacy REST API (`/apirest.php`)
  supports **GLPI ≥ 9.1** (tested on 9.x, 10.x and 11.x), not just GLPI 11 as previously
  documented. Confirmed working on GLPI 10.0.19.
- **OAuth2 scope made explicit:** All documentation pages now clearly state that
  `GlpiOAuthClient` / `AsyncGlpiOAuthClient` require **GLPI 11+**. An admonition warning
  was added to the OAuth2 guide.
- Updated `README.md` — requirements table now shows `GLPI ≥ 9.1`, examples use
  `GLPIVersion('10.0.19')`, compatibility note added.
- Updated `setup.cfg` description to `GLPI REST API (9.1+, 10.x, 11.x)`.
- Updated `mkdocs.yml` site description.
- Updated `docs/index.md` — added GLPI compatibility table.
- Updated `docs/guides/installation.md` — added per-client compatibility table,
  version bumped to 1.3.4.
- Updated `docs/guides/authentication.md` and `docs/guides/oauth2.md` — GLPI version
  requirements made explicit throughout.

---

## [1.3.3] – 2026-03-12

### Fixed

- **Version detection:** `cfg_glpi.version` is the correct key in GLPI 10.x — not `glpi_version`.
  The version property now probes `cfg_glpi.version` → `cfg_glpi.glpi_version` → `glpi_version`
  → `getFullSession` fallback, making it robust across GLPI 9.x / 10.x / 11.x.
- **HTTP 206 Partial Content not accepted:** GLPI returns 206 (not 200) for paginated list
  responses. `_raise_for_glpi_error` previously treated 206 as an error, causing `get_all`
  and `get_all_pages` to raise `GlpiAPIError` with the first ticket as the "error message".
  Fixed in `api.py` and `oauth.py`.

### Changed

- **GLPI compatibility clarified:** The legacy REST API (`/apirest.php`) works with
  **GLPI 9.1 and above** (not just 11.x as previously documented). Confirmed working
  on GLPI 10.0.19. OAuth2 (`/api.php`) remains GLPI 11+ only.
- Updated `README.md`, `setup.cfg`, `mkdocs.yml` and all documentation pages to reflect
  `GLPI ≥ 9.1` support for the legacy API clients.

---

## [1.3.0] – 2026-03-12

### Added

- **MkDocs documentation site** — full documentation published to GitHub Pages at
  `https://giovanny07.github.io/python-glpi-utils/`, built with
  [MkDocs Material](https://squidfunk.github.io/mkdocs-material/) and
  [mkdocstrings](https://mkdocstrings.github.io/):
  - Getting Started guides: Installation, Quick Start, Authentication.
  - How-to guides: CRUD Operations, Auto-pagination, OAuth2, Error Handling, Logging.
  - Full API Reference auto-generated from docstrings: `GlpiAPI`, `AsyncGlpiAPI`,
    `GlpiOAuthClient`, `AsyncGlpiOAuthClient`, exceptions, `GLPIVersion`, logger utilities.
- **`CONTRIBUTING.md`** — contributing guide covering development setup, running tests,
  code style (Ruff + mypy), PR workflow, commit message format, and bug reporting.
- **GitHub Actions `docs.yaml` workflow** — automatically deploys the MkDocs site to
  GitHub Pages on every push to `main`.
- **GitHub Actions `release.yaml` workflow** — automatically builds and publishes to PyPI
  when a `v*.*.*` tag is pushed. Requires `PYPI_API_TOKEN` secret in repository settings.
- **`mkdocs.yml`** — MkDocs configuration with Material theme, dark/light toggle,
  navigation tabs, search, and `mkdocstrings` plugin for API auto-documentation.

### Fixed

- **CI: `aiohttp` not installed in test runner** — changed `pip install -e .` to
  `pip install -e ".[async]"` in `.github/workflows/tests.yaml`. This caused all
  async tests (`AsyncGlpiAPI`, `AsyncGlpiOAuthClient`) to fail on the GitHub Actions
  runner despite passing locally. All 262 tests now pass on Python 3.9 – 3.13.

### Changed

- `requirements-dev.txt` — added MkDocs dependencies:
  `mkdocs`, `mkdocs-material`, `mkdocstrings[python]`, `mkdocs-autorefs`.
- `setup.cfg` `[dev]` extras — same MkDocs dependencies added for `pip install -e ".[dev]"`.

---

## [1.2.0] – 2025-03-01

### Added

- **Auto-pagination (`get_all_pages` / `iter_pages`)** — both sync and async clients now expose two new methods:
  - `get_all_pages(itemtype, page_size=50, **kwargs)` — fetches every item across all pages and returns a flat list. Uses the `Content-Range` response header from GLPI to know the total, with a partial-page fallback for servers that omit the header.
  - `iter_pages(itemtype, page_size=50, **kwargs)` — memory-efficient generator/async generator that yields one page at a time.
  - Both methods are also available on all `ItemProxy` / `AsyncItemProxy` objects: `api.ticket.get_all_pages()`, `api.computer.iter_pages(page_size=100)`, etc.
- **`glpi_utils.logger` module** — new logging utilities:
  - `SensitiveFilter` — `logging.Filter` that masks passwords, tokens, session IDs and Authorization headers before they reach any log handler. Attached automatically to the `glpi_utils.api` and `glpi_utils.aio` loggers.
  - `EmptyHandler` — silent no-op handler so the library never emits output by default.
  - `mask_secret(value)` — helper that reveals only the first/last 4 characters of a secret.
  - `hide_sensitive(data)` — recursively sanitizes dicts, lists and tuples.
- **`GlpiOAuthClient`** — new synchronous client for the GLPI 11 **High-level API** (`/api.php`):
  - OAuth2 `client_credentials` grant (service accounts, automation).
  - OAuth2 `password` grant (username + password).
  - Automatic token refresh — re-authenticates transparently when the Bearer token expires.
  - Full CRUD + sub-items + pagination (`get_all_pages`, `iter_pages`) — identical interface to `GlpiAPI`.
  - Environment variable support: `GLPI_OAUTH_CLIENT_ID`, `GLPI_OAUTH_CLIENT_SECRET`, `GLPI_OAUTH_USERNAME`, `GLPI_OAUTH_PASSWORD`.
- **`AsyncGlpiOAuthClient`** — async counterpart to `GlpiOAuthClient`, powered by `aiohttp`.
- **`glpi_utils.api._parse_content_range`** — internal helper that parses GLPI's `Content-Range: 0-49/1337` header.

### Changed

- `glpi_utils.api.get_all_items` docstring updated to mention `get_all_pages` as the preferred method for full dataset retrieval.
- `glpi_utils.aio.AsyncGlpiAPI._request` now delegates to `_request_with_headers` (DRY refactor).
- `glpi_utils/_resource.py` — `ItemProxy` and `AsyncItemProxy` now expose `get_all_pages` and `iter_pages`.
- `glpi_utils/__init__.py` — exports `GlpiOAuthClient`, `AsyncGlpiOAuthClient`, `SensitiveFilter`, `EmptyHandler`.

### Tests

- Added 102 new tests across three new test modules (262 total, up from 160):
  - `tests/test_pagination.py` — 19 tests.
  - `tests/test_logger.py` — 22 tests.
  - `tests/test_oauth.py` — 61 tests.

---

## [1.1.0] – 2025-01-15

### Added

- `tests/__init__.py` — package marker for consistent test discovery across tools and CI.
- `tests/common.py` — shared helpers (`mock_response`, `make_api`).
- `tests/test_version.py` — 22 tests for `GLPIVersion`.
- `tests/test_api.py` — comprehensive sync API tests (init, auth, errors, version, CRUD, sub-items, session, ItemProxy).
- `tests/test_aioapi.py` — full async client coverage with `pytest-asyncio`.
- `tests/test_exceptions.py` — exception hierarchy, attributes, repr, str.

### Changed

- `setup.cfg`: added `asyncio_mode = auto` and `asyncio_default_fixture_loop_scope = function`.

### Fixed

- Replaced `X | None` syntax (Python 3.10+) with `Optional[X]` for Python 3.9 compatibility across all modules.

---

## [1.0.0] – 2025-01-01

### Added

- **`GlpiAPI`** — synchronous client for the GLPI 11 legacy REST API (`/apirest.php`).
- **`AsyncGlpiAPI`** — asynchronous client powered by `aiohttp`.
- Fluent item-type accessors: `api.ticket`, `api.computer`, `api.user`, … and `api.item("AnyItemtype")`.
- **`GLPIVersion`** — comparable version wrapper with rich comparisons.
- Full exception hierarchy: `GlpiError`, `GlpiAPIError`, `GlpiAuthError`, `GlpiNotFoundError`, `GlpiPermissionError`, `GlpiConnectionError`.
- Authentication: username/password, personal user token, environment variables.
- CRUD operations, sub-item operations, session utilities, document upload.
- Context-manager support for sync and async clients.
- GitHub Actions CI across Python 3.9 → 3.13.
