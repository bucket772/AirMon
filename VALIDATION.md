# RC5 validation
- 49 Python unit tests: passed (planner, collector, serial management, rollback).
- Node receiver-state regression: passed.
- Inline JS syntax and shell syntax checks: passed.
- Full browser smoke attempted but Chromium binary missing in build environment.
- Physical audio continuity, cross-page trace export, serial wizard, consolidated
  fresh install and RC5 upgrade require on-device regression. RC4 plus the
  serial fix passed B50 fresh install, voice/ACARS, serial change, and reboot.
- No live Pi was modified by the build.
