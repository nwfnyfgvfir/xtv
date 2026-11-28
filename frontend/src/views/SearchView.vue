<script setup lang="ts">
defineOptions({ name: 'SearchView' })

import { computed, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue'
import { isNavigationFailure, NavigationFailureType } from 'vue-router'
import { ElMessage } from 'element-plus'
import AppPagination from '@/components/AppPagination.vue'
import ActorCard from '@/components/ActorCard.vue'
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
      q: q.value || undefined,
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
  const params = { q: queryString(route.query, 'q') || undefined, page: page.value, page_size: PAGE_SIZE }
  loading.value = true
  searched.value = true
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
    if (isCurrent()) ElMessage.error(getErrorMessage(e, '搜索失败'))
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
  libraryId.value = Number(queryString(route.query, 'library')) || null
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
  <div class="page">
    <h1 class="page-title">搜索</h1>
    <p class="muted intro">
      {{ tab === 'actors' ? '按演员名查找本地已刮削演员' : '按番号、标题或文件名查找；可限定媒体库' }}
    </p>

    <div class="tabs">
      <button type="button" class="tab" :class="{ on: tab === 'media' }" @click="onTabChange('media')">
        媒体
      </button>
      <button
        type="button"
        class="tab"
        :class="{ on: tab === 'actors' }"
        @click="onTabChange('actors')"
      >
        演员
      </button>
    </div>

    <div class="bar">
      <el-select
        v-if="tab === 'media'"
        v-model="libraryId"
        clearable
        placeholder="全部媒体库"
        style="width: 180px"
      >
        <el-option
          v-for="lib in libraries"
          :key="lib.id"
          :label="lib.name"
          :value="lib.id"
        />
      </el-select>
      <el-select
        v-if="tab === 'media'"
        :model-value="sort"
        style="width: 168px"
        @change="onSortChange"
      >
        <el-option
          v-for="opt in MEDIA_SORT_OPTIONS"
          :key="opt.value"
          :label="opt.label"
          :value="opt.value"
        />
      </el-select>
      <el-input
        v-model="q"
        :placeholder="tab === 'actors' ? '演员名' : '番号 / 标题 / 文件名'"
        clearable
        @keyup.enter="onSearch"
      />
      <el-button type="primary" :loading="loading" @click="onSearch">搜索</el-button>
    </div>

    <template v-if="tab === 'media'">
      <SkeletonGrid v-if="loading && !items.length" :count="8" />
      <template v-else-if="searched || items.length">
        <MediaGrid :items="items" @refreshed="onMediaRefreshed" />
        <AppPagination
          :total="total"
          :page="page"
          :page-size="PAGE_SIZE"
          @update:page="onPageChange"
        />
      </template>
      <p v-else class="muted tip">输入关键词后回车或点击搜索</p>
    </template>

    <template v-else>
      <SkeletonGrid v-if="loading && !actorItems.length" variant="actor" :count="8" />
      <template v-else-if="searched || actorItems.length">
        <div v-if="actorItems.length" class="actor-grid">
          <ActorCard
            v-for="a in actorItems"
            :key="a.id"
            :actor="a"
            @refreshed="onActorRefreshed"
          />
        </div>
        <el-empty v-else :description="q ? '未找到匹配演员' : '暂无演员，请先刮削媒体'" />
        <AppPagination
          :total="total"
          :page="page"
          :page-size="PAGE_SIZE"
          @update:page="onPageChange"
        />
      </template>
      <p v-else class="muted tip">输入演员名后回车或点击搜索</p>
    </template>
  </div>
</template>

<style scoped>
.page-title {
  margin-bottom: var(--space-2);
}
.intro {
  margin: 0 0 var(--space-5);
  font-size: var(--text-sm);
}
.tabs {
  display: inline-flex;
  gap: var(--space-1);
  margin-bottom: var(--space-4);
  padding: var(--space-1);
  border-radius: var(--radius-full);
  border: 1px solid var(--border);
  background: var(--panel);
}
.tab {
  border: none;
  background: transparent;
  color: var(--muted);
  padding: var(--space-2) var(--space-4);
  border-radius: var(--radius-full);
  cursor: pointer;
  font-size: var(--text-sm);
  font-weight: 500;
  min-height: 34px;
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
.bar {
  display: flex;
  gap: var(--space-3);
  margin-bottom: var(--space-6);
  max-width: 760px;
  flex-wrap: wrap;
  align-items: center;
}
.bar :deep(.el-select),
.bar :deep(.el-input) {
  min-width: 0;
}
/* Without a flex basis the input takes EP's width:100% and wraps onto its own
   row, leaving the search bar three lines tall. */
.bar :deep(.el-input) {
  flex: 1 1 220px;
}
.actor-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
  gap: var(--space-6) var(--space-4);
}
.tip {
  margin-top: var(--space-8);
  font-size: var(--text-sm);
}
@media (max-width: 640px) {
  .bar {
    max-width: none;
  }
  .bar :deep(.el-select) {
    flex: 1 1 calc(50% - 5px);
    width: auto !important;
    min-width: 0;
  }
  .bar :deep(.el-input) {
    flex: 1 1 100%;
  }
  .bar :deep(.el-input__wrapper) {
    min-height: 40px;
    font-size: 16px;
  }
  .bar .el-button {
    flex: 1 1 auto;
    min-height: 40px;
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
