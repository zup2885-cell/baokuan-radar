(function () {
  'use strict';

  const local = {
    radarKeywords: '',
    radarDays: 7,
    radarLimit: 24,
    radarUseAi: true,
    pulseUseAi: true,
    benchSelected: [],
    benchLinks: '',
    benchQuery: '',
    benchUseAi: true,
    activeReportId: { radar: '', pulse: '', bench: '' },
    reportCache: {},
    estimate: { radar: null, pulse: null, bench: null },
    loadingState: false,
    submitting: '',
  };

  function getApp() {
    return window.App;
  }

  async function ensureSurveyState(force = false) {
    const App = getApp();
    if (!force && App.S.survey) return App.S.survey;
    if (local.loadingState) return App.S.survey || null;
    local.loadingState = true;
    try {
      const data = await App.api('/api/studio/survey/state');
      App.S.survey = data;
      ['radar', 'pulse', 'bench'].forEach((k) => {
        const latest = data.latest && data.latest[k];
        if (latest && latest.id) {
          local.reportCache[latest.id] = latest;
          if (!local.activeReportId[k]) local.activeReportId[k] = latest.id;
        }
      });
      return data;
    } finally {
      local.loadingState = false;
    }
  }

  async function loadEstimate(kind, params) {
    const App = getApp();
    try {
      const res = await App.api('/api/studio/survey/estimate', 'POST', Object.assign({ kind }, params));
      local.estimate[kind] = res;
      return res;
    } catch (err) {
      local.estimate[kind] = { estimate_text: err.message };
      return local.estimate[kind];
    }
  }

  async function loadSpecificReport(kind, reportId) {
    const App = getApp();
    local.activeReportId[kind] = reportId;
    if (!reportId || local.reportCache[reportId]) return local.reportCache[reportId] || null;
    const res = await App.api(`/api/studio/survey/report?id=${encodeURIComponent(reportId)}`);
    if (res.report) local.reportCache[res.report.id] = res.report;
    return res.report || null;
  }

  function currentReport(kind) {
    const App = getApp();
    const sv = App.S.survey || {};
    const rid = local.activeReportId[kind];
    if (rid && local.reportCache[rid]) return local.reportCache[rid];
    return (sv.latest && sv.latest[kind]) || null;
  }

  function renderBlocks(report, candidateMap) {
    const App = getApp();
    const { esc, fmtNum } = App;
    if (!report) {
      return '<div class="empty-box"><h3>暂无报告</h3><p>上方填好参数点击开始后，会基于你的 15 项人设和真实样本生成结构化报告。</p></div>';
    }
    const blocks = Array.isArray(report.blocks) ? report.blocks : [];
    const videos = Array.isArray(report.videos) ? report.videos : [];
    const videoMap = Object.assign({}, candidateMap || {});
    videos.forEach((v) => { if (v && v.id) videoMap[v.id] = v; });

    const htmlParts = blocks.map((blk) => {
      const btype = blk.type;
      const head = blk.title
        ? `<div class="sv-sec-head"><h3>${esc(blk.title)}</h3>${blk.tag ? `<span class="badge ${blk.tag.includes('AI') ? 'purple' : blk.tag.includes('原话') ? 'ok' : 'info'}">${esc(blk.tag)}</span>` : ''}</div>`
        : '';

      if (btype === 'lead') {
        return `<section class="sv-sec sv-lead">${head}<p class="sv-lead-text">${esc(blk.text || '')}</p></section>`;
      }
      if (btype === 'notice') {
        return `<div class="banner warn">${esc(blk.text || '')}</div>`;
      }
      if (btype === 'stats') {
        const items = Array.isArray(blk.items) ? blk.items : [];
        return `<section class="sv-sec">${head}<div class="sv-kpis">
          ${items.map((it) => `<div class="sv-kpi"><small>${esc(it.label || '')}</small><b class="num">${esc(it.value || '—')}</b><span>${esc(it.sub || '')}</span></div>`).join('')}
        </div></section>`;
      }
      if (btype === 'clusters') {
        const rows = Array.isArray(blk.rows) ? blk.rows : [];
        return `<section class="sv-sec">${head}<div class="sv-cluster-list">
          ${rows.map((r) => `<div class="sv-cluster-row">
            <div class="sv-cluster-top">
              <div class="row" style="gap:6px">
                <b>${esc(r.name || '')}</b>
                ${r.is_red ? '<span class="badge warn">红海拥挤</span>' : ''}
              </div>
              <span class="muted num">${r.count || 0} 条 (${r.count_share || 0}%) · ${r.authors || 0} 位作者 · 占赞 ${r.like_share || 0}%</span>
            </div>
            <div class="sv-bar"><i class="${r.is_red ? 'red' : ''}" style="width:${Math.min(100, Math.max(4, Number(r.count_share || 0)))}%"></i></div>
            ${r.what ? `<p class="sv-desc">${esc(r.what)}</p>` : ''}
            ${Array.isArray(r.video_ids) && r.video_ids.length ? `<div class="sv-vid-links">
              ${r.video_ids.map((vid) => {
                const vo = videoMap[vid];
                const label = vo ? `${vo.title || vid} (${fmtNum(vo.likes)}赞)` : vid;
                return `<button type="button" class="btn sm secondary" data-sv-vid="${esc(vid)}">拆解：${esc(App.shortText(label, 28))}</button>`;
              }).join('')}
            </div>` : ''}
          </div>`).join('')}
        </div></section>`;
      }
      if (btype === 'congestion') {
        const redRows = Array.isArray(blk.red_rows) ? blk.red_rows : [];
        const fresh = Array.isArray(blk.fresh_items) ? blk.fresh_items : [];
        return `<section class="sv-sec">${head}
          <div class="sv-pair-grid">
            <div class="sv-box warn">
              <div class="sv-box-title">红海拥挤预警（前 3 簇占样本 ${blk.top3_pct || 0}%）</div>
              ${redRows.length ? redRows.map((r) => `<div class="sv-mini-item"><b>${esc(r.name)}</b><span>${r.authors} 位作者、${r.count} 条视频扎堆（占赞 ${r.like_share}%）</span></div>`).join('') : '<div class="muted">本轮样本分散度较好，暂无明显单点红海。</div>'}
            </div>
            <div class="sv-box ok">
              <div class="sv-box-title">新且独特的切口空位</div>
              ${fresh.length ? fresh.map((f) => `<div class="sv-mini-item">
                <div class="row" style="gap:6px"><b>${esc(f.topic)}</b>${f.is_new ? '<span class="badge ok">本期新冒出</span>' : ''}${f.above_median ? '<span class="badge info">高互动</span>' : ''}</div>
                <span>${esc(f.why)}</span>
              </div>`).join('') : '<div class="muted">本轮暂未识别出明显冷门新切口。</div>'}
            </div>
          </div>
        </section>`;
      }
      if (btype === 'audience') {
        const focus = Array.isArray(blk.focus) ? blk.focus : [];
        const aiQs = Array.isArray(blk.ai_questions) ? blk.ai_questions : [];
        const realQs = Array.isArray(blk.real_questions) ? blk.real_questions : [];
        return `<section class="sv-sec">${head}
          ${focus.length ? `<div class="sv-chips-line">${focus.map((x) => `<span class="badge info">${esc(x)}</span>`).join('')}</div>` : ''}
          ${aiQs.length ? `<div class="sv-q-list">${aiQs.map((q) => `<div class="sv-q-row"><span>${esc(q.text)}</span><span class="badge ${q.verified ? 'ok' : ''}">${q.verified ? '原话核实' : 'AI 归纳'}</span></div>`).join('')}</div>` : ''}
          ${realQs.length ? `<div class="sv-sub-label">评论区高赞真实提问（原话直出）</div>
            <div class="sv-q-list">${realQs.map((q) => `<div class="sv-q-row"><span>${esc(q.text)}</span><span class="badge num">${fmtNum(q.likes)} 赞</span></div>`).join('')}</div>` : ''}
        </section>`;
      }
      if (btype === 'suggestions') {
        const items = Array.isArray(blk.items) ? blk.items : [];
        return `<section class="sv-sec">${head}<div class="sv-sug-grid">
          ${items.map((s) => `<div class="sv-sug-card">
            <div class="row" style="justify-content:space-between;flex-wrap:wrap">
              ${App.renderProbBadge ? App.renderProbBadge(s.viral_prob, s.viral_formula || '', '爆款概率') : ''}
            </div>
            <div class="sv-sug-title">${esc(s.title || '')}</div>
            ${s.opening ? `<div class="sv-sug-row"><b>开场口播：</b><span>${esc(s.opening)}</span></div>` : ''}
            ${s.angle ? `<div class="sv-sug-row"><b>切入角度：</b><span>${esc(s.angle)}</span></div>` : ''}
            ${(s.why_now || s.why_you) ? `<div class="sv-sug-row muted">${esc([s.why_now, s.why_you].filter(Boolean).join(' · '))}</div>` : ''}
            <div class="sv-sug-actions">
              <button type="button" class="btn sm" data-sv-save-title="${esc(s.title || '')}" data-sv-save-open="${esc(s.opening || '')}" data-sv-save-angle="${esc(s.angle || '')}" data-sv-save-prob="${esc(s.viral_prob || '')}" data-sv-save-formula="${esc(s.viral_formula || '')}">+ 加入我的选题</button>
            </div>
          </div>`).join('')}
        </div></section>`;
      }
      if (btype === 'intent') {
        return `<section class="sv-sec">${head}
          ${App.renderIntentBar(blk.intent_breakdown)}
          ${Array.isArray(blk.real_questions) && blk.real_questions.length
            ? `<div class="sv-sub-label">过滤表情与刷屏后的真实提问（${blk.real_questions.length} 条）</div>
               <div class="sv-q-list">${blk.real_questions.map((q) => `<div class="sv-q-row"><span>${esc(q.text)}</span><span class="badge num">${fmtNum(q.likes)} 赞</span></div>`).join('')}</div>`
            : '<div class="muted">所选视频暂未采集到带问号的真实评论。</div>'}
        </section>`;
      }
      if (btype === 'bench_matrix') {
        const rows = Array.isArray(blk.rows) ? blk.rows : [];
        return `<section class="sv-sec">${head}<div class="sv-bench-grid">
          ${rows.map((r, i) => `<div class="sv-bench-col">
            <div class="sv-bench-col-head">
              <span class="badge info">#${i + 1}</span>
              <b title="${esc(r.title)}">${esc(App.shortText(r.title, 34))}</b>
            </div>
            <div class="muted" style="font-size:12px">${esc(r.author || '未知')} · ${fmtNum(r.likes)} 赞 · ${r.has_transcript ? '有逐字稿' : '仅标题/评论'}</div>
            <div class="sv-bench-block"><b>开头钩子</b><p>${esc(r.hook || '—')}</p></div>
            ${Array.isArray(r.structure) && r.structure.length ? `<div class="sv-bench-block"><b>结构脉络</b><ol>${r.structure.map((st) => `<li>${esc(st)}</li>`).join('')}</ol></div>` : ''}
            ${Array.isArray(r.claims) && r.claims.length ? `<div class="sv-bench-block"><b>核心论点</b><ul>${r.claims.map((cl) => `<li>${esc(cl)}</li>`).join('')}</ul></div>` : ''}
            ${Array.isArray(r.asks) && r.asks.length ? `<div class="sv-bench-block"><b>观众需求</b><ul>${r.asks.map((ak) => `<li>${esc(ak.text)} <em class="muted">(${ak.verified ? '原话' : '归纳'})</em></li>`).join('')}</ul></div>` : ''}
            <div><button type="button" class="btn sm secondary" data-sv-vid="${esc(r.video_id)}">进单片拆解 ↗</button></div>
          </div>`).join('')}
        </div></section>`;
      }
      if (btype === 'compare_pairs') {
        const common = Array.isArray(blk.common) ? blk.common : [];
        const diffs = Array.isArray(blk.differences) ? blk.differences : [];
        return `<section class="sv-sec">${head}<div class="sv-pair-grid">
          <div class="sv-box ok"><div class="sv-box-title">共同爆点</div><ul>${common.map((x) => `<li>${esc(x)}</li>`).join('') || '<li>暂无</li>'}</ul></div>
          <div class="sv-box info"><div class="sv-box-title">明显差异</div><ul>${diffs.map((x) => `<li>${esc(x)}</li>`).join('') || '<li>暂无</li>'}</ul></div>
        </div></section>`;
      }
      if (btype === 'hot_topics') {
        const items = Array.isArray(blk.items) ? blk.items : [];
        return `<section class="sv-sec">${head}<div class="sv-cluster-list">
          ${items.map((it) => `<div class="sv-mini-item"><b>${esc(it.topic || '')}</b><span>${esc(it.why || '')}</span></div>`).join('')}
        </div></section>`;
      }
      if (btype === 'words') {
        const items = Array.isArray(blk.items) ? blk.items : [];
        return `<section class="sv-sec">${head}<div class="sv-chips-line">${items.map((w) => `<span class="badge">${esc(w.word)} (${w.count})</span>`).join('')}</div></section>`;
      }
      if (btype === 'list') {
        const items = Array.isArray(blk.items) ? blk.items : [];
        return `<section class="sv-sec">${head}<ul class="sv-plain-list">${items.map((x) => `<li>${esc(x)}</li>`).join('')}</ul></section>`;
      }
      if (btype === 'authors') {
        const items = Array.isArray(blk.items) ? blk.items : [];
        return `<section class="sv-sec">${head}<div class="sv-author-grid">
          ${items.map((a) => `<div class="sv-author-card">
            <div class="row" style="justify-content:space-between"><b>${esc(a.author)}</b><span class="badge num">${a.count} 条</span></div>
            <div class="muted" style="font-size:12px">合计赞 ${fmtNum(a.total_likes)}</div>
            <div class="sv-author-best" title="${esc(a.best_title)}">${esc(App.shortText(a.best_title, 34))}</div>
          </div>`).join('')}
        </div></section>`;
      }
      return '';
    });

    if (videos.length) {
      htmlParts.push(`<section class="sv-sec">
        <div class="sv-sec-head"><h3>本轮引用样本（${videos.length} 条）</h3><span class="badge">可送入视频拆解</span></div>
        <div class="sv-sample-list">
          ${videos.map((v, i) => `<div class="sv-sample-row">
            <span class="num muted">#${i + 1}</span>
            <span class="sv-sample-title" title="${esc(v.title)}">${esc(v.title || '未命名视频')}</span>
            <span class="muted">${esc(v.author || '')}</span>
            <span class="num badge">${fmtNum(v.likes)} 赞</span>
            <button type="button" class="btn sm secondary" data-sv-vid="${esc(v.id)}">拆解</button>
          </div>`).join('')}
        </div>
      </section>`);
    }
    return htmlParts.join('');
  }

  function renderReportShell(kind, report, historyList, candidateMap) {
    const App = getApp();
    const { esc } = App;
    const list = Array.isArray(historyList) ? historyList : [];
    const toolbar = `<div class="sv-report-bar">
      <div class="row" style="gap:8px;flex-wrap:wrap">
        <label class="muted" style="font-size:12px">历史报告 (${list.length})：</label>
        <select class="sel" id="svReportSelect" style="max-width:340px">
          ${list.length ? list.map((r) => `<option value="${esc(r.id)}" ${report && r.id === report.id ? 'selected' : ''}>${esc(r.title)} · ${esc(String(r.created_at || '').slice(5, 16).replace('T', ' '))}</option>`).join('') : '<option value="">暂无报告</option>'}
        </select>
        ${report?.meta?.engine ? `<span class="badge info">${esc(report.meta.engine)}</span>` : ''}
        ${report?.meta?.source_desc ? `<span class="muted" style="font-size:12px">${esc(report.meta.source_desc)}</span>` : ''}
      </div>
      <div class="row" style="gap:6px">
        <button type="button" class="btn sm secondary" id="svCopyPlainBtn" ${!report ? 'disabled' : ''}>复制纯文本</button>
        <button type="button" class="btn sm secondary" id="svDownloadTxtBtn" ${!report ? 'disabled' : ''}>导出 .txt</button>
        <button type="button" class="btn sm danger" id="svDeleteReportBtn" ${!report ? 'disabled' : ''}>删除</button>
      </div>
    </div>`;

    return `${toolbar}<div class="sv-report-body">${renderBlocks(report, candidateMap)}</div>`;
  }

  async function refreshEstimateAndPaint(host, kind, params, targetId) {
    const res = await loadEstimate(kind, params);
    const el = host.querySelector(`#${targetId}`);
    if (el && res) el.textContent = res.estimate_text || '';
  }

  function bindReportActions(host, kind, onRefresh) {
    const App = getApp();
    const { api, toast } = App;

    host.querySelector('#svReportSelect')?.addEventListener('change', async (ev) => {
      const id = ev.target.value;
      if (!id) return;
      try {
        await loadSpecificReport(kind, id);
        onRefresh();
      } catch (err) {
        toast(err.message, 'err');
      }
    });

    const getPlainText = async () => {
      const rep = currentReport(kind);
      if (!rep) return '';
      const res = await api(`/api/studio/survey/report?id=${encodeURIComponent(rep.id)}`);
      return res.plain_text || '';
    };

    host.querySelector('#svCopyPlainBtn')?.addEventListener('click', async () => {
      try {
        const text = await getPlainText();
        if (!text) return;
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(text);
        } else {
          const ta = document.createElement('textarea');
          ta.value = text;
          document.body.appendChild(ta);
          ta.select();
          document.execCommand('copy');
          ta.remove();
        }
        toast('已复制无多余符号的纯文本报告');
      } catch (err) {
        toast(err.message, 'err');
      }
    });

    host.querySelector('#svDownloadTxtBtn')?.addEventListener('click', async () => {
      try {
        const rep = currentReport(kind);
        const text = await getPlainText();
        if (!rep || !text) return;
        const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = `${(rep.title || '选题报告').replace(/[\\/:*?"<>|]/g, '_')}.txt`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 2000);
      } catch (err) {
        toast(err.message, 'err');
      }
    });

    host.querySelector('#svDeleteReportBtn')?.addEventListener('click', async () => {
      const rep = currentReport(kind);
      if (!rep) return;
      try {
        const nextState = await api('/api/studio/survey/report/delete', 'POST', { id: rep.id });
        delete local.reportCache[rep.id];
        local.activeReportId[kind] = '';
        App.S.survey = nextState;
        const latest = nextState.latest && nextState.latest[kind];
        if (latest && latest.id) {
          local.reportCache[latest.id] = latest;
          local.activeReportId[kind] = latest.id;
        }
        toast('已删除调研报告');
        onRefresh();
      } catch (err) {
        toast(err.message, 'err');
      }
    });

    host.querySelectorAll('[data-sv-save-title]').forEach((btn) => {
      btn.addEventListener('click', () => {
        App.openCreateTopicModal({
          name: btn.dataset.svSaveTitle || '',
          opening: btn.dataset.svSaveOpen || '',
          angle: btn.dataset.svSaveAngle || '',
          viral_prob: btn.dataset.svSaveProb ? Number(btn.dataset.svSaveProb) : undefined,
          viral_formula: btn.dataset.svSaveFormula || '',
        });
      });
    });

    host.querySelectorAll('[data-sv-vid]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const vid = btn.dataset.svVid;
        if (!vid) return;
        try {
          await api('/api/studio/breakdown/import-track-hot', 'POST', { video_id: vid });
        } catch (_) {
          // If already in breakdown library, navigate directly.
        }
        location.hash = `#inspire/vid=${encodeURIComponent(vid)}`;
      });
    });
  }

  function renderHotSurvey(host, mode, onRerender, prefillKeywords = '') {
    const App = getApp();
    const { S, esc } = App;
    if (prefillKeywords) {
      local.radarKeywords = prefillKeywords;
    }
    if (!local.radarKeywords) {
      const persona = (S.all && S.all.persona) || {};
      const pk = persona['雷达关键词'] || '';
      local.radarKeywords = Array.isArray(pk) ? pk.slice(0, 3).join(' ') : String(pk).split(/[、，,\n]+/).slice(0, 3).join(' ');
    }

    if (!S.survey) {
      ensureSurveyState().then(() => onRerender()).catch((err) => App.toast(err.message, 'err'));
      return '<div class="card"><div class="muted">正在加载选题调研数据…</div></div>';
    }

    const sv = S.survey || {};
    const candidateMap = {};
    (sv.candidate_videos || []).forEach((v) => { candidateMap[v.id] = v; });

    if (mode === 'radar') {
      const rep = currentReport('radar');
      const hist = (sv.reports && sv.reports.radar) || [];
      const est = local.estimate.radar;
      return `<div class="sv-wrap">
        <div class="sv-panel">
          <form id="svRadarForm" class="sv-form-row">
            <label class="sv-grow">赛道关键词（最多 5 个，空格分隔）
              <input class="inp" id="svRadarKw" value="${esc(local.radarKeywords)}" placeholder="例如：AI 工具, 效率神器, 智能体" style="width:100%">
            </label>
            <label>时间范围
              <select class="sel" id="svRadarDays">
                <option value="7" ${local.radarDays === 7 ? 'selected' : ''}>近 7 天</option>
                <option value="1" ${local.radarDays === 1 ? 'selected' : ''}>近 1 天</option>
              </select>
            </label>
            <label>样本数
              <select class="sel" id="svRadarLimit">
                <option value="15" ${local.radarLimit === 15 ? 'selected' : ''}>15 条</option>
                <option value="24" ${local.radarLimit === 24 ? 'selected' : ''}>24 条</option>
                <option value="30" ${local.radarLimit === 30 ? 'selected' : ''}>30 条</option>
              </select>
            </label>
            <label class="sv-chk"><input type="checkbox" id="svRadarAiChk" ${local.radarUseAi ? 'checked' : ''}> AI 归类与出题</label>
            <button type="submit" class="btn" id="svRadarStartBtn" ${local.submitting === 'radar' ? 'disabled' : ''}>${local.submitting === 'radar' ? '分析中…' : '开始雷达分析'}</button>
          </form>
          <div class="sv-est-bar">
            <span id="svRadarEst">${esc(est?.estimate_text || '正在估算缓存与可用引擎…')}</span>
            <button type="button" class="btn sm secondary" id="svRadarEstBtn">刷新估算</button>
          </div>
        </div>
        ${renderReportShell('radar', rep, hist, candidateMap)}
      </div>`;
    }

    // pulse
    const rep = currentReport('pulse');
    const hist = (sv.reports && sv.reports.pulse) || [];
    const est = local.estimate.pulse;
    return `<div class="sv-wrap">
      <div class="sv-panel">
        <div class="sv-form-row" style="justify-content:space-between">
          <div>
            <b>大盘风向归纳</b>
            <div class="muted" style="font-size:12px">自动汇总「赛道热点」已聚合的事件与视频样本，识别今日注意力焦点和可借势切口</div>
          </div>
          <div class="row" style="gap:10px">
            <label class="sv-chk"><input type="checkbox" id="svPulseAiChk" ${local.pulseUseAi ? 'checked' : ''}> AI 归纳风向</label>
            <button type="button" class="btn" id="svPulseStartBtn" ${local.submitting === 'pulse' ? 'disabled' : ''}>${local.submitting === 'pulse' ? '归纳中…' : '一键归纳今日风向'}</button>
          </div>
        </div>
        <div class="sv-est-bar">
          <span id="svPulseEst">${esc(est?.estimate_text || '正在检查热点事件与视频样本…')}</span>
        </div>
      </div>
      ${renderReportShell('pulse', rep, hist, candidateMap)}
    </div>`;
  }

  function bindHotSurvey(host, mode, onRerender) {
    const App = getApp();
    const { api, toast } = App;
    if (!App.S.survey) return;

    if (mode === 'radar') {
      const readParams = () => ({
        keywords: host.querySelector('#svRadarKw')?.value || '',
        days: Number(host.querySelector('#svRadarDays')?.value || 7),
        limit: Number(host.querySelector('#svRadarLimit')?.value || 24),
        use_ai: Boolean(host.querySelector('#svRadarAiChk')?.checked),
      });
      if (!local.estimate.radar) {
        refreshEstimateAndPaint(host, 'radar', readParams(), 'svRadarEst');
      }
      host.querySelector('#svRadarKw')?.addEventListener('input', (ev) => { local.radarKeywords = ev.target.value; });
      host.querySelector('#svRadarDays')?.addEventListener('change', (ev) => {
        local.radarDays = Number(ev.target.value);
        refreshEstimateAndPaint(host, 'radar', readParams(), 'svRadarEst');
      });
      host.querySelector('#svRadarLimit')?.addEventListener('change', (ev) => { local.radarLimit = Number(ev.target.value); });
      host.querySelector('#svRadarAiChk')?.addEventListener('change', (ev) => { local.radarUseAi = ev.target.checked; });
      host.querySelector('#svRadarEstBtn')?.addEventListener('click', () => refreshEstimateAndPaint(host, 'radar', readParams(), 'svRadarEst'));
      host.querySelector('#svRadarForm')?.addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const p = readParams();
        local.radarKeywords = p.keywords;
        local.submitting = 'radar';
        onRerender();
        try {
          const res = await api('/api/studio/survey/radar/run', 'POST', p);
          local.activeReportId.radar = '';
          if (res.running) {
            App.pollGrab('赛道同质化雷达分析');
          }
        } catch (err) {
          toast(err.message, 'err');
        } finally {
          local.submitting = '';
        }
      });
      bindReportActions(host, 'radar', onRerender);
      return;
    }

    // pulse
    if (!local.estimate.pulse) {
      refreshEstimateAndPaint(host, 'pulse', {}, 'svPulseEst');
    }
    host.querySelector('#svPulseAiChk')?.addEventListener('change', (ev) => { local.pulseUseAi = ev.target.checked; });
    host.querySelector('#svPulseStartBtn')?.addEventListener('click', async () => {
      local.submitting = 'pulse';
      onRerender();
      try {
        const res = await api('/api/studio/survey/pulse/run', 'POST', { use_ai: local.pulseUseAi });
        local.activeReportId.pulse = '';
        if (res.running) {
          App.pollGrab('大盘风向归纳');
        }
      } catch (err) {
        toast(err.message, 'err');
      } finally {
        local.submitting = '';
      }
    });
    bindReportActions(host, 'pulse', onRerender);
  }

  function renderBench(host) {
    const App = getApp();
    const { S, esc, fmtNum } = App;
    if (!host) return;
    if (!S.survey) {
      ensureSurveyState().then(() => renderBench(host)).catch((err) => App.toast(err.message, 'err'));
      host.innerHTML = '<div class="card"><div class="muted">正在加载多片横向对比面板…</div></div>';
      return;
    }

    const sv = S.survey || {};
    const candidates = Array.isArray(sv.candidate_videos) ? sv.candidate_videos : [];
    const candidateMap = {};
    candidates.forEach((v) => { candidateMap[v.id] = v; });

    const q = local.benchQuery.trim().toLowerCase();
    const filtered = q
      ? candidates.filter((v) => `${v.title || ''} ${v.author || ''}`.toLowerCase().includes(q))
      : candidates;

    const rep = currentReport('bench');
    const hist = (sv.reports && sv.reports.bench) || [];
    const est = local.estimate.bench;

    host.innerHTML = `<div class="sv-bench-layout">
      <div class="sv-bench-picker">
        <div class="sv-panel" style="height:100%;display:flex;flex-direction:column;gap:10px">
          <div class="row" style="justify-content:space-between">
            <b>勾选 1–5 条视频对比</b>
            <span class="badge info">已选 ${local.benchSelected.length}/5</span>
          </div>
          <input class="inp" id="svBenchFilter" value="${esc(local.benchQuery)}" placeholder="搜索标题或作者…">
          <div class="sv-cand-list">
            ${filtered.length ? filtered.map((v) => {
              const checked = local.benchSelected.includes(v.id);
              return `<label class="sv-cand-item ${checked ? 'on' : ''}">
                <input type="checkbox" name="sv_bench_pick" value="${esc(v.id)}" ${checked ? 'checked' : ''}>
                <div class="sv-cand-body">
                  <div class="sv-cand-title">${esc(v.title || '未命名视频')}</div>
                  <div class="sv-cand-meta">
                    <span>${esc(v.author || '未知')}</span>
                    <span class="num">${fmtNum(v.likes)}赞</span>
                    ${v.has_transcript ? '<span class="badge ok">有稿</span>' : ''}
                    ${v.comment_sample_count ? `<span class="badge info">${v.comment_sample_count}评</span>` : ''}
                  </div>
                </div>
              </label>`;
            }).join('') : '<div class="muted" style="padding:12px">没有匹配的候选视频，可在下方直接粘贴抖音链接。</div>'}
          </div>
          <label class="stack">或补充抖音视频链接（一行一条）
            <textarea class="inp" id="svBenchLinks" rows="2" placeholder="https://v.douyin.com/...">${esc(local.benchLinks)}</textarea>
          </label>
          <label class="sv-chk"><input type="checkbox" id="svBenchAiChk" ${local.benchUseAi ? 'checked' : ''}> AI 横向拆解与找空档</label>
          <div class="muted" style="font-size:12px" id="svBenchEst">${esc(est?.estimate_text || '勾选视频后自动估算可用资料')}</div>
          <button type="button" class="btn" id="svBenchStartBtn" ${local.submitting === 'bench' ? 'disabled' : ''}>${local.submitting === 'bench' ? '分析中…' : '开始横向对比'}</button>
        </div>
      </div>
      <div class="sv-bench-main">
        ${renderReportShell('bench', rep, hist, candidateMap)}
      </div>
    </div>`;

    if (!local.estimate.bench) {
      refreshEstimateAndPaint(host, 'bench', { video_ids: local.benchSelected }, 'svBenchEst');
    }

    host.querySelector('#svBenchFilter')?.addEventListener('input', (ev) => {
      local.benchQuery = ev.target.value;
      renderBench(host);
    });
    host.querySelectorAll('input[name="sv_bench_pick"]').forEach((chk) => {
      chk.addEventListener('change', () => {
        const vid = chk.value;
        if (chk.checked) {
          if (local.benchSelected.length >= 5) {
            chk.checked = false;
            App.toast('最多勾选 5 条视频作横向对比', 'warn');
            return;
          }
          if (!local.benchSelected.includes(vid)) local.benchSelected.push(vid);
        } else {
          local.benchSelected = local.benchSelected.filter((x) => x !== vid);
        }
        local.estimate.bench = null;
        renderBench(host);
      });
    });
    host.querySelector('#svBenchLinks')?.addEventListener('input', (ev) => { local.benchLinks = ev.target.value; });
    host.querySelector('#svBenchAiChk')?.addEventListener('change', (ev) => { local.benchUseAi = ev.target.checked; });
    host.querySelector('#svBenchStartBtn')?.addEventListener('click', async () => {
      if (!local.benchSelected.length && !local.benchLinks.trim()) {
        App.toast('请先勾选至少 1 条视频或粘贴链接', 'warn');
        return;
      }
      local.submitting = 'bench';
      renderBench(host);
      try {
        const res = await App.api('/api/studio/survey/bench/run', 'POST', {
          video_ids: local.benchSelected,
          links_text: local.benchLinks,
          use_ai: local.benchUseAi,
        });
        local.activeReportId.bench = '';
        local.benchLinks = '';
        if (res.running) {
          App.pollGrab('多片横向对标分析');
        }
      } catch (err) {
        App.toast(err.message, 'err');
      } finally {
        local.submitting = '';
      }
    });
    bindReportActions(host, 'bench', () => renderBench(host));
  }

  function invalidate() {
    const App = getApp();
    App.S.survey = null;
    local.estimate = { radar: null, pulse: null, bench: null };
  }

  function setBenchSelection(ids) {
    local.benchSelected = Array.isArray(ids) ? ids.map(String).filter(Boolean).slice(0, 5) : [];
    local.estimate.bench = null;
  }

  window.SurveyModule = {
    ensureSurveyState,
    renderHotSurvey,
    bindHotSurvey,
    renderBench,
    setBenchSelection,
    invalidate,
  };
})();
