import {useEffect, useId, useState} from 'react';
import {MessageSquarePlus} from 'lucide-react';

import {useUiLanguage} from '../i18n.js';
import type {LibraryRequest} from './dialogs/ResearchLibraryDialog.js';

type Advice = {model: string; text: string};

export function AnswerReviewBox({taskId, answerId, request, advisorModel, onUseFeedback, onAdvisorSetup}: {
  taskId: string;
  answerId: string;
  request: LibraryRequest;
  advisorModel?: string;
  onUseFeedback?: (note: string) => void;
  onAdvisorSetup?: () => void;
}): React.JSX.Element {
  const {text} = useUiLanguage();
  const field = useId();
  const [saved, setSaved] = useState<string | null>(null);
  const [draft, setDraft] = useState('');
  const [advice, setAdvice] = useState<Advice | null>(null);
  const [accepted, setAccepted] = useState<Advice | null>(null);
  const [busy, setBusy] = useState<'save' | 'ask' | 'accept' | null>(null);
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
      if (typeof result.advice === 'string' && typeof result.model === 'string') {
        const previous = {model: result.model, text: result.advice};
        setAccepted(previous);
        setAdvice(previous);
      }
    }, (message) => {if (current) setError(message);});
    return () => {current = false;};
  }, [taskId, answerId, request, attempt]);

  const target = {task_id: taskId, answer_id: answerId};
  const failed = (message: string) => {setError(message); setBusy(null);};
  function ask(): void {
    if (!advisorModel || busy || saved === null) return;
    setBusy('ask');
    setError('');
    request('research.library.feedback.suggest', {...target, model: advisorModel}, (result) => {
      if (result.model !== advisorModel || typeof result.text !== 'string' || !result.text.trim()) {
        failed(text('No advice returned. Try again.', '没有收到建议，请重试。'));
        return;
      }
      setAdvice({model: advisorModel, text: result.text});
      setBusy(null);
    }, failed);
  }
  function save(modelNote?: Advice): void {
    if (busy || saved === null || (!modelNote && (!draft.trim() || draft.trim() === saved))) return;
    setBusy(modelNote ? 'accept' : 'save');
    setError('');
    const payload = modelNote
      ? {...target, advisor_model: modelNote.model, text: modelNote.text, previous: accepted?.text ?? ''}
      : {...target, text: draft.trim(), previous: saved};
    request('research.library.feedback.save', payload, (result) => {
      if (modelNote) setAccepted(modelNote);
      else {
        const value = String(result.text ?? '');
        setSaved(value);
        setDraft(value);
      }
      setBusy(null);
    }, failed);
  }
  const clean = draft.trim() === saved;
  const recorded = advice && advice.text === accepted?.text && advice.model === accepted.model;
  const followUp = (note: string) => onUseFeedback?.(text(
    'Review this suggestion and follow up where justified:', '请评估以下建议，并在有依据时继续分析：') + '\n' + note);
  return <div className="answer-review">
    <label htmlFor={field}>{text('Research feedback', '研究建议')} <span>{text('(optional)', '（选填）')}</span></label>
    <textarea id={field} rows={2} maxLength={2000} disabled={saved === null || busy === 'save'}
      placeholder={text('How would you improve this analysis?', '你觉得这次分析还可以怎么改进？')}
      value={draft} onChange={(event) => setDraft(event.target.value)} />
    <div className="answer-review-actions">
      <small role="status">{error || (saved && clean ? text('Saved to this task', '已保存到本次任务') : '')}</small>
      {error && saved === null
        ? <button type="button" onClick={() => setAttempt(attempt + 1)}>{text('Retry', '重试')}</button>
        : <>
          {onUseFeedback && draft.trim() && <button type="button" onClick={() => followUp(draft.trim())}>{text('Add to follow-up', '加入追问')}</button>}
          <button type="button" disabled={Boolean(busy) || saved === null || clean || !draft.trim()} onClick={() => save()}>
            {busy === 'save' ? text('Saving…', '保存中…') : text('Save feedback', '保存建议')}
          </button>
        </>}
    </div>
    <div className="answer-review-actions advisor-actions">
      {advisorModel ? <>
        <small>{text(`Sends this question and answer to ${advisorModel} for review.`, `仅将本轮问题和回答发给 ${advisorModel} 审阅。`)}</small>
        <button type="button" disabled={Boolean(busy) || saved === null} onClick={ask}>
          <MessageSquarePlus size={14} />{busy === 'ask' ? text('Reviewing…', '审阅中…') : text('Ask advisor', '咨询建议专家')}
        </button>
      </> : onAdvisorSetup && <button type="button" onClick={onAdvisorSetup}>{text('Set up advisor', '设置建议专家')}</button>}
    </div>
    {advice && <section className="advisor-note" aria-live="polite">
      <strong>{text('Advisor', '建议专家')} · {advice.model}</strong>
      <p>{advice.text}</p>
      <div className="answer-review-actions">
        <small>{recorded ? text('Saved separately', '已单独保存') : text('Preview only', '仅预览，尚未保存')}</small>
        {onUseFeedback && <button type="button" onClick={() => followUp(advice.text)}>{text('Add to follow-up', '加入追问')}</button>}
        {!recorded && <button type="button" disabled={Boolean(busy)} onClick={() => save(advice)}>
          {accepted ? text('Replace saved advice', '替换已存专家建议') : text('Save advice', '保存专家建议')}
        </button>}
      </div>
    </section>}
  </div>;
}
