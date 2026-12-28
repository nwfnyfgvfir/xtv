<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppIcon from './AppIcon.vue'

const route = useRoute()
const router = useRouter()
const form = ref<HTMLFormElement>()
const input = ref<HTMLInputElement>()
const query = ref('')
const searchingActors = computed(() => route.name === 'actors')
const scope = computed(() => searchingActors.value ? 'actors' : 'library')
const recent = ref<string[]>([])
const open = ref(false)
const limit = 8
let searchTimer: number | undefined
let actorDraft = ''

function readHistory() {
  try {
    const data: unknown = JSON.parse(localStorage.getItem('tv.recent.' + scope.value) || '[]')
    if (Array.isArray(data)) return data.filter((item): item is string => typeof item === 'string' && !!item.trim()).slice(0, limit)
  } catch { /* The browser can disable local storage. */ }
  return []
}

function writeHistory(entries: string[]) {
  recent.value = entries
  try {
    const key = 'tv.recent.' + scope.value
    if (entries.length) localStorage.setItem(key, JSON.stringify(entries))
    else localStorage.removeItem(key)
  } catch { /* Keep this session usable without storage. */ }
}

function remember(term: string) {
  if (!term) return
  const rest = recent.value.filter(item => item.toLowerCase() !== term.toLowerCase())
  writeHistory([term, ...rest].slice(0, limit))
}

function showHistory() {
  open.value = true
}

function closeWhenLeaving(event: FocusEvent) {
  if (form.value?.contains(event.relatedTarget as Node | null)) return
  open.value = false
  // Live actor search changes the route as the user types. Record only the completed phrase.
  if (searchingActors.value && actorDraft && actorDraft === route.query.q) remember(actorDraft)
  actorDraft = ''
}

function dismiss() {
  input.value?.focus()
  open.value = false
}

async function moveFocus(event: KeyboardEvent, step: number) {
  open.value = true
  await nextTick()
  const buttons = Array.from(form.value?.querySelectorAll<HTMLButtonElement>('.recent-query') || [])
  const i = buttons.findIndex(button => button === event.target)
  const target = i === -1 && step === -1 ? buttons.at(-1) : buttons[i + step]
  const next = target || input.value
  next?.focus()
}

watch(scope, () => { recent.value = readHistory() }, { immediate: true })
watch([() => route.name, () => route.query.q], ([name, q], old) => {
  if (name !== old[0]) {
    open.value = false
    actorDraft = ''
    window.clearTimeout(searchTimer)
  }
  query.value = typeof q === 'string' ? q : ''
}, { immediate: true })

watch(query, (value) => {
  window.clearTimeout(searchTimer)
  if (value === (route.query.q || '')) return
  open.value = !value
  if (searchingActors.value) actorDraft = value.trim()
  if (searchingActors.value || (!value && route.name === 'library' && route.query.q)) {
    searchTimer = window.setTimeout(() => submit(true), value ? 260 : 0)
  }
})
onBeforeUnmount(() => window.clearTimeout(searchTimer))

async function submit(live = false, value = query.value) {
  window.clearTimeout(searchTimer)
  const q = value.trim()
  if (!q && !route.query.q) {
    input.value?.focus()
    showHistory()
    return
  }
  const name = scope.value
  const library = name === 'library' && route.query.q ? route.query.library : undefined
  const next = { name, query: { q: q || undefined, library } }
  if (!live) {
    actorDraft = ''
    open.value = false
    if (form.value?.contains(document.activeElement)) (document.activeElement as HTMLElement).blur()
  }
  if (live || route.query.q) await router.replace(next)
  else await router.push(next)
  if (route.name !== name || (route.query.q || '') !== q) return
  if (!live) {
    query.value = q
    remember(q)
  }
}
</script>

<template>
  <form
    ref="form"
    class="global-search"
    role="search"
    @submit.prevent="submit()"
    @focusout="closeWhenLeaving"
    @keydown.esc.prevent="dismiss"
    @keydown.down.prevent="moveFocus($event, 1)"
    @keydown.up.prevent="moveFocus($event, -1)"
  >
    <button type="submit" aria-label="开始搜索" class="search-submit">
      <AppIcon name="search" :size="20" />
    </button>
    <input
      ref="input"
      v-model="query"
      type="search"
      autocomplete="off"
      :aria-label="searchingActors ? '搜索演员姓名' : '全局搜索'"
      :placeholder="searchingActors ? '搜索演员' : '搜索影片'"
      :title="searchingActors ? '搜索演员姓名' : '搜索番号、标题或文件名'"
      enterkeyhint="search"
      @focus="showHistory"
      @click="showHistory"
    />
    <section v-if="open" class="recent" aria-label="最近搜索" @mousedown.prevent>
      <header>
        <h2>最近搜索</h2>
        <button v-if="recent.length" type="button" class="clear" @click="writeHistory([])">清空</button>
      </header>
      <ul v-if="recent.length">
        <li v-for="term in recent" :key="term">
          <button type="button" class="recent-query" @click="submit(false, term)">
            <AppIcon name="clock" :size="16" /><span>{{ term }}</span>
          </button>
          <button
            type="button"
            class="remove"
            :aria-label="'移除搜索记录 ' + term"
            @click="writeHistory(recent.filter(entry => entry !== term))"
          >
            <AppIcon name="close" :size="15" />
          </button>
        </li>
      </ul>
      <p v-else>暂无{{ searchingActors ? '演员' : '影片' }}搜索记录</p>
    </section>
  </form>
</template>

<style scoped>
.global-search {
  position: relative;
  display: flex;
  align-items: center;
  min-width: 0;
  width: clamp(174px, 16vw, 250px);
  height: 40px;
  border-radius: var(--radius-full);
  color: var(--nav-muted);
  background: var(--nav-glass);
  transition: background-color var(--dur-2);
}
.global-search:focus-within {
  outline: 2px solid var(--nav-fg);
}
.global-search input {
  width: 100%;
  min-width: 0;
  border: 0;
  background: none;
  outline: none;
  color: var(--nav-fg);
  font-size: 14px;
  padding: 0 15px 0 0;
  height: 44px;
}
.global-search input::placeholder {
  color: var(--nav-muted);
}

button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 44px;
  min-height: 44px;
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  cursor: pointer;
  border-radius: 12px;
}
.search-submit { flex: none; border-radius: 50% }
.recent {
  position: absolute;
  top: calc(100% + 10px);
  right: 0;
  width: max(100%, 310px);
  padding: 6px 10px 10px;
  border: 1px solid var(--border-subtle);
  border-radius: 20px;
  background: var(--bg-elevated);
  color: var(--text);
  box-shadow: 0 16px 48px #0003;
  animation: open-history .18s var(--ease-out);
  max-height: min(55dvh, 420px);
  overflow: auto;
  overscroll-behavior: contain;
}
@keyframes open-history {
  from { opacity: 0; transform: translateY(-4px) scale(.99) }
}
header, li { display: flex; align-items: center; justify-content: space-between }
header { min-height: 44px; padding-inline: 10px 2px }
h2 { margin: 0; font-size: 15px; font-weight: 600 }
p { margin: 0; padding: 10px; color: var(--muted); font-size: 13px }
ul { list-style: none; margin: 0; padding: 0 }
li { gap: 4px }
.recent-query {
  justify-content: flex-start;
  flex: 1;
  min-width: 0;
  gap: 10px;
  padding: 0 10px;
  font-size: 14px;
}
.recent-query span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis }
.clear, .remove, .recent-query .app-icon { color: var(--muted) }
.clear { font-size: 13px }
.recent button:hover { background: var(--panel-hover); color: var(--text) }
.recent button:focus-visible { outline-offset: -2px }
@media (max-width: 860px) {
  .global-search { width: min(36vw, 220px) }
  .global-search input { font-size: 16px }
  .global-search input::placeholder { font-size: 14px }
}
@media (max-width: 600px) {
  .global-search { position: static }
  .recent { top: calc(100% + 3px); left: var(--gutter); right: var(--gutter); width: auto }
}
@media (max-width: 520px) {
  .global-search { height: 36px; width: min(43vw, 180px) }
  .global-search input { padding-right: 8px }
}
@media (max-width: 360px) {
  .global-search input::placeholder { font-size: 12px }
}
</style>
