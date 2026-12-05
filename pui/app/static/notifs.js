/* M4 : compteur de non-lues et liste des notifications mis à jour sans recharger la page. */
(function () {
  var INTERVALLE = 5000;
  var lien = document.getElementById('lien-notifs');
  if (!lien) return;
  var titreBase = document.title;
  var dernierId = null; // plus grand id déjà vu (null avant la 1re réponse : pas de toast au chargement)

  function majCompteur(nb) {
    var cloche = lien.querySelector('.cloche');
    if (nb > 0) {
      if (!cloche) { cloche = document.createElement('span'); cloche.className = 'cloche'; lien.appendChild(cloche); }
      cloche.textContent = nb;
      cloche.setAttribute('aria-label', nb + ' non lues');
    } else if (cloche) { cloche.remove(); }
    var page = document.getElementById('nb-non-lues');
    if (page) page.textContent = nb;
    document.title = (nb > 0 ? '(' + nb + ') ' : '') + titreBase;
  }

  function toast(n) {
    var zone = document.getElementById('toasts');
    if (!zone) return;
    var t = document.createElement('div');
    t.className = 'toast';
    t.setAttribute('role', 'status');
    if (n.lien) { var a = document.createElement('a'); a.href = n.lien; a.textContent = n.message; t.appendChild(a); }
    else { t.textContent = n.message; }
    zone.appendChild(t);
    setTimeout(function () { t.remove(); }, 8000);
  }

  function majListe(notifs) {
    var corps = document.getElementById('corps-notifs');
    if (!corps) return;
    corps.textContent = '';
    notifs.forEach(function (n) {
      var tr = document.createElement('tr');
      if (!n.lue) tr.className = 'non-lue';
      var td1 = document.createElement('td');
      if (n.lien) { var a = document.createElement('a'); a.href = n.lien; a.dataset.id = n.id; a.textContent = n.message; td1.appendChild(a); }
      else { td1.textContent = n.message; }
      var td2 = document.createElement('td');
      td2.textContent = n.date;
      var td3 = document.createElement('td');
      td3.className = 'status-cell';
      var etat = document.createElement('span');
      etat.className = 'table-status ' + (n.lue ? 'lue' : 'non-lue');
      etat.textContent = n.lue ? 'Lue' : 'Non lue';
      td3.appendChild(etat);
      tr.appendChild(td1); tr.appendChild(td2); tr.appendChild(td3); corps.appendChild(tr);
    });
    document.getElementById('table-notifs').hidden = notifs.length === 0;
    document.getElementById('vide-notifs').hidden = notifs.length > 0;
  }

  function interroger() {
    if (document.hidden) return;
    fetch('/api/notifications', { credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d) return;
        var maxId = d.notifications.reduce(function (m, n) { return Math.max(m, n.id); }, 0);
        if (dernierId !== null) {
          d.notifications.filter(function (n) { return n.id > dernierId && !n.lue; }).reverse().forEach(toast);
        }
        dernierId = Math.max(dernierId || 0, maxId);
        majCompteur(d.non_lues);
        majListe(d.notifications);
      })
      .catch(function () { /* réseau coupé : on réessaiera au prochain tour */ });
  }

  // Un clic sur une notification la marque comme lue
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a[data-id]');
    if (a) fetch('/api/notifications/' + a.dataset.id + '/lue', { method: 'POST', credentials: 'same-origin', keepalive: true });
  });

  interroger();
  setInterval(interroger, INTERVALLE);
  document.addEventListener('visibilitychange', interroger);
})();
