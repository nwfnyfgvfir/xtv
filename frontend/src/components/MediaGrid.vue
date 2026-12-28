<script setup lang="ts">
import type { MediaListItem } from '@/api/types'
import { onActivated, onMounted, watch } from 'vue'
import { restoreListAnchor } from '@/utils/listScrollAnchor'
import ListStatus from './ListStatus.vue'
import MediaCard from './MediaCard.vue'

const props = withDefaults(
  defineProps<{
    items: MediaListItem[]
    emptyTitle?: string
    emptyHint?: string
  }>(),
  {
    emptyTitle: '暂无影片',
  },
)

const emit = defineEmits<{ refreshed: [MediaListItem] }>()

function onRefreshed(item: MediaListItem) {
  emit('refreshed', item)
}

function tryRestore() {
  restoreListAnchor('media')
}

onMounted(tryRestore)
onActivated(tryRestore)
watch(
  () => props.items,
  () => tryRestore(),
  { flush: 'post' },
)
</script>

<template>
  <div v-if="items.length" class="grid">
    <MediaCard v-for="item in items" :key="item.id" :item="item" @refreshed="onRefreshed" />
  </div>
  <ListStatus v-else :title="emptyTitle" :hint="emptyHint" />
</template>

<style scoped>
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, var(--media-card-min-width)), 1fr));
  gap: var(--media-row-gap, 28px) 20px;
}
@media (max-width: 640px) {
  .grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: var(--media-row-gap, 24px) 14px;
  }
}
</style>
