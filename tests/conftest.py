"""Load the vendored client without Home Assistant and without bleak.

The advertisement parser never touches Bluetooth, so bleak and
bleak_retry_connector are replaced by empty stand-ins.
"""

import sys
import types
from pathlib import Path

for name, attrs in {
    "bleak": {},
    "bleak.backends": {},
    "bleak.backends.device": {"BLEDevice": object},
    "bleak.backends.scanner": {"AdvertisementData": object},
    "bleak.backends.service": {
        "BleakGATTCharacteristic": object,
        "BleakGATTServiceCollection": object,
    },
    "bleak.exc": {"BleakDBusError": type("BleakDBusError", (Exception,), {})},
    "bleak_retry_connector": {
        "BleakClientWithServiceCache": object,
        "establish_connection": None,
    },
}.items():
    module = types.ModuleType(name)
    module.__dict__.update(attrs)
    sys.modules.setdefault(name, module)

sys.path.insert(0, str(Path(__file__).parent.parent / "custom_components" / "eufylife_ble"))

# The integration's pure modules (measurement, body_composition) as the
# package "eufylife_ble", without running its __init__ (needs Home Assistant).
_package = types.ModuleType("eufylife_ble")
_package.__path__ = [str(Path(__file__).parent.parent / "custom_components" / "eufylife_ble")]
sys.modules.setdefault("eufylife_ble", _package)
