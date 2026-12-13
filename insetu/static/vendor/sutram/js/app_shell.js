import{html as L,css as nt}from"lit";import{SutramElement as st,ExtensionRegistry as U,LayoutStore as N,StoreRegistry as at,columnCountFor as rt}from"./sutram_sdk.js";import{computeFitActionCount as lt}from"./primitives.js";import{sharedStyles as ct}from"./shared_styles.js";import{debounce as J}from"./utils.js";import{SutramProjectionCompiler as dt,SutramProjectionPool as ut,migrateLayoutPins as ht,pinMatchesSlot as I}from"./projection_engine.js";import{COLUMN_ORDER as M,visibleColumns as Q,normalizeLayoutRatios as pt,trackWindow as tt,ProjectionVisibilityTracker as ft}from"./projection_visibility.js";export{I as pinMatchesSlot};import"./drag-coordinator.js";import{physics as mt}from"sutram-chassis";const{YenvuiGestureController:et,YenvuiViewportGuard:gt,getDeepElementFromPoint:$t}=mt,W=(H,e,a)=>{const o=pt(a),t=H===1?o.map(()=>1):o,r=Math.max(0,Math.min(e,t.length-H)),u=t.slice(r,r+H).reduce((m,g)=>m+g,0)||1;return{getColWidth:m=>`${t[m]/u*100}%`,getColLeft:m=>`${t.slice(0,m).reduce((c,v)=>c+v,0)/u*100}%`,getTrackOffset:()=>`-${t.slice(0,r).reduce((g,c)=>g+c,0)/u*100}%`,getWinBounds:(m,g)=>{const c=Math.min(g,t.length-m),v=t.slice(0,m).reduce((l,n)=>l+n,0),d=t.slice(m,m+c).reduce((l,n)=>l+n,0);return{left:`${v/u*100}%`,width:`${d/u*100}%`}}}};export class SutramAppShell extends st{static properties={variant:{type:String,reflect:!0},_layoutConfig:{type:Array},_spatialState:{type:Object}};static styles=[ct,nt`
        :host {
            display: flex;
            flex-direction: column;
            height: calc(100dvh - 30px); /* Account for global status bar */
            width: 100%;
            overflow: hidden;
            background: var(--bg);
            overscroll-behavior: none;
            container: yv-band / inline-size; /* outside any column, the shell's width is the band */
        }
        .shell-container {
            flex: 1;
            display: flex;
            flex-direction: column;
            min-height: 0;
            position: relative;
        }
        .nested-tab-container {
            flex: 1;
            display: flex;
            flex-direction: column;
            min-height: 0;
            overflow: hidden;
            background: var(--bg);
        }
        /* Top 4px Viewport Position Bar */
        .position-bar {
            display: flex;
            width: 100%;
            height: 4px;
            flex-shrink: 0;
            background: var(--border-dim, rgba(255, 255, 255, 0.06));
            z-index: 120;
            cursor: pointer;
            touch-action: none;
            user-select: none;
            overflow: hidden;
        }
        .position-bar-segment {
            height: 100%;
            background: transparent;
            border-right: 1px solid var(--border);
            box-sizing: border-box;
            transition: background 0.2s ease, opacity 0.2s ease;
        }
        .position-bar-segment:last-child {
            border-right: none;
        }
        .position-bar-segment.on-screen {
            background: var(--seg-intent, var(--intent-primary));
        }
        :host-context([data-theme="e-ink"]) .position-bar {
            background: var(--bg, #ffffff);
            border-bottom: 1px solid var(--border, #000000);
        }
        :host-context([data-theme="e-ink"]) .position-bar-segment.on-screen {
            background: var(--text, #000000);
        }
        /* Viewport Layout */
        .spatial-viewport {
            overflow: hidden;
            width: 100%;
            height: 100%;
            display: flex;
            flex-direction: column;
            position: relative;
        }
        .spatial-track {
            position: relative;
            flex: 1;
            min-height: 0;
            transition: transform 0.32s cubic-bezier(0.2, 0.9, 0.2, 1);
            width: 100%;
        }
        /* Responsive Viewport States */
        .spatial-col {
            position: absolute;
            top: 0;
            bottom: 0;
            height: 100% !important;
            display: flex !important;
            flex-direction: column !important;
            overflow: hidden !important;
            container: yv-band / inline-size; /* the column band container: no border, so its width is its share */
            overscroll-behavior-x: none;
            width: var(--col-width, 33.333%) !important;
            left: var(--col-left, 0%) !important;
            transition: width 0.32s cubic-bezier(0.2, 0.9, 0.2, 1), left 0.32s cubic-bezier(0.2, 0.9, 0.2, 1);
        }

        .spatial-col::after {
            content: '';
            position: absolute;
            top: 0;
            right: 0;
            bottom: 0;
            width: 1px;
            background: var(--border);
            pointer-events: none;
            z-index: 20;
        }
        :host([data-viewport="mobile"]) .spatial-col::after, [data-viewport="mobile"] .spatial-col::after,
        .spatial-col:last-child::after {
            display: none;
        }
        .spatial-col.is-focused {
            z-index: 10;
        }
        .spatial-col.is-focused .col-header {
            background: color-mix(in srgb, var(--active-sub-intent, var(--intent-primary)) var(--header-bg-mix, 20%), var(--bg-deep));
        }
        .col-header {
            display: flex;
            align-items: stretch !important;
            height: var(--yv-header-height, 44px);
            min-height: 44px;
            background: var(--bg-deep);
            border-bottom: 1px solid var(--border);
            padding: 0;
            flex-shrink: 0;
            position: relative;
            z-index: 100;
            overflow: visible !important;
            touch-action: none;
            user-select: none;
            box-sizing: border-box;
        }
        .col-tabs-area {
            flex: 1 1 0%;
            min-width: 0;
            height: 100%;
            display: flex;
            align-items: stretch;
            overflow: hidden;
        }
        .tab-menu-dropdown {
            display: inline-flex;
            align-items: stretch;
            height: 100%;
            flex: 0 0 auto;
        }
        .tab-menu-trigger {
            touch-action: none;
            user-select: none;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            height: 100%;
            min-height: 44px;
            width: 44px;
            padding: 0;
            margin: 0;
            border: none;
            border-radius: 0;
            background: transparent;
            color: var(--text-muted);
            cursor: pointer;
        }
        .tab-menu-trigger:hover {
            color: var(--text);
            background: var(--bg-hover);
        }
        .inline-tab-btn {
            touch-action: none;
            user-select: none;
            display: inline-flex;
            align-items: center;
            gap: 6px;
            height: 100%;
            min-height: 44px;
            min-width: 44px;
            padding: 0 10px;
            margin: 0;
            border: none;
            border-bottom: 2px solid transparent;
            border-radius: 0;
            background: transparent;
            color: var(--text-muted);
            font-size: 0.85rem;
            font-weight: 500;
            white-space: nowrap;
            cursor: pointer;
            flex-shrink: 0;
            box-sizing: border-box;
            transition: color 0.15s ease, background 0.15s ease;
        }
        .inline-tab-btn:hover {
            color: var(--text);
            background: var(--bg-hover);
        }
        /* The active tab keeps its place and its weight (bold would widen it and re-fit the row); only the highlight marks it, never a tint on its text or icon. */
        .inline-tab-btn.active {
            color: var(--text);
            border-bottom-color: var(--active-sub-intent, var(--intent-primary));
            background: color-mix(in srgb, var(--active-sub-intent, var(--intent-primary)) 18%, transparent);
            flex-shrink: 1;
            min-width: 44px;
            overflow: hidden;
        }
        .inline-tab-btn.active:hover {
            background: color-mix(in srgb, var(--active-sub-intent, var(--intent-primary)) 28%, var(--bg-hover));
        }
        :host-context([data-theme="e-ink"]) .inline-tab-btn.active {
            background: transparent;
        }
        .inline-tab-label {
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
            min-width: 0;
        }
        .inline-tab-btn sutram-icon {
            flex-shrink: 0;
        }
        .col-globals-rail {
            display: flex;
            align-items: stretch;
            height: 100%;
            flex-shrink: 0;
            margin-left: auto;
        }
        /* A <slot> has no child nodes of its own, so :empty would hide what is assigned to it.
           Left at its default display: contents, it takes no space when nothing is pinned. */
        .projection-mount-slot > * {
            flex: 1;
            min-height: 0;
            min-width: 0;
            height: 100%;
            width: 100%;
            overflow: hidden;
            display: flex;
            flex-direction: column;
            box-sizing: border-box;
        }
    `];constructor(){super(),this._layoutConfig=[],this._projectionPool=new ut,this._visibility=new ft,this.variant="standard",this._spatialState={capacity:3,focusedColumn:"center",mobileViewportIndex:1,layoutRatios:null,columns:{left:{pinned:[]},center:{pinned:[]},right:{pinned:[]}}},this._colTabsWidths={left:0,center:0,right:0},this._inlineTabClampCounts={left:null,center:null,right:null},this._lastRenderedInlineCounts={left:0,center:0,right:0},this._lastInlineClampKeys={left:"",center:"",right:""}}_safeEvict(e,a){const o=window.ExtensionRegistry||U;o?.executeUIHook&&o.executeUIHook("sutram:is-projection-dirty",e)&&!confirm(`You have unsaved changes in ${e.split("/").pop()}.

Click OK to discard changes and close, or Cancel to abort.`)||a()}_activateDrag(){this._dotDragController&&this._dotDragController.abort(),this._dragController&&this._dragController._dragTimer&&(clearTimeout(this._dragController._dragTimer),this._dragController._dragTimer=null),this._dragState&&this._dragController&&(this._dragController.currentX!==void 0&&!isNaN(this._dragController.currentX)&&(this._dragState.currentX=this._dragController.currentX),this._dragController.currentY!==void 0&&!isNaN(this._dragController.currentY)&&(this._dragState.currentY=this._dragController.currentY)),this._dragState.active=!0,this.shadowRoot&&this.shadowRoot.querySelectorAll(".tab-menu-dropdown").forEach(e=>{e.open&&(e.open=!1)}),this.requestUpdate(),navigator.vibrate&&navigator.vibrate(50)}_handlePointerDown(e,a,o,t="subtab"){let r=null;const u=this.shadowRoot.querySelector(".spatial-track"),m=u?u.getBoundingClientRect():{top:4,height:window.innerHeight-34};if(o==="window"){const d=e.composedPath().find(l=>l.tagName&&l.tagName.toLowerCase()==="sutram-window");if(d&&d.parentElement){const l=d.parentElement.getBoundingClientRect();r={left:l.left,top:l.top,width:l.width,height:l.height}}}else if(o){const v=this.shadowRoot.querySelector(`.spatial-col[data-col-id="${o}"]`);if(v){const d=v.getBoundingClientRect();r={left:d.left,top:d.top,width:d.width,height:d.height}}}r||(r={left:0,top:m.top,width:window.innerWidth,height:m.height});const g=e.clientX!==void 0?e.clientX:e.touches&&e.touches[0]?e.touches[0].clientX:0,c=e.clientY!==void 0?e.clientY:e.touches&&e.touches[0]?e.touches[0].clientY:0;this._dragState={active:!1,entity:a,sourceCol:o,currentZone:null,startX:g,startY:c,currentX:g,currentY:c,originType:t,sourceRect:r},this._dragController||(this._dragController=new et(this,{longPressDelay:500,onLongPress:(v,d)=>{this._dragState&&(v!==void 0&&!isNaN(v)&&(this._dragState.currentX=v),d!==void 0&&!isNaN(d)&&(this._dragState.currentY=d)),this._activateDrag()},onPanMove:(v,d)=>{if(!this._dragState.active){const p=Math.abs(v-this._dragState.startX),f=Math.abs(d-this._dragState.startY);(p>8||f>8)&&this._activateDrag();return}this._dragState.currentX=v,this._dragState.currentY=d;let l=!1;const n=this.shadowRoot.querySelector("sutram-drag-coordinator");if(n){const p=typeof n.getHoveredZone=="function"?n.getHoveredZone(v,d):null;this._dragState.currentZone!==p&&(this._dragState.currentZone=p,l=!0),l?n.dragState={...this._dragState}:typeof n.updatePointer=="function"&&n.updatePointer(v,d)}},onPanEnd:(v,d)=>{if(this._dragState.active){const l=this._dragState.currentZone,n=this._dragState.entity,p=this._dragState.sourceCol;if(l&&window.Sutram?.stores?.Layout){const f=window.Sutram.stores.Layout.getState();if(l==="close")this._safeEvict(n.id,()=>{p==="window"?f.closeWindow(n.id):p&&f.unpinFromColumn(p,n.id),f.evictProjection(n.id);const b=window.Sutram.stores.Layout.getState(),C=b.focusedColumn||p||"center",$=b.columns[C]?.active||"";this._updateUrlHash(C,$)});else if(l==="popout"){const b=p&&p!=="window"?p:f.focusedColumn||"center";f.popoutProjection(n.id,{originCol:b})}else if(l==="window"||l==="mode-window"){const b=p&&p!=="window"?p:n.anchorCol||f.focusedColumn||"center";p&&p!=="window"&&f.unpinFromColumn(p,n.id),f.openWindow(n,b,1)}else if(l==="mode-tab"&&!n?.windowOnly){const b=p&&p!=="window"?p:n.anchorCol||f.focusedColumn||"center";p==="window"&&f.closeWindow(n.id),f.columns[b]?.pinned?.some(C=>C.id===n.id)||f.pinToColumn(b,n),f.setActiveProjection(b,n.id),f.setFocusedColumn(b)}else if(l.startsWith("span-")){const b=l.split("-"),C=parseInt(b[1],10),$=b[2];p==="window"?f.updateWindowConstraints(n.id,$,C):(p&&f.unpinFromColumn(p,n.id),f.openWindow(n,$,C))}else if(l.startsWith("reorder-")){if(p){const b=parseInt(l.replace("reorder-",""),10),C=[...f.columns[p].pinned],$=C.findIndex(R=>R.id===n.id);if($!==-1&&$!==b){const[R]=C.splice($,1);C.splice(b,0,R),window.Sutram.stores.Layout.setState(i=>({columns:{...i.columns,[p]:{...i.columns[p],pinned:C}}}))}}}else if(M.includes(l)&&l!==p&&!n?.windowOnly){const b=l;p==="window"?f.closeWindow(n.id):p&&f.unpinFromColumn(p,n.id),f.pinToColumn(b,n),f.setActiveProjection(b,n.id),f.setFocusedColumn(b)}}}this._dragState={active:!1,entity:null,sourceCol:null,currentZone:null,startX:0,startY:0,currentX:0,currentY:0,originType:null},this.requestUpdate()}})),this._dragController.start(e,{lockAxis:t==="subtab"?"vertical":"both"})}disconnectedCallback(){super.disconnectedCallback(),this._handleResize&&window.removeEventListener("resize",this._handleResize),this._tabsAreaObserver&&(this._tabsAreaObserver.disconnect(),this._tabsAreaObserver=null),[this._dragController,this._dotDragController].forEach(e=>{e&&typeof e.abort=="function"&&e.abort()}),this._visibility.reset()}get visibleProjections(){return this._visibility.visible}updated(e){super.updated(e),this._visibility.commitStaged(this._projectionPool.lastPassCreated);const a=this.shadowRoot.querySelector(".spatial-track");if(a){const{capacity:o,viewport:t,layoutRatios:r}=tt(this._spatialState),u=W(o,t,r);this._isPanningTrack||(a.style.transform=`translateX(${u.getTrackOffset()})`)}typeof ResizeObserver<"u"&&(this._tabsAreaObserver||(this._tabsAreaObserver=new ResizeObserver(o=>{let t=!1;const r={...this._colTabsWidths},u={...this._inlineTabClampCounts};o.forEach(m=>{const g=m.target?.dataset?.colTabs,c=m.contentRect?m.contentRect.width:m.target.clientWidth;g&&c>0&&Math.abs((r[g]||0)-c)>2&&(r[g]=c,u[g]=null,t=!0)}),t&&(this._colTabsWidths=r,this._inlineTabClampCounts=u,this.requestUpdate())})),this.shadowRoot.querySelectorAll(".col-tabs-area").forEach(o=>{this._tabsAreaObserver.observe(o);const t=o.dataset?.colTabs;t&&o.clientWidth>0&&!this._colTabsWidths[t]&&(this._colTabsWidths={...this._colTabsWidths,[t]:o.clientWidth})})),this._checkInlineTabsOverflow()}_checkInlineTabsOverflow(){if(!this.shadowRoot)return;let e=!1;const a={...this._inlineTabClampCounts};this.shadowRoot.querySelectorAll(".col-tabs-area").forEach(o=>{const t=o.dataset?.colTabs;if(!t||o.clientWidth<=0)return;const r=this._lastRenderedInlineCounts?.[t]||0;r>0&&o.scrollWidth>o.clientWidth+1&&(a[t]=r-1,e=!0)}),e&&(this._inlineTabClampCounts=a,this.requestUpdate())}_queueMoveTabToFront(e,a){const o=`${e}:${a}`;this._pendingFrontMove!==o&&(this._pendingFrontMove=o,queueMicrotask(()=>{this._pendingFrontMove=null;const t=window.Sutram?.stores?.Layout?.getState(),r=t?.columns?.[e]?.pinned?.find(u=>I(u,a));r&&t.movePinToFront?.(e,r.id)}))}_isProjectionDirty(e){const a=window.ExtensionRegistry||U;return!!(e&&a?.executeUIHook&&a.executeUIHook("sutram:is-projection-dirty",e))}_formatTabLabel(e){return e?`${e.label}${this._isProjectionDirty(e.id)?"*":""}`:""}connectedCallback(){try{if(super.connectedCallback(),this.setAttribute("data-spatial-boundary",""),gt.install(),N){this.subscribe(N,a=>{const o=a||{};this._spatialState={capacity:o.capacity||3,focusedColumn:o.focusedColumn||"center",mobileViewportIndex:o.mobileViewportIndex??1,layoutRatios:o.layoutRatios||null,columns:o.columns||{left:{pinned:[]},center:{pinned:[]},right:{pinned:[]}},windows:o.windows||[]},this.requestUpdate()}),this.registerGlobalListener("sutram-evict-projection",window,()=>{this.requestUpdate()}),this.registerGlobalListener("sutram-extension-unloaded",window,a=>{const o=a.detail?.extName;o&&this._projectionPool.evictExtension(o),this.requestUpdate()}),this.registerGlobalListener("sutram-rekey-projection",window,a=>{const{oldId:o,newId:t}=a.detail||{};if(!o||!t)return;if(this._projectionPool.rekey(o,t),decodeURIComponent(window.location.hash||"").includes(o)){const u=N.getState(),m=u.focusedColumn||"center";if(this.variant==="popout"){const g=window.location.hash.replace(encodeURIComponent(o),encodeURIComponent(t)).replace(o,t);g!==window.location.hash&&window.history.replaceState(null,"",g)}else u.columns?.[m]?.active===t&&this._updateUrlHash(m,t)}this.requestUpdate()});const e=()=>{const a=window.innerWidth,o=rt(a),t=N.getState();if(t){const r=t.capacity||3,u=t.userCapacity||3,m=Math.min(u,o),g={left:0,center:1,right:2};if(r!==m&&typeof t.setCapacity=="function"&&t.setCapacity(m),(o===1||t.capacity===1)&&t.focusedColumn){const d=g[t.focusedColumn]??1;t.mobileViewportIndex!==d&&t.setMobileViewport(d)}else if(o===2&&t.focusedColumn&&r!==o){const d=g[t.focusedColumn]??1,l=Math.max(0,(t.layoutRatios||[1,1,1]).length-o),n=d===0?0:d===2?l:Math.min(t.mobileViewportIndex??0,l);t.setMobileViewport(n)}const c=Math.min(t.capacity||o,o);(t.windows||[]).forEach(d=>{let l=Math.min(d.span||1,c),n=d.anchorCol||"center";c===1?(l=1,n=t.focusedColumn||"center"):c===2&&n==="right"&&(n=l===2?"left":"center"),(l!==d.span||n!==d.anchorCol)&&t.updateWindowConstraints(d.id,n,l)})}};this._handleResize=J(e,100),window.addEventListener("resize",this._handleResize),this.registerGlobalListener("sutram:scope-transition-end",window,()=>{e()}),e()}this._debouncedCompile=J(()=>this._compileLayout(),50),this.registerGlobalListener("sutram-layout-recompile",window,this._debouncedCompile),this.registerGlobalListener("sutram:scope-transition-start",window,()=>{this._debouncedCompile&&typeof this._debouncedCompile.cancel=="function"&&this._debouncedCompile.cancel()}),this._compileLayout()}catch(e){console.error("[Telemetry] AppShell connectedCallback error:",e)}}_compileLayout(){try{this._layoutConfig=dt.getCompiledLayout();const e=window.Sutram?.stores?.Layout,a=window.ExtensionRegistry||U,o=window.Sutram?.storeRegistry||at,t=!!(o&&typeof o.isTransitioning=="function"&&o.isTransitioning()||a?.executeUIHook&&(a.executeUIHook("sutram:is-swapping-scope")||a.executeUIHook("sutram:is-swapping-workspace")));if(e&&!a.isBooting&&!t){const r=e.getState(),u=n=>typeof a._filterPredicate=="function"?a._filterPredicate(n):!0,m=this._layoutConfig.filter(n=>n.slot==="slots:sub-navigation"),{changed:g,migrationMap:c,columns:v,windows:d,focusHistory:l}=ht(r,m,u);g&&(e.setState({columns:v,windows:d,focusHistory:l}),Object.keys(c).length>0&&window.dispatchEvent(new CustomEvent("sutram-projections-migrated",{detail:{migrationMap:c},bubbles:!0,composed:!0})))}this.requestUpdate()}catch(e){console.error("[Telemetry] AppShell _compileLayout error:",e)}}_buildColumnTabDropdownItems(e,a,o,t,r){const u=[];a.length>0&&(u.push({sectionHeading:"Open in this column",sectionSlug:"",pinnedTop:!0,dividerAfter:!1}),a.forEach(c=>{const v=!!(o&&I(c,o.id)),d=c.actualSourceCol||e.id;u.push({id:`open:${c.id}`,label:this._formatTabLabel(c),icon:c.icon||"component",intent:c.intent||"primary",checkable:!0,checked:v,section:"Open in this column",onPointerDown:l=>{this._handlePointerDown(l,c,d,"dropdown")},onClick:()=>{this._handleSubTabClick(c.id)},trailingButton:{icon:"x",title:`Close ${c.label}`,closeMenu:!1,onClick:()=>{this._safeEvict(c.id,()=>{const l=window.Sutram?.stores?.Layout?.getState();if(!l)return;l.unpinFromColumn(d,c.id),l.evictProjection(c.id);const n=window.Sutram.stores.Layout.getState(),p=n.focusedColumn||d||"center",f=n.columns[p]?.active||"";this._updateUrlHash(p,f),this.requestUpdate()})}}})}));const m={left:"chevron-left",center:"dot",right:"chevron-right"},g={left:"Open in Left column",center:"Open in Center column",right:"Open in Right column"};return t.forEach(c=>{const v=r.filter(n=>(n.targetParent||"").toLowerCase()===(c.id||"").toLowerCase());if(v.length===0)return;const d=`Add a tab \xB7 ${c.label}`,l=c.intent||v[0]?.intent||"";u.push({sectionHeading:d,sectionSlug:c.label,sectionIcon:c.icon||"folder",sectionIntent:l}),v.forEach(n=>{let p=null;if(this._spatialState&&this._spatialState.columns){for(const f of M)if(this._spatialState.columns[f]?.pinned?.some(b=>I(b,n))){p=f;break}}u.push({id:`add:${n.id}`,label:n.label,icon:n.icon||"puzzle",intent:n.intent||c.intent||"primary",badgeIcon:p&&m[p]||"",badgeTitle:p?g[p]||p:"",section:d,onPointerDown:f=>{const b=window.Sutram?.stores?.Layout?.getState();let C=null;if(b&&b.columns){for(const $ of M)if(b.columns[$]?.pinned?.some(R=>I(R,n))){C=$;break}}this._handlePointerDown(f,n,C,"dropdown")},onClick:()=>{const f=window.Sutram?.stores?.Layout?.getState();let b=null,C=null;if(f&&f.columns){for(const R of M)if(C=f.columns[R]?.pinned?.find(i=>I(i,n)),C){b=R;break}}const $=e.id||n.preferredColumn||"center";if(b&&(b===$||this._isColumnOnScreen(b))){this._handleSubTabClick(C?C.id:n.id);return}if(b&&f&&f.unpinFromColumn(b,C?C.id:n.id),f){f.pinToColumn($,n),f.setActiveProjection($,n.id),f.setFocusedColumn($);const R={left:0,center:1,right:2};this._spatialState?.capacity===1&&this._setViewportIndex(R[$])}this.requestUpdate(),this._updateUrlHash($,n.id)}})})}),u}_updateUrlHash(e,a){const o=window.ExtensionRegistry||U,t=o?.executeUIHook?o.executeUIHook("sutram:resolve-route-hash",{colId:e,subId:a}):null,r=window.location.hash.replace(/^#\/?/,"").split("/")[0]||"default",u=t||`#/${r}/${e}/${encodeURIComponent(a)}`;window.location.hash!==u&&window.history.replaceState(null,"",u)}_isColumnOnScreen(e){return Q(this._spatialState).includes(e)}_handleSubTabClick(e){let a=null,o=!1,t=e;if(window.Sutram?.stores?.Layout){const r=window.Sutram.stores.Layout.getState();for(const u of M){const m=r.columns[u]?.pinned.find(g=>I(g,e));if(m){a=u,t=m.id;break}}if(a){o=(!r.focusedColumn||r.focusedColumn===a)&&r.columns[a].active===t,r.setActiveProjection(a,t),r.setFocusedColumn(a);const m={left:0,center:1,right:2};this._spatialState?.capacity===1&&this._setViewportIndex(m[a])}}o&&this.refreshProjection(t),this.requestUpdate(),a&&this._updateUrlHash(a,t)}refreshProjection(e,a=null,o=!0){if(!e)return;const t=this.shadowRoot?.querySelector(`[data-sub-id="${e}"]`);if(t&&typeof t.onForceRefresh=="function")return t.onForceRefresh();o&&window.dispatchEvent(new CustomEvent("sutram:force-refresh",{detail:{parentId:a,subId:e},bubbles:!0,composed:!0}))}_isHeaderBarSurfaceEvent(e){if(!e||!e.currentTarget)return!1;const a=typeof e.composedPath=="function"?e.composedPath():[];for(const r of a){if(r===e.currentTarget)break;if(!r)continue;if(r.hasAttribute&&r.hasAttribute("popover")||r.classList&&(r.classList.contains("dropdown-menu")||r.classList.contains("tray-panel")||r.classList.contains("tray-overlay")||r.classList.contains("panel")))return!1;const u=r.tagName?r.tagName.toLowerCase():"";if(u==="sutram-modal"||u==="yenvui-modal")return!1}const o=e.currentTarget.getBoundingClientRect?.(),t=e.clientY??(e.touches&&e.touches[0]?e.touches[0].clientY:null);return!(o&&o.height>0&&t!==null&&(t<o.top-6||t>o.bottom+6))}_handleDotDragStart(e){this._dotDragController||(this._dotDragController=new et(this,{lockAxis:"horizontal",onPanStart:()=>{this._isPanningTrack=!1},onPanMove:(a,o,t)=>{if(t!=="horizontal")return;const r=this.shadowRoot?.querySelector(".spatial-track");this._isPanningTrack||(this._isPanningTrack=!0,r&&(r.style.transition="none"),this.shadowRoot&&this.shadowRoot.querySelectorAll(".tab-menu-dropdown").forEach(l=>{l.open&&(l.open=!1)}));const u=a-this._dotDragController.startX,m=this._spatialState?.mobileViewportIndex??1,g=this._spatialState?.capacity||3,c=this._spatialState?.layoutRatios||[1,1,1],v=W(g,m,c),d=parseFloat(v.getTrackOffset());if(r){let l=u;const n=Math.max(0,c.length-g),p=W(g,n,c).getTrackOffset(),f=parseFloat(p);(d<=f&&u<0||d>=0&&u>0)&&(l=u*.2),r.style.transform=`translateX(calc(${d}% + ${l}px))`}},onPanEnd:(a,o,t)=>{if(!this._isPanningTrack)return;const r=this.shadowRoot?.querySelector(".spatial-track");if(r&&(r.style.transition=""),this._isPanningTrack=!1,t==="horizontal"){const u=a-this._dotDragController.startX,m=Math.min(110,Math.max(48,(window.innerWidth||360)*.18)),g=this._spatialState?.mobileViewportIndex??1,c=this._spatialState?.capacity||3,v=this._spatialState?.layoutRatios||[1,1,1],d=Math.max(0,v.length-c);let l=g;if(u>m?l=Math.max(0,g-1):u<-m&&(l=Math.min(d,g+1)),l!==g)this._setViewportIndex(l);else{const n=W(c,l,v);r&&(r.style.transform=`translateX(${n.getTrackOffset()})`),this.requestUpdate()}}else this.requestUpdate()}})),this._dotDragController.start(e,{lockAxis:"horizontal"})}_setViewportIndex(e){if(window.Sutram?.stores?.Layout){const a=window.Sutram.stores.Layout.getState();a.setMobileViewport(e);const t=M[e];if(t){a.setFocusedColumn(t);const r=a.columns?.[t]?.active||a.columns?.[t]?.pinned?.[0]?.id||"";r&&this._updateUrlHash(t,r)}}}render(){try{this._projectionPool.beginPass();const e=(i,x=null,w=null)=>this._projectionPool.resolve(i,x,w),a=new Map,o=Q(this._spatialState),t=window.ExtensionRegistry||U,r=window.Sutram?.stores?.Environment?.getState()?.isOffline||!1;let u=this._layoutConfig.filter(i=>i.slot==="slots:primary-navigation");const m=this._layoutConfig.filter(i=>i.slot==="slots:global"),g=this._layoutConfig.filter(i=>i.slot==="slots:sub-navigation");r&&typeof t.getExtension=="function"&&(u=u.filter(i=>{const x=i.extName?t.getExtension(i.extName):null;return x&&x.offline_mode&&x.offline_mode!=="none"?!0:g.filter(T=>(T.targetParent||"").toLowerCase()===(i.id||"").toLowerCase()).some(T=>(t.getExtension(T.extName)?.offline_mode||"none")!=="none")}));const{capacity:c,viewport:v,layoutRatios:d}=tt(this._spatialState),l=this._spatialState?.focusedColumn||"center",n=c===1?"mobile":c===2?"tablet":"desktop",p=[{id:"left",label:"Left Flank"},{id:"center",label:"Center Focus"},{id:"right",label:"Right Flank"}],f=W(c,v,d),b=M.indexOf(o[o.length-1]),C=c<d.length;if(this.dataset.viewport=n,this.variant==="popout"){const i=typeof window<"u"?window.location.hash.replace(/^#\/?/,""):"",x=i?i.split("/").map(decodeURIComponent):[];let w="";x.length>=4&&x[2]==="editor"?w=x.slice(3).join("/"):x.length>=3&&(w=x.slice(2).join("/"));const T=this._spatialState?.focusedColumn||"center",h=this._spatialState?.columns?.[T];w=w||h?.active||h?.pinned?.[0]?.id;let P=g.find(O=>O.id===w||!w.includes(":")&&O.rawId===w),_=null;if(P)P.allow_popout?(_=e(P.component,P.id),_&&a.set(P.id,_)):_=L`
                        <div style="display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; height: 100%; padding: 40px; text-align: center; color: var(--text-muted); box-sizing: border-box; font-family: var(--font-mono, monospace);">
                            <sutram-icon name="alert-triangle" size="xl" intent="warning"></sutram-icon>
                            <h3 style="margin: 8px 0 0 0; color: var(--text); font-size: 1.1rem;">Unsupported Pop-Out View</h3>
                            <p style="margin: 0; max-width: 440px; font-size: 0.85rem; line-height: 1.5;">The projection <strong>${P.label||P.id}</strong> is not permitted to run in an ephemeral pop-out window.</p>
                        </div>
                    `;else if(w){const O=typeof t.resolveCustomEditor=="function"?t.resolveCustomEditor(w):null,j=t?.executeUIHook?t.executeUIHook("sutram:resolve-editor-component",w):null,z=O?.component||j||"sutram-editor";_=e(z,w),_&&a.set(w,_)}const A=L`
                <div class="shell-container" style="flex: 1; display: flex; flex-direction: column; height: 100%; width: 100%; min-height: 0; overflow: hidden; background: var(--bg);">
                    <div class="projection-mount-slot" style="flex: 1; display: flex; flex-direction: column; min-height: 0; height: 100%; width: 100%; overflow: hidden;">
                        ${_||L`<div style="padding: 20px; color: var(--text-muted); font-style: italic;">Loading pop-out view...</div>`}
                    </div>
                </div>
                <!-- Global / Transient Overlays -->
                <div style="display: contents;">
                    ${m.map(O=>e(O.component))}
                </div>
            `;return this._projectionPool.commitPass(),this._visibility.stage(a),A}const R=L`
            <div class="shell-container spatial-viewport" data-viewport="${n}">
                ${C?L`
                    <div class="position-bar" @pointerdown=${i=>this._handleDotDragStart(i)}>
                        ${d.map((i,x)=>{const w=o.includes(M[x]),T=Math.max(0,Math.min(x,d.length-c)),h=p[x]?.id||"center",P=this._spatialState?.columns?.[h]?.pinned||[],_=this._spatialState?.columns?.[h]?.active,A=P.find(z=>I(z,_))||P[0],j=(A?g.find(z=>I(A,z)):null)?.intent||A?.intent||"primary";return L`
                                <div
                                    class="position-bar-segment ${w?"on-screen":""}"
                                    style="flex: ${Number(i)||1} 1 0%; --seg-intent: var(--intent-${j});"
                                    title="${p[x]?.label||`Column ${x+1}`}"
                                    @click=${z=>{z.stopPropagation(),!this._isPanningTrack&&(this._setViewportIndex(T),window.Sutram?.stores?.Layout&&window.Sutram.stores.Layout.getState().setFocusedColumn(h))}}>
                                </div>
                            `})}
                    </div>
                `:""}
                <!-- Adaptive Spatial Track -->
                <div class="spatial-track capacity-${c}" style="${this._isPanningTrack?"":`transform: translateX(${f.getTrackOffset()});`}">
                    ${p.map((i,x)=>{let w=[],T=[i.id];T.forEach(s=>{(this._spatialState.columns&&this._spatialState.columns[s]?.pinned||[]).forEach(y=>{const S=g.find(E=>I(y,E));w.push({id:S?.id||y.id,rawId:S?.rawId||y.rawId||y.id,label:S?.label||y.label||y.title||y.id,component:S?.component||y.component,extName:S?.extName||y.extName||null,targetParent:S?.targetParent||y.targetParent||s,preferredColumn:S?.preferredColumn||y.preferredColumn||s,icon:S?.icon||y.icon,intent:S?.intent||y.intent,bulkActionGroup:S?.bulkActionGroup||y.bulkActionGroup||null,bulkEntityTypes:S?.bulkEntityTypes||y.bulkEntityTypes||null,menuStores:S?.menuStores||y.menuStores||null,menuActions:S?.menuActions||y.menuActions||null,headerActionComponent:S?.headerActionComponent||y.headerActionComponent||null,actualSourceCol:s})})}),r&&typeof t.getExtension=="function"&&(w=w.filter(s=>(t.getExtension(s.extName)?.offline_mode||"none")!=="none"));let h=null;const P=this._spatialState.focusedColumn,_=this._spatialState.columns[P]?.active;if(T.includes(P)&&(h=w.find(s=>I(s,_))),!h)for(const s of T){const k=this._spatialState.columns[s]?.active;if(h=w.find(y=>I(y,k)),h)break}h||(h=w[0]);const A=x===b,O=h?.intent||"primary",j=h?this._formatTabLabel(h):"Open tab",z=this._buildColumnTabDropdownItems(i,w,h,u,g),V=this._colTabsWidths?.[i.id]||0,ot=Math.max(0,V-44-6),it=w.map(s=>Math.max(44,this._formatTabLabel(s).length*7.5+42)),Z=`${V}:${w.map(s=>`${s.id}:${this._formatTabLabel(s)}`).join(",")}`;this._lastInlineClampKeys[i.id]!==Z&&(this._lastInlineClampKeys[i.id]=Z,this._inlineTabClampCounts[i.id]=null);const K=V>0?lt(ot,it,0,0,!1):0,q=this._inlineTabClampCounts?.[i.id],X=Math.max(h?1:0,q!=null?Math.min(K,q):K);this._lastRenderedInlineCounts[i.id]=X;let Y=w.slice(0,X);h&&!Y.some(s=>I(s,h.id))&&(Y=[h,...w.filter(s=>!I(s,h.id))].slice(0,X),this._queueMoveTabToFront(h.actualSourceCol||i.id,h.id));const B=[];return h&&h.headerActionComponent&&B.push(e(h.headerActionComponent,h.id)),h&&this._layoutConfig.filter(s=>s.slot==="slots:sub-navigation-actions"&&(s.targetSub===h.id||s.extName===h.extName&&(s.targetSub===h.rawId||s.targetSub===`${h.extName}:${h.rawId}`))).forEach(s=>{B.push(e(s.component,h.id))}),L`
                        <div class="spatial-col ${l===i.id?"is-focused":""}" data-col-id="${i.id}" style="--col-width: ${f.getColWidth(x)}; --col-left: ${f.getColLeft(x)};" @click=${s=>{if(this._isPanningTrack){s.preventDefault(),s.stopPropagation();return}const k=h?h.id:w[0]?w[0].id:null,y=h&&h.actualSourceCol||i.id;window.Sutram?.stores?.Layout&&window.Sutram.stores.Layout.getState().setFocusedColumn(y),k&&this._updateUrlHash(y,k)}}>
                            <!-- Unified Single Column Header Row -->
                            <div class="col-header" style="--active-sub-intent: var(--intent-${O});"
                                @sutram:column-jump=${s=>{s.preventDefault(),s.stopPropagation();const{colId:k,colIdx:y}=s.detail||{},S=Math.max(0,Math.min(Number(y)||0,d.length-c));if(this._setViewportIndex(S),k&&window.Sutram?.stores?.Layout){const E=window.Sutram.stores.Layout.getState();E.setFocusedColumn(k);const D=E.columns?.[k]?.active||E.columns?.[k]?.pinned?.[0]?.id||"";D&&this._updateUrlHash(k,D)}}}
                                @sutram:force-refresh=${s=>{const{subId:k,parentId:y}=s.detail||{};if(!k)return;const S=this.shadowRoot?.querySelector(`[data-sub-id="${k}"]`);if(!S||typeof S.onForceRefresh!="function")return;s.stopPropagation();const E=this.refreshProjection(k,y,!1);E&&s.detail&&(s.detail.promise=E)}}
                                @pointerdown=${s=>{C&&this._isHeaderBarSurfaceEvent(s)&&this._handleDotDragStart(s)}}>
                                <!-- 1. View Menu (Always First) -->
                                <sutram-subtab-menu
                                    .columnId=${i.id}
                                    .slotConfig=${h}
                                    .extraContentNodes=${B}>
                                </sutram-subtab-menu>

                                <!-- 2. Active Tab Dropdown + 3. Fitted Inline Open Tabs -->
                                <div class="col-tabs-area" data-col-tabs="${i.id}">
                                    <sutram-dropdown
                                        class="tab-menu-dropdown"
                                        align="left"
                                        searchable
                                        ?chipRows=${!0}
                                        searchPlaceholder="Filter tabs..."
                                        .items=${z}>
                                        <button
                                            slot="trigger"
                                            type="button"
                                            class="tab-menu-trigger"
                                            data-testid="tab-menu-${i.id}"
                                            title="All tabs (${j})"
                                            aria-label="All tabs"
                                            @click=${()=>{const s=h&&h.actualSourceCol||i.id;window.Sutram?.stores?.Layout&&window.Sutram.stores.Layout.getState().setFocusedColumn(s)}}>
                                            <sutram-icon name="${w.length?"chevron-down":"plus"}" size="sm"></sutram-icon>
                                        </button>
                                    </sutram-dropdown>

                                    ${Y.map(s=>{const k=s.intent||"primary",y=s.icon||"component",S=this._formatTabLabel(s),E=!!(h&&I(s,h.id));return L`
                                            <button
                                                type="button"
                                                class="inline-tab-btn ${E?"active":""}"
                                                aria-current=${E?"page":"false"}
                                                title=${S}
                                                @pointerdown=${D=>{const F=Date.now();if(this._lastTapId===s.id&&F-(this._lastTapTime||0)<300){D.stopPropagation();const G=window.Sutram?.stores?.Layout?.getState();G&&(G.unpinFromColumn(s.actualSourceCol||i.id,s.id),G.openWindow(s,i.id,1)),this._lastTapTime=0;return}this._lastTapId=s.id,this._lastTapTime=F,this._handlePointerDown(D,s,s.actualSourceCol||i.id,"subtab")}}
                                                @dblclick=${D=>{D.stopPropagation();const F=window.Sutram?.stores?.Layout?.getState();F&&(F.unpinFromColumn(s.actualSourceCol||i.id,s.id),F.openWindow(s,i.id,1))}}
                                                @click=${D=>{D.stopPropagation(),window.Sutram?.stores?.Layout&&window.Sutram.stores.Layout.getState().setFocusedColumn(s.actualSourceCol||i.id),this._handleSubTabClick(s.id)}}>
                                                <sutram-icon name="${y}" size="sm" intent="${k}"></sutram-icon>
                                                <span class="inline-tab-label">${S}</span>
                                            </button>
                                        `})}
                                </div>

                                <!-- 4. Globals on the Last Visible Column -->
                                ${A?L`
                                    <div class="col-globals-rail" @click=${s=>s.stopPropagation()}>
                                        <slot name="header-quickpack"></slot>
                                        <slot name="header-actions-left"></slot>
                                        <slot name="gear-pinned"></slot>
                                        <slot name="header-actions"></slot>
                                    </div>
                                `:""}
                            </div>
                            <!-- Pinned Tab Rendering Pool -->
                            <div style="flex: 1; position: relative; overflow: hidden; display: flex; flex-direction: column; background: var(--bg); min-height: 0;">
                                ${w.map(s=>{const k=h&&I(s,h.id),y=e(s.component,s.id);return y&&k&&o.includes(i.id)&&a.set(s.id,y),L`
                                        <div class="projection-mount-slot" style="display: ${k?"flex":"none"}; flex-direction: column; flex: 1; height: 100%; min-height: 0; overflow: hidden;" data-ext="${s.extName}" data-offline-mode="${(typeof t.getExtension=="function"?t.getExtension(s.extName)?.offline_mode:null)||"none"}">
                                            ${y}
                                        </div>
                                    `})}
                                ${w.length===0?L`
                                    <div style="padding: 20px; color: var(--text-muted); font-style: italic; text-align: center; margin-top: 20px;">
                                        No projections allocated to the ${i.id} surface.
                                    </div>
                                `:""}
                            </div>
                        </div>
                        `})}
                    <!-- Grid-Constrained Window Surfaces -->
                    <div class="windowed-surfaces" style="position: absolute; top: 0; left: 0; width: 100%; height: 100%; pointer-events: none; z-index: 500;">
                        ${(this._spatialState.windows||[]).map(i=>{const x=M.indexOf(i.anchorCol||"center"),w=x===-1?1:x;let T=Math.min(i.span||1,M.length-w);T=Math.min(T,c);const h=f.getWinBounds(w,T),P=e(i.component,i.id,i.props);return P&&M.slice(w,w+T).some(_=>o.includes(_))&&a.set(i.id,P),L`
                            <div style="position: absolute; left: ${h.left}; width: ${h.width}; top: 0; bottom: 0; pointer-events: auto; z-index:${i.z||1e3}; transition: left 0.3s cubic-bezier(0.2, 0.9, 0.2, 1), width 0.3s cubic-bezier(0.2, 0.9, 0.2, 1);">
                                <sutram-window
                                    .titleText=${i.label||i.id}
                                    .anchorCol=${i.anchorCol||"center"}
                                    .span=${T}
                                    .z=${i.z}
                                    .icon=${i.icon||"component"}
                                    .intent=${i.intent||"neutral"}
                                    @sutram-window-closed=${()=>{this._safeEvict(i.id,()=>{window.Sutram?.stores?.Layout?.getState().closeWindow(i.id)})}}
                                    @sutram-window-span=${_=>window.Sutram?.stores?.Layout?.getState().updateWindowConstraints(i.id,i.anchorCol||"center",_.detail.span)}
                                    @sutram-window-focused=${()=>window.Sutram?.stores?.Layout?.getState().focusWindow(i.id)}
                                    @sutram-window-drag-start=${_=>this._handlePointerDown(_.detail.originalEvent,i,"window","window-header")}
                                    @sutram-window-dock=${()=>{if(i.windowOnly)return;const _=window.Sutram?.stores?.Layout?.getState();if(_){const A=i.preferredColumn||"center";_.closeWindow(i.id),_.pinToColumn(A,i),_.setActiveProjection(A,i.id),_.setFocusedColumn(A),this.requestUpdate()}}}>
                            ${P}
                        </sutram-window>
                            </div>
                        `})}
                    </div>
                </div>
            </div>
            <!-- Global / Transient Overlays -->
            <div style="display: contents;">
                ${m.map(i=>e(i.component))}
            </div>
            <!-- Spatial Drop-Zone Overlay -->
            <sutram-drag-coordinator  
                .dragState=${{...this._dragState}}  
                .spatialState=${this._spatialState}
                @click=${()=>{this._dragState.active=!1,this.requestUpdate()}}>
            </sutram-drag-coordinator>
        `;return this._projectionPool.commitPass(),this._visibility.stage(a),R}catch(e){return console.error("[Telemetry] AppShell render error:",e),L`<div style="color:#ef4444; background:#1e293b; padding: 40px; z-index:99999; position:relative; width: 100vw; height: 100vh; overflow-y: auto; box-sizing: border-box;"><h2 style="display: flex; align-items: center; gap: 8px;"><sutram-icon name="alert-triangle" size="lg"></sutram-icon><span>AppShell Render Error</span></h2><pre style="white-space: pre-wrap; margin-bottom: 20px;">${e.message}</pre><pre style="white-space: pre-wrap; font-size: 0.85rem; color: #94a3b8;">${e.stack}</pre></div>`}}}customElements.define("sutram-app-shell",SutramAppShell);
