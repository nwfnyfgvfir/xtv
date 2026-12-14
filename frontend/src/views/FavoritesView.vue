<script setup lang="ts">
defineOptions({ name: 'FavoritesView' })

import { onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import AppPagination from '@/components/AppPagination.vue'
import ActorCard from '@/components/ActorCard.vue'
import MediaGrid from '@/components/MediaGrid.vue'
import SkeletonGrid from '@/components/SkeletonGrid.vue'
import { favoriteChange, listFavoriteActors, listFavorites } from '@/api/media'
import type { Actor, MediaListItem, MediaSort } from '@/api/types'
import { usePagedRoute } from '@/composables/usePagedRoute'
import { getErrorMessage } from '@/utils/errors'
import { replaceListAnchor, restoreListAnchor, type ListAnchorKind } from '@/utils/listScrollAnchor'
import { loadMediaSort, MEDIA_SORT_OPTIONS, saveMediaSort } from '@/utils/mediaSort'
import { DEFAULT_PAGE_SIZE } from '@/utils/pageQuery'

type FavTab = 'media' | 'actors'

const { route, page, replaceQuery, goPage, syncPageFromRoute } = usePagedRoute()
const tab = ref<FavTab>(route.query.tab === 'actors' ? 'actors' : 'media')
const mediaItems = ref<MediaListItem[]>([])
const actorItems = ref<Actor[]>([])
const total = ref(0)
const sort = ref<MediaSort>(loadMediaSort())
const loading = ref(false)
const PAGE_SIZE = DEFAULT_PAGE_SIZE
let viewActive = false
let needsReload = true
let request: AbortController | undefined

function canLoad() {
  return viewActive && route.name === 'favorites'
}

async function load() {
  if (!canLoad()) return
  request?.abort()
  const controller = new AbortController()
  request = controller
  const { signal } = controller
  const params = { page: page.value, page_size: PAGE_SIZE }
  const isCurrent = () => !signal.aborted && canLoad()
  loading.value = true
  try {
    if (tab.value === 'actors') {
      const data = await listFavoriteActors(params, signal)
      if (!isCurrent()) return
      actorItems.value = data.items
      total.value = data.total
    } else {
      const data = await listFavorites({ ...params, sort: sort.value }, signal)
      if (!isCurrent()) return
      mediaItems.value = data.items
      total.value = data.total
    }
    const lastPage = Math.max(1, Math.ceil(total.value / PAGE_SIZE))
    if (page.value > lastPage && goPage(lastPage, { scroll: false })) {
      void load()
      return
    }
    needsReload = false
  } catch (e: unknown) {
    if (isCurrent()) ElMessage.error(getErrorMessage(e, '加载收藏失败'))
  } finally {
    if (request === controller) {
      request = undefined
      loading.value = false
    }
  }
}

function loadSelection() {
  mediaItems.value = []
  actorItems.value = []
  total.value = 0
  needsReload = true
  void load()
}

function onTabChange(next: FavTab) {
  if (next === tab.value) return
  tab.value = next
  replaceQuery({ tab: next === 'media' ? undefined : next }, 1)
  loadSelection()
}

function onSortChange(v: MediaSort) {
  sort.value = v
  saveMediaSort(v)
  replaceQuery({ tab: tab.value === 'media' ? undefined : tab.value }, 1)
  loadSelection()
}

function onPageChange(p: number) {
  if (!goPage(p)) return
  loadSelection()
}

function removeFromList<T extends { id: number }>(items: T[], id: number, kind: ListAnchorKind): T[] {
  const index = items.findIndex((item) => item.id === id)
  if (index < 0) return items
  const neighbor = items[index + 1] ?? items[index - 1]
  replaceListAnchor(kind, id, neighbor?.id)
  total.value = Math.max(0, total.value - 1)
  return items.filter((item) => item.id !== id)
}

watch(favoriteChange, (change) => {
  if (!change || (change.kind === 'actor') !== (tab.value === 'actors')) return
  if (!change.favorited) {
    if (change.kind === 'actor') actorItems.value = removeFromList(actorItems.value, change.id, change.kind)
    else mediaItems.value = removeFromList(mediaItems.value, change.id, change.kind)
  }
  needsReload = true
  if (canLoad()) void load()
}, { flush: 'sync' })

function syncRoute() {
  if (!canLoad()) return
  const nextTab: FavTab = route.query.tab === 'actors' ? 'actors' : 'media'
  const pageChanged = syncPageFromRoute()
  if (pageChanged || nextTab !== tab.value) {
    tab.value = nextTab
    loadSelection()
  }
}

watch(() => [route.query.page, route.query.tab] as const, syncRoute)

function activate() {
  if (viewActive) return
  viewActive = true
  syncRoute()
  if (needsReload && !request) void load()
  if (tab.value === 'actors') restoreListAnchor('actor')
}

function deactivate() {
  viewActive = false
  if (request) {
    needsReload = true
    request.abort()
    request = undefined
    loading.value = false
  }
}

onMounted(activate)
onActivated(activate)
onDeactivated(deactivate)
onBeforeUnmount(deactivate)

watch(
  actorItems,
  () => {
    if (canLoad() && tab.value === 'actors') restoreListAnchor('actor')
  },
  { flush: 'post' },
)
</script>

<template>
  <div class="page">
    <header class="page-header favorites-header">
      <div>
        <h1 class="page-title">收藏</h1>
        <p class="page-description">
          {{ tab === 'actors' ? '已收藏的演员' : '已收藏的作品'
          }}<template v-if="!loading && total > 0"> · 共 <span class="num">{{ total }}</span> 项</template>
        </p>
      </div>
      <div class="favorites-controls">
        <div class="tabs" role="tablist" aria-label="收藏分类">
          <button
            type="button"
            role="tab"
            class="tab"
            :class="{ active: tab === 'media' }"
            :aria-selected="tab === 'media'"
            @click="onTabChange('media')"
          >
            作品
          </button>
          <button
            type="button"
            role="tab"
            class="tab"
            :class="{ active: tab === 'actors' }"
            :aria-selected="tab === 'actors'"
            @click="onTabChange('actors')"
          >
            演员
          </button>
        </div>
        <el-select
          v-if="tab === 'media'"
          class="sort-select"
          :model-value="sort"
          aria-label="收藏排序"
          @change="onSortChange"
        >
          <el-option
            v-for="opt in MEDIA_SORT_OPTIONS"
            :key="opt.value"
            :label="opt.label"
            :value="opt.value"
          />
        </el-select>
      </div>
    </header>

    <template v-if="tab === 'media'">
      <SkeletonGrid v-if="loading && !mediaItems.length" />
      <MediaGrid
        v-else
        :items="mediaItems"
        empty-title="暂无收藏"
        empty-hint="在片库卡片或详情页点心形即可收藏"
      />
    </template>
    <template v-else>
      <SkeletonGrid v-if="loading && !actorItems.length" variant="actor" :count="12" />
      <div v-else-if="actorItems.length" class="actor-grid">
        <ActorCard
          v-for="a in actorItems"
          :key="a.id"
          :actor="a"
        />
      </div>
      <el-empty v-else description="暂无收藏演员">
        <template #description>
          <p>暂无收藏演员</p>
          <p class="muted empty-hint">在演员列表或详情页点心形即可收藏</p>
        </template>
      </el-empty>
    </template>

    <AppPagination :total="total" :page="page" :page-size="PAGE_SIZE" @update:page="onPageChange" />
  </div>
</template>

<style scoped>
.favorites-header {
  flex-wrap: wrap;
  margin-bottom: var(--space-6);
}
.favorites-controls {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.tabs {
  display: inline-flex;
  gap: var(--space-1);
  padding: var(--space-1);
  border-radius: var(--radius-full);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}
.tab {
  border: none;
  background: transparent;
  color: var(--muted);
  font-size: var(--text-sm);
  font-weight: 500;
  padding: 0 var(--space-4);
  border-radius: var(--radius-full);
  cursor: pointer;
  min-height: 36px;
  transition:
    color var(--dur-2) var(--ease-out),
    background-color var(--dur-2) var(--ease-out);
}
.tab:hover:not(.active) {
  color: var(--text);
}
.tab.active {
  color: var(--accent);
  background: var(--accent-soft);
  font-weight: 600;
}
.sort-select {
  width: 168px;
}
.actor-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
  gap: var(--space-6) var(--space-4);
}
.empty-hint {
  margin: var(--space-1) 0 0;
  font-size: var(--text-sm);
}
@media (max-width: 640px) {
  .favorites-controls {
    width: 100%;
    justify-content: space-between;
  }
  .tab {
    min-height: 44px;
  }
  .sort-select {
    flex: 1 1 150px;
    width: auto;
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
