/* Terrain LOS for read-only threat-ring inspection. Coordinates: east/north feet. */
(function (global) {
    "use strict";
    const STYLE = {
        fill: "#64d8c3", fillOpacity: 0.14,
        edge: "#91f2df", edgeOpacity: 0.85, edgeWidth: 1.1,
        featherWidth: 12, featherSteps: 6, featherOpacity: 0.035,
    };
    const MAX_ALTITUDE = 50000;

    function coverageContours(ranges, islands, bearings, cells) {
        if (!islands.length) {
            return ranges.some((range) => range > 0)
                ? [ranges.flatMap((range, a) => [[a, range], [a + 1, range]])] : [];
        }
        // Trace exposed cell edges so low-altitude islands and holes have no
        // internal sector strokes. Opposite winding keeps holes unfilled.
        const mask = new Uint8Array(bearings * cells), edges = new Map();
        ranges.forEach((range, a) => mask.fill(1, a * cells, a * cells + range));
        islands.forEach(([a, start, end]) => mask.fill(1, a * cells + start, a * cells + end));
        const visible = (a, r) => r >= 0 && r < cells && mask[((a + bearings) % bearings) * cells + r];
        const vertex = (a, r) => r === 0 ? 0 : r * bearings + a % bearings;
        const edge = (a, r, b, s) => {
            const from = vertex(a, r), to = vertex(b, s);
            if (from === to) return;
            if (!edges.has(from)) edges.set(from, []);
            edges.get(from).push(to);
        };
        for (let a = 0; a < bearings; a++) for (let r = 0; r < cells; r++) {
            if (!visible(a, r)) continue;
            if (!visible(a - 1, r)) edge(a, r, a, r + 1);
            if (!visible(a, r + 1)) edge(a, r + 1, a + 1, r + 1);
            if (!visible(a + 1, r)) edge(a + 1, r + 1, a + 1, r);
            if (!visible(a, r - 1)) edge(a + 1, r, a, r);
        }
        const contours = [];
        while (edges.size) {
            const start = edges.keys().next().value, contour = [];
            let at = start;
            do {
                contour.push([at % bearings, Math.floor(at / bearings)]);
                const outgoing = edges.get(at), next = outgoing.pop();
                if (!outgoing.length) edges.delete(at);
                at = next;
            } while (at !== start);
            contours.push(contour);
        }
        return contours;
    }
    function create(map, L, options) {
        const container = map.getContainer();
        const pane = map.getPane("threatLOS") || map.createPane("threatLOS");
        pane.style.zIndex = 460;
        pane.style.pointerEvents = "none";
        const canvas = L.DomUtil.create("canvas", "map-los-canvas", pane);
        canvas.setAttribute("aria-hidden", "true");
        const root = L.DomUtil.create("div", "leaflet-control map-toolbar map-los-control", container);
        root.hidden = true;
        const bar = L.DomUtil.create("div", "map-toolbar-bar map-control-surface", root);
        const fields = L.DomUtil.create("div", "map-los-fields", bar);
        const title = L.DomUtil.create("span", "map-los-title", fields);
        title.textContent = "LOS";
        const field = document.createElement("label");
        field.textContent = "Target (ft MSL)";
        const altitudeInput = document.createElement("input");
        altitudeInput.type = "number";
        altitudeInput.min = 0; altitudeInput.max = MAX_ALTITUDE; altitudeInput.step = 1;
        altitudeInput.setAttribute("aria-label", "Target altitude (ft MSL)");
        field.append(altitudeInput);
        fields.append(field);
        const slider = document.createElement("input");
        slider.type = "range"; slider.min = 0; slider.max = MAX_ALTITUDE; slider.step = 1;
        slider.setAttribute("aria-label", "Target altitude (ft MSL)");
        fields.append(slider);
        const status = L.DomUtil.create("span", "map-los-status", fields);
        status.setAttribute("role", "status");
        bar.append(global.MapControls.button("Close LOS", "close", () => close()));
        const menu = L.DomUtil.create("div", "leaflet-control map-los-menu map-control-surface", container);
        menu.hidden = true;
        function menuAction(label, icon, callback) {
            const button = global.MapControls.button(label, icon, callback);
            button.removeAttribute("title");
            button.classList.add("map-menu-action");
            const text = document.createElement("span");
            text.textContent = label;
            button.append(text);
            menu.append(button);
            return { button, text };
        }
        const editAction = menuAction("Show LOS", "los", () => {
            const id = menuRing?.id;
            hideMenu();
            if (id) show(id);
        });
        const clearAction = menuAction("Clear LOS", "clear", () => {
            const id = menuRing?.id;
            hideMenu();
            if (id) clear(id);
        });
        for (const control of [root, menu]) {
            L.DomEvent.disableClickPropagation(control);
            L.DomEvent.disableScrollPropagation(control);
            control.addEventListener("pointerdown", (event) => event.stopPropagation());
            control.addEventListener("contextmenu", (event) => event.preventDefault());
        }

        // Completed profiles belong to rings, not to the open altitude panel.
        const entries = new Map();
        let activeId = null, defaultAltitude = 10000, shown = true, menuRing = null;
        let destroyed = false, frame = null;
        const resolve = (id) => options.getRings().find((candidate) => candidate.id === id);
        const geometryKey = (value) => JSON.stringify([value.center, value.radius_ft]);
        const visible = () => shown && options.getThreatRingMode() !== "none";
        const pixel = (point) => map.latLngToContainerPoint(L.latLng(options.toMap(point)));
        const active = () => entries.get(activeId);
        const minimumAltitude = (entry) => entry?.profile ? Math.ceil(entry.profile.ground_ft) : 0;
        const clampAltitude = (value, entry) => Math.max(entry?.profile ? minimumAltitude(entry) : -Infinity,
            Math.min(MAX_ALTITUDE, Math.round(value)));

        const toggleButton = global.MapControls.button("Hide LOS", "los", () => setVisible(!shown));
        toggleButton.id = "mapLOSButton";
        const threatButton = options.instrumentContainer.querySelector("#mapThreatCircleButton");
        if (threatButton) threatButton.after(toggleButton);
        else options.instrumentContainer.append(toggleButton);
        function updateToggle() {
            global.MapControls.setIcon(toggleButton, shown ? "los" : "los-hidden");
            toggleButton.title = shown ? "Hide LOS" : "Show LOS";
            toggleButton.setAttribute("aria-label", toggleButton.title);
            toggleButton.setAttribute("aria-pressed", String(shown));
        }
        function setVisible(value) {
            shown = Boolean(value);
            updateToggle(); hideMenu(); redraw();
            options.onChange?.();
        }
        function controls() {
            const entry = active();
            altitudeInput.min = slider.min = minimumAltitude(entry);
            altitudeInput.disabled = slider.disabled = !entry?.profile;
            altitudeInput.value = slider.value = entry?.altitude ?? defaultAltitude;
            title.title = entry?.ring.label || "LOS";
            if (!entry) return;
            status.textContent = entry.status;
            status.dataset.state = entry.error ? "error" : entry.profile ? "ready" : "loading";
        }
        controls(); updateToggle();
        function setAltitude(value) {
            const entry = active();
            if (!entry?.profile || !Number.isFinite(value)) { controls(); return; }
            entry.altitude = defaultAltitude = clampAltitude(value, entry);
            controls();
            updateCoverage(entry);
            if (frame !== null) cancelAnimationFrame(frame);
            frame = requestAnimationFrame(() => {
                frame = null; redraw(); options.onChange?.();
            });
        }
        slider.addEventListener("input", () => setAltitude(Number(slider.value)));
        altitudeInput.addEventListener("change", () => setAltitude(altitudeInput.valueAsNumber));

        function updateCoverage(entry) {
            entry.ranges = [];
            entry.islands = [];
            entry.contours = [];
            const profile = entry.profile;
            if (!profile) return;
            // Above the observer, visibility ends at the first blocked bin.
            // Below the raised antenna, visible terrain can reappear farther out.
            for (let a = 0; a < profile.bearings; a++) {
                const visibleBin = (r) => entry.altitude >= profile.thresholds[a * profile.cells + r];
                let range = 0;
                while (range < profile.cells && visibleBin(range)) range++;
                entry.ranges.push(range);
                if (entry.altitude >= profile.observer_ft) continue;
                let r = range;
                while (r < profile.cells) {
                    while (r < profile.cells && !visibleBin(r)) r++;
                    const start = r;
                    while (r < profile.cells && visibleBin(r)) r++;
                    if (r > start) entry.islands.push([a, start, r]);
                }
            }
            entry.contours = coverageContours(entry.ranges, entry.islands, profile.bearings, profile.cells);
        }
        function drawCanvas(ctx) {
            if (!visible()) return;
            const rings = new Map(options.getRings().map((ring) => [ring.id, ring]));
            ctx.save();
            ctx.fillStyle = STYLE.fill;
            ctx.globalAlpha = STYLE.fillOpacity;
            ctx.beginPath();
            for (const entry of entries.values()) {
                const { ring, profile, contours } = entry;
                const current = rings.get(ring.id);
                if (!profile || !current || current.visible === false || geometryKey(current) !== geometryKey(ring)) continue;
                const step = ring.radius_ft / profile.cells, angle = 2 * Math.PI / profile.bearings;
                const point = (a, r) => pixel([ring.center[0] + Math.sin(a * angle) * r * step,
                    ring.center[1] + Math.cos(a * angle) * r * step]);
                for (const contour of contours) {
                    contour.forEach(([a, r], i) => {
                        const p = point(a, r);
                        if (i === 0) ctx.moveTo(p.x, p.y);
                        else ctx.lineTo(p.x, p.y);
                    });
                    ctx.closePath();
                }
            }
            // Fill the union once so overlapping rings do not become darker.
            ctx.fill();
            ctx.lineJoin = "round";
            ctx.strokeStyle = STYLE.edge;
            ctx.setLineDash([]);
            // Graduated strokes are clipped to the visible area: the fade
            // stays inside the boundary and does not suggest extra coverage.
            ctx.save();
            ctx.clip();
            ctx.globalAlpha = STYLE.featherOpacity;
            for (let i = STYLE.featherSteps; i > 0; i--) {
                ctx.lineWidth = STYLE.featherWidth * i / STYLE.featherSteps;
                ctx.stroke();
            }
            ctx.restore();
            ctx.globalAlpha = STYLE.edgeOpacity;
            ctx.lineWidth = STYLE.edgeWidth;
            ctx.stroke();
            ctx.restore();
        }
        function redraw() {
            if (options.getThreatRingMode() === "none" || !options.canInspect()) clearCursor();
            const size = map.getSize(), ratio = global.devicePixelRatio || 1;
            L.DomUtil.setPosition(canvas, map.containerPointToLayerPoint([0, 0]));
            canvas.width = Math.ceil(size.x * ratio); canvas.height = Math.ceil(size.y * ratio);
            canvas.style.width = size.x + "px"; canvas.style.height = size.y + "px";
            const ctx = canvas.getContext("2d");
            ctx.scale(ratio, ratio);
            drawCanvas(ctx);
        }
        function decode(data, expected) {
            if (!Number.isInteger(data.bearings) || !Number.isInteger(data.cells)
                || data.bearings < 1 || data.bearings > 1440 || data.cells < 1 || data.cells > 1024
                || data.radius_ft !== expected.radius_ft || JSON.stringify(data.center) !== JSON.stringify(expected.center)
                || !Number.isFinite(data.ground_ft) || data.ground_ft > MAX_ALTITUDE
                || !Number.isFinite(data.observer_ft) || data.observer_ft < data.ground_ft) throw new Error("LOS data");
            const bytes = Uint8Array.from(atob(data.minimum_altitude_f32), (c) => c.charCodeAt(0));
            if (bytes.length !== data.bearings * data.cells * 4) throw new Error("LOS data");
            const view = new DataView(bytes.buffer), thresholds = new Float32Array(bytes.length / 4);
            for (let i = 0; i < thresholds.length; i++) thresholds[i] = view.getFloat32(i * 4, true);
            return { ...data, minimum_altitude_f32: undefined, thresholds };
        }
        function discard(id) {
            const entry = entries.get(id);
            entries.delete(id);
            entry?.controller?.abort();
        }
        function ensure(ring, altitude = defaultAltitude) {
            let entry = entries.get(ring.id);
            if (entry && geometryKey(entry.ring) === geometryKey(ring)) {
                entry.ring = JSON.parse(JSON.stringify(ring));
                return entry;
            }
            discard(ring.id);
            entry = { ring: JSON.parse(JSON.stringify(ring)), altitude: clampAltitude(altitude),
                profile: null, ranges: [], islands: [], contours: [], controller: null, pending: null, error: false, status: "Calculating…" };
            entries.set(ring.id, entry);
            return entry;
        }
        function calculate(entry) {
            if (entry.profile) return Promise.resolve(true);
            if (entry.pending) return entry.pending;
            entry.error = false; entry.status = "Calculating…";
            const controller = new AbortController();
            entry.controller = controller;
            const current = () => !destroyed && !controller.signal.aborted && entries.get(entry.ring.id) === entry;
            entry.pending = Promise.resolve().then(async () => {
                let loaded = null;
                try {
                    if (!current()) return false;
                    const selected = entry.ring;
                    const response = await fetch("/api/map/los", {
                        method: "POST", headers: { "Content-Type": "application/json" }, signal: controller.signal,
                        body: JSON.stringify({ theater: options.theater, north_ft: selected.center[1],
                            east_ft: selected.center[0], radius_ft: selected.radius_ft }),
                    });
                    if (!response.ok) throw new Error("LOS unavailable");
                    const reader = response.body.getReader(), decoder = new TextDecoder();
                    let buffer = "";
                    try {
                        while (true) {
                            const { value, done } = await reader.read();
                            if (!current()) return false;
                            buffer += decoder.decode(value, { stream: !done });
                            let newline;
                            while ((newline = buffer.indexOf("\n")) >= 0) {
                                const line = buffer.slice(0, newline); buffer = buffer.slice(newline + 1);
                                if (!line.trim()) continue;
                                const item = JSON.parse(line);
                                if (item.error) throw new Error(item.error);
                                if (item.result) loaded = decode(item.result, selected);
                                else if (item.total > 0) {
                                    entry.status = `Calculating… ${Math.round(item.current / item.total * 100)}%`;
                                    if (activeId === selected.id) controls();
                                }
                            }
                            if (done) break;
                        }
                    } finally { reader.releaseLock(); }
                    if (!current()) return false;
                    if (!loaded) throw new Error("LOS unavailable");
                } catch (error) {
                    if (!current()) return false;
                    controller.abort();
                    entry.error = true; entry.status = "LOS unavailable";
                    if (activeId === entry.ring.id) controls();
                    console.warn("LOS unavailable", error);
                    return false;
                }
                entry.profile = loaded;
                entry.altitude = clampAltitude(entry.altitude, entry);
                entry.status = `Ground ${Math.round(loaded.ground_ft)} ft MSL`;
                // A display or persistence failure must not invalidate usable
                // terrain data or prevent an export from using its profile.
                try {
                    if (activeId === entry.ring.id) { defaultAltitude = entry.altitude; controls(); }
                    updateCoverage(entry); redraw();
                    options.onChange?.();
                } catch (error) {
                    console.error("LOS display/state update failed", error);
                }
                return true;
            }).finally(() => {
                entry.controller = null; entry.pending = null;
            });
            return entry.pending;
        }
        function show(id) {
            const ring = resolve(id);
            if (destroyed || !ring || ring.visible === false || !Number.isFinite(ring.radius_ft) || ring.radius_ft <= 0) return Promise.resolve(false);
            if (options.onOpen?.() === false) return Promise.resolve(false);
            const entry = ensure(ring);
            activeId = id;
            shown = true; updateToggle();
            root.hidden = false; hideMenu();
            const job = calculate(entry);
            controls(); redraw(); options.onChange?.();
            return job;
        }
        function close(notify = true) {
            activeId = null;
            clearCursor();
            root.hidden = true; hideMenu(); controls();
            if (notify) options.onChange?.();
        }
        function clear(id) {
            discard(id);
            if (activeId === id) close(false);
            hideMenu(); redraw(); options.onChange?.();
        }
        function refresh() {
            let changed = false;
            hideMenu();
            const rings = new Map(options.getRings().map((ring) => [ring.id, ring]));
            for (const [id, entry] of [...entries]) {
                const ring = rings.get(id);
                if (!ring) {
                    discard(id);
                    if (activeId === id) close(false);
                    changed = true;
                } else if (geometryKey(ring) !== geometryKey(entry.ring)) {
                    calculate(ensure(ring, entry.altitude));
                    changed = true;
                }
            }
            if (activeId && rings.get(activeId)?.visible === false) close(false);
            controls(); redraw();
            if (changed) options.onChange?.();
        }
        function hideMenu() { menu.hidden = true; menuRing = null; }
        function ringAt(event) {
            if (event.target.closest?.(".leaflet-control")
                || options.getThreatRingMode() === "none" || !options.canInspect()) return null;
            const at = map.mouseEventToContainerPoint(event);
            let best = 12, found = null;
            for (const candidate of options.getRings()) {
                if (candidate.visible === false || candidate.markerMenu) continue;
                const center = pixel(candidate.center);
                const score = at.distanceTo(center);
                if (score < best) { best = score; found = candidate; }
            }
            return found;
        }
        function clearCursor() { delete container.dataset.losCenter; }
        function pointermove(event) {
            if (!event.buttons && ringAt(event)) container.dataset.losCenter = "true";
            else clearCursor();
        }
        function contextmenu(event) {
            if (event.defaultPrevented) return;
            const found = ringAt(event);
            if (!found) { hideMenu(); return; }
            event.preventDefault(); event.stopPropagation();
            openMenu(found.id, map.mouseEventToContainerPoint(event));
        }
        function openMenu(id, at) {
            const found = resolve(id);
            if (destroyed || !found || found.visible === false || !options.canInspect()
                || options.getThreatRingMode() === "none") return false;
            const entry = entries.get(found.id);
            const label = entry?.profile ? "Change LOS altitude" : "Show LOS";
            editAction.text.textContent = label;
            editAction.button.setAttribute("aria-label", label);
            clearAction.button.hidden = !entry;
            menuRing = found; menu.hidden = false;
            menu.style.left = Math.max(0, Math.min(at.x, map.getSize().x - menu.offsetWidth - 10)) + "px";
            menu.style.top = Math.max(0, Math.min(at.y, map.getSize().y - menu.offsetHeight - 10)) + "px";
            editAction.button.focus({ preventScroll: true });
            return true;
        }
        function keydown(event) {
            if (event.key !== "Escape" || event.defaultPrevented || event.isComposing || (root.hidden && menu.hidden)) return;
            const dialog = event.target.closest?.("dialog[open]");
            if (dialog && !dialog.contains(container)) return;
            if (event.target.closest?.("input, textarea, select, [contenteditable]") && !root.contains(event.target)) return;
            event.preventDefault(); event.stopPropagation();
            if (!menu.hidden) hideMenu(); else close();
        }
        function destroy() {
            destroyed = true; close(false);
            for (const id of [...entries.keys()]) discard(id);
            if (frame !== null) cancelAnimationFrame(frame);
            map.off("move zoomend resize", redraw);
            map.off("click movestart", hideMenu);
            map.off("movestart", clearCursor);
            container.removeEventListener("contextmenu", contextmenu);
            container.removeEventListener("pointermove", pointermove);
            container.removeEventListener("pointerleave", clearCursor);
            container.removeEventListener("pointerdown", clearCursor);
            document.removeEventListener("keydown", keydown);
            global.removeEventListener("pagehide", destroy);
            root.remove(); menu.remove(); canvas.remove(); toggleButton.remove();
        }
        map.on("move zoomend resize", redraw);
        map.on("click movestart", hideMenu);
        map.on("movestart", clearCursor);
        container.addEventListener("contextmenu", contextmenu);
        container.addEventListener("pointermove", pointermove);
        container.addEventListener("pointerleave", clearCursor);
        container.addEventListener("pointerdown", clearCursor);
        document.addEventListener("keydown", keydown);
        global.addEventListener("pagehide", destroy);
        return {
            show, close, clear, refresh, redraw, drawCanvas, destroy, setVisible, openMenu,
            async ready() {
                while (visible()) {
                    const jobs = [...entries.values()].map((entry) => entry.pending).filter(Boolean);
                    if (!jobs.length) break;
                    await Promise.all(jobs);
                }
                if (visible() && [...entries.values()].some((entry) => entry.error)) throw new Error("LOS unavailable");
            },
            snapshot: () => ({ scope: options.scope, visible: shown, selected: activeId, altitude: defaultAltitude,
                rings: [...entries.values()].map((entry) => ({ ...entry.ring, altitude: entry.altitude })) }),
            restore(saved) {
                if (!saved || saved.scope !== options.scope) return;
                close(false);
                shown = saved.visible !== false;
                if (Number.isFinite(saved.altitude)) defaultAltitude = clampAltitude(saved.altitude);
                // Save geometry and altitude in the briefing draft, not large
                // float arrays. Existing in-memory profiles are reused on restore.
                const wanted = new Map();
                for (const item of Array.isArray(saved.rings) ? saved.rings : []) {
                    const ring = resolve(item?.id);
                    // Keep the user's selection by identity. ensure() replaces
                    // the profile when this ring's center or radius has changed.
                    if (ring) wanted.set(ring.id, item);
                }
                for (const id of [...entries.keys()]) if (!wanted.has(id)) discard(id);
                for (const item of wanted.values()) {
                    const entry = ensure(resolve(item.id), Number.isFinite(item.altitude) ? item.altitude : defaultAltitude);
                    entry.altitude = clampAltitude(Number.isFinite(item.altitude) ? item.altitude : defaultAltitude, entry);
                    updateCoverage(entry); calculate(entry);
                }
                if (wanted.has(saved.selected) && resolve(saved.selected)?.visible !== false && options.onOpen?.() !== false) {
                    activeId = saved.selected; root.hidden = false;
                }
                controls(); updateToggle(); redraw();
            },
        };
    }
    global.MapLineOfSight = { create };
})(window);
