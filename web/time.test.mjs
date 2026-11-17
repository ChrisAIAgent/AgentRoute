import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
import { test } from 'node:test';
import ts from 'typescript';

const source = readFileSync(new URL('./src/lib/time.ts', import.meta.url), 'utf8');
const { outputText } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } });
const { hhmm, duration } = await import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`);

test('clock formatting preserves midnight and overnight minutes', () => {
  assert.equal(hhmm(0), '00:00');
  assert.equal(hhmm(660), '11:00');
  assert.equal(hhmm(711), '11:51');
  assert.equal(hhmm(1439), '23:59');
  assert.equal(hhmm(1440), '24:00');
  assert.equal(hhmm(1470), '24:30');
  assert.equal(hhmm(null), '');
  assert.equal(hhmm(undefined), '');
});

test('duration explanations use Chinese units', () => {
  assert.equal(duration(0), '0 分钟');
  assert.equal(duration(20), '20 分钟');
  assert.equal(duration(80), '1 小时 20 分钟');
  assert.equal(duration(120), '2 小时');
});
