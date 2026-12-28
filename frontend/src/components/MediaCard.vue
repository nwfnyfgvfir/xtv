<script setup lang="ts">
import type { MediaListItem } from '@/api/types'
import { computed } from 'vue'
import CardFavorite from './CardFavorite.vue'
import CardImage from './CardImage.vue'
import CoverPlaceholder from './CoverPlaceholder.vue'
import AppIcon from './AppIcon.vue'
import { favoriteMedia, unfavoriteMedia } from '@/api/media'
import { rememberListAnchor } from '@/utils/listScrollAnchor'
import { useCoverImage } from '@/composables/useCoverImage'
import { cardImageCandidates } from '@/utils/imageCandidates'

const props = defineProps<{ item: MediaListItem }>()
const emit = defineEmits<{ refreshed: [MediaListItem] }>()
const identifier = computed(() => props.item.number?.trim() || props.item.filename)
const title = computed(() => props.item.title?.trim() || identifier.value)
const showIdentifier = computed(() => identifier.value !== title.value)
// Prefer the complete landscape cover, retaining other artwork as recovery candidates.
const { src: cover, showImage, failed: coverFailed, onError: onImgError } = useCoverImage(() => cardImageCandidates(props.item))
const isChineseSub = computed(() => props.item.subtitle_flag === 'C')
const score = computed(() =>
  typeof props.item.score === 'number' ? props.item.score.toFixed(1) : '',
)
const year = computed(() => (props.item.release_date || '').slice(0, 4))
// Prefer something human-readable over the raw "local"/"strm" token.
const metaText = computed(() => {
  const parts = [year.value, props.item.source_type === 'local' ? '本地' : 'STRM'].filter(Boolean)
  return parts.join(' · ')
})

function onOpen() {
  rememberListAnchor('media', props.item.id)
}
</script>

<template>
  <article class="card collection-card" :data-media-id="item.id">
    <router-link
      :to="`/media/${item.id}`"
      class="card-link"
      :aria-label="showIdentifier ? `查看影片 ${title} · ${identifier}` : `查看影片 ${title}`"
      @click="onOpen"
    >
      <div class="poster" :title="coverFailed ? '图片加载失败，进入详情可重试' : undefined">
        <CardImage
          v-if="showImage"
          :src="cover"
          :alt="title"
          width="300"
          height="200"
          @error="onImgError"
        />
        <CoverPlaceholder
          v-else
          :number="item.number"
          :title="item.title"
          :filename="item.filename"
        />
        <span v-if="isChineseSub" class="tag-sub">中字</span>
        <span v-if="!item.scraped_at" class="tag-pending">待刮削</span>
        <span v-if="score" class="poster-score"><AppIcon name="star" :size="12" />{{ score }}</span>
        <span class="hover-action"><AppIcon name="external" :size="16" />查看详情</span>
      </div>
      <div class="meta">
        <h3 class="title" :title="title">{{ title }}</h3>
        <p class="sub">
          <span v-if="showIdentifier" class="media-number" :title="item.filename">{{ identifier }}</span>
          <span v-if="showIdentifier" aria-hidden="true">·</span>
          <span>{{ metaText }}</span>
        </p>
      </div>
    </router-link>
    <CardFavorite
      :active="item.favorited"
      :save="next => (next ? favoriteMedia : unfavoriteMedia)(item.id)"
      @refreshed="emit('refreshed', $event)"
    />
  </article>
</template>
<style scoped>
.card {
  min-width: 0;
  position: relative;
  align-self: start;
}
.card-link {
  display: block;
  border-radius: var(--radius-card);
}
.poster {
  position: relative;
  overflow: hidden;
  aspect-ratio: var(--poster-ratio);
  background: var(--bg-elevated);
  border-radius: var(--radius-card);
  isolation: isolate;
  box-shadow: var(--shadow-sm);
  transition:
    transform var(--dur-3) var(--ease-out),
    box-shadow var(--dur-3) var(--ease-out);
}
.poster::after {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: inherit;
  box-shadow: var(--poster-ring);
  pointer-events: none;
  z-index: 2;
}
.card-link:hover .poster,
.card-link:focus-visible .poster {
  transform: scale(1.018);
  box-shadow: var(--poster-hover-shadow);
}
.poster > img {
  position: absolute;
  inset: 0;
  display: block;
  width: 100%;
  height: 100%;
  object-fit: fill;
}
.poster > :deep(.cover-placeholder) {
  position: absolute;
  inset: 0;
}
.card-link:focus-visible {
  outline-offset: 5px;
}
.tag-sub,
.tag-pending,
.poster-score {
  position: absolute;
  z-index: 3;
  font-size: 10px;
  font-weight: 600;
  padding: 3px 7px;
  line-height: 1.45;
  border-radius: 5px;
  color: var(--poster-badge-fg);
  background: var(--poster-badge-bg);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
}
.tag-sub {
  top: 9px;
  left: 9px;
  color: var(--poster-sub-fg);
  background: var(--poster-sub-bg);
}
.tag-pending {
  bottom: 9px;
  left: 9px;
  font-weight: 500;
}
.poster-score {
  right: 9px;
  bottom: 9px;
  display: inline-flex;
  gap: 4px;
  align-items: center;
  font-variant-numeric: tabular-nums;
}
.poster-score :deep(svg) {
  color: var(--poster-score-fg);
  fill: var(--poster-score-fg);
}
.hover-action {
  position: absolute;
  z-index: 4;
  left: 50%;
  top: 50%;
  transform: translate(-50%, -40%);
  opacity: 0;
  display: flex;
  align-items: center;
  gap: 7px;
  white-space: nowrap;
  color: var(--poster-hover-fg);
  background: var(--poster-hover-bg);
  border: 1px solid rgba(255, 255, 255, 0.18);
  backdrop-filter: blur(10px);
  -webkit-backdrop-filter: blur(10px);
  padding: 8px 14px;
  border-radius: var(--radius-full);
  font-size: 12px;
  font-weight: 500;
  box-shadow: var(--shadow-md);
  transition:
    opacity var(--dur-2) var(--ease-out),
    transform var(--dur-2) var(--ease-out);
}
.card-link:hover .hover-action,
.card-link:focus-visible .hover-action {
  opacity: 1;
  transform: translate(-50%, -50%);
}
.meta {
  padding: 10px 2px 0;
}
.media-number {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-family: var(--font-mono);
  font-weight: 500;
}
.title {
  color: var(--text);
  font-size: 16px;
  font-weight: 600;
  line-height: 1.45;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  overflow-wrap: anywhere;
  margin: 0;
  transition: color var(--dur-1) var(--ease-out);
}
.card-link:hover .title {
  color: var(--accent);
}
.sub {
  display: flex;
  align-items: baseline;
  gap: 5px;
  color: var(--muted);
  font-size: 12px;
  margin: 5px 0 0;
  white-space: nowrap;
}
/* Align metadata within each library row without reserving an empty title line. */
.library-page .card {
  align-self: stretch;
}
.library-page .card-link,
.library-page .meta {
  display: flex;
  flex-direction: column;
}
.library-page .card-link {
  height: 100%;
}
.library-page .meta {
  flex: 1;
  gap: 4px;
}
.library-page .sub {
  margin-top: auto;
}
@media (min-width: 641px) {
  .library-page .sub {
    font-size: 12px;
  }
}
@media (hover: none) {
  .hover-action {
    display: none;
  }
}
@media (max-width: 640px) {
  .meta {
    padding-top: 8px;
  }
  .title {
    font-size: 14px;
  }
}
</style>
