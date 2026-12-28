<script lang="ts">
  // 개발자 디버그 화면 (architecture.md 8절). localhost에서만 열린다.
  import { onMount } from 'svelte'
  import { api, dev, type Character, type DevState, type TurnLog } from './lib/api'

  let characters = $state<Character[]>([])
  let characterId = $state(localStorage.getItem('fc.character') ?? '')
  let info = $state<DevState | null>(null)
  let turns = $state<TurnLog[]>([])
  let userName = $state('')
  let error = $state('')
  let confirmReset = $state(false)

  async function load() {
    error = ''
    confirmReset = false
    try {
      localStorage.setItem('fc.character', characterId)
      ;[info, turns] = await Promise.all([dev.state(characterId), dev.turns(characterId, 30)])
      userName = info.user_name
    } catch (e) {
      error = `불러오기 실패: ${e}`
    }
  }

  onMount(async () => {
    characters = await api.characters()
    if (!characters.some((c) => c.id === characterId)) characterId = characters[0]?.id ?? ''
    await load()
  })

  async function update(patch: { stage?: string; user_name?: string }) {
    try {
      info = await dev.update(characterId, patch)
    } catch (e) {
      error = `바꾸기 실패: ${e}`
    }
  }

  async function reset() {
    if (!confirmReset) {
      confirmReset = true
      return
    }
    await dev.reset(characterId)
    await load()
  }

  const usd = (v: number | null) => (v == null ? '-' : `$${v.toFixed(5)}`)
  const time = (iso: string) => new Date(iso).toLocaleString()
  const flagsOn = (t: TurnLog) =>
    Object.entries(t.flags)
      .filter(([, v]) => v && v !== 'none')
      .map(([k, v]) => (v === true ? k : `${k}=${v}`))
</script>

<main>
  <header>
    <h1>디버그</h1>
    <select bind:value={characterId} onchange={load}>
      {#each characters as c (c.id)}<option value={c.id}>{c.name}</option>{/each}
    </select>
    <button onclick={load}>새로고침</button>
    <a href="#/">채팅으로</a>
  </header>

  {#if error}<p class="error">{error}</p>{/if}

  {#if info}
    <section class="panel">
      <label>
        관계 단계
        <select value={info.stage} onchange={(e) => update({ stage: e.currentTarget.value })}>
          {#each info.stages as s (s.id)}<option value={s.id}>{s.id} · {s.name}</option>{/each}
        </select>
      </label>
      <label>
        유저 이름
        <input bind:value={userName} />
        <button onclick={() => update({ user_name: userName })} disabled={userName === info.user_name}>저장</button>
      </label>
      <button class="danger" onclick={reset}>{confirmReset ? '정말 지울까요? 한 번 더 누르기' : '대화 초기화'}</button>
      <dl>
        <dt>모델</dt><dd>{info.model ?? '없음'}</dd>
        <dt>프롬프트 버전</dt><dd>{info.prompt_version}</dd>
        <dt>최근 대화</dt><dd>{info.history_turns}턴</dd>
        <dt>오늘 사용량</dt><dd>{info.today.turns}턴 · 호출 {info.today.calls}번 · {usd(info.today.cost)}</dd>
      </dl>
    </section>
  {/if}

  <section>
    {#if !turns.length}<p class="muted">아직 기록이 없어요.</p>{/if}
    {#each turns as turn (turn.id)}
      <article>
        <div class="meta">
          <span>{time(turn.created_at)}</span>
          <span>{turn.stage}</span>
          <span>입력 {turn.input_tokens} (캐시 {turn.cached_tokens}) · 출력 {turn.output_tokens}{turn.thoughts_tokens ? ` (추론 ${turn.thoughts_tokens})` : ''}</span>
          <span>{usd(turn.cost)}</span>
          <span>{turn.latency.toFixed(2)}초 · 호출 {turn.calls}번</span>
          <span>v{turn.prompt_version}</span>
        </div>
        <p class="user">유저: {turn.user_text}</p>
        {#each turn.reply.bubbles as b, i (i)}
          <p class="reply"><b>[{b.emotion}]</b> {b.text}</p>
        {/each}
        <div class="tags">
          <span class="tag cat-{turn.eval.category}">{turn.eval.category}</span>
          {#if turn.eval.repetitive}<span class="tag">repetitive</span>{/if}
          {#if turn.eval.apology}<span class="tag">apology</span>{/if}
          {#each flagsOn(turn) as f (f)}<span class="tag flag">{f}</span>{/each}
          {#each turn.regenerated as r (r)}<span class="tag regen">재생성: {r}</span>{/each}
        </div>
        {#if turn.first_problems.length}
          <p class="muted">첫 응답 문제: {turn.first_problems.join(', ')}</p>
        {/if}
        {#if turn.first_visible}
          <details><summary>위기 재생성 전 응답</summary><pre>{turn.first_visible}</pre></details>
        {/if}
        <details>
          <summary>프롬프트 전체 (system {turn.prompt.system.length}자, 메시지 {turn.prompt.messages.length}개)</summary>
          <pre>{turn.prompt.system}</pre>
          {#each turn.prompt.messages as m, i (i)}
            <pre class="msg {m.role}">[{m.role}] {m.text}</pre>
          {/each}
        </details>
      </article>
    {/each}
  </section>
</main>

<style>
  main {
    max-width: 900px;
    margin: 0 auto;
    padding: 0 1rem 3rem;
    font-size: 0.9rem;
  }
  header {
    display: flex;
    gap: 0.75rem;
    align-items: center;
    padding: 0.75rem 0;
  }
  h1 {
    font-size: 1.1rem;
    margin: 0;
    flex: 1;
  }
  .panel {
    display: flex;
    flex-wrap: wrap;
    gap: 1rem;
    align-items: center;
    padding: 0.75rem;
    background: white;
    border: 1px solid #e6e0d8;
    border-radius: 0.5rem;
    margin-bottom: 1rem;
  }
  dl {
    display: grid;
    grid-template-columns: auto 1fr;
    gap: 0.2rem 0.75rem;
    margin: 0;
    width: 100%;
  }
  dt {
    color: #888;
  }
  dd {
    margin: 0;
  }
  article {
    background: white;
    border: 1px solid #e6e0d8;
    border-radius: 0.5rem;
    padding: 0.6rem 0.8rem;
    margin-bottom: 0.6rem;
  }
  .meta {
    display: flex;
    flex-wrap: wrap;
    gap: 0.75rem;
    color: #888;
    font-size: 0.8rem;
  }
  .user {
    color: #555;
    margin: 0.4rem 0 0.2rem;
  }
  .reply {
    margin: 0.1rem 0;
  }
  .tags {
    display: flex;
    flex-wrap: wrap;
    gap: 0.3rem;
    margin-top: 0.4rem;
  }
  .tag {
    font-size: 0.75rem;
    padding: 0.05rem 0.45rem;
    border-radius: 0.6rem;
    background: #eee;
  }
  .tag.cat-warm,
  .tag.cat-deep,
  .tag.cat-special {
    background: #dff0e3;
  }
  .tag.cat-rude,
  .tag.cat-hurtful,
  .tag.flag {
    background: #f6dcd6;
  }
  .tag.regen {
    background: #fbefc9;
  }
  pre {
    white-space: pre-wrap;
    word-break: break-word;
    background: #f6f4f0;
    padding: 0.5rem;
    border-radius: 0.3rem;
    font-size: 0.8rem;
  }
  pre.msg.model {
    background: #eef0fb;
  }
  .muted {
    color: #888;
  }
  .error {
    color: #a14a3b;
  }
  .danger {
    color: #a14a3b;
  }
</style>
