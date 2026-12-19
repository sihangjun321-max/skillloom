// Optional browser test. Run against a local studio on the default port.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');

async function test(page) {
  const errors = [];
  page.setDefaultTimeout(7000);
  page.on('pageerror', e => errors.push(e.message));
  page.on('dialog', dialog => dialog.accept());
  await page.goto(process.env.STUDIO_URL || 'http://127.0.0.1:8765/');
  await page.waitForSelector('.node');
  assert.equal(await page.locator('.palette').count(), 15);
  assert.equal(await page.locator('.node').count(), 6);
  assert(await page.isDisabled('#export'));
  if (process.env.SCREENSHOT) await page.screenshot({path: process.env.SCREENSHOT});
  const canvas=await page.innerText('#filename');
  const project={name:'lab-01-plan-scope',rev:2,owner:'local',rights:['owner','view','edit','run','history']};
  await page.route('**/api/list',r=>r.fulfill({json:{user:'local',flows:[project,{...project,name:canvas}],services:[]}}));
  await page.route('**/api/read',r=>{
    assert.equal(r.request().postDataJSON().name,canvas);
    return r.fulfill({json:{rev:2,flow:{name:canvas},versions:[{version:1,author:'local',created:1}]}});
  });
  await page.click('#workspace');
  await page.waitForSelector('#persist');
  assert.deepEqual(await page.locator('#tabs button').allTextContents(),['版本管理','触发运行','AI 编排']);
  assert.equal(await page.innerText('#managedName'),canvas);
  assert(!(await page.innerText('#deskBody')).includes(project.name));
  assert((await page.innerText('#releaseTitle')).includes(canvas));
  let sendDiff;
  const pending=new Promise(resolve=>{sendDiff=resolve;});
  await page.route('**/api/diff',async r=>{
    await pending;
    await r.fulfill({json:{flow:{name:project.name}}});
  });
  await Promise.all([page.waitForRequest('**/api/diff'),page.click('#view1')]);
  await page.click('#tab1');
  await page.click('#tab0');
  await page.waitForSelector('#persist');
  const diffResponse=page.waitForResponse('**/api/diff');
  sendDiff();
  await (await diffResponse).finished();
  assert.equal(await page.innerText('#managedName'),canvas);
  assert.equal(await page.innerText('#comparison'),'');
  await page.unroute('**/api/diff');
  await page.click('#tab1');
  assert.equal(await page.innerText('#deskBody h3:first-child'),canvas);
  await page.route('**/api/tasks',r=>r.fulfill({json:{jobs:[],runs:[]}}));
  await page.click('#tasks');
  await page.waitForSelector('#toTrigger');
  assert.match(await page.innerText('#deskBody'),/暂无待处理任务/);
  await page.unroute('**/api/tasks');
  await page.click('#closeDesk');
  assert.equal(await page.innerText('#filename'),canvas);
  await page.unroute('**/api/read');
  await page.unroute('**/api/list');
  await page.click('#files');
  await page.click('#fromSkill');
  if(process.env.TEST_LEGACY_CODEX) {
    const source='正文需保留';
    const catalog=await page.request.post(new URL('/api/models',page.url()).href,{
      headers:{Origin:new URL(page.url()).origin,'X-Skillloom':'1'},data:{}});
    const {models,builtinCodex}=await catalog.json();
    assert.equal(models.length,1);
    assert.equal(models[0].model,'gpt-6.3-astra');
    assert.equal(await page.inputValue('#strategy'),builtinCodex.id);
    assert.match(await page.innerText('#proposalRoute'),/300 秒/);
    await page.fill('#skillSource',source);
    await page.selectOption('#strategy',models[0].id);
    assert.match(await page.innerText('#proposalRoute'),/60 秒/);
    await page.click('#sanitize');
    await page.route('**/api/skill-proposal',r=>r.fulfill({status:504,json:{error:'上游网关超时（HTTP 504）'}}),{times:1});
    await page.click('#generate');
    await page.waitForSelector('#message:text("504")');
    await page.click('#useBuiltin');
    assert.equal(await page.inputValue('#skillSource'),source);
    assert.equal(await page.inputValue('#strategy'),builtinCodex.id);
    assert(await page.isDisabled('#generate'));
    assert.match(await page.innerText('#proposalRoute'),/330 秒/);
  }
  if(process.env.TEST_LONG_PROPOSAL) {
    const source='# 工单分级\n读取工单正文 text。\n若包含「闪退」，标为紧急。\n其余标为普通，返回优先级。';
    await page.fill('#skillSource',source);
    await page.click('#sanitize');
    await page.route('**/api/skill-proposal',()=>{}, {times:1});
    await page.click('#generate');
    await page.waitForSelector('#stopWaiting');
    assert(await page.isDisabled('#generate'));
    await page.click('#stopWaiting');
    await page.waitForSelector('#message:text("后台")');
    assert.equal(await page.inputValue('#skillSource'),source);
    const started=Date.now();
    await page.click('#generate');
    await page.waitForSelector('#sendHint:text("已等待")');
    await page.waitForSelector('#saveAs',{timeout:135000});
    assert(Date.now()-started>=115000);
    assert.equal(await page.locator('.miniGraph g').count(),5);
    console.log('Whole proposal received after',(Date.now()-started)/1000,'seconds');
    await page.click('#backSource');
  }
  await page.click('#sampleSkill');
  await page.click('#generate');
  await page.waitForSelector('#saveAs');
  assert.equal(await page.locator('.miniGraph g').count(),5);
  await page.click('[data-index="1"]');
  assert.match(await page.innerText('#sourcePane .mark'), /闪退/);
  await page.locator('[data-index="1"]').blur();
  if (process.env.PROPOSAL_SCREENSHOT) await page.screenshot({path: process.env.PROPOSAL_SCREENSHOT});
  await page.click('#advanced summary');
  const plan=JSON.parse(await page.inputValue('#planJson'));
  plan.sourceMap.check=[1];
  await page.fill('#planJson',JSON.stringify(plan));
  await page.click('#recheck');
  await page.click('#pendingGroups summary');
  assert.equal(await page.locator('#proposalReport #pendingGroups').count(),1);
  assert(await page.isEnabled('#saveAs'));
  await page.click('[data-warning="0"]');
  assert.match(await page.innerText('#sourcePane .mark'),/工单分级/);
  assert.match(await page.innerText('#nodeInfo'),/L1.*工单分级/);
  await page.click('#advanced summary');
  plan.sourceMap.check=[3];
  await page.fill('#planJson',JSON.stringify(plan));
  await page.click('#recheck');
  await page.waitForSelector('#pendingGroups',{state:'detached'});
  await page.click('#backSource');
  await page.selectOption('#strategy','review');
  const cmd='python3 <skill_dir>/scripts/score.py --prism <trace> --inspect';
  const source='检查轨迹\n'+cmd;
  const candidate={flow:{name:'check-trace',description:'Inspect a trace',
    nodes:[{type:'start',id:'start'},{type:'business',id:'inspect',reference:cmd},{type:'end',id:'end'}],
    edges:[{source:'start',port:'out',target:'inspect'},{source:'inspect',port:'out',target:'end'}]},
    sourceMap:{start:[1],inspect:[2],end:[2]}};
  await page.fill('#skillSource',source);
  await page.fill('#manualPlan',JSON.stringify(candidate));
  await page.click('#sanitize');
  await page.click('#generate');
  await page.click('#pendingGroups summary');
  assert.equal(await page.locator('[data-problem]').count(),0);
  await page.click('[data-pending="inspect"]');
  assert(await page.isDisabled('#binding'));
  assert(await page.isEnabled('#saveAs'));
  const pendingName='pending-trace-'+Date.now();
  await page.fill('#draftName',pendingName);
  const [backup]=await Promise.all([page.waitForEvent('download'),page.click('#backupProposal')]);
  const contents=await require('node:fs/promises').readFile(await backup.path());
  assert.equal(JSON.parse(contents).source,source);
  await page.click('#backSource');
  await page.setInputFiles('#skillFile',{name:backup.suggestedFilename(),mimeType:'application/json',buffer:contents});
  await page.waitForSelector('#pendingGroups');
  assert.equal(await page.inputValue('#draftName'),pendingName);
  assert(await page.isEnabled('#saveAs'));
  assert.equal(await page.inputValue('#strategy'),'review');
  await page.route('**/api/skill-proposal-save',r=>r.fulfill({status:400,json:{error:'名称已存在，请使用新名称'}}),{times:1});
  const beforeSave=await page.inputValue('#planJson');
  await page.click('#saveAs');
  await page.waitForSelector('#message:text("名称已存在")');
  assert.equal(await page.inputValue('#planJson'),beforeSave);
  assert(await page.isEnabled('#backupProposal'));
  assert.equal(await page.locator('#proposalReport .success').count(),0);
  await page.fill('#draftName',pendingName+'-copy');
  await page.click('#saveAs');
  await page.waitForSelector('#openSaved');
  assert.match(await page.innerText('#proposalReport .success'),/草稿 v1/);
  assert.match(await page.innerText('#pendingGroups summary'),/1 个节点待绑定/);
  await page.click('#pendingGroups summary');
  await page.click('[data-pending="inspect"]');
  await page.waitForSelector('#details [data-field="service"]');
  assert.match(await page.innerText('#details'),/待绑定/);
  assert.match(await page.innerText('#details'),/scripts\/score.py/);
  await page.click('#workspace');
  await page.click('#publish');
  await page.waitForSelector('#message:text("待绑定")');
  await page.click('#closeDesk');
  await page.click('#undo');
  assert.equal(await page.locator('.node').count(),6);

  const run = async () => {
    await page.click('#run');
    await page.waitForSelector('.success,.error');
    assert.equal(await page.locator('.error').count(), 0, await page.innerText('#details'));
    return JSON.parse(await page.locator('#details pre').first().textContent());
  };
  assert.equal((await run()).priority, '高');
  const [download] = await Promise.all([page.waitForEvent('download'), page.click('#export')]);
  assert.equal(download.suggestedFilename(), 'feedback-digest.zip');
  const archive = await download.path();
  if (process.env.SAMPLE_ZIP) await download.saveAs(process.env.SAMPLE_ZIP);
  const choose = async (button, file) => {
    const [chooser] = await Promise.all([page.waitForEvent('filechooser'), page.click(button)]);
    await chooser.setFiles(file);
  };
  await page.click('#files');
  await page.click('#new');
  await page.fill('[data-field=description]', 'Uppercase a JSON string.');
  await page.fill('[data-field=input]', '"hello"');
  await page.click('[title="Python 脚本"]');
  await page.fill('[data-field=code]', 'result = data.upper()');
  await page.click('[data-id=start] .out');
  await page.click('[data-id^=python] .in');
  await page.dragAndDrop('[data-id^=python] .out', '[data-id=end] .in');
  assert.equal(await run(), 'HELLO');
  await page.click('[data-id^=python] .nodeTitle');
  await page.fill('[data-field=code]', 'result = data.lower()');
  assert(await page.isDisabled('#export'));
  await page.click('#undo');
  await page.reload();
  assert.equal(await run(), 'HELLO');

  await page.click('[data-id^=python] .nodeTitle');
  await page.click('#delete');
  await page.click('[title="Skill 技能"]');
  const fs = require('node:fs');
  await choose('#attach', {name: 'child.zip', mimeType: 'application/zip', buffer: fs.readFileSync(archive)});
  await page.waitForSelector('text=查看嵌套工作流');
  await page.click('[data-id=start] .out');
  await page.click('[data-id^=skill] .in');
  await page.click('[data-id^=skill] .out');
  await page.click('[data-id=end] .in');
  assert.deepEqual(await run(), {keywords: [], length: 5, priority: '普通'});
  await page.click('[data-id^=skill] .nodeTitle');
  await choose('#attach', {name: 'SKILL.md', mimeType: 'text/markdown', buffer: Buffer.from('Translate.')});
  assert.equal(await page.inputValue('[data-field=instructions]'), 'Translate.');
  assert(await page.isDisabled('#export'));
  for (const [name, field] of [['LLM 模型','model'], ['判断','expression'], ['分支','cases'],
                               ['HTTP 请求','method'], ['MCP 工具','tool']]) {
    await page.click('[title="'+name+'"]');
    await page.waitForSelector('[data-field="'+field+'"]');
    await page.click('#delete');
  }
  assert.deepEqual(errors, []);
  console.log('Editor smoke test passed');
  const legacy={name:'legacy',description:'Existing overlapping positions',edges:[],
    nodes:[{type:'branch',cases:['a','b','c','d','e'],id:'decide',x:252,y:-75},
           {type:'python',id:'route0',code:'result = data',x:252,y:125},
           {type:'start',id:'start',x:0,y:0}]};
  await page.click('#files');
  await choose('#load',{name:'legacy.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(legacy))});
  await page.waitForSelector('[data-id=route0]');
  const upper=await page.locator('[data-id=decide]').boundingBox();
  const lower=await page.locator('[data-id=route0]').boundingBox();
  assert(lower.y>=upper.y+upper.height,'Imported branch overlaps route0');
  assert.equal(await page.locator('[data-id=start]').evaluate(n=>n.style.top),'0px');
  if (process.env.TEST_NETWORK_URL) {
    await page.click('#files');await page.click('#new');
    await page.fill('[data-field=name]', 'network-'+Date.now());
    await page.fill('[data-field=description]', 'Echo an integer');
    await page.fill('[data-field=input]', '{"count":7}');
    await page.click('[title="HTTP 请求"]');
    await page.fill('[data-field=url]', process.env.TEST_NETWORK_URL+'/echo');
    await page.selectOption('[data-field=method]', 'POST');
    await page.fill('[data-field=body]', '{"n":"{{data.count}}"}');
    await page.click('[title="MCP 工具"]');
    await page.fill('[data-field=url]', process.env.TEST_NETWORK_URL+'/mcp');
    await page.click('#discover');
    await page.selectOption('#toolList',{label:'echo'});
    assert.equal(await page.inputValue('[data-field=tool]'),'echo');
    await page.fill('[data-field=arguments]', '{"value":"{{data.body.data.n}}"}');
    for (const [a,b] of [['start','http'],['http','mcp'],['mcp','end']]) {
      await page.click('[data-id^='+a+'] .out');
      await page.click('[data-id^='+b+'] .in');
    }
    assert.deepEqual(await run(),{value:7});
    for (const release of [1,2]) {
      await page.click('#files');await page.click('#versions');
      await page.click('#persist');await page.waitForSelector('#message:text("草稿已保存")');
      await page.fill('#releaseNote','Echo '+release);
      await page.click('#publish');await page.waitForSelector('#message:text("已发布 v'+release+'")');
      if (release===1) {
        await page.click('#closeDesk');await page.click('[data-id^=mcp] .nodeTitle');
        await page.fill('[data-field=label]', 'Echo new');
      }
    }
    await page.selectOption('#compareFrom','v1');await page.selectOption('#compareTo','v2');
    await page.click('#compare');
    await page.waitForSelector('#comparison pre:text("Echo new")');
    await page.selectOption('#compareFrom','v2');
    assert.equal(await page.innerText('#comparison'),'');
    await page.selectOption('#compareTo',{label:'草稿 v2'});
    assert.doesNotMatch(await page.innerText('#deskBody'),/\br\d+\b/);
    await page.click('#compare');
    await page.waitForSelector('#comparison pre:text("无差异")');
    await page.selectOption('#compareTo','v1');
    assert.equal(await page.innerText('#comparison'),'');
    let resolveOld;
    const old=new Promise(resolve=>{resolveOld=resolve;});
    await page.route('**/api/diff',async r=>{
      await old;
      await r.fulfill({json:{diff:'late result'}});
    },{times:1});
    await Promise.all([page.waitForRequest('**/api/diff'),page.click('#compare')]);
    await page.selectOption('#compareTo',{label:'草稿 v2'});
    await page.click('#compare');
    await page.waitForSelector('#comparison pre:text("无差异")');
    const late=page.waitForResponse('**/api/diff');
    resolveOld();
    await (await late).finished();
    assert.equal(await page.innerText('#comparison pre'),'无差异');
    await page.click('#view1');
    await page.waitForSelector('#comparison h3:text("只读快照")');
    assert.doesNotMatch(await page.innerText('#comparison pre'), /Echo new/);
    if(process.env.VERSION_SCREENSHOT) await page.screenshot({path:process.env.VERSION_SCREENSHOT});
    await page.click('#rollback1');await page.waitForSelector('#message:text("v3")');
    await page.click('#revisionList summary');
    await page.click('#restore-r1');
    await page.waitForSelector('#desk',{state:'hidden'});
    assert.doesNotMatch(await page.innerText('#nodes'), /Echo new/);
    await page.fill('[data-field=input]', '{"count":7}');
    assert.deepEqual(await run(),{value:7});
    const sourceName=await page.innerText('#filename');
    await page.click('#files');await page.click('#new');
    await page.click('#files');
    await page.selectOption('#switchFlow',sourceName);
    await page.selectOption('#switchVersion',{label:'发布 v2'});
    assert.equal(await page.innerText('#filename'),'my-workflow');
    await page.click('#openVersion');
    await page.waitForSelector('#canvasVersion:text("发布 v2")');
    assert.equal(await page.innerText('#filename'),sourceName);
    assert.match(await page.innerText('#nodes'),/Echo new/);
    await page.click('#workspace');
    await page.waitForSelector('#persist');
    assert.equal(await page.locator('#publish').count(),0);
    assert.match(await page.innerText('#deskBody'),/另存为新草稿版本/);
    assert.equal(await page.innerText('#canvasSource'),'发布 v2');
    assert.equal(await page.inputValue('#compareFrom'),'v2');
    await page.click('#tab1');
    assert.equal(await page.inputValue('#version'),'v2');
    await page.click('#closeDesk');
    await page.click('#files');
    await page.selectOption('#switchVersion',{label:'草稿 v1'});
    await page.click('#openVersion');
    await page.waitForSelector('#canvasVersion:text("草稿 v1")');
    assert.doesNotMatch(await page.innerText('#nodes'), /Echo new/);
    await page.click('#workspace');await page.click('#persist');
    await page.waitForSelector('#message:text("草稿已保存 · v4")');
    await page.click('#closeDesk');
    assert.equal(await page.innerText('#canvasVersion'),'草稿 v4');
    await page.click('#workspace');await page.click('#tab1');
    assert.equal(await page.inputValue('#version'),'');
    await page.click('#closeDesk');
    const overlap={...legacy,name:'overlap-'+Date.now()};
    const save=await page.request.post(new URL('/api/save',page.url()).href,{
      headers:{Origin:new URL(page.url()).origin,'X-Skillloom':'1'},data:{name:overlap.name,flow:overlap,rev:0}});
    assert(save.ok());
    const loadDraft=async()=>{
      await page.click('#files');
      await page.selectOption('#switchFlow',overlap.name);
      await page.click('#openVersion');
      await page.waitForSelector('#menu',{state:'hidden'});
      await page.click('#workspace');
      await page.waitForSelector('#persist');
      assert(!(await page.innerText('#deskBody')).includes(sourceName));
    };
    await loadDraft();
    assert.match(await page.innerText('#deskBody'),/已自动调整布局，尚未保存/);
    await page.reload();
    await page.waitForSelector('#canvasVersion:text("草稿 v1")');
    await page.click('#workspace');await page.waitForSelector('#persist');
    assert.match(await page.innerText('#deskBody'),/已自动调整布局，尚未保存/);
    await page.click('#discardLayout');
    assert.equal(await page.locator('[data-id=route0]').evaluate(n=>n.style.top),'125px');
    await page.click('#closeDesk');
    await loadDraft();
    await page.click('#persist');
    await page.waitForSelector('#message:text("草稿已保存")');
    await page.click('#closeDesk');
    await loadDraft();
    assert.match(await page.innerText('#deskBody'),/已同步/);
    assert.equal(await page.locator('#discardLayout').count(),0);
    assert.notEqual(await page.locator('[data-id=route0]').evaluate(n=>n.style.top),'125px');
    await page.click('#closeDesk');
    await page.click('[data-id=decide] .nodeTitle');
    await page.fill('[data-field=cases]','new,other');
    await page.click('#workspace');await page.waitForSelector('#persist');
    assert.match(await page.innerText('#deskBody'),/内容已修改/);
    await page.click('#closeDesk');
    assert.deepEqual(errors, []);
    console.log('Network workflow and version history smoke tests passed');
  }
  if (process.env.TEST_MODEL_URL) {
    await page.click('#models');
    await page.fill('#label', 'Smoke local');
    await page.fill('#base', process.env.TEST_MODEL_URL);
    await page.fill('#model', process.env.TEST_MODEL_ID || 'tiny');
    await page.fill('#secret', 'smoke-only-key');
    await page.fill('#temp', '0');
    await page.fill('#tokens', '32');
    await page.click('#saveModel');
    await page.waitForSelector('#message:text("配置已保存")');
    await page.click('#test0');
    await page.waitForSelector('#message:text("连接成功")');
    if (process.env.MODEL_SCREENSHOT) await page.screenshot({path: process.env.MODEL_SCREENSHOT});
    await page.click('#closeDesk');
    await page.click('#files');await page.click('#new');
    await page.fill('[data-field=name]', 'smoke-'+Date.now());
    await page.fill('[data-field=description]', 'Answer a question');
    await page.fill('[data-field=input]', '"What is the capital of France?"');
    await page.click('[title="LLM 模型"]');
    assert.equal(await page.inputValue('[data-field=model]'), process.env.TEST_MODEL_ID || 'tiny');
    await page.fill('[data-field=prompt]', '{{data}}');
    await page.click('#debug');await page.click('#probe');
    await page.waitForSelector('#result pre');
    console.log('LLM debug', await page.innerText('#result pre'));
    await page.click('#closeDesk');
    await page.click('[data-id=start] .out');await page.click('[data-id^=llm] .in');
    await page.click('[data-id^=llm] .out');await page.click('[data-id=end] .in');
    const result=await run();
    assert(result.length);
    console.log('LLM workflow',result);
    const [zip]=await Promise.all([page.waitForEvent('download'),page.click('#export')]);
    if (process.env.MODEL_ZIP) await zip.saveAs(process.env.MODEL_ZIP);
    assert(!(await page.evaluate(()=>JSON.stringify(localStorage))).includes('smoke-only-key'));
    await page.click('#workspace');
    await page.click('#persist');await page.waitForSelector('#message:text("草稿已保存")');
    await page.click('#publish');await page.waitForSelector('#message:text("已发布")');
    await page.click('#tab1');await page.click('#submitRun');
    await page.waitForSelector('#message:text("已提交运行")');
    await page.click('#submitRun');
    await page.waitForSelector('#message:text("复用已有运行")');
    await page.click('#currentRun');
    for(let i=0;i<15 && !await page.locator('#deskBody strong:text("成功")').count();i++){
      await page.waitForTimeout(300);await page.click('#again');
    }
    assert.match(await page.innerText('#deskBody'),/成功/);
    await page.click('#closeDesk');
    assert.deepEqual(errors, []);
    console.log('Model and workspace smoke tests passed');
  }
  await page.route('**/session',r=>r.fulfill({json:{team:true}}));
  await page.route('**/api/list',r=>r.fulfill({json:{user:'test',flows:[],services:[]}}));
  await page.route('**/api/models',r=>r.fulfill({json:{models:[]}}));
  await page.reload();
  await page.fill('#token','local-test');
  await page.click('#signIn');
  await page.waitForSelector('.node');
  await page.click('#workspace');
  assert.deepEqual(await page.locator('#tabs button').allTextContents(),['版本管理','触发运行','AI 编排']);
  assert.deepEqual(errors,[]);
}

(async () => {
  const browser = await chromium.launch({channel: process.env.CHROME_CHANNEL || undefined});
  try {
    await test(await browser.newPage({viewport: {width: 1440, height: 900}}));
  } finally {
    await browser.close();
  }
})().catch(error => {console.error(error); process.exitCode = 1;});
