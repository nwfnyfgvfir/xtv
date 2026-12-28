<script setup lang="ts">
import type { Actor } from '@/api/types'
import ActorCard from './ActorCard.vue'

defineProps<{ items: Actor[]; showFirstRelease?: boolean }>()
const emit = defineEmits<{ refreshed: [actor: Actor] }>()
</script>

<template>
  <div class="actor-grid">
    <ActorCard
      v-for="actor in items"
      :key="actor.id"
      :actor="actor"
      :show-first-release="showFirstRelease"
      @refreshed="emit('refreshed', $event)"
    />
  </div>
</template>
