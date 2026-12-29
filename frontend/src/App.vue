<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'
import ThemeSwitcher from '@/components/ThemeSwitcher.vue'
import { refreshTasks, startTaskPolling, stopTaskPolling, useTasks } from '@/composables/useTasks'
import { setupAuthInterceptor, useAuth } from '@/composables/useAuth'
import { logoutToLogin } from '@/router'
import HeaderSearch from '@/components/HeaderSearch.vue'
import TvMark from '@/components/TvMark.vue'

const route = useRoute()
const router = useRouter()
const { authEnabled, isAuthenticated, ready } = useAuth()
const { activeTasks, panelOpen } = useTasks()
const TaskPanel = defineAsyncComponent(() => import('@/components/TaskPanel.vue'))
// Keep the drawer mounted after first use so closing restores focus and scroll.
const panelMounted = ref(panelOpen.value)
watch(panelOpen, () => { panelMounted.value = true }, { once: true })
const navigating = ref(false)
const KEEP_ALIVE_NAMES = ['LibraryView', 'ActorsView', 'FavoritesView']
const navigation = [
  { key: 'library', label: '媒体库', path: '/', icon: 'grid' },
  { key: 'actors', label: '演员', path: '/actors', icon: 'users' },
  { key: 'favorites', label: '收藏', path: '/favorites', icon: 'heart' },
  { key: 'files', label: '文件', path: '/files', icon: 'folder' },
  { key: 'settings', label: '设置', path: '/settings', icon: 'settings' },
] as const
const active = computed(() => {
  if (route.path.startsWith('/settings') || route.path.startsWith('/duplicates')) return 'settings'
  if (route.path.startsWith('/actors')) return 'actors'
  if (route.path.startsWith('/favorites')) return 'favorites'
  if (route.name === 'files') return 'files'
  return 'library'
})
const activeIndex = computed(() => navigation.findIndex((item) => item.key === active.value))
const showChrome = computed(() => route.name !== 'login')
const scrolled = ref(window.scrollY > 12)
function onScroll() {
  scrolled.value = window.scrollY > 12
}
window.addEventListener('scroll', onScroll, { passive: true })
watch(
  [ready, isAuthenticated, showChrome],
  ([loaded, authenticated, visible]) => {
    if (loaded && authenticated && visible) startTaskPolling()
    else stopTaskPolling()
  },
  { immediate: true },
)
function reconnectTasks() {
  if (ready.value && isAuthenticated.value && showChrome.value) void refreshTasks()
}
window.addEventListener('online', reconnectTasks)
document.addEventListener('visibilitychange', reconnectTasks)
onBeforeUnmount(() => {
  window.removeEventListener('scroll', onScroll)
  stopTaskPolling()
  window.removeEventListener('online', reconnectTasks)
  document.removeEventListener('visibilitychange', reconnectTasks)
})

setupAuthInterceptor(() => {
  if (route.name !== 'login') router.push({ name: 'login', query: { redirect: route.fullPath } })
})
let progressTimer: number | undefined
router.beforeEach(() => {
  window.clearTimeout(progressTimer)
  progressTimer = window.setTimeout(() => { navigating.value = true }, 200)
})
function finishNavigation() {
  window.clearTimeout(progressTimer)
  navigating.value = false
}
router.afterEach(finishNavigation)
router.onError(finishNavigation)
</script>

<template>
  <div class="app-shell" :class="{ 'with-navigation': showChrome }">
    <div class="route-progress" :class="{ on: navigating }" aria-hidden="true">
      <div class="bar" />
    </div>
    <div class="app-content">
      <header v-if="showChrome" class="topbar" :class="{ scrolled }">
        <router-link to="/" class="brand" aria-label="映序 媒体库首页">
          <TvMark />
        </router-link>
        <nav class="desktop-nav" aria-label="主导航">
          <router-link
            v-for="item in navigation"
            :key="item.key"
            :to="item.path"
            :aria-current="active === item.key ? 'page' : undefined"
          >{{ item.label }}</router-link>
        </nav>
        <HeaderSearch />
        <div class="header-tools">
          <button
            class="icon-button task-button"
            type="button"
            aria-label="消息"
            title="消息与后台任务"
            @click="panelOpen = true"
          >
            <AppIcon name="bell" :size="19" /><span v-if="activeTasks.length" class="task-badge">{{
              activeTasks.length
            }}</span>
          </button>
          <ThemeSwitcher compact />
          <button
            v-if="authEnabled && isAuthenticated"
            class="icon-button"
            type="button"
            aria-label="退出登录"
            title="退出登录"
            @click="logoutToLogin"
          >
            <AppIcon name="logout" :size="19" />
          </button>
          <router-link v-else-if="authEnabled" to="/login" class="login-link">登录</router-link>
        </div>
      </header>
      <main id="main-content" class="main">
        <router-view v-slot="{ Component, route: current }">
          <keep-alive :include="KEEP_ALIVE_NAMES"
            ><component :is="Component" :key="current.name"
          /></keep-alive>
        </router-view>
      </main>
    </div>

    <nav
      v-if="showChrome && route.name"
      class="bottom-nav"
      :style="{ '--active-index': activeIndex, '--tab-count': navigation.length }"
      aria-label="手机主导航"
    >
      <router-link
        v-for="item in navigation"
        :key="item.key"
        :to="item.path"
        :class="{ active: active === item.key }"
        :aria-current="active === item.key ? 'page' : undefined"
      >
        <AppIcon :name="item.icon" :size="20" /><span>{{ item.label }}</span>
      </router-link>
    </nav>
    <TaskPanel v-if="showChrome && panelMounted" />
  </div>
</template>

<style scoped>
.app-shell {
  --topbar-height: 76px;
  --nav-fg: var(--text);
  --nav-muted: var(--muted);
  --nav-glass: color-mix(in srgb, var(--text) 9%, transparent);
  min-height: 100dvh;
}
.topbar {
  position: sticky;
  top: 0;
  z-index: var(--z-nav);
  display: flex;
  align-items: center;
  height: var(--topbar-height);
  padding: 0 var(--page-inset);
  gap: 12px;
  background: var(--topbar-bg);
  backdrop-filter: blur(26px) saturate(145%);
  color: var(--nav-fg);
  transition: background-color var(--dur-2), color var(--dur-2);
}
.app-content:has(.cinema-stage) .topbar:not(.scrolled) {
  --nav-fg: white;
  --nav-muted: rgb(255 255 255 / 82%);
  --nav-glass: rgb(255 255 255 / 15%);
  background: linear-gradient(to bottom, rgb(0 0 0 / 54%), transparent);
  backdrop-filter: none;
}
.brand {
  display: grid;
  align-items: center;
  min-height: 44px;
  margin-right: clamp(12px, 2vw, 36px);
  border-radius: 10px;
}
.desktop-nav,
.header-tools {
  display: flex;
  align-items: center;
  gap: 4px;
}
.desktop-nav {
  margin-right: auto;
}
.desktop-nav a {
  padding: 0 19px;
  line-height: 44px;
  border-radius: 30px;
  font-size: 15px;
  font-weight: 600;
  color: var(--nav-muted);
  transition: background-color var(--dur-2), color var(--dur-2);
}
.desktop-nav a[aria-current],
.desktop-nav a:hover,
.icon-button:hover {
  color: var(--nav-fg);
  background: var(--nav-glass);
}
.icon-button,
.header-tools :deep(.compact .theme-trigger) {
  position: relative;
  display: grid;
  flex: none;
  place-items: center;
  width: 44px;
  height: 44px;
  padding: 0;
  border: none;
  border-radius: 50%;
  background: transparent;
  color: inherit;
  cursor: pointer;
}
.header-tools :deep(.compact .theme-trigger:hover),
.header-tools :deep(.compact.open .theme-trigger) {
  background: var(--nav-glass);
}
.header-tools :deep(.theme-popover) {
  color: var(--text);
}
.header-tools :deep(.compact .trigger-dot) {
  display: none;
}
.task-badge {
  position: absolute;
  top: 1px;
  right: 0;
  min-width: 17px;
  padding: 1px 4px;
  border-radius: 10px;
  font-size: 10px;
  font-weight: 700;
  background: var(--accent);
  color: var(--on-accent);
}
.login-link {
  white-space: nowrap;
  font-size: 13px;
}
.bottom-nav {
  display: none;
}
@media (min-width: 861px) and (max-width: 1080px) {
  .desktop-nav a { padding-inline: 12px; white-space: nowrap }
  .brand { margin-right: 0 }
  .topbar { gap: 8px }
}
@media (max-width: 860px) {
  .app-shell {
    --topbar-height: 64px;
  }
  .desktop-nav {
    display: none;
  }
  .brand {
    margin-right: auto;
  }
  .with-navigation .app-content {
    padding-bottom: calc(86px + env(safe-area-inset-bottom));
  }
  :global(html:has(.with-navigation)) {
    scroll-padding-bottom: calc(86px + env(safe-area-inset-bottom));
  }
  .bottom-nav {
    position: fixed;
    bottom: calc(12px + env(safe-area-inset-bottom));
    left: 50%;
    transform: translateX(-50%);
    width: min(440px, calc(100% - 32px));
    z-index: var(--z-nav);
    display: grid;
    grid-template-columns: repeat(var(--tab-count), 1fr);
    padding: 5px;
    border: 1px solid color-mix(in srgb, var(--text) 13%, transparent);
    border-radius: 40px;
    background: var(--bottom-nav-bg);
    box-shadow: 0 6px 25px #0002, inset 0 1px 0 #ffffff19;
    -webkit-backdrop-filter: blur(24px) saturate(165%);
    backdrop-filter: blur(24px) saturate(165%);
  }
  @supports (backdrop-filter: blur(1px)) or (-webkit-backdrop-filter: blur(1px)) {
    .bottom-nav {
      background: color-mix(in srgb, var(--bottom-nav-bg) 73%, transparent);
    }
  }
  .bottom-nav::before {
    content: '';
    position: absolute;
    top: 5px;
    bottom: 5px;
    left: 5px;
    width: calc((100% - 10px) / var(--tab-count));
    transform: translateX(calc(var(--active-index) * 100%));
    border-radius: inherit;
    background: var(--text);
    box-shadow: 0 2px 8px #0002;
    transition: transform 390ms cubic-bezier(.22, .85, .25, 1.08);
    pointer-events: none;
  }
  .bottom-nav a {
    position: relative;
    border-radius: inherit;
    color: white;
    mix-blend-mode: difference;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-direction: column;
    gap: 3px;
    min-height: 50px;
    opacity: .86;
    font-size: 11px;
    font-weight: 500;
  }
  .bottom-nav a.active {
    opacity: 1;
    font-weight: 700;
  }
  .bottom-nav a .app-icon {
    transition: transform 260ms var(--ease-out), stroke-width 200ms;
  }
  .bottom-nav a:active .app-icon { transform: scale(.88) }
  .bottom-nav a.active .app-icon {
    stroke-width: 2.4;
  }
}
@media (max-width: 520px) {
  .topbar {
    gap: 6px;
  }
  .header-tools {
    gap: 0;
  }
  .topbar:has(.header-tools > :nth-child(3)) .brand :deep(.wordmark span) { display: none }
}
@media (max-height: 480px) and (orientation: landscape) {
  .app-content:has(.spotlight) .topbar:not(.scrolled) {
    --nav-fg: var(--text);
    --nav-muted: var(--muted);
    --nav-glass: color-mix(in srgb, var(--text) 9%, transparent);
    background: var(--topbar-bg);
  }
  .app-shell {
    --topbar-height: 54px;
  }
  .bottom-nav {
    bottom: calc(5px + env(safe-area-inset-bottom));
  }
  .bottom-nav a {
    flex-direction: row;
    gap: 8px;
    min-height: 44px;
    font-size: 12px;
  }
}
</style>
