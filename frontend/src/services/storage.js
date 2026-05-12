const RESULTS_KEY = 'evaluation_results'
const CURRENT_KEY = 'current_evaluation'

export const saveResult = (result, filename) => {
  const existing = getAllResults()
  const entry = {
    id: `${filename}_${Date.now()}`,
    filename,
    result,
    timestamp: new Date().toISOString()
  }
  existing.push(entry)
  sessionStorage.setItem(RESULTS_KEY, JSON.stringify(existing))
  sessionStorage.setItem(CURRENT_KEY, entry.id)
  return entry.id
}

export const getAllResults = () => {
  try {
    return JSON.parse(sessionStorage.getItem(RESULTS_KEY) || '[]')
  } catch {
    return []
  }
}

export const getResult = (id) => {
  const all = getAllResults()
  return all.find(e => e.id === id) || null
}

export const getCurrentResult = () => {
  const id = sessionStorage.getItem(CURRENT_KEY)
  if (!id) return null
  return getResult(id)
}

export const setCurrentResult = (id) => {
  sessionStorage.setItem(CURRENT_KEY, id)
}

export const clearResults = () => {
  sessionStorage.removeItem(RESULTS_KEY)
  sessionStorage.removeItem(CURRENT_KEY)
}

export const updateReference = (resultId, refIndex, formData) => {
  const all = getAllResults()
  const entry = all.find(e => e.id === resultId)
  if (!entry) {
    console.warn('updateReference: no entry found for id', resultId)
    return false
  }

  const ref = entry.result?.references?.[refIndex - 1]
  if (!ref) {
    console.warn('updateReference: no reference at index', refIndex - 1)
    return false
  }

  if (formData.name    !== undefined) ref.title   = formData.name
  if (formData.year    !== undefined) ref.year    = formData.year
  if (formData.doi     !== undefined) ref.doi     = formData.doi
  if (formData.journal !== undefined) ref.journal = formData.journal
  if (formData.author  !== undefined) {
    ref.authors = formData.author.split(',').map(a => a.trim()).filter(Boolean)
  }

  sessionStorage.setItem(RESULTS_KEY, JSON.stringify(all))
  return true
}