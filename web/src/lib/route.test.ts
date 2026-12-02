import {describe, it, expect} from 'vitest';
import {parseHash, hrefFor, sameRoute, isManagement, provincesRoute, cityRoute, citySettingsRoute, settingsHistoryState} from './route';

describe('project routes are deep-linkable', () => {
  it('opens a project on the plan by default', () => {
    expect(parseHash('#/p/12')).toEqual({project: 12, view: 'plan'});
    expect(parseHash('#/p/12/plan')).toEqual({project: 12, view: 'plan'});
    expect(parseHash('#/p/12/drivers')).toEqual({project: 12, view: 'drivers'});
  });
  it('falls back to the province picker for unknown or malformed hashes', () => {
    for (const hash of ['', '#', '#/projects', '#/p/0/plan', '#/p/abc/plan', '#/c/Toronto']) {
      expect(parseHash(hash)).toEqual(provincesRoute);
    }
    expect(parseHash('#/p/12/unknown')).toEqual({project: 12, view: 'plan'});
  });
  it('round-trips every view', () => {
    for (const view of ['plan', 'drivers', 'stops', 'upload', 'export', 'settings'] as const) {
      expect(parseHash(hrefFor({project: 7, view}))).toEqual({project: 7, view});
    }
    expect(hrefFor(provincesRoute)).toBe('#/');
    expect(parseHash('#/')).toEqual(provincesRoute);
  });
  it('opens a city by its code', () => {
    expect(cityRoute('toronto')).toEqual({project: null, view: 'city', city: 'toronto'});
    expect(hrefFor(cityRoute('toronto'))).toBe('#/c/toronto');
    expect(parseHash('#/c/toronto')).toEqual({project: null, view: 'city', city: 'toronto'});
    expect(sameRoute(cityRoute('toronto'), cityRoute('ottawa'))).toBe(false);
    expect(sameRoute(cityRoute('toronto'), cityRoute('toronto'))).toBe(true);
  });
  it('separates projects and identifies management views', () => {
    expect(sameRoute({project: 1, view: 'plan'}, {project: 2, view: 'plan'})).toBe(false);
    expect(sameRoute({project: 1, view: 'plan'}, {project: 1, view: 'plan'})).toBe(true);
    expect(['drivers', 'stops', 'upload'].every(v => isManagement(v as never))).toBe(true);
    expect(['plan', 'export', 'settings'].some(v => isManagement(v as never))).toBe(false);
  });
  it('round-trips city settings without reopening a project', () => {
    const settings = citySettingsRoute('ottawa');
    expect(hrefFor(settings)).toBe('#/c/ottawa/settings');
    expect(parseHash(hrefFor(settings))).toEqual(settings);
    expect(sameRoute(settings, cityRoute('ottawa'))).toBe(false);
    expect(sameRoute(settings, citySettingsRoute('montreal'))).toBe(false);
  });
  it('retains the exact originating project view in browser history', () => {
    const upload = {project:2,view:'upload',uploadKind:'drivers'} as const;
    const settings = citySettingsRoute('ottawa',upload);
    const hash = hrefFor(settings);
    expect(hash).toBe('#/c/ottawa/settings');
    expect(parseHash(hash,settingsHistoryState(settings)?.settingsReturn)).toEqual(settings);
    expect(parseHash(hash,'#/p/2/settings')).toEqual(citySettingsRoute('ottawa'));
    expect(sameRoute(settings,citySettingsRoute('ottawa',{project:2,view:'plan'}))).toBe(false);
  });
  it('keeps a dedicated upload type across reload and browser navigation', () => {
    const stops = {project: 7, view: 'upload', uploadKind: 'visits'} as const;
    const drivers = {project: 7, view: 'upload', uploadKind: 'drivers'} as const;
    expect(hrefFor(stops)).toBe('#/p/7/upload/stops');
    expect(hrefFor(drivers)).toBe('#/p/7/upload/drivers');
    expect(parseHash(hrefFor(stops))).toEqual(stops);
    expect(parseHash(hrefFor(drivers))).toEqual(drivers);
    expect(sameRoute(stops, drivers)).toBe(false);
    expect(sameRoute(stops, {project: 7, view: 'upload'})).toBe(false);
  });

  it('opens the exported project review as a separate deep link', () => {
    const review = {project: 7, view: 'export', reviewId: 'a'.repeat(64)} as const;
    expect(parseHash(hrefFor(review))).toEqual(review);
    expect(sameRoute(review, {project: 7, view: 'export'})).toBe(false);
  });
});
