"""Domain models. They mirror the component schemas in `openapi.yaml`."""

from ipaddress import IPv4Address, IPv6Address
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

type IPAddress = IPv4Address | IPv6Address


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Country(_Model):
    code: str = Field(pattern=r"^[A-Z]{2}$")
    name: str


class Region(_Model):
    code: str | None
    name: str


class Coordinates(_Model):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class Location(_Model):
    country: Country | None
    region: Region | None
    city: str | None
    postal_code: str | None
    coordinates: Coordinates | None
    timezone: str | None


class AutonomousSystem(_Model):
    number: int = Field(ge=0)
    name: str | None


class Network(_Model):
    isp: str | None
    organization: str | None
    autonomous_system: AutonomousSystem | None


class Geolocation(_Model):
    ip_address: str
    ip_version: Literal[4, 6]
    location: Location
    network: Network
