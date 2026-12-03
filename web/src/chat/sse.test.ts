import { describe, expect, it } from 'vitest';
import { SSEParser, readEvents } from './sse';

const encoder = new TextEncoder();

function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
  return new ReadableStream({
    start(controller) {
      chunks.forEach((c) => controller.enqueue(encoder.encode(c)));
      controller.close();
    },
  });
}

describe('SSEParser', () => {
  it('reads named events with JSON data', () => {
    const parser = new SSEParser();
    const events = parser.push('event: status\ndata: {"type":"status","text":"Understanding…"}\n\n');
    expect(events).toEqual([{ event: 'status', data: '{"type":"status","text":"Understanding…"}' }]);
  });

  it('keeps a split event until its blank line arrives', () => {
    const parser = new SSEParser();
    expect(parser.push('event: plan.stop\nda')).toEqual([]);
    expect(parser.push('ta: {"a":1}\n')).toEqual([]);
    expect(parser.push('\nevent: plan.done\ndata: {"b":2}\n\n')).toEqual([
      { event: 'plan.stop', data: '{"a":1}' },
      { event: 'plan.done', data: '{"b":2}' },
    ]);
  });

  it('skips keep-alive comments and handles CRLF line endings', () => {
    const parser = new SSEParser();
    expect(parser.push(': keep-alive\n\n')).toEqual([]);
    expect(parser.push('event: brief\r\ndata: {"x":1}\r\n\r\n')).toEqual([{ event: 'brief', data: '{"x":1}' }]);
  });

  it('joins multi-line data and defaults the event name', () => {
    const parser = new SSEParser();
    expect(parser.push('data: line one\ndata: line two\n\n')).toEqual([{ event: 'message', data: 'line one\nline two' }]);
  });
});

describe('readEvents', () => {
  it('parses each event across chunk boundaries, including a last event with no trailing blank line', async () => {
    const seen: unknown[] = [];
    await readEvents(streamOf([
      'event: status\ndata: {"type":"sta',
      'tus","text":"Finding…"}\n\n: keep-alive\n\nevent: plan.done\n',
      'data: {"type":"plan.done"}',
    ]), (e) => seen.push(e));
    expect(seen).toEqual([{ type: 'status', text: 'Finding…' }, { type: 'plan.done' }]);
  });

  it('skips data that is not JSON', async () => {
    const seen: unknown[] = [];
    await readEvents(streamOf(['data: not json\n\ndata: {"ok":true}\n\n']), (e) => seen.push(e));
    expect(seen).toEqual([{ ok: true }]);
  });
});
