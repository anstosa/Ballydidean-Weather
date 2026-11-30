#!/usr/bin/env python3
"""Tests for consumed-worker restore history custody."""

import hashlib
import importlib.util
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

MODULE_PATH = Path(__file__).with_name("native-benchmark-consumed-worker-history.py")
SPEC = importlib.util.spec_from_file_location("consumed_worker_history", MODULE_PATH)
history = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(history)


# encode one artifact using the production representation
def encode(payload):
    return (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")


# hash one byte sequence
def digest(raw):
    return hashlib.sha256(raw).hexdigest()


# write one test-private artifact
def write_private(path, payload_or_raw):
    raw = (
        payload_or_raw if isinstance(payload_or_raw, bytes) else encode(payload_or_raw)
    )
    path.write_bytes(raw)
    path.chmod(0o600)
    return raw, digest(raw)


class ConsumedWorkerHistoryTests(unittest.TestCase):
    """Exercise exact custody, state transitions, and crash recovery."""

    # create one controlled private fixture namespace
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name).resolve()
        self.base.chmod(0o700)
        self.fixture_root = self.base / "rust-rewrite-0123456789abcdef"
        self.fixture_root.mkdir(mode=0o700)
        self.marker = {
            "schemaVersion": 1,
            "kind": "weather-native-rust-rewrite-fixture",
            "fixtureId": self.fixture_root.name,
            "fixtureRoot": str(self.fixture_root),
            "backingFile": str(self.fixture_root / "fixture.ext4"),
            "mountpoint": str(self.fixture_root / "mnt"),
            "volumeRoot": str(self.fixture_root / "mnt" / "docker-volumes"),
            "volumeNamespacePrefix": (
                f"weather-native-benchmark-{self.fixture_root.name}-"
            ),
        }
        _, self.marker_sha256 = write_private(
            self.fixture_root / history.MARKER_NAME, self.marker
        )
        self.target_volume = self.marker["volumeNamespacePrefix"] + "slot-01"
        _, self.prior_admission_sha256 = write_private(
            self.fixture_root / history.ADMISSION_NAME,
            {
                "receiptVersion": "weather-native-benchmark-storage/v1",
                "phase": "actual-admission",
                "fixtureId": self.marker["fixtureId"],
            },
        )
        self.prior = self.handoff(
            admission_sha256=self.prior_admission_sha256,
            credential_suffix="1111111111111111",
            credential_sha256="1" * 64,
            completed_at="2026-01-01T00:00:00Z",
        )
        self.prior_raw, self.prior_sha256 = write_private(
            self.fixture_root / history.HANDOFF_NAME, self.prior
        )
        self.guard = {
            "contractVersion": ("weather-native-worker-current-restore-required/v1"),
            "fixtureId": self.marker["fixtureId"],
            "fixtureRoot": str(self.fixture_root),
            "lifecycleId": f"{self.marker['fixtureId']}:" + "2" * 32,
            "restoreHandoffSha256": self.prior_sha256,
            "volumeName": self.target_volume,
            "createdAt": "2026-01-02T00:00:00+00:00",
            "nativeEligible": False,
            "officialTarget": None,
        }
        self.guard_raw, self.guard_sha256 = write_private(
            self.fixture_root / history.GUARD_NAME, self.guard
        )
        _, self.reset_admission_sha256 = write_private(
            self.fixture_root / history.RESET_ADMISSION_NAME,
            {
                "receiptVersion": "weather-native-worker-current-reset-storage/v1",
                "phase": "reset-admission",
                "fixtureId": self.marker["fixtureId"],
            },
        )
        # bind the exact current five-source restore/reset producer
        self.producer_sources = {
            filename: f"{index + 3:064x}"
            for index, filename in enumerate(history.PRODUCER_SOURCE_NAMES)
        }
        self.post_reset_admission = {
            "receiptVersion": "weather-native-benchmark-storage/v1",
            "phase": "actual-admission",
            "fixtureId": self.marker["fixtureId"],
            "capturedAt": "2026-01-02T12:00:00Z",
        }
        self.post_reset_admission_raw = encode(self.post_reset_admission)
        self.post_reset_admission_sha256 = digest(self.post_reset_admission_raw)
        self.owner_patch = patch.object(
            history, "AUTHORITY_OWNER", (os.getuid(), os.getgid())
        )
        self.base_patch = patch.object(history, "FIXTURE_BASE", self.base)
        self.owner_patch.start()
        self.base_patch.start()

    # remove the controlled fixture namespace
    def tearDown(self):
        self.base_patch.stop()
        self.owner_patch.stop()
        self.temporary.cleanup()

    # build one valid restore handoff
    def handoff(
        self, admission_sha256, credential_suffix, credential_sha256, completed_at
    ):
        return {
            "schemaVersion": 1,
            "kind": "weather-native-rust-rewrite-restore",
            "fixtureId": self.marker["fixtureId"],
            "fixtureRoot": str(self.fixture_root),
            "volumeName": self.target_volume,
            "volumeDevice": str(Path(self.marker["volumeRoot"]) / self.target_volume),
            "databaseName": "weather",
            "imageId": "sha256:" + "3" * 64,
            "imageRepoDigest": "postgres@sha256:" + "4" * 64,
            "archiveSha256": "5" * 64,
            "sourceArchiveCiphertextSha256": "6" * 64,
            "markerSha256": self.marker_sha256,
            "admissionReceiptSha256": admission_sha256,
            "approvedCapSha256": "7" * 64,
            "approvedCapExpiresAt": "2026-12-31T00:00:00Z",
            "expectationSha256": "8" * 64,
            "expectedLedgerSha256": "9" * 64,
            "actualLedgerSha256": "9" * 64,
            "counts": {"sites": 1, "sources": 2, "runs": 3, "records": 4},
            "sampleHash": "a" * 32,
            "serverVersionNum": 170004,
            "configSha256": {
                "entrypointSha256": "b" * 64,
                "rolesInitSha256": "c" * 64,
                "runtimeAclSha256": "d" * 64,
            },
            "credentialDirectory": str(
                self.fixture_root / f".restore-secrets-{credential_suffix}"
            ),
            "credentialManifestSha256": credential_sha256,
            "completedAt": completed_at,
        }

    # admit the currently guarded fixture
    def admit(self):
        return history.admit_consumed_worker(
            self.fixture_root,
            self.marker,
            self.marker_sha256,
            self.target_volume,
            self.guard_sha256,
            self.prior_sha256,
        )

    # preserve v1 only through its explicit four-source contract boundary
    def test_producer_source_bundle_versions_are_explicit(self):
        legacy_sources = {
            filename: f'{index + 1:064x}'
            for index, filename in enumerate(history.PRODUCER_SOURCE_NAMES_V1)
        }
        self.assertEqual(history.validate_producer_sources(legacy_sources, 1), legacy_sources)
        self.assertEqual(
            history.source_contract_version(
                history.SOURCE_CONTRACTS['reset-intent'][1], 'reset-intent'
            ),
            1,
        )
        self.assertEqual(
            history.source_contract_version(
                history.SOURCE_CONTRACTS['reset-intent'][2], 'reset-intent'
            ),
            2,
        )
        with self.assertRaisesRegex(history.HistoryError, 'keys differ'):
            history.validate_producer_sources(legacy_sources)
        with self.assertRaisesRegex(history.HistoryError, 'contract version differs'):
            history.source_contract_version(
                'weather-native-worker-current-reset-intent/v3', 'reset-intent'
            )

    # record the reset intent and completion chain
    def complete_reset(self):
        context = self.admit()
        intent_sha256 = history.record_reset_intent(
            context,
            self.reset_admission_sha256,
            {"containersRemoved": True},
            {"targetVolumeState": "present-consumed"},
            self.producer_sources,
        )
        context = self.admit()
        complete_sha256 = history.record_reset_complete(
            context,
            intent_sha256,
            {"targetEmpty": True, "postmasterPidAbsent": True},
        )
        return intent_sha256, complete_sha256, self.admit()

    # build one fresh post-reset handoff
    def restored_handoff(self):
        return self.handoff(
            admission_sha256=self.post_reset_admission_sha256,
            credential_suffix="2222222222222222",
            credential_sha256="f" * 64,
            completed_at="2026-01-03T00:00:00Z",
        )

    # build one exact non-empty detached PGDATA description
    def detached_storage_proof(self):
        identity = {
            "allocatedBytes": 4096,
            "changedNs": 100,
            "device": "2049",
            "gid": 999,
            "inode": "3001",
            "links": 2,
            "mode": 0o700,
            "modifiedNs": 90,
            "size": 4096,
            "type": stat.S_IFDIR,
            "uid": 999,
        }
        proof = {
            "schemaVersion": 1,
            "kind": "weather-native-consumed-pgdata-reset-plan",
            "fixtureId": self.marker["fixtureId"],
            "volumeName": self.target_volume,
            "volumeDevice": str(Path(self.marker["volumeRoot"]) / self.target_volume),
            "markerIdentitySha256": history.compact_json_sha256(self.marker),
            "databaseOwner": {"uid": 999, "gid": 999},
            "rootIdentity": identity,
            "parentIdentity": {**identity, "uid": os.getuid(), "gid": os.getgid()},
            "mountIdentity": {
                "device": "8:1",
                "filesystemType": "ext4",
                "lineSha256": "1" * 64,
                "mountId": "42",
                "mountpoint": self.marker["mountpoint"],
                "parentId": "1",
                "root": "/",
                "source": "/dev/loop0",
            },
            "inventorySha256": "2" * 64,
            "entryCount": 24,
            "logicalBytes": 65536,
            "allocatedBytes": 131072,
            "limits": {
                "maxEntries": 2_000_000,
                "maxDepth": 128,
                "maxPathBytes": 4096,
            },
        }
        proof["planSha256"] = history.compact_json_sha256(proof)
        return proof

    # freeze the fresh normal admission before any restore-side resource creation
    def intend_restore(self, context):
        write_private(
            self.fixture_root / history.ADMISSION_NAME,
            self.post_reset_admission_raw,
        )
        history.record_restore_intent(
            context,
            self.post_reset_admission_sha256,
            {"targetEmpty": True, "postmasterPidAbsent": True},
            {"containersAbsent": True, "credentialsNotCreated": True},
            self.producer_sources,
        )
        return self.admit()

    # seal detached storage before raw verified-handoff archival
    def seal_storage(self, context, restored=None):
        restored = restored or self.restored_handoff()
        proof = self.detached_storage_proof()
        seal_sha256 = history.record_verified_storage(
            context, restored, proof, self.producer_sources
        )
        return self.admit(), proof, seal_sha256

    # preserve exact guard and prior handoff raw bytes
    def test_archive_consumed_worker_preserves_exact_raw_bytes(self):
        context = self.admit()
        self.assertEqual(set(context), history.CONTEXT_KEYS)
        prefix = f".worker-current-restore-{self.guard_sha256}-"
        self.assertEqual(
            {key: path.name for key, path in context["historyPaths"].items()},
            {
                "guard": f"{prefix}guard.json",
                "priorHandoff": f"{prefix}prior-handoff.json",
                "priorAdmission": f"{prefix}prior-admission.json",
                "resetAdmission": f"{prefix}reset-admission.json",
                "resetIntent": f"{prefix}reset-intent.json",
                "resetComplete": f"{prefix}reset-complete.json",
                "restoreIntent": f"{prefix}restore-intent.json",
                "verifiedStorage": f"{prefix}verified-storage.json",
                "restoredHandoff": f"{prefix}restored-handoff.json",
                "failure": f"{prefix}failure.json",
                "completion": f"{prefix}completion.json",
            },
        )
        observed = history.archive_consumed_worker(context)
        self.assertEqual(observed["guard"], self.guard_sha256)
        self.assertEqual(observed["priorHandoff"], self.prior_sha256)
        self.assertEqual(context["historyPaths"]["guard"].read_bytes(), self.guard_raw)
        self.assertEqual(
            context["historyPaths"]["priorHandoff"].read_bytes(), self.prior_raw
        )
        self.assertEqual(history.archive_consumed_worker(self.admit()), observed)

    # reject a caller digest that differs from the actual guard
    def test_admission_rejects_wrong_guard_digest(self):
        with self.assertRaisesRegex(history.HistoryError, "guard sha256 differs"):
            history.admit_consumed_worker(
                self.fixture_root,
                self.marker,
                self.marker_sha256,
                self.target_volume,
                "0" * 64,
                self.prior_sha256,
            )

    # reject archived evidence that no longer matches exact original bytes
    def test_admission_rejects_tampered_guard_archive(self):
        context = self.admit()
        history.archive_consumed_worker(context)
        write_private(context["historyPaths"]["guard"], {"tampered": True})
        with self.assertRaisesRegex(
            history.HistoryError, "archived guard bytes differ"
        ):
            self.admit()

    # archive both fixed admissions and forbid automatic reset replay
    def test_reset_intent_archives_admissions_and_rejects_replay(self):
        context = self.admit()
        prior_admission_raw = (self.fixture_root / history.ADMISSION_NAME).read_bytes()
        reset_admission_raw = (
            self.fixture_root / history.RESET_ADMISSION_NAME
        ).read_bytes()
        history.record_reset_intent(
            context,
            self.reset_admission_sha256,
            {"containersRemoved": True},
            {"targetVolumeState": "present-consumed"},
            self.producer_sources,
        )
        admitted = self.admit()
        self.assertEqual(admitted["historyState"], "reset-intent-recorded")
        intent, _, _ = history.read_private_json_raw(
            admitted["historyPaths"]["resetIntent"], "reset intent"
        )
        self.assertEqual(
            intent["contractVersion"], history.SOURCE_CONTRACTS["reset-intent"][2]
        )
        self.assertIn(
            "native-benchmark-retention-extension.py",
            intent["producerSourceSha256s"],
        )
        self.assertEqual(
            admitted["historyPaths"]["priorAdmission"].read_bytes(),
            prior_admission_raw,
        )
        self.assertEqual(
            admitted["historyPaths"]["resetAdmission"].read_bytes(),
            reset_admission_raw,
        )
        with self.assertRaisesRegex(history.HistoryError, "untouched guarded history"):
            history.record_reset_intent(
                admitted,
                self.reset_admission_sha256,
                {"containersRemoved": True},
                {"targetVolumeState": "present-consumed"},
                self.producer_sources,
            )

    # refuse a reset history whose exact predecessor archive was removed
    def test_reset_history_requires_both_predecessor_archives(self):
        context = self.admit()
        history.record_reset_intent(
            context,
            self.reset_admission_sha256,
            {"containersRemoved": True},
            {"targetVolumeState": "present-consumed"},
            self.producer_sources,
        )
        context["historyPaths"]["guard"].unlink()
        with self.assertRaisesRegex(history.HistoryError, "predecessor archives"):
            self.admit()

    # leave the guard intact while reset completion is unavailable
    def test_incomplete_reset_cannot_record_restore_or_clear_guard(self):
        context = self.admit()
        history.record_reset_intent(
            context,
            self.reset_admission_sha256,
            {"containersRemoved": True},
            {"targetVolumeState": "present-consumed"},
            self.producer_sources,
        )
        context = self.admit()
        with self.assertRaisesRegex(history.HistoryError, "completion is unavailable"):
            history.require_reset_complete(context, self.producer_sources)
        with self.assertRaisesRegex(
            history.HistoryError, "requires unarchived storage seal"
        ):
            history.record_verified_restore(
                context, self.restored_handoff(), self.producer_sources
            )
        self.assertEqual(
            (self.fixture_root / history.GUARD_NAME).read_bytes(), self.guard_raw
        )

    # bind reset completion to both intent and producer source bytes
    def test_reset_completion_rejects_changed_producer_bundle(self):
        _, complete_sha256, context = self.complete_reset()
        payload, observed_sha256 = history.require_reset_complete(
            context, self.producer_sources
        )
        self.assertEqual(observed_sha256, complete_sha256)
        self.assertTrue(payload["resetResult"]["targetEmpty"])
        changed_sources = dict(self.producer_sources)
        changed_sources[history.PRODUCER_SOURCE_NAMES[0]] = "0" * 64
        with self.assertRaisesRegex(history.HistoryError, "source bundle changed"):
            history.require_reset_complete(context, changed_sources)

    # freeze exact fresh admission bytes and prohibit restore command re-entry
    def test_restore_intent_is_durable_exact_and_non_replayable(self):
        _, _, context = self.complete_reset()
        with self.assertRaisesRegex(history.HistoryError, "not fresh and exact"):
            history.record_restore_intent(
                context,
                self.prior_admission_sha256,
                {"targetEmpty": True},
                {"containersAbsent": True},
                self.producer_sources,
            )
        intended = self.intend_restore(context)
        self.assertEqual(intended["historyState"], "restore-intent-recorded")
        receipt, raw, receipt_sha256 = history.read_private_json_raw(
            intended["historyPaths"]["restoreIntent"], "restore intent"
        )
        self.assertEqual(receipt_sha256, intended["restoreIntentSha256"])
        self.assertEqual(
            history.decode_restore_admission(receipt["postResetAdmissionRawBase64"]),
            self.post_reset_admission_raw,
        )
        self.assertLess(len(raw), history.MAX_ARTIFACT_BYTES)
        with self.assertRaisesRegex(history.HistoryError, "bound to restore intent"):
            history.require_reset_complete(intended, self.producer_sources)
        with self.assertRaisesRegex(history.HistoryError, "unentered completed reset"):
            history.record_restore_intent(
                intended,
                self.post_reset_admission_sha256,
                {"targetEmpty": True},
                {"containersAbsent": True},
                self.producer_sources,
            )
        history.record_consumed_failure(
            intended, {"stage": "credential-create", "detail": "interrupted"}
        )
        failed = self.admit()
        failure, _, _ = history.read_private_json_raw(
            failed["historyPaths"]["failure"], "consumed restore failure"
        )
        self.assertEqual(
            failure["restoreIntentSha256"], intended["restoreIntentSha256"]
        )

    # reject fixed admission drift after exact raw bytes enter restore intent
    def test_restore_intent_rejects_post_reset_admission_drift(self):
        _, _, context = self.complete_reset()
        self.intend_restore(context)
        write_private(
            self.fixture_root / history.ADMISSION_NAME,
            {**self.post_reset_admission, "capturedAt": "2026-01-02T12:01:00Z"},
        )
        with self.assertRaisesRegex(
            history.HistoryError, "restore intent values differ"
        ):
            self.admit()

    # retain failure without touching prior fixed restore-failure evidence
    def test_failure_is_create_once_and_blocks_reset_retry(self):
        fixed_failure = self.fixture_root / ".restore-failure.json"
        fixed_raw, _ = write_private(
            fixed_failure,
            {"kind": "weather-native-rust-rewrite-restore-failure", "stage": "old"},
        )
        context = self.admit()
        intent_sha256 = history.record_reset_intent(
            context,
            self.reset_admission_sha256,
            {"containersRemoved": True},
            {"targetVolumeState": "present-consumed"},
            self.producer_sources,
        )
        context = self.admit()
        failure_sha256 = history.record_consumed_failure(
            context, {"stage": "pgdata-reset", "detail": "interrupted"}
        )
        failed = self.admit()
        self.assertEqual(failed["historyState"], "failure-recorded")
        self.assertEqual(failed["failureSha256"], failure_sha256)
        self.assertEqual(fixed_failure.read_bytes(), fixed_raw)
        with self.assertRaisesRegex(history.HistoryError, "pending reset intent"):
            history.record_reset_complete(failed, intent_sha256, {"targetEmpty": True})
        with self.assertRaisesRegex(history.HistoryError, "unfinished intended reset"):
            history.record_consumed_failure(failed, {"detail": "retry"})

    # block restore retry after failure when no verified archive exists
    def test_failure_after_reset_blocks_restore_recording_and_finalization(self):
        _, _, context = self.complete_reset()
        history.record_consumed_failure(
            context, {"stage": "archive-restore", "detail": "verification failed"}
        )
        failed = self.admit()
        with self.assertRaisesRegex(
            history.HistoryError, "blocked by retained failure"
        ):
            history.require_reset_complete(failed, self.producer_sources)
        with self.assertRaisesRegex(
            history.HistoryError, "blocked by retained failure"
        ):
            history.record_verified_restore(
                failed, self.restored_handoff(), self.producer_sources
            )
        with self.assertRaisesRegex(history.HistoryError, "seal is unavailable"):
            history.finalize_verified_restore(
                failed, self.detached_storage_proof(), self.producer_sources
            )

    # archive the restored handoff without replacing current root authority
    def test_record_verified_restore_archives_before_root_replacement(self):
        _, _, context = self.complete_reset()
        context = self.intend_restore(context)
        restored = self.restored_handoff()
        context, _, seal_sha256 = self.seal_storage(context, restored)
        self.assertEqual(context["verifiedStorageSha256"], seal_sha256)
        self.assertEqual(context["historyState"], "verified-storage-recorded")
        self.assertFalse(context["historyPaths"]["restoredHandoff"].exists())
        sealed_handoff, sealed_raw, sealed_handoff_sha256 = (
            history.read_verified_handoff(context, self.producer_sources)
        )
        self.assertEqual(sealed_handoff, restored)
        self.assertEqual(sealed_raw, encode(restored))
        self.assertEqual(sealed_handoff_sha256, digest(encode(restored)))
        with self.assertRaisesRegex(history.HistoryError, "unsealed restore intent"):
            history.record_verified_storage(
                context, restored, self.detached_storage_proof(), self.producer_sources
            )
        restored_sha256 = history.record_verified_restore(
            context, restored, self.producer_sources
        )
        admitted = self.admit()
        self.assertEqual(admitted["historyState"], "restored-handoff-archived")
        self.assertEqual(admitted["rootHandoffState"], "prior")
        self.assertEqual(
            (self.fixture_root / history.HANDOFF_NAME).read_bytes(), self.prior_raw
        )
        self.assertEqual(
            digest(admitted["historyPaths"]["restoredHandoff"].read_bytes()),
            restored_sha256,
        )
        with self.assertRaisesRegex(history.HistoryError, "unarchived storage seal"):
            history.record_verified_restore(admitted, restored, self.producer_sources)

    # complete exact replacement and clear the guard only after terminal receipt
    def test_finalize_installs_exact_archive_and_clears_guard_last(self):
        _, _, context = self.complete_reset()
        context = self.intend_restore(context)
        restored = self.restored_handoff()
        context, proof, _ = self.seal_storage(context, restored)
        restored_sha256 = history.record_verified_restore(
            context, restored, self.producer_sources
        )
        completion, completion_sha256 = history.finalize_verified_restore(
            self.admit(), proof, self.producer_sources
        )
        restored_raw = encode(restored)
        self.assertEqual(
            (self.fixture_root / history.HANDOFF_NAME).read_bytes(), restored_raw
        )
        self.assertEqual(completion["restoredHandoffSha256"], restored_sha256)
        self.assertEqual(
            digest(
                history.history_paths(self.fixture_root, self.guard_sha256)[
                    "completion"
                ].read_bytes()
            ),
            completion_sha256,
        )
        self.assertFalse((self.fixture_root / history.GUARD_NAME).exists())

    # recover a seal-only crash by archiving only its exact embedded handoff
    def test_finalize_recovers_seal_only_missing_raw_archive(self):
        _, _, context = self.complete_reset()
        context = self.intend_restore(context)
        restored = self.restored_handoff()
        context, proof, seal_sha256 = self.seal_storage(context, restored)
        completion, _ = history.finalize_verified_restore(
            context, proof, self.producer_sources
        )
        paths = history.history_paths(self.fixture_root, self.guard_sha256)
        self.assertEqual(paths["restoredHandoff"].read_bytes(), encode(restored))
        self.assertEqual(completion["verifiedStorageSha256"], seal_sha256)
        self.assertFalse((self.fixture_root / history.GUARD_NAME).exists())

    # require the exact live proof before seal-only recovery mutates history
    def test_finalize_rejects_live_storage_proof_drift_before_archive(self):
        _, _, context = self.complete_reset()
        context = self.intend_restore(context)
        context, proof, _ = self.seal_storage(context)
        changed = {**proof, "entryCount": proof["entryCount"] + 1}
        changed["planSha256"] = history.compact_json_sha256(
            {key: value for key, value in changed.items() if key != "planSha256"}
        )
        with self.assertRaisesRegex(
            history.HistoryError, "live detached storage proof"
        ):
            history.finalize_verified_restore(context, changed, self.producer_sources)
        self.assertFalse(context["historyPaths"]["restoredHandoff"].exists())
        self.assertTrue((self.fixture_root / history.GUARD_NAME).exists())

    # allow explicit seal-only finalization after a retained failure
    def test_finalize_recovers_seal_only_failure(self):
        _, _, context = self.complete_reset()
        context = self.intend_restore(context)
        restored = self.restored_handoff()
        context, proof, seal_sha256 = self.seal_storage(context, restored)
        history.record_consumed_failure(
            context, {"stage": "handoff-archive", "detail": "interrupted"}
        )
        failed = self.admit()
        self.assertEqual(failed["historyState"], "failure-recorded")
        self.assertIsNone(failed["restoredHandoffSha256"])
        completion, _ = history.finalize_verified_restore(
            failed, proof, self.producer_sources
        )
        self.assertEqual(completion["verifiedStorageSha256"], seal_sha256)
        self.assertFalse((self.fixture_root / history.GUARD_NAME).exists())

    # recover finalization after root replacement and completion persistence
    def test_finalize_recovers_after_completion_before_guard_clear(self):
        _, _, context = self.complete_reset()
        context = self.intend_restore(context)
        context, proof, _ = self.seal_storage(context)
        history.record_verified_restore(
            context, self.restored_handoff(), self.producer_sources
        )
        with (
            patch.object(
                history,
                "unlink_exact_raw",
                side_effect=history.HistoryError("simulated guard clear crash"),
            ),
            self.assertRaisesRegex(history.HistoryError, "simulated"),
        ):
            history.finalize_verified_restore(
                self.admit(), proof, self.producer_sources
            )
        recovered = self.admit()
        self.assertEqual(recovered["historyState"], "completion-recorded")
        self.assertEqual(recovered["rootHandoffState"], "restored")
        completion, completion_sha256 = history.finalize_verified_restore(
            recovered, proof, self.producer_sources
        )
        self.assertEqual(
            completion["restoredHandoffSha256"], digest(encode(self.restored_handoff()))
        )
        self.assertEqual(
            completion_sha256,
            digest(recovered["historyPaths"]["completion"].read_bytes()),
        )
        self.assertFalse((self.fixture_root / history.GUARD_NAME).exists())

    # recover finalization after root replacement but before terminal receipt
    def test_finalize_recovers_after_root_replacement_before_completion(self):
        _, _, context = self.complete_reset()
        context = self.intend_restore(context)
        context, proof, _ = self.seal_storage(context)
        history.record_verified_restore(
            context, self.restored_handoff(), self.producer_sources
        )
        archived = context["historyPaths"]["restoredHandoff"].read_bytes()
        write_private(self.fixture_root / history.HANDOFF_NAME, archived)
        recovered = self.admit()
        self.assertEqual(recovered["historyState"], "restored-handoff-installed")
        completion, _ = history.finalize_verified_restore(
            recovered, proof, self.producer_sources
        )
        self.assertEqual(completion["restoredHandoffSha256"], digest(archived))
        self.assertFalse((self.fixture_root / history.GUARD_NAME).exists())

    # permit only explicit finalization when failure follows verified archival
    def test_failure_after_verified_archive_allows_only_finalization(self):
        _, _, context = self.complete_reset()
        context = self.intend_restore(context)
        restored = self.restored_handoff()
        context, proof, _ = self.seal_storage(context, restored)
        history.record_verified_restore(context, restored, self.producer_sources)
        context = self.admit()
        history.record_consumed_failure(
            context, {"stage": "handoff-install", "detail": "interrupted"}
        )
        failed = self.admit()
        self.assertEqual(failed["historyState"], "failure-recorded")
        with self.assertRaisesRegex(
            history.HistoryError, "blocked by retained failure"
        ):
            history.record_verified_restore(failed, restored, self.producer_sources)
        completion, _ = history.finalize_verified_restore(
            failed, proof, self.producer_sources
        )
        self.assertEqual(completion["restoredHandoffSha256"], digest(encode(restored)))
        self.assertFalse((self.fixture_root / history.GUARD_NAME).exists())

    # reject replacement with a different dataset identity
    def test_verified_restore_rejects_immutable_identity_change(self):
        _, _, context = self.complete_reset()
        context = self.intend_restore(context)
        restored = self.restored_handoff()
        restored["sampleHash"] = "0" * 32
        with self.assertRaisesRegex(history.HistoryError, "immutable identity differs"):
            history.record_verified_storage(
                context, restored, self.detached_storage_proof(), self.producer_sources
            )

    # reject verified output produced under any admission except frozen restore intent
    def test_verified_restore_rejects_other_fresh_admission(self):
        _, _, context = self.complete_reset()
        context = self.intend_restore(context)
        restored = self.restored_handoff()
        restored["admissionReceiptSha256"] = "e" * 64
        with self.assertRaisesRegex(
            history.HistoryError, "admission differs from intent"
        ):
            history.record_verified_storage(
                context, restored, self.detached_storage_proof(), self.producer_sources
            )


# run the focused suite directly
if __name__ == "__main__":
    unittest.main()
