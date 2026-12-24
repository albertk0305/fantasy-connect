<script lang="ts">
  import { onMount } from 'svelte'
  import { t } from './lib/i18n'

  type Status = 'checking' | 'ok' | 'llmDown' | 'serverDown'
  let status = $state<Status>('checking')

  onMount(async () => {
    try {
      const res = await fetch('/api/health')
      const body = await res.json()
      status = body.llm === 'configured' ? 'ok' : 'llmDown'
    } catch {
      status = 'serverDown'
    }
  })
</script>

<main>
  <h1>{t('app.title')}</h1>
  <p class="status {status}">{t(`status.${status}`)}</p>
</main>

<style>
  main {
    max-width: 480px;
    margin: 4rem auto;
    padding: 0 1rem;
    text-align: center;
  }
  .status.ok { color: #2f7d4f; }
  .status.llmDown, .status.serverDown { color: #a14a3b; }
</style>
