<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { isAxiosError } from 'axios'
import { ElMessage } from 'element-plus'
import AppIcon from './AppIcon.vue'
import { getMedia, listActors, updateMediaMetadata, uploadMediaCover } from '@/api/media'
import type { MediaDetail, MediaMetadataFields, MediaMetadataUpdate } from '@/api/types'
import { getErrorMessage } from '@/utils/errors'
import { useCoverImage } from '@/composables/useCoverImage'
import { coverImageCandidates } from '@/utils/imageCandidates'

const props = defineProps<{
  modelValue: boolean
  media: MediaDetail
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  saved: [updated: MediaDetail]
}>()

const visible = computed({
  get: () => props.modelValue,
  set: (v: boolean) => emit('update:modelValue', v),
})

const saving = ref(false)
const conflictMessage = ref('')
const title = ref('')
const plot = ref('')
const studio = ref('')
const releaseDate = ref('')
const runtime = ref<number | undefined>(undefined)
const score = ref<number | undefined>(undefined)
const tags = ref<string[]>([])
const actors = ref<string[]>([])

const tagInput = ref('')
const actorInput = ref('')
const coverFile = ref<File | null>(null)
const coverPreviewUrl = ref('')
const { src: previewSrc, onError: onPreviewError } = useCoverImage(() =>
  coverPreviewUrl.value ? [coverPreviewUrl.value] : coverImageCandidates(props.media),
)
const fileInputRef = ref<HTMLInputElement | null>(null)

type EditValues = Required<MediaMetadataFields>
let initialValues: EditValues | undefined
let originalScore: number | null = null
let coverVersion: string | undefined

const fieldLabels: Record<string, string> = {
  title: '标题', plot: '剧情简介', studio: '片商', release_date: '发行日期',
  runtime: '时长', score: '评分', tags: '标签', actors: '演员', cover: '封面',
}

function revokePreview() {
  if (coverPreviewUrl.value) {
    URL.revokeObjectURL(coverPreviewUrl.value)
    coverPreviewUrl.value = ''
  }
}

function resetFromMedia(m = props.media) {
  title.value = m.title || ''
  plot.value = m.plot || ''
  studio.value = m.studio || ''
  releaseDate.value = m.release_date || ''
  runtime.value = m.runtime ?? undefined
  score.value = m.score ?? undefined
  try {
    const parsed = m.tags_json ? JSON.parse(m.tags_json) : []
    tags.value = Array.isArray(parsed) ? parsed.filter((tag): tag is string => typeof tag === 'string' && Boolean(tag)) : []
  } catch {
    tags.value = []
  }
  actors.value = (m.actors || []).map((a) => a.name).filter(Boolean)
  tagInput.value = ''
  actorInput.value = ''
  coverFile.value = null
  revokePreview()
  initialValues = readEditValues()
  originalScore = m.score ?? null
  coverVersion = m.cover_version ?? undefined
  conflictMessage.value = ''
}

watch(
  () => props.modelValue,
  (open) => {
    if (open) resetFromMedia()
    else revokePreview()
  },
  { immediate: true },
)

onBeforeUnmount(revokePreview)

function addTag() {
  const parts = tagInput.value
    .split(/[,，]/)
    .map((s) => s.trim())
    .filter(Boolean)
  for (const val of parts) {
    if (val.length <= 64 && !tags.value.includes(val)) {
      tags.value.push(val)
    }
  }
  tagInput.value = ''
}

function removeTag(index: number) {
  tags.value.splice(index, 1)
}

function addActor(name?: string) {
  const raw = (name ?? actorInput.value).trim()
  if (!raw) return
  const parts = raw
    .split(/[,，、]/)
    .map((s) => s.trim())
    .filter(Boolean)
  for (const val of parts) {
    if (
      val.length <= 256 &&
      !actors.value.some((existing) => existing.toLowerCase() === val.toLowerCase())
    ) {
      actors.value.push(val)
    }
  }
  actorInput.value = ''
}

function removeActor(index: number) {
  actors.value.splice(index, 1)
}

async function queryActorSuggestions(
  queryString: string,
  cb: (results: Array<{ value: string }>) => void,
) {
  const q = queryString.trim()
  if (!q) {
    cb([])
    return
  }
  try {
    const res = await listActors({ q, page: 1, page_size: 12 })
    const lowerSet = new Set(actors.value.map((a) => a.toLowerCase()))
    cb(
      res.items
        .filter((a) => !lowerSet.has(a.name.toLowerCase()))
        .map((a) => ({ value: a.name })),
    )
  } catch {
    cb([])
  }
}

function onSelectActorSuggestion(item: Record<string, unknown>) {
  if (typeof item.value === 'string') {
    addActor(item.value)
  }
}

function triggerFilePick() {
  fileInputRef.value?.click()
}

function applyCoverFile(file: File | undefined) {
  if (!file) return
  if (file.size > 5 * 1024 * 1024) {
    ElMessage.warning('封面图片不能超过 5 MiB')
    return
  }
  revokePreview()
  coverFile.value = file
  coverPreviewUrl.value = URL.createObjectURL(file)
}

function onFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  applyCoverFile(input.files?.[0])
  input.value = ''
}

function onDropCover(e: DragEvent) {
  e.preventDefault()
  applyCoverFile(e.dataTransfer?.files?.[0])
}

function clearCoverSelection() {
  coverFile.value = null
  revokePreview()
}

function readEditValues(): EditValues {
  return {
    title: title.value.trim() || null,
    plot: plot.value.trim() || null,
    studio: studio.value.trim() || null,
    release_date: releaseDate.value.trim() || null,
    runtime: runtime.value != null && Number.isFinite(runtime.value) ? Math.round(runtime.value) : null,
    score: score.value != null && Number.isFinite(score.value) ? Number(score.value.toFixed(1)) : null,
    tags: [...tags.value],
    actors: [...actors.value],
  }
}

async function reloadLatest() {
  const id = props.media.id
  saving.value = true
  try {
    const latest = await getMedia(id)
    if (props.media.id === id && visible.value) {
      resetFromMedia(latest)
      emit('saved', latest)
    }
  } catch (err) {
    ElMessage.error(getErrorMessage(err, '重新读取影片信息失败'))
  } finally {
    saving.value = false
  }
}

async function onSave() {
  const initial = initialValues
  if (!initial || saving.value) return
  if (tagInput.value.trim()) addTag()
  if (actorInput.value.trim()) addActor()
  const edits = readEditValues()
  const changed = (Object.keys(edits) as (keyof EditValues)[]).filter(
    (field) => JSON.stringify(edits[field]) !== JSON.stringify(initial[field]),
  )
  const cover = coverFile.value
  if (!cover && !changed.length) {
    visible.value = false
    return
  }
  const body: MediaMetadataUpdate = Object.fromEntries(changed.map((field) => [field, edits[field]]))
  if (changed.length) {
    body.expected = Object.fromEntries(changed.map((field) => [field, field === 'score' ? originalScore : initial[field]]))
  }
  const id = props.media.id
  conflictMessage.value = ''
  saving.value = true
  try {
    const latest = cover
      ? await uploadMediaCover(id, cover, changed.length ? body : undefined, coverVersion)
      : await updateMediaMetadata(id, body)
    if (props.media.id !== id) return
    ElMessage.success('影片信息已保存')
    emit('saved', latest)
    visible.value = false
  } catch (err) {
    if (props.media.id !== id) return
    if (isAxiosError(err) && err.response?.status === 409) {
      const fields: unknown = err.response.data?.detail?.fields
      const labels = Array.isArray(fields) ? fields.map((field) => fieldLabels[field]).filter(Boolean) : []
      conflictMessage.value = labels.length
        ? `${labels.join('、')}已在另一处更新。当前草稿已保留。`
        : getErrorMessage(err, '影片信息已在另一处更新')
    } else {
      ElMessage.error(getErrorMessage(err, '保存影片信息失败'))
    }
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <el-dialog
    v-model="visible"
    title="编辑影片信息"
    width="min(680px, 94vw)"
    destroy-on-close
    append-to-body
  >
    <div class="edit-form">
      <div v-if="conflictMessage" class="edit-conflict" role="alert">
        <span>{{ conflictMessage }}</span>
        <el-button text type="primary" :loading="saving" @click="reloadLatest">用最新信息替换草稿</el-button>
      </div>
      <div
        class="cover-uploader"
        @dragover.prevent
        @drop="onDropCover"
      >
        <div class="cover-preview-box" @click="triggerFilePick">
          <img
            v-if="previewSrc"
            :src="previewSrc"
            alt="封面预览"
            @error="onPreviewError"
          />
          <div v-else class="cover-empty">
            <AppIcon name="image" :size="24" />
            <span>暂无封面</span>
          </div>
        </div>
        <div class="cover-uploader-meta">
          <p class="cover-label">自定义封面</p>
          <p class="muted cover-hint">
            支持点击选择或拖拽 JPG / PNG / WebP / GIF / AVIF 图片（上限 5 MiB），保存后写入本地永久图库。
          </p>
          <div class="cover-btns">
            <el-button size="small" @click="triggerFilePick">
              <AppIcon name="upload" :size="14" />选择图片
            </el-button>
            <el-button v-if="coverFile" size="small" text @click="clearCoverSelection">
              撤销所选（{{ coverFile.name }}）
            </el-button>
          </div>
          <input
            ref="fileInputRef"
            type="file"
            accept="image/jpeg,image/png,image/webp,image/gif,image/avif"
            hidden
            @change="onFileChange"
          />
        </div>
      </div>

      <label class="field">
        <span>标题</span>
        <el-input v-model="title" maxlength="512" clearable placeholder="影片显示标题" />
      </label>

      <div class="field-grid">
        <label class="field">
          <span>片商 / 制作商</span>
          <el-input v-model="studio" maxlength="256" clearable placeholder="如 S1 NO.1 STYLE" />
        </label>
        <label class="field">
          <span>发行日期</span>
          <el-input v-model="releaseDate" maxlength="32" clearable placeholder="YYYY-MM-DD" />
        </label>
        <label class="field">
          <span>时长（分钟）</span>
          <el-input-number
            v-model="runtime"
            :min="0"
            :max="10000"
            :controls="false"
            placeholder="分钟"
            style="width: 100%"
          />
        </label>
        <label class="field">
          <span>评分（0 - 10）</span>
          <el-input-number
            v-model="score"
            :min="0"
            :max="10"
            :step="0.1"
            :precision="1"
            :controls="false"
            placeholder="如 8.5"
            style="width: 100%"
          />
        </label>
      </div>

      <div class="field">
        <span>演员列表</span>
        <div class="chip-editor">
          <span v-for="(actor, idx) in actors" :key="actor" class="edit-chip">
            {{ actor }}
            <button type="button" aria-label="移除演员" @click="removeActor(idx)">
              <AppIcon name="close" :size="12" />
            </button>
          </span>
          <div class="chip-input-row">
            <el-autocomplete
              v-model="actorInput"
              :fetch-suggestions="queryActorSuggestions"
              placeholder="输入演员姓名回车添加（支持自动补全）"
              clearable
              style="flex: 1"
              @select="onSelectActorSuggestion"
              @keyup.enter.prevent="addActor()"
            />
            <el-button @click="addActor()">添加</el-button>
          </div>
        </div>
      </div>

      <div class="field">
        <span>标签</span>
        <div class="chip-editor">
          <span v-for="(tag, idx) in tags" :key="tag" class="edit-chip">
            {{ tag }}
            <button type="button" aria-label="移除标签" @click="removeTag(idx)">
              <AppIcon name="close" :size="12" />
            </button>
          </span>
          <div class="chip-input-row">
            <el-input
              v-model="tagInput"
              placeholder="输入标签回车添加（多个可用逗号分隔）"
              clearable
              @keyup.enter.prevent="addTag"
            />
            <el-button @click="addTag">添加</el-button>
          </div>
        </div>
      </div>

      <label class="field">
        <span>剧情简介</span>
        <el-input
          v-model="plot"
          type="textarea"
          :rows="4"
          maxlength="20000"
          placeholder="影片剧情介绍"
        />
      </label>
    </div>

    <template #footer>
      <el-button :disabled="saving" @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="saving" @click="onSave">保存修改</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.edit-form {
  display: grid;
  gap: 16px;
}
.edit-conflict {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  color: var(--danger);
}
.cover-uploader {
  display: grid;
  grid-template-columns: 168px minmax(0, 1fr);
  gap: 16px;
  align-items: center;
  padding: 12px;
  border: 1px dashed var(--border);
  border-radius: 10px;
  background: var(--bg-elevated);
}
.cover-preview-box {
  aspect-ratio: 3 / 2;
  border-radius: 8px;
  overflow: hidden;
  background: var(--panel);
  border: 1px solid var(--border-subtle);
  cursor: pointer;
  display: grid;
  place-items: center;
}
.cover-preview-box img {
  width: 100%;
  height: 100%;
  object-fit: fill;
  display: block;
}
.cover-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  color: var(--faint);
  font-size: 12px;
}
.cover-label {
  margin: 0 0 4px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
}
.cover-hint {
  margin: 0 0 10px;
  font-size: 12px;
  line-height: 1.5;
}
.cover-btns {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.field {
  display: grid;
  gap: 6px;
  font-size: 12px;
  color: var(--text-soft);
}
.field-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.chip-editor {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.edit-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--panel);
  color: var(--text);
  font-size: 12px;
}
.edit-chip button {
  border: 0;
  background: transparent;
  color: var(--muted);
  padding: 0;
  display: grid;
  place-items: center;
  cursor: pointer;
}
.edit-chip button:hover {
  color: var(--accent);
}
.chip-input-row {
  width: 100%;
  display: flex;
  gap: 8px;
}
@media (max-width: 560px) {
  .cover-uploader {
    grid-template-columns: 1fr;
  }
  .cover-preview-box {
    max-width: 220px;
  }
  .field-grid {
    grid-template-columns: 1fr;
  }
}
</style>
