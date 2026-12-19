import {fromSkill,editRules,editSchema,reviewSummary} from './proposal.js';
const $ = id => document.getElementById(id);
const value = id => $(id).value.trim();
const pretty = x => JSON.stringify(x,null,2);
const date = t => new Date(t*1000).toLocaleString();
let app, esc, token='', account, name, menuRequest=0;
export let profiles=[], team=false;
export const credentials = () => team ? {'X-Skillloom':'1',Authorization:'Bearer '+token} : {'X-Skillloom':'1'};
const api = (action,params={},signal) => app.post('api/'+action,{name,...params},signal);
const button = (id,label,style='outline') => '<button id="'+id+'" class="'+style+'">'+label+'</button>';
const field = (id,label,text='',type='text') => '<label class="field">'+label+
  '<input autocomplete="off" id="'+id+'" type="'+type+'" value="'+esc(text)+'"></label>';
const area = (id,label,text,rows=4) => '<label class="field">'+label+'<textarea id="'+id+'" rows="'+rows+
  '" spellcheck="false" class="code">'+esc(text)+'</textarea></label>';
const block = x => '<pre>'+esc(typeof x==='string'?x:pretty(x))+'</pre>';
const bar = html => '<div class="bar">'+html+'</div>';
const note = text => '<p class="note">'+text+'</p>';
const flowTitle = name => esc(name || '未命名工作流');
// Keep the wire format for old workspaces. Draft and release numbers are independent.
const versionLabel = ref => typeof ref==='string' && ref.startsWith('r') ?
  '草稿 v'+ref.slice(1) : '发布 v'+String(ref).replace(/^v/,'');
const versionKey = ref => typeof ref==='number'?'v'+ref:ref;
const versionRef = key => key.startsWith('r')?key:Number(key.slice(1));
const canonical = flow => JSON.stringify(flow,(_,v)=>v && typeof v==='object' && !Array.isArray(v)?
  Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v);
const body = html => {$('deskBody').innerHTML=html;};
const message = (text='',bad=false) => {
  $('message').className=bad?'bad':'';
  $('message').textContent=text;
};
function click(id,fn) {
  const el=$(id);
  if(!el) return;
  el.onclick=async()=>{
    el.disabled=true;message('处理中…');
    try {
      await fn();
      if($('message').textContent==='处理中…') message();
    } catch(e) {message(e.message,true);}
    finally {el.disabled=false;}
  };
}
function open(title,tabs=[]) {
  $('deskTitle').textContent=title;
  $('tabs').innerHTML=tabs.map(([t],i)=>button('tab'+i,t,'')).join('');
  $('tabs').hidden=!tabs.length;
  tabs.forEach(([,fn],i)=>click('tab'+i,async()=>{
    for(const child of $('tabs').children) child.classList.toggle('active',child.id==='tab'+i);
    body('');
    await fn();
  }));
  if(!$('desk').open) $('desk').showModal();
  body('');message();
}
const close = ()=>$('desk').close();
async function refresh() {
  account=await api('list');
  desk.services=account.services;
  const catalog=await api('models');
  profiles=catalog.models;
  desk.codexBase=catalog.codexBase;
  desk.builtinCodex=catalog.builtinCodex;
  desk.proposalDefault=catalog.proposalDefault;
}

export async function boot(editor) {
  app=editor;esc=app.escapeHTML;
  team=(await (await fetch('/session')).json()).team;
  if(team) {
    $('login').showModal();
    $('login').oncancel=e=>e.preventDefault();
    await new Promise(resolve=>{
      $('signIn').onclick=async()=>{
        token=value('token');$('token').value='';
        try {await refresh();$('login').close();resolve();}
        catch {token='';$('login').querySelector('p').textContent='登录失败，请检查令牌';}
      };
    });
  } else await refresh();
  $('closeDesk').onclick=close;
  $('desk').onclose=()=>{body('');app.render();};
  $('models').onclick=()=>{open('模型设置');models();};
  function showWorkspace(tab) {
    name=app.project().flow.name;
    const tabs=[['版本管理',versions],['触发运行',trigger],['AI 编排',suggest]];
    open('工作区 · '+account.user,tabs);
    $('tab'+tabs.findIndex(([,fn])=>fn===tab)).click();
  }
  $('workspace').onclick=()=>showWorkspace(versions);
  $('versions').onclick=()=>showWorkspace(versions);
  $('fromSkill').onclick=()=>showWorkspace(suggest);
  $('files').onclick=()=>$('menu').hidden?openMenu():desk.closeMenu();
}

async function openMenu() {
  $('menu').hidden=false;
  $('files').setAttribute('aria-expanded','true');
  const flow=$('switchFlow'), version=$('switchVersion'), open=$('openVersion'), hint=$('switchHint');
  const canvas=app.project().flow.name;
  const ticket=++menuRequest;
  function pending(text) {
    version.replaceChildren(new Option('请选择版本',''));
    version.disabled=open.disabled=true;
    hint.textContent=text;
  }
  flow.disabled=true;
  flow.replaceChildren(new Option('请选择工作流',''));
  pending('正在读取工作区…');
  try {
    const {flows}=await api('list');
    if(ticket!==menuRequest) return;
    for(const f of flows.filter(f=>f.rights.includes('view'))) flow.add(new Option(f.name,f.name));
    if(flow.options.length===1) {pending('工作区暂无流程，可先在版本管理中保存草稿。');return;}
    flow.disabled=false;
    flow.value=Array.from(flow.options).some(o=>o.value===canvas)?canvas:'';
  } catch(e) {if(ticket===menuRequest) pending(e.message);return;}
  flow.onchange=async()=>{
    const selected=flow.value, id=++menuRequest;
    pending(selected?'正在读取版本…':'选择工作流后可查看草稿和发布版。');
    if(!selected) return;
    try {
      const d=await api('read',{name:selected});
      if(id!==menuRequest) return;
      version.replaceChildren();
      const choices=new Map();
      function group(label,items) {
        if(!items.length) return;
        const el=document.createElement('optgroup');
        el.label=label;
        for(const item of items) {
          const key=item.rev?'r'+item.rev:'v'+item.version;
          choices.set(key,item);
          el.append(new Option(versionLabel(key),key));
        }
        version.append(el);
      }
      group('草稿',d.revisions?.length?d.revisions:[{rev:d.rev}]);
      group('已发布',d.versions||[]);
      const key=versionKey(desk.checkout?.ref);
      if(desk.checkout?.name===selected && choices.has(key)) version.value=key;
      version.disabled=false;
      let opening=0;
      version.onchange=()=>{
        opening++;
        const item=choices.get(version.value);
        const latest=item.rev===d.rev;
        hint.textContent=[item.created?date(item.created):'',item.note,
          latest?'打开最新草稿进行编辑。':'打开快照，修改后可另存为新草稿版本。'].filter(Boolean).join(' · ');
        open.disabled=false;
      };
      version.onchange();
      open.onclick=async()=>{
        const choice=version.value, ref=versionRef(choice);
        if(!confirm('打开「'+selected+'」的'+versionLabel(choice)+'并替换当前画布？可撤销此次切换。')) return;
        const attempt=++opening;
        open.disabled=true;
        try {
          const snapshot=choice==='r'+d.rev?d:await api('diff',{name:selected,version:ref,to:ref});
          if(id!==menuRequest||attempt!==opening) return;
          load(snapshot.flow,d.rev,d.origin,ref);
          desk.closeMenu();
        } catch(e) {
          if(id===menuRequest && attempt===opening) {hint.textContent=e.message;open.disabled=false;}
        }
      };
    } catch(e) {if(id===menuRequest) pending(e.message);}
  };
  await flow.onchange();
}

function models() {
  body('<div class="modelGrid"><div class="catalog"><h3>已保存的配置</h3>'+
    (profiles.length?profiles.map((p,i)=>'<div class="profile"><strong>'+esc(p.label)+'</strong>'+
      (p.preferred?'<b>默认</b>':'')+'<p>'+esc(p.model)+' · '+(p.keyed?'已设置密钥':'无密钥')+'</p>'+
      '<small>'+esc(p.base)+'</small>'+bar(button('test'+i,'测试连接','')+
        (p.owner!==account.user?'来自 '+esc(p.owner):(!p.preferred?button('prefer'+i,'设为默认',''):'')+
        button('copy'+i,'复制','')+button('remove'+i,'删除','danger')))+
        (team&&p.owner===account.user?'<details><summary>授权使用 · '+esc(p.shared.join(', '))+'</summary>'+
          field('recipient'+i,'成员用户名')+bar(button('allow'+i,'授权')+button('deny'+i,'撤销'))+'</details>':'')+'</div>').join(''):
      note('尚未保存配置。仍可在节点上使用环境变量。'))+
    note('测试会向已保存的接口发送简短请求，可能产生费用。')+'</div><div><h3>添加兼容 OpenAI 的接口</h3>'+
    bar(button('openai','OpenAI','chip')+button('ollama','本地 Ollama','chip')+
      (desk.codexBase?button('codex','本机 Codex','chip'):'')+button('custom','自定义','chip'))+
    field('label','配置名称','OpenAI')+field('base','接口地址 · 含 /v1','https://api.openai.com/v1')+
    field('secret','API Key · 本地服务可留空','','password')+field('model','模型 ID','gpt-4o-mini')+
    '<div class="pair">'+field('temp','温度 · 0–2','0.7','number')+field('tokens','最大输出 token','2048','number')+'</div>'+
    bar('<label><input type="checkbox" id="preferred" checked> 新节点默认使用</label>'+button('saveModel','保存配置','primary'))+
    note('密钥以明文保存在服务端私有 SQLite 文件中，不写入画布、浏览器存储或 ZIP。'+
      (team?'普通成员仅能使用 admin 已保存的接口地址。':''))+'</div></div>');
  const preset=(label,base,model,temp=0.7,max=2048)=>{
    $('label').value=label;$('base').value=base;$('model').value=model;
    $('temp').value=temp;$('tokens').value=max;$('secret').value='';
  };
  click('openai',()=>preset('OpenAI','https://api.openai.com/v1','gpt-4o-mini'));
  click('ollama',()=>preset('Ollama','http://127.0.0.1:11434/v1','llama3.2'));
  click('codex',()=>{
    preset('本机 Codex',desk.codexBase,'codex-local',0,8192);
    $('preferred').checked=false;
    message('使用本机已登录的 Codex CLI，内容将发送给模型。无需填写 API Key。');
  });
  click('custom',()=>preset('','',''));
  click('saveModel',async()=>{
    if(!value('temp')) throw Error('请填写温度');
    await api('modelSave',{label:value('label'),base:value('base'),model:value('model'),secret:value('secret'),
      temperature:Number(value('temp')),maxTokens:Number(value('tokens')),default:$('preferred').checked});
    $('secret').value='';await refresh();models();message('配置已保存，已有节点可在右侧切换。');
  });
  profiles.forEach((p,i)=>{
    for(const op of ['allow','deny']) click(op+i,async()=>{
      await api('modelGrant',{id:p.id,user:value('recipient'+i),enabled:op==='allow'});
      await refresh();models();message('配置授权已更新');
    });
    click('test'+i,async()=>{
      const start=performance.now();
      const result=await api('modelTest',{id:p.id});
      message(result.ok?'连接成功 · '+p.model+' · '+Math.round(performance.now()-start)+' ms':'模型返回空内容',!result.ok);
    });
    click('copy'+i,()=>preset(p.label+' 副本',p.base,p.model,p.temperature,p.maxTokens));
    click('prefer'+i,async()=>{await api('modelDefault',{id:p.id});await refresh();models();});
    click('remove'+i,async()=>{
      if(!confirm('删除后，引用此配置的草稿和已发布版本将无法调用模型。继续？')) return;
      await api('modelDelete',{id:p.id});await refresh();models();
    });
  });
}

function applySuggestions(flow,suggestions) {
  let matched=0;
  for(const n of flow.nodes) {
    if(n.type==='business' && !n.service && Object.hasOwn(suggestions,n.id)) {
      n.service=suggestions[n.id];
      matched++;
    }
  }
  return matched;
}
function load(f,rev,origin=null,ref='r'+rev) {
  app.checkImport(f);
  const latest=ref==='r'+rev;
  desk.origin=origin?{...origin,name:f.name,bindings:latest?origin.bindings:null}:null;
  let matched=0;
  if(latest && origin?.suggestions) {
    f=structuredClone(f);
    matched=applySuggestions(f,origin.suggestions);
  }
  app.load({flow:f,checkout:rev?{name:f.name,rev,ref}:undefined,input:origin?.examples?.length?pretty(origin.examples[0].input):'{}'});
  name=f.name;
  if(matched) app.notify('已匹配 '+matched+' 个服务绑定，'+
    (origin.inputChecks?.length?'部分输入类型未声明，请核对输入后保存草稿。':'请核对并保存草稿。'));
  else if(JSON.stringify(app.project().flow)!==JSON.stringify(f)) {
    app.notify(ref==='r'+rev && rev?'已自动调整布局，尚未保存。可在版本管理中保存或放弃。':'已自动调整画布布局，原快照保持不变。');
  }
  close();
}
async function versions() {
  body('<p class="note">正在读取流程…</p>');
  const loading=$('deskBody').firstElementChild;
  await refresh();
  if(!loading.isConnected) return;
  const current=account.flows.find(f=>f.name===name);
  const draft=current?.rights.includes('view')?await api('read'):null;
  if(!loading.isConnected) return;
  const list=draft?.versions||[];
  const latest=list[0]?.version||0, revisions=draft?.revisions||[];
  const owner=current?.rights.includes('owner'), edit=current?.rights.includes('edit');
  const choices=[...list.map(v=>'v'+v.version),...revisions.map(r=>'r'+r.rev)];
  const picker=(id,label,selected)=>'<label class="field">'+label+'<select id="'+id+'">'+
    choices.map(ref=>'<option value="'+ref+'" '+(ref===selected?'selected':'')+'>'+versionLabel(ref)+'</option>').join('')+'</select></label>';
  const ref=id=>versionRef(value(id));
  const flow=app.project().flow;
  const checkout=desk.checkout?.name===name?desk.checkout:null;
  const revision=checkout?.rev||0;
  const historical=checkout && checkout.ref!=='r'+revision;
  const loaded=checkout && draft && revision===draft.rev;
  const serialized=canonical(flow);
  const same=loaded && !historical && serialized===canonical(draft.flow);
  let autoLayout=false, matchedOnly=false;
  if(loaded && !historical && !same) {
    const adjusted=structuredClone(draft.flow);
    app.separateOverlaps(adjusted.nodes);
    autoLayout=serialized===canonical(adjusted);
    if(draft.origin?.suggestions && !autoLayout) {
      applySuggestions(adjusted,draft.origin.suggestions);
      matchedOnly=serialized===canonical(adjusted);
    }
  }
  const sync=historical?'基于'+esc(versionLabel(checkout.ref))+' 编辑':
    same?'已同步':autoLayout?'已自动调整布局，尚未保存':
    loaded?'内容已修改，尚未保存':current?'请从左上角流程名打开最新草稿':'尚未保存到工作区';
  const from=historical?versionKey(checkout.ref):choices.find(key=>key!=='r'+draft.rev);
  body('<div class="pair"><div><h3 id="managedName">'+flowTitle(name)+'</h3>'+
    note(sync)+bar(button('inspect','检查画布')+
      (!current||edit?button('persist',historical?'另存为新草稿版本':autoLayout?'保存布局':'保存草稿','primary'):'')+
      (autoLayout?button('discardLayout','放弃调整','chip'):''))+
    (historical&&edit?note('保存将新增草稿版本，保留原快照和当前发布版。'):'')+
    (owner&&(!historical||list.length>1)?field('releaseNote',historical?'回滚说明 · 选填':'发布或回滚说明 · 选填')+
      (!historical?bar(button('publish','发布版本')):''):'')+
    '</div><dl class="versionSummary"><dt>画布来源</dt><dd id="canvasSource">'+esc(desk.canvasLabel(name)||'本地画布')+'</dd>'+
    '<dt>最新草稿</dt><dd>'+(draft?'v'+draft.rev:'暂无')+'</dd>'+
    '<dt>最新发布版</dt><dd>'+(latest?'v'+latest:'尚未发布')+'</dd></dl></div><div class="separator"></div>'+
    ((same||autoLayout||matchedOnly)&&draft.origin?reviewSummary(draft.origin,esc):'')+
    (choices.length>1?'<div class="bar compareVersions">'+picker('compareFrom','从 · 已保存的快照',from)+
      picker('compareTo','到 · 已保存的快照','r'+draft.rev)+button('compare','对比版本')+'</div>':'')+
    '<div id="comparison"></div><h3 id="releaseTitle">已发布版本 · '+flowTitle(name)+'</h3>'+
    (!list.length?note('当前流程暂无可查看的版本。'):list.map(v=>'<section class="release">'+
      bar('<strong>v'+v.version+(latest===v.version?' · 最新':'')+'</strong> '+date(v.created)+
      ' · '+esc(v.author)+(v.source?' · 来自 '+esc(versionLabel(v.source)):'')+'<span class="spacer"></span>'+
      button('view'+v.version,'查看','chip')+(current.rights.includes('run')?button('try'+v.version,'节点调试','chip'):'')+
      (edit?button('restore'+v.version,'恢复为草稿','chip'):'')+
      (owner&&v.version<latest?button('rollback'+v.version,'回滚发布','chip'):''))+
      (v.note?'<p>'+esc(v.note)+'</p>':'')+'</section>').join(''))+
    (revisions.length?'<details id="revisionList"><summary>草稿版本 · '+revisions.length+' 份</summary>'+
      revisions.map(r=>bar('<strong>草稿 v'+r.rev+'</strong>'+(r.created?date(r.created)+' · '+esc(r.author):'升级前草稿')+
        (r.source?' · 恢复自 '+esc(versionLabel(r.source)):'')+button('view-r'+r.rev,'查看','chip')+
        (edit&&r.rev!==draft.rev?button('restore-r'+r.rev,'恢复为草稿','chip'):''))).join('')+'</details>':''));
  // Keep delayed responses attached to the view that requested them.
  const comparison=$('comparison');
  let request=0;
  function resetComparison() {
    request++;
    comparison.replaceChildren();
    if($('compare')) $('compare').disabled=false;
  }
  if($('compare')) $('compareFrom').onchange=$('compareTo').onchange=resetComparison;
  async function readSnapshot(version,to) {
    const id=++request, project=name;
    const fromChoice=$('compareFrom')?.value, toChoice=$('compareTo')?.value;
    const current=()=>id===request && comparison.isConnected && project===name &&
      fromChoice===$('compareFrom')?.value && toChoice===$('compareTo')?.value;
    comparison.replaceChildren();
    try {
      const result=await api('diff',{version,to});
      if(current()) return result;
    } catch(e) {if(current()) throw e;}
  }
  const display=html=>{
    if(!comparison.isConnected) return;
    comparison.innerHTML=html;
    comparison.scrollIntoView({block:'nearest'});
  };
  click('compare',async()=>{
    const from=ref('compareFrom'),to=ref('compareTo');
    const result=await readSnapshot(from,to);
    if(result) display('<h3>'+versionLabel(from)+' → '+versionLabel(to)+'</h3>'+block(result.diff||'无差异'));
  });
  function snapshotActions(id,version) {
    click('view'+id,async()=>{
      const result=await readSnapshot(version,version);
      if(result) display('<h3>只读快照 · '+versionLabel(version)+'</h3>'+block(result.flow));
    });
    click('restore'+id,async()=>{
      if(!confirm('恢复为新草稿并替换当前画布？默认运行版本保持不变。')) return;
      await api('restore',{version,rev:draft.rev});
      if(!comparison.isConnected) return;
      const d=await api('read');
      if(comparison.isConnected) load(d.flow,d.rev,d.origin);
    });
  }
  revisions.forEach(r=>snapshotActions('-r'+r.rev,'r'+r.rev));
  $('deskBody').querySelectorAll('[data-pending]').forEach(b=>b.onclick=()=>{
    if(flow.nodes.some(n=>n.id===b.dataset.pending)) {close();app.select(b.dataset.pending);}
  });
  click('discardLayout',async()=>{
    app.mutate(f=>{f.nodes=structuredClone(draft.flow.nodes);});
    await versions();
  });
  click('inspect',async()=>{await api('inspect',{flow});message('结构、映射与依赖检查通过。字段值将在运行时检查。');});
  click('persist',async()=>{
    if(flow.name!==name) throw Error('请先载入目标草稿');
    const res=await api('save',{flow,rev:revision});
    if(app.project().flow===flow) {
      desk.checkout={name:flow.name,rev:res.rev,ref:'r'+res.rev};
      app.saveLocal();app.render();
    }
    if(comparison.isConnected) {await versions();message('草稿已保存 · v'+res.rev);}
  });
  click('publish',async()=>{
    if(!same) throw Error('请先保存或载入最新的服务器草稿');
    const v=await api('publish',{rev:revision,latest,note:value('releaseNote')});
    if(comparison.isConnected) {await versions();message('已发布 v'+v.version);}
  });
  list.forEach(v=>{
    snapshotActions(v.version,v.version);
    click('rollback'+v.version,async()=>{
      if(!confirm('将 v'+v.version+' 重新发布为 v'+(latest+1)+'？默认运行和跟随最新版的定时任务将切换。草稿保持不变。')) return;
      const result=await api('rollback',{version:v.version,latest,note:value('releaseNote')});
      if(!comparison.isConnected) return;
      await versions();message('已从 v'+v.version+' 回滚发布为 v'+result.version);
    });
    click('try'+v.version,async()=>{
      const result=await readSnapshot(v.version,v.version);
      if(!result) return;
      const choices=result.flow.nodes.filter(n=>!['business','wait','approval'].includes(n.type));
      comparison.innerHTML='<label class="field">v'+v.version+' · 调试节点<select id="target">'+
        choices.map(n=>'<option value="'+esc(n.id)+'">'+esc(n.label||n.id)+'</option>').join('')+'</select></label>'+
        area('testValue','data · JSON',app.project().input)+area('upstream','inputs · JSON','{}',2)+
        bar(button('testVersion','运行选中节点'))+'<div id="debugOut"></div>';
      click('testVersion',async()=>{
        if(!confirm('此操作会实际执行脚本、模型或外部请求，可能产生写入。确认运行？')) return;
        $('debugOut').innerHTML=block(await api('debugVersion',{version:v.version,node:value('target'),
          input:JSON.parse(value('testValue')),inputs:JSON.parse(value('upstream'))}));
      });
    });
  });
}
function trigger() {
  const canView=account.flows.find(f=>f.name===name)?.rights.includes('history');
  const release=desk.checkout?.name===name && typeof desk.checkout.ref==='number'?'v'+desk.checkout.ref:'';
  body('<h3>'+flowTitle(name)+'</h3>'+note('只执行已发布快照，画布修改不会参与运行。重复提交同一个标识会复用原运行。')+
    '<div class="pair">'+field('key','业务请求标识',crypto.randomUUID())+field('version','发布版本 · 如 v1，留空使用最新',release)+'</div>'+
    area('payload','输入 JSON',app.project().flow.name===name?app.project().input:'{}')+bar(button('submitRun','提交运行','primary')+button('another','生成新标识'))+
    '<div id="submitted"></div><div class="separator"></div><h3>定时触发</h3>'+field('period','间隔秒数 · 最少 10 秒',3600,'number')+
    bar(button('schedule','按以上输入和版本创建定时任务')+(canView?button('tasks','定时与待处理任务','chip'):''))+note('定时任务需要保持服务运行。'));
  const submitted=$('submitted');
  click('tasks',tasks);
  click('another',()=>{$('key').value=crypto.randomUUID();submitted.replaceChildren();});
  for(const [btn,action] of [['submitRun','trigger'],['schedule','schedule']]) click(btn,async()=>{
    const raw=value('version');
    if(raw&&!/^(?:0|v?[1-9]\d*)$/.test(raw)) throw Error('请填写发布版本号，如 v1');
    if(!confirm('确认执行可信的已发布流程？模型可能计费，业务服务可能产生外部写入。')) return;
    const r=await api(action,{key:value('key'),version:Number(raw.replace(/^v/,'')),input:JSON.parse(value('payload')),period:Number(value('period'))});
    if(!submitted.isConnected) return;
    if(action==='trigger'&&canView) {
      submitted.innerHTML=button('currentRun','查看本次运行','chip');
      click('currentRun',()=>detail(r.id,trigger));
    }
    message((action==='schedule'?'已创建定时任务':r.reused?'复用已有运行':'已提交运行')+' · '+r.id);
  });
}
const states={ok:'成功',queued:'排队中',running:'执行中',unknown:'需核实',waiting:'等待中',failed:'失败',rejected:'已拒绝'};
async function tasks() {
  const view=$('deskBody').firstElementChild;
  const h=await api('tasks');
  if(!view.isConnected) return;
  body(bar(button('toTrigger','返回触发运行','chip')+'<h3>'+esc(name)+'</h3>'+button('refresh','刷新','chip'))+
    h.jobs.map((j,i)=>bar('每 '+j.period+' 秒 · '+(j.version?'v'+j.version:'最新')+
      (j.due?' · 下次 '+date(j.due):' · 已停用，请检查权限和依赖后重建')+button('stop'+i,'取消定时','danger'))).join('')+
    (h.runs.length?h.runs.map((r,i)=>bar('<b>'+states[r.status]+'</b> v'+r.version+' · '+date(r.created)+' · '+esc(r.actor)+' <code>'+r.id+'</code>'+
    button('run'+i,'查看详情','chip'))).join(''):note('暂无待处理任务。')));
  click('refresh',tasks);
  click('toTrigger',trigger);
  const refresh=$('refresh');
  h.jobs.forEach((j,i)=>click('stop'+i,async()=>{await api('unschedule',{id:j.id});if(refresh.isConnected) await tasks();}));
  h.runs.forEach((r,i)=>click('run'+i,()=>detail(r.id,tasks)));
}
async function detail(id,back) {
  const view=$('deskBody').firstElementChild;
  const d=await api('detail',{id});
  if(!view.isConnected) return;
  body(bar(button('back','返回','chip')+'<strong>'+states[d.status]+' · v'+d.version+'</strong><code>'+id+'</code>'+
    button('again','刷新','chip')+(d.status==='failed'?button('retry','从检查点续跑'):''))
    +note('预算消耗 · '+esc(JSON.stringify(d.usage)))+(d.error?block(d.error):'')+
    '<details><summary>输入与结果</summary>'+block({input:d.input,output:d.output})+'</details>'+
    d.steps.map((s,i)=>'<details '+(['unknown','waiting'].includes(s.state)?'open':'')+'><summary><span>'+
      (s.kind==='skipped'?'跳过':states[s.state])+' · 第 '+s.attempts+' 次</span>'+esc(s.path)+' · '+esc(s.kind)+'</summary>'+
      (s.note?note(esc(s.note)):'')+(s.due?note('恢复时间 '+date(s.due)):'')+block(s.output)+
      (s.state==='waiting'&&s.kind==='approval'?bar(button('yes'+i,'批准','primary')+button('no'+i,'拒绝')):'')+
      (s.state==='unknown'?area('out'+i,'核对外部系统后，填写已成功的原始 JSON 结果','null')+
        (['condition','branch','round'].includes(s.kind)?field('port'+i,'实际输出端口 · 迭代用 stop / more'):'')+
        bar(button('done'+i,'确认已成功')+button('absent'+i,'确认未发生，允许重试')):'')+'</details>').join(''));
  const again=$('again');
  const reload=()=>again.isConnected && detail(id,back);
  click('back',back);click('again',reload);
  click('retry',async()=>{await api('retry',{id});await reload();});
  d.steps.forEach((s,i)=>{
    for(const op of ['yes','no','done','absent']) click(op+i,async()=>{
      if(!confirm('请确认已核对本次操作，提交后将改变运行状态。')) return;
      const approval=['yes','no'].includes(op);
      await api(approval?'approve':'resolve',{id,node:s.path,accept:op==='yes',decision:op,
        port:$('port'+i)?.value,output:op==='done'?JSON.parse(value('out'+i)):null});
      await reload();
    });
  });
}
function suggest() {
  const options=profiles.slice();
  if(desk.builtinCodex && !options.some(p=>p.longProposal)) options.push(desk.builtinCodex);
  fromSkill({app,api,profiles:options,proposalDefault:desk.proposalDefault,esc,body,message,load,textMode});
}
function textMode() {
  body(bar(button('convert','从 Skill 生成','chip'))+'<h3>预览 AI 编排建议</h3>'+note('只会发送填写的任务描述。请逐行审阅生成的 Python，确认后替换为新的线性草稿，不会自动运行。')+
    '<label class="field">模型配置<select id="aiProfile">'+profiles.map(p=>'<option value="'+p.id+'">'+esc(p.label)+'</option>').join('')+
    '</select></label>'+area('task','任务描述','')+bar(button('propose','生成建议','primary'))+'<div id="proposal"></div>');
  click('convert',suggest);
  click('propose',async()=>{
    if(!value('aiProfile')||!value('task')) throw Error('请先保存模型配置并填写需求');
    const task=value('task');
    const {nodes}=await api('suggest',{id:value('aiProfile'),task});
    const list=[{type:'start'},...nodes,{type:'end'}].map((n,i)=>({...n,id:'n'+i,x:245*i,y:0}));
    const flow={name:'suggested-flow',description:task,nodes:list,
      edges:list.slice(1).map((n,i)=>({source:list[i].id,target:n.id,port:'out'}))};
    await api('inspect',{flow});
    $('proposal').innerHTML=block(nodes)+bar(button('apply','采用并替换画布'));
    click('apply',()=>{if(confirm('已审阅脚本并替换画布？')) load(flow,0);});
  });
}

export const desk={
  canvasLabel(flowName) {
    return desk.checkout?.name===flowName?versionLabel(desk.checkout.ref):'';
  },
  closeMenu() {
    menuRequest++;
    $('menu').hidden=true;
    $('files').setAttribute('aria-expanded','false');
  },
  services:[],
  rules(n) {open('可视化条件');editRules(n,app,close,message);},
  schema(n) {open('字段类型与必填项');editSchema(n,app,close,message);},
  debug(n,input) {
    open('单节点调试 · '+n.id);
    body(area('data','data · JSON',input)+area('inputs','inputs · 上游 ID 对象','{}',2)+
      bar(button('probe','运行此节点','primary'))+note('会实际执行脚本、模型或外部请求，可能产生写入。此结果不能解锁整图导出。')+'<div id="result"></div>');
    click('probe',async()=>{
      $('result').innerHTML=block(await api('debug',{node:n,input:JSON.parse(value('data')),inputs:JSON.parse(value('inputs'))}));
    });
  },
  edge(edge) {
    open('连线映射 · '+edge.source+' → '+edge.target);
    body(note('左侧为目标字段名，右侧为上游路径。例如 {"title":"items.0.name","original":"$"}。空对象保留原始输入。')+
      area('mapping','字段映射 · JSON',pretty(edge.mapping||{}))+
      area('edgeFields','映射后校验 · JSON，例如 {"title":{"type":"string","required":true}}',pretty(edge.fields||{}),3)+
      bar(button('mapSave','应用映射','primary')+button('disconnect','删除连线','danger')));
    click('mapSave',()=>{
      const m=JSON.parse(value('mapping'));
      if(!m||Array.isArray(m)||typeof m!=='object'||!Object.values(m).every(x=>typeof x==='string'&&x)) throw Error('映射应为字段路径对象');
      const f=JSON.parse(value('edgeFields'));
      app.mutate(()=>{if(Object.keys(m).length) edge.mapping=m;else delete edge.mapping;
        if(Object.keys(f).length) edge.fields=f;else delete edge.fields;});close();
    });
    click('disconnect',()=>{app.mutate(f=>f.edges.splice(f.edges.indexOf(edge),1));close();});
  },
  config(node) {
    open('业务服务参数');
    body(area('params','配置 JSON',pretty(node.config||{}))+bar(button('setConfig','应用','primary')));
    click('setConfig',()=>{const c=JSON.parse(value('params'));app.mutate(()=>{node.config=c;});close();});
  }
};
