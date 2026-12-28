import { useState } from 'react'
import { api, SOURCE_NAMES, type Job } from './api'
import { JobLink } from './JobDetails'
import { Deadline } from './JobsTab'

type Props = { jobs: Job[]; statuses: string[]; onChange: () => void; onPrep: (j: Job) => void }

export default function ApplicationsTab({ jobs, statuses, onChange, onPrep }: Props) {
  const tracked = jobs.filter((j) => j.status)
  if (!tracked.length) return <p className="empty">공고 탭에서 상태를 지정하면 여기에 모입니다.</p>
  return (
    <div className="board">
      {statuses.map((s) => {
        const col = tracked.filter((j) => j.status === s)
        return (
          <section key={s} className="column">
            <h2>{s} <span className="count">{col.length}</span></h2>
            {col.map((j) => <Card key={`${j.source}-${j.id}`} job={j} statuses={statuses} onChange={onChange} onPrep={onPrep} />)}
          </section>
        )
      })}
    </div>
  )
}

function Card({ job, statuses, onChange, onPrep }: { job: Job } & Omit<Props, 'jobs'>) {
  const [memo, setMemo] = useState(job.memo ?? '')
  const [saved, setSaved] = useState(true)

  async function save(status: string | null, nextMemo: string) {
    await api.setApplication(job, status, nextMemo)
    setSaved(true)
    onChange()
  }

  return (
    <article className="card">
      <div className="card-head">
        <span className={`badge ${job.source}`}>{SOURCE_NAMES[job.source] ?? job.source}</span>
        <Deadline deadline={job.deadline} />
      </div>
      <JobLink job={job} />
      <div className="muted">{job.company}</div>
      <select aria-label="지원 상태 변경" value={job.status ?? ''} onChange={(e) => save(e.target.value || null, memo)}>
        <option value="">관리 안 함</option>
        {statuses.map((s) => <option key={s} value={s}>{s}</option>)}
      </select>
      <textarea
        aria-label="메모"
        placeholder="메모 (면접 일정, 준비할 것 …)"
        value={memo}
        onChange={(e) => { setMemo(e.target.value); setSaved(false) }}
        onBlur={() => !saved && save(job.status, memo)}
      />
      <button onClick={() => onPrep(job)}>지원 준비</button>
    </article>
  )
}
