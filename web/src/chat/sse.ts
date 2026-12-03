// A small Server-Sent Events reader for POST streams (EventSource only does GET).
//
// The chat API answers each message with `text/event-stream` (#100):
//   event: plan.stop
//   data: {"type": "plan.stop", ...}
//   <blank line>
// plus ": keep-alive" comments every 10 s. Chunks can split anywhere, so the
// parser keeps the unfinished tail until its blank line arrives.

export interface RawEvent {
  event: string;
  data: string;
}

export class SSEParser {
  private buffer = '';

  /** Feed a chunk of text; returns the events it completed. */
  push(chunk: string): RawEvent[] {
    this.buffer += chunk.replace(/\r\n?/g, '\n');
    const events: RawEvent[] = [];
    let end = this.buffer.indexOf('\n\n');
    while (end !== -1) {
      const block = this.buffer.slice(0, end);
      this.buffer = this.buffer.slice(end + 2);
      const parsed = parseBlock(block);
      if (parsed) events.push(parsed);
      end = this.buffer.indexOf('\n\n');
    }
    return events;
  }
}

function parseBlock(block: string): RawEvent | null {
  let event = 'message';
  const data: string[] = [];
  for (const line of block.split('\n')) {
    if (!line || line.startsWith(':')) continue; // a comment, e.g. the keep-alive
    const colon = line.indexOf(':');
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? '' : line.slice(colon + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    if (field === 'event') event = value;
    else if (field === 'data') data.push(value);
  }
  return data.length ? { event, data: data.join('\n') } : null;
}

/** Read a fetch Response body as SSE, calling onEvent with each event's parsed JSON data. */
export async function readEvents<T>(body: ReadableStream<Uint8Array>, onEvent: (data: T) => void): Promise<void> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  const parser = new SSEParser();
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    for (const raw of parser.push(decoder.decode(value, { stream: true }))) {
      try {
        onEvent(JSON.parse(raw.data) as T);
      } catch {
        // not JSON: not one of ours, skip it
      }
    }
  }
  for (const raw of parser.push(decoder.decode() + '\n\n')) {
    try {
      onEvent(JSON.parse(raw.data) as T);
    } catch {
      // ignore
    }
  }
}
