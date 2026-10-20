"""Contract tests against response examples in the UCT supplied Artemis catalog.

All HTTP traffic uses httpx.MockTransport and is intercepted in process.
"""

import json
from pathlib import Path

import httpx
import pytest
import yaml

from app.integrations.hikvision import (
    ArtemisReadOnlyClient,
    HikCentralAdapter,
    HikCentralIntegrationError,
    HikCentralNotConfigured,
)
from app.routes.integrations import _public_projection

CATALOG_PATH = Path(__file__).parents[2] / "docs" / "openapi-api.yaml"
with CATALOG_PATH.open(encoding="utf-8") as catalog_file:
    CATALOG = yaml.safe_load(catalog_file)


def response_example(path: str) -> dict:
    operation = next(item for item in CATALOG["api"] if item["path"] == path)
    return json.loads(operation["response"]["resDemo"])


def read_client(handler, seen: list[httpx.Request]) -> ArtemisReadOnlyClient:
    def intercept(request: httpx.Request):
        seen.append(request)
        return handler(request)

    client = httpx.Client(base_url="https://hikcentral.invalid", transport=httpx.MockTransport(intercept))
    def test_auth_provider(path: str, body: bytes):
        assert path.startswith("/api/")
        assert body.startswith(b"{")
        return {"X-Artemis-Test-Auth": "mock-only"}
    return ArtemisReadOnlyClient("https://hikcentral.invalid", "uct-ro-test", test_auth_provider,
                                 client=client)


def example_handler(path: str):
    payload = response_example(path)
    return lambda _request: httpx.Response(200, json=payload)


def test_vehicle_passage_contract_uses_catalog_path_headers_and_body():
    seen: list[httpx.Request] = []
    path = "/api/pms/v1/crossRecords/page"
    client = read_client(example_handler(path), seen)
    result = client.vehicle_passages(plate_no="ABCD12", camera_index_code="CAM-1",
                                     start_time="2026-10-20T08:00:00-03:00",
                                     end_time="2026-10-20T09:00:00-03:00")
    request = seen[0]
    body = json.loads(request.content)
    assert request.method == "POST" and request.url.path == path
    assert request.headers["userId"] == "uct-ro-test"
    assert request.headers["X-Artemis-Test-Auth"] == "mock-only"
    assert body == {"pageNo": 1, "pageSize": 50, "plateNo": "ABCD12",
                    "cameraIndexCode": "CAM-1", "startTime": "2026-10-20T08:00:00-03:00",
                    "endTime": "2026-10-20T09:00:00-03:00"}
    assert result["code"] == "0"
    assert {"crossRecordSyscode", "plateNo", "crossTime", "vehicleDirectionType"} <= set(result["data"]["list"][0])


def test_passageway_record_contract_keeps_catalog_pagination_and_nested_shape():
    seen: list[httpx.Request] = []
    path = "/api/vehicle/v1/parkinglot/passageway/record"
    client = read_client(example_handler(path), seen)
    result = client.passageway_records(parking_lot_index_code="LOT-1", plate_license="ABCD12",
                                       begin_time="2026-10-20T08:00:00-03:00",
                                       end_time="2026-10-20T09:00:00-03:00", page_index=2, page_size=25)
    request = seen[0]
    body = json.loads(request.content)
    assert request.url.path == path
    assert body == {"pageIndex": 2, "pageSize": 25, "queryInfo": {
        "directionType": -1, "parkingLotIndexCode": "LOT-1", "plateLicense": "ABCD12",
        "beginTime": "2026-10-20T08:00:00-03:00", "endTime": "2026-10-20T09:00:00-03:00"}}
    assert {"parkingLotInfo", "passagewayInfo", "laneInfo", "carInfo"} <= set(result["data"]["list"][0])


@pytest.mark.parametrize(("method", "path", "required_fields"), [
    ("vehicles", "/api/resource/v1/vehicle/vehicleList", {"vehicleId", "plateNo"}),
    ("parking_lots", "/api/vehicle/v1/parkinglot/list", {"parkingLotIndexCode", "TotalSpaceNum", "FreeSpaceNum"}),
    ("access_devices", "/api/resource/v1/acsDevice/acsDeviceList", {"acsDevIndexCode", "acsDevName", "status"}),
    ("access_points", "/api/resource/v1/acsDoor/acsDoorList", {"doorIndexCode", "doorState", "acsDevIndexCode"}),
])
def test_read_methods_return_catalog_response_shapes(method, path, required_fields):
    seen: list[httpx.Request] = []
    adapter = HikCentralAdapter(read_client(example_handler(path), seen))
    result = getattr(adapter.read_client, method)()
    assert len(seen) == 1 and seen[0].url.path == path
    assert required_fields <= set(result["data"]["list"][0])


def test_read_client_fails_closed_without_auth_and_blocks_mutating_endpoints():
    called = False
    def forbidden_transport(_request):
        nonlocal called
        called = True
        raise AssertionError("A request must not be sent")
    client = httpx.Client(base_url="https://hikcentral.invalid", transport=httpx.MockTransport(forbidden_transport))
    unconfigured = ArtemisReadOnlyClient("https://hikcentral.invalid", "uct-ro", client=client)
    with pytest.raises(HikCentralNotConfigured):
        unconfigured.parking_lots()
    configured = read_client(example_handler("/api/vehicle/v1/parkinglot/list"), [])
    with pytest.raises(HikCentralIntegrationError, match="read-only allowlist"):
        configured._post_read("/api/acs/v1/door/doControl", {"doorIndexCode": "1", "controlType": 1})
    with pytest.raises(HikCentralIntegrationError, match="read-only allowlist"):
        configured._post_read("/api/resource/v1/vehicle/single/add", {"plateNo": "ABCD12"})
    assert not called


def test_hikcentral_adapter_never_maps_reads_to_physical_control():
    adapter = HikCentralAdapter()
    assert adapter.physical_control_enabled is False
    assert adapter.read_configured is False
    with pytest.raises(HikCentralIntegrationError, match="disabled"):
        adapter.request_open(1)
    with pytest.raises(HikCentralIntegrationError, match="disabled"):
        adapter.confirm_passage(1)




def test_api_projection_drops_owner_data_and_unsensed_free_space_counts():
    vehicles = _public_projection("vehicles", response_example("/api/resource/v1/vehicle/vehicleList"))
    vehicle = vehicles["data"]["list"][0]
    assert vehicle["plateNo"] == "B77777"
    assert "phoneNo" not in vehicle and "personName" not in vehicle

    passages = _public_projection("vehicle_passages", response_example("/api/pms/v1/crossRecords/page"))
    passage = passages["data"]["list"][0]
    assert passage["plateNo"] == "a123456"
    assert "contact" not in passage and "ownerName" not in passage

    parking = _public_projection("parking_lots", response_example("/api/vehicle/v1/parkinglot/list"))
    external_lot = parking["data"]["list"][0]
    assert external_lot["ParkingLotName"] == "parkinglot"
    assert "FreeSpaceNum" not in external_lot and "TotalSpaceNum" not in external_lot

    records = _public_projection("passageway_records", response_example("/api/vehicle/v1/parkinglot/passageway/record"))
    record = records["data"]["list"][0]
    assert "personInfo" not in record
    assert "ImageUrl" not in record["carInfo"]
