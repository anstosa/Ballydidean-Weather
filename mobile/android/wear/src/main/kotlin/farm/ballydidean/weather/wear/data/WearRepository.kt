package farm.ballydidean.weather.wear.data

import android.content.Context
import farm.ballydidean.weather.widget.TemperatureUnit
import java.time.Instant

enum class WearRefreshCompletion {
    SUCCESS,
    RETRY,
    FAILURE
}

data class WearRefreshResult(
    val completion: WearRefreshCompletion,
    val attempt: WearAttempt
)

class WearRepository internal constructor(
    private val storage: WearStorage,
    private val client: WearForecastClient
) {
    // bind production adapters to watch-private application storage
    constructor(context: Context) : this(WearStorage(context), WearForecastClient())

    // return validated last-good weather and exact bound evidence
    fun readState(): WearCachedState = storage.readState()

    // fetch once while retaining last-good bytes on every failure
    fun refresh(completedAt: Instant? = null): WearRefreshResult {
        val fetch = client.fetch()
        val finishedAt = completedAt ?: Instant.now()
        var identity: String? = null
        var writeFailed = false
        var snapshotRejected = false
        // persist only validated success bytes
        if (fetch is WearFetchResult.Success) {
            try {
                identity = storage.writeSnapshot(fetch.bytes)
                snapshotRejected = identity == null
            } catch (_: Exception) {
                writeFailed = true
            }
        }
        // preserve a small sanitized result taxonomy
        val outcome = when {
            writeFailed || snapshotRejected -> WearAttemptOutcome.INVALID
            fetch is WearFetchResult.Success -> WearAttemptOutcome.SUCCESS
            fetch is WearFetchResult.Failure -> fetch.outcome
            else -> WearAttemptOutcome.INVALID
        }
        val attempt = WearAttempt(
            finishedAt,
            outcome,
            identity.takeIf { outcome == WearAttemptOutcome.SUCCESS }
        )
        try {
            // reject callbacks older than already persisted refresh evidence
            if (!storage.writeAttempt(attempt)) {
                writeFailed = true
            }
        } catch (_: Exception) {
            writeFailed = true
        }
        // render conservatively after any metadata failure
        val visibleAttempt = if (writeFailed) {
            WearAttempt(finishedAt, WearAttemptOutcome.INVALID)
        } else {
            attempt
        }
        // map persistence and transport results to work policy
        val completion = when {
            writeFailed || snapshotRejected -> WearRefreshCompletion.FAILURE
            fetch is WearFetchResult.Failure && fetch.retry -> WearRefreshCompletion.RETRY
            fetch is WearFetchResult.Failure -> WearRefreshCompletion.FAILURE
            else -> WearRefreshCompletion.SUCCESS
        }
        return WearRefreshResult(completion, visibleAttempt)
    }
}

object WearPreferences {
    private const val FILE_NAME = "weather-wear-preferences"
    private const val UNIT_KEY = "temperature-unit"
    private const val TILE_LIFECYCLE_KEY = "tile-lifecycle"

    internal enum class TileLifecycle {
        UNKNOWN,
        ACTIVE,
        REMOVED
    }

    // load the watch-local unit with the phone default
    fun unit(context: Context): TemperatureUnit {
        val value = context.getSharedPreferences(FILE_NAME, Context.MODE_PRIVATE)
            .getString(UNIT_KEY, null)
        // default to the phone widget's fahrenheit behavior
        return if (value == TemperatureUnit.CELSIUS.name) TemperatureUnit.CELSIUS else TemperatureUnit.FAHRENHEIT
    }

    // persist a local unit and repaint the tile
    fun setUnit(context: Context, unit: TemperatureUnit) {
        context.getSharedPreferences(FILE_NAME, Context.MODE_PRIVATE)
            .edit()
            .putString(UNIT_KEY, unit.name)
            .apply()
        WearTileUpdates.request(context)
    }

    // report whether the user currently has the tile added
    fun tileActive(context: Context): Boolean {
        return tileLifecycle(context) == TileLifecycle.ACTIVE
    }

    // load persisted lifecycle including the removal tombstone
    internal fun tileLifecycle(context: Context): TileLifecycle {
        val stored = context.getSharedPreferences(FILE_NAME, Context.MODE_PRIVATE)
            .getString(TILE_LIFECYCLE_KEY, null)
        return TileLifecycle.entries.firstOrNull { lifecycle ->
            // accept only one known lifecycle name
            lifecycle.name == stored
        } ?: TileLifecycle.UNKNOWN
    }

    // persist tile lifecycle before changing scheduled work
    internal fun setTileLifecycle(context: Context, lifecycle: TileLifecycle) {
        context.getSharedPreferences(FILE_NAME, Context.MODE_PRIVATE)
            .edit()
            .putString(TILE_LIFECYCLE_KEY, lifecycle.name)
            .commit()
    }
}
