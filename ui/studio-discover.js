(function () {
  'use strict';

  /* ========================================================================
   *  模块 3：低粉爆款挖掘（#lowfan）
   * ====================================================================== */
  const LowFan = (() => {
    const st = {
      data: null,
      loading: false,
      searching: false,
      query: '',
      days: '7',
      maxFans: '50000',
      minLikes: '500',
      sortBy: 'prob',
      selectedIds: [],
      loadedProfile: '',
    };

    async function refresh(force = false) {
      const curPid = window.App.S.all?.profile_id || '';
      if (!force && st.data && st.loadedProfile === curPid) return st.data;
      st.loading = true;
      try {
        st.data = await window.App.api('/api/studio/lowfan/state');
        st.loadedProfile = curPid;
      } finally {
        st.loading = false;
      }
      return st.data;
    }

    function applyFilters(items, relaxFans = false) {
      const maxFans = relaxFans ? 0 : Number(st.maxFans || 0);
      const minLikes = Number(st.minLikes || 0);
      const list = items.filter((it) => {
        const lk = Number(it.likes || 0);
        if (minLikes > 0 && lk < minLikes) return false;
        if (maxFans > 0) {
          if (it.followers === null || it.followers === undefined) return false;
          if (Number(it.followers) > maxFans) return false;
        }
        return true;
      });
      if (st.sortBy === 'ratio') {
        list.sort((a, b) => Number(b.like_follower_ratio ?? -1) - Number(a.like_follower_ratio ?? -1) || Number(b.likes || 0) - Number(a.likes || 0));
      } else if (st.sortBy === 'likes') {
        list.sort((a, b) => Number(b.likes || 0) - Number(a.likes || 0));
      } else if (st.sortBy === 'latest') {
        list.sort((a, b) => String(b.published_at || '').localeCompare(String(a.published_at || '')));
      } else {
        list.sort((a, b) => Number(b.viral_prob || 0) - Number(a.viral_prob || 0) || Number(b.like_follower_ratio ?? -1) - Number(a.like_follower_ratio ?? -1));
      }
      return list;
    }

    async function runSearch(host, query) {
      const q = String(query || '').trim();
      if (!q) {
        window.App.toast('请输入赛道关键词再挖掘', 'warn');
        return;
      }
      st.query = q;
      st.searching = true;
      render(host);
      try {
        const res = await window.App.api('/api/studio/lowfan/search', 'POST', {
          query: q,
          days: Number(st.days || 7),
        });
        if (res.running) {
          window.App.pollGrab(`挖掘「${q}」低粉爆款`);
        } else {
          await refresh(true);
          render(host);
        }
      } catch (err) {
        window.App.toast(err.message, 'err');
      } finally {
        st.searching = false;
        render(host);
      }
    }

    function render(host, prefillQ = '') {
      if (!host) return;
      const { esc, fmtNum, fmtDur, shortDate, renderProbBadge, S } = window.App;
      if (prefillQ) st.query = prefillQ;

      const curPid = S.all?.profile_id || '';
      if (!st.data || st.loadedProfile !== curPid) {
        host.innerHTML = '<div class="card" style="padding:20px"><div class="muted">正在加载低粉爆款样本库…</div></div>';
        refresh(true)
          .then(() => render(host))
          .catch((err) => {
            host.innerHTML = `<div class="banner err">${esc(err.message)}</div>`;
          });
        return;
      }

      const d = st.data;
      const allItems = Array.isArray(d.items) ? d.items : [];
      const filtered = applyFilters(allItems, false);
      const anyRelaxed = !filtered.length && allItems.length > 0;
      const shown = filtered;
      const acc = d.account || {};
      const suggs = Array.isArray(d.suggested_queries) ? d.suggested_queries : [];
      const recents = Array.isArray(d.recent_queries) ? d.recent_queries : [];
      const defaultQ = st.query || recents[0] || suggs[0] || '';
      const savedSet = new Set((S.all?.pool || []).map((t) => String((t.source_ids || [])[0] || '')));
      const pickedSet = new Set((S.all?.video_breakdown?.picked_ids || []).map(String));
      const selectedSet = new Set((st.selectedIds || []).map(String));
      const selectedVisible = shown.filter((it) => selectedSet.has(String(it.aweme_id || it.id || '')));

      host.innerHTML = `
        <div class="th-shell">
          <header class="th-head">
            <div class="th-title-group">
              <h1 class="th-title">低粉爆款挖掘</h1>
              <span class="badge ok">已存 ${allItems.length} 条 · 低粉黑马 ${d.low_fan_viral_count || 0} 条</span>
              <span class="th-sub">专抓粉丝少但点赞猛的野生黑马：靠选题与前 3 秒文案取胜，最容易翻拍爆掉</span>
            </div>
            <div class="th-head-actions">
              <span class="badge ${acc.logged_in ? 'ok' : 'warn'}">${acc.logged_in ? '抖音小号在线' : '小号未登录'}</span>
              <button type="button" class="th-btn secondary" id="lfSettingsBtn">抓取设置</button>
            </div>
          </header>

          <div class="sv-panel">
            <form class="sv-form-row" id="lfSearchForm">
              <label class="sv-grow">赛道关键词
                <input class="inp" id="lfQueryInp" value="${esc(defaultQ)}" placeholder="例如：AI工具、效率神器、职场沟通…" required>
              </label>
              <label>时间范围
                <select class="sel" id="lfDaysSel">
                  <option value="7" ${st.days === '7' ? 'selected' : ''}>近 7 天</option>
                  <option value="1" ${st.days === '1' ? 'selected' : ''}>近 1 天</option>
                  <option value="182" ${st.days === '182' ? 'selected' : ''}>半年内</option>
                </select>
              </label>
              <button type="submit" class="btn" id="lfSearchBtn" ${st.searching ? 'disabled' : ''}>${st.searching ? '抓取中…' : '搜索挖掘黑马'}</button>
            </form>
            ${(suggs.length || recents.length) ? `<div class="th-quick-queries">
              ${recents.length ? `<span>最近搜过：</span>${recents.slice(0, 5).map((q) => `<button type="button" class="th-chip" data-lf-q="${esc(q)}">${esc(q)}</button>`).join('')}` : ''}
              ${suggs.length ? `<span>本行业热词：</span>${suggs.slice(0, 6).map((q) => `<button type="button" class="th-chip" data-lf-q="${esc(q)}">${esc(q)}</button>`).join('')}` : ''}
            </div>` : ''}
            ${S.grab?.running ? `<div class="banner"><span>正在抓取并计算赞粉比与爆款概率：${esc(S.grab.name || '')}…</span></div>` : ''}
          </div>

          <div class="lf-toolbar">
            <div class="th-chip-group">
              <span class="muted">粉丝上限：</span>
              ${[
                ['0', '不限'],
                ['5000', '≤ 5千粉'],
                ['10000', '≤ 1万粉'],
                ['50000', '≤ 5万粉'],
                ['100000', '≤ 10万粉'],
              ].map(([val, lb]) => `<button type="button" class="th-chip ${st.maxFans === val ? 'on' : ''}" data-lf-fans="${val}">${lb}</button>`).join('')}
            </div>
            <div class="th-chip-group">
              <span class="muted">最低点赞：</span>
              ${[
                ['0', '不限'],
                ['500', '≥ 500赞'],
                ['2000', '≥ 2千赞'],
                ['10000', '≥ 1万赞'],
              ].map(([val, lb]) => `<button type="button" class="th-chip ${st.minLikes === val ? 'on' : ''}" data-lf-likes="${val}">${lb}</button>`).join('')}
            </div>
            <span class="sp"></span>
            <div class="th-chip-group">
              <span class="muted">排序：</span>
              ${[
                ['prob', '爆款概率'],
                ['ratio', '赞粉比'],
                ['likes', '点赞数'],
                ['latest', '最新'],
              ].map(([val, lb]) => `<button type="button" class="th-chip ${st.sortBy === val ? 'on' : ''}" data-lf-sort="${val}">${lb}</button>`).join('')}
            </div>
          </div>

          <div class="content-scroll">
            ${selectedVisible.length ? `<div class="cf-batch-bar" style="margin-bottom:10px">
              <span>已勾选 <b>${selectedVisible.length}</b> 条低粉爆款</span>
              <span class="sp"></span>
              <button type="button" class="btn sm" id="lfBatchPickBtn">送去单条灵感拆解 (${selectedVisible.length})</button>
              <button type="button" class="btn sm secondary" id="lfBatchBenchBtn">横向对比找空档 (${Math.min(5, selectedVisible.length)})</button>
              <button type="button" class="text-btn" id="lfClearSelBtn">清空选择</button>
            </div>` : ''}
            ${shown.length ? `<div class="lf-grid">${shown.map((it) => {
              const vid = String(it.aweme_id || it.id || '');
              const ratio = it.like_follower_ratio;
              const isSaved = savedSet.has(vid);
              const isPicked = pickedSet.has(vid);
              const isSelected = selectedSet.has(vid);
              const coverLetter = esc(String(it.author || it.title || '爆').slice(0, 1));
              const coverUrl = it.cover_url || (it.cover ? `/api/workbench/video-cover?profile=${encodeURIComponent(curPid || 'legacy')}&id=${encodeURIComponent(vid)}` : '');
              return `<article class="lf-card ${isSelected ? 'picked' : ''}">
                <div class="row" style="justify-content:space-between;flex-wrap:wrap">
                  <div class="row" style="gap:6px;flex-wrap:wrap">
                    <label class="lf-select-chk ${isSelected ? 'on' : ''}">
                      <input type="checkbox" data-lf-sel="${esc(vid)}" ${isSelected ? 'checked' : ''}>
                      <span>${isSelected ? '已选' : '选择'}</span>
                    </label>
                    ${renderProbBadge(it.viral_prob, it.viral_formula || '', '爆款概率')}
                    ${ratio != null ? `<span class="badge ${ratio >= 1 ? 'warn' : 'info'}">赞粉比 ${ratio} 倍</span>` : '<span class="badge">粉丝未公开</span>'}
                    ${it.is_low_fan_viral ? '<span class="badge ok">低粉黑马</span>' : ''}
                  </div>
                  <span class="muted">${esc(shortDate(it.published_at || ''))}</span>
                </div>
                <div class="lf-card-head">
                  <div class="lf-cover-thumb">
                    ${coverUrl ? `<img src="${esc(coverUrl)}" alt="" loading="lazy" data-lf-cover-fallback="1">` : ''}
                    <span class="lf-avatar-ph" style="border:0;width:100%;height:100%" ${coverUrl ? 'hidden' : ''}>${coverLetter}</span>
                  </div>
                  <div style="min-width:0;flex:1">
                    <div class="lf-title">${esc(it.title || '无标题视频')}</div>
                    <div class="muted">${esc(it.author || '未知博主')} · ${it.followers != null ? `<b>${fmtNum(it.followers)} 粉</b>` : '粉丝数未知'}${it.keyword ? ` · 搜「${esc(it.keyword)}」` : ''}</div>
                  </div>
                </div>
                <div class="lf-stats">
                  <span>赞 <b class="num">${fmtNum(it.likes)}</b></span>
                  <span>评 <b class="num">${fmtNum(it.comments)}</b></span>
                  <span>藏 <b class="num">${fmtNum(it.favorites)}</b></span>
                  ${it.duration ? `<span>${fmtDur(it.duration)}</span>` : ''}
                </div>
                <div class="muted" style="font-size:11.5px">${esc(it.viral_formula || '')}</div>
                <div class="row" style="margin-top:auto;padding-top:4px;flex-wrap:wrap">
                  <button type="button" class="btn sm secondary" data-lf-comments="${esc(vid)}">看评论${it.comments ? ` (${fmtNum(it.comments)})` : ''}</button>
                  <button type="button" class="btn sm ${isPicked ? 'saved' : ''}" data-lf-inspire="${esc(vid)}">${isPicked ? '已在拆解台 →' : '+ 选入拆解'}</button>
                  <button type="button" class="btn sm secondary" data-lf-topic="${esc(vid)}">${isSaved ? '已在选题库' : '+ 收进选题'}</button>
                  ${it.url ? `<a class="text-btn" href="${esc(it.url)}" target="_blank" rel="noopener">原片 ↗</a>` : ''}
                </div>
              </article>`;
            }).join('')}</div>` : `
              <div class="empty-box">
                <h3>${anyRelaxed ? '当前「粉丝上限 / 最低点赞」下暂无匹配黑马' : '还没有低粉爆款搜索样本'}</h3>
                <p>${anyRelaxed ? `库里共有 ${allItems.length} 条已抓样本，部分粉丝数大于设定上限或尚未公开粉丝数。` : '在上方输入你所在行业的关键词并点「搜索挖掘黑马」，系统会自动抓取抖音视频并算出赞粉比与爆款概率。'}</p>
                ${anyRelaxed ? '<button type="button" class="btn sm" id="lfRelaxBtn">放宽粉丝上限查看全部样本</button>' : ''}
              </div>
            `}
          </div>
        </div>
      `;

      bindEvents(host, shown);
    }

    function bindEvents(host, items) {
      host.querySelectorAll('img[data-lf-cover-fallback]').forEach((img) => {
        img.addEventListener('error', () => {
          img.hidden = true;
          if (img.nextElementSibling) img.nextElementSibling.hidden = false;
        });
      });
      host.querySelector('#lfSettingsBtn')?.addEventListener('click', () => window.App.openLiveSettingsModal());
      host.querySelector('#lfDaysSel')?.addEventListener('change', (ev) => { st.days = ev.target.value; });
      host.querySelector('#lfSearchForm')?.addEventListener('submit', (ev) => {
        ev.preventDefault();
        runSearch(host, host.querySelector('#lfQueryInp')?.value || '');
      });
      host.querySelectorAll('[data-lf-q]').forEach((btn) => {
        btn.addEventListener('click', () => {
          st.query = btn.dataset.lfQ || '';
          const inp = host.querySelector('#lfQueryInp');
          if (inp) inp.value = st.query;
          runSearch(host, st.query);
        });
      });
      host.querySelectorAll('[data-lf-fans]').forEach((btn) => {
        btn.addEventListener('click', () => { st.maxFans = btn.dataset.lfFans; render(host); });
      });
      host.querySelectorAll('[data-lf-likes]').forEach((btn) => {
        btn.addEventListener('click', () => { st.minLikes = btn.dataset.lfLikes; render(host); });
      });
      host.querySelectorAll('[data-lf-sort]').forEach((btn) => {
        btn.addEventListener('click', () => { st.sortBy = btn.dataset.lfSort; render(host); });
      });
      host.querySelector('#lfRelaxBtn')?.addEventListener('click', () => {
        st.maxFans = '0';
        st.minLikes = '0';
        render(host);
      });

      const findItem = (vid) => items.find((x) => String(x.aweme_id || x.id) === String(vid));

      host.querySelectorAll('[data-lf-comments]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const vid = btn.dataset.lfComments;
          const it = findItem(vid) || {};
          const curPid = window.App.S.all?.profile_id || 'legacy';
          const coverUrl = it.cover_url || (it.cover ? `/api/workbench/video-cover?profile=${encodeURIComponent(curPid)}&id=${encodeURIComponent(vid)}` : '');
          window.CommentsDrawer?.open({
            videoId: vid,
            title: it.title || '',
            author: it.author || '',
            likes: it.likes,
            commentsCount: it.comments,
            url: it.url || '',
            coverUrl,
          });
        });
      });
      host.querySelectorAll('[data-lf-sel]').forEach((chk) => {
        chk.addEventListener('change', () => {
          const vid = String(chk.dataset.lfSel || '');
          const set = new Set((st.selectedIds || []).map(String));
          if (chk.checked) set.add(vid);
          else set.delete(vid);
          st.selectedIds = Array.from(set);
          render(host);
        });
      });
      host.querySelector('#lfClearSelBtn')?.addEventListener('click', () => {
        st.selectedIds = [];
        render(host);
      });
      host.querySelector('#lfBatchPickBtn')?.addEventListener('click', async () => {
        const ids = (st.selectedIds || []).slice();
        if (!ids.length) return;
        try {
          const res = await window.App.api('/api/studio/breakdown/pick', 'POST', { video_ids: ids, auto_start: true });
          st.selectedIds = [];
          await window.App.loadAll(true);
          if (res.running) window.App.pollGrab('拆解选中的视频');
          location.hash = `#inspire/vid=${encodeURIComponent(ids[0])}`;
        } catch (err) {
          window.App.toast(err.message, 'err');
        }
      });
      host.querySelector('#lfBatchBenchBtn')?.addEventListener('click', () => {
        const ids = (st.selectedIds || []).slice(0, 5);
        if (!ids.length) return;
        st.selectedIds = [];
        if (window.SurveyModule?.setBenchSelection) window.SurveyModule.setBenchSelection(ids);
        location.hash = '#inspire/bench';
      });
      host.querySelectorAll('[data-lf-inspire]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          const vid = btn.dataset.lfInspire;
          const already = new Set((window.App.S.all?.video_breakdown?.picked_ids || []).map(String)).has(String(vid));
          try {
            const res = await window.App.api('/api/studio/breakdown/pick', 'POST', { video_ids: [vid], auto_start: !already });
            await window.App.loadAll(true);
            if (res.running) window.App.pollGrab('拆解选中的视频');
          } catch (err) {
            window.App.toast(err.message, 'err');
            return;
          }
          location.hash = `#inspire/vid=${encodeURIComponent(vid)}`;
        });
      });
      host.querySelectorAll('[data-lf-topic]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const it = findItem(btn.dataset.lfTopic);
          if (!it) return;
          const fansText = it.followers != null ? `${window.App.fmtNum(it.followers)}粉` : '未知粉';
          window.App.openCreateTopicModal({
            name: it.title || '',
            angle: `借鉴低粉黑马（${it.author} · ${fansText}获${window.App.fmtNum(it.likes)}赞），用我的人设重新演绎`,
            note: it.viral_formula || '',
            viral_prob: it.viral_prob,
            viral_formula: it.viral_formula || '',
            ref_video_id: it.aweme_id || it.id || '',
          });
        });
      });
    }

    return { render, refresh };
  })();

  /* ========================================================================
   *  模块 4：视频伴随评论抽屉（配合对标视频 / 低粉爆款 / 拆解页原位看评论）
   * ====================================================================== */
  const CommentsDrawer = (() => {
    const st = {
      videoId: '',
      seed: {},
      data: null,
      loading: false,
      fetching: false,
      aiRunning: false,
      error: '',
      tab: 'comments',
      intentFilter: 'all',
      wordFilter: '',
      manualOpen: false,
      backdropBound: false,
    };

    function drawerEls() {
      return {
        wrap: document.getElementById('commentDrawer'),
        panel: document.getElementById('commentDrawerBody'),
      };
    }

    function close() {
      const { wrap } = drawerEls();
      if (wrap) wrap.hidden = true;
    }

    async function loadPanel(autoFetchIfEmpty = true) {
      if (!st.videoId) return;
      st.loading = true;
      st.error = '';
      render();
      try {
        const res = await window.App.api(`/api/studio/comments/video?video_id=${encodeURIComponent(st.videoId)}`);
        st.data = res;
        st.loading = false;
        render();
        if (autoFetchIfEmpty && !res.has_comments && /^\d{10,24}$/.test(st.videoId)) {
          await fetchLive({ useAi: false, fresh: true });
        }
      } catch (err) {
        st.loading = false;
        st.error = err.message;
        render();
      }
    }

    async function fetchLive({ useAi = false, fresh = false } = {}) {
      if (!st.videoId || st.fetching || st.aiRunning) return;
      if (useAi) st.aiRunning = true;
      else st.fetching = true;
      st.error = '';
      render();
      try {
        const res = await window.App.api('/api/studio/comments/fetch', 'POST', {
          video_id: st.videoId,
          use_ai: Boolean(useAi),
          fresh: Boolean(fresh),
        });
        st.data = res;
        if (useAi) st.tab = 'topics';
        window.App.loadAll(true).catch(() => {});
      } catch (err) {
        st.error = err.message;
        window.App.toast(err.message, 'err');
      } finally {
        st.fetching = false;
        st.aiRunning = false;
        render();
      }
    }

    async function submitManual(commentsText, titleText, useAi) {
      if (!commentsText.trim()) return;
      st.fetching = true;
      st.error = '';
      render();
      try {
        const res = await window.App.api('/api/studio/comments/fetch', 'POST', {
          video_id: st.videoId,
          title: titleText,
          manual_comments: commentsText,
          use_ai: Boolean(useAi),
        });
        st.data = res;
        st.manualOpen = false;
        window.App.toast('已分析贴入的评论');
      } catch (err) {
        st.error = err.message;
        window.App.toast(err.message, 'err');
      } finally {
        st.fetching = false;
        render();
      }
    }

    async function open(opts) {
      const { wrap } = drawerEls();
      if (!wrap) return;
      if (!st.backdropBound) {
        wrap.addEventListener('click', (ev) => {
          if (ev.target === wrap) close();
        });
        st.backdropBound = true;
      }
      const cfg = typeof opts === 'string' ? { videoId: opts } : (opts || {});
      const vid = String(cfg.videoId || '').trim();
      if (!vid) return;
      if (st.videoId !== vid) {
        st.data = null;
        st.tab = 'comments';
        st.intentFilter = 'all';
        st.wordFilter = '';
        st.manualOpen = false;
      }
      st.videoId = vid;
      st.seed = cfg;
      st.error = '';
      wrap.hidden = false;
      await loadPanel(true);
    }

    function render() {
      const { wrap, panel } = drawerEls();
      if (!wrap || !panel || wrap.hidden) return;
      const { esc, fmtNum, renderIntentBar, renderProbBadge } = window.App;
      const v = (st.data && st.data.video) || {};
      const title = v.title || st.seed.title || `视频 ${st.videoId.slice(-6)}`;
      const author = v.author || st.seed.author || '未知博主';
      const likes = v.likes != null ? v.likes : st.seed.likes;
      const commentsCount = v.comments_count != null ? v.comments_count : st.seed.commentsCount;
      const url = v.url || st.seed.url || '';
      const coverUrl = v.cover_url || st.seed.coverUrl || '';
      const coverLetter = esc(String(author || title || '评').slice(0, 1));

      const comments = Array.isArray(st.data?.comments) ? st.data.comments : [];
      const hotWords = Array.isArray(st.data?.hot_words) ? st.data.hot_words : [];
      const aiTopics = Array.isArray(st.data?.ai_topics) ? st.data.ai_topics : [];
      const clusters = Array.isArray(st.data?.pain_clusters) ? st.data.pain_clusters : [];
      const topicTotal = aiTopics.length + clusters.length;

      const filteredComments = comments.filter((c) => {
        if (st.intentFilter === 'question' && !c.is_q && c.intent !== 'question') return false;
        if (st.intentFilter === 'critique' && c.intent !== 'critique') return false;
        if (st.wordFilter && !String(c.text || '').toLowerCase().includes(st.wordFilter.toLowerCase())) return false;
        return true;
      });

      panel.innerHTML = `
        <div class="cm-drawer-head">
          <div class="cm-drawer-thumb">
            ${coverUrl ? `<img src="${esc(coverUrl)}" alt="" data-cm-cover-fb="1">` : ''}
            <span ${coverUrl ? 'hidden' : ''}>${coverLetter}</span>
          </div>
          <div style="min-width:0;flex:1">
            <div class="cm-drawer-title">${esc(title)}</div>
            <div class="muted" style="font-size:12px;margin-top:3px">
              ${esc(author)}
              ${likes != null ? ` · 赞 ${fmtNum(likes)}` : ''}
              ${commentsCount != null ? ` · 抖音总评 ${fmtNum(commentsCount)}` : ''}
            </div>
            <div class="row" style="gap:6px;margin-top:8px;flex-wrap:wrap">
              <button type="button" class="btn sm secondary" id="cmRefetchBtn" ${st.fetching ? 'disabled' : ''}>${st.fetching ? '抓取中…' : '重新抓热评'}</button>
              <button type="button" class="btn sm secondary" id="cmToggleManualBtn">${st.manualOpen ? '收起手动粘贴' : '手动贴评论'}</button>
              ${url ? `<a class="btn sm secondary" href="${esc(url)}" target="_blank" rel="noopener">原视频 ↗</a>` : ''}
            </div>
          </div>
          <button type="button" class="btn sm secondary" id="cmDrawerCloseBtn" aria-label="关闭评论抽屉">× 关闭</button>
        </div>

        <div class="cm-drawer-tabs">
          <button type="button" class="th-mode-tab ${st.tab === 'comments' ? 'on' : ''}" data-cm-tab="comments">真实评论 (${st.data?.valid_count || 0})</button>
          <button type="button" class="th-mode-tab ${st.tab === 'topics' ? 'on' : ''}" data-cm-tab="topics">痛点挖选题 (${topicTotal})</button>
          <span class="sp"></span>
          ${st.data?.raw_count ? `<span class="muted" style="font-size:11.5px">已采 ${st.data.raw_count} 条去水</span>` : ''}
        </div>

        <div class="cm-drawer-body">
          ${st.error ? `<div class="th-notice err" style="margin-bottom:10px"><span>${esc(st.error)}</span></div>` : ''}
          ${(st.loading || st.fetching) ? `<div class="card" style="padding:16px;margin-bottom:10px">
            <b>${st.fetching ? '正在打开抖音视频页读取热评（约 5–15 秒）…' : '正在加载评论记录…'}</b>
            <div class="muted" style="margin-top:4px">抓取后自动过滤表情刷屏与水词，按点赞排序保留真实追问和槽点。</div>
          </div>` : ''}

          ${st.manualOpen ? `<form id="cmInlineManualForm" class="card form" style="margin-bottom:12px">
            <b>手动粘贴这条视频下的评论（每行一条）</b>
            <textarea class="inp" name="comments" rows="5" required placeholder="把抖音评论直接复制贴进来（每行一条）"></textarea>
            <div class="row" style="justify-content:space-between;gap:8px;flex-wrap:wrap">
              <label class="sv-chk"><input type="checkbox" name="use_ai"> 用 AI 提炼选题</label>
              <button type="submit" class="btn sm" ${st.fetching ? 'disabled' : ''}>立即分析</button>
            </div>
          </form>` : ''}

          ${st.tab === 'comments' ? `
            ${st.data?.has_comments ? `
              <div class="card form" style="margin-bottom:10px">
                ${renderIntentBar(st.data.intent_breakdown)}
                ${hotWords.length ? `<div class="sv-chips-line" style="margin-top:6px">
                  ${hotWords.map((w) => `<button type="button" class="th-chip ${st.wordFilter === w.word ? 'on' : ''}" data-cm-word="${esc(w.word)}">${esc(w.word)} (${w.count})</button>`).join('')}
                  ${st.wordFilter ? `<button type="button" class="text-btn" id="cmClearWordBtn">清除筛选</button>` : ''}
                </div>` : ''}
              </div>
              <div class="row" style="justify-content:space-between;margin-bottom:8px;flex-wrap:wrap;gap:6px">
                <div class="th-chip-group">
                  <button type="button" class="th-chip ${st.intentFilter === 'all' ? 'on' : ''}" data-cm-if="all">全部 (${comments.length})</button>
                  <button type="button" class="th-chip ${st.intentFilter === 'question' ? 'on' : ''}" data-cm-if="question">只看提问</button>
                  <button type="button" class="th-chip ${st.intentFilter === 'critique' ? 'on' : ''}" data-cm-if="critique">只看吐槽</button>
                </div>
                <span class="muted" style="font-size:12px">显示 ${filteredComments.length} 条</span>
              </div>
              ${filteredComments.length ? `<div class="vb-comment-list">
                ${filteredComments.map((c) => `<div class="cm-item-card">
                  <div class="vb-comment-text">${esc(c.text)}</div>
                  <div class="vb-comment-foot" style="margin-top:6px">
                    <span class="badge ${c.intent === 'critique' ? 'warn' : (c.is_q ? 'info' : '')}">${c.intent === 'critique' ? '吐槽/顾虑' : (c.is_q ? '观众提问' : '评论原话')}</span>
                    <span>赞 ${fmtNum(c.likes)}</span>
                    <span class="sp"></span>
                    <button type="button" class="text-btn" data-cm-quote-topic="${esc(c.text)}">+ 转选题</button>
                  </div>
                </div>`).join('')}
              </div>` : '<div class="empty-box"><p>当前筛选下没有匹配的评论原话。</p></div>'}
            ` : (!st.loading && !st.fetching ? `<div class="empty-box">
              <h3>这条视频暂未获取到评论样本</h3>
              <p>${st.data?.account_logged_in === false ? '当前未登录抖音小号，请点「手动贴评论」或先到设置登录小号。' : '点击上方「重新抓热评」再试一次，或点击「手动贴评论」粘贴评论分析。'}</p>
            </div>` : '')}
          ` : `
            <div class="row" style="justify-content:space-between;margin-bottom:10px;gap:8px;flex-wrap:wrap">
              <span class="muted" style="font-size:12.5px">根据这条视频评论区的真实追问与吐槽生成的拍摄切口</span>
              <button type="button" class="btn sm" id="cmAiMineBtn" ${st.aiRunning || !st.data?.has_comments ? 'disabled' : ''}>${st.aiRunning ? 'AI 提炼中…' : '✨ AI 结合人设提炼'}</button>
            </div>
            ${st.data?.ai_summary ? `<div class="quote-box" style="margin-bottom:10px"><b>AI 总结核心卡点：</b>${esc(st.data.ai_summary)}</div>` : ''}
            ${topicTotal ? `<div class="form" style="gap:10px">
              ${aiTopics.map((t) => `<div class="pain-card">
                <div class="row" style="justify-content:space-between;flex-wrap:wrap">
                  <span class="badge purple">AI 提炼选题</span>
                  ${renderProbBadge(t.viral_prob, t.viral_formula || '', '爆款概率')}
                </div>
                <div class="sv-sug-title">${esc(t.title)}</div>
                ${t.quote ? `<div class="quote-box">原评：“${esc(t.quote)}”<small>${t.quote_verified ? '原话已核实' : '原意提炼'}</small></div>` : ''}
                ${t.opening ? `<div class="sv-sug-row"><b>前3秒钩子：</b>${esc(t.opening)}</div>` : ''}
                ${t.angle ? `<div class="sv-sug-row"><b>怎么拍：</b>${esc(t.angle)}</div>` : ''}
                <div class="sv-sug-actions"><button type="button" class="btn sm" data-cm-save-topic="${esc(t.title)}" data-opening="${esc(t.opening || '')}" data-angle="${esc(t.angle || '')}" data-prob="${esc(t.viral_prob || '')}" data-formula="${esc(t.viral_formula || '')}">+ 收进我的选题</button></div>
              </div>`).join('')}
              ${clusters.map((c) => `<div class="pain-card">
                <div class="row" style="justify-content:space-between;flex-wrap:wrap">
                  <span class="badge info">${esc(c.label || '本机聚类痛点')} · ${c.count}条</span>
                  ${renderProbBadge(c.viral_prob, c.viral_formula || '', '爆款概率')}
                </div>
                <div class="sv-sug-title">${esc(c.suggested_title || c.title)}</div>
                ${c.sample_text ? `<div class="quote-box">最高共鸣原评：“${esc(c.sample_text)}”<small>点赞 ${fmtNum(c.max_likes)}</small></div>` : ''}
                <div class="sv-sug-row"><b>观众想要：</b>${esc(c.want || '')}</div>
                <div class="sv-sug-row"><b>怎么拍：</b>${esc(c.angle || '')}</div>
                <div class="sv-sug-actions"><button type="button" class="btn sm secondary" data-cm-save-topic="${esc(c.suggested_title || c.title)}" data-opening="${esc(c.opening || '')}" data-angle="${esc(c.angle || '')}" data-prob="${esc(c.viral_prob || '')}" data-formula="${esc(c.viral_formula || '')}">+ 收进我的选题</button></div>
              </div>`).join('')}
            </div>` : '<div class="empty-box"><p>先切到「真实评论」抓取或贴入评论，再来看系统为你提炼的痛点选题。</p></div>'}
          `}
        </div>
      `;

      bindEvents(panel, title);
    }

    function bindEvents(panel, videoTitle) {
      panel.querySelectorAll('img[data-cm-cover-fb]').forEach((img) => {
        img.addEventListener('error', () => {
          img.hidden = true;
          if (img.nextElementSibling) img.nextElementSibling.hidden = false;
        });
      });
      panel.querySelector('#cmDrawerCloseBtn')?.addEventListener('click', close);
      panel.querySelector('#cmRefetchBtn')?.addEventListener('click', () => fetchLive({ useAi: false, fresh: true }));
      panel.querySelector('#cmToggleManualBtn')?.addEventListener('click', () => {
        st.manualOpen = !st.manualOpen;
        render();
      });
      panel.querySelector('#cmAiMineBtn')?.addEventListener('click', () => fetchLive({ useAi: true, fresh: false }));
      panel.querySelectorAll('[data-cm-tab]').forEach((btn) => {
        btn.addEventListener('click', () => {
          st.tab = btn.dataset.cmTab;
          render();
        });
      });
      panel.querySelectorAll('[data-cm-word]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const w = btn.dataset.cmWord || '';
          st.wordFilter = st.wordFilter === w ? '' : w;
          render();
        });
      });
      panel.querySelector('#cmClearWordBtn')?.addEventListener('click', () => {
        st.wordFilter = '';
        render();
      });
      panel.querySelectorAll('[data-cm-if]').forEach((btn) => {
        btn.addEventListener('click', () => {
          st.intentFilter = btn.dataset.cmIf;
          render();
        });
      });
      panel.querySelector('#cmInlineManualForm')?.addEventListener('submit', (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        submitManual(String(fd.get('comments') || ''), videoTitle, Boolean(fd.get('use_ai')));
      });
      panel.querySelectorAll('[data-cm-quote-topic]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const quote = btn.dataset.cmQuoteTopic || '';
          window.App.openCreateTopicModal({
            name: `回应评论：${window.App.shortText(quote, 26)}`,
            opening: `我看评论区很多朋友都在说「${window.App.shortText(quote, 34)}」，今天直接拆明白`,
            angle: `针对视频「${window.App.shortText(videoTitle, 24)}」的评论区热点提问做单点深讲`,
            ref_video_id: st.videoId,
          });
        });
      });
      panel.querySelectorAll('[data-cm-save-topic]').forEach((btn) => {
        btn.addEventListener('click', () => {
          window.App.openCreateTopicModal({
            name: btn.dataset.cmSaveTopic || '',
            opening: btn.dataset.opening || '',
            angle: btn.dataset.angle || '',
            viral_prob: btn.dataset.prob ? Number(btn.dataset.prob) : undefined,
            viral_formula: btn.dataset.formula || '',
            ref_video_id: st.videoId,
          });
        });
      });
    }

    return { open, close };
  })();

  window.LowFanModule = LowFan;
  window.CommentsDrawer = CommentsDrawer;
  window.CommentsModule = { refresh: async () => {}, open: (vid) => CommentsDrawer.open(vid) };
})();
