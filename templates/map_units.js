/* Saved campaign units are read-only. Visibility is filtered before serialization. */
(function (global) {
    "use strict";
    const UNIT_CATEGORIES = [["battalion", "Battalions"], ["task_force", "Task forces"], ["flight", "Flights"]];
    const CATEGORIES = [...UNIT_CATEGORIES, ["airfield", "Airfields"]];
    const SIDES = [["friend", "Friendly"], ["hostile", "Hostile"],
        ["neutral", "Neutral"], ["unknown", "Unknown"]];
    const FLIGHT_VECTOR_SECONDS = 30;

    function create(map, L, options) {
        const data = options.data;
        const available = Number.isInteger(data?.owner_team_id);
        const flightPaths = options.flightPathControls;
        const drawing = global.BriefingAnnotationDrawing;
        const filters = Object.fromEntries([
            ...CATEGORIES.map(([key]) => [key, false]),
            ...SIDES.map(([key]) => [key, true]),
        ]);
        function projectRunways(unit) {
            const segments = (unit.runways || []).map((runway) => [runway.start, runway.end].map((offset) => {
                const position = unit.position.map((value, i) => value + offset[i]);
                return map.project(L.latLng(options.toMap(position)), 0);
            })).filter(([start, end]) => [start.x, start.y, end.x, end.y].every(Number.isFinite)
                && start.distanceTo(end) > 0);
            if (!segments.length) return undefined;
            const centers = segments.map(([start, end]) => start.add(end).divideBy(2));
            const minX = Math.min(...centers.map((p) => p.x)), maxX = Math.max(...centers.map((p) => p.x));
            const minY = Math.min(...centers.map((p) => p.y)), maxY = Math.max(...centers.map((p) => p.y));
            const span = Math.max(maxX - minX, maxY - minY);
            const spacingScale = span > 0 ? 3 / span : 0;
            // Equal-length strokes keep distant or staggered runways readable.
            const projected = segments.map(([start, end], i) => {
                const dx = end.x - start.x, dy = end.y - start.y, scale = 11 / Math.hypot(dx, dy);
                const x = (centers[i].x - (minX + maxX) / 2) * spacingScale;
                const y = (centers[i].y - (minY + maxY) / 2) * spacingScale;
                return [[x - dx * scale, y - dy * scale], [x + dx * scale, y + dy * scale]];
            });
            const cross = (a, b, c) => (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x);
            // Separate similarly directed strips, but retain real intersections.
            for (let i = 0; i < projected.length; i++) {
                const [a, b] = projected[i], dx = b[0] - a[0], dy = b[1] - a[1];
                const length = Math.hypot(dx, dy), nx = -dy / length, ny = dx / length;
                for (let j = i + 1; j < projected.length; j++) {
                    const other = projected[j];
                    const [c, d] = other, ox = d[0] - c[0], oy = d[1] - c[1];
                    if (Math.abs(dx * ox + dy * oy) / (length * Math.hypot(ox, oy)) < 0.9) continue;
                    const [s, t] = segments[i], [u, v] = segments[j];
                    if (cross(s, t, u) * cross(s, t, v) < 0 && cross(u, v, s) * cross(u, v, t) < 0) continue;
                    const gap = ((c[0] + d[0] - a[0] - b[0]) * nx + (c[1] + d[1] - a[1] - b[1]) * ny) / 2;
                    const clearance = 4.8 + Math.abs(ox * nx + oy * ny) / 2;
                    if (Math.abs(gap) >= clearance) continue;
                    const shift = (clearance - Math.abs(gap)) / 2 * (Math.sign(gap) || 1);
                    for (const point of projected[i]) { point[0] -= nx * shift; point[1] -= ny * shift; }
                    for (const point of other) { point[0] += nx * shift; point[1] += ny * shift; }
                }
            }
            const extent = Math.max(...projected.flat().flat().map(Math.abs));
            return projected.map((segment) => segment.map((p) => p.map((v) => v * Math.min(1, 13 / extent))));
        }
        const entries = (data?.items || []).map((unit) => {
            const latlng = L.latLng(options.toMap(unit.position));
            const symbol = unit.category === "task_force" ? "task_force" : unit.symbol;
            const runways = unit.category === "airfield" ? projectRunways(unit) : undefined;
            let motionAtZoomZero, motionVector;
            if (unit.symbol === "flight" && Number.isFinite(unit.heading_deg)
                && Number.isFinite(unit.speed_knots) && unit.speed_knots > 0) {
                const angle = unit.heading_deg * Math.PI / 180;
                // Project estimated travel in campaign coordinates for both map types.
                const distanceKm = unit.speed_knots * 1.852 * FLIGHT_VECTOR_SECONDS / 3600;
                const ahead = options.toMap([unit.position[0] + Math.sin(angle) * distanceKm,
                    unit.position[1] + Math.cos(angle) * distanceKm]);
                motionAtZoomZero = map.project(ahead, 0).subtract(map.project(latlng, 0));
                motionVector = motionAtZoomZero.multiplyBy(map.getZoomScale(map.getZoom(), 0));
            }
            const tooltip = document.createElement("span");
            const runwayLabels = (unit.runways || []).map((runway) => runway.designators.join("/")).filter(Boolean);
            const flightInfo = unit.category === "flight" ? [
                Number.isFinite(unit.altitude_ft) ? `ALT ${Math.round(unit.altitude_ft)} ft MSL` : "",
                Number.isFinite(unit.speed_knots) ? `SPD ${Math.trunc(unit.speed_knots)} kt` : "",
                Number.isFinite(unit.heading_deg) ? `TRK ${String(unit.heading_deg).padStart(3, "0")}° grid` : "",
            ].filter(Boolean).join("\n") : "";
            tooltip.textContent = [unit.label, unit.team, flightInfo, runwayLabels.length ? `RWY ${runwayLabels.join(" · ")}` : ""]
                .filter(Boolean).join("\n");
            const marker = L.marker(latlng, { keyboard: true,
                icon: L.divIcon({ className: "map-unit-marker",
                    html: drawing.symbolIcon(symbol, unit.side, undefined, motionVector, runways),
                    iconSize: [32, 32], iconAnchor: [16, 16] }),
            }).bindTooltip(tooltip, { className: "map-unit-tooltip", direction: "top", offset: [0, -14], opacity: 1 });
            marker.on("add", () => marker.getElement().setAttribute("aria-label", tooltip.textContent));
            return { unit, latlng, marker, symbol, runways, motionAtZoomZero, motionVector };
        }).filter(({ latlng }) => Number.isFinite(latlng.lat) && Number.isFinite(latlng.lng));
        const clusters = global.BriefingMapUnitClusters.create(map, L, {
            entries, drawing,
        });
        const flightsWithVectors = entries.filter((entry) => entry.motionAtZoomZero);
        function updateFlightVectors() {
            const scale = map.getZoomScale(map.getZoom(), 0);
            for (const entry of flightsWithVectors) {
                entry.motionVector = entry.motionAtZoomZero.multiplyBy(scale);
                const icon = entry.marker.options.icon;
                icon.options.html = drawing.symbolIcon(entry.symbol, entry.unit.side, undefined,
                    entry.motionVector, entry.runways);
                entry.marker.setIcon(icon);
            }
            clusters.refreshIcons(flightsWithVectors.map((entry) => entry.marker));
        }
        map.on("zoomend", updateFlightVectors);
        const threats = global.BriefingMapUnitThreats.create(map, L, {
            entries, isVisible: visible, toRadius: options.toRadius, style: options.threatRingStyle,
            getMode: options.getThreatRingMode, canToggle: options.canInspect, onChange: options.onChange,
            onLOSMenu: options.onLOSMenu,
            scope: JSON.stringify([options.scope, data?.owner_team_id]),
        });
        const control = L.control({ position: "topleft" });
        const root = L.DomUtil.create("div", "map-toolbar map-units-control");
        root.id = "mapUnitsToolbar";
        root.hidden = true;
        const bar = L.DomUtil.create("div", "map-toolbar-bar map-control-surface", root);
        bar.setAttribute("role", "toolbar");
        bar.setAttribute("aria-label", "Unit filters");
        const strip = L.DomUtil.create("div", "map-toolbar-strip", bar);
        const buttons = {};
        const checkboxes = {};
        const dropdowns = [];
        const launcher = global.MapControls.button("Units", "units", () => setOpen(root.hidden));
        launcher.id = "mapUnitsButton";
        launcher.disabled = !available && !flightPaths;
        launcher.setAttribute("aria-controls", root.id);
        launcher.setAttribute("aria-expanded", "false");
        options.instrumentContainer.append(launcher);
        const categories = L.DomUtil.create("div", "map-toolbar-group", strip);
        const unitDropdown = L.DomUtil.create("details", "map-dropdown", categories);
        const unitSummary = L.DomUtil.create("summary", "", unitDropdown);
        unitSummary.textContent = "Units";
        unitSummary.setAttribute("aria-disabled", String(!available));
        const unitPanel = L.DomUtil.create("div", "map-dropdown-panel map-control-surface", unitDropdown);
        unitPanel.setAttribute("role", "group");
        unitPanel.setAttribute("aria-label", "Units");
        for (const [key, label] of UNIT_CATEGORIES) addCheckbox(unitPanel, key, label);
        dropdowns.push(unitDropdown);
        addCheckbox(categories, "airfield", "Airfields").classList.add("map-toolbar-checkbox");

        const flightPathSlot = flightPaths ? document.createComment("Flight path controls") : null;
        const flightPathRow = flightPaths?.closest(".map-flight-path-controls-row");
        const flightPathPanel = flightPaths?.querySelector(".map-flight-path-table");
        if (flightPaths) {
            flightPaths.before(flightPathSlot);
            if (flightPathRow) flightPathRow.hidden = true;
            const pathGroup = L.DomUtil.create("div", "map-toolbar-group", strip);
            pathGroup.append(flightPaths);
            flightPaths.classList.remove("interface-disclosure");
            flightPaths.classList.add("map-dropdown");
            flightPaths.open = false;
            flightPathPanel.classList.add("map-dropdown-panel", "map-control-surface");
            dropdowns.push(flightPaths);
        }
        const samGroup = L.DomUtil.create("div", "map-toolbar-group", strip);
        const samDropdown = L.DomUtil.create("details", "map-dropdown", samGroup);
        const samSummary = L.DomUtil.create("summary", "", samDropdown);
        samSummary.textContent = "SAM circles";
        samSummary.setAttribute("aria-disabled", String(!available));
        const samPanel = L.DomUtil.create("div", "map-dropdown-panel map-control-surface map-sam-controls", samDropdown);
        samPanel.setAttribute("role", "group");
        samPanel.setAttribute("aria-label", "SAM circles");
        threats.addButtons(samPanel, SIDES);
        dropdowns.push(samDropdown);
        const sides = L.DomUtil.create("div", "map-toolbar-group", strip);
        for (const [key, title] of SIDES) {
            const button = global.MapControls.button(title, key, () => {
                filters[key] = !filters[key];
                render();
                options.onChange?.();
            });
            button.dataset.unitFilter = key;
            button.style.color = drawing.SIDES[key];
            button.disabled = !available;
            buttons[key] = button;
            sides.append(button);
        }
        for (const dropdown of dropdowns) {
            dropdown.querySelector("summary").addEventListener("click", summaryClick);
            dropdown.addEventListener("toggle", positionDropdowns);
        }
        map.on("resize", positionDropdowns);
        bar.append(global.MapControls.button("Close", "close", () => setOpen(false)));
        L.DomEvent.disableClickPropagation(root);
        L.DomEvent.disableScrollPropagation(root);
        control.onAdd = () => root;
        control.addTo(map);
        // Absolute positioning is shared with the drawing toolbar.
        map.getContainer().append(root);

        function addCheckbox(parent, key, label) {
            const row = L.DomUtil.create("label", "map-dropdown-option", parent);
            const checkbox = L.DomUtil.create("input", "", row);
            checkbox.type = "checkbox";
            checkbox.disabled = !available;
            checkbox.dataset.unitFilter = key;
            checkbox.addEventListener("change", () => {
                filters[key] = checkbox.checked;
                render();
                options.onChange?.();
            });
            row.append(document.createTextNode(label));
            checkboxes[key] = checkbox;
            return row;
        }
        function summaryClick(event) {
            if (event.currentTarget.getAttribute("aria-disabled") === "true") event.preventDefault();
            else closeDropdowns(event.currentTarget.parentElement);
        }
        function positionDropdowns() {
            if (root.hidden) return;
            const bounds = map.getContainer().getBoundingClientRect();
            for (const dropdown of dropdowns.filter((item) => item.open)) {
                const panel = dropdown.querySelector(".map-dropdown-panel");
                panel.style.left = "0";
                panel.style.maxWidth = `${Math.max(0, bounds.width - 20)}px`;
                const rect = panel.getBoundingClientRect();
                panel.style.left = `${Math.min(0, bounds.right - 10 - rect.right)}px`;
            }
        }
        function setOpen(open) {
            if (open && (launcher.disabled || options.onOpen?.() === false)) return;
            if (!open) {
                closeDropdowns();
                if (root.contains(document.activeElement)) launcher.focus();
            }
            root.hidden = !open;
            launcher.setAttribute("aria-expanded", String(open));
            launcher.setAttribute("aria-pressed", String(open));
            if (open) (available ? unitDropdown : flightPaths).querySelector("summary").focus();
        }
        function closeDropdowns(except = null) {
            for (const dropdown of dropdowns) {
                if (dropdown !== except) dropdown.open = false;
            }
        }
        function pointerdown(event) {
            for (const dropdown of dropdowns) {
                if (!dropdown.contains(event.target)) dropdown.open = false;
            }
        }
        function visible(unit) { return filters[unit.category] && filters[unit.side]; }
        function render() {
            for (const [key, checkbox] of Object.entries(checkboxes)) {
                checkbox.checked = filters[key];
            }
            for (const [key, button] of Object.entries(buttons)) {
                button.setAttribute("aria-pressed", String(filters[key]));
            }
            clusters.setVisible(entries.filter(({ unit }) => visible(unit)));
            threats.redraw();
        }
        function restore(saved) {
            if (!saved || typeof saved !== "object") return;
            for (const key of Object.keys(filters)) {
                if (typeof saved[key] === "boolean") filters[key] = saved[key];
            }
            threats.restore(saved.samCircles);
            render();
        }
        function keydown(event) {
            if (event.key !== "Escape" || root.hidden) return;
            event.preventDefault();
            event.stopPropagation();
            const dropdown = dropdowns.find((item) => item.open);
            if (dropdown) {
                dropdown.open = false;
                dropdown.querySelector("summary").focus();
                return;
            }
            setOpen(false);
            launcher.focus();
        }
        root.addEventListener("keydown", keydown);
        document.addEventListener("keydown", keydown);
        document.addEventListener("pointerdown", pointerdown, true);
        render();
        return {
            setOpen, restore, snapshot: () => ({ ...filters, samCircles: threats.snapshot() }),
            getLosRings: threats.getLosRings,
            redraw: () => threats.redraw(),
            drawCanvas(ctx) {
                threats.drawCanvas(ctx);
                clusters.drawCanvas(ctx);
            },
            destroy() {
                document.removeEventListener("keydown", keydown);
                document.removeEventListener("pointerdown", pointerdown, true);
                map.off("zoomend", updateFlightVectors);
                map.off("resize", positionDropdowns);
                for (const dropdown of dropdowns) {
                    dropdown.querySelector("summary").removeEventListener("click", summaryClick);
                    dropdown.removeEventListener("toggle", positionDropdowns);
                }
                if (flightPaths) {
                    flightPaths.open = false;
                    flightPaths.classList.remove("map-dropdown");
                    flightPaths.classList.add("interface-disclosure");
                    flightPathPanel.classList.remove("map-dropdown-panel", "map-control-surface");
                    flightPathPanel.style.removeProperty("left");
                    flightPathPanel.style.removeProperty("max-width");
                    flightPathSlot.replaceWith(flightPaths);
                    if (flightPathRow) flightPathRow.hidden = false;
                }
                threats.destroy();
                clusters.destroy();
                launcher.remove();
                control.remove();
            },
        };
    }
    global.BriefingMapUnits = { create };
})(window);
