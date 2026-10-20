"""Validated API shapes for campus and facility administration."""

from datetime import date, datetime, time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def clean_code(value: str) -> str:
    normalized = value.strip().upper()
    if not normalized or not all(char.isascii() and (char.isalnum() or char == "-") for char in normalized):
        raise ValueError("Code must use ASCII letters, digits or hyphens")
    return normalized


class CampusCreate(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(min_length=1, max_length=40)
    address: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    is_active: bool = True

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        return clean_code(value)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Name cannot be blank")
        return value


class CampusPatch(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    code: str | None = Field(default=None, min_length=1, max_length=40)
    address: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    is_active: bool | None = None

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str | None) -> str | None:
        return clean_code(value) if value is not None else None


class CampusOut(BaseModel):
    id: int
    name: str
    code: str
    address: str | None
    description: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class SpecialRules(StrictModel):
    require_explicit_permission: bool = False
    visitor_requires_guard: bool = False


PolicyName = Literal["OPEN", "REGISTERED", "MIXED", "GUARDED"]
LotKind = Literal["PARKING", "BICYCLE"]
LotStatus = Literal["OPEN", "CLOSED", "MAINTENANCE"]


class LotCreate(StrictModel):
    campus_id: int
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(min_length=1, max_length=40)
    description: str | None = Field(default=None, max_length=2000)
    location: str | None = Field(default=None, max_length=255)
    kind: LotKind
    capacity: int = Field(gt=0)
    reservable_capacity: int = Field(default=0, ge=0)
    access_policy: PolicyName
    reservations_enabled: bool = False
    visitors_enabled: bool = False
    operational_status: LotStatus = "OPEN"
    is_active: bool = True
    special_rules: SpecialRules = Field(default_factory=SpecialRules)

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        return clean_code(value)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Name cannot be blank")
        return value


class LotPatch(StrictModel):
    campus_id: int | None = None
    name: str | None = Field(default=None, min_length=1, max_length=120)
    code: str | None = Field(default=None, min_length=1, max_length=40)
    description: str | None = Field(default=None, max_length=2000)
    location: str | None = Field(default=None, max_length=255)
    capacity: int | None = Field(default=None, gt=0)
    reservable_capacity: int | None = Field(default=None, ge=0)
    access_policy: PolicyName | None = None
    reservations_enabled: bool | None = None
    visitors_enabled: bool | None = None
    operational_status: LotStatus | None = None
    is_active: bool | None = None
    special_rules: SpecialRules | None = None

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str | None) -> str | None:
        return clean_code(value) if value is not None else None


class LotPublicOut(BaseModel):
    id: int
    campus_id: int
    name: str
    code: str
    description: str | None
    location: str | None
    kind: str
    capacity: int
    reservable_capacity: int
    access_policy: str
    reservations_enabled: bool
    visitors_enabled: bool
    operational_status: str
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class LotAdminOut(LotPublicOut):
    special_rules: dict | None


class IntegrationConfig(StrictModel):
    provider: Literal["MOCK", "HIKVISION", "OTHER"] | None = None
    device_model: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=255)


class AccessPointCreate(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(min_length=1, max_length=40)
    direction: Literal["ENTRY", "EXIT", "BIDIRECTIONAL"]
    operational_status: Literal["ACTIVE", "INACTIVE", "MAINTENANCE"] = "ACTIVE"
    barrier_mode: Literal["NORMAL", "NORMALLY_OPEN"] = "NORMAL"
    device_reference: str | None = Field(default=None, max_length=160)
    integration_config: IntegrationConfig | None = None

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        return clean_code(value)


class AccessPointPatch(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    code: str | None = Field(default=None, min_length=1, max_length=40)
    direction: Literal["ENTRY", "EXIT", "BIDIRECTIONAL"] | None = None
    operational_status: Literal["ACTIVE", "INACTIVE", "MAINTENANCE"] | None = None
    barrier_mode: Literal["NORMAL", "NORMALLY_OPEN"] | None = None
    device_reference: str | None = Field(default=None, max_length=160)
    integration_config: IntegrationConfig | None = None

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str | None) -> str | None:
        return clean_code(value) if value is not None else None


class AccessPointPublicOut(BaseModel):
    id: int
    parking_lot_id: int
    name: str
    code: str
    direction: str
    operational_status: str
    barrier_mode: str
    barrier_state: str
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AccessPointAdminOut(AccessPointPublicOut):
    device_reference: str | None
    integration_config: dict | None


class WeeklyWindow(StrictModel):
    day_of_week: int = Field(ge=0, le=6)
    opens_at: time
    closes_at: time
    spans_next_day: bool = False

    @model_validator(mode="after")
    def valid_interval(self):
        validate_interval(self.opens_at, self.closes_at, self.spans_next_day)
        return self


class HolidayException(StrictModel):
    date: date
    is_closed: bool
    opens_at: time | None = None
    closes_at: time | None = None
    spans_next_day: bool = False
    reason: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def valid_exception(self):
        if self.is_closed:
            if self.opens_at is not None or self.closes_at is not None or self.spans_next_day:
                raise ValueError("Closed exception cannot specify opening times")
        else:
            if self.opens_at is None or self.closes_at is None:
                raise ValueError("Open exception requires opening and closing times")
            validate_interval(self.opens_at, self.closes_at, self.spans_next_day)
        return self


def validate_interval(opens: time, closes: time, spans_next_day: bool) -> None:
    if opens.tzinfo is not None or closes.tzinfo is not None or opens.second or closes.second or opens.microsecond or closes.microsecond:
        raise ValueError("Times must be local HH:MM values")
    if spans_next_day != (closes <= opens):
        raise ValueError("spans_next_day must match opening and closing times")


class ScheduleReplace(StrictModel):
    weekly: list[WeeklyWindow] = Field(max_length=100)
    exceptions: list[HolidayException] = Field(default_factory=list, max_length=365)

    @model_validator(mode="after")
    def no_overlaps(self):
        if len({item.date for item in self.exceptions}) != len(self.exceptions):
            raise ValueError("Only one exception is allowed per date")
        minutes = []
        for item in self.weekly:
            start = item.day_of_week * 1440 + item.opens_at.hour * 60 + item.opens_at.minute
            end = item.day_of_week * 1440 + item.closes_at.hour * 60 + item.closes_at.minute
            if item.spans_next_day:
                end += 1440
            minutes.append((start, end))
        week = 7 * 1440
        for index, (start, end) in enumerate(minutes):
            for other_start, other_end in minutes[index + 1:]:
                if any(start < other_end + shift and other_start + shift < end for shift in (-week, 0, week)):
                    raise ValueError("Weekly windows cannot overlap")
        return self


class ScheduleOut(BaseModel):
    timezone: Literal["America/Santiago"] = "America/Santiago"
    weekly: list[WeeklyWindow]
    exceptions: list[HolidayException]
