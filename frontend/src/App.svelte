<script lang="ts">
  import Chat from './Chat.svelte'
  import Debug from './Debug.svelte'
  import { isLocal } from './lib/api'

  // 간단한 해시 경로: #/debug 는 개발자 화면 (localhost에서만)
  let hash = $state(location.hash)
  $effect(() => {
    const onHash = () => (hash = location.hash)
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  })
</script>

{#if hash === '#/debug' && isLocal}
  <Debug />
{:else}
  <Chat />
{/if}
