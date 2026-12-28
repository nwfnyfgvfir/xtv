import { readonly, shallowRef } from 'vue'
import client from './client'
import type {
  Actor,
  AuthStatus,
  BackgroundTask,
  BatchDeleteResult,
  BrowseDirsOut,
  ContinueWatchingItem,
  Health,
  ImageBackupCleanupResult,
  ImageBackupStatus,
  Library,
  LoginResult,
  MediaDetail,
  MediaFacets,
  MediaMetadataUpdate,
  PaginatedActors,
  PaginatedDuplicateGroups,
  PaginatedMedia,
  PlaybackSession,
  PlayInfo,
  Progress,
  ProgressReset,
  ProgressUpdate,
  ScanJob,
  ScrapeSource,
  ScraperTestResult,
  Settings,
} from './types'

export const getHealth = (refresh = false) =>
  client.get<Health>('/health', { params: refresh ? { refresh: true } : undefined }).then((r) => r.data)

export const getImageBackupStatus = () =>
  client.get<ImageBackupStatus>('/images/backups').then((r) => r.data)

export const cleanupImageBackups = () =>
  client.post<ImageBackupCleanupResult>('/images/backups/cleanup').then((r) => r.data)

export const getAuthStatus = () => client.get<AuthStatus>('/auth/status').then((r) => r.data)

export const login = (password: string) =>
  client.post<LoginResult>('/auth/login', { password }).then((r) => r.data)

let listRequestSeq = 0

function freshListPath(resource: string) {
  // Some proxies ignore query parameters when caching GET requests.
  return `${resource}/query/${Date.now()}-${listRequestSeq++}`
}

export const listLibraries = (signal?: AbortSignal) =>
  client.get<Library[]>(freshListPath('/libraries'), { signal }).then((r) => r.data)

export const reorderLibraries = (ids: number[]) =>
  client.put<Library[]>('/libraries/order', { ids }).then((r) => r.data)

/** List subdirectories under MEDIA_ROOT for the library path picker. */
export const browseLibraryDirs = (path = '') =>
  client.get<BrowseDirsOut>('/libraries/browse', { params: { path } }).then((r) => r.data)

export const createLibrary = (body: {
  name: string
  path: string
  type?: string
  enabled?: boolean
}) => client.post<Library>('/libraries', body).then((r) => r.data)

export const updateLibrary = (
  id: number,
  body: Partial<{
    name: string
    path: string
    type: string
    enabled: boolean
    auto_scan_enabled: boolean
  }>,
) => client.patch<Library>(`/libraries/${id}`, body).then((r) => r.data)

export const deleteLibrary = (id: number) => client.delete(`/libraries/${id}`)

export const scanLibrary = (id: number) =>
  client.post<BackgroundTask>(`/libraries/${id}/scan`).then((r) => r.data)

export const rescrapePendingLibrary = (id: number) =>
  client.post<BackgroundTask>(`/libraries/${id}/rescrape-pending`).then((r) => r.data)

export const getScanJob = (jobId: string) =>
  client.get<ScanJob>(`/scan/jobs/${jobId}`).then((r) => r.data)

export const listMedia = (
  params: {
    q?: string
    library_id?: number
    scraped?: boolean
    favorited?: boolean
    in_progress?: boolean
    tag?: string
    studio?: string
    subtitle_flag?: string
    sort?: string
    page?: number
    page_size?: number
  },
  signal?: AbortSignal,
) =>
  client
    .get<PaginatedMedia>(freshListPath('/media'), { params, signal })
    .then((r) => r.data)

export const listContinueWatching = (
  params?: { library_id?: number; limit?: number },
  signal?: AbortSignal,
) => client.get<ContinueWatchingItem[]>('/media/continue-watching', { params, signal }).then((r) => r.data)

export const getMediaFacets = (params?: { library_id?: number }, signal?: AbortSignal) =>
  client.get<MediaFacets>('/media/facets', { params, signal }).then((r) => r.data)

export const getMedia = (id: number) => client.get<MediaDetail>(`/media/${id}`).then((r) => r.data)

export const updateMediaMetadata = (id: number, body: MediaMetadataUpdate) =>
  client.patch<MediaDetail>(`/media/${id}`, body).then((r) => r.data)

export const uploadMediaCover = (id: number, file: File, metadata?: MediaMetadataUpdate, coverVersion?: string) => {
  const formData = new FormData()
  formData.append('file', file)
  if (metadata) formData.append('metadata', JSON.stringify(metadata))
  if (coverVersion) formData.append('expected_cover_version', coverVersion)
  return client
    .post<MediaDetail>(`/media/${id}/cover`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    .then((r) => r.data)
}

export const rescrapeMedia = (
  id: number,
  body?: {
    scrape_source?: ScrapeSource
    provider?: string
    url?: string
  },
) => client.post<BackgroundTask>(`/media/${id}/rescrape-task`, body || {}).then((r) => r.data)

export const translateMedia = (id: number) =>
  client.post<MediaDetail>(`/media/${id}/translate`).then((r) => r.data)

export const deleteMedia = (id: number) => client.delete(`/media/${id}`)

export const listDuplicates = (params?: { q?: string; page?: number; page_size?: number }) =>
  client.get<PaginatedDuplicateGroups>('/media/duplicates', { params }).then((r) => r.data)

export const batchDeleteMedia = (ids: number[]) =>
  client.post<BatchDeleteResult>('/media/batch-delete', { ids }).then((r) => r.data)

const latestFavoriteChange = shallowRef<{ kind: 'media' | 'actor'; id: number; favorited: boolean }>()
export const favoriteChange = readonly(latestFavoriteChange)

function recordFavoriteChange<T extends { id: number; favorited?: boolean }>(kind: 'media' | 'actor', item: T): T {
  latestFavoriteChange.value = { kind, id: item.id, favorited: Boolean(item.favorited) }
  return item
}

export const favoriteMedia = (id: number) =>
  client.post<MediaDetail>(`/media/${id}/favorite`).then((r) => recordFavoriteChange('media', r.data))

export const unfavoriteMedia = (id: number) =>
  client.delete<MediaDetail>(`/media/${id}/favorite`).then((r) => recordFavoriteChange('media', r.data))

export const listFavorites = (params?: { page?: number; page_size?: number; sort?: string }, signal?: AbortSignal) =>
  client.get<PaginatedMedia>('/favorites', { params, signal }).then((r) => r.data)

export const listFavoriteActors = (params?: { page?: number; page_size?: number }, signal?: AbortSignal) =>
  client.get<PaginatedActors>('/favorites/actors', { params, signal }).then((r) => r.data)

export const listActors = (
  params?: { q?: string; sort?: string; page?: number; page_size?: number },
  signal?: AbortSignal,
) => client.get<PaginatedActors>('/actors', { params, signal }).then((r) => r.data)

export const getActor = (id: number) => client.get<Actor>(`/actors/${id}`).then((r) => r.data)

export const favoriteActor = (id: number) =>
  client.post<Actor>(`/actors/${id}/favorite`).then((r) => recordFavoriteChange('actor', r.data))

export const unfavoriteActor = (id: number) =>
  client.delete<Actor>(`/actors/${id}/favorite`).then((r) => recordFavoriteChange('actor', r.data))

export const rescrapeActorImage = (id: number) =>
  client.post<Actor>(`/actors/${id}/rescrape-image`).then((r) => r.data)

export const listActorMedia = (
  id: number,
  params?: { page?: number; page_size?: number; sort?: string },
  signal?: AbortSignal,
) => client.get<PaginatedMedia>(`/actors/${id}/media`, { params, signal }).then((r) => r.data)

export const playMedia = (id: number, signal?: AbortSignal) =>
  client.get<PlayInfo>(`/media/${id}/play`, {
    signal, timeout: 12000, timeoutErrorMessage: '获取播放地址超时，请重试',
  }).then((r) => r.data)

export const startPlaybackSession = (id: number) =>
  client.post<PlaybackSession>(`/media/${id}/progress/session`, undefined, { timeout: 4000 }).then((r) => r.data)

export const putProgress = (id: number, body: ProgressUpdate) =>
  client.put<Progress>(`/media/${id}/progress`, body).then((r) => r.data)

export const setContinueWatchingHidden = (id: number, hidden: boolean) =>
  client.put(`/media/${id}/progress/visibility`, { hidden })

const latestProgressChange = shallowRef(0)
export const progressChange = readonly(latestProgressChange)

export const resetProgress = (id: number) =>
  client.post<ProgressReset>(`/media/${id}/progress/reset`).then((r) => {
    latestProgressChange.value++
    return r.data
  })

export const restoreProgress = (id: number, reset: ProgressReset) =>
  client.post<Progress>(`/media/${id}/progress/restore`, reset).then((r) => {
    latestProgressChange.value++
    return r.data
  })

export const getSettings = (includeProviders = true) =>
  client.get<Settings>('/settings', {
    params: includeProviders ? undefined : { include_providers: false },
  }).then((r) => r.data)

export const updateSettings = (body: Record<string, unknown>) =>
  client.put<Settings>('/settings', body, { params: { include_providers: false } }).then((r) => r.data)

export const getMovieProviders = (source?: ScrapeSource) =>
  client
    .get<{
      movie_providers?: string[]
      movie_provider_labels?: Record<string, string>
      count?: number
      data?: unknown
      from_cache?: boolean
      error?: string | null
    }>('/settings/providers', { params: { source } })
    .then((r) => r.data)

export const testScraper = (body: {
  source: ScrapeSource
  query: string
  provider?: string
}) => client.post<ScraperTestResult>('/settings/test-scraper', body).then((r) => r.data)

export const renameMedia = (id: number, body: { new_filename: string }) =>
  client.put<MediaDetail>(`/media/${id}/rename`, body).then((r) => r.data)
