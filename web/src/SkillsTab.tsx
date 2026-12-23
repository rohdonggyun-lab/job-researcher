import { useMemo, useState } from 'react'
import { KINDS, type Job, type Requirement } from './api'

type Props = { jobs: Job[]; loading: boolean; includeClosed: boolean; setIncludeClosed: (v: boolean) => void }
type Skill = { name: string; kind: Requirement['kind']; have: boolean | null; uses: { job: Job; level: Requirement['level'] }[] }

const TOP = 10

/** 관심 분야 공고들이 요구하는 역량을 모아, 몇 곳에서 필요한지와 내가 갖췄는지를 보여줌 */
export default function SkillsTab({ jobs, loading, includeClosed, setIncludeClosed }: Props) {
  const [field, setField] = useState('')
  const [onlyEligible, setOnlyEligible] = useState(false)

  // profiles 가 비면 관심 분야가 아니라고 판단된 공고
  const read = useMemo(
    () => jobs.filter((j) => !j.hidden && j.profiles.length > 0 && (j.assessment?.requirements.length ?? 0) > 0),
    [jobs],
  )
  const fields = [...new Set(read.map((j) => j.assessment!.field).filter(Boolean))].sort()
  const shown = read.filter(
    (j) => (!field || j.assessment!.field === field) && (!onlyEligible || j.assessment!.eligibility === '가능'),
  )
  const skills = count(shown)
  const missing = skills.filter((s) => s.have === false && s.kind !== '경력' && s.kind !== '학력').slice(0, 8)

  return (
    <section className="skills">
      <div className="toolbar">
        <select aria-label="분야" value={field} onChange={(e) => setField(e.target.value)}>
          <option value="">모든 관심 분야</option>
          {fields.map((f) => <option key={f} value={f!}>{f}</option>)}
        </select>
        <label>
          <input type="checkbox" checked={onlyEligible} onChange={(e) => setOnlyEligible(e.target.checked)} />
          지원 가능한 공고만
        </label>
        <label>
          <input type="checkbox" checked={includeClosed} onChange={(e) => setIncludeClosed(e.target.checked)} />
          마감 포함
        </label>
        <span className="count">{loading ? '' : `공고 ${shown.length}건 기준`}</span>
      </div>
      {shown.length === 0 && (
        <p className="empty">{loading ? '불러오는 중…' : '아직 역량을 정리한 공고가 없습니다.'}</p>
      )}
      {missing.length > 0 && (
        <div className="card">
          <h2>준비하면 지원 폭이 넓어지는 것</h2>
          <div>{missing.map((s) => <span key={s.name} className="req no">{s.name} <b>{s.uses.length}곳</b></span>)}</div>
        </div>
      )}
      {KINDS.map((k) => <Group key={k} kind={k} skills={skills.filter((s) => s.kind === k)} total={shown.length} />)}
    </section>
  )
}

function count(jobs: Job[]): Skill[] {
  const map = new Map<string, Skill & { yes: number; no: number }>()
  for (const job of jobs) {
    const seen = new Set<string>()
    for (const r of job.assessment!.requirements) {
      const key = `${r.kind} ${r.name.toLowerCase().replace(/\s/g, '')}`
      if (seen.has(key)) continue
      seen.add(key)
      const s = map.get(key) ?? { name: r.name, kind: r.kind, have: null, uses: [], yes: 0, no: 0 }
      s.uses.push({ job, level: r.level })
      if (r.have === true) s.yes++
      if (r.have === false) s.no++
      map.set(key, s)
    }
  }
  return [...map.values()]
    .map((s) => ({ ...s, have: s.yes + s.no === 0 ? null : s.yes >= s.no })) // 공고마다 판단이 갈리면 많은 쪽
    .sort((a, b) => b.uses.length - a.uses.length || a.name.localeCompare(b.name, 'ko'))
}

function Group({ kind, skills, total }: { kind: string; skills: Skill[]; total: number }) {
  const [all, setAll] = useState(false)
  if (skills.length === 0) return null
  return (
    <>
      <h2>{kind} <small className="muted">{skills.length}가지</small></h2>
      <table>
        <thead>
          <tr><th>역량</th><th>필요한 공고</th><th>필수 · 우대 · 업무</th><th>나</th></tr>
        </thead>
        <tbody>
          {(all ? skills : skills.slice(0, TOP)).map((s) => {
            const n = (l: Requirement['level']) => s.uses.filter((u) => u.level === l).length
            return (
              <tr key={s.name}>
                <td>
                  <details>
                    <summary>{s.name}</summary>
                    <ul>
                      {s.uses.map(({ job, level }) => (
                        <li key={`${job.source}-${job.id}`}>
                          <span className="muted">[{level}]</span> {job.company} ·{' '}
                          <a href={job.url} target="_blank" rel="noreferrer">{job.title}</a>
                        </li>
                      ))}
                    </ul>
                  </details>
                </td>
                <td>{s.uses.length}곳 <span className="muted">({Math.round((s.uses.length / total) * 100)}%)</span></td>
                <td>{n('필수')} · {n('우대')} · {n('업무')}</td>
                <td>
                  <span className={s.have === null ? 'muted' : `elig ${s.have ? 'ok' : 'no'}`}>
                    {s.have === null ? '모름' : s.have ? '갖춤' : '없음'}
                  </span>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      {skills.length > TOP && (
        <button className="link" onClick={() => setAll(!all)}>{all ? '접기' : `${skills.length - TOP}가지 더 보기`}</button>
      )}
    </>
  )
}
