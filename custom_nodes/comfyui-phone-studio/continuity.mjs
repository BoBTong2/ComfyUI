const $=s=>document.querySelector(s);
const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n};
const button=(label,fn)=>{const b=el('button',label);b.type='button';b.onclick=()=>Promise.resolve().then(fn).catch(err=>notice(err.message||String(err)));return b};
const uuid=()=>crypto.randomUUID?.()||('h3c'+Math.random().toString(16).slice(2)+Date.now().toString(16));
const API='/h3c/api/v1';
const DEFAULT_PROFILE='native-turbo4-mainpc';
const DEFAULT_SETTINGS={width:1024,height:576,context_frames:22,carry_audio:true,ref_image_size:'match'};
const FRAME_CHOICES=[['39','약 1.6초 · 39f'],['56','약 2.3초 · 56f'],['73','약 3.0초 · 73f'],['90','약 3.8초 · 90f']];

const embed=new URLSearchParams(location.search).get('embed')==='1';
if(embed){
  document.body.classList.add('continuity-embed');
  const back=$('#back-frame');if(back)back.hidden=true;
}

let caps=null, projects=[], project=null, job=null, pollTimer=null;
const draft={name:'',prompt:'',frames:'39',cut:false,clipPrompt:'',clipFrames:'39'};

function notice(text){$('#notice').textContent=text||''}

async function api(path,{method='GET',body,key,timeoutMs=30000}={}){
  const headers={Accept:'application/json'};
  if(body!==undefined)headers['Content-Type']='application/json';
  if(key)headers['Idempotency-Key']=key;
  let response;
  try{
    response=await fetch(API+path,{method,headers,body:body===undefined?undefined:JSON.stringify(body),
      signal:AbortSignal.timeout(timeoutMs),cache:'no-store'});
  }catch(err){
    throw Object.assign(Error('Continuity API에 연결하지 못했습니다. ComfyUI(8188)를 확인하세요.'),{cause:err,offline:true});
  }
  let data=null;
  try{data=await response.json()}catch{data=null}
  if(!response.ok){
    const msg=data?.error?.message||('HTTP '+response.status);
    throw Object.assign(Error(msg),{status:response.status,code:data?.error?.code,data});
  }
  return data;
}

function readyProfile(){
  const list=caps?.profiles||[];
  return list.find(p=>p.id===DEFAULT_PROFILE&&p.ready)||list.find(p=>p.ready)||list[0]||null;
}

function field(parent,name,label,type,opts={}){
  const wrap=el('label',undefined,'field');wrap.append(el('span',label));
  let input;
  if(type==='select'){
    input=el('select');
    for(const o of opts.items||[]){const [v,t]=Array.isArray(o)?o:[o,o];input.add(new Option(t,v))}
  }else{
    input=el(type==='area'?'textarea':'input');
    if(type!=='area')input.type=type==='check'?'checkbox':type;
    for(const a of ['min','max','step','placeholder','required'])if(opts[a]!==undefined)input[a]=opts[a];
  }
  input.name=name;
  if(type==='check')input.checked=!!draft[name];
  else input.value=draft[name]??'';
  input.oninput=()=>{
    if(type==='check')draft[name]=input.checked;
    else draft[name]=input.value;
  };
  wrap.append(input);parent.append(wrap);return input;
}

function boxId(index){
  return index===0?'opening':('clip_'+String(index+1).padStart(2,'0'));
}

async function refreshCaps(){
  caps=await api('/capabilities');
  const profile=readyProfile();
  const renderReady=caps?.readiness?.render===true;
  $('#engine').textContent=profile
    ?(profile.ready?('READY · '+profile.id):(profile.id+' · 모델 미준비'))
    :'H3 CONTINUITY · TIMELINE';
  if(!profile)notice('렌더 프로필이 없습니다. Continuity 사이드카 설치를 확인하세요.');
  else if(!profile.ready)notice('프로필 «'+profile.id+'» 가 ready=false 입니다. MainPC 모델 매핑을 확인하세요.');
  else if(!renderReady)notice('Timeline 렌더 워커가 준비되지 않았습니다.');
  else notice('Continuity API 연결됨 · 프로필 '+profile.id);
  return caps;
}

async function refreshProjects(){
  const data=await api('/projects?limit=50');
  projects=Array.isArray(data?.projects)?data.projects:[];
  return projects;
}

async function loadProject(id){
  project=await api('/projects/'+encodeURIComponent(id));
  job=null;
  if(project?.active_job){
    try{job=await api('/jobs/'+encodeURIComponent(project.active_job))}catch{job=null}
  }
  return project;
}

function stopPoll(){if(pollTimer){clearTimeout(pollTimer);pollTimer=null}}

function scheduleJobPoll(){
  stopPoll();
  if(!job||['succeeded','failed','needs_reconciliation'].includes(job.state))return;
  pollTimer=setTimeout(async()=>{
    try{
      job=await api('/jobs/'+encodeURIComponent(job.id));
      if(project?.id)project=await api('/projects/'+encodeURIComponent(project.id));
      draw();
      scheduleJobPoll();
    }catch(err){notice(err.message||String(err))}
  },1500);
}

async function createProject(){
  const profile=readyProfile();
  if(!profile?.ready)throw Error('준비된 Continuity 렌더 프로필이 없습니다.');
  const name=(draft.name||'').trim()||('Mobile Continuity '+new Date().toLocaleString('ko-KR'));
  const prompt=(draft.prompt||'').trim();
  if(!prompt)throw Error('첫 클립 프롬프트를 입력하세요.');
  const frames=Number(draft.frames)||39;
  const body={
    name,
    profile:profile.id,
    settings:{...DEFAULT_SETTINGS},
    timeline:{version:1,boxes:[{id:'opening',frames,prompt,seed:Math.floor(Math.random()*1e9)}]},
    consumer:{production_id:'frame-studio-mobile'},
  };
  notice('프로젝트 만드는 중…');
  project=await api('/projects',{method:'POST',body,key:uuid()});
  draft.name='';draft.prompt='';
  await refreshProjects();
  notice('프로젝트 «'+project.name+'» 을(를) 만들었습니다.');
  draw();
}

async function addClip(){
  if(!project)throw Error('프로젝트를 먼저 선택하세요.');
  const prompt=(draft.clipPrompt||'').trim();
  if(!prompt)throw Error('추가 클립 프롬프트를 입력하세요.');
  const frames=Number(draft.clipFrames)||39;
  const boxes=[...(project.timeline?.boxes||[])];
  const next={id:boxId(boxes.length),frames,prompt,seed:Math.floor(Math.random()*1e9)};
  if(draft.cut)next.cut=true;
  boxes.push(next);
  notice('클립 추가 중…');
  project=await api('/projects/'+encodeURIComponent(project.id),{
    method:'PUT',
    body:{expected_revision:project.revision,timeline:{version:1,boxes},settings:project.settings||DEFAULT_SETTINGS},
  });
  draft.clipPrompt='';
  notice('클립 «'+next.id+'» 을(를) 추가했습니다.');
  draw();
}

async function renderSelection(selection){
  if(!project)throw Error('프로젝트를 먼저 선택하세요.');
  notice('렌더 계획 작성 중…');
  const plan=await api('/projects/'+encodeURIComponent(project.id)+'/plan',{
    method:'POST',
    body:{expected_revision:project.revision,selection},
  });
  const units=(plan.units||[]).filter(u=>u.action==='render');
  if(!units.length){
    notice('렌더할 단위가 없습니다. 이미 최신이거나 선택이 비었습니다.');
    return;
  }
  notice('렌더 작업 시작 · '+units.length+'단위…');
  job=await api('/projects/'+encodeURIComponent(project.id)+'/jobs',{
    method:'POST',
    body:{expected_revision:project.revision,selection,plan_sha256:plan.plan_sha256},
    key:uuid(),
  });
  scheduleJobPoll();
  draw();
}

async function renderNext(){
  if(!project)throw Error('프로젝트를 먼저 선택하세요.');
  const boxes=project.timeline?.boxes||[];
  if(!boxes.length)throw Error('타임라인에 클립이 없습니다.');
  const plan=await api('/projects/'+encodeURIComponent(project.id)+'/plan',{
    method:'POST',
    body:{expected_revision:project.revision,selection:{kind:'all'}},
  });
  const next=(plan.units||[]).find(u=>u.action==='render'&&u.kind==='box');
  if(!next?.box_id){
    notice('다음에 렌더할 클립이 없습니다.');
    return;
  }
  await renderSelection({kind:'boxes',ids:[next.box_id]});
}

async function renderRemaining(){
  await renderSelection({kind:'all'});
}

async function cancelJob(){
  if(!job?.id)return;
  notice('작업 취소 요청…');
  job=await api('/jobs/'+encodeURIComponent(job.id)+'/cancel',{method:'POST',body:{}});
  notice('취소를 요청했습니다.');
  draw();
  scheduleJobPoll();
}

function artifactCards(parent){
  const arts=job?.artifacts||[];
  if(!arts.length)return;
  parent.append(el('h3','결과'));
  for(const art of arts){
    const box=el('article',undefined,'asset');
    const label=(art.kind||'artifact')+(art.unit_id?' · '+art.unit_id:'')+(art.frames?' · '+art.frames+'f':'');
    box.append(el('strong',label));
    if(art.download_url){
      if(String(art.kind||'').includes('video')||art.frames){
        const video=el('video');video.controls=true;video.playsInline=true;video.src=art.download_url;
        video.className='preview';box.append(video);
      }
      const link=el('a','내려받기');link.href=art.download_url;link.download='';link.className='download';
      box.append(link);
    }
    parent.append(box);
  }
}

function drawList(parent){
  parent.append(el('h3','프로젝트'));
  if(!projects.length){
    parent.append(el('p','아직 Continuity 프로젝트가 없습니다. 아래에서 새 타임라인을 만드세요.','hint'));
    return;
  }
  const list=el('div',undefined,'list');
  for(const item of projects){
    const b=button(item.name||item.id,async()=>{
      notice('프로젝트 여는 중…');
      await loadProject(item.id);
      notice('«'+(project.name||project.id)+'» · rev '+project.revision);
      draw();
      scheduleJobPoll();
    });
    if(project?.id===item.id)b.setAttribute('aria-current','true');
    const meta=el('small',(item.profile||'')+' · rev '+(item.revision??'?')+(item.active_job?' · 작업 중':''));
    b.append(el('br'),meta);
    list.append(b);
  }
  parent.append(list);
}

function drawCreate(parent){
  parent.append(el('h3','새 타임라인'));
  field(parent,'name','프로젝트 이름','text',{placeholder:'예: 지하철 이어가기'});
  field(parent,'prompt','첫 클립 프롬프트','area',{required:true,placeholder:'누가 무엇을 하는지 영어로 적으세요.'});
  field(parent,'frames','첫 클립 길이','select',{items:FRAME_CHOICES});
  parent.append(button('프로젝트 만들기',createProject));
  parent.append(el('p','프로필은 준비된 Continuity 렌더 프로필(기본 native-turbo4-mainpc)을 씁니다.','hint'));
}

function drawProject(parent){
  if(!project)return;
  parent.append(el('h3',project.name||project.id));
  parent.append(el('p','rev '+project.revision+' · '+(project.profile||'')+' · '+(project.sequence||''),'hint'));
  const boxes=project.timeline?.boxes||[];
  if(!boxes.length)parent.append(el('p','클립이 없습니다.','hint'));
  else{
    const list=el('div',undefined,'list');
    boxes.forEach((box,idx)=>{
      const row=el('div',undefined,'queue-row');
      row.append(el('span',String(idx+1),'queue-position'));
      const body=el('div');
      body.append(el('strong',box.id+(box.cut?' · CUT':' · CONTINUE')));
      body.append(el('small',(box.frames||'?')+'f · '+(box.prompt||'(빈 프롬프트)').slice(0,160)));
      row.append(body);
      list.append(row);
    });
    parent.append(list);
  }

  parent.append(el('h3','클립 추가'));
  field(parent,'clipPrompt','클립 프롬프트','area',{placeholder:'이어질 행동 또는 새 컷 장면'});
  field(parent,'clipFrames','클립 길이','select',{items:FRAME_CHOICES});
  const cutLabel=el('label',undefined,'writer-option');
  const cut=el('input');cut.type='checkbox';cut.checked=!!draft.cut;
  cut.onchange=()=>{draft.cut=cut.checked};
  cutLabel.append(cut,el('span','컷 전환 (Continue 아님)'));
  parent.append(cutLabel);
  parent.append(button('클립 추가',addClip));

  const actions=el('div',undefined,'actions');
  actions.append(
    button('다음 클립 렌더',renderNext),
    button('남은 클립 전부 렌더',renderRemaining),
    button('프로젝트 목록으로',async()=>{stopPoll();project=null;job=null;await refreshProjects();draw()}),
  );
  parent.append(actions);
  parent.append(el('p','렌더는 Continuity Timeline API(`/h3c/api/v1`)를 사용합니다. 데스크톱 Open Studio 경로와 프로젝트 저장소를 공유합니다.','hint'));

  if(job){
    parent.append(el('h3','작업'));
    const progress=job.progress?((job.progress.completed??0)+' / '+(job.progress.total??'?')+(job.progress.current?' · '+job.progress.current:'')):'';
    parent.append(el('p',job.state+(progress?' · '+progress:''),'hint'));
    if(job.error?.message)parent.append(el('p',job.error.message,'failure-reason'));
    if(['accepted','queued','running'].includes(job.state))parent.append(button('작업 취소',cancelJob));
    artifactCards(parent);
  }
}

function draw(){
  const shell=$('#shell');
  shell.replaceChildren();
  const status=el('section',undefined,'project-panel');
  status.append(el('strong','연결'));
  const profile=readyProfile();
  status.append(el('p',
    (caps?'API ok':'API …')+' · 렌더 '+(caps?.readiness?.render?'가능':'불가')
    +(profile?(' · '+profile.id+(profile.ready?' ready':' not-ready')):''),
    'hint'));
  status.append(button('상태 새로고침',async()=>{await refreshCaps();await refreshProjects();if(project?.id)await loadProject(project.id);draw();scheduleJobPoll()}));
  shell.append(status);

  if(project)drawProject(shell);
  else{
    drawList(shell);
    drawCreate(shell);
  }
}

async function boot(){
  try{
    await refreshCaps();
    await refreshProjects();
    draw();
  }catch(err){
    notice(err.message||String(err));
    $('#shell').replaceChildren(el('p','Continuity(`/h3c/api/v1`)에 닿지 못했습니다. 사이드카 설치와 Comfy 기동을 확인하세요.','failure-reason'));
  }
}

boot();
