"""Safe normalization boundary for the future UCT Smart Campus API.

The institutional contract currently confirms only read-only observations. This
module deliberately contains no HTTP call and no HikCentral/Smart Campus command.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import settings
from app.services.asset_registry import normalize_plate


class PlateInformation(StrEnum):
    COMPLETE = "COMPLETE"
    MASKED = "MASKED"
    NULL = "NULL"
    INVALID = "INVALID"


class AssociationLevel(StrEnum):
    UNAVAILABLE = "UNAVAILABLE"
    POSSIBLE = "POSSIBLE"
    AMBIGUOUS = "AMBIGUOUS"
    VALIDATED = "VALIDATED"


class OperationalDirection(StrEnum):
    ENTRY = "ENTRY"
    EXIT = "EXIT"
    UNKNOWN = "UNKNOWN"


class SmartCampusObservationIn(BaseModel):
    """Fields confirmed by UCT; extras are preserved for forward compatibility."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    fecha: datetime
    punto: str = Field(min_length=1, max_length=160)
    acceso: str = Field(min_length=1, max_length=160)
    sentido: str = Field(min_length=1, max_length=80)
    patente: str | None = Field(default=None, max_length=32)

    @field_validator("fecha")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("fecha must include a timezone")
        return value

    @field_validator("punto", "acceso", "sentido")
    @classmethod
    def trim_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("value cannot be blank")
        return value


@dataclass(frozen=True)
class NormalizedSmartCampusObservation:
    original: SmartCampusObservationIn
    plate_information: PlateInformation
    displayed_plate: str | None
    normalized_plate: str | None
    operational_direction: OperationalDirection
    association_level: AssociationLevel
    event_fingerprint: str


def classify_plate_information(raw: str | None) -> tuple[PlateInformation, str | None]:
    """Classify without attempting to reconstruct a masked value."""
    if raw is None or not raw.strip():
        return PlateInformation.NULL, None
    visible = raw.strip()
    if any(marker in visible for marker in ("...", "…", "*")):
        return PlateInformation.MASKED, visible
    try:
        return PlateInformation.COMPLETE, normalize_plate(visible)
    except ValueError:
        return PlateInformation.INVALID, visible


def map_operational_direction(
    observation: SmartCampusObservationIn,
    configured_directions: dict[str, str] | None,
) -> OperationalDirection:
    """Map movement relative to a camera only through an explicit point mapping."""
    if not configured_directions:
        return OperationalDirection.UNKNOWN
    candidate = next((value for key, value in configured_directions.items()
                      if key.casefold() == observation.sentido.casefold()), None)
    if candidate == OperationalDirection.ENTRY:
        return OperationalDirection.ENTRY
    if candidate == OperationalDirection.EXIT:
        return OperationalDirection.EXIT
    return OperationalDirection.UNKNOWN


def normalize_observation(
    payload: dict[str, Any],
    *,
    configured_directions: dict[str, str] | None = None,
) -> NormalizedSmartCampusObservation:
    observation = SmartCampusObservationIn.model_validate(payload)
    plate_information, normalized = classify_plate_information(observation.patente)
    # Do not treat a mask as a plate prefix or use it for candidate matching.
    normalized_plate = normalized if plate_information is PlateInformation.COMPLETE else None
    canonical = json.dumps(observation.model_dump(mode="json"), sort_keys=True,
                           separators=(",", ":"), ensure_ascii=False)
    fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    association = (AssociationLevel.POSSIBLE if plate_information is PlateInformation.MASKED
                   else AssociationLevel.UNAVAILABLE)
    return NormalizedSmartCampusObservation(
        original=observation,
        plate_information=plate_information,
        displayed_plate=observation.patente,
        normalized_plate=normalized_plate,
        operational_direction=map_operational_direction(observation, configured_directions),
        association_level=association,
        event_fingerprint=fingerprint,
    )


class SmartCampusNotConfigured(RuntimeError):
    pass


class SmartCampusApiError(RuntimeError):
    """Sanitized upstream failure; response bodies and credentials are never logged."""


class SmartCampusAdapter:
    """UCT Smart Campus read-only transport plus the local mock normalizer."""

    physical_control_enabled = False
    simulated_readings_enabled = False

    def __init__(self, *, mode: Literal["smartcampus_mock", "smartcampus_readonly"] = "smartcampus_readonly",
                 allow_full_plate_identity: bool | None = None) -> None:
        self.mode = mode
        identity_enabled = (settings.smartcampus_full_plate_identity_enabled
                            if allow_full_plate_identity is None else allow_full_plate_identity)
        self.allow_full_plate_identity = mode == "smartcampus_readonly" and bool(identity_enabled)
        self.base_url = settings.smartcampus_base_url.rstrip("/")
        parsed_base = urlsplit(self.base_url)
        self.base_url_valid = (
            parsed_base.scheme == "https"
            and parsed_base.hostname == "integrasmartcampus.uct.cl"
            and parsed_base.path.rstrip("/") == "/api/lectura"
            and not parsed_base.username and not parsed_base.password
            and not parsed_base.query and not parsed_base.fragment
        )
        self.api_key_configured = bool(settings.smartcampus_api_key)
        self.network_enabled = mode == "smartcampus_readonly" and self.api_key_configured and self.base_url_valid
        self.timeout_seconds = settings.smartcampus_timeout_seconds
        self._request_lock = threading.Lock()
        self._last_request_at = 0.0

    def _begin_request(self) -> None:
        if not self._request_lock.acquire(blocking=False):
            raise SmartCampusApiError("Ya hay una consulta Smart Campus en curso")
        now = time.monotonic()
        if self._last_request_at and now - self._last_request_at < 60:
            self._request_lock.release()
            raise SmartCampusApiError("Espera al menos un minuto entre consultas a Smart Campus")
        self._last_request_at = now

    @property
    def missing_configuration(self) -> list[str]:
        if self.mode == "smartcampus_mock":
            return []
        missing = []
        if not self.api_key_configured:
            missing.append("Agregar SMARTCAMPUS_API_KEY al archivo .env local")
        if not self.base_url_valid:
            missing.append("Usar la URL HTTPS institucional documentada en SMARTCAMPUS_BASE_URL")
        return missing

    def normalize(self, payload: dict[str, Any], *, configured_directions: dict[str, str] | None = None):
        return normalize_observation(payload, configured_directions=configured_directions)

    def fetch_events(self, start: datetime | None = None,
                     end: datetime | None = None) -> list[dict[str, Any]]:
        """Fetch the documented read-only events endpoint for a maximum 7-day window."""
        if not self.network_enabled or not settings.smartcampus_api_key:
            raise SmartCampusNotConfigured("La API Smart Campus está en modo simulado o no tiene clave configurada")
        if start is None or end is None:
            raise ValueError("Debes indicar el inicio y el término de la consulta")
        if start.tzinfo is None or end.tzinfo is None or end <= start:
            raise ValueError("Se requiere un intervalo válido con zona horaria")
        if end - start > timedelta(days=7):
            raise ValueError("La API Smart Campus permite consultar hasta 7 días por solicitud")

        url = f"{self.base_url}/estacionamientos"
        params = {"desde": start.isoformat(timespec="seconds"), "hasta": end.isoformat(timespec="seconds")}
        headers = {"Authorization": f"Bearer {settings.smartcampus_api_key}"}
        self._begin_request()
        try:
            for attempt in range(1, 4):
                try:
                    response = httpx.get(url, headers=headers, params=params,
                                         timeout=self.timeout_seconds, follow_redirects=False)
                except httpx.HTTPError as exc:
                    raise SmartCampusApiError("No se pudo completar la consulta Smart Campus") from exc
                if response.status_code == 502 and attempt < 3:
                    time.sleep(30 * attempt)
                    continue
                if response.status_code != 200:
                    # Never echo response content: an upstream error may contain sensitive data.
                    raise SmartCampusApiError(f"La API Smart Campus respondió HTTP {response.status_code}")
                try:
                    document = response.json()
                except ValueError as exc:
                    raise SmartCampusApiError("La API Smart Campus devolvió JSON inválido") from exc
                if not isinstance(document, dict) or document.get("success") is not True:
                    raise SmartCampusApiError("La API Smart Campus informó un error en la consulta")
                records = document.get("registros")
                if not isinstance(records, list) or any(not isinstance(item, dict) for item in records):
                    raise SmartCampusApiError("La respuesta Smart Campus no contiene una lista válida de registros")
                return records
            raise SmartCampusApiError("La API Smart Campus no respondió tras tres intentos")
        finally:
            self._request_lock.release()

    def fetch_points(self) -> Any:
        """Return the documented points catalog unchanged; its shape is not inferred."""
        if not self.network_enabled or not settings.smartcampus_api_key:
            raise SmartCampusNotConfigured("La API Smart Campus está en modo simulado o no tiene clave configurada")
        self._begin_request()
        try:
            response = httpx.get(
                f"{self.base_url}/puntos",
                headers={"Authorization": f"Bearer {settings.smartcampus_api_key}"},
                timeout=self.timeout_seconds, follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            raise SmartCampusApiError("No se pudo consultar el catálogo Smart Campus") from exc
        finally:
            self._request_lock.release()
        if response.status_code != 200:
            raise SmartCampusApiError(f"La API Smart Campus respondió HTTP {response.status_code}")
        try:
            document = response.json()
        except ValueError as exc:
            raise SmartCampusApiError("El catálogo Smart Campus devolvió JSON inválido") from exc
        if not isinstance(document, (dict, list)):
            raise SmartCampusApiError("El catálogo Smart Campus tiene un formato inesperado")
        return document


    @staticmethod
    def simulated_samples() -> list[dict[str, Any]]:
        """Safe synthetic payload examples; never loaded as institutional observations."""
        return [
            {"fecha": "2026-10-21T11:25:42-03:00", "punto": "CSF11", "acceso": "ANPR 01",
             "sentido": "acercandose", "patente": "ABCD12"},
            {"fecha": "2026-10-21T11:25:52-03:00", "punto": "CSF11", "acceso": "ANPR 01",
             "sentido": "acercandose", "patente": "RX...98"},
            {"fecha": "2026-10-21T11:26:02-03:00", "punto": "HS01", "acceso": "ANPR 02",
             "sentido": "alejandose", "patente": None},
        ]

    @staticmethod
    def scenario_samples(
        scenario: str,
        *,
        point_code: str,
        access_name: str,
        direction_map: dict[str, str] | None = None,
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Generate a whole reproducible-shaped scenario; never reads mock-world state."""
        scenario = scenario.upper()
        clock = now or datetime.now(UTC)
        direction_map = direction_map or {}
        entry_sense = next((str(key) for key, value in direction_map.items()
                            if str(value).upper() == "ENTRY"), "acercandose")
        exit_sense = next((str(key) for key, value in direction_map.items()
                           if str(value).upper() == "EXIT"), "alejandose")

        def event(offset: int, sense: str, plate: str | None, **extra: Any) -> dict[str, Any]:
            payload = {
                "fecha": (clock + timedelta(seconds=offset)).isoformat(),
                "punto": point_code,
                "acceso": access_name,
                "sentido": sense,
                "patente": plate,
            }
            payload.update(extra)
            return payload

        if scenario == "TRIO":
            return SmartCampusAdapter.simulated_samples()
        if scenario == "NORMAL":
            return [event(-30, entry_sense, "CMX1001"),
                    event(-20, entry_sense, "RX...98"),
                    event(-10, exit_sense, None)]
        if scenario == "RUSH_HOUR":
            return [event(-100 + index, entry_sense,
                          None if index in {2, 8} else "UCT...26" if index % 2 else f"CMX{index:04d}")
                    for index in range(10)]
        if scenario == "DUPLICATE_READS":
            repeated = event(-5, entry_sense, "DUPL123")
            return [repeated, dict(repeated)]
        if scenario == "SAME_MASK_DIFFERENT_VEHICLES":
            return [event(-6, entry_sense, "RX...98", actor_simulado="A"),
                    event(-3, entry_sense, "RX...98", actor_simulado="B")]
        if scenario == "DELAYED_EVENTS":
            # Deliberately delivered in arrival order different from event time.
            return [event(-10, entry_sense, "LATE003"),
                    event(-30, entry_sense, "LATE001"),
                    event(-20, exit_sense, "LATE002")]
        if scenario == "CAMERA_FAILURE":
            return [event(0, entry_sense, None, estado_camara="DISCONNECTED")]
        if scenario == "UNMAPPED_DIRECTION":
            return [event(0, "sentido_sin_configuracion", "UNMAP01")]
        if scenario == "ENTRY_ONLY":
            return [event(-20 + index * 10, entry_sense, f"ENTRY{index:02d}")
                    for index in range(3)]
        if scenario == "INVALID_AND_NULL_READS":
            return [event(-4, entry_sense, None), event(-2, entry_sense, "??")]
        raise ValueError("Unknown Smart Campus mock scenario")


def build_smartcampus_adapter() -> SmartCampusAdapter:
    mode = "smartcampus_readonly" if settings.smartcampus_mode == "readonly" else "smartcampus_mock"
    return SmartCampusAdapter(mode=mode)
