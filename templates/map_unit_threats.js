/* Optional range circles for the units visible to the briefing team. */
(function (global) {
    "use strict";
    const COLORS = { friend: "#7066e0", hostile: "#c044a2", neutral: "#449c94", unknown: "#b59a47" };
    const FEET_PER_METER = 1 / 0.3048;
    const losId = (unit) => "unit:" + unit.id;

    function create(map, L, options) {
        const entries = options.entries.filter(({ unit }) => unit.category === "battalion" && unit.symbol === "ad"
            && Number.isFinite(unit.threat_radius_m) && unit.threat_radius_m > 0);
        const sides = Object.fromEntries(Object.keys(COLORS).map((side) => [side, false]));
        const overrides = new Map(), circles = new Map(), listeners = new Map(), buttons = new Map();
        const scope = options.scope;
        const style = options.style || { weight: 2, opacity: 1, fillOpacity: 0.08, lineCap: "butt", dashPattern: [8, 5] };
        const paneName = "samThreatRings";
        const pane = map.getPane(paneName) || map.createPane(paneName);
        // Above the local base image, below unit markers and tooltips.
        pane.style.zIndex = 450;
        pane.style.pointerEvents = "none";
        const layer = L.layerGroup().addTo(map);
        const enabled = ({ unit }) => overrides.has(unit.id) ? overrides.get(unit.id) : sides[unit.side];
        const mode = () => options.getMode?.() || "filled";

        function redraw() {
            for (const entry of entries) {
                const { unit, marker, latlng } = entry;
                marker.getElement()?.setAttribute("aria-pressed", String(enabled(entry)));
                let circle = circles.get(unit.id);
                if (!enabled(entry) || !options.isVisible(unit) || mode() === "none") {
                    if (circle) layer.removeLayer(circle);
                    continue;
                }
                if (!circle) {
                    circle = L.circle(latlng, {
                        pane: paneName, interactive: false, className: "map-sam-threat-circle",
                        radius: options.toRadius ? options.toRadius(unit.threat_radius_m) : unit.threat_radius_m,
                        color: COLORS[unit.side], fillColor: COLORS[unit.side],
                        weight: style.weight, opacity: style.opacity, lineCap: style.lineCap,
                        dashArray: style.dashPattern.join(" "),
                    });
                    circles.set(unit.id, circle);
                }
                circle.setStyle({ fillOpacity: mode() === "filled" ? style.fillOpacity : 0 });
                if (!layer.hasLayer(circle)) layer.addLayer(circle);
            }
            for (const [side, button] of buttons) {
                const members = entries.filter(({ unit }) => unit.side === side);
                const count = members.filter(enabled).length;
                button.disabled = members.length === 0;
                button.setAttribute("aria-pressed", count === 0 ? "false" : count === members.length ? "true" : "mixed");
            }
        }
        function changed() { redraw(); options.onChange?.(); }
        for (const entry of entries) {
            const click = (event) => {
                if (options.canToggle?.() === false) return;
                if (event.originalEvent) L.DomEvent.stop(event.originalEvent);
                const value = !enabled(entry);
                if (value === sides[entry.unit.side]) overrides.delete(entry.unit.id);
                else overrides.set(entry.unit.id, value);
                changed();
            };
            const added = () => entry.marker.getElement()?.setAttribute("aria-pressed", String(enabled(entry)));
            const contextmenu = (event) => {
                if (!options.onLOSMenu || options.canToggle?.() === false || !options.isVisible(entry.unit)) return;
                if (event.originalEvent) L.DomEvent.stop(event.originalEvent);
                entry.marker.closeTooltip();
                const at = event.originalEvent ? map.mouseEventToContainerPoint(event.originalEvent)
                    : map.latLngToContainerPoint(entry.marker.getLatLng());
                options.onLOSMenu(losId(entry.unit), at);
            };
            entry.marker.on("click", click).on("add", added).on("contextmenu", contextmenu);
            listeners.set(entry.marker, { click, add: added, contextmenu });
        }
        return {
            redraw,
            getLosRings: () => entries.map(({ unit }) => ({
                id: losId(unit), label: unit.label,
                // Campaign positions remain in kilometres even when a spider
                // temporarily moves the marker to separate overlapping units.
                center: unit.position.map((km) => km * 1000 * FEET_PER_METER),
                radius_ft: unit.threat_radius_m * FEET_PER_METER,
                visible: options.isVisible(unit), markerMenu: true,
            })),
            addButtons(container, labels) {
                for (const [side, title] of labels) {
                    const button = global.MapControls.button(`${title} SAM circles`, side, () => {
                        const members = entries.filter(({ unit }) => unit.side === side);
                        sides[side] = !members.every(enabled);
                        for (const { unit } of members) overrides.delete(unit.id);
                        changed();
                    });
                    button.dataset.samCircles = side;
                    button.style.color = COLORS[side];
                    buttons.set(side, button);
                    container.append(button);
                }
                redraw();
            },
            snapshot: () => ({ scope, sides: { ...sides }, units: Object.fromEntries(overrides) }),
            restore(saved) {
                if (!saved || typeof saved !== "object") return;
                for (const side of Object.keys(sides)) {
                    if (typeof saved.sides?.[side] === "boolean") sides[side] = saved.sides[side];
                }
                overrides.clear();
                if (saved.scope === scope) {
                    for (const { unit } of entries) {
                        if (typeof saved.units?.[unit.id] === "boolean") overrides.set(unit.id, saved.units[unit.id]);
                    }
                }
                redraw();
            },
            drawCanvas(ctx) {
                if (mode() === "none") return;
                for (const entry of entries) {
                    if (!enabled(entry) || !options.isVisible(entry.unit)) continue;
                    const circle = circles.get(entry.unit.id);
                    if (!circle || !layer.hasLayer(circle)) continue;
                    // Use the displayed circle bounds, including the map projection.
                    const bounds = circle.getBounds();
                    const a = map.latLngToContainerPoint(bounds.getNorthWest());
                    const b = map.latLngToContainerPoint(bounds.getSouthEast());
                    ctx.save();
                    ctx.beginPath();
                    ctx.ellipse((a.x + b.x) / 2, (a.y + b.y) / 2, Math.abs(b.x - a.x) / 2,
                        Math.abs(b.y - a.y) / 2, 0, 0, 2 * Math.PI);
                    ctx.fillStyle = ctx.strokeStyle = COLORS[entry.unit.side];
                    if (mode() === "filled") {
                        ctx.globalAlpha = style.fillOpacity;
                        ctx.fill();
                    }
                    ctx.globalAlpha = style.opacity;
                    ctx.lineWidth = style.weight;
                    ctx.lineCap = style.lineCap;
                    ctx.setLineDash(style.dashPattern);
                    ctx.stroke();
                    ctx.restore();
                }
            },
            destroy() {
                for (const [marker, events] of listeners) {
                    marker.off(events);
                    marker.getElement()?.removeAttribute("aria-pressed");
                }
                layer.clearLayers();
                layer.remove();
            },
        };
    }
    global.BriefingMapUnitThreats = { create };
})(window);
