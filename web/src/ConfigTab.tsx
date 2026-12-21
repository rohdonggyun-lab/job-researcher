import { useEffect, useState } from 'react'
import { api, type Config, type Filter } from './api'

const toList = (s: string) => s.split(/[,\n]/).map((x) => x.trim()).filter(Boolean)
const LIST_FIELDS = [
  ['include', '포함 키워드', '하나라도 들어가면 통과 (제목·직무 키워드 기준)'],
  ['exclude', '제외 키워드', '하나라도 들어가면 제외'],
  ['locations', '지역', '비우면 지역 무관 (전국 공고는 항상 포함)'],
  ['companies', '관심 기관', '기관명에 들어가면 키워드·지역·경력과 관계없이 항상 알림'],
] as const

export default function ConfigTab({ onSaved }: { onSaved: () => void }) {
  const [cfg, setCfg] = useState<Config | null>(null)
  const [message, setMessage] = useState('')

  useEffect(() => {
    api.config().then(setCfg)
  }, [])
  if (!cfg) return <p>불러오는 중…</p>

  const setFilter = (i: number, patch: Partial<Filter>) =>
    setCfg({ ...cfg, filter: cfg.filter.map((f, k) => (k === i ? { ...f, ...patch } : f)) })

  async function save() {
    try {
      setCfg(await api.saveConfig(cfg!))
      setMessage('저장했습니다. 공고의 조건 일치 여부를 다시 계산했어요.')
      onSaved()
    } catch (e) {
      setMessage(`저장 실패: ${(e as Error).message}`)
    }
  }

  return (
    <section className="config">
      <label className="row">
        <input
          type="checkbox"
          checked={cfg.notify.kakao}
          onChange={(e) => setCfg({ ...cfg, notify: { kakao: e.target.checked } })}
        />
        카카오톡 알림 보내기 (켜면 다음 수집 때 아직 안 보낸 맞는 공고를 한 통으로 보냄)
      </label>

      {cfg.filter.map((f, i) => (
        <fieldset key={i}>
          <legend>
            <input aria-label="조건 이름" value={f.name} onChange={(e) => setFilter(i, { name: e.target.value })} />
            <button
              className="danger"
              onClick={() => setCfg({ ...cfg, filter: cfg.filter.filter((_, k) => k !== i) })}
            >
              삭제
            </button>
          </legend>
          {LIST_FIELDS.map(([key, label, hint]) => (
            <label key={key}>
              {label} <small>{hint} · 쉼표나 줄바꿈으로 구분</small>
              <ListInput value={f[key] ?? []} onChange={(v) => setFilter(i, { [key]: v })} />
            </label>
          ))}
          <label>
            내 경력 연차 <small>요구 경력이 이보다 많은 공고만 제외 (신입 공고는 항상 포함), 비우면 경력 무관</small>
            <input
              type="number"
              min={0}
              max={50}
              value={f.career_years ?? ''}
              onChange={(e) => setFilter(i, { career_years: e.target.value === '' ? null : Number(e.target.value) })}
            />
          </label>
        </fieldset>
      ))}
      <button
        onClick={() =>
          setCfg({
            ...cfg,
            filter: [...cfg.filter, { name: '새 조건', include: [], exclude: [], locations: [], career_years: null }],
          })
        }
      >
        + 조건 추가
      </button>

      <label>
        사람인 검색어 <small>검색어마다 API를 한 번씩 호출</small>
        <ListInput value={cfg.saramin.keywords} onChange={(v) => setCfg({ ...cfg, saramin: { keywords: v } })} />
      </label>

      <div className="row">
        <button className="primary" onClick={save}>저장</button>
        <span role="status">{message}</span>
      </div>
    </section>
  )
}

/** 입력 중에는 글자 그대로 두고, 포커스를 잃을 때 목록으로 바꿈 */
function ListInput({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const [text, setText] = useState(value.join(', '))
  useEffect(() => setText(value.join(', ')), [value])
  return <textarea rows={2} value={text} onChange={(e) => setText(e.target.value)} onBlur={() => onChange(toList(text))} />
}
