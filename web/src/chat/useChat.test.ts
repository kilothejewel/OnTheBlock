import { describe, expect, it } from 'vitest';
import { chipMessage, lineFromMessage } from './useChat';

describe('lines from stored messages', () => {
  it('keep an answer\'s sources and a fallback\'s level and buttons after a refresh', () => {
    const answer = lineFromMessage({ id: 4, role: 'assistant', content: 'It closes at 7:00 PM.', kind: 'answer',
      meta: { place: 'Kirstenbosch', sources: [{ label: 'Your plan', url: null }] } });
    expect(answer).toMatchObject({ id: 'm4', kind: 'answer', place: 'Kirstenbosch', sources: [{ label: 'Your plan', url: null }] });

    const fallback = lineFromMessage({ id: 5, role: 'assistant', content: "I won't guess.", kind: 'fallback',
      meta: { level: 3, actions: [{ kind: 'ask_else', label: 'Ask something else' }] } });
    expect(fallback).toMatchObject({ kind: 'fallback', level: 3, actions: [{ kind: 'ask_else', label: 'Ask something else' }] });

    expect(lineFromMessage({ id: 6, role: 'user', content: 'hi', kind: 'text', meta: null }).kind).toBeUndefined();
  });

  it('turn chips into the structured messages the API takes', () => {
    expect(chipMessage({ label: 'Looks good', payload: { action: 'looks_good' } })).toEqual({ action: { action: 'looks_good' } });
    expect(chipMessage({ label: 'R1,000', payload: { field: 'budget_amount', value: 1000 } })).toEqual({ chip: { field: 'budget_amount', value: 1000 } });
  });
});
