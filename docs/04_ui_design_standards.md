# 04: inSetu UI Design Standards & UX Guardrails
**Identity**: The Architect.
**Mission**: To define the visual, spatial, and user experience (UX) constraints required to maintain a clean, high-performance, and distraction-free interface across the inSetu Workbench.

---

## 0. The yenVUI "House Style", Beautiful Baseline & Semantic-First Parameterization
**inSetu is the reference implementation and default consumer of the `sutram`/`yenVUI` presentation chassis.** 
Because of this relationship, the baseline visual identity of the OS (the "House Style") is entirely encapsulated inside the `sutram` and `yenvui` packages.

* **The Zero-CSS & Zero-Inline-Style Mandate (`CUSTOM_COMPONENT_CSS_BAN` & `SUTRAM_INLINE_STYLE_BAN`)**: `inSetu` components (`insetu/core/**` and `insetu/extensions/**`) must contain *zero* custom `css\`...\`` blocks (inheriting `static styles = [sharedStyles];` only) and *zero* inline `style="..."` overrides on `<sutram-*>` primitives.
* **The Beautiful Baseline Principle**: Every `yenVUI` / `sutram` primitive must render with balanced typography, spacing, borders, and responsive container physics out of the box across Dark, Light, and E-Ink themes without consumer style overrides. If an `inSetu` view needs a layout wrapper or visual adjustment, that capability belongs in the `yenVUI` primitive's baseline styles.
* **Semantic-Only Parameterization**: Properties, attributes, and UI hooks crossing the `sutram` ↔ `inSetu` boundary must express **semantic role, intent, scale, or state**—never raw CSS measurements or colors:
    * **Intent**: `intent="primary|success|warning|danger|highlight|neutral"` (never `intentColor` or raw CSS color strings).
    * **Universal Scale (`none | compact | normal | wide | full`) & `?compact`**: All containers and controls share a single scale (`none | compact | normal | wide | full`, with `normal` as the automatic default) plus a universal `?compact=${true}` boolean across `<sutram-view>`, `<sutram-modal>`, `<sutram-stack>`, `<sutram-surface>`, `<sutram-card>`, `<sutram-btn>`, `<sutram-async-btn>`, and `<sutram-pill>`.
    * **Zero-Config Grids & Form Spacing**: `<sutram-stack direction="grid">` defaults to `normal` (`240px`) columns (add `?compact=${true}` for `160px` grids or `columns="wide"` for `320px` grids) and automatically spans direct `<sutram-textarea>` and `<sutram-target-binding>` children across the full row. Form controls inside `<sutram-stack>`, `<sutram-surface>`, `<sutram-field-card>`, and `<sutram-action-bar>` automatically zero their bottom margins without requiring `?flush=${true}`.
    * **View & Modal Header/Footer Parity**: `<sutram-view>` supports `.titleText`, `.descriptionText`, `slot="header-actions"`, and direct `slot="footer"` buttons that automatically render a top-bordered footer bar with equal-width (`flex: 1`) buttons—matching `<sutram-modal>` 1:1.
    * **Flex & Width Allocation**: `?grow=${true}` (`flex: 1 1 0%`) and `?fullWidth=${true}` (`width: 100%`) on buttons, inputs, selects, and scrub tracks; `width="auto|bubble|full"` and `align-self="start|center|end|stretch"` on `<sutram-surface>` and `<sutram-stack>`.
    * **Typography & Surface Modifiers**: `<sutram-label intent="..." ?monospace=${true} ?truncate=${true} ?multiline=${true} ?strikethrough=${true}>` and `<sutram-surface ?interactive=${true} min-height="compact|normal|wide">`.
    * **Column-Band Responsiveness (`docs/models/column_bands.md`, `RAW_BAND_WIDTH_BAN`)**: Responsive layout steps adapt exclusively to the enclosing column band (`narrow` below 720 px, with `compact` below 384 px; `medium` 720 to 1080 px; `wide` 1080 px and up) using Sutram's `BAND_QUERY`, `columnBandOf`, and `observeColumnBand` helpers rather than raw pixel breakpoints.

## 1. Spatial Layout & The "Single Scroll" Rule
The interface must feel like a native application, not a nested web document.
* **No Nested Scrollbars**: There should only ever be ONE scrollable area on the screen at a time. Scrollable areas inside of scrollable areas are strictly forbidden.
* **Edge-to-Edge Canvases**: Primary workspaces (like the File Editor, Board, or Terminal) must consume the exact usable screen area. Use `100dvh` (accounting for mobile safe areas) and a `flex: 1` growing container to stretch the canvas.
* **Block Element Normalization**: Extension views must rely on the uniform padding provided by their parent containers (e.g., `<sutram-scroll-view>`). Individual layout primitives must not hardcode their own horizontal margins or padding to compensate for container constraints, as this fractures the grid and causes double-indentation.
## 2. The Fullscreen View Paradigm & Factory Construction
Avoid the "box within a box" feeling.
* **Centralized Modal Construction (`<insetu-modal>`)**: Eradicate hardcoded HTML `<div class="fullscreen-modal">` blocks and legacy `UIFactory.createModal` calls. All interface expansions must route through the `<insetu-modal>` Web Component.
This guarantees standardized padding, border-radiuses, backdrop z-indexing, and isolated shadow DOM styling across all extensions.
* **The Modal Scrolling Guardrail**: The `<yenvui-modal>` and `<sutram-modal>` primitives natively manage their own internal `overflow-y: auto` momentum scrolling. **Never** apply `overflow-y: auto`, `flex: 1`, or `min-height: 0` to elements projected into `slot="body"`. Doing so creates an inset "box within a box" double-scrollbar. If you project a wrapper into the body slot, use `display: contents;` or simple flex layouts without scroll constraints.
* **Flattening the "Box-in-Box" Anti-Pattern**: Avoid wrapping sections in unnecessary background-colored blocks (`background: var(--input-bg); border: 1px solid var(--border)`) inside of modals or views. Let the content flow edge-to-edge. Use bold typography and logical spacing (`gap: 15px`, `margin-bottom: 10px`) to establish visual hierarchy instead of enclosing everything in nested borders.
* **The Three-Tier Viewport Interaction Matrix**: All user interface surfaces across the Workbench and extensions are partitioned into three distinct tiers based on duration and cognitive interaction requirements:
    1. **Workspace Document Buffers (`LayoutStore.columns` / `<insetu-editor-projection>`)**: Pinned or windowed document editors, markdown notes (`notes:editor`), and Yomama patch chunks (`bridge:edit-cell`). These represent persistent working buffers that participate in spatial multi-column layouts, track dirty states, and support drag-and-drop column pinning.
    2. **Spatial Report Projections (`<sutram-report-projection>`)**: High-information-density readouts (Git diffs, incoming commit logs, dry-run release reports, and AST syntax errors) opened via `LayoutStore.openWindow({ component: 'sutram-report-projection', props: { ... } })`. These allow the user to inspect extensive scrollable text in one column while referencing or editing code in an adjacent column, without obstructing the screen with an overlay.
    3. **Contextual Dialogs & Flyouts (`<sutram-modal>`, `<sutram-dropdown>`)**: Quick, transient setup tasks (switching a Git branch, entering a remote repository URL, creating a note, or picking a folder). These must be rendered as conditional dialogs (`${this.modalOpen ? html`<sutram-modal ...>` : ''}`) or non-modal popovers. They must NEVER steal a spatial column in `LayoutStore`, and their conditional rendering guarantees that unmounted dialogs cannot generate click-blocking backdrops.
* **Parallel Views for Work**: When a user opens a file or engages in a long-form workflow, it must act as a parallel fullscreen view.
Use `ui-fixed-to-top` equivalent headers/toolbars, a `flex-1` wrapper for the main content (which manages its own overflow), and `ui-fixed-to-bottom` equivalent containers for primary actions.
## 3. Toolbars & Responsive Action Arrays
Horizontal space is premium, especially on split-screen setups or tablets.
* **The Menu Bar Paradigm**: Avoid injecting multiple top-level buttons that rely on `flex-wrap: wrap` and `ResizeObserver` overflow hacks. Instead, group extension actions into centralized dropdown menus (e.g., `zone:modal-ext-menu`). This scales infinitely without consuming vertical real estate.
* **Grid Arrays for Cards**: For item-level actions (e.g., Task Cards), use a stable CSS Grid layout (`grid-template-columns: repeat(X, 1fr)`) to ensure uniform button widths and consistent vertical alignment.
* **Text Truncation**: Deep file paths or long titles must truncate intelligently. Use `direction: rtl; text-align: left;` alongside `text-overflow: ellipsis;` to ensure the actual filename remains visible while hiding the deep ancestor directories.

## 4. Theme Variables & Contrast
inSetu supports Dark, Light, and E-Ink modes natively. 
* **No Hardcoded Hex Colors**: Do not hardcode colors like `#fff` or `#000` for backgrounds or text. 
* **Use System Tokens**: Always bind structural elements to the CSS variables: `--bg`, `--pane-bg`, `--input-bg`, `--text`, `--border`, `--btn`, and `--console-bg`.
* **Semantic Action Colors**: It is acceptable to use solid semantic colors for action buttons (e.g., `#ef4444` for Delete, `#10b981` for Save/Accept, `#0284c7` for Download) provided they contrast appropriately with white text.
## 5. State-Driven DOM (UDF)
As mandated by Engineering Standard 01, the UI is a pure presentation layer.
* **Zero DOM Reading**: Modules (`kanban.js`, `bridge.js`) are strictly forbidden from reading state out of the DOM (e.g., querying `document.getElementById('...').value` or checking if an element `.classList.contains('active')` to determine business logic).
* **Zustand Supremacy**: Read and write all state exclusively through the centralized state managers (like `AppStore` or `KanbanStore`) which utilize Zustand.

## 6. The DOM Generation Matrix: HTML vs. JavaScript
To prevent DOM bloat and spaghetti code, the creation of UI elements must strictly adhere to the following boundary rules:
* **Rule 1: The OS App Shell (`<insetu-app-shell>`):** The top navigation, sub-tab bars, status bar, and global extension slots are declaratively assembled by the `<insetu-app-shell>` Web Component. `index.html` remains strictly lightweight and presentation-agnostic.
* **Rule 2: Extension Canvases (JS Template Strings):** Extensions (e.g., Research, Tracker) must inject their primary fullscreen layouts into the OS Skeleton using static `innerHTML` template strings during their registration phase (`ExtensionRegistry.registerTab`). This keeps `index.html` strictly agnostic to domain-specific tools.
* **Rule 3: Transient & Data-Driven Elements (Declarative Templates & UI Factory):** Anything that appears temporarily, layers over the screen, or iterates based on dynamic data (Modals, Dropdowns, Toast notifications, File/Task Cards) MUST be rendered declaratively within LitElement `html` templates or built via the stateless `UIFactory`.
Hardcoding hidden `<div style="display: none">` modals or menus in `index.html` is an architectural violation, as is using imperative `document.createElement()` calls within graduated LitElement extensions.
* **The Standard Toolbar Primitive (`<yenvui-toolbar>`):** To eliminate sticky header, search bar, and filter dropdown layout duplication across views, horizontal search and filter headers must consume the `<yenvui-toolbar>` primitive, which standardizes padding, border lines, and search event emissions (`search-changed`).
* **Slotted Modal Action Uniformity (`slot="footer"`):** To prevent structural layout padding drift, view panels must pass footer action controls directly into the `<button slot="footer">` configuration track rather than enclosing rows within custom layout `div` blocks. The modal shadow DOM isolates button grid alignment, uniform text transformations, and lateral dividing borders automatically.

## 7. Non-Destructive Loading States
Data fetching, background compilation, and soft refreshes must be entirely non-destructive to the current view. 
* **No DOM Eviction**: Completely replacing a list of cards or a workspace view with a loading spinner causes jarring Layout Shifts and destroys the user's spatial memory.
* **Graceful Degradation**: When a component is busy processing or syncing, it must maintain its existing structural DOM. Indicate processing states by projecting an inline banner (e.g., `<sutram-spinner>`) at the top of the view, dimming the stale content via `opacity: 0.6`, and temporarily disabling interactions using `pointer-events: none`.