<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import Artplayer from 'artplayer'
import AppIcon from '@/components/AppIcon.vue'
import { putProgress, startPlaybackSession } from '@/api/media'
import type { PlaybackSession, PlayInfo, ProgressUpdate, SubtitleTrack } from '@/api/types'
import { useAuth } from '@/composables/useAuth'
import { usePlaybackRecovery } from '@/composables/usePlaybackRecovery'
import { useTheme } from '@/composables/useTheme'
import { formatTime } from '@/utils/format'

const { authHeader } = useAuth()
const { currentTheme } = useTheme()

const props = withDefaults(
  defineProps<{
    /** Omit for read-only file previews, including videos outside any library. */
    mediaId?: number
    src: string
    resumePosition: number
    resolvePlay: () => Promise<PlayInfo>
    autoplay?: boolean
    subtitles?: SubtitleTrack[]
  }>(),
  { subtitles: () => [] },
)
const { playbackStatus, monitorPlayback } = usePlaybackRecovery(() => props.resolvePlay())
const containerRef = ref<HTMLDivElement | null>(null)
let player: Artplayer | null = null
let timer: number | undefined
const lockTarget = shallowRef<HTMLElement>()
const playerRoot = shallowRef<HTMLElement>()
const lockButton = ref<HTMLButtonElement>()
const unlockButton = ref<HTMLButtonElement>()
const screenLocked = ref(false)
const unlockVisible = ref(false)
let unlockTimer: number | undefined
let gestureLayerEl: HTMLElement | null = null

const DBLCLICK_MS = 300
const UNLOCK_HIDE_MS = 2400
const HOLD_MS = 450
const HOLD_RATE = 2
const DRAG_THRESHOLD_PX = 8
const SEEK_RATIO = 0.5
// Artplayer default is 3000ms; too short after single-tap show.
const CONTROL_HIDE_MS = 6000

type DragState = {
  pointerId: number
  startX: number
  startY: number
  startTime: number
  width: number
  dragging: boolean
  holdRate?: number
}

type MutableLockPlayer = Artplayer & { isLock: boolean }

let drag: DragState | null = null
let lastTapAt = 0
let lastTapX = 0
let singleTapTimer: number | undefined
let holdTimer: number | undefined
// Snapshot at pointerdown so deferred single-tap is not flipped by desktop-path
// mousemove (tablets often synthesize mousemove → Artplayer show=true before toggle).
let controlsVisibleOnPointerDown = false
const gestureCleanups: Array<() => void> = []

function isPlayerLocked(art: Artplayer | null): boolean {
  if (!art) return false
  if (art.isLock) return true
  try {
    return art.template.$player.classList.contains('art-lock')
  } catch {
    return false
  }
}

function setPlayerLock(art: Artplayer, locked: boolean) {
  const mutable = art as MutableLockPlayer
  try {
    const root = art.template.$player
    if (locked) root.classList.add('art-lock')
    else root.classList.remove('art-lock')
  } catch {
    /* ignore */
  }
  mutable.isLock = locked
  art.emit('lock', locked)
}

function revealUnlock() {
  window.clearTimeout(unlockTimer)
  unlockVisible.value = true
  unlockTimer = window.setTimeout(() => { unlockVisible.value = false }, UNLOCK_HIDE_MS)
}

function toggleLock(event: MouseEvent) {
  if (!player) return
  const lock = !isPlayerLocked(player)
  setPlayerLock(player, lock)
  if (event.detail === 0) {
    void nextTick(() => (lock ? unlockButton : lockButton).value?.focus({ preventScroll: true }))
  }
}

function clearSingleTapTimer() {
  if (singleTapTimer != null) {
    window.clearTimeout(singleTapTimer)
    singleTapTimer = undefined
  }
}

function applySingleTapControls() {
  if (!player || isPlayerLocked(player)) return
  // Use visibility at pointerdown, not live state — on desktop-classified tablets a
  // compatibility mousemove may already have forced show=true before this runs.
  const next = !controlsVisibleOnPointerDown
  try {
    player.controls.show = next
  } catch {
    /* ignore */
  }
}

function clearGestureCleanups() {
  clearSingleTapTimer()
  while (gestureCleanups.length) {
    const fn = gestureCleanups.pop()
    try {
      fn?.()
    } catch {
      /* ignore */
    }
  }
}

function clamp(n: number, min: number, max: number) {
  return Math.min(max, Math.max(min, n))
}

type ProgressPosition = Pick<ProgressUpdate, 'position_sec' | 'duration_sec' | 'completed'>
type PlayerProgress = {
  mediaId: number
  sessionId?: string
  opening?: Promise<PlaybackSession>
  sequence: number
  last?: ProgressPosition
  saving?: 'normal' | 'keepalive'
}

let progress: PlayerProgress | undefined

function isNearCompletion(pos: number, dur: number): boolean {
  return Number.isFinite(dur) && dur > 60 && (pos / dur >= 0.97 || dur - pos <= 10)
}

function openPlaybackSession(state: PlayerProgress) {
  state.opening ??= startPlaybackSession(state.mediaId)
    .then((session) => {
      state.sessionId = session.session_id
      return session
    })
    .catch((error) => {
      state.opening = undefined
      throw error
    })
  return state.opening
}

function preparePlayback(art: Artplayer, state: PlayerProgress) {
  // Open the write session alongside media loading. A late response is still
  // needed for saves, but must never pull a playing video back to an old point.
  let position = props.resumePosition
  void openPlaybackSession(state).then((session) => {
    if (!art.isReady) position = session.position_sec
  }).catch(() => {
    // The next save retries the session. The detail response already has progress.
  })
  function restorePosition() {
    if (player !== art || state.sequence || art.currentTime >= 1) return
    if (position < 5 || position >= art.duration) return
    art.currentTime = position
    state.last = { position_sec: position, duration_sec: art.duration, completed: false }
  }
  // On a range-capable source we can skip decoding the opening frames.
  // Some sources only expose their seekable timeline at canplay.
  art.on('video:loadedmetadata', () => {
    if (!art.isReady && art.video.seekable.length) restorePosition()
  })
  art.once('ready', () => {
    if (player !== art) return
    restorePosition()
  })
}

function save(opts?: { keepalive?: boolean; completed?: boolean }) {
  const state = progress
  if (!state || !player) return
  // Replacing a failed source temporarily resets currentTime to zero.
  if (player.template.$video.readyState === HTMLMediaElement.HAVE_NOTHING) return
  const keepalive = opts?.keepalive && typeof fetch !== 'undefined'
  const t = player.currentTime
  const d = player.duration
  const completed = Boolean(opts?.completed || player.template.$video.ended || isNearCompletion(t, d))
  if (!completed && (!Number.isFinite(t) || t < 0 || (t === 0 && !state.last?.position_sec))) return
  const position: ProgressPosition = {
    position_sec: completed ? 0 : t,
    duration_sec: completed || !Number.isFinite(d) || d <= 0 ? undefined : d,
    completed,
  }
  const last = state.last
  const unchanged = last && last.completed === completed &&
    Math.abs(position.position_sec - last.position_sec) < 1 &&
    (position.duration_sec === undefined || Math.abs(position.duration_sec - (last.duration_sec ?? -1)) < 1)
  if (unchanged && !(keepalive && state.saving === 'normal')) return

  const sequence = ++state.sequence
  state.last = position
  state.saving = keepalive ? 'keepalive' : 'normal'
  const send = async (sessionId: string) => {
    if (sequence !== state.sequence) return
    const payload = { ...position, session_id: sessionId, sequence }
    if (!keepalive) {
      await putProgress(state.mediaId, payload)
      return
    }
    const response = await fetch(`/api/media/${state.mediaId}/progress`, {
      method: 'PUT',
      keepalive: true,
      headers: {
        'Content-Type': 'application/json',
        ...authHeader(),
      },
      body: JSON.stringify(payload),
    })
    if (!response.ok) throw new Error(`保存播放进度失败（${response.status}）`)
  }
  const request = state.sessionId
    ? send(state.sessionId)
    : openPlaybackSession(state).then((session) => send(session.session_id))
  void request.catch(() => {
    if (sequence === state.sequence) state.last = undefined
  }).finally(() => {
    if (sequence === state.sequence) state.saving = undefined
  })
}

function onPageHide() {
  cancelGesture()
  save({ keepalive: true })
}

function onVisibilityFlush() {
  if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
    onPageHide()
  }
}

function rememberPlaybackSettings(art: Artplayer) {
  const { storage, video } = art
  const rate = storage.get('playbackRate')
  if (typeof rate === 'number' && Artplayer.PLAYBACK_RATE.includes(rate)) {
    video.defaultPlaybackRate = video.playbackRate = rate
  }
  art.on('video:ratechange', () => {
    const next = video.playbackRate
    if (drag?.holdRate !== undefined || !Artplayer.PLAYBACK_RATE.includes(next)) return
    if (next !== video.defaultPlaybackRate) {
      video.defaultPlaybackRate = next
      storage.set('playbackRate', next)
    }
  })

  // Keep the last audible volume so unmuting also works without a slider.
  video.muted = storage.get('muted') === true
  art.on('video:volumechange', () => {
    const muted = video.muted || video.volume === 0
    if (video.volume > 0 && video.volume !== storage.get('volume')) storage.set('volume', video.volume)
    if (muted !== storage.get('muted')) storage.set('muted', muted)
  })
}

function setPlayedBar(next: number, duration: number) {
  if (!player || !(duration > 0)) return
  const ratio = clamp(next / duration, 0, 1)
  try {
    // ArtPlayer progress UI listens to setBar; keep bar in sync during custom seek.
    player.emit('setBar', 'played', ratio)
  } catch {
    /* ignore */
  }
}

function commitSeek(next: number) {
  if (!player || isPlayerLocked(player)) return
  const duration = Number.isFinite(player.duration) ? player.duration : 0
  if (!(duration > 0)) return
  const t = clamp(next, 0, duration)
  try {
    // Prefer seek setter (drives events); fall back to currentTime.
    ;(player as Artplayer & { seek?: number }).seek = t
  } catch {
    player.currentTime = t
  }
  setPlayedBar(t, duration)
  try {
    player.notice.show = `${formatTime(t)} / ${formatTime(duration)}`
  } catch {
    /* ignore */
  }
}

function seekOrToggleByX(clientX: number, target: HTMLElement) {
  if (!player || isPlayerLocked(player)) return
  const rect = target.getBoundingClientRect()
  const ratio = rect.width > 0 ? (clientX - rect.left) / rect.width : 0.5
  if (ratio < 0.4) {
    commitSeek(Math.max(0, (player.currentTime || 0) - 10))
  } else if (ratio > 0.6) {
    const duration = Number.isFinite(player.duration) ? player.duration : 1e9
    commitSeek(Math.min(duration, (player.currentTime || 0) + 10))
  } else {
    player.toggle()
  }
}

function cancelGesture() {
  window.clearTimeout(holdTimer)
  clearSingleTapTimer()
  lastTapAt = 0
  const active = drag
  drag = null
  if (!active) return
  if (gestureLayerEl?.hasPointerCapture(active.pointerId)) {
    gestureLayerEl.releasePointerCapture(active.pointerId)
  }
  if (!player) return
  if (active.holdRate !== undefined) player.playbackRate = active.holdRate
  if (active.dragging) {
    setPlayedBar(player.currentTime, player.duration)
    player.notice.show = false
  }
}

function bindGestureLayer(el: HTMLElement) {
  el.style.touchAction = 'pan-y'
  el.style.userSelect = 'none'
  el.style.setProperty('-webkit-touch-callout', 'none')
  ;(el.style as CSSStyleDeclaration & { webkitUserSelect?: string }).webkitUserSelect = 'none'

  const onPointerDown = (e: PointerEvent) => {
    if (!player || e.button !== 0) return
    if (isPlayerLocked(player)) {
      e.preventDefault()
      e.stopPropagation()
      return
    }
    if (drag || !e.isPrimary) {
      cancelGesture()
      return
    }
    try {
      controlsVisibleOnPointerDown = Boolean(player.controls.show)
    } catch {
      controlsVisibleOnPointerDown = false
    }
    const rect = el.getBoundingClientRect()
    drag = {
      pointerId: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      startTime: player.currentTime || 0,
      width: rect.width || 1,
      dragging: false,
    }
    if (!player.video.paused) {
      holdTimer = window.setTimeout(() => {
        if (!player || !drag || drag.dragging || player.video.paused || isPlayerLocked(player)) return
        clearSingleTapTimer()
        lastTapAt = 0
        drag.holdRate = player.playbackRate
        player.playbackRate = HOLD_RATE
      }, HOLD_MS)
    }
    try {
      el.setPointerCapture(e.pointerId)
    } catch {
      /* ignore */
    }
  }

  const onPointerMove = (e: PointerEvent) => {
    if (!player || !drag || e.pointerId !== drag.pointerId) return
    if (isPlayerLocked(player) || drag.holdRate !== undefined) {
      e.preventDefault()
      e.stopPropagation()
      return
    }
    const dx = e.clientX - drag.startX
    const dy = e.clientY - drag.startY
    if (!drag.dragging) {
      if (Math.abs(dx) < DRAG_THRESHOLD_PX && Math.abs(dy) < DRAG_THRESHOLD_PX) return
      window.clearTimeout(holdTimer)
      // Prefer horizontal swipe for seek
      if (Math.abs(dx) < Math.abs(dy)) {
        cancelGesture()
        return
      }
      drag.dragging = true
      lastTapAt = 0
      clearSingleTapTimer()
    }
    e.preventDefault()
    const duration = Number.isFinite(player.duration) ? player.duration : 0
    if (!(duration > 0)) return
    const delta = (dx / drag.width) * duration * SEEK_RATIO
    const next = clamp(drag.startTime + delta, 0, duration)
    // Optimistic UI only while dragging — avoid thrashing media seek on remote streams.
    setPlayedBar(next, duration)
    try {
      player.notice.show = `${formatTime(next)} / ${formatTime(duration)}`
    } catch {
      /* ignore */
    }
  }

  const cancelPointer = (e: PointerEvent) => {
    if (drag?.pointerId === e.pointerId) cancelGesture()
  }

  const endPointer = (e: PointerEvent) => {
    if (!drag || e.pointerId !== drag.pointerId) return
    window.clearTimeout(holdTimer)
    if (isPlayerLocked(player) || drag.holdRate !== undefined) {
      e.preventDefault()
      e.stopPropagation()
      cancelGesture()
      return
    }
    const wasDrag = drag.dragging
    const clientX = e.clientX
    const startTime = drag.startTime
    const width = drag.width
    const startX = drag.startX
    drag = null
    try {
      el.releasePointerCapture(e.pointerId)
    } catch {
      /* ignore */
    }
    if (wasDrag) {
      const duration = player && Number.isFinite(player.duration) ? player.duration : 0
      if (player && duration > 0) {
        const dx = clientX - startX
        const delta = (dx / width) * duration * SEEK_RATIO
        commitSeek(startTime + delta)
      }
      lastTapAt = 0
      clearSingleTapTimer()
      return
    }
    // Deferred single-tap toggles controls; second tap within DBLCLICK_MS seeks/plays.
    const now = Date.now()
    if (now - lastTapAt <= DBLCLICK_MS && Math.abs(clientX - lastTapX) < 40) {
      clearSingleTapTimer()
      lastTapAt = 0
      seekOrToggleByX(clientX, el)
    } else {
      lastTapAt = now
      lastTapX = clientX
      clearSingleTapTimer()
      singleTapTimer = window.setTimeout(() => {
        singleTapTimer = undefined
        lastTapAt = 0
        applySingleTapControls()
      }, DBLCLICK_MS)
    }
  }

  const onClick = (e: MouseEvent) => {
    // Always own clicks on the gesture layer (including while locked) so they
    // never bubble/fall through to Artplayer's $video click → toggle.
    e.preventDefault()
    e.stopPropagation()
    // Wait for the tap to finish before showing the button under the pointer.
    if (isPlayerLocked(player)) revealUnlock()
  }

  el.addEventListener('pointerdown', onPointerDown)
  el.addEventListener('pointermove', onPointerMove)
  el.addEventListener('pointerup', endPointer)
  el.addEventListener('pointercancel', cancelPointer)
  el.addEventListener('lostpointercapture', cancelPointer)
  el.addEventListener('click', onClick)
  window.addEventListener('blur', cancelGesture)

  gestureCleanups.push(() => {
    el.removeEventListener('pointerdown', onPointerDown)
    el.removeEventListener('pointermove', onPointerMove)
    el.removeEventListener('pointerup', endPointer)
    el.removeEventListener('pointercancel', cancelPointer)
    el.removeEventListener('lostpointercapture', cancelPointer)
    el.removeEventListener('click', onClick)
    window.removeEventListener('blur', cancelGesture)
  })
}

// Web fullscreen moves the player to <body>. Exit it before a parent dialog
// consumes Escape, even when focus is on a button outside the player.
function exitWebFullscreen(event: KeyboardEvent) {
  if (event.key !== 'Escape' || !player?.fullscreenWeb) return
  event.preventDefault()
  event.stopPropagation()
  player.fullscreenWeb = false
}

function destroy() {
  cancelGesture()
  clearGestureCleanups()
  window.clearTimeout(unlockTimer)
  lockTarget.value = undefined
  playerRoot.value = undefined
  screenLocked.value = false
  gestureLayerEl = null
  if (timer) {
    window.clearInterval(timer)
    timer = undefined
  }
  save({ keepalive: true })
  progress = undefined
  if (player) {
    if (player.fullscreenWeb) player.fullscreenWeb = false
    player.destroy()
    player = null
  }
}

function trackLabel(track: SubtitleTrack) {
  // Artplayer renders setting names as HTML. Keep disk filenames as literal text.
  const span = document.createElement('span')
  span.textContent = track.filename || track.name || '字幕'
  return span.innerHTML
}

function create() {
  destroy()
  if (!containerRef.value || !props.src) return

  // Prefer custom seek gestures over Artplayer's default dblclick-fullscreen.
  Artplayer.DBCLICK_FULLSCREEN = false
  Artplayer.CONTROL_HIDE_TIME = CONTROL_HIDE_MS

  const tracks = (props.subtitles || []).filter((t) => t?.url)
  const defaultTrack = tracks.find((t) => t.default) || tracks[0]
  const subtitleSettings =
    tracks.length > 0
      ? [
          {
            html: '字幕',
            width: 220,
            tooltip: defaultTrack ? trackLabel(defaultTrack) : '字幕',
            selector: [
              {
                html: '关闭',
                url: '',
                default: false,
              },
              ...tracks.map((t) => ({
                // Show real sidecar filename so user can pick FOO-001-C.srt vs FOO-001.srt
                html: trackLabel(t),
                url: t.url,
                type: t.type,
                default: Boolean(t.default) || t === defaultTrack,
              })),
            ],
            onSelect(item: { html: string; url?: string; type?: string }) {
              if (!player) return item.html
              if (!item.url) {
                try {
                  player.subtitle.show = false
                } catch {
                  /* ignore */
                }
                return item.html
              }
              void player.subtitle.switch(item.url, {
                type: (item.type as 'srt' | 'vtt' | 'ass' | undefined) || undefined,
                name: item.html,
              })
              try {
                player.subtitle.show = true
              } catch {
                /* ignore */
              }
              return item.html
            },
          },
        ]
      : []

  player = new Artplayer({
    container: containerRef.value,
    url: props.src,
    theme: currentTheme.value.preview.accent,
    autoplay: false,
    moreVideoAttr: { preload: props.autoplay ? 'auto' : 'metadata' },
    autoSize: false,
    autoMini: false,
    screenshot: false,
    setting: true,
    playbackRate: true,
    aspectRatio: true,
    fullscreen: true,
    fullscreenWeb: true,
    pip: true,
    // Mobile native fullscreen: try screen.orientation.lock when aspect mismatches.
    autoOrientation: true,
    mutex: true,
    backdrop: true,
    playsInline: true,
    // Do not use Artplayer mobile-only lock plugin: our full-area gesture layer
    // covers its side button. Unified custom lock works on phone + desktop.
    lock: false,
    lang: 'zh-cn',
    subtitleOffset: tracks.length > 0,
    ...(defaultTrack
      ? {
          subtitle: {
            url: defaultTrack.url,
            type: defaultTrack.type,
            name: trackLabel(defaultTrack),
            encoding: 'utf-8',
            escape: true,
            style: {
              color: '#fff',
              fontSize: '18px',
            },
          },
        }
      : {}),
    settings: [
      ...subtitleSettings,
      {
        html: '网页全屏',
        onClick() {
          if (!player) return
          player.setting.show = false
          player.fullscreenWeb = !player.fullscreenWeb
        },
      },
      {
        html: '画中画',
        onClick() {
          if (!player) return
          player.setting.show = false
          player.pip = !player.pip
        },
      },
    ],
    controls: [
      {
        name: 'screen-lock',
        position: 'right',
        index: 10,
        html: '',
        tooltip: '锁屏',
        mounted(el) { lockTarget.value = el },
      },
    ],
    // Full-area gesture layer sits above video but below controls.
    // Blocks Artplayer's built-in first-click toggle / dblclick fullscreen.
    layers: [
      {
        name: 'gesture',
        html: '',
        style: {
          position: 'absolute',
          inset: '0',
          width: '100%',
          height: '100%',
          zIndex: '10',
          background: 'transparent',
        },
        // Swallow Artplayer component click; single-tap toggle lives in pointerup.
        click() {
          /* intentional no-op */
        },
        mounted(el) {
          gestureLayerEl = el
          bindGestureLayer(el)
        },
        beforeUnmount() {
          clearGestureCleanups()
          gestureLayerEl = null
        },
      },
    ],
  })

  // Web fullscreen moves this element to <body>, outside the Vue wrapper.
  player.template.$player.classList.add('tv-video-player')

  const art = player
  playerRoot.value = art.template.$player
  art.on('lock', (locked: boolean) => {
    screenLocked.value = locked
    if (locked) {
      cancelGesture()
      art.setting.show = false
      art.controls.show = false
      art.notice.show = false
      revealUnlock()
    } else {
      window.clearTimeout(unlockTimer)
      art.controls.show = true
      art.notice.show = '已解锁'
    }
  })

  rememberPlaybackSettings(art)
  if (props.mediaId != null) {
    progress = { mediaId: props.mediaId, sequence: 0 }
    preparePlayback(art, progress)
    timer = window.setInterval(() => {
      if (player?.playing) save()
    }, 5000)
  }
  art.once('ready', () => {
    if (player === art && props.autoplay && art.template.$video.paused) void art.play().catch(() => undefined)
  })
  monitorPlayback(art)
  const onPlaybackStopped = () => {
    cancelGesture()
    save()
  }
  art.on('video:pause', onPlaybackStopped)
  art.on('video:error', onPlaybackStopped)
  art.on('video:ended', () => save({ completed: true }))
}

onMounted(() => {
  create()
  window.addEventListener('keydown', exitWebFullscreen, true)
  window.addEventListener('pagehide', onPageHide)
  document.addEventListener('visibilitychange', onVisibilityFlush)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', exitWebFullscreen, true)
  window.removeEventListener('pagehide', onPageHide)
  document.removeEventListener('visibilitychange', onVisibilityFlush)
  destroy()
})

// Compare each value, not a new tuple on every parent render. Recreating an
// unchanged player would open a second session and invalidate the first writer.
watch([
  () => props.mediaId,
  () => props.src,
  () => (props.subtitles || []).map((t) => `${t.url}|${t.type}|${t.default ? 1 : 0}`).join(';'),
], create)

watch(currentTheme, (next) => {
  if (player) player.theme = next.preview.accent
})
</script>

<template>
  <div class="video-player">
    <div ref="containerRef" class="player" />
    <Teleport v-if="lockTarget" :to="lockTarget">
      <button ref="lockButton" class="lock-button" type="button" aria-label="锁屏"
        :disabled="screenLocked" @click.stop="toggleLock" @keydown.space.stop>
        <AppIcon name="lock" :size="22" />
      </button>
    </Teleport>
    <Teleport v-if="screenLocked && playerRoot" :to="playerRoot">
      <button ref="unlockButton" type="button" class="art-layer-unlock-fab unlock-button"
        :class="{ concealed: !unlockVisible }" aria-label="解除锁屏"
        @pointerdown.stop="revealUnlock" @click.stop="toggleLock" @keydown.space.stop>
        <AppIcon class="closed-lock" name="lock" :size="21" />
        <AppIcon class="open-lock" name="unlock" :size="21" />
        <span>解锁</span>
      </button>
    </Teleport>
    <Teleport v-if="playbackStatus" :to="playbackStatus.target">
      <div class="playback-status" :class="{ actionable: playbackStatus.retry }" role="status">
        <span>{{ playbackStatus.message }}</span>
        <button v-if="playbackStatus.retry" type="button" @click.stop="playbackStatus.retry">
          重新加载
        </button>
      </div>
    </Teleport>
    <p class="hint muted">
      长按 2 倍速，松开恢复 · 横滑调进度 · 双击左右快退/快进 10 秒 · 双击中间播放/暂停 · 单击显隐控制栏 · 锁屏后轻点画面显示解锁按钮
    </p>
  </div>
</template>

<style scoped>
.video-player {
  width: 100%;
  min-width: 0;
}
.player {
  width: 100%;
  height: min(70vh, 520px);
  /* Pure black is deliberate here: it must match the video letterbox. */
  background: #000;
  border-radius: var(--radius-md);
  overflow: hidden;
}
.lock-button,
.unlock-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: 0;
  background: transparent;
  color: white;
  cursor: pointer;
  touch-action: manipulation;
  -webkit-tap-highlight-color: transparent;
}
.lock-button {
  width: 100%;
  height: 100%;
  min-width: 36px;
  min-height: 36px;
  border-radius: 50%;
  transition: transform .18s;
}
.lock-button:active { transform: scale(.88) }
.lock-button .app-icon,
.unlock-button .app-icon {
  fill: none;
  stroke-width: 1.9;
}
.unlock-button {
  position: absolute;
  top: 50%;
  right: max(14px, env(safe-area-inset-right));
  z-index: 85;
  transform: translateY(-50%);
  height: 46px;
  min-width: 46px;
  border-radius: 999px;
  background: rgb(12 16 21 / 72%);
  box-shadow: inset 0 0 0 1px #ffffff38, 0 3px 12px #0002;
  backdrop-filter: blur(16px);
  padding: 0 12.5px;
  font: 550 14px/1 var(--font-body);
  gap: 9px;
  white-space: nowrap;
  transition: opacity .2s, background .2s, transform .18s;
}
/* Keep the button reachable by Tab, with no invisible tap target over the video. */
.unlock-button.concealed:not(:focus-visible) {
  opacity: 0;
  pointer-events: none;
  transform: translateY(-50%) scale(0);
  transition: opacity .16s, transform 0s .16s;
}
.unlock-button .closed-lock { color: color-mix(in srgb, var(--art-theme) 63%, white) }
.unlock-button .open-lock { display: none }
.unlock-button:active { transform: translateY(-50%) scale(.94) }
.lock-button:focus-visible, .unlock-button:focus-visible { outline: 2px solid white; outline-offset: 1px }
@media (hover: hover) {
  .lock-button:hover { transform: scale(1.08) }
  .unlock-button:hover { background: rgb(12 16 21 / 88%) }
  .unlock-button:hover .closed-lock { display: none }
  .unlock-button:hover .open-lock { display: block }
}
/* Keep the center play button from intercepting taps while paused and locked. */
:global(.tv-video-player.art-lock .art-mask) { visibility: hidden }
@media (prefers-reduced-motion: reduce) {
  .lock-button, .unlock-button, .unlock-button.concealed:not(:focus-visible) { transition: none }
}
.playback-status {
  position: absolute;
  z-index: 75;
  left: 50%;
  top: calc(50% + 28px);
  transform: translate(-50%, -50%);
  display: flex;
  align-items: center;
  gap: 12px;
  max-width: calc(100% - 24px);
  padding: 6px 12px;
  border-radius: 10px;
  color: white;
  background: rgb(15 18 22 / 90%);
  font-size: 14px;
  line-height: 1.4;
  white-space: nowrap;
  pointer-events: none;
}
.playback-status.actionable {
  top: 50%;
  width: max-content;
  padding: 6px 6px 6px 16px;
}
.playback-status.actionable span {
  white-space: normal;
}
.playback-status button {
  padding: 0 14px;
  min-height: 44px;
  border: 0;
  border-radius: 7px;
  background: #fff;
  color: #121519;
  font: inherit;
  font-weight: 600;
  pointer-events: auto;
  cursor: pointer;
}
:global(.tv-video-player.art-lock .playback-status button) {
  display: none;
}
.hint {
  margin: var(--space-2) 0 0;
  font-size: var(--text-xs);
  line-height: var(--leading-snug);
}
.muted {
  color: var(--muted);
}
@media (max-width: 640px) {
  .player {
    height: 52vw;
    min-height: 200px;
    border-radius: var(--radius-sm);
  }
  .hint {
    font-size: var(--text-2xs);
  }
}
/* Keep the same touch layout when Artplayer moves web fullscreen into <body>. */
@media (max-width: 860px) {
  :global(.tv-video-player.art-video-player.art-mobile),
  :global(.tv-video-player.art-video-player:not(.art-mobile)) {
    --art-control-height: 44px;
    --art-control-icon-size: 28px;
    --art-padding: 6px;
  }
  :global(.tv-video-player.art-video-player .art-controls .art-controls-left) {
    flex: 1;
    min-width: 0;
  }
  :global(.tv-video-player.art-video-player .art-controls .art-controls-right) {
    flex: 0 0 auto;
  }
  :global(.tv-video-player.art-video-player .art-controls .art-control) {
    min-width: 44px;
    min-height: 44px;
  }
  :global(.tv-video-player.art-video-player .art-controls .art-control-time) {
    flex: 1 1 auto;
    min-width: 0;
    padding: 0 4px;
    overflow: hidden;
    justify-content: flex-start;
    font-size: 11px;
  }
}
/* Secondary actions remain available in settings instead of crowding the bar. */
@media (max-width: 640px) {
  :global(.tv-video-player.art-video-player .art-controls .art-control-pip),
  :global(.tv-video-player.art-video-player .art-controls .art-control-fullscreenWeb) {
    display: none;
  }
  :global(.tv-video-player.art-video-player.art-fullscreen-web .art-controls .art-control-fullscreenWeb) {
    display: flex;
  }
  :global(.tv-video-player.art-video-player.art-fullscreen-web .art-controls .art-control-fullscreen) {
    display: none;
  }
}
@media (max-width: 360px) {
  :global(.tv-video-player.art-video-player .art-controls .art-control-time) {
    white-space: normal;
    line-height: 1.25;
  }
}
</style>
