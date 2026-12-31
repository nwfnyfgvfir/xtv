import { ref } from 'vue'
import type { BackgroundTask, PlayInfo } from './types'
import client from './client'

export const fileCatalogRevision = ref(0)

export interface FileEntry {
  name: string
  kind: 'folder' | 'video' | 'strm' | 'subtitle' | 'image' | 'text' | 'file'
  version: string
  size: number | null
  modified: number
  protected: boolean
  media_id: number | null
  scannable: boolean
}

export interface Directory {
  path: string
  entries: FileEntry[]
  libraries: { id: number; name: string; path: string }[]
  skipped: number
}

export type PreviewContent =
  | { kind: 'video'; play: PlayInfo }
  | { kind: 'image'; url: string }
  | { kind: 'text'; text: string; encoding: string; truncated: boolean }

export function previewKind(entry: FileEntry) {
  if (entry.kind === 'strm') return 'video'
  if (entry.kind === 'subtitle') return 'text'
  if (entry.kind === 'folder' || entry.kind === 'file') return null
  return entry.kind
}

export const getFilePreview = (path: string, entry: FileEntry, signal: AbortSignal) =>
  client.get<PreviewContent>('/files/preview-info', {
    params: { path: childPath(path, entry.name), version: entry.version },
    signal, timeout: 12000, timeoutErrorMessage: '获取预览超时，请重试',
  }).then(r => r.data)

export interface FileChange {
  action: 'move' | 'rename' | 'delete'
  items: { path: string; version: string }[]
  name?: string
  destination?: string
}

export interface FilePreview {
  files: number
  folders: number
  size: number
  extras: string[]
  indexed: number
  removed: number
  confirmation: string
}

export function childPath(parent: string, name: string) {
  return parent ? parent + '/' + name : name
}

export function parentPath(path: string) {
  return path.split('/').slice(0, -1).join('/')
}

export const browseFiles = (path: string, signal?: AbortSignal, foldersOnly = false) =>
  client.get<Directory>('/files', { params: { path, folders_only: foldersOnly }, signal }).then(r => r.data)

export const createFolder = (path: string, name: string) =>
  client.post('/files/folders', { path, name })

export const indexFiles = (libraryId: number, paths: string[]) =>
  client.post<BackgroundTask>(`/libraries/${libraryId}/download-complete`, { paths }).then(r => r.data)

export const previewChanges = (change: FileChange, signal?: AbortSignal) =>
  client.post<FilePreview>('/files/preview', change, { signal }).then(r => r.data)

export const applyChanges = (change: FileChange, confirmation: string) =>
  client.post<FilePreview & { warnings: string[] }>('/files/apply', { ...change, confirmation }).then(r => {
    if (r.data.indexed) fileCatalogRevision.value++
    return r.data
  })

export const uploadFile = (path: string, file: File, signal: AbortSignal, progress: (percent: number) => void) =>
  client.put('/files/upload', file, {
    params: { path, name: file.name, size: file.size },
    headers: { 'Content-Type': 'application/octet-stream' },
    timeout: 0,
    signal,
    onUploadProgress: event => progress(Math.min(99, Math.floor(100 * event.loaded / Math.max(file.size, 1)))),
  })

export async function downloadFile(path: string, entry: FileEntry) {
  const { data } = await client.get<{ url: string }>('/files/download-link', {
    params: { path: childPath(path, entry.name), version: entry.version },
  })
  const link = document.createElement('a')
  link.href = data.url
  link.download = entry.name
  link.click()
}
