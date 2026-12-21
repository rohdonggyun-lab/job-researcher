export type Job = {
  source: string
  id: string
  company: string
  title: string
  location: string | null
  keywords: string | null
  exp_min: number | null
  exp_max: number | null
  url: string
  posted_at: string | null
  deadline: string | null
  first_seen: string
  status: string | null
  memo: string | null
  hidden: boolean
  /** 맞은 조건과, 그 조건에서 걸린 포함 키워드 (첨부 본문에서 찾은 건 ' (첨부)'가 붙음) */
  profiles: { name: string; hits: string[] }[]
  /** 구독 Claude 가 만든 첨부 요약 (조건에 맞는 공고만) */
  summary: string | null
  /** saved: 원본을 PC 에 보관 중이라 바로 열 수 있음 */
  files: { name: string; saved: boolean }[]
  /** 첨부 본문 글자를 볼 수 있음 */
  has_text: boolean
  /** 내 정보와 비교한 지원 자격 판단 (조건에 맞는 공고만, 아직 안 했으면 null) */
  assessment: { eligibility: '가능' | '미달' | '확인 필요'; reason: string; questions: string[] } | null
}

/** '내 정보' 질문과 답. asked_by: 이 질문을 물은 진행 중 공고 제목 */
export type ProfileItem = { question: string; answer: string | null; asked_by: string[] }

export const fileUrl = (j: Job, name: string) =>
  `/api/jobs/${j.source}/${encodeURIComponent(j.id)}/files/${encodeURIComponent(name)}`
export const textUrl = (j: Job) => `/api/jobs/${j.source}/${encodeURIComponent(j.id)}/text`

export type Filter = {
  name: string
  include: string[]
  exclude: string[]
  locations: string[]
  /** 관심 기관: 기관명에 들어가면 키워드와 관계없이 통과 */
  companies?: string[]
  career_years: number | null
}

export type Config = {
  notify: { kakao: boolean }
  filter: Filter[]
  saramin: { keywords: string[] }
}

export type CollectResult = { added: number; matched_unnotified: number; errors: Record<string, string> }

export const SOURCE_NAMES: Record<string, string> = { saramin: '사람인', alio: '잡알리오', narailter: '나라일터' }

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...init })
  if (!r.ok) {
    const detail = (await r.json().catch(() => null))?.detail
    throw new Error(typeof detail === 'string' ? detail : detail ? JSON.stringify(detail) : `HTTP ${r.status}`)
  }
  return r.json()
}

export const api = {
  jobs: (includeClosed: boolean) => req<Job[]>(`/api/jobs?include_closed=${includeClosed}`),
  statuses: () => req<string[]>('/api/statuses'),
  setApplication: (j: Job, status: string | null, memo: string) =>
    req(`/api/applications/${j.source}/${encodeURIComponent(j.id)}`, {
      method: 'PUT',
      body: JSON.stringify({ status, memo }),
    }),
  setHidden: (j: Job, hidden: boolean) =>
    req(`/api/jobs/${j.source}/${encodeURIComponent(j.id)}/hidden`, {
      method: 'PUT',
      body: JSON.stringify({ hidden }),
    }),
  config: () => req<Config>('/api/config'),
  saveConfig: (c: Config) => req<Config>('/api/config', { method: 'PUT', body: JSON.stringify(c) }),
  collect: () => req<CollectResult>('/api/collect', { method: 'POST' }),
  profile: () => req<ProfileItem[]>('/api/profile'),
  answer: (question: string, answer: string) =>
    req('/api/profile', { method: 'PUT', body: JSON.stringify({ question, answer }) }),
}

/** 마감일까지 남은 날 (마감일 없으면 null) */
export function dday(deadline: string | null): number | null {
  if (!deadline) return null
  const end = new Date(deadline.slice(0, 10) + 'T00:00:00')
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  return Math.round((end.getTime() - today.getTime()) / 86400000)
}
