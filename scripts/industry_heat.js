(() => {
  'use strict';
  const history = JSON.parse(document.getElementById('dc-heat-data').textContent);
  const ranked = history.edition === '全池版';
  const panelName = ranked ? '行业轮动' : '行业热力图';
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
  const heatIcon = ranked ? 'data:image/svg+xml,' + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 32 32"><defs>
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
  const paths = {
    date:'M7 3v4m10-4v4M3 10h18M8 14h1m4 0h2m-7 3h1M6 5h12q3 0 3 3v10q0 3-3 3H6q-3 0-3-3V8q0-3 3-3Z',
    info:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 11v5m0-9v.4',
    close:'M6 6l12 12M18 6 6 18',
    market:'M4 18 10 12l4 3 7-9m-6 0h6v6',
    link:'M8.5 7.5l3-3a5.65 5.65 0 0 1 8 8l-3 3m-9-7-3 3a5.65 5.65 0 0 0 8 8l3-3m-7-1 7-7',
    grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
    list:'M4 20h16M6 16v-5m6 5V4m6 12V8',
    prev:'M15 5 8 12l7 7', next:'M9 5l7 7-7 7'
  };
  function glyph(key, size=16) {
    const node = document.createElementNS('http://www.w3.org/2000/svg','svg');
    const path = document.createElementNS(node.namespaceURI,'path');
    node.setAttribute('aria-hidden','true');
    node.setAttribute('viewBox','0 0 24 24');
    node.setAttribute('class','dh-glyph');
    node.setAttribute('width',size);
    node.setAttribute('height',size);
    path.setAttribute('d',paths[key]);
    node.append(path);
    return node;
  }
  function rankRow(tile, item, position, count) {
    const track = el('span','dh-track');
    const bar = el('i');
    track.setAttribute('aria-hidden','true');
    bar.style.width = item.score + '%';
    bar.style.background = item.score > 75 ? '#d82831' : item.score > 50 ? '#f56142'
      : item.score > 25 ? '#ff9962' : '#ffceb0';
    track.append(bar);
    tile.append(el('span','dh-num',String(position).padStart(2,'0')), el('strong','',item.name), track, count);
    tile.setAttribute('aria-label', '第 ' + position + ' 项，' + tile.title);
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
  function counts(s, compact=false) {
    return '涨停 ' + s.up + ' 家' + (compact ? ' · ' : '，其中') + '连板 ' + s.run + ' 家' +
      (s.pending ? ' · 连板待核 ' + s.pending + ' 家' : '');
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
    svg.setAttribute('viewBox', ranked ? '0 0 202 42' : '0 0 164 46');
    if (ranked) svg.setAttribute('preserveAspectRatio','none');
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', summary);
    const draw = (parent, tag, attrs) => {
      const part = document.createElementNS(svg.namespaceURI,tag);
      Object.entries(attrs).forEach(([k,v]) => part.setAttribute(k,v));
      parent.append(part);
      return part;
    };
    const fill = draw(svg,'linearGradient',{id:'dh-fade',x1:0,y1:0,x2:0,y2:1});
    const ink = ranked ? '#ffb487' : '#e32117';
    const shade = ranked ? ink : '#ff6149';
    draw(fill,'stop',{offset:0,'stop-color':shade,'stop-opacity':ranked ? .27 : .38});
    draw(fill,'stop',{offset:1,'stop-color':shade,'stop-opacity':0});
    const caption = el('span','',points.some(p=>p.score==null) ? '近 5 日热度 · 有缺口' : '近 5 日热度');
    const values = el('div','dh-values');
    const md = d => d.slice(4,6) + '/' + d.slice(6);
    if (ranked && points.length) {
      caption.append(el('span','',md(points[0].day) + ' – ' + md(d)));
      wrap.append(caption);
    }
    let last;
    points.forEach(({score}, i) => {
      const index = 5 - points.length + i;
      if (ranked) {
        const value = el('span','',score ?? '—');
        value.style.gridColumn = index + 1;
        value.title = md(points[i].day) + ' · ' + (score == null ? '缺数据' : score + ' 分');
        values.append(value);
      }
      if (score == null) { last = null; return; }
      const x = ranked ? 7 + index*47 : 6 + index*38;
      const y = ranked ? 37 - score*.32 : 40 - score*.34;
      const base = ranked ? 42 : 46;
      if (last) {
        draw(svg,'polygon',{points:[last.x,last.y,x,y,x,base,last.x,base].join(' '),fill:'url(#dh-fade)'});
        draw(svg,'line',{x1:last.x,y1:last.y,x2:x,y2:y,stroke:ink,'stroke-width':1.8});
      }
      const end = i===points.length-1;
      const point = draw(svg,'circle',{cx:x,cy:y,r:end ? 3.5 : (ranked ? 2.5 : 2),fill:ink});
      if (ranked && end) {
        point.setAttribute('stroke','white');
        point.setAttribute('stroke-width',2);
      }
      last = {x,y};
    });
    wrap.title = summary;
    wrap.append(svg, ranked ? values : caption);
    return wrap;
  }

  // Use the entire verified session, before filtering or paging. A missing
  // receipt must never be displayed as a market with zero limit-ups.
  function marketSummary(items) {
    const bar = el('div','dh-stats');
    if (!items.length) return bar;
    const total = key => items.reduce((n,item) => n + item[key], 0);
    const stat = (label, number, unit, symbol) => {
      const cell = el('div');
      const name = el('span','',label);
      if (ranked) name.prepend(glyph(symbol));
      cell.append(name, el('b','',number), el('small','',unit));
      bar.append(cell);
    };
    stat(ranked ? '市场涨停' : '市场涨停总数', total('up'), '家', 'market');
    stat(ranked || total('pending') ? '已确认连板' : '其中连板', total('run'), '家', 'link');
    stat('覆盖行业', items.length, '个', 'grid');
    return bar;
  }

  let active;
  function show(d, items, chosen) {
    active?.close();
    const dialog = el('dialog');
    active = dialog;
    dialog.id = 'dc-heat';
    if (ranked) dialog.className = 'dh-ranked';
    dialog.dataset.day = d;
    dialog.setAttribute('aria-labelledby','dh-title');
    const top = el('div','dh-top');
    const title = el('strong','',panelName);
    title.id = 'dh-title';
    const tabs = el('div','dh-tabs');
    const close = button('dh-close', '×', () => dialog.close());
    close.setAttribute('aria-label','关闭' + panelName);
    const stamp = el('span','dh-date',date(d));
    top.append(icon(), title, stamp, close);
    const info = el('details','dh-info');
    const pending = items.reduce((n,item) => n + item.pending, 0);
    const note = '按 DC20 当日收盘涨停池统计，每只股票只计一次。' +
      (pending ? '有 ' + pending + ' 家连板状态待核验。' : '') +
      '仅看榜内只筛选行业，家数与分值仍按全市场计算。';
    const explanation = note + rule + ' 热度不参与选股排序。';
    if (ranked) {
      stamp.prepend(glyph('date',15));
      close.replaceChildren(glyph('close',19));
      const help = el('div','dh-help',explanation);
      help.id = 'dh-help';
      help.hidden = true;
      const toggle = button('dh-toggle',null,()=>{
        help.hidden = !help.hidden;
        toggle.setAttribute('aria-expanded',String(!help.hidden));
      });
      toggle.append(glyph('info',17));
      toggle.title = '统计口径与热度分';
      toggle.setAttribute('aria-label',toggle.title);
      toggle.setAttribute('aria-controls',help.id);
      toggle.setAttribute('aria-expanded','false');
      top.insertBefore(toggle,close);
      dialog.append(top,help);
    } else {
      info.append(el('summary','','统计口径与热度分'), el('span','',explanation));
      dialog.append(top);
    }
    const body = el('div','dh-body');
    const line = el('div','dh-line');
    const label = el('strong','',ranked ? '涨停家数排行' : '行业涨停家数');
    const range = el('span','dh-range');
    const controls = el('div','dh-pages');
    line.append(label, tabs, range, controls);
    const map = el('div','dh-map');
    map.setAttribute('role','group');
    map.setAttribute('aria-label',label.textContent);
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
      desc.append(current, el('span','',counts(item,ranked)));
      const stocks = el('div','dh-stocks');
      const stockHeading = el('span','',history.edition + (item.stocks.length ? '上榜 ' + item.stocks.length + ' 只' : '暂无该行业上榜股'));
      if (ranked) {
        stockHeading.replaceChildren(glyph('list',14), '全池版上榜' + (item.stocks.length > 1 ? ' ' + item.stocks.length + ' 只' : ''));
      }
      stocks.append(stockHeading);
      const names = el('div','dh-names');
      if (ranked && !item.stocks.length) names.append(el('div','','暂无上榜股'));
      item.stocks.forEach(s => {
        const name = el('div','',s.name);
        name.append(el('small','',s.code));
        if (s.mark) name.append(el('b','',s.mark));
        names.append(name);
      });
      stocks.append(names);
      detail.replaceChildren(desc, trend(d,item), stocks);
      if (item.stocks.length) {
        const go = button('dh-goto', '查看名单 →', () => {
          dialog.close();
          const first = item.stocks[0].chip;
          first.focus({preventScroll:true});
          first.scrollIntoView({block:'center',inline:'center'});
          for (const {row} of item.stocks) {
            row.classList.add('dc-heat-match');
            setTimeout(() => row.classList.remove('dc-heat-match'), 3200);
          }
        });
        if (ranked) {
          go.title = '查看名单，定位并高亮该行业上榜股';
          go.setAttribute('aria-label',go.title);
          go.replaceChildren(...stockHeading.childNodes);
          stockHeading.replaceWith(go);
        } else detail.append(go);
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
      if (ranked) range.textContent = pool.length > 12 ? '' : pool.length + ' 个行业';
      const pagerIndex = ranked ? Array.from(controls.children).indexOf(document.activeElement) : -1;
      controls.replaceChildren();
      if (pool.length > 12) {
        const prev = button('','‹',()=>change(inside,offset-12));
        const next = button('','›',()=>change(inside,offset+12));
        prev.disabled = !offset;
        next.disabled = offset+12 >= pool.length;
        prev.setAttribute('aria-label','上一组行业');
        next.setAttribute('aria-label','下一组行业');
        if (ranked) {
          prev.replaceChildren(glyph('prev',15));
          next.replaceChildren(glyph('next',15));
        }
        controls.append(prev,el('span','',(offset/12+1)+(ranked?' / ':'/')+Math.ceil(pool.length/12)),next);
        if (pagerIndex !== -1) {
          const target = pagerIndex === 0 ? prev : next;
          (target.disabled ? (target === prev ? next : prev) : target).focus({preventScroll:true});
        }
      }
      map.replaceChildren();
      detail.replaceChildren();
      if (!shown.length) {
        map.append(el('span','dh-empty',items.length ? '当日暂无匹配的榜内行业' : '当日涨停池待核验，暂无行业热度'));
        return;
      }
      if (ranked) map.style.setProperty('--dh-rows', Math.ceil(shown.length/2));
      for (const [index,item] of shown.entries()) {
        const tile = button('dc-heat-tile',null,()=>select(item));
        tile.title = item.name + ' · ' + counts(item) + ' · 热度 ' + item.score + ' 分';
        tile.setAttribute('aria-label',tile.title);
        const count = el('span','dh-up');
        count.append(el('b','',item.up), ' 家');
        if (ranked) rankRow(tile,item,offset+index+1,count);
        else {
          tile.append(el('strong','',item.name), count);
          paintTile(tile,item.score);
        }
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
    body.append(marketSummary(items),line,map,detail);
    if (!ranked) body.append(info);
    dialog.append(body);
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
    const open = button('three-rank-btn dc-heat-open',panelName,()=>show(d,items));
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
      chip.setAttribute('aria-label',chip.title + '，查看' + panelName);
      chip.setAttribute('aria-haspopup','dialog');
      cell.replaceChildren(chip);
      const stock = row.querySelector('.company-line') || row.cells[1];
      const mark = ranked ? '盈' + (row.dataset.profitRank || '未评分') + ' 晋' + (row.dataset.promotionRank || '—')
        : stock.querySelector('.rank-profit')?.textContent || '';
      item.stocks.push({row,chip,code,name:stock.firstChild?.textContent.trim() || code,mark});
    }
    if (active?.open) active.refreshRows(items);
  }
  window.dc20IndustryHeat = (tbody, day) => {
    try { render(tbody, String(day)); }
    catch (e) { console.warn('行业热度暂不可用', e); }
  };
})();
