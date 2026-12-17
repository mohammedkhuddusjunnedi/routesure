/**
 * RouteSure Interactive Map Module
 * Uses Leaflet.js + OpenStreetMap with Forest Green & Warm Cream styling.
 * Clearly distinguishes Bus Stops (circles) and Landmarks (lime diamonds).
 */

const MANGALURU_CENTER = [12.885, 74.855];

let rsMap = null;
let stopsLayer = null;
let journeyLayer = null;
const osrmRouteCache = new Map();

async function fetchRoadGeometry(pts, profile = "driving") {
  if (!pts || pts.length < 2) return pts;
  const cacheKey = profile + ":" + pts.map((p) => `${p[0].toFixed(4)},${p[1].toFixed(4)}`).join("|");
  if (osrmRouteCache.has(cacheKey)) {
    return osrmRouteCache.get(cacheKey);
  }
  try {
    const coordsStr = pts.map((p) => `${p[1]},${p[0]}`).join(";");
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 2500);
    const res = await fetch(
      `https://router.project-osrm.org/route/v1/${profile}/${coordsStr}?overview=full&geometries=geojson`,
      { signal: controller.signal }
    );
    clearTimeout(timer);
    if (!res.ok) throw new Error("OSRM unavailable");
    const data = await res.json();
    const geom = data.routes?.[0]?.geometry?.coordinates;
    if (Array.isArray(geom) && geom.length >= 2) {
      const latlngs = geom.map(([lng, lat]) => [lat, lng]);
      osrmRouteCache.set(cacheKey, latlngs);
      return latlngs;
    }
  } catch {
    // Fallback to schematic stop-to-stop polyline
  }
  return pts;
}

function initRouteSureMap() {
  const mapEl = document.getElementById("map");
  if (!mapEl || rsMap) return;

  rsMap = L.map("map", { zoomControl: true }).setView(MANGALURU_CENTER, 12);

  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution: "&copy; <a href='https://www.openstreetmap.org/'>OpenStreetMap</a> contributors",
  }).addTo(rsMap);

  stopsLayer = L.layerGroup().addTo(rsMap);
  journeyLayer = L.layerGroup().addTo(rsMap);

  rsMap.on("click", (e) => {
    const lat = Number(e.latlng.lat.toFixed(5));
    const lng = Number(e.latlng.lng.toFixed(5));
    L.popup()
      .setLatLng(e.latlng)
      .setContent(`
        <div style="font-family: Inter, sans-serif; min-width:170px;">
          <strong style="color:#202522;">Map Pin (${lat}, ${lng})</strong><br/>
          <div style="margin-top:6px; display:flex; gap:6px;">
            <button type="button" onclick="window.setPinnedLocationFromMap('source', ${lat}, ${lng})"
              style="padding:4px 8px; font-size:11px; font-weight:600; border:1px solid #183D32; border-radius:6px; background:#183D32; color:#FFFFFF; cursor:pointer;">
              Set Source
            </button>
            <button type="button" onclick="window.setPinnedLocationFromMap('destination', ${lat}, ${lng})"
              style="padding:4px 8px; font-size:11px; font-weight:600; border:1px solid #183D32; border-radius:6px; background:#D7E7A5; color:#183D32; cursor:pointer;">
              Set Dest
            </button>
          </div>
        </div>
      `)
      .openOn(rsMap);
  });

  setTimeout(() => rsMap.invalidateSize(), 150);
}

function invalidateRouteSureMap() {
  if (rsMap) {
    setTimeout(() => rsMap.invalidateSize(), 150);
  }
}

/**
 * Render bus stops (sage/forest circles) and landmarks (lime diamonds) on the map.
 */
function renderNetworkOverviewOnMap(stops, places = []) {
  initRouteSureMap();
  if (!rsMap || !stopsLayer || !journeyLayer) return;

  stopsLayer.clearLayers();
  journeyLayer.clearLayers();

  const bounds = [];

  (stops || []).forEach((stop) => {
    if (typeof stop.lat !== "number" || typeof stop.lng !== "number") return;
    bounds.push([stop.lat, stop.lng]);

    const marker = L.circleMarker([stop.lat, stop.lng], {
      radius: stop.is_hub ? 6 : 4.5,
      fillColor: stop.is_hub ? "#FF6B00" : "#FFAA00",
      color: "#FFFFFF",
      weight: 1.5,
      fillOpacity: 0.92,
    }).addTo(stopsLayer);

    const routesText = (stop.routes_served || []).join(", ");
    marker.bindPopup(`
      <div style="font-family: Inter, sans-serif; min-width: 175px;">
        <div style="font-size:10px; font-weight:700; text-transform:uppercase; color:#777D77;">Bus Stop</div>
        <strong style="color:#202522;">${stop.name}</strong><br/>
        <span style="font-size:12px; color:#777D77;">Routes: ${routesText || "N/A"}</span>
        <div style="margin-top:6px; display:flex; gap:6px;">
          <button type="button" onclick="window.setStopFromMap('source', '${stop.stop_id}')"
            style="padding:3px 8px; font-size:11px; font-weight:600; border:none; border-radius:6px; background:#183D32; color:#FFFFFF; cursor:pointer;">
            Set Source
          </button>
          <button type="button" onclick="window.setStopFromMap('destination', '${stop.stop_id}')"
            style="padding:3px 8px; font-size:11px; font-weight:600; border:1px solid #183D32; border-radius:6px; background:#D7E7A5; color:#183D32; cursor:pointer;">
            Set Dest
          </button>
        </div>
      </div>
    `);
  });

  // Distinct diamond markers for Mangaluru landmarks
  (places || []).forEach((place) => {
    if (typeof place.lat !== "number" || typeof place.lng !== "number") return;
    bounds.push([place.lat, place.lng]);

    const icon = L.divIcon({
      className: "landmark-div-icon",
      html: `<span style="display:block;width:11px;height:11px;background:#FFE8B8;border:1.5px solid #FF6B00;transform:rotate(45deg);box-shadow:0 1px 3px rgba(0,0,0,0.2);"></span>`,
      iconSize: [12, 12],
      iconAnchor: [6, 6],
    });

    const marker = L.marker([place.lat, place.lng], { icon }).addTo(stopsLayer);
    marker.bindPopup(`
      <div style="font-family: Inter, sans-serif; min-width: 175px;">
        <div style="font-size:10px; font-weight:700; text-transform:uppercase; color:#183D32;">Landmark &bull; ${place.category || "Place"}</div>
        <strong style="color:#202522;">${place.name}</strong>
        <div style="margin-top:6px; display:flex; gap:6px;">
          <button type="button" onclick="window.setPlaceFromMap('source', '${place.place_id}')"
            style="padding:3px 8px; font-size:11px; font-weight:600; border:none; border-radius:6px; background:#183D32; color:#FFFFFF; cursor:pointer;">
            Set Source
          </button>
          <button type="button" onclick="window.setPlaceFromMap('destination', '${place.place_id}')"
            style="padding:3px 8px; font-size:11px; font-weight:600; border:1px solid #183D32; border-radius:6px; background:#D7E7A5; color:#183D32; cursor:pointer;">
            Set Dest
          </button>
        </div>
      </div>
    `);
  });

  if (bounds.length > 0) {
    rsMap.fitBounds(bounds, { padding: [24, 24] });
  }
}

function renderRouteCorridorOnMap(route) {
  initRouteSureMap();
  if (!rsMap || !journeyLayer || !stopsLayer) return;

  stopsLayer.clearLayers();
  journeyLayer.clearLayers();

  const latlngs = route.stops.map((s) => [s.lat, s.lng]);
  L.polyline(latlngs, {
    color: "#FF6B00",
    weight: 4,
    opacity: 0.9,
  }).addTo(journeyLayer);

  route.stops.forEach((stop, idx) => {
    const isStart = idx === 0;
    const isEnd = idx === route.stops.length - 1;
    L.circleMarker([stop.lat, stop.lng], {
      radius: isStart || isEnd ? 8 : 5,
      fillColor: isStart ? "#FF6B00" : isEnd ? "#202522" : "#FFAA00",
      color: isEnd ? "#FFE8B8" : "#FFFFFF",
      weight: 2,
      fillOpacity: 0.95,
    })
      .addTo(journeyLayer)
      .bindPopup(`<strong>${stop.stop_name}</strong><br/>Route ${route.route_no} (Stop ${idx + 1}/${route.stops.length})`);
  });

  document.getElementById("map-panel-title").textContent = `Route ${route.route_no}: ${route.source} ↔ ${route.destination}`;
  document.getElementById("map-panel-subtitle").textContent = `Schematic corridor (${route.stops.length} stops, ~${route.frequency_minutes} min demo frequency)`;

  if (latlngs.length > 0) {
    rsMap.fitBounds(latlngs, { padding: [28, 28] });
  }
}

function renderJourneyOnMap(journey, sourceMeta, destMeta) {
  initRouteSureMap();
  if (!rsMap || !journeyLayer || !stopsLayer) return;

  stopsLayer.clearLayers();
  journeyLayer.clearLayers();

  const allBounds = [];
  const segmentColors = ["#FF6B00", "#0284C7", "#9333EA", "#8A5A00"];
  let busColorIdx = 0;

  journey.segments.forEach((seg) => {
    const pts = (seg.path_stops || []).map((s) => [s.lat, s.lng]);
    if (pts.length < 2) return;
    pts.forEach((p) => allBounds.push(p));

    if (seg.type === "walk") {
      L.polyline(pts, {
        color: "#777D77",
        weight: 3.5,
        dashArray: "6 7",
        opacity: 0.9,
      })
        .addTo(journeyLayer)
        .bindPopup(`<strong>Walk</strong><br/>${seg.from_stop} → ${seg.to_stop} (${seg.walk_distance_m} m, ${seg.duration_minutes} min)`);
    } else if (seg.type === "auto") {
      const autoLine = L.polyline(pts, {
        color: "#8A5A00",
        weight: 4,
        dashArray: "10 6",
        opacity: 0.95,
      })
        .addTo(journeyLayer)
        .bindPopup(`<strong>Auto-Rickshaw</strong><br/>${seg.from_stop} → ${seg.to_stop} (${seg.distance_km} km, ~${seg.duration_minutes} min)`);
      fetchRoadGeometry(pts, "driving").then((roadPts) => {
        if (journeyLayer.hasLayer(autoLine)) autoLine.setLatLngs(roadPts);
      });
    } else {
      const color = segmentColors[busColorIdx % segmentColors.length];
      busColorIdx += 1;
      const busLine = L.polyline(pts, {
        color,
        weight: 5,
        opacity: 0.92,
      })
        .addTo(journeyLayer)
        .bindPopup(`<strong>Route ${seg.route_no}</strong><br/>${seg.from_stop} → ${seg.to_stop}<br/>${seg.departure_time} – ${seg.arrival_time} (${seg.duration_minutes} min)`);

      fetchRoadGeometry(pts, "driving").then((roadPts) => {
        if (journeyLayer.hasLayer(busLine)) busLine.setLatLngs(roadPts);
      });

      seg.path_stops.slice(1, -1).forEach((stop) => {
        L.circleMarker([stop.lat, stop.lng], {
          radius: 5,
          fillColor: "#A8B8A0",
          color: "#183D32",
          weight: 1.5,
          fillOpacity: 0.95,
        })
          .addTo(journeyLayer)
          .bindPopup(`<strong>${stop.name}</strong><br/>Route ${seg.route_no} stop`);
      });
    }
  });

  (journey.transfer_locations || []).forEach((tx) => {
    allBounds.push([tx.lat, tx.lng]);
    L.circleMarker([tx.lat, tx.lng], {
      radius: 9,
      fillColor: "#8A5A00",
      color: "#FFFFFF",
      weight: 3,
      fillOpacity: 1,
    })
      .addTo(journeyLayer)
      .bindPopup(
        `<strong>Transfer Point: ${tx.stop_name}</strong><br/>Switch Route ${tx.from_route} &rarr; Route ${tx.to_route}<br/>Wait: ${tx.wait_minutes} min`
      );
  });

  if (sourceMeta && typeof sourceMeta.lat === "number") {
    allBounds.push([sourceMeta.lat, sourceMeta.lng]);
    L.circleMarker([sourceMeta.lat, sourceMeta.lng], {
      radius: 10,
      fillColor: "#FF6B00",
      color: "#FFFFFF",
      weight: 3,
      fillOpacity: 1,
    })
      .addTo(journeyLayer)
      .bindPopup(`<strong>Source: ${sourceMeta.name}</strong><br/>Departs ${journey.departure_time}`)
      .openPopup();
  }

  if (destMeta && typeof destMeta.lat === "number") {
    allBounds.push([destMeta.lat, destMeta.lng]);
    L.circleMarker([destMeta.lat, destMeta.lng], {
      radius: 10,
      fillColor: "#202522",
      color: "#D7E7A5",
      weight: 3,
      fillOpacity: 1,
    })
      .addTo(journeyLayer)
      .bindPopup(`<strong>Destination: ${destMeta.name}</strong><br/>Expected arrival ${journey.expected_arrival_time}`);
  }

  document.getElementById("map-panel-title").textContent = `Option ${journey.option_id}: ${journey.routes_used.join(" → ")}`;
  document.getElementById("map-panel-subtitle").textContent =
    `${sourceMeta.name} → ${destMeta.name} (${journey.transfers_count} transfer${journey.transfers_count === 1 ? "" : "s"}, ${journey.reliability.label})`;

  if (allBounds.length > 0) {
    rsMap.fitBounds(allBounds, { padding: [32, 32] });
  }
  invalidateRouteSureMap();
}
