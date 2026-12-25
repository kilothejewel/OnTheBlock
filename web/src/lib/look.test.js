// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from 'vitest';
import { applyLook, isNight, storeLook, storedLook } from './look';

beforeEach(() => localStorage.clear());

describe('isNight', () => {
  it.each([
    ['auto', 'night', true],
    ['auto', 'day', false],
    ['auto', 'full_day', false],
    ['auto', null, false],
    ['day', 'night', false], // a chosen look beats the Plan
    ['night', 'day', true],
  ])('look %s with a %s Plan is night: %s', (look, mode, expected) => {
    expect(isNight(look, mode)).toBe(expected);
  });
});

describe('the stored look', () => {
  it('is auto until one is chosen, and ignores anything unknown', () => {
    expect(storedLook()).toBe('auto');
    storeLook('night');
    expect(storedLook()).toBe('night');
    localStorage.setItem('otb_look', 'purple');
    expect(storedLook()).toBe('auto');
  });
});

it('applyLook sets and clears the dark theme on the page', () => {
  applyLook(true);
  expect(document.documentElement.dataset.theme).toBe('dark');
  applyLook(false);
  expect(document.documentElement.dataset.theme).toBeUndefined();
});
