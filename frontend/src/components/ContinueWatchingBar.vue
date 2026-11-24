<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import AppIcon from './AppIcon.vue'
import CoverPlaceholder from './CoverPlaceholder.vue'
import FallbackImage from './FallbackImage.vue'
import { deleteProgress } from '@/api/media'
import type { ContinueWatchingItem } from '@/api/types'
import { getErrorMessage } from '@/utils/errors'
import { mediaImageCandidates } from '@/utils/imageCandidates'

defineProps<{
  items: ContinueWatchingItem[]
}>()

const emit = defineEmits<{
  dismissed: [mediaId: number]
  viewAll: []
}>()

const dismissingId = ref<number | null>(null)

function formatClock(sec: number | null | undefined): string {
  if (sec == null || !Number.isFinite(sec) || sec < 0) return '00:00'
  const s = Math.floor(sec % 60)
  const m = Math.floor(sec / 60) % 60
  const h = Math.floor(sec / 3600)
  const pad = (n: number) => String(n).padStart(2, '0')
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`
}

function progressLabel(item: ContinueWatchingItem): string {
  const cur = formatClock(item.position_sec)
  if (item.duration_sec && item.duration_sec > 0) {
    return `${cur} / ${formatClock(item.duration_sec)}`
  }
  return `已看 ${cur}`
}

async function onDismiss(e: Event, item: ContinueWatchingItem) {
  e.preventDefault()
  e.stopPropagation()
  if (dismissingId.value != null) return
  dismissingId.value = item.id
  try {
    await deleteProgress(item.id)
    emit('dismissed', item.id)
  } catch (err) {
    ElMessage.error(getErrorMessage(err, '移除观看记录失败'))
  } finally {
    dismissingId.value = null
  }
}
</script>

<template>
  <section v-if="items.length" class="cw-section" aria-label="继续观看">
    <div class="cw-header">
      <div class="cw-title">
        <AppIcon name="clock" :size="16" />
        <h2>继续观看</h2>
        <span class="cw-count">{{ items.length }}</span>
      </div>
      <button type="button" class="cw-more" @click="emit('viewAll')">
        筛选观看中 <AppIcon name="chevron" :size="13" />
      </button>
    </div>

    <div class="cw-rail">
      <article v-for="item in items" :key="item.id" class="cw-card">
        <router-link
          :to="{ path: `/media/${item.id}`, query: { autoplay: '1' } }"
          class="cw-link"
          :aria-label="`继续播放 ${item.title || item.number || item.filename}`"
        >
          <div class="cw-poster">
            <FallbackImage
              class="cw-img"
              :urls="mediaImageCandidates(item)"
              :alt="item.title || item.number || item.filename"
            >
              <CoverPlaceholder
                :number="item.number"
                :title="item.title"
                :filename="item.filename"
              />
            </FallbackImage>
            <div class="cw-overlay">
              <span class="cw-play-badge"><AppIcon name="play" :size="15" /></span>
              <span class="cw-time">{{ progressLabel(item) }}</span>
            </div>
            <div class="cw-progress-track" aria-hidden="true">
              <div
                class="cw-progress-fill"
                :style="{ width: `${Math.max(4, Math.min(99, item.progress_percent || 8))}%` }"
              />
            </div>
          </div>
          <div class="cw-meta">
            <span class="cw-number">{{ item.number || item.filename }}</span>
            <p class="cw-name" :title="item.title || item.filename">
              {{ item.title || item.filename }}
            </p>
          </div>
        </router-link>
        <button
          type="button"
          class="cw-dismiss"
          :disabled="dismissingId === item.id"
          title="从继续观看中移除"
          aria-label="从继续观看中移除"
          @click="(e) => onDismiss(e, item)"
        >
          <AppIcon name="close" :size="14" />
        </button>
      </article>
    </div>
  </section>
</template>

<style scoped>
.cw-section {
  margin-bottom: 26px;
  padding: 16px 18px 18px;
  border-radius: 12px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
}
.cw-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}
.cw-title {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--text);
}
.cw-title h2 {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  letter-spacing: 0.01em;
}
.cw-count {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--panel);
}
.cw-more {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border: 0;
  background: transparent;
  color: var(--muted);
  font-size: 12px;
  cursor: pointer;
  padding: 4px 6px;
  border-radius: 6px;
}
.cw-more:hover {
  color: var(--accent);
  background: var(--accent-soft);
}
.cw-rail {
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: minmax(196px, 224px);
  gap: 14px;
  overflow-x: auto;
  padding-bottom: 4px;
  scrollbar-width: thin;
}
.cw-card {
  position: relative;
  min-width: 0;
}
.cw-link {
  display: block;
}
.cw-poster {
  position: relative;
  aspect-ratio: var(--poster-ratio);
  border-radius: 8px;
  overflow: hidden;
  background: var(--panel);
  border: 1px solid var(--border-subtle);
}
.cw-poster :deep(img),
.cw-poster :deep(.cover-placeholder) {
  width: 100%;
  height: 100%;
  display: block;
  object-fit: fill;
}
.cw-overlay {
  position: absolute;
  inset: auto 0 4px 0;
  padding: 18px 8px 6px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: linear-gradient(to top, rgb(0 0 0 / 0.78), transparent);
  pointer-events: none;
}
.cw-play-badge {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: var(--accent);
  color: var(--bg);
}
.cw-time {
  font-family: var(--font-mono);
  font-size: 10px;
  color: #fff;
  background: rgb(0 0 0 / 0.55);
  padding: 2px 6px;
  border-radius: 4px;
}
.cw-progress-track {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 4px;
  background: rgb(255 255 255 / 0.22);
}
.cw-progress-fill {
  height: 100%;
  background: var(--accent);
}
.cw-meta {
  margin-top: 8px;
  min-width: 0;
}
.cw-number {
  display: block;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--accent);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.cw-name {
  margin: 2px 0 0;
  font-size: 12px;
  color: var(--text-soft);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.cw-dismiss {
  position: absolute;
  top: 6px;
  right: 6px;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  border: 1px solid rgb(255 255 255 / 0.18);
  background: rgb(15 15 15 / 0.72);
  color: #fff;
  display: grid;
  place-items: center;
  cursor: pointer;
  opacity: 0;
  transition: opacity 0.15s ease, background-color 0.15s ease;
}
.cw-card:hover .cw-dismiss,
.cw-dismiss:focus-visible {
  opacity: 1;
}
.cw-dismiss:hover {
  background: rgb(180 40 40 / 0.9);
}
@media (hover: none), (max-width: 768px) {
  .cw-rail {
    grid-auto-columns: minmax(168px, 190px);
    gap: 10px;
  }
  .cw-dismiss {
    opacity: 0.92;
  }
}
</style>
