<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import VideoPlayer from '@/components/VideoPlayer.vue'
import CoverPlaceholder from '@/components/CoverPlaceholder.vue'
import FallbackImage from '@/components/FallbackImage.vue'
import MediaEditDialog from '@/components/MediaEditDialog.vue'
import AppIcon from '@/components/AppIcon.vue'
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
import { monogramChar, monogramStyle } from '@/utils/monogram'
import { useCoverImage } from '@/composables/useCoverImage'
import { mediaImageCandidates } from '@/utils/imageCandidates'
import { showUndoMessage } from '@/utils/undoMessage'

const props = defineProps<{ id: string }>()
const route = useRoute()
const router = useRouter()
const item = ref<MediaDetail | null>(null)
const play = ref<PlayInfo | null>(null)
const loading = ref(false)
const playing = ref(false)
const coverPreviewVisible = ref(false)
const editVisible = ref(false)
const favLoading = ref(false)
const playLoading = ref(false)
const resettingProgress = ref(false)
const position = computed(() => item.value?.progress?.position_sec ?? 0)
const playLabel = computed(() => {
  if (playLoading.value) return '准备中…'
  if (playing.value) return '回到播放器'
  return position.value >= 5 ? `从 ${formatTime(position.value)} 继续` : '立即播放'
})
let detailRequest = 0
let playRequest: AbortController | undefined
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
  if (!provider) return '尚未刮削'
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
  playRequest?.abort()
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
  playRequest?.abort()
  const controller = new AbortController()
  playRequest = controller
  const { signal } = controller
  const id = Number(props.id)
  playLoading.value = true
  try {
    const source = await playMedia(id, signal)
    if (signal.aborted || Number(props.id) !== id) return
    play.value = source
    playing.value = true
    await nextTick()
    if (!signal.aborted) showPlayer()
  } catch (e: unknown) {
    if (!signal.aborted) ElMessage.error(getErrorMessage(e, '获取播放地址失败'))
  } finally {
    if (playRequest === controller) {
      playRequest = undefined
      playLoading.value = false
    }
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

onMounted(() => {
  void load()
  void loadProviders()
})
onBeforeUnmount(() => {
  detailRequest++
  playRequest?.abort()
})
watch(() => props.id, load)
</script>

<template>
  <div class="page detail-page">
    <div class="top-actions">
      <button type="button" class="back-btn" @click="goBack">
        <AppIcon name="back" :size="17" />返回上一页
      </button>
      <span v-if="item" class="detail-state"
        ><span :class="{ ready: !!item.scraped_at }" />{{
          item.scraped_at ? '已刮削' : '待补全信息'
        }}</span
      >
    </div>
    <div v-if="loading && !item" class="detail-loading" role="status">
      <div class="loading-block" />
      <p>正在载入影片信息…</p>
    </div>
    <template v-else-if="item">
      <section class="detail" aria-label="影片信息与播放">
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
          <span v-if="isChineseSub" class="sub-badge">中文字幕</span>
          <button v-if="coverFailed" type="button" class="cover-retry" @click="resetCover">
            <AppIcon name="refresh" :size="16" />图片加载失败，重试
          </button>
        </div>
        <div class="hero-info">
          <div class="media-kicker">
            <AppIcon name="film" :size="15" /><span class="number">{{
              item.number || '未知番号'
            }}</span
            ><span class="media-type">{{
              item.source_type === 'local' ? '本地视频' : 'STRM 直链'
            }}</span>
          </div>
          <h1 class="detail-title">{{ item.title || item.filename }}</h1>
          <div class="meta-line">
            <span v-if="item.score != null" class="rating"
              ><AppIcon name="star" :size="14" />{{ item.score.toFixed(1) }}</span
            >
            <span v-if="item.release_date">{{ item.release_date }}</span>
            <span v-if="item.runtime"
              ><AppIcon name="clock" :size="13" />{{ item.runtime }} 分钟</span
            >
            <button
              v-if="item.studio"
              type="button"
              class="studio-link"
              title="查看该片商全部影片"
              @click="filterByStudio(item.studio)"
            >
              {{ item.studio }}
            </button>
          </div>
          <div class="primary-actions">
            <button type="button" class="btn-play" :disabled="playLoading || resettingProgress" @click="onPlay">
              <span v-if="playLoading" class="btn-spin" aria-hidden="true" />
              <AppIcon v-else name="play" :size="18" />
              <span>{{ playLabel }}</span>
            </button>
            <button
              type="button"
              class="btn-fav"
              :class="{ on: item.favorited }"
              :disabled="favLoading"
              :aria-pressed="item.favorited"
              @click="onToggleFav"
            >
              <span v-if="favLoading" class="btn-spin" aria-hidden="true" />
              <AppIcon v-else name="heart" :size="18" />
              <span>{{ item.favorited ? '已收藏' : '收藏影片' }}</span>
            </button>
          </div>
          <ExternalPlayersBar
            :media-id="item.id"
            :name="item.filename || item.number || item.title || 'video'"
            :play="play"
            @play-resolved="play = $event"
          />
        </div>
      </section>

      <section v-if="playing && play" ref="playerWrap" class="player-wrap" aria-label="视频播放器">
        <div class="section-heading">
          <h2>正在播放</h2>
          <span>{{ play.kind === 'local' ? '本地播放' : '直链播放' }}</span>
        </div>
        <VideoPlayer
          :key="item.id"
          :media-id="item.id"
          :src="play.play_url"
          :subtitles="play.subtitles || []"
          :autoplay="true"
        />
      </section>

      <div class="detail-content">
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
                <FallbackImage
                  :urls="[actor.image_url, actor.image_local_url]"
                  :alt="actor.name"
                >
                <span class="a-mono" :style="monogramStyle(actor.name)">{{
                  monogramChar({ title: actor.name })
                }}</span>
                </FallbackImage>
                <span>{{ actor.name }}</span>
              </button>
            </div>
          </section>
          <p v-if="!item.plot && !item.actors?.length" class="no-details">暂无剧情和演员信息。</p>
          <section v-if="tags.length" class="content-section detail-tags" aria-label="影片标签">
            <h2>标签</h2>
            <div class="tags">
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
          <h2>媒体信息</h2>
          <dl class="file-facts">
            <div>
              <dt>刮削来源</dt>
              <dd>{{ mediaProviderLabel }}</dd>
            </div>
            <div>
              <dt>文件格式</dt>
              <dd>
                {{ item.filename.split('.').pop()?.toUpperCase() || '—' }}
              </dd>
            </div>
            <div v-if="isLocal && fileSizeLabel">
              <dt>文件大小</dt>
              <dd>{{ fileSizeLabel }}</dd>
            </div>
          </dl>
          <div class="file-path">
            <span>文件路径</span>
            <p>{{ item.path }}</p>
          </div>
          <details class="maintenance">
            <summary>
              <AppIcon name="settings" :size="17" /><span
                >管理与刮削</span
              ><AppIcon name="down" class="disclosure-arrow" :size="16" />
            </summary>
            <div class="maintenance-content">
              <div class="record-actions">
                <el-button @click="editVisible = true">
                  <AppIcon name="edit" :size="16" />编辑信息
                </el-button>
                <el-button
                  v-if="position > 0 || playing"
                  :loading="resettingProgress"
                  :disabled="playLoading"
                  @click="onResetProgress"
                >清除观看记录</el-button>
              </div>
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
                  <span class="field-hint muted">默认按原文件名去掉扩展名查询。Stash 查询会移除末尾 C/CH 字幕后缀；文件名、编号与中文字幕标记保留。</span>
                </div>
                <div class="maintenance-actions">
                  <el-button
                    :loading="scrapeLoading"
                    :disabled="!canRescrape || translateLoading"
                    @click="onRescrape"
                    ><AppIcon name="refresh" :size="14" />重新刮削</el-button
                  ><el-button
                    :loading="translateLoading"
                    :disabled="!canTranslate || scrapeLoading"
                    @click="onTranslate"
                    ><AppIcon name="translate" :size="14" />翻译</el-button
                  >
                </div>
              </div>
              <div class="file-actions">
                <el-button :disabled="renameLoading" @click="openRename">重命名文件</el-button
                ><el-button
                  v-if="canDelete"
                  type="danger"
                  plain
                  :loading="deleteLoading"
                  :disabled="deleteLoading"
                  @click="onDelete"
                  >{{ deleteButtonLabel }}</el-button
                >
              </div>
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
      <MediaEditDialog :key="item.id" v-model="editVisible" :media="item" @saved="onMetadataSaved" />
    </template>
    <div v-else class="detail-empty">
      <AppIcon name="film" :size="36" />
      <h2>暂时无法加载影片</h2>
      <p>可以重新尝试，或返回媒体库查看其他影片。</p>
      <el-button @click="load">重新加载</el-button>
    </div>
  </div>
</template>
<style scoped>
.studio-link {
  border: 0;
  padding: 0;
  background: transparent;
  color: var(--muted);
  font-size: 12px;
  cursor: pointer;
  text-decoration: underline;
  text-decoration-color: var(--border-strong);
  text-underline-offset: 3px;
}
.studio-link:hover {
  color: var(--accent);
  text-decoration-color: var(--accent);
}
.tag-btn {
  background: transparent;
  cursor: pointer;
  transition: color 0.15s ease, border-color 0.15s ease, background-color 0.15s ease;
}
.tag-btn:hover {
  color: var(--accent);
  border-color: var(--accent-line);
  background: var(--accent-soft);
}
.top-actions {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 30px;
}
.back-btn {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  border: 0;
  background: none;
  color: var(--muted);
  padding: 4px 0;
  min-height: 32px;
  cursor: pointer;
  font-size: 12px;
}
.back-btn:hover {
  color: var(--accent);
}
.detail-state {
  display: inline-flex;
  gap: 7px;
  align-items: center;
  color: var(--faint);
  font-size: 11px;
}
.detail-state > span {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--faint);
}
.detail-state > span.ready {
  background: var(--accent);
}
.detail {
  display: grid;
  grid-template-columns: minmax(320px, 500px) minmax(0, 1fr);
  gap: clamp(28px, 3.2vw, 48px);
  align-items: start;
  padding-bottom: 38px;
  border-bottom: 1px solid var(--border-subtle);
}
.cover-wrap {
  position: relative;
  aspect-ratio: var(--poster-ratio);
  border-radius: var(--radius-card);
  overflow: hidden;
  background: var(--bg-elevated);
  box-shadow: var(--shadow-md);
}
.cover-wrap::after {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: inherit;
  box-shadow: var(--poster-ring);
  pointer-events: none;
  z-index: 2;
}
.cover-open,
.cover-wrap > :deep(.cover-placeholder) {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}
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
  bottom: 12px;
  left: 12px;
  right: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  min-height: 44px;
  padding: 8px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--panel);
  color: var(--text);
  cursor: pointer;
}
.sub-badge {
  position: absolute;
  top: 12px;
  left: 12px;
  z-index: 3;
  padding: 4px 10px;
  background: var(--poster-sub-bg);
  color: var(--poster-sub-fg);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  border-radius: 5px;
  font-size: 11px;
  font-weight: 600;
}
.hero-info {
  min-width: 0;
  padding-top: 8px;
}
.media-kicker {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--accent);
}
.number {
  min-width: 0;
  overflow-wrap: anywhere;
  font-family: var(--font-mono);
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.04em;
}
.media-type {
  font-size: 10px;
  color: var(--faint);
  border: 1px solid var(--border);
  padding: 1px 7px;
  border-radius: 4px;
  margin-left: 6px;
}
.detail-title {
  margin: 14px 0 14px;
  font-family: var(--font-display);
  font-size: clamp(22px, 2.1vw, 30px);
  font-weight: 600;
  line-height: 1.45;
  letter-spacing: -0.025em;
  text-wrap: pretty;
  overflow-wrap: anywhere;
}
.meta-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px 18px;
  margin: 0 0 22px;
  color: var(--muted);
  font-size: 13px;
}
.meta-line > span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.rating {
  color: var(--warning);
  font-family: var(--font-mono);
  font-weight: 600;
}
.rating :deep(svg) {
  fill: currentColor;
}
.tags {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}
.tag {
  color: var(--muted);
  border: 1px solid var(--border);
  border-radius: 5px;
  font-size: 11px;
  padding: 3px 9px;
}
.tag.accent {
  background: var(--accent-soft);
  color: var(--accent);
  border-color: var(--accent-line);
}
.primary-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 11px;
  margin: 0 0 8px;
}
.btn-play,
.btn-fav {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  min-height: 46px;
  padding: 0 26px;
  border-radius: var(--radius-sm);
  border: 1px solid transparent;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition:
    background-color var(--dur-1) var(--ease-out),
    border-color var(--dur-1) var(--ease-out),
    color var(--dur-1) var(--ease-out),
    box-shadow var(--dur-2) var(--ease-out),
    transform var(--dur-1) var(--ease-out);
}
.btn-play {
  background: var(--accent);
  color: var(--on-accent);
  box-shadow: 0 4px 14px var(--accent-glow);
}
.btn-play :deep(svg) {
  fill: currentColor;
  stroke-width: 1;
}
.btn-play :deep(svg),
.btn-fav :deep(svg) {
  flex-shrink: 0;
}
.btn-play:hover:not(:disabled) {
  background: var(--accent-hover);
  box-shadow: 0 6px 20px var(--accent-glow);
  transform: translateY(-1px);
}
.btn-play:active:not(:disabled) {
  transform: translateY(0);
}
.btn-fav {
  background: transparent;
  color: var(--text-soft);
  border-color: var(--border-strong);
}
.btn-fav:hover,
.btn-fav.on {
  color: var(--accent);
  border-color: var(--accent-line);
  background: var(--accent-soft);
}
.btn-fav.on :deep(svg) {
  fill: currentColor;
}
.btn-play:disabled,
.btn-fav:disabled {
  opacity: 0.6;
  cursor: wait;
}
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
.hero-info :deep(.external-players) {
  padding: 16px 0 0;
  border: 0;
  border-top: 1px solid var(--border-subtle);
  background: transparent;
  border-radius: 0;
  margin: 20px 0 0;
}
.hero-info :deep(.ep-toolbar) {
  gap: 8px;
}
.hero-info :deep(.ep-label) {
  font-size: 11px;
  letter-spacing: 0;
  margin-right: auto;
}
.hero-info :deep(.ep-action),
.hero-info :deep(.ep-toggle) {
  border: 0;
  background: transparent;
  padding: 0 5px;
  font-size: 10px;
}
.hero-info :deep(.ep-icon-btn) {
  width: 38px;
  height: 38px;
  border-radius: 8px;
}
.hero-info :deep(.ep-icon-btn img) {
  width: 25px;
  height: 25px;
}
.detail-content {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 324px;
  gap: 44px;
  padding-top: 34px;
  align-items: start;
}
.content-section + .content-section {
  margin-top: 35px;
}
.content-section.detail-tags {
  margin-top: 22px;
}
.content-section h2,
.file-panel h2,
.player-wrap h2 {
  font-size: 15px;
  font-weight: 600;
  margin: 0 0 17px;
}
.plot {
  font-size: 13px;
  color: var(--muted);
  line-height: 2;
  white-space: pre-line;
  margin: 0;
  overflow-wrap: anywhere;
}
.section-heading {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
}
.section-heading > span {
  font-size: 11px;
  color: var(--faint);
}
.actor-list {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
}
.actor {
  display: flex;
  align-items: center;
  flex-direction: column;
  gap: 9px;
  width: 84px;
  padding: 8px 6px;
  background: transparent;
  border: 1px solid transparent;
  border-radius: var(--radius-md);
  color: var(--muted);
  font-size: 12px;
  cursor: pointer;
  transition:
    color var(--dur-1) var(--ease-out),
    background-color var(--dur-1) var(--ease-out),
    border-color var(--dur-1) var(--ease-out);
}
.actor img,
.a-mono {
  width: 66px;
  height: 66px;
  border-radius: 50%;
  object-fit: cover;
  background: var(--panel-hover);
  border: 1px solid var(--border-subtle);
  transition:
    transform var(--dur-2) var(--ease-out),
    border-color var(--dur-2) var(--ease-out),
    box-shadow var(--dur-2) var(--ease-out);
}
.a-mono {
  display: grid;
  place-items: center;
  color: var(--text-soft);
  font-family: var(--font-display);
  font-size: 24px;
}
.actor:hover {
  color: var(--accent);
  background: var(--panel-hover);
  border-color: var(--border-subtle);
}
.actor:hover img,
.actor:hover .a-mono {
  transform: translateY(-2px);
  border-color: var(--accent-line);
  box-shadow: var(--shadow-sm);
}
.actor > span:last-child {
  display: block;
  width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.file-panel {
  position: sticky;
  top: 96px;
  padding: 22px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-sm);
  min-width: 0;
}
.file-panel h2 {
  font-size: 13px;
  margin-bottom: 20px;
}
.file-facts {
  display: grid;
  gap: 13px;
  margin: 0;
  font-size: 11px;
}
.file-facts > div {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 15px;
}
.file-facts dt,
.file-path > span {
  color: var(--faint);
  flex-shrink: 0;
}
.file-facts dd {
  margin: 0;
  color: var(--text-soft);
  text-align: right;
  overflow-wrap: anywhere;
}
.file-path {
  margin-top: 18px;
  font-size: 11px;
}
.file-path p {
  font-size: 10px;
  font-family: var(--font-mono);
  line-height: 1.8;
  color: var(--muted);
  overflow-wrap: anywhere;
  margin: 5px 0 0;
}
.maintenance {
  border-top: 1px solid var(--border);
  margin-top: 21px;
  padding-top: 18px;
}
.maintenance summary {
  display: flex;
  align-items: center;
  gap: 9px;
  list-style: none;
  cursor: pointer;
  color: var(--text-soft);
  font-size: 12px;
  min-height: 44px;
}
.maintenance summary::-webkit-details-marker {
  display: none;
}
.disclosure-arrow {
  margin-left: auto;
  color: var(--faint);
  transition: transform var(--dur-2);
}
.maintenance[open] .disclosure-arrow {
  transform: rotate(180deg);
}
.maintenance-content {
  padding-top: 12px;
}
.record-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  padding-bottom: 16px;
  margin-bottom: 16px;
  border-bottom: 1px solid var(--border-subtle);
}
.scrape-row {
  display: grid;
  gap: 14px;
}
.management-field {
  display: grid;
  gap: 6px;
  min-width: 0;
  color: var(--muted);
  font-size: 11px;
}
.scrape-row :deep(.el-select),
.scrape-row :deep(.el-input) {
  width: 100%;
}
.scrape-row :deep(.el-switch__label) {
  font-size: 11px;
}
.maintenance-actions,
.file-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.maintenance-actions > .el-button,
.file-actions > .el-button {
  flex: 1;
  padding-left: 10px;
  padding-right: 10px;
  font-size: 11px;
}
.file-actions {
  border-top: 1px solid var(--border-subtle);
  padding-top: 16px;
  margin-top: 20px;
}
.player-wrap {
  margin: 32px 0 8px;
  padding: 22px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  border-radius: 12px;
  scroll-margin-top: 100px;
}
.dialog-help {
  color: var(--muted);
  font-size: 12px;
  margin: 0 0 18px;
}
.no-details {
  color: var(--faint);
  font-size: 12px;
  margin: 0;
  padding: 12px 0;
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
@media (max-width: 1180px) {
  .detail {
    grid-template-columns: minmax(260px, 380px) minmax(0, 1fr);
    gap: 28px;
  }
  .detail-content {
    gap: 28px;
    grid-template-columns: minmax(0, 1fr) 290px;
  }
}
@media (max-width: 1000px) {
  .detail-content {
    grid-template-columns: minmax(0, 1fr);
  }
  .file-panel {
    position: static;
    max-width: none;
  }
  .file-facts {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 15px;
  }
  .file-facts > div {
    display: grid;
    gap: 5px;
  }
  .file-facts dd {
    text-align: left;
  }
  .scrape-row {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .file-actions > .el-button {
    flex: 0 1 auto;
  }
}
@media (max-width: 640px) {
  .detail-page {
    padding-top: 12px;
  }
  .top-actions {
    margin-bottom: 8px;
  }
  .back-btn {
    min-height: 44px;
  }
  .detail {
    grid-template-columns: minmax(0, 1fr);
    padding-bottom: 12px;
    gap: 12px;
  }
  .cover-wrap {
    width: 100%;
    margin: 0 auto;
  }
  .hero-info {
    display: flex;
    flex-direction: column;
    padding-top: 0;
  }
  .media-kicker {
    order: 1;
  }
  .detail-title {
    order: 2;
    font-size: 22px;
    line-height: 1.4;
    margin: 9px 0 12px;
  }
  .meta-line {
    order: 4;
    font-size: 12px;
    gap: 9px 14px;
    margin: 0 0 8px;
  }
  .tag {
    min-height: 44px;
  }
  .primary-actions {
    order: 3;
    gap: 8px;
    margin: 0 0 12px;
  }
  .btn-play,
  .btn-fav {
    padding: 0 12px;
    min-height: 48px;
  }
  .btn-play {
    flex: 1 1 auto;
  }
  .hero-info :deep(.external-players) {
    order: 5;
    margin: 6px 0 0;
    padding: 0;
    border: 0;
  }
  .hero-info :deep(.ep-action),
  .hero-info :deep(.ep-toggle) {
    padding: 0 8px;
    font-size: 12px;
  }
  .hero-info :deep(.ep-icon-btn) {
    width: 44px;
    height: 44px;
  }
  .detail-content {
    padding-top: 18px;
    gap: 27px;
  }
  .content-section h2 {
    margin-bottom: 10px;
  }
  .plot {
    font-size: 14px;
    line-height: 1.8;
  }
  .file-panel {
    padding: 19px;
  }
  .file-facts {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .scrape-row {
    grid-template-columns: minmax(0, 1fr);
  }
  .management-field {
    font-size: 12px;
  }
  .maintenance-actions > .el-button,
  .file-actions > .el-button,
  .record-actions > .el-button {
    min-height: 44px;
    flex: 1;
    font-size: 12px;
  }
  .actor-list {
    gap: 20px;
  }
  .player-wrap {
    padding: 12px;
    scroll-margin-top: 82px;
  }
}
@media (max-width: 640px) and (max-height: 620px) {
  .detail-page {
    padding-top: 8px;
  }
  .top-actions {
    margin-bottom: 4px;
  }
  .detail {
    gap: 8px;
  }
  .detail-title {
    font-size: 21px;
  }
}
</style>
