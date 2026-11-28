<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import AppIcon from './AppIcon.vue'
import type { BackgroundTask, TaskItem } from '@/api/types'
import { listFailedItems, listSkippedItems, type TaskAction } from '@/api/tasks'
import { isActiveTask, taskStatus, taskTitle, useTasks } from '@/composables/useTasks'
import { getErrorMessage } from '@/utils/errors'

const props = defineProps<{ task: BackgroundTask; history?: boolean }>()
const { tasks, busy, control, panelOpen, removeRecord } = useTasks()
const failures = ref<TaskItem[]>([])
const expanded = ref(false)
const loadingFailures = ref(false)
const skippedItems = ref<TaskItem[]>([])
const showSkipped = ref(false)
const loadingSkipped = ref(false)
const showDetails = ref(false)
const compact = computed(() => Boolean(props.history && !isActiveTask(props.task)))
const canConfirmPrune = computed(() => {
  const task = props.task
  return task.library_id != null && !isActiveTask(task) && Boolean(task.prune_confirmation_count) &&
    tasks.value.find((row) => row.kind === 'scan' && row.library_id === task.library_id)?.job_id === task.job_id
})
const percentage = computed(() =>
  props.task.total ? Math.min(100, Math.round((props.task.processed / props.task.total) * 100)) : 0,
)
const phase = computed(
  () =>
    (
      ({
        queued: '等待执行',
        discovering: '建立清单',
        index: '扫描文件',
        scrape: '刮削元数据',
        prune: '核对文件',
      }) as Record<string, string>
    )[props.task.phase] || '',
)

async function act(action: TaskAction) {
  try {
    await control(props.task, action)
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  }
}
async function confirmPrune() {
  if (!canConfirmPrune.value) return
  try {
    await ElMessageBox.confirm(
      `请先确认媒体库目录和挂载状态。清理将移除 ${props.task.prune_confirmation_count} 条索引及关联的收藏和续看记录。`,
      '确认清理索引',
      { type: 'warning', confirmButtonText: '确认清理', cancelButtonText: '保留索引', confirmButtonClass: 'el-button--danger' },
    )
    if (canConfirmPrune.value) await act('confirm-prune')
  } catch {
    // Dismissing the dialog keeps the index.
  }
}
async function remove() {
  try {
    await removeRecord(props.task)
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  }
}
async function loadFailures() {
  loadingFailures.value = true
  try {
    const jobId = props.task.job_id
    const rows = await listFailedItems(jobId, failures.value.length)
    if (jobId === props.task.job_id) {
      failures.value.push(...rows)
      expanded.value = true
    }
  } catch (error) {
    ElMessage.error(getErrorMessage(error, '获取失败条目失败'))
  } finally {
    loadingFailures.value = false
  }
}
async function loadSkipped() {
  loadingSkipped.value = true
  try {
    const jobId = props.task.job_id
    const rows = await listSkippedItems(jobId, skippedItems.value.length)
    if (jobId === props.task.job_id) {
      skippedItems.value.push(...rows)
      showSkipped.value = true
    }
  } catch (error) {
    ElMessage.error(getErrorMessage(error, '获取跳过原因失败'))
  } finally {
    loadingSkipped.value = false
  }
}
watch(
  () => props.task.job_id,
  () => {
    failures.value = []
    expanded.value = false
    skippedItems.value = []
    showSkipped.value = false
  },
)
</script>

<template>
  <article
    class="task-card"
    :class="{ compact, cancelled: task.status === 'cancelled' }"
    :data-task-id="task.job_id"
    :aria-label="taskTitle(task)"
  >
    <div class="task-heading">
      <span class="task-kind"><AppIcon name="clock" :size="16" />{{ taskTitle(task) }}</span>
      <span
        class="task-status"
        :class="{ warning: task.failed || task.status === 'interrupted' }"
        >{{ taskStatus(task) }}</span
      >
    </div>
    <p class="task-library">
      {{ task.library_name }}<span v-if="task.parent_id"> · 失败重试</span>
    </p>
    <router-link
      v-if="task.media_id && task.media_label"
      class="task-target"
      :to="'/media/' + task.media_id"
      @click="panelOpen = false"
      >{{ task.media_label }}</router-link
    >
    <div v-if="!compact || showDetails" class="task-counts" aria-live="polite">
      <strong v-if="task.total"
        >{{ task.processed
        }}<span> / {{ task.total }} {{ task.kind === 'scan' ? '步' : '部' }}</span></strong
      >
      <strong v-else>{{ isActiveTask(task) ? phase : '未处理任何文件' }}</strong>
      <span v-if="task.total"
        >成功 {{ task.succeeded }} · 失败 {{ task.failed }} · 跳过 {{ task.skipped }}</span
      >
    </div>
    <div
      v-if="task.total && (!compact || showDetails)"
      class="task-track"
      role="progressbar"
      aria-label="任务进度"
      :aria-valuenow="percentage"
      aria-valuemin="0"
      aria-valuemax="100"
    >
      <i :style="{ width: percentage + '%' }" />
    </div>
    <p v-if="isActiveTask(task) && task.current" class="task-current">
      {{ (task.running_items || 0) > 1 ? `同时处理 ${task.running_items} 项` : phase }} · {{ task.current }}
    </p>
    <p v-if="!compact || showDetails" class="task-message">{{ task.message || phase }}</p>
    <p v-if="compact && !showDetails" class="task-history-summary">
      {{ task.processed ? `已处理 ${task.processed} 项 · 失败 ${task.failed}` : '未处理任何文件' }}
    </p>
    <p v-if="task.kind === 'scan' && (!compact || showDetails)" class="task-message">
      已扫描 {{ task.scanned }} · 新增 {{ task.created }} · 移除 {{ task.removed }} · 已刮削
      {{ task.scraped }}
    </p>
    <p v-if="task.prune_confirmation_count" class="task-prune-warning" role="status">
      扫描已保留 {{ task.prune_confirmation_count }} 条待清理索引，请检查媒体库挂载。
    </p>
    <div class="task-actions">
      <el-button
        v-if="canConfirmPrune"
        size="small"
        plain
        type="danger"
        :disabled="!!busy"
        :loading="busy === task.job_id"
        @click="confirmPrune"
        >确认清理索引</el-button
      >
      <el-button v-if="compact" text size="small" :disabled="!!busy" @click="remove"
        >删除记录</el-button
      >
      <el-button
        v-if="compact"
        text
        size="small"
        :aria-expanded="showDetails"
        @click="showDetails = !showDetails"
        >{{ showDetails ? '收起详情' : '查看详情' }}</el-button
      >
      <el-button
        v-if="isActiveTask(task)"
        size="small"
        :loading="busy === task.job_id"
        :disabled="task.cancel_requested || !!busy"
        @click="act('cancel')"
        >{{ task.cancel_requested ? '正在停止…' : '取消任务' }}</el-button
      >
      <el-button
        v-if="task.resumable"
        size="small"
        :disabled="!!busy"
        :loading="busy === task.job_id"
        @click="act('resume')"
        >继续未完成</el-button
      >
      <el-button
        v-if="task.retryable"
        size="small"
        :disabled="!!busy"
        :loading="busy === task.job_id"
        @click="act('retry')"
        >重试失败（{{ task.failed }}）</el-button
      >
      <el-button
        v-if="task.failed"
        size="small"
        text
        :loading="loadingFailures"
        @click="
          expanded ? (expanded = false) : failures.length ? (expanded = true) : loadFailures()
        "
        >{{ expanded ? '收起失败条目' : '查看失败条目' }}</el-button
      >
      <el-button v-if="task.skipped" size="small" text :loading="loadingSkipped"
        @click="showSkipped ? (showSkipped = false) : skippedItems.length ? (showSkipped = true) : loadSkipped()"
        >{{ showSkipped ? '收起跳过原因' : `跳过原因（${task.skipped}）` }}</el-button>
    </div>
    <ul v-if="showSkipped" class="task-failures task-skips">
      <li v-for="entry in skippedItems" :key="entry.id">
        <strong>{{ entry.label }}</strong><span>{{ entry.error || '该条目无需处理' }}</span>
      </li>
      <li v-if="skippedItems.length < task.skipped">
        <el-button text :loading="loadingSkipped" @click="loadSkipped">加载更多跳过条目</el-button>
      </li>
    </ul>
    <ul v-if="expanded" class="task-failures">
      <li v-for="failure in failures" :key="failure.id">
        <strong>{{ failure.label }}</strong><span>{{ failure.error }}</span>
      </li>
      <li v-if="failures.length < task.failed">
        <el-button text :loading="loadingFailures" @click="loadFailures"
          >加载更多失败条目</el-button
        >
      </li>
    </ul>
  </article>
</template>

<style scoped>
.task-card.compact {
  padding: 14px 0;
  background: transparent;
  border: 0;
  border-bottom: 1px solid var(--border-subtle);
  border-radius: 0;
}
.compact .task-library {
  margin: 7px 0;
}
.compact .task-actions {
  margin-top: 8px;
}
.cancelled .task-status {
  color: var(--muted);
}
.task-history-summary {
  color: var(--muted);
  font-size: 11px;
  margin: 7px 0 0;
}
.task-target {
  display: block;
  margin: -8px 0 16px;
  color: var(--accent);
  font-size: 12px;
  overflow-wrap: anywhere;
}
.task-card {
  padding: 18px;
  border: 1px solid var(--border-subtle);
  border-radius: 10px;
  background: var(--bg-elevated);
  min-width: 0;
}
.task-heading,
.task-kind,
.task-counts {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.task-kind {
  justify-content: flex-start;
  font-size: 13px;
  font-weight: 600;
}
.task-status {
  font-size: 11px;
  color: var(--accent);
  white-space: nowrap;
}
.task-status.warning,
.task-prune-warning {
  color: var(--danger);
}
.task-prune-warning {
  font-size: 12px;
  line-height: 1.5;
}
.task-library {
  margin: 9px 0 18px;
  color: var(--muted);
  font-size: 11px;
  overflow-wrap: anywhere;
}
.task-counts {
  flex-wrap: wrap;
  margin-bottom: 10px;
  font-size: 11px;
  color: var(--muted);
}
.task-counts strong {
  color: var(--text);
  font-size: 20px;
  font-variant-numeric: tabular-nums;
}
.task-counts strong span {
  color: var(--faint);
  font-size: 12px;
  font-weight: 400;
}
.task-track {
  height: 4px;
  border-radius: 3px;
  overflow: hidden;
  background: var(--border-subtle);
}
.task-track i {
  display: block;
  height: 100%;
  background: var(--accent);
  transition: width 0.2s;
}
.task-current,
.task-message {
  color: var(--muted);
  font-size: 11px;
  line-height: 1.7;
  overflow-wrap: anywhere;
  margin: 10px 0 0;
}
.task-current {
  color: var(--text);
}
.task-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}
.task-actions:empty {
  display: none;
}
.task-actions .el-button {
  margin: 0;
  min-height: 36px;
}
.task-failures {
  list-style: none;
  margin: 14px 0 0;
  padding: 0;
  border-top: 1px solid var(--border-subtle);
}
.task-failures li {
  display: grid;
  gap: 5px;
  padding: 10px 0;
  font-size: 11px;
  overflow-wrap: anywhere;
}
.task-failures span {
  color: var(--muted);
  line-height: 1.7;
}
@media (max-width: 640px) {
  .task-actions .el-button {
    min-height: 44px;
  }
}
@media (prefers-reduced-motion: reduce) {
  .task-track i {
    transition: none;
  }
}
</style>
