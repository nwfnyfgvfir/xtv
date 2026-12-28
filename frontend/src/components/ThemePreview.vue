<script setup lang="ts">
import type { ThemePreviewPalette } from '@/composables/useTheme'
defineProps<{ palette: ThemePreviewPalette }>()
</script>

<template>
  <span
    class="theme-preview"
    :style="{
      background: palette.bg,
      color: palette.text,
      borderColor: palette.border,
      '--swatch': palette.accent,
      '--surface': palette.panel,
      '--first': palette.card1,
      '--second': palette.card2,
    }"
    aria-hidden="true"
  >
    <span class="landscape"><i /><i /></span>
    <span class="row"><i /><i /><i /><i /></span>
  </span>
</template>

<style scoped>
.theme-preview {
  display: grid;
  grid-template-rows: 65% 35%;
  width: 100%;
  height: 114px;
  border: 1px solid;
  border-radius: 9px;
  overflow: hidden;
}
.landscape {
  padding: 4% 6%;
  display: flex;
  flex-direction: column;
  justify-content: flex-end;
  gap: 10%;
  background: linear-gradient(110deg, var(--surface) 22%, var(--second) 58%, var(--first));
}
.landscape i {
  height: 15%;
  width: 32%;
  background: currentColor;
  border-radius: 3px;
}
.landscape i + i {
  background: var(--swatch);
  width: 18%;
  border-radius: 20px;
}
.row {
  display: flex;
  gap: 4%;
  padding: 3% 5%;
}
.row i {
  flex: 1;
  background: var(--second);
  border-radius: 3px;
}
.row i:nth-child(odd) {
  background: var(--first);
}
</style>