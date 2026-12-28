// server API (docs/api.md)

export type Bubble = { emotion: string; text: string }

export type ChatMessage =
  | { id: number; role: 'user'; text: string; created_at: string }
  | { id: number; role: 'character'; bubbles: Bubble[]; created_at: string }

export type Character = { id: string; name: string; emotions: string[] }

export class ApiError extends Error {
  constructor(
    public status: number,
    public detail: string,
  ) {
    super(detail)
  }
}

async function call<T>(method: string, url: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!res.ok) {
    let detail = ''
    try {
      const data = await res.json()
      detail = typeof data.detail === 'string' ? data.detail : ''
    } catch {
      /* 본문 없음 */
    }
    throw new ApiError(res.status, detail)
  }
  return res.json()
}

export const api = {
  health: () => call<{ server: string; llm: string }>('GET', '/api/health'),
  characters: () => call<Character[]>('GET', '/api/characters'),
  messages: (cid: string) => call<ChatMessage[]>('GET', `/api/chat/${cid}/messages`),
  send: (cid: string, text: string) =>
    call<{ user_message: ChatMessage; reply: ChatMessage }>('POST', `/api/chat/${cid}`, { text }),
}

// 개발자 기능 (localhost 전용)
export type DevState = {
  character_id: string
  stage: string
  stages: { id: string; name: string }[]
  user_name: string
  history_turns: number
  model: string | null
  prompt_version: string
  today: { turns: number; cost: number; calls: number }
}

export type TurnLog = {
  id: number
  created_at: string
  user_text: string
  reply: { bubbles: Bubble[] }
  model: string
  prompt_version: string
  stage: string | null
  eval: { category: string; repetitive: boolean; apology: boolean }
  flags: { confession: boolean; confession_reply: string | null; goodbye: boolean; crisis: boolean }
  calls: number
  input_tokens: number
  cached_tokens: number
  output_tokens: number
  thoughts_tokens: number
  cost: number | null
  latency: number
  regenerated: string[]
  first_problems: string[]
  first_visible: string | null
  prompt: { system: string; messages: { role: string; text: string }[] }
}

export const dev = {
  state: (cid: string) => call<DevState>('GET', `/api/dev/${cid}/state`),
  update: (cid: string, patch: { stage?: string; user_name?: string }) =>
    call<DevState>('PUT', `/api/dev/${cid}/state`, patch),
  reset: (cid: string) => call<{ ok: boolean }>('POST', `/api/dev/${cid}/reset`),
  turns: (cid: string, limit = 20) => call<TurnLog[]>('GET', `/api/dev/${cid}/turns?limit=${limit}`),
}

export const isLocal = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname)
