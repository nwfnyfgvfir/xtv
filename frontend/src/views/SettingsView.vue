<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  cleanupImageBackups,
  getHealth,
  getImageBackupStatus,
  getSettings,
  testScraper,
  updateSettings,
} from '@/api/media'
import type { Health, ImageProxyMode, ScrapeSource, ScraperTestResult, Settings, TranslateProvider } from '@/api/types'
import { getErrorMessage } from '@/utils/errors'
import { formatFileSize } from '@/utils/format'
import { APP_VERSION } from '@/utils/version'
import AppIcon from '@/components/AppIcon.vue'
import MenuIcon from '@/components/MenuIcon.vue'
import LibraryOrderList from '@/components/LibraryOrderList.vue'
import ThemeGallery from '@/components/ThemeGallery.vue'
import { useTheme } from '@/composables/useTheme'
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
  scan_event_debounce_seconds: 15,
  jwt_expire_hours: 72,
  stream_sign_ttl_seconds: 86400,
  cors_origins: '',
  log_level: 'INFO',
  debug: false,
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
const { currentTheme } = useTheme()
const activeSection = ref('')
const displayedSection = computed(() => activeSection.value || 'appearance')
const settingsHeader = ref<HTMLElement>()
const saveBar = ref<HTMLElement>()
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
  { id: 'runtime', label: '运行设置', icon: 'settings' },
  { id: 'system', label: '系统状态', icon: 'shield' },
] as const
const groups = [
  { label: '偏好', items: sections.slice(0, 2) },
  { label: '影片与服务', items: sections.slice(2, 5) },
  { label: '系统', items: sections.slice(5) },
]
const summaries = computed(() => ({
  appearance: currentTheme.value.name,
  libraries: '扫描与排序',
  metadata: settings.value ? scrapeSources[form.value.scrape_source].label : '',
  translation: settings.value ? (form.value.auto_translate ? '已开启' : '已关闭') : '',
  images: settings.value ? (form.value.image_proxy_mode === 'site' ? '本站代理' : '远程模板') : '',
  runtime: settings.value ? (form.value.debug ? '调试模式' : '访问与日志') : '',
  system: appVersion,
}))

function selectSection(id: string) {
  if (!id && !route.query.section) {
    activeSection.value = ''
    return
  }
  if (!id && window.history.state?.back === route.path) {
    router.back()
    return
  }
  if (window.matchMedia('(max-width: 860px)').matches || route.query.section) {
    const target = { query: { ...route.query, section: id || undefined } }
    if (id && !route.query.section) void router.push(target)
    else void router.replace(target)
  } else {
    activeSection.value = id
  }
}
watch(() => route.query.section, (raw) => {
  activeSection.value = sections.find(item => item.id === raw)?.id ?? ''
}, { immediate: true })

watch(activeSection, () => {
  const header = settingsHeader.value
  if (header && window.scrollY) header.scrollIntoView({ block: 'start' })
}, { flush: 'post' })

// The sticky bar can appear over a field that already has focus.
watch(saveBar, (bar) => {
  const field = document.activeElement
  if (bar && field instanceof HTMLElement && bar.parentElement?.contains(field)) {
    field.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }
}, { flush: 'post' })

function credentialStatus(configured?: boolean) {
  return configured ? '已配置，留空保留原值' : '未配置'
}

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
  form.value.scan_event_debounce_seconds = s.scan_event_debounce_seconds
  form.value.jwt_expire_hours = s.jwt_expire_hours
  form.value.stream_sign_ttl_seconds = s.stream_sign_ttl_seconds
  form.value.cors_origins = s.cors_origins.split(',').join('\n')
  form.value.log_level = s.log_level
  form.value.debug = s.debug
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

let healthRequest = 0
async function refreshHealth(force = false) {
  const request = ++healthRequest
  healthChecking.value = true
  try {
    const result = await getHealth(force)
    if (request === healthRequest) health.value = result
  } catch {
    if (request === healthRequest) health.value = null
  } finally {
    if (request === healthRequest) healthChecking.value = false
  }
}

async function load() {
  pageLoading.value = true
  try {
    settings.value = await getSettings(false)
    applySettingsToForm(settings.value)
  } finally {
    pageLoading.value = false
  }
}

// The external catalog can be slow. Never block the other panels on it.
watch([activeSection, settings], ([section, current]) => {
  if (!current) return
  if (section === 'metadata' || section === 'system') void refreshHealth()
  if (section === 'metadata' && !current.movie_providers?.length && !current.movie_providers_error) {
    void refreshProviders(false)
  }
})

let catalogRequest = 0
async function refreshProviders(manual = true) {
  const current = settings.value
  if (!current) return
  if (form.value.scrape_source !== current.scrape_source) {
    if (manual) ElMessage.warning('切换刮削后端后，请先保存配置')
    return
  }
  const request = ++catalogRequest
  providersRefreshing.value = true
  try {
    const data = await getSettings()
    if (request !== catalogRequest || current !== settings.value || current.scrape_source !== data.scrape_source) return
    current.movie_providers = data.movie_providers
    current.movie_provider_labels = data.movie_provider_labels
    current.movie_providers_error = data.movie_providers_error
    current.movie_providers_from_cache = data.movie_providers_from_cache
    if (manual && !data.movie_providers_error) ElMessage.success(`已刷新：共 ${providerCount.value} 个源`)
  } catch (e: unknown) {
    if (request === catalogRequest && current === settings.value) {
      current.movie_providers_error = getErrorMessage(e, '刷新源列表失败')
    }
  } finally {
    if (request === catalogRequest) providersRefreshing.value = false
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

// Untouched fields continue to follow deployment defaults, even after other edits.
function changedSettings(): Record<string, unknown> {
  const original = JSON.parse(initialSnapshot.value) as Record<string, unknown>
  const body: Record<string, unknown> = {}
  for (const [key, value] of Object.entries(form.value)) {
    if (JSON.stringify(value) === JSON.stringify(original[key])) continue
    if (typeof value === 'string') {
      const credential = key.endsWith('_api_key') || key.endsWith('_token')
      if (credential && !value.trim()) continue
      body[key] = key === 'metatube_token' || key === 'translate_deepl_api_key' ? value : value.trim()
    } else {
      body[key] = value
    }
  }
  return body
}

async function save() {
  if (saving.value || !initialSnapshot.value) return false
  const body = changedSettings()
  const changed = Object.keys(body)
  if (changed.some(key => key.startsWith('image_')) && (imageProxyError.value || imageSiteBaseError.value)) {
    selectSection('images')
    ElMessage.warning(imageSiteBaseError.value || imageProxyError.value)
    return false
  }
  if (('scrape_source' in body || 'stash_base_url' in body) && isStash.value && !form.value.stash_base_url.trim()) {
    selectSection('metadata')
    ElMessage.warning('请填写 Stash 服务地址')
    return false
  }
  if (
    changed.some(key => key === 'auto_translate' || key.startsWith('translate_')) &&
    form.value.auto_translate && showAI.value &&
    (!form.value.translate_ai_api_url.trim() || !form.value.translate_ai_model.trim())
  ) {
    selectSection('translation')
    ElMessage.warning('请填写 AI API 地址和模型名称')
    return false
  }
  if ('cors_origins' in body && !body.cors_origins) {
    selectSection('runtime')
    ElMessage.warning('请填写允许访问的来源，或单独填写 *')
    return false
  }
  for (const key of ['task_concurrency', 'scan_event_debounce_seconds', 'jwt_expire_hours', 'stream_sign_ttl_seconds']) {
    if (key in body && !Number.isInteger(body[key])) {
      selectSection(key === 'task_concurrency' || key === 'scan_event_debounce_seconds' ? 'libraries' : 'runtime')
      ElMessage.warning('请填写完整的整数值')
      return false
    }
  }
  saving.value = true
  try {
    settings.value = await updateSettings(body)
    applySettingsToForm(settings.value)
    lastSavedAt.value = new Date().toLocaleTimeString('zh-CN', {
      hour: '2-digit',
      minute: '2-digit',
    })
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
  <div class="page settings-page" :class="{ 'in-section': activeSection }">
    <header ref="settingsHeader" class="settings-header">
      <button v-if="activeSection" type="button" class="settings-back" @click="selectSection('')">
        <AppIcon name="back" :size="20" />设置
      </button>
      <h1 class="page-title">设置</h1>
      <span v-if="lastSavedAt && !isDirty" class="saved-at" role="status">上次保存 {{ lastSavedAt }}</span>
    </header>
    <div class="settings-layout">
      <nav class="settings-navigation" aria-label="设置分类">
        <div v-for="group in groups" :key="group.label" class="section-group">
          <h2>{{ group.label }}</h2>
          <div class="category-list">
            <button
              v-for="section in group.items"
              :key="section.id"
              type="button"
              :aria-label="section.label"
              :aria-pressed="displayedSection === section.id"
              @click="selectSection(section.id)"
            >
              <MenuIcon class="category-icon" :name="section.icon" />
              <span class="category-label">{{ section.label }}</span>
              <span class="category-value">{{ summaries[section.id] }}</span>
              <AppIcon class="category-arrow" name="chevron" :size="15" />
            </button>
          </div>
        </div>
      </nav>
      <div class="settings-content" :inert="saving">
        <section
          v-show="displayedSection === 'appearance'"
          class="settings-panel"
          aria-labelledby="appearance-heading"
        >
          <header class="panel-heading">
            <div>
              <h2 id="appearance-heading"><MenuIcon name="palette" />外观主题</h2>
              <p>选择主题和封面大小，更改会立即生效。</p>
            </div>
          </header>
          <ThemeGallery />
        </section>
        <div v-if="displayedSection !== 'appearance' && pageLoading" class="settings-loading" role="status">
          <div />
          <div />
          <div />
          <p>正在读取配置…</p>
        </div>
        <div v-else-if="displayedSection !== 'appearance' && !settings" class="settings-error">
          <AppIcon name="server" :size="32" />
          <p>暂时无法读取设置</p>
          <el-button @click="load">重新加载</el-button>
        </div>
        <template v-if="settings">
        <section
          v-show="displayedSection === 'metadata'"
          class="settings-panel"
          aria-labelledby="metadata-heading"
        >
          <header class="panel-heading">
            <div>
              <h2 id="metadata-heading"><MenuIcon name="server" />刮削来源</h2>
              <p>连接服务后，自动获取封面和影片资料。</p>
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
          <el-form class="settings-form source-form" label-position="top" @submit.prevent="save">
            <div class="connection-fields span-full">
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
                    {{ credentialStatus(settings.stash_api_key_set) }} · 在 Stash「设置 → 安全 →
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
                  <el-input v-model="form.metatube_base_url" placeholder="输入服务地址" />
                </el-form-item>
                <el-form-item label="MetaTube Token">
                  <el-input
                    v-model="form.metatube_token"
                    type="password"
                    show-password
                    placeholder="留空则不修改"
                  />
                  <span class="field-hint muted block">{{ credentialStatus(settings.metatube_token_set) }}</span>
                </el-form-item>
              </template>

            </div>
            <details class="source-group span-full">
              <summary><MenuIcon name="sort" />后端优先级<AppIcon name="down" :size="16" /></summary>
              <div class="source-options">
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
                      按顺序查询，命中后停止。留空只使用默认后端，在影片详情中指定的来源优先。
                    </span>
                  </div>
                </el-form-item>

              </div>
            </details>
            <details class="source-group span-full">
              <summary>
                <MenuIcon name="server" />刮削器与排序
                <small>{{ providerCount }} 个</small><AppIcon name="down" :size="16" />
              </summary>
              <div class="source-options">
                <el-form-item label="刮削器列表">
                  <div class="providers-meta">
                    <span class="muted">共 {{ providerCount }} 个刮削器</span>
                    <el-button :loading="providersRefreshing" @click="refreshProviders()">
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

              </div>
            </details>
            <details class="source-group span-full">
              <summary><MenuIcon name="search" />测试刮削器<AppIcon name="down" :size="16" /></summary>
              <section class="scraper-test source-options" aria-label="测试刮削器">
                <header class="scraper-test-heading">
                  <div>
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
            </details>
          </el-form>
        </section>
        <section
          v-show="displayedSection === 'libraries'"
          class="settings-panel"
          aria-labelledby="libraries-heading"
        >
          <header class="panel-heading">
            <div>
              <h2 id="libraries-heading"><MenuIcon name="folder" />媒体库</h2>
              <p>调整扫描规则、目录顺序和重复影片。</p>
            </div>
          </header>
          <el-form class="settings-form grouped-form" label-position="top" @submit.prevent="save">
            <el-form-item label="自动刮削">
              <el-switch v-model="form.auto_scrape" />
            </el-form-item>
            <el-form-item label="并发刮削数量">
              <el-input-number v-model="form.task_concurrency" :min="1" :max="8" aria-label="并发刮削数量" />
              <span class="field-hint muted block">默认同时处理 3 部影片，每部影片按来源优先级依次查询。修改将在当前任务结束后生效。</span>
            </el-form-item>
            <el-form-item label="扫描等待（秒）">
              <el-input-number v-model="form.scan_event_debounce_seconds" :min="0" :max="60" :precision="0" aria-label="扫描等待秒数" />
              <span class="field-hint muted">目录发生变化后，等待这段时间再扫描，连续变化会合并。设为 0 则立即触发。</span>
            </el-form-item>
            <el-form-item label="扫描扩展名">
              <el-input v-model="form.scan_extensions" />
              <span class="field-hint muted block">逗号分隔；不扫描 .ts 文件。</span>
            </el-form-item>
          </el-form>
          <h3 class="group-label">媒体库顺序</h3>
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
          v-show="displayedSection === 'translation'"
          class="settings-panel"
          aria-labelledby="translation-heading"
        >
          <header class="panel-heading">
            <div>
              <h2 id="translation-heading"><MenuIcon name="translate" />自动翻译</h2>
              <p>将标题、简介和标签翻译为简体中文，演员姓名保持原样。</p>
            </div>
          </header>
          <el-form class="settings-form grouped-form" label-position="top" @submit.prevent="save">
            <el-form-item label="刮削后自动翻译">
              <el-switch v-model="form.auto_translate" />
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
              <span class="field-hint muted">关闭后将直接连接 Google 翻译。</span>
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
                  {{ credentialStatus(settings.translate_deepl_api_key_set) }} · 免费 Key 以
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
                  {{ credentialStatus(settings.translate_ai_api_key_set) }} ·
                  本地免鉴权服务可不填；翻译失败时回退必应，仍失败则保留原文
                </span>
              </el-form-item>
            </template>
          </el-form>
        </section>
        <section
          v-show="displayedSection === 'images'"
          class="settings-panel"
          aria-labelledby="images-heading"
        >
          <header class="panel-heading">
            <div>
              <h2 id="images-heading"><MenuIcon name="image" />图片设置</h2>
              <p>管理图片加载方式、访问地址和永久备份。</p>
            </div>
            <el-button :loading="imageBackupsLoading" @click="refreshImageBackups" aria-label="刷新备份状态">
              <AppIcon name="refresh" :size="16" />刷新
            </el-button>
          </header>
          <el-form class="settings-form grouped-form" label-position="top" @submit.prevent="save">
            <el-form-item class="span-full" label="本站图片访问地址" :error="imageSiteBaseError">
              <el-input
                v-model="form.image_site_base_url"
                placeholder="https://images.example.com"
                clearable
              />
              <span class="field-hint muted block">
                用于本站代理、Stash 内嵌图和本地备用图片。留空使用当前访问地址。
              </span>
              <span class="field-hint muted block">
                自定义地址须反向代理到同一服务，支持子路径。HTTPS 页面请使用 HTTPS 地址。已有图片无需迁移或重新刮削。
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
          <h3 class="group-label">远程图片备份</h3>
          <div class="backup-group">
            <dl v-if="imageBackups" class="backup-counts" role="status">
              <div><dt>已完成</dt><dd>{{ imageBackups.saved || 0 }}</dd></div>
              <div><dt>下载中</dt><dd>{{ imageBackups.running || 0 }}</dd></div>
              <div><dt>待下载或重试</dt><dd>{{ imageBackups.pending || 0 }}</dd></div>
            </dl>
            <el-button
              text
              :loading="imageCleanupLoading"
              :disabled="Boolean(imageBackups?.running)"
              @click="runCleanupBackups"
            >
              <AppIcon name="trash" :size="17" />清理未引用图片备份
              <small v-if="imageBackups?.orphan_files">
                {{ imageBackups.orphan_files }} 张 · {{ formatFileSize(imageBackups.orphan_bytes) || '0 B' }}
              </small>
            </el-button>
          </div>
          <p class="section-note">封面和头像会自动备份至 <code>/data/scraped-images</code>，无需单独开启缓存。升级容器时保留 <code>/data</code> 挂载即可沿用已有备份。</p>
          <p v-if="showExternalTpl && needsMovieIdentity" class="section-note">此模板需要 MetaTube 影片来源标识；Stash 图片和无影片标识的头像将直连原图，失败后使用本地备份。只含 {url} 的模板可用于所有来源。</p>
        </section>
        <section v-show="displayedSection === 'runtime'" class="settings-panel" aria-labelledby="runtime-heading">
          <header class="panel-heading">
            <div>
              <h2 id="runtime-heading"><MenuIcon name="settings" />运行设置</h2>
              <p>设置保存在数据库中。未修改的项目沿用环境变量或系统默认值。</p>
            </div>
          </header>
          <h3 class="group-label">访问有效期</h3>
          <el-form class="settings-form grouped-form" label-position="top" @submit.prevent="save">
            <el-form-item label="登录有效期（小时）">
              <el-input-number v-model="form.jwt_expire_hours" :min="1" :max="8760" :precision="0" aria-label="登录有效期小时数" />
              <span class="field-hint muted">下次登录时生效，已登录的设备保持原有期限。</span>
            </el-form-item>
            <el-form-item label="播放链接有效期（秒）">
              <el-input-number v-model="form.stream_sign_ttl_seconds" :min="60" :max="31536000" :precision="0" :controls="false" aria-label="播放链接有效期秒数" />
              <span class="field-hint muted">适用于新生成的本地视频和字幕签名链接。建议留足一部影片的播放时间。</span>
            </el-form-item>
          </el-form>
          <p v-if="!settings.auth_enabled" class="section-note">当前未开启登录验证。配置管理员密码后，以上有效期才会生效。</p>
          <h3 class="group-label">跨域访问</h3>
          <el-form class="settings-form grouped-form" label-position="top" @submit.prevent="save">
            <el-form-item label="允许访问的网页来源">
              <el-input v-model="form.cors_origins" type="textarea" :autosize="{ minRows: 2, maxRows: 6 }"
                placeholder="https://tv.example.com" :maxlength="4096" aria-label="允许访问的网页来源" />
              <span class="field-hint muted">每行一个来源，仅填写协议、域名和可选端口。单独填写 * 允许所有来源。保存后对新请求生效。</span>
            </el-form-item>
          </el-form>
          <h3 class="group-label">服务日志</h3>
          <el-form class="settings-form grouped-form" label-position="top" @submit.prevent="save">
            <el-form-item label="日志级别">
              <el-select v-model="form.log_level" :disabled="form.debug" aria-label="日志级别">
                <el-option label="调试 · DEBUG" value="DEBUG" />
                <el-option label="常规 · INFO" value="INFO" />
                <el-option label="警告 · WARNING" value="WARNING" />
                <el-option label="错误 · ERROR" value="ERROR" />
                <el-option label="严重错误 · CRITICAL" value="CRITICAL" />
              </el-select>
            </el-form-item>
            <el-form-item label="调试模式">
              <el-switch v-model="form.debug" aria-label="调试模式" />
              <span class="field-hint muted">开启后使用 DEBUG 级别并记录访问日志。日志可能包含请求地址，排障后请关闭。</span>
            </el-form-item>
          </el-form>
        </section>
        <section
          v-show="displayedSection === 'system'"
          class="settings-panel"
          aria-labelledby="system-heading"
        >
          <header class="panel-heading">
            <div>
              <h2 id="system-heading"><MenuIcon name="shield" />系统状态</h2>
              <p>查看连接、目录监听与服务信息。</p>
            </div>
            <el-button aria-label="刷新状态" :loading="healthChecking" @click="refreshHealth(true)"
              ><AppIcon name="refresh" :size="16" />刷新</el-button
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
            管理员密码和签名密钥由部署端管理。访问有效期、跨域来源和日志可在“运行设置”中修改。
          </p>
        </section>
        </template>
      </div>
    </div>
    <footer v-if="isDirty" ref="saveBar" class="save-bar">
      <span role="status"><i aria-hidden="true" />有尚未保存的修改</span>
      <el-button type="primary" :loading="saving" @click="save">
        <AppIcon name="check" :size="15" />保存设置
      </el-button>
    </footer>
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
  max-width: 1200px;
  --save-offset: 16px;
}
.settings-header {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 44px;
  margin-bottom: 24px;
  scroll-margin-top: calc(var(--topbar-height) + 12px);
}
.settings-back { display: none }
.saved-at { margin-left: auto; color: var(--muted); font-size: 12px }
.settings-layout {
  display: grid;
  grid-template-columns: clamp(224px, 23vw, 270px) minmax(0, 1fr);
  gap: clamp(30px, 5vw, 86px);
  align-items: start;
}
.settings-navigation {
  position: sticky;
  top: calc(var(--topbar-height) + 14px);
  display: grid;
  gap: 24px;
}
.section-group h2 {
  margin: 0 12px 8px;
  color: var(--muted);
  font-weight: 500;
  font-size: 13px;
}
.category-list { display: grid; gap: 3px }
.category-list button, .settings-back {
  align-items: center;
  text-align: left;
  color: var(--text);
  font-size: 15px;
  font-weight: 500;
  background: transparent;
  border: 0;
  min-height: 44px;
  cursor: pointer;
}
.category-list button {
  display: flex;
  gap: 12px;
  border-radius: 15px;
  padding: 11px 12px;
  transition: background-color .2s;
}
@media (min-width: 861px) {
  .category-list .category-icon { width: 32px; height: 32px; border-radius: 9px }
}
.category-value { display: none; color: var(--muted); font-size: 13px; font-weight: 400 }
.category-arrow { margin-left: auto; color: var(--faint) }
@media (min-width: 861px) {
  .category-list button:hover { background: var(--panel-hover) }
  .category-list button[aria-pressed=true] {
    background: color-mix(in srgb, var(--text) 10%, transparent);
    font-weight: 650;
  }
}
.settings-content {
  min-width: 0;
}
.settings-content :deep(:is(input, button, [role='combobox'])) {
  scroll-margin-top: calc(var(--topbar-height) + 28px);
  scroll-margin-bottom: calc(var(--save-offset) + 110px);
}
.settings-panel { min-width: 0 }
.group-label {
  margin: 26px 12px 8px;
  color: var(--muted);
  font-size: 14px;
  font-weight: 500;
}
.connection-fields, .grouped-form, .system-facts, .library-order, .backup-group,
.directory-info, .maintenance-link {
  background: var(--group-bg);
  border-radius: var(--group-radius);
  padding: 0 var(--group-inset);
}
.connection-fields, .source-options {
  display: grid;
  min-width: 0;
}
.connection-fields { margin-bottom: 20px }
.source-options { gap: 18px }
.source-group {
  min-width: 0;
  padding-inline: var(--group-inset);
  background: var(--group-bg);
}
.source-group:first-of-type { border-radius: var(--group-radius) var(--group-radius) 0 0 }
.source-group:last-of-type { border-radius: 0 0 var(--group-radius) var(--group-radius) }
.source-group + .source-group > summary::before {
  content: '';
  position: absolute;
  inset: 0 0 auto 48px;
  height: 1px;
  background: var(--border-subtle);
}
.source-group > summary {
  position: relative;
  min-height: 66px;
  display: flex;
  align-items: center;
  gap: 12px;
  cursor: pointer;
  list-style: none;
  font-size: 16px;
  font-weight: 500;
}
.source-group summary::-webkit-details-marker { display: none }
.source-group > summary small { margin-left: auto; color: var(--muted); font-weight: 400 }
.source-group > summary > svg:last-child { margin-left: auto; transform: rotate(-90deg); transition: transform .23s; color: var(--faint) }
.source-group > summary > small + svg:last-child { margin-left: 0 }
.source-group[open] > summary > svg:last-child { transform: none }
.source-group .source-options { padding: 2px 0 22px }
.panel-heading {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 10px;
  margin-bottom: 20px;
}
.panel-heading > div { display: contents }
.panel-heading h2 {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 0;
  font-size: 23px;
  font-weight: 600;
  letter-spacing: -0.015em;
}
.panel-heading p {
  grid-column: 1 / -1;
  grid-row: 2;
  margin: 0;
  color: var(--muted);
  font-size: 14px;
  line-height: 1.65;
}
.panel-heading .el-button {
  min-height: 38px;
  padding: 0 13px;
  border: none;
  border-radius: 999px;
  color: var(--text-soft);
  background: var(--group-bg);
}
.panel-heading .el-button:enabled:hover { color: var(--accent); background: var(--panel-hover) }
.connection-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 9px;
  background: var(--group-bg);
  border-radius: 999px;
  color: var(--muted);
  font-size: 11px;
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
  grid-template-columns: minmax(0, 1fr);
  align-items: start;
}
.grouped-form > .el-form-item,
.connection-fields > .el-form-item {
  padding-block: 16px;
}
.grouped-form > .el-form-item + .el-form-item,
.connection-fields > .el-form-item + .el-form-item {
  border-top: 1px solid var(--border-subtle);
}
.grouped-form > .el-form-item:has(.el-switch, .el-input-number) {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  padding-block: 12px;
  min-height: 64px;
  column-gap: 8px;
}
.grouped-form > .el-form-item:has(.el-switch, .el-input-number) :deep(.el-form-item__content) {
  display: contents;
}
.grouped-form > .el-form-item:has(.el-switch, .el-input-number) :deep(.el-form-item__label) { margin: 0 }
.grouped-form .field-hint { grid-column: 1 / -1 }
.grouped-form :deep(.el-input-number) { width: 138px; height: 44px }
.grouped-form :deep(.el-switch__core) {
  min-width: 46px;
  height: 26px;
  border-radius: 20px;
}
.grouped-form :deep(.el-switch__action) {
  width: 20px;
  height: 20px;
  left: 2px;
  background: white;
  box-shadow: 0 1px 3px #0002;
}
.grouped-form :deep(.el-switch.is-checked .el-switch__core) {
  background: var(--accent) !important;
  border-color: var(--accent) !important;
}
.grouped-form :deep(.el-switch.is-checked .el-switch__action) { left: calc(100% - 22px) }
.settings-form :deep(.el-form-item) {
  margin-bottom: 0;
  min-width: 0;
}
.settings-form > .span-full,
.settings-form .connection-fields .span-full,
.settings-form :deep(.el-form-item.span-full) {
  grid-column: 1 / -1;
}
.settings-form :deep(.el-form-item__label) {
  margin-bottom: 9px;
  font-size: 15px !important;
  color: var(--text);
  font-weight: 500;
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
.settings-form :deep(.el-select__wrapper),
.settings-form :deep(.el-textarea__inner) {
  background: var(--bg) !important;
  min-height: 44px;
  border-radius: 12px;
  box-shadow: none;
}
.settings-form :deep(.el-textarea__inner) { padding: 12px; font: 14px/1.65 var(--font-mono) }
.settings-form :deep(:is(.el-input__wrapper, .el-select__wrapper, .el-textarea__inner):is(.is-focus, .is-focused, :focus)) {
  box-shadow: inset 0 0 0 2px var(--accent);
}
.settings-form :deep(.el-form-item__error) {
  position: static;
  width: 100%;
  line-height: 1.5;
}
.field-hint,
.settings-form :deep(.field-hint) {
  display: block;
  width: 100%;
  font-size: 12px;
  color: var(--muted);
  line-height: 1.65;
  margin: 5px 0 0;
  overflow-wrap: anywhere;
}
.field-hint code {
  font-size: 11px;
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
  font-size: 12px;
  line-height: 1.8;
  color: var(--danger);
  overflow-wrap: anywhere;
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
.library-order { padding-block: 16px 8px }
.library-order :deep(.order-status:empty) { display: none }
.library-order :deep(.order-list li:last-child) { border-bottom: none }
.library-order :deep(.order-name strong) { font-size: 15px }
.library-order :deep(.order-list li) { padding-inline: 0 }
.library-order :deep(.order-help) { margin-bottom: 4px }
.directory-info {
  display: flex;
  gap: 12px;
  padding-block: 16px;
  margin-top: 18px;
  color: var(--muted);
}
.directory-info > div { min-width: 0 }
.directory-info span {
  display: block;
  font-size: 14px;
  margin-bottom: 4px;
}
.directory-info code {
  display: block;
  font-size: 12px;
  color: var(--text-soft);
  overflow-wrap: anywhere;
}
.maintenance-link {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding-block: 16px;
  margin-top: 18px;
}
.maintenance-link h3 {
  font-size: 15px;
  margin: 0 0 5px;
  font-weight: 500;
}
.maintenance-link p {
  font-size: 13px;
  color: var(--muted);
  margin: 0;
}
.maintenance-link :deep(.el-button) {
  flex-shrink: 0;
  font-size: 13px;
  border-radius: 999px;
}
.system-facts {
  margin: 0;
}
.system-facts > div {
  display: grid;
  grid-template-columns: 120px minmax(0, 1fr);
  align-items: center;
  min-height: 58px;
  padding: 14px 0;
  border-bottom: 1px solid var(--border-subtle);
  font-size: 14px;
  gap: 16px;
}
.system-facts > div:last-child {
  border-bottom: 0;
}
.system-facts dt {
  color: var(--text);
  font-weight: 500;
}
.system-facts dd {
  margin: 0;
  color: var(--muted);
  text-align: right;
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
  font-size: 12px;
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
.backup-counts {
  display: grid;
  grid-template-columns: 1fr 1fr 1.2fr;
  margin: 0;
  padding: 16px 0;
  border-bottom: 1px solid var(--border-subtle);
}
.backup-counts > div { display: grid; justify-items: center; gap: 4px }
.backup-counts > div + div { border-left: 1px solid var(--border-subtle) }
.backup-counts dt { color: var(--muted); font-size: 12px; text-align: center }
.backup-counts dd { grid-row: 1; margin: 0; font-weight: 600; font-size: 20px; font-variant-numeric: tabular-nums }
.backup-group .el-button { width: 100%; padding: 0; min-height: 54px; height: auto; color: var(--text-soft) }
.backup-group .el-button :deep(> span) { width: 100%; flex-wrap: wrap; gap: 8px; white-space: normal }
.backup-group small { margin-left: auto; color: var(--muted); font-size: 12px }
.section-note {
  margin: 16px 4px 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}
.section-note + .section-note {
  margin-top: 10px;
  padding-top: 0;
  border-top: 0;
}
.save-bar {
  position: sticky;
  bottom: var(--save-offset);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  max-width: 680px;
  margin: 18px auto 0;
  padding: 10px 14px;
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
  font-size: 12px;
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
  .scraper-test-fields {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 860px) {
  .settings-page {
    --save-offset: calc(86px + env(safe-area-inset-bottom));
    padding-top: 12px;
  }
  .settings-header { margin-bottom: 18px }
  .settings-layout { display: block }
  .settings-navigation { position: static; gap: 26px }
  .in-section .settings-navigation,
  .in-section .page-title,
  .settings-page:not(.in-section) .settings-content { display: none }
  .settings-back {
    display: inline-flex;
    gap: 8px;
    padding: 0;
    color: var(--text-soft);
  }
  .in-section .settings-header { margin-bottom: 10px }
  .category-list {
    border-radius: var(--group-radius);
    gap: 0;
    background: var(--group-bg);
  }
  .category-list button {
    position: relative;
    padding: 15px var(--group-inset);
    font-size: 16px;
  }
  .category-list button:active { background: var(--panel-hover) }
  .category-list button + button::before {
    content: '';
    position: absolute;
    top: 0;
    left: calc(var(--group-inset) + 48px);
    right: var(--group-inset);
    height: 1px;
    background: var(--border-subtle);
  }
  .category-value { display: block; margin-left: auto }
  .category-arrow { margin-left: 0 }
  .panel-heading h2 { font-size: 25px }
  .panel-heading { margin-bottom: 18px }
  .settings-content { animation: reveal-section .28s var(--ease-out) }
}
@keyframes reveal-section {
  from { opacity: 0; transform: translateY(6px) }
  to { opacity: 1; transform: translateY(0) }
}
@media (max-width: 700px), (any-pointer: coarse) {
  .settings-header .el-button,
  .settings-panel :deep(.el-button),
  .settings-form :deep(.el-select__wrapper),
  .settings-form :deep(.el-input__wrapper),
  .save-bar .el-button {
    min-height: 44px;
  }
  .settings-form :deep(.el-input__inner) {
    font-size: 16px;
  }
  .settings-form :deep(.el-input__inner::placeholder) {
    font-size: 13px;
  }
}
@media (max-width: 700px), (max-height: 480px) {
  .settings-page {
    padding-top: 12px;
  }
  .settings-header {
    margin-bottom: 12px;
    gap: 8px;
  }
  .settings-header .el-button,
  .save-bar .el-button {
    padding-inline: 12px;
  }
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
  .panel-heading h2 { font-size: clamp(20px, 6vw, 25px); gap: 10px }
  .save-bar {
    padding: 8px 10px;
  }
  .maintenance-link {
    flex-wrap: wrap;
  }
  .system-facts > div {
    grid-template-columns: 80px minmax(0, 1fr);
    gap: 10px;
  }
}
@media (max-height: 480px) and (orientation: landscape) {
  .settings-page {
    padding-top: 6px;
  }
  .settings-header {
    margin-bottom: 6px;
  }
  .settings-layout {
    gap: 8px;
  }
  .settings-panel {
    padding-block: 10px;
  }
  .settings-content :deep(:is(input, button, [role='combobox'])) {
    scroll-margin-bottom: calc(var(--save-offset) + 84px);
  }
  .panel-heading {
    padding-bottom: 8px;
    margin-bottom: 12px;
  }
}
@media (max-width: 365px) {
  .grouped-form > .el-form-item:has(.el-input-number) {
    grid-template-columns: minmax(0, 1fr);
    row-gap: 6px;
  }
  .grouped-form :deep(.el-input-number) { width: 100% }
}
@media (max-width: 860px) and (max-height: 480px) and (orientation: landscape) {
  .settings-page {
    --save-offset: calc(69px + env(safe-area-inset-bottom));
  }
}
</style>
