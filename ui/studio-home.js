(function () {
  'use strict';

  function getPersona() {
    return (window.App.S.all && window.App.S.all.persona) || {};
  }

  /* ========================================================================
   *  轻量「添加 / 管理对标博主」弹窗（取代杂乱的 10 列大表）
   * ====================================================================== */
  function openManageCreatorsModal(notice = null) {
    const { S, esc, fmtNum, api, loadAll, toast, pollGrab, openModal, closeModal } = window.App;
    const renderModal = (curNotice = notice) => {
      const accounts = Array.isArray(S.all?.accounts) ? S.all.accounts : [];
      const noticeHtml = curNotice && curNotice.text
        ? `<div class="th-notice ${curNotice.kind === 'err' ? 'err' : ''}" id="peerModalNotice" style="margin-bottom:10px"><span>${esc(curNotice.text)}</span></div>`
        : '';
      openModal(`
        <h2>管理对标博主（${accounts.length} 位）</h2>
        <form id="peerAddCreatorForm" class="row" style="margin-bottom:10px">
          <input class="inp" name="url" required placeholder="粘贴博主主页链接、分享短链接/口令，或该博主的一条视频链接" style="flex:1">
          <input class="inp" name="name" placeholder="备注名（可选）" style="width:130px">
          <button type="submit" class="btn sm" id="peerAddSubmitBtn">+ 添加博主</button>
        </form>
        ${noticeHtml}
        <div class="modal-scroll" style="max-height:360px">
          ${accounts.length ? accounts.map((a) => `
            <div class="done-item">
              <div style="min-width:0;flex:1">
                <div><b>${esc(a.name || '待识别博主')}</b> <span class="badge ${a.enabled ? 'ok' : ''}">${a.enabled ? '追踪中' : '已暂停'}</span></div>
                <div class="muted">${a.followers != null ? `粉丝 ${fmtNum(a.followers)} · ` : ''}已收 ${a.works || 0} 条${a.last ? ` · 更新 ${esc(String(a.last).slice(0, 16))}` : ''}</div>
                ${a.error ? `<div class="muted" style="color:var(--danger)">${esc(a.error)}</div>` : ''}
              </div>
              <div class="row" style="gap:6px">
                <button type="button" class="btn sm secondary" data-peer-refresh="${esc(a.id)}">刷新他</button>
                <button type="button" class="btn sm secondary" data-peer-toggle="${esc(a.id)}" data-next="${a.enabled ? '0' : '1'}">${a.enabled ? '暂停' : '启用'}</button>
                <button type="button" class="btn sm danger" data-peer-del="${esc(a.id)}">移除</button>
              </div>
            </div>
          `).join('') : '<div class="empty-box">暂无对标博主，请在上方粘贴抖音博主主页链接或视频链接添加。</div>'}
        </div>
        <div class="actions">
          <button type="button" class="btn secondary" id="peerGrabAllBtn">立即检查所有博主更新</button>
          <span class="sp"></span>
          <a href="#eagle/compare" class="text-btn" id="peerGoArchiveTableBtn">查看完整对比大表 →</a>
          <button type="button" class="btn" id="peerCloseManageBtn">完成</button>
        </div>
      `, true);

      document.getElementById('peerCloseManageBtn')?.addEventListener('click', closeModal);
      document.getElementById('peerGoArchiveTableBtn')?.addEventListener('click', closeModal);
      document.getElementById('peerGrabAllBtn')?.addEventListener('click', async () => {
        try {
          await api('/api/studio/grab', 'POST', {});
          closeModal();
          pollGrab('检查对标博主更新');
        } catch (err) {
          renderModal({ kind: 'err', text: err.message });
          toast(err.message, 'err');
        }
      });
      document.getElementById('peerAddCreatorForm')?.addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const submitBtn = document.getElementById('peerAddSubmitBtn');
        if (submitBtn) {
          submitBtn.disabled = true;
          submitBtn.textContent = '识别中…';
        }
        try {
          const res = await api('/api/studio/accounts', 'POST', {
            url: String(fd.get('url') || '').trim(),
            name: String(fd.get('name') || '').trim(),
          });
          await loadAll(true);
          if (res?.auto_syncing) {
            renderModal({ kind: 'ok', text: '已添加博主！正在后台自动抓取主页和最近作品…' });
            toast('已添加博主，正在后台同步作品…');
            pollGrab('同步新添加的对标博主');
          } else {
            renderModal({ kind: 'ok', text: '已添加对标博主，可点击右侧「刷新他」读取作品。' });
            toast('已添加对标博主');
          }
        } catch (err) {
          renderModal({ kind: 'err', text: err.message });
          toast(err.message, 'err');
        } finally {
          if (submitBtn) {
            submitBtn.disabled = false;
            submitBtn.textContent = '+ 添加博主';
          }
        }
      });
      document.querySelectorAll('[data-peer-refresh]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          try {
            await api('/api/studio/accounts/refresh', 'POST', { id: btn.dataset.peerRefresh });
            closeModal();
            pollGrab('刷新对标博主');
          } catch (err) {
            renderModal({ kind: 'err', text: err.message });
            toast(err.message, 'err');
          }
        });
      });
      document.querySelectorAll('[data-peer-toggle]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          try {
            await api(`/api/studio/accounts/${encodeURIComponent(btn.dataset.peerToggle)}`, 'PATCH', {
              enabled: btn.dataset.next === '1',
            });
            await loadAll(true);
            renderModal(null);
          } catch (err) {
            renderModal({ kind: 'err', text: err.message });
            toast(err.message, 'err');
          }
        });
      });
      document.querySelectorAll('[data-peer-del]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          try {
            await api(`/api/studio/accounts/${encodeURIComponent(btn.dataset.peerDel)}`, 'DELETE');
            await loadAll(true);
            renderModal(null);
            toast('已移除博主');
          } catch (err) {
            renderModal({ kind: 'err', text: err.message });
            toast(err.message, 'err');
          }
        });
      });
    };
    renderModal(notice);
  }

  /* ========================================================================
   *  模块 2：对标更新（#peers，单博主独立工作区 + 3:4 封面视觉瀑布 + 爆发倍数）
   * ====================================================================== */
  function renderCreatorFeed() {
    const { S, esc, fmtNum, fmtDur, shortDate, renderProbBadge } = window.App;
    const all = S.all || {};
    const cf = all.creator_feed || {};
    const profileId = all.profile_id || 'legacy';
    const creators = Array.isArray(cf.creators) ? cf.creators : [];
    const videos = Array.isArray(cf.items) ? cf.items.slice() : [];

    if (!creators.length) {
      return `<div class="empty-box">
        <h3>还没有添加对标博主</h3>
        <p>点击上方或这里添加同行抖音博主，每位博主的头像、简介与最近作品都会独立展示。</p>
        <button type="button" class="btn sm" id="cfEmptyManageBtn">+ 添加对标博主</button>
      </div>`;
    }

    let activeCreator = creators.find((c) => String(c.id) === String(S.selectedCreatorId));
    if (!activeCreator) {
      activeCreator = creators.find((c) => c.enabled && c.video_count > 0)
        || creators.find((c) => c.enabled)
        || creators[0];
      S.selectedCreatorId = String(activeCreator.id);
    }

    let visibleVideos = videos.filter((v) => {
      if (String(v.creator_id || '') !== String(activeCreator.id)) return false;
      if (S.onlyUnread && v.viewed) return false;
      return true;
    });

    if (S.peersSort === 'burst') {
      visibleVideos.sort((a, b) => Number(b.burst_ratio ?? -1) - Number(a.burst_ratio ?? -1) || Number(b.likes || 0) - Number(a.likes || 0));
    } else if (S.peersSort === 'prob') {
      visibleVideos.sort((a, b) => Number(b.viral_prob || 0) - Number(a.viral_prob || 0) || Number(b.likes || 0) - Number(a.likes || 0));
    }

    const rosterHtml = `
      <aside class="cf-roster">
        <div class="cf-roster-head">
          <span>对标博主 (${creators.length})</span>
          <button type="button" class="btn sm" id="cfRosterAddBtn">+ 添加</button>
        </div>
        <div class="cf-roster-list">
          ${creators.map((c) => {
            const active = String(c.id) === String(activeCreator.id);
            const unread = Number(c.unread_count ?? 0);
            const total = Number(c.video_count ?? 0);
            const paused = !c.enabled;
            const avatarUrl = c.avatar || `/api/workbench/creator-avatar?profile=${encodeURIComponent(profileId)}&id=${encodeURIComponent(c.id)}`;
            const initial = esc(String(c.name || '?').slice(0, 1));
            const subHint = total > 0
              ? `${c.followers != null ? `粉丝 ${fmtNum(c.followers)} · ` : ''}${total} 条${paused ? ' · 已暂停' : ''}`
              : (c.error ? '待同步 / 重复记录' : '尚未抓取作品');
            return `<button type="button" class="cf-roster-item ${active ? 'active' : ''} ${paused ? 'paused' : ''}" data-cf-creator="${esc(c.id)}">
              <span class="cf-roster-avatar">
                <img src="${esc(avatarUrl)}" alt="" data-avatar-fallback="1"><span hidden>${initial}</span>
              </span>
              <span class="cf-creator-info">
                <span class="cf-creator-name">${esc(c.name || c.id)}</span>
                <span class="cf-creator-sub">${esc(subHint)}</span>
              </span>
              <span class="${unread ? 'cf-unread-pill' : 'cf-read-pill'}">${unread}</span>
            </button>`;
          }).join('')}
        </div>
      </aside>
    `;

    const heroAvatarUrl = activeCreator.avatar || `/api/workbench/creator-avatar?profile=${encodeURIComponent(profileId)}&id=${encodeURIComponent(activeCreator.id)}`;
    const heroInitial = esc(String(activeCreator.name || '博').slice(0, 1));
    const hasHomepage = /^https:\/\/www\.douyin\.com\/user\//.test(String(activeCreator.url || ''));
    const activeUnread = Number(activeCreator.unread_count ?? 0);

    const heroHtml = `
      <div class="cf-hero">
        <div class="cf-hero-top">
          <span class="cf-hero-avatar">
            <img src="${esc(heroAvatarUrl)}" alt="" data-avatar-fallback="1"><span hidden>${heroInitial}</span>
          </span>
          <div class="cf-hero-main">
            <div class="row" style="gap:8px;flex-wrap:wrap">
              <h2 class="cf-hero-name">${esc(activeCreator.name || activeCreator.id)}</h2>
              <span class="badge ${activeCreator.enabled ? 'ok' : ''}">${activeCreator.enabled ? '追踪中' : '已暂停'}</span>
            </div>
            <div class="cf-hero-stats">
              <span>粉丝 <b>${activeCreator.followers != null ? fmtNum(activeCreator.followers) : '未知'}</b></span>
              <span>近期均赞 <b>${activeCreator.median_likes != null ? fmtNum(activeCreator.median_likes) : '暂无'}</b></span>
              <span>已收 <b>${activeCreator.video_count || 0}</b> 条</span>
              <span>未看 <b>${activeUnread}</b> 条</span>
              ${activeCreator.checked_at ? `<span class="muted">更新 ${esc(shortDate(activeCreator.checked_at))}</span>` : ''}
            </div>
            ${activeCreator.signature ? `<div class="cf-hero-bio">${esc(activeCreator.signature)}</div>` : ''}
          </div>
          <div class="cf-hero-actions">
            <button type="button" class="btn sm" data-cf-refresh-one="${esc(activeCreator.id)}">刷新他</button>
            ${hasHomepage ? `<a class="btn sm secondary" href="${esc(activeCreator.url)}" target="_blank" rel="noopener">抖音主页 ↗</a>` : ''}
            <button type="button" class="btn sm secondary" id="cfMarkAllViewedBtn" ${activeUnread === 0 ? 'disabled' : ''}>标为已看</button>
            <button type="button" class="btn sm secondary" data-cf-toggle-one="${esc(activeCreator.id)}" data-next="${activeCreator.enabled ? '0' : '1'}">${activeCreator.enabled ? '暂停' : '启用'}</button>
            <button type="button" class="btn sm danger" data-cf-del-one="${esc(activeCreator.id)}">移除</button>
          </div>
        </div>
        ${activeCreator.error ? `<div class="th-notice err" style="margin-top:8px"><span>${esc(activeCreator.error)}</span></div>` : ''}
      </div>
    `;

    const checkedSet = new Set((S.peerCheckedIds || []).map(String));
    const pickedSet = new Set((all.video_breakdown?.picked_ids || []).map(String));
    const checkedForCreator = visibleVideos.filter((v) => checkedSet.has(String(v.id || '')));

    const toolbarHtml = `
      <div class="cf-stage-bar">
        <div class="cf-bar-status">当前博主 <b>${esc(activeCreator.name || '')}</b> · 显示 <b>${visibleVideos.length}</b> 条作品 · 勾选后送去「灵感拆解」</div>
        <div class="cf-bar-actions">
          <div class="th-chip-group">
            <button type="button" class="th-chip ${S.peersSort === 'latest' ? 'on' : ''}" data-peers-sort="latest">最新发布</button>
            <button type="button" class="th-chip ${S.peersSort === 'burst' ? 'on' : ''}" data-peers-sort="burst">按爆发倍数</button>
            <button type="button" class="th-chip ${S.peersSort === 'prob' ? 'on' : ''}" data-peers-sort="prob">按爆款概率</button>
          </div>
          <label class="vb-check" style="font-size:12.5px"><input type="checkbox" id="cfOnlyUnreadChk" ${S.onlyUnread ? 'checked' : ''}> 仅看未看</label>
        </div>
      </div>
      ${checkedForCreator.length ? `<div class="cf-batch-bar">
        <span>已勾选 <b>${checkedForCreator.length}</b> 条作品</span>
        <span class="sp"></span>
        <button type="button" class="btn sm" id="cfBatchPickBtn">送去单条灵感拆解 (${checkedForCreator.length})</button>
        <button type="button" class="btn sm secondary" id="cfBatchBenchBtn">横向对比找空档 (${Math.min(5, checkedForCreator.length)})</button>
        <button type="button" class="text-btn" id="cfClearCheckBtn">清空选择</button>
      </div>` : ''}
    `;

    const gridHtml = visibleVideos.length
      ? `<div class="cf-photo-grid">
          ${visibleVideos.map((v) => {
            const vid = String(v.id || '');
            const coverUrl = v.cover_url || '';
            const initial = esc(String(v.creator_name || activeCreator.name || '对').slice(0, 1));
            const burst = v.burst_ratio;
            const isChecked = checkedSet.has(vid);
            const isPicked = pickedSet.has(vid);
            return `<article class="cf-photo-card ${v.viewed ? '' : 'unread'} ${isChecked ? 'picked' : ''}" data-cf-card="${esc(vid)}">
              <div class="cf-photo-thumb">
                ${coverUrl ? `<img class="cf-cover-img" src="${esc(coverUrl)}" alt="" loading="lazy" data-cover-fallback="1">` : ''}
                <span class="cf-cover-fallback" ${coverUrl ? 'hidden' : ''}>${initial}</span>
                <label class="cf-select-pill ${isChecked ? 'on' : ''}">
                  <input type="checkbox" data-cf-sel="${esc(vid)}" ${isChecked ? 'checked' : ''}>
                  <span>${isChecked ? '已选' : '选择'}</span>
                </label>
                ${!v.viewed ? '<span class="cf-cover-unread" style="top:34px">未看</span>' : ''}
                <span class="cf-photo-prob">${renderProbBadge(v.viral_prob, v.viral_formula || '', '爆款概率')}</span>
                <div class="cf-photo-overlay">
                  <span>赞 ${fmtNum(v.likes)} · 评 ${fmtNum(v.comments)}</span>
                  ${v.duration ? `<span>${fmtDur(v.duration)}</span>` : ''}
                </div>
              </div>
              <div class="cf-photo-body">
                <div class="row" style="justify-content:space-between;gap:6px;font-size:11.5px;color:var(--muted)">
                  <span>${esc(v.date || shortDate(v.published_at || ''))}</span>
                  <span class="row" style="gap:4px">
                    ${burst != null ? `<span class="badge ${burst >= 2 ? 'warn' : 'info'}" title="${esc(v.viral_formula || '')}">较均赞 ${burst} 倍</span>` : ''}
                    ${v.has_report ? '<span class="badge ok">已拆</span>' : ''}
                  </span>
                </div>
                <div class="cf-video-title" title="${esc(v.title || '')}">${esc(v.title || '未命名作品')}</div>
                <div class="row" style="gap:5px;margin-top:auto;padding-top:4px;flex-wrap:wrap">
                  <button type="button" class="btn sm ${isPicked ? 'saved' : ''}" data-cf-break="${esc(vid)}">${isPicked ? '已在拆解台 →' : '+ 选入拆解'}</button>
                  <button type="button" class="btn sm secondary" data-cf-comments="${esc(vid)}">看评论${v.comments ? ` (${fmtNum(v.comments)})` : ''}</button>
                  <button type="button" class="btn sm secondary" data-cf-topic="${esc(vid)}" data-title="${esc(v.title || '')}" data-prob="${esc(v.viral_prob || '')}" data-formula="${esc(v.viral_formula || '')}">+ 选题</button>
                  <button type="button" class="text-btn" data-cf-view="${esc(vid)}" data-next="${v.viewed ? '0' : '1'}">${v.viewed ? '标未看' : '已看'}</button>
                  ${v.url ? `<a class="text-btn" href="${esc(v.url)}" target="_blank" rel="noopener">原片 ↗</a>` : ''}
                </div>
              </div>
            </article>`;
          }).join('')}
        </div>`
      : `<div class="empty-box">
          <h3>${S.onlyUnread ? '这位博主的未看作品已全部看完' : '这位博主暂时还没有导入视频'}</h3>
          <p>${S.onlyUnread ? '取消勾选「仅看未看」即可查看他全部已抓作品。' : '点击右上角「刷新他」立即抓取主页头像与最新作品；若是重复添加的旧链接，可直接点「移除」。'}</p>
          ${!S.onlyUnread ? `<button type="button" class="btn sm" data-cf-refresh-one="${esc(activeCreator.id)}">立即刷新他</button>` : ''}
        </div>`;

    return `<div class="cf-workspace">${rosterHtml}<div class="cf-stage">${heroHtml}${toolbarHtml}${gridHtml}</div></div>`;
  }

  function openRecSetupModal() {
    const { esc, fmtNum } = window.App;
    const rf = window.App.S.all?.recommendation_feed || {};
    const setup = rf.setup || {};
    const profile = setup.profile || {};
    const persona = getPersona();
    const libVideos = Array.isArray(window.App.S.all?.library) ? window.App.S.all.library : [];
    const selectedSources = new Set((setup.source_ids || []).map(String));
    const defaultSelectAll = selectedSources.size === 0;
    const kwList = Array.isArray(profile.keywords) ? profile.keywords.join(', ') : (persona['雷达关键词'] || '');

    window.App.openModal(`
      <h2>调整智能推荐方向与参考作品范围</h2>
      <form id="recSetupForm" class="form">
        <label class="stack">赛道领域 / 定位焦点 *
          <input class="inp" name="field" required value="${esc(profile.field || persona['一句话定位'] || '')}">
        </label>
        <label class="stack">目标观众特征 *
          <input class="inp" name="audience" required value="${esc(profile.audience || persona['目标受众'] || '')}">
        </label>
        <label class="stack">优先筛选关键词（逗号分隔）*
          <input class="inp" name="keywords" required value="${esc(kwList)}">
        </label>
        <div class="stack">
          <div class="row" style="justify-content:space-between">
            <span>确认参考视频范围（共 ${libVideos.length} 条）</span>
            <span class="row" style="gap:6px">
              <button type="button" class="text-btn" id="recPickAllBtn">全选</button>
              <button type="button" class="text-btn" id="recPickNoneBtn">清空</button>
            </span>
          </div>
          <div class="modal-scroll" style="max-height:200px">
            ${libVideos.length ? libVideos.slice(0, 50).map((v) => `<label class="done-item" style="justify-content:flex-start;cursor:pointer">
              <input type="checkbox" name="src_ids" value="${esc(v.id)}" ${defaultSelectAll || selectedSources.has(String(v.id)) ? 'checked' : ''}>
              <div style="min-width:0;flex:1">
                <div>${esc(window.App.shortText(v.title || v.desc || v.id, 44))}</div>
                <div class="muted">${esc(v.author || '')} · 赞 ${fmtNum(v.like)}</div>
              </div>
            </label>`).join('') : '<div class="muted">暂无对标作品</div>'}
          </div>
        </div>
        <div class="actions">
          <button type="button" class="btn secondary" id="cancelRecSetupBtn">取消</button>
          <button type="submit" class="btn">保存方向并重算</button>
        </div>
      </form>
    `, true);

    document.getElementById('cancelRecSetupBtn')?.addEventListener('click', window.App.closeModal);
    document.getElementById('recPickAllBtn')?.addEventListener('click', () => {
      document.querySelectorAll('#recSetupForm input[name="src_ids"]').forEach((c) => { c.checked = true; });
    });
    document.getElementById('recPickNoneBtn')?.addEventListener('click', () => {
      document.querySelectorAll('#recSetupForm input[name="src_ids"]').forEach((c) => { c.checked = false; });
    });
    document.getElementById('recSetupForm')?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.currentTarget);
      const sourceIds = fd.getAll('src_ids').map(String);
      const keywords = String(fd.get('keywords') || '').split(/[,，、\n]+/).map((s) => s.trim()).filter(Boolean);
      try {
        await window.App.api('/api/studio/recommendations/setup', 'POST', {
          field: String(fd.get('field') || '').trim(),
          audience: String(fd.get('audience') || '').trim(),
          keywords,
          source_ids: sourceIds,
        });
        window.App.closeModal();
        await window.App.loadAll();
        window.App.toast('推荐方向与来源范围已保存');
      } catch (err) {
        window.App.toast(err.message, 'err');
      }
    });
  }

  function renderRecommendationFeed() {
    const { S, esc, fmtNum } = window.App;
    const rf = (S.all && S.all.recommendation_feed) || {};
    const items = Array.isArray(rf.items) ? rf.items : [];

    const barHtml = `
      <div class="banner" style="margin-bottom:12px">
        <div style="min-width:0;flex:1">
          <div><b>${rf.regenerated ? '已按当前人设重生成开场与拍法' : '基于对标样本的翻拍切口推荐'}</b></div>
          <div class="muted">${esc(rf.message || '结合本地对标视频、评论痛点与你的 15 项人设生成。')}</div>
        </div>
        <div class="row" style="flex-wrap:wrap">
          <button type="button" class="btn sm secondary" id="recSetupBtn">调整方向</button>
          <button type="button" class="btn sm secondary" id="recRefreshBtn">刷新筛选</button>
          <button type="button" class="btn sm" id="recRegenBtn">按当前人设重生成</button>
        </div>
      </div>
    `;

    const gridHtml = items.length
      ? `<div class="topic-grid">
          ${items.map((t) => `<div class="topic-card">
            <div class="row" style="justify-content:space-between;flex-wrap:wrap">
              <div class="row" style="gap:5px;flex-wrap:wrap">
                <span class="badge ${t.fav ? 'ok' : 'info'}">${esc(t.source || '推荐选题')}</span>
                ${t.author ? `<span class="badge">${esc(t.author)}</span>` : ''}
              </div>
              ${t.like != null ? `<span class="muted">原片赞 ${fmtNum(t.like)}</span>` : ''}
            </div>
            <div class="topic-card-title">${esc(t.title || '未命名选题')}</div>
            ${t.opening ? `<div class="quote-box"><b>建议开场：</b>${esc(t.opening)}</div>` : ''}
            ${t.angle || t.why ? `<div class="topic-card-sub">${esc(t.angle || t.why)}</div>` : ''}
            <div class="row" style="margin-top:auto;padding-top:4px;flex-wrap:wrap">
              <a class="btn sm secondary" href="#topics/detail?id=${encodeURIComponent(t.id)}">查看详情</a>
              <button type="button" class="btn sm ${t.fav ? 'saved' : ''}" data-rec-fav="${esc(t.id)}" data-fav="${t.fav ? '0' : '1'}">${t.fav ? '已在我的选题' : '+ 收进选题'}</button>
              <button type="button" class="btn sm secondary" data-rec-done="${esc(t.id)}">做过了</button>
            </div>
          </div>`).join('')}
        </div>`
      : `<div class="empty-box">
          <h3>暂无匹配的翻拍推荐</h3>
          <p>请点击右上「调整方向」确认关键词与参考作品。</p>
          <button type="button" class="btn sm" id="emptyRecSetupBtn">配置推荐方向</button>
        </div>`;

    return barHtml + gridHtml;
  }

  function renderPeers(host) {
    if (!host) return;
    const { S, esc, api, loadAll, toast, pollGrab } = window.App;
    const persona = getPersona();

    host.innerHTML = `
      <div class="th-shell">
        <header class="th-head">
          <div class="th-title-group">
            <h1 class="th-title">对标账号更新</h1>
            <span class="badge info">紧盯同行新片 + 自动算爆发倍数</span>
            <span class="th-sub">当前 IP：${esc(persona['IP名称'] || '默认 IP')}</span>
          </div>
          <div class="th-head-actions">
            <button type="button" class="th-btn secondary" id="peersManageBtn">+ 添加 / 管理博主</button>
            <button type="button" class="th-btn" id="peersGrabBtn">立即检查更新</button>
          </div>
        </header>
        <div class="th-bar">
          <div class="th-mode-tabs">
            <button type="button" class="th-mode-tab ${S.feedTab === 'creator' ? 'on' : ''}" data-feed-tab="creator">博主最新视频流</button>
            <button type="button" class="th-mode-tab ${S.feedTab === 'rec' ? 'on' : ''}" data-feed-tab="rec">智能翻拍切口</button>
          </div>
          <span class="muted">${S.feedTab === 'creator' ? '自动用同作者近期中位数算「爆发倍数」，帮你一眼认出值得跟拍的爆款' : '按你设定的 15 项人设筛选最适合翻拍的点子'}</span>
        </div>
        <div class="content-scroll">
          ${S.feedTab === 'creator' ? renderCreatorFeed() : renderRecommendationFeed()}
        </div>
      </div>
    `;

    // Safe CSP-clean image fallback binding
    host.querySelectorAll('img[data-avatar-fallback], img[data-cover-fallback]').forEach((img) => {
      img.addEventListener('error', () => {
        img.hidden = true;
        if (img.nextElementSibling) img.nextElementSibling.hidden = false;
      });
    });

    host.querySelector('#peersManageBtn')?.addEventListener('click', () => openManageCreatorsModal(null));
    host.querySelector('#cfRosterAddBtn')?.addEventListener('click', () => openManageCreatorsModal(null));
    host.querySelector('#cfEmptyManageBtn')?.addEventListener('click', () => openManageCreatorsModal(null));
    host.querySelectorAll('[data-cf-refresh-one]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        try {
          await api('/api/studio/accounts/refresh', 'POST', { id: btn.dataset.cfRefreshOne });
          pollGrab('刷新对标博主');
        } catch (err) {
          toast(err.message, 'err');
        }
      });
    });
    host.querySelectorAll('[data-cf-toggle-one]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        try {
          await api(`/api/studio/accounts/${encodeURIComponent(btn.dataset.cfToggleOne)}`, 'PATCH', {
            enabled: btn.dataset.next === '1',
          });
          await loadAll(true);
          renderPeers(host);
          toast(btn.dataset.next === '1' ? '已恢复追踪' : '已暂停追踪');
        } catch (err) {
          toast(err.message, 'err');
        }
      });
    });
    host.querySelectorAll('[data-cf-del-one]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        try {
          await api(`/api/studio/accounts/${encodeURIComponent(btn.dataset.cfDelOne)}`, 'DELETE');
          if (String(S.selectedCreatorId) === String(btn.dataset.cfDelOne)) S.selectedCreatorId = '';
          await loadAll(true);
          renderPeers(host);
          toast('已移除对标博主');
        } catch (err) {
          toast(err.message, 'err');
        }
      });
    });
    host.querySelector('#peersGrabBtn')?.addEventListener('click', async () => {
      try {
        await api('/api/studio/grab', 'POST', {});
        pollGrab('检查对标博主更新');
      } catch (err) {
        toast(err.message, 'err');
      }
    });
    host.querySelectorAll('[data-feed-tab]').forEach((btn) => {
      btn.addEventListener('click', () => {
        S.feedTab = btn.dataset.feedTab;
        renderPeers(host);
      });
    });
    host.querySelectorAll('[data-peers-sort]').forEach((btn) => {
      btn.addEventListener('click', () => {
        S.peersSort = btn.dataset.peersSort;
        renderPeers(host);
      });
    });
    host.querySelector('#cfOnlyUnreadChk')?.addEventListener('change', (ev) => {
      S.onlyUnread = Boolean(ev.target.checked);
      renderPeers(host);
    });
    host.querySelector('#cfMarkAllViewedBtn')?.addEventListener('click', async () => {
      try {
        await api('/api/studio/creator-feed/view-all', 'POST', { creator_id: S.selectedCreatorId || '' });
        await loadAll();
        toast('已标为已看');
      } catch (err) {
        toast(err.message, 'err');
      }
    });
    host.querySelectorAll('[data-cf-creator]').forEach((btn) => {
      btn.addEventListener('click', () => {
        S.selectedCreatorId = btn.dataset.cfCreator || '';
        renderPeers(host);
      });
    });
    host.querySelectorAll('[data-cf-view]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        try {
          await api('/api/studio/creator-feed/view', 'POST', {
            video_id: btn.dataset.cfView,
            viewed: btn.dataset.next === '1',
          });
          await loadAll();
        } catch (err) {
          toast(err.message, 'err');
        }
      });
    });
    host.querySelectorAll('[data-cf-sel]').forEach((chk) => {
      chk.addEventListener('change', () => {
        const vid = String(chk.dataset.cfSel || '');
        const arr = new Set((S.peerCheckedIds || []).map(String));
        if (chk.checked) arr.add(vid);
        else arr.delete(vid);
        S.peerCheckedIds = Array.from(arr);
        renderPeers(host);
      });
    });
    host.querySelector('#cfClearCheckBtn')?.addEventListener('click', () => {
      S.peerCheckedIds = [];
      renderPeers(host);
    });
    host.querySelector('#cfBatchPickBtn')?.addEventListener('click', async () => {
      const ids = (S.peerCheckedIds || []).slice();
      if (!ids.length) return;
      try {
        const res = await api('/api/studio/breakdown/pick', 'POST', { video_ids: ids, auto_start: true });
        S.peerCheckedIds = [];
        await loadAll(true);
        if (res.running) pollGrab('拆解选中的视频');
        location.hash = `#inspire/vid=${encodeURIComponent(ids[0])}`;
      } catch (err) {
        toast(err.message, 'err');
      }
    });
    host.querySelector('#cfBatchBenchBtn')?.addEventListener('click', () => {
      const ids = (S.peerCheckedIds || []).slice(0, 5);
      if (!ids.length) return;
      S.peerCheckedIds = [];
      if (window.SurveyModule?.setBenchSelection) window.SurveyModule.setBenchSelection(ids);
      location.hash = '#inspire/bench';
    });
    host.querySelectorAll('[data-cf-break]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const vid = btn.dataset.cfBreak;
        const already = new Set((S.all?.video_breakdown?.picked_ids || []).map(String)).has(String(vid));
        try {
          const res = await api('/api/studio/breakdown/pick', 'POST', { video_ids: [vid], auto_start: !already });
          await loadAll(true);
          if (res.running) pollGrab('拆解选中的视频');
        } catch (err) {
          toast(err.message, 'err');
          return;
        }
        location.hash = `#inspire/vid=${encodeURIComponent(vid)}`;
      });
    });
    host.querySelectorAll('[data-cf-comments]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const vid = btn.dataset.cfComments;
        const item = (S.all?.creator_feed?.items || []).find((x) => String(x.id) === String(vid)) || {};
        window.CommentsDrawer?.open({
          videoId: vid,
          title: item.title || '',
          author: item.creator_name || '',
          likes: item.likes,
          commentsCount: item.comments,
          url: item.url || '',
          coverUrl: item.cover_url || '',
        });
      });
    });
    host.querySelectorAll('[data-cf-topic]').forEach((btn) => {
      btn.addEventListener('click', () => {
        window.App.openCreateTopicModal({
          name: btn.dataset.title || '',
          viral_prob: btn.dataset.prob ? Number(btn.dataset.prob) : undefined,
          viral_formula: btn.dataset.formula || '',
          ref_video_id: btn.dataset.cfTopic || '',
        });
      });
    });
    bindRecEvents(host);
  }

  function bindRecEvents(host) {
    const { api, loadAll, toast, pollGrab } = window.App;
    host.querySelector('#recSetupBtn')?.addEventListener('click', openRecSetupModal);
    host.querySelector('#emptyRecSetupBtn')?.addEventListener('click', openRecSetupModal);
    host.querySelector('#recRefreshBtn')?.addEventListener('click', async () => {
      try {
        await api('/api/studio/recommendations/refresh', 'POST', {});
        await loadAll();
        toast('推荐已刷新');
      } catch (err) {
        toast(err.message, 'err');
      }
    });
    host.querySelector('#recRegenBtn')?.addEventListener('click', async () => {
      try {
        const res = await api('/api/studio/recommendations/regenerate', 'POST', {});
        if (res.running) pollGrab('按当前人设重生成拍法');
        else {
          await loadAll();
          toast('已按当前人设重生成');
        }
      } catch (err) {
        toast(err.message, 'err');
      }
    });
    host.querySelectorAll('[data-rec-fav]').forEach((btn) => {
      btn.addEventListener('click', () => window.App.favTopic(btn.dataset.recFav, btn.dataset.fav === '1'));
    });
    host.querySelectorAll('[data-rec-done]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        try {
          await api(`/api/studio/topics/${encodeURIComponent(btn.dataset.recDone)}/mark_done`, 'POST', {});
          await loadAll();
          toast('已标为做过并排除');
        } catch (err) {
          toast(err.message, 'err');
        }
      });
    });
  }

  /* ========================================================================
   *  模块 6：我的选题与个人面板（#topics）
   * ====================================================================== */
  function renderProfileAside() {
    const { S, esc, fmtNum, fmtSigned, makeInitialAvatar } = window.App;
    const all = S.all || {};
    const home = S.home || {};
    const persona = getPersona();
    const m = all.monitor || {};
    const ownCache = S.ownAccount && S.ownAccount._profileId === all.profile_id ? S.ownAccount : null;
    const own = ownCache?.account || m.account || {};
    const ownMetrics = ownCache?.metrics || m || {};
    const name = persona['IP名称'] || all.ip?.name || '默认 IP';
    const oneLiner = persona['一句话定位'] || '点击编辑 15 项人设';
    const isAuto = persona.is_auto_track !== false;

    const goal = Math.max(1, Number(home.weekly_goal || 3));
    const published = Math.max(0, Number(home.weekly_published || 0));
    const today = home.today || '';
    const todayTodos = (home.notes || []).filter((n) => n.day === today);
    const pendingTodos = (home.notes || []).filter((n) => !n.done);

    const trackCells = Array.from({ length: goal }, (_, i) => `<span class="${i < published ? 'f' : ''}"></span>`).join('');
    const fansVal = own.followers ?? ownMetrics.fans;
    const weekDelta = ownMetrics.week;

    return `
      <div class="aside-panel">
        <div class="profile-card">
          <div class="profile-top">
            <img src="${makeInitialAvatar(name)}" alt="${esc(name)}">
            <div style="min-width:0;flex:1">
              <div class="row" style="gap:6px">
                <span class="profile-name">${esc(name)}</span>
                <span class="badge ${isAuto ? 'info' : 'purple'}">${isAuto ? '汽车' : '通用'}</span>
              </div>
              <div class="profile-sub">${esc(window.App.shortText(oneLiner, 36))}</div>
            </div>
            <button type="button" class="btn sm secondary" id="asideIpEditBtn">人设</button>
          </div>
          <div class="stats-3">
            <div class="stat-tile"><b class="num">${fmtNum(fansVal)}</b><small>我的粉丝</small></div>
            <div class="stat-tile"><b class="num">${fmtNum(own.recent_7d_posts)}</b><small>7天发片</small></div>
            <div class="stat-tile"><b class="num">${fmtSigned(weekDelta)}</b><small>7天净增</small></div>
          </div>
          <div class="row" style="justify-content:space-between;font-size:12px">
            <span class="muted">库内：${m.creator_count || 0} 号 · ${m.video_count || 0} 片</span>
            <button type="button" class="text-btn" id="asideOwnAccBtn">同步数据</button>
          </div>
        </div>

        <div class="aside-scroll">
          <div class="card form" style="padding:12px;gap:8px">
            <div class="row" style="justify-content:space-between">
              <b>本周发片目标 (${published} / ${goal})</b>
              <button type="button" class="text-btn" id="asideGoalBtn">调整</button>
            </div>
            <div class="week-track" title="本周已发布 ${published} / ${goal} 条">${trackCells}</div>
          </div>

          <div class="card form" style="padding:12px;gap:8px">
            <div class="row" style="justify-content:space-between">
              <b>今日待办 (${todayTodos.length}) / 未完成 (${pendingTodos.length})</b>
              <div class="row" style="gap:6px">
                <a href="#topics/remind" class="text-btn">日历</a>
                <button type="button" class="text-btn" id="asideAddTodoBtn">+ 新建</button>
              </div>
            </div>
            ${(todayTodos.length ? todayTodos : pendingTodos.slice(0, 5)).length
              ? (todayTodos.length ? todayTodos : pendingTodos.slice(0, 5))
                  .map(
                    (n) => `<div class="todo-row ${n.done ? 'done' : ''}">
                      <button type="button" class="todo-toggle" data-todo-toggle="${esc(n.id)}">
                        <span class="cb ${n.done ? 'on' : ''}"></span>
                        <span class="todo-txt">${esc(n.text)}${n.publish_time ? ` <small class="muted">(${esc(n.publish_time)})</small>` : ''}</span>
                      </button>
                      <button type="button" class="text-btn" data-todo-edit="${esc(n.id)}">改</button>
                    </div>`
                  )
                  .join('')
              : '<div class="muted">今日暂无待办，点击「+ 新建」安排拍摄与发布。</div>'}
          </div>

          <div class="card" style="padding:10px 12px">
            <div class="muted" style="margin-bottom:4px">历史深度统计归档</div>
            <div class="row" style="gap:10px;flex-wrap:wrap">
              <a href="#eagle/report" class="text-btn">单号深度报告</a>
              <a href="#eagle/summary" class="text-btn">跨号规律看板</a>
              <a href="#eagle/compare" class="text-btn">账号总表</a>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  function renderLibrary() {
    const { S, STAGE_MAP, stageLabel, esc, fmtNum, renderProbBadge } = window.App;
    const pool = Array.isArray(S.all?.pool) ? S.all.pool : [];
    const q = String(S.libQuery || '').trim().toLowerCase();
    const filtered = pool.filter((t) => {
      const stage = t.stage || 'draft';
      if (S.libStage !== 'all' && stage !== S.libStage) return false;
      const docTitle = t.document?.title || t.title || '';
      const docAngle = t.document?.angle || t.angle || '';
      const note = t.note || t.document?.note || '';
      if (q && !`${docTitle} ${docAngle} ${t.opening || ''} ${note}`.toLowerCase().includes(q)) return false;
      return true;
    });

    const filterBar = `
      <div class="row" style="margin-bottom:12px;flex-wrap:wrap">
        <button type="button" class="chip ${S.libStage === 'all' ? 'on' : ''}" data-lib-stage="all">全部 (${pool.length})</button>
        ${Object.entries(STAGE_MAP).map(([stKey, stName]) => {
          const cnt = pool.filter((x) => (x.stage || 'draft') === stKey).length;
          return `<button type="button" class="chip ${S.libStage === stKey ? 'on' : ''}" data-lib-stage="${stKey}">${stName} (${cnt})</button>`;
        }).join('')}
        <span class="sp"></span>
        <input class="inp" id="libSearchInp" value="${esc(S.libQuery)}" placeholder="搜索标题 / 脚本文案 / 备注…" style="width:220px">
      </div>
    `;

    const grid = filtered.length
      ? `<div class="topic-grid">
          ${filtered
            .map((t) => {
              const stage = t.stage || 'draft';
              const badgeCls = stage === 'published' || stage === 'reviewed' ? 'ok' : (stage === 'ready' || stage === 'producing' ? 'warn' : 'info');
              const refLikes = t.videos?.[0]?.like;
              const noteVal = t.note || t.document?.note || t.result_notes || '';
              return `<div class="topic-card">
                <div class="row" style="justify-content:space-between;flex-wrap:wrap">
                  <div class="row" style="gap:5px">
                    <span class="badge ${badgeCls}">${esc(stageLabel(stage))}</span>
                    ${renderProbBadge(t.viral_prob, t.viral_formula || '', '概率')}
                  </div>
                  ${refLikes != null ? `<span class="muted">源赞 ${fmtNum(refLikes)}</span>` : `<span class="muted">${esc(t.date || '')}</span>`}
                </div>
                <div class="topic-card-title">${esc(t.title || '')}</div>
                ${t.opening ? `<div class="quote-box">前3秒开场：${esc(window.App.shortText(t.opening, 56))}</div>` : ''}
                ${t.angle || t.document?.angle ? `<div class="topic-card-sub">${esc(window.App.shortText(t.angle || t.document?.angle, 88))}</div>` : ''}
                <input class="topic-inline-note" data-topic-note="${esc(t.id)}" value="${esc(noteVal)}" placeholder="随手写句备注（失焦自动保存）…">
                ${t.published_url ? `<div class="muted"><a href="${esc(t.published_url)}" target="_blank" rel="noopener">成片链接 ↗</a></div>` : ''}
                <div class="row" style="margin-top:auto;padding-top:4px;flex-wrap:wrap">
                  <button type="button" class="btn sm" data-lib-edit="${esc(t.id)}">脚本与进度</button>
                  <a class="btn sm secondary" href="#topics/detail?id=${encodeURIComponent(t.id)}">依据</a>
                  <button type="button" class="btn sm secondary" data-lib-unfav="${esc(t.id)}">搁置</button>
                </div>
              </div>`;
            })
            .join('')}
        </div>`
      : `<div class="empty-box"><h3>我的选题还是空的</h3><p>去「行业热点」「低粉爆款」「评论挖题」或「灵感拆解」点一下「+ 收进我的选题」，或者点右上角直接新建。</p></div>`;

    return filterBar + grid;
  }

  function renderRemindCalendar() {
    const { S, esc } = window.App;
    const home = S.home || {};
    const todayStr = home.today || new Date().toISOString().slice(0, 10);
    const notes = Array.isArray(home.notes) ? home.notes : [];
    const chosenDay = S.selectedDay || todayStr;

    const baseDate = new Date(`${todayStr}T00:00:00`);
    const weekday = (baseDate.getDay() + 6) % 7;
    const startDate = new Date(baseDate);
    startDate.setDate(baseDate.getDate() - weekday);

    const days = [];
    for (let i = 0; i < 14; i += 1) {
      const d = new Date(startDate);
      d.setDate(startDate.getDate() + i);
      const y = d.getFullYear();
      const m = String(d.getMonth() + 1).padStart(2, '0');
      const dd = String(d.getDate()).padStart(2, '0');
      days.push({ iso: `${y}-${m}-${dd}`, label: `${m}/${dd}` });
    }

    const dayNotes = notes.filter((n) => n.day === chosenDay);

    return `
      <div class="row" style="margin-bottom:10px"><a href="#topics" class="btn sm secondary">← 返回我的选题</a></div>
      <div class="cal-box" style="margin-bottom:12px">
        <div class="row" style="justify-content:space-between">
          <div><b>双周拍摄与发布日历</b> <span class="muted">（今日：${esc(todayStr)}）</span></div>
          <button type="button" class="btn sm" id="calAddForDayBtn">+ 在 ${esc(chosenDay)} 新建待办</button>
        </div>
        <div class="cal-grid">
          ${['周一', '周二', '周三', '周四', '周五', '周六', '周日'].map((w) => `<div class="cal-wk">${w}</div>`).join('')}
          ${days
            .map((d) => {
              const items = notes.filter((n) => n.day === d.iso);
              return `<button type="button" class="cal-cell ${d.iso === todayStr ? 'td' : ''} ${d.iso === chosenDay ? 'chosen' : ''}" data-cal-day="${d.iso}">
                <div class="cal-day"><span>${esc(d.label)}</span>${items.length ? `<span class="badge">${items.length}</span>` : ''}</div>
                ${items.slice(0, 3).map((n) => `<div class="cal-note" style="background:${esc(n.color || '#F3A2B6')}">${n.done ? '✓ ' : ''}${esc(n.text)}</div>`).join('')}
              </button>`;
            })
            .join('')}
        </div>
      </div>

      <div class="card form">
        <div class="row" style="justify-content:space-between">
          <b>${esc(chosenDay)} 的安排 (${dayNotes.length})</b>
        </div>
        ${dayNotes.length
          ? dayNotes.map((n) => `<div class="todo-row ${n.done ? 'done' : ''}">
              <button type="button" class="todo-toggle" data-todo-toggle="${esc(n.id)}">
                <span class="cb ${n.done ? 'on' : ''}"></span>
                <span class="todo-txt">${esc(n.text)}${n.publish_time ? ` <small class="muted">(${esc(n.publish_time)})</small>` : ''}</span>
              </button>
              <button type="button" class="btn sm secondary" data-todo-edit="${esc(n.id)}">编辑</button>
              <button type="button" class="btn sm danger" data-todo-del="${esc(n.id)}">删除</button>
            </div>`).join('')
          : `<div class="empty-box"><p>${esc(chosenDay)} 暂无排期。</p><button type="button" class="btn sm" id="emptyDayAddBtn">+ 添加这天待办</button></div>`}
      </div>
    `;
  }

  function renderDetailView() {
    const { S, esc, fmtNum, stageLabel, renderProbBadge } = window.App;
    const t = window.App.findTopic(S.detailId);
    if (!t) {
      return `<div class="empty-box"><h3>未找到该选题详情</h3><a href="#topics" class="btn sm">返回我的选题</a></div>`;
    }
    const doc = (t.document && typeof t.document === 'object') ? t.document : {};
    const outline = Array.isArray(doc.outline) ? doc.outline : (Array.isArray(t.outline) ? t.outline : []);
    const quotes = Array.isArray(t.verified_quotes) ? t.verified_quotes : (Array.isArray(t.quotes) ? t.quotes : []);
    const refVideo = Array.isArray(t.videos) ? t.videos[0] : null;
    const likes = t.like ?? refVideo?.like;

    return `
      <div class="card form" style="gap:12px">
        <div class="row" style="justify-content:space-between;flex-wrap:wrap">
          <div class="row">
            <a href="#topics" class="btn sm secondary">← 返回我的选题</a>
            <span class="badge info">${esc(t.stage ? stageLabel(t.stage) : (t.source || '推荐选题'))}</span>
            ${renderProbBadge(t.viral_prob, t.viral_formula || '', '爆款概率')}
            ${t.author || refVideo?.author ? `<span class="badge">${esc(t.author || refVideo?.author)}</span>` : ''}
          </div>
          <div class="row">
            ${t.saved_id || t.fav
              ? `<button type="button" class="btn sm" data-lib-edit="${esc(t.saved_id || t.id)}">编辑进度与脚本</button>`
              : `<button type="button" class="btn sm" data-rec-fav="${esc(t.id)}" data-fav="1">+ 加入选题库</button>`}
          </div>
        </div>
        <h2 style="margin:0;font-size:19px">${esc(t.title || '')}</h2>
        ${t.viral_formula ? `<div class="muted">${esc(t.viral_formula)}</div>` : ''}
        ${likes != null ? `<div class="muted">参考原片点赞 ${fmtNum(likes)}${t.sample_count ? ` · 评论样本 ${t.sample_count} 条` : ''}</div>` : ''}
        ${t.opening || doc.opening ? `<div class="quote-box"><b>推荐开场：</b>${esc(t.opening || doc.opening)}</div>` : ''}
        ${t.angle || doc.angle || t.why ? `<div><b>拍摄角度与依据：</b><p style="margin:4px 0 0;line-height:1.65;white-space:pre-line">${esc(t.angle || doc.angle || t.why)}</p></div>` : ''}
        ${outline.length ? `<div><b>分段提纲：</b><ol style="margin:6px 0 0;padding-left:20px">${outline.map((s) => `<li>${esc(s)}</li>`).join('')}</ol></div>` : ''}
        ${quotes.length ? `<div><b>核心观众原话 (${quotes.length})：</b>
          <div class="vb-comment-list" style="margin-top:6px">${quotes.slice(0, 6).map((c) => `<div class="vb-comment"><div class="vb-comment-text">${esc(c.text || '')}</div>${c.likes != null ? `<div class="vb-comment-foot"><span>观众留言</span><span>赞 ${fmtNum(c.likes)}</span></div>` : ''}</div>`).join('')}</div>
        </div>` : ''}
      </div>
    `;
  }

  function render(mainHost, asideHost, sub = 'lib') {
    const { esc } = window.App;
    const persona = getPersona();

    let bodyHtml = '';
    if (sub === 'remind') {
      bodyHtml = renderRemindCalendar();
    } else if (sub === 'detail') {
      bodyHtml = renderDetailView();
    } else {
      bodyHtml = renderLibrary();
    }

    if (mainHost) {
      mainHost.innerHTML = `
        <header class="page-head">
          <div class="page-title-wrap">
            <h1 class="page-title">我的选题</h1>
            <span class="page-sub">当前 IP：${esc(persona['IP名称'] || '默认 IP')} · 一目了然今天拍什么</span>
          </div>
          <div class="page-actions">
            <button type="button" class="btn secondary sm" id="homeDoneBtn">已做排除清单</button>
            <button type="button" class="btn secondary sm" id="homeSettingsBtn">抓取设置</button>
            <button type="button" class="btn sm" id="homeNewTopicBtn">+ 新建选题</button>
          </div>
        </header>
        <div class="content-scroll">${bodyHtml}</div>
      `;
      bindMainEvents(mainHost);
    }

    if (asideHost) {
      asideHost.innerHTML = renderProfileAside();
      bindAsideEvents(asideHost);
    }
  }

  function bindMainEvents(host) {
    const { S, api, loadAll, toast } = window.App;

    host.querySelector('#homeDoneBtn')?.addEventListener('click', () => window.App.openDoneTopicsModal());
    host.querySelector('#homeSettingsBtn')?.addEventListener('click', () => window.App.openLiveSettingsModal());
    host.querySelector('#homeNewTopicBtn')?.addEventListener('click', () => window.App.openCreateTopicModal());

    host.querySelectorAll('[data-lib-stage]').forEach((btn) => {
      btn.addEventListener('click', () => {
        S.libStage = btn.dataset.libStage;
        window.App.renderCurrentRoute();
      });
    });
    host.querySelector('#libSearchInp')?.addEventListener('input', (ev) => {
      S.libQuery = ev.target.value;
      window.App.renderCurrentRoute();
    });
    host.querySelectorAll('[data-topic-note]').forEach((inp) => {
      inp.addEventListener('change', async () => {
        const tid = inp.dataset.topicNote;
        try {
          await api('/api/studio/topics/edit', 'POST', { id: tid, note: inp.value.trim() });
          const card = window.App.findTopic(tid);
          if (card) card.note = inp.value.trim();
          toast('备注已保存');
        } catch (err) {
          toast(err.message, 'err');
        }
      });
    });
    host.querySelectorAll('[data-lib-edit]').forEach((btn) => {
      btn.addEventListener('click', () => window.App.openEditTopicModal(btn.dataset.libEdit));
    });
    host.querySelectorAll('[data-lib-unfav]').forEach((btn) => {
      btn.addEventListener('click', () => window.App.favTopic(btn.dataset.libUnfav, false));
    });

    host.querySelectorAll('[data-cal-day]').forEach((btn) => {
      btn.addEventListener('click', () => {
        S.selectedDay = btn.dataset.calDay;
        window.App.renderCurrentRoute();
      });
    });
    host.querySelector('#calAddForDayBtn')?.addEventListener('click', () => window.App.openNoteModal(S.selectedDay));
    host.querySelector('#emptyDayAddBtn')?.addEventListener('click', () => window.App.openNoteModal(S.selectedDay));
    host.querySelectorAll('[data-todo-toggle]').forEach((btn) => {
      btn.addEventListener('click', () => window.App.toggleTodo(btn.dataset.todoToggle));
    });
    host.querySelectorAll('[data-todo-edit]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const note = (S.home?.notes || []).find((x) => String(x.id) === String(btn.dataset.todoEdit));
        if (note) window.App.openNoteModal(note);
      });
    });
    host.querySelectorAll('[data-todo-del]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        try {
          S.home = await api('/api/studio/home', 'POST', { action: 'delete', id: btn.dataset.todoDel });
          await window.App.renderCurrentRoute();
          toast('已删除待办');
        } catch (err) {
          toast(err.message, 'err');
        }
      });
    });
    bindRecEvents(host);
  }

  function bindAsideEvents(host) {
    const { S } = window.App;
    host.querySelector('#asideIpEditBtn')?.addEventListener('click', () => window.App.openIpModal('list'));
    host.querySelector('#asideOwnAccBtn')?.addEventListener('click', () => window.App.openOwnAccountModal());
    host.querySelector('#asideGoalBtn')?.addEventListener('click', () => window.App.openGoalModal());
    host.querySelector('#asideAddTodoBtn')?.addEventListener('click', () => window.App.openNoteModal(S.home?.today || ''));
    host.querySelectorAll('[data-todo-toggle]').forEach((btn) => {
      btn.addEventListener('click', () => window.App.toggleTodo(btn.dataset.todoToggle));
    });
    host.querySelectorAll('[data-todo-edit]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const note = (S.home?.notes || []).find((x) => String(x.id) === String(btn.dataset.todoEdit));
        if (note) window.App.openNoteModal(note);
      });
    });
  }

  window.HomeModule = { render, renderPeers };
})();
