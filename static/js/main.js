/**
 * Fix My City (Bangladesh Civic Infrastructure Issue Tracker)
 * Full-Stack Client-Side Controller:
 * - Leaflet.js GIS Mapping (Dhaka focus & Ward jurisdiction routing)
 * - AI-Generated Image & Camera Hardware Verification Pipeline
 * - 1-Click Social Campaign Generator & Clipboard Copy
 * - Instant AJAX Upvoting & Priority Escalation Handling
 * - Theme Switcher (Dark / Light)
 */

let mainMap = null;
let modalMap = null;
let modalMarker = null;
let markersLayerGroup = null;
let currentTileLayer = null;

// Faridpur Zilla, Bangladesh Geocenter & District Bounds
const FARIDPUR_DEFAULT_CENTER = [23.6070, 89.8429];
const FARIDPUR_BOUNDS = [
    [23.15, 89.45], // South-West corner of Faridpur Zilla
    [23.95, 90.25]  // North-East corner of Faridpur Zilla
];

const CATEGORY_COLORS = {
    Pothole: '#ef4444',
    Streetlight: '#f59e0b',
    'Water Leak': '#3b82f6',
    Waterlogging: '#06b6d4',
    Sanitation: '#10b981',
    Footpath: '#8b5cf6',
    Other: '#64748b'
};

document.addEventListener('DOMContentLoaded', () => {
    initThemeManager();
    initSmartNavbar();
    initNavButtonEffects();
    initPromoSlideshow();
    initMainMap();
    initModalMap();
    fetchMapMarkersFromDjango();
    setupPhotoPreviewAndAIVerifier();
    initReportFormHandler();
    initOfflinePwaManager();
});

function isBanglaUI() {
    return (document.documentElement.getAttribute('lang') || 'bn').toLowerCase().startsWith('bn');
}

// Helper for Django CSRF Token
function getCSRFToken() {
    const input = document.querySelector('[name=csrfmiddlewaretoken]');
    if (input && input.value) return input.value;
    const meta = document.querySelector('meta[name="csrf-token"]');
    if (meta && meta.content) return meta.content;
    const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : '';
}

/* ==========================================================================
   1. Theme Manager (Dark / Light / System) & Settings Modal
   ========================================================================== */
window.setAppTheme = function(mode) {
    let effectiveTheme = mode;
    if (mode === 'system') {
        effectiveTheme = (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) ? 'dark' : 'light';
    }
    
    document.documentElement.setAttribute('data-theme', effectiveTheme);
    if (effectiveTheme === 'dark') {
        document.documentElement.classList.add('dark');
    } else {
        document.documentElement.classList.remove('dark');
    }

    localStorage.setItem('fmc_bd_theme_preference', mode);
    localStorage.setItem('fmc_bd_theme', effectiveTheme);

    // Update nav icons
    const sunIcon = document.getElementById('theme-icon-sun');
    const moonIcon = document.getElementById('theme-icon-moon');
    if (effectiveTheme === 'dark') {
        if (sunIcon) sunIcon.style.display = 'none';
        if (moonIcon) moonIcon.style.display = 'inline-block';
    } else {
        if (sunIcon) sunIcon.style.display = 'inline-block';
        if (moonIcon) moonIcon.style.display = 'none';
    }

    // Update Settings Modal Buttons UI
    ['light', 'dark', 'system'].forEach(t => {
        const btn = document.getElementById(`theme-btn-${t}`);
        if (btn) {
            if (t === mode) {
                btn.className = "nav-btn nav-btn-active";
            } else {
                btn.className = "nav-btn";
            }
        }
    });

    const themeLabel = document.getElementById('current-theme-label');
    if (themeLabel) {
        themeLabel.textContent = mode.toUpperCase();
    }
};

function initThemeManager() {
    const savedPref = localStorage.getItem('fmc_bd_theme_preference') || localStorage.getItem('fmc_bd_theme') || 'light';
    window.setAppTheme(savedPref);

    const themeBtn = document.getElementById('theme-toggle-btn');
    if (themeBtn) {
        themeBtn.addEventListener('click', () => {
            const current = document.documentElement.getAttribute('data-theme') || 'light';
            const target = current === 'light' ? 'dark' : 'light';
            window.setAppTheme(target);
        });
    }

    // System mode live watcher
    if (window.matchMedia) {
        window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
            const pref = localStorage.getItem('fmc_bd_theme_preference');
            if (pref === 'system') {
                window.setAppTheme('system');
            }
        });
    }

    // Restore compact mode preference
    if (localStorage.getItem('fmc_compact_mode') === 'true') {
        document.body.classList.add('compact-mode');
        const compactCheckbox = document.getElementById('setting-compact-mode');
        if (compactCheckbox) compactCheckbox.checked = true;
    }
}

window.openSettingsModal = function() {
    const modal = document.getElementById('settings-modal');
    if (modal) modal.classList.remove('hidden');
};

window.closeSettingsModal = function() {
    const modal = document.getElementById('settings-modal');
    if (modal) modal.classList.add('hidden');
};

window.toggleCompactMode = function(enabled) {
    if (enabled) {
        document.body.classList.add('compact-mode');
        localStorage.setItem('fmc_compact_mode', 'true');
    } else {
        document.body.classList.remove('compact-mode');
        localStorage.setItem('fmc_compact_mode', 'false');
    }
};

/* ==========================================================================
   2. Interactive Leaflet GIS Mapping (Dhaka, Bangladesh)
   ========================================================================== */
// Multi-CDN Tile Providers (All 100% Free, Zero-Block, Ultra-Reliable)
function createTileLayer(providerKey) {
    const savedKey = localStorage.getItem('fmc_map_api_key') || '';
    
    switch (providerKey) {
        case 'streets':
            // Esri World Street Map (Akamai CDN - Ultra-fast, zero auth, high availability)
            return L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}', {
                maxZoom: 19,
                attribution: '&copy; Esri &copy; OpenStreetMap'
            });

        case 'voyager':
            // CARTO Voyager (Cloudflare CDN - Clean civic vector style)
            return L.tileLayer('https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png', {
                maxZoom: 19,
                subdomains: 'abcd',
                attribution: '&copy; CARTO &copy; OpenStreetMap'
            });

        case 'hot':
            // Humanitarian OpenStreetMap (Dedicated public civic tiles, zero localhost block)
            return L.tileLayer('https://{s}.tile.openstreetmap.fr/hot/{z}/{x}/{y}.png', {
                maxZoom: 19,
                subdomains: 'abc',
                attribution: '&copy; OpenStreetMap contributors, Humanitarian Team'
            });

        case 'satellite':
            // Esri World Imagery (High-resolution satellite view)
            return L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
                maxZoom: 19,
                attribution: '&copy; Esri World Imagery'
            });

        case 'dark':
            // CARTO Dark Matter (Night / Dark mode theme)
            return L.tileLayer('https://{s}.basemaps.cartocdn.com/rastertiles/dark_all/{z}/{x}/{y}.png', {
                maxZoom: 19,
                subdomains: 'abcd',
                attribution: '&copy; CARTO Dark Matter'
            });

        case 'custom':
            // Mapbox or Stadia if user provided an API key
            if (savedKey.startsWith('pk.')) {
                // Mapbox format
                return L.tileLayer(`https://api.mapbox.com/styles/v1/mapbox/streets-v12/tiles/{z}/{x}/{y}?access_token=${savedKey}`, {
                    maxZoom: 19,
                    tileSize: 512,
                    zoomOffset: -1,
                    attribution: '&copy; Mapbox &copy; OpenStreetMap'
                });
            } else if (savedKey) {
                // Stadia / Generic format
                return L.tileLayer(`https://tiles.stadiamaps.com/tiles/osm_bright/{z}/{x}/{y}.png?api_key=${savedKey}`, {
                    maxZoom: 19,
                    attribution: '&copy; Stadia Maps &copy; OpenStreetMap'
                });
            }
            // Fallback to streets if no key saved
            return createTileLayer('streets');

        default:
            return createTileLayer('streets');
    }
}

let activeLayerKey = localStorage.getItem('fmc_active_tile_provider') || 'streets';

function initMainMap() {
    const mapContainer = document.getElementById('main-map');
    if (!mapContainer) return;

    // Attach current tile layer with auto-fallback error handling
    currentTileLayer = createTileLayer(activeLayerKey);
    attachTileErrorFallback(currentTileLayer, activeLayerKey);

    mainMap = L.map('main-map', {
        center: FARIDPUR_DEFAULT_CENTER,
        zoom: 11,
        minZoom: 10,
        maxZoom: 18,
        maxBounds: FARIDPUR_BOUNDS,
        maxBoundsViscosity: 1.0,
        layers: [currentTileLayer],
        zoomControl: true
    });

    markersLayerGroup = L.layerGroup().addTo(mainMap);

    // Guaranteed aggressive size invalidation to fix Leaflet gray/collapsed container timing
    [100, 300, 600, 1200].forEach(delay => {
        setTimeout(() => {
            if (mainMap) mainMap.invalidateSize();
        }, delay);
    });

    window.addEventListener('resize', () => {
        if (mainMap) mainMap.invalidateSize();
    });

    updateLayerButtonsUI(activeLayerKey);
}

// Automatic graceful fallback if an ISP or firewall blocks a tile CDN
function attachTileErrorFallback(layer, sourceKey) {
    let errorCount = 0;
    layer.on('tileerror', function() {
        errorCount++;
        if (errorCount === 3 && sourceKey !== 'streets') {
            console.warn(`Tile provider '${sourceKey}' encountered errors. Auto-switching to backup Esri Streets.`);
            switchMapLayer('streets');
            const alertBadge = document.getElementById('map-live-coords');
            if (alertBadge) {
                alertBadge.innerHTML = `<span class="text-amber-600">⚡ Auto-switched to Esri backup tiles</span>`;
                setTimeout(() => {
                    alertBadge.textContent = "23.6070°N, 89.8429°E";
                }, 4000);
            }
        }
    });
}

/**
 * 1-Click Map Layer Switcher (Esri Streets, Carto, Humanitarian, Satellite, Dark)
 */
window.switchMapLayer = function(layerKey) {
    if (!mainMap) return;

    if (currentTileLayer) {
        mainMap.removeLayer(currentTileLayer);
    }
    
    activeLayerKey = layerKey;
    localStorage.setItem('fmc_active_tile_provider', layerKey);
    
    currentTileLayer = createTileLayer(layerKey);
    attachTileErrorFallback(currentTileLayer, layerKey);
    mainMap.addLayer(currentTileLayer);

    updateLayerButtonsUI(layerKey);

    setTimeout(() => {
        if (mainMap) mainMap.invalidateSize();
    }, 150);
};

function updateLayerButtonsUI(activeKey) {
    ['streets', 'voyager', 'hot', 'satellite', 'dark', 'custom'].forEach(key => {
        const btn = document.getElementById(`btn-layer-${key}`);
        if (btn) {
            if (key === activeKey) {
                btn.className = 'select-pill is-selected';
            } else {
                btn.className = 'select-pill';
            }
        }
    });
}

/**
 * Modal to configure a custom free API key (Mapbox, Stadia, Geoapify)
 */
window.openMapApiKeyModal = function() {
    const currentKey = localStorage.getItem('fmc_map_api_key') || '';
    const key = prompt("🔑 Enter your Free Mapbox or Stadia Maps API Key:\n\n• For Mapbox: enter 'pk.eyJ...'\n• For Stadia: enter your API key\n• Leave empty to use free built-in Esri/Carto CDNs (Zero key needed!)", currentKey);
    
    if (key !== null) {
        if (key.trim()) {
            localStorage.setItem('fmc_map_api_key', key.trim());
            alert("✓ API Key saved! Switching map to your custom provider.");
            switchMapLayer('custom');
        } else {
            localStorage.removeItem('fmc_map_api_key');
            alert("Using built-in high-speed Esri / Carto CDN (No key required).");
            switchMapLayer('streets');
        }
    }
};

let userLocationMarker = null;
let userAccuracyCircle = null;

/**
 * Requests browser location permission and flies the map to the user's current GPS location.
 */
window.locateUserOnMap = function() {
    const coordsDisplay = document.getElementById('map-live-coords');
    if (coordsDisplay) coordsDisplay.textContent = "Acquiring GPS...";

    if (!navigator.geolocation) {
        fallbackToIPLocation(coordsDisplay, false);
        return;
    }

    navigator.geolocation.getCurrentPosition(
        (position) => {
            const lat = position.coords.latitude;
            const lng = position.coords.longitude;
            const accuracy = position.coords.accuracy;

            if (coordsDisplay) {
                coordsDisplay.textContent = `${lat.toFixed(4)}°N, ${lng.toFixed(4)}°E (±${Math.round(accuracy)}m)`;
            }

            if (mainMap) {
                if (userLocationMarker) mainMap.removeLayer(userLocationMarker);
                if (userAccuracyCircle) mainMap.removeLayer(userAccuracyCircle);

                // Show accuracy aura circle
                userAccuracyCircle = L.circle([lat, lng], {
                    radius: Math.min(accuracy, 200),
                    color: '#2563eb',
                    fillColor: '#60a5fa',
                    fillOpacity: 0.15,
                    weight: 1
                }).addTo(mainMap);

                // Live location marker with custom design
                userLocationMarker = L.circleMarker([lat, lng], {
                    radius: 8,
                    fillColor: '#2563eb',
                    color: '#ffffff',
                    weight: 3,
                    opacity: 1,
                    fillOpacity: 1
                }).addTo(mainMap).bindPopup(`
                    <div style="font-family: 'Plus Jakarta Sans', sans-serif;">
                        <b style="color: #2563eb;">📍 You are here</b><br>
                        <span style="font-size: 0.72rem; color: #64748b;">Live Device GPS: ${lat.toFixed(5)}, ${lng.toFixed(5)}</span>
                    </div>
                `).openPopup();

                mainMap.flyTo([lat, lng], 16, { duration: 1.5 });
            }
        },
        (error) => {
            // When browser GPS permission is denied or device lacks GPS chip, seamlessly fallback to IP geolocation!
            fallbackToIPLocation(coordsDisplay, false);
        },
        { enableHighAccuracy: true, timeout: 6000, maximumAge: 0 }
    );
};

window.locateUserInModal = function() {
    if (!navigator.geolocation) {
        fallbackToIPLocation(null, true);
        return;
    }
    navigator.geolocation.getCurrentPosition(
        (position) => {
            const lat = position.coords.latitude;
            const lng = position.coords.longitude;
            setModalPin(lat, lng);
        },
        (error) => {
            fallbackToIPLocation(null, true);
        },
        { enableHighAccuracy: true, timeout: 6000 }
    );
};

function fallbackToIPLocation(coordsDisplay, isModal = false) {
    if (coordsDisplay) coordsDisplay.textContent = "Locating via Network IP...";
    fetch('/api/ip-locate/')
        .then(res => res.json())
        .then(data => {
            const lat = data.lat || FARIDPUR_DEFAULT_CENTER[0];
            const lng = data.lng || FARIDPUR_DEFAULT_CENTER[1];
            const city = data.city || "Faridpur";

            if (coordsDisplay) {
                coordsDisplay.textContent = `${lat.toFixed(4)}°N, ${lng.toFixed(4)}°E (${city})`;
            }

            if (isModal) {
                setModalPin(lat, lng);
            } else if (mainMap) {
                if (userLocationMarker) mainMap.removeLayer(userLocationMarker);
                if (userAccuracyCircle) mainMap.removeLayer(userAccuracyCircle);

                userLocationMarker = L.circleMarker([lat, lng], {
                    radius: 8,
                    fillColor: '#8b5cf6',
                    color: '#ffffff',
                    weight: 3,
                    opacity: 1,
                    fillOpacity: 1
                }).addTo(mainMap).bindPopup(`
                    <div style="font-family: 'Plus Jakarta Sans', sans-serif;">
                        <b style="color: #8b5cf6;">📍 Approx. Location: ${city}</b><br>
                        <span style="font-size: 0.72rem; color: #64748b;">Estimated via Network IP.</span><br>
                        <span style="font-size: 0.68rem; color: #3b82f6;">Tip: Click 🔒 lock in address bar to enable exact GPS.</span>
                    </div>
                `).openPopup();

                mainMap.flyTo([lat, lng], 13, { duration: 1.5 });
            }
        })
        .catch(() => {
            if (coordsDisplay) coordsDisplay.textContent = "23.6070°N, 89.8429°E";
            if (isModal) setModalPin(FARIDPUR_DEFAULT_CENTER[0], FARIDPUR_DEFAULT_CENTER[1]);
        });
}

function initModalMap() {
    const mapContainer = document.getElementById('modal-map');
    if (!mapContainer) return;

    modalMap = L.map('modal-map', {
        zoomControl: false,
        minZoom: 10,
        maxZoom: 18,
        maxBounds: FARIDPUR_BOUNDS,
        maxBoundsViscosity: 1.0
    }).setView(FARIDPUR_DEFAULT_CENTER, 13);
    createTileLayer('streets').addTo(modalMap);

    modalMap.on('click', (e) => {
        setModalPin(e.latlng.lat, e.latlng.lng);
    });
}

function setModalPin(lat, lng) {
    const latLng = [parseFloat(lat), parseFloat(lng)];
    if (modalMarker) {
        modalMarker.setLatLng(latLng);
    } else {
        modalMarker = L.marker(latLng, { draggable: true }).addTo(modalMap);
        modalMarker.on('dragend', (e) => {
            const pos = e.target.getLatLng();
            const latField = document.getElementById('id_latitude') || document.getElementById('form-lat');
            const lngField = document.getElementById('id_longitude') || document.getElementById('form-lng');
            if (latField) latField.value = pos.lat.toFixed(6);
            if (lngField) lngField.value = pos.lng.toFixed(6);
            autoGeocodeAddress(pos.lat, pos.lng);
        });
    }

    const latField = document.getElementById('id_latitude') || document.getElementById('form-lat');
    const lngField = document.getElementById('id_longitude') || document.getElementById('form-lng');
    if (latField) latField.value = latLng[0].toFixed(6);
    if (lngField) lngField.value = latLng[1].toFixed(6);

    modalMap.panTo(latLng);
    autoGeocodeAddress(latLng[0], latLng[1]);
}

function autoGeocodeAddress(lat, lng) {
    const addressInput = document.getElementById('id_address') || document.getElementById('form-description');
    if (!addressInput) return;

    fetch(`/api/reverse-geocode/?lat=${lat}&lng=${lng}`)
        .then(res => res.json())
        .then(data => {
            if (data && data.clean_address) {
                addressInput.value = data.clean_address;
            }
        })
        .catch(() => {});
}

// Built-in Dhaka sample fallback pins if Django server or API is temporarily unreachable
const DHAKA_FALLBACK_ISSUES = [
    { id: 1, title: "Severe Crater Pothole on Road 11", category: "Pothole", ward: "Ward 19", lat: 23.7937, lng: 90.4048, upvotes: 14, address: "Road 11, Block D, Banani" },
    { id: 2, title: "Row of 4 Streetlights Non-Operational", category: "Streetlight", ward: "Ward 18", lat: 23.7998, lng: 90.4208, upvotes: 11, address: "Park Road, Baridhara" },
    { id: 3, title: "WASA Fresh Water Main Pipeline Burst", category: "Water Leak", ward: "Ward 32", lat: 23.7461, lng: 90.3742, upvotes: 27, address: "Satmasjid Road, Dhanmondi" },
    { id: 4, title: "Uncovered Deep Drainage Manhole", category: "Waterlogging", ward: "Ward 11", lat: 23.8223, lng: 90.3654, upvotes: 8, address: "Section 10, Mirpur" },
    { id: 5, title: "Illegal Solid Waste Dumping Heap", category: "Sanitation", ward: "Ward 7", lat: 23.7189, lng: 90.3882, upvotes: 19, address: "Fort Road, Lalbagh" },
    { id: 6, title: "Monsoon Storm Water Drain Blockage", category: "Waterlogging", ward: "Ward 19", lat: 23.7925, lng: 90.4167, upvotes: 16, address: "Road 103, Gulshan-2" }
];

function renderIssuesOnMap(issuesList) {
    if (!mainMap || !markersLayerGroup) return;
    markersLayerGroup.clearLayers();
    if (!issuesList || issuesList.length === 0) return;

    const latLngs = [];

    issuesList.forEach(issue => {
        if (!issue.lat || !issue.lng) return;

        const color = CATEGORY_COLORS[issue.category] || CATEGORY_COLORS.Other;
        const marker = L.circleMarker([issue.lat, issue.lng], {
            radius: 10,
            fillColor: color,
            color: '#ffffff',
            weight: 2.5,
            opacity: 1,
            fillOpacity: 0.95
        });

        latLngs.push([issue.lat, issue.lng]);

        const popupHTML = `
            <div style="font-family: 'Plus Jakarta Sans', sans-serif; min-width: 210px; max-width: 250px;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px;">
                    <span style="font-size: 0.7rem; font-weight: 800; color: ${color}; text-transform: uppercase;">${issue.category}</span>
                    <span style="font-size: 0.65rem; font-weight: 800; background: #e0f2fe; color: #0369a1; padding: 2px 6px; border-radius: 6px;">${issue.ward}</span>
                </div>
                <div style="font-weight: 800; font-size: 0.85rem; margin-bottom: 4px; line-height: 1.25;">
                    <a href="/issues/${issue.id}/" style="color: #0f172a; text-decoration: none;">${issue.title}</a>
                </div>
                <div style="font-size: 0.72rem; color: #64748b; margin-bottom: 6px;">${issue.address || ''}</div>
                <div style="display: flex; justify-content: space-between; align-items: center; border-top: 1px solid #f1f5f9; padding-top: 6px;">
                    <span style="font-weight: 800; font-size: 0.75rem; color: #2563eb;">🔥 ${issue.upvotes} Upvotes</span>
                    <a href="/issues/${issue.id}/" style="font-size: 0.75rem; font-weight: 700; color: #2563eb; text-decoration: none;">View Detail &rarr;</a>
                </div>
            </div>
        `;

        marker.bindPopup(popupHTML);
        markersLayerGroup.addLayer(marker);
    });

    return latLngs;
}

function fetchMapMarkersFromDjango() {
    if (!mainMap || !markersLayerGroup) return;

    const urlParams = new URLSearchParams(window.location.search);
    const wardParam = urlParams.get('ward') || 'all';
    const catParam = urlParams.get('category') || 'all';

    let fetchUrl = `/api/issues/?ward=${wardParam}&category=${catParam}`;

    fetch(fetchUrl)
        .then(res => {
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            return res.json();
        })
        .then(data => {
            const issues = (data && data.issues && data.issues.length > 0) ? data.issues : DHAKA_FALLBACK_ISSUES;
            const latLngs = renderIssuesOnMap(issues);
            
            if (wardParam !== 'all' && latLngs && latLngs.length > 0) {
                const bounds = L.latLngBounds(latLngs);
                mainMap.fitBounds(bounds, { maxZoom: 15, padding: [30, 30] });
            }
        })
        .catch(err => {
            console.warn('Could not reach /api/issues/. Loading resilient local Dhaka markers:', err);
            renderIssuesOnMap(DHAKA_FALLBACK_ISSUES);
        });
}

let highlightCircleMarker = null;

window.openIssueMapModal = function(id, lat, lng, title, address, category, upvotes) {
    const modal = document.getElementById('issue-map-modal');
    if (!modal) return;

    modal.classList.remove('hidden');

    const titleEl = document.getElementById('map-modal-title');
    const addrEl = document.getElementById('map-modal-address');
    const catEl = document.getElementById('map-modal-category');
    const coordsEl = document.getElementById('map-modal-coords');
    const gmapsLink = document.getElementById('map-modal-gmaps-link');

    if (titleEl) titleEl.textContent = title || 'Dhaka Metropolitan Civic Map';
    if (addrEl) addrEl.textContent = address || 'Dhaka City Corporation Jurisdiction';
    if (catEl) catEl.textContent = category || 'Civic Defect';

    const hasCoords = lat && lng && !isNaN(parseFloat(lat)) && !isNaN(parseFloat(lng));
    const targetLat = hasCoords ? parseFloat(lat) : FARIDPUR_DEFAULT_CENTER[0];
    const targetLng = hasCoords ? parseFloat(lng) : FARIDPUR_DEFAULT_CENTER[1];

    if (coordsEl) {
        coordsEl.textContent = `${targetLat.toFixed(4)}°N, ${targetLng.toFixed(4)}°E`;
    }
    if (gmapsLink) {
        gmapsLink.href = `https://www.google.com/maps/dir/?api=1&destination=${targetLat},${targetLng}`;
    }

    if (!mainMap) {
        initMainMap();
        fetchMapMarkersFromDjango();
    }

    // Aggressive invalidate size to ensure crisp tiles on modal reveal
    [50, 150, 300].forEach(delay => {
        setTimeout(() => {
            if (mainMap) {
                mainMap.invalidateSize();
                if (delay === 150) {
                    if (hasCoords) {
                        mainMap.flyTo([targetLat, targetLng], 16, { duration: 1.1 });
                        window.highlightIssuePin(targetLat, targetLng, title, category);
                    } else {
                        window.showAllIssuesOnMap();
                    }
                }
            }
        }, delay);
    });
};

window.closeIssueMapModal = function() {
    const modal = document.getElementById('issue-map-modal');
    if (modal) modal.classList.add('hidden');
};

window.highlightIssuePin = function(lat, lng, title, category) {
    if (!mainMap) return;
    if (highlightCircleMarker) {
        mainMap.removeLayer(highlightCircleMarker);
        highlightCircleMarker = null;
    }
    const color = (category && CATEGORY_COLORS[category]) ? CATEGORY_COLORS[category] : '#2563eb';
    highlightCircleMarker = L.circleMarker([lat, lng], {
        radius: 16,
        fillColor: color,
        color: '#ffffff',
        weight: 3.5,
        opacity: 1,
        fillOpacity: 0.85
    }).addTo(mainMap);

    if (title) {
        highlightCircleMarker.bindPopup(`
            <div style="font-family: inherit; padding: 4px 2px;">
                <div style="font-size: 13px; font-weight: 800; color: #0f172a; line-height: 1.3;">${title}</div>
                <div style="font-size: 11px; color: ${color}; font-weight: 700; margin-top: 4px;">🏷️ ${category || 'Civic Issue'}</div>
                <div style="margin-top: 6px; padding-top: 6px; border-top: 1px solid #f1f5f9;">
                    <a href="https://www.google.com/maps/dir/?api=1&destination=${lat},${lng}" target="_blank" style="font-size: 11px; font-weight: 700; color: #2563eb; text-decoration: none;">🚗 Open Google Maps Directions &rarr;</a>
                </div>
            </div>
        `).openPopup();
    }
};

window.showAllIssuesOnMap = function() {
    if (!mainMap) return;
    if (markersLayerGroup) {
        const layers = markersLayerGroup.getLayers();
        if (layers && layers.length > 0) {
            const group = L.featureGroup(layers);
            mainMap.fitBounds(group.getBounds(), { padding: [50, 50], maxZoom: 15 });
            return;
        }
    }
    mainMap.setView(FARIDPUR_DEFAULT_CENTER, 11);
};

window.focusMap = function(lat, lng) {
    window.openIssueMapModal(null, lat, lng, 'Civic Defect Pinpoint', '', '', '');
};

/* ==========================================================================
   3. Browser Photo Compression (< 400 KB), EXIF GPS & AI Verification
   ========================================================================== */
window._compressedReportFile = null;
window._modalPinSetFromExif = false;

function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function dmsToDecimal(dms, ref) {
    if (!dms || dms.length < 3) return null;
    const deg = Number(dms[0]) + Number(dms[1]) / 60 + Number(dms[2]) / 3600;
    if (isNaN(deg)) return null;
    return (ref === 'S' || ref === 'W') ? -deg : deg;
}

function tryExtractClientExifGps(file) {
    if (typeof window.EXIF === 'undefined' || !file) return;
    try {
        window.EXIF.getData(file, function () {
            const latArr = window.EXIF.getTag(this, 'GPSLatitude');
            const latRef = window.EXIF.getTag(this, 'GPSLatitudeRef') || 'N';
            const lngArr = window.EXIF.getTag(this, 'GPSLongitude');
            const lngRef = window.EXIF.getTag(this, 'GPSLongitudeRef') || 'E';
            const lat = dmsToDecimal(latArr, latRef);
            const lng = dmsToDecimal(lngArr, lngRef);
            if (lat !== null && lng !== null) {
                window._modalPinSetFromExif = true;
                if (!modalMap) initModalMap();
                if (modalMap) setModalPin(lat, lng);
            }
        });
    } catch (_e) {}
}

function compressImageFile(file, maxBytes = 390 * 1024) {
    return new Promise((resolve) => {
        if (!file || !file.type.startsWith('image/') || file.size <= maxBytes) {
            resolve(file);
            return;
        }
        const img = new Image();
        const objectUrl = URL.createObjectURL(file);
        img.onload = () => {
            URL.revokeObjectURL(objectUrl);
            const attempts = [
                { maxDim: 1600, quality: 0.82 },
                { maxDim: 1440, quality: 0.70 },
                { maxDim: 1280, quality: 0.58 },
                { maxDim: 1120, quality: 0.46 },
                { maxDim: 960, quality: 0.36 }
            ];

            const canvas = document.createElement('canvas');
            const ctx = canvas.getContext('2d');
            let idx = 0;

            const tryNext = () => {
                const cfg = attempts[idx];
                let w = img.naturalWidth || img.width;
                let h = img.naturalHeight || img.height;
                if (w > cfg.maxDim || h > cfg.maxDim) {
                    const ratio = Math.min(cfg.maxDim / w, cfg.maxDim / h);
                    w = Math.max(1, Math.round(w * ratio));
                    h = Math.max(1, Math.round(h * ratio));
                }
                canvas.width = w;
                canvas.height = h;
                ctx.clearRect(0, 0, w, h);
                ctx.drawImage(img, 0, 0, w, h);

                canvas.toBlob((blob) => {
                    if (!blob) {
                        resolve(file);
                        return;
                    }
                    if (blob.size <= maxBytes || idx >= attempts.length - 1) {
                        const baseName = (file.name || 'report_photo').replace(/\.[^.]+$/, '');
                        const compressed = new File([blob], `${baseName}.jpg`, {
                            type: 'image/jpeg',
                            lastModified: Date.now()
                        });
                        resolve(compressed);
                    } else {
                        idx += 1;
                        tryNext();
                    }
                }, 'image/jpeg', cfg.quality);
            };

            tryNext();
        };
        img.onerror = () => {
            URL.revokeObjectURL(objectUrl);
            resolve(file);
        };
        img.src = objectUrl;
    });
}

function setupPhotoPreviewAndAIVerifier() {
    const photoInput = document.getElementById('photo-file-input');
    const preview = document.getElementById('photo-preview');
    const compStatus = document.getElementById('compression-status');
    const badge = document.getElementById('ai-verification-badge');
    const badgeText = document.getElementById('ai-badge-text');
    const badgeScore = document.getElementById('ai-badge-score');
    const submitBtn = document.getElementById('submit-report-btn');

    if (!photoInput || photoInput.dataset.bound === '1') return;
    photoInput.dataset.bound = '1';

    photoInput.addEventListener('change', async (e) => {
        const rawFile = e.target.files && e.target.files[0];
        if (!rawFile) return;

        window._modalPinSetFromExif = false;
        tryExtractClientExifGps(rawFile);

        const origSize = rawFile.size;
        if (compStatus) {
            compStatus.classList.remove('hidden');
            compStatus.textContent = isBanglaUI()
                ? 'ছবি সংকুচিত করা হচ্ছে (< ৪০০ KB)...'
                : 'Compressing photo (< 400 KB)...';
        }

        const processedFile = await compressImageFile(rawFile, 390 * 1024);
        window._compressedReportFile = processedFile;

        try {
            if (typeof DataTransfer !== 'undefined') {
                const dt = new DataTransfer();
                dt.items.add(processedFile);
                photoInput.files = dt.files;
            }
        } catch (_err) {}

        if (preview) {
            const reader = new FileReader();
            reader.onload = (ev) => {
                preview.src = ev.target.result;
                preview.classList.remove('hidden');
            };
            reader.readAsDataURL(processedFile);
        }

        if (compStatus) {
            compStatus.textContent = isBanglaUI()
                ? `✓ ছবি প্রস্তুত: ${formatBytes(origSize)} → ${formatBytes(processedFile.size)}`
                : `✓ Photo ready: ${formatBytes(origSize)} → ${formatBytes(processedFile.size)}`;
        }

        if (!navigator.onLine) {
            if (badge) {
                badge.classList.remove('hidden');
                badge.className = 'text-xs p-3 rounded-xl font-bold flex items-center justify-between bg-amber-50 text-amber-800 border border-amber-200';
                badgeText.textContent = isBanglaUI()
                    ? 'অফলাইন মোড: ইন্টারনেট ফিরলে ছবি যাচাই ও আপলোড হবে।'
                    : 'Offline mode: Photo will verify and upload when internet returns.';
                badgeScore.textContent = 'OFFLINE';
            }
            return;
        }

        // Send original (if small) or compressed file to backend AI & EXIF verification API
        const formData = new FormData();
        formData.append('photo', processedFile);

        if (badge) {
            badge.classList.remove('hidden');
            badge.className = 'text-xs p-3 rounded-xl font-bold flex items-center justify-between bg-blue-50 text-blue-800 border border-blue-200';
            badgeText.textContent = isBanglaUI() ? 'ছবির সত্যতা যাচাই করা হচ্ছে...' : 'Verifying photo authenticity...';
            badgeScore.textContent = 'SCAN';
        }

        fetch('/api/verify-image/', {
            method: 'POST',
            headers: { 'X-CSRFToken': getCSRFToken() },
            body: formData
        })
        .then(res => res.json())
        .then(data => {
            if (!badge) return;
            if (data.success) {
                if (data.verification_status && data.verification_status.includes('Auto-Verified')) {
                    badge.className = 'text-xs p-3 rounded-xl font-bold flex items-center justify-between bg-emerald-50 text-emerald-800 border border-emerald-300';
                    badgeText.innerHTML = isBanglaUI()
                        ? `✅ আসল ক্যামেরার ছবি যাচাইকৃত: <b>${data.camera_make} ${data.camera_model}</b>`
                        : `✅ Camera Hardware Verified: <b>${data.camera_make} ${data.camera_model}</b>`;
                    badgeScore.textContent = '99%';
                } else {
                    badge.className = 'text-xs p-3 rounded-xl font-bold flex items-center justify-between bg-blue-50 text-blue-800 border border-blue-300';
                    badgeText.textContent = isBanglaUI()
                        ? '✓ এআই যাচাই সম্পন্ন (আসল ছবি)'
                        : '✓ Passed AI Screening (Genuine Photo)';
                    badgeScore.textContent = 'OK';
                }

                if (data.lat && data.lng) {
                    window._modalPinSetFromExif = true;
                    if (!modalMap) initModalMap();
                    if (modalMap) setModalPin(data.lat, data.lng);
                }

                if (submitBtn) {
                    submitBtn.disabled = false;
                    submitBtn.classList.remove('opacity-50', 'cursor-not-allowed');
                }
            } else {
                badge.className = 'text-xs p-3 rounded-xl font-bold flex items-center justify-between bg-rose-50 text-rose-800 border border-rose-300';
                badgeText.textContent = data.alert_message || (isBanglaUI()
                    ? '⚠️ এআই বা নকল ছবি শনাক্ত হয়েছে। অনুগ্রহ করে আসল ছবি তুলুন।'
                    : '⚠️ AI-generated image detected. Please take a real photo.');
                badgeScore.textContent = 'AI';

                if (submitBtn) {
                    submitBtn.disabled = true;
                    submitBtn.classList.add('opacity-50', 'cursor-not-allowed');
                }
            }
        })
        .catch(() => {
            if (badge) {
                badge.className = 'text-xs p-3 rounded-xl font-bold flex items-center justify-between bg-amber-50 text-amber-800 border border-amber-200';
                badgeText.textContent = isBanglaUI()
                    ? 'আপলোডের জন্য প্রস্তুত'
                    : 'Ready for upload';
                badgeScore.textContent = 'OK';
            }
        });
    });
}

/* ==========================================================================
   4. 3-Step Report Modal, Phone-OTP Quick Auth, Progress & Offline Outbox
   ========================================================================== */
window.goToReportStep = function(step) {
    [1, 2, 3].forEach((n) => {
        const panel = document.getElementById(`report-step-${n}`);
        const pill = document.getElementById(`step-pill-${n}`);
        if (panel) panel.classList.toggle('hidden', n !== step);
        if (pill) {
            pill.className = n === step
                ? 'py-2 px-2 rounded-md bg-teal-700 text-white shadow-xs cursor-pointer'
                : 'py-2 px-2 rounded-md bg-slate-100 text-slate-700 cursor-pointer';
        }
    });

    if (step === 2) {
        if (!modalMap) initModalMap();
        if (modalMap) {
            requestAnimationFrame(() => modalMap.invalidateSize());
            setTimeout(() => {
                if (!modalMap) return;
                modalMap.invalidateSize();
                if (!modalMarker && !window._modalPinSetFromExif) {
                    if (navigator.geolocation) {
                        navigator.geolocation.getCurrentPosition(
                            (pos) => setModalPin(pos.coords.latitude, pos.coords.longitude),
                            () => setModalPin(FARIDPUR_DEFAULT_CENTER[0], FARIDPUR_DEFAULT_CENTER[1]),
                            { enableHighAccuracy: true, timeout: 4500 }
                        );
                    } else {
                        setModalPin(FARIDPUR_DEFAULT_CENTER[0], FARIDPUR_DEFAULT_CENTER[1]);
                    }
                }
            }, 140);
        }
    }
};

window.openReportModal = function() {
    const modal = document.getElementById('report-modal');
    if (!modal) return;
    modal.classList.remove('hidden');

    const form = document.getElementById('report-form');
    if (form && form.dataset.verifiedPhone) {
        const phoneInput = document.getElementById('id_reporter_phone');
        if (phoneInput && !phoneInput.value) {
            phoneInput.value = form.dataset.verifiedPhone;
        }
    }
    window.goToReportStep(1);
};

window.closeReportModal = function() {
    const modal = document.getElementById('report-modal');
    if (modal) modal.classList.add('hidden');
};

window.sendQuickReportOtp = function() {
    const phoneInput = document.getElementById('id_reporter_phone');
    const feedback = document.getElementById('quick-otp-feedback');
    const codeRow = document.getElementById('quick-otp-code-row');
    const btn = document.getElementById('btn-send-report-otp');
    if (!phoneInput) return;

    const phone = (phoneInput.value || '').trim();
    if (!phone) {
        if (feedback) {
            feedback.textContent = isBanglaUI() ? 'মোবাইল নম্বর লিখুন (যেমন 017XXXXXXXX)' : 'Enter your mobile number (e.g. 017XXXXXXXX)';
            feedback.className = 'text-[11px] font-semibold text-rose-700';
        }
        return;
    }

    if (btn) btn.disabled = true;
    const body = new URLSearchParams({ phone_number: phone });

    fetch('/api/report-otp/send/', {
        method: 'POST',
        headers: {
            'X-CSRFToken': getCSRFToken(),
            'Content-Type': 'application/x-www-form-urlencoded'
        },
        body: body.toString()
    })
    .then(r => r.json().then(d => ({ ok: r.ok, d })))
    .then(({ ok, d }) => {
        if (codeRow) codeRow.classList.remove('hidden');
        if (feedback) {
            let msg = d.message || '';
            if (ok && d.dev_code) {
                msg += ` [OTP: ${d.dev_code}]`;
                const codeInput = document.getElementById('report-otp-code-input');
                if (codeInput) codeInput.value = d.dev_code;
            }
            feedback.textContent = msg;
            feedback.className = ok ? 'text-[11px] font-bold text-teal-800' : 'text-[11px] font-bold text-rose-700';
        }
    })
    .catch(() => {
        if (feedback) {
            feedback.textContent = isBanglaUI() ? 'অফলাইনে ওটিপি পাঠানো সম্ভব নয়।' : 'Cannot send OTP while offline.';
            feedback.className = 'text-[11px] font-bold text-amber-800';
        }
    })
    .finally(() => {
        if (btn) btn.disabled = false;
    });
};

window.verifyQuickReportOtp = function() {
    const phoneInput = document.getElementById('id_reporter_phone');
    const codeInput = document.getElementById('report-otp-code-input');
    const feedback = document.getElementById('quick-otp-feedback');
    const pill = document.getElementById('phone-verified-pill');
    const codeRow = document.getElementById('quick-otp-code-row');
    const form = document.getElementById('report-form');
    if (!phoneInput || !codeInput) return;

    const body = new URLSearchParams({
        phone_number: (phoneInput.value || '').trim(),
        otp_code: (codeInput.value || '').trim()
    });

    fetch('/api/report-otp/verify/', {
        method: 'POST',
        headers: {
            'X-CSRFToken': getCSRFToken(),
            'Content-Type': 'application/x-www-form-urlencoded'
        },
        body: body.toString()
    })
    .then(r => r.json().then(d => ({ ok: r.ok, d })))
    .then(({ ok, d }) => {
        if (ok && d.status === 'success') {
            if (pill) pill.classList.remove('hidden');
            if (codeRow) codeRow.classList.add('hidden');
            if (form) form.dataset.verifiedPhone = d.phone_number || phoneInput.value.trim();
        } else if (feedback) {
            feedback.textContent = d.message || (isBanglaUI() ? 'ভুল ওটিপি কোড' : 'Invalid OTP code');
            feedback.className = 'text-[11px] font-bold text-rose-700';
        }
    })
    .catch(() => {});
};

const FMC_IDB_NAME = 'fmc_offline_db';
const FMC_IDB_STORE = 'outbox';

function openReportOutboxDB() {
    return new Promise((resolve, reject) => {
        if (typeof indexedDB === 'undefined') {
            reject(new Error('IndexedDB unavailable'));
            return;
        }
        const req = indexedDB.open(FMC_IDB_NAME, 1);
        req.onupgradeneeded = () => {
            const db = req.result;
            if (!db.objectStoreNames.contains(FMC_IDB_STORE)) {
                db.createObjectStore(FMC_IDB_STORE, { keyPath: 'id', autoIncrement: true });
            }
        };
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => reject(req.error);
    });
}

async function queueOfflineReport(form, photoFile) {
    const db = await openReportOutboxDB();
    const fd = new FormData(form);
    const fields = {};
    fd.forEach((val, key) => {
        if (key !== 'photo' && typeof val === 'string') {
            fields[key] = val;
        }
    });
    const record = {
        actionUrl: form.getAttribute('action') || '/create/',
        fields,
        photoBlob: photoFile || null,
        photoName: photoFile ? photoFile.name : 'offline_report.jpg',
        queuedAt: Date.now()
    };
    await new Promise((resolve, reject) => {
        const tx = db.transaction(FMC_IDB_STORE, 'readwrite');
        const req = tx.objectStore(FMC_IDB_STORE).add(record);
        req.onsuccess = () => resolve();
        req.onerror = () => reject(req.error);
    });

    if ('serviceWorker' in navigator && 'SyncManager' in window) {
        navigator.serviceWorker.ready.then((reg) => {
            reg.sync.register('fmc-sync-reports').catch(() => {});
        });
    }
    await updateOfflineBannerState();
}

async function getQueuedReportCount() {
    try {
        const db = await openReportOutboxDB();
        return await new Promise((resolve) => {
            const tx = db.transaction(FMC_IDB_STORE, 'readonly');
            const req = tx.objectStore(FMC_IDB_STORE).count();
            req.onsuccess = () => resolve(req.result || 0);
            req.onerror = () => resolve(0);
        });
    } catch (_e) {
        return 0;
    }
}

async function updateOfflineBannerState() {
    const banner = document.getElementById('offline-sync-banner');
    const textEl = document.getElementById('offline-sync-text');
    if (!banner) return;

    const count = await getQueuedReportCount();
    if (!navigator.onLine || count > 0) {
        banner.classList.remove('hidden');
        if (textEl) {
            if (count > 0) {
                textEl.textContent = isBanglaUI()
                    ? `অফলাইন কিউতে ${count}টি রিপোর্ট জমা আছে। ইন্টারনেট সংযোগ পেলে স্বয়ংক্রিয়ভাবে আপলোড হবে।`
                    : `${count} offline report(s) queued on your phone and ready to sync.`;
            } else {
                textEl.textContent = isBanglaUI()
                    ? 'অফলাইন মোড: আপনার রিপোর্ট ফোনে সংরক্ষিত হবে এবং ইন্টারনেট ফিরলে আপলোড হবে।'
                    : 'Offline mode: Reports will be saved on your phone and uploaded when internet returns.';
            }
        }
    } else {
        banner.classList.add('hidden');
    }
}

window.syncOfflineReports = async function() {
    if (!navigator.onLine) return;
    try {
        const db = await openReportOutboxDB();
        const items = await new Promise((resolve) => {
            const tx = db.transaction(FMC_IDB_STORE, 'readonly');
            const req = tx.objectStore(FMC_IDB_STORE).getAll();
            req.onsuccess = () => resolve(req.result || []);
            req.onerror = () => resolve([]);
        });
        for (const item of items) {
            const fd = new FormData();
            Object.entries(item.fields || {}).forEach(([k, v]) => fd.append(k, v));
            if (item.photoBlob) {
                fd.append('photo', item.photoBlob, item.photoName || 'offline_report.jpg');
            }
            const res = await fetch(item.actionUrl || '/create/', {
                method: 'POST',
                headers: {
                    'X-Requested-With': 'XMLHttpRequest',
                    'X-CSRFToken': getCSRFToken() || (item.fields && item.fields.csrfmiddlewaretoken) || ''
                },
                body: fd
            });
            if (res.ok) {
                await new Promise((resolve) => {
                    const tx = db.transaction(FMC_IDB_STORE, 'readwrite');
                    const req = tx.objectStore(FMC_IDB_STORE).delete(item.id);
                    req.onsuccess = () => resolve();
                    req.onerror = () => resolve();
                });
            }
        }
        await updateOfflineBannerState();
    } catch (_err) {}
};

function initOfflinePwaManager() {
    if ('serviceWorker' in navigator) {
        navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(() => {});
        navigator.serviceWorker.addEventListener('message', (event) => {
            if (event.data && event.data.type === 'OFFLINE_SYNC_CHECK') {
                updateOfflineBannerState();
            }
        });
    }
    window.addEventListener('online', () => {
        window.syncOfflineReports();
    });
    window.addEventListener('offline', () => {
        updateOfflineBannerState();
    });
    updateOfflineBannerState();
    if (navigator.onLine) {
        window.syncOfflineReports();
    }
}

function showReportFeedback(msg, tone) {
    const el = document.getElementById('report-submit-feedback');
    if (!el) return;
    el.classList.remove('hidden');
    el.textContent = msg;
    if (tone === 'error') {
        el.className = 'text-xs font-bold p-2.5 rounded-lg bg-rose-50 text-rose-800 border border-rose-200';
    } else if (tone === 'warn') {
        el.className = 'text-xs font-bold p-2.5 rounded-lg bg-amber-50 text-amber-900 border border-amber-200';
    } else {
        el.className = 'text-xs font-bold p-2.5 rounded-lg bg-emerald-50 text-emerald-800 border border-emerald-200';
    }
}

function initReportFormHandler() {
    const form = document.getElementById('report-form');
    if (!form || form.dataset.bound === '1') return;
    form.dataset.bound = '1';

    form.addEventListener('submit', async (e) => {
        e.preventDefault();

        const descEl = document.getElementById('id_description');
        if (descEl && !(descEl.value || '').trim()) {
            showReportFeedback(
                isBanglaUI() ? 'সংক্ষিপ্ত বিবরণ লিখুন।' : 'Please write a short note describing the issue.',
                'error'
            );
            return;
        }

        const photoInput = document.getElementById('photo-file-input');
        const rawPhoto = window._compressedReportFile || (photoInput && photoInput.files && photoInput.files[0]) || null;

        if (!navigator.onLine) {
            await queueOfflineReport(form, rawPhoto);
            showReportFeedback(
                isBanglaUI()
                    ? '✓ অফলাইনে সংরক্ষিত হয়েছে! ইন্টারনেট ফিরলে স্বয়ংক্রিয়ভাবে জমা হবে।'
                    : '✓ Saved offline! Your report will sync automatically when back online.',
                'warn'
            );
            setTimeout(() => {
                form.reset();
                window._compressedReportFile = null;
                window.closeReportModal();
            }, 1300);
            return;
        }

        const fd = new FormData(form);
        if (rawPhoto) {
            fd.set('photo', rawPhoto, rawPhoto.name || 'report.jpg');
        }

        const progressWrap = document.getElementById('upload-progress-wrap');
        const progressBar = document.getElementById('upload-progress-bar');
        const progressPct = document.getElementById('upload-progress-pct');
        const submitBtn = document.getElementById('submit-report-btn');

        if (progressWrap) progressWrap.classList.remove('hidden');
        if (progressBar) progressBar.style.width = '5%';
        if (progressPct) progressPct.textContent = '5%';
        if (submitBtn) submitBtn.disabled = true;

        const xhr = new XMLHttpRequest();
        xhr.open('POST', form.getAttribute('action') || '/create/', true);
        xhr.setRequestHeader('X-Requested-With', 'XMLHttpRequest');
        xhr.setRequestHeader('X-CSRFToken', getCSRFToken());

        xhr.upload.onprogress = (ev) => {
            if (ev.lengthComputable) {
                const pct = Math.min(100, Math.max(5, Math.round((ev.loaded / ev.total) * 100)));
                if (progressBar) progressBar.style.width = `${pct}%`;
                if (progressPct) progressPct.textContent = `${pct}%`;
            }
        };

        xhr.onload = () => {
            if (submitBtn) submitBtn.disabled = false;
            let resp = {};
            try { resp = JSON.parse(xhr.responseText || '{}'); } catch (_e) {}

            if (xhr.status >= 200 && xhr.status < 300 && resp.status === 'success') {
                if (progressBar) progressBar.style.width = '100%';
                if (progressPct) progressPct.textContent = '100%';
                showReportFeedback(resp.message || (isBanglaUI() ? 'রিপোর্ট সফলভাবে জমা হয়েছে!' : 'Report submitted!'), 'ok');
                window.location.href = resp.redirect_url || '/';
            } else {
                if (progressWrap) progressWrap.classList.add('hidden');
                showReportFeedback(
                    resp.message || (isBanglaUI() ? 'তথ্য যাচাই করুন অথবা ফোন ওটিপি দিন।' : 'Please verify required fields or phone OTP.'),
                    'error'
                );
            }
        };

        xhr.onerror = async () => {
            if (submitBtn) submitBtn.disabled = false;
            if (progressWrap) progressWrap.classList.add('hidden');
            await queueOfflineReport(form, rawPhoto);
            showReportFeedback(
                isBanglaUI()
                    ? 'নেটওয়ার্ক বিচ্ছিন্ন হয়েছে — রিপোর্টটি অফলাইনে সংরক্ষিত হয়েছে এবং পরে আপলোড হবে।'
                    : 'Network dropped — saved offline and will upload automatically.',
                'warn'
            );
        };

        xhr.send(fd);
    });
}

/* ==========================================================================
   5. 1-Click Civic Dispatch Modal (WhatsApp & Official Notice)
   ========================================================================== */
window.openCampaignModal = function(issueId) {
    const modal = document.getElementById('campaign-modal');
    const textArea = document.getElementById('campaign-text-area');
    const waBtn = document.getElementById('btn-share-whatsapp');
    const fbBtn = document.getElementById('btn-share-facebook');
    const copyStatus = document.getElementById('copy-status');

    if (!modal) return;

    if (copyStatus) copyStatus.classList.add('hidden');
    textArea.value = 'Generating official civic dispatch & community mobilization notice...';

    modal.classList.remove('hidden');

    fetch(`/issues/${issueId}/campaign/`)
        .then(res => res.json())
        .then(data => {
            if (data.status === 'success') {
                const c = data.campaign;
                textArea.value = c.full_text;
                if (waBtn) waBtn.href = c.whatsapp_url;
                if (fbBtn) fbBtn.href = c.facebook_url;
            }
        })
        .catch(err => {
            console.error('Campaign error:', err);
            textArea.value = 'Failed to generate campaign. Please try again.';
        });
};

window.closeCampaignModal = function() {
    const modal = document.getElementById('campaign-modal');
    if (modal) modal.classList.add('hidden');
};

window.copyCampaignText = function() {
    const textArea = document.getElementById('campaign-text-area');
    const copyStatus = document.getElementById('copy-status');
    if (!textArea) return;

    navigator.clipboard.writeText(textArea.value).then(() => {
        if (copyStatus) copyStatus.classList.remove('hidden');
        setTimeout(() => {
            if (copyStatus) copyStatus.classList.add('hidden');
        }, 3000);
    });
};

/* ==========================================================================
   6. AJAX Upvote with Threshold Escalation Check
   ========================================================================== */
window.handleUpvote = function(issueId, btnElement) {
    fetch(`/api/upvote/${issueId}/`, {
        method: 'POST',
        headers: {
            'X-CSRFToken': getCSRFToken(),
            'Content-Type': 'application/json'
        }
    })
    .then(res => res.json())
    .then(data => {
        if (data.status === 'success') {
            const textSpan = btnElement.querySelector('.upvote-text');
            if (textSpan) textSpan.textContent = `${data.upvotes} Upvotes`;
            btnElement.classList.add('bg-blue-600', 'text-white');
            fetchMapMarkersFromDjango();

            if (data.threshold_notified) {
                // Reload to reflect priority escalation banner
                location.reload();
            }
        } else if (data.status === 'already_voted') {
            alert(data.message);
        }
    })
    .catch(err => console.error('Upvote error:', err));
};

/* ==========================================================================
   7. Smart Scroll Navbar (Hide on Scroll Down • Reappear on Scroll Up)
      & Responsive Mobile Drawer + Button Selection Animation
   ========================================================================== */
function initSmartNavbar() {
    const navbar = document.getElementById('smart-navbar');
    if (!navbar) return;

    let lastScrollY = window.scrollY || 0;
    let ticking = false;

    const updateNavbarOnScroll = () => {
        const currentY = Math.max(0, window.scrollY || 0);
        const delta = currentY - lastScrollY;

        if (currentY <= 16) {
            // At top of page: always visible, flat border
            navbar.classList.remove('nav-hidden', 'nav-elevated');
        } else if (delta > 6 && currentY > 72) {
            // Scrolling down past header: smoothly hide navbar
            navbar.classList.add('nav-hidden');
            navbar.classList.remove('nav-elevated');
            window.closeMobileNav();
        } else if (delta < -6) {
            // Scrolling up: immediately reappear with elevated shadow
            navbar.classList.remove('nav-hidden');
            navbar.classList.add('nav-elevated');
        }

        lastScrollY = currentY;
        ticking = false;
    };

    window.addEventListener('scroll', () => {
        if (!ticking) {
            window.requestAnimationFrame(updateNavbarOnScroll);
            ticking = true;
        }
    }, { passive: true });

    updateNavbarOnScroll();
}

window.toggleMobileNav = function() {
    const drawer = document.getElementById('mobile-nav-drawer');
    const btn = document.getElementById('mobile-menu-btn');
    const iconOpen = document.getElementById('mobile-icon-open');
    const iconClose = document.getElementById('mobile-icon-close');
    if (!drawer) return;

    const isHidden = drawer.classList.contains('hidden');
    if (isHidden) {
        drawer.classList.remove('hidden');
        if (btn) btn.setAttribute('aria-expanded', 'true');
        if (iconOpen) iconOpen.classList.add('hidden');
        if (iconClose) iconClose.classList.remove('hidden');
    } else {
        window.closeMobileNav();
    }
};

window.closeMobileNav = function() {
    const drawer = document.getElementById('mobile-nav-drawer');
    const btn = document.getElementById('mobile-menu-btn');
    const iconOpen = document.getElementById('mobile-icon-open');
    const iconClose = document.getElementById('mobile-icon-close');
    if (!drawer || drawer.classList.contains('hidden')) return;

    drawer.classList.add('hidden');
    if (btn) btn.setAttribute('aria-expanded', 'false');
    if (iconOpen) iconOpen.classList.remove('hidden');
    if (iconClose) iconClose.classList.add('hidden');
};

function initNavButtonEffects() {
    const navButtons = document.querySelectorAll('header .nav-btn[href]');
    navButtons.forEach(btn => {
        btn.addEventListener('click', () => {
            btn.classList.add('is-selecting');
            setTimeout(() => btn.classList.remove('is-selecting'), 220);
        });
    });
}

let promoCurrentIndex = 0;
let promoIntervalId = null;
let promoIsPaused = false;
const PROMO_SLIDE_DURATION_MS = 4500;

function initPromoSlideshow() {
    const slides = document.querySelectorAll('.promo-slide');
    if (!slides || slides.length <= 1) return;

    startPromoTimer();

    // Touch swipe gesture support for smartphones
    const viewport = document.getElementById('promo-slides-viewport');
    if (viewport) {
        let touchStartX = 0;
        viewport.addEventListener('touchstart', (e) => {
            touchStartX = e.changedTouches[0].screenX;
            window.pausePromoSlideshow();
        }, { passive: true });

        viewport.addEventListener('touchend', (e) => {
            const touchEndX = e.changedTouches[0].screenX;
            const delta = touchEndX - touchStartX;
            if (Math.abs(delta) > 40) {
                if (delta < 0) {
                    window.nextPromoSlide();
                } else {
                    window.prevPromoSlide();
                }
            }
            window.resumePromoSlideshow();
        }, { passive: true });
    }
}

function startPromoTimer() {
    if (promoIntervalId) clearInterval(promoIntervalId);
    promoIntervalId = setInterval(() => {
        if (!promoIsPaused) {
            window.nextPromoSlide();
        }
    }, PROMO_SLIDE_DURATION_MS);
}

window.goToPromoSlide = function(index) {
    const slides = document.querySelectorAll('.promo-slide');
    const dots = document.querySelectorAll('.promo-dot');
    if (!slides || slides.length === 0) return;

    promoCurrentIndex = (index + slides.length) % slides.length;

    slides.forEach((slide, idx) => {
        if (idx === promoCurrentIndex) {
            slide.classList.remove('hidden');
            slide.classList.add('block');
        } else {
            slide.classList.remove('block');
            slide.classList.add('hidden');
        }
    });

    dots.forEach((dot, idx) => {
        if (idx === promoCurrentIndex) {
            dot.className = 'promo-dot h-2 rounded-full transition-all cursor-pointer w-6 bg-amber-400';
        } else {
            dot.className = 'promo-dot h-2 rounded-full transition-all cursor-pointer w-2 bg-white/35 hover:bg-white/60';
        }
    });
};

window.nextPromoSlide = function() {
    const slides = document.querySelectorAll('.promo-slide');
    if (!slides || slides.length === 0) return;
    window.goToPromoSlide(promoCurrentIndex + 1);
};

window.prevPromoSlide = function() {
    const slides = document.querySelectorAll('.promo-slide');
    if (!slides || slides.length === 0) return;
    window.goToPromoSlide(promoCurrentIndex - 1);
};

window.pausePromoSlideshow = function() {
    promoIsPaused = true;
};

window.resumePromoSlideshow = function() {
    promoIsPaused = false;
};

window.openCertificateModal = function(tabType) {
    const modal = document.getElementById('certificate-modal');
    if (modal) modal.classList.remove('hidden');
};

window.closeCertificateModal = function() {
    const modal = document.getElementById('certificate-modal');
    if (modal) modal.classList.add('hidden');
};

/* ==========================================================================
   8. Global Modal Keyboard & Backdrop Click Dismissal
   ========================================================================== */
document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
        if (typeof closeSettingsModal === 'function') closeSettingsModal();
        if (typeof closeIssueMapModal === 'function') closeIssueMapModal();
        if (typeof closeReportModal === 'function') closeReportModal();
        if (typeof closeCampaignModal === 'function') closeCampaignModal();
        if (typeof closeCertificateModal === 'function') closeCertificateModal();
        if (typeof closeMobileNav === 'function') closeMobileNav();
    }
});

// Click outside modal content or mobile drawer to dismiss
document.addEventListener('click', (e) => {
    ['settings-modal', 'issue-map-modal', 'report-modal', 'campaign-modal', 'certificate-modal'].forEach(modalId => {
        const modal = document.getElementById(modalId);
        if (modal && !modal.classList.contains('hidden') && e.target === modal) {
            modal.classList.add('hidden');
        }
    });

    const navbar = document.getElementById('smart-navbar');
    const drawer = document.getElementById('mobile-nav-drawer');
    if (drawer && !drawer.classList.contains('hidden') && navbar && !navbar.contains(e.target)) {
        closeMobileNav();
    }
});

/* ==========================================================================
   9. Hero Top-Contributors Peek Carousel (auto-slide every 5s)
   ========================================================================== */
(function () {
    let heroIndex = 0;
    let heroTimer = null;
    const HERO_INTERVAL = 5000;

    function slides() { return document.querySelectorAll('#hero-track .hero-slide'); }

    function render() {
        const list = slides();
        const n = list.length;
        if (!n) return;
        list.forEach((s, i) => {
            s.classList.remove('is-active', 'is-prev', 'is-next');
            if (i === heroIndex) s.classList.add('is-active');
            else if (n > 1 && i === (heroIndex - 1 + n) % n) s.classList.add('is-prev');
            else if (n > 2 && i === (heroIndex + 1) % n) s.classList.add('is-next');
        });
        document.querySelectorAll('#hero-dots .hero-dot').forEach((d, i) => {
            d.classList.toggle('is-active', i === heroIndex);
        });
    }

    function restart() {
        clearInterval(heroTimer);
        heroTimer = setInterval(() => window.heroNext(true), HERO_INTERVAL);
    }

    window.heroGo = function (i) {
        const n = slides().length;
        if (!n) return;
        heroIndex = (i + n) % n;
        render();
        restart();
    };
    window.heroNext = function (auto) {
        heroIndex = (heroIndex + 1) % Math.max(slides().length, 1);
        render();
        if (!auto) restart();
    };
    window.heroPrev = function () {
        const n = Math.max(slides().length, 1);
        heroIndex = (heroIndex - 1 + n) % n;
        render();
        restart();
    };

    window.initHeroCarousel = function () {
        const root = document.getElementById('hero-carousel');
        if (!root || !slides().length) return;

        // Click a peeking side slide to bring it to center
        slides().forEach((s, i) => s.addEventListener('click', () => {
            if (!s.classList.contains('is-active')) window.heroGo(i);
        }));

        // Pause on hover
        root.addEventListener('mouseenter', () => clearInterval(heroTimer));
        root.addEventListener('mouseleave', restart);

        // Swipe on mobile
        let startX = 0;
        root.addEventListener('touchstart', e => { startX = e.changedTouches[0].screenX; clearInterval(heroTimer); }, { passive: true });
        root.addEventListener('touchend', e => {
            const dx = e.changedTouches[0].screenX - startX;
            if (Math.abs(dx) > 40) (dx < 0 ? window.heroNext() : window.heroPrev());
            else restart();
        }, { passive: true });

        render();
        restart();
    };

    document.addEventListener('DOMContentLoaded', window.initHeroCarousel);
})();

/* ==========================================================================
   10. Instant Category Card Filtering (No Page Refresh)
   ========================================================================== */
(function () {
    async function loadCategoryFilter(url, categoryKey, pushState = true) {
        const feed = document.getElementById('issue-feed');
        if (!feed) return;

        // Update active state immediately for snappy feedback
        document.querySelectorAll('.category-card').forEach(card => {
            card.classList.toggle('is-active', card.dataset.categoryFilter === categoryKey);
        });

        feed.style.opacity = '0.5';
        feed.style.transition = 'opacity 0.15s ease';

        try {
            const res = await fetch(url, { headers: { 'X-Requested-With': 'XMLHttpRequest' } });
            if (!res.ok) throw new Error('Filter request failed');
            const html = await res.text();
            const doc = new DOMParser().parseFromString(html, 'text/html');
            const newFeed = doc.getElementById('issue-feed');
            if (newFeed) {
                feed.innerHTML = newFeed.innerHTML;
            }
            if (pushState) {
                history.pushState({ categoryKey }, '', url);
            }
            if (typeof fetchMapMarkersFromDjango === 'function') {
                fetchMapMarkersFromDjango();
            }
        } catch (err) {
            window.location.href = url;
        } finally {
            feed.style.opacity = '1';
        }
    }

    document.addEventListener('DOMContentLoaded', () => {
        const filterLinks = document.querySelectorAll('[data-category-filter]');
        if (!filterLinks.length) return;

        filterLinks.forEach(link => {
            link.addEventListener('click', (e) => {
                e.preventDefault();
                const categoryKey = link.dataset.categoryFilter;
                const url = new URL(window.location.href);
                if (categoryKey === 'all') {
                    url.searchParams.delete('category');
                } else {
                    url.searchParams.set('category', categoryKey);
                }
                loadCategoryFilter(url.toString(), categoryKey, true);
            });
        });

        window.addEventListener('popstate', () => {
            const url = new URL(window.location.href);
            const cat = url.searchParams.get('category') || 'all';
            loadCategoryFilter(url.toString(), cat, false);
        });
    });
})();

/* ==========================================================================
   11. Live Faridpur Weather Ticker (Server-Driven Django i18n Lang)
   ========================================================================== */
(function () {
    let weatherState = {
        temp: 26,
        humidity: 64,
        wind: 8,
        code: 0
    };

    function toBanglaDigits(val) {
        const bn = ['০', '১', '২', '৩', '৪', '৫', '৬', '৭', '৮', '৯'];
        return String(val).replace(/\d/g, d => bn[d]);
    }

    function describeWeather(code, lang) {
        const map = {
            0: ['Clear Sky', 'পরিষ্কার আকাশ'],
            1: ['Mainly Clear', 'প্রায় পরিষ্কার'],
            2: ['Partly Cloudy', 'আংশিক মেঘলা'],
            3: ['Overcast', 'মেঘলা আকাশ'],
            45: ['Foggy', 'কুয়াশাচ্ছন্ন'],
            51: ['Light Drizzle', 'হালকা গুঁড়ি গুঁড়ি বৃষ্টি'],
            61: ['Rainy', 'বৃষ্টি হচ্ছে'],
            63: ['Moderate Rain', 'মাঝারি বৃষ্টি'],
            80: ['Rain Showers', 'দমকা বৃষ্টি'],
            95: ['Thunderstorm', 'বজ্রসহ বৃষ্টি']
        };
        const pair = map[code] || (code >= 60 ? ['Rainy', 'বৃষ্টি হচ্ছে'] : ['Clear & Mild', 'স্বাভাবিক আবহাওয়া']);
        return lang === 'bn' ? pair[1] : pair[0];
    }

    window.renderFaridpurWeather = function () {
        const el = document.getElementById('faridpur-weather-text');
        const dup = document.getElementById('faridpur-weather-text-dup');
        const authEl = document.getElementById('ticker-authority-text');
        const emergEl = document.getElementById('ticker-emergency-text');
        const jourEl = document.getElementById('ticker-journalist-text');
        if (!el) return;

        const lang = isBanglaUI() ? 'bn' : 'en';
        const cond = describeWeather(weatherState.code, lang);
        const weatherLine = lang === 'bn'
            ? `🌤️ তাপমাত্রা : ${toBanglaDigits(weatherState.temp)}°সে (${cond}) • আর্দ্রতা: ${toBanglaDigits(weatherState.humidity)}% • বাতাস: ${toBanglaDigits(weatherState.wind)} কিমি/ঘণ্টা`
            : `🌤️ Temperature : ${weatherState.temp}°C (${cond}) • Humidity: ${weatherState.humidity}% • Wind: ${weatherState.wind} km/h`;

        el.textContent = weatherLine;
        if (dup) dup.textContent = weatherLine;

        if (authEl) {
            authEl.textContent = lang === 'bn'
                ? '🏛️ ফরিদপুর কর্তৃপক্ষ: প্রকৌশলী মো. শামসুল আলম • 📞 +৮৮০ ১৭১১-০০০০০১'
                : '🏛️ Faridpur Authority: Engr. Md. Shamsul Alam • 📞 +880 1711-000001';
        }
        if (emergEl) {
            const emergLine = lang === 'bn'
                ? '🚨 জরুরি সেবা: জাতীয় ৯৯৯ • নাগরিক হেল্পলাইন ৩৩৩ • ফায়ার সার্ভিস ১৬১৬৩'
                : '🚨 Emergency: National 999 • Civic Helpline 333 • Fire Service 16163';
            emergEl.textContent = emergLine;
            const emergDup = document.getElementById('ticker-emergency-text-dup');
            if (emergDup) emergDup.textContent = emergLine;
        }
        if (jourEl) {
            jourEl.textContent = lang === 'bn'
                ? '📰 ফরিদপুর সাংবাদিক ডেস্ক: প্রেস ক্লাব হটলাইন • 📞 +৮৮০ ১৭১২-৫৫৪৪৩৩'
                : '📰 Faridpur Journalist Desk: Press Club Hotline • 📞 +880 1712-554433';
        }
    };

    function fetchFaridpurWeather() {
        fetch('https://api.open-meteo.com/v1/forecast?latitude=23.6070&longitude=89.8429&current=temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code')
            .then(r => r.json())
            .then(d => {
                if (d && d.current) {
                    weatherState = {
                        temp: Math.round(d.current.temperature_2m),
                        humidity: Math.round(d.current.relative_humidity_2m),
                        wind: Math.round(d.current.wind_speed_10m),
                        code: d.current.weather_code
                    };
                    window.renderFaridpurWeather();
                }
            })
            .catch(() => {});
    }

    document.addEventListener('DOMContentLoaded', () => {
        if (!document.getElementById('faridpur-weather-text')) return;
        window.renderFaridpurWeather();
        fetchFaridpurWeather();
        setInterval(fetchFaridpurWeather, 10 * 60 * 1000);
    });
})();

/* ==========================================================================
   13. Smooth SPA-Style Navbar Navigation (No Full-Page Refresh)
   ========================================================================== */
(function () {
    const pageCache = new Map();

    async function navigateSmooth(url, pushState = true) {
        const shell = document.getElementById('page-content-shell');
        if (!shell) {
            window.location.href = url;
            return;
        }

        const applyHtml = (html, finalUrl) => {
            const doc = new DOMParser().parseFromString(html, 'text/html');
            const newShell = doc.getElementById('page-content-shell');
            if (!newShell) {
                window.location.href = finalUrl;
                return;
            }
            shell.innerHTML = newShell.innerHTML;
            if (doc.title) document.title = doc.title;

            const finalUrlObj = new URL(finalUrl, window.location.origin);
            const finalPath = finalUrlObj.pathname;
            document.querySelectorAll('header .nav-links-grid .nav-btn').forEach(btn => {
                const btnPath = new URL(btn.href, window.location.origin).pathname;
                btn.classList.toggle('nav-btn-active', btnPath === finalPath);
            });

            if (pushState) {
                history.pushState({ spaUrl: finalUrl }, '', finalUrl);
            }

            // Keep all language-switcher `next` inputs synced with current SPA URL
            const currentFullPath = finalUrlObj.pathname + finalUrlObj.search;
            document.querySelectorAll('form[data-lang-switch-form] input[name="next"], form[action*="setlang"] input[name="next"]').forEach(inp => {
                inp.value = currentFullPath;
            });

            window.scrollTo({ top: 0, behavior: 'smooth' });
            modalMap = null;
            modalMarker = null;
            nearMeMap = null;
            if (typeof window.initHeroCarousel === 'function') window.initHeroCarousel();
            if (typeof window.renderFaridpurWeather === 'function') window.renderFaridpurWeather();
            if (typeof window.initKpiPieChart === 'function') window.initKpiPieChart();
            setupPhotoPreviewAndAIVerifier();
            initReportFormHandler();
        };

        if (pageCache.has(url)) {
            applyHtml(pageCache.get(url), url);
            return;
        }

        shell.style.opacity = '0.55';
        shell.style.transition = 'opacity 0.14s ease';

        try {
            const res = await fetch(url, { headers: { 'X-Requested-With': 'XMLHttpRequest' } });
            if (!res.ok) throw new Error('Nav fetch failed');
            const html = await res.text();
            const finalUrl = res.url || url;
            pageCache.set(url, html);
            pageCache.set(finalUrl, html);
            applyHtml(html, finalUrl);
        } catch (err) {
            window.location.href = url;
        } finally {
            shell.style.opacity = '1';
        }
    }

    document.addEventListener('DOMContentLoaded', () => {
        document.querySelectorAll('header .nav-links-grid a.nav-btn').forEach(link => {
            link.addEventListener('click', (e) => {
                if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
                e.preventDefault();
                navigateSmooth(link.href, true);
            });
        });

        window.addEventListener('popstate', () => {
            navigateSmooth(window.location.href, false);
        });

        // Always sync `next` right before any language switch submission
        document.querySelectorAll('form[data-lang-switch-form], form[action*="setlang"]').forEach(form => {
            form.addEventListener('submit', () => {
                const nextInput = form.querySelector('input[name="next"]');
                if (nextInput) {
                    nextInput.value = window.location.pathname + window.location.search;
                }
            });
        });
    });
})();

/* ==========================================================================
   14. Interactive Exploding SVG Pie Chart (100% Local)
   ========================================================================== */
window.initKpiPieChart = function () {
    const svg = document.getElementById('kpi-pie-chart');
    if (!svg) return;

    const resolved = parseInt(svg.dataset.resolved || '0', 10);
    const progress = parseInt(svg.dataset.progress || '0', 10);
    const pending = parseInt(svg.dataset.pending || '0', 10);
    const total = Math.max(1, resolved + progress + pending);

    const slices = [
        { label: 'Resolved', value: resolved, color: '#10b981' },
        { label: 'In Progress', value: progress, color: '#f59e0b' },
        { label: 'Pending', value: pending, color: '#64748b' }
    ].filter(s => s.value > 0);

    svg.innerHTML = '';
    const R = 108;
    let startAngle = -Math.PI / 2;
    let activeIdx = -1;

    slices.forEach((slice, idx) => {
        const angle = (slice.value / total) * Math.PI * 2;
        const endAngle = startAngle + angle;
        const midAngle = startAngle + angle / 2;

        const x1 = Math.cos(startAngle) * R;
        const y1 = Math.sin(startAngle) * R;
        const x2 = Math.cos(endAngle) * R;
        const y2 = Math.sin(endAngle) * R;
        const largeArc = angle > Math.PI ? 1 : 0;

        const g = document.createElementNS('http://www.w3.org/2000/svg', 'g');
        g.style.cursor = 'pointer';
        g.style.transition = 'transform 0.28s cubic-bezier(0.22, 1, 0.36, 1), filter 0.2s ease';

        const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
        path.setAttribute('d', `M 0 0 L ${x1.toFixed(2)} ${y1.toFixed(2)} A ${R} ${R} 0 ${largeArc} 1 ${x2.toFixed(2)} ${y2.toFixed(2)} Z`);
        path.setAttribute('fill', slice.color);
        path.setAttribute('stroke', '#ffffff');
        path.setAttribute('stroke-width', '2.5');
        g.appendChild(path);

        const pct = Math.round((slice.value / total) * 100);
        const lx = Math.cos(midAngle) * (R * 0.62);
        const ly = Math.sin(midAngle) * (R * 0.62);
        const txt = document.createElementNS('http://www.w3.org/2000/svg', 'text');
        txt.setAttribute('x', lx.toFixed(1));
        txt.setAttribute('y', ly.toFixed(1));
        txt.setAttribute('text-anchor', 'middle');
        txt.setAttribute('dominant-baseline', 'central');
        txt.setAttribute('fill', '#ffffff');
        txt.setAttribute('font-size', '14');
        txt.setAttribute('font-weight', '800');
        txt.textContent = `${slice.value}`;
        g.appendChild(txt);

        const dx = Math.cos(midAngle) * 16;
        const dy = Math.sin(midAngle) * 16;

        g.addEventListener('mouseenter', () => {
            if (activeIdx !== idx) {
                g.style.transform = `translate(${(dx * 0.35).toFixed(1)}px, ${(dy * 0.35).toFixed(1)}px) scale(1.03)`;
                g.style.filter = 'brightness(1.08) drop-shadow(0 6px 10px rgba(0,0,0,0.2))';
            }
        });
        g.addEventListener('mouseleave', () => {
            if (activeIdx !== idx) {
                g.style.transform = '';
                g.style.filter = '';
            }
        });
        g.addEventListener('click', () => {
            const allGroups = svg.querySelectorAll('g');
            if (activeIdx === idx) {
                activeIdx = -1;
                g.style.transform = '';
                g.style.filter = '';
            } else {
                allGroups.forEach(other => {
                    other.style.transform = '';
                    other.style.filter = '';
                });
                activeIdx = idx;
                g.style.transform = `translate(${dx.toFixed(1)}px, ${dy.toFixed(1)}px) scale(1.06)`;
                g.style.filter = 'drop-shadow(0 10px 16px rgba(0,0,0,0.28))';
            }
        });

        svg.appendChild(g);
        startAngle = endAngle;
    });

    // Center Resolution Rate badge (matching teal #14b8a6)
    const rate = svg.dataset.rate || '0';
    const centerCircle = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
    centerCircle.setAttribute('cx', '0');
    centerCircle.setAttribute('cy', '0');
    centerCircle.setAttribute('r', '34');
    centerCircle.setAttribute('fill', '#ffffff');
    centerCircle.setAttribute('stroke', '#14b8a6');
    centerCircle.setAttribute('stroke-width', '3');
    svg.appendChild(centerCircle);

    const rateText = document.createElementNS('http://www.w3.org/2000/svg', 'text');
    rateText.setAttribute('x', '0');
    rateText.setAttribute('y', '-4');
    rateText.setAttribute('text-anchor', 'middle');
    rateText.setAttribute('dominant-baseline', 'central');
    rateText.setAttribute('fill', '#0d9488');
    rateText.setAttribute('font-size', '14');
    rateText.setAttribute('font-weight', '800');
    rateText.textContent = `${rate}%`;
    svg.appendChild(rateText);

    const rateSub = document.createElementNS('http://www.w3.org/2000/svg', 'text');
    rateSub.setAttribute('x', '0');
    rateSub.setAttribute('y', '12');
    rateSub.setAttribute('text-anchor', 'middle');
    rateSub.setAttribute('dominant-baseline', 'central');
    rateSub.setAttribute('fill', '#64748b');
    rateSub.setAttribute('font-size', '8');
    rateSub.setAttribute('font-weight', '700');
    rateSub.textContent = 'RATE';
    svg.appendChild(rateSub);
};

document.addEventListener('DOMContentLoaded', window.initKpiPieChart);

/* ==========================================================================
   15. Problem Near Me Modal (Faridpur Mini Map + Red Dots + Sorted List)
   ========================================================================== */
let nearMeMap = null;
let nearMeLayer = null;
let nearMeTileLayer = null;

window.switchNearMeLayer = function (key) {
    if (!nearMeMap) return;
    if (nearMeTileLayer) nearMeMap.removeLayer(nearMeTileLayer);
    nearMeTileLayer = createTileLayer(key);
    nearMeTileLayer.options.maxNativeZoom = 18;
    nearMeTileLayer.options.maxZoom = 21;
    nearMeTileLayer.addTo(nearMeMap);

    const sBtn = document.getElementById('near-me-btn-streets');
    const satBtn = document.getElementById('near-me-btn-satellite');
    if (sBtn) sBtn.className = key === 'streets'
        ? 'select-pill is-selected'
        : 'select-pill';
    if (satBtn) satBtn.className = key === 'satellite'
        ? 'select-pill is-selected'
        : 'select-pill';
};

function haversineKm(lat1, lon1, lat2, lon2) {
    const R = 6371;
    const dLat = (lat2 - lat1) * Math.PI / 180;
    const dLon = (lon2 - lon1) * Math.PI / 180;
    const a = Math.sin(dLat / 2) ** 2 +
              Math.cos(lat1 * Math.PI / 180) * Math.cos(lat2 * Math.PI / 180) *
              Math.sin(dLon / 2) ** 2;
    return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

window.openNearMeModal = function () {
    const modal = document.getElementById('near-me-modal');
    const statusEl = document.getElementById('near-me-status');
    if (!modal) return;
    modal.classList.remove('hidden');

    if (!nearMeMap) {
        nearMeMap = L.map('near-me-map', {
            center: FARIDPUR_DEFAULT_CENTER,
            zoom: 12,
            minZoom: 3,
            maxZoom: 21,
            attributionControl: false,
            maxBounds: FARIDPUR_BOUNDS,
            maxBoundsViscosity: 1.0
        });
        nearMeTileLayer = createTileLayer('streets');
        nearMeTileLayer.options.maxNativeZoom = 18;
        nearMeTileLayer.options.maxZoom = 21;
        nearMeTileLayer.addTo(nearMeMap);
        nearMeLayer = L.layerGroup().addTo(nearMeMap);
    }

    requestAnimationFrame(() => nearMeMap.invalidateSize());

    const loadAt = (uLat, uLng) => {
        nearMeLayer.clearLayers();

        L.circleMarker([uLat, uLng], {
            radius: 9, fillColor: '#2563eb', color: '#ffffff', weight: 3, fillOpacity: 1
        }).addTo(nearMeLayer).bindPopup('<b>📍 You are here</b>').openPopup();

        nearMeMap.setView([uLat, uLng], 13);

        fetch('/api/issues/')
            .then(r => r.json())
            .then(data => {
                const listEl = document.getElementById('near-me-list');
                const items = (data.issues || []).map(it => ({
                    ...it,
                    dist: haversineKm(uLat, uLng, it.lat, it.lng)
                })).sort((a, b) => a.dist - b.dist);

                items.forEach(it => {
                    L.circleMarker([it.lat, it.lng], {
                        radius: 7, fillColor: '#ef4444', color: '#ffffff', weight: 2, fillOpacity: 0.95
                    }).addTo(nearMeLayer).bindPopup(`
                        <div style="min-width:180px;">
                            <div style="font-weight:800;font-size:12px;margin-bottom:4px;">${it.title}</div>
                            <div style="font-size:11px;color:#64748b;margin-bottom:6px;">${it.address || it.ward} • ${it.dist.toFixed(1)} km</div>
                            <a href="/issues/${it.id}/" style="font-size:11px;font-weight:700;color:#0d9488;">Open Post &rarr;</a>
                        </div>
                    `);
                });

                if (listEl) {
                    listEl.innerHTML = items.map(it => `
                        <div class="p-3 rounded-xl border border-slate-200 bg-slate-50 hover:border-teal-500 transition space-y-1.5">
                            <div class="flex items-center justify-between gap-2 text-[10px] font-bold">
                                <span class="px-2 py-0.5 rounded bg-rose-100 text-rose-700">${it.category}</span>
                                <span class="font-mono-code text-slate-500">${it.dist.toFixed(1)} km away</span>
                            </div>
                            <a href="/issues/${it.id}/" class="block text-xs font-extrabold text-slate-900 hover:text-teal-700 line-clamp-2">${it.title}</a>
                            <div class="text-[11px] text-slate-500 truncate">📍 ${it.address || it.ward}</div>
                            <div class="flex items-center justify-between pt-1">
                                <button type="button" onclick="handleUpvote('${it.id}', this)" class="pro-btn px-2.5 py-1 bg-teal-600 hover:bg-teal-700 text-white text-[11px]">
                                    ▲ <span class="upvote-text">${it.upvotes} Upvotes</span>
                                </button>
                                <a href="/issues/${it.id}/" class="text-[11px] font-bold text-teal-700 hover:underline">View Post &rarr;</a>
                            </div>
                        </div>
                    `).join('') || '<p class="text-xs text-slate-500 text-center py-6">No issues found nearby.</p>';
                }
            });
    };

    if (navigator.geolocation) {
        navigator.geolocation.getCurrentPosition(
            pos => loadAt(pos.coords.latitude, pos.coords.longitude, 'Located via GPS'),
            () => loadAt(FARIDPUR_DEFAULT_CENTER[0], FARIDPUR_DEFAULT_CENTER[1], 'Faridpur Sadar Center'),
            { enableHighAccuracy: true, timeout: 5000 }
        );
    } else {
        loadAt(FARIDPUR_DEFAULT_CENTER[0], FARIDPUR_DEFAULT_CENTER[1], 'Faridpur Sadar Center');
    }
};

window.closeNearMeModal = function () {
    const modal = document.getElementById('near-me-modal');
    if (modal) modal.classList.add('hidden');
};
