import { useEffect, useState } from 'react'
import { api, type ProfileItem } from './api'
import Documents from './Documents'

const VIEWS = ['질문과 답', '서류', '경험 정리'] as const
export type ProfileView = (typeof VIEWS)[number]
type Props = { items: ProfileItem[]; onChange: () => void }

/** 공고 자격 판단에 쓰는 내 정보. 답이 없는 질문이 위에 보이고, 답하면 관련 공고를 다음 수집 때 다시 판단 */
export default function ProfileTab({ items, onChange, initial }: Props & { initial: ProfileView }) {
  const [view, setView] = useState(initial)
  return (
    <section className="profile">
      <nav className="subtabs">
        {VIEWS.map((v) => (
          <button key={v} className={v === view ? 'tab active' : 'tab'} onClick={() => setView(v)}>{v}</button>
        ))}
      </nav>
      {view === '서류' ? <Documents /> : view === '경험 정리' ? <Experience /> : <Answers items={items} onChange={onChange} />}
    </section>
  )
}

/** 자기소개서 초안의 재료. 자격 판단에는 쓰지 않음 */
function Experience() {
  const [text, setText] = useState('')
  const [saved, setSaved] = useState<string | null>(null) // null = 아직 못 불러옴 (빈 글로 덮어쓰지 않게 저장을 막음)
  const [error, setError] = useState('')
  useEffect(() => {
    api.experience().then((e) => { setText(e.text); setSaved(e.text) }).catch((e) => setError(`불러오기 실패: ${e.message}`))
  }, [])
  async function save() {
    if (saved === null || text === saved) return
    setError('')
    try {
      await api.saveExperience(text)
      setSaved(text)
    } catch (e) {
      setError(`저장 실패: ${(e as Error).message}`)
    }
  }
  return (
    <>
      <p className="muted">
        프로젝트와 일한 경험을 한 번 적어 두면, 지원 준비에서 공고에 맞는 것을 골라 자기소개서 초안을 써요. 이 PC의 DB에만
        저장하고, 초안을 만들 때만 구독 중인 Claude에 보내요.
      </p>
      <textarea
        aria-label="경험 정리"
        rows={18}
        disabled={saved === null}
        placeholder={'경험마다 이렇게 적으면 좋아요.\n\n[어디서 · 언제 · 맡은 역할]\n상황: 무엇이 필요했는지\n한 일: 직접 한 일과 쓴 도구\n결과: 조회수, 제작 편수, 줄인 시간 같은 숫자'}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onBlur={save}
      />
      <p role="status" className="muted">{saved === null ? '' : text === saved ? '저장됨' : '칸 밖을 누르면 저장돼요'}</p>
      {error && <p className="urgent" role="alert">{error}</p>}
    </>
  )
}

function Answers({ items, onChange }: Props) {
  const open = items.filter((i) => !i.answer)
  const done = items.filter((i) => i.answer)
  return (
    <>
      <p className="muted">
        여기 적은 정보는 이 PC의 DB에만 저장되고, 공고 자격을 판단할 때 구독 중인 Claude에 함께 보내요. 답을 저장하면
        관련 공고를 다음 수집 때(30분 안) 다시 판단해요.
      </p>
      <h2>답할 질문 {open.length}개</h2>
      {open.length === 0 && <p className="muted">지금은 없어요.</p>}
      {open.map((i) => <Row key={i.question} item={i} onChange={onChange} />)}
      <h2>답한 정보</h2>
      {done.map((i) => <Row key={i.question} item={i} onChange={onChange} />)}
    </>
  )
}

export function Row({ item, onChange }: { item: ProfileItem; onChange: () => void }) {
  const [value, setValue] = useState(item.answer ?? '')
  const [saving, setSaving] = useState(false)
  async function save() {
    setSaving(true)
    try {
      await api.answer(item.question, value)
      onChange()
    } finally {
      setSaving(false)
    }
  }
  return (
    <div className="qa">
      <label>
        <span>{item.question}</span>
        <input value={value} onChange={(e) => setValue(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && save()} />
      </label>
      <button onClick={save} disabled={saving || value === (item.answer ?? '')}>저장</button>
      {item.asked_by.length > 0 && <div className="muted asked">물어본 공고: {item.asked_by.join(' · ')}</div>}
    </div>
  )
}
