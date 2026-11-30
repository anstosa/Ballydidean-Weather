import fcntl
import hashlib
import importlib.util
import io
import json
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).with_name("native-benchmark-stage-helpers.py")
SPEC = importlib.util.spec_from_file_location("native_benchmark_stage_helpers", SCRIPT)
stage = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(stage)

FIXTURE_ID = "rust-rewrite-d2f5a81e164c7b2e"
PREDECESSOR = b"#!/usr/bin/env python3\n# predecessor node api\n"


# compute one test byte identity
def digest(raw):
    return hashlib.sha256(raw).hexdigest()


# encode one canonical test authority document
def canonical(value):
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode()


class HelperStageRegression(unittest.TestCase):
    # create one isolated fixture and runtime hierarchy
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        self.fixture_base = root / "fixtures"
        self.runtime_base = root / "run"
        self.fixture_base.mkdir(mode=0o700)
        self.runtime_base.mkdir(mode=0o700)
        self.fixture_root = self.fixture_base / FIXTURE_ID
        self.runtime_root = self.runtime_base / f"weather-native-benchmark-{FIXTURE_ID}"
        self.fixture_root.mkdir(mode=0o700)
        self.runtime_root.mkdir(mode=0o700)
        self.owner = (os.geteuid(), os.getegid())
        self.marker = b'{"kind":"fixture"}\n'
        self.cap = b'{"kind":"approved-cap"}\n'
        self.extension = b'{"kind":"retention-extension"}\n'
        self._write_private(self.fixture_root / ".fixture-marker.json", self.marker)
        self._write_private(self.fixture_root / ".approved-cap.json", self.cap)
        self._write_private(
            self.runtime_root / "retention-extension.json", self.extension
        )
        self._write_private(self.runtime_root / stage.NODE_API_NAME, PREDECESSOR)
        self.sources = {
            name: (
                f"#!/usr/bin/env python3\n# staged {name}\n".encode()
                if name.endswith(".py")
                else f"// staged {name}\n".encode()
            )
            for name in stage.SOURCE_NAMES
        }
        self.manifest = self._manifest()
        self.manifest_raw = canonical(self.manifest)

    # remove the isolated hierarchy
    def tearDown(self):
        self.temporary.cleanup()

    # write one exact private leaf
    def _write_private(self, path, raw):
        path.write_bytes(raw)
        path.chmod(0o600)

    # build one exact closed source authority
    def _manifest(self):
        return {
            "contractVersion": stage.CONTRACT_VERSION,
            "fixtureId": FIXTURE_ID,
            "fixtureRoot": str(self.fixture_root),
            "fixtureMarkerSha256": digest(self.marker),
            "approvedCapSha256": digest(self.cap),
            "retentionExtensionSha256": digest(self.extension),
            "predecessorNodeApiSha256": digest(PREDECESSOR),
            "nativePromotionAuthorized": False,
            "sources": {
                name: {"sha256": digest(raw), "size": len(raw)}
                for name, raw in self.sources.items()
            },
        }

    # serialize one strict uncompressed tar bundle
    def _bundle(self, *, sources=None, manifest_raw=None, omitted=(), extras=None):
        selected = self.sources if sources is None else sources
        manifest_bytes = self.manifest_raw if manifest_raw is None else manifest_raw
        members = {stage.BUNDLE_MANIFEST_NAME: manifest_bytes, **selected}
        # remove only explicitly selected adversarial members
        for name in omitted:
            members.pop(name, None)
        # add only explicitly selected adversarial members
        if extras:
            members.update(extras)
        output = io.BytesIO()
        with tarfile.open(
            fileobj=output, mode="w", format=tarfile.USTAR_FORMAT
        ) as archive:
            # emit each member as one ordinary regular file
            for name, raw in members.items():
                member = tarfile.TarInfo(name)
                member.size = len(raw)
                member.mode = 0o600
                archive.addfile(member, io.BytesIO(raw))
        return output.getvalue()

    # invoke the public owner with exact test authority
    def _stage(self, bundle=None, **changes):
        arguments = {
            "fixture_id": FIXTURE_ID,
            "fixture_marker_sha256": digest(self.marker),
            "approved_cap_sha256": digest(self.cap),
            "retention_extension_sha256": digest(self.extension),
            "predecessor_node_api_sha256": digest(PREDECESSOR),
            "retained_predecessor_sha256": digest(PREDECESSOR),
            "manifest_sha256": digest(self.manifest_raw),
            "fixture_base": self.fixture_base,
            "runtime_base": self.runtime_base,
            "authority_owner": self.owner,
        }
        arguments.update(changes)
        return stage.stage_helper_bundle(
            self._bundle() if bundle is None else bundle, **arguments
        )

    # construct a separately pinned successor without modifying the prior fixture authority
    def _successor(self, *, additional_change=None):
        prior = canonical(self._stage())
        sources = {
            **self.sources,
            stage.PARENT_SLICES_NAME: b"# corrected local parent-slice helper\n",
        }
        # optionally model another, unauthorized source change
        if additional_change is not None:
            sources[additional_change] = b"# unrelated source changed\n"
        manifest = {
            **self.manifest,
            "sources": {
                name: {"sha256": digest(raw), "size": len(raw)}
                for name, raw in sources.items()
            },
        }
        raw = canonical(manifest)
        return (
            prior,
            sources,
            self._bundle(sources=sources, manifest_raw=raw),
            digest(raw),
        )

    # advance only the parent helper and the published receipt
    def test_slice_successor_preserves_ancestry_and_exact_retry(self):
        prior, sources, bundle, manifest_sha = self._successor()
        args = {
            "manifest_sha256": manifest_sha,
            "prior_stage_result_sha256": digest(prior),
        }
        unrelated = self.runtime_root / stage.NODE_API_NAME
        original_inode = unrelated.stat().st_ino
        first = self._stage(bundle, **args)
        self.assertEqual(self._stage(bundle, **args), first)
        self.assertEqual(
            first["postStageSourceSha256"],
            {name: digest(raw) for name, raw in sources.items()},
        )
        self.assertFalse(first["nativePromotionAuthorized"])
        self.assertEqual(
            (self.runtime_root / stage.PARENT_STAGE_PREDECESSOR).read_bytes(), prior
        )
        self.assertEqual(
            (self.runtime_root / stage.STAGE_RESULT_NAME).read_bytes(), canonical(first)
        )
        self.assertEqual(unrelated.stat().st_ino, original_inode)

    # reject more than the single reviewed helper replacement
    def test_slice_successor_refuses_unrelated_new_source(self):
        prior, _, bundle, manifest_sha = self._successor(
            additional_change=stage.NODE_API_NAME
        )
        with self.assertRaisesRegex(stage.HelperStageError, "change only"):
            self._stage(
                bundle,
                manifest_sha256=manifest_sha,
                prior_stage_result_sha256=digest(prior),
            )
        self.assertEqual(
            (self.runtime_root / stage.STAGE_RESULT_NAME).read_bytes(), prior
        )
        self.assertFalse((self.runtime_root / stage.PARENT_STAGE_INTENT).exists())

    # retain archived proof bytes and their backing file through the helper transition
    def test_slice_successor_preserves_exact_retained_proofs(self):
        prior, _, bundle, manifest_sha = self._successor()
        name = "cold-proof-slot-01-1152.json"
        path = self.runtime_root / name
        raw = b"retained proof\n"
        self._write_private(path, raw)
        old_inode = path.stat().st_ino
        args = {
            "manifest_sha256": manifest_sha,
            "prior_stage_result_sha256": digest(prior),
        }
        with self.assertRaisesRegex(stage.HelperStageError, "proof set differs"):
            self._stage(bundle, **args)
        with self.assertRaisesRegex(stage.HelperStageError, "proof digest differs"):
            self._stage(bundle, **args, retained_proofs={name: "0" * 64})
        first = self._stage(bundle, **args, retained_proofs={name: digest(raw)})
        self.assertEqual(
            self._stage(bundle, **args, retained_proofs={name: digest(raw)}), first
        )
        self.assertEqual(path.read_bytes(), raw)
        self.assertEqual(path.stat().st_ino, old_inode)

    # refuse staging even if the previously preserved session directory is empty
    def test_slice_successor_refuses_preserved_session_directory(self):
        prior, _, bundle, manifest_sha = self._successor()
        (self.runtime_root / stage.SESSION_DIRECTORY_NAME).mkdir(mode=0o700)
        with self.assertRaisesRegex(stage.HelperStageError, "node-api must be absent"):
            self._stage(
                bundle,
                manifest_sha256=manifest_sha,
                prior_stage_result_sha256=digest(prior),
            )
        self.assertTrue((self.runtime_root / stage.SESSION_DIRECTORY_NAME).is_dir())
        self.assertEqual(
            (self.runtime_root / stage.STAGE_RESULT_NAME).read_bytes(), prior
        )

    # refuse a claimed lifecycle that has not yet created a session
    def test_slice_successor_refuses_owner_marker(self):
        prior, _, bundle, manifest_sha = self._successor()
        self._write_private(
            self.runtime_root / "node-api-owner-example.json", b"owner\n"
        )
        with self.assertRaisesRegex(stage.HelperStageError, "lifecycle ownership"):
            self._stage(
                bundle,
                manifest_sha256=manifest_sha,
                prior_stage_result_sha256=digest(prior),
            )
        self.assertEqual(
            (self.runtime_root / stage.STAGE_RESULT_NAME).read_bytes(), prior
        )

    # recover the same authorized stage without letting the prior command republish a receipt
    def test_slice_successor_resumes_after_unpublishing(self):
        prior, _, bundle, manifest_sha = self._successor()
        args = {
            "manifest_sha256": manifest_sha,
            "prior_stage_result_sha256": digest(prior),
        }
        with (
            patch.object(
                stage, "_rename_staged_leaf", side_effect=OSError("interrupted")
            ),
            self.assertRaisesRegex(OSError, "interrupted"),
        ):
            self._stage(bundle, **args)
        self.assertFalse((self.runtime_root / stage.STAGE_RESULT_NAME).exists())
        with self.assertRaisesRegex(
            stage.HelperStageError, "has a parent slice successor"
        ):
            self._stage()
        self.assertEqual(
            self._stage(bundle, **args)["bundleManifestSha256"], manifest_sha
        )

    # close the second interruption boundary after replacing bytes but before publishing
    def test_slice_successor_resumes_after_helper_replacement(self):
        prior, sources, bundle, manifest_sha = self._successor()
        args = {
            "manifest_sha256": manifest_sha,
            "prior_stage_result_sha256": digest(prior),
        }
        publish = stage._rename_staged_leaf

        # retain the new source but leave its receipt disabled
        def interrupted(runtime_fd, temporary, name):
            # interrupt only receipt publication
            if name == stage.STAGE_RESULT_NAME:
                raise OSError("interrupted")
            publish(runtime_fd, temporary, name)

        with (
            patch.object(stage, "_rename_staged_leaf", side_effect=interrupted),
            self.assertRaisesRegex(OSError, "interrupted"),
        ):
            self._stage(bundle, **args)
        self.assertFalse((self.runtime_root / stage.STAGE_RESULT_NAME).exists())
        self.assertEqual(
            (self.runtime_root / stage.PARENT_SLICES_NAME).read_bytes(),
            sources[stage.PARENT_SLICES_NAME],
        )
        self.assertEqual(
            self._stage(bundle, **args)["bundleManifestSha256"], manifest_sha
        )

    # verify a partial write never leaves a named leaf that blocks exact resume
    def test_slice_successor_discards_partial_writes_at_every_boundary(self):
        prior, _, bundle, manifest_sha = self._successor()
        args = {
            "manifest_sha256": manifest_sha,
            "prior_stage_result_sha256": digest(prior),
        }
        leaves = (
            (stage.PARENT_STAGE_PREDECESSOR, "prior stage result", True),
            (stage.PARENT_STAGE_INTENT, "parent slice stage intent", True),
            (stage.PARENT_SLICES_TEMP, "parent slice helper temporary", False),
            (stage.PARENT_STAGE_RESULT_TEMP, "successor stage result temporary", False),
        )
        write = stage._write_synced_private_leaf

        # interrupt one leaf after it holds a strict prefix
        def interrupted(descriptor, raw, owner, label, links):
            # allow publication of all earlier leaves
            if label != interrupted_label:
                return write(descriptor, raw, owner, label, links)
            self.assertEqual(os.fstat(descriptor).st_nlink, 0)
            self.assertEqual(os.write(descriptor, raw[:1]), 1)
            raise OSError("interrupted partial write")

        # advance the same exact stage through each partial write scenario
        for leaf, interrupted_label, prior_visible in leaves:
            with (
                self.subTest(leaf=leaf),
                patch.object(
                    stage, "_write_synced_private_leaf", side_effect=interrupted
                ),
            ):
                with self.assertRaisesRegex(stage.HelperStageError, interrupted_label):
                    self._stage(bundle, **args)
                self.assertFalse((self.runtime_root / leaf).exists())
                publication = self.runtime_root / stage.STAGE_RESULT_NAME
                # distinguish interruptions before and after receipt withdrawal
                if prior_visible:
                    self.assertEqual(publication.read_bytes(), prior)
                else:
                    self.assertFalse(publication.exists())
        self.assertEqual(
            self._stage(bundle, **args)["bundleManifestSha256"], manifest_sha
        )

    # stage all exact sources and preserve old alias files
    def test_exact_bundle_stages_without_native_promotion(self):
        aliases = {
            "storage-admission.py": b"old storage alias\n",
            "fixture-restore.py": b"old restore alias\n",
            "cold-proof.py": b"old cold alias\n",
        }
        # seed existing expiry-guard aliases
        for name, raw in aliases.items():
            self._write_private(self.runtime_root / name, raw)
        result = self._stage()
        self.assertEqual(result["status"], "staged-no-native-promotion")
        self.assertFalse(result["nativePromotionAuthorized"])
        self.assertEqual(result["predecessorNodeApiSha256"], digest(PREDECESSOR))
        # verify every source byte and private identity
        for name, raw in self.sources.items():
            path = self.runtime_root / name
            metadata = path.stat()
            self.assertEqual(path.read_bytes(), raw)
            self.assertEqual(metadata.st_mode & 0o777, 0o600)
            self.assertEqual(metadata.st_nlink, 1)
        # prove legacy aliases were outside the write set
        for name, raw in aliases.items():
            self.assertEqual((self.runtime_root / name).read_bytes(), raw)
        result_raw = (self.runtime_root / stage.STAGE_RESULT_NAME).read_bytes()
        self.assertEqual(result_raw, canonical(result))
        self.assertEqual(
            result["postStageSourceSha256"],
            {name: digest(raw) for name, raw in self.sources.items()},
        )

    # refuse any node-api byte outside the admitted transition
    def test_predecessor_drift_is_rejected_before_writes(self):
        self._write_private(self.runtime_root / stage.NODE_API_NAME, b"drift\n")
        with self.assertRaisesRegex(stage.HelperStageError, "predecessor differs"):
            self._stage()
        self.assertFalse(
            (self.runtime_root / "native-benchmark-cold-proof.py").exists()
        )

    # unrelated shared runtime sibling activity cannot invalidate a completed stage
    def test_shared_runtime_sibling_churn_preserves_success(self):
        close_base = stage._close_base

        # model another service creating an unrelated runtime directory
        def churn(path, descriptor, before, label):
            if path == self.runtime_base:
                (path / "unrelated-service").mkdir(mode=0o700)
            return close_base(path, descriptor, before, label)

        with patch.object(stage, "_close_base", side_effect=churn):
            result = self._stage()
        self.assertEqual(result["status"], "staged-no-native-promotion")
        self.assertTrue((self.runtime_base / "unrelated-service").is_dir())
        self.assertTrue((self.runtime_root / "helper-stage.json").is_file())

    # stable shared base identity still rejects path replacement
    def test_shared_runtime_base_replacement_is_rejected(self):
        descriptor, before = stage._open_base(self.runtime_base, "runtime_base")
        moved = self.runtime_base.with_name("run-old")
        self.runtime_base.rename(moved)
        self.runtime_base.mkdir(mode=0o700)
        with self.assertRaisesRegex(stage.HelperStageError, "changed during staging"):
            stage._close_base(self.runtime_base, descriptor, before, "runtime_base")

    # reject missing and hash-mismatched raw source bundles
    def test_missing_and_different_raw_bundle_are_rejected(self):
        missing = self._bundle(omitted=("native-benchmark-cold-proof.py",))
        with self.assertRaisesRegex(stage.HelperStageError, "membership differs"):
            self._stage(missing)
        changed = dict(self.sources)
        changed["native-benchmark-cold-proof.py"] = b"different raw source\n"
        with self.assertRaisesRegex(stage.HelperStageError, "differs from its claim"):
            self._stage(self._bundle(sources=changed))

    # reject extra, linked, and nested archive entries
    def test_tar_membership_and_type_are_closed(self):
        extra = self._bundle(extras={"unexpected.py": b"x\n"})
        with self.assertRaisesRegex(stage.HelperStageError, "membership differs"):
            self._stage(extra)
        output = io.BytesIO()
        with tarfile.open(
            fileobj=output, mode="w", format=tarfile.USTAR_FORMAT
        ) as archive:
            # reproduce all expected members except one linked source
            for name, raw in {
                stage.BUNDLE_MANIFEST_NAME: self.manifest_raw,
                **self.sources,
            }.items():
                member = tarfile.TarInfo(name)
                # turn one expected member into a symlink
                if name == "native-benchmark-cold-proof.py":
                    member.type = tarfile.SYMTYPE
                    member.linkname = stage.NODE_API_NAME
                    archive.addfile(member)
                else:
                    member.size = len(raw)
                    archive.addfile(member, io.BytesIO(raw))
        with self.assertRaisesRegex(stage.HelperStageError, "member .* differs"):
            self._stage(output.getvalue())

    # reject unsafe existing target modes and links
    def test_existing_target_link_and_mode_are_rejected(self):
        target = self.runtime_root / "native-benchmark-cold-proof.py"
        self._write_private(target, self.sources[target.name])
        target.chmod(0o644)
        with self.assertRaisesRegex(stage.HelperStageError, "0600 single-link"):
            self._stage()
        target.unlink()
        external = self.runtime_root / "external-source"
        self._write_private(external, self.sources[target.name])
        os.link(external, target)
        with self.assertRaisesRegex(stage.HelperStageError, "0600 single-link"):
            self._stage()

    # refuse staging while any node-api session entry exists
    def test_active_runtime_session_is_rejected(self):
        (self.runtime_root / stage.SESSION_DIRECTORY_NAME).mkdir(mode=0o700)
        with self.assertRaisesRegex(stage.HelperStageError, "node-api must be absent"):
            self._stage()
        self.assertEqual(
            (self.runtime_root / stage.NODE_API_NAME).read_bytes(), PREDECESSOR
        )

    # refuse staging while another fixture lifecycle owns the root lock
    def test_active_fixture_lock_is_rejected(self):
        descriptor = os.open(
            self.fixture_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        )
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(
                stage.HelperStageError, "fixture root is active"
            ):
                self._stage()
        finally:
            os.close(descriptor)

    # reject bytecode namespaces before any source write
    def test_runtime_bytecode_is_rejected(self):
        self._write_private(self.runtime_root / "stale.pyc", b"bytecode\n")
        with self.assertRaisesRegex(stage.HelperStageError, "bytecode must be absent"):
            self._stage()
        self.assertEqual(
            (self.runtime_root / stage.NODE_API_NAME).read_bytes(), PREDECESSOR
        )

    # resume safely from exact already-created source bytes
    def test_partial_and_completed_resume_are_idempotent(self):
        partial_names = stage.SOURCE_NAMES[1:5]
        # reproduce an interrupted prefix of create-once writes
        for name in partial_names:
            self._write_private(self.runtime_root / name, self.sources[name])
        first = self._stage()
        second = self._stage()
        self.assertEqual(first, second)
        # preserve exact source bytes across completed resume
        for name, raw in self.sources.items():
            self.assertEqual((self.runtime_root / name).read_bytes(), raw)

    # resume after node replacement but before result publication
    def test_post_replacement_partial_resume_is_safe(self):
        # seed all non-node sources as if their create-once phase completed
        for name in stage.SOURCE_NAMES:
            # leave the replacement target for the next explicit write
            if name == stage.NODE_API_NAME:
                continue
            self._write_private(self.runtime_root / name, self.sources[name])
        self._write_private(
            self.runtime_root / stage.NODE_API_NAME, self.sources[stage.NODE_API_NAME]
        )
        result = self._stage()
        self.assertEqual(result["status"], "staged-no-native-promotion")

    # bind staging to exact raw marker, cap, and retention bytes
    def test_authority_raw_hashes_are_required(self):
        self._write_private(self.fixture_root / ".approved-cap.json", b"changed\n")
        with self.assertRaisesRegex(stage.HelperStageError, "approved cap digest"):
            self._stage()
        self.assertEqual(
            (self.runtime_root / stage.NODE_API_NAME).read_bytes(), PREDECESSOR
        )

    # require an independent manifest digest and predecessor custody claim
    def test_external_authority_arguments_are_independent(self):
        with self.assertRaisesRegex(stage.HelperStageError, "manifest digest"):
            self._stage(manifest_sha256="0" * 64)
        with self.assertRaisesRegex(
            stage.HelperStageError, "retained predecessor identity"
        ):
            self._stage(retained_predecessor_sha256="1" * 64)

    # reject numeric aliases for the no-promotion boolean
    def test_no_promotion_authority_requires_a_boolean(self):
        changed = dict(self.manifest)
        changed["nativePromotionAuthorized"] = 0
        changed_raw = canonical(changed)
        bundle = self._bundle(manifest_raw=changed_raw)
        with self.assertRaisesRegex(
            stage.HelperStageError, "nativePromotionAuthorized differs"
        ):
            self._stage(bundle, manifest_sha256=digest(changed_raw))


# run this regression module directly
if __name__ == "__main__":
    unittest.main()
