import type { Actor, MediaListItem } from '@/api/types'

type MediaArtwork = Partial<Pick<MediaListItem,
  'prefer_local_images' | 'cover_url' | 'cover_local_url' | 'thumb_url' | 'thumb_local_url' | 'backdrop_url' | 'backdrop_local_url'>>

type ImageUrl = string | null | undefined

function imagePair(localFirst: boolean | undefined, primary: ImageUrl, local: ImageUrl) {
  return localFirst ? [local, primary] : [primary, local]
}

export function actorImageCandidates(actor: Pick<Actor, 'prefer_local_images' | 'image_url' | 'image_local_url'>) {
  return imagePair(actor.prefer_local_images, actor.image_url, actor.image_local_url)
}

export function coverImageCandidates(item: MediaArtwork | null | undefined) {
  return imagePair(item?.prefer_local_images, item?.cover_url, item?.cover_local_url)
}

export function backdropImageCandidates(item: MediaArtwork | null | undefined) {
  return imagePair(item?.prefer_local_images, item?.backdrop_url, item?.backdrop_local_url)
}

export function mediaImageCandidates(item: MediaArtwork | null | undefined) {
  return [
    ...coverImageCandidates(item),
    ...imagePair(item?.prefer_local_images, item?.thumb_url, item?.thumb_local_url),
    ...backdropImageCandidates(item),
  ]
}

export function cardImageCandidates(item: MediaListItem) {
  return item.card_image_urls?.length ? item.card_image_urls : mediaImageCandidates(item)
}
