import { readFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { expect, test } from '@playwright/test';

const standaloneHtml = process.env.BENCH2PAPER_STANDALONE_HTML;

test.use({ offline: true, serviceWorkers: 'block', acceptDownloads: true });

test('replays the bilingual single-file demo and downloads its artifacts without a server', async ({ context, page }) => {
  test.skip(!standaloneHtml, 'Set BENCH2PAPER_STANDALONE_HTML to the packaged HTML file.');
  const entry = pathToFileURL(resolve(standaloneHtml!));
  const externalResources: string[] = [];
  const pageErrors: string[] = [];
  page.on('pageerror', error => pageErrors.push(error.message));
  context.on('request', request => {
    const url = new URL(request.url());
    if (url.protocol === 'http:' || url.protocol === 'https:' ||
      (url.protocol === 'file:' && url.pathname !== entry.pathname)) {
      externalResources.push(url.href);
    }
  });
  await context.route(/^https?:\/\//i, route => route.abort());

  await page.goto(entry.href);
  await expect(page).toHaveURL(entry.href);
  await expect(page.getByRole('heading', { name: 'Analysis workspace' })).toBeVisible();
  await expect(page.getByText('Demo mode', { exact: true })).toBeVisible();

  await page.getByRole('button', { name: 'Load example files' }).click();
  const queue = page.getByRole('list', { name: 'Selected files' });
  await expect(queue.getByRole('listitem')).toHaveCount(3);
  await page.getByRole('button', { name: 'Run analysis' }).click();
  await expect(page.getByText('Demo replay', { exact: true })).toBeVisible({ timeout: 2_000 });
  await expect(page.getByRole('progressbar', { name: 'Pipeline stages complete' })).toHaveAttribute('aria-valuenow', '7');

  const dataset = page.getByRole('combobox', { name: 'Result dataset' });
  await expect(dataset.locator('option')).toHaveCount(3);
  await dataset.selectOption('unknown_a.txt');
  const receipt = page.getByRole('region', { name: 'Held-out adapter validation' });
  await expect(receipt).toContainText(/\d+ of \d+ checks passed/);
  await page.getByRole('tab', { name: 'Paper' }).click();
  const image = page.getByRole('tabpanel').getByRole('img');
  await expect(image).toBeVisible();
  await expect.poll(() => image.evaluate(
    (node: HTMLImageElement) => Math.min(node.naturalWidth, node.naturalHeight),
  )).toBeGreaterThan(0);

  await page.getByRole('combobox', { name: 'Interface language' }).selectOption('zh-CN');
  await expect(page.locator('html')).toHaveAttribute('lang', 'zh-CN');
  await expect(page.getByRole('heading', { name: '分析工作区' })).toBeVisible();
  await expect(page.getByRole('combobox', { name: '结果数据集' })).toHaveValue('unknown_a.txt');
  await page.getByRole('tab', { name: '归档' }).click();
  const [archive] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('link', { name: '可复现性资料包' }).click(),
  ]);
  expect(archive.suggestedFilename()).toBe('reproducibility.zip');
  expect(await archive.failure()).toBeNull();
  const zip = await readFile(await archive.path());
  expect(zip.byteLength).toBeGreaterThan(4);
  expect(zip.subarray(0, 4)).toEqual(Buffer.from([0x50, 0x4b, 0x03, 0x04]));

  await page.getByRole('button', { name: '移除 plate_run_07.xlsx' }).click();
  await page.getByRole('combobox', { name: '期刊模板' }).selectOption('ieee');
  await page.getByRole('button', { name: '运行分析' }).click();
  await expect(page.getByText('演示回放', { exact: true })).toBeVisible({ timeout: 2_000 });
  await expect(page.getByRole('combobox', { name: '结果数据集' }).locator('option')).toHaveText(['qpcr_ct.csv', 'unknown_a.txt']);
  await page.getByRole('tab', { name: '论文' }).click();
  await expect(page.getByRole('combobox', { name: '图表模板' })).toHaveValue('ieee');

  // Changing the contents of a known filename must miss the offline cache.
  const modified = await readFile(new URL('../../data/unknown_a.txt', import.meta.url));
  modified[0] = 0x21;
  await page.getByLabel('上传仪器数据文件').setInputFiles({
    name: 'unknown_a.txt',
    mimeType: 'text/plain',
    buffer: modified,
  });
  await page.getByRole('button', { name: '运行分析' }).click();
  await expect(page.getByRole('alert')).toContainText('此独立演示可回放内置文件。请选择“加载示例文件”继续。');
  await expect(page.getByRole('button', { name: '运行分析' })).toBeEnabled();

  expect(externalResources).toEqual([]);
  expect(pageErrors).toEqual([]);
});
