# CHANGELOG

<!-- version list -->

## v0.53.0 (2026-12-22)

### Bug Fixes

- **preview**: A machine starts static previews only (#148 stopgap)
  ([`c5ad08b`](https://github.com/Callosemic/insetu/commit/c5ad08bb7ad359c521f77eec98ee4944e3919b49))

### Documentation

- **bridge**: List the breaking changes in 0.53.0
  ([`333bd0b`](https://github.com/Callosemic/insetu/commit/333bd0be713fc045f62ee7b9c581894ef785a02a))

### Features

- **bridge**: A held live apply has its own status, held_for_review
  ([`eb59db2`](https://github.com/Callosemic/insetu/commit/eb59db2f79347cf2746c32941f1c64fba3c8bfff))

- **bridge**: Exact patch URIs, person-only confirmations, session-scoped machine writes and
  read-only MCP
  ([`9824130`](https://github.com/Callosemic/insetu/commit/9824130799b524a997c14fa31152a2a4665b96a7))

- **bridge**: Five stages on akasa identities, one batch door, read-only sets under session leases
  ([`1ebbed0`](https://github.com/Callosemic/insetu/commit/1ebbed0930043127ba1f437a5f1e5d38c6f80c0d))

- **cartographer**: Keep CODE_INDEX markers in the ledger, not the index
  ([`a28c3c6`](https://github.com/Callosemic/insetu/commit/a28c3c6f5dffe4c715cc1915a3d5e4c36b47ef19))

- **write-gate**: Gate-fix round 4: authorship, protected configuration, every writer declared
  ([`fd4a689`](https://github.com/Callosemic/insetu/commit/fd4a689734ec8f5a143b5b341abb375186120aa8))

### Breaking Changes

- **bridge**: Needs akasa>=0.16.0,<0.17. InSetuContext.resolve_path takes keyword-only real_path=
  and returns None for a bare or relative path (the is_absolute_artifact flag is gone). A path that
  doesn't resolve to a file identity, or isn't written as its canonical URI, is refused. No path in
  a patch follows an earlier move. The session rule checks read-only first with nothing exempt, so
  upkeep, protected files and control folders no longer skip it.


## v0.52.0 (2026-12-17)

### Bug Fixes

- **offline**: Send queued edits while online and keep every startup module offline
  ([`023bbbc`](https://github.com/Callosemic/insetu/commit/023bbbc8e41a917148a5f12cc4e6c8ed3ddac500))

- **system**: Keep the offline copy when UI Refresh cannot reach the server
  ([#151](https://github.com/Callosemic/insetu/pull/151),
  [`6960a0f`](https://github.com/Callosemic/insetu/commit/6960a0f9bbc304b98d4822ca23308440df9396f9))

- **testing**: Start the release profile with bash so the Tests tab can run it
  ([`3cf565f`](https://github.com/Callosemic/insetu/commit/3cf565f07cee34765a9cc39de34bec11fdad486a))

### Features

- **testing**: Run named test profiles from the Tests tab; release check as a profile
  ([`8b70efd`](https://github.com/Callosemic/insetu/commit/8b70efdcb89264dc5cdd775bc44e1523bd0f362a))


## v0.51.0 (2026-12-17)

### Bug Fixes

- **fitness**: The exec-route rule follows helpers across modules
  ([#129](https://github.com/Callosemic/insetu/pull/129),
  [`45596c0`](https://github.com/Callosemic/insetu/commit/45596c0a89f03e18e7a5ae5d32e22b77dceccd88))

- **fs**: Machines can't read a repository's git folder
  ([#145](https://github.com/Callosemic/insetu/pull/145),
  [`a839ae5`](https://github.com/Callosemic/insetu/commit/a839ae54c621f816fe76762d6023d0d6ca2141c9))

- **git**: No machine can make git run a command
  ([#142](https://github.com/Callosemic/insetu/pull/142),
  [`696bad2`](https://github.com/Callosemic/insetu/commit/696bad24018c39df494dd425c3ce2525cf8704fd))

- **llm**: Disable the claude CLI driver until it runs sandboxed
  ([`98d8406`](https://github.com/Callosemic/insetu/commit/98d8406e60be306cf907a00329e819a167183886))

### Features

- **agent**: A2.8 Part 2a: canonical plan URI ingress, session JSON healing, gather plan isolation,
  exact caller search
  ([`bc48f77`](https://github.com/Callosemic/insetu/commit/bc48f774839c5b5cf7bd7e5e4e9e296425a78e9c))

### Testing

- **fitness**: Lower akasa/akasa/vfs.py ceiling to 935
  ([`f923aac`](https://github.com/Callosemic/insetu/commit/f923aacef8980f3c9fbe088f6137cfde3a41bb71))


## v0.50.0 (2026-12-13)

### Features

- **protected-changes**: An append-only, signed audit log, protected writes checked by ticket,
  insetu audit verify and a boot check (#48, #47)
  ([`7f13e76`](https://github.com/Callosemic/insetu/commit/7f13e769536d516c127230831587dca6d9d3d0f8))


## v0.49.0 (2026-12-12)

### Features

- **agent**: A2.8 Part 1, the step state
  ([`fccaf50`](https://github.com/Callosemic/insetu/commit/fccaf509137e5efb60904fd0761a7f639d115288))

- **git**: Branch identity, the master/main fix, and visibility hooks
  ([`051b0a1`](https://github.com/Callosemic/insetu/commit/051b0a1f6d6f5971a5edad2dc3296b5802b90218))


## v0.48.0 (2026-12-08)

### Documentation

- **readme**: Finish R1 top section (screenshots, CI badge, status, tests, how it's built), and
  testing.md for testing suite
  ([`58c81d7`](https://github.com/Callosemic/insetu/commit/58c81d7a84923ef9765d22e362cb6423a80a676a))

### Features

- What machines may do (origins and authority)
  ([`85174d2`](https://github.com/Callosemic/insetu/commit/85174d2e0560de4a41a03b4287fc292eb929f98e))

### Breaking Changes

- MCP clients and routines can no longer read or write extension settings, save LLM profiles or the
  workspace configuration, create, switch or delete workspaces, browse host folders, toggle offline
  caching, save tracker vocabulary, execute or delete hooks, read one test run's detail, or call
  system.reboot or mcp.rpc. A machine's preview start keeps nothing and may not change bind host,
  CORS, Tailscale or auto-start. The master key is no longer shown in Settings: use Copy key.


## v0.47.0 (2026-12-06)

### Features

- **testing**: Add Tests tab, test_run card, Bridge/Chat surfaces, and handoff test output
  ([`a63367b`](https://github.com/Callosemic/insetu/commit/a63367b0d33214166f9fa13984bfe178751b231a))

- **testing**: Add unified background test runner and retire legacy bridge/agent test routes
  ([`0335b60`](https://github.com/Callosemic/insetu/commit/0335b606fc8403280e00007b4a8bf95399a2112c))

- **tests**: Run the suite on pytest with kiemma 0.1.0; require akasa 0.13
  ([`15103cf`](https://github.com/Callosemic/insetu/commit/15103cfef069dc161db4a98c5f5b8d1ce5be28ff))

### Refactoring

- **testing**: Migrate TestingStore to getJson/postJson and SutramApiError
  ([`b98e483`](https://github.com/Callosemic/insetu/commit/b98e483019ea33abf68cdb7a00da055b0f473d8c))


## v0.46.1 (2026-12-03)

### Bug Fixes

- **deps**: Require akasa 0.12.1 so test resets wait for background hooks
  ([`8c772c1`](https://github.com/Callosemic/insetu/commit/8c772c1f7515c23e90eb8a90e5699518d84edac4))


## v0.46.0 (2026-12-03)

### Features

- **agent-bridge**: Attribute bridge/LLM records to session_id and enforce LLM call origins
  ([`66f1612`](https://github.com/Callosemic/insetu/commit/66f1612399a9dc5feec3f8dbe77ea54a3913b615))


## v0.45.1 (2026-12-02)

### Bug Fixes

- **agent**: Draft the next plan step instead of sending it, and fix #41 test-first through the
  agent
  ([`7bc370a`](https://github.com/Callosemic/insetu/commit/7bc370a20477b405b703cba19d798612b072fdaa))

### Testing

- Report VFS resolution when the full-suite flake fires
  ([#47](https://github.com/Callosemic/insetu/pull/47),
  [`545362d`](https://github.com/Callosemic/insetu/commit/545362daa56c4fcb1a4227c889d2a3ac63a3eaa9))


## v0.45.0 (2026-12-01)

### Bug Fixes

- **security**: Hide command-running routes from MCP; harden cronic and dev SQL
  ([`7955dc0`](https://github.com/Callosemic/insetu/commit/7955dc0ae3164de7a3fc47cab93b69f97f7e6e35))

### Documentation

- **plans**: Archive the R1 card-actions brief
  ([`b52e196`](https://github.com/Callosemic/insetu/commit/b52e196f73c7843acc371c7e90a22cd904b8e0cc))

- **readme**: Put the demo clip at the top and retire "Developer OS" for inSetu Workbench
  ([`c697be3`](https://github.com/Callosemic/insetu/commit/c697be3147f1eac2538a4389ae9d541321e5c7da))

### Features

- **agent**: Append-only forward rewind with a single-reader session ledger
  ([`0999436`](https://github.com/Callosemic/insetu/commit/0999436a56383e7b200d2831c985228dd4c65a6d))

- **agent**: One writer for the session tables and atomic turn settlement (A2.9)
  ([`b80b054`](https://github.com/Callosemic/insetu/commit/b80b0545f951275958fe13e188d6afd7364caa90))


## v0.44.0 (2026-11-20)

### Features

- **gather**: The Quickpack deck with sizes and kinds, a labeled bridge bar, and pastes that skip
  the protocol's examples
  ([`c0345b1`](https://github.com/Callosemic/insetu/commit/c0345b1a4da3558bcaa6e986d04b19852523a4d3))


## v0.43.0 (2026-11-20)

### Features

- **bridge**: Say Apply instead of Commit, and adopt sutram 2.12.0 column bands
  ([`f07dfc8`](https://github.com/Callosemic/insetu/commit/f07dfc808cbbeafd3233211d1e5e1f2f998f4d85))


## v0.42.0 (2026-11-19)

### Features

- **shell**: Integrate single-row col-header, unified gear menu, global repo pin SSOT, and
  gesture-safe clipboard
  ([`bfccab8`](https://github.com/Callosemic/insetu/commit/bfccab8d24726d8a3d7ee6e8535936726d67606d))


## v0.41.0 (2026-11-19)

### Features

- **cards**: Implement Send variant set, corePrompts, and polymorphic chunk SSOT
  ([`3b2fd22`](https://github.com/Callosemic/insetu/commit/3b2fd22bac2e5e5697be933eb338836d513284b6))


## v0.40.0 (2026-11-19)

### Bug Fixes

- **security**: Seal attestation grants to the install so a cloned store grants nothing
  ([#28](https://github.com/Callosemic/insetu/pull/28),
  [`a40696f`](https://github.com/Callosemic/insetu/commit/a40696fab9a13bc6755f2d208af349ff17827e8f))

### Features

- **dev**: Dev mode switches on only with a restart
  ([`43ba023`](https://github.com/Callosemic/insetu/commit/43ba0238a4c9d0f530082339a53abf3e9522f17d))


## v0.39.0 (2026-11-18)

### Build System

- **deps**: Require akasa 0.11.1 and vendor sutram 2.9.0
  ([`1ede5d3`](https://github.com/Callosemic/insetu/commit/1ede5d309ad18870c1e02ef7953896271f7c3204))

### Features

- **agent**: Unify RoutineEnvelope and LLM compute contract, add msg:// turn dossiers, conversation
  rewind, and AkasaBackendAdapter transport
  ([`12e1fc2`](https://github.com/Callosemic/insetu/commit/12e1fc2f954d663399119b22238ae05da0c1a853))

- **dev,extensions**: Dev console capture and scrubbed error tables, extension BoundedCache, fitness
  rules
  ([`bc4783f`](https://github.com/Callosemic/insetu/commit/bc4783fd71c141e8cb2081358d01f3821b86bf2f))


## v0.38.0 (2026-11-13)

### Bug Fixes

- **update,hooks**: Tag status artifacts with repo and guard against stale repository status replies
  ([`7977616`](https://github.com/Callosemic/insetu/commit/797761640558a766e6725fb5803efd591fa207f9))

### Features

- **agent**: Decompose agent/llm orchestrators and add web-chat delta packing and dual-track session
  ledger
  ([`e4a468e`](https://github.com/Callosemic/insetu/commit/e4a468e8bcaa819e562bd66b3f985e5c683f5040))

- **core**: Add shared-clone index claims, multi-scheme lens projector, VFS share cache, and python
  floor gates
  ([`32ccc13`](https://github.com/Callosemic/insetu/commit/32ccc13223a18675a9c9bbecfa5c4488b979a535))


## v0.37.1 (2026-11-10)

### Bug Fixes

- Test battery
  ([`56b0f90`](https://github.com/Callosemic/insetu/commit/56b0f90f1ce34059385da8403a252be381c5ffe2))


## v0.37.0 (2026-11-10)

### Bug Fixes

- **core_system**: Enforce HUMAN_ORIGINS attestation allowlist, boot import retry classification,
  and single-scan mustache interpolation
  ([`eeb4060`](https://github.com/Callosemic/insetu/commit/eeb4060018d072ba89f291d5066ce45d1a39c82f))

- **deps**: Update akasa version pin
  ([`0b166c5`](https://github.com/Callosemic/insetu/commit/0b166c5cec3990265563807c48ec2157be9e9f4b))

- **ext_knowledge**: Migrate citations search to bindJobAction and fix ingest new-file modal
  property
  ([`671bc7c`](https://github.com/Callosemic/insetu/commit/671bc7c6cc749c2f4d7621fc1d9617a90ee18139))

- **ext_management**: Replace blocking alerts with status notifications and guard modal close in
  ext_hooks.js
  ([`7c0ccef`](https://github.com/Callosemic/insetu/commit/7c0ccef668a3076251b25fe12cd6cb9e2d50ab6d))

### Documentation

- **insetu**: Update CODE_INDEX.md, engineering standards, topology inventory, and ADR 0104
  ([`179798c`](https://github.com/Callosemic/insetu/commit/179798c2f706d8f1360722b2e9827c42913aa0a9))

### Features

- **app_shell**: Stamp deterministic build IDs and add offline/lifeboat boot recovery controls
  ([`866a2f4`](https://github.com/Callosemic/insetu/commit/866a2f46959cf3688632e815044c8e3e52f0b1bd))

- **core_ai_bridge**: Decompose agent/llm modules, add 3-tier bridge repair, sandwich healer, and
  staged patch stacks
  ([`44fb329`](https://github.com/Callosemic/insetu/commit/44fb3297776e4dbcdc943ed49ca2081c8be4bdc5))

- **core_pipeline**: Add MarkdownLanguageProvider, tree-sitter JS extraction, ctx_events, and
  clean_conflicts
  ([`ede97e8`](https://github.com/Callosemic/insetu/commit/ede97e857d8db600309056af185c197a814c7add))

### Refactoring

- **core_vfs_editor**: Extract fs_store.js and fs_editor_projection.js and cap human-only
  fs/download_zip
  ([`bc9603b`](https://github.com/Callosemic/insetu/commit/bc9603b43ace776bc39b6e7c4a59b367701e7161))

### Testing

- **tests_fitness**: Add EXTENSION_EXECUTION_FRAME_ORIGIN_BAN and update Wave 3 module line ratchets
  ([`324eb86`](https://github.com/Callosemic/insetu/commit/324eb865e3517a62305814d7982b9bf91432f985))

- **tests_unit**: Add Markdown AST, 16-DB pool, sandwich healer, boot import retry, and
  HUMAN_ORIGINS tests
  ([`da46693`](https://github.com/Callosemic/insetu/commit/da466932cd58f4a5aeeaa31266470b6248a07c44))


## v0.36.0 (2026-11-08)

### Features

- **core**: Decommission workflows volume, decompose bridge/fs god-objects, and harden offline
  app-shell
  ([`b9cb170`](https://github.com/Callosemic/insetu/commit/b9cb17028003c21eb3ee6852bf9f34f6613fd124))

- **extensions**: Modernize knowledge and automation suites with S8 hook approvals, non-destructive
  CQRS sync, and global modals
  ([`e0aa60f`](https://github.com/Callosemic/insetu/commit/e0aa60fe09044fd7cb73ec6aad45f331de98caa8))

### Testing

- **fitness**: Add parallel logic parity registry, fitness linters, and review guide
  ([`8dd0bc7`](https://github.com/Callosemic/insetu/commit/8dd0bc776ccc786b68b9b3a9d4eb7f122620939b))


## v0.35.0 (2026-11-05)

### Features

- **bridge**: Implement FileTimeline Optional[str] algebra and Wave 1 system decomposition
  ([`bd421bc`](https://github.com/Callosemic/insetu/commit/bd421bc427f96c594e1e7c478cf9479db5a82d40))


## v0.34.0 (2026-11-04)

### Features

- **system**: Four-tier agent directives, repository attestation acceptance, and unified session
  protocols
  ([`1a1a832`](https://github.com/Callosemic/insetu/commit/1a1a8324fcb287f0e1b6550cce29eab9daf55499))


## v0.33.0 (2026-11-03)

### Bug Fixes

- Tests
  ([`b6af4c1`](https://github.com/Callosemic/insetu/commit/b6af4c142df80114972b439ab64e849682351623))

### Features

- **security**: S8 confirmed protected changes, unified attestation store, recovery smoke test, and
  last-good lifeboat fallbacks
  ([`803e09c`](https://github.com/Callosemic/insetu/commit/803e09c67ccc2453629a2a8dcd0a65478acc8555))


## v0.32.1 (2026-11-03)

### Bug Fixes

- Sutram vendoring
  ([`fcc5b3e`](https://github.com/Callosemic/insetu/commit/fcc5b3e3d80829831e073b8a416a8be3f226a067))


## v0.32.0 (2026-11-03)

### Build System

- **codemirror**: Code-split 39 language packs with shared lezer singletons and cryptographic
  lockfile
  ([`9dedb85`](https://github.com/Callosemic/insetu/commit/9dedb8526a7921a3d3abcddd38f64b64c1e68785))

### Features

- **ai-bridge**: Compiler-grade parser extraction, signature memoization, in-place n-1 healing, and
  web-chat handoff
  ([`6b95158`](https://github.com/Callosemic/insetu/commit/6b951581d98043a6d28ed1276e017ef464face9f))

- **app-shell**: Implement two-tier DAG fault quarantine, S8 workspace extension approvals, and
  authenticated panic triggers
  ([`f1f740f`](https://github.com/Callosemic/insetu/commit/f1f740f2408c147e66793deeee05646466236331))

- **core**: Implement interleaved AST diffs, persistent Cartographer working memory, topology sieve
  reconciliation, S8 workspace extension approvals, and zero-CSS modernization
  ([`ba19ee1`](https://github.com/Callosemic/insetu/commit/ba19ee161342d32bd059e14421f108f2d0446bbc))

- **devops**: Zero-CSS presentation overhaul, batched git cat-file pre-fetching, and topology sieve
  diff parity
  ([`3f24ebc`](https://github.com/Callosemic/insetu/commit/3f24ebc52f2b9bf8b3a713b5ae047c8936a77f12))

### Refactoring

- **core-pipeline**: Enforce sister repo accessors and canonical URI resolution in prompts and
  topology
  ([`96c2ca0`](https://github.com/Callosemic/insetu/commit/96c2ca03aa1f8940e3d694d2b6018899ca2de7c0))

- **core-system**: Optimize macro include partitioning and cache migration repository lookups
  ([`76417e1`](https://github.com/Callosemic/insetu/commit/76417e103866b09ee87dbc5bf29bb28125c5e7d2))

- **extensions**: Unify Knowledge, Content, Work, and Automation suites under Zero-CSS and sieve
  standards
  ([`ccabc04`](https://github.com/Callosemic/insetu/commit/ccabc04733a31c473f40dcd2ba2a3f990b2b451f))

### Testing

- **fitness**: Add static rules for type annotations, unmanaged polling, and component zero-css
  ([`c21ba60`](https://github.com/Callosemic/insetu/commit/c21ba606d28d5a70569da54714acd30b5dcfa7e1))

- **unit**: Add node esm loader harness, codemirror verification, and last-failed test filtering
  ([`0cb9bf0`](https://github.com/Callosemic/insetu/commit/0cb9bf0105bdfa183d3fbc194faf964b7fcb3d95))


## v0.31.0 (2026-10-30)

### Features

- Child environment confinement, repo landmarks routine integration, and mcp optional prompt
  includes
  ([`dfe1101`](https://github.com/Callosemic/insetu/commit/dfe1101da870148673dbef939ad1c4b625b8df2b))


## v0.30.0 (2026-10-30)

### Features

- Formal response schemas, post-commit test diagnostics, adaptive working-set compaction, and
  context budget HUD
  ([`e0075e6`](https://github.com/Callosemic/insetu/commit/e0075e6ed09168f6e6afb9cdd76bc47d42cd54a2))

- **preview**: Enforce loopback by default, LAN exposure leases, and human approval for custom
  commands
  ([`15b0531`](https://github.com/Callosemic/insetu/commit/15b053137cff7f5cc4ee943af2b2d82df262a273))


## v0.29.2 (2026-10-29)

### Bug Fixes

- **core**: Enforce gitignore parity on incremental topology events and re-invalidate manifest
  caches post-commit
  ([`95875b8`](https://github.com/Callosemic/insetu/commit/95875b8daa373620b88211707817a62f5a66fdca))

- **security**: Enforce bottom-layer authentication, host gatehouse, and workspace confinement in
  lifeboat
  ([`83c5bde`](https://github.com/Callosemic/insetu/commit/83c5bded6a7cad27dfa9d3db7537dc76848db396))

- **system**: Exclude dropped buckets from watermark staleness and preserve panic auth token
  ([`e8755b6`](https://github.com/Callosemic/insetu/commit/e8755b6880fefbafa3299540bf6c5a92bd7ee5ec))


## v0.29.1 (2026-10-29)

### Bug Fixes

- Pin to specific akasa releases
  ([`bfa2153`](https://github.com/Callosemic/insetu/commit/bfa2153c439a1bb94d8f8794064e656848c9cbdc))


## v0.29.0 (2026-10-29)

### Bug Fixes

- **template**: Route sharedStyles through insetu_sdk membrane in starter template
  ([`963ff2f`](https://github.com/Callosemic/insetu/commit/963ff2f7e4975d569cac6c958d786180505ad342))

- **tests**: Resolve python 3.10 hook mock shadowing and tighten frontend membrane rules
  ([`2a5a879`](https://github.com/Callosemic/insetu/commit/2a5a8793911987ccd8c064ee73041c05501cecd4))

### Features

- **agent**: Decouple llm target resolution, propagate reentrant routine handoffs, and preserve raw
  transcript history
  ([`1d140dd`](https://github.com/Callosemic/insetu/commit/1d140dd8c5a1f53017f07b764308802eb668e910))

- **agent**: Dynamic /code context scouting, interactive web-chat handoff composer, and cognitive
  profile target bindings
  ([`490dac3`](https://github.com/Callosemic/insetu/commit/490dac334f8a580b3969c9d36b907766c79481c2))

- **settings**: Add target-binding repeater controls, combobox primitives, and cognitive tier
  healing
  ([`023e859`](https://github.com/Callosemic/insetu/commit/023e8593f11e09f8344bdae9d202a308fff978a9))

### Refactoring

- **core**: Align gather and prompts with single-file frontend membrane
  ([`0f8301b`](https://github.com/Callosemic/insetu/commit/0f8301b84c687e6895decaebbddc22cdb6730500))

- **devops**: Consolidate sharedStyles imports to insetu_sdk membrane across devops suite
  ([`61ba4ab`](https://github.com/Callosemic/insetu/commit/61ba4ab837af06518b2a9eb0c3136139046b106d))

- **extensions**: Consolidate sharedStyles imports to insetu_sdk membrane
  ([`3c00cb2`](https://github.com/Callosemic/insetu/commit/3c00cb2273ac5af7c44cdaea9f9f406dbe4bbc55))

- **membrane**: Align workflow automation and task management suite with single-file frontend
  membrane
  ([`7db58e4`](https://github.com/Callosemic/insetu/commit/7db58e4ba9fb9c227d23ec55c174ce8d69bf7e06))


## v0.28.0 (2026-10-29)

### Bug Fixes

- **bridge**: Broadcast new file description so cartographer can use it
  ([`246d2e6`](https://github.com/Callosemic/insetu/commit/246d2e696eb004ff0ae97144b3f2ebdc0b7eae7e))

- **bridge**: Macro fix, vfs:// support
  ([`9995b2e`](https://github.com/Callosemic/insetu/commit/9995b2ecf1a4cb150f4c4177d4b515ed8bf2c2a7))

- **cartographer**: Capture new file description
  ([`8ab6fce`](https://github.com/Callosemic/insetu/commit/8ab6fcefc52dda9ac1ce8682ffcc8d05caa351bd))

- **flow**: Resolve relational watermark dirty status with case-insensitive bucket matching
  ([`504570c`](https://github.com/Callosemic/insetu/commit/504570c3859900988cb48d2f86891462967070fd))

- **git**: Harden diff card dirty watermark resolution and direct uri matching
  ([`1e073cb`](https://github.com/Callosemic/insetu/commit/1e073cbd7b8db982297061cf8434830594b2bd44))

### Features

- Decommission flow extension, migrate tracker settings to repeaters, and protect hooks in bridge
  ([`ca48b6e`](https://github.com/Callosemic/insetu/commit/ca48b6e27a23265d9ad1a1ad417b88d7eeda6cea))

- Remote Access WHOIS identity gateway, Callosemic stack CI battery, vendor lockfile substrate, and
  Single-File SDK membrane hardening
  ([`2d6619f`](https://github.com/Callosemic/insetu/commit/2d6619f4bc736bc37e2113b9e2e89e7921d76b88))

- Single-file frontend membrane isolation, declarative schema repeaters, and universal repeater
  secret vaulting
  ([`7365e50`](https://github.com/Callosemic/insetu/commit/7365e5061bffc22e4b01ff0cc72de7d81fa05b01))

- Universal Compute Pools, Cognitive Profiles, Markdown-as-Code Routines, and Yomama v4 Directives
  ([`34e6051`](https://github.com/Callosemic/insetu/commit/34e60514e74108e5161e26e20cb192ff9d8bc9c1))

- **cartographer**: AST symbol extraction, 3-tier docstring waterfall, and relational watermark
  settling
  ([`1dbd067`](https://github.com/Callosemic/insetu/commit/1dbd067236b0b76374a5f8cbb47345c814bdb6e8))

- **cli**: Add mcp stdio gateway and harden recovery bootloader token sync
  ([`9309a68`](https://github.com/Callosemic/insetu/commit/9309a6864b810b02982e3217aa24cd07652ee592))

- **core**: Implement AST symbol drift tracking, template overlay driver delegation, and topology
  upkeep audit substrate
  ([`544f172`](https://github.com/Callosemic/insetu/commit/544f17271ae6201f03eed15c6c706fbc888c9a99))

- **core**: Implement Yomama multi-surface shell, declarative agent routines, deferred chunk
  auto-healing, and OpenAI-compatible inference gateway
  ([`261cea1`](https://github.com/Callosemic/insetu/commit/261cea1a1c8acc3519da9b11fe6ca183d1abfa6b))

- **core**: Relational watermark derivation, MCP stdio bridge, AST refactoring directives, and
  reboot resilience
  ([`6d50f5d`](https://github.com/Callosemic/insetu/commit/6d50f5dbaacda44ee2b61cb21283b454bcb9d591))

- **devops**: Add git diff capabilities and autonomous routines, decommission tailscale extension to
  core remote gateway, and harden membrane imports
  ([`6bc0c36`](https://github.com/Callosemic/insetu/commit/6bc0c369fa1d630fbde2132475b88d5fb2104fcb))

- **mcp**: Introduce Model Context Protocol 2025-03-26 server substrate, agent orchestrator
  routines, and AST refactoring guards
  ([`cc9e17a`](https://github.com/Callosemic/insetu/commit/cc9e17a12a5b91189fff101b9e82a65ed67694d2))

### Refactoring

- **shell**: Align app chassis with sdk membrane, register sutram vendor importmaps, and brand
  selection deck
  ([`b48ad82`](https://github.com/Callosemic/insetu/commit/b48ad82127ab1c499ad5c71f7cc701e6c107051d))


## v0.27.0 (2026-10-26)

### Bug Fixes

- Gate app debug mode, harden cli profile scaffolding, and bump service worker cache version
  ([`78d0c42`](https://github.com/Callosemic/insetu/commit/78d0c429dfe673a312cac10561970f788d854d55))

- Pre-seed recovery port, harden fallback scaffolding, and align bridge parser with id headers
  ([`31ba441`](https://github.com/Callosemic/insetu/commit/31ba44149a45b3d2a54a52c7de081cc441711d19))

### Features

- Dual-representation macro previews, in-app dependency installer, and tier-2 core decoupling
  ([`27779df`](https://github.com/Callosemic/insetu/commit/27779df6b290c2bfe94513390578fdc966b4125a))

- Harden capability dispatch, recovery bridge unit tests, and ast transport linter guardrails
  ([`abca35c`](https://github.com/Callosemic/insetu/commit/abca35c624c8edd61b9d3c5b567c653c1bacd2c7))

- Modernize knowledge and support extension suite with transport decoupling, typed workers, and
  canonical routing
  ([`ce4d7ac`](https://github.com/Callosemic/insetu/commit/ce4d7ac12e9ff2617576ed7dc5a55d04d1d8cbe2))

- **core**: Harden pipeline typed worker contracts, hierarchical cartographer comments, and
  dual-representation prompt previews
  ([`0904d2e`](https://github.com/Callosemic/insetu/commit/0904d2e32f84dc5199993f39e7c5eeeb38c0ee09))

- **devops**: Modernize extension suite with flask decoupling, typed workers, and canonical routing
  ([`0c47993`](https://github.com/Callosemic/insetu/commit/0c479930ed926384bf6f3a6a327581aa9da38e9f))

- **workflow**: Modernize management suite with flask decoupling, typed workers, and canonical route
  prefixes
  ([`eafb8a5`](https://github.com/Callosemic/insetu/commit/eafb8a5c6fb4d2e6314a6739c40006f3de1b365f))

### Refactoring

- **core**: Decouple flask transport, route capability calls, and modernize bridge navigation
  ([`56c8cb3`](https://github.com/Callosemic/insetu/commit/56c8cb307dd5c6f96e4c067a3bef08404398340a))

### Testing

- **fitness**: Harden AST/JS architectural linters and expand behavioral unit tests
  ([`4917196`](https://github.com/Callosemic/insetu/commit/4917196a695aa6d5457649ce7ff7e31d9d5ee04d))


## v0.26.0 (2026-10-21)

### Bug Fixes

- Register prompts core module, resolve fallback bridge AST hygiene, and vendorize lucide
  ([`7b427c3`](https://github.com/Callosemic/insetu/commit/7b427c3b76c29fcc4f1de44740079d4d1098ed2a))

- **app**: App shell wsgi connection teardown, file descriptor scaling, and config cascade template
  parity
  ([`ea9e166`](https://github.com/Callosemic/insetu/commit/ea9e1667eefdb3d0439ad1a09f0771fd104a33c8))

- **bridge**: Resolver no-op precedence, expansion risk override, and akasa membrane isolation
  ([`cb43c4e`](https://github.com/Callosemic/insetu/commit/cb43c4e125e462397be62db2dbcb2f2c555f4dfc))

- **core**: Bound thread stack size and dynamically resolve working directory in app shell
  ([`4ccf9ce`](https://github.com/Callosemic/insetu/commit/4ccf9ce4ee04d36cb8d4896910caf1ba42ec46b9))

### Features

- Canonical URI enforcement, inter-workspace virtual mounts (ws://), 3-tier config decoupling, and
  terminal cache vacuuming
  ([`07fdb63`](https://github.com/Callosemic/insetu/commit/07fdb63ab255400fad8487281dee1a0fc9cc180d))

- Core pipeline membrane decoupling, declarative volumes, jit artifact healing, and prompts menu
  modernization
  ([`4be9610`](https://github.com/Callosemic/insetu/commit/4be9610c6dd997b10cc901b44c727e79106cce33))

- Core prompt engine, virtual module templates, job api unification, and cartographer caching
  ([`54ab9a1`](https://github.com/Callosemic/insetu/commit/54ab9a1d42a1ceb4c3a6e0ba24dc0a3542324c06))

- Encapsulate akasa kernel lifecycle, implement workspace swap fsm, 3-way occ merge, and enforce
  4-file membrane boundary
  ([`410612f`](https://github.com/Callosemic/insetu/commit/410612f85896c990113b7cc70baeb64420075537))

- Hierarchical vfs sieve, sub-bucket pattern filtering, unified settings hub, and chatbot artifact
  healing
  ([`8cfd9de`](https://github.com/Callosemic/insetu/commit/8cfd9def5bc39196700c676ead36dfc728f6a46d))

- Synchronous workspace swap FSM, 3-way OCC merge, embedded topology hub, and declarative volume
  mounts
  ([`f9c99e8`](https://github.com/Callosemic/insetu/commit/f9c99e8c042682aba251dd09f0353d93b8ff0b91))

- **extensions**: Decouple knowledge suite from akasa membrane, add declarative volumes, citations
  ioc topology, and substack publishing
  ([`67b2225`](https://github.com/Callosemic/insetu/commit/67b222598df3fa9661666712d2f5158dd572d6b6))

- **extensions**: Enable notes multi-projection windowing, pop-out sub-id hydration, and
  custom-editor component parity
  ([`5ae9075`](https://github.com/Callosemic/insetu/commit/5ae9075f16b04fb8bbc5f35fc240bd8ac92a49ac))

- **extensions**: Membrane decoupling, declarative flow volumes, JIT compilation, and tracker
  settings hub embedding
  ([`c3e4c96`](https://github.com/Callosemic/insetu/commit/c3e4c9651ac8a16eeea5fcfafeb134c7a97711d1))

- **extensions**: Modernize extension suite with canonical URIs, bindStore, and cross-workspace
  domain mounts
  ([`62dbea2`](https://github.com/Callosemic/insetu/commit/62dbea23088f185ea0870b93b4d161eb4213d5f2))

- **extensions**: Unify selector subscriptions, jobs api, repository data containment, and state
  hydration
  ([`1266538`](https://github.com/Callosemic/insetu/commit/12665388c9c8401c17ca0387bef917c8dc6c5154))

- **preview**: Package app server supervisor, add sutram vendorizer, and harden architectural
  fitness rules
  ([`e244e24`](https://github.com/Callosemic/insetu/commit/e244e24a75c3551bb8428a557a1e85a062427796))

- **preview,git,dev**: Add managed app server preview, bulk vcs push, and memory telemetry profiler
  ([`ea6c2bd`](https://github.com/Callosemic/insetu/commit/ea6c2bd47ce4546052d04846162db672d01c54b5))

- **vfs**: Atomic bulk mutation gateway, popout presence negotiation, and sutram service worker
  consolidation
  ([`552666c`](https://github.com/Callosemic/insetu/commit/552666cf0a30aee328cd84dfe9775852ed3af0a5))

### Refactoring

- **devops**: Decouple extensions from kernel membrane and harden git, term, and update lifecycles
  ([`bd88129`](https://github.com/Callosemic/insetu/commit/bd881290239c6a8b6d33e44ca83a9655c4926ec3))

- **kernel**: Encapsulate app shell lifecycle into akasa substrate and harden lifeboat fs
  ([`601cfbb`](https://github.com/Callosemic/insetu/commit/601cfbba83dece828c3ea2b1aa6eb2fca808028b))


## v0.25.0 (2026-10-15)

### Bug Fixes

- **app**: Capture bypassed extensions telemetry, allow source maps in token gate, and align AST
  imports
  ([`32824a7`](https://github.com/Callosemic/insetu/commit/32824a7062f0c6c5241dd69db4b614045c4bc87c))

- **core**: Sanitize bridge console, standardize sutram-card intent, and repair virtual list markup
  ([`5d657fa`](https://github.com/Callosemic/insetu/commit/5d657fa72a22c70c86d8f7da9be1df7b2386f143))

- **extensions**: Resolve python strip syntax, unify vfs deletion, and align semantic release parser
  precedence
  ([`3c2e6ff`](https://github.com/Callosemic/insetu/commit/3c2e6ffb6b13e581d19d4d0eb9d722a1b22b24cb))

- **git-diffs**: Git extension small format change
  ([`0c62c8a`](https://github.com/Callosemic/insetu/commit/0c62c8afeffef64a4b7ec26d9c54a270b582ab9f))

### Features

- Add universal LLM gateway, autonomous ReAct agent harness, dynamic CodeMirror vendorization, and
  VFS spatial projections
  ([`5fcd26a`](https://github.com/Callosemic/insetu/commit/5fcd26adbf1be3c0699125a6712bea4afc59f976))

- Migrate extension modals to spatial projections and standardize iconography
  ([`0758976`](https://github.com/Callosemic/insetu/commit/075897650efaf04b226df47d0288dd519fb49791))

- **core**: Implement projection popouts, occ concurrency, memoized manifest cqrs, and ast hygiene
  ([`ce74eea`](https://github.com/Callosemic/insetu/commit/ce74eea48704a9077075c19996fa4e88a6150571))

- **flow**: Dynamic volume mounting, uri coercion hook, and async compilation polling
  ([`927e08a`](https://github.com/Callosemic/insetu/commit/927e08ab339140906e3d7aca426cf2769e55dbe8))

- **vendor**: Consolidate lit bundle and harden javascript fitness guardrails
  ([`bee5c7d`](https://github.com/Callosemic/insetu/commit/bee5c7d4f4cbf3a637417d78cfe6308aadf059c1))

- **vendor**: Declare lit sub-package and virtualizer specifiers in vendor manifest
  ([`51bfc42`](https://github.com/Callosemic/insetu/commit/51bfc4287856585ee3c7d01aed82a6a6fc18a1a8))

- **vfs**: Git-aware topology ledger, real-time manifest sync, and spatial diff projections
  ([`a4743c1`](https://github.com/Callosemic/insetu/commit/a4743c1f4fd3fb8dcd3370a28a6880e397856c38))

- **vfs**: Unify polymorphic bulk entity actions, target subsumption pruning, and recursive eviction
  ([`58314b4`](https://github.com/Callosemic/insetu/commit/58314b4213f4320ed52b3a5d6d32d55886e8ac31))

### Refactoring

- Modularize cli commands, lock down app shell caching, and expand fitness suite
  ([`3dd7617`](https://github.com/Callosemic/insetu/commit/3dd76177189a09eb3362b293b2d0900704cdeca1))

- Modularize cli commands, lock down app shell caching, and expand fitness suite
  ([`90150ff`](https://github.com/Callosemic/insetu/commit/90150ff79a04e2aeafdfbc5f70d1ff05b9287606))

- **config**: Migrate AppStore subscription to selector-scoped listener
  ([`0d3179a`](https://github.com/Callosemic/insetu/commit/0d3179a55d1697742ec3b5307984145f460e15a2))

- **core**: Standardize bridge diff report projection and smart toast intent resolution
  ([`99151e9`](https://github.com/Callosemic/insetu/commit/99151e9222f2845c04d3f57c3bea25fb34b10034))


## v0.24.0 (2026-10-10)

### Bug Fixes

- **core**: Normalize VFS URI schemes, standardize Sutram button labels, and harden SSE telemetry
  event loops
  ([`72f0e21`](https://github.com/Callosemic/insetu/commit/72f0e2117803b9729e77b8aaa59c851a56753217))

### Features

- **kernel**: Implement dynamic polyglot importmap resolution and vendorization script hardening
  ([`8d11739`](https://github.com/Callosemic/insetu/commit/8d117396a3d4330b282eabe316da0996f313bfa7))

### Refactoring

- **ui**: Enforce declarative label property on sutram-btn across extensions
  ([`2e1b61e`](https://github.com/Callosemic/insetu/commit/2e1b61eb441d68dcaa249b5439014da79fa81d36))


## v0.23.0 (2026-10-08)

### Bug Fixes

- Enforce pre-swap layout eviction and purge legacy UI component aliases
  ([`fdf630e`](https://github.com/Callosemic/insetu/commit/fdf630e37cec585e6c916ad8fc235d8cd44450c1))

### Features

- **core**: Add user-space extension discovery, Lucide icon vendorization, and vendor bundle updates
  ([`b1c8713`](https://github.com/Callosemic/insetu/commit/b1c8713c827a821c6d1bfbdacf8f033f10dffe9c))

- **core**: Add user-space extension discovery, Lucide icon vendorization, and vendor bundle updates
  ([`7c6007f`](https://github.com/Callosemic/insetu/commit/7c6007fec8b5f57b42e95b4443a8c0dde4a72f00))


## v0.22.0 (2026-10-06)

### Bug Fixes

- **extensions**: Add defensive null checks for ctx.resolve_path across extension engines
  ([`bdf4c26`](https://github.com/Callosemic/insetu/commit/bdf4c26935e290096fcef870ff132455a4661456))

- **shell**: Bypass service worker in popouts and remove deprecated file modal
  ([`23b364b`](https://github.com/Callosemic/insetu/commit/23b364bde238e37ee6e7cc7ca4c427fc92193740))

### Documentation

- **extensions**: Declare OpenAPI 3.0 schemas, prompt entity actions, and hoist substrate imports
  ([`4db469a`](https://github.com/Callosemic/insetu/commit/4db469aeed6e887121538b1cfa77df2136237313))

### Features

- **core**: Fast-path web share pre-warming, quickpack caching, and VFS manifest state
  synchronization
  ([`0fba110`](https://github.com/Callosemic/insetu/commit/0fba110434428316306425b604daf05d5a90a56a))

- **core**: Multi-column viewport projections, Lucide iconography, and domain color settings
  ([`0665da4`](https://github.com/Callosemic/insetu/commit/0665da424d6ca7b16ab1bd0b2cb17e4cfdeaee13))

- **core**: Update system sdk namespace, spatial grid projection routing, and tree-sitter syntax
  fallback
  ([`1025a10`](https://github.com/Callosemic/insetu/commit/1025a10347d3bfa2dc793f2e8a126e33ce125d8c))

### Refactoring

- Optimize app.py imports, align extension template with Sutram primitives, and harden JS fitness
  linter
  ([`455621f`](https://github.com/Callosemic/insetu/commit/455621fc1fd97d818c474bdd2e7fb91321a2703a))

- Standardize ctx.resolve_path must_exist parameter across extension engines
  ([`45c55d4`](https://github.com/Callosemic/insetu/commit/45c55d4213c34742f5e0dba1c7923b7a282bab55))

- **bridge**: Align fallback_bridge block parser with Yomama comment spec and refine fitness rules
  ([`b25a78a`](https://github.com/Callosemic/insetu/commit/b25a78a3d6b8bdb7dab6b4600e744c3f6cfa92f0))

- **bridge**: Align fallback_bridge block parser with Yomama comment spec and refine fitness rules
  ([`343f742`](https://github.com/Callosemic/insetu/commit/343f742a30ac1e2017b05dfef11b1f5675032248))

- **core**: Filter mounted extensions in app shell and add path resolution linter rule
  ([`31928e3`](https://github.com/Callosemic/insetu/commit/31928e3f1f44706980a69f4837a32fe7d587115c))

- **core**: Filter mounted extensions in app shell and add path resolution linter rule
  ([`98eff05`](https://github.com/Callosemic/insetu/commit/98eff05cf01274d5b710f9f9f3b053a44d268db0))

- **core**: Hoist substrate imports, streamline SW cache purging, and add Yomama cell-id and comment
  tracking
  ([`a63e3b8`](https://github.com/Callosemic/insetu/commit/a63e3b818784a5616f954e29158f354057ad85fd))

- **core**: VFS parity action middleware, singleton file modal deprecation, and Sutram UI primitive
  standardization
  ([`1a90c5f`](https://github.com/Callosemic/insetu/commit/1a90c5fc5601710cf2f4e8e5d851c2ec546eca72))

- **extensions**: Align entity action metadata, hash routing, and URI coercion hooks
  ([`9b6217b`](https://github.com/Callosemic/insetu/commit/9b6217b94cc7466c49f507fe24a0429f1cb98105))

- **extensions**: Standardize layoutSlots icon and intent metadata across extensions
  ([`756be11`](https://github.com/Callosemic/insetu/commit/756be11f80b0e421f6b062315140c5da33f1c81a))

- **extensions**: Standardize Sutram UI primitives, Lucide iconography, SDK imports, and modal
  scrolling
  ([`ec80164`](https://github.com/Callosemic/insetu/commit/ec80164ed636306dbf41ed335d828402c66c55d4))

- **sdk**: Extend ExtensionContext.resolve_path with must_exist defensive path resolution
  ([`4b84699`](https://github.com/Callosemic/insetu/commit/4b84699f2b9f81ca454f09e7a180e8f261d95c55))


## v0.21.0 (2026-09-24)

### Bug Fixes

- Correct flow batch visibility prerequisite evaluation logic
  ([`b55bca9`](https://github.com/Callosemic/insetu/commit/b55bca9700d94832b3b0709db8b4cdba7c89f5bb))

- Enforce canonical VFS path resolution, OCC conflict VFS parity, watchdog multi-tenant isolation,
  and offline cache eviction
  ([`c2ce0ba`](https://github.com/Callosemic/insetu/commit/c2ce0baec343d20c978dd9bda0b72ec8e00f4ba8))

- Normalize config target repos, allow openapi token bypass, and enhance emergency recovery zip dump
  ([`123b9a6`](https://github.com/Callosemic/insetu/commit/123b9a6b89270464b5fa507fadf88c1ac52e658c))

- Normalize config target repos, allow openapi token bypass, and enhance emergency recovery zip dump
  ([`59f915c`](https://github.com/Callosemic/insetu/commit/59f915c93017b6fcc247014be0725b5384e8f32e))

- Workspace cancellation, topology deletion resolution, and Yomama patch routing
  ([`2fa50fe`](https://github.com/Callosemic/insetu/commit/2fa50fe396766bdb6c023c13881c42baec660969))

- **gather**: Standardize compilation DAG step chaining, step complete telemetry, and watchdog event
  exclusions
  ([`d7a8993`](https://github.com/Callosemic/insetu/commit/d7a89933e1d5378277784ec14b1ca928a8bfab12))

### Features

- Add desktop GUI shell launcher, cross-platform app shortcuts, and SSE telemetry route
  ([`67959de`](https://github.com/Callosemic/insetu/commit/67959dec9b512b52dc921ba97e3a70f0baedb3c8))

- Add desktop GUI shell launcher, cross-platform app shortcuts, and SSE telemetry route
  ([`6c4cdf0`](https://github.com/Callosemic/insetu/commit/6c4cdf01dedf2c7ed759917ff4dbc17701c643e1))

- Add OpenAPI 3.0 spec gateway, typed API contracts, universal binary execution wrapper, and
  workspace event router
  ([`1d14fbc`](https://github.com/Callosemic/insetu/commit/1d14fbc190bb8e6b684f2c42611a1ea7dd0916bf))

- Align pipeline state nomenclature, parallelize cartographer sweeps, and inject VFS error telemetry
  ([`d12f573`](https://github.com/Callosemic/insetu/commit/d12f57333a258980043d2632e9df55539dc09eed))

- Generalize system pipeline submission, introduce BucketAddress SSOT, and standardize background
  step telemetry
  ([`f9d9b66`](https://github.com/Callosemic/insetu/commit/f9d9b66bb7782f012925dfbc39ad82f31537b35e))

- Implement SSE telemetry pipeline, stage 1 RAM slew limiter, and on-demand context compilation
  ([`9c66bac`](https://github.com/Callosemic/insetu/commit/9c66bac09a5b37565c4466a04e9d7689f62804bf))

- **bridge**: Implement Yomama anchor auto-healing and preformatted text blob rendering
  ([`f8d7cec`](https://github.com/Callosemic/insetu/commit/f8d7cec6a27409551461ec4cfcbefd06fc142971))

- **core**: Enable polymorphic InSetuURI resolution, BucketAddress SSOT refinement, and SSE step
  telemetry
  ([`707d7c1`](https://github.com/Callosemic/insetu/commit/707d7c1fb7c18b0e725318f202a4872b86bdfa96))

- **extensions**: Enforce OpenAPI type contracts, docstrings, and binary execution parity across
  extension suite
  ([`90b07d5`](https://github.com/Callosemic/insetu/commit/90b07d566e9ba1a5bb72d8cf0dab7fea4690b302))

- **extensions**: Standardize view lifecycle hooks, harden artifact pathing, and add boot log export
  ([`e305376`](https://github.com/Callosemic/insetu/commit/e305376c94842258be5aa6a13c3df7b397ebf47b))

- **git**: Add rebase and merge state resolution, autostash pull, and robust push error handling
  ([`9458c2e`](https://github.com/Callosemic/insetu/commit/9458c2e2821ce8fb8f60413fd070155b99399357))

### Refactoring

- Extract Tier 1 kernel package to akasa and purge insetu/kernel submodules
  ([`71a1c63`](https://github.com/Callosemic/insetu/commit/71a1c63140a8c3c2504f82f76239bede187a166f))

- Extract Tier 1 kernel package to akasa and purge insetu/kernel submodules
  ([`40c8978`](https://github.com/Callosemic/insetu/commit/40c8978098f2d04813248567c145270e6377f823))

- Migrate core substrate to akasa framework package and introduce InSetuURI domain wrapper
  ([`d2e1ee8`](https://github.com/Callosemic/insetu/commit/d2e1ee8222b99184bfa938aabd38d0dafc4d2cc0))

- **core**: Consolidate top-level imports and optimize gather background job category
  ([`89fb84b`](https://github.com/Callosemic/insetu/commit/89fb84bda880229f1fa33952e1b6486cdd9b6955))

- **extensions**: Canonicalize VFS URIs and optimize step-chaining diff telemetry
  ([`22e59d2`](https://github.com/Callosemic/insetu/commit/22e59d21357ff4c9e760f88e6871a8ab579526ef))

- **extensions**: Complete akasa kernel extraction migration across extension suite
  ([`d3b9926`](https://github.com/Callosemic/insetu/commit/d3b9926c3e0a7c9e878449c535fe178e9c35071b))

- **gather**: Adopt polymorphic InSetuURI coercion and cleanup inline imports
  ([`ffd6c53`](https://github.com/Callosemic/insetu/commit/ffd6c53a3f7b93d54075aa68b98a0a5b0e72a473))

- **kernel**: Standardize URI parsing in sandbox resolution and simplify VFS archive pathing
  ([`6c2e22d`](https://github.com/Callosemic/insetu/commit/6c2e22d5809b6b89fe1071dd81a08c3c587e5882))


## v0.20.0 (2026-09-13)

### Bug Fixes

- **bridge**: Restore vfs_event_log persistence and vfs_mutated event emission in yomama sync
  transaction settlement
  ([`c1926b8`](https://github.com/Callosemic/insetu/commit/c1926b82ac7fbb0839bfde902bb803dad45ed0d7))

- **client-sdk**: Preserve canonical VFS paths, fix Yomama telemetry deselection indexing, and add
  AppStore reactive module state arrays
  ([`78208d5`](https://github.com/Callosemic/insetu/commit/78208d5e1f6f34f641234cdbcb105c5707a4f9f2))

- **core**: Enforce VFS barrier sync in topology scan, multi-stage job reattachment, and OCC
  conflict VFS parity
  ([`1cf460e`](https://github.com/Callosemic/insetu/commit/1cf460e225fe172315cc7cc50be8a492d073d688))

- **extensions**: Canonicalize URIs, optimize incremental compilation, and harden offline VFS
  handlers
  ([`9d14c7f`](https://github.com/Callosemic/insetu/commit/9d14c7fb6add8146f53066afd1abe6340d5cb5ab))

- **kernel**: Generalize core module discovery, optimize VFS barrier synchronization, and align app
  core blueprint routes
  ([`287f2b6`](https://github.com/Callosemic/insetu/commit/287f2b6d32ece224b81d9bcf29f70b0935f665c9))

- **kernel**: Resolve multi-tenant spatial event routing, binary VFS reads, and worker argument
  handling
  ([`1288143`](https://github.com/Callosemic/insetu/commit/128814384d628ead247a4f0b0838c776931ada33))

- **topology**: Switch VFS manifest cache to thread-safe lock and add watchdog ignore_exceptions
  support
  ([`30fd178`](https://github.com/Callosemic/insetu/commit/30fd1781f8b0bcaf3cef7b20cc1888252298bdf0))

### Features

- Add VFS optimistic offline mutations, AppStore cache warming, and Bridge smart remapping
  ([`003f60f`](https://github.com/Callosemic/insetu/commit/003f60f6d500c78e79f7ae380038c9e0ed529539))

- **core**: Unified watchdog debouncer, genesis patch candidate resolution, and thread-local
  manifest caching
  ([`64e239e`](https://github.com/Callosemic/insetu/commit/64e239ee3ae6fa8e9cc7a51cbd8c4213400a34f7))

### Refactoring

- Extract topology compilation barrier and delegate vfs path resolution
  ([`7cf7996`](https://github.com/Callosemic/insetu/commit/7cf7996e20e858bfdeb586ff6ec2c95223fd87fe))

- **extensions**: Align boot hooks with ADR 0045, harden VFS operations and URI resolution, and
  optimize git diff caching
  ([`f4daad2`](https://github.com/Callosemic/insetu/commit/f4daad2869325d78e0895d6e7fb28a42564f7dfe))

- **extensions**: Standardize absolute SDK import paths, align workspace API routes, and enforce
  tracker VFS mutation events
  ([`27ce358`](https://github.com/Callosemic/insetu/commit/27ce35813f7dd176c05e3c49c1ff73f874dfbc9d))

- **kernel**: Consolidate VFS path resolution, worker step chaining, and system deltas telemetry
  ([`055801c`](https://github.com/Callosemic/insetu/commit/055801ced81885442596254805a61b68a6283cdb))


## v0.19.0 (2026-09-07)

### Bug Fixes

- **core**: Canonicalize vfs:// URI event payloads, resolve topology repo paths, and add ruamel.yaml
  frontmatter parsing
  ([`d4cec72`](https://github.com/Callosemic/insetu/commit/d4cec72e6c15a683841b40ab5610d99b34137a02))

### Features

- **cronic**: Add Cronic Job Manager extension and optimize ecosystem API & VFS boundaries
  ([`681d445`](https://github.com/Callosemic/insetu/commit/681d445b25b9cf4de798003789c008ddf341970c))

- **fitness**: Integrate Tree-sitter AST JavaScript linter, ruamel.yaml frontmatter engine, and
  dual-root manifest partitioning
  ([`caa4c15`](https://github.com/Callosemic/insetu/commit/caa4c157c2a1ee2141310f8e3ac6283f1201a45d))

- **sdk**: Integrate js-yaml frontmatter engine, offline outbox recovery, and storage quota
  management
  ([`966988f`](https://github.com/Callosemic/insetu/commit/966988f8f74354ac77ccaef4756ecdd31e2e2b6d))

- **vfs**: Add tree-sitter AST validation, OCC save conflicts, and workspace boot schema
  provisioning
  ([`bbb57b8`](https://github.com/Callosemic/insetu/commit/bbb57b8c7c236cfedf037f9e99bd43ff9bf036bd))


## v0.18.0 (2026-09-04)

### Features

- Implement offline outbox reconciliation, SW core vendorization, and security gate UI
  ([`fdf6ac6`](https://github.com/Callosemic/insetu/commit/fdf6ac698f81a05e2e1fd4c4459d41be85ea97dd))

- **client**: Implement offline SDK wrap, Sutram offline provider, and offline management engine
  ([`d917ebf`](https://github.com/Callosemic/insetu/commit/d917ebf0c865ae0cc1c7d16402ca98c89ab0c299))

- **extensions**: Standardize offline resilience, namespaced event dispatches, dev logs, and publish
  compilation
  ([`46c3462`](https://github.com/Callosemic/insetu/commit/46c34625160f404ee6dd3ee20697128c2faba13a))

- **kernel**: Add offline engine substrate, topology directory expansion, and content-hash gather
  idempotency
  ([`f0e501a`](https://github.com/Callosemic/insetu/commit/f0e501af41a7629a676a24454f8b4016190e1482))


## v0.17.0 (2026-08-31)

### Features

- **update**: Add GitHub token support and standardize release execution helpers
  ([`7a8d3b6`](https://github.com/Callosemic/insetu/commit/7a8d3b61fb034d42a6ee64c70fd09bb30f5f1abc))


## v0.17.0-beta.1 (2026-08-31)

### Bug Fixes

- **core**: Resolve bridge revert snapshot lookup and external repo logical path mapping
  ([`dcca1ff`](https://github.com/Callosemic/insetu/commit/dcca1ff706e9bfd90c5b2322fa7fc2d4882ceb40))

### Features

- Add explicit one-shot job scheduling, Stale-While-Revalidate caching, and sub-navigation fallback
  resolution
  ([`3f91277`](https://github.com/Callosemic/insetu/commit/3f91277a546f18a1325cb94e42f03ea8e4744be2))

- Standardize extension spinners, add terminal gestures, and enhance tracker dependencies
  ([`11ac2f7`](https://github.com/Callosemic/insetu/commit/11ac2f7cd0e567a331bcb7457146da5303b6f959))

### Refactoring

- **client-sdk**: Enforce non-destructive loading, Web Share API resilience, and ADR 0041 entity
  action purity
  ([`f577531`](https://github.com/Callosemic/insetu/commit/f577531cb453defe4cacd511d62124a1ed48c0e1))


## v0.16.1-beta.1 (2026-08-22)

### Bug Fixes

- Harden localhost auth csrf check, fix json vfs save mtime, and standardize extension workspace
  load lifecycle
  ([`7cf6b9a`](https://github.com/Callosemic/insetu/commit/7cf6b9ad3fe6a79adb28e9a1526392ed9e904ee9))

- **core**: Harden REST route error boundaries and align workspace CRUD with save_json_config
  ([`e70bcd9`](https://github.com/Callosemic/insetu/commit/e70bcd9642c690426d730061c113c31032ff5aac))

- **update**: Prerelease token
  ([`63be025`](https://github.com/Callosemic/insetu/commit/63be025cb5da4b9e999ad707b512be5d561ad494))

- **update**: Use —as-prerelease instead of —prerelease
  ([`b894373`](https://github.com/Callosemic/insetu/commit/b8943738aea618c981805bb5d01535cc60fc14cb))

### Documentation

- **core**: Align hook_vfs_resolve_path docstring with ADR 0042 vfs:// URI scheme
  ([`e8c47d6`](https://github.com/Callosemic/insetu/commit/e8c47d6b421cd188ede14338729f11c17dff392e))

### Refactoring

- **extensions**: Complete sutram form control migration, adr 0041 uihooks deprecation, and api
  gateway alignment
  ([`36323d8`](https://github.com/Callosemic/insetu/commit/36323d828e6af1120f2d920118d19be94e3cff25))

- **extensions**: Standardize onWorkspaceLoad lifecycle hook, expand tracker columns, and add
  pre-release update engine
  ([`f371004`](https://github.com/Callosemic/insetu/commit/f371004f5ce4369006786bf24e51c72e78448e81))

- **sdk**: Deprecate legacy zone hooks, centralize artifact size formatting, and enforce semantic
  API routing
  ([`0c6761f`](https://github.com/Callosemic/insetu/commit/0c6761f09c9c7923e2de91f056711d1930b22f67))

- **sdk**: Harmonize component lifecycle hooks, offload deep search polling, and polish system
  settings UI
  ([`79f872c`](https://github.com/Callosemic/insetu/commit/79f872c8c800d7cb8455e57d32b94e915617aa87))

- **ui/fitness**: Purge CSS !important overrides, align ADR 0041 event hooks, and deduplicate
  fitness file collectors
  ([`91ff55c`](https://github.com/Callosemic/insetu/commit/91ff55c3493f3a8c1fb3de4a07c7ee4a41ede0e2))


## v0.16.0 (2026-08-18)

### Bug Fixes

- Remove banned CDN imports and fix bridge telemetry path resolution
  ([`a902911`](https://github.com/Callosemic/insetu/commit/a9029116c9ea846967cfc73d1ca24b8b67667fe4))

- Sanitize target repo paths and emit core settings refresh hook
  ([`87c8e42`](https://github.com/Callosemic/insetu/commit/87c8e424c2146016b185970d9239f5b41f89e9cf))

- Standardize defaults template file extensions, harden shortcut router shadow DOM context
  discovery, and sync VFS mutation emissions
  ([`9ad0465`](https://github.com/Callosemic/insetu/commit/9ad0465a090c16a6053492fbed4976e4613bad14))

- Update extension PyPI query fix
  ([`a7aed02`](https://github.com/Callosemic/insetu/commit/a7aed02832e7e7f20583beaed89faf58f8b9d535))

- Update extension reactivity after PyPI push (Step 2 button not showing)
  ([`844726e`](https://github.com/Callosemic/insetu/commit/844726e867a80a31776ca4cf9f8d8330d9f2b7c2))

- **core**: Heal compilation event traps, synchronize upload VFS mutations, enforce topology
  extension filters, and add per-file editor preferences
  ([`84abecd`](https://github.com/Callosemic/insetu/commit/84abecd0221b8b81e7825e605b2a9ae91402b593))

- **kernel**: Enforce settings write barrier, expand compile timeout, and sanitize config paths
  ([`8e9ca53`](https://github.com/Callosemic/insetu/commit/8e9ca53643da5b4c06551a1ec5b70899d4f44185))

- **sdk**: Offload gateway job polling and refine parts browser modal viewing lifecycle
  ([`6ba57f5`](https://github.com/Callosemic/insetu/commit/6ba57f56119bca6771dd7513e403196beea13abd))

- **term**: Inject self-destructing PROMPT_COMMAND trap for terminal PTY sessions
  ([`86885ee`](https://github.com/Callosemic/insetu/commit/86885ee1aa004845e3eadcf3f54a473bb5ee037f))

### Documentation

- **schema**: Update extension type definitions, placeholder styling, and code index
  ([`f5ae699`](https://github.com/Callosemic/insetu/commit/f5ae6992d2a6238bb62f9501fae61ae7c26fda9c))

### Features

- **config**: Decouple gather context exclusions and add repository bucketing diagnostic actions
  ([`25d7412`](https://github.com/Callosemic/insetu/commit/25d74126476201966d70e7648bfb9cb5c61adaba))

- **editor**: Add prose writing mode and shortcut metadata tracking
  ([`a43b0c8`](https://github.com/Callosemic/insetu/commit/a43b0c806c8b13e6f6bc41fad58d34a728c2533d))

- **gather**: Add timestamp header stamping and smart chunk path resolution
  ([`073045e`](https://github.com/Callosemic/insetu/commit/073045e3d9fc36be1c593cf04667c3f6fec5ea2a))

- **sdk**: Enhance repo setup UX, settings action routing, and custom editor integration
  ([`273f19f`](https://github.com/Callosemic/insetu/commit/273f19ff77e89dd38183906edbe5d521eb3d8e3c))

- **term**: Add terminal status check endpoint, fallback UI banner for missing flask-sock, and
  preserve original PS1 prompt
  ([`979e929`](https://github.com/Callosemic/insetu/commit/979e9296e96eb101e53542f59fed93be5ab4ba71))

- **topology**: Standardize main bucket naming, refine repo-level ignore overrides, and add
  bucketing test endpoint
  ([`9e3c80f`](https://github.com/Callosemic/insetu/commit/9e3c80fe53233b9b3471349512d802b5311b55c6))

- **tracker,favorites**: Add ticket template spawning, focus mode, hierarchy view, and dynamic
  schema path resolution
  ([`708a9e7`](https://github.com/Callosemic/insetu/commit/708a9e713bb95c14ba2ddf473fcc5e87ea86cbcf))

- **update**: Add last publish timestamp persistence and PyPI indexing status indicator
  ([`93100e6`](https://github.com/Callosemic/insetu/commit/93100e677f783ec806417938ca79395cf74268cc))

### Refactoring

- **docs**: Synchronize code index comments and document semantic API requirements
  ([`f3f576b`](https://github.com/Callosemic/insetu/commit/f3f576b059d72d561bfcc6d855bf5f694540a028))

- **extensions**: Deprecate uiHooks for ADR 0041, adopt vacuum_manifest_artifacts, and expand
  hierarchical tracker schemas
  ([`eec1662`](https://github.com/Callosemic/insetu/commit/eec1662076d3f7af5be7d63be8a94267a811f3e6))

- **git,tracker**: Standardize diff bucket naming and contribute declarative diff exclusion options
  ([`72f171d`](https://github.com/Callosemic/insetu/commit/72f171d5bf02a0f74541b2a42bc7406d8d195548))

- **sdk**: Standardize client API gateway calls with semantic HTTP methods
  ([`82fa88c`](https://github.com/Callosemic/insetu/commit/82fa88c7f3bcdd12bc9a06538d42840ae28fc1f1))

- **update**: Extract distribution build pipeline and enforce sutram toggles
  ([`e31ad6c`](https://github.com/Callosemic/insetu/commit/e31ad6c2345d07126699dc15ce1aa09e00617d57))

- **vendor**: Bundle CodeMirror 6 locally and harden CDN import linter
  ([`5eb80cc`](https://github.com/Callosemic/insetu/commit/5eb80cc61ddae958ac23e342f22faac76441c127))

- **vfs**: Standardize vfs:// logical URI resolution and purge legacy path heuristics
  ([`c7bcbf3`](https://github.com/Callosemic/insetu/commit/c7bcbf36b8dd1a9a2a12679a90ee0f2d3c6c5423))


## v0.15.1 (2026-08-12)

### Bug Fixes

- In update extension, clear dist/ before new build
  ([`cdef22e`](https://github.com/Callosemic/insetu/commit/cdef22eaf792c63c5f3302bcfce6f39014dcb678))

### Code Style

- **extensions**: Standardize entity actions scrolling, remove deprecated modal styles, and enhance
  release preview captions
  ([`a101a14`](https://github.com/Callosemic/insetu/commit/a101a14dc958a2d68a154ef307feb46925b2d04d))

### Refactoring

- **ui**: Migrate controls to Sutram primitives, optimize file tree parsing, and standardize action
  bar scrolling
  ([`d1f05c9`](https://github.com/Callosemic/insetu/commit/d1f05c9ae658dab566eb45c630ba9a911276258b))


## v0.15.0 (2026-08-12)

### Bug Fixes

- Persist bridge candidate path confirmations and refine config extension input parsing
  ([`fa09c6b`](https://github.com/Callosemic/insetu/commit/fa09c6b68f24511a1d1b52fabaea228d96dba3b0))

- **core**: Enrich bridge overwrite telemetry, soft-delete manifest entries, and support exact
  filename topology inclusions
  ([`12e2ac0`](https://github.com/Callosemic/insetu/commit/12e2ac0a2c1152f64243fc909c21ecad0bd135b1))

- **extensions**: Refine extension manifest extraction, YAML tag parsing, and component reactivity
  ([`6781b3d`](https://github.com/Callosemic/insetu/commit/6781b3dca97365ec43eec5aafc0918990ab5cc47))

- **manifest**: Handle 404 deleted context entries in manifest sync and refine build package
  excludes
  ([`1c09004`](https://github.com/Callosemic/insetu/commit/1c09004f6c8a11f90a074ea53c754472709b2416))

- **update**: Default repository build command to python -m build
  ([`53f8633`](https://github.com/Callosemic/insetu/commit/53f8633e434d4f6d36d334e2a8068598f3b86d89))

### Features

- Add semantic update distribution targets and dropdown auto-sync
  ([`2d683d0`](https://github.com/Callosemic/insetu/commit/2d683d06873107d18cb213c37e11cff5931da0fe))

- Add semantic update distribution targets and dropdown sync
  ([`678266e`](https://github.com/Callosemic/insetu/commit/678266edde1edb29be3c154b8981eb8a719a58a3))

- **client**: Implement InSetuBlobViewer modal, core_text_blobs entity actions, and Sync Bridge diff
  viewer integration
  ([`d6f9c06`](https://github.com/Callosemic/insetu/commit/d6f9c060f272d9d9f90e817238ff3aeb686e29b5))

- **ui**: Adopt text blob viewer and entity actions across tracker and update extensions
  ([`3318dee`](https://github.com/Callosemic/insetu/commit/3318dee935944acc7853a448fd80fb5ba34a0f5a))

- **ui**: Enforce VIEW_TEXT_BLOB_MANDATE linter rule and update architectural mappings
  ([`4182582`](https://github.com/Callosemic/insetu/commit/4182582d01762cff871ab743fa17e6a833beaa6c))

### Refactoring

- Extract topology ledger repo accessor and refine bridge idempotency
  ([`9a33da3`](https://github.com/Callosemic/insetu/commit/9a33da3bddcd38017627633c99547d2449c56600))

- **vfs**: Centralize manifest domain extraction and DRY file view refreshes
  ([`b65ad58`](https://github.com/Callosemic/insetu/commit/b65ad58d53eb99521c2ac154fb7ee8a1b80c66b4))


## v0.14.0 (2026-08-11)

### Bug Fixes

- **app-shell**: Enforce monotonic boot progress calculation
  ([`67c251a`](https://github.com/Callosemic/insetu/commit/67c251ab06229cbed3e75ea1719c0782246888cf))

- **bridge**: Enforce explicit X+1 backtracking in fuzzy search anchor matching
  ([`4713c55`](https://github.com/Callosemic/insetu/commit/4713c55375ac1f89d1b3ab3dc7396e1d2079a1e9))

### Features

- **update**: Add initial release dry-run preview and modernize Sutram UI controls
  ([`db613ec`](https://github.com/Callosemic/insetu/commit/db613ec46797ed957ee22c8ae458aaf07dad3f29))


## v0.13.2 (2026-08-11)

### Bug Fixes

- **security**: Implement global master key migration and settings error handling
  ([`ff679ec`](https://github.com/Callosemic/insetu/commit/ff679ec5b5baf864b253bd6971fb9df2b5f7fbcc))

- **ui**: Surface detailed server error messages on settings save failure
  ([`8ebc6fc`](https://github.com/Callosemic/insetu/commit/8ebc6fc10bb80989105d49fadc9a145c060b4456))


## v0.13.1 (2026-08-11)

### Bug Fixes

- **update**: Harden PyPI distribution token validation and button state guards
  ([`58e227a`](https://github.com/Callosemic/insetu/commit/58e227a93813b5386b7c67a9744e13a9deddc869))


## v0.13.0 (2026-08-11)

### Bug Fixes

- **bridge**: Enable granular single-patch deselection in Yomama telemetry view
  ([`8a4c572`](https://github.com/Callosemic/insetu/commit/8a4c57254ed74a68b7a9bf3f95fb57a98d480b6a))

### Features

- **update**: Add initial PyPI release pipeline, PyPI publishing verification, and VCS release
  controls
  ([`b597929`](https://github.com/Callosemic/insetu/commit/b5979292f3cd26d4814bb2caddf6a98b2a38906c))


## v0.12.0 (2026-08-11)

### Bug Fixes

- **core**: Enforce topology buffer read consistency and dual-root manifest extraction
  ([`f18bcef`](https://github.com/Callosemic/insetu/commit/f18bcefbaa0ca35b7346096c0db2b4a44ecdc4b3))

### Features

- **sdk**: Standardize EntityData type contracts, isolate Stage 1 VFS manifest, and add declarative
  shortcuts
  ([`b1346f6`](https://github.com/Callosemic/insetu/commit/b1346f640bab5f28a1c821619f350e03ca197ceb))

### Refactoring

- Extract publish extension, deprecate legacy UI zones, and standardize context accessors
  ([`2f545a0`](https://github.com/Callosemic/insetu/commit/2f545a0fbd44e959dabffabbe6a8004b76c8bcfd))

- **core**: Standardize ExtensionContext accessors, handle multi-chunk reverts, and debounce
  watchdog VFS observers
  ([`f70ab4b`](https://github.com/Callosemic/insetu/commit/f70ab4b4eb556dd5243f3ad600a792f6b76fdcce))

- **kernel**: Standardize type contracts, optional dependencies, and settings scope linter
  ([`fa960f0`](https://github.com/Callosemic/insetu/commit/fa960f08feb77f803542c3e12c3d2a1316eedb1d))


## v0.11.0 (2026-08-10)

### Features

- Migrate system configuration to system.json and implement multi-scoped settings
  ([`67b6611`](https://github.com/Callosemic/insetu/commit/67b6611e8172d92a664892774181a711b82db9ff))

- **core**: Encapsulate core system settings and establish editor preferences extension
  ([`cd6c25f`](https://github.com/Callosemic/insetu/commit/cd6c25f1a70df3f3bca80a5916779323b602ddb5))

- **extensions**: Update settings scoping, add release publish preview, and fix terminal PTY stream
  decoding
  ([`39712ba`](https://github.com/Callosemic/insetu/commit/39712ba00ccdd35fe2d234ad39145e90bb681f3d))

### Refactoring

- **ui**: Modernize settings hub layout and migrate editor preferences to backend api
  ([`0b3e109`](https://github.com/Callosemic/insetu/commit/0b3e109824cb527e329d0593555237917b3888a3))


## v0.10.1 (2026-08-09)

### Bug Fixes

- **bridge,core**: Resolve candidate path confirmations and standardize extension context retrieval
  ([`11b563b`](https://github.com/Callosemic/insetu/commit/11b563b47f930b4c6f8ee6c1a62b3414fdb589b6))

- **ui**: Refine Yomama bridge candidate confirmation overrides and VFS explorer reactive manifest
  refresh
  ([`5a2d293`](https://github.com/Callosemic/insetu/commit/5a2d29344eca3eec102b457dbf24873ce6f65f84))

### Refactoring

- **extensions**: Standardize extension context accessors and fix flow batch editing reactivity
  ([`04fe927`](https://github.com/Callosemic/insetu/commit/04fe9275f463b9187e55f9dff0bc9d93559420bc))


## v0.10.0 (2026-08-07)

### Bug Fixes

- **update**: Enforce initial release tag baseline before enabling bump and release actions
  ([`debed46`](https://github.com/Callosemic/insetu/commit/debed46571d51a682931652c1db9db418d8403a4))

- **update**: Enforce major_on_zero = false in 0.x semantic-release scaffolding
  ([`07a3210`](https://github.com/Callosemic/insetu/commit/07a3210b4e08b44b9caf79dbfec5db68b734c0c4))

### Features

- **update**: Add release notes parsing and modal tab switching to semantic update preview
  ([`75ad168`](https://github.com/Callosemic/insetu/commit/75ad1683a4be6dc2597237200d88d87a0a995ddf))
## v0.9.0 (2026-08-07)

- Initial Release


## v0.8.0 (2026-08-06)

### Features

- **client**: Implement client-side offline SDK wrap, Sutram offline provider, and offline UI engine
- **kernel**: Add offline engine substrate, topology directory expansion, and content-hash gather idempotency
- **extensions**: Standardize offline resilience, namespaced event dispatches, dev daemon logs, and publish pipeline hardening
- **topology**: Establish decoupled topology core engine (`engine_topology.py`) as SSOT for physical workspace files
- **manifest**: Add decentralized manifest signature sync, signature providers, and dual-root VFS manifest support
- **gather**: Implement IoC topology declarations (`gather_declare_topology`), compilation step chaining, and Stage 2 slew limiter

### Bug Fixes

- **bridge**: Fix Yomama sync bridge chunk parsing, chevron delimiter checks, and anchor failure diff generation
- **flow**: Implement context tombstoning and vacuuming for orphaned workflow artifacts
- **git**: Implement diff vacuuming and manifest synchronization for stale diff files
- **term**: Harden WebSocket error handling against BrokenPipeError on disconnects and resolve hot-swap race conditions

### Refactoring

- **sdk**: Implement client SDK API extension enablement gatekeeper and Sutram registry active extension filtering
- **vfs**: Standardize virtual URI scheme normalization to `ctx://` and enforce transactional deletion
- **workers**: Restore Watchdog filesystem observer with pre-event-bus pattern filtering and CPU optimization


## v0.7.0 (2026-08-04)

### Features

- **tailscale**: Implement Tailscale Network Manager extension (`engine_tailscale.py`) for automated HTTPS port binding
- **bridge**: Deploy Yomama Sync Bridge v3 pipeline, chevron healing, JSON telemetry, and forward-replay reversion API
- **security**: Integrate Fernet master key management (`secrets.json`) and secure settings encryption vaulting
- **ui**: Add system reboot action trigger, declarative reboot overlay, and frontmatter editor Lit component
- **gather**: Add boot-time offline mutation guard heuristic to auto-heal context index after offline mutations

### Bug Fixes

- **bridge**: Clean trailing markdown/chevron decay and isolate contiguous anchor matching in fuzzy engine
- **workers**: Refactor VFS barrier synchronization loop from rigid `queue.join()` to abortable polling loop

### Refactoring

- **sdk**: Standardize SDK V2 action binding (`this.api.bindJobAction`) and offload heavy tasks to background workers
- **hooks**: Add thread-local re-entrancy tracking and enforce tenant hook authorization rules
- **cli**: Add extension scaffolding CLI (`insetu create-extension <name>`)


## v0.6.0 (2026-07-30)

### Features

- **vendor**: Vendorize Sutram micro-kernel presentation layer, app shell layout, Zustand store creation, and shortcut routing
- **dev**: Create Developer Dashboard extension (`dev`) with real-time file telemetry and Yomama Sync Bridge error logging
- **notes**: Introduce Notes extension (`notes`) with Markdown note indexing, RAG context compilation, and frontmatter editing
- **auth**: Introduce API client gateway 401 re-authentication with session bootstrap retry
- **recovery**: Add zero-JS recovery console (`/recovery`) and panic lock escape hatch

### Bug Fixes

- **vfs**: Inject idempotency gatekeeper in `execute_vfs_save_physical` to drop phantom writes before touching hardware storage
- **term**: Add fatal exception wrapper in PTY WebSocket stream and mutex lock on socket sends
- **bridge**: Integrate non-blocking background event emissions on patch anchoring and syntax validation errors

### Refactoring

- **kernel**: Extract Tier 1 framework chassis into `insetu/kernel/` (`auth`, `db`, `extension`, `hooks`, `utils`, `vfs`, `workers`)
- **core**: Extract Tier 2 Developer OS physics into `insetu/core/` and core UI scripts into `insetu/static/js/core/`
- **ui**: Migrate extension modals and presentation primitives from `<yenvui-*>` to vendorized `<sutram-*>` tags


## v0.5.0 (2026-07-25)

### Features

- **router**: Deploy Zero-Bundler SPA Hash Router with URL hash state synchronization (`#/{workspace_id}/{tab}/{sub-tab}`)
- **tray**: Implement Global Multi-Select Selection Tray ("Shopping Cart") and non-blocking selection worker
- **auth**: Deploy unified security token gatehouse (`insetu/auth.py`) enforcing REST and WebSocket token validation
- **events**: Centralize fail-safe event bus and hook broadcasting via `window.inSetu.events` substrate
- **ui**: Add `<insetu-toast-container>` web component and missing configuration banner primitive

### Bug Fixes

- **favorites**: Fix folder favoriting and un-favoriting payload ambiguity
- **modal**: Inject teardown event guards to prevent child component bubbling from closing parent modals
- **vfs**: Refactor VFS commit pipeline drain safeguard to drain pending write queue before honoring shutdown signals

### Refactoring

- **actions**: Migrate extension entity actions to declarative `emitEvent` schema
- **git**: Standardize polymorphic card URIs to `system://` / `ctx://` schemes and eliminate imperative DOM querying
- **fitness**: Modularize architectural fitness subsystem into `tests/fitness/` package (`rules_python`, `rules_javascript`, `rules_css`)


## v0.4.0 (2026-07-22)

### Features

- **hooks**: Deploy Automation Hooks extension (`engine_hooks.py` / `ext_hooks.js`) for VFS mutation triggered shell automation
- **freshdesk**: Deploy Freshdesk Support extension (`engine_freshdesk.py` / `ext_freshdesk.js`) with async ticket streaming
- **editor**: Add interactive markdown link widgets and hover tooltip overlays in CodeMirror 6
- **ui**: Abstract `<insetu-standard-toolbar>` and full-width system action filter dropdowns

### Bug Fixes

- **git**: Fix false-positive prefix matching in diff context generation and sanitize quoted porcelain path lines
- **bridge**: Refine patch chunk regex anchoring to enforce multiline line-boundary constraints
- **term**: Safely sever WebSocket handlers upon element disconnection to prevent cross-tenant view leaks

### Refactoring

- **pathlib**: Systematically refactor all core chassis modules to comply with Pathlib Mandate (ADR 0013)
- **sdk**: Eradicate ES6 cross-boundary imports across frontend extensions and migrate to structured SDK getters
- **workers**: Migrate backend extensions to blueprint-level `@blueprint.worker` decorator tracking framework


## v0.3.0 (2026-07-16)

### Features

- **registry**: Graduate extensions to Polymorphic Entity-Action Card Registry framework (ADR 0023)
- **term**: Upgrade terminal interface to native PTY pipeline using `pty`, `select`, `fcntl`, and `flask_sock`
- **vfs**: Establish unified OS Event Ledger (`vfs_event_log`) and off-thread multi-file upload subsystem
- **cache**: Implement deep-copy configuration caching (`_MUTATED_CONFIG_CACHE`) to eliminate redundant config reads

### Bug Fixes

- **git**: Add pre-flight conflict controls and headless SSH batch configurations to prevent process deadlocks
- **tracker**: Enforce workspace change state isolation to clear memory profiles during tenant hot-swaps
- **bridge**: Split Yomama patch payloads into discrete, toggleable cells with individual chunk tracking

### Refactoring

- **editor**: Upgrade `<insetu-markdown-editor>` with dynamic CodeMirror 6 plugin dynamic loading
- **spatial**: Isolate `SettingsManager` and `StoreManager` asset paths strictly to `get_tenant_control_dir()`


## v0.2.0 (2026-07-10)

### Features

- **sdk**: Ship Extension SDK V2 (`InSetuExtension`, `InSetuElement`, `VFSTransaction`, `DatabaseWrapper`)
- **api**: Establish explicit `window.inSetu.api` client gateway for workspace and system fetch capabilities
- **db**: Implement auto-migrating declarative SQLite schemas (`register_schema`) on system boot
- **jobs**: Offload heavy context compilation and quick-pack operations to SQLite `immediate_jobs` worker queue
- **workspace**: Add GUI-driven workspace management via `<insetu-workspace-editor>` Lit component

### Bug Fixes

- **gather**: Re-anchor gather engine to listen to `post_file_save` and `post_file_delete` hooks for CQRS parity
- **zustand**: Replace mutative reference assignments in frontend stores with pristine clones for UDF compliance
- **terminal**: Fix connection-drop behaviors and WebSocket termination handlers on active tenant swaps

### Refactoring

- **editor**: Fully replace legacy EasyMDE/CM5 with modular CodeMirror 6 web component (`<insetu-markdown-editor>`)
- **components**: Transition extension components to LitElement Web Components and `createExtensionStore`


## v0.1.0 (2026-07-01)

### Features

- **components**: Deploy global `<insetu-card>`, `<insetu-file-tree>`, `<insetu-folder-browser>`, and `<insetu-modal>` LitElements
- **bridge**: Implement Yomama sync bridge idempotency guardrails and async job offloading
- **recovery**: Implement recovery bootloader and Lifeboat VFS escape hatch (`fallback_bridge.py`)
- **fitness**: Introduce `tests/fitness_functions.py` AST/Regex compliance scanner and linter guardrails
- **namespace**: Initialize unified `window.inSetu` namespace object for global state and UI factories

### Bug Fixes

- **security**: Replace naive regex script stripping with DOMPurify sanitization in markdown previews
- **pathlib**: Convert string-based path concatenations across Python micro-kernel to POSIX `pathlib.Path`
- **memory**: Replace `innerHTML = ''` clearing patterns across JavaScript modules with native `replaceChildren()`
- **vfs**: Encapsulate file deletion, archiving, and movement within asynchronous `_VFS_WRITE_QUEUE`

### Refactoring

- **udf**: Complete Zustand UDF migration and eliminate direct DOM reading across extension stores
- **tokens**: Replace hardcoded hexadecimal color values across JS payloads with CSS semantic tokens

### Migration

- Officially combined `gather` and `yomama` into inSetu in its own repo and project
