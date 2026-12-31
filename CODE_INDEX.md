# inSetu Developer Workbench Code Index

This index serves as the architectural map. It outlines the core directories and their operational purpose to maintain a clear mental model of the ecosystem, preventing cognitive overload and logic drift.

```text
insetu/
├── .github/                        # GitHub configuration and CI/CD automation workflows.
│   └── workflows/                  # GitHub Actions workflow definitions.
│       ├── battery.yml             # Callosemic stack battery: akasa -> sutram -> insetu, stopping at the first red suite.
│       └── ci.yml                  # Runs the shared Callosemic stack battery (akasa -> sutram -> insetu) on every push to main.
├── .gitignore                      # Git ignore rules.
├── .gitkeep                        # Git folder retention.
├── CHANGELOG.md                    # Auto-generated semantic release changelog.
├── CODE_INDEX.md                   # Topological map of the inSetu repository (this file).
├── KNOWN_ISSUES.md                 # R3: known gaps named plainly, so a reviewer finds them here before finding them in the code.
├── LICENSE                         # Apache-2.0 open-source software license.
├── NOTICE                          # Copyright notice and third-party software attributions.
├── README.md                       # Primary project overview, architecture, and installation guide.
├── REVIEWING.md                    # Reviewing inSetu
├── SECURITY.md                     # R3: the security policy a reviewer looks for first: what inSetu protects, what it does not, how to report a problem, and where the guards an...
├── docs/                           # Internal Documentation and Architecture.
│   ├── 00_index.md                 # Master Index for inSetu.
│   ├── 01_engineering_standards.md # Engineering standards and audit guardrails.
│   ├── 02_extension_api_contract.md # Extension architecture and API contracts.
│   ├── 03_extension_inventory_topology.md # Living inventory of active/planned extensions.
│   ├── 04_ui_design_standards.md   # UI/UX design standards and guardrails.
│   ├── 05_extension_developer_guide.md # Extension developer guide ("Pit of Success").
│   ├── 06_extension_compliance_checklist.md # Extension compliance checklist and audit guardrails.
│   ├── 07_sdk_v2_contracts.md      # Interface contracts for the V2 extension SDK.
│   ├── 08_sutram_contracts.md      # Sutram Platform API & Interface Contracts.
│   ├── ADR_INDEX.md                # Ledger of Logic for inSetu ADRs.
│   ├── adrs/                       # Architectural Decision Records.
│   │   ├── 0071-synchronous-workspace-swap-fsm-three-way-occ-and-declarative-volumes.md # Synchronous workspace swap FSM, 3-way OCC text merging, and declarative volume mounts.
│   │   ├── 0072-core-pipeline-akasa-membrane-declarative-volumes-and-jit-healing.md # Core pipeline Akasa membrane decoupling, declarative volumes, and JIT artifact healing.
│   │   ├── 0073-devops-extension-suite-membrane-decoupling-and-declarative-diff-volumes.md # DevOps extension suite membrane decoupling and declarative diff volume mounts.
│   │   ├── 0074-knowledge-suite-membrane-decoupling-declarative-volumes-and-substack-publishing.md # Knowledge suite membrane decoupling, declarative volumes, and Substack HTML snippet publishing.
│   │   ├── 0075-workflow-management-suite-membrane-decoupling-declarative-flow-volumes-and-tracker-hub-embedding.md # Workflow management suite membrane decoupling, declarative flow volumes, and tracker settings hub embedding.
│   │   ├── 0076-dual-representation-macro-preview-dependency-whitelisting-and-tier2-membrane-decoupling.md # Dual-representation macro preview, dependency whitelisting, and Tier 2 membrane decoupling.
│   │   ├── 0077-devops-suite-flask-decoupling-typed-workers-and-canonical-routing.md # DevOps extension suite Flask transport decoupling, typed workers, and canonical routing.
│   │   ├── 0078-knowledge-suite-flask-decoupling-typed-workers-and-canonical-routing.md # Knowledge extension suite Flask transport decoupling, typed workers, and canonical routing.
│   │   ├── 0079-workflow-management-suite-flask-decoupling-typed-workers-and-canonical-routing.md # Workflow management suite Flask transport decoupling, typed workers, and canonical routing.
│   │   ├── 0080-mcp-server-declarative-agent-routines-and-ast-refactoring.md # ADR 0080: Model Context Protocol (MCP) Gateway, Declarative Agent Orchestration Routines, AST-Aware Refactoring Primitives, and Recovery Tok...
│   │   ├── 0081-relational-watermark-derivation-mcp-stdio-bridge-and-reboot-polling-resilience.md # ADR 0081: Reactive Relational Watermark Derivation, MCP Stdio CLI Bridge, AST Refactoring Directives, and Reboot Resilience
│   │   ├── 0082-yomama-multi-surface-shell-deferred-chunk-healing-and-openai-compatible-gateway.md # ADR 0082: Yomama Multi-Surface Shell Architecture, Deferred Post-Valid Chunk Auto-Healing, OpenAI-Compatible Local Inference Gateway, and Co...
│   │   ├── 0083-compute-endpoint-pools-cognitive-profiles-markdown-routines-and-yomama-v4-directives.md # ADR 0083: Universal Compute Endpoint Pools, Cognitive Configuration Profiles, Markdown-as-Code Agent Routines, and Yomama Patch Protocol v4...
│   │   ├── 0084-ast-symbol-drift-watermarks-template-overlay-driver-and-topology-upkeep-audit.md # ADR 0084: AST Symbol Drift Watermarks, Template Overlay VFS Driver Delegation, and Topology Upkeep Audit Substrate
│   │   ├── 0085-single-file-frontend-membrane-schema-repeaters-and-universal-secret-vaulting.md # ADR 0085: Single-File Frontend Membrane Isolation, Declarative Schema Repeaters, and Universal Repeater Secret Vaulting
│   │   ├── 0086-git-diff-capabilities-autonomous-routines-and-tailscale-extension-retirement.md # ADR 0086: Git Diff Capabilities, Autonomous Routines, Tailscale Extension Retirement, and Single-File Membrane Compliance
│   │   ├── 0087-flow-extension-decommissioning-tracker-schema-repeaters-and-hooks-bridge-protection.md # ADR 0087: Flow Extension Decommissioning, Tracker Settings Repeater Migration, and Hooks Bridge Path Protection
│   │   ├── 0088-stack-ci-battery-single-file-sdk-membrane-vendor-locking-and-whois-remote-identity.md # ADR 0088: Callosemic Stack CI Battery, Single-File SDK Membrane, Vendored Substrate Provenance Locking, and Whois Remote Identity Verificati...
│   │   ├── 0089-dynamic-code-context-scouting-web-chat-handoff-composer-and-cognitive-target-bindings.md # ADR 0089: Dynamic /code Context Scouting, Interactive Web-Chat Handoff Composer, Yomama Patch Splitting, and Cognitive Profile Target Bindin...
│   │   ├── 0090-decoupled-llm-target-resolution-reentrant-routine-handoff-and-raw-transcript-preservation.md # ADR 0090: Decoupled LLM Target Resolution, Reentrant Routine Handoff Propagation, and Raw Transcript History Preservation
│   │   ├── 0091-lifeboat-bottom-layer-auth-host-gatehouse-and-workspace-confinement.md # ADR 0091: Lifeboat Bottom-Layer Authentication, Host Gatehouse Verification, Panic Token Gating, and Workspace Confinement
│   │   ├── 0092-incremental-topology-gitignore-parity-and-post-commit-cache-invalidation.md # ADR 0092: Incremental Topology Gitignore Parity via Batched Check-Ignore and Post-Commit Manifest Cache Re-Invalidation
│   │   ├── 0093-preview-exposure-leases-command-approval-and-core-module-priority.md # ADR 0093: App Server Exposure Leases, Human-Only Custom Command Approval, Protected VFS Target Enforcement, and Core Module Priority Loading
│   │   ├── 0094-formal-response-schemas-post-commit-test-diagnostics-and-adaptive-working-set-compaction.md # ADR 0094: Formal Response Schema Registry, Post-Commit Test Diagnostics Gate, Adaptive Working-Set Compaction, and Context Budget HUD
│   │   ├── 0095-child-environment-confinement-repo-landmarks-routine-integration-and-mcp-optional-includes.md # ADR 0095: Child Environment Confinement, Repository Landmarks Routine Integration, and MCP Optional Prompt Include Resolution
│   │   ├── 0096-code-split-codemirror-language-packs-manifest-ssot-and-vendor-lock.md # ADR 0096: Code-Split CodeMirror Language Packs, Manifest-Driven Mode Resolution, Layer-3 Local Packs, and Vendor Lock Verification
│   │   ├── 0097-two-phase-yomama-parser-signature-memoization-in-place-healing-and-overlap-rebasing.md # ADR 0097: Two-Phase Lookahead Yomama Parser, Content-Addressed Signature Memoization, In-Place n-1 Auto-Healing, and Deterministic Overlap R...
│   │   ├── 0098-interleaved-ast-diffs-persistent-cartographer-descriptions-topology-sieve-reconciler-and-workspace-extension-approvals.md # ADR 0098: Interleaved AST Diffs, Persistent Cartographer Working Memory, Topology Sieve Reconciler, S8 Workspace Extension Approvals, and Un...
│   │   ├── 0099-devops-extension-suite-zero-css-modernization-batched-git-cat-file-and-sieve-diff-parity.md # ADR 0099: DevOps Extension Suite Zero-CSS Modernization, Batched Git Cat-File Pre-Fetching, Topology Sieve Diff Parity, and Landmark-Driven...
│   │   ├── 0100-knowledge-and-work-extension-suites-convergence-sieve-parity-and-metronome-polling.md # ADR 0100: Knowledge & Content and Work & Automation Suites Convergence, Sieve Parity, and Metronome Polling Unification
│   │   ├── 0101-s8-confirmed-protected-changes-attestation-store-smoke-testing-and-lifeboat-fallback.md # ADR 0101: S8 Confirmed Protected Changes, Unified Attestation Store, Subprocess Recovery Smoke Testing, and Last-Good Lifeboat Fallbacks
│   │   ├── 0102-four-tier-agent-directives-repository-attestation-and-unified-session-protocols.md # ADR 0102: Four-Tier Agent Directives, Repository Attestation Acceptance, and Unified Session Protocols
│   │   ├── 0103-optional-str-buffer-algebra-and-wave-1-system-decomposition.md # 0103: Optional[str] Buffer Algebra, Bridge Working Tree, and Wave 1 System Decomposition
│   │   ├── 0104-wave-3-decompositions-three-tier-bridge-repair-markdown-ast-and-build-versioned-offline-boot.md # 0104: Wave 3 Decompositions, Three-Tier Bridge Repair & Sandwich Anchor Healer, Markdown AST Provider, S8 Human-Origin Allowlist, and Build-...
│   │   ├── 0105-six-bucket-routine-envelope-lens-projector-dual-track-session-ledger-and-index-claims.md # ADR 0105: Six-Bucket RoutineEnvelope, Multi-Scheme Lens Projector, Dual-Track Session Ledger, Shared-Clone Index Claims, and Python Floor Ga...
│   │   ├── 0106-pure-routine-envelope-two-sided-llm-contract-msg-lens-and-akasa-adapter.md # ADR 0106: Pure Zero-I/O RoutineEnvelope, Two-Sided LLM Compute Contract, msg:// Turn Dossiers, Conversation Rewind, AkasaBackendAdapter Transport Unifi...
│   │   ├── 0107-one-writer-session-ledger-atomic-turn-settlement-and-forward-rewind.md # ADR 0107, replacing Gemini's draft: the single writer and atomic settlement, the committing-wrapper rule, the cross-store ordering, and forw...
│   │   ├── 0108-unified-background-test-runner-junit-contract-and-human-gated-execution.md # ADR 0108: Unified background test runner domain (insetu.core.testing), declared JUnit XML contract, human-gated execution, and scratch patch...
│   │   ├── 0109-origins-and-authority-per-method-audience-and-secret-boundaries.md # ADR 0109: Codify the Origins and Authority security boundary (per-method audience, origin classes, thread context propagation, and secret/co...
│   │   ├── 0110-append-only-signed-protected-change-audit-log-and-checked-protected-writes.md # ADR 0110 (Proposed): the append-only, signed protected-change audit log and protected writes checked by ticket, with the review's decisions,...
│   │   ├── 0111-session-json-healing-canonical-uri-ingress-and-exact-caller-search.md # ADR 0111 (Accepted) for Sprint A2.8 Part 2a; import-order line corrected to the modules' actual imports.
│   │   ├── 0112-session-scoped-machine-writes-readonly-mcp-and-exact-bridge-uris.md # ADR 0112: Session-scoped machine writes via Akasa VFS write authorizer chaining, read-only MCP gateway, exact canonical bridge URIs, and per...
│   │   ├── 0113-bridge-stages-identities-and-one-batch-door.md # ADR 0113: the bridge's five stages over one transaction object, every path resolved once to akasa's file identity, one batch through akasa's write door; amends ADR 0112.
│   │   ├── 0114-gate-fix-round-4-authorship-protected-configuration-and-writers.md # Round 4's ADR: authorship per block, protected prompts and routines, every writer declared, MCP runs no routine, the session lock, the lefto...
│   │   ├── 0115-one-agent-turn-at-a-time-per-session.md # ADR 0115: one agent turn at a time per session, with stops that belong to a turn and prompts that wait.
│   │   ├── 0116-the-bridge-asks-first-about-protected-files.md # ADR 0116: the bridge asks whether every protected change in a patch would be taken before it writes any of it.
│   │   ├── 0117-a-machines-patch-to-a-file-with-a-stored-secret-waits.md # The decision record for patches to files that hold a stored secret.
│   │   ├── archived/               # Superseded and historical ADR documents.
│   │   │   ├── 0001-insetu-genesis-and-extension-architecture.md # Original inSetu extraction and extension architecture genesis.
│   │   │   ├── 0002-workspace-physics-and-extensions.md # Defines the tenant workspace boundaries and extension loading.
│   │   │   ├── 0003-stateless-multi-tenant-routing.md # Initial stateless request-scoped multi-tenant REST routing setup.
│   │   │   ├── 0004-asynchronous-vfs-commit-pipeline.md # Defines the non-blocking VFS write queue and thread safety.
│   │   │   ├── 0005-transport-shell-decoupling.md # Decoupling of HTTP transport shell from pure domain logic.
│   │   │   ├── 0006-tenant-isolated-compilation-locks.md # Defines thread-local locks for RAG payload compilations.
│   │   │   ├── 0007-stateless-ui-factory-and-component-decoupling.md # UI decoupling from business logic via Zustand UDF.
│   │   │   ├── 0008-offline-first-synchronization.md # Offline capabilities and Service Worker caching.
│   │   │   ├── 0009-ephemeral-artifacts-and-immediate-jobs-ledger.md # Management of short-lived job artifacts and garbage collection.
│   │   │   ├── 0010-vfs-boundary-exemptions.md # Rules for paths exempt from strict VFS isolation.
│   │   │   ├── 0011-vfs-barrier-synchronization.md # Synchronization barriers for asynchronous VFS flushes.
│   │   │   ├── 0012-extension-subdirectory-extraction.md # Extraction of domain extensions into isolated subdirectories.
│   │   │   ├── 0013-posix-compliant-pathlib-migration.md # Standardization on POSIX paths for cross-platform parity.
│   │   │   ├── 0014-event-bus-tenant-authorization.md # Authorization rules for cross-tenant event bus emissions.
│   │   │   ├── 0015-codemirror6-migration.md # Transition from legacy editors to CodeMirror 6.
│   │   │   ├── 0016-explicit-api-client-and-fetch-deprecation.md # Mandates the use of the centralized inSetu API client.
│   │   │   ├── 0017-extension-sdk-and-pit-of-success.md # Defines the InSetuExtension and InSetuElement base classes.
│   │   │   ├── 0018-event-sourced-vfs-ledger.md # SQLite event sourcing for VFS mutations and Watchdog events.
│   │   │   ├── 0021_standardized_state_isolation.md # Unidirectional Data Flow and tenant state isolation.
│   │   │   ├── 0022-differential-context-compilation.md # Surgical updates to RAG contexts avoiding full recompilation.
│   │   │   ├── 0023-polymorphic-entity-action-card-registry.md # Dynamic context-aware actions for UI entity cards.
│   │   │   ├── 0024-frontend-sdk-decoupling-and-domain-accessors.md # Front-end SDK abstraction (this.vfs, this.sys, this.editor).
│   │   │   ├── 0025-declarative-app-shell-and-brokered-resource-management.md # Declarative UI layout definitions and slot brokering.
│   │   │   ├── 0026-unified-token-gatehouse-and-tailscale-auth.md # Centralized REST/WebSocket authentication and Tailscale WHOIS.
│   │   │   ├── 0027-global-multi-select-and-batch-action-registry.md # Global UI selection tray and batch action execution.
│   │   │   ├── 0028-native-hash-routing-and-event-bus.md # Zero-bundler SPA routing using URL hashes.
│   │   │   ├── 0029-core-kernel-extraction-and-three-tier-architecture.md # Separation of Kernel, Core OS, and Domain Extensions.
│   │   │   ├── 0030-kernel-utility-bisect-and-domain-relocation.md # Decoupling kernel utilities from core OS domains.
│   │   │   ├── 0031-sutram-micro-kernel-vendorization-and-vfs-ledger-unification.md # Vendorizing Sutram and merging VFS tracking ledgers.
│   │   │   ├── 0032-dynamic-polyglot-vendorization-and-importmap-resolution.md # Import map strategies for offline-first vendor libraries.
│   │   │   ├── 0034-async-job-action-binding-and-gather-decoupling.md # Binding UI actions directly to background polling jobs.
│   │   │   ├── 0035-vfs-file-resolution-hooks-and-topology-gateway.md # Centralized resolution of logical vfs:// and ctx:// paths.
│   │   │   ├── 0036-vfs-manifest-sqlite-cqrs-and-delta-sync.md # Moving manifest indexing from JSON to SQLite CQRS.
│   │   │   ├── 0037-gather-inversion-of-control-topology.md # Inverting context assembly dependencies to Cartographer.
│   │   │   ├── 0038-decoupled-topology-engine-partitioned-manifest-two-stage-slew-limiting.md # Stage 1 (VFS) and Stage 2 (CTX) slew limiters.
│   │   │   ├── 0039-decentralized-manifest-signature-sync-and-topology-boot.md # Syncing manifest signatures statelessly on UI boot.
│   │   │   ├── 0041-deprecation-of-ui-zones-and-presentation-decoupling.md # Deprecation of UI zones and presentation decoupling.
│   │   │   ├── 0042-vfs-logical-uri-boundary-standardization-and-path-heuristic-purge.md # Standardized vfs:// logical URI boundaries and purged legacy path heuristics.
│   │   │   ├── 0043-client-offline-provider-and-offline-engine.md # Client offline provider, SW core vendorization, and outbox reconciliation.
│   │   │   ├── 0044-ruamel-yaml-frontmatter-parsing-and-uri-event-canonicalization.md # Round-trip YAML frontmatter parsing and canonical vfs:// event normalization.
│   │   │   ├── 0045-two-pass-deterministic-boot-sequence.md # Two-pass deterministic boot sequence bisecting spatial discovery and deferred mutation.
│   │   │   ├── 0046-unified-watchdog-debouncer-and-manifest-caching.md # Unified Watchdog debouncer, pre-I/O intent capture, and thread-local manifest caching.
│   │   │   ├── 0047-queued-event-barrier-sentinel-vfs-synchronization.md # Queued event-driven barrier sentinel for exact VFS write watermark synchronization.
│   │   │   ├── 0048-akasa-kernel-package-extraction-and-insetu-uri-wrapper.md # Extraction of Tier 1 Kernel into standalone 'akasa' package and InSetuURI domain wrapper.
│   │   │   ├── 0049-sse-telemetry-pipeline-ram-slew-limiter-and-on-demand-context-compilation.md # Real-time SSE telemetry pipeline, Stage 1 RAM queue slew limiting, and on-demand context compilation.
│   │   │   ├── 0050-openapi-spec-gateway-universal-binary-execution-and-workspace-event-routing.md # Real-time OpenAPI 3.0 spec gateway, universal binary execution wrapper, and multi-tenant workspace event routing.
│   │   │   ├── 0051-generic-dag-compilation-chain-resolution-and-step-anchoring.md # Generic Akasa DAG compilation chain resolution, positional step anchoring, and Watchdog manifest exclusion.
│   │   │   ├── 0052-polymorphic-uri-coercion-bucket-address-refinement-and-sse-step-telemetry.md # Polymorphic InSetuURI coercion, BucketAddress SSOT refinement, and un-blocked SSE step telemetry.
│   │   │   ├── 0053-git-state-resolution-autostash-pulls-and-non-fast-forward-resilience.md # Git rebase/merge state resolution, autostash pulls, and multi-repo sweep isolation.
│   │   │   ├── 0054-multi-column-viewport-projections-and-virtual-buffer-editing.md # Multi-column viewport projections and virtual buffer editing.
│   │   │   ├── 0055-vfs-parity-action-middleware-and-singleton-modal-deprecation.md # VFS parity gatekeeper action middleware, singleton file modal deprecation, and InSetuURI coercion hooks.
│   │   │   ├── 0056-system-sdk-module-renaming-spatial-grid-routing-and-syntax-fallback.md # System SDK module renaming, spatial grid routing, and Tree-Sitter syntax fallback.
│   │   │   ├── 0057-workspace-swap-layout-eviction-and-yv-icon-migration.md # Pre-swap layout eviction, yv-icon migration, and primitive alias purge.
│   │   │   ├── 0058-universal-llm-gateway-react-agent-harness-and-vfs-modal-projection-decoupling.md # Universal LLM gateway, autonomous ReAct agent harness, and spatial VFS projections.
│   │   │   ├── 0059-extension-modal-annihilation-spatial-projection-migration-and-store-eviction.md # Extension modal annihilation, spatial viewport projections, and store eviction governance.
│   │   │   ├── 0060-git-aware-topology-manifest-sync-and-spatial-diff-projections.md # Git-aware topology CQRS ledger, real-time manifest delta sync, and spatial diff projections.
│   │   │   ├── 0061-polymorphic-bulk-entity-actions-subsumption-pruning-and-recursive-vfs-eviction.md # Polymorphic bulk entity actions, subsumption pruning, and recursive VFS eviction.
│   │   │   ├── 0062-projection-popouts-occ-concurrency-and-memoized-manifest-cqrs.md # Ephemeral pop-out windows, SHA-256 OCC conflict detection, and memoized manifest derivations.
│   │   │   ├── 0063-atomic-vfs-bulk-mutations-popout-presence-and-sw-consolidation.md # Atomic VFS bulk mutations, popout presence heartbeat, and Service Worker consolidation.
│   │   │   ├── 0064-core-prompt-engine-virtual-module-templates-and-job-api-unification.md # Core prompt engine graduation, virtual module template projection, and Akasa job API unification.
│   │   │   ├── 0065-repository-data-containment-extension-state-hydration-and-security-hardening.md # Repository data containment (.insetu-data/), dual-scope notes migration, and cryptographic hook gating.
│   │   │   ├── 0066-canonical-uris-inter-workspace-mounts-and-config-cascade-hardening.md # Canonical scheme:// URIs, inter-workspace ws:// mounts, and 3-tier configuration cascade hardening.
│   │   │   ├── 0067-universal-extension-suite-modernization-and-domain-mounts.md # Universal extension suite modernization, declarative domain mounts, and SDK standardization.
│   │   │   ├── 0068-hierarchical-vfs-sieve-sub-bucket-filtering-and-settings-hub.md # Hierarchical VFS sieve, .gitignore sub-bucket filtering, and unified OS Settings Hub.
│   │   │   ├── 0069-managed-app-server-preview-bulk-vcs-and-memory-telemetry.md # Managed dev server preview supervisor, bulk Git VCS actions, and kernel memory telemetry.
│   │   │   └── 0070-akasa-kernel-lifecycle-encapsulation-and-lifeboat-resilience.md # Akasa kernel lifecycle encapsulation, 4-file membrane isolation, and Lifeboat FS resilience.
│   │   └── superseded/             # Archived and superseded architectural decision records.
│   │       ├── .gitkeep            # Git folder retention.
│   │       ├── 0033-kernel-package-encapsulation-and-root-wrapper-cleanup.md # Moving kernel dependencies to isolated packages (akasa).
│   │       └── 0040-system-configuration-ssot-and-multi-scoped-settings.md # Centralized settings schema definition and hierarchical scope isolation (daemon, workspace, repo).
│   ├── brainstorm/                 # Exploratory architecture notes and design scratchpad.
│   │   └── 2026-11-09-sota-agentic-frontiers-on-unified-primitives.md # High-leverage designs for dynamic stack-trace proximity filters, deterministic Best-of-N patch tournaments, sub-turn streaming probe interce...
│   ├── models/                     # Human-authored subsystem mental models and state-machine invariant specifications.
│   │   ├── agent_harness_control_axes.md # Move agent-model-appendix.md from docs/plans/ into docs/models/agent_harness_control_axes.md so it lives alongside agent_orchestrator_and_ra...
│   │   ├── agent_orchestrator_and_rag.md # Black-box DAG execution contracts, the 6 volatility-ordered context buckets, fork-join holding confinement, and self-contained healing loops...
│   │   ├── card_and_action_model.md # Mental model for cards and actions: four card zones, width tiers from the card's column band, fit-then-overflow action rows, and the registry...
│   │   ├── column_bands.md         # One column unit decides how many columns fit and which layout step every element takes; a separate compact threshold only tightens horizonta...
│   │   ├── frames.md               # Mental model for frames: a frame is a stance toward the work, defined by its orientations; frames pair across open and fixed goals; grain, r...
│   │   ├── mddb_and_tracker.md     # Recursive Markdown-as-a-Database records, heading-scoped sub-record spans, Containment vs. Ur-Record intersection graphs, and zero-hack structural lenses.
│   │   ├── origins_and_authority.md # Mental model: every call carries an origin saying who started it, and its class decides what the call may do (people anything, insetu's upke...
│   │   ├── proximity_filters_and_domain_jumps.md # Composable RAG retrieval algebra unifying AST call graphs, Hebbian affinity, string fuzziness, vector embeddings, custom multiplex schemas,...
│   │   ├── replacing_claiming_and_sending.md # The three rules for what a write may replace, what an answer may claim and what may leave inSetu.
│   │   ├── testing_profiles.md     # Mental model for testing profiles: named ways to run a repository's tests, approval that follows the code, sandbox levels, the test map and...
│   │   ├── write_rules.md          # Adds the write rules model (your dictation of 12-18), with section 3's lease text as approved 12-20 16:16 ET in place of its two earlier bul...
│   │   └── yomama_bridge.md        # Three-phase state machine, canonical ordering, n-1 healing, and content-addressed signature invariants for the Yomama Sync Bridge.
│   └── plans/                      # Architectural blueprints and multi-sprint implementation plans.
│       ├── 2026-08-09-keyboard-shortcuts-editor.md # Blueprint: Native Keyboard Shortcuts Hub & Live HUD (sys:shortcuts)
│       ├── 2026-10-30-repo-facts-and-directives.md # Architectural Blueprint: Layered Settings, Repository Facts, and Directives
│       ├── 2026-11-02-decomposing-god-objects-across-the-triad.md # RFC: Decomposing God Objects & Purifying the System Module Across Akasa, Sutram & inSetu
│       ├── 2026-11-02-multitenant-scope-sutram.md # RFC: Multi-Tenant Scope Isolation, Ordered Quiescence & Fault-Barrier Architecture
│       ├── 2026-11-03-routine-expression-compiler-and-parser-unification.md # Create blueprint stub for compiler-grade routine condition parsing and Yomama parser unification, explicitly marked for human-architect disc...
│       ├── 2026-11-03-six-bucket-orchestrator-and-composable-rag.md # Refactor orchestrator.py, engine_agent.py, and context_assemble.py to implement the 6-bucket envelope, 4 resource lenses, composable RAG uni...
│       ├── 2026-11-03-subsystem-mental-models-and-worker-fault-transparency.md # Create a blueprint for institutionalizing Subsystem Mental Models across the core engines, wiring blast-radius model injection, and enforcin...
│       ├── 2026-11-04-ast-import-rewriting-file-moves.md # Plan: Moves That Keep Imports Working (Bridge Issue #15, RELOCATE Targets, AST Import Rewriting)
│       ├── 2026-11-04-prompts-tree.md # Plan stub for one prompts tree: canonical templates materialized per repository by scope, overrides that never overwrite, directives as stac...
│       ├── 2026-11-04-system-notices.md # Plan: System Notices, One Mechanism for Everything That Needs Your Attention
│       ├── 2026-11-05-core-extension-sdk-abstractions.md # Consolidates six recurring UI, VFS, and SQLite/Frontmatter patterns across citations, research, ingest, notes, publish, and skills into Ring...
│       ├── 2026-11-07-post-diff-audit-and-mvcc-concurrency.md # Post-Diff Audit Remediation, Greenfield Hygiene & Multi-Actor MVCC Plan
│       ├── 2026-11-08-alternate-engines.md # Alternate Engines: Cloud Workspaces, Offline Capability Handlers, Python in the Browser and a Frontend-Only Deployment
│       ├── 2026-11-09-mddb-and-tracker-streamlining.md # Migrate Tracker from status-folder file shuffling and setDynamicLayoutSlots tab repeaters to the unified md-db record/edge ledger, URI-stabl...
│       ├── 2026-11-09-sutram-backend-adapter-and-akasa-transport-contract.md # Formalize the symmetric Backend Adapter interface in Sutram (mirroring SutramUIAdapter on the chassis edge), ship AkasaBackendAdapter as the...
│       ├── 2026-11-10-agent-loop-and-sandbox.md # One plan for what 'the agent works' means: a run takes a task and returns a staged Yomama stack, a transcript and a result; edits stage in a...
│       ├── 2026-11-10-in-app-help.md # Help that ships inside the package: per-module help declared in manifests, a read-only ctx://help/ volume, a skippable getting-started tutor...
│       ├── 2026-11-10-update-release-pipeline.md # Plan for restructuring the update extension around one release pipeline that works for any project type: a release declaration that travels...
│       ├── 2026-11-11-jit-virtual-context-recipes.md # Plan (Speculative): JIT Virtual Context Recipes, Dual-Tier LRU/TTL Artifact Cache & Gesture-Safe Client Share
│       ├── 2026-11-11-sarga-cognitive-vm-blueprint.md # Create a clean, domain-agnostic architectural blueprint for extracting sarga (the standalone Cognitive Virtual Machine) between akasa and do...
│       ├── 2026-11-11-test-legitimacy-quiescence-and-mutation-gates.md # Plan: Test Suite Legitimacy — Deadlock Timeouts, Worker Quiescence, DAG Execution Assertions & Targeted Mutation Gates
│       ├── 2026-11-12-lens-contract.md # New plan for the lens contract shared by every context provider (roadmap P25).
│       ├── 2026-11-12-memory-and-conversation-ledger.md # New speculative plan: conversation history and long-term memory on one ledger, mapped onto the session ledger, md-db and the lens contract,...
│       ├── 2026-11-12-shared-test-kit.md # New plan for the shared test kit, one pytest plugin package for every Callosemic repository (roadmap P25).
│       ├── 2026-11-14-greenfield-agent-compute-contract-and-envelope-unification.md # Create the canonical greenfield plan for unifying RoutineEnvelope (retiring chain_context), formalizing the Two-Sided LLM Compute Contract (...
│       ├── 2026-11-15-sutram-css-vacuum-and-data-primitives.md # Create a plan for standardizing tabular readouts and micro-sparkbars in `sutram` / `yenvui` under the Zero-CSS & Zero-Inline-Style Lego Bloc...
│       ├── 2026-11-19-entity-descriptor-and-action-coeffects.md # Create architectural plan for the live InSetuEntityDescriptor resolver, polymorphic chunk SSOT, declarative action coeffects, and full card/...
│       ├── 2026-11-28-akasa-db-transactions-and-domain-db-isolation.md # Cross-repo plan lifting session_transaction into akasa.db.DatabaseWrapper.transaction(), adding declarative SQLite views, stamping bridge_le...
│       ├── 2026-12-06-frontend-event-bus-decoupling.md # Plan for browser modules that call another domain's store directly to reach it through events and declared reads instead, with a fitness rul...
│       ├── 2026-12-07-what-machines-may-do.md # Plan: What machines may do (origins, capabilities, configuration, secrets), with Phase 1 implemented and Phases 2 and 3 to come.
│       ├── 2026-12-08-what-machines-may-do-deferred-abstractions.md # The plan for what Phase 1 of What machines may do fixed only at the level its bug needed.
│       ├── agent-briefs/           # Cross-model review briefs and implementation handoff notes.
│       │   ├── .gitkeep            # Git folder retention.
│       │   ├── gemini_agent_harness_and_rag_lane.md # Parallel Lane Brief: Agent Harness, 6-Bucket RAG Funnel & Dogfooding Observability
│       │   └── gemini_offline_bridge_followup.md # Follow-up for Gemini: after the Nov 9 round
│       └── archived/               # Superseded and historical ADR documents.
│           ├── 2026-11-03-s8-confirmed-protected-changes.md # Plan: S8 Confirmed Protected Changes, One Attestation Store, Smoke Test, Last-Good Lifeboat
│           ├── 2026-11-05-sutram-offline-architecture-plan.md # Sutram Autonomous Offline Kernel & Host Policy Inversion Plan
│           ├── 2026-11-05-yomama-cell-ir-and-inline-timeline-healing.md # Archive completed Yomama PatchCell identity and inline healing plan.
│           ├── 2026-12-11-branch-identity.md # Archive the completed plan beside the others.
│           └── gemini_card_actions_and_r1_handoff.md # Archive the R1 card-actions brief: all three sprints shipped and the clip is recorded.
├── insetu/                         # Python application package.
│   ├── .gitkeep                    # Git folder retention.
│   ├── app.py                      # [Micro-Kernel & Extension Bootloader]
│   │   ├── def load_workspace_extensions() # Two-stage topological bootloader separating Tier 2 Core and Tier 3 extensions with fault quarantine.
│   │   ├── def parse_semver(v_str) # Converts a SemVer string into a comparable integer tuple (major, minor, patch).
│   │   ├── def eval_single_clause(v_tuple, clause) # Evaluates a single comparison clause against a version tuple.
│   │   ├── def satisfies_range(version_str, range_str) # Evaluates compound range expressions (e.g., '>=5.0.0 && <6.0.0').
│   │   ├── def resolve_python_vendors(active_exts) # Statelessly scans core and extension vendor.json manifests to resolve and inject Python dependencies.
│   │   ├── def resolve_js_vendors(active_exts) # Resolves and builds the JS import map for the frontend bootloader statelessly.
│   │   ├── def serve_extension_static(ext_name, filename) # Serves static assets and vendored dependencies directly from an extension directory.
│   │   ├── def serve_extension_js(ext_name) # ADR 0012: Dynamically serve frontend JS from the bundled extension subdirectory.
│   │   ├── def sw()                # Serves the root Service Worker script (/sw.js) with no-cache headers.
│   │   ├── def root_readme()       # Serves the repository README.md over HTTP.
│   │   ├── def manifest()          # Generates a dynamic, instance-scoped PWA manifest with cache-busted icon paths.
│   │   ├── def intercept_local_static_assets() # Intercepts standard static asset routing routes before Flask's native static file engine serves them, checking the local environment first.
│   │   ├── def favicon()           # Serves the application favicon asset.
│   │   ├── def api_system_panic()  # Initiates a hard OS process shutdown and leaves a panic breadcrumb for external supervisors.
│   │   ├── def recovery_ui()       # Zero-JS escape hatch in case the frontend bundle is completely bricked.
│   │   ├── def resolve_frontend_build_manifest() # Single Source of Truth for frontend build identity and offline module discovery: 1.
│   │   ├── def compute_build_id()  # Returns a deterministic build ID by resolving the current frontend asset manifest.
│   │   ├── def index()             # Renders the main SPA index with injection of instance settings, extension blueprints, and dynamic module assets.
│   │   ├── def inject_bypassed_extensions(cfg, workspace_id, **kwargs) # Injects quarantined and bypassed extension diagnostic metadata into the workspace config payload.
│   │   └── def run_app()           # Starts the Flask/Werkzeug server with kernel initialization and background worker ignition.
│   ├── cli.py                      # [Daemon & Process Management]
│   │   ├── def scaffold_profiles(cwd) # Minimal zero-dependency profile bootstrapper for the Immutable Recovery Bootloader.
│   │   ├── def load_recovery_app(cwd) # The lifeboat's run_recovery_app, or the last-good copy's when the current lifeboat will not import (S8).
│   │   └── def main()              # CLI entrypoint dispatching serve, init, service, auth, gui, mcp, and extension subcommands.
│   ├── core/                       # Core frontend SDK and UI components.
│   │   ├── __init__.py             # Module initialization.
│   │   ├── agent/                  # Autonomous ReAct agent harness and streaming chat interface.
│   │   │   ├── __init__.py         # Module initialization.
│   │   │   ├── agent.js            # Agent chat streaming UI, turn history, and session management.
│   │   │   │   ├── function agentSettingField(id) # Footer toggles show the label and description the agent settings schema declares, so they match the Settings hub.
│   │   │   │   └── class InSetuCoreAgent # Agent chat streaming UI managing turn history, session state, token ledgers, and patch orchestration.
│   │   │   ├── agent_handoff_and_plan.js # Context Budget Floating HUD, External Web-Chat Handoff Panel, and Multi-Step Plan Stepper components for Agent Chat.
│   │   │   │   ├── function estimateFileTokensFromState(filepath, tier, fileTokenMap) # Estimates token count for a file URI using fileTokenMap, open FsStore buffers, or tier heuristics.
│   │   │   │   ├── function estimateWorkingSetTokensFromComponent(comp) # Computes total estimated working-set tokens across scoped constitution, reference slices, pinned files, and prompt input.
│   │   │   │   ├── class InSetuAgentContextHud # Floating Context Budget and Session Spend HUD component for Agent Chat.
│   │   │   │   ├── function ensureAgentSessionTelemetryCompiled(comp, { latestTurnOnly = false }...) # Compiles session or latest-turn AI telemetry context and pre-warms the VFS share cache.
│   │   │   │   ├── function queueNextPlanStep(comp, nextTask, { draft = true }...) # Updates composer state for the next plan step by pinning files and preparing a draft prompt for the user.
│   │   │   │   ├── function buildAgentTelemetryMenuItems(comp) # Builds dropdown menu items for copying, sharing, or downloading latest-turn, full-session, or .zip telemetry dossiers.
│   │   │   │   ├── class InSetuAgentHandoffPanel # External Web-Chat handoff composer with Same-Window Delta vs. New-Window Full context selector.
│   │   │   │   └── class InSetuAgentPlanStepper # Manages execution plan progress, task completion, and promotion of plans to file-based assets.
│   │   │   ├── agent_routine_studio.js # Declarative Routine Studio and Routine Catalog UI components extracted from agent.js (God-Objects Wave 3.3).
│   │   │   │   ├── function formatWavefrontBadge(wavefronts) # Formats a compact topological wavefront progression badge string for routine cards.
│   │   │   │   ├── class InSetuAgentRoutineProjection # Visual DAG step builder and raw Markdown-as-Code routine editor projection.
│   │   │   │   └── class InSetuCoreAgentRoutines # Categorized catalog surface for browsing, filtering, and launching declarative routines.
│   │   │   ├── agent_staged_stacks.js # Collapsible DAG Execution Trace ("Thinking") and Staged Patch Stacks components for the Agent Chat view.
│   │   │   │   ├── function hasYomamaPatchBlocks(text) # Returns true when a string contains any Yomama v4 patch or lifecycle directive marker.
│   │   │   │   ├── function renderAgentMessageItem(comp, m, mIdx) # Renders a live user/assistant message, a session-repair warning, or a collapsible rewound event group.
│   │   │   │   ├── class InSetuCoreAgentSessions # Sidebar widget for managing chat sessions with archiving, renaming, and search capabilities.
│   │   │   │   ├── class InSetuAgentExecutionTrace # Collapsible execution trace component for Agent Chat turns, displaying DAG steps and status.
│   │   │   │   └── class InSetuAgentStagedStacks # Component displaying staged patches and quickpacks with actions to commit or inspect in the Bridge.
│   │   │   ├── agent_store.js      # Agent Harness state store (AgentStore) and routine target URI classifier extracted from agent.js (God-Objects Wave 3.3).
│   │   │   │   ├── function getFirstOpenPlanTask(plan) # Returns the active open task (by active_task_id if incomplete, else the first incomplete task) or null.
│   │   │   │   ├── function resolveStepMode(task) # Resolves a task's operational mode from its mode field, defaulting to 'edit'.
│   │   │   │   ├── function resolveDraftStepMode(mode) # Maps a step mode to a draft configuration, returning 'ask' for read-only modes and 'code' otherwise.
│   │   │   │   ├── function formatStagedTaskActionLabel(act) # Formats a staged TASK_MANAGE action button label, naming promoted files for read-to-target promotions.
│   │   │   │   ├── function getAllAgentCommandOptions(routines = []) # Builds the merged list of built-in slash modes and discovered declarative routine command triggers.
│   │   │   │   ├── function preWarmHandoffContext(handoffWrapper) # Pre-warms full or delta handoff context artifacts into the VFS share cache on pause.
│   │   │   │   └── function classifyRoutineTargetUri(rawInc) # Validates a routine include URI against loaded contexts, diffs, prompts, and repositories.
│   │   │   ├── agent_turns.js      # The chat's side of one turn at a time: sends a prompt, follows the live turn and the next one, and lists the prompts that wait.
│   │   │   │   ├── function commandPill(p) # Generates a UI label for a chat prompt based on its routine scope or mode.
│   │   │   │   ├── function turnHandlers(comp, sesId, turn) # What happens on the page as a followed turn runs and ends.
│   │   │   │   ├── function sendTurn(comp, sesId, payload, takeBack) # Sends a prompt.
│   │   │   │   ├── function syncTurns(comp, sesId, { refresh = false }...) # Asks the server which turn the open session runs and what waits, and follows that turn if this page doesn't.
│   │   │   │   ├── function openSessionTurns(comp, sesId) # Another session is open: what waits there is not known yet.
│   │   │   │   ├── function returnToComposer(comp, returned) # Prompts a stop handed back go in front of what is in the composer.
│   │   │   │   ├── function stopTurn(comp, sesId) # Stops the open session's turn.
│   │   │   │   ├── function returnAnswer(sesId, words, paused) # An answer to a paused turn was refused: the words go back to the composer, and what was paused to its panel, if its session is still open.
│   │   │   │   ├── function removeWaitingPrompt(comp, sesId, waitingId) # Requests the removal of a queued prompt and refreshes the session turn state.
│   │   │   │   └── function renderWaitingPrompts(comp) # Renders the UI footer displaying pending prompts that wait for the current turn to complete.
│   │   │   ├── commands.py         # Colon-scoped slash command tokenizer and mode resolver extracted from envelope.py (Sprint A2.0).
│   │   │   │   ├── def parse_colon_command_tokens(raw_prompt) # Parses universal colon-scoped slash commands (/code, /upkeep:docs, /upkeep:docs:apply, /user:upkeep:docs).
│   │   │   │   └── def parse_slash_command(raw_prompt, explicit_mode, routine) # Parses leading colon-scoped slash commands (/code, /plan, /ask, /yomama, /upkeep:docs, /user:<id>:<scope>, /undo).
│   │   │   ├── engine_agent.py     # ReAct agent execution loop, prompt packing, and self-healing patch retry logic.
│   │   │   │   ├── def api_record_session_transaction(ctx) # Records a committed Bridge transaction and modified files to keep session history and state synchronized.
│   │   │   │   ├── def api_agent_plan_task(ctx) # Marks plan tasks complete, applies managed directives, or promotes ephemeral plans to markdown files.
│   │   │   │   ├── def get_routines(ctx) # Lists all available declarative Markdown and YAML routines with wavefront metadata, timings, contexts, diffs, and prompts.
│   │   │   │   ├── def api_save_routine(ctx) # Validates and saves or forks a declarative routine in the workspace or user-template directory.
│   │   │   │   ├── def api_delete_routine(ctx) # Deletes a workspace or user-template routine override, optionally reverting to a built-in template.
│   │   │   │   ├── def api_approve_routine_uri_fix(ctx) # Human-only route applying an approved canonical URI fix to a refused routine file through bridge.sync after verifying expected_hash.
│   │   │   │   ├── def api_ensure_plan_file(ctx) # Resolves or creates a canonical Markdown plan file URI for the /plan routine.
│   │   │   │   ├── def get_sessions(ctx) # Retrieves lightweight metadata for all chat sessions in the active workspace along with constitution files.
│   │   │   │   ├── def create_session(ctx) # Creates a new chat session record and returns the session state.
│   │   │   │   ├── def api_rename_session(ctx) # Renames an existing chat session using the provided session_id and title.
│   │   │   │   ├── def api_archive_session(ctx) # Archives or unarchives a chat session based on the provided session_id and status.
│   │   │   │   ├── def api_delete_session(ctx, session_id) # Permanently deletes a chat session and its associated transcript messages.
│   │   │   │   ├── def api_ingest_reply(ctx) # Ingests reply text by compiling QUERY_CONTEXT blocks, stripping patch/probe blocks, and recording prose messages.
│   │   │   │   ├── def delete_chat_message(ctx, message_id) # Rewinds a session to before the target message_id without deleting records or restoring the composer.
│   │   │   │   ├── def api_rewind_session(ctx) # Rewinds a chat session to a target message_id or session, optionally restoring the composer and workspace state.
│   │   │   │   ├── def get_messages(ctx, session_id) # Retrieves canonical message history, compacted view, state metrics, token ledgers, and plan contracts.
│   │   │   │   ├── def cancel_agent_turn(ctx) # Aborts an active agent turn and clears any pending checkpoint or job status.
│   │   │   │   ├── def get_waiting_prompts(ctx) # A session's live turn, the prompts that wait, and when they go in (human-only).
│   │   │   │   ├── def api_remove_waiting_prompt(ctx) # Takes back one waiting prompt; it is returned in 'returned' (human-only).
│   │   │   │   ├── def undo_last_agent_turn(ctx) # Reverts the most recent Yomama Bridge transaction(s) for the specified chat session.
│   │   │   │   └── def submit_prompt(ctx) # Dispatches user prompts, routine requests, or undo commands into the agent worker chain.
│   │   │   ├── envelope.py         # Unified 6-Bucket RoutineEnvelope, ContextArtifact value object, and Web-Chat delta state machine.
│   │   │   │   ├── class ContextArtifact # Represents a single URI-addressed artifact mounted in one of the 6 canonical context buckets.
│   │   │   │   ├── class RoutineEnvelope # State and working-set container for a declarative Routine, maintaining volatility buckets and delta state.
│   │   │   │   └── def record_trace_step(target_state, context_lock, node_id) # Appends or updates a structured node execution trace record on `RoutineEnvelope.execution_trace` (or a legacy `chain_context` dict).
│   │   │   ├── expressions.py      # Declarative routine condition evaluator, 256KB scratch vaulter, and Yomama block prose stripper.
│   │   │   │   ├── def normalize_condition_expr(raw_expr, chain_context) # Token-safe normalizer binding {{ var | fallback }} placeholders and 'contains' operators for AST evaluation.
│   │   │   │   ├── def evaluate_when_condition(when_expr, chain_context) # AST-restricted, zero-eval conditional evaluator for 'when' / 'condition' / 'until' expressions.
│   │   │   │   └── def vault_if_oversized(ctx, node_id, output_dict) # Spills node outputs >= 256 KB to ephemeral scratch storage via ctx.jobs.write_scratch.
│   │   │   ├── handoff_contract.py # Web-Chat wavefront handoff collection, test-run summary injection, and paused_for_user checkpoint assembly extracted from llm_contract.py.
│   │   │   │   ├── def build_web_chat_handoff_branch(ctx, n_node, routine, routine_id, ...) # Compiles a canonical web_chat handoff branch dictionary for an LLM node's Ingress contract.
│   │   │   │   ├── def build_paused_for_user_response(branches_list, routine, routine_id, w_idx, ...) # Constructs the canonical paused_for_user checkpoint response for one or more Web-Chat handoff branches.
│   │   │   │   └── def collect_wavefront_handoff_branches(ctx, active_wave_nodes, handoff_responses, routine, ...) # Evaluates active LLM nodes to compile pending handoff branches and check for context overflows.
│   │   │   ├── llm_contract.py     # Formal Two-Sided LLM Compute Boundary Contract (Ingress prompt/handoff compilation and Egress probe, TASK_MANAGE, and working-set delta pipeline).
│   │   │   │   ├── def prepare_llm_prompt_and_system(ctx, node, routine, envelope) # Compiles the tier, system prompt, and user prompt for an LLM node using the RoutineEnvelope.
│   │   │   │   └── def execute_llm_dag_node(ctx, node, routine, routine_id, ...) # Executes a 'type: llm' node under the Unified Ingress/Egress Compute Contract, managing state and returns.
│   │   │   ├── orchestrator.py     # Declarative YAML routine DAG interpreter, conditional evaluator, and 256KB scratch vaulter.
│   │   │   │   ├── def interpolate_payload_values(value, scope) # Recursively interpolates mustache placeholders in strings inside lists and dicts; non-strings pass through unchanged.
│   │   │   │   └── def execute_declarative_routine(ctx, **kwargs) # Runs a declarative routine as machine work, enforcing session-based read-only checks for all side effects.
│   │   │   ├── plan_ledger.py      # Pure plan state reductions and VFS plan-file projection helpers for multi-step execution plans and TASK_MANAGE directives.
│   │   │   │   ├── def enrich_plan_task_reads(task_dict, candidate_reads) # Appends unique read URIs not matching target files onto a task's read list.
│   │   │   │   ├── def record_step_read(active_plan, uris) # Records specified URIs on the active task's read list and returns the task and added URIs.
│   │   │   │   ├── def apply_gather_plan_discoveries(envelope, discoveries) # Agent-side recorder applying gather's returned plan and read discoveries onto envelope.active_plan.
│   │   │   │   ├── def record_query_context_reads(envelope, discoveries) # Agent-side recorder applying gather's returned QUERY_CONTEXT read discoveries onto envelope.active_plan.
│   │   │   │   ├── def register_session_readonly_for(ctx, envelope) # Registers the session's read-only set with the write layer (insetu.core.session_writes), which checks every machine write of the session aga...
│   │   │   │   ├── def check_patch_against_step_scope(patch_text) # Gate validating Yomama patches against read-only sets and active step targets, enforcing URI exactness.
│   │   │   │   ├── def apply_task_manage_to_plan(plan_obj, actions) # Pure plan-state reducer wrapper over `reduce_plan_actions` with zero SQL or VFS I/O.
│   │   │   │   ├── def partition_turn_task_directives(raw_text) # Extracts `TASK_MANAGE` directives and partitions them into `(immediate_ops, staged_for_ui, cleaned_patch_text)`.
│   │   │   │   ├── def validate_strict_plan_actions(plan_obj, actions) # Validates apply_task_actions ops against `plan_obj`, raising SessionActionError (400 unknown op, 404 missing task).
│   │   │   │   ├── def evaluate_ingested_reply_directives(raw_text) # Gate processing ingested replies, filtering pins and running patch-scope checks before settlement.
│   │   │   │   ├── def reconcile_plan_file_ticks_on_disk(ctx, plan_obj) # Projects completed tasks from authoritative `plan_obj` onto the session's backing Markdown plan file via VFS.
│   │   │   │   ├── def resolve_canonical_plan_uri(ctx, title, repo, tasks, ...) # Single Source of Truth resolver for canonical `vfs://<repo>/docs/plans/<date>-<slug>.md` URIs.
│   │   │   │   ├── def ensure_plan_file_payload(ctx, data) # Resolves or creates a canonical Markdown plan file URI for the `/plan` routine.
│   │   │   │   ├── def build_promoted_plan_state(ctx, session_id, plan_obj, repo) # Computes the promoted plan URI, updated plan dictionary, and canonical Markdown body without writing SQL or VFS.
│   │   │   │   ├── def held_patches(envelope) # The latest patch of each step that asked to write it and may not, so it has to reach the person's Apply.
│   │   │   │   ├── def with_held_patches(envelope, reply) # (the reply with each held patch it doesn't show, whether a step held one).
│   │   │   │   ├── def execute_bridge_sync_and_test_gate(ctx, node, routine, routine_id, ...) # Executes the `bridge.sync` step, handling patch verification, failure reporting, and state commitment.
│   │   │   │   └── def not_confirmed_in(sub_res) # A sub-routine whose writes akasa didn't confirm: its parent's node says so, so nothing after it runs.
│   │   │   ├── plans/              # Architectural blueprints and multi-sprint implementation plans.
│   │   │   │   ├── __init__.py     # Package marker for the agent's plan modules.
│   │   │   │   └── step_kinds.py   # The words a plan's step may take, with each word's kind, side and mode.
│   │   │   │       ├── class StepKindInfo # Resolved metadata for a single plan step word.
│   │   │   │       ├── def resolve_step_kind(word) # Returns the step definition (kind, side, mode, talk) for a given word, or None if unrecognized.
│   │   │   │       ├── def resolve_step_mode(word) # Resolves a step word to its epistemic mode; omitted (`None`) defaults to `'edit'`, while unknown or dropped words fall back safely to `'expl...
│   │   │   │       ├── def format_invalid_step_kind_error(task_id, bad_kind) # Formats the canonical ValueError/parse error for an invalid plan step kind.
│   │   │   │       └── def step_kinds_prompt_text() # Returns the canonical 18-word step-kinds guide from prompts/step_kinds.md.
│   │   │   ├── prompt_entry.py     # What a prompt asks for, read from its payload, and the session's snapshot when its turn starts (moved from engine_agent.py).
│   │   │   │   ├── class PromptRead(NamedTuple) # Parses raw prompt input into structured data including commands, routine names, and attachments.
│   │   │   │   ├── def synthesize_session_title(raw_prompt) # Derives a concise, human-readable conversation title from the first user prompt.
│   │   │   │   ├── def read_prompt(ctx, data) # What a prompt asks for, read from its payload; SessionActionError (400) when it can't be sent.
│   │   │   │   ├── def command_of(read, data) # The command a prompt runs under: waiting prompts with the same one go in together.
│   │   │   │   ├── def entry_snapshot(ctx, read, data) # Generates the session snapshot for a turn, including working set state and inferred session title.
│   │   │   │   └── def turn_inputs(read, data) # The routine inputs a prompt's payload sets.
│   │   │   ├── prompts/            # Management of global prompt templates and macro inclusions.
│   │   │   │   ├── routine_authoring_guide.md # Authoring guide for declarative Markdown-as-Code (ctx://routines/*.md) wavefront routines.
│   │   │   │   ├── start_session_protocol.md # Initializes an engineering or editorial session with repository landmarks, architectural directives, and the Yomama Patch Protocol.
│   │   │   │   ├── step_kinds.md   # Single-source prompt fragment defining the 18 plan step words and their meanings for routines, guides, schema directives, and refusal notes.
│   │   │   │   └── test_triage_rubric.md # Diagnostic rubric for triaging test suite failures against implementation code.
│   │   │   ├── routine_check.py    # Routine check: reports every routine whose prompts do not resolve, so a routine pointing at a moved or deleted prompt shows up in Routine St...
│   │   │   │   ├── def check_routine(ctx, routine) # Reports problems with a loaded routine, including missing prompts or unresolvable prompt URIs.
│   │   │   │   ├── def forget_routine_problems(workspace_id, saved_path) # Drops remembered check results: for one workspace when a prompt or routine file may have changed, or all of them.
│   │   │   │   └── def attach_routine_problems(ctx, routines) # Attaches cached prompt-resolution problems to each routine summary for Routine Studio.
│   │   │   ├── routine_grammar.py  # Pure zero-I/O Markdown-as-Code and YAML routine grammar: parsing, serialization, DAG wavefront compilation, and structural/URI/tier validati...
│   │   │   │   ├── def is_prose_document_uri(uri_or_path) # Returns True when a URI or path represents prose documentation, plans, or notes rather than executable source code.
│   │   │   │   ├── def compile_node_wavefronts(nodes) # Compiles routine nodes into level-order topological wavefronts via Ring 0 resolve_dag_wavefronts.
│   │   │   │   ├── def suggest_canonical_routine_uri(raw_uri) # Suggests the full canonical URI (ctx://...
│   │   │   │   ├── def format_non_canonical_uri_message(field_name, raw_value, proposed_fix) # Formats the refusal reason for a non-canonical routine frontmatter URI, naming proposed_fix when unambiguous.
│   │   │   │   ├── def find_non_canonical_routine_uris(routine_dict) # Returns [(field_name, raw_value, suggested_uri), ...] for any scheme-less URI in routine frontmatter.
│   │   │   │   ├── def response_path_error(response_path) # Returns an error message when a routine's response_path does not target a document file, else None.
│   │   │   │   ├── def validate_routine_definition(routine_dict, normalize_cond_fn) # Validates routine id, response_path, reserved node IDs, DAG wavefronts, and condition expressions.
│   │   │   │   ├── def parse_routine_content(raw_text, fallback_id, is_markdown) # Parses and LRU-caches Markdown-as-Code (.md) or YAML (.yaml/.yml) routines into deep-copied definitions.
│   │   │   │   └── def serialize_routine_to_markdown(defn) # Serializes a routine definition dict into Markdown-as-Code (YAML frontmatter + ## <node_id> sections).
│   │   │   ├── routine_loader.py   # Declarative Markdown-as-Code (.md) and YAML (.yaml) routine loader, serializer, and validator (God-Objects Wave 3.2).
│   │   │   │   ├── def persist_routine_response(ctx, routine, response_text) # Saves a routine's declared report (response_path) directly through the VFS and returns its URI.
│   │   │   │   ├── def resolve_raw_node_prompt(ctx, node, routine, epistemic_mode) # Resolves the raw un-interpolated prompt template for a routine node, selecting `mode_prompts[epistemic_mode]` when present.
│   │   │   │   ├── def list_available_routines(ctx) # Discovers all declarative routines (.md and .yaml) across Built-in Module .templates, Global User Templates, Workspace Overrides, and Share...
│   │   │   │   ├── def resolve_routine_mode(routine, requested_mode) # Resolves a requested slash mode against the routine's declarative `modes:` block.
│   │   │   │   ├── def load_routine_definition(ctx, routine_id) # Loads a declarative routine (.md or .yaml) across the 3-Tier Same-Name Override Cascade: 1.
│   │   │   │   ├── def save_routine_definition_payload(ctx, raw_payload) # Validates and persists a workspace or user-template routine override (`POST agent/routines/save`).
│   │   │   │   ├── def delete_routine_override_payload(ctx, raw_payload) # Deletes a workspace or user-template routine override (`POST agent/routines/delete`).
│   │   │   │   └── def approve_routine_uri_fix_payload(ctx, raw_payload) # Applies a human-approved non-canonical URI fix to a routine file through bridge.sync after verifying file hash.
│   │   │   ├── routines/           # Co-located Git declarative DAG routines (/audit and /closeout).
│   │   │   │   ├── ask.md          # Answers architectural and codebase questions without mutating files; asks for missing files with one QUERY_CONTEXT probe.
│   │   │   │   ├── bugfix.md       # Performs root-cause analysis on a bug report or stack trace and stages a minimal, non-regressive Yomama fix for a person to Apply.
│   │   │   │   ├── code.md         # Scouts relevant workspace files, generates surgical Yomama patches, and stages them for a person to Apply.
│   │   │   │   ├── debt_ratchet.md # Audits newly committed turn diffs for duplicate helpers, dead code, or boundary leaks and stages a surgical cleanup patch for a person to Apply if needed.
│   │   │   │   ├── implement.md    # Executes an architectural plan or ticket into concrete Yomama code patches and stages them for a person to Apply.
│   │   │   │   ├── map_reduce_audit.md # Declarative Markdown-as-Code routine for parallel map-reduce auditing across attached context files (migrated from map_reduce_audit.yaml per...
│   │   │   │   ├── plan.md         # Drafts or refines a persistent Markdown architectural plan using Yomama patches, staged for a person to Apply, and verifies all referenced file targets via Cartographer.
│   │   │   │   ├── refactor.md     # Executes behavior-preserving structural refactorings using Yomama RELOCATE, RENAME, and SEARCH/REPLACE blocks.
│   │   │   │   ├── scout_context.md # Scores candidate workspace files in parallel using the fast model tier to prune irrelevant context before synthesis.
│   │   │   │   ├── symbol_refactor.md # Declarative Markdown-as-Code routine for surgical AST symbol relocation and token-aware renaming across files (migrated from symbol_refactor...
│   │   │   │   ├── test.md         # Requests a background test run (testing.request) for a person to start from the test run card.
│   │   │   │   ├── upkeep.md       # Two-stage maintenance routine for documentation/symbol drift, zero-logic God-object modularization, and test suite relevance.
│   │   │   │   ├── workspace_turn.md # Classifies turn intent, and hands the turn to the matching routine.
│   │   │   │   └── yomama.md       # Validates and commits the Yomama patch blocks a person sent, healing failed hunks against live VFS file contents; one that deletes or replaces a file is staged instead.
│   │   │   ├── schemas/            # Zero-dependency formal response schema registry and prompt directives.
│   │   │   │   ├── __init__.py     # Central formal response schema registry and prompt directive dispatcher.
│   │   │   │   │   ├── def register_schema(name, directive_fn, validator_fn) # Registers a formal response schema contract.
│   │   │   │   │   ├── def list_registered_schemas() # Returns a sorted list of registered schema contract identifiers.
│   │   │   │   │   ├── def get_schema_directive(schema_name) # Returns the prompt instruction directive for the requested schema.
│   │   │   │   │   ├── def validate_schema_response(schema_spec, raw_text) # Validates LLM output against a named registered contract or a JSON Schema dictionary.
│   │   │   │   │   ├── def strip_query_context_directives(raw_text, mark) # Removes bounded QUERY_CONTEXT blocks from raw_text (including mangled, escaped, or CRLF blocks), leaving `mark` in each one's place.
│   │   │   │   │   ├── def strip_text_search_directives(raw_text, mark) # Removes bounded TEXT_SEARCH blocks from raw_text (including mangled, escaped, or CRLF blocks), leaving `mark` in each one's place.
│   │   │   │   │   ├── def extract_query_context_blocks(raw_text) # Returns the normalized body of each bounded QUERY_CONTEXT block without stripping leading dashes.
│   │   │   │   │   ├── def extract_text_search_terms(raw_text) # Extracts search terms (one per line) from bounded TEXT_SEARCH blocks, stripping bullets and paired backticks while preserving leading '--' o...
│   │   │   │   │   └── def extract_query_context_directives(raw_text) # Extracts bounded QUERY_CONTEXT read directives from an LLM response, tolerating web-chat chevron meltdown.
│   │   │   │   ├── diagnostics.py  # Test diagnostic contracts and JUnit XML parser for post-syntax test verification.
│   │   │   │   │   ├── class TestFailureItem # Structured record of a single failing test assertion or error.
│   │   │   │   │   ├── class TestDiagnosticSchema # Unified contract for test results and diagnostic metadata used in testing workflows.
│   │   │   │   │   ├── def resolve_junit_node_id(classname, name, repo_root) # Resolves JUnit classname and name to a pytest node ID using path-based prefix matching.
│   │   │   │   │   ├── def parse_junit_xml(xml_content, exit_code, repo_root) # Parses JUnit XML output once, extracting failure nodes and passed/failed IDs.
│   │   │   │   │   ├── def parse_test_tail_output(output_text, exit_code) # Fallback parser extracting failure slices from raw stdout/stderr when JUnit XML is absent.
│   │   │   │   │   ├── def get_test_diagnostic_directive() # Returns the prompt directive for test diagnostic responses.
│   │   │   │   │   └── def validate_test_diagnostic_response(raw_text) # Validates an LLM output against the TestDiagnosticSchema contract.
│   │   │   │   ├── plan.py         # Hierarchical plan schema and markdown parser for the insetu_plan protocol.
│   │   │   │   │   ├── def normalize_plan_uri(raw) # Normalizes a single plan target, read, or file URI via InSetuURI.from_external_input (strict at ingress, tolerant for stored reads).
│   │   │   │   │   ├── def normalize_plan_uris(uris) # Normalizes and deduplicates a list or tuple of plan URI strings (strict at ingress, tolerant for stored reads).
│   │   │   │   │   ├── def first_open_plan_task(active_plan) # Returns the active open task (by active_task_id if incomplete, else the first incomplete task), or None.
│   │   │   │   │   ├── class PlanTask # Defines an atomic executable task with target files, read-only references, and a test verification contract.
│   │   │   │   │   ├── class PlanSprint # Sequential grouping of atomic tasks within an epic.
│   │   │   │   │   ├── class PlanDocument # Top-level structured representation of an active plan artifact.
│   │   │   │   │   ├── def parse_plan_markdown(raw_text) # Parses YAML frontmatter and task checklists from markdown into a PlanDocument structure.
│   │   │   │   │   ├── def serialize_plan_markdown(plan) # Serializes a PlanDocument back to canonical markdown with frontmatter.
│   │   │   │   │   ├── def get_plan_schema_directive(step_kinds_text) # Returns the prompt instruction directive for hierarchical plan generation.
│   │   │   │   │   ├── def validate_plan_response(raw_text) # Validates LLM plan responses against the hierarchical plan contract, ensuring tasks have metadata.
│   │   │   │   │   ├── def should_recommend_file_upgrade(tasks, is_ephemeral) # Returns True when an ephemeral plan is complex enough (>= 4 tasks or >= 6 target files or multi-repo) to suggest promoting to a file.
│   │   │   │   │   ├── def normalize_active_plan_dict(raw_tasks) # Normalizes raw task definitions into a canonical execution ledger, preserving completed state.
│   │   │   │   │   ├── def format_active_plan_meta_projection(active_plan) # Projects the active plan into a markdown string for LLM prompts, applying foveated lens focus to tasks.
│   │   │   │   │   ├── def build_promoted_plan_markdown(plan_obj, session_id) # Serializes an ephemeral `active_plan` dictionary into canonical `PlanDocument` Markdown.
│   │   │   │   │   ├── def tick_task_in_plan_markdown(raw_markdown, task_id, transaction_id) # Marks `- [ ] [task_id]` as `- [x] [task_id] (tx_...)` in-place inside a Markdown plan document.
│   │   │   │   │   └── def reduce_plan_actions(plan_obj, actions) # Pure in-memory reducer applying task-management operations to an active plan dictionary.
│   │   │   │   ├── rag.py          # RAG response contracts for MacroScout and ContextSlice retrieval.
│   │   │   │   │   ├── class MacroScoutSchema # Output contract for Stage 1 macro file discovery.
│   │   │   │   │   ├── class ContextSliceReference # A reference-only file slice specifying symbol signatures to retain.
│   │   │   │   │   ├── class ContextSliceSchema # Output contract for Stage 2 focused AST context assembly.
│   │   │   │   │   ├── def strip_markdown_fences(raw_text) # Strips markdown code fences and cleans trailing commas from raw LLM JSON text.
│   │   │   │   │   ├── def get_macro_scout_directive() # Returns the prompt instruction directive for macro file scouting.
│   │   │   │   │   ├── def validate_macro_scout_response(raw_text) # Validates an LLM output against the MacroScoutSchema contract.
│   │   │   │   │   ├── def get_context_slice_directive() # Returns the prompt instruction directive for fine-grained context slicing.
│   │   │   │   │   └── def validate_context_slice_response(raw_text) # Validates an LLM output against the ContextSliceSchema contract.
│   │   │   │   └── task_manage.py  # Extract TASK_MANAGE and pure checkbox-flip directive parsing out of schemas/plan.py into its own pure schema module.
│   │   │   │       └── def extract_task_manage_directives(raw_text) # Extracts TASK_MANAGE directives and detects checkbox-flipping patterns in Markdown search/replace blocks.
│   │   │   ├── session_errors.py   # Shared exception types for session ledger and turn settlement transaction failures (#114).
│   │   │   │   ├── class SessionRewindError(LookupError) # Raised when a forward-rewind target message is missing, superseded, mismatched, or invalid.
│   │   │   │   ├── class SessionNotFoundError(LookupError) # Raised inside a session transaction when the target session_id does not exist.
│   │   │   │   └── class SessionActionError(RuntimeError) # Raised inside a session transaction when a plan_task action cannot proceed.
│   │   │   ├── session_heal.py     # D1 corrupt-JSON detection, assistant-snapshot healing, agent.db quarantine recording, repair event emission (event_kind='repair'), and per-s...
│   │   │   │   ├── def read_or_heal_session_json(ctx, session_id, row, column_name, ...) # Inside a write transaction: strictly parses `column_name`; on corruption quarantines raw bytes in agent.db and restores from snapshot.
│   │   │   │   ├── def record_repair_event_message(ctx, session_id, repairs) # Appends one `role='event'` notice message (`event_kind='repair'`) inside the open transaction when any JSON field was healed.
│   │   │   │   ├── def heal_completed_turn_row(ctx, session_id, live_row, effective_row, ...) # Reads and heals all JSON columns for `settle_completed_turn` inside its write transaction.
│   │   │   │   ├── def heal_paused_turn_row(ctx, session_id, s_row_p, existing_ws_list, ...) # Reads and heals all JSON columns for `settle_paused_turn` inside its write transaction.
│   │   │   │   ├── def heal_ingested_reply_row(ctx, session_id, s_row) # Reads, heals, and persists repaired JSON columns for `settle_ingested_reply` inside its write transaction.
│   │   │   │   ├── def preview_session_plan_and_ws(ctx, session_id, row) # Lazily heals active_plan_json and working_set_json in memory before pre-transaction scope/directive checks.
│   │   │   │   ├── def heal_and_persist_budget_pause(ctx, session_id, s_row, updated_summary, ...) # Heals corrupt compacted_view_json and web_chat_state_json before persisting a paused_for_budget checkpoint.
│   │   │   │   └── def preview_promote_plan(ctx, session_id, s_row_pre) # Heals `active_plan_json` in memory before `promote_to_file` VFS save so corrupt JSON never 500s.
│   │   │   ├── session_housekeeping.py # Atomic session housekeeping and job-binding settlements extracted from turn_settlement.py (Wave 3.6).
│   │   │   │   ├── def settle_create_session(ctx, session_id, title) # Creates a new session in one DB transaction.
│   │   │   │   ├── def settle_rename_session(ctx, session_id, title) # Renames a session in one DB transaction.
│   │   │   │   ├── def settle_archive_session(ctx, session_id, archived) # Atomically updates session archive status and unregisters the session's read-only hold.
│   │   │   │   ├── def settle_delete_session(ctx, session_id) # Atomically deletes a session record and unregisters its read-only hold.
│   │   │   │   ├── def settle_cancel_turn(ctx, session_id) # Atomically clears an active session job and unregisters its read-only hold.
│   │   │   │   ├── def settle_budget_ratchet(ctx, session_id, resolved_budget) # Persists a ratcheted session budget ceiling in one DB transaction.
│   │   │   │   └── def settle_worker_error(ctx, session_id, turn, ran) # Clears active_job_id on worker exception in one DB transaction.
│   │   │   ├── session_json.py     # New: pure, zero-I/O JSON column decoding and lazy in-memory snapshot healing.
│   │   │   │   ├── def parse_strict_json_field(raw, default) # Parses a JSON column strictly against `type(default)`; returns `(value, error_or_none)`.
│   │   │   │   ├── def parse_json_field(row, key, default) # Decodes a JSON column from chat_sessions; raises ValueError on corrupt/wrong-type JSON when strict=True.
│   │   │   │   ├── def heal_field_in_memory(row, column_name, default, msg_rows) # Validates `row[column_name]` strictly; on corruption returns `(restored_value, repair_record)` without DB writes.
│   │   │   │   └── def heal_session_row_in_memory(row, msg_rows) # Validates all five chat_sessions JSON columns in memory (zero DB writes), lazily loading snapshots at most once on corruption.
│   │   │   ├── session_ledger.py   # Single SQL reader/writer for chat_sessions and chat_messages and BEGIN IMMEDIATE transaction owner on the agent database.
│   │   │   │   ├── def merge_web_chat_state(existing_raw, **updates) # Safely parses web_chat_state_json (treating None/'null'/corrupt JSON as {}) and merges updates.
│   │   │   │   ├── def insert_quarantine_record(ctx, session_id, column_name, raw_value, ...) # Inserts a corrupt JSON quarantine record into agent.db without committing.
│   │   │   │   ├── def next_session_seq(ctx, session_id) # Atomically allocates the next monotonic message sequence number for a chat session.
│   │   │   │   ├── def append_session_message(ctx, session_id, role, content) # Appends a new chat message to a session with sequence allocation and context hash capture.
│   │   │   │   ├── def clear_messages_compacted_into(ctx, session_id, message_ids) # Clears compacted_into_id on the specified messages without committing.
│   │   │   │   ├── def mark_messages_superseded(ctx, session_id, event_id, message_ids) # Marks the specified messages as superseded by event_id without committing.
│   │   │   │   ├── def get_session_row(ctx, session_id) # Reads a single chat_sessions row as a dict without committing.
│   │   │   │   ├── def list_sessions(ctx) # Lists lightweight metadata for all chat sessions ordered by update time.
│   │   │   │   ├── def resolve_session_id(ctx, session_id) # Resolves `session_id` if present in chat_sessions, otherwise returns the most recently updated session_id.
│   │   │   │   ├── def list_recent_session_checkpoints(ctx, limit) # Returns up to `limit` non-null checkpoint_json strings ordered by updated_at DESC.
│   │   │   │   ├── def list_live_session_messages(ctx, session_id) # Returns non-superseded chat_messages for a session ordered by sequence.
│   │   │   │   ├── def list_session_turn_messages(ctx, session_id) # Returns every non-event message for session_id, live and superseded (each with its superseded_by), ordered by seq ASC.
│   │   │   │   ├── def get_message_by_id(ctx, message_id) # Fetches a single chat_messages row by message_id (including superseded rows for msg:// resolution).
│   │   │   │   ├── def is_message_superseded(ctx, message_id) # True when message_id exists and a rewind has superseded it.
│   │   │   │   ├── def get_next_live_message(ctx, session_id, after_seq) # Returns the next live non-event message after a given sequence.
│   │   │   │   ├── def get_latest_live_user_message(ctx, session_id) # Returns the most recent live user message in `session_id`.
│   │   │   │   ├── def get_session_first_message_ts(ctx, session_id) # Returns the timestamp of the earliest message in a session, or 0.0 if empty.
│   │   │   │   ├── def list_all_recorded_session_transactions(ctx) # Returns all transaction IDs recorded in session metadata across the workspace.
│   │   │   │   ├── def find_unsettled_bridge_commit(ctx) # Delegates unsettled bridge commit lookup to the bridge telemetry module.
│   │   │   │   ├── def list_all_session_messages(ctx, session_id) # Returns all chat_messages rows for session_id (including events and superseded rows) ordered by seq ASC.
│   │   │   │   ├── def session_transaction(ctx) # Owns a single BEGIN IMMEDIATE transaction on the agent database, committing on exit and refusing nested transactions.
│   │   │   │   ├── def create_session_record(ctx, session_id, title, updated_at) # Inserts a new chat session record without committing.
│   │   │   │   ├── def rename_session_record(ctx, session_id, title, updated_at) # Updates the title of an existing chat session record without committing.
│   │   │   │   ├── def archive_session_record(ctx, session_id, archived) # Toggles or sets the archived status of a session record without committing.
│   │   │   │   ├── def delete_session_record(ctx, session_id) # Deletes a chat session and all associated messages without committing.
│   │   │   │   ├── def list_waiting_prompts(ctx, session_id) # The prompts waiting for the session's live turn to end, oldest first.
│   │   │   │   ├── def add_waiting_prompt(ctx, session_id, waiting_id, words, ...) # Records a waiting prompt without committing; raises SessionNotFoundError if the session is missing.
│   │   │   │   ├── def delete_waiting_prompts(ctx, session_id, waiting_ids) # Deletes the named waiting prompts of a session without committing.
│   │   │   │   ├── def update_session_title(ctx, session_id, title) # Updates the title of a session record without committing.
│   │   │   │   ├── def set_session_active_job(ctx, session_id, job_id) # Records active_job_id without committing.
│   │   │   │   ├── def clear_session_active_job(ctx, session_id) # Clears active_job_id (and optionally checkpoint_json) on chat_sessions without committing.
│   │   │   │   ├── def set_session_token_ledger(ctx, session_id, token_ledger) # Writes chat_sessions.token_ledger_json without committing.
│   │   │   │   ├── def set_session_last_transaction(ctx, session_id, transaction_id, updated_at) # Updates chat_sessions.last_transaction_id without committing.
│   │   │   │   ├── def set_session_plan_state(ctx, session_id, active_plan) # Updates chat_sessions.active_plan_json (and optional active_plan_path/working_set_json) without committing.
│   │   │   │   ├── def save_session_checkpoint(ctx, session_id, checkpoint, updated_at) # Writes chat_sessions.checkpoint_json, clears active_job_id, and conditionally advances last_handoff_test_ts.
│   │   │   │   ├── def clear_session_checkpoint(ctx, session_id, updated_at) # Clears chat_sessions.checkpoint_json without committing.
│   │   │   │   ├── def mark_messages_compacted(ctx, session_id, compacted_view) # Updates chat_messages.compacted_into_id for all blocks in compacted_view without committing.
│   │   │   │   └── def update_session_fields(ctx, session_id, fields) # Updates a validated subset of columns on chat_sessions without committing.
│   │   │   ├── session_rewind.py   # New: forward-rewind orchestration moved out of session_ledger, with D1 healing.
│   │   │   │   └── def supersede_from_message(ctx, message_id) # Performs an append-only forward rewind by invalidating future messages and restoring session state.
│   │   │   ├── session_turns.py    # Which turn a session runs, the stop that belongs to it, and the prompts that wait for its end.
│   │   │   │   ├── def admission(workspace_id, session_id) # The session's admission lock: whether a prompt starts, waits, is handed back or follows a turn's end is decided under it, one prompt, stop o...
│   │   │   │   ├── def start_turn(workspace_id, session_id, job_id) # Around the recording and the submit of a turn: it is the session's from here, so a stop reaches it before a thread has it.
│   │   │   │   ├── def stop_rewound_turns(ctx, session_id) # After a rewind: a live turn whose prompt it superseded has nothing left to do, so it is stopped.
│   │   │   │   ├── def turn_stopped(workspace_id, job_id) # Whether that turn was stopped (False for a job that is no session's live turn).
│   │   │   │   ├── def turn_is_void(ctx, turn_message_id) # Whether the turn this runs in may record nothing on its session: it was stopped, or its prompt was rewound.
│   │   │   │   ├── def waiting_prompts(ctx, session_id) # The session's waiting prompts, oldest first: each one's words (a command sent alone: its name), and the command it runs under.
│   │   │   │   ├── def turn_state(ctx, session_id) # What the page follows: the job of the session's live turn ("" when none, or only a stopped one), the prompts that wait, and when they go in:...
│   │   │   │   ├── def take_back(ctx, session_id, waiting_id) # Hands waiting prompts back to the person (one, or all of them): they wait no longer, and are returned.
│   │   │   │   ├── def stop_session(ctx, session_id, settle) # Stops the session's live turn, which ends at its next check.
│   │   │   │   ├── def admit(ctx, session_id, words, command, ...) # A prompt arrives: it starts its turn (`start`, whose answer is returned) or waits for the live one.
│   │   │   │   └── def finish_turn(ctx, session_id, job_id) # The turn's worker is done with the session.
│   │   │   ├── session_views.py    # Session read-model hydration and dual-track history compaction extracted from working_set.py so working_set.py remains pure.
│   │   │   │   ├── def hydrate_session_payload(ctx, session_id, s_row, raw_msg_rows) # Hydrates message objects with context, budget status, and working-set metrics from session ledger.
│   │   │   │   ├── def load_session_messages_state(ctx, session_id) # Hydrates the full session payload including messages and state from database records.
│   │   │   │   └── def compact_session_history(ctx, session_id, rows, existing_summary, ...) # Compacts history into a summary and recent micro-receipts, maintaining message tracking coordinates.
│   │   │   ├── step_state.py       # Pure zero-I/O step-state vocabulary, mode-floor enforcement, and deterministic mode/scope settlement.
│   │   │   │   ├── def node_carries_step_mode(node, routine) # Returns True when a routine's LLM node carries the active step's epistemic mode and enforces its tier floor.
│   │   │   │   ├── def resolve_and_check_node_tier(node, routine, epistemic_mode, explicit_tier) # Resolves a node's effective tier role and enforces the active mode's floor when the node carries the step's mode.
│   │   │   │   ├── def clamp_mode_for_routine(epistemic_mode, routine) # Falls back to the routine's default_epistemic_mode when `epistemic_mode` is outside its declared mode_sections/default.
│   │   │   │   ├── def resolve_auto_sub_routine(node, envelope, resolved_key) # Selects a sub-routine for a dispatch node by evaluating epistemic modes and task kinds.
│   │   │   │   ├── def resolve_step_state() # Deterministically resolves epistemic and scope modes from context, pills, routine defaults, and output hints.
│   │   │   │   ├── def apply_piggybacked_step_state(envelope, parsed_payload, routine) # Stores valid epistemic_mode and scope_mode piggybacked on a fast LLM node's JSON output in dedicated envelope fields (ranked below pills, co...
│   │   │   │   ├── def required_modes_for_routine(routine) # Returns the modes declared in frontmatter `mode_sections: [...]` (or `default_epistemic_mode`) that a mode-sectioned routine must cover.
│   │   │   │   ├── def format_invalid_kind_summary(invalid_items) # Formats a single-line person-facing refusal naming the step(s), invalid word(s), and that nothing was staged.
│   │   │   │   ├── def format_invalid_kind_feedback(invalid_items) # Formats a model-facing same-hop refusal note listing invalid TASK_MANAGE kinds and the 18 valid step words.
│   │   │   │   └── def format_invalid_uri_feedback(invalid_items) # Formats a same-hop refusal note listing invalid TASK_MANAGE URIs.
│   │   │   ├── turn_settlement.py  # Atomic turn settlement coordinator composing session_ledger SQL writers and plan_ledger pure reductions in one BEGIN IMMEDIATE transaction.
│   │   │   │   ├── def settle_completed_turn(ctx) # Atomically settles a completed turn (plan updates, session state, compaction markers, assistant message); writes nothing for a void turn (st...
│   │   │   │   ├── def settle_paused_turn(ctx) # Atomically persists a paused turn (Web-Chat handoff or execution budget checkpoint) in one DB transaction; writes nothing for a void turn (s...
│   │   │   │   ├── def settle_ingested_reply(ctx) # Atomically settles external replies by coordinating session ledger writers and plan-ledger gate reductions.
│   │   │   │   ├── def settle_undo(ctx) # Atomically appends the undo receipt message and clears last_transaction_id in one DB transaction.
│   │   │   │   ├── def settle_committed_transaction(ctx, session_id, transaction_id, committed_files) # Atomically records a committed Bridge transaction (last_transaction_id, working-set TTL, and plan stage/advance) in one DB transaction.
│   │   │   │   ├── def settle_plan_task_action(ctx) # Atomically settles plan_task actions (promote_to_file, apply_task_actions, complete_and_advance) with post-commit VFS ticks.
│   │   │   │   ├── def settle_forward_rewind(ctx) # Atomically supersedes from message_id onward, appends a rewind event, and restores pre-turn session state in one DB transaction.
│   │   │   │   ├── def settle_prompt_submission(ctx) # Atomically appends the user message (for new turns) in place of the waiting prompts it takes in, updates auto-title, and binds active_job_id...
│   │   │   │   ├── def reconcile_missed_bridge_commit(ctx, session_id, s_row) # Checks bridge_ledger for an unclaimed committed transaction touching this session's active plan targets and settles it.
│   │   │   │   └── def load_session_state(ctx, session_id) # Reconciles any missed bridge commit for the session, then hydrates full session state via session_ledger.
│   │   │   └── working_set.py      # Pure working-set TTL lifecycle, message micro-receipt synthesis, and point-in-time context hash capture helpers extracted from session_ledge...
│   │   │       ├── def mount_run_pins_on_envelope(envelope, run_pins, active_plan) # Shared working-set helper mounting ctx:// and vfs:// run pins read-only at full lens (unless active step target) across both assembly paths.
│   │   │       ├── def plan_has_open_tasks(plan_obj) # True when `plan_obj` has at least one incomplete task.
│   │   │       ├── def resolve_active_run_pins(base_ws, final_plan) # Returns run pins active for `final_plan`; releases all old run pins when the run ends or its plan source changes (including to or from '').
│   │   │       ├── def reconcile_working_set_ttl(existing_ws) # Single Source of Truth for Session Working-Set Lifecycle (5-turn TTL decay and eviction).
│   │   │       ├── def build_message_receipt(role, content, transaction_id, committed_files) # Synthesizes a deterministic 1-line micro-receipt for a canonical chat_messages row.
│   │   │       ├── def scrubbed_message_receipt(message, scrub) # A chat_messages row's receipt for text that leaves the workspace: its excerpt is taken from the scrubbed message, not from the stored receip...
│   │   │       └── def capture_turn_context_hashes(ctx, uris, limit) # Records the content hash of each file a turn worked with, as it stood when the turn ended.
│   │   ├── attestations.py         # The attestation store (S8): one place for every grant a person makes that stays in force.
│   │   │   ├── class AttestationRefused(PermissionError) # Raised when code running for a model, an MCP client or a routine tries to record an approval.
│   │   │   ├── def control_dir_path() # The daemon's control directory, which holds host.json, this store, pending protected changes and the audit log.
│   │   │   ├── def attestations_path() # <control dir>/attestations.json, beside host.json.
│   │   │   ├── def install_key_dir() # The user's insetu config directory, outside every workspace: where the install key lives.
│   │   │   ├── def install_key_id(create) # A short public fingerprint of this install's key: says which key signed something without revealing the key.
│   │   │   ├── def ensure_install_key() # Creates the install key if missing, as insetu's own upkeep (origin 'system', whoever's call needs it); returns its key id.
│   │   │   ├── def install_mac(body, exclude) # HMAC-SHA256 with this install's key over `purpose` and every field of body except `exclude` (the field the MAC goes in).
│   │   │   ├── def digest_of()     # Stable digest of the exact thing a person approved (a command, a launch configuration).
│   │   │   ├── def describe_actor() # Who is acting, as far as insetu can tell: the call's origin and, for HTTP, the client.
│   │   │   ├── def attest(kind, subject, digest, detail, ...) # Records a person's approval of subject as it is now (digest), replacing any earlier grant; refused unless origin is in HUMAN_ORIGINS.
│   │   │   ├── def get_attestation(kind, subject) # The active grant for subject, or None (expired grants and grants from an earlier run count as absent).
│   │   │   ├── def is_attested(kind, subject, digest) # True when an active grant exists for subject and, if a digest is given, it covers exactly that digest.
│   │   │   ├── def list_attestations(kind) # Active grants, optionally of one kind.
│   │   │   ├── def revoke(kind, subject) # Removes the grant for subject.
│   │   │   └── def prune()         # Drops expired grants and grants from earlier runs.
│   │   ├── bridge/                 # Yomama Sync Bridge and AST validation engine.
│   │   │   ├── __init__.py         # Module initialization.
│   │   │   ├── bridge.js           # [Sync Bridge Payload UI]
│   │   │   │   └── class InSetuExtBridge # Orchestrates multi-surface bridge sync, manual triage, and auto-healing of patch commitments.
│   │   │   ├── bridge_apply.py     # The bridge's apply stage: a file group's blocks applied in memory on the transaction's working tree.
│   │   │   │   ├── def apply_group(tx, group) # Applies a group's patches to the transaction's working tree in memory, handling directives and syntax gating.
│   │   │   │   ├── def report_unreached(tx) # The stages stopped at a file this caller may not read: the blocks with no answer yet get theirs.
│   │   │   │   ├── def report_left_out(tx, raw_target_file, blocks) # Blocks for a file the request's `active_files` doesn't name: each one fails, so nothing is written and the answer says why.
│   │   │   │   └── def close_batch(tx) # A batch that moves content between files gets its syntax gate once, over every file it touched.
│   │   │   ├── bridge_ast.py       # Yomama v4 AST symbol relocation, token-aware renaming, and commit message synthesis.
│   │   │   │   ├── class AlreadyThere(Exception) # A RELOCATE whose target already has what it would bring.
│   │   │   │   ├── def apply_ast_relocate_in_memory(source_content, target_content, source_uri, target_uri, ...) # Moves a symbol, for code also a comma-separated list of them, whole or not at all.
│   │   │   │   ├── def apply_ast_rename_to_content(filepath, content, target_symbol, new_symbol) # Token-aware symbol renamer for a single file buffer.
│   │   │   │   ├── def resolve_scope_files(workspace_id, scope_prefix, allowed_repos) # Resolves a URI prefix or glob pattern (e.g.
│   │   │   │   └── def generate_commit_message_from_ledger(ctx, repo, transaction_id, limit) # Synthesizes a Conventional Commit message and Transaction-ID trailers directly from recent bridge_ledger intent comments (<<<<<<< COMMENT).
│   │   │   ├── bridge_cache.py     # The apply stage's two content-addressed caches (tier 1 FileEvalSig, tier 2 PatchEvalSig), with counters.
│   │   │   │   ├── def reset_bridge_cache_stats() # Resets the counters for both the tier 1 and tier 2 content-addressed caches.
│   │   │   │   ├── def bridge_cache_stats() # Per tier: lookups, hits, stale, stores, and the seconds spent serving hits and evaluating what missed.
│   │   │   │   ├── def clear_bridge_eval_cache() # Clears the in-memory content-addressed FileEvalSig and PatchEvalSig caches.
│   │   │   │   ├── def compute_file_eval_signature(workspace_id, target_file, disk_hash, blocks, ...) # Tier 1 Per-File Bundle Signature (FileEvalSig).
│   │   │   │   ├── def compute_patch_eval_signature(resolved_path, input_buffer_hash, orig_disk_hash, block, ...) # Tier 2 Intra-File Sequential Chunk Signature (PatchEvalSig).
│   │   │   │   ├── def file_signature(tx, group) # The group's FileEvalSig, or None when it may not be cached (the batch or the group moves content between files, or the run leaves no record:...
│   │   │   │   ├── def replay_file_result(tx, group, file_eval_sig) # Replays a tier-1 hit into the transaction (its patches, deferred failures and final buffer); True on a hit.
│   │   │   │   ├── def store_file_result(tx, group, file_eval_sig, patch_start, ...) # Stores a group's evaluated result under its FileEvalSig; `started` is when its evaluation began.
│   │   │   │   ├── def cached_chunk(patch_eval_sig) # A tier-2 hit (a block that applied before on this buffer), or None.
│   │   │   │   └── def store_chunk(patch_eval_sig, new_content, apply_stat, flags, ...) # Stores a patch result in the tier 2 cache and records the operation time.
│   │   │   ├── bridge_check.py     # The bridge's check stage: its write rules on the files the resolve stage settled (read-only mounts, banned targets, pinned repositories, overwrite, protected notice, the session rule).
│   │   │   │   ├── def is_protected(tx, uri) # Checks if a file requires human confirmation before modifications, based on workspace rules and stored secrets.
│   │   │   │   ├── def identity_refusal(tx, identity_uri, allow_protected) # The banned-target rule on a resolved file, judged by what a link names.
│   │   │   │   ├── def identity_checks(tx, identity_uri, ident, allow_protected) # (message, flag) when a resolved file may not be written by this batch, else None: the banned-target rule on its identity, then the pinned-re...
│   │   │   │   ├── def header_refusal(tx, group) # Determines if a patch header is refused based on workspace, folder, identity, or text rules.
│   │   │   │   ├── def not_text(tx, uri, ident) # (message, flag) for a file that is on disk but can't be read as text, else None.
│   │   │   │   ├── def refuse_header(tx, target_file, refusal) # Reports a failed patch status to the transaction for a given file and refusal reason.
│   │   │   │   ├── def genesis_overwrite_gate(tx, cell_id, target_file, patch_tel, ...) # A new file's block that lands on an existing file waits for a person (OVERWRITE_EXISTING); True when it waits.
│   │   │   │   ├── def record_authorship(tx, patch) # Authorship (round 4), per block: who wrote its content (the batch's author, or the machine for a block the healer rewrote beyond a match fix...
│   │   │   │   ├── def close_checks(tx) # Validates patch order, records authorship, flags protected file changes, and enforces batch validity.
│   │   │   │   ├── def session_rule(tx) # Enforces session-wide read-only file constraints on a transaction before ledger commitment.
│   │   │   │   ├── def marker_rule(tx) # Refuses a patch that would write the scrub's marker over the key it stands for, in a dry run and live.
│   │   │   │   ├── def only_waiting(tx, waiting) # A protected change that wasn't handed to the handler, or that it didn't take, waits for no one: a patch with no file in `waiting` loses the...
│   │   │   │   ├── def refused_delete(tx, uri) # Why a protected file's delete would be refused, asked before a person is asked to confirm it, else None.
│   │   │   │   └── def ask_protected(tx) # Refuses an entire patch batch if it contains protected file changes that require confirmation.
│   │   │   ├── bridge_commit.py    # The bridge's commit stage: the working tree compiled to plain operations, written through akasa's one door as one batch, then the ledger.
│   │   │   │   ├── def recheck_disk(tx) # Fails the transaction if any changed file's disk baseline has drifted since evaluation began.
│   │   │   │   ├── def settle(tx)  # Writes and records every changed file, or marks a dry run evaluated; then sets the final status.
│   │   │   │   ├── class WritesNotConfirmed(Exception) # akasa didn't confirm the plain writes within LANDING_TIMEOUT_SECONDS: each may have landed, may still land, or may fail; nothing says which...
│   │   │   │   └── def write_batch(tx, ops) # Writes plain operations, then handles protected changes by triggering confirmation workflows or recording failures.
│   │   │   ├── bridge_directives.py # The apply stage's directive effects in memory: RELOCATE, RENAME, MOVE, ARCHIVE (a move), DELETE, JSON_PATCH.
│   │   │   │   └── def apply_directive(tx, group, block, b_idx, ...) # Applies one directive block on resolved identities and reports its telemetry.
│   │   │   ├── bridge_fuzzy.py     # Fuzzy matching and fallback regex algorithms.
│   │   │   │   ├── def heal_chevron_meltdown(text) # Trims conversational garbage or broken markdown fences trailing the final REPLACE block.
│   │   │   │   ├── def heal_latex_vert(text) # Replaces Gemini LaTeX math-mode pipe escapes (\vert{}) back into '|' strictly when bounded by $ ...
│   │   │   │   ├── def heal_citation_artifacts(text) # Strips leaked LLM citation markers (,, [cite_start], [cite_end]).
│   │   │   │   ├── def heal_llm_block_artifacts(text, reference_content) # Unified chatbot artifact healing pipeline for SEARCH and REPLACE blocks.
│   │   │   │   ├── def expand_macros(text, reference_content) # Expands Yomama transport escape macros and legacy template shorthands.
│   │   │   │   ├── def is_effectively_identical(lines_a, lines_b) # Externalized comparison logic.
│   │   │   │   ├── def find_all_block_anchors(file_lines, block_lines, allow_boundary_partial) # Two-Tier Contiguous Block Anchor Scanner: - Tier 0 (Strict Full-Line Scan): Requires every non-empty line in block_lines to match file_lines...
│   │   │   │   ├── def find_block_anchor(file_lines, block_lines, allow_boundary_partial) # Abstracted 100% contiguous block search engine.
│   │   │   │   ├── def normalize_patch_payload(text, reference_content) # Single Source of Truth normalizer for Yomama SEARCH, REPLACE, TEXTEDIT, and JSON_PATCH payloads.
│   │   │   │   ├── def apply_block_in_memory(content, block, silent, allow_algorithmic_heal) # Applies a SEARCH/REPLACE block in memory using anchor matching and automated artifact repair.
│   │   │   │   ├── def rebase_overlapping_block_in_memory(original_content, current_content, block, silent) # Rebases a patch block that fails to anchor due to previous changes in the same batch.
│   │   │   │   ├── def word_changes(old, new) # Difflib's opcodes between two lists of spaced words: whole lines are matched first, then the words between them.
│   │   │   │   └── def apply_json_patch_in_memory(filepath, content, block, silent) # Applies a <<<<<<< JSON_PATCH block (either a dotted/selector key-path dict or RFC 6902 array) to .json, .yaml/.yml, or .md (YAML frontmatter...
│   │   │   ├── bridge_held.py      # A machine's patch to a file that holds a stored secret waits for a person.
│   │   │   │   ├── def hold(tx, group) # Takes a group for such a file out of the batch; False when the batch applies it as usual.
│   │   │   │   ├── def held_operations(tx) # Formats held patches as operations to be integrated into pending change lists.
│   │   │   │   ├── def given_to(handler, **kwargs) # The pending changes' answer.
│   │   │   │   ├── def hand_over(tx) # Submits held patches to the protected change handler after successful batch processing.
│   │   │   │   ├── def unread(ctx, text) # `text`, or "" when it holds a stored secret and a machine is asking: what a repair may be tried against.
│   │   │   │   ├── class Unrecorded # A context for a run that leaves nothing behind: a machine can read the error log, and how much the caches hold.
│   │   │   │   └── def reading(ctx, telemetry, before, after) # What the person is shown of a waiting patch: the file's new text, why it can't be written ("" when it can), and what becomes of the stored s...
│   │   │   ├── bridge_history.js   # Yomama Sync Bridge ledger receipt history projection (InSetuExtBridgeHistory).
│   │   │   │   └── class InSetuExtBridgeHistory # Ledger receipt history viewer and transaction revert UI component.
│   │   │   ├── bridge_parse.py     # The bridge's parse stage and its edge: patch text in, blocks grouped by file; the request's paths made canonical URIs.
│   │   │   │   └── def parse_transaction(tx) # Fills in the parsed blocks, header spellings, active files and groups.
│   │   │   ├── bridge_projections.js # Yomama Sync Bridge auxiliary projections: Diff Viewer and Chunk Editor.
│   │   │   │   ├── class InSetuBridgeDiffProjection # Side-by-side anchor and syntax diff inspection projection.
│   │   │   │   └── class InSetuBridgeEditProjection # Interactive single-chunk patch editor projection.
│   │   │   ├── bridge_resolve.py   # The bridge's resolve stage: every header, directive end and block to akasa's file identity, once; the seven block resolvers.
│   │   │   │   ├── def identify(tx, uri) # (identity, '') for a canonical URI, or (None, why it has none); akasa is asked once per URI per transaction.
│   │   │   │   ├── def identity_uri(tx, uri) # The canonical URI of a URI's identity, or the URI itself when it has none (it will be refused).
│   │   │   │   ├── def moved_away(tx, uri) # [the path, ..., where its file is now] when a move earlier in the batch took the file at `uri` away, else [].
│   │   │   │   ├── def moved_away_match(tx, block, uri) # The guard on offering the moved path for a reused name: the chain when this batch moved a file away from `uri` and the block's SEARCH matche...
│   │   │   │   ├── def moved_path_offer(chain, what, reused) # The telemetry of a moved path offered for approval: a person rewrites the path in place ("Use This File"), an agent resends the block naming...
│   │   │   │   ├── class FileGroup # One group of blocks and the file its header names, as the resolve stage settled it: `header` as the edge wrote it (canonical), `target_file`...
│   │   │   │   ├── def resolve_group(tx, raw_target_file, blocks) # The group's file as its identity's URI, after the active-files filter (by identity).
│   │   │   │   ├── def end_spelling_refusal(group, block) # Why a directive's ends aren't written as canonical URIs, "" when they are; an end the directive took from its FILE header is judged by the h...
│   │   │   │   ├── def resolve_target(tx, uri, allow_protected) # A path the batch would write, as (identity URI, (message, flag) refusal or None): it must have an identity and pass the one check every reso...
│   │   │   │   ├── def resolve_end(tx, uri, allow_protected) # `resolve_target` for an end of a move, which is also refused when a file that isn't text is there.
│   │   │   │   ├── class BlockResolution # What the resolvers know about one block, and what they decided: `resolved_path` and `resolution_type`, or a telemetry status (failed, needs_...
│   │   │   │   ├── def resolve_noop(r) # Stops resolution if the SEARCH and REPLACE blocks are perfectly identical.
│   │   │   │   ├── def resolve_unknown_repository(r) # A header with no identity is refused, never offered as a candidate: nothing is filled in for a write.
│   │   │   │   ├── def resolve_confirmed(r) # Resolves a file identity from confirmed user selections or transaction history.
│   │   │   │   ├── def resolve_genesis(r) # Resolves new file targets, pinning extensions to their specific volume or guessing repository targets.
│   │   │   │   ├── def resolve_direct_path(r) # Settles the resolution immediately if the target file path is already resolved.
│   │   │   │   ├── def resolve_moved_away(r) # A header path that isn't there because a move earlier in the batch took its file away: the moved path is offered.
│   │   │   │   ├── def resolve_fuzzy_path(r) # Guesses missing file paths using block matching and offers candidates for selection by the user.
│   │   │   │   ├── def resolve_deep_search(r) # Performs a workspace-wide search for plausible file candidates when an exact match cannot be resolved.
│   │   │   │   └── def resolve_block(r) # Flags an inexact header for a person, else runs BLOCK_RESOLVERS in order until one handles the block.
│   │   │   ├── bridge_sandwich.py  # Extract Tier 2 deterministic sandwich-weighted anchor healer and 3-way overlap rebaser into bridge_sandwich.py per gemini_offline_bridge_fol...
│   │   │   │   ├── def find_sandwich_fuzzy_anchor(file_lines, block_lines) # Tier 2 deterministic sandwich-weighted anchor healer that matches verbatim start/end lines and fuzzy-matches content in between.
│   │   │   │   ├── def rebase_overlapping_block(original_content, current_content, block) # Tier 2 Deterministic Overlap Rebaser: 1.
│   │   │   │   ├── def heal_keeps_sandwich(original, healed, filepath) # Authorship §3 (round 4): a heal is a match fix, and stays the content's author's, only when it is one exact block in the file the block name...
│   │   │   │   ├── def middle_likeness(old, new) # How alike two middles are (the owner's design, 12-22): each line trimmed of whitespace at both ends; the characters alike from the front and...
│   │   │   │   ├── def machine_written(original, healed, filepath) # The ids of the healed blocks the healer wrote (empty when the heal keeps the sandwich).
│   │   │   │   ├── def deletes_or_replaces(telemetry) # Whether the patch waits for a person because it deletes a file or puts a new one over it.
│   │   │   │   └── def hold_machine_heals(sync_data, machine_cells, persons_live_call) # The step-down rule (the owner, 12-22): a person's live call whose heal wrote blocks beyond a match fix was evaluated, not written, whole.
│   │   │   ├── bridge_store.js     # Yomama Sync Bridge state store (BridgeStore) and declarative gate/flag UI metadata maps.
│   │   │   │   ├── function blankExampleRegions(text) # Blanks the patch protocol's own examples (between its example markers), keeping line numbers, so a pasted context pack that carries the prot...
│   │   │   │   ├── function ownFileLine(lines) # The line where a cell's directive names its own file, as [its index, the match], or null when it leaves that to the block's FILE header.
│   │   │   │   ├── function asUri(path) # A path as a URI.
│   │   │   │   ├── function blockFile(content, header) # The file a block changes: the one its directive names, else its FILE header's.
│   │   │   │   ├── function namesItsFile(content) # Whether a block names its file itself, whatever its FILE header says.
│   │   │   │   ├── function cellText(cell) # A cell as it is sent.
│   │   │   │   ├── function pointedAt(cell, file) # The cell with its block pointed at another file, where the patch wrote it: the directive's own line, else the FILE header.
│   │   │   │   ├── function needsNewText(patch) # Whether new patch text can help a failed patch: the bridge says so where the failure is made, and every repair button goes by it.
│   │   │   │   └── function touchedFiles(telemetry) # Returns the list of files modified by a transaction or the list of files named in its patches if no modifications occurred.
│   │   │   ├── bridge_syntax.py    # Whole-buffer syntax validation and the per-file blame-and-rollback syntax gate.
│   │   │   │   ├── def validate_buffer_syntax(ctx, resolved_path, new_content) # Validates full-buffer syntax for .json, .py, and .js/.ts/.mjs files.
│   │   │   │   └── def isolate_syntax_errors(tx, target_uris) # Validates file buffers and rolls back chunks that cause syntax errors while preserving valid sibling edits.
│   │   │   ├── bridge_telemetry.py # Turn-partitioned session & routine telemetry compiler (`00_session_overview.txt` + `turn_<NNN>_dossier.txt`), `.zip` diagnostic bundle build...
│   │   │   │   ├── def select_session_bridge_heals(ctx, session_id) # Reads bridge_heal_audit rows scoped strictly to `session_id` when given, or workspace-wide when None.
│   │   │   │   ├── def find_unsettled_bridge_commit(ctx) # Queries bridge_ledger for the newest transaction since since_ts touching tracked_files.
│   │   │   │   ├── def log_bridge_heal_audit(ctx) # Records a structured Yomama Patch Auto-Heal attempt in `bridge_heal_audit`.
│   │   │   │   ├── def build_session_telemetry_files_map(ctx, session_id, limit, since_ts) # Projects telemetry through the msg:// Lens Contract into a map of files for session diagnostic bundles.
│   │   │   │   ├── def build_session_telemetry_zip_bytes(ctx, session_id, limit) # Packages `00_session_overview.txt` and all `turn_<NNN>_dossier.txt` files into an in-memory `.zip` archive.
│   │   │   │   ├── def build_session_telemetry_zip_payload(ctx, data) # Builds the JSON-serializable base64 .zip response payload for bridge/telemetry_zip.
│   │   │   │   └── def compile_ai_telemetry_context(ctx, limit, session_id, turn_msg_id, ...) # Compiles session telemetry and bridge heal case studies into a manifest for the context compiler.
│   │   │   ├── bridge_textedit.py  # Finds and applies TEXTEDIT blocks by their words.
│   │   │   │   └── def apply_textedit_in_memory(content, block, silent) # Applies a <<<<<<< TEXTEDIT block ({{-delete}} / {{+insert}}), given as the text before and after it (`search`, `replace`).
│   │   │   ├── bridge_transaction.py # The one transaction object the stages pass along (request, groups, identities, timelines, results, surface, author).
│   │   │   │   ├── def status_bucket(status) # Maps a status string to its corresponding bucket name, defaulting to "failed".
│   │   │   │   ├── class FileTimeline # Single Source of Truth for one file's state progression B_0 -> B_1 -> ... across a Bridge transaction.
│   │   │   │   ├── class BridgeWorkingTree # Speculative VFS overlay for a single Bridge transaction that manages file timelines and move redirection.
│   │   │   │   ├── class BridgeTransaction # Tracks the state, telemetry, and lifecycle of a patch batch through its bridge transaction stages.
│   │   │   │   ├── def compile_operations(tx) # The working tree as akasa's plain operations: save, delete, move, or a save that removes the old name.
│   │   │   │   └── def op_files(op) # The files an operation changes: its file, a move's destination, a save's old name.
│   │   │   ├── bridge_vfs.py       # The bridge's entry point: parse -> resolve -> check -> apply -> commit over one transaction object.
│   │   │   │   ├── def process_sync_transaction(vfs, workspace_id, data, sister_repos, ...) # Orchestrates the five stages of a bridge transaction: parsing, resolving, checking, applying, and committing.
│   │   │   │   ├── def read_waiting_patch(record) # What a patch that waits for a person does to its file now, as (new text, why it does nothing, what becomes of the stored secret).
│   │   │   │   └── def execute_bridge_sync(workspace_id, data, ctx) # Executes a full Yomama Bridge dry-run or live commit transaction.
│   │   │   ├── bridge_window.py    # Stripped-line SequenceMatcher and declaration/symbol window locator for failed Yomama Bridge anchors.
│   │   │   │   ├── def has_distinctive_anchor_line(content, search_str) # Fast pre-check before running multi-tier apply_block_in_memory on fuzzy candidate files: Returns True if `search_str` is empty (genesis) or...
│   │   │   │   ├── def locate_closest_window(file_lines, search_lines, replace_lines, symbol_hint) # Single Source of Truth window locator for failed SEARCH blocks: 1.
│   │   │   │   └── def extract_windowed_buffer_context(filepath, buffer_text, failed_blocks, window_radius, ...) # Extracts high-signal windowed slices from `buffer_text` for the AI patch healer: - Always includes the top module header (`Lines 1..40`) on...
│   │   │   ├── confirmations.py    # The bridge's authority checks: only a person confirms a candidate file, and the session rule before the ledger records anything.
│   │   │   │   ├── def machine_confirmation_refusal(data) # The refusal when a call that a person didn't start (origin 'ui' or 'cli') supplies a confirmation, else "".
│   │   │   │   └── def refuse_session_writes(telemetry, workspace_id, written, dry_run) # The reason when the session rule refuses a file the transaction would write, else "".
│   │   │   ├── engine_bridge.py    # [Yomama Sync Bridge Transaction Logic]
│   │   │   │   ├── class BridgeLedgerRecord(TypedDict) # Typed schema for a single bridge_ledger database row.
│   │   │   │   ├── class BridgeHistoryResponse(TypedDict) # Response schema returning paginated bridge transaction receipts.
│   │   │   │   ├── def bridge_history(ctx) # Phase C: Returns the ephemeral ledger history for the UI.
│   │   │   │   ├── class BridgeRevertPayload(TypedDict) # Request schema naming the transaction_id and target_state for rollback.
│   │   │   │   ├── def bridge_revert(ctx) # Performs atomic forward-replay reversion of ledger patches, enforcing session write constraints.
│   │   │   │   ├── class PatchResolution(TypedDict) # Per-cell or per-file user resolution override schema (selected_uri, approved_gate).
│   │   │   │   ├── class BridgeSyncPayload(TypedDict) # Request schema for dry-run or live bridge.sync patch transactions.
│   │   │   │   ├── def bridge_sync(ctx) # Dispatches a Yomama sync task to the job queue for processing bridge transactions.
│   │   │   │   ├── class BridgeScrubPromptPayload(TypedDict) # Defines the schema for a payload containing text to be scrubbed of secrets.
│   │   │   │   ├── def api_bridge_scrub_prompt(ctx) # Returns text with stored secrets removed, using the internal scrubbing engine.
│   │   │   │   ├── class BridgeAstRelocatePayload(TypedDict) # Request schema for AST symbol relocation between source and target files.
│   │   │   │   ├── def bridge_ast_relocate(ctx) # Dispatches an in-memory or live AST symbol relocation transaction.
│   │   │   │   ├── class BridgeAstRenamePayload(TypedDict) # Request schema for token-aware symbol renaming across a URI scope.
│   │   │   │   ├── def bridge_ast_rename(ctx) # Dispatches a token-aware symbol rename transaction across matching files.
│   │   │   │   ├── class BridgeCommitMessageQuery(TypedDict) # Query schema for synthesizing a Conventional Commit message from bridge_ledger.
│   │   │   │   ├── def bridge_commit_message(ctx) # Synthesizes a Conventional Commit message from recent bridge_ledger intent comments.
│   │   │   │   ├── class BridgeTurnDiffPayload(TypedDict) # Request schema for collecting unified/interleaved diffs across one or more transaction IDs.
│   │   │   │   ├── def bridge_turn_diff(ctx) # Generates interleaved AST diffs and summaries for specified bridge transaction IDs.
│   │   │   │   ├── class BridgeCompileTelemetryPayload(TypedDict) # Request schema for compiling recent LLM call telemetry and Bridge auto-heal case studies.
│   │   │   │   ├── def api_bridge_compile_telemetry(ctx) # Route handler compiling recent LLM telemetry and Yomama Patch Auto-Heal case studies into ctx://contexts/ai_telemetry_context.txt.
│   │   │   │   └── def api_bridge_telemetry_zip(ctx) # Builds a .zip archive containing 00_session_overview.txt and individual turn dossiers for a session.
│   │   │   ├── parser.py           # Create dedicated Yomama Bridge lexer and lookahead parser module (extracted from utils_core.py) with deterministic block content hashing for...
│   │   │   │   ├── def get_base_step_and_diffs(lines) # Analyzes a block of code to find its true structural base indentation unit (LCD > 1).
│   │   │   │   ├── def compute_block_signature(block, resolution) # Computes a deterministic SHA-256 content signature for a parsed Yomama block and its user resolution.
│   │   │   │   ├── def blank_example_regions(text) # Blanks the patch protocol's own examples (between its example markers), keeping line numbers, so a pasted context pack that carries the prot...
│   │   │   │   ├── def folder_form_reason(uri) # The refusal for a URI written in folder form (a trailing '/'), with a suggested fix; "" when it has none.
│   │   │   │   ├── def inexact_file_uri_reason(uri) # The read-only gate's rule for a patch's file URI: "" when it is written exactly as its canonical file URI, else the refusal with a suggested...
│   │   │   │   ├── def group_folder_form_reason(header, blocks) # folder_form_reason for a patch group as the bridge writes it: the FILE header (a RENAME's SCOPE is a folder on purpose and is skipped) and e...
│   │   │   │   ├── def directive_raw_ends(block) # The FROM/TO/FILE ends of a RELOCATE, MOVE, ARCHIVE or DELETE block as the patch wrote them.
│   │   │   │   ├── def scope_matcher(scope_prefix) # The test bridge_ast.resolve_scope_files applies to each workspace file for a RENAME SCOPE, so the read-only gate checks the files the bridge...
│   │   │   │   ├── def lost_search_lines(marks) # The `=======` lines, among a text's cleaned lines, that a REPLACE line closes before any other block opens.
│   │   │   │   ├── def parse_blocks(text, header_spellings) # Compiler-grade parser that extracts Yomama Bridge directives and code blocks while healing common formatting issues.
│   │   │   │   ├── def flatten_parsed_blocks(parsed_structure) # Returns a flat list of (raw_target_file, block_index_in_file, block_dict) sorted strictly by the canonical 0..n creation order ('order') in...
│   │   │   │   ├── def serialize_block_chunk(block, filepath, include_file_header, include_id) # Single Source of Truth serializer for a single Yomama block dict.
│   │   │   │   └── def serialize_blocks_to_yomama(file_to_blocks) # Serializes a mapping of filepath -> block dicts into canonical Yomama patch text.
│   │   │   ├── pasted_text.py      # The clean-up of chat text, moved from parser.py as it was, and one new function: it cuts given blocks out of a text, with the fence that hel...
│   │   │   │   ├── def find_blocks(text) # Parses and returns a list of all complete Yomama Bridge directive and code blocks found in the provided text.
│   │   │   │   ├── def mark_blocks(text, blocks, cut) # `text` with a CUT_MARK in place of each `cut` one of its `blocks`.
│   │   │   │   ├── def close_cuts(text) # Takes the marks out of `text`, each with the code fence that held nothing else.
│   │   │   │   └── def strip_yomama_blocks_keep_prose(raw_text) # The prose around a reply's patch and probe blocks, with the code samples in it as written.
│   │   │   └── prompts/            # Management of global prompt templates and macro inclusions.
│   │   │       ├── patch_healer.md # Built-in module prompt template for the Fast-Tier Yomama Bridge n-1 Patch & Syntax Auto-Healer (projected at ctx://prompts/.templates/bridge...
│   │   │       └── yomama_patch_protocol.md # Built-in prompt template defining the Yomama Bridge SEARCH/REPLACE patch syntax.
│   │   ├── cartographer/           # Autonomous topology mapping and CODE_INDEX generation.
│   │   │   ├── __init__.py         # Module initialization.
│   │   │   ├── cartographer.py     # [VFS Topology Mapper]
│   │   │   │   ├── def extract_existing_comments(index_path, repo_path, vfs_content) # Pass 1: Extracts path-scoped and basename comments from VFS content, falling back to Git history only if empty.
│   │   │   │   ├── def render_ascii_tree(node, comment_map, managed_dirs, prefix, ...) # Pass 2: Builds the new tree and injects the 3-tier waterfall comments and shallow AST symbol children.
│   │   │   │   ├── class CartographerExtractPayload(TypedDict) # Request schema for AST symbol source slice extraction.
│   │   │   │   ├── def api_cartographer_extract(ctx) # Extracts the exact source AST for a target class, method, or function within a specified file.
│   │   │   │   ├── class CartographerVerifySymbolsPayload(TypedDict) # Request schema for marking symbol body hashes as verified.
│   │   │   │   ├── def api_cartographer_verify_symbols(ctx) # Verifies symbol AST hashes and updates the ledger status for symbols or entire repositories.
│   │   │   │   ├── class CartographerClaimIndexPayload(TypedDict) # Request schema naming the repository whose CODE_INDEX.md claim should transfer to this workspace.
│   │   │   │   ├── def api_cartographer_claim_index(ctx) # Claims CODE_INDEX.md write authority for a workspace and maps the repository.
│   │   │   │   ├── class CartographerEnrichPayload(TypedDict) # Request schema for fast-tier LLM symbol comment enrichment.
│   │   │   │   ├── def api_cartographer_enrich(ctx) # Batches undocumented or stale symbol snippets into a fast-tier LLM call and updates CODE_INDEX.md.
│   │   │   │   ├── def clear_index_markers(ctx, how, target_repos, automatic) # Clears what it can of the stale and missing marks: the deterministic pass, then (how='llm') the LLM pass.
│   │   │   │   ├── def api_cartographer_clear_markers(ctx) # Triggers a background job to clear stale and missing index marks using deterministic or LLM methods.
│   │   │   │   ├── class CartographerMarkersPayload(TypedDict) # Payload for requesting marker status, optionally filtered by a specific repository.
│   │   │   │   ├── def api_cartographer_markers(ctx) # Lists stale or undescribed symbols and pending index rebuilds per repository.
│   │   │   │   └── def map_repositories(workspace_id, silent, target_repos, extra_comments, ...) # Maps repository file trees and AST symbols into CODE_INDEX.md, managing index claims and stale entries.
│   │   │   ├── cartographer_enrich.py # Fast-tier LLM symbol enrichment and [stale?] description review for Cartographer.
│   │   │   │   ├── def build_enrich_symbol_context(rel_p, f_content, sym, file_desc) # Builds a high-signal source excerpt for Cartographer symbol enrichment and [stale?] review: - Prepends the enclosing file's 1-sentence descr...
│   │   │   │   ├── def parse_enrich_reply_map(llm_res) # Extracts and parses the JSON key->description map from an llm.complete response.
│   │   │   │   └── def execute_cartographer_enrich(ctx, repo_configs, extract_existing_comments_fn, map_repositories_fn, ...) # Describes new symbols and reviews stale ledger entries across batched fast-tier enrichment calls.
│   │   │   ├── cartographer_markers.py # New: the index's review state (stale, missing) and clearing it, by when (on change, daily, manual) and how (deterministic, or LLM after it).
│   │   │   │   ├── def clearing_settings(ctx) # The workspace's (when, how), each falling back to its default when unset or unknown.
│   │   │   │   ├── def get_last_clearing_run(ctx) # Retrieves the timestamp of the last executed clearing run from the cartographer state database.
│   │   │   │   ├── def set_last_clearing_run(ctx, ts) # Persists the timestamp of a completed clearing run into the cartographer state database.
│   │   │   │   ├── def daily_clearing_due(ctx, now) # A day has passed since the last daily run finished (the run stamps itself only after it ran).
│   │   │   │   ├── def rows_for_moved_symbols(ledger_map, repo_dir, symbol_map) # {new symbol_key: old ledger row} for symbols that moved to another file of the repository unchanged.
│   │   │   │   ├── def split_legacy_stale_tag(raw_comment) # (description without a leading '[stale?] ', whether the tag was there).
│   │   │   │   ├── def reconcile_symbol(prev, description, had_legacy_tag, body_hash, ...) # (status, verified_hash, verified_doc) for one symbol after a map.
│   │   │   │   ├── def stale_review_keys(ctx, repo_dir) # {'<rel path>/<signature>': symbol_key} for every stale symbol of a repository.
│   │   │   │   ├── def deterministic_clearing(ctx, repo_dir) # Descriptions to write for stale symbols whose docstring changed together with their code.
│   │   │   │   ├── def run_clearing(ctx, how, repo_configs, map_repositories_fn, ...) # The deterministic pass over every repository, then (how='llm') the LLM pass on what is left.
│   │   │   │   ├── def llm_tried_keys(ctx, repo_dir) # '<rel path>/<signature>' of every symbol the LLM was already sent at its current code.
│   │   │   │   ├── def mark_llm_tried(ctx, symbol_keys) # Updates the symbol ledger to mark specific symbol keys as having been processed by the LLM.
│   │   │   │   ├── def is_synthetic_tautology(text) # Text the index parser drops on read-back ('Function f.'), so writing it would never settle the symbol.
│   │   │   │   ├── def undescribed_index_entries(index_text) # Tree entries of an index with no description (no '#'), as their bare names.
│   │   │   │   └── def marker_status(ctx, resolve_index_uri_fn, repo_configs, limit) # Per repository: how many symbols are stale or undescribed and how many index entries have no description, with the stale symbols listed (up...
│   │   │   └── index_claim.py      # Decides which workspace writes a clone's CODE_INDEX.md when several workspaces or insetu instances mount that clone with different index rul...
│   │   │       ├── def index_rules_fingerprint(repo_cfg, workspace_cfg, include_symbols) # Hashes the configuration that shapes a CODE_INDEX.md render, so two workspaces can tell whether their renders agree.
│   │   │       ├── def may_write_index(repo_path, workspace_id, rules, take_over) # Returns (allowed, holder): whether this workspace may write the clone's CODE_INDEX.md, and which workspace holds the claim.
│   │   │       └── def warn_index_owned_elsewhere(repo_dir, workspace_id, holder) # Says once per process that this workspace is leaving a repository's CODE_INDEX.md to the workspace that holds it.
│   │   ├── config/                 # Repository and bucket topology configuration UI.
│   │   │   └── config.js           # UI for managing repository topologies and tracked buckets.
│   │   │       └── class InSetuExtConfig # UI component for managing repository topology, bucket configuration, and dry-run synchronization.
│   │   ├── directives.py           # directives.py is read by topology, the system routes and the agent, so it lives in core/ beside attestations.py
│   │   │   ├── def resolve_directive_tier_uri(tier, repo) # Maps a directive tier identifier ('user', 'workspace', 'repo_shared', 'repo_local') to its canonical VFS/CTX URI.
│   │   │   ├── def ensure_local_settings_gitignored(ctx, repo) # Ensures `settings.local/` is listed in `vfs://<repo>/.insetu-data/.gitignore` when local repo settings are written.
│   │   │   └── def get_directives(ctx, repo) # Assembles the active agent directives across the four tiers for `repo` (defaulting to the first mounted repo).
│   │   ├── editor/                 # Global CodeMirror editor settings.
│   │   │   └── engine_editor.py    # Editor preferences, language manifest discovery, and local language pack resolution.
│   │   │       ├── def get_preference(ctx) # Retrieves per-file or global editor preferences from SQLite.
│   │   │       ├── def set_preference(ctx) # Persists per-file or global editor preferences in SQLite.
│   │   │       ├── class VendorizePayload(TypedDict) # Request schema naming the CodeMirror language mode to resolve.
│   │   │       ├── class VendorizeResponse(TypedDict) # Response schema describing a resolved local CodeMirror language pack.
│   │   │       ├── def get_editor_languages(ctx) # Returns the merged language manifest; bundled language IDs always take precedence over local entries.
│   │   │       ├── def serve_vendor_asset(ctx, filename) # Serves user-placed local CodeMirror language packs from .insetu/vendor/codemirror/.
│   │   │       └── def vendorize_language(ctx) # Resolves a language pack descriptor locally: bundled manifest entries first, then local packs.
│   │   ├── fs/                     # Virtual File System REST gateway and editing modals.
│   │   │   ├── engine_fs.py        # VFS file operations, upload, and OCC conflict REST gateway.
│   │   │   │   ├── class FileTargetPayload(TypedDict) # Request schema naming a single target VFS/CTX/WS file URI.
│   │   │   │   ├── class FileDownloadZipPayload(TypedDict) # Request schema for exporting selected files and folders as a ZIP archive.
│   │   │   │   ├── def api_fs_download_zip(ctx) # Expands selected files and folders through the Topology Sieve and streams a deflated .zip archive, capped by file count and total size.
│   │   │   │   ├── def api_fs_exists(ctx) # Silent validation route that verifies file existence for the UI.
│   │   │   │   ├── def api_fs_fetch(ctx) # Unified authenticated URI read, binary streaming, and attachment download gateway.
│   │   │   │   ├── class FileGitDiffResponse(TypedDict) # Response schema containing HEAD baseline and current working tree text for a file.
│   │   │   │   ├── class FileProtectionResponse(TypedDict) # Whether a file is protected, with the message the editor shows.
│   │   │   │   ├── def api_fs_protected(ctx) # Reports whether a file is a protected recovery file, so the editor shows its banner and skips autosave (S8).
│   │   │   │   ├── def api_fs_git_diff(ctx) # Retrieves the Git HEAD baseline and current working tree text for a file.
│   │   │   │   ├── class FileSearchPayload(TypedDict) # Request schema for full-text workspace search queries.
│   │   │   │   ├── def api_fs_search(ctx) # Searches workspace files matching a text query and returns line snippets.
│   │   │   │   ├── class FileMovePayload(TypedDict) # Request schema naming source and destination URIs for a VFS move/rename.
│   │   │   │   ├── def api_fs_move(ctx) # Moves or renames workspace files, enforcing read-only template guardrails.
│   │   │   │   ├── class FileActionPayload(TypedDict) # Request schema targeting a single VFS file or directory for archive/delete.
│   │   │   │   ├── def api_fs_archive(ctx) # Archives workspace files by moving them to an archived/ subdirectory while validating template access.
│   │   │   │   ├── def api_fs_delete(ctx) # Permanently deletes workspace files through the VFS barrier with template access validation.
│   │   │   │   ├── class BulkMutationItem(TypedDict) # Schema describing one file or folder entry in a bulk VFS operation.
│   │   │   │   ├── class FileBulkPayload(TypedDict) # Request schema for atomic multi-item VFS move, archive, or delete batches.
│   │   │   │   ├── def api_fs_bulk(ctx) # Executes atomic batch mutations for moves/archives or deletes, enforcing path-specific isolation rules.
│   │   │   │   ├── class FileUploadRequest(TypedDict) # Multipart upload schema for binary files into a target VFS directory.
│   │   │   │   ├── class FileUploadResponse(TypedDict) # Response schema returning the saved canonical URI of an uploaded file.
│   │   │   │   ├── def api_fs_upload(ctx) # Native multipart/form-data uploader.
│   │   │   │   ├── class FileSavePayload(TypedDict) # Request schema for VFS file writes with optional OCC base_hash.
│   │   │   │   └── def api_fs_save(ctx) # Saves content with 3-way OCC merging, path-based guardrails, and transactional write-back.
│   │   │   ├── fs.js               # [Virtual File System Modals & UI]
│   │   │   │   ├── function bindDownloadDrag(e, filename, fetchUrl) # Attaches native DownloadURL drag-and-drop metadata to a file card or link.
│   │   │   │   ├── function isFileGitModified(filepath) # Returns true when a file has uncommitted Git modifications in AppStore.manifest.
│   │   │   │   ├── function resolveConflictOriginalPath(filepath) # Strips .conflict_<timestamp> suffixes to resolve the canonical base file URI.
│   │   │   │   ├── function viewTwoFileDiff(leftFilepath, rightFilepath) # Opens a side-by-side spatial diff projection comparing two VFS files.
│   │   │   │   ├── function viewFileGitDiff(filepath) # Opens a spatial diff projection comparing a file against its Git HEAD revision.
│   │   │   │   ├── function routeToSpatialGrid(filepath, label = null, preferre...) # Opens or focuses a document editor projection inside the spatial multi-column layout.
│   │   │   │   ├── function ensureFreshContext(filePath) # Emits insetu:ensure-fresh-artifact before copying or sharing a context artifact.
│   │   │   │   ├── function fetchArtifactText(filePath, { isFS = false, explic...) # Fetches and caches raw text for a file or single-part compiled context artifact.
│   │   │   │   ├── function fetchAndCopy(filePath, explicitUrl = null) # Copies file or context text to the clipboard using the LRU share cache when warm.
│   │   │   │   ├── function partsOf(filePath) # Resolves all constituent chunk URIs for a multi-part artifact, or returns [filePath] for a single-part file.
│   │   │   │   ├── function fetchAndDownloadState(filePath, explicitUrl = null) # Downloads a file or compiled context artifact as a local attachment.
│   │   │   │   ├── function shareFiles(baseFile, chunks = null, isFS =...) # Shares file or multi-part context chunks via navigator.share with a 0 ms synchronous cache fast-path.
│   │   │   │   ├── function downloadFile(fetchUrl, fallbackFilename, fetc...) # Streams an authenticated file download to the browser.
│   │   │   │   ├── function viewInWindow(filename) # Opens a read-only context or file viewer projection in the spatial grid.
│   │   │   │   ├── function viewAndCopy(filename) # Opens a context artifact in a viewer window and copies its content to the clipboard.
│   │   │   │   ├── function refreshActiveFileViews(oldPath, newPath = null) # Synchronizes open buffer projections when a file is moved or renamed.
│   │   │   │   ├── function updateManifestState(mutations) # Applies surgical VFS mutation deltas to AppStore.manifest and invalidates stale share cache entries.
│   │   │   │   ├── function resolveEntityExportTarget(data = {}) # Resolves the canonical URI and chunk list for entity export actions.
│   │   │   │   ├── function resolveExpandedExportText(data = {}) # Resolves macro-expanded prompt text for copy, share, or download actions.
│   │   │   │   ├── function executeMove() # Submits a single file or folder move/rename request to fs/move.
│   │   │   │   ├── function deleteEmptyFolder(dirPath) # Deletes an empty directory through the VFS delete endpoint.
│   │   │   │   ├── function getGlobalManifest() # Returns a flat list of all tracked VFS and CTX URIs from AppStore.manifest.
│   │   │   │   ├── class InSetuVFSExplorer # Hierarchical VFS file tree explorer and bulk selection component.
│   │   │   │   ├── function pruneSubsumedTargets(items) # Removes child file/folder selections subsumed by a selected ancestor directory.
│   │   │   │   ├── function executeBulkMove(items) # Dispatches an atomic multi-item VFS move batch to fs/bulk.
│   │   │   │   ├── function executeBulkArchive(items) # Dispatches an atomic multi-item VFS archive batch to fs/bulk.
│   │   │   │   ├── function executeDownloadZip(items, archiveName = null) # Downloads selected files and folders as a streamed ZIP archive via fs/download_zip.
│   │   │   │   ├── function executeBulkDelete(items) # Dispatches an atomic multi-item VFS delete batch to fs/bulk.
│   │   │   │   ├── function getFileExtensionWarning(filename, basePath = '') # Warns when a new filename's extension is excluded by the target repository's sieve.
│   │   │   │   ├── function checkFileExtension(filename) # Validates a filename against active repository extension filters.
│   │   │   │   ├── function openNewFileModal(overridePath = null) # Opens the new file creation modal projection targeting overridePath or the active directory.
│   │   │   │   ├── function saveNewFile() # Creates a new file on disk, enforcing name uniqueness and serializing the save operation.
│   │   │   │   ├── function openNewFolderModal(overridePath = null) # Opens the new folder or repository mount modal projection.
│   │   │   │   ├── function saveNewFolder() # Creates a directory with a .gitkeep sentinel or registers a repository volume topology.
│   │   │   │   ├── function viewSourceFile(filepath, isFS = false, bypassHo...) # Routes a file click to a custom editor or the spatial multi-buffer editor projection.
│   │   │   │   ├── function closeBrowseModal() # Closes the active workspace file/folder browser modal projection.
│   │   │   │   ├── function openWorkspaceBrowser(options = {}) # Opens the interactive workspace file or folder picker projection.
│   │   │   │   ├── function openFolderBrowser(callback = null) # Opens the workspace browser configured in folder-selection mode.
│   │   │   │   ├── function confirmFolderSelection() # Confirms the selected folder path in the browser projection and invokes its callback.
│   │   │   │   ├── function openBrowseModal(contextFilename) # Opens the file browser modal anchored to contextFilename's parent directory.
│   │   │   │   ├── function openVirtualFile(filename, content) # Opens an in-memory virtual text blob in a read-only spatial viewer projection.
│   │   │   │   ├── function openPartsModal(filepath) # Opens a selector modal listing all chunks of a multi-part context artifact.
│   │   │   │   ├── function uploadFileToWorkspace(targetDir) # Opens a file picker and uploads selected local files via multipart fs/upload.
│   │   │   │   ├── function openLinkModal(initialQuery = '', initialTab =...) # Opens the Markdown link insertion modal projection.
│   │   │   │   ├── function switchLinkTab(tab) # Switches the link insertion modal between filename and full-text search tabs.
│   │   │   │   ├── function onLinkSearchInput(val) # Updates the link insertion modal search query and triggers debounced search.
│   │   │   │   ├── function executeDeepLinkSearch(overrideQuery = null) # Queries fs/search for deep full-text Markdown link matches.
│   │   │   │   └── function executeLinkSearch(query) # Filters workspace manifest URIs by fuzzy filename match for link insertion.
│   │   │   ├── fs_actions.js       # Extract the declarative 'fs' ExtensionRegistry manifest (variantSets, uiHooks, shortcuts, entityActions, layoutSlots) from fs.js into fs_act...
│   │   │   │   └── function registerFsExtension({ openNewFolderModal, openNewFil...) # Registers the declarative 'fs' ExtensionRegistry manifest, 'send' variant set, file/folder actions, and Files sub-navigation slot.
│   │   │   ├── fs_editor_projection.js # Core VFS Editor, Frontmatter Editor, and File Diff Spatial Projections extracted from fs.js (God-Objects Wave 3.1).
│   │   │   │   ├── class InSetuEditorProjection # Multi-projection VFS document editor supporting CodeMirror 6, frontmatter drawers, macro previews, and Zen mode.
│   │   │   │   ├── class InSetuFrontmatterEditor # Specialized editor projection with YAML frontmatter mode permanently enabled.
│   │   │   │   └── class InSetuFileDiffProjection # Side-by-side Git HEAD and two-file comparison projection backed by sutram-diff-viewer.
│   │   │   ├── fs_modals.js        # VFS Explorer Modal Projections: Move File, New File, New Folder/Repository, Link Insert, and Workspace Browser.
│   │   │   │   ├── class InSetuMoveFileProjection # Spatial projection for moving or renaming a workspace file or directory.
│   │   │   │   ├── class InSetuNewFileProjection # Spatial projection for creating a new workspace file with extension sieve validation.
│   │   │   │   ├── class InSetuNewFolderProjection # Spatial projection for creating a new directory or mounting a new target repository.
│   │   │   │   ├── class InSetuLinkInsertProjection # Modal projection for fuzzy filename and deep full-text markdown link insertion.
│   │   │   │   └── class InSetuBrowserProjection # Interactive workspace file and folder picker projection.
│   │   │   ├── fs_store.js         # Core VFS Buffer State Store (FsStore), OCC 3-way buffer reconciliation, auto-save, and hydration helpers (God-Objects Wave 3.1).
│   │   │   │   ├── function hasMacroSyntax(text) # Returns true when text contains prompt include macros or mustache fallback expressions.
│   │   │   │   ├── function normalizeVfsURI(path, defaultScheme = 'vfs') # Canonicalizes a path or URI string using InSetuURI with a default scheme fallback.
│   │   │   │   ├── function isBufferReadOnly(buf) # Determines whether an active editor buffer is read-only due to permissions, truncation, or preview mode.
│   │   │   │   ├── function canPreviewFileMacros(filepath, content = '') # Checks whether a file buffer supports live macro-expanded previewing.
│   │   │   │   ├── function resolveLiveBufferPreview(filepath, rawContent, isDirty =...) # Resolves live macro-expanded preview text for an editor buffer via event hook dispatch.
│   │   │   │   ├── function injectTextToBuffer(filepath, text, isMarkdown, isFS...) # Loads raw text into an active buffer, applying 200KB display truncation when needed.
│   │   │   │   ├── function prepareBufferSavePayload(buf, filepath) # Validates JSON syntax and builds the normalized fs/save request payload with OCC base_hash.
│   │   │   │   ├── function rebaseConcurrentText(baseText, localText, remoteText) # Performs a 3-way line merge between base, local buffer, and remote disk text.
│   │   │   │   ├── function saveBufferFile(filepath, autoSave = false) # Commits a buffer to disk using 3-way OCC and manages re-save logic for concurrent buffer updates.
│   │   │   │   ├── function reconcileBufferWithDisk(filepath, forceBaselineSync = fa...) # Updates the local buffer state from disk after detecting state changes or OCC conflicts.
│   │   │   │   ├── function flushAllDirtyBuffers(useKeepalive = false) # Flushes all uncommitted non-protected VFS buffers on window blur, workspace swap, or unload.
│   │   │   │   ├── function renameFileTracking(oldPath, newPath) # Migrates active buffers, auto-save timers, and layout projections when a file or folder is renamed.
│   │   │   │   ├── function hydrateVfsBuffer(filepath, { isFS = null, forceRe...) # Fetches file content and S8 protection status into FsStore.activeBuffers with deduplicated promises.
│   │   │   │   ├── function extractManifestFiles(...args) # Delegates manifest file list extraction to window.inSetu.utils.extractManifestFiles.
│   │   │   │   ├── function resolveFileFetchUrl(filepath, isFS = false) # Builds the authenticated /api/<ws>/fs/fetch URL for a canonical file URI.
│   │   │   │   ├── function getChunks(filepathOrData, explicitChunks =...) # Single Source of Truth resolver for an artifact's constituent chunk URIs.
│   │   │   │   ├── function isMultiPartArtifact(filepathOrData, explicitChunks =...) # Returns true when an artifact or EntityData payload resolves to more than one part.
│   │   │   │   ├── function compiledVersion(filepath) # The version the manifest gives a compiled artifact (or the artifact a part belongs to); an export keeps its name when it is compiled again.
│   │   │   │   ├── function dropShareText(filepath = null) # Forgets one cached text with its time and version, or all of them.
│   │   │   │   ├── function cacheShareText(filepath, text) # Stores text content in a shared cache, enforcing a maximum item limit and updating associated timestamps.
│   │   │   │   ├── function getCachedShareText(filepath) # Retrieves shared cached text if it exists and has not exceeded the TTL duration.
│   │   │   │   ├── function invalidateShareCache(filepath = null) # Clears the share cache for a specific path, or all entries, with conditional cleanup for VFS contexts.
│   │   │   │   ├── function preWarmShareArtifact(baseFile, chunks = null, isFS =...) # Fetches and caches shared file artifacts concurrently to reduce latency for subsequent access.
│   │   │   │   ├── function syncVirtualBuffer(virtualUri, fullText = null) # Updates or closes an in-memory virtual editor buffer.
│   │   │   │   └── function preCacheFiles(filepaths = [], { label = 'selec...) # Warms specified VFS files into the offline IndexedDB cache and updates telemetry.
│   │   │   └── taken_names.py      # A move, an archive or a new file onto a taken name is refused, never replacing what is there.
│   │   │       ├── def new_file_refusal(ctx, filepath, texts) # Why a new file can't have this name, or None.
│   │   │       └── def refuse_taken_names(ctx, operations, refused) # Filters batch operations, rejecting those colliding with existing paths or prior batch moves.
│   │   ├── gather/                 # RAG Context compiler and manifest synchronizer.
│   │   │   ├── __init__.py         # Module initialization.
│   │   │   ├── blueprint.py        # Shared gather_bp InSetuExtension blueprint, VFS_INDEX_SCHEMA, and GATHER_SETTINGS_SCHEMA for insetu.core.gather.
│   │   │   ├── context_assemble.py # Unified RAG funnel (context.assemble) and Hebbian affinity graph.
│   │   │   │   ├── def project_resource_lens(ctx, uri, lens, **params) # Projects URIs into specified context artifacts (full, diff, slice, outline, genesis) for assembly.
│   │   │   │   ├── def detect_external_edits(ctx, filepaths) # SHA-256 External Edit Detection (Section 3.1): Compares live disk SHA-256 of working_set files against the latest bridge_ledger post_patch_h...
│   │   │   │   ├── def assemble_context_payload(ctx, edit_targets, user_message, strategy, ...) # Assembles a multi-tier context payload for RAG, applying slicing, secret scrubbing, and nonce-based envelope protection.
│   │   │   │   ├── def new_quickpack_uri() # A name of its own for each pack: two made in the same second never share a file.
│   │   │   │   ├── def compile_ephemeral_quickpack(ctx, base_uri, header_block, text_blocks, ...) # Compiles an ephemeral Quickpack context artifact, flushes the VFS barrier, and registers its chunks.
│   │   │   │   ├── def pack_envelope_working_set(ctx, envelope, ordered_nodes, history_messages, ...) # Compiles full and delta context payloads from working-set artifacts, recording metadata for each session node.
│   │   │   │   ├── def resolve_envelope_query_directives(ctx, envelope, directives, clamp_fn) # Parses `<<<<<<< QUERY_CONTEXT` lines (`+ vfs://...`, `- vfs://...`, `msg://<id>`) into `(clamped_add_uris, clamped_drop_uris)`, materializin...
│   │   │   │   ├── def readable_by_query(ctx, uri) # True when a QUERY_CONTEXT directive may read `uri`: any ctx:// volume, or a vfs:// file inside the workspace topology.
│   │   │   │   ├── def resolve_query_context(ctx, query_text) # Resolves symbolic or file-based context read directives within defined topology limits.
│   │   │   │   └── def heal_missing_ephemeral_quickpack(ctx, base_uri, parsed_entry) # Attempts to restore missing context artifacts from session checkpoints or re-compiled spec specifications.
│   │   │   ├── engine_gather.py    # [Context Compiler and Workflow Batch routing]
│   │   │   │   ├── def compile_context_payload(workspace_id, output_dir, base_uri, header_block, ...) # Compiles structured context payloads from text blocks and files, maintaining physical idempotency.
│   │   │   │   ├── def handle_topology_resolved(workspace_id, dirty_repos, dirty_buckets, events, **kwargs) # Stage 2 Slew Limiter: Catches resolved topology and schedules a delayed RAG compilation.
│   │   │   │   ├── def get_ordered_compilation_steps(ctx) # Delegates compilation sequence resolution to Akasa's generic DAG orchestrator.
│   │   │   │   ├── def init_gather_workers(workspace_id, **kwargs) # Schedules initial context compilation workers after workspace topology boot completes.
│   │   │   │   ├── def on_gather_settings_updated(workspace_id, **kwargs) # Invalidates manifest caches and triggers recompilation when gather settings change.
│   │   │   │   ├── def hook_vfs_search(workspace_id, query, **kwargs) # Searches Markdown files in the context manifest for terms, returning scored snippets of scrubbed content.
│   │   │   │   ├── def provide_base_workspaces(target_repos, ledger_events, workspace_id, **kwargs) # Base Workspace Provider: Yields schemas for standard repo contexts and media vaults.
│   │   │   │   ├── def get_compiler_lock(wid) # Returns the per-workspace reentrant compilation lock.
│   │   │   │   ├── def generate_context_file(workspace_id, target_repos) # The Master Orchestrator Loop: Executes full sweeps based on declared topology and garbage collects.
│   │   │   │   ├── def vacuum_unaccounted_cache_on_complete(workspace_id, **kwargs) # Terminal Mark-and-Sweep Garbage Collector: Runs strictly AFTER all compilation DAG steps have updated manifest_ledger.
│   │   │   │   ├── class QueryContextPayload(TypedDict) # Request schema for single-hop QUERY_CONTEXT reads or standalone Quickpack compilation.
│   │   │   │   ├── def api_gather_context_assemble(ctx) # Assembles volatility-ordered 3-tier turn context payloads via assemble_context_payload.
│   │   │   │   ├── def api_gather_context_query(ctx) # Endpoint for resolving symbolic read directives or compiling ephemeral Quickpacks for context exports.
│   │   │   │   ├── class ClearQuickpacksResponse(TypedDict) # Response schema reporting deleted quickpack file counts.
│   │   │   │   ├── def api_clear_quickpacks(ctx) # Purges all temporary quickpack context exports and clears the ephemeral artifact ledger.
│   │   │   │   ├── class PackSelectionPayload(TypedDict) # Request schema for packing selected files and folders into a Quickpack.
│   │   │   │   ├── def api_gather_pack_selection(ctx) # Queues an asynchronous background job to compile selected items into a Quickpack.
│   │   │   │   ├── class RepoTemplateResponse(TypedDict) # Response schema returning the default repository configuration template.
│   │   │   │   ├── def api_repo_template(ctx) # Returns the default configuration dictionary template required when appending a new target repository.
│   │   │   │   ├── def mount_gather_volumes(workspace_id, **kwargs) # Ensures legacy context cache directories are migrated into the declarative contexts volume.
│   │   │   │   ├── def hook_request_manifest(workspace_id, **kwargs) # Returns the memoized ctx domain manifest dictionary from manifest_ledger.
│   │   │   │   ├── def hook_request_manifest_chunks(target_key, workspace_id, **kwargs) # Resolves the ordered chunk URIs for a manifest entry.
│   │   │   │   ├── def hook_resolve_payload_chunks(uri, workspace_id, manifest, **kwargs) # Resolves constituent chunk URIs for a logical ctx:// context or diff URI.
│   │   │   │   ├── def hook_save_manifest(manifest_data, is_full_compile, workspace_id, **kwargs) # Persists compiled context entries into manifest_ledger and re-invalidates manifest caches post-commit.
│   │   │   │   ├── def api_manifest_version(ctx) # Returns the latest modification timestamp across the context manifest ledger.
│   │   │   │   ├── def hook_gather_manifest_signatures(workspace_id, since_ts, **kwargs) # Yields lightweight context artifact signatures for the ctx domain.
│   │   │   │   ├── class ManifestEntryQuery(TypedDict) # Query schema naming a single context manifest URI to fetch.
│   │   │   │   ├── class ManifestEntryResponse(TypedDict) # Response schema returning a single manifest_ledger entry.
│   │   │   │   └── def api_gather_manifest_entry(ctx) # Surgically fetches a single manifest entry by context path.
│   │   │   ├── gather.js           # [Context Batch & Workflow UI]
│   │   │   │   ├── function executeCompile(onProgress = null, forceFull = f...) # Triggers full or incremental workspace context compilation and polls progress.
│   │   │   │   ├── function getFlattenedBuckets(repoDirOrConfigs = null, include...) # Flattens configured repositories and sub-buckets into an ordered list of bucket descriptors.
│   │   │   │   └── class InSetuExtGather # Categorized Gather context deck UI component with fuzzy search and Quickpack management.
│   │   │   ├── gather_quickpack.js # Extract Quickpack selection payload compiler, multi-part detection, and bulk entity action definitions from gather.js so both modules remain...
│   │   │   │   ├── function clearQuickpackSelectionCache() # Resets the cached Quickpack selection artifact and items hash on VFS mutation or refresh.
│   │   │   │   ├── function computePackSelectionPayload(items) # Normalizes selected items and computes a manifest-timestamp-aware cache key for Quickpack packing.
│   │   │   │   └── function packSelectionPayload(items) # Compiles selected files and folders into a Quickpack and pre-warms its share cache.
│   │   │   ├── msg_lens.py         # Dedicated `msg://` Lens Provider module (`msg://<session_id>` and `msg://<message_id>[#telemetry]`) extracted from `context_assemble.py` so...
│   │   │   │   ├── def parse_message_uri(raw_uri) # Canonicalizes session or message references into (uri, id, want_raw).
│   │   │   │   ├── def format_trace_tree_lines(trace_list, indent) # Formats a hierarchical `RoutineEnvelope.execution_trace` list into indented text lines.
│   │   │   │   ├── def project_session_msg_lens(ctx, session_id, s_row, clean_lens) # Projects a session into outline, slice, or full-detail view using the msg:// Lens Contract.
│   │   │   │   └── def project_turn_dossier(ctx, rk) # Renders the complete forensic turn dossier (`turn_<NNN>_dossier.txt`) for `msg://<message_id>`.
│   │   │   ├── query_pack.py       # The pack for pasted QUERY_CONTEXT and TEXT_SEARCH blocks: only the named parts, the search's lines with the functions around them, notes for...
│   │   │   │   ├── def compile_query_quickpack_from_spec(ctx) # Compiles a Quickpack artifact based on parsed query context lines and search terms.
│   │   │   │   └── def compile_query_quickpack(ctx, raw_text) # Compiles a Quickpack from QUERY_CONTEXT and TEXT_SEARCH blocks extracted from the provided raw text.
│   │   │   ├── rag_proximity.py    # Hebbian co-occurrence affinity graph (affinity_edges), deterministic blast-radius assembler, and CODE_INDEX.md subtree outline slicer.
│   │   │   │   ├── def clamp_rag_files_to_topology(ctx, candidate_files, allowed_repos, max_files, ...) # Clamps and resolves LLM-selected RAG file URIs against topology_ledger within allowed_repos.
│   │   │   │   ├── def describe_unresolved_rag_path(ctx, raw_path, allowed_repos, prefix_label) # Formats a diagnostic message with closest tracked `topology_ledger` candidates when a scout/probe path fails to resolve.
│   │   │   │   ├── def ingest_scout_inspect_files(ctx, envelope, parsed_output) # Pure deterministic helper that resolves inspected URIs, slices content into the envelope, and returns new URIs.
│   │   │   │   ├── def expand_scouted_working_set_targets(ctx, envelope) # Consolidates scouted files, extracts references, scopes the working set, and returns discovery results.
│   │   │   │   ├── def record_affinity_interaction(ctx, file_list, interaction_type, weight) # Updates co-occurrence weights in the persistent SQLite affinity_edges table.
│   │   │   │   ├── def assemble_blast_radius(ctx, edit_targets, user_message, history_summary, ...) # 4-Layer Deterministic Blast Radius: 1.
│   │   │   │   ├── def get_affinity_neighbors(ctx, seed_files, top_k) # Calculates time-decayed Hebbian affinity scores clamped to topology_ledger to return top correlated peer files.
│   │   │   │   ├── def prune_stale_affinity_edges(ctx, grace_period_seconds) # Garbage-collects affinity_edges rows older than grace_period_seconds whose endpoints are no longer tracked in topology_ledger.
│   │   │   │   └── def slice_code_index_for_blast_radius(ctx, seed_files, max_chars) # Slices a repository's CODE_INDEX.md to retain top-level landmarks and the directory subtrees matching seed_files.
│   │   │   ├── rag_scout.py        # Format-agnostic document budget guard, deterministic fallback URI extractor, and working-set token metric estimator.
│   │   │   │   ├── def collect_workspace_file_extensions(ctx, allowed_repos) # Returns (known_extensions_lower, known_basenames_lower) from the workspace's live topology_ledger.
│   │   │   │   ├── def prioritize_document_sections(user_prompt, docs_text, full_threshold_chars) # Format-agnostic document budget guard: returns `docs_text` untouched when <= `full_threshold_chars`, and delegates strictly to `BaseLanguageProvider.slice_interface` when a document exceeds the threshold.
│   │   │   │   ├── def build_context_file_metrics(ctx, constitution_files, reference_files, pinned_files) # Computes memoized estimated token counts per file URI in the active working set.
│   │   │   │   ├── def extract_doc_referenced_files(ctx, user_prompt, docs_text, allowed_repos, ...) # Format- and repository-agnostic file reference extractor for attached plans, tickets, and notes.
│   │   │   │   └── def accumulate_scout_candidates(ctx, parsed_payload, existing_list, allowed_repos) # Merges clamped `requested_files` / `candidate_files` from `parsed_payload` into `existing_list` while removing `drop_files`.
│   │   │   └── text_search.py      # Deterministic, read-only exact text search (gather.text_search): separators match each other, vendored files marked, answers paged by token budget.
│   │   │       ├── class TextSearchPayload(TypedDict) # Request schema for the exact text search (terms, repos, token_budget, offset, offsets).
│   │   │       ├── class TextSearchResponse(TypedDict) # Response schema: token_budget, repos, and each term's hits and what was left out.
│   │   │       ├── def compile_term_regex(term) # Compiles a search term so `.`, `/`, and `_` separators match interchangeably across code, strings, and YAML.
│   │   │       ├── def execute_text_search(ctx, terms) # Performs deterministic, read-only exact text search across repositories, paged by a token budget.
│   │   │       └── def api_gather_text_search(ctx) # Read-only route for the exact text search across pinned repositories, with input validation and offset paging.
│   │   ├── languages/              # Pluggable Tree-sitter and AST language provider contracts.
│   │   │   ├── __init__.py         # Create central Tier 2 language analysis package unifying AST symbol indexing, source slice extraction, and interface slicing.
│   │   │   │   ├── def get_language_provider(filepath) # Resolves the appropriate language provider for a file path based on its extension.
│   │   │   │   ├── def extract_file_symbols(filepath, content) # Stage 2 Shallow Static AST Extractor: Extracts public top-level symbols for .py, .rs, and .js/.ts/.mjs/.tsx files.
│   │   │   │   ├── def extract_symbol_source_slice(filepath, content, symbol_query) # Locates a top-level class, method (Class.method or method), or function in `content` and returns its exact source slice (including leading d...
│   │   │   │   ├── def describe_source_file(rel_path, content) # Derives a one-sentence file description for CODE_INDEX.md from docstrings, frontmatter, headers, or metadata.
│   │   │   │   ├── def describe_directory(rel_dir, child_files, read_fn) # Derives a one-sentence directory description from its README.md, __init__.py, package.json, or child script headers.
│   │   │   │   └── def format_interleaved_file_diff(filepath, base_content, current_content, fallback_padding, ...) # Compiles a single-stream, deterministic interleaved diff between `base_content` and `current_content`: - Option 2 (AST-Aware Primary): For s...
│   │   │   ├── base.py             # Define BaseLanguageProvider contract and shared brace-balancing, docstring normalization, and body hashing utilities.
│   │   │   │   ├── def normalize_symbol_query(symbol_query) # Normalizes a code symbol query (e.g.
│   │   │   │   ├── def first_sentence(text) # Normalizes the first sentence of a docstring or JSDoc comment for single-line index display, stripping reST/module headers.
│   │   │   │   ├── def compute_normalized_text_body_hash(source_slice) # Computes an 8-char SHA-256 hash of a brace-delimited symbol body with comments and whitespace normalized.
│   │   │   │   ├── def find_brace_balanced_end(lines, start_idx) # Scans forward from start_idx (0-based) to find the closing line of a brace-delimited block, tracking regexes and template literals.
│   │   │   │   └── class BaseLanguageProvider(ABC) # Abstract interface contract for language-specific AST inspection and interface slicing.
│   │   │   ├── javascript.py       # Consolidate JS/TS symbol extraction, JSDoc parsing, file description, and interface slicing in JavaScriptLanguageProvider without importing...
│   │   │   │   ├── def extract_preceding_jsdoc(lines, target_line_idx) # Returns (first_sentence_jsdoc, earliest_start_line_1based) preceding target_line_idx (0-based).
│   │   │   │   └── class JavaScriptLanguageProvider(BaseLanguageProvider) # Resilient JS/TS language provider using tree-sitter for symbol extraction, interface slicing, and JSDoc parsing.
│   │   │   ├── markdown.py         # Pure general-purpose Markdown language provider for heading AST spans, links, citations, and interface slicing.
│   │   │   │   └── class MarkdownLanguageProvider(BaseLanguageProvider) # General-purpose language provider for Markdown (.md, .markdown) files: - Extracts hierarchical heading trees (# ..
│   │   │   ├── python.py           # Consolidate Python AST symbol extraction, normalized body hashing, file description, and interface slicing in PythonLanguageProvider.
│   │   │   │   ├── def format_py_signature(node) # Formats a canonical, coordinate-free Python class or function signature.
│   │   │   │   ├── def compute_normalized_py_body_hash(node, fallback_slice) # Computes an 8-char SHA-256 hash of a Python AST node's body (excluding leading docstring).
│   │   │   │   └── class PythonLanguageProvider(BaseLanguageProvider) # Provides Python AST analysis for symbol extraction, import-time dependency checking, and interface slicing.
│   │   │   └── rust.py             # Create RustLanguageProvider in insetu/core/languages/rust.py with body_hash, snippet, and symbol slice extraction.
│   │   │       └── class RustLanguageProvider(BaseLanguageProvider) # Rust language provider for AST inspection and interface extraction.
│   │   ├── llm/                    # Universal multi-provider LLM gateway and streaming proxy.
│   │   │   ├── __init__.py         # Module initialization.
│   │   │   ├── engine_llm.py       # Multi-model inference orchestrator (Anthropic, Gemini, OpenRouter, OpenAI-compatible).
│   │   │   │   ├── class ChatMessage(TypedDict) # Schema representing a single role/content chat turn message.
│   │   │   │   ├── class ChatCompletionPayload(TypedDict) # Request schema for semantic-tier LLM completion or streaming inference.
│   │   │   │   ├── class LlmDecidePayload(TypedDict) # Request schema for fast decision-tier classification calls.
│   │   │   │   ├── def build_resolve_target_diagnostics(target) # Formats public execution target metadata and auto-heal readiness without exposing plaintext API keys.
│   │   │   │   ├── class LlmResolveTargetPayload(TypedDict) # Query schema naming the cognitive tier and profile to resolve.
│   │   │   │   ├── def api_llm_resolve_target(ctx) # Resolves execution target metadata for a cognitive tier without exposing plaintext API keys.
│   │   │   │   ├── def validate_output_schema(raw_text, output_schema) # Universal Output Schema Bouncer: Validates LLM text against named built-in contracts ('yomama_patch', 'intent_classification', 'json') or a...
│   │   │   │   ├── def api_llm_complete(ctx) # Executes an LLM inference turn with tier routing, output_schema validation, and telemetry recording.
│   │   │   │   ├── class AudioTranscribePayload(TypedDict) # Request schema for push-to-talk audio transcription payloads.
│   │   │   │   ├── def api_llm_transcribe(ctx) # Transcribes audio snippets through the configured speech endpoint.
│   │   │   │   ├── def api_chat_completions(ctx) # Streams Server-Sent Events inference chunks while stripping internal metadata and routing to configured providers.
│   │   │   │   ├── class LlmProfilesSavePayload(TypedDict) # Request schema for updating compute endpoints, profiles, or active_profile_id.
│   │   │   │   ├── def api_llm_profiles(ctx) # Lists or updates the Compute Endpoint Pool, Cognitive Configuration Profiles, and active_profile_id.
│   │   │   │   ├── def api_llm_decide(ctx) # Executes a fast binary or multi-class decision evaluation using the 'decision' tier with fallback to 'fast'.
│   │   │   │   ├── def api_llm_catalog(ctx) # Returns or refreshes the cached multi-provider model and token pricing catalog.
│   │   │   │   └── def api_public_llm_catalog() # Serves the cached, CORS-enabled model & pricing catalog via a read-only public JSON endpoint.
│   │   │   ├── llm_catalog.py      # Multi-source model and token pricing catalog harvester and cognitive tier classifier extracted from engine_llm.py (God-Objects Wave 3.5).
│   │   │   │   ├── def validate_tier_name(tier) # Validates a tier name strictly against COGNITIVE_TIERS, raising ValueError on any unknown or legacy name.
│   │   │   │   ├── def infer_model_cognitive_tier(model_id, input_cost_per_1m, category) # Heuristically classifies a catalog model ID into a semantic cognitive tier (decision, fast, standard, thinking, frontier).
│   │   │   │   ├── def harvest_external_model_catalog(ctx, endpoints) # Harvests and normalizes model data and pricing from external APIs and local endpoints into a cached catalog.
│   │   │   │   └── def export_public_llm_catalog_file(out_path, workspace_id) # Headless static exporter for CI / GitHub Actions / Cloudflare Pages: Harvests the live multi-provider model & token pricing catalog and writ...
│   │   │   ├── llm_drivers.py      # Physical admission control semaphores and streaming/decision protocol drivers extracted from engine_llm.py (God-Objects Wave 3.5).
│   │   │   │   ├── def get_provider_semaphore(provider, max_parallel, endpoint_id) # Physical Admission Control Semaphore per Compute Endpoint (or fallback provider): - claude_cli: hard-clamped to 1 (local pseudo-TTY binary).
│   │   │   │   ├── class InferenceText(str) # Completed reply string carrying how the stream ended ('complete', 'unstated', or '').
│   │   │   │   ├── class InferenceError(str) # Error text string carrying the stream ending and any partial reply text (F8 2-tuple compatibility).
│   │   │   │   ├── def stream_anthropic(api_key, model, messages, system_prompt) # Streams Anthropic API chunks with ephemeral prompt caching and error event formatting.
│   │   │   │   ├── def run_audio_transcription(provider, api_key, model, audio_base64, ...) # Executes multimodal audio transcription via the configured provider driver.
│   │   │   │   ├── def stream_gemini(api_key, model, messages, system_prompt) # Streams Gemini API chunks with model-preview fallbacks and error handling.
│   │   │   │   ├── def stream_openai_compatible(base_url, api_key, model, messages, ...) # Streams inference from any OpenAI-compatible API endpoint with provider-specific error handling.
│   │   │   │   ├── def stream_claude_cli(model, messages, system_prompt) # Disabled: answers with one error event and starts nothing (CLAUDE_CLI_DISABLED).
│   │   │   │   ├── def run_decisions_inference(base_url, api_key, model, messages, ...) # Executes a TypeSafe Jev / System-One decision call against POST /api/alpha/decisions (supported natively by OpenRouter and TypeSafe endpoint...
│   │   │   │   └── def run_single_inference(provider, api_key, model, messages, ...) # Acquires admission semaphores and aggregates complete inference responses from configured LLM drivers.
│   │   │   ├── llm_pool.py         # Compute endpoint pool, cognitive profile normalization, and semantic tier-to-target resolution extracted from engine_llm.py.
│   │   │   │   ├── def get_compute_pool_and_profiles(ctx) # Returns the normalized compute endpoint pool, configuration profiles, and active_profile_id.
│   │   │   │   └── def resolve_tier_execution_target(ctx, tier, profile_id) # Resolves a semantic cognitive tier + optional profile_id into a concrete execution target dict: { "endpoint_id": str, "provider": str, "mode...
│   │   │   └── llm_telemetry.py    # Extract LLM call telemetry schema, recording, and per-tier cost aggregation into llm_telemetry.py per Follow-up Brief §2.6 and Sprint A2.1.
│   │   │       ├── def telemetry_session_scope(session_id, workspace_id, turn_msg_id) # Binds session_id and turn_msg_id into the active ExecutionFrame baggage for LLM call attribution.
│   │   │       ├── def get_active_telemetry_session_id(workspace_id) # Returns the session_id bound in the current telemetry_session_scope (falling back to workspace scope for child threads).
│   │   │       ├── def get_active_telemetry_turn_msg_id(workspace_id) # Returns the turn_msg_id bound in the current telemetry_session_scope.
│   │   │       ├── class LLMOriginAttributionError(RuntimeError) # Raised under test mode when an LLM gateway call has neither a session in its frame nor an explicit caller_tag.
│   │   │       ├── def enforce_llm_call_origin(ctx, caller_tag) # 1b stub: validates that an LLM gateway call carries either a session_id in frame baggage or an explicit caller_tag.
│   │   │       ├── def get_cached_catalog_rates(workspace_id) # Reads and caches (input_cost_per_1m, output_cost_per_1m) rates by model ID from model_catalog.json.
│   │   │       ├── def get_model_context_length(workspace_id, model_id) # Returns context_length for model_id from model_catalog.json, defaulting to 200,000.
│   │   │       ├── def estimate_call_cost_usd(workspace_id, tier, model_id, prompt_tokens, ...) # Computes the USD cost (or imputed thinking-tier cost for web_chat) for a single inference call.
│   │   │       ├── def record_llm_call_telemetry(ctx) # Scrubs secrets and logs LLM call metrics to llm.db, maintaining a bounded 2000-row history.
│   │   │       ├── def select_session_llm_calls(ctx, session_id) # One session's `llm_telemetry` rows: strictly calls tagged with `session_id`; workspace-wide when `session_id` is None.
│   │   │       ├── def select_turn_llm_calls(ctx, turn_msg_id, session_id, start_ts, ...) # One turn's `llm_telemetry` rows: calls tagged with the turn's message, plus its session's untagged calls during it.
│   │   │       ├── def compute_session_tier_telemetry(ctx, since_ts, session_id) # Aggregates per-tier token usage and estimated USD cost from llm_telemetry joined with model_catalog.json.
│   │   │       ├── def resolve_session_budget_state(ctx, session_id, token_ledger) # Single Source of Truth for Two-Level Session Budget State: - Level 1: Resolves `model_context_length` and `context_soft_ceiling` (75% of mod...
│   │   │       └── def build_web_chat_budget_warning(workspace_id, tier, packed_est_tok, prompt_chars, ...) # Formats the inline buttonless warning for Web-Chat handoff cards when Level 1 (75% window) or Level 2 ($X spend) is reached.
│   │   ├── mcp/                    # Model Context Protocol (MCP 2025-03-26) server substrate.
│   │   │   ├── __init__.py         # Module initialization.
│   │   │   └── engine_mcp.py       # JSON-RPC 2.0 MCP gateway exposing capabilities as tools, contexts as resources, and prompt templates.
│   │   │       ├── class McpJsonRpcPayload(TypedDict) # Request schema for MCP JSON-RPC 2.0 method calls and notifications.
│   │   │       ├── def mcp_may_call(cap_id, method) # MCP is read-only until it has a use case (Decisions 12-18 Q1): a machine-callable route declared risk="read", or a machine-callable GET.
│   │   │       ├── def handle_mcp_jsonrpc(ctx, rpc_payload) # Evaluates an MCP JSON-RPC 2.0 request or notification, executing as the 'mcp' origin.
│   │   │       ├── def api_mcp_rpc(ctx) # Executes an MCP 2025-03-26 JSON-RPC 2.0 request over HTTP or in-process ctx.call('mcp.rpc').
│   │   │       └── def api_mcp_http_root(workspace_id) # Root HTTP POST /api/<workspace_id>/mcp entrypoint for MCP clients.
│   │   ├── offline/                # Local offline data provider and sync reconciliation engine.
│   │   │   ├── __init__.py         # Module initialization.
│   │   │   ├── engine_offline.py   # Offline data provider and sync reconciliation handlers.
│   │   │   │   ├── class OfflineRepoTogglePayload(TypedDict) # Request schema for toggling per-repository offline caching eligibility.
│   │   │   │   └── def api_toggle_repo_offline(ctx) # Toggles offline IndexedDB caching participation for a mounted repository.
│   │   │   └── offline_ui.js       # Client offline status indicator and outbox telemetry UI.
│   │   │       ├── class InSetuCoreOfflineLedger # Repository offline switchboard, cache warming, and outbox queue ledger UI component.
│   │   │       └── class InSetuCoreOfflineLog # Live offline synchronization and Service Worker telemetry log viewer.
│   │   ├── prompts/                # Management of global prompt templates and macro inclusions.
│   │   │   ├── __init__.py         # Module initialization.
│   │   │   ├── engine_prompts.py   # Prompt discovery and resolution.
│   │   │   │   ├── class PromptsVFSDriver(TemplateOverlayVFSDriver) # VFS Driver routing ctx://prompts/.templates/user via ws://default and .templates/<mod> to active module prompt directories.
│   │   │   │   ├── def inject_prompts_config(cfg, workspace_id, **kwargs) # Injects virtual prompt directories into workspace configuration on load.
│   │   │   │   ├── def migrate_legacy_prompt_macros_on_boot(workspace_id, **kwargs) # One-time boot migration upgrading legacy scheme-less {{include_prompt: ...}} tags in prompt files to canonical ctx://prompts/ URIs.
│   │   │   │   ├── def provide_available_prompts(workspace_id, **kwargs) # Supplies global (ctx://prompts), virtual module templates (ctx://prompts/.templates), repo-scoped (<repo>/.insetu-data/prompts), and peer-mo...
│   │   │   │   ├── class PromptsListResponse(TypedDict) # Response schema listing available workspace and virtual template prompt URIs.
│   │   │   │   ├── class PromptResolveQuery(TypedDict) # Request schema for GET/POST prompt macro expansion and variable interpolation.
│   │   │   │   ├── def read_prompt_with_cascade(ctx, uri_str, report) # Single Source of Truth prompt reader evaluating the 3-Tier Override Cascade: 1.
│   │   │   │   ├── class PromptNotFound(ValueError) # A routine step names a prompt that does not resolve.
│   │   │   │   ├── def require_prompt_text(text, prompt_uri, routine_id) # Returns a resolved prompt, or raises PromptNotFound naming the routine and the URI, so a missing prompt stops the run instead of sending an...
│   │   │   │   ├── def resolve_prompt_text(ctx, target_uri, raw_content, repo, ...) # Expands include macros and interpolates variables using repository landmarks and optional extra context.
│   │   │   │   ├── def api_prompts_list(ctx) # Provides a list of available prompts (including virtual .templates) for the UI.
│   │   │   │   └── def api_prompts_resolve(ctx) # Fetches a prompt URI or buffer, recursively resolving include macros and interpolating system landmarks.
│   │   │   ├── prompt_uri.py       # I-22: Pure zero-I/O prompt URI resolver shared by engine_prompts.py and routine_grammar.py so routine_grammar stays free of engine_prompts i...
│   │   │   │   └── def resolve_prompt_uri(raw_uri, default_uri) # Normalizes a prompt reference into a canonical URI, refusing traversal, absolute paths, and unknown schemes.
│   │   │   └── prompts.js          # Core Prompt Library UI, virtual module .templates browser, and macro embedding.
│   │   │       ├── function getRegisteredCorePrompts() # Collects deduplicated canonical corePrompts URIs declared across active extension manifests.
│   │   │       ├── class InSetuExtPrompts # Prompt Library UI component for browsing virtual prompt modules, managing templates, and handling context metadata.
│   │   │       └── function isPromptPath(filepath) # Returns true when a URI belongs to ctx://prompts/ or .insetu-data/prompts/.
│   │   ├── protected_audit.py      # The protected-change audit log: segments, the HMAC chain with signed prev_key_id and purpose labels, the sealed head, verify_audit_log() and...
│   │   │   ├── def audit_dir()     # <control dir>/audit/: the audit log's segments and its head, written only by this module.
│   │   │   ├── def audit_segment_path(index) # <control dir>/audit/protected_changes.<index, six digits>.jsonl.
│   │   │   ├── def audit(event, change, **extra) # Adds one signed entry to the audit log, recording the event, change details, and actor context.
│   │   │   ├── def verify_audit_log() # Checks the whole chain.
│   │   │   ├── def boot_generation() # The reset generation a boot check starts in (protected_routes submits it with the job).
│   │   │   ├── def run_boot_check(generation) # Runs an asynchronous audit log integrity check at boot and logs failure reports.
│   │   │   ├── def boot_audit_summary() # Returns the status and summary of the most recent boot-time audit log integrity check.
│   │   │   └── def reset_boot_audit() # Forgets the boot check's result, and any check still running (reset_kernel_state).
│   │   ├── protected_changes.py    # Pending protected changes (S8): a change to a protected file waits here until a person confirms or discards it.
│   │   │   ├── def set_patch_reader(reader) # Sets the global function used to read and process incoming protected file patches.
│   │   │   ├── def install()       # Makes the session rule part of akasa's VFS write gate; called once at boot (app.py).
│   │   │   ├── def configuration_folders(workspace_id) # The folders whose files a machine only proposes, besides the protected volumes (INSETU_PROTECTED_VOLUMES), for every workspace, not...
│   │   │   ├── def pending_dir()   # <control dir>/pending_changes/, one JSON record per pending change.
│   │   │   ├── def last_good_dir() # <control dir>/recovery/last_good/: the most recent version of each recovery file that passed its smoke test.
│   │   │   ├── def recovery_kind(filepath, workspace_id, is_absolute) # 'cli', 'lifeboat' or 'credentials' for a protected recovery file, else None: another protected path, or a file of that name that is really i...
│   │   │   ├── def smoke_test(kind, workspace_id, filepath, content, ...) # Checks a version of a recovery file in a subprocess, in an empty temporary directory.
│   │   │   ├── def content_hash(content) # The hash a person confirms: SHA-256 of the UTF-8 text, or DELETE for a delete.
│   │   │   ├── def count_pending() # Number of pending protected changes, read from disk without waiting for queued writes.
│   │   │   ├── def would_refuse(workspace_id, operations) # Determines if proposed protected changes are refused due to workspace constraints or pending operation limits.
│   │   │   ├── def handle_protected_write(request) # The kernel's protected-write handler: either applies editor saves or stages changes for confirmation.
│   │   │   ├── def save_from_ui_tool(workspace_id, filepath, content, source, ...) # UI-originated write from a trusted extension; audits the extension as the source.
│   │   │   ├── def save_from_ui_tool_or_raise(workspace_id, filepath, content, source, ...) # Writes a protected file on UI origin via save_from_ui_tool, raising RuntimeError if held or refused.
│   │   │   ├── def save_from_editor(workspace_id, filepath, content, is_absolute) # A person's own save from the Files editor: written at once, behind the smoke test and the last-good copy.
│   │   │   ├── def propose(workspace_id, filepath, content, is_absolute, ...) # Stages a change to a protected file for later manual confirmation.
│   │   │   ├── def propose_patch(workspace_id, filepath, patch, origin, ...) # Stages a patch by its own text, whether or not it fits the file; the answer is the one every waiting change gets.
│   │   │   ├── def list_pending()  # Retrieves all pending protected changes, including their current state and staleness relative to the proposal.
│   │   │   ├── def confirm(change_id, result_hash) # Finalizes a pending protected change if hashes match and the file state has not drifted.
│   │   │   └── def discard(change_id) # Drops a pending protected file change record without applying the modification.
│   │   ├── remote/                 # Remote access: Tailscale identity verification, Serve binding, and trusted hostnames.
│   │   │   ├── __init__.py         # Module initialization.
│   │   │   └── engine_remote.py    # Verifies remote devices with tailscale whois, binds Tailscale Serve, and registers trusted hosts.
│   │   │       ├── def tailscale_whois(ip) # Resolves a tailnet address to {'login', 'tags', 'node'} via `tailscale whois --json`.
│   │   │       ├── def tailscale_owner_login() # Returns the login that owns this machine's tailscaled (None for tagged machines or when unavailable).
│   │   │       ├── def reset_identity_caches() # Test harness contract: clears WHOIS and owner caches.
│   │   │       ├── def tailscale_identity_handshake(request, peer, client_ip, config, **kwargs) # Route B provider: authenticates a remote device by its verified Tailscale login.
│   │   │       ├── def migrate_legacy_tailscale_settings() # Copies daemon settings saved by the retired 'tailscale' extension into the 'remote' block once.
│   │   │       ├── def register_configured_hosts() # Registers operator-configured hostnames (comma-separated 'allowed_hosts' setting) with the Host gate.
│   │   │       ├── def init_remote_access(**kwargs) # Boot hook: migrates legacy Tailscale settings and registers configured hostnames.
│   │   │       ├── def set_tailscale_https_serve(port, enable) # Binds or releases 'tailscale serve --https=<port>' for a loopback dev server.
│   │   │       ├── def auto_bind_on_workspace_boot(ctx, workspace_id, **kwargs) # Tenant Boot Hook: Evaluates auto-bind preference off-thread when the workspace mounts.
│   │   │       ├── class TailscaleBindPayload(TypedDict) # Request schema for configuring Tailscale HTTPS serve bindings.
│   │   │       └── def api_bind_tailscale(ctx) # Manually triggers 'tailscale serve' to expose the local inSetu port to the Tailnet.
│   │   ├── sdk/                    # Developer SDK namespace.
│   │   │   └── __init__.py         # Module initialization.
│   │   │       ├── def validate_session_id(raw_sid) # Validates an optional session_id by format only (empty/None or 1-128 chars of [A-Za-z0-9_-]).
│   │   │       ├── def reset_kernel_state(**kwargs) # Resets the kernel, closes cached connections, and clears extension workspace mounts to allow re-initialization.
│   │   │       ├── def register_state_reset(reset) # Has reset_kernel_state also run a core module's own reset (state kept outside akasa), called at its import.
│   │   │       ├── def mount_declared_volume(workspace_id, scheme, volume) # Mounts volume via its owning InSetuExtension if declared, preserving TemplateOverlayVFSDriver.
│   │   │       ├── class TemplateOverlayVFSDriver(DefaultVFSDriver) # Unified Tier 2 Template Overlay VFS Driver for ctx://prompts and ctx://routines: - Routes ctx://<vol>/.templates/user/...
│   │   │       ├── class InSetuContext(_BaseExtensionContext) # Workbench Extension Context with dual-root Manifest, RAG compilation, and Frontmatter helpers.
│   │   │       ├── def get_mountable_data_domains() # Returns options for all registered extensions that own a 'data'-tier VFS volume, plus the '*' wildcard.
│   │   │       ├── def resolve_external_dependency_spec(dep_str) # Normalizes an external dependency declaration into (import_specifier, pypi_package_name).
│   │   │       ├── class InSetuExtension(AkasaExtension) # Tier 2 workbench Blueprint wrapper supporting VFS volume mounts, dependency contracts, and context injection.
│   │   │       ├── def is_routine_banned_capability(action) # Whether a declarative routine's `exec` step may not call `action`: the same answer MCP gets, since a routine may call what a machine may cal...
│   │   │       └── def is_read_only_safe_capability(action) # Whether read-only ('ask') mode may call `action`: declared risk="read" (or listed below), and machine-callable.
│   │   ├── session_writes.py       # Read-only is the session's (Decisions 12-18 Q1): the session's read-only set, the write session a person's turn opens, and the one check eve...
│   │   │   ├── class SessionWriteRefused(AuthorityRefusal) # A machine write the session rule refuses: a read-only file of its session, or a workspace file with no session.
│   │   │   ├── class UpkeepHeld(SessionWriteRefused) # The host's upkeep refused because a session's read-only set holds files it would write (`held`).
│   │   │   ├── def session_turn(turn_id) # Runs a turn's work as that turn: the sets it registers are its own, so another turn's end leaves them alone.
│   │   │   ├── def register_session_readonly(workspace_id, session_id, uris) # Registers a session's read-only URIs to the current turn, establishing a lease for held file lookups.
│   │   │   ├── def unregister_session_readonly(workspace_id, session_id, turn) # Releases a session's read-only lease when the associated turn finishes or the session closes.
│   │   │   ├── def resume_session_lease(workspace_id, session_id, idle_minutes, turn) # Renews or re-takes a session lease at the start of a turn, returning files that changed while paused.
│   │   │   ├── def turn_lease(workspace_id, session_id) # Context manager that carries a session's lease across a turn's submit and execution.
│   │   │   ├── def session_lease_id(workspace_id, session_id) # The lease instance the session's set is held under ("" when it has none).
│   │   │   ├── def readonly_sets(workspace_id) # Every live read-only set of the workspace's sessions.
│   │   │   ├── def holds(workspace_id, ident) # Whether any live read-only set of the workspace holds the identity (the file, or a folder over it).
│   │   │   ├── def session_readonly(workspace_id, session_id) # A session's live read-only URIs, or None when it has none (never registered, or its lease ended).
│   │   │   ├── def open_write_session(session_id) # Opens a human-originated write session, carrying the lease so all started work holds the session.
│   │   │   ├── def current_write_session() # The write session open in this frame, or "".
│   │   │   ├── def session_write_refusal(workspace_id, uris, origin) # Determines the write refusal message for a given set of URIs based on active session constraints.
│   │   │   ├── def authorize_session_write() # akasa's VFS write gate, as installed: akasa's configuration gate first, then the session rule on the identity of every path the write touche...
│   │   │   ├── def install()       # Makes this module the kernel's policy for protected writes.
│   │   │   └── def uninstall()     # Puts back akasa's own gate (for tests that install the rule and must leave the process as they found it).
│   │   ├── step_timer.py           # A small timer that records how long each named step of a request took, so a slow response can report which part was slow.
│   │   │   └── class StepTimer     # Records how long each step took, in milliseconds, measured from the previous mark (or from creation).
│   │   ├── system/                 # System lifecycle, settings, and recovery controllers.
│   │   │   ├── api.js              # Centralized API fetch wrapper and token injector.
│   │   │   │   └── class SSEPipeline # Manages a real-time SSE telemetry stream, reconciling outbox mutations and dispatching VFS update events.
│   │   │   ├── app_update.js       # Update app and Reset app (#151): ask the server before touching the offline copy, and replace it only with a complete new one.
│   │   │   │   ├── function probeServer({ fetchImpl = (...args) => fetch...) # Whether insetu's own server answers right now.
│   │   │   │   ├── function fetchNewModuleAssets({ fetchImpl = (...args) => fetch...) # Fetches the module asset list from the server to ensure the offline app cache remains synchronized.
│   │   │   │   ├── function parseModuleAssets(html) # The INSETU_MODULE_ASSETS map in a page's HTML, or null.
│   │   │   │   ├── function moduleAssetsFromShell(html) # sutram's assetsFromShell hook: the boot modules the new page lists, so a new build's offline copy holds its own modules rather than the runn...
│   │   │   │   ├── function reportBootedBuild() # Tells the service worker this build started, which retires the previous build it kept as a fallback (sutram keeps a newly promoted build on...
│   │   │   │   ├── function updateApp({ probe = probeServer, buildShel...) # Probes the server, updates the offline app shell if successful, and triggers a fresh reload.
│   │   │   │   ├── function resetApp({ probe = probeServer, confirmFn...) # Reset app: asks first, then wipes only while the server answers, so the app can start again straight after.
│   │   │   │   └── function appShellMenuItems() # The gear menu's Update app and Reset app entries.
│   │   │   ├── blueprint.py        # Shared `system_bp` InSetuExtension blueprint and `SYSTEM_SETTINGS_SCHEMA` for the `insetu.core.system` package.
│   │   │   ├── cli_commands.py     # Modular CLI command implementations (init, daemon service, GUI, shortcuts).
│   │   │   │   ├── def handle_init(cwd, args) # Interactive and headless wizard for initializing an inSetu workspace and its base configuration.
│   │   │   │   ├── def handle_service(action, cwd) # Manages the background systemd daemon for inSetu.
│   │   │   │   ├── def scaffold_extension(ext_name, bundled) # Scaffolds a new extension from the default templates.
│   │   │   │   ├── def check_daemon_alive(port) # Pings localhost to check if an inSetu daemon is already running.
│   │   │   │   ├── def launch_gui(cwd) # Launches pywebview desktop shell, attaching to an active daemon or starting an embedded server.
│   │   │   │   ├── def create_desktop_shortcut(cwd) # Generates a native OS application shortcut for inSetu GUI.
│   │   │   │   ├── def rotate_session_token_cli(cwd) # `insetu auth rotate`: replaces the durable session token in <cwd>/.insetu/auth/ and prints the new one once.
│   │   │   │   ├── def handle_mcp_stdio(cwd, args) # MCP 2025-03-26 Stdio Bridge: Proxies JSON-RPC messages over stdin/stdout to the running HTTP daemon on 127.0.0.1:<port>, or executes headles...
│   │   │   │   └── def verify_audit_log_cli(cwd) # `insetu audit verify`: checks the protected-change audit log in <cwd>/.insetu/audit/ and prints what it found.
│   │   │   ├── components/         # Reusable Lit Web Components for the OS.
│   │   │   │   ├── ui_editor.js    # CodeMirror 6 markdown and frontmatter editor wrappers.
│   │   │   │   │   ├── function isMarkdownLinksEnabled() # Returns whether markdown-style link rendering is active in the editor.
│   │   │   │   │   ├── function setEditorLanguageManifest(languagesObj) # Replaces the language lookup tables with a manifest's languages (used by tests and hosts that preload it).
│   │   │   │   │   ├── function resolveEditorMode(filename) # Determines the editor syntax mode and markdown status based on file extension or exact name match.
│   │   │   │   │   ├── function getActiveEditorPath() # Identifies the currently focused file path by checking active columns, active elements, or open buffers.
│   │   │   │   │   ├── function getEditorContent() # Retrieves the text content of the currently active editor buffer.
│   │   │   │   │   ├── function setEditorContent(text) # Updates the content of the currently active editor buffer in the filesystem store.
│   │   │   │   │   ├── function insertTextAtCursor(textToInsert) # Dispatches an event to insert text into the active editor at the current cursor position.
│   │   │   │   │   ├── function insertLinkToEditor(path, name) # Generates a relative markdown link path and inserts it into the active editor buffer.
│   │   │   │   │   ├── function resolveEditorLinkTarget(rawHref, currentFileUri = null) # Parses an href string to determine its target VFS path or external URL.
│   │   │   │   │   ├── function openEditorLinkTarget(rawHref, currentFileUri = null) # Navigates to an internal VFS file or opens an external URL from an editor link.
│   │   │   │   │   ├── function vendorizeEditorLanguage(lang) # Fetches external configuration for a specific editor language mode via the API.
│   │   │   │   │   ├── function canUseMultiWindowPopout() # Checks if the layout manager supports independent window popouts.
│   │   │   │   │   ├── function focusActivePopout(filepath) # Attempts to focus an existing independent popout window for a given file path.
│   │   │   │   │   ├── function clearActivePopout(filepath, workspaceId = null) # Closes an active popout window associated with a specific file path.
│   │   │   │   │   ├── function popoutProjection(filepath) # Moves a file projection into an independent popout window.
│   │   │   │   │   ├── function dockInProjection(filepath = null) # Returns a popped-out file projection back into the main editor layout.
│   │   │   │   │   ├── class InSetuProjectionWindowControls # Provides controls for managing independent projection windows within the InSetu UI.
│   │   │   │   │   └── class InSetuMarkdownEditor # Standard editor component configured for markdown-heavy workflows and frontmatter support.
│   │   │   │   ├── ui_file_tree.js # Recursive file tree browser with fuzzy search.
│   │   │   │   │   ├── function buildUriFileTree(uris, rootScope = '') # Transforms a flat list of URIs into a hierarchical tree structure for file browser navigation.
│   │   │   │   │   └── class InSetuFileTree # Custom element displaying a navigable file tree with search, mutation tracking, and git status.
│   │   │   │   ├── ui_filter_pills.js # Repository and tag filtering arrays.
│   │   │   │   │   └── class InSetuRepoFilter # Reusable repository filter pill strip emitting repo-filter-changed events.
│   │   │   │   ├── ui_primitives.js # Base primitives like job trackers and loading spinners.
│   │   │   │   │   ├── class InSetuJobTracker # UI component that monitors background job progress and displays status, error, or completion messages.
│   │   │   │   │   ├── class InSetuRebootOverlay # Displays an overlay screen when the OS is in a rebooting state to prevent user interaction.
│   │   │   │   │   ├── class InSetConfigBanner # Displays system health and configuration warnings, including module quarantine reports.
│   │   │   │   │   ├── class InSetuQuarantinedSlotPlaceholder # Renders a warning UI in place of a module that failed to load and was quarantined.
│   │   │   │   │   ├── class InSetuProjectionWindowControls # Inherits standard projection window controls for use within the system UI.
│   │   │   │   │   ├── class InSetuHostDirPicker # Provides a file system browser interface for selecting directories from the host machine.
│   │   │   │   │   └── class InSetuConfirmModal # Declarative compact confirmation dialog modal backing window.inSetu.ui.confirmModal.
│   │   │   │   ├── ui_protected_changes.js # S8: the review window for pending changes to protected files (the CLI, the lifeboat, the credential store), one change at a time as a diff a...
│   │   │   │   │   ├── function hashReviewedContent(change) # S8: the review window for changes to protected files (the CLI, the lifeboat, the credential store).
│   │   │   │   │   ├── class InSetuProtectedChangesProjection # UI component for reviewing, stepping through, and acting upon pending changes to protected files.
│   │   │   │   │   └── function openProtectedChangesReview() # Opens the review window beside the current column.
│   │   │   │   ├── ui_schema_repeater.js # Declarative schema-driven repeater component and field condition/default helpers.
│   │   │   │   │   ├── function cascadeRepeaterIdRename(fullSchema = [], formData = {},...) # Propagates a renamed repeater item ID across dependent options_from and target_binding fields in formData.
│   │   │   │   │   └── class InSetuSchemaRepeater # Declarative repeater widget for array-of-object settings schemas with bounds, slug sync, and conditional sub-fields.
│   │   │   │   ├── ui_settings_actions.js # Settings action fields for every extension: a danger action asks first, and a reveal action's value goes to the clipboard through copyTextFr...
│   │   │   │   └── ui_system_settings.js # The 3-Tier Configuration Editor and Settings Hub.
│   │   │   │       └── class InSetuSystemSettings # Global header gear menu and unified 3-tier OS Settings Hub component.
│   │   │   ├── config_cascade.py   # New: the config-load cascade hook (mutate_workspace_config), moved out of engine_system.py to keep it under its ceiling; a settings or port...
│   │   │   │   └── def hydrate_and_migrate_cascade_settings(cfg, workspace_id, **kwargs) # Transparent 3-Tier Cascade Bridge: migrates legacy config to workspace settings and hydrates runtime cfg.
│   │   │   ├── engine_system.py    # System topology, deltas, and lifecycle REST endpoints.
│   │   │   │   ├── def vault_repeater_secrets_for_schema(ext_name, workspace_id) # Universal Repeater Secret Vaulting: Scans any registered settings schema for `type: 'repeater'` fields that contain `secure: True` subfields...
│   │   │   │   ├── def core_system_settings_updated(workspace_id, **kwargs) # Refreshes the environment when core system settings are modified.
│   │   │   │   ├── def provide_vfs_ignores(workspace_id, **kwargs) # Host application declaration of directories the VFS should never traverse natively.
│   │   │   │   ├── def api_system_openapi() # Phase 3 Tool Calling: Generates a real-time OpenAPI 3.0 specification from mounted SDK routes.
│   │   │   │   ├── class DeltasQueryPayload(TypedDict) # Defines the schema for querying system mutations since a specific timestamp.
│   │   │   │   ├── class SystemDeltasResponse(TypedDict) # Defines the response schema for retrieved system file mutations and module pipeline status.
│   │   │   │   ├── def api_system_deltas(ctx) # Returns real-time file mutation logs and background compilation state since a requested timestamp.
│   │   │   │   ├── class PipelineSubmitPayload(TypedDict) # Defines the payload for triggering compilation DAG sequences with optional full sweep flags.
│   │   │   │   ├── def api_system_pipeline_submit(ctx) # Dispatches compilation DAG sequences or reattaches to an active job via the Akasa orchestrator.
│   │   │   │   ├── def handle_config_pre_save(workspace_id, filepath, content, data, **kwargs) # Automatically initializes workspace repository templates when new repositories are defined.
│   │   │   │   ├── class DirectivesQueryPayload(TypedDict) # Request schema for querying four-tier directives for a target repository.
│   │   │   │   ├── class DirectivesAcceptPayload(TypedDict) # Request schema for accepting shared repository directives with content digest.
│   │   │   │   ├── class DirectivesRevokePayload(TypedDict) # Request schema for revoking acceptance of shared repository directives.
│   │   │   │   ├── class DirectivesSavePayload(TypedDict) # Request schema for human editor saving of a specific directive tier.
│   │   │   │   ├── def api_directives_get(ctx) # Returns the four directive tiers for a repository (or the first mounted repository when omitted).
│   │   │   │   ├── def api_directives_save(ctx) # Saves a directive tier document from the Settings Hub with EDITOR_SOURCE so UI saves write directly.
│   │   │   │   ├── def api_directives_accept(ctx) # Records a person's acceptance of `vfs://<repo>/.insetu-data/settings/agent.md` at the reviewed digest.
│   │   │   │   ├── def api_directives_revoke(ctx) # Revokes a person's acceptance of a repository's shared directives.
│   │   │   │   ├── def api_system_reboot(ctx) # Clean in-place process replacement to restart the OS daemon.
│   │   │   │   ├── class SystemConfigPayload(TypedDict) # Defines the schema for updating global workspace extensions and repository configurations.
│   │   │   │   ├── def api_system_config(ctx) # Retrieves or updates global workspace configurations and signals if a reboot is required.
│   │   │   │   ├── class TopologyResponse(TypedDict) # Defines the schema for workspace physical mapping, port allocations, and UI ordering data.
│   │   │   │   ├── def api_system_topology(ctx) # Provides the complete workspace environment map, including port settings and module quarantine status.
│   │   │   │   ├── class ManifestResponse(TypedDict) # Defines the schema for the combined VFS and context tree operational manifests.
│   │   │   │   ├── def api_system_manifest(ctx) # Returns the synchronized virtual file system and compiled context tree manifestations.
│   │   │   │   ├── class WorkspaceCreatePayload(TypedDict) # Defines the schema for provisioning new, isolated workspace instances.
│   │   │   │   ├── def api_create_workspace(ctx) # Provisions and bootstraps a new, isolated filesystem and configuration for a workspace.
│   │   │   │   ├── class WorkspaceDeletePayload(TypedDict) # Defines the schema for removing a workspace and its associated metadata.
│   │   │   │   ├── def api_delete_workspace(ctx) # Permanently deletes a workspace folder and tracking metadata if not actively in use.
│   │   │   │   ├── class JobStatusResponse(TypedDict) # Defines the schema for reporting the status and artifacts of asynchronous jobs.
│   │   │   │   ├── def api_job_status(ctx, job_id) # Polls the current execution status of an asynchronous background job by ID.
│   │   │   │   ├── class WorkspacesResponse(TypedDict) # Defines the response schema containing a registry of available workspaces.
│   │   │   │   ├── class WorkspacesSwitchPayload(TypedDict) # Payload defining the identifier of the target workspace for session switching.
│   │   │   │   ├── def api_workspaces(ctx) # Lists mounted tenant workspaces or triggers a workspace switch by validating the target ID.
│   │   │   │   ├── def api_system_config_test_bucketing(ctx) # Dry-runs sub-bucket regex and folder matching against a workspace repository configuration.
│   │   │   │   ├── class ListLocalResponse(TypedDict) # Response schema containing the current working directory and a list of available directories.
│   │   │   │   ├── def api_list_local_host_dirs(ctx) # Stateless directory explorer that reads absolute host paths for workspace mounts.
│   │   │   │   ├── def api_system_memory(ctx) # Endpoint to inspect backend memory usage or trigger garbage collection and memory trimming.
│   │   │   │   ├── def get_system_config(workspace_id) # Retrieves the unified system configuration, including available extensions, schemas, and metadata.
│   │   │   │   └── def save_system_config(workspace_id, payload) # Persists system configuration updates and triggers a global config mutation event.
│   │   │   ├── ext_manager.py      # Workspace extension (.insetu/extensions/) discovery, symlink/size validation, SHA-256 fingerprinting, and human approval helpers.
│   │   │   │   ├── def get_workspace_extension_reserved_names() # Names a workspace extension cannot take: every bundled extension and core module, plus config, sdk, languages.
│   │   │   │   ├── def get_workspace_extensions_root() # The one folder workspace extensions load from: .insetu/extensions/ under the default workspace root.
│   │   │   │   ├── def snapshot_workspace_extension(ext_dir, with_contents) # Hashes every file of one workspace extension.
│   │   │   │   ├── def current_workspace_extension_fingerprint(ext_dir) # The extension's fingerprint now, rehashed only when a file's size or mtime changed (for per-request checks).
│   │   │   │   ├── def get_workspace_extension_approvals() # Approved workspace extensions from the attestation store: {name: {"fingerprint", "files", "approved_at"}}.
│   │   │   │   ├── def approve_workspace_extension(name, snapshot) # Records a person's approval of one extension's exact files in the attestation store; refused to machine origins.
│   │   │   │   ├── def revoke_workspace_extension(name) # Removes a person's approval for one extension; it stops loading at the next restart.
│   │   │   │   ├── def describe_workspace_extension(name, snapshot, approval, reserved) # Status of one workspace extension for the review screen: approved, changed, unapproved, or invalid.
│   │   │   │   ├── def scan_workspace_extensions(reserved_names, with_contents) # Scans workspace extensions, validating status and fingerprinting content for approved extensions.
│   │   │   │   ├── def enabling_requires_restart(ext_name, workspace_id) # True when ext_name is not yet enabled in workspace_id and its extension declares enable_requires_restart.
│   │   │   │   ├── class ExtensionInstallDepsPayload(TypedDict) # Request payload naming the extension whose declared Python dependencies should be installed.
│   │   │   │   ├── class WorkspaceExtensionApprovePayload(TypedDict) # Request payload naming a workspace extension and the SHA-256 fingerprint the person reviewed.
│   │   │   │   ├── class WorkspaceExtensionRevokePayload(TypedDict) # Request payload naming a workspace extension whose approval should be revoked.
│   │   │   │   ├── def api_system_install_extension_deps(ctx) # Dispatches a background job to install whitelisted PyPI dependencies for an extension.
│   │   │   │   ├── def api_workspace_extensions(ctx) # Lists .insetu/extensions/ folders with approval status, changed files and whether each is running.
│   │   │   │   ├── def api_workspace_extension_approve(ctx) # Approves the files a person reviewed: the fingerprint they saw must still match the folder, or nothing is approved.
│   │   │   │   └── def api_workspace_extension_revoke(ctx) # Human-only: removes a workspace extension's approval; it stops loading at the next restart.
│   │   │   ├── insetu_element.js   # Base Web Component class providing tenant workspace hydration, scoped API client access, and ecosystem filtering.
│   │   │   │   └── class InSetuElement # Base Web Component class for inSetu core views and extensions with tenant-scoped API, store, and ecosystem bindings.
│   │   │   ├── insetu_sdk.js       # The InSetuElement base class and Zustand store factory.
│   │   │   │   ├── function extractTemplateVariables(text, options = {}) # Parses a string for template variables using reserved macros and prefixes.
│   │   │   │   ├── function interpolateTemplateVariables(text, values = {}, options = {}) # Replaces template variables in a string with provided values using defined reservations.
│   │   │   │   ├── function cleanCodeArtifacts(text) # Sanitizes strings by removing internal macros, cite markers, and legacy code artifacts.
│   │   │   │   ├── function createExtensionStore(name, initialState, persistenceS...) # Factory function to initialize a persisted extension store within the global inSetu state.
│   │   │   │   ├── function createIsolatedSlice(store, sliceKey) # Creates a scoped get/set interface for a specific slice within a Zustand store.
│   │   │   │   ├── function toggleRepoInPinSet(currentSetOrArray, repoId, expli...) # Pure SSOT state transition for 'ALL' vs.
│   │   │   │   ├── function ensureDefaultWorkspaceLayout({ hasExplicitHashTarget = false...) # Seeds the default 3-column workspace layout (Col 1: Prompts [active] + Files, Col 2: Gather, Col 3: Yomama, mobileViewport: 1, focusedColumn...
│   │   │   │   ├── function copyToClipboard(text) # Preserve clipboard API bindings
│   │   │   │   ├── function copyRawText(text, successMsg = "✅ Copied!") # Utility to copy text to the system clipboard with UI status feedback.
│   │   │   │   ├── function copyTextFromPromise(textOrPromiseFactory) # Writes text from a synchronous string or asynchronous Promise/factory to the clipboard.
│   │   │   │   └── function openSlot(slotId) # Resolves a layout slot's pinned or preferred column and navigates to it via hash routing.
│   │   │   ├── legacy.py           # Self-healing database recovery and legacy sandbox migration.
│   │   │   │   ├── def report_migration_failure(source, workspace_id, what, exc) # A migration write that didn't land: to the logger (stderr, never the MCP stdio channel) and to system_error, with what failed and the messag...
│   │   │   │   ├── def move_tree_contents(src_dir, dst_dir) # Recursively merges files from src_dir into dst_dir and removes empty source directories.
│   │   │   │   ├── def split_system_json(**kwargs) # Delegates legacy system.json splitting (into host.json and workspaces.json) to the Akasa kernel.
│   │   │   │   └── def migrate_physical_sandboxes(**kwargs) # Domain-agnostic kernel migration: consolidates SQLite databases into .insetu/cache/db/ and heals .gitignore.
│   │   │   ├── manifest_sync.js    # Decentralized VFS/CTX manifest delta synchronization and background IndexedDB cache warming queue.
│   │   │   │   ├── function importModuleWithRetry(url, importer = (u) => import(u)...) # Imports a frontend ES module with bounded backoff retries on transient network fetch errors.
│   │   │   │   ├── function classifyBootModuleFailure(url, err, fetchImpl = fetch) # Distinguishes transient network/offline drops from SyntaxError or 404 faults via a HEAD probe.
│   │   │   │   ├── function collectOfflineBootModuleUrls(fallbackScripts = [], moduleAsse...) # Collects critical URLs for offline bootstrapping by filtering core modules, active extensions, and assets.
│   │   │   │   └── function checkManifestVersion() # --- DECENTRALIZED MANIFEST SYNC & KERNEL HEARTBEAT ---
│   │   │   ├── memory_profiler.py  # Process memory telemetry, garbage collection object profiling, and tracemalloc snapshot helpers.
│   │   │   │   └── def collect_process_memory_telemetry(action) # Inspects backend RAM usage, internal caches, top Python object types, and optionally triggers GC/malloc_trim or tracemalloc.
│   │   │   ├── openapi.py          # OpenAPI 3.0 specification builder for mounted Akasa and inSetu extension routes.
│   │   │   │   └── def build_system_openapi_spec(app) # Generates a real-time OpenAPI 3.0 specification dictionary from mounted SDK routes on `app`.
│   │   │   ├── outbox_sync.js      # When the offline outbox is sent (audit S2): after reconnecting and whenever the app is online with edits queued.
│   │   │   │   ├── function rebaseKeptSave(keptBody, sentBody, response) # sutram's rebaseKeptRow hook for fs/save: a kept save starts from what landed, never overwriting a server merge.
│   │   │   │   ├── function fileEffect(path, body) # 'move', 'new' (a new file) or 'delete' for a request that does that to files, else null.
│   │   │   │   ├── function keepDeletesBehindRefusedMoves(send, { getQueued, onRefused }) # Wraps the drain's sender.
│   │   │   │   ├── function holdDeletesBehindWaitingMoves(send, { isCutOff, getQueued, enq...) # Wraps the sending of a request at once.
│   │   │   │   └── function createOutboxSync({ getState, setState, activeWork...) # Returns attemptReconciliation(): call it on the browser's online event and on every maintenance tick.
│   │   │   ├── protected_routes.py # The human-only routes for pending protected changes (list, confirm, discard), split out of engine_system.py.
│   │   │   │   ├── class ProtectedChangeConfirmPayload(TypedDict) # change_id and the result_hash of the content the person reviewed.
│   │   │   │   ├── class ProtectedChangeDiscardPayload(TypedDict) # change_id of the change to drop.
│   │   │   │   ├── def api_protected_pending(ctx) # Lists protected-file changes waiting for a person's confirmation (S8).
│   │   │   │   ├── def api_protected_confirm(ctx) # Human-only: writes a pending protected change the person reviewed (S8).
│   │   │   │   ├── def api_protected_discard(ctx) # Human-only: drops a pending protected change (S8).
│   │   │   │   ├── def check_audit_log_at_boot(**kwargs) # Checks the audit log once at boot, keeps the result for the boot state, and logs a failed check.
│   │   │   │   └── def audit_boot_check_task(ctx, generation) # Background worker running protected_audit.run_boot_check(generation).
│   │   │   ├── security_io.py      # Child process environment sanitization, outbound HTTP SSRF/byte-cap guard, command attestations, and repeater secret vaulting.
│   │   │   │   ├── def collect_workspace_secrets(ctx) # Collects decrypted secrets from workspace and daemon-scope vault files for outbound telemetry scrubbing.
│   │   │   │   ├── def stored_secrets(ctx) # Every value whose presence makes a file one that holds a secret of insetu's: the session tokens and what `collect_workspace_secrets` lists.
│   │   │   │   ├── def scrub_part(before, part, after, secret_values) # `part` as it reads in the scrubbed whole, given the text on both sides of it: a secret that starts in it is one marker, and nothing is left...
│   │   │   │   ├── def scrub_outbound_secrets(text, secret_values) # Scrubs insetu's own secrets from strings: stored values, their Fernet ciphertext and boot tokens (S5, S9).
│   │   │   │   ├── def blank_markers(scrubbed) # A scrubbed text with spaces, just as many, for each marker: what a search may count.
│   │   │   │   ├── def secret_scrubber(ctx) # Scrubs what goes to a model, or comes back from a failed call: a text, or every text in a list or dict.
│   │   │   │   ├── def find_in_document(ctx, find, filepath, content, ...) # `find(filepath, content, name)`, a lookup in a file by name.
│   │   │   │   ├── def holds_marker(text) # Whether a text has one of the scrub's markers in it.
│   │   │   │   ├── def markers_over_secrets(ctx, before, after) # {file: why} for a write that would put a scrub's marker where the secret it stands for is now.
│   │   │   │   ├── def get_approved_commands(workspace_id) # Returns the approved command signatures for workspace_id from host.json (P5).
│   │   │   │   ├── def approve_command(workspace_id, kind, repo, command) # Records a person's approval of one exact command of a kind ('test', 'preview') for a repository.
│   │   │   │   ├── def is_command_approved(workspace_id, kind, repo, command) # True only when the attestation store holds a person's approval of this exact command of this kind for this repository.
│   │   │   │   ├── def is_secret_env_name(name) # True for environment variable names that look like credentials (API keys, tokens, passwords, SSH_AUTH_SOCK).
│   │   │   │   ├── def get_child_env_passthrough(workspace_id, repo) # The credential-like variable names a person allowed through to this repository's processes.
│   │   │   │   ├── def child_env(purpose, workspace_id, repo, extra) # Builds the environment for a child process.
│   │   │   │   ├── class FetchRefused(Exception) # A URL was refused before or during the fetch: wrong scheme, a non-public address, or a body over the cap.
│   │   │   │   ├── class FetchHTTPError(Exception) # The server answered with an HTTP error status.
│   │   │   │   ├── class FetchResult # A completed fetch: final URL after redirects, status, headers and the decoded (decompressed) body.
│   │   │   │   ├── def open_fetch_stream(url) # POSTs to an endpoint a person configured (it may be private) and returns the open response, for a reply that is read as it arrives.
│   │   │   │   └── def fetch_url(url) # The one way insetu makes an outbound HTTP request (S4) with security, byte, and redirect constraints.
│   │   │   ├── store.js            # [Zustand Unified Data Flow (UDF) Store]
│   │   │   ├── system.js           # System settings UI, SSE pipeline listeners, and recovery triggers.
│   │   │   │   ├── function bootServiceWorker() # Registers and configures the service worker for background caching and offline operational state.
│   │   │   │   ├── function autoWireSettingsSchemas() # Registers extension-defined settings schemas into the global configuration registry.
│   │   │   │   ├── function bootExtensions() # Asynchronously loads extension batches and core components, managing retries and module quarantine.
│   │   │   │   ├── function updateBootProgress(statusMsg, { final = false } = {}) # Every module that registers counts as a step and the total is an estimate, so the bar stops at 95% until the boot is really done: 100% means...
│   │   │   │   ├── function executeSecurityHandshake() # Performs authentication or recovery to a backend, falling back to offline mode if the daemon is unreachable.
│   │   │   │   ├── function executeBootSequence(options = {}) # Coordinates the full system boot process, including UI setup, workspace initialization, and middleware registration.
│   │   │   │   ├── function executeWorkspaceSwap(key, title = null, targetHash =...) # Transitions the application session to a specified workspace.
│   │   │   │   ├── function loadWorkspaces() # Fetches and synchronizes the list of available workspaces from the backend into local state.
│   │   │   │   ├── function updateRefreshText() # Updates the UI timer text indicating how long ago the system data was last refreshed.
│   │   │   │   ├── function setGlobalStatus(msg, timeout = 3000, isError = f...) # Dispatches a global system status notification to the UI and internal event listeners.
│   │   │   │   ├── function setSyncStatus(state) # Broadcasts current synchronization state via events to the app shell.
│   │   │   │   ├── function executeWorkspaceMutation(path, payload, options = {}) # Executes a state-mutating API call, handles error reporting, and broadcasts resulting VFS changes.
│   │   │   │   ├── function simulatePanic() # Triggers a server-side crash for recovery testing while persisting the session token across reloads.
│   │   │   │   └── function performSoftRefresh(targetWs = null, targetHash = null) # Reloads the current workspace or transitions to a new one via the SessionOrchestrator.
│   │   │   ├── types.js            # Root JSDoc type definitions entry point.
│   │   │   ├── uri.js              # Canonical URI and structural bucket address value objects for the inSetu frontend.
│   │   │   │   ├── class BucketAddress # Immutable value object representing a canonical structural bucket address.
│   │   │   │   └── class InSetuURI # Lexical URI parser and manipulator enforcing canonical scheme:// prefixes across vfs://, ctx://, and ws:// paths.
│   │   │   └── watchdog.py         # Out-of-band filesystem observer and deterministic content-addressed VFS echo filter.
│   │   │       ├── def start_filesystem_observer(**kwargs) # Initializes a unified Watchdog observer for all active workspaces.
│   │   │       └── def stop_filesystem_observer(**kwargs) # Gracefully halts the background filesystem observer thread upon system shutdown.
│   │   ├── testing/                # Unified background test runner domain for inSetu.
│   │   │   ├── __init__.py         # Package marker for insetu.core.testing (the unified background test runner domain).
│   │   │   ├── engine_testing.py   # Tier 2 Core Testing Engine: background test runs, approvals, offset log streaming, and baseline pinning on a JUnit XML contract.
│   │   │   │   ├── class RunPayload(TypedDict) # Request schema for starting or requesting a test run.
│   │   │   │   ├── class ApprovePayload(TypedDict) # Request schema for a person approving a repository test command template.
│   │   │   │   ├── class RunIdPayload(TypedDict) # Request schema naming a single test run_id for stop or pin actions.
│   │   │   │   ├── class PinPayload(RunIdPayload) # Request schema for explicit boolean pinning/unpinning of a test run.
│   │   │   │   ├── def api_testing_run(ctx) # Starts a new test run, or a requested run by id, for the repositories it names (human origins only).
│   │   │   │   ├── def api_testing_request(ctx) # Creates a test run record for later execution by agents, routines, or MCP, without immediate process start.
│   │   │   │   ├── def api_testing_approve(ctx) # Records a person's approval of a repository test command template and protects its entry script.
│   │   │   │   ├── def api_testing_commands(ctx) # Lists a repository's declared test commands (its testing profiles) and whether each is approved.
│   │   │   │   ├── def api_testing_stop(ctx) # Stops a running test job and kills its process tree (human origins only).
│   │   │   │   ├── def api_testing_runs(ctx) # Lists test run records with hydrated status and metadata, filtering by repository and session.
│   │   │   │   ├── def api_testing_run_detail(ctx, run_id) # Returns hydrated detail for a single test run.
│   │   │   │   ├── def api_testing_run_log(ctx, run_id) # Streams a test run's output log as a byte range.
│   │   │   │   ├── def api_testing_pin(ctx) # Pins or unpins a test run, moving artifacts to the persistent ctx://test_runs/ namespace.
│   │   │   │   ├── def api_testing_compare(ctx) # Compares a test run against an explicit baseline, else the pinned or last full working_tree run of the same profile.
│   │   │   │   └── def api_testing_run_text(ctx, run_id) # Returns the copy-ready text summary for a test run.
│   │   │   ├── run_ledger.py       # Single SQL writer and reader for test_runs in testing.db with unpinned run retention sweeping.
│   │   │   │   ├── def insert_run_record(ctx, record) # Inserts a new test_runs row into testing.db.
│   │   │   │   ├── def update_run_record(ctx, run_id, fields) # Updates allowed columns on a test_runs row in testing.db.
│   │   │   │   ├── def get_run_record(ctx, run_id) # Reads a single test_runs row by run_id.
│   │   │   │   ├── def delete_run_records(ctx, run_ids) # Deletes test_runs rows by run_id (used for rollback on failed grouped testing.request creation).
│   │   │   │   ├── def list_run_records(ctx, repo, limit, session_id, ...) # Lists test_runs rows ordered by creation or finish time, filtering by repository, command, session, or recency.
│   │   │   │   └── def sweep_old_unpinned_runs(ctx, repo, keep) # Keeps the newest finished unpinned runs per repo and command and deletes ctx://test_runs/ copies before dropping rows.
│   │   │   ├── runner.py           # Core test runner logic: declared command templates, selection validation, scratch patch execution, and JUnit XML comparison.
│   │   │   │   ├── def read_bounded_via_gate(path, workspace_id, max_total_bytes) # Reads a file in chunks via read_file_range, returning content and a truncation status if over the limit.
│   │   │   │   ├── def read_tail_via_gate(path, workspace_id, scrub, tail_bytes) # Reads and scrubs the tail of a log file, ensuring no partial secrets are exposed by multi-line windowing.
│   │   │   │   ├── def read_scrubbed_range(path, workspace_id, offset, max_bytes, ...) # read_file_range's answer, scrubbed as a part of the whole log: the text around it is read too, so a secret that a read's first or last byte...
│   │   │   │   ├── def register_attested_test_scripts(workspace_id) # Re-registers approved test command entry scripts as protected VFS targets on boot.
│   │   │   │   ├── def extract_patch_repos(patch_text, sister_repos) # D2: Extracts target repositories from patch FILE headers, refusing ctx://-only or non-sister repos.
│   │   │   │   ├── def load_repo_test_commands(ctx, repo) # Loads shared and local .insetu-data/settings/testing.md command declarations, marking which tier each came from.
│   │   │   │   ├── def describe_repo_test_commands(ctx, repo) # The repository's declared commands as the Tests tab's picker shows them: approved, takes a selection, local tier.
│   │   │   │   ├── def resolve_requested_repos(data, target, patch_text, sister) # Which repositories a run or request names: repos, repo, a patch's FILE headers, or the first sister repository.
│   │   │   │   ├── def validate_command_timeout(raw_timeout) # D2: timeout must be a positive integer, capped at MAX_RUN_TIMEOUT_SECONDS (an hour).
│   │   │   │   ├── def suggest_test_command(ctx, repo) # Suggests a default command template for an undeclared repo without approving or running it.
│   │   │   │   ├── def extract_entry_script_from_template(template, repo_root) # Returns the relative entry script path if a template invokes a local script (tokens[0], script arg, or python -m).
│   │   │   │   ├── def validate_selection(ctx, repo, selection) # Validates {tests} selection items against strict confinement, pytest test-file patterns, and known-id rules.
│   │   │   │   ├── def classify_run_result() # Classifies a test run outcome into TestDiagnosticSchema (single XML parse).
│   │   │   │   ├── def compare_runs(baseline_result, current_result) # Compares current run against baseline (newly_failing, fixed, still_failing, added, removed).
│   │   │   │   ├── def mark_expected_failures(current_result, expected_failures) # Marks expected failures as failed_as_expected, passed_unexpectedly, or failed_unexpectedly.
│   │   │   │   ├── def render_run_text(run_record, comparison, secret_values) # Renders a copy-ready text summary for a model: every failure, each message scrubbed and trimmed to its first lines.
│   │   │   │   └── def apply_patch_to_scratch(ctx, patch_text, repos, scratch_root) # Evaluates patch via bridge dry-run (no healing, no live writes) and materializes into a job-owned scratch copy that outlives the longest run.
│   │   │   ├── testing.js          # Tests tab component (<insetu-core-testing>) and declarative 'testing' ExtensionRegistry registration.
│   │   │   │   └── class InSetuCoreTesting # Tests tab view with repo/pinned/partial filters, a profile picker, approval prompt, and the selected run's comparison and log opened in place of its card.
│   │   │   ├── testing_card.js     # Declarative test_run entity actions, <insetu-test-run-card>, <insetu-testing-session-runs>, and <insetu-testing-bridge-runs> components.
│   │   │   │   ├── class InSetuTestRunCard # Polymorphic test_run card with surface-filtered actions, status marks, and shared live polling.
│   │   │   │   ├── class InSetuTestingSessionRuns # Inline session test run card list mounted in Agent Chat.
│   │   │   │   └── class InSetuTestingBridgeRuns # Inline patch and post-Apply test run card list mounted in the Yomama Bridge footer.
│   │   │   └── testing_store.js    # TestingStore state container, run polling coordinator, log follower, and card/comparison formatting helpers.
│   │   │       ├── function formatComparisonOneLiner(comparison) # Formats newly failing, fixed, and still failing counts into a single summary line.
│   │   │       └── function formatRunCardModel(run) # Projects a raw test_run record into card title, description, detail, intent, and status flags.
│   │   ├── thread_sites.py         # The one place that finds threads and timers in code, for the thread rule and the extension check.
│   │   │   └── def find_thread_sites(tree) # (node, enclosing function name, context kind) for every threading.Thread/Timer construction or subclass, aliases included ('import threading...
│   │   ├── topology/               # Central SSOT for logical workspace topologies.
│   │   │   ├── __init__.py         # Module initialization.
│   │   │   └── engine_topology.py  # Tracks the active layout of repositories and buckets, and resolves repository landmarks from core and extension-registered kinds.
│   │   │       ├── def is_conflict_artifact_path(path_or_uri) # True when a path or URI is an OCC fallback file (`*.conflict_<timestamp>.*`).
│   │   │       ├── def hook_topology_manifest_signatures(workspace_id, since_ts, **kwargs) # Yields lightweight repository signatures for the vfs domain, incorporating git_status counts.
│   │   │       ├── def api_topology_vfs_repo(ctx) # Surgically fetches the VFS bucket structure and git modification state for a specific repository.
│   │   │       ├── def force_topology_scan(workspace_id, target_repos, **kwargs) # Synchronously forces a full physical disk walk to rebuild the Topology Ledger.
│   │   │       ├── def hook_request_vfs_manifest(workspace_id, **kwargs) # Returns the vfs manifest derived directly from the topology ledger via raw tuple queries.
│   │   │       ├── def get_omniscient_workspace_files(workspace_id, allowed_repos) # Fast SQL replacement for the old os.walk bridge optimization.
│   │   │       ├── def get_topology_files_for_repo(workspace_id, repo_dir) # SSOT accessor returning canonical vfs://<repo>/<path> URIs from topology_ledger.
│   │   │       ├── def clamp_uris_to_topology(workspace_id, candidate_uris, expand_dirs, gather_only) # Clamps and optionally expands candidate URIs against topology_ledger.
│   │   │       ├── def broadcast_cross_workspace_mutations(mutations, workspace_id, **kwargs) # Phase 4 Event Bus Synchronization: Propagates mutations on shared domains to subscriber workspaces as virtual 'ws://' mutations for reactive...
│   │   │       ├── def buffer_topology_events(mutations, workspace_id, **kwargs) # Stage 1 Slew Limiter: Buffers high-velocity VFS mutations in RAM to absorb I/O load before processing.
│   │   │       ├── def reconcile_topology_on_config_mutated(workspace_id, **kwargs) # Reconciles topology_ledger for repositories whose sieve configuration changed (exts, ignores, mounts).
│   │   │       ├── def resolve_topology_buffer(workspace_id, writer_class) # Processes pending events in topology_event_buffer (only writer_class's rows when given; rows from before the column existed count as a machi...
│   │   │       ├── def mount_topology_volumes_dynamically(cfg, workspace_id, only_volume, **kwargs) # Dynamically remounts VFS volumes and projects repo-scoped offline_capable settings whenever configuration changes.
│   │   │       ├── def init_topology_on_boot(workspace_id, **kwargs) # Topology owns the boot sequence.
│   │   │       ├── def matches_gitignore_patterns(rel_path, patterns) # Evaluates a relative POSIX path against a list of .gitignore-style patterns.
│   │   │       ├── def is_file_tracked_by_sieve(rel_path, config, live_cfg, repo_dir) # Single Source of Truth (SSOT) Hierarchical VFS Sieve.
│   │   │       ├── def get_valid_workspace_files(repo_path, config, workspace_id) # Walks a physical repository directory and returns all files passing the Hierarchical VFS Sieve.
│   │   │       ├── def resolve_file_bucket(filepath, sub_buckets, repo_dir) # Maps a repo-relative filepath to its matching sub-bucket, _dropped sentinel, or Bucket 0 (main).
│   │   │       ├── def resolve_owning_workspaces(event_name, **kwargs) # Domain-aware spatial router for OS lifecycle events.
│   │   │       ├── class VerifyPlanTargetsPayload(TypedDict) # Request schema for verifying plan file targets against the workspace VFS.
│   │   │       ├── class TopologyOverviewResponse(TypedDict) # Defines the structure for repository layout and content statistics within the workspace.
│   │   │       ├── def api_topology_overview(ctx) # Compiles a lightweight structural overview of tracked repositories, sub-buckets, and CODE_INDEX.md headers.
│   │   │       ├── def api_topology_verify_plan_targets(ctx) # Verifies that vfs:// file targets referenced in an architectural plan exist or are marked as new files.
│   │   │       ├── def get_landmark_kinds(workspace_id) # Returns (kinds, notices): core landmark kinds followed by valid kinds that enabled extensions register.
│   │   │       ├── def read_repo_tier_settings(ctx, repo, ext_name) # Reads one extension's repository-tier settings, keeping only fields declared `authority: repo_content`.
│   │   │       ├── def resolve_repo_landmarks(ctx, repo) # Resolves where a repository keeps each landmark kind (standards, contracts, ADRs, tests, fitness suites, and kinds registered by extensions).
│   │   │       ├── def resolve_repo_code_index_uri(ctx, repo_dir, repo_cfg) # Resolves the canonical VFS URI for a repository's CODE_INDEX.md.
│   │   │       ├── def infer_target_repo(ctx, explicit_repo, candidate_uris) # Infers the target repository directory from an explicit repo name or a list of candidate URIs (such as `ctx://prompts/<repo>/...`, `vfs://<r...
│   │   │       ├── def build_sys_landmarks_context(ctx, repo_hint, candidate_uris, extra_inputs, ...) # Single Source of Truth builder for the `sys.*` template variable dictionary.
│   │   │       ├── def discover_constitution_files(ctx) # Returns the standards files to auto-pin (Tier 0) across mounted repositories, from each repository's landmarks.
│   │   │       ├── class TopologyLandmarksPayload(TypedDict) # Request schema for topology.landmarks: an optional repository name.
│   │   │       ├── def api_topology_landmarks(ctx) # Resolves repository landmarks for one repository (the first mounted one when none is named).
│   │   │       ├── class AuditUpkeepPayload(TypedDict) # Request schema for running a deterministic codebase upkeep audit.
│   │   │       ├── def api_topology_audit_upkeep(ctx) # Performs a read-only audit of documentation/symbol drift, god-objects, and test relevance.
│   │   │       ├── class CleanConflictsPayload(TypedDict) # Request schema for topology.clean_conflicts: the conflict files a person reviewed.
│   │   │       └── def api_topology_clean_conflicts(ctx) # Human-only: deletes the listed *.conflict_* files and refuses any other path.
│   │   ├── upkeep_stale.py         # Upkeep a session's read-only set holds: recorded as stale, rebuild pending (control folder, through the VFS), redone once released, never reported done; stands in for the write-rules model's stale list.
│   │   │   ├── def stale_entries(workspace_id) # The recorded entries, by identity URI.
│   │   │   ├── def is_stale(workspace_id, uri) # Whether a file's upkeep is pending.
│   │   │   ├── def upkeep_write(workspace_id, write, redo, uri) # Executes an upkeep write, recording it as stale if held by a read-only set or confirmation fails.
│   │   │   ├── def clear(workspace_id, uri) # The writer rebuilt the file: its entry is done.
│   │   │   ├── def release_due(workspace_id) # Runs the rebuild hook of every entry no read-only set holds any more (the entry stays until rebuilt).
│   │   │   └── def backgrounder_pass(workspace_id) # One pass of the upkeep backgrounder (about every minute): finds the workspace's leases that ended, which announces them and frees their sets...
│   │   └── utils_core.py           # [Workspace Physics & Universal Utils]
│   │       ├── def hook_vfs_resolve_path(filename, workspace_id, **kwargs) # Resolves a virtual file path to its actual physical location within a given workspace.
│   │       ├── class InSetuURI(AkasaURI) # Host application URI class enforcing strict canonical scheme:// prefixes for all internal operations, with explicit boundary parsing for ext...
│   │       ├── class BucketAddress # Immutable value object representing a canonical structural bucket address.
│   │       ├── def load_yaml_string(raw_yaml) # Centralized YAML string parser using the round-trip ruamel.yaml engine with safe fallback.
│   │       ├── def dump_yaml_string(yaml_data) # Centralized YAML string serializer using the round-trip ruamel.yaml engine with safe fallback.
│   │       ├── def parse_frontmatter(content) # Extracts and parses YAML frontmatter from document text, returning data, body, and the match object.
│   │       ├── def update_frontmatter(content, new_data) # Merges new metadata into existing YAML frontmatter and reconstructs the document body.
│   │       ├── def resolve_macro_includes(text, current_filepath, pattern, read_callback, ...) # Expands {{include_prompt: ...}} and optional {{include_prompt?: ...}} macros recursively (depth 5), with macro parameters.
│   │       ├── def resolve_context_var_path(path_expr, context, ctx) # Resolves a dotted variable reference ('sys.repo_title', 'global.mode', 'nodes.step.text', 'inputs.scope') against a routine or prompt contex...
│   │       ├── def interpolate_mustache_chain(template_str, context, ctx) # Single Source of Truth evaluator for `{{ var | sys.fallback | literal }}` placeholders across both standalone Prompt resolution (`prompts/re...
│   │       ├── def clean_date_str(val) # Safely normalizes varied date inputs into a standard ISO format.
│   │       ├── def get_earlier_date(d1, d2) # Safely compares and returns the earlier of two ISO timestamp strings.
│   │       ├── def parse_list_field(raw_val) # Safely parses comma-separated strings or JSON arrays into a standardized JSON string.
│   │       ├── def parse_string_enum(raw_val) # Safely parses and normalizes string enumerations (e.g., priority, sizes).
│   │       ├── def generate_text_chunks(blocks, chunk_limit) # Yields segments of concatenated text blocks constrained by a character limit.
│   │       ├── def evaluate_circuit_breaker(touched_count, total_count, threshold) # Determines if a processing task exceeds its threshold for modification.
│   │       ├── def extract_manifest_files(manifest_data, target_key, domain, exclude_types, ...) # Filters and retrieves file lists from a manifest based on specific keys, domains, and type constraints.
│   │       ├── def get_domain_cache_path(workspace_id, domain_name) # Resolves and ensures physical existence of .insetu/cache/<domain_name> for disposable compiled outputs.
│   │       ├── def get_domain_data_path(workspace_id, domain_name) # Resolves and ensures physical existence of .insetu/data/<domain_name> for sovereign workspace data.
│   │       ├── def get_safe_repo_id(repo_dir) # Converts a repository directory path into a standardized, filesystem-safe identifier.
│   │       ├── def truncate_filename(filename, max_len, ellipsis) # Standardized filename truncation for compact UI chrome and CLI displays.
│   │       ├── def vacuum_manifest_artifacts(ctx, domain_dir, expected_artifacts_set, exempt_abs_paths) # Centralized garbage collector for compiled context artifacts.
│   │       ├── def reconcile_and_vacuum_domain(ctx, domain_uri_prefix, manifest_deltas, domain_dir, ...) # Make-Before-Break Domain Reconciler: 1.
│   │       ├── def get_flattened_buckets(workspace_id, target_configs) # Backend SSOT helper for resolving flattened sub-buckets with defensive null-safety.
│   │       ├── def get_available_contexts(workspace_id, exclusion_flags, exclude_types, include_types) # Gathers eligible context files based on topology declarations and repository exclusion rules.
│   │       ├── class UnknownRepository(ValueError) # A name that isn't a configured repository (#142: no path under the workspace may pass for one).
│   │       ├── def get_repo_path(repo_dir, workspace_id) # SSOT for a configured repository's folder: its physical override, else its VFS path. Other names raise.
│   │       ├── def get_sister_repos(workspace_id) # Retrieves a list of all defined target repository directories for the workspace.
│   │       ├── def resolve_logical_path(path, workspace_id) # Maps logical URI paths to their physical filesystem paths using the workspace configuration.
│   │       ├── def hook_expand_selection(items, workspace_id, gather_only, **kwargs) # Expands workspace items or directory paths into a unique list of resolved file URIs.
│   │       ├── def find_path_candidates(query_path, workspace_id, allowed_repos, **kwargs) # Explicit, opt-in candidate finder for path disambiguation.
│   │       ├── def get_default_repo_template(repo_dir, title, domain, description, ...) # Generates a standard configuration template for a new repository.
│   │       ├── def normalize_repo_domains(target_repos, strip_empty_overrides) # SSOT normalizer for repository, sub-bucket, and meta_map domain strings.
│   │       ├── def heal_manifest_entry_domain(entry, target_repos, workspace_id) # Ensures entry['meta']['domain'] is never blank, inheriting from the parent repository domain when empty.
│   │       ├── def heal_sqlite_uri_column(conn, table, column, default_prefix) # Collision-safe SQLite URI column healer: removes duplicate unprefixed shadow rows before prepending default_prefix.
│   │       ├── def sanitize_workspace_config(cfg) # Cleans workspace configuration by removing metadata keys and normalizing repository and bucket structures.
│   │       ├── def get_repeater_secret(ext_name, workspace_id, repeater_id, item_id, ...) # SSOT reader for encrypted repeater item secrets stored in .insetu/secrets.json.
│   │       └── def set_repeater_secret(ext_name, workspace_id, repeater_id, item_id, ...) # Encrypts and saves repeater secrets, managing canonical and legacy keys in secrets.json.
│   ├── defaults/                   # Base templates for workspace scaffolding.
│   │   ├── .gitkeep                # Git folder retention.
│   │   ├── config_json.txt         # Default config.json template for new workspace scaffolding.
│   │   ├── engine_template_py.txt  # Boilerplate Python engine template for new extensions.
│   │   ├── ext_template_js.txt     # Boilerplate Lit component template for new extensions.
│   │   ├── gitignore.txt           # Base .gitignore to protect local SQLite DBs and secrets.
│   │   └── system_json.txt         # Default system.json template for daemon scaffolding.
│   ├── extensions/                 # Tier 3 Domain Extensions (Opt-in functionality).
│   │   ├── __init__.py             # Module initialization.
│   │   ├── citations/              # CSL-JSON Academic Reference Library.
│   │   │   ├── engine_citations.py # [Local CSL Reference Manager]
│   │   │   │   ├── def inject_citation_metadata(cfg, workspace_id, **kwargs) # Dynamically injects virtual UI metadata for citation payloads statelessly.
│   │   │   │   ├── def declare_citations_topology(ctx, target_repos, ledger_events, workspace_id, **kwargs) # Declares global and repo-scoped citation libraries to the Gather engine for centralized compilation.
│   │   │   │   ├── def get_metadata_index(ctx) # Leverages SQLite JSON1 C-extensions to calculate aggregates instantly, eliminating Python RAM caching.
│   │   │   │   ├── def get_citations(ctx) # Retrieves all stored academic citations with their associated attachment metadata.
│   │   │   │   ├── class AttachCitationPayload(TypedDict) # Schema for data attached to citation references.
│   │   │   │   ├── def attach_citation(ctx, csl_id) # Attaches files or metadata pointers to a specific citation ID.
│   │   │   │   ├── class SearchCitationsPayload(TypedDict) # Parameters for querying and filtering citation database entries.
│   │   │   │   ├── def search_global_citations(ctx) # Queries global academic catalogs for citations matching the criteria.
│   │   │   │   ├── class ImportCitationsPayload(TypedDict) # Defines the payload structure for bulk-importing bibliographic citations.
│   │   │   │   ├── def import_citations(ctx) # Imports an array of CSL-JSON citation objects into the global library, resolving conflicts based on the chosen strategy.
│   │   │   │   ├── class DeleteCitationPayload(TypedDict) # Payload structure for citation removal operations.
│   │   │   │   ├── def delete_citation(ctx, csl_id) # Permanently removes a citation record from the database and flushes the library update.
│   │   │   │   └── def inject_citation_middleware(text, workspace_id, **kwargs) # Parses text for [@id] macros and injects bibliography metadata into the document compiler.
│   │   │   └── ext_citations.js    # [Citations Manager UI & Store]
│   │   │       ├── class InSetuExtCitations # Manages a UI and state store for a citation library, supporting searching, importing, and filtering.
│   │   │       └── class InSetuExtCitationsModals # Provides modal interfaces for editing citation metadata, attaching files to citations, and importing entries.
│   │   ├── cronic/                 # Scheduled cron task management extension.
│   │   │   ├── __init__.py         # Module initialization.
│   │   │   ├── engine_cronic.py    # Cron scheduler and execution worker.
│   │   │   │   ├── def has_crontab() # Checks if the system has the 'crontab' command available.
│   │   │   │   ├── def validate_cron_schedule(schedule) # Returns why a schedule cannot go into a crontab, or None.
│   │   │   │   ├── def get_status(ctx) # Checks if the underlying OS environment supports crontab scheduling.
│   │   │   │   ├── def list_jobs(ctx) # Lists all configured cron jobs with their current execution status and script approval signatures.
│   │   │   │   ├── class CronicSchedulePayload(TypedDict) # Defines the structure for scheduling a new cron job.
│   │   │   │   ├── def schedule_job(ctx) # Schedules a script for periodic execution, requiring manual approval of its current content.
│   │   │   │   ├── class CronicTogglePayload(TypedDict) # Defines the payload for enabling or disabling a specific cron job.
│   │   │   │   ├── def toggle_job(ctx) # Enables or disables a scheduled job, re-verifying script approval upon re-enabling.
│   │   │   │   ├── class CronicApprovePayload(TypedDict) # Defines the payload for verifying and approving a script's execution via its SHA-256 hash.
│   │   │   │   ├── def approve_job(ctx) # Approves a job's script as listed on its card.
│   │   │   │   ├── class CronicIdPayload(TypedDict) # Defines a structure containing only a job identifier.
│   │   │   │   ├── def delete_job(ctx) # Permanently removes a job from the schedule and revokes its associated command attestation.
│   │   │   │   ├── def get_logs(ctx) # Retrieves the recent execution logs for a specified job ID.
│   │   │   │   ├── def run_now(ctx) # Manually dispatches a cronic job to run immediately in the background.
│   │   │   │   ├── def kill_job(ctx) # Terminates any currently running processes executing the specified cronic job script.
│   │   │   │   └── def cronic_workspace_boot(workspace_id, **kwargs) # Synchronizes the system crontab with the workspace's internal database during workspace startup.
│   │   │   ├── ext_cronic.js       # Cronic UI component and task store.
│   │   │   │   └── class InSetuExtCronic # Provides a UI to manage, view, and execute cron jobs with real-time log polling.
│   │   │   └── vendor.json         # Map of core third-party UI dependencies (Lit, CodeMirror).
│   │   ├── dev/                    # Developer Dashboard for bridge telemetry and thrashing.
│   │   │   ├── __init__.py         # Module initialization.
│   │   │   ├── dev_sql_and_memory.js # Extract `InSetuExtDevSql` and `InSetuExtDevMemory` into `dev_sql_and_memory.js` so `ext_dev.js` and `dev_sql_and_memory.js` both stay well u...
│   │   │   │   ├── class InSetuExtDevSql # Provides an interface to execute read-only SQL queries against workspace SQLite databases.
│   │   │   │   └── class InSetuExtDevMemory # Displays memory telemetry and provides manual tools to perform garbage collection and memory trimming.
│   │   │   ├── engine_dev.py       # Bridges and VFS performance logging.
│   │   │   │   ├── def record_dev_enabled_at_boot(ctx, workspace_id, **kwargs) # Runs only where dev is enabled at boot: the event bus skips extensions a workspace has not enabled.
│   │   │   │   ├── def log_vfs_telemetry(ctx, mutations, workspace_id, **kwargs) # Records VFS file operations into a telemetry database for monitoring performance and thrashing.
│   │   │   │   ├── def log_bridge_error(ctx, filepath, error_type, details, ...) # Logs errors occurring in file bridge operations to a dedicated error tracking database.
│   │   │   │   ├── def log_system_error(ctx, source, error_type, message, ...) # Records system-level exceptions and errors into a persistent database store.
│   │   │   │   ├── class CmdExecPayload(TypedDict) # Defines parameters for executing shell commands, including working directory and timeout.
│   │   │   │   ├── class CmdExecResponse(TypedDict) # Captures the output and exit status of a command execution request.
│   │   │   │   ├── def api_dev_exec(ctx) # Executes an arbitrary shell command within the workspace sandbox for testing and verification.
│   │   │   │   ├── def get_dev_metrics(ctx) # Retrieves recent VFS thrashing telemetry and recent bridge/system error logs for debugging.
│   │   │   │   ├── def list_sql_databases(ctx) # Lists all available SQLite databases within the tenant cache/db directory.
│   │   │   │   ├── class SqlQueryPayload(TypedDict) # Defines the payload for a SQL query execution request, specifying the target database.
│   │   │   │   ├── def execute_sql_query(ctx) # Executes read-only SQL queries against workspace databases while enforcing strict query-only mode.
│   │   │   │   ├── def get_backend_logs(ctx) # Retrieves the systemd journal logs for the background backend daemon.
│   │   │   │   ├── def download_boot_logs_worker(ctx) # Extracts current systemd logs for the service invocation and saves them as an ephemeral artifact.
│   │   │   │   ├── class ClientErrorPayload(TypedDict) # Defines the schema for reporting errors captured on the client side to the server.
│   │   │   │   ├── def api_dev_client_error(ctx) # Logs uncaught frontend JavaScript errors and rejections into the system error ledger.
│   │   │   │   ├── class DownloadLogsPayload(TypedDict) # A placeholder payload structure for triggering log download tasks.
│   │   │   │   ├── def api_download_logs(ctx) # Exports the current backend daemon invocation logs to a downloadable text file.
│   │   │   │   ├── def sweep_telemetry_worker(ctx) # Periodically prunes old file telemetry and system error logs to maintain database efficiency.
│   │   │   │   └── def init_dev_workers(ctx, workspace_id, **kwargs) # Registers and initializes background workers for maintenance tasks like telemetry sweeping.
│   │   │   └── ext_dev.js          # Dashboard UI for metrics display.
│   │   │       ├── class InSetuExtDevDash # Displays real-time development metrics, including file thrashing, bridge errors, and system errors.
│   │   │       └── class InSetuExtDevLogs # Provides an interface for viewing, filtering, and exporting backend and frontend logs.
│   │   ├── favorites/              # Pinned file and folder quick-access tray.
│   │   │   ├── engine_favorites.py # SQLite store for quick-access items.
│   │   │   │   ├── def list_favorites(ctx) # Lists all favorited files, folders, and resources.
│   │   │   │   ├── class FavoriteAddPayload(TypedDict) # Defines the required metadata for adding a new item to the favorites collection.
│   │   │   │   ├── def add_favorite(ctx) # Pins a new file or folder to the favorites bar.
│   │   │   │   ├── class FavoriteDeletePayload(TypedDict) # Payload structure for deleting a favorite item by identifier.
│   │   │   │   └── def delete_favorite(ctx, fav_id) # Removes a pinned item from the favorites bar.
│   │   │   └── ext_favorites.js    # UI tray and management for favorites.
│   │   │       ├── class InSetuFavLabel # UI component displaying the pin status of a target path as a label.
│   │   │       ├── class InSetuFavBtn # Button component that toggles pinning status of files or folders in the favorites store.
│   │   │       └── class InSetuExtFavorites # Management view for browsing, inspecting, and navigating to favorited file and folder nodes.
│   │   ├── format/                 # Pandoc document publishing and jsbeautifier formatting.
│   │   │   ├── engine_format.py    # [Document Compilation and formatting logic]
│   │   │   │   ├── class FormatCodePayload(TypedDict) # Payload containing the file path for triggering code formatting.
│   │   │   │   ├── def api_format_code(ctx) # Formats the specified source code file using standard beautifiers (e.g.
│   │   │   │   └── def run_formatter() # Normalizes JS file formatting using jsbeautifier based on ecosystem context manifest paths.
│   │   │   └── ext_format.js       # Formatting UI and publishing modals.
│   │   ├── freshdesk/              # Helpdesk integration for threaded B2B support tickets.
│   │   │   ├── engine_freshdesk.py # Helpdesk API interactions and thread logging.
│   │   │   │   ├── class FreshdeskTicketPayload(TypedDict) # Payload structure for identifying a specific Freshdesk support ticket.
│   │   │   │   ├── def resolve_freshdesk_ticket(ctx, ticket_id) # Marks a specific Freshdesk ticket as resolved.
│   │   │   │   ├── class FreshdeskReplyPayload(TypedDict) # Payload containing the content body for a Freshdesk ticket response.
│   │   │   │   ├── def post_freshdesk_reply(ctx, ticket_id) # Posts a reply to a specific Freshdesk ticket.
│   │   │   │   ├── def take_freshdesk_ticket(ctx, ticket_id) # Assigns the specified Freshdesk ticket to the current authenticated agent.
│   │   │   │   ├── def get_freshdesk_thread(ctx, ticket_id) # Returns the cached markdown thread for a specific ticket.
│   │   │   │   ├── def get_freshdesk_conversations(ctx, ticket_id) # Fetches the conversation thread for a specific ticket.
│   │   │   │   ├── def get_ignored_tickets(ctx) # Retrieves a list of ticket IDs that the user has chosen to ignore.
│   │   │   │   ├── def ignore_freshdesk_ticket(ctx, ticket_id) # Marks a specific ticket as ignored so it no longer appears in the UI.
│   │   │   │   ├── class FreshdeskFetchPayload(TypedDict) # Payload defining filters and pagination for retrieving lists of Freshdesk tickets.
│   │   │   │   └── def get_freshdesk_tickets(ctx) # Secure proxy endpoint using the asynchronous jobs ledger to prevent event loop starvation.
│   │   │   └── ext_freshdesk.js    # Ticket viewing and response UI.
│   │   │       └── class InSetuExtFreshdesk # A declarative UI component for managing Freshdesk tickets, including status filtering and replies.
│   │   ├── git/                    # Version control, branch management, and workspace sweeping.
│   │   │   ├── branch_identity.py  # Branch identity helpers for the git extension (current branch, upstream state, remote default; push, switch and publish rules), written to l...
│   │   │   │   ├── class UpstreamGone(RuntimeError) # The current branch tracks a remote branch that no longer exists.
│   │   │   │   ├── def git_dir(run) # The repository's git directory, also right in worktrees and submodules, where `.git` is a file.
│   │   │   │   ├── def read_branch_identity(run) # Reads the identity from local refs and config only.
│   │   │   │   ├── def refresh_remote(run, remote, timeout) # Brings remote-tracking refs up to date: drops deleted branches and re-reads the remote's default.
│   │   │   │   ├── def refresh_if_stale(run, min_age_seconds, now) # Refreshes the remote's branches unless they were fetched within `min_age_seconds` (by anything that fetches).
│   │   │   │   ├── def offers_track_default(identity) # Whether "Switch to <default>" fits: the upstream is gone and the remote's default is another branch, or the branch is master with no upstrea...
│   │   │   │   ├── def describe_missing_upstream(identity, repo_label) # What to tell the person when the branch has no usable upstream.
│   │   │   │   ├── def push_current_branch(run, repo_label) # Pushes HEAD to its upstream, or publishes the branch under its own name when it has none.
│   │   │   │   ├── def track_remote_default(run, target) # Renames the current branch to the remote's default (or `target`) and tracks it.
│   │   │   │   ├── class UnmergedWork(RuntimeError) # A stale branch holds commits the current branch does not have; deleting it needs a second yes.
│   │   │   │   ├── def stale_branches(run) # Local branches, other than the current one, whose upstream is gone (read offline, like status).
│   │   │   │   ├── def delete_stale_branch(run, branch, confirm_unmerged) # Deletes a local branch whose upstream is gone.
│   │   │   │   ├── def publish_branch_name(local_branch, remote_default, requested) # The one name a branch is published under.
│   │   │   │   └── def publish_to_remote(run, remote_url, resolution, requested, ...) # Connects `remote` to `remote_url` and publishes the current branch under one name on both sides.
│   │   │   ├── diff_compile.py     # Compiling diffs for the git extension: changed files read through the topology sieve, written as ctx://diffs/ buckets and reconciled into th...
│   │   │   │   ├── def diffable_changes(changed_files, config, live_cfg) # Keeps the (repo-relative path, status, git path) entries the topology sieve tracks.
│   │   │   │   └── def compile_diff_context(ctx, target_repos, manifest_ref, touched_buckets) # Generates git diffs for the tracked repositories and reconciles them into ctx://diffs/ under `ctx`.
│   │   │   ├── engine_git.py       # [Git Operations & Diff Generator]
│   │   │   │   ├── def generate_diff_context(workspace_id, target_repos, manifest_ref, touched_buckets) # Compiles the workspace's diff buckets under this extension's context.
│   │   │   │   ├── def pre_warm_git_sweep(ctx, workspace_id, **kwargs) # Pre-warms the Git sweepable state silently in the background after the topology settles.
│   │   │   │   ├── class GitSweepStatusPayload(TypedDict) # Payload for retrieving the current sweep status of Git repositories.
│   │   │   │   ├── def api_git_sweep_status(ctx) # Scans workspaces for untracked files or metadata ready to be swept into VCS.
│   │   │   │   ├── class GitSweepPushPayload(TypedDict) # Payload containing selected files and a message for pushing git changes.
│   │   │   │   ├── def api_git_sweep_push(ctx) # Commits and pushes selected untracked/swept files to their respective repositories.
│   │   │   │   ├── class GitCompileDiffsPayload(TypedDict) # Payload for triggering re-compilation of repository diffs with optional targeting.
│   │   │   │   ├── def api_git_compile_diffs(ctx) # Evaluates and compiles fresh ctx://diffs/*_diffs.txt artifacts across dirty or targeted repositories.
│   │   │   │   ├── def api_git_list_dirty_diff_buckets(ctx) # Lists all active ctx://diffs/*_diffs.txt artifacts and their corresponding repositories.
│   │   │   │   ├── class GitRepoPayload(TypedDict) # Payload identifying a specific Git repository by its directory path.
│   │   │   │   ├── def api_git_changelogs(ctx) # Queries the rapid SQLite tracking index to populate recent commit suggestions.
│   │   │   │   ├── class GitPushPayload(TypedDict) # Payload for initiating a Git push command for a repository with a message and diff context.
│   │   │   │   ├── def api_git_push(ctx) # Commits and pushes staged changes to the remote repository.
│   │   │   │   ├── def provide_available_diffs(ctx, workspace_id, **kwargs) # Soft-dependency provider: Supplies expected diffs to the Gather/Flow UI dropdowns.
│   │   │   │   ├── def repo_git_status(repo_path) # One repository's working-tree status and branch identity, read from local state only (no network).
│   │   │   │   ├── def api_git_status(ctx) # Retrieves the Git working tree status, active branches, and conflict state for all tracked repositories.
│   │   │   │   ├── class GitResolveStatePayload(TypedDict) # Payload defining a resolution action for a specific Git repository state.
│   │   │   │   ├── def api_git_resolve_state(ctx) # Continues or aborts an active rebase/merge state.
│   │   │   │   ├── class GitInitPayload(TypedDict) # Payload for initializing a Git repository at a specific path and branch.
│   │   │   │   ├── def api_git_init(ctx) # Initializes a new Git repository locally on a specified branch.
│   │   │   │   ├── def api_git_fetch_preview(ctx) # Fetches the remote repository and previews incoming commits and changes without pulling.
│   │   │   │   ├── class GitPullPayload(TypedDict) # Payload defining the repository and strategy for performing a Git pull operation.
│   │   │   │   ├── def api_git_pull(ctx) # Pulls incoming changes from the remote repository using the specified strategy (rebase, merge, ff_only).
│   │   │   │   ├── class GitRemoteAddPayload(TypedDict) # Payload for adding a remote URL to a Git repository with optional resolution settings.
│   │   │   │   ├── def api_git_remote_add(ctx) # Connects a local repository to a remote Git URL and pushes.
│   │   │   │   ├── class GitCheckoutPayload(TypedDict) # Payload for checking out a specific branch in a Git repository.
│   │   │   │   ├── def api_git_checkout(ctx) # Checks out an existing branch or creates a new one.
│   │   │   │   ├── def configured_repo(ctx, repo) # `repo` when it names one of the workspace's configured repositories, else None (#142: no other path is a repo).
│   │   │   │   ├── class GitTrackDefaultPayload(TypedDict) # Schema for tracking a remote default branch in a repository.
│   │   │   │   ├── def api_git_track_default(ctx) # Renames the current branch to the remote's default branch (or a named one) and tracks it, keeping local commits.
│   │   │   │   ├── class GitDeleteStalePayload(TypedDict) # Schema for deleting stale branches, optionally confirming removal of unmerged changes.
│   │   │   │   ├── def api_git_delete_stale(ctx) # Deletes a local branch whose upstream is gone; one with commits of its own needs confirm_unmerged.
│   │   │   │   ├── class GitRefreshRemotesPayload(TypedDict) # Schema for refreshing git remotes, supporting bulk repository updates and forced refreshes.
│   │   │   │   └── def api_git_refresh_remotes(ctx) # Refreshes remote branches (fetch --prune) for the named repositories not fetched in the last few minutes; runs when the Git tab comes on scr...
│   │   │   ├── ext_git.js          # [Git Push & Sweep UI]
│   │   │   │   ├── function generateDiffs(force = false) # Coordinates diff generation across repositories based on manifest state and dirty markers.
│   │   │   │   ├── class InSetuExtGitDiffs # Main UI view for visualizing git diff job status and managing sweep operations.
│   │   │   │   └── class InSetuExtGitCtrl # Controller component for managing git repository state, including branches, remotes, and pulls.
│   │   │   ├── git_branch_ui.js    # Branch and remote UI for the Git tab (switch branch with remote branches listed, switch to the remote's default, connect a remote with a pub...
│   │   │   │   ├── function Git()  # Accessor for the Git store instance.
│   │   │   │   ├── function checkoutBranch(host, repo, branch, createNew =...) # Executes a git checkout job and updates UI state on completion.
│   │   │   │   ├── function connectRemoteAction(host, resolution = null) # Handles the git remote connection job, managing conflict resolutions like force-push or pull-merge.
│   │   │   │   ├── function trackDefault(host, repo) # Triggers a git job to track the repository's default remote branch.
│   │   │   │   ├── function staleBranchWarning(status, branch) # The warning names what deleting loses, so the person checks before saying yes (your call, 2026-12-11).
│   │   │   │   ├── function deleteStale(host, repo, branch) # With no branch named (the card's action), each stale branch is offered in turn, so keeping one never hides the rest.
│   │   │   │   ├── function refreshRemotes(host, { force = false } = {}) # Refreshes remote branches when the Git tab comes on screen; the server skips any fetched in the last few minutes.
│   │   │   │   ├── function branchOptions(status) # Formats local and remote branches into a selectable option list for the UI.
│   │   │   │   ├── function renderBranchModal(host) # Renders a modal for switching branches or creating new feature branches.
│   │   │   │   └── function renderRemoteModal(host) # Renders a modal for configuring remote Git connections and resolving push conflicts.
│   │   │   ├── git_exec.py         # Running git for the git extension: the headless environment, execute_git, the runner branch_identity takes, and explain_git_failure.
│   │   │   │   ├── def get_headless_git_env() # Returns the 'tool' child environment with non-interactive SSH settings for git (S3).
│   │   │   │   ├── def explain_git_failure(e) # What a failed git call said, as text, with the fix for the failures people hit most (auth, a dead remote).
│   │   │   │   ├── def execute_git(**kwargs) # Universal Git command wrapper supporting both logical volumes and physical paths.
│   │   │   │   └── def git_runner(repo_path) # Binds execute_git to one repository in the runner shape branch_identity takes.
│   │   │   ├── git_push_view.js    # The Git extension's Commit & Push window (git:push).
│   │   │   │   ├── function Git()  # Accessor returning window.inSetu.stores.Git without creating a circular import with ext_git.js.
│   │   │   │   └── class InSetuGitPushProjection # UI component for configuring and submitting git commit messages and push operations.
│   │   │   ├── prompts/            # Co-located Git prompt templates for diff auditing and session closeout.
│   │   │   │   ├── close_session_protocol.md # Protocol for summarizing session changes and drafting Conventional Commits.
│   │   │   │   └── diff_audit_criteria.md # Pre-commit review criteria for auditing uncommitted diff buckets.
│   │   │   ├── remote_sync.py      # Fetch & Pull's preview of incoming work (preview_incoming), moved out of engine_git unchanged in behaviour, through a git runner so it lifts...
│   │   │   │   ├── def preview_incoming(run, repo_label) # Fetches (pruning gone branches, re-reading the remote's default) and describes what a pull would bring in.
│   │   │   │   └── def pull_target(run, repo_label) # The remote and branch a pull should take, after refusing a rebase in progress and refreshing the remote, so an upstream deleted on the remot...
│   │   │   ├── repo_status.py      # One repository's status for the Git tab (working tree, pending operation, sync, conflicts, branch identity, stale branches), read offline th...
│   │   │   │   ├── def pending_operation(run) # "rebase" or "merge" when one is under way, else None; reads the real git dir, so worktrees count.
│   │   │   │   └── def read_repo_status(run) # One repository's working-tree status and branch identity, read from local state only (no network).
│   │   │   └── routines/           # Co-located Git declarative DAG routines (/audit and /closeout).
│   │   │       ├── close_session.md # End-of-session changelog and commit synthesis routine (/closeout).
│   │   │       └── diff_audit.md   # Parallel per-bucket pre-commit diff audit routine (/audit).
│   │   ├── hooks/                  # IFTTT-style automation hooks based on VFS and topology events.
│   │   │   ├── engine_hooks.py     # Evaluates VFS events against registered hooks.
│   │   │   │   ├── def process_vfs_triggers(dirty_repos, dirty_buckets, workspace_id, events, **kwargs) # Evaluates automation rules for topology changes, triggering jobs only for human-authorized writes.
│   │   │   │   ├── def list_rules(ctx) # Lists all configured automation rules.
│   │   │   │   ├── class HookSavePayload(TypedDict) # Payload schema for saving or updating an automated file system hook configuration.
│   │   │   │   ├── def save_rule(ctx) # Creates or updates an automation rule and records a person's approval of its command (human-only).
│   │   │   │   ├── class HookTogglePayload(TypedDict) # Payload structure for toggling the enabled status of a specific hook by ID.
│   │   │   │   ├── def toggle_rule(ctx) # Enables or disables an automation rule; enabling approves its command (human-only).
│   │   │   │   ├── class HookApprovePayload(TypedDict) # Payload structure for approving and executing a command for a specific hook ID.
│   │   │   │   ├── def approve_rule(ctx) # Approves a rule's command as shown on its card.
│   │   │   │   ├── class HookIdPayload(TypedDict) # Payload structure containing a single hook identifier.
│   │   │   │   ├── def execute_rule_manual(ctx) # Manually executes an automation rule, refused unless its current command is approved.
│   │   │   │   ├── def delete_rule(ctx) # Permanently deletes an automation rule and revokes its approval.
│   │   │   │   └── def get_logs(ctx) # Retrieves logs for executed automation rules.
│   │   │   └── ext_hooks.js        # UI for creating and managing hooks.
│   │   │       └── class InSetuExtHooks # UI component for managing hook rules, logs, and triggers with associated global event listeners.
│   │   ├── ingest/                 # URL to Markdown extraction via Jina or BeautifulSoup.
│   │   │   ├── __init__.py         # Module initialization.
│   │   │   ├── engine_ingest.py    # URL fetching and parsing logic.
│   │   │   │   ├── def extract_markdown_from_url(ctx, target_url, method) # Fetches a URL and converts it to Markdown ('bs4' locally, 'jina' via r.jina.ai); caller URLs must be public unless a person allowed the host (S4).
│   │   │   │   ├── class IngestUrlPayload(TypedDict) # Payload structure for requesting URL ingestion, optionally specifying a retrieval method.
│   │   │   │   └── def api_ingest_url(ctx) # Queues a URL ingest job; parses locally by default, or through r.jina.ai when the caller asks (S4).
│   │   │   └── ext_ingest.js       # UI modal for URL ingestion.
│   │   │       ├── class InSetuExtIngestActions # UI surface providing an action button to trigger the URL ingestion modal.
│   │   │       └── class InSetuExtIngestModals # Modal interface for entering URLs to ingest, managing status updates, and triggering VFS import.
│   │   ├── notes/                  # Markdown note-taking interface with frontmatter management.
│   │   │   ├── __init__.py         # Module initialization.
│   │   │   ├── engine_notes.py     # SQLite ledger tracking for markdown notes.
│   │   │   │   ├── class NotesVFSDriver(DefaultVFSDriver) # VFS Driver for ctx://notes that transparently resolves notes relocated to <repo>/.insetu-data/notes/.
│   │   │   │   ├── def inject_notes_config(cfg, workspace_id, **kwargs) # Configures system buckets for markdown notes within repository workspaces.
│   │   │   │   ├── def hydrate_notes_on_boot(ctx, workspace_id, **kwargs) # Synchronizes markdown notes to the database when the topology boot process completes.
│   │   │   │   ├── def handle_notes_vfs_mutations(ctx, mutations, workspace_id, **kwargs) # Event Bus hook: Keeps the Notes DB synced with both global and repo-scoped disk changes.
│   │   │   │   ├── def api_notes_list(ctx) # CQRS read-path: Fetches notes from DB, ensuring post-migration paths are synchronized.
│   │   │   │   ├── class NoteNewPayload(TypedDict) # Payload structure containing details for creating or updating a markdown note.
│   │   │   │   ├── def api_notes_new(ctx) # Generates a new note file with managed YAML frontmatter.
│   │   │   │   └── def declare_notes_topology(ctx, target_repos, ledger_events, workspace_id, **kwargs) # Declares the notes library to the Gather engine for centralized chunking and context compilation.
│   │   │   └── ext_notes.js        # Note-taking editor and browser.
│   │   │       ├── class InSetuExtNotesModals # Provides a modal interface for creating new markdown notes with repository, bucket, and tag metadata.
│   │   │       ├── class InSetuExtNotesEditor # Provides an editor modal for modifying note content, metadata, and frontmatter with VFS deletion support.
│   │   │       └── class InSetuExtNotes # Main view component for listing, filtering, and managing notes with VFS synchronization and manifest integration.
│   │   ├── preview/                # Managed dev server supervisor and live web application previewer.
│   │   │   ├── __init__.py         # Module initialization.
│   │   │   ├── engine_preview.py   # Multi-profile dev server process supervisor, port allocator, and log ring buffer. Loopback by default; LAN leases and custom-command approval (S2).
│   │   │   │   ├── def start_repo_server(ctx, repo_dir, overrides, lan_lease, ...) # Starts or restarts a repository's server.
│   │   │   │   ├── def stop_repo_server(ctx, repo_dir) # Terminates a repository development server and revokes associated LAN access leases.
│   │   │   │   ├── def auto_boot_pinned_preview_servers(ctx, workspace_id, **kwargs) # Phase 2 Boot Hook: Spawns only repositories with explicit auto_start=True.
│   │   │   │   ├── def cleanup_workspace_preview_servers(workspace_id, **kwargs) # Stops all active preview servers associated with a specific workspace during shutdown.
│   │   │   │   ├── def cleanup_all_preview_servers(**kwargs) # Terminates all running preview servers across the entire system.
│   │   │   │   ├── class PreviewStartPayload(TypedDict) # Payload structure for configuring and launching a repository development preview server.
│   │   │   │   ├── class PreviewRepoTargetPayload(TypedDict) # Payload structure identifying a target repository for preview operations.
│   │   │   │   ├── class PreviewOpenLanPayload(TypedDict) # Request schema for opening a repository's server to the LAN for 'run', '15m', '1h' or '8h' (S2).
│   │   │   │   ├── class PreviewApproveCommandPayload(TypedDict) # Request schema for a person approving one exact custom preview command for a repository (P5).
│   │   │   │   ├── def api_preview_status(ctx) # Passively inspects server status, sticky ports, and detected modes across all workspace repositories.
│   │   │   │   ├── def api_preview_start(ctx) # Starts or restarts a repository's server on loopback; answers 403 needs_approval for an unapproved custom command (S2).
│   │   │   │   ├── def api_preview_open_lan(ctx) # Restarts a repository's server on 0.0.0.0 under a LAN lease a person grants.
│   │   │   │   ├── def api_preview_close_lan(ctx) # Ends a repository's LAN lease early: revokes it and restarts the server on loopback.
│   │   │   │   ├── def api_preview_approve_command(ctx) # Records a person's approval of one exact custom preview command for a repository.
│   │   │   │   ├── def api_preview_stop(ctx) # Terminates a running development server process group for a target repository.
│   │   │   │   └── def api_preview_logs(ctx) # Returns logs and status for a repository's managed preview server within the requested workspace.
│   │   │   ├── ext_preview.js      # Live iframe preview surface, server toolbar, and output log drawer.
│   │   │   │   ├── class InSetuExtPreview # UI component managing preview server status, logs, and auto-reload triggers based on VFS mutations.
│   │   │   │   └── function openInPreview(data, isDir = false) # Utility to focus the preview slot in the layout and trigger an open-file event.
│   │   │   ├── preview_launch_gate.py # New: the #148 stopgap; a machine may start a static preview only, and a mode that runs repository code waits for a person.
│   │   │   │   ├── class PreviewApprovalRequired(Exception) # Raised when a repository's custom launch command has not been approved by a person.
│   │   │   │   ├── class PreviewPersonRequired(PreviewApprovalRequired) # Raised when a machine tries to start a preview mode that runs the repository's own code.
│   │   │   │   └── def require_person_for_repo_code(repo, mode, configured_mode, only_mode) # Raises PreviewPersonRequired unless this start may run `mode`.
│   │   │   └── vendor.json         # Map of core third-party UI dependencies (Lit, CodeMirror).
│   │   ├── publish/                # Standalone Pandoc/LaTeX document publishing extension.
│   │   │   ├── __init__.py         # Module initialization.
│   │   │   ├── engine_publish.py   # Document publishing and compilation engine.
│   │   │   │   ├── def resolve_publish_artifacts(ctx, filename, workspace_id, **kwargs) # Resolves file paths for publishing artifacts while preventing directory traversal attacks.
│   │   │   │   ├── class CompileDocumentPayload(TypedDict) # Payload structure for requesting document compilation with a specified file and format.
│   │   │   │   ├── def api_publish_compile_document(ctx) # Compiles a Markdown document into a target format (PDF, DOCX, HTML) using Pandoc.
│   │   │   │   └── def compile_document_payload(workspace_id, filepath, target_format) # Compiles a document into the requested format using Pandoc and applies semantic cleanup.
│   │   │   ├── ext_publish.js      # Document publishing UI and modal controls.
│   │   │   │   └── class InSetuExtPublishModals # UI modal for selecting publishing formats and handling clipboard exports for rich or raw text.
│   │   │   └── vendor.json         # Map of core third-party UI dependencies (Lit, CodeMirror).
│   │   ├── research/               # Map-Reduce web scraping, SERP indexing, and AI triage.
│   │   │   ├── engine_research.py  # [Web Search & Triage Inbox]
│   │   │   │   ├── def resolve_research_artifacts(ctx, filename, workspace_id, **kwargs) # Resolves paths for research artifacts within the workspace while restricting access to files.
│   │   │   │   ├── class SearchProvider # Abstract base class defining the interface for web search implementations.
│   │   │   │   ├── class DuckDuckGoHTMLProvider(SearchProvider) # Search provider that parses HTML results from DuckDuckGo using BeautifulSoup.
│   │   │   │   ├── class GooglePlaywrightProvider(SearchProvider) # Search provider for Google results utilizing Playwright for browser automation.
│   │   │   │   ├── class SerperDevProvider(SearchProvider) # Executes web searches using the Serper.dev API by mapping search queries and date ranges to API parameters.
│   │   │   │   ├── def get_provider(provider_name) # Factory function that returns the appropriate search provider instance based on the provided engine name.
│   │   │   │   ├── def gather_next_page(ctx, research_job_id, job_id) # Metronome callback to fetch a single SERP page, preventing rate limits.
│   │   │   │   ├── def scrape_next_link(ctx, research_job_id, job_id) # Scrapes one link of a research job through ingest (local parsing by default) inside the shared thread pool.
│   │   │   │   ├── class ResearchStartPayload(TypedDict) # Defines the structure for initializing a new research task with search and parsing configuration.
│   │   │   │   ├── def start_job(ctx) # Starts an asynchronous research job; searches go through fetch_url and each result is queued for scraping (S4).
│   │   │   │   ├── class ResearchActionPayload(TypedDict) # Defines the payload structure for performing actions on existing research jobs.
│   │   │   │   ├── def job_action(ctx, job_id) # Performs lifecycle actions (pause, resume, cancel, retry, delete) on a specific research job.
│   │   │   │   ├── def list_jobs(ctx) # Retrieves the history of active and past research jobs.
│   │   │   │   ├── def list_inbox(ctx) # Retrieves scraped research links currently awaiting triage in the inbox.
│   │   │   │   ├── class ExportContextPayload(TypedDict) # Empty payload structure used for export context triggers.
│   │   │   │   ├── def export_context(ctx, job_id) # Packs all scraped content for a job into plain text artifacts suitable for LLM injection.
│   │   │   │   ├── class InboxDispositionPayload(TypedDict) # Defines the payload structure for setting the status of a research inbox item.
│   │   │   │   └── def inbox_disposition(ctx, inbox_id) # Applies a triage decision (accepted, rejected, force_scrape) to an item in the inbox.
│   │   │   ├── ext_research.js     # [Research Inbox UI & Triage]
│   │   │   │   ├── function getJobPresentation(job, formatDateFn) # Computes display metadata and status indicators for a research job UI card.
│   │   │   │   ├── class InSetuExtResearch # Main UI component for managing and monitoring research jobs and the triage inbox.
│   │   │   │   └── class InSetuResearchPreviewProjection # UI component for previewing research findings and disposing of inbox items.
│   │   │   └── prompts/            # Management of global prompt templates and macro inclusions.
│   │   │       └── batch_triage_filter.md # Prompt template for AI-assisted batch triage of scraped research inbox items.
│   │   ├── skills/                 # Spaced-repetition tracking for discrete musical/technical skills.
│   │   │   ├── engine_skills.py    # Skill tracking algorithms and SQLite storage.
│   │   │   │   ├── def hydrate_skills_on_boot(ctx, workspace_id, **kwargs) # Ensures that skill tracking data is loaded into the system state upon workspace initialization.
│   │   │   │   ├── def get_practice_playlist(ctx) # Compiles a unified practice batch across all domains sorted globally.
│   │   │   │   ├── class LogSkillPayload(TypedDict) # Defines the structure for recording skill session performance, metrics, and metadata.
│   │   │   │   ├── def log_skill_practice(ctx) # Logs a practice run against the user's global profile tracking framework.
│   │   │   │   ├── class UpdateSkillPayload(TypedDict) # Defines the structure for modifying existing skill definitions, tagging, and status.
│   │   │   │   ├── def update_skill_structure(ctx) # Updates structural track properties without affecting the SM-2 spaced repetition clocks.
│   │   │   │   ├── class DeleteSkillPayload(TypedDict) # Defines the structure for removing a skill from the system by its file path.
│   │   │   │   ├── def delete_skill_item(ctx) # Permanently purges a skill markdown asset from user space disk and index ledger.
│   │   │   │   ├── def get_all_skills(ctx) # Returns every tracking item registered across the user profile layout.
│   │   │   │   ├── class CreateSkillPayload(TypedDict) # Defines the structure for creating a new skill entry with domain and metric configuration.
│   │   │   │   └── def create_new_skill(ctx) # Generates a physical markdown file structure inside global user space.
│   │   │   └── ext_skills.js       # Spaced-repetition training UI.
│   │   │       ├── class InSetuExtSkills # Primary UI component for the skills extension, managing state for skill playlists and repertoire navigation.
│   │   │       ├── class InSetuExtSkillsModals # UI component handling modal interactions for creating, editing, and managing skill records.
│   │   │       └── class InSetuSkillsSessionProjection # UI component for executing practice sessions, updating mastery stages, and tracking part completion.
│   │   ├── term/                   # Embedded terminal multiplexer and PTY WebSocket stream.
│   │   │   ├── engine_term.py      # [Terminal Multiplexer API]
│   │   │   │   ├── def set_winsize(fd, row, col, xpix, ...) # Native IOCTL system call to resize the PTY grid.
│   │   │   │   └── def term_status(ctx) # Checks if the underlying system supports PTY streams and Websocket connections.
│   │   │   ├── ext_term.js         # [Terminal Emulator UI]
│   │   │   │   └── class InSetuExtTerm # Terminal emulator interface component providing interaction, socket connectivity, and touch gesture support.
│   │   │   ├── vendor/             # Vendored third-party runtime assets.
│   │   │   │   ├── LICENSE         # Open-source software license.
│   │   │   │   ├── xterm-addon-fit.js # Vendored xterm-addon-fit runtime asset.
│   │   │   │   ├── xterm.css       # Stylesheet for xterm.
│   │   │   │   └── xterm.js        # Vendored xterm runtime asset.
│   │   │   │       └── function Se() # Bundled by jsDelivr using Rollup v4.62.2 and esbuild v0.28.1.
│   │   │   └── vendor.json         # Map of core third-party UI dependencies (Lit, CodeMirror).
│   │   ├── tracker/                # Local offline Kanban board using Markdown-as-Code tickets.
│   │   │   ├── README.md           # Primary project overview, architecture, and installation guide.
│   │   │   ├── engine_tracker.py   # [Kanban Issue Tracker & Cache]
│   │   │   │   ├── def initialize_tracker_schemas(ctx, workspace_id, **kwargs) # Ensures the integrity of URI columns in the tracker_tickets database table upon workspace boot.
│   │   │   │   ├── def schedule_tracker_archiving(ctx, workspace_id, **kwargs) # Schedules a recurring background job to archive stale tasks in the issue tracker.
│   │   │   │   ├── def handle_tracker_vfs_mutations(ctx, mutations, workspace_id, **kwargs) # Processes VFS file changes to synchronize tracker ticket entries in the database.
│   │   │   │   ├── def inject_tracker_config(cfg, workspace_id, **kwargs) # Dynamically injects the .tracker logic into the core OS pipelines.
│   │   │   │   ├── def get_tracker_path(repo, ticket_type, status) # Resolves the canonical VFS directory URI for a ticket inside vfs://<repo>/.insetu-data/tracker.
│   │   │   │   ├── def create_ticket(ctx, repo, ticket_type, status, ...) # Generates the physical Markdown file with YAML frontmatter.
│   │   │   │   ├── def transition_ticket(ctx, repo, current_rel_path, new_status, ...) # Moves a ticket across the ecosystem and stamps the close date if applicable.
│   │   │   │   ├── def manual_tracker_housekeeping(ctx, workspace_id, **kwargs) # Hydrates Tracker safely after Topology maps the workspace, or on manual refresh.
│   │   │   │   ├── def enforce_declarative_tickets(workspace_id, specific_file) # SSOT Enforcer: Sweeps all .tracker directories (or a specific file).
│   │   │   │   ├── class TrackerSpawnPayload(TypedDict) # Defines the payload structure for spawning new tracker tasks from templates.
│   │   │   │   ├── def api_tracker_spawn_template(ctx) # Spawns a new ticket tree from an existing template.
│   │   │   │   ├── def archive_stale_tickets(workspace_id) # Sweeps all repos for tickets passing the dynamic log and archive thresholds.
│   │   │   │   ├── def api_tracker_system_schemas(ctx) # SSOT: Provides the immutable system schemas to the frontend.
│   │   │   │   ├── class TrackerVocabPayload(TypedDict) # Defines the structure for configuring tracker vocabularies, kanban profiles, and hierarchy labels.
│   │   │   │   ├── def save_vocab_settings(ctx) # Intercepts vocabulary changes to trigger the background harmonization engine.
│   │   │   │   ├── class TrackerNewPayload(TypedDict) # Defines the structure for creating a new issue tracker ticket with scheduling and metadata attributes.
│   │   │   │   ├── def api_tracker_new(ctx) # Creates a new markdown-based Kanban ticket.
│   │   │   │   ├── def api_tracker_index(ctx) # CQRS Aggregation Path: Leverages SQLite json_each to compile distinct tags and buckets in C.
│   │   │   │   ├── class TrackerFilesResponse(TypedDict) # Defines the structure for the API response containing a list of retrieved tracker tasks.
│   │   │   │   ├── def api_tracker_files(ctx) # Returns a JSON array of all active Kanban tickets across the workspace.
│   │   │   │   ├── class TrackerRestorePayload(TypedDict) # Defines an empty payload schema for tracker restoration operations.
│   │   │   │   ├── def api_tracker_restore_metadata(ctx) # Scans Git history to restore wiped metadata (e.g.
│   │   │   │   ├── def restore_ticket_metadata_from_git(workspace_id) # Synchronizes and repairs ticket frontmatter metadata based on canonical repository and git data.
│   │   │   │   ├── class TrackerTransitionPayload(TypedDict) # Schema for updating a ticket's status, type, or repository assignment during a state transition.
│   │   │   │   ├── def api_tracker_transition(ctx) # Transitions a Kanban ticket to a new status or type, automatically relocating the markdown file on disk.
│   │   │   │   ├── def provide_changelog_suggestions(repo, workspace_id, **kwargs) # Provides recent closed tickets to other extensions (like Git) without exposing DB internals.
│   │   │   │   └── def on_tracker_settings_updated(ctx, workspace_id, **kwargs) # Event Bus hook: Rebuilds context payloads immediately when tracker settings are updated.
│   │   │   ├── ext_tracker.js      # [Kanban Board UI & Store]
│   │   │   │   ├── class InSetuTrackerTicket # UI component rendering an individual Kanban ticket card with status, dependencies, and metadata.
│   │   │   │   ├── class InSetuExtTracker # Main Kanban board controller managing task state, UI tabs, and global extension event listeners.
│   │   │   │   ├── class InSetuExtTrackerModals # Handles the state and display logic for various tracker-related modal windows and ticket editors.
│   │   │   │   ├── class InSetuTrackerEditProjection # Provides an editable view for ticket frontmatter with synchronization, deletion, and Kanban state updates.
│   │   │   │   └── class InSetuExtTrackerSettings # Manages configuration for the tracker extension including custom schemas, repo mappings, and migration states.
│   │   │   └── prompts/            # Management of global prompt templates and macro inclusions.
│   │   │       ├── housekeeping_tracker_phase.md # Protocol for closing completed tracker tickets in sys.tracker_dir and generating retrospective changelog epics at session closeout.
│   │   │       └── ticket_authoring_guide.md # Prompt template guiding LLMs on authoring Markdown-as-Code Kanban tickets.
│   │   └── update/                 # Automated Python semantic versioning and PyPI distribution.
│   │       ├── __init__.py         # Module initialization.
│   │       ├── engine_update.py    # Python-semantic-release orchestration.
│   │       │   ├── class UpdateRepoPayload(TypedDict) # Payload identifying a target repository for update orchestration.
│   │       │   ├── class UpdatePreviewBumpPayload(TypedDict) # Schema for requesting a version bump preview, optionally specifying prerelease status.
│   │       │   ├── def api_update_preview_first_release(ctx) # Evaluates a dry-run of an initial semantic release and PyPI distribution.
│   │       │   ├── def api_update_preview_bump(ctx) # Evaluates a dry-run semantic version bump based on commit logs.
│   │       │   ├── def api_update_bump(ctx) # Calculates semantic version, bumps pyproject.toml, generates changelog, and pushes the release tag.
│   │       │   ├── def api_update_preview_publish(ctx) # Evaluates a dry-run distribution publish sequence.
│   │       │   ├── def api_update_first_release(ctx) # Builds and distributes the initial baseline release and pushes Git tags.
│   │       │   ├── def api_update_publish(ctx) # Distributes the compiled package to configured registries like PyPI.
│   │       │   ├── class UpdateTomlPayload(TypedDict) # Configuration schema for updating repository release settings in pyproject.toml.
│   │       │   ├── def api_update_toml_config(ctx) # Updates semantic release configuration natively in pyproject.toml.
│   │       │   ├── class UpdateManualBuildPayload(TypedDict) # Payload requiring a specific build command for manual repository releases.
│   │       │   ├── def api_update_manual_build(ctx) # Executes a manual packaging build via the configured build command.
│   │       │   ├── def api_update_status(ctx) # Retrieves the current semantic versioning and build status as a background system task.
│   │       │   ├── class UpdateForceVersionPayload(TypedDict) # Schema for overriding the version string of a repository.
│   │       │   ├── def api_update_force_version(ctx) # Forces an explicit version bump and Git tag.
│   │       │   ├── class UpdateInitPayload(TypedDict) # Payload for initializing a repository's release version tracking.
│   │       │   ├── def api_update_create_dummy_toml(ctx) # Creates a basic pyproject.toml to establish semantic versioning baseline.
│   │       │   ├── def api_update_eligible_repos(ctx) # Returns a mapping of repositories eligible for semantic updates based on the presence of a pyproject.toml file.
│   │       │   └── def api_update_scaffold(ctx) # Injects semantic-release configuration into an existing pyproject.toml.
│   │       ├── ext_update.js       # Release preview and publish UI.
│   │       │   └── class InSetuExtUpdate # Manages the UI for release previews, package configuration, and repository version publishing status.
│   │       └── vendor.json         # Map of core third-party UI dependencies (Lit, CodeMirror).
│   ├── fallback_bridge.py          # Immutable Recovery OS and Lifeboat UI, behind the same token gate and Host check as the app.
│   │   ├── def current_token()     # The token this lifeboat accepts: the app's durable session token, or a lifeboat-only one as a last resort.
│   │   ├── def expand_macros(text) # Expands intentional Yomama semantic multiplier macros ({{ c * N }}, ccc).
│   │   ├── def parse_blocks(text)  # Compiler-grade two-phase Lexer + Lookahead Parser for Yomama Bridge payloads: - Heals web-chat chevron meltdown (`> > > REPLACE`, `< < < SEA...
│   │   ├── def apply_block_in_memory(content, block) # Applies a text-based patch block to a file's content string if the anchor search string is found.
│   │   ├── def index_redirect()    # Redirects root requests to the recovery interface.
│   │   ├── def recovery_auth_bootstrap() # Allows reboot polling loops (from both main OS and recovery UI) to detect when the server is in recovery mode.
│   │   ├── def index()             # Renders the recovery interface template for emergency system maintenance.
│   │   ├── def panic_details()     # Retrieves the current system panic diagnostic string from environment variables.
│   │   ├── def bridge_sync()       # Processes a batch of patch blocks, applying them to workspace files to recover from system failure.
│   │   ├── def fs_list()           # Lists directory and file contents within the workspace, restricted to authorized paths.
│   │   ├── def download(filepath)  # Serves a file from the workspace for download, ensuring the path is contained within the workspace.
│   │   ├── def api_emergency_dump() # Zero-dependency hardcoded compiler that survives core config corruption.
│   │   ├── def system_reboot()     # Resets the application process to initiate a system reboot.
│   │   └── def run_recovery_app()  # Starts the emergency recovery web server on the specified port.
│   ├── recovery_check.py           # Add stdlib-only smoke tests for cli.py, fallback_bridge.py and credentials.py that check a proposed version without writing it
│   │   ├── def load_source(name, source, path) # Executes source as a fresh module named name whose __file__ is path.
│   │   ├── def check_cli(source, path) # The CLI imports, and `insetu --help` exits cleanly with a usage line.
│   │   ├── def check_lifeboat(source, path) # The lifeboat imports, serves its public page, and reads and verifies its token.
│   │   ├── def check_credentials(source, path) # The credential store creates, reads, verifies and rotates a token in a temporary directory.
│   │   └── def main(argv)          # CLI entry point for syncing and checking sutram and codemirror vendor locks.
│   ├── static/                     # Web server static assets and frontend bundles.
│   │   ├── css/                    # Global CSS stylesheets.
│   │   │   └── style.css           # Global theme variables, utility classes, and layout rules.
│   │   ├── js/                     # [Frontend JavaScript Payloads]
│   │   │   ├── app.js              # [Frontend Bootloader & Core Setup]
│   │   │   └── types.js            # Root JSDoc type definitions entry point.
│   │   ├── manifest.json           # Progressive Web App (PWA) manifest.
│   │   ├── sw.js                   # Service Worker for offline-first asset caching.
│   │   └── vendor.json             # Map of core third-party UI dependencies (Lit, CodeMirror).
│   └── templates/                  # Jinja2 HTML templates.
│       └── index.html              # The master SPA entry point containing the OS crash shell.
├── pyproject.toml                  # Python package definition and semantic-release configurations.
├── scripts/                        # Build, vendorization, and utility shell scripts.
│   ├── .gitkeep                    # Git folder retention.
│   ├── codemirror/                 # Build and dependency specification for insetu-codemirror-bundle.
│   │   ├── build.mjs               # Code-splitting esbuild bundler producing codemirror-core, lang/*, legacy/*, lezer/*, licenses, and languages.json.
│   │   │   ├── function stageEntry(outRelNoExt, code) # Writes a bundled code module to the staging directory for the CodeMirror build pipeline.
│   │   │   └── function readInstalledVersion(pkgName) # 8.
│   │   ├── languages.src.json      # Source manifest for built-in, Layer 1 Lezer, and Layer 2 stream editor languages.
│   │   ├── package-lock.json       # Pinned npm dependency lockfile for reproducible builds.
│   │   └── package.json            # Pinned npm package manifest for insetu-codemirror-bundle.
│   ├── release_check.sh            # Runs a repository's unit and fitness suites on every CI gate Python version through uv, one check per repository at a time, optionally reporting JUnit (--junitxml).
│   ├── release_check_junit.py      # Writes release_check.sh's results as JUnit XML, one test case per Python version and suite.
│   │   ├── def write_junit(out_path, repo, entries) # Writes one test case per (version, suite), with the end of a failing suite's log as the failure text.
│   │   └── def main(argv)          # Command line: OUT.xml REPO VERSION:SUITE:STATUS:LOG...
│   ├── vendor_codemirror.sh        # Runs npm ci, executes scripts/codemirror/build.mjs, and syncs codemirror.lock.json.
│   ├── vendor_jsyaml.sh            # Local esbuild vendorization script for js-yaml library.
│   ├── vendor_lit.sh               # Local esbuild vendorization script for Lit library.
│   ├── vendor_lock.py              # Vendors sutram/yenVUI and locks both sutram.lock.json and codemirror.lock.json.
│   │   ├── def tree_digest(vendor_root) # Returns (sha256, file_count) over every file under the BUILD_MAP destinations, keyed by relative path.
│   │   ├── def read_sutram_version(sutram_root) # Reads [project].version from sutram's pyproject.toml without tomllib (Python 3.10 has none).
│   │   ├── def read_git_state(sutram_root) # Returns (HEAD commit, dirty) for the vendored paths, or (None, False) when sutram_root is not a git checkout.
│   │   ├── def sync(sutram_root, vendor_root, source) # Vendors sutram into vendor_root, deletes files sutram no longer has, and writes the lock.
│   │   ├── def check(vendor_root, strict) # Returns a list of problems with the vendored files against the lock (empty when they match).
│   │   ├── def codemirror_tree_digest(codemirror_dir) # Returns (sha256, file_count) over every file in static/vendor/codemirror except codemirror.lock.json.
│   │   ├── def sync_codemirror(package_lock_path, codemirror_dir) # Records the hash of scripts/codemirror/package-lock.json and the tree digest of static/vendor/codemirror/.
│   │   ├── def check_codemirror(codemirror_dir, package_lock_path) # Verifies static/vendor/codemirror/ against codemirror.lock.json and scripts/codemirror/package-lock.json.
│   │   └── def main(argv)          # CLI entry point for syncing and checking sutram and codemirror vendor locks.
│   ├── vendor_lucide.sh            # Generates the local Lucide SVG icon sprite dictionary.
│   ├── vendor_sutram.sh            # Resolves a sutram checkout (sibling or fresh clone) and runs vendor_lock.py sync.
│   ├── vendor_zustand.sh           # Local esbuild vendorization script for Zustand modules.
│   └── x-ray-dom-nodes-and-events.js # DOM node and event listener X-Ray diagnostic tool.
└── tests/                          # Automated testing suite.
    ├── conftest.py                 # Gives each test process its own home and daemon folder, and collects the fitness suite as one pytest item.
    │   ├── def pytest_addoption(parser) # Adds a CLI option to skip the architectural fitness suite.
    │   ├── def pytest_configure(config) # Redirects daemon cwd, home directory, and install-key path into a per-process temp root.
    │   ├── def pytest_unconfigure(config) # Restores original home/environment accessors and removes the per-process temp root.
    │   ├── class FitnessItem(pytest.Item) # Runs the architectural fitness suite against the project root or specified directory.
    │   ├── class FitnessFile(pytest.File) # Virtual pytest.File parent giving FitnessItem the canonical node id tests/fitness_functions.py::fitness.
    │   └── def pytest_collection_modifyitems(session, config, items) # Registers the fitness suite as a pytest item unless explicitly disabled or skipped via filters.
    ├── fitness/                    # The AST and Regex architectural linter rules.
    │   ├── __init__.py             # Module initialization.
    │   │   └── def run_all()       # Executes all registered sanity and fitness checks for the project codebase.
    │   ├── core.py                 # Core validation logic and whitelist definitions.
    │   │   ├── def collect_unique_files(directories, extensions) # Recursively yields resolved file paths matching provided extensions, excluding vendor/node_modules directories.
    │   │   ├── class FitnessState  # Maintains a global counter of fitness rule violations found during validation.
    │   │   └── def report_violation(rule_name, filepath, line_num, message) # Increments the violation counter and prints a sanitized, workspace-relative diagnostic message.
    │   ├── rules_core_folders.py   # Fitness rule CORE_MODULE_FOLDER_MANDATE: no new file may sit loose in insetu/core.
    │   │   └── def check_core_module_folders(repo_root, report, listed) # One message for each loose file that isn't listed, and for each listed file that is gone.
    │   ├── rules_css.py            # CSS linter enforcing intent tokens and banning !important.
    │   │   └── def check_css_files() # Scans CSS files for banned !important flags, permitting specific standard-library utility overrides.
    │   ├── rules_exec_routes.py    # Fitness rule EXEC_ROUTE_RISK_MANDATE: a route that can reach a command (directly, through a same-module helper or through a worker it submit...
    │   │   ├── def scan_module(source, imported_sinks, module_sinks) # Returns (route rule, line, hidden) for every capability route in the module that reaches a command.
    │   │   └── def check_exec_routes(repo_root, report, reviewed) # Returns one message per violation; with report=True also reports each through the fitness reporter.
    │   ├── rules_javascript.py     # JS linter enforcing UDF, declarative UI, and API contracts.
    │   │   ├── def strip_js_comments(text) # Blanks // and /* */ comments, keeping their newlines so line numbers still match the file.
    │   │   ├── def strip_lit_expressions(line) # Replaces every Lit ${...} expression on a line with an empty '${}' (brace-balanced, so arrow functions and object literals inside bindings a...
    │   │   ├── def check_vendor_manifest_paths() # Validates that local vendor manifest assets exist and ensures remote CDN usage is banned.
    │   │   ├── def check_tier0_domain_purity() # Enforces strict domain boundaries by flagging leaks between Tier 0 (Sutram/yenVUI) and Tier 2 source files.
    │   │   ├── def check_destructive_cache_purge_confinement(insetu_root) # #151: cache and service-worker wipes only in Reset app and the panic test, which ask the server first.
    │   │   └── def check_javascript_files() # Sweeps JS files for architectural compliance, deprecations, and security violations via AST and regex.
    │   ├── rules_python.py         # Python AST linter enforcing async barriers and context accessors.
    │   │   ├── def count_direct_settings_access(source) # Number of direct configuration accesses in one file's source (the unit SETTINGS_ACCESS_RATCHET counts).
    │   │   ├── def check_settings_access_ratchet(repo_root, report, ratchet) # Compares each file's direct configuration access count with SETTINGS_ACCESS_RATCHET.
    │   │   ├── class BackendFitnessVisitor(ast.NodeVisitor) # Enforces backend constraints on SQL, LLM calls, and session ledger access via AST analysis.
    │   │   ├── def check_python_files() # Runs the Python backend linting suite, enforcing security mandates, import resolution, and structural ratchets.
    │   │   ├── def check_internal_imports_resolve(repo_root, report) # Verifies that every `from insetu.<mod> import <name>` across `insetu/` and `tests/` resolves to an existing symbol in `<mod>`.
    │   │   ├── def check_pytest_discovery_mandate(repo_root, report) # PYTEST_DISCOVERY_MANDATE: flags patterns in tests/unit/ that pytest would silently skip.
    │   │   ├── def check_single_test_runner_mandate(repo_root, report) # SINGLE_TEST_RUNNER_MANDATE: bans running test commands outside insetu/core/testing/ (exempting tests/, scripts/, .github/).
    │   │   └── def check_module_size_ratchet(repo_root, report) # Wave 1 A4.3 (E2): Enforces shrinking line-count ceilings on MODULE_LINE_RATCHET entries and fails if any unlisted Python or JS module in ins...
    │   ├── rules_python_floor.py   # Fitness rule PYTHON_VERSION_FLOOR: reports, from any Python version, the syntax and standard-library names that the oldest supported Python...
    │   │   ├── def read_python_floor(pyproject_text) # Returns the oldest supported Python from a pyproject.toml's `requires-python = ">=3.x"`, or the default.
    │   │   ├── def floor_violations(source, floor) # Returns (line, reason) for everything in `source` that the floor Python version would reject.
    │   │   └── def check_python_version_floor() # Flags syntax or standard library usage incompatible with the minimum Python version in pyproject.toml.
    │   └── rules_threads.py        # New: THREAD_ORIGIN_MANDATE.
    │       └── def check_thread_context(repo_root, report) # Validates that all thread creation uses approved SDK helpers or reviewed loop patterns for context safety.
    ├── fitness_functions.py        # Master CLI runner for the architectural fitness linter suite.
    ├── parity/                     # Parallel logic registry: one entry per Python/JavaScript pair, with its reason and shared cases (see test_parallel_logic_parity.py).
    │   ├── dag_wavefronts.json     # Parallel logic registry entry: dag_wavefronts (pending).
    │   ├── frontmatter_parse.json  # Parallel logic registry entry: frontmatter_parse (pending).
    │   ├── patch_block_splitting.json # Parallel logic registry entry: patch_block_splitting (pending).
    │   ├── slugify.json            # Parallel logic registry entry: slugify (covered).
    │   ├── template_variables_extract.json # Parallel logic registry entry: template_variables_extract (pending).
    │   ├── template_variables_interpolate.json # Parallel logic registry entry: template_variables_interpolate (pending).
    │   ├── three_way_merge.json    # Parallel logic registry entry: three_way_merge (diverges).
    │   └── uri_canonicalize.json   # Parallel logic registry entry: uri_canonicalize (pending).
    ├── performance/                # Performance checks
    │   ├── README.md               # How to run the performance check, why it measures the running app and not a test workspace, and how to add a check.
    │   ├── __init__.py             # Marks tests/performance as the home of checks that measure the running app against response-time budgets.
    │   ├── budgets.json            # The first response-time budget: the routines listing, warm, at about double what was measured on 2026-11-10 after the routine-check and pars...
    │   └── perf_check.py           # A standard-library script that measures the running app against the budgets in budgets.json: it gets a token through the CLI's local handsha...
    │       ├── def find_port(control_dir, explicit) # The app's port: the one given, else INSETU_PORT, else host.json, else the default.
    │       ├── def find_workspace(control_dir, explicit) # The workspace to measure: the one given, else the active one in workspaces.json, else 'default'.
    │       ├── def find_token(control_dir, port, explicit) # The session token: the one given, else INSETU_TOKEN, else the local handshake the CLI uses, else the saved file.
    │       ├── def fetch(port, workspace, path, token) # Requests one API path and returns (milliseconds it took, the JSON it returned).
    │       ├── def summarize(samples) # The median of the whole-request time and of each part the app reported in timings_ms, across the samples.
    │       ├── def over_budget(measured, budget) # One line per budgeted part that ran over, or that the app no longer reports (so a budget cannot go quiet).
    │       ├── def run_check(check, fetch_path) # Warms a check up, samples it, and returns (medians, the parts over budget).
    │       └── def main(argv)      # Measures system response times against budgets defined in JSON, reporting status for each check.
    ├── run_unit_tests.py           # Thin pytest wrapper for the inSetu unit and fitness test suite.
    └── unit/                       # Dynamic behavioral unit and integration test suite.
        ├── __init__.py             # Module initialization.
        ├── authority_harness.py    # Boots the real app in a throwaway HOME and workspace, with the network refused, and runs one authority scenario; run as a subprocess by test...
        │   ├── def flush()         # Resets the VFS state and environment to prepare for authority testing.
        │   ├── def mcp(method, params) # Executes an MCP JSON-RPC call against the authority-harness app instance.
        │   ├── def mcp_tools()     # Lists all MCP tools available to the authority-harness environment.
        │   ├── def routine_banned(cap_id) # Checks if a specific capability is banned for routine-origin operations.
        │   ├── def machine_callable(cap_id, method) # Determines if a capability method is callable by machines in the current extension context.
        │   ├── def call_as(origin, cap_id, **payload) # Executes a capability call as a specific origin within an execution frame.
        │   ├── def config_snapshot() # Every configuration file: the control directory's JSON, the secrets vault, and settings carried in repositories.
        │   ├── def plant_secrets() # One secret of each kind: a repeater key, secure settings fields, the keys and the session token.
        │   ├── def leaks(text, needles) # Identifies which secret needles are present in the provided text.
        │   ├── def scenario_sweep() # Sweeps the system for leaked secrets across MCP tools, HTTP endpoints, and filesystem artifacts.
        │   ├── def scenario_exposure() # Validates that MCP capability listing aligns correctly with routine-banned and machine-callable status.
        │   ├── def scenario_former_baseline() # Verifies that all capabilities in the legacy baseline are correctly registered and handled.
        │   ├── def scenario_unlisted() # Probes system behavior for capabilities not explicitly listed in the MCP tool manifest.
        │   ├── def scenario_configuration() # Tests how system configurations respond to manipulation attempts via MCP and routine channels.
        │   ├── def scenario_machine_writes() # Decisions 12-18 Q1: a machine writes workspace files only inside a person's agent session.
        │   ├── def scenario_git_config() # #142: an MCP client could save .git/config with core.fsmonitor set, and git status then ran it.
        │   ├── def scenario_bare_sub() # Validates that machines cannot initialize or manipulate bare repositories, preserving git security boundaries.
        │   ├── def scenario_upload_git() # #142 (Fable, check 4): fs.upload wrote files straight to disk, outside akasa's gate, so a machine could put one in a repository's .git/.
        │   ├── def scenario_fetch_git() # #145: fs.fetch answered a machine with any file under a repository's .git/, as text or as a download; a remote URL with its token came back...
        │   ├── def scenario_human_only() # Verifies that human-only capabilities cannot be invoked by machine or routine actors.
        │   ├── def scenario_mcp_methods() # Tests MCP request dispatch and prompt rendering across different communication transport modes.
        │   ├── def scenario_watchdog() # Tests the system watchdog's response and configuration access after filesystem mutations.
        │   ├── def scenario_boot_writes() # Returns the list of filesystem writes performed during the application boot process.
        │   └── def scenario_fields() # Scans configuration schemas to identify sensitive fields that match security-sensitive naming patterns.
        ├── bridge_harness.py       # A real kernel for bridge tests: mounted repositories, the bridge's tables, the protected-change handler.
        │   ├── def file_patch(uri, search, replace, comment) # One FILE header with one SEARCH/REPLACE block (an empty search is a new file).
        │   ├── def directive(kind, **fields) # A directive block (MOVE_FILE, ARCHIVE_FILE, DELETE_FILE, RELOCATE, RENAME) with its KEY: value lines.
        │   ├── def bridge_cache(name) # A bridge cache by its registered name ('bridge_file_eval' is tier 1, 'bridge_patch_eval' tier 2).
        │   ├── def full(room)      # The store of waiting protected changes takes `room` more: the handler refuses the rest.
        │   └── class BridgeCase(unittest.TestCase) # Repositories 'alpha' and 'beta' mounted under a temporary workspace; files written with `put`.
        ├── bridge_screen.py        # Shared helper that runs the real Bridge screen in Node.
        │   └── def node(script)    # The JSON the script prints last.
        ├── conftest.py             # Pytest fixtures exposed from tests.unit.workspace_fixtures.
        │   ├── def app_settle_seconds() # Takes away topology's wait after a file change for the whole run; yields the app's own value.
        │   ├── def app_auto_ports() # Lets the system pick each preview server's port, since the app's range is one for the whole machine and two workers would race for it; yield...
        │   ├── def agent_workspace(tmp_path) # Isolated single-repo ('alpha') workspace running under human 'cli' origin.
        │   ├── def seed_api_llm_profile() # Returns a callable that seeds the API-backed multi-tier LLM profile.
        │   └── def shop(tmp_path)  # Two small repositories for pasted blocks to ask about; see pasted_blocks.py.
        ├── js_loader.mjs           # Zero-dependency Node.js ESM loader and minimal browser environment shim for inSetu unit tests.
        │   └── class MemoryStorage # 1.
        ├── pasted_blocks.py        # Shared by the tests of pasted blocks: a workspace, the blocks, and the pack that comes back.
        │   ├── def build_shop(tmp_path) # Two repositories, alpha and beta.
        │   ├── def write(ws, path, text, repo) # Writes text to a specified file path within a repository workspace.
        │   ├── def add(ws, files)  # Writes files into alpha and lets the workspace see them.
        │   ├── def client()        # Creates and returns a test client for the Flask application with agent and gather blueprints.
        │   ├── def block(kind)     # Formats text content into a standard block with specified kind, opening, and closing markers.
        │   ├── def query()         # Creates a formatted QUERY_CONTEXT block with the provided lines.
        │   ├── def search()        # Creates a formatted TEXT_SEARCH block with the provided search terms.
        │   ├── def text_of(quickpack) # Reads and concatenates the content of all file chunks within a quickpack.
        │   ├── def ask(text, **extra) # Sends a query request with the provided text to the gather context API endpoint.
        │   ├── def pack(text, **extra) # What the Bridge tab's paste gets back: the pack's record and its text.
        │   ├── def notes(text)     # The lines above the first part, without the tree of files sent.
        │   ├── def sent(text)      # The parts a pack holds, as `path#name`, without the repository.
        │   ├── def hits(text)      # path or path#name -> the numbered lines under it.
        │   └── def paste_in_agent_chat(raw_text, **extra) # Pastes a reply while a turn waits for its answer.
        ├── person_entry.py         # New: as_person(app), the token gate's person frame for tests that mount blueprints on a bare Flask app.
        │   └── def as_person(app, origin) # Wraps Flask request handlers to provide an authenticated person execution frame.
        ├── route_auth_probe.py     # Probe helper for test_route_auth_inventory.py: boots inSetu (or the lifeboat) in a throwaway workspace and reports which routes answer without a valid token.
        │   └── def main(mode, out_path) # Boots the application in a temporary workspace to probe and report authentication status of all routes.
        ├── test_agent_orchestrator_and_mcp.py # Unit tests for LLM semantic tier routing, declarative YAML routines, /undo rollback, and MCP JSON-RPC.
        │   └── class TestAgentOrchestratorAndMcp(unittest.TestCase) # Tests agent routing, routines, bridge sync/rollback, scratch vaulting, and MCP/JSON-RPC compliance.
        ├── test_agent_pasted_blocks.py # A block pasted in the agent chat is answered and never saved as a message.
        │   ├── def test_a_pasted_block_is_answered_and_not_saved_as_a_message(shop, kind, line, opened, ...) # Whatever form the reader accepts is also taken out of the prose.
        │   ├── def test_a_block_with_a_code_fence_inside_it_is_not_saved_either(shop) # Verifies that pasted agent blocks containing code fences are processed but not saved to messages.
        │   ├── def test_a_search_pasted_in_the_agent_chat_keeps_to_the_pinned_repositories(shop) # Verifies that agent chat search results are limited to the specified pinned repositories.
        │   ├── def test_an_agent_run_still_mounts_the_whole_file_and_reads_the_exact_part(shop) # A run keeps the named file whole in its working set, and an API run also gets the part.
        │   └── def test_only_the_session_start_prompt_teaches_the_search(prompt, taught) # An agent run gets the patch protocol and has no way to answer a search.
        ├── test_akasa_adoption.py  # Phase 5: the mount hook mounts only what is missing, the workspace delete removes its folder (a refused one answers 403), resolve_path guess...
        │   ├── class TestTheLazyMountHook(BridgeCase) # Verifies that the lazy mount hook only mounts missing repositories as needed.
        │   ├── class TestTheWorkspaceDelete(BridgeCase) # Ensures workspace deletion removes associated folders and guards sensitive configurations.
        │   └── class TestResolvePath(BridgeCase) # Validates path resolution behavior, including canonicalization and existence checks.
        ├── test_akasa_db_and_markdown_ast.py # Unit test suite [S4.T1] verifying akasa/db.py 16-DB pool & declarative constraints, MarkdownLanguageProvider, and topology ctx_events.
        │   └── class TestAkasaDbAndMarkdownAst(unittest.TestCase) # Verifies akasa database pooling, constraints, Markdown AST processing, and topology event filtering.
        ├── test_app_update.py      # #151: Update app and Reset app never wipe the offline copy while the server can't be reached.
        │   ├── def test_update_changes_nothing_when_the_server_cannot_be_reached() # Unreachable server, navigator.onLine true: no cache, worker or reload touched.
        │   ├── def test_update_keeps_the_current_copy_when_the_download_is_incomplete() # An incomplete or failed build deletes nothing and does not reload.
        │   ├── def test_update_reloads_only_after_a_complete_build() # Build, refetch, reload, in that order, with no wipe.
        │   ├── def test_update_needs_the_new_versions_module_list_and_a_browser_that_is_online() # No new module list, or a browser reporting offline: nothing is built or touched.
        │   ├── def test_reset_asks_first_and_refuses_while_the_server_cannot_be_reached() # Reset: cancel, refusal offline, and the wipe once confirmed and reachable.
        │   ├── def test_the_probe_trusts_only_a_json_answer_from_the_server() # Portal pages, redirects, 5xx, errors and timeouts read as unreachable.
        │   ├── def test_the_gear_menu_offers_update_and_a_separate_reset() # The gear menu has Update app and a separate Reset app.
        │   ├── def test_the_only_wipe_in_app_update_is_reset_after_its_probe() # The module's one wipe sits after Reset's probe.
        │   ├── def test_crash_and_boot_screen_wipes_ask_the_server_first() # Every wipe in index.html is guarded by the server probe.
        │   ├── def test_the_service_worker_precaches_the_update_module() # sw.js precaches app_update.js, which system.js imports.
        │   ├── def test_the_crash_screen_guard_wipes_only_when_the_server_answers() # insetuIfServer, run in Node as the page defines it.
        │   ├── def test_the_panic_test_does_not_wipe_while_the_server_cannot_be_reached() # simulatePanic asks the server before it purges.
        │   └── def test_the_crash_screen_shows_the_error_as_text_and_reset_waits_for_its_wipe() # The crash message is text, never markup; Reset reloads after its wipe.
        ├── test_apply_leaves_nothing_out.py # New: every kind of block, staged by the real stack and applied by the real bridge.
        │   ├── def staged()        # What Apply sends for each patch: the staged stack's text and the files it names.
        │   └── class TestApplyLeavesNothingOut(BridgeCase) # Tests the bridge's reliable application of all patch blocks to target files, verifying file remapping and directives.
        ├── test_attestations.py    # S8: the attestation store holds every standing human approval, refuses machine origins, and is written only by itself.
        │   ├── class TestAttestationStore(_StoreCase) # Tests attestation store lifecycle, human-origin requirement, and VFS access restrictions.
        │   ├── class TestDispatchersMarkMachineOrigins(_StoreCase) # Ensures that MCP and routine tool calls are correctly tagged with their respective machine origins.
        │   ├── class TestHookRulesNeedAPersonsApproval(_StoreCase) # Validates that hook rule modifications require human approval and enforces origin constraints.
        │   ├── class TestLegacyHostApprovalMigration(_StoreCase) # Tests the migration of legacy host.json approvals into the attestation store.
        │   └── class TestGrantsAreBoundToTheInstall(_StoreCase) # #28: a store that came with a clone, was copied from another machine or was written by hand grants nothing.
        ├── test_authority_review_fixes.py # New: in-process tests for the insetu blind-review findings.
        │   ├── class TestRoutineCheckReviewFixes(unittest.TestCase) # Tests the reporting of unregistered capabilities in routine checks.
        │   ├── class TestCliReviewFixes(unittest.TestCase) # Tests that CLI commands remain functional even when the SDK import is failing.
        │   ├── class TestThreadRuleReviewFixes(unittest.TestCase) # Tests the identification and reporting of improper thread usage and stale review entries.
        │   ├── class TestFixReviewFindings(unittest.TestCase) # Validates fixes for audience access control and event ordering in the topology buffer.
        │   ├── class TestCumulativeReviewFindings(unittest.TestCase) # Verifies cumulative security and consistency fixes identified during blind review.
        │   ├── class TestBlindWholeReviewFindings(unittest.TestCase) # Carbon medium's blind review of the whole change (12-08).
        │   ├── class TestTopologyBufferByOrigin(_WorkspaceCase) # Validates that topology resolution correctly segments events by writer origin.
        │   ├── class TestMachinePreviewStart(_PreviewCase) # Carbon medium's blind review: preview.start is open to machines and lists its overrides, but saved them as settings, so a machine's start wi...
        │   ├── class TestSecondBlindWholeReviewFindings(unittest.TestCase) # Carbon medium's second blind review of the whole change (12-08).
        │   ├── class TestMachinePreviewExposure(_PreviewCase) # Carbon medium's second blind review: a machine's run kept a person's saved Tailscale and CORS settings, so pointing serve_dir at the reposit...
        │   ├── class TestThirdBlindWholeReviewFindings(unittest.TestCase) # Tests specific fixes for blind-review findings regarding MCP schema exposure and capability routing.
        │   ├── class TestTopologyLedgerFollowsTheDisk(_WorkspaceCase) # Carbon medium's third blind review: a person's delete and a machine's save of the same file go to two resolve jobs; if the machine's ran fir...
        │   └── class TestMachinePreviewExternalPort(_PreviewCase) # Carbon medium's third blind review: a machine's start on a port another process already serves reported the saved port, since a machine's po...
        ├── test_bridge_anchor_invariants.py # Regression and fitness tests for patch anchor matching, blank-line fidelity, no-op detection, chunk blame isolation, and the single patch engine.
        │   └── class TestBridgeAnchorInvariants(unittest.TestCase) # Tests patch anchor matching, no-op detection, chunk isolation, and single-patch engine invariants.
        ├── test_bridge_buttons.py  # Real answers of the bridge shown on the real screen, with the buttons each one gets.
        │   ├── class TestWhatIsOffered(BridgeCase) # Tests which repair buttons appear on the bridge based on whether new text can help resolve failures.
        │   └── class TestTheScreensOwnRules(unittest.TestCase) # Validates the bridge UI logic for determining testable files and handling automated repair suggestions.
        ├── test_bridge_c2_leftovers.py # The cut's c2 items: a pinned RENAME's skipped files, a refused second write call, the landing timeout, the workspace delete's answers, and t...
        │   ├── class TestAPinnedRenameOverEverything(BridgeCase) # Validates renaming behavior when restricted to pinned repositories, including reporting skipped unpinned files.
        │   ├── class TestTheSkippedListThroughALink(BridgeCase) # Tests that symlinked paths to credentials or control files are correctly identified for skipping.
        │   ├── class TestTheSecondAkasaCall(BridgeCase) # KEEP
        │   ├── class TestTheWorkspaceDelete(BridgeCase) # Tests that a failed workspace deletion keeps the workspace and returns an error response.
        │   ├── class TestTheWorkspaceDeleteAnswers(BridgeCase) # The c2r check (both): a delete slower than the wait answered "not deleted", then the folder went.
        │   └── class TestTheC2Survivors(BridgeCase) # Tests RENAME/RELOCATE edge cases, index claim ownership, and stale marker cleanup.
        ├── test_bridge_characterization.py # Phase 1: today's behaviour pinned (ARCHIVE, DELETE, JSON_PATCH, TEXTEDIT, deep search, confirmed candidates, keyframe, human-edit intercept,...
        │   ├── class TestDirectivesThroughTheTransaction(BridgeCase) # Pins behavior for various file directives and patch types within a bridge transaction.
        │   ├── class TestWhichFileAHeaderMeans(BridgeCase) # Characterizes how the bridge maps file headers to identities via deep search and user confirmation.
        │   ├── class TestTheLedger(BridgeCase) # Verifies that the ledger periodically stores keyframe snapshots to record historical states.
        │   ├── class TestTheCaches(BridgeCase) # Ensures the multi-tier cache correctly handles dry-runs, cache hits, and stale data.
        │   └── class TestMovesToAnUnmountedRepository(BridgeCase) # #154.
        ├── test_bridge_chat_wrappers.py # Unit tests verifying that parse_blocks parses two-file patches wrapped in nine web-chat copy/paste variations identically to clean fenced pa...
        │   └── class TestBridgeChatWrappers(unittest.TestCase) # Verifies that parse_blocks handles all nine web-chat wrapper forms identically to a clean fenced patch.
        ├── test_bridge_commit_door.py # Phase 4: one batch of plain operations through akasa's door, whole or not at all, nothing recorded on a refusal.
        │   ├── class TestOneBatch(BridgeCase) # Validates that batch operations are executed atomically through the commit door.
        │   └── class TestTheDoorDecides(BridgeCase) # Tests that the commit door enforces security rules, rejecting unauthorized or invalid batches.
        ├── test_bridge_healer_endings.py # Tests a cut-off reply from the healer
        │   └── def test_bridge_healer_records_exception_on_cutoff(agent_workspace, seed_api_llm_profile) # Verifies that the healer treats cut-off replies as exceptions and stages no changes.
        ├── test_bridge_identities.py # Phase 3: headers and directive ends resolved to identities; checks by identity; unresolvable paths refused; the edge.
        │   ├── class TestHeadersResolveToIdentities(_LinkedCase) # Confirms that file headers and directives are validated against actual file identities.
        │   ├── class TestUnresolvablePathsAreRefused(BridgeCase) # Ensures that patches targeting unresolvable paths are rejected without side effects.
        │   ├── class TestPathsWithNoIdentity(BridgeCase) # Verifies that headers or user selections lacking valid identities are refused.
        │   └── class TestTheEdge(BridgeCase) # External input becomes a canonical URI at the edge; a spelling that isn't one is flagged for a person.
        ├── test_bridge_moved_paths.py # The owner's ruling on finding 1: no path follows an earlier move; the moved path is offered (chain named, person rewrites, agent resends) fo...
        │   ├── class MovedCase(BridgeCase) # Provides helper infrastructure for testing bridge behavior regarding moved file paths.
        │   ├── class TestADirectivesSourceDoesntFollowAMove(MovedCase) # Ensures directives do not automatically follow moved files, requiring user confirmation.
        │   ├── class TestAFileHeaderDoesntFollowAMove(MovedCase) # Checks that file edits do not implicitly follow moved files but offer the new path instead.
        │   ├── class TestAReusedNameIsOfferedTheMovedPathWhenGuarded(MovedCase) # Verifies that reused filenames are correctly redirected to moved targets when appropriate.
        │   ├── class TestRoundF1b(MovedCase) # The f1 check's finds: a RENAME's scope reads the files as they are now in the patch; JSON_PATCH gets the offer; the offer names the file a m...
        │   ├── class TestRoundF1c(MovedCase) # The f1b check's finds: the offer names the moved file only while it is still that file (not one deleted and replaced); a RENAME takes in onl...
        │   ├── class TestRoundF1d(MovedCase) # The f1c check's finds: a new-file block over the moved file ends the offer; a moved path is rewritten, never recorded as a choice; a listed....
        │   ├── class TestRoundF1e(MovedCase) # The f1d check's finds: the offer's "same file" test (no removal, no replacement) stays in the offer's walk, so a patch with no moves still r...
        │   ├── class TestRoundF1eFollowUp(MovedCase) # The f1e check's last find: only the offered path is ignored as a choice, so a new file at a middle name can still be chosen.
        │   ├── class TestAFileOnlyMovesToAFreePath(BridgeCase) # Ensures files only relocate to unoccupied paths and handles file deletion confirmation logic.
        │   └── class TestADeleteAsksWhenTextWouldBeLost(BridgeCase) # Confirms that file deletions trigger user prompts when the operation is potentially destructive.
        ├── test_bridge_parser.py   # Which lines of a patch are markers, in the parser, the chat clean-up and the browser.
        │   ├── def edits(text)     # Extracts valid search-replace edit pairs from parsed patch text, ignoring malformed blocks.
        │   ├── def broken(text)    # Collects error messages from malformed patch blocks discovered during parsing.
        │   ├── def cells_of(text)  # The cells the browser makes of a pasted patch.
        │   ├── def test_an_execute_line_inside_an_edit_is_text_of_the_edit() # A raw task or query example in the text that is edited; only REPLACE ends an edit.
        │   ├── def test_an_edit_closed_by_execute_is_reported_not_dropped() # Verifies that patches missing a closing delimiter are flagged as unclosed rather than silently dropped.
        │   ├── def test_an_underlined_title_after_a_patch_is_prose(closer) # Ensures that markdown-style titles after a patch block are treated as prose, not code blocks.
        │   ├── def test_an_underlined_title_in_a_comment_is_part_of_the_comment() # Validates that titles within comment blocks are correctly parsed as part of the comment content.
        │   ├── def test_every_edit_that_lost_its_search_line_gets_a_cell_too() # Ensures that edit blocks missing a search line are still instantiated as valid UI cells.
        │   ├── def test_an_edit_that_lost_its_search_line_is_still_read(before) # Verifies that edits remain readable by the parser even when their search lines are omitted.
        │   └── def test_a_new_file_cut_off_before_its_end_is_reported() # Checks that new file definitions missing their expected end markers are reported as errors.
        ├── test_bridge_protected_outcomes.py # Tests that what a patch says is what happened: refused protected changes, patches over several files, and cached results.
        │   ├── def disk_full(name) # Patches the VFS to raise an OSError when a file matching the given name is accessed.
        │   ├── def waiting(answer) # Extracts and returns the list of filepaths pending protected changes from a bridge answer.
        │   ├── def cell(uri, cid, search, replace) # Formats a patch cell containing file URI, ID, search pattern, and replacement text.
        │   ├── class TestARefusedProtectedChange(BridgeCase) # Tests the bridge's handling of refused or failed protected file modifications.
        │   ├── class TestTheFlagGoesByTheFilesAPatchChanged(BridgeCase) # Tests that correct flags are applied based on which files a patch modifies.
        │   ├── class TestACachedResultIsTheSameResult(BridgeCase) # Tier 1 keeps a whole file's result.
        │   └── class TestDirectivesReachWhatTheyName(BridgeCase) # Tests that path-based directives and section markers correctly resolve to their targets.
        ├── test_bridge_r4_leftovers.py # Round 4: not_confirmed, unsent flags, authorship per block, the sandwich rule, no whole-queue waits, person_buckets.
        │   ├── class TestNotConfirmed(BridgeCase) # Verifies that protected changes are marked not_confirmed when sync fails or is incomplete.
        │   ├── class TestAuthorshipIsRecordedPerBlock(BridgeCase) # Authorship §1 (round 4): who wrote each block's content, and whether a person okayed it, is on the transaction and on its ledger entry, so a...
        │   ├── class TestRecordAuthorship(unittest.TestCase) # Checks that ownership is correctly assigned to the machine or user based on file provenance.
        │   ├── class TestTheSandwichTest(unittest.TestCase) # Validates the heuristic scoring for mid-block changes to distinguish between user edits and machine heals.
        │   ├── class TestACommittedSyncUnderASlowQueue(BridgeCase) # Ensures syncs complete without unnecessary whole-queue waits when processing individual file commits.
        │   ├── class TestTheSyncJobsErrorPath(BridgeCase) # Confirms error handlers report failures without persisting partial changes from a crashed transaction.
        │   ├── class TestAHeldLiveCall(unittest.TestCase) # The step-down rule (the owner, 12-22): a person's live call whose repair went beyond a match fix steps down to a dry run, whole, and says so...
        │   ├── class TestTopologyNamesAPersonsBuckets(BridgeCase) # Verifies the topology captures specific person-authored buckets during mixed-writer sync operations.
        │   └── class TestTheIndexRoutesUnderASlowQueue(BridgeCase) # Ensures cartographer index routes succeed by awaiting their own writes rather than full queue barriers.
        ├── test_bridge_relocate_named_part.py # RELOCATE moves the part that SYMBOL names, or nothing.
        │   ├── def test_relocate_moves_the_member_of_the_class_that_was_named() # Verifies that RELOCATE successfully moves a specific named class member.
        │   ├── def test_relocate_refuses_a_name_the_file_does_not_define(symbol) # Verifies that RELOCATE refuses to act on symbols not present in the target file.
        │   ├── def test_relocate_asks_which_one_when_a_name_fits_several() # Verifies that RELOCATE reports ambiguity when a name matches multiple symbols.
        │   ├── def test_relocate_takes_the_part_whose_full_name_was_written(symbol, moved) # A top-level function has no longer name, so its own name has to be enough while a method shares it.
        │   ├── def test_relocate_leaves_a_method_that_only_shares_the_name() # The target's Other.go is not the go that arrives, and its being there doesn't mean the move is done.
        │   ├── def test_relocate_adds_a_section_beside_one_with_a_like_heading(ours, theirs, symbol) # Tests RELOCATE's ability to append moved sections next to existing headings with similar identifiers.
        │   ├── def test_relocate_finds_a_section_by_heading_slug_or_id(symbol) # Ensures RELOCATE can identify target sections via various heading formats like IDs or slugs.
        │   ├── def test_relocate_names_the_heading_that_was_probably_meant(symbol) # Verifies that RELOCATE provides helpful error feedback when an ambiguous heading is targeted.
        │   ├── def test_in_markdown_one_move_takes_one_heading_commas_included() # Confirms that markdown RELOCATE operations isolate specific sections without accidentally including neighbors.
        │   ├── def test_in_code_a_list_moves_together_or_not_at_all() # Ensures that code sections listed for relocation move atomically or fail as a single unit.
        │   ├── def test_a_move_is_already_done_only_when_the_target_has_the_whole_name(target, symbol) # Validates that RELOCATE only reports a move as finished if the target fully matches the specified identifier.
        │   ├── def test_relocate_asks_when_two_sections_have_the_heading() # Ensures RELOCATE prompts the user if multiple sections share the same heading identifier.
        │   ├── def test_relocate_leaves_every_other_line_as_it_was(source, symbol, ext, left) # Checks that RELOCATE preserves the integrity and formatting of non-moved surrounding code lines.
        │   ├── def test_relocate_cuts_the_right_lines_whatever_the_line_ends(odd) # Confirms RELOCATE correctly identifies target blocks regardless of various platform-specific line endings.
        │   ├── def test_a_function_is_put_above_the_decorator_that_uses_it() # Verifies that relocated functions are correctly placed before decorators that depend on them.
        │   ├── def test_a_function_goes_between_the_lines_of_its_target_and_changes_none(above, below) # Ensures RELOCATE correctly positions moved functions relative to existing code blocks without causing side effects.
        │   ├── def test_what_belongs_to_the_text_above_stays_there(above) # Verifies that surrounding comments and docstrings are correctly identified as belonging to existing code and are not moved.
        │   ├── def test_a_constant_goes_above_the_use_of_any_name_its_statement_brings() # Verifies that moving a named part correctly relocates its defining constants above the usage site.
        │   ├── def test_a_move_says_which_other_names_its_statement_took_along() # Checks that the move operation correctly reports additional names included in the relocated statement.
        │   └── class TestAMoveOnlyAdds(BridgeCase) # RELOCATE into a target that already has the section or symbol is refused, and nothing is written.
        ├── test_bridge_round2.py   # Round 2 (Opus): a warm cache never skips the edge; one check for every resolved identity; the ledger records what landed; the protected ledg...
        │   ├── class TestACacheHitNeverSkipsTheEdge(BridgeCase) # Verifies that cache hits do not bypass edge validation and ensures transaction flags impact signature generation.
        │   ├── class TestOneCheckForEveryResolvedIdentity(BridgeCase) # Validates that all resolved identity operations, including renames and moves, undergo mandatory security checks.
        │   ├── class TestTheLedgerRecordsWhatLanded(BridgeCase) # Ensures the ledger accurately tracks only committed file changes and handles partial failures correctly.
        │   └── class TestTheWorkspaceShutdown(BridgeCase) # Confirms that workspace deletion requests correctly trigger system shutdown events when authorized.
        ├── test_bridge_round2b.py  # Round 2 (Fable): destinations taken as written; scheme-less RENAME scope; outside every repository; tests for snapshot, CRLF, the concurrenc...
        │   ├── class TestDestinationsAreTakenAsWritten(BridgeCase) # Ensures file destinations are strictly followed, even during complex move sequences that swap file identities.
        │   ├── class TestTheEdgeForRenameScopes(BridgeCase) # Validates that rename scopes missing a protocol prefix are rejected as invalid URIs.
        │   ├── class TestOutsideEveryRepository(BridgeCase) # Confirms that file operations targeting paths outside registered repositories are explicitly refused.
        │   └── class TestRulesWithTeeth(BridgeCase) # Tests strict constraints including identity checks, concurrency guards, CRLF handling, and workspace boundaries.
        ├── test_bridge_stages.py   # Phase 2: the transaction object, the resolvers' ordered list (with the moved-path resolver), the cache counters.
        │   ├── class TestTheTransactionObject(unittest.TestCase) # Validates that BridgeTransaction correctly initializes surface metadata and enforces pinned repository limits.
        │   ├── class TestTheResolvers(unittest.TestCase) # Verifies the ordered registration of all required block resolvers used in transaction processing.
        │   └── class TestCacheCounters(BridgeCase) # Monitors and validates bridge cache performance metrics across different lookup tiers.
        ├── test_bridge_textedit.py # TEXTEDIT keeps the file's spaces, and asks instead of guessing.
        │   ├── def edit(content, search, replace) # Helper function that applies a text edit in memory using silent mode.
        │   ├── def test_other_leading_spaces_leave_the_lines_own(spaces) # Confirms that leading spaces in search/replace blocks do not alter existing line indentation.
        │   ├── def test_every_line_of_a_longer_edit_keeps_its_own_indentation(search, replace, unit) # Ensures multi-line edits preserve individual line indentation levels and spacing units.
        │   ├── def test_lines_put_in_and_taken_out_leave_the_others_where_they_are(search, replace, new) # Verifies that adding or removing lines does not impact the positioning of surrounding code.
        │   ├── def test_a_new_line_is_never_put_at_a_guessed_depth(content, search, replace) # Ensures that ambiguous edits without clear indentation are rejected rather than guessing.
        │   ├── def test_a_longer_edit_that_fits_two_places_asks() # Verifies that ambiguous edits matching multiple locations trigger a confirmation prompt.
        │   ├── def test_spaces_around_the_edit_that_the_file_has_not_are_no_part_of_it() # Confirms that extraneous spaces around search patterns are ignored during matching.
        │   ├── def test_an_edit_of_the_indentation_itself_is_kept() # Ensures that modifications explicitly targeting indentation levels are correctly applied.
        │   ├── def test_a_wrapped_sentence_is_found_and_keeps_its_line_ends(search) # Verifies that text edits handle wrapped lines correctly while preserving line endings.
        │   ├── def test_two_places_are_never_settled_by_taking_the_first() # Ensures that ambiguous edits are never automatically resolved by selecting the first match.
        │   ├── def test_a_whole_line_counts_before_a_part_of_a_longer_one() # Verifies that exact line matches are prioritized over partial matches during edit resolution.
        │   └── class TestInAPatch(BridgeCase) # Tests patch-based integration scenarios for text editing and file modifications.
        ├── test_bulk_actions_js.py # What bulk move, archive and delete send, and what the browser says by the server's answer.
        │   ├── def test_a_bulk_move_or_archive_that_was_taken_whole_counts_every_item(done, answer) # Verifies UI feedback for successful bulk move or archive operations involving multiple items.
        │   ├── def test_a_bulk_action_sends_each_item_and_marks_what_leaves_and_arrives(done, action, arriving) # The file list shows a queued change by these marks.
        │   ├── def test_a_move_and_a_delete_queued_offline_stay_two_requests() # The server refuses a batch that does both.
        │   ├── def test_a_bulk_move_or_archive_done_in_part_names_the_rest(done) # Checks that bulk operations report partial success and correctly identify refused items.
        │   └── def test_a_file_that_landed_on_a_refused_ones_place_does_not_count_for_it(done) # Another item's new place can be the refused item's own path.
        ├── test_canonical_uris.py  # Unit tests for canonical URI enforcement, InSetuURI normalization, and legacy ledger migrations.
        │   └── class TestCanonicalURIs(unittest.TestCase) # Tests canonical URI enforcement, InSetuURI normalization, and legacy database ledger migration.
        ├── test_cartographer_and_bridge_ast.py # Unit tests for Cartographer AST symbol extraction, 3-tier waterfall indexing, and Yomama RELOCATE/RENAME.
        │   └── class TestCartographerAndBridgeAst(unittest.TestCase) # Tests AST symbol extraction, 3-tier indexing, and Yomama RELOCATE/RENAME operations.
        ├── test_cartographer_file_descriptions.py # Tests that the Cartographer derives file descriptions from docstrings instead of leaving placeholders.
        │   ├── class TestDescribeSourceFile(unittest.TestCase) # describe_source_file derives a description from the file itself (docstrings, leading comments, frontmatter, metadata), never symbol docs.
        │   └── class TestMapRepositoriesFileFallback(unittest.TestCase) # Tests Cartographer's logic for generating file descriptions, preserving manual index edits, and handling enrichment.
        ├── test_cartographer_index_claim.py # Checks the CODE_INDEX.md claim: the first workspace to map claims the index, a workspace with other rules leaves it alone, matching rules ma...
        │   └── class TestIndexClaim(unittest.TestCase) # may_write_index arbitrates CODE_INDEX.md writes through a claim file in the clone's git directory.
        ├── test_cartographer_markers.py # New: markers leave the index, migration, editing verifies, the deterministic and LLM passes, when, the queue, and who may start a run.
        │   ├── class TestMarkersLeaveTheIndex(unittest.TestCase) # The same isolated one-repository workspace as the file-description tests, without their tests.
        │   ├── class TestMarkerRoutes(unittest.TestCase) # Verifies that marker index management routes are restricted from automated machine execution.
        │   └── class TestMarkersReviewFixes(TestMarkersLeaveTheIndex) # The paired check's findings (Fable and Opus, 12-17), each reproduced before its fix.
        ├── test_child_env.py       # S3 tests: purposes, credential stripping for repository code, per-repository passthrough, a real env run showing no token or key, preview's...
        │   ├── class TestChildEnvPurposes(_EnvCase) # Validates environment inheritance and credential filtering based on command purpose.
        │   ├── class TestRepositoryProcesses(_EnvCase) # Preview servers and test runners use repo_code, and a real child sees neither the token nor a key.
        │   └── class TestChildEnvAndFetchRules(unittest.TestCase) # CHILD_ENV_MANDATE, OUTBOUND_FETCH_MANDATE and REMOTE_CODE_URL_BAN flag the raw patterns outside their homes.
        ├── test_claude_cli_disabled.py # The claude CLI driver starts nothing and no setup offers it.
        │   └── class TestClaudeCliDriverIsDisabled(unittest.TestCase) # Ensures the Claude CLI driver is fully disabled and removed from system configurations.
        ├── test_codemirror_bundle.py # Genesis unit test suite verifying the CodeMirror bundle manifest, absence of stale files or CDN specifiers, and Node.js parser execution acr...
        │   └── class TestCodeMirrorBundle(unittest.TestCase) # Every file in static/vendor/codemirror/ is accounted for, free of CDN shims, and parses samples in Node.
        ├── test_column_band_rule.py # Unit coverage for RAW_BAND_WIDTH_BAN (fails against the rule as it was).
        │   └── class TestColumnBandFitnessRule(unittest.TestCase) # Verifies RAW_BAND_WIDTH_BAN enforces docs/models/column_bands.md without comment false positives.
        ├── test_config_cascade.py  # Unit tests for the 3-tier configuration cascade, secret encryption, and lazy migration.
        │   ├── class TestConfigurationCascade(unittest.TestCase) # Tests the 3-tier configuration hierarchy, secret management, and lazy migration logic.
        │   └── class TestPublicLoadKeepsTheLegacyPort(unittest.TestCase) # Verifies public-origin config loads preserve config.json's legacy port when migration is skipped.
        ├── test_configured_repos_only.py # #142: only configured repositories resolve.
        │   └── class TestOnlyConfiguredRepositoriesResolve(unittest.TestCase) # get_repo_path resolves only configured repositories and raises UnknownRepository for any other name.
        ├── test_context_assemble_endings.py # Tests a cut-off reply while context is gathered
        │   └── def test_assemble_context_payload_fails_on_cutoff_in_llm_scout(agent_workspace, seed_api_llm_profile) # Tests that context assembly via llm_scout fails if the LLM output is cut off.
        ├── test_context_part_packing.py # Tests that a context block too large for one part is split across consecutive parts nothing else interrupts, within the byte limit.
        │   └── class TestContextPartPacking(unittest.TestCase) # Split blocks read back whole from consecutive parts, within the byte limit.
        ├── test_core_module_folders.py # Tests for the rule that no new file may sit loose in insetu/core.
        │   ├── def repo(tmp_path)  # A repository whose insetu/core holds a module folder, its __init__.py and the listed files.
        │   ├── def test_insetu_has_no_loose_core_file_beyond_the_listed_ones() # Verifies that no undocumented files exist in the insetu/core directory.
        │   ├── def test_module_folders_listed_files_and_dot_files_pass(repo) # Ensures that documented module files and hidden system files pass folder validation.
        │   ├── def test_a_new_loose_file_is_reported(repo, name) # Checks that adding an undocumented loose file to insetu/core correctly triggers a report.
        │   ├── def test_a_listed_file_that_moved_has_to_come_off_the_list(repo) # Validates that moving a listed file results in a report until the list is updated.
        │   ├── def test_a_violation_is_reported_only_when_asked(repo, monkeypatch) # Confirms that CORE_MODULE_FOLDER_MANDATE violations are only reported when explicitly requested.
        │   └── def test_the_fitness_run_reports_the_rule(monkeypatch) # Verifies that the fitness test suite triggers folder structure reporting.
        ├── test_dag_fault_quarantine.py # Behavioral unit tests verifying Two-Tier DAG-Aware Fault Quarantine across Tier 2 Core modules and Tier 3 extensions.
        │   └── class TestDagFaultQuarantine(unittest.TestCase) # Verifies that a fault in a non-foundational Core module or Tier 3 extension quarantines only its DAG dependents.
        ├── test_delete_messages_js.py # What the browser says and keeps on screen after a delete, by the server's answer.
        │   ├── def test_a_single_delete_that_was_taken_closes_the_file(answer) # Verifies that accepted delete operations close the target file and show appropriate UI toasts.
        │   ├── def test_a_single_delete_held_for_a_person_says_so_and_keeps_the_file() # Confirms that pending delete requests notify the user and keep the file open.
        │   ├── def test_a_bulk_delete_that_was_taken_whole_counts_every_item(answer) # Ensures bulk delete success messages accurately count items and update the UI.
        │   ├── def test_a_bulk_delete_done_in_part_names_the_rest_and_keeps_it(path, reason, extra) # Verifies partial bulk delete reporting and keeping of refused/held items.
        │   ├── def test_saving_a_protected_file_keeps_its_own_message() # Its answer says `protected` too, but it was written.
        │   ├── def test_a_delete_held_for_a_person_keeps_the_editor_open(editor) # Ensures that held delete requests do not close the editor for the associated file.
        │   └── def test_a_delete_that_was_taken_closes_the_editor(editor, window, answer) # Confirms that completed deletes close the corresponding editor window.
        ├── test_dev_exec_exposure.py # Tests that MCP neither lists nor calls dev.exec and that routines cannot use it.
        │   └── class TestDevExecExposure(unittest.TestCase) # Tests that dev.exec is neither listed nor callable by MCP and is banned in routines.
        ├── test_dev_telemetry_and_scrubbing.py # Unit tests verifying S9 secret scrubbing in dev error logs, dev/client_error ingestion, dev/metrics payload truncation, and extension Bounde...
        │   ├── def test_a_secret_that_holds_another_is_removed_whole() # Whatever the order they are stored in.
        │   ├── class TestDevTelemetryAndScrubbing(unittest.TestCase) # Verifies S9 secret scrubbing on dev.db error tables, client_error ingestion, bounded get_dev_metrics previews, and extension BoundedCache pu...
        │   └── class TestDevModeGate(unittest.TestCase) # Dev routes switch on only with a restart: enabling dev in config at runtime does not open them.
        ├── test_direct_write_rule.py # Round 4: DIRECT_WRITE_BAN catches each write form and stays quiet on reads.
        │   └── class TestTheDirectWriteRule(unittest.TestCase) # Detects and bans unauthorized direct file writes while allowing safe read operations.
        ├── test_directives.py      # New test suite verifying 4-tier directive assembly, acceptance logic, and protected target configuration.
        │   └── class TestDirectivesAndAcceptance(unittest.TestCase) # Verifies 4-tier directive assembly, attestation acceptance, route guards, and S8 VFS protection.
        ├── test_editor_vendorize.py # S4 tests: bundled and local language descriptors resolve, local entries cannot shadow bundled ids, unknown packs are not downloaded, and invalid names are refused.
        │   └── class TestEditorVendorize(unittest.TestCase) # Bundled and local descriptors resolve; local entries cannot shadow bundled ids; unknown packs are not downloaded; invalid names are refused.
        ├── test_exec_route_exposure.py # Tests that command-running routes are hidden from MCP and banned in routines, that the exec-route fitness rule holds and finds a route throu...
        │   ├── class TestExecRoutesAreHidden(unittest.TestCase) # Verifies that command-running routes are hidden from MCP and banned in routines.
        │   ├── class TestExecRouteFitnessRule(unittest.TestCase) # EXEC_ROUTE_RISK_MANDATE holds on the tree and catches workers, git subcommands, unsafe -c options, aliased sinks, and nested/stacked routes.
        │   ├── class TestExecRouteRuleAcrossModules(unittest.TestCase) # #129: a route that reaches a command through a function in another module is found.
        │   ├── class TestCronicCrontab(unittest.TestCase) # No schedule or path can add a crontab line or a command of its own.
        │   ├── class TestCronicApproval(unittest.TestCase) # A job runs only with the script content a person approved, and cron itself refuses a script edited afterwards.
        │   └── class TestDevSqlIsReadOnly(_StoreCase) # The dev SQL console reads; it never writes, changes a schema, sets a pragma, attaches a file or creates a database.
        ├── test_ext_preview_unit.py # Unittest suite for passive framework detection and preview server lifecycle.
        │   ├── class TestExtPreviewUnit(unittest.TestCase) # Tests passive framework detection and the lifecycle of the extension preview server.
        │   ├── def test_every_static_server_launch_runs_isolated() # Verifies that all static server launches include the -I flag to prevent standard library shadowing.
        │   └── def test_preview_first_start_takes_the_first_free_port_of_the_apps_range(agent_workspace, monkeypatch, app_auto_ports) # Verifies that the preview server allocates the first available port within the allowed range.
        ├── test_fallback_bridge.py # Unit tests for the Lifeboat recovery bridge block parser, genesis patches, and recovery endpoints.
        │   └── class TestFallbackBridge(unittest.TestCase) # Tests the recovery bridge block parser, genesis patches, and lifeboat-specific endpoints.
        ├── test_filesystem_observer.py # Which file changes made outside inSetu its filesystem observer passes on.
        │   └── def test_a_test_run_is_not_an_edit(tmp_path) # pytest rewrites its cache in the repository on every run; the edit beside it is still seen.
        ├── test_forwarded_header_rule.py # Tests the FORWARDED_HEADER_MEMBRANE fitness rule that keeps forwarding-header reads in akasa.
        │   └── class TestForwardedHeaderMembraneRule(unittest.TestCase) # S1: inSetu never reads client-identity forwarding headers; akasa's classify_peer() is the single source of truth.
        ├── test_fs_refused_writes.py # What the file routes answer when a write is refused (403 with the reason, nothing changed) and when it fails (500).
        │   ├── def upload_of()     # The form that uploads a file over each of `uris`, in the first one's folder (fs.upload takes no JSON).
        │   ├── class RefusedWriteCase(unittest.TestCase) # A repository with a file read-only in a session, and the file routes over HTTP.
        │   ├── class TestFsRefusedWrites(RefusedWriteCase) # Validates behavior for various file system write refusal scenarios (403/500 errors).
        │   └── class TestTicketAndSkillRefusedWrites(RefusedWriteCase) # The tracker's and skills' routes answer every Exception with a 500, a refusal aside.
        ├── test_fs_taken_names.py  # The four routes, batches, queued writes, two requests at once, letter case, and what a refusal tells.
        │   ├── def move(src, dest) # Returns a dictionary defining a move action between a source and a destination file path.
        │   ├── def new_file(uri, content) # The save of a file that wasn't there when the person wrote it.
        │   └── class TestATakenNameIsRefused(RefusedWriteCase) # Tests that VFS name collisions and protected file/folder rules result in refusals across various patch scenarios.
        ├── test_git_branch_identity.py # Tests for branch identity against real temporary repositories and a bare remote with global git config off: gone upstreams, no push recreati...
        │   ├── def git(cwd)        # Executes a git command in the specified directory with global configuration disabled.
        │   ├── def runner(cwd)     # The runner shape the helpers take: run(args, check=False, timeout=None) -> CompletedProcess.
        │   ├── def remote_heads(bare) # Lists the head references available in a bare git repository.
        │   ├── class RepoCase(unittest.TestCase) # Provides a temporary repository environment for testing git branch tracking and identity logic.
        │   ├── class TestReadBranchIdentity(RepoCase) # Validates the detection of branch names, upstream status, and remote defaults in various git states.
        │   ├── class TestPushNeverRecreatesAGoneUpstream(RepoCase) # Verifies that git push attempts are rejected when the remote upstream branch has been deleted.
        │   ├── class TestTrackRemoteDefault(RepoCase) # Tests logic for syncing local branches to follow a new remote default branch after upstream changes.
        │   ├── class TestStaleBranchCleanup(RepoCase) # After moving to main, a local master left behind can be deleted, but only after a warning about its own work.
        │   ├── class TestRefreshWhenShown(RepoCase) # Opening the Git tab refreshes remote branches, at most once per interval, so a gone upstream shows.
        │   ├── class TestPreviewIncoming(RepoCase) # Fetch & Pull's preview, moved out of engine_git unchanged in behaviour.
        │   ├── class FakeExec      # Wraps subprocess execution to inject mandatory git environment variables during testing.
        │   ├── def fake_ctx(repo_paths, configured, settings, payload, ...) # A real ExtensionContext subclass, so the SDK's worker wrapper accepts it, with only what git workers touch.
        │   ├── class TestSecondReviewFixes(RepoCase) # Fixes from the insetu blind review of the branch identity work.
        │   ├── class TestThirdReviewFixes(RepoCase) # Fixes from the second insetu blind review of the branch identity work.
        │   ├── class TestFourthReviewFixes(RepoCase) # Fixes from the third insetu blind review of the branch identity work.
        │   ├── class TestFifthReviewFixes(RepoCase) # Fixes from the fourth insetu blind review of the branch identity work.
        │   ├── class TestBranchRouteValidation(unittest.TestCase) # The new branch routes refuse what they cannot use with a 400, before any job is queued.
        │   ├── class TestGitTabJs(unittest.TestCase) # The Git tab's branch UI in Node through insetu's ESM loader, with the store and API stubbed.
        │   ├── class TestPublishBranchName(unittest.TestCase) # Tests the naming conventions used when publishing new local branches to a remote repository.
        │   ├── class TestPublishToRemote(RepoCase) # Validates the workflow for initializing and publishing local repositories to a bare remote.
        │   ├── class TestMessages(unittest.TestCase) # Ensures user feedback messages for git upstream issues are accurate and context-aware.
        │   └── class TestStatusReportsIdentity(RepoCase) # The status route carries the identity, and a gone upstream is not shown as in sync.
        ├── test_git_diff_sieve.py  # New: the anchored vendor pattern, name rules at any depth, extensions, exceptions and force-includes apply to diffs as they do to topology.
        │   └── class TestDiffsFollowTheSieve(unittest.TestCase) # Anchored ignore patterns, exceptions, force-includes and extensions apply to diffs exactly as to topology.
        ├── test_git_fsmonitor_off.py # #142: every git command line sets core.fsmonitor=false, and a hostile .git/config runs nothing.
        │   ├── class TestEveryGitCallTurnsFsmonitorOff(unittest.TestCase) # Every git command line in insetu starts with the safe prefix, and no git shell strings appear.
        │   ├── class TestToolEnvironmentCarriesTheGitSettings(unittest.TestCase) # child_env("tool") appends the two git settings after any already given; a person's shell gets none.
        │   └── class TestFsmonitorDoesNotRun(unittest.TestCase) # With a hostile .git/config, insetu's git runner and topology's listing run nothing; a planted bare repository is refused.
        ├── test_import_order.py    # Ensures every core entry point imports first in a fresh interpreter (sdk/utils_core cycle).
        │   └── class TestImportOrder(unittest.TestCase) # Every core entry point must import cleanly as the FIRST insetu import of a fresh interpreter (sdk <-> utils_core cycle).
        ├── test_js_behavioral_units.py # Behavioral unit tests executing real frontend ES modules (insetu_sdk.js, ui_file_tree.js, fs.js, bridge.js) in Node via js_loader.mjs withou...
        │   └── class TestJsBehavioralUnits(unittest.TestCase) # Executes frontend ES modules in Node.js to verify URI, file tree, manifest, and Bridge state machines.
        ├── test_key_files_wait.py  # Tests for a machine's patch to a file that holds a stored secret.
        │   ├── def textedit(uri, body) # Generates a formatted TEXTEDIT command string for a specific file URI.
        │   ├── def json_patch(uri, body) # Generates a formatted JSON_PATCH command string for a specific file URI.
        │   ├── def told(answer)    # An answer without what is new in every transaction, or that names the patch itself.
        │   ├── class KeyFileCase(BridgeCase) # Base test class for verifying patch operations on files containing stored secrets.
        │   ├── class TestTheMachinesAnswer(KeyFileCase) # Tests the handling of machine-generated patches targeting sensitive key files.
        │   ├── class TestOtherFilesInThePatch(KeyFileCase) # Tests patch scenarios involving both plain files and sensitive key files.
        │   ├── class TestWhatThePersonSees(KeyFileCase) # Tests the user-facing confirmation process for pending protected changes.
        │   └── class TestEveryoneElse(KeyFileCase) # Tests interaction logic between human patches, machine patches, and the waiting system.
        ├── test_languages_symbol_lookup.py # Finding a named part of a file, for every language.
        │   ├── def either_way(request) # tree-sitter is an optional install, so what holds with it has to hold without it.
        │   ├── def test_a_javascript_member_comes_from_the_owner_that_was_named(either_way, file, name, lines) # Another class's member of the same name never comes instead.
        │   ├── def test_a_javascript_member_ends_where_the_parser_says() # The text rule stops too early in a body like this one, so the parser decides when there is one.
        │   ├── def test_a_part_that_cannot_be_cut_out_is_not_found(either_way, file, name) # A wrong or empty answer here makes RELOCATE cut other code, or report a move it didn't make.
        │   ├── def test_a_bare_name_is_every_part_with_that_name_top_level_first(either_way, file, name, parts) # Verifies that searching for a name returns all matching parts, prioritizing top-level definitions.
        │   ├── def test_a_single_answer_is_the_first_of_all_the_parts(file, name) # cartographer.extract and the stale-comment check take one answer, so the order decides which.
        │   ├── def test_every_language_answers_both_ways(ext) # A name nobody has: an empty list and None, from the same contract, with nothing to check for first.
        │   ├── def test_a_heading_is_matched_by_its_text_then_its_slug_then_a_part_of_it(name, lines) # Verifies that markdown headings are correctly resolved via text match, slug, or partial match.
        │   └── def test_the_lookup_takes_every_name_that_scope_boundaries_lists(file) # A search prints these names, so each has to bring its own lines back.
        ├── test_legacy_migration_failures.py # A refused migration write is logged, not swallowed (red before this change).
        │   ├── class TestLegacyMigrationWriteFailures(unittest.TestCase) # Verifies refused legacy boot migration writes log warnings and emit system_error without touching stdout.
        │   └── class TestConfigLoadMigrationWriteFailures(unittest.TestCase) # Verifies refused config-load migration writes log, emit system_error, and still hydrate cfg.
        ├── test_lifeboat_auth.py   # S8: the lifeboat shares the app's durable token, checks Host, and keeps reads and writes inside the workspace.
        │   ├── class TestLifeboatCredentials(_LifeboatCase) # The lifeboat accepts the app's durable session token, so a signed-in phone keeps working after a crash.
        │   ├── class TestLifeboatHostCheck(_LifeboatCase) # DNS-rebinding guard: loopback, *.ts.net and configured hosts only.
        │   └── class TestLifeboatReadContainment(_LifeboatCase) # /download and /api/fs/list stay inside the workspace, follow symlinks, and never expose the credential store.
        ├── test_lifeboat_targets.py # The lifeboat resolves vfs:// patch targets like the main bridge and never writes outside the workspace.
        │   └── class TestLifeboatTargets(unittest.TestCase) # The lifeboat resolves vfs:// patch targets like the main bridge and never writes outside the workspace.
        ├── test_lit_template_rules.py # Tests that Lit ${...} bindings are stripped before sutram-btn label matching.
        │   └── class TestLitTemplateRuleHelpers(unittest.TestCase) # The sutram-btn label rule must not mistake '=>' inside a Lit binding for the end of the tag.
        ├── test_llm_call_endings.py # Tests how a reply ends, for each driver and for llm.complete
        │   ├── def test_driver_endings_classified_and_recorded(agent_workspace, seed_api_llm_profile, driver, scenario, ...) # Each API driver maps finished (including lenient SSE framing and falsy error fields), cut-off, refused, dropped, unknown, and unstated endin...
        │   ├── def test_in_stream_error_after_partial_text_fails(agent_workspace, seed_api_llm_profile, driver, scenario, ...) # An in-stream error event fails llm.complete on all three providers as dropped, preserving the provider's error message without internal meta...
        │   ├── def test_cutoff_with_output_schema_makes_one_request(agent_workspace, seed_api_llm_profile) # A cut-off reply on a call with an output_schema fails immediately after one provider request instead of retrying for a better format.
        │   ├── def test_schema_retry_empty_failure_does_not_bleed_prior_response(agent_workspace, seed_api_llm_profile, second_attempt_mode, expected_status, ...) # A schema-retry attempt that fails with empty text records an empty response_excerpt rather than leaking attempt 1's text.
        │   ├── def test_run_single_inference_returns_two_tuple_with_ending_and_partial(scenario, expected_ending) # Verifies that _run_single_inference returns a 2-tuple where an unfinished reply includes ending and partial text.
        │   ├── def test_chat_completions_stream_wire_contract(agent_workspace, seed_api_llm_profile, driver, scenario, ...) # Verifies that the chat completions stream wire contract provides text and [DONE] while correctly signaling errors.
        │   ├── def test_stream_yields_chunks_incrementally_without_blank_lines(driver) # Each streaming driver yields text deltas as they arrive even when the server omits blank lines between SSE events.
        │   ├── def test_error_without_closing_blank_line_is_reported(last_lines, then_breaks, expected_error) # Verifies that stream errors without blank lines are reported at the end of the stream.
        │   ├── def test_schema_retry_records_how_the_last_reply_ended(agent_workspace, seed_api_llm_profile, second_reply, expected_status) # A retry for the format records how its own reply ended, not how the first one did.
        │   └── def test_llm_decide_fails_on_cutoff_reply(agent_workspace, seed_api_llm_profile) # llm.decide treats a cut-off reply from llm.complete as a failure rather than returning partial decision JSON.
        ├── test_llm_contract_endings.py # Tests that a cut-off reply fails the turn at each of the contract's calls
        │   ├── def test_llm_contract_fails_on_cutoff_under_code_and_auto(agent_workspace, seed_api_llm_profile, mode, call_site) # Tests that contract call sites fail appropriately when the LLM response is cut off.
        │   └── def test_web_chat_handoff_records_empty_ended(agent_workspace) # Guard: a resumed web_chat handoff writes its llm_telemetry row with ended='' rather than 'complete'.
        ├── test_llm_pool_precedence.py # Tests LLM routing precedence: saved pool, then explicit legacy settings, then the default pool.
        │   └── class TestLlmPoolPrecedence(unittest.TestCase) # Routing precedence: saved pool/profiles, then explicitly saved legacy settings, then the schema's default pool.
        ├── test_llm_telemetry.py   # Tests for saving the record of a model call: what it keeps, and what happens when saving fails.
        │   ├── def other_connection(agent_workspace) # Another thread's connection to the workspace's llm.db.
        │   ├── def test_an_unsaved_record_is_reported_and_the_call_still_answers(agent_workspace, seed_api_llm_profile, caplog) # A warning in the log and one system error, both without the prompt or the reply.
        │   ├── def test_an_excerpt_keeps_no_part_of_a_secret(agent_workspace, field, limit, column) # Wherever the excerpt ends: before, inside or right after the secret.
        │   ├── def test_a_providers_error_isnt_cut_before_it_is_scrubbed(agent_workspace, seed_api_llm_profile) # A provider's answer may repeat a secret anywhere in the part that the record keeps.
        │   ├── def test_a_failing_report_doesnt_break_the_call(agent_workspace) # Guard: whatever goes wrong with the report itself, the caller keeps its reply.
        │   ├── def test_later_records_are_saved_after_one_that_failed(agent_workspace, other_connection) # A save that met a lock leaves nothing open on its connection, so reads and other writers can't block the next one.
        │   └── def test_a_failed_clean_up_keeps_the_record_and_says_so(agent_workspace, caplog) # The record is saved before old ones are cleared: a clean-up that fails isn't reported as a lost record.
        ├── test_machine_authority.py # What machines may do, against the real app: no route returns a secret, MCP exposure and the routine ban agree, hidden capabilities aren't ca...
        │   ├── def run_scenario(name, timeout, env) # Executes a machine scenario subprocess and parses the JSON result from its stdout.
        │   ├── class TestMachineAuthority(unittest.TestCase) # Tests security boundaries, MCP exposure, origin constraints, and repository access protections for machines.
        │   └── class TestSettingsActionsInTheBrowser(unittest.TestCase) # The settings hub's action handler (ui_system_settings.js), run in Node.
        ├── test_macro_escapes.py   # Tests that transport macros expand in files documenting them, literal tokens via brace macros, and lifeboat parity.
        │   └── class TestMacroEscapes(unittest.TestCase) # The namespaced transport macro always expands, even in files that document it, and both bridges agree.
        ├── test_model_secrets.py   # Tests for scrubbed model calls, contexts and MCP answers, and for markers in patches and saves.
        │   ├── def conf(workspace) # alpha/conf.py, holding the stored key.
        │   ├── def test_a_call_sends_no_stored_key(workspace, seed_api_llm_profile, driver) # Verifies that LLM completions do not leak sensitive keys when called.
        │   ├── def test_a_second_try_sends_no_stored_key(workspace, seed_api_llm_profile) # A reply that doesn't fit its schema goes back to the model with what was wrong.
        │   ├── def test_a_streamed_chat_sends_no_stored_key(workspace, seed_api_llm_profile, driver) # Ensures streamed chat completions do not expose stored keys in outgoing traffic.
        │   ├── def test_the_words_beside_a_recording_hold_no_stored_key(workspace, seed_api_llm_profile) # Confirms transcription requests containing secrets are scrubbed before being sent.
        │   ├── def test_parts_of_a_message_are_scrubbed_too(workspace, seed_api_llm_profile) # A message's content can be a list of parts; numbers and nothing at all go as they are.
        │   ├── def test_only_insetus_own_secrets_are_scrubbed(text, scrubbed) # Nothing is guessed from where it stands; and a text a caller has scrubbed already isn't changed on its way to the model.
        │   ├── def test_a_web_chat_prompt_holds_no_stored_key(workspace, says, asked) # Verifies that sensitive API keys are scrubbed from all chat prompts and fields.
        │   ├── def test_nothing_joins_a_web_chat_prompt_after_the_scrub(workspace, schema, refused, monkeypatch) # With all its parts in it, the prompt that the chat page gets, from the turn and on a reload, is an answer of the scrub to the character.
        │   ├── def test_a_key_replaced_while_the_turn_runs_stays_out_as_the_new_one_does(workspace, monkeypatch) # Ensures that updated API keys remain hidden during turn execution even when replaced in settings.
        │   ├── def test_the_chat_page_hands_over_the_prompt_as_it_got_it() # What the page's prompt menu gets, for its Copy, Download and Share, is the branch's own prompt to the character.
        │   ├── def test_a_compiled_context_holds_no_stored_key(conf) # Whole blocks are scrubbed, so a key where a large file is split leaves no piece.
        │   ├── def test_an_mcp_answer_holds_no_stored_key(conf, method, params, secret) # Validates that MCP tool responses scrub sensitive keys from their output payloads.
        │   ├── def test_a_failed_call_says_why_without_the_key(workspace, seed_api_llm_profile, driver, route) # Checks that error messages for failed calls omit the secret even when the error contains it.
        │   ├── def test_a_long_answer_from_the_provider_is_cut_after_it_is_scrubbed(workspace, seed_api_llm_profile) # Verifies that long provider responses are truncated correctly after secret scrubbing.
        │   ├── def test_the_healer_sees_the_marker_and_cannot_write_it_over_the_key(conf, seed_api_llm_profile) # Ensures the AI healer avoids overwriting file content containing secrets marked as sensitive.
        │   ├── def test_the_copied_repair_prompt_holds_no_stored_key(conf) # Copy Repair Prompt goes to a web chat: what it copies passes through insetu's own scrub first, and nothing is copied when that fails.
        │   ├── def test_offline_the_repair_prompt_is_not_queued() # An answer that comes later is no use, and the text would wait in the browser unscrubbed.
        │   ├── def test_a_patch_that_puts_the_marker_over_the_key_is_refused(conf, how, dry_run) # Confirms that patches attempting to replace or overwrite protected secrets are blocked.
        │   ├── def test_other_patches_to_such_a_file_go_in(conf, before, text, after) # A change beside the key, words about the marker, taking the key out, and putting it back.
        │   ├── def test_only_the_files_that_take_the_marker_are_named(conf) # A marker that only moves along with its file isn't written over anything, and a file changed beside it isn't at fault.
        │   ├── def test_a_refused_patch_to_a_protected_file_waits_for_no_one(conf) # Verifies that blocked patches to sensitive files do not require extra confirmation steps.
        │   ├── def test_an_earlier_refusal_keeps_its_own_reason(conf) # A machine with no session of a person's hears that, not what the file holds.
        │   ├── def test_one_of_two_copies_of_the_key_is_enough(conf) # Checks that existence of any secret copy is sufficient to block unauthorized modifications.
        │   ├── def test_the_other_markers_are_held_back_the_same_way(conf, before, marker, monkeypatch) # Encrypted values and the session's own token are hidden from a model as stored keys are.
        │   ├── def test_a_save_that_puts_the_marker_over_the_key_is_refused(conf, based) # Validates that file saves attempting to overwrite protected secrets are rejected.
        │   ├── def test_a_refused_autosave_is_shown() # The editor saves while the person types; without a word they would lose what they type next.
        │   ├── def test_a_merged_save_is_judged_by_what_it_would_write(conf) # The file changed meanwhile: the merge would bring in the marker.
        │   ├── def test_a_save_begun_before_the_key_went_in_keeps_the_key(conf) # The editor still holds the marker; the key was put in meanwhile, and the merge keeps it.
        │   └── def test_other_saves_of_such_a_file_go_in(conf, content) # Confirms that legitimate file saves proceed normally without triggering secret protection.
        ├── test_new_files_js.py    # Tests what the page sends for a new file, and what happens to it when the server refuses it.
        │   ├── def test_every_screen_that_makes_a_file_says_that_there_was_none() # Ensures new file creation screens correctly indicate the absence of a base hash.
        │   ├── def test_a_refused_new_file_keeps_its_window_and_text_open() # Verifies that rejected new file creations retain the user's text and open UI state.
        │   ├── def test_text_typed_while_a_new_file_waits_in_the_queue_is_still_a_new_file() # Ensures updates to queued new files maintain their status as new creations.
        │   ├── def test_a_new_file_does_not_take_the_place_of_a_save_that_waits() # The queue keeps one save per file, and the base of the first: the new text would replace the file without asking.
        │   ├── def test_a_new_file_does_not_take_the_name_of_an_open_file() # The open file's next save would take its place in the queue, and its text would be gone.
        │   ├── def test_a_delete_behind_a_refused_new_file_is_kept_for_the_person() # It would delete the file that has the name.
        │   ├── def test_a_refused_new_file_that_is_still_open_stays_a_new_file() # On the base of the file that has the name, its next save would be merged into that file, or replace it.
        │   └── def test_the_person_is_told_when_a_new_file_from_the_queue_is_refused() # They saw it saved.
        ├── test_offline_refused_moves_js.py # Tests that deletes queued offline behind a refused move are kept for the person, and that everything else goes out.
        │   ├── def test_a_delete_queued_behind_a_refused_move_is_kept_for_the_person() # Validates that deletions queued after a failed move remain pending for user resolution.
        │   ├── def test_an_archive_and_bulk_requests_count_as_moves_and_deletes_too() # Confirms that bulk and archive operations are treated as moves/deletes for queue blocking logic.
        │   ├── def test_a_bulk_move_done_in_part_keeps_the_deletes_too() # The server takes the request, and names what it didn't move.
        │   ├── def test_other_queued_work_goes_out_and_so_does_a_delete_that_comes_before_the_move() # Verifies that independent operations bypass blocks caused by failed file moves.
        │   ├── def test_deletes_go_out_behind_moves_that_were_done() # Checks that deletions succeed if the preceding file moves were successful.
        │   ├── def test_the_delete_is_still_kept_when_the_connection_drops_behind_the_refused_move() # The next try starts at the delete, perhaps in a page that was opened again since.
        │   ├── def test_a_move_that_waits_to_be_sent_again_keeps_the_delete_in_the_queue() # Ensures retriable errors hold subsequent deletions in the outbox queue.
        │   ├── def test_a_refused_move_with_no_delete_behind_it_says_nothing_of_deletes() # Confirms that solitary failed moves do not trigger delete-related warning toasts.
        │   ├── def test_only_the_deletes_of_that_workspace_are_kept_and_another_page_keeps_them_too() # Verifies that kept deletions are workspace-specific and persistent across browser tabs.
        │   ├── def test_nothing_goes_out_unseen_when_the_queue_cannot_be_read() # Verifies that deletions queued behind a refused move are retained.
        │   ├── def test_the_person_can_send_a_kept_delete_and_later_ones_are_not_kept() # Confirms that users can manually retry kept deletions and resume normal outbox operations.
        │   └── def test_the_ledger_says_why_a_kept_delete_was_not_sent() # Tests that deletes queued behind a refused move are retained and explained in the offline ledger.
        ├── test_offline_resilience.py # Behavioral and contract unit tests for Sutram Offline Micro-Kernel resilience and host policy inversion.
        │   ├── class TestOfflineResilienceContracts(unittest.TestCase) # Verifies offline boot invariants across system.js, api.js, index.html, and executes Sutram offline kernel in Node.js.
        │   └── class TestOfflineBootCompleteness(unittest.TestCase) # Audit G5: every module the app imports while it starts is in a list the offline copy is built from.
        ├── test_one_turn_at_a_time.py # Tests on real workers: two turns never overlap, stops stay with their turn, and waiting prompts are neither lost nor run twice.
        │   ├── class TurnCase(BridgeCase) # Provides helper methods for simulating and asserting serial turn execution in the agent bridge.
        │   ├── class TestTwoTurnsNeverOverlap(TurnCase) # Verifies that prompts sent during active turns are queued and executed sequentially.
        │   ├── class TestAStoppedTurnStaysStopped(TurnCase) # Ensures that stopping a turn persists its state and does not inadvertently cancel subsequent queued turns.
        │   ├── class TestTheSessionIsFreeAgain(TurnCase) # What must keep working: the rule may never lock a session.
        │   ├── class TestWaitingPrompts(TurnCase) # Decisions 12-22 16:58 ET: what a person sends while a turn runs waits, and goes in as one next turn.
        │   ├── class TestWhereWaitingPromptsDontGoInByThemselves(TurnCase) # The three rules put to the owner on 12-22 16:59 ET.
        │   └── class TestNothingIsLostOrRunTwice(TurnCase) # One write fails, at each point where a prompt changes hands.
        ├── test_one_turn_js.py     # Node tests of the chat's side: following turns, the waiting list, Stop, lost answers and refusals.
        │   ├── def run(case)       # Executes a Node.js test case within a mocked chat environment.
        │   ├── def test_a_prompt_sent_while_a_turn_runs_waits_and_the_page_follows_its_turn() # Send is free again as soon as the server has the prompt; one that waits is listed, not shown as said, and its turn is followed once it start...
        │   ├── def test_a_refused_prompt_leaves_the_running_turn_showing() # Verifies UI behavior when a user prompt is rejected while a session is already busy.
        │   ├── def test_a_refused_answer_to_a_handoff_goes_back_to_the_composer() # Ensures failed handoff replies are preserved in the composer for retry.
        │   ├── def test_a_refused_resume_keeps_its_checkpoint() # Confirms that failed resume attempts retain the checkpoint state and previous composer content.
        │   ├── def test_a_resume_reaches_the_server_whatever_the_paused_prompt_held() # The page never sends the paused prompt again: its text could be taken for something else, like pasted patches.
        │   ├── def test_two_prompts_refused_together_leave_nothing_running() # Tests that multiple simultaneous prompt refusals correctly clean up the agent's internal job state.
        │   ├── def test_a_page_that_opens_on_a_running_turn_follows_it() # Verifies that opening a session page correctly attaches to an ongoing turn and ignores outdated sessions.
        │   ├── def test_a_poll_that_gives_up_doesnt_lose_a_turn_that_still_runs() # The poller stops after five minutes; the server says the turn is live, so the page follows it again.
        │   ├── def test_a_turn_followed_again_ends_as_any_other() # Ensures that a turn re-followed after a polling timeout processes its completion like any standard turn.
        │   ├── def test_a_look_that_fails_is_asked_again() # Confirms that failed turn observation attempts trigger a re-sync to accurately update the UI state.
        │   ├── def test_a_failed_turns_waiting_prompts_stay_listed_until_the_next_prompt() # Checks that waiting prompts persist across failed turns until a successful prompt submission clears them.
        │   ├── def test_stop_hands_waiting_prompts_back_to_the_composer() # They go in front of the draft; with no draft, the last one's command comes back too.
        │   ├── def test_a_stop_that_isnt_answered_loses_no_waiting_prompt() # Ensures that unacknowledged stop requests do not prematurely drop pending prompts from the waiting list.
        │   ├── def test_a_look_from_before_a_stop_says_nothing_after_it()
        │   ├── def test_a_stop_answered_after_a_session_switch_leaves_the_open_session_alone() # Confirms that stale stop acknowledgments do not affect the state of a newly switched active session.
        │   ├── def test_a_prompt_sent_after_a_stop_is_followed_once_the_stopped_turn_has_ended() # Ensures queued prompts are correctly deferred until the preceding stopped turn fully terminates.
        │   ├── def test_a_waiting_prompt_can_be_removed() # Verifies that waiting prompts can be manually removed, with appropriate server notification and status handling.
        │   ├── def test_rewinding_a_running_turn_keeps_the_waiting_prompts_text() # Tests that rewinding a turn preserves the content of pending waiting prompts in the composer.
        │   ├── def test_cancelling_a_handoff_hands_waiting_prompts_back() # Ensures that canceling a handoff panel correctly restores waiting prompts to the user's composer.
        │   └── def test_bind_job_action_reports_the_servers_answer_before_the_job_ends() # Verifies that the job action binding correctly intercepts and reports intermediate server statuses.
        ├── test_outbound_fetch.py  # S4 tests: schemes, private and metadata addresses, person-allowed hosts, redirects into private addresses or other schemes, the connected-ad...
        │   ├── class TestOutboundFetch(unittest.TestCase) # fetch_url() against a local server: schemes, address policy, redirects, caps and error bodies.
        │   ├── def two_servers(monkeypatch) # The server a caller names, and another one, with no proxy in between.
        │   ├── def test_a_callers_headers_stay_with_the_address_it_named(two_servers, header) # On a redirect to another address only plain headers go along, and no further redirect returns the rest.
        │   ├── def test_a_redirect_within_the_same_address_keeps_the_callers_headers(two_servers) # Guard: a server that moves a page within itself still gets the headers, over more than one step.
        │   ├── def test_the_same_rule_holds_behind_a_proxy(two_servers, monkeypatch) # The origin is the one the caller named, not the proxy that every request connects to.
        │   ├── def test_a_proxys_login_stays_with_the_proxy(two_servers, monkeypatch, streams) # Redirects to a server that isn't reached through the proxy, after one that is, don't take the proxy's login there.
        │   ├── def test_the_same_address_means_scheme_host_and_port(start, target, kept) # Which redirects keep a caller's headers.
        │   ├── def test_a_model_calls_key_stays_with_its_endpoint(two_servers, provider, decides) # Streaming and decision calls follow the same rule as fetch_url(), within the endpoint and away from it.
        │   ├── def test_a_stream_that_never_answers_ends_at_its_timeout(two_servers) # Guard: a silent endpoint would otherwise hold the call, and its provider's slot, for good.
        │   └── class TestIngestUsesThePolicy(unittest.TestCase) # Ingest refuses file:// and private hosts in both parser modes, unless a person allowed the host.
        ├── test_outbox_sync.py     # Audit S2, S6, S8: queued edits go out while online, a save during a save is kept, insetu wires sutram's offline hooks.
        │   ├── def test_queued_edits_go_out_when_the_app_is_already_online() # Online with edits queued: they are sent without waiting for a reconnect.
        │   ├── def test_after_a_failed_drain_online_it_waits_before_trying_again() # A halted drain waits before retrying; a 'kept' one goes out on the next check.
        │   ├── def test_reconnecting_still_drains_through_the_stability_check() # The reconnect path still runs through the hysteresis check.
        │   ├── def test_api_js_uses_the_outbox_sync_and_the_worker_precaches_it() # api.js uses createOutboxSync and sw.js precaches the module.
        │   ├── def test_an_edit_saved_while_its_file_is_saving_is_saved_afterwards() # A save requested mid-save goes out once that save settles.
        │   ├── def test_a_kept_save_is_moved_onto_what_landed() # rebaseKeptSave moves a kept save's base onto the server's hash and text.
        │   ├── def test_insetu_wires_the_offline_hooks_sutram_offers() # Boot report, new-page module list, rebase hook, sign-in notice once, rollback that answers, split modules precached.
        │   └── def test_the_offline_copy_always_includes_the_vendored_startup_modules() # The 'vendor' list reaches the offline copy whatever the active extensions.
        ├── test_own_routines_stage_patches.py # New: a routine of the person's own never writes a model's patch.
        │   ├── def own(turn)       # Saves a routine of the person's own under the name, and runs it.
        │   ├── def test_a_step_without_a_dry_run_stages_its_patch(own, flag) # Verifies that routines explicitly owned by the person stage patches instead of auto-applying them.
        │   ├── def test_a_repaired_patch_is_the_one_staged(own) # Confirms that repaired patches are correctly staged for review without immediate application.
        │   ├── def test_a_patch_the_answer_does_not_show_is_staged_too(own, head) # The step wrote it before, so nobody noticed that the answer left it out.
        │   ├── def test_every_steps_patch_is_staged_once(own, head) # Two steps, two patches, one of them inside a routine that this one runs.
        │   ├── def test_the_patch_the_person_sent_is_applied_beside_a_held_one(own, sent) # Their routine may still run /yomama on what they sent.
        │   ├── def test_a_patch_the_check_stops_is_staged_too(own, reply, held) # Ensures failed validation checks still stage the patch for manual review rather than discarding it.
        │   ├── def test_a_sub_routines_patch_is_staged_whatever_a_later_step_says(own) # Confirms that patches from nested routines are staged regardless of subsequent step instructions.
        │   ├── def test_a_loop_stages_only_the_try_that_fits(own) # A step's latest patch is its patch.
        │   ├── def test_a_later_step_sees_that_nothing_was_written(own) # Verifies that subsequent steps correctly detect that no files were committed during a staging phase.
        │   ├── def test_a_persons_own_copy_of_yomama_stages_too(own) # Only the built-in one is known to pass on what the person sent, and nothing else.
        │   ├── def test_yomama_writes_only_what_the_person_sent(own, nodes, prompt) # Run by their routine on a turn with no message, it falls back to the model's patch.
        │   ├── def test_their_routine_stages_what_they_sent_too(own) # Sending counts as Apply for /yomama alone.
        │   ├── def test_a_copy_of_yomama_read_through_the_built_in_name_stages_too(own, turn) # The volume shows a person's copy under the built-in's own address.
        │   ├── def test_a_patch_is_staged_to_the_letter(own) # Also a line that looks like a block's id.
        │   ├── def test_a_dry_run_of_the_same_patch_does_not_take_it_away(own) # Ensures that performing a dry run does not inadvertently discard previously staged patches.
        │   └── def test_a_held_patch_waits_whatever_the_test_settings_say(own, setting) # Nothing is written, so there is nothing to refuse and nothing to test.
        ├── test_parallel_logic_parity.py # Parallel Python and JavaScript logic: every pair registered in tests/parity/ runs its shared cases through both implementations.
        │   ├── def load_pairs()    # Reads every registry entry in tests/parity/, keeping its file name for messages.
        │   ├── def resolve_python(spec) # Resolves "module:attr.path" to the Python callable it names.
        │   ├── def python_merge_adapter(fn, args) # Maps (base, disk, incoming) -> (clean, merged) onto {clean, merged}.
        │   ├── def run_javascript(jobs) # Runs every job's inputs through its JavaScript implementation in one Node process.
        │   ├── def matches(expect, actual) # A dict expectation names only the keys that must match; anything else must be equal.
        │   ├── def random_merge_inputs(seed, count) # Seeded small three-way inputs: a base of up to six short lines and two sides with one to three line edits each.
        │   ├── def wide_merge_inputs(seed, count) # Seeded harder three-way inputs: files of up to 200 lines mixing distinct and repeated lines, block edits, duplicated and swapped lines, one...
        │   ├── def differential_inputs(entry) # The seeded random inputs an entry's differential block asks for.
        │   ├── class TestParallelLogicRegistry(unittest.TestCase) # The registry itself: complete entries whose named definitions exist on both sides.
        │   └── class TestParallelLogicCases(unittest.TestCase) # The shared cases, run through both implementations.
        ├── test_paste_handlers_js.py # The browser's two paste handlers know a pasted block and send it.
        │   └── def test_a_pasted_block_is_sent_with_the_pinned_repositories(where, url, opened) # Verifies via Node.js that the browser correctly transmits pasted blocks to the specified endpoints.
        ├── test_patch_text_cleanup.py # Stray fences after lifting patches out of a message, and the protocol's examples.
        │   ├── class TestStripPatchesKeepProse(unittest.TestCase) # A chat message keeps its prose and loses every fence that held only patches, with no stray backticks.
        │   ├── class TestTaskBlocksAreLiftedOutOfPatchText(unittest.TestCase) # What is left after the task blocks are taken out is the patch that gets applied, so no other character may change.
        │   └── class TestProtocolExamplesAreNotStaged(unittest.TestCase) # Pasting a context pack that carries the patch protocol stages none of the protocol's own examples.
        ├── test_perf_check.py      # Checks the performance check's logic: medians per part, budget comparison, a budgeted part that is no longer reported, warm-ups not counted,...
        │   └── class TestPerfCheck(unittest.TestCase) # perf_check compares the median of each reported part to its budget.
        ├── test_plan_uri_ingress.py # 1b tests for unified plan URI ingress, LEGACY_URI_CANONICALIZE_BAN, routine frontmatter URIs, raw-input boundary normalization, and gather r...
        │   ├── def test_all_plan_ingress_paths_normalize_via_from_external_input(raw_input, expected) # Tests that all plan ingress paths normalize bare shorthands to vfs:// via from_external_input.
        │   ├── def test_wsgi_single_slash_ctx_uri_normalized_across_plan_ingress() # Row 1b (fail-first): WSGI single-slash ctx:/ URI is normalized to ctx:// across every plan ingress path (including plan_tasks JSON).
        │   ├── def test_full_ctx_uris_survive_every_plan_ingress_path_guard(ctx_input) # Tests that full ctx:// URIs remain unchanged during plan ingress processing.
        │   ├── def test_single_plan_uri_helper_replaces_duplicates() # Row 2: _canon_plan_uri and canonicalize_plan_uris are retired in favour of normalize_plan_uri(s).
        │   ├── def test_legacy_uri_canonicalize_and_boundary_path_rules() # Verifies LEGACY_URI_CANONICALIZE_BAN enforcement and EXTERNAL_URI_COERCION_BOUNDARY_VIOLATION for file paths.
        │   ├── def test_assemble_context_payload_normalizes_raw_request_and_llm_ref_targets(agent_workspace) # Raw-input caller row: assemble_context_payload normalizes scheme-less request URIs and raw LLM context_slice reference_targets via from_exte...
        │   ├── def test_routine_frontmatter_schemeless_uri_refused_and_canonical_loads(agent_workspace) # Routine frontmatter row: scheme-less includes/show_if_*/response_path is refused with the full URI to write; full ctx:// loads.
        │   ├── def test_gather_returns_discoveries_without_mutating_active_plan(agent_workspace) # Row 4: expand_scouted_working_set_targets and resolve_envelope_query_directives return discoveries with reasons and never mutate envelope.ac...
        │   ├── def test_agent_records_gather_discoveries_on_code_and_auto(agent_workspace, seed_api_llm_profile, mode, routine_id) # Row 5 (fail-first): With gather prevented from mutating active_plan in place, the agent itself records description, test_contract, and QUERY...
        │   ├── def test_agent_turn_reads_end_to_end_guard(agent_workspace, seed_api_llm_profile, mode, routine_id) # Guard (Row 5): Unpatched /code and /auto turns end with description, test_contract, and QUERY_CONTEXT reads recorded on active_plan.
        │   ├── def test_refused_routines_stay_listed_with_proposed_fix_and_ambiguous_reason_only(agent_workspace) # D2 (I-14, I-15): Routines with scheme-less frontmatter URIs stay listed as refused with proposed_fix for unambiguous prefixes/single-slash (...
        │   ├── def test_approve_routine_uri_fix_human_only_and_hash_guard(agent_workspace) # D2 (T23 #7): POST agent/routines/approve_uri_fix is human-only (refuses agent/routine/mcp with 403), refuses stale file hash with 409, and a...
        │   ├── def test_resolve_prompt_uri_validation_and_vfs_support(agent_workspace) # D3 (I-16 & T23 #8): resolve_prompt_uri fixes single-slash case-insensitively, keeps vfs:// repo prompts working, and refuses .., absolute pa...
        │   ├── def test_legacy_uri_canonicalize_ban_receiver_and_save_manifest() # I-18 & I-37: LEGACY_URI_CANONICALIZE_BAN allows unrelated .canonicalize() receivers, flags _canonicalize_uri_str and hook_save_manifest whil...
        │   ├── def test_normalize_plan_uri_strict_ingress_and_bare_string_rejection() # I-19: normalize_plan_uri raises ValueError on invalid URIs at ingress; normalize_plan_uris rejects a bare string with TypeError; strict=Fals...
        │   ├── def test_submit_prompt_normalizes_bare_attached_files_at_ingress(agent_workspace) # Boundary bug (I-27): submit_prompt (POST agent/prompt) normalizes bare attached_files and read_only_files via InSetuURI.from_external_input...
        │   ├── def test_record_query_context_reads_runs_inside_context_lock_on_both_hops(agent_workspace, seed_api_llm_profile, hop_kind) # I-30: llm_contract.execute_llm_dag_node calls record_query_context_reads while holding context_lock on both Web-Chat and API QUERY_CONTEXT h...
        │   ├── def test_routine_grammar_purity_and_top_level_imports() # I-22: routine_grammar.py imports nothing from engine_prompts and keeps step_state imports at module top level.
        │   ├── def test_strict_uri_ingress_refuses_instead_of_crashing_and_stored_plan_reads_stay_tolerant(agent_workspace, seed_api_llm_profile) # Item 1: Strict URI normalization refuses cleanly (tuple, 400, same-hop refusal) instead of crashing, while stored-plan reads in rag_proximit...
        │   ├── def test_approve_uri_fix_reports_a_fix_not_confirmed(agent_workspace) # Gate-fix round 4: a fix whose write akasa didn't confirm in time may still land; the route says so (the bridge's own message), never that th...
        │   ├── def test_approve_uri_fix_rejects_arbitrary_fixes_handles_yaml_and_empty_single_slash(agent_workspace) # Item 3: approve_uri_fix only accepts recomputed single-line proposals (refusing traversal/newlines/arbitrary URIs with 400), handles .yaml r...
        │   ├── def test_routine_loader_and_check_import_resolve_prompt_uri_from_prompt_uri() # Item 6: routine_loader.py and routine_check.py import resolve_prompt_uri from prompt_uri, not engine_prompts.
        │   ├── def test_review_item7_bugs_bare_attach_checkbox_flip_refused_routines_and_include_prompt_400(agent_workspace) # Item 7: Bare string attached_files returns 400 (and engine_agent.submit_prompt is not allowlisted for from_external_input); checkbox flip no...
        │   ├── def test_invalid_task_manage_uri_refused_in_hop_without_crashing(agent_workspace, seed_api_llm_profile, transport) # Item 1: An invalid URI in a model's TASK_MANAGE block is marked and refused in-hop on API and Web-Chat (never raising ValueError), and parti...
        │   ├── def test_checkbox_flip_only_normalizes_confirmed_flips_and_marks_invalid_uri() # Item 1: An ordinary .md patch with '../docs/notes.md' does not raise in extract_task_manage_directives; a confirmed checkbox flip with '../d...
        │   ├── def test_loop_body_and_top_level_invalid_prompt_uri_refused_at_parse_validate_save_and_listed(agent_workspace) # Item 4: Loop-body prompt_uri (and top-level include_prompt/prompt_uri) with '../secret.md' is refused at parse, validate, and save, and stay...
        │   ├── def test_multihop_until_loop_refuses_invalid_hop1_tasks_before_storing(agent_workspace, seed_api_llm_profile, transport, bad_case) # Third Review Item 2: Both API and web-chat until: hops validate tasks before writing envelope.scouted_tasks and refuse in that hop.
        │   ├── def test_reduce_plan_actions_tolerates_malformed_stored_uris_while_keeping_incoming_strict(case, action) # Third Review Item 4: Updating or re-adding a stored task with malformed pre-change URIs succeeds tolerantly, while malformed incoming URIs s...
        │   ├── def test_loop_body_mode_prompts_round_trip_serialize_and_parse() # Third Review Item 5: serialize_routine_to_markdown emits ## <body_id>:<mode> sections instead of YAML frontmatter dicts, and parse -> serial...
        │   ├── def test_validate_routine_definition_checks_loop_body_reserved_id_and_mode_prompts(case, body_node) # Third Review Item 5: validate_routine_definition rejects reserved IDs and unknown/missing mode_prompts on loop-body nodes just like top-leve...
        │   ├── def test_mcp_prompts_get_invalid_name_returns_invalid_params_32602(agent_workspace, bad_name) # Third Review Item 6: MCP prompts/get with an invalid prompt name returns JSON-RPC -32602 (Invalid params) with the reason instead of -32603.
        │   ├── def test_normalize_plan_uris_rejects_wrong_types_and_tolerates_stored() # Fourth Review Item 2: strict=True accepts only list/tuple of str (raising TypeError on dict, scalar, or non-str items); strict=False never r...
        │   ├── def test_prompt_and_plan_tasks_refuse_wrong_type_uri_collections(agent_workspace, seed_api_llm_profile, bad_val) # Fourth Review Item 2: POST agent/prompt returns 400 for dict or non-string items in attached_files/read_only_files, and plan_tasks refuses w...
        │   ├── def test_approve_uri_fix_rejects_control_chars_in_filepath_with_400(agent_workspace, bad_filepath) # Fourth Review Item 3: POST agent/routines/approve_uri_fix refuses control characters in filepath with HTTP 400 before any VFS read.
        │   └── def test_find_invalid_task_manage_kinds_deleted() # Fourth Review Item 4: Unused plan_ledger.find_invalid_task_manage_kinds is removed.
        ├── test_preview_exposure.py # S2: preview servers bind loopback, open to the LAN only on a person's lease, and run custom commands only once approved.
        │   ├── class TestLoopbackByDefault(_PreviewCase) # Nothing binds beyond loopback unless a person opens it, and auto-start never does.
        │   ├── class TestLanLease(_PreviewCase) # A LAN lease needs the repository's permission, and a timed lease falls back to loopback by itself.
        │   ├── class TestLanLeaseInTheAttestationStore(_PreviewCase) # S8: leases live in the attestation store, survive daemon restarts if timed, and lapse if the configuration changes.
        │   ├── class TestCustomCommandApproval(_PreviewCase) # Custom commands run only after a person approves that exact command for that repository.
        │   └── class TestServerHardening(_PreviewCase) # The static server hides dotfiles and symlink escapes, sends CORS only on request, and marimo always has a token.
        ├── test_preview_launch_gate.py # New: machines start static previews only; people, upkeep and auto-start are unchanged.
        │   └── class TestMachinesStartStaticPreviewsOnly(_exposure._PreviewCase) # Enforces that automated machines can only start static previews, preventing unauthorized code execution.
        ├── test_prompts_routines_protected.py # Round 4: a machine only proposes prompts and routines, by every route; a person's writes are ordinary.
        │   ├── class TestAMachineProposes(_ConfigCase) # Ensures all machine-initiated changes to prompts or routines are created as pending proposals.
        │   ├── class TestTheFoldersBehindTheVolumes(_ConfigCase) # The r4 checks (Fable, Opus): the loaders read prompts and routines from more than the two volumes: the user templates, the legacy folders a...
        │   ├── class TestAPersonWritesDirectly(_ConfigCase) # Validates that user-initiated writes to prompts and routines land immediately without proposal steps.
        │   ├── class TestAnAgentsPatch(_ConfigCase) # Checks that mixed batches containing both standard and protected files correctly handle proposal routing.
        │   └── class TestTheRestOfTheControlFolder(_ConfigCase) # Confirms non-prompt/routine files in the control directory remain directly writable by agents.
        ├── test_protected_audit_log.py # Tests for #48 and #47's barrier: the protected-change audit log only grows, is signed and verifiable, and a protected write is on disk befor...
        │   ├── def captured_errors() # Collects the module's ERROR records without failing when there are none (unlike assertLogs).
        │   ├── class TestTheLogOnlyGrows(_ProtectedCase) # Each event adds one line; no event rewrites more than a segment; a log that can't be read is never shortened.
        │   ├── class TestTheLogIsSigned(_ProtectedCase) # Lines are chained with the install key: edits, deletions, truncation and a changed key all show in the check.
        │   ├── class TestWritesLandBeforeReturning(_ProtectedCase) # #47's barrier: a confirmed or editor write is on disk when the call returns, and a write that failed is not reported done.
        │   ├── class TestTheCheckRuns(_ProtectedCase) # verify_audit_log() runs from the CLI (insetu audit verify) and at boot (the user's call, 12-12).
        │   ├── class TestBlindRoundThree(_ProtectedCase) # Fixes from the insetu blind round on kit 3 (pc48 x22 to x24).
        │   ├── class TestBlindRoundThreeChecks(_ProtectedCase) # Regressions the fresh-agent checks found in the kit-3 fix round (Fable and Opus); each fails on that round's first pass for the reason in it...
        │   ├── class TestBlindRoundThreeWrites(_ProtectedCase) # The write path's fixes from the same round.
        │   ├── class TestBlindRoundFour(_ProtectedCase) # Fixes from the insetu blind round on kit 4 (pc48 x25 to x27).
        │   ├── class TestKitFourChecks(_ProtectedCase) # Fixes from the paired checks on the kit-4 fix round (pc48 ins6, Fable and Opus).
        │   ├── class TestBlindRoundFive(_ProtectedCase) # Fixes from the insetu blind round on kit 5 (pc48 x28 to x30).
        │   └── class TestTheHeadCannotBeReplacedQuietly(_ProtectedCase) # The person's call (2026-12-13, 22:0x): a line written over a missing or corrupt head is marked, and verify keeps reporting it, so cutting th...
        ├── test_protected_changes.py # S8: a change to a protected file waits as a pending change until a person confirms exactly what they reviewed.
        │   ├── def cli_source(label) # A small but working cli.py: the smoke test imports it and runs `insetu --help`.
        │   ├── def audit_log_files(control_dir) # Every audit log file on disk, oldest first: the unchained protected_changes.jsonl, then the numbered segments.
        │   ├── def audit_log_lines(control_dir) # Every readable line of the audit log, parsed, in order.
        │   ├── class TestProposals(_ProtectedCase) # Machine saves and deletes wait and write nothing; moves, recovery-file deletes and insetu's own records are refused.
        │   ├── class TestConfirmation(_ProtectedCase) # Only a person confirms, only the reviewed content, and only against an unchanged file.
        │   ├── class TestWritersSeeTheHold(_ProtectedCase) # A person's editor save is checked and written; MCP saves and bridge patches come back as pending.
        │   └── class TestProtectedWriteChokepoint(unittest.TestCase) # PROTECTED_WRITE_CHOKEPOINT: only the two homes write past the guard or set the policy.
        ├── test_publish_extension.py # Unit tests for document publishing compilation and ephemeral wordcount macro stripping.
        │   └── class TestPublishExtension(unittest.TestCase) # Tests document publishing, ephemeral artifact resolution, and wordcount macro stripping.
        ├── test_pytest_adoption.py # Row 1.8 wrapper-parity guards, Row 1.9 fitness pytest item, and Row 1.10 KIEMMA_IMPORT_ISOLATION.
        │   ├── class TestWrapperCliParityGuards(unittest.TestCase) # Row 1.8: verifies pytest wrapper CLI flags (--lf/--failed/--last-failed, -q, -k, positional, --no-fitness, unit-only).
        │   ├── class TestWrapperRunsTheFullSuiteInParallel(unittest.TestCase) # A full run spreads over the cores with pytest-xdist; a chosen few run in one process, where workers cost more than they save.
        │   ├── class TestFitnessPytestItem(unittest.TestCase) # Row 1.9: insetu's fitness suite runs as one pytest item scoped to pytest's rootdir and reports RULE-ID path:line message.
        │   └── class TestKiemmaImportIsolation(unittest.TestCase) # Row 1.10: production code in insetu must never import kiemma (any import form).
        ├── test_python_version_floor_rule.py # Checks the Python version floor rule: the f-string forms only Python 3.12 accepts, newer-only statements and standard-library names, guarded...
        │   └── class TestPythonVersionFloorRule(unittest.TestCase) # PYTHON_VERSION_FLOOR finds newer-only syntax and standard-library names from any Python version.
        ├── test_query_pack_pasted_blocks.py # What a pasted QUERY_CONTEXT or TEXT_SEARCH block brings back.
        │   ├── def test_a_named_part_comes_without_the_rest_of_its_file(shop, asked, wanted, unwanted) # Verifies that requested symbol parts are returned exclusively, excluding unrelated file content.
        │   ├── def test_several_parts_of_one_file_each_come_once(shop) # Verifies that duplicate requests for the same file part are deduplicated in the resulting pack.
        │   ├── def test_a_plain_file_line_still_brings_the_whole_file_once(shop) # Verifies that requesting a file path in a query brings the entire file content exactly once.
        │   ├── def test_a_context_file_saved_in_parts_comes_whole_by_its_plain_name(shop) # Verifies that context files split into chunks are correctly reassembled when retrieved by name.
        │   ├── def test_packs_made_in_the_same_second_keep_their_own_names(shop) # Ensures that query packs generated simultaneously maintain unique filenames.
        │   ├── def test_pinned_repositories_that_are_not_a_list_of_names_are_refused(shop, pinned) # A bare name used to search every repository.
        │   ├── def test_what_does_not_come_as_asked_gets_a_note(shop, asked, said, brought, ...) # The rest of the pack still comes, and one line of the notes at the top holds all of `said`.
        │   ├── def test_a_path_and_name_are_read_as_written_wherever_they_stand_on_the_line(shop, line, parts) # Verifies that file paths and anchors are correctly parsed from various line formats and contexts.
        │   ├── def test_the_code_index_comes_as_a_tree_of_file_names(shop) # Verifies that querying the CODE_INDEX yields a file name list without index-specific metadata lines.
        │   ├── def test_every_part_with_the_name_comes_under_its_full_name(shop, asked, brought) # Verifies that queried symbols retrieve all matching definitions and include a summary note.
        │   ├── def test_parts_with_one_name_that_come_to_over_300_lines_are_listed_instead(shop, asked, brought) # Verifies that queries exceeding 300 lines provide a list of parts instead of the full content.
        │   ├── def test_a_block_of_dashes_is_a_list_and_one_dash_is_a_drop(shop) # Verifies that hyphen-prefixed lists are parsed as collections, while single dashes indicate exclusion.
        │   ├── def test_a_part_inside_another_part_is_not_sent_twice(shop, asked, term, brought) # Verifies that nested parts are deduplicated in the query result output.
        │   ├── def test_no_secret_reaches_the_pack_and_the_changed_parts_are_named(shop, text, changed) # A changed part no longer matches its file, so whoever patches from it has to know.
        │   ├── def test_only_fifty_lines_and_fifty_terms_are_read_and_the_rest_are_named(shop) # Verifies that query results are truncated to fifty lines/terms with excess items summarized by name.
        │   ├── def test_a_pasted_text_search_lists_every_line_under_the_part_it_sits_in(shop) # Verifies that text searches map hits to their corresponding file parts.
        │   ├── def test_a_term_is_read_without_its_bullet_and_with_its_own_marks(shop, line, found) # Verifies that search terms are extracted by stripping list bullets while preserving syntax marks.
        │   ├── def test_defined_marks_the_line_that_defines_the_term_and_no_other(shop, file, code, defined) # Verifies that only the primary definition line is marked for a searched term.
        │   ├── def test_defined_matches_a_name_the_way_the_search_does(shop) # `.`, `/` and `_` are the same to a search, so `term.x` finds term_x and marks where it is defined.
        │   ├── def test_a_search_carries_the_whole_function_around_each_hit(shop) # The hit is in a function inside `second`; `second` comes whole, once.
        │   ├── def test_every_name_a_search_prints_brings_its_lines_back(shop) # Each printed name, asked for alone, has to bring the lines that were listed under it.
        │   ├── def test_a_vendored_hit_brings_its_line_and_nothing_to_ask_for(shop) # Vendored files aren't in the topology, so a name in one couldn't be asked back.
        │   ├── def test_functions_go_in_smallest_first_and_are_never_cut(shop) # Verifies that context-pack sources are prioritized by size and not truncated when exceeding token limits.
        │   ├── def test_a_search_covers_the_pinned_repositories_or_all_of_them(shop, pinned, far) # Verifies that searches are scoped to pinned repositories or default to all if none are provided.
        │   ├── def test_a_pasted_search_leaves_out_the_code_index_and_the_capability_does_not(shop) # gather.text_search itself keeps the index and its answer's shape.
        │   ├── def test_both_blocks_in_one_reply_make_one_pack(shop) # Verifies that multiple query/search blocks in a single reply are consolidated into a single package.
        │   └── def test_an_expired_pack_comes_back_as_it_was(shop, text) # It is made again from what was asked, not from the list of files, which would bring whole files.
        ├── test_readonly_gate_exact_headers.py # Round 1: the read-only gate and the bridge agree on the file a patch writes.
        │   └── class TestReadonlyGateExactHeaders(unittest.TestCase) # Tests bridge and read-only gate alignment for file path resolution and header exactness.
        ├── test_readonly_gate_round2.py # Round 2: person-only confirmations, RENAME scope coverage by the bridge's resolution, canonical spellings, folder-form directive ends in the...
        │   └── class TestReadonlyGateRound2(unittest.TestCase) # Tests person-only confirmation, RENAME scope coverage, canonical URI spellings, and folder-form refusals.
        ├── test_recovery_path.py   # Test the smoke tests, the last-good lifeboat and credential store, the panic fallback and auth rotate
        │   ├── class TestRecoveryChecks(unittest.TestCase) # insetu/recovery_check.py passes the shipped recovery files and fails broken versions of each.
        │   ├── class TestConfirmingRecoveryFiles(_ProtectedCase) # Confirmed changes and editor saves to recovery files run the smoke test; the lifeboat keeps a last-good copy.
        │   ├── class TestPanicFallback(unittest.TestCase) # When the current lifeboat will not import, the panic path boots the last-good copy.
        │   └── class TestAuthRotate(unittest.TestCase) # insetu auth rotate replaces the token and prints it once.
        ├── test_remote_identity.py # Tests whois-verified Tailscale identity, bootstrap integration, settings migration, and allowed hosts.
        │   ├── class TestTailscaleIdentityProvider(unittest.TestCase) # S1: Route B authenticates Tailscale devices only after whois verification of the trusted client IP.
        │   ├── class TestRemoteBootstrapIntegration(unittest.TestCase) # S1 end to end: akasa's /auth/bootstrap plus the insetu Tailscale provider and Host gate.
        │   └── class TestRemoteSettingsLifecycle(unittest.TestCase) # Settings migration from the retired 'tailscale' extension, configured hosts, and the preview helper.
        ├── test_repeater_secret_scopes.py # Tests that repeater secrets are read only from their own scope, so one workspace never reads another's, and that the scope must be stated.
        │   └── class TestRepeaterSecretScopes(unittest.TestCase) # A secret is read only from where its scope writes it, so one workspace never sees another's.
        ├── test_repo_landmarks.py  # Genesis unit test suite verifying Sprint 1 (landmarks discovery on insetu/akasa layouts, overrides, local precedence, path confinement, unde...
        │   └── class TestRepoLandmarks(unittest.TestCase) # Landmarks resolve from discovery and repo settings within the repository, and optional includes follow extension state.
        ├── test_route_auth_inventory.py # V4: every HTTP route needs the token unless it is on a reviewed public list, in the app and in the lifeboat.
        │   ├── class TestAppRouteAuthInventory(_InventoryCase) # The main app: one token gate in front of every route, with a short reviewed public list.
        │   └── class TestLifeboatRouteAuthInventory(_InventoryCase) # The lifeboat: the same rules, because it listens on the port Tailscale exposes.
        ├── test_routine_check.py   # The routine check reports prompts that do not resolve, and a run stops on a missing prompt instead of sending an empty one.
        │   ├── class TestRoutineCheck(unittest.TestCase) # check_routine mirrors how a run resolves each LLM step's prompt.
        │   ├── class TestCascadeReportsWhereItFoundAPrompt(unittest.TestCase) # read_prompt_with_cascade tells the check whether a prompt was found directly or only by file name.
        │   └── class TestAMissingPromptStopsTheRun(unittest.TestCase) # require_prompt_text turns a prompt that did not resolve into an error naming the routine and URI.
        ├── test_routine_check_cache.py # Checks that the routine check's results are reused between listings, are safe from callers' edits, and are checked again after a prompt or r...
        │   └── class TestRoutineProblemsCache(unittest.TestCase) # attach_routine_problems checks a routine once, then reuses the result until something it depends on changes.
        ├── test_routine_parse_cache.py # Checks that a routine's text is parsed once, that callers cannot change what the next caller gets, that edited text or a different fallback...
        │   └── class TestRoutineParseCache(unittest.TestCase) # parse_routine_content parses each distinct routine text once and never shares a parsed object between callers.
        ├── test_routine_response_path.py # Tests that routine response_path writes only document files and refuses code targets.
        │   └── class TestRoutineResponsePath(unittest.TestCase) # A routine's response_path writes documents directly; code targets must go through bridge.sync.
        ├── test_routines_stage_patches.py # Every built-in routine stages a model's patch, and /yomama stops before a delete or a replace.
        │   ├── def turn(agent_workspace, seed_api_llm_profile) # Runs one real turn of a routine on a file holding `A = 1`, with the model's replies given.
        │   ├── def test_a_routine_stages_the_models_patch_and_apply_writes_it(turn, routine) # The file stays as it was, the patch is staged beside the reply's words, and Apply writes it.
        │   ├── def test_auto_stages_the_patch_of_the_routine_it_hands_the_turn_to(turn, intent) # /auto writes nothing either, whichever routine its classifier picks.
        │   ├── def test_a_repaired_patch_is_the_one_staged(turn, routine) # A patch that missed is repaired in the dry run.
        │   ├── def test_upkeep_marks_no_description_verified_and_asks_for_no_test_run(turn) # Nothing is written yet, so a stale description stays stale, and there is nothing new to test.
        │   ├── def test_a_sent_patch_that_only_edits_or_adds_is_applied(turn, routine) # Sending counts as Apply: an edit, a new file, a move to a free name, and a file the patch itself makes and deletes.
        │   ├── def test_a_sent_patch_that_deletes_a_file_waits_for_apply(turn, routine, edit) # Nothing of it is written, and it is staged as sent, no block repaired; the answer names the file.
        │   ├── def test_the_answer_never_ends_up_in_a_cut_off_block(turn) # The staged patch is what was sent.
        │   ├── def test_a_block_that_waits_on_a_delete_is_not_repaired(turn) # An edit of the file that comes after the delete can't match before it.
        │   ├── def test_a_repair_that_deletes_a_file_waits_too(turn) # The person sent no delete; the model that repaired their patch added one.
        │   ├── def test_a_patch_that_landed_in_part_is_sent_once_and_not_called_unwritten(turn, breaks) # Verifies that patches partially written to disk are handled correctly without duplicate execution or erroneous failure messages.
        │   ├── def test_a_file_saved_while_a_sent_patch_is_applied_keeps_the_saved_text(turn, agent_workspace) # The bridge refuses to write over it, and nothing sends the patch again.
        │   ├── def test_a_sent_patch_that_misses_is_repaired_and_applied(turn, sent) # As before, when nothing in it deletes or replaces a file.
        │   ├── def test_a_delete_that_frees_a_name_for_a_move_waits_with_it(turn, routine) # Together they replace a file.
        │   ├── def test_a_sent_patch_with_a_block_that_fits_nowhere_still_says_it_failed(turn) # It isn't mistaken for one that waits.
        │   ├── def test_a_sent_patch_that_replaces_a_file_waits_for_its_confirmation(turn, routine) # A new file on a taken name is staged, and Apply still asks to confirm the overwrite.
        │   ├── def test_a_models_delete_is_staged_too(turn, routine) # A routine's patch that deletes a file waits like any other.
        │   ├── def test_no_built_in_routine_writes_without_apply(path) # Every built-in routine's bridge.sync step is a dry run.
        │   └── def test_the_check_sees_a_step_that_writes(step, payload) # Also inside a loop, and under the step's other spellings.
        ├── test_run_pins_and_ceiling.py # 1b tests for run-pin soft-ceiling exemption, shared working-set run-pin helper across both assembly paths (/code and /auto), and guards for...
        │   ├── def test_clamp_uris_to_topology_keeps_ctx_run_pins(agent_workspace) # Guard: clamp_uris_to_topology preserves ctx:// run pins alongside tracked vfs:// files.
        │   ├── def test_run_pins_exempt_from_soft_ceiling_slicing(agent_workspace) # Row 6: Both vfs:// code and ctx:// run pins stay at full lens over context_soft_ceiling, while non-pinned scout_hop1 code files slice.
        │   ├── def test_run_pins_preserved_on_turn_start_and_scout_expansion(agent_workspace, seed_api_llm_profile, mode, routine_id) # Row 7: Both turn-start seeding and scout expansion mount ctx:// and vfs:// run pins read-only at full lens with source='run_pin' (upgrading...
        │   ├── def test_run_pin_target_upgrades_scout_source_and_stays_full_over_ceiling(agent_workspace) # I-4: A run pin that is also the active step's target upgrades scout_hop1/auto to run_pin (preserving user_pinned/constitution) and stays ful...
        │   ├── def test_engine_agent_hydrates_and_rewinds_ctx_and_vfs_run_pins_guard(agent_workspace) # Guard (Row 8): engine_agent.py preserves both ctx:// and vfs:// run pins in rewind snapshots and when hydrating run_pinned_files into routine_inputs.
        │   └── def test_expand_scouted_records_run_pins_on_targetless_and_completed_plans(agent_workspace, case) # Third Review Item 1: expand_scouted_working_set_targets records run_pinned_files even when the active step has no targets/reads or all tasks...
        ├── test_scrub_before_cut.py # Tests that shortened text is scrubbed while it is whole, for messages, files, prompts, test runs and browser errors.
        │   ├── def piece_in(text)  # The longest piece of SECRET that stands in `text`, from four characters up.
        │   ├── def straddling(limit, before) # One line in which the first `limit` characters end halfway through SECRET.
        │   ├── def workspace(tmp_path) # One repo ('alpha') and SECRET in the workspace's vault, as a person.
        │   ├── def test_message_previews_hold_no_piece_of_a_secret(workspace, stored) # The session's outline and overview (rewound turns included) and a message's slice, for a message with its receipt and an older one without.
        │   ├── def test_receipt_of_a_message(message, receipt) # Whatever a stored receipt holds beside the message's first line stays, scrubbed; one that isn't the message's own is only scrubbed.
        │   ├── def test_history_sent_to_a_model_holds_no_piece_of_a_secret(workspace) # Older turns go along as receipts: the last eight as they are, those before in a summary, which a model may write.
        │   ├── def test_a_stored_summary_is_scrubbed_before_its_start_is_cut_off(workspace) # Only the summary's last 6000 characters go along.
        │   ├── def test_titles_made_from_a_prompt_hold_no_piece_of_a_secret(workspace) # A new conversation's title and a scouted plan's title are the prompt's first characters.
        │   ├── def test_file_excerpts_hold_no_piece_of_a_secret(workspace) # A file no language provider knows is cut by length: at 2000 characters as a slice, at 600 beside a new file, at 6000 for a scout.
        │   ├── def test_long_interface_for_a_scout_holds_no_piece_of_a_secret(workspace) # A sliced interface is cut at 12000 characters.
        │   ├── def test_document_without_headings_holds_no_piece_of_a_secret(workspace) # A scout gets the first 24000 characters of a long document that has no outline.
        │   ├── def test_outline_of_one_long_line_holds_no_piece_of_a_secret(workspace) # A Markdown outline is cut at 48000 characters, inside a line when that is its first.
        │   ├── def test_code_index_excerpt_holds_no_piece_of_a_secret(workspace) # The part of CODE_INDEX.md around a file is cut at a number of characters.
        │   ├── def test_search_snippets_hold_no_piece_of_a_secret(workspace) # A snippet runs from 30 characters before the first hit to 70 after it.
        │   ├── def test_a_search_counts_only_what_is_left_after_the_scrub(workspace, query) # A term that stands only inside a secret, only in the marker put in its place, or only in both ("rk"), is no hit in the text.
        │   ├── def test_a_search_counts_every_term_and_shows_the_first_hit(workspace) # The marker holds the word "secret" too, but the snippet stands around the one in the text.
        │   ├── def test_a_search_finds_a_marker_that_a_document_writes_out_itself(workspace) # Tests that markers are found in whole documents before they are scrubbed by the search indexer.
        │   ├── def test_a_search_scrubs_only_files_with_a_hit_in_their_text(workspace) # Every search reads every document, and scrubbing one takes longer than looking through it.
        │   ├── def test_symbol_source_in_the_upkeep_audit_holds_no_piece_of_a_secret(workspace) # The source of a symbol with an outdated comment is cut at 1500 characters.
        │   ├── def test_attached_documents_and_shard_names_hold_no_piece_of_a_secret(workspace, seed_api_llm_profile) # An attached document is cut at 24000 characters for the prompt, a shard's item at 48 for the trace.
        │   ├── def test_trimmed_failure_message_holds_no_piece_of_a_secret(workspace) # The summary of a run that goes to a model keeps 2000 characters of a message.
        │   ├── def test_run_read_from_its_log_holds_no_piece_of_a_secret(workspace) # Without a JUnit file, a failure's name is a log line's first 80 characters and its traceback the first 1000 of the end.
        │   ├── def test_log_tail_starts_at_a_whole_line(workspace) # The end of a log begins after the first line break, so its first line isn't the rest of a secret, and is scrubbed.
        │   ├── def test_log_tail_of_one_line_holds_no_piece_of_a_secret(workspace, letter, last) # One line that fills the end of a log loses its beginning; the secret stands around each place where that cuts.
        │   └── def test_browser_errors_are_stored_without_a_piece_of_a_secret(workspace) # Each field has its own limit; a report with only a message gets the usual source and type.
        ├── test_sdk_improvements.py # Unit tests for ctx.create_entity_file, declarative volume migrations, and worker contract fitness rules.
        │   └── class TestSdkImprovements(unittest.TestCase) # Tests core SDK utilities including VFS operations, capability dispatch, and agent execution logic.
        ├── test_secrets_in_parts.py # Tests for a scrub of parts, of several lines and of written forms.
        │   ├── def test_what_a_scrub_leaves(secrets, text, scrubbed) # Two secrets that overlap leave no end of either, and the lines after a secret of several lines keep their numbers.
        │   ├── def test_the_parts_of_a_text_add_up_to_the_scrubbed_whole() # Verifies that scrubbing secrets from fragmented text strings maintains consistency.
        │   ├── def test_reading_a_log_in_small_parts_shows_no_secret(workspace, size) # Ensures that incremental log reading correctly masks secrets regardless of chunk size.
        │   ├── def test_a_read_that_starts_anywhere_in_a_secret_shows_none_of_it(workspace, secret) # Checks that reading offsets mid-secret still results in complete redaction.
        │   ├── def test_a_read_that_starts_in_the_session_token_shows_none_of_it(workspace, monkeypatch) # Confirms session tokens are fully scrubbed even when read starts within the token string.
        │   ├── def test_a_log_with_carriage_returns_shows_no_line_of_a_secret(workspace) # Ensures secrets are scrubbed correctly in logs containing Windows-style line endings.
        │   ├── def test_no_line_of_a_secret_of_several_lines_is_shown(workspace) # Validates that multiline secrets are correctly redacted in search results and file slices.
        │   ├── def test_an_excerpt_shows_no_long_line_of_a_key_file(workspace) # A diff puts a character before each line and holds a few of them; a settings file indents them.
        │   ├── def test_only_the_long_pieces_with_letters_and_digits_count_by_themselves(workspace) # A service account's key stands on one line of its file, after a name and a space; an address, a ruler or a word is no secret.
        │   ├── def test_a_diff_shows_no_line_of_a_secret(workspace) # Confirms that generated diffs do not reveal sensitive lines of a secret.
        │   ├── def test_a_git_diff_shows_no_line_of_a_secret(workspace, tmp_path) # Ensures that git-generated diffs are sanitized to remove secrets.
        │   ├── def test_the_end_of_a_log_shows_no_last_line_of_a_secret(workspace) # Validates that reading the end of a log file correctly masks secrets occurring at the tail.
        │   ├── def test_the_end_of_a_log_shows_no_last_line_of_a_long_secret(workspace) # Checks that large secrets at the end of a log file do not bypass redaction.
        │   ├── def test_a_long_document_is_shortened_after_the_scrub(workspace) # Ensures documents containing secrets are truncated or scrubbed appropriately in search queries.
        │   ├── def test_a_pack_says_so_when_only_a_heading_was_scrubbed(workspace) # Verifies that scrubbed content notifications appear when secret headings are redacted.
        │   ├── def test_a_section_that_ends_with_a_secret_shows_no_line_of_it(workspace, name, secret) # Confirms secret redaction logic in sections for different file formats and markers.
        │   ├── def test_a_secret_is_found_as_json_writes_it(workspace, secret, stored) # Checks that secrets are scrubbed correctly even when serialized into JSON strings.
        │   ├── def test_a_value_in_python_source_is_found(workspace) # Validates secret redaction in Python source code strings and repr/ascii outputs.
        │   ├── def test_a_read_that_a_model_asked_for_is_scrubbed_before_it_is_dumped(workspace, seed_api_llm_profile) # A .json file writes the line breaks of a key as \n, and the dump of what was read writes those once more.
        │   ├── def test_a_heading_is_not_found_by_a_part_of_a_secret_in_it(workspace) # Ensures that partial matches of a secret do not incorrectly reveal or expose redacted content.
        │   ├── def test_code_is_found_by_a_name_that_is_a_stored_value_too(workspace) # Verifies that non-secret code remains discoverable even if its name matches a stored value.
        │   ├── def test_a_text_search_counts_nothing_inside_a_marker(workspace) # "T" and "R" stand in the secret and in the marker's own words.
        │   └── def test_a_failed_patch_quotes_the_file_to_a_person_only(workspace, first, second) # Verifies that failed code patches correctly handle sensitive data exposure based on the triggering origin.
        ├── test_session_attribution.py # Unit, fitness, and JS behavioral tests for Sprint A2.11 session attribution and LLM gateway origin enforcement.
        │   └── class TestSessionAttribution(unittest.TestCase) # Verifies Sprint A2.11 session_id attribution across bridge_ledger, bridge_heal_audit, llm_telemetry, recovery, and JS stack provenance.
        ├── test_session_leases.py  # Read-only sets under the session's lease: renewal by activity only, the idle setting, the turn's hold and run deadline, the write door's ref...
        │   ├── class LeaseCase(BridgeCase) # Provides a testing harness for session-based file leases, including clock control and workspace barrier synchronization.
        │   ├── class TestTheSetLivesUnderTheSessionsLease(LeaseCase) # Verifies that read-only sets are bound to active session leases and expire correctly upon idle timeouts.
        │   ├── class TestTheWriteDoor(LeaseCase) # Ensures that write access is strictly gated by the session's lease validity and renewed by activity.
        │   ├── class TestALapsedSessionResumes(LeaseCase) # Validates that resuming an expired session reinstates state and correctly identifies stale file changes.
        │   ├── class TestTheBackgrounder(LeaseCase) # Tests that background maintenance identifies and cleans up stale entries and expired leases.
        │   ├── class TestTheAgentTurn(LeaseCase) # Confirms that agent turns accurately detect changes in held files and respect session-specific idle settings.
        │   ├── class TestRound3q(_TurnCase) # The 3p check's finds: a paused turn keeps its set; the turn's own run holds the session's lease; upkeep is never cut by a lease; an id-less...
        │   ├── class TestRound3r(_TurnCase) # The 3q check's finds: an unregister ends only what its own turn holds (a cancelled turn's late end leaves the next turn's set alone); only a...
        │   ├── class TestRound3s(_TurnCase) # The 3r check's find: the engine's side of turn ownership, through `_execute_agent_turn` with job ids.
        │   ├── class TestTheBackgrounderIsScheduled(LeaseCase) # Verifies the background upkeep task is correctly scheduled to run periodically in worker jobs.
        │   ├── class TestASubmitThatFails(_TurnCase) # The owner's pick (12-21): a prompt whose submit fails never ran, so it ends nothing the session holds: a paused turn's held files stay held...
        │   └── class TestTheLateTurnEndRace(_TurnCase) # Bridge-cut find bc-r3r-O-01 (round 4): a turn's end decided "mine" under the lock but released the lease outside it, so a step registered in...
        ├── test_session_readonly_writes.py # Round 3: read-only is the session's, every machine write checks it where it writes, and MCP is read-only.
        │   ├── class TestSessionReadonlyWrites(unittest.TestCase) # Tests read-only constraints for machine writes, session registration, and MCP/routine-based write refusals.
        │   └── def test_session_write_gate_is_in_place_for_every_test_whichever_ran_before(take) # Verifies that the session write authorization guard is correctly installed and active across tests.
        ├── test_session_rule_identities.py # Phase 4: the session rule on identities in the write-rules order.
        │   ├── class TestReadOnlyComesFirst(_SessionCase) # Ensures that read-only session restrictions take precedence over file write attempts for specific targets.
        │   └── class TestNoSession(_SessionCase) # Confirms that operations without an active session are refused unless they fall into exempt categories.
        ├── test_session_transaction_errors.py # 1b tests for #114 (failures inside session transactions raise and roll back) and #115 (_parse_json_field raises on corrupt JSON inside write...
        │   ├── def test_session_transaction_failures_raise_and_rollback(agent_workspace, case) # Row 9: Failures in settle_rename_session, settle_archive_session, and settle_plan_task_action raise inside the transaction, and agent/plan_t...
        │   ├── def test_rename_and_archive_routes_return_404_guard(agent_workspace) # Guard (Row 9): sessions/rename and sessions/archive HTTP routes return 404 on a missing session.
        │   ├── def test_corrupt_json_heals_from_assistant_snapshot_quarantines_and_notifies(agent_workspace, settlement, column, corrupt_val) # D1 (I-6, I-8): Corrupt or wrong-type JSON in a write transaction restores from the newest parseable assistant snapshot, quarantines raw byte...
        │   ├── def test_corrupt_json_falls_back_to_default_when_no_snapshot_parses(agent_workspace) # D1: When no assistant snapshot parses, a corrupt field falls back to its default, quarantines raw bytes, and emits a notice.
        │   ├── def test_corrupt_token_ledger_and_compacted_view_reset_with_quarantine_and_zero_llm_calls(agent_workspace) # D1: Corrupt token_ledger_json resets with notice; corrupt compacted_view_json resets to empty with notice and makes zero LLM calls.
        │   ├── def test_read_only_session_load_heals_corrupt_fields_without_500_or_db_write(agent_workspace) # D1: Read-only GET agent/messages/<sid> never 500s on corrupt or wrong-type JSON; it returns snapshot-restored values and repair_notices with...
        │   ├── def test_web_chat_state_merge_strict_on_corrupt_json() # D1: merge_web_chat_state stops being tolerant of corrupt or wrong-type JSON, while None/''/'null' still default to {}.
        │   ├── def test_missing_session_raises_in_committed_ingested_and_promote_transactions(agent_workspace) # I-7: settle_committed_transaction, settle_ingested_reply, and promote_to_file raise SessionNotFoundError when the session row is missing ins...
        │   ├── def test_plan_task_unknown_action_raises_400(agent_workspace) # I-26: Unknown action in settle_plan_task_action raises SessionActionError(400) instead of running complete_and_advance.
        │   ├── def test_repair_event_carries_event_kind_and_renders_as_notice_in_js(agent_workspace) # Item 2: Hydrated repair event carries event_kind='repair', and renderAgentMessageItem renders it as a notice showing its text rather than a...
        │   ├── def test_promote_to_file_heals_corrupt_active_plan_json_without_500(agent_workspace) # Item 3: promote_to_file heals corrupt active_plan_json (restoring from snapshot -> 200, or falling back -> 404), quarantining and recording...
        │   ├── def test_turn_start_heals_corrupt_columns_and_skips_snapshot_query_on_happy_path(agent_workspace) # Items 2 & 3: submit_prompt and _execute_agent_turn heal corrupt JSON columns from the newest assistant snapshot, and submit_prompt does not...
        │   ├── def test_handoff_heals_corrupt_web_chat_state_skips_query_when_clean_and_uses_resolve_target_context_length(agent_workspace) # Items 2 & 3: build_web_chat_handoff_branch heals corrupt web_chat_state_json (never silently skipping test runs), makes 0 snapshot queries o...
        │   ├── def test_rewind_heals_corrupt_compacted_view_and_web_chat_state_inside_transaction(agent_workspace, case_name, extra_cols, expected_q_cols) # Item 5: settle_forward_rewind heals corrupt compacted_view_json and/or web_chat_state_json inside the rewind transaction, quarantining each...
        │   ├── def test_session_ledger_does_not_import_session_views() # Import DAG guard: session_ledger.py (SQL layer) imports nothing from session_views.py (read model).
        │   ├── def test_resolve_session_budget_state_with_empty_and_zeroed_token_ledger(agent_workspace) # Item 6 (Guard): resolve_session_budget_state produces identical budget/ceiling state for {} and zeroed token_ledger defaults, while {} does...
        │   ├── def test_scope_checks_heal_corrupt_session_columns_before_evaluating_directives(agent_workspace) # Item 2: settle_ingested_reply and settle_completed_turn (when env.active_plan is absent) heal corrupt active_plan_json and working_set_json...
        │   ├── def test_paused_turn_missing_session_raises_per_status(agent_workspace, p_status) # Item 5: settle_paused_turn raises SessionNotFoundError when the session row does not exist (tested per pause status).
        │   ├── def test_missing_session_and_unknown_task_id_raise_inside_transactions(agent_workspace) # Item 5: settle_paused_turn (both pause statuses) and settle_completed_turn (s_row=None, live_row=None) raise SessionNotFoundError; complete_...
        │   ├── def test_paused_for_budget_heals_corrupt_compacted_view_and_web_chat_state(agent_workspace, case_kind) # Item 4a: settle_paused_turn(paused_for_budget) heals corrupt compacted_view_json and web_chat_state_json (with test watermark), quarantining...
        │   ├── def test_completed_turn_healing_preserves_fresh_compaction_when_stored_compacted_view_is_corrupt(agent_workspace) # Item 4b: When stored compacted_view_json is corrupt, settle_completed_turn quarantines and reports it while keeping the fresh updated_compac...
        │   ├── def test_execute_agent_turn_clears_stale_summary_when_compacted_view_is_corrupt(agent_workspace) # Item 3: When a turn starts on a corrupt compacted_view_json with a stale summary, _execute_agent_turn clears the stale summary before compac...
        │   ├── def test_healing_respects_explicit_none_active_plan_in_newest_snapshot(agent_workspace) # Item 6: When the newest assistant snapshot explicitly records active_plan=None, healing stops there and restores no plan instead of resurrec...
        │   ├── def test_plan_task_apply_task_actions_returns_400_and_rolls_back_on_bad_uri_or_kind(agent_workspace, case, bad_action) # Item 2: POST agent/plan_task apply_task_actions with bad URI or kind returns 400 (not 500) and rolls back.
        │   ├── def test_record_transaction_rejects_bare_string_committed_files_with_400(agent_workspace) # Item 2: POST agent/record_transaction with committed_files as a bare string returns 400 instead of iterating char-by-char.
        │   ├── def test_apply_task_actions_raises_and_rolls_back_on_missing_task_or_unknown_op(agent_workspace, bad_op, expected_status) # Item 3: apply_task_actions raises SessionActionError (404 for unknown task_id on complete/reopen/drop, 400 for unknown op) and rolls back.
        │   ├── def test_rewind_quarantines_corrupt_ws_and_plan_and_raises_on_missing_session(agent_workspace) # Item 5: supersede_from_message quarantines corrupt working_set_json and active_plan_json (with restored_from metadata when available) and ra...
        │   ├── def test_budget_ratchet_heals_corrupt_token_ledger_and_hydrate_clears_summary_on_corrupt_cv(agent_workspace) # Item 5: settle_budget_ratchet quarantines corrupt token_ledger_json before overwriting; hydrate_session_payload returns empty summary when c...
        │   ├── def test_heal_session_row_returns_repaired_columns_and_parse_json_field_drops_strict() # Item 6: heal_session_row_in_memory returns repaired_columns; unused strict parameter is removed from parse_json_field.
        │   ├── def test_parse_json_field_handles_empty_and_null_cleanly() # Guard: None, '', and 'null' still return a fresh default, while non-strict reads stay resilient.
        │   ├── def test_apply_task_actions_strict_batch_validation_and_rollback(agent_workspace, case, actions, expected_status) # Third Review Item 3: validate_strict_plan_actions checks each op against the evolving batch state and raises SessionActionError (400 missing...
        │   └── def test_delete_session_removes_quarantine_rows(agent_workspace) # Fourth Review Item 1: Deleting a session deletes its session_json_quarantine rows alongside chat_messages and chat_sessions in the same tran...
        ├── test_session_views_compaction.py # Tests a cut-off reply while a session is compacted
        │   └── def test_compact_session_history_falls_back_on_cutoff(agent_workspace, seed_api_llm_profile) # Verifies history compaction falls back to a deterministic digest when an LLM summary call is cut off.
        ├── test_settings_scope_rule.py # Tests that SETTINGS_SCOPE_MANDATE skips nested item_schema and fields sub-fields.
        │   └── class TestSettingsScopeRule(unittest.TestCase) # SETTINGS_SCOPE_MANDATE applies to top-level setting fields only; nested sub-fields inherit their parent's scope.
        ├── test_step_kinds.py      # Unit tests for the 18 step words, wherever a step's kind is read or taught.
        │   ├── def test_all_step_kinds_resolve_to_kind_side_and_mode(word, expected_kind, expected_side, expected_mode, ...) # Each of the 18 step words resolves to its kind, side, and mode, and is kept as written by normalize_active_plan_dict and TASK_MANAGE.
        │   ├── def test_a_word_that_is_no_step_word_is_refused_everywhere(bad_word) # An unknown word, and a word that only names a mode, is refused by the table, a plan's steps, and a plan in Markdown (naming the step id).
        │   ├── def test_a_session_that_still_holds_a_dropped_word_opens_and_goes_on(dropped_word) # Guard: a plan saved before the words went is not converted, settles safely to explain (/ask) instead of edit, and reading or changing its ot...
        │   ├── def test_a_step_without_a_word_opens_as_an_edit_and_no_caller_sets_another_default() # A step that names no kind opens in edit mode, and resolve_step_mode takes nothing but the word.
        │   ├── def test_the_mode_verify_is_still_there_and_no_step_word_opens_in_it() # A routine or a command may still ask for the mode verify, and none of the 18 words leads to it.
        │   ├── def test_step_kinds_leaf_module_purity() # plans/__init__.py is empty, step_kinds.py imports nothing from insetu outside B1, and schemas/plan.py stops importing step_state.
        │   ├── def test_step_dict_carries_resolved_mode_without_writing_mode_to_markdown() # A step dict carries its resolved mode after parsing, ADD, and UPDATE, and mode is never written into the plan's Markdown.
        │   ├── def test_step_state_routines_and_banner_use_kind_table_under_auto(word, expected_mode, expected_routine, expect_talk_label) # /auto resolves a step's kind through the table to its mode, routes to the right sub-routine, and formats the plan banner by mode (labelling...
        │   ├── def test_plan_banner_goes_by_the_mode_and_not_by_the_word() # A single experiment step needs no banner, as an edit step doesn't; an inquire step gets the exploratory note, as explore mode does.
        │   ├── def test_invalid_kind_refused_with_same_hop_note_api(agent_workspace, seed_api_llm_profile, bad_kinds) # An invalid TASK_MANAGE kind (or multiple in one reply) is refused with a same-hop note naming every bad step and listing all accepted kinds...
        │   ├── def test_invalid_kind_refused_in_web_chat_re_pauses_and_stages_nothing(agent_workspace, bad_kind) # Over web chat, a reply with an invalid kind re-pauses the same node with a refusal note listing accepted kinds and stages nothing.
        │   ├── def test_plan_tasks_invalid_kind_refused_without_staging(agent_workspace, seed_api_llm_profile, bad_kinds) # plan_tasks JSON declaring invalid or dropped step words never crashes fetch_context, stages nothing, and refuses on one short line naming ev...
        │   ├── def test_user_override_of_step_kinds_reaches_prompts_refusal_and_schema_directive(agent_workspace, seed_api_llm_profile, surface) # A user override at ctx://prompts/.templates/user/step_kinds.md is read by routine includes, API/web-chat refusal notes, and plan/insetu_plan...
        │   ├── def test_every_prompt_that_describes_steps_teaches_the_18_words(agent_workspace, where) # Each prompt that tells a model or an author how to write a step includes the single step-kinds home, names and explains the exact 18 words,....
        │   └── def test_the_task_manage_example_uses_step_words() # Every kind in the patch protocol's TASK_MANAGE section is a step word, and non-edit examples use reads: rather than targets:.
        ├── test_step_state.py      # Sprint A2.8 Part 1 (1b failing tests first) covering step kinds, targets vs reads, run pins, mode prompts, tier floors, and same-window delt...
        │   ├── def workspace(agent_workspace) # Reuses the shared isolated single-repo ('alpha') workspace fixture.
        │   ├── def test_task_manage_update_changes_kind_and_refuses_invalid() # TASK_MANAGE UPDATE changes a step's kind to another accepted word and refuses an unknown kind.
        │   ├── def test_step_state_settled_deterministically_from_commands_pills_and_plan(case_name, kwargs, expected_mode, expected_scope) # Commands, pills, active step kind, and completed plans settle (epistemic_mode, scope_mode) deterministically with zero LLM calls.
        │   ├── def test_description_and_test_contract_files_land_in_reads_not_targets(workspace) # Files named in a step's description or test_contract go to reads, never targets.
        │   ├── def test_step_reads_mount_full_and_marked_read_only(workspace) # Step reads build on readonly_files, mount at full lens, and appear under READ-ONLY REFERENCE FILES.
        │   ├── def test_patch_to_step_read_refused_including_cross_file_op(workspace, patch_kind) # A patch touching a step's read (named in description, no import link to target) is refused visibly.
        │   ├── def test_patch_outside_targets_and_reads_staged_with_warning(workspace) # A patch to a file outside both targets and reads is still staged, with a warning.
        │   ├── def test_task_manage_update_promoting_read_to_target_staged_for_approval() # TASK_MANAGE UPDATE moving a file from reads into targets is staged for approval (never auto-applied).
        │   ├── def test_run_pins_survive_step_rotation(workspace, brief_kind) # Both a plan-source brief and a user-pinned non-plan brief survive step rotation from T1 to T2.
        │   ├── def test_query_context_file_recorded_in_step_reads_and_survives_turn(workspace) # A file fetched via QUERY_CONTEXT is recorded in the active step's reads and survives the next turn's scoping.
        │   ├── def test_each_mode_reaches_its_prompt_section_and_only_edit_asks_for_patches(workspace, mode_name, routine_id, node_id) # Each of the 6 modes selects its own declared mode_prompts section; only edit asks for patches.
        │   ├── def test_four_ask_modes_and_two_code_modes_compile_to_distinct_prompts(workspace) # The four ask modes compile to four distinct prompts, and code's edit/verify modes compile to two distinct prompts.
        │   ├── def test_node_below_mode_floor_refused(mode_name, bad_tier) # A mode-carrying node declaring a tier below its mode's floor is refused with ValueError.
        │   ├── def test_mode_carrying_node_omitting_tier_uses_mode_floor_and_raise_accepted() # Omitting tier on a mode-carrying node resolves to the mode's default/floor; raising above floor and support nodes are accepted.
        │   ├── def test_custom_routine_without_carries_step_mode_enforces_floor() # A custom routine with no carries_step_mode field enforces the mode floor on its top-level non-classifier LLM node.
        │   ├── def test_all_legacy_tier_aliases_and_unknown_names_refused(workspace, bad_tier) # Every legacy tier alias and unknown tier name is refused by _normalize_tier_name, _resolve_tier_execution_target, and validate_routine_defin...
        │   ├── def test_workspace_routine_with_old_tier_name_reported_and_refused(workspace) # A workspace routine on disk with an old tier name is reported as invalid_tier in Routine Studio and refused when executed.
        │   ├── def test_delta_unchanged_file_at_lower_lens_stays_listed(workspace) # An unchanged file sent at full and later packed at slice stays in unchanged_uris and keeps 'full' as highest lens.
        │   ├── def test_delta_promoted_lens_resends_and_upgrades_highest_lens(workspace) # Guard: an unchanged file sent at slice and promoted to full re-sends and upgrades highest lens to full.
        │   ├── def test_delta_changed_source_file_resends(workspace) # Guard: a file modified on disk re-sends even when requested at a lower lens.
        │   ├── def test_delta_query_context_forces_resend_of_unchanged_file(workspace) # An unchanged file named in the current QUERY_CONTEXT is always re-sent in full.
        │   ├── def test_delta_pre_change_sent_hashes_entry_upgrades_cleanly(workspace) # A pre-change sent_hashes entry (old rendered hash or malformed entry) safely re-sends once and upgrades to source-hash keying.
        │   ├── def test_delta_after_rewind_honours_restored_sent_hashes(workspace) # After forward rewind, files sent before the rewound turn stay listed at lower lenses while files first sent in the rewound turn re-send.
        │   ├── def test_orchestrator_refuses_readonly_patch_without_staging_and_names_whole_batch(workspace) # I-14, I-58: A mixed target+read patch refused by apply_and_verify is not staged in unapplied_patches, and the refusal explains the whole bat...
        │   ├── def test_ingest_reply_refuses_patch_to_step_read_and_warns_out_of_target(workspace, case) # I-53: Pasted replies via settle_ingested_reply refuse patches to active step reads and warn on files outside both targets and reads.
        │   ├── def test_bridge_gate_refuses_active_plan_read_even_without_reads_expansion(workspace) # I-28: The read-only gate checks active_plan reads directly even when envelope.readonly_files was not populated by expand_scouted_working_set...
        │   ├── def test_bridge_gate_refuses_rename_covering_read_and_warns_cross_file_target(workspace, case) # I-34: RENAME whose scope covers a step read is refused; RELOCATE targeting an unlisted file emits an out_of_target warning.
        │   ├── def test_orchestrator_surfaces_out_of_target_warnings_in_result(workspace) # I-13: out_of_target_warnings from apply_and_verify are surfaced in execute_declarative_routine's return dict and response.
        │   ├── def test_task_manage_update_non_read_target_not_falsely_staged_as_promotion(workspace) # I-2: settle_ingested_reply passes active_plan to partition_turn_task_directives so UPDATE adding a non-read target auto-applies rather than...
        │   ├── def test_task_manage_add_upsert_and_uncanonical_uri_cannot_bypass_read_promotion(case) # I-3, I-4: TASK_MANAGE ADD upserting an existing task and uncanonical URIs are caught by the read-promotion gate.
        │   ├── def test_envelope_drop_prunes_reference_targets_and_preserves_user_pinned_source(case) # I-20, I-21: Dropping a file prunes reference_targets; add_reference_target never overwrites user_pinned or constitution.
        │   ├── def test_single_task_plan_with_reads_renders_meta_banner() # I-35: A 1-task edit plan with reads renders the active plan banner including its read-only files.
        │   ├── def test_plan_source_uri_skips_constitution_doc(workspace) # I-54a: plan_source_uri skips governance constitution docs and selects the actual brief in meta/data.
        │   ├── def test_global_code_slices_excludes_step_reads(workspace) # I-54b: expand_scouted_working_set_targets excludes step_reads from global_code_slices passed as slice_uris.
        │   ├── def test_out_of_target_warning_fires_when_active_step_has_empty_targets() # Tests that patches modifying files outside target scopes emit warnings when targets are empty.
        │   ├── def test_promoted_target_stored_canonically_and_removed_from_reads() # Carryover: promoting an uncanonical URI (alpha/helper.py) stores canonical vfs://alpha/helper.py in targets and removes it from reads.
        │   ├── def test_explicit_commands_override_active_plan_and_completed_plan(case_name, mode, routine_id, active_plan, ...) # I-1 (D1): Explicit /ask, /code, and /plan commands set their own mode regardless of active or completed plan steps.
        │   ├── def test_mode_section_coverage_validated_and_missing_section_raises(workspace) # I-1: A mode-sectioned routine missing a required mode section fails validation/check and raises at runtime (never falling back to edit or em...
        │   ├── def test_default_epistemic_mode_settles_custom_routine_and_warns_on_undeclared_bridge_sync(workspace) # I-59 (D2): default_epistemic_mode settles custom routines; bridge.sync without default_epistemic_mode warns in check_routine; built-in patch...
        │   ├── def test_submit_prompt_forwards_pill_epistemic_mode_and_scope_mode(workspace) # I-47a: submit_prompt forwards pill, epistemic_mode, and scope_mode into extra_inputs for the agent worker.
        │   ├── def test_fast_nodes_piggyback_epistemic_mode_and_scope_mode(workspace) # I-47b: classify_intent piggybacks epistemic_mode and scope_mode onto RoutineEnvelope without an extra LLM call.
        │   ├── def test_resolve_and_check_node_tier_refuses_unknown_mode() # I-61: resolve_and_check_node_tier refuses an unknown epistemic_mode instead of coercing to edit.
        │   ├── def test_unset_active_task_id_falls_back_to_first_open_task_and_qc_refreshes_banner(workspace) # I-41: Unset active_task_id falls back to the first open task in resolve_step_state and resolve_envelope_query_directives, and QUERY_CONTEXT...
        │   ├── def test_second_consecutive_invalid_kind_refused_with_nothing_staged(workspace, transport) # I-10: A second consecutive reply with an invalid kind ends refused with a visible message and stages nothing (patches included).
        │   ├── def test_web_chat_kind_retry_preserves_recalled_messages_and_clears_feedback(workspace) # I-11a: Web-chat kind retry preserves recalled_messages_text, shows feedback on re-pause, and clears feedback after the retry.
        │   ├── def test_api_kind_retry_preserves_query_context_expansion(workspace) # I-11b: On API, a kind retry after a QUERY_CONTEXT hop preserves the expanded file content in the retry messages.
        │   ├── def test_reduce_plan_actions_raises_on_invalid_kind(case, action) # I-33: reduce_plan_actions raises ValueError on an invalid kind instead of silently skipping or coercing.
        │   ├── def test_plan_markdown_round_trips_kind_and_reads_and_task_manage_checklist() # Verifies plan markdown serialization round-trips and TASK_MANAGE checklist directive parsing.
        │   ├── def test_auto_subroutine_refusal_surfaces_message_and_stages_nothing(workspace) # Carryover: /auto routing to code carries a child node refusal up with non-empty ⛔ message, refused=True, and nothing staged.
        │   ├── def test_reconcile_working_set_inserts_missing_run_pin_and_persists_run_pin_flag(workspace) # I-6, I-7: reconcile_working_set_ttl inserts a missing run pin, and settle_completed_turn persists run_pin=True on working_set_json rows.
        │   ├── def test_rotation_edge_cases_empty_targets_and_read_idle_turns_reset(workspace, case) # I-29: Advancing to a step with empty targets demotes prior targets (even if reads is also empty) and resets idle_turns on active reads.
        │   ├── def test_completing_last_plan_task_releases_run_pin(workspace) # Gap 1a: Completing the last open task in a plan releases run_pin=False on the brief so it ages and evicts normally.
        │   ├── def test_replacing_plan_source_releases_old_run_pin_and_pins_new(workspace, case, old_src, new_src) # Gap 1b: Any change in plan source_uri from a stored plan with tasks (including to or from '') releases old run pins and pins the new source.
        │   ├── def test_non_plan_run_pin_hydrated_at_turn_start_survives_step_deferral(workspace) # Gap 2: A run_pin=True working_set_json row that is not the plan source is hydrated at turn start and survives step deferral.
        │   ├── def test_rewind_snapshot_preserves_run_pin_flag(workspace) # Gap 3: submit_prompt preserves run_pin on pre_ws rows so forward rewind restores run_pin=True.
        │   ├── def test_cognitive_tiers_single_home_in_llm_catalog_and_epistemic_modes_ssot() # I-26: COGNITIVE_TIERS and validate_tier_name live in llm_catalog.py; schemas/plan.py keeps no list of kinds of its own.
        │   ├── def test_llm_routes_return_400_on_invalid_tier(workspace, endpoint) # I-25: engine_llm routes return HTTP 400 with an error message on unknown/legacy tier names instead of HTTP 500.
        │   ├── def test_every_discovered_builtin_and_extension_routine_is_canonical_and_passes_floor(workspace) # I-24 (D3): Every routine from list_available_routines(ctx) (extensions included) validates cleanly, declares default_epistemic_mode and carr...
        │   ├── def test_orchestrator_cost_accounting_uses_resolved_node_tier(workspace) # I-23: llm_contract records the resolved tier on node_record['tier'] and orchestrator passes it to estimate_call_cost_usd.
        │   ├── def test_step_state_module_purity_and_extractions() # 5b purity & I-44a: accumulate_scout_candidates lives in rag_scout.py, resolve_raw_node_prompt in routine_loader.py, and step_state.py has no...
        │   ├── def test_resolve_tier_execution_target_is_public_in_llm_pool() # I-44e: llm_pool exposes public resolve_tier_execution_target (retiring private _resolve_tier_execution_target).
        │   ├── def test_query_context_force_resend_clears_after_pack(workspace) # I-15: query_context_requested_uris is cleared after packing so the file is not force-resent in full on every later pack.
        │   ├── def test_check_routine_reports_invalid_tier_inside_loop_body(workspace) # I-22: check_routine inspects loop body LLM nodes and reports invalid_tier errors.
        │   ├── def test_node_carries_step_mode_transitive_parents_string_false_and_missing_id(case) # I-36: node_carries_step_mode handles string 'false', transitive llm -> exec -> llm ancestry, and missing node id.
        │   ├── def test_invalid_mode_suffix_rejected_and_empty_templated_tier_falls_back_to_mode_default(workspace) # I-38: Unknown mode suffixes in ## node:mode are rejected by validate_routine_definition and check_routine; empty templated tier falls back t...
        │   ├── def test_code_verify_step_without_targets_skips_scout_and_plan_loop(workspace) # I-40: Running /code on a verify step with targets=[] skips load_overview and scout_and_plan_loop.
        │   ├── def test_routine_authoring_guide_documents_step_state_frontmatter_and_floors() # I-44f: routine_authoring_guide.md documents default_epistemic_mode, carries_step_mode, mode_sections, ## node:mode, and tier floors.
        │   ├── def test_auto_subroutine_carries_readonly_refusal_and_out_of_target_warnings(workspace, case) # F1: Under /auto (workspace_turn -> code), child refused_readonly and out_of_target_warnings propagate to the root result.
        │   ├── def test_active_step_target_outranks_run_pin_and_reverts_to_readonly_after_step(workspace) # F2: A file that is both a run pin and the active step's target is editable during that step, and read-only again once the step advances.
        │   ├── def test_unsourced_plan_replacement_releases_old_run_pins(workspace) # F3: Replacing an unsourced plan (source_uri='') with a different unsourced plan releases old non-plan run pins.
        │   ├── def test_plan_ledger_active_task_skips_completed_active_task_id() # Tests that the plan ledger correctly skips completed tasks when evaluating the active step.
        │   ├── def test_auto_open_step_kind_picks_routine_on_intent_mismatch(workspace, case, step_kind, classifier_intent, ...) # Item 2a: Under /auto with an open plan step, the step's kind picks the mode and the routine (edit -> code; explore/plan/audit/explain -> ask...
        │   ├── def test_auto_no_open_step_clamps_mismatched_mode_to_routine_default(workspace, case, classifier_intent, piggy_mode, ...) # Item 2b: Under /auto with no open step, intent picks the routine and any piggybacked mode outside that routine's mode_sections falls back to...
        │   ├── def test_piggybacked_scope_only_preserves_routine_default_epistemic_mode(workspace) # Item 2 (3rd review): apply_piggybacked_step_state preserves routine's default_epistemic_mode when a fast node returns only scope_mode.
        │   ├── def test_first_turn_plan_source_run_pin_mounts_readonly_unless_active_target(workspace, case) # Item 3a: On the turn that first discovers the plan source, expand_scouted_working_set_targets mounts it read-only at full lens unless it is...
        │   ├── def test_settle_paused_turn_releases_old_run_pins_on_plan_replacement(workspace) # Item 3b: settle_paused_turn passes prev_plan to resolve_active_run_pins so replacing a plan on a paused web-chat turn releases old run pins.
        │   ├── def test_execute_agent_turn_hydrates_saved_plan_without_active_task_id(workspace, case) # Item 3c: _execute_agent_turn hydrates any saved plan with tasks even when active_task_id is None.
        │   ├── def test_step_reads_mount_full_when_scouting_skipped(workspace, case) # Item 4: Active step's reads mount read-only at full lens at turn start even when scouting is skipped.
        │   ├── def test_ingest_reply_enforces_run_pin_readonly_unless_active_target(workspace, case) # Item 5a: settle_ingested_reply refuses pasted patches to run-pinned files unless the file is an active step target.
        │   ├── def test_ingest_reply_refuses_invalid_kind_and_stages_nothing(workspace) # Item 5b: On the paste path, an invalid kind in TASK_MANAGE produces a refusal note and stages nothing from that reply.
        │   ├── def test_plan_uris_canonicalized_at_ingress_and_query_context_comparison(workspace) # Item 6: reduce_plan_actions(ADD), parse_plan_markdown, partition_turn_task_directives(promote_reads), and resolve_envelope_query_directives...
        │   ├── def test_rename_glob_scope_does_not_overmatch_and_warns_outside_targets(case) # Tests RENAME glob scoping and validation of targets for RENAME operations.
        │   ├── def test_settle_completed_turn_does_not_rotate_when_active_task_unchanged(workspace) # Item 8: Applying TASK_MANAGE ADD without changing the active task does not re-rotate the working set or demote user pins.
        │   ├── def test_settle_completed_turn_never_stages_invalid_kind_actions(workspace) # Completed turn settlement never stages invalid TASK_MANAGE kind actions for UI approval.
        │   ├── def test_auto_pill_or_explicit_mode_picks_routine_over_step_and_intent(workspace, case, extra_inp, plan_kind, ...) # Closing Item 1: Under /auto, a pill or explicit epistemic_mode picks the routine (ask vs code) over open-step kind and classifier intent.
        │   ├── def test_stale_completed_active_task_id_skipped_by_meta_banner_and_scouting(workspace, case) # Closing Item 2 (Python): format_active_plan_meta_projection and expand_scouted_working_set_targets skip a completed active_task_id to the fi...
        │   ├── def test_reconcile_working_set_canonicalizes_legacy_schemeless_plan_uris() # Closing Item 3: reconcile_working_set_ttl normalizes legacy scheme-less active_plan_targets, active_plan_reads, and run_pins to canonical UR...
        │   ├── def test_user_pins_survive_rotation_and_promotion_approval(workspace, case) # Closing Item 4: User-pinned files keep tier='pinned' and user_pinned=True across step rotation and promotion approval.
        │   ├── def test_a_step_whose_writes_were_not_confirmed_says_so(workspace) # Gate-fix round 4 (the owner's call 12-22): a bridge transaction whose writes akasa didn't confirm in time is `not_confirmed`; the step repor...
        │   ├── def test_a_loop_stops_when_its_sync_was_not_confirmed(workspace) # The r4 check (Fable): a loop node stopped only on a refused body, so a body whose bridge.sync wasn't confirmed (sent, may still land) was se...
        │   ├── def test_nothing_runs_after_a_sync_that_was_not_confirmed(workspace) # The recheck (Fable 3, Opus C): a later node still ran after a sync akasa didn't confirm, and a resumed run sent the same sync again.
        │   ├── def test_a_sub_routines_unconfirmed_sync_stops_its_parent(workspace) # The second recheck (Fable 3): a nested routine's node read `completed` unless the child was refused, so the parent's next sync ran after the...
        │   └── def test_a_loop_body_stops_after_a_sync_that_was_not_confirmed(workspace) # The third recheck (Fable 3): inside a loop's body, later waves still ran after a sync akasa didn't confirm.
        ├── test_step_state_js.py   # Pytest-style Node behavioral tests (one process per case) for Sprint A2.8 Part 1 next-step drafting and read-to-target promotion buttons.
        │   ├── def test_queue_next_plan_step_mode_for_each_kind(kind, server_mode, expected_draft_mode, expected_agent_mode, ...) # queueNextPlanStep, InSetuAgentPlanStepper, and agent.js follow the server-provided mode (defaulting to edit when omitted).
        │   ├── def test_staged_read_to_target_promotion_button_names_file_and_move() # A staged read-to-target promotion renders the promoted filename and move on its button instead of 'update: T2'.
        │   ├── def test_applying_one_staged_action_keeps_remaining_staged_actions() # I-49: Applying one staged task action drives the real agent.js listener and keeps remaining staged actions.
        │   ├── def test_queue_next_plan_step_preserves_run_pins_clears_stale_targets_and_sets_reads() # I-8: queueNextPlanStep keeps run_pin files, clears stale prior targets when nextTask.targets is empty, and populates referenceFiles from nex...
        │   ├── def test_format_staged_task_action_label_handles_trailing_slash_with_insetu_uri() # I-43: formatStagedTaskActionLabel uses InSetuURI so URIs with a trailing slash do not yield an empty name.
        │   ├── def test_drafted_next_step_carries_its_mode_browser_to_server(kind, mode) # queueNextPlanStep -> InSetuCoreAgent._sendPrompt sends epistemic_mode to agent/prompt, and the server settles to the same mode.
        │   ├── def test_drafted_epistemic_mode_cleared_on_mode_change_or_slash() # Item 1: Switching the composer mode or typing a slash command clears the drafted epistemic_mode.
        │   ├── def test_format_staged_task_action_label_add_with_promote_reads() # Item 6: formatStagedTaskActionLabel renders the promotion label for an ADD that promotes reads.
        │   └── def test_plan_stepper_skips_completed_active_task_id() # Closing Item 2 (JS): InSetuAgentPlanStepper skips a completed active_task_id and displays the first open task.
        ├── test_step_timer.py      # Checks the step timer: each mark gets the time since the previous one, repeated steps add up, and nested marks are attributed inside out.
        │   └── class TestStepTimer(unittest.TestCase) # StepTimer attributes the time since the previous mark to the named step and passes the step's value through.
        ├── test_sutram_compliance.py # Unit tests verifying Sutram consumer linter and JavaScript fitness compliance across core and extensions.
        │   └── class TestSutramCompliance(unittest.TestCase) # Executes Sutram's official consumer linter and inSetu's JavaScript fitness rules against inSetu core UI components and domain extensions to...
        ├── test_telemetry_domain_rule.py # Tests for TELEMETRY_DB_DOMAIN_ISOLATION: plain, f-string, '+' join and multi-line reads and a write are flagged outside the llm domain; a ta...
        │   └── class TestTelemetryDomainIsolationRule(unittest.TestCase) # Every way the codebase writes SQL (plain, f-string, '+' join, multi-line) is caught outside the llm domain.
        ├── test_test_command_approval.py # P5 tests: no self-approval, approvals per workspace and repo, approval hidden from MCP and banned in routines.
        │   ├── class TestNoSelfApproval(unittest.TestCase) # The run paths take no approval flag, so whoever asks for a command cannot also approve it.
        │   ├── class TestApprovalRecord(unittest.TestCase) # Approvals are recorded per workspace and repository, and checking never records one.
        │   └── class TestApprovalStaysHuman(unittest.TestCase) # The approval capability is restricted to human users and is hidden from MCP and routines.
        ├── test_testing_card.py    # Pytest-style Node behavioral tests (one process per case) for the test_run card, Tests tab, Bridge, and Chat entry points.
        │   ├── def test_card_action_model_and_surface_table() # Row 3.1: single test_run action declaration filtered across all 5 surfaces via showOnly/suppress.
        │   ├── def test_card_model_renders_all_run_kinds() # Row 3.2: card model covers requested, running, all finished statuses, degraded, partial, pinned, and group.
        │   ├── def test_requested_card_run_outcomes() # Row 3.3: requested card Run handles 202, 409 already started, 410 expired, and 403 needs_approval.
        │   ├── def test_stop_action_states() # Row 3.4: Stop handles running, pending, and finished (409).
        │   ├── def test_pin_idempotent_and_errors_card() # Row 3.5 (D3): testing/pin takes pinned: true/false; handles 409 unfinished, 413 over cap, idempotent pin, unpin.
        │   ├── def test_compare_with_explicit_and_missing_baseline() # Row 3.6: Compare with explicit baseline (200) and missing baseline (404).
        │   ├── def test_run_again_and_multi_repo_group_response() # Row 3.7: Run again sends working_tree/selection, and multi-repo handles {group_id, run_ids}.
        │   ├── def test_live_polling_stops_on_finished_at_and_disconnect() # Row 3.8 (Condition 6): deterministic scheduler; 2 subscribers = 1 request/tick, unsub 1 keeps polling, stops at finished_at and last unsub.
        │   ├── def test_log_viewer_offset_following_and_paging() # Row 3.9: deterministic followLog loop uses server next_offset only; handles empty, multi-byte UTF-8, refused read, final read after finished...
        │   ├── def test_bridge_test_this_patch_and_post_apply_card() # Row 3.10 (D2, D4): Bridge Test this patch sends active cells only + sourceSessionId; post-Apply runs touched repos.
        │   ├── def test_chat_session_runs_inline_cards() # Row 3.11 (D1): <insetu-testing-session-runs> fetches with session_id filter and renders one card per run with right surface.
        │   ├── def test_copy_for_chat_card_action() # Row 3.13: Copy for chat fetches GET testing/run/<id>/text and copies it.
        │   ├── def test_copy_full_log_action_reads_every_page() # 'Copy full log' sits in the send set beside 'Copy for chat', reads the log page by page to its end, and copies all of it.
        │   ├── def test_untrusted_failure_markup_renders_as_text() # Row 3.14: untrusted markup renders strictly as plain text values (never innerHTML/unsafeHTML or directive).
        │   ├── def test_tests_tab_list_and_filters() # Row 3.18 (Condition 4): Tests tab filters runs by repo, pinned, partial, both, and empty result.
        │   ├── def test_base_core_matches_core_modules_tuple() # Row 3.15: _baseCore in insetu_sdk.js matches CORE_MODULES_TUPLE in insetu/core/sdk/__init__.py.
        │   ├── def test_poller_reset_state_backoff_and_404_stop() # #16 (Condition 5): resetState cancels all timers; 404 stops polling.
        │   ├── def test_card_pin_mark_poller_rebind_and_bridge_runs() # #17, #21 (Point 3), #22/D8 (Point 11): no pin control on bridge/chat_inline; poller rebinds on run change; bridge runs component.
        │   ├── def test_chat_session_switch_stop_pin_and_detail_pane_features() # #18, #19, #20, #26/D11, #27: session switch clears old cards; stop/pin syncs chat; late followLog; compare lists & pager.
        │   └── def test_issue_53_toggle_labels_guard() # Row 3.17 (Guard): #53 toggle labels in AGENT_SETTINGS_SCHEMA state live-writing / P18 scope.
        ├── test_testing_profiles.py # Testing profiles, first slice: the release check as JUnit, an hour's cap, the commands route, the Tests tab's picker and in-place log.
        │   ├── def test_release_check_writes_one_case_per_version_and_suite(tmp_path) # The release check's results become JUnit, one case per Python version and suite.
        │   ├── def test_a_long_profile_may_declare_up_to_an_hour() # A profile across environments takes longer than a scoped run; the cap is an hour (it was 600 s).
        │   ├── def test_the_commands_route_lists_a_repositorys_profiles(testing_workspace, testing_client) # testing/commands lists shared and local profiles with approval, timeout and selection support.
        │   ├── def test_the_commands_route_refuses_an_unknown_repository(testing_workspace, testing_client) # testing/commands refuses a repository outside the workspace.
        │   ├── def test_insetu_declares_its_release_check_as_a_profile() # insetu's testing.md declares the release profile.
        │   ├── def test_insetu_profiles_name_a_program_the_runner_can_find() # The runner (akasa's execute_binary) looks the first word up on PATH from the server's folder, not the run's, and otherwise tries `python -m...
        │   ├── def test_the_tests_tab_runs_the_profile_picked_for_the_selected_repository() # The Tests tab lists the selected repository's profiles and runs the one picked.
        │   ├── def test_the_selected_runs_log_opens_in_place_of_its_card() # The log used to render below every run card, at the foot of the tab; it now opens where the run is.
        │   ├── def test_release_check_reports_each_step_and_keeps_the_logs(tmp_path) # End to end: a failing suite and a version that cannot be set up are each a result; logs are kept beside the JUnit.
        │   ├── def test_release_check_refuses_a_missing_junit_path(tmp_path) # --junitxml without a path stops with a clear message.
        │   ├── def test_release_check_runs_one_check_per_repository_at_a_time(tmp_path) # A live lock holder stops a second check; a killed one's lock is taken over.
        │   ├── def test_a_runs_default_baseline_comes_from_the_same_profile(testing_workspace, testing_client) # A unit run's default baseline comes only from earlier unit runs, never another profile's.
        │   ├── def test_the_run_list_is_keyed_by_run_id() # The run list is keyed by run id, so the open log keeps its place when a new run arrives.
        │   └── def test_a_profiles_history_survives_many_runs_of_another(testing_workspace) # A burst of one profile's runs neither hides nor sweeps away another profile's history.
        ├── test_testing_runner.py  # Complete Part 2 1b test suite with local tmp_path fixtures, immediate_jobs count assertions, full patch-target real-tree + scratch assertion...
        │   ├── def testing_workspace(tmp_path) # Creates an isolated workspace with repo 'alpha' using tmp_path and always resets kernel state.
        │   ├── def testing_workspace_two_repos(tmp_path) # Creates an isolated workspace with both 'alpha' and 'beta' declared before load_config.
        │   ├── def testing_client(testing_workspace) # Fixture providing a Flask test client for the testing runner blueprint.
        │   ├── def test_sdk_reexports_akasa_scratch_helpers() # Carry-over Item 6: insetu.core.sdk re-exports akasa's scratch helpers for Part 2's runner.
        │   ├── def test_approved_template_with_selection(testing_workspace, testing_client) # Verifies that approved test templates accept specific file selections for execution.
        │   ├── def test_junit_xml_filled_only_by_insetu(testing_workspace, testing_client) # Ensures the system enforces internal control over junit_xml file paths during test runs.
        │   ├── def test_command_without_tests_placeholder_refuses_selection(testing_workspace, testing_client) # Confirms that commands lacking the tests placeholder correctly reject file selection requests.
        │   ├── def test_edited_template_needs_approval(testing_workspace, testing_client) # Verifies that modifying an approved test template requires re-approval before execution.
        │   ├── def test_undeclared_repo_needs_approval(testing_workspace, testing_client) # Ensures running tests for an undeclared repository triggers a 403 response.
        │   ├── def test_approve_refuses_non_human_origins(testing_workspace, testing_client, origin) # Verifies that non-human origins are forbidden from approving test templates.
        │   ├── def test_approve_hidden_from_mcp() # Guard: testing.approve and testing.run are hidden from MCP and inaccessible to routines.
        │   ├── def test_selection_rejects_unsafe_kind(testing_workspace, bad_sel) # Validates that invalid or unsafe file selections are blocked by the testing runner.
        │   ├── def test_run_rejects_unsafe_selection_and_spawns_nothing(testing_workspace, testing_client, bad_sel) # Ensures that test runs with unsafe selections are rejected and do not spawn child processes.
        │   ├── def test_selection_accepts_valid_kind_and_marks_partial(testing_workspace, good_sel, kwargs) # Tests that valid test selections are correctly resolved and marked for partial execution.
        │   ├── def test_run_starts_for_human_origins(testing_workspace, testing_client, origin) # Confirms that human-originated test runs are accepted and initiated.
        │   ├── def test_request_creates_requested_run_without_spawning(testing_workspace, testing_client, origin) # Verifies that requested test runs are recorded but not immediately executed.
        │   ├── def test_run_starts_requested_run_by_id(testing_workspace, testing_client) # Validates that a previously requested test run can be explicitly started by its ID.
        │   ├── def test_protected_target_machine_held_editor_allowed(testing_workspace, rel_target) # Tests that machine edits to protected targets are held, while editor edits are accepted.
        │   ├── def test_approved_entry_script_stays_protected_after_restart(testing_workspace, testing_client) # Ensures entry scripts remain protected targets across system restarts.
        │   ├── def test_run_returns_202_and_streams_log_by_offset(testing_workspace, testing_client) # Verifies log streaming functionality using offset-based pagination for running tests.
        │   ├── def test_run_coalesces_duplicate_request(testing_workspace, testing_client) # Ensures redundant identical test run requests are coalesced into a single operation.
        │   ├── def test_stop_kills_tree_and_marks_cancelled(testing_workspace, testing_client) # Confirms that stopping a test run terminates the process tree and updates status.
        │   ├── def test_restart_failed_job_reads_interrupted(testing_workspace, testing_client) # Tests that failed jobs due to interruption are correctly surfaced as status interrupted.
        │   ├── def test_child_survival_across_restart_probe(testing_workspace, testing_client) # Starts a sleeping run, simulates worker restart, and asserts status='interrupted' and child_survived boolean recorded.
        │   ├── def test_two_repos_share_group_id(testing_workspace_two_repos) # Verifies that multi-repo test runs share a single group ID for coordination.
        │   ├── def test_run_session_attribution(testing_workspace, testing_client) # Verifies that test run records correctly attribute their parent session or remain unattributed.
        │   ├── def test_run_retention_and_pinned_baseline(testing_workspace) # Rule: last 20 unpinned runs are kept; pinned runs do not count toward the 20 and are never swept.
        │   ├── def test_scratch_swept_after_restart(testing_workspace) # Guard: expired scratch directory is swept by sweep_ephemeral_artifacts.
        │   ├── def test_result_classification(exit_code, xml_text, output_tail, timed_out, ...) # Tests the classification logic mapping test run outputs and exit codes to semantic result statuses.
        │   ├── def test_baseline_comparison_categories() # Tests the comparison logic for categorizing test results between baseline and current runs.
        │   ├── def test_partial_run_compares_own_tests_only() # Verifies that partial test runs correctly isolate comparisons to the tests actually executed.
        │   ├── def test_expected_failures_marking() # Tests the labeling logic for expected versus unexpected test failures.
        │   ├── def test_patch_target_kind(testing_workspace, kind, patch_text, expect_ok, ...) # Validates that patch operations correctly modify scratch files without altering the real workspace tree.
        │   ├── def test_patch_run_removes_scratch_after_pass_fail_or_stop(testing_workspace, testing_client, outcome, expected_status) # Ensures scratch directories created for patch-based test runs are cleaned up after completion or cancellation.
        │   ├── def test_patch_single_repo_resolves_sibling_akasa(testing_workspace) # Verifies that patch application correctly resolves relative imports or dependencies in sibling directories.
        │   ├── def test_patch_two_repos_sees_both_patched_copies(testing_workspace_two_repos) # Tests that multi-repo patches correctly apply changes to both target repositories simultaneously.
        │   ├── def test_patch_touching_protected_file_applies_in_scratch_without_live_hold(testing_workspace) # Verifies that patching a protected file succeeds in a scratch directory without modifying the repo.
        │   ├── def test_a_scratch_run_waits_for_no_one(testing_workspace) # What a commit would refuse for the person's sake (a full store, a RELOCATE with a protected end) runs in a scratch copy: nothing there waits...
        │   ├── def test_patch_ignores_task_manage_and_query_context(testing_workspace) # Ensures patches containing task management or query context blocks process successfully.
        │   ├── def test_ref_target_refused(testing_workspace, testing_client) # Confirms that requests to execute against forbidden 'ref' targets are rejected with a 400 error.
        │   ├── def test_single_test_runner_rule_catches_form(rel_path, source) # Validates that the single test runner mandate correctly flags prohibited testing execution patterns.
        │   ├── def test_single_test_runner_rule_exempts_allowed_paths(rel_path) # Guard: tests/, scripts/, .github/, and insetu/core/testing/ are exempt.
        │   ├── def test_pytest_discovery_mandate_catches_form(rel_path, source) # Validates that the pytest discovery mandate correctly identifies invalid or problematic test files.
        │   ├── def test_pytest_discovery_mandate_allows_valid_forms(rel_path, source) # Guard: TestCase subclasses with any name, conftest.py, and helper modules are allowed.
        │   ├── def test_requested_patch_run_persists_patch_and_verifies_digest(testing_workspace, testing_client) # Item 2i: testing.request stores patch text and digest; testing.run uses stored patch and refuses tampering.
        │   ├── def test_plan_ledger_gate_requests_without_failing_and_refuses_strict(testing_workspace) # Verifies that gate triggers testing requests in non-strict mode and blocks bridge sync in strict mode.
        │   ├── def test_routines_test_and_upkeep_read_no_missing_request_fields(testing_workspace) # Decision 1b: /test and /upkeep parse cleanly, use testing.request, and read no exit_code/stdout/stderr from it.
        │   ├── def test_patch_runs_with_different_digests_do_not_coalesce(testing_workspace, testing_client) # Issue #1: patch runs with different digests must not coalesce.
        │   ├── def test_stop_and_pin_refuse_non_human_origins(testing_workspace, testing_client) # Issue #18: stop and pin refuse non-human origins with 403.
        │   ├── def test_invalid_repo_target_and_string_list_fields_rejected_400(testing_workspace, testing_client) # Issue #17: unknown repo, unknown target, and string list fields return 400.
        │   ├── def test_pin_moves_artifacts_to_data_test_runs_and_unpin_keeps_ctx_paths(testing_workspace, testing_client) # Issue #4 & F4: pinning copies log/XML to ctx://test_runs/<id>/; unpinning flips pinned=False and keeps ctx:// paths readable.
        │   ├── def test_sweep_deletes_unpinned_ctx_artifacts_and_row(testing_workspace, testing_client) # F4 follow-up: sweeping a previously pinned, now unpinned run deletes its ctx://test_runs/ files and its row.
        │   ├── def test_pin_refuses_unfinished_run_and_over_cap_artifact(testing_workspace, testing_client) # F2 & F3: pinning an unfinished run returns 409; pinning over the 20 MB cap returns 413 without pinning.
        │   ├── def test_junit_node_id_and_selection_reject_absolute_or_escaping_segments(testing_workspace) # F1: resolve_junit_node_id and validate_selection refuse absolute-path segments pointing outside the repo.
        │   ├── def test_stop_refuses_finished_run_and_preserves_status(testing_workspace, testing_client) # Issue #8: stopping a finished run returns 409 and preserves its status.
        │   ├── def test_update_pyproject_ui_writes_and_agent_held(testing_workspace) # Decision D1 / Issue #13: UI update writes pyproject.toml via save_from_ui_tool; agent write is held.
        │   ├── def test_stop_on_pending_job_sets_finished_at(testing_workspace, testing_client) # Item 2: stopping a run whose job is still pending sets finished_at immediately.
        │   ├── def test_interpolate_payload_values_recursive_and_preserves_non_strings() # Round 4: interpolate_payload_values interpolates nested lists/dicts and leaves int, bool, and None unchanged.
        │   ├── def test_routine_test_with_and_without_target(testing_workspace) # Item 3: /test with target sends selection=[target]; bare /test omits selection (never ['']).
        │   ├── def test_runner_strips_secret_env_vars() # Guard (2.14): child_env('repo_code') strips secret-named variables.
        │   ├── def test_runs_session_id_and_finished_after_filters(testing_workspace, testing_client) # D1: GET testing/runs supports session_id and finished_after filters.
        │   ├── def test_patch_run_derives_repos_from_file_headers_and_respects_explicit(testing_workspace_two_repos) # D2 (Condition 5): patch run/request derives repos from FILE headers, refuses ctx://-only or unknown repo, and explicit repo wins.
        │   ├── def test_pin_explicit_boolean_is_idempotent(testing_workspace, testing_client) # D3: testing/pin takes pinned: true/false on a real finished run and is idempotent.
        │   ├── def test_pin_without_log_or_xml_returns_4xx_not_500(testing_workspace, testing_client) # D3 pre-existing bug: pinning a finished run with no log or XML returns 4xx with a message, never 500.
        │   ├── def test_bridge_run_carries_validated_session_id_and_request_ignores_payload(testing_workspace, testing_client) # D4 (Condition 2): testing/run validates payload session_id; testing/request ignores payload session_id for agent/routine/mcp.
        │   ├── def test_handoff_includes_finished_session_runs_with_watermark_on_send(testing_workspace) # D5 (Condition 1): draft twice, 2 branches in 1 wavefront, run finishing between draft & send, sent once, and rewind restores watermark.
        │   ├── def test_render_run_text_lists_every_failure() # The copy text lists every failure with its message (a 1b red run can have 70+), never 'omitted', and keeps the log path.
        │   ├── def test_render_run_text_trims_long_messages_not_failures() # A long failure message is trimmed (first lines kept, the trim marked); a short multi-line message is kept whole.
        │   ├── def test_no_private_akasa_worker_schema_import() # I-39: test_testing_runner.py must not import private symbols from akasa.*.
        │   ├── def test_web_chat_state_merge_preserves_unknown_keys_and_corrupt_json(testing_workspace) # Condition 1 (#2, #14): unknown keys survive completed turn, paused turn (with/without runs), checkpoint, and rewind; 'null'/corrupt reads as...
        │   ├── def test_handoff_21_runs_with_tied_timestamp_sent_once_each(testing_workspace) # #4 (Condition 2): 21 finished runs where 20th and 21st share finished_at are sent exactly once across two handoffs.
        │   ├── def test_requested_run_preserves_session_coalesce_pin_and_validation(testing_workspace, testing_client) # #1, #6, #7, #8, #10, #11, #12: session preservation, session-scoped coalescing, strict pin, empty/missing artifact, repos/empty patch, valid...
        │   └── def test_request_atomic_group_rollback_on_second_repo_failure(testing_workspace_two_repos) # #9 (Condition 4): if inserting the 2nd repo in a grouped testing.request fails, the 1st row and scratch dir are rolled back.
        ├── test_text_search.py     # Tests for gather.text_search, the deterministic, read-only search for exact text.
        │   ├── def test_text_search_separators_repos_and_vendored_ordering(tmp_path) # Guard: separator normalization, repo scoping, non-vendored-before-vendored ordering, 0-hit term, and read-only safety.
        │   ├── def test_text_search_token_budget_trimming_and_offset_paging(agent_workspace) # Guard: over-budget calls trim largest terms while keeping small terms whole, and offset paging returns the rest.
        │   ├── def test_text_search_default_budget_uses_catalog_and_200k_fallback(agent_workspace, seed_api_llm_profile) # Guard (I-23 / I-20): default token_budget uses 5% of context_length returned by llm.resolve_target (backed by model_catalog.json), falling b...
        │   ├── def test_fs_search_unchanged(agent_workspace) # Guard: Existing fs.search (fuzzy, .md only) continues to work unchanged.
        │   ├── def test_text_search_reads_vendored_through_vfs_and_no_raw_fallback(tmp_path) # I-11: Vendored files are read through ctx.vfs.read (seeing VFS overlay content), and when ctx.vfs.read returns None there is no raw disk fal...
        │   ├── def test_text_search_caps_tracked_vendored_file_size_before_vfs_read(agent_workspace) # I-11: Oversized vendored files tracked in topology_ledger are skipped by stat size check before calling ctx.vfs.read.
        │   ├── def test_text_search_vendor_walk_respects_gitignore_while_keeping_non_ignored_vendored(tmp_path) # I-10: Vendor walk applies .gitignore rules (skipping gitignored files inside vendor/) while still finding non-gitignored vendored files excl...
        │   ├── def test_text_search_applies_git_info_exclude_for_machine_callers_too(tmp_path) # #145 (Opus, check 1): the vendor walk read .git/info/exclude through the VFS as the caller, so once machines can't read .git/ the exclude ru...
        │   ├── def test_text_search_marks_mixed_case_vendor_dir_consistently(agent_workspace) # I-13: Vendored detection is case-consistent across walk and tracked files (e.g.
        │   ├── def test_text_search_scrubs_secret_crossing_preview_boundary(agent_workspace) # I-9: Secrets crossing column 240 are scrubbed from the full line before preview truncation so no prefix leaks.
        │   ├── def test_text_search_preview_window_includes_match_past_col_240(agent_workspace) # I-34: On a long/minified line where the match is past column 240, the 240-char preview window centers on the match.
        │   ├── def test_text_search_input_validation_returns_400(agent_workspace, bad_payload) # I-12: Invalid terms, repos, offset, offsets, token_budget, or over-cap term count return HTTP 400 (never 500 or silent fallback).
        │   ├── def test_text_search_budget_below_one_hit_still_advances_paging(agent_workspace) # I-12: A token_budget smaller than a single hit still returns 1 hit so offset paging always advances.
        │   ├── def test_text_search_has_no_llm_module_imports() # I-20 dependency fix: gather does not declare llm in __depends__, so text_search.py must not import insetu.core.llm.* or read llm's model_cat...
        │   └── def test_text_search_does_not_act_as_secret_oracle(agent_workspace) # Item 4: A line counts only if it still matches after secret scrubbing so searching for a secret confirms nothing.
        ├── test_thread_sites.py    # Tests verifying THREAD_ORIGIN_MANDATE covers akasa thread sites and workspace extension pre-import checks.
        │   ├── def test_akasa_unreviewed_thread_is_flagged(tmp_path) # Verifies that unauthorized thread creation in akasa site files triggers a THREAD_ORIGIN_MANDATE violation.
        │   ├── def test_akasa_unreviewed_timer_and_subclass_are_flagged(tmp_path) # Ensures THREAD_ORIGIN_MANDATE flags unreviewed Timer usage and Thread subclassing within akasa site files.
        │   ├── def test_akasa_reviewed_sites_exist_and_require_explicit_context(tmp_path) # Confirms reviewed akasa thread sites exist and requires them to use explicit contextvars.run calls.
        │   ├── def test_real_insetu_and_akasa_trees_pass_with_akasa_covered() # Validates that both the insetu and akasa repositories satisfy all THREAD_ORIGIN_MANDATE requirements.
        │   ├── def test_workspace_extension_raw_thread_rejected_before_import(tmp_path)
        │   ├── def test_workspace_extension_raw_timer_in_helper_rejected_before_import(tmp_path)
        │   ├── def test_workspace_extension_thread_subclass_rejected_before_import(tmp_path)
        │   ├── def test_workspace_extension_using_start_thread_and_start_timer_is_allowed(tmp_path)
        │   ├── def test_workspace_extension_loop_with_a_clean_context_is_allowed(tmp_path)
        │   ├── def test_workspace_extension_file_python_can_read_is_checked_in_any_encoding(tmp_path)
        │   ├── def test_workspace_extension_file_too_deep_to_parse_does_not_raise(tmp_path) # Unapproved files are read at boot too: an exception here kept insetu from starting.
        │   ├── def test_workspace_extension_check_parses_no_file_that_could_hold_up_the_start(tmp_path) # Parsing 1 MB takes seconds and hundreds of MB, and the scan runs before anything is approved.
        │   ├── def test_workspace_extension_context_variable_is_followed_by_scope(tmp_path)
        │   ├── def test_a_parameter_hides_an_outer_context_variable(tmp_path)
        │   ├── def test_workspace_extension_own_tests_and_vendor_folder_are_not_checked(tmp_path)
        │   └── def test_akasa_kernel_loop_may_not_copy_its_starters_context(tmp_path)
        ├── test_topology_manifest_freshness.py # Tests that incremental topology events honor .gitignore and that manifest caches never keep pre-commit state.
        │   ├── class TestIncrementalEventsHonorGitignore(_WorkspaceCase) # Watcher events for git-ignored files stay out of the ledger, as they do in a full scan.
        │   ├── class TestManifestCachesSeeCommittedState(_WorkspaceCase) # A read that lands between a writer's invalidation and its commit must not pin stale data in the 2 s cache.
        │   ├── def test_topology_worker_in_the_app_waits_two_seconds_before_reading_the_changes(agent_workspace, monkeypatch, app_settle_seconds) # Verifies that the topology worker enforces a settling delay before processing new changes.
        │   ├── def test_topology_changes_left_by_a_test_start_no_job_in_the_next(agent_workspace, monkeypatch) # Verifies that leftover topology changes do not trigger unintended jobs in subsequent tests.
        │   ├── def test_a_topology_run_under_way_when_a_test_ends_is_waited_for(agent_workspace, monkeypatch) # Verifies that active topology resolution events are fully awaited before a test teardown completes.
        │   └── def test_topology_worker_under_the_suite_does_not_wait(agent_workspace, monkeypatch) # Verifies that the topology worker processes changes immediately during test suite execution.
        ├── test_turn_settlement.py # Unit and fitness tests for Sprint A2.9 atomic turn settlement, single SQL writer per session table, concurrent seq allocation, cross-DB comm...
        │   └── class TestTurnSettlement(unittest.TestCase) # Verifies atomic turn settlement, concurrent sequence allocation, cross-DB recovery, and session-table fitness rules.
        ├── test_upkeep_stale.py    # A held upkeep write leaves a stale record, is never reported done while stale, and is redone once the hold is released or its lease lapses;...
        │   ├── class TestUpkeepHeldByReadOnly(BridgeCase) # KEEP
        │   ├── class TestEveryHold(BridgeCase) # Round 2 (Opus 1, 2): upkeep respects every registered hold, whoever triggered it, with or without a session of its own; a partial run releas...
        │   ├── class TestASettledSessionReleasesItsHold(BridgeCase) # Validates that session termination or settlement correctly removes associated read-only hold registrations.
        │   ├── class TestTheRedo(BridgeCase) # Round 2 (Fable 2, 3): the record survives until the rebuild landed; cartography is upkeep, run as 'system'.
        │   └── class TestARebuildThatDidNotLand(BridgeCase) # Ensures that failed file index updates are tracked as stale and automatically retried upon next access.
        ├── test_vendor_lock.py     # Tests sutram.lock.json and codemirror.lock.json provenance, stale-file pruning, drift detection, and the committed vendor trees.
        │   └── class TestVendorLock(unittest.TestCase) # The vendor locks record vendored build provenance and catch drift against committed files.
        ├── test_vfs_three_way_merge.py # Unit tests for 3-way OCC text merging, ancestor ring buffers, and conflict fallback files.
        │   └── class TestVfsThreeWayMerge(unittest.TestCase) # Tests OCC-based three-way text merging, ancestor ring buffers, and conflict fallback files.
        ├── test_view_activated_ban.py # Synthetic tests for LEGACY_VIEW_ACTIVATED_BAN: flags a handler and a call, allows the new hook and mentions in comments.
        │   └── class TestViewActivatedBan(unittest.TestCase) # Tests that LEGACY_VIEW_ACTIVATED_BAN flags prohibited handlers and calls while allowing new hooks.
        ├── test_waiting_moves_js.py # Tests that a delete waits behind a move or new file that is still in the offline queue, and what the person reads.
        │   ├── def test_a_delete_waits_behind_a_queued_move_and_goes_out_after_it() # Tests that a delete operation remains queued while a preceding move is pending, and executes upon success.
        │   ├── def test_the_delete_is_kept_for_the_person_when_that_move_is_refused() # Tests that a delete is held and flagged for the user if the required preceding move is refused.
        │   ├── def test_a_delete_waits_from_the_moment_the_app_is_online_until_the_move_is_answered() # In the seconds before the queue goes out, and while the move is on its way.
        │   ├── def test_archives_new_files_and_bulk_requests_count_too() # Tests that archives, new files, and bulk requests correctly block dependent deletes in the queue.
        │   ├── def test_nothing_else_waits() # Other requests go out at once past a waiting move, and a delete does where no move waits.
        │   ├── def test_a_delete_that_cannot_be_queued_is_not_said_to_wait() # Tests that a delete returns an immediate error rather than waiting when queuing is unavailable.
        │   └── def test_the_person_reads_that_the_delete_waits() # Nothing says "Deleted", in the message or in the status bar.
        ├── test_wave1_ratchets.py  # Wave 1 line-count ratchets and re-export contract tests for the System & Core Utils decomposition.
        │   └── class TestWave1Ratchets(unittest.TestCase) # Enforces Wave 1 A4 fitness ratchets, including banned imports, membrane boundaries, and module size limits.
        ├── test_workspace_extension_approval.py # Tests that .insetu/extensions/ code loads and is served only while its files match a person's approval, and that only a person can approve.
        │   └── class TestWorkspaceExtensionApproval(unittest.TestCase) # Only approved, unchanged workspace extensions are imported or served; only a person approves.
        ├── test_workspace_extensions_volume.py # Tests that ctx://extensions reaches the workspace's extensions folder, and that a machine's write there waits for a person.
        │   ├── class TestAPersonWritesThere(_ExtensionsCase) # Tests that human-authored extension changes commit directly, support undo, and handle lifecycle transitions.
        │   ├── class TestAMachineWaits(_ExtensionsCase) # Tests that agent-authored extension changes require human confirmation and handle volume restrictions.
        │   └── class TestReadsAndPlaces(_ExtensionsCase) # Tests VFS extension volume mounting, repository ownership, and directory-level workspace resolution.
        ├── test_workspace_mounts.py # Unit tests for InterWorkspaceVFSDriver, ws:// read-only write barriers, and cross-workspace event broadcasting.
        │   └── class TestWorkspaceMounts(unittest.TestCase) # Tests InterWorkspaceVFS security, cross-workspace write barriers, and event broadcasting.
        ├── test_workspace_swap_fsm.py # Behavioral unit tests for the synchronous workspace swap FSM and Bound-Scope StoreRegistry hydration.
        │   └── class TestWorkspaceSwapFSM(unittest.TestCase) # Behavioral and structural unit tests for the Synchronous Workspace Swap FSM: - Pattern 1: Bound-Scope Store Persistence (_boundScope, _scope...
        ├── test_write_isolation.py # Verifies that the test suite never writes a .insetu/ control directory into the checkout or ~/.insetu/install.key into the real home directo...
        │   ├── def probe_control_dir_write() # Subprocess probe invoked with -o python_functions=probe_* to exercise a daemon control-dir write.
        │   ├── def probe_install_key_write() # Subprocess probe invoked with -o python_functions=probe_* to exercise install.key creation.
        │   ├── def test_daemon_control_dir_is_not_inside_checkout() # Under tests/conftest.py, daemon cwd and control-directory paths must resolve outside the repo checkout.
        │   ├── def test_suite_run_does_not_create_control_dir_in_cwd(tmp_path) # Running pytest from a checkout directory must not create a .insetu/ control directory in cwd.
        │   ├── def test_a_test_file_that_boots_the_app_writes_in_neither_place(tmp_path) # A real test file, not a probe: the boot happens during collection, before any fixture could step in.
        │   └── def test_suite_run_does_not_write_install_key_to_real_home(tmp_path) # Running pytest with a sentinel HOME must never create ~/.insetu/install.key in that home directory.
        ├── vfs_diagnostics.py      # New helper: describe_vfs_resolution and the vfs_resolution_on_failure context manager.
        │   ├── def describe_vfs_resolution(uri, expected_path, workspace_id, expected_text) # One block of text: where `uri` resolves now, against where the test put the file.
        │   └── def vfs_resolution_on_failure(uri, expected_path, workspace_id, expected_text) # Run the block; if it fails, re-raise as an AssertionError carrying the resolution before and at failure.
        └── workspace_fixtures.py   # Single shared workspace builder, LLM profile seeder, and chat session seeder for agent, gather, and settlement unit tests.
            ├── def build_test_workspace(tmp_path, target_repos) # Creates an isolated workspace with the given target_repos and returns (workspace_dict, teardown_fn).
            ├── def own_topology_events() # Empties the file changes made inside it when it ends.
            ├── class FakeSSEResponse # Minimal context-manager HTTP response yielding SSE byte lines, optionally raising after partial chunks.
            ├── def make_sse_response(driver, scenario, text) # Builds a FakeSSEResponse for the requested provider driver and ending scenario.
            ├── def seed_api_llm_profile_for_workspace(workspace_id) # Configures an API-backed compute pool with distinct models per canonical tier including a thinking tier.
            └── def seed_chat_session(agent_ctx, sid, **extra) # Inserts a chat_sessions row for settlement tests and commits.
```
