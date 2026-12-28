<script lang="ts">
export const libraryFilterOptions = [
  { value: '', label: '全部影片', icon: '' },
  { value: 'in_progress', label: '观看中', icon: 'clock' },
  { value: 'unscraped', label: '未刮削', icon: '' },
  { value: 'chinese', label: '中字', icon: '' },
  { value: 'favorited', label: '已收藏', icon: 'heart' },
] as const

export type MediaFilter = (typeof libraryFilterOptions)[number]['value']
</script>

<script setup lang="ts">
import type { MediaFacets, MediaSort } from '@/api/types'
import { MEDIA_SORT_OPTIONS } from '@/utils/mediaSort'
import AppIcon from './AppIcon.vue'

defineProps<{
  filter: MediaFilter
  tag: string
  studio: string
  sort: MediaSort
  facets: MediaFacets
  stacked?: boolean
}>()

const emit = defineEmits<{
  filter: [value: MediaFilter]
  tag: [value: string | undefined]
  studio: [value: string | undefined]
  sort: [value: MediaSort]
}>()
</script>

<template>
  <div class="filter-controls" :class="{ stacked }">
    <div class="filter-chips" role="group" aria-label="列表筛选">
      <button
        v-for="option in libraryFilterOptions"
        :key="option.value"
        type="button"
        class="chip"
        :aria-pressed="filter === option.value"
        @click="emit('filter', option.value)"
      >
        <AppIcon v-if="option.icon" :name="option.icon" :size="13" />
        {{ option.label }}
      </button>
    </div>
    <div class="facet-controls">
      <el-select
        v-if="facets.tags.length || tag"
        class="facet-select"
        :model-value="tag || undefined"
        :persistent="false"
        clearable
        filterable
        placeholder="按标签筛选"
        aria-label="按标签筛选"
        @change="emit('tag', $event)"
      >
        <el-option v-for="option in facets.tags" :key="option" :label="option" :value="option" />
      </el-select>
      <el-select
        v-if="facets.studios.length || studio"
        class="facet-select"
        :model-value="studio || undefined"
        :persistent="false"
        clearable
        filterable
        placeholder="按片商筛选"
        aria-label="按片商筛选"
        @change="emit('studio', $event)"
      >
        <el-option v-for="option in facets.studios" :key="option" :label="option" :value="option" />
      </el-select>
      <el-select class="sort-select" :model-value="sort" aria-label="影片排序" @change="emit('sort', $event)">
        <el-option v-for="option in MEDIA_SORT_OPTIONS" :key="option.value" :label="option.label" :value="option.value" />
      </el-select>
    </div>
  </div>
</template>

<style scoped>
.filter-controls,
.facet-controls {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  min-width: 0;
}
.filter-controls {
  justify-content: space-between;
  column-gap: 14px;
}
.filter-chips {
  display: flex;
  align-items: center;
  gap: 4px;
}
.chip {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  min-height: 44px;
  padding: 0 14px;
  border: none;
  border-radius: var(--radius-full);
  background: transparent;
  color: var(--muted);
  font-size: 13px;
  font-weight: 500;
  white-space: nowrap;
  cursor: pointer;
  transition:
    color var(--dur-1) var(--ease-out),
    background-color var(--dur-1) var(--ease-out),
    border-color var(--dur-1) var(--ease-out);
}
.chip[aria-pressed='true'] {
  color: var(--text);
  background: var(--panel-hover);
  font-weight: 600;
}
.chip:hover:not([aria-pressed='true']) {
  color: var(--text);
  background: var(--panel-hover);
}
.facet-select {
  width: clamp(110px, 10vw, 140px);
}
.sort-select {
  width: 160px;
}
.facet-controls :deep(.el-select__wrapper) {
  min-height: 44px;
  border-radius: var(--radius-full);
}
.facet-controls :deep(.el-select__placeholder) {
  font-size: 12px;
}
@media (max-width: 1180px) {
  .chip {
    padding-inline: 7px;
  }
  .facet-select {
    width: 110px;
  }
}
.stacked,
.stacked .facet-controls {
  display: grid;
  gap: 10px;
}
.stacked {
  grid-template-columns: minmax(0, 1fr);
}
.stacked .filter-chips {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  padding: 0;
  background: transparent;
}
.stacked .chip {
  min-height: 44px;
  font-size: 12px;
  padding: 0 2px;
}
@media (max-width: 340px) {
  .stacked .filter-chips {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
.stacked .chip .app-icon {
  display: none;
}
.stacked .facet-controls {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}
.stacked .facet-select,
.stacked .sort-select {
  width: 100%;
}
.stacked .sort-select {
  grid-column: 1 / -1;
}
</style>
