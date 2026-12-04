package farm.ballydidean.weather.widget

import java.time.Duration
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.abs
import kotlin.math.floor

// identify the supported local display units
enum class TemperatureUnit {
    FAHRENHEIT,
    CELSIUS;

    val symbol: String
        // label the selected display unit
        get() = if (this == FAHRENHEIT) "°F" else "°C"
}

// classify one interval's unrounded rainfall
enum class RainCondition(val accessibleName: String) {
    DRY("dry"),
    SPRINKLE("sprinkle"),
    RAIN("rain"),
    UNAVAILABLE("unavailable")
}

// classify the combined rain and cloud presentation
enum class WeatherCondition(val accessibleName: String) {
    SUNNY("sunny"),
    PARTLY_CLOUDY("partly cloudy"),
    CLOUDY("cloudy"),
    LIGHT_RAIN("light rain"),
    HEAVY_RAIN("heavy rain"),
    UNAVAILABLE("conditions unavailable")
}

// retain the shared phone and watch temperature bands
enum class WidgetTemperatureTone {
    NEUTRAL,
    COLD,
    WARM,
    HOT;

    companion object {
        // map the unrounded celsius value to the shared display bands
        fun fromCelsius(value: Double?): WidgetTemperatureTone {
            // keep missing readings visually neutral
            if (value == null || !value.isFinite()) return NEUTRAL
            return when {
                value < (55.0 - 32.0) * 5.0 / 9.0 -> COLD
                value <= (70.0 - 32.0) * 5.0 / 9.0 -> NEUTRAL
                value <= (80.0 - 32.0) * 5.0 / 9.0 -> WARM
                else -> HOT
            }
        }
    }
}

// carry only host-validated refresh evidence into pure projection
sealed interface RefreshEvidence {
    data object None : RefreshEvidence
    data class BoundSuccess(val attemptedAt: Instant) : RefreshEvidence
    data class Failure(val attemptedAt: Instant, val outcome: String) : RefreshEvidence
}

// pair one effective value with its selected provenance
data class EffectiveForecastField(
    val mode: ForecastMode,
    val value: Double?,
    val source: ForecastSource?
)

// expose one host-selected interval without presentation geometry
data class ForecastIntervalProjection(
    val start: Instant,
    val end: Instant,
    val hourCount: Int,
    val status: ForecastStatus,
    val minimumTemperature: Int?,
    val maximumTemperature: Int?,
    val temperatureLabel: String,
    val rainCondition: RainCondition,
    val weatherCondition: WeatherCondition,
    val highWind: Boolean,
    val temperatureTone: WidgetTemperatureTone,
    val isNight: Boolean,
    val accessibleHours: String,
    val stale: Boolean
)

// require every forecast host to handle overnight availability explicitly
sealed interface OvernightProjection {
    data class Available(val interval: ForecastIntervalProjection) : OvernightProjection
    data class Unavailable(val start: Instant, val end: Instant) : OvernightProjection
}

// expose the complete watch-oriented time projection
data class ForecastProjection(
    val current: ForecastIntervalProjection?,
    val remaining: List<ForecastIntervalProjection>,
    val overnight: OvernightProjection,
    val stale: Boolean,
    val hardExpired: Boolean
)

// centralize weather policy while leaving host lifecycles independent
object ForecastProjector {
    private val siteZone = ZoneId.of("America/Los_Angeles")

    // project the watch-visible hourly and overnight forecast
    fun project(
        snapshot: WidgetForecastSnapshot,
        now: Instant,
        unit: TemperatureUnit,
        evidence: RefreshEvidence = RefreshEvidence.None
    ): ForecastProjection {
        val hardExpired = isHardExpired(snapshot, now)
        val first = when {
            now < snapshot.calendar.dayStart -> 0
            else -> snapshot.hours.indexOfFirst { now >= it.start && now < it.end }
        }
        val daytime = if (hardExpired || first < 0 || now >= snapshot.calendar.cutoff) {
            emptyList()
        } else {
            snapshot.hours.drop(first).takeWhile { it.start < snapshot.calendar.cutoff }
        }
        val intervals = daytime.map { hour ->
            projectInterval(snapshot, listOf(hour), now, unit, evidence, hardExpired)
        }
        val overnight = projectOvernight(snapshot, now, unit, evidence)
        val visible = intervals + listOfNotNull((overnight as? OvernightProjection.Available)?.interval)
        val stale = if (visible.isEmpty()) {
            stale(snapshot, emptyList(), now, evidence)
        } else {
            visible.any { it.stale }
        }
        return ForecastProjection(
            current = intervals.firstOrNull(),
            remaining = intervals.drop(1),
            overnight = overnight,
            stale = stale,
            hardExpired = hardExpired
        )
    }

    // project one caller-selected contiguous interval without host geometry
    fun projectInterval(
        snapshot: WidgetForecastSnapshot,
        members: List<ForecastHour>,
        now: Instant,
        unit: TemperatureUnit,
        evidence: RefreshEvidence = RefreshEvidence.None,
        hardExpired: Boolean = isHardExpired(snapshot, now)
    ): ForecastIntervalProjection {
        require(members.isNotEmpty()) { "forecast interval is empty" }
        // reject noncontiguous host membership
        for (index in 1 until members.size) {
            require(members[index - 1].end == members[index].start) { "forecast interval is not contiguous" }
        }
        val temperatures = members.map { effective(it.temperatureC, now, hardExpired) }
        val rains = members.map { effective(it.rainMmPerHour, now, hardExpired) }
        val clouds = members.map { optionalEffective(it.cloudCoverPercent, now, hardExpired) }
        val winds = members.map { optionalEffective(it.windSpeedMps, now, hardExpired) }
        val fields = temperatures + rains +
            members.mapNotNull { it.cloudCoverPercent?.let { field -> effective(field, now, hardExpired) } } +
            members.mapNotNull { it.windSpeedMps?.let { field -> effective(field, now, hardExpired) } }
        val selectedTemperature = representativeTemperature(temperatures)
        val range = temperatureRange(temperatures, unit)
        return ForecastIntervalProjection(
            start = members.first().start,
            end = members.last().end,
            hourCount = members.size,
            status = WidgetForecastDecoder.summarize(fields.map { it.mode }),
            minimumTemperature = range?.first,
            maximumTemperature = range?.second,
            temperatureLabel = selectedTemperature?.let { "${roundTemperature(convertTemperature(it, unit))}°" } ?: "—",
            rainCondition = rainCondition(rains),
            weatherCondition = weatherCondition(rains, clouds),
            highWind = winds.any { (it.value ?: 0.0) >= 8.9408 },
            temperatureTone = WidgetTemperatureTone.fromCelsius(selectedTemperature),
            isNight = members.first().start.atZone(siteZone).hour < 7 ||
                snapshot.calendar.sunset?.let { members.first().start >= it } == true,
            accessibleHours = accessibleHours(members),
            stale = stale(snapshot, fields, now, evidence)
        )
    }

    // project the complete eight-pm-through-seven-am summary
    fun projectOvernight(
        snapshot: WidgetForecastSnapshot,
        now: Instant,
        unit: TemperatureUnit,
        evidence: RefreshEvidence = RefreshEvidence.None
    ): OvernightProjection {
        val start = snapshot.calendar.cutoff
        val end = snapshot.calendar.overnightEnd ?: snapshot.calendar.dayEnd
        val expectedHours = Duration.between(start, end).toHours()
        val members = snapshot.hours.filter { it.start >= start && it.end <= end }
        // expose incomplete legacy or truncated nights explicitly
        if (snapshot.calendar.overnightEnd == null || members.isEmpty() || members.size.toLong() != expectedHours) {
            return OvernightProjection.Unavailable(start, end)
        }
        val hardExpired = isHardExpired(snapshot, now)
        val base = projectInterval(snapshot, members, now, unit, evidence, hardExpired)
        val temperatures = members.map { effective(it.temperatureC, now, hardExpired) }
        val winds = members.map { optionalEffective(it.windSpeedMps, now, hardExpired) }
        val minimum = if (temperatures.any { it.value == null }) null else temperatures.minOf { it.value!! }
        val highWind = winds.any { (it.value ?: 0.0) >= 8.9408 }
        val condition = if (!highWind && winds.any { it.value == null }) {
            WeatherCondition.UNAVAILABLE
        } else {
            base.weatherCondition
        }
        return OvernightProjection.Available(
            base.copy(
                temperatureLabel = minimum?.let { "${roundTemperature(convertTemperature(it, unit))}°" } ?: "—",
                weatherCondition = condition,
                highWind = highWind,
                temperatureTone = WidgetTemperatureTone.fromCelsius(minimum),
                isNight = true,
                accessibleHours = "Overnight, ${base.accessibleHours}, low"
            )
        )
    }

    // apply correction and hard-expiry boundaries together
    fun effective(field: ForecastField, now: Instant, hardExpired: Boolean): EffectiveForecastField {
        // remove numeric weather after hard expiry
        if (hardExpired) {
            return EffectiveForecastField(ForecastMode.UNAVAILABLE, null, null)
        }
        // retain an adjustment only before its deadline
        if (field.mode == ForecastMode.ADJUSTED && field.selectedUntil != null && now < field.selectedUntil) {
            return EffectiveForecastField(ForecastMode.ADJUSTED, field.selected, field.selectedSource)
        }
        // demote value and provenance to the captured raw pair
        if (field.raw != null && field.rawSource != null) {
            return EffectiveForecastField(ForecastMode.RAW, field.raw, field.rawSource)
        }
        return EffectiveForecastField(ForecastMode.UNAVAILABLE, null, null)
    }

    // evaluate the shared numeric expiry boundary
    fun isHardExpired(snapshot: WidgetForecastSnapshot, now: Instant): Boolean {
        val calendarEnd = snapshot.calendar.overnightEnd ?: snapshot.calendar.dayEnd
        return now >= minOf(calendarEnd, snapshot.receivedAt.plus(Duration.ofHours(24)))
    }

    // retain absent legacy condition fields as unknown
    private fun optionalEffective(field: ForecastField?, now: Instant, expired: Boolean): EffectiveForecastField {
        return field?.let { effective(it, now, expired) }
            ?: EffectiveForecastField(ForecastMode.UNAVAILABLE, null, null)
    }

    // select the same unrounded representative temperature for text and tone
    private fun representativeTemperature(fields: List<EffectiveForecastField>): Double? {
        // reject partial interval temperatures
        if (fields.any { it.value == null }) return null
        val values = fields.map { it.value!! }
        val mean = values.average()
        val meanFahrenheit = convertTemperature(mean, TemperatureUnit.FAHRENHEIT)
        return when {
            meanFahrenheit > 65.0 -> values.max()
            meanFahrenheit < 50.0 -> values.min()
            else -> mean
        }
    }

    // let the wettest member override mean cloud coverage
    private fun weatherCondition(
        rains: List<EffectiveForecastField>,
        clouds: List<EffectiveForecastField>
    ): WeatherCondition {
        // never infer fair weather from missing rainfall
        if (rains.any { it.value == null }) return WeatherCondition.UNAVAILABLE
        val rain = rains.maxOf { it.value!! }
        // preserve real rain without requiring cloud coverage
        if (rain > 0) return if (rain < 2.5) WeatherCondition.LIGHT_RAIN else WeatherCondition.HEAVY_RAIN
        // require cloud coverage before calling dry weather fair
        if (clouds.any { it.value == null }) return WeatherCondition.UNAVAILABLE
        val coverage = clouds.map { it.value!! }.average()
        return when {
            coverage < 25 -> WeatherCondition.SUNNY
            coverage < 75 -> WeatherCondition.PARTLY_CLOUDY
            else -> WeatherCondition.CLOUDY
        }
    }

    // convert and round a complete interval range
    private fun temperatureRange(
        fields: List<EffectiveForecastField>,
        unit: TemperatureUnit
    ): Pair<Int, Int>? {
        // keep partial ranges unavailable
        if (fields.any { it.value == null }) return null
        val rounded = fields.map { roundTemperature(convertTemperature(it.value!!, unit)) }
        return rounded.min() to rounded.max()
    }

    // classify the wettest unrounded interval member
    private fun rainCondition(fields: List<EffectiveForecastField>): RainCondition {
        // never present missing rain as dry
        if (fields.any { it.value == null }) return RainCondition.UNAVAILABLE
        return when (val maximum = fields.maxOf { it.value!! }) {
            0.0 -> RainCondition.DRY
            in 0.0..2.5 -> RainCondition.SPRINKLE
            else -> RainCondition.RAIN
        }
    }

    // make refresh acquisition and source clocks conservative
    private fun stale(
        snapshot: WidgetForecastSnapshot,
        fields: List<EffectiveForecastField>,
        now: Instant,
        evidence: RefreshEvidence
    ): Boolean {
        val acquisitionAge = Duration.between(snapshot.receivedAt, now)
        // reject future or old acquisition clocks
        if (acquisitionAge.isNegative || acquisitionAge > Duration.ofMinutes(90)) return true
        // reject failed or impossible bound refresh evidence
        when (evidence) {
            RefreshEvidence.None -> Unit
            is RefreshEvidence.Failure -> return true
            is RefreshEvidence.BoundSuccess -> {
                // require evidence within the snapshot-to-render interval
                if (evidence.attemptedAt < snapshot.receivedAt || evidence.attemptedAt > now) return true
            }
        }
        // inspect every selected source clock
        for (field in fields) {
            val source = field.source ?: continue
            val receiptAge = Duration.between(source.receivedAt, now)
            val runAge = source.runAt?.let { Duration.between(it, now) }
            // reject future or more-than-twelve-hour source clocks
            if (receiptAge.isNegative || receiptAge > Duration.ofHours(12) ||
                runAge?.isNegative == true || runAge != null && runAge > Duration.ofHours(12)
            ) return true
        }
        return false
    }

    // convert only fahrenheit displays
    private fun convertTemperature(value: Double, unit: TemperatureUnit): Double {
        return if (unit == TemperatureUnit.FAHRENHEIT) value * 9.0 / 5.0 + 32.0 else value
    }

    // round midpoint ties away from zero
    private fun roundTemperature(value: Double): Int {
        val rounded = if (value < 0) -floor(abs(value) + 0.5) else floor(value + 0.5)
        return rounded.toInt()
    }

    // describe the complete interval range
    private fun accessibleHours(members: List<ForecastHour>): String {
        val formatter = DateTimeFormatter.ofPattern("h a z", Locale.US)
        val start = members.first().start.atZone(siteZone).format(formatter)
        val end = members.last().end.atZone(siteZone).format(formatter)
        return "$start through $end"
    }
}
