import { useMemo, useState } from 'react'
import { api, dday, fileUrl, SOURCE_NAMES, textUrl, type Job } from './api'

type Props = {
  jobs: Job[]
  statuses: string[]
  includeClosed: boolean
  setIncludeClosed: (v: boolean) => void
  onChange: () => void
}

export default function JobsTab({ jobs, statuses, includeClosed, setIncludeClosed, onChange }: Props) {
  const [q, setQ] = useState('')
  const [source, setSource] = useState('')
  const [profile, setProfile] = useState('matched') // matched | all | 조건 이름
  const [status, setStatus] = useState('')
  const [showHidden, setShowHidden] = useState(false)

  const profiles = useMemo(() => [...new Set(jobs.flatMap((j) => j.profiles.map((p) => p.name)))], [jobs])

  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase()
    return jobs.filter(
      (j) =>
        j.hidden === showHidden &&
        (!needle || `${j.title} ${j.company} ${j.location ?? ''}`.toLowerCase().includes(needle)) &&
        (!source || j.source === source) &&
        (profile === 'all' ||
          (profile === 'matched' ? j.profiles.length > 0 : j.profiles.some((p) => p.name === profile))) &&
        (!status || (status === 'none' ? !j.status : j.status === status)),
    )
  }, [jobs, q, source, profile, status, showHidden])

  async function changeStatus(j: Job, value: string) {
    await api.setApplication(j, value || null, j.memo ?? '')
    onChange()
  }

  async function toggleHidden(j: Job) {
    await api.setHidden(j, !j.hidden)
    onChange()
  }

  return (
    <section>
      <div className="toolbar">
        <input
          type="search"
          placeholder="제목·회사·지역 검색"
          aria-label="검색"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <select aria-label="출처" value={source} onChange={(e) => setSource(e.target.value)}>
          <option value="">모든 출처</option>
          {Object.entries(SOURCE_NAMES).map(([k, v]) => (
            <option key={k} value={k}>{v}</option>
          ))}
        </select>
        <select aria-label="조건" value={profile} onChange={(e) => setProfile(e.target.value)}>
          <option value="matched">조건에 맞는 공고</option>
          <option value="all">전체 공고</option>
          {profiles.map((p) => (
            <option key={p} value={p}>{p}</option>
          ))}
        </select>
        <select aria-label="지원 상태" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">모든 상태</option>
          <option value="none">상태 없음</option>
          {statuses.map((s) => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
        <label>
          <input type="checkbox" checked={includeClosed} onChange={(e) => setIncludeClosed(e.target.checked)} />
          마감 포함
        </label>
        <label>
          <input type="checkbox" checked={showHidden} onChange={(e) => setShowHidden(e.target.checked)} />
          관심없음 처리한 공고 보기
        </label>
        <span className="count">{shown.length}건</span>
      </div>

      <table>
        <thead>
          <tr>
            <th>출처</th>
            <th>회사·기관</th>
            <th>공고</th>
            <th>지역</th>
            <th>마감</th>
            <th>상태</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {shown.map((j) => (
            <tr key={`${j.source}-${j.id}`}>
              <td><span className={`badge ${j.source}`}>{SOURCE_NAMES[j.source] ?? j.source}</span></td>
              <td>{j.company}</td>
              <td>
                <a href={j.url} target="_blank" rel="noreferrer">{j.title}</a>
                <div className="tags">
                  {j.profiles.map((p) => (
                    <span key={p.name} className="tag" title="이 조건에 걸린 키워드">
                      {p.name}{p.hits.length > 0 && <b> ← {p.hits.join(', ')}</b>}
                    </span>
                  ))}
                </div>
                {j.summary && <pre className="summary">{j.summary}</pre>}
                {(j.files.length > 0 || j.has_text) && (
                  <div className="files">
                    {j.files.map((f) =>
                      f.saved ? (
                        <a key={f.name} href={fileUrl(j, f.name)} target="_blank" rel="noreferrer">{f.name}</a>
                      ) : (
                        <span key={f.name} className="muted" title="원본은 공고 페이지에서 받을 수 있어요">{f.name}</span>
                      ),
                    )}
                    {j.has_text && <a href={textUrl(j)} target="_blank" rel="noreferrer">본문 글자 보기</a>}
                  </div>
                )}
              </td>
              <td>{j.location}</td>
              <td><Deadline deadline={j.deadline} /></td>
              <td>
                <select aria-label="지원 상태 변경" value={j.status ?? ''} onChange={(e) => changeStatus(j, e.target.value)}>
                  <option value="">-</option>
                  {statuses.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              </td>
              <td>
                <button className="link" onClick={() => toggleHidden(j)}>
                  {j.hidden ? '되돌리기' : '관심없음'}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {shown.length === 0 && <p className="empty">조건에 맞는 공고가 없습니다.</p>}
    </section>
  )
}

export function Deadline({ deadline }: { deadline: string | null }) {
  const d = dday(deadline)
  if (d === null) return <span className="muted">상시</span>
  const label = d < 0 ? '마감' : d === 0 ? '오늘 마감' : `D-${d}`
  return (
    <span className={d < 0 ? 'muted' : d <= 3 ? 'urgent' : ''} title={deadline!.slice(0, 10)}>
      {label}
    </span>
  )
}
