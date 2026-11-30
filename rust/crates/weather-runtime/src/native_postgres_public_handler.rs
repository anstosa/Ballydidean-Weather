//! Serve concrete PostgreSQL-backed public requests without blocking Hyper's listener runtime.

use hyper::{Method, Request, Response, body::Incoming};
use std::{
    cell::RefCell,
    rc::Rc,
    sync::{Arc, Mutex},
};
use tokio::sync::{Semaphore, TryAcquireError};
use weather_api::{
    AdmittedPrivateRouteAuthority, InactiveForecastServiceRuntime, PrivateServiceListenerOwner,
    WeatherServiceBoundaries, WeatherServiceRainFallbackDiagnostic,
};
use weather_contracts::JsonValue;
use weather_database::ProcessMigrationArtifactFilesystem;

use crate::{
    ApiProcessMigrationSource, FilesystemWeatherServiceExternal, NativeApiTimeValues,
    NativeHttpBody, NativePostgresPool, NativePublicApiHttpRequest, NativePublicApiIngressError,
    NativeRuntimeMaterial, NativeWeatherServiceWireEncoder, NativeWirePrimitives,
    PreparedPublicWeatherApi, WeatherApiProcessClock, native_json::encode_ordered_json,
    system_worker_health_milliseconds,
};

const PUBLIC_REQUEST_WORKERS: usize = 10;

/// Concrete native external values for PostgreSQL public API repositories.
pub type NativePostgresApiExternal = FilesystemWeatherServiceExternal<
    ApiProcessMigrationSource,
    ProcessMigrationArtifactFilesystem,
    NativeRuntimeMaterial,
    NativeRuntimeMaterial,
    NativeWirePrimitives,
    NativeRuntimeMaterial,
>;

/// Bind the original public repository to the native migration digest, time and canary state owner.
pub fn native_postgres_api_external(
    source: ApiProcessMigrationSource,
) -> NativePostgresApiExternal {
    FilesystemWeatherServiceExternal::current_process(
        source,
        NativeRuntimeMaterial,
        NativeRuntimeMaterial,
        NativeWirePrimitives,
        NativeRuntimeMaterial,
    )
}

/// The actual prepared native public app bound to the admitted process pool and immutable models.
pub type NativePostgresPublicApi =
    PreparedPublicWeatherApi<NativePostgresPool, NativePostgresApiExternal>;

/// One request worker retains its existing application, encoder buffer and process clock.
struct NativePublicRequestWorker {
    application: NativePostgresPublicApi,
    encoder: NativeWeatherServiceWireEncoder<NativeWirePrimitives>,
    clock: WeatherApiProcessClock<NativeWirePrimitives>,
    inactive: InactiveForecastServiceRuntime,
}

impl NativePublicRequestWorker {
    /// Clone only shared process resources and prepare one independently reusable request worker.
    fn new(application: &NativePostgresPublicApi, source: ApiProcessMigrationSource) -> Self {
        let inactive = InactiveForecastServiceRuntime::from_startup(application.snapshots());
        Self {
            application: application.worker_with_values(native_postgres_api_external(source)),
            encoder: NativeWeatherServiceWireEncoder::new(NativeWirePrimitives),
            clock: WeatherApiProcessClock::new(
                NativeWirePrimitives,
                system_worker_health_milliseconds,
            ),
            inactive,
        }
    }

    /// Serve one decoded request without sharing request-local serializer or repository state.
    fn serve(
        &mut self,
        request: NativePublicApiHttpRequest,
        time: &NativeApiTimeValues,
    ) -> Result<Response<NativeHttpBody>, hyper::http::Error> {
        let boundaries = WeatherServiceBoundaries {
            nominal_data_at: None,
            time_resolver: &NativeWirePrimitives,
            history: time,
            tides: time,
            forecast: time,
            forecast_runtime: &self.inactive,
            forecast_wind_runtime: None,
            forecast_temperature_runtime: None,
            forecast_rain_runtime: None,
            trends: time,
            daily_precipitation: time,
            rain_collection: time,
            forecast_observation: time,
            version: None,
        };
        request.serve_api_listener(
            &mut self.application,
            AdmittedPrivateRouteAuthority::admitted(
                PrivateServiceListenerOwner::ForecastObservationProjection,
            ),
            &mut self.clock,
            &boundaries,
            &mut self.encoder,
            &mut report_rain_diagnostic,
        )
    }
}

/// Record the existing bounded public rain fallback diagnostic without emitting provider content.
fn report_rain_diagnostic(diagnostic: WeatherServiceRainFallbackDiagnostic) -> Result<(), ()> {
    use std::io::Write as _;
    let line = rain_fallback_diagnostic(diagnostic).ok_or(())?;
    std::io::stderr().lock().write_all(&line).map_err(|_| ())
}

/// Preserve the Node diagnostic field order, with operation appended after status.
fn rain_fallback_diagnostic(diagnostic: WeatherServiceRainFallbackDiagnostic) -> Option<Vec<u8>> {
    // encode text with the same JavaScript-compatible primitive as the other diagnostics
    let text = |value: &str| JsonValue::String(value.encode_utf16().collect());
    // keep each field in insertion order
    let field = |key: &str, value| (key.encode_utf16().collect(), value);
    encode_ordered_json(&JsonValue::Object(vec![
        field("errorCode", text(diagnostic.error_code)),
        field("errorName", text(diagnostic.error_name)),
        field("event", text(diagnostic.event)),
        field("method", text(diagnostic.method)),
        field("status", JsonValue::Number(f64::from(diagnostic.status))),
        field("operation", text(diagnostic.operation)),
    ]))
}

/// Reuse bounded native request workers and let Hyper poll unrelated connections during SQL waits.
#[derive(Clone)]
pub struct NativePostgresPublicHandler {
    source: Arc<ApiProcessMigrationSource>,
    time: NativeApiTimeValues,
    permits: Arc<Semaphore>,
    idle: Arc<Mutex<Vec<NativePublicRequestWorker>>>,
}

impl NativePostgresPublicHandler {
    /// Create lazy request lanes bounded by the same maximum as the actual process database pool.
    pub fn new(source: ApiProcessMigrationSource) -> Self {
        Self::with_time_values(source, NativeApiTimeValues::default())
    }

    /// Retain the calendar cache already shared by installed model admission.
    pub fn with_time_values(source: ApiProcessMigrationSource, time: NativeApiTimeValues) -> Self {
        Self {
            source: Arc::new(source),
            time,
            permits: Arc::new(Semaphore::new(PUBLIC_REQUEST_WORKERS)),
            idle: Arc::new(Mutex::new(Vec::with_capacity(PUBLIC_REQUEST_WORKERS))),
        }
    }

    /// Serve the real public API request using an independent worker over the same retained pool.
    pub async fn serve(
        &self,
        request: Request<Incoming>,
        application: Rc<RefCell<NativePostgresPublicApi>>,
    ) -> Result<Response<NativeHttpBody>, hyper::http::Error> {
        let head = request.method() == Method::HEAD;
        let request = match NativePublicApiHttpRequest::read(request, &NativeWirePrimitives) {
            Ok(request) => request,
            Err(error) => return error.response(head),
        };
        // use the original worker path immediately while capacity is available
        let permit = match Arc::clone(&self.permits).try_acquire_owned() {
            Ok(permit) => permit,
            Err(TryAcquireError::Closed) => return NativePublicApiIngressError.response(head),
            Err(TryAcquireError::NoPermits) => {
                // unmatched routes do not depend on a data lane
                if let Some(response) = request.unmatched_response() {
                    return response;
                }
                // keep real work in the same asynchronously bounded queue
                match Arc::clone(&self.permits).acquire_owned().await {
                    Ok(permit) => permit,
                    Err(_) => return NativePublicApiIngressError.response(head),
                }
            }
        };
        let mut worker = match self.idle.lock() {
            Ok(mut idle) => idle.pop().unwrap_or_else(|| {
                NativePublicRequestWorker::new(&application.borrow(), self.source.as_ref().clone())
            }),
            Err(_) => return NativePublicApiIngressError.response(head),
        };
        let idle = Arc::clone(&self.idle);
        let time = self.time.clone();
        // keep synchronous repository ports off the single Hyper reactor and reuse their worker afterward
        let result = tokio::task::spawn_blocking(move || {
            let _permit = permit;
            let response = worker.serve(request, &time);
            // return the lane even after an ordinary repository or encoding failure
            if let Ok(mut idle) = idle.lock() {
                idle.push(worker);
            }
            response
        })
        .await;
        result.unwrap_or_else(|_| NativePublicApiIngressError.response(head))
    }
    /// Wait until every admitted blocking request returns its retained work permit.
    pub async fn drain(&self) {
        let _ = self
            .permits
            .acquire_many(PUBLIC_REQUEST_WORKERS as u32)
            .await;
    }
}

#[cfg(test)]
mod tests {
    use super::{WeatherServiceRainFallbackDiagnostic, rain_fallback_diagnostic};

    // match the original Node sink through the final newline
    #[test]
    fn rain_fallback_diagnostic_preserves_node_field_order() {
        let diagnostic = WeatherServiceRainFallbackDiagnostic {
            error_code: "rain_sidecar_read_failed",
            error_name: "UnknownError",
            event: "rain_adjustment_fallback",
            method: "GET",
            operation: "sidecar_read",
            status: 200,
        };
        assert_eq!(
            rain_fallback_diagnostic(diagnostic).as_deref().unwrap(),
            b"{\"errorCode\":\"rain_sidecar_read_failed\",\"errorName\":\"UnknownError\",\"event\":\"rain_adjustment_fallback\",\"method\":\"GET\",\"status\":200,\"operation\":\"sidecar_read\"}\n",
        );
    }
}
