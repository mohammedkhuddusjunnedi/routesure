/**
 * RouteSure Frontend Controller
 * Handles sideways-sliding page transitions on scroll/CTA,
 * stops + Mangaluru landmarks autocomplete, GPS / Map-Pin selection,
 * door-to-door A* search, and expandable journey cards.
 */

const state = {
  currentView: "landing", // "landing" | "planner"
  stops: [],
  places: [],
  allItems: [],
  stopsById: new Map(),
  routes: [],
  selectedSourceId: null,
  selectedDestId: null,
  sourceCoords: null, // { lat, lng } for map pin or GPS
  destCoords: null,   // { lat, lng } for map pin
  lastResponse: null,
  selectedJourneyIdx: 0,
  expandedJourneyIds: new Set(),
};

document.addEventListener("DOMContentLoaded", async () => {
  initSidewaysNavigation();
  initMobileNav();
  initTimePresets();
  initSearchForm();
  initRouteSureMap();
  await loadNetworkData();
});

function switchView(viewName) {
  const track = document.getElementById("horizontal-track");
  const sideDrawer = document.getElementById("side-nav-drawer");
  const navBtns = document.querySelectorAll(".nav-view-btn");

  state.currentView = viewName;
  if (viewName === "planner") {
    track.classList.add("show-planner");
    sideDrawer.classList.add("open");
    sideDrawer.setAttribute("aria-hidden", "false");
    window.scrollTo({ top: 0, behavior: "smooth" });
    invalidateRouteSureMap();
  } else {
    track.classList.remove("show-planner");
    sideDrawer.classList.remove("open");
    sideDrawer.setAttribute("aria-hidden", "true");
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  navBtns.forEach((b) => {
    b.classList.toggle("active", b.dataset.view === viewName);
  });
}

function initSidewaysNavigation() {
  document.querySelectorAll(".nav-view-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  document.querySelectorAll(".nav-section-link").forEach((link) => {
    link.addEventListener("click", () => {
      if (state.currentView !== "planner") {
        switchView("planner");
      }
    });
  });

  const heroStart = document.getElementById("hero-start-btn");
  if (heroStart) heroStart.addEventListener("click", () => switchView("planner"));

  const scrollCue = document.getElementById("scroll-cue-btn");
  if (scrollCue) scrollCue.addEventListener("click", () => switchView("planner"));

  const backBtn = document.getElementById("back-to-hero-btn");
  if (backBtn) backBtn.addEventListener("click", () => switchView("landing"));

  const brandHome = document.getElementById("nav-brand-home");
  if (brandHome) {
    brandHome.addEventListener("click", (e) => {
      e.preventDefault();
      switchView("landing");
    });
  }

  // Trigger sideways transition when user scrolls down on the landing hero
  let wheelCooldown = false;
  window.addEventListener(
    "wheel",
    (e) => {
      if (state.currentView === "landing" && e.deltaY > 25 && !wheelCooldown) {
        wheelCooldown = true;
        switchView("planner");
        setTimeout(() => {
          wheelCooldown = false;
        }, 700);
      }
    },
    { passive: true }
  );

  // Touch swipe up (scroll down) on mobile landing hero
  let touchStartY = null;
  const landingEl = document.getElementById("landing-view");
  if (landingEl) {
    landingEl.addEventListener("touchstart", (e) => {
      touchStartY = e.touches[0].clientY;
    }, { passive: true });
    landingEl.addEventListener("touchend", (e) => {
      if (touchStartY !== null && state.currentView === "landing") {
        const diff = touchStartY - e.changedTouches[0].clientY;
        if (diff > 45) switchView("planner");
      }
      touchStartY = null;
    }, { passive: true });
  }
}

function initMobileNav() {
  const toggleBtn = document.getElementById("nav-toggle");
  const navLinks = document.getElementById("nav-links");
  if (!toggleBtn || !navLinks) return;

  toggleBtn.addEventListener("click", () => {
    const isOpen = navLinks.classList.toggle("open");
    toggleBtn.setAttribute("aria-expanded", String(isOpen));
  });

  navLinks.querySelectorAll("a, button").forEach((item) => {
    item.addEventListener("click", () => {
      navLinks.classList.remove("open");
      toggleBtn.setAttribute("aria-expanded", "false");
    });
  });
}

function initTimePresets() {
  const timeInput = document.getElementById("arrival-time-input");
  document.querySelectorAll(".preset-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      timeInput.value = chip.dataset.time;
    });
  });
}

async function loadNetworkData() {
  try {
    const [stopsRes, routesRes] = await Promise.all([
      fetch("/api/stops"),
      fetch("/api/routes"),
    ]);
    const stopsPayload = await stopsRes.json();
    const routesPayload = await routesRes.json();

    state.stops = stopsPayload.stops || [];
    state.places = stopsPayload.places || [];
    state.stopsById.clear();
    state.stops.forEach((s) => state.stopsById.set(s.stop_id, s));

    // Combined searchable catalog: Landmarks + Bus Stops
    state.allItems = [
      ...state.places.map((p) => ({
        id: p.place_id,
        name: p.name,
        tag: p.category || "Place",
        aliases: p.aliases || [],
        kind: "place",
        is_hub: true,
      })),
      ...state.stops.map((s) => ({
        id: s.stop_id,
        name: s.name,
        tag: `Rte ${(s.routes_served || []).join(", ")}`,
        aliases: s.aliases || [],
        kind: "stop",
        is_hub: s.is_hub,
      })),
    ];

    state.routes = routesPayload.routes || [];

    const countTag = document.getElementById("dataset-count-tag");
    if (countTag) {
      countTag.textContent = `${state.stops.length} Stops • ${state.places.length} Landmarks • ${state.routes.length} Routes (Demo)`;
    }

    setupAutocomplete("source-input", "source-autocomplete", "source");
    setupAutocomplete("destination-input", "destination-autocomplete", "destination");
    renderNetworkOverviewOnMap(state.stops);
    renderRoutesOverview(state.routes);
  } catch (err) {
    console.error("Failed to load transit network:", err);
    showSearchError("Unable to load Mangaluru stop dataset from backend.");
  }
}

function renderRoutesOverview(routes) {
  const container = document.getElementById("routes-overview-grid");
  if (!container) return;

  container.innerHTML = "";
  routes.forEach((route) => {
    const card = document.createElement("button");
    card.type = "button";
    card.className = "route-mini-item";
    card.style.textAlign = "left";
    card.style.cursor = "pointer";
    card.innerHTML = `
      <div><strong>Route ${escapeHtml(route.route_no)}</strong> &middot; ~${route.frequency_minutes}m freq</div>
      <div style="color: var(--text-dark); font-weight:600; margin-top:2px;">
        ${escapeHtml(route.source)} &harr; ${escapeHtml(route.destination)}
      </div>
      <div style="color: var(--text-muted); font-size:0.75rem; margin-top:2px;">
        ${route.stops_count} stops &bull; ~${route.total_run_minutes} min end-to-end
      </div>
    `;
    card.addEventListener("click", () => {
      renderRouteCorridorOnMap(route);
      document.getElementById("results-workspace").scrollIntoView({ behavior: "smooth" });
    });
    container.appendChild(card);
  });
}

function setupAutocomplete(inputId, listId, fieldType) {
  const input = document.getElementById(inputId);
  const listEl = document.getElementById(listId);
  if (!input || !listEl) return;

  const renderMatches = (query) => {
    const q = query.trim().toLowerCase();
    let matches = state.allItems;
    if (q) {
      matches = state.allItems.filter((item) => {
        if (item.name.toLowerCase().includes(q)) return true;
        return (item.aliases || []).some((a) => a.toLowerCase().includes(q));
      });
    } else {
      matches = [...state.allItems].sort((a, b) => Number(b.is_hub) - Number(a.is_hub));
    }

    const top = matches.slice(0, 12);
    if (top.length === 0) {
      listEl.innerHTML = `<div class="autocomplete-item" style="color:var(--text-muted); cursor:default;">Press Find My Journey to geocode "${escapeHtml(query)}" in Mangaluru</div>`;
      listEl.classList.remove("hidden");
      return;
    }

    listEl.innerHTML = top
      .map(
        (item) => `
        <div class="autocomplete-item" data-item-id="${item.id}" data-kind="${item.kind}">
          <span>${escapeHtml(item.name)}</span>
          <span class="ac-routes">${escapeHtml(item.tag)}</span>
        </div>
      `
      )
      .join("");
    listEl.classList.remove("hidden");

    listEl.querySelectorAll(".autocomplete-item[data-item-id]").forEach((row) => {
      row.addEventListener("mousedown", (e) => {
        e.preventDefault();
        const found = state.allItems.find((x) => x.id === row.dataset.itemId);
        if (!found) return;
        if (fieldType === "source") {
          state.selectedSourceId = found.kind === "stop" ? found.id : null;
          state.sourceCoords = null;
          input.value = found.name;
        } else {
          state.selectedDestId = found.kind === "stop" ? found.id : null;
          state.destCoords = null;
          input.value = found.name;
        }
        listEl.classList.add("hidden");
      });
    });
  };

  input.addEventListener("focus", () => renderMatches(input.value));
  input.addEventListener("input", () => {
    if (fieldType === "source") {
      state.selectedSourceId = null;
      state.sourceCoords = null;
    } else {
      state.selectedDestId = null;
      state.destCoords = null;
    }
    renderMatches(input.value);
  });
  input.addEventListener("blur", () => {
    setTimeout(() => listEl.classList.add("hidden"), 150);
  });
}

window.setStopFromMap = function (fieldType, stopId) {
  const stop = state.stopsById.get(stopId);
  if (!stop) return;
  if (fieldType === "source") {
    state.selectedSourceId = stop.stop_id;
    state.sourceCoords = null;
    document.getElementById("source-input").value = stop.name;
  } else {
    state.selectedDestId = stop.stop_id;
    state.destCoords = null;
    document.getElementById("destination-input").value = stop.name;
  }
  switchView("planner");
};

window.setPinnedLocationFromMap = function (fieldType, lat, lng) {
  const label = `Pinned Spot (${lat.toFixed(4)}, ${lng.toFixed(4)})`;
  if (fieldType === "source") {
    state.selectedSourceId = null;
    state.sourceCoords = { lat, lng };
    document.getElementById("source-input").value = label;
  } else {
    state.selectedDestId = null;
    state.destCoords = { lat, lng };
    document.getElementById("destination-input").value = label;
  }
};

function initSearchForm() {
  const form = document.getElementById("journey-search-form");
  const swapBtn = document.getElementById("swap-stops-btn");
  const gpsBtn = document.getElementById("use-gps-btn");

  swapBtn.addEventListener("click", () => {
    const srcInput = document.getElementById("source-input");
    const dstInput = document.getElementById("destination-input");
    const tmpVal = srcInput.value;
    const tmpId = state.selectedSourceId;
    const tmpCoords = state.sourceCoords;

    srcInput.value = dstInput.value;
    state.selectedSourceId = state.selectedDestId;
    state.sourceCoords = state.destCoords;

    dstInput.value = tmpVal;
    state.selectedDestId = tmpId;
    state.destCoords = tmpCoords;
  });

  if (gpsBtn) {
    gpsBtn.addEventListener("click", () => {
      if (!navigator.geolocation) {
        showSearchError("Geolocation is not supported by your browser.");
        return;
      }
      gpsBtn.disabled = true;
      gpsBtn.textContent = "Locating...";
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          state.selectedSourceId = null;
          state.sourceCoords = {
            lat: pos.coords.latitude,
            lng: pos.coords.longitude,
          };
          document.getElementById("source-input").value = "My Current Location";
          gpsBtn.disabled = false;
          gpsBtn.textContent = "Use My Location";
        },
        () => {
          showSearchError("Unable to read GPS location. Type a stop or click on the map.");
          gpsBtn.disabled = false;
          gpsBtn.textContent = "Use My Location";
        },
        { enableHighAccuracy: true, timeout: 6000 }
      );
    });
  }

  document.querySelectorAll(".demo-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      document.getElementById("source-input").value = chip.dataset.src;
      document.getElementById("destination-input").value = chip.dataset.dst;
      document.getElementById("arrival-time-input").value = chip.dataset.time;
      state.selectedSourceId = null;
      state.selectedDestId = null;
      state.sourceCoords = null;
      state.destCoords = null;
      executeJourneySearch();
    });
  });

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    executeJourneySearch();
  });
}

function showSearchError(msg) {
  const el = document.getElementById("search-error");
  if (!el) return;
  if (!msg) {
    el.textContent = "";
    el.classList.add("hidden");
  } else {
    el.textContent = msg;
    el.classList.remove("hidden");
  }
}

async function executeJourneySearch() {
  showSearchError("");
  const srcVal = state.selectedSourceId || document.getElementById("source-input").value.trim();
  const dstVal = state.selectedDestId || document.getElementById("destination-input").value.trim();
  const arrTime = document.getElementById("arrival-time-input").value.trim();

  if (!srcVal || !dstVal || !arrTime) {
    showSearchError("Please choose a starting location, destination, and required arrival time.");
    return;
  }

  const btn = document.getElementById("find-journey-btn");
  btn.disabled = true;
  btn.textContent = "Calculating A* Journeys...";

  try {
    const payload = {
      source: srcVal,
      destination: dstVal,
      required_arrival_time: arrTime,
      source_lat: state.sourceCoords ? state.sourceCoords.lat : null,
      source_lng: state.sourceCoords ? state.sourceCoords.lng : null,
      dest_lat: state.destCoords ? state.destCoords.lat : null,
      dest_lng: state.destCoords ? state.destCoords.lng : null,
    };

    const res = await fetch("/api/plan-journey", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    const data = await res.json();
    if (!res.ok) {
      showSearchError(data.detail || "Could not find journeys for the selected locations.");
      return;
    }

    state.lastResponse = data;
    state.selectedJourneyIdx = 0;
    state.expandedJourneyIds = new Set([1]);

    if (data.source) {
      state.selectedSourceId = data.source.stop_id || null;
      document.getElementById("source-input").value = data.source.name;
    }
    if (data.destination) {
      state.selectedDestId = data.destination.stop_id || null;
      document.getElementById("destination-input").value = data.destination.name;
    }

    renderJourneyResults(data);
    document.getElementById("results-workspace").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (err) {
    console.error("Search failed:", err);
    showSearchError("Network error while contacting RouteSure planner API.");
  } finally {
    btn.disabled = false;
    btn.innerHTML = "Find My Journey &rarr;";
  }
}

function renderJourneyResults(data) {
  const titleEl = document.getElementById("results-summary-title");
  const subEl = document.getElementById("results-summary-sub");
  const pillsEl = document.getElementById("search-telemetry-pills");
  const listEl = document.getElementById("journey-results-list");

  const journeys = data.journeys || [];
  const meta = data.search_metadata || {};

  titleEl.textContent = `${data.source.name} → ${data.destination.name}`;
  subEl.textContent = `Target arrival by ${data.required_arrival_time} • ${journeys.length} door-to-door option${journeys.length === 1 ? "" : "s"}`;

  pillsEl.innerHTML = `
    <span class="meta-pill">A* Explored: ${meta.nodes_explored ?? 0} states</span>
    <span class="meta-pill">Graph: ${meta.graph_stops_count ?? 0} stops / ${meta.graph_edges_count ?? 0} edges</span>
    <span class="meta-pill">Demo Schedule</span>
  `;

  if (journeys.length === 0) {
    listEl.innerHTML = `
      <div class="empty-results-card">
        <h3>No Connected Bus Journey Found</h3>
        <p>No scheduled connection was found between these locations before ${escapeHtml(data.required_arrival_time)} in the demonstration dataset. Try an earlier/later arrival time or nearby hub.</p>
      </div>
    `;
    return;
  }

  listEl.innerHTML = "";
  journeys.forEach((journey, idx) => {
    const isSelected = idx === state.selectedJourneyIdx;
    const isExpanded = state.expandedJourneyIds.has(journey.option_id);
    const rel = journey.reliability;

    const card = document.createElement("article");
    card.className = [
      "journey-card",
      journey.is_recommended ? "recommended" : "",
      isSelected ? "selected" : "",
    ]
      .filter(Boolean)
      .join(" ");

    const transferNames =
      journey.transfer_locations && journey.transfer_locations.length > 0
        ? journey.transfer_locations.map((t) => `${t.stop_name} (${t.wait_minutes}m wait)`).join(", ")
        : "None (Direct)";

    const bufferLabel =
      journey.arrival_buffer_minutes >= 0
        ? `${journey.arrival_buffer_minutes} min early`
        : `${Math.abs(journey.arrival_buffer_minutes)} min late`;

    const routeChainHtml = journey.segments
      .map((seg) => {
        if (seg.type === "bus") return `<span class="route-pill">Bus ${escapeHtml(seg.route_no)}</span>`;
        if (seg.type === "auto") return `<span class="auto-pill">Auto ${seg.distance_km} km</span>`;
        return `<span class="walk-pill">Walk ${seg.walk_distance_m} m</span>`;
      })
      .join(`<span style="color:var(--text-muted); font-weight:700;">&rarr;</span>`);

    const narrativeHtml = (journey.narrative_steps || [])
      .map((step) => `<li>${escapeHtml(step)}</li>`)
      .join("");

    const segmentsHtml = journey.segments
      .map((seg) => {
        if (seg.type === "bus") {
          return `
            <div class="segment-step">
              <div class="segment-badge bus">${escapeHtml(seg.route_no)}</div>
              <div class="segment-info">
                <div class="segment-title">${escapeHtml(seg.from_stop)} &rarr; ${escapeHtml(seg.to_stop)}</div>
                <div class="segment-sub">
                  Depart <strong>${seg.departure_time}</strong> &bull; Arrive <strong>${seg.arrival_time}</strong>
                  (${seg.duration_minutes} min, ${seg.stops_count} stops) &bull; ${escapeHtml(seg.direction_label)}
                </div>
              </div>
            </div>
          `;
        }
        if (seg.type === "auto") {
          return `
            <div class="segment-step">
              <div class="segment-badge auto">AUTO</div>
              <div class="segment-info">
                <div class="segment-title">Auto-Rickshaw: ${escapeHtml(seg.from_stop)} &rarr; ${escapeHtml(seg.to_stop)}</div>
                <div class="segment-sub">
                  ${seg.distance_km} km (&sim;${seg.duration_minutes} min) &bull; ${seg.departure_time} &ndash; ${seg.arrival_time}
                </div>
              </div>
            </div>
          `;
        }
        return `
          <div class="segment-step">
            <div class="segment-badge walk">WALK</div>
            <div class="segment-info">
              <div class="segment-title">Walk: ${escapeHtml(seg.from_stop)} &rarr; ${escapeHtml(seg.to_stop)}</div>
              <div class="segment-sub">
                ${seg.walk_distance_m} m (&sim;${seg.duration_minutes} min) &bull; ${seg.departure_time} &ndash; ${seg.arrival_time}
              </div>
            </div>
          </div>
        `;
      })
      .join("");

    const factorsHtml = (rel.factors || [])
      .map(
        (f) =>
          `<div class="factor-row"><strong>${escapeHtml(f.label)}:</strong> ${escapeHtml(f.detail)}</div>`
      )
      .join("");

    card.innerHTML = `
      ${journey.is_recommended ? `<div class="recommended-ribbon">Recommended Journey</div>` : ""}

      <div class="journey-top-row">
        <div class="journey-times">
          <span class="time-big">${journey.departure_time}</span>
          <span class="time-arrow">&rarr;</span>
          <span class="time-big">${journey.expected_arrival_time}</span>
          <span class="duration-badge">(${journey.total_duration_minutes} min total &bull; ${bufferLabel})</span>
        </div>
        <span class="reliability-badge ${rel.tier}">
          ${escapeHtml(rel.label)}
        </span>
      </div>

      <div class="route-chain">${routeChainHtml}</div>

      <div class="narrative-box">
        <div class="narrative-title">How to get there</div>
        <ol class="narrative-list">${narrativeHtml}</ol>
      </div>

      <div class="journey-metrics-grid">
        <div class="metric-cell">
          <span class="metric-label">Boarding Stop</span>
          <span class="metric-val">${escapeHtml(journey.boarding_point)}</span>
        </div>
        <div class="metric-cell">
          <span class="metric-label">Transfers</span>
          <span class="metric-val">${journey.transfers_count === 0 ? "Direct (0)" : journey.transfers_count}</span>
        </div>
        <div class="metric-cell">
          <span class="metric-label">Transfer Locations</span>
          <span class="metric-val">${escapeHtml(transferNames)}</span>
        </div>
        <div class="metric-cell">
          <span class="metric-label">Waiting Time</span>
          <span class="metric-val">${journey.waiting_time_minutes} min</span>
        </div>
        <div class="metric-cell">
          <span class="metric-label">Walking Distance</span>
          <span class="metric-val">${journey.walking_distance_m} m</span>
        </div>
        <div class="metric-cell">
          <span class="metric-label">Sched. / Delay Risk</span>
          <span class="metric-val">${journey.scheduled_arrival_time} (+${rel.assumed_delay_minutes}m est.)</span>
        </div>
      </div>

      <div class="reliability-reason">
        <strong>Why ${escapeHtml(rel.label)}:</strong> ${escapeHtml(rel.explanation)}
      </div>

      <div class="journey-card-actions">
        <button type="button" class="btn-outline toggle-segments-btn">
          ${isExpanded ? "Hide Segment Details ▲" : "View Segment Details ▼"}
        </button>
        <button type="button" class="btn-map-focus focus-map-btn">
          ${isSelected ? "Shown on Map ✓" : "Show on Map"}
        </button>
      </div>

      <div class="segments-panel ${isExpanded ? "" : "hidden"}">
        <div style="font-size:0.82rem; font-weight:700; margin-bottom:0.5rem; color:var(--text-deep);">
          Step-by-Step Journey Segments
        </div>
        ${segmentsHtml}
        <div style="font-size:0.8rem; font-weight:700; margin-top:0.75rem; color:var(--text-deep);">
          Reliability Factor Breakdown
        </div>
        <div class="reliability-factors-list">${factorsHtml}</div>
        <div style="font-size:0.74rem; color:var(--text-muted); margin-top:0.5rem;">
          ${escapeHtml(rel.disclaimer)}
        </div>
      </div>
    `;

    card.querySelector(".toggle-segments-btn").addEventListener("click", (ev) => {
      ev.stopPropagation();
      if (state.expandedJourneyIds.has(journey.option_id)) {
        state.expandedJourneyIds.delete(journey.option_id);
      } else {
        state.expandedJourneyIds.add(journey.option_id);
      }
      renderJourneyResults(state.lastResponse);
    });

    card.querySelector(".focus-map-btn").addEventListener("click", (ev) => {
      ev.stopPropagation();
      state.selectedJourneyIdx = idx;
      renderJourneyResults(state.lastResponse);
    });

    card.addEventListener("click", () => {
      state.selectedJourneyIdx = idx;
      renderJourneyResults(state.lastResponse);
    });

    listEl.appendChild(card);
  });

  const activeJourney = journeys[state.selectedJourneyIdx] || journeys[0];
  renderJourneyOnMap(activeJourney, data.source, data.destination);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}
