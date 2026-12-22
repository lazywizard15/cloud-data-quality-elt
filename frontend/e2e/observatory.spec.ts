import { test, expect } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import { writeFileSync } from 'node:fs';

const url = process.env.DQ_E2E_URL || 'http://127.0.0.1:8000';
const key = process.env.DQ_ADMIN_KEY;
const name = 'Smoke ' + randomUUID().slice(0, 8);
const csv = [
  'order_id,customer_id,product_id,quantity,discount_pct,status,channel,order_ts,updated_at',
  '1,1,1,2,0.1,completed,web,2026-01-01,2026-01-01T01:00:00Z',
  '1,1,1,3,0.1,completed,web,2026-01-01,2026-01-01T02:00:00Z',
  '2,1,1,-1,0.1,completed,web,2026-01-01,2026-01-01T01:00:00Z',
].join('\n');

test('operator validates dataset; viewer and foreign tenant are isolated', async ({ page, request }) => {
  if (!key) throw new Error('DQ_ADMIN_KEY is required');
  const workspace = async (label: string) => {
    const r = await request.post(url + '/api/v1/workspaces', {
      headers: { 'X-Admin-Key': key }, data: { name: label },
    });
    expect(r.status()).toBe(201);
    return r.json() as Promise<{id: string; operator_token: string; viewer_token: string}>;
  };
  const a = await workspace(name);
  const b = await workspace(name + ' other');
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(url);
  await page.getByLabel('Workspace access token').fill(a.operator_token);
  await page.getByRole('button', { name: 'Connect workspace' }).click();
  await expect(page.getByRole('heading', {name: 'Quality overview'})).toBeVisible();
  await page.getByRole('button', { name: 'Datasets', exact: true }).click();
  await page.getByLabel('Dataset file').setInputFiles({name:'smoke-orders.csv',mimeType:'text/csv',buffer:Buffer.from(csv)});
  await page.getByRole('button', {name:'Upload dataset'}).click();
  await expect(page.getByRole('cell', {name:'smoke-orders.csv',exact:true})).toBeVisible();
  await page.getByRole('button', {name:'Validation runs',exact:true}).click();
  // Poll until the API's new dataset is available for selection.
  await expect(page.getByRole('button',{name:'Start validation'})).toBeEnabled();
  await page.getByRole('button',{name:'Start validation'}).click();
  await expect(page.getByRole('heading',{name:'Failure reasons'})).toBeVisible({ timeout: 120_000 });
  await expect(page.getByText('succeeded',{exact:true}).first()).toBeVisible();
  await page.getByText('Inspect JSON',{exact:true}).first().click();
  await expect(page.locator('pre')).toContainText('"quantity": -1');

  const auth = (token:string) => ({ Authorization: 'Bearer ' + token });
  const runs = await request.get(url+'/api/v1/runs',{headers:auth(a.operator_token)});
  expect(runs.status()).toBe(200);
  const [run] = await runs.json();
  expect(run.stats).toMatchObject({total:3,valid:1,quarantined:1,duplicates:1,alert:true});
  expect((await request.get(url+'/api/v1/runs/'+run.id,{headers:auth(b.operator_token)})).status()).toBe(404);
  expect((await request.post(url+'/api/v1/runs',{headers:auth(a.viewer_token),data:{dataset_id:run.dataset_id}})).status()).toBe(403);
  await page.getByRole('button',{name:'Overview',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Recent quality history'})).toBeVisible();
  await expect(page.getByText('Attention',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Disconnect'}).click();
  await page.getByLabel('Workspace access token').fill(a.viewer_token);
  await page.getByRole('button',{name:'Connect workspace'}).click();
  await page.getByRole('button',{name:'Datasets',exact:true}).click();
  await expect(page.getByRole('cell',{name:'smoke-orders.csv',exact:true})).toBeVisible();
  await expect(page.getByRole('heading',{name:'Upload dataset'})).toHaveCount(0);
  expect(errors).toEqual([]);

  // The live credit-funded demo also runs one modest synthetic workload and
  // saves a sanitized receipt. CI tests the browser without requiring Azure.
  if (process.env.DQ_EVIDENCE_PATH) {
    const numberOfRows = 20_000;
    const csvRows = [csv.split('\n')[0]];
    for (let i=1; i<=numberOfRows; i++) {
      csvRows.push(`${i},1,1,${i%100===0?-1:2},0.1,completed,web,2026-01-01,2026-01-01T01:00:00Z`);
    }
    const body=Buffer.from(csvRows.join('\n'));
    const start=Date.now();
    const uploaded=await request.post(url+'/api/v1/datasets',{
      headers:auth(a.operator_token),multipart:{file:{name:'azure-benchmark.csv',mimeType:'text/csv',buffer:body}}
    });
    expect(uploaded.status()).toBe(201);
    const ds=await uploaded.json();
    const queued=await request.post(url+'/api/v1/runs',{headers:auth(a.operator_token),data:{dataset_id:ds.id}});
    expect(queued.status()).toBe(202);
    const job=await queued.json();
    let result: any;
    await expect.poll(async()=>{
      const r=await request.get(url+'/api/v1/runs/'+job.id,{headers:auth(a.operator_token)});
      expect(r.status()).toBe(200);
      result=await r.json();
      return result.status;
    },{timeout:120_000,intervals:[500,1000,2000]}).toBe('succeeded');
    expect(result.stats).toMatchObject({total:numberOfRows,valid:19800,quarantined:200,duplicates:0});
    const wall=(Date.now()-start)/1000;
    writeFileSync(process.env.DQ_EVIDENCE_PATH,JSON.stringify({
      verified_at:new Date().toISOString(),target:'Azure Container Apps / PostgreSQL / Blob Storage',
      commit:process.env.DQ_COMMIT || 'unknown',ui_smoke:'passed',tenant_isolation:'passed',
      viewer_read_only:'passed',input_bytes:body.length,synthetic_rows:numberOfRows,
      stats:result.stats,wall_seconds:wall,wall_rows_per_second:numberOfRows/wall,
      measurement:'Single end-to-end HTTPS demo run including upload, queue, validation, persistence and status polling; not production load.'
    },null,2)+'\n',{mode:0o600});
  }
});
