(function () {
  'use strict';

  const C4 = ['#F3A2B6', '#F5C66E', '#B7A3F0', '#8ED7B4'];
  const STAGE_MAP = {
    draft: '待筛选',
    ready: '准备拍',
    producing: '制作中',
    published: '已发布',
    reviewed: '已复盘',
  };
  const INTENT_META = {
    question: { label: '提问/求推荐', color: '#3557d6' },
    praise: { label: '认可/共鸣', color: '#176944' },
    critique: { label: '质疑/吐槽', color: '#d97706' },
    other: { label: '其他讨论', color: '#94a3b8' },
  };
  const PERSONA_FIELDS = [
    { key: 'IP名称', label: 'IP 名称', required: true, placeholder: '例如：阿祖聊AI / 阿祖说车' },
    { key: '一句话定位', label: '一句话定位', required: true, placeholder: '例如：用大白话拆解普通人能立刻上手的 AI 效率工具' },
    { key: '内容支柱', label: '内容支柱（逗号分隔）', placeholder: '例如：AI工具实测, 工作流拆解, 效率避坑' },
    { key: '雷达关键词', label: '雷达关键词（逗号分隔）', placeholder: '例如：AI工具, 效率神器, 智能体, 自动化' },
    { key: '目标受众', label: '目标受众', placeholder: '例如：想提效的职场人、自媒体创作者与独立开发者' },
    { key: '身份背景', label: '身份背景', placeholder: '例如：一线实战派 / 8年行业经验' },
    { key: '表达风格', label: '表达风格', placeholder: '例如：犀利直白、案例先行、少讲概念多给结论' },
    { key: '视频形式', label: '视频形式', placeholder: '例如：口播 + 实操录屏 / 真人出镜' },
    { key: '时长偏好', label: '时长偏好', placeholder: '例如：1-3分钟 / 60-90秒' },
    { key: '口吻样本', label: '口吻样本', type: 'textarea', placeholder: '写一段你平时开场或收尾的原话风格...' },
    { key: '常用标题句式', label: '常用标题句式', type: 'textarea', placeholder: '例如：千万别再… / 实测对比… / 3分钟教会你…' },
    { key: '适合的选题', label: '适合的选题', type: 'textarea', placeholder: '描述优先抓取哪类热点或问题...' },
    { key: '禁区', label: '内容禁区', type: 'textarea', placeholder: '例如：不吹嘘虚高收益、不制造无依据焦虑' },
    { key: '变现方式', label: '变现方式', placeholder: '例如：课程/咨询/商单/工具分佣' },
    { key: '主页链接', label: '主页链接', placeholder: '可选：https://www.douyin.com/user/...' },
  ];

  const S = {
    all: null,
    home: null,
    ips: null,
    ownAccount: null,
    accountSnapshots: null,
    videoTools: null,
    research: null,
    survey: null,
    lowfan: null,
    comments: null,
    researchRange: 0,
    grab: { running: false },
    route: 'hot',
    sub: '',
    detailId: '',
    henVid: '',
    inspireMode: 'single',
    lowfanPrefillQ: '',
    commentPrefillVid: '',
    peersSort: 'latest',
    selectedDay: '',
    feedTab: 'creator',
    selectedCreatorId: '',
    onlyUnread: false,
    libStage: 'all',
    libQuery: '',
    selectedFeedKey: '',
    reportCreatorId: '',
    reportVideoId: '',
    weeklyPeriod: 'current',
    grabTimer: null,
    toastTimer: null,
  };

  function esc(val) {
    return String(val == null ? '' : val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function stageLabel(stage) {
    return STAGE_MAP[stage] || stage || '待筛选';
  }

  function fmtNum(val) {
    if (val === null || val === undefined || val === '' || Number.isNaN(Number(val))) return '—';
    const n = Number(val);
    if (Math.abs(n) >= 100000000) return `${(n / 100000000).toFixed(2).replace(/\.00$/, '')}亿`;
    if (Math.abs(n) >= 10000) return `${(n / 10000).toFixed(1).replace(/\.0$/, '')}万`;
    return Math.round(n).toLocaleString('zh-CN');
  }

  function fmtPct(val, digits = 1) {
    if (val === null || val === undefined || val === '' || Number.isNaN(Number(val))) return '—';
    return `${Number(val).toFixed(digits).replace(/\.0$/, '')}%`;
  }

  function fmtDur(sec) {
    if (sec === null || sec === undefined || sec === '' || Number.isNaN(Number(sec))) return '—';
    const s = Math.max(0, Math.round(Number(sec)));
    if (!s) return '—';
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${m}:${String(r).padStart(2, '0')}`;
  }

  function fmtSigned(val, suffix = '') {
    if (val === null || val === undefined || val === '' || Number.isNaN(Number(val))) return '—';
    const n = Number(val);
    const sign = n > 0 ? '+' : '';
    return `${sign}${Number.isInteger(n) ? n : n.toFixed(1)}${suffix}`;
  }

  function shortText(val, max = 60) {
    const s = String(val || '').replace(/\s+/g, ' ').trim();
    return s.length > max ? `${s.slice(0, max - 1)}…` : s;
  }

  function shortDate(val) {
    const s = String(val || '').trim();
    if (!s) return '—';
    return s.slice(0, 10);
  }

  function makeInitialAvatar(name) {
    const ch = String(name || 'IP').trim().slice(0, 1) || 'I';
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 96 96"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#3557d6"/><stop offset="100%" stop-color="#6b46c1"/></linearGradient></defs><rect width="96" height="96" rx="48" fill="url(#g)"/><text x="48" y="59" text-anchor="middle" font-size="40" font-weight="700" font-family="-apple-system,PingFang SC,sans-serif" fill="#ffffff">${esc(ch)}</text></svg>`;
    return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
  }

  function resolveApiPath(path) {
    if (path.startsWith('/api/workbench') || path.startsWith('/api/studio') || path.startsWith('/api/health')) {
      return path;
    }
    if (path.startsWith('/api/')) {
      return `/api/studio/${path.slice(5)}`;
    }
    return path;
  }

  async function api(path, method = 'GET', body = null) {
    const url = resolveApiPath(path);
    const opts = { method, headers: {} };
    let actualMethod = String(method || 'GET').toUpperCase();
    if (actualMethod === 'PATCH' || actualMethod === 'DELETE') {
      actualMethod = 'POST';
      opts.method = 'POST';
      const payload = Object.assign({}, body && typeof body === 'object' ? body : {}, { _method: method.toUpperCase() });
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(payload);
    } else if (body !== null && actualMethod !== 'GET') {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(url, opts);
    const text = await res.text();
    let data = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch (_) {
      data = { ok: false, error: text || `HTTP ${res.status}` };
    }
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || data.message || `请求失败 (${res.status})`);
    }
    return data;
  }

  function toast(msg, kind = '') {
    const el = document.getElementById('toast');
    if (el) {
      el.textContent = String(msg || '');
      el.dataset.kind = kind || '';
      el.hidden = false;
    }
    const dlg = document.getElementById('dialog');
    const dt = document.getElementById('dialogToast');
    if (dt && dlg?.open) {
      dt.textContent = String(msg || '');
      dt.className = 'dialog-toast' + (kind === 'err' ? ' err' : ' ok');
      dt.hidden = false;
    }
    clearTimeout(S.toastTimer);
    S.toastTimer = setTimeout(() => {
      if (el) el.hidden = true;
      if (dt) dt.hidden = true;
    }, 3800);
  }

  function openModal(html, wide = false) {
    const dlg = document.getElementById('dialog');
    const content = document.getElementById('dialogContent');
    if (!dlg || !content) return;
    content.innerHTML = html;
    const dt = document.getElementById('dialogToast');
    if (dt) dt.hidden = true;
    dlg.classList.toggle('wide', Boolean(wide));
    if (typeof dlg.showModal === 'function') {
      if (!dlg.open) dlg.showModal();
    } else {
      dlg.setAttribute('open', 'open');
    }
  }

  function closeModal() {
    const dlg = document.getElementById('dialog');
    if (!dlg) return;
    const dt = document.getElementById('dialogToast');
    if (dt) dt.hidden = true;
    if (typeof dlg.close === 'function' && dlg.open) {
      dlg.close();
    } else {
      dlg.removeAttribute('open');
    }
  }

  function renderIntentBar(intent) {
    if (!intent || !intent.total) {
      return '<div class="muted">暂无评论样本可统计情绪与意图分布</div>';
    }
    const otherPct = intent.other_pct != null
      ? Number(intent.other_pct)
      : Math.round((Number(intent.other || 0) * 1000) / intent.total) / 10;
    const pctFor = (k) => (k === 'other' ? otherPct : Number(intent[`${k}_pct`] || 0));
    const parts = ['question', 'praise', 'critique', 'other'];
    const barHtml = parts
      .map((k) => {
        const pct = pctFor(k);
        if (pct <= 0) return '';
        return `<i style="width:${pct}%;background:${INTENT_META[k].color}" title="${INTENT_META[k].label} ${pct}%"></i>`;
      })
      .join('');
    const legendHtml = parts
      .map((k) => {
        const count = Number(intent[k] || 0);
        const pct = pctFor(k);
        return `<span><i style="background:${INTENT_META[k].color}"></i>${INTENT_META[k].label} <b class="num">${count}</b> (${pct}%)</span>`;
      })
      .join('');
    return `<div class="intent-bar">${barHtml}</div><div class="intent-legend">${legendHtml}</div>`;
  }

  function renderProbBadge(prob, formula = '', prefix = '爆款概率') {
    if (prob === null || prob === undefined || Number.isNaN(Number(prob))) return '';
    const p = Math.max(1, Math.min(99, Math.round(Number(prob))));
    const cls = p >= 75 ? 'high' : (p >= 55 ? 'mid' : 'low');
    return `<span class="prob-badge ${cls}" title="${esc(formula || `${prefix} ${p}%`)}">${esc(prefix)} <b class="num">${p}%</b></span>`;
  }

  function renderEagleTabs(active) {
    const tabs = [
      { id: 'compare', hash: '#eagle/compare', label: '对标账号管理总表' },
      { id: 'report', hash: '#eagle/report', label: '单号深度报告归档' },
      { id: 'summary', hash: '#eagle/summary', label: '跨号规律看板归档' },
      { id: 'back', hash: '#peers', label: '← 返回对标更新' },
    ];
    return `<nav class="tabs" aria-label="历史归档视图">${tabs
      .map((t) => `<a href="${t.hash}" class="tab ${active === t.id ? 'on' : ''}">${esc(t.label)}</a>`)
      .join('')}</nav>`;
  }

  function syncTheme(night) {
    document.body.classList.toggle('night', Boolean(night));
    const sun = document.getElementById('sunIcon');
    const moon = document.getElementById('moonIcon');
    if (sun) sun.hidden = Boolean(night);
    if (moon) moon.hidden = !night;
    try {
      localStorage.setItem('baokuan-theme', night ? 'night' : 'day');
    } catch (_) {}
    try {
      window.webkit?.messageHandlers?.parkTheme?.postMessage?.(night ? 'night' : 'day');
    } catch (_) {}
  }

  function initTheme() {
    let saved = '';
    try {
      saved = localStorage.getItem('baokuan-theme') || '';
    } catch (_) {}
    syncTheme(saved === 'night');
    const btn = document.getElementById('themeBtn');
    if (btn) {
      btn.addEventListener('click', () => {
        syncTheme(!document.body.classList.contains('night'));
      });
    }
  }

  function updateRailAvatar() {
    const img = document.getElementById('railAvatarImg');
    const btn = document.getElementById('ipBtn');
    const persona = (S.all && S.all.persona) || (S.all && S.all.ip) || {};
    const name = persona['IP名称'] || persona.name || '阿祖';
    if (img) {
      img.src = makeInitialAvatar(name);
      img.alt = name;
    }
    if (btn) {
      btn.title = `当前 IP：${name}（点击切换或编辑 15 项人设）`;
    }
  }

  function parseRoute() {
    const raw = (location.hash || '#hot').replace(/^#/, '');
    const [head, qs] = raw.split('?');
    const parts = head.split('/').filter(Boolean);
    const root = parts[0] || 'hot';
    const sp = qs ? new URLSearchParams(qs) : null;

    if (root === 'hot' || root === 'dog') {
      S.route = 'hot';
      S.sub = '';
      S.detailId = '';
      return;
    }
    if (root === 'peers') {
      S.route = 'peers';
      S.sub = '';
      S.detailId = '';
      return;
    }
    if (root === 'lowfan') {
      S.route = 'lowfan';
      S.sub = '';
      if (sp && sp.get('q')) S.lowfanPrefillQ = sp.get('q');
      return;
    }
    if (root === 'comments') {
      if (!S.route || S.route === 'comments') S.route = 'peers';
      if (parts[1] && parts[1].startsWith('vid=')) {
        S.commentPrefillVid = decodeURIComponent(parts[1].slice(4));
      } else if (sp && sp.get('vid')) {
        S.commentPrefillVid = sp.get('vid');
      }
      return;
    }
    if (root === 'inspire' || root === 'hen') {
      S.route = 'inspire';
      S.sub = '';
      if (parts[1] === 'bench') S.inspireMode = 'bench';
      else if (parts[1] && parts[1].startsWith('vid=')) {
        S.inspireMode = 'single';
        S.henVid = decodeURIComponent(parts[1].slice(4));
      } else if (sp && sp.get('vid')) {
        S.inspireMode = 'single';
        S.henVid = sp.get('vid');
      }
      return;
    }
    if (root === 'topics') {
      S.route = 'topics';
      S.sub = parts[1] || 'lib';
      if (S.sub === 'detail' && sp) S.detailId = sp.get('id') || '';
      return;
    }

    // Legacy #eagle/* compatibility mapping
    const sub = parts[1] || 'rec';
    if (sub === 'rec') {
      S.route = 'peers';
      S.sub = '';
    } else if (sub === 'bench') {
      S.route = 'inspire';
      S.inspireMode = 'bench';
      S.sub = '';
    } else if (['lib', 'remind', 'detail'].includes(sub)) {
      S.route = 'topics';
      S.sub = sub;
      if (sub === 'detail' && sp) S.detailId = sp.get('id') || '';
    } else if (['compare', 'report', 'summary'].includes(sub)) {
      S.route = 'eagle';
      S.sub = sub;
    } else {
      S.route = 'hot';
      S.sub = '';
    }
  }

  function setActiveRail() {
    const activeNav = S.route === 'eagle' ? 'topics' : S.route;
    document.querySelectorAll('.rail-slot[data-nav]').forEach((btn) => {
      btn.classList.toggle('on', btn.dataset.nav === activeNav);
    });
  }

  function setLayoutMode(wide) {
    const app = document.getElementById('app');
    const main = document.getElementById('main');
    const aside = document.getElementById('aside');
    const ws = document.getElementById('workspaceHost');
    if (app) app.classList.toggle('wide', Boolean(wide));
    if (main) main.hidden = Boolean(wide);
    if (aside) aside.hidden = Boolean(wide);
    if (ws) ws.hidden = !wide;
  }

  async function loadAll(silent = false) {
    const [allRes, homeRes, ipsRes] = await Promise.all([
      api('/api/studio/all'),
      api('/api/studio/home'),
      api('/api/studio/ips'),
    ]);
    if (S.ownAccount && S.ownAccount._profileId !== allRes.profile_id) {
      S.ownAccount = null;
      S.accountSnapshots = null;
    }
    S.all = allRes;
    S.home = homeRes;
    S.ips = ipsRes;
    S.monitor = allRes.monitor || {};
    if (!S.selectedDay) {
      S.selectedDay = homeRes.today || '';
    }
    updateRailAvatar();
    if (!silent) {
      await renderCurrentRoute();
    }
  }

  async function loadResearch(force = false) {
    if (!force && S.research && Number(S.research.range_days ?? 0) === Number(S.researchRange)) {
      return S.research;
    }
    const data = await api(`/api/studio/research?range=${encodeURIComponent(S.researchRange)}`);
    S.research = data;
    return data;
  }

  async function renderCurrentRoute() {
    parseRoute();
    setActiveRail();
    const isWide = S.route !== 'topics';
    setLayoutMode(isWide);

    const ws = document.getElementById('workspaceHost');
    const main = document.getElementById('main');
    const aside = document.getElementById('aside');

    if (S.route === 'hot') {
      if (window.HotModule) window.HotModule.render(ws);
      return;
    }
    if (S.route === 'peers') {
      if (window.HomeModule && window.HomeModule.renderPeers) {
        window.HomeModule.renderPeers(ws);
      }
      return;
    }
    if (S.route === 'lowfan') {
      if (window.LowFanModule) window.LowFanModule.render(ws, S.lowfanPrefillQ || '');
      S.lowfanPrefillQ = '';
    } else if (S.route === 'inspire') {
      if (window.BreakdownModule) window.BreakdownModule.render(ws, S.henVid || '', S.inspireMode || 'single');
    } else if (S.route === 'eagle' && ['compare', 'report', 'summary'].includes(S.sub)) {
      if (window.ResearchModule) {
        window.ResearchModule.render(ws, S.sub);
        loadResearch().then(() => {
          if (S.route === 'eagle' && ['compare', 'report', 'summary'].includes(S.sub)) {
            window.ResearchModule.render(ws, S.sub);
          }
        }).catch((err) => toast(err.message, 'err'));
      }
    } else if (window.HomeModule) {
      window.HomeModule.render(main, aside, S.sub || 'lib');
    }
    if (S.commentPrefillVid && window.CommentsDrawer) {
      const targetVid = S.commentPrefillVid;
      S.commentPrefillVid = '';
      window.CommentsDrawer.open({ videoId: targetVid });
    }
  }

  function pollGrab(label = '正在执行') {
    clearInterval(S.grabTimer);
    S.grab.running = true;
    const step = async () => {
      try {
        const g = await api('/api/studio/grab');
        S.grab = g;
        if (!g.running) {
          clearInterval(S.grabTimer);
          S.grabTimer = null;
          const errMsg = g.error || (String(g.result || '').startsWith('出错：') ? String(g.result).slice(3) : '');
          if (errMsg) {
            toast(`${label}失败：${errMsg}`, 'err');
          } else {
            toast(g.result || `${label}完成`, 'ok');
          }
          await loadAll(true);
          if (window.SurveyModule) {
            window.SurveyModule.invalidate();
            if (S.route === 'hot' || S.route === 'inspire') {
              await window.SurveyModule.ensureSurveyState(true);
            }
          }
          if (window.LowFanModule && S.route === 'lowfan') {
            await window.LowFanModule.refresh(true);
          }
          if (S.route === 'eagle' && ['compare', 'report', 'summary'].includes(S.sub)) {
            S.research = null;
            await loadResearch(true);
          }
          await renderCurrentRoute();
        }
      } catch (err) {
        clearInterval(S.grabTimer);
        S.grabTimer = null;
        toast(err.message, 'err');
      }
    };
    step();
    S.grabTimer = setInterval(step, 1200);
  }

  function openIpModal(mode = 'list', editId = '') {
    const ipsData = S.ips || { current_id: S.all?.profile_id || 'legacy', ips: [] };
    const ips = ipsData.ips || [];
    const currentId = ipsData.current_id || S.all?.profile_id || 'legacy';

    if (mode === 'list') {
      openModal(`
        <h2>IP 档案与 15 项人设管理</h2>
        <p class="muted" style="margin:0 0 10px">支持车评、AI 工具、电商科普、职场等任意垂直赛道。切换或编辑人设后，「赛道热点」「推荐拍法」「视频拆解」「评论挖掘」都会按新定位生效。</p>
        <div class="ip-options">
          ${ips
            .map((p) => {
              const isCur = p.id === currentId;
              const pill = p.is_auto_track !== false ? '汽车预设' : '通用赛道';
              return `<div class="done-item">
                <label style="display:flex;align-items:center;gap:10px;flex:1;min-width:0;cursor:pointer;border:0;padding:0;background:none">
                  <input type="radio" name="ipPick" value="${esc(p.id)}" ${isCur ? 'checked' : ''}>
                  <div style="min-width:0">
                    <div><b>${esc(p['IP名称'] || p.id)}</b> <span class="badge ${isCur ? 'ok' : ''}">${isCur ? '当前使用' : pill}</span></div>
                    <div class="muted">${esc(shortText(p['一句话定位'] || '未填写定位', 56))}</div>
                  </div>
                </label>
                <button type="button" class="btn sm secondary" data-ip-edit="${esc(p.id)}">编辑 15 项人设</button>
              </div>`;
            })
            .join('')}
        </div>
        <div class="actions">
          <button type="button" class="btn secondary" id="newIpBtn">+ 新建其他赛道 IP</button>
          <span class="sp"></span>
          <button type="button" class="btn secondary" id="cancelDlgBtn">关闭</button>
          <button type="button" class="btn" id="switchIpBtn">切换为当前 IP</button>
        </div>
      `);
      document.getElementById('cancelDlgBtn')?.addEventListener('click', closeModal);
      document.getElementById('newIpBtn')?.addEventListener('click', () => openIpModal('create'));
      document.querySelectorAll('[data-ip-edit]').forEach((b) => {
        b.addEventListener('click', () => openIpModal('edit', b.dataset.ipEdit));
      });
      document.getElementById('switchIpBtn')?.addEventListener('click', async () => {
        const picked = document.querySelector('input[name="ipPick"]:checked')?.value;
        if (!picked) return;
        try {
          await api('/api/studio/ips/current', 'POST', { id: picked });
          closeModal();
          S.research = null;
          S.survey = null;
          S.ownAccount = null;
          S.accountSnapshots = null;
          S.selectedFeedKey = '';
          S.selectedDay = '';
          S.selectedCreatorId = '';
          S.reportCreatorId = '';
          await loadAll();
          toast('已切换 IP 档案');
        } catch (err) {
          toast(err.message, 'err');
        }
      });
      return;
    }

    const existing = mode === 'edit' ? (ips.find((x) => x.id === editId) || {}) : {};
    openModal(`
      <h2>${mode === 'create' ? '新建其他赛道 IP' : `编辑人设：${esc(existing['IP名称'] || editId)}`}</h2>
      <p class="muted" style="margin:0 0 10px">填写越完整，「按当前人设重生成拍法」和「视频拆解延伸选题」越贴合你的真实口吻与禁区。</p>
      <form id="ipForm" class="form">
        <div class="form-grid">
          ${PERSONA_FIELDS.filter((f) => f.type !== 'textarea')
            .map(
              (f) => `<label class="stack">${esc(f.label)}${f.required ? ' *' : ''}
                <input class="inp" name="${esc(f.key)}" value="${esc(existing[f.key] || '')}" placeholder="${esc(f.placeholder || '')}" ${f.required ? 'required' : ''}>
              </label>`
            )
            .join('')}
        </div>
        ${PERSONA_FIELDS.filter((f) => f.type === 'textarea')
          .map(
            (f) => `<label class="stack">${esc(f.label)}
              <textarea class="inp" rows="2" name="${esc(f.key)}" placeholder="${esc(f.placeholder || '')}">${esc(existing[f.key] || '')}</textarea>
            </label>`
          )
          .join('')}
        <div class="actions">
          <button type="button" class="btn secondary" id="backIpListBtn">返回列表</button>
          <span class="sp"></span>
          <button type="submit" class="btn">${mode === 'create' ? '创建并切换' : '保存人设'}</button>
        </div>
      </form>
    `, true);
    document.getElementById('backIpListBtn')?.addEventListener('click', () => openIpModal('list'));
    document.getElementById('ipForm')?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.currentTarget);
      const payload = {};
      PERSONA_FIELDS.forEach((f) => {
        payload[f.key] = String(fd.get(f.key) || '').trim();
      });
      try {
        if (mode === 'create') {
          const created = await api('/api/studio/ips', 'POST', payload);
          if (created && created.id) {
            await api('/api/studio/ips/current', 'POST', { id: created.id });
          }
          toast('已创建并切换到新 IP');
        } else {
          await api(`/api/studio/ips/${encodeURIComponent(editId)}`, 'PATCH', payload);
          toast('人设已保存，旧拆解如与新人设不一致会自动标记提示');
        }
        closeModal();
        S.research = null;
        if (mode === 'create') {
          S.ownAccount = null;
          S.accountSnapshots = null;
          S.selectedFeedKey = '';
          S.selectedDay = '';
        }
        await loadAll();
      } catch (err) {
        toast(err.message, 'err');
      }
    });
  }

  async function openOwnAccountModal() {
    const reqPid = S.all?.profile_id || '';
    openModal('<h2>我的账号数据同步与导入</h2><div class="muted">正在加载账号状态…</div>');
    try {
      const [ownRes, snapRes] = await Promise.all([
        api('/api/studio/own-account'),
        api('/api/studio/account-snapshots'),
      ]);
      const curPid = S.all?.profile_id || '';
      if (reqPid && curPid && reqPid !== curPid) return;
      ownRes._profileId = reqPid || curPid;
      S.ownAccount = ownRes;
      S.accountSnapshots = snapRes;
      const acc = ownRes.account || {};
      const metrics = ownRes.metrics || snapRes.metrics || {};
      const items = snapRes.items || [];
      const hasBoundId = Boolean(acc.account_id);

      openModal(`
        <h2>我的账号数据同步与导入</h2>
        <div class="stats-3" style="margin-bottom:12px">
          <div class="stat-tile"><b class="num">${fmtNum(acc.followers ?? metrics.fans)}</b><small>当前粉丝数</small></div>
          <div class="stat-tile"><b class="num">${fmtSigned(metrics.week)}</b><small>近 7 天净增</small></div>
          <div class="stat-tile"><b class="num">${fmtNum(acc.recent_7d_posts)}</b><small>近 7 天发片</small></div>
        </div>
        <form id="ownBindForm" class="card form" style="margin-bottom:12px">
          <div style="font-weight:700">1. 绑定抖音主页（支持公开主页同步）</div>
          <div class="form-grid">
            <label class="stack">账号昵称 *<input class="inp" name="name" value="${esc(acc.name || S.all?.persona?.['IP名称'] || '')}" required placeholder="例如：阿祖说车"></label>
            <label class="stack">抖音号（字母/数字/._-）*
              <input class="inp" name="account_id" value="${esc(acc.account_id || '')}" ${hasBoundId ? 'readonly' : 'required'} placeholder="例如：azu123">
            </label>
          </div>
          <div class="form-grid">
            <label class="stack">计划赛道<input class="inp" name="track" value="${esc(acc.track || S.all?.persona?.['一句话定位'] || '')}" placeholder="例如：AI效率工具 / 汽车评测"></label>
            <label class="stack">抖音主页链接
              <input class="inp" name="homepage_url" value="${esc(acc.homepage_url || S.all?.persona?.['主页链接'] || '')}" placeholder="https://www.douyin.com/user/MS4wLjABAAAA...">
            </label>
          </div>
          ${hasBoundId ? '<div class="muted">当前 IP 方向已绑定该抖音号（不可混用账号；如需更换请新建另一个 IP 方向）。</div>' : ''}
          <div class="actions" style="margin-top:0">
            <button type="button" class="btn secondary" id="syncOwnPublicBtn" ${!acc.homepage_url ? 'disabled' : ''}>同步公开主页粉丝与近7天发片</button>
            <button type="submit" class="btn">保存绑定信息</button>
          </div>
        </form>

        <div class="card form" style="margin-bottom:12px">
          <div style="font-weight:700">2. 导入抖音数据中心「粉丝数据」Excel（纯本地解析）</div>
          ${hasBoundId
            ? `<p class="muted" style="margin:0">选择从抖音创作者中心导出的「粉丝数据」<code>.xlsx</code> 文件（含日期、总粉丝量、粉丝净增、吸粉量、脱粉量、回访粉丝量）。</p>
              <div class="row" style="flex-wrap:wrap">
                <input type="file" id="xlsxFileInput" accept=".xlsx,.xlsm" class="inp" style="flex:1">
                <button type="button" class="btn" id="previewXlsxBtn">解析预览</button>
              </div>
              <div id="xlsxPreviewBox"></div>`
            : '<div class="banner warn">请先在上方填写并保存「抖音号」和「账号昵称」，然后再导入粉丝数据 Excel。</div>'}
        </div>

        <form id="manualSnapForm" class="card form">
          <div style="font-weight:700">3. 手动记一笔今日粉丝快照</div>
          <div class="row">
            <input type="date" class="inp" name="day" value="${esc(S.home?.today || '')}">
            <input type="number" class="inp" name="fans" min="0" placeholder="总粉丝数" required>
            <button type="submit" class="btn secondary">记录</button>
          </div>
          ${items.length ? `<div class="muted">最近记录：${items.slice(-4).map((x) => `${esc(x.day)} ${fmtNum(x.fans)}`).join(' · ')}</div>` : ''}
        </form>
        <div class="actions"><button type="button" class="btn secondary" id="closeOwnModalBtn">完成</button></div>
      `, true);

      document.getElementById('closeOwnModalBtn')?.addEventListener('click', closeModal);
      document.getElementById('ownBindForm')?.addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        try {
          await api('/api/studio/own-account/bind', 'POST', {
            name: String(fd.get('name') || '').trim(),
            account_id: String(fd.get('account_id') || '').trim(),
            track: String(fd.get('track') || '').trim(),
            homepage_url: String(fd.get('homepage_url') || '').trim(),
          });
          await loadAll(true);
          toast('账号绑定已保存');
          openOwnAccountModal();
        } catch (err) {
          toast(err.message, 'err');
        }
      });

      document.getElementById('syncOwnPublicBtn')?.addEventListener('click', async () => {
        try {
          await api('/api/studio/own-account/sync-public', 'POST', {});
          closeModal();
          pollGrab('同步本人公开主页');
        } catch (err) {
          toast(err.message, 'err');
        }
      });

      let parsedBase64 = '';
      document.getElementById('previewXlsxBtn')?.addEventListener('click', async () => {
        const input = document.getElementById('xlsxFileInput');
        const box = document.getElementById('xlsxPreviewBox');
        const file = input?.files?.[0];
        if (!file) {
          toast('请先选择 .xlsx 文件', 'warn');
          return;
        }
        try {
          const buf = await file.arrayBuffer();
          let bin = '';
          const bytes = new Uint8Array(buf);
          for (let i = 0; i < bytes.length; i += 1) bin += String.fromCharCode(bytes[i]);
          parsedBase64 = btoa(bin);
          const preRes = await api('/api/studio/own-account/preview', 'POST', {
            account_id: acc.account_id,
            file_base64: parsedBase64,
            confirmed_account: true,
          });
          const pre = preRes.preview || preRes;
          box.innerHTML = `<div class="banner" style="margin-top:6px">
            <div>解析成功：共 <b>${pre.count}</b> 天数据（${esc(pre.start || '')} ~ ${esc(pre.end || '')}），最新总粉丝 <b>${fmtNum(pre.fans)}</b>，净增 <b>${fmtSigned(pre.net)}</b></div>
            <button type="button" class="btn sm" id="confirmImportXlsxBtn">确认导入并更新</button>
          </div>`;
          document.getElementById('confirmImportXlsxBtn')?.addEventListener('click', async () => {
            try {
              await api('/api/studio/own-account/import', 'POST', {
                account_id: acc.account_id,
                file_base64: parsedBase64,
                confirmed_account: true,
              });
              await loadAll(true);
              toast('粉丝数据导入完成');
              openOwnAccountModal();
            } catch (err) {
              toast(err.message, 'err');
            }
          });
        } catch (err) {
          box.innerHTML = `<div class="banner err" style="margin-top:6px">${esc(err.message)}</div>`;
        }
      });

      document.getElementById('manualSnapForm')?.addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        try {
          await api('/api/studio/account-snapshots', 'POST', {
            day: String(fd.get('day') || '').trim(),
            fans: Number(fd.get('fans')),
          });
          await loadAll(true);
          toast('已记录今日粉丝数');
          openOwnAccountModal();
        } catch (err) {
          toast(err.message, 'err');
        }
      });
    } catch (err) {
      openModal(`<h2>我的账号数据同步</h2><div class="banner err">${esc(err.message)}</div><div class="actions"><button type="button" class="btn" id="cBtn">关闭</button></div>`);
      document.getElementById('cBtn')?.addEventListener('click', closeModal);
    }
  }

  async function openLiveSettingsModal() {
    openModal('<h2>抓取与 Qovia 设置</h2><div class="muted">加载连接状态…</div>');
    try {
      const [qRes, allRes] = await Promise.all([
        api('/api/workbench/qovia-status'),
        api('/api/studio/all'),
      ]);
      const qConnected = Boolean(qRes.douyin && qRes.xingtu);
      const qPartial = Boolean(qRes.douyin || qRes.xingtu) && !qConnected;
      const vidAcc = allRes.track_hot?.video_account || {};
      const dyStatus = allRes.video_breakdown?.capabilities?.douyin_status || vidAcc.status || 'NEED_LOGIN';
      const dyLogged = Boolean(vidAcc.logged_in || dyStatus === 'ready');
      const challengeMsg = dyStatus === 'PLATFORM_BLOCKED' || dyStatus === 'NEED_LOGIN'
        ? (vidAcc.message || allRes.video_breakdown?.capabilities?.douyin_message || '')
        : '';

      openModal(`
        <h2>抓取与 Qovia 数据连接</h2>
        <div class="card form" style="margin-bottom:12px">
          <div class="row">
            <b>Qovia 播放量 / 完播率通道</b>
            <span class="badge ${qConnected ? 'ok' : (qPartial ? 'info' : 'warn')}">${qConnected ? '已全连通' : (qPartial ? '部分连通' : '未配置')}</span>
          </div>
          <div class="muted">${qConnected ? '抖音数据与星图密钥已就绪，可自动回填播放量与完播率。' : '密钥安全保存在本机钥匙串中。未连通 Qovia 时仅展示真实采集的赞、评、藏、转与时长，绝不伪造播放量。'}</div>
          <form id="qoviaKeysForm" class="form">
            <div class="form-grid">
              <label class="stack">抖音数据 Key（${qRes.douyin ? '已配置' : '未配置'}）<input class="inp" name="douyin" type="password" placeholder="填写新 Key（留空保持不变）"></label>
              <label class="stack">星图播放完播 Key（${qRes.xingtu ? '已配置' : '未配置'}）<input class="inp" name="xingtu" type="password" placeholder="填写新 Key（留空保持不变）"></label>
            </div>
            <div class="actions" style="margin-top:0">
              <button type="button" class="btn secondary" id="retryQoviaJobsBtn">重试待补录任务</button>
              <button type="submit" class="btn">保存 Qovia 密钥</button>
            </div>
          </form>
        </div>

        <div class="card form">
          <div class="row"><b>抖音公开抓取状态</b><span class="badge ${dyLogged ? 'ok' : 'warn'}">${dyLogged ? '登录态可用' : esc(dyStatus)}</span></div>
          ${challengeMsg ? `<div class="banner warn"><div>${esc(challengeMsg)}</div><button type="button" class="btn sm" id="retryChallengeBtn">打开验证窗口</button></div>` : ''}
          <div class="actions" style="margin-top:0">
            <button type="button" class="btn secondary" id="loginDouyinBtn">打开抖音登录窗口</button>
            <button type="button" class="btn" id="grabNowBtn">立即后台抓取一次</button>
          </div>
        </div>

        <div class="actions"><button type="button" class="btn secondary" id="closeLiveBtn">关闭</button></div>
      `, true);

      document.getElementById('closeLiveBtn')?.addEventListener('click', closeModal);
      document.getElementById('qoviaKeysForm')?.addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const douyin = String(fd.get('douyin') || '').trim();
        const xingtu = String(fd.get('xingtu') || '').trim();
        try {
          await api('/api/workbench/qovia-keys', 'POST', { douyin, xingtu });
          toast('Qovia 密钥已保存到本机钥匙串');
          openLiveSettingsModal();
        } catch (err) {
          toast(err.message, 'err');
        }
      });
      document.getElementById('retryQoviaJobsBtn')?.addEventListener('click', async () => {
        try {
          await api('/api/workbench/collection-retry', 'POST', {});
          toast('已加入重试队列');
        } catch (err) {
          toast(err.message, 'err');
        }
      });
      document.getElementById('loginDouyinBtn')?.addEventListener('click', async () => {
        try {
          const r = await api('/api/studio/login', 'POST', {});
          toast(r.message || '请在弹出窗口完成抖音登录后重试');
        } catch (err) {
          toast(err.message, 'err');
        }
      });
      document.getElementById('retryChallengeBtn')?.addEventListener('click', async () => {
        try {
          await api('/api/studio/challenge', 'POST', { query: allRes.track_hot?.video_search?.query || '' });
          closeModal();
          pollGrab('验证后继续');
        } catch (err) {
          toast(err.message, 'err');
        }
      });
      document.getElementById('grabNowBtn')?.addEventListener('click', async () => {
        try {
          await api('/api/studio/grab', 'POST', {});
          closeModal();
          pollGrab('全量后台抓取');
        } catch (err) {
          toast(err.message, 'err');
        }
      });
    } catch (err) {
      openModal(`<h2>抓取与设置</h2><div class="banner err">${esc(err.message)}</div><div class="actions"><button type="button" class="btn" id="clBtn">关闭</button></div>`);
      document.getElementById('clBtn')?.addEventListener('click', closeModal);
    }
  }

  function openNoteModal(noteOrDay) {
    const isEdit = noteOrDay && typeof noteOrDay === 'object' && noteOrDay.id;
    const n = isEdit ? noteOrDay : { day: (typeof noteOrDay === 'string' && noteOrDay) || S.selectedDay || S.home?.today || '', text: '', color: C4[0], remind: 1, publish_time: '' };
    openModal(`
      <h2>${isEdit ? '编辑日历待办' : '新建日历待办'}</h2>
      <form id="noteForm" class="form">
        <div class="form-grid">
          <label class="stack">日期<input type="date" class="inp" name="day" value="${esc(n.day)}" required></label>
          <label class="stack">定时提醒时间（可留空，默认 09:00）<input type="time" class="inp" name="publish_time" value="${esc(n.publish_time || '')}"></label>
        </div>
        <label class="stack">事项内容
          <textarea class="inp" name="text" rows="2" required placeholder="例如：18:00 前完成脚本录制 / 复盘本周高赞选题">${esc(n.text || '')}</textarea>
        </label>
        <div class="stack">便签颜色
          <div class="color-options">
            ${C4.map((c, idx) => `<label><input type="radio" name="color" value="${c}" ${(n.color || C4[0]) === c ? 'checked' : ''}><span class="swatch" style="background:${c}"></span>色签 ${idx + 1}</label>`).join('')}
          </div>
        </div>
        <label class="vb-check"><input type="checkbox" name="remind" ${n.remind ? 'checked' : ''}> 到点触发 macOS 本地通知提醒</label>
        <div class="actions">
          ${isEdit ? `<button type="button" class="btn danger" id="deleteNoteBtn">删除这条待办</button>` : ''}
          <span class="sp"></span>
          <button type="button" class="btn secondary" id="cancelNoteBtn">取消</button>
          <button type="submit" class="btn">${isEdit ? '保存修改' : '添加'}</button>
        </div>
      </form>
    `);
    document.getElementById('cancelNoteBtn')?.addEventListener('click', closeModal);
    if (isEdit) {
      document.getElementById('deleteNoteBtn')?.addEventListener('click', async () => {
        try {
          S.home = await api('/api/studio/home', 'POST', { action: 'delete', id: n.id });
          closeModal();
          await renderCurrentRoute();
          toast('已删除待办');
        } catch (err) {
          toast(err.message, 'err');
        }
      });
    }
    document.getElementById('noteForm')?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.currentTarget);
      const payload = {
        action: isEdit ? 'edit' : 'add',
        day: String(fd.get('day') || '').trim(),
        publish_time: String(fd.get('publish_time') || '').trim(),
        text: String(fd.get('text') || '').trim(),
        color: String(fd.get('color') || C4[0]),
        remind: Boolean(fd.get('remind')),
      };
      if (isEdit) payload.id = n.id;
      try {
        S.home = await api('/api/studio/home', 'POST', payload);
        S.selectedDay = payload.day;
        closeModal();
        await renderCurrentRoute();
        toast(isEdit ? '待办已更新' : '已添加到日历');
      } catch (err) {
        toast(err.message, 'err');
      }
    });
  }

  function openGoalModal() {
    const goal = Number(S.home?.weekly_goal || 3);
    openModal(`
      <h2>设置本周发布目标</h2>
      <form id="goalForm" class="form">
        <label class="stack">每周计划发布条数（1 - 30）
          <input type="number" class="inp" name="goal" min="1" max="30" value="${goal}" required>
        </label>
        <div class="actions">
          <button type="button" class="btn secondary" id="cancelGoalBtn">取消</button>
          <button type="submit" class="btn">保存目标</button>
        </div>
      </form>
    `);
    document.getElementById('cancelGoalBtn')?.addEventListener('click', closeModal);
    document.getElementById('goalForm')?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const val = Number(new FormData(ev.currentTarget).get('goal'));
      try {
        S.home = await api('/api/studio/home', 'POST', { action: 'goal', goal: val });
        closeModal();
        await renderCurrentRoute();
        toast('每周发布目标已更新');
      } catch (err) {
        toast(err.message, 'err');
      }
    });
  }

  function findTopic(id) {
    const all = S.all || {};
    const lists = [
      all.pool || [],
      (all.recommendation_feed && all.recommendation_feed.items) || [],
      all.topics || [],
      all.hots || [],
    ];
    for (const arr of lists) {
      const hit = arr.find((x) => String(x.id) === String(id));
      if (hit) return hit;
    }
    return null;
  }

  function openEditTopicModal(topicId) {
    const t = findTopic(topicId);
    if (!t) {
      toast('找不到该选题', 'err');
      return;
    }
    const doc = (t.document && typeof t.document === 'object') ? t.document : {};
    const titleVal = doc.title || t.title || '';
    const openingVal = doc.opening || t.opening || '';
    const angleVal = doc.angle || t.angle || '';
    const outlineArr = Array.isArray(doc.outline) ? doc.outline : (Array.isArray(t.outline) ? t.outline : []);
    const stageOptions = Object.entries(STAGE_MAP);
    if (t.stage && !STAGE_MAP[t.stage]) {
      stageOptions.push([t.stage, t.stage]);
    }

    openModal(`
      <h2>编辑选题进度与脚本</h2>
      <form id="editTopicForm" class="form">
        <label class="stack">选题标题 *
          <input class="inp" name="title" value="${esc(titleVal)}" required>
        </label>
        <div class="form-grid">
          <label class="stack">当前阶段
            <select class="sel" name="stage">
              ${stageOptions.map(([val, lb]) => `<option value="${esc(val)}" ${(t.stage || 'draft') === val ? 'selected' : ''}>${esc(lb)}</option>`).join('')}
            </select>
          </label>
          <label class="stack">成片链接（必须为抖音 HTTPS 链接）
            <input class="inp" name="published_url" value="${esc(t.published_url || '')}" placeholder="https://www.douyin.com/video/...">
          </label>
        </div>
        <label class="stack">建议开场口播
          <textarea class="inp" name="opening" rows="2" placeholder="前 3 秒钩子话术…">${esc(openingVal)}</textarea>
        </label>
        <label class="stack">核心拍摄角度与拆解说明
          <textarea class="inp" name="angle" rows="3" placeholder="切入角度、表达重点…">${esc(angleVal)}</textarea>
        </label>
        <label class="stack">分段提纲（每行一段）
          <textarea class="inp" name="outline" rows="3" placeholder="第 1 段：场景引入&#10;第 2 段：痛点演示&#10;第 3 段：总结与互动">${esc(outlineArr.join('\n'))}</textarea>
        </label>
        <label class="stack">发布复盘备注
          <textarea class="inp" name="result_notes" rows="2" placeholder="记录播放反馈、评论区高频问题…">${esc(t.result_notes || '')}</textarea>
        </label>
        <div class="actions">
          <button type="button" class="btn secondary" id="exportStoryboardBtn">导出分镜脚本</button>
          <button type="button" class="btn warn" id="markDoneTopicBtn">标为做过并排除</button>
          <span class="sp"></span>
          <button type="button" class="btn secondary" id="cancelTopicEditBtn">取消</button>
          <button type="submit" class="btn">保存选题</button>
        </div>
      </form>
    `, true);

    document.getElementById('cancelTopicEditBtn')?.addEventListener('click', closeModal);
    document.getElementById('exportStoryboardBtn')?.addEventListener('click', async () => {
      try {
        const res = await api('/api/workbench/storyboard-export', 'POST', {
          profile_id: S.all?.profile_id || 'legacy',
          id: t.id,
        });
        toast(res.path ? `已导出分镜至：${res.path}` : (res.message || '分镜已导出'));
      } catch (err) {
        toast(err.message, 'err');
      }
    });
    document.getElementById('markDoneTopicBtn')?.addEventListener('click', async () => {
      try {
        await api(`/api/studio/topics/${encodeURIComponent(t.id)}/mark_done`, 'POST', {});
        closeModal();
        await loadAll();
        toast('已加入做过清单');
      } catch (err) {
        toast(err.message, 'err');
      }
    });
    document.getElementById('editTopicForm')?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.currentTarget);
      const outlineLines = String(fd.get('outline') || '')
        .split('\n')
        .map((s) => s.trim())
        .filter(Boolean);
      const nextDoc = Object.assign({}, doc, {
        title: String(fd.get('title') || '').trim(),
        opening: String(fd.get('opening') || '').trim(),
        angle: String(fd.get('angle') || '').trim(),
        outline: outlineLines,
      });
      try {
        await api('/api/studio/topics/edit', 'POST', {
          id: t.id,
          stage: String(fd.get('stage') || 'draft'),
          published_url: String(fd.get('published_url') || '').trim(),
          result_notes: String(fd.get('result_notes') || '').trim(),
          document: nextDoc,
        });
        closeModal();
        await loadAll();
        toast('选题已保存');
      } catch (err) {
        toast(err.message, 'err');
      }
    });
  }

  function openCreateTopicModal(prefill = {}) {
    openModal(`
      <h2>加入我的选题库</h2>
      <form id="createTopicForm" class="form">
        <label class="stack">选题标题 *
          <input class="inp" name="name" value="${esc(prefill.name || '')}" required placeholder="输入你的选题标题">
        </label>
        ${prefill.viral_prob ? `<div class="formula-box"><div>${renderProbBadge(prefill.viral_prob, prefill.viral_formula || '')}</div><div class="muted">${esc(prefill.viral_formula || '')}</div></div>` : ''}
        <label class="stack">建议开场口播（可选）
          <textarea class="inp" name="opening" rows="2" placeholder="前 3 秒钩子话术…">${esc(prefill.opening || '')}</textarea>
        </label>
        <label class="stack">切入角度说明（可选）
          <textarea class="inp" name="angle" rows="2" placeholder="切入方向与差异化要点…">${esc(prefill.angle || '')}</textarea>
        </label>
        <label class="stack">随手备注（为什么想拍 / 注意点）
          <input class="inp" name="note" value="${esc(prefill.note || '')}" placeholder="例如：适合周末实拍、先对比两款…">
        </label>
        <div class="actions">
          <button type="button" class="btn secondary" id="cancelCreateTopicBtn">取消</button>
          <button type="submit" class="btn">加入选题库</button>
        </div>
      </form>
    `);
    document.getElementById('cancelCreateTopicBtn')?.addEventListener('click', closeModal);
    document.getElementById('createTopicForm')?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.currentTarget);
      const name = String(fd.get('name') || '').trim();
      if (!name) return;
      try {
        await api('/api/studio/projects', 'POST', {
          name,
          opening: String(fd.get('opening') || '').trim(),
          angle: String(fd.get('angle') || '').trim(),
          note: String(fd.get('note') || '').trim(),
          viral_prob: typeof prefill.viral_prob === 'number' ? prefill.viral_prob : undefined,
          viral_formula: prefill.viral_formula || '',
          outline: Array.isArray(prefill.outline) ? prefill.outline : undefined,
          ref_id: prefill.ref_id || '',
          ref_video_id: prefill.ref_video_id || '',
        });
        closeModal();
        await loadAll();
        toast('已加入我的选题（准备拍）');
      } catch (err) {
        toast(err.message, 'err');
      }
    });
  }

  async function openDoneTopicsModal() {
    openModal('<h2>已做过 / 排除选题记录</h2><div class="muted">正在加载…</div>');
    try {
      const res = await api('/api/studio/done_topics');
      const list = res.done_topics || [];
      openModal(`
        <h2>已做过 / 排除选题记录 (${list.length})</h2>
        <p class="muted" style="margin:0 0 8px">标记为做过的选题以后推荐时会自动避开撞车，不需要时也可删除记录恢复。</p>
        <form id="addDoneForm" class="row" style="margin-bottom:8px">
          <input class="inp" name="title" placeholder="手动登记一条已经拍过的选题…" style="flex:1" required>
          <button type="submit" class="btn sm">添加</button>
        </form>
        <div class="modal-scroll">
          ${list.length ? list.map((d) => `<div class="done-item">
            <div><div>${esc(d.title)}</div><div class="muted">${esc(shortDate(d.done_at || d.created_at || ''))}</div></div>
            <button type="button" class="btn sm danger" data-del-done="${esc(d.id)}">移除</button>
          </div>`).join('') : '<div class="empty-box">暂无已做选题记录。</div>'}
        </div>
        <div class="actions"><button type="button" class="btn secondary" id="closeDoneBtn">关闭</button></div>
      `);
      document.getElementById('closeDoneBtn')?.addEventListener('click', closeModal);
      document.getElementById('addDoneForm')?.addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const title = String(new FormData(ev.currentTarget).get('title') || '').trim();
        if (!title) return;
        try {
          await api('/api/studio/done_topics', 'POST', { title });
          openDoneTopicsModal();
        } catch (err) {
          toast(err.message, 'err');
        }
      });
      document.querySelectorAll('[data-del-done]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          try {
            await api(`/api/studio/done_topics/${encodeURIComponent(btn.dataset.delDone)}`, 'DELETE');
            openDoneTopicsModal();
          } catch (err) {
            toast(err.message, 'err');
          }
        });
      });
    } catch (err) {
      openModal(`<h2>已做过记录</h2><div class="banner err">${esc(err.message)}</div><div class="actions"><button type="button" class="btn" id="cDoneErr">关闭</button></div>`);
      document.getElementById('cDoneErr')?.addEventListener('click', closeModal);
    }
  }

  async function favTopic(id, fav) {
    try {
      await api('/api/studio/topics/fav', 'POST', { id, fav: Boolean(fav) });
      await loadAll();
      toast(fav ? '已加入选题库' : '已移出选题库');
    } catch (err) {
      toast(err.message, 'err');
    }
  }

  async function toggleTodo(id) {
    try {
      S.home = await api('/api/studio/home', 'POST', { action: 'toggle', id });
      await renderCurrentRoute();
    } catch (err) {
      toast(err.message, 'err');
    }
  }

  function bindShellEvents() {
    document.querySelectorAll('.rail-slot[data-nav]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const nav = btn.dataset.nav;
        location.hash = `#${nav}`;
      });
    });
    document.getElementById('ipBtn')?.addEventListener('click', () => openIpModal('list'));
    window.addEventListener('hashchange', () => renderCurrentRoute());
    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape') {
        const dlg = document.getElementById('dialog');
        if (dlg && dlg.open) return;
        const drw = document.getElementById('commentDrawer');
        if (drw && !drw.hidden && window.CommentsDrawer) {
          window.CommentsDrawer.close();
        }
      }
    });
  }

  window.App = {
    S,
    C4,
    STAGE_MAP,
    stageLabel,
    esc,
    fmtNum,
    fmtPct,
    fmtDur,
    fmtSigned,
    shortText,
    shortDate,
    makeInitialAvatar,
    renderProbBadge,
    api,
    toast,
    openModal,
    closeModal,
    renderIntentBar,
    renderEagleTabs,
    loadAll,
    loadResearch,
    renderCurrentRoute,
    pollGrab,
    openIpModal,
    openOwnAccountModal,
    openLiveSettingsModal,
    openNoteModal,
    openGoalModal,
    openEditTopicModal,
    openCreateTopicModal,
    openDoneTopicsModal,
    findTopic,
    favTopic,
    toggleTodo,
  };

  document.addEventListener('DOMContentLoaded', async () => {
    initTheme();
    bindShellEvents();
    try {
      await loadAll();
    } catch (err) {
      toast(`初始化失败：${err.message}`, 'err');
    }
  });
})();
