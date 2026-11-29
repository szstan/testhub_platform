<template>
  <div class="notification-configs-container">
    <!-- 页面说明 -->
    <div class="page-header">
      <h1 class="page-title">
        <el-icon class="title-icon">
          <Setting/>
        </el-icon>
        {{ $t('uiAutomation.notification.configs.pageTitle') }}
      </h1>
      <p class="page-description">
        {{ $t('uiAutomation.notification.configs.pageDesc') }}
      </p>
    </div>

    <!-- Tab切换 -->
    <el-alert v-if="!isAdmin" type="warning" :closable="false" show-icon>
      {{ $t('uiAutomation.notification.configs.adminOnly') }}
    </el-alert>
    <div v-else class="content-wrapper">
      <el-tabs v-model="activeTab" class="notification-tabs">

        <!-- 飞书机器人Tab -->
        <el-tab-pane :label="$t('uiAutomation.notification.configs.feishuBot')" name="feishu">
          <div class="tab-content">
            <div class="config-section">
              <el-form
                  ref="feishuFormRef"
                  :model="webhookBots.feishu"
                  label-position="top"
                  :rules="webhookRules"
                  class="config-form"
              >
                <el-row :gutter="20">
                  <el-col :span="12">
                    <el-form-item :label="$t('uiAutomation.notification.configs.botName')">
                      <el-input
                          v-model="webhookBots.feishu.name"
                          :placeholder="$t('uiAutomation.notification.configs.feishuBotNamePlaceholder')"
                      />
                    </el-form-item>
                  </el-col>
                  <el-col :span="12">
                    <el-form-item :label="$t('uiAutomation.notification.configs.enable')">
                      <el-switch v-model="webhookBots.feishu.enabled"/>
                    </el-form-item>
                  </el-col>
                  <el-col :span="24">
                    <el-form-item :label="$t('uiAutomation.notification.configs.webhookUrl')" prop="webhook_url">
                      <el-input
                          v-model="webhookBots.feishu.webhook_url"
                          :disabled="webhookBots.feishu.clear_webhook_url"
                          :placeholder="$t('uiAutomation.notification.configs.webhookReplacePlaceholder')"
                      />
                      <div class="form-item-hint">
                        {{ webhookBots.feishu.webhook_url_configured ? $t('uiAutomation.notification.configs.webhookConfigured') : $t('uiAutomation.notification.configs.webhookNotConfigured') }}
                      </div>
                      <el-checkbox v-if="webhookBots.feishu.webhook_url_configured" v-model="webhookBots.feishu.clear_webhook_url">
                        {{ $t('uiAutomation.notification.configs.clearWebhookUrl') }}
                      </el-checkbox>
                      <div class="form-item-hint">
                        {{ $t('uiAutomation.notification.configs.feishuUrlHint') }}
                      </div>
                    </el-form-item>
                  </el-col>
                  <el-col :span="24">
                    <el-form-item :label="$t('uiAutomation.notification.configs.businessType')">
                      <el-checkbox v-model="webhookBots.feishu.enable_ui_automation">{{ $t('uiAutomation.notification.configs.uiAutomationTest') }}</el-checkbox>
                      <el-checkbox v-model="webhookBots.feishu.enable_api_testing">{{ $t('uiAutomation.notification.configs.apiTest') }}</el-checkbox>
                    </el-form-item>
                  </el-col>
                </el-row>

                <div class="form-actions">
                  <el-button type="primary" @click="saveWebhookBot('feishu')">
                    {{ $t('uiAutomation.notification.configs.saveFeishuConfig') }}
                  </el-button>
                </div>
              </el-form>
            </div>
          </div>
        </el-tab-pane>

        <!-- 企业微信机器人Tab -->
        <el-tab-pane :label="$t('uiAutomation.notification.configs.wechatBot')" name="wechat">
          <div class="tab-content">
            <div class="config-section">
              <el-form
                  ref="wechatFormRef"
                  :model="webhookBots.wechat"
                  label-position="top"
                  :rules="webhookRules"
                  class="config-form"
              >
                <el-row :gutter="20">
                  <el-col :span="12">
                    <el-form-item :label="$t('uiAutomation.notification.configs.botName')">
                      <el-input
                          v-model="webhookBots.wechat.name"
                          :placeholder="$t('uiAutomation.notification.configs.wechatBotNamePlaceholder')"
                      />
                    </el-form-item>
                  </el-col>
                  <el-col :span="12">
                    <el-form-item :label="$t('uiAutomation.notification.configs.enable')">
                      <el-switch v-model="webhookBots.wechat.enabled"/>
                    </el-form-item>
                  </el-col>
                  <el-col :span="24">
                    <el-form-item :label="$t('uiAutomation.notification.configs.webhookUrl')" prop="webhook_url">
                      <el-input
                          v-model="webhookBots.wechat.webhook_url"
                          :disabled="webhookBots.wechat.clear_webhook_url"
                          :placeholder="$t('uiAutomation.notification.configs.webhookReplacePlaceholder')"
                      />
                      <div class="form-item-hint">
                        {{ webhookBots.wechat.webhook_url_configured ? $t('uiAutomation.notification.configs.webhookConfigured') : $t('uiAutomation.notification.configs.webhookNotConfigured') }}
                      </div>
                      <el-checkbox v-if="webhookBots.wechat.webhook_url_configured" v-model="webhookBots.wechat.clear_webhook_url">
                        {{ $t('uiAutomation.notification.configs.clearWebhookUrl') }}
                      </el-checkbox>
                      <div class="form-item-hint">
                        {{ $t('uiAutomation.notification.configs.wechatUrlHint') }}
                      </div>
                    </el-form-item>
                  </el-col>
                  <el-col :span="24">
                    <el-form-item :label="$t('uiAutomation.notification.configs.businessType')">
                      <el-checkbox v-model="webhookBots.wechat.enable_ui_automation">{{ $t('uiAutomation.notification.configs.uiAutomationTest') }}</el-checkbox>
                      <el-checkbox v-model="webhookBots.wechat.enable_api_testing">{{ $t('uiAutomation.notification.configs.apiTest') }}</el-checkbox>
                    </el-form-item>
                  </el-col>
                </el-row>

                <div class="form-actions">
                  <el-button type="primary" @click="saveWebhookBot('wechat')">
                    {{ $t('uiAutomation.notification.configs.saveWechatConfig') }}
                  </el-button>
                </div>
              </el-form>
            </div>
          </div>
        </el-tab-pane>

        <!-- 钉钉机器人Tab -->
        <el-tab-pane :label="$t('uiAutomation.notification.configs.dingtalkBot')" name="dingtalk">
          <div class="tab-content">
            <div class="config-section">
              <el-form
                  ref="dingtalkFormRef"
                  :model="webhookBots.dingtalk"
                  label-position="top"
                  :rules="webhookRules"
                  class="config-form"
              >
                <el-row :gutter="20">
                  <el-col :span="12">
                    <el-form-item :label="$t('uiAutomation.notification.configs.botName')">
                      <el-input
                          v-model="webhookBots.dingtalk.name"
                          :placeholder="$t('uiAutomation.notification.configs.dingtalkBotNamePlaceholder')"
                      />
                    </el-form-item>
                  </el-col>
                  <el-col :span="12">
                    <el-form-item :label="$t('uiAutomation.notification.configs.enable')">
                      <el-switch v-model="webhookBots.dingtalk.enabled"/>
                    </el-form-item>
                  </el-col>
                  <el-col :span="24">
                    <el-form-item :label="$t('uiAutomation.notification.configs.webhookUrl')" prop="webhook_url">
                      <el-input
                          v-model="webhookBots.dingtalk.webhook_url"
                          :disabled="webhookBots.dingtalk.clear_webhook_url"
                          :placeholder="$t('uiAutomation.notification.configs.webhookReplacePlaceholder')"
                      />
                      <div class="form-item-hint">
                        {{ webhookBots.dingtalk.webhook_url_configured ? $t('uiAutomation.notification.configs.webhookConfigured') : $t('uiAutomation.notification.configs.webhookNotConfigured') }}
                      </div>
                      <el-checkbox v-if="webhookBots.dingtalk.webhook_url_configured" v-model="webhookBots.dingtalk.clear_webhook_url">
                        {{ $t('uiAutomation.notification.configs.clearWebhookUrl') }}
                      </el-checkbox>
                      <div class="form-item-hint">
                        {{ $t('uiAutomation.notification.configs.dingtalkUrlHint') }}
                      </div>
                    </el-form-item>
                  </el-col>
                  <el-col :span="24">
                    <el-form-item :label="$t('uiAutomation.notification.configs.signatureSecret')" prop="secret">
                      <el-input
                          v-model="webhookBots.dingtalk.secret"
                          :disabled="webhookBots.dingtalk.clear_secret"
                          :placeholder="$t('uiAutomation.notification.configs.secretReplacePlaceholder')"
                          type="password"
                          show-password
                      />
                      <div class="form-item-hint">
                        {{ webhookBots.dingtalk.secret_configured ? $t('uiAutomation.notification.configs.secretConfigured') : $t('uiAutomation.notification.configs.secretNotConfigured') }}
                      </div>
                      <el-checkbox v-if="webhookBots.dingtalk.secret_configured" v-model="webhookBots.dingtalk.clear_secret">
                        {{ $t('uiAutomation.notification.configs.clearSecret') }}
                      </el-checkbox>
                      <div class="form-item-hint">
                        {{ $t('uiAutomation.notification.configs.signatureSecretHint') }}
                      </div>
                    </el-form-item>
                  </el-col>
                  <el-col :span="24">
                    <el-form-item :label="$t('uiAutomation.notification.configs.businessType')">
                      <el-checkbox v-model="webhookBots.dingtalk.enable_ui_automation">{{ $t('uiAutomation.notification.configs.uiAutomationTest') }}</el-checkbox>
                      <el-checkbox v-model="webhookBots.dingtalk.enable_api_testing">{{ $t('uiAutomation.notification.configs.apiTest') }}</el-checkbox>
                    </el-form-item>
                  </el-col>
                </el-row>

                <div class="form-actions">
                  <el-button type="primary" @click="saveWebhookBot('dingtalk')">
                    {{ $t('uiAutomation.notification.configs.saveDingtalkConfig') }}
                  </el-button>
                </div>
              </el-form>
            </div>
          </div>
        </el-tab-pane>
      </el-tabs>
    </div>
  </div>
</template>

<script>
import {Setting} from '@element-plus/icons-vue'
import {ref, reactive, computed, onMounted} from 'vue'
import {ElMessage} from 'element-plus'
import { useUserStore } from '@/stores/user'
import {
  getUnifiedNotificationConfigs,
  createUnifiedNotificationConfig,
  updateUnifiedNotificationConfig
} from '@/api/core.js'
import { useI18n } from 'vue-i18n'

export default {
  name: 'NotificationConfigs',
  components: {
    Setting
  },
  setup() {
    const { t } = useI18n()
    const userStore = useUserStore()
    const isAdmin = computed(() => userStore.isAdmin)

    // 数据状态
    const feishuFormRef = ref(null)
    const wechatFormRef = ref(null)
    const dingtalkFormRef = ref(null)
    const activeTab = ref('feishu')

    // Webhook机器人配置
    const webhookBots = reactive({
      feishu: {
        name: '',
        webhook_url: '',
        webhook_url_configured: false,
        clear_webhook_url: false,
        enabled: true,
        enable_ui_automation: true,
        enable_api_testing: true
      },
      wechat: {
        name: '',
        webhook_url: '',
        webhook_url_configured: false,
        clear_webhook_url: false,
        enabled: true,
        enable_ui_automation: true,
        enable_api_testing: true
      },
      dingtalk: {
        name: '',
        webhook_url: '',
        webhook_url_configured: false,
        clear_webhook_url: false,
        secret: '',
        secret_configured: false,
        clear_secret: false,
        enabled: true,
        enable_ui_automation: true,
        enable_api_testing: true
      }
    })

    const webhookRules = {
      webhook_url: [{
        trigger: 'blur',
        validator: (_rule, value, callback) => {
          const url = String(value || '').trim()
          if (!url) return callback()
          try {
            const parsed = new URL(url)
            if (parsed.protocol !== 'https:' || !parsed.hostname) throw new Error('invalid')
            callback()
          } catch {
            callback(new Error(t('uiAutomation.notification.configs.invalidHttpsWebhookUrl')))
          }
        }
      }]
    }

    // 获取config_type映射
    const getConfigType = (botType) => {
      const configTypeMap = {
        'feishu': 'webhook_feishu',
        'wechat': 'webhook_wechat',
        'dingtalk': 'webhook_dingtalk'
      }
      return configTypeMap[botType]
    }

    // 获取机器人显示名称
    const getBotDisplayName = (botType) => {
      const displayNameMap = {
        'feishu': t('uiAutomation.notification.configs.platforms.feishu'),
        'wechat': t('uiAutomation.notification.configs.platforms.wechatWork'),
        'dingtalk': t('uiAutomation.notification.configs.platforms.dingtalk')
      }
      return displayNameMap[botType] || botType
    }

    const saveWebhookBot = async (botType) => {
      if (!isAdmin.value) return false
      const formRef = botType === 'feishu' ? feishuFormRef.value :
          botType === 'wechat' ? wechatFormRef.value : dingtalkFormRef.value
      if (!formRef) return false

      try {
        await formRef.validate()
      } catch {
        return false
      }

      const botConfig = webhookBots[botType]
      const configType = getConfigType(botType)
      const botDisplayName = getBotDisplayName(botType)
      const botData = {
        name: (botConfig.name || '').trim() || `${botDisplayName}机器人`,
        enabled: botConfig.enabled,
        enable_ui_automation: botConfig.enable_ui_automation,
        enable_api_testing: botConfig.enable_api_testing
      }
      if (botConfig.clear_webhook_url) botData.webhook_url = null
      else if (botConfig.webhook_url.trim()) botData.webhook_url = botConfig.webhook_url.trim()
      if (botType === 'dingtalk') {
        if (botConfig.clear_secret) botData.secret = null
        else if (botConfig.secret) botData.secret = botConfig.secret
      }

      try {
        const response = await getUnifiedNotificationConfigs({ config_type: configType })
        const configs = Array.isArray(response.data) ? response.data : response.data.results || []
        const existingConfig = configs[0]

        if (existingConfig) {
          await updateUnifiedNotificationConfig(existingConfig.id, {
            webhook_bots: { [botType]: botData }
          })
          const successMsgKey = botType === 'feishu' ? 'feishuUpdateSuccess' :
              botType === 'wechat' ? 'wechatUpdateSuccess' : 'dingtalkUpdateSuccess'
          ElMessage.success(t(`uiAutomation.notification.configs.messages.${successMsgKey}`))
        } else {
          await createUnifiedNotificationConfig({
            name: `${botDisplayName}${t('uiAutomation.notification.configs.title')}`,
            config_type: configType,
            webhook_bots: { [botType]: botData },
            is_active: true
          })
          const successMsgKey = botType === 'feishu' ? 'feishuCreateSuccess' :
              botType === 'wechat' ? 'wechatCreateSuccess' : 'dingtalkCreateSuccess'
          ElMessage.success(t(`uiAutomation.notification.configs.messages.${successMsgKey}`))
        }

        botConfig.webhook_url = ''
        botConfig.clear_webhook_url = false
        if (botType === 'dingtalk') {
          botConfig.secret = ''
          botConfig.clear_secret = false
        }
        await fetchWebhookConfig(botType)
        return true
      } catch (error) {
        const failedMsgKey = botType === 'feishu' ? 'feishuSaveFailed' :
            botType === 'wechat' ? 'wechatSaveFailed' : 'dingtalkSaveFailed'
        if (error.response?.status === 403) {
          ElMessage.error(t('uiAutomation.notification.configs.adminOnly'))
        } else if (error.response?.status === 400) {
          ElMessage.error(t('uiAutomation.notification.configs.invalidConfig'))
        } else {
          ElMessage.error(t(`uiAutomation.notification.configs.messages.${failedMsgKey}`))
        }
        return false
      }
    }

    const fetchWebhookConfig = async (botType) => {
      if (!isAdmin.value) return
      try {
        const configType = getConfigType(botType)
        const response = await getUnifiedNotificationConfigs({ config_type: configType })
        const configs = Array.isArray(response.data) ? response.data : response.data.results || []
        const displayBot = configs[0]?.webhook_bots_display?.find(bot => bot.type === botType)
        const target = webhookBots[botType]

        target.name = displayBot?.name || ''
        target.webhook_url = ''
        target.webhook_url_configured = Boolean(displayBot?.webhook_url_configured)
        target.clear_webhook_url = false
        target.enabled = displayBot ? displayBot.enabled !== false : true
        target.enable_ui_automation = displayBot ? displayBot.enable_ui_automation !== false : true
        target.enable_api_testing = displayBot ? displayBot.enable_api_testing !== false : true
        if (botType === 'dingtalk') {
          target.secret = ''
          target.secret_configured = Boolean(displayBot?.secret_configured)
          target.clear_secret = false
        }
      } catch {
        ElMessage.error(t('uiAutomation.notification.configs.messages.getConfigFailed'))
      }
    }

    const fetchAllWebhookConfigs = async () => {
      if (!isAdmin.value) return
      for (const botType of Object.keys(webhookBots)) {
        await fetchWebhookConfig(botType)
      }
    }

    onMounted(async () => {
      if (isAdmin.value) await fetchAllWebhookConfigs()
    })

    return {
      feishuFormRef,
      wechatFormRef,
      dingtalkFormRef,
      activeTab,
      isAdmin,
      webhookBots,
      webhookRules,
      saveWebhookBot,
      fetchWebhookConfig,
      fetchAllWebhookConfigs
    }
  }
}
</script>

<style scoped>
.notification-configs-container {
  padding: 24px;
  background: #f5f7fa;
  min-height: 100vh;
}

.page-header {
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  color: white;
  padding: 32px 24px;
  border-radius: 12px;
  margin-bottom: 24px;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.1);
}

.page-title {
  font-size: 28px;
  font-weight: 600;
  margin: 0 0 12px 0;
  display: flex;
  align-items: center;
}

.title-icon {
  margin-right: 12px;
  font-size: 24px;
}

.page-description {
  font-size: 16px;
  opacity: 0.9;
  margin: 0;
}

.content-wrapper {
  background: white;
  border-radius: 12px;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.06);
  overflow: hidden;
}

.notification-tabs :deep(.el-tabs__nav-wrap) {
  background: #f8f9fa;
  border-bottom: 1px solid #e9ecef;
}

.notification-tabs :deep(.el-tabs__nav-scroll) {
  padding: 0;
}

.notification-tabs :deep(.el-tabs__nav) {
  display: flex;
  background: #f8f9fa;
}

.notification-tabs :deep(.el-tabs__item) {
  padding: 16px 32px;
  font-size: 15px;
  font-weight: 500;
  color: #6c757d;
  border: none;
  position: relative;
}

.notification-tabs :deep(.el-tabs__item:hover) {
  color: #667eea;
  background: rgba(102, 126, 234, 0.08);
}

.notification-tabs :deep(.el-tabs__item.is-active) {
  color: #667eea;
  background: white;
  border-bottom: 2px solid #667eea;
}

.notification-tabs :deep(.el-tabs__active-bar) {
  background-color: #667eea;
  height: 2px;
}

.notification-tabs :deep(.el-tabs__content) {
  padding: 0;
}

.tab-content {
  min-height: 600px;
  padding: 24px;
}

.config-section {
  padding: 20px 0;
}

.config-section h3 {
  margin: 0 0 20px 0;
  font-size: 18px;
  font-weight: 600;
  color: #333;
}

.form-item-hint {
  font-size: 12px;
  color: #999;
  margin-top: 4px;
}

.form-actions {
  margin-top: 20px;
  padding-top: 20px;
  border-top: 1px solid #eee;
  text-align: right;
}

/* 响应式设计 */
@media (max-width: 768px) {
  .notification-configs-container {
    padding: 16px;
  }

  .page-header {
    padding: 24px 16px;
  }

  .page-title {
    font-size: 24px;
  }

  .notification-tabs :deep(.el-tabs__item) {
    padding: 12px 20px;
    font-size: 14px;
  }

  .tab-content {
    padding: 16px;
  }
}
</style>
