'use strict';
const $=s=>document.querySelector(s);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const number=n=>n==null?'—':Number(n).toLocaleString('zh-CN');
const metricNumber=n=>new Intl.NumberFormat('zh-CN',{notation:'compact',maximumFractionDigits:n>=10000000?0:2}).format(n);
const short=s=>String(s||'').replace(/#[^\s#]+/gu,'').trim();
const date=s=>{if(!s)return '时间未知';const d=new Date(s);return Number.isNaN(d.getTime())?'时间未知':new Intl.DateTimeFormat('zh-CN',{timeZone:'America/Los_Angeles',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}).format(d)};
const publishDate=s=>{const d=new Date(s);return s&&!Number.isNaN(d.getTime())?new Intl.DateTimeFormat('zh-CN',{timeZone:'America/Los_Angeles',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}).format(d):'时间未知'};
const params=new URLSearchParams(location.search);
const W={profile:'legacy',view:'references',state:null,refs:[],total:0,page:1,scope:'matched',q:'',material:'',order:'recent',
  selected:new Set(),reference:null,comparison:null,topic:null,works:null,dirty:false,refresh:null,request:0,
  topicStage:'',seenResult:'',lastReportStatus:'',localOnly:false,monitors:[],monitorInitialized:false,nextReadAt:0,creator:null,hotTrack:'',hotData:null,hotRequest:0,comparisonTab:'creators',weekPeriod:'previous',
  hotMode:'videos',videoTrack:'汽车',trackQueries:{},trackData:null,referenceTab:'overview'};

async function api(action,body,query={}){
  if(body!==undefined)error('');
  const u=new URL('/api/workbench/'+action,location.origin);
  if(body===undefined)for(const [k,v]of Object.entries({profile:W.profile,...query}))u.searchParams.set(k,v);
  let r;try{r=await fetch(u,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})}
  catch{throw new Error('本机服务没有连接，请重新打开热点雷达。')}
  let doc;try{doc=await r.json()}catch{throw new Error('没有读到有效结果，请重新打开软件后再试。')}
  if(!r.ok)throw new Error(doc.error||'本次操作没有完成');return doc;
}
function toast(s){$('#toast').textContent=s;$('#toast').hidden=false;clearTimeout(toast.timer);toast.timer=setTimeout(()=>$('#toast').hidden=true,4500)}
function error(s){$('#pageError').textContent=s;$('#pageError').hidden=!s}
function safeUrl(value){try{const u=new URL(value);return u.protocol==='https:'&&!u.username&&!u.password?u.href:''}catch{return ''}}
function link(url,label){const target=safeUrl(url);return target?`<a href="${esc(target)}" target="_blank" rel="noreferrer">${esc(label)}</a>`:esc(label)}
function changed(){W.dirty=true;const el=$('#saveState');if(el)el.textContent='有未保存修改'}
function bindDirty(root){root.querySelectorAll('input,textarea,select').forEach(el=>el.addEventListener('input',changed))}
function mayLeave(){return !W.dirty||confirm('还有未保存的修改，确定离开吗？')}
function title(main,desc,actions=''){$('#pageTitle').textContent=main;$('#pageDescription').textContent=desc;$('#headerActions').innerHTML=actions}
function viewChanged(){W.dirty=false;error('');if(W.view!=='references')document.body.classList.remove('board-overview','board-detail');document.querySelectorAll('[data-view]').forEach(b=>b.classList.toggle('active',b.dataset.view===W.view))}
function stateChrome(){
  const s=W.state;if(!s)return;
  document.body.classList.toggle('latest-only',!!s.latest?.enabled);
  if(s.latest?.enabled){document.querySelectorAll('[data-scope=auto],#discoveryForm button.primary').forEach(b=>{b.disabled=true;b.title='当前只保留每位博主最新一条，关键词搜索已暂停'})}

  $('#workspaceName').textContent=s.profile.name+' · 抖音';
  $('#topicCount').textContent=s.topics.filter(t=>!['reviewed','parked'].includes(t.stage)).length||'';
  const a=s.account;$('#accountLine').textContent=s.collector?.status==='failed'?('上次关键词搜索未完成：'+(s.collector.code==='TIMEOUT'?'读取超时，可以稍后再试。':s.collector.message||'可以稍后再试。')):(a.status==='ready'?'抖音登录记录已保存':a.message||'抖音账号需要检查');
  $('#jobStatus').hidden=!s.job.name;$('#jobStatus').textContent=s.job.name?s.job.name+'进行中，完成后会更新结果。':'';
  document.querySelectorAll('[data-job]').forEach(b=>b.disabled=!!s.job.name||b.dataset.pending==='1'||b.id==='compareSelected'&&W.selected.size<2||b.id==='transcribeReference'&&!!W.reference?.transcript?.trim());
}
async function loadState(){W.state=await api('state');W.selected=new Set(W.state.selected_ids);stateChrome()}
async function switchView(view){if(!mayLeave())return;$('.sidebar-more').open=false;W.view=view;viewChanged();if(view==='references')await renderReferences();if(view==='hotspots')await renderHotspots();if(view==='comparisons')await renderComparisons();if(view==='topics')await renderTopics();if(view==='profile')renderProfile()}

async function renderHotspots(){
  const version=++W.hotRequest;
  title('热点','选赛道，看今天的热点',W.hotMode==='board'?'<button id="refreshHot" class="primary" data-job>更新总榜</button>':'');
  $('#content').innerHTML=`<div class="page-scroll hot-page"><div class="hot-tabs" role="group" aria-label="热点内容"><button type="button" data-hot-mode="videos" class="${W.hotMode==='videos'?'active':''}">赛道作品</button><button type="button" data-hot-mode="board" class="${W.hotMode==='board'?'active':''}">抖音总榜</button></div><section class="hot-panel" id="hotPanel"><div class="empty">正在读取…</div></section></div>`;
  document.querySelectorAll('[data-hot-mode]').forEach(b=>b.onclick=()=>{W.hotMode=b.dataset.hotMode;renderHotspots().catch(e=>error(e.message))});
  if(W.hotMode==='videos'){await renderTrackVideos(version);return}
  $('#refreshHot').onclick=async()=>{try{await startJob('hot-refresh',{});if(!W.state.job.name&&W.view==='hotspots')await renderHotspots()}catch(e){error(e.message)}};
  stateChrome();
  let response;
  try{response=await fetch('/api/hot?platform=douyin')}catch{throw new Error('本机服务没有连接，请重新打开热点雷达。')}
  if(!response.ok)throw new Error('热点读取失败，请稍后再试。');
  const doc=await response.json();if(W.view!=='hotspots'||version!==W.hotRequest)return;
  W.hotData=doc;
  if(W.hotTrack&&!doc.tracks.includes(W.hotTrack)&&W.hotTrack!=='未分类')W.hotTrack='';
  $('#hotPanel').innerHTML=`<div class="hot-layout"><section class="hot-controls"><h2>选择赛道</h2><p>从抖音公开总榜筛选热点。</p><label for="hotTrack">我想看</label><select id="hotTrack"><option value="">全部赛道（${number(doc.counts.all)}）</option>${[...doc.tracks,'未分类'].map(t=>`<option value="${esc(t)}">${esc(t)}（${number(doc.counts.tracks[t]||0)}）</option>`).join('')}</select><p class="hot-note">赛道由模型分类，不能代表该赛道的完整榜单。</p></section><section class="hot-results"><div class="hot-toolbar"><div><h2>抖音总榜</h2><p>抖音公开热榜 · ${esc(doc.day)}（本地时间）</p></div></div><div id="hotList"></div></section></div>`;
  $('#hotTrack').value=W.hotTrack;$('#hotTrack').onchange=e=>{W.hotTrack=e.target.value;drawHotList()};drawHotList();
}
async function renderTrackVideos(version){
  const track=W.videoTrack,doc=await api('track-videos',undefined,{track});
  if(W.view!=='hotspots'||W.hotMode!=='videos'||version!==W.hotRequest||track!==W.videoTrack)return;
  W.trackData=doc;
  const suggestion=track==='汽车'?(W.state.profile.keywords.find(k=>k.includes('车'))||track):track;
  const query=W.trackQueries[track]??doc.search?.query??suggestion;
  $('#hotPanel').innerHTML=`<div class="hot-layout"><section class="hot-controls"><h2>找赛道作品</h2><p>选一个方向，再输入关键词。</p><form class="track-search" id="trackSearchForm"><div><label for="videoTrack">选择赛道</label><select id="videoTrack">${doc.tracks.map(t=>`<option value="${esc(t)}" ${t===track?'selected':''}>${esc(t)}</option>`).join('')}</select></div><div class="track-query"><label for="trackQuery">搜索关键词</label><input id="trackQuery" maxlength="60" required value="${esc(query)}" placeholder="例如：新能源选车"></div><button class="primary" id="searchTrack" data-job>找热门作品</button></form><p class="hot-note">结果是近 7 天搜索到的作品样本，按点赞排序；不是官方赛道榜。</p><div class="track-status" id="trackStatus"></div></section><section class="hot-results"><div class="hot-toolbar"><div><h2>热门作品</h2><p>选一条作品查看，或直接写成选题。</p></div></div><div id="trackList"></div></section></div>`;
  $('#videoTrack').onchange=e=>{W.videoTrack=e.target.value;renderHotspots().catch(err=>error(err.message))};
  $('#trackQuery').oninput=e=>{W.trackQueries[track]=e.target.value};
  $('#trackSearchForm').onsubmit=async e=>{e.preventDefault();try{W.trackQueries[track]=$('#trackQuery').value.trim();await startJob('track-search',{track,query:W.trackQueries[track]});if(!W.state.job.name&&W.view==='hotspots'&&W.hotMode==='videos')await renderHotspots()}catch(err){error(err.message)}};
  drawTrackVideos();updateTrackCooldown();stateChrome();
}
function updateTrackCooldown(){
  const button=$('#searchTrack'),status=$('#trackStatus');if(!button||!status||!W.trackData)return;
  if(W.state?.latest?.enabled){button.disabled=true;button.dataset.pending='1';status.textContent='当前只保留每位博主最新一条，赛道作品搜索已暂停。';return}
  const doc=W.trackData,run=doc.search,minutes=Math.max(0,Math.ceil(((doc.next_read_at||0)-Date.now()/1000)/60));
  button.dataset.pending=['queued','running'].includes(run?.status)?'1':'0';
  button.textContent=run?.status==='queued'?'等待后台读取':run?.status==='running'?'正在读取':'找热门作品';
  const parts=[];
  if(run?.status==='failed')parts.push(`<span class="track-warning">${esc(run.message)}</span>`);
  if(run?.status==='running')parts.push('<span>正在读取，完成后会更新结果。</span>');
  if(run?.status==='queued')parts.push('<span>已加入后台等待。电脑需保持唤醒并联网；前面有任务时会依次处理。</span><button type="button" id="cancelTrack">取消等待</button>');
  if(run?.status==='cancelled')parts.push(`<span>${esc(run.message)}</span>`);
  if(run?.status==='done')parts.push(`<span>${esc(run.message)}。</span>`);
  if(minutes)parts.push(`<span>为保持读取间隔，最早约 ${minutes} 分钟后可读取。${!run||run.status!=='queued'?doc.scheduler_enabled?'点击可先加入等待。':'请稍后再试。':''}</span>`);
  status.innerHTML=parts.join('');
  const cancel=$('#cancelTrack');if(cancel)cancel.onclick=async()=>{try{await api('track-cancel',{profile_id:W.profile,track:W.videoTrack});await renderHotspots();toast('已取消等待。')}catch(e){error(e.message)}};
}
function drawTrackVideos(){
  const doc=W.trackData,run=doc.search,target=$('#trackList');if(!target)return;
  if(!run?.last_success_at){
    const content=W.state?.latest?.enabled?['赛道作品搜索已暂停','当前只跟踪博主最新视频；已保存的资料在「寻找爆款」中查看。']:run?.status==='queued'?['已安排查找','达到读取间隔后，后台会按顺序处理。']:run?.status==='running'?['正在寻找作品','完成后会显示在这里。']:run?.status==='failed'?['这次没有读到作品','请根据上方提示稍后再试。']:['先找这个赛道的作品','选好赛道和关键词，点击“找热门作品”。'];
    target.innerHTML=`<div class="hot-empty"><h3>${esc(content[0])}</h3><p>${esc(content[1])}</p></div>`;return;
  }
  const caption=`上次成功读取：${date(run.last_success_at)}（本地时间） · 搜索词：${run.last_success_query}`;
  if(!doc.items.length){target.innerHTML=`<div class="track-list-caption">${esc(caption)}</div><div class="hot-empty"><h3>这次没有可确认近 7 天发布的作品</h3><p>可以换个关键词，达到读取间隔后再试。</p></div>`;return}
  target.innerHTML=`<div class="track-list-caption">${esc(caption)} · ${number(doc.items.length)} 条</div><div class="track-video-list">${doc.items.map((v,i)=>`<article class="track-video"><span class="hot-rank ${i<3?'top':''}">${i+1}</span><div class="track-video-main"><strong>${esc(short(v.desc)||'无标题作品')}</strong><p>${esc(v.author||'作者未知')} · 发布 ${esc(publishDate(v.published_at))}（本地时间）</p><div class="track-metrics"><span>点赞 <b>${number(v.likes)}</b></span><span>评论 <b>${number(v.comments)}</b></span><span>播放 <b>${number(v.views)}</b></span></div></div><div class="track-video-actions"><button type="button" data-track-reference="${esc(v.id)}">查看参考</button><button type="button" data-track-topic="${esc(v.id)}">写选题</button></div></article>`).join('')}</div>`;
  target.querySelectorAll('[data-track-reference]').forEach(b=>b.onclick=()=>openTrackVideo(b.dataset.trackReference,false).catch(e=>error(e.message)));
  target.querySelectorAll('[data-track-topic]').forEach(b=>b.onclick=()=>openTrackVideo(b.dataset.trackTopic,true).catch(e=>error(e.message)));
}
async function openTrackVideo(id,asTopic){
  if(!mayLeave())return;
  const ref=await api('track-reference',{profile_id:W.profile,track:W.videoTrack,id});
  W.dirty=false;
  if(asTopic){
    W.topic={id:null,stage:'draft',document:{title:'',angle:'',audience:'',reason:'',opening:'',outline:[],materials:[],validation:'',risks:''},creator_notes:'',work_id:'',published_url:'',actual_changes:'',result_notes:'',source_ids:[ref.id],sources:[ref]};
    W.view='topics';viewChanged();renderTopics();await drawTopicEditor();
    $('#topicTitle').placeholder='写下自己的选题，参考：'+short(ref.desc).slice(0,60);$('#topicTitle').focus();
  }else{
    W.view='references';W.creator=null;W.scope='library';W.q=id;W.material='';W.page=1;W.reference={id};
    viewChanged();await renderReferences();
  }
}
function drawHotList(){
  const doc=W.hotData,items=doc.items.filter(x=>!W.hotTrack||x.track===W.hotTrack),pending=doc.counts.tracks['未分类']||0;
  const container=$('#hotList');if(!container)return;
  if(!doc.items.length){container.innerHTML='<div class="hot-empty"><h3>还没有今天的热点</h3><p>点击右上角“更新热点”，读取抖音公开热榜。</p></div>';return}
  if(!items.length){container.innerHTML=`<div class="hot-empty"><h3>这个赛道暂时没有已分类的热点</h3><p>${pending?`还有 ${number(pending)} 条热点等待分类，可以先查看“未分类”。`:'抖音总榜收录有限，可以换个赛道或稍后更新。'}</p><p>想看更细的赛道热点，也可以去 <a href="https://douhot.douyin.com/" target="_blank" rel="noreferrer">抖音热点宝 ↗</a>，需要抖音登录。</p></div>`}
  else container.innerHTML=`<div class="hot-list-heading"><span>${W.hotTrack?esc(W.hotTrack):'全部赛道'} · ${number(items.length)} 条</span><span>热度来自抖音</span></div><div class="hot-list">${items.map((item,i)=>`<article class="hot-row"><span class="hot-rank ${item.rank<=3?'top':''}">${number(item.rank)}</span><div class="hot-word"><strong>${esc(item.word)}</strong><span>抖音总榜 · ${esc(item.track||'未分类')} · ${esc(doc.day)}（本地时间）</span></div><div class="hot-value"><span>热度</span><strong>${number(item.hot_value)}</strong></div><div class="hot-actions"><button type="button" data-hot-reference="${i}">找视频</button><button type="button" data-hot-save="${i}">存入选题库</button></div></article>`).join('')}</div>`;
  if(pending)container.insertAdjacentHTML('beforeend',`<div class="hot-pending"><span>${number(pending)} 条热点尚未完成赛道分类。</span><button type="button" id="classifyHot" data-job>重新分类</button></div>`);
  const classify=$('#classifyHot');if(classify)classify.onclick=async()=>{try{await startJob('hot-classify',{});if(!W.state.job.name&&W.view==='hotspots')await renderHotspots()}catch(e){error(e.message)}};
  container.querySelectorAll('[data-hot-reference]').forEach(b=>b.onclick=async()=>{if(!mayLeave())return;const word=items[Number(b.dataset.hotReference)].word;W.view='references';W.creator=null;viewChanged();await renderReferences();$('#keywordSearch').open=true;$('#discoveryQuery').value=word;$('#discoveryQuery').oninput()});
  container.querySelectorAll('[data-hot-save]').forEach(b=>b.onclick=async()=>{const item=items[Number(b.dataset.hotSave)],marker=`来源：抖音公开总热榜 · ${doc.day}（本地时间）`;b.disabled=true;try{const existing=W.state.topics.find(t=>t.document.title===item.word&&(t.document.reason||'').startsWith(marker));if(!existing){await api('topic',{profile_id:W.profile,stage:'draft',document:{title:item.word,reason:`${marker} · 排名 ${item.rank} · 热度 ${number(item.hot_value)}`}});await loadState()}b.textContent='已存入选题库';toast(existing?'这条热点已在选题库。':'已存入选题库，可以继续补充自己的想法。')}catch(e){b.disabled=false;error(e.message)}});
  stateChrome();
}

async function renderReferences(){
  title('寻找爆款','发现爆款，拆成你的选题','<button id="refreshReferences">刷新资料</button>');
  $('#refreshReferences').onclick=async()=>{try{await loadState();await loadMonitors();await loadCollection();await loadRefs();if(W.reference)await openReference(W.reference.id,true)}catch(e){error(e.message)}};
  $('#content').innerHTML=`<section class="monitor-panel" aria-label="跟踪博主"><div class="monitor-heading"><div><h2>关注的博主</h2><p class="meta" id="monitorHint">正在读取关注的博主…</p></div></div><div class="monitor-strip"><div id="monitorList" class="monitor-list"></div><button id="showMonitorForm" class="creator-add" type="button"><span aria-hidden="true">＋</span><strong>添加博主</strong></button></div><form id="monitorForm" class="monitor-form" hidden><input id="monitorUrl" aria-label="抖音博主主页链接" placeholder="粘贴抖音博主的主页链接或分享文案" required><button class="primary">保存博主</button><button type="button" id="cancelMonitor">取消</button></form><div id="monitorDetails"></div></section>
    <div class="videos-heading"><div><h2>作品拆解</h2><p class="meta">左边选视频，右边看数据、逐字稿和汽车评论问题。</p></div><div class="selection-bar"><span class="selection-count" id="selectionCount"></span><button id="showSelected" type="button">查看已选</button><button class="primary" id="compareSelected" data-job>对照拆解</button></div></div>
    <div class="reference-workspace"><section class="list-panel reference-library" aria-label="参考视频列表"><div class="list-heading"><div><strong>参考视频</strong><span id="referenceTotal">读取中…</span></div><button class="text" id="clearSelection" hidden>清空已选</button></div><div class="library-tools"><div class="scope-tabs quick-scopes" role="group" aria-label="选择来源"><button type="button" data-scope="tracked">关注博主</button><button type="button" data-scope="auto">自动搜索</button></div><p id="autoStatus" class="meta" hidden></p><input id="localQuery" aria-label="筛选当前视频列表" placeholder="搜索已有视频" value="${esc(W.q)}"><details class="reference-filters"><summary>筛选视频</summary><div class="scope-tabs" role="group" aria-label="选择视频范围"><button type="button" data-scope="matched">已有参考</button><button type="button" data-scope="library">参考库</button><button type="button" data-scope="all">全部视频</button></div><div class="filter-selects"><select id="material" aria-label="材料完整度"><option value="">全部材料</option><option value="transcript">有逐字稿</option></select><select id="order" aria-label="作品排序"><option value="ratio">超过本号平常最多</option><option value="recent">最近收录</option><option value="likes">点赞从高到低</option></select></div></details><details class="search-fold" id="keywordSearch"><summary>按关键词找视频</summary><form class="search-bar" id="discoveryForm"><input id="discoveryQuery" aria-label="去抖音搜索关键词" value="${esc(W.state.profile.keywords[0]||'汽车')}" maxlength="60"><button class="primary" data-job>去抖音找参考</button><a class="button-link" id="openDouyinSearch" target="_blank" rel="noreferrer">打开抖音搜索 ↗</a><button type="button" id="showCreators">创作方向</button></form></details></div><div class="list-body" id="referenceList"></div><div class="pagination" id="refPages"></div></section><article class="reference-center approved-detail" id="referenceDetail" aria-label="视频内容与拆解"><div class="studio-empty">正在读取视频资料…</div></article><aside class="reference-side" id="referenceInsights" aria-label="评论与延伸选题"><div class="studio-empty">正在读取评论和选题…</div></aside></div>`;
  await loadMonitors();
  const progress=document.createElement('section');progress.className='collection-progress';progress.id='collectionProgress';$('#content').prepend(progress);await loadCollection();
  if(!W.monitorInitialized){if(W.monitors.some(c=>Number(c.video_count)>0)){W.scope='tracked';W.order='ratio'}W.monitorInitialized=true}
  $('#material').value=W.material;$('#order').value=W.order;updateScopeControls();
  $('#showMonitorForm').onclick=()=>{$('#monitorForm').hidden=false;$('#monitorUrl').focus()};
  $('#cancelMonitor').onclick=()=>{$('#monitorForm').hidden=true};
  $('#monitorForm').onsubmit=async e=>{e.preventDefault();try{const c=await api('monitor-add',{profile_id:W.profile,url:$('#monitorUrl').value});$('#monitorForm').reset();$('#monitorForm').hidden=true;W.creator=c.id;await loadMonitors();await setScope('tracked',true);await startJob('monitor-scan',{id:c.id})}catch(e){error(e.message)}};
  const updateSearchLink=()=>$('#openDouyinSearch').href='https://www.douyin.com/search/'+encodeURIComponent($('#discoveryQuery').value.trim())+'?type=video';
  $('#discoveryQuery').oninput=updateSearchLink;updateSearchLink();
  $('#discoveryForm').onsubmit=async e=>{e.preventDefault();try{await startJob('search',{query:$('#discoveryQuery').value})}catch(e){error(e.message)}};
  $('#showCreators').onclick=()=>{if(!mayLeave())return;W.view='profile';viewChanged();renderProfile()};
  let typing;$('#localQuery').oninput=e=>{W.q=e.target.value;clearTimeout(typing);typing=setTimeout(()=>{W.page=1;loadRefs().catch(e=>error(e.message))},220)};
  document.querySelectorAll('[data-scope]').forEach(b=>b.onclick=async()=>{if(!mayLeave())return;try{W.dirty=false;if(b.dataset.scope==='tracked')W.creator=null;await setScope(b.dataset.scope);await loadMonitors()}catch(e){error(e.message)}});
  $('#showSelected').onclick=()=>setScope('selected',true).catch(e=>error(e.message));
  for(const id of ['material','order'])$('#'+id).onchange=()=>{W[id]=$('#'+id).value;W.page=1;loadRefs().catch(e=>error(e.message))};
  $('#clearSelection').onclick=async()=>{try{for(const id of [...W.selected])await api('reference',{profile_id:W.profile,id,selected:false});W.selected.clear();await loadRefs();toast('已清空本次选择，参考资料仍保留。')}catch(e){error(e.message)}};
  $('#compareSelected').onclick=()=>createComparison();updateSelection();await loadRefs();stateChrome();
  if(W.reference)await openReference(W.reference.id,true);
  else if(W.refs.length)await openReference(W.refs[0].id,true);
}
async function loadMonitors(){
  const doc=await api('monitors');W.monitors=doc.items;const target=$('#monitorList');if(!target)return;
  W.nextReadAt=doc.next_read_at||0;
  const minutes=Math.max(0,Math.ceil((W.nextReadAt-Date.now()/1000)/60));
  $('#monitorHint').textContent=doc.scheduler_enabled?(doc.pipeline_verified?'自动检查已开启':'自动检查已开启'): '自动检查尚未启用';
  const status=c=>{
    const when=c.last_attempt?new Date(c.last_attempt*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}):'';
    const cooldown=/距离上次抖音读取太近/.test(c.last_error||'');
    let state,detail;
    if(!c.enabled){state='已暂停';detail='暂停后不会自动检查。'}
    else if(c.last_error&&!cooldown){state=c.last_error.includes('不完整')?'部分读取':'读取遇到问题';detail=c.last_error}
    else if(minutes>0){state='等待读取';detail=`下一次最早约 ${minutes} 分钟后可读取；实际检查还要等后台轮到这个博主。`}
    else if(c.last_attempt&&!c.last_error&&(!c.last_complete||c.last_complete<c.last_attempt)){
      state=Date.now()/1000-c.last_attempt<180?'正在读取':'上次读取未完成';detail=state==='正在读取'?'正在等待读取结果，完成后会显示作品。':'可以点击“检查更新”再试一次。';
    }else if(c.last_attempt&&!cooldown){state='已检查';detail='最近检查：'+when+'。'}
    else{state='等待检查';detail='已到可读取时间，等待后台轮到此博主，也可以手动检查。'}
    return {state,detail};
  };
  const placeholder='<svg viewBox="0 0 40 40" aria-hidden="true"><circle cx="20" cy="15" r="6.2"/><path d="M8.5 33c1.3-6.1 5.7-9.5 11.5-9.5s10.2 3.4 11.5 9.5"/></svg>';
  target.innerHTML=W.monitors.map((c,i)=>{
    const name=c.display_name||`待识别博主 ${i+1}`,s=status(c);
    const source=c.avatar_at?`/api/workbench/creator-avatar?profile=${encodeURIComponent(W.profile)}&id=${encodeURIComponent(c.id)}&v=${encodeURIComponent(c.avatar_at)}`:'';
    return `<button type="button" class="creator-tile ${W.creator===c.id?'active':''}" data-creator-card="${esc(c.id)}" aria-label="${esc(name+'，'+s.state)}" title="${esc(s.state)}"><span class="creator-avatar">${source?`<img src="${esc(source)}" alt=""><span class="avatar-fallback" hidden>${placeholder}</span>`:`<span class="avatar-fallback">${placeholder}</span>`}<i class="creator-dot ${!c.enabled?'paused':c.last_error&&!/距离上次抖音读取太近/.test(c.last_error)?'problem':''}"></i></span><strong>${esc(name)}</strong></button>`;
  }).join('')||'<p class="monitor-empty meta">添加博主后，头像和名字会显示在这里。</p>';
  target.querySelectorAll('.creator-avatar img').forEach(img=>img.onerror=()=>{img.hidden=true;img.nextElementSibling.hidden=false});
  target.querySelectorAll('[data-creator-card]').forEach(b=>b.onclick=async()=>{if(!mayLeave())return;try{W.dirty=false;W.creator=b.dataset.creatorCard;W.order='ratio';$('#order').value='ratio';await setScope('tracked',true);await loadMonitors()}catch(e){error(e.message)}});
  const selected=W.monitors.find(c=>c.id===W.creator),detail=$('#monitorDetails');
  if(selected){const s=status(selected),base=selected.benchmark,baseline=base?.median_likes!=null?`本号平常 ${number(base.median_likes)} 赞 · 依据 ${number(base.sample_count)} 条作品`:`样本不足（需要 5 条有点赞数据的作品）`;detail.innerHTML=`<div class="creator-details"><div><strong>${esc(selected.display_name||'等待识别博主')}</strong><span class="meta">${esc(s.state)} · 已读取 ${number(selected.video_count)} 条作品 · ${esc(baseline)}${selected.avatar_at?'':' · 头像等待获取'}</span><span class="meta">${esc(s.detail)}</span></div><div class="actions"><button type="button" data-scan="${esc(selected.id)}" ${!selected.enabled||minutes>0?'disabled':''}>检查更新</button><button type="button" data-enable="${esc(selected.id)}" data-value="${selected.enabled?'0':'1'}">${selected.enabled?'暂停':'继续'}</button>${link(selected.url,'打开主页 ↗')}</div></div>`}else detail.innerHTML='';
  detail.querySelectorAll('[data-scan]').forEach(b=>b.onclick=()=>startJob('monitor-scan',{id:b.dataset.scan}).catch(e=>error(e.message)));
  detail.querySelectorAll('[data-enable]').forEach(b=>b.onclick=async()=>{try{await api('monitor-enabled',{profile_id:W.profile,id:b.dataset.enable,enabled:b.dataset.value==='1'});await loadMonitors()}catch(e){error(e.message)}});
}
function updateScopeControls(){
  document.querySelectorAll('[data-scope]').forEach(b=>{const active=b.dataset.scope===W.scope;b.classList.toggle('active',active);b.setAttribute('aria-pressed',String(active))});
  const selected=$('#showSelected');if(selected){selected.classList.toggle('active',W.scope==='selected');selected.setAttribute('aria-pressed',String(W.scope==='selected'))}
  const clear=$('#clearSelection');if(clear)clear.hidden=W.scope!=='selected'||!W.selected.size;
}
async function setScope(scope,resetFilters=false){
  if(!mayLeave())return;
  W.dirty=false;W.reference=null;W.scope=scope;W.page=1;
  if(scope!=='tracked')W.creator=null;
  if(resetFilters){W.q='';W.material='';$('#localQuery').value='';$('#material').value=''}
  updateScopeControls();await loadRefs();if(scope!=='tracked')await loadMonitors();
}
function updateSelection(){
  const el=$('#selectionCount');if(el)el.textContent=`对照清单 ${W.selected.size}/10 条 · 来自所有列表`;
  const view=$('#showSelected');if(view){view.textContent=`查看已选 ${W.selected.size} 条`;view.disabled=!W.selected.size}
  const b=$('#compareSelected');if(b)b.disabled=W.selected.size<2||!!W.state?.job.name;
  const toggle=$('#toggleCurrent');if(toggle&&W.reference)toggle.textContent=W.selected.has(W.reference.id)?'从本次对照移除':'选入本次对照';
  updateScopeControls();
}
async function loadRefs(){
  const version=++W.request,doc=await api('references',undefined,{q:W.q,scope:W.scope,material:W.material,page:W.page,order:W.order,creator:W.scope==='tracked'?(W.creator||''):''});
  if(version!==W.request||W.view!=='references')return;
  W.refs=doc.items;W.total=doc.total;W.autoStatus=doc.auto_status;W.selected=new Set(doc.selected_ids);drawRefs();updateSelection();
  if(W.reference&&!W.refs.some(v=>v.id===W.reference.id)&&!W.dirty){
    W.reference=null;$('#referenceDetail').innerHTML='<div class="studio-empty"><h2>选择一条视频</h2><p>点左边的视频，在这里查看数据和内容拆解。</p></div>';$('#referenceInsights').innerHTML='<div class="studio-empty"><h2>评论与选题</h2><p>选择视频后显示。</p></div>';
  }
  if(!W.reference&&!W.refs.length&&!W.dirty){
    $('#referenceDetail').innerHTML=W.scope==='tracked'?'<div class="studio-empty"><h2>这里会显示视频拆解</h2><p>博主读取到作品后，点左边的视频查看。</p></div>':'<div class="studio-empty"><h2>选择一条视频</h2><p>点左边的视频，在这里查看数据和内容拆解。</p></div>';$('#referenceInsights').innerHTML='<div class="studio-empty"><h2>评论与选题</h2><p>选择视频后显示。</p></div>';
  }
  if(!W.reference&&W.refs.length&&!W.dirty)await openReference(W.refs[0].id,true);
}
function drawRefs(){
  const label={tracked:'关注博主的作品',auto:'自动搜索结果',matched:'已有参考',library:'参考库',all:'全部视频',selected:'已选清单'}[W.scope]||'视频';
  const creator=W.monitors.find(c=>c.id===W.creator), auto=$('#autoStatus'), status=W.autoStatus;
  if(auto){auto.hidden=W.scope!=='auto';if(W.scope==='auto'&&status){auto.textContent=!status.enabled?'自动搜索已暂停。':!status.total_words?'等待今天的搜索任务开始。':`待搜索 ${number(status.queued_words)} 个词 · 待核实作者 ${number(status.waiting_videos)} 条${status.failed_words?' · 未完成 '+number(status.failed_words)+' 个词':''}`}}
  $('#referenceTotal').textContent=`${creator&&W.scope==='tracked'?(creator.display_name||'该博主')+'的作品':label} · ${W.total} 条`;
  const empty=W.scope==='tracked'&&!W.q&&!W.material?'<div class="empty"><strong>还没有读取到博主作品</strong><p>请查看上方状态，或先看已有参考。</p><button id="seeExistingRefs">查看已有参考</button></div>':W.scope==='selected'?'<div class="empty">对照清单还是空的。勾选视频后，会保留在这里。</div>':W.scope==='auto'?'<div class="empty"><strong>还没有自动搜索结果</strong><p>后台开始搜索后，结果会显示在这里。作者样本不足时会先等待核实。</p></div>':'<div class="empty">没有符合条件的视频。可以换一个范围或搜索词。</div>';
  $('#referenceList').innerHTML=W.refs.map(v=>`<div class="reference-row ${W.reference?.id===v.id?'active':''}"><input type="checkbox" data-select="${esc(v.id)}" aria-label="选入对照：${esc(short(v.desc))}" ${W.selected.has(v.id)?'checked':''}><button class="row-open" data-reference="${esc(v.id)}"><span class="row-title">${esc(short(v.desc)||v.vehicle_context||'汽车视频')}</span><span class="row-meta">${esc(v.author||'作者未知')}</span><span class="row-metrics"><span>赞 <b>${number(v.likes)}</b></span><span>评论 <b>${number(v.comments)}</b></span><span>播放 <b>${number(v.views)}</b></span></span><span class="material-tag">${v.benchmark?.ratio!=null?`本号 ${esc(v.benchmark.ratio)} 倍`:(v.status==='baseline_pending'?(v.benchmark?.status==='failed'?'作者样本读取未完成':v.benchmark?.status==='done'?'作者样本不足':v.benchmark?'等待作者样本':'作者身份未取得'):v.benchmark?'本号样本不足':'作者身份待核对')} · ${esc(({related:'领域相关',review:'待确认',irrelevant:'领域无关'})[v.relevance.status])}</span><span class="material-tag ${v.transcript_length?'complete':''}">${esc(v.material_level)}${v.role!=='unassigned'?' · '+esc(W.state.roles[v.role]):''}</span></button></div>`).join('')||empty;
  if($('#seeExistingRefs'))$('#seeExistingRefs').onclick=()=>setScope('matched',true).catch(e=>error(e.message));
  document.querySelectorAll('[data-reference]').forEach(b=>b.onclick=()=>openReference(b.dataset.reference).catch(e=>error(e.message)));
  document.querySelectorAll('[data-select]').forEach(b=>b.onchange=async()=>{try{await api('reference',{profile_id:W.profile,id:b.dataset.select,selected:b.checked});b.checked?W.selected.add(b.dataset.select):W.selected.delete(b.dataset.select);updateSelection();if(W.scope==='selected')await loadRefs()}catch(e){b.checked=!b.checked;error(e.message)}});
  const pages=Math.max(1,Math.ceil(W.total/30));$('#refPages').innerHTML=`<button id="prevPage" ${W.page<=1?'disabled':''}>上一页</button><span class="meta">${W.page} / ${pages} 页</span><button id="nextPage" ${W.page>=pages?'disabled':''}>下一页</button>`;
  $('#prevPage').onclick=()=>{W.page--;loadRefs().catch(e=>error(e.message))};$('#nextPage').onclick=()=>{W.page++;loadRefs().catch(e=>error(e.message))};
}
function analysisHtml(a,v){
  if(!a)return '';
  const structures=Array.isArray(a.structure)?a.structure:[],takeaways=Array.isArray(a.takeaways)?a.takeaways:[],avoid=Array.isArray(a.avoid_copying)?a.avoid_copying:[],ideas=Array.isArray(a.adapted_topics)?a.adapted_topics:[];
  return `<section class="analysis-block"><div class="section-heading"><h2>这条值得借鉴什么</h2><span class="meta">基于已获取的文字，建议需要你判断</span></div><p class="analysis-summary">${esc(a.summary||'')}</p><div class="analysis-section"><h3>内容结构</h3><p><b>开头：</b>${esc(a.hook||'未获取')}</p><ol class="plain-list">${structures.map(s=>`<li>${esc(s)}</li>`).join('')}</ol></div><div class="analysis-section"><h3>可以怎么用</h3>${takeaways.map(t=>`<div class="finding"><strong>${esc(t.point||'')}</strong><blockquote class="quote">${esc(t.evidence||'')}</blockquote><p>${esc(t.application||'')}</p></div>`).join('')}</div><details class="disclosure"><summary>哪些地方不建议照搬</summary>${avoid.map(t=>`<p><b>${esc(t.point||'')}：</b>${esc(t.reason||'')} ${esc(t.alternative||'')}</p>`).join('')}</details><div class="analysis-section"><h3>可以发展成我的选题</h3>${ideas.map((t,i)=>`<div class="idea-row"><div><strong>${esc(t.title||'')}</strong><p class="meta">${esc(t.opening||'')}</p></div><button data-save-idea="${i}" ${v.saved_ideas?.[String(i)]?'disabled':''}>${v.saved_ideas?.[String(i)]?'已存入选题库':'存入选题库'}</button></div>`).join('')}</div><p class="meta">${esc(a.gaps||'')} 画面和剪辑没有经过视频画面分析。</p></section>`;
}
function referenceEvidenceHtml(v){
  const e=v.evidence||{},report=e.report,waiting=['queued','running'].includes(e.status);
  const labels={queued:'等待下一次读取',running:'正在补齐资料',done:'资料已整理',partial:'部分资料已整理',failed:'读取未完成'};
  let hint=e.error||'读取这条视频的数据、逐字稿和评论，再整理值得借鉴的地方。';
  if(e.status==='queued'){
    hint='已排队；后台会按原有读取间隔继续处理。电脑需保持唤醒并联网。';
    if(['NEED_LOGIN','PLATFORM_BLOCKED','RATE_LIMITED'].includes(W.state.account.status))hint=W.state.account.message||'抖音账号需要处理后才能继续。';
  }
  if(e.status==='running')hint='正在读取页面和整理材料，转写可能需要一些时间。';
  const comments=e.comments||[];
  const commentLabel=e.comments_status==='sample'?`已读到 ${comments.length} 条`:(e.comments_status==='empty'?'本次未见评论':'未获取');
  const evidenceParts=`<div class="evidence-parts"><div><span>逐字稿</span><strong>${v.transcript_length?`已保存 ${number(v.transcript_length)} 字`:'未获取'}</strong></div><div><span>评论内容</span><strong>${esc(commentLabel)}</strong></div><div><span>播放量</span><strong>${v.views==null?'平台未提供':number(v.views)}</strong></div></div>`;
  const quote=(s,label)=>`<blockquote class="quote">${esc(s)}<div class="meta">${esc(label)}</div></blockquote>`;
  const reportHtml=report?`<section class="evidence-report"><div class="section-heading"><h2>这条有什么值得借鉴</h2><span class="meta">分析建议 · ${date(e.report_at)}</span></div><p class="analysis-summary">${esc(report.summary)}</p>${report.structure.length?`<div class="analysis-section"><h3>内容结构</h3>${report.structure.map(s=>`<div class="finding"><strong>${esc(s.part)}</strong>${quote(s.quote,'逐字稿原句')}</div>`).join('')}</div>`:''}${report.audience_questions.length?`<div class="analysis-section"><h3>观众在关心什么</h3>${report.audience_questions.map(s=>`<div class="finding"><strong>${esc(s.point)}</strong>${quote(s.quote,'评论原句')}</div>`).join('')}</div>`:''}${report.takeaways.length?`<div class="analysis-section"><h3>可以怎么用</h3>${report.takeaways.map(s=>`<div class="finding"><strong>${esc(s.point)}</strong>${quote(s.quote,({title:'标题原文',transcript:'逐字稿原句',comment:'评论原句'})[s.source]||'原文')}<p>${esc(s.how)}</p></div>`).join('')}</div>`:''}${report.topics.length?`<div class="analysis-section"><h3>可以发展成我的选题</h3>${report.topics.map((t,i)=>`<div class="idea-row"><div><strong>${esc(t.title)}</strong><p class="meta">${esc(t.angle)}</p></div><button data-save-evidence-idea="${i}" ${e.saved_ideas?.[String(i)]?'disabled':''}>${e.saved_ideas?.[String(i)]?'已存入选题库':'存入选题库'}</button></div>`).join('')}</div>`:''}<p class="meta">${esc(report.limitations)} 视频画面和剪辑未分析。</p></section>`:'';
  return `<section class="evidence-card"><div class="section-heading"><div><h2>参考资料</h2><span class="meta">${esc(labels[e.status]||'还未补齐')}</span></div><button class="primary" id="completeEvidence" ${waiting?'disabled':''}>${waiting?'已加入处理':e.status?'重新补齐':'补齐这条资料'}</button></div><p class="meta">${esc(hint)}</p>${evidenceParts}</section>${reportHtml}`;
}
function referenceCommentsHtml(v){
  const e=v.evidence||{},comments=e.comments||[];
  const cards=items=>items.map(c=>`<article class="comment-item"><p>${esc(c.text)}</p><span class="meta">点赞 ${number(c.likes)} · 回复 ${number(c.replies)}</span></article>`).join('');
  if(comments.length)return `<section class="detail-section"><div class="detail-section-heading"><div><h2>评论区在说什么</h2><p>本次读到 ${number(comments.length)} 条评论 · ${date(e.comments_at)}</p></div></div><p class="meta">这是本次读取的部分评论，不代表全部观众。</p><div class="comment-list">${cards(comments.slice(0,3))}</div>${comments.length>3?`<details class="more-comments"><summary>查看其余 ${number(comments.length-3)} 条评论</summary><div class="comment-list">${cards(comments.slice(3))}</div></details>`:''}</section>`;
  const hint=e.comments_status==='empty'?'本次读取没有看到评论。':'还没有读到评论内容。可以点中间的“重新读取这条资料”。';
  return `<section class="detail-section"><h2>评论区在说什么</h2><div class="detail-empty"><strong>暂无评论内容</strong><p>${esc(hint)}</p></div></section>`;
}
function studioStructure(v){
  const report=v.evidence?.report,parts=Array.isArray(report?.structure)?report.structure:[],takeaways=Array.isArray(report?.takeaways)?report.takeaways:[];
  if(!report){const hint=v.relevance?.status==='review'&&v.transcript_length?'逐字稿已保存。先确认上方的领域相关性；点“相关”后，后台继续拆解。':v.relevance?.status==='irrelevant'?'这条已标为不相关，保留资料并跳过拆解。':v.transcript_length?'逐字稿已保存，后台会继续整理内容结构。':'正在等待逐字稿，取得后继续拆解。';return `<section class="studio-card studio-structure"><div class="studio-title"><h2>内容结构</h2><span>这条视频怎么讲</span></div><div class="studio-placeholder">${esc(hint)}</div></section>`;}
  return `<section class="studio-card studio-structure"><div class="studio-title"><h2>内容结构</h2><span>整理于 ${esc(date(v.evidence?.report_at))}</span></div><p class="studio-summary">${esc(report.summary)}</p><p class="meta">拆解基于整理时的资料；修改逐字稿后可重新补齐。</p>${parts.length?`<ol class="studio-parts">${parts.map((s,i)=>`<li><span>${i+1}</span><div><strong>${esc(s.part)}</strong><p>${esc(s.quote)}</p></div></li>`).join('')}</ol>`:'<p class="meta">现有材料不足以整理结构。</p>'}</section>${takeaways.length?`<section class="studio-card studio-takeaways"><div class="studio-title"><h2>值得借鉴</h2><span>可以怎么用</span></div>${takeaways.map(s=>`<div class="studio-takeaway"><strong>${esc(s.point)}</strong><p>${esc(s.how)}</p><details><summary>看原句</summary><blockquote class="quote">${esc(s.quote)}<div class="meta">${esc(({title:'标题原文',transcript:'逐字稿原句',comment:'评论原句'})[s.source]||'原文')}</div></blockquote></details></div>`).join('')}</section>`:''}`;
}
function studioIdeas(v){
  const e=v.evidence||{},report=e.report,ideas=Array.isArray(report?.topics)?report.topics:[];
  return `<section class="studio-card studio-ideas"><div class="studio-title"><h2>延伸选题</h2><span>适合自己再保存</span></div>${ideas.length?ideas.map((t,i)=>`<div class="studio-idea"><strong>${esc(t.title)}</strong><p>${esc(t.angle)}</p><button type="button" data-save-evidence-idea="${i}" ${e.saved_ideas?.[String(i)]?'disabled':''}>${e.saved_ideas?.[String(i)]?'已存入选题库':'存入选题库'}</button></div>`).join(''):`<div class="studio-placeholder">${v.relevance?.status==='review'?'先确认领域相关性，再从逐字稿和评论中整理选题。':v.relevance?.status==='irrelevant'?'这条已跳过拆解，可以自己写选题。':'资料取得后，后台会继续整理选题。'}</div>`}<button type="button" class="studio-new-topic" id="newTopicFromReference">自己写一个选题</button>${report?.limitations?`<p class="meta studio-limits">${esc(report.limitations)} 视频画面和剪辑未分析。</p>`:''}</section>`;
}
async function loadCollection(){
  const el=$('#collectionProgress');if(!el)return;
  const c=await api('collection-status');
  el.innerHTML=`<div><strong>视频资料 · 已齐全 ${number(c.complete)} / ${number(c.total)} 条</strong><span>${esc(W.state?.latest?.enabled&&(!W.state.latest.connection?.douyin||!W.state.latest.connection?.xingtu)?'当前资料已保存；后续自动补齐需要连接数据服务。':c.message)}</span></div><div class="actions"><button type="button" id="connectCollection">连接数据服务</button><button type="button" id="retryCollection">重试未完成</button></div>`;
  $('#connectCollection').onclick=()=>openQovia().catch(e=>error(e.message));
  $('#retryCollection').onclick=async()=>{try{await api('collection-retry',{});await loadCollection();toast('未完成的视频已排队，已有资料会保留。')}catch(e){error(e.message)}};
}
async function openReference(id,force=false){
  if(!force&&!mayLeave())return;
  const version=++openReference.version;
  const v=await api('reference',undefined,{id});
  if(version!==openReference.version||W.view!=='references')return;
  const different=W.reference?.id!==v.id;
  W.reference=v;W.dirty=false;drawRefs();
  ApprovedDetail.draw();
  if(different)$('#referenceDetail').scrollTop=0;
  stateChrome();
}
openReference.version=0;

async function startJob(action,body){
  error('');const doc=await api(action,{profile_id:W.profile,...body});if(!doc.ok)throw new Error('当前还有任务正在处理');
  await loadState();updateSelection();
  if(doc.queued){toast(doc.message||'已加入后台等待。');return doc}
  if(W.view==='references'&&!W.state.job.name)await loadMonitors();
  toast(W.state.job.name?doc.name+'已开始':W.state.job.result||doc.name+'已完成');
  clearTimeout(W.refresh);W.refresh=setTimeout(poll,1000);return doc;
}
async function createComparison(ids=null){
  if(!mayLeave())return;
  ids=ids||Board.videos.filter(v=>v.relevance?.status==='related'&&W.selected.has(v.id)).map(v=>v.id);
  if(ids.length<2){toast('请先选择两条领域相关的作品，再做对照。');return;}
  try{const doc=await startJob('compare',{ids,title:W.state.profile.name+' · '+new Date().toLocaleDateString('zh-CN')+' 对照'});W.view='comparisons';W.comparisonTab='reports';W.comparison={id:doc.id};viewChanged();renderComparisons();await openComparison(doc.id,true)}catch(e){error(e.message)}
}
function renderComparisons(){
  title('对照拆解','从博主作品里找可复用的做法');
  $('#content').innerHTML=`<div class="comparison-page page-scroll"><div class="comparison-tabs"><button type="button" data-comparison-tab="creators" class="${W.comparisonTab==='creators'?'active':''}">博主对比</button><button type="button" data-comparison-tab="reports" class="${W.comparisonTab==='reports'?'active':''}">视频拆解报告</button><button type="button" data-comparison-tab="weekly" class="${W.comparisonTab==='weekly'?'active':''}">每周汇总</button></div><div id="comparisonBody"></div></div>`;
  document.querySelectorAll('[data-comparison-tab]').forEach(b=>b.onclick=()=>{if(!mayLeave())return;W.dirty=false;W.comparisonTab=b.dataset.comparisonTab;renderComparisons()});
  if(W.comparisonTab==='creators'){renderCreatorComparison().catch(e=>error(e.message));return}
  if(W.comparisonTab==='weekly'){renderWeekly().catch(e=>error(e.message));return}
  $('#comparisonBody').innerHTML='<div class="comparison-toolbar"><label for="comparisonSelect">已保存的对照</label><select id="comparisonSelect" aria-label="选择对照报告"></select></div><article class="detail-panel comparison-detail" id="comparisonDetail" aria-label="对照拆解内容"><div class="empty"><h2>把同类作品放在一起看</h2><p>在参考视频中选择 2–10 条，再开始对照。</p><button id="backToReferences">选择参考视频</button></div></article>';
  $('#backToReferences').onclick=()=>switchView('references');if(!W.comparison&&W.state.comparisons.length)W.comparison={id:W.state.comparisons[0].id};drawComparisonList();if(W.comparison)openComparison(W.comparison.id,true).catch(e=>error(e.message));
}
async function renderCreatorComparison(){
  if(!await readBoard()||W.view!=='comparisons'||W.comparisonTab!=='creators')return;
  const videos=Board.videos,related=videos.filter(v=>v.relevance?.status==='related'),analysed=videos.filter(v=>v.evidence?.report),transcripts=videos.filter(v=>v.transcript_length),comments=videos.reduce((n,v)=>n+(v.evidence?.comments?.length||0),0),selected=related.filter(v=>W.selected.has(v.id));
  $('#comparisonBody').innerHTML=`<div class="compare-reference-layout"><section class="compare-account-panel"><div class="compare-account-heading"><h2>对标博主 <span>${videos.length}</span></h2><span>每人最新一条 · 可先看资料，再选入对照</span></div><div class="compare-table-wrap"><table class="compare-account-table"><thead><tr><th>选</th><th>对标博主</th><th>最新视频</th><th>播放</th><th>完播率</th><th>点赞</th><th>资料</th></tr></thead><tbody>${videos.map(v=>{const c=W.monitors.find(c=>c.display_name===v.author);return `<tr><td><input type="checkbox" data-compare-pick="${esc(v.id)}" aria-label="选入对照：${esc(v.author)}" ${W.selected.has(v.id)?'checked':''} ${v.relevance?.status==='related'?'':'disabled'}></td><td><span class="compare-author">${boardAvatar(c)}<strong title="${esc(v.author)}">${esc(v.author)}</strong></span></td><td><strong class="compare-video-title" title="${esc(boardTitle(v))}">${esc(boardTitle(v))}</strong><small>${boardTime(v.published_at)} · ${({related:'领域相关',irrelevant:'领域无关',review:'领域待确认'})[v.relevance?.status]||'领域待确认'}</small></td><td>${boardNum(v.views)}</td><td>${v.finish_rate==null?'待补齐':(v.finish_rate*100).toFixed(2)+'%'}</td><td>${boardNum(v.likes)}</td><td><button data-compare-open="${esc(v.id)}">查看</button></td></tr>`}).join('')}</tbody></table></div><div class="compare-start-bar"><span id="comparePicked">已选 ${selected.length} 条领域相关作品</span><button id="compareRun" class="primary" ${selected.length<2?'disabled':''}>▶ 开始对照拆解</button></div></section><aside class="compare-status-panel"><h2>资料进度</h2><div class="compare-status-highlight"><strong>${videos.filter(v=>v.collection?.complete).length} / ${videos.length} 条资料齐全</strong><p>✓ 播放、完播率与互动数据</p><p>✓ 逐字稿 ${transcripts.length} 条</p><p>✓ 评论样本 ${comments} 条</p><p>✓ 已有 AI 拆解 ${analysed.length} 条</p></div><h3>先筛相关，再做对照</h3><p>${related.length} 条与当前创作方向相关。领域无关和待确认的作品，可以看资料，确认相关后再选入。</p><button id="compareReview">查看领域判断</button><details><summary>爆款倍数的口径</summary><p>和作者自己的近期作品中位数比较。目前每人只保留最新一条；样本不足时不显示倍数。</p></details></aside></div>`;
  const sync=()=>{const ids=Board.videos.filter(v=>v.relevance?.status==='related'&&W.selected.has(v.id)).map(v=>v.id);$('#comparePicked').textContent='已选 '+ids.length+' 条领域相关作品';$('#compareRun').disabled=ids.length<2;return ids};
  document.querySelectorAll('[data-compare-pick]').forEach(el=>el.onchange=boardGuard(async()=>{await api('reference',{profile_id:W.profile,id:el.dataset.comparePick,selected:el.checked});el.checked?W.selected.add(el.dataset.comparePick):W.selected.delete(el.dataset.comparePick);sync()}));
  document.querySelectorAll('[data-compare-open]').forEach(el=>el.onclick=boardGuard(async()=>{W.view='references';viewChanged();await openReference(el.dataset.compareOpen,true)}));
  $('#compareRun').onclick=()=>createComparison(sync());
  $('#compareReview').onclick=boardGuard(async()=>{W.view='references';viewChanged();const v=videos.find(v=>v.relevance?.status!=='related')||videos[0];if(v){await openReference(v.id,true);document.querySelector('#referenceDetail [data-tab=analysis]').click()}});
  stateChrome();
}

async function renderWeekly(){
  const which=W.weekPeriod,doc=await api('weekly',undefined,{week:which});if(W.view!=='comparisons'||W.comparisonTab!=='weekly'||which!==W.weekPeriod)return;
  const saved=doc.saved,report=saved?.report,sources=saved?.material?.sources||[];
  $('#comparisonBody').innerHTML=`<div class="weekly-heading"><div><h2>每周汇总</h2><p>${esc(doc.week_start)} 至 ${esc(doc.week_end)} · ${number(doc.source_count)} 条作品 · ${number(doc.observation_count)} 条分析</p></div><div class="actions"><button type="button" data-week="current" class="${which==='current'?'active':''}">本周</button><button type="button" data-week="previous" class="${which==='previous'?'active':''}">上周</button><button type="button" id="generateWeekly" class="primary" data-job data-pending="${doc.ready?'0':'1'}" ${doc.ready?'':'disabled'}>${report?'重新汇总':'生成汇总'}</button></div></div>${report?`<section class="report-summary weekly-summary"><h3>这一周值得记住</h3><p>从所选一周的拆解中，整理出以下做法。</p></section><div class="weekly-findings">${report.findings.map((f,i)=>`<article class="report-finding"><h3><span class="finding-number">${i+1}</span>${esc(f.point)}</h3><p><strong>怎么用：</strong>${esc(f.action)}</p><details class="report-evidence"><summary>查看来源</summary>${f.evidence_ids.map(n=>{const x=sources[n];return x?`<blockquote class="quote">${esc(x.quote)}<div class="meta">${esc(x.author)} · ${esc(({title:'标题',transcript:'逐字稿',comment:'评论'})[x.location]||'原文')} · ${link(x.url,short(x.title).slice(0,40)+' ↗')}</div></blockquote>`:''}).join('')}</details></article>`).join('')}</div><p class="weekly-limits">${esc(report.limits)}</p>`:`<div class="studio-empty weekly-empty"><h2>${saved?.status==='failed'?'这次汇总没有完成':doc.ready?'可以汇总这一周':'这周的拆解还不够'}</h2><p>${esc(saved?.error||(doc.ready?'点击“生成汇总”，把这一周的拆解整理成 3–5 条可执行做法。':'至少需要 2 条作品、3 条有依据的分析，才会整理 3–5 条做法。'))}</p></div>`}${saved?.error&&report?`<p class="meta">${esc(saved.error)}</p>`:''}`;
  $('#comparisonBody').querySelectorAll('[data-week]').forEach(b=>b.onclick=()=>{W.weekPeriod=b.dataset.week;renderWeekly().catch(e=>error(e.message))});
  $('#generateWeekly').onclick=()=>startJob('weekly-generate',{week:which}).catch(e=>error(e.message));stateChrome();
}
function drawComparisonList(){const list=$('#comparisonSelect');if(!list)return;list.innerHTML=W.state.comparisons.map(c=>`<option value="${esc(c.id)}">${esc(c.title)} · ${esc(({queued:'等待开始',running:'分析中',done:'已完成',failed:'未完成'})[c.status])}</option>`).join('')||'<option value="">还没有对照记录</option>';list.disabled=!W.state.comparisons.length;list.value=W.comparison?.id||'';list.onchange=()=>{const previous=W.comparison?.id;if(!mayLeave()){list.value=previous||'';return}openComparison(list.value,true).catch(e=>error(e.message))}}
function evidenceHtml(indices,report,bundle){return indices.map(i=>{const e=report.evidence[i],r=bundle.references.find(r=>r.id===e.reference_id);return `<blockquote class="quote">${esc(e.quote)}<div class="meta">${esc(r.author||'作者未知')} · ${esc(e.location==='title'?'标题':'逐字稿')} · ${link(r.url,short(r.desc).slice(0,40)+' ↗')}</div></blockquote>`}).join('')}
async function openComparison(id,force=false){
  if(!force&&!mayLeave())return;const version=++openComparison.version,c=await api('comparison',undefined,{id});if(version!==openComparison.version||W.view!=='comparisons'||W.comparisonTab!=='reports')return;
  W.comparison=c;W.dirty=false;W.lastReportStatus=c.status;drawComparisonList();const target=$('#comparisonDetail');
  if(!c.report){target.innerHTML=`<div class="empty"><h2>${c.status==='failed'?'这次对照尚未完成':'正在判断领域并对照'}</h2><p>${esc(c.error||'先尝试补齐文字并判断是否相关，再对照合适的作品。完成后会显示在这里。')}</p><p>本次选择 ${c.material.references.length} 条参考，${c.material.references.filter(r=>r.transcript).length} 条已有逐字稿。</p>${c.status==='failed'?'<button id="retryComparison">重新判断并对照</button>':''}</div>`;if($('#retryComparison'))$('#retryComparison').onclick=async()=>{try{const result=await startJob('compare',{ids:c.material.pending_ids||c.material.references.map(r=>r.id),title:c.title});await openComparison(result.id,true)}catch(e){error(e.message)}};return}
  const r=c.report;
  target.innerHTML=`<header class="report-heading"><div><h2>${esc(c.title)}</h2><p class="meta">${c.material.references.length} 条参考 · ${c.material.references.filter(item=>item.transcript).length} 条有逐字稿</p></div><span class="meta">${c.provider==='qwen'?'千问':'Codex'} · ${date(c.updated_at)}</span></header>
    ${c.material.screened_out?.length?`<div class="notice">已排除 ${c.material.screened_out.length} 条不相关或待确认的作品：${c.material.screened_out.map(x=>esc(x.title)).join('、')}。可回到视频详情查看或确认。</div>`:''}<section class="report-summary"><h3>这次对照的结论</h3><p>${esc(r.summary)}</p></section>
    <div class="report-layout"><div class="report-main"><section class="report-section"><div class="report-section-heading"><h2>值得借鉴的做法</h2><p>直接看下一条可以怎么用。</p></div><div class="report-findings">${r.findings.map((f,i)=>`<article class="report-finding"><h3><span class="finding-number">${i+1}</span>${esc(f.point)}</h3><div class="report-explanation"><div><span>怎么用</span><p>${esc(f.action)}</p></div></div><details class="report-evidence"><summary>查看依据和原句</summary><p>${esc(f.why)}</p>${evidenceHtml(f.evidence_ids,r,c.material)}<p class="muted">${esc(f.boundary)}</p></details></article>`).join('')}</div></section></div>
    <aside class="report-aside"><section class="report-section"><div class="report-section-heading"><h2>可以发展成你的选题</h2><p>喜欢的可以存入选题库。</p></div><div class="report-topics">${r.topics.map((t,i)=>`<article class="report-topic"><div class="section-heading"><h3>${esc(t.title)}</h3><button data-save-suggestion="${i}" ${c.saved_topics[String(i)]?'disabled':''}>${c.saved_topics[String(i)]?'已存入选题库':'存为我的选题'}</button></div><div class="report-explanation"><div><span>开场可以这样说</span><p>${esc(t.opening)}</p></div></div><details class="report-evidence"><summary>查看依据和拍摄准备</summary><p>${esc(t.reason)}</p><ol class="plain-list">${t.outline.map(s=>`<li>${esc(s)}</li>`).join('')}</ol><p class="muted">准备：${esc(t.materials.join('；'))}</p><p>${esc(t.validation)}</p><p class="muted">${esc(t.risks)}</p>${evidenceHtml(t.evidence_ids,r,c.material)}</details></article>`).join('')}</div></section>
    <details class="disclosure report-extra"><summary>本次材料与比较边界 · ${c.material.references.length} 条参考</summary><div><p>${esc(r.comparison.selection_limits)}</p><ul class="plain-list">${c.material.warnings.map(s=>`<li>${esc(s)}</li>`).join('')}</ul><p>${esc(r.comparison.similarities)}</p><p>${esc(r.comparison.differences)}</p><ul class="plain-list">${r.comparison.alternative_explanations.map(s=>`<li>${esc(s)}</li>`).join('')}</ul></div></details>
    <details class="disclosure report-extra"><summary>材料仍有哪些不足</summary><ul class="plain-list">${r.limits.map(s=>`<li>${esc(s)}</li>`).join('')}</ul></details></aside></div><details class="disclosure report-extra"><summary>写下我的判断${c.judgement?' · 已记录':''}</summary><form id="comparisonFeedback"><label for="comparisonJudgement">哪些判断认可，哪些需要调整？</label><textarea id="comparisonJudgement" class="note-editor">${esc(c.judgement)}</textarea><div class="actions end" style="margin-top:8px"><span id="saveState" class="save-state">${c.judgement?'已保存':'尚未填写'}</span><button>保存我的判断</button></div></form></details>`;
  target.querySelectorAll('[data-save-suggestion]').forEach(b=>b.onclick=async()=>{try{const topic=await api('topic',{profile_id:W.profile,comparison_id:c.id,suggestion_index:Number(b.dataset.saveSuggestion)});b.disabled=true;b.textContent='已存入选题库';c.saved_topics[b.dataset.saveSuggestion]=topic.id;await loadState();toast('已保存到「我的选题」，可以继续改开场、提纲和准备素材。')}catch(e){error(e.message)}});
  $('#comparisonFeedback').onsubmit=async e=>{e.preventDefault();try{await api('comparison-note',{id:c.id,judgement:$('#comparisonJudgement').value});W.dirty=false;$('#saveState').textContent='已保存';toast('你的判断已保存。')}catch(e){error(e.message)}};bindDirty($('#comparisonFeedback'));
}
openComparison.version=0;

function renderTopics(){
  title('我的选题','想拍什么，记在这里','<button id="newTopic" class="primary">新建选题</button>');
  $('#newTopic').onclick=()=>newTopic();
  $('#content').innerHTML=`<div class="filter-row"><select id="topicStage" aria-label="选题状态"><option value="">全部选题</option>${Object.entries(W.state.stages).map(([k,v])=>`<option value="${k}">${v}</option>`).join('')}</select><span class="meta" id="topicTotal"></span></div><div class="topic-workspace"><section class="list-panel topic-library" aria-label="自己的选题"><div class="list-heading"><strong>选题库</strong><span>点一张卡片，在右边编辑</span></div><div class="list-body" id="topicList"></div></section><article class="detail-panel" id="topicDetail" aria-label="选题编辑"><div class="empty"><h2>选择一个选题</h2><p>从左边选择，或者新建一个自己想拍的题目。</p></div></article></div>`;
  $('#topicStage').value=W.topicStage;$('#topicStage').onchange=e=>{W.topicStage=e.target.value;drawTopics()};if(!W.topic&&W.state.topics.length)W.topic={id:W.state.topics[0].id};drawTopics();if(W.topic?.id)openTopic(W.topic.id,true).catch(e=>error(e.message));
}
function drawTopics(){
  const items=W.state.topics.filter(t=>!W.topicStage||t.stage===W.topicStage);$('#topicTotal').textContent=items.length+' 条选题';
  $('#topicList').innerHTML=items.map(t=>`<button class="topic-row ${W.topic?.id===t.id?'active':''}" data-topic="${esc(t.id)}"><span class="topic-stage">${esc(W.state.stages[t.stage])}</span><span class="row-title">${esc(t.document.title)}</span><span class="row-meta">更新于 ${date(t.updated_at)}</span></button>`).join('')||'<div class="empty">这里还没有选题。可以从对照建议保存，也可以新建自己的想法。</div>';
  document.querySelectorAll('[data-topic]').forEach(b=>b.onclick=()=>openTopic(b.dataset.topic).catch(e=>error(e.message)));
}
function newTopic(){if(!mayLeave())return;W.dirty=false;W.topic={id:null,stage:'draft',document:{title:'',angle:'',audience:'',reason:'',opening:'',outline:[],materials:[],validation:'',risks:''},creator_notes:'',work_id:'',published_url:'',actual_changes:'',result_notes:'',sources:[]};drawTopicEditor().catch(e=>error(e.message))}
async function openTopic(id,force=false){if(!force&&!mayLeave())return;const version=++openTopic.version,t=await api('topic',undefined,{id});if(version!==openTopic.version||W.view!=='topics')return;W.topic=t;W.dirty=false;drawTopics();await drawTopicEditor()}
openTopic.version=0;
function resultHTML(result){if(!result)return '<p class="muted">关联自己的公开作品后，这里会显示数据平台已保存的指标。</p>';const m=result.work.metrics;return `<p class="meta">快照：${esc(result.snapshot.capture_time)} · ${esc(short(result.work.title).slice(0,80))}</p><div class="result-grid">${[['播放',m.plays],['点赞',m.likes],['涨粉',m.follower_gain],['5 秒留存',m.ctr5s==null?null:m.ctr5s.toFixed(2)+'%'],['完播率',m.finish==null?null:m.finish.toFixed(2)+'%'],['每千播放涨粉',m.followers_per_1000]].map(([k,v])=>`<div class="result-cell"><small>${k}</small><strong>${typeof v==='number'?number(v):esc(v??'—')}</strong></div>`).join('')}</div><p class="muted">${esc(result.limitation)}</p>`}
async function drawTopicEditor(){
  const t=W.topic,d=t.document;
  if(W.view!=='topics'||W.topic!==t)return;
  $('#topicDetail').innerHTML=`<form class="topic-form" id="topicForm"><div class="actions sticky-actions"><select id="editStage" aria-label="选题制作状态">${Object.entries(W.state.stages).map(([k,v])=>`<option value="${k}" ${t.stage===k?'selected':''}>${v}</option>`).join('')}</select><span id="saveState" class="save-state">${t.id?'已保存':'新选题，尚未保存'}</span><button type="button" id="copyOutline">复制拍摄提纲</button><button class="primary">保存选题</button></div>
    <section class="topic-section topic-core"><div class="topic-section-heading"><h2>选题内容</h2><p>先写你想拍什么，其他内容可以慢慢补。</p></div><label for="topicTitle">选题标题</label><textarea id="topicTitle" class="form-title" maxlength="200" rows="2" required placeholder="写下你想拍的题目">${esc(d.title)}</textarea>
    <label for="topicAngle">准备从什么角度拍</label><textarea id="topicAngle" placeholder="例如：从日常通勤的真实需求切入">${esc(d.angle)}</textarea>
    <label for="topicCreatorNotes">我的想法</label><textarea id="topicCreatorNotes" class="note-editor" placeholder="有什么值得讲，或还想补充什么？">${esc(t.creator_notes)}</textarea></section>
    <div class="storyboard-export"><div><strong>下一步：做分镜</strong><p class="meta">把选题和提纲送到分镜台，生成可编辑的草稿。</p><span id="storyboardLink">${t.storyboard_project_id?`<a href="${esc(W.state.storyboard_url)}/project/${esc(t.storyboard_project_id)}" target="_blank" rel="noreferrer">打开已创建的分镜草稿 ↗</a>`:''}</span></div><button type="button" id="exportStoryboard" ${t.id&&!t.storyboard_project_id?'':'disabled'}>${t.storyboard_project_id?'已导入':'导入分镜台'}</button></div>
    <details class="disclosure topic-extra"><summary>拍摄准备 · 开场、提纲、素材</summary><div><label for="topicOpening">开场怎么说</label><textarea id="topicOpening" class="opening">${esc(d.opening)}</textarea><label for="topicOutline">内容提纲（每行一段）</label><textarea id="topicOutline" class="outline">${esc(d.outline.join('\n'))}</textarea><label for="topicMaterials">需要准备的素材（每行一项）</label><textarea id="topicMaterials" class="materials">${esc(d.materials.join('\n'))}</textarea></div></details>
    <details class="disclosure topic-extra"><summary>参考出处 · ${t.sources.length} 条作品${t.comparison_id?' · 含对照报告':''}</summary><div>${t.sources.map(r=>`<p class="meta">${link(r.url,short(r.desc)+' ↗')} · ${esc(r.material_level)}</p>`).join('')||'<p class="muted">这是自己新建的想法，尚未关联外部参考。</p>'}${[['来源备注',d.reason],['受众',d.audience],['原有验证想法',d.validation],['原有注意事项',d.risks]].filter(([,v])=>v).map(([k,v])=>`<p class="meta"><strong>${k}：</strong>${esc(v)}</p>`).join('')}${t.comparison_id?'<button type="button" id="openSourceComparison">回看原对照报告</button>':''}</div></details>
    <details class="disclosure topic-extra" id="publishDetails"><summary>发布信息</summary><div><p class="meta">选择“已发布”时填写作品链接；选择“已复盘”时再写复盘。</p>${t.work_id?'<p class="meta">已保留之前关联的作品和数据快照。</p>':''}<label for="publishedUrl">作品链接</label><input id="publishedUrl" type="url" value="${esc(t.published_url)}" placeholder="https://www.douyin.com/video/…"><label for="resultNotes">复盘记录</label><textarea id="resultNotes">${esc(t.result_notes)}</textarea>${t.actual_changes?`<p class="meta">之前的修改记录：${esc(t.actual_changes)}</p>`:''}${t.result_snapshot?resultHTML(t.result_snapshot):''}</div></details></form>`;
  bindDirty($('#topicForm'));
  const save=async()=>{const request=topicRequest();const saved=await api('topic',request);W.topic=saved;W.dirty=false;$('#saveState').textContent='已保存';$('#exportStoryboard').disabled=!!saved.storyboard_project_id;await loadState();drawTopics();toast('选题已保存。');return saved};
  $('#topicForm').onsubmit=e=>{e.preventDefault();save().catch(e=>error(e.message))};
  $('#exportStoryboard').onclick=async()=>{if(W.dirty){toast('请先保存选题，再导入分镜台。');return}const b=$('#exportStoryboard');b.disabled=true;try{const result=await api('storyboard-export',{profile_id:W.profile,id:W.topic.id});W.topic.storyboard_project_id=result.id;$('#storyboardLink').innerHTML=`<a href="${esc(W.state.storyboard_url)}/project/${esc(result.id)}" target="_blank" rel="noreferrer">打开分镜草稿 ↗</a>`;b.textContent='已导入';toast(result.created?'已创建分镜草稿，请点击链接打开。':'已找到之前创建的草稿。')}catch(e){error(e.message)}finally{b.disabled=!!W.topic.storyboard_project_id}};
  $('#editStage').onchange=e=>{if(['published','reviewed'].includes(e.target.value))$('#publishDetails').open=true};
  $('#copyOutline').onclick=async()=>{const d=topicRequest().document,body=[d.title,'','开场：'+d.opening,'','提纲：',...d.outline.map((s,i)=>(i+1)+'. '+s),'','准备：',...d.materials.map(s=>'• '+s)].join('\n');try{await navigator.clipboard.writeText(body);toast('拍摄提纲已复制。')}catch{toast('当前窗口无法写入剪贴板，请选中文字复制。')}};
  if($('#openSourceComparison'))$('#openSourceComparison').onclick=async()=>{if(!mayLeave())return;W.dirty=false;W.comparisonTab='reports';W.comparison={id:t.comparison_id};await switchView('comparisons')};
}
function topicRequest(){const t=W.topic,d=t.document,get=(id,fallback='')=>$('#'+id)?.value??fallback??'',lines=id=>get(id).split('\n').map(s=>s.trim()).filter(Boolean);return {profile_id:W.profile,...(t.id?{id:t.id}:{source_ids:t.source_ids||[]}),stage:get('editStage',t.stage),document:{title:get('topicTitle',d.title),angle:get('topicAngle',d.angle),audience:d.audience||'',reason:d.reason||'',opening:get('topicOpening',d.opening),outline:lines('topicOutline'),materials:lines('topicMaterials'),validation:d.validation||'',risks:d.risks||''},creator_notes:get('topicCreatorNotes',t.creator_notes),work_id:t.work_id||'',published_url:get('publishedUrl',t.published_url),actual_changes:t.actual_changes||'',result_notes:get('resultNotes',t.result_notes)}}

function renderProfile(){
  title('创作方向','告诉雷达，你想做什么');const p=W.state.profile;
  $('#content').innerHTML=`<div class="page-scroll profile-wrap"><div class="profile-layout"><form class="panel" id="profileForm"><h2>汽车内容 · 当前方向</h2><label for="profileField">具体做什么内容</label><textarea id="profileField" required maxlength="500">${esc(p.field)}</textarea><div class="two-fields"><div><label for="profileAudience">希望吸引谁</label><textarea id="profileAudience">${esc(p.audience)}</textarea></div><div><label for="profileFormat">主要视频形式</label><textarea id="profileFormat">${esc(p.format)}</textarea></div></div><label for="profileKeywords">定向关键词（每行一个）</label><textarea id="profileKeywords">${esc(p.keywords.join('\n'))}</textarea><label for="profileCreators">对标账号名称（每行一个）</label><textarea id="profileCreators">${esc(p.creators.join('\n'))}</textarea><label for="profileMaterials">我能准备的素材（每行一项）</label><textarea id="profileMaterials">${esc(p.materials.join('\n'))}</textarea><label for="profileConstraints">自己的限制与不想照搬的东西</label><textarea id="profileConstraints">${esc(p.constraints)}</textarea><div class="actions end" style="margin-top:12px"><span class="save-state" id="saveState">已保存</span><button class="primary">保存创作方向</button></div></form><section class="panel"><h2>按对标账号找参考</h2><p class="muted" style="margin-top:8px">点击后填入搜索词，再去抖音读取。按名称搜索时，请核对是否为本人账号。</p>${p.creators.map((s,i)=>`<div class="creator-line"><span>${esc(s)}</span><button data-creator="${i}">找参考</button></div>`).join('')||'<p class="muted">先填写希望研究的账号。</p>'}<div class="notice">先比较相近题材、时长和发布时间。有普通作品作对照时，更容易判断哪些写法值得借鉴。</div></section></div></div>`;
  bindDirty($('#profileForm'));
  $('#profileForm').onsubmit=async e=>{e.preventDefault();try{const list=id=>$('#'+id).value.split(/\n|，|,/).map(s=>s.trim()).filter(Boolean);await api('profile',{...p,field:$('#profileField').value,audience:$('#profileAudience').value,format:$('#profileFormat').value,keywords:list('profileKeywords'),creators:list('profileCreators'),materials:list('profileMaterials'),constraints:$('#profileConstraints').value});W.dirty=false;await loadState();renderProfile();toast('创作方向已保存，新对照会使用这些信息。')}catch(e){error(e.message)}};
  document.querySelectorAll('[data-creator]').forEach(b=>b.onclick=async()=>{if(!mayLeave())return;const query=p.creators[Number(b.dataset.creator)];W.view='references';viewChanged();await renderReferences();$('#keywordSearch').open=true;$('#discoveryQuery').value=query;$('#discoveryQuery').oninput()});
}

async function poll(){
  try{const previous=W.state?.job.name;await loadState();updateSelection();updateTrackCooldown();stateChrome();
    if(W.view==='hotspots'&&W.hotMode==='videos'&&['queued','running'].includes(W.trackData?.search?.status)){
      const track=W.videoTrack,old=JSON.stringify(W.trackData.search),fresh=await api('track-videos',undefined,{track});
      if(W.view==='hotspots'&&W.hotMode==='videos'&&W.videoTrack===track){
        if(JSON.stringify(fresh.search)!==old)await renderHotspots();else{W.trackData=fresh;updateTrackCooldown();stateChrome()}
      }
    }
    if(W.view==='references'&&!W.dirty)await loadCollection();
    if(W.view==='references'&&W.monitors.length&&!W.dirty){
      const before=JSON.stringify(W.monitors.map(c=>[c.id,c.display_name,c.avatar_at,c.video_count,c.last_attempt,c.last_error,c.enabled]));
      await loadMonitors();
      const after=JSON.stringify(W.monitors.map(c=>[c.id,c.display_name,c.avatar_at,c.video_count,c.last_attempt,c.last_error,c.enabled]));
      if(before!==after)await loadRefs();
      if(W.reference?.monitor){const fresh=await api('reference',undefined,{id:W.reference.id});if(fresh.monitor?.state!==W.reference.monitor.state||fresh.transcript_length!==W.reference.transcript_length||!!fresh.old_analysis!==!!W.reference.old_analysis)await openReference(W.reference.id,true)}
    }
    if(W.view==='references'&&W.reference?.evidence&&!W.dirty){const fresh=await api('reference',undefined,{id:W.reference.id});if(JSON.stringify(fresh.collection)!==JSON.stringify(W.reference.collection)||JSON.stringify(fresh.evidence)!==JSON.stringify(W.reference.evidence)||fresh.transcript_length!==W.reference.transcript_length)await openReference(W.reference.id,true)}
    if(previous&&!W.state.job.name){
      if(W.state.job.result&&W.state.job.result!==W.seenResult){W.seenResult=W.state.job.result;toast(W.seenResult)}
      if(W.view==='references'){await loadMonitors();await loadRefs();if(W.reference&&!W.dirty)await openReference(W.reference.id,true)}
      if(W.view==='hotspots')await renderHotspots();
      if(W.view==='comparisons'&&W.comparisonTab==='weekly')await renderWeekly();
    }
    if(W.view==='comparisons'&&W.comparisonTab==='reports'){
      drawComparisonList();const fresh=W.state.comparisons.find(c=>c.id===W.comparison?.id);
      if(fresh&&fresh.status!==W.lastReportStatus&&!W.dirty)await openComparison(fresh.id,true);
    }
  }catch(e){error(e.message)}finally{W.refresh=W.state?.job.name?setTimeout(poll,2500):null}
}
document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>switchView(b.dataset.view).catch(e=>error(e.message)));
async function openQovia(){
  const status=await api('qovia-status');
  $('#qoviaState').textContent=`密钥保存状态：作品数据 ${status.douyin?'已保存':'未保存'} · 星图数据 ${status.xingtu?'已保存':'未保存'}；能否读取以实际结果为准`;
  $('#qoviaError').textContent='';$('#qoviaDialog').showModal();
}
$('#qoviaSettings').onclick=()=>openQovia().catch(e=>error(e.message));
$('#closeQovia').onclick=()=>{$('#qoviaDialog').close();$('#qoviaForm').reset()};
$('#qoviaForm').onsubmit=async e=>{e.preventDefault();try{const shared=$('#qoviaShared').value.trim();await api('qovia-keys',{douyin:$('#qoviaDouyin').value.trim()||shared,xingtu:$('#qoviaXingtu').value.trim()||shared});$('#qoviaForm').reset();$('#qoviaDialog').close();toast('Qovia 连接信息已保存到本机。')}catch(err){$('#qoviaError').textContent=err.message}};
$('#closeImport').onclick=()=>$('#importDialog').close();
$('#importForm').onsubmit=async e=>{e.preventDefault();if(!mayLeave())return;try{const ref=await api('import',{profile_id:W.profile,url:$('#importUrl').value,title:$('#importVideoTitle').value});$('#importDialog').close();$('#importForm').reset();$('#importError').textContent='';W.dirty=false;W.scope='library';W.page=1;W.reference=ref;await renderReferences();toast('参考已保存。可继续读取公开信息或补充逐字稿。')}catch(e){$('#importError').textContent=e.message}};
window.addEventListener('beforeunload',e=>{if(W.dirty){e.preventDefault();e.returnValue=''}});

// The user explicitly approved this detail layout; preserve it when changing the shell.
const ApprovedDetail=(function(baseApi){
  const api=(action,body,query)=>baseApi(action,body===undefined?undefined:{profile_id:W.profile,...body},query);
  const S={tab:'comments',get video(){return W.reference},get state(){return W.state},get dirty(){return W.dirty},set dirty(v){W.dirty=v}};
  const guard=fn=>async e=>{try{await fn(e)}catch(x){error(x.message)}};
  const load=()=>loadState(),job=(action,body={})=>startJob(action,body),openVideo=id=>openReference(id,true),openConnection=()=>openQovia();
const num=n=>n==null?'未取得':Number(n).toLocaleString('zh-CN'),compact=n=>n==null?'未取得':new Intl.NumberFormat('zh-CN',{notation:'compact',maximumFractionDigits:2}).format(n);
const when=s=>{if(!s)return '尚未检查';const d=new Date(typeof s==='number'?s*1000:s);return Number.isNaN(d.getTime())?'时间未知':new Intl.DateTimeFormat('zh-CN',{timeZone:'America/Los_Angeles',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}).format(d)};
const clean=s=>String(s||'').replace(/#[^\s#]+/gu,'').trim(),videoTitle=v=>clean(v.desc)||v.car_comments?.vehicle_context||v.vehicle_context||'汽车视频 · 原题只有话题标签';
const url=s=>{try{let u=new URL(s);return u.protocol==='https:'&&!u.username&&!u.password?u.href:''}catch{return ''}},a=(s,label)=>url(s)?`<a href="${esc(url(s))}" target="_blank" rel="noreferrer">${esc(label)}</a>`:'';
function transcriptHTML(text){let parts=String(text||'').split(/\n+/).filter(Boolean);if(parts.length===1){parts=text.match(/[^。！？.!?]+[。！？.!?]?/gu)||[text];let out=[],chunk='';for(let p of parts){chunk+=p;if(chunk.length>=100){out.push(chunk);chunk=''}}if(chunk)out.push(chunk);parts=out}return parts.map(p=>`<p>${esc(p)}</p>`).join('')}
function drawVideo(){const v=S.video,e=v.evidence||{},report=v.car_comments,c=v.collection||{},values=[['播放',v.views],['完播率',v.finish_rate==null?null:(v.finish_rate*100).toFixed(2)+'%'],['点赞',v.likes],['评论',v.comments],['收藏',v.favorites],['分享',v.shares]],fields=c.fields||{};$('#referenceDetail').innerHTML=`<section class="card video-main"><div class="section-title"><span class="kicker">${esc(v.author)} · 最新一条</span>${a(v.url,'打开原视频 ↗')}</div><h2>${esc(videoTitle(v))}</h2><p class="muted">${when(v.published_at)} 发布 · ${num(Math.round(v.duration||0))} 秒${v.latest?.stale?' · 最新视频已超过 30 天':''}</p><div class="metrics">${values.map(([k,n])=>`<div><strong class="${n==null?'pending':''}" title="${n==null?'接口尚未提供':esc(typeof n==='number'?num(n):n)}">${typeof n==='number'?compact(n):esc(n??'待补齐')}</strong><small>${k}</small></div>`).join('')}</div><details><summary class="muted">数据来源与对比口径</summary><p class="help-block">${esc(v.source_note)}<br>${esc(v.views_note||'')}${v.finish_note?'<br>'+esc(v.finish_note):''}</p><p class="help-block">${v.benchmark?.ratio!=null?`点赞是作者近期中位数的 ${esc(v.benchmark.ratio)} 倍，依据 ${num(v.benchmark.sample_count)} 条其他作品。`:'目前只保留最新一条；作者近期样本不足时不计算爆款倍数。'} 原始计数分别保留各来源的读取时间。</p></details><div class="data-line">${[['views','播放'],['finish_rate','完播率'],['likes','点赞'],['transcript','逐字稿'],['comments','评论']].map(([k,n])=>`<span class="data-state ${fields[k]?.available?'':'missing'}" title="${esc(fields[k]?.reason||'尚未取得')}">${n} ${fields[k]?.available?'✓':'待补'}</span>`).join('')}<button id="completeData">补齐资料</button></div>${c.error?`<p class="muted">${esc(c.error)}</p>`:''}</section><div class="tabs" role="tablist">${[['comments','汽车评论问题'],['transcript','逐字稿'],['analysis','AI 拆解']].map(([k,n])=>`<button role="tab" aria-selected="${S.tab===k}" class="${S.tab===k?'active':''}" data-tab="${k}">${n}</button>`).join('')}</div><section class="card" id="videoTab"></section>`;$('#completeData').onclick=guard(async()=>{let s=await api('qovia-status');if(!s.douyin||!s.xingtu){await openConnection();return}await job('evidence-request',{id:v.id});await openVideo(v.id)});document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{S.tab=b.dataset.tab;drawVideo()});drawVideoTab()}
function drawVideoTab(){const v=S.video,e=v.evidence||{},r=v.car_comments,t=$('#videoTab');if(S.tab==='comments'){const comments=e.comments||[],groups=r?.status==='done'?r.topics:[];t.innerHTML=`<div class="section-title"><div><h2>关于这辆车，大家在讨论什么</h2><p>${r?.vehicle_context?esc(r.vehicle_context)+' · ':''}本次采到 ${comments.length} 条评论</p></div><button id="groupComments" ${comments.length?'':'disabled'}>重新整理</button></div>${groups.map((g,i)=>`<article class="analysis-part"><span class="pill">第 ${i+1} · ${num(g.comment_count)} 条评论提到</span><h3 style="margin-top:12px">${esc(g.question)}</h3><p class="muted">这些评论获赞合计 ${num(g.likes)} · 平台显示回复合计 ${num(g.replies)}</p><div class="opening">${g.quotes.map(q=>`<p>“${esc(q.text)}” <small>赞 ${num(q.likes)}</small></p>`).join('')}</div><p><strong>可以拍：</strong>${esc(g.shoot)}</p><div class="actions" style="margin-top:18px"><button data-comment-topic="${i}">存入我的选题</button><details><summary class="muted">本组全部原评论</summary>${comments.filter(c=>g.comment_ids.includes(c.id)).map(q=>`<p class="help-block">${esc(q.text)}</p>`).join('')}</details></div></article>`).join('')||`<div class="empty">${r?.status==='done'?'本次评论里还没有可归纳的汽车问题。':r?.error?esc(r.error):comments.length?'评论已保存，正在整理有效的汽车问题。':'评论尚未取得，请先补齐资料。'}</div>`}<details class="section-gap"><summary>查看本次 ${comments.length} 条原评论</summary>${comments.map(c=>`<div class="analysis-part"><p>${esc(c.text)}</p><small>点赞 ${num(c.likes)} · 回复 ${num(c.replies)}</small></div>`).join('')}</details><p class="muted section-gap">排行只统计本次采到的评论。回复数是平台计数，不代表另外读取了回复内容。</p>`;$('#groupComments').onclick=guard(()=>job('car-comments',{id:v.id}));document.querySelectorAll('[data-comment-topic]').forEach(b=>b.onclick=guard(async()=>{await api('latest-topic',{id:v.id,index:Number(b.dataset.commentTopic)});b.disabled=true;b.textContent='已保存';await load();toast('已存入我的选题。')}))}
else if(S.tab==='transcript'){t.innerHTML=`<div class="copy-toolbar"><h2>逐字稿</h2><span class="muted">${num(v.transcript_length)} 字</span><button id="copyTranscript" ${v.transcript?'':'disabled'}>复制全文</button><button id="editTranscript">修订</button></div><div id="transcriptText" style="line-height:2.1">${v.transcript?transcriptHTML(v.transcript):'<div class="empty">还没有取得逐字稿，请补齐资料。</div>'}</div>`;$('#copyTranscript').onclick=guard(async()=>{await navigator.clipboard.writeText(v.transcript);toast('逐字稿已复制。')});$('#editTranscript').onclick=()=>{t.innerHTML=`<h2>修订逐字稿</h2><textarea id="transcriptEdit" maxlength="60000" rows="18">${esc(v.transcript)}</textarea><div class="actions end"><button id="cancelEdit">取消</button><button id="saveTranscript" class="primary">保存</button></div>`;$('#transcriptEdit').oninput=()=>S.dirty=true;$('#cancelEdit').onclick=()=>{S.dirty=false;drawVideoTab()};$('#saveTranscript').onclick=guard(async()=>{await api('transcript',{id:v.id,transcript:$('#transcriptEdit').value});S.dirty=false;await openVideo(v.id);toast('逐字稿已保存。原话修改后，评论归类会重新整理。')})}}
else{let r=e.report,old=v.old_analysis;t.innerHTML=`<div class="section-title"><h2>这条有什么值得借鉴</h2><span class="muted">${v.transcript_length?'依据逐字稿':'仅有标题 · 粗筛'}</span></div><p class="muted">领域相关性：${({related:'相关',review:'待确认',irrelevant:'不相关'})[v.relevance?.status]||'待确认'}</p><p class="muted">${esc(v.relevance?.reason||'')}</p><div class="actions" style="margin:15px 0">${[['related','相关'],['irrelevant','不相关']].map(([s,n])=>`<button data-relevance="${s}" ${v.relevance?.status===s?'disabled':''}>${n}</button>`).join('')}</div>${r?`<div class="opening">${esc(r.summary)}</div>${(r.structure||[]).map(x=>`<div class="analysis-part"><h3>${esc(x.part)}</h3><p>${esc(x.quote)}</p></div>`).join('')}${(r.takeaways||[]).map(x=>`<div class="analysis-part"><h3>${esc(x.point)}</h3><p>${esc(x.how)}</p><details><summary>原句</summary><p>${esc(x.quote)}</p></details></div>`).join('')}<details class="section-gap"><summary>分析范围说明</summary><p class="muted">${esc(r.limitations||'依据文字与公开计数分析，未检查视频画面。')}</p></details>`:old?`<div class="opening">${esc(old.summary||old.verdict||old.why_viral||'已有分析')}</div><pre style="white-space:pre-wrap;font:inherit;line-height:1.9">${esc(JSON.stringify(old,null,2))}</pre>`:`<div class="empty">${e.error?esc(e.error):v.relevance?.status==='irrelevant'?'这条与我的创作方向不匹配，不进入首页推荐。仍可查看数据、逐字稿和汽车评论。':v.relevance?.status==='review'?'逐字稿已保存时，先确认与创作领域相关，后台再拆解。':'有逐字稿后，后台会继续整理内容结构。'}</div>`}`;document.querySelectorAll('[data-relevance]').forEach(b=>b.onclick=guard(async()=>{await api('relevance',{id:v.id,status:b.dataset.relevance});await openVideo(v.id);toast('领域判断已保存。')}))}}

  return {draw:drawVideo};
})(api);
// Layout follows the supplied 编导乐园 demo. Only the user's saved Radar data is rendered.
const Board={mode:'cards',tab:'videos',selected:'',videos:[],version:0};
const boardTime=s=>{if(!s)return '尚未读取';const d=new Date(typeof s==='number'?s*1000:s);return Number.isNaN(d.getTime())?'时间未知':new Intl.DateTimeFormat('zh-CN',{timeZone:'America/Los_Angeles',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}).format(d)};
const boardTitle=v=>short(v.desc)||v.car_comments?.vehicle_context||v.vehicle_context||'汽车视频';
const boardNum=n=>n==null?'待补齐':metricNumber(n);
const boardQuestions=()=>Board.videos.flatMap(v=>v.car_comments?.status==='done'?v.car_comments.topics.map((g,i)=>({id:v.id+':'+i,video:v,group:g,index:i})):[]).sort((a,b)=>b.group.comment_count-a.group.comment_count||b.group.likes-a.group.likes);
const boardAvatar=c=>c?.avatar_at?`<img src="/api/workbench/creator-avatar?profile=${encodeURIComponent(W.profile)}&id=${encodeURIComponent(c.id)}&v=${encodeURIComponent(c.avatar_at)}" alt="${esc(c.display_name)}的头像">`:`<span>${esc((c?.display_name||'博主').slice(0,1))}</span>`;
const boardGuard=fn=>async e=>{try{await fn(e)}catch(x){error(x.message)}};
async function readBoard(){
  const request=++Board.version;
  const [refs,creators]=await Promise.all([api('references',undefined,{scope:'all',order:'recent'}),api('monitors')]);
  const full=await Promise.all(refs.items.map(v=>api('reference',undefined,{id:v.id})));
  if(request!==Board.version)return false;
  W.monitors=creators.items;W.selected=new Set(refs.selected_ids);W.refs=refs.items;W.total=refs.total;
  Board.videos=full.sort((a,b)=>new Date(b.published_at)-new Date(a.published_at));
  return true;
}
async function renderReferences(){
  if(!await readBoard()||W.view!=='references')return;
  if(Board.mode==='detail'&&W.reference){
    const current=Board.videos.find(v=>v.id===W.reference.id);
    if(current){W.reference=current;renderBoardDetail();return}
    Board.mode='cards';
  }
  renderBoard();
}
function boardItems(){
  if(Board.tab==='questions')return boardQuestions().filter(x=>!W.creator||W.monitors.find(c=>c.id===W.creator)?.display_name===x.video.author);
  if(Board.tab==='saved')return W.state.topics;
  return Board.videos.filter(v=>!W.creator||W.monitors.find(c=>c.id===W.creator)?.display_name===v.author);
}
function renderBoard(){
  document.body.classList.add('board-overview');document.body.classList.remove('board-detail');
  const items=boardItems();if(!items.some(x=>x.id===Board.selected))Board.selected=items[0]?.id||'';
  const questions=boardQuestions().filter(x=>!W.creator||W.monitors.find(c=>c.id===W.creator)?.display_name===x.video.author),videoCount=Board.videos.filter(v=>!W.creator||W.monitors.find(c=>c.id===W.creator)?.display_name===v.author).length,count=Board.videos.reduce((n,v)=>n+(v.evidence?.comments?.length||0),0);
  $('#content').innerHTML=`<div class="reference-board"><section class="board-main"><div class="board-header"><h1>寻找爆款<span>对标博主</span></h1><div class="board-header-actions"><button class="board-btn" id="refreshBoard">↻ 刷新资料</button><small>每位博主 · 最新一条</small></div></div><div class="board-creators" aria-label="筛选博主"><button class="board-creator all ${!W.creator?'on':''}" data-board-creator=""><span class="all-creators">全</span><strong>全部博主</strong></button>${W.monitors.map(c=>`<button class="board-creator ${W.creator===c.id?'on':''}" data-board-creator="${esc(c.id)}" title="${esc(c.display_name)}">${boardAvatar(c)}<strong>${esc(c.display_name)}</strong></button>`).join('')}<button class="board-creator add" id="boardAddCreator"><span>＋</span><strong>添加博主</strong></button></div><form id="boardCreatorForm" class="board-add-form" hidden><input id="boardCreatorUrl" required aria-label="抖音博主主页链接" placeholder="粘贴抖音博主的主页链接或分享文案"><button class="primary">保存博主</button><button type="button" id="cancelBoardCreator">取消</button></form><div class="board-tabs" role="tablist" aria-label="参考内容"><button role="tab" aria-selected="${Board.tab==='videos'}" data-board-tab="videos">▣ 最新视频 <b>${videoCount}</b></button><button role="tab" aria-selected="${Board.tab==='questions'}" data-board-tab="questions">✎ 汽车问题 <b>${questions.length}</b></button><button role="tab" aria-selected="${Board.tab==='saved'}" data-board-tab="saved">＋ 选题库 <b>${W.state.topics.length}</b></button></div><div class="board-scroll"><div class="board-grid" id="boardCards">${items.map((item,i)=>boardCard(item,i)).join('')||`<div class="board-empty"><h2>${Board.tab==='saved'?'还没有保存选题':Board.tab==='questions'?'这组评论里暂时没有有效汽车问题':'暂未读取到视频'}</h2><p>${Board.tab==='saved'?'在汽车问题里选一个想拍的题目，存进来就能继续写提纲。':'已有资料会保留，可以查看其他博主。'}</p>${Board.tab==='saved'?'<button class="board-btn" id="emptyQuestions">去看汽车问题</button>':''}</div>`}</div></div><div class="board-bottom"><span>${W.creator?esc(W.monitors.find(c=>c.id===W.creator)?.display_name):'全部博主'} · ${items.length} ${Board.tab==='videos'?'条视频':'个题目'}</span><button id="boardCompare" ${W.selected.size<2?'disabled':''}>对照拆解 · 已选 ${W.selected.size}/10 条</button></div></section><aside class="board-side" aria-label="当前参考摘要"><div class="board-profile"><span class="board-radar">◎</span><div><strong>热点雷达</strong><p>汽车对标工作台</p></div></div><div class="board-stats"><div><b>${W.monitors.length}</b><small>对标博主</small></div><div><b>${Board.videos.length}</b><small>最新视频</small></div><div><b>${count}</b><small>评论样本</small></div></div><div id="boardPreview" class="board-preview"></div><div class="board-service"><span>${Board.videos.filter(v=>v.collection?.complete).length}/${Board.videos.length} 条资料已齐全${W.state.latest?.connection?.douyin&&W.state.latest?.connection?.xingtu?'':' · 后续更新需连接数据服务'}</span><button id="boardConnect">连接数据</button></div></aside></div>`;
  $('#refreshBoard').onclick=boardGuard(async()=>{await loadState();await renderReferences();toast('已刷新本机保存的资料。')});
  document.querySelectorAll('[data-board-creator]').forEach(b=>b.onclick=()=>{W.creator=b.dataset.boardCreator||null;renderBoard()});
  document.querySelectorAll('[data-board-tab]').forEach(b=>b.onclick=()=>{Board.tab=b.dataset.boardTab;Board.selected='';renderBoard()});
  document.querySelectorAll('[data-board-card]').forEach(b=>b.onclick=()=>{Board.selected=b.dataset.boardCard;document.querySelectorAll('[data-board-card]').forEach(x=>{const on=x.dataset.boardCard===Board.selected;x.classList.toggle('selected',on);x.setAttribute('aria-pressed',String(on))});renderBoardPreview()});
  $('#boardAddCreator').onclick=()=>{$('#boardCreatorForm').hidden=false;$('#boardCreatorUrl').focus()};$('#cancelBoardCreator').onclick=()=>$('#boardCreatorForm').hidden=true;
  $('#boardCreatorForm').onsubmit=boardGuard(async e=>{e.preventDefault();const c=await api('monitor-add',{profile_id:W.profile,url:$('#boardCreatorUrl').value});W.creator=c.id;await loadState();await renderReferences();await startJob('monitor-scan',{id:c.id})});
  $('#boardConnect').onclick=()=>openQovia().catch(e=>error(e.message));$('#boardCompare').onclick=()=>createComparison();
  if($('#emptyQuestions'))$('#emptyQuestions').onclick=()=>{Board.tab='questions';renderBoard()};
  renderBoardPreview();stateChrome();
}
function boardCard(item,index){
  const topic=Board.tab==='questions',saved=Board.tab==='saved',v=topic?item.video:item;
  let name=saved?'我的选题':topic?item.video.author:v.author,main=saved?item.document.title:topic?item.group.question:boardTitle(v),info='',status='';
  if(saved){info=`<span>${esc(W.state.stages[item.stage]||'待筛选')}</span><small>${boardTime(item.updated_at)}</small>`;status='已保存'}
  else if(topic){info=`<span>${number(item.group.comment_count)} 条评论提到</span><span>获赞 ${number(item.group.likes)}</span>`;status=v.car_comments.vehicle_context||'汽车问题'}
  else{info=`<span>播放 ${boardNum(v.views)}</span><span>点赞 ${boardNum(v.likes)}</span><small>${boardTime(v.published_at).split(' ')[0]}</small>`;status=v.relevance?.status==='irrelevant'?'领域外参考':v.collection?.complete?'资料齐全 ✓':'资料待补齐'}
  return `<button class="demo-card color-${index%4} ${Board.selected===item.id?'selected':''}" data-board-card="${esc(item.id)}" aria-pressed="${Board.selected===item.id}"><span class="demo-card-top"><span>${esc(name)}</span><small>${esc(status)}</small></span><strong>${esc(main)}</strong><span class="demo-card-bottom">${info}</span></button>`;
}
function renderBoardPreview(){
  const item=boardItems().find(x=>x.id===Board.selected),t=$('#boardPreview');if(!item){t.innerHTML='<div class="board-empty"><h2>选一个感兴趣的内容</h2><p>点左边的卡片，这里会显示重点和下一步。</p></div>';return}
  const saved=Board.tab==='saved',question=Board.tab==='questions',v=question?item.video:item,g=question?item.group:null;
  if(saved){t.innerHTML=`<div class="board-preview-body"><small>我的选题 · ${esc(W.state.stages[item.stage]||'待筛选')}</small><h2>${esc(item.document.title)}</h2><p>${esc(item.document.angle||'点下面继续写拍摄角度和提纲。')}</p>${item.document.opening?`<blockquote>开场：${esc(item.document.opening)}</blockquote>`:''}</div><div class="board-preview-actions"><button id="editBoardTopic" class="board-btn">编辑选题与提纲</button></div>`;$('#editBoardTopic').onclick=boardGuard(async()=>{W.topic={id:item.id};await switchView('topics')});return}
  const groups=v.car_comments?.status==='done'?v.car_comments.topics:[],c=W.monitors.find(x=>x.display_name===v.author);
  t.innerHTML=`<div class="board-preview-body"><div class="preview-caption"><span>${question?'汽车评论问题':'当前参考'}</span>${link(v.url,'原视频 ↗')}</div><h2>${esc(question?g.question:boardTitle(v))}</h2><p class="preview-author">${c?boardAvatar(c):''}${esc(v.author)} · ${boardTime(v.published_at)}</p><div class="preview-metrics"><div><b>${boardNum(v.views)}</b><small>播放</small></div><div><b>${v.finish_rate==null?'待补齐':(v.finish_rate*100).toFixed(2)+'%'}</b><small>完播率</small></div><div><b>${boardNum(v.likes)}</b><small>点赞</small></div></div>${question?`<p class="preview-label">${number(g.comment_count)} 条评论提到 · 获赞合计 ${number(g.likes)}</p><blockquote>${esc(g.quotes[0]?.text||'')}</blockquote><h3>可以拍</h3><p>${esc(g.shoot)}</p>`:`<h3>关于这辆车，大家在问</h3>${groups.slice(0,2).map(x=>`<div class="preview-question"><p>${esc(x.question)}</p><small>${number(x.comment_count)} 条评论提到</small></div>`).join('')||'<p>本次评论里还没有可归纳的汽车问题。逐字稿和数据可以继续查看。</p>'}`}</div><div class="board-preview-actions"><button class="board-btn" id="boardOpenVideo">查看完整资料</button><button id="boardSecondary">${question?'存入我的选题':W.selected.has(v.id)?'✓ 已选入对照':'＋ 选入对照'}</button></div>`;
  $('#boardOpenVideo').onclick=boardGuard(()=>openReference(v.id,true));
  $('#boardSecondary').onclick=boardGuard(async()=>{if(question){await api('latest-topic',{profile_id:W.profile,id:v.id,index:item.index});await loadState();$('#boardSecondary').disabled=true;$('#boardSecondary').textContent='已存入我的选题';const count=$('[data-board-tab=saved] b');if(count)count.textContent=W.state.topics.length;toast('已存入我的选题。')}else{await toggleBoardVideo(v.id);renderBoardPreview()}});
}
async function toggleBoardVideo(id){const selected=!W.selected.has(id);if(selected&&W.selected.size>=10){toast('一次最多选择 10 条。');return}await api('reference',{profile_id:W.profile,id,selected});selected?W.selected.add(id):W.selected.delete(id);updateSelection();const b=$('#boardCompare');if(b){b.disabled=W.selected.size<2;b.textContent='对照拆解 · 已选 '+W.selected.size+'/10 条'}}
async function openReference(id,force=false){
  if(!force&&!mayLeave())return;const version=++openReference.version;const v=await api('reference',undefined,{id});if(version!==openReference.version||W.view!=='references')return;W.reference=v;W.dirty=false;Board.mode='detail';renderBoardDetail();
}
openReference.version=0;
function renderBoardDetail(){
  document.body.classList.remove('board-overview');document.body.classList.add('board-detail');
  title('视频资料','数据、评论和内容拆解','<button id="backToBoard">← 返回参考卡片</button>');
  $('#content').innerHTML=`<div class="board-detail-layout"><aside class="detail-index"><h2>对标博主</h2>${Board.videos.map(v=>{const c=W.monitors.find(x=>x.display_name===v.author);return `<button data-detail-video="${esc(v.id)}" class="${v.id===W.reference.id?'on':''}" title="${esc(v.author)}">${boardAvatar(c)}<strong>${esc(v.author)}</strong></button>`}).join('')}<div class="detail-index-actions"><button id="selectDetail">${W.selected.has(W.reference.id)?'✓ 已选入对照':'＋ 选入对照'}</button><button id="compareDetail" class="primary" ${W.selected.size<2?'disabled':''}>对照拆解 · ${W.selected.size} 条</button></div></aside><article id="referenceDetail" class="reference-center approved-detail" aria-label="视频内容与拆解"></article></div>`;
  $('#backToBoard').onclick=()=>{if(!mayLeave())return;W.dirty=false;Board.mode='cards';renderBoard()};
  document.querySelectorAll('[data-detail-video]').forEach(b=>b.onclick=boardGuard(()=>openReference(b.dataset.detailVideo)));
  $('#selectDetail').onclick=boardGuard(async()=>{await toggleBoardVideo(W.reference.id);$('#selectDetail').textContent=W.selected.has(W.reference.id)?'✓ 已选入对照':'＋ 选入对照';$('#compareDetail').disabled=W.selected.size<2;$('#compareDetail').textContent='对照拆解 · '+W.selected.size+' 条'});$('#compareDetail').onclick=()=>createComparison();
  ApprovedDetail.draw();stateChrome();
}
async function loadRefs(){if(!await readBoard()||W.view!=='references')return;if(Board.mode==='detail'&&W.reference){const v=Board.videos.find(v=>v.id===W.reference.id);if(v)W.reference=v;renderBoardDetail()}else renderBoard()}
function drawRefs(){/* Selection is shown on the reference cards and detail index. */}

window.installReferencePages();

loadState().then(async()=>{if(params.get('topic')){W.view='topics';W.topic={id:params.get('topic')}}else if(params.get('comparison')){W.view='comparisons';W.comparison={id:params.get('comparison')}}else if(/^\d{10,24}$/.test(params.get('video')||'')){W.scope='all';W.q=params.get('video');W.reference={id:W.q};W.monitorInitialized=true;Board.mode='detail'}viewChanged();await switchView(W.view);W.refresh=W.state?.job.name?setTimeout(poll,2500):null}).catch(e=>error(e.message));

window.addEventListener('focus',()=>{if(!W.dirty&&!document.querySelector('dialog[open]'))loadState().catch(e=>error(e.message))});
document.querySelectorAll('dialog').forEach(d=>{const show=d.showModal.bind(d);d.showModal=()=>{$('.sidebar-more').open=false;show()}});

document.querySelector('nav [data-view=references]').onclick=()=>{if(!mayLeave())return;W.dirty=false;Board.mode='cards';switchView('references').catch(e=>error(e.message))};
