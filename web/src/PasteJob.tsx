import { useState } from 'react'
import { api, type Job } from './api'
import JobDetails, { JobLink } from './JobDetails'

type Props = { jobs: Job[]; onChange: () => void; onPrep: (j: Job) => void }

/** 사람인·원티드 등에서 본 공고를 붙여넣으면 바로 자격을 판단해 공고 목록에 넣음 */
export default function PasteJob({ jobs, onChange, onPrep }: Props) {
  const [text, setText] = useState('')
  const [url, setUrl] = useState('')
  const [files, setFiles] = useState<File[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [addedId, setAddedId] = useState('')
  const added = jobs.find((j) => j.source === 'manual' && j.id === addedId)

  async function submit() {
    setBusy(true)
    setError('')
    setAddedId('')
    try {
      setAddedId((await api.addManual(text, url, files)).id)
      setText('')
      setUrl('')
      setFiles([])
      onChange()
    } catch (e) {
      setError((e as Error).message) // 적은 내용은 그대로 두어 다시 시도할 수 있게
    } finally {
      setBusy(false)
    }
  }

  return (
    <details className="card paste">
      <summary>공고 붙여넣기 (사람인·원티드·잡코리아 등에서 본 공고)</summary>
      <textarea
        aria-label="공고 내용"
        rows={8}
        placeholder="공고 내용을 복사해서 붙여넣으세요. 회사 이름, 하는 일, 자격 요건, 마감일이 들어 있으면 돼요. 캡처한 이미지도 여기에 붙여넣을 수 있어요."
        value={text}
        disabled={busy}
        onChange={(e) => setText(e.target.value)}
        onPaste={(e) => {
          const pasted = [...e.clipboardData.files]
          if (pasted.length === 0) return
          e.preventDefault()
          setFiles((f) => [...f, ...pasted])
        }}
      />
      <input
        type="url"
        aria-label="공고 주소"
        placeholder="공고 주소 (선택)"
        value={url}
        disabled={busy}
        onChange={(e) => setUrl(e.target.value)}
      />
      <label className="upload">
        이미지·PDF·한글 파일
        <input
          type="file"
          multiple
          accept=".pdf,.hwp,.hwpx,image/*"
          disabled={busy}
          onChange={(e) => {
            const picked = [...(e.target.files ?? [])]
            setFiles((f) => [...f, ...picked])
            e.target.value = ''
          }}
        />
      </label>
      {files.map((f, i) => (
        <div key={i}>
          {f.name}{' '}
          <button className="link" disabled={busy} onClick={() => setFiles(files.filter((_, n) => n !== i))}>빼기</button>
        </div>
      ))}
      <div>
        <button className="primary" disabled={busy || (!text.trim() && files.length === 0)} onClick={submit}>
          {busy ? '판단 중…' : '지원할 수 있는지 보기'}
        </button>{' '}
        <span role="status" className="muted">{busy && '30초쯤 걸려요. 이미지가 있으면 1~2분 걸려요.'}</span>
      </div>
      {error && <p className="urgent" role="alert">{error}</p>}
      {added && (
        <div className="result">
          <b>{added.company}</b> · <JobLink job={added} />
          <JobDetails job={added} />
          <p>
            <button onClick={() => onPrep(added)}>지원 준비</button>{' '}
            <span className="muted">공고 목록에 “직접 추가”로 저장했어요.</span>
          </p>
        </div>
      )}
    </details>
  )
}
