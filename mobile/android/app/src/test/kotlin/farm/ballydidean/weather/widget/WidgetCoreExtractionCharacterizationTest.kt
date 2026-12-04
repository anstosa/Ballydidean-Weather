package farm.ballydidean.weather.widget

import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test

class WidgetCoreExtractionCharacterizationTest {
    // freeze the phone grouping before shared semantics move modules
    @Test
    fun phonePresentationRemainsStableAcrossCoreExtraction() {
        val snapshot = WidgetForecastDecoder.decode(resource("fixtures/adjusted-standard/snapshot.json"))
        val presentation = WidgetSemanticRenderer.render(
            snapshot,
            Instant.parse("2026-09-12T07:00:01Z"),
            TemperatureUnit.FAHRENHEIT,
        )

        assertEquals(listOf(1, 5, 5, 5, 4), presentation.groups.map { it.hourCount })
        assertEquals(
            listOf("Now", "1am", "6am", "11am", "4pm"),
            presentation.groups.map { it.hourLabel },
        )
        assertEquals("2026-09-12T07:00:00Z", presentation.groups.first().start.toString())
        assertEquals("2026-09-13T03:00:00Z", presentation.groups.last().end.toString())
        assertEquals(ForecastStatus.ADJUSTED, presentation.status)
        assertFalse(presentation.stale)
        assertFalse(presentation.hardExpired)
        assertNull(presentation.overnight)
    }

    // load the canonical cross-platform fixture bytes
    private fun resource(path: String): ByteArray {
        return checkNotNull(javaClass.classLoader?.getResourceAsStream(path)) { "missing resource $path" }.use { it.readBytes() }
    }
}
