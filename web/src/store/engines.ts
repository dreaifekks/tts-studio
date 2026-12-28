import type { AudioItem, Engine, EngineInfo } from '../api/types.ts'
import { displayEngine, ENGINE_ORDER, sortEngines } from '../display.ts'
import type { State } from './types.ts'

/** /models 还没加载时用的引擎列表；加载后以 /models 的 engines[] 为准。 */
const fallbackEngines: Engine[] = [...ENGINE_ORDER]

export function engineList(s: { engineInfos: EngineInfo[] }, filter?: (e: EngineInfo) => boolean): Engine[] {
  if (!s.engineInfos.length) return fallbackEngines
  return sortEngines(s.engineInfos.filter((e) => !filter || filter(e)).map((e) => e.id as Engine))
}

/** 统一默认引擎解析：单选直接用它，多选优先 v2proplus，否则按规范顺序取第一个，兜底 v2proplus。 */
export function preferredEngine(commonModels: readonly string[], availableEngines?: readonly string[]): Engine {
  const avail = availableEngines?.length ? new Set(availableEngines) : null
  const pool = (avail ? commonModels.filter((e) => avail.has(e)) : commonModels).filter(Boolean)
  if (pool.length === 1) return pool[0] as Engine
  if (pool.length > 1) return (pool.includes('v2proplus') ? 'v2proplus' : sortEngines(pool)[0]) as Engine
  if (availableEngines?.length) return (availableEngines.includes('v2proplus') ? 'v2proplus' : sortEngines(availableEngines)[0]) as Engine
  return 'v2proplus'
}

/** 当前所有算力设备支持的引擎并集（尚未拉取设备时退回 computeEngines）。 */
export function installedComputeEngines(s: Pick<State, 'devices' | 'computeEngines'>): Set<string> {
  if (s.devices.length) return new Set(s.devices.flatMap((d) => d.engines))
  return new Set(s.computeEngines)
}

/** 支持普通训练的算力设备（本机 + 云端 GPU，不含纯 LAN worker）的引擎并集。 */
export function trainableComputeEngines(s: Pick<State, 'devices'>): Set<string> {
  return new Set(s.devices.filter((d) => d.type === 'local' || d.type === 'cloud').flatMap((d) => d.engines))
}

/** 合并 /compute 与 /models 的全部引擎并按规范顺序排列。 */
export function allKnownEngines(s: Pick<State, 'devices' | 'computeEngines' | 'engineInfos'>): string[] {
  const ids = new Set<string>([
    ...s.computeEngines,
    ...s.devices.flatMap((d) => d.engines),
    ...s.engineInfos.map((e) => e.id),
  ])
  ids.delete('train')
  ids.delete('scorer')
  return sortEngines([...ids])
}

export function engineInfoOf(s: { engineInfos: EngineInfo[] }, id: string): EngineInfo | undefined {
  return s.engineInfos.find((e) => e.id === id)
}

export function engineSupportsAuxRefs(s: { engineInfos: EngineInfo[] }, id: string): boolean {
  const info = engineInfoOf(s, id)
  if (info && typeof info.supports_aux_refs === 'boolean') return info.supports_aux_refs
  return ['v1', 'v2', 'v2pro', 'v2proplus'].includes(id)
}

export function engineSupportsSampleSteps(id: string): boolean {
  return ['v3', 'v4', 'v5turbo', 'v5dev'].includes(id)
}

export function isValidPrimaryRefDuration(sec: number): boolean {
  return Number.isFinite(sec) && sec >= 3 && sec <= 10
}

/** 下拉框里的引擎名，带「零样本」「可训练」标记。 */
export function engineLabel(s: { engineInfos: EngineInfo[] }, id: string) {
  const info = s.engineInfos.find((e) => e.id === id)
  return [displayEngine(id), info?.zero_shot && '零样本', info?.trainable && '可训练'].filter(Boolean).join(' · ')
}

export const characterName = (slug: string) => slug
export const fmt = (v: number | null | undefined, digits = 2) => (v === null || v === undefined ? '—' : v.toFixed(digits))
export const byScore = (a: AudioItem, b: AudioItem) => (b.score ?? -Infinity) - (a.score ?? -Infinity)
export const errMessage = (e: unknown) => (e instanceof Error ? e.message : String(e))
