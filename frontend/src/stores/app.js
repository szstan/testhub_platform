import { defineStore } from 'pinia'
import { ref } from 'vue'
import i18n, { ensureLocaleMessages } from '@/locales'
import { getSafeStorage } from '@/utils/safe-storage'

const languageStorage = getSafeStorage('localStorage')

export const useAppStore = defineStore('app', () => {
  // 状态：当前语言
  const language = ref(i18n.global.locale.value)
  let languageChangeId = 0

  // 动作：切换语言
  const setLanguage = async (lang) => {
    const changeId = ++languageChangeId
    try {
      await ensureLocaleMessages(lang)
    } catch (error) {
      console.error(`Failed to load locale "${lang}"`, error)
      return false
    }
    if (changeId !== languageChangeId) return false

    language.value = lang
    // 1. 修改 i18n 实例语言
    i18n.global.locale.value = lang
    // 2. 持久化
    languageStorage.setItem('app-lang', lang)
    // 3. 设置 HTML 标签 lang 属性，利于 SEO 和浏览器识别
    document.querySelector('html')?.setAttribute('lang', lang)
    return true
  }

  return { language, setLanguage }
})
