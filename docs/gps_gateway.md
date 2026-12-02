# GPS Gateway Framework

## Architecture Overview
The GPS Gateway Framework resides in the `infrastructure/gps/` boundary layer. It is responsible for ingesting vendor-specific telemetry payloads, normalizing them into a consistent structure, and generating immutable Operational Events for downstream consumption by the Fleet Intelligence Engine.

It provides a hardware-agnostic abstraction for GPS devices and tracking platforms.

### Scope and Boundaries
**The GPS Gateway Framework DOES:**
- Validate incoming vendor payloads for generic structural integrity (e.g. lat/lon bounds).
- Normalize coordinate precision, timestamps, and speeds into standardized units.
- Parse telemetry fields into a strict `GPSPosition` model centered on the provider device identifier (IMEI).
- Expose `ProviderCapabilities` to denote which fields are supported.
- Emit purely observational Operational Events like `PositionRecorded` and `IgnitionStateChanged`.

**The GPS Gateway Framework DOES NOT:**
- Map Device IMEIs to FleetGuard `vehicle_id`s. This is the responsibility of the Device Mapping Service.
- Calculate business logic, driver behaviors (harsh braking), or fuel theft.
- Execute intelligence rule engines.

## Processing Lifecycle

```mermaid
sequenceDiagram
    participant Source as Vendor Webhook
    participant Executor as GPSGatewayExecutor
    participant Registry as GPSProviderRegistry
    participant Provider as BaseGPSProvider

    Source->>Executor: process_payload(provider_key, raw_json)
    Executor->>Registry: get_provider(provider_key)
    Registry-->>Executor: Provider Instance
    
    Executor->>Provider: validate(raw_json)
    Executor->>Provider: normalize(raw_json)
    Provider-->>Executor: GPSPosition

    Executor->>Executor: Map GPSPosition to OperationalEvents
    Executor-->>Source: GPSProcessingResult (Success/Fail)
```

## Immutable Data Models
- **`ProviderCapabilities`**: Declarative flags identifying if a hardware provider supports attributes like `ignition`, `heading`, or `altitude`.
- **`GPSPosition`**: The intermediate normalized representation containing common telemetry data fields. Always uses provider-native identifiers (like IMEI).
- **`GPSProcessingResult`**: Wrapper containing generated events and explicit `GPSProcessingStatus` enums (`SUCCESS`, `VALIDATION_FAILED`, etc.)
- **Operational Events (`events.py`)**: Emits `PositionRecorded` and `IgnitionStateChanged`.

## Normalization Standards
- **Coordinates**: Decimal degrees, bounded to -90/90 and -180/180, rounded to 6 decimals.
- **Speed**: Always converted to `km/h`.
- **Timestamps**: Always converted to UTC `datetime` objects.
- **Heading**: Constrained to 0-360 degrees.
- **Ignition**: Boolean (`True`/`False`).

## Extension Guide
To add a new GPS provider (e.g. `CalAmp`):
1. Create `calamp.py` in `providers/` extending `BaseGPSProvider`.
2. Define the provider's `key()` (e.g. "calamp").
3. Declare `capabilities()` (e.g., if it doesn't support heading, set `supports_heading=False`).
4. Implement `.validate()` using `validate_telemetry_payload`.
5. Implement `.normalize()` converting CalAmp's JSON structure into a `GPSPosition` utilizing the functions in `normalizers.py`.
6. Register the provider in `GPSProviderRegistry`.

## Anti-Patterns
- **Injecting `vehicle_id`**: Do NOT attempt to query the database inside the provider or executor to resolve the FleetGuard `vehicle_id`. The GPS layer operates strictly on device IDs. Downstream systems resolve the vehicle.
- **Overlapping Events**: Emitting `VehicleLocationUpdated` in addition to `PositionRecorded` breaks single-responsibility event boundaries. Keep events strictly factual.

## Driver App Location Pipeline

The Driver App uses a separate authenticated upload path from hardware-provider webhooks:

1. The background location service persists each GPS fix in the local SQLite queue before attempting upload. Offline fixes remain queued.
2. Uploads include a per-sample event ID, a per-install device ID, and a local sequence number. Retries are deduplicated by the backend; unavailable or out-of-range battery readings are sent as `null`.
3. The backend derives the driver and company from the authenticated session. It associates a sample with a trip only when its recorded timestamp falls within one unambiguous trip interval, and it does not replace a newer live position with an older queued point.
4. `timestamp` is the device-recorded time; `received_at` is the server receipt time. Use the former for trip history and the latter for ingestion diagnostics.

Android map tiles require a Google Maps key supplied through the untracked `android/local.properties` file (`MAPS_API_KEY=...`) or the build environment (`MAPS_API_KEY`). Do not commit the key. A build without it still supports location capture and upload, but the navigation screen reports that the map is not configured rather than presenting an empty map as working navigation.

The Owner Dashboard consumes company-scoped location WebSocket events and polls the live tracking endpoint every 30 seconds as a recovery path. It rejects invalid coordinates before map rendering and keeps the last known map state visible with an error notice if a refresh fails.
