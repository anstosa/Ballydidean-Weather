package farm.ballydidean.weather.wear

import farm.ballydidean.weather.widget.ForecastCalendar
import farm.ballydidean.weather.widget.ForecastField
import farm.ballydidean.weather.widget.ForecastHour
import farm.ballydidean.weather.widget.ForecastMode
import farm.ballydidean.weather.widget.ForecastSource
import farm.ballydidean.weather.widget.ForecastStatus
import farm.ballydidean.weather.widget.RefreshEvidence
import farm.ballydidean.weather.widget.TemperatureUnit
import farm.ballydidean.weather.widget.WidgetForecastSnapshot
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import org.junit.Assert.*
import org.junit.Test

class WearPresentationTest {
    private val zone = ZoneId.of("America/Los_Angeles")
    private val date = LocalDate.of(2026, 9, 23)

    // prove watch rows include overnight before the launcher's sixteen-hour visibility rule
    @Test fun daytimeKeepsEveryHourAndOvernight() {
        val output = present(12)
        assertEquals("Now", output.tile.time)
        assertEquals(9, output.rows.size)
        assertEquals("Overnight", output.rows.last().time)
        assertTrue(output.rows.last().overnight)
        assertEquals(output.rows.map { it.key }.distinct().size, output.rows.size)
    }

    // switch both surfaces to the aggregate overnight rather than an hourly nighttime value
    @Test fun cutoffAndEarlyMorningUseOvernight() {
        listOf(at(20), date.plusDays(1).atTime(6, 59).atZone(zone).toInstant()).forEach { now ->
            val output = WearPresentation.create(snapshot(), now, TemperatureUnit.FAHRENHEIT)
            assertEquals("Overnight", output.tile.time)
            assertEquals("36°F", output.tile.temperature)
            assertEquals(1, output.rows.size)
        }
    }

    // never keep expired overnight numbers visible at seven in the morning
    @Test fun expiryReplacesAnchoredWeather() {
        val output = WearPresentation.create(snapshot(), date.plusDays(1).atTime(7, 0).atZone(zone).toInstant(), TemperatureUnit.FAHRENHEIT)
        assertEquals("—", output.tile.temperature)
        assertEquals("Refresh needed", output.status)
        assertTrue(output.rows.isEmpty())
    }

    // keep old contract nighttime coverage explicitly unavailable
    @Test fun legacyNightCannotInventAnOvernightSummary() {
        val snapshot = snapshot().let { it.copy(calendar = it.calendar.copy(overnightEnd = null), hours = it.hours.take(24)) }
        val output = WearPresentation.create(snapshot, at(20), TemperatureUnit.CELSIUS)
        assertEquals("Overnight", output.tile.time)
        assertEquals("—", output.tile.temperature)
        assertEquals(R.drawable.ic_unavailable, output.tile.artwork)
    }

    // distinguish a failed fetch from a normally aged cache without changing values
    @Test fun failedFetchHasOfflineStatusAndPreservesWeather() {
        val clean = present(12)
        val offline = WearPresentation.create(snapshot(), at(12), TemperatureUnit.FAHRENHEIT, RefreshEvidence.Failure(at(12), "network"))
        assertEquals(clean.tile.temperature, offline.tile.temperature)
        assertTrue(offline.status.startsWith("Offline"))
        assertTrue(offline.tile.status.startsWith("Offline"))
    }

    // missing first-use data is unavailable in either unit
    @Test fun absentCacheShowsNoInventedWeather() {
        TemperatureUnit.entries.forEach { unit ->
            val output = WearPresentation.create(null, at(12), unit)
            assertEquals("—", output.tile.temperature)
            assertEquals(R.drawable.ic_unavailable, output.tile.artwork)
            assertTrue(output.rows.isEmpty())
        }
    }

    // use identical core temperature selection before unit conversion
    @Test fun unitsChangeOnlyTemperatureFormatting() {
        val f = present(12)
        val c = WearPresentation.create(snapshot(), at(12), TemperatureUnit.CELSIUS)
        assertEquals("59°F", f.tile.temperature)
        assertEquals("15°C", c.tile.temperature)
        assertEquals(f.tile.artwork, c.tile.artwork)
    }

    // staying in the forecast across seven requests one new acquisition without network polling
    @Test fun visibleExpiryRequestsRefreshOnlyOnTheTransition() {
        val policy = WearForegroundRefreshPolicy()
        val before = date.plusDays(1).atTime(6, 59, 50).atZone(zone).toInstant()
        val expiry = date.plusDays(1).atTime(7, 0).atZone(zone).toInstant()
        val snapshot = snapshot()
        assertTrue(policy.shouldRefresh(snapshot, before))
        assertFalse(policy.shouldRefresh(snapshot, before.plusSeconds(1)))
        assertTrue(policy.shouldRefresh(snapshot, expiry))
        assertFalse(policy.shouldRefresh(snapshot, expiry.plusSeconds(15)))
        assertFalse(policy.shouldRefresh(snapshot, expiry.plusSeconds(30)))
    }

    // entering an already expired cache schedules only the initial foreground request
    @Test fun reopeningExpiredWeatherDoesNotEnqueueEveryFrame() {
        val policy = WearForegroundRefreshPolicy()
        val expiry = date.plusDays(1).atTime(7, 0).atZone(zone).toInstant()
        assertTrue(policy.shouldRefresh(snapshot(), expiry))
        assertFalse(policy.shouldRefresh(snapshot(), expiry.plusSeconds(1)))
    }

    // render the canonical daytime fixture at one injected farm hour
    private fun present(hour: Int): WearPresentation = WearPresentation.create(snapshot(), at(hour), TemperatureUnit.FAHRENHEIT)

    // express fixture clocks in the farm timezone independently of device settings
    private fun at(hour: Int): Instant = date.atTime(hour, 0).atZone(zone).toInstant()

    // build a complete v3-equivalent day whose overnight low differs from daytime
    private fun snapshot(): WidgetForecastSnapshot {
        val start = date.atStartOfDay(zone).toInstant()
        val calendar = ForecastCalendar(date, start, date.plusDays(1).atStartOfDay(zone).toInstant(), at(20), at(19), date.plusDays(1).atTime(7, 0).atZone(zone).toInstant())
        val source = ForecastSource(at(11), at(11))
        // retain raw values and paired provenance exactly as a decoded public field
        fun field(value: Double) = ForecastField(ForecastMode.RAW, value, source, "raw_forecast", value, null, null)
        // give every real hour complete inputs without substituting missing conditions
        val hours = (0 until 31).map { hour ->
            val temperature = if (hour >= 20) 2.0 else 15.0
            ForecastHour(start.plusSeconds(hour * 3600L), start.plusSeconds((hour + 1) * 3600L), field(temperature), field(0.0), field(30.0), field(0.0))
        }
        return WidgetForecastSnapshot(at(12), at(12), calendar, hours, ForecastStatus.RAW)
    }
}
