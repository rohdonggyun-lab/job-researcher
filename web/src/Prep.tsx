import { useEffect, useState } from 'react'
import { api, docUrl, type Doc, type Job, type PrepDoc } from './api'
import { JobLink } from './JobDetails'
import { Deadline } from './JobsTab'

/** 공고 하나의 지원 준비: 제출서류 점검과 자기소개서 초안 */
export default function Prep({ job, onClose, onExperience }: { job: Job; onClose: () => void; onExperience: () => void }) {
  const tracks = job.assessment?.tracks ?? []
  const [track, setTrack] = useState(tracks.find((t) => t.eligibility === '가능')?.name ?? tracks[0]?.name ?? '')
  const [documents, setDocuments] = useState<PrepDoc[]>([])
  const [draft, setDraft] = useState('')
  const [saved, setSaved] = useState('')
  const [mine, setMine] = useState<Doc[]>([])
  const [hasExperience, setHasExperience] = useState(true)
  const [loaded, setLoaded] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    Promise.all([api.prep(job), api.documents(), api.experience()])
      .then(([p, docs, ex]) => {
        if (p.track) setTrack(p.track)
        setDocuments(p.documents)
        setDraft(p.draft)
        setSaved(p.draft)
        setMine(docs)
        setHasExperience(!!ex.text)
        setLoaded(true)
      })
      .catch((e) => setError(`불러오기 실패: ${e.message}`))
  }, [job.source, job.id]) // eslint-disable-line react-hooks/exhaustive-deps

  async function run(label: string, action: () => Promise<void>) {
    setBusy(label)
    setError('')
    try {
      await action()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy('')
    }
  }
  /** 체크하거나 초안 칸을 벗어나면 바로 저장. 둘을 늘 함께 보내 서로 덮어쓰지 않게 */
  async function save(docs: PrepDoc[]) {
    setError('')
    setDocuments(docs)
    try {
      await api.savePrep(job, docs, draft)
      setSaved(draft)
    } catch (e) {
      setError(`저장 실패: ${(e as Error).message}`)
    }
  }
  const disabled = !!busy || !loaded
  const left = documents.filter((d) => !d.done).length

  return (
    <section className="prep">
      <button onClick={onClose}>← 돌아가기</button>
      <h2><JobLink job={job} /></h2>
      <p className="muted">{job.company} · <Deadline deadline={job.deadline} /></p>
      {tracks.length > 0 && (
        <label>
          지원할 분야{' '}
          <select value={track} disabled={disabled} onChange={(e) => setTrack(e.target.value)}>
            {!tracks.some((t) => t.name === track) && <option value={track}>{track || '공고 전체'}</option>}
            {tracks.map((t) => <option key={t.name} value={t.name}>{t.name} ({t.eligibility})</option>)}
          </select>
        </label>
      )}
      <p role="status">{busy}</p>
      {error && <p className="urgent" role="alert">{error}</p>}

      <h2>제출서류 {documents.length > 0 && <small className="muted">{left ? `${left}개 남음` : '모두 준비됨'}</small>}</h2>
      {documents.map((d, i) => {
        const doc = mine.find((m) => m.id === d.doc)
        return (
          <label key={i} className="check">
            <input
              type="checkbox"
              checked={d.done}
              disabled={disabled}
              onChange={(e) => save(documents.map((x, n) => (n === i ? { ...x, done: e.target.checked } : x)))}
            />
            <span>
              {d.name}{' '}
              {doc ? <a className="elig ok" href={docUrl(doc)} target="_blank" rel="noreferrer">내 서류에 있음: {doc.name}</a>
                : <span className={`elig ${d.kind === '작성' ? 'ask' : 'no'}`}>{d.kind === '작성' ? '작성하기' : '내 서류에 없음'}</span>}
              {d.note && <div className="muted">{d.note}</div>}
            </span>
          </label>
        )
      })}
      <button
        disabled={disabled}
        onClick={() => run('공고에서 제출서류를 찾는 중… 30초쯤 걸려요', async () => setDocuments((await api.makeChecklist(job, track)).documents))}
      >
        {documents.length ? '제출서류 다시 찾기' : '제출서류 찾기'}
      </button>
      <p className="muted">내 정보 › 서류에서 확인하고 저장한 서류하고만 비교해요. 유효기간과 양식은 공고 원문에서 확인해 주세요.</p>

      <h2>자기소개서 초안</h2>
      {!hasExperience && (
        <p className="elig ask">
          경험 정리가 비어 있어요. 먼저 적어 두면 “[직접 채우기]”가 줄어요.{' '}
          <button className="link" onClick={onExperience}>경험 정리 쓰러 가기</button>
        </p>
      )}
      {draft && (
        <textarea
          aria-label="자기소개서 초안"
          rows={24}
          value={draft}
          disabled={disabled}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={() => draft !== saved && save(documents)}
        />
      )}
      <div>
        <button
          disabled={disabled}
          onClick={() => {
            if (draft && !confirm('지금 초안을 지우고 새로 만들까요?')) return
            run('초안을 쓰는 중… 1분쯤 걸려요', async () => {
              const r = await api.makeDraft(job, track)
              setDraft(r.draft)
              setSaved(r.draft)
            })
          }}
        >
          {draft ? '초안 다시 만들기' : '초안 만들기'}
        </button>{' '}
        {draft && <span className="count">{draft.length.toLocaleString()}자 · {draft === saved ? '저장됨' : '칸 밖을 누르면 저장돼요'}</span>}
      </div>
      <p className="muted">내 정보와 경험 정리에 적힌 사실로만 쓰게 했지만, 내기 전에 사실과 다른 내용이 없는지 꼭 확인해 주세요.</p>
    </section>
  )
}
