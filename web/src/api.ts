export type Eligibility = '가능' | '미달' | '확인 필요'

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
  assessment: {
    eligibility: Eligibility
    reason: string
    questions: string[]
    /** 가장 가까운 관심 분야, 실제로 하는 일, 필요한 역량 (이 기능 전에 판단한 공고는 비어 있음) */
    field: string | null
    duties: string | null
    requirements: Requirement[]
    /** 한 공고의 모집 분야별 판단 (관심 분야와 관련된 것만) */
    tracks: { name: string; eligibility: Eligibility; reason: string }[]
    /** 지원할 분야의 일이 해 온 일과 가까운 정도 1~5 */
    fit: number | null
  } | null
}

export const KINDS = ['기술', '자격증', '경력', '학력', '어학'] as const
/** level 업무: 자격은 아니지만 담당 업무에 쓰인다고 나옴. have null: 내 정보로는 알 수 없음 */
export type Requirement = {
  kind: (typeof KINDS)[number]
  name: string
  level: '필수' | '우대' | '업무'
  have: boolean | null
}

/** '내 정보' 질문과 답. asked_by: 이 질문을 물은 진행 중 공고 제목 */
export type ProfileItem = { question: string; answer: string | null; asked_by: string[] }

/** 내 서류. confirmed 가 false 면 note 는 Claude 가 뽑은 초안이고, 아직 판단에 쓰지 않음 */
export type Doc = { id: number; name: string; size: number; note: string | null; confirmed: boolean; uploaded_at: string }
/** 제출서류 하나. doc: 그대로 낼 수 있는 내 서류 id */
export type PrepDoc = { name: string; note: string; kind: '작성' | '발급'; doc: number | null; done: boolean }
export const docUrl = (d: Doc) => `/api/documents/${d.id}/file`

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

export const SOURCE_NAMES: Record<string, string> = { saramin: '사람인', alio: '잡알리오', narailter: '나라일터', cleaneye: '클린아이', manual: '직접 추가' }

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...init })
  if (!r.ok) {
    const detail = (await r.json().catch(() => null))?.detail
    throw new Error(typeof detail === 'string' ? detail : detail ? JSON.stringify(detail) : `HTTP ${r.status}`)
  }
  return r.json()
}

const prepUrl = (j: Job) => `/api/jobs/${j.source}/${encodeURIComponent(j.id)}/prep`

function base64(f: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve((r.result as string).split(',')[1] ?? '')
    r.onerror = () => reject(new Error(`${f.name}을(를) 읽지 못했어요`))
    r.readAsDataURL(f)
  })
}

export const api = {
  addManual: async (text: string, url: string, files: File[]) => {
    const encoded = await Promise.all(files.map(async (f) => ({ name: f.name, data: await base64(f) })))
    return req<{ id: string }>('/api/manual', { method: 'POST', body: JSON.stringify({ text, url, files: encoded }) })
  },
  prep: (j: Job) => req<{ track: string | null; documents: PrepDoc[]; draft: string }>(prepUrl(j)),
  savePrep: (j: Job, documents: PrepDoc[], draft: string) =>
    req(prepUrl(j), { method: 'PUT', body: JSON.stringify({ documents, draft }) }),
  makeChecklist: (j: Job, track: string) =>
    req<{ documents: PrepDoc[] }>(`${prepUrl(j)}/checklist`, { method: 'POST', body: JSON.stringify({ track }) }),
  makeDraft: (j: Job, track: string) =>
    req<{ draft: string }>(`${prepUrl(j)}/draft`, { method: 'POST', body: JSON.stringify({ track }) }),
  experience: () => req<{ text: string }>('/api/experience'),
  saveExperience: (text: string) => req('/api/experience', { method: 'PUT', body: JSON.stringify({ text }) }),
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
  documents: () => req<Doc[]>('/api/documents'),
  uploadDocument: (f: File) =>
    req<{ id: number }>('/api/documents', {
      method: 'POST',
      body: f,
      headers: { 'Content-Type': 'application/octet-stream', 'X-File-Name': encodeURIComponent(f.name) },
    }),
  readDocument: (id: number) => req<{ note: string }>(`/api/documents/${id}/read`, { method: 'POST' }),
  confirmDocument: (id: number, note: string) =>
    req(`/api/documents/${id}`, { method: 'PUT', body: JSON.stringify({ note }) }),
  deleteDocument: (id: number) => req(`/api/documents/${id}`, { method: 'DELETE' }),
}

/** 마감일까지 남은 날 (마감일 없으면 null) */
export function dday(deadline: string | null): number | null {
  if (!deadline) return null
  const end = new Date(deadline.slice(0, 10) + 'T00:00:00')
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  return Math.round((end.getTime() - today.getTime()) / 86400000)
}
