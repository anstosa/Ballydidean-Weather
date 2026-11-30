//! Bind incoming HTTP requests to the retained public and observation application owners.

use hyper::{
    Request, Response,
    body::{Bytes, Incoming},
    header::{CONTENT_TYPE, HOST},
};
use weather_api::{
    AdmittedPrivateRouteAuthority, DecodedServiceRequest, FORECAST_OBSERVATION_INPUT_PATH,
    QueryParameter, ServiceRepositoryError, WeatherServiceBoundaries, WeatherServiceClock,
    WeatherServiceRainFallbackDiagnostic, WeatherServiceRepository, WeatherServiceWireEncoder,
    WeatherServiceWireResponse, serve_wire_unmatched_request,
};
use weather_contracts::JsonValue;

use crate::{
    NativeHttpBody, NativeWeatherServiceWireEncoder, NativeWirePrimitives,
    PooledWeatherServiceRepository, PreparedPublicWeatherApi, native_api_http_response,
    native_json::encode_ordered_json,
};

use crate::native_edge_http_request::native_raw_http_target;

const BOUNDARY_ERROR: &[u8] =
    b"{\"error\":{\"code\":\"internal_error\",\"message\":\"Unexpected server error\"}}";

/// Input to the selected Fetch/WHATWG request-target primitive.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct NativeApiRequestTarget<'a> {
    pub method: &'a str,
    pub host: &'a str,
    pub raw_target: &'a str,
}

/// Exact ordered outputs of the previous Request and URLSearchParams boundary.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DecodedNativeApiTarget {
    pub method: String,
    pub pathname: String,
    pub query: Vec<(String, String)>,
}

/// Decode through the selected URL owner instead of substituting HTTP URI path splitting.
pub trait NativeApiRequestTargetOwner {
    /// Preserve normalization, percent decoding, repeated query keys and Fetch method admission.
    fn decode_target(&self, target: NativeApiRequestTarget<'_>) -> Option<DecodedNativeApiTarget>;
}

/// A completely decoded incoming API request, independent of the socket or unread body.
pub struct NativePublicApiHttpRequest {
    target: DecodedNativeApiTarget,
}

impl NativePublicApiHttpRequest {
    /// Adapt raw request metadata exactly as the original Node-to-Fetch server boundary.
    pub fn read<Owner: NativeApiRequestTargetOwner>(
        request: Request<Incoming>,
        owner: &Owner,
    ) -> Result<Self, NativePublicApiIngressError> {
        let (parts, _) = request.into_parts();
        let host = match parts.headers.get(HOST) {
            Some(host) => host.to_str().map_err(|_| NativePublicApiIngressError)?,
            None => "localhost",
        };
        // use the same actual HTTP target representation as the public edge
        let raw_target = native_raw_http_target(&parts.uri);
        let target = owner
            .decode_target(NativeApiRequestTarget {
                method: parts.method.as_str(),
                host,
                raw_target: &raw_target,
            })
            .ok_or(NativePublicApiIngressError)?;
        Ok(Self { target })
    }

    /// Select the established Compose-private observation owner on the API listener.
    fn is_private_observation(&self) -> bool {
        self.target.pathname == FORECAST_OBSERVATION_INPUT_PATH
    }

    /// Return a route refusal without borrowing an occupied data worker.
    pub(crate) fn unmatched_response(
        &self,
    ) -> Option<Result<Response<NativeHttpBody>, hyper::http::Error>> {
        let mut encoder = NativeWeatherServiceWireEncoder::new(NativeWirePrimitives);
        let wire =
            serve_wire_unmatched_request(&self.target.method, &self.target.pathname, &mut encoder)?;
        Some(native_api_http_response(wire))
    }

    /// Borrow ordered query fields without changing duplicate or empty values.
    fn with_decoded<Result>(
        &self,
        serve: impl FnOnce(DecodedServiceRequest<'_>) -> Result,
    ) -> Result {
        let query = self
            .target
            .query
            .iter()
            .map(|(name, value)| QueryParameter { name, value })
            .collect::<Vec<_>>();
        serve(DecodedServiceRequest {
            method: &self.target.method,
            pathname: &self.target.pathname,
            query: &query,
        })
    }

    /// Report this request's diagnostics in the original order after encoding.
    fn response(
        &self,
        wire: WeatherServiceWireResponse<'_>,
        report_rain: impl FnOnce(),
    ) -> Result<Response<NativeHttpBody>, hyper::http::Error> {
        // keep diagnostic I/O independent of the public response
        if let Some(error) = wire.repository_failure {
            report_failure(error, &self.target.method, wire.status, None);
        }
        report_rain();
        // the predecessor reports optional temperature operations after rain fallback
        for (operation, error) in wire.temperature_failures.entries() {
            report_failure(error, &self.target.method, wire.status, Some(operation));
        }
        native_api_http_response(wire)
    }

    /// Route public traffic through its real retained query, clock and encoding owners.
    pub fn serve<Pool, External, Encoder>(
        &self,
        app: &mut PreparedPublicWeatherApi<Pool, External>,
        clock: &mut dyn WeatherServiceClock,
        boundaries: &WeatherServiceBoundaries<'_>,
        encoder: &mut Encoder,
    ) -> Result<Response<NativeHttpBody>, hyper::http::Error>
    where
        PooledWeatherServiceRepository<Pool, External>: WeatherServiceRepository,
        Encoder: WeatherServiceWireEncoder,
    {
        self.with_decoded(|request| {
            self.response(app.serve(clock, boundaries, request, encoder), || {})
        })
    }

    /// Keep bounded rain degradation reports in the original public application lane.
    pub fn serve_with_rain_diagnostics<Pool, External, Encoder>(
        &self,
        app: &mut PreparedPublicWeatherApi<Pool, External>,
        clock: &mut dyn WeatherServiceClock,
        boundaries: &WeatherServiceBoundaries<'_>,
        encoder: &mut Encoder,
        report: &mut dyn FnMut(WeatherServiceRainFallbackDiagnostic) -> Result<(), ()>,
    ) -> Result<Response<NativeHttpBody>, hyper::http::Error>
    where
        PooledWeatherServiceRepository<Pool, External>: WeatherServiceRepository,
        Encoder: WeatherServiceWireEncoder,
    {
        self.with_decoded(|request| {
            let mut fallback = None;
            let wire = app.serve_with_rain_diagnostics(
                clock,
                boundaries,
                request,
                encoder,
                &mut |diagnostic| {
                    fallback = Some(diagnostic);
                    Ok(())
                },
            );
            // match the predecessor's primary failure before optional fallback reporting
            self.response(wire, || {
                if let Some(diagnostic) = fallback {
                    let _ = report(diagnostic);
                }
            })
        })
    }

    /// Select the public or Compose-private application owner for API-port traffic.
    pub fn serve_api_listener<Pool, External, Encoder>(
        &self,
        app: &mut PreparedPublicWeatherApi<Pool, External>,
        private_authority: AdmittedPrivateRouteAuthority,
        clock: &mut dyn WeatherServiceClock,
        boundaries: &WeatherServiceBoundaries<'_>,
        encoder: &mut Encoder,
        report: &mut dyn FnMut(WeatherServiceRainFallbackDiagnostic) -> Result<(), ()>,
    ) -> Result<Response<NativeHttpBody>, hyper::http::Error>
    where
        PooledWeatherServiceRepository<Pool, External>: WeatherServiceRepository,
        Encoder: WeatherServiceWireEncoder,
    {
        // retain explicit authority only for the original private observation path
        if self.is_private_observation() {
            self.serve_private_observation(app, private_authority, clock, boundaries, encoder)
        } else {
            self.serve_with_rain_diagnostics(app, clock, boundaries, encoder, report)
        }
    }

    /// Dispatch observations only with the separately admitted application-path authority.
    pub fn serve_private_observation<Pool, External, Encoder>(
        &self,
        app: &mut PreparedPublicWeatherApi<Pool, External>,
        authority: AdmittedPrivateRouteAuthority,
        clock: &mut dyn WeatherServiceClock,
        boundaries: &WeatherServiceBoundaries<'_>,
        encoder: &mut Encoder,
    ) -> Result<Response<NativeHttpBody>, hyper::http::Error>
    where
        PooledWeatherServiceRepository<Pool, External>: WeatherServiceRepository,
        Encoder: WeatherServiceWireEncoder,
    {
        self.with_decoded(|request| {
            self.response(
                app.serve_private_observation(authority, clock, boundaries, request, encoder),
                || {},
            )
        })
    }
}

/// Write one bounded original API diagnostic without affecting the response.
fn report_failure(
    error: ServiceRepositoryError,
    method: &str,
    status: u16,
    operation: Option<&str>,
) {
    use std::io::Write as _;
    // write the encoder's complete line without affecting the original result
    if let Some(line) = failure_diagnostic(error, method, status, operation) {
        let _ = std::io::stderr().lock().write_all(&line);
    }
}

/// Render the original ordered fatal or optional diagnostic without stored content.
fn failure_diagnostic(
    error: ServiceRepositoryError,
    method: &str,
    status: u16,
    operation: Option<&str>,
) -> Option<Vec<u8>> {
    let error_code = error.sqlstate();
    // retain the server driver's original diagnostic name only for a real server code
    let error_name = if error_code.is_some() {
        "error"
    } else {
        "Error"
    };
    // keep method labels inside the original diagnostic vocabulary
    let method = if (1..=16).contains(&method.len())
        && method.bytes().all(|byte| byte.is_ascii_uppercase())
    {
        method
    } else {
        "UNKNOWN"
    };
    let event = operation.map_or("api_request_failed", |_| "temperature_canary_fallback");
    let text = |value: &str| JsonValue::String(value.encode_utf16().collect());
    let member = |key: &str, value| (key.encode_utf16().collect(), value);
    let mut fields = vec![
        member("errorCode", error_code.map_or(JsonValue::Null, text)),
        member("errorName", text(error_name)),
        member("event", text(event)),
        member("method", text(method)),
        member("status", JsonValue::Number(f64::from(status))),
    ];
    // Node appends the optional operation after the primary diagnostic fields
    if let Some(operation) = operation {
        fields.push(member("operation", text(operation)));
    }
    encode_ordered_json(&JsonValue::Object(fields))
}

/// The original server's closed failure before the fetch handler runs.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct NativePublicApiIngressError;

impl NativePublicApiIngressError {
    /// Return the original outer server refusal without invoking repository or URL-dependent logic.
    pub fn response(self, head: bool) -> Result<Response<NativeHttpBody>, hyper::http::Error> {
        let body = if head {
            NativeHttpBody::default()
        } else {
            NativeHttpBody::new(Bytes::from_static(BOUNDARY_ERROR))
        };
        Response::builder()
            .status(500)
            .header(CONTENT_TYPE, "application/json; charset=utf-8")
            .body(body)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Keep the PostgreSQL statement diagnostic in the original stderr format.
    #[test]
    fn repository_timeout_serializes_as_a_node_diagnostic() {
        assert_eq!(
            failure_diagnostic(ServiceRepositoryError::postgres("57014"), "GET", 500, None).as_deref(),
            Some(concat!(r#"{"errorCode":"57014","errorName":"error","event":"api_request_failed","method":"GET","status":500}"#, "\n").as_bytes()),
        );
    }

    /// Keep optional temperature diagnostics in the predecessor's original field order.
    #[test]
    fn optional_temperature_timeout_serializes_after_the_response_status() {
        assert_eq!(
            failure_diagnostic(ServiceRepositoryError::postgres("57014"), "GET", 200, Some("sidecar_read")).as_deref(),
            Some(concat!(r#"{"errorCode":"57014","errorName":"error","event":"temperature_canary_fallback","method":"GET","status":200,"operation":"sidecar_read"}"#, "\n").as_bytes()),
        );
    }
}
