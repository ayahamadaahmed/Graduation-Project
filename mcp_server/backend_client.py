from __future__ import annotations

import logging
import re
import time

from typing import Any

import httpx
from datetime import date as dt_date, time as dt_time
from mcp_server.ids import EntityId, parse_entity_id
from mcp_server.config import (
    get_mcp_settings,
)
from mcp_server.backend_credentials import backend_credential_headers
from mcp_server.discovery_filters import public_filters


logger = logging.getLogger(
    "uvicorn.error"
)


TENANT_PATTERN = re.compile(
    r"^[A-Za-z0-9]"
    r"[A-Za-z0-9._-]{0,63}$"
)


class BackendClient:
    """
    Persistent HTTP client used by MCP tools.

    Architecture:

        MCP Tool
            ↓
        BackendClient
            ↓
        FastAPI Backend
            ↓
        SQL Server

    Important:

    - HTTP connection pooling is shared.
    - Tenant identity is NOT stored globally.
    - tenant_id is supplied per request.
    - The AsyncClient is created once during
      MCP startup and closed during shutdown.
    """

    def __init__(
        self,
    ) -> None:

        settings = (
            get_mcp_settings()
        )

        self.base_url = (
            settings.backend_base_url.rstrip(
                "/"
            )
        )

        self.timeout = (
            settings.request_timeout
        )

        self._client: (
            httpx.AsyncClient
            | None
        ) = None

    # ========================================================
    # Lifecycle
    # ========================================================

    async def start(
        self,
    ) -> None:

        if self._client is not None:
            return

        timeout = (
            httpx.Timeout(
                self.timeout,
                connect=5.0,
            )
        )

        self._client = (
            httpx.AsyncClient(
                timeout=timeout,
                trust_env=False,
                # The server closes idle keep-alive connections after a few
                # seconds (uvicorn: 5). A pooled connection older than that
                # fails on its first use, so expire ours earlier.
                limits=httpx.Limits(
                    max_connections=20,
                    max_keepalive_connections=10,
                    keepalive_expiry=2.0,
                ),
            )
        )

        logger.info(
            "backend_http_client_started"
        )

    async def warmup(
        self,
    ) -> bool:
        """
        Warm the persistent Backend HTTP connection
        using the lightweight liveness endpoint.

        Best-effort only:
        MCP startup must not fail if the Backend
        is temporarily unavailable.
        """

        client = (
            self._require_client()
        )

        started = (
            time.perf_counter()
        )

        url = (
            f"{self.base_url}"
            "/health/live"
        )

        try:

            response = await (
                client.get(
                    url,
                )
            )

            response.raise_for_status()

            elapsed_ms = (
                time.perf_counter()
                - started
            ) * 1000

            logger.info(
                "backend_http_warmup "
                "elapsed_ms=%.2f "
                "status=success",
                elapsed_ms,
            )

            return True

        except httpx.HTTPError as exc:

            elapsed_ms = (
                time.perf_counter()
                - started
            ) * 1000

            logger.warning(
                "backend_http_warmup "
                "elapsed_ms=%.2f "
                "status=failed "
                "error_type=%s",
                elapsed_ms,
                type(exc).__name__,
            )

            return False    

    async def close(
        self,
    ) -> None:

        client = (
            self._client
        )

        if client is None:
            return

        self._client = None

        await (
            client.aclose()
        )

        logger.info(
            "backend_http_client_closed"
        )

    # ========================================================
    # Client access
    # ========================================================

    def _require_client(
        self,
    ) -> httpx.AsyncClient:

        client = (
            self._client
        )

        if client is None:

            raise RuntimeError(
                "BackendClient has not been started."
            )

        return client

    # ========================================================
    # Tenant validation
    # ========================================================

    @staticmethod
    def _validate_tenant_id(
        tenant_id: str,
    ) -> str:

        value = (
            str(
                tenant_id
            )
            .strip()
        )

        if not TENANT_PATTERN.fullmatch(
            value
        ):

            raise RuntimeError(
                "Invalid tenant identity "
                "for Backend request."
            )

        return value

    # ========================================================
    # Headers
    # ========================================================

    def _build_headers(
        self,
        *,
        tenant_id: str,
        idempotency_key: (
            str
            | None
        ) = None,
    ) -> dict[str, str]:

        validated_tenant = (
            self._validate_tenant_id(
                tenant_id
            )
        )

        headers = {
            "X-Tenant-ID":
                validated_tenant,

            "Accept":
                "application/json",
        }

        if idempotency_key:

            headers[
                "Idempotency-Key"
            ] = (
                idempotency_key
            )

        return headers


    async def list_public_providers(
        self,
        *,
        org_type: str,
        sector_type: str | None = None,
        location: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Public provider discovery.

        No tenant header.
        No patient data.
        No booking operations.
        """

        normalized_type = org_type.strip().lower()

        if normalized_type not in {
            "clinic",
            "hospital",
            "medical_center",
            "diagnostic_lab",
        }:
            raise ValueError(
                "Unsupported public provider type."
            )

        # validated BEFORE the request (a bad filter is a ValueError, not "invalid response")
        filters = public_filters(sector_type, location)

        client = self._require_client()

        try:
            response = await client.get(
                f"{self.base_url}/api/v1/public/providers",
                params={
                    "org_type": normalized_type,
                    **filters,
                },
                headers={"Accept": "application/json"},
            )

            response.raise_for_status()
            result = response.json()

        except httpx.HTTPStatusError as exc:
            self._raise_backend_error(exc.response)
            raise

        except httpx.RequestError as exc:
            raise RuntimeError(
                "Public provider discovery unavailable."
            ) from exc

        except ValueError as exc:
            raise RuntimeError(
                "Invalid public provider response."
            ) from exc

        if not isinstance(result, list):
            raise RuntimeError(
                "Expected a public provider list."
            )

        if not all(
            isinstance(item, dict)
            for item in result
        ):
            raise RuntimeError(
                "Invalid public provider record."
            )

        return result    

    
    async def list_public_provider_branches(
        self,
        *,
        provider_id: EntityId | str,
    ) -> list[dict[str, Any]]:
        """
        Stage 3E: the active branches of one verified public provider (GET /api/v1/public/providers/{id}/branches, the existing
        public read-only route). The provider id is a whole number, checked before any request. No tenant header, no patient data.
        """
        pid = parse_entity_id(provider_id, "provider_id")

        client = self._require_client()

        try:
            response = await client.get(
                f"{self.base_url}/api/v1/public/providers/{pid}/branches",
                headers={"Accept": "application/json"},
            )
        except httpx.RequestError as exc:
            raise RuntimeError(
                "Public branch list unavailable."
            ) from exc

        if response.is_error:
            self._raise_backend_error(response)

        try:
            results = response.json()
        except ValueError as exc:
            raise RuntimeError(
                "Invalid public branch response."
            ) from exc

        if not isinstance(results, list) or not all(isinstance(item, dict) for item in results):
            raise RuntimeError(
                "Expected a public branch list."
            )

        return results

    async def search_public_lab_slots(
        self,
        *,
        provider_id: EntityId | str,
        branch_id: EntityId | str,
        slot_date: dt_date,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """
        Stage 3F-lab: the times with a free place at ONE branch of a verified public laboratory on one day
        (GET /api/v1/public/labs/slots, read-only, anonymous). The ids are whole numbers, checked before any request. No tenant header,
        no patient data, nothing reserved.
        """
        if not 1 <= limit <= 50:
            raise ValueError("Invalid slot search limit.")
        pid = parse_entity_id(provider_id, "provider_id")
        bid = parse_entity_id(branch_id, "branch_id")
        client = self._require_client()
        try:
            response = await client.get(
                f"{self.base_url}/api/v1/public/labs/slots",
                params={"provider_id": pid, "branch_id": bid, "slot_date": slot_date.isoformat(), "limit": limit},
                headers={"Accept": "application/json"},
            )
        except httpx.RequestError as exc:
            raise RuntimeError("Public laboratory availability unavailable.") from exc
        if response.is_error:
            self._raise_backend_error(response)
        try:
            results = response.json()
        except ValueError as exc:
            raise RuntimeError("Invalid public laboratory availability response.") from exc
        if not isinstance(results, list) or not all(isinstance(item, dict) for item in results):
            raise RuntimeError("Expected a public laboratory availability list.")
        return results

    async def search_public_services(
        self,
        *,
        query: str | None = None,
        limit: int = 20,
        sector_type: str | None = None,
        location: str | None = None,
        provider_id: EntityId | str | None = None,
    ) -> list[dict[str, Any]]:
        """Stage 3D: provider_id (a whole number, checked before any request) keeps the search inside one provider; with it the query may
        be left out. Without provider_id the request is exactly the one it was before."""

        provider_scope: dict[str, str] = {}

        if provider_id is not None:
            provider_scope["provider_id"] = str(
                parse_entity_id(provider_id, "provider_id")
            )

        term = (query or "").strip()

        if (term or not provider_scope) and not 2 <= len(term) <= 100:
            raise ValueError("Invalid service query.")

        if not 1 <= limit <= 50:
            raise ValueError("Invalid result limit.")

        client = self._require_client()

        try:
            response = await client.get(
                f"{self.base_url}/api/v1/public/services/search",
                params={
                    **({"query": term} if term else {}),
                    "limit": limit,
                    **public_filters(sector_type, location),
                    **provider_scope,
                },
                headers={
                    "Accept": "application/json",
                },
            )

        except httpx.RequestError as exc:
            raise RuntimeError(
                "Public service search unavailable."
            ) from exc

        if response.is_error:
            self._raise_backend_error(response)

        try:
            results = response.json()
        except ValueError as exc:
            raise RuntimeError(
                "Invalid public service response."
            ) from exc

        if not isinstance(results, list):
            raise RuntimeError(
                "Expected public service list."
            )

        if not all(
            isinstance(item, dict)
            for item in results
        ):
            raise RuntimeError(
                "Invalid public service record."
            )

        return results

    async def search_public_doctors(
        self,
        *,
        specialty: str | None = None,
        doctor_name: str | None = None,
        service_query: str | None = None,
        limit: int = 20,
        sector_type: str | None = None,
        location: str | None = None,
        provider_id: EntityId | str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Public cross-provider doctor search.

        No patient data or booking operations.

        Stage 3A: provider_id (a whole number) keeps the search inside one provider.
        It is checked here before any request is sent and is sent only when
        set, so a search without it is the same request as before.
        """

        filters = {
            "specialty": specialty,
            "doctor_name": doctor_name,
            "service_query": service_query,
        }

        normalized = {
            key: value.strip()
            for key, value in filters.items()
            if value is not None and value.strip()
        }

        provider_scope: dict[str, str] = {}

        if provider_id is not None:
            provider_scope["provider_id"] = str(
                parse_entity_id(provider_id, "provider_id")
            )

        if not normalized and not provider_scope:
            raise ValueError(
                "At least one doctor search filter is required."
            )

        if any(
            len(value) > 100
            for value in normalized.values()
        ):
            raise ValueError(
                "Doctor search filters must not exceed 100 characters."
            )

        if not 1 <= limit <= 50:
            raise ValueError(
                "limit must be between 1 and 50."
            )

        client = self._require_client()

        try:
            response = await client.get(
                f"{self.base_url}/api/v1/public/doctors/search",
                params={
                    **normalized,
                    "limit": limit,
                    **public_filters(sector_type, location),
                    **provider_scope,
                },
                headers={
                    "Accept": "application/json",
                },
            )

        except httpx.RequestError as exc:
            raise RuntimeError(
                "Public doctor search unavailable."
            ) from exc

        if response.is_error:
            self._raise_backend_error(response)

        try:
            results = response.json()

        except ValueError as exc:
            raise RuntimeError(
                "Invalid public doctor search response."
            ) from exc

        if not isinstance(results, list):
            raise RuntimeError(
                "Expected a list of public doctor records."
            )

        if not all(
            isinstance(item, dict)
            for item in results
        ):
            raise RuntimeError(
                "Invalid public doctor record."
            )

        return results

    async def search_public_doctor_slots(
        self,
        *,
        provider_id: EntityId,
        doctor_id: EntityId,
        branch_id: EntityId,
        service_id: EntityId,
        slot_date: dt_date,
        start_from: dt_time | None = None,
        start_until: dt_time | None = None,
        limit: int = 20,
        consultation_mode: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Public read-only doctor availability.

        Uses the backend as the source of truth.
        No tenant header or patient information.
        GA-1: consultation_mode in_person / online keeps only that visit mode.
        """

        if not 1 <= limit <= 50:
            raise ValueError("Invalid slot search limit.")

        if consultation_mode not in (None, "in_person", "online"):
            raise ValueError("Invalid consultation mode.")

        params = {
            "provider_id": str(parse_entity_id(provider_id, "provider_id")),
            "doctor_id": str(parse_entity_id(doctor_id, "doctor_id")),
            "branch_id": str(parse_entity_id(branch_id, "branch_id")),
            "service_id": str(parse_entity_id(service_id, "service_id")),
            "slot_date": slot_date.isoformat(),
            "limit": limit,
        }

        if start_from is not None:
            params["start_from"] = start_from.isoformat()

        if start_until is not None:
            params["start_until"] = start_until.isoformat()

        if consultation_mode is not None:
            params["consultation_mode"] = consultation_mode

        client = self._require_client()

        # A read-only GET: one more attempt is safe after a connection-level
        # failure (a stale pooled connection, a reset). A timeout is not retried.
        retryable = (
            httpx.RemoteProtocolError,
            httpx.ReadError,
            httpx.WriteError,
            httpx.ConnectError,
            httpx.ConnectTimeout,
            httpx.PoolTimeout,
        )

        response = None

        for attempt in (1, 2):

            try:
                response = await client.get(
                    f"{self.base_url}/api/v1/public/doctors/slots",
                    params=params,
                    headers={
                        "Accept": "application/json",
                    },
                )
                break

            except httpx.RequestError as exc:

                logger.warning(
                    "backend_availability_request_failed "
                    "attempt=%d error_type=%s",
                    attempt,
                    type(exc).__name__,
                )

                if attempt == 2 or not isinstance(exc, retryable):
                    raise RuntimeError(
                        "Public doctor availability unavailable."
                    ) from exc

        if response.is_error:
            # The status only (never the body): it tells a rejected request from a failing backend.
            logger.warning(
                "backend_availability_http_error status=%d",
                response.status_code,
            )
            self._raise_backend_error(response)

        try:
            results = response.json()

        except ValueError as exc:
            raise RuntimeError(
                "Invalid public availability response."
            ) from exc

        if (
            not isinstance(results, list)
            or not all(
                isinstance(item, dict)
                for item in results
            )
        ):
            raise RuntimeError(
                "Expected a list of public availability records."
            )

        return results

    # ========================================================
    # Request
    # ========================================================

    async def request(
        self,
        *,
        tenant_id: str,
        method: str,
        path: str,
        json: (
            dict[str, Any]
            | None
        ) = None,
        params: (
            dict[str, Any]
            | None
        ) = None,
        idempotency_key: (
            str
            | None
        ) = None,
    ) -> (
        dict[str, Any]
        | list[Any]
    ):

        client = (
            self._require_client()
        )

        url = (
            f"{self.base_url}"
            f"{path}"
        )

        total_started_at = (
            time.perf_counter()
        )

        # ====================================================
        # Headers
        # ====================================================

        headers_started_at = (
            time.perf_counter()
        )

        headers = (
            self._build_headers(
                tenant_id=tenant_id,
                idempotency_key=(
                    idempotency_key
                ),
            )
        )

        # P2-06 / F2: the service token (and, for patient operations, the verified-patient credential) the backend requires.
        # Raises BackendCredentialError BEFORE any request is made when the call is not allowed or the credential is missing.
        headers.update(
            backend_credential_headers(
                tenant_id=tenant_id,
                method=method,
                path=path,
            )
        )

        headers_ms = (
            (
                time.perf_counter()
                - headers_started_at
            )
            * 1000
        )

        # ====================================================
        # HTTP
        # ====================================================

        request_started_at = (
            time.perf_counter()
        )

        try:

            response = await (
                client.request(
                    method=method,
                    url=url,
                    headers=headers,
                    json=json,
                    params=params,
                )
            )

        except httpx.ConnectError as exc:

            raise RuntimeError(
                "Cannot connect to Backend at "
                f"{url}"
            ) from exc

        except httpx.ReadTimeout as exc:

            raise RuntimeError(
                "Backend timed out while "
                "processing "
                f"{method} {path}"
            ) from exc

        except httpx.TimeoutException as exc:

            raise RuntimeError(
                "Backend request timed out for "
                f"{method} {path}"
            ) from exc

        except httpx.HTTPError as exc:

            raise RuntimeError(
                "HTTP communication error while "
                "calling "
                f"{method} {path}: {exc}"
            ) from exc

        request_ms = (
            (
                time.perf_counter()
                - request_started_at
            )
            * 1000
        )

        # ====================================================
        # Success
        # ====================================================

        if response.is_success:

            if not response.content:

                total_ms = (
                    (
                        time.perf_counter()
                        - total_started_at
                    )
                    * 1000
                )

                logger.info(
                    "backend_http_timing "
                    "method=%s "
                    "path=%s "
                    "headers_ms=%.2f "
                    "request_ms=%.2f "
                    "json_ms=0.00 "
                    "total_ms=%.2f "
                    "status_code=%d",
                    method,
                    path,
                    headers_ms,
                    request_ms,
                    total_ms,
                    response.status_code,
                )

                return {
                    "ok": True,
                }

            # ================================================
            # JSON parsing
            # ================================================

            json_started_at = (
                time.perf_counter()
            )

            try:

                payload = (
                    response.json()
                )

            except ValueError as exc:

                raise RuntimeError(
                    "Backend returned successful "
                    "response with invalid JSON."
                ) from exc

            json_ms = (
                (
                    time.perf_counter()
                    - json_started_at
                )
                * 1000
            )

            total_ms = (
                (
                    time.perf_counter()
                    - total_started_at
                )
                * 1000
            )

            logger.info(
                "backend_http_timing "
                "method=%s "
                "path=%s "
                "headers_ms=%.2f "
                "request_ms=%.2f "
                "json_ms=%.2f "
                "total_ms=%.2f "
                "status_code=%d",
                method,
                path,
                headers_ms,
                request_ms,
                json_ms,
                total_ms,
                response.status_code,
            )

            return payload

        # ====================================================
        # Backend error
        # ====================================================

        self._raise_backend_error(
            response
        )

    # ========================================================
    # Backend errors
    # ========================================================

    @staticmethod
    def _raise_backend_error(
        response: httpx.Response,
    ) -> None:

        try:

            payload = (
                response.json()
            )

        except ValueError:

            payload = {}

        detail = (
            payload.get(
                "detail",
                {},
            )
            if isinstance(
                payload,
                dict,
            )
            else {}
        )

        if isinstance(
            detail,
            list,
        ):

            # A request-validation error (422) repeats the submitted values, which can be a
            # national ID, a phone or a one-time code. Keep the field names only.
            places = [
                [str(part) for part in item.get("loc", [])]
                for item in detail
                if isinstance(item, dict)
            ]

            fields = sorted(
                {
                    ".".join(
                        place[1:]
                        if place[:1] in (["body"], ["query"], ["path"], ["header"])
                        else place
                    )
                    for place in places
                }
                - {""}
            )

            detail = {
                "message": (
                    "Invalid request value: "
                    + (", ".join(fields) or "body")
                    + "."
                ),
            }

        if isinstance(
            detail,
            dict,
        ):

            code = (
                detail.get(
                    "code",
                    "BACKEND_ERROR",
                )
            )

            message = (
                detail.get(
                    "message",
                    "Backend request failed.",
                )
            )

        else:

            code = (
                "BACKEND_ERROR"
            )

            message = (
                str(
                    detail
                )
            )

        raise RuntimeError(
            f"{code}: {message} "
            f"(HTTP {response.status_code})"
        )


# ============================================================
# Shared process-level client
#
# Connection pool is shared.
# Tenant identity remains request-scoped.
# ============================================================

backend_client = (
    BackendClient()
)
