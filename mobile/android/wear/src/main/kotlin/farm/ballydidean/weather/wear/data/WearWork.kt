package farm.ballydidean.weather.wear.data

import android.content.Context
import androidx.wear.tiles.TileService
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequest
import androidx.work.PeriodicWorkRequest
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import farm.ballydidean.weather.wear.BuildConfig
import farm.ballydidean.weather.widget.ForecastField
import farm.ballydidean.weather.widget.ForecastProjector
import farm.ballydidean.weather.widget.RefreshEvidence
import farm.ballydidean.weather.widget.WidgetForecastSnapshot
import java.time.Duration
import java.time.Instant
import java.util.concurrent.TimeUnit
import java.util.concurrent.locks.ReentrantLock

// keep ordinary debug and automation builds offline
internal fun wearLiveRefreshEnabled(debug: Boolean, debugOptIn: Boolean): Boolean {
    return !debug || debugOptIn
}

class WearRefreshWorker(
    appContext: Context,
    parameters: WorkerParameters
) : Worker(appContext, parameters) {
    // fetch once without relying on a paired phone
    override fun doWork(): Result {
        val requireActiveTile = inputData.getBoolean(REQUIRE_ACTIVE_TILE, false)
        // stop a tile-owned invocation after removal
        if (requireActiveTile && !WearPreferences.tileActive(applicationContext)) {
            WearWorkScheduler.cancelTileWork(applicationContext)
            return Result.success()
        }
        // retain deterministic debug fixtures unless live refresh was opted in
        if (!wearLiveRefreshEnabled(BuildConfig.DEBUG, BuildConfig.DEBUG_LIVE_WIDGET_REFRESH)) {
            repaintActiveTile()
            return Result.success()
        }
        // coalesce all immediate and periodic network lanes in process
        if (!WearRefreshCoordinator.tryAcquire()) {
            return Result.success()
        }
        try {
            val repository = WearRepository(applicationContext)
            val now = Instant.now()
            val state = repository.readState()
            // suppress adjacent periodic and foreground requests
            if (!WearRefreshCoordinator.shouldFetch(
                    state.evidence,
                    state.snapshot,
                    now,
                    workRetry = runAttemptCount > 0
                )) {
                repaintActiveTile()
                return Result.success()
            }
            val refreshed = repository.refresh()
            repaintActiveTile()
            // map sanitized network outcomes to workmanager policy
            return when (refreshed.completion) {
                WearRefreshCompletion.SUCCESS -> Result.success()
                WearRefreshCompletion.RETRY -> Result.retry()
                WearRefreshCompletion.FAILURE -> Result.failure()
            }
        } finally {
            WearRefreshCoordinator.release()
        }
    }

    // update and reschedule only while the tile still exists
    private fun repaintActiveTile() {
        // recheck persisted ownership after a potentially slow fetch
        if (WearPreferences.tileActive(applicationContext)) {
            WearTileUpdates.request(applicationContext)
            val state = WearRepository(applicationContext).readState()
            WearWorkScheduler.scheduleBoundary(applicationContext, state.snapshot, Instant.now())
        }
    }

    companion object {
        internal const val REQUIRE_ACTIVE_TILE = "require-active-tile"
    }
}

internal object WearRefreshCoordinator {
    private val lock = ReentrantLock()

    // acquire the process network lane without queueing
    fun tryAcquire(): Boolean = lock.tryLock()

    // release the process network lane after one fetch
    fun release() {
        lock.unlock()
    }

    // prevent back-to-back refresh attempts within one minute
    fun shouldFetch(
        evidence: RefreshEvidence,
        snapshot: WidgetForecastSnapshot?,
        now: Instant,
        workRetry: Boolean = false
    ): Boolean {
        // honor workmanager's exponential retry independently of request debounce
        if (workRetry) {
            return true
        }
        // normalize the most recent attempt clock
        val attemptedAt = when (evidence) {
            RefreshEvidence.None -> return true
            is RefreshEvidence.BoundSuccess -> evidence.attemptedAt
            is RefreshEvidence.Failure -> evidence.attemptedAt
        }
        val expiry = snapshot?.let { cached ->
            // expire at the earlier calendar or acquisition horizon
            minOf(
                cached.calendar.overnightEnd ?: cached.calendar.dayEnd,
                cached.receivedAt.plus(Duration.ofHours(24))
            )
        }
        // permit one new attempt when existing evidence predates hard expiry
        if (expiry != null && now >= expiry && attemptedAt < expiry) {
            return true
        }
        val age = Duration.between(attemptedAt, now)
        return age.isNegative || age >= Duration.ofMinutes(1)
    }
}

class WearBoundaryWorker(
    appContext: Context,
    parameters: WorkerParameters
) : Worker(appContext, parameters) {
    // repaint cached semantics without performing network work
    override fun doWork(): Result {
        // cancel after tile removal without deleting last-good weather
        if (!WearPreferences.tileActive(applicationContext)) {
            WearWorkScheduler.cancelTileWork(applicationContext)
            return Result.success()
        }
        val now = Instant.now()
        WearTileUpdates.request(applicationContext)
        val state = WearRepository(applicationContext).readState()
        WearWorkScheduler.scheduleBoundary(
            applicationContext,
            state.snapshot,
            now,
            fromBoundaryWorker = true
        )
        return Result.success()
    }
}

object WearBoundaryPlanner {
    // choose the earliest future visible semantic boundary
    fun earliest(
        snapshot: WidgetForecastSnapshot,
        now: Instant,
        forecastScreen: Boolean = false
    ): Instant? {
        val candidates = mutableListOf<Instant>()
        candidates += snapshot.calendar.cutoff
        val horizon = snapshot.calendar.overnightEnd ?: snapshot.calendar.dayEnd
        candidates += horizon
        candidates += snapshot.receivedAt.plus(Duration.ofMinutes(90)).plusMillis(1)
        candidates += snapshot.receivedAt.plus(Duration.ofHours(24))
        val hardExpired = ForecastProjector.isHardExpired(snapshot, now)
        val members = if (forecastScreen) {
            forecastMembers(snapshot, now, horizon, hardExpired)
        } else {
            tileMembers(snapshot, now, horizon, hardExpired)
        }
        // include only fields represented by the selected watch surface
        for (hour in members) {
            // daytime current-hour presentation changes at its end
            if (now < snapshot.calendar.cutoff && hour.end <= snapshot.calendar.cutoff) {
                candidates += hour.end
            }
            val fields = listOfNotNull(
                hour.temperatureC,
                hour.rainMmPerHour,
                hour.cloudCoverPercent,
                hour.windSpeedMps
            )
            // include freshness boundaries for every rendered source
            for (field in fields) {
                addFieldBoundaries(candidates, field, now, hardExpired)
            }
        }
        return candidates.filter { candidate ->
            // retain only boundaries still in the future
            candidate > now
        }.minOrNull()
    }

    // select every interval represented by the foreground forecast screen
    private fun forecastMembers(
        snapshot: WidgetForecastSnapshot,
        now: Instant,
        horizon: Instant,
        hardExpired: Boolean
    ): List<farm.ballydidean.weather.widget.ForecastHour> {
        // expired weather has no visible numeric field boundaries
        if (hardExpired) {
            return emptyList()
        }
        val overnight = if (snapshot.calendar.overnightEnd == null) {
            emptyList()
        } else {
            snapshot.hours.filter { hour ->
                // include only complete version-three aggregate night members
                hour.start >= snapshot.calendar.cutoff && hour.end <= horizon
            }
        }
        // after cutoff the foreground screen is overnight-only
        if (now >= snapshot.calendar.cutoff) {
            return overnight
        }
        val first = if (now < snapshot.calendar.dayStart) {
            0
        } else {
            snapshot.hours.indexOfFirst { hour ->
                // find the first visible current interval
                now >= hour.start && now < hour.end
            }
        }
        val daytime = if (first < 0) {
            emptyList()
        } else {
            snapshot.hours.drop(first).takeWhile { hour ->
                // retain ordered daytime rows before cutoff
                hour.start < snapshot.calendar.cutoff
            }
        }
        return daytime + overnight
    }

    // select only intervals represented by the current tile state
    private fun tileMembers(
        snapshot: WidgetForecastSnapshot,
        now: Instant,
        horizon: Instant,
        hardExpired: Boolean
    ): List<farm.ballydidean.weather.widget.ForecastHour> {
        // expired weather has no visible numeric field boundaries
        if (hardExpired) {
            return emptyList()
        }
        // nighttime uses one aggregate over the complete overnight window
        if (now >= snapshot.calendar.cutoff && now < horizon) {
            // legacy snapshots expose an unavailable night rather than hourly fields
            if (snapshot.calendar.overnightEnd == null) {
                return emptyList()
            }
            return snapshot.hours.filter { hour ->
                // include only members of the aggregate night
                hour.start >= snapshot.calendar.cutoff && hour.end <= horizon
            }
        }
        // daytime uses only the containing current interval
        val current = if (now < snapshot.calendar.dayStart) {
            snapshot.hours.firstOrNull()
        } else {
            snapshot.hours.firstOrNull { hour ->
                // find the one interval containing the actual clock
                now >= hour.start && now < hour.end
            }
        }
        return listOfNotNull(current?.takeIf { it.start < snapshot.calendar.cutoff })
    }

    // append the active correction and effective source-age boundaries
    private fun addFieldBoundaries(
        candidates: MutableList<Instant>,
        field: ForecastField,
        now: Instant,
        hardExpired: Boolean
    ) {
        val deadline = field.selectedUntil
        // demote an active adjustment exactly at its selected deadline
        if (field.mode == farm.ballydidean.weather.widget.ForecastMode.ADJUSTED &&
            deadline != null && now < deadline) {
            candidates += deadline
        }
        val source = ForecastProjector.effective(field, now, hardExpired).source
        // mark only the currently displayed provenance stale after twelve hours
        if (source != null) {
            candidates += source.receivedAt.plus(Duration.ofHours(12)).plusMillis(1)
            source.runAt?.plus(Duration.ofHours(12))?.plusMillis(1)?.let(candidates::add)
        }
    }
}

object WearWorkScheduler {
    internal const val IMMEDIATE_WORK = "weather-wear-immediate-v1"
    internal const val PERIODIC_WORK = "weather-wear-periodic-v1"
    internal const val BOUNDARY_WORK = "weather-wear-boundary-v1"
    private val lifecycleLock = Any()

    // activate refresh ownership after the tile is added
    fun tileAdded(context: Context) = synchronized(lifecycleLock) {
        WearPreferences.setTileLifecycle(context, WearPreferences.TileLifecycle.ACTIVE)
        ensureTileWork(context)
    }

    // initialize ownership only from the pre-lifecycle unknown state
    fun firstRequest(context: Context) = synchronized(lifecycleLock) {
        // leave existing ownership and explicit removal tombstones unchanged
        if (WearPreferences.tileLifecycle(context) != WearPreferences.TileLifecycle.UNKNOWN) {
            return@synchronized
        }
        WearPreferences.setTileLifecycle(context, WearPreferences.TileLifecycle.ACTIVE)
        ensureTileWork(context)
    }

    // request a foreground refresh without creating periodic work
    fun activityOpened(context: Context) = synchronized(lifecycleLock) {
        val replaceInactiveTileRequest = !WearPreferences.tileActive(context)
        enqueueImmediate(context, requireActiveTile = false, replace = replaceInactiveTileRequest)
    }

    // cancel tile-owned work before returning from removal
    fun tileRemoved(context: Context) = synchronized(lifecycleLock) {
        WearPreferences.setTileLifecycle(context, WearPreferences.TileLifecycle.REMOVED)
        cancelTileWork(context)
    }

    // maintain one connected periodic lane for an active tile
    internal fun ensureTileWork(context: Context) {
        // fail closed if removal won the lifecycle race
        if (!WearPreferences.tileActive(context)) {
            cancelTileWork(context)
            return
        }
        enqueueImmediate(context, requireActiveTile = true, replace = false)
        val network = Constraints.Builder()
            .setRequiredNetworkType(NetworkType.CONNECTED)
            .build()
        val periodic = PeriodicWorkRequest.Builder(WearRefreshWorker::class.java, 30, TimeUnit.MINUTES)
            .setInputData(workDataOf(WearRefreshWorker.REQUIRE_ACTIVE_TILE to true))
            .setConstraints(network)
            .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 10, TimeUnit.SECONDS)
            .build()
        WorkManager.getInstance(context).enqueueUniquePeriodicWork(
            PERIODIC_WORK,
            ExistingPeriodicWorkPolicy.UPDATE,
            periodic
        )
        val state = WearRepository(context).readState()
        scheduleBoundary(context, state.snapshot, Instant.now())
    }

    // enqueue one constrained immediate refresh
    private fun enqueueImmediate(context: Context, requireActiveTile: Boolean, replace: Boolean) {
        val network = Constraints.Builder()
            .setRequiredNetworkType(NetworkType.CONNECTED)
            .build()
        val work = OneTimeWorkRequest.Builder(WearRefreshWorker::class.java)
            .setInputData(workDataOf(WearRefreshWorker.REQUIRE_ACTIVE_TILE to requireActiveTile))
            .setConstraints(network)
            .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 10, TimeUnit.SECONDS)
            .build()
        // replace an obsolete tile-owned immediate request only for activity use
        val policy = if (replace) ExistingWorkPolicy.REPLACE else ExistingWorkPolicy.KEEP
        WorkManager.getInstance(context).enqueueUniqueWork(IMMEDIATE_WORK, policy, work)
    }

    // schedule one cache-only repaint for the next semantic transition
    fun scheduleBoundary(
        context: Context,
        snapshot: WidgetForecastSnapshot?,
        now: Instant,
        fromBoundaryWorker: Boolean = false
    ) = synchronized(lifecycleLock) {
        val manager = WorkManager.getInstance(context)
        // cancel when no tile or future boundary remains
        if (!WearPreferences.tileActive(context)) {
            manager.cancelUniqueWork(BOUNDARY_WORK)
            return@synchronized
        }
        val boundary = snapshot?.let { WearBoundaryPlanner.earliest(it, now) }
        // cancel an obsolete boundary request
        if (boundary == null) {
            manager.cancelUniqueWork(BOUNDARY_WORK)
            return@synchronized
        }
        val delayMillis = maxOf(1, Duration.between(now, boundary).toMillis())
        val work = OneTimeWorkRequest.Builder(WearBoundaryWorker::class.java)
            .setInitialDelay(delayMillis, TimeUnit.MILLISECONDS)
            .build()
        // append from inside the running worker instead of self-cancelling it
        val policy = if (fromBoundaryWorker) ExistingWorkPolicy.APPEND_OR_REPLACE else ExistingWorkPolicy.REPLACE
        manager.enqueueUniqueWork(BOUNDARY_WORK, policy, work)
    }

    // cancel periodic and boundary ownership after tile removal
    fun cancelTileWork(context: Context) = synchronized(lifecycleLock) {
        val manager = WorkManager.getInstance(context)
        manager.cancelUniqueWork(PERIODIC_WORK)
        manager.cancelUniqueWork(BOUNDARY_WORK)
    }
}

object WearTileUpdates {
    private const val TILE_SERVICE = "farm.ballydidean.weather.wear.WeatherTileService"

    // request a render only for an active tile
    fun request(context: Context) {
        // avoid updates after a concurrent removal
        if (!WearPreferences.tileActive(context)) {
            return
        }
        val tileClass = Class.forName(TILE_SERVICE).asSubclass(TileService::class.java)
        TileService.getUpdater(context).requestUpdate(tileClass)
    }
}
