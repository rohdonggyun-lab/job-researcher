import { useCallback, useEffect, useState } from 'react'
import { api, SOURCE_NAMES, type Job, type ProfileItem } from './api'
import JobsTab from './JobsTab'
import ProfileTab from './ProfileTab'
import SkillsTab from './SkillsTab'
import ApplicationsTab from './ApplicationsTab'
import ConfigTab from './ConfigTab'

const TABS = ['공고', '필요 역량', '지원 관리', '내 정보', '조건 설정'] as const
type Tab = (typeof TABS)[number]

export default function App() {
  const [tab, setTab] = useState<Tab>('공고')
  const [jobs, setJobs] = useState<Job[] | null>(null) // null = 처음 불러오는 중
  const [statuses, setStatuses] = useState<string[]>([])
  const [includeClosed, setIncludeClosed] = useState(false)
  const [collecting, setCollecting] = useState(false)
  const [message, setMessage] = useState('')

  const [profile, setProfile] = useState<ProfileItem[]>([])

  const reload = useCallback(() => {
    api.jobs(includeClosed).then(setJobs).catch((e) => setMessage(`불러오기 실패: ${e.message}`))
    api.profile().then(setProfile).catch((e) => setMessage(`불러오기 실패: ${e.message}`))
  }, [includeClosed])
  const unanswered = profile.filter((p) => !p.answer).length

  useEffect(reload, [reload])
  useEffect(() => {
    api.statuses().then(setStatuses)
  }, [])

  async function runCollect() {
    setCollecting(true)
    setMessage('수집 중…')
    try {
      const r = await api.collect()
      const errors = Object.entries(r.errors).map(([s, e]) => `${SOURCE_NAMES[s] ?? s}: ${e}`)
      setMessage(`새 공고 ${r.added}건 저장` + (errors.length ? ` · 실패 ${errors.join(' / ')}` : ''))
      reload()
    } catch (e) {
      setMessage(`수집 실패: ${(e as Error).message}`)
    } finally {
      setCollecting(false)
    }
  }

  return (
    <div className="app">
      <header>
        <h1>job-researcher</h1>
        <nav>
          {TABS.map((t) => (
            <button key={t} className={t === tab ? 'tab active' : 'tab'} onClick={() => setTab(t)}>
              {t}
              {t === '내 정보' && unanswered > 0 && <span className="pill" title="답할 질문">{unanswered}</span>}
            </button>
          ))}
        </nav>
        <div className="collect">
          <span className="message" role="status">{message}</span>
          <button onClick={runCollect} disabled={collecting}>
            {collecting ? '수집 중…' : '지금 수집'}
          </button>
        </div>
      </header>
      <main>
        {tab === '공고' && (
          <JobsTab
            jobs={jobs ?? []}
            loading={jobs === null}
            statuses={statuses}
            includeClosed={includeClosed}
            setIncludeClosed={setIncludeClosed}
            onChange={reload}
          />
        )}
        {tab === '필요 역량' && (
          <SkillsTab jobs={jobs ?? []} loading={jobs === null} includeClosed={includeClosed} setIncludeClosed={setIncludeClosed} />
        )}
        {tab === '지원 관리' && <ApplicationsTab jobs={jobs ?? []} statuses={statuses} onChange={reload} />}
        {tab === '내 정보' && <ProfileTab items={profile} onChange={reload} />}
        {tab === '조건 설정' && <ConfigTab onSaved={reload} />}
      </main>
    </div>
  )
}
