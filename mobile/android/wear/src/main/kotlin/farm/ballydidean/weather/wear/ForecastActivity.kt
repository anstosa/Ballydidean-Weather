package farm.ballydidean.weather.wear

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import farm.ballydidean.weather.wear.data.WearPreferences
import farm.ballydidean.weather.wear.data.WearRepository
import farm.ballydidean.weather.wear.data.WearWorkScheduler
import farm.ballydidean.weather.widget.TemperatureUnit
import java.time.Instant
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import farm.ballydidean.weather.wear.data.WearBoundaryPlanner
import java.time.Duration
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class ForecastActivity : ComponentActivity() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private var visibleJob: Job? = null
    private var presentation by mutableStateOf(WearPresentation.create(null, Instant.now(), TemperatureUnit.FAHRENHEIT))

    // open the native watch forecast without phone navigation or web content
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            WearForecastScreen(presentation, ::changeUnit)
        }
    }

    // refresh cached presentation only while the activity is visible
    override fun onResume() {
        super.onResume()
        visibleJob?.cancel()
        visibleJob = scope.launch {
            val refreshPolicy = WearForegroundRefreshPolicy()
            // reevaluate actual clock boundaries without polling the network in the ui
            while (isActive) {
                val frame = withContext(Dispatchers.IO) {
                    val state = WearRepository(applicationContext).readState()
                    val now = WearClock.now(applicationContext)
                    // request a fresh acquisition once when an open screen crosses hard expiry
                    if (refreshPolicy.shouldRefresh(state.snapshot, now)) {
                        WearWorkScheduler.activityOpened(applicationContext)
                    }
                    val view = WearPresentation.create(state.snapshot, now, WearPreferences.unit(applicationContext), state.evidence)
                    val boundary = state.snapshot?.let { WearBoundaryPlanner.earliest(it, now, forecastScreen = true) }
                    val wait = boundary?.let { Duration.between(now, it).toMillis().coerceIn(1L, 15_000L) } ?: 15_000L
                    view to wait
                }
                presentation = frame.first
                delay(frame.second)
            }
        }
    }

    // stop foreground cache reads when the screen is no longer visible
    override fun onPause() {
        visibleJob?.cancel()
        super.onPause()
    }

    // release activity-owned coroutines without cancelling background tile work
    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    // recompute display values from exact-bound cache evidence and the current clock
    private fun loadPresentation(): WearPresentation {
        val state = WearRepository(applicationContext).readState()
        return WearPresentation.create(state.snapshot, WearClock.now(applicationContext), WearPreferences.unit(applicationContext), state.evidence)
    }

    // persist the watch-local unit and repaint both watch surfaces
    private fun changeUnit() {
        scope.launch {
            presentation = withContext(Dispatchers.IO) {
                val unit = WearPreferences.unit(applicationContext)
                val next = if (unit == TemperatureUnit.FAHRENHEIT) TemperatureUnit.CELSIUS else TemperatureUnit.FAHRENHEIT
                WearPreferences.setUnit(applicationContext, next)
                loadPresentation()
            }
        }
    }
}
