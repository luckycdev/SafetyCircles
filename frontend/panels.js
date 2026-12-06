// The Places, Settings, Account, Notifications, Routes and Manage circle panels
const tabs = document.querySelectorAll('.tabs button');
const panels = document.querySelectorAll('.floating-panel');

// Panels opened from another panel keep that panel's tab highlighted
const parentTab = { account: 'settings', notifications: 'settings', routes: 'map', circles: 'map' };

const panelLoaders = {
  places: loadPlaces,
  settings: loadSettings,
  account: loadAccount,
  notifications: loadNotifications,
  routes: loadRoutes,
  circles: openCircles
};

const draftLayer = L.layerGroup().addTo(map);
const pickHint = document.getElementById('pick-hint');

let picking = false;
let draftSpot = null;
let editingPlaceId = null;
let loadedPlaces = [];
let routesUserId = null;
let loadedRoutes = [];
let routesAreMine = false;


async function showPanel(name) {
  stopPicking(false);

  const tabName = parentTab[name] || name;

  tabs.forEach((t) =>
    t.classList.toggle('active', t.dataset.panel === tabName)
  );

  panels.forEach((p) => p.classList.add('hidden'));

  if (name === 'map') return;

  const panel = document.getElementById(name + '-panel');

  if (!panel.innerHTML) {
    const res = await fetch('/' + name + '.html');
    panel.innerHTML = await res.text();
  }

  await panelLoaders[name](panel);

  panel.classList.remove('hidden');
}

tabs.forEach((t) =>
  t.addEventListener('click', () => showPanel(t.dataset.panel))
);


// Clicks on buttons inside the panels and popups
document.addEventListener('click', (e) => {
  const open = e.target.closest('[data-open]');
  const action = e.target.closest('[data-action]');
  const showRouteButton = e.target.closest('[data-show-route]');
  const deleteButton = e.target.closest('[data-delete-place]');
  const editButton = e.target.closest('[data-edit-place]');
  const deleteRouteButton = e.target.closest('[data-delete-route]');
  const demoButton = e.target.closest('[data-demo]');
  const circleButton = e.target.closest('[data-circle-action]');

  if (open) {
    e.preventDefault();
    showPanel(open.dataset.open);
  } else if (e.target.closest('.close-panel')) {
    showPanel('map');
  } else if (action) {
    runAction(action.dataset.action);
  } else if (showRouteButton) {
    showRoute(Number(showRouteButton.dataset.showRoute));
  } else if (deleteButton) {
    deletePlace(Number(deleteButton.dataset.deletePlace));
  } else if (editButton) {
    const place = loadedPlaces.find((p) => p.placeId === Number(editButton.dataset.editPlace));
    if (place) openPlaceForm(place);
  } else if (deleteRouteButton) {
    deleteRoute(Number(deleteRouteButton.dataset.deleteRoute));
  } else if (demoButton) {
    runDemo(demoButton.dataset.demo);
  } else if (circleButton) {
    circleAction(circleButton.dataset);
  }
});

// Leaflet keeps clicks inside popups from reaching the page, so hook the button directly
map.on('popupopen', (e) => {
  const button = e.popup.getElement().querySelector('[data-routes-user]');

  if (button) {
    button.addEventListener('click', () => openRoutes(Number(button.dataset.routesUser)));
  }
});

document.addEventListener('submit', (e) => {
  e.preventDefault();

  if (e.target.id === 'place-form') savePlace(e.target);
  if (e.target.id === 'account-form') saveAccount(e.target);
  if (e.target.id === 'password-form') savePassword(e.target);
  if (e.target.dataset.circleForm) circleForm(e.target);
});

// Changing the address of a place being edited means the old spot is no longer right
document.addEventListener('input', (e) => {
  const inPlaceForm = e.target.form && e.target.form.id === 'place-form';

  if (inPlaceForm && e.target.name === 'address' && editingPlaceId !== null && draftSpot) {
    draftSpot = null;
    draftLayer.clearLayers();
    document.getElementById('place-spot').textContent =
      'Spot cleared. Press Find address, or pick a spot on the map.';
  }
});

document.addEventListener('change', async (e) => {
  if (e.target.dataset.circleMute) {
    const res = await send('/api/circles/' + e.target.dataset.circleMute + '/mute', {
      muted: e.target.checked
    });
    if (!res.ok) e.target.checked = !e.target.checked;
    return;
  }

  if (e.target.id === 'manage-circle-select') {
    managedCircleId = Number(e.target.value);
    loadCircles(document.getElementById('circles-panel'));
  }
});


// Settings
async function loadSettings(panel) {
  const settings = await getJSON('/api/settings');

  panel.querySelectorAll('[data-setting]').forEach((box) => {
    box.checked = settings[box.dataset.setting];
  });

  showNotificationState();

  // The buttons that move the example people only make sense on the demo account
  panel.querySelector('.demo-tools').classList.toggle('hidden', !isDemoUser);
}

document.addEventListener('change', async (e) => {
  const setting = e.target.dataset.setting;

  if (!setting) return;

  const res = await send('/api/settings', {
    setting: setting,
    value: e.target.checked
  });

  if (!res.ok) {
    e.target.checked = !e.target.checked;
    return;
  }

  if (setting === 'pauseSharing') {
    document.getElementById('location-status').textContent = e.target.checked
      ? 'Location sharing is paused. Your circle cannot see you.'
      : '';
  }
});

async function runDemo(action) {
  const status = document.getElementById('demo-status');
  const res = await send('/api/demo', { action: action });

  status.textContent = res.data.message || res.data.error || 'Done.';

  refreshCircle();
  pollNotifications().catch(() => {});
}


// Account
async function loadAccount(panel) {
  const account = await getJSON('/api/account');
  const form = panel.querySelector('#account-form');

  ['firstName', 'lastName', 'email', 'phoneNumber'].forEach((field) => {
    form.elements[field].value = account[field];
  });
}

async function saveAccount(form) {
  const status = document.getElementById('account-status');

  const res = await send('/api/account', {
    firstName: form.elements.firstName.value,
    lastName: form.elements.lastName.value,
    email: form.elements.email.value,
    phoneNumber: form.elements.phoneNumber.value,
    password: form.elements.password.value
  });

  if (!res.ok) {
    status.textContent = res.data.error || 'Could not save your changes.';
    return;
  }

  form.elements.password.value = '';

  status.textContent = 'Saved.';
  document.getElementById('user-name').textContent = res.data.name;
}

async function savePassword(form) {
  const status = document.getElementById('password-status');

  if (form.elements.new.value !== form.elements.repeat.value) {
    status.textContent = 'The new passwords do not match.';
    return;
  }

  const res = await send('/api/password', {
    current: form.elements.current.value,
    new: form.elements.new.value
  });

  if (!res.ok) {
    status.textContent = res.data.error || 'Could not change the password.';
    return;
  }

  form.reset();
  status.textContent = 'Password changed.';
}


// Notifications list
async function loadNotifications(panel) {
  const data = await getJSON('/api/notifications');
  const list = panel.querySelector('#notification-list');

  if (data.items.length === 0) {
    list.innerHTML = '<p class="muted">No notifications yet.</p>';
    return;
  }

  list.innerHTML = data.items.map((n) => `
    <div class="list-item${n.read ? '' : ' unread'}">
      <div>
        ${escapeHTML(n.message)}<br>
        <span class="muted">${timeAgo(n.time)}</span>
      </div>
    </div>
  `).join('');

  // Showing them counts as reading them
  if (data.unread > 0) {
    await send('/api/notifications/read', {});
    showUnread(0);
  }
}

async function clearNotifications() {
  if (!confirm('Delete all your notifications?')) return;

  const res = await send('/api/notifications', undefined, 'DELETE');

  if (res.ok) {
    showUnread(0);
    loadNotifications(document.getElementById('notifications-panel'));
  }
}


// Places
async function loadPlaces(panel) {
  const places = await getJSON('/api/places');
  const list = panel.querySelector('#place-list');

  loadedPlaces = places;

  if (places.length === 0) {
    list.innerHTML = '<p class="muted">No places yet.</p>';
  } else {
    list.innerHTML = places.map((p) => `
      <div class="list-item">
        <div>
          <strong>${escapeHTML(p.name)}</strong><br>
          <span class="muted">
            ${escapeHTML(p.circleName)}, ${Math.round(p.radius)} m${p.address ? ', ' + escapeHTML(p.address) : ''}
          </span>
        </div>
        ${p.canDelete ? `<div class="button-row">
          <button type="button" class="small-button" data-edit-place="${p.placeId}">Edit</button>
          <button type="button" class="small-button" data-delete-place="${p.placeId}">Delete</button>
        </div>` : ''}
      </div>
    `).join('');
  }

  showPlaceView('list');
}

function showPlaceView(view) {
  document.getElementById('place-list-view').classList.toggle('hidden', view !== 'list');
  document.getElementById('place-form').classList.toggle('hidden', view !== 'form');
}

// With a place it edits that place, without one it makes a new place
function openPlaceForm(place) {
  const form = document.getElementById('place-form');

  form.reset();
  form.elements.circleId.innerHTML = circleSelect.innerHTML;
  form.elements.circleId.value = circleSelect.value;

  draftSpot = null;
  draftLayer.clearLayers();
  document.getElementById('place-spot').textContent = 'No spot chosen yet.';
  document.getElementById('place-error').textContent = '';

  editingPlaceId = place ? place.placeId : null;
  form.elements.circleId.disabled = Boolean(place);  // a place stays in its circle

  if (place) {
    form.elements.circleId.value = place.circleId;
    form.elements.name.value = place.name;
    form.elements.radius.value = Math.round(place.radius);
    form.elements.address.value = place.address || '';
    setDraft(place.lat, place.lng);
  }

  showPlaceView('form');
}

function setDraft(lat, lng) {
  draftSpot = { lat: lat, lng: lng };

  draftLayer.clearLayers();
  L.circleMarker([lat, lng], { radius: 8, color: '#1d4ed8' }).addTo(draftLayer);

  document.getElementById('place-spot').textContent =
    'Chosen spot: ' + lat.toFixed(5) + ', ' + lng.toFixed(5);
}

function startPicking() {
  picking = true;
  document.getElementById('places-panel').classList.add('hidden');
  pickHint.classList.remove('hidden');
}

function stopPicking(showPanelAgain) {
  if (!picking) return;

  picking = false;
  pickHint.classList.add('hidden');

  if (showPanelAgain) {
    document.getElementById('places-panel').classList.remove('hidden');
  }
}

map.on('click', (e) => {
  if (picking) {
    setDraft(e.latlng.lat, e.latlng.lng);
    stopPicking(true);
  } else {
    routeLayer.clearLayers();
  }
});

// Looks an address up with OpenStreetMap's free search
async function findAddress() {
  const form = document.getElementById('place-form');
  const error = document.getElementById('place-error');
  const address = form.elements.address.value.trim();

  if (!address) {
    error.textContent = 'Type an address first.';
    return;
  }

  error.textContent = 'Searching...';

  try {
    const res = await fetch(
      'https://nominatim.openstreetmap.org/search?format=json&limit=1&q=' +
      encodeURIComponent(address)
    );
    const found = await res.json();

    if (found.length === 0) {
      error.textContent = 'Address not found.';
      return;
    }

    const lat = Number(found[0].lat);
    const lng = Number(found[0].lon);

    setDraft(lat, lng);
    map.setView([lat, lng], 16);
    error.textContent = '';
  } catch {
    error.textContent = 'Could not search for the address right now.';
  }
}

async function savePlace(form) {
  const error = document.getElementById('place-error');

  if (!draftSpot && form.elements.address.value.trim()) {
    await findAddress();
  }

  if (!draftSpot) {
    if (!form.elements.address.value.trim()) {
      error.textContent = 'Choose a spot: click the map or find an address.';
    }
    return;
  }

  const circleId = Number(form.elements.circleId.value);

  const place = {
    name: form.elements.name.value,
    circleId: circleId,
    radius: Number(form.elements.radius.value),
    address: form.elements.address.value,
    lat: draftSpot.lat,
    lng: draftSpot.lng
  };

  const res = editingPlaceId === null
    ? await send('/api/places', place)
    : await send('/api/places/' + editingPlaceId, place, 'PUT');

  if (!res.ok) {
    error.textContent = res.data.error || 'Could not save the place.';
    return;
  }

  const spot = draftSpot;

  draftSpot = null;
  editingPlaceId = null;
  draftLayer.clearLayers();

  // Show the circle the place belongs to, with the new place on the map
  circleSelect.value = circleId;
  await showCircle(circleId, false);
  map.setView([spot.lat, spot.lng], 16);

  await showPanel('places');
}

async function deletePlace(placeId) {
  if (!confirm('Delete this place?')) return;

  const res = await send('/api/places/' + placeId, undefined, 'DELETE');

  if (res.ok) {
    await showPanel('places');
    refreshCircle();
  }
}

// Whether the browser lets this site show system notifications
function showNotificationState() {
  const text = document.getElementById('browser-notify-status');
  const button = document.getElementById('enable-notifications');

  if (!text) return;

  button.classList.add('hidden');

  if (!('Notification' in window)) {
    text.textContent = "This browser can't show system notifications.";
  } else if (Notification.permission === 'granted') {
    text.textContent = 'On. You get a system notification when this tab is in the background.';
  } else if (Notification.permission === 'denied') {
    text.textContent = 'Blocked. Allow notifications for this site in your browser settings.';
  } else {
    text.textContent = 'Off. Turn them on to get system notifications when this tab is in the background.';
    button.classList.remove('hidden');
  }
}

async function enableNotifications() {
  const answer = await Notification.requestPermission();

  if (answer === 'granted') {
    new Notification('Safety Circles', { body: 'Notifications are on.' });
  }

  showNotificationState();
}

async function logOut() {
  await send('/api/logout');
  window.location.href = '/';
}

function runAction(action) {
  if (action === 'new-place') openPlaceForm();
  if (action === 'clear-notifications') clearNotifications();
  if (action === 'cancel-place') showPanel('places');
  if (action === 'pick-place') startPicking();
  if (action === 'cancel-pick') stopPicking(true);
  if (action === 'find-address') findAddress();
  if (action === 'log-out') logOut();
  if (action === 'enable-notifications') enableNotifications();
}


// Manage circle
let managedCircleId = null;
let circleMessage = '';

// Opening the panel starts on the circle that is picked on the map
function openCircles(panel) {
  managedCircleId = Number(circleSelect.value) || null;
  return loadCircles(panel);
}

async function loadCircles(panel) {
  const data = await getJSON('/api/manage');
  const message = circleMessage;
  circleMessage = '';

  // Shows the circle picked in this panel, or else the one on the map
  const wanted = managedCircleId || Number(circleSelect.value);
  const circle = data.circles.find((c) => c.circleId === wanted) || data.circles[0];
  managedCircleId = circle ? circle.circleId : null;

  let html = message ? `<p class="muted">${escapeHTML(message)}</p>` : '';

  if (data.invites.length > 0) {
    html += '<h3>Invites for you</h3>' + data.invites.map((i) => `
      <div class="list-item">
        <div>${escapeHTML(i.from)} invited you to <strong>${escapeHTML(i.name)}</strong></div>
        <div class="button-row">
          <button type="button" class="small-button" data-circle-action="accept-invite" data-circle="${i.circleId}">Accept</button>
          <button type="button" class="small-button" data-circle-action="decline-invite" data-circle="${i.circleId}">Decline</button>
        </div>
      </div>
    `).join('');
  }

  if (circle) html += circleHTML(data.circles, circle);

  html += `
    <h3>Create a circle</h3>
    <form class="form" data-circle-form="create">
      <input type="text" name="name" maxlength="50" placeholder="Circle name" required />
      <button type="submit" class="primary-button">Create circle</button>
    </form>

    <h3>Join a circle</h3>
    <p class="muted">Ask a member for the invite code. The owner has to approve you.</p>
    <form class="form" data-circle-form="join">
      <input type="text" name="code" maxlength="12" placeholder="Invite code" required />
      <button type="submit" class="primary-button">Ask to join</button>
    </form>
  `;

  if (data.waiting.length > 0) {
    html += '<p class="muted">Waiting for approval: ' +
      data.waiting.map((w) => escapeHTML(w.name)).join(', ') + '</p>';
  }

  panel.querySelector('#circles-content').innerHTML = html;
}

// The members, code and controls of one circle
function circleHTML(circles, circle) {
  const id = circle.circleId;

  let html = `
    <label>Circle
      <select id="manage-circle-select">
        ${circles.map((c) => `<option value="${c.circleId}"${c.circleId === id ? ' selected' : ''}>${escapeHTML(c.name)}</option>`).join('')}
      </select>
    </label>

    <p class="muted">Invite code</p>
    <div class="code-box">${escapeHTML(circle.code)}</div>
    ${circle.isOwner ? `<button type="button" class="small-button" data-circle-action="new-code" data-circle="${id}">Make a new code</button>` : ''}

    <label class="check-row">
      <input type="checkbox" data-circle-mute="${id}"${circle.muted ? ' checked' : ''} />
      Mute arrival, battery and drive notifications from this circle
    </label>
    <p class="muted">SOS alerts always come through.</p>

    <h3>Members</h3>
  `;

  html += circle.members.map((m) => `
    <div class="list-item">
      <div>${escapeHTML(m.name)} <span class="muted">${m.isOwner ? 'Owner' : ''}${m.isYou ? ' (you)' : ''}</span></div>
      ${circle.isOwner && !m.isOwner
        ? `<button type="button" class="small-button" data-circle-action="remove" data-circle="${id}" data-user="${m.userId}" data-name="${escapeHTML(m.name)}">Remove</button>`
        : ''}
    </div>
  `).join('');

  if (circle.requests.length > 0) {
    html += '<h3>Asking to join</h3>' + circle.requests.map((r) => `
      <div class="list-item">
        <div>${escapeHTML(r.name)}</div>
        <div class="button-row">
          <button type="button" class="small-button" data-circle-action="accept-request" data-circle="${id}" data-user="${r.userId}">Accept</button>
          <button type="button" class="small-button" data-circle-action="decline-request" data-circle="${id}" data-user="${r.userId}">Decline</button>
        </div>
      </div>
    `).join('');
  }

  html += `
    <h3>Invite someone</h3>
    <form class="form" data-circle-form="invite" data-circle="${id}">
      <input type="text" name="who" placeholder="Their email or phone number" required />
      <button type="submit" class="primary-button">Send invite</button>
    </form>
  `;

  if (circle.isOwner) {
    html += `
      <h3>Circle settings</h3>
      <form class="form" data-circle-form="rename" data-circle="${id}">
        <input type="text" name="name" maxlength="50" value="${escapeHTML(circle.name)}" required />
        <button type="submit" class="small-button">Rename</button>
      </form>
      <button type="button" class="danger-button" data-circle-action="delete" data-circle="${id}" data-name="${escapeHTML(circle.name)}">Delete circle</button>
    `;
  } else {
    html += `<button type="button" class="danger-button" data-circle-action="leave" data-circle="${id}" data-name="${escapeHTML(circle.name)}">Leave circle</button>`;
  }

  return html;
}

// Shows what happened, then refreshes the panel and the map
async function circlesChanged(res, note, selectId) {
  circleMessage = res.ok ? note : (res.data.error || 'That did not work.');
  await reloadCircles(selectId);
  await loadCircles(document.getElementById('circles-panel'));
}

async function circleAction(button) {
  const action = button.circleAction;
  const url = '/api/circles/' + button.circle;

  if (action === 'accept-invite' || action === 'decline-invite') {
    const accept = action === 'accept-invite';
    const res = await send('/api/invites/' + button.circle, { accept: accept });
    circlesChanged(res, accept ? 'You joined the circle.' : 'Invite declined.');
  }

  if (action === 'accept-request' || action === 'decline-request') {
    const accept = action === 'accept-request';
    const res = await send(url + '/requests/' + button.user, { accept: accept });
    circlesChanged(res, accept ? 'They are in the circle now.' : 'Request declined.');
  }

  if (action === 'new-code') {
    const res = await send(url + '/code', {});
    circlesChanged(res, 'The old code no longer works.');
  }

  if (action === 'remove' && confirm('Remove ' + button.name + ' from the circle?')) {
    const res = await send(url + '/members/' + button.user, undefined, 'DELETE');
    circlesChanged(res, button.name + ' was removed.');
  }

  if (action === 'leave' && confirm('Leave ' + button.name + '?')) {
    const res = await send(url + '/leave', {});
    managedCircleId = null;
    circlesChanged(res, 'You left ' + button.name + '.');
  }

  if (action === 'delete' && confirm('Delete ' + button.name + '? Its places and alerts are deleted too.')) {
    const res = await send(url, undefined, 'DELETE');
    managedCircleId = null;
    circlesChanged(res, button.name + ' was deleted.');
  }
}

async function circleForm(form) {
  const kind = form.dataset.circleForm;
  const field = form.elements[0].value;

  if (kind === 'create') {
    const res = await send('/api/circles', { name: field });
    managedCircleId = res.data.circleId || managedCircleId;
    circlesChanged(res, 'Circle created.', res.data.circleId);
  }

  if (kind === 'join') {
    const res = await send('/api/circles/join', { code: field });
    const note = res.data.joined
      ? 'You joined ' + res.data.name + '.'
      : 'Request sent. The owner of ' + res.data.name + ' has to approve it.';
    circlesChanged(res, note);
  }

  if (kind === 'invite') {
    const res = await send('/api/circles/' + form.dataset.circle + '/invite', { who: field });
    circlesChanged(res, res.data.message);
  }

  if (kind === 'rename') {
    const res = await send('/api/circles/' + form.dataset.circle + '/rename', { name: field });
    circlesChanged(res, 'Renamed.');
  }
}


// Route history of one person
async function openRoutes(userId) {
  routesUserId = userId;
  map.closePopup();
  await showPanel('routes');
}

// Address with coordinates, e.g. "123 Main St, Clayton (38.64, -90.31)"
function placeText(address, spot) {
  const coords = spot.lat.toFixed(4) + ', ' + spot.lng.toFixed(4);

  return address
    ? escapeHTML(address) + ' (' + coords + ')'
    : coords + ' (finding address...)';
}

async function loadRoutes(panel) {
  const data = await getJSON('/api/users/' + routesUserId + '/routes');
  const list = panel.querySelector('#route-list');

  loadedRoutes = data.routes;
  routesAreMine = data.mine;
  panel.querySelector('#routes-title').textContent = data.name + "'s route history";

  if (data.routes.length === 0) {
    list.innerHTML = '<p class="muted">No drives in the last 60 days.</p>';
    return;
  }

  list.innerHTML = data.routes.map((r) => {
    const when = new Date(r.startTime).toLocaleString([], {
      weekday: 'short',
      month: 'short',
      day: 'numeric',
      hour: 'numeric',
      minute: '2-digit'
    });
    const minutes = Math.max(1, Math.round(r.seconds / 60));
    const duration = minutes >= 60
      ? Math.floor(minutes / 60) + ' h ' + (minutes % 60) + ' min'
      : minutes + ' min';

    return `
      <div class="list-item">
        <div>
          <strong>${when}${r.active ? ' (in progress)' : ''}</strong><br>
          <span class="muted">
            ${r.miles.toFixed(1)} mi, ${duration}, top speed ${Math.round(r.topSpeed)} mph
          </span><br>
          <span class="muted">From: ${placeText(r.startAddress, r.start)}</span><br>
          <span class="muted">To: ${r.active ? 'still driving' : placeText(r.endAddress, r.end)}</span>
        </div>
        <div class="button-row">
          <button type="button" class="small-button" data-show-route="${r.routeId}">Show</button>
          ${routesAreMine && !r.active ? `<button type="button" class="small-button" data-delete-route="${r.routeId}">Delete</button>` : ''}
        </div>
      </div>
    `;
  }).join('');
}

async function deleteRoute(routeId) {
  if (!confirm('Delete this drive? It disappears for your circle too.')) return;

  const res = await send('/api/routes/' + routeId, undefined, 'DELETE');

  if (res.ok) {
    routeLayer.clearLayers();
    await showPanel('routes');
  }
}

// Draws a drive on the map, following the path that was saved
async function showRoute(routeId) {
  const route = loadedRoutes.find((r) => r.routeId === routeId);

  if (!route) return;

  const data = await getJSON('/api/routes/' + routeId);
  let line = data.points.map((pt) => [pt.lat, pt.lng]);

  if (line.length < 2) {
    line = [[route.start.lat, route.start.lng], [route.end.lat, route.end.lng]];
  }

  showPanel('map');

  routeLayer.clearLayers();
  L.polyline(line, { color: '#1d4ed8', weight: 4 }).addTo(routeLayer);
  L.circleMarker(line[0], { radius: 7, color: 'green' })
    .bindTooltip('Start', { permanent: true }).addTo(routeLayer);
  L.circleMarker(line[line.length - 1], { radius: 7, color: 'red' })
    .bindTooltip('End', { permanent: true }).addTo(routeLayer);

  map.fitBounds(line, { padding: [120, 200], maxZoom: 16 });
}
