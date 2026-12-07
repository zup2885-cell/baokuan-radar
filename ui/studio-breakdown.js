(function () {
  'use strict';

  const SEG_COLORS = ['#3557d6', '#176944', '#d97706', '#5b3cc4', '#0891b2'];

  const state = {
    mode: 'single',
    filter: 'all_picked',
    pinnedIds: new Set(),
    search: '',
    selectedId: '',
    tsQuery: '',
    highlightText: '',
    commentTab: 'top',
    busyId: '',
    confirmRemoveId: '',
  };

  function getVbData() {
    return (window.App.S.all && window.App.S.all.video_breakdown) || {};
  }

  function statusBadge(v) {
    const key = v.status_key || 'needs_material';
    const map = {
      ready: { cls: 'ready', text: v.status_label || '已拆解' },
      stale: { cls: 'stale', text: v.status_label || '建议重算' },
      needs_analyze: { cls: 'needs_analyze', text: v.status_label || '待AI拆解' },
      needs_material: { cls: 'needs_material', text: v.status_label || '缺逐字稿' },
    };
    return map[key] || { cls: 'needs_material', text: v.status_label || key };
  }

  function matchFilter(v) {
    if (state.search) {
      const q = state.search.toLowerCase();
      const hay = `${v.title || ''} ${v.author || ''}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    const key = v.status_key || '';
    if (state.filter === 'ready') return key === 'ready' || key === 'stale';
    if (state.filter === 'pending') return key === 'needs_analyze' || key === 'needs_material';
    return true;
  }

  function formatTsTime(sec) {
    if (sec === null || sec === undefined || Number.isNaN(Number(sec))) return '00:00';
    const s = Math.max(0, Math.floor(Number(sec)));
    return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
  }

  function highlightEsc(text, needle) {
    const safe = window.App.esc(text);
    const n = String(needle || '').trim();
    if (!n) return safe;
    const escapedNeedle = n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    try {
      return safe.replace(new RegExp(escapedNeedle, 'gi'), (m) => `<mark>${m}</mark>`);
    } catch (_) {
      return safe;
    }
  }

  function renderTranscript(v) {
    const segments = Array.isArray(v.transcript_segments) ? v.transcript_segments : [];
    const plain = String(v.transcript_text || '');
    const needle = state.tsQuery || state.highlightText || '';

    if (!segments.length && !plain) {
      return `<div class="vb-empty">
        暂无逐字稿内容。你可以点击上方「补充字幕 / 数据」上传本地视频用 Whisper 提取，或直接粘贴口播字幕。
      </div>`;
    }
    const rows = segments.length
      ? segments.map((seg, i) => {
          const txt = String(seg.text || '');
          const hit = needle && txt.toLowerCase().includes(needle.toLowerCase());
          const tLabel = seg.time || (seg.start != null ? formatTsTime(seg.start) : `#${i + 1}`);
          return `<div class="vb-ts-line ${hit ? 'hit' : ''}" data-ts-idx="${i}">
            <span class="vb-ts-time">${window.App.esc(tLabel)}</span>
            <span>${highlightEsc(txt, needle)}</span>
          </div>`;
        })
      : plain
          .split(/\n+/)
          .filter(Boolean)
          .map((line, i) => {
            const hit = needle && line.toLowerCase().includes(needle.toLowerCase());
            return `<div class="vb-ts-line ${hit ? 'hit' : ''}" data-ts-idx="${i}">
              <span class="vb-ts-time">#${i + 1}</span>
              <span>${highlightEsc(line, needle)}</span>
            </div>`;
          });
    return `<div class="vb-ts-box" id="vbTsBox">${rows.join('')}</div>`;
  }

  async function openToolsModal() {
    const vt = (await window.App.api('/api/studio/video-tools')) || {};
    window.App.S.videoTools = vt;
    const tools = vt.tools || {};
    const jobs = Array.isArray(vt.jobs) ? vt.jobs : [];
    const { esc } = window.App;

    const sx = tools.sharextract || {};
    const wh = tools.whisper || {};
    const mc = tools.mediacrawler || {};

    window.App.openModal(`
      <h2>本地转写与评论抓取工具状态</h2>
      <div class="form" style="margin-bottom:12px">
        <div class="done-item">
          <div><b>Whisper 本地语音转写</b><div class="muted">${esc(wh.purpose || '音视频离线转文字')}${wh.version ? ` · v${esc(wh.version)}` : ''}</div></div>
          <span class="badge ${wh.installed ? 'ok' : 'warn'}">${wh.installed ? '就绪' : '未安装'}</span>
        </div>
        <div class="done-item">
          <div><b>ShareXtract 公开链接提取</b><div class="muted">${esc(sx.purpose || '公开链接与元数据')}${sx.version ? ` · v${esc(sx.version)}` : ''}</div></div>
          <span class="badge ${sx.installed ? 'ok' : 'warn'}">${sx.installed ? '就绪' : '未安装'}</span>
        </div>
        <div class="done-item">
          <div><b>MediaCrawler 评论采集</b><div class="muted">${esc(mc.purpose || '等待确认用途')}</div></div>
          <span class="badge ${mc.installed && mc.execution_enabled ? 'ok' : 'warn'}">${mc.installed ? (mc.execution_enabled ? '已授权' : '待授权') : '未安装'}</span>
        </div>
      </div>

      <div class="card form" style="margin-bottom:12px">
        <label class="vb-check">
          <input type="checkbox" id="vtAutoCheck" ${vt.auto_enabled ? 'checked' : ''}>
          新视频入库时自动排队补充逐字稿与样本评论
        </label>
        <div class="actions" style="margin-top:0">
          <button type="button" class="btn secondary sm" id="vtRetryBtn" ${!state.selectedId ? 'disabled' : ''}>重试当前选中作品补料</button>
        </div>
      </div>

      ${state.selectedId ? `<form id="vtCrawlerForm" class="card vb-form" style="margin-bottom:12px">
        <div style="font-weight:700">为当前作品导入 MediaCrawler JSON 导出</div>
        <textarea class="vb-textarea" name="records" rows="3" placeholder="粘贴包含同一 aweme_id 的作品与评论 JSON 数组 […]"></textarea>
        <div class="actions" style="margin-top:0"><button type="submit" class="btn sm secondary">校验并导入</button></div>
      </form>` : ''}

      ${jobs.length ? `<div class="vb-field"><label>最近队列任务 (${jobs.length})</label>
        <div class="modal-scroll">${jobs.slice(0, 12).map((j) => `<div class="done-item">
          <div><div>${esc(j.title || j.video_id)}</div><div class="muted">${esc(j.phase || j.status || '')}${j.error ? ` · ${esc(j.error)}` : ''}</div></div>
          <span class="badge">${esc(j.status || '')}</span>
        </div>`).join('')}</div>
      </div>` : ''}
      <div class="actions"><button type="button" class="btn" id="closeVtModalBtn">关闭</button></div>
    `, true);

    document.getElementById('closeVtModalBtn')?.addEventListener('click', window.App.closeModal);
    document.getElementById('vtAutoCheck')?.addEventListener('change', async (ev) => {
      try {
        await window.App.api('/api/studio/video-tools/auto', 'POST', { enabled: Boolean(ev.target.checked) });
        window.App.toast('自动补料开关已更新');
      } catch (err) {
        window.App.toast(err.message, 'err');
      }
    });
    document.getElementById('vtRetryBtn')?.addEventListener('click', async () => {
      if (!state.selectedId) return;
      try {
        const res = await window.App.api('/api/studio/video-tools/retry', 'POST', { video_id: state.selectedId });
        if (res.running) {
          window.App.closeModal();
          window.App.pollGrab('自动补料与拆解');
        } else {
          window.App.toast('已加入重试队列');
        }
      } catch (err) {
        window.App.toast(err.message, 'err');
      }
    });
    document.getElementById('vtCrawlerForm')?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const raw = String(new FormData(ev.currentTarget).get('records') || '').trim();
      if (!raw) return;
      try {
        const parsed = JSON.parse(raw);
        const res = await window.App.api('/api/studio/video-tools/import-crawler', 'POST', {
          video_id: state.selectedId,
          records: parsed,
        });
        window.App.closeModal();
        await window.App.loadAll();
        window.App.toast(`已导入 ${res.comments_imported || 0} 条真实评论样本`);
      } catch (err) {
        window.App.toast(err.message || 'JSON 格式错误', 'err');
      }
    });
  }

  function openImportModal(attachVideo = null) {
    const { esc } = window.App;
    const hotVideos = (window.App.S.all?.track_hot?.videos) || [];
    window.App.openModal(`
      <h2>${attachVideo ? `为「${esc(window.App.shortText(attachVideo.title, 28))}」补充素材` : '导入视频进行深度拆解'}</h2>
      ${!attachVideo ? `<form id="vbImportLinkForm" class="card vb-form" style="margin-bottom:12px">
        <div style="font-weight:700">方式 1：粘贴抖音分享链接或口令</div>
        <div class="vb-field"><label>链接或分享文案 *</label>
          <input class="vb-input" name="text" required placeholder="https://www.douyin.com/video/... 或 https://v.douyin.com/...">
        </div>
        <div class="vb-form-row">
          <div class="vb-field"><label>自定义标题（可选）</label><input class="vb-input" name="title" placeholder="自动识别或手动补充"></div>
          <div class="vb-field"><label>作者名称（可选）</label><input class="vb-input" name="author" placeholder="博主名"></div>
        </div>
        <div class="actions" style="margin-top:0"><button type="submit" class="vb-btn">导入链接并拆解</button></div>
      </form>` : ''}

      <form id="vbUploadMediaForm" class="card vb-form" style="margin-bottom:12px">
        <div style="font-weight:700">${attachVideo ? '上传本地视频 / 音频跑 Whisper 语音转写' : '方式 2：上传本地视频或音频（MP4 / MOV / MP3 / M4A）'}</div>
        <p class="vb-muted" style="margin:0">通过本地 ffmpeg 与 Whisper 离线提取口播逐字稿，再按当前 IP 人设生成结构分析与延伸选题。</p>
        <input type="file" id="vbMediaFile" accept=".mp4,.mov,.m4a,.mp3,.wav,.aac,.mkv,.webm" class="vb-input" required>
        <div class="vb-form-row">
          <div class="vb-field"><label>语言</label>
            <select class="vb-select" name="language"><option value="zh" selected>中文 (zh)</option><option value="en">英文 (en)</option></select>
          </div>
          ${!attachVideo ? `<div class="vb-field"><label>作品标题（默认文件名）</label><input class="vb-input" name="title" placeholder="可选"></div>` : '<div class="vb-field"><label>目标视频</label><input class="vb-input" disabled value="关联到当前视频"></div>'}
        </div>
        <label class="vb-check"><input type="checkbox" name="auto_analyze" checked> 转写完成后自动运行 AI 拆解与延伸选题</label>
        <div id="vbUploadStatus"></div>
        <div class="actions" style="margin-top:0"><button type="submit" class="vb-btn">上传并转写</button></div>
      </form>

      ${!attachVideo && hotVideos.length ? `<div class="card vb-form">
        <div style="font-weight:700">方式 3：从「赛道热点」已搜视频直接导入 (${hotVideos.length})</div>
        <div class="vb-modal-scroll" style="max-height:180px">
          ${hotVideos.slice(0, 10).map((hv) => `<div class="done-item">
            <div style="min-width:0"><div>${esc(hv.title || '')}</div><div class="muted">${esc(hv.author || '')} · 赞 ${window.App.fmtNum(hv.likes)}</div></div>
            <button type="button" class="btn sm secondary" data-pick-hot="${esc(hv.aweme_id || hv.id)}">导入</button>
          </div>`).join('')}
        </div>
      </div>` : ''}

      <div class="actions"><button type="button" class="btn secondary" id="closeVbImpBtn">关闭</button></div>
    `, true);

    document.getElementById('closeVbImpBtn')?.addEventListener('click', window.App.closeModal);

    document.getElementById('vbImportLinkForm')?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.currentTarget);
      try {
        const res = await window.App.api('/api/studio/breakdown/import-link', 'POST', {
          text: String(fd.get('text') || '').trim(),
          title: String(fd.get('title') || '').trim(),
          author: String(fd.get('author') || '').trim(),
        });
        window.App.closeModal();
        if (res.first_id || res.video_id) state.selectedId = res.first_id || res.video_id;
        if (res.auto_processing) {
          window.App.pollGrab('导入链接并自动拆解');
        } else {
          await window.App.loadAll();
          window.App.toast(res.message || '链接已导入拆解工作台');
        }
      } catch (err) {
        window.App.toast(err.message, 'err');
      }
    });

    document.getElementById('vbUploadMediaForm')?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const fileInput = document.getElementById('vbMediaFile');
      const file = fileInput?.files?.[0];
      if (!file) return;
      const fd = new FormData(ev.currentTarget);
      const statusBox = document.getElementById('vbUploadStatus');
      statusBox.innerHTML = '<div class="banner">正在上传文件并触发本机 Whisper 转写…</div>';
      const params = new URLSearchParams({
        filename: file.name,
        language: String(fd.get('language') || 'zh'),
        auto_analyze: fd.get('auto_analyze') ? '1' : '0',
      });
      if (attachVideo?.id) params.set('video_id', attachVideo.id);
      const customTitle = String(fd.get('title') || '').trim();
      if (customTitle) params.set('title', customTitle);
      try {
        const res = await fetch(`/api/studio/breakdown/upload-media?${params.toString()}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/octet-stream' },
          body: file,
        });
        const data = await res.json();
        if (!res.ok || data.ok === false) throw new Error(data.error || '上传转写失败');
        window.App.closeModal();
        if (data.video_id) state.selectedId = data.video_id;
        if (data.running) {
          window.App.pollGrab(data.name || '本地音视频转写');
        } else {
          await window.App.loadAll();
          window.App.toast(data.message || '本地媒体转写完成');
        }
      } catch (err) {
        statusBox.innerHTML = `<div class="banner err">${esc(err.message)}</div>`;
      }
    });

    document.querySelectorAll('[data-pick-hot]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        try {
          const res = await window.App.api('/api/studio/breakdown/import-track-hot', 'POST', {
            video_id: btn.dataset.pickHot,
          });
          window.App.closeModal();
          if (res.video_id) state.selectedId = res.video_id;
          await window.App.loadAll();
          window.App.toast('已导入并选中');
        } catch (err) {
          window.App.toast(err.message, 'err');
        }
      });
    });
  }

  function openTranscriptEditModal(v) {
    const { esc } = window.App;
    window.App.openModal(`
      <h2>补充字幕与视频标题/作者：${esc(window.App.shortText(v.title, 26))}</h2>
      <form id="vbEditMatForm" class="vb-form">
        <div class="vb-form-row">
          <div class="vb-field"><label>标题</label><input class="vb-input" name="title" value="${esc(v.title || '')}"></div>
          <div class="vb-field"><label>作者</label><input class="vb-input" name="author" value="${esc(v.author || '')}"></div>
        </div>
        <div class="vb-field"><label>口播逐字稿正文</label>
          <textarea class="vb-textarea" name="transcript" rows="7" placeholder="粘贴口播原文或逐字稿…">${esc(v.transcript_text || '')}</textarea>
        </div>
        <div class="actions">
          <button type="button" class="btn secondary" id="openUploadAttachBtn">改用本地视频转写</button>
          <span class="sp"></span>
          <button type="button" class="btn secondary" id="cancelVbMatBtn">取消</button>
          <button type="submit" class="btn">保存素材</button>
        </div>
      </form>
    `, true);

    document.getElementById('cancelVbMatBtn')?.addEventListener('click', window.App.closeModal);
    document.getElementById('openUploadAttachBtn')?.addEventListener('click', () => openImportModal(v));
    document.getElementById('vbEditMatForm')?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.currentTarget);
      const nextTitle = String(fd.get('title') || '').trim();
      const nextAuthor = String(fd.get('author') || '').trim();
      const tsText = String(fd.get('transcript') || '').trim();
      try {
        await window.App.api('/api/studio/breakdown/meta', 'POST', {
          video_id: v.id,
          title: nextTitle,
          author: nextAuthor,
        });
        if (tsText && tsText !== String(v.transcript_text || '').trim()) {
          await window.App.api('/api/studio/breakdown/transcript', 'POST', {
            video_id: v.id,
            transcript: tsText,
            title: nextTitle,
            author: nextAuthor,
          });
        }
        window.App.closeModal();
        await window.App.loadAll();
        window.App.toast('素材已保存');
      } catch (err) {
        window.App.toast(err.message, 'err');
      }
    });
  }

  function openAllCommentsModal(v) {
    const { esc, fmtNum } = window.App;
    const ci = v.comment_insights || {};
    const all = Array.isArray(ci.all_samples) && ci.all_samples.length ? ci.all_samples : (ci.top_comments || []);
    window.App.openModal(`
      <h2>样本评论全览 (${all.length} 条)</h2>
      <div class="vb-modal-scroll">
        ${all.length ? all.map((c) => `<div class="vb-comment">
          <div class="vb-comment-text">${esc(c.text || '')}</div>
          <div class="vb-comment-foot"><span>评论样本</span><span>赞 ${fmtNum(c.likes)}</span></div>
        </div>`).join('') : '<div class="vb-empty">暂无样本评论，可点击「挖评论痛点」补抓。</div>'}
      </div>
      <div class="actions"><button type="button" class="btn" id="closeAllCmtsBtn">关闭</button></div>
    `, true);
    document.getElementById('closeAllCmtsBtn')?.addEventListener('click', window.App.closeModal);
  }

  function renderCenter(v) {
    const { esc, fmtNum, fmtDur, fmtPct } = window.App;
    if (!v) {
      return `<div class="vb-card"><div class="vb-empty">请从左侧选择一条视频，或点击右上角「+ 导入视频」开始拆解。</div></div>`;
    }
    const sb = statusBadge(v);
    const report = v.report || {};
    const segments = Array.isArray(report.structure) ? report.structure : [];
    const takeaways = Array.isArray(report.takeaways) ? report.takeaways : [];
    const hookText = v.hook || (segments[0] && segments[0].quote) || '';
    const hookNote = v.hook_reason || report.summary || '';
    const isConfirmingDel = state.confirmRemoveId === String(v.id);
    const views = v.play ?? v.views;
    const likes = v.like ?? v.likes;
    const comments = v.cmt ?? v.comments;
    const favorites = v.fav ?? v.favorites;
    const duration = v.dur ?? v.duration;
    const finishText = v.finish_rate != null ? fmtPct(v.finish_rate <= 1 ? v.finish_rate * 100 : v.finish_rate) : '—';

    return `
      ${v.report_stale ? `<div class="vb-banner warn">
        <span>${esc(v.report_stale_reason || '当前 IP 人设或材料已更新，这份拆解结果建议按最新设定重算。')}</span>
        <button type="button" class="vb-btn sm" id="vbReanalyzeBannerBtn">立即重算拆解</button>
      </div>` : ''}
      ${v.last_error ? `<div class="vb-banner err"><span>最近一次处理提示：${esc(v.last_error)}</span></div>` : ''}
      <div class="vb-card">
        <div class="vb-card-head">
          <div class="vb-meta-row">
            <span class="vb-badge ${sb.cls}">${esc(sb.text)}</span>
            <span class="vb-badge ${v.source_kind === 'creator' ? 'creator' : 'standalone'}">${esc(v.source_label || '作品')}</span>
            ${v.author ? `<span>博主：<b>${esc(v.author)}</b></span>` : ''}
            ${v.category ? `<span class="vb-badge">${esc(v.category)}</span>` : ''}
          </div>
          ${v.url ? `<a class="text-btn" href="${esc(v.url)}" target="_blank" rel="noopener">原视频 ↗</a>` : ''}
        </div>
        <h2 class="vb-video-title">${esc(v.title || '未命名视频')}</h2>
        <div class="vb-metrics">
          <div class="vb-metric"><b class="num">${fmtNum(likes)}</b><small>点赞</small></div>
          <div class="vb-metric"><b class="num">${fmtNum(comments)}</b><small>评论</small></div>
          <div class="vb-metric"><b class="num">${fmtNum(favorites)}</b><small>收藏</small></div>
          <div class="vb-metric"><b class="num">${views != null ? fmtNum(views) : fmtDur(duration)}</b><small>${views != null ? `播放 / 完播 ${finishText}` : '视频时长'}</small></div>
        </div>
        ${v.source_note ? `<div class="vb-muted">${esc(v.source_note)}</div>` : ''}
        <div class="vb-actions">
          <button type="button" class="vb-btn sm" id="vbAnalyzeBtn" ${state.busyId === String(v.id) ? 'disabled' : ''}>${state.busyId === String(v.id) ? '拆解中…' : (v.has_report ? '按当前 IP 重算拆解' : 'AI 生成深度拆解')}</button>
          <button type="button" class="vb-btn sm secondary" id="vbEditMatBtn">补充字幕 / 标题</button>
          <button type="button" class="vb-btn sm secondary" id="vbFetchPubBtn">补抓公开数据</button>
          <button type="button" class="vb-btn sm secondary" id="vbCrawlCmtBtn">挖评论痛点</button>
          ${isConfirmingDel
            ? `<button type="button" class="vb-btn sm danger" id="vbConfirmRemoveBtn">确认移出拆解台？</button><button type="button" class="vb-btn sm secondary" id="vbCancelRemoveBtn">取消</button>`
            : `<button type="button" class="vb-btn sm danger" id="vbAskRemoveBtn">移出拆解台</button>`}
        </div>
      </div>

      <div class="vb-card">
        <div class="vb-card-head"><h3 class="vb-card-title">开头 3 秒钩子与全片结构</h3></div>
        ${hookText ? `<div class="vb-hook-box">
          <button type="button" class="vb-hook-quote" data-jump-quote="${esc(hookText)}" title="点击在下方逐字稿中高亮定位">“${esc(hookText)}”</button>
          ${hookNote ? `<div class="vb-muted">${esc(hookNote)}</div>` : ''}
        </div>` : '<div class="vb-limit">尚未提炼开头钩子，请先补充逐字稿后点击「AI 生成深度拆解」。</div>'}
        ${segments.length ? `
          <div class="vb-bar">${segments.map((_, idx) => `<span style="background:${SEG_COLORS[idx % SEG_COLORS.length]}"></span>`).join('')}</div>
          <div class="vb-seg-list">
            ${segments.map((seg, idx) => `<div class="vb-seg">
              <div class="vb-seg-top">
                <span class="vb-seg-label"><i class="vb-seg-dot" style="background:${SEG_COLORS[idx % SEG_COLORS.length]}"></i>${esc(seg.part || `第${idx + 1}段`)}</span>
              </div>
              <button type="button" class="vb-quote-btn" data-jump-quote="${esc(seg.quote || '')}">“${esc(seg.quote || '')}”</button>
            </div>`).join('')}
          </div>
        ` : ''}
      </div>

      <div class="vb-card">
        <div class="vb-card-head"><h3 class="vb-card-title">可复用拍法与脚本要点</h3></div>
        ${takeaways.length ? `<div class="vb-takeaway-list">
          ${takeaways.map((tk) => `<div class="vb-takeaway">
            <div class="vb-takeaway-head"><span class="vb-takeaway-point">${esc(tk.point || '要点')}</span></div>
            <p class="vb-takeaway-how">${esc(tk.how || '')}</p>
            ${tk.quote ? `<button type="button" class="vb-takeaway-quote" data-jump-quote="${esc(tk.quote)}">原声出处：${esc(tk.quote)}</button>` : ''}
          </div>`).join('')}
        </div>` : '<div class="vb-limit">AI 拆解完成后，这里会提炼可直接复用的人设化结构模板与节奏规律（全部对应下方逐字稿原句）。</div>'}
        ${report.limitations ? `<div class="vb-limit">样本限制提示：${esc(report.limitations)}</div>` : ''}
      </div>

      <details class="vb-fold">
        <summary>展开完整口播逐字稿与检索（${esc(v.transcript_source_label || '待补充')}）</summary>
        <div class="vb-card" style="margin-top:8px">
          <div class="vb-card-head">
            <h3 class="vb-card-title">完整口播逐字稿</h3>
            <div class="vb-ts-tools">
              <input class="vb-input" id="vbTsSearchInp" value="${esc(state.tsQuery)}" placeholder="检索原声关键词…">
              ${state.highlightText ? `<button type="button" class="vb-btn sm secondary" id="vbClearHiBtn">清除高亮</button>` : ''}
              <button type="button" class="vb-btn sm secondary" id="vbCopyTsBtn">复制全文</button>
            </div>
          </div>
          ${renderTranscript(v)}
        </div>
      </details>
    `;
  }

  function renderRight(v) {
    const { esc, fmtNum, renderProbBadge } = window.App;
    if (!v) {
      return '<div class="vb-card"><div class="vb-empty">右侧将直接回答「这东西对我有什么用」并给出带爆款概率的新选题。</div></div>';
    }
    const ci = v.comment_insights || {};
    const topComments = Array.isArray(ci.top_comments) ? ci.top_comments : [];
    const repeated = Array.isArray(ci.repeated_questions) ? ci.repeated_questions : [];
    const facets = Array.isArray(ci.facet_counts) ? ci.facet_counts : [];
    const ideas = Array.isArray(v.ideas) ? v.ideas : [];
    const activeComments = state.commentTab === 'repeated' ? repeated : topComments;

    return `
      <div class="vb-card">
        <div class="vb-card-head">
          <h3 class="vb-card-title">换成我怎么拍（对我有什么用）</h3>
          <span class="vb-badge">${ideas.length} 条</span>
        </div>
        <div class="vb-idea-list">
          ${ideas.length ? ideas.map((idea, idx) => `<div class="vb-idea ${idea.fav ? 'saved' : ''}">
            <div class="row" style="justify-content:space-between;flex-wrap:wrap">
              <div class="row" style="gap:5px">
                <span class="badge">${esc(idea.source_label || '延伸选题')}</span>
                ${renderProbBadge(idea.viral_prob, idea.viral_formula || '', '概率')}
              </div>
              ${idea.fav ? '<span class="badge ok">已存库</span>' : ''}
            </div>
            <div class="vb-idea-title">${esc(idea.title || `延伸选题 ${idx + 1}`)}</div>
            ${idea.opening ? `<div class="vb-idea-field"><b>前3秒开场：</b>${esc(idea.opening)}</div>` : ''}
            ${idea.angle ? `<div class="vb-idea-field"><b>怎么做出差异：</b>${esc(idea.angle)}</div>` : ''}
            ${Array.isArray(idea.outline) && idea.outline.length ? `<ol class="vb-idea-outline">${idea.outline.map((step) => `<li>${esc(step)}</li>`).join('')}</ol>` : ''}
            ${Array.isArray(idea.unverified_claims) && idea.unverified_claims.length ? `<div class="vb-idea-warn">未在原文核实数字：${esc(idea.unverified_claims.join('、'))}</div>` : ''}
            <div class="vb-idea-actions">
              <button type="button" class="vb-btn sm ${idea.fav ? 'saved' : ''}" data-save-idea="${idx}">${idea.fav ? '已在我的选题' : '+ 收进我的选题'}</button>
            </div>
          </div>`).join('') : '<div class="vb-limit">点左侧「AI 生成深度拆解」后，将结合你的 15 项人设和真实评论痛点吐出直接开拍的新选题与爆款概率。</div>'}
        </div>
      </div>

      <div class="vb-card">
        <div class="vb-card-head">
          <h3 class="vb-card-title">评论区痛点摘录 (${fmtNum(ci.sample_count ?? v.sample_count ?? 0)} 条)</h3>
          <div class="row" style="gap:8px">
            <button type="button" class="text-btn" id="vbOpenCmDrawerBtn">打开评论抽屉深挖 →</button>
            <button type="button" class="text-btn" id="vbAllCmtsBtn">全部样本</button>
          </div>
        </div>
        ${window.App.renderIntentBar(ci.intent_breakdown)}
        ${facets.length ? `<div class="row" style="flex-wrap:wrap;gap:5px">${facets.slice(0, 6).map((f) => `<span class="badge">${esc(f.label || f.facet)} ${f.count}</span>`).join('')}</div>` : ''}
        <div class="vb-subtabs">
          <button type="button" class="vb-chip ${state.commentTab === 'top' ? 'on' : ''}" data-vb-ctab="top">高赞评论 (${topComments.length})</button>
          <button type="button" class="vb-chip ${state.commentTab === 'repeated' ? 'on' : ''}" data-vb-ctab="repeated">高频追问 (${repeated.length})</button>
        </div>
        <div class="vb-comment-list">
          ${activeComments.length ? activeComments.slice(0, 5).map((c) => `<div class="vb-comment">
            <div class="vb-comment-text">${esc(c.question || c.text || '')}</div>
            ${Array.isArray(c.quotes) && c.quotes.length ? `<div class="muted" style="font-size:11.5px">原评：“${esc(c.quotes[0].text)}”</div>` : ''}
            <div class="vb-comment-foot"><span>${c.count ? `${c.count} 人同类提问` : '观众样本'}</span>${c.likes != null ? `<span>赞 ${fmtNum(c.likes)}</span>` : ''}</div>
          </div>`).join('') : '<div class="vb-muted">暂无对应维度样本，可点击「挖评论痛点」补抓。</div>'}
        </div>
      </div>
    `;
  }

  async function openPickFromLibraryModal() {
    const { esc, fmtNum, api, openModal, closeModal, loadAll, toast, pollGrab, S } = window.App;
    const vb = getVbData();
    const allItems = Array.isArray(vb.items) ? vb.items : [];
    const pickedSet = new Set((vb.picked_ids || []).map(String));
    const pool = [];
    const seen = new Set();

    allItems.forEach((it) => {
      const id = String(it.id || '');
      if (!id || pickedSet.has(id) || seen.has(id)) return;
      seen.add(id);
      pool.push({
        id,
        title: it.title || '未命名视频',
        author: it.author || '未知博主',
        likes: it.like ?? it.likes,
        coverUrl: it.cover ? `/api/workbench/video-cover?profile=${encodeURIComponent(S.all?.profile_id || 'legacy')}&id=${encodeURIComponent(id)}` : '',
        source: it.source_label || '对标博主',
      });
    });

    try {
      const lf = await api('/api/studio/lowfan/state');
      (lf.items || []).forEach((it) => {
        const id = String(it.aweme_id || it.id || '');
        if (!id || pickedSet.has(id) || seen.has(id)) return;
        seen.add(id);
        pool.push({
          id,
          title: it.title || '未命名视频',
          author: it.author || '未知作者',
          likes: it.likes,
          coverUrl: it.cover_url || '',
          source: it.is_low_fan_viral ? '低粉黑马' : '低粉样本',
        });
      });
    } catch (_) {}

    let query = '';
    const checked = new Set();

    const paint = () => {
      const q = query.trim().toLowerCase();
      const shown = q
        ? pool.filter((x) => `${x.title} ${x.author} ${x.source}`.toLowerCase().includes(q))
        : pool;
      openModal(`
        <h2>从对标 / 低粉库挑选要拆解的视频</h2>
        <p class="muted" style="margin:0 0 10px">勾哪几条，拆解台就只出现那几条并自动开始转写与拆解。</p>
        <input class="inp" id="vbPickModalSearch" value="${esc(query)}" placeholder="搜索标题、博主或来源…" style="width:100%;margin-bottom:10px">
        <div class="modal-scroll" style="max-height:360px">
          ${shown.length ? shown.map((x) => `<label class="vb-pick-item">
            <input type="checkbox" data-vb-pick-chk="${esc(x.id)}" ${checked.has(x.id) ? 'checked' : ''}>
            <div class="vb-item-thumb">
              ${x.coverUrl ? `<img src="${esc(x.coverUrl)}" alt="" data-vb-pick-fb="1">` : ''}
              <span ${x.coverUrl ? 'hidden' : ''}>${esc(String(x.author || '视').slice(0, 1))}</span>
            </div>
            <div style="min-width:0;flex:1">
              <div class="vb-item-title">${esc(x.title)}</div>
              <div class="muted">${esc(x.author)} · ${esc(x.source)}${x.likes != null ? ` · 赞 ${fmtNum(x.likes)}` : ''}</div>
            </div>
          </label>`).join('') : '<div class="empty-box"><p>暂无更多未选视频，可在「对标更新 / 低粉爆款」刷新抓取，或直接粘贴视频链接。</p></div>'}
        </div>
        <div class="actions">
          <button type="button" class="btn secondary" id="vbPickCancelBtn">取消</button>
          <span class="sp"></span>
          <button type="button" class="btn" id="vbPickConfirmBtn" ${checked.size === 0 ? 'disabled' : ''}>选入拆解台 (${checked.size})</button>
        </div>
      `, true);

      document.querySelectorAll('img[data-vb-pick-fb]').forEach((img) => {
        img.addEventListener('error', () => {
          img.hidden = true;
          if (img.nextElementSibling) img.nextElementSibling.hidden = false;
        });
      });
      const searchInp = document.getElementById('vbPickModalSearch');
      searchInp?.addEventListener('input', (ev) => {
        query = ev.target.value;
        paint();
        const nextInp = document.getElementById('vbPickModalSearch');
        if (nextInp) { nextInp.focus(); nextInp.setSelectionRange(query.length, query.length); }
      });
      document.querySelectorAll('[data-vb-pick-chk]').forEach((chk) => {
        chk.addEventListener('change', () => {
          const id = chk.dataset.vbPickChk;
          if (chk.checked) checked.add(id);
          else checked.delete(id);
          const btn = document.getElementById('vbPickConfirmBtn');
          if (btn) {
            btn.disabled = checked.size === 0;
            btn.textContent = `选入拆解台 (${checked.size})`;
          }
        });
      });
      document.getElementById('vbPickCancelBtn')?.addEventListener('click', closeModal);
      document.getElementById('vbPickConfirmBtn')?.addEventListener('click', async () => {
        const ids = Array.from(checked);
        if (!ids.length) return;
        try {
          const res = await api('/api/studio/breakdown/pick', 'POST', { video_ids: ids, auto_start: true });
          closeModal();
          state.selectedId = ids[0];
          await loadAll();
          if (res.running) pollGrab('拆解选中的视频');
          toast(`已选入 ${ids.length} 条视频开始拆解`);
        } catch (err) {
          toast(err.message, 'err');
        }
      });
    };
    paint();
  }

  function render(host, requestedVid = '', mode = '') {
    if (!host) return;
    if (mode === 'single' || mode === 'bench') {
      state.mode = mode;
    }
    const { esc } = window.App;
    const vb = getVbData();
    const allVideos = Array.isArray(vb.items) ? vb.items : (Array.isArray(vb.videos) ? vb.videos : []);
    const pickedVideos = allVideos.filter((v) => Boolean(v.picked));
    const persona = (window.App.S.all && window.App.S.all.persona) || {};

    if (requestedVid && pickedVideos.some((x) => String(x.id) === String(requestedVid))) {
      state.selectedId = String(requestedVid);
    }
    const filtered = pickedVideos.filter(matchFilter);
    if (!filtered.some((x) => String(x.id) === String(state.selectedId))) {
      state.selectedId = filtered[0] ? String(filtered[0].id) : '';
    }
    const selected = pickedVideos.find((x) => String(x.id) === String(state.selectedId)) || null;
    const pid = (window.App.S.all && window.App.S.all.profile_id) || 'legacy';

    const headHtml = `
      <header class="vb-head">
        <div class="vb-title-group">
          <h1 class="vb-title">灵感拆解 · 只拆你选中的视频</h1>
          <span class="vb-sub">当前已选 <b>${pickedVideos.length}</b> 条待/已拆视频（不会自动塞满全部对标号库存）· 结合「${esc(persona['IP名称'] || '默认 IP')}」转新选题</span>
        </div>
        <div class="vb-head-actions">
          <button type="button" class="vb-btn secondary" id="vbToolsBtn">转写工具状态</button>
          <button type="button" class="vb-btn secondary" id="vbPickFromLibBtn">+ 从对标 / 低粉库选视频</button>
          <button type="button" class="vb-btn" id="vbImportBtn">+ 粘贴链接 / 本地视频</button>
        </div>
      </header>
      <div class="th-bar" style="flex:none">
        <div class="th-mode-tabs">
          <button type="button" class="th-mode-tab ${state.mode === 'single' ? 'on' : ''}" data-vb-mode="single">单条视频精拆</button>
          <button type="button" class="th-mode-tab ${state.mode === 'bench' ? 'on' : ''}" data-vb-mode="bench">多条对比找空档</button>
        </div>
        <span class="muted">${state.mode === 'single' ? '你勾选哪条，这里就只拆解并生成哪条的新开场和拍法' : '把 2–5 条同行或跨界爆款放一起横向对比，找出它们都没讲透的空档'}</span>
      </div>
      ${window.App.S.grab?.running ? `<div class="vb-job-bar"><span>后台任务运行中：${esc(window.App.S.grab.name || '正在处理')}…</span><span class="badge info">自动刷新</span></div>` : ''}
    `;

    if (state.mode === 'bench') {
      host.innerHTML = `<div class="vb-shell">${headHtml}<div class="rs-bench-host" id="vbBenchHost"></div></div>`;
      bindShellSwitchEvents(host);
      const benchHost = host.querySelector('#vbBenchHost');
      if (benchHost && window.SurveyModule) {
        window.SurveyModule.renderBench(benchHost);
      }
      return;
    }

    host.innerHTML = `
      <div class="vb-shell">
        ${headHtml}
        <div class="vb-cols">
          <section class="vb-pane vb-left">
            <input class="vb-input" id="vbListSearch" value="${esc(state.search)}" placeholder="筛选已选标题或作者…">
            <div class="vb-filter-row">
              ${[
                ['all_picked', '全部已选'],
                ['ready', '已拆完'],
                ['pending', '待拆解'],
              ].map(([id, lb]) => `<button type="button" class="vb-chip ${state.filter === id ? 'on' : ''}" data-vb-filter="${id}">${lb}</button>`).join('')}
            </div>
            <div class="vb-list">
              ${filtered.length ? filtered.map((item) => {
                const sb = statusBadge(item);
                const on = selected && String(selected.id) === String(item.id);
                const thumbUrl = item.cover ? `/api/workbench/video-cover?profile=${encodeURIComponent(pid)}&id=${encodeURIComponent(item.id)}` : '';
                const initChar = esc(String(item.author || item.title || '拆').slice(0, 1));
                return `<button type="button" class="vb-item ${on ? 'on' : ''}" data-vb-id="${esc(item.id)}">
                  <div class="vb-item-row">
                    <div class="vb-item-thumb">
                      ${thumbUrl ? `<img src="${esc(thumbUrl)}" alt="" loading="lazy" data-vb-cover-fallback="1">` : ''}
                      <span ${thumbUrl ? 'hidden' : ''}>${initChar}</span>
                    </div>
                    <div style="min-width:0;flex:1">
                      <div class="vb-item-tags">
                        <span class="vb-badge ${sb.cls}">${esc(sb.text)}</span>
                        ${item.source_kind !== 'creator' ? '<span class="vb-badge standalone">导入</span>' : ''}
                      </div>
                      <div class="vb-item-title">${esc(item.title || '未命名视频')}</div>
                      <div class="vb-item-meta">${esc(item.author || '未知')} · 赞 ${window.App.fmtNum(item.like ?? item.likes)}</div>
                    </div>
                  </div>
                </button>`;
              }).join('') : `<div class="vb-empty" style="display:flex;flex-direction:column;gap:10px;align-items:flex-start">
                <div><b>还没有选入任何要拆解的视频</b></div>
                <div>请先在「对标更新 / 低粉爆款」里勾选你想拆的视频，或者直接点击下面按钮挑选或粘贴链接：</div>
                <div class="row" style="gap:6px;flex-wrap:wrap">
                  <button type="button" class="btn sm" id="vbEmptyPickBtn">+ 从库里选视频</button>
                  <button type="button" class="btn sm secondary" id="vbEmptyImportBtn">+ 粘贴链接</button>
                </div>
              </div>`}
            </div>
            <div class="vb-list-foot"><span>已选 ${filtered.length} / ${pickedVideos.length}（库共 ${allVideos.length} 条）</span><b>只拆选中的</b></div>
          </section>
          <section class="vb-pane vb-center">${renderCenter(selected)}</section>
          <section class="vb-pane vb-right">${renderRight(selected)}</section>
        </div>
      </div>
    `;

    bindShellSwitchEvents(host);
    bindEvents(host, selected);
  }

  function bindShellSwitchEvents(host) {
    host.querySelector('#vbToolsBtn')?.addEventListener('click', openToolsModal);
    host.querySelector('#vbPickFromLibBtn')?.addEventListener('click', openPickFromLibraryModal);
    host.querySelector('#vbEmptyPickBtn')?.addEventListener('click', openPickFromLibraryModal);
    host.querySelector('#vbEmptyImportBtn')?.addEventListener('click', () => openImportModal(null));
    host.querySelector('#vbImportBtn')?.addEventListener('click', () => openImportModal(null));
    host.querySelectorAll('[data-vb-mode]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.mode = btn.dataset.vbMode;
        window.App.S.inspireMode = state.mode;
        render(host);
      });
    });
  }

  function bindEvents(host, selected) {
    host.querySelectorAll('img[data-vb-cover-fallback]').forEach((img) => {
      img.addEventListener('error', () => {
        img.hidden = true;
        if (img.nextElementSibling) img.nextElementSibling.hidden = false;
      });
    });
    host.querySelector('#vbToolsBtn')?.addEventListener('click', openToolsModal);
    host.querySelector('#vbImportBtn')?.addEventListener('click', () => openImportModal(null));

    host.querySelector('#vbListSearch')?.addEventListener('input', (ev) => {
      state.search = ev.target.value;
      render(host);
    });
    host.querySelectorAll('[data-vb-filter]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.filter = btn.dataset.vbFilter;
        render(host);
      });
    });
    host.querySelectorAll('[data-vb-id]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.selectedId = btn.dataset.vbId;
        state.confirmRemoveId = '';
        state.highlightText = '';
        render(host);
      });
    });

    if (!selected) return;

    const triggerAnalyze = async () => {
      state.busyId = String(selected.id);
      render(host);
      try {
        const res = await window.App.api('/api/studio/breakdown/analyze', 'POST', { video_id: selected.id });
        if (res.running) {
          window.App.pollGrab('AI 视频拆解');
        } else {
          await window.App.loadAll();
          window.App.toast(res.message || '拆解完成');
        }
      } catch (err) {
        window.App.toast(err.message, 'err');
      } finally {
        state.busyId = '';
        render(host);
      }
    };

    host.querySelector('#vbAnalyzeBtn')?.addEventListener('click', triggerAnalyze);
    host.querySelector('#vbReanalyzeBannerBtn')?.addEventListener('click', triggerAnalyze);
    host.querySelector('#vbEditMatBtn')?.addEventListener('click', () => openTranscriptEditModal(selected));
    host.querySelector('#vbFetchPubBtn')?.addEventListener('click', async () => {
      try {
        const res = await window.App.api('/api/studio/breakdown/fetch-public', 'POST', { video_id: selected.id });
        if (res.running) {
          window.App.pollGrab('补抓公开数据');
        } else {
          await window.App.loadAll();
          window.App.toast(res.message || '已排队补齐公开数据');
        }
      } catch (err) {
        window.App.toast(err.message, 'err');
      }
    });
    host.querySelector('#vbCrawlCmtBtn')?.addEventListener('click', async () => {
      try {
        const res = await window.App.api('/api/studio/video-tools/crawl', 'POST', { video_id: selected.id });
        if (res.running) window.App.pollGrab('抓取评论样本');
        else {
          await window.App.loadAll();
          window.App.toast(res.message || '已启动评论补充');
        }
      } catch (err) {
        window.App.toast(err.message, 'err');
      }
    });

    host.querySelector('#vbAskRemoveBtn')?.addEventListener('click', () => {
      state.confirmRemoveId = String(selected.id);
      render(host);
    });
    host.querySelector('#vbCancelRemoveBtn')?.addEventListener('click', () => {
      state.confirmRemoveId = '';
      render(host);
    });
    host.querySelector('#vbConfirmRemoveBtn')?.addEventListener('click', async () => {
      try {
        await window.App.api('/api/studio/breakdown/unpick', 'POST', { video_id: selected.id });
        state.confirmRemoveId = '';
        state.selectedId = '';
        await window.App.loadAll();
        window.App.toast('已从拆解台移出');
      } catch (err) {
        window.App.toast(err.message, 'err');
      }
    });

    host.querySelectorAll('[data-jump-quote]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.highlightText = btn.dataset.jumpQuote || '';
        render(host);
        setTimeout(() => {
          document.querySelector('#vbTsBox .vb-ts-line.hit')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }, 30);
      });
    });

    host.querySelector('#vbTsSearchInp')?.addEventListener('input', (ev) => {
      state.tsQuery = ev.target.value;
      render(host);
    });
    host.querySelector('#vbClearHiBtn')?.addEventListener('click', () => {
      state.highlightText = '';
      render(host);
    });
    host.querySelector('#vbCopyTsBtn')?.addEventListener('click', async () => {
      const txt = String(selected.transcript_text || '');
      if (!txt) return;
      try {
        await navigator.clipboard.writeText(txt);
        window.App.toast('已复制完整逐字稿');
      } catch (_) {
        window.App.toast('请手动全选复制逐字稿', 'warn');
      }
    });

    host.querySelectorAll('[data-vb-ctab]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.commentTab = btn.dataset.vbCtab;
        render(host);
      });
    });
    host.querySelector('#vbAllCmtsBtn')?.addEventListener('click', () => openAllCommentsModal(selected));
    host.querySelector('#vbOpenCmDrawerBtn')?.addEventListener('click', () => {
      window.CommentsDrawer?.open({
        videoId: selected.id,
        title: selected.title || '',
        author: selected.author || '',
        likes: selected.like ?? selected.likes,
        commentsCount: selected.cmt ?? selected.comments,
        url: selected.url || '',
      });
    });

    const ideas = Array.isArray(selected.ideas) ? selected.ideas : [];
    host.querySelectorAll('[data-save-idea]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const idx = Number(btn.dataset.saveIdea);
        const idea = ideas[idx];
        if (!idea || !idea.id) return;
        await window.App.favTopic(idea.id, !idea.fav);
      });
    });
  }

  window.BreakdownModule = { render };
})();
