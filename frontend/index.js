const circleSelect = document.getElementById('circle-select');


// Small helpers
async function getJSON(url) {
  const res = await fetch(url);

  if (res.status === 401) {
    // The login ran out, so go back to the login page
    window.location.href = '/';
  }

  if (!res.ok) {
    throw new Error('Request failed: ' + url);
  }

  return res.json();
}

// Sends JSON and returns { ok, data } so forms can show the error message
async function send(url, data, method = 'POST') {
  const res = await fetch(url, {
    method: method,
    headers: { 'Content-Type': 'application/json' },
    body: data === undefined ? undefined : JSON.stringify(data)
  });

  if (res.status === 401) {
    window.location.href = '/';
  }

  let body = {};

  try {
    body = await res.json();
  } catch {
    // The response had no JSON, so there is no error message to show
  }

  return { ok: res.ok, data: body };
}

function escapeHTML(text) {
  // Also escapes quotes, so it is safe inside attributes like value="..."
  return String(text)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function timeAgo(iso) {
  if (!iso) return 'never';

  const seconds = (Date.now() - new Date(iso).getTime()) / 1000;

  if (seconds < 45) return 'just now';
  if (seconds < 3600) return Math.round(seconds / 60) + ' min ago';
  if (seconds < 86400) return Math.round(seconds / 3600) + ' h ago';
  return Math.round(seconds / 86400) + ' days ago';
}

function getPosition(options = { timeout: 10000 }) {
  return new Promise((resolve) => {
    if (!navigator.geolocation) {
      resolve(null);
      return;
    }

    navigator.geolocation.getCurrentPosition(resolve, () => resolve(null), options);
  });
}

async function getBatteryLevel() {
  if (!navigator.getBattery) return null;

  try {
    const battery = await navigator.getBattery();
    return Math.round(battery.level * 100);
  } catch {
    return null;
  }
}


// Initialize Leaflet map
const map = L.map('map', { zoomControl: false }).setView([38.627, -90.1994], 11);

// The zoom buttons would sit under the circle selector at the top left
L.control.zoom({ position: 'bottomleft' }).addTo(map);

L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
  maxZoom: 19,
  attribution: '&copy; OpenStreetMap contributors'
}).addTo(map);

const placeLayer = L.layerGroup().addTo(map);
const markers = L.layerGroup().addTo(map);
const routeLayer = L.layerGroup().addTo(map);

const memberNames = {};
let currentUserId = null;
let openPopupUser = null;
let redrawing = false;
let sosNearby = false;


// Create map markers
function pin(name, color, speed, paused, sos) {
  const driving = speed !== null;
  const height = driving || paused || sos ? 62 : 40;

  // Under the name: SOS, a car and speed while driving, or a note that sharing is paused
  let drive = '';
  if (sos) drive = '<b class="sos">🚨 SOS</b>';
  else if (paused) drive = '<b class="paused">⏸ Paused</b>';
  else if (driving) drive = `<b>🚗 ${speed} mph</b>`;

  return L.divIcon({
    className: '',
    html: `<div class="pin"><span>${escapeHTML(name)}</span>${drive}<i style="background:${sos ? 'red' : paused ? 'gray' : escapeHTML(color)}"></i></div>`,
    iconSize: [120, height],
    iconAnchor: [60, height - 2],
    popupAnchor: [0, -height]
  });
}

// What shows when you click someone's pin
function popupHTML(m) {
  const lines = [
    `<strong>${escapeHTML(m.firstName)}</strong>`,
    (m.paused ? 'Paused location sharing. Last seen ' : 'Updated ') + timeAgo(m.updated)
  ];

  if (m.sos) {
    lines.splice(1, 0, '<b style="color:#e32636">SOS: needs help</b>');
    lines.push(
      `<a href="https://www.google.com/maps?q=${m.lat},${m.lng}" target="_blank" rel="noopener">Open in Google Maps</a>`
    );
  }

  if (m.battery !== null) lines.push('Battery: ' + m.battery + '%');
  if (m.speed !== null) lines.push('Driving: ' + m.speed + ' mph');
  if (m.place) lines.push('At ' + escapeHTML(m.place));

  lines.push(
    `<button type="button" class="small-button" data-routes-user="${m.userId}">Route history</button>`
  );

  return lines.join('<br>');
}


// Show the members, places and active alerts of one circle
async function showCircle(circleId, fit = true) {
  const circle = await getJSON('/api/circles/' + circleId);
  const reopen = openPopupUser;
  sosNearby = circle.alerts.length > 0;

  redrawing = true;
  markers.clearLayers();
  placeLayer.clearLayers();
  redrawing = false;

  document.getElementById('user-circle').textContent =
    'Members: ' + circle.members.map((m) => m.firstName).join(', ');

  circle.places.forEach((p) => {
    L.circle([p.lat, p.lng], {
      radius: p.radius,
      color: '#555',
      weight: 1,
      fillOpacity: 0.1,
      interactive: false
    })
      .bindTooltip(escapeHTML(p.name), {
        permanent: true,
        direction: 'bottom',
        offset: [0, 8],
        className: 'place-label'
      })
      .addTo(placeLayer);
  });

  const points = [];

  circle.members.forEach((m) => {
    memberNames[m.userId] = m.firstName;

    if (m.lat === null || m.lng === null) return;

    const color = m.userId === currentUserId ? 'blue' : 'green';

    const marker = L.marker([m.lat, m.lng], { icon: pin(m.firstName, color, m.speed, m.paused, m.sos) })
      .bindPopup(popupHTML(m))
      .addTo(markers);

    marker.on('popupopen', () => {
      openPopupUser = m.userId;
    });

    marker.on('popupclose', () => {
      if (!redrawing && openPopupUser === m.userId) openPopupUser = null;
    });

    // The map redraws every few seconds, so keep an open popup open
    if (m.userId === reopen) marker.openPopup();

    points.push([m.lat, m.lng]);
  });

  circle.alerts.forEach((a) => {
    if (a.lat === null || a.lng === null) return;

    // A red ring around the pin of the person who needs help
    L.circleMarker([a.lat, a.lng], { radius: 22, color: 'red', fillOpacity: 0.15, interactive: false })
      .addTo(markers);
  });

  if (fit && points.length > 0) {
    map.fitBounds(points, { padding: [120, 200] });
  }
}

// Loads the circle list again, after a circle was created, joined, left or deleted
async function reloadCircles(selectId) {
  const user = await getJSON('/api/user');

  circleSelect.innerHTML = '';
  user.circles.forEach((c) => circleSelect.add(new Option(c.name, c.circleId)));

  if (selectId) circleSelect.value = selectId;

  routeLayer.clearLayers();

  if (circleSelect.value) {
    await showCircle(circleSelect.value);
  } else {
    markers.clearLayers();
    placeLayer.clearLayers();
    document.getElementById('user-circle').textContent = 'You are not in a circle yet.';
  }
}

function refreshCircle() {
  if (circleSelect.value) {
    showCircle(circleSelect.value, false).catch(() => {});
  }
}


// Popup messages for notifications
const toasts = document.getElementById('toasts');
let lastNotificationId = null;

// A big red banner for every SOS that is still on. It comes from the server, so it
// stays until that SOS is over, even if the page is refreshed.
async function syncSosBanners() {
  const data = await getJSON('/api/alerts/active');
  const box = document.getElementById('sos-banners');
  const ids = data.items.map((a) => String(a.id));

  box.querySelectorAll('.sos-banner').forEach((banner) => {
    if (!ids.includes(banner.dataset.id)) banner.remove();
  });

  data.items.forEach((a) => {
    if (box.querySelector(`[data-id="${a.id}"]`)) return;

    const banner = document.createElement('div');
    banner.className = 'sos-banner';
    banner.dataset.id = a.id;
    banner.innerHTML = '<strong>🚨 SOS ALERT 🚨</strong><span></span><button type="button">Show on map</button>';
    banner.querySelector('span').textContent = a.firstName + ' needs help (' + a.circle + ')';

    banner.querySelector('button').addEventListener('click', () => {
      if (a.lat !== null) map.setView([a.lat, a.lng], 16);
    });

    box.appendChild(banner);

    // Buzzes on phones that allow it
    if (navigator.vibrate) navigator.vibrate([400, 150, 400, 150, 800]);
  });
}

function showToast(message, kind) {
  const sos = kind === 'sos';

  // An SOS shows as a banner instead
  if (!sos) {
    const toast = document.createElement('div');
    toast.className = 'toast';
    toast.textContent = message;
    toasts.appendChild(toast);
    setTimeout(() => toast.remove(), 7000);
  }

  // Also use the system notification when you are not looking at this tab
  const away = document.hidden || !document.hasFocus();

  if (away && 'Notification' in window && Notification.permission === 'granted') {
    const note = new Notification(sos ? '🚨 SOS ALERT' : 'Safety Circles', {
      body: message,
      requireInteraction: sos
    });

    note.onclick = () => {
      window.focus();
      note.close();
    };
  }
}

async function pollNotifications() {
  const first = lastNotificationId === null;
  const url = first ? '/api/notifications' : '/api/notifications?after=' + lastNotificationId;
  const data = await getJSON(url);

  // Old notifications only show up in the list, not as popups
  if (!first) data.items.forEach((n) => showToast(n.message, n.type));

  lastNotificationId = data.lastId;
  showUnread(data.unread);

  // The list updates by itself while it is open
  const listOpen = !document.getElementById('notifications-panel').classList.contains('hidden');
  if (listOpen && !first && data.items.length > 0) {
    loadNotifications(document.getElementById('notifications-panel')).catch(() => {});
  }

  await syncSosBanners().catch(() => {});
}

// The number of unread notifications next to Settings
function showUnread(count) {
  document.querySelectorAll('.unread-badge').forEach((badge) => {
    badge.textContent = count > 9 ? '9+' : count;
    badge.classList.toggle('hidden', count === 0);
  });
}


// Send this device's location, speed and battery so the circle can see them
const locationStatus = document.getElementById('location-status');
let firstFix = true;
let sosOn = false;
let lastSent = 0;
let waitingPosition = null;
let watchId = null;

function locationFailed(error) {
  locationStatus.textContent = 'Your location is unavailable: ' + error.message;
}

// During an SOS the GPS is asked for its best fix and never a saved one
function startWatching(precise) {
  // Browsers only give out the location on HTTPS pages (or on localhost)
  if (!window.isSecureContext) {
    locationStatus.textContent = 'Location sharing needs HTTPS. Open this site with https:// or from localhost.';
    return;
  }

  if (!navigator.geolocation) {
    locationStatus.textContent = 'Your browser does not support location.';
    return;
  }

  if (watchId !== null) navigator.geolocation.clearWatch(watchId);

  const options = precise ? { enableHighAccuracy: true, maximumAge: 0, timeout: 20000 } : undefined;
  watchId = navigator.geolocation.watchPosition(sendLocation, locationFailed, options);
}

async function sendLocation(position) {
  // The GPS can report every second during an SOS, so only send every few seconds
  if (sosOn) {
    showSosPosition(position);

    const wait = 3000 - (Date.now() - lastSent);

    if (wait > 0) {
      // Too soon, so send the newest position when the wait is over
      if (waitingPosition === null) {
        setTimeout(() => {
          const latest = waitingPosition;
          waitingPosition = null;
          sendLocation(latest);
        }, wait);
      }

      waitingPosition = position;
      return;
    }
  }

  lastSent = Date.now();
  locationStatus.textContent = '';

  const c = position.coords;

  const res = await send('/api/location', {
    lat: c.latitude,
    lng: c.longitude,
    speed: c.speed === null ? null : c.speed * 2.23694,
    battery: await getBatteryLevel()
  });

  if (res.data.paused) {
    locationStatus.textContent = 'Location sharing is paused. Your circle only sees where you were last seen.';
  }

  if (res.ok && circleSelect.value) {
    await showCircle(circleSelect.value, firstFix);
    firstFix = false;
  }
}


// Load the signed-in user and their circles from the backend
async function load() {
  const user = await getJSON('/api/user');

  currentUserId = user.userId;
  document.getElementById('user-name').textContent = user.name;

  user.circles.forEach((c) => circleSelect.add(new Option(c.name, c.circleId)));

  // An SOS started before a refresh is still on
  if (user.sos) {
    sosOn = true;
    showSosActive('Alert is on for ' + user.sos.name + '.');
  }

  circleSelect.addEventListener('change', () => {
    routeLayer.clearLayers();
    showCircle(circleSelect.value);
  });

  if (user.circles.length > 0) {
    await showCircle(circleSelect.value);
  } else {
    document.getElementById('user-circle').textContent = 'You are not in a circle yet.';
  }

  await pollNotifications();

  startWatching(sosOn);
}

load().catch(() => {
  document.getElementById('user-name').textContent = 'Could not load data';
});

// Pins update every few seconds, and faster while someone has an SOS on
let ticks = 0;

setInterval(() => {
  ticks++;

  if (sosOn || sosNearby || ticks % 2 === 0) refreshCircle();
  if (ticks % 2 === 0) pollNotifications().catch(() => {});
}, 2000);


// SOS panel controls
const sosButton = document.getElementById('sos-button');
const sosPanel = document.getElementById('sos-panel');

const sosConfirmation = document.getElementById('sos-confirmation');
const sosActive = document.getElementById('sos-active');

const closeSos = document.getElementById('close-sos');
const cancelSos = document.getElementById('cancel-sos');
const confirmSos = document.getElementById('confirm-sos');
const stopSos = document.getElementById('stop-sos');

function openSosPanel() {
  sosPanel.classList.remove('hidden');
  sosConfirmation.classList.toggle('hidden', sosOn);
  sosActive.classList.toggle('hidden', !sosOn);
}

// Shows the panel for an SOS that is already on
function showSosActive(status) {
  sosPanel.classList.remove('hidden');
  sosConfirmation.classList.add('hidden');
  sosActive.classList.remove('hidden');
  document.getElementById('sos-status').textContent = status;

  getBatteryLevel().then((level) => {
    document.getElementById('sos-battery').textContent = level === null ? 'Not supported by this browser' : level + '%';
  });
}

// Keeps the numbers in the panel up to date while the SOS is on
function showSosPosition(position) {
  const { latitude, longitude, accuracy } = position.coords;

  document.getElementById('sos-location').textContent = `${latitude.toFixed(6)}, ${longitude.toFixed(6)}`;
  document.getElementById('sos-accuracy').textContent = `Within ${Math.round(accuracy)} metres`;
}

function closeSosPanel() {
  sosPanel.classList.add('hidden');
}

sosButton.addEventListener('click', openSosPanel);

closeSos.addEventListener('click', closeSosPanel);
cancelSos.addEventListener('click', closeSosPanel);


// Activate SOS: save an alert for the selected circle
confirmSos.addEventListener('click', async () => {
  sosConfirmation.classList.add('hidden');
  sosActive.classList.remove('hidden');

  const locationText = document.getElementById('sos-location');
  const accuracyText = document.getElementById('sos-accuracy');
  const batteryText = document.getElementById('sos-battery');
  const statusText = document.getElementById('sos-status');

  locationText.textContent = 'Getting location...';
  accuracyText.textContent = 'Checking GPS...';
  batteryText.textContent = 'Checking battery...';
  statusText.textContent = 'Sending alert...';

  // Ask for the best GPS fix, or a recent one if that takes too long
  const position =
    (await getPosition({ enableHighAccuracy: true, maximumAge: 0, timeout: 8000 })) ||
    (await getPosition({ maximumAge: 300000, timeout: 3000 }));

  if (position) {
    showSosPosition(position);
    map.setView([position.coords.latitude, position.coords.longitude], 16);
  } else {
    locationText.textContent = 'Location unavailable';
    accuracyText.textContent = 'GPS permission denied or unavailable';
  }

  // The alert goes out even if the location could not be found
  if (!circleSelect.value) {
    statusText.textContent = 'Join a circle first, so there is someone to alert.';
    const level = await getBatteryLevel();
    batteryText.textContent = level === null ? 'Not supported by this browser' : level + '%';
    return;
  }

  const circleName = circleSelect.options[circleSelect.selectedIndex].text;

  try {
    const res = await send('/api/alerts', {
      circleId: Number(circleSelect.value),
      lat: position ? position.coords.latitude : null,
      lng: position ? position.coords.longitude : null
    });

    statusText.textContent = res.ok
      ? 'Alert sent to ' + circleName + '.'
      : res.data.error || 'Could not send the alert.';

    if (res.ok) {
      // Keep sending the location, with the best GPS, until the SOS is ended
      sosOn = true;
      startWatching(true);
    }

    refreshCircle();
  } catch {
    statusText.textContent = 'Could not send the alert.';
  }

  const battery = await getBatteryLevel();

  batteryText.textContent = battery === null
    ? 'Not supported by this browser'
    : battery + '%';
});


// Deactivate SOS: ends the alert for the circle
stopSos.addEventListener('click', async () => {
  await send('/api/alerts/resolve', {});

  sosOn = false;
  startWatching(false);

  sosActive.classList.add('hidden');
  sosConfirmation.classList.remove('hidden');

  refreshCircle();
});
