<script setup lang="ts">
import { computed, onMounted, ref, useId, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import AppIcon from '@/components/AppIcon.vue'
import type { PlayInfo } from '@/api/types'
import { getErrorMessage } from '@/utils/errors'
import {
  type ExternalPlayer,
  buildPlayerHref,
  copyText,
  filterPlayers,
  isMobileBrowser,
  launchScheme,
  loadShowAllPlayers,
  playerIconSrc,
  saveShowAllPlayers,
  toAbsolutePlayUrl,
} from '@/utils/externalPlayers'

const props = defineProps<{
  resolvePlay: () => Promise<PlayInfo>
  name: string
  play?: PlayInfo | null
}>()

const busy = ref(false)
const prefetching = ref(false)
const showAll = ref(loadShowAllPlayers())
const expanded = ref(false)
const playersId = useId()
const absUrl = ref<string | null>(null)
const mobile = isMobileBrowser()

watch(
  () => props.play,
  (v) => {
    if (v) {
      try {
        absUrl.value = toAbsolutePlayUrl(v)
      } catch {
        /* ignore until prefetch */
      }
    }
  },
  { immediate: true },
)

const visiblePlayers = computed(() => filterPlayers(showAll.value))

const playerHrefs = computed(() => {
  const abs = absUrl.value
  if (!abs) return new Map<string, string>()
  const name = props.name || 'video'
  const map = new Map<string, string>()
  for (const p of visiblePlayers.value) {
    map.set(p.icon, buildPlayerHref(p, abs, name))
  }
  return map
})

function toggleShowAll() {
  showAll.value = !showAll.value
  saveShowAllPlayers(showAll.value)
}

async function resolveAbsUrl(): Promise<string> {
  if (absUrl.value) return absUrl.value
  const info = props.play ?? await props.resolvePlay()
  const abs = toAbsolutePlayUrl(info)
  absUrl.value = abs
  return abs
}

/** Prefetch so mobile icon taps stay synchronous (user-gesture) real <a> navigations. */
async function prefetch() {
  if (prefetching.value) return
  if (absUrl.value) return
  prefetching.value = true
  try {
    await resolveAbsUrl()
  } catch (e: unknown) {
    // Soft fail — click will surface error
    console.warn('[ExternalPlayersBar] prefetch failed', e)
  } finally {
    prefetching.value = false
  }
}

onMounted(() => {
  void prefetch()
})

/**
 * Mobile: allow default <a href> navigation so the OS receives a real user gesture
 * (async playMedia after click is blocked by Chrome/Android).
 * Desktop: preventDefault + launchScheme to avoid Chromium mangling potplayer://http://.
 */
function onPlayerClick(e: MouseEvent, player: ExternalPlayer) {
  const href = playerHrefs.value.get(player.icon)
  if (!href || !absUrl.value) {
    e.preventDefault()
    void onLaunchFallback(player)
    return
  }
  if (mobile) {
    // Let the browser follow <a href="intent://..."> / nplayer-... / infuse://...
    ElMessage.info(`正在打开 ${player.name}…`)
    return
  }
  e.preventDefault()
  try {
    launchScheme(href)
    ElMessage.info(
      `正在打开 ${player.name}…若未响应请确认已安装；也可「复制链接」后手动打开`,
    )
  } catch (err: unknown) {
    ElMessage.error(getErrorMessage(err, '打开外部播放器失败'))
  }
}

async function onLaunchFallback(player: ExternalPlayer) {
  if (busy.value) return
  busy.value = true
  try {
    const abs = await resolveAbsUrl()
    const href = buildPlayerHref(player, abs, props.name || 'video')
    if (mobile) {
      // Last resort after async — often blocked; still try + show link
      launchScheme(href)
      ElMessage.warning(
        `若未打开 ${player.name}，请用「复制链接」在播放器中粘贴打开`,
      )
    } else {
      launchScheme(href)
      ElMessage.info(`正在打开 ${player.name}…`)
    }
  } catch (e: unknown) {
    ElMessage.error(getErrorMessage(e, '打开外部播放器失败'))
  } finally {
    busy.value = false
  }
}

async function showUrlFallback(abs: string, title = '播放链接') {
  try {
    await ElMessageBox.alert(abs, title, {
      confirmButtonText: '关闭',
      closeOnClickModal: true,
      dangerouslyUseHTMLString: false,
    })
  } catch {
    /* dismissed */
  }
}

async function onCopy() {
  if (busy.value) return
  busy.value = true
  try {
    const abs = await resolveAbsUrl()
    try {
      await copyText(abs)
      ElMessage.success('播放链接已复制')
    } catch {
      ElMessage.warning('当前环境无法自动复制，请手动选择下方链接')
      await showUrlFallback(abs)
    }
  } catch (e: unknown) {
    ElMessage.error(getErrorMessage(e, '获取播放链接失败'))
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="external-players" :class="{ busy: busy || prefetching }">
    <button
      type="button"
      class="ep-disclosure"
      aria-label="外部播放"
      title="外部播放"
      :aria-expanded="expanded"
      :aria-controls="expanded ? playersId : undefined"
      @click="expanded = !expanded"
    >
      <AppIcon name="external" :size="20" />
    </button>
    <div v-if="expanded" :id="playersId" class="ep-content">
      <div class="ep-toolbar">
        <span class="ep-label">外部播放</span>
        <span v-if="prefetching && !absUrl" class="ep-status">准备地址…</span>
        <button type="button" class="ep-action" :disabled="busy" @click="onCopy">复制链接</button>
        <button
          type="button"
          class="ep-toggle"
          :aria-pressed="showAll"
          :title="showAll ? '仅显示本平台播放器' : '显示全部播放器'"
          @click="toggleShowAll"
        >
          <svg
            class="ep-arrow"
            :class="{ open: showAll }"
            viewBox="0 0 24 24"
            width="18"
            height="18"
            aria-hidden="true"
          >
            <path
              fill="currentColor"
              d="M8.59 16.59L13.17 12 8.59 7.41 10 6l6 6-6 6-1.41-1.41z"
            />
          </svg>
          <span class="ep-toggle-text">{{ showAll ? '收起' : '全部' }}</span>
        </button>
      </div>
      <div class="ep-icons" role="list" aria-label="外部播放器">
        <!--
          Real <a href> so mobile Chrome keeps user-gesture for intent:// / nplayer- / etc.
          href is empty until prefetch finishes; click then falls back with a tip.
        -->
        <a
          v-for="p in visiblePlayers"
          :key="p.icon"
          class="ep-icon-btn"
          role="listitem"
          :title="p.name"
          :aria-label="p.name"
          :href="playerHrefs.get(p.icon) || undefined"
          :class="{ disabled: busy || (!absUrl && prefetching) }"
          @click="onPlayerClick($event, p)"
        >
          <img :src="playerIconSrc(p.icon)" :alt="p.name" width="32" height="32" draggable="false" />
        </a>
      </div>
    </div>
  </div>
</template>

<style scoped>
.external-players { display: contents }
.ep-content {
  grid-column: 1 / -1;
  padding: 16px;
  border-radius: 16px;
  color: var(--text);
  background: var(--panel);
}
.ep-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2) var(--space-3);
  margin-bottom: var(--space-3);
}
.ep-label {
  font-size: var(--text-2xs);
  font-weight: 600;
  letter-spacing: var(--tracking-widest);
  text-transform: uppercase;
  color: var(--muted);
}
.ep-status {
  font-size: var(--text-xs);
  color: var(--faint);
}
.ep-action,
.ep-toggle {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  min-height: 44px;
  padding: 0 var(--space-3);
  border-radius: var(--radius-full);
  border: 1px solid var(--border);
  background: var(--panel);
  color: var(--text-soft);
  font-size: var(--text-xs);
  font-weight: 500;
  cursor: pointer;
  transition:
    border-color var(--dur-2) var(--ease-out),
    color var(--dur-2) var(--ease-out),
    background-color var(--dur-2) var(--ease-out);
}
.ep-action:hover:not(:disabled),
.ep-toggle:hover {
  border-color: var(--accent-line);
  color: var(--accent);
  background: var(--accent-soft);
}
.ep-action:disabled {
  opacity: 0.6;
  cursor: wait;
}
.ep-toggle[aria-pressed='true'] {
  border-color: var(--accent-line);
  color: var(--accent);
  background: var(--accent-soft);
}
.ep-arrow {
  transition: transform var(--dur-2) var(--ease-out);
  flex-shrink: 0;
}
.ep-arrow.open {
  transform: rotate(180deg);
}
.ep-icons {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  justify-content: flex-start;
}
.ep-icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 46px;
  height: 46px;
  padding: 0;
  border: 1px solid transparent;
  border-radius: var(--radius-md);
  background: transparent;
  cursor: pointer;
  text-decoration: none;
  color: inherit;
  -webkit-touch-callout: none;
  transition:
    transform var(--dur-2) var(--ease-out),
    border-color var(--dur-2) var(--ease-out),
    background-color var(--dur-2) var(--ease-out);
}
.ep-icon-btn img {
  width: 32px;
  height: 32px;
  object-fit: contain;
  border-radius: var(--radius-xs);
  pointer-events: none;
}
.ep-icon-btn:hover:not(.disabled) {
  transform: translateY(-1px) scale(1.06);
  border-color: var(--accent-line);
  background: var(--accent-soft);
}
.ep-icon-btn.disabled {
  opacity: 0.55;
  cursor: wait;
  pointer-events: none;
}
</style>
