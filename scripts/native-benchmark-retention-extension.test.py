import importlib.util
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

path = Path(__file__).with_name("native-benchmark-retention-extension.py")
spec = importlib.util.spec_from_file_location(
    "native_benchmark_retention_extension", path
)
retention = importlib.util.module_from_spec(spec)
spec.loader.exec_module(retention)

FIXTURE_ID = "rust-rewrite-d2f5a81e164c7b2e"
FIXTURE_ROOT = Path(f"/var/lib/weather-native-benchmark/{FIXTURE_ID}")
MARKER_SHA256 = "6b691d0542922d8376a3001a1616cf8c94564fe1948d05ea5cacf773201e6e1a"
APPROVAL_SHA256 = "5d34b0f010f90e7e07477ffb0f92e4da7be5b61175ee0889ffb57c24c3239ca7"
ORIGINAL_APPROVED_AT = datetime(2026, 11, 27, 16, 12, 17, tzinfo=timezone.utc)
EXTENSION_APPROVED_AT = datetime(2026, 11, 28, 15, 19, 41, tzinfo=timezone.utc)
ORIGINAL_EXPIRY = datetime(2026, 11, 28, 16, 12, 17, tzinfo=timezone.utc)
EXTENDED_EXPIRY = datetime(2026, 11, 30, 16, 12, 17, tzinfo=timezone.utc)


class RetentionExtensionRegression(unittest.TestCase):
    # create an isolated runtime hierarchy
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.runtime_base = Path(self.temporary.name)
        self.owner = (os.geteuid(), os.getegid())
        self.runtime_directory = (
            self.runtime_base / f"weather-native-benchmark-{FIXTURE_ID}"
        )

    # remove the isolated runtime hierarchy
    def tearDown(self):
        self.temporary.cleanup()

    # build the exact approved authority record
    def payload(self, **changes):
        payload = {
            "approvalAuthority": "ansel",
            "approvedAt": EXTENSION_APPROVED_AT.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "expiresAt": "2026-11-30T16:12:17Z",
            "expiryTimerName": (
                "weather-native-fixture-expiry-"
                "rust-rewrite-d2f5a81e164c7b2e-extension48h.timer"
            ),
            "extensionSeconds": 172800,
            "fixtureId": FIXTURE_ID,
            "fixtureRoot": str(FIXTURE_ROOT),
            "kind": "weather-native-rust-rewrite-retention-extension",
            "markerSha256": MARKER_SHA256,
            "previousApprovedCapSha256": APPROVAL_SHA256,
            "previousExpiresAt": "2026-11-28T16:12:17Z",
            "schemaVersion": 1,
            "storageChange": "retention-only-no-growth",
        }
        payload.update(changes)
        return payload

    # write one canonical private sidecar
    def write_sidecar(self, payload=None):
        self.runtime_directory.mkdir(mode=0o700)
        self.runtime_directory.chmod(0o700)
        sidecar = self.runtime_directory / "retention-extension.json"
        document = self.payload() if payload is None else payload
        sidecar.write_text(
            json.dumps(document, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
        sidecar.chmod(0o600)
        return sidecar

    # invoke the public contract with exact fixture identity
    def effective_expiry(
        self, *, approved_at=ORIGINAL_APPROVED_AT, authority_owner=None
    ):
        owner = self.owner if authority_owner is None else authority_owner
        return retention.effective_retention_expiry(
            FIXTURE_ID,
            FIXTURE_ROOT,
            MARKER_SHA256,
            APPROVAL_SHA256,
            approved_at,
            ORIGINAL_EXPIRY,
            runtime_base=self.runtime_base,
            authority_owner=owner,
        )

    # preserve original expiry when authority is absent
    def test_absent_sidecar_preserves_original_expiry(self):
        self.assertEqual(self.effective_expiry(), ORIGINAL_EXPIRY)
        self.runtime_directory.mkdir(mode=0o700)
        self.runtime_directory.chmod(0o700)
        self.assertEqual(self.effective_expiry(), ORIGINAL_EXPIRY)

    # accept only the exact approved extension
    def test_exact_sidecar_extends_expiry_by_48_hours(self):
        self.write_sidecar()
        result = self.effective_expiry()
        self.assertEqual(result, EXTENDED_EXPIRY)
        self.assertIs(result.tzinfo, timezone.utc)

    # reject sidecar approval outside the original window
    def test_stale_approval_is_rejected(self):
        stale = ORIGINAL_APPROVED_AT - timedelta(seconds=1)
        payload = self.payload(approvedAt=stale.strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.write_sidecar(payload)
        with self.assertRaisesRegex(retention.RetentionExtensionError, "24-hour"):
            self.effective_expiry()

    # require the caller's exact original cap duration
    def test_original_cap_window_must_be_exactly_24_hours(self):
        with self.assertRaisesRegex(retention.RetentionExtensionError, "24-hour"):
            self.effective_expiry(
                approved_at=ORIGINAL_APPROVED_AT + timedelta(seconds=1)
            )

    # reject every changed fixture or authority identity
    def test_changed_identity_and_authority_are_rejected(self):
        mutations = {
            "approvalAuthority": "automation",
            "expiryTimerName": "weather-native-fixture-expiry-other.timer",
            "fixtureId": "rust-rewrite-aaaaaaaaaaaaaaaa",
            "fixtureRoot": "/var/lib/weather-native-benchmark/other",
            "kind": "weather-native-retention-extension",
            "markerSha256": "0" * 64,
            "previousApprovedCapSha256": "1" * 64,
            "previousExpiresAt": "2026-11-28T16:12:16Z",
            "schemaVersion": 2,
        }
        for field, value in mutations.items():
            # isolate each authority mutation
            with self.subTest(field=field):
                self.write_sidecar(self.payload(**{field: value}))
                with self.assertRaisesRegex(
                    retention.RetentionExtensionError, "exact approved"
                ):
                    self.effective_expiry()
                (self.runtime_directory / "retention-extension.json").unlink()
                self.runtime_directory.rmdir()

    # reject duration changes independently of expiry changes
    def test_changed_duration_or_expiry_is_rejected(self):
        mutations = {
            "extensionSeconds": 172799,
            "expiresAt": "2026-11-30T16:12:16Z",
        }
        for field, value in mutations.items():
            # isolate each duration mutation
            with self.subTest(field=field):
                self.write_sidecar(self.payload(**{field: value}))
                with self.assertRaisesRegex(
                    retention.RetentionExtensionError, "exact approved"
                ):
                    self.effective_expiry()
                (self.runtime_directory / "retention-extension.json").unlink()
                self.runtime_directory.rmdir()

    # reject allocation authority and open schema growth
    def test_disk_policy_must_be_retention_only_and_closed(self):
        mutations = [
            self.payload(storageChange="retention-and-growth"),
            {**self.payload(), "additionalBytes": 0},
        ]
        for payload in mutations:
            # isolate each disk-policy mutation
            with self.subTest(keys=sorted(payload)):
                self.write_sidecar(payload)
                with self.assertRaises(retention.RetentionExtensionError):
                    self.effective_expiry()
                (self.runtime_directory / "retention-extension.json").unlink()
                self.runtime_directory.rmdir()

    # reject noncanonical json and ambiguous duplicate authority
    def test_sidecar_json_must_be_exact_and_canonical(self):
        sidecar = self.write_sidecar()
        sidecar.write_text(
            json.dumps(self.payload(), indent=2) + "\n", encoding="utf-8"
        )
        with self.assertRaisesRegex(retention.RetentionExtensionError, "canonical"):
            self.effective_expiry()
        duplicate = (
            json.dumps(self.payload(), sort_keys=True, separators=(",", ":"))[:-1]
            + ',"schemaVersion":1}\n'
        )
        sidecar.write_text(duplicate, encoding="utf-8")
        with self.assertRaisesRegex(retention.RetentionExtensionError, "repeats key"):
            self.effective_expiry()

    # reject json booleans where the schema requires integers
    def test_sidecar_json_types_are_exact(self):
        self.write_sidecar(self.payload(schemaVersion=True))
        with self.assertRaisesRegex(
            retention.RetentionExtensionError, "wrong JSON type"
        ):
            self.effective_expiry()

    # reject a sidecar symlink before reading its target
    def test_sidecar_symlink_is_rejected(self):
        target = self.runtime_base / "authority.json"
        target.write_text(
            json.dumps(self.payload(), sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
        target.chmod(0o600)
        self.runtime_directory.mkdir(mode=0o700)
        self.runtime_directory.chmod(0o700)
        (self.runtime_directory / "retention-extension.json").symlink_to(target)
        with self.assertRaisesRegex(retention.RetentionExtensionError, "regular file"):
            self.effective_expiry()

    # reject a runtime-directory symlink before traversal
    def test_runtime_directory_symlink_is_rejected(self):
        target = self.runtime_base / "other-runtime"
        target.mkdir(mode=0o700)
        target.chmod(0o700)
        self.runtime_directory.symlink_to(target, target_is_directory=True)
        with self.assertRaisesRegex(
            retention.RetentionExtensionError, "without symlinks"
        ):
            self.effective_expiry()

    # reject public directory or sidecar permissions
    def test_runtime_and_sidecar_permissions_must_be_private(self):
        sidecar = self.write_sidecar()
        self.runtime_directory.chmod(0o755)
        with self.assertRaisesRegex(retention.RetentionExtensionError, "0700"):
            self.effective_expiry()
        self.runtime_directory.chmod(0o700)
        sidecar.chmod(0o644)
        with self.assertRaisesRegex(retention.RetentionExtensionError, "0600"):
            self.effective_expiry()

    # reject a different authority owner
    def test_authority_owner_must_match_directory_and_file(self):
        self.write_sidecar()
        different_owner = (self.owner[0] + 1, self.owner[1])
        with self.assertRaisesRegex(
            retention.RetentionExtensionError, "authority owner"
        ):
            self.effective_expiry(authority_owner=different_owner)

    # reject a hard-linked authority file
    def test_sidecar_must_have_one_link(self):
        sidecar = self.write_sidecar()
        os.link(sidecar, self.runtime_base / "second-link.json")
        with self.assertRaisesRegex(
            retention.RetentionExtensionError, "exactly one link"
        ):
            self.effective_expiry()

    # require aware whole-second input datetimes
    def test_datetime_inputs_must_be_aware_and_canonical(self):
        with self.assertRaisesRegex(
            retention.RetentionExtensionError, "timezone-aware"
        ):
            self.effective_expiry(approved_at=ORIGINAL_APPROVED_AT.replace(tzinfo=None))
        with self.assertRaisesRegex(retention.RetentionExtensionError, "whole-second"):
            self.effective_expiry(
                approved_at=ORIGINAL_APPROVED_AT.replace(microsecond=1)
            )


if __name__ == "__main__":
    # run the narrow regression suite directly
    unittest.main()
