<script lang="ts">
const pending = new WeakMap<Element, () => void>()
let observer: IntersectionObserver | undefined

function observe(image: HTMLImageElement, load: () => void) {
  // One row of lookahead. Native lazy loading alone can start most of the page.
  observer ??= new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (entry.isIntersecting) pending.get(entry.target)?.()
    }
  }, { rootMargin: '0px 0px 220px' })
  pending.set(image, load)
  observer.observe(image)
}

function stop(image: HTMLImageElement) {
  pending.delete(image)
  observer?.unobserve(image)
}
</script>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'

defineProps<{ src: string }>()
const image = ref<HTMLImageElement>()
const ready = ref(typeof IntersectionObserver === 'undefined')
onMounted(() => {
  const target = image.value
  if (!target || ready.value) return
  observe(target, () => {
    stop(target)
    ready.value = true
  })
})
onBeforeUnmount(() => {
  if (image.value) stop(image.value)
})
</script>

<template>
  <img
    ref="image"
    :src="ready ? src : undefined"
    :style="ready ? undefined : { visibility: 'hidden' }"
    loading="lazy"
    decoding="async"
  />
</template>
