/* Grouping and click-to-spider behavior follow frag_helper/web/frag_map.js.
 * Leaflet.markercluster is bundled separately under the MIT license.
 */
(function (global) {
    "use strict";
    function create(map, L, { entries, drawing }) {
        const byMarker = new Map(entries.map((entry) => [entry.marker, entry]));
        const legPane = map.getPane("mapUnitSpiderLegs") || map.createPane("mapUnitSpiderLegs");
        legPane.style.zIndex = 500;
        legPane.style.pointerEvents = "none";
        const legStyle = { weight: 1.5, color: "#ffffff", opacity: 0.72,
            pane: "mapUnitSpiderLegs", interactive: false, className: "map-unit-spider-leg" };
        let spider = null;
        function representative(cluster) {
            const markers = cluster.getAllChildMarkers();
            return markers.find((marker) => byMarker.get(marker).unit.category === "airfield")
                || markers.find((marker) => ["battalion", "task_force"].includes(byMarker.get(marker).unit.category))
                || markers[0];
        }
        const group = L.markerClusterGroup({
            maxClusterRadius: 20,
            showCoverageOnHover: false,
            zoomToBoundsOnClick: false,
            spiderfyOnMaxZoom: false,
            animate: false,
            spiderfyDistanceMultiplier: 1.2,
            spiderLegPolylineOptions: legStyle,
            iconCreateFunction(cluster) {
                const icon = representative(cluster).options.icon.options;
                cluster.options.title = `Units: ${cluster.getChildCount()}`;
                return L.divIcon({
                    html: icon.html + `<span class="map-unit-cluster-count">${cluster.getChildCount()}</span>`,
                    className: "map-unit-marker map-unit-cluster",
                    iconSize: icon.iconSize, iconAnchor: icon.iconAnchor,
                });
            },
        }).addTo(map);
        group.on("spiderfied", (event) => { spider = event; });
        group.on("unspiderfied", () => { spider = null; });
        group.on("clusterclick", (event) => {
            if (event.originalEvent) L.DomEvent.stop(event.originalEvent);
            event.layer.spiderfy();
        });
        function collapse() { group.unspiderfy(); }
        map.on("movestart resize", collapse);

        function drawLayer(ctx, layer) {
            const clustered = layer instanceof L.MarkerCluster;
            const marker = clustered ? representative(layer) : layer;
            const entry = byMarker.get(marker);
            if (!entry) return;
            const point = map.latLngToContainerPoint(layer.getLatLng());
            const end = entry.motionVector ? point.add(entry.motionVector) : point;
            if (Math.max(point.x, end.x) < -32 || Math.max(point.y, end.y) < -32
                || Math.min(point.x, end.x) > map.getSize().x + 32
                || Math.min(point.y, end.y) > map.getSize().y + 32) return;
            drawing.draw(ctx, { kind: "symbol", symbol: entry.symbol, side: entry.unit.side,
                motionVector: entry.motionVector,
                runways: entry.runways, label: "" }, [point], point);
            if (!clustered) return;
            const count = String(layer.getChildCount());
            ctx.save();
            ctx.font = "700 10px system-ui, sans-serif";
            const width = Math.max(14, ctx.measureText(count).width + 8);
            const left = point.x + 20 - width, top = point.y + 6;
            ctx.fillStyle = "#111";
            ctx.fillRect(left, top, width, 14);
            ctx.strokeStyle = "#fff";
            ctx.lineWidth = 1;
            ctx.strokeRect(left + 0.5, top + 0.5, width - 1, 13);
            ctx.fillStyle = "#fff";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText(count, left + width / 2, top + 7);
            ctx.restore();
        }
        return {
            refreshIcons(markers) { group.refreshClusters(markers); },
            setVisible(visibleEntries) {
                collapse();
                const wanted = new Set(visibleEntries.map((entry) => entry.marker));
                group.removeLayers(group.getLayers().filter((marker) => !wanted.has(marker)));
                group.addLayers([...wanted].filter((marker) => !group.hasLayer(marker)));
            },
            drawCanvas(ctx) {
                if (spider) {
                    const center = map.latLngToContainerPoint(spider.cluster.getLatLng());
                    ctx.save();
                    ctx.strokeStyle = legStyle.color;
                    ctx.lineWidth = legStyle.weight;
                    ctx.globalAlpha = legStyle.opacity;
                    for (const marker of spider.markers) {
                        const point = map.latLngToContainerPoint(marker.getLatLng());
                        ctx.beginPath(); ctx.moveTo(center.x, center.y); ctx.lineTo(point.x, point.y); ctx.stroke();
                    }
                    ctx.globalAlpha = 0.3;
                    drawLayer(ctx, spider.cluster);
                    ctx.restore();
                }
                const parents = new Set(group.getLayers().map((marker) => group.getVisibleParent(marker)).filter(Boolean));
                for (const layer of parents) drawLayer(ctx, layer);
            },
            destroy() {
                collapse();
                map.off("movestart resize", collapse);
                group.clearLayers();
                group.remove();
            },
        };
    }
    global.BriefingMapUnitClusters = { create };
})(window);
