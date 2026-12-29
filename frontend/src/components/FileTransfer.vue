<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import AppIcon from './AppIcon.vue'
import { uploadFile } from '@/api/files'
import { formatFileSize } from '@/utils/format'
import { getErrorMessage } from '@/utils/errors'

const props = defineProps<{ path: string }>()
const emit = defineEmits<{ completed: [path: string] }>()
type Transfer = {
  file: File
  path: string
  state: 'pending' | 'sending' | 'failed' | 'done' | 'cancelled'
  percent: number
  error: string
}
const picker = ref<HTMLInputElement>()
const queue = ref<Transfer[]>([])
const current = computed(() => queue.value.find(t => t.state === 'sending'))
const pending = computed(() => queue.value.filter(t => ['pending', 'sending'].includes(t.state)))
const completed = computed(() => queue.value.filter(t => t.state === 'done').length)
const collapsed = ref(false)
let controller: AbortController | undefined
let disposed = false

function onUnload(event: BeforeUnloadEvent) {
  if (pending.value.length) {
    event.preventDefault()
    event.returnValue = true
  }
}

onBeforeRouteLeave(async () => {
  if (!pending.value.length) return true
  try {
    await ElMessageBox.confirm('离开文件页会取消未完成的上传。', '正在上传', {
      confirmButtonText: '取消上传并离开', cancelButtonText: '留在此页',
    })
    return true
  } catch { return false }
})
onBeforeUnmount(() => {
  disposed = true
  controller?.abort()
  window.removeEventListener('beforeunload', onUnload)
})

async function run() {
  if (controller || disposed) return
  window.addEventListener('beforeunload', onUnload)
  const changed = new Set<string>()
  while (!disposed) {
    const next = queue.value.find(t => t.state === 'pending')
    if (!next) break
    next.state = 'sending'
    controller = new AbortController()
    try {
      await uploadFile(next.path, next.file, controller.signal, percent => { next.percent = percent })
      next.state = 'done'
      changed.add(next.path)
    } catch (err) {
      next.state = controller.signal.aborted ? 'cancelled' : 'failed'
      if (next.state === 'failed') {
        next.error = getErrorMessage(err, '上传失败')
        collapsed.value = false
      }
    } finally { controller = undefined }
  }
  window.removeEventListener('beforeunload', onUnload)
  if (!disposed) changed.forEach(path => emit('completed', path))
}

function add(files: FileList | null) {
  if (!files?.length) return
  if (!pending.value.length && !queue.value.some(t => t.state === 'failed')) queue.value = []
  for (const file of files) {
    queue.value.push({ file, path: props.path, percent: 0, state: 'pending', error: '' })
  }
  collapsed.value = false
  void run()
}

function picked() {
  if (!picker.value) return
  add(picker.value.files)
  picker.value.value = ''
}

function drop(transfer: DataTransfer | null) {
  if (Array.from(transfer?.items || []).some(t => t.webkitGetAsEntry?.()?.isDirectory)) {
    ElMessage.warning('请直接选择文件，暂不支持上传整个文件夹')
    return
  }
  add(transfer?.files || null)
}

function cancel(t: Transfer) {
  if (t.state === 'sending') controller?.abort()
  else t.state = 'cancelled'
}

function retry(t: Transfer) {
  t.state = 'pending'
  t.error = ''
  t.percent = 0
  void run()
}

defineExpose({ choose: () => picker.value?.click(), drop })
</script>

<template>
  <input ref="picker" type="file" multiple hidden aria-label="选择上传文件" @change="picked" />
  <section v-if="queue.length" class="transfers" aria-label="上传队列">
    <div class="transfer-head">
      <AppIcon name="upload" :size="18" />
      <strong aria-live="polite">{{ current ? '正在上传' : '上传结果' }} · {{ completed }} / {{ queue.length }}</strong>
      <span v-if="current">{{ current.percent }}%</span>
      <button type="button" @click="collapsed = !collapsed">{{ collapsed ? '展开' : '收起' }}</button>
      <button v-if="pending.length" type="button" @click="pending.forEach(cancel)">全部取消</button>
      <button v-else type="button" aria-label="清除上传记录" @click="queue = []"><AppIcon name="close" :size="18" /></button>
    </div>
    <div v-show="!collapsed" class="transfer-list">
      <div v-for="(t, i) in queue" :key="i" class="transfer">
        <div class="name">
          {{ t.file.name }} <small>{{ formatFileSize(t.file.size) }} · /{{ t.path }}</small>
          <div v-if="t.state === 'failed'" class="error">{{ t.error }}</div>
        </div>
        <span v-if="t.state === 'sending'">{{ t.percent }}%</span>
        <button v-if="['pending','sending'].includes(t.state)" type="button" @click="cancel(t)">取消</button>
        <button v-else-if="t.state !== 'done'" type="button" @click="retry(t)">{{ t.state === 'cancelled' ? '已取消 · 重试' : '重试' }}</button>
        <AppIcon v-else name="check" :size="18" />
        <div v-if="t.state === 'sending'" class="progress" :style="{ width: t.percent + '%' }" />
      </div>
    </div>
  </section>
</template>

<style scoped>
.transfers { border: 1px solid var(--border); border-radius: var(--radius-lg); background: var(--bg-elevated); margin-bottom: 18px; overflow: hidden; font-size: 13px }
.transfer-head, .transfer { display: flex; align-items: center; padding: 4px 14px; gap: 12px }
.transfer-head { background: var(--accent-soft); color: var(--accent) }
strong, .name { flex: 1; overflow-wrap: anywhere }
.transfer-list { max-height: 215px; overflow: auto }
.transfer { position: relative; min-height: 50px; border-top: 1px solid var(--border-subtle) }
small { color: var(--muted); margin-left: 8px }
button { border: none; background: none; color: inherit; min-width: 44px; min-height: 44px; cursor: pointer; flex-shrink: 0 }
button:hover { color: var(--accent-hover) }
.error { color: var(--danger) }
.progress { position: absolute; bottom: 0; left: 0; height: 2px; background: var(--accent) }
@media (max-width: 480px) {
  .transfer-head, .transfer { gap: 4px; padding-inline: 8px; font-size: 12px }
  .transfer-head > .app-icon { display: none }
}
</style>
