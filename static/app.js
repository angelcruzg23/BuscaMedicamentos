const searchInput = document.getElementById("searchInput");
const resultsSection = document.getElementById("results");
const helpSection = document.getElementById("helpSection");
const srAnnounce = document.getElementById("srAnnounce");

// --- Accesibilidad: anuncios para lectores de pantalla ---
function announce(message) {
  srAnnounce.textContent = "";
  requestAnimationFrame(() => { srAnnounce.textContent = message; });
}

// --- Geolocalización ---
let userLat = null;
let userLng = null;

function requestLocation() {
  if (!navigator.geolocation) return;
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      userLat = pos.coords.latitude;
      userLng = pos.coords.longitude;
    },
    () => {}
  );
}

function calculateDistance(lat, lng) {
  if (userLat === null || userLng === null) return null;
  const R = 6371;
  const dLat = ((lat - userLat) * Math.PI) / 180;
  const dLng = ((lng - userLng) * Math.PI) / 180;
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos((userLat * Math.PI) / 180) *
      Math.cos((lat * Math.PI) / 180) *
      Math.sin(dLng / 2) ** 2;
  return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

function formatDistance(km) {
  if (km < 1) return `${Math.round(km * 1000)} m`;
  return `${km.toFixed(1)} km`;
}

requestLocation();

// --- Búsqueda (Paso 1: Sugerencias) ---
function handleSearch(e) {
  e.preventDefault();
  const query = searchInput.value.trim();
  if (!query) {
    announce("Escriba el nombre de un medicamento para buscar.");
    searchInput.focus();
    return;
  }
  helpSection.classList.add("hidden");
  resultsSection.classList.remove("hidden");
  resultsSection.innerHTML =
    '<div class="loading" role="status" aria-label="Buscando">Buscando medicamento</div>';
  announce("Buscando medicamento, por favor espere.");

  fetch(`/api/medicines?q=${encodeURIComponent(query)}`)
    .then((res) => res.json())
    .then((data) => renderSuggestions(data.results, data.interpreted, query))
    .catch(() => {
      resultsSection.innerHTML =
        '<div class="no-results" role="alert"><p>Error al buscar. Intente de nuevo.</p></div>';
      announce("Error al buscar. Intente de nuevo.");
    });
}

function renderSuggestions(medicines, interpreted, originalQuery) {
  if (!medicines.length) {
    resultsSection.innerHTML = `
      <div class="no-results" role="status">
        <div class="icon" aria-hidden="true">&#128270;</div>
        <p>No se encontraron medicamentos para "<strong>${originalQuery}</strong>".</p>
        <p>Intente con otro nombre.</p>
      </div>`;
    announce(`No se encontraron medicamentos para ${originalQuery}.`);
    searchInput.focus();
    return;
  }

  // Si solo hay 1 resultado, ir directo al detalle
  if (medicines.length === 1) {
    loadDetail(medicines[0].id, interpreted);
    return;
  }

  let banner = "";
  if (interpreted) {
    banner = `<div class="ai-banner" role="status">
      Buscaste "<strong>${originalQuery}</strong>" &mdash; encontramos estas opciones:
    </div>`;
  }

  const cards = medicines
    .map(
      (m) => `
    <button class="suggestion-card"
            onclick="loadDetail(${m.id}, null)"
            aria-label="${m.nombre}, ${m.principioActivo}, ${m.presentacion}, desde ${formatPrice(m.precioMinimo)}. Presione para ver farmacias.">
      <img src="${m.imagen}" alt="${m.nombre}" class="suggestion-img" aria-hidden="true"
           onerror="this.src='/api/imagen/'+encodeURIComponent(this.alt||'Medicamento')">
      <div class="suggestion-info">
        <div class="suggestion-name">${m.nombre}</div>
        <div class="suggestion-active">${m.principioActivo}</div>
        <div class="suggestion-pres">${m.presentacion}</div>
      </div>
      <div class="suggestion-price">
        <div class="suggestion-desde">Desde</div>
        <div class="suggestion-value">${formatPrice(m.precioMinimo)}</div>
      </div>
      <div class="suggestion-arrow" aria-hidden="true">&#8250;</div>
    </button>`
    )
    .join("");

  resultsSection.innerHTML = `
    <h2 class="suggestions-title" id="suggestionsHeading">Selecciona el medicamento:</h2>
    ${banner}
    <div role="list" aria-labelledby="suggestionsHeading">
      ${cards}
    </div>`;

  announce(`Se encontraron ${medicines.length} medicamentos. Seleccione uno de la lista.`);

  const firstCard = resultsSection.querySelector(".suggestion-card");
  if (firstCard) firstCard.focus();
}

// --- Detalle (Paso 2: Farmacias + precios) ---
function loadDetail(medicineId, interpreted) {
  resultsSection.innerHTML =
    '<div class="loading" role="status" aria-label="Consultando farmacias">Consultando farmacias</div>';
  announce("Consultando farmacias, por favor espere.");

  fetch(`/api/medicines/${medicineId}`)
    .then((res) => res.json())
    .then((med) => renderDetail(med, interpreted))
    .catch(() => {
      resultsSection.innerHTML =
        '<div class="no-results" role="alert"><p>Error al consultar. Intente de nuevo.</p></div>';
      announce("Error al consultar farmacias.");
    });
}

function renderDetail(med, interpreted) {
  const farmacias = med.farmacias.map((f) => {
    const realDist = calculateDistance(f.lat, f.lng);
    return { ...f, realDist };
  });

  farmacias.sort((a, b) => {
    if (a.disponible !== b.disponible) return b.disponible - a.disponible;
    return a.precio - b.precio;
  });

  const backBtn = `<button class="back-btn" onclick="goBack()" aria-label="Volver a la lista de medicamentos">&#8249; Volver</button>`;

  let banner = "";
  if (interpreted) {
    banner = `<div class="ai-banner" role="status">
      Mostrando resultados para <strong>${interpreted}</strong>
    </div>`;
  }

  const sortBtns = `
    <div class="sort-bar" role="toolbar" aria-label="Ordenar farmacias">
      <span class="sort-label" id="sortLabel">Ordenar:</span>
      <button class="sort-btn active" onclick="sortBy('precio', event)" aria-pressed="true" aria-describedby="sortLabel">Precio</button>
      <button class="sort-btn" onclick="sortBy('distancia', event)" aria-pressed="false" aria-describedby="sortLabel">Cercanía</button>
    </div>`;

  const pharmacies = renderPharmacyList(farmacias, med.precioMinimo);
  const disponibles = farmacias.filter((f) => f.disponible).length;

  resultsSection.innerHTML = `
    ${backBtn}
    ${banner}
    <article class="medicine-card" aria-label="Detalle de ${med.nombre}">
      <div class="medicine-header">
        <img src="${med.imagen}" alt="${med.nombre}" class="medicine-img" aria-hidden="true"
             onerror="this.src='/api/imagen/'+encodeURIComponent(this.alt||'Medicamento')">
        <div class="medicine-info">
          <h2>${med.nombre}</h2>
          <div class="principio-activo">${med.principioActivo}</div>
          <div class="presentacion">${med.presentacion}</div>
          <div class="precio-min">Desde ${formatPrice(med.precioMinimo)}</div>
        </div>
      </div>
      ${sortBtns}
      <div id="pharmacyList" role="list" aria-label="Lista de farmacias">
        ${pharmacies}
      </div>
    </article>`;

  window._currentMed = med;
  window._currentFarmacias = farmacias;

  announce(
    `${med.nombre}, desde ${formatPrice(med.precioMinimo)}. Disponible en ${disponibles} farmacias. Ordenadas por precio.`
  );

  const heading = resultsSection.querySelector("h2");
  if (heading) {
    heading.setAttribute("tabindex", "-1");
    heading.focus();
  }
}

function renderPharmacyList(farmacias, precioMinimo) {
  return farmacias
    .map((f) => {
      const isBest = f.precio === precioMinimo;
      const priceClass = isBest ? "pharmacy-price best" : "pharmacy-price";
      const distText = f.realDist !== null ? formatDistance(f.realDist) : (f.distancia || "");
      const bestLabel = isBest ? ' (mejor precio)' : '';
      const stockLabel = f.disponible ? "" : ", sin stock";

      const callBtn = f.disponible
        ? `<a href="tel:${f.telefono}" class="call-btn"
             aria-label="Llamar a ${f.nombre}, teléfono ${f.telefono}">Llamar</a>`
        : `<span class="call-btn disabled" aria-label="Agotado en ${f.nombre}">Agotado</span>`;

      return `
      <div class="pharmacy-item" role="listitem"
           aria-label="${f.nombre}, ${formatPrice(f.precio)}${bestLabel}, a ${distText}${stockLabel}">
        <div class="pharmacy-details">
          <div class="pharmacy-name">${f.nombre}</div>
          <div class="pharmacy-meta">
            <span>${distText}</span>
            ${!f.disponible ? '<span class="no-stock">Sin stock</span>' : ""}
          </div>
        </div>
        <div class="${priceClass}">${formatPrice(f.precio)}</div>
        ${callBtn}
      </div>`;
    })
    .join("");
}

function sortBy(criteria, e) {
  const farmacias = window._currentFarmacias;
  if (!farmacias) return;

  document.querySelectorAll(".sort-btn").forEach((b) => {
    b.classList.remove("active");
    b.setAttribute("aria-pressed", "false");
  });
  e.target.classList.add("active");
  e.target.setAttribute("aria-pressed", "true");

  if (criteria === "precio") {
    farmacias.sort((a, b) => {
      if (a.disponible !== b.disponible) return b.disponible - a.disponible;
      return a.precio - b.precio;
    });
    announce("Farmacias ordenadas por precio, del más bajo al más alto.");
  } else {
    farmacias.sort((a, b) => {
      if (a.disponible !== b.disponible) return b.disponible - a.disponible;
      const da = a.realDist !== null ? a.realDist : parseFloat(a.distancia) || 99;
      const db = b.realDist !== null ? b.realDist : parseFloat(b.distancia) || 99;
      return da - db;
    });
    announce("Farmacias ordenadas por cercanía, de la más cerca a la más lejos.");
  }

  const med = window._currentMed;
  document.getElementById("pharmacyList").innerHTML =
    renderPharmacyList(farmacias, med.precioMinimo);
}

// --- Utilidades ---
function formatPrice(value) {
  if (!value || value === 0) return "Consultar";
  return "$" + value.toLocaleString("es-CO");
}

function goBack() {
  const query = searchInput.value.trim();
  if (query) {
    handleSearch(new Event("submit"));
  }
}

function goHome() {
  helpSection.classList.add("hidden");
  resultsSection.classList.add("hidden");
  resultsSection.innerHTML = "";
  searchInput.value = "";
  searchInput.focus();
  announce("Página de inicio.");
}

function showHelp() {
  resultsSection.classList.add("hidden");
  helpSection.classList.remove("hidden");
  announce("Sección de ayuda. Siga los pasos para usar MediBusca.");
  const heading = helpSection.querySelector("h2");
  if (heading) {
    heading.setAttribute("tabindex", "-1");
    heading.focus();
  }
}
