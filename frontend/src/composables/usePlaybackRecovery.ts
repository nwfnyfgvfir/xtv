import { shallowRef } from 'vue'
import Artplayer from 'artplayer'
import type { PlayInfo } from '@/api/types'

const BUFFER_HINT_MS = 600
const NO_PROGRESS_MS = 30_000

function mediaProgress(video: HTMLVideoElement) {
  const position = video.currentTime
  const ranges = video.buffered
  let buffered = 0
  let playableEnd = 0
  for (let i = 0; i < ranges.length; i++) {
    const start = ranges.start(i)
    const end = ranges.end(i)
    buffered += end - start
    // After a seek the active range need not be the last one.
    if (start <= position && position <= end) playableEnd = end
  }
  return { position, buffered, playableEnd, ready: video.readyState }
}

type PlaybackStatus = {
  target: HTMLElement
  message: string
  retry?: () => void
}

export function usePlaybackRecovery(resolvePlay: () => Promise<PlayInfo>) {
  const playbackStatus = shallowRef<PlaybackStatus>()

  function monitorPlayback(art: Artplayer) {
    const { $video: video, $player: target } = art.template
    let hintTimer: number | undefined
    let timeout: number | undefined
    let observed: ReturnType<typeof mediaProgress> | undefined
    let noticeTimer: number | undefined
    let attempts = 0
    let interrupted: { position: number; paused: boolean } | undefined

    function rememberPosition() {
      if (art.isReady) interrupted ??= { position: video.currentTime, paused: video.paused }
    }

    function restorePosition() {
      if (!interrupted || !interrupted.position || interrupted.position >= art.duration) return
      if (Math.abs(video.currentTime - interrupted.position) > 0.05) {
        art.currentTime = interrupted.position
      }
    }

    function clear() {
      window.clearTimeout(hintTimer)
      window.clearTimeout(timeout)
      timeout = undefined
      observed = undefined
      playbackStatus.value = undefined
    }

    function failed(message: string) {
      clear()
      art.loading.show = false
      playbackStatus.value = { target, message, retry }
    }

    function showBufferHint() {
      playbackStatus.value = { target, message: art.isReady ? '正在缓冲…' : '正在加载视频…' }
    }

    function armDeadline() {
      window.clearTimeout(timeout)
      timeout = window.setTimeout(() => {
        // Recheck the media element in case progress events were delayed.
        if (!observed || trackProgress()) return
        timeout = undefined
        art.loading.show = false
        // Browsers can withhold every progress event until the file header is parsed.
        const message = video.readyState === HTMLMediaElement.HAVE_NOTHING
          ? '仍在加载，可继续等待'
          : '30 秒未见缓冲进展'
        playbackStatus.value = { target, message, retry }
      }, NO_PROGRESS_MS)
    }

    function trackProgress(event?: Event) {
      if (!observed) return false
      const next = mediaProgress(video)
      // Before the first time range appears, only the browser knows about incoming bytes.
      const receiving = event?.type === 'progress' && event.isTrusted && !next.buffered &&
        video.networkState === HTMLMediaElement.NETWORK_LOADING
      if (!receiving && next.ready <= observed.ready && next.buffered <= observed.buffered &&
          next.playableEnd <= observed.playableEnd && next.position <= observed.position) return false

      // Ignore repeated events and readiness fluctuations during the same stall.
      observed.ready = Math.max(observed.ready, next.ready)
      observed.buffered = Math.max(observed.buffered, next.buffered)
      observed.playableEnd = Math.max(observed.playableEnd, next.playableEnd)
      observed.position = Math.max(observed.position, next.position)
      if (timeout === undefined) showBufferHint()
      armDeadline()
      return true
    }

    function waitForVideo() {
      if (observed || video.error || playbackStatus.value) return
      observed = mediaProgress(video)
      hintTimer = window.setTimeout(showBufferHint, BUFFER_HINT_MS)
      armDeadline()
    }

    async function retry() {
      if (art.isLock || !playbackStatus.value?.retry) return
      clear()
      const request = { target, message: '正在重新获取播放地址…' }
      playbackStatus.value = request
      try {
        const source = await resolvePlay()
        // Playback may have recovered on its own, or the viewer may have left.
        if (playbackStatus.value !== request || art.isDestroy) return
        rememberPosition()
        clear()
        target.classList.remove('art-error')
        art.url = source.play_url
      } catch {
        if (playbackStatus.value === request) failed('获取播放地址失败')
      }
    }

    art.on('video:loadstart', () => {
      clear()
      waitForVideo()
    })
    art.on('video:waiting', waitForVideo)
    art.on('video:progress', trackProgress)
    art.on('video:loadeddata', trackProgress)
    art.on('video:timeupdate', trackProgress)
    art.on('video:seeking', () => {
      if (observed && video.currentTime !== observed.position) clear()
      waitForVideo()
    })
    art.on('video:stalled', () => {
      if (!video.paused && video.readyState < HTMLMediaElement.HAVE_FUTURE_DATA) waitForVideo()
    })
    art.on('video:seeked', () => {
      if (video.paused || video.readyState >= HTMLMediaElement.HAVE_FUTURE_DATA) clear()
      else trackProgress()
    })
    art.on('video:playing', clear)
    art.on('video:ended', clear)
    art.on('video:pause', () => {
      if (art.isReady && !video.error && !video.seeking && !interrupted) clear()
    })

    // Artplayer retries a failed URL automatically. Only offer a fresh URL once
    // those attempts are exhausted, so its pending retry cannot overwrite ours.
    art.on('error', (_, count) => { attempts = count })
    art.on('video:error', () => {
      rememberPosition()
      if (attempts >= Artplayer.RECONNECT_TIME_MAX) {
        failed('视频加载失败')
        // Artplayer posts a second failure notice one retry interval later,
        // even when a new URL is already playing. Keep only our retry prompt.
        window.clearTimeout(noticeTimer)
        noticeTimer = window.setTimeout(() => {
          if (art.template.$noticeInner.textContent === art.i18n.get('Video Load Failed')) {
            art.notice.show = false
          }
        }, Artplayer.RECONNECT_SLEEP_TIME)
      } else {
        clear()
        playbackStatus.value = { target, message: '连接中断，正在重连…' }
      }
    })
    art.on('video:loadedmetadata', () => {
      trackProgress()
      if (video.seekable.length) restorePosition()
    })
    art.on('video:canplay', () => {
      clear()
      attempts = 0
      if (!interrupted) return
      restorePosition()
      const { paused } = interrupted
      interrupted = undefined
      if (!paused) void art.play().catch(() => undefined)
    })
    art.on('destroy', () => {
      clear()
      window.clearTimeout(noticeTimer)
    })
  }

  return { playbackStatus, monitorPlayback }
}
