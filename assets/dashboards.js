/* Shared helpers for the project dashboards: theme toggle, tooltip, formats, tables, redraw on resize. */
(function(){
  // Theme toggle: same storage key as the main site, so the choice carries across pages.
  var btn = document.querySelector('.theme-toggle');
  var root = document.documentElement;
  var systemLight = window.matchMedia('(prefers-color-scheme: light)');
  var stored = null;
  try { stored = localStorage.getItem('theme'); } catch(e){}
  function effective(){
    var attr = root.getAttribute('data-theme');
    if (attr === 'light' || attr === 'dark') return attr;
    return systemLight.matches ? 'light' : 'dark';
  }
  function paint(){
    if (!btn) return;
    var now = effective();
    // Each page names its own bar colors (data-light, data-dark); a page without them keeps one color in both themes.
    document.querySelectorAll('meta[name="theme-color"][data-light]').forEach(function(m){ m.setAttribute('content', m.getAttribute(now === 'light' ? 'data-light' : 'data-dark')); });
    btn.setAttribute('data-shows', now === 'light' ? 'moon' : 'sun');
    btn.setAttribute('aria-label', now === 'light' ? 'Switch to dark theme' : 'Switch to light theme');
  }
  if (btn){
    btn.addEventListener('click', function(){
      var next = effective() === 'light' ? 'dark' : 'light';
      root.setAttribute('data-theme', next);
      try { localStorage.setItem('theme', next); stored = next; } catch(e){}
      paint();
    });
    systemLight.addEventListener('change', function(){ if (!stored) paint(); });
    paint();
  }
})();

var Dash = (function(){
  var tipEl = null;
  function tip(){
    if (!tipEl){ tipEl = document.createElement('div'); tipEl.className = 'tip'; tipEl.setAttribute('role', 'status'); document.body.appendChild(tipEl); }
    return tipEl;
  }
  // Show a tooltip next to a pointer position or, for keyboard focus, next to an element.
  function showTip(html, x, y){
    var t = tip();
    // Rewriting the same content on every pointer move would rebuild any images in it.
    if (t._html !== html){ t.innerHTML = html; t._html = html; }
    t.classList.add('show');
    var w = t.offsetWidth, h = t.offsetHeight, pad = 14;
    var left = x + pad, top = y + pad;
    if (left + w > window.innerWidth - 8) left = x - w - pad;
    if (top + h > window.innerHeight - 8) top = y - h - pad;
    t.style.left = Math.max(8, left) + 'px';
    t.style.top = Math.max(8, top) + 'px';
  }
  function hideTip(){ if (tipEl) tipEl.classList.remove('show'); }
  document.addEventListener('pointerdown', function(ev){
    if (ev.pointerType === 'touch' && !(ev.target.closest && ev.target.closest('[data-tip]'))) hideTip();
  }, true);
  window.addEventListener('scroll', hideTip, { passive: true });
  function tipAtElement(html, el){
    var r = el.getBoundingClientRect();
    showTip(html, r.left + r.width / 2, r.top + r.height / 2);
  }
  // Pointer tooltips. A touch fires pointerleave as soon as the finger lifts, so after a tap the tooltip stays until the next tap elsewhere or a scroll.
  function bindTip(sel, htmlFor){
    sel.attr('data-tip', '')
       .on('pointerenter pointermove', function(ev, d){ showTip(htmlFor(d, this), ev.clientX, ev.clientY); })
       .on('pointerleave', function(ev){ if (ev.pointerType !== 'touch') hideTip(); });
    // No focus handlers: in Chromium they make every SVG mark a nameless tab stop. Each chart has a table view instead.
  }

  var fmtInt = new Intl.NumberFormat('en-US');
  function int(v){ return v == null ? 'n/a' : fmtInt.format(Math.round(v)); }
  // A positive share too small to show at the requested precision reads "under 0.1%", never "0.0%".
  function pct(v, d){
    if (v == null) return 'n/a';
    d = d == null ? 1 : d;
    var floor = Math.pow(10, -d) / 100;
    return v > 0 && v < floor / 2 ? 'under ' + (floor * 100).toFixed(d) + '%' : (v * 100).toFixed(d) + '%';
  }
  function money(v){
    if (v == null) return 'n/a';
    var a = Math.abs(v), s = v < 0 ? '-' : '';
    if (a >= 1e6) return s + '$' + (a / 1e6).toFixed(2) + 'M';
    if (a >= 1e4) return s + '$' + Math.round(a / 1e3) + 'k';
    return s + '$' + fmtInt.format(Math.round(a));
  }
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }

  // Build an accessible table; sortable columns use buttons in the header and aria-sort.
  function table(container, opts){
    var rows = opts.rows.slice(), sortKey = opts.sortKey || null, dir = opts.sortDir || 1;
    var wrap = document.createElement('div'); wrap.className = 'table-wrap';
    // A table wider than its box scrolls sideways; it then takes keyboard focus so arrow keys can scroll it.
    wrap.setAttribute('role', 'region'); wrap.setAttribute('aria-label', opts.label || opts.caption || 'Data table');
    if (window.ResizeObserver) new ResizeObserver(function(){
      if (wrap.scrollWidth > wrap.clientWidth + 1) wrap.tabIndex = 0; else wrap.removeAttribute('tabindex');
    }).observe(wrap);
    var t = document.createElement('table');
    if (opts.caption){ var cap = document.createElement('caption'); cap.textContent = opts.caption; t.appendChild(cap); }
    var thead = t.createTHead(), hr = thead.insertRow(), tbody = t.createTBody();
    opts.cols.forEach(function(c){
      var th = document.createElement('th'); th.scope = 'col'; if (c.right) th.className = 'r';
      if (opts.sortable){
        var b = document.createElement('button'); b.type = 'button'; b.textContent = c.label;
        b.addEventListener('click', function(){ dir = sortKey === c.key ? -dir : (c.right ? -1 : 1); sortKey = c.key; render(); });
        th.appendChild(b);
      } else th.textContent = c.label;
      c.th = th; hr.appendChild(th);
    });
    function render(){
      if (sortKey){
        var col = opts.cols.filter(function(c){ return c.key === sortKey; })[0];
        var get = col.sort || function(r){ return r[sortKey]; };
        rows.sort(function(a, b){ var x = get(a), y = get(b);
          if (x == null && y == null) return 0; if (x == null) return 1; if (y == null) return -1;
          return (x < y ? -1 : x > y ? 1 : 0) * dir; });
      }
      opts.cols.forEach(function(c){ if (opts.sortable) c.th.setAttribute('aria-sort', c.key === sortKey ? (dir > 0 ? 'ascending' : 'descending') : 'none'); });
      tbody.innerHTML = '';
      rows.forEach(function(r){
        var tr = tbody.insertRow();
        opts.cols.forEach(function(c){ var td = tr.insertCell(); if (c.right) td.className = 'r'; td.textContent = c.fmt ? c.fmt(r[c.key], r) : (r[c.key] == null ? 'n/a' : r[c.key]); });
      });
    }
    render();
    wrap.appendChild(t); container.innerHTML = ''; container.appendChild(wrap);
  }

  // Redraw a chart when its container changes width.
  function onWidth(el, draw){
    var last = 0;
    function go(){ var w = Math.round(el.getBoundingClientRect().width); if (w && Math.abs(w - last) > 1){ last = w; draw(w); } }
    if ('ResizeObserver' in window) new ResizeObserver(go).observe(el); else window.addEventListener('resize', go);
    go();
  }

  return { bindTip: bindTip, showTip: showTip, hideTip: hideTip, tipAtElement: tipAtElement,
           int: int, pct: pct, money: money, esc: esc, table: table, onWidth: onWidth };
})();
