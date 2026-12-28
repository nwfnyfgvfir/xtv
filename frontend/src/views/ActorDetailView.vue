<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import AppIcon from '@/components/AppIcon.vue'
import AppPagination from '@/components/AppPagination.vue'
import MediaGrid from '@/components/MediaGrid.vue'
import SkeletonGrid from '@/components/SkeletonGrid.vue'
import CatalogSort from '@/components/CatalogSort.vue'
import ActorPortrait from '@/components/ActorPortrait.vue'
import {
  favoriteActor,
  getActor,
  listActorMedia,
  rescrapeActorImage,
  unfavoriteActor,
} from '@/api/media'
import type { Actor, MediaListItem, MediaSort } from '@/api/types'
import { getErrorMessage } from '@/utils/errors'
import { loadMediaSort, MEDIA_SORT_OPTIONS, saveMediaSort } from '@/utils/mediaSort'
import {
  DEFAULT_PAGE_SIZE,
  pageQueryPatch,
  parsePage,
  scrollListTop,
} from '@/utils/pageQuery'

const props = defineProps<{ id: string }>()
const route = useRoute()
const router = useRouter()
const actor = ref<Actor | null>(null)
const items = ref<MediaListItem[]>([])
const total = ref(0)
const page = ref(parsePage(route.query))
const sort = ref<MediaSort>(loadMediaSort())
const loading = ref(false)
const imgLoading = ref(false)
const favLoading = ref(false)
const PAGE_SIZE = DEFAULT_PAGE_SIZE

function syncPageQuery(nextPage: number) {
  page.value = nextPage
  router.replace({
    query: {
      ...route.query,
      ...pageQueryPatch(nextPage),
    },
  })
}

let request: AbortController | undefined
onBeforeUnmount(() => request?.abort())

async function load() {
  request?.abort()
  const controller = new AbortController()
  request = controller
  const id = Number(props.id)
  loading.value = true
  try {
    if (actor.value?.id !== id) {
      const details = await getActor(id)
      if (controller.signal.aborted) return
      actor.value = details
    }
    const data = await listActorMedia(id, {
      page: page.value,
      page_size: PAGE_SIZE,
      sort: sort.value,
    }, controller.signal)
    if (controller.signal.aborted) return
    items.value = data.items
    total.value = data.total
  } catch (e: unknown) {
    if (!controller.signal.aborted) ElMessage.error(getErrorMessage(e, '加载演员详情失败'))
  } finally {
    if (request === controller) loading.value = false
  }
}

function onSortChange(v: MediaSort) {
  sort.value = v
  saveMediaSort(v)
  syncPageQuery(1)
  void load()
}

function onPageChange(p: number) {
  if (p === page.value) return
  syncPageQuery(p)
  scrollListTop()
  void load()
}

async function onRescrapeImage() {
  if (!actor.value) return
  imgLoading.value = true
  try {
    actor.value = await rescrapeActorImage(actor.value.id)
    if (actor.value.id !== Number(props.id)) {
      await router.replace({ name: 'actor-detail', params: { id: actor.value.id }, query: route.query })
    }
    ElMessage.success('头像已更新')
  } catch (e: unknown) {
    ElMessage.error(getErrorMessage(e, '头像刮削失败'))
  } finally {
    imgLoading.value = false
  }
}

async function onToggleFav() {
  if (!actor.value) return
  favLoading.value = true
  try {
    actor.value = actor.value.favorited
      ? await unfavoriteActor(actor.value.id)
      : await favoriteActor(actor.value.id)
  } catch (e: unknown) {
    ElMessage.error(getErrorMessage(e, '收藏操作失败'))
  } finally {
    favLoading.value = false
  }
}

watch(
  () => props.id,
  () => {
    syncPageQuery(1)
    void load()
  },
)

watch(
  () => route.query.page,
  (v) => {
    const p = parsePage({ page: v })
    if (p !== page.value) {
      page.value = p
      void load()
    }
  },
)

onMounted(() => {
  page.value = parsePage(route.query)
  void load()
})
</script>

<template>
  <div class="page">
    <header v-if="actor" class="profile">
      <ActorPortrait :actor="actor" />
      <div class="identity">
        <h1 class="page-title">{{ actor.name }}</h1>
        <div class="actions catalog-tools">
          <el-button
            class="btn-fav"
            :class="{ on: actor.favorited }"
            :loading="favLoading"
            :aria-pressed="actor.favorited"
            @click="onToggleFav"
          >
            <AppIcon v-if="!favLoading" name="heart" :size="17" />
            {{ actor.favorited ? '已收藏' : '收藏' }}
          </el-button>
          <el-button text :loading="imgLoading" @click="onRescrapeImage">
            <AppIcon v-if="!imgLoading" name="refresh" :size="15" />重新刮削头像
          </el-button>
        </div>
      </div>
    </header>
    <div class="filmography" :aria-busy="loading">
      <h2>作品 <span v-if="actor">{{ actor.media_count ?? total }}</span></h2>
      <CatalogSort label="作品排序" :model-value="sort" :options="MEDIA_SORT_OPTIONS" @change="onSortChange" />
    </div>
    <SkeletonGrid v-if="loading && !items.length" />
    <MediaGrid v-else :items="items" />
    <AppPagination :total="total" :page="page" :page-size="PAGE_SIZE" @update:page="onPageChange" />
  </div>
</template>

<style scoped>
.profile,
.actions,
.filmography {
  display: flex;
  align-items: center;
}
.profile {
  gap: clamp(20px, 3vw, 48px);
  padding-block: 12px 38px;
  border-bottom: 1px solid var(--border-subtle);
}
.profile { --portrait-size: clamp(104px, 11vw, 160px) }
.identity {
  min-width: 0;
  overflow-wrap: anywhere;
}
.actions {
  margin-top: 24px;
  gap: 8px;
  flex-wrap: wrap;
}
.actions .btn-fav.on {
  color: var(--accent);
  background: var(--accent-soft);
  border-color: transparent;
}
.on .app-icon {
  fill: currentColor;
}
.filmography {
  justify-content: space-between;
  padding: 26px 0 18px;
}
h2 {
  font-size: 22px;
  margin: 0;
}
h2 span {
  color: var(--muted);
  font-weight: 500;
  font-size: 16px;
}
@media (max-width: 640px) {
  .profile {
    --portrait-size: clamp(70px, 17vw, 96px);
    gap: 18px;
    padding-block: 0 20px;
  }
  .actions {
    margin-top: 8px;
    gap: 4px;
  }
  .actions .el-button { padding: 0 10px; margin: 0 }
  .filmography { padding: 16px 0 }
}
@media (max-width: 380px) {
  .profile {
    flex-direction: column;
    text-align: center;
    gap: 10px;
  }
  .actions {
    justify-content: center;
  }
}
</style>
