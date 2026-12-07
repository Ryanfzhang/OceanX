import {useEffect, useId, useState} from 'react';

import {useUiLanguage} from '../i18n.js';
import type {LibraryRequest} from './dialogs/ResearchLibraryDialog.js';

export function AnswerReviewBox({taskId, answerId, request}: {
  taskId: string;
  answerId: string;
  request: LibraryRequest;
}): React.JSX.Element {
  const {text} = useUiLanguage();
  const field = useId();
  const [saved, setSaved] = useState<string | null>(null);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let current = true;
    setError('');
    request('research.library.feedback.get', {task_id: taskId, answer_id: answerId}, (result) => {
      if (!current) return;
      const value = String(result.text ?? '');
      setSaved(value);
      setDraft(value);
    }, (message) => {if (current) setError(message);});
    return () => {current = false;};
  }, [taskId, answerId, request, attempt]);

  function save(): void {
    if (busy || saved === null || !draft.trim() || draft.trim() === saved) return;
    setBusy(true);
    setError('');
    request('research.library.feedback.save', {task_id: taskId, answer_id: answerId, text: draft.trim(), previous: saved}, (result) => {
      const value = String(result.text ?? '');
      setSaved(value);
      setDraft(value);
      setBusy(false);
    }, (message) => {setError(message); setBusy(false);});
  }
  const clean = draft.trim() === saved;
  return <div className="answer-review">
    <label htmlFor={field}>{text('Research feedback', '研究建议')} <span>{text('(optional)', '（选填）')}</span></label>
    <textarea id={field} rows={2} maxLength={2000} disabled={saved === null || busy}
      placeholder={text('How would you improve this analysis?', '你觉得这次分析还可以怎么改进？')}
      value={draft} onChange={(event) => {setDraft(event.target.value); setError('');}} />
    <div className="answer-review-actions">
      <small role="status">{error || (saved && clean ? text('Saved to this task', '已保存到本次任务') : '')}</small>
      {error && saved === null
        ? <button type="button" onClick={() => setAttempt(attempt + 1)}>{text('Retry', '重试')}</button>
        : <button type="button" disabled={busy || saved === null || clean || !draft.trim()} onClick={save}>
            {busy ? text('Saving…', '保存中…') : text('Save feedback', '保存建议')}
          </button>}
    </div>
  </div>;
}
