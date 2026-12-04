package farm.ballydidean.weather.wear

import farm.ballydidean.weather.widget.ForecastIntervalProjection
import farm.ballydidean.weather.widget.ForecastProjector
import farm.ballydidean.weather.widget.OvernightProjection
import farm.ballydidean.weather.widget.RefreshEvidence
import farm.ballydidean.weather.widget.TemperatureUnit
import farm.ballydidean.weather.widget.WeatherCondition
import farm.ballydidean.weather.widget.WidgetForecastSnapshot
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

data class WearForecastRow(
    val key: String,
    val time: String,
    val temperature: String,
    val description: String,
    val artwork: Int,
    val status: String,
    val overnight: Boolean = false
)

data class WearPresentation(
    val tile: WearForecastRow,
    val rows: List<WearForecastRow>,
    val status: String,
    val unit: TemperatureUnit
) {
    companion object {
        private val siteZone = ZoneId.of("America/Los_Angeles")
        private val hourFormat = DateTimeFormatter.ofPattern("ha", Locale.US).withZone(siteZone)

        // adapt shared weather meaning to watch-specific day and night surfaces
        fun create(
            snapshot: WidgetForecastSnapshot?,
            now: Instant,
            unit: TemperatureUnit,
            evidence: RefreshEvidence = RefreshEvidence.None
        ): WearPresentation {
            // never display expired numbers or invent weather before the first fetch
            if (snapshot == null) return unavailable(unit)
            val projection = ForecastProjector.project(snapshot, now, unit, evidence)
            // hard expiry takes precedence over the anchored overnight state
            if (projection.hardExpired) return unavailable(unit)
            val overnight = when (val night = projection.overnight) {
                is OvernightProjection.Available -> row(night.interval, "Overnight", unit, true)
                is OvernightProjection.Unavailable -> missingOvernight()
            }
            val current = projection.current?.takeIf { now >= it.start && now < it.end }
            val rows = mutableListOf<WearForecastRow>()
            // keep each remaining hour independently reachable on the scrollable screen
            current?.let { rows += row(it, "Now", unit) }
            // preserve chronological membership rather than launcher width grouping
            projection.remaining.forEach { interval ->
                rows += row(interval, hourFormat.format(interval.start).lowercase(Locale.US), unit)
            }
            rows += overnight
            val nightTime = now >= snapshot.calendar.cutoff
            val tile = when {
                current != null -> row(current, "Now", unit)
                nightTime -> overnight
                else -> unavailable(unit).tile
            }
            // make known failed retrieval distinct from age-based staleness on the tile
            val tileWithStatus = if (evidence is RefreshEvidence.Failure) tile.copy(status = "Offline · cached") else tile
            val status = when {
                evidence is RefreshEvidence.Failure -> "Offline · cached forecast"
                projection.stale -> "Stale · cached forecast"
                else -> "Ballydidean Farm"
            }
            return WearPresentation(tileWithStatus, rows, status, unit)
        }

        // label the unavailable state without showing expired anchored weather
        private fun unavailable(unit: TemperatureUnit): WearPresentation {
            val row = WearForecastRow("unavailable", "Farm weather", "—", "Weather unavailable", R.drawable.ic_unavailable, "Refresh needed")
            return WearPresentation(row, emptyList(), "Refresh needed", unit)
        }

        // keep missing overnight coverage explicit rather than silently dropping the row
        private fun missingOvernight(): WearForecastRow = WearForecastRow(
            "overnight", "Overnight", "—", "Overnight forecast unavailable", R.drawable.ic_unavailable, "Unavailable", true
        )

        // format one shared interval without changing its selected values or artwork rules
        private fun row(interval: ForecastIntervalProjection, time: String, unit: TemperatureUnit, overnight: Boolean = false): WearForecastRow {
            val condition = when {
                interval.isNight && interval.weatherCondition == WeatherCondition.SUNNY -> "Clear"
                interval.isNight && interval.weatherCondition == WeatherCondition.PARTLY_CLOUDY -> "Partly cloudy night"
                else -> interval.weatherCondition.accessibleName.replaceFirstChar(Char::uppercaseChar)
            }
            // announce the shared high-wind threshold
            val wind = if (interval.highWind) " · high wind" else ""
            // keep unavailable temperatures free of numeric-unit decoration
            val temperature = if (interval.temperatureLabel == "—") "—" else interval.temperatureLabel + unit.symbol.removePrefix("°")
            // retain freshness and provenance in the watch label
            val status = if (interval.stale) "Stale" else interval.status.name.lowercase(Locale.US)
            return WearForecastRow(
                interval.start.toString(), time, temperature,
                condition + wind, artwork(interval), status, overnight
            )
        }

        // map only the existing approved artwork without tinting or redrawing
        private fun artwork(interval: ForecastIntervalProjection): Int = when (interval.weatherCondition) {
            WeatherCondition.SUNNY -> when {
                interval.isNight && interval.highWind -> R.drawable.ic_weather_clear_night_wind
                interval.isNight -> R.drawable.ic_weather_clear_night
                interval.highWind -> R.drawable.ic_weather_sunny_wind
                else -> R.drawable.ic_weather_sunny
            }
            WeatherCondition.PARTLY_CLOUDY -> when {
                interval.isNight && interval.highWind -> R.drawable.ic_weather_partly_night_wind
                interval.isNight -> R.drawable.ic_weather_partly_night
                interval.highWind -> R.drawable.ic_weather_partly_wind
                else -> R.drawable.ic_weather_partly
            }
            // select the supplied cloudy wind variant
            WeatherCondition.CLOUDY -> if (interval.highWind) R.drawable.ic_weather_cloudy_wind else R.drawable.ic_weather_cloudy
            // select the supplied light-rain wind variant
            WeatherCondition.LIGHT_RAIN -> if (interval.highWind) R.drawable.ic_weather_light_rain_wind else R.drawable.ic_weather_light_rain
            // select the supplied heavy-rain wind variant
            WeatherCondition.HEAVY_RAIN -> if (interval.highWind) R.drawable.ic_weather_heavy_rain_wind else R.drawable.ic_weather_heavy_rain
            WeatherCondition.UNAVAILABLE -> R.drawable.ic_unavailable
        }
    }
}
