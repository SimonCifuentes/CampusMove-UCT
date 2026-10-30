import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterIn(StrictModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=12, max_length=128)
    full_name: str = Field(min_length=1, max_length=160)
    rut: str | None = Field(default=None, max_length=12)
    career: str | None = Field(default=None, max_length=120)
    role: Literal["USER"] = "USER"

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", normalized):
            raise ValueError("Invalid email address")
        return normalized

    @field_validator("full_name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Name cannot be blank")
        return stripped

    @field_validator("rut")
    @classmethod
    def validate_rut(cls, value: str | None) -> str | None:
        return normalize_rut(value) if value else None

    @field_validator("career")
    @classmethod
    def validate_career(cls, value: str | None) -> str | None:
        normalized = value.strip() if value else None
        return normalized or None

    @model_validator(mode="after")
    def require_student_details(self):
        if not self.rut or not self.career:
            raise ValueError("RUT y carrera son obligatorios para registrar una cuenta de estudiante")
        return self


class AdminUserCreateIn(StrictModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=12, max_length=128)
    full_name: str = Field(min_length=1, max_length=160)
    role: Literal["USER", "GUARD", "MANAGER", "ADMIN"] = "USER"
    rut: str | None = Field(default=None, max_length=12)
    career: str | None = Field(default=None, max_length=120)

    _validate_email = field_validator("email")(RegisterIn.validate_email.__func__)
    _validate_name = field_validator("full_name")(RegisterIn.validate_name.__func__)
    _validate_rut = field_validator("rut")(RegisterIn.validate_rut.__func__)
    _validate_career = field_validator("career")(RegisterIn.validate_career.__func__)

    @model_validator(mode="after")
    def require_student_details_for_user(self):
        if self.role == "USER" and (not self.rut or not self.career):
            raise ValueError("RUT y carrera son obligatorios al crear una cuenta de estudiante")
        return self


class LoginIn(StrictModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)
    remember_me: bool = False


class ChangePasswordIn(StrictModel):
    current_password: str
    new_password: str = Field(min_length=12, max_length=128)


class UserOut(BaseModel):
    id: int
    email: str
    full_name: str
    rut: str | None = None
    career: str | None = None
    is_active: bool
    roles: list[str]


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class RoleChangeIn(StrictModel):
    role: Literal["USER", "GUARD", "MANAGER", "ADMIN"]


class ProfileUpdateIn(StrictModel):
    full_name: str = Field(min_length=1, max_length=160)
    rut: str | None = Field(default=None, max_length=12)
    career: str | None = Field(default=None, max_length=120)

    @field_validator("full_name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Name cannot be blank")
        return stripped

    _validate_rut = field_validator("rut")(RegisterIn.validate_rut.__func__)

    @field_validator("career")
    @classmethod
    def validate_profile_career(cls, value: str | None) -> str | None:
        stripped = value.strip() if value else None
        return stripped or None


def user_out(user) -> UserOut:
    return UserOut(
        id=user.id, email=user.email, full_name=user.full_name,
        rut=user.rut, career=user.career,
        is_active=user.is_active, roles=sorted(role.name for role in user.roles),
    )


def normalize_rut(value: str) -> str:
    """Validate and normalize a Chilean RUT without punctuation or spaces."""
    compact = re.sub(r"[.\s-]", "", value).upper()
    if not re.fullmatch(r"\d{7,8}[0-9K]", compact):
        raise ValueError("Ingresa un RUT válido, por ejemplo 12.345.678-5")
    body, check_digit = compact[:-1], compact[-1]
    factor = 2
    total = 0
    for digit in reversed(body):
        total += int(digit) * factor
        factor = 2 if factor == 7 else factor + 1
    remainder = 11 - total % 11
    expected = "0" if remainder == 11 else "K" if remainder == 10 else str(remainder)
    if check_digit != expected:
        raise ValueError("El dígito verificador del RUT no es válido")
    return f"{body}-{check_digit}"
