<script setup lang="ts">
defineOptions({ name: 'LibraryView' })

import { computed, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import AppPagination from '@/components/AppPagination.vue'
import ContinueWatchingBar from '@/components/ContinueWatchingBar.vue'
import DirectoryPickerDialog from '@/components/DirectoryPickerDialog.vue'
import MediaGrid from '@/components/MediaGrid.vue'
import ListStatus from '@/components/ListStatus.vue'
import AppIcon from '@/components/AppIcon.vue'
import SkeletonGrid from '@/components/SkeletonGrid.vue'
import LibraryToolsDialog from '@/components/LibraryToolsDialog.vue'
import LibraryOrderList from '@/components/LibraryOrderList.vue'
import LibraryFilterControls, { libraryFilterOptions, type MediaFilter } from '@/components/LibraryFilterControls.vue'
import { isActiveTask, useTasks } from '@/composables/useTasks'
import {
  createLibrary,
  deleteLibrary,
  getMediaFacets,
  listContinueWatching,
  listLibraries,
  listMedia,
  progressChange,
  rescrapePendingLibrary,
  scanLibrary,
  setContinueWatchingHidden,
} from '@/api/media'
import type { ContinueWatchingItem, Library, MediaFacets, MediaListItem, MediaSort } from '@/api/types'
import { usePagedRoute } from '@/composables/usePagedRoute'
import { getErrorMessage } from '@/utils/errors'
import { loadMediaSort, saveMediaSort } from '@/utils/mediaSort'
import { DEFAULT_PAGE_SIZE, queryString } from '@/utils/pageQuery'
import { showUndoMessage } from '@/utils/undoMessage'

const { route, page, replaceQuery, goPage, syncPageFromRoute } = usePagedRoute()

const items = ref<MediaListItem[]>([])
const continueItems = ref<ContinueWatchingItem[]>([])
const facets = ref<MediaFacets>({ tags: [], studios: [] })
const libraries = ref<Library[]>([])
const showLibraryOrder = ref(false)
const total = ref(0)
const sort = ref<MediaSort>(loadMediaSort())
const filter = ref<MediaFilter>(parseFilter(queryString(route.query, 'filter')))
const selectedTag = ref<string>(queryString(route.query, 'tag'))
const selectedStudio = ref<string>(queryString(route.query, 'studio'))
const showFilters = ref(false)
const compactFilterViewport = window.matchMedia('(max-width: 860px)')
const compactFilters = ref(compactFilterViewport.matches)
const filterControlProps = computed(() => ({
  facets: facets.value,
  filter: filter.value,
  sort: sort.value,
  tag: selectedTag.value,
  studio: selectedStudio.value,
}))
const filterControlEvents = { filter: onFilterChange, sort: onSortChange, tag: onTagChange, studio: onStudioChange }
const activeFilters = computed(() => [
  filter.value && libraryFilterOptions.find(({ value }) => value === filter.value)?.label,
  selectedTag.value && `标签 · ${selectedTag.value}`,
  selectedStudio.value && `片商 · ${selectedStudio.value}`,
].filter((label): label is string => Boolean(label)))
const filterCount = computed(() => activeFilters.value.length)
const resultCount = computed(() => `${total.value} ${filterCount.value ? '个结果' : '部影片'}`)
const PAGE_SIZE = DEFAULT_PAGE_SIZE
const loading = ref(false)
const loadingLibraries = ref(true)
const librariesError = ref('')
const mediaError = ref('')
const loadError = computed(() => librariesError.value || mediaError.value)
const hidingContinueId = ref<number | null>(null)
const { tasks, libraryRevisions, taskStreamConnected, acceptTask, panelOpen } = useTasks()
const submittingLibraryId = ref<number | null>(null)
const libraryTask = computed(() =>
  tasks.value.find(
    (task) =>
      task.library_id === currentLibraryId.value && task.kind !== 'rescrape' && isActiveTask(task),
  ),
)
const scanningId = computed(
  () =>
    submittingLibraryId.value ||
    (libraryTask.value && isActiveTask(libraryTask.value) ? libraryTask.value.library_id : null),
)
const currentLibraryId = ref<number | null>(null)
const showContinueBar = computed(
  () =>
    page.value === 1 &&
    !filter.value &&
    !selectedTag.value &&
    !selectedStudio.value &&
    continueItems.value.length > 0,
)
const FALLBACK_REFRESH_MS = 20_000
const RECONCILE_REFRESH_MS = 120_000
let softRefreshTimer: number | undefined
let viewActive = false
let librariesLoaded = false
let mediaLoaded = false
let displayedMediaQuery: string | undefined
let facetsVersion: string | undefined
let librariesRequest: AbortController | undefined
let mediaRequest: AbortController | undefined
let detailsRequest: AbortController | undefined

const showCreate = ref(false)
const showTools = ref(false)
const showPathPicker = ref(false)
const form = ref({
  name: '番号',
  path: 'local',
  type: 'mixed',
})

function onPathPicked(path: string) {
  form.value.path = path
}

function parseFilter(raw: string): MediaFilter {
  return libraryFilterOptions.find(({ value }) => value === raw)?.value ?? ''
}

function onFilterViewportChange(event: MediaQueryListEvent) {
  compactFilters.value = event.matches
  if (!event.matches) showFilters.value = false
}

function onFilterDrawerEscape(event: KeyboardEvent) {
  const control = event.target
  // Select handles Escape even when its options are closed.
  if (control instanceof HTMLElement && control.matches('[role="combobox"][aria-expanded="false"]')) {
    event.stopPropagation()
    event.preventDefault()
    showFilters.value = false
  }
}

const currentLibrary = computed(
  () => libraries.value.find((l) => l.id === currentLibraryId.value) || null,
)

watch(currentLibraryId, (id) => {
  mediaRequest?.abort()
  detailsRequest?.abort()
  mediaRequest = undefined
  detailsRequest = undefined
  mediaLoaded = false
  displayedMediaQuery = undefined
  mediaError.value = ''
  loading.value = id != null
  items.value = []
  total.value = 0
  continueItems.value = []
  facets.value = { tags: [], studios: [] }
  facetsVersion = undefined
}, { flush: 'sync' })

function currentFilterQuery() {
  return {
    library: currentLibraryId.value ? String(currentLibraryId.value) : undefined,
    filter: filter.value || undefined,
    tag: selectedTag.value || undefined,
    studio: selectedStudio.value || undefined,
  }
}

function canLoad() {
  return viewActive && route.name === 'library'
}

function libraryContentVersion() {
  const lib = currentLibrary.value
  return lib ? `${lib.id}:${lib.media_count ?? 0}:${lib.content_revision ?? 0}` : ''
}

function mediaListParams() {
  const params: Parameters<typeof listMedia>[0] = {
    page: page.value,
    page_size: PAGE_SIZE,
    library_id: currentLibraryId.value ?? undefined,
    sort: sort.value,
  }
  if (filter.value === 'in_progress') params.in_progress = true
  else if (filter.value === 'unscraped') params.scraped = false
  else if (filter.value === 'chinese') params.subtitle_flag = 'C'
  else if (filter.value === 'favorited') params.favorited = true
  if (selectedTag.value) params.tag = selectedTag.value
  if (selectedStudio.value) params.studio = selectedStudio.value
  return params
}

async function loadContinueAndFacets(forceFacets = false) {
  if (!canLoad()) return
  detailsRequest?.abort()
  const libraryId = currentLibraryId.value
  if (libraryId == null) return

  const controller = new AbortController()
  detailsRequest = controller
  const { signal } = controller
  const version = libraryContentVersion()
  const isCurrent = () => !signal.aborted && canLoad() && currentLibraryId.value === libraryId
  const pending = [
    listContinueWatching({ library_id: libraryId, limit: 12 }, signal).then((result) => {
      if (isCurrent()) continueItems.value = result
    }),
  ]
  if (forceFacets || version !== facetsVersion) {
    pending.push(
      getMediaFacets({ library_id: libraryId }, signal).then((result) => {
        if (isCurrent()) {
          facets.value = result
          facetsVersion = version
        }
      }),
    )
  }
  await Promise.allSettled(pending)
  if (detailsRequest === controller) detailsRequest = undefined
}

async function loadLibraries() {
  if (!canLoad()) return
  librariesRequest?.abort()
  const controller = new AbortController()
  librariesRequest = controller
  loadingLibraries.value = !librariesLoaded
  librariesError.value = ''
  try {
    const result = await listLibraries(controller.signal)
    if (controller.signal.aborted || !canLoad()) return
    const previousVersion = libraryContentVersion()
    if (!result.some((lib) => lib.id === currentLibraryId.value)) {
      currentLibraryId.value = result[0]?.id ?? null
    }
    libraries.value = result
    librariesLoaded = true
    return previousVersion !== libraryContentVersion()
  } catch (error) {
    if (!controller.signal.aborted && canLoad()) {
      librariesError.value = getErrorMessage(error, '请稍后重试')
      if (!mediaRequest) loading.value = false
    }
  } finally {
    if (librariesRequest === controller) {
      librariesRequest = undefined
      loadingLibraries.value = false
    }
  }
}

async function loadMedia(quiet = false) {
  if (!canLoad()) return
  mediaRequest?.abort()
  const libraryId = currentLibraryId.value
  mediaLoaded = false
  if (libraryId == null) {
    mediaRequest = undefined
    loading.value = false
    return
  }

  const params = mediaListParams()
  const queryKey = JSON.stringify(params)
  const controller = new AbortController()
  mediaRequest = controller
  mediaError.value = ''
  if (displayedMediaQuery !== queryKey) {
    items.value = []
    total.value = 0
  }
  loading.value = !quiet || items.value.length === 0
  try {
    const data = await listMedia(params, controller.signal)
    if (controller.signal.aborted || !canLoad() || currentLibraryId.value !== libraryId) return
    items.value = data.items
    total.value = data.total
    mediaLoaded = true
    displayedMediaQuery = queryKey
  } catch (error) {
    if (!controller.signal.aborted && canLoad()) {
      mediaError.value = getErrorMessage(error, '请稍后重试')
    }
  } finally {
    if (mediaRequest === controller) {
      mediaRequest = undefined
      loading.value = false
    }
  }
}

async function refreshLibrary({ force = false, quiet = true } = {}) {
  if (!canLoad()) return
  const contentChanged = await loadLibraries()
  if (contentChanged === undefined) return
  if (force || contentChanged || (!mediaLoaded && !mediaRequest)) {
    void loadMedia(quiet)
  }
  void loadContinueAndFacets(force)
}

function retryLibrary() {
  void refreshLibrary({ force: true, quiet: false })
}

function onVisibilityChange() {
  if (document.visibilityState === 'visible') void refreshLibrary({ force: true })
}

function startSoftRefresh() {
  window.clearInterval(softRefreshTimer)
  const reconcile = taskStreamConnected.value
  const interval = reconcile ? RECONCILE_REFRESH_MS : FALLBACK_REFRESH_MS
  softRefreshTimer = window.setInterval(() => {
    if (document.visibilityState === 'visible' && !scanningId.value) {
      void refreshLibrary({ force: reconcile })
    }
  }, interval)
}

function selectLibrary(id: number) {
  const changed = id !== currentLibraryId.value
  currentLibraryId.value = id
  selectedTag.value = ''
  selectedStudio.value = ''
  replaceQuery(
    {
      library: String(id),
      filter: filter.value || undefined,
      tag: undefined,
      studio: undefined,
    },
    1,
  )
  void loadMedia()
  if (changed) void loadContinueAndFacets()
}

function onSortChange(v: MediaSort) {
  sort.value = v
  saveMediaSort(v)
  replaceQuery(currentFilterQuery(), 1)
  void loadMedia()
}

function onFilterChange(next: MediaFilter) {
  if (next === filter.value) return
  filter.value = next
  replaceQuery(currentFilterQuery(), 1)
  void loadMedia()
}

function onTagChange(next: string | undefined) {
  selectedTag.value = next || ''
  replaceQuery(currentFilterQuery(), 1)
  void loadMedia()
}

function onStudioChange(next: string | undefined) {
  selectedStudio.value = next || ''
  replaceQuery(currentFilterQuery(), 1)
  void loadMedia()
}

function clearFilters() {
  filter.value = ''
  selectedTag.value = ''
  selectedStudio.value = ''
  showFilters.value = false
  replaceQuery(currentFilterQuery(), 1)
  void loadMedia()
}

async function hideContinueItem(mediaId: number) {
  if (hidingContinueId.value !== null) return
  hidingContinueId.value = mediaId
  try {
    await setContinueWatchingHidden(mediaId, true)
    continueItems.value = continueItems.value.filter((item) => item.id !== mediaId)
    void loadContinueAndFacets()
    showUndoMessage('已移出继续观看，观看进度已保留', async () => {
      await setContinueWatchingHidden(mediaId, false)
      await loadContinueAndFacets()
    })
  } catch (error) {
    ElMessage.error(getErrorMessage(error, '无法移出继续观看'))
  } finally {
    hidingContinueId.value = null
  }
}

function onPageChange(p: number) {
  if (!goPage(p)) return
  void loadMedia()
}

function onItemRefreshed(updated: MediaListItem) {
  const idx = items.value.findIndex((i) => i.id === updated.id)
  if (idx < 0) return
  if (filter.value === 'favorited' && !updated.favorited) {
    items.value = items.value.filter((i) => i.id !== updated.id)
    total.value = Math.max(0, total.value - 1)
    return
  }
  items.value[idx] = { ...items.value[idx], ...updated }
}

async function onCreate() {
  try {
    const lib = await createLibrary({
      name: form.value.name,
      path: form.value.path,
      type: form.value.type,
    })
    showCreate.value = false
    ElMessage.success('媒体库已创建')
    const refreshed = await loadLibraries()
    if (refreshed !== undefined && canLoad()) selectLibrary(lib.id)
  } catch (e: unknown) {
    ElMessage.error(getErrorMessage(e, '创建失败'))
  }
}

async function onScan(lib: Library) {
  if (scanningId.value) return
  submittingLibraryId.value = lib.id
  try {
    const job = await scanLibrary(lib.id)
    acceptTask(job)
    panelOpen.value = true
  } catch (e: unknown) {
    ElMessage.error(getErrorMessage(e, '扫描失败'))
  } finally {
    submittingLibraryId.value = null
  }
}

async function onRescrapePending(lib: Library) {
  if (scanningId.value) return
  submittingLibraryId.value = lib.id
  try {
    const job = await rescrapePendingLibrary(lib.id)
    acceptTask(job)
    panelOpen.value = true
  } catch (e: unknown) {
    ElMessage.error(getErrorMessage(e, '补刮失败'))
  } finally {
    submittingLibraryId.value = null
  }
}

async function onDelete(lib: Library) {
  try {
    await ElMessageBox.confirm(
      `确定删除媒体库「${lib.name}」？将移除该库的索引记录（不会删除磁盘上的媒体文件）。`,
      '删除媒体库',
      {
        type: 'warning',
        confirmButtonText: '删除',
        cancelButtonText: '取消',
        confirmButtonClass: 'el-button--danger',
      },
    )
  } catch {
    return
  }
  try {
    await deleteLibrary(lib.id)
    ElMessage.success('已删除')
    if (currentLibraryId.value === lib.id) currentLibraryId.value = null
    await refreshLibrary({ force: true, quiet: false })
  } catch (e: unknown) {
    ElMessage.error(getErrorMessage(e, '删除失败'))
  }
}

function onMoreCommand(cmd: string) {
  const lib = currentLibrary.value
  if (!lib) return
  if (cmd === 'delete') void onDelete(lib)
  if (cmd === 'scan') void onScan(lib)
  if (cmd === 'rescrape') void onRescrapePending(lib)
  if (cmd === 'tools') showTools.value = true
  if (cmd === 'sort') showLibraryOrder.value = true
}

function finishedTasksSignature(entries: typeof tasks.value, libraryId: number) {
  return entries
    .filter((task) => task.library_id === libraryId && !isActiveTask(task))
    .map((task) => `${task.job_id}:${task.status}:${task.processed}`)
    .join('|')
}

watch([tasks, libraryRevisions], ([nextTasks, nextRevisions], [prevTasks, prevRevisions]) => {
  const id = currentLibraryId.value
  if (!canLoad() || !librariesLoaded || id == null || document.visibilityState === 'hidden') return
  if (
    nextRevisions[String(id)] !== prevRevisions[String(id)] ||
    finishedTasksSignature(nextTasks, id) !== finishedTasksSignature(prevTasks, id)
  ) {
    void refreshLibrary({ force: true })
  }
})

function syncSelectionFromRoute() {
  const id = Number(queryString(route.query, 'library')) || null
  if (id != null) currentLibraryId.value = id
  const nextFilter = parseFilter(queryString(route.query, 'filter'))
  const nextTag = queryString(route.query, 'tag')
  const nextStudio = queryString(route.query, 'studio')
  const pageChanged = syncPageFromRoute()
  const filtersChanged =
    nextFilter !== filter.value || nextTag !== selectedTag.value || nextStudio !== selectedStudio.value
  filter.value = nextFilter
  selectedTag.value = nextTag
  selectedStudio.value = nextStudio
  return pageChanged || filtersChanged
}

watch(() => route.query, () => {
  if (!canLoad()) return
  const previousId = currentLibraryId.value
  const queryChanged = syncSelectionFromRoute()
  const libraryChanged = previousId !== currentLibraryId.value
  if (libraryChanged && !currentLibrary.value) {
    retryLibrary()
    return
  }
  if (queryChanged || libraryChanged) void loadMedia()
  if (libraryChanged) void loadContinueAndFacets()
})

watch(taskStreamConnected, () => {
  if (canLoad()) startSoftRefresh()
})

watch(progressChange, () => {
  if (!canLoad()) return
  void loadContinueAndFacets()
  if (filter.value === 'in_progress') void loadMedia(true)
})

function onLibraryOrderSaved(result: Library[]) {
  librariesRequest?.abort()
  libraries.value = result
}

function activate() {
  if (viewActive) return
  viewActive = true
  syncSelectionFromRoute()
  document.addEventListener('visibilitychange', onVisibilityChange)
  startSoftRefresh()
  void refreshLibrary({ force: true, quiet: librariesLoaded })
}

function deactivate() {
  if (!viewActive) return
  viewActive = false
  showFilters.value = false
  window.clearInterval(softRefreshTimer)
  document.removeEventListener('visibilitychange', onVisibilityChange)
  librariesRequest?.abort()
  mediaRequest?.abort()
  detailsRequest?.abort()
}

onMounted(activate)
onActivated(activate)
onDeactivated(deactivate)
onBeforeUnmount(deactivate)
onMounted(() => compactFilterViewport.addEventListener('change', onFilterViewportChange))
onBeforeUnmount(() => compactFilterViewport.removeEventListener('change', onFilterViewportChange))
</script>

<template>
  <div class="page library-page">
    <header class="page-header library-header">
      <h1 class="page-title">媒体库</h1>
      <el-button v-if="libraries.length" class="add-lib-btn" @click="showCreate = true">
        <AppIcon name="plus" :size="16" />添加媒体库
      </el-button>
    </header>

    <div v-if="libraries.length" class="library-switcher">
      <nav class="lib-tabs" aria-label="选择媒体库">
        <button
          v-for="lib in libraries"
          :key="lib.id"
          type="button"
          class="lib-tab"
          :aria-pressed="lib.id === currentLibraryId"
          :title="lib.name"
          @click="selectLibrary(lib.id)"
        >
          <AppIcon name="folder" :size="15" /><span class="name">{{ lib.name }}</span>
          <span class="count">{{ lib.media_count ?? 0 }}</span>
        </button>
      </nav>
      <el-dropdown v-if="currentLibrary" trigger="click" placement="bottom-end" @command="onMoreCommand">
        <el-button
          class="library-more"
          aria-label="媒体库管理"
          title="媒体库管理"
          :aria-busy="scanningId === currentLibrary.id"
        >
          <AppIcon name="dots" :size="18" />
        </el-button>
        <template #dropdown>
          <el-dropdown-menu>
            <el-dropdown-item class="library-menu-location" disabled :title="currentLibrary.path">
              <AppIcon name="folder" :size="15" /><span>{{ currentLibrary.path }}</span>
              <small>{{ currentLibrary.type }}</small>
            </el-dropdown-item>
            <el-dropdown-item divided :disabled="scanningId != null" command="scan">扫描目录</el-dropdown-item>
            <el-dropdown-item :disabled="scanningId != null" command="rescrape">补全未刮削影片</el-dropdown-item>
            <el-dropdown-item command="tools">扫描设置</el-dropdown-item>
            <el-dropdown-item v-if="libraries.length > 1" command="sort">排序媒体库</el-dropdown-item>
            <el-dropdown-item divided command="delete">
              <span class="danger-text">删除媒体库</span>
            </el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
    </div>

    <p v-if="currentLibrary?.watch_error" class="watcher-error" role="alert">{{ currentLibrary.watch_error }}</p>

    <ContinueWatchingBar
      v-if="showContinueBar"
      :items="continueItems"
      :hiding-id="hidingContinueId"
      @hide="hideContinueItem"
      @view-all="onFilterChange('in_progress')"
    />

    <div v-if="currentLibrary" class="library-controls">
      <div class="library-browse">
        <span v-if="!loading && !loadError" class="result-count">{{ resultCount }}</span>
        <el-button
          v-if="compactFilters"
          class="filter-toggle"
          :class="{ 'has-filters': filterCount > 0 }"
          aria-haspopup="dialog"
          :aria-expanded="showFilters"
          aria-controls="library-filter-options"
          @click="showFilters = true"
        >
          <AppIcon name="settings" :size="15" />
          筛选与排序<span v-if="filterCount" class="filter-count" aria-hidden="true">{{ filterCount }}</span>
        </el-button>
      </div>
      <LibraryFilterControls
        v-if="!compactFilters"
        class="inline-filter-controls"
        v-bind="filterControlProps"
        v-on="filterControlEvents"
      />
      <template v-else>
        <div v-if="filterCount" class="filter-summary">
          <ul class="active-filters" role="list" aria-label="已选筛选条件">
            <li v-for="(label, index) in activeFilters" :key="index" :title="label">{{ label }}</li>
          </ul>
          <button type="button" class="clear-filters" @click="clearFilters">清除筛选</button>
        </div>
        <el-drawer
          id="library-filter-options"
          v-model="showFilters"
          class="library-filter-drawer"
          title="筛选与排序"
          direction="btt"
          size="auto"
          :lock-scroll="false"
          append-to-body
          @keydown.esc.capture="onFilterDrawerEscape"
        >
          <LibraryFilterControls stacked v-bind="filterControlProps" v-on="filterControlEvents" />
          <template #footer>
            <div class="filter-drawer-actions">
              <el-button v-if="filterCount" @click="clearFilters">清除筛选</el-button>
              <el-button type="primary" @click="showFilters = false">完成</el-button>
            </div>
          </template>
        </el-drawer>
      </template>
    </div>

    <LibraryToolsDialog v-model="showTools" :library="currentLibrary" @saved="refreshLibrary()" />
    <el-dialog v-model="showLibraryOrder" title="媒体库排序" width="min(560px, 94vw)">
      <LibraryOrderList v-if="showLibraryOrder" @saved="onLibraryOrderSaved" />
    </el-dialog>
    <section aria-label="影片列表" :aria-busy="loadingLibraries || loading">
      <ListStatus
        v-if="loadError"
        :title="librariesError ? '无法加载媒体库' : '无法加载影片'"
        :hint="loadError"
        :compact="items.length > 0"
        error
      >
        <el-button @click="retryLibrary">重新加载</el-button>
      </ListStatus>
      <MediaGrid v-if="items.length" :items="items" @refreshed="onItemRefreshed" />
      <SkeletonGrid v-else-if="(loadingLibraries || loading) && !loadError" />
      <template v-else-if="!loadError">
        <ListStatus v-if="!currentLibrary" title="还没有媒体库" hint="添加媒体目录后即可扫描影片。">
          <el-button type="primary" @click="showCreate = true">添加媒体库</el-button>
        </ListStatus>
        <ListStatus v-else-if="total && page > 1" title="这一页没有影片">
          <el-button @click="onPageChange(1)">返回第一页</el-button>
        </ListStatus>
        <ListStatus v-else-if="filterCount" title="没有符合筛选条件的影片">
          <el-button v-if="!compactFilters" @click="clearFilters">清除筛选</el-button>
        </ListStatus>
        <ListStatus v-else title="这里还没有影片" hint="扫描当前目录，导入本地视频和 STRM 直链。">
          <el-button :loading="scanningId === currentLibrary.id" :disabled="scanningId !== null" @click="onScan(currentLibrary)">
            扫描目录
          </el-button>
        </ListStatus>
      </template>
      <AppPagination :total="total" :page="page" :page-size="PAGE_SIZE" @update:page="onPageChange" />
    </section>

    <el-dialog
      v-model="showCreate"
      title="添加媒体库"
      class="create-lib-dialog"
      width="min(460px, 92vw)"
    >
      <p class="dialog-intro">连接一个媒体目录，开始整理你的收藏。</p>
      <el-form label-position="top">
        <el-form-item label="媒体库名称"
          ><el-input v-model="form.name" placeholder="为这个媒体库起个名字"
        /></el-form-item>
        <el-form-item label="媒体目录"
          ><div class="path-row">
            <el-input v-model="form.path" placeholder="local 或 strm" clearable /><el-button
              @click="showPathPicker = true"
              ><AppIcon name="folder" :size="16" />浏览</el-button
            >
          </div>
          <div class="muted tip">
            相对媒体根目录的路径可以浏览选择，绝对路径请手动填写。
          </div></el-form-item
        >
        <el-form-item label="媒体类型"
          ><el-select v-model="form.type" style="width: 100%"
            ><el-option label="混合媒体" value="mixed" /><el-option
              label="本地视频"
              value="local" /><el-option label="STRM 直链" value="strm" /></el-select
        ></el-form-item>
        <p class="muted tip">创建后将自动监听目录变更。需要全量检查时，可以手动扫描。</p>
      </el-form>
      <template #footer
        ><el-button @click="showCreate = false">取消</el-button
        ><el-button type="primary" @click="onCreate">创建媒体库</el-button></template
      >
    </el-dialog>
    <DirectoryPickerDialog
      v-model="showPathPicker"
      :initial-path="form.path"
      @select="onPathPicked"
    />
  </div>
</template>
<style scoped>
.watcher-error {
  padding: 12px 16px;
  margin: 0 0 18px;
  border: 1px solid var(--danger);
  border-radius: 8px;
  background: var(--danger-soft);
  color: var(--danger);
  font-size: 12px;
  line-height: 1.7;
}
.library-header {
  align-items: center;
  margin-bottom: 10px;
}
.add-lib-btn {
  flex-shrink: 0;
}
.library-switcher {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 12px;
  margin-bottom: 14px;
  border-bottom: 1px solid var(--border-subtle);
}
.lib-tabs {
  display: flex;
  gap: 22px;
  overflow-x: auto;
  scrollbar-width: thin;
}
.lib-tab {
  display: flex;
  flex-shrink: 0;
  align-items: center;
  gap: 8px;
  min-height: 44px;
  padding: 0 2px;
  border: 0;
  border-bottom: 2px solid transparent;
  background: none;
  color: var(--muted);
  white-space: nowrap;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition:
    color var(--dur-1) var(--ease-out),
    border-color var(--dur-1) var(--ease-out);
}
.lib-tab:focus-visible {
  outline-offset: -3px;
}
.lib-tab:hover,
.lib-tab[aria-pressed='true'] {
  color: var(--text);
}
.lib-tab[aria-pressed='true'] {
  border-bottom-color: var(--accent);
  font-weight: 600;
}
.lib-tab[aria-pressed='true'] > .app-icon {
  color: var(--accent);
}
.lib-tab .name {
  max-width: 150px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.count {
  padding: 1px 6px;
  background: var(--panel-hover);
  color: var(--faint);
  border-radius: var(--radius-full);
  font-size: 10px;
  font-variant-numeric: tabular-nums;
  transition:
    background-color var(--dur-1) var(--ease-out),
    color var(--dur-1) var(--ease-out);
}
.lib-tab[aria-pressed='true'] .count {
  background: var(--accent-soft);
  color: var(--accent);
}
.library-more.el-button {
  width: 44px;
  min-height: 44px;
  padding: 0;
  border-color: transparent;
  background: transparent;
}
.library-more.el-button:hover,
.library-more.el-button:focus-visible {
  border-color: var(--border);
  background: var(--bg-elevated);
}
.library-menu-location {
  max-width: min(75vw, 320px);
  gap: 8px;
}
.library-menu-location .app-icon,
.library-menu-location small {
  flex-shrink: 0;
}
.library-menu-location span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: var(--font-mono);
}
.library-menu-location small {
  margin-left: auto;
  font-size: 10px;
  text-transform: uppercase;
}
.library-controls {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px 14px;
  margin-bottom: 22px;
  padding: 8px 12px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-elevated);
  box-shadow: var(--shadow-sm);
}
.library-browse {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-right: 12px;
  border-right: 1px solid var(--border-subtle);
}
.result-count {
  color: var(--text-soft);
  font-size: var(--text-xs);
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.inline-filter-controls {
  flex: 1;
}
.filter-toggle.el-button {
  margin-left: auto;
  min-height: 44px;
  padding: 0 12px;
}
.filter-toggle.has-filters {
  border-color: var(--accent-line);
  color: var(--accent);
}
.filter-count {
  padding: 1px 5px;
  border-radius: var(--radius-xs);
  background: var(--accent-soft);
  font-variant-numeric: tabular-nums;
}
.filter-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
}
.active-filters {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  min-width: 0;
  padding: 0;
  margin: 0;
  list-style: none;
}
.active-filters li {
  max-width: 100%;
  padding: 3px 8px;
  border: 1px solid var(--accent-line);
  border-radius: var(--radius-xs);
  background: var(--accent-soft);
  color: var(--accent);
  font-size: var(--text-xs);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.clear-filters {
  flex-shrink: 0;
  min-height: 44px;
  padding: 0 8px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--muted);
  font-size: var(--text-xs);
  cursor: pointer;
}
.clear-filters:hover {
  color: var(--accent);
  background: var(--accent-soft);
}
/* Tie scroll locking to the visible drawer when the viewport changes. */
:global(html:has(.library-filter-drawer.open)) {
  overflow: hidden;
}
:global(.library-filter-drawer.el-drawer) {
  --el-drawer-padding-primary: 16px;
  width: min(100%, 560px);
  max-height: 100dvh;
  margin-inline: auto;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg) var(--radius-lg) 0 0;
  background: var(--bg-elevated);
}
:global(.library-filter-drawer .el-drawer__header) {
  margin-bottom: 0;
  padding-bottom: 8px;
  color: var(--text);
  font-weight: 600;
}
:global(.library-filter-drawer .el-drawer__close-btn) {
  min-width: 44px;
  min-height: 44px;
}
:global(.library-filter-drawer .el-drawer__body) {
  padding-top: 4px;
  overscroll-behavior-y: contain;
}
:global(.library-filter-drawer .el-drawer__footer) {
  border-top: 1px solid var(--border-subtle);
  padding-bottom: max(16px, env(safe-area-inset-bottom));
}
.filter-drawer-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
.filter-drawer-actions .el-button {
  min-height: 44px;
  min-width: 76px;
  margin: 0;
}
.danger-text {
  color: var(--danger);
}
.dialog-intro {
  margin: 0 0 22px;
  font-size: 12px;
  color: var(--muted);
}
.path-row {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
}
.path-row .el-input {
  flex: 1;
  min-width: 0;
}
.tip {
  font-size: 11px;
  line-height: 1.7;
  margin: 6px 0 0;
}
@media (max-width: 860px) {
  .library-controls {
    display: grid;
    gap: 4px;
    margin-bottom: 14px;
    padding: 0;
    border: 0;
    border-radius: 0;
    background: transparent;
    box-shadow: none;
  }
  .library-browse {
    padding-right: 0;
    border-right: 0;
  }
}
@media (max-width: 640px) {
  .library-page {
    padding-top: 14px;
  }
  .library-header {
    margin-bottom: 6px;
  }
  .library-switcher {
    gap: 6px;
    margin-bottom: 10px;
  }
  .lib-tabs {
    gap: 12px;
  }
  .lib-tab {
    padding-inline: 1px;
    gap: 5px;
  }
  .add-lib-btn {
    min-height: 44px;
    padding-inline: 10px;
  }
}
@media (max-width: 640px) and (max-height: 620px) {
  .library-page {
    padding-top: 8px;
  }
  .library-controls {
    margin-bottom: 8px;
  }
}
</style>
