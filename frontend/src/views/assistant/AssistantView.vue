<template>
  <div class="assistant-layout">
    <!-- 左侧侧边栏 -->
    <div class="sidebar">
      <div class="new-chat-btn-wrapper">
        <el-button type="primary" class="new-chat-btn" @click="startNewChat" :icon="Plus">
          {{ $t('assistant.newChat') }}
        </el-button>
      </div>
      
      <div class="history-list">
        <div class="history-label">{{ $t('assistant.historyChat') }}</div>
        <div class="session-scroll-area">
          <div v-if="historyLoading && !historySessions.length" class="history-state" role="status">
            {{ $t('assistant.historyLoading') }}
          </div>
          <div v-else-if="historyError && !historySessions.length" class="history-state history-error" role="alert">
            <p>{{ historyError }}</p>
            <el-button link type="primary" @click="retryHistoryLoad">{{ $t('assistant.messages.retry') }}</el-button>
          </div>
          <div v-else-if="historyEmpty" class="history-state" role="status">{{ $t('assistant.historyEmpty') }}</div>
          <div
            v-for="session in historySessionsDescending"
            :key="session.id"
            :class="['session-item', { active: currentSession?.id === session.id }]"
            @click="switchToSession(session)"
          >
            <div class="session-title-wrapper">
              <el-icon class="chat-icon"><ChatDotRound /></el-icon>
              <span class="session-title" :title="session.title">{{ session.title || $t('assistant.newChat') }}</span>
            </div>
            <div class="session-actions" @click.stop>
              <el-popconfirm :title="$t('assistant.deleteSessionConfirm')" @confirm="deleteSession(session.id)">
                <template #reference>
                  <el-icon class="delete-icon"><Delete /></el-icon>
                </template>
              </el-popconfirm>
            </div>
          </div>
          <div v-if="historyError && historySessions.length" class="history-state history-error" role="alert">
            <span>{{ historyError }}</span>
            <el-button link type="primary" @click="retryHistoryLoad">{{ $t('assistant.messages.retry') }}</el-button>
          </div>
          <el-button
            v-if="historyHasMore"
            class="load-more-history"
            :loading="historyLoading"
            :disabled="historyLoading"
            @click="loadMoreHistory">
            {{ $t(historyLoading ? 'assistant.loadingMoreHistory' : 'assistant.loadMoreHistory') }}
          </el-button>
        </div>
      </div>
      
      <div class="user-profile">
        <el-dropdown trigger="click" @command="handleCommand">
          <div class="user-info">
            <el-avatar :size="32" :icon="UserFilled" />
            <span class="username">{{ userStore.user?.username || $t('assistant.user') }}</span>
            <el-icon class="el-icon--right"><ArrowDown /></el-icon>
          </div>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="home">{{ $t('assistant.goHome') }}</el-dropdown-item>
              <el-dropdown-item command="logout" divided>{{ $t('assistant.logout') }}</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
    </div>

    <!-- 右侧主内容区 -->
    <div class="main-content">
      <!-- 场景1：新会话（居中输入框） -->
      <div v-if="isNewChatMode" class="welcome-screen">
        <div class="welcome-content">
          <div class="logo-area">
            <div class="logo-circle">
              <el-icon><Cpu /></el-icon>
            </div>
            <h1>{{ $t('assistant.title') }}</h1>
            <p>{{ $t('assistant.subtitle') }}</p>
          </div>
          
          <div class="center-input-wrapper">
            <el-input
              v-model="inputMessage"
              type="textarea"
              :rows="3"
              :placeholder="$t('assistant.inputPlaceholder')"
              class="center-input"
              resize="none"
              @keydown.enter.exact.prevent="handleEnter"
            />
            <div class="input-actions">
              <el-button 
                type="primary" 
                circle 
                :icon="Promotion" 
                :disabled="!inputMessage.trim()"
                @click="sendMessage()"
              />
            </div>
          </div>
          
          <div class="suggestion-chips">
            <div class="chip" @click="useSuggestion($t('assistant.suggestions.apiTestQuestion'))">{{ $t('assistant.suggestions.apiTest') }}</div>
            <div class="chip" @click="useSuggestion($t('assistant.suggestions.performancePlanQuestion'))">{{ $t('assistant.suggestions.performancePlan') }}</div>
            <div class="chip" @click="useSuggestion($t('assistant.suggestions.testTheoryQuestion'))">{{ $t('assistant.suggestions.testTheory') }}</div>
            <div class="chip" @click="useSuggestion($t('assistant.suggestions.automationDebugQuestion'))">{{ $t('assistant.suggestions.automationDebug') }}</div>
          </div>
        </div>
      </div>

      <!-- 场景2：对话界面 -->
      <div v-else class="chat-screen">
        <div class="chat-header">
          <span class="chat-title">{{ currentSession?.title || $t('assistant.newChat') }}</span>
          <span class="chat-time" v-if="currentSession">{{ formatDate(currentSession.updated_at) }}</span>
        </div>
        
        <div class="messages-container" ref="messagesContainer">
          <div v-if="messagesLoading" class="message-history-state" role="status">
            {{ $t('assistant.messages.loadingHistory') }}
          </div>
          <div v-else-if="messagesError" class="message-history-state history-error" role="alert">
            <span>{{ messagesError }}</span>
            <el-button link type="primary" @click="retrySessionMessages">{{ $t('assistant.messages.retry') }}</el-button>
          </div>
          <div v-else-if="messagesEmpty" class="message-history-state" role="status">
            {{ $t('assistant.messages.historyEmpty') }}
          </div>
          <div 
            v-for="(message, index) in messages" 
            :key="message.id || index"
            :class="['message-row', message.role]"
          >
            <div class="avatar">
              <el-avatar v-if="message.role === 'user'" :size="36" :icon="User" class="user-avatar" />
              <el-avatar v-else :size="36" :icon="Cpu" class="ai-avatar" />
            </div>
            <div class="message-bubble">
              <div class="message-content" v-html="formatMessageContent(message.content)"></div>
              <div class="message-status" v-if="message.isPending">
                <el-icon class="is-loading"><Loading /></el-icon> {{ $t('assistant.thinking') }}
              </div>
              <div class="message-status message-failed" v-else-if="message.delivery_status === 'failed'">
                <span>{{ message.delivery_error || $t('assistant.messages.sendFailed') }}</span>
                <el-button link type="danger" :disabled="sending" @click="retryMessage(message)">
                  {{ $t('assistant.messages.retry') }}
                </el-button>
              </div>
            </div>
          </div>
          
          <!-- 底部占位，确保滚动到底部 -->
          <div style="height: 20px;"></div>
        </div>

        <div class="chat-footer">
          <div class="input-box">
            <el-input
              v-model="inputMessage"
              type="textarea"
              :rows="1"
              :autosize="{ minRows: 1, maxRows: 5 }"
              :placeholder="$t('assistant.chatInputPlaceholder')"
              resize="none"
              @keydown.enter.exact.prevent="handleEnter"
            />
            <el-button 
              type="primary" 
              class="send-btn"
              :disabled="!inputMessage.trim() || sending"
              @click="sendMessage()"
            >
              <el-icon><Promotion /></el-icon>
            </el-button>
          </div>
          <div class="footer-tip">{{ $t('assistant.aiDisclaimer') }}</div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { useUserStore } from '@/stores/user'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Delete, ChatDotRound, User, Cpu, Promotion, Loading, UserFilled, ArrowDown } from '@element-plus/icons-vue'
import api from '@/utils/api'
import { renderSafeMarkdown } from '@/utils/safe-html'

const router = useRouter()
const userStore = useUserStore()
const { t, locale } = useI18n()

// 状态
const historySessions = ref([])
const historyLoading = ref(true)
const historyError = ref('')
const historyPage = ref(0)
const historyHasMore = ref(false)
const currentSession = ref(null)
const messages = ref([])
const messagesLoading = ref(false)
const messagesError = ref('')
const inputMessage = ref('')
const sending = ref(false)
const messagesContainer = ref(null)
let sessionSelectionGeneration = 0
let historyRequestGeneration = 0
let disposed = false

onBeforeUnmount(() => {
  disposed = true
  historyRequestGeneration += 1
  sessionSelectionGeneration += 1
})

const handleCommand = (command) => {
  if (command === 'logout') {
    handleLogout()
  } else if (command === 'home') {
    router.push('/home')
  }
}

const handleLogout = () => {
  ElMessageBox.confirm(t('assistant.logoutConfirm'), t('assistant.logoutTitle'), {
    confirmButtonText: t('assistant.confirm'),
    cancelButtonText: t('assistant.cancel'),
    type: 'warning'
  }).then(() => {
    userStore.logout()
    router.push('/login')
    ElMessage.success(t('assistant.loggedOut'))
  }).catch(() => {})
}

// 计算属性
const historySessionsDescending = computed(() => {
  return [...historySessions.value].sort((a, b) => 
    new Date(b.updated_at) - new Date(a.updated_at)
  )
})
const historyEmpty = computed(() => !historyLoading.value && !historyError.value && historySessions.value.length === 0)
const messagesEmpty = computed(() => !messagesLoading.value && !messagesError.value && messages.value.length === 0)

const isNewChatMode = computed(() => {
  // 如果没有当前会话，或者当前会话没有消息且没有ID（临时会话），则显示新会话模式
  return !currentSession.value || (!currentSession.value.id && messages.value.length === 0)
})

// 方法
const formatDate = (dateString) => {
  if (!dateString) return ''
  const date = new Date(dateString)
  const now = new Date()
  const localeCode = locale.value === 'zh-cn' ? 'zh-CN' : 'en-US'
  // 如果是今天，只显示时间
  if (date.toDateString() === now.toDateString()) {
    return date.toLocaleTimeString(localeCode, { hour: '2-digit', minute: '2-digit' })
  }
  return date.toLocaleDateString(localeCode, { month: '2-digit', day: '2-digit' })
}

const formatMessageContent = (content) => renderSafeMarkdown(content)

const scrollToBottom = () => {
  nextTick(() => {
    if (messagesContainer.value) {
      messagesContainer.value.scrollTop = messagesContainer.value.scrollHeight
    }
  })
}

// 开启新会话
const startNewChat = () => {
  sessionSelectionGeneration += 1
  currentSession.value = { title: t('assistant.newChat') } // 临时会话对象
  messages.value = []
  messagesLoading.value = false
  messagesError.value = ''
  inputMessage.value = ''
}

// 切换会话
const switchToSession = async (session, force = false) => {
  if (currentSession.value?.id === session.id && !force) return

  const selectionGeneration = ++sessionSelectionGeneration
  currentSession.value = { ...session }
  messages.value = []
  messagesLoading.value = true
  messagesError.value = ''
  try {
    const response = await api.get(`/assistant/sessions/${session.id}/messages/`)
    if (disposed || selectionGeneration !== sessionSelectionGeneration || currentSession.value?.id !== session.id) return
    const data = response.data
    const rows = Array.isArray(data) ? data : data?.results
    if (!Array.isArray(rows)) throw new Error('Invalid assistant history response')
    messages.value = rows
    scrollToBottom()
  } catch (error) {
    console.error('Load messages failed:', error)
    if (!disposed && selectionGeneration === sessionSelectionGeneration && currentSession.value?.id === session.id) {
      messagesError.value = t('assistant.messages.loadMessageFailed')
    }
  } finally {
    if (!disposed && selectionGeneration === sessionSelectionGeneration && currentSession.value?.id === session.id) {
      messagesLoading.value = false
    }
  }
}

const retrySessionMessages = () => {
  if (currentSession.value?.id) return switchToSession(currentSession.value, true)
}

// 删除会话
const deleteSession = async (sessionId) => {
  try {
    await api.delete(`/assistant/sessions/${sessionId}/`)
    if (disposed) return
    if (currentSession.value?.id === sessionId) startNewChat()
    await loadHistory()
    if (!disposed) ElMessage.success(t('assistant.messages.sessionDeleted'))
  } catch (error) {
    console.error('Delete session failed:', error)
    if (!disposed) ElMessage.error(t('assistant.messages.deleteSessionFailed'))
  }
}

// 使用建议
const useSuggestion = (text) => {
  inputMessage.value = text
  sendMessage()
}

// 处理回车发送
const handleEnter = (e) => {
  if (!e.shiftKey && !sending.value) {
    sendMessage()
  }
}

// 发送消息
const sendMessage = async (messageText) => {
  const explicitText = typeof messageText === 'string'
  const text = (explicitText ? messageText : inputMessage.value).trim()
  if (!text || sending.value || disposed) return

  const selectionGeneration = sessionSelectionGeneration
  const initiatingSession = currentSession.value
  if (!explicitText) inputMessage.value = ''
  sending.value = true

  const optimisticId = `optimistic-user-${Date.now()}-${Math.random().toString(36).slice(2)}`
  const pendingId = `optimistic-assistant-${Date.now()}-${Math.random().toString(36).slice(2)}`
  const tempUserMsg = {
    id: optimisticId,
    role: 'user',
    content: text,
    delivery_status: 'pending',
    created_at: new Date().toISOString()
  }
  const tempAiMsg = {
    id: pendingId,
    role: 'assistant',
    content: '',
    isPending: true
  }
  messages.value.push(tempUserMsg, tempAiMsg)
  scrollToBottom()

  try {
    let sessionRecord = initiatingSession
    if (!sessionRecord?.id) {
      const newSessionId = `session_${Date.now()}_${Math.random().toString(36).substring(2, 15)}`
      const title = text.length > 10 ? text.substring(0, 10) + '...' : text
      const sessionRes = await api.post('/assistant/sessions/', {
        session_id: newSessionId,
        title
      })
      if (disposed) return
      sessionRecord = sessionRes.data
      if (selectionGeneration === sessionSelectionGeneration) currentSession.value = sessionRecord
      const historyIndex = historySessions.value.findIndex(s => s.id === sessionRecord.id)
      if (historyIndex === -1) historySessions.value.unshift(sessionRecord)
      else historySessions.value[historyIndex] = sessionRecord
    }

    const response = await api.post('/assistant/chat/send_message/', {
      session_id: sessionRecord.session_id,
      message: text
    }, {
      timeout: 60000
    })
    if (disposed) return

    if (response.data.conversation_id) {
      sessionRecord.conversation_id = response.data.conversation_id
    }
    sessionRecord.updated_at = new Date().toISOString()
    const historyIndex = historySessions.value.findIndex(s => s.id === sessionRecord.id)
    if (historyIndex !== -1) {
      historySessions.value.splice(historyIndex, 1)
      historySessions.value.unshift({ ...sessionRecord })
    }

    if (selectionGeneration === sessionSelectionGeneration && currentSession.value?.id === sessionRecord.id) {
      const userIndex = messages.value.findIndex(message => message.id === optimisticId)
      const pendingIndex = messages.value.findIndex(message => message.id === pendingId)
      if (userIndex !== -1 && pendingIndex !== -1) {
        messages.value.splice(userIndex, 2, response.data.user_message, response.data.assistant_message)
      }
      currentSession.value = { ...sessionRecord }
    }
  } catch (error) {
    console.error('Send failed:', error)
    if (disposed) return
    if (selectionGeneration === sessionSelectionGeneration) {
      const pendingIndex = messages.value.findIndex(message => message.id === pendingId)
      if (pendingIndex !== -1) messages.value.splice(pendingIndex, 1)
      const userIndex = messages.value.findIndex(message => message.id === optimisticId)
      const persistedFailure = error.response?.data?.user_message
      if (userIndex !== -1 && persistedFailure) {
        messages.value.splice(userIndex, 1, persistedFailure)
      } else if (userIndex !== -1) {
        messages.value[userIndex].delivery_status = 'failed'
        messages.value[userIndex].delivery_error = error.response?.data?.error || t('assistant.messages.sendFailed')
      }
    }
    ElMessage.error(error.response?.data?.error || t('assistant.messages.sendFailed'))
  } finally {
    if (!disposed) {
      sending.value = false
      if (selectionGeneration === sessionSelectionGeneration) scrollToBottom()
    }
  }
}

const retryMessage = (message) => sendMessage(message.content)

// 加载历史
const loadHistory = async () => {
  const requestGeneration = ++historyRequestGeneration
  historyLoading.value = true
  historyError.value = ''
  historyPage.value = 0
  historyHasMore.value = false
  historySessions.value = []
  try {
    const response = await api.get('/assistant/sessions/', { params: { page: 1, page_size: 20 } })
    if (disposed || requestGeneration !== historyRequestGeneration) return
    const payload = response.data
    const rows = Array.isArray(payload) ? payload : payload?.results
    if (!Array.isArray(rows)) throw new Error('Invalid assistant session history response')
    historySessions.value = rows
    historyPage.value = 1
    historyHasMore.value = Boolean(payload?.next)
  } catch (error) {
    console.error('Load history failed:', error)
    if (!disposed && requestGeneration === historyRequestGeneration) {
      historySessions.value = []
      historyError.value = t('assistant.historyLoadFailed')
    }
  } finally {
    if (!disposed && requestGeneration === historyRequestGeneration) historyLoading.value = false
  }
}

const loadMoreHistory = async () => {
  if (disposed || historyLoading.value || !historyHasMore.value) return
  const requestGeneration = historyRequestGeneration
  const page = historyPage.value + 1
  historyLoading.value = true
  historyError.value = ''
  try {
    const response = await api.get('/assistant/sessions/', { params: { page, page_size: 20 } })
    if (disposed || requestGeneration !== historyRequestGeneration) return
    const payload = response.data
    const rows = Array.isArray(payload) ? payload : payload?.results
    if (!Array.isArray(rows)) throw new Error('Invalid assistant session history response')
    const existingIds = new Set(historySessions.value.map(session => String(session.id)))
    historySessions.value.push(...rows.filter(session => !existingIds.has(String(session.id))))
    historyPage.value = page
    historyHasMore.value = Boolean(payload?.next)
  } catch (error) {
    console.error('Load more history failed:', error)
    if (!disposed && requestGeneration === historyRequestGeneration) {
      historyError.value = t('assistant.historyLoadFailed')
    }
  } finally {
    if (!disposed && requestGeneration === historyRequestGeneration) historyLoading.value = false
  }
}

const retryHistoryLoad = () => historyPage.value > 0 ? loadMoreHistory() : loadHistory()

onMounted(() => {
  loadHistory()
  startNewChat()
})
</script>

<style scoped lang="scss">
.assistant-layout {
  display: flex;
  height: 100vh;
  background: #fff;
  overflow: hidden;
}

/* 左侧侧边栏 */
.sidebar {
  width: 260px;
  background: #001529; /* 与主布局一致的深色背景 */
  border-right: 1px solid #1f1f1f;
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
  color: rgba(255, 255, 255, 0.65);
  
  .new-chat-btn-wrapper {
    padding: 20px;
    
    .new-chat-btn {
      width: 100%;
      height: 40px;
      border-radius: 4px; /* 稍微减小圆角以匹配整体风格 */
      font-size: 14px;
      background: #1890ff;
      border-color: #1890ff;
      color: white;
      
      &:hover {
        background: #40a9ff;
        border-color: #40a9ff;
      }
    }
  }
  
  .history-list {
    flex: 1;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    
    .history-label {
      padding: 0 20px 10px;
      font-size: 12px;
      color: rgba(255, 255, 255, 0.45);
    }
    
    .session-scroll-area {
      flex: 1;
      overflow-y: auto;
      padding: 0 10px;
      
      &::-webkit-scrollbar {
        width: 4px;
      }
      &::-webkit-scrollbar-thumb {
        background: rgba(255, 255, 255, 0.2);
        border-radius: 2px;
      }
    }

    .history-state {
      padding: 14px 12px;
      color: rgba(255, 255, 255, 0.55);
      font-size: 13px;
      line-height: 1.5;

      p { margin: 0 0 4px; }
    }

    .history-error { color: #ffb3b3; }

    .load-more-history {
      width: 100%;
      margin: 8px 0 12px;
    }
    
    .session-item {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 10px 12px;
      margin-bottom: 4px;
      border-radius: 4px;
      cursor: pointer;
      transition: all 0.2s;
      color: rgba(255, 255, 255, 0.65);
      
      &:hover {
        background: rgba(255, 255, 255, 0.08);
        color: white;
        
        .session-actions {
          opacity: 1;
        }
      }
      
      &.active {
        background: #1890ff;
        color: white;
      }
      
      .session-title-wrapper {
        display: flex;
        align-items: center;
        gap: 8px;
        flex: 1;
        overflow: hidden;
        
        .chat-icon {
          font-size: 16px;
        }
        
        .session-title {
          font-size: 14px;
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }
      }
      
      .session-actions {
        opacity: 0;
        transition: opacity 0.2s;
        
        .delete-icon {
          font-size: 14px;
          color: rgba(255, 255, 255, 0.45);
          &:hover {
            color: #ff4d4f;
          }
        }
      }
    }
  }
  
  .user-profile {
    padding: 16px;
    border-top: 1px solid #1f1f1f;
    
    .user-info {
      display: flex;
      align-items: center;
      cursor: pointer;
      padding: 8px;
      border-radius: 4px;
      transition: all 0.2s;
      
      &:hover {
        background: rgba(255, 255, 255, 0.08);
      }
      
      .username {
        margin: 0 8px;
        font-size: 14px;
        color: rgba(255, 255, 255, 0.85);
        flex: 1;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      
      .el-icon {
        color: rgba(255, 255, 255, 0.45);
      }
    }
  }
}

/* 右侧主内容区 */
.main-content {
  flex: 1;
  display: flex;
  flex-direction: column;
  position: relative;
  background: #fff;
}

/* 场景1：欢迎页（新会话） */
.welcome-screen {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding-bottom: 100px;
  
  .welcome-content {
    width: 100%;
    max-width: 800px;
    padding: 0 20px;
    display: flex;
    flex-direction: column;
    align-items: center;
  }
  
  .logo-area {
    text-align: center;
    margin-bottom: 40px;
    
    .logo-circle {
      width: 80px;
      height: 80px;
      background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
      border-radius: 50%;
      display: flex;
      align-items: center;
      justify-content: center;
      margin: 0 auto 20px;
      box-shadow: 0 10px 20px rgba(102, 126, 234, 0.3);
      
      .el-icon {
        font-size: 40px;
        color: white;
      }
    }
    
    h1 {
      font-size: 28px;
      color: #303133;
      margin: 0 0 10px;
    }
    
    p {
      color: #909399;
      font-size: 16px;
      margin: 0;
    }
  }
  
  .center-input-wrapper {
    width: 100%;
    position: relative;
    margin-bottom: 30px;
    
    .center-input {
      :deep(.el-textarea__inner) {
        border-radius: 16px;
        padding: 16px 50px 16px 20px;
        font-size: 16px;
        box-shadow: 0 4px 16px rgba(0, 0, 0, 0.08);
        border: 1px solid #e4e7ed;
        transition: all 0.3s;
        
        &:focus {
          box-shadow: 0 4px 20px rgba(64, 158, 255, 0.15);
          border-color: #409eff;
        }
      }
    }
    
    .input-actions {
      position: absolute;
      right: 10px;
      bottom: 10px;
    }
  }
  
  .suggestion-chips {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    justify-content: center;
    
    .chip {
      padding: 8px 16px;
      background: #f5f7fa;
      border-radius: 20px;
      font-size: 14px;
      color: #606266;
      cursor: pointer;
      transition: all 0.2s;
      
      &:hover {
        background: #e6f1fc;
        color: #409eff;
      }
    }
  }
}

/* 场景2：对话页 */
.chat-screen {
  flex: 1;
  display: flex;
  flex-direction: column;
  height: 100%;
  
  .chat-header {
    height: 60px;
    border-bottom: 1px solid #f0f2f5;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 24px;
    flex-shrink: 0;
    
    .chat-title {
      font-size: 16px;
      font-weight: 600;
      color: #303133;
    }
    
    .chat-time {
      font-size: 12px;
      color: #909399;
    }
  }
  
  .messages-container {
    flex: 1;
    overflow-y: auto;
    padding: 24px;
    background: #fff;

    .message-history-state {
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 12px;
      min-height: 72px;
      color: #909399;
      text-align: center;
    }

    .message-history-state.history-error { color: #a8071a; }
    
    .message-row {
      display: flex;
      gap: 16px;
      margin-bottom: 24px;
      
      &.user {
        flex-direction: row-reverse;
        
        .message-bubble {
          background: #409eff;
          color: white;
          border-radius: 12px 12px 0 12px;
          
          :deep(pre) {
            background: rgba(0, 0, 0, 0.1);
          }
          
          :deep(code) {
            background: rgba(0, 0, 0, 0.1);
            color: #fff;
          }
        }
      }
      
      &.assistant {
        .message-bubble {
          background: #f5f7fa;
          color: #303133;
          border-radius: 12px 12px 12px 0;
        }
      }
      
      .avatar {
        flex-shrink: 0;
        margin-top: 2px;
        
        .user-avatar {
          background: #c0c4cc;
        }
        
        .ai-avatar {
          background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        }
      }
      
      .message-bubble {
        max-width: 70%;
        padding: 12px 16px;
        font-size: 15px;
        line-height: 1.6;
        position: relative;
        
        .message-content {
          word-wrap: break-word;
          
          :deep(p) {
            margin: 0 0 8px 0;
            &:last-child { margin: 0; }
          }
          
          :deep(pre) {
            background: #282c34;
            color: #abb2bf;
            padding: 12px;
            border-radius: 8px;
            overflow-x: auto;
            margin: 8px 0;
          }
          
          :deep(code) {
            font-family: 'Menlo', 'Monaco', 'Courier New', monospace;
            font-size: 13px;
          }
        }
        
        .message-status {
          display: flex;
          align-items: center;
          gap: 6px;
          font-size: 13px;
          color: #909399;

          &.message-failed { color: #a8071a; }
          
          .is-loading {
            animation: rotating 2s linear infinite;
          }
        }
      }
    }
  }
  
  .chat-footer {
    padding: 20px 24px;
    border-top: 1px solid #f0f2f5;
    background: #fff;
    
    .input-box {
      position: relative;
      border: 1px solid #e4e7ed;
      border-radius: 12px;
      padding: 8px;
      background: #fff;
      transition: all 0.3s;
      
      &:focus-within {
        border-color: #409eff;
        box-shadow: 0 0 0 2px rgba(64, 158, 255, 0.1);
      }
      
      :deep(.el-textarea__inner) {
        border: none;
        box-shadow: none;
        padding: 8px 50px 8px 8px;
        background: transparent;
      }
      
      .send-btn {
        position: absolute;
        right: 8px;
        bottom: 8px;
        width: 32px;
        height: 32px;
        padding: 0;
        border-radius: 8px;
      }
    }
    
    .footer-tip {
      text-align: center;
      font-size: 12px;
      color: #c0c4cc;
      margin-top: 8px;
    }
  }
}

@keyframes rotating {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}
</style>