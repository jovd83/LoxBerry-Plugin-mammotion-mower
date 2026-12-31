# PyMammotion build for the LoxBerry plugin

This plugin bundles **PyMammotion 0.12.0+loxberry.1**, a local build of the
official 0.12.0 wheel. It is not an official upstream release. The plugin
remains Apache-2.0; PyMammotion and these modifications are GPL-3.0.

## Why this build exists

On 2026-12-31 the latest published orjson and Pillow versions had unresolved
advisories. No patched releases were available. The plugin only needs cloud
communication, mower state and commands; it does not render PNG maps or use
WebRTC. This profile removes the vulnerable dependencies from the installed
runtime rather than ignoring their advisories.

- Replace the ORJSON mixin in 35 model modules with Mashumaro's supported
  standard-library JSON backend. Preserve `to_json`, `from_json`, and the
  JSON-bytes convenience method, including integer map keys.
- Replace the mower model's direct orjson serialization with `json.dumps`.
- Make Pillow an optional `render` extra. The renderer is not imported by the
  client and is not used by this plugin.
- Make `webrtc-models` an optional `webrtc` extra. The pinned upstream source
  never imports it, but its dependency metadata pulls in orjson. The builder
  checks this assumption against every upstream Python source file.
- Keep authentication, transport, command encoding, and protobuf logic.

Neither optional extra is installed by the plugin. Installing those extras
manually can reintroduce the upstream advisories and is outside this profile.
Pillow is not needed to display the plugin's prebuilt icons.

## Reproducible source and integrity

Official input:

- [PyPI release 0.12.0](https://pypi.org/project/pymammotion/0.12.0/)
- Wheel: `pymammotion-0.12.0-py3-none-any.whl`
- SHA256: `1ebcd9abe127673c86e88217f7ca0e8d6d24a6efc5279bc236ff7958bf0cadf5`
- [Upstream source archive](https://files.pythonhosted.org/packages/61/8b/e70f33b8fb559979c6f56432869fedc65c413f85303df084f0dee65671b3/pymammotion-0.12.0.tar.gz)
- Source archive SHA256: `b3b6f315ecb6c3119baab938dd90d31b566f6a4790d24cf168e94038aa32bad9`
- [Upstream source repository](https://github.com/mikey0000/PyMammotion)

Run from the repository root with Python 3.13 or newer:

```bash
python scripts/build_pymammotion.py
```

The builder downloads only the exact official wheel URL and checks its SHA256
before applying the narrowly defined source/metadata changes. It fails if the
expected source shape differs, preserves upstream licenses/notices, adds dated
modification notices, recalculates wheel RECORD hashes and uses fixed ZIP
timestamps, stored members and POSIX metadata. Stored wheel members avoid
zlib-version differences; the outer install ZIP supplies compression. Helper
source line endings are normalized to LF. Cross-runtime builds were compared
on Windows Python 3.14 and Docker Python 3.13. The builder uses Python's standard
library only. An already downloaded
input can be supplied with `--upstream /path/to/official.whl` and is still
checked against the same SHA256.

The bundled wheel contains the modified Python source, original upstream
license, `LOXBERRY_CHANGES.txt` and `LOXBERRY_BUILD.json`. The complete
transformation source is `scripts/build_pymammotion.py` plus `stdlib_json.py`
in this directory; both are included in the plugin ZIP. The original source
archive and the build recipe identify the corresponding upstream source.

CI rebuilds the wheel and compares bytes with the checked-in artifact.
Installation checks the resulting wheel's SHA256, uses an isolated venv,
removes obsolete packages from earlier installations, and confirms that the
client imports without orjson or Pillow present.

## Audit coverage

`pip-audit -r requirements.txt` checks the resolved dependency graph of this
local build. The local distribution's modifications are reviewed and tested
here. `upstream-audit.txt` permits a separate dependency-free scan of the exact
public base version, covering future PyMammotion advisories without resolving
its removed dependencies back into the runtime. Neither scan ignores an
advisory. The CI audit remains blocking.

## Compatibility and maintenance

Tests cover JSON aliases, Unicode, partial cloud property messages, integer
map keys, all 35 migrated model imports, all command encoders and real MQTT
reconnect behavior. They do not prove live Mammotion login or physical mowing.

When a fixed upstream release becomes available, review its dependency graph,
rerun the integration checks and prefer removing this local build. Do not
silently replace its pinned input or hand-edit the binary wheel.
