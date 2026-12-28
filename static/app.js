
const $ = (id) => document.getElementById(id);
const IMG = "https://image.tmdb.org/t/p/w500";

let selectedMood = "";
let genres = [];
let toastTimer;

function toast(message) {
  const el = $("toast");
  el.textContent = message;
  el.classList.add("show");

  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 2400);
}

async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options
  });

  const data = await res.json().catch(() => ({}));

  if (!res.ok) {
    throw new Error(data.error || "Something went wrong. Please try again.");
  }

  return data;
}

function safeText(value = "") {
  return String(value).replace(/[&<>"']/g, c => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  }[c]));
}

function getTitle(item) {
  return item.title || item.name || "Untitled";
}

function getDate(item) {
  return item.release_date || item.first_air_date || "";
}

function getWatchlist() {
  try {
    return JSON.parse(localStorage.getItem("cinematch-watchlist") || "[]");
  } catch {
    return [];
  }
}

function saveWatchlist(list) {
  localStorage.setItem("cinematch-watchlist", JSON.stringify(list));
  renderWatchlist();
}

function keyOf(item) {
  return `${item.media_type}:${item.id}`;
}

function isSaved(item) {
  return getWatchlist().some(x => keyOf(x) === keyOf(item));
}

function toggleSave(item) {
  const list = getWatchlist();
  const index = list.findIndex(x => keyOf(x) === keyOf(item));

  if (index >= 0) {
    list.splice(index, 1);
    toast("Removed from your watchlist");
  } else {
    list.unshift(item);
    toast("Added to your watchlist");
  }

  saveWatchlist(list);
}

function card(item, reason = false) {
  const poster = item.poster_path
    ? `${IMG}${item.poster_path}`
    : "";

  const year = getDate(item).slice(0, 4);
  const score = Number(item.vote_average || 0).toFixed(1);
  const title = getTitle(item);

  return `
    <article class="poster-card" data-id="${item.id}" data-type="${item.media_type}">
      <button
        class="save-btn ${isSaved(item) ? "saved" : ""}"
        title="Save to watchlist"
        data-save="${item.id}"
        data-type="${item.media_type}">
        ${isSaved(item) ? "♥" : "＋"}
      </button>

      ${
        poster
          ? `<img class="poster" src="${poster}" alt="${safeText(title)} poster" loading="lazy">`
          : `<div class="poster poster-placeholder">CineMatch<br>No poster</div>`
      }

      <div class="card-title">${safeText(title)}</div>

      <div class="card-meta">
        <span>${item.media_type === "tv" ? "Series" : "Movie"}${year ? " · " + year : ""}</span>
        <span>★ ${score}</span>
      </div>

      ${
        reason && item.reason
          ? `<div class="reason">${safeText(item.reason)}</div>`
          : ""
      }
    </article>
  `;
}

function renderGrid(target, items, reason = false, empty = "No titles to show yet.") {
  const container = $(target);

  window.currentItems = [
    ...(window.currentItems || []),
    ...items
  ];

  container.innerHTML = items.length
    ? items.map(x => card(x, reason)).join("")
    : `<p class="empty">${safeText(empty)}</p>`;
}

async function loadTrending() {
  try {
    const d = await api("/api/trending");
    renderGrid("trending", d.results || []);
  } catch (e) {
    $("trending").innerHTML = `<p class="empty">${safeText(e.message)}</p>`;
  }
}

async function loadGenres() {
  try {
    const d = await api("/api/genres");

    genres = [...(d.movie || []), ...(d.tv || [])];

    const unique = [
      ...new Map(genres.map(g => [g.id, g])).values()
    ].sort((a, b) => a.name.localeCompare(b.name));

    $("genreSelect").innerHTML =
      '<option value="">All genres</option>' +
      unique.map(g =>
        `<option value="${g.id}">${safeText(g.name)}</option>`
      ).join("");

  } catch (e) {
    console.warn(e);
  }
}

async function discover() {
  $("discoverResults").innerHTML =
    '<div class="loading">Finding titles...</div>';

  try {
    const d = await api(
      `/api/discover?type=${$("discoverType").value}&genre=${$("genreSelect").value}`
    );

    renderGrid("discoverResults", d.results || []);

  } catch (e) {
    $("discoverResults").innerHTML =
      `<p class="empty">${safeText(e.message)}</p>`;
  }
}

async function search() {
  const q = $("searchInput").value.trim();

  if (q.length < 2) {
    toast("Enter at least 2 characters to search");
    return;
  }

  $("discoverResults").innerHTML =
    '<div class="loading">Searching...</div>';

  location.hash = "discover";

  try {
    const d = await api(`/api/search?q=${encodeURIComponent(q)}`);

    renderGrid(
      "discoverResults",
      d.results || [],
      false,
      "No matching titles found."
    );

  } catch (e) {
    $("discoverResults").innerHTML =
      `<p class="empty">${safeText(e.message)}</p>`;
  }
}

async function recommend() {
  const prompt = $("aiPrompt").value.trim();

  if (!prompt && !selectedMood) {
    toast("Describe your vibe or choose a mood");
    return;
  }

  const btn = $("recommendBtn");

  btn.disabled = true;
  btn.textContent = "Finding your matches...";

  $("aiResults").innerHTML =
    '<div class="loading">CineMatch is looking for your next favourite...</div>';

  try {
    const d = await api("/api/recommend", {
      method: "POST",
      body: JSON.stringify({
        prompt,
        mood: selectedMood,
        type: $("aiType").value
      })
    });

    // Corrected: Backend returns "recommendations", not "results".
    renderGrid(
      "aiResults",
      d.recommendations || [],
      true,
      d.message || "No recommendations found."
    );

  } catch (e) {
    $("aiResults").innerHTML =
      `<p class="empty">${safeText(e.message)}</p>`;
  } finally {
    btn.disabled = false;
    btn.innerHTML = 'Find recommendations <span>→</span>';
  }
}

function renderWatchlist() {
  renderGrid(
    "watchlistResults",
    getWatchlist(),
    false,
    "Your watchlist is empty. Save a title using the bookmark button."
  );
}

async function showDetails(item) {
  $("modalContent").innerHTML =
    '<div class="loading">Loading title details and watch options...</div>';

  $("modal").classList.add("open");

  let providers = {
    groups: [],
    region: "IN"
  };

  try {
    providers = await api(
      `/api/providers/${item.media_type}/${item.id}?region=IN`
    );
  } catch (e) {
    providers.error = e.message;
  }

  const poster = item.poster_path
    ? `${IMG}${item.poster_path}`
    : "";

  const groups = (providers.groups || []).map(g => `
    <div class="provider-group">
      <h4>${safeText(g.label)}</h4>
      <div class="provider-list">
        ${g.providers.map(p => `
          <span class="provider">
            ${p.logo ? `<img src="${p.logo}" alt="">` : ""}
            ${safeText(p.name)}
          </span>
        `).join("")}
      </div>
    </div>
  `).join("");

  $("modalContent").innerHTML = `
    <div class="detail-layout">

      ${
        poster
          ? `<img src="${poster}" alt="">`
          : `<div class="poster poster-placeholder">No poster</div>`
      }

      <div>
        <p class="eyebrow">
          ${item.media_type === "tv" ? "SERIES" : "MOVIE"}
          · ${safeText(getDate(item).slice(0, 4))}
        </p>

        <h2>${safeText(getTitle(item))}</h2>

        <p>★ ${Number(item.vote_average || 0).toFixed(1)} / 10</p>

        <p>${safeText(item.overview || "No description available.")}</p>

        <button class="btn primary small" id="detailSave">
          ${isSaved(item) ? "Remove from watchlist" : "Add to watchlist"}
        </button>

        <div class="provider-group">
          <h4>WHERE TO WATCH · INDIA</h4>

          ${
            providers.error
              ? `<p>${safeText(providers.error)}</p>`
              : groups || "<p class='subtle'>No streaming provider data found for India. Availability may not be listed by TMDB.</p>"
          }

          ${
            providers.link
              ? `<p><a class="subtle" href="${providers.link}" target="_blank" rel="noopener">View provider details ↗</a></p>`
              : ""
          }
        </div>
      </div>
    </div>
  `;

  $("detailSave").addEventListener("click", () => {
    toggleSave(item);

    $("detailSave").textContent = isSaved(item)
      ? "Remove from watchlist"
      : "Add to watchlist";
  });
}

document.addEventListener("click", e => {
  const save = e.target.closest("[data-save]");

  if (save) {
    e.stopPropagation();

    const id = Number(save.dataset.save);
    const type = save.dataset.type;

    const item = [
      ...getWatchlist(),
      ...(window.currentItems || [])
    ].find(x => x.id === id && x.media_type === type);

    if (item) {
      toggleSave(item);
    } else {
      toast("Open the title first, then save it.");
    }

    return;
  }

  const c = e.target.closest(".poster-card");

  if (c) {
    const id = Number(c.dataset.id);
    const type = c.dataset.type;
    const item = findVisibleItem(id, type);

    if (item) showDetails(item);
  }
});

function findVisibleItem(id, type) {
  const sources = [
    getWatchlist(),
    window.currentItems || []
  ];

  for (const source of sources) {
    const found = source.find(
      x => x.id === id && x.media_type === type
    );

    if (found) return found;
  }

  const el = document.querySelector(
    `.poster-card[data-id="${id}"][data-type="${type}"]`
  );

  if (el) {
    return {
      id,
      media_type: type,
      title: el.querySelector(".card-title")?.textContent || "Title",
      poster_path: null,
      overview: ""
    };
  }

  return null;
}

$("searchBtn").addEventListener("click", search);

$("searchInput").addEventListener("keydown", e => {
  if (e.key === "Enter") search();
});

$("discoverBtn").addEventListener("click", discover);

$("recommendBtn").addEventListener("click", recommend);

$("moods").addEventListener("click", e => {
  const b = e.target.closest(".mood");

  if (!b) return;

  document.querySelectorAll(".mood").forEach(x =>
    x.classList.remove("active")
  );

  b.classList.add("active");
  selectedMood = b.dataset.mood;
});

$("modalClose").addEventListener("click", () =>
  $("modal").classList.remove("open")
);

$("modal").addEventListener("click", e => {
  if (e.target === $("modal")) {
    $("modal").classList.remove("open");
  }
});

loadTrending();
loadGenres();
renderWatchlist();
