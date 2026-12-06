package farm.ballydidean.weather.wear

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.os.SystemClock
import android.util.Log
import android.view.InputDevice
import android.view.MotionEvent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.hasScrollAction
import androidx.compose.ui.test.isDisplayed
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.core.app.ActivityScenario
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.platform.io.PlatformTestStorageRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.UiObject2
import androidx.test.uiautomator.Until
import farm.ballydidean.weather.wear.data.WearAttempt
import farm.ballydidean.weather.wear.data.WearAttemptOutcome
import farm.ballydidean.weather.wear.data.WearPreferences
import farm.ballydidean.weather.wear.data.WearStorage
import farm.ballydidean.weather.widget.TemperatureUnit
import java.io.BufferedOutputStream
import java.io.File
import java.io.FileOutputStream
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatterBuilder
import kotlin.math.roundToInt
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test

class WearJourneyInstrumentationTest {
    @get:Rule
    val compose = createEmptyComposeRule()
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val device = UiDevice.getInstance(instrumentation)

    // reset private watch state before every rendered journey
    @Before
    fun resetState() {
        WearStorage(context).clear()
        WearPreferences.setUnit(context, TemperatureUnit.FAHRENHEIT)
        context.getSharedPreferences(DEBUG_CLOCK_FILE, Context.MODE_PRIVATE).edit().clear().commit()
        device.pressHome()
    }

    // remove deterministic state without touching shared phone storage
    @After
    fun cleanState() {
        WearStorage(context).clear()
        context.getSharedPreferences(DEBUG_CLOCK_FILE, Context.MODE_PRIVATE).edit().clear().commit()
    }

    // launch the installed watch activity and touch-scroll through the complete forecast
    @Test(timeout = JOURNEY_TIMEOUT_MILLIS)
    fun forecastJourneyShowsOvernightAndPersistsUnits() {
        assertInstalledWatchComponents()
        seedForecast()
        stage("seeded forecast")
        launchForecast().use {
            var completed = false
            // preserve failure evidence while checking the complete fahrenheit journey
            try {
                assertTrue("Forecast heading was not rendered", device.wait(Until.hasObject(By.text("Forecast")), UI_TIMEOUT_MILLIS))
                awaitSeededForecast(SEEDED_CURRENT_ROW_FAHRENHEIT)
                stage("initial fahrenheit forecast visible")
                captureScreenshot("normal")

                tapComposeDescriptionAction(ABOUT_WEATHER)
                compose.onNodeWithText(ABOUT_WEATHER).assertIsDisplayed()
                tapComposeAction(FAHRENHEIT_UNITS)
                // wait for the persisted unit to repaint the About action
                compose.waitUntil(UI_TIMEOUT_MILLIS) {
                    compose.onAllNodes(hasText(CELSIUS_UNITS) and hasClickAction())
                        .fetchSemanticsNodes().isNotEmpty()
                }
                compose.onNodeWithText(CELSIUS_UNITS).assertIsDisplayed()
                assertEquals(TemperatureUnit.CELSIUS, WearPreferences.unit(context))
                stage("about celsius visible and persisted")
                captureScreenshot("about")
                assertAboutAttributionVisible()
                tapComposeDescriptionAction(BACK_TO_FORECAST)
                assertTrue("Forecast did not return from About", device.wait(Until.hasObject(By.text("Forecast")), UI_TIMEOUT_MILLIS))
                awaitSeededForecast(SEEDED_CURRENT_ROW_CELSIUS)

                val overnight = touchScrollTo(By.descContains("Overnight"))
                assertTrue("Overnight row was not visible after touch scroll", overnight.visibleBounds.height() > 0)
                touchScrollForecastToEnd()
                compose.onNode(hasContentDescription("Overnight", substring = true), useUnmergedTree = true)
                    .assertIsDisplayed()
                assertForecastFooterAbsent()
                stage("overnight visible")
                captureScreenshot("overnight")
                completed = true
            } finally {
                // retain the visible device state before scenario cleanup obscures a failure
                if (!completed) {
                    captureScreenshot("forecast-journey-failure")
                }
            }
        }

        launchForecast().use {
            var completed = false
            // preserve failure evidence while checking the reopened celsius journey
            try {
                awaitSeededForecast(SEEDED_CURRENT_ROW_CELSIUS)
                stage("reopened celsius forecast loaded")
                tapComposeDescriptionAction(ABOUT_WEATHER)
                compose.onNodeWithText(ABOUT_WEATHER).assertIsDisplayed()
                compose.onNodeWithText(CELSIUS_UNITS).assertIsDisplayed()
                assertEquals(TemperatureUnit.CELSIUS, WearPreferences.unit(context))
                // verify navigation after compose settles rather than a platform event receipt
                val backReported = device.pressBack()
                stage("system back platform receipt: $backReported")
                settleForecastUi()
                assertTrue("Forecast did not return from system Back", device.wait(Until.hasObject(By.text("Forecast")), UI_TIMEOUT_MILLIS))
                awaitSeededForecast(SEEDED_CURRENT_ROW_CELSIUS)
                stage("reopened about celsius visible and persisted")
                completed = true
            } finally {
                // retain the visible device state before scenario cleanup obscures a failure
                if (!completed) {
                    captureScreenshot("forecast-journey-failure")
                }
            }
        }
    }

    // keep the native forecast useful before any successful standalone fetch
    @Test
    fun unavailableJourneyRemainsReachable() {
        launchForecast().use {
            var completed = false
            // preserve failure evidence while checking the real unavailable screen
            try {
                awaitColdStartSystemReadiness()
                assertTrue("Forecast heading was not rendered", device.wait(Until.hasObject(By.text("Forecast")), UI_TIMEOUT_MILLIS))
                assertTrue(
                    "Unavailable weather was not rendered",
                    device.wait(Until.hasObject(By.descContains("Weather unavailable")), UI_TIMEOUT_MILLIS)
                )
                captureScreenshot("unavailable")
                compose.onNode(hasContentDescription(ABOUT_WEATHER) and hasClickAction()).assertIsDisplayed()
                touchScrollForecastToEnd()
                assertForecastFooterAbsent()
                completed = true
            } finally {
                // retain the visible device state before scenario cleanup obscures a failure
                if (!completed) {
                    captureScreenshot("unavailable-failure")
                }
            }
        }
    }

    // route real rotary encoder events into the native forecast list
    @Test
    fun rotaryInputAdvancesForecastWithoutTouchGestures() {
        seedForecast()
        launchForecast().use {
            assertTrue(device.wait(Until.hasObject(By.text("Forecast")), UI_TIMEOUT_MILLIS))
            awaitSeededForecast(SEEDED_CURRENT_ROW_FAHRENHEIT)
            compose.waitForIdle()
            val before = forecastScrollPosition()
            val properties = MotionEvent.PointerProperties().apply { id = 0 }
            val coordinates = MotionEvent.PointerCoords().apply {
                setAxisValue(MotionEvent.AXIS_SCROLL, -3f)
            }
            val now = SystemClock.uptimeMillis()
            val event = MotionEvent.obtain(
                now, now, MotionEvent.ACTION_SCROLL, 1, arrayOf(properties), arrayOf(coordinates),
                0, 0, 1f, 1f, 0, 0, InputDevice.SOURCE_ROTARY_ENCODER, 0
            )
            try {
                assertTrue("Rotary input was not accepted", instrumentation.uiAutomation.injectInputEvent(event, true))
            } finally {
                event.recycle()
            }
            compose.waitUntil(UI_TIMEOUT_MILLIS) { forecastScrollPosition() > before }
        }
    }

    // inspect actual scroll semantics rather than inferring movement from a screenshot
    private fun forecastScrollPosition(): Float {
        val node = compose.onAllNodes(hasScrollAction()).fetchSemanticsNodes().first()
        return node.config[SemanticsProperties.VerticalScrollAxisRange].value()
    }

    // drive the forecast list to its semantic end with real touch gestures
    private fun touchScrollForecastToEnd() {
        // bound end seeking on both managed watch sizes
        repeat(MAX_SCROLLS) {
            val range = forecastScrollRange()
            // stop only after the accessibility range reaches its maximum
            if (range.first >= range.second - SCROLL_END_TOLERANCE) {
                return
            }
            val width = device.displayWidth
            val height = device.displayHeight
            device.swipe(width / 2, height * 3 / 4, width / 2, height / 4, SWIPE_STEPS)
            settleForecastUi()
        }
        val range = forecastScrollRange()
        assertTrue("Forecast list did not reach its end: $range", range.first >= range.second - SCROLL_END_TOLERANCE)
    }

    // return current and maximum vertical forecast positions from compose semantics
    private fun forecastScrollRange(): Pair<Float, Float> {
        val node = compose.onAllNodes(hasScrollAction()).fetchSemanticsNodes().first()
        val range = node.config[SemanticsProperties.VerticalScrollAxisRange]
        return range.value() to range.maxValue()
    }

    // prove settings and required attribution are absent from the forecast list
    private fun assertForecastFooterAbsent() {
        compose.onNodeWithText(FAHRENHEIT_UNITS, useUnmergedTree = true).assertDoesNotExist()
        compose.onNodeWithText(CELSIUS_UNITS, useUnmergedTree = true).assertDoesNotExist()
        compose.onNodeWithText(ABOUT_PROVIDER, useUnmergedTree = true).assertDoesNotExist()
        compose.onNodeWithText(ABOUT_PROVIDER_URL, useUnmergedTree = true).assertDoesNotExist()
        compose.onNodeWithText(ABOUT_LICENSE, useUnmergedTree = true).assertDoesNotExist()
        compose.onNodeWithText(ABOUT_LICENSE_URL, useUnmergedTree = true).assertDoesNotExist()
        compose.onNodeWithText(ABOUT_NOTICE, useUnmergedTree = true).assertDoesNotExist()
    }

    // require every attribution field on About before returning to forecast
    private fun assertAboutAttributionVisible() {
        touchScrollToComposeText(ABOUT_PROVIDER)
        touchScrollToComposeText(ABOUT_PROVIDER_URL)
        touchScrollToComposeText(ABOUT_LICENSE)
        touchScrollToComposeText(ABOUT_LICENSE_URL)
        touchScrollToComposeText(ABOUT_NOTICE)
        compose.onNode(hasContentDescription(BACK_TO_FORECAST) and hasClickAction()).assertIsDisplayed()
    }

    // synchronize through compose and require the seeded current-hour row before gestures
    private fun awaitSeededForecast(expectedCurrentRow: String) {
        compose.waitUntil(UI_TIMEOUT_MILLIS) {
            compose.onAllNodes(hasText(FARM_STATUS), useUnmergedTree = true)
                .fetchSemanticsNodes().isNotEmpty()
        }
        compose.onNodeWithText(FARM_STATUS, useUnmergedTree = true).assertIsDisplayed()
        compose.waitUntil(UI_TIMEOUT_MILLIS) {
            compose.onAllNodes(hasContentDescription(expectedCurrentRow, substring = true), useUnmergedTree = true)
                .fetchSemanticsNodes().isNotEmpty()
        }
        compose.onNode(hasContentDescription(expectedCurrentRow, substring = true), useUnmergedTree = true)
            .assertIsDisplayed()
    }

    // dispatch one real screen tap at the displayed compose action center
    private fun tapComposeAction(text: String) {
        tapComposeAction(hasText(text) and hasClickAction(), text, requireVerticalCenter = true)
    }

    // dispatch one real screen tap through a content-described header action
    private fun tapComposeDescriptionAction(description: String) {
        tapComposeAction(hasContentDescription(description) and hasClickAction(), description, requireVerticalCenter = false)
    }

    // dispatch one matched action only after its stable center is safe
    private fun tapComposeAction(matcher: SemanticsMatcher, label: String, requireVerticalCenter: Boolean) {
        val center = touchScrollToComposeNode(
            matcher = matcher,
            label = label,
            requireVerticalCenter = requireVerticalCenter,
            useUnmergedTree = false,
            stopAtScrollEnd = false
        )
        assertTrue("Compose action center was outside the safe watch viewport", isSafeTapCenter(center))
        stage("physical tap: $label at $center")
        assertTrue("Compose action tap was not injected", device.click(center.x.roundToInt(), center.y.roundToInt()))
        // drain compose input and its test clock before platform-only destination waits
        settleForecastUi()
    }

    // center one unmerged text node with real gestures before asserting readability
    private fun touchScrollToComposeText(text: String) {
        val matcher = hasText(text)
        touchScrollToComposeNode(
            matcher = matcher,
            label = text,
            requireVerticalCenter = true,
            useUnmergedTree = true,
            stopAtScrollEnd = true
        )
        compose.onNode(matcher, useUnmergedTree = true).assertIsDisplayed()
        stage("about text visible: $text")
    }

    // perform bounded real touch gestures until one compose node has a stable safe center
    private fun touchScrollToComposeNode(
        matcher: SemanticsMatcher,
        label: String,
        requireVerticalCenter: Boolean,
        useUnmergedTree: Boolean,
        stopAtScrollEnd: Boolean
    ): Offset {
        var attempts = 0
        // bound gesture retries on both managed watch sizes
        while (attempts < MAX_SCROLLS) {
            settleForecastUi()
            var measurement = measureComposeNode(matcher, requireVerticalCenter, useUnmergedTree)
            // recheck after settling so transforming-list motion cannot invalidate the tap
            if (measurement.ready) {
                settleForecastUi()
                measurement = measureComposeNode(matcher, requireVerticalCenter, useUnmergedTree)
                // stop only when visible nonempty bounds remain inside the round viewport
                if (measurement.ready) {
                    return checkNotNull(measurement.center)
                }
            }
            // stop an absent ordered About field as soon as the physical list reaches its semantic end
            if (stopAtScrollEnd && measurement.center == null) {
                val range = forecastScrollRange()
                // avoid repeating no-op forward swipes after the list reaches its maximum
                if (range.first >= range.second - SCROLL_END_TOLERANCE) {
                    break
                }
            }
            swipeTowardComposeAction(measurement.center)
            attempts += 1
        }
        settleForecastUi()
        val measurement = measureComposeNode(matcher, requireVerticalCenter, useUnmergedTree)
        assertTrue("Compose node $label was not visibly inside the safe watch viewport: $measurement", measurement.ready)
        return checkNotNull(measurement.center)
    }

    // measure visibility and nonempty geometry together in the requested semantics tree
    private fun measureComposeNode(
        matcher: SemanticsMatcher,
        requireVerticalCenter: Boolean,
        useUnmergedTree: Boolean
    ): ComposeNodeMeasurement {
        val bounds = compose.onAllNodes(matcher, useUnmergedTree = useUnmergedTree)
            .fetchSemanticsNodes().singleOrNull()?.boundsInRoot
        val center = bounds?.center
        val nonemptyBounds = bounds != null && bounds.width > 0f && bounds.height > 0f
        val displayed = bounds != null && compose.onNode(matcher, useUnmergedTree = useUnmergedTree).isDisplayed()
        val verticallyCentered = center != null && isTapVerticallyCentered(center)
        val ready = displayed && nonemptyBounds && center != null && isSafeTapCenter(center) &&
            (!requireVerticalCenter || verticallyCentered)
        return ComposeNodeMeasurement(center, displayed, nonemptyBounds, verticallyCentered, ready)
    }

    // keep taps away from clipped corners and off-screen transforming-list centers
    private fun isSafeTapCenter(center: Offset): Boolean {
        val screenCenter = Offset(device.displayWidth / 2f, device.displayHeight / 2f)
        val radius = minOf(device.displayWidth, device.displayHeight) / 2f * SAFE_TAP_RADIUS_FRACTION
        val delta = center - screenCenter
        return delta.getDistanceSquared() <= radius * radius
    }

    // place transformed list buttons in a reliable central vertical hit band
    private fun isTapVerticallyCentered(center: Offset): Boolean {
        val height = device.displayHeight.toFloat()
        return center.y >= height * TAP_VERTICAL_MIN_FRACTION && center.y <= height * TAP_VERTICAL_MAX_FRACTION
    }

    // move an absent target upward or correct a partially visible target in either direction
    private fun swipeTowardComposeAction(center: Offset?) {
        val width = device.displayWidth
        val height = device.displayHeight
        // use a full forward gesture until composed, then smaller directional corrections
        val positions = when {
            center == null -> height * 3 / 4 to height / 4
            center.y >= height / 2f -> height * 3 / 5 to height * 2 / 5
            else -> height * 2 / 5 to height * 3 / 5
        }
        device.swipe(width / 2, positions.first, width / 2, positions.second, SWIPE_STEPS)
    }

    // wait for input and compose work before measuring transforming-list geometry
    private fun settleForecastUi() {
        device.waitForIdle()
        compose.waitForIdle()
    }

    // retain node diagnostics without treating precomposed empty bounds as visible
    private data class ComposeNodeMeasurement(
        val center: Offset?,
        val displayed: Boolean,
        val nonemptyBounds: Boolean,
        val verticallyCentered: Boolean,
        val ready: Boolean
    )

    // identify the last completed journey boundary in managed-device logs
    private fun stage(name: String) {
        Log.i(TEST_LOG_TAG, name)
    }

    // keep the fresh-device charging animation from obscuring the activity under test
    private fun awaitColdStartSystemReadiness() {
        val deadline = SystemClock.uptimeMillis() + COLD_START_READINESS_MILLIS
        // observe the bounded fresh-boot window where wear sysui schedules charging
        while (SystemClock.uptimeMillis() < deadline) {
            // dismiss only the confirmed charging activity, never an arbitrary system surface
            if (chargingActivityIsForeground()) {
                stage("system charging overlay detected")
                assertTrue("System charging overlay was not dismissed", device.pressBack())
                assertTrue(
                    "Forecast activity did not return after dismissing the charging overlay",
                    device.wait(Until.hasObject(By.pkg(context.packageName)), UI_TIMEOUT_MILLIS)
                )
                stage("system charging overlay dismissed")
                return
            }
            SystemClock.sleep(SYSTEM_OVERLAY_POLL_MILLIS)
        }
    }

    // identify the exact foreground wear sysui activity seen in fresh-device failures
    private fun chargingActivityIsForeground(): Boolean {
        // avoid shell inspection while the forecast remains the accessibility foreground
        if (device.currentPackageName != WEAR_SYSTEM_UI_PACKAGE) {
            return false
        }
        return device.executeShellCommand("dumpsys activity activities")
            .lineSequence()
            .any { line -> line.contains("ResumedActivity") && line.contains(CHARGING_ACTIVITY) }
    }

    // verify the installed tile and launcher components before exercising navigation
    private fun assertInstalledWatchComponents() {
        assertTrue(context.packageManager.hasSystemFeature(PackageManager.FEATURE_WATCH))
        val activity = context.packageManager.getActivityInfo(ComponentName(context, ForecastActivity::class.java), 0)
        assertTrue(activity.exported)
        val service = context.packageManager.getServiceInfo(ComponentName(context, WeatherTileService::class.java), 0)
        assertTrue(service.exported)
        assertEquals("com.google.android.wearable.permission.BIND_TILE_PROVIDER", service.permission)
    }

    // start the same exported activity named by the tile launch action
    private fun launchForecast(): ActivityScenario<ForecastActivity> {
        val component = ComponentName(context, ForecastActivity::class.java)
        val intent = Intent.makeMainActivity(component).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        return ActivityScenario.launch(intent)
    }

    // perform real touch gestures until one accessibility node is visible
    private fun touchScrollTo(selector: androidx.test.uiautomator.BySelector): UiObject2 {
        // bound gesture retries on both managed watch sizes
        repeat(MAX_SCROLLS) {
            val found = device.findObject(selector)
            // stop as soon as the requested row is composed and visible
            if (found != null) {
                return found
            }
            val width = device.displayWidth
            val height = device.displayHeight
            device.swipe(width / 2, height * 3 / 4, width / 2, height / 4, SWIPE_STEPS)
            // synchronize compose before querying its accessibility tree again
            settleForecastUi()
        }
        return checkNotNull(device.findObject(selector)) { "Unable to reach $selector after $MAX_SCROLLS touch gestures" }
    }

    // write one exact cache and bind successful evidence to those bytes
    private fun seedForecast() {
        val bytes = canonicalV3Fixture().toByteArray(Charsets.UTF_8)
        val storage = WearStorage(context)
        val identity = checkNotNull(storage.writeSnapshot(bytes))
        assertTrue(storage.writeAttempt(WearAttempt(FIXTURE_NOW, WearAttemptOutcome.SUCCESS, identity)))
        context.getSharedPreferences(DEBUG_CLOCK_FILE, Context.MODE_PRIVATE)
            .edit()
            .putString(DEBUG_CLOCK_KEY, FIXTURE_NOW.toString())
            .commit()
    }

    // retain screenshots in private test evidence and gradle managed-device output
    private fun captureScreenshot(name: String) {
        val bitmap = instrumentation.uiAutomation.takeScreenshot()
        val privateDirectory = File(context.filesDir, "wear-instrumentation-evidence")
        assertTrue(privateDirectory.mkdirs() || privateDirectory.isDirectory)
        FileOutputStream(File(privateDirectory, "$name.png")).use { output ->
            assertTrue(bitmap.compress(Bitmap.CompressFormat.PNG, 100, output))
        }
        BufferedOutputStream(PlatformTestStorageRegistry.getInstance().openOutputFile("$name.png")).use { output ->
            assertTrue(bitmap.compress(Bitmap.CompressFormat.PNG, 100, output))
        }
        bitmap.recycle()
    }

    // construct the canonical closed v3 site forecast used by watch semantics
    private fun canonicalV3Fixture(): String {
        val date = LocalDate.parse("2026-09-12")
        val start = date.atStartOfDay(SITE_ZONE).toInstant()
        val dayEnd = date.plusDays(1).atStartOfDay(SITE_ZONE).toInstant()
        val overnightEnd = date.plusDays(1).atTime(7, 0).atZone(SITE_ZONE).toInstant()
        val cutoff = date.atTime(20, 0).atZone(SITE_ZONE).toInstant()
        val clock = INSTANT_FORMAT.format(FIXTURE_NOW)
        val hours = (0 until Duration.between(start, overnightEnd).toHours()).joinToString(",") { hour ->
            val from = INSTANT_FORMAT.format(start.plusSeconds(hour * 3_600))
            val to = INSTANT_FORMAT.format(start.plusSeconds((hour + 1) * 3_600))
            """{"start":"$from","end":"$to","temperatureC":${rawField(15, clock)},"rainMmPerHour":${rawField(0, clock)},"cloudCoverPercent":${rawField(0, clock)},"windSpeedMps":${rawField(1, clock)}}"""
        }
        return """{"schemaVersion":"weather-widget/v3","generatedAt":"$clock","receivedAt":"$clock","calendar":{"date":"$date","dayStart":"${INSTANT_FORMAT.format(start)}","dayEnd":"${INSTANT_FORMAT.format(dayEnd)}","cutoff":"${INSTANT_FORMAT.format(cutoff)}","sunset":null,"overnightEnd":"${INSTANT_FORMAT.format(overnightEnd)}"},"hours":[$hours],"status":"raw","attribution":{"label":"Open-Meteo · CC BY 4.0","licenseUrl":"https://creativecommons.org/licenses/by/4.0/","providerUrl":"https://open-meteo.com/"},"site":{"latitude":47.950429954185445,"longitude":-122.42797012608193,"name":"Ballydidean","slug":"ballydidean","timezone":"America/Los_Angeles"}}"""
    }

    // encode one raw field with generation-bound source evidence
    private fun rawField(value: Int, clock: String): String {
        return """{"mode":"raw","raw":$value,"rawSource":{"runAt":"$clock","receivedAt":"$clock"},"reason":"raw_forecast","selected":$value,"selectedSource":null,"selectedUntil":null}"""
    }

    companion object {
        private const val DEBUG_CLOCK_FILE = "weather-wear-debug"
        private const val DEBUG_CLOCK_KEY = "now"
        private const val FARM_STATUS = "Ballydidean Farm"
        private const val ABOUT_WEATHER = "About Weather"
        private const val ABOUT_PROVIDER = "Weather data by Open-Meteo"
        private const val ABOUT_PROVIDER_URL = "open-meteo.com"
        private const val ABOUT_LICENSE = "CC BY 4.0"
        private const val ABOUT_LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
        private const val ABOUT_NOTICE = "Forecast values are selected and summarized by Ballydidean Weather."
        private const val BACK_TO_FORECAST = "Back to forecast"
        private const val SEEDED_CURRENT_ROW_FAHRENHEIT = "Now, 59°F"
        private const val SEEDED_CURRENT_ROW_CELSIUS = "Now, 15°C"
        private const val FAHRENHEIT_UNITS = "Units: °F"
        private const val CELSIUS_UNITS = "Units: °C"
        private const val UI_TIMEOUT_MILLIS = 15_000L
        private const val JOURNEY_TIMEOUT_MILLIS = 120_000L
        private const val COLD_START_READINESS_MILLIS = 8_000L
        private const val SYSTEM_OVERLAY_POLL_MILLIS = 200L
        private const val SAFE_TAP_RADIUS_FRACTION = 0.82f
        private const val TAP_VERTICAL_MIN_FRACTION = 0.35f
        private const val TAP_VERTICAL_MAX_FRACTION = 0.65f
        private const val SCROLL_END_TOLERANCE = 0.5f
        private const val MAX_SCROLLS = 18
        private const val SWIPE_STEPS = 24
        private const val TEST_LOG_TAG = "WearJourneyTest"
        private const val WEAR_SYSTEM_UI_PACKAGE = "com.google.android.wearable.sysui"
        private const val CHARGING_ACTIVITY = "com.google.android.clockwork.sysui.experiences.charging.ChargingActivity"
        private val SITE_ZONE = ZoneId.of("America/Los_Angeles")
        private val FIXTURE_NOW = Instant.parse("2026-09-12T19:00:00Z")
        private val INSTANT_FORMAT = DateTimeFormatterBuilder().appendInstant(3).toFormatter()
    }
}
