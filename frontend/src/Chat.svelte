<script lang="ts">
  import { onMount, tick } from 'svelte'
  import { api, ApiError, isLocal, type Bubble, type Character } from './lib/api'
  import { t } from './lib/i18n'

  // 화면에 그리는 줄 하나: 유저 말, 캐릭터 말풍선 하나, 오류 안내
  type Line =
    | { kind: 'user'; text: string }
    | { kind: 'bubble'; bubble: Bubble }
    | { kind: 'notice'; text: string }

  type Status = 'checking' | 'ok' | 'llmDown' | 'serverDown'

  let status = $state<Status>('checking')
  let characters = $state<Character[]>([])
  let characterId = $state(localStorage.getItem('fc.character') ?? '')
  let lines = $state<Line[]>([])
  let input = $state('')
  let busy = $state(false) // 응답을 기다리거나 말풍선을 띄우는 중
  let typing = $state(false)
  let listEl: HTMLElement | undefined = $state()
  let token = 0 // 캐릭터를 바꾸면 진행 중인 표시를 버린다

  const current = $derived(characters.find((c) => c.id === characterId))

  // 말풍선 하나를 띄우기 전 "입력 중…" 시간: 길이에 따라 0.5~2초
  const typingDelay = (text: string) => Math.min(2000, Math.max(500, 400 + text.length * 40))
  const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

  async function scrollDown() {
    await tick()
    listEl?.scrollTo({ top: listEl.scrollHeight })
  }

  function toLines(messages: Awaited<ReturnType<typeof api.messages>>): Line[] {
    const out: Line[] = []
    for (const m of messages) {
      if (m.role === 'user') out.push({ kind: 'user', text: m.text })
      else for (const b of m.bubbles) out.push({ kind: 'bubble', bubble: b })
    }
    return out
  }

  async function loadHistory() {
    const my = ++token
    lines = []
    busy = false
    typing = false
    if (!characterId) return
    localStorage.setItem('fc.character', characterId)
    const messages = await api.messages(characterId)
    if (my !== token) return
    lines = toLines(messages)
    scrollDown()
  }

  onMount(async () => {
    try {
      const health = await api.health()
      status = health.llm === 'configured' ? 'ok' : 'llmDown'
      characters = await api.characters()
      if (!characters.some((c) => c.id === characterId)) characterId = characters[0]?.id ?? ''
      await loadHistory()
    } catch {
      status = 'serverDown'
    }
  })

  async function send(e: Event) {
    e.preventDefault()
    const text = input.trim()
    if (!text || busy || !characterId) return
    const my = token
    busy = true
    input = ''
    lines.push({ kind: 'user', text })
    typing = true
    scrollDown()
    try {
      const res = await api.send(characterId, text)
      if (my !== token) return
      const bubbles = res.reply.role === 'character' ? res.reply.bubbles : []
      for (const b of bubbles) {
        typing = true
        scrollDown()
        await sleep(typingDelay(b.text))
        if (my !== token) return
        typing = false
        lines.push({ kind: 'bubble', bubble: b })
        scrollDown()
        await sleep(150)
      }
    } catch (err) {
      if (my !== token) return
      // 실패한 턴은 저장되지 않는다. 보낸 말을 입력칸에 돌려놓는다.
      lines.pop()
      input = text
      const key = err instanceof ApiError && err.detail ? err.detail : 'unknown'
      const msg = t(`error.${key}`)
      lines.push({ kind: 'notice', text: msg.startsWith('error.') ? t('error.unknown') : msg })
      scrollDown()
    } finally {
      if (my === token) {
        typing = false
        busy = false
      }
    }
  }
</script>

<main>
  <header>
    <h1>{t('app.title')}</h1>
    <select bind:value={characterId} onchange={loadHistory} disabled={!characters.length}>
      {#each characters as c (c.id)}
        <option value={c.id}>{c.name}</option>
      {/each}
    </select>
    {#if isLocal}<a href="#/debug">{t('chat.debug')}</a>{/if}
  </header>

  {#if status !== 'ok'}
    <p class="status {status}">{t(`status.${status}`)}</p>
  {/if}

  <section class="log" bind:this={listEl}>
    {#if !lines.length && !typing && status === 'ok'}
      <p class="empty">{t('chat.empty')}</p>
    {/if}
    {#each lines as line, i (i)}
      {#if line.kind === 'user'}
        <div class="row me"><p class="bubble me">{line.text}</p></div>
      {:else if line.kind === 'bubble'}
        <div class="row them">
          <p class="bubble them">{line.bubble.text}</p>
          <span class="emotion">{line.bubble.emotion}</span>
        </div>
      {:else}
        <p class="notice">{line.text}</p>
      {/if}
    {/each}
    {#if typing}
      <div class="row them"><p class="bubble them typing">{current?.name} {t('chat.typing')}</p></div>
    {/if}
  </section>

  <form onsubmit={send}>
    <input
      bind:value={input}
      placeholder={t('chat.placeholder')}
      maxlength="1000"
      disabled={busy || status !== 'ok'}
    />
    <button disabled={busy || !input.trim() || status !== 'ok'}>{t('chat.send')}</button>
  </form>
</main>

<style>
  main {
    max-width: 560px;
    height: 100dvh;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    padding: 0 0.75rem;
    box-sizing: border-box;
  }
  header {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    padding: 0.75rem 0;
    border-bottom: 1px solid #e6e0d8;
  }
  h1 {
    font-size: 1.1rem;
    margin: 0;
    flex: 1;
  }
  header a {
    font-size: 0.85rem;
    color: #777;
  }
  .status {
    text-align: center;
    color: #a14a3b;
  }
  .log {
    flex: 1;
    overflow-y: auto;
    padding: 1rem 0;
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
  }
  .empty,
  .notice {
    text-align: center;
    color: #888;
    font-size: 0.9rem;
  }
  .notice {
    color: #a14a3b;
  }
  .row {
    display: flex;
    align-items: flex-end;
    gap: 0.4rem;
  }
  .row.me {
    justify-content: flex-end;
  }
  .bubble {
    margin: 0;
    padding: 0.55rem 0.8rem;
    border-radius: 1rem;
    max-width: 75%;
    white-space: pre-wrap;
    word-break: break-word;
    line-height: 1.45;
  }
  .bubble.me {
    background: #6b5bd2;
    color: white;
    border-bottom-right-radius: 0.3rem;
  }
  .bubble.them {
    background: white;
    border: 1px solid #e6e0d8;
    border-bottom-left-radius: 0.3rem;
  }
  .typing {
    color: #999;
    font-style: italic;
  }
  .emotion {
    font-size: 0.7rem;
    color: #aaa;
  }
  form {
    display: flex;
    gap: 0.5rem;
    padding: 0.75rem 0 1rem;
    border-top: 1px solid #e6e0d8;
  }
  input {
    flex: 1;
    padding: 0.6rem 0.8rem;
    border: 1px solid #d8d0c5;
    border-radius: 0.6rem;
    font: inherit;
  }
  button {
    padding: 0 1rem;
    border: none;
    border-radius: 0.6rem;
    background: #6b5bd2;
    color: white;
    font: inherit;
  }
  button:disabled {
    background: #c9c2ea;
  }
</style>
