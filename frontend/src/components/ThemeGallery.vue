<script setup lang="ts">
import { computed } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import { useTheme } from '@/composables/useTheme'

const { theme, density, themes, densities, setTheme, setDensity } = useTheme()

const darkThemes = computed(() => themes.filter((item) => item.scheme === 'dark'))
const lightThemes = computed(() => themes.filter((item) => item.scheme === 'light'))
</script>

<template>
  <div class="theme-gallery">
    <div class="gallery-group">
      <div class="group-heading">
        <h3>深色主题</h3>
        <span>夜间沉浸观影，突出海报画幅</span>
      </div>
      <div class="theme-grid" role="radiogroup" aria-label="深色主题">
        <button
          v-for="item in darkThemes"
          :key="item.id"
          type="button"
          role="radio"
          class="theme-card"
          :class="{ active: theme === item.id }"
          :aria-checked="theme === item.id"
          @click="setTheme(item.id)"
        >
          <div
            class="preview-frame"
            :style="{
              background: item.preview.bg,
              borderColor: item.preview.border,
            }"
            aria-hidden="true"
          >
            <div
              class="preview-sidebar"
              :style="{
                background: item.preview.sidebar,
                borderColor: item.preview.border,
              }"
            >
              <span class="preview-logo" :style="{ color: item.preview.text }">
                tv<i :style="{ background: item.preview.accent }" />
              </span>
              <span class="preview-nav is-active" :style="{ background: item.preview.accentSoft }">
                <i :style="{ background: item.preview.accent }" />
              </span>
              <span class="preview-nav" :style="{ background: item.preview.border }" />
              <span class="preview-nav short" :style="{ background: item.preview.border }" />
            </div>
            <div class="preview-main">
              <div class="preview-topbar" :style="{ borderColor: item.preview.border }">
                <span class="preview-search" :style="{ background: item.preview.panel, borderColor: item.preview.border }" />
                <span class="preview-cta" :style="{ background: item.preview.accent }" />
              </div>
              <div class="preview-posters">
                <div class="preview-poster">
                  <span class="preview-thumb" :style="{ background: item.preview.card1 }">
                    <i class="preview-chip" :style="{ background: item.preview.accent }" />
                  </span>
                  <span class="preview-line" :style="{ background: item.preview.text }" />
                  <span class="preview-line dim" :style="{ background: item.preview.muted }" />
                </div>
                <div class="preview-poster">
                  <span class="preview-thumb" :style="{ background: item.preview.card2 }" />
                  <span class="preview-line" :style="{ background: item.preview.text }" />
                  <span class="preview-line dim" :style="{ background: item.preview.muted }" />
                </div>
                <div class="preview-poster">
                  <span class="preview-thumb" :style="{ background: item.preview.panel, borderColor: item.preview.border }" />
                  <span class="preview-line" :style="{ background: item.preview.text }" />
                  <span class="preview-line dim" :style="{ background: item.preview.muted }" />
                </div>
              </div>
            </div>
          </div>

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

    <div class="gallery-group">
      <div class="group-heading">
        <h3>浅色主题</h3>
        <span>日间清透阅读，柔和纸感与矿石底色</span>
      </div>
      <div class="theme-grid" role="radiogroup" aria-label="浅色主题">
        <button
          v-for="item in lightThemes"
          :key="item.id"
          type="button"
          role="radio"
          class="theme-card"
          :class="{ active: theme === item.id }"
          :aria-checked="theme === item.id"
          @click="setTheme(item.id)"
        >
          <div
            class="preview-frame"
            :style="{
              background: item.preview.bg,
              borderColor: item.preview.border,
            }"
            aria-hidden="true"
          >
            <div
              class="preview-sidebar"
              :style="{
                background: item.preview.sidebar,
                borderColor: item.preview.border,
              }"
            >
              <span class="preview-logo" :style="{ color: item.preview.text }">
                tv<i :style="{ background: item.preview.accent }" />
              </span>
              <span class="preview-nav is-active" :style="{ background: item.preview.accentSoft }">
                <i :style="{ background: item.preview.accent }" />
              </span>
              <span class="preview-nav" :style="{ background: item.preview.border }" />
              <span class="preview-nav short" :style="{ background: item.preview.border }" />
            </div>
            <div class="preview-main">
              <div class="preview-topbar" :style="{ borderColor: item.preview.border }">
                <span class="preview-search" :style="{ background: item.preview.panel, borderColor: item.preview.border }" />
                <span class="preview-cta" :style="{ background: item.preview.accent }" />
              </div>
              <div class="preview-posters">
                <div class="preview-poster">
                  <span class="preview-thumb" :style="{ background: item.preview.card1 }">
                    <i class="preview-chip" :style="{ background: item.preview.accent }" />
                  </span>
                  <span class="preview-line" :style="{ background: item.preview.text }" />
                  <span class="preview-line dim" :style="{ background: item.preview.muted }" />
                </div>
                <div class="preview-poster">
                  <span class="preview-thumb" :style="{ background: item.preview.card2 }" />
                  <span class="preview-line" :style="{ background: item.preview.text }" />
                  <span class="preview-line dim" :style="{ background: item.preview.muted }" />
                </div>
                <div class="preview-poster">
                  <span class="preview-thumb" :style="{ background: item.preview.panel, borderColor: item.preview.border }" />
                  <span class="preview-line" :style="{ background: item.preview.text }" />
                  <span class="preview-line dim" :style="{ background: item.preview.muted }" />
                </div>
              </div>
            </div>
          </div>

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
  margin: 0;
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
}

.group-heading span {
  font-size: 11px;
  color: var(--faint);
}

.theme-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 270px), 1fr));
  gap: 14px;
}

.theme-card {
  display: flex;
  flex-direction: column;
  padding: 10px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  background: var(--bg);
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

.preview-frame {
  display: grid;
  grid-template-columns: 44px minmax(0, 1fr);
  height: 112px;
  border: 1px solid transparent;
  border-radius: 9px;
  overflow: hidden;
}

.preview-sidebar {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 9px 7px;
  border-right: 1px solid transparent;
}

.preview-logo {
  display: inline-flex;
  align-items: baseline;
  gap: 2px;
  font-family: var(--font-geo);
  font-size: 11px;
  font-weight: 700;
  line-height: 1;
  margin-bottom: 4px;
}

.preview-logo i {
  width: 3px;
  height: 3px;
  border-radius: 50%;
}

.preview-nav {
  display: flex;
  align-items: center;
  height: 9px;
  border-radius: 3px;
  padding: 0 3px;
  opacity: 0.72;
}

.preview-nav.is-active {
  opacity: 1;
}

.preview-nav.is-active i {
  width: 12px;
  height: 3px;
  border-radius: 2px;
}

.preview-nav.short {
  width: 72%;
}

.preview-main {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.preview-topbar {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
  height: 24px;
  padding: 0 8px;
  border-bottom: 1px solid transparent;
}

.preview-search {
  width: 58px;
  height: 11px;
  border: 1px solid transparent;
  border-radius: 3px;
}

.preview-cta {
  width: 14px;
  height: 11px;
  border-radius: 3px;
}

.preview-posters {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 7px;
  padding: 10px 9px;
  flex: 1;
}

.preview-poster {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.preview-thumb {
  position: relative;
  aspect-ratio: 3 / 2;
  border-radius: 4px;
  border: 1px solid transparent;
  overflow: hidden;
}

.preview-chip {
  position: absolute;
  top: 3px;
  left: 3px;
  width: 12px;
  height: 4px;
  border-radius: 2px;
}

.preview-line {
  height: 4px;
  width: 82%;
  border-radius: 2px;
  opacity: 0.72;
}

.preview-line.dim {
  width: 52%;
  opacity: 0.45;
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
  font-size: 13px;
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
  font-size: 11px;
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
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg);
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

@media (max-width: 640px) {
  .density-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
