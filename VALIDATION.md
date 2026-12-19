# RC7 validation

- 63 offline Python tests passed, including new Zone Editor library edits with disabled slots, ACARS protection, offline saved-bank edits and isolated voice restart.
- Node deck, RC6a, RC6c and RC7 simulated UI regressions passed.
- Inline JavaScript and shell syntax checked.
- Full Chromium/Playwright and physical Pi testing remain pending; no RF changes or new performance claims.
- Upgrade preserves receiver services, configuration, access policy and SQLite history. Deck, Engineering and ACARS collector briefly restart for new code; browser audio needs re-enabling.

# RC6c frontend validation

- 58 Python tests and prior Node tests passed.
- New simulated Setup test confirms matching dialog markup, both direct
  receiver buttons, configuration updates and advanced allocator separation.
- Full browser and physical Pi regression remain pending.

# RC6b validation

- 58 Python tests passed, including direct assignment, isolation, incompatible
  and duplicate receiver rejection, disabled slots, stale config, and rollback.
- Existing Node tests and JavaScript syntax passed. Full browser and physical
  hardware tests remain pending.

# RC6a frontend validation

- 52 existing Python tests and Flight Deck Node logic tests passed.
- New simulated-DOM test passes hardware refresh, intentional deselection,
  empty draft preservation, explicit Restore, disconnected selection warning
  and stable Change/Configure buttons during card refresh.
- Browser smoke script updated; full browser runtime unavailable here.
- Real browser and receiver confirmation pending.

# RC6 validation

- 52 offline Python tests passed (including policy gates, stale zone plans, ACARS isolation).
- Existing Node deck tests passed; JavaScript syntax checked.
- Added browser smoke coverage for trusted mode and voice zone switch. Browser execution
  blocked in this workspace by missing Chromium executable; Pi and real browser testing pending.
- No new RF performance claims.

# RC5 validation
- 49 Python unit tests: passed (planner, collector, serial management, rollback).
- Node receiver-state regression: passed.
- Inline JS syntax and shell syntax checks: passed.
- Full browser smoke attempted but Chromium binary missing in build environment.
- Physical audio continuity, cross-page trace export, serial wizard, consolidated
  fresh install and RC5 upgrade require on-device regression. RC4 plus the
  serial fix passed B50 fresh install, voice/ACARS, serial change, and reboot.
- No live Pi was modified by the build.
