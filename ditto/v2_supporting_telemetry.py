"""Optional C2/C5 synthetic readings, sharing the observation source time."""

VERSION = "1.0.0"
FIELD = "supportingTelemetry"
MAX_FLOAT = float.fromhex("0x1.fffffep127")
# Datatype names match the KUKSA SDK. Ranges constrain this wire contract.
SIGNALS = {
    "batteryPercent": (
        "Vehicle.Powertrain.TractionBattery.StateOfCharge.Current", "FLOAT", "percent", 0, 100,
    ),
    "coolantTemperatureCelsius": (
        "Vehicle.Powertrain.CombustionEngine.EngineCoolant.Temperature", "FLOAT", "Celsius", -MAX_FLOAT, MAX_FLOAT,
    ),
    "coolantPressureKpa": (
        "Vehicle.Powertrain.CombustionEngine.EngineCoolant.Pressure", "FLOAT", "kPa", 0, MAX_FLOAT,
    ),
    "frontLeftTirePressureKpa": (
        "Vehicle.Chassis.Axle.Row1.Wheel.Left.Tire.Pressure", "UINT16", "kPa", 0, 65535,
    ),
}


def valid_value(signal, value):
    _, datatype, _, minimum, maximum = SIGNALS[signal]
    kinds = (int,) if datatype == "UINT16" else (int, float)
    return type(value) in kinds and minimum <= value <= maximum


def valid_supporting_telemetry(block):
    if (type(block) is not dict or block.keys() != SIGNALS.keys() | {"schemaVersion"}
            or block["schemaVersion"] != VERSION):
        return False
    for signal in SIGNALS:
        reading = block[signal]
        if type(reading) is not dict or reading.keys() != {"value", "provenance"}:
            return False
        value = reading["value"]
        if value is None:
            if reading["provenance"] != "UNKNOWN":
                return False
        elif reading["provenance"] != "SYNTHETIC" or not valid_value(signal, value):
            return False
    return True
