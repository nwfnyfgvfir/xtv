<script setup lang="ts">
import { computed, ref } from 'vue'
import type { MediaListItem } from '@/api/types'
import { mediaImageCandidates } from '@/utils/imageCandidates'
import AppIcon from './AppIcon.vue'

const props = defineProps<{
  items: MediaListItem[]
  libraryName: string
}>()
const emit = defineEmits<{ browse: [] }>()

// Use the library response as-is. A refresh can change the order while a
// viewer is browsing, so keep the selection by id rather than array index.
const selected = ref<number>()
const failed = ref(new Set<string>())
const slides = computed(() => {
  const withArt = props.items.filter(item =>
    mediaImageCandidates(item).some(url => url?.trim() && !failed.value.has(url)),
  )
  const widescreen = withArt.filter(item =>
    [item.backdrop_url, item.backdrop_local_url].some(url => url?.trim() && !failed.value.has(url)),
  )
  return (widescreen.length ? widescreen : withArt).slice(0, 5)
})
const index = computed(() => Math.max(0, slides.value.findIndex(item => item.id === selected.value)))
const film = computed(() => slides.value[index.value])
const title = computed(() => film.value?.title?.trim() || film.value?.number || film.value?.filename || '')
const backdrops = computed(() => [film.value?.backdrop_url, film.value?.backdrop_local_url])
const src = computed(() =>
  [...backdrops.value, ...mediaImageCandidates(film.value)]
    .find(url => url?.trim() && !failed.value.has(url)) || '',
)
const isBackdrop = computed(() => backdrops.value.includes(src.value))

function change(step: number) {
  const count = slides.value.length
  selected.value = slides.value[(index.value + step + count) % count]?.id
}

let start: Touch | undefined
function onTouchEnd(event: TouchEvent) {
  const end = event.changedTouches[0]
  if (!start || !end || event.touches.length) return
  const dx = end.clientX - start.clientX
  const dy = end.clientY - start.clientY
  if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.5) change(dx < 0 ? 1 : -1)
  start = undefined
}
</script>

<template>
  <section
    v-if="film && src"
    class="cinema-stage spotlight"
    :class="{ 'poster-mode': !isBackdrop }"
    aria-label="影片展映"
    aria-roledescription="轮播"
    @keydown.left.exact.prevent="change(-1)"
    @keydown.right.exact.prevent="change(1)"
    @touchstart.passive="start = $event.touches.length === 1 ? $event.touches[0] : undefined"
    @touchend.passive="onTouchEnd"
  >
    <div class="scenery">
      <img
        :key="src"
        :src="src"
        alt=""
        fetchpriority="high"
        @error="failed.add(src)"
      />
    </div>
    <div class="feature-info">
      <button class="collection" type="button" @click="emit('browse')">
        <span>{{ libraryName }}</span><AppIcon name="down" :size="16" />
      </button>
      <div aria-live="polite" aria-atomic="true">
        <h2 :title="title" :class="{ long: title.length > 12 }">{{ title }}</h2>
        <div class="facts">
          <span v-if="film.score != null" class="score"><AppIcon name="star" :size="15" />{{ film.score.toFixed(1) }}</span>
          <span v-if="film.release_date">{{ film.release_date.slice(0, 4) }}</span>
          <span>{{ film.source_type === 'local' ? '本地视频' : 'STRM 直链' }}</span>
          <span v-if="film.subtitle_flag === 'C'" class="subtitles">中字</span>
        </div>
      </div>
      <div class="feature-actions">
        <router-link class="screen-button" :to="{ path: '/media/' + film.id, query: { autoplay: '1' } }">
          <AppIcon name="play" :size="19" />播放
        </router-link>
        <router-link class="screen-button more" :to="'/media/' + film.id">
          <AppIcon name="info" :size="20" />影片详情
        </router-link>
      </div>
    </div>
    <div v-if="slides.length > 1" class="slide-controls">
      <button type="button" aria-label="上一部影片" @click="change(-1)">
        <AppIcon name="chevron" :size="18" />
      </button>
      <div class="position" aria-hidden="true">
        <span v-for="(slide, i) in slides" :key="slide.id" :class="{ current: i === index }" />
      </div>
      <button type="button" aria-label="下一部影片" @click="change(1)">
        <AppIcon name="chevron" :size="18" />
      </button>
    </div>
  </section>
</template>

<style scoped>
.spotlight {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  min-height: clamp(450px, 66svh, 840px);
  gap: 16px;
  padding-block: calc(var(--topbar-height) + 44px) clamp(42px, 7svh, 90px);
}
.scenery {
  position: absolute;
  inset: 0 0 -12%;
  background: #09090b;
  z-index: -1;
  pointer-events: none;
}
.scenery img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
  object-position: 50% 78%;
  animation: reveal 460ms var(--ease-out);
}
@keyframes reveal {
  from { opacity: 0.35; }
}
.scenery::after {
  content: '';
  position: absolute;
  inset: 0;
  background:
    linear-gradient(0deg, var(--bg) 0%, transparent 25%),
    linear-gradient(0deg, rgb(0 0 0 / 88%), transparent 60%),
    linear-gradient(90deg, rgb(0 0 0 / 64%), transparent 77%);
}
/* Never crop a cover to manufacture a wide still. */
.poster-mode .scenery img {
  position: absolute;
  width: min(68%, 110svh, 1410px);
  height: auto;
  aspect-ratio: var(--poster-ratio);
  object-fit: fill;
  top: 0;
  right: 0;
  max-height: 100%;
  mask-image: linear-gradient(to right, transparent, #000 27%);
}
.feature-info {
  min-width: 0;
  max-width: min(60vw, 850px);
  text-shadow: 0 2px 18px rgb(0 0 0 / 36%);
}
.collection {
  display: flex;
  align-items: center;
  gap: 7px;
  max-width: 100%;
  min-height: 44px;
  padding: 0;
  margin: 0 0 4px;
  border: none;
  background: transparent;
  color: rgb(255 255 255 / 85%);
  font-size: 15px;
  font-weight: 600;
  letter-spacing: .05em;
  cursor: pointer;
}
.collection span {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.collection:hover {
  color: white;
}
h2 {
  margin: 0;
  font-size: clamp(52px, 5.2vw, 96px);
  line-height: 1.15;
  font-weight: 750;
  letter-spacing: -.03em;
  text-wrap: balance;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow-wrap: anywhere;
  overflow: hidden;
}
h2.long {
  font-size: clamp(34px, 3.1vw, 56px);
  line-height: 1.3;
}
.facts,
.feature-actions,
.slide-controls,
.position,
.score {
  display: flex;
  align-items: center;
}
.facts {
  gap: 12px;
  margin: 19px 0 29px;
  color: rgb(255 255 255 / 86%);
  font-size: 14px;
  font-weight: 500;
}
.facts span + span:not(.subtitles)::before {
  content: '·';
  margin-right: 12px;
  opacity: .72;
}
.score {
  gap: 5px;
}
.score .app-icon,
.feature-actions .screen-button:first-child .app-icon {
  fill: currentColor;
}
.subtitles {
  font-size: 11px;
  line-height: 1.45;
  padding: 0 4px;
  border: 1px solid;
  border-radius: 4px;
}
.feature-actions {
  gap: 12px;
}
.screen-button.more,
.slide-controls button {
  color: white;
  background: rgb(255 255 255 / 18%);
  backdrop-filter: blur(20px) saturate(130%);
}
.slide-controls {
  gap: 18px;
  flex: none;
}
.slide-controls button {
  display: grid;
  place-items: center;
  border: 0;
  width: 44px;
  height: 44px;
  border-radius: 50%;
  cursor: pointer;
}
.slide-controls button:first-child svg {
  transform: rotate(180deg);
}
.slide-controls button:hover,
.screen-button.more:hover {
  background: rgb(255 255 255 / 30%);
}
.position {
  gap: 8px;
}
.position span {
  width: 6px;
  height: 6px;
  border-radius: 20px;
  background: rgb(255 255 255 / 40%);
  transition: background-color var(--dur-2), width var(--dur-2);
}
.position .current {
  background: white;
  width: 18px;
}
@media (max-width: 740px) {
  .spotlight {
    flex-direction: column;
    align-items: center;
    justify-content: flex-end;
    min-height: clamp(370px, 61svh, 640px);
    padding-block: calc(var(--topbar-height) + 85px) 15px;
    gap: 9px;
  }
  .scenery::after {
    background:
      linear-gradient(0deg, var(--bg), transparent 24%),
      linear-gradient(0deg, #060608 8%, rgb(0 0 0 / 72%) 35%, transparent 76%);
  }
  .poster-mode .scenery img {
    width: 100%;
    mask-image: linear-gradient(#000 76%, transparent);
  }
  .feature-info {
    text-align: center;
    max-width: 100%;
  }
  .collection {
    margin: auto;
    font-size: 13px;
  }
  h2 {
    font-size: clamp(36px, 9vw, 52px);
  }
  h2.long {
    font-size: 26px;
  }
  .facts,
  .feature-actions {
    justify-content: center;
  }
  .facts {
    font-size: 13px;
    margin: 12px 0 20px;
  }
  .feature-actions {
    gap: 9px;
  }
  .feature-actions .screen-button {
    min-width: 0;
    padding-inline: 20px;
    font-size: 14px;
  }
  .slide-controls {
    gap: 7px;
  }
  :global([data-scheme='light'] .spotlight .slide-controls) {
    color: #fff;
    background: rgb(0 0 0 / 60%);
    border-radius: 30px;
  }
  .slide-controls button {
    background: none;
    backdrop-filter: none;
  }
}
@media (max-height: 480px) and (orientation: landscape) {
  .spotlight {
    display: none;
  }
}
</style>