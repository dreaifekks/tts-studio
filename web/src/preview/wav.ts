/**
 * Generates a minimal valid mono 16-bit PCM WAV buffer of silence.
 * Pure byte math so it works identically in browsers and Node tests.
 */
export function createSilentWavBytes(durationSec = 0.6, sampleRate = 16000): Uint8Array {
  const numSamples = Math.max(1, Math.floor(durationSec * sampleRate))
  const byteRate = sampleRate * 2
  const dataSize = numSamples * 2
  const buffer = new ArrayBuffer(44 + dataSize)
  const view = new DataView(buffer)

  const writeAscii = (offset: number, text: string) => {
    for (let i = 0; i < text.length; i += 1) view.setUint8(offset + i, text.charCodeAt(i))
  }

  writeAscii(0, 'RIFF')
  view.setUint32(4, 36 + dataSize, true)
  writeAscii(8, 'WAVE')
  writeAscii(12, 'fmt ')
  view.setUint32(16, 16, true) // PCM chunk size
  view.setUint16(20, 1, true)  // PCM format
  view.setUint16(22, 1, true)  // Mono
  view.setUint32(24, sampleRate, true)
  view.setUint32(28, byteRate, true)
  view.setUint16(32, 2, true)  // Block align
  view.setUint16(34, 16, true) // Bits per sample
  writeAscii(36, 'data')
  view.setUint32(40, dataSize, true)

  return new Uint8Array(buffer)
}

const B64_CHARS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'

function bytesToBase64(bytes: Uint8Array): string {
  if (typeof btoa === 'function') {
    let binary = ''
    for (let i = 0; i < bytes.length; i += 1) binary += String.fromCharCode(bytes[i])
    return btoa(binary)
  }
  let out = ''
  for (let i = 0; i < bytes.length; i += 3) {
    const b0 = bytes[i]
    const b1 = i + 1 < bytes.length ? bytes[i + 1] : 0
    const b2 = i + 2 < bytes.length ? bytes[i + 2] : 0
    const n = (b0 << 16) | (b1 << 8) | b2
    out += B64_CHARS[(n >> 18) & 63]
    out += B64_CHARS[(n >> 12) & 63]
    out += i + 1 < bytes.length ? B64_CHARS[(n >> 6) & 63] : '='
    out += i + 2 < bytes.length ? B64_CHARS[n & 63] : '='
  }
  return out
}

let cachedDataUrl: string | null = null

export function getSilentWavDataUrl(): string {
  if (!cachedDataUrl) {
    cachedDataUrl = `data:audio/wav;base64,${bytesToBase64(createSilentWavBytes(0.6, 16000))}`
  }
  return cachedDataUrl
}

export function createSilentWavBlob(durationSec = 0.6): Blob {
  const bytes = createSilentWavBytes(durationSec, 16000)
  return new Blob([bytes.buffer.slice(0) as ArrayBuffer], { type: 'audio/wav' })
}
