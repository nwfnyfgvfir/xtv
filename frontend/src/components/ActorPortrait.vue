<script setup lang="ts">
import { computed } from 'vue'
import type { Actor } from '@/api/types'
import { actorImageCandidates } from '@/utils/imageCandidates'
import { monogramChar } from '@/utils/monogram'
import FallbackImage from './FallbackImage.vue'

const props = defineProps<{ actor: Pick<Actor, 'name' | 'prefer_local_images' | 'image_url' | 'image_local_url'> }>()
const tones = [205, 169, 252, 16, 222, 331, 192, 143]
const hue = computed(() => tones[Array.from(props.actor.name).reduce(
  (n, ch) => (n * 31 + ch.charCodeAt(0)) % tones.length, 0,
)])
</script>

<template>
  <span class="actor-portrait">
    <FallbackImage :urls="actorImageCandidates(actor)" :alt="actor.name" width="160" height="160">
      <span class="initial" :style="{ '--tone': hue }" aria-hidden="true">
        {{ monogramChar({ title: actor.name }) }}
      </span>
    </FallbackImage>
  </span>
</template>

<style scoped>
.actor-portrait {
  display: block;
  flex: none;
  width: var(--portrait-size, 60px);
  aspect-ratio: 1;
  border-radius: 24%;
  overflow: hidden;
  background: var(--panel);
}
.actor-portrait :deep(img), .initial {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.initial {
  display: grid;
  place-items: center;
  color: white;
  font-size: calc(var(--portrait-size, 60px) * .38);
  font-weight: 500;
  text-shadow: 0 1px 6px #0003;
  background:
    radial-gradient(ellipse at 110% 98%, hsl(calc(var(--tone) + 18) 63% 75% / .5), transparent 70%),
    radial-gradient(ellipse at 0 0, hsl(var(--tone) 55% 72%), transparent 72%),
    hsl(var(--tone) 35% 32%);
}
</style>
