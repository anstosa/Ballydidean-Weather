# Android internal releases

The **Android internal release** workflow at
`.github/workflows/publish-android.yml` adapts Ferry FYI's Android publisher for
Weather. It builds `farm.ballydidean.weather` from `mobile/android`, retains a
signed APK and Android App Bundle for 30 days, and publishes only the selected
form factor's AAB to Google Play internal testing with status `completed`.
Phone releases use the mobile `internal` track. Wear OS releases use the
dedicated form-factor track `wear:internal`; they never fall back to the phone track.

The internal workflow does not publish to production, submit iOS builds or deploy
the website. A separate guarded Wear production-promotion workflow is described
below.
Weather is a native hosted shell, not Capacitor: no Ferry web build, Auth0,
Firebase, Sentry, Capgo, Yarn, or Ferry package identifiers are copied. Hosted
web UI releases use [service-worker OTA](android-ota-updates.md); native APK
and widget changes still use this Android release workflow.

## One-time setup

1. Create or confirm the Play Console app with package
   `farm.ballydidean.weather`, configure Play App Signing and internal testers,
   and finish the required app/content/privacy declarations. The privacy URL is
   <https://weather.ballydidean.farm/privacy>.
2. For an existing app, use its registered **upload key**, not a new key and not
   Ferry FYI's key. Keep the key and its backup outside this repository.
3. Enable the Google Play Android Developer API and give the service account
   access to this Weather app, including viewing app information and releasing
   to testing tracks. Keep permissions limited to the required app and tracks.
4. Complete the initial app/bundle setup in Play Console manually if this is a
   new app. The upload action cannot create a Play app record. A draft-only app
   also needs its Play setup completed before this workflow's `completed`
   internal release can succeed.
5. Add the Wear OS form factor to the existing Play listing and confirm the
   internal tester audience. Use the app's authenticated track catalog rather
   than constructing a track ID from generic documentation. For Weather the
   actual internal track is **`wear:internal`**, already containing completed
   build `262850161`. The publisher preserves existing Wear screenshots and
   adds the reviewed screenshot only to listing languages without one. Console
   declarations and review-policy acceptance remain separate operator actions.
6. Add these **repository Actions secrets** in
   [Weather's Actions secret settings](https://github.com/anstosa/weather/settings/secrets/actions):

   | Secret | Value |
   | --- | --- |
   | `ANDROID_UPLOAD_KEYSTORE_BASE64` | Base64-encoded Weather upload keystore |
   | `ANDROID_UPLOAD_KEYSTORE_PASSWORD` | Keystore password |
   | `ANDROID_UPLOAD_KEY_ALIAS` | Registered upload key alias |
   | `ANDROID_UPLOAD_KEY_PASSWORD` | Private-key password |
   | `PLAY_SERVICE_ACCOUNT_JSON` | Entire service-account JSON key |

   No repository variables are required. Do not paste credentials into chat,
   workflow inputs, Git, or documentation. For example, stream the keystore
   directly into the secret instead of printing it:

   ```bash
   base64 -w 0 /private/path/weather-upload.jks |
     gh secret set ANDROID_UPLOAD_KEYSTORE_BASE64 --repo anstosa/weather
   gh secret set PLAY_SERVICE_ACCOUNT_JSON --repo anstosa/weather \
     < /private/path/play-service-account.json
   ```

   Use the Actions settings or `gh secret set NAME --repo anstosa/weather`
   interactively for the remaining values.

## Release an explicitly chosen version

Push the intended source branch and wait for its exact-commit **Check** to pass,
including selected native gates. Signing or uploading a different commit is
not authorized by another commit's successful check.

Choose the Android version name and form factor explicitly:
`MAJOR.MINOR[.PATCH][-SUFFIX]` plus either `mobile` or `wear`; version examples
include `0.1.0` and `0.1.0-beta.1`. Do not infer or silently bump a version
when releasing on someone else's behalf.

The approved first Wear milestone is version name **0.2.0**, derived from the
latest observed published Android version **0.1.2**. Recheck the current Play
baseline immediately before publishing. If a newer version is present, apply
the same user-approved next-minor rule and record the calculation rather than
publishing the stale `0.2.0` assumption.

Once the workflow is present on the default branch, open
[Weather Actions](https://github.com/anstosa/weather/actions), choose **Android
internal release**, select the reviewed branch/tag, and enter that version and
form factor.
Alternatively, after confirming the exact version and source, push an immutable
tag: `android-vVERSION` is phone-only and `android-wear-vVERSION` is Wear-only.
The parsers reject cross-form-factor tag/input mismatches. Do not move or reuse
published tags. Date-based web release tags do not trigger this workflow.

To publish another internal build with the same explicitly chosen version name,
use a new immutable tag `android-vVERSION+build.YYYYMMDDTHHMMSSZ`, using the
current UTC timestamp for the build identity. For example,
`android-v0.1.0+build.20260924T173000Z` still publishes version name `0.1.0`;
the suffix distinguishes the source tag, not the app version. The workflow
generates a fresh numeric version code as usual. Never move the original
`android-v0.1.0` tag, and wait for the new exact-commit **Check** before pushing
the new build tag. This tag path also works before the workflow reaches `main`.
Use the corresponding `android-wear-vVERSION+build.YYYYMMDDTHHMMSSZ` form for a
repeated Wear build.

Numeric version codes now use the publisher's `GITHUB_RUN_NUMBER` counter,
not a timestamp. Workflow run **6** published code **262850157**. Run **7**
attempted the explicitly approved reset to code **2**, but Play rejected the edit
commit because existing users could not upgrade to that lower-code release.
Reinstalling the sole high-code device does not bypass this server-side check.
The high-code release remained published; the reset build was not rolled out.

The restored formula is `262850157 + (run_number - 7)`, so run **8** uses
**262850158**, run **9** uses **262850159**, and so on. The checkpoint at run
**7** accounts for the failed reset without skipping the next high code. Failed
or canceled future runs may leave small gaps. Version names remain explicitly
chosen and can repeat; this continuation retains version name **0.1.2**.

These higher-code builds can update existing high-code installations normally;
no reinstall is required. The package, signing identity, historical uploads and
immutable source tags remain unchanged. Do not rerun pre-restoration source tags
or attempt another low-code reset through this workflow. A historical-jump
warning may remain in Play Console even after future increments are reduced;
confirm publication from the actual successful edit commit, not that warning.

Rerunning a workflow retains its version code. Once that code has been uploaded
to Play, start a **new** workflow dispatch or immutable build tag instead of
retrying the old run. This also applies when upload succeeded but a later step
failed. Do not rerun old releases after newer codes have been published. Release
jobs are serialized, but GitHub does not guarantee queue order; an out-of-order
older code can be rejected by Play rather than replacing a newer release.

Version codes are shared by phone and Wear artifacts in the same Play listing.
Each workflow run allocates one code for exactly one form factor; this workflow
does not publish a paired phone bundle during a Wear release. Before either
form factor is published, record the computed code, every code visible on phone
and Wear tracks, repository tag/publisher history, and any App Bundle Explorer
or operator evidence for manual uploads. This is the highest **observed** code,
not proof that every retired historical upload was enumerated. Require the new
code to exceed all observed codes. Play's edit acceptance is the final reuse
check; if it rejects an uploaded code, start a new workflow rather than retrying
that run or silently changing the allocator.

After restoring its temporary service account, the workflow creates a temporary
Play edit, compares visible release codes and deletes the inspection edit before
building. Phone releases still require `internal`. Wear releases require
`wear:internal` in the catalog and an exact GET confirming the same identity;
missing tracks, authorization errors and mismatches fail closed. This inspection
is not a substitute for operator evidence about retired uploads.

The Wear publisher then opens one new edit, checks codes from all visible
tracks, uploaded bundles and APKs, preserves existing screenshots, uploads the
signed AAB, verifies Google's returned version code and SHA-1, and updates
only `wear:internal`. It verifies the exact completed release and validates the
edit. Any rejection abandons the edit; it never creates a track or falls back
to phone/internal/production. Upload and commit requests are never retried.

### Track-identity incident evidence

Google's generic track guide described `wear:qa`, but the authenticated catalog
for `farm.ballydidean.weather` returned `wear:internal`. Read-only inspection
run **47570393981** on 2026-12-05 confirmed completed Wear code **262850161**;
phone `internal` and `production` contained **262850158**. No setup was missing.
The earlier validation experiment **47569128395** uploaded and verified code
**262850162**, then Google rejected `PUT wear:qa` with HTTP 404. That edit was
deleted without committing. Do not infer missing enrollment from the wrong ID,
probe guessed aliases, or reuse the attempted upload code. The fixed Wear ID
is shared by preflight and publisher and is tested against phone-track fallback.

For read-only diagnosis, dispatch `form_factor: wear` and `wear_mode: inspect`.
This separate job runs its focused client/catalog tests and syntax checks before granting
only the Play credential. It creates an inspection edit, lists actual track
identifiers/statuses/codes, and deletes the edit. It does not sign, build, upload,
update tracks or commit. It therefore does not wait for the broad release Check;
all signing/upload jobs retain their mandatory exact-commit Check gate. The
workflow counter still advances, so recheck the next allocated release code.

Wear defaults to **validation only**, including immutable Wear tag runs. A
successful test reports `status: validated`, `committed: false` and deletes the
edit; that is not a published release. Treat an attempted upload's code as
potentially consumed even when the edit was discarded. Use a fresh workflow
run/code for the next attempt, never a rerun of an attempted publisher upload.

To commit, dispatch the reviewed exact commit with `form_factor: wear`, the
explicit version name and `wear_mode: publish` (defer review) or
`wear_mode: publish-submit` (request review). Selecting either publishing mode confirms
that Publishing overview has no unrelated Console-ready changes and nobody
is editing the Console concurrently. Google warns that an API commit can send
all ready changes for review. The legacy deferred mode sets
`changesNotSentForReview=true` and
`changesInReviewBehavior=ERROR_IF_IN_REVIEW`; neither proves isolation from
unrelated ready changes. The `publish-submit` mode instead omits
`changesNotSentForReview` and retains
`changesInReviewBehavior=ERROR_IF_IN_REVIEW`, explicitly requesting normal review
submission. It is chosen before upload, never as a fallback after rejection.
The publisher never retries with weaker flags. After
commit it opens a fresh readback edit, verifies the completed exact Wear code,
and deletes that readback edit. This proves committed track state, not that
Google has made the release available to testers; verify that separately.

See Google's [track API](https://developers.google.com/android-publisher/tracks),
[commit flags](https://developers.google.com/android-publisher/api-ref/rest/v3/edits/commit)
and [Console/API concurrency warning](https://developers.google.com/android-publisher/concurrency-considerations).

The generator rejects missing or malformed counters, runs at or below **7**,
and codes above Play's **2100000000** limit. It does not query Play or allocate
codes for uploads made outside this workflow. Before renaming/recreating the
publisher workflow, migrating repositories, or uploading manually, revalidate
the counter baseline against the highest code already used in Play. Never lower
the release code or reuse an already uploaded code. See
[Android versioning](https://developer.android.com/studio/publish/versioning#versioningsettings)
and [GitHub workflow counters](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#github-context).

The workflow checks the Gradle wrapper and brand assets, builds unit tests and
Release lint, then builds the selected form factor's signed Release artifacts.
The phone lane builds `:app`; the Wear lane builds only the separate `:wear`
APK/AAB after retaining phone and shared-core regression tests. It verifies Weather's
package, requested version, non-debuggable manifest, release isolation and
signatures before retaining or uploading them. Wear inspection additionally
requires watch hardware, standalone mode, Tile/activity declarations, direct
HTTPS, and the absence of phone/app-widget/location/Data Layer components. The
phone uploader remains pinned to the same `r0adkll/upload-google-play` v1.1.3
commit used by Ferry. Wear uses the repository's request-contract-tested API
transaction; neither lane uses Internal App Sharing.

Signing values are passed through environment variables. The decoded keystore
and Play service-account JSON are written under the runner's private temporary
directory, with mode `0600`, and an `always()` step removes both. The uploader
uses the private JSON path instead of creating a credential file in the checkout.
Release jobs disable Gradle's
configuration cache and never archive keys, credential properties, or Gradle
state. Ordinary builds without these environment variables remain unsigned.

### Explicit review submission after the deferred-commit rejection

The first post-review publication attempt used build **262850168**. Google
accepted its signed bundle, track update and validation, but rejected the
commit with HTTP 400 `INVALID_ARGUMENT`. Its edit was abandoned; do not reuse
that attempted-upload code or claim it was published. The previous client
retained no detailed message, so the exact rejection cause is unproven.

Google documents `changesNotSentForReview` for the rejection/manual-submission
case, rather than as a general isolation guarantee. The explicit
`publish-submit` mode preselects normal submission without that parameter while
retaining the active-review guard. It requires the same confirmed Console
isolation. Known review-parameter errors now map to fixed diagnostic codes;
arbitrary Google response messages, edit IDs and credential data remain redacted.
No failed edit is retried using alternate flags. See
[commit modes](https://developers.google.com/android-publisher/api-ref/rest/v3/edits/commit).

## Promote a verified Wear build to production

The separate **Promote Wear to production** workflow at
`.github/workflows/promote-wear.yml` promotes an already committed, completed
`wear:internal` bundle to the existing authenticated **`wear:production`** track.
It does not rebuild, re-upload, allocate a version code, change phone tracks,
replace listing assets or create tracks. The original internal publisher remains
internal-only and defaults to validation.

Immediately before dispatch, confirm Publishing overview has no unrelated
pending changes and nobody is editing this app concurrently. The manual
`console_confirmed` input defaults to false; setting it is an explicit assertion
of that checked state, not an API guarantee. Google can include Console-ready
changes in any edit commit. Do not run promotion concurrently with Console work.

Use the successful **main** Android publisher run ID and the exact Wear version
name/code recorded in its committed receipt. Validation-only runs do not create
a promotable internal release; never reuse their attempted upload codes. For example:

```bash
gh workflow run promote-wear.yml --ref main \
  -f release_run_id=SUCCESSFUL_PUBLISHER_RUN \
  -f version_code=EXACT_INTERNAL_CODE -f version_name=EXACT_VERSION \
  -f console_confirmed=true
```

The workflow tests its request contracts before granting the Play credential,
requires a successful exact-commit Check for both promotion tooling and source
build, and verifies that the successful same-repository main publisher run
retains the matching non-expired Wear artifact and SHA-256 digest. It then
requires the exact completed internal release and uploaded bundle, rejects a
missing production track, draft/in-progress production releases and equal or
newer production codes, and updates **only** `wear:production`.

After same-edit readback and validation, it commits once with
`changesInReviewBehavior=ERROR_IF_IN_REVIEW` and omits
`changesNotSentForReview`, explicitly requesting normal review and
refusing to alter an active review. Rejections never trigger weaker flags or a
commit retry. A separate readback edit checks the exact production release and
that every other track is unchanged; that edit is deleted. A post-commit
readback failure is reported as such, not as proof that nothing was committed.
Inspect Play before any subsequent mutation when the result is uncertain.

The receipt distinguishes committed track state from public availability.
The non-edit release-lifecycle endpoint is checked separately when available;
only `RELEASE_LIFECYCLE_STATE_PUBLISHED` verifies availability on that track.
`IN_REVIEW`, `NOT_SENT_FOR_REVIEW`, `NOT_APPROVED` or
`APPROVED_NOT_PUBLISHED` require the corresponding Google review or Publishing
overview action and are not a live rollout. A missing/unsupported lifecycle
endpoint does not erase a successful commit, but leaves availability unverified.
The first Wear production release has no staged percentage and becomes
available in its selected countries after approval and any managed-publishing
hold is released. See [release lifecycle](https://developers.google.com/android-publisher/api-ref/rest/v3/applications.tracks.releases)
and [production rollout](https://support.google.com/googleplay/android-developer/answer/9859348).

## Local verification without publishing

```bash
node --test scripts/android-release.test.mjs
node --test scripts/play-api-client.test.mjs scripts/play-wear-publish.test.mjs
node --check mobile/android/scripts/play-release-preflight.mjs
node --check mobile/android/scripts/play-wear-publish.mjs
shellcheck -x mobile/android/scripts/android-version-code.sh \
  mobile/android/scripts/prepare-release.sh \
  mobile/android/scripts/verify-store-artifacts.sh \
  mobile/android/scripts/verify-wear-release-artifact.sh \
  mobile/android/scripts/verify-wear-store-artifacts.sh \
  mobile/android/scripts/run-wear-tests.sh
```

Workflow contract validation is covered by `scripts/android-release.test.mjs`
and the exact-commit **Check** workflow. Do not install an unpinned `actionlint`
binary implicitly for this release path.

An authorized signed build additionally sets the four `ANDROID_UPLOAD_*`
environment variables (`FILE`, `KEYSTORE_PASSWORD`, `KEY_ALIAS`, `KEY_PASSWORD`)
and explicit Gradle properties `VERSION_CODE`, `VERSION_NAME`, and
`weatherRequireReleaseSigning=true`. Use `--no-configuration-cache` when signing.
Never upload a locally generated test-key artifact to the real Play app.

Successful local verification does not establish that the GitHub secrets or
Play permissions are configured, that a release was uploaded, or that Google
has approved the app. Confirm the Actions result and Play internal-track release
after a separately authorized publishing run.

References: [Android app signing](https://developer.android.com/studio/publish/app-signing),
[Play service accounts](https://developers.google.com/android-publisher/getting_started),
[pinned upload action](https://github.com/r0adkll/upload-google-play/tree/935ef9c68bb393a8e6116b1575626a7f5be3a7fb).
