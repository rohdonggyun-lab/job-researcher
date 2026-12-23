import { useState } from 'react'
import { api, type ProfileItem } from './api'
import Documents from './Documents'

type Props = { items: ProfileItem[]; onChange: () => void }

/** 공고 자격 판단에 쓰는 내 정보. 답이 없는 질문이 위에 보이고, 답하면 관련 공고를 다음 수집 때 다시 판단 */
export default function ProfileTab({ items, onChange }: Props) {
  const [view, setView] = useState<'질문과 답' | '서류'>('질문과 답')
  return (
    <section className="profile">
      <nav className="subtabs">
        {(['질문과 답', '서류'] as const).map((v) => (
          <button key={v} className={v === view ? 'tab active' : 'tab'} onClick={() => setView(v)}>{v}</button>
        ))}
      </nav>
      {view === '서류' ? <Documents /> : <Answers items={items} onChange={onChange} />}
    </section>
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

function Row({ item, onChange }: { item: ProfileItem; onChange: () => void }) {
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
