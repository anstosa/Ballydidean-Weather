import hashlib
import importlib.util
import json
import os
import re
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SCRIPT = Path(__file__).with_name("native-benchmark-expiry-custody.py")
SPEC = importlib.util.spec_from_file_location("native_expiry_custody", SCRIPT)
CUSTODY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CUSTODY)
STORAGE_SCRIPT = Path(__file__).with_name("native-benchmark-storage-admission.py")
STORAGE_SPEC = importlib.util.spec_from_file_location(
    "native_storage_admission_for_expiry_custody", STORAGE_SCRIPT
)
STORAGE = importlib.util.module_from_spec(STORAGE_SPEC)
STORAGE_SPEC.loader.exec_module(STORAGE)

FIXTURE_ID = "rust-rewrite-0123456789abcdef"
NOW = datetime(2026, 11, 28, 1, 0, tzinfo=timezone.utc)
HISTORY_PATTERN = re.compile(
    r"\.worker-current-restore-([0-9a-f]{64})-"
    r"(guard|prior-handoff|prior-admission|reset-admission|reset-intent|"
    r"reset-complete|restore-intent|restored-handoff|verified-storage|"
    r"completion|failure)\.json"
)


# encode one retained source artifact
def encoded(payload):
    return (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode()


# build one exact versioned producer source bundle
def source_bundle(version, digit):
    names = (
        CUSTODY.PRODUCER_SOURCE_NAMES_V1
        if version == 1
        else CUSTODY.PRODUCER_SOURCE_NAMES_V2
    )
    return {name: digit * 64 for name in names}


class ExpiryCustodyTest(unittest.TestCase):
    # prepare disjoint controlled private roots
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        base = Path(self.temporary.name)
        self.source_base = base / "source"
        self.destination_base = base / "destination"
        self.source_base.mkdir(mode=0o700)
        self.destination_base.mkdir(mode=0o700)
        self.source = self.source_base / FIXTURE_ID
        self.destination = self.destination_base / FIXTURE_ID
        self.source.mkdir(mode=0o700)
        self.destination.mkdir(mode=0o700)
        (self.source / "mnt").mkdir(mode=0o700)
        self.owner = (os.geteuid(), os.getegid())
        self.marker_sha256 = "a" * 64
        self.approval_sha256 = "b" * 64
        self.outer_sha256 = "c" * 64
        self.storage = SimpleNamespace(
            WORKER_RESTORE_GUARD_NAME=".worker-current-restore-required.json",
            RESET_ADMISSION_NAME=".worker-current-reset-admission.json",
            RESTORE_HISTORY_PATTERN=HISTORY_PATTERN,
            MAX_RESTORE_HISTORY_MEMBERS=5632,
            ROOT_RESERVE_BYTES=1024 * 1024,
            validate_outer_tree=self.validate_outer_tree,
        )
        self.guard = self.make_guard()
        self.guard_raw = encoded(self.guard)
        self.guard_sha256 = hashlib.sha256(self.guard_raw).hexdigest()
        self.write_source(self.storage.WORKER_RESTORE_GUARD_NAME, self.guard_raw)
        self.physical = self.make_physical(self.guard_sha256)
        self.admission_sha256 = self.write_admission(self.physical)

    # remove controlled roots
    def tearDown(self):
        self.temporary.cleanup()

    # return the fixed outer observation
    def validate_outer_tree(self, root, mountpoint, owner_uid=0):
        self.assertEqual(Path(root), self.source)
        self.assertEqual(Path(mountpoint), self.source / "mnt")
        self.assertEqual(owner_uid, self.owner[0])
        return {
            "entryCount": len(tuple(self.source.iterdir())),
            "entriesSha256": self.outer_sha256,
        }

    # write one exact private source member
    def write_source(self, name, raw):
        path = self.source / name
        path.write_bytes(raw)
        path.chmod(0o600)
        return path

    # write one exact private destination member
    def write_destination(self, name, payload):
        path = self.destination / name
        path.write_bytes(encoded(payload))
        path.chmod(0o600)
        return path

    # build an active worker guard
    def make_guard(self, prior_handoff_sha256="d" * 64, lifecycle_token="1" * 32):
        return {
            "contractVersion": "weather-native-worker-current-restore-required/v1",
            "fixtureId": FIXTURE_ID,
            "fixtureRoot": str(self.source),
            "lifecycleId": f"{FIXTURE_ID}:{lifecycle_token}",
            "restoreHandoffSha256": prior_handoff_sha256,
            "volumeName": f"weather-native-benchmark-{FIXTURE_ID}-slot-01",
            "createdAt": "2026-11-28T00:00:00+00:00",
            "nativeEligible": False,
            "officialTarget": None,
        }

    # build a stable physical proof
    def make_physical(self, guard_sha256):
        source_metadata = self.source.stat()
        destination_metadata = self.destination.stat()
        lock = {
            "fixtureRoot": str(self.source),
            "rootIdentity": {
                "device": str(source_metadata.st_dev),
                "inode": str(source_metadata.st_ino),
            },
            "exclusive": True,
        }
        destination_filesystem = {
            "target": str(self.destination_base),
            "source": "/dev/fake-root",
            "filesystemType": "ext4",
            "options": ["rw"],
            "uuid": "fixture-evidence-uuid",
        }
        cleanup = {
            "markerSha256": self.marker_sha256,
            "approvedCapSha256": self.approval_sha256,
            "outerTreeSha256": self.outer_sha256,
            "fixtureFilesystem": {"source": "/dev/fake-loop"},
            "destinationFilesystem": destination_filesystem,
            "allocationAuthorized": False,
            "dispositionAuthorized": False,
            "prospectiveCleanupCreditBytes": 0,
        }
        return {
            "contractVersion": "weather-native-expiry-physical-proof/v1",
            "fixtureId": FIXTURE_ID,
            "fixtureRoot": str(self.source),
            "markerSha256": self.marker_sha256,
            "approvedCapSha256": self.approval_sha256,
            "guardSha256": guard_sha256,
            "sourceRootDevice": str(source_metadata.st_dev),
            "sourceRootInode": str(source_metadata.st_ino),
            "destinationRoot": str(self.destination),
            "destinationDevice": str(destination_metadata.st_dev),
            "destinationInode": str(destination_metadata.st_ino),
            "destinationFilesystemSource": destination_filesystem["source"],
            "destinationFilesystemUuid": destination_filesystem["uuid"],
            "fixtureLockProof": lock,
            "fixtureLockProofSha256": CUSTODY.digest(lock),
            "cleanupProof": cleanup,
            "cleanupProofSha256": CUSTODY.digest(cleanup),
            "outerTreeSha256": self.outer_sha256,
            "nativeEligible": False,
            "officialTarget": None,
        }

    # write one currently valid destination admission
    def write_admission(self, proof, **changes):
        space = os.statvfs(self.destination)
        metadata = self.destination.stat()
        admission = {
            "contractVersion": "weather-native-benchmark-expiry-custody-admission/v1",
            "fixtureId": FIXTURE_ID,
            "fixtureRoot": str(self.source),
            "markerSha256": self.marker_sha256,
            "approvedCapSha256": self.approval_sha256,
            "guardSha256": proof["guardSha256"],
            "destinationRoot": str(self.destination),
            "destinationDevice": str(metadata.st_dev),
            "destinationInode": str(metadata.st_ino),
            "destinationFilesystemSource": proof["destinationFilesystemSource"],
            "destinationFilesystemUuid": proof["destinationFilesystemUuid"],
            "physicalProofSha256": CUSTODY.digest(proof),
            "maxMemberBytes": CUSTODY.MAX_MEMBER_BYTES,
            "maxMemberCount": self.storage.MAX_RESTORE_HISTORY_MEMBERS + 2,
            "maxCustodyBytes": CUSTODY.MAX_CUSTODY_BYTES,
            "destinationReserveBytes": self.storage.ROOT_RESERVE_BYTES,
            "destinationAvailableBytes": space.f_bavail * space.f_frsize,
            "destinationTotalBytes": space.f_blocks * space.f_frsize,
            "capturedAt": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "expiresAt": (NOW + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "admitted": True,
            "allocationAuthorized": True,
            "custodyAuthorized": True,
            "nativeEligible": False,
            "officialTarget": None,
        }
        admission.update(changes)
        path = self.destination / CUSTODY.ADMISSION_NAME
        path.write_bytes(encoded(admission))
        path.chmod(0o600)
        return hashlib.sha256(path.read_bytes()).hexdigest()

    # build a strict historical completion
    def make_completion(self, guard_sha256):
        payload = {key: None for key in CUSTODY.HISTORY_KEYS["completion"]}
        payload.update(
            {
                "contractVersion": CUSTODY.HISTORY_CONTRACTS["completion"],
                "fixtureId": FIXTURE_ID,
                "fixtureRoot": str(self.source),
                "markerSha256": self.marker_sha256,
                "targetVolume": f"weather-native-benchmark-{FIXTURE_ID}-slot-01",
                "guardSha256": guard_sha256,
                "priorHandoffSha256": "1" * 64,
                "resetIntentSha256": "2" * 64,
                "resetCompleteSha256": "3" * 64,
                "restoreIntentSha256": "4" * 64,
                "verifiedStorageSha256": "5" * 64,
                "restoredHandoffSha256": "6" * 64,
                "producerSourceSha256s": source_bundle(1, "7"),
                "completedAt": "2026-11-28T00:30:00Z",
                "nativeEligible": False,
                "officialTarget": None,
            }
        )
        return payload

    # build a strict reset admission
    def make_reset_admission(self, guard_sha256):
        payload = {key: 0 for key in CUSTODY.RESET_ADMISSION_KEYS}
        payload.update(
            {
                "receiptVersion": "weather-native-benchmark-storage/v1",
                "capturedAt": "2026-11-28T00:15:00Z",
                "phase": "consumed-worker-reset-preflight",
                "fixtureId": FIXTURE_ID,
                "fixtureRoot": str(self.source),
                "markerSha256": self.marker_sha256,
                "approvedCapSha256": self.approval_sha256,
                "allocationAuthorized": False,
                "actualAdmissionRequired": False,
                "externalCleanupCreditBytes": 0,
                "fixtureUseAuthorized": False,
                "admitted": True,
                "workerRestoreGuardSha256": guard_sha256,
                "priorRestoreHandoffSha256": "d" * 64,
                "resetPreflightOnly": True,
            }
        )
        return payload

    # build one strict normal storage admission
    def make_actual_admission(self, captured_at="2026-11-27T23:00:00Z"):
        payload = {key: 0 for key in CUSTODY.STORAGE_ADMISSION_KEYS}
        payload.update(
            {
                "receiptVersion": "weather-native-benchmark-storage/v1",
                "capturedAt": captured_at,
                "phase": "actual-admission",
                "fixtureId": FIXTURE_ID,
                "fixtureRoot": str(self.source),
                "markerSha256": self.marker_sha256,
                "approvedCapSha256": self.approval_sha256,
                "allocationAuthorized": False,
                "actualAdmissionRequired": False,
                "externalCleanupCreditBytes": 0,
                "fixtureUseAuthorized": True,
                "admitted": True,
            }
        )
        return payload

    # build one exact restore handoff
    def make_handoff(self, admission_sha256, completed_at, token):
        volume_name = f"weather-native-benchmark-{FIXTURE_ID}-slot-01"
        payload = {key: None for key in CUSTODY.HANDOFF_KEYS}
        payload.update(
            {
                "schemaVersion": 1,
                "kind": "weather-native-rust-rewrite-restore",
                "fixtureId": FIXTURE_ID,
                "fixtureRoot": str(self.source),
                "volumeName": volume_name,
                "volumeDevice": str(
                    self.source / "mnt" / "docker-volumes" / volume_name
                ),
                "databaseName": "weather",
                "imageId": "sha256:" + "1" * 64,
                "imageRepoDigest": "postgres@sha256:" + "2" * 64,
                "archiveSha256": "3" * 64,
                "sourceArchiveCiphertextSha256": "4" * 64,
                "markerSha256": self.marker_sha256,
                "admissionReceiptSha256": admission_sha256,
                "approvedCapSha256": self.approval_sha256,
                "approvedCapExpiresAt": "2026-11-28T23:00:00Z",
                "expectationSha256": "5" * 64,
                "expectedLedgerSha256": "6" * 64,
                "actualLedgerSha256": "6" * 64,
                "counts": {"sites": 1, "sources": 1, "runs": 1, "records": 1},
                "sampleHash": "7" * 32,
                "serverVersionNum": 170010,
                "configSha256": {
                    "entrypointSha256": "8" * 64,
                    "rolesInitSha256": "9" * 64,
                    "runtimeAclSha256": "a" * 64,
                },
                "credentialDirectory": str(self.source / f".restore-secrets-{token}"),
                "credentialManifestSha256": "b" * 64,
                "completedAt": completed_at,
            }
        )
        return payload

    # write one complete digest-linked historical cycle
    def write_complete_cycle(self, include_failure=False, source_version=1):
        prior_admission = self.make_actual_admission()
        prior_admission_raw = encoded(prior_admission)
        prior_admission_sha = hashlib.sha256(prior_admission_raw).hexdigest()
        prior_handoff = self.make_handoff(
            prior_admission_sha, "2026-11-27T23:30:00Z", "1" * 16
        )
        prior_handoff_raw = encoded(prior_handoff)
        prior_handoff_sha = hashlib.sha256(prior_handoff_raw).hexdigest()
        guard = self.make_guard(prior_handoff_sha, "2" * 32)
        guard_raw = encoded(guard)
        cycle = hashlib.sha256(guard_raw).hexdigest()
        reset_admission = self.make_reset_admission(cycle)
        reset_admission["priorRestoreHandoffSha256"] = prior_handoff_sha
        reset_admission_raw = encoded(reset_admission)
        reset_admission_sha = hashlib.sha256(reset_admission_raw).hexdigest()
        sources = source_bundle(source_version, "c")
        contracts = (
            CUSTODY.HISTORY_CONTRACTS
            if source_version == 1
            else CUSTODY.HISTORY_CONTRACTS_V2
        )
        reset_intent = {
            "contractVersion": contracts["reset-intent"],
            "fixtureId": FIXTURE_ID,
            "fixtureRoot": str(self.source),
            "markerSha256": self.marker_sha256,
            "targetVolume": guard["volumeName"],
            "guardSha256": cycle,
            "priorHandoffSha256": prior_handoff_sha,
            "priorAdmissionSha256": prior_admission_sha,
            "resetAdmissionSha256": reset_admission_sha,
            "producerSourceSha256s": sources,
            "cleanupProof": {},
            "inventoryProof": {},
            "createdAt": "2026-11-28T00:00:00Z",
            "nativeEligible": False,
            "officialTarget": None,
        }
        reset_intent_raw = encoded(reset_intent)
        reset_intent_sha = hashlib.sha256(reset_intent_raw).hexdigest()
        reset_complete = {
            "contractVersion": contracts["reset-complete"],
            "fixtureId": FIXTURE_ID,
            "fixtureRoot": str(self.source),
            "markerSha256": self.marker_sha256,
            "targetVolume": guard["volumeName"],
            "guardSha256": cycle,
            "priorHandoffSha256": prior_handoff_sha,
            "resetIntentSha256": reset_intent_sha,
            "producerSourceSha256s": sources,
            "resetResult": {"rootPreserved": True},
            "completedAt": "2026-11-28T00:05:00Z",
            "nativeEligible": False,
            "officialTarget": None,
        }
        reset_complete_raw = encoded(reset_complete)
        reset_complete_sha = hashlib.sha256(reset_complete_raw).hexdigest()
        post_admission = self.make_actual_admission("2026-11-28T00:06:00Z")
        post_admission_raw = encoded(post_admission)
        post_admission_sha = hashlib.sha256(post_admission_raw).hexdigest()
        restore_intent = {
            "contractVersion": contracts["restore-intent"],
            "fixtureId": FIXTURE_ID,
            "fixtureRoot": str(self.source),
            "markerSha256": self.marker_sha256,
            "targetVolume": guard["volumeName"],
            "guardSha256": cycle,
            "priorHandoffSha256": prior_handoff_sha,
            "resetIntentSha256": reset_intent_sha,
            "resetCompleteSha256": reset_complete_sha,
            "postResetAdmissionSha256": post_admission_sha,
            "postResetAdmissionRawBase64": CUSTODY.base64.b64encode(
                post_admission_raw
            ).decode(),
            "producerSourceSha256s": sources,
            "emptyProof": {},
            "cleanupProof": {},
            "createdAt": "2026-11-28T00:06:00Z",
            "nativeEligible": False,
            "officialTarget": None,
        }
        restore_intent_raw = encoded(restore_intent)
        restore_intent_sha = hashlib.sha256(restore_intent_raw).hexdigest()
        restored_handoff = self.make_handoff(
            post_admission_sha, "2026-11-28T00:10:00Z", "2" * 16
        )
        restored_handoff_raw = encoded(restored_handoff)
        restored_handoff_sha = hashlib.sha256(restored_handoff_raw).hexdigest()
        verified = {
            "contractVersion": contracts["verified-storage"],
            "fixtureId": FIXTURE_ID,
            "fixtureRoot": str(self.source),
            "markerSha256": self.marker_sha256,
            "targetVolume": guard["volumeName"],
            "guardSha256": cycle,
            "priorHandoffSha256": prior_handoff_sha,
            "resetIntentSha256": reset_intent_sha,
            "resetCompleteSha256": reset_complete_sha,
            "restoreIntentSha256": restore_intent_sha,
            "postResetAdmissionSha256": post_admission_sha,
            "newHandoffSha256": restored_handoff_sha,
            "newHandoffRawBase64": CUSTODY.base64.b64encode(
                restored_handoff_raw
            ).decode(),
            "producerSourceSha256s": sources,
            "detachedStorageProof": {},
            "recordedAt": "2026-11-28T00:11:00Z",
            "nativeEligible": False,
            "officialTarget": None,
        }
        verified_raw = encoded(verified)
        verified_sha = hashlib.sha256(verified_raw).hexdigest()
        completion = {
            "contractVersion": contracts["completion"],
            "fixtureId": FIXTURE_ID,
            "fixtureRoot": str(self.source),
            "markerSha256": self.marker_sha256,
            "targetVolume": guard["volumeName"],
            "guardSha256": cycle,
            "priorHandoffSha256": prior_handoff_sha,
            "resetIntentSha256": reset_intent_sha,
            "resetCompleteSha256": reset_complete_sha,
            "restoreIntentSha256": restore_intent_sha,
            "verifiedStorageSha256": verified_sha,
            "restoredHandoffSha256": restored_handoff_sha,
            "producerSourceSha256s": sources,
            "completedAt": "2026-11-28T00:12:00Z",
            "nativeEligible": False,
            "officialTarget": None,
        }
        artifacts = {
            "guard": guard_raw,
            "prior-handoff": prior_handoff_raw,
            "prior-admission": prior_admission_raw,
            "reset-admission": reset_admission_raw,
            "reset-intent": reset_intent_raw,
            "reset-complete": reset_complete_raw,
            "restore-intent": restore_intent_raw,
            "verified-storage": verified_raw,
            "restored-handoff": restored_handoff_raw,
            "completion": encoded(completion),
        }
        # retain an exact linked failure when requested
        if include_failure:
            failure = self.make_failure(cycle)
            failure.update(
                {
                    "priorHandoffSha256": prior_handoff_sha,
                    "resetIntentSha256": reset_intent_sha,
                    "resetCompleteSha256": reset_complete_sha,
                    "restoreIntentSha256": restore_intent_sha,
                    "verifiedStorageSha256": verified_sha,
                    "restoredHandoffSha256": restored_handoff_sha,
                }
            )
            artifacts["failure"] = encoded(failure)
        # write every exact cycle artifact under its guard digest
        for suffix, raw in artifacts.items():
            self.write_source(f".worker-current-restore-{cycle}-{suffix}.json", raw)
        return cycle

    # execute one capture with stable revalidation
    def capture(self, revalidate=None):
        events = []

        # return the exact locked proof
        def stable(stage):
            events.append(stage)
            return self.physical

        callback = revalidate or stable
        result = CUSTODY.capture_expiry_custody(
            self.source,
            self.destination,
            self.physical,
            self.admission_sha256,
            callback,
            self.storage,
            now=NOW,
            authority_owner=self.owner,
            destination_base=self.destination_base,
        )
        return result, events

    # capture all cycles and verify the read-only chain
    def test_capture_preserves_all_cycles_and_verify_is_read_only(self):
        active_history = f".worker-current-restore-{self.guard_sha256}-guard.json"
        self.write_source(active_history, self.guard_raw)
        reset = self.make_reset_admission(self.guard_sha256)
        reset_raw = encoded(reset)
        self.write_source(self.storage.RESET_ADMISSION_NAME, reset_raw)
        self.write_source(
            f".worker-current-restore-{self.guard_sha256}-reset-admission.json",
            reset_raw,
        )
        old_cycle = "9" * 64
        self.write_source(
            f".worker-current-restore-{old_cycle}-completion.json",
            encoded(self.make_completion(old_cycle)),
        )
        verification, events = self.capture()
        result, completion_sha256 = verification
        self.assertEqual(events, ["before-intent", "after-intent", "before-completion"])
        self.assertFalse(result["dispositionAuthorized"])
        self.assertEqual(result["sourceMemberCount"], 5)
        self.assertEqual(
            {item["guardSha256"] for item in result["sourceCycles"]},
            {self.guard_sha256, old_cycle},
        )
        old = next(
            item for item in result["sourceCycles"] if item["guardSha256"] == old_cycle
        )
        self.assertEqual(old["state"], "incomplete")
        self.assertFalse(old["completionChainComplete"])
        archive = json.loads((self.destination / CUSTODY.ARCHIVE_NAME).read_text())
        intent = json.loads((self.destination / CUSTODY.INTENT_NAME).read_text())
        self.assertEqual(intent["physicalProof"], self.physical)
        names = {member["sourceName"] for member in archive["members"]}
        self.assertIn(self.storage.WORKER_RESTORE_GUARD_NAME, names)
        self.assertIn(self.storage.RESET_ADMISSION_NAME, names)
        before = {
            child.name: (child.read_bytes(), child.stat().st_mtime_ns)
            for child in self.destination.iterdir()
        }
        verified = CUSTODY.verify_expiry_custody(
            self.source,
            self.destination,
            self.physical,
            self.admission_sha256,
            completion_sha256,
            self.storage,
            now=NOW,
            authority_owner=self.owner,
            destination_base=self.destination_base,
        )
        after = {
            child.name: (child.read_bytes(), child.stat().st_mtime_ns)
            for child in self.destination.iterdir()
        }
        self.assertEqual(verified, result)
        self.assertEqual(after, before)

    # integrate against the actual shared storage history constants and scanner
    def test_capture_uses_actual_storage_outer_tree_contract(self):
        observed = STORAGE.validate_outer_tree(
            self.source, self.source / "mnt", owner_uid=self.owner[0]
        )
        self.outer_sha256 = observed["entriesSha256"]
        self.physical = self.make_physical(self.guard_sha256)
        self.storage.ROOT_RESERVE_BYTES = STORAGE.ROOT_RESERVE_BYTES
        (self.destination / CUSTODY.ADMISSION_NAME).unlink()
        self.admission_sha256 = self.write_admission(self.physical)

        # return the exact current read-only physical proof
        def stable(_stage):
            return self.physical

        result, completion_sha256 = CUSTODY.capture_expiry_custody(
            self.source,
            self.destination,
            self.physical,
            self.admission_sha256,
            stable,
            STORAGE,
            now=NOW,
            authority_owner=self.owner,
            destination_base=self.destination_base,
        )
        self.assertEqual(result["sourceMemberCount"], 1)
        self.assertTrue(CUSTODY.SHA256_RE.fullmatch(completion_sha256))

    # preserve a completed cycle without an active root guard
    def test_capture_accepts_completed_history_without_root_guard(self):
        (self.source / self.storage.WORKER_RESTORE_GUARD_NAME).unlink()
        cycle = self.write_complete_cycle()
        self.physical = self.make_physical(None)
        (self.destination / CUSTODY.ADMISSION_NAME).unlink()
        self.admission_sha256 = self.write_admission(self.physical)
        (result, _), _ = self.capture()
        self.assertEqual(result["sourceState"], "completed")
        self.assertIsNone(result.get("activeGuardSha256"))
        self.assertEqual(result["sourceCycles"][0]["guardSha256"], cycle)
        self.assertTrue(result["sourceCycles"][0]["completionChainComplete"])

    # accept the new five-source chain only through explicit v2 contracts
    def test_capture_accepts_v2_completed_history(self):
        (self.source / self.storage.WORKER_RESTORE_GUARD_NAME).unlink()
        cycle = self.write_complete_cycle(source_version=2)
        self.physical = self.make_physical(None)
        (self.destination / CUSTODY.ADMISSION_NAME).unlink()
        self.admission_sha256 = self.write_admission(self.physical)
        (result, _), _ = self.capture()
        self.assertEqual(result["sourceState"], "completed")
        self.assertEqual(result["sourceCycles"][0]["guardSha256"], cycle)

    # reject a legacy four-source shape mislabeled as a v2 producer contract
    def test_capture_rejects_ambiguous_v2_source_shape(self):
        (self.source / self.storage.WORKER_RESTORE_GUARD_NAME).unlink()
        cycle = self.write_complete_cycle(source_version=2)
        intent_name = f".worker-current-restore-{cycle}-reset-intent.json"
        intent_path = self.source / intent_name
        intent = json.loads(intent_path.read_text())
        intent["producerSourceSha256s"] = source_bundle(1, "c")
        self.write_source(intent_name, encoded(intent))
        self.physical = self.make_physical(None)
        (self.destination / CUSTODY.ADMISSION_NAME).unlink()
        self.admission_sha256 = self.write_admission(self.physical)
        with self.assertRaisesRegex(
            CUSTODY.ExpiryCustodyError, "producer source bundle differs"
        ):
            self.capture()

    # do not promote a completion without its exact producer chain
    def test_completion_only_cycle_remains_incomplete(self):
        (self.source / self.storage.WORKER_RESTORE_GUARD_NAME).unlink()
        cycle = "e" * 64
        self.write_source(
            f".worker-current-restore-{cycle}-completion.json",
            encoded(self.make_completion(cycle)),
        )
        self.physical = self.make_physical(None)
        (self.destination / CUSTODY.ADMISSION_NAME).unlink()
        self.admission_sha256 = self.write_admission(self.physical)
        (result, _), _ = self.capture()
        self.assertEqual(result["sourceState"], "incomplete")
        self.assertEqual(result["sourceCycles"][0]["state"], "incomplete")

    # retain incomplete subsets without inventing missing predecessors
    def test_capture_retains_partial_cycle_as_incomplete(self):
        cycle = "f" * 64
        self.write_source(
            f".worker-current-restore-{cycle}-reset-complete.json",
            encoded(self.make_partial_reset_complete(cycle)),
        )
        (result, _), _ = self.capture()
        partial = next(
            item for item in result["sourceCycles"] if item["guardSha256"] == cycle
        )
        self.assertEqual(partial["state"], "incomplete")
        self.assertEqual(partial["suffixes"], ["reset-complete"])

    # build a valid standalone reset completion
    def make_partial_reset_complete(self, guard_sha256):
        payload = {key: None for key in CUSTODY.HISTORY_KEYS["reset-complete"]}
        payload.update(
            {
                "contractVersion": CUSTODY.HISTORY_CONTRACTS["reset-complete"],
                "fixtureId": FIXTURE_ID,
                "fixtureRoot": str(self.source),
                "markerSha256": self.marker_sha256,
                "targetVolume": f"weather-native-benchmark-{FIXTURE_ID}-slot-01",
                "guardSha256": guard_sha256,
                "priorHandoffSha256": "1" * 64,
                "resetIntentSha256": "2" * 64,
                "producerSourceSha256s": source_bundle(1, "3"),
                "resetResult": {"rootPreserved": True},
                "completedAt": "2026-11-28T00:20:00Z",
                "nativeEligible": False,
                "officialTarget": None,
            }
        )
        return payload

    # build one valid redacted terminal failure
    def make_failure(self, guard_sha256):
        payload = {key: None for key in CUSTODY.HISTORY_KEYS["failure"]}
        payload.update(
            {
                "contractVersion": CUSTODY.HISTORY_CONTRACTS["failure"],
                "fixtureId": FIXTURE_ID,
                "fixtureRoot": str(self.source),
                "markerSha256": self.marker_sha256,
                "targetVolume": f"weather-native-benchmark-{FIXTURE_ID}-slot-01",
                "guardSha256": guard_sha256,
                "failure": {
                    "stage": "consumed-verified-handoff",
                    "errorClass": "RestoreError",
                    "errorSha256": "8" * 64,
                },
                "recordedAt": "2026-11-28T00:25:00Z",
                "nativeEligible": False,
                "officialTarget": None,
            }
        )
        return payload

    # retain a legitimate failure followed by explicit completion
    def test_completed_after_failure_cycle_is_preserved(self):
        (self.source / self.storage.WORKER_RESTORE_GUARD_NAME).unlink()
        cycle = self.write_complete_cycle(include_failure=True)
        self.physical = self.make_physical(None)
        (self.destination / CUSTODY.ADMISSION_NAME).unlink()
        self.admission_sha256 = self.write_admission(self.physical)
        (result, _), _ = self.capture()
        self.assertEqual(result["sourceState"], "completed")
        self.assertEqual(result["sourceCycles"][0]["state"], "completed-after-failure")
        self.assertEqual(result["sourceCycles"][0]["guardSha256"], cycle)

    # keep a failure with one claimed but absent later artifact incomplete
    def test_failure_with_missing_referenced_artifact_remains_incomplete(self):
        (self.source / self.storage.WORKER_RESTORE_GUARD_NAME).unlink()
        cycle = self.write_complete_cycle(include_failure=True)
        restored = (
            self.source / f".worker-current-restore-{cycle}-restored-handoff.json"
        )
        restored.unlink()
        self.physical = self.make_physical(None)
        (self.destination / CUSTODY.ADMISSION_NAME).unlink()
        self.admission_sha256 = self.write_admission(self.physical)
        (result, _), _ = self.capture()
        self.assertEqual(result["sourceState"], "incomplete")
        self.assertEqual(result["sourceCycles"][0]["state"], "incomplete")
        self.assertFalse(result["sourceCycles"][0]["failureChainComplete"])

    # reject a present producer edge that does not match its raw target
    def test_completed_cycle_rejects_wrong_raw_digest_link(self):
        (self.source / self.storage.WORKER_RESTORE_GUARD_NAME).unlink()
        cycle = self.write_complete_cycle()
        completion_name = f".worker-current-restore-{cycle}-completion.json"
        completion_path = self.source / completion_name
        completion = json.loads(completion_path.read_text())
        completion["resetIntentSha256"] = "f" * 64
        self.write_source(completion_name, encoded(completion))
        self.physical = self.make_physical(None)
        (self.destination / CUSTODY.ADMISSION_NAME).unlink()
        self.admission_sha256 = self.write_admission(self.physical)
        with self.assertRaisesRegex(CUSTODY.ExpiryCustodyError, "digest link differs"):
            self.capture()
        self.assertEqual(
            {child.name for child in self.destination.iterdir()},
            {CUSTODY.ADMISSION_NAME},
        )

    # reject a post-reset admission identity split across later stages
    def test_completed_cycle_rejects_post_reset_admission_split(self):
        (self.source / self.storage.WORKER_RESTORE_GUARD_NAME).unlink()
        cycle = self.write_complete_cycle()
        verified_name = f".worker-current-restore-{cycle}-verified-storage.json"
        verified_path = self.source / verified_name
        verified = json.loads(verified_path.read_text())
        verified["postResetAdmissionSha256"] = "f" * 64
        verified_raw = encoded(verified)
        self.write_source(verified_name, verified_raw)
        completion_name = f".worker-current-restore-{cycle}-completion.json"
        completion_path = self.source / completion_name
        completion = json.loads(completion_path.read_text())
        completion["verifiedStorageSha256"] = hashlib.sha256(verified_raw).hexdigest()
        self.write_source(completion_name, encoded(completion))
        self.physical = self.make_physical(None)
        (self.destination / CUSTODY.ADMISSION_NAME).unlink()
        self.admission_sha256 = self.write_admission(self.physical)
        with self.assertRaisesRegex(
            CUSTODY.ExpiryCustodyError, "post-reset admission references differ"
        ):
            self.capture()
        self.assertEqual(
            {child.name for child in self.destination.iterdir()},
            {CUSTODY.ADMISSION_NAME},
        )

    # reject replay without changing retained evidence
    def test_capture_replay_is_rejected_without_overwrite(self):
        (_, completion_sha256), _ = self.capture()
        before = {
            child.name: child.read_bytes() for child in self.destination.iterdir()
        }
        with self.assertRaisesRegex(CUSTODY.ExpiryCustodyError, "already entered"):
            self.capture()
        after = {child.name: child.read_bytes() for child in self.destination.iterdir()}
        self.assertEqual(after, before)
        self.assertTrue(CUSTODY.SHA256_RE.fullmatch(completion_sha256))

    # retain redacted failure after entered revalidation
    def test_failure_is_redacted_and_never_retried(self):
        secret = "private command output"

        # fail after durable intent without returning raw diagnostics
        def failing(stage):
            if stage == "after-intent":
                raise RuntimeError(secret)
            return self.physical

        with self.assertRaisesRegex(
            CUSTODY.ExpiryCustodyError, "evidence retained"
        ) as caught:
            self.capture(failing)
        self.assertNotIn(secret, str(caught.exception))
        failure_raw = (self.destination / CUSTODY.FAILURE_NAME).read_bytes()
        self.assertNotIn(secret.encode(), failure_raw)
        failure = json.loads(failure_raw)
        self.assertEqual(
            failure["errorSha256"],
            hashlib.sha256(b"physical custody revalidation failed").hexdigest(),
        )
        self.assertEqual(
            {child.name for child in self.destination.iterdir()},
            {CUSTODY.ADMISSION_NAME, CUSTODY.INTENT_NAME, CUSTODY.FAILURE_NAME},
        )
        with self.assertRaisesRegex(CUSTODY.ExpiryCustodyError, "already entered"):
            self.capture()

    # redact a subprocess timeout after intent and never replay it
    def test_subprocess_timeout_is_redacted_and_never_retried(self):
        secret = "private-container-secret"

        # inject one bounded subprocess failure after durable entry
        def timing_out(stage):
            # fail only after the immutable intent exists
            if stage == "after-intent":
                raise subprocess.TimeoutExpired(
                    ["docker", "inspect", secret], timeout=1
                )
            return self.physical

        with self.assertRaisesRegex(CUSTODY.ExpiryCustodyError, "evidence retained"):
            self.capture(timing_out)
        failure_raw = (self.destination / CUSTODY.FAILURE_NAME).read_bytes()
        self.assertNotIn(secret.encode(), failure_raw)
        self.assertNotIn(b"docker", failure_raw)
        failure = json.loads(failure_raw)
        self.assertEqual(
            failure["errorSha256"],
            hashlib.sha256(b"physical custody revalidation failed").hexdigest(),
        )
        self.assertEqual(
            {child.name for child in self.destination.iterdir()},
            {CUSTODY.ADMISSION_NAME, CUSTODY.INTENT_NAME, CUSTODY.FAILURE_NAME},
        )
        with self.assertRaisesRegex(CUSTODY.ExpiryCustodyError, "already entered"):
            self.capture()

    # exclude fixed legacy failure and unselected credential content
    def test_legacy_failure_and_credentials_are_not_archived(self):
        legacy = self.write_source(
            ".restore-failure.json", encoded({"error": "must-not-archive"})
        )
        credential = self.source / ".restore-secrets-0123456789abcdef"
        credential.mkdir(mode=0o700)
        secret = credential / "weather_admin_password"
        secret.write_text("must-not-archive")
        secret.chmod(0o400)
        (result, _), _ = self.capture()
        archive_raw = (self.destination / CUSTODY.ARCHIVE_NAME).read_bytes()
        self.assertNotIn(legacy.read_bytes(), archive_raw)
        self.assertNotIn(b"must-not-archive", archive_raw)
        self.assertEqual(result["sourceMemberCount"], 1)

    # reject aliased source evidence
    def test_source_alias_is_rejected(self):
        cycle = "2" * 64
        target = self.source / "target.json"
        target.write_bytes(encoded(self.make_completion(cycle)))
        target.chmod(0o600)
        alias = self.source / f".worker-current-restore-{cycle}-completion.json"
        alias.symlink_to(target)
        with self.assertRaisesRegex(CUSTODY.ExpiryCustodyError, "identity differs"):
            self.capture()
        self.assertEqual(
            {child.name for child in self.destination.iterdir()},
            {CUSTODY.ADMISSION_NAME},
        )

    # reject raw failure diagnostics under an allowlisted name
    def test_raw_history_failure_is_rejected(self):
        cycle = "3" * 64
        payload = {key: None for key in CUSTODY.HISTORY_KEYS["failure"]}
        payload.update(
            {
                "contractVersion": CUSTODY.HISTORY_CONTRACTS["failure"],
                "fixtureId": FIXTURE_ID,
                "fixtureRoot": str(self.source),
                "markerSha256": self.marker_sha256,
                "targetVolume": f"weather-native-benchmark-{FIXTURE_ID}-slot-01",
                "guardSha256": cycle,
                "failure": {"error": "raw private error"},
                "recordedAt": "2026-11-28T00:30:00Z",
                "nativeEligible": False,
                "officialTarget": None,
            }
        )
        self.write_source(
            f".worker-current-restore-{cycle}-failure.json", encoded(payload)
        )
        with self.assertRaisesRegex(CUSTODY.ExpiryCustodyError, "forbidden raw"):
            self.capture()

    # reject secret-bearing bytes hidden in an embedded admission field
    def test_embedded_admission_must_match_strict_storage_schema(self):
        cycle = "6" * 64
        raw = encoded({"password": "hidden-secret"})
        payload = {key: None for key in CUSTODY.HISTORY_KEYS["restore-intent"]}
        payload.update(
            {
                "contractVersion": CUSTODY.HISTORY_CONTRACTS["restore-intent"],
                "fixtureId": FIXTURE_ID,
                "fixtureRoot": str(self.source),
                "markerSha256": self.marker_sha256,
                "targetVolume": f"weather-native-benchmark-{FIXTURE_ID}-slot-01",
                "guardSha256": cycle,
                "priorHandoffSha256": "1" * 64,
                "resetIntentSha256": "2" * 64,
                "resetCompleteSha256": "3" * 64,
                "postResetAdmissionSha256": hashlib.sha256(raw).hexdigest(),
                "postResetAdmissionRawBase64": CUSTODY.base64.b64encode(raw).decode(),
                "producerSourceSha256s": source_bundle(1, "4"),
                "emptyProof": {},
                "cleanupProof": {},
                "createdAt": "2026-11-28T00:30:00Z",
                "nativeEligible": False,
                "officialTarget": None,
            }
        )
        self.write_source(
            f".worker-current-restore-{cycle}-restore-intent.json", encoded(payload)
        )
        with self.assertRaises(CUSTODY.ExpiryCustodyError):
            self.capture()

    # reject stale or under-reserved destination admission
    def test_admission_expiry_and_reserve_fail_before_intent(self):
        for changes in (
            {"expiresAt": NOW.strftime("%Y-%m-%dT%H:%M:%SZ")},
            {"destinationReserveBytes": self.storage.ROOT_RESERVE_BYTES - 1},
        ):
            with self.subTest(changes=changes):
                (self.destination / CUSTODY.ADMISSION_NAME).unlink()
                self.admission_sha256 = self.write_admission(self.physical, **changes)
                with self.assertRaisesRegex(
                    CUSTODY.ExpiryCustodyError, "admission values differ"
                ):
                    self.capture()
                self.assertEqual(
                    {child.name for child in self.destination.iterdir()},
                    {CUSTODY.ADMISSION_NAME},
                )

    # stop an entered capture when the admission expires before archive
    def test_capture_rechecks_live_expiry_before_each_durable_write(self):
        expires_at = NOW + timedelta(days=1)

        # provide a monotonic production clock that crosses the deadline
        class AdvancingDateTime(datetime):
            observations = iter([NOW, NOW, expires_at, expires_at, expires_at])

            # return the next exact aware utc boundary observation
            @classmethod
            def now(cls, tz=None):
                observed = next(cls.observations)
                return cls.fromtimestamp(observed.timestamp(), tz=tz)

        events = []

        # retain the same physical proof across the expiry transition
        def stable(stage):
            events.append(stage)
            return self.physical

        with (
            mock.patch.object(CUSTODY, "datetime", AdvancingDateTime),
            self.assertRaisesRegex(
                CUSTODY.ExpiryCustodyError, "failure evidence persistence failed"
            ),
        ):
            CUSTODY.capture_expiry_custody(
                self.source,
                self.destination,
                self.physical,
                self.admission_sha256,
                stable,
                self.storage,
                authority_owner=self.owner,
                destination_base=self.destination_base,
            )
        self.assertEqual(events, ["before-intent", "after-intent"])
        self.assertEqual(
            {child.name for child in self.destination.iterdir()},
            {CUSTODY.ADMISSION_NAME, CUSTODY.INTENT_NAME},
        )

    # reject verification after source bytes change
    def test_verify_rejects_source_change_without_writing(self):
        (_, completion_sha256), _ = self.capture()
        before = {
            child.name: child.read_bytes() for child in self.destination.iterdir()
        }
        self.write_source(
            self.storage.WORKER_RESTORE_GUARD_NAME,
            encoded({**self.guard, "createdAt": "2026-11-28T00:00:01+00:00"}),
        )
        with self.assertRaisesRegex(CUSTODY.ExpiryCustodyError, "guard digest differs"):
            CUSTODY.verify_expiry_custody(
                self.source,
                self.destination,
                self.physical,
                self.admission_sha256,
                completion_sha256,
                self.storage,
                now=NOW,
                authority_owner=self.owner,
                destination_base=self.destination_base,
            )
        after = {child.name: child.read_bytes() for child in self.destination.iterdir()}
        self.assertEqual(after, before)

    # reject a modified retained archive without changing any destination file
    def test_verify_rejects_archive_tampering_read_only(self):
        (_, completion_sha256), _ = self.capture()
        archive = self.destination / CUSTODY.ARCHIVE_NAME
        payload = json.loads(archive.read_text())
        payload["sourceState"] = "completed"
        archive.write_bytes(encoded(payload))
        archive.chmod(0o600)
        before = {
            child.name: child.read_bytes() for child in self.destination.iterdir()
        }
        with self.assertRaises(CUSTODY.ExpiryCustodyError):
            CUSTODY.verify_expiry_custody(
                self.source,
                self.destination,
                self.physical,
                self.admission_sha256,
                completion_sha256,
                self.storage,
                now=NOW,
                authority_owner=self.owner,
                destination_base=self.destination_base,
            )
        after = {child.name: child.read_bytes() for child in self.destination.iterdir()}
        self.assertEqual(after, before)

    # reject excessive history member count before intent
    def test_member_count_bound_is_shared_with_storage(self):
        self.storage.MAX_RESTORE_HISTORY_MEMBERS = 0
        cycle = "4" * 64
        self.write_source(
            f".worker-current-restore-{cycle}-completion.json",
            encoded(self.make_completion(cycle)),
        )
        second_cycle = "5" * 64
        self.write_source(
            f".worker-current-restore-{second_cycle}-completion.json",
            encoded(self.make_completion(second_cycle)),
        )
        (self.destination / CUSTODY.ADMISSION_NAME).unlink()
        self.admission_sha256 = self.write_admission(self.physical)
        with self.assertRaisesRegex(CUSTODY.ExpiryCustodyError, "fixed bound"):
            self.capture()

    # reject an oversized intent without leaving a staging artifact
    def test_oversized_intent_fails_before_entry_and_cleans_staging(self):
        original = CUSTODY.MAX_CUSTODY_BYTES
        try:
            CUSTODY.MAX_CUSTODY_BYTES = 1024
            (self.destination / CUSTODY.ADMISSION_NAME).unlink()
            self.admission_sha256 = self.write_admission(self.physical)
            with self.assertRaisesRegex(CUSTODY.ExpiryCustodyError, "before intent"):
                self.capture()
            self.assertEqual(
                {child.name for child in self.destination.iterdir()},
                {CUSTODY.ADMISSION_NAME},
            )
        finally:
            CUSTODY.MAX_CUSTODY_BYTES = original

    # remove a failed low-level staging file before returning
    def test_failed_intent_write_removes_private_staging_file(self):
        with (
            mock.patch.object(CUSTODY.os, "write", side_effect=OSError("disk failure")),
            self.assertRaisesRegex(CUSTODY.ExpiryCustodyError, "before intent"),
        ):
            self.capture()
        self.assertEqual(
            {child.name for child in self.destination.iterdir()},
            {CUSTODY.ADMISSION_NAME},
        )
        self.assertFalse(
            any(
                "expiry-custody-tmp" in child.name
                for child in self.destination.iterdir()
            )
        )


if __name__ == "__main__":
    unittest.main()
