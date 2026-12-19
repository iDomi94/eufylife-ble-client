"""Models for the EufyLife integration."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry

from .eufylife_ble_client import EufyLifeBLEDevice

type EufyLifeConfigEntry = ConfigEntry[EufyLifeData]


@dataclass
class EufyLifeData:
    """Data for the EufyLife integration."""

    address: str
    model: str
    client: EufyLifeBLEDevice
