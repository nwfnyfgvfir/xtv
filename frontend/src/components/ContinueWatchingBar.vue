<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'
import CoverPlaceholder from './CoverPlaceholder.vue'
import FallbackImage from './FallbackImage.vue'
import type { ContinueWatchingItem } from '@/api/types'
import { formatTime } from '@/utils/format'
import { cardImageCandidates } from '@/utils/imageCandidates'

const props = defineProps<{
  items: ContinueWatchingItem[]
  hidingId: number | null
}>()

const emit = defineEmits<{
  hide: [mediaId: number]
  viewAll: []
}>()

const rail = ref<HTMLElement>()
const canGoBack = ref(false)
const canGoForward = ref(false)
let observer: ResizeObserver | undefined

function syncRail() {
  const el = rail.value
  if (!el) return
  canGoBack.value = el.scrollLeft > 1
  canGoForward.value = el.scrollWidth - el.clientWidth - el.scrollLeft > 1
}

function scrollRail(direction: number) {
  const el = rail.value
  if (el) el.scrollBy({ left: direction * el.clientWidth })
}

onMounted(() => {
  observer = new ResizeObserver(syncRail)
  if (rail.value) observer.observe(rail.value)
})
onBeforeUnmount(() => observer?.disconnect())
watch(() => props.items.length, syncRail, { flush: 'post' })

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
      <h2>继续观看</h2>
      <div class="cw-actions">
        <template v-if="canGoBack || canGoForward">
          <button class="cw-step" type="button" aria-label="上一组继续观看" :disabled="!canGoBack" @click="scrollRail(-1)">
            <AppIcon name="chevron" :size="16" />
          </button>
          <button class="cw-step" type="button" aria-label="下一组继续观看" :disabled="!canGoForward" @click="scrollRail(1)">
            <AppIcon name="chevron" :size="16" />
          </button>
        </template>
        <button type="button" class="cw-more" aria-label="查看全部观看中的影片" @click="emit('viewAll')">
          查看全部 <AppIcon name="chevron" :size="13" />
        </button>
      </div>
    </div>

    <div ref="rail" class="cw-rail" @scroll.passive="syncRail">
      <article v-for="item in items" :key="item.id" class="cw-card" :data-continue-id="item.id">
        <router-link
          :to="{ path: `/media/${item.id}`, query: { autoplay: '1' } }"
          class="cw-link"
          :aria-label="`继续播放 ${item.title || item.number || item.filename}，${progressLabel(item)}`"
        >
          <div class="cw-poster">
            <FallbackImage
              class="cw-img"
              card
              :urls="cardImageCandidates(item)"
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
  container-type: inline-size;
  margin-bottom: 32px;
}
.cw-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
}
.cw-header h2 {
  margin: 0;
  font-size: clamp(20px, 1.65vw, 27px);
  font-weight: 650;
  letter-spacing: -0.02em;
}
.cw-actions {
  display: flex;
  align-items: center;
}
.cw-step,
.cw-more {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  border: 0;
  background: transparent;
  color: var(--muted);
  font-size: 14px;
  cursor: pointer;
  padding: 4px 6px;
  border-radius: 6px;
  min-height: 44px;
}
.cw-step {
  width: 44px;
}
.cw-step:first-child .app-icon {
  transform: rotate(180deg);
}
.cw-step:disabled {
  opacity: 0.4;
  cursor: default;
}
.cw-step:hover:not(:disabled),
.cw-more:hover {
  color: var(--accent);
  background: var(--accent-soft);
}
.cw-rail {
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: min(262px, 88%);
  gap: 10px;
  overflow-x: auto;
  padding-block: 1px;
  scrollbar-width: none;
  scroll-snap-type: inline mandatory;
}
@media (prefers-reduced-motion: no-preference) {
  .cw-rail {
    scroll-behavior: smooth;
  }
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
  grid-template-columns: min(84px, 42%) minmax(0, 1fr);
  padding: 6px;
  gap: 8px;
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
  background: white;
  color: #161619;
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
  background: white;
}
.cw-meta {
  min-width: 0;
  overflow: hidden;
}
.cw-name {
  margin: 0 0 3px;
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
.cw-play-badge .app-icon {
  fill: currentColor;
}
@media (min-height: 481px) and (min-width: 641px), (min-height: 730px) {
  .cw-rail {
    gap: 16px;
    grid-auto-columns: min(245px, 65%);
  }
  @container (min-width: 450px) {
    .cw-rail { grid-auto-columns: calc((100% - 16px) / 2); }
  }
  @container (min-width: 660px) {
    .cw-rail { grid-auto-columns: calc((100% - 32px) / 3); }
  }
  @container (min-width: 940px) {
    .cw-rail { grid-auto-columns: calc((100% - 48px) / 4); }
  }
  @container (min-width: 1170px) {
    .cw-rail { grid-auto-columns: calc((100% - 64px) / 5); }
  }
  @container (min-width: 1510px) {
    .cw-rail { grid-auto-columns: calc((100% - 80px) / 6); }
  }
  .cw-card,
  .cw-card:hover {
    display: block;
    position: relative;
    min-width: 0;
    border: none;
    box-shadow: none;
    background: none;
    transform: none;
  }
  .cw-card .cw-link {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 0;
    position: relative;
    padding: 0;
  }
  .cw-meta {
    display: contents;
  }
  .cw-poster {
    grid-area: 1 / 1;
    border: none;
    border-radius: var(--radius-card);
    box-shadow: var(--poster-ring);
  }
  .cw-poster::after {
    content: '';
    position: absolute;
    inset: 0;
    background: linear-gradient(transparent 50%, rgb(0 0 0 / 66%));
    box-shadow: var(--poster-ring);
    border-radius: inherit;
  }
  .cw-play-badge {
    z-index: 1;
    bottom: 23px;
    left: 14px;
    width: 28px;
    height: 28px;
    background: rgb(255 255 255 / 94%);
  }
  .cw-progress-track {
    z-index: 1;
    left: 14px;
    right: 14px;
    bottom: 12px;
    border-radius: 4px;
    overflow: hidden;
    background: rgb(255 255 255 / 38%);
  }
  .cw-time {
    grid-area: 1 / 1;
    position: relative;
    align-self: end;
    margin: 0 10px 27px 50px;
    color: white;
    font-family: var(--font-body);
    font-variant-numeric: tabular-nums;
    font-size: 12px;
    text-shadow: 0 1px 4px #000;
  }
  .cw-name {
    margin: 0;
    padding: 9px 1px 0;
    line-height: 22px;
    font-size: 15px;
  }
  .cw-card:hover .cw-name {
    color: var(--accent);
  }
  .cw-dismiss {
    position: absolute;
    top: 0;
    right: 0;
    color: white;
  }
  .cw-dismiss .app-icon {
    box-sizing: content-box;
    padding: 6px;
    background: rgb(0 0 0 / 52%);
    border-radius: 50%;
    backdrop-filter: blur(12px);
  }
  .cw-dismiss:hover {
    background: transparent;
    color: white;
  }
}
@media (hover: none), (any-pointer: coarse) {
  .cw-dismiss {
    opacity: 1;
  }
}
@media (max-width: 640px) {
  .cw-section {
    margin-bottom: 14px;
  }
  .cw-header {
    margin-bottom: 3px;
  }
  .cw-header h2 {
    font-size: 18px;
  }
  .cw-link {
    grid-template-columns: 80px minmax(0, 1fr);
    padding: 5px;
  }
  .cw-dismiss {
    opacity: 1;
  }
}
@media (max-width: 640px) and (max-height: 620px), (max-height: 480px) {
  .cw-link {
    grid-template-columns: 54px minmax(0, 1fr);
  }
}
@media (max-width: 520px) and (hover: none) {
  .cw-step {
    display: none;
  }
}
@media (min-width: 520px) and (max-width: 999px) and (max-height: 480px) {
  .cw-section {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto;
    align-items: center;
    gap: 8px;
    margin-bottom: 6px;
  }
  .cw-header {
    display: contents;
  }
  .cw-actions {
    grid-area: 1 / 3;
  }
  .cw-rail {
    grid-area: 1 / 2;
    grid-auto-columns: 100%;
  }
  @container (min-width: 740px) {
    .cw-rail { grid-auto-columns: calc((100% - 10px) / 2); }
  }
}
</style>
