import { computed, readonly, ref } from 'vue'
import {
  clearTaskHistory,
  deleteTaskRecord,
  getTasksOverview,
  taskAction,
  type TaskAction,
  type TasksOverview,
} from '@/api/tasks'
import type { BackgroundTask } from '@/api/types'
import { useAuth } from '@/composables/useAuth'
import { getErrorMessage } from '@/utils/errors'

const tasks = ref<BackgroundTask[]>([])
const libraryRevisions = ref<Record<string, number>>({})
const panelOpen = ref(false)
const connectionError = ref('')
const busy = ref('')
const taskStreamConnected = ref(false)

let timer: number | undefined
let streamTimer: number | undefined
let enabled = false
let generation = 0
let flight: Promise<void> | null = null
let pollController: AbortController | null = null
let streamController: AbortController | null = null

export function isActiveTask(task: BackgroundTask) {
  return ['pending', 'running', 'cancelling'].includes(task.status)
}

export function taskStatus(task: BackgroundTask): string {
  if (task.status === 'done' && task.failed) return '部分失败'
  return (
    (
      {
        pending: '排队中',
        running: '执行中',
        cancelling: '正在取消',
        done: '已完成',
        error: '执行失败',
        cancelled: '已取消',
        interrupted: '已中断',
      } as Record<string, string>
    )[task.status] || task.status
  )
}

export function taskTitle(task: BackgroundTask): string {
  return { scan: '扫描媒体库', rescrape_pending: '批量补刮', rescrape: '单片重刮' }[task.kind]
}

function applyOverview(payload: TasksOverview, knownAtStart?: Set<string>) {
  const merged = new Map<string, BackgroundTask>()
  for (const task of payload.tasks || []) {
    const previous = merged.get(task.job_id)
    if (!previous || task.updated_at > previous.updated_at) merged.set(task.job_id, task)
  }
  if (knownAtStart) {
    for (const task of tasks.value) {
      const previous = merged.get(task.job_id)
      if (previous ? task.updated_at > previous.updated_at : !knownAtStart.has(task.job_id)) {
        merged.set(task.job_id, task)
      }
    }
  }
  tasks.value = [...merged.values()].sort(
    (a, b) =>
      Number(isActiveTask(b)) - Number(isActiveTask(a)) ||
      b.created_at.localeCompare(a.created_at),
  )
  if (payload.library_revisions) {
    libraryRevisions.value = payload.library_revisions
  }
  connectionError.value = ''
}

function scheduleFallbackPoll(delay = 3000) {
  window.clearTimeout(timer)
  if (enabled && !taskStreamConnected.value) {
    timer = window.setTimeout(() => void refreshTasks(), delay)
  }
}

export function refreshTasks(): Promise<void> {
  if (flight) return flight
  const version = generation
  const knownAtStart = new Set(tasks.value.map((task) => task.job_id))
  const requestController = new AbortController()
  pollController = requestController
  flight = (async () => {
    try {
      const overview = await getTasksOverview(requestController.signal)
      if (version !== generation) return
      applyOverview(overview, knownAtStart)
    } catch (error) {
      requestController.abort()
      if (version === generation) {
        connectionError.value = getErrorMessage(error, '暂时无法获取进度，连接恢复后会自动重试')
      }
    } finally {
      if (version === generation) {
        flight = null
        if (!taskStreamConnected.value) {
          scheduleFallbackPoll(
            tasks.value.some(isActiveTask) || connectionError.value ? 2000 : 12000,
          )
        }
      }
    }
  })()
  return flight
}

async function connectTaskStream() {
  if (!enabled || typeof fetch === 'undefined') {
    scheduleFallbackPoll(1000)
    return
  }
  streamController?.abort()
  const controller = new AbortController()
  streamController = controller
  const version = generation
  const { authHeader } = useAuth()

  try {
    const response = await fetch('/api/tasks/stream', {
      method: 'GET',
      headers: {
        Accept: 'text/event-stream',
        ...authHeader(),
      },
      cache: 'no-store',
      signal: controller.signal,
    })
    if (!response.ok || !response.body) {
      throw new Error(`SSE HTTP ${response.status}`)
    }
    if (version !== generation || streamController !== controller) return
    taskStreamConnected.value = true
    window.clearTimeout(timer)
    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''

    while (enabled && version === generation) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let boundary = buffer.indexOf('\n\n')
      while (boundary >= 0) {
        const block = buffer.slice(0, boundary)
        buffer = buffer.slice(boundary + 2)
        for (const line of block.split('\n')) {
          if (line.startsWith('data:')) {
            const raw = line.slice(5).trim()
            if (raw) {
              try {
                const parsed = JSON.parse(raw) as TasksOverview
                if (version === generation) applyOverview(parsed)
              } catch {
                /* ignore malformed frame */
              }
            }
          }
        }
        boundary = buffer.indexOf('\n\n')
      }
    }
  } catch {
    /* fall back to overview polling while reconnecting SSE */
  } finally {
    if (streamController === controller) {
      taskStreamConnected.value = false
    }
    if (enabled && version === generation) {
      scheduleFallbackPoll(2000)
      window.clearTimeout(streamTimer)
      streamTimer = window.setTimeout(() => void connectTaskStream(), 5000)
    }
  }
}

export function startTaskPolling() {
  if (enabled) return
  enabled = true
  void connectTaskStream()
}

export function stopTaskPolling() {
  enabled = false
  taskStreamConnected.value = false
  generation++
  pollController?.abort()
  streamController?.abort()
  flight = null
  window.clearTimeout(timer)
  window.clearTimeout(streamTimer)
  tasks.value = []
  panelOpen.value = false
}

export function acceptTask(task: BackgroundTask) {
  tasks.value = [task, ...tasks.value.filter((row) => row.job_id !== task.job_id)]
  if (!taskStreamConnected.value) scheduleFallbackPoll(400)
}

export function useTasks() {
  async function removeRecord(task?: BackgroundTask) {
    if (busy.value) throw new Error('上一项操作尚未完成，请稍后重试')
    busy.value = task?.job_id || '__history__'
    const version = generation
    try {
      if (task) await deleteTaskRecord(task.job_id)
      else await clearTaskHistory()
      if (version !== generation) return
      pollController?.abort()
      flight = null
      tasks.value = task
        ? tasks.value.filter((row) => row.job_id !== task.job_id)
        : tasks.value.filter(isActiveTask)
      if (!taskStreamConnected.value) await refreshTasks()
    } finally {
      busy.value = ''
    }
  }
  async function control(task: BackgroundTask, action: TaskAction) {
    if (busy.value) throw new Error('上一项操作尚未完成，请稍后重试')
    busy.value = task.job_id
    try {
      acceptTask(await taskAction(task.job_id, action))
      if (!taskStreamConnected.value) await refreshTasks()
    } finally {
      busy.value = ''
    }
  }
  return {
    tasks,
    libraryRevisions,
    taskStreamConnected: readonly(taskStreamConnected),
    activeTasks: computed(() => tasks.value.filter(isActiveTask)),
    panelOpen,
    connectionError,
    busy,
    control,
    removeRecord,
    refreshTasks,
    acceptTask,
  }
}
