# Wear store-listing screenshot

`forecast.png` is the unmodified 454×454 production-interface capture from:

- Source commit: `b3c16b1e96bfc3f9895ca25d7fab8525aedf4fb2`
- Successful Check: `47535369017`, attempt 3
- Native evidence artifact: `15943245362`
- Archive member: `_temp/weather-android/android-wear/additional-output/wearLarge/normal.png`
- SHA-256: `4157797e9d1fca49f6a00d608f1a41846a25c7037acf7e2c133ad7dc7c3f6f5d`

The deterministic weather fixture shows the actual current-hour forecast UI.
Both watch sizes passed all eight device tests and all fourteen screenshots
were visually reviewed. The artwork and screenshot bytes are unchanged.

The Wear API publisher adds this screenshot to listing languages that have no
Wear screenshot. It never removes or replaces existing store-listing images.
When the watch UI changes, replace this file only with an unmodified capture
from the successful exact-commit device evidence and update this provenance.
