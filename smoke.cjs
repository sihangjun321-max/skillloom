// Optional browser test. Run against a local studio on the default port.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');

async function test(page) {
  const errors = [];
  page.setDefaultTimeout(7000);
  page.on('pageerror', e => errors.push(e.message));
  page.on('dialog', dialog => dialog.accept());
  await page.goto('http://127.0.0.1:8765/');
  await page.waitForSelector('.node');
  assert.equal(await page.locator('.palette').count(), 8);
  assert.equal(await page.locator('.node').count(), 6);
  assert(await page.isDisabled('#export'));
  if (process.env.SCREENSHOT) await page.screenshot({path: process.env.SCREENSHOT});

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
}

(async () => {
  const browser = await chromium.launch({channel: process.env.CHROME_CHANNEL || undefined});
  try {
    await test(await browser.newPage({viewport: {width: 1440, height: 900}}));
  } finally {
    await browser.close();
  }
})().catch(error => {console.error(error); process.exitCode = 1;});
