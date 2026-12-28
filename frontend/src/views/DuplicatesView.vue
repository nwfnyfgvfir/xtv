<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import AppIcon from '@/components/AppIcon.vue'
import ListStatus from '@/components/ListStatus.vue'
import AppPagination from '@/components/AppPagination.vue'
import CoverPlaceholder from '@/components/CoverPlaceholder.vue'
import FallbackImage from '@/components/FallbackImage.vue'
import { batchDeleteMedia, listDuplicates } from '@/api/media'
import type { DuplicateGroup, DuplicateMediaItem } from '@/api/types'
import { getErrorMessage } from '@/utils/errors'
import { formatFileSize } from '@/utils/format'
import { cardImageCandidates } from '@/utils/imageCandidates'

const router = useRouter()
const groups = ref<DuplicateGroup[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const q = ref('')
const loading = ref(false)
const deleteLoading = ref(false)
const imageVersion = ref(0)
const selected = ref<Set<number>>(new Set())

const selectedCount = computed(() => selected.value.size)

async function load() {
  loading.value = true
  try {
    const data = await listDuplicates({
      q: q.value.trim() || undefined,
      page: page.value,
      page_size: pageSize,
    })
    groups.value = data.items
    imageVersion.value += 1
    total.value = data.total
    // Drop selections that are no longer on this page
    const visible = new Set(data.items.flatMap((g) => g.items.map((i) => i.id)))
    const next = new Set<number>()
    for (const id of selected.value) {
      if (visible.has(id)) next.add(id)
    }
    selected.value = next
  } catch (e: unknown) {
    ElMessage.error(getErrorMessage(e, '加载重复项失败'))
  } finally {
    loading.value = false
  }
}

function onSearch() {
  page.value = 1
  void load()
}

function onPageChange(p: number) {
  page.value = p
  void load()
}

function isSelected(id: number) {
  return selected.value.has(id)
}

function toggle(id: number, on?: boolean) {
  const next = new Set(selected.value)
  const should = on ?? !next.has(id)
  if (should) next.add(id)
  else next.delete(id)
  selected.value = next
}

function selectGroup(group: DuplicateGroup, on: boolean) {
  const next = new Set(selected.value)
  for (const item of group.items) {
    if (on) next.add(item.id)
    else next.delete(item.id)
  }
  selected.value = next
}

function groupAllSelected(group: DuplicateGroup) {
  return group.items.length > 0 && group.items.every((i) => selected.value.has(i.id))
}

/** Keep the largest file_size (nulls last); select the rest in the group. */
function keepLargest(group: DuplicateGroup) {
  let best: DuplicateMediaItem | null = null
  for (const item of group.items) {
    if (best == null) {
      best = item
      continue
    }
    const a = item.file_size ?? -1
    const b = best.file_size ?? -1
    if (a > b || (a === b && item.id < best.id)) best = item
  }
  if (!best) return
  const next = new Set(selected.value)
  for (const item of group.items) {
    if (item.id === best.id) next.delete(item.id)
    else next.add(item.id)
  }
  selected.value = next
}

function openDetail(id: number) {
  router.push({ name: 'detail', params: { id: String(id) } })
}

function applyDeletion(ids: number[]) {
  const gone = new Set(ids)
  const nextGroups: DuplicateGroup[] = []
  let removedGroups = 0
  for (const g of groups.value) {
    const items = g.items.filter((i) => !gone.has(i.id))
    if (items.length < 2) {
      removedGroups += 1
      continue
    }
    nextGroups.push({ number: g.number, count: items.length, items })
  }
  groups.value = nextGroups
  total.value = Math.max(0, total.value - removedGroups)
  const nextSel = new Set<number>()
  for (const id of selected.value) {
    if (!gone.has(id)) nextSel.add(id)
  }
  selected.value = nextSel
}

async function onDeleteSelected() {
  const ids = Array.from(selected.value)
  if (!ids.length) return
  try {
    await ElMessageBox.confirm(
      `确定删除已选的 ${ids.length} 项？\n· 本地影片：删除磁盘文件与库索引\n· strm：仅删除库索引（文件仍在，扫描可能恢复）\n此操作不可恢复。`,
      '删除重复项',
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
  deleteLoading.value = true
  try {
    const result = await batchDeleteMedia(ids)
    if (result.deleted.length) {
      applyDeletion(result.deleted)
      ElMessage.success(`已删除 ${result.deleted.length} 项`)
    }
    if (result.failed.length) {
      const sample = result.failed
        .slice(0, 3)
        .map((f) => `#${f.id}: ${f.error}`)
        .join('；')
      ElMessage.warning(
        `${result.failed.length} 项失败${sample ? `（${sample}）` : ''}`,
      )
    }
    if (!groups.value.length && total.value > 0) {
      // Current page emptied but more groups exist
      page.value = Math.max(1, page.value - 1)
      void load()
    }
  } catch (e: unknown) {
    ElMessage.error(getErrorMessage(e, '删除失败'))
  } finally {
    deleteLoading.value = false
  }
}

onMounted(() => {
  void load()
})
</script>

<template>
  <div class="page duplicates-page" :class="{ 'has-bar': selectedCount > 0 }">
    <header class="page-header duplicates-header">
      <div>
        <h1 class="page-title">重复影片</h1>
        <p class="page-description">
          按番号分组，忽略大小写。共 <strong class="num">{{ total }}</strong> 组
        </p>
      </div>
      <div class="head-actions catalog-tools">
        <el-input
          v-model="q"
          clearable
          aria-label="筛选番号" placeholder="筛选番号"
          class="search"
          @keyup.enter="onSearch"
          @clear="onSearch"
        />
        <el-button type="primary" @click="onSearch">搜索</el-button>
        <el-button :loading="loading" @click="load"><AppIcon v-if="!loading" name="refresh" :size="16" />刷新</el-button>
      </div>
    </header>

    <div v-if="loading && !groups.length" class="muted empty">加载中…</div>
    <ListStatus v-else-if="!groups.length" icon="check" title="未发现重复影片" :hint="q ? '没有匹配这个番号的重复项。' : '同一番号的不同文件会在这里分组显示。'" />

    <section v-for="group in groups" :key="group.number" class="group">
      <header class="group-head">
        <div class="group-title">
          <span class="num">{{ group.number }}</span>
          <span class="copies">{{ group.count }} 份</span>
        </div>
        <div class="group-actions">
          <el-button size="small" text @click="selectGroup(group, !groupAllSelected(group))">
            {{ groupAllSelected(group) ? '取消全选' : '全选' }}
          </el-button>
          <el-button size="small" text @click="keepLargest(group)">仅保留最大体积</el-button>
        </div>
      </header>
      <ul class="rows">
        <li v-for="item in group.items" :key="item.id" class="row" :class="{ selected: isSelected(item.id) }">
          <el-checkbox
            :aria-label="'选择 ' + item.filename"
            :model-value="isSelected(item.id)"
            @change="(v: boolean | string | number) => toggle(item.id, Boolean(v))"
          />
          <button type="button" class="thumb" :aria-label="'查看 ' + item.filename" @click="openDetail(item.id)">
            <FallbackImage
              :key="`${imageVersion}:${item.id}`"
              card
              :urls="cardImageCandidates(item)"
              alt=""
            >
              <CoverPlaceholder
                size="xs"
                :number="item.number"
                :title="item.title"
                :filename="item.filename"
              />
            </FallbackImage>
          </button>
          <div class="meta" @click="openDetail(item.id)">
            <div class="line1">
              <span class="lib">{{ item.library_name || `库 #${item.library_id}` }}</span>
              <span class="pill" :class="item.source_type">{{ item.source_type }}</span>
              <span v-if="item.subtitle_flag === 'C'" class="pill sub">中字</span>
              <span v-if="item.disc" class="pill disc">{{ item.disc }}</span>
              <span v-if="item.file_size != null" class="muted size">{{
                formatFileSize(item.file_size)
              }}</span>
            </div>
            <div class="line2 muted" :title="item.path">
              {{ item.filename }}
            </div>
            <div v-if="item.title" class="line3 muted">{{ item.title }}</div>
          </div>
        </li>
      </ul>
    </section>

    <AppPagination
      v-if="total > pageSize"
      :page="page"
      :page-size="pageSize"
      :total="total"
      @update:page="onPageChange"
    />

    <div v-if="selectedCount > 0" class="action-bar">
      <span>已选 {{ selectedCount }} 项</span>
      <el-button @click="selected = new Set()">取消</el-button>
      <el-button type="danger" :loading="deleteLoading" @click="onDeleteSelected">
        删除所选
      </el-button>
    </div>
  </div>
</template>

<style scoped>
.duplicates-page {
  max-width: 1250px;
}
.copies {
  font-size: 13px;
  color: var(--muted);
}
.duplicates-page.has-bar {
  padding-bottom: 104px;
}
.duplicates-header {
  flex-wrap: wrap;
  margin-bottom: var(--space-6);
}
.head-actions {
  display: flex;
  flex-wrap: nowrap;
  gap: var(--space-2);
  align-items: center;
  flex-shrink: 0;
}
.head-actions .search {
  width: 220px;
  flex: 0 1 220px;
}
@media (max-width: 640px) {
  .head-actions {
    width: 100%;
    flex-wrap: wrap;
  }
  .head-actions .search {
    width: 100%;
    flex: 1 1 100%;
  }
}
.empty {
  padding: var(--space-12) var(--space-3);
  text-align: center;
}
.group {
  background: var(--bg-elevated);
  border-radius: var(--radius-xl);
  margin-bottom: 26px;
  overflow: hidden;
}
.group-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-4);
  border-bottom: 1px solid var(--border-subtle);
}
.group-title {
  display: flex;
  min-width: 0;
  flex-wrap: wrap;
  overflow-wrap: anywhere;
  align-items: baseline;
  gap: var(--space-2);
}
.num {
  font-weight: 600;
  letter-spacing: var(--tracking-wide);
  font-size: var(--text-md);
  color: var(--accent);
}
.group-actions {
  display: flex;
  gap: var(--space-1);
}
.rows {
  list-style: none;
  margin: 0;
  padding: 0;
}
.row {
  display: grid;
  grid-template-columns: 44px 138px minmax(0, 1fr);
  gap: var(--space-3);
  align-items: center;
  padding: var(--space-3) var(--space-4);
  border-bottom: 1px solid var(--border-subtle);
  transition: background-color var(--dur-1) var(--ease-out);
}
.row :deep(.el-checkbox) {
  height: 44px;
  justify-content: center;
  margin: 0;
}
.row :deep(.el-checkbox__inner) {
  border-radius: 50%;
  width: 21px;
  height: 21px;
}
.row :deep(.el-checkbox__inner::after) {
  top: 4px;
  left: 7px;
}
.row.selected {
  background: var(--accent-soft);
}
.group-actions :deep(.el-button) {
  min-height: 44px;
}
.row:hover {
  background: var(--panel-hover);
}
.row:last-child {
  border-bottom: none;
}
.thumb {
  width: 100%;
  aspect-ratio: var(--poster-ratio);
  border: none;
  padding: 0;
  border-radius: var(--radius-sm);
  overflow: hidden;
  background: var(--bg-elevated);
  cursor: pointer;
}
.thumb img {
  width: 100%;
  height: 100%;
  object-fit: fill;
  display: block;
}
.meta {
  min-width: 0;
  cursor: pointer;
}
.line1 {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  font-size: var(--text-sm);
}
.lib {
  font-weight: 600;
  overflow-wrap: anywhere;
}
.pill {
  font-size: var(--text-2xs);
  padding: 1px 7px;
  border-radius: var(--radius-full);
  border: 1px solid var(--border);
  color: var(--muted);
  text-transform: lowercase;
}
.pill.local {
  color: var(--ok);
}
.pill.strm {
  color: var(--muted);
}
.pill.sub {
  color: var(--accent);
  border-color: var(--accent-line);
}
.pill.disc {
  opacity: 0.85;
}
.size {
  font-size: var(--text-xs);
  font-variant-numeric: tabular-nums;
}
.line2,
.line3 {
  margin-top: var(--space-1);
  font-size: var(--text-xs);
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.line2 {
  color: var(--text);
  font-size: 15px;
  white-space: normal;
  overflow-wrap: anywhere;
}
@media (max-width: 640px) {
  .row {
    grid-template-columns: 44px 84px minmax(0, 1fr);
    gap: 8px;
    padding: 14px 12px 14px 0;
  }
  .line2 {
    font-size: 13px;
  }
  .group-head {
    padding-block: 8px;
  }
  .head-actions .el-button {
    flex: 1;
    margin: 0;
  }
}
.action-bar {
  position: fixed;
  left: 0;
  right: 0;
  bottom: calc(66px + env(safe-area-inset-bottom));
  z-index: var(--z-sticky);
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  align-items: center;
  justify-content: center;
  padding: var(--space-3) var(--space-4);
  background: color-mix(in oklab, var(--panel) 94%, transparent);
  border-top: 1px solid var(--border);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
}
@media (min-width: 861px) {
  .action-bar {
    left: var(--gutter);
    right: var(--gutter);
    bottom: 20px;
    width: fit-content;
    margin: 0 auto;
    padding: 10px 18px;
    border: 1px solid var(--border);
    border-radius: var(--radius-full);
    box-shadow: var(--shadow-lg);
  }
}
</style>
