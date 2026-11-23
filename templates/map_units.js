/* Saved campaign units are read-only. Visibility is filtered before serialization. */
(function (global) {
    "use strict";
    const CATEGORIES = [["battalion", "Battalions"], ["task_force", "Task forces"],
        ["flight", "Flights"], ["airfield", "Airfields"]];
    const SIDES = [["friend", "Friendly"], ["hostile", "Hostile"],
        ["neutral", "Neutral"], ["unknown", "Unknown"]];

    function create(map, L, options) {
        const data = options.data;
        const available = Number.isInteger(data?.owner_team_id);
        const drawing = global.BriefingAnnotationDrawing;
        const filters = Object.fromEntries([...CATEGORIES, ...SIDES].map(([key]) => [key, true]));
        const markers = L.layerGroup().addTo(map);
        const entries = (data?.items || []).map((unit) => {
            const latlng = L.latLng(options.toMap(unit.position));
            let heading;
            if (unit.symbol === "flight" && Number.isFinite(unit.heading_deg)) {
                const angle = unit.heading_deg * Math.PI / 180;
                // Project the campaign-grid direction so web and local maps agree.
                const ahead = options.toMap([unit.position[0] + Math.sin(angle), unit.position[1] + Math.cos(angle)]);
                const delta = map.project(ahead, 0).subtract(map.project(latlng, 0));
                if (Math.hypot(delta.x, delta.y) > 0) heading = Math.atan2(delta.x, -delta.y) * 180 / Math.PI;
            }
            const tooltip = document.createElement("span");
            tooltip.textContent = [unit.label, unit.team].filter(Boolean).join("\n");
            const marker = L.marker(latlng, { keyboard: true,
                icon: L.divIcon({ className: "map-unit-marker",
                    html: drawing.symbolIcon(unit.symbol, unit.side, undefined, heading), iconSize: [32, 32], iconAnchor: [16, 16] }),
            }).bindTooltip(tooltip, { className: "map-unit-tooltip", direction: "top", offset: [0, -14], opacity: 1 });
            marker.on("add", () => marker.getElement().setAttribute("aria-label", tooltip.textContent));
            return { unit, latlng, marker, heading };
        }).filter(({ latlng }) => Number.isFinite(latlng.lat) && Number.isFinite(latlng.lng));
        const control = L.control({ position: "topleft" });
        const root = L.DomUtil.create("div", "map-toolbar map-units-control");
        root.id = "mapUnitsToolbar";
        root.hidden = true;
        const bar = L.DomUtil.create("div", "map-toolbar-bar map-control-surface", root);
        bar.setAttribute("role", "toolbar");
        bar.setAttribute("aria-label", "Unit filters");
        const strip = L.DomUtil.create("div", "map-toolbar-strip", bar);
        const buttons = {};
        const launcher = global.MapControls.button("Units", "units", () => setOpen(root.hidden));
        launcher.id = "mapUnitsButton";
        launcher.disabled = !available;
        launcher.setAttribute("aria-controls", root.id);
        launcher.setAttribute("aria-expanded", "false");
        options.instrumentContainer.append(launcher);
        for (const group of [CATEGORIES, SIDES]) {
            const row = L.DomUtil.create("div", "map-toolbar-group", strip);
            for (const [key, title] of group) {
                const button = global.MapControls.button(title, key, () => {
                    filters[key] = !filters[key];
                    render();
                    options.onChange?.();
                });
                button.dataset.unitFilter = key;
                if (drawing.SIDES[key]) button.style.color = drawing.SIDES[key];
                buttons[key] = button;
                row.append(button);
            }
        }
        bar.append(global.MapControls.button("Close", "close", () => setOpen(false)));
        L.DomEvent.disableClickPropagation(root);
        L.DomEvent.disableScrollPropagation(root);
        control.onAdd = () => root;
        control.addTo(map);
        // Absolute positioning is shared with the drawing toolbar.
        map.getContainer().append(root);

        function setOpen(open) {
            if (open && (!available || options.onOpen?.() === false)) return;
            root.hidden = !open;
            launcher.setAttribute("aria-expanded", String(open));
            launcher.setAttribute("aria-pressed", String(open));
            if (open) buttons.battalion.focus();
        }
        function visible(unit) { return filters[unit.category] && filters[unit.side]; }
        function render() {
            for (const [key, button] of Object.entries(buttons)) {
                button.setAttribute("aria-pressed", String(filters[key]));
            }
            for (const { unit, marker } of entries) {
                if (visible(unit)) {
                    if (!markers.hasLayer(marker)) markers.addLayer(marker);
                } else if (markers.hasLayer(marker)) markers.removeLayer(marker);
            }
        }
        function restore(saved) {
            if (!saved || typeof saved !== "object") return;
            for (const key of Object.keys(filters)) {
                if (typeof saved[key] === "boolean") filters[key] = saved[key];
            }
            render();
        }
        function keydown(event) {
            if (event.key !== "Escape" || root.hidden) return;
            event.preventDefault();
            setOpen(false);
            launcher.focus();
        }
        document.addEventListener("keydown", keydown);
        render();
        return {
            setOpen, restore, snapshot: () => ({ ...filters }),
            drawCanvas(ctx) {
                for (const { unit, latlng, heading } of entries) {
                    if (!visible(unit)) continue;
                    const point = map.latLngToContainerPoint(latlng);
                    if (point.x < -16 || point.y < -16 || point.x > map.getSize().x + 16 || point.y > map.getSize().y + 16) continue;
                    drawing.draw(ctx, { kind: "symbol", symbol: unit.symbol, side: unit.side, heading, label: "" }, [point], point);
                }
            },
            destroy() {
                document.removeEventListener("keydown", keydown);
                markers.remove();
                launcher.remove();
                control.remove();
            },
        };
    }
    global.BriefingMapUnits = { create };
})(window);
