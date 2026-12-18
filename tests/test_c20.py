"""Advertisement parsing of the Smart Scale C20 (T9130)."""

import asyncio
from types import SimpleNamespace

from eufylife_ble_client import EufyLifeBLEDevice

# Bytes 0-9 are device specific (MAC part, counter): neutral values here.
PREFIX = bytes.fromhex("0f0102030400a0b0c0d0")


def packet(flags: int, kg: float = 0.0, heart_rate: int = 0, impedance: float = 0.0,
           counter: int = 0) -> bytes:
    data = bytearray(PREFIX) + bytearray(9)
    data[6] = counter & 0xFF
    data[10] = flags
    data[12:14] = round(kg * 100).to_bytes(2, "little")
    data[15] = heart_rate
    data[17:19] = round(impedance * 10).to_bytes(2, "little")
    return bytes(data)


def feed(steps, model="eufy T9130"):
    async def _run():
        client = EufyLifeBLEDevice(model=model)
        states = []
        client.register_callback(states.append)
        for manufacturer_data in steps:
            client.update_state_from_advertisement_data(
                SimpleNamespace(manufacturer_data=manufacturer_data))
        return client, states

    return asyncio.run(_run())


PRIME = {0xBC64: packet(0x00)}


def test_byte_layout_from_public_ha_log():
    """Tail of a C20 packet from a HA debug log (issue #5): 100.1 kg, live."""
    tail = b"\x01\x00\x1a\x27\x00\x00\x00\x00"
    client, states = feed([PRIME, {0xBC64: PREFIX + tail}])
    assert states[-1].weight_kg == 100.1
    assert states[-1].final_weight_kg is None


def test_first_advertisement_only_primes():
    _, states = feed([{0xBC64: packet(0x05, kg=80.0)}])
    assert states == []


def test_weighing_live_then_final():
    client, states = feed([
        PRIME,
        {0xBC64: packet(0x01, kg=79.3, counter=1)},
        {0xBC64: packet(0x01, kg=80.0, counter=2)},
        {0xBC64: packet(0x05, kg=80.0, counter=3)},
    ])
    assert [s.weight_kg for s in states] == [79.3, 80.0, 80.0]
    assert client.state.final_weight_kg == 80.0


def test_heart_rate_and_impedance_with_hr_on():
    client, states = feed([
        PRIME,
        {0xBC64: packet(0x65, kg=80.0, impedance=512.3, counter=1)},
        {0xBC64: packet(0xA5, kg=80.0, heart_rate=72, counter=2)},
    ])
    assert states[0].impedance == 512.3
    assert states[0].final_weight_kg == 80.0
    assert states[1].heart_rate == 72


def test_impedance_with_hr_off():
    client, _ = feed([PRIME, {0xBC64: packet(0x25, kg=80.0, impedance=498.7, counter=1)}])
    assert client.state.impedance == 498.7
    assert client.state.heart_rate is None


def test_stale_entry_under_other_key_is_ignored():
    stale = packet(0x05, kg=60.0, counter=9)
    client, states = feed([
        {0xBC4D: stale},
        {0xBC4D: stale, 0xBC4F: packet(0x01, kg=81.0, counter=10)},
        {0xBC4D: stale, 0xBC4F: packet(0x05, kg=81.2, counter=11)},
    ])
    assert [s.weight_kg for s in states] == [81.0, 81.2]
    assert client.state.final_weight_kg == 81.2


def test_packets_without_weight_flag_ignored():
    _, states = feed([PRIME, {0xBC64: packet(0x00, kg=50.0, counter=1)}])
    assert states == []


def test_two_scales_do_not_share_callbacks():
    """Fork fix: callbacks and state were class attributes in the library."""
    async def _run():
        a = EufyLifeBLEDevice(model="eufy T9130")
        b = EufyLifeBLEDevice(model="eufy T9130")
        seen_a, seen_b = [], []
        a.register_callback(seen_a.append)
        b.register_callback(seen_b.append)
        for adv in (PRIME, {0xBC64: packet(0x05, kg=70.0, counter=1)}):
            a.update_state_from_advertisement_data(SimpleNamespace(manufacturer_data=adv))
        return a, b, seen_a, seen_b

    a, b, seen_a, seen_b = asyncio.run(_run())
    assert len(seen_a) == 1 and seen_b == []
    assert b.state.weight_kg is None


def test_real_weighing_via_shelly_proxy():
    """Merged manufacturer data as HA shows it (Shelly proxy, 2026-12-18).

    Bytes 0-4 (MAC part) neutralised; the rest as received.
    """
    def real(rest_hex: str) -> bytes:
        return bytes.fromhex("0102030405" + rest_hex)

    live1 = real("000092256b0100b51d00000000")
    live2 = real("00fe90256b0100f11d00000000")
    final = real("009596256b3580731e0000000b1a0000000000")
    client, states = feed([
        {0xBC49: live1},
        {0xBC49: live1, 0xBC4A: live2},
        {0xBC49: live1, 0xBC4A: live2, 0xBC47: final},
    ])
    assert [s.weight_kg for s in states] == [76.65, 77.95]
    assert client.state.final_weight_kg == 77.95
    assert client.state.impedance == 666.7
