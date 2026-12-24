// Draw the own garden on a map: corners of the lawn and the place of the dock.
// Map library: Leaflet (leaflet/, BSD 2-Clause). Saved by index.cgi as JSON.
(function () {
	var box = document.getElementById('mow-garden'), start = JSON.parse(box.getAttribute('data-start'));
	var el = function (id) { return document.getElementById('mow-' + id); };
	var saved = start.garden, corners = [], dock = null, mode = 'lawn', background;

	var map = L.map(el('canvas'), { maxZoom: 21 });
	var street = L.tileLayer(start.tiles, { maxNativeZoom: 19, maxZoom: 21, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>' });
	var aerial = L.tileLayer(start.aerial, { maxNativeZoom: 19, maxZoom: 21, bounds: [[46.35, 8.78], [49.04, 17.5]], attribution: 'Datenquelle: <a href="https://basemap.at" target="_blank" rel="noopener">basemap.at</a>' });
	map.attributionControl.setPrefix('<a href="https://leafletjs.com" target="_blank" rel="noopener">Leaflet</a>');
	var shape = L.polygon([], { color: '#12733f', weight: 3, fillColor: '#5fc781', fillOpacity: .45, interactive: false }).addTo(map);

	function icon(name, size) { return L.divIcon({ className: 'mow-' + name, iconSize: [size, size] }); }
	function value(marker) { var p = marker.getLatLng().wrap(); return [+p.lat.toFixed(7), +p.lng.toFixed(7)]; }

	// Area on the globe in square metres
	function area(points) {
		var sum = 0, rad = Math.PI / 180;
		points.forEach(function (p, i) {
			var q = points[(i + 1) % points.length];
			sum += (q[1] - p[1]) * rad * (2 + Math.sin(p[0] * rad) + Math.sin(q[0] * rad));
		});
		return Math.abs(sum * 6378137 * 6378137 / 2);
	}

	function refresh() {
		var points = corners.map(value), done = points.length > 2;
		shape.setLatLngs(points);
		el('save').disabled = !done;
		el('undo').disabled = el('clear').disabled = !points.length;
		el('area').hidden = !done;
		if (done) el('area').querySelector('strong').textContent = Math.round(area(points)).toLocaleString(start.lang);
		el('value').value = JSON.stringify({ lawn: points, dock: dock && value(dock), aerial: background === aerial ? 1 : 0 });
	}
	function addCorner(at) {
		corners.push(L.marker(at, { icon: icon('corner', 22), draggable: true }).on('drag', refresh).addTo(map));
	}
	function setDock(at) {
		if (dock) dock.setLatLng(at);
		else dock = L.marker(at, { icon: icon('station', 38), draggable: true, zIndexOffset: 500 }).on('drag', refresh).addTo(map);
	}
	function use(next) {
		mode = next;
		el('lawn').setAttribute('aria-pressed', mode === 'lawn');
		el('dock').setAttribute('aria-pressed', mode === 'dock');
		el('help').textContent = box.getAttribute('data-help-' + mode);
	}

	// The aerial view ends at the border, so the map stays below it
	function show(next) {
		background = next;
		street.addTo(map);
		if (next === aerial) aerial.addTo(map); else aerial.remove();
		el('street').setAttribute('aria-pressed', next === street);
		el('aerial').setAttribute('aria-pressed', next === aerial);
		refresh();
	}

	map.on('click', function (e) { if (mode === 'dock') setDock(e.latlng); else addCorner(e.latlng); refresh(); });
	el('street').onclick = function () { show(street); };
	el('aerial').onclick = function () { show(aerial); };
	el('lawn').onclick = function () { use('lawn'); };
	el('dock').onclick = function () { use('dock'); };
	el('undo').onclick = function () { corners.pop().remove(); refresh(); };
	el('clear').onclick = function () {
		corners.forEach(function (m) { m.remove(); });
		corners = [];
		if (dock) dock.remove();
		dock = null;
		use('lawn');
		refresh();
	};

	if (saved) {
		saved.lawn.forEach(addCorner);
		setDock(saved.dock);
	}
	// LoxBerry shows the page after this script has run, before that the map has no size
	var placed = false;
	new ResizeObserver(function () {
		if (!el('canvas').clientWidth) return;
		map.invalidateSize(false);
		if (placed) return;
		placed = true;
		if (saved) map.fitBounds(L.latLngBounds(saved.lawn.concat([saved.dock])).pad(.25), { animate: false });
		else if (start.station) map.setView(start.station, 19);
		else map.setView([48.5, 12], 5);
		show(saved && saved.aerial ? aerial : street);
	}).observe(el('canvas'));

	// Search only when asked to, coordinates are not sent anywhere
	function found(text, at) {
		var row = document.createElement(at ? 'button' : 'p');
		row.textContent = text;
		if (at) {
			row.type = 'button';
			row.className = 'mow-btn';
			row.onclick = function () { el('found').textContent = ''; map.setView(at, 19); };
		}
		el('found').appendChild(row);
	}
	el('find').addEventListener('submit', function (e) {
		e.preventDefault();
		var text = el('place').value.trim(), at = text.match(/(-?\d{1,2}\.\d+)\s*[,;\s]\s*(-?\d{1,3}\.\d+)/);
		el('found').textContent = '';
		if (!text) return;
		if (at) { map.setView([+at[1], +at[2]], 19); return; }
		fetch(start.search + '?limit=5&lang=' + start.lang + '&q=' + encodeURIComponent(text)).then(function (r) { if (!r.ok) throw r.status; return r.json(); }).then(function (answer) {
			var places = (answer.features || []).map(function (f) {
				var p = f.properties, street = [p.street, p.housenumber].filter(Boolean).join(' ');
				return { text: [p.name, street, [p.postcode, p.city || p.county].filter(Boolean).join(' '), p.country].filter(function (t, i, all) { return t && all.indexOf(t) === i; }).join(', '), at: [f.geometry.coordinates[1], f.geometry.coordinates[0]] };
			});
			if (places.length === 1) map.setView(places[0].at, 19);
			else if (places.length) places.forEach(function (p) { found(p.text, p.at); });
			else found(box.getAttribute('data-nothing'));
		}).catch(function () { found(box.getAttribute('data-nosearch')); });
	});
})();
