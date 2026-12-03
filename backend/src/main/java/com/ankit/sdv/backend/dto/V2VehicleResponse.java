package com.ankit.sdv.backend.dto;

import com.fasterxml.jackson.annotation.JsonInclude;
import java.math.BigInteger;
import java.util.List;

@JsonInclude(JsonInclude.Include.ALWAYS)
public record V2VehicleResponse(String vehicleId, String thingId, String healthStatus,
        String availability, List<String> activeFaults, V1VehicleResponse.Lidar lidar,
        String sourceTimestamp, String lastEventId, String sessionId, BigInteger sessionGeneration,
        BigInteger sequence, BigInteger frame, String recoveryState, String recoveryStartedAt,
        Boolean sourceSilent, Telemetry telemetry) implements VehicleProjection {

    public enum Provenance { CARLA, SYNTHETIC, UNKNOWN }

    @JsonInclude(JsonInclude.Include.ALWAYS)
    public record Telemetry(Double speedKmh, Double batteryPercent, Double coolantTemperatureCelsius,
            Double coolantPressureKpa, Integer frontLeftTirePressureKpa, SignalProvenance provenance) {
        public static Telemetry fromObservation(Double speedKmh, Provenance origin) {
            return fromObservation(speedKmh, origin, null, null, null, null);
        }

        public static Telemetry fromObservation(Double speedKmh, Provenance origin, Double batteryPercent,
                Double coolantTemperatureCelsius, Double coolantPressureKpa, Integer frontLeftTirePressureKpa) {
            return new Telemetry(speedKmh, batteryPercent, coolantTemperatureCelsius, coolantPressureKpa,
                    frontLeftTirePressureKpa, new SignalProvenance(
                    speedKmh == null ? Provenance.UNKNOWN : origin,
                    syntheticIfKnown(batteryPercent), syntheticIfKnown(coolantTemperatureCelsius),
                    syntheticIfKnown(coolantPressureKpa), syntheticIfKnown(frontLeftTirePressureKpa), origin));
        }

        private static Provenance syntheticIfKnown(Number value) {
            return value == null ? Provenance.UNKNOWN : Provenance.SYNTHETIC;
        }

        public Telemetry withoutValues() {
            return fromObservation(null, provenance.lidar());
        }
    }

    public record SignalProvenance(Provenance speedKmh, Provenance batteryPercent,
            Provenance coolantTemperatureCelsius, Provenance coolantPressureKpa,
            Provenance frontLeftTirePressureKpa, Provenance lidar) {}

    public static V2VehicleResponse unavailable(String vehicleId, String thingId) {
        return new V2VehicleResponse(vehicleId, thingId, null, "UNAVAILABLE", null, null, null,
                null, null, null, null, null, null, null, null, Telemetry.fromObservation(null, Provenance.UNKNOWN));
    }
}
