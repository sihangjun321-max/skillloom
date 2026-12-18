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
  assert.equal(await page.locator('.palette').count(), 13);
  assert.equal(await page.locator('.node').count(), 6);
  assert(await page.isDisabled('#export'));
  if (process.env.SCREENSHOT) await page.screenshot({path: process.env.SCREENSHOT});
  await page.click('#files');
  await page.click('#fromSkill');
  await page.click('#sampleSkill');
  await page.click('#generate');
  await page.waitForSelector('#saveAs');
  assert.equal(await page.locator('.miniGraph g').count(),5);
  await page.click('[data-index="1"]');
  assert.match(await page.innerText('#sourcePane .mark'), /闪退/);
  await page.locator('[data-index="1"]').blur();
  if (process.env.PROPOSAL_SCREENSHOT) await page.screenshot({path: process.env.PROPOSAL_SCREENSHOT});
  await page.click('#closeDesk');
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
  for (const [name, field] of [['LLM 模型','model'], ['判断','expression'], ['分支','cases']]) {
    await page.click('[title="'+name+'"]');
    await page.waitForSelector('[data-field="'+field+'"]');
    await page.click('#delete');
  }
  assert.deepEqual(errors, []);
  console.log('Editor smoke test passed');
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
    await page.click('#tab2');await page.click('#run0');
    for(let i=0;i<15 && !await page.locator('#deskBody strong:text("成功")').count();i++){
      await page.waitForTimeout(300);await page.click('#again');
    }
    assert.match(await page.innerText('#deskBody'),/成功/);
    await page.click('#closeDesk');
    assert.deepEqual(errors, []);
    console.log('Model and workspace smoke tests passed');
  }
}

(async () => {
  const browser = await chromium.launch({channel: process.env.CHROME_CHANNEL || undefined});
  try {
    await test(await browser.newPage({viewport: {width: 1440, height: 900}}));
  } finally {
    await browser.close();
  }
})().catch(error => {console.error(error); process.exitCode = 1;});
