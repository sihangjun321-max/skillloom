import {desk, credentials, team, profiles, boot} from './workspace.js';
const $ = id => document.getElementById(id);
const escapeHTML = value => String(value ?? '').replace(/[&<>"']/g, c =>
  ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
const pretty = value => JSON.stringify(value, null, 2);
const paths = {
  start:'M6 4v16l14-8Z', end:'M5 5h14v14H5z',
  python:'M7 7l-5 5 5 5m10-10 5 5-5 5M14 4l-4 16',
  llm:'M10 3q0 8-8 9 8 1 8 9 1-8 9-9-8-1-9-9ZM19 2v6m-3-3h6M20 17v4m-2-2h4',
  skill:'M12 2 3 7v10l9 5 9-5V7zm-9 5 9 5 9-5m-9 5v10M7 5l9 5',
  condition:'M12 2 2 12l10 10 10-10ZM10 10a2 2 0 1 1 3 1.8q-1 .3-1 1.2m0 3v.1',
  branch:'M6 7v10m0-3q0-4 5-4h1q5 0 5-4M6 3a2 2 0 1 0 .01 0m0 14a2 2 0 1 0 .01 0M17 2a2 2 0 1 0 .01 0',
  parallel:'M3 12h4q3 0 3-3V8q0-3 3-3h8m-4-3 4 3-4 3M7 12q3 0 3 3v1q0 3 3 3h8m-4-3 4 3-4 3',
  down:'m6 9 6 6 6-6', search:'M10 3a7 7 0 1 0 .01 0M15 15l6 6',
  help:'M12 2a10 10 0 1 0 .01 0M9 9a3 3 0 1 1 4.5 2.6Q12 12 12 14m0 3v.1',
  plus:'M5 12h14M12 5v14',minus:'M5 12h14',
  move:'M12 2v20M2 12h20M9 5l3-3 3 3m-6 14 3 3 3-3M5 9l-3 3 3 3m14-6 3 3-3 3',
  fit:'M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6',
  undo:'M9 4 3 10l6 6M3 10h10q8 0 8 9',
  redo:'m15 4 6 6-6 6m6-6H11q-8 0-8 9',
  download:'M12 3v12m-5-5 5 5 5-5M3 15v6h18v-6',
  upload:'M12 15V3M7 8l5-5 5 5M3 15v6h18v-6',
  check:'M4 12l5 5L20 6', trash:'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15m-8 4v7m4-7v7',
  grip:'M9 5v.4M15 5v.4M9 12v.4M15 12v.4M9 19v.4M15 19v.4',
};
const icon = (name, size=17) => '<svg aria-hidden="true" width="'+size+'" height="'+size+
  '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="'+(name==='grip'?3:1.8)+
  '" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[name]+'"/></svg>';
paths.play = paths.start;
paths.box = paths.skill;
paths.workflow = paths.parallel;
paths.join = 'M3 4h4q3 0 3 4t3 4h8M3 20h4q3 0 3-4t3-4m4-4 4 4-4 4';
paths.iterate = 'M3 11a9 9 0 1 1 2 7M3 4v7h7';
paths.wait = 'M12 2a10 10 0 1 0 .01 0M12 6v6l4 2';
paths.approval = 'M5 3h14v18H5zM8 12l3 3 5-6';
paths.business = 'M4 7h16v13H4zM9 7V4h6v3M4 12h16M12 10v4';
paths.http = 'M12 2a10 10 0 1 0 .01 0M2 12h20M12 2q-9 10 0 20 9-10 0-20';
paths.mcp = 'M8 3v5m8-5v5M5 8h14v3a7 7 0 0 1-14 0zM12 18v4';
document.querySelectorAll('[data-i]').forEach(el => el.outerHTML = icon(el.dataset.i));

const types = {
  start:['开始','Start','#078861','#def6ec','接收工作流输入'],
  end:['结束','End','#db643e','#ffece3','返回最终结果'],
  python:['Python 脚本','Python','#346fda','#e6efff','Python 3'],
  llm:['LLM 模型','LLM','#8451d2','#f1eaff','调用语言模型'],
  skill:['Skill 技能','Skill','#be7911','#fff0ce','复用已导出的 Skill'],
  condition:['判断','If / Else','#cb5292','#fbe7f3','条件判断'],
  branch:['分支','Switch','#257f9d','#dff4f8','按值选择路径'],
  parallel:['并行','Parallel','#6459d6','#eeebff','并行执行'],
  join:['汇合','Join','#3169aa','#e7f2ff','等待选中分支'],
  iterate:['有界迭代','Loop','#2479aa','#e6f5ff','满足条件后停止'],
  approval:['人工审批','Review','#ac602b','#fff2da','等待所有者审批'],
  wait:['定时等待','Wait','#8861a8','#f4ebfd','到期继续'],
  business:['业务服务','Service','#107676','#def6f5','调用已注册服务'],
  http:['HTTP 请求','HTTP','#2267af','#e5f2ff','请求外部接口'],
  mcp:['MCP 工具','MCP','#8b4a97','#f6e9fb','调用远程工具'],
};
const theme = t => '--tone:'+types[t][2]+';--pale:'+types[t][3];
const tile = t => '<span class="tile" style="'+theme(t)+'">'+icon(t,20)+'</span>';
const defaults = {
  http:{url:'',method:'GET',timeout:30,headers:'{}',query:'{}'},
  mcp:{url:'',tool:'',timeout:30,arguments:''},
  python:{code:'result = data'}, llm:{model:'gpt-4o-mini',prompt:'请总结以下内容：\n{{data}}'},
  condition:{expression:'bool(data)'},branch:{expression:'data["category"]',cases:['A','B']},
  iterate:{code:'result = data + 1',until:'data >= 3',rounds:5},
  wait:{seconds:60}, approval:{message:'请核对输入后审批'}, business:{service:'sha256',config:{}},
};
const demo = await (await fetch('/demo.json')).json();
const example = {flow:demo, input:'"更新后无法登录，点击订单页面就闪退，希望尽快修复。"'};
const key = 'skillloom.v1';
const canvas = $('canvas');
const width = 184;
const past = [], future = [];
let flow, input, selected, pending, run, busy=false, error='', logs=false, importing=null, toolMode=false;
let tx=0, ty=0, scale=1, drag, mapArea, timer;
const node = id => flow.nodes.find(n => n.id === id);
const current = () => JSON.stringify({flow,input,checkout:desk.checkout});
const startNode = () => flow.nodes.find(n => n.type==='start');
const ports = n => {
  if(n.type==='end') return [];
  if(n.type==='condition') return ['true','false'];
  if(n.type==='branch') return [...n.cases,'default'];
  return ['out'];
};
// Match the top-left layout in proposal.layout, including the default port.
const height = n => ports(n).length>1 ? 72+ports(n).length*27 : 106;
function separateOverlaps(nodes) {
  const placed=[];
  for(const n of [...nodes].sort((a,b)=>a.y-b.y)) {
    for(const p of placed) {
      if(Math.abs(p.x-n.x)<width && n.y<p.y+height(p) && p.y<n.y+height(n)) n.y=p.y+height(p)+44;
    }
    placed.push(n);
    placed.sort((a,b)=>a.y-b.y);
  }
}
const portY = (n,i) => ports(n).length>1 ? 76+i*27 : height(n)/2;
function notify(message) {
  clearTimeout(timer);
  $('toast').hidden=false;
  $('toast').textContent=message;
  timer=setTimeout(()=>$('toast').hidden=true,3500);
}
function saveLocal() {
  if(team) {$('saved').textContent='团队模式 · 手动保存';return;}
  try {
    localStorage.setItem(key,current());
    $('saved').innerHTML=icon('check',14)+'已保存到本地';
  } catch {
    $('saved').textContent='本地空间不足，请下载 JSON';
  }
}
function checkpoint() {
  if (past.at(-1)!==current()) past.push(current());
  if (past.length>60) past.shift();
  future.length=0;
}
function changed() {
  run=null; error=''; logs=false;
  saveLocal(); render();
}
function replaceProject(project,imported=false) {
  flow=structuredClone(project.flow);
  desk.checkout=project.checkout;
  if(imported) separateOverlaps(flow.nodes);
  input=project.input;
  pending=null;
  selected=startNode()?.id || flow.nodes[0]?.id;
  changed(); fit();
}
function restore(from,to) {
  if (!from.length) return;
  to.push(current());
  replaceProject(JSON.parse(from.pop()));
}
function newProject(project) {
  if(!confirm('替换当前草稿？可使用撤销恢复，重要流程建议先下载 JSON。')) return;
  checkpoint(); replaceProject(project,true);
}
function palette() {
  $('types').replaceChildren();
  const query=$('search').value.trim().toLowerCase();
  for(const [title,list] of [['基础节点',['start','end']],['任务节点',['python','llm','skill','http','mcp']],['流程控制',['condition','branch','parallel','join','iterate']],['工作区专用',['approval','wait','business']]]) {
    const matches=list.filter(t=>[t,...types[t]].join(' ').toLowerCase().includes(query));
    if(!matches.length) continue;
    $('types').insertAdjacentHTML('beforeend','<div class="group">'+title+'</div>');
    for(const t of matches) {
      const b=document.createElement('button');
      b.className='palette'; b.draggable=true; b.title=types[t][0];
      b.innerHTML=tile(t)+'<span class="label">'+types[t][0]+'</span>'+icon('grip',14);
      b.ondragstart=e=>e.dataTransfer.setData('application/skillloom',t);
      b.onclick=()=>add(t);
      $('types').append(b);
    }
  }
}
function add(type, point) {
  if(!Object.hasOwn(types,type)) return;
  const exists=flow.nodes.find(n=>n.type===type);
  if(['start','end'].includes(type) && exists) {
    select(exists.id); fit(); notify('每个流程只有一个'+types[type][0]+'节点'); return;
  }
  const id=type+'_'+crypto.randomUUID().slice(0,5);
  const x=Math.round((point?.x ?? (canvas.clientWidth/2-tx)/scale)-width/2);
  let y=Math.round((point?.y ?? (canvas.clientHeight/2-ty)/scale)-53);
  if(!point) while(flow.nodes.some(n=>Math.abs(n.x-x)<width+5 && n.y<y+120 && n.y+height(n)>y-10)) y+=140;
  checkpoint();
  flow.nodes.push({id,type,label:types[type][0],x,y,...structuredClone(defaults[type]||{})});
  if(type==='llm' && profiles[0]?.preferred) applyProfile(node(id),profiles[0]);
  selected=id; pending=null; changed();
  if(!point) fit();
}
function remove(id) {
  checkpoint();
  flow.nodes=flow.nodes.filter(n=>n.id!==id);
  flow.edges=flow.edges.filter(e=>e.source!==id && e.target!==id);
  selected=startNode()?.id||flow.nodes[0]?.id;
  pending=null; changed();
}
function connect(target) {
  if(!pending) return;
  const {source,port}=pending;
  pending=null;
  if(source===target || node(target)?.type==='start') {render();return;}
  const old=e=>e.source===source && e.port===port;
  if(flow.edges.some(e=>old(e) && e.target===target)){render();return;}
  checkpoint();
  if(node(source).type!=='parallel') flow.edges=flow.edges.filter(e=>!old(e));
  flow.edges.push({source,port,target});
  changed();
}
function select(id) {
  selected=id; logs=false; pending=null; render();
}
function bounds() {
  const nodes=flow.nodes;
  if(!nodes.length) return {x:0,y:0,w:width,h:106};
  const x=Math.min(...nodes.map(n=>n.x)), y=Math.min(...nodes.map(n=>n.y));
  return {x,y,w:Math.max(...nodes.map(n=>n.x+width))-x,h:Math.max(...nodes.map(n=>n.y+height(n)))-y};
}
function transform() {
  $('plane').style.transform='translate('+tx+'px,'+ty+'px) scale('+scale+')';
  canvas.style.backgroundPosition=tx+'px '+ty+'px';
  canvas.style.backgroundSize=(19*scale)+'px '+(19*scale)+'px';
  $('zoom').textContent=Math.round(scale*100)+'%';
  minimap();
}
function fit() {
  const {x,y,w,h}=bounds();
  scale=Math.max(.24,Math.min(1.25,(canvas.clientWidth-58)/w,(canvas.clientHeight-170)/h));
  tx=(canvas.clientWidth-w*scale)/2-x*scale;
  ty=(canvas.clientHeight-h*scale)/2-y*scale-8;
  transform();
}
function zoom(s,x=canvas.clientWidth/2,y=canvas.clientHeight/2) {
  s=Math.min(2,Math.max(.22,s));
  tx=x-(x-tx)*s/scale; ty=y-(y-ty)*s/scale;
  scale=s; transform();
}
function minimap() {
  const {x,y,w,h}=bounds();
  const m=Math.min(142/w,74/h);
  const ox=(152-w*m)/2-x*m,oy=(84-h*m)/2-y*m;
  mapArea={m,ox,oy};
  const rect=(x,y,w,h,color)=>'<rect x="'+x+'" y="'+y+'" width="'+w+'" height="'+h+'" rx="3" fill="'+color+'"/>';
  $('map').innerHTML=rect(ox-tx*m/scale,oy-ty*m/scale,canvas.clientWidth*m/scale,canvas.clientHeight*m/scale,'#eff4f3')+
    flow.nodes.map(n=>rect(ox+n.x*m,oy+n.y*m,width*m,height(n)*m,n.id===selected?'#49b798':'#bfcfce')).join('');
}
function drawWires() {
  $('edges').innerHTML=flow.edges.map((e,i)=>{
    const a=node(e.source), b=node(e.target);
    if(!a || !b) return '';
    const x=a.x+width, y=a.y+portY(a,ports(a).indexOf(e.port)), xx=b.x, yy=b.y+height(b)/2;
    const d=Math.max(36,Math.abs(x-xx)*.53);
    const path='M'+x+','+y+' C'+(x+d)+','+y+' '+(xx-d)+','+yy+' '+xx+','+yy;
    const live=run?.trace.some(t=>t.id===e.source && t.port===e.port);
    return '<path class="hit" data-edge="'+i+'" d="'+path+'"><title>编辑映射或删除连接</title></path>'+
      '<path class="wire '+(live?'live':'')+(e.mapping?' mapped':'')+'" d="'+path+'"/>'+
      '<path class="arrow" fill="'+(live?'#18a882':'#9eaeaf')+'" d="M'+(xx-10)+' '+yy+' l-7 -4v8Z"/>';
  }).join('');
}
function drawNodes() {
  $('nodes').innerHTML=flow.nodes.map(n=>{
    const info=types[n.type], status=run?.trace.find(t=>t.id===n.id)?.status;
    const labels={start:'JSON 输入',parallel:flow.edges.filter(e=>e.source===n.id).length+' 条并行路径',
      http:(n.method||'GET')+' · '+(n.url||'待配置'),mcp:n.tool||'待选择工具',
      llm:n.model,skill:n.workflow?.name||('instructions' in n?'SKILL.md':'待导入 Skill'),end:'JSON 输出'};
    const outputs=ports(n);
    const port=(side,y,label,linked)=>'<button class="port '+side+(linked?' linked':'')+
      (pending?.source===n.id && pending.port===label?' pending':'')+'" style="top:'+y+'px" data-port="'+
      escapeHTML(label)+'" title="'+(side==='in'?'输入':'连接 '+escapeHTML(label))+'"></button>';
    return '<div class="node '+(n.id===selected?'selected ':'')+(status||'')+'" data-id="'+n.id+
      '" style="'+theme(n.type)+';left:'+n.x+'px;top:'+n.y+'px;width:'+width+'px;height:'+height(n)+'px">'+
      '<div class="nodeTitle">'+tile(n.type)+'<div><strong>'+escapeHTML(n.label||info[0])+'</strong><small>'+info[1]+'</small></div></div>'+
      (status==='ok'?'<span class="tick">'+icon('check',14)+'</span>':'')+
      (outputs.length<=1?'<div class="summary">'+escapeHTML(labels[n.type]||info[4])+'</div>':'')+
      (n.type==='start'?'':port('in',height(n)/2,'',flow.edges.some(e=>e.target===n.id)))+
      outputs.map((p,i)=>(outputs.length>1?'<span class="case" style="top:'+portY(n,i)+'px">'+escapeHTML(p)+'</span>':'')+
        port('out',portY(n,i),p,flow.edges.some(e=>e.source===n.id&&e.port===p))).join('')+'</div>';
  }).join('');
  $('hint').hidden=!pending;
  $('hint').textContent='选择目标节点的输入圆点 · Esc 取消';
  drawWires(); minimap();
}

function field(label,key,value,rows=0,code=false) {
  const attrs=' data-field="'+key+'" spellcheck="false" class="'+(code?'code':'')+'"';
  const text=escapeHTML(value);
  return '<label class="field">'+label+(rows?'<textarea rows="'+rows+'"'+attrs+'>'+text+'</textarea>':
    '<input'+attrs+' value="'+text+'">')+'</label>';
}
const note = text => '<p class="note">'+text+'</p>';
function applyProfile(n,p) {
  if(!p) {delete n.profile;return;}
  Object.assign(n,{profile:p.id,model:p.model,temperature:p.temperature,maxTokens:p.maxTokens});
}
function modelFields(n) {
  const builtin=desk.builtinCodex && n.profile===desk.builtinCodex.id;
  const missing=n.profile&&!builtin&&!profiles.some(p=>p.id===n.profile);
  return '<label class="field">模型配置<select id="provider"><option value="">环境变量</option>'+
    (builtin?'<option selected value="'+desk.builtinCodex.id+'">本机 Codex · 内置</option>':'')+
    (missing?'<option selected disabled>配置不可用，请重新选择</option>':'')+
    profiles.map(p=>'<option value="'+p.id+'" '+(p.id===n.profile?'selected':'')+'>'+escapeHTML(p.label)+'</option>').join('')+
    '</select></label><button id="manage">管理模型配置</button>'+field('模型 ID','model',n.model)+
    '<div class="pair">'+field('温度 · 0–2','temperature',n.temperature??'')+field('最大输出','maxTokens',n.maxTokens??'')+'</div>';
}
function networkFields(n) {
  const mcp=n.type==='mcp', method=n.method||'GET';
  const json=(key,label)=>field(label,key,typeof n[key]==='string'?n[key]:pretty(n[key]),3,true);
  let html=field(mcp?'MCP 地址 · Streamable HTTP':'请求地址 · 不含查询参数','url',n.url)+
    '<div class="pair">'+field(team?'连接名称 · 必填':'连接名称 · 可选','connection',n.connection)+
    field('超时 · 秒','timeout',n.timeout??30)+'</div>'+
    note('密钥仅在服务器的 SKILLLOOM_CONNECTIONS 中配置。节点内容会随工作流导出。');
  if(mcp) {
    html+='<button id="discover" class="outline">获取工具列表</button><div id="discovered"></div>'+
      field('工具名 · 可手动填写','tool',n.tool)+json('arguments','工具参数 · JSON 对象，留空传入 data')+
      note('优先返回 structuredContent，否则返回 content 数组。');
  } else {
    html+='<label class="field">请求方法<select data-field="method">'+
      ['GET','POST','PUT','PATCH','DELETE','HEAD'].map(m=>'<option '+(method===m?'selected':'')+'>'+m+'</option>').join('')+
      '</select></label>'+json('query','查询参数 · JSON 对象')+json('headers','请求头 · JSON 对象');
    if(!['GET','HEAD'].includes(method)||n.body) html+=json('body','请求体 · JSON，留空传入 data');
    html+=note('成功返回 status 和 body。非 2xx 响应会中止执行。');
  }
  return html+note('用完整的 JSON 字符串引用输入，如 {"id":"{{data.id}}"}。字段保留原类型。');
}
async function discoverTools(event) {
  const button=event.currentTarget, box=$('discovered'), n=node(selected);
  const request={type:'mcp',url:n.url,connection:n.connection,timeout:n.timeout};
  button.disabled=true;box.textContent='正在读取工具…';
  try {
    const {tools}=await post('api/mcp-tools',{node:request});
    if(!box.isConnected||Object.keys(request).some(k=>request[k]!==n[k])) return;
    if(!tools.length) {box.textContent='没有可用工具';return;}
    box.innerHTML='<label class="field">选择工具<select id="toolList"><option value="">请选择</option>'+
      tools.map((t,i)=>'<option value="'+i+'">'+escapeHTML(t.name)+'</option>').join('')+'</select></label><div></div>';
    $('toolList').onchange=e=>{
      const t=tools[e.target.value];
      if(!t) return;
      const input=$('details').querySelector('[data-field=tool]');
      input.value=t.name;input.dispatchEvent(new Event('input',{bubbles:true}));
      box.lastElementChild.innerHTML=note(escapeHTML(t.description))+'<details><summary>参数结构</summary><pre>'+
        escapeHTML(pretty(t.inputSchema))+'</pre></details>';
    };
  } catch(e) {box.textContent=e.message;}
  finally {button.disabled=false;}
}
function inspector(n) {
  if(!n) return note('在画布上选择节点，或从节点库添加。');
  let html='<div class="row">'+tile(n.type)+'<div><h2>'+types[n.type][0]+'</h2><div class="muted">ID · '+
    escapeHTML(n.id)+'</div></div><button id="delete" class="danger" title="删除节点">'+icon('trash')+'</button></div>'+
    field('节点名称','label',n.label||types[n.type][0]);
  if(n.type==='start') {
    if(desk.origin?.name===flow.name && desk.origin.examples?.length) {
      html+='<label class="field">初始测试用例 · 预期结果<select id="testExample"><option value="">选择输入</option>'+
        desk.origin.examples.map((s,i)=>'<option value="'+i+'" '+(pretty(s.input)===input?'selected':'')+'>'+
          (i+1)+' · '+escapeHTML(JSON.stringify(s.expected))+'</option>').join('')+'</select></label>';
    }
    html+=field('测试输入 · JSON','input',input,5,true)+note('支持字符串、数组和对象。测试输入不会打包进 Skill。')+
      '<div class="separator"></div><h2>Skill 信息</h2>'+field('名称','name',flow.name)+
      field('用途与触发场景','description',flow.description,4)+
      '<div class="separator"></div><h2>整次运行预算</h2><div class="pair">'+
      Object.entries({steps:'总步数',models:'模型请求',tokens:'输出预留',tools:'工具调用'}).map(([k,v])=>
        field(v,'budget-'+k,flow.budget?.[k]??({steps:500,models:30,tokens:65536,tools:60})[k])).join('')+
      '</div>'+note('嵌套和重试共享预算。每次模型请求按最大输出预留 token。');
  } else if(['http','mcp'].includes(n.type)) {
    html+=networkFields(n);
  } else if(n.type==='python') {
    html+=field('Python 3 脚本','code',n.code,11,true)+note('从 data 读取输入，将结果赋给 result。可用 inputs 按上游节点 ID 取值。脚本限时 30 秒。');
  } else if(n.type==='llm') {
    html+=modelFields(n)+field('提示词','prompt',n.prompt,5)+note('使用 {{data}} 引用输入。绑定的可执行技能将由模型按需调用。')+
      (n.tools||[]).map((t,i)=>'<details><summary>'+escapeHTML(t.name)+'</summary><pre>'+escapeHTML(pretty(t))+'</pre><button data-unbind="'+i+'">移除</button></details>').join('')+
      '<button class="outline" id="bind">绑定可执行 Skill</button>'+note('定义输出字段后，模型必须返回匹配的 JSON 对象。');
  } else if(n.type==='skill') {
    html+='<div class="separator"></div><h3>'+escapeHTML(n.workflow?.name || '复用 Skill')+'</h3>'+
      note(escapeHTML(n.workflow?.description || '选择 SkillLoom ZIP、工作流 JSON 或纯指令 SKILL.md。'))+
      '<button class="outline" id="attach">'+icon('upload')+'导入 Skill</button>'+
      (n.workflow?'<details><summary>查看嵌套工作流</summary><pre>'+escapeHTML(pretty(n.workflow))+'</pre></details>':'');
    if('instructions' in n) html+=modelFields(n)+field('SKILL.md','instructions',n.instructions,10,true)+
      note('指令和输入将发给模型。不会加载外部引用或执行技能目录中的脚本。');
  } else if(n.type==='iterate') {
    html+=field('每轮脚本','code',n.code,5,true)+field('停止表达式','until',n.until,3,true)+field('最多轮次','rounds',n.rounds)+note('上一轮结果传给 data。inputs["round"] 从 1 开始。达到上限仍未满足条件会报错。');
  } else if(n.type==='approval') html+=field('审批事项','message',n.message,4)+note('发布运行后，由所有者在运行详情里审批。');
  else if(n.type==='wait') html+=field('等待秒数','seconds',n.seconds)+note('无需保持浏览器打开，服务会在到期后继续。');
  else if(n.type==='business') {
    const origin=desk.origin?.name===flow.name?desk.origin:null;
    const options=origin?.bindings?.[n.id];
    if(Array.isArray(options)) {
      html+='<label class="field">绑定已授权服务<select data-field="service" '+(options.length?'':'disabled')+'>'+
        '<option value="">待绑定</option>'+options.map(s=>'<option '+(s===n.service?'selected':'')+'>'+escapeHTML(s)+'</option>').join('')+
        '</select></label><pre>'+escapeHTML(origin.operations[n.id])+'</pre>'+
        note(options.length?'选择后请保存草稿。':'暂无匹配的授权服务。接入后重新打开最新草稿即可匹配。');
    } else html+=field('服务 ID','service',n.service)+note('可用服务 · '+escapeHTML(desk.services.join('、')));
    html+='<button class="outline" id="serviceConfig">配置服务参数</button><pre>'+escapeHTML(pretty(n.config??{}))+'</pre>';
  }
  else if(n.type==='condition'||n.type==='branch') {
    if(n.type==='branch') html+=field('分支值 · 英文逗号分隔','cases',n.cases.join(', '));
    if(!n.rules) html+=field('Python 表达式','expression',n.expression,4,true);
    html+=note(n.type==='branch'?'按顺序首条命中，未匹配时走 default。':'条件成立走 true，否则走 false。')+
      '<button class="outline" id="rules">可视化条件</button>'+(n.rules?'<pre>'+escapeHTML(pretty(n.rules))+'</pre>':'');
  } else {
    html+=note(n.type==='parallel'?'从右侧同一个圆点连接至少两个任务。各任务并发执行，后续汇合节点会等待所有选中路径完成。':
      '返回上游结果。若多路同时到达，按上游节点 ID 汇总为 JSON 对象。');
  }
  const sources=flow.edges.filter(e=>e.target===n.id).map(e=>e.source);
  if(['start','end','llm','join'].includes(n.type)) html+='<div class="separator"></div><button class="outline" id="schema">字段类型与必填项</button>'+
    (n.fields?'<pre>'+escapeHTML(pretty(n.fields))+'</pre>':'');
  if(n.type==='join') html+='<h3>参与分支与输出</h3><pre>'+escapeHTML(pretty(flow.edges.filter(e=>e.target===n.id).map(e=>({from:e.source,fields:e.mapping||'$'}))))+'</pre>';
  const src=desk.origin;
  if(src?.name===flow.name && src.sourceMap[n.id]) html+='<h3>SKILL.md · 初始来源</h3><pre>'+
    escapeHTML(src.sourceMap[n.id].map(k=>k+'  '+src.source.split('\n')[k-1]).join('\n'))+'</pre>';
  if(sources.length) html+='<h3>上游 ID</h3><code>'+escapeHTML(sources.join(', '))+'</code>';
  if(!['approval','wait','business'].includes(n.type)) html+='<div class="separator"></div><button class="outline" id="debug">单节点调试</button>';
  const record=run?.trace.find(t=>t.id===n.id);
  if(record) html+='<h3>本次输出</h3><pre>'+escapeHTML(pretty(record.output)??'未选中该路径')+'</pre>';
  return html;
}
function info() {
  if(busy) return note('正在本机运行工作流…');
  if(error) return '<div class="error">'+escapeHTML(error)+'</div>'+note('请检查报错的节点，修改后重新运行。');
  if(!run) return note('点击「运行验证」后在此查看输出和各节点耗时。');
  const skipped=run.trace.filter(t=>t.status==='skipped').length;
  return '<div class="success">验证通过 · '+run.duration+' ms</div><h2>最终输出</h2><pre>'+
    escapeHTML(pretty(run.output))+'</pre>'+(skipped?'<p class="notice">本次输入跳过 '+skipped+' 个节点。建议再测试其他分支。</p>':'')+
    '<details><summary>预算与工具记录</summary><pre>'+escapeHTML(pretty({usage:run.usage,events:run.events}))+'</pre></details><h3>执行明细</h3>'+run.trace.map(t=>'<details><summary><span>'+
      (t.status==='ok'?Math.round(t.end-t.start)+' ms':'跳过')+'</span>'+escapeHTML(node(t.id).label||t.id)+
      '</summary><pre>'+escapeHTML(pretty(t.output)??'未选中该路径')+'</pre></details>').join('');
}
function status() {
  $('filename').textContent=flow.name || '未命名工作流';
  $('canvasVersion').textContent=desk.canvasLabel(flow.name);
  $('badge').textContent=flow.nodes.length+' 个节点 · '+(busy?'运行中':error?'验证失败':run?'验证通过':'待验证');
  $('badge').className='float '+(busy?'busy':error?'fail':run?'ok':'');
  $('undo').disabled=!past.length;
  $('redo').disabled=!future.length;
  $('run').disabled=busy;
  $('export').disabled=!run || busy;
  $('export').title=run?'下载可运行的 Skill ZIP':'运行成功后可导出';
}
function render() {
  status(); drawNodes();
  $('logs').classList.toggle('active',logs);
  $('edit').classList.toggle('active',!logs);
  $('details').innerHTML=logs?info():inspector(node(selected));
  if($('delete')) $('delete').onclick=()=>remove(selected);
  if($('testExample')) $('testExample').onchange=e=>{
    if(e.target.value==='') return;
    checkpoint();input=pretty(desk.origin.examples[+e.target.value].input);changed();
  };
  if($('attach')) $('attach').onclick=()=>openFile(selected);
  if($('bind')) $('bind').onclick=()=>openFile(selected,true);
  if($('debug')) $('debug').onclick=()=>desk.debug(node(selected),input);
  if($('discover')) $('discover').onclick=discoverTools;
  if($('manage')) $('manage').onclick=()=>$('models').click();
  if($('provider')) $('provider').onchange=e=>{
    checkpoint();applyProfile(node(selected),profiles.find(p=>p.id===e.target.value));changed();
  };
  if($('serviceConfig')) $('serviceConfig').onclick=()=>desk.config(node(selected));
  if($('rules')) $('rules').onclick=()=>desk.rules(node(selected));
  if($('schema')) $('schema').onclick=()=>desk.schema(node(selected));
  document.querySelectorAll('[data-unbind]').forEach(b=>b.onclick=()=>{
    checkpoint();node(selected).tools.splice(Number(b.dataset.unbind),1);changed();
  });
}
$('details').addEventListener('input',e=>{
  const key=e.target.dataset.field;
  if(!key) return;
  if(!e.target.dataset.changed) {checkpoint();e.target.dataset.changed='1';}
  const n=node(selected), v=e.target.value;
  if(key==='input') {input=v;if($('testExample')) $('testExample').value='';}
  else if(key==='name'||key==='description') flow[key]=v;
  else if(key.startsWith('budget-')) (flow.budget??={})[key.slice(7)]=Number(v);
  else if(['maxTokens','temperature','seconds','rounds','timeout'].includes(key)) {
    if(v==='') delete n[key]; else n[key]=Number(v);
  }
  else if(key==='cases') n.cases=v.split(/[,，]/).map(s=>s.trim()).filter(Boolean);
  else n[key]=v;
  if($('discovered')&&['url','connection','timeout'].includes(key)) $('discovered').replaceChildren();
  if(key==='method') {changed();return;}
  pending=null; run=null; error='';
  saveLocal(); status(); drawNodes();
});
$('details').addEventListener('change',e=>{
  if(e.target.dataset.field!=='cases') return;
  flow.edges=flow.edges.filter(edge=>edge.source!==selected||ports(node(selected)).includes(edge.port));
  saveLocal(); drawNodes();
});
function point(e) {
  const r=canvas.getBoundingClientRect();
  return {x:(e.clientX-r.left-tx)/scale,y:(e.clientY-r.top-ty)/scale};
}
canvas.ondragover=e=>e.preventDefault();
canvas.ondrop=e=>{e.preventDefault();add(e.dataTransfer.getData('application/skillloom'),point(e));};
canvas.onpointerdown=e=>{
  if(e.button!==0 || e.target.closest('.float')) return;
  const card=e.target.closest('.node'), id=card?.dataset.id;
  const port=e.target.closest('.port');
  const edge=e.target.dataset.edge;
  if(edge!==undefined) {
    pending=null; desk.edge(flow.edges[Number(edge)]); return;
  }
  if(port) {
    e.preventDefault();
    if(port.classList.contains('in')) {if(pending) connect(id);else notify('先选择上游节点的输出圆点');return;}
    pending={source:id,port:port.dataset.port}; drawNodes(); return;
  }
  if(id && pending && id!==pending.source) {connect(id);return;}
  if(id) select(id);
  else {pending=null;drawNodes();}
  const n=node(id);
  drag={id,x:e.clientX,y:e.clientY,left:n?.x??tx,top:n?.y??ty};
  canvas.setPointerCapture(e.pointerId);
};
canvas.onpointermove=e=>{
  if(pending) {
    drawWires();
    const a=node(pending.source), p=point(e);
    const y=a.y+portY(a,ports(a).indexOf(pending.port));
    $('edges').insertAdjacentHTML('beforeend','<path class="wire live" stroke-dasharray="5 4" d="M'+
      (a.x+width)+' '+y+' L'+p.x+' '+p.y+'"/>');
  }
  if(!drag) return;
  const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
  if(drag.id) {
    if(!drag.moved && Math.hypot(dx,dy)<3) return;
    if(!drag.moved) checkpoint();
    drag.moved=true;
    const n=node(drag.id);
    n.x=Math.round(drag.left+dx/scale); n.y=Math.round(drag.top+dy/scale);
    run=null; error=''; status(); drawNodes();
  } else {
    tx=drag.left+dx; ty=drag.top+dy; transform();
  }
};
canvas.onpointerup=e=>{
  if(pending) {
    const target=document.elementFromPoint(e.clientX,e.clientY)?.closest('.node')?.dataset.id;
    if(target && target!==pending.source) connect(target);
  }
  if(drag?.moved) {saveLocal();render();}
  drag=null;
};
canvas.onpointercancel=()=>{drag=null;pending=null;saveLocal();render();};
canvas.addEventListener('wheel',e=>{
  e.preventDefault();
  const r=canvas.getBoundingClientRect();
  zoom(scale*Math.exp(-e.deltaY*.0018),e.clientX-r.left,e.clientY-r.top);
},{passive:false});
$('map').onclick=e=>{
  const p=new DOMPoint(e.clientX,e.clientY).matrixTransform($('map').getScreenCTM().inverse());
  const {ox,oy,m}=mapArea;
  tx=canvas.clientWidth/2-(p.x-ox)/m*scale;
  ty=canvas.clientHeight/2-(p.y-oy)/m*scale;
  transform();
};
$('more').onclick=()=>zoom(scale*1.15);
$('less').onclick=()=>zoom(scale/1.15);
$('zoom').onclick=()=>zoom(1);
$('fit').onclick=fit;
$('undo').onclick=()=>restore(past,future);
$('redo').onclick=()=>restore(future,past);
$('search').oninput=palette;
$('logs').onclick=()=>{logs=true;render();};
$('edit').onclick=()=>{logs=false;render();};
$('help').onclick=()=>$('guide').showModal();
document.onkeydown=e=>{
  if(e.key==='Escape') {pending=null;drag=null;drawNodes();desk.closeMenu();}
  if(e.target.matches('input,textarea,select')||document.querySelector('dialog[open]')) return;
  if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='z') {
    e.preventDefault(); $(e.shiftKey?'redo':'undo').click();
  }
  if(e.key==='Delete' && selected) remove(selected);
};

async function post(path,body,signal) {
  const response=await fetch('/'+path,{method:'POST',headers:credentials(),signal,
    body:body instanceof File?body:JSON.stringify(body)});
  if(!response.ok) throw Error((await response.json()).error || '请求失败，请刷新');
  return path==='export'?response.blob():response.json();
}
function download(blob,name) {
  const link=document.createElement('a');
  link.href=URL.createObjectURL(blob);link.download=name;link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),10000);
}
function openFile(id=null,tool=false) {
  toolMode=tool;
  $('file').accept=id&&!tool?'.json,.zip,.md':'.json,.zip';
  importing=id; $('file').value=''; $('file').click();
}
function checkImport(f,depth=0) {
  if(depth>4 || typeof f?.name!=='string'||typeof f.description!=='string'||!Array.isArray(f.nodes)||
    f.nodes.length>100||!Array.isArray(f.edges)||f.edges.length>500) throw Error('无效的工作流');
  for(const n of f.nodes) {
    if(!Object.hasOwn(types,n.type)||!/^([a-zA-Z][\w-]*)$/.test(n.id)||typeof n.id!=='string'||
       !Number.isFinite(n.x)||!Number.isFinite(n.y)||
       (n.type==='branch' && (!Array.isArray(n.cases)||!n.cases.every(c=>typeof c==='string')))) throw Error('节点格式不正确');
    if(n.type==='skill' && n.workflow) checkImport(n.workflow,depth+1);
  }
  if(f.edges.some(e=>!e||typeof e.port!=='string')) throw Error('连线格式不正确');
}
$('file').onchange=async()=>{
  const file=$('file').files[0];
  if(!file) return;
  try {
    if(file.size>4194304) throw Error('文件超过 4 MiB');
    if(importing && !toolMode && /\.md$/i.test(file.name)) {
      const instructions=await file.text();
      checkpoint();
      const n=node(importing);
      delete n.workflow;
      Object.assign(n,{instructions,model:n.model||defaults.llm.model});
      if(!n.profile && profiles[0]?.preferred) applyProfile(n,profiles[0]);
      changed();return;
    }
    const f=file.name.toLowerCase().endsWith('.zip')?await post('unpack',file):JSON.parse(await file.text());
    checkImport(f);
    if(importing) {
      checkpoint();
      const n=node(importing);
      if(toolMode) {(n.tools??=[]).push(f);changed();return;}
      delete n.instructions;delete n.model;delete n.profile;delete n.temperature;delete n.maxTokens;
      n.workflow=f;changed();
    }
    else newProject({flow:f,input:'{}'});
    notify('请在运行前检查导入的脚本和嵌套流程');
  } catch(e) {notify(e.message);}
};
document.onclick=e=>{if(!e.target.closest('#files,#switcher')) desk.closeMenu();};
$('new').onclick=()=>newProject({flow:{name:'my-workflow',description:'',nodes:[
  {type:'start',id:'start',x:0,y:0},{type:'end',id:'end',x:520,y:0}],edges:[]},input:'{}'});
$('sample').onclick=()=>newProject(example);
$('save').onclick=()=>download(new Blob([pretty(flow)],{type:'application/json'}),flow.name+'.json');
$('load').onclick=()=>openFile();
$('run').onclick=async()=>{
  if(busy) return;
  let value;
  try {value=JSON.parse(input);} catch {notify('请在开始节点填写合法 JSON，字符串须加双引号');return;}
  if(!confirm('仅运行你信任的工作流。脚本可访问文件与网络，模型、HTTP 和 MCP 会向外部服务发数据，可能产生写入。确认运行？')) return;
  const snapshot=current();
  busy=true; logs=true; run=null; error=''; render();
  try {
    const response=await post('run',{flow,input:value});
    if(snapshot===current()) run=response;
    else notify('流程已更改，已丢弃旧结果');
  } catch(e) {
    if(snapshot===current()) error=e.message;
  } finally {
    busy=false; render();
  }
};
$('export').onclick=async()=>{
  const name=flow.name,proof=run?.proof;
  try {
    const blob=await post('export',{flow,proof});
    if(proof===run?.proof) download(blob,name+'.zip');
  } catch(e) {notify(e.message);run=null;render();}
};
await boot({post,escapeHTML,render,checkImport,notify,saveLocal,separateOverlaps,download,select,
  project:()=>({flow,input}),load:project=>{checkpoint();replaceProject(project,true);},
  mutate:action=>{checkpoint();action(flow);changed();}});
palette();
try {
  const draft=!team && JSON.parse(localStorage.getItem(key));
  if(draft) checkImport(draft.flow);
  replaceProject(draft||example);
} catch {
  replaceProject(example);notify('草稿不可用，已载入示例');
}
new ResizeObserver(fit).observe(canvas);
