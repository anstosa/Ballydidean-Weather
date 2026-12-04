package farm.ballydidean.weather.wear.data

import farm.ballydidean.weather.widget.WidgetForecastDecoder
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.URL
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.TimeoutException
import java.util.concurrent.atomic.AtomicReference

sealed interface WearFetchResult {
    data class Success(val bytes: ByteArray) : WearFetchResult

    data class Failure(
        val outcome: WearAttemptOutcome,
        val retry: Boolean
    ) : WearFetchResult
}

internal fun interface WearConnectionFactory {
    // open one connection for the fixed public endpoint
    fun open(url: URL): HttpURLConnection
}

class WearForecastClient internal constructor(
    private val endpoint: String = ENDPOINT,
    private val deadlineMillis: Long = TOTAL_DEADLINE_MS,
    private val connectionFactory: WearConnectionFactory = WearConnectionFactory { url ->
        // use the platform transport without cookies or redirects
        url.openConnection() as HttpURLConnection
    },
    private val blockingFetch: (() -> WearFetchResult)? = null
) {
    // fetch and validate one public forecast within the total deadline
    fun fetch(): WearFetchResult {
        val activeConnection = AtomicReference<HttpURLConnection?>()
        val executor = Executors.newSingleThreadExecutor { runnable ->
            // isolate the blocking platform transport from workmanager's thread
            Thread(runnable, "weather-wear-fetch").apply { isDaemon = true }
        }
        val future = executor.submit<WearFetchResult> {
            // allow deterministic tests without opening a socket
            blockingFetch?.invoke() ?: performFetch(activeConnection)
        }
        return try {
            future.get(deadlineMillis, TimeUnit.MILLISECONDS)
        } catch (_: TimeoutException) {
            activeConnection.get()?.disconnect()
            future.cancel(true)
            WearFetchResult.Failure(WearAttemptOutcome.TIMEOUT, retry = true)
        } catch (_: Exception) {
            WearFetchResult.Failure(WearAttemptOutcome.NETWORK, retry = true)
        } finally {
            executor.shutdownNow()
        }
    }

    // execute the fixed cookie-free https request
    private fun performFetch(activeConnection: AtomicReference<HttpURLConnection?>): WearFetchResult {
        val startedAt = System.nanoTime()
        val connection = try {
            connectionFactory.open(URL(endpoint))
        } catch (_: IOException) {
            return WearFetchResult.Failure(WearAttemptOutcome.NETWORK, retry = true)
        }
        activeConnection.set(connection)
        return try {
            connection.instanceFollowRedirects = false
            connection.useCaches = false
            connection.requestMethod = "GET"
            connection.setRequestProperty("Accept", "application/json")
            connection.connectTimeout = remainingMillis(startedAt)
            connection.readTimeout = remainingMillis(startedAt)
            val status = connection.responseCode
            // reject redirects and non-success responses
            if (status != HttpURLConnection.HTTP_OK) {
                return WearFetchResult.Failure(WearAttemptOutcome.HTTP, retry = status >= 500)
            }
            val contentType = connection.contentType?.substringBefore(';')?.trim()?.lowercase()
            // accept only the documented json response
            if (contentType != "application/json") {
                return WearFetchResult.Failure(WearAttemptOutcome.INVALID, retry = false)
            }
            val contentLength = connection.contentLengthLong
            // reject known oversized bodies before allocation
            if (contentLength > WidgetForecastDecoder.MAX_BYTES) {
                return WearFetchResult.Failure(WearAttemptOutcome.TOO_LARGE, retry = false)
            }
            connection.inputStream.use { stream ->
                val bytes = readBounded(stream, contentLength, startedAt) { timeout ->
                    // shrink each read timeout to the remaining total budget
                    connection.readTimeout = timeout
                }
                validate(bytes)
            }
        } catch (_: TooLargeException) {
            WearFetchResult.Failure(WearAttemptOutcome.TOO_LARGE, retry = false)
        } catch (_: DeadlineExceededException) {
            WearFetchResult.Failure(WearAttemptOutcome.TIMEOUT, retry = true)
        } catch (_: SocketTimeoutException) {
            WearFetchResult.Failure(WearAttemptOutcome.TIMEOUT, retry = true)
        } catch (_: IOException) {
            WearFetchResult.Failure(WearAttemptOutcome.NETWORK, retry = true)
        } finally {
            activeConnection.compareAndSet(connection, null)
            connection.disconnect()
        }
    }

    // read a response through one byte and time budget
    internal fun readBounded(
        stream: InputStream,
        contentLength: Long,
        startedAt: Long,
        updateReadTimeout: (Int) -> Unit = {}
    ): ByteArray {
        val initialSize = if (contentLength in 1..WidgetForecastDecoder.MAX_BYTES.toLong()) contentLength.toInt() else 8_192
        val output = ByteArrayOutputStream(initialSize)
        val buffer = ByteArray(8_192)
        // stop only at a clean end of stream
        while (true) {
            updateReadTimeout(remainingMillis(startedAt))
            val count = stream.read(buffer)
            // complete at end of stream
            if (count < 0) {
                break
            }
            // reject streaming overflow without retaining bytes
            if (output.size() + count > WidgetForecastDecoder.MAX_BYTES) {
                throw TooLargeException()
            }
            output.write(buffer, 0, count)
        }
        return output.toByteArray()
    }

    // classify contract failures without leaking parser details
    internal fun validate(bytes: ByteArray): WearFetchResult {
        return try {
            WidgetForecastDecoder.decode(bytes)
            WearFetchResult.Success(bytes)
        } catch (_: IllegalArgumentException) {
            WearFetchResult.Failure(WearAttemptOutcome.INVALID, retry = false)
        }
    }

    // compute the remaining whole-request budget
    private fun remainingMillis(startedAt: Long): Int {
        val elapsedMillis = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - startedAt)
        val remaining = deadlineMillis - elapsedMillis
        // fail instead of silently extending the deadline
        if (remaining <= 0) {
            throw DeadlineExceededException()
        }
        return remaining.coerceAtMost(Int.MAX_VALUE.toLong()).toInt()
    }

    private class DeadlineExceededException : IOException()
    private class TooLargeException : IOException()

    companion object {
        const val ENDPOINT = "https://weather.ballydidean.farm/api/v3/sites/ballydidean/widget-forecast"
        private const val TOTAL_DEADLINE_MS = 8_000L
    }
}
