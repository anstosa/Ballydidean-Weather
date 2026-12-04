package farm.ballydidean.weather.widget

import java.time.Duration
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

enum class WidgetPresentationMode {
    WEATHER,
    BEDTIME,
    UNAVAILABLE
}

data class WidgetGroup(
    val start: Instant,
    val end: Instant,
    val hourCount: Int,
    val isNow: Boolean,
    val status: ForecastStatus,
    val minimumTemperature: Int?,
    val maximumTemperature: Int?,
    val temperatureLabel: String,
    val condition: RainCondition,
    val hourLabel: String,
    val landscapeLabel: String,
    val accessibleHours: String,
    val weatherCondition: WeatherCondition = WeatherCondition.UNAVAILABLE,
    val highWind: Boolean = false,
    val temperatureTone: WidgetTemperatureTone = WidgetTemperatureTone.NEUTRAL,
    val isNight: Boolean = false
) {
    // describe every visible forecast semantic
    fun accessibilityLabel(): String {
        // announce wind emphasis alongside the selected condition
        val wind = if (highWind) ", high wind" else ""
        // describe a clear night without announcing sunshine
        val conditionName = if (isNight && weatherCondition == WeatherCondition.SUNNY) "clear" else weatherCondition.accessibleName
        return "$accessibleHours, $temperatureLabel, $conditionName$wind, ${status.wireName()}"
    }
}

data class WidgetPresentation(
    val date: String,
    val groups: List<WidgetGroup>,
    val status: ForecastStatus,
    val stale: Boolean,
    val hardExpired: Boolean,
    val mode: WidgetPresentationMode,
    val showBedtime: Boolean,
    val message: String?,
    val footer: String,
    val sunset: Instant?,
    val generatedAt: Instant,
    val unit: TemperatureUnit,
    val bedtimeStart: Instant? = null,
    val bedtimeEnd: Instant? = null,
    val overnight: WidgetGroup? = null
) {
    val showCredit: Boolean
        get() = groups.isNotEmpty() || overnight != null
}

object WidgetSemanticRenderer {
    private val siteZone = ZoneId.of("America/Los_Angeles")
    private val timeFormatter = DateTimeFormatter.ofPattern("h:mm", Locale.US)

    // recompute cached weather at the supplied clock
    fun render(
        snapshot: WidgetForecastSnapshot,
        now: Instant,
        unit: TemperatureUnit,
        attempt: WidgetAttempt? = null,
        maxSegments: Int = WidgetRowGeometry.MIN_WEATHER_SEGMENTS
    ): WidgetPresentation {
        val hardExpired = ForecastProjector.isHardExpired(snapshot, now)
        val evidence = attempt.toRefreshEvidence()
        val first = when {
            now < snapshot.calendar.dayStart -> 0
            else -> snapshot.hours.indexOfFirst { now >= it.start && now < it.end }
        }
        val remaining = if (hardExpired || first < 0 || now >= snapshot.calendar.cutoff) {
            emptyList()
        } else {
            snapshot.hours.drop(first).takeWhile { it.start < snapshot.calendar.cutoff }
        }
        val capacity = maxOf(WidgetRowGeometry.MIN_WEATHER_SEGMENTS, maxSegments)
        var blockHours = 1
        // widen only future blocks until all hours fit the single row
        while (1 + (remaining.size - 1 + blockHours - 1) / blockHours > capacity) {
            blockHours += 1
        }
        val memberships = remaining.take(1).map { listOf(it) }.toMutableList()
        val future = remaining.drop(1)
        val forecastCount = minOf(future.size, capacity - 1)
        var consumed = 0
        // use every available panel before reserving any space for bedtime
        for (index in 0 until forecastCount) {
            val reserved = forecastCount - index - 1
            val count = minOf(blockHours, future.size - consumed - reserved)
            memberships += future.subList(consumed, consumed + count)
            consumed += count
        }
        // project chosen phone groups through the shared weather policy
        val projections = memberships.map { members ->
            ForecastProjector.projectInterval(snapshot, members, now, unit, evidence, hardExpired)
        }
        // retain phone labels and geometry outside the shared core
        val groups = projections.mapIndexed { groupIndex, projection ->
            val members = memberships[groupIndex]
            val isNow = groupIndex == 0 && now >= members.first().start && now < members.first().end
            projection.toWidgetGroup(members, isNow)
        }
        val mode = when {
            hardExpired -> WidgetPresentationMode.UNAVAILABLE
            groups.isEmpty() -> WidgetPresentationMode.BEDTIME
            else -> WidgetPresentationMode.WEATHER
        }
        // introduce overnight at four pm when fewer than five daytime hours remain
        val showBedtime = mode == WidgetPresentationMode.BEDTIME ||
            (mode == WidgetPresentationMode.WEATHER && groups.size < WidgetRowGeometry.MIN_WEATHER_SEGMENTS)
        // preserve launcher-only overnight visibility
        val overnightProjection = if (showBedtime) ForecastProjector.projectOvernight(snapshot, now, unit, evidence) else null
        // omit the legacy unavailable overnight value without changing phone layout
        val overnight = when (val projected = overnightProjection) {
            null -> null
            is OvernightProjection.Available -> projected.interval.toOvernightWidgetGroup()
            is OvernightProjection.Unavailable -> null
        }
        // aggregate only weather represented by the phone host
        val visibleStaleness = projections.map { it.stale } +
            listOfNotNull((overnightProjection as? OvernightProjection.Available)?.interval?.stale)
        val stale = visibleStaleness.any { it } ||
            visibleStaleness.isEmpty() && ForecastProjector.project(snapshot, now, unit, evidence).stale
        val statuses = projections.map { it.status } + listOfNotNull(overnight?.status)
        val status = summarizeStatuses(statuses, snapshot.status, hardExpired)
        val message = when {
            mode == WidgetPresentationMode.UNAVAILABLE -> "refresh needed"
            showBedtime -> overnight?.temperatureLabel ?: "—"
            else -> null
        }
        val sunset = if (hardExpired) null else snapshot.calendar.sunset
        return WidgetPresentation(
            date = snapshot.calendar.date.toString(),
            groups = groups,
            status = status,
            stale = stale,
            hardExpired = hardExpired,
            mode = mode,
            showBedtime = showBedtime,
            message = message,
            footer = footer(snapshot, now, sunset, status, stale, unit),
            sunset = sunset,
            generatedAt = snapshot.generatedAt,
            unit = unit,
            bedtimeStart = snapshot.calendar.cutoff,
            bedtimeEnd = snapshot.calendar.overnightEnd,
            overnight = overnight
        )
    }

    // create an honest empty presentation
    fun unavailable(now: Instant, unit: TemperatureUnit): WidgetPresentation {
        return WidgetPresentation(
            date = now.atZone(siteZone).toLocalDate().toString(),
            groups = emptyList(),
            status = ForecastStatus.UNAVAILABLE,
            stale = true,
            hardExpired = true,
            mode = WidgetPresentationMode.UNAVAILABLE,
            showBedtime = false,
            message = "refresh needed",
            footer = "unavailable · ${unit.symbol}",
            sunset = null,
            generatedAt = now,
            unit = unit
        )
    }

    // preserve the test-visible effective field boundary
    internal fun effective(field: ForecastField, now: Instant, hardExpired: Boolean): EffectiveForecastField {
        return ForecastProjector.effective(field, now, hardExpired)
    }

    // map validated phone attempt metadata to neutral evidence
    private fun WidgetAttempt?.toRefreshEvidence(): RefreshEvidence {
        return when {
            this == null -> RefreshEvidence.None
            outcome == WidgetAttemptOutcome.SUCCESS -> RefreshEvidence.BoundSuccess(attemptedAt)
            else -> RefreshEvidence.Failure(attemptedAt, outcome.name.lowercase(Locale.US))
        }
    }

    // map one pure interval to phone host presentation
    private fun ForecastIntervalProjection.toWidgetGroup(
        members: List<ForecastHour>,
        isNow: Boolean
    ): WidgetGroup {
        val hourLabel = groupLabel(members, isNow)
        return WidgetGroup(
            start = start,
            end = end,
            hourCount = hourCount,
            isNow = isNow,
            status = status,
            minimumTemperature = minimumTemperature,
            maximumTemperature = maximumTemperature,
            temperatureLabel = temperatureLabel,
            condition = rainCondition,
            hourLabel = hourLabel,
            landscapeLabel = "$hourLabel ${temperatureLabel.removeSuffix("°")}",
            accessibleHours = if (isNow) "Now, $accessibleHours" else accessibleHours,
            weatherCondition = weatherCondition,
            highWind = highWind,
            temperatureTone = temperatureTone,
            isNight = isNight
        )
    }

    // map the pure overnight summary to its phone host label
    private fun ForecastIntervalProjection.toOvernightWidgetGroup(): WidgetGroup {
        return WidgetGroup(
            start = start,
            end = end,
            hourCount = hourCount,
            isNow = false,
            status = status,
            minimumTemperature = minimumTemperature,
            maximumTemperature = maximumTemperature,
            temperatureLabel = temperatureLabel,
            condition = rainCondition,
            hourLabel = "Overnight",
            landscapeLabel = "Overnight ${temperatureLabel.removeSuffix("°")}",
            accessibleHours = accessibleHours,
            weatherCondition = weatherCondition,
            highWind = highWind,
            temperatureTone = temperatureTone,
            isNight = true
        )
    }

    // aggregate already-projected host statuses without hidden intervals
    private fun summarizeStatuses(
        statuses: List<ForecastStatus>,
        snapshotStatus: ForecastStatus,
        hardExpired: Boolean
    ): ForecastStatus {
        // hard expiry always removes the visible forecast
        if (hardExpired) return ForecastStatus.UNAVAILABLE
        // retain snapshot status before any host interval is visible
        if (statuses.isEmpty()) return snapshotStatus
        val unique = statuses.toSet()
        return if (unique.size == 1) unique.single() else ForecastStatus.MIXED
    }

    // show only the starting clock hour
    private fun groupLabel(members: List<ForecastHour>, isNow: Boolean): String {
        // identify the current interval explicitly
        if (isNow) return "Now"
        val local = members.first().start.atZone(siteZone)
        return local.format(DateTimeFormatter.ofPattern("ha", Locale.US)).lowercase(Locale.US)
    }

    // combine compact sunset freshness provenance and unit
    private fun footer(
        snapshot: WidgetForecastSnapshot,
        now: Instant,
        sunset: Instant?,
        status: ForecastStatus,
        stale: Boolean,
        unit: TemperatureUnit
    ): String {
        val sunsetText = sunset?.atZone(siteZone)?.format(timeFormatter)
        val ageMinutes = maxOf(0, Duration.between(snapshot.receivedAt, now).toMinutes())
        val freshness = if (stale) "stale" else "${ageMinutes}m"
        val provenance = when (status) {
            ForecastStatus.ADJUSTED -> "adj"
            ForecastStatus.MIXED -> "mix"
            ForecastStatus.RAW -> "raw"
            ForecastStatus.UNAVAILABLE -> "n/a"
        }
        return listOfNotNull(sunsetText, provenance, freshness, unit.symbol).joinToString(" · ")
    }
}

// expose the lowercase public status spelling
internal fun ForecastStatus.wireName(): String = name.lowercase(Locale.US)
