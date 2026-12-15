# Changelog

All notable changes to `fastdb` and its bindings are documented here. Release entries are retained after publication. Historical implementation notes below preserve the evidence available at their original date.

## 0.4.1

- Make `numpy` an optional runtime extra (`fastdb4py[numpy]`) in `pyproject.toml`. Bare `fastdb4py` installs with zero runtime dependencies (no runtime NumPy installation; source builds still require build-time NumPy and the wheel retains the SWIG binding files on disk), and `fastdb4py.payload` plus the `fdb` CLI run without importing or loading `numpy`, `fastdb4py.core._swig`, or `fastdb4py.core._fastdb4py`.
- Replace eager top-level imports in `fastdb4py/__init__.py` and `fastdb4py/core/__init__.py` with tracked PEP 562 lazy facades while keeping native binaries colocated in `fastdb4py/core/` and moving the generated SWIG Python wrapper to `fastdb4py/core/_swig.py` (wheel-only, excluded from sdists).
- Enforce optional-`numpy` packaging metadata (`Provides-Extra: numpy` and extra-gated `Requires-Dist`) and the wheel/sdist `core/__init__.py` / `core/_swig.py` layout in `tools/check_python_package_inventory.py`, and verify `tests/python/payload` runs in an isolated environment without `numpy`.
- Synchronize the Python, Rust, TypeScript/WASM, Java, and Core releases at 0.4.1.

## 0.4.0

- Add Java payload code generation through `FDB_PAYLOAD_CODEGEN_TARGET_JAVA` and a Java 17+ JNI runtime in [`bindings/java`](bindings/java/README.md).
- Require JNI builds, Maven tests, and JAR packaging on Linux x86_64, macOS arm64, and Windows x64 for Core, Java binding, and runtime workflow changes.
- Synchronize the Python, Rust, TypeScript/WASM, Java, and Core releases at 0.4.0. Package the three JNI libraries in the Maven Central JAR and publish it with the exact-source POM, sources JAR, and Javadoc JAR.

## 0.3.0 — 2026-11-22

- Add the `fastdb4py.core._payload_ext` native extension for CPython 3.10 through 3.14, including free-threaded 3.14. Python `ExternalBytes` pins C-contiguous read-only buffers without copying, snapshots writable buffers, and supports idempotent `close()`. `Payload.memoryview()` and `Access.memoryview()` export read-only views that retain backing. `DirectBacking` and `WritableBufferBacking` let build plans write into caller-provided storage (PR #48, PR #49).
- Add Rust `ExternalBytes::from_owner` and `ExternalBytes::from_arc` for zero-copy ownership of byte spans. `BuildPlan::execute_with_backing` uses the safe `Backing`, `ReservedBacking`, and `CommittedBacking` traits for reservation and publication (PR #48).
- Cache a shared immutable `RuntimeSchema` in `CompiledSpec` and grow `PayloadBuilder` storage geometrically. Validate UTF-8 after copying into builder storage and reuse that validation when publishing from Core-owned heap backing. Assert at compile time that `ValueNode` has no padding (PR #49).
- Extend ABI-117 to ABI-118 with `fdb_payload_v1_builder_value_external_bytes`, retaining all 117 existing exports. Expose external-byte builder inputs in C++, Rust, Python, and TypeScript/WASM. In TypeScript, rename `WasmOwnedBytes` to `ExternalBytes`, rename `Payload.openWasmOwned` to `Payload.openExternal`, and add `Builder.valueExternalBytes` (PR #49).
- Require `_payload_ext` in Python wheel inventories and verify its PE architecture in Windows wheels. Pin Emscripten 5.0.2 in the `ts_tests` job (PR #48).
- Add required Windows x64 PR/main checks on `windows-2022`: MSVC/Ninja Core builds, CTest, ABI exports and the full CPython 3.12 Python suite. Include both jobs in scoped aggregation and exact-source publication proofs.
- Keep ObjectEngine's published shared-memory mappings open for the publisher engine's lifetime, so Windows readers can attach by name. Document snapshot ownership, POSIX unlink and Windows last-handle cleanup.
- Define `FastSerializer.loads_shm` bounds against the attached mapping size, including OS page padding. Reject negative regions and test native rejection of invalid mapped bytes without platform skips.
- Synchronize Python, Rust, TypeScript/WASM, and the Core bundle at 0.3.0. Exact-source CI, release artifacts, and publication evidence are recorded in [the 0.3.0 release record](docs/releases/0.3.0.md).

## 0.2.4 — 2026-10-29

- Fix ownership of standalone native database factories and standalone feature-reference factories in the Python binding. Repeated truncate/fill/save/close and file load/read/close cycles release their native allocations.
- Pin borrowed buffers in the native database's release callback; release the export and shared mapping after its layers. Tables, rows, numeric arrays and chunks keep backing alive independently of the engine. Closing a RecordEngine releases its references; callers control checked-owner invalidation with `invalidate`.
- Obtain bulk numeric columns directly from the native table address and field offset without creating per-row feature and geometry caches. Checked aliases follow snapshot remaps and reject stale row/column access.
- Cache column accessors and arrays without table or fill-handler reference cycles, release obsolete builders, and attach NumPy chunk-array owners in C so cleanup is immediate with cyclic GC disabled. Engine-dependent writes after RecordEngine closure report a clear error; retained writable arrays remain usable.
- Synchronize Python, Rust, TypeScript/WASM and the Core bundle at version 0.2.4. The Core bundle version is derived from the shared package manifests.
- Memory measurements are in [the native memory report](docs/reports/0.2.4-native-memory.md). Release evidence is tracked in [the 0.2.4 release record](docs/releases/0.2.4.md).

## 0.2.3 — 2026-10-21

- Add native Windows ARM64 Python wheels for CPython 3.11, 3.12, 3.13, 3.14 and free-threaded 3.14, plus an ARM64 Core SDK with C++/ABI/Rust validation on `windows-11-arm`.
- Select the Windows compiler architecture from the target Python; reject mismatched PE binaries and require all 35 wheels plus the sdist before publication. Existing platforms retain Python 3.10 support; Windows ARM64 NumPy wheels require Python 3.11+.
- Publish Python, npm and Rust directly from the same verified main CI archives. Missing-wheel backfills build only absent slots and reuse existing files; complete releases do no build or upload work.
- Keep portable payload semantics and ABI-117 unchanged. Release evidence is tracked in [the 0.2.3 release record](docs/releases/0.2.3.md).

## 0.2.2 — 2026-10-16

- Build and test Python wheels for macOS arm64/x86_64, manylinux_2_28 x86_64/aarch64 and Windows amd64 on CPython 3.10, 3.11, 3.12, 3.13, 3.14 and 3.14 free-threaded. Require all 30 wheels plus the sdist before publication; supplement 0.2.2 with the ten 3.10/3.11 wheels from its original source tag.
- Publish through GitHub OIDC from version tags. Manual tag backfills upload only missing filenames and reject known-expired PyPI releases before building and before staging; PyPI's 14-day limit prevents supplementing 0.2.1.
- Keep the existing Core implementation, portable format and ABI-117 unchanged while synchronizing the Python, Rust, TypeScript and Core release version.
- Publication evidence is tracked in [the 0.2.2 release record](docs/releases/0.2.2.md).
- Keep Rust's checked atomic retain compatible with older edition-2024 compilers while allowing the strict-warning build on Rust 1.99, which deprecated the original method name.

## 0.2.0 — release preparation

- Publish the portable `fastdb.payload.v1` foundation across C++/C ABI, Rust `fastdb-sys` and `fastdb`, Python `fastdb4py`, and TypeScript/WASM `fastdb4ts` with coherent 0.2.0 package versions.
- The C++ Core owns record/object-graph compilation, canonical identity, deterministic binary layout, build/open, checked views, invalidation, materialization, structured errors and four-language code generation. The public ABI remains version 1 with exactly 117 payload symbols.
- **Breaking:** remove the pre-0.2 portable authority and compatibility aliases; standalone AoS storage uses `RecordEngine`. Existing standalone object storage and the legacy serializer retain their separate documented roles.
- Distribution uses source-bound artifact manifests and verified installed-package consumers. Published Rust crates link the matching Core/C ABI bundle in system mode; they do not contain a second Core source tree or silently download native code during builds.
- Native storage builders now own and release their layer builders, including allocation-failure paths. TypeScript treats those layer handles as borrowed and leaves destruction to the parent builder, fixing the leak found by hosted LeakSanitizer without introducing duplicate release.
- Allocation-failure tests measure the platform's actual allocation count before checking every failure/retry point. Large-graph sanitizer cases retain all 50,000 objects and run as separately bounded tests.
- Registry and hosted verification status is recorded in [the release record](docs/releases/0.2.0.md). This entry does not mark pending uploads as complete.

---

<!-- BEGIN:fastdb4py -->
## fastdb4py (Python binding)

### Unreleased P5 clean cut

- **BREAKING:** the duplicate Python payload authority, feature-discovery
  generator, requirement/allocator facade, and pre-0.2 engine spelling are
  removed without aliases. `RecordEngine` is the final standalone AoS record
  name; `ObjectEngine`, feature metadata, `FastSerializer`, view ownership, and
  materialization remain explicitly standalone helpers.
- `fastdb4py.payload` is the official Python projection of the C++ Core-owned
  portable compiler/runtime and four-target ArtifactSet generator.
- `fdb codegen SPEC.json --target cpp|rust|python|typescript --output DIR`
  writes only Core-returned artifacts into a new destination tree.
- The destination-path safety check now preserves the same Windows
  reserved-name, trailing-dot/space, alternate-stream, and forbidden-character
  rejection on Python 3.10-3.12, where `ntpath.isreserved` is unavailable.
- Fresh local P5 readiness passes the current and minimum-Python source suites,
  independently built sdist/wheel inventories, and isolated installed-wheel
  suites. The exact results and non-SWIG Python 3.10 build warnings are recorded
  in Issue 0002.
- The source remains version `0.1.22`. These entries are local, unreleased
  clean-cut work and do not claim a version bump, tag, publication, hosted
  pass, or 0.2.0 release.
- Older entries below are retained as historical 0.1.x evidence. Where their
  public surfaces conflict with this section, they are superseded rather than
  current instructions.

### Removed
- **BREAKING**: Deleted `Feature` base class, `ORM`, `ORM2`, `TableDefn`, `ClassSchema`, `FeatureRefList`, `BaseFeature`, `parse_defns`, `get_all_defns`, `get_class_schema`, `make_inlined_dispatch`, `make_batch_inlined_dispatch`, and the `orm._graph` module. Use `@feature` decorator with `ColumnEngine` (columnar/truncate workloads) or `ObjectEngine` (object-graph/serializer workloads) instead. The `feature` and `orm` subpackages now expose only the new minimal surface.

### Changed
- `@feature` decorator now accepts `np.ndarray` field annotations (handled via `FastSerializer` buffer layers).
- `FastSerializer` no longer recognises pre-v2.0 `Feature` subclasses; only `@feature`-decorated classes are accepted.
- Python table rows returned from `Table` now behave as backed `@feature` views instead of detached copies, so scalar numeric field writes can update native storage when the view is writeable.

### Added
- Generic Python call-db runtime APIs: `encode_call_db(...)`, `decode_call_db(...)`, `view_call_db(...)`, `FastdbCallDbBinding`, `FastdbCallDbTable`, scalar field and array item descriptors, retained `FastdbCallDbView`, and scalar `FastdbCallDbArrayView`. This gives Python parity with the existing generic TypeScript call-db runtime while keeping C-Two-specific CRM planning, route identity, bridge derivation, and helper generation outside FastDB.
- `Layout(..., name=...)` for constructing fixed tables with integration-defined logical table names, plus `try_export_call_db(...)` for exact single-table `Batch[Feature]` call-db exports that can reuse an existing buffer before falling back to `encode_call_db(...)`.
- `prepare_call_db(...)`, `encode_call_db_into(...)`, and `FastdbPreparedCallDb` for transport-neutral caller-provided-buffer writes. The first planned build path supports multi-slot columnar call-db payloads and imports compatible backed `Batch[Feature]` layers without per-row or per-column repack.
- `fdb codegen --ts <input_dir> <output_dir>` CLI command: auto-generates TypeScript `Feature` classes from Python Feature definitions, with full type mapping, cross-file import resolution, cycle detection (lazy refs), and topological ordering.
- `FdbViewOwner`, `FdbViewInvalidatedError`, `FdbViewWriteError`, and `fdb.invalidate(...)` for explicit backed-view lifetime management in reusable-buffer integrations.
- `fdb.materialize(...)` and `Table.to_owned()` for recursively detaching FastDB-managed table, row, column, NumPy, and bytes views before retaining data beyond a backing-buffer lifetime.
- Free-threaded Python (PEP 703) support: module-level caches (`get_class_schema`, serializer schema, ColumnAccessor) are now safe under concurrent access; CI tests against Python 3.13t.
- Thread-safety test suite (`test_free_threading.py`): 12 tests covering schema cache, serializer, ColumnAccessor, Feature instances, ORM lifecycle, and mixed-workload stress under concurrent threading.
- `FastSerializer` numpy ndarray buffer layer support (`__fastser_buf__`): numpy arrays are now serialized via dedicated fastdb layers using `memcpy`-level writes and `np.frombuffer` loads, achieving 5–8× speedup over list-based paths for large arrays. Supports float64, float32, uint32, int32, uint16, uint8 dtypes and 1D/2D/3D shapes.
- `FastSerializer.loads_shm(shm_name, length, offset, root_type)`: deserialize a Feature directly from a named shared memory segment without copying to an intermediate `bytes` object. Returns a fully detached Feature (pure Python mode) after closing the shared memory mapping.
- **Native list columns**: `List[F64]`, `List[U32]`, `List[I32]`, `List[F32]`, `List[U8]`, `List[U16]`, and `List[SomeFeature]` are now first-class column types in the ORM. Features with list fields are stored directly in shared-memory ORM layers — no `FastSerializer` needed. Accessing `feature.my_list` returns a zero-copy NumPy array (numeric) or a lazy `FeatureRefList` (refs) backed by C++ memory. Cyclic object graphs are supported via two-pass DFS writing and back-edge patching.
- `ColumnEngine.truncate()` now accepts `STR` fields, exposes them through a dedicated `StringColumn` wrapper with bulk `fill()` / `fill_utf8()` APIs, and lets fixed tables batch mixed numeric + `STR` payloads through `Table.fill(**cols)`.
- Python docs and benchmark now show the two UTF-8 truncate ingest tiers: high-level `tbl.fill(..., name=[...])` and advanced `pack_utf8_column([...]) + tbl.column.name.fill_utf8(...)`, with benchmark output split into raw-string vs prepacked paths.

### Performance
- Raw `STR` writes now route `tbl.fill(..., name=[...])` through a native string-column batch API in the C++ core, reducing Python-side UTF-8 packing overhead while preserving `pack_utf8_column(...) + fill_utf8(...)` as the advanced path.
- `FastSerializer` numeric list encoding/decoding now uses numpy instead of `struct.pack`/`struct.unpack`, yielding ~64% faster List[U32] dumps for N=10000.
- `FastSerializer` loads path: lazy initialization of auxiliary layer data, eliminated redundant schema lookups in scalar read path.
- Overall `FastSerializer` geometric mean improvement: **32%** (44.26 → 30.09 µs across all test cases).
- `FastSerializer` numeric lists (`List[F64]`, `List[U32]`, `List[I32]`) now route through dedicated `__fastser_buf__` buffer layers using `struct.pack` for dumps and `np.frombuffer` for loads, achieving ~39% speedup for complex Features.
- `FastSerializer` type discovery (`_discover_types`) is now cached per root type, eliminating redundant type-hint traversal on repeated `loads()` calls.
- `FastSerializer` buffer layer references now store absolute database layer indices, enabling O(1) direct layer access on loads (eliminates full layer scan).
- `FastSerializer.dumps()` pre-computes `ref_traversal_fields` per class schema, skipping scalar/numeric-list fields during `register()` traversal.
- Cumulative `FastSerializer` improvement on complex PointCloud benchmark: **54%** (153.93 → 70.01 µs geo-mean); loads at N=10000 is now **21× faster than pickle**.

### Fixed
- Checked FastDB table, row, numeric-column, string-column, and bytes-column views now raise after their owner is invalidated, preventing stale child views from silently surviving a released backing buffer.
- `table(..., writeable=False)` now enforces explicit read-only behavior for both row field writes and numeric column writes, even when no checked lifetime owner is provided.
- `ColumnEngine.truncate()` now preserves later tables in mixed layouts when an earlier `STR` column is still empty at combine time.
- `ColumnEngine.truncate()` fixed-table writes now route mixed numeric + `STR` `Table.fill(**cols)` batches through the retained truncate build, with upfront length validation, shared `StringColumn.fill()` / `fill_utf8()` plumbing, and no Python-side whole-database rebuild for string columns.
- SWIG/Python bindings now expose UTF-8 string-column reader APIs (`get_field_as_string_view`, `get_string_column_offsets`, `get_string_column_data`) for upcoming `ColumnEngine` string-column integration work.
- `fdb codegen --ts` no longer warns or skips when the same class name (e.g. `Point`) appears in different `.py` files. Each file is treated as an independent module; all classes are generated in their respective `.ts` files.
- `_schema.py`: `WeakKeyDictionary` reads moved fully under lock to prevent data races in free-threaded Python; `cls.__dict__` remains the lock-free fast path.
- `serializer.py`: `_CLASS_SCHEMA_CACHE` reads moved fully under lock (removed unsafe lock-free pre-check).
- `table.py`: `ColumnAccessor._name_cache` cold-path writes now protected by a per-instance lock.
- `feature.py`: `_cache` dict changed from lazy `None` to eager `{}` allocation, eliminating a race window in `_get_cache()`.

### Changed
- `setup.py` now auto-detects `Py_GIL_DISABLED` and passes the flag to the CMake build.
- CI matrix expanded from Python 3.12-only to include Python 3.13t (free-threaded, `continue-on-error`).
- SWIG interface: long-running pure C++ operations (`load`, `post`, `save`, `truncate`, `getFieldsAsDoubles`, `setFieldsFromDoubles`) now release the GIL via `%feature("threadallow")`; `copy_to_buffer` releases GIL during `memcpy`.
- Build system: `pyproject.toml` now requires `swig>=4.4` (was `>=4.0`); CMakeLists.txt passes `-nogil` to SWIG when building on free-threaded Python, enabling automatic `Py_MOD_GIL_NOT_USED` declaration.

### Historical releases (pre-CHANGELOG)

- **2026-03-17 (Release 0.1.13)**: Added batch scalar field API (`read_all_scalars` / `write_all_scalars`) with up to 12× speedup over per-field access.
- **2026-02-28 (Release Improvement)**: Fix bugs related to build process in Windows. (PR #20)
- **2025-12-31 (Bug Fix)**: Fixed an issue where shared memory segments were not being properly unregistered from the resource tracker upon closing, which could lead to resource leaks. (PR #17)
- **2025-12-15 (Release Improvement)**: Enabled distribution of pre-compiled binary wheels for macOS (Intel/Apple Silicon) and Linux (x86_64/aarch64), eliminating the need for local compilation tools during installation. (PR #15)
- **2025-12-10 (Bug Fix)**: Fixed the data type mapping for `U32` fields in Python bindings to ensure correct representation as unsigned 32-bit integers in NumPy arrays. (PR #13)
- **2025-12-10 (Performance Improvement)**: Modified `ORM.truncate()` to support directly allocating features without initializing them for performance consideration. Note that this change may have side effects; please test thoroughly. (PR #11)
<!-- END:fastdb4py -->

---

<!-- BEGIN:fastdb4ts -->
## fastdb4ts (TypeScript/WASM binding)

### Unreleased P5 clean cut

- The duplicate TypeScript RPC payload authority and its root/package exports
  are removed without aliases. `fastdb4ts/payload` remains the official
  WebAssembly projection of the same C++ Core ABI.
- Standalone schema/feature metadata and `FastSerializer` retain explicit
  non-portable boundaries.
- Fresh local P5 readiness passes 57 TypeScript/Wasm tests, the exact 41-file
  packed-package inventory and smoke, exact ABI-117, and the independent Core
  Wasm runtime receipts.
- The source remains version `0.0.3`; no tag, publication, hosted pass, or
  release is claimed. Older entries below are retained as historical 0.1.x
  evidence.

### Performance
- `FastSerializer` dumps: TypedArray bulk write for numeric lists replaces per-element DataView calls (~15% speedup).
- `FastSerializer` dumps: pre-allocated `ByteWriter` with `ArrayBuffer` + `DataView` replaces chunked `Uint8Array[]` concatenation.
- `FastSerializer` dumps: removed unnecessary `O(n log n)` object sort — registration order already correct.
- `FastSerializer` dumps/loads: module-level `TextEncoder`/`TextDecoder` reuse eliminates repeated constructor overhead (~7% speedup).
- `FastSerializer` dumps: `register()` now uses pre-computed `refTraversalFields`, skipping non-ref fields during graph traversal.
- `FastSerializer` loads: numeric `objectCache` key `(layerIdx << 20 | featureIdx)` replaces string concatenation; `layer.name()` results cached.
- Cumulative `FastSerializer` improvement: **~25%** (99.02 → ~74.50 µs geometric mean on PointCloud benchmark with STR + U32 + F64 + listOf(F64) + listOf(U32) + listOf(STR)).

### Historical releases (pre-CHANGELOG)

- **2026-03-18 (fastdb4ts rollout)**: Added the `fastdb4ts` TypeScript/WebAssembly binding, including isolated Emscripten build infrastructure, Embind bridge layer, ORM/table/column APIs, graph serializer support, root-level TypeScript tests, npm packaging flow, and scoped CI for Python/TS/core changes.
<!-- END:fastdb4ts -->

---

<!-- BEGIN:fastdb-core -->
## fastdb C++ core

### Unreleased portable-payload foundation

- P4 is locally frozen at the exact 117-symbol portable C ABI with equal
  C++/Rust/Python/TypeScript-Wasm projections and deterministic Core-owned
  four-target in-memory code generation.
- P5 Tasks 1-7 remove duplicate authority, install the exact executable
  clean-cut policy, and pass the fresh local native, sanitizer/TSan, Rust,
  Python 3.10/current package, generated-output, TypeScript/Wasm, package, and
  documentation readiness matrix. The P5 local clean cut is complete; C-Two
  downstream composition is the next owner slice. Package versions are
  unchanged, and no hosted pass, push, tag, publication, or 0.2.0 release is
  claimed.
- Older entries below remain historical implementation evidence and are not a
  current public-surface inventory.

### Added
- Locally completed and froze the P3 ordinary `object_graph.v1` C++ Core and
  C/C++ runtime at the exact 105-symbol C ABI. The runtime covers all V1
  values, graph roots/refs, sharing/cycles, exact profile-2 bytes and hardened
  open, truthful direct/staged final backing, checked views/invalidation,
  detached reachable-closure materialization, the 16-seed graph-aware
  robustness/fuzz corpus, and full Core WebAssembly graph proof. D1 is closed
  by the executable no-full-image direct evidence. This is unreleased local
  foundation work: P4 projections/codegen, P5 clean cut, hosted CI, version
  change, tag, publication, and 0.2.0 release remain open.
- P1 `fastdb.payload.v1` compile/query support and the P2 record
  binary/runtime/lifetime implementation in the C++ Core, exposed through an
  exact 99-symbol pure-C `fdb_payload_v1_*` ABI and a header-only C++17 RAII
  facade. P2 covers every non-`ref` record value composition, immutable plans,
  heap/external backing, deterministic build/open, checked access,
  materialization, and invalidation.
- Native ABI allowlist, deep object/shared-child lifetime regressions, a
  Clang/ASan/UBSan libFuzzer compiler harness and seed corpus, and GitHub
  Actions definitions for Linux x86-64, macOS arm64, and Linux sanitizer/fuzz
  gates.
- Workflow definitions for the full native P2 suite, exact native/wasm ABI-99
  checks, Emscripten Core/C/C++ runtime proofs, and exact sdist/wheel inventory
  plus seven-diagnostic legacy SWIG checks. The path-aware aggregate is covered
  by an exhaustive scope/result truth table.
- A public Emscripten source-build exception contract: the real `fastdb` CMake
  target compiles Core catch sites and propagates JavaScript-based
  `-fexceptions` to C++ consumers and final links without adding the C++ flag
  to pure-C compilation. A single-thread runtime-ABI test proves injected
  failures return stable C statuses; pthread behavior is not claimed by it.
- A deterministic public-C binary-open robustness runner, matching
  coverage-guided `fuzz_payload_open` target, reviewed 10-seed valid/malformed
  corpus with reproducible hashes, and an executable mapping for all 14
  mandatory malformed/runtime-lifetime classes.

Task 11 complete fresh local gates are green, and its same-reviewer final P2
review reports zero Critical, Important, or Minor findings after closing both
initial Important findings. P2 is locally complete and frozen. Object-graph
runtime, Rust/Python/TypeScript-WASM portable projections, and payload code
generation remain open in [Issue
0002](docs/issues/0002-portable-payload-foundation-implementation-status.md).
The public call-db/`ColumnEngine` surface remains 0.1.x migration input until
the planned 0.2.0 clean cut; this change does not bump a package version or
claim a 0.2.0 release. Only capabilities deliberately deferred beyond 0.2.0
belong to [Issue 0001](docs/issues/0001-portable-payload-deferred-capabilities.md).

- **Native list column support**: `ftList=12` field type with backwards-compatible wire format. New public API on `FastVectorDbLayerBuild`: `add_list_field(name, element_type)`, `set_field_list_numeric(idx, data, nbytes)`, `set_field_list_refs(idx, refs, count)`, `update_feature_ref(feature_idx, field_idx, ref)`, `update_list_ref_at(feature_idx, field_idx, list_idx, ref)`. New public API on `FastVectorDbFeature`: `getFieldAsListView(idx)`, `getFieldListSize(idx)`, `getFieldListRefAt(idx, list_idx)`. Wire format: `element_type` field added in 2 previously-unused padding bytes of `field_desc_ex_t`; `n_list_fields` in `layer_header_t`; list data section appended after wstrings in each layer binary. Fully backwards-compatible — old databases with zero-filled padding read as no list data.

### Fixed
- `FastVectorDbLayer` now reads varlen UTF-8 string columns (`ftSTR + size=0`) from trailing offsets/data sections and exposes zero-copy reader buffers for per-row string views and whole-column offsets/data access.
- Empty truncated UTF-8 string columns now serialize valid offset tables, preventing later layers from being misaligned in multi-layer databases.

### Changed
- SWIG interface (`fastdb4py.i`): added `%feature("threadallow")` for pure C++ operations and `Py_BEGIN_ALLOW_THREADS` around `copy_to_buffer` memcpy, improving multi-threaded throughput and preparing for free-threaded Python.
- CMakeLists.txt: SWIG invocation now conditionally passes `-nogil` flag when `Py_GIL_DISABLED` is set, leveraging SWIG 4.4+ native free-threading support.
- `FastVectorDbFeatureRef` struct moved from private header (`FastVectorDbBuild_p.h`) to public header (`fastdb.h`) so SWIG and external consumers can access `ilayer`, `ifeature`, `ifeatureH` fields directly.

### Historical releases (pre-CHANGELOG)

- **2026-03-18 (Documentation refresh)**: Reorganized binding-specific documentation into dedicated subdirectory READMEs. The root README now focuses on project-level overview, while detailed Python, TypeScript/WASM, and C++ core documentation lives in `python/README.md`, `ts/README.md`, and `fastcarto/README.md`.
- **2026-03-17 (Release 0.1.13)**: Fixed two C++ correctness bugs in the batch field read/write API: (1) `getFieldsAsDoubles` now correctly handles U8/U16/U32/I32 fields (previously returned NAN); (2) `set_field_value_t` now correctly writes U16N normalized fields (missing `memcpy` caused silent data loss).
- **2026-03-04 (Release 0.1.12)**: Fixed a critical issue where loading large database files (> 2GB) on Linux/Unix systems would fail to read the complete file, leading to missing tables or data corruption. The file reading logic has been improved to correctly handle partial reads for large files. (PR #23)
- **2026-03-04 (Memory Overflow Improvement)**: Enhanced the `MemoryStream` implementation to handle large data sizes exceeding 4GB without causing size overflow in `chunk_data_t.size` (u32). This improvement allows for more robust handling of large datasets in memory. (PR #22)
- **2025-12-10 (Bug Fix)**: Fixed an out-of-bounds access issue in `FastVectorDbLayer::Impl::getFieldOffset()` when the field index is equal to the field count. (PR #12)
<!-- END:fastdb-core -->
