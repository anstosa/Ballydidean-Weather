package farm.ballydidean.weather.wear.data

import android.content.Context
import android.util.AtomicFile
import farm.ballydidean.weather.widget.WidgetForecastDecoder
import farm.ballydidean.weather.widget.WidgetForecastSnapshot
import farm.ballydidean.weather.widget.RefreshEvidence
import java.io.ByteArrayOutputStream
import java.io.File
import java.security.MessageDigest
import java.time.Instant

enum class WearAttemptOutcome {
    SUCCESS,
    TIMEOUT,
    NETWORK,
    HTTP,
    INVALID,
    TOO_LARGE
}

data class WearAttempt(
    val attemptedAt: Instant,
    val outcome: WearAttemptOutcome,
    val snapshotIdentity: String? = null
)

data class WearCachedState(
    val snapshot: WidgetForecastSnapshot?,
    val evidence: RefreshEvidence
)

internal data class StoredWearSnapshot(
    val snapshot: WidgetForecastSnapshot,
    val identity: String
)

internal enum class SnapshotWriteDecision {
    ACCEPT,
    SAME,
    REJECT
}

internal object WearSnapshotOrdering {
    // preserve a newer acquisition and reject conflicting equal receipts
    fun decide(
        existingReceivedAt: Instant?,
        existingIdentity: String?,
        incomingReceivedAt: Instant,
        incomingIdentity: String
    ): SnapshotWriteDecision {
        // accept when no valid snapshot exists
        if (existingReceivedAt == null || existingIdentity == null) {
            return SnapshotWriteDecision.ACCEPT
        }
        // reject an older asynchronous response
        if (incomingReceivedAt < existingReceivedAt) {
            return SnapshotWriteDecision.REJECT
        }
        // accept only identical bytes at the same receipt
        if (incomingReceivedAt == existingReceivedAt) {
            return if (incomingIdentity == existingIdentity) SnapshotWriteDecision.SAME else SnapshotWriteDecision.REJECT
        }
        return SnapshotWriteDecision.ACCEPT
    }
}

internal object WearAttemptBinding {
    // expose success only when it binds to the exact cached bytes
    fun bind(snapshotIdentity: String?, attempt: WearAttempt?): RefreshEvidence {
        // report no refresh evidence when none was persisted
        if (attempt == null) {
            return RefreshEvidence.None
        }
        // validate successful attempt identity against last-good bytes
        if (attempt.outcome == WearAttemptOutcome.SUCCESS) {
            return if (snapshotIdentity != null && attempt.snapshotIdentity == snapshotIdentity) {
                RefreshEvidence.BoundSuccess(attempt.attemptedAt)
            } else {
                RefreshEvidence.Failure(attempt.attemptedAt, WearAttemptOutcome.INVALID.name.lowercase())
            }
        }
        return RefreshEvidence.Failure(attempt.attemptedAt, attempt.outcome.name.lowercase())
    }
}

class WearStorage(context: Context) {
    private val snapshotFile = AtomicFile(File(context.filesDir, SNAPSHOT_FILE))
    private val attemptFile = AtomicFile(File(context.filesDir, ATTEMPT_FILE))

    // read decoded weather and its exact byte identity
    internal fun readStoredSnapshot(): StoredWearSnapshot? = synchronized(lock) {
        try {
            val bytes = readBounded(snapshotFile, WidgetForecastDecoder.MAX_BYTES)
            StoredWearSnapshot(WidgetForecastDecoder.decode(bytes), snapshotIdentity(bytes))
        } catch (_: Exception) {
            snapshotFile.delete()
            null
        }
    }

    // read one sanitized refresh attempt independently of weather bytes
    fun readAttempt(): WearAttempt? = synchronized(lock) {
        try {
            decodeAttempt(readBounded(attemptFile, MAX_ATTEMPT_BYTES))
        } catch (_: Exception) {
            attemptFile.delete()
            null
        }
    }

    // return one exact cache and refresh-evidence view
    fun readState(): WearCachedState = synchronized(lock) {
        val stored = readStoredSnapshot()
        val evidence = WearAttemptBinding.bind(stored?.identity, readAttempt())
        WearCachedState(stored?.snapshot, evidence)
    }

    // atomically accept only newer or byte-identical weather
    fun writeSnapshot(bytes: ByteArray): String? = synchronized(lock) {
        val incoming = WidgetForecastDecoder.decode(bytes)
        val incomingIdentity = snapshotIdentity(bytes)
        val existing = readStoredSnapshot()
        val decision = WearSnapshotOrdering.decide(
            existing?.snapshot?.receivedAt,
            existing?.identity,
            incoming.receivedAt,
            incomingIdentity
        )
        // avoid rewriting identical bytes and reject rollback/conflict
        if (decision != SnapshotWriteDecision.ACCEPT) {
            return@synchronized if (decision == SnapshotWriteDecision.SAME) incomingIdentity else null
        }
        write(snapshotFile, bytes)
        incomingIdentity
    }

    // persist refresh metadata without replacing last-good weather
    fun writeAttempt(attempt: WearAttempt): Boolean = synchronized(lock) {
        val identity = attempt.snapshotIdentity
        // bind only successful refreshes to a validated snapshot
        if (attempt.outcome == WearAttemptOutcome.SUCCESS) {
            require(identity != null && identity.matches(identityPattern)) { "successful attempt is missing snapshot identity" }
        } else {
            require(identity == null) { "failed attempt cannot bind a snapshot" }
        }
        val existing = readAttempt()
        // reject an older callback or a conflicting equal-time callback
        if (existing != null && (attempt.attemptedAt < existing.attemptedAt ||
                attempt.attemptedAt == existing.attemptedAt && attempt != existing)) {
            return@synchronized false
        }
        val encodedIdentity = identity?.let { "\"$it\"" } ?: "null"
        val payload = "{\"attemptedAt\":\"${attempt.attemptedAt}\",\"outcome\":\"${attempt.outcome.name.lowercase()}\",\"snapshotIdentity\":$encodedIdentity}"
            .toByteArray(Charsets.UTF_8)
        require(payload.size <= MAX_ATTEMPT_BYTES) { "attempt metadata is oversized" }
        write(attemptFile, payload)
        true
    }

    // remove watch-owned cache without touching phone data
    fun clear() = synchronized(lock) {
        snapshotFile.delete()
        attemptFile.delete()
    }

    // commit through atomicfile's synced replacement path
    private fun write(file: AtomicFile, bytes: ByteArray) {
        val stream = file.startWrite()
        try {
            stream.write(bytes)
            file.finishWrite(stream)
        } catch (error: Exception) {
            file.failWrite(stream)
            throw error
        }
    }

    // reject corrupt files before unbounded allocation
    private fun readBounded(file: AtomicFile, maximumBytes: Int): ByteArray {
        file.openRead().use { stream ->
            val output = ByteArrayOutputStream(minOf(8_192, maximumBytes))
            val buffer = ByteArray(minOf(8_192, maximumBytes + 1))
            // read until a clean end of file
            while (true) {
                val count = stream.read(buffer)
                // return only at end of file
                if (count < 0) {
                    return output.toByteArray()
                }
                require(output.size() + count <= maximumBytes) { "cached wear file is oversized" }
                output.write(buffer, 0, count)
            }
        }
    }

    // decode the closed private attempt record
    private fun decodeAttempt(bytes: ByteArray): WearAttempt {
        require(bytes.size <= MAX_ATTEMPT_BYTES) { "attempt metadata is oversized" }
        val text = bytes.toString(Charsets.UTF_8)
        val match = attemptPattern.matchEntire(text) ?: throw IllegalArgumentException("attempt metadata is malformed")
        val attemptedAt = Instant.parse(match.groupValues[1])
        val outcome = WearAttemptOutcome.entries.firstOrNull {
            // match only a known sanitized outcome
            it.name.equals(match.groupValues[2], ignoreCase = true)
        } ?: throw IllegalArgumentException("unknown attempt outcome")
        val identity = match.groupValues[3].takeIf { it != "null" }?.removeSurrounding("\"")
        // keep identity and outcome paired
        require((outcome == WearAttemptOutcome.SUCCESS) == (identity != null)) { "attempt identity does not match outcome" }
        identity?.let { require(it.matches(identityPattern)) { "invalid snapshot identity" } }
        return WearAttempt(attemptedAt, outcome, identity)
    }

    companion object {
        private const val SNAPSHOT_FILE = "weather-wear-snapshot-v1.json"
        private const val ATTEMPT_FILE = "weather-wear-attempt-v1.json"
        private const val MAX_ATTEMPT_BYTES = 512
        private val identityPattern = Regex("[0-9a-f]{64}")
        private val attemptPattern = Regex(
            """\{"attemptedAt":"([^"]+)","outcome":"([a-z_]+)","snapshotIdentity":(null|"[0-9a-f]{64}")\}"""
        )
        private val lock = Any()

        // hash exact public bytes for private receipt binding
        internal fun snapshotIdentity(bytes: ByteArray): String {
            return MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") {
                // encode each byte as lowercase hexadecimal
                "%02x".format(it.toInt() and 0xff)
            }
        }
    }
}
