(function () {
  'use strict';

  const state = {
    mode: 'events',
    dirFilter: 'all',
    srcFilter: 'all',
    matchedOnly: true,
    sortBy: 'priority',
    selectedEventId: '',
    prefillRadar: '',
    refreshing: false,
  };

  function getHotData() {
    return (window.App.S.all && window.App.S.all.track_hot) || {};
  }

  function getPersona() {
    return (window.App.S.all && window.App.S.all.persona) || {};
  }

  function firstDirection(ev) {
    const dirs = Array.isArray(ev.directions) ? ev.directions : [];
    return dirs[0] || { id: (ev.direction_ids || [])[0] || '', short: '行业动态', label: '行业动态' };
  }

  function renderSourcePills(sources) {
    if (!sources || !Array.isArray(sources) || !sources.length) return '';
    return `<div class="th-source-pills">${sources
      .map((s) => {
        const ok = s.ok !== false && !s.error && s.status !== 'failed';
        const label = s.label || s.name || s.id || '数据源';
        const cnt = s.count != null ? ` ${s.count}` : '';
        return `<span class="th-src-pill ${ok ? 'ok' : 'fail'}" title="${window.App.esc(s.error || label)}">${window.App.esc(label)}${cnt}${ok ? '' : '（失败）'}</span>`;
      })
      .join('')}</div>`;
  }

  function renderFactorsBox(ev) {
    const { esc, renderProbBadge } = window.App;
    const factors = Array.isArray(ev.viral_factors) ? ev.viral_factors : [];
    if (!factors.length && ev.viral_prob == null) return '';
    return `
      <div class="formula-box">
        <div class="row" style="justify-content:space-between;flex-wrap:wrap">
          <div class="row" style="gap:6px">
            <b>这条选题能爆的概率（公式实算）</b>
            ${renderProbBadge(ev.viral_prob, ev.viral_formula || '')}
          </div>
          <span class="muted">${esc(ev.viral_formula || '')}</span>
        </div>
        ${factors.length ? `<div class="factor-grid">${factors.map((f) => {
          const pct = f.max ? Math.min(100, Math.round((Number(f.score || 0) * 100) / Number(f.max))) : 0;
          return `<div class="factor-item">
            <div class="factor-top"><span>${esc(f.label)}</span><b class="num">${f.score}/${f.max}</b></div>
            <div class="factor-bar"><i style="width:${pct}%"></i></div>
            <div class="muted">${esc(f.note || '')}</div>
          </div>`;
        }).join('')}</div>` : ''}
      </div>
    `;
  }

  function renderEventsView(data) {
    const { esc, fmtNum, shortDate, renderProbBadge } = window.App;
    const directions = Array.isArray(data.directions) ? data.directions : [];
    const allEvents = Array.isArray(data.events) ? data.events.slice() : [];
    const hasMatched = allEvents.some((ev) => ev.track_match !== false);
    const hasCross = allEvents.some((ev) => ev.track_match === false);

    const sourceNames = [];
    allEvents.forEach((ev) => {
      const s = ev.primary_source || (ev.source_names && ev.source_names[0]) || '';
      if (s && !sourceNames.includes(s)) sourceNames.push(s);
    });

    let items = allEvents.filter((ev) => {
      const evDirs = Array.isArray(ev.direction_ids) ? ev.direction_ids : [];
      if (state.dirFilter !== 'all' && !evDirs.includes(state.dirFilter)) return false;
      const srcLabel = ev.primary_source || (ev.source_names && ev.source_names[0]) || '';
      if (state.srcFilter !== 'all' && srcLabel !== state.srcFilter) return false;
      if (state.matchedOnly && hasMatched && ev.track_match === false) return false;
      return true;
    });

    if (state.sortBy === 'latest') {
      items.sort((a, b) => String(b.published_at || b.first_seen_at || '').localeCompare(String(a.published_at || a.first_seen_at || '')));
    } else if (state.sortBy === 'hot') {
      items.sort((a, b) => {
        const aScore = (a.hot_rank != null ? (1000 - a.hot_rank) : 0) + Number(a.source_count || 1) * 50 + (a.hot_value ? 10 : 0);
        const bScore = (b.hot_rank != null ? (1000 - b.hot_rank) : 0) + Number(b.source_count || 1) * 50 + (b.hot_value ? 10 : 0);
        return bScore - aScore;
      });
    } else {
      items.sort((a, b) => Number(b.priority_score || 0) - Number(a.priority_score || 0));
    }

    if (!items.some((x) => String(x.id) === String(state.selectedEventId))) {
      state.selectedEventId = items[0] ? String(items[0].id) : '';
    }
    const current = items.find((x) => String(x.id) === String(state.selectedEventId)) || null;

    const filterHtml = `<div class="th-filters">
      <div class="th-chip-group">
        <button type="button" class="th-chip ${state.dirFilter === 'all' ? 'on' : ''}" data-th-dir="all">全部方向 (${allEvents.length})</button>
        ${directions
          .map((d) => {
            const cnt = allEvents.filter((e) => (e.direction_ids || []).includes(d.id)).length;
            return `<button type="button" class="th-chip ${state.dirFilter === String(d.id) ? 'on' : ''}" data-th-dir="${esc(d.id)}">${esc(d.short || d.label)} (${cnt})</button>`;
          })
          .join('')}
      </div>
      ${sourceNames.length > 1 ? `<span class="th-sep"></span><select class="th-select" id="thSrcSelect" aria-label="来源筛选">
        <option value="all" ${state.srcFilter === 'all' ? 'selected' : ''}>全部来源</option>
        ${sourceNames.map((n) => `<option value="${esc(n)}" ${state.srcFilter === n ? 'selected' : ''}>${esc(n)}</option>`).join('')}
      </select>` : ''}
      ${hasCross && hasMatched ? `<button type="button" class="th-chip ${state.matchedOnly ? 'on' : ''}" id="thMatchOnlyBtn">${state.matchedOnly ? '已优先仅看本行业' : '含跨界参考'}</button>` : ''}
      <span class="sp"></span>
      <div class="th-chip-group">
        <button type="button" class="th-chip ${state.sortBy === 'priority' ? 'on' : ''}" data-th-sort="priority">行业高优推荐</button>
        <button type="button" class="th-chip ${state.sortBy === 'hot' ? 'on' : ''}" data-th-sort="hot">纯热度值</button>
        <button type="button" class="th-chip ${state.sortBy === 'latest' ? 'on' : ''}" data-th-sort="latest">最新发布</button>
      </div>
    </div>`;

    const listHtml = items.length
      ? items
          .map((ev, idx) => {
            const dm = firstDirection(ev);
            const selected = current && String(ev.id) === String(current.id);
            const sourcesCount = Number(ev.source_count || (Array.isArray(ev.sources) ? ev.sources.length : 1));
            const pubTime = (ev.published_at || ev.first_seen_at || '').slice(0, 16).replace('T', ' ') || shortDate(ev.day);
            return `<button type="button" class="th-card ${selected ? 'selected' : ''}" data-ev-id="${esc(ev.id)}">
              <div class="th-card-top">
                <span class="badge ${idx === 0 && state.sortBy === 'priority' ? 'ok' : ''}">#${idx + 1}</span>
                ${renderProbBadge(ev.viral_prob, ev.viral_formula || '', '概率')}
                <span class="th-badge dir">${esc(dm.short || dm.label)}</span>
                ${sourcesCount > 1 ? `<span class="th-badge multi">${sourcesCount} 源共振</span>` : `<span class="th-badge src">${esc(ev.primary_source || '资讯')}</span>`}
                <span class="th-card-time">${esc(pubTime)}</span>
              </div>
              <div class="th-card-title">${esc(ev.title || '')}</div>
              ${ev.summary && ev.summary !== ev.title ? `<div class="th-card-summary">${esc(ev.summary)}</div>` : ''}
              <div class="th-card-foot">
                ${ev.hot_value ? `<span>热度 <b class="num">${fmtNum(ev.hot_value)}</b></span>` : (ev.hot_rank ? `<span>热榜 #${ev.hot_rank}</span>` : '')}
                ${ev.search_keyword ? `<span class="th-kw">搜片词：${esc(ev.search_keyword)}</span>` : ''}
              </div>
            </button>`;
          })
          .join('')
      : `<div class="th-empty">
          <h3>暂无符合筛选条件的行业热点</h3>
          <p>可以点击上方「已优先仅看本行业」查看跨界热点，或点右上角「刷新行业热点」。</p>
          <button type="button" class="th-btn" id="emptyRefreshHotBtn">刷新行业热点</button>
        </div>`;

    let detailHtml = '<div class="th-empty"><h3>点击左侧热点查看怎么拍</h3><p>每条热点均由公式算出行业契合度与爆款概率，并直接给出适配你人设的拍摄切口。</p></div>';
    if (current) {
      const dm = firstDirection(current);
      const angles = Array.isArray(current.angles) ? current.angles : [];
      const srcs = Array.isArray(current.sources) && current.sources.length
        ? current.sources
        : (current.url ? [{ title: current.title, source: current.primary_source, url: current.url }] : []);
      detailHtml = `
        <div class="th-detail-head">
          <div class="th-detail-badges">
            ${renderProbBadge(current.viral_prob, current.viral_formula || '', '爆款概率')}
            <span class="th-badge dir">${esc(dm.label || dm.short)}</span>
            ${current.track_match === false ? '<span class="th-badge">跨界参考</span>' : '<span class="th-badge hot">契合本行业</span>'}
            ${current.hot_value ? `<span class="th-badge">热度 ${fmtNum(current.hot_value)}</span>` : ''}
          </div>
          <h2 class="th-detail-title">${esc(current.title || '')}</h2>
          <div class="th-detail-times">
            <span>来源：${esc(current.primary_source || '聚合资讯')}</span>
            <span>时间：${esc((current.published_at || current.first_seen_at || '').slice(0, 16).replace('T', ' ') || shortDate(current.day))}</span>
          </div>
        </div>
        ${renderFactorsBox(current)}
        ${current.summary ? `<div class="th-sec"><h3 class="th-sec-title">事实摘要</h3><div class="th-evidence-box"><p class="th-sec-text">${esc(current.summary)}</p></div></div>` : ''}
        <div class="th-sec">
          <h3 class="th-sec-title">这件事对我有什么用（适配你的人设切口）</h3>
          <div class="th-angle-list">
            ${angles.length ? angles.map((ag, idx) => {
              const badge = ag.label || `切口 ${idx + 1}`;
              const body = typeof ag === 'string' ? ag : (ag.text || ag.angle || ag.title || '');
              return `<div class="th-angle-item">
                <div class="th-angle-head"><span class="th-badge advice">${esc(badge)}</span></div>
                <p class="th-angle-text">${esc(body)}</p>
                <div><button type="button" class="btn sm secondary" data-angle-save="${esc(`${current.title}：${body}`.slice(0, 120))}" data-angle-body="${esc(body)}">+ 用这个切口建选题</button></div>
              </div>`;
            }).join('') : `<div class="th-evidence-box"><p class="th-sec-note">可用搜片词「${esc(current.search_keyword || current.title)}」直接去低粉爆款找同主题黑马参考。</p></div>`}
          </div>
        </div>
        ${srcs.length ? `<div class="th-sec">
          <h3 class="th-sec-title">原始来源 (${srcs.length})</h3>
          <div class="th-source-list">
            ${srcs.map((s) => `<div class="th-source-row">
              <div class="th-source-row-main">
                <div class="th-source-row-title">${esc(s.title || current.title || '')}</div>
                <div class="th-source-row-meta">${esc(s.source || s.label || '')} ${s.published_at ? `· ${esc(String(s.published_at).slice(0, 16).replace('T', ' '))}` : ''}</div>
              </div>
              ${s.url ? `<a class="btn sm secondary" href="${esc(s.url)}" target="_blank" rel="noopener">查看原文</a>` : ''}
            </div>`).join('')}
          </div>
        </div>` : ''}
        <div class="th-actions">
          <button type="button" class="th-btn" id="searchLowfanFromHotBtn" data-kw="${esc(current.search_keyword || current.title)}">去搜该词低粉爆款 →</button>
          <button type="button" class="th-btn secondary" id="sendKwToRadarBtn" data-kw="${esc(current.search_keyword || current.title)}">看赛道挤不挤（同质化雷达）</button>
          <button type="button" class="th-btn ${current.fav ? 'saved' : 'secondary'}" id="favHotEventBtn" data-id="${esc(current.id)}" data-fav="${current.fav ? '0' : '1'}">${current.fav ? '已在我的选题' : '+ 收入我的选题'}</button>
        </div>
      `;
    }

    return `${filterHtml}<div class="th-body"><div class="th-list">${listHtml}</div><div class="th-detail">${detailHtml}</div></div>`;
  }

  async function runHotRefresh() {
    if (state.refreshing) return;
    state.refreshing = true;
    render(document.getElementById('workspaceHost'));
    try {
      const res = await window.App.api('/api/studio/track-hot/refresh', 'POST', {});
      await window.App.loadAll();
      window.App.toast(res.event_run?.message || '行业热点已刷新');
    } catch (err) {
      window.App.toast(err.message, 'err');
    } finally {
      state.refreshing = false;
      render(document.getElementById('workspaceHost'));
    }
  }

  function render(host) {
    if (!host) return;
    const { esc } = window.App;
    const data = getHotData();
    const persona = getPersona();
    const isAuto = data.is_auto_track !== false;
    const trackName = data.track_name || (isAuto ? '汽车赛道' : (persona['一句话定位'] || persona['IP名称'] || '自定义行业'));
    const eventsCount = Array.isArray(data.events) ? data.events.length : 0;
    const lastSync = data.event_run?.last_success_at || data.event_run?.last_attempt_at || '';

    const bodyView = state.mode === 'events'
      ? renderEventsView(data)
      : (window.SurveyModule ? window.SurveyModule.renderHotSurvey(host, 'radar', () => render(host), state.prefillRadar) : '<div class="empty-box">调研模块加载中…</div>');

    host.innerHTML = `
      <div class="th-shell">
        <header class="th-head">
          <div class="th-title-group">
            <h1 class="th-title">行业热点 · ${esc(trackName)}</h1>
            <span class="badge ${isAuto ? 'info' : 'purple'}">已按行业契合 + 热度 + 时效排序</span>
            <span class="th-sub">${esc(persona['IP名称'] ? `IP：${persona['IP名称']}` : '全网热榜与垂直资讯聚合')}</span>
          </div>
          <div class="th-head-actions">
            ${lastSync ? `<span class="th-last-sync">同步：${esc(String(lastSync).slice(0, 16).replace('T', ' '))}</span>` : ''}
            <button type="button" class="th-btn secondary" id="thLiveSettingsBtn">抓取设置</button>
            <button type="button" class="th-btn" id="thRefreshBtn" ${state.refreshing ? 'disabled' : ''}>${state.refreshing ? '刷新中…' : '刷新行业热点'}</button>
          </div>
        </header>
        <div class="th-bar">
          <div class="th-mode-tabs">
            <button type="button" class="th-mode-tab ${state.mode === 'events' ? 'on' : ''}" data-th-mode="events">行业热点榜 <b class="num">${eventsCount}</b></button>
            <button type="button" class="th-mode-tab ${state.mode === 'radar' ? 'on' : ''}" data-th-mode="radar">赛道挤不挤（同质化雷达）</button>
          </div>
          ${renderSourcePills(data.event_run?.sources || data.sources)}
        </div>
        ${bodyView}
      </div>
    `;

    bindEvents(host, data);
  }

  function bindEvents(host, data) {
    host.querySelector('#thRefreshBtn')?.addEventListener('click', runHotRefresh);
    host.querySelector('#emptyRefreshHotBtn')?.addEventListener('click', runHotRefresh);
    host.querySelector('#thLiveSettingsBtn')?.addEventListener('click', () => window.App.openLiveSettingsModal());

    host.querySelectorAll('[data-th-mode]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.mode = btn.dataset.thMode;
        render(host);
      });
    });

    host.querySelectorAll('[data-th-dir]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.dirFilter = btn.dataset.thDir;
        render(host);
      });
    });

    host.querySelector('#thSrcSelect')?.addEventListener('change', (ev) => {
      state.srcFilter = ev.target.value;
      render(host);
    });

    host.querySelector('#thMatchOnlyBtn')?.addEventListener('click', () => {
      state.matchedOnly = !state.matchedOnly;
      render(host);
    });

    host.querySelectorAll('[data-th-sort]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.sortBy = btn.dataset.thSort;
        render(host);
      });
    });

    host.querySelectorAll('[data-ev-id]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.selectedEventId = btn.dataset.evId;
        render(host);
      });
    });

    host.querySelectorAll('[data-angle-save]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const current = (data.events || []).find((x) => String(x.id) === String(state.selectedEventId));
        window.App.openCreateTopicModal({
          name: btn.dataset.angleSave,
          angle: btn.dataset.angleBody || '',
          viral_prob: current?.viral_prob,
          viral_formula: current?.viral_formula || '',
        });
      });
    });

    host.querySelector('#searchLowfanFromHotBtn')?.addEventListener('click', (ev) => {
      const kw = ev.currentTarget.dataset.kw || '';
      location.hash = `#lowfan?q=${encodeURIComponent(kw)}`;
    });

    host.querySelector('#sendKwToRadarBtn')?.addEventListener('click', (ev) => {
      state.prefillRadar = ev.currentTarget.dataset.kw || '';
      state.mode = 'radar';
      render(host);
      state.prefillRadar = '';
    });

    host.querySelector('#favHotEventBtn')?.addEventListener('click', (ev) => {
      window.App.favTopic(ev.currentTarget.dataset.id, ev.currentTarget.dataset.fav === '1');
    });

    if (state.mode === 'radar' && window.SurveyModule) {
      window.SurveyModule.bindHotSurvey(host, 'radar', () => render(host));
    }
  }

  window.HotModule = { render };
})();
