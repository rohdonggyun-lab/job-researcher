import { useCallback, useEffect, useState } from 'react'
import { api, docUrl, type Doc } from './api'

/** 자격증·증명서 원본 보관. Claude 가 뽑은 내용을 내가 확인해 저장해야 공고 판단에 쓰임 */
export default function Documents() {
  const [docs, setDocs] = useState<Doc[] | null>(null)
  const [busy, setBusy] = useState('')
  const [errors, setErrors] = useState<string[]>([])

  const reload = useCallback(
    () => api.documents().then(setDocs).catch((e) => setErrors([`불러오기 실패: ${e.message}`])),
    [],
  )
  useEffect(() => { reload() }, [reload])

  async function upload(files: File[]) {
    const failed: string[] = []
    setErrors([])
    for (const [i, f] of files.entries()) {
      const n = files.length > 1 ? ` (${i + 1}/${files.length})` : ''
      try {
        setBusy(`${f.name} 올리는 중…${n}`)
        const { id } = await api.uploadDocument(f)
        await reload()
        setBusy(`${f.name} 읽는 중… 15초쯤 걸려요${n}`)
        await api.readDocument(id)
      } catch (e) {
        failed.push(`${f.name}: ${(e as Error).message}`)
      }
      await reload()
    }
    setErrors(failed)
    setBusy('')
  }

  return (
    <>
      <p className="muted">
        파일은 이 PC의 DB에 원본 그대로 저장돼요. 올리면 내용을 뽑으려고 구독 중인 Claude에 파일을 한 번 보내요
        (서류에 적힌 주민등록번호·주소도 함께). 그 뒤 공고 판단에는 아래에서 확인하고 저장한 글만 써요.
      </p>
      <label className="upload">
        파일 올리기
        <input
          type="file"
          multiple
          accept=".pdf,.hwp,.hwpx,image/*"
          disabled={!!busy}
          onChange={(e) => {
            upload([...(e.target.files ?? [])])
            e.target.value = '' // 같은 파일을 다시 골라도 동작하게
          }}
        />
      </label>
      <p role="status">{busy}</p>
      {errors.map((e) => <p key={e} className="urgent" role="alert">{e}</p>)}
      {docs?.length === 0 && !busy && <p className="muted">아직 올린 서류가 없어요. PDF, 사진, 한글 파일을 올릴 수 있어요.</p>}
      {docs?.map((d) => <Item key={`${d.id}-${d.note}`} doc={d} busy={!!busy} onChange={reload} />)}
    </>
  )
}

function Item({ doc, busy, onChange }: { doc: Doc; busy: boolean; onChange: () => void }) {
  const [note, setNote] = useState(doc.note ?? '')
  const [error, setError] = useState('')
  async function run(action: () => Promise<unknown>) {
    setError('')
    try {
      await action()
      onChange()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  return (
    <div className="card">
      <div>
        <a href={docUrl(doc)} target="_blank" rel="noreferrer">{doc.name}</a>{' '}
        <span className="muted">{Math.max(1, Math.round(doc.size / 1024)).toLocaleString()}KB</span>{' '}
        <span className={`elig ${doc.confirmed ? 'ok' : 'ask'}`}>
          {doc.confirmed ? '판단에 반영' : '확인하고 저장해 주세요'}
        </span>
      </div>
      <textarea
        aria-label={`${doc.name} 내용`}
        rows={Math.max(2, note.split('\n').length)}
        placeholder="예: 자격증: 정보처리기사, 2025-06-13 취득"
        value={note}
        onChange={(e) => setNote(e.target.value)}
      />
      <div>
        <button
          className="primary"
          disabled={busy || !note.trim() || (doc.confirmed && note === (doc.note ?? ''))}
          onClick={() => run(() => api.confirmDocument(doc.id, note))}
        >
          저장
        </button>{' '}
        <button
          className="link"
          disabled={busy}
          onClick={() => confirm(`${doc.name}을(를) 삭제할까요? 되돌릴 수 없어요.`) && run(() => api.deleteDocument(doc.id))}
        >
          삭제
        </button>
      </div>
      {error && <p className="urgent" role="alert">{error}</p>}
    </div>
  )
}
