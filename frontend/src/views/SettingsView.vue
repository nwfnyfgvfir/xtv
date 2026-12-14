<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  cleanupImageBackups,
  getHealth,
  getImageBackupStatus,
  getMovieProviders,
  getSettings,
  testScraper,
  updateSettings,
} from '@/api/media'
import type { Health, ImageProxyMode, ScrapeSource, ScraperTestResult, Settings, TranslateProvider } from '@/api/types'
import { getErrorMessage } from '@/utils/errors'
import { formatFileSize } from '@/utils/format'
import { APP_VERSION } from '@/utils/version'
import AppIcon from '@/components/AppIcon.vue'
import LibraryOrderList from '@/components/LibraryOrderList.vue'
import ThemeGallery from '@/components/ThemeGallery.vue'
import { useAuth } from '@/composables/useAuth'
import { normalizeScrapeSource, scrapeSources } from '@/utils/scrapeSources'

const route = useRoute()
const router = useRouter()
const { isAuthenticated } = useAuth()
const appVersion = APP_VERSION

const settings = ref<Settings | null>(null)
const health = ref<Health | null>(null)
const form = ref({
  task_concurrency: 3,
  scrape_source: 'metatube' as ScrapeSource,
  scrape_source_priority: [] as ScrapeSource[],
  stash_base_url: '',
  stash_api_key: '',
  stash_scraper_priority: [] as string[],
  metatube_base_url: '',
  metatube_token: '',
  metatube_provider_priority: [] as string[],
  auto_scrape: true,
  auto_translate: true,
  translate_provider: 'google' as TranslateProvider,
  translate_google_proxy: false,
  translate_google_proxy_url: '',
  translate_deepl_api_key: '',
  translate_deepl_api_url: '',
  translate_deepl_free: true,
  translate_deepl_proxy: false,
  translate_deepl_proxy_url: '',
  translate_ai_api_url: 'https://api.openai.com/v1/chat/completions',
  translate_ai_api_key: '',
  translate_ai_model: '',
  image_proxy_mode: 'site' as ImageProxyMode,
  image_external_proxy_url: '',
  image_site_base_url: '',
  scan_extensions: '',
})
const saving = ref(false)
const providersRefreshing = ref(false)
const pageLoading = ref(true)
const healthChecking = ref(true)
const initialSnapshot = ref('')
const lastSavedAt = ref('')
const activeSection = ref('metadata')
const imageBackups = ref<Awaited<ReturnType<typeof getImageBackupStatus>> | null>(null)
const imageBackupsLoading = ref(false)
const imageCleanupLoading = ref(false)
async function refreshImageBackups() {
  imageBackupsLoading.value = true
  try {
    imageBackups.value = await getImageBackupStatus()
  } catch (error) {
    ElMessage.error(getErrorMessage(error, '获取图片备份状态失败'))
  } finally {
    imageBackupsLoading.value = false
  }
}
async function runCleanupBackups() {
  if (imageCleanupLoading.value) return
  imageCleanupLoading.value = true
  try {
    const res = await cleanupImageBackups()
    imageBackups.value = res.status
    const sizeText = formatFileSize(res.freed_bytes) || '0 B'
    ElMessage.success(
      `清理完成：移除 ${res.deleted_files} 个孤立文件、${res.deleted_records} 条冗余记录（释放 ${sizeText}）`,
    )
  } catch (error) {
    ElMessage.error(getErrorMessage(error, '清理未引用图片失败'))
  } finally {
    imageCleanupLoading.value = false
  }
}
watch(activeSection, (section) => {
  if (section === 'images') void refreshImageBackups()
})
const sections = [
  { id: 'appearance', label: '外观主题', icon: 'palette' },
  { id: 'libraries', label: '媒体库', icon: 'folder' },
  { id: 'metadata', label: '刮削来源', icon: 'server' },
  { id: 'translation', label: '自动翻译', icon: 'translate' },
  { id: 'images', label: '图片设置', icon: 'image' },
  { id: 'system', label: '系统状态', icon: 'shield' },
] as const
function applyRouteSection(raw: unknown) {
  const section = typeof raw === 'string' ? raw : ''
  if (sections.some((item) => item.id === section)) {
    activeSection.value = section
  }
}
applyRouteSection(route.query.section)
watch(() => route.query.section, applyRouteSection)
const isDirty = computed(
  () => Boolean(initialSnapshot.value) && JSON.stringify(form.value) !== initialSnapshot.value,
)
const leaveDialog = ref(false)
let leaveDecision: Promise<boolean> | undefined
let resolveLeave: ((allow: boolean) => void) | undefined
const priorityPick = ref<string[]>([])
const isStash = computed(() => form.value.scrape_source === 'stash')
const activeSourceFields = computed(() => scrapeSources[form.value.scrape_source])
const backendOptions = Object.entries(scrapeSources).map(([value, fields]) => ({ value, label: fields.label }))
const scraperTestQuery = ref('')
const scraperTestProvider = ref('')
const scraperTesting = ref(false)
const scraperTestResult = ref<ScraperTestResult | null>(null)

function moveBackendPriority(index: number, delta: number) {
  const next = [...form.value.scrape_source_priority]
  const target = index + delta
  if (target < 0 || target >= next.length) return
  ;[next[index], next[target]] = [next[target]!, next[index]!]
  form.value.scrape_source_priority = next
}
const activePriority = computed({
  get: () => form.value[activeSourceFields.value.priority],
  set: (value: string[]) => {
    form.value[activeSourceFields.value.priority] = value
  },
})
const savedSource = computed(() => normalizeScrapeSource(settings.value?.scrape_source))
const connectedSource = computed(() => scrapeSources[savedSource.value].label)
const sourceHealth = computed(() => health.value?.[savedSource.value])
const watcherIssues = computed(() => (health.value?.watcher?.libraries || []).filter((entry) => entry.error))
const sourceCredentialSet = computed(
  () => settings.value?.[scrapeSources[savedSource.value].credentialSet],
)

watch(
  () => form.value.scrape_source,
  () => {
    priorityPick.value = [...activePriority.value]
    scraperTestProvider.value = ''
    scraperTestResult.value = null
  },
)

const showExternalTpl = computed(() => form.value.image_proxy_mode === 'external')
const imageSiteBaseError = computed(() => {
  if (!form.value.image_site_base_url.trim()) return ''
  const base = form.value.image_site_base_url.trim().replace(/\/+$/, '')
  const error = '本站图片访问地址须为 HTTP(S) 基础地址，可包含部署子路径；不能包含账号、查询参数或片段'
  try {
    const url = new URL(base)
    const path = decodeURIComponent(url.pathname)
    if (!/^https?:\/\//i.test(base) || !url.hostname || url.username || url.password
      || /^https?:\/\/[^/]*@/i.test(base)
      || /[?#\s\\\x00-\x1f\x7f]/.test(base) || /[\s\\\x00-\x1f\x7f]/.test(path)) return error
    // Check the raw path too: URL() normalizes dot segments before validation.
    const rawPath = decodeURIComponent(base.replace(/^https?:\/\/[^/]+/i, ''))
    if (rawPath.includes('//') || rawPath.split('/').some(part => part === '.' || part === '..')) return error
    if (path.includes('/api/images')) return '请填写基础地址，不要填写 /api/images 图片接口路径'
  } catch {
    return error
  }
  return ''
})
const imageProxyError = computed(() => {
  if (!showExternalTpl.value) return ''
  const template = form.value.image_external_proxy_url.trim()
  if (!template.includes('{url}')) return '远程图片代理模板必须包含 {url}'
  const fields = [...template.matchAll(/\{([^{}]*)\}/g)].map(match => match[1])
  const rest = template.replace(/\{[^{}]*\}/g, '')
  if (fields.some(field => !['url', 'provider', 'id', 'quality'].includes(field || '')) || /[{}]/.test(rest)) {
    return '图片代理模板仅支持 {url}、{provider}、{id} 和 {quality}'
  }
  try {
    const url = new URL(template)
    if (!['http:', 'https:'].includes(url.protocol) || /[{}]/.test(url.host) || /\s/.test(template)) {
      return '请填写有效的 HTTP(S) 远程代理模板，变量应位于路径或查询参数中'
    }
  } catch {
    return '请填写有效的 HTTP(S) 远程代理模板'
  }
  return ''
})
const needsMovieIdentity = computed(() => /\{(?:provider|id)\}/.test(form.value.image_external_proxy_url))
function useMetaTubeImageTemplate() {
  const base = form.value.metatube_base_url.trim().replace(/\/+$/, '')
  if (!base) {
    ElMessage.warning('请先在刮削来源中填写 MetaTube 服务地址')
    return
  }
  form.value.image_external_proxy_url = `${base}/v1/images/primary/{provider}/{id}?url={url}&quality={quality}`
}
const showGoogleProxy = computed(() => form.value.translate_provider === 'google')
const showGoogleProxyUrl = computed(
  () => showGoogleProxy.value && form.value.translate_google_proxy,
)
const showDeepL = computed(() => form.value.translate_provider === 'deepl')
const showAI = computed(() => form.value.translate_provider === 'ai')
const showDeepLProxyUrl = computed(() => showDeepL.value && form.value.translate_deepl_proxy)
const movieProviders = computed(() =>
  form.value.scrape_source === (settings.value?.scrape_source || 'metatube')
    ? settings.value?.movie_providers || []
    : [],
)
const providerCount = computed(() => movieProviders.value.length)

function providerLabel(id: string): string {
  return settings.value?.scrape_source === form.value.scrape_source
    ? settings.value?.movie_provider_labels?.[id] || id
    : id
}

/**
 * MetaTube / Cloudflare can return a multi-KB blob as the error string — and it
 * is not always valid JSON (the backend may pass a Python repr). Never dump it
 * raw: try JSON, then a loose key match, then fall back to a clamped string.
 */
function shortenError(raw: string | null | undefined, fallback = '未知'): string {
  if (!raw) return fallback
  let text: unknown = raw
  try {
    const obj = JSON.parse(raw)
    text = obj?.title || obj?.detail || obj?.error?.message || raw
  } catch {
    /* not valid JSON — try to pull a readable field out of the blob */
    const m = raw.match(/["'](?:title|detail|message)["']\s*:\s*["']([^"']{4,200})["']/)
    if (m) text = m[1]
  }
  const s = String(text).replace(/\s+/g, ' ').trim()
  return s.length > 180 ? `${s.slice(0, 177)}…` : s
}

const shortError = computed(() => shortenError(sourceHealth.value?.error))
const shortProvidersError = computed(() => shortenError(settings.value?.movie_providers_error, ''))

const allProviderOptions = computed(() => {
  const set = new Set(movieProviders.value)
  for (const p of activePriority.value) {
    if (p) set.add(p)
  }
  return Array.from(set).sort((a, b) => a.localeCompare(b))
})

function normalizeMode(mode: string | undefined): ImageProxyMode {
  if (mode === 'external') return mode
  return 'site'
}

function normalizeProvider(mode: string | undefined): TranslateProvider {
  if (mode === 'bing') return 'bing'
  if (mode === 'deepl') return 'deepl'
  if (mode === 'ai') return 'ai'
  return 'google'
}

function applySettingsToForm(s: Settings) {
  form.value.task_concurrency = s.task_concurrency ?? 3
  form.value.scrape_source = normalizeScrapeSource(s.scrape_source)
  form.value.scrape_source_priority = [...(s.scrape_source_priority || [])]
  form.value.stash_base_url = s.stash_base_url || ''
  form.value.stash_api_key = ''
  form.value.stash_scraper_priority = [...(s.stash_scraper_priority || [])]
  form.value.metatube_base_url = s.metatube_base_url
  form.value.auto_scrape = s.auto_scrape
  form.value.auto_translate = s.auto_translate !== false
  form.value.translate_provider = normalizeProvider(s.translate_provider)
  form.value.translate_google_proxy = Boolean(s.translate_google_proxy)
  form.value.translate_google_proxy_url = s.translate_google_proxy_url || ''
  form.value.translate_deepl_free = s.translate_deepl_free !== false
  form.value.translate_deepl_api_url = s.translate_deepl_api_url || ''
  form.value.translate_deepl_proxy = Boolean(s.translate_deepl_proxy)
  form.value.translate_deepl_proxy_url = s.translate_deepl_proxy_url || ''
  form.value.translate_ai_api_url =
    s.translate_ai_api_url ?? 'https://api.openai.com/v1/chat/completions'
  form.value.translate_ai_model = s.translate_ai_model || ''
  form.value.image_proxy_mode = normalizeMode(s.image_proxy_mode)
  form.value.image_external_proxy_url = s.image_external_proxy_url || ''
  form.value.image_site_base_url = s.image_site_base_url || ''
  form.value.scan_extensions = s.scan_extensions
  form.value.metatube_provider_priority = [...(s.metatube_provider_priority || [])]
  form.value.metatube_token = ''
  form.value.translate_deepl_api_key = ''
  form.value.translate_ai_api_key = ''
  priorityPick.value = [...activePriority.value]
  initialSnapshot.value = JSON.stringify(form.value)
}

async function refreshHealth(force = false) {
  healthChecking.value = true
  try {
    health.value = await getHealth(force)
  } catch {
    health.value = null
  } finally {
    healthChecking.value = false
  }
}

async function load() {
  pageLoading.value = true
  try {
    settings.value = await getSettings()
    applySettingsToForm(settings.value)
  } finally {
    pageLoading.value = false
  }
  void refreshHealth()
}

async function refreshProviders() {
  if (form.value.scrape_source !== settings.value?.scrape_source) {
    ElMessage.warning('切换刮削后端后，请先保存配置')
    return
  }
  providersRefreshing.value = true
  try {
    try {
      const data = await getMovieProviders()
      if (data.movie_providers?.length && settings.value) {
        settings.value = {
          ...settings.value,
          movie_providers: data.movie_providers,
          movie_provider_labels: data.movie_provider_labels,
          movie_providers_error: null,
          movie_providers_from_cache: Boolean(data.from_cache),
        }
      }
    } catch {
      /* fall through to full settings reload */
    }
    settings.value = await getSettings()
    ElMessage.success(`已刷新：共 ${settings.value.movie_providers?.length || 0} 个源`)
  } catch (e: unknown) {
    ElMessage.error(getErrorMessage(e, '刷新源列表失败'))
  } finally {
    providersRefreshing.value = false
  }
}

async function runScraperTest() {
  const query = scraperTestQuery.value.trim()
  if (!query) {
    ElMessage.warning('请输入用于测试的番号、标题或来源 URL')
    return
  }
  if (isDirty.value) {
    ElMessage.warning('测试使用已保存的服务地址与凭证，未保存的连接修改不会生效')
  }
  scraperTesting.value = true
  scraperTestResult.value = null
  try {
    scraperTestResult.value = await testScraper({
      source: form.value.scrape_source,
      query,
      provider: scraperTestProvider.value || undefined,
    })
  } catch (error) {
    ElMessage.error(getErrorMessage(error, '刮削器测试失败'))
  } finally {
    scraperTesting.value = false
  }
}

function onPriorityPickChange(vals: string[]) {
  const prev = activePriority.value
  const next: string[] = []
  for (const p of prev) {
    if (vals.includes(p)) next.push(p)
  }
  for (const p of vals) {
    if (!next.includes(p)) next.push(p)
  }
  activePriority.value = next
  priorityPick.value = [...next]
}

function movePriority(index: number, dir: -1 | 1) {
  const list = [...activePriority.value]
  const j = index + dir
  if (j < 0 || j >= list.length) return
  ;[list[index], list[j]] = [list[j], list[index]]
  activePriority.value = list
  priorityPick.value = [...list]
}

const priorityList = ref<HTMLUListElement | null>(null)
const draggingProvider = ref<string | null>(null)
let priorityDrag: { pointer: number; source: ScrapeSource; original: string[] } | null = null

function startPriorityDrag(event: PointerEvent, provider: string) {
  if (event.button !== 0 || activePriority.value.length < 2) return
  priorityDrag = { pointer: event.pointerId, source: form.value.scrape_source, original: [...activePriority.value] }
  draggingProvider.value = provider
  priorityList.value?.setPointerCapture(event.pointerId)
  event.preventDefault()
}

function movePriorityDrag(event: PointerEvent) {
  if (!priorityDrag || event.pointerId !== priorityDrag.pointer || !priorityList.value) return
  const rows = [...priorityList.value.querySelectorAll<HTMLLIElement>('li')]
  const index = rows.findIndex((row) => {
    const rect = row.getBoundingClientRect()
    return event.clientY >= rect.top && event.clientY <= rect.bottom
  })
  const from = activePriority.value.indexOf(draggingProvider.value || '')
  if (index < 0 || from < 0 || from === index) return
  const list = [...activePriority.value]
  list.splice(index, 0, ...list.splice(from, 1))
  activePriority.value = list
  priorityPick.value = [...list]
}

function endPriorityDrag(event: PointerEvent) {
  if (!priorityDrag || event.pointerId !== priorityDrag.pointer) return
  if (event.type === 'pointercancel' || event.type === 'lostpointercapture') {
    form.value[scrapeSources[priorityDrag.source].priority] = priorityDrag.original
    priorityPick.value = [...activePriority.value]
  }
  priorityDrag = null
  draggingProvider.value = null
}

function removePriority(index: number) {
  const list = activePriority.value.filter((_, i) => i !== index)
  activePriority.value = list
  priorityPick.value = [...list]
}

async function save() {
  if (saving.value) return false
  if (imageProxyError.value || imageSiteBaseError.value) {
    activeSection.value = 'images'
    ElMessage.warning(imageSiteBaseError.value || imageProxyError.value)
    return false
  }
  if (isStash.value && !form.value.stash_base_url.trim()) {
    activeSection.value = 'metadata'
    ElMessage.warning('请填写 Stash 服务地址')
    return false
  }
  if (
    form.value.auto_translate &&
    showAI.value &&
    (!form.value.translate_ai_api_url.trim() || !form.value.translate_ai_model.trim())
  ) {
    activeSection.value = 'translation'
    ElMessage.warning('请填写 AI API 地址和模型名称')
    return false
  }
  saving.value = true
  try {
    const body: Record<string, unknown> = {
      scrape_source: form.value.scrape_source,
      scrape_source_priority: form.value.scrape_source_priority,
      stash_base_url: form.value.stash_base_url.trim(),
      stash_scraper_priority: form.value.stash_scraper_priority,
      metatube_base_url: form.value.metatube_base_url,
      auto_scrape: form.value.auto_scrape,
      auto_translate: form.value.auto_translate,
      translate_provider: form.value.translate_provider,
      translate_google_proxy: form.value.translate_google_proxy,
      translate_google_proxy_url: form.value.translate_google_proxy_url,
      translate_deepl_free: form.value.translate_deepl_free,
      translate_deepl_api_url: form.value.translate_deepl_api_url,
      translate_deepl_proxy: form.value.translate_deepl_proxy,
      translate_deepl_proxy_url: form.value.translate_deepl_proxy_url,
      translate_ai_api_url: form.value.translate_ai_api_url.trim(),
      translate_ai_model: form.value.translate_ai_model.trim(),
      image_proxy_mode: form.value.image_proxy_mode,
      image_external_proxy_url: form.value.image_external_proxy_url,
      image_site_base_url: form.value.image_site_base_url.trim(),
      scan_extensions: form.value.scan_extensions,
      task_concurrency: form.value.task_concurrency,
      metatube_provider_priority: form.value.metatube_provider_priority,
    }
    if (form.value.metatube_token) body.metatube_token = form.value.metatube_token
    if (form.value.stash_api_key.trim()) body.stash_api_key = form.value.stash_api_key.trim()
    if (form.value.translate_deepl_api_key) {
      body.translate_deepl_api_key = form.value.translate_deepl_api_key
    }
    if (form.value.translate_ai_api_key.trim()) {
      body.translate_ai_api_key = form.value.translate_ai_api_key.trim()
    }
    settings.value = await updateSettings(body)
    applySettingsToForm(settings.value)
    lastSavedAt.value = new Date().toLocaleTimeString('zh-CN', {
      hour: '2-digit',
      minute: '2-digit',
    })
    void refreshHealth()
    ElMessage.success('设置已保存')
    return true
  } catch (e: unknown) {
    ElMessage.error(getErrorMessage(e, '保存失败'))
    return false
  } finally {
    saving.value = false
  }
}

function finishLeave(allow: boolean) {
  leaveDialog.value = false
  resolveLeave?.(allow)
  resolveLeave = undefined
  leaveDecision = undefined
}

async function saveAndLeave() {
  finishLeave(await save())
}

onBeforeRouteLeave((to) => {
  if (to.name === 'login' && !isAuthenticated.value) {
    finishLeave(false)
    return true
  }
  if (leaveDecision) return leaveDecision
  if (!isDirty.value) return true
  if (saving.value) return false
  leaveDialog.value = true
  leaveDecision = new Promise((resolve) => {
    resolveLeave = resolve
  })
  return leaveDecision
})

function warnBeforeUnload(event: BeforeUnloadEvent) {
  event.preventDefault()
  event.returnValue = true
}

watch(isDirty, (dirty) => {
  if (dirty) window.addEventListener('beforeunload', warnBeforeUnload)
  else window.removeEventListener('beforeunload', warnBeforeUnload)
})

onMounted(() => {
  void load().catch((e: unknown) => ElMessage.error(getErrorMessage(e, '无法读取设置')))
})
onBeforeUnmount(() => {
  finishLeave(false)
  window.removeEventListener('beforeunload', warnBeforeUnload)
})
</script>

<template>
  <div class="page settings-page">
    <header class="page-header">
      <div>
        <p class="page-kicker">按照你的方式运行</p>
        <h1 class="page-title">设置</h1>
        <p class="page-description">媒体库、刮削与翻译，一处管理。</p>
      </div>
      <el-button
        v-if="activeSection !== 'appearance' || isDirty"
        type="primary"
        :loading="saving"
        :disabled="pageLoading || !settings"
        @click="save"
        ><AppIcon name="check" :size="16" />保存设置</el-button
      >
    </header>
    <div class="settings-layout">
      <nav class="settings-navigation" aria-label="设置分类">
        <button
          v-for="section in sections"
          :key="section.id"
          type="button"
          :class="{ active: activeSection === section.id }"
          :aria-pressed="activeSection === section.id"
          @click="activeSection = section.id"
        >
          <AppIcon :name="section.icon" :size="17" /><span>{{ section.label }}</span>
        </button>
      </nav>
      <div class="settings-content" :inert="saving">
        <section
          v-show="activeSection === 'appearance'"
          class="settings-panel"
          aria-labelledby="appearance-heading"
        >
          <header class="panel-heading">
            <div>
              <h2 id="appearance-heading">外观主题</h2>
              <p>选择界面色调、排版气质与封面排布密度，随时切换即刻生效。</p>
            </div>
          </header>
          <ThemeGallery />
        </section>
        <div v-if="activeSection !== 'appearance' && pageLoading" class="settings-loading" role="status">
          <div />
          <div />
          <div />
          <p>正在读取配置…</p>
        </div>
        <div v-else-if="activeSection !== 'appearance' && !settings" class="settings-error">
          <AppIcon name="server" :size="32" />
          <p>暂时无法读取设置</p>
          <el-button @click="load">重新加载</el-button>
        </div>
        <template v-if="settings">
        <section
          v-show="activeSection === 'metadata'"
          class="settings-panel"
          aria-labelledby="metadata-heading"
        >
          <header class="panel-heading">
            <div>
              <h2 id="metadata-heading">刮削来源</h2>
              <p>连接元数据服务，选择适合你收藏的刮削器。</p>
            </div>
            <span
              class="connection-badge"
              :class="{
                healthy: sourceHealth?.ok,
                failed: !healthChecking && health && !sourceHealth?.ok,
              }"
              ><i />{{
                healthChecking
                  ? '正在检查连接'
                  : sourceHealth?.ok
                    ? `${connectedSource} 已连接`
                    : '连接待检查'
              }}</span
            >
          </header>
          <el-form class="settings-form" label-position="top" @submit.prevent="save">
            <el-form-item label="刮削后端">
              <el-select v-model="form.scrape_source" style="width: 100%">
                <el-option label="MetaTube" value="metatube" />
                <el-option label="Stash（社区刮削器 / Stash-box）" value="stash" />
              </el-select>
            </el-form-item>
            <template v-if="isStash">
              <el-form-item label="Stash 服务地址">
                <el-input v-model="form.stash_base_url" placeholder="http://stash:9999" />
                <span class="field-hint muted block">填写服务根地址或完整的 /graphql 地址</span>
              </el-form-item>
              <el-form-item label="Stash API Key">
                <el-input
                  v-model="form.stash_api_key"
                  type="password"
                  show-password
                  placeholder="留空则不修改"
                />
                <span class="field-hint muted block">
                  {{ settings?.stash_api_key_set ? '已配置' : '未配置' }} · 在 Stash「设置 → 安全 →
                  身份验证」中获取；未开启鉴权可留空
                </span>
              </el-form-item>
              <p class="field-hint muted span-full">
                自动读取 Stash 中已安装的社区刮削器和已配置的 Stash-box（如
                StashDB）。保存连接配置后刷新源列表，再设置优先级；Stash-box 的地址和凭证由 Stash
                管理。仅支持 URL 的刮削器需在详情页填写来源 URL。
              </p>
            </template>
            <template v-else>
              <el-form-item label="MetaTube URL">
                <el-input v-model="form.metatube_base_url" />
              </el-form-item>
              <el-form-item label="MetaTube Token">
                <el-input
                  v-model="form.metatube_token"
                  type="password"
                  show-password
                  placeholder="留空则不修改"
                />
              </el-form-item>
            </template>

            <el-form-item label="刮削后端优先级" class="span-full">
              <div class="priority-block">
                <el-select v-model="form.scrape_source_priority" multiple
                  placeholder="留空仅使用当前默认后端" aria-label="刮削后端优先级" style="width: 100%">
                  <el-option v-for="backend in backendOptions" :key="backend.value"
                    :label="backend.label" :value="backend.value" />
                </el-select>
                <ul v-if="form.scrape_source_priority.length" class="priority-list backend-priority-list">
                  <li v-for="(source, index) in form.scrape_source_priority" :key="source">
                    <span class="pri-idx">{{ index + 1 }}</span>
                    <span class="pri-name">{{ scrapeSources[source].label }}</span>
                    <span class="pri-actions">
                      <el-button size="small" text :disabled="index === 0"
                        :aria-label="`上移后端 ${scrapeSources[source].label}`"
                        @click="moveBackendPriority(index, -1)">↑</el-button>
                      <el-button size="small" text :disabled="index === form.scrape_source_priority.length - 1"
                        :aria-label="`下移后端 ${scrapeSources[source].label}`"
                        @click="moveBackendPriority(index, 1)">↓</el-button>
                    </span>
                  </li>
                </ul>
                <span class="field-hint muted block">
                  按列表顺序尝试已配置的后端；该后端的适用刮削器全部未命中或执行失败后，继续下一个后端，命中即停止。
                  仅尝试列表中的后端；留空时只使用上方选择的默认后端。详情页明确指定后端或刮削器时，仅使用指定选择。
                </span>
              </div>
            </el-form-item>

            <el-form-item label="刮削器列表">
              <div class="providers-meta">
                <span class="muted">共 {{ providerCount }} 个刮削器</span>
                <el-button :loading="providersRefreshing" @click="refreshProviders">
                  刷新源列表
                </el-button>
              </div>
              <p
                v-if="
                  settings?.scrape_source === form.scrape_source && settings?.movie_providers_error
                "
                class="warn-line"
                :title="settings.movie_providers_error"
              >
                实时拉取失败：{{ shortProvidersError }}
                <span v-if="settings.movie_providers_from_cache">（已使用缓存列表）</span>
              </p>
            </el-form-item>

            <el-form-item label="刮削器优先级" class="span-full">
              <div class="priority-block">
                <el-select
                  :model-value="priorityPick"
                  multiple
                  filterable
                  allow-create
                  default-first-option
                  clearable
                  placeholder="从全部源中选择并按顺序排列"
                  style="width: 100%"
                  @update:model-value="onPriorityPickChange"
                >
                  <el-option
                    v-for="p in allProviderOptions"
                    :key="p"
                    :label="providerLabel(p)"
                    :value="p"
                  />
                </el-select>
                <ul v-if="activePriority.length" ref="priorityList" class="priority-list"
                  @pointermove="movePriorityDrag" @pointerup="endPriorityDrag"
                  @pointercancel="endPriorityDrag" @lostpointercapture="endPriorityDrag">
                  <li v-for="(p, i) in activePriority" :key="p" :class="{ 'is-dragging': draggingProvider === p }">
                    <button
                      type="button"
                      class="priority-drag-handle"
                      :aria-label="`拖动调整 ${providerLabel(p)} 的优先级`"
                      :aria-pressed="draggingProvider === p"
                      :disabled="activePriority.length < 2"
                      @pointerdown="startPriorityDrag($event, p)"
                    ><span aria-hidden="true">⠿</span></button>
                    <span class="pri-idx">{{ i + 1 }}</span>
                    <span class="pri-name" :title="providerLabel(p)">{{ providerLabel(p) }}</span>
                    <span class="pri-actions">
                      <el-button size="small" text :disabled="i === 0" :aria-label="`上移 ${providerLabel(p)}`" @click="movePriority(i, -1)">
                        ↑
                      </el-button>
                      <el-button
                        size="small"
                        text
                        :disabled="i === activePriority.length - 1"
                        :aria-label="`下移 ${providerLabel(p)}`"
                        @click="movePriority(i, 1)"
                      >
                        ↓
                      </el-button>
                      <el-button size="small" text type="danger" :aria-label="`移除优先源 ${providerLabel(p)}`" @click="removePriority(i)">
                        ×
                      </el-button>
                    </span>
                  </li>
                </ul>
                <span class="field-hint muted block">
                  优先按列表从上到下尝试；全部失败或无结果后，继续尝试其余可用源。拖动手柄可调整顺序，命中后停止。
                </span>
              </div>
            </el-form-item>

            <section class="scraper-test span-full" aria-labelledby="scraper-test-heading">
              <header class="scraper-test-heading">
                <div>
                  <h3 id="scraper-test-heading">测试刮削器</h3>
                  <p>执行一次真实查询并预览返回结果，不会修改媒体库。服务地址和凭证使用已保存的配置。</p>
                </div>
              </header>
              <div class="scraper-test-fields">
                <el-select
                  v-model="scraperTestProvider"
                  clearable
                  filterable
                  placeholder="按当前优先级或自动选择"
                  aria-label="测试刮削器"
                >
                  <el-option label="按当前优先级或自动选择" value="" />
                  <el-option
                    v-for="provider in allProviderOptions"
                    :key="`test-${provider}`"
                    :label="providerLabel(provider)"
                    :value="provider"
                  />
                </el-select>
                <el-input
                  v-model="scraperTestQuery"
                  clearable
                  maxlength="2048"
                  :placeholder="isStash ? '输入番号、标题或来源 URL' : '输入番号或标题，例如 SSIS-001'"
                  aria-label="刮削器测试查询"
                  @keydown.enter.prevent="runScraperTest"
                />
                <el-button type="primary" :loading="scraperTesting" @click="runScraperTest">
                  <AppIcon name="search" :size="14" />开始测试
                </el-button>
              </div>
              <div
                v-if="scraperTestResult"
                class="scraper-test-result"
                :class="{ matched: scraperTestResult.matched, missed: !scraperTestResult.matched }"
                role="status"
              >
                <div class="scraper-test-status">
                  <strong>{{ scraperTestResult.matched ? '匹配成功' : '未找到匹配结果' }}</strong>
                  <span>{{ scrapeSources[scraperTestResult.source].label }} · {{ scraperTestResult.elapsed_ms }} ms</span>
                </div>
                <dl v-if="scraperTestResult.result" class="scraper-test-facts">
                  <div><dt>标题</dt><dd>{{ scraperTestResult.result.title || '—' }}</dd></div>
                  <div><dt>番号</dt><dd>{{ scraperTestResult.result.number || '—' }}</dd></div>
                  <div><dt>来源</dt><dd>{{ scraperTestResult.result.provider || '—' }}</dd></div>
                  <div><dt>发行日期</dt><dd>{{ scraperTestResult.result.release_date || '—' }}</dd></div>
                  <div class="wide"><dt>演员</dt><dd>{{ scraperTestResult.result.actors?.join('、') || '—' }}</dd></div>
                </dl>
                <details v-if="scraperTestResult.result" class="scraper-test-json">
                  <summary>查看完整返回</summary>
                  <pre>{{ JSON.stringify(scraperTestResult.result, null, 2) }}</pre>
                </details>
                <p v-else>连接与查询已完成，但当前输入没有命中；可更换刮削器或查询内容后重试。</p>
              </div>
            </section>

          </el-form>
        </section>
        <section
          v-show="activeSection === 'libraries'"
          class="settings-panel"
          aria-labelledby="libraries-heading"
        >
          <header class="panel-heading">
            <div>
              <h2 id="libraries-heading">媒体库</h2>
              <p>管理扫描与目录变更，保持你的收藏井然有序。</p>
            </div>
          </header>
          <el-form class="settings-form" label-position="top" @submit.prevent="save">
            <el-form-item label="自动刮削">
              <el-switch v-model="form.auto_scrape" />
            </el-form-item>
            <el-form-item label="并发刮削数量">
              <el-input-number v-model="form.task_concurrency" :min="1" :max="8" aria-label="并发刮削数量" />
              <span class="field-hint muted block">默认同时处理 3 部影片，每部影片按来源优先级依次查询。修改将在当前任务结束后生效。</span>
            </el-form-item>
            <el-form-item label="扫描扩展名">
              <el-input v-model="form.scan_extensions" />
              <span class="field-hint muted block">逗号分隔；不扫描 .ts 文件。</span>
            </el-form-item>
          </el-form>
          <h3>媒体库顺序</h3>
          <LibraryOrderList />
          <div class="directory-info">
            <AppIcon name="folder" :size="18" />
            <div>
              <span>媒体根目录</span><code>{{ settings.media_root }}</code>
            </div>
          </div>
          <div class="maintenance-link">
            <div>
              <h3>整理重复影片</h3>
              <p>查找跨库和同库重复项，选择需要保留的版本。</p>
            </div>
            <el-button @click="router.push({ name: 'duplicates' })"
              >查看重复项<AppIcon name="chevron" :size="14"
            /></el-button>
          </div>
        </section>
        <section
          v-show="activeSection === 'translation'"
          class="settings-panel"
          aria-labelledby="translation-heading"
        >
          <header class="panel-heading">
            <div>
              <h2 id="translation-heading">自动翻译</h2>
              <p>将标题、简介和标签翻译为简体中文，演员姓名保持原样。</p>
            </div>
          </header>
          <el-form class="settings-form" label-position="top" @submit.prevent="save">
            <el-form-item label="刮削后自动翻译">
              <el-switch v-model="form.auto_translate" />
              <span class="field-hint muted">日文标题/简介/标签 → 简中（不翻译演员名）</span>
            </el-form-item>
            <el-form-item label="翻译服务">
              <el-select
                v-model="form.translate_provider"
                style="width: 100%"
                :disabled="!form.auto_translate"
              >
                <el-option label="免费 Google（gtx）" value="google" />
                <el-option label="免费必应（Edge）" value="bing" />
                <el-option label="DeepL（需 API Key）" value="deepl" />
                <el-option label="AI 翻译（OpenAI 兼容）" value="ai" />
              </el-select>
            </el-form-item>
            <el-form-item v-if="showGoogleProxy" label="Google 走代理">
              <el-switch v-model="form.translate_google_proxy" />
              <span class="field-hint muted">仅 Google gtx；关闭则直连</span>
            </el-form-item>
            <el-form-item v-if="showGoogleProxyUrl" label="Google 代理地址">
              <el-input
                v-model="form.translate_google_proxy_url"
                placeholder="http://127.0.0.1:7890"
              />
              <span class="field-hint muted block">
                支持 <code>http://</code> / <code>https://</code> / <code>socks5://</code> /
                <code>socks5h://</code>
              </span>
            </el-form-item>
            <template v-if="showDeepL">
              <el-form-item label="DeepL API Key">
                <el-input
                  v-model="form.translate_deepl_api_key"
                  type="password"
                  show-password
                  placeholder="留空则不修改"
                />
                <span class="field-hint muted block">
                  {{ settings?.translate_deepl_api_key_set ? '已配置' : '未配置' }} · 免费 Key 以
                  <code>:fx</code> 结尾，自动走 api-free 端点
                </span>
              </el-form-item>
              <el-form-item label="DeepL API 地址">
                <el-input
                  v-model="form.translate_deepl_api_url"
                  placeholder="留空自动：api-free.deepl.com 或 api.deepl.com"
                />
                <span class="field-hint muted block">
                  可填完整地址或域名根路径（自动补 <code>/v2/translate</code>）； 已含
                  <code>/translate</code> 的 DeepLX 地址会原样使用
                </span>
              </el-form-item>
              <el-form-item label="DeepL 免费端点">
                <el-switch
                  v-model="form.translate_deepl_free"
                  :disabled="!!form.translate_deepl_api_url.trim()"
                />
                <span class="field-hint muted">Pro Key 请关闭；自定义地址时忽略</span>
              </el-form-item>
              <el-form-item label="DeepL 走代理">
                <el-switch v-model="form.translate_deepl_proxy" />
                <span class="field-hint muted">关闭则直连 DeepL API</span>
              </el-form-item>
              <el-form-item v-if="showDeepLProxyUrl" label="DeepL 代理地址">
                <el-input
                  v-model="form.translate_deepl_proxy_url"
                  placeholder="http://127.0.0.1:7890"
                />
                <span class="field-hint muted block">
                  支持 <code>http://</code> / <code>https://</code> / <code>socks5://</code> /
                  <code>socks5h://</code>
                </span>
              </el-form-item>
            </template>
            <template v-if="showAI">
              <el-form-item label="AI API 地址">
                <el-input
                  v-model="form.translate_ai_api_url"
                  placeholder="https://api.example.com/v1/chat/completions"
                />
                <span class="field-hint muted block">
                  支持域名根地址、<code>/v1</code> 或完整的 <code>/v1/chat/completions</code> 地址
                </span>
              </el-form-item>
              <el-form-item label="AI 模型名称">
                <el-input
                  v-model="form.translate_ai_model"
                  placeholder="填写接口服务支持的模型名称"
                />
              </el-form-item>
              <el-form-item label="AI API Key">
                <el-input
                  v-model="form.translate_ai_api_key"
                  type="password"
                  show-password
                  placeholder="留空则不修改"
                />
                <span class="field-hint muted block">
                  {{ settings?.translate_ai_api_key_set ? '已配置' : '未配置' }} ·
                  本地免鉴权服务可不填；翻译失败时回退必应，仍失败则保留原文
                </span>
              </el-form-item>
            </template>
          </el-form>
        </section>
        <section
          v-show="activeSection === 'images'"
          class="settings-panel"
          aria-labelledby="images-heading"
        >
          <header class="panel-heading">
            <div>
              <h2 id="images-heading">图片设置</h2>
              <p>管理图片加载方式、访问地址和永久备份。</p>
            </div>
            <el-button text :loading="imageBackupsLoading" @click="refreshImageBackups">刷新备份状态</el-button>
          </header>
          <el-form class="settings-form" label-position="top" @submit.prevent="save">
            <el-form-item class="span-full" label="本站图片访问地址" :error="imageSiteBaseError">
              <el-input
                v-model="form.image_site_base_url"
                placeholder="https://images.example.com"
                clearable
              />
              <span class="field-hint muted block">
                用于 Stash 内嵌图、本地图片兜底及本站代理；留空使用当前访问地址。
              </span>
              <span class="field-hint muted block">
                B 地址须反向代理到同一个 TV 服务；支持部署子路径，如 https://images.example.com/tv。HTTPS 页面请使用 HTTPS 地址，已有图片无需迁移或重刮。
              </span>
            </el-form-item>
            <el-form-item label="图片加载方式">
              <el-select v-model="form.image_proxy_mode" style="width: 100%">
                <el-option label="本站代理（/api/images/proxy）" value="site" />
                <el-option label="远程代理（统一模板）" value="external" />
              </el-select>
            </el-form-item>
            <el-form-item v-if="showExternalTpl" class="span-full" label="远程代理模板">
              <el-input
                v-model="form.image_external_proxy_url"
                placeholder="https://wsrv.nl/?url={url}"
              />
              <span class="field-hint muted block">
                须包含 <code>{url}</code>，替换为编码后的原始图片地址。可选 <code>{provider}</code>、<code>{id}</code> 和 <code>{quality}</code>，用于 MetaTube 等需要影片来源标识的接口。
              </span>
              <el-button text @click="useMetaTubeImageTemplate">填入 MetaTube 模板</el-button>
            </el-form-item>
            <p v-if="imageProxyError" class="section-note" role="alert">{{ imageProxyError }}；不会自动改用本站代理。</p>
          </el-form>
          <p class="section-note">
            本站代理优先复用永久备份，缺失时获取原图；远程代理按模板加载，失败后使用本地备份。来源仅提供内嵌图片时，直接使用本地图片。
          </p>
          <p class="section-note">封面和头像统一自动备份到 /data/scraped-images，无需额外开启缓存；保留 /data 挂载即可跨容器升级保留。已有永久备份继续可用。</p>
          <p v-if="imageBackups" class="section-note" role="status">
            远程图片备份：已完成 {{ imageBackups.saved || 0 }} · 下载中 {{ imageBackups.running || 0 }} · 待下载或重试 {{ imageBackups.pending || 0 }}
            <template v-if="imageBackups.orphan_files">
              · 未引用可清理 {{ imageBackups.orphan_files }} 张（{{ formatFileSize(imageBackups.orphan_bytes) || '0 B' }}）
            </template>
          </p>
          <div class="section-note">
            <el-button
              size="small"
              :loading="imageCleanupLoading"
              :disabled="Boolean(imageBackups?.running)"
              @click="runCleanupBackups"
            >
              <AppIcon name="trash" :size="14" />清理未引用图片备份
            </el-button>
          </div>
          <p v-if="showExternalTpl && needsMovieIdentity" class="section-note">此模板需要 MetaTube 影片来源标识；Stash 图片和无影片标识的头像将直连原图，失败后使用本地备份。只含 {url} 的模板可用于所有来源。</p>
        </section>
        <section
          v-show="activeSection === 'system'"
          class="settings-panel"
          aria-labelledby="system-heading"
        >
          <header class="panel-heading">
            <div>
              <h2 id="system-heading">系统状态</h2>
              <p>查看连接、目录监听与服务信息。</p>
            </div>
            <el-button :loading="healthChecking" @click="refreshHealth(true)"
              ><AppIcon name="refresh" :size="14" />刷新状态</el-button
            >
          </header>
          <dl class="system-facts">
            <div>
              <dt>元数据服务</dt>
              <dd>
                <span
                  class="status-text"
                  :class="{
                    ok: sourceHealth?.ok,
                    err: !healthChecking && health && !sourceHealth?.ok,
                  }"
                  >{{ connectedSource }} ·
                  {{ healthChecking ? '检查中' : sourceHealth?.ok ? '已连接' : '未连接' }}</span
                >
              </dd>
            </div>
            <div v-if="!healthChecking && !sourceHealth?.ok">
              <dt>连接信息</dt>
              <dd class="err">{{ shortError }}</dd>
            </div>
            <div>
              <dt>服务凭证</dt>
              <dd>
                {{ sourceCredentialSet ? '已配置' : '未配置' }}
              </dd>
            </div>
            <div>
              <dt>登录验证</dt>
              <dd>{{ settings.auth_enabled ? '已启用' : '未启用' }}</dd>
            </div>
            <div>
              <dt>目录监听</dt>
              <dd>
                {{ health?.watcher?.running ? '运行中' : healthChecking ? '检查中' : '未运行'
                }}<span v-if="health?.watcher?.watched_library_ids?.length">
                  · {{ health.watcher.watched_library_ids.length }} 个媒体库</span
                >
              </dd>
            </div>
            <div v-for="entry in watcherIssues" :key="`watcher-${entry.id}`">
              <dt>{{ entry.name || `媒体库 ${entry.id}` }} 监听</dt>
              <dd class="err">{{ entry.error }}</dd>
            </div>
            <div>
              <dt>媒体根目录</dt>
              <dd class="mono">{{ settings.media_root }}</dd>
            </div>
            <div>
              <dt>应用版本</dt>
              <dd class="mono">{{ appVersion }}</dd>
            </div>
          </dl>
          <details v-if="sourceHealth?.data" class="connection-details">
            <summary>查看连接详情<AppIcon name="down" :size="14" /></summary>
            <pre>{{ JSON.stringify(sourceHealth.data, null, 2) }}</pre>
          </details>
          <p class="section-note">
            登录密码通过服务端 <code>ADMIN_PASSWORD</code> 配置。调试日志使用
            <code>LOG_LEVEL</code> / <code>DEBUG</code> 环境变量。
          </p>
        </section>
        <footer v-if="activeSection !== 'appearance' || isDirty" class="save-bar">
          <span :class="{ dirty: isDirty }"
            ><i v-if="isDirty" />{{
              isDirty
                ? '有尚未保存的修改'
                : lastSavedAt
                  ? `上次保存 ${lastSavedAt}`
                  : '已配置的密钥留空会保留原值'
            }}</span
          ><el-button type="primary" :loading="saving" @click="save"
            ><AppIcon name="check" :size="15" />保存设置</el-button
          >
        </footer>
        </template>
      </div>
    </div>
    <el-dialog
      :model-value="leaveDialog"
      title="有尚未保存的修改"
      width="min(480px, 92vw)"
      :show-close="!saving"
      :close-on-press-escape="!saving"
      :close-on-click-modal="!saving"
      @update:model-value="finishLeave(false)"
    >
      <p class="leave-note">保存当前设置，或放弃本次修改后离开。</p>
      <template #footer>
        <div class="leave-actions">
          <el-button :disabled="saving" @click="finishLeave(false)">继续编辑</el-button>
          <el-button :disabled="saving" @click="finishLeave(true)">放弃修改</el-button>
          <el-button type="primary" :loading="saving" @click="saveAndLeave">保存并离开</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>
<style scoped>
.leave-note {
  margin: 0;
  color: var(--muted);
}
.leave-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
}
.leave-actions > .el-button {
  min-height: 44px;
}
.settings-page {
  max-width: 1180px;
}
.settings-layout {
  display: grid;
  grid-template-columns: 196px minmax(0, 1fr);
  gap: 28px;
  align-items: start;
}
.settings-navigation {
  display: grid;
  gap: 4px;
  position: sticky;
  top: 98px;
  padding: 8px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  background: var(--bg-elevated);
  box-shadow: var(--shadow-sm);
}
.settings-navigation button {
  position: relative;
  display: flex;
  align-items: center;
  gap: 11px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  min-height: 42px;
  padding: 0 13px;
  text-align: left;
  color: var(--muted);
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
  transition:
    background-color var(--dur-1) var(--ease-out),
    color var(--dur-1) var(--ease-out);
}
.settings-navigation button.active {
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}
.settings-navigation button.active::before {
  content: '';
  position: absolute;
  left: 0;
  top: 9px;
  bottom: 9px;
  width: 3px;
  border-radius: 0 3px 3px 0;
  background: var(--accent);
}
.settings-navigation button:hover:not(.active) {
  background: var(--panel-hover);
  color: var(--text);
}
.settings-content {
  min-width: 0;
}
.settings-panel {
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  padding: 28px;
  border-radius: 12px;
}
.panel-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 16px;
  padding-bottom: 25px;
  margin-bottom: 27px;
  border-bottom: 1px solid var(--border-subtle);
}
.panel-heading h2 {
  margin: 0;
  font-size: 17px;
  font-weight: 600;
  letter-spacing: -0.015em;
}
.panel-heading p {
  margin: 7px 0 0;
  color: var(--faint);
  font-size: 11px;
  line-height: 1.8;
}
.connection-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 9px;
  border: 1px solid var(--border);
  border-radius: 5px;
  color: var(--faint);
  font-size: 10px;
  white-space: nowrap;
}
.connection-badge i {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: currentColor;
}
.connection-badge.healthy {
  color: var(--ok);
  border-color: var(--accent-line);
  background: var(--accent-soft);
}
.connection-badge.failed {
  color: var(--danger);
}
.settings-form {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 260px), 1fr));
  gap: 24px;
  align-items: start;
}
.settings-form :deep(.el-form-item) {
  margin-bottom: 0;
  min-width: 0;
}
.settings-form > .span-full,
.settings-form :deep(.el-form-item.span-full) {
  grid-column: 1 / -1;
}
.settings-form :deep(.el-form-item__label) {
  margin-bottom: 9px;
  font-size: 12px !important;
  line-height: 1.5;
}
.settings-form :deep(.el-form-item__content) {
  min-width: 0;
  align-items: flex-start;
}
.settings-form :deep(.el-select),
.settings-form :deep(.el-input) {
  width: 100%;
}
.settings-form :deep(.el-input__wrapper),
.settings-form :deep(.el-select__wrapper) {
  background: var(--bg) !important;
}
.field-hint,
.settings-form :deep(.field-hint) {
  display: block;
  width: 100%;
  font-size: 11px;
  color: var(--faint);
  line-height: 1.8;
  margin: 7px 0 0;
}
.field-hint code {
  font-size: 10px;
}
.providers-meta {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 11px;
}
.providers-meta :deep(.el-button) {
  font-size: 11px;
}
.warn-line {
  margin: 9px 0 0;
  font-size: 10px;
  line-height: 1.8;
  color: var(--danger);
}
.priority-block {
  width: 100%;
}
.priority-list {
  list-style: none;
  margin: 13px 0 0;
  padding: 0;
  border: 1px solid var(--border-subtle);
  border-radius: 7px;
  overflow: hidden;
}
.priority-list li {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 11px;
  border-bottom: 1px solid var(--border-subtle);
  background: var(--bg);
}
.priority-list li:last-child {
  border-bottom: 0;
}
.priority-list li.is-dragging {
  background: var(--accent-soft);
  box-shadow: inset 3px 0 var(--accent);
}
.priority-drag-handle {
  display: grid;
  place-items: center;
  flex: 0 0 44px;
  width: 44px;
  height: 44px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--muted);
  font-size: 24px;
  cursor: grab;
  touch-action: none;
  user-select: none;
}
.priority-drag-handle:active {
  color: var(--accent);
  cursor: grabbing;
}
.priority-drag-handle:disabled {
  opacity: 0.4;
}
.pri-idx {
  width: 23px;
  height: 23px;
  display: grid;
  place-items: center;
  border: 1px solid var(--border);
  border-radius: 5px;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--faint);
  flex-shrink: 0;
}
.pri-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
  color: var(--text-soft);
}
.pri-actions {
  display: flex;
  gap: 2px;
}
.pri-actions :deep(.el-button.is-text) {
  padding: 3px 7px;
  min-width: 27px;
}
.pri-actions :deep(.el-button.is-disabled) {
  opacity: 0.35;
}
.scraper-test {
  padding-top: 24px;
  border-top: 1px solid var(--border-subtle);
}
.scraper-test-heading h3 {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
}
.scraper-test-heading p {
  margin: 6px 0 0;
  color: var(--faint);
  font-size: 11px;
  line-height: 1.8;
}
.scraper-test-fields {
  display: grid;
  grid-template-columns: minmax(190px, 0.8fr) minmax(240px, 1.4fr) auto;
  gap: 10px;
  margin-top: 15px;
}
.scraper-test-fields :deep(.el-select),
.scraper-test-fields :deep(.el-input) {
  width: 100%;
}
.scraper-test-result {
  margin-top: 14px;
  padding: 15px;
  border: 1px solid var(--border-subtle);
  border-radius: 8px;
  background: var(--bg);
}
.scraper-test-result.matched {
  border-color: var(--accent-line);
}
.scraper-test-result.missed {
  border-color: color-mix(in srgb, var(--danger) 35%, var(--border-subtle));
}
.scraper-test-status {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.scraper-test-status strong {
  color: var(--text-soft);
  font-size: 12px;
}
.scraper-test-result.matched .scraper-test-status strong {
  color: var(--ok);
}
.scraper-test-status span,
.scraper-test-result > p {
  color: var(--faint);
  font-size: 10px;
}
.scraper-test-result > p {
  margin: 11px 0 0;
  line-height: 1.8;
}
.scraper-test-facts {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px 18px;
  margin: 15px 0 0;
}
.scraper-test-facts > div {
  min-width: 0;
}
.scraper-test-facts .wide {
  grid-column: 1 / -1;
}
.scraper-test-facts dt {
  color: var(--faint);
  font-size: 10px;
}
.scraper-test-facts dd {
  margin: 3px 0 0;
  color: var(--text-soft);
  font-size: 11px;
  overflow-wrap: anywhere;
}
.scraper-test-json {
  margin-top: 13px;
  color: var(--muted);
  font-size: 10px;
}
.scraper-test-json summary {
  cursor: pointer;
}
.scraper-test-json pre {
  max-height: 320px;
  overflow: auto;
  margin: 10px 0 0;
  padding: 12px;
  border-radius: 6px;
  background: var(--bg-elevated);
  color: var(--faint);
  font-size: 10px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.directory-info {
  display: flex;
  gap: 12px;
  padding: 17px;
  border: 1px solid var(--border-subtle);
  border-radius: 8px;
  margin-top: 27px;
  color: var(--faint);
}
.directory-info span {
  display: block;
  font-size: 10px;
  margin-bottom: 4px;
}
.directory-info code {
  display: block;
  font-size: 11px;
  color: var(--text-soft);
  overflow-wrap: anywhere;
}
.maintenance-link {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding-top: 26px;
  margin-top: 26px;
  border-top: 1px solid var(--border-subtle);
}
.maintenance-link h3 {
  font-size: 13px;
  margin: 0 0 5px;
  font-weight: 500;
}
.maintenance-link p {
  font-size: 11px;
  color: var(--faint);
  margin: 0;
}
.maintenance-link :deep(.el-button) {
  flex-shrink: 0;
  font-size: 11px;
}
.system-facts {
  margin: 0;
}
.system-facts > div {
  display: grid;
  grid-template-columns: 120px minmax(0, 1fr);
  padding: 16px 0;
  border-bottom: 1px solid var(--border-subtle);
  font-size: 12px;
  gap: 16px;
}
.system-facts > div:first-child {
  padding-top: 0;
}
.system-facts > div:last-child {
  border-bottom: 0;
}
.system-facts dt {
  color: var(--faint);
}
.system-facts dd {
  margin: 0;
  color: var(--text-soft);
  overflow-wrap: anywhere;
}
.system-facts dd.ok,
.ok {
  color: var(--ok);
}
.system-facts dd.err,
.err {
  color: var(--danger);
}
.mono {
  font-family: var(--font-mono);
  font-size: 11px;
}
.connection-details {
  margin-top: 20px;
  font-size: 11px;
}
.connection-details summary {
  display: flex;
  align-items: center;
  gap: 7px;
  cursor: pointer;
  color: var(--muted);
}
.connection-details pre {
  overflow-x: auto;
  padding: 15px;
  background: var(--bg);
  border-radius: 7px;
  color: var(--faint);
  font-size: 10px;
}
.section-note {
  margin: 27px 0 0;
  padding-top: 21px;
  border-top: 1px solid var(--border-subtle);
  color: var(--faint);
  font-size: 11px;
  line-height: 1.9;
}
.save-bar {
  position: sticky;
  bottom: 18px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 18px;
  padding: 13px 18px;
  background: var(--bg-elevated);
  border: 1px solid var(--border);
  border-radius: 9px;
  box-shadow: var(--shadow-sm);
  z-index: 5;
}
.save-bar > span {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 11px;
  color: var(--faint);
}
.save-bar > span.dirty {
  color: var(--accent);
}
.save-bar i {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: currentColor;
}
.settings-loading {
  display: grid;
  gap: 17px;
  padding: 30px;
  border: 1px solid var(--border-subtle);
  border-radius: 12px;
}
.settings-loading > div {
  height: 38px;
  background: var(--skeleton);
  border-radius: 6px;
  width: 70%;
}
.settings-loading > div:nth-child(2) {
  width: 90%;
}
.settings-loading p {
  font-size: 12px;
  color: var(--faint);
}
.settings-error {
  text-align: center;
  color: var(--faint);
  padding: 60px 20px;
}
.settings-error p {
  margin-bottom: 25px;
  font-size: 13px;
}
@media (max-width: 1100px) {
  .settings-layout {
    grid-template-columns: 145px minmax(0, 1fr);
    gap: 20px;
  }
  .settings-panel {
    padding: 23px;
  }
  .settings-form {
    grid-template-columns: minmax(0, 1fr);
  }
  .scraper-test-fields {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 860px) {
  .save-bar {
    bottom: calc(84px + env(safe-area-inset-bottom));
  }
}
@media (max-width: 700px) {
  .priority-list li {
    display: grid;
    grid-template-columns: 44px 23px minmax(0, 1fr);
    gap: 6px 8px;
    padding: 8px;
  }
  .priority-drag-handle {
    grid-row: 1 / 3;
    height: 100%;
  }
  .pri-actions {
    grid-column: 2 / -1;
    justify-content: flex-end;
  }
  .pri-actions :deep(.el-button.is-text) {
    min-width: 44px;
    min-height: 44px;
    margin-left: 0;
  }
  .backend-priority-list li {
    grid-template-columns: 23px minmax(0, 1fr) auto;
  }
  .backend-priority-list .pri-actions {
    grid-column: auto;
  }
  .settings-layout {
    grid-template-columns: minmax(0, 1fr);
    gap: 19px;
  }
  .settings-navigation {
    display: flex;
    gap: 4px;
    overflow-x: auto;
    scrollbar-width: none;
    position: sticky;
    top: 68px;
    background: var(--bg);
    border: 0;
    border-bottom: 1px solid var(--border-subtle);
    border-radius: 0;
    box-shadow: none;
    padding: 8px 0;
    z-index: 8;
    margin: -4px 0 0;
  }
  .settings-navigation button.active::before {
    display: none;
  }
  .settings-navigation button {
    flex-shrink: 0;
    min-height: 40px;
    padding: 0 11px;
    gap: 7px;
    font-size: 11px;
  }
  .settings-navigation button :deep(svg) {
    width: 14px;
    height: 14px;
  }
  .settings-panel {
    padding: 20px 17px;
  }
  .panel-heading {
    margin-bottom: 24px;
    padding-bottom: 21px;
    gap: 13px;
  }
  .panel-heading h2 {
    font-size: 16px;
  }
  .panel-heading p {
    font-size: 11px;
  }
  .field-hint,
  .settings-form :deep(.field-hint) {
    font-size: 11px;
  }
  .save-bar {
    padding: 12px;
  }
  .save-bar > span {
    font-size: 10px;
  }
  .save-bar :deep(.el-button) {
    padding: 0 12px;
    height: 40px;
  }
  .maintenance-link {
    flex-wrap: wrap;
  }
  .system-facts > div {
    grid-template-columns: 80px minmax(0, 1fr);
    gap: 12px;
    font-size: 11px;
  }
}
</style>
