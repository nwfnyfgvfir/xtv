<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  applyChanges, browseFiles, childPath, createFolder, parentPath, previewChanges,
  type Directory, type FileChange, type FileEntry, type FilePreview,
} from '@/api/files'
import { getErrorMessage } from '@/utils/errors'
import { formatFileSize } from '@/utils/format'
import AppIcon from './AppIcon.vue'

const props = defineProps<{
  action: FileChange['action'] | 'create'
  path: string
  entries: FileEntry[]
}>()
const emit = defineEmits<{ close: []; saved: [] }>()
const labels = { create: '新建文件夹', move: '移动到', rename: '重命名', delete: '删除' }
const visible = ref(true)
const editing = computed(() => props.action === 'rename' || props.action === 'create')
const original = props.entries[0]?.name || ''
const name = ref(props.action === 'rename' ? original : '')
const input = ref<HTMLInputElement>()
const target = ref<Directory>()
const browsing = ref(false)
const loadError = ref('')
const preview = ref<FilePreview>()
const checking = ref(false)
const saving = ref(false)
const error = ref('')
const agreed = ref(false)
const destructive = computed(() => !!preview.value && (props.action === 'delete'
  ? preview.value.folders > 0 || props.entries.length > 1
  : preview.value.removed > 0))
let timer: number | undefined
let previewRequest: AbortController | undefined
let directoryRequest: AbortController | undefined

const change = computed<FileChange | null>(() => {
  if (props.action === 'create') return null
  if (props.action === 'rename' && (!name.value.trim() || name.value === original)) return null
  if (props.action === 'move' && (!target.value || target.value.path === props.path || browsing.value || loadError.value)) return null
  return {
    action: props.action,
    items: props.entries.map(e => ({ path: childPath(props.path, e.name), version: e.version })),
    name: props.action === 'rename' ? name.value : undefined,
    destination: props.action === 'move' ? target.value?.path : undefined,
  }
})
const allowed = computed(() => !saving.value && (props.action === 'create'
  ? !!name.value.trim()
  : !!preview.value && (!destructive.value || agreed.value)))

async function browse(path: string) {
  directoryRequest?.abort()
  const request = directoryRequest = new AbortController()
  browsing.value = true
  loadError.value = ''
  try {
    const next = await browseFiles(path, request.signal, true)
    next.entries.sort((a, b) => a.name.localeCompare(b.name, 'zh-CN'))
    if (!request.signal.aborted) target.value = next
  } catch (e) {
    if (!request.signal.aborted) loadError.value = getErrorMessage(e, '无法打开目录')
  } finally {
    if (!request.signal.aborted) browsing.value = false
  }
}

function blocked(folder: string) {
  return props.entries.some(entry => entry.kind === 'folder' && childPath(props.path, entry.name) === folder)
}

watch(change, body => {
  previewRequest?.abort()
  window.clearTimeout(timer)
  error.value = ''
  agreed.value = false
  preview.value = undefined
  checking.value = !!body
  if (!body) return
  const request = previewRequest = new AbortController()
  timer = window.setTimeout(async () => {
    try {
      const data = await previewChanges(body, request.signal)
      if (!request.signal.aborted) preview.value = data
    } catch (e) {
      if (!request.signal.aborted) error.value = getErrorMessage(e, '无法预览变更')
    } finally {
      if (!request.signal.aborted) checking.value = false
    }
  }, props.action === 'rename' ? 250 : 0)
}, { immediate: true, flush: 'sync' })

function focusName() {
  const field = input.value
  if (!field) return
  field.focus()
  const dot = original.lastIndexOf('.')
  field.setSelectionRange(0, dot > 0 && props.entries[0]?.kind !== 'folder' ? dot : original.length)
}

async function save() {
  if (!allowed.value) return
  saving.value = true
  error.value = ''
  try {
    if (props.action === 'create') {
      await createFolder(props.path, name.value)
      ElMessage.success('已新建文件夹')
    } else if (preview.value && change.value) {
      const result = await applyChanges(change.value, preview.value.confirmation)
      if (result.warnings.length) ElMessage.warning({ message: result.warnings.join('。'), duration: 0, showClose: true })
      else ElMessage.success(props.action === 'move' ? '已移动到 /' + target.value?.path : labels[props.action] + '成功')
    }
    emit('saved')
    visible.value = false
  } catch (e) {
    error.value = getErrorMessage(e)
  } finally {
    saving.value = false
  }
}

onMounted(() => {
  if (props.action === 'move') void browse(parentPath(props.path))
  if (editing.value) void nextTick(focusName)
})
onBeforeUnmount(() => {
  window.clearTimeout(timer)
  previewRequest?.abort()
  directoryRequest?.abort()
})
</script>

<template>
  <el-dialog
    v-model="visible" :title="labels[action]" width="min(490px, 94vw)" append-to-body align-center
    :close-on-click-modal="false" :show-close="!saving" :close-on-press-escape="!saving"
    @opened="focusName" @closed="emit('close')"
  >
    <div class="action-content">
      <p v-if="action === 'create'" class="subtle">位置 · 媒体目录 / {{ path }}</p>
      <p v-else class="selection">{{ original }}{{ entries.length > 1 ? ' 等 ' + entries.length + ' 项' : '' }}</p>
      <input v-if="editing" ref="input" v-model="name" :disabled="saving" :aria-label="action === 'create' ? '文件夹名称' : '新名称'"
        placeholder="输入名称" maxlength="255" @keydown.enter.prevent="save" />
      <template v-if="action === 'move'">
        <div class="destination">
          <button type="button" aria-label="媒体根目录" :disabled="saving || browsing" @click="browse('')"><AppIcon name="server" :size="18" /></button>
          <button type="button" aria-label="上级目录" :disabled="!target?.path || saving || browsing" @click="browse(parentPath(target?.path || ''))"><AppIcon name="back" :size="18" /></button>
          <strong>媒体目录 / {{ target?.path }}</strong>
        </div>
        <div class="folders">
          <p v-if="browsing" class="subtle">正在读取目录…</p>
          <p v-else-if="loadError" class="danger">{{ loadError }}</p>
          <template v-else-if="target">
            <button v-for="entry in target.entries" :key="entry.name"
              :disabled="saving || blocked(childPath(target.path, entry.name))" type="button"
              @click="browse(childPath(target.path, entry.name))">
              <AppIcon name="folder" :size="18" /><span>{{ entry.name }}</span><AppIcon name="chevron" :size="15" />
            </button>
            <p v-if="!target.entries.length" class="subtle">这里没有子文件夹</p>
          </template>
        </div>
        <p v-if="target?.path === path" class="subtle">请选择与原位置不同的目录</p>
      </template>

      <p v-if="checking" class="subtle" role="status">正在核对文件…</p>
      <template v-if="preview">
        <div class="summary">
          <p v-if="action === 'delete'" class="danger">将从磁盘永久删除所选内容，无法撤销。</p>
          <p v-if="preview.folders || action !== 'rename'">{{ preview.folders }} 个文件夹 · {{ preview.files }} 个文件 · {{ formatFileSize(preview.size) }}</p>
          <p v-if="preview.extras.length">随影片一起{{ action === 'move' ? '移动' : labels[action] }}的字幕 · {{ preview.extras.join('、') }}</p>
          <p v-if="preview.removed" class="danger">
            {{ action === 'move' ? '目标不在媒体库扫描范围内。' : '' }}将移除 {{ preview.removed }} 条影片索引及其收藏、播放进度和元数据。
          </p>
          <p v-else-if="preview.indexed">同步更新 {{ preview.indexed }} 条影片记录，保留收藏和播放进度。</p>
          <p v-if="action === 'delete' && entries.some(e => e.kind === 'strm')">删除本地 .strm 文件，远程视频不受影响。</p>
        </div>
        <label v-if="destructive"><input v-model="agreed" type="checkbox" />
          {{ action === 'delete' ? '确认永久删除以上全部内容' : '确认移动并移除关联记录' }}
        </label>
      </template>
      <p v-if="error" class="danger" role="alert">{{ error }}</p>
    </div>
    <template #footer>
      <div class="buttons">
        <el-button :disabled="saving" @click="visible = false">取消</el-button>
        <el-button :type="action === 'delete' || destructive ? 'danger' : 'primary'" :loading="saving" :disabled="!allowed" @click="save">
          {{ action === 'move' ? '移动到这里' : action === 'delete' ? '永久删除' : action === 'create' ? '创建' : '保存' }}
        </el-button>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.action-content { color: var(--text-soft); font-size: 14px; overflow: auto; max-height: 60dvh; overflow-wrap: anywhere }
p { margin: 0 0 10px }
.selection { font-weight: 600 }
.subtle { color: var(--muted); font-size: 13px }
.danger { color: var(--danger) }
input:not([type=checkbox]) {
  display: block; width: 100%; border: 1px solid var(--border-strong); background: var(--bg-elevated);
  color: var(--text); border-radius: 10px; padding: 0 12px; min-height: 46px; outline-offset: -2px; font-size: 16px; margin: 6px 0 12px;
}
label, .buttons, .destination, .action-content button { display: flex; align-items: center; gap: 10px }
label { min-height: 44px; cursor: pointer }
input[type=checkbox] { width: 18px; height: 18px; accent-color: var(--accent) }
.buttons { justify-content: flex-end }
.destination { gap: 0; margin-bottom: 5px; color: var(--accent) }
strong { margin-left: 8px }
.action-content button { color: inherit; cursor: pointer; background: transparent; border: 0; min-height: 44px; min-width: 44px; justify-content: center; border-radius: 8px }
.action-content button:disabled { opacity: .42; cursor: default }
.action-content button:hover:enabled { background: var(--accent-soft); color: var(--accent) }
.folders { max-height: min(210px, 28dvh); overflow: auto; border-radius: 12px; padding: 5px; margin-bottom: 15px; background: var(--bg-elevated) }
.folders p { padding: 14px; text-align: center; margin: 0 }
.folders button { padding: 8px 12px; width: 100%; text-align: left }
.folders span { flex: 1 }
.summary { font-size: 13px; line-height: 1.6; color: var(--muted) }
</style>
