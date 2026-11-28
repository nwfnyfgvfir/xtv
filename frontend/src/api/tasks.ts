import client from './client'
import type { BackgroundTask, TaskItem } from './types'

export interface TasksOverview {
  tasks: BackgroundTask[]
  library_revisions: Record<string, number>
}

export type TaskAction = 'cancel' | 'resume' | 'retry' | 'confirm-prune'

export const listTasks = (
  params?: { active_only?: boolean; limit?: number; offset?: number },
  signal?: AbortSignal,
) => client.get<BackgroundTask[]>('/tasks', { params, signal }).then((r) => r.data)

export const getTasksOverview = (signal?: AbortSignal) =>
  client.get<TasksOverview>('/tasks/overview', { signal }).then((r) => r.data)

export const taskAction = (id: string, action: TaskAction) =>
  client.post<BackgroundTask>(`/tasks/${id}/${action}`).then((r) => r.data)

export const deleteTaskRecord = (id: string) => client.delete(`/tasks/${id}`)
export const clearTaskHistory = () =>
  client.delete<{ deleted: number }>('/tasks/history').then((r) => r.data)

export const listFailedItems = (id: string, offset = 0) =>
  client
    .get<TaskItem[]>(`/tasks/${id}/items`, { params: { status: 'failed', limit: 50, offset } })
    .then((r) => r.data)

export const listSkippedItems = (id: string, offset = 0) =>
  client
    .get<TaskItem[]>(`/tasks/${id}/items`, { params: { status: 'skipped', limit: 50, offset } })
    .then((r) => r.data)
