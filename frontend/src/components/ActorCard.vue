<script setup lang="ts">
import type { Actor } from '@/api/types'
import { favoriteActor, unfavoriteActor } from '@/api/media'
import { rememberListAnchor } from '@/utils/listScrollAnchor'
import ActorPortrait from './ActorPortrait.vue'
import AppIcon from './AppIcon.vue'
import CardFavorite from './CardFavorite.vue'

defineProps<{ actor: Actor; showFirstRelease?: boolean }>()
const emit = defineEmits<{ refreshed: [Actor] }>()
</script>

<template>
  <article class="actor-card collection-card" :data-actor-id="actor.id">
    <router-link
      :to="'/actors/' + actor.id"
      :aria-label="'查看演员 ' + actor.name"
      @click="rememberListAnchor('actor', actor.id)"
    >
      <ActorPortrait :actor="actor" />
      <div class="identity">
        <div class="name" :title="actor.name">{{ actor.name }}</div>
        <div class="count">
          <span v-if="showFirstRelease">首作 {{ actor.first_release_date || '日期未知' }} · </span>{{ actor.media_count ?? 0 }} 部作品
        </div>
      </div>
      <AppIcon name="chevron" :size="15" />
    </router-link>
    <CardFavorite
      :active="actor.favorited"
      :save="next => (next ? favoriteActor : unfavoriteActor)(actor.id)"
      @refreshed="emit('refreshed', $event)"
    />
  </article>
</template>

<style scoped>
.actor-card {
  position: relative;
  min-width: 0;
}
.actor-card::after {
  content: '';
  position: absolute;
  bottom: 0;
  left: calc(var(--portrait-size) + 16px);
  right: 0;
  height: 1px;
  background: var(--border-subtle);
}
.actor-card a {
  display: flex;
  align-items: center;
  gap: 16px;
  padding-block: 13px;
  border-radius: 14px;
}
.actor-portrait { transition: transform var(--dur-2) var(--ease-out) }
.actor-card a:hover .actor-portrait { transform: scale(1.05) }
.identity {
  min-width: 0;
  margin-right: auto;
  padding-right: 42px;
}
.name {
  font-size: 17px;
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.count {
  font-variant-numeric: tabular-nums;
  color: var(--muted);
  font-size: 13px;
  margin-top: 2px;
}
a > .app-icon { color: var(--faint) }
.actor-card :deep(.fav) {
  top: 50%;
  transform: translateY(-50%);
  right: 26px;
  opacity: 1;
}
.actor-card :deep(.fav-badge) {
  color: var(--muted);
  background: transparent;
  border: none;
  backdrop-filter: none;
}
.actor-card :deep(.fav.on .fav-badge) { color: var(--danger); background: transparent }
.actor-card :deep(.fav .app-icon) { width: 20px; height: 20px }
</style>
