import type { ExpectedItem } from '@/lib/api';

/** Where an expected transaction comes from, as shown to the user. */
export function expectedSource(item: ExpectedItem): 'bank' | 'lastMonth' | 'lastTime' {
  if (item.source === 'bank') {
    return 'bank';
  }
  return item.interval === 1 ? 'lastMonth' : 'lastTime';
}
