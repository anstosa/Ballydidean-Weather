package farm.ballydidean.weather.wear.data

import android.content.Context
import android.content.ContextWrapper
import farm.ballydidean.weather.widget.RefreshEvidence
import farm.ballydidean.weather.widget.WidgetForecastDecoder
import farm.ballydidean.weather.widget.WidgetForecastSnapshot
import java.io.File
import java.nio.file.Files
import java.time.Instant
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33])
class WearRepositoryTest {
    private lateinit var filesDir: File
    private lateinit var context: Context

    @Before
    // isolate repository persistence on a real test-owned filesystem path
    fun createStorageContext() {
        filesDir = Files.createTempDirectory("wear-repository-test-").toFile()
        context = FixedFilesContext(RuntimeEnvironment.getApplication(), filesDir)
    }

    @After
    // remove all bounded repository files created by one test
    fun removeStorageContext() {
        filesDir.deleteRecursively()
    }

    @Test
    // bind a validated success to the exact bytes persisted by storage
    fun validatedSuccessBindsExactStoredIdentityAndEvidence() {
        val bytes = fixture()
        val snapshot = WidgetForecastDecoder.decode(bytes)
        val identity = WearStorage.snapshotIdentity(bytes)
        val completedAt = Instant.parse("2026-09-12T07:01:00Z")
        val storage = WearStorage(context)
        val repository = repository(storage, WearFetchResult.Success(bytes))
        val attempt = WearAttempt(completedAt, WearAttemptOutcome.SUCCESS, identity)

        assertEquals(WearRefreshResult(WearRefreshCompletion.SUCCESS, attempt), repository.refresh(completedAt))
        assertEquals(identity, storage.readStoredSnapshot()?.identity)
        assertEquals(snapshot, storage.readStoredSnapshot()?.snapshot)
        assertEquals(attempt, storage.readAttempt())
        assertEquals(
            WearCachedState(snapshot, RefreshEvidence.BoundSuccess(completedAt)),
            repository.readState()
        )
    }

    @Test
    // accept byte-identical weather again and bind the newer attempt
    fun sameSnapshotRefreshSucceedsWithTheStoredIdentity() {
        val bytes = fixture()
        val snapshot = WidgetForecastDecoder.decode(bytes)
        val identity = WearStorage.snapshotIdentity(bytes)
        val firstAt = Instant.parse("2026-09-12T07:01:00Z")
        val secondAt = firstAt.plusSeconds(60)
        val storage = WearStorage(context)
        val repository = repository(storage, WearFetchResult.Success(bytes))

        assertEquals(WearRefreshCompletion.SUCCESS, repository.refresh(firstAt).completion)
        val secondAttempt = WearAttempt(secondAt, WearAttemptOutcome.SUCCESS, identity)
        assertEquals(WearRefreshResult(WearRefreshCompletion.SUCCESS, secondAttempt), repository.refresh(secondAt))
        assertEquals(identity, storage.readStoredSnapshot()?.identity)
        assertEquals(secondAttempt, storage.readAttempt())
        assertEquals(
            WearCachedState(snapshot, RefreshEvidence.BoundSuccess(secondAt)),
            repository.readState()
        )
    }

    @Test
    // retry a transient fetch failure without replacing last-good weather
    fun retryableFetchFailurePreservesLastGoodSnapshot() {
        val storage = WearStorage(context)
        val lastGood = seedLastGood(storage)
        val completedAt = lastGood.attemptedAt.plusSeconds(60)
        val repository = repository(
            storage,
            WearFetchResult.Failure(WearAttemptOutcome.TIMEOUT, retry = true)
        )
        val failedAttempt = WearAttempt(completedAt, WearAttemptOutcome.TIMEOUT)

        assertEquals(WearRefreshResult(WearRefreshCompletion.RETRY, failedAttempt), repository.refresh(completedAt))
        assertEquals(lastGood.identity, storage.readStoredSnapshot()?.identity)
        assertEquals(lastGood.snapshot, storage.readStoredSnapshot()?.snapshot)
        assertEquals(failedAttempt, storage.readAttempt())
        assertEquals(
            WearCachedState(lastGood.snapshot, RefreshEvidence.Failure(completedAt, "timeout")),
            repository.readState()
        )
    }

    @Test
    // fail a terminal fetch without replacing last-good weather
    fun terminalFetchFailurePreservesLastGoodSnapshot() {
        val storage = WearStorage(context)
        val lastGood = seedLastGood(storage)
        val completedAt = lastGood.attemptedAt.plusSeconds(60)
        val repository = repository(
            storage,
            WearFetchResult.Failure(WearAttemptOutcome.HTTP, retry = false)
        )
        val failedAttempt = WearAttempt(completedAt, WearAttemptOutcome.HTTP)

        assertEquals(WearRefreshResult(WearRefreshCompletion.FAILURE, failedAttempt), repository.refresh(completedAt))
        assertEquals(lastGood.identity, storage.readStoredSnapshot()?.identity)
        assertEquals(lastGood.snapshot, storage.readStoredSnapshot()?.snapshot)
        assertEquals(failedAttempt, storage.readAttempt())
        assertEquals(
            WearCachedState(lastGood.snapshot, RefreshEvidence.Failure(completedAt, "http")),
            repository.readState()
        )
    }

    @Test
    // classify invalid success bytes conservatively and retain last-good weather
    fun invalidSuccessBytesFailWithoutReplacingLastGoodSnapshot() {
        val storage = WearStorage(context)
        val lastGood = seedLastGood(storage)
        val completedAt = lastGood.attemptedAt.plusSeconds(60)
        val repository = repository(storage, WearFetchResult.Success("{}".toByteArray()))

        assertRejectedRefreshPreservesLastGood(repository, storage, lastGood, completedAt)
    }

    @Test
    // reject a valid older snapshot and retain last-good weather
    fun staleSuccessBytesFailWithoutReplacingLastGoodSnapshot() {
        val storage = WearStorage(context)
        val lastGood = seedLastGood(storage)
        val staleBytes = fixture().toString(Charsets.UTF_8)
            .replaceFirst(
                "\"receivedAt\": \"2026-09-12T07:00:01.000Z\"",
                "\"receivedAt\": \"2026-09-12T07:00:00.000Z\""
            )
            .toByteArray()
        val staleSnapshot = WidgetForecastDecoder.decode(staleBytes)
        val completedAt = lastGood.attemptedAt.plusSeconds(60)
        val repository = repository(storage, WearFetchResult.Success(staleBytes))

        assertTrue(staleSnapshot.receivedAt < lastGood.snapshot.receivedAt)
        assertRejectedRefreshPreservesLastGood(repository, storage, lastGood, completedAt)
    }

    @Test
    // reject conflicting bytes with the same receipt and retain last-good weather
    fun equalReceiptConflictFailsWithoutReplacingLastGoodSnapshot() {
        val storage = WearStorage(context)
        val lastGood = seedLastGood(storage)
        val conflictingBytes = fixture() + '\n'.code.toByte()
        val conflictingSnapshot = WidgetForecastDecoder.decode(conflictingBytes)
        val completedAt = lastGood.attemptedAt.plusSeconds(60)
        val repository = repository(storage, WearFetchResult.Success(conflictingBytes))

        assertEquals(lastGood.snapshot.receivedAt, conflictingSnapshot.receivedAt)
        assertFalse(lastGood.identity == WearStorage.snapshotIdentity(conflictingBytes))
        assertRejectedRefreshPreservesLastGood(repository, storage, lastGood, completedAt)
    }

    @Test
    // surface rejected older attempt metadata as failure and invalid evidence
    fun olderAttemptMetadataReturnsFailureAndInvalidAttempt() {
        val bytes = fixture()
        val snapshot = WidgetForecastDecoder.decode(bytes)
        val identity = WearStorage.snapshotIdentity(bytes)
        val storage = WearStorage(context)
        val persistedAttempt = WearAttempt(
            Instant.parse("2026-09-12T07:03:00Z"),
            WearAttemptOutcome.NETWORK
        )
        val completedAt = persistedAttempt.attemptedAt.minusSeconds(60)
        assertTrue(storage.writeAttempt(persistedAttempt))
        val repository = repository(storage, WearFetchResult.Success(bytes))

        assertEquals(
            WearRefreshResult(
                WearRefreshCompletion.FAILURE,
                WearAttempt(completedAt, WearAttemptOutcome.INVALID)
            ),
            repository.refresh(completedAt)
        )
        assertEquals(identity, storage.readStoredSnapshot()?.identity)
        assertEquals(persistedAttempt, storage.readAttempt())
        assertEquals(
            WearCachedState(
                snapshot,
                RefreshEvidence.Failure(persistedAttempt.attemptedAt, "network")
            ),
            repository.readState()
        )
    }

    @Test
    // report failure when atomic persistence cannot open a child path
    fun persistenceStartFailureReturnsFailureAndInvalidAttempt() {
        val blockedFilesDir = File(filesDir, "files-as-file")
        blockedFilesDir.writeText("blocked")
        val blockedContext = FixedFilesContext(RuntimeEnvironment.getApplication(), blockedFilesDir)
        val storage = WearStorage(blockedContext)
        val completedAt = Instant.parse("2026-09-12T07:01:00Z")
        val repository = repository(storage, WearFetchResult.Success(fixture()))

        assertTrue(blockedFilesDir.isFile)
        assertEquals(
            WearRefreshResult(
                WearRefreshCompletion.FAILURE,
                WearAttempt(completedAt, WearAttemptOutcome.INVALID)
            ),
            repository.refresh(completedAt)
        )
        assertNull(storage.readStoredSnapshot())
        assertNull(storage.readAttempt())
        assertEquals(WearCachedState(null, RefreshEvidence.None), repository.readState())
    }

    @Test
    // require attempt persistence before reporting an accepted snapshot as success
    fun attemptPersistenceStartFailureReturnsFailureAndInvalidAttempt() {
        val bytes = fixture()
        val storage = WearStorage(context)
        val lastGood = seedLastGood(storage)
        val blockedNewAttempt = File(filesDir, "weather-wear-attempt-v1.json.new")
        assertTrue(blockedNewAttempt.mkdir())
        File(blockedNewAttempt, "keep").writeText("blocked")
        val completedAt = lastGood.attemptedAt.plusSeconds(60)
        val repository = repository(storage, WearFetchResult.Success(bytes))

        assertEquals(
            WearRefreshResult(
                WearRefreshCompletion.FAILURE,
                WearAttempt(completedAt, WearAttemptOutcome.INVALID)
            ),
            repository.refresh(completedAt)
        )
        assertEquals(lastGood.identity, storage.readStoredSnapshot()?.identity)
        assertEquals(
            WearAttempt(lastGood.attemptedAt, WearAttemptOutcome.SUCCESS, lastGood.identity),
            storage.readAttempt()
        )
        assertEquals(
            WearCachedState(lastGood.snapshot, RefreshEvidence.BoundSuccess(lastGood.attemptedAt)),
            repository.readState()
        )
    }

    // create a repository whose only nondeterministic boundary is fixed
    private fun repository(storage: WearStorage, fetch: WearFetchResult): WearRepository {
        return WearRepository(
            storage,
            WearForecastClient(blockingFetch = { fetch })
        )
    }

    // persist one exact success for later retention assertions
    private fun seedLastGood(storage: WearStorage): LastGood {
        val bytes = fixture()
        val snapshot = WidgetForecastDecoder.decode(bytes)
        val identity = checkNotNull(storage.writeSnapshot(bytes))
        val attemptedAt = Instant.parse("2026-09-12T07:01:00Z")
        assertTrue(
            storage.writeAttempt(
                WearAttempt(attemptedAt, WearAttemptOutcome.SUCCESS, identity)
            )
        )
        return LastGood(snapshot, identity, attemptedAt)
    }

    // assert one rejected response cannot claim success or replace cached weather
    private fun assertRejectedRefreshPreservesLastGood(
        repository: WearRepository,
        storage: WearStorage,
        lastGood: LastGood,
        completedAt: Instant
    ) {
        val invalidAttempt = WearAttempt(completedAt, WearAttemptOutcome.INVALID)
        assertEquals(
            WearRefreshResult(WearRefreshCompletion.FAILURE, invalidAttempt),
            repository.refresh(completedAt)
        )
        assertEquals(lastGood.identity, storage.readStoredSnapshot()?.identity)
        assertEquals(lastGood.snapshot, storage.readStoredSnapshot()?.snapshot)
        assertEquals(invalidAttempt, storage.readAttempt())
        assertEquals(
            WearCachedState(lastGood.snapshot, RefreshEvidence.Failure(completedAt, "invalid")),
            repository.readState()
        )
    }

    // load one canonical shared forecast fixture
    private fun fixture(): ByteArray {
        return checkNotNull(
            javaClass.classLoader?.getResourceAsStream("fixtures/adjusted-standard/snapshot.json")
        ) { "missing canonical forecast fixture" }.use { stream -> stream.readBytes() }
    }

    // retain the exact state seeded before a refresh
    private data class LastGood(
        val snapshot: WidgetForecastSnapshot,
        val identity: String,
        val attemptedAt: Instant
    )

    // expose one controlled real filesystem path through robolectric context APIs
    private class FixedFilesContext(base: Context, private val fixedFilesDir: File) : ContextWrapper(base) {
        // return the controlled directory or deliberate non-directory fault target
        override fun getFilesDir(): File = fixedFilesDir
    }
}
