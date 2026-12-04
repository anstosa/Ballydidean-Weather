package farm.ballydidean.weather.wear

import androidx.wear.protolayout.LayoutElementBuilders.Layout
import androidx.wear.protolayout.TimelineBuilders.Timeline
import androidx.wear.protolayout.TimelineBuilders.TimelineEntry
import androidx.wear.protolayout.TimelineBuilders.TimeInterval
import androidx.wear.protolayout.material3.MaterialScope
import androidx.wear.tiles.EventBuilders
import androidx.wear.tiles.Material3TileService
import androidx.wear.tiles.RequestBuilders.TileRequest
import androidx.wear.tiles.TileBuilders.Tile
import farm.ballydidean.weather.wear.data.WearPreferences
import farm.ballydidean.weather.wear.data.WearRepository
import farm.ballydidean.weather.wear.data.WearWorkScheduler
import farm.ballydidean.weather.wear.data.WearBoundaryPlanner
import java.util.concurrent.Executors
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

class WeatherTileService : Material3TileService(allowDynamicTheme = false) {
    // return bounded cached content while scheduling refresh independently of the response
    override suspend fun MaterialScope.tileResponse(requestParams: TileRequest): Tile {
        val app = applicationContext
        lifecycleEvents.execute { WearWorkScheduler.firstRequest(app) }
        val state = withContext(Dispatchers.IO) { WearRepository(app).readState() }
        val unit = withContext(Dispatchers.IO) { WearPreferences.unit(app) }
        val now = WearClock.now(app)
        val presentation = WearPresentation.create(state.snapshot, now, unit, state.evidence)
        val boundary = state.snapshot?.let { WearBoundaryPlanner.earliest(it, now) }
        val timeline = Timeline.Builder()
        // keep a navigation-capable fallback after a validity boundary if updates are throttled
        timeline.addTimelineEntry(TimelineEntry.Builder().setLayout(
            Layout.Builder().setRoot(weatherTileLayout(WearPresentation.create(null, now, unit).tile, packageName)).build()
        ).build())
        // expire numeric presentation at the next semantic boundary even without a worker callback
        if (boundary != null) {
            timeline.addTimelineEntry(TimelineEntry.Builder().setValidity(
                TimeInterval.Builder().setStartMillis(now.toEpochMilli()).setEndMillis(boundary.toEpochMilli()).build()
            ).setLayout(Layout.Builder().setRoot(weatherTileLayout(presentation.tile, packageName)).build()).build())
        }
        return Tile.Builder().setFreshnessIntervalMillis(60_000L).setTileTimeline(timeline.build()).build()
    }

    // own periodic refresh only while the tile is installed
    override fun onTileAddEvent(requestParams: EventBuilders.TileAddEvent) {
        WearWorkScheduler.tileAdded(applicationContext)
    }

    // cancel only wear-owned periodic and boundary work after tile removal
    override fun onTileRemoveEvent(requestParams: EventBuilders.TileRemoveEvent) {
        WearWorkScheduler.tileRemoved(applicationContext)
    }

    companion object {
        // preserve event ordering and completion independently of a short-lived service instance
        private val lifecycleEvents = Executors.newSingleThreadExecutor { runnable ->
            Thread(runnable, "weather-wear-lifecycle").apply { isDaemon = true }
        }
    }
}
