import { h, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { getErrorMessage } from './errors'

export function showUndoMessage(text: string, undo: () => Promise<void>) {
  const undoing = ref(false)
  const notice = ElMessage.success({
    duration: 10_000,
    showClose: true,
    message: () => h('span', { class: 'undo-message' }, [
      text,
      h('button', { type: 'button', disabled: undoing.value, onClick: onUndo }, '撤销'),
    ]),
  })

  async function onUndo() {
    if (undoing.value) return
    undoing.value = true
    try {
      await undo()
      notice.close()
    } catch (error) {
      ElMessage.error(getErrorMessage(error, '撤销失败'))
    } finally {
      undoing.value = false
    }
  }
}
