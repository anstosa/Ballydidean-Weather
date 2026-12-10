package farm.ballydidean.weather.wear

import android.os.Looper
import androidx.wear.protolayout.DimensionBuilders.DpProp
import androidx.wear.protolayout.DeviceParametersBuilders
import androidx.wear.protolayout.LayoutElementBuilders.Box
import androidx.wear.protolayout.LayoutElementBuilders.Column
import androidx.wear.protolayout.LayoutElementBuilders.Image
import androidx.wear.protolayout.LayoutElementBuilders.LayoutElement
import androidx.wear.protolayout.LayoutElementBuilders.Row
import androidx.wear.tiles.RequestBuilders.TileRequest
import androidx.wear.tiles.testing.TestTileClient
import androidx.work.ListenableWorker
import androidx.work.WorkInfo
import androidx.work.WorkManager
import androidx.work.testing.TestWorkerBuilder
import androidx.work.testing.WorkManagerTestInitHelper
import androidx.work.workDataOf
import com.google.common.util.concurrent.ListenableFuture
import farm.ballydidean.weather.wear.data.WearAttempt
import farm.ballydidean.weather.wear.data.WearAttemptOutcome
import farm.ballydidean.weather.wear.data.WearBoundaryPlanner
import farm.ballydidean.weather.wear.data.WearPreferences
import farm.ballydidean.weather.wear.data.WearRefreshWorker
import farm.ballydidean.weather.wear.data.WearStorage
import farm.ballydidean.weather.wear.data.WearWorkScheduler
import farm.ballydidean.weather.widget.TemperatureUnit
import farm.ballydidean.weather.widget.WidgetForecastDecoder
import java.time.Instant
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33])
class WearTileServiceTest {
    // expose the robolectric application used by the real service controller
    private val context
        get() = RuntimeEnvironment.getApplication()
    private val executor = Executors.newCachedThreadPool()

    // isolate tile cache lifecycle and clock state before every request
    @Before
    fun prepareTileState() {
        WearStorage(context).clear()
        context.getSharedPreferences("weather-wear-preferences", 0).edit().clear().commit()
        context.getSharedPreferences("weather-wear-debug", 0).edit().putString("now", FIXTURE_NOW.toString()).commit()
        WorkManagerTestInitHelper.initializeTestWorkManager(context)
    }

    // stop test-owned execution and remove watch-private bytes
    @After
    fun cleanTileState() {
        executor.shutdownNow()
        WearStorage(context).clear()
        context.getSharedPreferences("weather-wear-debug", 0).edit().clear().commit()
        WorkManagerTestInitHelper.closeWorkDatabase()
    }

    // require every real timeline state to retain forecast navigation
    @Test
    fun tileProtoKeepsForecastLaunchActionAcrossFallbackAndNumericEntries() {
        val bytes = resource("fixtures/adjusted-standard/snapshot.json")
        val snapshot = WidgetForecastDecoder.decode(bytes)
        val numericPresentation = WearPresentation.create(snapshot, FIXTURE_NOW, TemperatureUnit.FAHRENHEIT)
        val fallbackPresentation = WearPresentation.create(null, FIXTURE_NOW, TemperatureUnit.FAHRENHEIT)
        val storage = WearStorage(context)
        val identity = checkNotNull(storage.writeSnapshot(bytes))
        assertTrue(storage.writeAttempt(WearAttempt(snapshot.receivedAt, WearAttemptOutcome.SUCCESS, identity)))
        WearPreferences.setTileLifecycle(context, WearPreferences.TileLifecycle.ACTIVE)

        val tile = awaitFuture(client().requestTile(tileRequest()))
        val entries = checkNotNull(tile.tileTimeline).timelineEntries
        assertEquals(2, entries.size)
        // inspect every actual proto rather than a duplicate navigation model
        for (entry in entries) {
            val proto = entry.toString()
            assertTrue(proto, proto.contains("forecast"))
            assertTrue(proto, proto.contains(context.packageName))
            assertTrue(proto, proto.contains(ForecastActivity::class.java.name))
            assertFalse(proto, proto.contains(numericPresentation.tile.status))
            assertFalse(proto, proto.contains(fallbackPresentation.tile.status))
            assertTileImageSize(entry)
        }

        val numeric = entries.single { entry ->
            // distinguish the bounded numeric state from the timeless fallback
            (entry.validity?.endMillis ?: 0) > 0
        }
        val expectedBoundary = checkNotNull(WearBoundaryPlanner.earliest(snapshot, FIXTURE_NOW))
        val validity = checkNotNull(numeric.validity)
        assertEquals(FIXTURE_NOW.toEpochMilli(), validity.startMillis)
        assertEquals(expectedBoundary.toEpochMilli(), validity.endMillis)
        assertTrue(numeric.toString(), numeric.toString().contains(numericPresentation.tile.description))

        // select the timeless fallback entry and retain its unavailable condition
        val fallback = entries.single { entry -> (entry.validity?.endMillis ?: 0) == 0L }
        assertTrue(fallback.toString(), fallback.toString().contains(fallbackPresentation.tile.description))
    }

    // activate and schedule tile ownership only for the initial unknown request
    @Test
    fun firstUnknownRequestSchedulesTileWorkOnlyOnce() {
        assertEquals(WearPreferences.TileLifecycle.UNKNOWN, WearPreferences.tileLifecycle(context))

        WearWorkScheduler.firstRequest(context)

        assertEquals(WearPreferences.TileLifecycle.ACTIVE, WearPreferences.tileLifecycle(context))
        val initialWork = tileWorkIdentities()
        assertEquals(1, initialWork.getValue(WearWorkScheduler.IMMEDIATE_WORK).size)
        assertEquals(1, initialWork.getValue(WearWorkScheduler.PERIODIC_WORK).size)
        assertTrue(initialWork.getValue(WearWorkScheduler.BOUNDARY_WORK).isEmpty())

        WearWorkScheduler.firstRequest(context)

        assertEquals(initialWork, tileWorkIdentities())
    }

    // prevent a worker repaint and subsequent renders from recreating active work
    @Test
    fun activeWorkerRepaintAndTileResponsesDoNotRescheduleWork() {
        val bytes = resource("fixtures/adjusted-standard/snapshot.json")
        val snapshot = WidgetForecastDecoder.decode(bytes)
        assertTrue(WearStorage(context).writeSnapshot(bytes) != null)
        WearWorkScheduler.tileAdded(context)
        val worker = TestWorkerBuilder.from(context, WearRefreshWorker::class.java, executor)
            .setInputData(workDataOf(WearRefreshWorker.REQUIRE_ACTIVE_TILE to true))
            .build()
        assertEquals(ListenableWorker.Result.success(), worker.doWork())
        WearWorkScheduler.scheduleBoundary(context, snapshot, FIXTURE_NOW)
        val initialWork = tileWorkIdentities()
        assertEquals(1, initialWork.getValue(WearWorkScheduler.BOUNDARY_WORK).count { !it.third.isFinished })

        awaitFuture(client().requestTile(tileRequest()))
        awaitFuture(client().requestTile(tileRequest()))
        WearWorkScheduler.firstRequest(context)
        WearWorkScheduler.firstRequest(context)

        assertEquals(initialWork, tileWorkIdentities())
    }

    // make removal durable before a late first request can recreate ownership
    @Test
    fun removalCallbackPersistsTombstoneAndGuardsLateRequests() {
        assertEquals(WearPreferences.TileLifecycle.UNKNOWN, WearPreferences.tileLifecycle(context))
        val client = client()
        awaitFuture(client.sendOnTileRemovedEvent())
        awaitLifecycle(WearPreferences.TileLifecycle.REMOVED)
        WearWorkScheduler.firstRequest(context)
        assertEquals(WearPreferences.TileLifecycle.REMOVED, WearPreferences.tileLifecycle(context))
        assertTrue(!WearPreferences.tileActive(context))
        assertTrue(tileWorkIdentities().values.all(List<*>::isEmpty))
    }

    // construct one supported robolectric tile client around the real service
    private fun client(): TestTileClient<WeatherTileService> {
        return TestTileClient(WeatherTileService(), executor)
    }

    // supply the round watch geometry required by material tile rendering
    private fun tileRequest(): androidx.wear.tiles.RequestBuilders.TileRequest {
        val device = DeviceParametersBuilders.DeviceParameters.Builder()
            .setScreenWidthDp(192)
            .setScreenHeightDp(192)
            .setScreenDensity(2f)
            .setFontScale(1f)
            .setDevicePlatform(DeviceParametersBuilders.DEVICE_PLATFORM_WEAR_OS)
            .setScreenShape(DeviceParametersBuilders.SCREEN_SHAPE_ROUND)
            .build()
        return TileRequest.Builder().setDeviceConfiguration(device).build()
    }

    // require the actual emitted image dimensions on every timeline layout
    private fun assertTileImageSize(entry: androidx.wear.protolayout.TimelineBuilders.TimelineEntry) {
        val root = checkNotNull(checkNotNull(entry.layout).root)
        val images = findImages(root)
        assertEquals("Tile layout should contain one weather image", 1, images.size)
        val image = images.single()
        assertTrue("Tile image width was not fixed dp", image.width is DpProp)
        assertTrue("Tile image height was not fixed dp", image.height is DpProp)
        assertEquals(WEATHER_IMAGE_SIZE_DP, (image.width as DpProp).value, 0f)
        assertEquals(WEATHER_IMAGE_SIZE_DP, (image.height as DpProp).value, 0f)
    }

    // traverse the standard container elements emitted by material primarylayout
    private fun findImages(element: LayoutElement): List<Image> {
        return when (element) {
            is Image -> listOf(element)
            is Box -> element.contents.flatMap(::findImages)
            is Column -> element.contents.flatMap(::findImages)
            is Row -> element.contents.flatMap(::findImages)
            else -> emptyList()
        }
    }

    // wait only for the service-owned fifo callback to persist its lifecycle state
    private fun awaitLifecycle(expected: WearPreferences.TileLifecycle) {
        // bound asynchronous callback completion to one second
        repeat(100) {
            // return when the persisted tombstone is visible
            if (WearPreferences.tileLifecycle(context) == expected) {
                return
            }
            Thread.sleep(10)
        }
        assertEquals(expected, WearPreferences.tileLifecycle(context))
    }

    // snapshot persisted work identity and generation behind workmanager query barriers
    private fun tileWorkIdentities(): Map<String, List<Triple<String, Int, WorkInfo.State>>> {
        val manager = WorkManager.getInstance(context)
        val names = listOf(
            WearWorkScheduler.IMMEDIATE_WORK,
            WearWorkScheduler.PERIODIC_WORK,
            WearWorkScheduler.BOUNDARY_WORK
        )
        return names.associateWith { name ->
            manager.getWorkInfosForUniqueWork(name).get(5, TimeUnit.SECONDS)
                .map { work -> Triple(work.id.toString(), work.generation, work.state) }
                .sortedBy { identity -> identity.first }
        }
    }

    // advance robolectric's service binder queue while awaiting one client result
    private fun <T> awaitFuture(future: ListenableFuture<T>): T {
        // allow the tile client's 30-second request timeout to complete on slow runners
        val startedAt = System.nanoTime()
        val timeout = TimeUnit.SECONDS.toNanos(35)
        // keep pumping callbacks throughout the bounded wait
        while (System.nanoTime() - startedAt < timeout) {
            Shadows.shadowOf(Looper.getMainLooper()).idle()
            // return only after the client has completed its binder callback
            if (future.isDone) {
                return future.get()
            }
            Thread.sleep(10)
        }
        // fail without blocking the main looper that must deliver the callback
        return future.get(0, TimeUnit.SECONDS)
    }

    // load one canonical checked-in public forecast
    private fun resource(path: String): ByteArray {
        return checkNotNull(javaClass.classLoader?.getResourceAsStream(path)) { "missing resource $path" }
            .use { stream -> stream.readBytes() }
    }

    companion object {
        private val FIXTURE_NOW = Instant.parse("2026-09-12T19:00:00Z")
        private const val WEATHER_IMAGE_SIZE_DP = 96f
    }
}
