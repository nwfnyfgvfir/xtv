<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import { getFilePreview, previewKind, type FileEntry, type PreviewContent } from '@/api/files'
import { formatFileSize } from '@/utils/format'
import { getErrorMessage } from '@/utils/errors'

const props = defineProps<{ path: string; entries: FileEntry[]; start: number }>()
const emit = defineEmits<{ close: []; download: [entry: FileEntry]; detail: [entry: FileEntry] }>()
const VideoPlayer = defineAsyncComponent(() => import('./VideoPlayer.vue'))
const visible = ref(true)
const index = ref(props.start)
const entry = computed(() => props.entries[index.value]!)
const content = shallowRef<PreviewContent>()
const error = ref('')
const zoomed = ref(false)
const imageBox = ref<HTMLElement>()
const imageLoaded = ref(false)
const isVideo = computed(() => previewKind(entry.value) === 'video')
const typeLabel = computed(() => entry.value.name.split('.').at(-1)?.toUpperCase())
let request: AbortController | undefined

async function load() {
  request?.abort()
  const controller = request = new AbortController()
  content.value = undefined
  imageLoaded.value = false
  zoomed.value = false
  error.value = ''
  try {
    const data = await getFilePreview(props.path, entry.value, controller.signal)
    if (!controller.signal.aborted) content.value = data
  } catch (e) {
    if (!controller.signal.aborted) error.value = getErrorMessage(e, '无法预览此文件')
  }
}

async function resolvePlay() {
  const fresh = await getFilePreview(props.path, entry.value, request!.signal)
  if (fresh.kind !== 'video') throw new Error('无法获取播放地址')
  return fresh.play
}

function step(direction: number) {
  const next = index.value + direction
  if (next >= 0 && next < props.entries.length) index.value = next
}

function keyboard(event: KeyboardEvent) {
  if (isVideo.value || zoomed.value || event.altKey || event.metaKey || event.ctrlKey) return
  if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
  event.preventDefault()
  step(event.key === 'ArrowLeft' ? -1 : 1)
}

async function toggleZoom() {
  zoomed.value = !zoomed.value
  await nextTick()
  const box = imageBox.value
  if (box) box.scrollTo((box.scrollWidth - box.clientWidth) / 2, (box.scrollHeight - box.clientHeight) / 2)
}

function stop() {
  request?.abort()
  content.value = undefined
}
watch(index, load, { immediate: true })
onBeforeUnmount(stop)
</script>

<template>
  <el-dialog v-model="visible" append-to-body align-center destroy-on-close
    class="file-reader" width="min(1040px, 96vw)" :show-close="false" :title="entry.name"
    @close="stop" @closed="emit('close')" @keydown="keyboard">
    <template #header="{ titleId }">
      <div class="reader-header">
        <div class="caption">
          <h2 :id="titleId" :title="entry.name">{{ entry.name }}</h2>
          <span>{{ typeLabel }} · {{ formatFileSize(entry.size) }}</span>
          <span v-if="content?.kind === 'text'"> · {{ content.encoding }}</span>
        </div>
        <button class="tool" type="button" title="下载" aria-label="下载当前文件" @click="emit('download', entry)">
          <AppIcon name="download" :size="19" />
        </button>
        <button class="tool" type="button" title="关闭预览" aria-label="关闭预览" @click="visible = false">
          <AppIcon name="close" :size="21" />
        </button>
      </div>
    </template>

    <div v-if="error" class="notice" role="alert">
      <AppIcon name="info" :size="28" />
      <span>{{ error }}</span>
      <el-button @click="load">重试</el-button>
    </div>
    <div v-else-if="!content" class="notice" :class="{ 'video-loading': isVideo }" role="status">
      {{ visible ? '正在加载预览…' : '' }}
    </div>
    <VideoPlayer v-else-if="content.kind === 'video'" class="preview-player"
      :src="content.play.play_url" :subtitles="content.play.subtitles" :resolve-play="resolvePlay"
      :resume-position="0" autoplay />
    <div v-else-if="content.kind === 'image'" ref="imageBox" class="image-box">
      <button type="button" class="picture" :class="{ zoomed }" :aria-label="zoomed ? '适应窗口' : '放大图片'"
        :aria-pressed="zoomed" @click="toggleZoom">
        <img :src="content.url" :alt="entry.name" @load="imageLoaded = true"
          @error="error = '图片加载失败，文件可能已变化或当前浏览器不支持该格式'" />
      </button>
      <span v-if="!imageLoaded" class="loading" role="status">正在加载图片…</span>
    </div>
    <template v-else>
      <div v-if="content.truncated" class="limit">仅显示前 512 KB，下载可查看全文。</div>
      <pre v-if="content.text" class="text-content" tabindex="0">{{ content.text }}</pre>
      <div v-else class="notice">文件内容为空</div>
    </template>

    <template #footer>
      <div class="reader-footer">
        <div class="pager">
          <button class="tool" type="button" :disabled="index === 0" aria-label="上一个文件" @click="step(-1)">
            <AppIcon name="chevron" class="prev" :size="18" />
          </button>
          <span aria-live="polite">{{ index + 1 }} / {{ entries.length }}</span>
          <button class="tool" type="button" :disabled="index === entries.length - 1" aria-label="下一个文件" @click="step(1)">
            <AppIcon name="chevron" :size="18" />
          </button>
        </div>
        <button v-if="content?.kind === 'image' && !error" type="button" class="tool labeled" @click="toggleZoom">
          {{ zoomed ? '适应窗口' : '放大 2 倍' }}
        </button>
        <button v-else-if="entry.media_id" type="button" class="tool labeled" @click="emit('detail', entry)">
          影片详情<AppIcon name="chevron" :size="15" />
        </button>
        <span v-else-if="isVideo" class="meta">预览不记录进度</span>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
:global(.el-dialog.file-reader) {
  --el-dialog-padding-primary: 0;
  padding: 0;
  overflow: hidden;
}
:global(.file-reader .el-dialog__header), :global(.file-reader .el-dialog__footer) { padding: 0 }
.reader-header, .reader-footer, .pager, .tool {
  display: flex;
  align-items: center;
  color: var(--text-soft);
}
.reader-header { padding: 12px 12px 12px 22px; gap: 4px }
.caption { flex: 1; min-width: 0; color: var(--muted); font-size: 12px }
.caption h2 {
  margin: 0 0 3px; font-size: 16px; color: var(--text); font-weight: 600;
  overflow: hidden; white-space: nowrap; text-overflow: ellipsis;
}
.tool {
  border: 0; justify-content: center; min-height: 44px; min-width: 44px;
  background: transparent; border-radius: var(--radius-full); padding: 0; cursor: pointer; font: inherit;
}
.tool:hover:enabled, .tool:focus-visible { color: var(--accent); background: var(--accent-soft) }
.tool:disabled { opacity: .3; cursor: default }
.tool.labeled { gap: 5px; padding-inline: 12px; background: var(--bg-elevated) }
.reader-footer { padding: 9px 14px; justify-content: space-between; font-size: 13px }
.meta { font-size: 12px; color: var(--muted); padding-right: 8px }
.pager { gap: 5px; font-variant-numeric: tabular-nums }
.prev { transform: rotate(180deg) }
.notice, .image-box, .text-content {
  margin: 0; background: var(--bg-elevated); overflow: auto;
  height: min(62dvh, 680px); overscroll-behavior: contain;
}
.notice {
  padding: 24px; text-align: center; display: flex; flex-direction: column; gap: 14px;
  align-items: center; justify-content: center; color: var(--muted);
}
.image-box { position: relative; background: #080809 }
.loading { position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%); color: white }
.picture { display: block; width: 100%; height: 100%; border: none; background: transparent; padding: 0; cursor: zoom-in }
.picture:focus-visible { outline-offset: -2px }
.picture.zoomed { width: 200%; height: 200%; cursor: zoom-out }
.picture img { display: block; width: 100%; height: 100%; object-fit: contain }
.text-content {
  color: var(--text); font: 14px/1.85 var(--font-mono), var(--font-body); padding: 22px;
  white-space: pre-wrap; overflow-wrap: anywhere; tab-size: 4; user-select: text; outline-offset: -2px;
}
.limit { padding: 8px 20px; background: var(--accent-soft); color: var(--accent); font-size: 13px }
.preview-player :deep(.hint) { display: none }
.preview-player :deep(.player), .video-loading { min-height: 0; height: min(54vw, 585px, 100dvh - 164px); border-radius: 0 }
@media(max-width: 600px) {
  .reader-header { padding: 9px 5px 9px 14px; gap: 0 }
  .caption h2 { font-size: 14px }
  .reader-footer { padding: 6px }
  .text-content { padding: 14px; font-size: 13px }
  .preview-player :deep(.player), .video-loading { height: min(65vw, 100dvh - 155px) }
}
@media(max-height: 480px) {
  .reader-header, .reader-footer { padding-block: 3px }
  .notice, .image-box, .text-content { height: calc(100dvh - 155px) }
  .preview-player :deep(.player), .video-loading { height: calc(100dvh - 125px) }
}
</style>
