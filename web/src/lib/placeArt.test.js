import { describe, expect, it } from 'vitest';
import { artKind } from './placeArt';

describe('artKind', () => {
  it.each([
    [['outdoor', 'Muizenberg Beach'], 'beach'],
    [['outdoor', 'Kirstenbosch National Botanical Garden'], 'garden'],
    [['nightlife', 'Groot Constantia Wine Estate'], 'wine'],
    [['food', 'Neighbourgoods Market'], 'market'],
    [['cafe', 'Truth'], 'coffee'], // nothing in the name: the category decides
    [['breakfast'], 'coffee'], // a Slot kind from History
    [['nightlife'], 'club'],
    [['place', 'Somewhere'], 'city'],
    [[undefined, null], 'city'],
  ])('%j is drawn as %s', (args, kind) => {
    expect(artKind(...args)).toBe(kind);
  });
});
