"""Base types shared by the generated models."""

from __future__ import annotations

import base64
from enum import Enum
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, PlainSerializer, model_validator

__all__ = ["Base64Bytes", "Int64", "Model", "OpenEnum"]


def _int64_in(v: Any) -> Any:
    # The API sends 64-bit integers as JSON strings; accept numbers too.
    if isinstance(v, str):
        return int(v)
    return v


Int64 = Annotated[
    int,
    BeforeValidator(_int64_in),
    PlainSerializer(lambda v: str(v), return_type=str, when_used="json"),
]
"""A 64-bit integer. The API sends it as a JSON string; in Python it is an int."""


def _bytes_in(v: Any) -> Any:
    if isinstance(v, str):
        s = v.strip()
        s += "=" * (-len(s) % 4)
        return base64.urlsafe_b64decode(s.replace("+", "-").replace("/", "_"))
    return v


Base64Bytes = Annotated[
    bytes,
    BeforeValidator(_bytes_in),
    PlainSerializer(lambda v: base64.b64encode(v).decode("ascii"), return_type=str, when_used="json"),
]
"""Bytes, sent by the API as standard base64."""


class OpenEnum(str, Enum):
    """An API enum that keeps values this SDK version does not know yet.

    Members compare equal to their string values, so
    ``vm.operation_status == "OPERATION_STATUS_STARTED"`` works too.
    """

    @classmethod
    def _missing_(cls, value: object) -> Any:
        if not isinstance(value, str):
            return None
        member = str.__new__(cls, value)
        member._name_ = value
        member._value_ = value
        return member

    def __str__(self) -> str:
        return str(self.value)


class Model(BaseModel):
    """Base class of every API object.

    Fields are snake_case attributes; the API's camelCase names work as well
    when creating a model (``Model.model_validate({"planId": ...})``).
    """

    model_config = ConfigDict(
        populate_by_name=True,
        extra="allow",
        defer_build=True,
        protected_namespaces=(),
        arbitrary_types_allowed=False,
    )

    @model_validator(mode="before")
    @classmethod
    def _null_is_unset(cls, data: Any) -> Any:
        # In the API's JSON a null field means "not set", the same as a missing one.
        if isinstance(data, dict) and None in data.values():
            return {k: v for k, v in data.items() if v is not None}
        return data

    def to_dict(self) -> dict[str, Any]:
        """The object as the API's JSON, with camelCase keys, leaving out fields that were never set."""
        return self.model_dump(mode="json", by_alias=True, exclude_unset=True)

    def to_json(self, indent: int | None = None) -> str:
        """The object as a JSON string, with camelCase keys."""
        return self.model_dump_json(by_alias=True, exclude_unset=True, indent=indent)
