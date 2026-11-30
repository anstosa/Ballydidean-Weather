//! Shared process-level shutdown from the service manager's real Unix signals.

use std::{
    future::{Future, poll_fn},
    io,
    pin::Pin,
    task::Poll,
    time::Duration,
};

use tokio::signal::unix::{Signal, SignalKind, signal};

/// Own both signal subscriptions before any service resource is started.
pub struct NativeProcessShutdown {
    interrupt: Signal,
    terminate: Signal,
}

impl NativeProcessShutdown {
    /// Register SIGINT and SIGTERM in the current native runtime.
    pub fn register() -> io::Result<Self> {
        Ok(Self {
            interrupt: signal(SignalKind::interrupt())?,
            terminate: signal(SignalKind::terminate())?,
        })
    }

    /// Wait for either source signal and let the process's retained owners drain.
    pub async fn wait(mut self) {
        poll_fn(|context| {
            // both receivers subscribe to the same runtime wakeup and finish only once
            if self.interrupt.poll_recv(context).is_ready()
                || self.terminate.poll_recv(context).is_ready()
            {
                Poll::Ready(())
            } else {
                Poll::Pending
            }
        })
        .await;
    }
}

/// Deliver signals queued during blocking startup before admitting optional work.
pub(crate) async fn queued_shutdown_before_optional_work(
    mut shutdown: Pin<&mut impl Future<Output = ()>>,
) -> bool {
    // a positive timer lets the current-thread driver publish already queued signals
    let mut driver_turn = std::pin::pin!(tokio::time::sleep(Duration::from_millis(1)));
    poll_fn(|context| {
        // the signal must win if both driver events are ready
        if shutdown.as_mut().poll(context).is_ready() {
            return Poll::Ready(true);
        }
        driver_turn.as_mut().poll(context).map(|()| false)
    })
    .await
}

#[cfg(test)]
mod tests {
    use std::{env, process::Command};

    use super::*;
    use crate::NativeBackendRuntime;

    /// Deliver both real signals already queued before optional startup admission.
    #[test]
    fn process_shutdown_accepts_sigint_and_sigterm() {
        const CHILD_SIGNAL: &str = "WEATHER_TEST_NATIVE_SHUTDOWN_SIGNAL";
        // only the isolated child may change the process-wide signal subscriptions
        if let Ok(value) = env::var(CHILD_SIGNAL) {
            let signal = value.parse::<i32>().expect("test signal");
            let runtime = NativeBackendRuntime::new().expect("runtime");
            runtime.block_on(async {
                let shutdown = NativeProcessShutdown::register().expect("signals registered");
                // SAFETY: raise acts on this isolated child after both subscriptions exist.
                assert_eq!(unsafe { libc::raise(signal) }, 0);
                let mut shutdown = std::pin::pin!(shutdown.wait());
                assert!(
                    queued_shutdown_before_optional_work(shutdown.as_mut()).await,
                    "queued stop must prevent optional startup work",
                );
            });
            return;
        }
        // distinguish the signals; each child exits after receiving only one
        for signal in [libc::SIGINT, libc::SIGTERM] {
            let output = Command::new(env::current_exe().expect("test executable"))
                .args([
                    "--exact",
                    "native_process_shutdown::tests::process_shutdown_accepts_sigint_and_sigterm",
                    "--nocapture",
                ])
                .env(CHILD_SIGNAL, signal.to_string())
                .output()
                .expect("isolated signal test");
            assert!(
                output.status.success(),
                "{}",
                String::from_utf8_lossy(&output.stdout)
            );
        }
    }

    /// Ordinary startup proceeds without consuming a later stop notification.
    #[test]
    fn optional_startup_leaves_the_unready_shutdown_future_reusable() {
        let runtime = NativeBackendRuntime::new().expect("runtime");
        runtime.block_on(async {
            let (send, receive) = tokio::sync::oneshot::channel();
            // retain the same signal future across both startup and the retained event loop
            let mut shutdown = std::pin::pin!(async {
                receive.await.expect("retained stop");
            });
            assert!(!queued_shutdown_before_optional_work(shutdown.as_mut()).await);
            send.send(()).expect("the original receiver is still owned");
            tokio::time::timeout(Duration::from_secs(2), shutdown)
                .await
                .expect("later stop reached the original shutdown future");
        });
    }
}
