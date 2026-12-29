<script setup lang="ts">
defineOptions({ name: 'FavoritesView' })

import { onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import AppPagination from '@/components/AppPagination.vue'
import ListStatus from '@/components/ListStatus.vue'
import CatalogSort from '@/components/CatalogSort.vue'
import CatalogTabs from '@/components/CatalogTabs.vue'
import ActorGrid from '@/components/ActorGrid.vue'
import MediaGrid from '@/components/MediaGrid.vue'
import SkeletonGrid from '@/components/SkeletonGrid.vue'
import { favoriteChange, listFavoriteActors, listFavorites } from '@/api/media'
import { fileCatalogRevision } from '@/api/files'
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

// The switch follows a dragged thumb. Swiping a card moves the page in the opposite direction.
const drag = ref<number>()
let gesture: { id: number; x: number; y: number; trackWidth: number; button?: FavTab } | undefined
let suppressClick = false

function startSwipe(event: PointerEvent) {
  suppressClick = false
  if (!event.isPrimary || event.button !== 0) return
  const target = event.target as HTMLElement
  const track = target.closest('.catalog-tabs')
  if (!track && (event.pointerType === 'mouse' || target.closest('button, .catalog-sort, .el-pagination'))) return
  const category = target.closest('button')?.value
  gesture = {
    id: event.pointerId,
    x: event.clientX,
    y: event.clientY,
    trackWidth: track?.clientWidth ?? 0,
    button: category === 'actors' || category === 'media' ? category : undefined,
  }
}

function moveSwipe(event: PointerEvent) {
  if (gesture?.id !== event.pointerId) return
  const dx = event.clientX - gesture.x
  const dy = event.clientY - gesture.y
  if (drag.value == null) {
    if (Math.max(Math.abs(dx), Math.abs(dy)) < 9) return
    if (Math.abs(dx) < Math.abs(dy) * 1.4) return cancelSwipe()
    const pageElement = event.currentTarget as HTMLElement
    pageElement.setPointerCapture(event.pointerId)
  }
  const distance = gesture.trackWidth ? dx / (gesture.trackWidth / 2) : -dx / 120
  drag.value = Math.max(0, Math.min(1, Number(tab.value === 'actors') + distance))
}

function cancelSwipe() {
  gesture = undefined
  drag.value = undefined
}

function endSwipe(event: PointerEvent) {
  if (gesture?.id !== event.pointerId) return
  if (drag.value == null && gesture.button && event.pointerType === 'touch') {
    // Browsers can suppress the click of a quick tap immediately after a swipe.
    onTabChange(gesture.button)
  } else if (drag.value != null) {
    suppressClick = true
    const dx = event.clientX - gesture.x
    if (gesture.trackWidth && Math.abs(dx) >= 20) {
      onTabChange(tab.value === 'media' ? 'actors' : 'media')
    } else if (!gesture.trackWidth && Math.abs(dx) >= 44) {
      onTabChange(dx < 0 ? 'actors' : 'media')
    }
  }
  cancelSwipe()
}

function preventSwipeClick(event: MouseEvent) {
  if (!suppressClick || event.detail === 0) return
  event.preventDefault()
  event.stopPropagation()
  suppressClick = false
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

watch(fileCatalogRevision, () => {
  needsReload = true
  if (canLoad()) void load()
})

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
  cancelSwipe()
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
  <div
    class="page favorites-page"
    @pointerdown="startSwipe"
    @pointermove="moveSwipe"
    @pointerup="endSwipe"
    @pointercancel="cancelSwipe"
    @click.capture="preventSwipeClick"
  >
    <header class="favorites-header">
      <h1 class="page-title">收藏</h1>
      <span v-if="!loading" class="total" aria-live="polite">{{ total }} {{ tab === 'media' ? '部' : '位' }}</span>
      <div class="favorites-controls">
        <CatalogTabs :active="tab" :drag="drag" label="收藏分类" media-label="作品" @change="onTabChange" />
        <CatalogSort
          v-if="tab === 'media'"
          label="收藏排序"
          :model-value="sort"
          :options="MEDIA_SORT_OPTIONS"
          @change="onSortChange"
        />
      </div>
    </header>

    <div :key="tab" class="favorites-results" :class="tab" :aria-busy="loading">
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
        <ActorGrid v-else-if="actorItems.length" :items="actorItems" />
        <ListStatus v-else icon="heart" title="暂无收藏演员" hint="点击演员头像旁的心形即可收藏。" />
      </template>

      <AppPagination :total="total" :page="page" :page-size="PAGE_SIZE" @update:page="onPageChange" />
    </div>
  </div>
</template>

<style scoped>
.favorites-page {
  min-height: calc(100svh - var(--topbar-height) - 86px);
  touch-action: pan-y pinch-zoom;
  overflow-x: clip;
}
.favorites-header {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 14px 12px;
  margin-bottom: 24px;
}
.total { font-size: 14px; color: var(--muted); font-variant-numeric: tabular-nums }
.favorites-controls {
  display: flex;
  margin-left: auto;
  align-items: center;
  gap: 24px;
}
.favorites-results { animation: switch-content .28s var(--ease-out) }
.favorites-results.media { --slide: -16px }
.favorites-results.actors { --slide: 16px }
@keyframes switch-content {
  from { opacity: .4; transform: translateX(var(--slide)) }
}
@media (max-width: 640px) {
  .favorites-page { padding-top: 18px }
  .favorites-header { margin-bottom: 18px }
  .favorites-controls { gap: 6px; width: 100%; justify-content: space-between }
}
</style>
