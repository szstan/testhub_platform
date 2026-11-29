import api from '@/utils/api'

export const exportTestReport = (params = {}) => api.get('/reports/reports/export/', {
  params,
  responseType: 'blob',
})
