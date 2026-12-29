import { useState } from 'react'
import { load, save } from './store/state.ts'
import type { SortPref } from './store/types.ts'

/** 每个页面记住自己上次的排序（localStorage）。 */
export function useSortPref(page: string, fallback: SortPref) {
  const key = `sort:${page}`
  const [value, setValue] = useState<SortPref>(() => {
    const saved = load<Partial<SortPref> | null>(key, null)
    return saved && typeof saved === 'object' ? { ...fallback, ...saved } : fallback
  })
  const update = (v: SortPref) => { save(key, v); setValue(v) }
  return [value, update] as const
}
