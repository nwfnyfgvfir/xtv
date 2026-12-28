<template>
  <span class="wordmark" aria-label="映序">
    <img src="/favicon.svg?v=2" width="36" height="36" alt="" />
    <span>映序</span>
  </span>
</template>

<style scoped>
.wordmark {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  font-size: 22px;
  font-weight: 750;
  line-height: 1;
  white-space: nowrap;
}
img { display: block }
@media (max-width: 520px) {
  .wordmark { font-size: 19px; gap: 6px }
  img { width: 32px; height: 32px }
}
@media (max-width: 359px) {
  .wordmark:not(.login-mark) span { display: none }
}
</style>