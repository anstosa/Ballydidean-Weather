package farm.ballydidean.weather.wear

import farm.ballydidean.weather.widget.ForecastProjector
import farm.ballydidean.weather.widget.WidgetForecastSnapshot
import java.time.Instant

internal class WearForegroundRefreshPolicy {
    private var firstFrame = true
    private var previouslyExpired = false

    // request once on entry and once when visible cached weather becomes hard-expired
    fun shouldRefresh(snapshot: WidgetForecastSnapshot?, now: Instant): Boolean {
        val expired = snapshot != null && ForecastProjector.isHardExpired(snapshot, now)
        val refresh = firstFrame || (expired && !previouslyExpired)
        firstFrame = false
        previouslyExpired = expired
        return refresh
    }
}
