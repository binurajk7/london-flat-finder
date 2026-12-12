"use strict";

const LINE_INFO = {
  jubilee: { name: "Jubilee", color: "#7b868c" },
  northern: { name: "Northern", color: "#000000" },
  thameslink: { name: "Thameslink", color: "#d6338a" },
  southeastern: { name: "Southeastern", color: "#1f8ec9" },
  southern: { name: "Southern", color: "#4f9a2a" },
};
const NEW_HOURS = 48;
const IDEAL = 1800;
const BUDGET = 2000;

// ---- per-browser state (shortlist / hidden / UI prefs) ----
const store = {
  get(key, fallback) {
    try { const v = localStorage.getItem(key); return v ? JSON.parse(v) : fallback; } catch { return fallback; }
  },
  set(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* private mode */ }
  },
};
const starred = new Set(store.get("lff.starred", []));
const hidden = new Set(store.get("lff.hidden", []));
const prefs = store.get("lff.prefs", {});
const save = () => {
  store.set("lff.starred", [...starred]);
  store.set("lff.hidden", [...hidden]);
};

let data = null;
let activeLines = new Set(Object.keys(LINE_INFO));
let map = null, markerLayer = null;
const markers = new Map();

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const gbp = (n) => "£" + Number(n).toLocaleString("en-GB");

function fmtDate(iso) {
  if (!iso) return null;
  return new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}
function fmtWhen(iso) {
  const d = new Date(iso);
  return d.toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}
function ago(iso) {
  if (!iso) return "";
  const h = (Date.now() - new Date(iso)) / 36e5;
  if (h < 1) return "just now";
  if (h < 24) return `${Math.round(h)}h ago`;
  const d = Math.round(h / 24);
  return d === 1 ? "yesterday" : `${d} days ago`;
}
const isNew = (l) => l.listed_at && (Date.now() - new Date(l.listed_at)) / 36e5 <= NEW_HOURS;

function lineTag(id) {
  const li = LINE_INFO[id] || { name: id, color: "#666" };
  return `<span class="line-tag" style="background:${li.color}">${esc(li.name)}</span>`;
}

function availText(l) {
  if (!l.available) return "Move-in: ask agent";
  const d = new Date(l.available);
  if (d <= new Date()) return "Available now";
  return "Available " + fmtDate(l.available);
}

// ---- filtering / sorting ----
function visible() {
  const q = $("q").value.trim().toLowerCase();
  const f = {
    parking: $("f-parking").checked,
    ideal: $("f-ideal").checked,
    borderline: $("f-borderline").checked,
    stretch: $("f-stretch").checked,
    starred: $("f-starred").checked,
    hidden: $("f-hidden").checked,
  };
  return data.listings.filter((l) => {
    if (l.stretch && !f.stretch) return false;
    if (f.ideal && l.price_pcm > IDEAL) return false;
    if (f.parking && !l.parking) return false;
    if (!f.borderline && l.borderline.length) return false;
    if (f.starred && !starred.has(l.id)) return false;
    if (!f.hidden && hidden.has(l.id)) return false;
    if (!l.commute.some((c) => c.lines.some((x) => activeLines.has(x)))) return false;
    if (q) {
      const hay = [l.address, l.summary, l.agent, ...l.commute.map((c) => c.name)].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

const SORTS = {
  newest: (a, b) => (b.listed_at || "").localeCompare(a.listed_at || ""),
  price: (a, b) => a.price_pcm - b.price_pcm,
  walk: (a, b) => a.commute[0].walk_min - b.commute[0].walk_min || a.commute[0].total_min - b.commute[0].total_min,
  commute: (a, b) => a.commute[0].total_min - b.commute[0].total_min,
  available: (a, b) => (a.available || "9999").localeCompare(b.available || "9999"),
};

// ---- rendering ----
function card(l) {
  const c = l.commute[0];
  const priceClass = l.price_pcm <= IDEAL ? "ideal" : l.price_pcm <= BUDGET ? "ok" : "over";
  const alts = l.commute.slice(1, 3).map((o) => `${esc(o.name)} ${o.walk_min}+${o.train_min} min`).join(" · ");
  const tags = [];
  if (l.parking) tags.push(`<span class="tag parking" title="${esc(l.parking_note || "")}">🅿 PARKING</span>`);
  if (l.status === "gone") tags.push(`<span class="tag gone">Gone from Rightmove ${esc(ago(l.gone_since))}</span>`);
  tags.push(`<span class="tag">${esc(availText(l))}</span>`);
  if (l.furnish && !l.borderline.includes(l.furnish)) tags.push(`<span class="tag">${esc(l.furnish)}</span>`);
  if (l.type) tags.push(`<span class="tag">${esc(l.type)}</span>`);
  for (const b of l.borderline) tags.push(`<span class="tag border">⚠ ${esc(b)}</span>`);
  const maps = `https://www.google.com/maps/search/?api=1&query=${l.lat},${l.lon}`;
  const isStar = starred.has(l.id), isHidden = hidden.has(l.id);
  return `
  <li class="card ${l.status === "gone" ? "gone" : ""} ${isHidden ? "hidden-item" : ""}" id="c-${esc(l.id)}">
    <a class="thumb" href="${esc(l.url)}" target="_blank" rel="noopener">
      ${l.image ? `<img src="${esc(l.image)}" alt="" loading="lazy">` : ""}
      ${isNew(l) ? `<span class="new">NEW</span>` : ""}
    </a>
    <div class="body">
      <div class="head">
        <h2 class="addr"><a href="${esc(l.url)}" target="_blank" rel="noopener"><span class="pin">📍</span>${esc(l.address)}</a></h2>
        <div class="price"><b class="${priceClass}">${gbp(l.price_pcm)} pcm</b>
          ${l.previous_price ? `<s>was ${gbp(l.previous_price)}</s>` : ""}</div>
      </div>
      <div class="commute">
        <span>🚶 <b>${c.walk_min} min</b> to <span class="st">${esc(c.name)}</span></span>
        <span>🚆 <b>${c.train_min} min</b> to London Bridge ${c.lines.map(lineTag).join("")}</span>
        <span>⏱ <b>${c.total_min} min</b> total</span>
      </div>
      ${alts ? `<div class="alt">Also: ${alts}</div>` : ""}
      <div class="facts">${tags.join("")}</div>
      ${l.summary ? `<p class="summary">${esc(l.summary)}</p>` : ""}
      <div class="actions">
        <a class="btn primary" href="${esc(l.url)}" target="_blank" rel="noopener">View on Rightmove ↗</a>
        <a class="btn" href="${maps}" target="_blank" rel="noopener">Map ↗</a>
        <button class="btn star" type="button" data-star="${esc(l.id)}" aria-pressed="${isStar}">${isStar ? "★ Shortlisted" : "☆ Shortlist"}</button>
        <button class="btn" type="button" data-hide="${esc(l.id)}">${isHidden ? "Unhide" : "Hide"}</button>
        <span class="meta">Listed ${esc(ago(l.listed_at))}${l.agent ? " · " + esc(l.agent) : ""}</span>
      </div>
    </div>
  </li>`;
}

function render() {
  const items = visible().sort(SORTS[$("sort").value]);
  const active = items.filter((l) => l.status !== "gone").length;
  const newCount = items.filter(isNew).length;
  $("count").textContent = `${active} listing${active === 1 ? "" : "s"}${newCount ? ` · ${newCount} new in the last 48h` : ""}`;
  $("list").innerHTML = items.length ? items.map(card).join("") :
    `<li class="empty">No listings match these filters. Try “Show borderline” or the stretch budget.</li>`;
  renderMap(items);
  store.set("lff.prefs", {
    sort: $("sort").value, parking: $("f-parking").checked, ideal: $("f-ideal").checked,
    borderline: $("f-borderline").checked, stretch: $("f-stretch").checked, lines: [...activeLines],
  });
}

function renderMap(items) {
  if (!map) return;
  markerLayer.clearLayers();
  markers.clear();
  const pts = [];
  for (const l of items) {
    const color = l.price_pcm <= IDEAL ? "#137a3f" : l.price_pcm <= BUDGET ? "#c77c02" : "#b42318";
    const m = L.circleMarker([l.lat, l.lon], {
      radius: l.parking ? 9 : 7, color: l.parking ? "#1d4ed8" : "#fff", weight: l.parking ? 3 : 1.5,
      fillColor: color, fillOpacity: .9,
    }).bindPopup(`<b>${esc(l.address)}</b><br>${gbp(l.price_pcm)} pcm · ${l.commute[0].total_min} min to London Bridge
      ${l.parking ? "<br>🅿 Parking" : ""}<br><a href="${esc(l.url)}" target="_blank" rel="noopener">Rightmove ↗</a>`);
    m.addTo(markerLayer);
    markers.set(l.id, m);
    pts.push([l.lat, l.lon]);
  }
  if (pts.length) map.fitBounds(pts, { padding: [30, 30], maxZoom: 14 });
}

function setView(view) {
  $("layout").classList.toggle("show-map", view === "map");
  $("v-map").classList.toggle("on", view === "map");
  $("v-list").classList.toggle("on", view !== "map");
  if (view === "map" && !map) {
    map = L.map("map", { scrollWheelZoom: true }).setView([51.5052, -0.0864], 11);
    L.tileLayer("https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png", {
      maxZoom: 19, attribution: "© OpenStreetMap, © CARTO",
    }).addTo(map);
    L.marker([51.5052, -0.0864], { title: "London Bridge" }).addTo(map).bindPopup("<b>London Bridge</b>");
    markerLayer = L.layerGroup().addTo(map);
    render();
  }
  if (map) setTimeout(() => map.invalidateSize(), 50);
}

function renderStatus() {
  const s = data.sources || {};
  const rm = s.rightmove || {};
  const parts = [`Updated <b>${esc(fmtWhen(data.generated_at))}</b> (${esc(ago(data.generated_at))})`];
  parts.push(rm.ok ? `Rightmove <span class="ok">✓</span>` :
    `Rightmove <span class="fail">⚠ ${rm.stations_failed || "?"} station searches failed</span>`);
  if (s.zoopla && !s.zoopla.ok) parts.push(`<span title="${esc(s.zoopla.note || "")}">Zoopla: off</span>`);
  $("status").innerHTML = parts.join(" · ");
}

function buildLineChips() {
  const present = new Set(data.listings.flatMap((l) => l.commute.flatMap((c) => c.lines)));
  $("lineChips").innerHTML = Object.entries(LINE_INFO).filter(([id]) => present.has(id)).map(([id, li]) =>
    `<button type="button" data-line="${id}" aria-pressed="${activeLines.has(id)}"><span class="dot" style="background:${li.color}"></span>${li.name}</button>`
  ).join("");
}

function bind() {
  for (const id of ["sort", "f-parking", "f-ideal", "f-borderline", "f-stretch", "f-starred", "f-hidden"]) {
    $(id).addEventListener("change", render);
  }
  $("q").addEventListener("input", render);
  $("v-list").addEventListener("click", () => setView("list"));
  $("v-map").addEventListener("click", () => setView("map"));
  $("lineChips").addEventListener("click", (e) => {
    const b = e.target.closest("[data-line]");
    if (!b) return;
    const id = b.dataset.line;
    activeLines.has(id) ? activeLines.delete(id) : activeLines.add(id);
    b.setAttribute("aria-pressed", activeLines.has(id));
    render();
  });
  $("list").addEventListener("click", (e) => {
    const s = e.target.closest("[data-star]");
    const h = e.target.closest("[data-hide]");
    if (s) { const id = s.dataset.star; starred.has(id) ? starred.delete(id) : starred.add(id); save(); render(); }
    if (h) { const id = h.dataset.hide; hidden.has(id) ? hidden.delete(id) : hidden.add(id); save(); render(); }
  });
}

function applyPrefs() {
  if (prefs.sort) $("sort").value = prefs.sort;
  for (const [k, id] of [["parking", "f-parking"], ["ideal", "f-ideal"], ["borderline", "f-borderline"], ["stretch", "f-stretch"]]) {
    if (typeof prefs[k] === "boolean") $(id).checked = prefs[k];
  }
  if (Array.isArray(prefs.lines) && prefs.lines.length) activeLines = new Set(prefs.lines);
}

async function init() {
  try {
    const r = await fetch("data/listings.json?t=" + Date.now());
    data = await r.json();
  } catch (e) {
    $("status").textContent = "Could not load listings.";
    $("list").innerHTML = `<li class="empty">No data yet — the first refresh hasn't run.</li>`;
    return;
  }
  applyPrefs();
  renderStatus();
  buildLineChips();
  bind();
  render();
}
init();
