/* News page: add any stories in /data/news.json that aren't on the page.
   The stories already on the page stay as the fallback if the file doesn't load. */
(function () {
  var main = document.getElementById('v-news');
  if (!main) return;
  var secs = Array.prototype.slice.call(main.querySelectorAll('section.nmonth'));
  if (!secs.length) return;
  var ES = (document.documentElement.lang || '').toLowerCase().indexOf('es') === 0;
  // Stories we choose not to list (candidate profiles, for neutrality).
  var SKIP = [
    'https://evanstonroundtable.com/2026/12/07/i-really-want-us-to-stop-governing-from-a-place-of-fear-and-crisis-robin-telander-on-why-shes-running-for-district-65-school-board/'
  ];
  var GROUP = { 'FOIA Gras': 'pr', 'Legion of Data Nerds': 'pr' };
  var MON_EN = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  var MONF_EN = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  var MON_ES = ['ene.', 'feb.', 'mar.', 'abr.', 'may.', 'jun.', 'jul.', 'ago.', 'sep.', 'oct.', 'nov.', 'dic.'];
  var MONF_ES = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre'];

  function groupFor(source) {
    if (GROUP[source]) return GROUP[source];
    if (/Evanston|Northwestern|Evanstonian/i.test(source)) return 'ev';
    return 'ch';
  }
  function el(tag, attrs, text) {
    var n = document.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (k) { n.setAttribute(k, attrs[k]); });
    if (text != null) n.textContent = text;
    return n;
  }
  function monthKey(h3) {
    var t = h3.textContent;
    var names = ES ? MONF_ES : MONF_EN;
    for (var i = 0; i < 12; i++) {
      if (t.indexOf(names[i]) === 0) return t.replace(/\D/g, '') + '-' + String(i + 1).padStart(2, '0');
    }
    return '';
  }
  function makeItem(a) {
    var parts = a.date.split('-');
    var m = parseInt(parts[1], 10) - 1, d = parseInt(parts[2], 10);
    var label = a.site || a.source;
    var li = el('li', { 'class': 'nw', 'data-g': groupFor(label) });
    var out = el('span', { 'class': 'nout' });
    var link = el('a', { 'class': 'nh', href: a.url, target: '_blank', rel: 'noopener' }, a.title);
    if (ES) {
      out.setAttribute('lang', 'en');
      out.appendChild(document.createTextNode(label + ' \u00b7 '));
      out.appendChild(el('span', { lang: 'es' }, d + ' de ' + MON_ES[m]));
      link.setAttribute('lang', 'en');
      li.appendChild(out); li.appendChild(link);
      if (a.title_es) {
        var p = el('p', { 'class': 'headline-es', lang: 'es' });
        p.appendChild(el('strong', null, 'Traducci\u00f3n del titular al espa\u00f1ol:'));
        p.appendChild(document.createTextNode(' ' + a.title_es));
        li.appendChild(p);
      }
      if (a.summary_es) li.appendChild(el('p', { 'class': 'summary-es', lang: 'es' }, a.summary_es));
      else if (a.summary) li.appendChild(el('p', { lang: 'en' }, a.summary));
    } else {
      out.textContent = label + ' \u00b7 ' + MON_EN[m] + ' ' + d;
      li.appendChild(out); li.appendChild(link);
      if (a.summary) li.appendChild(el('p', null, a.summary));
    }
    return li;
  }
  function fixMonths() {
    main.querySelectorAll('section.nmonth h3.nmo').forEach(function (h3) {
      var ul = h3.nextElementSibling;
      var any = ul && Array.prototype.some.call(ul.querySelectorAll('li'), function (li) { return !li.hidden; });
      h3.hidden = !any;
      if (ul) ul.hidden = !any;
    });
  }

  fetch('/data/news.json', { cache: 'no-cache' }).then(function (r) { return r.json(); }).then(function (data) {
    var arts = (data && data.articles) || [];
    var byUrl = {};
    arts.forEach(function (a) { byUrl[a.url] = a; });
    var rows = [];
    var seen = {};
    // 1. Stories already on the page keep their markup and translations.
    main.querySelectorAll('section.nmonth h3.nmo').forEach(function (h3) {
      var key = monthKey(h3);
      var ul = h3.nextElementSibling;
      if (!ul) return;
      Array.prototype.forEach.call(ul.querySelectorAll('li.nw'), function (li, i) {
        var a = li.querySelector('a.nh');
        var url = a ? a.getAttribute('href') : '';
        if (SKIP.indexOf(url) > -1) return;
        seen[url] = true;
        var when = li.querySelector('.nout').textContent.split('\u00b7').pop();
        var date = byUrl[url] ? byUrl[url].date : key + '-' + String((when.match(/\d+/) || ['1'])[0]).padStart(2, '0');
        rows.push({ date: date, li: li, order: rows.length });
      });
    });
    // 2. Stories in the file that aren't on the page yet.
    arts.forEach(function (a) {
      if (!a.url || !a.date || !a.title || seen[a.url] || SKIP.indexOf(a.url) > -1) return;
      seen[a.url] = true;
      rows.push({ date: a.date, li: makeItem(a), order: -1 });
    });
    rows.sort(function (x, y) {
      if (x.date !== y.date) return x.date < y.date ? 1 : -1;
      return x.order - y.order;
    });
    // 3. Rebuild the month lists, newest first, one band per month.
    main.querySelectorAll('section.nmonth h3.nmo, section.nmonth ul.nlist').forEach(function (n) { n.remove(); });
    var cur = '', ul = null, k = -1, outlets = {};
    rows.forEach(function (r) {
      var ym = r.date.slice(0, 7);
      if (ym !== cur) {
        cur = ym; k++;
        var sec = secs[k];
        if (!sec) {
          sec = el('section', { 'class': 'band ' + (k % 2 ? 'hb-gold' : 'hb-cream') + ' nmonth' });
          sec.appendChild(el('div', { 'class': 'wrap narrowish' }));
          secs[k - 1].after(sec);
          secs[k] = sec;
        }
        var w = sec.querySelector('.wrap');
        var m = parseInt(ym.slice(5), 10) - 1, y = ym.slice(0, 4);
        w.appendChild(el('h3', { 'class': 'nmo' }, ES ? MONF_ES[m] + ' de ' + y : MONF_EN[m] + ' ' + y));
        ul = el('ul', { 'class': 'nlist' });
        w.appendChild(ul);
      }
      ul.appendChild(r.li);
      var src = r.li.querySelector('.nout');
      if (src) outlets[src.firstChild.textContent.split(' \u00b7 ')[0].trim()] = 1;
    });
    secs.slice(k + 1).forEach(function (sec) { sec.remove(); });
    // 4. Update the count on the header card.
    var nst = main.querySelector('.nst');
    var n = rows.length, o = Object.keys(outlets).length;
    if (nst) nst.textContent = ES ? n + ' noticias \u00b7 ' + o + ' medios' : n + ' stories \u00b7 ' + o + ' outlets';
    // 5. Re-apply the selected filter.
    var on = main.querySelector('#nchips button[aria-pressed="true"]');
    var g = on ? on.dataset.g : '';
    main.querySelectorAll('.nlist li').forEach(function (li) { li.hidden = !!g && li.dataset.g !== g; });
    fixMonths();
  }).catch(function () { /* keep the list that's on the page */ });

  main.querySelectorAll('#nchips button').forEach(function (b) {
    b.addEventListener('click', function () { setTimeout(fixMonths, 0); });
  });
})();
