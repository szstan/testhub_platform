<template>
  <section class="configuration-overview">
    <h1>{{ $t('configuration.overview.title') }}</h1>
    <p>{{ $t('configuration.overview.description') }}</p>
    <el-alert
      v-if="route.query.forbidden === 'admin'"
      :title="$t('configuration.overview.adminRequired')"
      type="warning" :closable="false" show-icon
    />
    <el-alert
      v-if="!userStore.isAdmin"
      :title="$t('configuration.overview.memberGuide')"
      type="info" :closable="false" show-icon
    />
    <h2>{{ $t('configuration.overview.projectSettings') }}</h2>
    <div class="configuration-links">
      <router-link to="/api-testing/environments">{{ $t('menu.environmentManagement') }}</router-link>
      <router-link to="/ui-automation/projects">{{ $t('modules.uiAutomation') }} · {{ $t('menu.projectManagement') }}</router-link>
      <router-link to="/app-automation/projects">{{ $t('modules.appAutomation') }} · {{ $t('menu.projectManagement') }}</router-link>
      <router-link to="/configuration/ui-env">{{ $t('menu.uiEnvConfig') }}</router-link>
    </div>
    <template v-if="userStore.isAdmin">
      <h2>{{ $t('configuration.overview.systemSettings') }}</h2>
      <div class="configuration-links">
        <router-link v-for="item in systemSettings" :key="item.path" :to="item.path">{{ $t(item.label) }}</router-link>
      </div>
    </template>
  </section>
</template>

<script setup>
import { useRoute } from 'vue-router'
import { useUserStore } from '@/stores/user'

const route = useRoute()
const userStore = useUserStore()
const systemSettings = [
  { path: '/configuration/ai-model', label: 'menu.aiModelConfig' },
  { path: '/configuration/prompt-config', label: 'menu.promptConfig' },
  { path: '/configuration/generation-config', label: 'menu.generationConfig' },
  { path: '/configuration/ai-mode', label: 'menu.aiModeConfig' },
  { path: '/configuration/scheduled-task', label: 'menu.notificationConfig' },
  { path: '/configuration/dify', label: 'menu.difyConfig' },
]
</script>

<style scoped>
.configuration-overview { max-width: 1000px; margin: 0 auto; }
h1 { margin-top: 0; }
p { color: #606266; line-height: 1.6; }
h2 { margin-top: 28px; font-size: 18px; }
.el-alert { margin: 16px 0; }
.configuration-links { display: flex; flex-wrap: wrap; gap: 16px; }
.configuration-links a { color: #246bc1; padding: 12px 16px; border: 1px solid #dcdfe6; border-radius: 6px; }
.configuration-links a:focus-visible { outline: 3px solid #1677ff; outline-offset: 3px; }
</style>
