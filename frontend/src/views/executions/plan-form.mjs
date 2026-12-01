export const filterVersionsForProjects = (versions, projectIds) => {
  const selectedIds = [...new Set((projectIds || []).map(id => String(id)))]
  if (!selectedIds.length) return []

  return (versions || []).filter(version => {
    const coveredIds = new Set((version.projects || []).map(project => String(project?.id ?? project)))
    return selectedIds.every(projectId => coveredIds.has(projectId))
  })
}

export const retainCoveredVersion = (versionId, versions, projectIds) => {
  if (versionId === null || versionId === undefined || versionId === '') return null
  const validIds = new Set(filterVersionsForProjects(versions, projectIds).map(version => String(version.id)))
  return validIds.has(String(versionId)) ? versionId : null
}

export const selectSuiteCaseIds = (suite, availableCaseIds) => {
  const rows = suite?.suite_cases || []
  const ids = rows.length
    ? rows.map(row => row.testcase?.id ?? row.testcase_id)
    : (suite?.testcases || []).map(testcase => testcase.id)
  const available = new Set((availableCaseIds || []).map(id => Number(id)))
  return [...new Set(ids.map(Number).filter(id => Number.isSafeInteger(id) && id > 0))]
    .filter(id => available.has(id))
}

export const createPlanEditRequestGate = () => {
  let sequence = 0
  let requestedId = null
  let context = null

  return {
    begin(id, requestContext) {
      sequence += 1
      requestedId = String(id)
      context = requestContext
      return { sequence, requestedId, context }
    },
    isCurrent(request, currentId, currentContext) {
      return Boolean(request) && request.sequence === sequence &&
        request.requestedId === requestedId &&
        request.requestedId === String(currentId) &&
        request.context === context && request.context === currentContext
    },
    invalidate() {
      sequence += 1
      requestedId = null
      context = null
    },
  }
}
