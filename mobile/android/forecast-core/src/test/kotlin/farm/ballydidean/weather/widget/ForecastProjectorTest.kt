package farm.ballydidean.weather.widget

import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ForecastProjectorTest {
    // expose each caller-selected daytime hour without phone grouping
    @Test
    fun projectReturnsCurrentAndRemainingHours() {
        val snapshot = fixture("fixtures/adjusted-standard/snapshot.json")
        val projection = ForecastProjector.project(
            snapshot,
            Instant.parse("2026-09-12T07:00:01Z"),
            TemperatureUnit.FAHRENHEIT
        )

        assertEquals(snapshot.hours.first().start, projection.current!!.start)
        assertEquals(19, projection.remaining.size)
        assertEquals(1, projection.current!!.hourCount)
        assertEquals(ForecastStatus.ADJUSTED, projection.current!!.status)
        assertFalse(projection.stale)
        assertFalse(projection.hardExpired)
        assertTrue(projection.overnight is OvernightProjection.Unavailable)
    }

    // require bound success evidence to fit the snapshot and render clocks
    @Test
    fun refreshEvidenceCannotClaimImpossibleFreshness() {
        val snapshot = fixture("fixtures/adjusted-standard/snapshot.json")
        val now = Instant.parse("2026-09-12T07:00:01Z")

        assertFalse(
            ForecastProjector.project(
                snapshot,
                now,
                TemperatureUnit.FAHRENHEIT,
                RefreshEvidence.BoundSuccess(now)
            ).stale
        )
        assertTrue(
            ForecastProjector.project(
                snapshot,
                now,
                TemperatureUnit.FAHRENHEIT,
                RefreshEvidence.BoundSuccess(now.plusSeconds(1))
            ).stale
        )
        assertTrue(
            ForecastProjector.project(
                snapshot,
                now,
                TemperatureUnit.FAHRENHEIT,
                RefreshEvidence.Failure(now, "network")
            ).stale
        )
    }

    // remove selected values exactly at correction expiry
    @Test
    fun effectiveDemotesValueAndSourceTogether() {
        val snapshot = fixture("fixtures/missing-raw-at-expiry/snapshot.json")
        val field = snapshot.hours[9].temperatureC

        val before = ForecastProjector.effective(field, Instant.parse("2026-09-12T15:59:59.999Z"), false)
        val equality = ForecastProjector.effective(field, Instant.parse("2026-09-12T16:00:00Z"), false)

        assertEquals(ForecastMode.ADJUSTED, before.mode)
        assertEquals(field.selectedSource, before.source)
        assertEquals(ForecastMode.UNAVAILABLE, equality.mode)
        assertNull(equality.source)
    }

    // aggregate the complete night and retain its lowest temperature
    @Test
    fun overnightIsAlwaysExplicitAndUsesTheCompleteWindow() {
        val zone = ZoneId.of("America/Los_Angeles")
        val date = LocalDate.parse("2026-09-12")
        val start = date.atStartOfDay(zone).toInstant()
        val cutoff = date.atTime(20, 0).atZone(zone).toInstant()
        val end = date.plusDays(1).atTime(7, 0).atZone(zone).toInstant()
        val source = ForecastSource(start, start)
        // build every real interval through the next morning
        val hours = (0 until java.time.Duration.between(start, end).toHours()).map { index ->
            val from = start.plusSeconds(index * 3600)
            val localHour = from.atZone(zone).hour
            val value = if (localHour == 5) 4.0 else 15.0
            ForecastHour(from, from.plusSeconds(3600), raw(value, source), raw(0.0, source), raw(0.0, source), raw(1.0, source))
        }
        val snapshot = WidgetForecastSnapshot(
            generatedAt = date.atTime(12, 0).atZone(zone).toInstant(),
            receivedAt = date.atTime(12, 0).atZone(zone).toInstant(),
            calendar = ForecastCalendar(date, start, date.plusDays(1).atStartOfDay(zone).toInstant(), cutoff, null, end),
            hours = hours,
            status = ForecastStatus.RAW
        )

        val result = ForecastProjector.projectOvernight(snapshot, cutoff, TemperatureUnit.FAHRENHEIT)

        assertTrue(result is OvernightProjection.Available)
        val interval = (result as OvernightProjection.Available).interval
        assertEquals(11, interval.hourCount)
        assertEquals("39°", interval.temperatureLabel)
        assertEquals(WidgetTemperatureTone.COLD, interval.temperatureTone)
    }

    // provide one complete raw value and provenance pair
    private fun raw(value: Double, source: ForecastSource): ForecastField {
        return ForecastField(ForecastMode.RAW, value, source, "raw_forecast", value, null, null)
    }

    // decode one canonical shared fixture
    private fun fixture(path: String): WidgetForecastSnapshot {
        val bytes = checkNotNull(javaClass.classLoader?.getResourceAsStream(path)) { "missing resource $path" }
            .use { it.readBytes() }
        return WidgetForecastDecoder.decode(bytes)
    }
}
