// Adapted from Bayan's uprotocol-native-rpc-2026-11-17 probe.
// See the V2 uProtocol integration evidence for provenance and permission.
mod backend;
mod bindings {
    include!(concat!(env!("OUT_DIR"), "/bindings/mod.rs"));
}

use bindings::health::{GetVehicleHealthRequest, GetVehicleHealthResponse};
use std::{
    env,
    error::Error,
    fs, io,
    path::PathBuf,
    sync::Arc,
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use tokio::sync::mpsc;
use up_rust::{
    LocalUriProvider, StaticUriProvider, UAttributes, UListener, UMessage, UTransport, UUID,
    communication::{
        CallOptions, InMemoryRpcClient, InMemoryRpcServer, RequestHandler, RpcClient, RpcServer,
        ServiceInvocationError as RpcError, UPayload,
    },
};
use up_transport_mqtt5::{Mqtt5Transport, Mqtt5TransportOptions, SslOptions};

const AUTHORITY: &str = "sdv.diagnostics";
const METHOD: u16 = 0x00a0;
const DEFAULT_DEADLINE_MS: u32 = 1500;
type Result<T> = std::result::Result<T, Box<dyn Error>>;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Vehicle {
    id: &'static str,
    number: u16,
}

impl Vehicle {
    fn parse(id: &str) -> Option<Self> {
        ["vehicle-001", "vehicle-002", "vehicle-003"]
            .into_iter()
            .enumerate()
            .find(|(_, candidate)| *candidate == id)
            .map(|(index, id)| Self {
                id,
                number: index as u16 + 1,
            })
    }

    fn identity(self, server: bool) -> StaticUriProvider {
        let entity = if server { 0xa000 } else { 0xb000 };
        StaticUriProvider::new(AUTHORITY, entity + u32::from(self.number), 1)
    }

    fn principal(self, server: bool) -> String {
        let role = if server { "server" } else { "client" };
        format!("diag-{role}-{:03}", self.number)
    }
}

struct Config {
    broker_uri: String,
    ca: PathBuf,
    secret_dir: PathBuf,
    deadline_ms: u32,
}

impl Config {
    fn load() -> Result<Self> {
        let broker_uri = env::var("SDV_DIAG_MQTT_URI")?;
        let port = broker_uri
            .strip_prefix("ssl://127.0.0.1:")
            .and_then(|value| value.parse::<u16>().ok());
        if port.is_none_or(|port| port == 0) {
            return Err(
                io::Error::other("SDV_DIAG_MQTT_URI must target ssl://127.0.0.1:<port>").into(),
            );
        }
        let deadline_ms = match env::var("SDV_DIAG_DEADLINE_MS") {
            Ok(value) => value.parse()?,
            Err(env::VarError::NotPresent) => DEFAULT_DEADLINE_MS,
            Err(error) => return Err(error.into()),
        };
        if deadline_ms == 0 {
            return Err(io::Error::other("deadline must be positive").into());
        }
        Ok(Self {
            broker_uri,
            ca: env::var("SDV_DIAG_MQTT_CA")?.into(),
            secret_dir: env::var("SDV_DIAG_SECRET_DIR")?.into(),
            deadline_ms,
        })
    }
}

async fn connect(config: &Config, vehicle: Vehicle, server: bool) -> Result<Arc<Mqtt5Transport>> {
    let principal = vehicle.principal(server);
    let secret = fs::read_to_string(config.secret_dir.join(&principal))?;
    let password = secret.trim_end_matches(['\r', '\n']);
    if password.is_empty() {
        return Err(io::Error::other("empty diagnostic broker password").into());
    }
    let mut options = Mqtt5TransportOptions::default();
    let mqtt = &mut options.mqtt_client_options;
    mqtt.broker_uri = config.broker_uri.clone();
    mqtt.client_id = Some(principal.clone());
    mqtt.username = Some(principal);
    mqtt.password = Some(password.into());
    mqtt.clean_start = true;
    mqtt.ssl_options = Some(SslOptions {
        ca_path: None,
        trust_store_path: Some(config.ca.clone()),
        key_store_path: None,
        private_key_path: None,
        private_key_pwd: None,
        enable_hostname_verification: true,
    });
    let transport = Arc::new(Mqtt5Transport::new(options, AUTHORITY).await?);
    transport.connect().await?;
    Ok(transport)
}

struct GetVehicleHealth {
    vehicle: Vehicle,
    backend_port: u16,
    deadline_ms: u32,
}

fn request_budget(id: &UUID, ttl: u32, limit: u32) -> std::result::Result<Duration, RpcError> {
    let created = id
        .get_time()
        .ok_or_else(|| RpcError::InvalidArgument("invalid request ID".into()))?;
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| RpcError::Internal("invalid system clock".into()))?
        .as_millis();
    let remaining = (u128::from(created) + u128::from(ttl.min(limit))).saturating_sub(now);
    if remaining == 0 {
        return Err(RpcError::DeadlineExceeded);
    }
    Ok(Duration::from_millis(
        remaining.min(u128::from(limit)) as u64
    ))
}

fn validate_request(
    request: &GetVehicleHealthRequest,
    vehicle: Vehicle,
) -> std::result::Result<(), RpcError> {
    let requested = Vehicle::parse(&request.vehicle_id)
        .ok_or_else(|| RpcError::NotFound("unknown vehicle".into()))?;
    if requested != vehicle {
        return Err(RpcError::PermissionDenied(
            "request vehicle does not match method".into(),
        ));
    }
    match (&request.action_id, &request.trace_id) {
        (None, None) => Ok(()),
        (Some(action), Some(trace)) if !action.is_empty() && !trace.is_empty() => Ok(()),
        _ => Err(RpcError::InvalidArgument(
            "action and trace IDs must be a nonempty pair".into(),
        )),
    }
}

#[async_trait::async_trait]
impl RequestHandler for GetVehicleHealth {
    async fn handle_request(
        &self,
        resource_id: u16,
        attributes: &UAttributes,
        payload: Option<UPayload>,
    ) -> std::result::Result<Option<UPayload>, RpcError> {
        let source = self.vehicle.identity(false).get_source_uri();
        let sink = self.vehicle.identity(true).get_resource_uri(METHOD);
        if resource_id != METHOD
            || attributes.source.as_ref() != Some(&source)
            || attributes.sink.as_ref() != Some(&sink)
        {
            return Err(RpcError::PermissionDenied(
                "request route does not match vehicle".into(),
            ));
        }
        let invalid = || RpcError::InvalidArgument("expected GetVehicleHealthRequest".into());
        let id = attributes.id.as_ref().ok_or_else(invalid)?;
        let budget = request_budget(id, attributes.ttl.unwrap_or_default(), self.deadline_ms)?;
        let request: GetVehicleHealthRequest = payload
            .ok_or_else(invalid)?
            .extract_protobuf()
            .map_err(|_| invalid())?;
        validate_request(&request, self.vehicle)?;
        let state = tokio::time::timeout(
            budget,
            backend::read(self.backend_port, self.vehicle, budget),
        )
        .await
        .map_err(|_| RpcError::DeadlineExceeded)??;
        let mut response = state.into_response(self.vehicle)?;
        response.request_id = id.to_hyphenated_string();
        response.action_id = request.action_id;
        response.trace_id = request.trace_id;
        UPayload::try_from_protobuf(response)
            .map(Some)
            .map_err(|_| RpcError::Internal("could not serialize health response".into()))
    }
}

async fn serve(config: &Config, vehicle: Vehicle) -> Result<()> {
    let backend_port = env::var("SDV_DIAG_BACKEND_PORT")?.parse()?;
    let transport = connect(config, vehicle, true).await?;
    let identity = Arc::new(vehicle.identity(true));
    let rpc = InMemoryRpcServer::new(transport.clone(), identity.clone());
    let caller = vehicle.identity(false).get_source_uri();
    rpc.register_endpoint(
        Some(&caller),
        METHOD,
        Arc::new(GetVehicleHealth {
            vehicle,
            backend_port,
            deadline_ms: config.deadline_ms,
        }),
    )
    .await?;
    println!("READY {}", identity.get_resource_uri(METHOD).to_uri(true));
    tokio::signal::ctrl_c().await?;
    transport.shutdown().await;
    Ok(())
}

struct ResponseEnvelope {
    request: UUID,
    response: mpsc::Sender<UUID>,
}

#[async_trait::async_trait]
impl UListener for ResponseEnvelope {
    async fn on_receive(&self, message: UMessage) {
        if let Some(attributes) = message.attributes.as_ref()
            && attributes.reqid.as_ref() == Some(&self.request)
            && let Some(id) = attributes.id.as_ref()
            && id != &self.request
        {
            let _ = self.response.try_send(id.clone());
        }
    }
}

async fn query(config: &Config, vehicle: Vehicle, request: GetVehicleHealthRequest) -> Result<()> {
    let transport = connect(config, vehicle, false).await?;
    let identity = Arc::new(vehicle.identity(false));
    let method = vehicle.identity(true).get_resource_uri(METHOD);
    let rpc = InMemoryRpcClient::new(transport.clone(), identity.clone()).await?;
    let id = UUID::build();
    let (response, mut envelopes) = mpsc::channel(1);
    transport
        .register_listener(
            &method,
            Some(&identity.get_source_uri()),
            Arc::new(ResponseEnvelope {
                request: id.clone(),
                response,
            }),
        )
        .await?;
    let start = std::time::Instant::now();
    let deadline = Duration::from_millis(u64::from(config.deadline_ms));
    let result = tokio::time::timeout(deadline, async {
        let options = CallOptions::for_rpc_request(config.deadline_ms, Some(id.clone()), None, None);
        let payload = UPayload::try_from_protobuf(request.clone())?;
        let response: GetVehicleHealthResponse = rpc.invoke_method(method, options, Some(payload))
            .await?.ok_or_else(|| io::Error::other("missing response payload"))?.extract_protobuf()?;
        let request_id = id.to_hyphenated_string();
        if response.request_id != request_id || response.vehicle_id != vehicle.id
            || response.action_id != request.action_id || response.trace_id != request.trace_id
        {
            return Err(io::Error::other("response correlation or identity mismatch").into());
        }
        let envelope = envelopes.recv().await
            .ok_or_else(|| io::Error::other("missing correlated response envelope"))?;
        println!("{}", serde_json::json!({
            "vehicleId": response.vehicle_id, "healthStatus": response.health_status,
            "availability": response.availability, "activeFaults": response.active_faults.as_ref().map(|f| &f.codes),
            "recoveryState": response.recovery_state, "recoveryStartedAt": response.recovery_started_at,
            "sourceTimestamp": response.source_timestamp, "sourceSilent": response.source_silent,
            "lastEventId": response.last_event_id, "requestId": request_id,
            "responseId": envelope.to_hyphenated_string(), "actionId": response.action_id,
            "traceId": response.trace_id, "elapsedMs": start.elapsed().as_millis(),
        }));
        Ok(())
    }).await.unwrap_or_else(|_| Err(RpcError::DeadlineExceeded.into()));
    if result.is_err() {
        eprintln!("RPC failed after {} ms", start.elapsed().as_millis());
    }
    transport.shutdown().await;
    result
}

#[tokio::main]
async fn main() -> Result<()> {
    let args: Vec<_> = env::args().skip(1).collect();
    let [role, id, rest @ ..] = args.as_slice() else {
        return Err(io::Error::other(
            "usage: vehicle-health-rpc serve|query vehicle-00N [action-id trace-id]",
        )
        .into());
    };
    let vehicle = Vehicle::parse(id).ok_or_else(|| io::Error::other("unknown vehicle"))?;
    let config = Config::load()?;
    match (role.as_str(), rest) {
        ("serve", []) => serve(&config, vehicle).await,
        ("query", [] | [_, _]) => {
            query(
                &config,
                vehicle,
                GetVehicleHealthRequest {
                    vehicle_id: id.clone(),
                    action_id: rest.first().cloned(),
                    trace_id: rest.get(1).cloned(),
                    ..Default::default()
                },
            )
            .await
        }
        _ => Err(
            io::Error::other("expected serve or query with an optional action/trace pair").into(),
        ),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn matches_all_documented_vehicle_identities() {
        for i in 1..=3 {
            let vehicle = Vehicle::parse(&format!("vehicle-{i:03}")).unwrap();
            assert_eq!(
                vehicle.identity(true).get_resource_uri(METHOD).to_uri(true),
                format!("up://sdv.diagnostics/A00{i}/1/A0")
            );
            assert_eq!(
                vehicle.identity(false).get_source_uri().to_uri(true),
                format!("up://sdv.diagnostics/B00{i}/1/0")
            );
        }
    }

    #[test]
    fn rejects_unknown_and_cross_vehicle_requests_and_incomplete_correlation() {
        let vehicle = Vehicle::parse("vehicle-001").unwrap();
        let mut request = GetVehicleHealthRequest::new();
        assert!(matches!(
            validate_request(&request, vehicle),
            Err(RpcError::NotFound(_))
        ));
        request.vehicle_id = "vehicle-002".into();
        assert!(matches!(
            validate_request(&request, vehicle),
            Err(RpcError::PermissionDenied(_))
        ));
        request.vehicle_id = "vehicle-001".into();
        request.action_id = Some("action".into());
        assert!(matches!(
            validate_request(&request, vehicle),
            Err(RpcError::InvalidArgument(_))
        ));
        request.trace_id = Some("trace".into());
        assert!(validate_request(&request, vehicle).is_ok());
    }
}
