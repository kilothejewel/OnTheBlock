// The chat API (#100): create, read, and send one message as a stream of events.
import { API_BASE, ApiError, apiFetch } from '../lib/api';
import { readEvents } from './sse';
import type { ChatDetail, ChatEvent, MessageIn } from './types';

/**
 * Wake the API (#27): the free host sleeps when idle and takes ~30-60 s to start.
 * Called when the chat page opens, so it's warming up while the user types.
 * Fire and forget: a failure here changes nothing, the real request reports its own errors.
 */
export function wakeApi(): void {
  try {
    const health = new URL('/health', API_BASE).toString();
    void fetch(health, { method: 'GET', mode: 'no-cors', cache: 'no-store' }).catch(() => undefined);
  } catch {
    // A relative or odd API_BASE: skip the warm-up.
  }
}

export function createChat(token: string, city: string): Promise<ChatDetail> {
  return apiFetch('/chats', { token, method: 'POST', body: { city } });
}

export function getChat(token: string, id: string): Promise<ChatDetail> {
  return apiFetch(`/chats/${encodeURIComponent(id)}`, { token });
}

/** Undo (#102): an earlier Plan version becomes the latest again. */
export function revertPlan(token: string, chatId: string, versionId: string): Promise<unknown> {
  return apiFetch(`/chats/${encodeURIComponent(chatId)}/revert`, { token, method: 'POST', body: { version_id: versionId } });
}

/**
 * POST a message and call onEvent for each event as it arrives. Resolves when
 * the stream ends; throws ApiError when the request is refused (404, 429, …)
 * or the connection drops before it starts.
 */
export async function sendMessage(
  token: string,
  chatId: string,
  body: MessageIn,
  onEvent: (event: ChatEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/chats/${encodeURIComponent(chatId)}/messages`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      body: JSON.stringify(body),
      signal,
    });
  } catch (err) {
    if ((err as Error).name === 'AbortError') throw err;
    throw new ApiError("We couldn't reach the server. Check your connection and try again.", 0);
  }
  if (!res.ok || !res.body) {
    const data = await res.json().catch(() => null);
    const detail = typeof data?.message === 'string' ? data.message : typeof data?.detail === 'string' ? data.detail : '';
    throw new ApiError(detail, res.status, { code: data?.code, retryable: data?.retryable === true });
  }
  await readEvents<ChatEvent>(res.body, onEvent);
}
