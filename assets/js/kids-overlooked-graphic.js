/* Interactions for the supplied student-dot graphic; labels are fixed by locale. */
(() => {
  const labels = {
    en: { kingsley: 'Displaced from Kingsley last year', p504: '504 plan', iep: 'IEP', step: 'STEP program (students with autism)', lowinc: 'Low-income', homeless: 'Experiencing homelessness', twi: 'Two-Way Immersion (TWI) strand', el: 'English learner', other: 'Not counted as high-need', lw: 'Lincolnwood', dw: 'Dewey' },
    es: { kingsley: 'Desplazado de Kingsley el año pasado', p504: 'Plan 504', iep: 'IEP', step: 'Programa STEP (estudiantes con autismo)', lowinc: 'Bajos ingresos', homeless: 'Sin vivienda estable', twi: 'Grupo de Inmersión Dual (TWI)', el: 'Aprendiendo inglés', other: 'No contado como de grandes necesidades', lw: 'Lincolnwood', dw: 'Dewey' }
  };
  const root = document.querySelector('.kids-article .hero-dots, .kids-home-box .hero-dots');
  if (!root) return;
  const lang = document.documentElement.lang === 'es' ? 'es' : 'en';
  const L = labels[lang], svg = root.querySelector('svg'), tip = root.querySelector('.dtip');
  const dots = Array.from(svg.querySelectorAll('circle.d'));
  const chips = Array.from(root.querySelectorAll('button.chip'));
  const own = key => Object.prototype.hasOwnProperty.call(L, key);
  const values = dot => (dot.dataset.g || '').split(' ').filter(key => own(key) && !['lw', 'dw', 'other'].includes(key));
  const label = dot => {
    const school = ['lw', 'dw'].includes(dot.dataset.s) ? L[dot.dataset.s] : '';
    const groups = values(dot).map(key => L[key]);
    return [school, groups.length ? groups.join(' · ') : L.other];
  };
  function show(dot) {
    const [school, groups] = label(dot);
    const bold = document.createElement('b');
    bold.textContent = school;
    tip.replaceChildren(bold, document.createElement('br'), document.createTextNode(groups));
    const r = root.getBoundingClientRect(), d = dot.getBoundingClientRect();
    tip.style.left = `${d.left - r.left + d.width / 2}px`;
    tip.style.top = `${d.top - r.top}px`;
    tip.hidden = false;
  }
  function highlight(key) {
    root.classList.toggle('filter', Boolean(key));
    dots.filter(dot => dot.classList.contains('g')).forEach(dot => {
      dot.classList.toggle('on', key === 'all' || values(dot).includes(key));
    });
  }
  svg.setAttribute('role', 'group');
  dots.forEach((dot, index) => {
    dot.setAttribute('role', 'button');
    dot.setAttribute('tabindex', index === 0 ? '0' : '-1');
    dot.setAttribute('aria-label', label(dot).join(' · '));
    dot.addEventListener('mouseover', () => show(dot));
    dot.addEventListener('click', () => show(dot));
    dot.addEventListener('focus', () => show(dot));
    dot.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); show(dot); return; }
      const direction = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
      if (!direction) return;
      event.preventDefault();
      const next = dots[Math.max(0, Math.min(dots.length - 1, index + direction))];
      dot.setAttribute('tabindex', '-1');
      next.setAttribute('tabindex', '0');
      next.focus();
    });
    dot.addEventListener('blur', () => { tip.hidden = true; });
  });
  svg.addEventListener('mouseleave', () => { if (!svg.contains(document.activeElement)) tip.hidden = true; });
  chips.forEach(chip => {
    chip.setAttribute('aria-pressed', 'false');
    const selected = () => root.querySelector('.chip.act');
    chip.addEventListener('mouseenter', () => highlight(chip.dataset.k));
    chip.addEventListener('focus', () => highlight(chip.dataset.k));
    chip.addEventListener('mouseleave', () => highlight(selected()?.dataset.k || null));
    chip.addEventListener('blur', () => highlight(selected()?.dataset.k || null));
    chip.addEventListener('click', () => {
      const wasSelected = chip.classList.contains('act');
      chips.forEach(item => { item.classList.remove('act'); item.setAttribute('aria-pressed', 'false'); });
      if (!wasSelected) { chip.classList.add('act'); chip.setAttribute('aria-pressed', 'true'); }
      highlight(wasSelected ? null : chip.dataset.k);
    });
  });
})();
