package farm.ballydidean.weather.wear.data

import farm.ballydidean.weather.widget.ForecastCalendar
import farm.ballydidean.weather.widget.ForecastField
import farm.ballydidean.weather.widget.ForecastHour
import farm.ballydidean.weather.widget.ForecastMode
import farm.ballydidean.weather.widget.ForecastProjector
import farm.ballydidean.weather.widget.ForecastSource
import farm.ballydidean.weather.widget.ForecastStatus
import farm.ballydidean.weather.widget.OvernightProjection
import farm.ballydidean.weather.widget.RefreshEvidence
import farm.ballydidean.weather.widget.TemperatureUnit
import farm.ballydidean.weather.widget.WidgetForecastDecoder
import farm.ballydidean.weather.widget.WidgetForecastSnapshot
import java.io.ByteArrayInputStream
import java.io.IOException
import java.time.Instant
import java.time.LocalDate
import org.junit.Before
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33])
class WearDataTest {
    private val context
        get() = RuntimeEnvironment.getApplication()

    @Before
    // clear only watch-local test state
    fun clearWatchState() {
        WearStorage(context).clear()
        context.getSharedPreferences("weather-wear-preferences", 0).edit().clear().commit()
    }

    @Test
    // reject stale and conflicting callbacks without replacing last-good
    fun snapshotOrderingRejectsRollbackAndEqualReceiptConflict() {
        val existingAt = Instant.parse("2026-01-01T01:00:00Z")
        assertEquals(
            SnapshotWriteDecision.REJECT,
            WearSnapshotOrdering.decide(existingAt, "a", existingAt.minusSeconds(1), "b")
        )
        assertEquals(
            SnapshotWriteDecision.REJECT,
            WearSnapshotOrdering.decide(existingAt, "a", existingAt, "b")
        )
        assertEquals(
            SnapshotWriteDecision.SAME,
            WearSnapshotOrdering.decide(existingAt, "a", existingAt, "a")
        )
        assertEquals(
            SnapshotWriteDecision.ACCEPT,
            WearSnapshotOrdering.decide(existingAt, "a", existingAt.plusSeconds(1), "b")
        )
    }

    @Test
    // bind success only to the exact persisted snapshot identity
    fun refreshEvidenceRejectsAnUnboundSuccess() {
        val attemptedAt = Instant.parse("2026-01-01T01:00:00Z")
        val attempt = WearAttempt(attemptedAt, WearAttemptOutcome.SUCCESS, "a".repeat(64))
        val bound = WearAttemptBinding.bind("a".repeat(64), attempt)
        val mismatched = WearAttemptBinding.bind("b".repeat(64), attempt)
        assertTrue(bound is RefreshEvidence.BoundSuccess)
        assertTrue(mismatched is RefreshEvidence.Failure)
        assertEquals("invalid", (mismatched as RefreshEvidence.Failure).outcome)
    }

    @Test
    // keep failure metadata independent of a last-good identity
    fun failedAttemptNeverBindsSnapshotIdentity() {
        val attemptedAt = Instant.parse("2026-01-01T01:00:00Z")
        val attempt = WearAttempt(attemptedAt, WearAttemptOutcome.NETWORK)
        val evidence = WearAttemptBinding.bind("a".repeat(64), attempt)
        assertTrue(evidence is RefreshEvidence.Failure)
        assertEquals("network", (evidence as RefreshEvidence.Failure).outcome)
        assertNull(attempt.snapshotIdentity)
    }

    @Test
    // reject streamed payloads beyond the public contract ceiling
    fun clientRejectsStreamingOverflow() {
        val bytes = ByteArray(WidgetForecastDecoder.MAX_BYTES + 1)
        val client = WearForecastClient(deadlineMillis = 8_000)
        val error = runCatching {
            client.readBounded(ByteArrayInputStream(bytes), -1, System.nanoTime())
        }.exceptionOrNull()
        assertTrue(error is IOException)
    }

    @Test
    // classify malformed contract bytes without exposing parser errors
    fun clientClassifiesInvalidJson() {
        val result = WearForecastClient(deadlineMillis = 8_000).validate("{}".toByteArray())
        assertEquals(
            WearFetchResult.Failure(WearAttemptOutcome.INVALID, retry = false),
            result
        )
    }

    @Test
    // coalesce repeated refreshes within one minute
    fun refreshCoordinatorUsesOneMinuteAttemptBoundary() {
        val attemptedAt = Instant.parse("2026-01-01T01:00:00Z")
        val evidence = RefreshEvidence.BoundSuccess(attemptedAt)
        assertFalse(WearRefreshCoordinator.shouldFetch(evidence, null, attemptedAt.plusSeconds(59)))
        assertTrue(WearRefreshCoordinator.shouldFetch(evidence, null, attemptedAt.plusSeconds(60)))
        assertTrue(WearRefreshCoordinator.shouldFetch(RefreshEvidence.None, null, attemptedAt))
    }

    @Test
    // allow workmanager retry backoff to bypass independent-request debounce
    fun refreshCoordinatorDoesNotSuppressAWorkRetry() {
        val attemptedAt = Instant.parse("2026-01-01T01:00:00Z")
        val failure = RefreshEvidence.Failure(attemptedAt, "network")
        assertFalse(WearRefreshCoordinator.shouldFetch(failure, null, attemptedAt.plusSeconds(10)))
        assertTrue(
            WearRefreshCoordinator.shouldFetch(
                failure,
                null,
                attemptedAt.plusSeconds(10),
                workRetry = true
            )
        )
    }

    @Test
    // refresh once when cached weather expires before the last attempt ages out
    fun refreshCoordinatorBypassesDebounceOnceAtHardExpiry() {
        val expiry = Instant.parse("2026-01-02T15:00:00Z")
        val snapshot = expirySnapshot(expiry)
        val beforeExpiry = RefreshEvidence.BoundSuccess(expiry.minusSeconds(10))
        assertTrue(WearRefreshCoordinator.shouldFetch(beforeExpiry, snapshot, expiry))
        val successAtExpiry = RefreshEvidence.BoundSuccess(expiry)
        val failureAtExpiry = RefreshEvidence.Failure(expiry, "network")
        assertFalse(WearRefreshCoordinator.shouldFetch(successAtExpiry, snapshot, expiry.plusSeconds(10)))
        assertFalse(WearRefreshCoordinator.shouldFetch(failureAtExpiry, snapshot, expiry.plusSeconds(10)))
    }

    @Test
    // retain ordinary attempt debounce when no cache exists
    fun refreshCoordinatorDoesNotInventExpiryForMissingCache() {
        val attemptedAt = Instant.parse("2026-01-02T15:00:00Z")
        val failure = RefreshEvidence.Failure(attemptedAt, "network")
        assertFalse(WearRefreshCoordinator.shouldFetch(failure, null, attemptedAt.plusSeconds(10)))
    }

    @Test
    // repaint at the next hour before later freshness boundaries
    fun boundaryPlannerChoosesNextHour() {
        val start = Instant.parse("2026-01-01T08:00:00Z")
        val source = ForecastSource(start.minusSeconds(3_600), start.minusSeconds(1_800))
        val field = ForecastField(
            ForecastMode.RAW,
            10.0,
            source,
            "raw_forecast",
            10.0,
            null,
            null
        )
        val hour = ForecastHour(start, start.plusSeconds(3_600), field, field, field, field)
        val calendar = ForecastCalendar(
            LocalDate.parse("2026-01-01"),
            start,
            start.plusSeconds(86_400),
            start.plusSeconds(43_200),
            null,
            start.plusSeconds(82_800)
        )
        val snapshot = WidgetForecastSnapshot(
            start,
            start.plusSeconds(60),
            calendar,
            listOf(hour),
            ForecastStatus.RAW
        )
        assertEquals(start.plusSeconds(3_600), WearBoundaryPlanner.earliest(snapshot, start.plusSeconds(30)))
    }

    @Test
    // ignore an earlier deadline in a future hour hidden from the tile
    fun boundaryPlannerIgnoresHiddenFutureHourDeadlines() {
        val start = Instant.parse("2026-01-01T16:00:00Z")
        val now = start.plusSeconds(1_800)
        val source = ForecastSource(start.minusSeconds(3_600), start)
        val currentField = ForecastField(
            ForecastMode.ADJUSTED,
            10.0,
            source,
            "generic_adjustment",
            11.0,
            source,
            start.plusSeconds(7_200)
        )
        val futureField = currentField.copy(selectedUntil = now.plusSeconds(60))
        val current = ForecastHour(
            start,
            start.plusSeconds(3_600),
            currentField,
            currentField,
            currentField,
            currentField
        )
        val future = ForecastHour(
            current.end,
            current.end.plusSeconds(3_600),
            futureField,
            futureField,
            futureField,
            futureField
        )
        val snapshot = WidgetForecastSnapshot(
            start,
            start,
            ForecastCalendar(
                LocalDate.parse("2026-01-01"),
                start,
                start.plusSeconds(86_400),
                start.plusSeconds(43_200),
                null,
                start.plusSeconds(82_800)
            ),
            listOf(current, future),
            ForecastStatus.ADJUSTED
        )
        assertEquals(current.end, WearBoundaryPlanner.earliest(snapshot, now))
        assertEquals(
            futureField.selectedUntil,
            WearBoundaryPlanner.earliest(snapshot, now, forecastScreen = true)
        )
    }

    @Test
    // keep aggregate overnight stable across hourly and midnight boundaries
    fun boundaryPlannerSkipsSyntheticOvernightAndMidnightRepaints() {
        val dayStart = Instant.parse("2026-01-01T08:00:00Z")
        val cutoff = Instant.parse("2026-01-02T04:00:00Z")
        val dayEnd = Instant.parse("2026-01-02T08:00:00Z")
        val overnightEnd = Instant.parse("2026-01-02T15:00:00Z")
        val receivedAt = Instant.parse("2026-01-02T07:00:00Z")
        val now = Instant.parse("2026-01-02T07:30:00Z")
        val source = ForecastSource(receivedAt.minusSeconds(3_600), receivedAt)
        val field = ForecastField(
            ForecastMode.ADJUSTED,
            10.0,
            source,
            "generic_adjustment",
            11.0,
            source,
            Instant.parse("2026-01-02T10:00:00Z")
        )
        val hours = (0L until 31L).map { offset ->
            // retain a complete day and overnight grid for projection
            val start = dayStart.plusSeconds(offset * 3_600)
            ForecastHour(start, start.plusSeconds(3_600), field, field, field, field)
        }
        val snapshot = WidgetForecastSnapshot(
            receivedAt,
            receivedAt,
            ForecastCalendar(
                LocalDate.parse("2026-01-01"),
                dayStart,
                dayEnd,
                cutoff,
                null,
                overnightEnd
            ),
            hours,
            ForecastStatus.ADJUSTED
        )
        val projection = ForecastProjector.project(
            snapshot,
            now,
            TemperatureUnit.FAHRENHEIT,
            RefreshEvidence.BoundSuccess(receivedAt)
        )
        assertNull(projection.current)
        assertTrue(projection.overnight is OvernightProjection.Available)
        val acquisitionStale = receivedAt.plusSeconds(90 * 60).plusMillis(1)
        assertEquals(acquisitionStale, WearBoundaryPlanner.earliest(snapshot, now))
        assertTrue(acquisitionStale > dayEnd)
    }

    @Test
    // expose success only after exact snapshot and attempt persistence
    fun storageBindsSuccessToExactSnapshotBytes() {
        val bytes = resource("fixtures/adjusted-standard/snapshot.json")
        val storage = WearStorage(context)
        val identity = checkNotNull(storage.writeSnapshot(bytes))
        assertTrue(
            storage.writeAttempt(
                WearAttempt(Instant.parse("2026-04-01T18:00:00Z"), WearAttemptOutcome.SUCCESS, identity)
            )
        )
        val state = storage.readState()
        assertTrue(state.snapshot != null)
        assertTrue(state.evidence is RefreshEvidence.BoundSuccess)
        // reject different bytes carrying the same acquisition receipt
        assertNull(storage.writeSnapshot(bytes + '\n'.code.toByte()))
    }

    @Test
    // preserve newer refresh evidence from an older callback
    fun storageRejectsOlderAttemptMetadata() {
        val storage = WearStorage(context)
        val newer = WearAttempt(Instant.parse("2026-04-01T18:01:00Z"), WearAttemptOutcome.NETWORK)
        val older = WearAttempt(Instant.parse("2026-04-01T18:00:00Z"), WearAttemptOutcome.TIMEOUT)
        assertTrue(storage.writeAttempt(newer))
        assertFalse(storage.writeAttempt(older))
        assertEquals(newer, storage.readAttempt())
    }

    @Test
    // prevent a late first request from undoing explicit tile removal
    fun removalTombstoneRemainsDistinctFromInitialUnknownState() {
        assertEquals(WearPreferences.TileLifecycle.UNKNOWN, WearPreferences.tileLifecycle(context))
        WearPreferences.setTileLifecycle(context, WearPreferences.TileLifecycle.REMOVED)
        assertFalse(WearPreferences.tileActive(context))
        assertEquals(WearPreferences.TileLifecycle.REMOVED, WearPreferences.tileLifecycle(context))
    }

    // load one canonical shared forecast fixture
    private fun resource(path: String): ByteArray {
        return checkNotNull(javaClass.classLoader?.getResourceAsStream(path)) { "missing resource $path" }
            .use { stream -> stream.readBytes() }
    }

    // create one cache whose calendar horizon is the requested expiry
    private fun expirySnapshot(expiry: Instant): WidgetForecastSnapshot {
        val start = expiry.minusSeconds(31 * 3_600L)
        val source = ForecastSource(start, start)
        val field = ForecastField(
            ForecastMode.RAW,
            10.0,
            source,
            "raw_forecast",
            10.0,
            null,
            null
        )
        val hour = ForecastHour(start, start.plusSeconds(3_600), field, field, field, field)
        val receivedAt = expiry.minusSeconds(60)
        return WidgetForecastSnapshot(
            receivedAt,
            receivedAt,
            ForecastCalendar(
                LocalDate.parse("2026-01-01"),
                start,
                expiry.minusSeconds(7 * 3_600L),
                expiry.minusSeconds(11 * 3_600L),
                null,
                expiry
            ),
            listOf(hour),
            ForecastStatus.RAW
        )
    }
}
