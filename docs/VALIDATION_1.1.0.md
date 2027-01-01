# Version 1.1.0 verification — updated 2027-01-01

## Scope and reproduction

Reviewed issues #1–#4 and Stefan Regenfelder's proposed fixes #6–#16.
The separate web redesign in #5 is outside this maintenance release.
Reused and credited Stefan's patches, then added installation, task selection,
process matching and command-adapter corrections found during verification.

- Before implementation: 13 regression tests failed; the four original tests passed.
- The unchanged 1.0.2 package installed on the Docker image's LoxBerry 3.0.1.2,
  then failed to import `MammotionClient` with `No module named packaging`.
- The official LoxBerry 4.0.1.5 installer rejected the unchanged package with
  `The plugin requires: all. This system is: x86_64.`
- Two further failing tests confirmed that the contributed saved-task code
  could start with an incomplete list and did not promptly abandon a pending
  start when a newer command arrived. Both now pass.

## Test evidence

Docker Desktop `desktop-linux`, x86_64, unprivileged `boernmasta/loxberry`
container `mammotion-loxberry-test`, Debian 12. Apache was started directly;
tests launch their own local Mosquitto instances. No host mounts or privileged
container access were required.

- 45 tests pass on Python 3.13 with the real PyMammotion
  `0.12.0+loxberry.1` local build and Paho MQTT. This includes the original
  27 regressions plus headless JSON, bundled-artifact integrity and portable
  archive checks. Stored wheel members, fixed POSIX metadata and LF-normalized
  helper source avoid differences between Windows/Python 3.14 and Linux/Python
  3.13 builds. All 209 wheel member contents were unchanged by this correction.
- Real Mosquitto: reject a replayed retained start, dispatch a selected saved
  task, restart the broker, accept pause after reconnect, report expired login
  and redact the password.
- Command contract: every adapter generates bytes with the installed
  `MammotionCommand`, or binds to the supported client method signature.
  Saved-task dispatch uses `single_schedule(plan_id=...)`; nudges supply
  `linear` or `angular` as required by the library.
- Lifecycle tests preserve settings and mode 0600, restart an enabled plugin,
  remove the private backup, and stop only the intended instance without its
  pidfile, including when invoked through a `python` executable.
- New feedback: real-client tests reproduced delayed pause/saved tasks behind
  a sync, login tests reproduced failure to recover after six network faults,
  and wrapper tests reproduced a stale PID being mistaken for the daemon.
  The integrated fixes pass. Exact executable/script-argument checks reject
  unrelated Python processes that only carry the script name as data.
- The Docker zombie-sensitive wrapper check now verifies termination rather
  than requiring PID 1 to reap an orphan. All 45 tests ran without exclusions
  in 15.08 seconds. Native Windows: 26 passed, 19 Linux/runtime-specific skips.
- Mosquitto tests use config-free localhost-only startup as proposed in #13;
  no AppArmor policy is disabled or changed.
- Official installer: candidate installs and upgrades; architecture accepted,
  four icons installed, settings and password retained at mode 0600, and the
  actual `MammotionClient` import succeeds. Root-owned dependency artifacts
  discovered during testing are repaired by `preroot.sh` before replacement.
- Settings endpoint returns HTTP 200, the LoxBerry navigation shell and
  version 1.1.0, with no template error. The browser host was unavailable,
  so no visual browser inspection was completed.
- LoxBerry Integrator structural validation passes. Bash syntax, Python
  compilation, JSON, lint and ZIP structure are checked before release.

## API Contract Sentinel

Verdict: pass-with-ambiguities. Authority: installed PyMammotion 0.12.0's
client signatures and command encoder, plus this repository's MQTT documentation.
Covered command names, arguments, saved-plan dispatch, callback signatures,
reconnect subscription and retained-message behavior, direct user-priority
dispatch during active sync, and transport-aware startup retry classification.
There is no authoritative
Mammotion cloud OpenAPI specification in this repository; cloud interoperability
and actual mower behavior remain unverified.

## Dependency checks and release risk

Modern Dependency Guard checked PyPI metadata for PyMammotion, packaging,
Paho MQTT and the Python test tools. PyMammotion 0.12.0 requires Python >=3.13
and is GPL-3.0; the README now states the dependency's actual license.
The existing standalone Python 3.13.13 download was exercised successfully.

`pip-audit -r requirements.txt` covers the stack's dependency-advisory scan;
`npm audit` does not apply because this is a Python/Perl plugin with no npm
manifest. API Contract Sentinel is covered by the audit above and the real
command-encoder regression test, not a second duplicate check.

The initial scan of the stock upstream dependency graph returned nine records
representing five distinct advisories:

| Package | Resolved version | Advisory IDs | Fixed versions reported |
|---|---|---|---|
| orjson | 3.13.0 | PYSEC-2026-4403, PYSEC-2026-4404, PYSEC-2026-4405, PYSEC-2026-4406 | none |
| Pillow | 13.0.0 | CVE-2026-137940 | none |

The release candidate now removes these packages from the installed plugin
runtime using the local `0.12.0+loxberry.1` build: standard-library JSON replaces
orjson, Pillow is an unused optional renderer extra, and the unused WebRTC
dependency that would pull in orjson is also optional. Neither extra is
installed. Venvs no longer inherit system packages; postinstall removes stale
dependencies and verifies absence. The upstream vulnerabilities themselves
remain unfixed; this is a dependency-removal fix for this plugin.

Current checks: `pip check` succeeds; `pip-audit -r requirements.txt` reports
no known vulnerabilities in the resolved public dependencies. The scanner
explicitly skips the local PyMammotion version because it is not on PyPI.
That gap is covered by source review, the verified/reproducible wheel build,
normal serialization tests and a separate, dependency-free advisory scan of
the exact public base version (`pymammotion==0.12.0`), also with no findings.
No advisory is ignored and the CI audit remains blocking. The new raw scan
is retained as local `review/headless-advisory.json`.

No exploit reproduction was performed. The original report remains in local
`review/advisory.json` for comparison. Build details are in
[third_party/pymammotion/README.md](../third_party/pymammotion/README.md) and
the remediation assessment is [SECURITY_DEPENDENCIES_1.1.0.md](SECURITY_DEPENDENCIES_1.1.0.md).
Primary registry references:
[orjson](https://pypi.org/project/orjson/),
[Pillow](https://pypi.org/project/pillow/),
[Pillow advisory](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9).

## Remaining verification

No live Mammotion credentials were used and no physical mower was controlled.
Actual mowing of the selected zones, cloud login, phone-app coexistence and
aarch64 hardware installation still need owner/reporter testing. The 32-bit
ARM NumPy build failure was identified from the report and contributor evidence;
it was not rerun here. 32-bit ARM remains outside documented support.
