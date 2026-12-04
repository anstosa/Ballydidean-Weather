#!/usr/bin/env python3
"""Install the official stable emulator with fresh, bounded download attempts."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time


# use isolated sdk roots because sdkmanager preserves failed package intermediates
def install(sdk, runtime, manager, attempts=3, retry_delay=10):
    destination = sdk / "emulator"
    executable = destination / "emulator"
    # preserve a healthy emulator already supplied by the runner image
    if executable.is_file() and os.access(executable, os.X_OK):
        subprocess.run([str(executable), "-version"], check=True, timeout=30)
        return
    # never merge a new install into an unknown partial sdk package
    if destination.exists():
        raise RuntimeError("Existing incomplete emulator package requires a clean runner")
    # discard only each attempt's private staging root before retrying a failed archive
    for attempt in range(1, attempts + 1):
        with tempfile.TemporaryDirectory(prefix="weather-emulator-sdk-", dir=runtime) as temporary:
            stage = Path(temporary)
            # reuse accepted license receipts without changing the runner's originals
            if (sdk / "licenses").is_dir():
                shutil.copytree(sdk / "licenses", stage / "licenses")
            command = [manager, f"--sdk_root={stage}", "--channel=0", "--install", "emulator"]
            print(f"Installing stable emulator, fresh attempt {attempt}/{attempts}", flush=True)
            try:
                result = subprocess.run(command, timeout=600)
                candidate = stage / "emulator" / "emulator"
                # validate the executable before promoting the complete generated sdk package
                if result.returncode == 0 and candidate.is_file():
                    subprocess.run([str(candidate), "-version"], check=True, timeout=30)
                    # refuse an unexpected concurrent package instead of nesting or overwriting it
                    if destination.exists():
                        raise RuntimeError("Emulator destination changed during installation")
                    shutil.move(str(stage / "emulator"), destination)
                    return
            except subprocess.SubprocessError as error:
                print(f"Emulator installation failed: {type(error).__name__}", flush=True)
        # keep transport retries bounded and leave all validation gates intact
        if attempt < attempts:
            time.sleep(retry_delay)
    raise RuntimeError("Stable emulator installation failed after fresh bounded attempts")


# resolve only the configured ci sdk and its documented sdkmanager executable
def main():
    sdk = Path(os.environ["ANDROID_HOME"]).resolve(strict=True)
    runtime = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    manager = shutil.which("sdkmanager")
    # fail before allocating staging material when sdkmanager is unavailable
    if manager is None:
        raise RuntimeError("sdkmanager is required")
    install(sdk, runtime, manager)


# keep this installer an explicit ci operation rather than an import side effect
if __name__ == "__main__":
    main()
