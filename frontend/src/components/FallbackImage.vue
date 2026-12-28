<script setup lang="ts">
import { useCoverImage } from '@/composables/useCoverImage'
import CardImage from './CardImage.vue'

defineOptions({ inheritAttrs: false })
const props = withDefaults(defineProps<{
  urls: (string | null | undefined)[]
  alt: string
  loading?: 'lazy' | 'eager'
  card?: boolean
}>(), { loading: 'lazy' })
const { src, showImage, onError } = useCoverImage(() => props.urls)
</script>

<template>
  <CardImage v-if="showImage && card" v-bind="$attrs" :src="src" :alt="alt" @error="onError" />
  <img v-else-if="showImage" v-bind="$attrs" :src="src" :alt="alt" :loading="loading" decoding="async" @error="onError" />
  <slot v-else />
</template>
