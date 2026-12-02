import {expect, it} from 'vitest';
import {collaborationOutcome} from './collaboration';

it('stops polling when the project itself is gone (404)', () => {
  expect(collaborationOutcome({status: 404})).toBe('stop');
});

it('keeps polling on conflicts and transient failures', () => {
  expect(collaborationOutcome({status: 409})).toBe('keep');
  expect(collaborationOutcome({status: 500})).toBe('keep');
  expect(collaborationOutcome({status: 401})).toBe('keep');
  expect(collaborationOutcome(new Error('network down'))).toBe('keep');
  expect(collaborationOutcome(undefined)).toBe('keep');
  expect(collaborationOutcome(null)).toBe('keep');
});
