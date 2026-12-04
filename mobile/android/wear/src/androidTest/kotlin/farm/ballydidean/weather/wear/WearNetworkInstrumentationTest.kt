package farm.ballydidean.weather.wear

import androidx.test.platform.app.InstrumentationRegistry
import farm.ballydidean.weather.wear.data.WearAttempt
import farm.ballydidean.weather.wear.data.WearAttemptOutcome
import farm.ballydidean.weather.wear.data.WearFetchResult
import farm.ballydidean.weather.wear.data.WearForecastClient
import farm.ballydidean.weather.wear.data.WearStorage
import farm.ballydidean.weather.widget.RefreshEvidence
import farm.ballydidean.weather.widget.WidgetForecastDecoder
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class WearNetworkInstrumentationTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val storage = WearStorage(context)

    // isolate each direct network assertion from rendered-journey cache state
    @Before
    fun clearCache() {
        storage.clear()
    }

    // remove fetched bytes after each independent-watch network assertion
    @After
    fun cleanCache() {
        storage.clear()
    }

    // fetch valid farm weather over platform https and persist exact success evidence
    @Test
    fun trustedStandaloneFetchAcceptsCanonicalForecast() {
        val result = WearForecastClient(endpoint = endpoint("fixtureOrigin")).fetch()
        assertTrue(result is WearFetchResult.Success)
        val bytes = (result as WearFetchResult.Success).bytes
        assertTrue(bytes.toString(Charsets.UTF_8).contains("\"schemaVersion\": \"weather-widget/v1\""))
        val snapshot = WidgetForecastDecoder.decode(bytes)
        assertNull(snapshot.calendar.overnightEnd)
        val identity = checkNotNull(storage.writeSnapshot(bytes))
        assertTrue(storage.writeAttempt(WearAttempt(snapshot.receivedAt, WearAttemptOutcome.SUCCESS, identity)))
        val cached = storage.readState()
        assertEquals(snapshot.receivedAt, cached.snapshot?.receivedAt)
        assertEquals(RefreshEvidence.BoundSuccess(snapshot.receivedAt), cached.evidence)
    }

    // reject the same valid bytes when the server chain is outside platform trust
    @Test
    fun untrustedStandaloneFetchCannotAcceptBytes() {
        val result = WearForecastClient(endpoint = endpoint("untrustedFixtureOrigin")).fetch()
        assertEquals(WearFetchResult.Failure(WearAttemptOutcome.NETWORK, retry = true), result)
        assertNull(storage.readState().snapshot)
        assertNull(storage.readAttempt())
    }

    // append only the one fixed public route to a runner-supplied origin
    private fun endpoint(argument: String): String {
        val origin = checkNotNull(InstrumentationRegistry.getArguments().getString(argument)) {
            "missing instrumentation argument $argument"
        }
        return origin.removeSuffix("/") + WIDGET_ROUTE
    }

    companion object {
        private const val WIDGET_ROUTE = "/api/v3/sites/ballydidean/widget-forecast"
    }
}
