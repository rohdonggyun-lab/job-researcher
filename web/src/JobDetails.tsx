import { fileUrl, textUrl, type Eligibility, type Job } from './api'

const LABEL: Record<Eligibility, string> = { 가능: '지원 가능', 미달: '자격 미달', '확인 필요': '확인 필요' }
const COLOR: Record<Eligibility, string> = { 가능: 'ok', 미달: 'no', '확인 필요': 'ask' }

/** 직접 추가한 공고는 주소가 없을 수 있음 */
export function JobLink({ job }: { job: Job }) {
  return job.url ? <a href={job.url} target="_blank" rel="noreferrer">{job.title}</a> : <span>{job.title}</span>
}

/** 자격 판단(모집 분야별), 요약, 필요 역량, 첨부 */
export default function JobDetails({ job: j }: { job: Job }) {
  const a = j.assessment
  return (
    <>
      {a && (
        <div className={`elig ${COLOR[a.eligibility]}`}>
          {LABEL[a.eligibility]}
          {a.reason && ` · ${a.reason}`}
          {a.questions.length > 0 && ` (내 정보 탭에서 답하면 다시 판단해요)`}
        </div>
      )}
      {a && a.tracks.length > 1 && (
        <ul className="tracks">
          {a.tracks.map((t) => (
            <li key={t.name}>
              <span className={`elig ${COLOR[t.eligibility]}`}>{LABEL[t.eligibility]}</span> {t.name}
              {t.reason && <span className="muted"> · {t.reason}</span>}
            </li>
          ))}
        </ul>
      )}
      {j.summary && <pre className="summary">{j.summary}</pre>}
      {a && (a.duties || a.requirements.length > 0) && (
        <details className="reqs">
          <summary>하는 일과 필요 역량</summary>
          {a.duties && <pre className="summary">{a.duties}</pre>}
          {(['필수', '우대', '업무'] as const).map((level) => {
            const rs = a.requirements.filter((r) => r.level === level)
            return rs.length > 0 && (
              <div key={level}>
                <b>{level}</b>{' '}
                {rs.map((r) => (
                  <span key={r.kind + r.name} className={`req ${r.have === null ? '' : r.have ? 'ok' : 'no'}`}>
                    {r.have === null ? '' : r.have ? '✓ ' : '✗ '}{r.name}
                  </span>
                ))}
              </div>
            )
          })}
        </details>
      )}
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
    </>
  )
}
