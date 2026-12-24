import { afterEach, describe, expect, it, vi } from 'vitest';

import { longDate, moment, money, monthOf, todayInRhodeIsland } from './format';

describe('amounts', () => {
  it.each([
    ['668', '$668'],
    ['668.00', '$668'],
    ['812.4', '$812.40'],
    ['1250.505', '$1,250.51'],
    [0, '$0'],
  ])('%s', (amount, shown) => {
    expect(money(amount)).toBe(shown);
  });
});

describe('dates', () => {
  afterEach(() => vi.useRealTimers());

  it('goes by the day in Rhode Island, where an evening is already tomorrow in UTC', () => {
    vi.useFakeTimers({ now: new Date('2026-12-14T02:30:00Z') });
    expect(todayInRhodeIsland()).toBe('2026-12-13');
  });

  it('shows the same calendar day wherever the browser is, in the language of the page', () => {
    expect(longDate('2026-11-01', 'en')).toBe('November 1, 2026');
    expect(longDate('2026-11-01', 'es')).toBe('1 de noviembre de 2026');
    expect(monthOf('2026-11-01', 'en')).toBe('November 2026');
    expect(monthOf('2026-11-01', 'es')).toBe('noviembre de 2026');
  });

  it('shows a moment in Rhode Island time', () => {
    // Browsers join the day and the time with different words.
    expect(moment('2026-12-14T02:30:00Z', 'en')).toMatch(/^December 13, 2026\b.* 9:30\sPM$/);
    expect(moment('2026-07-01T02:30:00Z', 'es')).toMatch(/^30 de junio de 2026\b.* 22:30$/);
  });
});
