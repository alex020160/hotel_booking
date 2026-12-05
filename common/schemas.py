from datetime import date
from enum import Enum
from uuid import UUID
import unicodedata
from pydantic import BaseModel, ConfigDict, Field, field_validator

class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')

class Role(str, Enum):
    guest = 'guest'
    staff = 'staff'
    admin = 'admin'

class Login(Input):
    login: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=128)

class RegisterGuest(Input):
    login: str = Field(min_length=1, max_length=80)
    display_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=12, max_length=128)

    @field_validator('login', 'display_name')
    @classmethod
    def meaningful_text(cls, value, info):
        value = unicodedata.normalize('NFKC', value).strip()
        maximum = 80 if info.field_name == 'login' else 120
        if not value or len(value) > maximum or any(unicodedata.category(c).startswith('C') for c in value):
            raise ValueError('Укажите непустое значение без управляющих символов')
        return value

    @field_validator('password')
    @classmethod
    def meaningful_password(cls, value):
        if not value.strip():
            raise ValueError('Пароль не может состоять только из пробелов')
        return value


class NewUser(RegisterGuest):
    role: Role

class ChangeRole(Input):
    role: Role

class Assignments(Input):
    hotel_ids: list[UUID] = Field(max_length=100)
    @field_validator('hotel_ids')
    @classmethod
    def distinct(cls, values):
        if len(set(values)) != len(values):
            raise ValueError('Duplicate hotel')
        return values

class Introspect(Input):
    token: str = Field(min_length=1, max_length=256)

class NewBooking(Input):
    room_id: UUID
    guest_id: UUID | None = None
    check_in: date
    check_out: date
    guest_count: int = Field(ge=1, le=32767, strict=True)

class NewRoom(Input):
    hotel_id: UUID
    category_id: UUID
    code: str = Field(min_length=1, max_length=20)
    description: str = Field(max_length=2000)

class EditRoom(Input):
    description: str = Field(max_length=2000)

class Availability(Input):
    is_active: bool = Field(strict=True)
