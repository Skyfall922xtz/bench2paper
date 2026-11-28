import { expect, test } from '@playwright/test';

test('runs the presentation offline, with full and partial example selections', async ({ context, page }) => {
  await context.route('**/*', route =>
    new URL(route.request().url()).hostname === '127.0.0.1' ? route.continue() : route.abort(),
  );
  await page.goto('/');
  await expect(page.getByText('Demo mode', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Load example files' }).click();
  await expect(page.getByRole('list', { name: 'Selected files' }).getByRole('listitem')).toHaveCount(3);
  await page.getByRole('button', { name: 'Run analysis' }).click();
  await expect(page.getByText('Demo replay', { exact: true })).toBeVisible({ timeout: 2_000 });

  const dataset = page.getByRole('combobox', { name: 'Result dataset' });
  await expect(dataset.locator('option')).toHaveCount(3);
  await dataset.selectOption('plate_run_07.xlsx');
  await page.getByRole('tab', { name: 'Stats' }).click();
  await expect(page.getByRole('heading', { name: 'Significance changes at p = 0.05' })).toBeVisible();
  await dataset.selectOption('unknown_a.txt');
  await page.getByRole('tab', { name: 'Data' }).click();
  await expect(page.getByRole('heading', { name: 'Held-out adapter validation' })).toBeVisible();
  await expect(page.getByRole('tabpanel')).toContainText(/checks passed/i);

  await page.getByRole('tab', { name: 'Paper' }).click();
  const image = page.getByRole('tabpanel').getByRole('img');
  await expect(image).toBeVisible();
  await expect.poll(() => image.evaluate(node => (node as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);

  await page.getByRole('combobox', { name: 'Interface language' }).selectOption('zh-CN');
  await page.getByRole('tab', { name: '归档' }).click();
  const [archive] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('link', { name: '可复现性资料包' }).click(),
  ]);
  expect(archive.suggestedFilename()).toMatch(/\.zip$/);
  expect(await archive.failure()).toBeNull();

  // Removing a file is an ordinary demo interaction and must still replay offline.
  await page.getByRole('button', { name: '移除 plate_run_07.xlsx' }).click();
  await page.getByRole('combobox', { name: '期刊模板' }).selectOption('ieee');
  await page.getByRole('button', { name: '运行分析' }).click();
  await expect(page.getByText('演示回放', { exact: true })).toBeVisible({ timeout: 2_000 });
  await expect(page.getByRole('combobox', { name: '结果数据集' }).locator('option')).toHaveCount(2);
  await page.getByRole('tab', { name: '论文' }).click();
  await expect(page.getByRole('combobox', { name: '图表模板' })).toHaveValue('ieee');
  await expect(page.getByRole('alert')).toHaveCount(0);
});
