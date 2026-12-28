import { api, dday, SOURCE_NAMES, type Job, type ProfileItem } from './api'
import JobDetails, { JobLink } from './JobDetails'
import { Deadline } from './JobsTab'
import { Row } from './ProfileTab'

type Props = { jobs: Job[]; loading: boolean; profile: ProfileItem[]; onChange: () => void; onPrep: (j: Job) => void }

const TOP = 5
const NEAR = /서울|경기|인천|전국/

/** 해 온 일과 가까운 정도(1~5)가 먼저, 수도권은 반 단계 위로, 같으면 마감이 가까운 순서 */
const score = (j: Job) => (j.assessment!.fit ?? 3) + (NEAR.test(j.location ?? '') ? 0.5 : 0)
const daysLeft = (j: Job) => dday(j.deadline) ?? Infinity

/** 지금 지원할 수 있는 공고 중 먼저 볼 것과, 답하면 판단이 풀리는 질문 */
export default function TodayTab({ jobs, loading, profile, onChange, onPrep }: Props) {
  const ready = jobs
    .filter((j) => !j.hidden && j.profiles.length > 0 && j.assessment?.eligibility === '가능'
      && (!j.status || j.status === '관심') && daysLeft(j) >= 0)
    .sort((a, b) => score(b) - score(a) || (daysLeft(a) < daysLeft(b) ? -1 : daysLeft(a) > daysLeft(b) ? 1 : 0))
  const questions = profile
    .filter((p) => !p.answer && p.asked_by.length > 0)
    .sort((a, b) => b.asked_by.length - a.asked_by.length)
    .slice(0, 3)

  async function act(change: Promise<unknown>) {
    await change
    onChange()
  }

  return (
    <section className="today">
      <h2>오늘 볼 공고 {ready.length > 0 && <small className="muted">지원 가능한 {ready.length}건 중 {Math.min(TOP, ready.length)}건</small>}</h2>
      <p className="muted">해 온 일과 가까운 순서예요. 수도권 공고를 조금 위에 두고, 비슷하면 마감이 가까운 공고를 먼저 보여줘요.</p>
      {ready.length === 0 && <p className="empty">{loading ? '불러오는 중…' : '지금 지원할 수 있는 새 공고가 없어요.'}</p>}
      {ready.slice(0, TOP).map((j) => (
        <article key={`${j.source}-${j.id}`} className="card">
          <div className="card-head">
            <span>
              <span className={`badge ${j.source}`}>{SOURCE_NAMES[j.source] ?? j.source}</span> {j.company}
              {j.location && <span className="muted"> · {j.location}</span>}
            </span>
            <Deadline deadline={j.deadline} />
          </div>
          <JobLink job={j} />
          {j.assessment!.fit && <Fit value={j.assessment!.fit} />}
          <JobDetails job={j} />
          <div>
            <button className="primary" onClick={() => onPrep(j)}>지원 준비</button>{' '}
            <button onClick={() => act(api.setApplication(j, '지원함', j.memo ?? ''))}>지원했어요</button>{' '}
            <button className="link" onClick={() => act(api.setHidden(j, true))}>관심없음</button>
          </div>
        </article>
      ))}
      {questions.length > 0 && (
        <>
          <h2>답하면 판단이 풀리는 질문</h2>
          {questions.map((q) => (
            <div key={q.question}>
              <b className="elig ask">답하면 공고 {q.asked_by.length}건을 다시 판단해요</b>
              <Row item={q} onChange={onChange} />
            </div>
          ))}
        </>
      )}
    </section>
  )
}

const FIT = ['', '해 본 적 없는 일', '조금 겹치는 일', '일부 겹치는 일', '비슷한 일', '거의 같은 일']
function Fit({ value }: { value: number }) {
  return <span className="fit" title={`해 온 일과 가까운 정도 ${value}/5`}>{'●'.repeat(value)}{'○'.repeat(5 - value)} 해 온 일과 {FIT[value]}</span>
}
