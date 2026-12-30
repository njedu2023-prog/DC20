(() => {
  'use strict';
  const history = JSON.parse(document.getElementById('dc-heat-data').textContent);
  const rule = 'D 日收盘涨停家数＋其中已确认连板家数，除以当日全市场最高值，折算为 100 分制。连板次数缺失只计涨停。';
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
  function icon() {
    const node = el('span', 'dc-heat-icon');
    node.setAttribute('aria-hidden', 'true');
    node.append(el('i'), el('i'), el('i'), el('i'));
    return node;
  }
  function paint(node, score) {
    const stops = [[0,255,246,242],[30,255,223,213],[55,255,181,164],
      [75,255,129,107],[85,208,48,39],[100,208,10,14]];
    const i = stops.findIndex(s => s[0] >= score);
    const a = stops[i-1], b = stops[i];
    const rgb = b.slice(1).map((v,k) => Math.round(a[k+1] + (v-a[k+1])*(score-a[0])/(b[0]-a[0])));
    node.style.setProperty('--heat-bg', 'rgb(' + rgb.join(',') + ')');
    node.style.setProperty('--heat-ink', score >= 84 ? '#fff' : '#35140e');
  }
  function counts(s) {
    return '涨停 ' + s.up + ' 家 · 连板 ' + s.run + ' 家' + (s.pending ? ' · 连板待核 ' + s.pending + ' 家' : '');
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

  // Squarify adjacent ranks in strips. Favor slightly wider cells for Chinese labels.
  function layout(entries, x, y, w, h) {
    const total = entries.reduce((sum, e) => sum + e.up, 0);
    const vertical = w > h * 1.22;
    const length = vertical ? h : w;
    const width = vertical ? w : h;
    let sum = 0, take = 0, min = Infinity, max = 0, best = Infinity;
    for (const item of entries) {
      const next = sum + item.up;
      min = Math.min(min, item.up);
      max = Math.max(max, item.up);
      const ratio = width * next * next / (total * length) * (vertical ? 1/1.22 : 1.22);
      const worst = Math.max(ratio / min, max / ratio);
      if (worst > best) break;
      best = worst;
      sum = next;
      take++;
    }
    const size = width * sum / total;
    let pos = 0;
    for (const {tile,up} of entries.slice(0,take)) {
      const span = length * up / sum;
      const tw = vertical ? size : span, th = vertical ? span : size;
      Object.assign(tile.style, {left:(vertical ? x : x+pos)+'px', top:(vertical ? y+pos : y)+'px',
        width:tw+'px', height:th+'px'});
      tile.classList.toggle('dh-tiny', tw < 57 || th < 61);
      tile.classList.toggle('dh-narrow', tw < 65 && th > 65);
      pos += span;
    }
    if (take === entries.length) return;
    if (vertical) layout(entries.slice(take), x+size, y, w-size, h);
    else layout(entries.slice(take), x, y+size, w, h-size);
  }

  let active;
  function show(d, items, chosen, explain = false) {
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
    top.append(icon(), title, el('span','dh-date',date(d)), tabs, close);
    const info = el('details','dh-info');
    info.append(el('summary','','热度口径'), el('span','',rule + ' 榜内筛选沿用全市场分值，热度不参与排名。'));
    info.open = explain;
    const body = el('div','dh-body');
    const line = el('div','dh-line');
    const label = el('strong');
    const range = el('span','dh-range');
    const controls = el('div','dh-pages');
    line.append(label, range, controls, el('span','dh-area','面积表示涨停家数'));
    const map = el('div','dh-map');
    const detail = el('div','dh-detail');
    detail.setAttribute('aria-live','polite');
    let listed = items.filter(s => s.stocks.length);
    let chosenItem = chosen || items[0];
    let shown = [], inside = !!chosen, offset = 0;
    const allTab = button('', '全市场', () => change(false));
    const listTab = button('', '仅看榜内', () => change(true));
    tabs.append(allTab,listTab);

    function select(item) {
      chosenItem = item;
      shown.forEach(s => s.tile.setAttribute('aria-pressed',String(item===s)));
      const desc = el('div','dh-desc');
      const current = el('strong','',item.name);
      current.append(el('b','', item.score));
      desc.append(current, el('span','',counts(item)));
      const stocks = el('div','dh-stocks');
      stocks.append(el('span','',item.stocks.length ? '当日上榜 ' + item.stocks.length + ' 只' : '当日无该行业上榜股'));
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
    function resize() {
      if (shown.length && map.clientWidth && map.clientHeight) {
        layout(shown,0,0,map.clientWidth,map.clientHeight);
      }
    }
    function change(filter, page = 0) {
      inside = filter;
      const pool = inside ? listed : items.slice(0,12);
      offset = page;
      shown = pool.slice(offset, offset+12);
      allTab.setAttribute('aria-pressed',String(!inside));
      listTab.setAttribute('aria-pressed',String(inside));
      label.textContent = inside ? '榜内行业' : '热门行业';
      range.textContent = inside ? pool.length + ' 个' : 'TOP ' + pool.length;
      controls.replaceChildren();
      if (pool.length > 12) {
        const prev = button('','‹',()=>change(true,offset-12));
        const next = button('','›',()=>change(true,offset+12));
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
        tile.title = item.name + ' · 热度 ' + item.score + ' · ' + counts(item);
        tile.setAttribute('aria-label',tile.title);
        tile.append(el('strong','',item.name),el('b','',item.score),el('span','','涨停 '+item.up+' 家'));
        paint(tile,item.score);
        item.tile = tile;
        map.append(tile);
      }
      resize();
      select(shown.includes(chosenItem) ? chosenItem : shown[0]);
    }

    // The formal page may first paint promotion ranks and then complete the
    // profit ranks. Keep the open view and rebind links to the new rows.
    dialog.refreshRows = fresh => {
      const byName = new Map(fresh.map(s => [s.name, s.stocks]));
      for (const s of items) s.stocks = byName.get(s.name) || [];
      listed = items.filter(s => s.stocks.length);
      change(inside, offset < listed.length ? offset : 0);
    };
    body.append(line,map,detail,info);
    dialog.append(top,body);
    document.body.append(dialog);
    const observer = new ResizeObserver(resize);
    dialog.addEventListener('close', () => {
      observer.disconnect();
      dialog.remove();
      if (active === dialog) active = null;
    },{once:true});
    dialog.onclick = event => { if (event.target === dialog) dialog.close(); };
    dialog.showModal();
    change(inside, chosen ? Math.floor(listed.indexOf(chosen)/12)*12 : 0);
    observer.observe(map);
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
    const info = button('dc-heat-help','i',()=>show(d,items,null,true));
    info.title = rule;
    info.setAttribute('aria-label','查看行业热度计算口径');
    head.replaceChildren('行业热度', info);
    for (const row of tbody.rows) {
      const cell = row.cells[head.cellIndex];
      if (!cell) continue;
      const name = cell.querySelector('[data-industry]')?.dataset.industry || cell.textContent.trim();
      const code = row.dataset.code || row.cells[0].textContent.trim();
      const item = items.find(s => s.name === name && s.codes.has(code));
      if (!item) {
        cell.title = items.length ? '当日代码与行业未匹配，不显示热度' : '当日涨停池待核验';
        const missing = el('span','dc-heat-missing',name+' · —');
        missing.dataset.industry = name;
        cell.replaceChildren(missing);
        continue;
      }
      cell.removeAttribute('title');
      const chip = button('dc-heat-badge', name, ()=>show(d,items,item));
      chip.append(el('b','',item.score));
      chip.dataset.industry = name;
      chip.dataset.score = item.score;
      chip.title = name + ' · 热度 ' + item.score + ' · ' + counts(item);
      chip.setAttribute('aria-label',chip.title + '，查看行业热力图');
      chip.setAttribute('aria-haspopup','dialog');
      paint(chip,item.score);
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
