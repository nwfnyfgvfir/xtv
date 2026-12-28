<script setup lang="ts">
import { computed } from 'vue'
import ThemePreview from './ThemePreview.vue'
import AppIcon from '@/components/AppIcon.vue'
import { useTheme } from '@/composables/useTheme'

const { theme, density, themes, densities, setTheme, setDensity } = useTheme()

const groups = computed(() => [
  { label: '深色主题', items: themes.filter(item => item.scheme === 'dark') },
  { label: '浅色主题', items: themes.filter(item => item.scheme === 'light') },
])
</script>

<template>
  <div class="theme-gallery">
    <div v-for="group in groups" :key="group.label" class="gallery-group">
      <div class="group-heading"><h3>{{ group.label }}</h3></div>
      <div class="theme-grid" role="radiogroup" :aria-label="group.label">
        <button
          v-for="item in group.items"
          :key="item.id"
          type="button"
          role="radio"
          class="theme-card"
          :class="{ active: theme === item.id }"
          :aria-checked="theme === item.id"
          @click="setTheme(item.id)"
        >
          <ThemePreview :palette="item.preview" />
          <div class="card-body">
            <div class="card-title-row">
              <div>
                <span class="card-name">{{ item.name }}</span>
                <span class="card-en">{{ item.englishName }}</span>
              </div>
              <span v-if="theme === item.id" class="active-pill">
                <AppIcon name="check" :size="12" />使用中
              </span>
              <span v-else class="swatches" aria-hidden="true">
                <i :style="{ background: item.preview.bg }" />
                <i :style="{ background: item.preview.panel }" />
                <i :style="{ background: item.preview.accent }" />
              </span>
            </div>
            <p class="card-desc">{{ item.description }}</p>
          </div>
        </button>
      </div>
    </div>

    <div class="gallery-group density-group">
      <div class="group-heading">
        <h3>桌面封面密度</h3>
        <span>调整片库与收藏页的 3:2 封面排布尺寸（仅影响宽屏视图）</span>
      </div>
      <div class="density-grid" role="radiogroup" aria-label="桌面封面密度">
        <button
          v-for="opt in densities"
          :key="opt.id"
          type="button"
          role="radio"
          class="density-option"
          :class="{ active: density === opt.id }"
          :aria-checked="density === opt.id"
          @click="setDensity(opt.id)"
        >
          <span class="density-glyph" :class="opt.id" aria-hidden="true">
            <i v-for="n in opt.id === 'compact' ? 4 : opt.id === 'comfortable' ? 3 : 2" :key="n" />
          </span>
          <span class="density-label">{{ opt.label }}</span>
          <span class="density-desc">{{ opt.description }}</span>
        </button>
      </div>
    </div>

    <p class="local-note">外观主题与封面密度即时生效，并保存在当前浏览器中，无需点击保存设置。</p>
  </div>
</template>

<style scoped>
.theme-gallery {
  display: grid;
  gap: 28px;
}

.group-heading {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px 14px;
  margin-bottom: 14px;
}

.group-heading h3 {
  margin: 0 12px;
  font-size: 14px;
  font-weight: 500;
  color: var(--muted);
}

.group-heading span {
  font-size: 11px;
  color: var(--faint);
}

.theme-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.theme-card {
  display: flex;
  flex-direction: column;
  padding: 10px;
  border: 1px solid transparent;
  border-radius: var(--group-radius);
  background: var(--group-bg);
  color: var(--text);
  text-align: left;
  cursor: pointer;
  transition:
    border-color var(--dur-2) var(--ease-out),
    transform var(--dur-2) var(--ease-out),
    box-shadow var(--dur-2) var(--ease-out),
    background-color var(--dur-2) var(--ease-out);
}

.theme-card:hover {
  border-color: var(--border-strong);
  transform: translateY(-2px);
  box-shadow: var(--shadow-md);
}

.theme-card.active {
  border-color: var(--accent);
  background: var(--accent-soft);
  box-shadow: 0 0 0 1px var(--accent-line), var(--shadow-sm);
}

.card-body {
  padding: 11px 4px 3px;
}

.card-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.card-name {
  font-size: 15px;
  font-weight: 600;
  color: var(--text);
}

.card-en {
  margin-left: 6px;
  font-size: 10px;
  font-family: var(--font-mono);
  color: var(--faint);
}

.active-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border-radius: var(--radius-full);
  background: var(--accent);
  color: var(--on-accent);
  font-size: 10px;
  font-weight: 600;
  white-space: nowrap;
}

.swatches {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}

.swatches i {
  width: 11px;
  height: 11px;
  border-radius: 50%;
  border: 1px solid var(--border);
}

.card-desc {
  margin: 6px 0 0;
  font-size: 12px;
  line-height: 1.65;
  color: var(--muted);
}

.density-group {
  padding-top: 24px;
  border-top: 1px solid var(--border-subtle);
}

.density-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

.density-option {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  padding: 13px 14px;
  border: 1px solid transparent;
  border-radius: var(--group-radius);
  background: var(--group-bg);
  color: var(--text);
  text-align: left;
  cursor: pointer;
  transition:
    border-color var(--dur-1) var(--ease-out),
    background-color var(--dur-1) var(--ease-out);
}

.density-option:hover {
  border-color: var(--border-strong);
  background: var(--panel-hover);
}

.density-option.active {
  border-color: var(--accent);
  background: var(--accent-soft);
}

.density-glyph {
  display: grid;
  gap: 3px;
  width: 44px;
  margin-bottom: 2px;
}

.density-glyph.compact {
  grid-template-columns: repeat(4, 1fr);
}
.density-glyph.comfortable {
  grid-template-columns: repeat(3, 1fr);
}
.density-glyph.spacious {
  grid-template-columns: repeat(2, 1fr);
}

.density-glyph i {
  aspect-ratio: 3 / 2;
  border-radius: 2px;
  background: var(--border-strong);
}

.density-option.active .density-glyph i {
  background: var(--accent);
}

.density-label {
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
}

.density-desc {
  font-size: 11px;
  color: var(--muted);
  line-height: 1.5;
}

.local-note {
  margin: 0;
  padding-top: 16px;
  border-top: 1px solid var(--border-subtle);
  font-size: 11px;
  color: var(--faint);
}

@media (max-width: 640px), (min-width: 701px) and (max-width: 840px) {
  .theme-grid,
  .density-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
