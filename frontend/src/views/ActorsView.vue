<script setup lang="ts">
defineOptions({ name: 'ActorsView' })

import { onActivated, onDeactivated, onBeforeUnmount, ref, watch } from 'vue'
import CatalogSort from '@/components/CatalogSort.vue'
import AppPagination from '@/components/AppPagination.vue'
import ListStatus from '@/components/ListStatus.vue'
import ActorGrid from '@/components/ActorGrid.vue'
import SkeletonGrid from '@/components/SkeletonGrid.vue'
import { listActors } from '@/api/media'
import type { Actor, ActorSort } from '@/api/types'
import { usePagedRoute } from '@/composables/usePagedRoute'
import { ACTOR_SORT_OPTIONS, loadActorSort, saveActorSort } from '@/utils/actorSort'
import { getErrorMessage } from '@/utils/errors'
import { restoreListAnchor } from '@/utils/listScrollAnchor'
import { DEFAULT_PAGE_SIZE, queryString } from '@/utils/pageQuery'

const { route, page, replaceQuery, goPage, syncPageFromRoute } = usePagedRoute()
const items = ref<Actor[]>([])
const total = ref(0)
const q = ref(queryString(route.query, 'q'))
const sort = ref<ActorSort>(loadActorSort())
const loading = ref(true)
const error = ref('')
let request: AbortController | undefined
const PAGE_SIZE = DEFAULT_PAGE_SIZE

async function load() {
  if (route.name !== 'actors') return
  request?.abort()
  const controller = new AbortController()
  request = controller
  error.value = ''
  loading.value = true
  try {
    const data = await listActors({
      q: q.value || undefined,
      sort: sort.value,
      page: page.value,
      page_size: PAGE_SIZE,
    }, controller.signal)
    if (controller.signal.aborted) return
    items.value = data.items
    total.value = data.total
  } catch (e: unknown) {
    if (!controller.signal.aborted) error.value = getErrorMessage(e, '加载演员失败')
  } finally {
    if (request === controller) loading.value = false
  }
}

function onSortChange(v: ActorSort) {
  sort.value = v
  saveActorSort(v)
  replaceQuery({ q: q.value || undefined }, 1)
  void load()
}

function onPageChange(p: number) {
  if (!goPage(p)) return
  void load()
}

function onActorRefreshed(updated: Actor) {
  const idx = items.value.findIndex((a) => a.id === updated.id)
  if (idx >= 0) {
    items.value[idx] = { ...items.value[idx], favorited: updated.favorited }
  }
}

function syncQuery() {
  if (route.name !== 'actors') return
  const next = queryString(route.query, 'q')
  if (syncPageFromRoute() || next !== q.value) {
    q.value = next
    void load()
  }
}

watch(() => route.query, syncQuery)
onActivated(() => {
  syncPageFromRoute()
  q.value = queryString(route.query, 'q')
  void load()
  restoreListAnchor('actor')
})
onDeactivated(() => request?.abort())
onBeforeUnmount(() => request?.abort())

watch(
  items,
  () => {
    restoreListAnchor('actor')
  },
  { flush: 'post' },
)
</script>

<template>
  <div class="page directory">
    <header class="actors-header">
      <h1 class="page-title">演员</h1>
      <span v-if="!error && (total || !loading)" class="total" aria-live="polite">{{ total }} 位</span>
      <CatalogSort
        label="演员排序"
        :model-value="sort"
        :options="ACTOR_SORT_OPTIONS"
        hint="出道时间按片库中最早的作品发行日期计算。"
        @change="onSortChange"
      />
    </header>
    <ListStatus v-if="error" title="无法加载演员" :hint="error" error>
      <el-button @click="load">重新加载</el-button>
    </ListStatus>
    <SkeletonGrid v-else-if="loading && !items.length" variant="actor" :count="7" />
    <ActorGrid
      v-else-if="items.length"
      :items="items"
      :show-first-release="sort.startsWith('debut')"
      @refreshed="onActorRefreshed"
    />
    <ListStatus
      v-else
      icon="users"
      :title="q ? `没有找到与「${q}」匹配的演员` : '暂无演员'"
      :hint="q ? '请尝试其他姓名。' : '刮削影片信息后，演员会显示在这里。'"
    />
    <AppPagination :total="total" :page="page" :page-size="PAGE_SIZE" @update:page="onPageChange" />
  </div>
</template>

<style scoped>
.directory { max-width: 1440px }
.actors-header {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}
.total {
  color: var(--muted);
  font-size: 14px;
  font-variant-numeric: tabular-nums;
}
.actors-header .catalog-sort { margin-left: auto }
@media (max-width: 640px) {
  .directory { padding-top: 14px }
  .actors-header { margin-bottom: 6px }
}
</style>
