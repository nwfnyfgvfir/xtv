import { computed, ref, watch } from 'vue'

export type ThemeId = 'dark' | 'cinema' | 'midnight' | 'sakura' | 'light' | 'paper'
export type ColorScheme = 'dark' | 'light'
export type CardDensity = 'compact' | 'comfortable' | 'spacious'

export interface ThemePreviewPalette {
  bg: string
  sidebar: string
  panel: string
  border: string
  text: string
  muted: string
  accent: string
  accentSoft: string
  card1: string
  card2: string
}

export interface ThemeDefinition {
  id: ThemeId
  name: string
  englishName: string
  badge: string
  description: string
  scheme: ColorScheme
  themeColor: string
  preview: ThemePreviewPalette
}

export interface CardDensityOption {
  id: CardDensity
  label: string
  description: string
}

export const THEMES: readonly ThemeDefinition[] = [
  {
    id: 'dark',
    name: '石墨青矿',
    englishName: 'Mineral Graphite',
    badge: '深色 · 默认',
    description: '冷峻石墨与矿石青绿点缀，克制专注海报观感',
    scheme: 'dark',
    themeColor: '#0f1416',
    preview: {
      bg: '#0f1416',
      sidebar: '#151b1e',
      panel: '#1b2226',
      border: '#2d393f',
      text: '#eff5f3',
      muted: '#98aba6',
      accent: '#6fd8b0',
      accentSoft: 'rgba(111, 216, 176, 0.16)',
      card1: '#233531',
      card2: '#1d2b31',
    },
  },
  {
    id: 'cinema',
    name: '胶片暗房',
    englishName: 'Amber Cinema',
    badge: '深色 · 放映厅',
    description: '黑曜暖棕幕布与琥珀金光，复刻私人放映室氛围',
    scheme: 'dark',
    themeColor: '#110e0c',
    preview: {
      bg: '#110e0c',
      sidebar: '#181411',
      panel: '#211b17',
      border: '#3b3129',
      text: '#f5efe6',
      muted: '#b5a694',
      accent: '#e5ad59',
      accentSoft: 'rgba(229, 173, 89, 0.17)',
      card1: '#3a2b1d',
      card2: '#2d221c',
    },
  },
  {
    id: 'midnight',
    name: '午夜靛蓝',
    englishName: 'Midnight Indigo',
    badge: '深色 · 蓝调',
    description: '子夜深靛基底与冰川钴蓝高光，利落精密质感',
    scheme: 'dark',
    themeColor: '#0b101b',
    preview: {
      bg: '#0b101b',
      sidebar: '#111827',
      panel: '#162033',
      border: '#273552',
      text: '#edf3ff',
      muted: '#93a6c8',
      accent: '#6cb2ff',
      accentSoft: 'rgba(108, 178, 255, 0.17)',
      card1: '#1c2f4d',
      card2: '#18243b',
    },
  },
  {
    id: 'sakura',
    name: '绯夜玫瑰',
    englishName: 'Velvet Crimson',
    badge: '深色 · 丝绒',
    description: '暗梅丝绒影调与柔绯玫瑰点缀，私密微醺夜色',
    scheme: 'dark',
    themeColor: '#140f13',
    preview: {
      bg: '#140f13',
      sidebar: '#1c151b',
      panel: '#251c23',
      border: '#3f303b',
      text: '#f8eff2',
      muted: '#ba9fb0',
      accent: '#f07b94',
      accentSoft: 'rgba(240, 123, 148, 0.18)',
      card1: '#3d222f',
      card2: '#2f1f2b',
    },
  },
  {
    id: 'light',
    name: '素玉晨雾',
    englishName: 'Mineral Mist',
    badge: '浅色 · 清雅',
    description: '清透矿石晨雾浅底与深翠绿韵，日间明净通透',
    scheme: 'light',
    themeColor: '#edf2ee',
    preview: {
      bg: '#edf2ee',
      sidebar: '#f5f8f5',
      panel: '#fbfdfb',
      border: '#cedcd1',
      text: '#14241c',
      muted: '#52685b',
      accent: '#1e7552',
      accentSoft: 'rgba(30, 117, 82, 0.12)',
      card1: '#d4e6db',
      card2: '#dae4df',
    },
  },
  {
    id: 'paper',
    name: '暖纸书卷',
    englishName: 'Warm Editorial',
    badge: '浅色 · 画册',
    description: '棉纸象牙白与朱砂赤陶强调，典雅杂志编排感',
    scheme: 'light',
    themeColor: '#f3ede3',
    preview: {
      bg: '#f3ede3',
      sidebar: '#faf6ee',
      panel: '#fffdf8',
      border: '#dfd4c4',
      text: '#221b17',
      muted: '#6c5f55',
      accent: '#bf4b34',
      accentSoft: 'rgba(191, 75, 52, 0.12)',
      card1: '#ecd9cb',
      card2: '#e4dfd5',
    },
  },
] as const

export const CARD_DENSITIES: readonly CardDensityOption[] = [
  { id: 'compact', label: '紧凑', description: '同屏展示更多封面' },
  { id: 'comfortable', label: '标准', description: '平衡清晰度与浏览效率' },
  { id: 'spacious', label: '宽大', description: '更大画幅，突出封面细节' },
] as const

const THEME_MAP = new Map<ThemeId, ThemeDefinition>(THEMES.map((item) => [item.id, item]))

const THEME_KEY = 'tv-theme'
const DENSITY_KEY = 'tv-density'
const LAST_DARK_KEY = 'tv-last-dark-theme'
const LAST_LIGHT_KEY = 'tv-last-light-theme'

const theme = ref<ThemeId>('dark')
const density = ref<CardDensity>('comfortable')
let bound = false

export function isThemeId(value: string | null | undefined): value is ThemeId {
  return Boolean(value && THEME_MAP.has(value as ThemeId))
}

export function isCardDensity(value: string | null | undefined): value is CardDensity {
  return value === 'compact' || value === 'comfortable' || value === 'spacious'
}

export function getThemeDefinition(id: ThemeId): ThemeDefinition {
  return THEME_MAP.get(id) ?? THEMES[0]!
}

function applyTheme(id: ThemeId) {
  const def = getThemeDefinition(id)
  const root = document.documentElement
  root.setAttribute('data-theme', def.id)
  root.setAttribute('data-scheme', def.scheme)
  root.style.colorScheme = def.scheme

  const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]')
  if (meta) meta.content = def.themeColor
}

function applyDensity(value: CardDensity) {
  document.documentElement.setAttribute('data-density', value)
}

export function useTheme() {
  if (!bound) {
    const savedTheme = localStorage.getItem(THEME_KEY)
    theme.value = isThemeId(savedTheme) ? savedTheme : 'dark'

    const savedDensity = localStorage.getItem(DENSITY_KEY)
    density.value = isCardDensity(savedDensity) ? savedDensity : 'comfortable'

    applyTheme(theme.value)
    applyDensity(density.value)

    watch(theme, (id) => {
      const def = getThemeDefinition(id)
      localStorage.setItem(THEME_KEY, def.id)
      localStorage.setItem(def.scheme === 'dark' ? LAST_DARK_KEY : LAST_LIGHT_KEY, def.id)
      applyTheme(def.id)
    })

    watch(density, (value) => {
      localStorage.setItem(DENSITY_KEY, value)
      applyDensity(value)
    })

    bound = true
  }

  const currentTheme = computed(() => getThemeDefinition(theme.value))
  const isDark = computed(() => currentTheme.value.scheme === 'dark')

  function setTheme(id: ThemeId) {
    if (isThemeId(id)) theme.value = id
  }

  function setDensity(value: CardDensity) {
    if (isCardDensity(value)) density.value = value
  }

  function toggle() {
    if (isDark.value) {
      const lastLight = localStorage.getItem(LAST_LIGHT_KEY)
      theme.value = isThemeId(lastLight) && getThemeDefinition(lastLight).scheme === 'light'
        ? lastLight
        : 'light'
    } else {
      const lastDark = localStorage.getItem(LAST_DARK_KEY)
      theme.value = isThemeId(lastDark) && getThemeDefinition(lastDark).scheme === 'dark'
        ? lastDark
        : 'dark'
    }
  }

  return {
    theme,
    currentTheme,
    isDark,
    density,
    themes: THEMES,
    densities: CARD_DENSITIES,
    setTheme,
    setDensity,
    toggle,
  }
}
