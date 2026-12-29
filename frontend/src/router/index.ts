import { createRouter, createWebHistory } from 'vue-router'
import { ensureAuthReady, useAuth } from '@/composables/useAuth'
import { hasPendingListAnchor } from '@/utils/listScrollAnchor'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      name: 'library',
      component: () => import('@/views/LibraryView.vue'),
      meta: { keepAlive: true },
    },
    {
      path: '/media/:id',
      name: 'detail',
      component: () => import('@/views/DetailView.vue'),
      props: true,
    },
    {
      path: '/actors',
      name: 'actors',
      component: () => import('@/views/ActorsView.vue'),
      meta: { keepAlive: true },
    },
    {
      path: '/actors/:id',
      name: 'actor-detail',
      component: () => import('@/views/ActorDetailView.vue'),
      props: true,
    },
    {
      path: '/favorites',
      name: 'favorites',
      component: () => import('@/views/FavoritesView.vue'),
      meta: { keepAlive: true },
    },
    {
      path: '/files',
      name: 'files',
      component: () => import('@/views/FilesView.vue'),
    },
    {
      path: '/settings',
      name: 'settings',
      component: () => import('@/views/SettingsView.vue'),
    },
    {
      path: '/duplicates',
      name: 'duplicates',
      component: () => import('@/views/DuplicatesView.vue'),
    },
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
    },
  ],
  scrollBehavior(to, from, saved) {
    // Leaving detail → list: let listScrollAnchor own scroll (id-based).
    const returningFromDetail =
      from.name === 'detail' || from.name === 'actor-detail'
    if (returningFromDetail && hasPendingListAnchor()) return false
    if (saved) return saved
    if (to.name === 'files' && to.query.path !== from.query.path) return { top: 0 }
    if (to.hash) return { el: to.hash }
    if (to.path !== from.path || to.query.q !== from.query.q) return { top: 0 }
    return undefined
  },
})

export function safeRedirectPath(raw: unknown): string {
  if (typeof raw !== 'string') return '/'
  const trimmed = raw.trim()
  if (!trimmed.startsWith('/') || trimmed.startsWith('//') || trimmed.startsWith('/\\')) {
    return '/'
  }
  return trimmed
}

let loggingOut = false

export async function logoutToLogin() {
  if (loggingOut) return
  loggingOut = true
  try {
    const failure = await router.push({ name: 'login' })
    if (!failure && router.currentRoute.value.name === 'login') useAuth().logout()
  } finally {
    loggingOut = false
  }
}

router.beforeEach(async (to) => {
  await ensureAuthReady()
  const { authEnabled, isAuthenticated } = useAuth()
  if (authEnabled.value && !isAuthenticated.value && to.name !== 'login') {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
  if (to.name === 'login' && authEnabled.value && isAuthenticated.value) {
    if (loggingOut && !to.query.redirect) return true
    return safeRedirectPath(to.query.redirect)
  }
  return true
})

export default router
