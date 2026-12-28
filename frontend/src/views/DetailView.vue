<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import CoverPlaceholder from '@/components/CoverPlaceholder.vue'
import ActorPortrait from '@/components/ActorPortrait.vue'
import AppIcon from '@/components/AppIcon.vue'
import MenuIcon from '@/components/MenuIcon.vue'
import { isActiveTask, useTasks } from '@/composables/useTasks'
import ExternalPlayersBar from '@/components/ExternalPlayersBar.vue'
import {
  deleteMedia,
  favoriteMedia,
  getMedia,
  getMovieProviders,
  getSettings,
  playMedia,
  renameMedia,
  resetProgress,
  rescrapeMedia,
  restoreProgress,
  translateMedia,
  unfavoriteMedia,
} from '@/api/media'
import type { MediaDetail, PlayInfo, ScrapeSource, Settings } from '@/api/types'
import { normalizeScrapeSource, scrapeSources } from '@/utils/scrapeSources'
import { getErrorMessage } from '@/utils/errors'
import { formatFileSize, formatTime } from '@/utils/format'
import { useCoverImage } from '@/composables/useCoverImage'
import { mediaImageCandidates } from '@/utils/imageCandidates'
import { showUndoMessage } from '@/utils/undoMessage'

const props = defineProps<{ id: string }>()
const MediaEditDialog = defineAsyncComponent(() => import('@/components/MediaEditDialog.vue'))
const playerComponent = shallowRef<typeof import('@/components/VideoPlayer.vue').default>()
const route = useRoute()
const router = useRouter()
const item = ref<MediaDetail | null>(null)
const displayTitle = computed(() => item.value?.title || item.value?.filename)
const titleElement = ref<HTMLElement>()
const titleExpanded = ref(false)
const titleClipped = ref(false)

watch([titleElement, displayTitle, () => props.id], ([el], _, onCleanup) => {
  titleExpanded.value = false
  titleClipped.value = false
  if (!el) return
  const observer = new ResizeObserver(() => {
    if (titleExpanded.value) return
    // CJK glyphs may extend a few pixels below the line box without wrapping.
    const lineHeight = parseFloat(getComputedStyle(el).lineHeight)
    titleClipped.value = el.scrollHeight > el.clientHeight + lineHeight / 2
  })
  observer.observe(el)
  onCleanup(() => observer.disconnect())
}, { flush: 'post' })

const play = ref<PlayInfo | null>(null)
const loading = ref(false)
const playing = ref(false)
const coverPreviewVisible = ref(false)
const editVisible = ref(false)
const favLoading = ref(false)
const playLoading = ref(false)
const playFailed = ref(false)
const resettingProgress = ref(false)
const position = computed(() => item.value?.progress?.position_sec ?? 0)
const playLabel = computed(() => {
  if (playLoading.value) return '准备中…'
  if (playing.value) return '回到播放器'
  if (playFailed.value) return '重试播放'
  return position.value >= 5 ? `从 ${formatTime(position.value)} 继续` : '立即播放'
})
let detailRequest = 0
let playController = new AbortController()
let pendingSource: Promise<PlayInfo> | undefined

// Autoplay and external-player prefetch can start in the same render. Only
// share in-flight work: a later play must still get a fresh signed URL.
function resolvePlayInfo() {
  const { signal } = playController
  pendingSource ??= playMedia(Number(props.id), signal).finally(() => {
    if (!signal.aborted) pendingSource = undefined
  })
  return pendingSource
}

const { tasks, acceptTask, panelOpen } = useTasks()
const scrapeSubmitting = ref(false)
const currentTask = computed(() =>
  tasks.value.find((task) => task.media_id === Number(props.id) && task.kind === 'rescrape'),
)
const scrapeLoading = computed(
  () => scrapeSubmitting.value || Boolean(currentTask.value && isActiveTask(currentTask.value)),
)
const translateLoading = ref(false)
const deleteLoading = ref(false)
const providers = ref<string[]>([])
const providersLoading = ref(true)
const providersError = ref('')
const scrapeSettings = ref<Settings | null>(null)
const FOLLOW_SOURCE_PRIORITY = '__source_priority__'
const FOLLOW_GLOBAL_BACKENDS = '__global_backends__'
const scrapeProvider = ref(FOLLOW_SOURCE_PRIORITY)
const scrapeUrl = ref('')
const scrapeSource = ref<ScrapeSource | typeof FOLLOW_GLOBAL_BACKENDS>(FOLLOW_GLOBAL_BACKENDS)
const followsGlobalBackends = computed(() => scrapeSource.value === FOLLOW_GLOBAL_BACKENDS)
const selectedBackend = computed(() => followsGlobalBackends.value
  ? normalizeScrapeSource(scrapeSettings.value?.scrape_source) : scrapeSource.value as ScrapeSource)
const globalBackendHint = computed(() => {
  const order = scrapeSettings.value?.scrape_source_priority?.length
    ? scrapeSettings.value.scrape_source_priority : [selectedBackend.value]
  return `按 ${order.map(source => scrapeSources[source].label).join(' → ')} 的顺序尝试，命中即停止。`
})
const sourceOptions = Object.entries(scrapeSources).map(([value, fields]) => ({
  value,
  label: fields.label,
}))
const useStash = computed(() => selectedBackend.value === 'stash')
const supportsSourceUrl = computed(() => !followsGlobalBackends.value && selectedBackend.value !== 'metatube')
const sourceUrlPlaceholder = computed(() =>
  useStash.value ? '支持 Stash-box 场景链接或站点影片链接' : '可选，按所选刮削器或来源地址匹配',
)
const followsSourcePriority = computed(() => scrapeProvider.value === FOLLOW_SOURCE_PRIORITY)
const sourceModeHint = computed(() =>
  useStash.value && scrapeUrl.value.trim()
    ? 'Stash-box 场景链接可选择对应的 Stash-box；其他站点链接由 Stash 匹配刮削器。'
    : followsSourcePriority.value
      ? '先按所选后端的优先级尝试，全部未命中后继续该后端其余可用刮削器。'
      : scrapeProvider.value === ''
        ? '自动尝试所选后端的适用刮削器，命中后停止；仅 URL 的源需填写来源地址。'
        : useStash.value
          ? '仅本次使用所选刮削器；Stash 查询移除末尾 C/CH 字幕后缀，中字标记保留。'
          : '仅本次使用所选来源，文件名原样交给来源查询。',
)
const providerLabels = ref<Record<string, string>>({})
const providerLabelsBySource = ref<Partial<Record<ScrapeSource, Record<string, string>>>>({})
const mediaProviderLabel = computed(() => {
  const provider = item.value?.provider
  if (!provider) return item.value?.scraped_at ? '未记录来源' : '尚未刮削'
  if (provider.includes(':') && !provider.startsWith('stash:')) {
    return `已移除来源 · ${provider.slice(provider.indexOf(':') + 1)}`
  }
  const source: ScrapeSource = provider.startsWith('stash:') ? 'stash' : 'metatube'
  const id = source === 'metatube' ? provider : provider.slice(source.length + 1)
  const label = providerLabelsBySource.value[source]?.[id]
    || (id.startsWith('stash-box:') ? 'Stash-box' : id)
  return `${scrapeSources[source].label} · ${label}`
})
const playerWrap = ref<HTMLElement | null>(null)
const renameVisible = ref(false)
const renameInput = ref('')
const renameLoading = ref(false)
const renameExt = ref('')

const tags = computed(() => {
  if (!item.value?.tags_json) return [] as string[]
  try {
    const v = JSON.parse(item.value.tags_json)
    return Array.isArray(v) ? v.map(String) : []
  } catch {
    return []
  }
})

const { src: cover, showImage, failed: coverFailed, onError: onCoverError, reset: resetCover } = useCoverImage(() => mediaImageCandidates(item.value))
const isChineseSub = computed(
  () => item.value?.subtitle_flag === 'C' || tags.value.includes('中文字幕'),
)
const canRescrape = computed(() => Boolean(scrapeSettings.value)
  && !providersLoading.value && Boolean(item.value?.filename || scrapeUrl.value.trim()))
const isLocal = computed(() => item.value?.source_type === 'local')
const canDelete = computed(() => Boolean(item.value))
const deleteButtonLabel = computed(() => (isLocal.value ? '删除' : '删除索引'))
const fileSizeLabel = computed(() => formatFileSize(item.value?.file_size))
const canTranslate = computed(() => {
  if (!item.value) return false
  if ((item.value.title || '').trim() || (item.value.plot || '').trim()) return true
  return tags.value.length > 0
})

function onMetadataSaved(updated: MediaDetail) {
  if (updated.id !== Number(props.id)) return
  item.value = updated
  resetCover()
}

function filterByStudio(studioName: string) {
  if (!item.value || !studioName) return
  void router.push({
    path: '/',
    query: { library: String(item.value.library_id), studio: studioName },
  })
}

function filterByTag(tagName: string) {
  if (!item.value || !tagName) return
  void router.push({
    path: '/',
    query: { library: String(item.value.library_id), tag: tagName },
  })
}

async function load() {
  const request = ++detailRequest
  const id = Number(props.id)
  playController.abort()
  playController = new AbortController()
  pendingSource = undefined
  playLoading.value = false
  playFailed.value = false
  loading.value = true
  coverPreviewVisible.value = false
  resetCover()
  if (item.value?.id !== id) {
    item.value = null
    editVisible.value = false
  }
  playing.value = false
  play.value = null
  try {
    const detail = await getMedia(id)
    if (request !== detailRequest) return
    item.value = detail
    if (route.query.autoplay === '1') {
      void onPlay()
    }
  } catch (e: unknown) {
    if (request === detailRequest) ElMessage.error(getErrorMessage(e, '加载详情失败'))
  } finally {
    if (request === detailRequest) loading.value = false
  }
}

let providersRequest = 0
function onProviderSectionToggle(event: Event) {
  // Settings may require a remote provider lookup. Only these disclosures use it.
  if ((event.currentTarget as HTMLDetailsElement).open && !providersRequest) void loadProviders()
}

async function loadProviders() {
  const request = ++providersRequest
  providersLoading.value = true
  providersError.value = ''
  providers.value = []
  providerLabels.value = {}
  try {
    let source = selectedBackend.value
    let catalog: Awaited<ReturnType<typeof getMovieProviders>>
    if (!scrapeSettings.value) {
      const settings = await getSettings()
      if (request !== providersRequest) return
      scrapeSettings.value = settings
      source = normalizeScrapeSource(settings.scrape_source)
      catalog = {
        movie_providers: settings.movie_providers,
        movie_provider_labels: settings.movie_provider_labels,
        error: settings.movie_providers_error,
        from_cache: settings.movie_providers_from_cache,
      }
    } else {
      if (followsGlobalBackends.value) return
      catalog = await getMovieProviders(source)
      if (request !== providersRequest) return
    }
    const fields = scrapeSources[source]
    const labels = catalog.movie_provider_labels || {}
    providerLabels.value = labels
    providerLabelsBySource.value[source] = labels
    const list = [...(catalog.movie_providers || [])]
    const pri = scrapeSettings.value[fields.priority] || []
    for (const p of pri) {
      if (p && !list.includes(p)) list.push(p)
    }
    providers.value = list
    if (catalog.error) {
      providersError.value = `${catalog.from_cache ? '正在使用缓存列表。' : ''}${catalog.error}`
    }
  } catch (error) {
    if (request === providersRequest) {
      providersError.value = getErrorMessage(error, '加载刮削器失败，请检查所选后端的连接配置')
    }
  } finally {
    if (request === providersRequest) providersLoading.value = false
  }
}

function onScrapeSourceChange() {
  scrapeProvider.value = FOLLOW_SOURCE_PRIORITY
  scrapeUrl.value = ''
  void loadProviders()
}

function showPlayer() {
  playerWrap.value?.scrollIntoView({
    behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
    block: 'start',
  })
}

async function onPlay() {
  if (playing.value) {
    showPlayer()
    return
  }
  if (playLoading.value) return
  const { signal } = playController
  const id = Number(props.id)
  playLoading.value = true
  playFailed.value = false
  try {
    const [source, player] = await Promise.all([
      resolvePlayInfo(),
      import('@/components/VideoPlayer.vue'),
    ])
    if (signal.aborted || Number(props.id) !== id) return
    playerComponent.value = player.default
    play.value = source
    playing.value = true
    await nextTick()
    if (!signal.aborted) showPlayer()
  } catch (e: unknown) {
    if (!signal.aborted) {
      playFailed.value = true
      ElMessage.error(getErrorMessage(e, '获取播放地址失败，请重试'))
    }
  } finally {
    if (!signal.aborted) playLoading.value = false
  }
}

async function onResetProgress() {
  const id = item.value?.id
  if (id == null || resettingProgress.value) return
  try {
    await ElMessageBox.confirm('清除后，下次播放会从头开始。', '清除观看记录', {
      type: 'warning',
      confirmButtonText: '清除观看记录',
      cancelButtonText: '保留记录',
    })
  } catch {
    return
  }
  if (item.value?.id !== id) return
  resettingProgress.value = true
  try {
    const result = await resetProgress(id)
    if (item.value?.id === id) {
      playing.value = false
      item.value = { ...item.value, progress: null }
    }
    if (!result.progress.updated_at) {
      ElMessage.success('观看记录已清除')
      return
    }
    showUndoMessage('观看记录已清除', async () => {
      const progress = await restoreProgress(id, result)
      if (item.value?.id === id) item.value = { ...item.value, progress }
    })
  } catch (error) {
    ElMessage.error(getErrorMessage(error, '清除观看记录失败'))
  } finally {
    resettingProgress.value = false
  }
}

async function onRescrape() {
  const url = supportsSourceUrl.value ? scrapeUrl.value.trim() : ''
  scrapeSubmitting.value = true
  try {
    const task = await rescrapeMedia(Number(props.id), {
      scrape_source: followsGlobalBackends.value ? undefined : selectedBackend.value,
      // Omission follows this backend's priorities; explicit "" uses all its scrapers.
      provider: followsGlobalBackends.value || followsSourcePriority.value ? undefined : scrapeProvider.value,
      url: url || undefined,
    })
    acceptTask(task)
    panelOpen.value = true
  } catch (e: unknown) {
    ElMessage.error(getErrorMessage(e, '刮削失败'))
  } finally {
    scrapeSubmitting.value = false
  }
}

watch(
  () =>
    currentTask.value
      ? `${currentTask.value.job_id}:${currentTask.value.status}:${currentTask.value.scraped}`
      : '',
  async () => {
    const task = currentTask.value
    if (!task || isActiveTask(task) || !task.scraped) return
    const id = props.id
    try {
      const updated = await getMedia(Number(id))
      if (props.id === id) {
        item.value = updated
        resetCover()
      }
    } catch {
      /* Normal page loading still reports errors. */
    }
  },
)

async function onToggleFav() {
  if (!item.value) return
  favLoading.value = true
  try {
    item.value = item.value.favorited
      ? await unfavoriteMedia(item.value.id)
      : await favoriteMedia(item.value.id)
  } catch (e: unknown) {
    ElMessage.error(getErrorMessage(e, '收藏操作失败'))
  } finally {
    favLoading.value = false
  }
}

async function onTranslate() {
  if (!item.value) return
  translateLoading.value = true
  try {
    item.value = await translateMedia(item.value.id)
    ElMessage.success('翻译完成')
  } catch (e: unknown) {
    ElMessage.error(getErrorMessage(e, '翻译失败'))
  } finally {
    translateLoading.value = false
  }
}

async function onDelete() {
  if (!item.value) return
  const label = item.value.number || item.value.filename || String(item.value.id)
  const msg = isLocal.value
    ? `确定删除「${label}」？将删除磁盘上的视频文件及库中索引，此操作不可恢复。`
    : `确定删除「${label}」的库索引？不会删除磁盘上的 .strm 文件；下次扫描可能重新入库。`
  try {
    await ElMessageBox.confirm(msg, isLocal.value ? '删除影片' : '删除索引', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      confirmButtonClass: 'el-button--danger',
    })
  } catch {
    return
  }
  deleteLoading.value = true
  try {
    await deleteMedia(item.value.id)
    ElMessage.success(isLocal.value ? '已删除' : '已删除索引')
    goBack()
  } catch (e: unknown) {
    ElMessage.error(getErrorMessage(e, '删除失败'))
  } finally {
    deleteLoading.value = false
  }
}

function openRename() {
  if (!item.value) return
  const name = item.value.filename || ''
  const dot = name.lastIndexOf('.')
  if (dot > 0) {
    renameInput.value = name.slice(0, dot)
    renameExt.value = name.slice(dot)
  } else {
    renameInput.value = name || item.value.title || ''
    renameExt.value = ''
  }
  renameVisible.value = true
}

async function doRename() {
  if (!item.value) return
  const stem = renameInput.value.trim()
  if (!stem) {
    ElMessage.warning('请输入新文件名')
    return
  }
  const newFilename = renameExt.value ? `${stem}${renameExt.value}` : stem
  renameLoading.value = true
  try {
    item.value = await renameMedia(item.value.id, {
      new_filename: newFilename,
    })
    ElMessage.success('重命名成功')
    renameVisible.value = false
  } catch (e: unknown) {
    ElMessage.error(getErrorMessage(e, '重命名失败'))
  } finally {
    renameLoading.value = false
  }
}

/** Prefer history back so list ?page= is preserved; fallback to library home. */
function goBack() {
  if (typeof window !== 'undefined' && window.history.length > 1) {
    router.back()
    return
  }
  router.replace({ path: '/' })
}

onMounted(load)
onBeforeUnmount(() => {
  detailRequest++
  playController.abort()
})
watch(() => props.id, load)
</script>

<template>
  <div class="detail-page">
    <div v-if="loading && !item" class="detail-loading" role="status">
      <div class="loading-block" />
      <p>正在载入影片信息…</p>
    </div>
    <template v-else-if="item">
      <section class="detail cinema-stage" aria-label="影片信息与播放">
        <button type="button" class="back-btn" aria-label="返回上一页" title="返回上一页" @click="goBack">
          <AppIcon name="back" :size="21" />
        </button>
        <div class="cover-wrap">
          <button
            v-if="showImage"
            type="button"
            class="cover-open"
            aria-label="查看完整封面"
            @click="coverPreviewVisible = true"
          >
            <img class="cover" :src="cover" :alt="item.title || item.filename" @error="onCoverError" />
          </button>
          <CoverPlaceholder
            v-else
            size="lg"
            :number="item.number"
            :title="item.title"
            :filename="item.filename"
          />
          <button v-if="coverFailed" type="button" class="cover-retry" @click="resetCover">
            <AppIcon name="refresh" :size="16" />图片加载失败，重试
          </button>
        </div>
        <div class="hero-info">
          <p v-if="item.number && item.number !== displayTitle" class="number">{{ item.number }}</p>
          <div class="title-row">
            <h1 id="media-title" ref="titleElement" class="detail-title" :class="{ expanded: titleExpanded }">
              {{ displayTitle }}
            </h1>
            <button
              v-if="titleClipped"
              class="title-toggle"
              type="button"
              aria-controls="media-title"
              :aria-expanded="titleExpanded"
              :aria-label="titleExpanded ? '收起片名' : '展开完整片名'"
              @click="titleExpanded = !titleExpanded"
            >
              <AppIcon name="down" :size="18" />
            </button>
          </div>
          <div class="meta-line">
            <span v-if="item.score != null" class="rating"
              ><AppIcon name="star" :size="14" />{{ item.score.toFixed(1) }}</span
            >
            <span v-if="item.release_date">{{ item.release_date.slice(0, 4) }}</span>
            <span v-if="item.runtime">{{ item.runtime }} 分钟</span>
            <span v-if="isChineseSub" class="sub-badge">中文字幕</span>
          </div>
          <div class="primary-actions">
            <button type="button" class="btn-play" :disabled="playLoading || resettingProgress" @click="onPlay">
              <span v-if="playLoading" class="btn-spin" aria-hidden="true" />
              <AppIcon v-else name="play" :size="20" />
              <span>{{ playLabel }}</span>
            </button>
            <button
              type="button"
              class="btn-fav"
              :aria-label="item.favorited ? '已收藏' : '收藏影片'"
              :title="item.favorited ? '取消收藏' : '收藏影片'"
              :class="{ on: item.favorited }"
              :disabled="favLoading"
              :aria-pressed="item.favorited"
              @click="onToggleFav"
            >
              <span v-if="favLoading" class="btn-spin" aria-hidden="true" />
              <AppIcon v-else name="heart" :size="21" />
            </button>
            <ExternalPlayersBar
              :key="item.id"
              :resolve-play="resolvePlayInfo"
              :name="item.filename || item.number || item.title || 'video'"
              :play="play"
            />
          </div>
        </div>
      </section>

      <section v-if="playing && play" ref="playerWrap" class="page player-wrap" aria-label="视频播放器">
        <div class="section-heading">
          <h2>正在播放</h2>
          <span>{{ play.kind === 'local' ? '本地播放' : '直链播放' }}</span>
        </div>
        <component
          :is="playerComponent"
          :key="item.id"
          :media-id="item.id"
          :src="play.play_url"
          :resume-position="position"
          :resolve-play="resolvePlayInfo"
          :subtitles="play.subtitles"
          :autoplay="true"
        />
      </section>

      <div class="page detail-content">
        <div class="editorial">
          <section v-if="item.plot" class="content-section">
            <h2>剧情简介</h2>
            <p class="plot">{{ item.plot }}</p>
          </section>
          <section v-if="item.actors?.length" class="content-section actors">
            <div class="section-heading">
              <h2>出演演员</h2>
              <span>{{ item.actors.length }} 位</span>
            </div>
            <div class="actor-list">
              <button
                v-for="actor in item.actors"
                :key="actor.id"
                type="button"
                class="actor"
                @click="router.push(`/actors/${actor.id}`)"
              >
                <ActorPortrait :actor="actor" />
                <span>{{ actor.name }}</span>
              </button>
            </div>
          </section>
          <section v-if="tags.length || item.studio" class="content-section detail-tags" aria-label="影片标签">
            <div class="tags">
              <button v-if="item.studio" type="button" class="tag studio-link" title="查看该片商全部影片" @click="filterByStudio(item.studio)">
                <AppIcon name="film" :size="16" />{{ item.studio }}
              </button>
              <button
                v-for="tag in tags"
                :key="tag"
                type="button"
                class="tag tag-btn"
                :class="{ accent: tag === '中文字幕' || tag === '中字' }"
                :title="`按标签「${tag}」筛选`"
                @click="filterByTag(tag)"
              >
                {{ tag }}
              </button>
            </div>
          </section>
        </div>

        <aside class="file-panel" aria-label="文件信息与管理">
          <details class="file-info" @toggle="onProviderSectionToggle">
            <summary>
              <MenuIcon name="folder" /><span>文件信息</span>
              <small>{{ item.filename.split('.').pop()?.toUpperCase() }}{{ isLocal && fileSizeLabel ? ' · ' + fileSizeLabel : '' }}</small>
              <AppIcon name="down" class="disclosure-arrow" :size="16" />
            </summary>
            <dl class="file-facts">
              <div><dt>视频来源</dt><dd>{{ isLocal ? '本地视频' : 'STRM 直链' }}</dd></div>
              <div v-if="item.release_date"><dt>发行日期</dt><dd>{{ item.release_date }}</dd></div>
              <div><dt>刮削来源</dt><dd>{{ mediaProviderLabel }}</dd></div>
              <div><dt>文件路径</dt><dd class="file-path">{{ item.path }}</dd></div>
            </dl>
          </details>
          <details class="maintenance">
            <summary>
              <MenuIcon name="settings" /><span>管理与刮削</span>
              <small>{{ item.scraped_at ? '已刮削' : '待补全信息' }}</small>
              <AppIcon name="down" class="disclosure-arrow" :size="16" />
            </summary>
            <div class="management-menu">
              <button type="button" @click="editVisible = true"><MenuIcon name="edit" subtle />编辑信息</button>
              <button type="button" v-if="position > 0 || playing" :disabled="playLoading || resettingProgress" @click="onResetProgress">
                <MenuIcon name="clock" subtle />清除观看记录
              </button>
              <button type="button" :disabled="!canTranslate || scrapeLoading || translateLoading" @click="onTranslate">
                <MenuIcon name="translate" subtle />{{ translateLoading ? '翻译中…' : '翻译' }}
              </button>
              <details class="scrape-options" @toggle="onProviderSectionToggle">
                <summary>
                  <MenuIcon name="refresh" subtle />重新刮削
                  <small>{{ scrapeLoading ? '正在刮削' : followsGlobalBackends ? '跟随全局' : scrapeSources[selectedBackend].label }}</small>
                  <AppIcon name="down" class="disclosure-arrow" :size="15" />
                </summary>
                <div class="scrape-row">
                  <div class="management-field">
                    <span>刮削后端</span>
                    <el-select
                      v-model="scrapeSource"
                      aria-label="刮削后端"
                      :disabled="scrapeLoading || !scrapeSettings"
                      @change="onScrapeSourceChange"
                    >
                      <el-option label="跟随全局后端顺序" :value="FOLLOW_GLOBAL_BACKENDS" />
                      <el-option
                        v-for="source in sourceOptions"
                        :key="source.value"
                        :label="source.label"
                        :value="source.value"
                      />
                    </el-select>
                    <span class="field-hint muted">{{ followsGlobalBackends ? globalBackendHint : '仅用于本次重新刮削，只尝试所选后端。' }}</span>
                  </div>
                  <div v-if="!followsGlobalBackends" class="management-field">
                    <span>刮削器</span
                    ><el-select
                      v-model="scrapeProvider"
                      clearable
                      filterable
                      allow-create
                      default-first-option
                      placeholder="自动选择"
                      aria-label="刮削器"
                      :loading="providersLoading"
                      :disabled="scrapeLoading || providersLoading || !scrapeSettings"
                      ><el-option label="按该后端的优先级" :value="FOLLOW_SOURCE_PRIORITY" />
                      <el-option label="自动（该后端全部适用刮削器）" value="" /><el-option
                        v-for="provider in providers"
                        :key="provider"
                        :label="providerLabels[provider] || provider"
                        :value="provider"
                    /></el-select>
                    <span class="field-hint muted">{{ sourceModeHint }}</span>
                  </div>
                  <div v-if="providersError && (!followsGlobalBackends || !scrapeSettings)" class="provider-feedback" role="status">
                    <span>{{ providersError }}</span>
                    <el-button link :loading="providersLoading" @click="loadProviders">重试</el-button>
                  </div>
                  <label v-if="supportsSourceUrl" class="management-field"
                    >来源 URL<el-input
                      v-model="scrapeUrl"
                      clearable
                      maxlength="2048"
                      :placeholder="sourceUrlPlaceholder"
                      aria-label="刮削来源 URL"
                      :disabled="scrapeLoading"
                  /></label>
                  <div class="management-field">
                    <span>查询文件名</span><code class="source-filename">{{ item.filename }}</code>
                    <span class="field-hint muted">按文件名查询，忽略扩展名。Stash 还会忽略末尾的 C/CH 字幕后缀，原文件名和字幕标记保持不变。</span>
                  </div>
                  <el-button type="primary" :loading="scrapeLoading" :disabled="!canRescrape || translateLoading" @click="onRescrape">
                    开始刮削
                  </el-button>
                </div>
              </details>
              <button type="button" :disabled="renameLoading" @click="openRename">
                <MenuIcon name="folder" subtle />重命名文件
              </button>
              <button type="button" v-if="canDelete" class="delete-file" :disabled="deleteLoading" @click="onDelete">
                <MenuIcon name="trash" subtle />{{ deleteButtonLabel }}
              </button>
            </div>
          </details>
        </aside>
      </div>

      <el-dialog v-if="showImage" v-model="coverPreviewVisible" title="完整封面" width="min(1100px, 94vw)" append-to-body>
        <img class="cover-original" :src="cover" :alt="item.title || item.filename" />
      </el-dialog>
      <el-dialog v-model="renameVisible" title="重命名文件" width="min(440px, 92vw)">
        <p class="dialog-help">新文件名使用扩展名 {{ renameExt || '（无）' }}，归属明确的字幕会同步改名。</p>
        <el-input
          v-model="renameInput"
          placeholder="新文件名"
          aria-label="新文件名"
          :disabled="renameLoading"
          clearable
          @keyup.enter="doRename"
        />
        <template #footer
          ><el-button @click="renameVisible = false">取消</el-button
          ><el-button type="primary" :loading="renameLoading" @click="doRename"
            >确认重命名</el-button
          ></template
        >
      </el-dialog>
      <MediaEditDialog v-if="editVisible" :key="item.id" v-model="editVisible" :media="item" @saved="onMetadataSaved" />
    </template>
    <div v-else class="detail-empty">
      <AppIcon name="film" :size="36" />
      <h2>暂时无法加载影片</h2>
      <p>可以重新尝试，或返回媒体库查看其他影片。</p>
      <el-button @click="load">重新加载</el-button>
      <el-button @click="goBack">返回上一页</el-button>
    </div>
  </div>
</template>
<style scoped>
.detail {
  --art-width: min(82vw, 117svh, 1420px);
  display: grid;
  align-items: end;
  min-height: max(470px, calc(var(--art-width) * 2 / 3));
  padding-block: calc(var(--topbar-height) + 86px) clamp(46px, 7vh, 94px);
  color: var(--text);
}
.back-btn {
  display: grid;
  place-items: center;
  position: absolute;
  top: calc(var(--topbar-height) + 8px);
  left: var(--page-inset);
  z-index: 1;
  width: 44px;
  height: 44px;
  border-radius: 50%;
  border: 1px solid #ffffff26;
  background: #11151c66;
  color: white;
  backdrop-filter: blur(14px);
  cursor: pointer;
}
.cover-wrap {
  position: absolute;
  inset: 0 0 auto auto;
  width: var(--art-width);
  aspect-ratio: var(--poster-ratio);
  background: var(--panel);
}
.cover-wrap::after {
  content: '';
  position: absolute;
  inset: 0;
  background:
    linear-gradient(to right, var(--bg), color-mix(in srgb, var(--bg) 84%, transparent) 18%, transparent 68%),
    linear-gradient(to top, var(--bg), transparent 46%);
  pointer-events: none;
}
.cover-open,
.cover-wrap > :deep(.cover-placeholder) {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}
.cover-wrap :deep(.caption) { display: none }
.cover-open:focus-visible { outline-offset: -5px }
.cover-open {
  padding: 0;
  border: 0;
  background: transparent;
  cursor: zoom-in;
}
.cover {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: fill;
}
.cover-original {
  display: block;
  width: auto;
  height: auto;
  max-width: 100%;
  max-height: 75dvh;
  margin: 0 auto;
  object-fit: contain;
}
.source-filename {
  overflow-wrap: anywhere;
  font-size: 13px;
}
.provider-feedback {
  display: flex;
  align-items: baseline;
  gap: 10px;
  color: var(--muted);
  font-size: 11px;
  overflow-wrap: anywhere;
}
.provider-feedback > span {
  flex: 1;
  min-width: 0;
}
.cover-retry {
  position: absolute;
  right: var(--gutter);
  top: calc(var(--topbar-height) + 8px);
  z-index: 1;
  min-height: 44px;
  border: 0;
  border-radius: 22px;
  padding: 0 14px;
  color: var(--text);
  background: var(--panel);
  cursor: pointer;
}
.hero-info { position: relative; width: min(46%, 620px) }
.number {
  font: 600 13px var(--font-mono);
  margin: 0 0 8px;
  letter-spacing: .08em;
  overflow-wrap: anywhere;
}
.title-row { display: flex; align-items: center }
.detail-title {
  font-size: clamp(34px, 4.5vw, 76px);
  line-height: 1.16;
  font-weight: 700;
  margin: 0;
  overflow-wrap: anywhere;
}
.detail-title:not(.expanded) {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.title-toggle {
  min-width: 44px;
  min-height: 44px;
  border: 0;
  background: transparent;
  color: inherit;
  cursor: pointer;
}
.title-toggle[aria-expanded=true] .app-icon { transform: rotate(180deg) }
.meta-line, .rating, .tag, .section-heading {
  display: flex;
  align-items: center;
}
.meta-line {
  flex-wrap: wrap;
  margin-top: 14px;
  font-size: 15px;
  font-weight: 500;
  color: var(--text-soft);
  gap: 8px 18px;
}
.meta-line:empty { display: none }
.rating { gap: 5px; color: var(--text); font-weight: 600 }
.rating svg { fill: #edac32; stroke: #edac32 }
.sub-badge {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 5px;
  border: 1px solid currentColor;
}
.primary-actions {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto;
  width: min(100%, 386px);
  gap: 12px;
  margin-top: 26px;
  --action-size: 52px;
}
.btn-play, .btn-fav, .primary-actions :deep(.ep-disclosure) {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 0;
  height: var(--action-size);
  border-radius: 40px;
  color: var(--text);
  background: color-mix(in srgb, var(--text) 13%, transparent);
  backdrop-filter: blur(16px);
  border: 0;
  cursor: pointer;
  transition: transform var(--dur-2) var(--ease-out), background-color var(--dur-2);
}
.btn-fav, .primary-actions :deep(.ep-disclosure) { width: var(--action-size) }
.btn-play {
  font-size: 16px;
  font-weight: 650;
  color: var(--bg);
  background: var(--text);
}
.btn-play svg, .btn-fav.on svg { fill: currentColor }
.btn-fav.on { color: var(--danger) }
.primary-actions :deep(.ep-disclosure[aria-expanded=true]) {
  color: var(--bg);
  background: var(--text);
}
.primary-actions > button:active, .primary-actions :deep(.ep-disclosure:active) { transform: scale(.96) }
button:disabled { opacity: .55; cursor: default }
.btn-spin {
  width: 16px;
  height: 16px;
  border: 2px solid currentColor;
  border-right-color: transparent;
  border-radius: 50%;
  animation: spin 0.75s linear infinite;
}
@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
.detail-content {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(320px, 34%);
  gap: clamp(40px, 6vw, 110px);
  padding-top: 18px;
  align-items: start;
}
.editorial { display: grid; gap: 28px; min-width: 0 }
.content-section { min-width: 0 }
h2 { margin: 0; font-size: 21px; font-weight: 650 }
.section-heading { gap: 10px; margin-bottom: 16px }
.section-heading span { font-size: 13px; color: var(--muted) }
.plot { margin: 10px 0 0; line-height: 1.85; color: var(--text-soft); overflow-wrap: anywhere; white-space: pre-line }
.tags, .actor-list { display: flex; gap: 10px; flex-wrap: wrap }
.actor-list { gap: 12px 18px }
.actor {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  padding: 0;
  color: var(--text);
  border: none;
  background: transparent;
  cursor: pointer;
  max-width: 100%;
  --portrait-size: 48px;
  font-size: 15px;
  font-weight: 500;
}
.actor > span:last-child { overflow-wrap: anywhere }
.tag {
  font-size: 14px;
  min-height: 44px;
  border-radius: 14px;
  padding: 0 15px;
  gap: 7px;
  background: color-mix(in srgb, var(--text) 6%, transparent);
  border: 0;
  color: var(--text-soft);
  overflow-wrap: anywhere;
  cursor: pointer;
}
.tag.accent, .tag:hover, .actor:hover { color: var(--accent) }
.file-panel {
  min-width: 0;
  padding-inline: var(--group-inset);
  border-radius: var(--group-radius);
  background: var(--group-bg);
}
.file-panel summary, .management-menu > button {
  position: relative;
  display: flex;
  align-items: center;
  gap: 12px;
  text-align: left;
  min-height: 66px;
  list-style: none;
  color: var(--text);
  font-size: 16px;
  font-weight: 500;
  cursor: pointer;
  transition: color .18s;
}
.file-panel summary > span { flex: none }
.file-panel > details + details > summary::before,
.management-menu > button::before,
.scrape-options > summary::before {
  content: '';
  position: absolute;
  inset: 0 0 auto 48px;
  height: 1px;
  background: var(--border-subtle);
}
.file-panel > details[open] + details > summary::before { left: 0 }
.file-panel summary::-webkit-details-marker { display: none }
.file-panel small {
  margin-left: auto;
  font-size: 13px;
  font-weight: 400;
  color: var(--muted);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.disclosure-arrow { color: var(--faint); transform: rotate(-90deg); transition: transform .22s }
details[open] > summary .disclosure-arrow { transform: none }
.file-facts {
  margin: 0;
  padding-block: 2px 18px;
  color: var(--muted);
  display: grid;
  gap: 12px;
  font-size: 13px;
}
.file-facts > div {
  display: grid;
  grid-template-columns: 72px minmax(0, 1fr);
}
.file-facts dd { margin: 0; color: var(--text-soft); overflow-wrap: anywhere; text-align: right }
.file-path { user-select: all; font: 12px/1.65 var(--font-mono) }
.management-menu { padding-bottom: 4px }
.management-menu > button, .scrape-options summary {
  width: 100%;
  padding: 0;
  min-height: 56px;
  background: transparent;
  border: none;
  color: var(--text-soft);
  font-size: 15px;
  font-weight: 450;
}
.management-menu .delete-file { color: var(--danger) }
.management-menu > button:disabled { opacity: .5; cursor: not-allowed }
@media (hover: hover) {
  .management-menu > button:enabled:not(.delete-file):hover, .file-panel summary:hover { color: var(--accent) }
  .management-menu .delete-file:hover { text-decoration: underline; text-underline-offset: 4px }
}
.file-panel summary:active, .management-menu > button:enabled:active { opacity: .7 }
.scrape-row, .management-field { display: grid; gap: 8px; min-width: 0 }
.scrape-row { padding: 6px 0 20px; gap: 16px }
.management-field { font-size: 14px }
.field-hint { font-size: 12px; color: var(--muted); line-height: 1.6 }
.scrape-row :deep(.el-select__wrapper), .scrape-row :deep(.el-input__wrapper), .scrape-row .el-button {
  min-height: 44px;
  border-radius: 12px;
}
.scrape-row :deep(.el-select__wrapper), .scrape-row :deep(.el-input__wrapper) { background: var(--bg) !important }
.player-wrap { scroll-margin-top: calc(var(--topbar-height) + 12px); padding-block: 20px }
.dialog-help {
  color: var(--muted);
  font-size: 12px;
  margin: 0 0 18px;
}

.detail-loading {
  color: var(--faint);
  font-size: 13px;
  min-height: 360px;
  display: grid;
  place-content: center;
  justify-items: center;
}
.loading-block {
  width: 60px;
  height: 80px;
  border-radius: 6px;
  background: var(--skeleton);
  animation: pulse 1.5s ease-in-out infinite;
}
@keyframes pulse {
  50% {
    opacity: 0.4;
  }
}
.detail-empty {
  min-height: 350px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: center;
  color: var(--faint);
}
.detail-empty h2 {
  color: var(--text-soft);
  font-size: 17px;
  margin-bottom: 0;
}
.detail-empty p {
  font-size: 12px;
  margin-bottom: 25px;
}

@media (max-width: 940px) {
  .detail-content { grid-template-columns: minmax(0,1fr); gap: 26px; padding-top: 30px }
  .editorial:not(:has(section)) { display: none }
  .detail {
    --art-width: 100%;
    min-height: 0;
    padding-block: max(144px, 54vw) 0;
  }
  .cover-wrap::after {
    background: linear-gradient(to bottom, #0003, transparent 28%, transparent 43%, var(--bg) 99%);
  }
  .hero-info { width: 100% }
  .primary-actions { width: min(100%, 510px); margin-top: 20px }
  .detail-title { font-size: clamp(30px, 6.8vw, 48px) }
  .number { font-size: 12px }
  .meta-line { gap: 8px 14px; font-size: 14px; margin-top: 10px }
  .actor-list { gap: 14px 22px }
  .editorial { gap: 22px }
}
@media (max-width: 480px) {
  .primary-actions { --action-size: 48px; gap: 10px }
  .btn-play { font-size: 14px }
  .tags { gap: 6px }
  .tag { font-size: 13px; padding: 0 11px }
  .actor { --portrait-size: 44px; gap: 7px; font-size: 14px }
  .actor-list { gap: 14px }
}
@media (max-height: 480px) and (min-width: 560px) {
  .detail {
    --art-width: 62vw;
    min-height: max(292px, 41.34vw);
    padding-block: 102px 10px;
  }
  .back-btn { top: var(--topbar-height) }
  .hero-info { width: 54% }
  .detail-title { font-size: 26px }
  .primary-actions { --action-size: 44px; gap: 8px; margin-top: 12px }
  .btn-play { font-size: 14px }
  .cover-wrap::after { background: linear-gradient(to right, var(--bg), transparent 70%), linear-gradient(to top, var(--bg), transparent 40%) }
}
</style>
