import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { expect, test } from '@playwright/test';

test.beforeEach(async ({ context }) => {
  await context.route('**/*', route => {
    const hostname = new URL(route.request().url()).hostname;
    return hostname === '127.0.0.1' ? route.continue() : route.abort();
  });
});

test('analyzes all three examples, renders the six tabs and replays the same result', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Load example files' }).click();
  const selectedFiles = page.getByRole('list', { name: 'Selected files' });
  await expect(selectedFiles.getByText('plate_run_07.xlsx', { exact: true })).toBeVisible();
  await expect(selectedFiles.getByText('qpcr_ct.csv', { exact: true })).toBeVisible();
  await expect(selectedFiles.getByText('unknown_a.txt', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Run analysis' }).click();
  await expect(page.getByRole('progressbar', { name: 'Pipeline stages complete' })).toHaveAttribute('aria-valuenow', '7', { timeout: 45_000 });
  await expect(page.getByText('Live analysis', { exact: true })).toBeVisible();
  await expect(page.getByRole('list', { name: 'Analysis decisions' })).toContainText(/Held-out.*pass/i);

  const dataset = page.getByLabel('Result dataset');
  await expect(dataset.locator('option')).toHaveCount(3);

  const overview = page.getByRole('region', { name: 'Run overview' });
  await expect(overview.getByText('Pipeline stages', { exact: true }).locator('..')).toContainText('7 / 7');
  await expect(overview.getByText('Observations', { exact: true }).locator('..').locator('dd')).toHaveText(/^\d[\d,]*$/);
  await overview.getByRole('link', { name: /figure checks/i }).click();
  await expect(page.getByRole('tab', { name: 'Compliance' })).toHaveAttribute('aria-selected', 'true');
  const shortcuts = page.getByRole('region', { name: 'Datasets' });
  await shortcuts.getByRole('link', { name: /qpcr_ct\.csv/i }).click();
  await expect(dataset).toHaveValue('qpcr_ct.csv');
  await shortcuts.getByRole('link', { name: /plate_run_07\.xlsx/i }).click();
  await expect(dataset).toHaveValue('plate_run_07.xlsx');

  await page.getByRole('combobox', { name: 'Interface language' }).selectOption('zh-CN');
  await expect(page.getByRole('tablist', { name: '结果视图' }).getByRole('tab')).toHaveText(['数据', '设计', '统计', '论文', '合规检查', '归档']);
  await expect(page.getByRole('tab', { name: '合规检查' })).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('tabpanel').getByRole('heading', { name: '图表合规性' })).toBeVisible();
  await page.getByRole('tab', { name: '数据' }).click();
  await expect(page.getByRole('table', { name: '数据预览' })).toBeVisible();
  await expect(page.getByRole('combobox', { name: '结果数据集' })).toHaveValue('plate_run_07.xlsx');
  await expect(page.getByText('实时分析', { exact: true })).toBeVisible();
  const localizedSearch = page.getByRole('searchbox', { name: '搜索决策' });
  await localizedSearch.fill('数据结构');
  const decisions = page.getByRole('list', { name: '分析决策' });
  await expect(decisions.getByRole('listitem').first()).toContainText('数据结构');
  await expect(decisions.locator('[title="置信度"]').first()).toBeVisible();
  await localizedSearch.clear();
  await page.getByRole('combobox', { name: '界面语言' }).selectOption('en');
  await expect(page.getByRole('tab', { name: 'Data' })).toHaveAttribute('aria-selected', 'true');

  const search = page.getByRole('searchbox', { name: 'Search decisions' });
  await search.fill('held-out');
  const log = page.getByRole('list', { name: 'Analysis decisions' });
  await expect(log.getByRole('listitem').first()).toContainText(/held-out/i);
  await search.fill('no-matching-decision-test');
  await expect(page.getByText('No decisions match these filters.')).toBeVisible();
  await search.clear();
  const stage = page.getByLabel('Filter decisions by stage');
  await stage.selectOption('schema');
  await expect(log.getByRole('listitem').first()).toContainText('Schema');
  await stage.selectOption('');

  await page.getByRole('tab', { name: 'Data' }).click();
  const preview = page.getByRole('table', { name: 'Data preview' });
  await expect(preview.getByRole('row')).toHaveCount(21);
  await expect(page.getByRole('columnheader', { name: /^Well\b/i })).toBeVisible();

  await page.getByRole('tab', { name: 'Design' }).click();
  await expect(page.getByRole('tabpanel')).toContainText(/sample|subject|biological/i);
  await page.getByRole('tab', { name: 'Stats' }).click();
  await expect(page.getByRole('tabpanel')).toContainText(/naive/i);
  await expect(page.getByRole('tabpanel')).toContainText(/design-aware/i);

  await page.getByRole('tab', { name: 'Paper' }).click();
  await expect(page.getByRole('tabpanel')).toContainText(/methods/i);
  await expect(page.getByRole('tabpanel').getByRole('img')).toBeVisible();
  await expect.poll(() => page.getByRole('tabpanel').getByRole('img').evaluate((node) => (node as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
  await page.getByRole('tab', { name: 'Compliance' }).click();
  await expect(page.getByRole('tabpanel')).toContainText(/axis|width|dpi/i);
  await page.getByRole('tab', { name: 'Bundle' }).click();
  const [archive] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('link', { name: 'Reproducibility bundle' }).click(),
  ]);
  expect(archive.suggestedFilename()).toMatch(/\.zip$/);
  const [manifest] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('link', { name: 'Manifest' }).click(),
  ]);
  expect(manifest.suggestedFilename()).toMatch(/\.json$/);

  await dataset.selectOption({ label: "qpcr_ct.csv" });
  await page.getByRole('tab', { name: 'Stats' }).click();
  await expect(page.getByRole('tabpanel')).toContainText(/paired/i);
  await dataset.selectOption({ label: "unknown_a.txt" });
  await expect(page.getByRole('tabpanel')).toContainText(/concentration|dose/i);
  await page.getByRole('tab', { name: 'Data' }).click();
  await expect(page.getByRole('tabpanel')).toContainText(/held-out/i);
  await expect(page.getByRole('tabpanel')).toContainText(/checks passed/i);

  await page.getByRole('button', { name: 'Run analysis' }).click();
  await expect(page.getByText('Cache replay', { exact: true })).toBeVisible({ timeout: 2_000 });

  await page.getByRole('tab', { name: 'Paper' }).click();
  const rerun = page.waitForResponse((response) => response.url().endsWith('/jobs') && response.request().method() === 'POST');
  await page.getByLabel('Figure template').selectOption('acs');
  expect((await rerun).status()).toBe(202);
  await expect(page.getByRole('progressbar', { name: 'Pipeline stages complete' })).toHaveAttribute('aria-valuenow', '7', { timeout: 45_000 });
  await expect(page.getByText('Live analysis', { exact: true })).toBeVisible();
  await expect(page.getByLabel('Figure template')).toHaveValue('acs');
});

test('lets users recover from an unsupported file on a small screen', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  const run = page.getByRole('button', { name: 'Run analysis' });
  await expect(run).toBeDisabled();
  await page.getByRole('navigation', { name: 'Workspace sections' }).getByRole('link', { name: 'Source files' }).click();
  await expect(page).toHaveURL(/#sources$/);
  const [chooser] = await Promise.all([
    page.waitForEvent('filechooser'),
    page.getByRole('button', { name: 'Browse files' }).click(),
  ]);
  await chooser.setFiles({
    name: 'unsupported.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('a dataset without an instrument schema\n'),
  });
  await page.getByRole('button', { name: 'Run analysis' }).click();
  await expect(page.getByRole('alert').last()).toContainText(/unsupported|schema|could not|recogniz/i);
  await expect(run).toBeEnabled();
  await page.getByRole('button', { name: 'Dismiss error' }).click();
  await expect(page.getByRole('alert')).toHaveCount(0);
  await page.getByRole('button', { name: 'Remove unsupported.txt' }).click();
  await expect(run).toBeDisabled();
  const browse = page.getByRole('button', { name: 'Browse files' });
  await browse.focus();
  const [keyboardChooser] = await Promise.all([page.waitForEvent('filechooser'), browse.press('Enter')]);
  await keyboardChooser.setFiles([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});

test('switches the mobile workspace language, keeps files and remembers the preference', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 760 });
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Analysis workspace' })).toBeVisible();
  await page.getByRole('combobox', { name: 'Interface language' }).selectOption('zh-CN');
  await expect(page.locator('html')).toHaveAttribute('lang', 'zh-CN');
  await expect(page).toHaveTitle('Bench2Paper | 分析工作区');
  await expect(page.getByRole('heading', { name: '分析工作区' })).toBeVisible();
  await page.getByRole('navigation', { name: '工作区导航' }).getByRole('link', { name: '源文件' }).click();
  await expect(page).toHaveURL(/#sources$/);

  const [chooser] = await Promise.all([
    page.waitForEvent('filechooser'),
    page.getByRole('button', { name: '选择文件' }).click(),
  ]);
  await chooser.setFiles({
    name: 'example.json',
    mimeType: 'application/json',
    buffer: Buffer.from('{}'),
  });
  const alert = page.getByRole('alert');
  await expect(alert).toContainText('example.json：不支持此文件类型');
  await page.getByRole('combobox', { name: '界面语言' }).selectOption('en');
  await expect(alert).toContainText('example.json: unsupported file type');
  await page.getByRole('button', { name: 'Dismiss error' }).click();

  await page.getByRole('combobox', { name: 'Interface language' }).selectOption('zh-CN');
  await page.getByRole('button', { name: '加载示例文件' }).click();
  await expect(page.getByRole('list', { name: '已选文件' }).getByRole('listitem')).toHaveCount(3);
  await expect(page.getByRole('button', { name: '运行分析' })).toBeEnabled();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
  await page.getByRole('combobox', { name: '界面语言' }).selectOption('en');
  await expect(page.getByRole('list', { name: 'Selected files' }).getByRole('listitem')).toHaveCount(3);
  await page.getByRole('combobox', { name: 'Interface language' }).selectOption('zh-CN');

  await page.reload();
  await expect(page.getByRole('combobox', { name: '界面语言' })).toHaveValue('zh-CN');
  await expect(page.locator('html')).toHaveAttribute('lang', 'zh-CN');
  await expect(page.getByRole('heading', { name: '分析工作区' })).toBeVisible();
});

test('recovers the completed result when the live event stream stalls', async ({ page }) => {
  let releaseStream!: () => void;
  const stalled = new Promise<void>(resolve => { releaseStream = resolve; });
  await page.route('**/jobs/*/events', async route => {
    await stalled;
    await route.abort().catch(() => {});
  });

  await page.goto('/');
  await page.getByRole('button', { name: 'Load example files' }).click();
  await page.getByRole('button', { name: 'Remove plate_run_07.xlsx' }).click();
  await page.getByRole('button', { name: 'Remove unknown_a.txt' }).click();
  try {
    const connect = page.waitForRequest(/\/jobs\/[^/]+\/events$/);
    const poll = page.waitForResponse(response => /\/jobs\/[^/]+$/.test(response.url()) && response.request().method() === 'GET');
    await page.getByRole('button', { name: 'Run analysis' }).click();
    await connect;
    expect((await poll).ok()).toBe(true);
    await expect(page.getByRole('progressbar', { name: 'Pipeline stages complete' })).toHaveAttribute('aria-valuenow', '7');
    await expect(page.getByRole('combobox', { name: 'Result dataset' })).toHaveValue('qpcr_ct.csv');
    await expect(page.getByRole('button', { name: 'Run analysis' })).toBeEnabled();
  } finally {
    releaseStream();
  }
});

test('localizes invalid inputs and generic server errors without losing the queue', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('combobox', { name: 'Interface language' }).selectOption('zh-CN');
  const [chooser] = await Promise.all([
    page.waitForEvent('filechooser'),
    page.getByRole('button', { name: '选择文件' }).click(),
  ]);
  await chooser.setFiles({
    name: 'empty.csv',
    mimeType: 'text/csv',
    buffer: Buffer.alloc(0),
  });
  const alert = page.getByRole('alert');
  await expect(alert).toContainText('empty.csv：文件为空');
  const run = page.getByRole('button', { name: '运行分析' });
  await expect(run).toBeDisabled();
  await page.getByRole('button', { name: '关闭错误提示' }).click();

  await page.getByRole('button', { name: '加载示例文件' }).click();
  await page.route('**/jobs', route => route.fulfill({ status: 503, json: { detail: [null, { msg: false }] } }));
  await run.click();
  await expect(alert).toContainText('服务器无法完成请求（HTTP 503）。');
  await expect(run).toBeEnabled();
  await expect(page.getByRole('list', { name: '已选文件' }).getByRole('listitem')).toHaveCount(3);
  await page.getByRole('combobox', { name: '界面语言' }).selectOption('en');
  await expect(alert).toContainText('The server could not complete the request (HTTP 503).');
});

test('explains an ambiguous CSV column and clears the notice when the file is replaced', async ({ page }) => {
  await page.goto('/');
  const input = page.locator('input[type=file]');
  await input.setInputFiles({
    name: 'behavior_dataset.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from('Sample,Pattern description\nA,one\nB,two\nC,three\nD,four\n'),
  });
  await page.getByRole('button', { name: 'Run analysis' }).click();
  const alert = page.getByRole('alert');
  await expect(alert.getByRole('heading', { name: 'Check the column headers' })).toBeVisible();
  await expect(alert).toContainText('Pattern description');
  await expect(alert).toContainText('behavior_dataset.csv');
  await expect(alert).toContainText('Save the corrected file and upload it again.');
  await expect(page.getByText('Needs clarification', { exact: true })).toBeVisible();

  await page.getByRole('combobox', { name: 'Interface language' }).selectOption('zh-CN');
  await expect(alert.getByRole('heading', { name: '请检查列名' })).toBeVisible();
  await input.setInputFiles({
    name: 'behavior_dataset.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from('Sample,Signal [mV]\nA,1\nB,2\nC,3\nD,4\n'),
  });
  await expect(alert).toHaveCount(0);
  await expect(page.getByRole('list', { name: '已选文件' }).getByRole('listitem')).toHaveCount(1);
  await expect(page.getByRole('button', { name: '运行分析' })).toBeEnabled();
});


test('uploads CSV, TSV, TXT and XLSX through the file picker and downloads each bundle', async ({ page }) => {
  const dataDir = new URL('../../data/', import.meta.url);
  const canonicalNames = ['qpcr_ct.csv', 'unknown_a.txt', 'plate_run_07.xlsx'];
  const doseExport = await readFile(new URL('unknown_a.txt', dataDir), 'utf8');
  const doseRows = doseExport.split(/\r?\n/)
    .filter(line => line.trim() && !line.startsWith('#'))
    .slice(1)
    .map(line => line.trim().split(/\s+/).join('\t'));
  const tsv = ['Well\tDose [uM]\tSignal [AU]', ...doseRows, ''].join('\n');
  const files = await Promise.all(
    canonicalNames.map(async name => ({
      name,
      mimeType: name.endsWith('.xlsx') ? 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        : name.endsWith('.csv') ? 'text/csv' : 'text/plain',
      buffer: await readFile(fileURLToPath(new URL(name, dataDir))),
    })),
  );

  await page.goto('/');
  const [chooser] = await Promise.all([
    page.waitForEvent('filechooser'),
    page.getByRole('button', { name: 'Browse files' }).click(),
  ]);
  await chooser.setFiles([...files, { name: 'dose_export.tsv', mimeType: 'text/tab-separated-values', buffer: Buffer.from(tsv) }]);

  const names = [...canonicalNames, 'dose_export.tsv'];
  const queue = page.getByRole('list', { name: 'Selected files' });
  await expect(queue.getByRole('listitem')).toHaveCount(names.length);
  for (const name of names) await expect(queue.getByText(name, { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Run analysis' }).click();
  await expect(page.getByText('Live analysis', { exact: true })).toBeVisible({ timeout: 90_000 });
  await expect(page.getByRole('progressbar', { name: 'Pipeline stages complete' })).toHaveAttribute('aria-valuenow', '7');

  const dataset = page.getByRole('combobox', { name: 'Result dataset' });
  await expect(dataset.locator('option')).toHaveCount(names.length);
  for (const name of names) {
    await dataset.selectOption(name);
    await page.getByRole('tab', { name: 'Data' }).click();
    await expect(page.getByRole('table', { name: 'Data preview' }).getByRole('row')).toHaveCount(21);
    if (name === 'dose_export.tsv') {
      await page.getByText('Source and instrument metadata', { exact: true }).click();
      await expect(page.getByRole('tabpanel').getByText('tsv', { exact: true })).toBeVisible();
      await page.getByRole('tab', { name: 'Stats' }).click();
      await expect(page.getByRole('heading', { name: 'Four-parameter logistic fit' })).toBeVisible();
    }

    await page.getByRole('tab', { name: 'Paper' }).click();
    const image = page.getByRole('tabpanel').getByRole('img');
    await expect(image).toBeVisible();
    await expect.poll(() => image.evaluate(node => (node as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);

    await page.getByRole('tab', { name: 'Bundle' }).click();
    const [archive] = await Promise.all([
      page.waitForEvent('download'),
      page.getByRole('link', { name: 'Reproducibility bundle' }).click(),
    ]);
    expect(archive.suggestedFilename()).toMatch(/\.zip$/);
    expect(await archive.failure()).toBeNull();
  }
});
