import { shallowRef } from 'vue'
import Artplayer from 'artplayer'
import type { PlayInfo } from '@/api/types'

const BUFFER_HINT_MS = 600
const LOAD_TIMEOUT_MS = 12_000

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
      playbackStatus.value = undefined
    }

    function failed(message: string) {
      clear()
      art.loading.show = false
      playbackStatus.value = { target, message, retry }
    }

    function waitForVideo() {
      // Repeated waiting/stalled events must not extend the same deadline.
      if (timeout !== undefined || video.error || playbackStatus.value) return
      hintTimer = window.setTimeout(() => {
        playbackStatus.value = { target, message: art.isReady ? '正在缓冲…' : '正在加载视频…' }
      }, BUFFER_HINT_MS)
      timeout = window.setTimeout(() => failed('视频加载超时'), LOAD_TIMEOUT_MS)
    }

    async function retry() {
      if (art.isLock || !playbackStatus.value?.retry) return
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
    art.on('video:seeking', waitForVideo)
    art.on('video:stalled', () => {
      if (!video.paused && video.readyState < HTMLMediaElement.HAVE_FUTURE_DATA) waitForVideo()
    })
    art.on('video:seeked', () => {
      if (video.paused || video.readyState >= HTMLMediaElement.HAVE_FUTURE_DATA) clear()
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
