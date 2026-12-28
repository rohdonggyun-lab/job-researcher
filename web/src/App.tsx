import { useCallback, useEffect, useState } from 'react'
import { api, SOURCE_NAMES, type Job, type ProfileItem } from './api'
import JobsTab from './JobsTab'
import Prep from './Prep'
import ProfileTab, { type ProfileView } from './ProfileTab'
import SkillsTab from './SkillsTab'
import ApplicationsTab from './ApplicationsTab'
import ConfigTab from './ConfigTab'
import TodayTab from './TodayTab'

const TABS = ['오늘', '공고', '필요 역량', '지원 관리', '내 정보', '조건 설정'] as const
type Tab = (typeof TABS)[number]

export default function App() {
  const [tab, setTab] = useState<Tab>('오늘')
  const [prep, setPrep] = useState<Job | null>(null) // 지원 준비 화면을 열어 둔 공고
  const [profileView, setProfileView] = useState<ProfileView>('질문과 답')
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

  function open(t: Tab, view: ProfileView = '질문과 답') {
    setPrep(null)
    setProfileView(view)
    setTab(t)
  }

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
            <button key={t} className={t === tab && !prep ? 'tab active' : 'tab'} onClick={() => open(t)}>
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
        {prep && <Prep job={prep} onClose={() => setPrep(null)} onExperience={() => open('내 정보', '경험 정리')} />}
        {/* 지원 준비를 보는 동안에도 남겨 두어 돌아왔을 때 검색·필터가 그대로 있게 */}
        <div hidden={!!prep}>
        {tab === '오늘' && (
          <TodayTab jobs={jobs ?? []} loading={jobs === null} profile={profile} onChange={reload} onPrep={setPrep} />
        )}
        {tab === '공고' && (
          <JobsTab
            jobs={jobs ?? []}
            loading={jobs === null}
            statuses={statuses}
            includeClosed={includeClosed}
            setIncludeClosed={setIncludeClosed}
            onChange={reload}
            onPrep={setPrep}
          />
        )}
        {tab === '필요 역량' && (
          <SkillsTab jobs={jobs ?? []} loading={jobs === null} includeClosed={includeClosed} setIncludeClosed={setIncludeClosed} />
        )}
        {tab === '지원 관리' && <ApplicationsTab jobs={jobs ?? []} statuses={statuses} onChange={reload} onPrep={setPrep} />}
        {tab === '내 정보' && <ProfileTab key={profileView} items={profile} onChange={reload} initial={profileView} />}
        {tab === '조건 설정' && <ConfigTab onSaved={reload} />}
        </div>
      </main>
    </div>
  )
}
