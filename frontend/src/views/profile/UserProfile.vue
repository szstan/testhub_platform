<template>
  <div class="page-container">
    <div class="page-header"><h1 class="page-title">{{ $t('profile.title') }}</h1></div>
    <div class="card-container">
      <el-tabs v-model="activeTab">
        <el-tab-pane :label="$t('profile.basicInfo')" name="basic">
          <el-form v-if="userStore.user" ref="profileFormRef" :model="profileForm" :rules="profileRules" label-width="100px" @submit.prevent="saveProfile">
            <el-form-item :label="$t('profile.username')"><el-input :model-value="userStore.user.username" disabled /></el-form-item>
            <el-form-item :label="$t('profile.email')" prop="email"><el-input v-model="profileForm.email" maxlength="254" /></el-form-item>
            <el-form-item :label="$t('profile.name')" prop="first_name"><el-input v-model="profileForm.first_name" maxlength="150" /></el-form-item>
            <el-form-item :label="$t('profile.department')" prop="department"><el-input v-model="profileForm.department" maxlength="100" /></el-form-item>
            <el-form-item :label="$t('profile.position')" prop="position"><el-input v-model="profileForm.position" maxlength="100" /></el-form-item>
            <el-form-item><el-button type="primary" native-type="submit" :loading="savingProfile" :disabled="savingPassword">{{ $t('common.save') }}</el-button></el-form-item>
          </el-form>
        </el-tab-pane>
        <el-tab-pane :label="$t('profile.changePassword')" name="password">
          <el-form ref="passwordFormRef" :model="passwordForm" :rules="passwordRules" label-width="120px" @submit.prevent="changePassword">
            <el-form-item :label="$t('profile.currentPassword')" prop="current_password"><el-input v-model="passwordForm.current_password" type="password" autocomplete="current-password" show-password /></el-form-item>
            <el-form-item :label="$t('profile.newPassword')" prop="new_password"><el-input v-model="passwordForm.new_password" type="password" autocomplete="new-password" maxlength="128" show-password /></el-form-item>
            <el-form-item :label="$t('profile.confirmPassword')" prop="new_password_confirm"><el-input v-model="passwordForm.new_password_confirm" type="password" autocomplete="new-password" maxlength="128" show-password /></el-form-item>
            <el-form-item><el-button type="primary" native-type="submit" :loading="savingPassword" :disabled="savingProfile">{{ $t('profile.changePasswordButton') }}</el-button></el-form-item>
          </el-form>
        </el-tab-pane>
      </el-tabs>
    </div>
  </div>
</template>

<script setup>
import { reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { useUserStore } from '@/stores/user'
import api from '@/utils/api'

const userStore = useUserStore()
const router = useRouter()
const { t } = useI18n()
const activeTab = ref('basic')
const profileFormRef = ref(null)
const passwordFormRef = ref(null)
const savingProfile = ref(false)
const savingPassword = ref(false)
const profileForm = reactive({ email: '', first_name: '', department: '', position: '' })
const passwordForm = reactive({ current_password: '', new_password: '', new_password_confirm: '' })
const profileRules = { email: [{ type: 'email', message: t('profile.invalidEmail'), trigger: 'blur' }] }
const passwordRules = {
  current_password: [{ required: true, message: t('profile.passwordRequired'), trigger: 'blur' }],
  new_password: [{ required: true, min: 8, max: 128, message: t('profile.passwordLength'), trigger: 'blur' }],
  new_password_confirm: [{ validator: (_rule, value, callback) => {
    callback(!value || value !== passwordForm.new_password ? new Error(t('profile.passwordMismatch')) : undefined)
  }, trigger: 'blur' }]
}

const actorKey = () => `${userStore.user?.id ?? ''}:${userStore.getSessionGeneration?.() ?? ''}`
const clearPassword = () => Object.assign(passwordForm, { current_password: '', new_password: '', new_password_confirm: '' })
watch(() => userStore.user?.id, () => {
  for (const key of Object.keys(profileForm)) profileForm[key] = userStore.user?.[key] || ''
  clearPassword()
}, { immediate: true })

function errorText(error, fallback) {
  const data = error.response?.data
  if (data && typeof data === 'object') {
    const value = Object.values(data).flat().find(item => typeof item === 'string')
    if (value) return value
  }
  return t(fallback)
}

async function saveProfile() {
  if (!userStore.user || savingProfile.value || savingPassword.value || !profileFormRef.value) return false
  const actor = actorKey()
  savingProfile.value = true
  try { await profileFormRef.value.validate() } catch { savingProfile.value = false; return false }
  if (actor !== actorKey()) { savingProfile.value = false; return false }
  const submitted = { ...profileForm }
  try {
    const response = await api.patch('/auth/profile/', submitted)
    if (actor !== actorKey()) return false
    // The server ACK updates the account; edits typed after submission stay in
    // the separate local draft until the next explicit save.
    userStore.user = { ...userStore.user, ...response.data }
    ElMessage.success(t('profile.saveSuccess'))
    return true
  } catch (error) {
    if (actor === actorKey()) ElMessage.error(errorText(error, 'profile.saveFailed'))
    return false
  } finally { savingProfile.value = false }
}

async function changePassword() {
  if (!userStore.user || savingPassword.value || savingProfile.value || !passwordFormRef.value) return false
  const actor = actorKey()
  savingPassword.value = true
  try { await passwordFormRef.value.validate() } catch { savingPassword.value = false; return false }
  if (actor !== actorKey()) { savingPassword.value = false; return false }
  if (passwordForm.new_password !== passwordForm.new_password_confirm) {
    savingPassword.value = false
    ElMessage.warning(t('profile.passwordMismatch'))
    return false
  }
  const submitted = { ...passwordForm }
  try {
    await api.post('/auth/change-password/', submitted)
    if (actor !== actorKey()) return false
    clearPassword()
    ElMessage.success(t('profile.passwordChanged'))
    userStore.clearSession({ notify: true })
    await router.replace('/login')
    return true
  } catch (error) {
    if (actor === actorKey()) ElMessage.error(errorText(error, 'profile.passwordChangeFailed'))
    return false
  } finally { savingPassword.value = false }
}
</script>
