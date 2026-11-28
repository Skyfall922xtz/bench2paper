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
