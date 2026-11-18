import {expect, it} from 'vitest';
import {labelWidth, placeLabels, type Leg} from './labels';

const leg = (id: number, left: number, length: number, text = '1.20 km'): Leg => ({id, left, length, text});

it('keeps every label centred on its own leg', () => {
  const legs = [leg(1, 100, 40), leg(2, 400, 60)];
  const labels = placeLabels(legs, 800);
  expect(labels.get(1)).toBe(120);
  expect(labels.get(2)).toBe(430);
});

it('drops colliding labels, widest leg first, so dense tracks stay readable', () => {
  const legs = [leg(1, 100, 2), leg(2, 104, 2), leg(3, 108, 30), leg(4, 300, 4)];
  const labels = placeLabels(legs, 800);
  expect(labels.has(3)).toBe(true);
  expect(labels.has(4)).toBe(true);
  expect(labels.has(1)).toBe(false);
  expect(labels.has(2)).toBe(false);
  const centres = [...labels.values()].sort((a, b) => a - b);
  for (let i = 1; i < centres.length; i++) expect(centres[i] - centres[i - 1]).toBeGreaterThanOrEqual(labelWidth('1.20 km') + 2);
});

it('never places a label outside the track', () => {
  const labels = placeLabels([leg(1, 0, 2), leg(2, 790, 10)], 800);
  expect(labels.size).toBe(0);
});

it('labels the widest leg even when every leg is narrower than the label', () => {
  const legs = Array.from({length: 39}, (_, i) => leg(i + 1, i * 3, 1.5));
  legs.push(leg(40, 117, 6));
  const labels = placeLabels(legs, 800);
  expect(labels.size).toBeGreaterThan(0);
  expect(labels.get(40)).toBe(120);
});