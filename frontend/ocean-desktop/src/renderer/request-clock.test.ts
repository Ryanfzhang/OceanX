import {afterEach, describe, expect, it, vi} from 'vitest';
import {RequestClock} from './request-clock.js';

describe('request clock across tasks', () => {
  afterEach(() => {vi.useRealTimers();});

  it.each([38_500, -55_000])('keeps independent starts when server skew is %i ms', skew => {
    vi.useFakeTimers();
    const clock = new RequestClock();
    const first = Date.now() + skew;
    clock.opening('new');
    vi.advanceTimersByTime(80);
    clock.accepted('new', new Date(first + 40).toISOString());
    vi.advanceTimersByTime(12_000);
    const second = clock.now();
    expect(second - first).toBe(12_080);
    vi.advanceTimersByTime(3_000);
    expect(clock.now() - second).toBe(3_000);
    expect(clock.now() - first).toBe(15_080);
  });

  it('ignores stale acknowledgements and recalibrates on reconnect', () => {
    vi.useFakeTimers();
    const clock = new RequestClock();
    clock.opening('old');
    clock.opening('reconnect');
    clock.accepted('old', new Date(0).toISOString());
    expect(clock.now()).toBe(Date.now());
    clock.accepted('reconnect', new Date(Date.now() + 40_000).toISOString());
    clock.accepted('reconnect', new Date(0).toISOString());
    expect(clock.now()).toBe(Date.now() + 40_000);
  });
});
