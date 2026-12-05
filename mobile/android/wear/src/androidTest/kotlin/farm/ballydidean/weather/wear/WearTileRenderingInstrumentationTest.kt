package farm.ballydidean.weather.wear

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Rect
import androidx.test.core.app.ActivityScenario
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.platform.io.PlatformTestStorageRegistry
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry
import androidx.test.runner.lifecycle.Stage
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.UiObject2
import androidx.test.uiautomator.Until
import farm.ballydidean.weather.wear.data.WearAttempt
import farm.ballydidean.weather.wear.data.WearAttemptOutcome
import farm.ballydidean.weather.wear.data.WearPreferences
import farm.ballydidean.weather.wear.data.WearStorage
import farm.ballydidean.weather.widget.TemperatureUnit
import farm.ballydidean.weather.widget.WidgetForecastDecoder
import java.io.File
import java.io.FileOutputStream
import java.io.BufferedOutputStream
import java.time.Instant
import org.junit.After
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class WearTileRenderingInstrumentationTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val device = UiDevice.getInstance(instrumentation)

    // reset cache clock and units before each renderer-backed preview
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
        device.pressHome()
        WearStorage(context).clear()
        context.getSharedPreferences(DEBUG_CLOCK_FILE, Context.MODE_PRIVATE).edit().clear().commit()
    }

    // render cached weather through tilerenderer and launch the real forecast activity
    @Test
    fun currentTileRendersProductionLayoutAndLaunchesForecast() {
        val expected = seedForecast()
        assertPreviewIsDebugOnly()
        launchPreview().use {
            val forecast = awaitForecastAction()
            assertActionInsideDisplay(forecast)
            assertTrue("Current-hour label was not rendered", device.hasObject(By.text("Now")))
            assertTemperatureInsideDisplay(expected.temperature)
            assertTrue("Current condition was not rendered", device.hasObject(By.text(expected.description)))
            assertStatusNotRendered(expected.status)
            captureScreenshot("tile-current")

            forecast.click()
            assertTrue("Forecast action did not launch ForecastActivity", waitForForecastActivity())
        }
    }

    // keep the production tile action visible when no standalone fetch has succeeded
    @Test
    fun unavailableTileKeepsForecastActionVisible() {
        val expected = WearPresentation.create(null, Instant.EPOCH, TemperatureUnit.FAHRENHEIT).tile
        launchPreview().use {
            val forecast = awaitForecastAction()
            assertActionInsideDisplay(forecast)
            assertTrue(
                "Unavailable weather was not rendered",
                device.wait(Until.hasObject(By.text("Weather unavailable")), UI_TIMEOUT_MILLIS)
            )
            assertStatusNotRendered(expected.status)
            captureScreenshot("tile-unavailable")
        }
    }

    // preserve the bottom action when material layout receives an enlarged system font scale
    @Test
    fun enlargedFontKeepsForecastActionVisible() {
        val expected = seedForecast()
        launchPreview(ENLARGED_FONT_SCALE).use {
            val forecast = awaitForecastAction()
            assertActionInsideDisplay(forecast)
            assertTemperatureInsideDisplay(expected.temperature)
            assertStatusNotRendered(expected.status)
            captureScreenshot("tile-enlarged-font")
        }
    }

    // verify the renderer host cannot be reached outside this debug application
    private fun assertPreviewIsDebugOnly() {
        val activity = context.packageManager.getActivityInfo(ComponentName(context, TilePreviewActivity::class.java), 0)
        assertFalse(activity.exported)
    }

    // launch the nonexported activity from its target instrumentation
    private fun launchPreview(): ActivityScenario<TilePreviewActivity> {
        val intent = Intent(context, TilePreviewActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        return ActivityScenario.launch(intent)
    }

    // launch the same renderer host with one explicit accessibility-scale preview
    private fun launchPreview(fontScale: Float): ActivityScenario<TilePreviewActivity> {
        val intent = Intent(context, TilePreviewActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            .putExtra(TilePreviewActivity.EXTRA_FONT_SCALE, fontScale)
        return ActivityScenario.launch(intent)
    }

    // wait for the textedgebutton emitted by the shared production tile layout
    private fun awaitForecastAction(): UiObject2 {
        assertTrue(
            "Forecast tile action was not rendered",
            device.wait(Until.hasObject(By.text("Forecast")), UI_TIMEOUT_MILLIS)
        )
        return checkNotNull(device.findObject(By.text("Forecast")))
    }

    // reject actions clipped outside either compact or large round device bounds
    private fun assertActionInsideDisplay(action: UiObject2) {
        val bounds: Rect = action.visibleBounds
        assertTrue("Forecast action had no visible area", bounds.width() > 0 && bounds.height() > 0)
        assertTrue("Forecast action was clipped horizontally", bounds.left >= 0 && bounds.right <= device.displayWidth)
        assertTrue("Forecast action was clipped vertically", bounds.top >= 0 && bounds.bottom <= device.displayHeight)
    }

    // keep the current numeric temperature visible within compact round renderer bounds
    private fun assertTemperatureInsideDisplay(expectedTemperature: String) {
        assertTrue(
            "Current temperature was not rendered",
            device.wait(Until.hasObject(By.text(expectedTemperature)), UI_TIMEOUT_MILLIS)
        )
        val temperature = checkNotNull(device.findObject(By.text(expectedTemperature)))
        val bounds: Rect = temperature.visibleBounds
        assertTrue("Current temperature had no visible area", bounds.width() > 0 && bounds.height() > 0)
        assertTrue("Current temperature was clipped horizontally", bounds.left >= 0 && bounds.right <= device.displayWidth)
        assertTrue("Current temperature was clipped vertically", bounds.top >= 0 && bounds.bottom <= device.displayHeight)
    }

    // reject the presentation status formerly rendered beneath the condition
    private fun assertStatusNotRendered(expectedStatus: String) {
        assertFalse("Tile status was still rendered: $expectedStatus", device.hasObject(By.text(expectedStatus)))
    }

    // observe resumed target activities after clicking the rendered launchaction
    private fun waitForForecastActivity(): Boolean {
        // bound lifecycle polling while the real launch action crosses the renderer boundary
        repeat(LIFECYCLE_POLLS) {
            var forecastResumed = false
            instrumentation.runOnMainSync {
                // inspect only activities that reached the user-visible resumed stage
                forecastResumed = ActivityLifecycleMonitorRegistry.getInstance()
                    .getActivitiesInStage(Stage.RESUMED)
                    .any { activity -> activity is ForecastActivity }
            }
            // stop as soon as the production destination is resumed
            if (forecastResumed) {
                return true
            }
            Thread.sleep(LIFECYCLE_POLL_MILLIS)
        }
        return false
    }

    // seed the target cache from the existing canonical shared fixture and bind its evidence
    private fun seedForecast(): WearForecastRow {
        val bytes = context.assets.open(CANONICAL_FIXTURE).use { input -> input.readBytes() }
        val snapshot = WidgetForecastDecoder.decode(bytes)
        val storage = WearStorage(context)
        val identity = checkNotNull(storage.writeSnapshot(bytes))
        assertTrue(storage.writeAttempt(WearAttempt(snapshot.generatedAt, WearAttemptOutcome.SUCCESS, identity)))
        context.getSharedPreferences(DEBUG_CLOCK_FILE, Context.MODE_PRIVATE)
            .edit()
            .putString(DEBUG_CLOCK_KEY, snapshot.generatedAt.toString())
            .commit()
        return WearPresentation.create(
            snapshot = snapshot,
            now = snapshot.generatedAt,
            unit = TemperatureUnit.FAHRENHEIT
        ).tile
    }

    // retain identical png evidence in app-private and managed-device output roots
    private fun captureScreenshot(name: String) {
        // accessibility nodes appear before renderer entry transitions finish drawing
        device.waitForIdle()
        Thread.sleep(RENDER_SETTLE_MILLIS)
        instrumentation.waitForIdleSync()
        val bitmap = instrumentation.uiAutomation.takeScreenshot()
        val privateDirectory = File(context.filesDir, "wear-instrumentation-evidence")
        val fileName = "$name-${device.displayWidth}x${device.displayHeight}.png"
        assertTrue(privateDirectory.mkdirs() || privateDirectory.isDirectory)
        FileOutputStream(File(privateDirectory, fileName)).use { output ->
            assertTrue(bitmap.compress(Bitmap.CompressFormat.PNG, 100, output))
        }
        BufferedOutputStream(PlatformTestStorageRegistry.getInstance().openOutputFile(fileName)).use { output ->
            assertTrue(bitmap.compress(Bitmap.CompressFormat.PNG, 100, output))
        }
        bitmap.recycle()
    }

    companion object {
        private const val DEBUG_CLOCK_FILE = "weather-wear-debug"
        private const val DEBUG_CLOCK_KEY = "now"
        private const val CANONICAL_FIXTURE = "fixtures/adjusted-standard/snapshot.json"
        private const val UI_TIMEOUT_MILLIS = 15_000L
        private const val LIFECYCLE_POLLS = 100
        private const val LIFECYCLE_POLL_MILLIS = 100L
        private const val ENLARGED_FONT_SCALE = 1.3f
        private const val RENDER_SETTLE_MILLIS = 1_000L
    }
}
