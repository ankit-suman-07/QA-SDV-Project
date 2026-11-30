use crate::{
    Vehicle,
    bindings::health::{ActiveFaults, GetVehicleHealthResponse},
};
use http_body_util::{BodyExt, Empty, Limited};
use hyper::{Request, StatusCode, body::Bytes, client::conn::http1, header};
use hyper_util::rt::TokioIo;
use serde::Deserialize;
use std::{net::Ipv4Addr, time::Duration};
use tokio::net::TcpStream;
use up_rust::communication::ServiceInvocationError as RpcError;

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct State {
    vehicle_id: String,
    health_status: Option<String>,
    availability: String,
    active_faults: Option<Vec<String>>,
    recovery_state: Option<String>,
    recovery_started_at: Option<String>,
    source_timestamp: Option<String>,
    source_silent: Option<bool>,
    last_event_id: Option<String>,
}

impl State {
    pub fn into_response(self, vehicle: Vehicle) -> Result<GetVehicleHealthResponse, RpcError> {
        if self.vehicle_id != vehicle.id {
            return Err(RpcError::Internal(
                "Spring projection vehicle mismatch".into(),
            ));
        }
        if !matches!(
            self.availability.as_str(),
            "AVAILABLE" | "STALE" | "UNAVAILABLE"
        ) {
            return Err(RpcError::Internal("invalid Spring availability".into()));
        }
        Ok(GetVehicleHealthResponse {
            vehicle_id: self.vehicle_id,
            health_status: self.health_status,
            availability: self.availability,
            active_faults: self
                .active_faults
                .map(|codes| ActiveFaults {
                    codes,
                    ..Default::default()
                })
                .into(),
            recovery_state: self.recovery_state,
            recovery_started_at: self.recovery_started_at,
            source_timestamp: self.source_timestamp,
            source_silent: self.source_silent,
            last_event_id: self.last_event_id,
            ..Default::default()
        })
    }
}

pub async fn read(port: u16, vehicle: Vehicle, budget: Duration) -> Result<State, RpcError> {
    let unavailable = |_| RpcError::Unavailable("cannot reach Spring vehicle state".into());
    let stream = TcpStream::connect((Ipv4Addr::LOCALHOST, port))
        .await
        .map_err(|_| RpcError::Unavailable("cannot connect to Spring".into()))?;
    let (mut sender, connection) = http1::handshake(TokioIo::new(stream))
        .await
        .map_err(unavailable)?;
    tokio::spawn(async move {
        let _ = tokio::time::timeout(budget, connection).await;
    });
    let request = Request::get(format!("/api/v2/vehicles/{}/state", vehicle.id))
        .header(header::HOST, format!("127.0.0.1:{port}"))
        .header(header::CONNECTION, "close")
        .body(Empty::<Bytes>::new())
        .map_err(|_| RpcError::Internal("invalid state request".into()))?;
    let response = sender.send_request(request).await.map_err(unavailable)?;
    match response.status() {
        StatusCode::OK => (),
        StatusCode::NOT_FOUND => return Err(RpcError::NotFound("unknown Spring vehicle".into())),
        status if status.is_server_error() => {
            return Err(RpcError::Unavailable("Spring read failed".into()));
        }
        _ => {
            return Err(RpcError::Internal(
                "unexpected Spring response status".into(),
            ));
        }
    }
    let body = Limited::new(response.into_body(), 64 * 1024)
        .collect()
        .await
        .map_err(|_| RpcError::Unavailable("could not read bounded Spring response".into()))?;
    serde_json::from_slice(&body.to_bytes())
        .map_err(|_| RpcError::Internal("invalid Spring projection".into()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn preserves_missing_empty_and_stale_fault_states() {
        let vehicle = Vehicle::parse("vehicle-001").unwrap();
        for (availability, health, faults) in [
            ("AVAILABLE", r#""HEALTHY""#, "[]"),
            ("STALE", r#""CRITICAL""#, r#"["LIDAR_OBSTRUCTION"]"#),
            ("UNAVAILABLE", "null", "null"),
        ] {
            let state: State = serde_json::from_str(&format!(
                r#"{{"vehicleId":"vehicle-001","availability":"{availability}","healthStatus":{health},"activeFaults":{faults}}}"#
            )).unwrap();
            let projected = state.into_response(vehicle).unwrap();
            assert_eq!(projected.availability, availability);
            assert_eq!(
                serde_json::to_string(&projected.health_status).unwrap(),
                health
            );
            let codes = projected.active_faults.as_ref().map(|value| &value.codes);
            assert_eq!(serde_json::to_string(&codes).unwrap(), faults);
        }
    }

    #[test]
    fn rejects_mismatched_upstream_identity() {
        let state: State =
            serde_json::from_str(r#"{"vehicleId":"vehicle-003","availability":"UNAVAILABLE"}"#)
                .unwrap();
        assert!(matches!(
            state.into_response(Vehicle::parse("vehicle-001").unwrap()),
            Err(RpcError::Internal(_))
        ));
    }
}
