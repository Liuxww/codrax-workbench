# Android 16 AOSP core-source mirror

Run `python scripts/sync_aosp_android16_core.py` in a network-enabled approved
environment to mirror the core plus Binder/message-loop, input/window,
lifecycle, synchronization, ART-memory, storage, and scheduler-control packs.
Use `--pack binder_message_loop` to fetch one expansion pack. A failure of one
upstream path is recorded in `manifest.json` and does not abort the whole batch.

`manifest.json` records the Android 16 branch, source URL, hash, symbols and
local path for every snapshot. The mirror is an evidence cache, not an Android
build tree; do not add internal code, traces, build outputs or test artifacts.
