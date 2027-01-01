(() => {
  'use strict';
  const history = JSON.parse(document.getElementById('dc-heat-data').textContent);
  const rule = '热度分＝本行业涨停家数 ÷ 当日涨停最多行业的家数 × 100，四舍五入，最低 1 分。连板已计入涨停，不重复加分。';
  const date = d => d.slice(0,4) + '-' + d.slice(4,6) + '-' + d.slice(6);
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  };
  function button(cls, text, click) {
    const node = el('button', cls, text);
    node.type = 'button';
    node.onclick = click;
    return node;
  }
  // H1 uses a self-contained SVG so the toolbar and dialog can share its gradients.
  const heatIcon = history.edition === '全池版' ? 'data:image/svg+xml,' + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 32 32"><defs>
          <linearGradient id="h1-cherry" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ff6450"/><stop offset="0.5" stop-color="#ff3a34"/><stop offset="1" stop-color="#da1239"/></linearGradient>
          <linearGradient id="h1-orange" x1="0" y1="0" x2=".75" y2="1"><stop offset="0" stop-color="#ffb549"/><stop offset="1" stop-color="#ff6321"/></linearGradient>
          <linearGradient id="h1-fuchsia" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ff7954"/><stop offset="1" stop-color="#ef2541"/></linearGradient>
          <linearGradient id="h1-yellow" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ffdc72"/><stop offset="1" stop-color="#ffa12a"/></linearGradient>
        </defs>
        <rect x="0.6" y="1.3" width="17.3" height="18.2" rx="3.3" fill="url(#h1-cherry)"/>
        <rect x="19.7" y="1.3" width="11.7" height="9.1" rx="2.65" fill="url(#h1-yellow)"/>
        <rect x="19.7" y="12.2" width="11.7" height="18.5" rx="2.8" fill="url(#h1-orange)"/>
        <rect x="0.6" y="21.3" width="9.5" height="9.4" rx="2.6" fill="url(#h1-orange)"/>
        <rect x="11.9" y="21.3" width="6" height="9.4" rx="2.1" fill="url(#h1-fuchsia)"/>
        <path d="M1.55 8V4.9Q1.55 2.25 4.2 2.25H14.6Q16.8 2.25 16.87 4.7L16.2 3.97Q15.66 3.43 14 3.43H4.47Q2.5 3.43 2.37 5.02Z" fill="#fff" opacity=".22"/>
      </svg>`) : null;
  function icon() {
    if (heatIcon) {
      const node = el('img', 'dc-heat-icon');
      node.alt = '';
      node.setAttribute('aria-hidden', 'true');
      node.src = heatIcon;
      return node;
    }
    const node = el('span', 'dc-heat-icon');
    node.setAttribute('aria-hidden', 'true');
    node.append(el('i'), el('i'), el('i'), el('i'));
    return node;
  }
  function paintTile(node, score) {
    const stops = [[0,255,246,243],[33,255,229,222],[55,255,191,174],
      [70,255,150,130],[85,241,107,91],[86,214,50,46],[100,198,19,31]];
    const i = stops.findIndex(s => s[0] >= score);
    const a = stops[i-1], b = stops[i];
    const rgb = b.slice(1).map((v,k) => Math.round(a[k+1] + (v-a[k+1])*(score-a[0])/(b[0]-a[0])));
    node.style.setProperty('--heat-bg', 'rgb(' + rgb.join(',') + ')');
    node.style.setProperty('--heat-ink', score >= 86 ? '#fff' : '#35140e');
  }
  function counts(s) {
    return '涨停 ' + s.up + ' 家，其中连板 ' + s.run + ' 家' + (s.pending ? ' · 连板待核 ' + s.pending + ' 家' : '');
  }
  function trend(d, item) {
    const index = history.sessions.indexOf(d);
    const points = history.sessions.slice(Math.max(0,index-4), index+1).map(day => {
      const rows = history.days[day];
      // No U stocks in a verified industry gives zero. No receipt leaves a gap.
      const score = rows ? (rows.find(r => r[0] === item.id)?.[5] ?? 0) : null;
      return {day, score};
    });
    const summary = points.map(p => date(p.day).slice(5) + ' ' + (p.score ?? '缺数据')).join(' · ');
    const wrap = el('div', 'dh-trend');
    const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('viewBox', '0 0 164 46');
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', summary);
    const draw = (parent, tag, attrs) => {
      const part = document.createElementNS(svg.namespaceURI,tag);
      Object.entries(attrs).forEach(([k,v]) => part.setAttribute(k,v));
      parent.append(part);
      return part;
    };
    const fill = draw(svg,'linearGradient',{id:'dh-fade',x1:0,y1:0,x2:0,y2:1});
    draw(fill,'stop',{offset:0,'stop-color':'#ff6149','stop-opacity':.38});
    draw(fill,'stop',{offset:1,'stop-color':'#ff6149','stop-opacity':0});
    let last;
    points.forEach(({score}, i) => {
      if (score == null) { last = null; return; }
      const x = 6 + (5 - points.length + i)*38, y = 40 - score*.34;
      if (last) {
        draw(svg,'polygon',{points:[last.x,last.y,x,y,x,46,last.x,46].join(' '),fill:'url(#dh-fade)'});
        draw(svg,'line',{x1:last.x,y1:last.y,x2:x,y2:y,stroke:'#e32117','stroke-width':1.8});
      }
      draw(svg,'circle',{cx:x,cy:y,r:i===points.length-1?3.5:2,fill:'#e32117'});
      last = {x,y};
    });
    wrap.title = summary;
    wrap.append(svg, el('span','',points.some(p=>p.score==null) ? '近 5 日热度 · 有缺口' : '近 5 日热度'));
    return wrap;
  }

  // Use the entire verified session, before filtering or paging. A missing
  // receipt must never be displayed as a market with zero limit-ups.
  function marketSummary(items) {
    const bar = el('div','dh-stats');
    if (!items.length) return bar;
    const total = key => items.reduce((n,item) => n + item[key], 0);
    const stat = (label, number, unit) => {
      const cell = el('div');
      cell.append(el('span','',label), el('b','',number), el('small','',unit));
      bar.append(cell);
    };
    stat('市场涨停总数', total('up'), '家');
    stat(total('pending') ? '已确认连板' : '其中连板', total('run'), '家');
    stat('覆盖行业', items.length, '个');
    return bar;
  }

  let active;
  function show(d, items, chosen) {
    active?.close();
    const dialog = el('dialog');
    active = dialog;
    dialog.id = 'dc-heat';
    dialog.dataset.day = d;
    dialog.setAttribute('aria-labelledby','dh-title');
    const top = el('div','dh-top');
    const title = el('strong','', '行业热力图');
    title.id = 'dh-title';
    const tabs = el('div','dh-tabs');
    const close = button('dh-close', '×', () => dialog.close());
    close.setAttribute('aria-label','关闭行业热力图');
    top.append(icon(), title, el('span','dh-date',date(d)), close);
    const info = el('details','dh-info');
    const pending = items.reduce((n,item) => n + item.pending, 0);
    const note = '按 DC20 当日收盘涨停池统计，每只股票只计一次。' +
      (pending ? '有 ' + pending + ' 家连板状态待核验。' : '') +
      '仅看榜内只筛选行业，家数与分值仍按全市场计算。';
    info.append(el('summary','','统计口径与热度分'), el('span','',note + rule + ' 热度不参与选股排序。'));
    const body = el('div','dh-body');
    const line = el('div','dh-line');
    const label = el('strong','','行业涨停家数');
    const range = el('span','dh-range');
    const controls = el('div','dh-pages');
    line.append(label, tabs, range, controls);
    const map = el('div','dh-map');
    const detail = el('div','dh-detail');
    detail.setAttribute('aria-live','polite');
    let listed = items.filter(s => s.stocks.length);
    let chosenItem = chosen || items[0];
    let shown = [], inside = !!chosen, offset = 0;
    const allTab = button('', '全部行业', () => change(false, pageOf(items)));
    const listTab = button('', '仅看榜内', () => change(true, pageOf(listed)));
    tabs.append(allTab,listTab);

    function pageOf(pool) {
      return Math.floor(Math.max(0, pool.indexOf(chosenItem)) / 12) * 12;
    }

    function select(item) {
      chosenItem = item;
      shown.forEach(s => s.tile.setAttribute('aria-pressed',String(item===s)));
      const desc = el('div','dh-desc');
      const current = el('strong','',item.name);
      const score = el('span','dh-points','热度 ');
      score.append(el('b','',item.score), ' 分');
      current.append(score);
      desc.append(current, el('span','',counts(item)));
      const stocks = el('div','dh-stocks');
      stocks.append(el('span','',history.edition + (item.stocks.length ? '上榜 ' + item.stocks.length + ' 只' : '暂无该行业上榜股')));
      const names = el('div','dh-names');
      item.stocks.forEach(s => {
        const name = el('div','',s.name);
        name.append(el('small','',s.code));
        if (s.mark) name.append(el('b','',s.mark));
        names.append(name);
      });
      stocks.append(names);
      detail.replaceChildren(desc, trend(d,item), stocks);
      if (item.stocks.length) {
        detail.append(button('dh-goto', '查看名单 →', () => {
          dialog.close();
          const first = item.stocks[0].chip;
          first.focus({preventScroll:true});
          first.scrollIntoView({block:'center',inline:'center'});
          for (const {row} of item.stocks) {
            row.classList.add('dc-heat-match');
            setTimeout(() => row.classList.remove('dc-heat-match'), 3200);
          }
        }));
      }
    }
    function change(filter, page = 0) {
      inside = filter;
      const pool = inside ? listed : items;
      offset = page;
      shown = pool.slice(offset, offset+12);
      allTab.setAttribute('aria-pressed',String(!inside));
      listTab.setAttribute('aria-pressed',String(inside));
      range.textContent = inside ? '榜内 ' + pool.length + ' 个行业' : '点击行业查看明细';
      controls.replaceChildren();
      if (pool.length > 12) {
        const prev = button('','‹',()=>change(inside,offset-12));
        const next = button('','›',()=>change(inside,offset+12));
        prev.disabled = !offset;
        next.disabled = offset+12 >= pool.length;
        prev.setAttribute('aria-label','上一组行业');
        next.setAttribute('aria-label','下一组行业');
        controls.append(prev,el('span','',(offset/12+1)+'/'+Math.ceil(pool.length/12)),next);
      }
      map.replaceChildren();
      detail.replaceChildren();
      if (!shown.length) {
        map.append(el('span','dh-empty',items.length ? '当日暂无匹配的榜内行业' : '当日涨停池待核验，暂无行业热度'));
        return;
      }
      for (const item of shown) {
        const tile = button('dc-heat-tile',null,()=>select(item));
        tile.title = item.name + ' · ' + counts(item) + ' · 热度 ' + item.score + ' 分';
        tile.setAttribute('aria-label',tile.title);
        const count = el('span','dh-up');
        count.append(el('b','',item.up), ' 家');
        tile.append(el('strong','',item.name), count);
        paintTile(tile,item.score);
        item.tile = tile;
        map.append(tile);
      }
      select(shown.includes(chosenItem) ? chosenItem : shown[0]);
    }

    // The formal page may first paint promotion ranks and then complete the
    // profit ranks. Keep the open view and rebind links to the new rows.
    dialog.refreshRows = fresh => {
      const byName = new Map(fresh.map(s => [s.name, s.stocks]));
      for (const s of items) s.stocks = byName.get(s.name) || [];
      listed = items.filter(s => s.stocks.length);
      change(inside, offset < (inside ? listed : items).length ? offset : 0);
    };
    body.append(marketSummary(items),line,map,detail,info);
    dialog.append(top,body);
    document.body.append(dialog);
    dialog.addEventListener('close', () => {
      dialog.remove();
      if (active === dialog) active = null;
    },{once:true});
    dialog.onclick = event => { if (event.target === dialog) dialog.close(); };
    dialog.showModal();
    change(inside, chosen ? pageOf(listed) : 0);
  }

  function render(tbody, d) {
    const toolbar = document.querySelector('#stageContent .three-rank-sort');
    if (!toolbar || !/^\d{8}$/.test(d)) return;
    if (active?.open && active.dataset.day !== d) active.close();
    const items = (history.days[d] || []).map(([id,up,run,pending,codes,score]) =>
      ({id,name:history.names[id],up,run,pending,codes:new Set(codes.split(' ')),score,stocks:[]}));
    const open = button('three-rank-btn dc-heat-open','行业热力图',()=>show(d,items));
    open.setAttribute('aria-haspopup','dialog');
    open.prepend(icon());
    open.dataset.day = d;
    toolbar.querySelector('.dc-heat-open')?.remove();
    toolbar.append(open);
    if (!tbody) return;
    const head = Array.from(tbody.closest('table').tHead.rows[0].cells)
      .find(th=>th.dataset.heatHeading || th.textContent.trim()==='行业');
    if (!head) return;
    head.dataset.heatHeading = '1';
    head.textContent = '行业热度分值';
    head.title = rule;
    for (const row of tbody.rows) {
      const cell = row.cells[head.cellIndex];
      if (!cell) continue;
      const name = cell.querySelector('[data-industry]')?.dataset.industry || cell.textContent.trim();
      const code = row.dataset.code || row.cells[0].textContent.trim();
      const item = items.find(s => s.name === name && s.codes.has(code));
      if (!item) {
        cell.title = items.length ? '当日代码与行业未匹配，不显示热度' : '当日涨停池待核验';
        const missing = el('span','dc-heat-missing');
        missing.append(el('b','','—'), ' ', name);
        missing.dataset.industry = name;
        cell.replaceChildren(missing);
        continue;
      }
      cell.removeAttribute('title');
      const chip = button('dc-heat-badge', null, ()=>show(d,items,item));
      const score = el('b','dc-heat-score',item.score);
      score.style.setProperty('--heat-score', item.score);
      chip.append(score, ' ', el('span','dc-heat-name',name));
      chip.dataset.industry = name;
      chip.dataset.score = item.score;
      chip.title = '热度 ' + item.score + ' 分 · ' + name + ' · ' + counts(item);
      chip.setAttribute('aria-label',chip.title + '，查看行业热力图');
      chip.setAttribute('aria-haspopup','dialog');
      cell.replaceChildren(chip);
      const stock = row.querySelector('.company-line') || row.cells[1];
      const mark = stock.querySelector('.rank-profit')?.textContent || '';
      item.stocks.push({row,chip,code,name:stock.firstChild?.textContent.trim() || code,mark});
    }
    if (active?.open) active.refreshRows(items);
  }
  window.dc20IndustryHeat = (tbody, day) => {
    try { render(tbody, String(day)); }
    catch (e) { console.warn('行业热度暂不可用', e); }
  };
})();
