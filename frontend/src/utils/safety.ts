export function trustedShareUrl(value: string | null) {
  if (!value) return null
  try {
    const url = new URL(value)
    if (url.protocol === 'https:' && !url.port && !url.username && !url.password
      && ['douyin.com', 'iesdouyin.com'].some((host) => url.hostname === host || url.hostname.endsWith(`.${host}`))) {
      return url.href
    }
  } catch {
    return null
  }
  return null
}

export function creatorAvatarUrl(value: string | null | undefined) {
  if (!value) return undefined
  try {
    const url = new URL(value)
    const domains = ['douyinpic.com', 'bytedance.com', 'byteimg.com', 'pstatp.com', 'snssdk.com']
    if (url.protocol === 'https:' && !url.port && !url.username && !url.password
      && domains.some((domain) => url.hostname === domain || url.hostname.endsWith(`.${domain}`))) return url.href
  } catch { /* Invalid avatar URL. */ }
}

export function mediaUrl(value: string | null | undefined) {
  return value && /^\/api\/v1\/media\/[1-9]\d*(?:\/download)?$/.test(value) ? value : undefined
}

export function safeRedirect(value: string | null) {
  if (!value?.startsWith('/') || value.startsWith('//') || value.includes('\\') || Array.from(value).some((char) => char.charCodeAt(0) < 32 || char.charCodeAt(0) === 127)) return '/'
  try {
    const url = new URL(value, window.location.origin)
    if (url.origin !== window.location.origin || url.pathname.startsWith('//')) return '/'
    const pathname = decodeURIComponent(url.pathname)
    if (pathname.startsWith('//') || pathname.includes('\\') || /^\/login(?:\/|$)/i.test(pathname)) return '/'
    for (const key of url.searchParams.keys()) {
      if (/^(?:.*token|authorization|api[-_]?key|(?:access[-_]?)?key|cookie|password)$/i.test(key)) return '/'
    }
    return `${url.pathname}${url.search}${url.hash}`
  } catch {
    return '/'
  }
}

export function positiveId(value: string | null | undefined) {
  if (!value || !/^[1-9]\d*$/.test(value)) return undefined
  const number = Number(value)
  return Number.isSafeInteger(number) ? number : undefined
}

export function readPreference(key: string) {
  try { return window.localStorage.getItem(key) } catch { return null }
}

export function savePreference(key: string, value: string) {
  try { window.localStorage.setItem(key, value) } catch { /* Storage may be disabled. */ }
}

export function editing(target: EventTarget | null) {
  return target instanceof Element && Boolean(target.closest('input, textarea, select, [contenteditable]:not([contenteditable="false"])'))
}

export function enumParam<T extends string>(value: string | null, labels: Record<T, unknown>): T | undefined {
  return value !== null && Object.hasOwn(labels, value) ? value as T : undefined
}
