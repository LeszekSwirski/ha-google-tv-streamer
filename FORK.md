This fork carries the live ADB position fix and startup/reconnect resilience
fixes for Home Assistant.

- Read `/proc/uptime` together with the media-session dump, advance valid
  playing anchors to the sample time, preserve paused positions, and expose the
  matching UTC timestamp to Home Assistant. No duration or metadata is invented.
- Persist the ADB RSA key under Home Assistant's `.storage` directory (migrating
  any existing `~/.android/adbkey`), raise `ConfigEntryNotReady` / `UpdateFailed`
  when the streamer is offline so Home Assistant retries automatically, set a
  bounded TCP transport timeout, and automatically reconnect ADB on dropped
  connections.

Upstream base: e41603250834175bad4bd9b2f7c3352ec66f9707
Upstream: https://github.com/parkercombes/ha-google-tv-streamer

Install this fork through HACS instead of the upstream repository, not alongside
it: both use the google_tv_streamer domain. Keep this fork selected until the fixes
are merged upstream. The Home Assistant TV template itself remains separate.
