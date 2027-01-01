# Dependency remediation assessment — 2026-12-31

## Scope and method

Defensive AppSec Review mode: triage and remediation verification, scoped to
the five known dependency advisories. Framework lens: OWASP SCVS supply-chain
review. Reviewed the pinned PyMammotion source, dependency graph, local wheel
transformation, installer and isolated Docker runtime. Trust boundaries are
vendor-cloud JSON entering model deserialization, package downloads at install
time, and the plugin's private venv. No production service or mower was used.

Evidence came from passive source/metadata review, package integrity checks,
normal functional inputs and the existing disposable LoxBerry Docker sandbox.
No exploit reproduction, collision generation or third-party attack was done.

## Findings and disposition

| Original finding | Initial package | Remediation in this plugin | Status |
|---|---|---|---|
| PYSEC-2026-4403 | orjson 3.13.0 | Replace JSON backend; no orjson installed | Removed from runtime |
| PYSEC-2026-4404 | orjson 3.13.0 | Replace JSON backend; no orjson installed | Removed from runtime |
| PYSEC-2026-4405 | orjson 3.13.0 | Replace JSON backend; no orjson installed | Removed from runtime |
| PYSEC-2026-4406 | orjson 3.13.0 | Replace JSON backend; no orjson installed | Removed from runtime |
| CVE-2026-137940 | Pillow 13.0.0 | Optional PNG renderer dependency not installed | Removed from runtime |

The four orjson advisories include memory-safety and data-integrity failures;
the Pillow advisory is a crash in optional image arithmetic. Applicability of
every vulnerable operation to this plugin was not asserted. Removing the
dependencies avoids depending on that reachability analysis. Upstream PyPI
still has no patched versions; no claim is made that their projects are fixed.

The first headless build revealed an additional dependency edge:
`webrtc-models -> orjson`. Static inspection of the pinned upstream source
found no WebRTC imports. This unused requirement is now an optional extra,
with a build-time assertion that the source still does not import it. Both
extras remain off in the runtime and tests.

## Change integrity and compatibility

The local build is explicitly versioned `0.12.0+loxberry.1`. It uses the
unmodified upstream wheel as a SHA256-verified input and changes JSON backend
imports in 35 modules, one direct model serializer and optional dependency
metadata. It retains the actual cloud/transport/command implementations,
original notices and license. Each changed Python module has a dated notice.
The build recipe, helper, GPL license and full modified Python source in the
wheel ship in the ZIP. CI rebuilds and compares the wheel byte for byte.

The installer checks the wheel digest, uses an isolated venv, removes obsolete
orjson/Pillow/WebRTC packages, checks dependency consistency and verifies that
the client imports with the vulnerable backends absent. It does not patch
installed third-party files in place or fake package metadata to keep unsafe
code hidden from the scanner.

45 tests pass, including the original command/lifecycle/MQTT suite, Unicode and
alias JSON round trips, integer map keys, partial property messages, imports
of all migrated model modules, wheel metadata/provenance, every RECORD hash and
portable archive metadata. The wheel uses stored members to avoid zlib-version
differences and explicitly declares POSIX metadata. Windows Python 3.14 and
Docker Python 3.13 produce identical wheel bytes.
No vulnerable native backend is present during the headless test run.

## Advisory coverage and results

- `pip check`: no broken requirements.
- `pip-audit -r requirements.txt`: no known vulnerabilities in the resolved
  public dependencies; the unregistered local build is explicitly skipped.
- `pip-audit --disable-pip --no-deps -r third_party/pymammotion/upstream-audit.txt`:
  no known vulnerabilities in the exact public base version. This covers the
  local-version lookup gap without reinstalling its removed dependencies.
- The custom source changes are covered by review, reproducibility and normal
  regression tests. No scan findings are suppressed or accepted as exceptions.

The Python advisory scan covers the required stack scan; npm audit is not
applicable. Modern Dependency Guard verified current PyPI metadata and official
sources for orjson, Pillow, PyMammotion, Mashumaro and the remaining dependency
edge. API Contract Sentinel is covered by the existing real command-encoder
test and JSON compatibility tests. There is no separate duplicate cloud scan.

## Audit ledger and limits

Tools: Python 3.13, pytest 9.2.0, Ruff 0.17.8, pip-audit 2.10.1. The complete
initial 35-test Docker run took 9.44 seconds. The subsequent portable-archive
correction adds one regression test without changing any of the 209 wheel
member contents; existing advisory results therefore remain applicable.
Advisory queries depend on network timing.
Raw reports are in the local review directory outside the tracked repository:
`advisory.json` (baseline), `headless-advisory.json` (remediated graph). No broad
scanner was added: this review used the skill's narrow manual triage path and
the existing pip-audit evidence rather than running unrelated scan helpers.

Live cloud authentication, physical mowing, Raspberry Pi hardware and visual
browser inspection remain unverified. Standard JSON may be slower than orjson;
the plugin's low-frequency state traffic was exercised in the MQTT tests.
This local build must be maintained until an appropriate fixed upstream release
can replace it. Installing optional rendering/WebRTC extras manually can
reintroduce the advisory findings and is outside the tested plugin profile.
