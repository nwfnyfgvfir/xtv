<script setup lang="ts">
import AppIcon from './AppIcon.vue'
import CoverPlaceholder from './CoverPlaceholder.vue'
import FallbackImage from './FallbackImage.vue'
import type { ContinueWatchingItem } from '@/api/types'
import { formatTime } from '@/utils/format'
import { mediaImageCandidates } from '@/utils/imageCandidates'

defineProps<{
  items: ContinueWatchingItem[]
  hidingId: number | null
}>()

const emit = defineEmits<{
  hide: [mediaId: number]
  viewAll: []
}>()

function progressLabel(item: ContinueWatchingItem): string {
  const position = formatTime(item.position_sec)
  return item.duration_sec && item.duration_sec > 0
    ? `${position} / ${formatTime(item.duration_sec)}`
    : `已看 ${position}`
}
</script>

<template>
  <section v-if="items.length" class="cw-section" aria-label="继续观看">
    <div class="cw-header">
      <div class="cw-title">
        <AppIcon name="clock" :size="16" />
        <h2>继续观看</h2>
      </div>
      <button type="button" class="cw-more" @click="emit('viewAll')">
        查看观看中 <AppIcon name="chevron" :size="13" />
      </button>
    </div>

    <div class="cw-rail">
      <article v-for="item in items" :key="item.id" class="cw-card" :data-continue-id="item.id">
        <router-link
          :to="{ path: `/media/${item.id}`, query: { autoplay: '1' } }"
          class="cw-link"
          :aria-label="`继续播放 ${item.title || item.number || item.filename}，${progressLabel(item)}`"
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
            <span class="cw-play-badge"><AppIcon name="play" :size="15" /></span>
            <div v-if="item.duration_sec" class="cw-progress-track" aria-hidden="true">
              <div
                class="cw-progress-fill"
                :style="{ width: `${item.progress_percent}%` }"
              />
            </div>
          </div>
          <div class="cw-meta">
            <p class="cw-name" :title="item.title || item.number || item.filename">
              {{ item.title || item.number || item.filename }}
            </p>
            <span class="cw-time">{{ progressLabel(item) }}</span>
          </div>
        </router-link>
        <button
          type="button"
          class="cw-dismiss"
          :disabled="hidingId !== null"
          title="移出继续观看"
          :aria-label="`移出继续观看 ${item.title || item.number || item.filename}`"
          @click="emit('hide', item.id)"
        >
          <AppIcon name="close" :size="14" />
        </button>
      </article>
    </div>
  </section>
</template>

<style scoped>
.cw-section {
  margin-bottom: 18px;
}
.cw-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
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
  min-height: 44px;
}
.cw-more:hover {
  color: var(--accent);
  background: var(--accent-soft);
}
.cw-rail {
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: min(298px, 86%);
  gap: 10px;
  overflow-x: auto;
  padding-bottom: 6px;
  scrollbar-width: thin;
  scroll-snap-type: inline proximity;
}
.cw-card {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  scroll-snap-align: start;
  box-shadow: var(--shadow-sm);
  transition:
    border-color var(--dur-2) var(--ease-out),
    background-color var(--dur-2) var(--ease-out),
    transform var(--dur-2) var(--ease-out);
}
.cw-card:hover {
  border-color: var(--accent-line);
  background: var(--panel);
  transform: translateY(-1px);
}
.cw-link {
  display: grid;
  align-items: center;
  grid-template-columns: 102px minmax(0, 1fr);
  padding: 6px;
  gap: 10px;
  border-radius: var(--radius-md);
}
.cw-link:focus-visible {
  outline-offset: -2px;
}
.cw-poster {
  position: relative;
  aspect-ratio: var(--poster-ratio);
  border-radius: var(--radius-sm);
  overflow: hidden;
  background: var(--panel);
  border: 1px solid var(--border-subtle);
}
.cw-poster :deep(img),
.cw-poster :deep(.cover-placeholder) {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: fill;
}
.cw-poster :deep(.cover-placeholder) {
  padding: 0;
}
.cw-poster :deep(.glyph) {
  font-size: 26px;
}
.cw-play-badge {
  position: absolute;
  left: 5px;
  bottom: 7px;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: var(--accent);
  color: var(--on-accent);
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.35);
  transition: transform var(--dur-2) var(--ease-out);
}
.cw-card:hover .cw-play-badge {
  transform: scale(1.08);
}
.cw-time {
  display: block;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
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
  min-width: 0;
  overflow: hidden;
}
.cw-name {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.4;
  color: var(--text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.cw-dismiss {
  width: 44px;
  height: 44px;
  padding: 0;
  border-radius: 8px;
  border: 0;
  background: transparent;
  color: var(--muted);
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
  background: var(--panel-hover);
  color: var(--text);
}
@media (hover: none) {
  .cw-dismiss {
    opacity: 1;
  }
}
@media (max-width: 640px) {
  .cw-section {
    margin-bottom: 10px;
  }
  .cw-rail {
    grid-auto-columns: min(262px, 88%);
  }
  .cw-link {
    grid-template-columns: 80px minmax(0, 1fr);
    padding: 5px;
    gap: 8px;
  }
  .cw-dismiss {
    opacity: 1;
  }
}
@media (max-width: 640px) and (max-height: 620px) {
  .cw-section {
    margin-bottom: 6px;
  }
  .cw-link {
    grid-template-columns: 54px minmax(0, 1fr);
  }
}
</style>
