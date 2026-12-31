<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import AppIcon from '@/components/AppIcon.vue'
import AppPagination from '@/components/AppPagination.vue'
import FileActionDialog from '@/components/FileActionDialog.vue'
import FilePreviewDialog from '@/components/FilePreviewDialog.vue'
import FileTransfer from '@/components/FileTransfer.vue'
import { browseFiles, childPath, downloadFile, indexFiles, parentPath, previewKind, type Directory, type FileEntry } from '@/api/files'
import { getErrorMessage } from '@/utils/errors'
import { formatFileSize } from '@/utils/format'
import { useTasks } from '@/composables/useTasks'

const router = useRouter()
const route = useRoute()
const { libraryRevisions, acceptTask, panelOpen } = useTasks()
const path = computed(() => typeof route.query.path === 'string' ? route.query.path : '')
const data = shallowRef<Directory>()
const loading = ref(false)
const error = ref('')
const indexing = ref(false)
const transfer = ref<InstanceType<typeof FileTransfer>>()
const dragDepth = ref(0)
const trail = ref<HTMLElement>()
const query = ref('')
const filter = ref('all')
const page = ref(1)
const pageSize = 50
const order = ref<'name' | 'size' | 'modified'>('name')
const reverse = ref(false)
const chosen = ref<string[]>([])
const action = ref<'create' | 'move' | 'rename' | 'delete'>()
const operands = shallowRef<FileEntry[]>([])
const properties = ref<FileEntry>()
const preview = shallowRef<{ entries: FileEntry[]; start: number }>()
const collator = new Intl.Collator('zh-CN', { numeric: true, sensitivity: 'base' })
const dates = new Intl.DateTimeFormat('zh-CN', {
  year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false,
})
const types = { folder: '文件夹', video: '视频', strm: 'STRM', subtitle: '字幕', image: '图片', text: '文本', file: '其他文件' }
const icons = { folder: 'folder', video: 'film', strm: 'external', subtitle: 'captions', image: 'image', text: 'file', file: 'file' }
const sortNames = { name: '名称', size: '大小', modified: '修改时间' }
const crumbs = computed(() => path.value ? path.value.split('/').map((name, i, parts) => ({
  name, path: parts.slice(0, i + 1).join('/'),
})) : [])
const entries = computed(() => data.value?.entries || [])
const shortcuts = computed(() => data.value?.libraries || [])
const currentLibrary = computed(() => shortcuts.value.find(lib => lib.path === path.value))
const currentRevision = computed(() => libraryRevisions.value[String(currentLibrary.value?.id)])
const ready = computed(() => data.value?.path === path.value && !error.value && !loading.value)
const totals = computed(() => {
  const folders = entries.value.filter(e => e.kind === 'folder').length
  const bytes = entries.value.reduce((n, e) => n + (e.size || 0), 0)
  const files = entries.value.length - folders
  return folders + ' 个文件夹 · ' + files + ' 个文件' + (files ? ' · ' + formatFileSize(bytes) : '')
})

function status(entry: FileEntry) {
  if (entry.kind === 'folder') {
    const child = childPath(path.value, entry.name)
    return shortcuts.value.find(lib => lib.path === child)?.name || (entry.protected ? '包含媒体库' : '')
  }
  if (entry.media_id) return '已入库'
  if (entry.scannable) return currentLibrary.value ? '未入库' : '不在扫描范围'
  return ''
}

function canIndex(entry: FileEntry) {
  return !!currentLibrary.value && entry.scannable && !entry.media_id
}
async function index(items: FileEntry[]) {
  if (!currentLibrary.value || indexing.value || !items.every(canIndex)) return
  indexing.value = true
  try {
    const job = await indexFiles(currentLibrary.value.id, items.map(e => e.name))
    acceptTask(job)
    chosen.value = []
    panelOpen.value = true
  } catch (e) {
    ElMessage.error(getErrorMessage(e, '无法提交扫描任务'))
  } finally {
    indexing.value = false
  }
}

const filtered = computed(() => {
  const needle = query.value.trim().toLocaleLowerCase()
  const result = entries.value.filter(entry => {
    if (needle && !entry.name.toLocaleLowerCase().includes(needle)) return false
    if (filter.value === 'indexed') return !!entry.media_id
    if (filter.value === 'unindexed') return entry.scannable && !entry.media_id
    return filter.value === 'all' || filter.value === entry.kind
  })
  return result.sort((a, b) => {
    const folder = Number(b.kind === 'folder') - Number(a.kind === 'folder')
    if (folder) return folder
    const key = order.value
    const diff = key === 'name' ? 0 : (a[key] ?? 0) - (b[key] ?? 0)
    return (reverse.value ? -1 : 1) * (diff || collator.compare(a.name, b.name))
  })
})
const rows = computed(() => filtered.value.slice((page.value - 1) * pageSize, page.value * pageSize))
const selectable = computed(() => rows.value.filter(e => !e.protected))
const selection = computed(() => selectable.value.filter(e => chosen.value.includes(e.name)))
const allSelected = computed(() => !!selectable.value.length && selection.value.length === selectable.value.length)
function toggleAll() {
  chosen.value = allSelected.value ? [] : selectable.value.map(e => e.name)
}
function sort(key: keyof typeof sortNames) {
  reverse.value = order.value === key ? !reverse.value : key !== 'name'
  order.value = key
}
function navigate(location: string) {
  if (path.value === location) return void load()
  void router.push({ name: 'files', query: { path: location || undefined } })
}

let request: AbortController | undefined
async function load() {
  request?.abort()
  const controller = request = new AbortController()
  loading.value = true
  error.value = ''
  try {
    const result = await browseFiles(path.value, controller.signal)
    if (controller.signal.aborted) return
    const before = new Map(selection.value.map(entry => [entry.name, entry.version]))
    data.value = result
    chosen.value = selectable.value.filter(e => before.get(e.name) === e.version).map(e => e.name)
    page.value = Math.min(page.value, Math.max(1, Math.ceil(filtered.value.length / pageSize)))
  } catch (e) {
    if (!controller.signal.aborted) error.value = getErrorMessage(e, '无法打开目录')
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}

function show(op: NonNullable<typeof action.value>, items: FileEntry[] = []) {
  operands.value = items
  action.value = op
}
function saved() {
  chosen.value = []
  void load()
}
function detail(entry: FileEntry) {
  if (entry.media_id) void router.push({ name: 'detail', params: { id: entry.media_id } })
}
function open(entry: FileEntry) {
  if (entry.kind === 'folder') return navigate(childPath(path.value, entry.name))
  const kind = previewKind(entry)
  if (kind) {
    // Keep the selection stable even if a background scan refreshes the list.
    const group = filtered.value.filter(e => previewKind(e) === kind)
    const start = group.indexOf(entry)
    if (start < 0) return ElMessage.warning('目录已更新，请重新选择文件')
    preview.value = { entries: group, start }
  } else if (entry.media_id) detail(entry)
  else properties.value = entry
}
async function download(entry: FileEntry) {
  try { await downloadFile(path.value, entry) }
  catch (e) { ElMessage.error(getErrorMessage(e, '下载失败')) }
}
function onDrop(event: DragEvent) {
  dragDepth.value = 0
  if (ready.value && !action.value) transfer.value?.drop(event.dataTransfer)
}
function changePage(p: number) {
  page.value = p
  window.scrollTo({ top: 0 })
}

watch([query, filter, order, reverse], () => {
  page.value = 1
  chosen.value = []
})
watch(page, () => { chosen.value = [] })
watch([trail, path], () => {
  if (trail.value) trail.value.scrollLeft = trail.value.scrollWidth
}, { flush: 'post' })
watch(path, () => {
  if (route.name !== 'files') return
  query.value = ''
  filter.value = 'all'
  chosen.value = []
  page.value = 1
  properties.value = undefined
  preview.value = undefined
  action.value = undefined
  data.value = undefined
  void load()
}, { immediate: true })
let refreshTimer: number | undefined
watch(currentRevision, (next, prev) => {
  if (next === prev || next == null || !ready.value) return
  window.clearTimeout(refreshTimer)
  refreshTimer = window.setTimeout(load, 650)
})
onBeforeUnmount(() => {
  request?.abort()
  window.clearTimeout(refreshTimer)
})
</script>

<template>
  <div class="page files-page" @dragover.prevent @drop.prevent="onDrop"
    @dragenter.prevent="($event.dataTransfer?.types.includes('Files')) && dragDepth++"
    @dragleave="dragDepth = Math.max(0, dragDepth - 1)">
    <header class="page-header">
      <div>
        <h1 class="page-title">文件管理</h1>
        <p class="page-description">{{ data ? totals : loading ? '正在读取目录…' : '媒体目录' }}</p>
      </div>
      <div class="actions">
        <el-button :disabled="!ready" aria-label="新建文件夹" @click="show('create')">
          <AppIcon name="folderPlus" :size="19" /><span class="new-label">新建文件夹</span>
        </el-button>
        <el-button type="primary" :disabled="!ready" @click="transfer?.choose()"><AppIcon name="upload" :size="18" />上传</el-button>
      </div>
    </header>

    <FileTransfer ref="transfer" :path="path" @completed="p => p === path && load()" />

    <div class="workspace">
      <nav class="places" aria-label="快速访问">
        <button type="button" :class="{ here: !path }" @click="navigate('')"><AppIcon name="server" :size="19" /><span>媒体目录</span></button>
        <template v-if="shortcuts.length">
          <h2>媒体库</h2>
          <button v-for="lib in shortcuts" :key="lib.id" type="button" :title="'/' + lib.path" :class="{ here: lib.path === path }" @click="navigate(lib.path)">
            <AppIcon name="folder" :size="19" /><span>{{ lib.name }}</span>
          </button>
        </template>
      </nav>
      <div class="browser">
        <div class="toolbar">
          <nav class="breadcrumbs" aria-label="当前目录">
            <button type="button" aria-label="返回上级目录" title="返回上级目录" :disabled="!path" @click="navigate(parentPath(path))"><AppIcon name="back" :size="18" /></button>
            <div ref="trail" class="trail">
              <button type="button" @click="navigate('')">媒体目录</button>
              <template v-for="part in crumbs" :key="part.path">
                <AppIcon name="chevron" :size="14" />
                <button type="button" :title="part.name" @click="navigate(part.path)">{{ part.name }}</button>
              </template>
            </div>
            <button type="button" title="刷新" aria-label="刷新目录" :disabled="loading" @click="load"><AppIcon name="refresh" :size="17" /></button>
          </nav>
          <div v-if="selection.length" class="batch">
            <button type="button" title="取消选择" aria-label="取消选择" @click="chosen = []"><AppIcon name="close" :size="17" /></button>
            <strong>已选 {{ selection.length }} 项</strong>
            <button v-if="selection.every(canIndex)" type="button" :disabled="indexing" @click="index(selection)">入库</button>
            <button type="button" @click="show('move', selection)"><AppIcon name="move" :size="17" />移动</button>
            <button type="button" class="danger" @click="show('delete', selection)"><AppIcon name="trash" :size="17" />删除</button>
          </div>
          <div v-else class="filters">
            <label class="search-box"><AppIcon name="search" :size="17" /><input v-model="query" type="search" placeholder="搜索当前目录" aria-label="搜索当前目录" /></label>
            <label class="filter">
              <select v-model="filter" aria-label="筛选文件">
                <option value="all">全部类型</option>
                <option value="indexed">已入库</option>
                <option value="unindexed">未入库</option>
                <option v-for="(label, key) in types" :key="key" :value="key">{{ label }}</option>
              </select>
              <AppIcon name="down" :size="15" />
            </label>
            <el-dropdown trigger="click" @command="sort">
              <button type="button" class="sort-mobile" aria-label="排序"><AppIcon :name="reverse ? 'sort' : 'sortUp'" :size="19" /></button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item v-for="(label, key) in sortNames" :key="key" :command="key">{{ label }} {{ order === key ? (reverse ? '↓' : '↑') : '' }}</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </div>
        </div>
        <div v-if="error" class="empty" role="alert">
          <AppIcon name="info" :size="30" /><h2>{{ error }}</h2>
          <el-button @click="load">重新加载</el-button>
        </div>
        <div v-else-if="!data" class="empty" role="status">正在读取目录…</div>
        <div v-else-if="!filtered.length" class="empty">
          <AppIcon :name="entries.length ? 'search' : 'folder'" :size="42" />
          <h2>{{ entries.length ? '没有匹配的文件' : '当前目录为空' }}</h2>
          <el-button v-if="entries.length" @click="query = ''; filter = 'all'">清除筛选</el-button>
          <p v-else>拖入文件上传，或新建文件夹</p>
        </div>
        <template v-else>
          <div class="grid head">
            <label class="check"><input type="checkbox" :checked="allSelected" :disabled="!selectable.length"
              :indeterminate="!!selection.length && !allSelected" aria-label="全选本页" @change="toggleAll" /></label>
            <button v-for="(label, key) in sortNames" :key="key" type="button" :class="key" @click="sort(key)">
              {{ label }}<AppIcon v-if="order === key" :class="{ asc: !reverse }" name="down" :size="14" />
            </button>
            <span class="state">入库状态</span><span class="ops">操作</span>
          </div>
          <div v-for="entry in rows" :key="entry.name" class="grid row" :class="{ selected: chosen.includes(entry.name) }">
            <label v-if="!entry.protected" class="check">
              <input v-model="chosen" type="checkbox" :value="entry.name" :aria-label="'选择 ' + entry.name" />
            </label>
            <span v-else class="check" title="已配置的媒体库目录" aria-label="受保护目录"><AppIcon name="lock" :size="14" /></span>
            <button type="button" class="entry" :title="previewKind(entry) ? '预览 ' + entry.name : entry.name" @click="open(entry)">
              <span class="glyph" :class="entry.kind"><AppIcon :name="icons[entry.kind]" :size="21" /></span>
              <span class="entry-text">
                <span class="filename">{{ entry.name }}</span>
                <span class="compact-info">
                  {{ formatFileSize(entry.size) || '文件夹' }} · {{ dates.format(entry.modified).split(' ')[0] }}
                  <span v-if="status(entry)"> · {{ status(entry) }}</span>
                </span>
              </span>
            </button>
            <span class="size">{{ formatFileSize(entry.size) || '—' }}</span>
            <span class="modified">{{ dates.format(entry.modified) }}</span>
            <span class="state" :class="{ indexed: entry.media_id || entry.protected, pending: entry.scannable && !entry.media_id && currentLibrary }" :title="status(entry)">
              {{ status(entry) || '—' }}
            </span>
            <div class="ops">
              <button v-if="entry.kind !== 'folder'" type="button" class="quick-download" title="下载" :aria-label="'下载 ' + entry.name" @click="download(entry)"><AppIcon name="download" :size="17" /></button>
              <el-dropdown trigger="click" placement="bottom-end" popper-class="file-actions">
                <button type="button" class="more" :aria-label="'更多操作 ' + entry.name" title="更多操作"><AppIcon name="dots" :size="20" /></button>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item v-if="previewKind(entry)" @click="open(entry)"><AppIcon :name="previewKind(entry) === 'video' ? 'play' : 'search'" :size="17" />预览</el-dropdown-item>
                    <el-dropdown-item v-if="entry.media_id" @click="detail(entry)"><AppIcon name="film" :size="17" />影片详情</el-dropdown-item>
                    <el-dropdown-item v-if="canIndex(entry)" :disabled="indexing" @click="index([entry])"><AppIcon name="plus" :size="17" />加入媒体库</el-dropdown-item>
                    <el-dropdown-item v-if="entry.kind !== 'folder'" @click="download(entry)"><AppIcon name="download" :size="17" />下载</el-dropdown-item>
                    <el-dropdown-item @click="properties = entry"><AppIcon name="info" :size="17" />详细信息</el-dropdown-item>
                    <template v-if="!entry.protected">
                      <el-dropdown-item @click="show('rename', [entry])"><AppIcon name="edit" :size="17" />重命名</el-dropdown-item>
                      <el-dropdown-item @click="show('move', [entry])"><AppIcon name="move" :size="17" />移动到</el-dropdown-item>
                      <el-dropdown-item divided @click="show('delete', [entry])"><span class="danger"><AppIcon name="trash" :size="17" />删除</span></el-dropdown-item>
                    </template>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
            </div>
          </div>
        </template>
        <footer v-if="data" class="foot">
          <span>{{ filtered.length }} 项{{ data.skipped ? ' · 已略过 ' + data.skipped + ' 个隐藏、特殊或不可读项目' : '' }}</span>
          <span v-if="!currentLibrary">当前目录不参与媒体库扫描</span>
          <span v-else>仅扫描该库根目录</span>
        </footer>
      </div>
    </div>
    <AppPagination :page="page" :page-size="pageSize" :total="filtered.length" @update:page="changePage" />

    <FilePreviewDialog v-if="preview" :path="path" :entries="preview.entries" :start="preview.start"
      @close="preview = undefined" @download="download" @detail="detail" />
    <FileActionDialog v-if="action" :action="action" :path="path" :entries="operands" @close="action = undefined" @saved="saved" />
    <el-dialog :model-value="!!properties" title="详细信息" width="min(420px, 92vw)" append-to-body align-center @close="properties = undefined">
      <dl v-if="properties">
        <dt>名称</dt><dd>{{ properties.name }}</dd>
        <dt>位置</dt><dd>媒体目录 / {{ path }}</dd>
        <dt>类型</dt><dd>{{ types[properties.kind] }}</dd>
        <template v-if="properties.size !== null"><dt>大小</dt><dd>{{ formatFileSize(properties.size) }}</dd></template>
        <dt>修改时间</dt><dd>{{ dates.format(properties.modified) }}</dd>
        <template v-if="status(properties)"><dt>媒体库</dt><dd>{{ status(properties) }}</dd></template>
      </dl>
      <template #footer>
        <el-button v-if="properties && properties.kind !== 'folder'" type="primary" @click="download(properties)">下载</el-button>
      </template>
    </el-dialog>
    <div v-if="dragDepth && ready" class="drop-hint"><AppIcon name="upload" :size="36" />松开上传到 /{{ path }}</div>
  </div>
</template>

<style scoped>
.files-page { max-width: 1520px; min-height: calc(100dvh - var(--topbar-height)) }
.page-description, .row, .foot { font-variant-numeric: tabular-nums }
.actions, .entry, .toolbar, .breadcrumbs, .filters, .batch, .ops, .trail, .foot, .danger { display: flex; align-items: center }
.actions, .filters, .danger { gap: 10px }
.workspace { display: grid; grid-template-columns: clamp(168px, 15vw, 224px) minmax(0, 1fr); gap: clamp(18px, 2vw, 32px); align-items: start }
.workspace :where(button, select, input) { font: inherit; color: inherit }
.workspace :where(button, select) { cursor: pointer; min-height: 44px }
.workspace :where(button:not(.el-button)) { border: none; background: none; padding: 0; display: inline-flex; align-items: center; justify-content: center; gap: 7px }
.workspace button:disabled { opacity: .35; cursor: default }
.workspace button:hover:enabled:not(.danger, .here, .entry, .el-button) { color: var(--text) }
.workspace button:focus-visible { outline-offset: -2px; border-radius: 8px }
:global(.file-actions .el-dropdown-menu__item) { min-height: 44px; gap: 10px; min-width: 148px }
.places { display: grid; gap: 4px; padding-top: 5px; min-width: 0; grid-template-columns: 100% }
.places h2 { color: var(--muted); font-size: 12px; font-weight: 500; margin: 20px 0 6px 14px }
.places button { justify-content: flex-start; color: var(--text-soft); padding: 0 14px; border-radius: 12px; font-size: 14px; gap: 12px }
.places button:hover { background: var(--panel) }
.places button.here { background: var(--accent-soft); color: var(--accent); font-weight: 600 }
.places span, .filename, .compact-info, .state, .trail button { white-space: nowrap; overflow: hidden; text-overflow: ellipsis }
.browser { border: 1px solid var(--border-subtle); border-radius: var(--radius-xl); background: var(--bg-elevated); min-width: 0; overflow: hidden }
.toolbar { justify-content: space-between; padding: 14px 18px 14px 10px; gap: 14px; border-bottom: 1px solid var(--border-subtle) }
.breadcrumbs { min-width: 0; color: var(--muted); font-weight: 600; font-size: 14px }
.breadcrumbs > button, .sort-mobile, .ops button, .batch button { min-width: 44px; border-radius: 12px; flex-shrink: 0 }
.breadcrumbs > button:hover:enabled, .sort-mobile:hover, .ops button:hover, .batch button:hover { background: var(--panel-hover) }
.trail { gap: 2px; min-width: 0; overflow: auto; scrollbar-width: none }
.trail button { display: block; min-width: 0; max-width: 170px; flex-shrink: 0; padding: 0 5px }
.trail button:last-child { color: var(--text) }
.filters { flex-shrink: 0; font-size: 13px }
.search-box, .filter { display: flex; align-items: center; background: var(--panel); color: var(--muted); border-radius: 12px; min-width: 0; min-height: 44px; position: relative }
.search-box { padding-inline: 13px; gap: 9px; width: clamp(165px, 16vw, 240px) }
.search-box:focus-within, .filter:focus-within { box-shadow: inset 0 0 0 2px var(--accent) }
.search-box input, select { border: none; outline: none; background: transparent; color: var(--text); width: 100%; min-width: 0; min-height: 44px; padding: 0 }
.search-box input::placeholder { color: var(--muted) }
select { appearance: none; padding-inline: 13px 34px }
option { background: var(--panel) }
.filter .app-icon { position: absolute; right: 12px; pointer-events: none }
.filters :deep(.el-dropdown) { display: none }
.batch { font-size: 13px; gap: 6px; flex-shrink: 0; color: var(--text-soft) }
.batch strong { color: var(--accent); margin-right: 10px }
.batch button { padding: 0 10px }
.danger { color: var(--danger) }
.grid {
  display: grid; grid-template-columns: 48px minmax(0, 1fr) 11% minmax(155px, 17%) minmax(105px, 13%) 92px;
  align-items: center; padding: 0 12px 0 4px; gap: 0 6px;
}
.head { font-size: 12px; color: var(--muted); background: color-mix(in srgb, var(--panel) 60%, transparent); min-height: 48px }
.head button { justify-content: flex-start; width: fit-content }
.head .asc { transform: rotate(180deg) }
.row { min-height: 64px; font-size: 13px; color: var(--muted); border-top: 1px solid var(--border-subtle); transition: background-color var(--dur-1) }
.row:hover { background: color-mix(in srgb, var(--panel) 70%, transparent) }
.row.selected { background: var(--accent-soft) }
.check { display: grid; place-items: center; min-height: 44px; color: var(--faint) }
label.check, .check input { cursor: pointer }
.check input { accent-color: var(--accent); width: 16px; height: 16px; margin: 0 }
.entry { justify-content: flex-start; text-align: left; min-width: 0; gap: 13px; color: var(--text); padding: 7px 8px 7px 0 }
.glyph { display: grid; place-items: center; border-radius: 10px; flex-shrink: 0; width: 38px; height: 38px; background: var(--panel-hover); color: var(--text-soft) }
.glyph.folder { background: var(--accent-soft); color: var(--accent) }
.glyph.folder :deep(svg) { fill: var(--accent-soft) }
.glyph.video { background: color-mix(in srgb, #829cf6 14%, transparent); color: color-mix(in srgb, #829cf6 72%, var(--text)) }
.glyph.subtitle { background: color-mix(in srgb, var(--warning) 12%, transparent); color: var(--warning) }
.glyph.strm, .glyph.image { color: color-mix(in srgb, #b59ce6 70%, var(--text)) }
.entry-text { min-width: 0 }
.filename { display: block; font-size: 14px; font-weight: 500 }
.entry:hover .filename { color: var(--accent) }
.compact-info { display: none }
.state { font-size: 12px }
.indexed { color: var(--accent) }
.pending { color: var(--warning) }
.ops { justify-content: flex-end }
.head .ops { padding-right: 10px }
.ops .more { color: var(--muted) }
.ops .more .app-icon { stroke-width: 3 }
.foot { color: var(--muted); justify-content: space-between; gap: 8px; padding: 15px 20px; font-size: 12px; flex-wrap: wrap; border-top: 1px solid var(--border-subtle) }
.empty { display: flex; flex-direction: column; align-items: center; justify-content: center; min-height: 300px; padding: 30px; text-align: center; color: var(--muted); font-size: 14px; gap: 10px }
.empty h2 { font-size: 17px; color: var(--text); margin: 6px 0 0; font-weight: 500 }
.empty p { margin: 0 }
dl { display: grid; grid-template-columns: 82px minmax(0, 1fr); gap: 14px 0; margin: 0; text-align: left }
dd { overflow-wrap: anywhere; margin: 0; color: var(--text) }
dt { color: var(--muted) }
.drop-hint {
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 18px;
  color: var(--accent); font-size: 18px; background: color-mix(in srgb, var(--bg) 90%, transparent); z-index: var(--z-overlay);
  position: fixed; inset: 22px; border: 2px dashed var(--accent); border-radius: 24px; pointer-events: none;
}
@media (max-width: 1080px) {
  .workspace { grid-template-columns: minmax(0, 1fr); gap: 16px }
  .places { display: flex; overflow: auto; padding: 0; scrollbar-width: none }
  .places h2 { display: none }
  .places button { flex-shrink: 0; max-width: 210px }
  .places button:first-child { margin-right: 6px }
}
@media (max-width: 800px) {
  .grid { grid-template-columns: 44px minmax(0, 1fr) 14% 145px 105px 44px; gap: 0 2px; padding: 0 6px 0 0 }
  .quick-download { display: none }
  .row { font-size: 12px }
  .entry { gap: 9px }
  .toolbar { align-items: stretch; flex-direction: column; padding: 5px 12px 12px; gap: 5px }
  .breadcrumbs { margin: 0 -6px }
  .trail { flex: 1; justify-content: flex-start }
  .batch strong, .search-box { flex: 1 }
}
@media (max-width: 680px) {
  .files-page { padding-top: 16px; padding-inline: 14px }
  .page-header { align-items: center; margin: 0 4px 18px }
  .page-title { font-size: 25px }
  .page-description { font-size: 11px; margin-top: 5px }
  .actions { gap: 6px }
  .actions .el-button.el-button { padding-inline: 14px }
  .actions .el-button:first-child { padding: 0; width: 44px }
  .new-label { display: none }
  .places button { font-size: 13px; padding: 0 12px; gap: 7px }
  .workspace { gap: 12px }
  .browser { border-radius: 16px }
  .grid { grid-template-columns: 44px minmax(0, 1fr) 44px; gap: 0; padding-right: 4px }
  .grid .size, .grid .modified, .state, .head .app-icon { display: none }
  .head .ops { padding: 0; justify-content: center }
  .head { min-height: 44px }
  .filters { gap: 6px }
  .filters :deep(.el-dropdown) { display: inline-flex }
  .filter { font-size: 12px }
  .filter select { padding-inline: 9px 26px }
  .filter .app-icon { right: 7px }
  .search-box { padding-inline: 10px; gap: 6px; font-size: 16px }
  .search-box input::placeholder { font-size: 13px }
  .entry { padding: 10px 0 }
  .glyph { width: 34px; height: 36px }
  .compact-info { display: block; color: var(--muted); font-size: 11px; margin-top: 4px }
  .foot { font-size: 11px; padding: 12px 14px }
  .batch { gap: 2px }
  .batch button { padding: 0 6px }
}
@media (max-width: 370px) {
  .search-box .app-icon { display: none }
  .page-title { font-size: 22px }
  .page-description { max-width: 145px; line-height: 1.4 }
  .glyph { display: none }
  .batch strong { margin-right: 0; white-space: nowrap }
  .batch button:not(:first-child) .app-icon { display: none }
}
</style>
