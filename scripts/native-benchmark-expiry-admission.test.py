import hashlib
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

SCRIPT = Path(__file__).with_name("native-benchmark-expiry-admission.py")
SPEC = importlib.util.spec_from_file_location("native_expiry_admission", SCRIPT)
expiry = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(expiry)
STORAGE_SPEC = importlib.util.spec_from_file_location(
    "native_expiry_storage", SCRIPT.with_name("native-benchmark-storage-admission.py")
)
storage = importlib.util.module_from_spec(STORAGE_SPEC)
STORAGE_SPEC.loader.exec_module(storage)


# model one decoded kernel mount record without accessing host mounts
def mount(device, root, point, fstype="ext4"):
    return SimpleNamespace(
        device=device, root=root, mountpoint=str(point), filesystem_type=fstype
    )


# return a controlled command response
def command_result(stdout=""):
    return subprocess.CompletedProcess([], 0, stdout=stdout.encode(), stderr=b"")


class ExpiryAdmissionRegression(unittest.TestCase):
    # construct an exact historical storage approval
    def approval(self):
        marker = storage.fixture_contract("rust-rewrite-0123456789abcdef")
        approval = {
            "schemaVersion": 1,
            "kind": "weather-native-rust-rewrite-storage-approval",
            "approvalAuthority": "ansel",
            "fixtureId": marker["fixtureId"],
            "fixtureRoot": marker["fixtureRoot"],
            "copyBytes": 8 * storage.GIB,
            "backingBytes": 13 * storage.GIB,
            "otherPeakBytes": storage.GIB,
            "maxAdditionalBytes": storage.MAX_ADDITIONAL_BYTES,
            "rootReserveBytes": storage.ROOT_RESERVE_BYTES,
            "innerReserveBytes": storage.INNER_RESERVE_BYTES,
            "retentionSeconds": storage.RETENTION_SECONDS,
            "rootFilesystemSource": "/dev/example",
            "rootFilesystemUuid": "root-uuid",
            "approvedAt": "2026-11-26T10:00:00Z",
            "expiresAt": "2026-11-27T10:00:00Z",
        }
        return marker, approval

    # refuse custody before expiry or with changed original cap
    def test_historical_approval_requires_expiry_and_exact_original_cap(self):
        marker, approval = self.approval()
        before = datetime(2026, 11, 27, 9, 59, 59, tzinfo=timezone.utc)
        boundary = datetime(2026, 11, 27, 10, 0, 0, tzinfo=timezone.utc)
        with self.assertRaisesRegex(expiry.ExpiryError, "has not expired"):
            expiry.validate_fixture_approval(storage, approval, marker, before, True)
        plan = expiry.validate_fixture_approval(
            storage, approval, marker, boundary, True
        )
        self.assertEqual(plan["copyBytes"], approval["copyBytes"])
        with self.assertRaisesRegex(RuntimeError, "maxAdditionalBytes"):
            expiry.validate_fixture_approval(
                storage,
                {**approval, "maxAdditionalBytes": 21 * storage.GIB},
                marker,
                boundary,
                True,
            )

    # resolve the actual sidecar bytes and refuse disposition before the extended deadline
    def test_extension_retention_prevents_original_expiry_disposition(self):
        marker, approval = self.approval()
        opened = storage.parse_rfc3339(approval["approvedAt"], "approvedAt")
        original = storage.parse_rfc3339(approval["expiresAt"], "expiresAt")
        marker_sha, approval_sha = "a" * 64, "b" * 64
        extended = original + timedelta(hours=48)
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            runtime = base / f"weather-native-benchmark-{marker['fixtureId']}"
            runtime.mkdir(mode=0o700)
            sidecar = {
                "schemaVersion": 1,
                "kind": "weather-native-rust-rewrite-retention-extension",
                "approvalAuthority": "ansel",
                "fixtureId": marker["fixtureId"],
                "fixtureRoot": marker["fixtureRoot"],
                "markerSha256": marker_sha,
                "previousApprovedCapSha256": approval_sha,
                "previousExpiresAt": original.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "approvedAt": (original - timedelta(hours=1)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
                "expiresAt": extended.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "extensionSeconds": 172800,
                "storageChange": "retention-only-no-growth",
                "expiryTimerName": f"weather-native-fixture-expiry-{marker['fixtureId']}-extension48h.timer",
            }
            path = runtime / "retention-extension.json"
            raw = (
                json.dumps(sidecar, sort_keys=True, separators=(",", ":")) + "\n"
            ).encode()
            path.write_bytes(raw)
            path.chmod(0o600)
            effective, retained = storage.retention_extension.read_retention_authority(
                marker["fixtureId"],
                Path(marker["fixtureRoot"]),
                marker_sha,
                approval_sha,
                opened,
                original,
                runtime_base=base,
                authority_owner=(os.getuid(), os.getgid()),
            )
            self.assertEqual((effective, retained), (extended, raw))
            with self.assertRaisesRegex(expiry.ExpiryError, "has not expired"):
                expiry.validate_fixture_approval(
                    storage, approval, marker, original, True, effective
                )
            self.assertEqual(
                expiry.validate_fixture_approval(
                    storage, approval, marker, extended, True, effective
                )["copyBytes"],
                approval["copyBytes"],
            )

    # permit detached pre-expiry inspection/capture, but never disposition verification
    def test_preexpiry_observation_is_nonauthorizing(self):
        marker, approval = self.approval()
        before = datetime(2026, 11, 27, 9, 0, tzinfo=timezone.utc)
        plan = expiry.validate_fixture_approval(
            storage, approval, marker, before, False
        )
        self.assertEqual(plan["copyBytes"], approval["copyBytes"])
        with self.assertRaisesRegex(expiry.ExpiryError, "has not expired"):
            expiry.validate_fixture_approval(storage, approval, marker, before, True)
        with self.assertRaisesRegex(expiry.ExpiryError, "has not started"):
            expiry.validate_fixture_approval(
                storage,
                approval,
                marker,
                datetime(2026, 11, 26, 9, 0, tzinfo=timezone.utc),
                False,
            )

    # validate a consumed guard predecessor or a durably verified root replacement
    def test_handoff_guard_binding_allows_only_admitted_prior_or_replacement(self):
        marker, approval = self.approval()
        volume = marker["volumeNamespacePrefix"] + "slot-01"
        previous, new, guard_sha = "1" * 64, "2" * 64, "3" * 64
        admission, approval_sha, archive_sha = "4" * 64, "5" * 64, "6" * 64
        handoff = {
            "volumeName": volume,
            "admissionReceiptSha256": admission,
            "approvedCapSha256": approval_sha,
            "approvedCapExpiresAt": approval["expiresAt"],
            "sourceArchiveCiphertextSha256": archive_sha,
        }
        history = MagicMock()
        history.VOLUME_SUFFIXES = tuple(f"slot-{i:02}" for i in range(1, 6))
        context = {
            "guardSha256": guard_sha,
            "priorHandoffSha256": previous,
            "rootHandoffState": "prior",
            "restoredHandoffSha256": None,
        }
        history.admit_consumed_worker.return_value = context
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / storage.WORKER_RESTORE_GUARD_NAME).touch()

            # provide only exact raw mock guard and handoff reads
            def read(path, _description):
                if path.name == storage.WORKER_RESTORE_GUARD_NAME:
                    return {"restoreHandoffSha256": previous}, b"guard", guard_sha
                return handoff, b"handoff", previous

            history.read_private_json_raw.side_effect = read
            proof = expiry.observe_handoff(
                root,
                marker,
                "7" * 64,
                admission,
                approval_sha,
                approval["expiresAt"],
                archive_sha,
                storage,
                history,
            )
            self.assertEqual(proof["rootHandoffSha256"], previous)
            self.assertEqual(proof["guardPredecessorSha256"], previous)
            context["rootHandoffState"] = "restored"
            context["restoredHandoffSha256"] = new
            with self.assertRaisesRegex(
                expiry.ExpiryError, "replacement handoff differs"
            ):
                expiry.observe_handoff(
                    root,
                    marker,
                    "7" * 64,
                    admission,
                    approval_sha,
                    approval["expiresAt"],
                    archive_sha,
                    storage,
                    history,
                )

            # accept the still-guarded current root only when history admitted its exact new bytes
            def read_restored(path, _description):
                if path.name == storage.WORKER_RESTORE_GUARD_NAME:
                    return {"restoreHandoffSha256": previous}, b"guard", guard_sha
                return handoff, b"fresh", new

            history.read_private_json_raw.side_effect = read_restored
            proof = expiry.observe_handoff(
                root,
                marker,
                "7" * 64,
                admission,
                approval_sha,
                approval["expiresAt"],
                archive_sha,
                storage,
                history,
            )
            self.assertEqual(proof["rootHandoffSha256"], new)

    # verify the known mount and reject alternate views and nested mounts
    def test_mount_boundary_rejects_nested_and_external_aliases(self):
        root = Path("/var/lib/weather-native-benchmark/rust-rewrite-0123456789abcdef")
        mounted = root / "mnt"
        host = mount("8:1", "/", "/")
        fixture = mount("7:1", "/", mounted)
        unrelated = mount("8:1", "/other", "/unrelated")
        expiry.prove_mount_boundaries(
            root, mounted, [host, fixture, unrelated], host, fixture
        )
        bad = (
            mount("7:1", "/docker-volumes", "/external-loop-bind"),
            mount("8:1", str(root), "/external-outer-bind"),
            mount("8:1", "/", "/root-alias"),
            mount("8:2", "/", mounted / "nested"),
            mount("8:2", "/", root / "history-mount"),
        )
        # reject each unsafe physical layout independently
        for record in bad:
            with self.subTest(record=record), self.assertRaises(expiry.ExpiryError):
                expiry.prove_mount_boundaries(
                    root, mounted, [host, fixture, record], host, fixture
                )

    # reject external or nested host views of the separately retained custody destination
    def test_mount_boundary_protects_destination_on_root_or_separate_filesystem(self):
        root = Path("/var/lib/weather-native-benchmark/rust-rewrite-0123456789abcdef")
        mounted = root / "mnt"
        dest = Path(
            "/var/lib/weather-native-benchmark-expiry-evidence/rust-rewrite-0123456789abcdef"
        )
        host = mount("8:1", "/", "/")
        fixture = mount("7:1", "/", mounted)
        expiry.prove_mount_boundaries(
            root, mounted, [host, fixture], host, fixture, dest, host
        )
        alias = mount("8:1", str(dest), "/outside-dest")
        with self.assertRaisesRegex(expiry.ExpiryError, "alternate mount view"):
            expiry.prove_mount_boundaries(
                root, mounted, [host, fixture, alias], host, fixture, dest, host
            )
        separate = mount("8:2", "/", dest.parent)
        expiry.prove_mount_boundaries(
            root, mounted, [host, fixture, separate], host, fixture, dest, separate
        )
        # reject a second mount of the destination filesystem or a nested unrelated mount
        for record in (
            mount("8:2", "/" + dest.name, "/outside-dest"),
            mount("8:3", "/", dest / "nested"),
        ):
            with self.subTest(record=record), self.assertRaises(expiry.ExpiryError):
                expiry.prove_mount_boundaries(
                    root,
                    mounted,
                    [host, fixture, separate, record],
                    host,
                    fixture,
                    dest,
                    separate,
                )

    # bind exactly the selected prior mount and retained approval identities
    def test_prior_admission_rejects_changed_mount_and_approval(self):
        marker, approval = self.approval()
        actual = {
            "rootMount": {"source": "/dev/example"},
            "fixtureMount": {"source": "/dev/loop1"},
            "fixtureLoop": {"device": "/dev/loop1"},
            "sourceArchive": {"sha256": "a" * 64},
        }
        prior = {
            "receiptVersion": "weather-native-benchmark-storage/v1",
            "phase": "actual-admission",
            **{
                key: marker[key]
                for key in (
                    "fixtureId",
                    "fixtureRoot",
                    "backingFile",
                    "mountpoint",
                    "volumeRoot",
                    "volumeNamespacePrefix",
                )
            },
            **{
                key: approval[key]
                for key in (
                    "copyBytes",
                    "backingBytes",
                    "otherPeakBytes",
                    "maxAdditionalBytes",
                    "rootReserveBytes",
                    "innerReserveBytes",
                )
            },
            "markerSha256": "b" * 64,
            "approvedCapSha256": "c" * 64,
            "approvedCapExpiresAt": approval["expiresAt"],
            "admissionReceiptPath": marker["fixtureRoot"] + "/.storage-admission.json",
            "markerPath": marker["fixtureRoot"] + "/.fixture-marker.json",
            "approvedCapPath": marker["fixtureRoot"] + "/.approved-cap.json",
            "rootFilesystem": actual["rootMount"],
            "fixtureFilesystem": actual["fixtureMount"],
            "loopBinding": actual["fixtureLoop"],
            "sourceArchiveSha256": actual["sourceArchive"]["sha256"],
            "admitted": True,
            "fixtureUseAuthorized": True,
            "allocationAuthorized": False,
            "capturedAt": "2026-11-26T12:00:00Z",
        }
        restore = SimpleNamespace(ADMISSION_KEYS=set(prior))
        expiry.validate_prior_admission(
            prior, marker, approval, "b" * 64, "c" * 64, actual, restore
        )
        # reject live identity drift or out-of-window predecessor
        for altered in (
            {**prior, "loopBinding": {"device": "/dev/loop2"}},
            {**prior, "approvedCapSha256": "d" * 64},
            {**prior, "capturedAt": approval["expiresAt"]},
        ):
            with self.subTest(altered=altered), self.assertRaises(expiry.ExpiryError):
                expiry.validate_prior_admission(
                    altered, marker, approval, "b" * 64, "c" * 64, actual, restore
                )

    # retain only exact five volumes and reject extra or missing fixture labels
    def test_volume_membership_rejects_extra_or_missing(self):
        marker, _ = self.approval()
        restore = MagicMock()
        restore.VOLUME_SUFFIXES = tuple(f"slot-{i:02}" for i in range(1, 6))
        expected = [
            marker["volumeNamespacePrefix"] + suffix
            for suffix in restore.VOLUME_SUFFIXES
        ]
        for listed in (
            expected[:-1],
            expected + ["unexpected"],
            expected + [expected[0]],
        ):
            with (
                self.subTest(listed=listed),
                self.assertRaisesRegex(expiry.ExpiryError, "membership"),
            ):
                expiry.observe_volumes(
                    marker,
                    restore,
                    MagicMock(return_value=command_result("\n".join(listed))),
                )
        restore.inspect_volume.assert_not_called()

    # reject an unlabeled detached named volume that aliases source or destination storage
    def test_foreign_detached_volume_aliases_are_rejected(self):
        marker, _ = self.approval()
        restore = MagicMock()
        restore.VOLUME_SUFFIXES = tuple(f"slot-{i:02}" for i in range(1, 6))
        names = [
            marker["volumeNamespacePrefix"] + suffix
            for suffix in restore.VOLUME_SUFFIXES
        ]
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / "fixture"
            dest = base / "custody"
            managed = base / "docker-managed"
            root.mkdir()
            dest.mkdir()
            managed.mkdir()
            marker["fixtureRoot"] = str(root)
            fixed_device = MagicMock()
            fixed_device.__str__.return_value = str(root)
            metadata = root.lstat()
            fixed_device.lstat.return_value = SimpleNamespace(
                **{
                    key: getattr(metadata, key)
                    for key in (
                        "st_dev",
                        "st_ino",
                        "st_mode",
                        "st_nlink",
                        "st_size",
                        "st_mtime_ns",
                        "st_ctime_ns",
                    )
                },
                st_uid=0,
                st_gid=0,
            )
            restore.inspect_volume.return_value = (fixed_device, {})
            alias = root

            # serve exact fixture and all-volume lists plus an unattached local bind
            def command(argv, **_kwargs):
                if argv[:3] == [expiry.DOCKER, "volume", "ls"]:
                    values = names if "--filter" in argv else [*names, "foreign-volume"]
                    return command_result("\n".join(values))
                self.assertEqual(
                    argv, [expiry.DOCKER, "volume", "inspect", "foreign-volume"]
                )
                import json

                return command_result(
                    json.dumps(
                        [
                            {
                                "Name": "foreign-volume",
                                "Driver": "local",
                                "Mountpoint": str(managed),
                                "Options": {
                                    "type": "none",
                                    "o": "bind",
                                    "device": str(alias),
                                },
                            }
                        ]
                    )
                )

            # detect either protected root before custody can proceed
            for candidate in (root, dest):
                alias = candidate
                with (
                    self.subTest(candidate=candidate),
                    self.assertRaisesRegex(
                        expiry.ExpiryError, "foreign detached volume aliases"
                    ),
                ):
                    expiry.observe_volumes(marker, restore, command, dest)

    # reject a live session before asking Docker or systemd
    def test_runtime_stops_before_probe_when_session_present(self):
        marker, _ = self.approval()
        with tempfile.TemporaryDirectory() as directory:
            reset = MagicMock()
            reset.RUNTIME_BASE = Path(directory)
            session = (
                reset.RUNTIME_BASE
                / ("weather-native-benchmark-" + marker["fixtureId"])
                / "node-api"
            )
            session.mkdir(parents=True)
            command = MagicMock()
            with self.assertRaisesRegex(expiry.ExpiryError, "session remains"):
                expiry.observe_runtime(marker, reset, command)
            command.assert_not_called()

    # require separate destination authority for capture and completion authority for verification
    def test_cli_modes_require_exact_nonmixed_authority(self):
        base = [
            "--fixture-id",
            "rust-rewrite-0123456789abcdef",
            "--marker-sha256",
            "a" * 64,
            "--approval-sha256",
            "b" * 64,
            "--storage-admission-sha256",
            "c" * 64,
            "--source-bundle-sha256",
            "d" * 64,
        ]
        dest = ["--destination-admission-sha256", "e" * 64]
        completion = ["--completion-sha256", "f" * 64]
        self.assertEqual(expiry.parse_args(["inspect", *base]).action, "inspect")
        self.assertEqual(expiry.parse_args(["capture", *base, *dest]).action, "capture")
        self.assertEqual(
            expiry.parse_args(["verify", *base, *dest, *completion]).action, "verify"
        )
        # reject absent or extra mutation authority per mode
        for argv in (
            ["inspect", *base, *dest],
            ["capture", *base],
            ["capture", *base, *dest, *completion],
            ["verify", *base, *dest],
        ):
            with (
                self.subTest(argv=argv[0]),
                self.assertRaisesRegex(expiry.ExpiryError, "authority differs"),
            ):
                expiry.parse_args(argv)

    # source bundle validation rejects drift before compiling any helper
    def test_source_bundle_requires_exact_hash(self):
        sources = {
            name: b'raise AssertionError("must not execute")\n'
            for name in expiry.SOURCE_NAMES
        }
        with (
            patch.object(expiry, "read_source_bundle", return_value=sources),
            self.assertRaisesRegex(expiry.ExpiryError, "bundle digest differs"),
        ):
            expiry.load_sources(Path("/unused"), "0" * 64)

    # keep the fixture lock alive through every custody revalidation
    def test_dispatch_holds_lock_and_revalidates_exact_source_and_physical_proof(self):
        fixture_id = "rust-rewrite-0123456789abcdef"
        sources = {name: name.encode() for name in expiry.SOURCE_NAMES}
        manifest = {
            name: hashlib.sha256(raw).hexdigest() for name, raw in sources.items()
        }
        args = SimpleNamespace(
            action="capture",
            fixture_id=fixture_id,
            source_bundle_sha256=expiry.digest(manifest),
            destination_admission_sha256="a" * 64,
        )
        custody, restore = MagicMock(), MagicMock()
        custody.COMPLETION_NAME = ".expiry-custody-completion.json"
        modules = {
            "native-benchmark-fixture-restore.py": restore,
            "native-benchmark-expiry-custody.py": custody,
            "native-benchmark-storage-admission.py": storage,
        }
        proof = {"stable": True}
        with tempfile.TemporaryDirectory() as directory:
            descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            restore.lock_consumed_fixture.return_value = descriptor

            # verify the descriptor remains open and the exact proof is reproduced
            def capture(
                _source, _destination, physical, _admission_sha, revalidate, _storage
            ):
                self.assertEqual(physical, proof)
                os.fstat(descriptor)
                self.assertEqual(revalidate("before-intent"), proof)
                self.assertEqual(revalidate("after-intent"), proof)
                self.assertEqual(revalidate("before-completion"), proof)
                return {
                    "completionSha256": "a" * 64,
                    "dispositionAuthorized": False,
                }, "a" * 64

            custody.capture_expiry_custody.side_effect = capture
            with (
                patch.object(expiry.os, "geteuid", return_value=0),
                patch.object(expiry, "parse_args", return_value=args),
                patch.object(expiry, "load_sources", return_value=(modules, manifest)),
                patch.object(expiry, "read_source_bundle", return_value=sources),
                patch.object(expiry, "observe_physical", return_value=proof) as observe,
                patch.object(expiry, "print", create=True, side_effect=BrokenPipeError),
            ):
                self.assertEqual(expiry.main([]), 0)
                self.assertEqual(observe.call_count, 4)
            with self.assertRaises(OSError):
                os.fstat(descriptor)

    # dispatch a read-only inspection without ever entering destination custody
    def test_inspect_dispatch_cannot_enter_custody(self):
        fixture_id = "rust-rewrite-0123456789abcdef"
        args = SimpleNamespace(
            action="inspect", fixture_id=fixture_id, source_bundle_sha256="a" * 64
        )
        restore, custody, storage_mock = MagicMock(), MagicMock(), MagicMock()
        modules = {
            "native-benchmark-fixture-restore.py": restore,
            "native-benchmark-expiry-custody.py": custody,
            "native-benchmark-storage-admission.py": storage_mock,
        }
        storage_mock.filesystem_space.return_value = {
            "availableBytes": 10,
            "totalBytes": 20,
        }
        with tempfile.TemporaryDirectory() as directory:
            descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            restore.lock_consumed_fixture.return_value = descriptor
            with (
                patch.object(expiry.os, "geteuid", return_value=0),
                patch.object(expiry, "parse_args", return_value=args),
                patch.object(expiry, "load_sources", return_value=(modules, {})),
                patch.object(expiry, "observe_physical", return_value={"stable": True}),
                patch.object(expiry, "print", create=True) as output,
            ):
                self.assertEqual(expiry.main([]), 0)
            self.assertIn('"dispositionAuthorized": false', output.call_args.args[0])
            custody.capture_expiry_custody.assert_not_called()
            custody.verify_expiry_custody.assert_not_called()
            with self.assertRaises(OSError):
                os.fstat(descriptor)

    # verify the source gate keeps the exact fixture lock while the caller consumes the proof
    def test_disposition_gate_is_read_only_and_retains_lock(self):
        fixture_id = "rust-rewrite-0123456789abcdef"
        args = SimpleNamespace(
            action="verify",
            fixture_id=fixture_id,
            destination_admission_sha256="a" * 64,
            completion_sha256="b" * 64,
        )
        restore, custody = MagicMock(), MagicMock()
        modules = {
            "native-benchmark-fixture-restore.py": restore,
            "native-benchmark-expiry-custody.py": custody,
            "native-benchmark-storage-admission.py": storage,
        }
        proof = {"stable": True}
        sources = {"fixed": b"source"}
        manifest = {"fixed": hashlib.sha256(sources["fixed"]).hexdigest()}
        custody.verify_expiry_custody.return_value = {"dispositionAuthorized": False}
        with tempfile.TemporaryDirectory() as directory:
            descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            restore.lock_consumed_fixture.return_value = descriptor
            with (
                patch.object(expiry, "read_source_bundle", return_value=sources),
                patch.object(expiry, "observe_physical", return_value=proof) as observe,
                expiry.verified_expiry_disposition_gate(
                    args, Path(directory), modules, manifest
                ) as result,
            ):
                self.assertFalse(result["dispositionAuthorized"])
                os.fstat(descriptor)
                self.assertEqual(observe.call_count, 2)
            with self.assertRaises(OSError):
                os.fstat(descriptor)
            custody.capture_expiry_custody.assert_not_called()

    # reject a producer digest mutation at the custody callback before observing physical state
    def test_dispatch_rejects_source_drift_and_releases_lock(self):
        fixture_id = "rust-rewrite-0123456789abcdef"
        args = SimpleNamespace(
            action="capture",
            fixture_id=fixture_id,
            source_bundle_sha256="a" * 64,
            destination_admission_sha256="b" * 64,
        )
        restore, custody = MagicMock(), MagicMock()
        modules = {
            "native-benchmark-fixture-restore.py": restore,
            "native-benchmark-expiry-custody.py": custody,
            "native-benchmark-storage-admission.py": storage,
        }
        with tempfile.TemporaryDirectory() as directory:
            descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            restore.lock_consumed_fixture.return_value = descriptor

            # request one read-only revalidation after the mocked source changes
            def capture(_source, _destination, _physical, _sha, revalidate, _storage):
                revalidate("before-intent")

            custody.capture_expiry_custody.side_effect = capture
            with (
                patch.object(expiry.os, "geteuid", return_value=0),
                patch.object(expiry, "parse_args", return_value=args),
                patch.object(
                    expiry, "load_sources", return_value=(modules, {"name": "old"})
                ),
                patch.object(
                    expiry, "read_source_bundle", return_value={"name": b"changed"}
                ),
                patch.object(expiry, "observe_physical", return_value={}) as observe,
                self.assertRaisesRegex(expiry.ExpiryError, "source changed"),
            ):
                expiry.main([])
            self.assertEqual(observe.call_count, 1)
            with self.assertRaises(OSError):
                os.fstat(descriptor)


# run the focused source-only regression suite
if __name__ == "__main__":
    unittest.main()
