const $=id=>document.getElementById(id);
const pretty=x=>JSON.stringify(x,null,2);
const sample='# 工单分级\n读取工单正文 text。\n若包含「闪退」，标为紧急。\n其余标为普通，返回优先级。';
const choices=(items,current)=>Object.entries(items).map(([k,v])=>
  '<option value="'+k+'" '+(k===current?'selected':'')+'>'+v+'</option>').join('');

export function editSchema(node,app,close,message) {
  const types={string:'字符串',integer:'整数',number:'数字',boolean:'布尔',object:'对象',array:'数组'};
  $('deskBody').innerHTML='<p class="note">默认值使用 JSON，字符串请加双引号。缺少必填字段会停止执行。</p>'+
    '<div id="specRows"></div><div class="bar"><button id="addField">＋ 添加字段</button><button id="keepFields" class="primary">应用</button></div>';
  function add(key='',spec={}) {
    const row=document.createElement('div');
    row.className='specRow';
    row.innerHTML='<input placeholder="字段名"><select>'+choices(types,spec.type)+'</select>'+
      '<label><input type="checkbox"> 必填</label><input placeholder="默认值 · JSON"><button>移除</button>';
    row.children[0].value=key;
    row.querySelector('[type=checkbox]').checked=!!spec.required;
    row.children[3].value=JSON.stringify(spec.default)??'';
    row.lastChild.onclick=()=>row.remove();
    $('specRows').append(row);
  }
  Object.entries(node.fields||{}).forEach(([k,v])=>add(k,v));
  $('addField').onclick=()=>add();
  $('keepFields').onclick=()=>{
    try {
      const fields=Object.create(null);
      for(const row of $('specRows').children) {
        const [k,t,check,d]=row.children, key=k.value.trim();
        if(!key||key in fields) throw Error('字段名不能重复或留空');
        fields[key]={type:t.value,required:check.firstChild.checked};
        if(d.value.trim()) fields[key].default=JSON.parse(d.value);
      }
      app.mutate(()=>{if(Object.keys(fields).length) node.fields=fields;else delete node.fields;});
      close();
    } catch(e){message(e.message,true);}
  };
}

const ops={eq:'等于',ne:'不等于',contains:'包含',notContains:'不包含',gt:'大于',gte:'不小于',lt:'小于',lte:'不大于',startsWith:'开头为',endsWith:'结尾为'};
export function editRules(n,app,close,message) {
  const cases=n.type==='condition'?['true']:n.cases;
  $('deskBody').innerHTML='<p class="note">同组按且或判断，依次匹配各出口，最后走兜底。应用后会替换原表达式。比较值为 JSON。</p>'+
    '<div id="groups"></div><div class="bar"><button class="primary" id="useRules">应用条件</button></div>';
  cases.forEach((port,i)=>{
    const rule=n.rules?.[i]||{mode:'all',tests:[{field:'text',op:'contains',value:'闪退'}]};
    const group=document.createElement('section');
    group.innerHTML='<div class="bar"><strong>'+app.escapeHTML(port)+'</strong><select>'+choices({all:'且 · 全部成立',any:'或 · 任意成立'},rule.mode)+
      '</select><button>＋ 添加条件</button></div>';
    $('groups').append(group);
    function add(t={}) {
      const row=document.createElement('div');
      row.className='specRow testRow';
      row.innerHTML='<input placeholder="字段路径"><select>'+choices(ops,t.op)+'</select><input placeholder="比较值"><button>移除</button>';
      row.children[0].value=t.field||'';
      row.children[2].value=JSON.stringify(t.value)??'';
      row.lastChild.onclick=()=>row.remove();
      group.append(row);
    }
    group.querySelector('button').onclick=()=>add();
    rule.tests.forEach(add);
  });
  $('useRules').onclick=()=>{
    try {
      const rules=Array.from($('groups').children,g=>({mode:g.querySelector('select').value,
        tests:Array.from(g.querySelectorAll('.testRow'),row=>({field:row.children[0].value.trim(),
          op:row.children[1].value,value:JSON.parse(row.children[2].value)}))}));
      if(!rules.length||rules.some(r=>!r.tests.length||r.tests.some(t=>!t.field))) throw Error('每个出口至少需要一个条件');
      app.mutate(()=>{n.rules=rules;delete n.expression;});close();
    } catch(e){message(e.message,true);}
  };
}

function diagram(flow,esc) {
  const nodes=flow.nodes;
  const coords=nodes.map((n,i)=>({x:Number.isFinite(n.x)?n.x:i*252,y:Number.isFinite(n.y)?n.y:0}));
  const minX=Math.min(...coords.map(p=>p.x)),minY=Math.min(...coords.map(p=>p.y));
  const points=new Map(nodes.map((n,i)=>[n.id,{x:12+(coords[i].x-minX)*.75,y:14+(coords[i].y-minY)*.66}]));
  const width=Math.max(...Array.from(points.values(),p=>p.x))+144;
  const height=Math.max(...Array.from(points.values(),p=>p.y))+80;
  let html='<div class="miniGraph"><svg width="'+width+'" height="'+height+'" viewBox="0 0 '+width+' '+height+'">'+
    '<defs><marker id="pin" markerWidth="7" markerHeight="7" refX="6" refY="3" orient="auto"><path d="M0 0L6 3L0 6" fill="#708e8a"/></marker></defs>';
  for(const e of flow.edges) {
    const a=points.get(e.source),b=points.get(e.target);
    if(!a||!b) continue;
    const x=a.x+128,y=a.y+27,m=(x+b.x)/2,end=b.y+27;
    html+='<path d="M'+x+' '+y+' C'+m+' '+y+' '+m+' '+end+' '+(b.x-2)+' '+end+'" fill="none" stroke="#708e8a" stroke-width="1.6" marker-end="url(#pin)"/>';
    if(e.port!=='out'||e.mapping) html+='<text x="'+m+'" y="'+((y+end)/2-5)+'" text-anchor="middle">'+
      esc(({true:'是',false:'否',out:'映射'})[e.port]||e.port)+'</text>';
  }
  nodes.forEach((n,i)=>{
    const p=points.get(n.id);
    html+='<g tabindex="0" role="button" data-index="'+i+'" transform="translate('+p.x+','+p.y+')"><title>'+esc(n.label||n.id)+'</title>'+
      '<rect width="128" height="54" rx="10"/><text x="12" y="21">'+esc(String(n.label||n.id).slice(0,9))+'</text>'+
      '<text x="12" y="40" class="kind">'+esc(n.type)+'</text></g>';
  });
  return html+'</svg></div>';
}

export function fromSkill({app,api,profiles,proposalDefault,esc,body,message,load,textMode}) {
  body('<div id="conversion"><div class="bar"><h3>从 Skill 生成</h3><span class="spacer"></span>'+
    '<button class="chip" id="textMode">改用任务描述</button></div><div id="proposalForm">'+
    '<div class="bar"><label class="outline uploadSkill">选择 SKILL.md、ZIP 或提案备份<input type="file" id="skillFile" accept=".md,.zip,.json" hidden></label>'+
    '<button id="sampleSkill" class="chip">载入工单示例</button><small id="picked"></small></div>'+
    '<label class="field">Skill 正文<textarea id="skillSource" rows="8" class="code" placeholder="粘贴操作说明，或选择本机文件"></textarea></label>'+
    '<div class="bar"><select id="strategy" aria-label="提案方式">'+profiles.map(p=>'<option value="'+p.id+'">'+esc(p.label+' · '+p.model)+'</option>').join('')+
    '<option value="offline">离线 · 工单示例</option><option value="review">导入已编写的提案 JSON</option></select>'+
    '<label id="sectionOption" hidden><input type="checkbox" id="sections"> 按章节分组 · JSON Schema</label>'+
    '<button id="sanitize" class="outline">检查发送内容</button></div>'+
    '<div id="proposalRoute" class="note" role="status"></div>'+
    '<button id="useBuiltin" class="chip" hidden>切换到内置 Codex · 保留正文</button>'+
    '<textarea class="code" id="manualPlan" rows="5" hidden placeholder="粘贴包含 flow 和 sourceMap 的 JSON"></textarea>'+
    (profiles.length?'':'<p class="notice">尚未配置模型。可先体验工单示例，或在顶部「模型设置」中保存兼容接口。</p>')+
    '<p class="note">系统会遮盖常见凭据，请再次检查发送内容。ZIP 只读取 workflow.json，不调用模型。</p>'+
    '<div id="safePreview"></div><div class="bar"><button id="generate" class="primary" disabled>生成工作流提案</button>'+
    '<button id="stopWaiting" class="outline" hidden>停止等待</button>'+
    '<span class="muted" id="sendHint">先检查正文。生成不会运行节点。</span></div></div><div id="proposalReport"></div></div>');
  const root=$('conversion');
  let generation=0, safe=null, result;
  const display=(id,callback)=>{
    const b=$(id);
    b.onclick=async()=>{
      const ticket=++generation;
      b.disabled=true;message('处理中…');
      try {
        const done=await callback();
        if(ticket===generation && root.isConnected) {message();if(done) done();}
      } catch(e){if(ticket===generation&&root.isConnected) message(e.message,true);}
      finally {if(ticket===generation || id!=='generate') b.disabled=false;}
    };
  };
  function invalidate() {
    generation++;safe=null;$('safePreview').replaceChildren();$('generate').disabled=true;
    $('sendHint').textContent='先检查正文。生成不会运行节点。';message();
  }
  $('textMode').onclick=textMode;
  $('skillSource').oninput=invalidate;
  const builtin=profiles.find(p=>p.longProposal);
  if(proposalDefault) $('strategy').value=proposalDefault;
  function route() {
    const selected=profiles.find(p=>p.id===$('strategy').value);
    $('useBuiltin').hidden=!selected||!builtin||selected.longProposal||$('sections').checked;
    $('proposalRoute').textContent=!selected?'':selected.longProposal?
      '内置 Codex · '+selected.base+' · 执行上限 300 秒，接口等待 315 秒，页面最多等待 330 秒。正文将通过本机 CLI 发送给模型服务。':
      selected.base+' · 接口最多等待 60 秒，上游可能更早超时。';
  }
  $('strategy').onchange=()=>{
    invalidate();$('manualPlan').hidden=$('strategy').value!=='review';
    $('sectionOption').hidden=['offline','review'].includes($('strategy').value) ||
      profiles.some(p=>p.id===$('strategy').value && p.longProposal);
    if($('sectionOption').hidden) $('sections').checked=false;
    route();
  };
  $('strategy').onchange();
  $('sections').onchange=()=>{invalidate();route();};
  $('useBuiltin').onclick=()=>{
    $('strategy').value=builtin.id;
    $('strategy').onchange();
    $('sendHint').textContent='已保留正文，请重新检查发送内容。';
  };
  $('sampleSkill').onclick=()=>{
    $('skillSource').value=sample;$('strategy').value='offline';$('strategy').onchange();
    $('picked').textContent='工单分级';$('sanitize').click();
  };
  $('skillFile').onchange=async()=>{
    const file=$('skillFile').files[0];if(!file)return;
    $('skillFile').value='';
    invalidate();const ticket=generation;
    $('picked').textContent=file.name;
    try {
      if(file.size>4194304) throw Error('文件超过 4 MiB');
      if(/\.json$/i.test(file.name)) {
        const {flow,sourceMap,source,dependencies}=JSON.parse(await file.text());
        if(!flow||!sourceMap||typeof source!=='string'||!Array.isArray(dependencies))
          throw Error('请选择包含正文、行号与依赖的提案备份');
        const candidate={flow,sourceMap,dependencies};
        const p=await api('skill-proposal-check',{...candidate,source});
        if(!root.isConnected||generation!==ticket) return;
        $('strategy').value='review';
        $('strategy').onchange();
        $('skillSource').value=p.source;
        $('manualPlan').value=pretty(candidate);
        show(p);
      } else if(/\.zip$/i.test(file.name)) {
        const archive=await app.post('skill-unpack',file);
        app.checkImport(archive.flow);
        archive.flow.name=archive.flow.name.slice(0,56).replace(/-+$/,'')+'-copy';
        const p=await api('skill-proposal',archive);
        if(root.isConnected&&generation===ticket) show(p);
      } else {
        const text=await file.text();
        if(root.isConnected&&generation===ticket) {$('skillSource').value=text;$('sanitize').click();}
      }
    } catch(e){if(root.isConnected&&generation===ticket) message(e.message,true);}
  };
  display('sanitize',async()=>{
    const {source}=await api('skill-preview',{source:$('skillSource').value});
    return ()=>{
      safe=source;
      $('safePreview').innerHTML='<details open><summary>已检查 · '+source.length+' 字符</summary><pre>'+
        esc(source.split('\n').map((s,i)=>i+1+' | '+s).join('\n'))+'</pre></details>';
      $('generate').disabled=false;
      $('sendHint').textContent=['offline','review'].includes($('strategy').value)?'本地处理，不发送给模型':
        $('sections').checked?'生成时仅发送标题或段落首行，后续运行将按顺序发送正文给模型':'仅发送上方内容给所选模型，可能计费';
    };
  });
  display('generate',async()=>{
    if(safe===null) throw Error('请重新检查正文');
    const id=$('strategy').value,mode=['review','offline'].includes(id)?id:$('sections').checked?'sections':'model';
    const params={mode,id,source:safe,candidate:mode==='review'?JSON.parse($('manualPlan').value):undefined};
    if(mode!=='model') {
      const p=await api('skill-proposal',params);
      return ()=>show(p);
    }
    const long=profiles.some(p=>p.id===id && p.longProposal);
    const stop=$('stopWaiting'), hint=$('sendHint'), previous=hint.textContent;
    const locked=root.querySelectorAll('#proposalForm :enabled:not(#stopWaiting)');
    locked.forEach(el=>el.disabled=true);
    const controller=new AbortController(), start=performance.now();
    stop.hidden=false;
    stop.onclick=()=>controller.abort();
    const tick=()=>{
      if(!root.isConnected) controller.abort();
      hint.textContent='已等待 '+Math.floor((performance.now()-start)/1000)+' 秒'+(long?' · 页面最多等待 330 秒':'');
    };
    tick();
    const timer=setInterval(tick,1000);
    const deadline=long?setTimeout(()=>controller.abort('timeout'),330000):null;
    try {
      const p=await api('skill-proposal',params,controller.signal);
      return ()=>show(p);
    } catch(e) {
      if(controller.signal.aborted) throw Error((controller.signal.reason==='timeout'?'页面等待超时（330 秒）':'已停止等待')+
        '。后台可能仍在生成，原文已保留。');
      throw e;
    } finally {
      clearInterval(timer);clearTimeout(deadline);
      stop.hidden=true;stop.onclick=null;hint.textContent=previous;
      locked.forEach(el=>el.disabled=false);
    }
  });
  function pendingGroups(groups=[]) {
    if(!groups.length) return '';
    return '<details id="pendingGroups"><summary>查看 '+groups.length+' 类待绑定操作</summary>'+
      groups.map(g=>'<div class="bar"><code>'+esc(g.operation)+'</code><span>'+g.nodes.length+' 个节点</span>'+
        g.nodes.map(id=>'<button class="chip" data-pending="'+esc(id)+'">'+esc(id)+'</button>').join('')+
        '</div>').join('')+'</details>';
  }
  function pendingText(groups=[]) {
    const count=groups.reduce((n,g)=>n+g.nodes.length,0);
    return count?count+' 个节点待绑定，暂不能运行或发布。':'';
  }
  function show(p) {
    result=p;
    const f=p.flow;
    $('proposalForm').hidden=true;
    const report=$('proposalReport');
    report.innerHTML='<div class="bar"><button id="backSource" class="chip">← 返回正文</button><strong>'+f.nodes.length+
      ' 个节点 · '+f.edges.length+' 条连线</strong><span class="spacer"></span><b>尚未执行</b></div>'+
      '<div class="compare"><section><h3>'+(p.archive?'原始工作流':'SKILL.md · 对照原文')+'</h3><div id="sourcePane">'+
      (p.archive?'仅还原归档中的 JSON。请审阅全部节点、脚本和嵌套依赖。':p.source.split('\n').map((s,i)=>
        '<div data-line="'+(i+1)+'"><small>'+(i+1)+'</small><span>'+esc(s||' ')+'</span></div>').join(''))+
      '</div></section><section><h3>画布预览</h3>'+diagram(f,esc)+'<div id="nodeInfo"></div></section></div>'+
      (p.warnings||[]).map((w,i)=>'<button class="notice" data-warning="'+i+'">'+
        esc(w.node+' · L'+w.line+' · '+w.message)+'</button>').join('')+
      (p.issues.length?'<div class="error" id="issues">'+p.issues.map((issue,i)=>'<button data-problem="'+i+'">'+
        esc([issue.node,issue.line?'L'+issue.line:'',issue.message].filter(Boolean).join(' · '))+'</button>').join('')+'</div>':
        '')+
      (p.pending?.length&&!p.issues.length?'<p class="note">'+pendingText(p.pending)+'可先保存草稿。</p>'+pendingGroups(p.pending):'')+
      '<details id="advanced"><summary>'+(p.archive?'查看归档 JSON':'编辑节点、连线和原文行号 · JSON')+'</summary>'+
      '<textarea rows="12" spellcheck="false" class="code" id="planJson" '+(p.archive?'readonly':'')+'></textarea></details>'+
      '<div class="bar"><input id="draftName" aria-label="新草稿名称" placeholder="新草稿名称"><button id="recheck" class="outline">重新校验</button>'+
      (!p.archive?'<button id="backupProposal" class="outline">下载备份</button>':'')+
      '<button id="saveAs" class="primary">确认另存草稿</button></div>'+
      (p.issues.length&&!p.archive?'<p class="note">还有 '+p.issues.length+' 项待处理。可先下载含已检查正文与节点的 JSON，之后在「从 Skill 生成」中选择备份继续。修复后请重新校验。</p>':'')+
      '<small>另存不会修改原画布或发布。脱敏原文与行号仅保存在工作区，不随 ZIP 导出。</small>';
    const json=$('planJson');
    json.value=pretty({flow:f,sourceMap:p.sourceMap});
    $('draftName').value=f.name||'';
    $('saveAs').disabled=!!p.issues.length;
    const dirty=()=>{generation++;$('saveAs').disabled=true;message('内容已修改，请重新校验');};
    json.oninput=dirty;
    $('draftName').oninput=()=>{generation++;};
    $('backSource').onclick=()=>{generation++;report.replaceChildren();$('proposalForm').hidden=false;message();};
    function highlight(lines) {
      const source=$('sourcePane');
      source.querySelectorAll('[data-line]').forEach(row=>row.classList.toggle('mark',lines.includes(+row.dataset.line)));
      const first=source.querySelector('.mark');
      if(first) source.scrollTop=Math.max(0,first.offsetTop-42);
    }
    function select(i) {
      const n=f.nodes[i];
      const available=p.bindings?.[n.id]??[];
      report.querySelectorAll('[data-index]').forEach(g=>g.classList.toggle('chosen',+g.dataset.index===i));
      const lines=p.sourceMap[n.id];
      highlight(Array.isArray(lines)?lines:[]);
      const cited=Array.isArray(lines)?lines.filter(Number.isInteger).map(line=>
        'L'+line+'  '+(p.source.split('\n')[line-1]||'无有效原文')).join('\n'):'';
      const rules=Array.isArray(n.rules)?n.rules.map((rule,k)=>Array.isArray(rule?.tests)?
        (n.cases?.[k]?n.cases[k]+' · ':'')+rule.tests.map(t=>[t?.field,ops[t?.op]||t?.op,JSON.stringify(t?.value)].join(' '))
          .join(rule.mode==='any'?' 或 ':' 且 '):pretty(rule)).join('\n'):'';
      $('nodeInfo').innerHTML='<div class="bar"><strong>'+esc(n.label||n.id)+'</strong><small>'+esc(n.id)+' · '+esc(n.type)+'</small></div>'+
        (rules&&cited?'<div class="pair"><div>分支条件<pre>'+esc(rules)+'</pre></div><div>引用原句<pre>'+
          esc(cited)+'</pre></div></div>':cited?'<pre>'+esc(cited)+'</pre>':'')+
        (n.rules?'<details><summary>完整节点配置</summary><pre>'+esc(pretty(n))+'</pre></details>':
          '<pre>'+esc(pretty(n))+'</pre>')+
        (n.type==='business'&&!p.archive?'<label>绑定已授权服务 <select id="binding" '+(available.length?'':'disabled')+'><option value="">'+
        (available.length?'请选择':'暂无匹配的授权服务')+'</option>'+
        available.map(s=>'<option>'+esc(s)+'</option>').join('')+'</select></label>':'');
      const binding=$('binding');
      if(binding) {
        try {
          const current=JSON.parse(json.value).flow.nodes.find(row=>row.id===n.id)?.service;
          binding.value=available.includes(current)?current:'';
        } catch {message('提案 JSON 格式有误，请修正后重新校验',true);}
        binding.onchange=()=>{
          try {
            const x=JSON.parse(json.value);
            x.flow.nodes.find(row=>row.id===n.id).service=binding.value;
            json.value=pretty(x);dirty();
          } catch(e){message(e.message,true);}
        };
      }
    }
    report.querySelectorAll('[data-index]').forEach(g=>{
      g.onclick=()=>select(+g.dataset.index);
      g.onkeydown=e=>{if(e.key==='Enter'||e.key===' ')g.onclick();};
    });
    report.querySelectorAll('[data-pending]').forEach(b=>b.onclick=()=>{
      select(f.nodes.findIndex(n=>n.id===b.dataset.pending));
      $('nodeInfo').scrollIntoView({block:'nearest'});
    });
    report.querySelectorAll('[data-problem]').forEach(b=>b.onclick=()=>{
      const issue=p.issues[+b.dataset.problem], index=f.nodes.findIndex(n=>n.id===issue.node);
      if(index>=0) select(index);
      if(issue.line) highlight([issue.line]);
    });
    report.querySelectorAll('[data-warning]').forEach(b=>b.onclick=()=>{
      select(f.nodes.findIndex(n=>n.id===p.warnings[+b.dataset.warning].node));
    });
    select(0);
    function request(){
      const x=JSON.parse(json.value);
      x.flow.name=$('draftName').value.trim();
      return {flow:x.flow,sourceMap:x.sourceMap,dependencies:result.dependencies,archive:result.archive,source:result.source};
    }
    if($('backupProposal')) $('backupProposal').onclick=()=>{
      try {
        const {flow,sourceMap,dependencies,source}=request();
        const backup=new Blob([JSON.stringify({flow,sourceMap,dependencies,source})],{type:'application/json'});
        if(backup.size>4194304) throw Error('提案备份超过 4 MiB，请精简后重试');
        app.download(backup,(flow.name||'skillloom')+'.proposal.json');
      } catch(e){message(e.message,true);}
    };
    display('recheck',async()=>{
      const checked=await api('skill-proposal-check',request());
      return ()=>show(checked);
    });
    display('saveAs',async()=>{
      const checked=request();
      app.checkImport(checked.flow);
      if(checked.flow.name===app.project().flow.name) throw Error('请使用不同于当前画布的新名称');
      report.inert=true;
      let d;
      try {d=await api('skill-proposal-save',checked);}
      finally {report.inert=false;}
      return ()=>{
        report.innerHTML='<div class="success" role="status">已保存草稿 v'+d.rev+'。'+pendingText(d.pending)+
          '</div>'+pendingGroups(d.pending)+
          '<button id="openSaved" class="primary">打开新草稿</button>';
        $('desk').scrollTop=0;
        const open=async id=>{
          const r=await api('read',{name:d.name});
          return ()=>{
            load(r.flow,r.rev,r.origin);
            if(id && r.flow.nodes.some(n=>n.id===id)) app.select(id);
          };
        };
        display('openSaved',()=>open());
        report.querySelectorAll('[data-pending]').forEach((b,i)=>{
          b.id='openPending'+i;
          display(b.id,()=>open(b.dataset.pending));
        });
      };
    });
    $('desk').scrollTop=0;
  }
}
