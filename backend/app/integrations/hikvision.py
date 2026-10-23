"""Device transports and the documented, read-only Artemis query client.

The mock never contacts physical equipment. Artemis queries are HTTPS POSTs,
but are only enabled with an injected authenticator because the supplied
catalog does not specify its authenticationMode=1 signing procedure.
"""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import RLock
from typing import Any, Literal, Protocol
from urllib.parse import urlparse
from uuid import uuid4

import httpx

from app.config import settings
from app.integrations.smartcampus import SmartCampusAdapter


class HikCentralIntegrationError(RuntimeError):
    """Base error for unavailable or invalid Artemis integrations."""


class HikCentralNotConfigured(HikCentralIntegrationError):
    """Required endpoint, user, or verified authentication provider is absent."""


class HikCentralApiError(HikCentralIntegrationError):
    """Artemis HTTP or response-envelope error."""


AuthHeaderProvider = Callable[[str, bytes], Mapping[str, str]]


READ_ONLY_ARTEMIS_ENDPOINTS = frozenset({
    "/api/pms/v1/crossRecords/page",
    "/api/resource/v1/vehicle/vehicleList",
    "/api/resource/v1/vehicle/advance/vehicleList",
    "/api/resource/v1/vehicle/indexCode/vehicleInfo",
    "/api/vehicle/v1/parkinglot/list",
    "/api/vehicle/v1/floor/list",
    "/api/vehicle/v1/floor/overview",
    "/api/vehicle/v1/floor/parkingspace/status",
    "/api/vehicle/v1/parkingspace/record",
    "/api/vehicle/v1/parkinglot/passageway/record",
    "/api/resource/v1/acsDevice/acsDeviceList",
    "/api/resource/v1/acsDevice/advance/acsDeviceList",
    "/api/resource/v1/acsDoor/acsDoorList",
    "/api/resource/v1/acsDoor/advance/acsDoorList",
    "/api/resource/v1/acsDoor/indexCode/acsDoorInfo",
    "/api/acs/v1/door/events",
    "/api/eventService/v1/eventRecords/page",
})


class ArtemisReadOnlyClient:
    """Allowlisted Artemis read calls. No mutating endpoint can be called here."""

    def __init__(self, base_url: str | None, user_id: str | None,
                 auth_header_provider: AuthHeaderProvider | None = None, *,
                 timeout: float = 10.0, client: httpx.Client | None = None) -> None:
        self.base_url = base_url.rstrip("/") if base_url else None
        self.user_id = user_id.strip() if user_id else None
        self.auth_header_provider = auth_header_provider
        self._client = client
        self._timeout = timeout

    @property
    def configured(self) -> bool:
        return bool(self.base_url and urlparse(self.base_url).scheme == "https"
                    and self.user_id and self.auth_header_provider)

    @property
    def missing_configuration(self) -> list[str]:
        missing = []
        if not self.base_url or urlparse(self.base_url).scheme != "https":
            missing.append("HTTPS base URL")
        if not self.user_id:
            missing.append("read-only technical userId")
        if self.auth_header_provider is None:
            missing.append("authenticationMode=1 provider verified with UCT")
        return missing

    def _post_read(self, path: str, body: Mapping[str, Any]) -> dict[str, Any]:
        if path not in READ_ONLY_ARTEMIS_ENDPOINTS:
            raise HikCentralIntegrationError("Artemis endpoint is not in the read-only allowlist")
        if not self.configured:
            raise HikCentralNotConfigured(
                "Artemis reads require an HTTPS base URL, technical userId, and verified auth provider"
            )
        assert self.base_url is not None and self.user_id is not None
        parsed = urlparse(self.base_url)
        if parsed.scheme != "https" or not parsed.netloc:
            raise HikCentralNotConfigured("Artemis base URL must use HTTPS")
        payload = json.dumps(dict(body), separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        assert self.auth_header_provider is not None
        auth_headers = dict(self.auth_header_provider(path, payload))
        if any(key.lower() in {"userid", "content-type", "host", "content-length"} for key in auth_headers):
            raise HikCentralIntegrationError("Auth provider attempted to override a protected header")
        headers = {"userId": self.user_id, "Content-Type": "application/json", **auth_headers}
        client = self._client or httpx.Client(base_url=f"{self.base_url}/", timeout=self._timeout)
        close_client = self._client is None
        try:
            response = client.post(path.lstrip("/"), content=payload, headers=headers)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise HikCentralApiError("Artemis read request failed") from exc
        finally:
            if close_client:
                client.close()
        try:
            result = response.json()
        except ValueError as exc:
            raise HikCentralApiError("Artemis returned non-JSON content") from exc
        if not isinstance(result, dict):
            raise HikCentralApiError("Artemis response must be a JSON object")
        code = result.get("code")
        if code is not None and str(code) != "0":
            raise HikCentralApiError(f"Artemis rejected read request (code={code})")
        if "data" not in result:
            raise HikCentralApiError("Artemis response is missing the documented data field")
        return result

    @staticmethod
    def _page(page_no: int, page_size: int) -> None:
        if page_no < 1 or page_size < 1 or page_size > 500:
            raise ValueError("Artemis pagination must use page >= 1 and page size 1..500")

    def vehicle_passages(self, *, plate_no: str | None = None,
                         camera_index_code: str | None = None,
                         start_time: str | None = None, end_time: str | None = None,
                         page_no: int = 1, page_size: int = 50) -> dict[str, Any]:
        self._page(page_no, page_size)
        body: dict[str, Any] = {"pageNo": page_no, "pageSize": page_size}
        for key, value in (("plateNo", plate_no), ("cameraIndexCode", camera_index_code),
                           ("startTime", start_time), ("endTime", end_time)):
            if value is not None:
                body[key] = value
        return self._post_read("/api/pms/v1/crossRecords/page", body)

    def vehicles(self, *, plate_no: str | None = None,
                 vehicle_group_index_code: str | None = None,
                 page_no: int = 1, page_size: int = 50) -> dict[str, Any]:
        self._page(page_no, page_size)
        body: dict[str, Any] = {"pageNo": page_no, "pageSize": page_size}
        if plate_no is not None:
            body["plateNo"] = plate_no
        if vehicle_group_index_code is not None:
            body["vehicleGroupIndexCode"] = vehicle_group_index_code
        path = "/api/resource/v1/vehicle/advance/vehicleList" if plate_no or vehicle_group_index_code else "/api/resource/v1/vehicle/vehicleList"
        return self._post_read(path, body)

    def vehicle(self, vehicle_index_code: str) -> dict[str, Any]:
        return self._post_read("/api/resource/v1/vehicle/indexCode/vehicleInfo",
                               {"vehicleIndexCode": vehicle_index_code})

    def parking_lots(self) -> dict[str, Any]:
        return self._post_read("/api/vehicle/v1/parkinglot/list", {})

    def floors(self, parking_lot_index_code: str | None = None) -> dict[str, Any]:
        body = {"parkingLotIndexCode": parking_lot_index_code} if parking_lot_index_code else {}
        return self._post_read("/api/vehicle/v1/floor/list", body)

    def passageway_records(self, *, parking_lot_index_code: str | None = None,
                           plate_license: str | None = None,
                           begin_time: str | None = None, end_time: str | None = None,
                           direction_type: int = -1, page_index: int = 1,
                           page_size: int = 50) -> dict[str, Any]:
        self._page(page_index, page_size)
        query: dict[str, Any] = {"directionType": direction_type}
        for key, value in (("parkingLotIndexCode", parking_lot_index_code),
                           ("plateLicense", plate_license), ("beginTime", begin_time),
                           ("endTime", end_time)):
            if value is not None:
                query[key] = value
        return self._post_read("/api/vehicle/v1/parkinglot/passageway/record",
                               {"pageIndex": page_index, "pageSize": page_size, "queryInfo": query})

    def access_devices(self, *, page_no: int = 1, page_size: int = 50) -> dict[str, Any]:
        self._page(page_no, page_size)
        return self._post_read("/api/resource/v1/acsDevice/acsDeviceList",
                               {"pageNo": page_no, "pageSize": page_size})

    def access_points(self, *, page_no: int = 1, page_size: int = 50) -> dict[str, Any]:
        self._page(page_no, page_size)
        return self._post_read("/api/resource/v1/acsDoor/acsDoorList",
                               {"pageNo": page_no, "pageSize": page_size})

    def access_events(self, *, start_time: str, end_time: str,
                      door_index_codes: list[str] | None = None,
                      page_no: int = 1, page_size: int = 50) -> dict[str, Any]:
        self._page(page_no, page_size)
        body: dict[str, Any] = {"startTime": start_time, "endTime": end_time,
                                "pageNo": page_no, "pageSize": page_size}
        if door_index_codes is not None:
            body["doorIndexCodes"] = door_index_codes
        return self._post_read("/api/acs/v1/door/events", body)

    def alarm_events(self, *, start_time: str, end_time: str,
                     event_types: list[int] | None = None,
                     page_no: int = 1, page_size: int = 50) -> dict[str, Any]:
        self._page(page_no, page_size)
        body: dict[str, Any] = {"startTime": start_time, "endTime": end_time,
                                "pageNo": page_no, "pageSize": page_size}
        if event_types is not None:
            body["eventTypes"] = ",".join(map(str, event_types))
        return self._post_read("/api/eventService/v1/eventRecords/page", body)


@dataclass(frozen=True)
class PlateReading:
    event_id: str
    point_id: int
    source: Literal["SIMULATOR"]
    status: Literal["READ", "UNREADABLE", "DISCONNECTED"]
    observed_plate: str | None
    observed_at: datetime


@dataclass(frozen=True)
class CredentialReading:
    event_id: str
    point_id: int
    source: Literal["SIMULATOR"]
    status: Literal["READ", "UNREADABLE", "DISCONNECTED"]
    identifier: str | None
    observed_at: datetime


@dataclass(frozen=True)
class BarrierResult:
    point_id: int
    status: Literal["OPENED", "CLOSED", "DEVICE_ERROR"]
    state: Literal["OPEN", "CLOSED"]


class HikvisionAdapter(Protocol):
    def read_plate(self, point_id: int, plate: str | None, *, unreadable: bool = False,
                   event_id: str | None = None) -> PlateReading: ...

    def read_credential(self, point_id: int, identifier: str, *,
                        event_id: str | None = None) -> CredentialReading: ...

    def request_open(self, point_id: int) -> BarrierResult: ...

    def confirm_passage(self, point_id: int) -> bool: ...

    def close_barrier(self, point_id: int) -> BarrierResult: ...

    def barrier_state(self, point_id: int) -> Literal["OPEN", "CLOSED"]: ...


class MockHikvisionAdapter:
    """Deterministic logical device simulator; no database or network side effects."""

    physical_control_enabled = False
    simulated_readings_enabled = True

    def __init__(self) -> None:
        self._lock = RLock()
        self._states: dict[int, Literal["OPEN", "CLOSED"]] = {}
        self._disconnected: set[int] = set()

    def set_connected(self, point_id: int, connected: bool) -> None:
        with self._lock:
            if connected:
                self._disconnected.discard(point_id)
            else:
                self._disconnected.add(point_id)

    def sync_barrier_state(self, point_id: int, state: Literal["OPEN", "CLOSED"]) -> None:
        """Restore this process's mock device view from PostgreSQL after a restart/worker switch."""
        with self._lock:
            self._states[point_id] = state

    def read_plate(self, point_id: int, plate: str | None, *, unreadable: bool = False,
                   event_id: str | None = None) -> PlateReading:
        with self._lock:
            if point_id in self._disconnected:
                status = "DISCONNECTED"
            elif unreadable or not plate:
                status = "UNREADABLE"
            else:
                status = "READ"
        return PlateReading(
            event_id=event_id or uuid4().hex,
            point_id=point_id,
            source="SIMULATOR",
            status=status,
            observed_plate=plate if status == "READ" else None,
            observed_at=datetime.now(UTC),
        )

    def read_credential(self, point_id: int, identifier: str, *,
                        event_id: str | None = None) -> CredentialReading:
        with self._lock:
            status = "DISCONNECTED" if point_id in self._disconnected else (
                "READ" if identifier else "UNREADABLE"
            )
        return CredentialReading(
            event_id=event_id or uuid4().hex, point_id=point_id, source="SIMULATOR",
            status=status, identifier=identifier if status == "READ" else None,
            observed_at=datetime.now(UTC),
        )

    def request_open(self, point_id: int) -> BarrierResult:
        with self._lock:
            if point_id in self._disconnected:
                return BarrierResult(point_id, "DEVICE_ERROR", self._states.get(point_id, "CLOSED"))
            self._states[point_id] = "OPEN"
            return BarrierResult(point_id, "OPENED", "OPEN")

    def confirm_passage(self, point_id: int) -> bool:
        with self._lock:
            return point_id not in self._disconnected and self._states.get(point_id, "CLOSED") == "OPEN"

    def close_barrier(self, point_id: int) -> BarrierResult:
        with self._lock:
            if point_id in self._disconnected:
                return BarrierResult(point_id, "DEVICE_ERROR", self._states.get(point_id, "CLOSED"))
            self._states[point_id] = "CLOSED"
            return BarrierResult(point_id, "CLOSED", "CLOSED")

    def barrier_state(self, point_id: int) -> Literal["OPEN", "CLOSED"]:
        with self._lock:
            return self._states.get(point_id, "CLOSED")


class HikCentralAdapter:
    """Documented Artemis read operations; physical control stays disabled."""

    physical_control_enabled = False
    simulated_readings_enabled = False

    def __init__(self, read_client: ArtemisReadOnlyClient | None = None) -> None:
        self.read_client = read_client or ArtemisReadOnlyClient(
            settings.hikcentral_base_url, settings.hikcentral_user_id,
            timeout=settings.hikcentral_timeout_seconds,
        )

    @property
    def read_configured(self) -> bool:
        return self.read_client.configured

    def _physical_operation_disabled(self, *_args, **_kwargs):
        raise HikCentralIntegrationError(
            "Live LPR ingestion and physical passage/barrier operations are disabled; use HIKVISION_MODE=mock"
        )

    def read_plate(self, point_id: int, plate: str | None, *, unreadable: bool = False,
                   event_id: str | None = None) -> PlateReading:
        return self._physical_operation_disabled(point_id, plate, unreadable=unreadable, event_id=event_id)

    def read_credential(self, point_id: int, identifier: str, *,
                        event_id: str | None = None) -> CredentialReading:
        return self._physical_operation_disabled(point_id, identifier, event_id=event_id)

    def request_open(self, point_id: int) -> BarrierResult:
        return self._physical_operation_disabled(point_id)

    def confirm_passage(self, point_id: int) -> bool:
        return self._physical_operation_disabled(point_id)

    def close_barrier(self, point_id: int) -> BarrierResult:
        return self._physical_operation_disabled(point_id)

    def barrier_state(self, point_id: int) -> Literal["OPEN", "CLOSED"]:
        return self._physical_operation_disabled(point_id)


def build_hikvision_adapter(mode: str | None = None) -> HikvisionAdapter | SmartCampusAdapter:
    selected = mode or settings.hikvision_mode
    if selected == "mock":
        return MockHikvisionAdapter()
    if selected in ("hikcentral", "hikcentral_readonly"):
        return HikCentralAdapter()
    if selected in ("smartcampus_mock", "smartcampus_readonly"):
        return SmartCampusAdapter(mode=selected)
    raise ValueError("Unsupported HIKVISION_MODE")
