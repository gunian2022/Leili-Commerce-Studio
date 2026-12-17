import { ElMessageBox } from 'element-plus'
import { provide, inject, ref, type InjectionKey, type Ref } from 'vue'
export type Panel = 'styles' | 'templates' | 'help' | 'pool' | 'guide' | 'viewer' | null
export const uiKey: InjectionKey<Ref<Panel>> = Symbol('creationDialogs')
export function providePanel() {
  const panel = ref<Panel>(null)
  provide(uiKey, panel)
  return panel
}
export function usePanel() {
  return inject(uiKey)!
}
export async function confirmAction(text: string, title = '确认操作', ok = '确定') {
  try {
    await ElMessageBox.confirm(text, title, {
      confirmButtonText: ok,
      cancelButtonText: '取消',
      closeOnClickModal: false,
      distinguishCancelAndClose: true,
    })
    return true
  } catch {
    return false
  }
}
export async function askName(title: string, initial = '') {
  try {
    const result = await ElMessageBox.prompt('请输入名称，最多 40 个字', title, {
      inputValue: initial,
      inputValidator: (s) => !!s?.trim() && s.length <= 40,
      inputErrorMessage: '请输入 1–40 个字',
      confirmButtonText: '保存',
      cancelButtonText: '取消',
      closeOnClickModal: false,
    })
    return result.value.trim()
  } catch {
    return ''
  }
}
