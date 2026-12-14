<script setup lang="ts">
defineOptions({ name: 'SearchView' })

import { computed, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue'
import { isNavigationFailure, NavigationFailureType } from 'vue-router'
import AppPagination from '@/components/AppPagination.vue'
import AppIcon from '@/components/AppIcon.vue'
import ActorCard from '@/components/ActorCard.vue'
import ListStatus from '@/components/ListStatus.vue'
import MediaGrid from '@/components/MediaGrid.vue'
import SkeletonGrid from '@/components/SkeletonGrid.vue'
import { listActors, listLibraries, listMedia } from '@/api/media'
import type { Actor, Library, MediaListItem, MediaSort } from '@/api/types'
import { usePagedRoute } from '@/composables/usePagedRoute'
import { getErrorMessage } from '@/utils/errors'
import { restoreListAnchor } from '@/utils/listScrollAnchor'
import { loadMediaSort, MEDIA_SORT_OPTIONS, saveMediaSort } from '@/utils/mediaSort'
import { DEFAULT_PAGE_SIZE, queryString } from '@/utils/pageQuery'

type SearchTab = 'media' | 'actors'

const { route, page, replaceQuery, goPage, syncPageFromRoute } = usePagedRoute()

const tab = computed<SearchTab>(() => route.query.tab === 'actors' ? 'actors' : 'media')
const q = ref(queryString(route.query, 'q'))
const libraryId = ref<number | null>(Number(queryString(route.query, 'library')) || null)
const libraries = ref<Library[]>([])
const items = ref<MediaListItem[]>([])
const actorItems = ref<Actor[]>([])
const total = ref(0)
const sort = ref<MediaSort>(loadMediaSort())
const loading = ref(false)
const searched = ref(false)
const searchError = ref('')
const submittedQuery = computed(() => queryString(route.query, 'q').trim())
const scopedSearch = computed(() => tab.value === 'media' && Boolean(queryString(route.query, 'library')))
const emptyTitle = computed(() => {
  const kind = tab.value === 'actors' ? '演员' : '影片'
  return submittedQuery.value ? `没有找到与「${submittedQuery.value}」匹配的${kind}` : `暂无${kind}`
})
const PAGE_SIZE = DEFAULT_PAGE_SIZE
let viewActive = false
let syncedPath: string | undefined
let searchRequest: AbortController | undefined
let librariesRequest: AbortController | undefined
let librariesLoaded = false

function canSearch() {
  return viewActive && route.name === 'search'
}

async function submitSearch(nextTab: SearchTab = tab.value) {
  const path = route.fullPath
  const result = await replaceQuery(
    {
      tab: nextTab === 'media' ? undefined : nextTab,
      q: q.value.trim() || undefined,
      library: nextTab === 'media' && libraryId.value ? String(libraryId.value) : undefined,
    },
    1,
  )
  if (route.fullPath === path && isNavigationFailure(result, NavigationFailureType.duplicated)) {
    void runSearch()
  }
}

async function runSearch() {
  if (!canSearch()) return
  searchRequest?.abort()
  const controller = new AbortController()
  searchRequest = controller
  const { signal } = controller
  const path = route.fullPath
  const isCurrent = () => !signal.aborted && canSearch() && route.fullPath === path
  const params = { q: submittedQuery.value || undefined, page: page.value, page_size: PAGE_SIZE }
  loading.value = true
  searched.value = true
  searchError.value = ''
  items.value = []
  actorItems.value = []
  total.value = 0
  try {
    if (tab.value === 'actors') {
      const data = await listActors(params, signal)
      if (!isCurrent()) return
      actorItems.value = data.items
      total.value = data.total
    } else {
      const data = await listMedia({
        ...params,
        library_id: Number(queryString(route.query, 'library')) || undefined,
        sort: sort.value,
      }, signal)
      if (!isCurrent()) return
      items.value = data.items
      total.value = data.total
    }
  } catch (e: unknown) {
    if (isCurrent()) searchError.value = getErrorMessage(e, '请稍后重试')
  } finally {
    if (searchRequest === controller) {
      searchRequest = undefined
      loading.value = false
    }
  }
}

function onTabChange(next: SearchTab) {
  if (next !== tab.value) void submitSearch(next)
}

function onSearch() {
  void submitSearch()
}

function searchAllLibraries() {
  libraryId.value = null
  void submitSearch()
}

function onSortChange(v: MediaSort) {
  sort.value = v
  saveMediaSort(v)
  if (searched.value && tab.value === 'media') {
    void submitSearch()
  }
}

function onPageChange(p: number) {
  goPage(p)
}

function onMediaRefreshed(updated: MediaListItem) {
  const idx = items.value.findIndex((i) => i.id === updated.id)
  if (idx >= 0) items.value[idx] = { ...items.value[idx], ...updated }
}

function onActorRefreshed(updated: Actor) {
  const idx = actorItems.value.findIndex((a) => a.id === updated.id)
  if (idx >= 0) {
    actorItems.value[idx] = { ...actorItems.value[idx], ...updated }
  }
}

function syncFromRoute() {
  if (!canSearch() || syncedPath === route.fullPath) return
  syncedPath = route.fullPath
  q.value = queryString(route.query, 'q')
  if (tab.value === 'media') libraryId.value = Number(queryString(route.query, 'library')) || null
  syncPageFromRoute()
  if (searched.value || q.value || libraryId.value || route.query.page || tab.value === 'actors') {
    void runSearch()
  }
}

async function loadLibraries() {
  const controller = new AbortController()
  librariesRequest = controller
  try {
    const result = await listLibraries(controller.signal)
    if (!controller.signal.aborted && canSearch()) {
      libraries.value = result
      librariesLoaded = true
    }
  } catch {
    // Search remains usable without a library filter.
  } finally {
    if (librariesRequest === controller) librariesRequest = undefined
  }
}

function activate() {
  if (viewActive) return
  viewActive = true
  if (!librariesLoaded) void loadLibraries()
  syncFromRoute()
  restoreListAnchor('actor')
}

function deactivate() {
  if (!viewActive) return
  viewActive = false
  if (searchRequest) syncedPath = undefined
  searchRequest?.abort()
  librariesRequest?.abort()
}

watch(() => route.fullPath, syncFromRoute)
onMounted(activate)
onActivated(activate)
onDeactivated(deactivate)
onBeforeUnmount(deactivate)

watch(
  actorItems,
  () => {
    restoreListAnchor('actor')
  },
  { flush: 'post' },
)
</script>

<template>
  <div class="page search-page">
    <header class="page-header search-header">
      <div>
        <h1 class="page-title">搜索</h1>
        <p class="page-description">按番号、标题、文件名或演员名快速检索媒体库。</p>
      </div>
      <div class="tabs" role="group" aria-label="搜索类型">
        <button
          type="button"
          class="tab"
          :class="{ on: tab === 'media' }"
          :aria-pressed="tab === 'media'"
          @click="onTabChange('media')"
        >
          媒体
        </button>
        <button
          type="button"
          class="tab"
          :class="{ on: tab === 'actors' }"
          :aria-pressed="tab === 'actors'"
          @click="onTabChange('actors')"
        >
          演员
        </button>
      </div>
    </header>

    <form class="search-form" role="search" @submit.prevent="onSearch">
      <div class="search-entry">
        <AppIcon name="search" :size="18" />
        <input
          v-model="q"
          type="search"
          enterkeyhint="search"
          :aria-label="tab === 'actors' ? '搜索演员' : '搜索影片'"
          :placeholder="tab === 'actors' ? '演员名' : '番号 / 标题 / 文件名'"
        />
      </div>
      <div v-if="tab === 'media'" class="search-options">
        <el-select
          v-model="libraryId"
          clearable
          placeholder="全部媒体库"
          aria-label="搜索媒体库范围"
        >
          <el-option v-for="lib in libraries" :key="lib.id" :label="lib.name" :value="lib.id" />
        </el-select>
        <el-select :model-value="sort" aria-label="搜索结果排序" @change="onSortChange">
          <el-option
            v-for="opt in MEDIA_SORT_OPTIONS"
            :key="opt.value"
            :label="opt.label"
            :value="opt.value"
          />
        </el-select>
      </div>
      <el-button class="submit-search" type="primary" native-type="submit">搜索</el-button>
    </form>

    <section v-if="searched" aria-label="搜索结果" :aria-busy="loading">
      <SkeletonGrid v-if="loading" :variant="tab === 'actors' ? 'actor' : 'media'" :count="8" />
      <ListStatus v-else-if="searchError" title="搜索失败" :hint="searchError" error>
        <el-button @click="runSearch">重新加载</el-button>
      </ListStatus>
      <ListStatus v-else-if="total && page > 1 && !items.length && !actorItems.length" title="这一页没有搜索结果">
        <el-button @click="onPageChange(1)">返回第一页</el-button>
      </ListStatus>
      <ListStatus v-else-if="!items.length && !actorItems.length" :title="emptyTitle">
        <el-button v-if="scopedSearch" @click="searchAllLibraries">搜索全部媒体库</el-button>
      </ListStatus>
      <template v-else>
        <p class="result-count" role="status">{{ total }} 个结果</p>
        <MediaGrid v-if="tab === 'media'" :items="items" @refreshed="onMediaRefreshed" />
        <div v-else class="actor-grid">
          <ActorCard v-for="actor in actorItems" :key="actor.id" :actor="actor" @refreshed="onActorRefreshed" />
        </div>
        <AppPagination
          :total="total"
          :page="page"
          :page-size="PAGE_SIZE"
          @update:page="onPageChange"
        />
      </template>
    </section>
  </div>
</template>

<style scoped>
.search-header {
  margin-bottom: 22px;
  flex-wrap: wrap;
}
.tabs {
  display: inline-flex;
  gap: var(--space-1);
  padding: var(--space-1);
  border-radius: var(--radius-full);
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  flex-shrink: 0;
}
.tab {
  border: none;
  background: transparent;
  color: var(--muted);
  padding: 0 var(--space-4);
  border-radius: var(--radius-full);
  cursor: pointer;
  font-size: var(--text-sm);
  font-weight: 500;
  min-height: 36px;
  transition:
    color var(--dur-2) var(--ease-out),
    background-color var(--dur-2) var(--ease-out);
}
.tab:hover:not(.on) {
  color: var(--text);
}
.tab.on {
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}
.search-form {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  max-width: 980px;
  padding: 10px;
  margin-bottom: var(--space-6);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  background: var(--bg-elevated);
  box-shadow: var(--shadow-sm);
}
.search-entry {
  display: flex;
  flex: 1 1 280px;
  align-items: center;
  gap: 10px;
  min-width: 0;
  min-height: 44px;
  padding: 0 13px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--bg);
  color: var(--muted);
  transition:
    border-color var(--dur-1) var(--ease-out),
    box-shadow var(--dur-1) var(--ease-out);
}
.search-entry:focus-within {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px var(--accent-glow);
}
.search-entry input {
  width: 100%;
  min-width: 0;
  border: none;
  outline: none;
  padding: 0;
  background: transparent;
  color: var(--text);
  font-size: var(--text-base);
}
.search-entry input:focus-visible {
  outline: none;
}
.search-entry input::placeholder {
  color: var(--faint);
}
.submit-search.el-button {
  min-height: 44px;
  padding: 0 22px;
  flex-shrink: 0;
}
.search-options {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  flex: 0 1 auto;
}
.search-options :deep(.el-select) {
  width: 156px;
}
.search-options :deep(.el-select__wrapper) {
  min-height: 44px;
  background: var(--bg) !important;
}
.result-count {
  margin: 0 0 16px;
  color: var(--muted);
  font-size: var(--text-sm);
}
.actor-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
  gap: var(--space-6) var(--space-4);
}
@media (max-width: 780px) {
  .search-options {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    width: 100%;
  }
  .search-options :deep(.el-select) {
    width: 100%;
  }
  .submit-search.el-button {
    width: 100%;
  }
}
@media (max-width: 640px) {
  .tab {
    min-height: 44px;
  }
  .search-form {
    padding: 8px;
  }
  .search-entry {
    flex: 1 1 100%;
  }
  .search-entry input {
    font-size: 16px;
  }
  .actor-grid {
    grid-template-columns: repeat(3, 1fr);
    gap: var(--space-4) var(--space-2);
  }
}
@media (max-width: 380px) {
  .actor-grid {
    grid-template-columns: repeat(3, 1fr);
    gap: var(--space-3) 6px;
  }
}
</style>
